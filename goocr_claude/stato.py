"""goocr: pannello di avanzamento dei lavori (segmentazione, trascrizione, addestramento...).

- /goocr/claude/stato.json      riepilogo del lotto in corso per l'utente
- /goocr/claude/stato/<id>.json registro completo di un lavoro
- PannelloMiddleware            aggiunge il pannello in fondo a ogni pagina HTML
"""
import re
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Min
from django.http import Http404, JsonResponse
from django.utils import timezone

NOMI = {
    'segment': 'Segmentazione', 'transcribe': 'Trascrizione', 'indicizza': 'Indicizzazione', 'pulizia': 'Pulizia pagina', 'train': 'Addestramento',
    'train_from_collection': 'Addestramento', 'segtrain': 'Addestramento segmentazione',
    'segtrain_from_collection': 'Addestramento segmentazione', 'convert': 'Conversione immagine',
    'lossless_compression': 'Compressione immagine', 'generate_part_thumbnails': 'Miniature',
    'recalculate_masks': 'Calcolo maschere', 'document_export': 'Esportazione',
    'document_import': 'Importazione', 'forced_align': 'Allineamento', 'align': 'Allineamento',
    'qualify_model': 'Analisi modello', 'replace_line_transcriptions_text': 'Sostituzione testo',
}
STATI = {0: 'in coda', 1: 'in corso', 2: 'errore', 3: 'fatto', 4: 'annullato'}
FINALI = (2, 3, 4)


def _nome(r):
    m = (r.method or '').rsplit('.', 1)[-1]
    return NOMI.get(m, r.label or m or 'Lavoro')


def _ultima_riga(testo):
    righe = [x for x in (testo or '').strip().splitlines() if x.strip()]
    return righe[-1][:160] if righe else ''


def _durata_media(qs):
    durate = [(r.done_at - r.started_at).total_seconds() for r in qs
              if r.done_at and r.started_at and r.done_at > r.started_at]
    return sum(durate) / len(durate) if durate else None


ADDESTRAMENTI = ('core.tasks.train', 'core.tasks.segtrain', 'core.tasks.train_from_collection', 'core.tasks.segtrain_from_collection')
LAG = 10   # kraken si ferma dopo ~10 epoche senza miglioramento (valore predefinito; la fine è una stima)


def _addestramenti(user):
    """Epoca e precisione dei modelli in addestramento; la storia delle epoche resta in cache per stimare la fine."""
    from django.core.cache import cache
    from core.models import OcrModel
    out = []
    for m in OcrModel.objects.filter(owner=user, training=True):
        ep = getattr(m, 'training_epoch', None) or 0
        acc = getattr(m, 'training_accuracy', None)
        k = f'elparet:epoche:{m.pk}'
        st = cache.get(k) or {}
        if acc is not None:
            st[str(ep)] = float(acc)
            cache.set(k, st, 7 * 86400)
        if st:
            best_ep, best = max(((int(e), a) for e, a in st.items()), key=lambda x: (x[1], -x[0]))
        else:
            best_ep, best = ep, acc or 0
        pc = lambda a: (a * 100 if a is not None and a <= 1 else a)
        stima = max(ep + 1, best_ep + LAG)
        out.append({'modello': m.name, 'epoca': ep, 'stima': stima, 'percento': round(100 * ep / stima),
                    'precisione': pc(acc), 'migliore': pc(best), 'epoca_migliore': best_ep})
    return out


def _indice(user):
    from .indice_auto import situazione
    return situazione(user)


def _numeri(request, tutti, base, inizio, ora):
    """I numeri del riepilogo (piè di pagina e pagina Lavori) con conteggi e somme fatti dal database.
    Stessi numeri di _stato, ma senza caricare i lavori: il lotto può contare centinaia di migliaia di righe."""
    from datetime import timedelta as td
    from django.db.models import Count, DateTimeField, DurationField, ExpressionWrapper, F, Sum, Value
    from django.db.models.functions import Coalesce, Greatest
    from .lavori_comuni import TIPO, _concorrenza, _tempi
    tempi, conc = _tempi(), _concorrenza()

    def media_di(metodo):
        return tempi.get(TIPO.get(metodo), 60)

    # conteggi per stato e per tipo di lavoro (poche decine di combinazioni, non righe)
    per_stato, per_metodo = {}, {}
    for x in base.order_by().values('workflow_state', 'method').annotate(n=Count('pk')):
        per_stato[x['workflow_state']] = per_stato.get(x['workflow_state'], 0) + x['n']
        per_metodo[(x['workflow_state'], x['method'])] = x['n']
    totale = sum(per_stato.values())
    fatti = sum(n for s, n in per_stato.items() if s in FINALI)
    in_corso_n, in_coda_n, errori = per_stato.get(1, 0), per_stato.get(0, 0), per_stato.get(2, 0)
    rimanenti = in_corso_n + in_coda_n

    # i lavori in corso sono pochi: li leggo uno per uno (sospesi = in corso da oltre un'ora)
    corso = list(base.filter(workflow_state=1).values_list('pk', 'method', 'started_at'))
    sospesi = {pk for pk, _, st in corso if st and (ora - st).total_seconds() > 3600}
    vivi = [(pk, m, st) for pk, m, st in corso if pk not in sospesi]

    stima_coda = sum(n * media_di(m) for (s, m), n in per_metodo.items() if s == 0)
    stima_vivi = sum(max(media_di(m) - ((ora - st).total_seconds() if st else 0), 5) for _, m, st in vivi)
    stima_tot = int((stima_coda + stima_vivi) / conc)

    eta = None
    if rimanenti:
        trascorso = (ora - inizio).total_seconds()
        if fatti:
            eta = trascorso / fatti * rimanenti
        else:  # nessun lavoro finito nel lotto: media storica per tipo di lavoro
            stime, medie = [], {}
            def media_storica(m):
                if m not in medie:
                    medie[m] = _durata_media(tutti.filter(method=m, workflow_state=3)
                                             .exclude(started_at=None).order_by('-done_at')[:20])
                return medie[m]
            for _, m, st in corso:
                media = media_storica(m)
                if media is not None:
                    gia = (ora - st).total_seconds() if st else 0
                    stime.append(max(media - gia, 5))
            for (s, m), n in per_metodo.items():
                if s == 0:
                    media = media_storica(m)
                    if media is not None:
                        stime.extend([max(media, 5)] * n)
            if stime:
                eta = sum(stime) / max(1, in_corso_n or 1)

    # somme: tempo lavorato (senza i sospesi) e tempo stimato, calcolati nel database
    durata = ExpressionWrapper(Coalesce('done_at', Value(ora), output_field=DateTimeField()) - F('started_at'),
                               output_field=DurationField())
    lav = base.filter(started_at__isnull=False)
    if sospesi:
        lav = lav.exclude(pk__in=list(sospesi))
    lavorato = lav.aggregate(s=Sum(Greatest(durata, Value(td(0), output_field=DurationField()))))['s']
    stimato = sum(n * media_di(m) for (s, m), n in per_metodo.items())

    return {
        'totale': totale, 'fatti': fatti, 'in_corso': in_corso_n, 'in_coda': in_coda_n,
        'errori': errori,
        'percento': round(100 * fatti / totale) if totale else 0,
        'eta_secondi': stima_tot if (in_coda_n or vivi) else None,
        'trascorso_secondi': int((ora - inizio).total_seconds()) if inizio else None,
        'lavori': [],   # l'elenco (limitato) lo aggiunge _stato per n > 1
        'totale_lavori': totale,
        'somme': {'lavori': totale, 'in_corso': in_corso_n, 'in_coda': in_coda_n, 'fatti': fatti,
                  'errori': errori, 'stima_secondi': stima_tot,
                  'lavorato': int(lavorato.total_seconds()) if lavorato else 0,
                  'stimato': int(stimato)},
        'addestramenti': _addestramenti(request.user),
        'indice': _indice(request.user),
        'sospesi': sorted(sospesi),
    }


@login_required
def stato(request):
    """Riepilogo per il piè di pagina (n=1) tenuto 20 s in cache per utente: il calcolo completo costa, il contatore non ha bisogno di essere al secondo."""
    import json
    from .cachelock import una_volta
    if request.GET.get('n') != '1':
        return _stato(request)
    # un solo thread calcola; gli altri aspettano il risultato (cachelock.py)
    dati = una_volta(f'elparet:stato1:{request.user.pk}', lambda: json.loads(_stato(request).content), 20)
    return JsonResponse(dati)


def _stato(request):
    """Numeri dal database (_numeri) più, per n > 1, un elenco limitato: in corso, primi n in coda, errori,
    finiti negli ultimi 10 minuti. Prima si caricava l'intero lotto in oggetti Python: il 16/11 erano 765.000
    righe, 78 secondi e 3,6 GB per una richiesta."""
    from reporting.models import TaskReport
    try:
        n = max(1, min(2000, int(request.GET.get('n', 500))))
    except ValueError:
        n = 500
    ora = timezone.now()
    tutti = TaskReport.objects.filter(user=request.user)
    # gli addestramenti hanno la loro pagina (Addestramento): qui solo segmentazione, trascrizione, indice, ecc.
    tutti_lavori = tutti.exclude(method__in=ADDESTRAMENTI)
    attivi = tutti_lavori.filter(workflow_state__in=(0, 1))
    if attivi.exists():
        # il lotto comincia al più vecchio lavoro ancora attivo, ma non oltre 24 ore fa: altrimenti con una coda
        # lunga abbraccia giorni e centinaia di migliaia di lavori finiti (ogni conteggio era una scansione completa)
        inizio = max(attivi.aggregate(m=Min('queued_at'))['m'], ora - timedelta(hours=24))
        base = tutti_lavori.filter(queued_at__gte=inizio)
    else:
        inizio = None
        base = tutti_lavori.filter(done_at__gte=ora - timedelta(minutes=10))
    numeri = _numeri(request, tutti, base, inizio, ora)
    if n == 1:
        return JsonResponse(numeri)

    sel = base.select_related('document__project')
    in_corso = list(sel.filter(workflow_state=1).order_by('started_at'))
    in_coda = list(sel.filter(workflow_state=0).order_by('queued_at')[:n])
    errori = list(sel.filter(workflow_state=2).order_by('-done_at')[:n])
    fatti = list(sel.filter(workflow_state__in=(3, 4), done_at__gte=ora - timedelta(minutes=10)).order_by('-done_at')[:200])
    sospesi = set(numeri.pop('sospesi'))
    in_corso_vivi = [r for r in in_corso if r.pk not in sospesi]
    addestr = numeri['addestramenti']

    # stima per lavoro: secondi medi per pagina e posizione in coda; conta i lavori in parallelo
    from .lavori_comuni import TIPO, _concorrenza, _tempi
    tempi, conc = _tempi(), _concorrenza()

    def media_di(r):
        return tempi.get(TIPO.get(r.method), 60)
    stima = {}
    for i, r in enumerate(in_coda):
        stima[r.pk] = (i + 1) * media_di(r) / conc
    for r in in_corso_vivi:
        gia = (ora - r.started_at).total_seconds() if r.started_at else 0
        stima[r.pk] = max(media_di(r) - gia, 5)

    def voce(r):
        extra = {}
        if r.workflow_state == 1 and _nome(r).startswith('Addestramento') and addestr:
            a = addestr[0]
            extra = {'avanzamento': f"epoca {a['epoca']} di ~{a['stima']} (stima)", 'percento': a['percento'],
                     'log': (f"precisione {a['precisione']:.1f}% · migliore {a['migliore']:.1f}% all'epoca {a['epoca_migliore']}"
                             if a['precisione'] is not None else 'prima epoca in corso') + f" · {a['modello']}"}
        lavorato = ((r.done_at or ora) - r.started_at).total_seconds() if r.started_at else 0   # tempo di lavoro, non di attesa
        return {'id': r.pk, 'nome': _nome(r), 'stato': 'sospeso' if r.pk in sospesi else STATI.get(r.workflow_state, '?'), 'stima_secondi': (int(stima[r.pk]) if r.pk in stima else None),
                'codice': r.workflow_state, 'documento': r.document.name if r.document_id else '',
                'comune': (r.document.project.name if r.document_id and r.document.project_id else ''),
                'lavorato': None if r.pk in sospesi else int(max(lavorato, 0)), 'stimato': int(media_di(r)), 'log': _ultima_riga(r.messages), 'avanzamento': '', 'percento': None, **extra}

    numeri['lavori'] = [voce(r) for r in in_corso + in_coda + errori + fatti]
    numeri['mostrati'] = {'in_corso': len(in_corso), 'in_coda': len(in_coda), 'errori': len(errori), 'fatti': len(fatti)}
    return JsonResponse(numeri)


@login_required
def registro(request, pk):
    from reporting.models import TaskReport
    try:
        r = TaskReport.objects.get(pk=pk, user=request.user)
    except TaskReport.DoesNotExist:
        raise Http404
    return JsonResponse({'id': r.pk, 'nome': _nome(r), 'stato': STATI.get(r.workflow_state, '?'),
                         'messaggi': r.messages or '(nessun messaggio)'})


PANNELLO = r"""
<style>
#gt .eltab table{border-collapse:collapse;width:100%}
#gt .eltab th{text-align:left;padding:2px 6px 16px;position:sticky;top:0;z-index:2;background:#5f6368;color:#fff;font-weight:500;vertical-align:bottom}
#gt .eltab td{padding:2px 6px;border-top:1px solid #dadce0;border-left:1px solid #dadce0;white-space:nowrap}
#gt .eltab .thb{display:block;border:0;background:none;padding:0;font:inherit;color:inherit;cursor:pointer;text-align:left}
#gt .eltab .fbtn{position:absolute;right:4px;bottom:2px;cursor:pointer;border:1px solid rgba(255,255,255,.35);background:transparent;color:#fff;border-radius:4px;padding:0 4px;font-size:10px;line-height:14px}
#gt .eltab .fbtn.on{background:#fff;color:#5f6368}
</style>

<div id="gt" style="position:fixed;left:10px;bottom:10px;z-index:99998;width:calc(100vw - 340px);min-width:420px;
font:12px Roboto,system-ui,sans-serif;background:#fff;color:#202124;border-radius:8px;box-shadow:0 2px 10px rgba(0,0,0,.3);overflow:hidden;display:none">
 <div id="gt-h" style="padding:4px 8px;cursor:pointer;display:flex;gap:10px;align-items:center;background:#3c4043;color:#f1f3f4">
  <b id="gt-t" style="flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Tabella</b>
  <button id="gt-s" style="display:none;border:0;border-radius:12px;padding:1px 10px;background:#f1f3f4;color:#202124;font:500 12px Roboto,system-ui;cursor:pointer" title="Cancella le righe della colonna della pagina accanto (attaccate al bordo) e aggiorna l'archivio">&#9986; <span id="gt-sn"></span></button>
  <button id="gt-i" style="border:0;border-radius:12px;padding:1px 10px;background:#f1f3f4;color:#202124;font:500 12px Roboto,system-ui;cursor:pointer" title="Pagina di interesse (probabili persone del tuo albero): segna con una nota">&#9734; interesse</button>
  <a id="gt-d" href="#" style="white-space:nowrap;color:#f1f3f4">CSV registro</a>
  <a href="/goocr/claude/tabella/" target="_blank" style="white-space:nowrap;color:#f1f3f4">altri CSV</a>
  <select id="gt-pos" title="Disposizione della tabella" style="font:12px Roboto,system-ui;padding:0 2px;border-radius:4px">
   <option value="sotto">tabella sotto</option><option value="destra">tabella a destra</option><option value="mini">tabella chiusa</option></select>
 </div>
 <div id="gt-b" style="display:none;max-height:34vh;overflow:auto;border-top:1px solid #ddd"></div>
</div>
<script>
(function(){
 var rx=/^\/document\/(\d+)\/part\/(\d+)\/edit/, ultima='', aperta=true;
 try{aperta=localStorage.getItem('gt-aperta')!=='0'}catch(e){}
 function el(i){return document.getElementById(i)}
 function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
 function carica(){
  var m=location.pathname.match(rx); if(!m){el('gt').style.display='none';return}
  if(m[2]===ultima)return; ultima=m[2]; el('gt').style.display='block';
  var su='/documenti/'+m[1]+'/pagina/'+m[2]+'/striscia.json';
  var ck=function(){return (document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||''};
  fetch('/interesse/segna.json?parte='+m[2],{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(x){var b=el('gt-i');
   function mostra(){b.innerHTML=x.manuale==='si'?'&#9733; segnata'+(x.nota?': '+esc(x.nota.slice(0,40)):''):x.manuale==='no'?'&#10005; esclusa':(x.stelle?x.stelle+' interesse':'&#9734; interesse');b.title=(x.motivo||'')+(x.nota?' · nota: '+x.nota:'')}
   mostra();b.onclick=function(e){e.stopPropagation();var n=prompt('Pagina di interesse: perché è importante? (vuoto = togli il segno)'+(x.motivo?'\n\nAutomatico: '+x.motivo:''),x.nota||'');if(n===null)return;
    fetch('/interesse/segna.json',{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':ck(),'Content-Type':'application/json'},
     body:JSON.stringify(n.trim()?{parte:+m[2],manuale:'si',nota:n}:{parte:+m[2],manuale:'',nota:''})}).then(function(r){return r.json()}).then(function(y){x.manuale=y.manuale;x.nota=y.nota;mostra()})}}).catch(function(){});
  fetch(su,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(s){var b=el('gt-s');
   if(!s.n){b.style.display='none';return}
   el('gt-sn').textContent='Togli '+s.n+' righe della pagina accanto ('+s.lato+')';b.style.display='inline-block';
   b.onclick=function(e){e.stopPropagation();if(!confirm('Cancellare le '+s.n+' righe attaccate al bordo '+s.lato+'? Non si può annullare.'))return;
    var c=(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||'';b.disabled=true;el('gt-sn').textContent='tolgo e aggiorno l\u2019archivio…';
    fetch(su,{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':c,'Content-Type':'application/json'},body:'{}'}).then(function(r){return r.json()}).then(function(x){alert(x.messaggio);location.reload()})}}).catch(function(){});
  el('gt-d').href='/goocr/claude/tabella/documento/'+m[1]+'.csv';
  fetch('/goocr/claude/tabella/pagina/'+m[2]+'.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
   var av=d.righe.filter(function(r){return r.avvisi}).length;
   el('gt-t').innerHTML='&#9638; Tabella &middot; pagina '+d.pagina+' &middot; '+(d.fonte==='indice'?d.righe.length+' voci'+(av?' &middot; '+av+' con note':''):'atti: estrazione dei dati in arrivo');
   if(d.fonte!=='indice'||!d.righe.length){el('gt-b').innerHTML='<div style="padding:6px 8px;color:#666">'+(d.fonte==='indice'?'Nessuna voce trovata in questa pagina.':'Per gli atti la tabella arriverà con la fase di estrazione (nome, genitori, età, professione...).')+'</div>';}
   else{
    var c=[['cognome','Cognome'],['nomi','Nomi'],['padre','Padre'],['coniuge_cognome','Coniuge'],['coniuge_nomi','Nomi coniuge'],['data_iso','Data'],['foglio','Fog.'],['atto','Atto'],['avvisi','Note']];
    if(d.tipo!=='matrimonio')c=c.filter(function(x){return x[0].indexOf('coniuge')<0});
    /* ElTab c'è perché la barra di elParet (che lo contiene) è inserita in ogni pagina dove c'è questo pannello;
       il suo stile vale solo dentro #elp, quindi le regole essenziali sono nello <style> del pannello (#gt .eltab) */
    if(typeof ElTab!=='function'){el('gt-b').innerHTML='<div style="padding:6px 8px;color:#666">Tabella non disponibile: ricarica la pagina.</div>';}
    else{
     var box=document.createElement('div');box.dataset.alt='no';el('gt-b').innerHTML='';el('gt-b').appendChild(box);
     var t=new ElTab(box,{cols:c.map(function(x){return {k:x[0],n:x[1]}}),ordina:'pos',clic:function(){},blocco:1000,
      dopo:function(b){var tb=b._elTab;[].forEach.call(b.querySelectorAll('tbody tr[data-i]'),function(tr){var r=tb&&tb.righe[+tr.dataset.i];
       if(r)tr.title=r.testo_nome+'  |  '+r.testo_data+'  ('+r.trascrizione+')'})}});
     t.dati(d.righe.map(function(r,i){r.pos=i;return r}));
    }
   }
   el('gt-b').style.display=aperta?'block':'none';
  }).catch(function(){ultima=''});
 }
 document.addEventListener('DOMContentLoaded',function(){
  el('gt-h').onclick=function(e){if(e.target.tagName==='A')return; aperta=!aperta;
   try{localStorage.setItem('gt-aperta',aperta?'1':'0')}catch(x){} el('gt-b').style.display=aperta?'block':'none'};
  var pos='sotto';try{pos=localStorage.getItem('gt-pos')||'sotto'}catch(e){}
  function disponi(){var g=el('gt'),b=el('gt-b'),aperta2=pos!=='mini';el('gt-pos').value=pos;
   if(pos==='destra'){g.style.cssText+=';left:auto;right:0;top:52px;bottom:28px;width:34vw;min-width:320px;border-radius:8px 0 0 8px;display:flex;flex-direction:column';b.style.maxHeight='none';b.style.flex='1 1 auto'}
   else{g.style.cssText+=';left:10px;right:auto;top:auto;bottom:10px;width:calc(100vw - 340px);min-width:420px;border-radius:8px;flex-direction:column';b.style.maxHeight='34vh';b.style.flex=''}
   b.style.display=aperta2?'block':'none';aperta=aperta2;
   document.body.style.paddingRight=(pos==='destra'&&g.style.display!=='none')?'34vw':'';
   document.body.style.paddingBottom=(pos==='sotto'&&g.style.display!=='none')?'36vh':''}
  el('gt-pos').onclick=function(e){e.stopPropagation()};
  el('gt-pos').onchange=function(){pos=this.value;try{localStorage.setItem('gt-pos',pos)}catch(x){}disponi()};
  carica(); setInterval(function(){carica();disponi()},1500); setTimeout(disponi,300);
 });
})();
</script>
"""



# ---------------------------------------------------------------- marchio elParet
from .logo_dati import MARCA as LOGO
_RX_BODY = re.compile(rb'<body[^>]*>', re.I)
_RX_BRAND = re.compile(rb'(<a class="navbar-brand"[^>]*>)\s*<img[^>]*escriptorium[^>]*>\s*eScriptorium\s*(</a>)', re.I)


def marca(contenuto):
    """Nome e logo di elParet nell'interfaccia di eScriptorium, senza toccare i suoi file."""
    contenuto = contenuto.replace(b'<title>eScriptorium - ', b'<title>elParet - ', 1)
    contenuto = _RX_BRAND.sub(lambda m: m.group(1) + b'<img src="' + LOGO.encode() +
                              b'" alt="" width="30" height="30" class="mb-1"> elParet' + m.group(2), contenuto, count=1)
    contenuto = contenuto.replace(b'<a class="nav-link" href="/">Home</a>', b'<a class="nav-link" href="/">Archivio</a>', 1)
    return contenuto


class PannelloMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # modalità legacy: la dashboard di eScriptorium non è disponibile; il documento si apre nella pagina di elParet
        import re as _re
        m_doc = _re.match(r'^/document/(\d+)/?$', request.path)
        if m_doc and getattr(request, 'user', None) and request.user.is_authenticated and getattr(request.user, 'legacy_mode', False):
            from django.shortcuts import redirect
            return redirect(f'/goocr/claude/{m_doc.group(1)}/')
        response = self.get_response(request)
        try:
            if ('text/html' in response.get('Content-Type', '') and not getattr(response, 'streaming', False)
                    and response.status_code == 200 and not request.path.startswith('/admin/')):
                if (request.path.startswith('/goocr/claude/') and response.content.startswith(b'<!doctype html><meta charset=utf-8><title>')
                        and getattr(request, 'user', None) and request.user.is_authenticated):
                    from .ui import avvolgi
                    response.content = avvolgi(request, response.content)   # pagine vecchie nel guscio nuovo
                if b'data-elparet-guscio' in response.content:      # pagina di elParet: niente marchio né pannello
                    if response.has_header('Content-Length'):
                        response['Content-Length'] = str(len(response.content))
                    return response
                response.content = marca(response.content)
                if getattr(request, 'user', None) and request.user.is_authenticated:
                    from .ui import barra
                    m = _RX_BODY.search(response.content)
                    if m:
                        scheda = 'documenti' if request.path.startswith('/document') else ''
                        response.content = response.content[:m.end()] + barra(request, scheda) + response.content[m.end():]
                if response.has_header('Content-Length'):
                    response['Content-Length'] = str(len(response.content))
        except Exception:
            pass
        try:
            if (getattr(request, 'user', None) and request.user.is_authenticated
                    and response.status_code == 200
                    and 'text/html' in response.get('Content-Type', '')
                    and not getattr(response, 'streaming', False)
                    and not request.path.startswith('/admin/')):
                contenuto = response.content
                pos = contenuto.rfind(b'</body>')
                if pos != -1:
                    response.content = contenuto[:pos] + PANNELLO.encode('utf-8') + contenuto[pos:]
                    if response.has_header('Content-Length'):
                        response['Content-Length'] = str(len(response.content))
        except Exception:
            pass
        return response


def entrato(request):
    """Lo chiede nginx prima di dare un file di /media/: 204 se chi lo vuole è entrato (sessione o token dell'API), altrimenti 401."""
    from django.http import HttpResponse
    ok = request.user.is_authenticated
    if not ok and request.headers.get('Authorization', '').startswith('Token '):
        from rest_framework.authtoken.models import Token
        ok = Token.objects.filter(key=request.headers['Authorization'][6:].strip(), user__is_active=True).exists()
    return HttpResponse(status=204 if ok else 401)
