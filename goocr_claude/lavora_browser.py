"""elParet: il browser di un PC collegato trascrive pagine segmentate (modello SaleMarasino-v5, come kraken).

- /goocr/claude/lavora/                    pagina di lavoro: prende una pagina, la riconosce nel browser, salva il testo
- /goocr/claude/lavora/prossimo.json       la prossima pagina libera: prenotazione di 15 minuti, righe e etichette
- /goocr/claude/lavora/<pk>/righe.bin      tensori delle righe (float32, 1×1×120×W), preparati come fa kraken
- /goocr/claude/lavora/<pk>/risultato.json testi riconosciuti: salvati nella trascrizione kraken del modello
- /goocr/claude/lavora/modello.onnx        il modello in ONNX (rete di riconoscimento)
Scrive nella trascrizione kraken:SaleMarasino-v5, come il server, con autore «browser» e l'utente collegato.
"""
import json
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.utils import timezone

from .archivio import _documenti

MODELLO_SAFE = '/usr/src/app/media/models/c0cda6b5/salemarasino-v5.mlmodel'
NOME_TRASCRIZIONE = 'kraken:SaleMarasino-v5'
PRENOTAZIONE = 900          # secondi
DIR = os.path.join(settings.MEDIA_ROOT, 'elparet_lavoro')
ONNX = os.path.join(settings.MEDIA_ROOT, 'elparet_prova', 'rec.onnx')
_ETICHETTE = None


def _etichette():
    global _ETICHETTE
    if _ETICHETTE is None:
        from kraken.models.loaders import load_safetensors
        m = load_safetensors(MODELLO_SAFE)[0]
        lab = {}
        for ch, ls in m.codec.c2l.items():
            for l in ls:
                lab[int(l)] = ch
        _ETICHETTE = [lab.get(i, '') for i in range(max(lab) + 1)]
    return _ETICHETTE


def _pagine_libere(user):
    """Pagine segmentate dei documenti dell'utente che non hanno ancora la trascrizione del modello."""
    from core.models import DocumentPart, LineTranscription
    fatte = set(LineTranscription.objects.filter(transcription__name=NOME_TRASCRIZIONE)
                .exclude(content='').values_list('line__document_part_id', flat=True).distinct())
    qs = (DocumentPart.objects.filter(document__in=_documenti(user), lines__isnull=False)
          .exclude(pk__in=fatte).distinct().order_by('pk'))
    return qs


def _prenota(part, user):
    return cache.add(f'elparet:lavoro:{part.pk}', user.username, PRENOTAZIONE)


def _tensori(part):
    """Prepara (una volta) le righe della pagina come le prepara kraken; restituisce il percorso e le info."""
    os.makedirs(DIR, exist_ok=True)
    base = os.path.join(DIR, f'{part.pk}')
    if os.path.exists(base + '.json'):
        return base
    import numpy as np
    import torch
    from PIL import Image
    from kraken.containers import Segmentation, BaselineLine
    from kraken.lib.models import TorchSeqRecognizer
    from kraken.models.loaders import load_safetensors
    from kraken.rpred import rpred
    from core.models import Line
    righe = []
    for l in Line.objects.filter(document_part=part).order_by('order'):
        try:
            base_pl = [tuple(map(float, p)) for p in (json.loads(l.baseline) if isinstance(l.baseline, str) else l.baseline)]
            bnd = [tuple(map(float, p)) for p in (json.loads(l.mask) if isinstance(l.mask, str) else l.mask)]
        except Exception:
            continue
        if len(base_pl) >= 2 and len(bnd) >= 3:
            righe.append(BaselineLine(id=f'l{l.pk}', baseline=base_pl, boundary=bnd, tags={'type': 'default'}))
    img = Image.open(part.image.path).convert('L')
    seg = Segmentation(type='baselines', imagename=part.image.path, text_direction='horizontal-lr',
                       script_detection=False, lines=righe, regions={}, line_orders=[])
    m = load_safetensors(MODELLO_SAFE)[0]
    m.nn.eval()
    rec = TorchSeqRecognizer(m)
    catturati = []
    orig = m.nn.forward

    def registra(*a, **k):
        out = orig(*a, **k)
        catturati.append(a[0].detach().clone())
        return out
    m.nn.forward = registra
    recs = list(rpred(rec, img, seg))
    if len(catturati) != len(recs):
        raise RuntimeError('righe e ingressi non corrispondono')
    ids, widths, parti = [], [], []
    for r, x in zip(recs, catturati):
        ids.append(int(r.id[1:]))
        widths.append(int(x.shape[-1]))
        parti.append(x.reshape(-1).numpy().astype('<f4'))
    np.concatenate(parti).tofile(base + '.bin')
    json.dump({'righe': [{'pk': i, 'w': w} for i, w in zip(ids, widths)]}, open(base + '.json', 'w'))
    return base


@login_required
def prossimo(request):
    from core.models import DocumentPart
    for part in _pagine_libere(request.user)[:50]:
        if not _prenota(part, request.user):
            continue
        try:
            _tensori(part)
        except Exception as e:
            cache.delete(f'elparet:lavoro:{part.pk}')
            return JsonResponse({'errore': f'pagina {part.pk} non preparata: {e}'}, status=500)
        info = json.load(open(f'{_tensori(part)}.json'))
        return JsonResponse({'pagina': part.pk, 'righe': info['righe'], 'etichette': _etichette(),
                             'nome': f'{part.document.name} · pagina {part.order + 1}'})
    return JsonResponse({'pagina': None, 'messaggio': 'nessuna pagina libera da trascrivere'})


@login_required
def righe_bin(request, pk):
    base = os.path.join(DIR, f'{pk}')
    if cache.get(f'elparet:lavoro:{pk}') != request.user.username or not os.path.exists(base + '.bin'):
        raise Http404
    return FileResponse(open(base + '.bin', 'rb'), content_type='application/octet-stream')


@login_required
def risultato(request, pk):
    from core.models import Line, LineTranscription, DocumentPart, Transcription
    from .coerenza import segna
    if request.method != 'POST':
        raise Http404
    if cache.get(f'elparet:lavoro:{pk}') != request.user.username:
        return JsonResponse({'errore': 'pagina non prenotata da te'}, status=403)
    try:
        dati = json.loads(request.body or b'{}')
        testi = {int(k): str(v)[:2048] for k, v in (dati.get('testi') or {}).items()}
    except (ValueError, TypeError):
        return JsonResponse({'errore': 'dati non validi'}, status=400)
    part = DocumentPart.objects.select_related('document').get(pk=pk)
    tr, _ = Transcription.objects.get_or_create(document=part.document, name=NOME_TRASCRIZIONE, archived=False)
    n = 0
    for lpk, testo in testi.items():
        line = Line.objects.filter(pk=lpk, document_part=part).first()
        if line is None:
            continue
        lt, creata = LineTranscription.objects.get_or_create(line=line, transcription=tr)
        if not creata:
            lt.new_version()
        lt.content = testo
        lt.version_author = request.user.username
        lt.version_source = 'browser:SaleMarasino-v5'
        lt.graphs = None
        lt.avg_confidence = None
        lt.save()
        n += 1
    segna(part, trascritta_il=timezone.now())
    cache.delete(f'elparet:lavoro:{pk}')
    return JsonResponse({'salvate': n})


@login_required
def modello(request):
    if not os.path.exists(ONNX):
        raise Http404
    return FileResponse(open(ONNX, 'rb'), content_type='application/octet-stream')


PAGINA = """<!doctype html><html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>elParet - lavoro dal browser</title>
<style>body{font-family:system-ui,sans-serif;margin:24px;max-width:760px;line-height:1.5}
pre{background:#f3f3f3;padding:10px;border-radius:6px;white-space:pre-wrap}</style></head><body>
<h2>Lavoro dal browser: trascrizione</h2>
<p>Trascrive una pagina alla volta con il modello SaleMarasino-v5, come il server, e salva il testo nella trascrizione. Lascia la pagina aperta finché vuoi lavorare. Usa la scheda grafica del dispositivo (WebGPU) se c'è, altrimenti il processore: il testo è lo stesso, cambia solo la velocità.</p>
<p><button id="avvia">Avvia</button> <button id="ferma" disabled>Ferma</button>
<label style="margin-left:12px"><input type="checkbox" id="cpu"> solo processore (se la scheda grafica dà problemi)</label></p>
<pre id="out">fermo</pre>
<script src="https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/ort.all.min.js"></script>
<script>
var H=120,run=false,sess=null,fatte=0,righeFatte=0,secondi=0,prov='',KC='elp_lavora_cpu';
function log(t){document.getElementById('out').textContent=t}
/* pagina senza il guscio elParet: il token CSRF viene dal cookie o dal server (prima usava ELP.csrf, che qui non esiste) */
function csrf(){return (document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||'%CSRF%'}
var cpu=document.getElementById('cpu');try{cpu.checked=localStorage.getItem(KC)==='1'}catch(e){}
cpu.onchange=function(){try{localStorage.setItem(KC,this.checked?'1':'0')}catch(e){}sess=null};
function stato(extra){log('dispositivo: '+(prov||'?')+' · pagine fatte: '+fatte+' · righe: '+righeFatte+(secondi?' · '+(righeFatte/secondi).toFixed(1)+' righe/s':'')+(extra?'\\n'+extra:''))}
function sessione(){if(sess)return Promise.resolve(sess);ort.env.wasm.wasmPaths='https://cdn.jsdelivr.net/npm/onnxruntime-web@1.20.1/dist/';
  ort.env.wasm.numThreads=Math.max(1,Math.min(4,(navigator.hardwareConcurrency||2)-1));
  var gpu=!cpu.checked&&!!navigator.gpu;
  var p=gpu?ort.InferenceSession.create('modello.onnx',{executionProviders:['webgpu']}).then(function(s){prov='scheda grafica (WebGPU)';return s})
   .catch(function(e){console.warn('WebGPU non disponibile, uso il processore',e);return null}):Promise.resolve(null);
  return p.then(function(s){if(s)return s;return ort.InferenceSession.create('modello.onnx',{executionProviders:['wasm']}).then(function(s){prov='processore (WASM, '+ort.env.wasm.numThreads+' thread)';return s})}).then(function(s){sess=s;stato();return s})}
function decodifica(o,et){var C=o.dims[1],T=o.dims[3],y=o.data,testo='',prec=-1;
  for(var j=0;j<T;j++){var best=0,bv=-Infinity;for(var c=0;c<C;c++){var v=y[c*T+j];if(v>bv){bv=v;best=c}}
    if(best!==prec&&best!==0){testo+=et[best]}prec=best}return testo}
async function ciclo(){
  while(run){
    var p=await (await fetch('prossimo.json',{credentials:'same-origin'})).json();
    if(!p.pagina){log('nessuna pagina libera. Fatte in questa sessione: '+fatte);run=false;break}
    var s=await sessione();
    var buf=await (await fetch(p.pagina+'/righe.bin',{credentials:'same-origin'})).arrayBuffer();
    var f=new Float32Array(buf),pos=0,testi={},t0=performance.now();
    stato('in corso: '+p.nome+' ('+p.righe.length+' righe)');
    for(var r=0;r<p.righe.length;r++){var w=p.righe[r].w,n=H*w,x=f.subarray(pos,pos+n);pos+=n;
      var res=await s.run({img:new ort.Tensor('float32',x,[1,1,H,w])});testi[p.righe[r].pk]=decodifica(res[Object.keys(res)[0]],p.etichette)}
    secondi+=(performance.now()-t0)/1000;righeFatte+=p.righe.length;
    var sv=await fetch(p.pagina+'/risultato.json',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':csrf()},body:JSON.stringify({testi:testi})});
    fatte++;stato('ultima: '+p.nome+(sv.ok?'':' (salvataggio non riuscito)'));
  }
  document.getElementById('avvia').disabled=false;document.getElementById('ferma').disabled=true;
}
document.getElementById('avvia').onclick=function(){run=true;this.disabled=true;document.getElementById('ferma').disabled=false;ciclo().catch(function(e){log('errore: '+e.message);run=false;document.getElementById('avvia').disabled=false})};
document.getElementById('ferma').onclick=function(){run=false;this.disabled=true};
</script></body></html>"""


@login_required
def pagina(request):
    from django.middleware.csrf import get_token
    return HttpResponse(PAGINA.replace('%CSRF%', get_token(request)), content_type='text/html; charset=utf-8')
