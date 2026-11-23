"""elParet: etichettatura a mano delle mani estensori su un campione di righe (per calibrare il riconoscimento).
/goocr/claude/mani/ mostra le strisce del campione (media/mani_campione.json); ogni riga ha una lettera (la mano) e un nome
facoltativo. Le risposte vanno in media/mani_etichette.json."""
import base64
import html
import io
import json
import os

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods


def _percorso_campione():
    return os.path.join(settings.MEDIA_ROOT, 'mani_campione.json')


def _percorso_etichette():
    return os.path.join(settings.MEDIA_ROOT, 'mani_etichette.json')


def _etichette():
    try:
        with open(_percorso_etichette(), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def trascrizioni(lid):
    """Tutte le trascrizioni della riga: [(nome, testo)], in ordine di nome."""
    from core.models import LineTranscription
    return list(LineTranscription.objects.filter(line_id=lid).exclude(content='').order_by('transcription__name')
                .values_list('transcription__name', 'content'))


def _successiva(lid):
    """La riga che segue nella stessa pagina (prosegue la frase quando va a capo), o None."""
    from core.models import Line
    l = Line.objects.get(pk=lid)
    return Line.objects.filter(document_part_id=l.document_part_id, order__gt=l.order).order_by('order').first()


def striscia(request, lid):
    """PNG della striscia (caricato dal browser solo quando la riga è visibile)."""
    if not request.user.is_authenticated:
        return HttpResponse(status=403)
    return HttpResponse(base64.b64decode(_striscia_png(lid) or ''), content_type='image/png')


def _striscia_png(lid):
    from core.models import Line
    from PIL import Image, ImageOps
    from goocr_claude.views import _ritaglio
    l = Line.objects.select_related('document_part').get(pk=lid)
    with Image.open(l.document_part.image.file.name) as im:
        im = ImageOps.exif_transpose(im).convert('L')
        c = _ritaglio(im, l)
    if c is None:
        return ''
    buf = io.BytesIO()
    c.save(buf, format='PNG')
    return base64.b64encode(buf.getvalue()).decode()


@require_http_methods(['GET'])
def pagina(request):
    from .ui import guscio
    if not request.user.is_authenticated:
        return HttpResponse(status=403)
    try:
        campione = json.load(open(_percorso_campione(), encoding='utf-8'))
    except (OSError, ValueError):
        campione = []
    et = _etichette()
    dati = []
    for n, lid, pag, testo in campione:
        v = et.get(str(lid), {})
        trascr = []
        for nome_tr, testo_tr in trascrizioni(lid):
            trascr.append([nome_tr, v.get('testi', {}).get(nome_tr, testo_tr)])
        suc = _successiva(lid)
        dati.append({
            'id': lid, 'n': n, 'pag': pag,
            'img': f'/goocr/claude/mani/striscia/{lid}.png',
            'img2': f'/goocr/claude/mani/striscia/{suc.pk}.png' if suc is not None else '',
            'mano': v.get('mano', ''), 'nome': v.get('nome', ''), 'anni': v.get('anni', ''),
            'fp': bool(v.get('falso_positivo')), 'fp_txt': 'sì' if v.get('falso_positivo') else 'no',
            'trascr': trascr,
            'trascr_txt': ' '.join(t for _, t in trascr),
        })
    dati_js = json.dumps(dati, ensure_ascii=False).replace('</', '<\\/')
    corpo = (
        '<section class="card" style="margin:8px;max-width:none;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Mani estensori: etichetta il campione</h2>'
        '<p class="small muted">Lettera della mano (A, B, C…; stessa lettera = stessa mano; «?» se non si capisce), nome se scritto, '
        'casella «falso positivo» se la striscia non è uno scrittore. Usa i filtri in cima alle colonne per togliere i falsi positivi. '
        'Le modifiche si salvano da sole.</p>'
        '<div id="mani-tab" class="card flat" style="overflow-x:auto"></div>'
        '<p><span class="small muted" id="mani-msg"></span></p>'
        '<style>#mani-tab .eltab th{position:sticky;top:0;z-index:3}</style>'
        '<script>window.addEventListener("load",function(){'
        'var DATI=' + dati_js + ';var box=document.getElementById("mani-tab"),msg=document.getElementById("mani-msg");'
        'function esc(s){return ELP.esc(s==null?"":String(s))}'
        'function salva(){var d={};DATI.forEach(function(r){d[r.id]={mano:r.mano,nome:r.nome,falso_positivo:r.fp,testi:{}};'
        'r.trascr.forEach(function(t){d[r.id].testi[t[0]]=t[1]})});'
        'fetch("/goocr/claude/mani/etichette.json",{method:"POST",credentials:"same-origin",'
        'headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify(d)})'
        '.then(function(r){return r.json()}).then(function(x){msg.textContent=x.messaggio||"salvato"})'
        '.catch(function(e){msg.textContent="Errore: "+e})}'
        'var tab=new ElTab(box,{ordina:"n",dir:1,fisse:1,clic:function(){},cols:['
        '{k:"n",n:"N.",cls:"num"},{k:"pag",n:"Pagina",cls:"num"},'
        '{k:"img",n:"Striscia",html:function(r){return "<img loading=lazy src=\'"+esc(r.img)+"\' style=\'max-height:80px;max-width:420px;background:#fff\'>"'
        '+(r.img2?"<div class=\'small muted\'>riga successiva:</div><img loading=lazy src=\'"+esc(r.img2)+"\' style=\'max-height:60px;max-width:420px;background:#fff\'>":"")}},'
        '{k:"anni",n:"Anni",html:function(r){return esc(r.anni||"")}},'
        '{k:"mano",n:"Mano",html:function(r){return "<input data-lid=\'"+r.id+"\' data-f=\'mano\' value=\'"+esc(r.mano)+"\' size=3>"}},'
        '{k:"fp_txt",n:"Falso positivo",html:function(r){return "<input type=checkbox data-lid=\'"+r.id+"\' data-f=\'fp\'"+(r.fp?" checked":"")+">"}},'
        '{k:"nome",n:"Nome",html:function(r){return "<input data-lid=\'"+r.id+"\' data-f=\'nome\' value=\'"+esc(r.nome)+"\' size=22>"}},'
        '{k:"trascr_txt",n:"Trascrizioni (correggibili)",html:function(r){return r.trascr.map(function(t,i){return "<div><span class=\'small muted\'>"+esc(t[0])+"</span><br><input data-lid=\'"+r.id+"\' data-t=\'"+i+"\' value=\'"+esc(t[1])+"\' style=\'width:100%;box-sizing:border-box\'></div>"}).join("")}}'
        ']});tab.dati(DATI);'
        'box.addEventListener("change",function(e){var i=e.target;if(!i.dataset.lid)return;var r=DATI.find(function(x){return String(x.id)===i.dataset.lid});if(!r)return;'
        'if(i.dataset.t!==undefined){r.trascr[+i.dataset.t][1]=i.value;r.trascr_txt=r.trascr.map(function(t){return t[1]}).join(" ")}'
        'else if(i.dataset.f==="fp"){r.fp=i.checked;r.fp_txt=i.checked?"sì":"no"}'
        'else if(i.dataset.f==="mano"){r.mano=i.value.trim()}'
        'else if(i.dataset.f==="nome"){r.nome=i.value.trim()}'
        'salva()});});</script></section>'
    )
    return guscio(request, 'Mani estensori', 'scrit', corpo)


@require_http_methods(['POST'])
def etichette(request):
    if not (request.user.is_authenticated and request.user.is_superuser):
        return JsonResponse({'errore': 'solo per amministratori'}, status=403)
    try:
        d = json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'errore': 'dati non validi'}, status=400)
    with open(_percorso_etichette(), 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    return JsonResponse({'messaggio': f'Salvate {len(d)} etichette.'})
