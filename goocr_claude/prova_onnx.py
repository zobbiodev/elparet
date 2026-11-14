"""elParet: prova del modello di segmentazione nel browser (WebGPU, altrimenti WASM).

- /goocr/claude/prova/           pagina: carica il modello, misura il tempo e confronta con il riferimento Python
- /goocr/claude/prova/modello.onnx   il modello esportato da kraken (blla), solo per utenti collegati
Solo per la prova di fattibilità: non è ancora il lavoro dei browser."""
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponse

FILE = os.path.join(settings.MEDIA_ROOT, 'elparet_prova', 'blla.onnx')
# uscita di riferimento con onnxruntime (Python) per l'input generato nella pagina (H=1024, W=768)
RIF_SOMMA = -1872852.8845356107


@login_required
def modello(request):
    if not os.path.exists(FILE):
        raise Http404
    return FileResponse(open(FILE, 'rb'), content_type='application/octet-stream')


PAGINA = """<!doctype html><html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>elParet - prova modello nel browser</title>
<style>body{font-family:system-ui,sans-serif;margin:24px;max-width:760px;line-height:1.5}
pre{background:#f3f3f3;padding:10px;border-radius:6px;white-space:pre-wrap}</style></head><body>
<h2>Prova: segmentazione nel browser</h2>
<p>Carica il modello (5 MB) ed esegue una pagina di 1024×768 pixel. Misura il tempo e confronta il risultato con quello di kraken.</p>
<button id="go">Avvia la prova</button>
<pre id="out">in attesa…</pre>
<script src="https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/ort.all.min.js"></script>
<script>
var RIF = %RIF%, H = 1024, W = 768;
function ingresso(){var n=3*H*W,x=new Float32Array(n);
  for(var i=0;i<n;i++){x[i]=((i*9301+49297)%233280)/233280}
  return new ort.Tensor('float32',x,[1,3,H,W])}
function log(t){document.getElementById('out').textContent+='\\n'+t}
async function prova(){
  var out=document.getElementById('out');out.textContent='';
  ort.env.wasm.wasmPaths='https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/';
  var sess=null,ep='';
  for(const e of ['webgpu','wasm']){
    try{sess=await ort.InferenceSession.create('modello.onnx',{executionProviders:[e]});ep=e;break}
    catch(err){log('non disponibile '+e+': '+err.message)}
  }
  if(!sess){log('nessun motore disponibile');return}
  log('motore: '+ep);
  var feed={img:ingresso()},t=[],y=null;
  for(var k=0;k<4;k++){var t0=performance.now();var r=await sess.run(feed);var dt=performance.now()-t0;
    if(k>0)t.push(dt);y=r[Object.keys(r)[0]].data}
  t.sort(function(a,b){return a-b});
  var somma=0;for(var j=0;j<y.length;j++)somma+=y[j];
  log('tempo mediano per pagina: '+Math.round(t[Math.floor(t.length/2)])+' ms (misure: '+t.map(Math.round).join(', ')+')');
  log('somma uscita: '+somma.toFixed(1)+'  riferimento kraken: '+RIF.toFixed(1)+'  scarto relativo: '+(Math.abs(somma-RIF)/Math.abs(RIF)).toExponential(2));
  log(Math.abs(somma-RIF)/Math.abs(RIF)<1e-3?'ESITO: uguale al riferimento (entro 0,1%)':'ESITO: diverso dal riferimento, da verificare');
}
document.getElementById('go').onclick=function(){prova().catch(function(e){log('errore: '+e.message)})};
</script></body></html>"""


@login_required
def pagina(request):
    return HttpResponse(PAGINA.replace('%RIF%', repr(RIF_SOMMA)), content_type='text/html; charset=utf-8')


# --- trascrizione (riga): stessa prova, con il modello di riconoscimento SaleMarasino-v5 (input 1×120×1200)
FILE_RIGA = os.path.join(settings.MEDIA_ROOT, 'elparet_prova', 'rec.onnx')
RIF_ARGMAX = [58,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,15,15,15,15,15,15,1,1,1,1,1,1,1,1,1,15,15,59]


@login_required
def modello_riga(request):
    if not os.path.exists(FILE_RIGA):
        raise Http404
    return FileResponse(open(FILE_RIGA, 'rb'), content_type='application/octet-stream')


PAGINA_RIGA = """<!doctype html><html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>elParet - prova riga nel browser</title>
<style>body{font-family:system-ui,sans-serif;margin:24px;max-width:760px;line-height:1.5}
pre{background:#f3f3f3;padding:10px;border-radius:6px;white-space:pre-wrap}</style></head><body>
<h2>Prova: trascrizione di una riga nel browser</h2>
<p>Carica il modello di riconoscimento (16 MB) ed esegue una riga di 120×1200 pixel. Confronta la sequenza di caratteri più probabili con quella di kraken.</p>
<button id="go">Avvia la prova</button>
<pre id="out">in attesa…</pre>
<script src="https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/ort.all.min.js"></script>
<script>
var RIF = __RIF__, H = 120, W = 1200;
function ingresso(){var n=H*W,x=new Float32Array(n);
  for(var i=0;i<n;i++){x[i]=((i*9301+49297)%233280)/233280}
  return new ort.Tensor('float32',x,[1,1,H,W])}
function log(t){document.getElementById('out').textContent+='\\n'+t}
async function prova(){
  var out=document.getElementById('out');out.textContent='';
  ort.env.wasm.wasmPaths='https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/';
  var sess=null,ep='';
  for(const e of ['webgpu','wasm']){
    try{sess=await ort.InferenceSession.create('modello.onnx',{executionProviders:[e]});ep=e;break}
    catch(err){log('non disponibile '+e+': '+err.message)}
  }
  if(!sess){log('nessun motore disponibile');return}
  log('motore: '+ep);
  var feed={img:ingresso()},t=[],y=null,dims=null;
  for(var k=0;k<4;k++){var t0=performance.now();var r=await sess.run(feed);var dt=performance.now()-t0;
    if(k>0)t.push(dt);var o=r[Object.keys(r)[0]];y=o.data;dims=o.dims}
  t.sort(function(a,b){return a-b});
  var C=dims[1],T=dims[3],am=[];
  for(var j=0;j<T;j++){var best=0,bv=-Infinity;for(var c=0;c<C;c++){var v=y[c*T+j];if(v>bv){bv=v;best=c}}am.push(best)}
  var diff=0;for(var q=0;q<RIF.length;q++){if(am[q]!==RIF[q])diff++}
  log('tempo mediano per riga: '+Math.round(t[Math.floor(t.length/2)])+' ms (misure: '+t.map(Math.round).join(', ')+')');
  log('passi con caratteri diversi dal riferimento: '+diff+' su '+RIF.length);
  log(diff===0?'ESITO: uguale al riferimento':'ESITO: diverso dal riferimento, da verificare');
}
document.getElementById('go').onclick=function(){prova().catch(function(e){log('errore: '+e.message)})};
</script></body></html>"""


@login_required
def pagina_riga(request):
    corpo = PAGINA_RIGA.replace('__RIF__', '[' + ','.join(str(v) for v in RIF_ARGMAX) + ']')
    return HttpResponse(corpo, content_type='text/html; charset=utf-8')
