"""elParet: cruscotto dei lavori (pagina Lavori e piè di pagina).

Risponde a tre domande del tecnico: che cosa sta facendo il sistema adesso, che cosa ha fatto (ultima ora, ultime
24 ore, errori), quanto manca (per tipo di lavoro e per comune), con il ritmo misurato e non stimato.

Il calcolo (`calcola`) gira nel worker low-priority ogni 2 minuti (`goocr_claude.cruscotto` in apps.py) e finisce
in cache; la pagina e il piè di pagina leggono solo la cache (`cruscotto_json`). Così le statistiche non pesano sul
web né sul database mentre i worker lavorano: un dato di due minuti fa, non uno che costa una scansione a richiesta.
Tutte le query stanno sugli indici della migrazione 0011 (stati attivi, metodo+stato+done_at).
"""
import collections
import logging
import time
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone

log = logging.getLogger('goocr')
CHIAVE = 'elparet:cruscotto'
OGNI = 120                        # secondi fra un calcolo e l'altro (beat)
TIPI = {'core.tasks.segment': 'Segmentazione', 'core.tasks.transcribe': 'Trascrizione',
        'goocr_claude.pulizia': 'Pulizia', 'goocr_claude.indicizza': 'Indicizzazione'}
FASE = {'core.tasks.segment': 'segm', 'core.tasks.transcribe': 'tras', 'goocr_claude.pulizia': 'pul',
        'goocr_claude.indicizza': 'indice'}
CODE = ('default', 'segment', 'live', 'low-priority', 'gpu', 'intensive-inference')


def _code_redis():
    try:
        import redis
        from django.conf import settings
        r = redis.Redis(host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=0, socket_timeout=2)
        return {q: r.llen(q) for q in CODE}
    except Exception:
        return {}


def _ultima_riga(testo):
    righe = [x.strip() for x in (testo or '').strip().splitlines() if x.strip()]
    return righe[-1][:160] if righe else ''


def _conteggio(qs, campo):
    from django.db.models import Count
    return {x[campo]: x['n'] for x in qs.order_by().values(campo).annotate(n=Count('pk'))}


def _tempi_medi():
    """Secondi per pagina per fase non sovrapposta (rete, vettorizzazione, pulizia, trascrizione, indicizzazione): la stima usata in Prestazioni."""
    try:
        from .tempi import tempi_stima
        t = tempi_stima()
        return {'rete': t.get('rete'), 'vett': t.get('vett'), 'pul': t.get('pul'), 'tras': t.get('tras'), 'indice': t.get('indice')}
    except Exception:
        return {}


def calcola():
    """Il cruscotto come dizionario serializzabile. Costo misurato: poche centinaia di millisecondi sugli indici,
    più lavori_comuni._comuni (1-3 s) per i registri; va bene ogni 2 minuti nel worker, non a ogni richiesta."""
    from django.db.models import Max
    from reporting.models import TaskReport
    from .autopilota import _utente
    from .lavori_comuni import _comuni, _concorrenza
    from .tempi import tempi_stima
    t0 = time.time()
    ora = timezone.now()
    user = _utente()
    lav = TaskReport.objects.filter(method__in=list(TIPI))
    if user is not None:
        lav = lav.filter(user=user)

    # --- adesso: i lavori in corso (pochi), con comune, registro, pagina e da quanto
    corso = []
    for r in (lav.filter(workflow_state=1).order_by('started_at')
              .values('pk', 'method', 'started_at', 'document__name', 'document__project__name',
                      'document_part__order', 'document_part_id', 'messages')[:60]):
        da = int((ora - r['started_at']).total_seconds()) if r['started_at'] else 0
        corso.append({'id': r['pk'], 'parte': r['document_part_id'], 'tipo': TIPI.get(r['method'], r['method']), 'comune': r['document__project__name'] or '',
                      'registro': r['document__name'] or '', 'pagina': (r['document_part__order'] or 0) + 1,
                      'da_secondi': da, 'sospeso': da > 3600, 'messaggio': _ultima_riga(r['messages'])})

    # --- coda: per tipo e per comune (stato 0: solo l'indice parziale degli attivi)
    in_coda = lav.filter(workflow_state=0)
    coda_tipo = _conteggio(in_coda, 'method')
    coda_comune = {}
    for x in in_coda.order_by().values('document__project__name').annotate(n=Max('pk'), ultimo=Max('queued_at')):
        coda_comune[x['document__project__name'] or 'Senza comune'] = {'ultimo': x['ultimo']}
    for nome, n in _conteggio(in_coda, 'document__project__name').items():
        coda_comune.setdefault(nome or 'Senza comune', {})['n'] = n

    # --- fatto: ultimi 10 minuti, ultima ora, 24 ore, per tipo; errori 24 ore
    def fatti_da(minuti, stato=3):
        return _conteggio(lav.filter(workflow_state=stato, done_at__gte=ora - timedelta(minutes=minuti)), 'method')
    f10, f60, f24 = fatti_da(10), fatti_da(60), fatti_da(24 * 60)
    e24 = fatti_da(24 * 60, stato=2)
    fatti_comune_24 = _conteggio(lav.filter(workflow_state=3, done_at__gte=ora - timedelta(hours=24)),
                                 'document__project__name')

    # --- ritmo per tipo (pagine al minuto): ultimi 30 minuti, poi 24 ore, poi la stima di tempi.py
    f30 = fatti_da(30)
    stime = tempi_stima()
    conc = _concorrenza()
    ritmo, fonte_ritmo = {}, {}
    for m in TIPI:
        if f30.get(m, 0) >= 5:
            ritmo[m], fonte_ritmo[m] = f30[m] / 30.0, '30 min'
        elif f24.get(m, 0) >= 5:
            ritmo[m], fonte_ritmo[m] = f24[m] / (24 * 60.0), '24 ore'
        else:
            s = stime.get(FASE[m], 60) or 60
            ritmo[m], fonte_ritmo[m] = 60.0 / s * conc, 'stima'

    # --- durata media per tipo (ultime 100 fatte), per dire quanto dura un lavoro
    durata = {}
    for m in TIPI:
        d = [(f - i).total_seconds() for i, f in lav.filter(method=m, workflow_state=3, started_at__isnull=False,
                                                            done_at__isnull=False).order_by('-done_at')
             .values_list('started_at', 'done_at')[:100]]
        d = [x for x in d if 0 < x < 7200]
        durata[m] = round(sum(d) / len(d), 1) if d else None

    # --- quanto manca: per tipo (coda / ritmo) e in totale (i tipi girano in parallelo su worker diversi)
    tipi = []
    for m, nome in TIPI.items():
        n = coda_tipo.get(m, 0)
        eta = int(n / ritmo[m] * 60) if ritmo[m] and n else 0
        tipi.append({'metodo': m, 'tipo': nome, 'in_corso': sum(1 for c in corso if c['tipo'] == nome), 'in_coda': n,
                     'fatti_10': f10.get(m, 0), 'fatti_60': f60.get(m, 0), 'fatti_24': f24.get(m, 0), 'errori_24': e24.get(m, 0),
                     'al_minuto': round(ritmo[m], 2), 'fonte_ritmo': fonte_ritmo[m], 'durata_media': durata[m],
                     'eta_secondi': eta})
    eta_tot = max([t['eta_secondi'] for t in tipi] or [0])

    # --- per comune: registri e pagine (lavori_comuni), più coda, fatti 24 ore, posizione in coda e fine stimata
    comuni = []
    try:
        base = _comuni(user)['comuni'] if user is not None else []
    except Exception:
        log.exception('goocr: cruscotto, conteggi per comune non disponibili')
        base = []
    ritmo_tras = ritmo.get('core.tasks.transcribe') or 0
    for c in base:
        q = coda_comune.get(c['nome'], {})
        n_coda = q.get('n', 0)
        posizione = None
        if q.get('ultimo') is not None:
            # i lavori sono serviti in ordine di accodamento: la posizione dell'ultimo lavoro del comune dice quando finisce
            posizione = in_coda.filter(queued_at__lte=q['ultimo']).count()
        eta = int(posizione / ritmo_tras * 60) if posizione and ritmo_tras else None
        in_corso_c = sum(1 for x in corso if x['comune'] == c['nome'])
        if in_corso_c:
            stato = 'al lavoro'
        elif n_coda:
            stato = 'in attesa'
        elif c['pagine'] and c['trascritte'] >= c['pagine'] and c['indicizzate'] >= c['pagine']:
            stato = 'completo'
        else:
            stato = 'fermo'
        comuni.append({'id': c['id'], 'comune': c['nome'], 'registri': c['registri'], 'pagine': c['pagine'],
                       'segmentate': c['segmentate'], 'trascritte': c['trascritte'], 'indicizzate': c['indicizzate'],
                       'corrette': c.get('corrette', 0), 'in_corso': in_corso_c, 'in_coda': n_coda,
                       'fatti_24': fatti_comune_24.get(c['nome'], 0), 'posizione': posizione, 'eta_secondi': eta,
                       'stato': stato})

    # --- errori delle ultime 24 ore raggruppati per messaggio
    gruppi = {}
    for m, msg, com, doc, quando in (lav.filter(workflow_state=2, done_at__gte=ora - timedelta(hours=24))
                                     .order_by('-done_at')
                                     .values_list('method', 'messages', 'document__project__name', 'document__name', 'done_at')[:500]):
        testo = _ultima_riga(msg) or '(senza messaggio)'
        k = (TIPI.get(m, m), testo[:100])
        g = gruppi.setdefault(k, {'tipo': k[0], 'messaggio': testo, 'n': 0, 'comuni': collections.Counter(), 'ultimo': None, 'registro': doc or ''})
        g['n'] += 1
        g['comuni'][com or 'Senza comune'] += 1
        if g['ultimo'] is None or quando > g['ultimo']:
            g['ultimo'] = quando
    errori = sorted(({'tipo': g['tipo'], 'messaggio': g['messaggio'], 'n': g['n'], 'registro': g['registro'],
                      'comuni': ', '.join(f'{c} ({n})' for c, n in g['comuni'].most_common(4)),
                      'ultimo': g['ultimo'].isoformat() if g['ultimo'] else ''} for g in gruppi.values()),
                    key=lambda g: -g['n'])

    # --- ultimi lavori finiti (fatti o in errore)
    ultimi = []
    for r in (lav.filter(workflow_state__in=(2, 3), done_at__isnull=False).order_by('-done_at')
              .values('pk', 'method', 'workflow_state', 'started_at', 'done_at', 'document__name',
                      'document__project__name', 'document_part__order', 'messages')[:40]):
        d = (r['done_at'] - r['started_at']).total_seconds() if r['started_at'] else None
        ultimi.append({'id': r['pk'], 'quando': r['done_at'].isoformat(), 'tipo': TIPI.get(r['method'], r['method']),
                       'esito': 'errore' if r['workflow_state'] == 2 else 'fatto', 'comune': r['document__project__name'] or '',
                       'registro': r['document__name'] or '', 'pagina': (r['document_part__order'] or 0) + 1,
                       'durata': round(d) if d is not None else None, 'messaggio': _ultima_riga(r['messages'])})

    # --- indice: ultimi run
    runs = []
    try:
        from .models import RunIndice
        for x in RunIndice.objects.select_related('documento').order_by('-inizio')[:8]:
            runs.append({'registro': x.documento.name, 'inizio': x.inizio.isoformat(), 'fine': x.fine.isoformat() if x.fine else '',
                         'esito': x.esito, 'creati': x.creati, 'manuali': x.manuali, 'rimossi': x.rimossi})
    except Exception:
        pass

    n_corso, n_coda = len(corso), sum(coda_tipo.values())
    return {
        'quando': time.time(), 'calcolo_secondi': round(time.time() - t0, 2), 'ogni_secondi': OGNI,
        'in_corso': n_corso, 'in_coda': n_coda, 'eta_secondi': eta_tot if (n_corso or n_coda) else None,
        'fatti_60': sum(f60.values()), 'fatti_24': sum(f24.values()), 'errori_24': sum(e24.values()),
        'adesso': corso, 'tipi': tipi, 'comuni': comuni, 'errori': errori, 'ultimi': ultimi, 'indice': runs,
        'code': _code_redis(), 'concorrenza': conc, 'macchina': cache.get('elparet:macchina') or {}, 'tempi_medi': _tempi_medi(),
    }


def aggiorna():
    """Calcola e salva in cache (chiamata dal task periodico). Restituisce i secondi impiegati."""
    dati = calcola()
    cache.set(CHIAVE, dati, OGNI * 5)      # resta leggibile anche se il worker si ferma per qualche minuto
    return dati['calcolo_secondi']


def _richiedi():
    """Nessun dato in cache (primo avvio o worker fermo): chiede un calcolo, una volta ogni due minuti."""
    if cache.add(CHIAVE + ':richiesto', 1, OGNI):
        try:
            from .tasks import cruscotto as task
            task.apply_async(queue='low-priority', expires=OGNI)
        except Exception:
            log.exception('goocr: impossibile accodare il calcolo del cruscotto')


@login_required
def cruscotto_json(request):
    """Solo cache: nessuna query. Il piè di pagina e la pagina Lavori leggono qui."""
    dati = cache.get(CHIAVE)
    if dati is None:
        _richiedi()
        return JsonResponse({'quando': None, 'in_corso': 0, 'in_coda': 0, 'eta_secondi': None})
    return JsonResponse(dati)


@login_required
def pagina(request):
    from .pagine import _storico_html
    from .ui import guscio
    corpo = (
        '<div class="col">'
        '<div class="row wrap"><h1 style="margin:0">Lavori</h1><span class="grow"></span>'
        '<span class="small muted" id="cr-quando">in attesa del primo calcolo…</span></div>'
        # che cosa sta facendo il sistema, in una frase
        '<div class="card flat" id="cr-frase" style="padding:12px 14px;font-size:15px">Il cruscotto si calcola ogni 2 minuti nel worker: la prima volta può volerci un attimo.</div>'
        '<div class="row wrap small" id="cr-macchina" style="gap:16px"></div>'
        # tre riquadri: adesso, in coda (quanto manca), fatto
        '<div class="row wrap" style="align-items:stretch;gap:12px">'
        '<div class="cr-tre"><div class="card flat cr-adesso" style="padding:10px 12px"><h2 class="cr-h">Adesso</h2><div id="cr-adesso"></div></div>'
        '<div class="card flat" style="padding:10px 12px"><h2 class="cr-h">Quanto manca</h2><div id="cr-coda"></div></div>'
        '<div class="card flat" style="padding:10px 12px"><h2 class="cr-h">Fatto</h2><div id="cr-fatto"></div></div></div>'
        '</div>'
        '<h2 class="cr-h">Per comune</h2><div class="small muted">Fine stimata: posizione dell\'ultimo lavoro del comune nella coda, al ritmo misurato di trascrizione.</div>'
        '<div class="card flat" style="padding:10px 12px"><div class="row wrap" style="gap:10px;align-items:center"><h2 class="cr-h" style="margin:0">Macchina e produzione</h2>'
        '<span class="grow"></span><span class="small muted" id="cr-storia-l"></span>'
        '<select id="cr-storia-r" class="small" style="font-size:12px"><option value="1h">ultima ora</option><option value="6h" selected>ultime 6 ore</option><option value="24h">24 ore</option><option value="7g">7 giorni</option><option value="1m">1 mese</option><option value="tutto">tutto</option></select></div>'
        '<div id="cr-fasi"></div><div class="card flat" style="padding:10px 12px;margin-bottom:10px"><h2 class="cr-h" style="margin:0">Tempo medio per fase</h2><div class="small muted">Secondi per pagina, mediana delle ultime 24 ore. Ordinate per dimensione.</div><div id="cr-torta" style="margin-top:6px"></div></div>'
        '<div class="card flat" id="cr-comuni"></div>'
        '<div id="cr-errori-box" style="display:none"><h2 class="cr-h">Errori delle ultime 24 ore</h2><div class="card flat" id="cr-errori"></div></div>'
        '<h2 class="cr-h">Ultimi lavori finiti</h2><div class="card flat" id="cr-ultimi"></div>'
        '<div id="cr-indice-box" style="display:none"><h2 class="cr-h">Indice: ultimi aggiornamenti</h2><div class="card flat" id="cr-indice"></div></div>'
        '<details><summary class="cr-h" style="cursor:pointer">Storico</summary><div>' + _storico_html(request.user) + '</div></details>'
        '<div class="row wrap small muted" style="margin-top:8px"><span>Manutenzione:</span>'
        '<button class="btn btn-o btn-s" id="riav"><span class="ms">restart_alt</span>Riavvio totale</button><span id="riav-s"></span></div>'
        '</div>'
        '<style>.cr-h{font-size:15px;margin:6px 0 4px}.cr-k{display:inline-block;min-width:70px;color:var(--mu)}'
        '.cr-riga{display:flex;gap:10px;align-items:center;padding:3px 0;border-top:1px solid var(--sel)}.cr-riga:first-child{border-top:0}'
        '.cr-st{display:inline-block;min-width:8px;height:8px;border-radius:4px;background:var(--p)}.cr-st.sosp{background:#d93025}'
        '.cr-bar{height:8px;background:var(--sel);border-radius:4px;overflow:hidden;flex:1 1 80px}.cr-bar div{height:8px;background:var(--p)}'
        '.cr-ok{color:#1e8e3e}.cr-err{color:#d93025}''.cr-tre{display:grid;grid-template-columns:minmax(440px,1.5fr) minmax(260px,1fr) minmax(260px,1fr);gap:12px;align-items:start}''.cr-adesso .cr-riga>span{white-space:nowrap}.cr-adesso .cr-riga>.grow{white-space:nowrap;min-width:0;flex:1 1 0}'
 "'.cr-tre>.card{min-width:0}.cr-adesso{overflow-x:auto}.cr-adesso .cr-riga{min-width:max-content}'"'@media (max-width:1000px){.cr-tre{grid-template-columns:1fr 1fr}.cr-adesso{grid-column:1 / -1}}''@media (max-width:640px){.cr-tre{grid-template-columns:1fr}}</style>')
    return guscio(request, 'Lavori', 'lavori', corpo, JS)


JS = r"""
(function(){
function el(i){return document.getElementById(i)}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function durata(s){if(s==null)return '—';s=Math.round(s);if(s<60)return s+' s';var m=Math.floor(s/60);if(m<60)return m+' min';var h=Math.floor(m/60);if(h<48)return h+' h '+(m%60)+' min';return Math.floor(h/24)+' g '+(h%24)+' h'}
function quando(iso){if(!iso)return '';var d=new Date(iso);return d.toLocaleString('it-IT',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}
function fine(s){if(s==null)return '';var d=new Date(Date.now()+s*1000);return d.toLocaleString('it-IT',{weekday:'short',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})}
function pct(a,b){return b?Math.round(100*a/b):0}
function num(n){return (n==null?0:n).toLocaleString('it-IT')}
var COMUNI=[{k:'comune',n:'Comune',cls:'b'},{k:'stato',n:'Stato'},{k:'registri',n:'Registri',cls:'num'},{k:'pagine',n:'Pagine',cls:'num'},
 {k:'segm',n:'Segmentate',cls:'num'},{k:'tras',n:'Trascritte',cls:'num'},{k:'ind',n:'Indicizzate',cls:'num'},{k:'corr',n:'Corrette a mano',cls:'num'},
 {k:'in_corso',n:'In corso',cls:'num'},{k:'in_coda',n:'In coda',cls:'num'},{k:'fatti_24',n:'Fatte 24 h',cls:'num'},{k:'posizione',n:'Posizione in coda',cls:'num'},{k:'fine',n:'Fine stimata'}];
var ERRORI=[{k:'tipo',n:'Lavoro'},{k:'n',n:'Quanti',cls:'num'},{k:'messaggio',n:'Messaggio',cls:'b'},{k:'comuni',n:'Comuni'},{k:'ultimo',n:'Ultimo',tipo:'data'}];
var ULTIMI=[{k:'quando',n:'Quando',tipo:'data'},{k:'tipo',n:'Lavoro'},{k:'esito',n:'Esito',html:function(r){return r.esito}},{k:'comune',n:'Comune'},{k:'registro',n:'Registro'},{k:'pagina',n:'Pag.',cls:'num'},{k:'durata',n:'Durata',cls:'num'},{k:'messaggio',n:'Messaggio',cls:'muted'}];
var INDICE=[{k:'inizio',n:'Inizio',tipo:'data'},{k:'registro',n:'Registro',cls:'b'},{k:'esito',n:'Esito'},{k:'creati',n:'Eventi',cls:'num'},{k:'manuali',n:'A mano',cls:'num'},{k:'rimossi',n:'Rimossi',cls:'num'},{k:'fine',n:'Fine',tipo:'data'}];
var tComuni=new ElTab(el('cr-comuni'),{cols:COMUNI,ordina:'comune',clic:function(){},pie:function(r){var s=function(k){return r.reduce(function(a,x){return a+(x[k]||0)},0)};var pg=s('pagine');
 return {comune:'<b>Totale</b>',registri:'<b>'+num(s('registri'))+'</b>',pagine:'<b>'+num(pg)+'</b>',segm:'<b>'+pct(s('_s'),pg)+'%</b>',tras:'<b>'+pct(s('_t'),pg)+'%</b>',ind:'<b>'+pct(s('_i'),pg)+'%</b>',corr:'<b>'+num(s('_c'))+'</b>',in_corso:'<b>'+num(s('in_corso'))+'</b>',in_coda:'<b>'+num(s('in_coda'))+'</b>',fatti_24:'<b>'+num(s('fatti_24'))+'</b>'}}});
var tErrori=new ElTab(el('cr-errori'),{cols:ERRORI,ordina:'n',dir:-1,clic:function(){}});
var tUltimi=new ElTab(el('cr-ultimi'),{cols:ULTIMI,ordina:'quando',dir:-1,clic:function(){}});
var tIndice=new ElTab(el('cr-indice'),{cols:INDICE,ordina:'inizio',dir:-1,clic:function(){}});
function frase(d){
 var t=(d.tipi||[]).filter(function(x){return x.in_corso||x.in_coda});
 if(!d.in_corso&&!d.in_coda)return 'Nessun lavoro in corso né in coda: il sistema è fermo. Nelle ultime 24 ore: '+num(d.fatti_24)+' lavori fatti'+(d.errori_24?', '+num(d.errori_24)+' errori':'')+'.';
 var att=(d.adesso||[]);var comuni={};att.forEach(function(a){comuni[a.comune]=1});var lc=Object.keys(comuni).filter(Boolean);
 var pezzi=t.map(function(x){return x.tipo.toLowerCase()+': '+num(x.in_coda)+' in coda'+(x.al_minuto?' a '+x.al_minuto.toLocaleString('it-IT',{maximumFractionDigits:1})+'/min ('+x.fonte_ritmo+')':'')+(x.eta_secondi?' → '+durata(x.eta_secondi):'')});
 return 'Sta facendo <b>'+att.length+' lavori</b>'+(lc.length?' su '+lc.join(', '):'')+' con '+d.concorrenza+' processo/i principali. '+pezzi.join(' · ')+'. <b>Fine stimata '+fine(d.eta_secondi)+' (~'+durata(d.eta_secondi)+')</b>, al ritmo attuale.'}
function macchina(m){if(!m||!m.quando){el('cr-macchina').innerHTML='';return}var r=function(k,v){return '<span><span class="muted">'+k+'</span> <b>'+v+'</b></span>'};
 var g=m.gpu?r('GPU',m.gpu.utilizzo+'%')+r('VRAM',m.gpu.vram_usata+'/'+m.gpu.vram_totale+' MB')+r('temp.',m.gpu.temperatura+' °C'):r('GPU','—');
 var ram=Math.round(m.ram_percento),col=ram>88?'cr-err':'';
 el('cr-macchina').innerHTML=r('CPU',Math.round(m.cpu)+'% di '+m.core)+r('carico',m.carico.join(' · '))+'<span class="'+col+'">'+r('RAM',m.ram_usata_mb+'/'+m.ram_totale_mb+' MB ('+ram+'%)')+'</span>'+r('swap',m.swap_usata_mb+' MB')+g}
el('cr-adesso').addEventListener('click',function(e){var r=e.target.closest('[data-parte]');if(r)location.href='/goocr/claude/pagina/'+r.dataset.parte+'/'});
function adesso(d){var a=d.adesso||[];if(!a.length){el('cr-adesso').innerHTML='<div class="muted">niente in corso</div>';return}
 el('cr-adesso').innerHTML=a.map(function(x){return '<div class="cr-riga"'+(x.parte?' style="cursor:pointer" data-parte="'+x.parte+'" title="Apri la pagina"':'')+'><span class="cr-st'+(x.sospeso?' sosp':'')+'" title="'+(x.sospeso?'in corso da oltre un\'ora: sospeso?':'')+'"></span><span style="min-width:92px">'+esc(x.tipo)+'</span><span class="b" style="min-width:110px;max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="'+esc(x.comune)+'">'+esc(x.comune)+'</span><span class="grow" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="'+esc(x.registro)+'">'+esc(x.registro)+' · p. '+x.pagina+'</span><span class="num muted small">'+durata(x.da_secondi)+'</span></div>'}).join('')}
function coda(d){var t=d.tipi||[];var mx=Math.max.apply(null,t.map(function(x){return x.in_coda}).concat([1]));
 var h=t.map(function(x){return '<div class="cr-riga"><span style="min-width:92px">'+esc(x.tipo)+'</span><div class="cr-bar"><div style="width:'+pct(x.in_coda,mx)+'%"></div></div><span class="num" style="min-width:60px"><b>'+num(x.in_coda)+'</b></span><span class="muted small" style="min-width:150px">'+(x.in_coda?(x.al_minuto?x.al_minuto.toLocaleString('it-IT',{maximumFractionDigits:1})+'/min · fine '+fine(x.eta_secondi):'ritmo ignoto'):'—')+'</span></div>'}).join('');
 var c=d.code||{};h+='<div class="small muted" style="margin-top:6px">Code Redis: '+Object.keys(c).map(function(k){return k+' '+num(c[k])}).join(' · ')+'</div>';
 el('cr-coda').innerHTML=h}
function fatto(d){var t=d.tipi||[];
 var h='<div class="cr-riga small muted"><span style="min-width:92px"></span><span class="num" style="min-width:56px">10 min</span><span class="num" style="min-width:56px">1 ora</span><span class="num" style="min-width:60px">24 ore</span><span class="num" style="min-width:60px">errori</span><span class="num grow">durata media</span></div>';
 h+=t.map(function(x){return '<div class="cr-riga"><span style="min-width:92px">'+esc(x.tipo)+'</span><span class="num" style="min-width:56px">'+num(x.fatti_10)+'</span><span class="num" style="min-width:56px">'+num(x.fatti_60)+'</span><span class="num" style="min-width:60px"><b>'+num(x.fatti_24)+'</b></span><span class="num '+(x.errori_24?'cr-err':'')+'" style="min-width:60px">'+num(x.errori_24)+'</span><span class="num grow muted">'+(x.durata_media!=null?durata(x.durata_media):'—')+'</span></div>'}).join('');
 el('cr-fatto').innerHTML=h}
function comuni(d){tComuni.dati((d.comuni||[]).map(function(c){return {id:c.id,comune:c.comune,stato:c.stato,registri:c.registri,pagine:c.pagine,
 segm:num(c.segmentate)+' ('+pct(c.segmentate,c.pagine)+'%)',tras:num(c.trascritte)+' ('+pct(c.trascritte,c.pagine)+'%)',ind:num(c.indicizzate)+' ('+pct(c.indicizzate,c.pagine)+'%)',corr:c.corrette,
 _s:c.segmentate,_t:c.trascritte,_i:c.indicizzate,_c:c.corrette,in_corso:c.in_corso,in_coda:c.in_coda,fatti_24:c.fatti_24,posizione:c.posizione==null?'':c.posizione,fine:c.eta_secondi!=null?fine(c.eta_secondi)+' (~'+durata(c.eta_secondi)+')':(c.in_coda?'':'—')}}))}
function errori(d){var e=d.errori||[];el('cr-errori-box').style.display=e.length?'':'none';tErrori.dati(e.map(function(x,i){return {id:i,tipo:x.tipo,n:x.n,messaggio:x.messaggio,comuni:x.comuni,ultimo:quando(x.ultimo)}}))}
function ultimi(d){tUltimi.dati((d.ultimi||[]).map(function(x){return {id:x.id,quando:quando(x.quando),tipo:x.tipo,esito:x.esito==='errore'?'<span class="cr-err">errore</span>':'<span class="cr-ok">fatto</span>',comune:x.comune,registro:x.registro,pagina:x.pagina,durata:durata(x.durata),messaggio:x.messaggio}}))}
function indice(d){var r=d.indice||[];el('cr-indice-box').style.display=r.length?'':'none';tIndice.dati(r.map(function(x,i){return {id:i,inizio:quando(x.inizio),registro:x.registro,esito:x.esito,creati:x.creati,manuali:x.manuali,rimossi:x.rimossi,fine:quando(x.fine)}}))}
function mostra(d){
 if(!d.quando){el('cr-quando').textContent='primo calcolo richiesto al worker: ricarico fra 20 s';setTimeout(carica,20000);return}
 var eta=Math.round((Date.now()/1000-d.quando)/60);el('cr-quando').textContent='dati di '+(eta<1?'meno di un minuto':eta+' min')+' fa · calcolati in '+d.calcolo_secondi+' s · ogni '+Math.round(d.ogni_secondi/60)+' min';
 el('cr-frase').innerHTML=frase(d);macchina(d.macchina);adesso(d);coda(d);fatto(d);comuni(d);errori(d);ultimi(d);indice(d)}
function carica(){fetch('/goocr/claude/cruscotto.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(mostra).catch(function(){})}
carica();setInterval(carica,60000);
/* storico: un riquadro per ogni fase automatica e uno per la macchina; legenda a sinistra con colore, nome e ultimo valore */
var STORIA_INT='6h';
var COLORI_MODO={gpu:'#8e44ad',cpu:'#b06000',auto:'#1a73e8'};
var ETICHETTA_MODO={gpu:'GPU',cpu:'CPU',auto:'automatico'};
var FASI_GRAFICI=[
 {id:'mac',titolo:'Macchina',unita:'%',max:100,serie:[{k:'cpu',n:'CPU',c:'#2e6fbf'},{k:'ram',n:'RAM',c:'#27ae60'},{k:'gpu',n:'GPU',c:'#8e44ad'},{k:'vram',n:'memoria GPU',c:'#e67e22'}]},
 {id:'rete',titolo:'1a · Rete neurale',unita:'/min',banda:'mod_rete',serie:[{k:'seg_gpu',n:'su GPU',c:'#8e44ad'},{k:'seg_cpu',n:'su CPU',c:'#b06000',calc:function(q){return q.seg!=null&&q.seg_gpu!=null?Math.max(0,q.seg-q.seg_gpu):null}}],nota:'La rete neurale gira su GPU o CPU secondo l\'impostazione: le due linee non vanno mai insieme.'},
 {id:'vett',titolo:'1b · Vettorizzazione',unita:'/min',serie:[{k:'seg',n:'su CPU (sempre)',c:'#16a085'}],nota:'La vettorizzazione gira sempre su CPU: ogni segmentazione passa di qui.'},
 {id:'pul',titolo:'2 · Pulizia pagina',unita:'/min',serie:[{k:'pul',n:'pagine pulite',c:'#16a085'}]},
 {id:'tra',titolo:'3 · Trascrizione',unita:'/min',banda:'mod_tra',serie:[{k:'tra_gpu',n:'su GPU',c:'#8e44ad'},{k:'tra_cpu',n:'su CPU',c:'#b06000',calc:function(q){return q.tra!=null&&q.tra_gpu!=null?Math.max(0,q.tra-q.tra_gpu):null}}],nota:'GPU e CPU non lavorano mai insieme: cambiando dispositivo in Impostazioni si vede il passaggio da una linea all\'altra.'},
 {id:'ind',titolo:'4 · Indicizzazione',unita:'/min',serie:[{k:'ind',n:'pagine indicizzate',c:'#c0392b'}]},
 {id:'conv',titolo:'Conversione (prima della segmentazione)',unita:'/min',serie:[{k:'conv',n:'immagini convertite',c:'#2e6fbf'}]},
 {id:'proc',titolo:'Processi dei worker',unita:'',serie:[{k:'proc',n:'processi attivi',c:'#2e6fbf'}],nota:'Processi di tutti i worker (somma delle code).'},
 {id:'thr',titolo:'Thread interni',unita:'',serie:[{k:'thr',n:'thread',c:'#b06000'}],nota:'Thread interni di tutti i worker: PyTorch e Kraken ne aprono molti per processo.'}
];
function asseTempo(da,fine){var d2=function(n){return (n<10?'0':'')+n};
 var f=function(t){var d=new Date(t*1000);var lungo=(STORIA_INT==='1m'||STORIA_INT==='tutto');
  return lungo?d2(d.getDate())+'/'+d2(d.getMonth()+1)+'/'+String(d.getFullYear()).slice(2):d2(d.getDate())+'/'+d2(d.getMonth()+1)+' '+d2(d.getHours())+':'+d2(d.getMinutes())};
 var out=[];for(var i=0;i<=5;i++){out.push({x:i/5,t:f(da+(fine-da)*i/5)})}return out}
function disegnaGrafico(punti,serie,max,unita,da,fine,banda){
 var W=760,H=160,L=44,R=8,T=8,B=22,x=function(t){return L+(t-da)/(fine-da)*(W-L-R)},y=function(v){return T+(1-v/max)*(H-T-B)};
 var svg='<svg viewBox="0 0 '+W+' '+H+'" style="width:100%;height:auto;display:block;font:11px Roboto,system-ui,sans-serif">';
 if(banda)punti.forEach(function(q,i){var m=q[banda];if(!m||!COLORI_MODO[m])return;var x0=x(q.t),x1=i+1<punti.length?x(punti[i+1].t):x(fine);svg+='<rect x="'+x0.toFixed(1)+'" y="'+T+'" width="'+Math.max(1,x1-x0).toFixed(1)+'" height="'+(H-T-B)+'" fill="'+COLORI_MODO[m]+'" fill-opacity="0.13"/>'});
 [0,.25,.5,.75,1].forEach(function(f){var v=max*f;svg+='<line x1="'+L+'" x2="'+(W-R)+'" y1="'+y(v)+'" y2="'+y(v)+'" stroke="var(--ln)" stroke-width="1"/><text x="'+(L-6)+'" y="'+(y(v)+4)+'" text-anchor="end" fill="var(--mu)">'+(+v.toFixed(max<=10?1:0))+unita+'</text>'});
 serie.forEach(function(s){var seg=[],cur=[];
  punti.forEach(function(q){var v=s.calc?s.calc(q):q[s.k];if(v==null){if(cur.length)seg.push(cur);cur=[];return}cur.push(x(q.t).toFixed(1)+','+y(Math.min(v,max)).toFixed(1))});if(cur.length)seg.push(cur);
  seg.forEach(function(c){svg+='<polyline fill="none" stroke="'+s.c+'" stroke-width="'+(c.length===1?0:1.8)+'" points="'+c.join(' ')+'"/>'+(c.length===1?'<circle cx="'+c[0].split(',')[0]+'" cy="'+c[0].split(',')[1]+'" r="2.5" fill="'+s.c+'"/>':'')})});
 asseTempo(da,fine).forEach(function(e){var xx=L+e.x*(W-L-R);svg+='<text x="'+xx.toFixed(1)+'" y="'+(H-5)+'" text-anchor="'+(e.x===0?'start':e.x===1?'end':'middle')+'" fill="var(--mu)">'+e.t+'</text>'});
 return svg+'</svg>'}
function riquadroFase(f){var id='cr-f-'+f.id;if(!document.getElementById(id)){var d=document.createElement('div');d.className='card flat';d.id=id;d.style.padding='10px 12px';d.style.marginBottom='10px';
  d.innerHTML='<div class="row wrap" style="gap:8px;align-items:baseline"><b>'+f.titolo+'</b><span class="small muted" id="'+id+'-u"></span></div>'+(f.nota?'<div class="small muted" style="margin:2px 0 6px">'+f.nota+'</div>':'')
   +'<div style="display:flex;gap:12px;align-items:flex-start;margin-top:6px"><div id="'+id+'-l" style="flex:0 0 170px;font-size:12px"></div><div id="'+id+'-g" style="flex:1 1 auto;min-width:0"></div></div>';
  el('cr-fasi').appendChild(d)}return id}
function storia(){fetch('/goocr/claude/macchina/storia.json?intervallo='+STORIA_INT,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 var p=d.punti||[],fine=Date.now()/1000,da=p.length?Math.min(p[0].t,fine-60):fine-3600;if(STORIA_INT==='1h')da=fine-3600;
 FASI_GRAFICI.forEach(function(f){var id=riquadroFase(f),ult=p[p.length-1]||{};
  var legenda=f.serie.map(function(s){var v=s.calc?(ult.tra!=null||ult.seg!=null||ult.cpu!=null?s.calc(ult):null):ult[s.k];
    return '<div style="display:flex;align-items:center;gap:6px;margin:3px 0"><i style="display:inline-block;width:14px;height:4px;border-radius:2px;background:'+s.c+'"></i><span>'+s.n+'</span><span class="num muted" style="margin-left:auto;padding-left:8px">'+(v==null?'—':(+v).toFixed(f.max?0:1)+(f.unita==='%'?'%':''))+'</span></div>'}).join('');
  el(id+'-l').innerHTML=legenda;
  el(id+'-u').textContent=f.unita==='%'?'':'pagine '+f.unita.replace('/','')+' · ultimo campione '+(ult.t?new Date(ult.t*1000).toLocaleTimeString('it-IT'):'—');
  if(!p.length){el(id+'-g').innerHTML='<div class="muted small">Nessun campione ancora.</div>';return}
  var max=f.max||Math.max(10,Math.ceil(Math.max.apply(null,p.map(function(q){return Math.max.apply(null,f.serie.map(function(s){var v=s.calc?s.calc(q):q[s.k];return v==null?0:v}))}))*1.25));
  el(id+'-g').innerHTML=disegnaGrafico(p,f.serie,max,f.unita==='%'?'%':'',da,fine,f.banda)+(f.banda?'<div class="small" style="margin-top:4px">Sfondo: '+['gpu','cpu','auto'].map(function(k){return '<span style="display:inline-block;width:10px;height:10px;background:'+COLORI_MODO[k]+';opacity:.5;margin:0 4px 0 10px;vertical-align:middle"></span>'+ETICHETTA_MODO[k]}).join('')+' (impostazione di quel momento)</div>':'')});
 })}
el('cr-storia-r').onchange=function(){STORIA_INT=this.value;storia()};
var NOMI_TEMPI={rete:'1a Rete neurale',vett:'1b Vettorizzazione',pul:'2 Pulizia',tras:'3 Trascrizione',indice:'4 Indicizzazione'};
var COLORI_TEMPI={rete:'#8e44ad',vett:'#b06000',pul:'#16a085',tras:'#1a73e8',indice:'#c0392b'};
function torta(t){var v=Object.keys(t||{}).filter(function(k){return t[k]!=null&&NOMI_TEMPI[k]}).map(function(k){return {k:k,s:+t[k]}}).sort(function(a,b){return b.s-a.s});
 if(!v.length){el('cr-torta').innerHTML='<span class="muted small">Nessuna misura ancora.</span>';return}
 var tot=v.reduce(function(a,x){return a+x.s},0)||1,cx=90,cy=90,r=80,ang=-Math.PI/2,svg='<svg viewBox="0 0 180 180" style="width:180px;height:180px;flex:0 0 180px">';
 v.forEach(function(x){var f=x.s/tot,a2=ang+f*2*Math.PI,l=f>.5?1:0;var p1=[cx+r*Math.cos(ang),cy+r*Math.sin(ang)],p2=[cx+r*Math.cos(a2),cy+r*Math.sin(a2)];
  svg+='<path d="M'+cx+','+cy+' L'+p1[0].toFixed(1)+','+p1[1].toFixed(1)+' A'+r+','+r+' 0 '+l+' 1 '+p2[0].toFixed(1)+','+p2[1].toFixed(1)+' Z" fill="'+COLORI_TEMPI[x.k]+'"/>';ang=a2});
 svg+='</svg>';
 var leg=v.map(function(x){return '<div style="display:flex;align-items:center;gap:6px;margin:3px 0"><i style="display:inline-block;width:14px;height:10px;border-radius:2px;background:'+COLORI_TEMPI[x.k]+'"></i><span>'+NOMI_TEMPI[x.k]+'</span><span class="num" style="margin-left:auto;padding-left:14px"><b>'+(x.s<1?x.s.toFixed(2):x.s.toFixed(1))+' s</b> · '+Math.round(100*x.s/tot)+'%</span></div>'}).join('');
 el('cr-torta').innerHTML='<div style="display:flex;gap:18px;align-items:center;flex-wrap:wrap">'+svg+'<div style="flex:1 1 260px;min-width:220px">'+leg+'</div></div>'}
function aggiornaTorta(){fetch('/goocr/claude/cruscotto.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){torta(d.tempi_medi)}).catch(function(){})}
aggiornaTorta();setInterval(aggiornaTorta,60000);

storia();setInterval(storia,30000);
el('riav').onclick=function(){if(!confirm('Riavviare tutti i servizi di elParet? I lavori in corso si fermano.'))return;
 ELP.post('/goocr/claude/riavvio/',{azione:'chiedi'}).then(function(x){el('riav-s').textContent=x.in_attesa?'riavvio richiesto: attendi lo script sul server':''})};
})();
"""
