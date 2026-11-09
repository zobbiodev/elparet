"""goocr: pannello di avanzamento dei lavori (segmentazione, trascrizione, addestramento...).

- /goocr/claude/stato.json      riepilogo del lotto in corso per l'utente
- /goocr/claude/stato/<id>.json registro completo di un lavoro
- PannelloMiddleware            aggiunge il pannello in fondo a ogni pagina HTML
"""
import re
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

<div id="gt" style="position:fixed;left:10px;bottom:10px;z-index:99998;width:calc(100vw - 560px);min-width:420px;
font:12px system-ui,sans-serif;background:#fff;color:#222;border:1px solid #bbb;border-radius:6px;box-shadow:0 2px 10px rgba(0,0,0,.25);display:none">
 <div id="gt-h" style="padding:5px 8px;cursor:pointer;display:flex;gap:10px;align-items:center">
  <b id="gt-t" style="flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">Tabella</b>
  <a id="gt-d" href="#" style="white-space:nowrap">CSV registro</a>
  <a href="/goocr/claude/tabella/" target="_blank" style="white-space:nowrap">altri CSV</a>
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
  el('gt-d').href='/goocr/claude/tabella/documento/'+m[1]+'.csv';
  fetch('/goocr/claude/tabella/pagina/'+m[2]+'.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
   var av=d.righe.filter(function(r){return r.avvisi}).length;
   el('gt-t').innerHTML='&#9638; Tabella &middot; pagina '+d.pagina+' &middot; '+(d.fonte==='indice'?d.righe.length+' voci'+(av?' &middot; '+av+' con note':''):'atti: estrazione dei dati in arrivo');
   if(d.fonte!=='indice'||!d.righe.length){el('gt-b').innerHTML='<div style="padding:6px 8px;color:#666">'+(d.fonte==='indice'?'Nessuna voce trovata in questa pagina.':'Per gli atti la tabella arriverà con la fase di estrazione (nome, genitori, età, professione...).')+'</div>';}
   else{
    var c=[['cognome','Cognome'],['nomi','Nomi'],['padre','Padre'],['coniuge_cognome','Coniuge'],['coniuge_nomi',''],['data_iso','Data'],['foglio','Fog.'],['atto','Atto'],['avvisi','Note']];
    if(d.tipo!=='matrimonio')c=c.filter(function(x){return x[0].indexOf('coniuge')<0});
    var h='<table style="border-collapse:collapse;width:100%"><tr>'+c.map(function(x){return '<th style="text-align:left;padding:2px 6px;border-bottom:1px solid #ccc;position:sticky;top:0;background:#f4f4f4">'+x[1]+'</th>'}).join('')+'</tr>';
    d.righe.forEach(function(r){h+='<tr title="'+esc(r.testo_nome+'  |  '+r.testo_data+'  ('+r.trascrizione+')')+'"'+''+'>'+c.map(function(x){return '<td style="padding:2px 6px;border-bottom:1px solid #eee">'+esc(r[x[0]])+'</td>'}).join('')+'</tr>'});
    el('gt-b').innerHTML=h+'</table>';
   }
   el('gt-b').style.display=aperta?'block':'none';
  }).catch(function(){ultima=''});
 }
 document.addEventListener('DOMContentLoaded',function(){
  el('gt-h').onclick=function(e){if(e.target.tagName==='A')return; aperta=!aperta;
   try{localStorage.setItem('gt-aperta',aperta?'1':'0')}catch(x){} el('gt-b').style.display=aperta?'block':'none'};
  carica(); setInterval(carica,1500);
 });
})();
</script>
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



# ---------------------------------------------------------------- marchio elParet
from .logo_dati import MARCA as LOGO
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
