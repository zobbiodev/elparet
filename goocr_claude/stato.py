"""goocr: pannello di avanzamento dei lavori (segmentazione, trascrizione, addestramento...).

- /goocr/claude/stato.json      riepilogo del lotto in corso per l'utente
- /goocr/claude/stato/<id>.json registro completo di un lavoro
- PannelloMiddleware            aggiunge il pannello in fondo a ogni pagina HTML
"""
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.utils import timezone

NOMI = {
    'segment': 'Segmentazione', 'transcribe': 'Trascrizione', 'train': 'Addestramento',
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


@login_required
def stato(request):
    from reporting.models import TaskReport
    ora = timezone.now()
    tutti = TaskReport.objects.filter(user=request.user)
    attivi = tutti.filter(workflow_state__in=(0, 1))
    if attivi.exists():
        inizio = min(r.queued_at for r in attivi)
        lotto = list(tutti.filter(queued_at__gte=inizio).select_related('document').order_by('queued_at'))
    else:
        inizio = None
        lotto = list(tutti.filter(done_at__gte=ora - timedelta(minutes=10))
                     .select_related('document').order_by('queued_at'))
    fatti = [r for r in lotto if r.workflow_state in FINALI]
    in_corso = [r for r in lotto if r.workflow_state == 1]
    in_coda = [r for r in lotto if r.workflow_state == 0]
    errori = [r for r in lotto if r.workflow_state == 2]
    totale = len(lotto)
    rimanenti = len(in_corso) + len(in_coda)

    eta = None
    if rimanenti:
        trascorso = (ora - inizio).total_seconds()
        if fatti:
            eta = trascorso / len(fatti) * rimanenti
        else:  # nessun lavoro finito nel lotto: media storica per tipo di lavoro
            stime = []
            for r in in_corso + in_coda:
                media = _durata_media(tutti.filter(method=r.method, workflow_state=3)
                                      .exclude(started_at=None).order_by('-done_at')[:20])
                if media is not None:
                    gia = (ora - r.started_at).total_seconds() if r.started_at else 0
                    stime.append(max(media - gia, 5))
            if stime:
                eta = sum(stime) / max(1, len(in_corso) or 1)

    def voce(r):
        if r.started_at:
            fine = r.done_at or ora
            secondi = (fine - r.started_at).total_seconds()
        else:
            secondi = (ora - r.queued_at).total_seconds()
        return {'id': r.pk, 'nome': _nome(r), 'stato': STATI.get(r.workflow_state, '?'),
                'codice': r.workflow_state, 'documento': r.document.name if r.document_id else '',
                'secondi': int(secondi), 'log': _ultima_riga(r.messages)}

    return JsonResponse({
        'totale': totale, 'fatti': len(fatti), 'in_corso': len(in_corso), 'in_coda': len(in_coda),
        'errori': len(errori),
        'percento': round(100 * len(fatti) / totale) if totale else 0,
        'eta_secondi': int(eta) if eta is not None else None,
        'trascorso_secondi': int((ora - inizio).total_seconds()) if inizio else None,
        'lavori': [voce(r) for r in reversed(lotto)][:60],
    })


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
<div id="gp" style="position:fixed;right:10px;bottom:10px;z-index:99999;width:520px;max-width:calc(100vw - 20px);
font:12px system-ui,sans-serif;background:#fff;color:#222;border:1px solid #bbb;border-radius:6px;
box-shadow:0 2px 10px rgba(0,0,0,.25);display:none">
 <div id="gp-h" style="padding:5px 8px;cursor:pointer;display:flex;gap:8px;align-items:center">
  <b id="gp-t" style="flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Lavori</b>
  <select id="gp-g" title="Dove girano segmentazione e trascrizione" style="font:11px system-ui;padding:0 2px">
   <option value="auto">GPU: auto</option><option value="gpu">GPU: sempre</option><option value="cpu">GPU: mai (CPU)</option></select>
  <span id="gp-x" title="nascondi" style="cursor:pointer;padding:0 4px">&#x2715;</span>
 </div>
 <div style="height:6px;background:#e5e5e5;margin:0 8px 5px"><div id="gp-b" style="height:6px;width:0;background:#28a745;transition:width .5s"></div></div>
 <div id="gp-gi" style="padding:0 8px 4px;color:#666;font-size:11px"></div>
 <div id="gp-l" style="display:none;max-height:45vh;overflow:auto;border-top:1px solid #ddd"></div>
 <pre id="gp-log" style="display:none;margin:0;max-height:30vh;overflow:auto;background:#111;color:#ddd;padding:6px;font:11px monospace;white-space:pre-wrap"></pre>
</div>
<script>
(function(){
 var B='/goocr/claude/', aperto=false, chiuso=false, ultimo=0, timer;
 try{aperto=localStorage.getItem('gp-aperto')==='1'}catch(e){}
 function t(s){if(s==null)return'?';s=Math.round(s);if(s<60)return s+' s';var m=Math.floor(s/60);if(m<60)return m+' min '+(s%60)+' s';return Math.floor(m/60)+' h '+(m%60)+' min'}
 var C={0:'#999',1:'#007bff',2:'#dc3545',3:'#28a745',4:'#6c757d'};
 function el(i){return document.getElementById(i)}
 function giro(){
  fetch(B+'stato.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
   var p=el('gp'); var attivi=d.in_corso+d.in_coda;
   p.style.display=chiuso?'none':'block';
   var testo=!d.totale?'Nessun lavoro in corso':attivi?('&#9654; '+d.in_corso+' in corso &middot; '+d.in_coda+' in coda &middot; '+d.fatti+'/'+d.totale+' ('+d.percento+'%)'
     +(d.eta_secondi!=null?' &middot; ~'+t(d.eta_secondi)+' alla fine':'')):('&#10003; Finito: '+d.fatti+' lavori'+(d.errori?' &middot; <span style="color:#dc3545">'+d.errori+' errori</span>':''));
   if(attivi&&d.errori)testo+=' &middot; <span style="color:#dc3545">'+d.errori+' errori</span>';
   el('gp-t').innerHTML=testo; el('gp-b').style.width=d.percento+'%';
   el('gp-b').style.background=d.errori?'#dc3545':'#28a745';
   var h='';
   d.lavori.forEach(function(v){
    h+='<div data-id="'+v.id+'" style="padding:3px 8px;border-bottom:1px solid #eee;cursor:pointer">'
     +'<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:'+C[v.codice]+';margin-right:5px"></span>'
     +'<b>'+v.nome+'</b> &middot; '+v.stato+' &middot; '+t(v.secondi)+(v.documento?' &middot; <span style="color:#666">'+v.documento.replace(/</g,'&lt;')+'</span>':'')
     +(v.log?'<div style="color:#666;font:11px monospace;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'+v.log.replace(/</g,'&lt;')+'</div>':'')+'</div>'});
   el('gp-l').innerHTML=h; el('gp-l').style.display=aperto?'block':'none';
   clearTimeout(timer); timer=setTimeout(giro, attivi?3000:15000);
  }).catch(function(){clearTimeout(timer); timer=setTimeout(giro,15000)});
 }
 document.addEventListener('DOMContentLoaded',function(){
  el('gp-h').onclick=function(e){if(e.target.id==='gp-x'){chiuso=true;el('gp').style.display='none';return}
   aperto=!aperto;try{localStorage.setItem('gp-aperto',aperto?'1':'0')}catch(x){}
   el('gp-l').style.display=aperto?'block':'none'; if(!aperto)el('gp-log').style.display='none'};
  el('gp-l').onclick=function(e){var r=e.target.closest('[data-id]'); if(!r)return;
   fetch(B+'stato/'+r.dataset.id+'.json',{credentials:'same-origin'}).then(function(x){return x.json()}).then(function(d){
    var g=el('gp-log'); g.textContent=d.nome+' ('+d.stato+')\n\n'+d.messaggi; g.style.display='block'; g.scrollTop=g.scrollHeight})};
  function gpu(m){var o={credentials:'same-origin'};
   if(m){var c=(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||'';
    o.method='POST';o.headers={'Content-Type':'application/json','X-CSRFToken':c};o.body=JSON.stringify({modo:m})}
   fetch(B+'gpu.json',o).then(function(r){return r.json()}).then(function(d){
    el('gp-g').value=d.modo; el('gp-gi').textContent='Prossimi lavori su: '+(d.dispositivo==='cpu'?'processore':'scheda video')+' ('+d.motivo+')'})}
  el('gp-g').onclick=function(e){e.stopPropagation()};
  el('gp-g').onchange=function(){gpu(this.value)};
  gpu(); setInterval(function(){if(!chiuso)gpu()},15000);
  giro();
 });
})();
</script>
"""


class PannelloMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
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
