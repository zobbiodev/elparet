"""goocr: addestramento da tutte le pagine lette da Oracolo, su più registri.

/goocr/claude/addestra/
  - raccoglie ogni pagina con almeno N righe nella trascrizione "Claude", in tutti i documenti;
  - tiene da parte 1 pagina ogni K per la prova (non usata nell'addestramento);
  - crea una collezione virtuale di eScriptorium e avvia l'addestramento da un modello di partenza;
  - si può limitare a un comune o a un solo registro di un comune (modello verticale);
  - sezione "prova": trascrive le pagine tenute da parte con un modello e misura l'errore
    rispetto alla trascrizione Oracolo.
"""
import html
import time
from collections import defaultdict

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect
from django.template import RequestContext, Template

from .ui import tabella
from .views import STILE, TRASCRIZIONE

MANUALE = 'Manuale - '                   # correzioni a mano (Archivio, cognomi simili): valgono più di Oracolo
STRATO = 'elParet addestramento'         # strato costruito a ogni addestramento: Manuale, poi Claude verificato, poi Claude
CLAUDE_VERIFICATO = 'Claude verificato'


def _strato(doc, parti):
    """Riempie lo strato di addestramento del documento per le pagine date: per ogni riga la correzione a mano
    più recente, altrimenti Claude. Restituisce la Transcription."""
    from core.models import LineTranscription, Transcription
    tr, _ = Transcription.objects.get_or_create(document=doc, name=STRATO, archived=False)
    testi = {}
    for lt in (LineTranscription.objects.filter(line__document_part__in=parti, transcription__document=doc,
                                                transcription__name=TRASCRIZIONE).exclude(content='')):
        testi[lt.line_id] = lt.content
    for lt in (LineTranscription.objects.filter(line__document_part__in=parti, transcription__document=doc,
                                                transcription__name=CLAUDE_VERIFICATO).exclude(content='')):
        testi[lt.line_id] = lt.content          # Claude verificato sull'immagine vale più di Claude, meno delle correzioni a mano
    man = LineTranscription.objects.filter(line__document_part__in=parti, transcription__document=doc,
                                           transcription__name__startswith=MANUALE).exclude(content='')
    try:
        man = man.order_by('version_updated_at', 'pk')
    except Exception:
        man = man.order_by('pk')
    for lt in man:
        testi[lt.line_id] = lt.content
    LineTranscription.objects.filter(transcription=tr, line__document_part__in=parti).delete()
    LineTranscription.objects.bulk_create([LineTranscription(line_id=k, transcription=tr, content=v) for k, v in testi.items()],
                                          batch_size=1000)
    return tr


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


def _chiave(user):
    return f'goocr:prove:{user.pk}'


def _pagine_claude(user, righe_min, escludi_non_utili=True):
    from core.models import DocumentPart
    from .categorie import NON_UTILI
    qs = (DocumentPart.objects.filter(document__in=_documenti(user))
          .annotate(nc=Count('lines__transcriptions', filter=Q(lines__transcriptions__transcription__name=TRASCRIZIONE)
                             & ~Q(lines__transcriptions__content='')),
                    nm=Count('lines__transcriptions', filter=Q(lines__transcriptions__transcription__name__startswith=MANUALE)
                             & ~Q(lines__transcriptions__content='')))
          .filter(Q(nc__gte=righe_min) | Q(nm__gte=1)).select_related('document', 'typology').order_by('document__name', 'order'))
    if escludi_non_utili:
        qs = qs.exclude(typology__name__in=NON_UTILI)
    return list(qs)


def _lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _confronto(part_pks):
    """Errore di ogni modello rispetto a Oracolo, in totale e per categoria di registro.
    Restituisce ([(errore_totale, nome, {categoria: errore})], righe, categorie)."""
    from core.models import LineTranscription
    from .categorie import categoria_campagna
    rif, cat = {}, {}
    for lt in LineTranscription.objects.filter(line__document_part__in=part_pks, transcription__name=TRASCRIZIONE
                                               ).select_related('line__document_part__document'):
        if lt.content.strip():
            rif[lt.line_id] = lt.content
            cat[lt.line_id] = categoria_campagna(lt.line.document_part.document)
    for lt in (LineTranscription.objects.filter(line__document_part__in=part_pks, transcription__name=CLAUDE_VERIFICATO)
               .exclude(content='').select_related('line__document_part__document')):
        rif[lt.line_id] = lt.content
        cat[lt.line_id] = categoria_campagna(lt.line.document_part.document)
    for lt in (LineTranscription.objects.filter(line__document_part__in=part_pks, transcription__name__startswith=MANUALE)
               .exclude(content='').select_related('line__document_part__document').order_by('pk')):
        rif[lt.line_id] = lt.content            # la correzione a mano è il riferimento migliore
        cat[lt.line_id] = categoria_campagna(lt.line.document_part.document)
    per_nome = defaultdict(dict)
    for lt in LineTranscription.objects.filter(line__document_part__in=part_pks,
                                               transcription__name__startswith='kraken:').select_related('transcription'):
        per_nome[lt.transcription.name][lt.line_id] = lt.content
    categorie = sorted(set(cat.values()))
    ris = []
    for nome, hyp in per_nome.items():
        coperte = [k for k in rif if hyp.get(k)]
        if len(coperte) < len(rif) * 0.8:
            continue                       # modello non ancora eseguito su tutte le pagine di prova
        err, car = defaultdict(int), defaultdict(int)
        for k, v in rif.items():
            e = _lev(hyp.get(k, ''), v)
            err[cat[k]] += e; car[cat[k]] += len(v)
        per_cat = {c: 100 * err[c] / max(1, car[c]) for c in categorie}
        ris.append((100 * sum(err.values()) / max(1, sum(car.values())), nome, per_cat))
    return sorted(ris, key=lambda r: r[0]), len(rif), categorie


def _seleziona(user, p):
    """Pagine di Oracolo scelte dal modulo (righe minime, pagine utili, categoria, registro o comune).
    Restituisce (pagine, ambito). Usata dall'anteprima e dall'addestramento: stessa scelta in entrambi."""
    from core.models import Project
    pagine = _pagine_claude(user, int(p.get('righe_min', 5)), bool(p.get('escludi')))
    if p.get('categoria'):
        # modello verticale: solo le pagine di una categoria (anche le pagine di prova restano di quella categoria)
        from .categorie import categoria_campagna
        pagine = [pg for pg in pagine if categoria_campagna(pg.document) == p['categoria']]
    ambito = ''
    if p.get('registro'):
        pagine = [pg for pg in pagine if pg.document_id == int(p['registro'])]
        ambito = pagine[0].document.name if pagine else ''
    elif p.get('comune'):
        pagine = [pg for pg in pagine if pg.document.project_id == int(p['comune'])]
        ambito = Project.objects.get(pk=int(p['comune'])).name
    return pagine, ambito


def _vocabolario_nomi(pks, limite=80):
    """Parole con iniziale maiuscola (probabili nomi e cognomi) nelle trascrizioni Oracolo delle pagine scelte,
    con quante volte compaiono. Restituisce (lista di (parola, n), numero di parole diverse)."""
    import collections
    import re
    from core.models import LineTranscription
    conta = collections.Counter()
    for testo in LineTranscription.objects.filter(line__document_part__in=pks, transcription__name='Claude') \
            .exclude(content='').values_list('content', flat=True).iterator():
        conta.update(m for m in re.findall(r"[A-ZÀ-Ý][a-zà-ÿ']{2,}", testo))
    return conta.most_common(limite), len(conta)


def _vocabolario_html(pks):
    parole, diverse = _vocabolario_nomi(pks)
    if not parole:
        return '<div class="box"><b>Vocabolario nomi</b> nessuna parola con iniziale maiuscola.</div>'
    celle = ''.join(f'<span style="display:inline-block;margin:2px 6px 2px 0;white-space:nowrap">'
                    f'{html.escape(w)} <span class="muted">{n}</span></span>' for w, n in parole)
    return (f'<div class="box"><b>Vocabolario nomi</b> {diverse} parole con iniziale maiuscola; le {len(parole)} più frequenti:'
            f'<div style="margin-top:6px;line-height:1.7">{celle}</div></div>')


def _anteprima_html(request, pagine, ambito, p):
    """Elenco delle pagine che entrerebbero nell'addestramento, con una casella per ognuna (R5: controllo dell'input)."""
    from django.db.models import Count
    from core.models import LineTranscription
    from .categorie import categoria_campagna
    pks = [pg.pk for pg in pagine]
    righe = {x['line__document_part']: x['n'] for x in
             LineTranscription.objects.filter(line__document_part__in=pks, transcription__name='Claude')
             .exclude(content='').values('line__document_part').order_by().annotate(n=Count('pk'))}
    registri = len({pg.document_id for pg in pagine})
    totale_righe = sum(righe.values())
    nascosti = ''.join(f'<input type="hidden" name="{html.escape(k)}" value="{html.escape(v)}">'
                       for k in p.keys() if k not in ('csrfmiddlewaretoken', 'azione', 'incluse')
                       for v in p.getlist(k))
    # le pagine incluse sono campi nascosti fuori dalla tabella (così contano anche quelle non disegnate o filtrate);
    # la casella nella cella ElTab li accende e spegne (script _JS_ANTEPRIMA)
    incluse = ''.join(f'<input type="hidden" name="incluse" value="{pg.pk}" data-inc="{pg.pk}">' for pg in pagine)
    dati = [{'id': pg.pk, 'sel': 'sì', 'sel_h': f'<input type="checkbox" data-inc-cb="{pg.pk}" checked>',
             'registro': pg.document.name, 'pag': pg.order + 1, 'righe': righe.get(pg.pk, 0),
             'categoria': categoria_campagna(pg.document)} for pg in pagine]
    tab = tabella([{'k': 'sel', 'n': 'Incl.', 'h': True}, {'k': 'registro', 'n': 'Registro'}, {'k': 'pag', 'n': 'Pag.', 'cls': 'num'},
                   {'k': 'righe', 'n': 'Righe', 'cls': 'num'}, {'k': 'categoria', 'n': 'Categoria'}],
                  dati, ordina='registro', blocco=100000)
    tab = tab.replace('style="overflow-x:auto"', 'id="ant-pagine" style="overflow:auto;max-height:60vh"', 1)
    return (_vocabolario_html(pks) +
            f'<div class="box"><b>Anteprima</b> {len(pagine)} pagine · {registri} registri · {totale_righe} righe'
            f'{" · " + html.escape(ambito) if ambito else ""}. Togli la spunta alle pagine da escludere.</div>'
            f'<form method="post" class="box">'
            f'<input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">'
            f'<input type="hidden" name="azione" value="addestra">{nascosti}{incluse}{tab}'
            '<div style="margin-top:8px"><button>Avvia con le pagine selezionate</button></div></form>' + _JS_ANTEPRIMA)


# casella «inclusa» nell'anteprima: accende o spegne il campo nascosto e si ricorda nei dati della riga (resta al riordino)
_JS_ANTEPRIMA = """<script>document.addEventListener('change',function(e){var c=e.target;if(!c.matches||!c.matches('[data-inc-cb]'))return;
 var h=document.querySelector('input[data-inc="'+c.dataset.incCb+'"]');if(h)h.disabled=!c.checked;
 var b=document.getElementById('ant-pagine'),T=b&&b._elTab,tr=c.closest('tr[data-i]');if(!T||!tr)return;var r=T.righe[+tr.dataset.i];
 r.sel=c.checked?'sì':'no';r.sel_h='<input type="checkbox" data-inc-cb="'+c.dataset.incCb+'"'+(c.checked?' checked':'')+'>'})</script>"""


def lancia_addestramento(user, pagine, ambito, nome, ogni, base=None, prove=None):
    """Addestramento su pagine di Oracolo (R5/R6): banco di prova fisso, collezione, avvio.
    Restituisce (lista delle prove aggiornata, messaggio). Usata dalla pagina e dall'autopilota."""
    from core.models import (LineTranscription, OcrModel, Transcription, VirtualCollection,
                             VirtualCollectionItem)
    from api.serializers import CollectionRecognizeSerializer
    prove = list(prove or [])
    # banco di prova: l'ultimo dello stesso ambito (generale, un comune o un registro)
    prec = next((x for x in prove if x.get('ambito', '') == ambito), None)
    viste_tutte = set()
    for x in prove:
        viste_tutte |= set(x['parti']) | set(x.get('usate', []))
    if prec:
        # banco di prova fisso: le pagine di prova precedenti restano di prova, e si aggiungono
        # pagine nuove (lette da Oracolo dopo l'ultimo addestramento, mai viste da nessun modello)
        vecchie = set(prec['parti'])
        viste = vecchie | viste_tutte
        nuove = [pg for pg in pagine if pg.pk not in viste]
        prova = [pg for pg in pagine if pg.pk in vecchie] + \
                [pg for i, pg in enumerate(nuove) if ogni and i % ogni == ogni // 2]
    else:
        prova = [pg for i, pg in enumerate(pagine) if ogni and i % ogni == ogni // 2]
    usate = [pg for pg in pagine if pg not in prova]
    if len(usate) < 5:
        raise ValueError('troppo poche pagine lette da Oracolo')
    coll = VirtualCollection.objects.create(name=f'goocr {nome}', owner=user)
    per_doc_pg = defaultdict(list)
    for pg in usate:
        per_doc_pg[pg.document_id].append(pg)
    trascr = {d: _strato(pgs[0].document, pgs) for d, pgs in per_doc_pg.items()}
    for pg in usate:
        VirtualCollectionItem.objects.create(collection=coll, document_part=pg, transcription_layer=trascr[pg.document_id])
    dati = {'model_name': nome}
    if base:
        dati['model'] = int(base)
    from types import SimpleNamespace
    s = CollectionRecognizeSerializer(data=dati, context={'request': SimpleNamespace(user=user), 'collection': coll})
    s.is_valid(raise_exception=True)
    s.process()
    s.model.train_from_collection(collection_pk=coll.pk, task_group_pk=s.task_group.pk, user=user)
    from .storico import avvia
    from .gpu import scegli as _scegli
    # resta «in corso» finché i task del gruppo non finiscono (storico.aggiorna_addestramenti)
    avvia('addestramento', utente=user.username, dispositivo=_scegli()[0],
          riferimento=s.task_group.pk, comune=str(ambito))
    prove.insert(0, {'nome': nome, 'creata': time.strftime('%d/%m %H:%M'), 'parti': [pg.pk for pg in prova],
                     'ambito': ambito,
                     'usate': [pg.pk for pg in usate] + (prec.get('usate', []) if prec else []),
                     'etichette': [f'{pg.document.name} p.{pg.order + 1}' for pg in prova]})
    cache.set(_chiave(user), prove[:10], timeout=None)
    msg = (f'<p class="ok">Addestramento di <b>{html.escape(nome)}</b>'
           + (f' (solo {html.escape(ambito)})' if ambito else '') + f' avviato su {len(usate)} pagine '
           f'({len(prova)} tenute da parte per la prova). Lo segui in «Lavori in corso».</p>')
    return prove, msg


@login_required
def addestra(request):
    from core.models import (LineTranscription, OcrModel, Transcription, VirtualCollection,
                             VirtualCollectionItem)
    from core.tasks import transcribe
    msg = ''
    prove = cache.get(_chiave(request.user)) or []
    modelli = list(OcrModel.objects.filter(job=OcrModel.MODEL_JOB_RECOGNIZE).for_user_read(request.user)
                   .exclude(file='').order_by('-pk'))
    p = request.POST
    try:
        if p.get('azione') == 'addestra':
            from api.serializers import CollectionRecognizeSerializer
            pagine, ambito = _seleziona(request.user, p)
            pagine, _esclusi = pagine_coerenti(pagine)
            incluse = set(int(x) for x in p.getlist('incluse'))
            if incluse:
                pagine = [pg for pg in pagine if pg.pk in incluse]
            ogni = max(0, int(p.get('ogni', 10)))
            prove, msg = lancia_addestramento(request.user, pagine, ambito, p['nome'].strip(), ogni, p.get('base'), prove)
        elif p.get('azione') == 'autopilota':
            from . import autopilota
            autopilota.imposta(p.get('acceso') == '1')
            msg = '<p class="ok">Autopilota aggiornato.</p>'
        elif p.get('azione') == 'anteprima':
            pagine, ambito = _seleziona(request.user, p)
            pagine, _esclusi = pagine_coerenti(pagine)
            msg = _anteprima_html(request, pagine, ambito, p)
        elif p.get('azione') == 'trascrivi_prova':
            prova = prove[int(p['prova'])]
            m = OcrModel.objects.get(pk=int(p['modello']))
            from core.models import DocumentPart
            from .accodamento import accoda
            n = 0
            for pg in DocumentPart.objects.filter(pk__in=prova['parti']).select_related('document'):
                t, _ = Transcription.objects.get_or_create(document=pg.document, name=f'kraken:{m.name}', archived=False)
                accoda(transcribe.si(instance_pks=[pg.pk], model_pk=m.pk, user_pk=request.user.pk,
                                     transcription_pk=t.pk), 'live')
                n += 1
            msg = f'<p class="ok">Trascrizione delle {n} pagine di prova con {html.escape(m.name)} avviata.</p>'
    except Exception as e:
        msg = f'<p class="err">Errore: {type(e).__name__}: {html.escape(str(e))}</p>'

    from . import autopilota
    msg = autopilota.html_interruttore(autopilota.stato(), get_token(request)) + msg
    pagine = _pagine_claude(request.user, 5)
    per_doc = defaultdict(int)
    for pg in pagine:
        per_doc[pg.document.name] += 1
    docs_sel = {}
    for pg in pagine:
        d = docs_sel.setdefault(pg.document_id, [pg.document.name, pg.document.project_id, 0])
        d[2] += 1
    from core.models import Project
    nomi_com = dict(Project.objects.filter(pk__in={d[1] for d in docs_sel.values() if d[1]}).values_list('pk', 'name'))
    opt_com = ''.join(f'<option value="{k}">{html.escape(v)}</option>' for k, v in sorted(nomi_com.items(), key=lambda x: x[1].lower()))
    opt_reg = ''.join(f'<option value="{k}" data-c="{d[1] or ""}">{html.escape(d[0])} ({d[2]} pagine)</option>'
                      for k, d in sorted(docs_sel.items(), key=lambda x: (nomi_com.get(x[1][1], '').lower(), x[1][0])))
    tab_doc = tabella([{'k': 'registro', 'n': 'Registro'}, {'k': 'pagine', 'n': 'Pagine', 'cls': 'num'}],
                      [{'registro': k.replace('Sale_con_Marasino_', ''), 'pagine': v} for k, v in sorted(per_doc.items())])
    opt_m = ''.join(f'<option value="{m.pk}">{html.escape(m.name)}</option>' for m in modelli)
    import re
    ultimo = next((m.name for m in modelli if re.search(r'-v\d+$', m.name)), 'Modello-v1')
    nuovo = re.sub(r'(\d+)$', lambda g: str(int(g.group(1)) + 1), ultimo)

    sez_prove = ''
    for i, pr in enumerate(prove):
        ris, nrighe, cats = _confronto(pr['parti'])
        from core.models import DocumentPart
        from .categorie import categoria_campagna
        npag = defaultdict(int)
        for d in DocumentPart.objects.filter(pk__in=pr['parti']).select_related('document'):
            npag[categoria_campagna(d.document)] += 1
        # risultati della prova: una riga per modello, le colonne per categoria hanno chiavi c0, c1… (i nomi possono essere qualsiasi)
        cols = ([{'k': 'modello', 'n': 'Modello'},
                 {'k': 'tutte', 'n': f'Errore su tutte le pagine di prova ({len(pr["parti"])} pagine)', 'cls': 'num b'}]
                + [{'k': f'c{j}', 'n': f'Errore sulle pagine «{c}» ({npag.get(c, 0)} pagine)', 'cls': 'num'} for j, c in enumerate(cats)]
                + [{'k': 'migliore', 'n': 'Migliore', 'h': True}])
        dati = []
        for k, (e, n, pc) in enumerate(ris):
            r = {'id': k, 'modello': n, 'tutte': f'{e:.1f}%', 'migliore': 'il migliore' if k == 0 else '',
                 'migliore_h': '<span class="pill uso">il migliore</span>' if k == 0 else ''}
            r.update({f'c{j}': f'{pc.get(c, 0):.1f}%' for j, c in enumerate(cats)})
            dati.append(r)
        tab = (tabella(cols, dati, ordina='tutte') if dati else
               '<p class="muted">nessun modello ancora eseguito su queste pagine</p>')
        sez_prove += (f'<div class="box"><b>Prova di {html.escape(pr["nome"])}</b> ({pr["creata"]})'
                      + (f' · solo {html.escape(pr["ambito"])}' if pr.get('ambito') else '') + ': '
                      f'{len(pr["parti"])} pagine, {nrighe} righe lette da Oracolo<br><small>'
                      + ', '.join(html.escape(e.replace('Sale_con_Marasino_', '')) for e in pr['etichette'])
                      + '</small>' + tab + '<small>Errore = percentuale di caratteri diversi dalla lettura di Oracolo '
                      'sulle stesse righe (più basso è meglio: 3% vuol dire circa 1 carattere sbagliato ogni 33). Sono pagine tenute da parte, '
                      'che il modello non ha visto in addestramento; attenzione ai modelli addestrati prima di questa prova, che potrebbero averle viste.</small>'
                      f'<form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">'
                      '<input type="hidden" name="azione" value="trascrivi_prova">'
                      f'<input type="hidden" name="prova" value="{i}">Trascrivi queste pagine con '
                      f'<select name="modello">{opt_m}</select> <button>Avvia</button></form></div>')

    # msg, tabelle e prove vanno nel contesto (non nel sorgente del template): eventuali {{ o {% nei dati non vengono interpretati
    t = Template('<!doctype html><meta charset=utf-8><title>Addestramento da Oracolo</title>' + STILE +
                 '<h1>Addestramento da tutte le pagine lette da Oracolo</h1>{{ msg|safe }}' +
                 f'<p>Pagine con trascrizione Oracolo (almeno 5 righe): <b>{len(pagine)}</b> in {len(per_doc)} registri.</p>'
                 '<details><summary>dettaglio per registro</summary>{{ tab_doc|safe }}</details>'
                 '<form method="post" class="box">{% csrf_token %}<input type="hidden" name="azione" value="addestra">'
                 '<div style="display:grid;grid-template-columns:max-content 1fr;gap:6px 12px;align-items:center">'
                 f'<span>Nuovo modello</span><span><input name="nome" value="{html.escape(nuovo)}"></span>'
                 f'<span>Solo un comune</span><span><select name="comune" id="comune"><option value="">tutti i comuni</option>{opt_com}</select></span>'
                 f'<span>Solo un registro</span><span><select name="registro" id="registro"><option value="">tutti i registri del comune</option>{opt_reg}</select>'
                 ' <span class="muted">modello su un solo registro: dà il nome al modello (es. SaleMarasino-Nati1826-v1); la prova usa solo pagine di quel registro</span></span>'
                 f'<span>Modello di partenza</span><span><select name="base">{opt_m}</select></span>'
                 '<span>Prova</span><span>tieni da parte 1 pagina ogni <input name="ogni" value="10" size="3"> (0 = nessuna)</span>'
                 '<span>Solo la categoria</span><span><select name="categoria"><option value="">tutte (modello generale)</option>'
                 '<option>Indici</option><option>Atti di nascita</option><option>Atti di morte</option><option>Atti di matrimonio</option><option>Allegati</option></select>'
                 ' <span class="muted">modello verticale: mettilo nel nome (es. SaleMarasino-Indici-v1); sui suoi registri vince sul modello generale</span></span>'
                 '<span>Righe minime per pagina</span><span><input name="righe_min" value="5" size="3"></span>'
                 '<span>Pagine non utili</span><span><label><input type="checkbox" name="escludi" value="1" checked> escludi copertine, frontespizi e pagine vuote</label></span>'
                 '</div><button>Avvia addestramento</button> <button name="azione" value="anteprima">Vedi le pagine prima</button></form>'
                 '<script>(function(){var c=document.getElementById("comune"),r=document.getElementById("registro");'
                 'function f(){var v=c.value;[].forEach.call(r.options,function(o){var ok=!o.value||!v||o.dataset.c===v;o.hidden=!ok;o.disabled=!ok});'
                 'if(r.selectedOptions[0]&&r.selectedOptions[0].disabled)r.value=""}c.onchange=f;f()})()</script>'
                 '<h2 style="font-size:16px">Prove</h2>{{ sez_prove|safe }}'
                 '<p><a href="../campagna/">campagne</a> | <a href="../">scambio</a> | <a href="/">eScriptorium</a></p>')
    return HttpResponse(t.render(RequestContext(request, {'msg': msg, 'tab_doc': tab_doc, 'sez_prove': sez_prove})))


def _norm_testo(s):
    import re as _re
    import unicodedata as _ud
    s = _ud.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return _re.sub(r'[^a-z ]+', ' ', s)


def pagine_coerenti(pagine):
    """Toglie le pagine in cui un cognome o un nome dell'Archivio non compare nel testo trascritto:
    addestrando su un testo che non contiene il nome, il modello imparerebbe un nome sbagliato.
    Restituisce (pagine tenute, pagine escluse)."""
    import re as _re
    from core.models import LineTranscription
    from .models import Evento
    if not pagine:
        return [], []
    pks = [pg.pk for pg in pagine]
    testi = defaultdict(list)
    for part, contenuto in (LineTranscription.objects.filter(line__document_part__in=pks)
                            .exclude(content='').values_list('line__document_part', 'content')):
        testi[part].append(contenuto)
    nomi = defaultdict(list)
    for e in Evento.objects.filter(fonte__parte__in=pks).select_related('fonte').prefetch_related('relazioni__persona'):
        for r in e.relazioni.all():
            nomi[e.fonte.parte_id].append((r.persona.cognome or '', r.persona.nomi or ''))
    tenute, escluse = [], []
    for pg in pagine:
        testo = _norm_testo(' '.join(testi.get(pg.pk, [])))
        parole = set(testo.split())
        ok = True
        for cog, nom in nomi.get(pg.pk, []):
            for parola in _re.findall(r'[a-zA-Z]{3,}', _norm_testo(cog)):
                if parola not in parole:
                    ok = False
            for parola in _re.findall(r'[a-zA-Z]{3,}', _norm_testo(nom))[:1]:
                if parola not in parole:
                    ok = False
        (tenute if ok else escluse).append(pg)
    return tenute, escluse
