"""elParet: registro di fase. Ogni fase del flowchart ha una voce numerata nel menù e un registro tabellare:
una riga per unità di lavoro della fase, con l'INPUT a sinistra e l'OUTPUT a destra, per navigare il dato e tenere
sotto controllo il processo. Il registro si sceglie per comune e registro (con «tutti» per vedere tutto, anche se
lento); all'apertura è proposto il registro al lavoro in quel momento, o l'ultimo fatto.

Struttura:
- FASI: catalogo delle 20 fasi (numero, chiave, gruppo, titolo, automatica o umana, input → output, metodi Celery).
- pagina(request, chiave): guscio elParet con intestazione, riepilogo (dalla cache del cruscotto, zero query),
  filtri, tabella ElTab, pannello di dettaglio, anteprima della pagina al passaggio del mouse.
- registri_json: i registri di un comune con (fatte/totali) per la fase. righe_json: le righe della fase.
- Fornitori: FORNITORI[chiave] = funzione(user, docs) -> {'colonne_input', 'colonne_output', 'righe'};
  CONTEGGI[chiave] = funzione(docs) -> {doc_id: (fatte, totali)}. Scritti: 'tra' (Trascrizione).
"""
import collections
import html
import json
import logging
import re

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404, JsonResponse

log = logging.getLogger('goocr')

GRUPPI = [('Caricamento', '#2e6fbf'), ('Elaborazione', '#e67e22'), ('Addestramento', '#8e44ad'),
          ('Consultazione', '#27ae60')]

# numero, chiave, gruppo, titolo, automatica, unità della riga, input, output, metodi Celery (per il riepilogo)
FASI = [
    (1, 'scarico', 'Caricamento', 'Scarico zip', False, 'pacchetto', 'link Antenati, comune, anno', 'zip, pagine, esito', []),
    (2, 'carico', 'Caricamento', 'Caricamento', False, 'documento', 'zip', 'registro eScriptorium, pagine create', ['core.tasks.document_import']),
    (3, 'conv', 'Caricamento', 'Conversione', True, 'pagina', 'file originale (formato, MB)', 'immagine, miniatura', ['core.tasks.convert', 'core.tasks.lossless_compression', 'core.tasks.generate_part_thumbnails']),
    (4, 'class', 'Caricamento', 'Classificazione pagina', True, 'pagina', 'immagine', 'tipo di pagina (copertina, indice, atto, vuota)', []),
    (5, 'rete', 'Elaborazione', 'Rete neurale', True, 'segmentazione', 'pagina (anteprima)', 'baseline e regioni, tempo, dispositivo', ['core.tasks.segment']),
    (6, 'vett', 'Elaborazione', 'Vettorizzazione', True, 'segmentazione', 'baseline', 'linee e poligoni, tempo', ['core.tasks.segment']),
    (7, 'pul', 'Elaborazione', 'Pulizia pagina', True, 'pulizia', 'linee', 'linee tolte (strisce, ritagli), opzioni', ['goocr_claude.pulizia']),
    (8, 'ctrl', 'Elaborazione', 'Controllo segmentazione', False, 'pagina', 'anteprima con le linee', 'esito umano: ok, risegmenta, nota', []),
    (9, 'tra', 'Elaborazione', 'Trascrizione', True, 'trascrizione', 'pagina e modello', 'righe trascritte, confidenza, estratto', ['core.tasks.transcribe']),
    (10, 'ind', 'Elaborazione', 'Indicizzazione', True, 'pagina', 'testo della pagina', 'eventi estratti, avvisi, run', ['goocr_claude.indicizza']),
    (11, 'corr', 'Addestramento', 'Correzione a mano', False, 'correzione', 'lettura automatica', 'testo corretto, chi, quando', []),
    (12, 'camp', 'Addestramento', 'Campagna Oracolo', False, 'lotto', 'pagine incerte', 'pacchetto per Oracolo', []),
    (13, 'orac', 'Addestramento', 'Oracolo', False, 'risposta', 'pacchetto', 'righe lette, applicate', []),
    (14, 'addes', 'Addestramento', 'Addestramento', False, 'run', 'righe di addestramento', 'modello, epoche, precisione', ['core.tasks.train', 'core.tasks.segtrain', 'core.tasks.train_from_collection', 'core.tasks.segtrain_from_collection']),
    (15, 'modelli', 'Addestramento', 'Modelli per registro', False, 'registro', 'modelli provati (precisione su 3 pagine)', 'modello scelto', []),
    (16, 'arch', 'Consultazione', 'Archivio', False, 'evento', 'eventi indicizzati', 'ricerca, correzione', []),
    (17, 'albero', 'Consultazione', 'Albero', False, 'persona', 'GEDCOM', 'persone collegate agli eventi', []),
    (18, 'interesse', 'Consultazione', 'Interesse', False, 'pagina', 'eventi e albero', 'pagine di interesse', []),
    (19, 'stat', 'Consultazione', 'Statistiche', False, 'comune', 'archivio', 'conteggi e grafici', []),
    (20, 'esporta', 'Consultazione', 'Esporta', False, 'esportazione', 'selezione', 'file CSV, Excel, GEDCOM', []),
]
PER_CHIAVE = {f[1]: f for f in FASI}
COLORE = dict(GRUPPI)
NOME_TIPO = {'core.tasks.transcribe': 'Trascrizione', 'core.tasks.segment': 'Segmentazione',
             'goocr_claude.pulizia': 'Pulizia', 'goocr_claude.indicizza': 'Indicizzazione'}

FORNITORI = {}    # chiave -> funzione(user, docs)
CONTEGGI = {}     # chiave -> funzione(docs) -> {doc_id: (fatte, totali)}
STATI = {0: 'in coda', 1: 'in corso', 2: 'errore', 3: 'fatto', 4: 'annullato'}


def _fase(chiave):
    f = PER_CHIAVE.get(chiave)
    if not f:
        raise Http404
    n, k, gruppo, titolo, auto, unita, inp, out, metodi = f
    return {'numero': n, 'chiave': k, 'gruppo': gruppo, 'titolo': titolo, 'automatica': auto, 'unita': unita,
            'input': inp, 'output': out, 'metodi': metodi, 'colore': COLORE.get(gruppo, 'var(--mu)')}


def _documenti(user):
    from .archivio import _documenti
    return _documenti(user)


def _riepilogo(fase):
    """Numeri della fase dal cruscotto in cache (calcolato ogni 2 minuti dal worker): nessuna query qui."""
    dati = cache.get('elparet:cruscotto') or {}
    tot = {'in_corso': 0, 'in_coda': 0, 'fatti_60': 0, 'fatti_24': 0, 'errori_24': 0, 'al_minuto': 0.0, 'eta_secondi': 0}
    trovato = False
    for t in dati.get('tipi', []):
        if t['metodo'] in fase['metodi']:
            trovato = True
            for k in tot:
                tot[k] += t.get(k) or 0
    tot['quando'] = dati.get('quando')
    tot['trovato'] = trovato
    return tot


def _predefinito(user, fase):
    """(comune_id, documento_id) da proporre: il registro al lavoro ora per questa fase (dal cruscotto in cache),
    altrimenti l'ultimo con un lavoro della fase finito."""
    from reporting.models import TaskReport
    docs = _documenti(user)
    dati = cache.get('elparet:cruscotto') or {}
    nomi = {NOME_TIPO.get(m) for m in fase['metodi']}
    for a in dati.get('adesso', []):
        if a.get('tipo') in nomi and a.get('registro'):
            d = docs.filter(name=a['registro']).values('pk', 'project_id').first()
            if d:
                return d['project_id'], d['pk']
    if fase['metodi']:
        r = (TaskReport.objects.filter(method__in=fase['metodi'], workflow_state=3, document__in=docs)
             .order_by('-done_at').values('document_id', 'document__project_id').first())
        if r:
            return r['document__project_id'], r['document_id']
    d = docs.order_by('name').values('pk', 'project_id').first()
    return (d['project_id'], d['pk']) if d else (None, None)


# ---------------------------------------------------------------- fornitori di righe

def _dispositivo(messaggi):
    m = re.search(r'dispositivo (cuda:\d|cpu)', messaggi or '')
    return ('GPU' if m and m.group(1).startswith('cuda') else 'CPU') if m else ''


def _conteggi_tra(docs):
    """Per registro: pagine con almeno una riga trascritta non vuota / pagine totali."""
    from django.db.models import Count, Exists, OuterRef, Q
    from core.models import DocumentPart, LineTranscription
    ha = LineTranscription.objects.filter(line__document_part=OuterRef('pk')).exclude(content='')
    qs = (DocumentPart.objects.filter(document__in=docs).annotate(ha=Exists(ha)).order_by()
          .values('document_id').annotate(tot=Count('pk'), fatte=Count('pk', filter=Q(ha=True))))
    return {x['document_id']: (x['fatte'], x['tot']) for x in qs}


def _righe_tra(user, docs):
    """Trascrizione: una riga per (pagina, modello). Input: registro, pagina, righe segmentate, modello, origine.
    Output: esito, righe trascritte, vuote, confidenza media, estratto, durata, dispositivo, quando, messaggio."""
    from core.models import DocumentPart, Line, LineTranscription, Transcription
    from reporting.models import TaskReport
    from .pagine import PREFISSO_MANUALE
    parti = list(DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
                 .values('pk', 'order', 'document_id', 'document__name'))
    linee = collections.Counter(Line.objects.filter(document_part__document__in=docs).values_list('document_part_id', flat=True).iterator(chunk_size=5000))
    trascr = {t.pk: t.name for t in Transcription.objects.filter(document__in=docs, archived=False)}
    agg = {}
    for part_id, tr_id, content, conf in (LineTranscription.objects.filter(line__document_part__document__in=docs, transcription__in=list(trascr))
                                          .values_list('line__document_part_id', 'transcription_id', 'content', 'avg_confidence')
                                          .iterator(chunk_size=5000)):
        a = agg.setdefault((part_id, tr_id), {'n': 0, 'piene': 0, 'conf': 0.0, 'nconf': 0, 'estratto': []})
        a['n'] += 1
        if (content or '').strip():
            a['piene'] += 1
            if len(a['estratto']) < 2:
                a['estratto'].append(content.strip()[:70])
        if conf is not None:
            a['conf'] += conf
            a['nconf'] += 1
    lavori = {}
    for r in (TaskReport.objects.filter(document__in=docs, method='core.tasks.transcribe').order_by('queued_at')
              .values('document_part_id', 'ocr_model__name', 'workflow_state', 'queued_at', 'started_at', 'done_at', 'messages')
              .iterator(chunk_size=5000)):
        lavori[(r['document_part_id'], r['ocr_model__name'] or '')] = r
    righe = []
    for p in parti:
        pk = p['pk']
        voci = [(tr_id, nome) for tr_id, nome in trascr.items() if (pk, tr_id) in agg] or [(None, '')]
        for tr_id, nome in voci:
            a = agg.get((pk, tr_id))
            if nome.startswith('kraken:'):
                modello, origine = nome[7:], 'modello'
            elif nome.startswith(PREFISSO_MANUALE):
                modello, origine = nome[len(PREFISSO_MANUALE):] or 'a mano', 'a mano'
            elif nome == 'Claude':
                modello, origine = 'Oracolo', 'Oracolo'
            elif nome == 'elParet addestramento':
                modello, origine = nome, 'addestramento'
            else:
                modello, origine = nome, ''
            lav = lavori.get((pk, modello)) or (lavori.get((pk, '')) if not nome else None)
            durata = round((lav['done_at'] - lav['started_at']).total_seconds()) if lav and lav['started_at'] and lav['done_at'] else None
            conf = round(100 * a['conf'] / a['nconf']) if a and a['nconf'] else None
            if a:
                extra = {0: ' · nuovo in coda', 1: ' · nuovo in corso', 2: ' · ultimo lavoro in errore'}.get(lav['workflow_state'], '') if lav else ''
                esito = 'fatto' + extra
            elif lav:
                esito = STATI.get(lav['workflow_state'], '?')
            else:
                esito = 'da fare' if linee.get(pk) else 'non segmentata'
            righe.append({
                'id': f'{pk}-{tr_id or 0}', 'parte': pk, 'documento': p['document_id'],
                'registro': p['document__name'], 'pagina': p['order'] + 1, 'segmentate': linee.get(pk, 0), 'modello': modello, 'origine': origine,
                'esito': esito, 'righe': a['n'] if a else '', 'vuote': (a['n'] - a['piene']) if a else '', 'conf': conf if conf is not None else '',
                'estratto': ' ⏎ '.join(a['estratto']) if a else '', 'durata': durata if durata is not None else '',
                'dispositivo': _dispositivo(lav['messages']) if lav else '',
                'quando': f"{(lav['done_at'] or lav['queued_at']):%d/%m %H:%M}" if lav else '',
                'messaggio': ((lav['messages'] or '').strip().splitlines() or [''])[-1][:160] if lav else '',
            })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'}, {'k': 'segmentate', 'n': 'Righe segm.', 'cls': 'num'},
                          {'k': 'modello', 'n': 'Modello', 'cls': 'b'}, {'k': 'origine', 'n': 'Origine'}],
        'colonne_output': [{'k': 'esito', 'n': 'Esito'}, {'k': 'righe', 'n': 'Righe', 'cls': 'num'}, {'k': 'vuote', 'n': 'Vuote', 'cls': 'num'},
                           {'k': 'conf', 'n': 'Conf. %', 'cls': 'num'}, {'k': 'estratto', 'n': 'Estratto'}, {'k': 'durata', 'n': 'Durata s', 'cls': 'num'},
                           {'k': 'dispositivo', 'n': 'Disp.'}, {'k': 'quando', 'n': 'Quando'}, {'k': 'messaggio', 'n': 'Messaggio', 'cls': 'muted'}],
        'righe': righe,
    }


FORNITORI['tra'] = _righe_tra
CONTEGGI['tra'] = _conteggi_tra


# ---------------------------------------------------------------- viste

def _docs_scelti(user, comune, registro):
    """I documenti chiesti: registro singolo, tutti quelli del comune, o tutti ('tutti' in entrambi)."""
    docs = _documenti(user)
    if registro and registro != 'tutti':
        return docs.filter(pk=int(registro))
    if comune and comune != 'tutti':
        return docs.filter(project_id=int(comune))
    return docs


@login_required
def registri_json(request, chiave):
    comune = request.GET.get('comune') or ''
    docs = _docs_scelti(request.user, comune, '')
    conta = {}
    f = CONTEGGI.get(chiave)
    if f:
        # i conteggi (fatte/totali) costano 2-4 s: in cache 60 s per comune e fase
        k = f'elparet:fase:conteggi:{chiave}:{request.user.pk}:{comune or "tutti"}'
        conta = cache.get(k)
        if conta is None:
            try:
                conta = f(docs)
            except Exception:
                log.exception('goocr: fase %s, conteggi non disponibili', chiave)
                conta = {}
            cache.set(k, conta, 60)
    out = [{'id': d['pk'], 'nome': d['name'], 'fatte': conta.get(d['pk'], (None, None))[0], 'totali': conta.get(d['pk'], (None, None))[1]}
           for d in docs.order_by('name').values('pk', 'name')]
    return JsonResponse({'registri': out})


@login_required
def righe_json(request, chiave):
    _fase(chiave)
    fornitore = FORNITORI.get(chiave)
    if fornitore is None:
        return JsonResponse({'errore': 'registro da costruire', 'righe': []})
    try:
        docs = _docs_scelti(request.user, request.GET.get('comune') or '', request.GET.get('registro') or '')
    except ValueError:
        return JsonResponse({'errore': 'scegli un registro', 'righe': []})
    import time
    t = time.time()
    dati = fornitore(request.user, docs)
    n = docs.count()
    dati['registro'] = docs.first().name if n == 1 else f'{n} registri'
    dati['secondi'] = round(time.time() - t, 2)
    return JsonResponse(dati)


@login_required
def pagina(request, chiave):
    from .ui import guscio
    fase = _fase(chiave)
    comuni = list(_documenti(request.user).exclude(project=None).order_by('project__name')
                  .values_list('project_id', 'project__name').distinct())
    opz = '<option value="tutti">Tutti i comuni</option>' + ''.join(f'<option value="{pk}">{html.escape(nome or "Senza comune")}</option>' for pk, nome in comuni)
    r = _riepilogo(fase)
    pred_c, pred_r = _predefinito(request.user, fase)
    badge = ('<span class="pill" title="parte da sola, non richiede intervento">automatica</span>' if fase['automatica']
             else '<span class="pill uso" title="richiede una persona">umana</span>')
    riep = ''
    if r['trovato']:
        riep = (f'<div class="row wrap small" style="gap:16px"><span><b>{r["in_corso"]}</b> in corso</span><span><b>{r["in_coda"]:,}</b> in coda</span>'
                f'<span><b>{r["fatti_60"]}</b> nell\'ultima ora</span><span><b>{r["fatti_24"]:,}</b> nelle 24 ore</span>'
                f'<span class="{"cr-err" if r["errori_24"] else ""}"><b>{r["errori_24"]}</b> errori 24 h</span>'
                f'<span class="muted">ritmo {r["al_minuto"]:.1f}/min</span><span class="muted" id="fs-quando"></span></div>').replace(',', '.')
    corpo = (
        '<div class="col">'
        f'<div class="row wrap"><span class="fs-num" style="background:{fase["colore"]}">{fase["numero"]}</span>'
        f'<h1 style="margin:0">{html.escape(fase["titolo"])}</h1>{badge}<span class="grow"></span>'
        f'<span class="small muted">{html.escape(fase["gruppo"])}</span></div>'
        f'<div class="small muted">Una riga per <b>{html.escape(fase["unita"])}</b> · input: {html.escape(fase["input"])} → output: {html.escape(fase["output"])}</div>'
        + (f'<div class="card flat" style="padding:8px 12px">{riep}</div>' if riep else '')
        + '<div class="card flat" style="padding:10px 12px"><div class="row wrap" style="gap:10px">'
        f'<label class="small muted">Comune <select id="fs-comune"><option value="">—</option>{opz}</select></label>'
        '<label class="small muted">Registro <select id="fs-registro" disabled><option value="">—</option></select></label>'
        '<button class="btn btn-s" id="fs-carica" disabled>Carica</button>'
        '<label class="small muted" title="Le anteprime compaiono comunque passando col mouse sulla riga"><input type="checkbox" id="fs-img"> anteprime in tabella</label>'
        '<span class="small muted" id="fs-info"></span></div>'
        '<div class="small muted" style="margin-top:4px">Nell\'elenco: (pagine fatte in questa fase / pagine totali). «Tutti» mostra tutto, anche se lento. Passa col mouse su una riga per vedere la pagina.</div></div>'
        '<div class="row small muted" id="fs-legenda" style="display:none;gap:0"><span style="padding:2px 8px;border-radius:9px 0 0 9px;background:var(--sel)">← INPUT</span><span style="padding:2px 8px;border-radius:0 9px 9px 0;background:var(--p);color:var(--onp)">OUTPUT →</span></div>'
        '<div class="card flat" id="fs-tab"></div>'
        '<div class="card flat" id="fs-dett" style="display:none;padding:10px 12px"></div>'
        '<div id="fs-hover" style="display:none;position:fixed;z-index:9999;pointer-events:none;box-shadow:0 2px 12px rgba(0,0,0,.4);border-radius:4px;background:#fff;padding:3px"></div>'
        '</div>'
        '<style>.fs-num{display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:17px;color:#fff;font-weight:700;font-size:16px}'
        '.cr-err{color:#d93025}#fs-tab td.fs-out{background:color-mix(in srgb,var(--p) 6%,transparent)}#fs-tab th.fs-out{border-top:3px solid var(--p)}'
        '#fs-tab th.fs-in{border-top:3px solid var(--mu)}#fs-tab img.fs-mini{height:46px;border-radius:3px;background:var(--sel);display:block}</style>')
    js = (JS.replace('%CHIAVE%', chiave).replace('%QUANDO%', json.dumps(r.get('quando')))
          .replace('%PRED_C%', json.dumps(pred_c)).replace('%PRED_R%', json.dumps(pred_r)))
    return guscio(request, f'{fase["numero"]} {fase["titolo"]}', chiave, corpo, js)


JS = r"""
(function(){
var CH='%CHIAVE%',QUANDO=%QUANDO%,PRED_C=%PRED_C%,PRED_R=%PRED_R%,K='elp_fase_img';
function el(i){return document.getElementById(i)}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
if(QUANDO&&el('fs-quando')){var m=Math.round((Date.now()/1000-QUANDO)/60);el('fs-quando').textContent='dati di '+(m<1?'meno di un minuto':m+' min')+' fa'}
var q=new URLSearchParams(location.search),tab=null,ultimo=null;
try{el('fs-img').checked=localStorage.getItem(K)==='1'}catch(e){}
el('fs-img').onchange=function(){try{localStorage.setItem(K,this.checked?'1':'0')}catch(e){}if(ultimo)disegna(ultimo)};
function registri(comune,poi){var s=el('fs-registro');s.disabled=true;s.innerHTML='<option value="">…</option>';
 fetch('/goocr/claude/fase/'+CH+'/registri.json?comune='+encodeURIComponent(comune),{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
  var tot=0,fat=0;d.registri.forEach(function(r){tot+=r.totali||0;fat+=r.fatte||0});
  s.innerHTML='<option value="">—</option><option value="tutti">Tutti i registri ('+fat+'/'+tot+')</option>'+d.registri.map(function(r){return '<option value="'+r.id+'">'+esc(r.nome)+(r.totali!=null?' ('+r.fatte+'/'+r.totali+')':'')+'</option>'}).join('');
  s.disabled=false;if(poi)poi()})}
function carica(){var reg=el('fs-registro').value,com=el('fs-comune').value;if(!reg)return;el('fs-info').textContent='carico…'+(reg==='tutti'?' (tutti: può volerci un po’)':'');
 var u=new URL(location);u.searchParams.set('comune',com);u.searchParams.set('registro',reg);history.replaceState(null,'',u);
 fetch('/goocr/claude/fase/'+CH+'/righe.json?comune='+encodeURIComponent(com)+'&registro='+encodeURIComponent(reg),{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
  if(d.errore){el('fs-info').textContent=d.errore;return}ultimo=d;disegna(d);
  el('fs-info').textContent=d.righe.length+' righe · '+esc(d.registro)+' · '+d.secondi+' s'})}
function disegna(d){
 var cols=d.colonne_input.map(function(c){return Object.assign({},c,{cls:(c.cls||'')+' fs-in'})}).concat(d.colonne_output.map(function(c){return Object.assign({},c,{cls:(c.cls||'')+' fs-out'})}));
 if(el('fs-img').checked)cols.unshift({k:'parte',n:'Anteprima',cls:'fs-in',html:function(r){return '<img class="fs-mini" loading="lazy" src="/anteprima/'+r.parte+'.jpg" alt="">'}});
 el('fs-tab').innerHTML='';el('fs-legenda').style.display='';
 tab=new ElTab(el('fs-tab'),{cols:cols,ordina:'pagina',fisse:1,clic:function(r){dettaglio(r,d)}});tab.dati(d.righe)}
function dettaglio(r,d){var b=el('fs-dett');b.style.display='';
 b.innerHTML='<div class="row wrap" style="gap:14px;align-items:flex-start"><img src="/anteprima/'+r.parte+'.jpg?w=g" style="max-height:360px;border-radius:4px">'
 +'<div class="col" style="gap:6px"><b>'+esc(r.registro)+' · pagina '+esc(r.pagina)+'</b>'
 +'<div>'+Object.keys(r).filter(function(k){return ['id','parte','documento','registro'].indexOf(k)<0&&r[k]!==''}).map(function(k){return '<span class="small"><span class="muted">'+esc(k)+'</span> '+esc(r[k])+'</span>'}).join(' · ')+'</div>'
 +'<div class="row wrap"><a class="btn btn-o btn-s" href="/goocr/claude/pagina/'+r.parte+'/">Pagina elParet</a>'
 +'<a class="btn btn-o btn-s" href="/document/'+r.documento+'/part/'+r.parte+'/edit/">Editor eScriptorium</a></div></div></div>';
 b.scrollIntoView({behavior:'smooth',block:'nearest'})}
/* anteprima al passaggio del mouse: un'immagine sola, caricata quando serve */
var hv=el('fs-hover'),hvParte=null;
el('fs-tab').addEventListener('mouseover',function(e){var tr=e.target.closest('tr[data-i]');if(!tr||!tab){hv.style.display='none';return}
 var r=tab.righe[+tr.dataset.i];if(!r){return}if(hvParte!==r.parte){hvParte=r.parte;hv.innerHTML='<img src="/anteprima/'+r.parte+'.jpg" style="display:block;max-height:300px">'}
 hv.style.display='block';posiziona(e)});
el('fs-tab').addEventListener('mousemove',posiziona);
el('fs-tab').addEventListener('mouseleave',function(){hv.style.display='none'});
function posiziona(e){if(hv.style.display==='none')return;var x=e.clientX+18,y=e.clientY+18;if(x+240>innerWidth)x=e.clientX-240;if(y+310>innerHeight)y=innerHeight-310;hv.style.left=x+'px';hv.style.top=y+'px'}
el('fs-comune').onchange=function(){el('fs-carica').disabled=true;if(this.value)registri(this.value,function(){el('fs-carica').disabled=!el('fs-registro').value})};
el('fs-registro').onchange=function(){el('fs-carica').disabled=!this.value};
el('fs-carica').onclick=carica;
var c0=q.get('comune')||(PRED_C!=null?String(PRED_C):''),r0=q.get('registro')||(PRED_R!=null?String(PRED_R):'');
if(c0){el('fs-comune').value=c0;registri(c0,function(){if(r0){el('fs-registro').value=r0;el('fs-carica').disabled=!el('fs-registro').value;if(el('fs-registro').value)carica()}})}
})();
"""
