"""goocr: campagne di trascrizione con Oracolo (abbonamento, via chat).

/goocr/claude/campagna/
  1. scegli progetto, trascrizione del modello e quante pagine;
  2. goocr sceglie da solo le pagine più incerte (confidenza media più bassa),
     al massimo N per registro, saltando quelle già lette da Oracolo o quasi vuote;
  3. le divide in lotti piccoli (righe e MB massimi), ognuno con il suo zip;
  4. un solo riquadro per incollare le risposte di Oracolo, di qualsiasi lotto.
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

from .views import STILE, TRASCRIZIONE, _fogli, fonte_oracolo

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
{"oracolo": "nome esatto del modello che sta rispondendo", "righe": {"45678": "testo della riga", "45679": "", "45680": "altro testo"}}
```
- Nel campo "oracolo" scrivi il nome esatto del modello che sta rispondendo (per esempio claude-opus-5-5). Se non lo conosci scrivi "sconosciuto". Non scrivere altro in quel campo.
- Chiavi = id "line" del manifest (come stringhe), non i numeri "n". Includi tutte le righe di tutte le pagine del manifest, anche quelle vuote.
- Prima di rispondere verifica con il codice che il numero di chiavi sia uguale al numero totale di righe del manifest.
- Se la risposta è troppo lunga, dividila per pagine in più blocchi, ognuno completo e valido nel formato {"oracolo": "...", "righe": {...}}, ripetendo il campo "oracolo" in ogni blocco, e scrivi "continua" quando ne mancano altri.
Dopo il blocco aggiungi al massimo 10 letture incerte: id - testo - motivo."""


CONTESTO_STORICO = """## Contesto storico del registro
- Periodo: Regno d'Italia napoleonico (1806-1814). Gli atti sono redatti in italiano, con formule ripetute (ricognizione del cadavere, «dai Viventi», «moglie di»). I registri dei morti e dei nati seguono lo stesso modulo stampato.
- Amministrazione: Dipartimento del Mella (capoluogo Brescia), Distretto II di Chiari, Cantone III di Iseo. Il segretario comunale firma come «Zeni, segretario e delegato dell'Ufficiale dello Stato Civile».
- Area: comuni del sebino bresciano e della Valle Trompia-Franciacorta intorno al lago d'Iseo; le frazioni e le contrade si citano per nome (es. «Contrada di Conche», «Contrada della Rovere»).
- Nomi di luogo e cognomi ricorrenti nella zona: usali per correggere le letture incerte, ma non forzarli. Se una lettura non corrisponde, lascia la lettura del manoscritto.
- Se hai già ricevuto questo contesto in una campagna precedente (stesso registro o stessa zona), non ripetere la spiegazione storica: usa solo i cognomi e i nomi della zona."""


def contesto_registro(doc):
    """Periodo, luogo, riferimenti storici e cognomi già indicizzati nel comune del registro (per l'Oracolo)."""
    from collections import Counter
    from .models import Persona
    comune = doc.project.name if doc.project_id else ''
    nomi = Counter(Persona.objects.filter(evento__fonte__documento__project_id=doc.project_id, evento__origine='Indice')
                   .exclude(cognome='').values_list('cognome', flat=True)) if doc.project_id else Counter()
    cognomi = ', '.join([c for c, n in nomi.most_common(200) if c[:1].isupper() and len(c) >= 4 and n >= 2][:60])
    testo = (f"## Registro\n- Titolo: {doc.name}\n- Comune: {comune or 'non indicato'}\n\n"
             + CONTESTO_STORICO)
    if cognomi:
        testo += f"\n\n## Cognomi già letti nel comune di {comune} (dagli indici di questo comune)\n{cognomi}"
    return testo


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


def _scegli(user, progetto_id, trascr, quote, max_per_reg, righe_min, registro_id=0, diag=None):
    """quote: {categoria: numero di pagine}. Esclude copertine, frontespizi e pagine vuote."""
    from .categorie import NON_UTILI, categoria_campagna
    from core.models import DocumentPart, LineTranscription
    docs = _documenti(user)
    if progetto_id:
        docs = docs.filter(project_id=progetto_id)
    if registro_id:
        docs = docs.filter(pk=registro_id)
    candidati = []
    cat_doc = {}
    d = diag if diag is not None else {}
    for k in ('pagine', 'non_utili', 'quota_zero', 'senza_trascrizione', 'poche_righe', 'gia_claude'):
        d[k] = 0
    for part in DocumentPart.objects.filter(document__in=docs, order__gte=2).select_related('document', 'typology'):
        d['pagine'] += 1
        if part.typology_id and part.typology.name in NON_UTILI:
            d['non_utili'] += 1
            continue
        if part.document_id not in cat_doc:
            cat_doc[part.document_id] = categoria_campagna(part.document)
            if registro_id and quote.get(cat_doc[part.document_id], 0) <= 0:
                # registro scelto a mano, ma di una categoria senza quota (es. «Altro»): vale la quota più alta
                quote = dict(quote)
                quote[cat_doc[part.document_id]] = max(list(quote.values()) + [8])
        if quote.get(cat_doc[part.document_id], 0) <= 0:
            d['quota_zero'] += 1
            d.setdefault('cat', cat_doc[part.document_id])
            continue
        q = LineTranscription.objects.filter(line__document_part=part)
        st = q.filter(transcription__name=trascr).exclude(content='').aggregate(
            conf=Avg('avg_confidence'), n=Count('pk'))
        if not st['n']:
            d['senza_trascrizione'] += 1
            continue
        if st['n'] < righe_min:
            d['poche_righe'] += 1
            continue
        claude = q.filter(transcription__name=TRASCRIZIONE).exclude(content='').count()
        if claude >= st['n'] * 0.5:
            d['gia_claude'] += 1
            continue                     # pagina già letta da Oracolo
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


def _comune_di(scheda):
    """Comune del registro di una pagina della campagna (il progetto del documento)."""
    from core.models import DocumentPart
    p = DocumentPart.objects.select_related('document__project').filter(pk=scheda['part']).first()
    return p.document.project.name if p and p.document.project else ''


def _scheda(part, trascr, cat):
    from core.models import LineTranscription
    st = (LineTranscription.objects.filter(line__document_part=part, transcription__name=trascr).exclude(content='')
          .aggregate(conf=Avg('avg_confidence'), n=Count('pk')))
    n = st['n'] or part.lines.count()
    return {'part': part.pk, 'doc': part.document.name, 'pag': part.order + 1,
            'conf': round(100 * (st['conf'] or 0), 1), 'righe': n, 'cat': cat}


def pagine_interesse(user, progetto_id=0, gia=(), registro_id=0):
    """Pagine segnate (a mano o ★★ e più in automatico), non escluse, non ancora lette da Oracolo."""
    from core.models import DocumentPart, LineTranscription
    from .models import Interesse
    from .interesse import livello_pagina
    docs = _documenti(user)
    if progetto_id:
        docs = docs.filter(project_id=progetto_id)
    if registro_id:
        docs = docs.filter(pk=registro_id)
    out = []
    for i in Interesse.objects.filter(parte__document__in=docs).exclude(manuale='no').select_related('parte__document'):
        if livello_pagina(i) < 2 or i.parte_id in gia:
            continue
        p = i.parte
        tot = p.lines.count()
        claude = LineTranscription.objects.filter(line__document_part=p, transcription__name=TRASCRIZIONE).exclude(content='').count()
        if tot and claude < tot * 0.5:
            out.append(p)
    return out


def crea_da_parti(user, part_pks, trascr):
    """Campagna con le pagine scelte (da «Pagine di interesse»). Restituisce l'id."""
    from core.models import DocumentPart
    parti = list(DocumentPart.objects.filter(pk__in=part_pks, document__in=_documenti(user))
                 .select_related('document').order_by('document__name', 'order'))
    if not parti:
        raise ValueError('Nessuna pagina scelta.')
    scelte = [_scheda(p, trascr, 'Interesse') for p in parti]
    c = {'id': uuid.uuid4().hex[:8], 'creata': time.strftime('%d/%m %H:%M'), 'trascrizione': trascr or '(nessuna)',
         'lotti': _dividi(scelte, 150, 6), 'contesto': contesto_registro(parti[0].document)}
    tutte = _campagne(user)
    tutte.insert(0, c)
    _salva(user, tutte[:20])
    return c['id']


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
    """{"oracolo": "<modello>", "righe": {"<id riga>": "testo"}} su righe di qualsiasi documento accessibile."""
    from core.models import Line, LineTranscription, Transcription
    dati = json.loads(testo[testo.index('{'):testo.rindex('}') + 1])
    righe = dati['righe']
    fonte = fonte_oracolo(dati)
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
        lt.version_source = fonte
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
    return n, mancanti, fonte


@login_required
def campagne(request, solo_creazione=False):
    from core.models import Transcription
    msg = ''
    # la voce «Oracolo» del menu apre l'ultima campagna (con l'elenco in alto); la creazione è una pagina a parte
    if request.method == 'GET' and not solo_creazione and _campagne(request.user):
        return redirect('/goocr/claude/campagna/' + _campagne(request.user)[0]['id'] + '/')
    if request.method == 'POST' and request.POST.get('azione') == 'cancella':
        # v13: cancella una campagna solo se non è stata eseguita (nessuna risposta importata)
        tutte = _campagne(request.user)
        cid = request.POST.get('cid', '')
        c = next((x for x in tutte if x['id'] == cid), None)
        if c is None:
            msg = '<p class="err">Campagna non trovata: forse è già stata cancellata.</p>'
        elif any(_stato_lotto(l)[0] > 0 for l in c['lotti']):
            msg = '<p class="err">Questa campagna è già stata eseguita: non si cancella.</p>'
        else:
            _salva(request.user, [x for x in tutte if x['id'] != cid])
            return redirect('/goocr/claude/campagna/')
    if request.method == 'POST' and request.POST.get('azione') == 'crea':
        try:
            p = request.POST
            quote = {c: int(p.get('quota_' + str(i), 0) or 0) for i, c in enumerate(CATEGORIE)}
            reg = int(p.get('registro') or 0)
            # un solo registro: il tetto per registro non serve, valgono le quote per categoria
            per_reg = 10 ** 6 if reg else int(p.get('per_registro', 3))
            diag = {}
            trasc = p['trascrizione']
            if reg:
                # registro scelto: la trascrizione deve esistere in quel registro; se il modello scelto non l'ha
                # mai trascritto, si usa quella kraken che il registro ha davvero (la più completa)
                from core.models import LineTranscription, Transcription
                nel_reg = dict(Transcription.objects.filter(document_id=reg, name__startswith='kraken:')
                               .values_list('name', 'pk'))
                if nel_reg and trasc not in nel_reg:
                    trasc = max(nel_reg, key=lambda n: LineTranscription.objects.filter(
                        transcription_id=nel_reg[n]).exclude(content='').count())
                elif not nel_reg:
                    raise ValueError('questo registro non ha ancora nessuna trascrizione kraken: '
                                     'trascrivilo prima con un modello (Segmentazione e trascrizione)')
            scelte = _scegli(request.user, int(p.get('progetto') or 0), trasc,
                             quote, per_reg, int(p.get('righe_min', 15)), reg, diag)
            if p.get('interesse'):
                from core.models import DocumentPart
                gia = {x['part'] for x in scelte}
                scelte += [_scheda(pp, trasc, 'Interesse')
                           for pp in pagine_interesse(request.user, int(p.get('progetto') or 0), gia, reg)]
                scelte.sort(key=lambda x: (x['doc'], x['pag']))
            if not scelte:
                raise ValueError(
                    f'nessuna pagina candidata. Pagine esaminate: {diag.get("pagine", 0)} (dalla 3ª in poi); '
                    f'copertine/vuote: {diag.get("non_utili", 0)}; categoria con quota 0'
                    + (f' ({diag["cat"]})' if diag.get('cat') else '') + f': {diag.get("quota_zero", 0)}; '
                    f'senza la trascrizione «{trasc}»: {diag.get("senza_trascrizione", 0)}; '
                    f'con meno righe del minimo: {diag.get("poche_righe", 0)}; già lette da Oracolo: {diag.get("gia_claude", 0)}')
            lotti = _dividi(scelte, int(p.get('righe_lotto', 150)), int(p.get('pagine_lotto', 6)))
            c = {'id': uuid.uuid4().hex[:8], 'creata': time.strftime('%d/%m %H:%M'),
                 'trascrizione': trasc, 'lotti': lotti}
            tutte = _campagne(request.user); tutte.insert(0, c); _salva(request.user, tutte[:20])
            from .storico import avvia, chiudi
            chiudi(avvia('campagna', utente=request.user.username), 'fatto',
                   f'{sum(len(l) for l in lotti)} pagine in {len(lotti)} lotti, trascrizione {trasc}')
            return redirect(f'{c["id"]}/')
        except Exception as e:
            msg = f'<p class="err">Errore: {html.escape(str(e))}</p>'
    docs = _documenti(request.user)
    progetti = {d.project_id: d.project.name for d in docs.select_related('project') if d.project_id}
    nomi = sorted(set(Transcription.objects.filter(document__in=docs, name__startswith='kraken:')
                      .values_list('name', flat=True)))
    opt_p = '<option value="0">tutti</option>' + ''.join(
        f'<option value="{k}">{html.escape(v)}</option>' for k, v in sorted(progetti.items(), key=lambda kv: kv[1]))
    opt_r = '<option value="0">tutti i registri del comune</option>' + ''.join(
        f'<option value="{d.pk}" data-c="{d.project_id or ""}">{html.escape(d.name)}</option>'
        for d in sorted(docs, key=lambda d: (progetti.get(d.project_id, '').lower(), d.name)))
    opt_t = ''.join(f'<option{" selected" if i == len(nomi) - 1 else ""}>{html.escape(n)}</option>' for i, n in enumerate(nomi))
    def _azione(c):
        if any(_stato_lotto(l)[0] > 0 for l in c['lotti']):
            return '<span class="muted">eseguita</span>'
        return ('<form method="post" style="margin:0" onsubmit="return confirm(\'Cancellare questa campagna? '
                'Non si può annullare.\')">{% csrf_token %}<input type="hidden" name="azione" value="cancella">'
                f'<input type="hidden" name="cid" value="{c["id"]}"><button>Cancella</button></form>')
    elenco = ''.join(
        f'<tr><td><a href="{c["id"]}/">{c["creata"]}</a></td><td>{html.escape(c["trascrizione"])}</td>'
        f'<td>{len(c["lotti"])}</td><td>{sum(len(l) for l in c["lotti"])}</td><td>{_azione(c)}</td></tr>'
        for c in _campagne(request.user))
    t = Template('<!doctype html><meta charset=utf-8><title>Campagne Oracolo</title>' + STILE +
                 '<h1>Campagne di trascrizione con Oracolo</h1>' + msg +
                 '<form method="post" class="box">{% csrf_token %}<input type="hidden" name="azione" value="crea">'
                 '<table>'
                 f'<tr><td>Comune</td><td><select name="progetto" id="comune">{opt_p}</select></td></tr>'
                 f'<tr><td>Solo un registro</td><td><select name="registro" id="registro">{opt_r}</select>'
                 ' <span style="color:#888">se scelto, il «massimo per registro» non vale: contano le quote per categoria</span></td></tr>'
                 f'<tr><td>Trascrizione del modello</td><td><select name="trascrizione">{opt_t}</select></td></tr>'
                 '<tr><td>Pagine per categoria</td><td>' + ' '.join(
                     f'{c} <input name="quota_{i}" value="{QUOTE_PREDEFINITE[c]}" size="2">' for i, c in enumerate(CATEGORIE)) +
                 ' <span style="color:#888">(le più incerte; escluse copertine, frontespizi e pagine vuote)</span></td></tr>'
                 '<tr><td>Pagine di interesse</td><td><label><input type="checkbox" name="interesse" value="1" checked> aggiungi tutte quelle '
                 'segnate (a mano o ★★ e più) non ancora lette da Oracolo, oltre alle quote</label></td></tr>'
                 '<tr><td>Massimo per registro</td><td><input name="per_registro" value="3" size="4"> pagine</td></tr>'
                 '<tr><td>Righe minime per pagina</td><td><input name="righe_min" value="15" size="4"> (salta le pagine quasi vuote)</td></tr>'
                 '<tr><td>Dimensione lotto</td><td>max <input name="righe_lotto" value="150" size="4"> righe e '
                 '<input name="pagine_lotto" value="6" size="3"> pagine</td></tr>'
                 '</table><button>Scegli le pagine e crea i lotti</button></form>'
                 '<script>(function(){var c=document.getElementById("comune"),r=document.getElementById("registro");'
                 'function f(){var v=c.value;[].forEach.call(r.options,function(o){var ok=o.value=="0"||v=="0"||o.dataset.c===v;o.hidden=!ok;o.disabled=!ok});'
                 'if(r.selectedOptions[0]&&r.selectedOptions[0].disabled)r.value="0"}c.onchange=f;f()})()</script>'
                 + ('' if solo_creazione else '<h2 style="font-size:16px">Campagne precedenti</h2><table><tr><th>Creata</th><th>Trascrizione</th>'
                 '<th>Lotti</th><th>Pagine</th><th></th></tr>' + elenco + '</table>')
                 + '<p><a href="../">scambio per singolo documento</a> | <a href="/">eScriptorium</a></p>')
    return HttpResponse(t.render(RequestContext(request)))


@login_required
def campagna_nuova(request):
    return campagne(request, solo_creazione=True)


def _trova(user, cid):
    c = next((c for c in _campagne(user) if c['id'] == cid), None)
    if c is None:
        raise Http404
    return c


def _elenco(user, corrente):
    """Elenco di tutte le campagne, in cima alla pagina della campagna aperta; quella aperta è evidenziata."""
    righe = []
    for c in _campagne(user):
        comuni = sorted({_comune_di(s_) for l in c['lotti'] for s_ in l} - {''})
        pagine = sum(len(l) for l in c['lotti'])
        fatte = sum(_stato_lotto(l)[0] for l in c['lotti'])
        tot = sum(_stato_lotto(l)[1] for l in c['lotti'])
        stile = ' style="background:#eef4ff;font-weight:700"' if c['id'] == corrente else ''
        righe.append(f'<tr{stile}><td><a href="/goocr/claude/campagna/{c["id"]}/">{html.escape(c["creata"])}</a></td>'
                     f'<td>{html.escape(", ".join(comuni))}</td><td>{html.escape(c["trascrizione"])}</td>'
                     f'<td>{len(c["lotti"])}</td><td>{pagine}</td><td>{fatte}/{tot} righe</td></tr>')
    if not righe:
        return ''
    return ('<h2 style="font-size:16px">Campagne</h2><table><tr><th>Creata</th><th>Comune</th><th>Trascrizione</th>'
            '<th>Lotti</th><th>Pagine</th><th>Righe lette</th></tr>' + ''.join(righe) + '</table>')


@login_required
def campagna(request, cid):
    c = _trova(request.user, cid)
    msg = ''
    if request.method == 'POST':
        try:
            n, mancanti, fonte = importa_globale(request.user, request.POST.get('risposta', ''))
            msg = f'<p class="ok">Importate {n} righe nella trascrizione "{TRASCRIZIONE}" ({html.escape(fonte)}).'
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
        comuni = sorted({_comune_di(s_) for s_ in lotto} - {''})
        righe += (f'<tr><td>{i}</td><td>{html.escape(", ".join(comuni))}</td><td>{pag}</td><td>{tot}</td>'
                  f'<td><a href="lotto/{i}/">scarica lotto_{i}.zip</a></td><td>{stato}</td></tr>')
    t = Template('<!doctype html><meta charset=utf-8><title>Campagna {{ cid }}</title>' + STILE + '{{ top|safe }}' +
                 '<style>pre{white-space:pre-wrap;background:#f6f6f6;padding:8px;max-height:160px;overflow:auto;font-size:11px}</style>'
                 '<h1>Campagna del {{ creata }} - {{ trascr }}</h1>' + msg +
                 '<div class="box"><b>1. Prompt</b> da incollare la prima volta nella chat dell\'altro account '
                 '<button type="button" onclick="navigator.clipboard.writeText(document.getElementById(\'pr\').textContent);this.textContent=\'copiato\'">copia</button>'
                 '<pre id="pr">{{ prompt }}</pre></div>'
                 '<div class="box"><b>2. Lotti</b>: scarica un lotto, allegalo in chat (per i lotti successivi basta scrivere "stesso lavoro, nuovo lotto").'
                 '<table><tr><th>N.</th><th>Comune</th><th>Pagine (confidenza modello)</th><th>Righe</th><th>Scarica</th><th>Stato</th></tr>' + righe + '</table></div>'
                 '<div class="box"><b>3. Incolla qui la risposta di Claude</b> (di qualsiasi lotto, anche un blocco alla volta)'
                 '<form method="post">{% csrf_token %}<textarea name="risposta"></textarea><button>Importa</button></form></div>'
                 '<p><a href="../">tutte le campagne</a> | <a href="../../addestra/"><b>addestra il modello con le pagine lette</b></a></p>')
    return HttpResponse(t.render(RequestContext(request, {'top': _elenco(request.user, cid), 'cid': cid, 'creata': c['creata'], 'trascr': c['trascrizione'],
                                                          'prompt': PROMPT + ('\n\n' + c['contesto'] if c.get('contesto') else '')})))


RIGHE_MIN_FOGLIO = 14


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
            per_foglio = None
            if c.get('max_file'):
                # limite di file per lotto (es. 10 con manifest e istruzioni): le strisce si raggruppano in modo che
                # pagina intera + fogli stiano nelle immagini disponibili, divise tra le pagine del lotto
                immagini = (c['max_file'] - 2) // len(c['lotti'][n - 1]) - 1
                per_foglio = max(RIGHE_MIN_FOGLIO, -(-part.lines.count() // max(1, immagini)))
            fogli, righe = _fogli(part, per_foglio)
            for nome, dati in fogli:
                z.writestr(nome, dati)
            manifest['pagine'].append({'documento': part.document.name, 'part': part.pk, 'pagina': part.order + 1,
                                       'pagina_intera': fogli[0][0], 'fogli': [f for f, _ in fogli[1:]],
                                       'righe': [{'n': k, 'line': lpk} for k, lpk in righe]})
        z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=1))
        z.writestr('PROMPT.txt', PROMPT + ('\n\n' + c['contesto'] if c.get('contesto') else ''))
    resp = HttpResponse(buf.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="campagna_{cid}_lotto_{n}.zip"'
    return resp
