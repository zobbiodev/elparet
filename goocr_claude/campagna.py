"""goocr: campagne di trascrizione con Claude (abbonamento, via chat).

/goocr/claude/campagna/
  1. scegli progetto, trascrizione del modello e quante pagine;
  2. goocr sceglie da solo le pagine più incerte (confidenza media più bassa),
     al massimo N per registro, saltando quelle già lette da Claude o quasi vuote;
  3. le divide in lotti piccoli (righe e MB massimi), ognuno con il suo zip;
  4. un solo riquadro per incollare le risposte di Claude, di qualsiasi lotto.
Le campagne sono salvate in Redis (cache di Django), senza scadenza.
"""
import html
import io
import json
import time
import uuid
import zipfile

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Avg, Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.template import RequestContext, Template

from .views import STILE, TRASCRIZIONE, _fogli

PROMPT = """Sei un paleografo esperto di registri di stato civile italiani del periodo napoleonico (Regno d'Italia, 1806-1815), area bresciana: indici alfabetici e atti di nascita, morte, matrimonio, pubblicazioni e allegati, in italiano (talvolta latino). Devi trascrivere righe manoscritte e restituire un JSON preciso, che verrà importato automaticamente.

## Il pacchetto allegato (zip)
- manifest.json: per ogni pagina "documento", "part", "pagina_intera", "fogli" e "righe": elenco di {"n": numero riga nella pagina, "line": id della riga}.
- p<part>_pagina_intera.jpg: pagina intera ridotta, con il numero rosso di ogni riga accanto al suo inizio. Serve per il contesto (modulo stampato, colonne, ordine delle righe).
- p<part>_righe_XXX-YYY.png: righe ritagliate ad alta risoluzione, numerate a sinistra con gli stessi numeri.

## Procedura
1. Estrai lo zip con lo strumento di analisi e leggi manifest.json.
2. Per ogni pagina guarda prima la pagina intera, poi i fogli delle righe alla massima risoluzione; se una riga è difficile ritagliala o ingrandiscila con il codice.
3. Usa il contesto: negli atti il modulo stampato e le formule ricorrenti ("è comparso", "il quale ci ha presentato", "nata il giorno", "figlio del fu") aiutano a leggere le parti scritte a mano; confronta le lettere dubbie con righe più chiare della stessa mano.

## Regole di trascrizione (diplomatica)
- Trascrivi tutto ciò che sta nel ritaglio, sia il testo stampato del modulo sia quello scritto a mano, nell'ordine in cui compare.
- Non sciogliere le abbreviazioni (7bre, 8bre, 9bre, Xbre, Gio., Ant.o, fog., q.m restano così); lettere in apice come lettere normali (n.o, Ant.o).
- Mantieni maiuscole, punteggiatura, cifre e grafia dell'epoca anche se oggi è "sbagliata"; non correggere i cognomi verso forme moderne.
- Parte illeggibile: [...] al posto della sola parte illeggibile. Parola incerta: aggiungi [?] subito dopo. Non inventare mai.
- Righe senza testo (linee, macchie, timbri): stringa vuota "". Lettere della rubrica alfabetica sul margine: solo la lettera.
- Testo che appartiene chiaramente alla pagina accanto, tagliato dal bordo della foto: stringa vuota "".

## Risposta
Un solo blocco di codice JSON, senza commenti dentro il blocco:
```json
{"righe": {"45678": "testo della riga", "45679": "", "45680": "altro testo"}}
```
- Chiavi = id "line" del manifest (come stringhe), non i numeri "n". Includi tutte le righe di tutte le pagine del manifest, anche quelle vuote.
- Prima di rispondere verifica con il codice che il numero di chiavi sia uguale al numero totale di righe del manifest.
- Se la risposta è troppo lunga, dividila per pagine in più blocchi, ognuno completo e valido nel formato {"righe": {...}}, e scrivi "continua" quando ne mancano altri.
Dopo il blocco aggiungi al massimo 10 letture incerte: id - testo - motivo."""


def _chiave(user):
    return f'goocr:campagne:{user.pk}'


def _campagne(user):
    return cache.get(_chiave(user)) or []


def _salva(user, campagne):
    cache.set(_chiave(user), campagne, timeout=None)


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


def _righe_con_geometria(part):
    return [l for l in part.lines.all() if l.mask or l.baseline]


CATEGORIE = ['Atti di nascita', 'Atti di morte', 'Atti di matrimonio', 'Allegati', 'Indici']
QUOTE_PREDEFINITE = {'Atti di nascita': 8, 'Atti di morte': 8, 'Atti di matrimonio': 6, 'Allegati': 8, 'Indici': 6}


def _scegli(user, progetto_id, trascr, quote, max_per_reg, righe_min):
    """quote: {categoria: numero di pagine}. Esclude copertine, frontespizi e pagine vuote."""
    from .categorie import NON_UTILI, categoria_campagna
    from core.models import DocumentPart, LineTranscription
    docs = _documenti(user)
    if progetto_id:
        docs = docs.filter(project_id=progetto_id)
    candidati = []
    cat_doc = {}
    for part in DocumentPart.objects.filter(document__in=docs, order__gte=2).select_related('document', 'typology'):
        if part.typology_id and part.typology.name in NON_UTILI:
            continue
        if part.document_id not in cat_doc:
            cat_doc[part.document_id] = categoria_campagna(part.document)
        if quote.get(cat_doc[part.document_id], 0) <= 0:
            continue
        q = LineTranscription.objects.filter(line__document_part=part)
        st = q.filter(transcription__name=trascr).exclude(content='').aggregate(
            conf=Avg('avg_confidence'), n=Count('pk'))
        if not st['n'] or st['n'] < righe_min:
            continue
        claude = q.filter(transcription__name=TRASCRIZIONE).exclude(content='').count()
        if claude >= st['n'] * 0.5:
            continue                     # pagina già letta da Claude
        candidati.append((st['conf'] or 0, st['n'], part))
    # per ogni registro: pagine nel quartile basso di confidenza, non le peggiori in assoluto
    from collections import defaultdict
    per_doc = defaultdict(list)
    for c in candidati:
        per_doc[c[2].document_id].append(c)
    candidati = []
    for lista in per_doc.values():
        lista.sort(key=lambda c: c[0])
        inizio = len(lista) // 10          # scarta il 10% peggiore (macchie, pagine rovinate)
        candidati += lista[inizio:inizio + max(1, len(lista) // 4)]
    candidati.sort(key=lambda c: c[0])
    scelte, per_reg, per_cat = [], {}, {}
    for conf, n, part in candidati:
        cat = cat_doc[part.document_id]
        if per_reg.get(part.document_id, 0) >= max_per_reg or per_cat.get(cat, 0) >= quote.get(cat, 0):
            continue
        per_reg[part.document_id] = per_reg.get(part.document_id, 0) + 1
        per_cat[cat] = per_cat.get(cat, 0) + 1
        scelte.append({'part': part.pk, 'doc': part.document.name, 'pag': part.order + 1,
                       'conf': round(100 * conf, 1), 'righe': n, 'cat': cat})
    scelte.sort(key=lambda s: (s['doc'], s['pag']))
    return scelte


def _dividi(scelte, righe_lotto, pagine_lotto):
    lotti, cur, righe = [], [], 0
    for s in scelte:
        if cur and (righe + s['righe'] > righe_lotto or len(cur) >= pagine_lotto):
            lotti.append(cur); cur, righe = [], 0
        cur.append(s); righe += s['righe']
    if cur:
        lotti.append(cur)
    return lotti


def _stato_lotto(lotto):
    from core.models import LineTranscription
    pks = [s['part'] for s in lotto]
    tot = sum(s['righe'] for s in lotto)
    fatte = LineTranscription.objects.filter(line__document_part__in=pks, transcription__name=TRASCRIZIONE).count()
    return min(fatte, tot), tot


def importa_globale(user, testo):
    """{"righe": {"<id riga>": "testo"}} su righe di qualsiasi documento accessibile."""
    from core.models import Line, LineTranscription, Transcription
    dati = json.loads(testo[testo.index('{'):testo.rindex('}') + 1])
    righe = dati['righe']
    docs = _documenti(user)
    trascr, parti, n = {}, set(), 0
    linee = {l.pk: l for l in Line.objects.filter(pk__in=[int(k) for k in righe], document_part__document__in=docs)
             .select_related('document_part__document')}
    mancanti = [k for k in righe if int(k) not in linee]
    for k, contenuto in righe.items():
        line = linee.get(int(k))
        if line is None:
            continue
        doc = line.document_part.document
        if doc.pk not in trascr:
            trascr[doc.pk], _ = Transcription.objects.get_or_create(document=doc, name=TRASCRIZIONE, archived=False)
        lt, creata = LineTranscription.objects.get_or_create(line=line, transcription=trascr[doc.pk])
        if not creata:
            lt.new_version()
        lt.version_author = user.username
        lt.version_source = 'claude (chat)'
        lt.content = str(contenuto)
        lt.graphs = None
        lt.avg_confidence = None
        lt.save()
        parti.add(line.document_part)
        n += 1
    for part in parti:
        part.workflow_state = max(part.workflow_state, part.WORKFLOW_STATE_TRANSCRIBING)
        part.calculate_progress()
        part.save()
    return n, mancanti


@login_required
def campagne(request):
    from core.models import Transcription
    msg = ''
    if request.method == 'POST' and request.POST.get('azione') == 'crea':
        try:
            p = request.POST
            quote = {c: int(p.get('quota_' + str(i), 0) or 0) for i, c in enumerate(CATEGORIE)}
            scelte = _scegli(request.user, int(p.get('progetto') or 0), p['trascrizione'],
                             quote, int(p.get('per_registro', 3)), int(p.get('righe_min', 15)))
            if not scelte:
                raise ValueError('nessuna pagina candidata (tutte già lette da Claude o senza trascrizione del modello)')
            lotti = _dividi(scelte, int(p.get('righe_lotto', 150)), int(p.get('pagine_lotto', 6)))
            c = {'id': uuid.uuid4().hex[:8], 'creata': time.strftime('%d/%m %H:%M'),
                 'trascrizione': p['trascrizione'], 'lotti': lotti}
            tutte = _campagne(request.user); tutte.insert(0, c); _salva(request.user, tutte[:20])
            return redirect(f'{c["id"]}/')
        except Exception as e:
            msg = f'<p class="err">Errore: {html.escape(str(e))}</p>'
    docs = _documenti(request.user)
    progetti = {d.project_id: d.project.name for d in docs.select_related('project') if d.project_id}
    nomi = sorted(set(Transcription.objects.filter(document__in=docs, name__startswith='kraken:')
                      .values_list('name', flat=True)))
    opt_p = '<option value="0">tutti</option>' + ''.join(
        f'<option value="{k}">{html.escape(v)}</option>' for k, v in sorted(progetti.items(), key=lambda kv: kv[1]))
    opt_t = ''.join(f'<option{" selected" if i == len(nomi) - 1 else ""}>{html.escape(n)}</option>' for i, n in enumerate(nomi))
    elenco = ''.join(
        f'<tr><td><a href="{c["id"]}/">{c["creata"]}</a></td><td>{html.escape(c["trascrizione"])}</td>'
        f'<td>{len(c["lotti"])}</td><td>{sum(len(l) for l in c["lotti"])}</td></tr>' for c in _campagne(request.user))
    t = Template('<!doctype html><meta charset=utf-8><title>Campagne Claude</title>' + STILE +
                 '<h1>Campagne di trascrizione con Claude</h1>' + msg +
                 '<form method="post" class="box">{% csrf_token %}<input type="hidden" name="azione" value="crea">'
                 '<table>'
                 f'<tr><td>Progetto</td><td><select name="progetto">{opt_p}</select></td></tr>'
                 f'<tr><td>Trascrizione del modello</td><td><select name="trascrizione">{opt_t}</select></td></tr>'
                 '<tr><td>Pagine per categoria</td><td>' + ' '.join(
                     f'{c} <input name="quota_{i}" value="{QUOTE_PREDEFINITE[c]}" size="2">' for i, c in enumerate(CATEGORIE)) +
                 ' <span style="color:#888">(le più incerte; escluse copertine, frontespizi e pagine vuote)</span></td></tr>'
                 '<tr><td>Massimo per registro</td><td><input name="per_registro" value="3" size="4"> pagine</td></tr>'
                 '<tr><td>Righe minime per pagina</td><td><input name="righe_min" value="15" size="4"> (salta le pagine quasi vuote)</td></tr>'
                 '<tr><td>Dimensione lotto</td><td>max <input name="righe_lotto" value="150" size="4"> righe e '
                 '<input name="pagine_lotto" value="6" size="3"> pagine</td></tr>'
                 '</table><button>Scegli le pagine e crea i lotti</button></form>'
                 '<h2 style="font-size:16px">Campagne precedenti</h2><table><tr><th>Creata</th><th>Trascrizione</th>'
                 '<th>Lotti</th><th>Pagine</th></tr>' + elenco + '</table>'
                 '<p><a href="../">scambio per singolo documento</a> | <a href="/">eScriptorium</a></p>')
    return HttpResponse(t.render(RequestContext(request)))


def _trova(user, cid):
    c = next((c for c in _campagne(user) if c['id'] == cid), None)
    if c is None:
        raise Http404
    return c


@login_required
def campagna(request, cid):
    c = _trova(request.user, cid)
    msg = ''
    if request.method == 'POST':
        try:
            n, mancanti = importa_globale(request.user, request.POST.get('risposta', ''))
            msg = f'<p class="ok">Importate {n} righe nella trascrizione "{TRASCRIZIONE}".'
            if mancanti:
                msg += f' {len(mancanti)} id non trovati o non accessibili: {", ".join(mancanti[:10])}'
            msg += '</p>'
        except Exception as e:
            msg = f'<p class="err">Errore: {type(e).__name__}: {html.escape(str(e))}</p>'
    righe = ''
    for i, lotto in enumerate(c['lotti'], 1):
        fatte, tot = _stato_lotto(lotto)
        pag = '<br>'.join(f'{html.escape(s["doc"].replace("Sale_con_Marasino_", ""))} p.{s["pag"]} '
                          f'<span style="color:#888">({s.get("cat", "")}, {s["conf"]}%, {s["righe"]} righe)</span>' for s in lotto)
        stato = '<b style="color:#1a7f37">importato</b>' if fatte >= tot else (f'{fatte}/{tot} righe' if fatte else 'da fare')
        righe += (f'<tr><td>{i}</td><td>{pag}</td><td>{tot}</td>'
                  f'<td><a href="lotto/{i}/">scarica lotto_{i}.zip</a></td><td>{stato}</td></tr>')
    t = Template('<!doctype html><meta charset=utf-8><title>Campagna {{ cid }}</title>' + STILE +
                 '<style>pre{white-space:pre-wrap;background:#f6f6f6;padding:8px;max-height:160px;overflow:auto;font-size:11px}</style>'
                 '<h1>Campagna del {{ creata }} - {{ trascr }}</h1>' + msg +
                 '<div class="box"><b>1. Prompt</b> da incollare la prima volta nella chat dell\'altro account '
                 '<button type="button" onclick="navigator.clipboard.writeText(document.getElementById(\'pr\').textContent);this.textContent=\'copiato\'">copia</button>'
                 '<pre id="pr">{{ prompt }}</pre></div>'
                 '<div class="box"><b>2. Lotti</b>: scarica un lotto, allegalo in chat (per i lotti successivi basta scrivere "stesso lavoro, nuovo lotto").'
                 '<table><tr><th>N.</th><th>Pagine (confidenza modello)</th><th>Righe</th><th></th><th>Stato</th></tr>' + righe + '</table></div>'
                 '<div class="box"><b>3. Incolla qui la risposta di Claude</b> (di qualsiasi lotto, anche un blocco alla volta)'
                 '<form method="post">{% csrf_token %}<textarea name="risposta"></textarea><button>Importa</button></form></div>'
                 '<p><a href="../">tutte le campagne</a> | <a href="../../addestra/"><b>addestra il modello con le pagine lette</b></a></p>')
    return HttpResponse(t.render(RequestContext(request, {'cid': cid, 'creata': c['creata'], 'trascr': c['trascrizione'],
                                                          'prompt': PROMPT})))


@login_required
def lotto(request, cid, n):
    from core.models import DocumentPart
    c = _trova(request.user, cid)
    if not 1 <= n <= len(c['lotti']):
        raise Http404
    docs = _documenti(request.user)
    manifest = {'formato': 'goocr-claude-2', 'campagna': cid, 'lotto': n, 'pagine': []}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as z:
        for s in c['lotti'][n - 1]:
            part = DocumentPart.objects.select_related('document').get(pk=s['part'], document__in=docs)
            fogli, righe = _fogli(part)
            for nome, dati in fogli:
                z.writestr(nome, dati)
            manifest['pagine'].append({'documento': part.document.name, 'part': part.pk, 'pagina': part.order + 1,
                                       'pagina_intera': fogli[0][0], 'fogli': [f for f, _ in fogli[1:]],
                                       'righe': [{'n': k, 'line': lpk} for k, lpk in righe]})
        z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=1))
        z.writestr('PROMPT.txt', PROMPT)
    resp = HttpResponse(buf.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="campagna_{cid}_lotto_{n}.zip"'
    return resp
