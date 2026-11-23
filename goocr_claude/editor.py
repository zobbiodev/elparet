"""elParet R7: editor di pagina a schermo unico, albero Comune > registro > pagina, flusso di lavoro (flowchart).

- /goocr/claude/pagina/<parte>/        immagine della pagina, righe (con la lettura manuale modificabile), eventi della pagina
- /goocr/claude/pagina/<parte>/immagine.jpg
- /goocr/claude/flusso/                per comune: pagine caricate, segmentate, trascritte, corrette a mano, in archivio
"""
import collections
import html
import io

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, HttpResponseRedirect
from PIL import Image

from .archivio import _pagina
from .ui import tabella

LARGHEZZA_IMMAGINE = 1000
STATI_SEGMENTATE = (6, 7, 8, 9)
ETICHETTA_FONTE = {'Claude': 'Oracolo'}

# Righe del testo in ElTab: il riordino e i filtri ridisegnano le celle, quindi il testo scritto si copia nei dati
# della riga (resta dopo il ridisegno) e, al salvataggio, le righe modificate ma non disegnate (filtrate) vanno nel modulo
# come campi nascosti.
_JS_RIGHE = """<script>(function(){var f=document.getElementById('pag');if(!f)return;
function tab(){var b=document.getElementById('pag-righe');return b&&b._elTab}
/* il clic in un campo di testo non deve arrivare a ElTab (che lo prenderebbe per un clic sulla riga e ridisegnerebbe) */
f.addEventListener('click',function(e){if(e.target.matches('textarea[data-riga]'))e.stopPropagation()},true);
f.addEventListener('input',function(e){var t=e.target;if(!t.matches('textarea[data-riga]'))return;var T=tab(),tr=t.closest('tr[data-i]');if(!T||!tr)return;
 var r=T.righe[+tr.dataset.i];r.testo=t.value;r.mod=1;
 r.testo_h=r.testo_h.replace(/(<textarea[^>]*>)[\\s\\S]*?(<\\/textarea>)/,function(m,a,b){return a+ELP.esc(t.value)+b})});
f.addEventListener('submit',function(){var T=tab();if(!T)return;T.righe.forEach(function(r){
 if(!r.mod||f.querySelector('[name="r_'+r.id+'"]'))return;
 [['r_'+r.id,r.testo],['v_'+r.id,r.orig]].forEach(function(p){var i=document.createElement('input');i.type='hidden';i.name=p[0];i.value=p[1];f.appendChild(i)})})})})()</script>"""


def _parte(user, part_pk):
    from core.models import Document, DocumentPart
    p = DocumentPart.objects.select_related('document', 'document__project').filter(
        pk=part_pk, document__in=Document.objects.for_user(user)).first()
    if p is None:
        raise Http404
    return p


def _testo_migliore(part_pk):
    """Per ogni riga: la lettura da mostrare (manuale, poi Oracolo, poi modello) e il nome della sua trascrizione."""
    from core.models import LineTranscription
    from .pagine import chiave_uso
    testi = collections.defaultdict(dict)
    for lt in (LineTranscription.objects.filter(line__document_part_id=part_pk).exclude(content='')
               .select_related('transcription')):
        testi[lt.line_id][lt.transcription.name] = (lt.content, lt.version_updated_at)
    out = {}
    for riga, per_nome in testi.items():
        nome = max(per_nome, key=lambda n: chiave_uso(n, per_nome[n][1]))
        out[riga] = (nome, per_nome[nome][0])
    return out


@login_required
def pagina_immagine(request, part_pk):
    part = _parte(request.user, part_pk)
    with part.image.open('rb') as f:
        img = Image.open(f).convert('RGB')
    if img.width > LARGHEZZA_IMMAGINE:
        img = img.resize((LARGHEZZA_IMMAGINE, round(img.height * LARGHEZZA_IMMAGINE / img.width)))
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=88)
    return HttpResponse(buf.getvalue(), content_type='image/jpeg')


def _pagine_vicine(part):
    from core.models import DocumentPart
    pagine = list(DocumentPart.objects.filter(document=part.document).order_by('order').values_list('pk', 'order'))
    i = next((k for k, (pk, _) in enumerate(pagine) if pk == part.pk), 0)
    prec = pagine[i - 1][0] if i > 0 else None
    succ = pagine[i + 1][0] if i + 1 < len(pagine) else None
    return prec, succ, len(pagine)


@login_required
def pagina(request, part_pk):
    from core.models import Line
    from .pagine import _manuale, _scrivi_righe, PREFISSO_MANUALE
    from .models import Evento, Persona
    part = _parte(request.user, part_pk)
    msg = ''
    if request.method == 'POST':
        cambi = {}
        for riga in Line.objects.filter(document_part=part):
            nuovo = request.POST.get(f'r_{riga.pk}')
            if nuovo is not None and nuovo.strip() != request.POST.get(f'v_{riga.pk}', '').strip():
                cambi[riga.pk] = nuovo.strip()
        if cambi:
            _scrivi_righe(part.document, request.user, cambi, 'elParet: editor pagina')
            msg = f'<p class="ok">Salvate {len(cambi)} righe nella lettura «{html.escape(_manuale(request.user))}».</p>'
        else:
            msg = '<p class="muto">Nessuna modifica da salvare.</p>'
    testi = _testo_migliore(part.pk)
    righe = list(Line.objects.filter(document_part=part).order_by('order'))
    # righe del testo: ElTab con il campo di modifica nella cella (ordinamento e filtri sul testo semplice)
    dati_righe = []
    for n, riga in enumerate(righe, 1):
        nome, testo = testi.get(riga.pk, ('', ''))
        da_manuale = nome.startswith(PREFISSO_MANUALE)
        fonte = (ETICHETTA_FONTE.get(nome, nome) or 'nessuna lettura') + (' · manuale' if da_manuale else '')
        dati_righe.append({
            'id': riga.pk, 'n': n, 'testo': testo, 'orig': testo, 'fonte': fonte,
            'testo_h': (f'<textarea name="r_{riga.pk}" data-riga="{riga.pk}" rows="2" style="width:100%;font:inherit">{html.escape(testo)}</textarea>'
                        f'<input type="hidden" name="v_{riga.pk}" value="{html.escape(testo)}">'),
        })
    eventi = Evento.objects.filter(fonte__parte=part).select_related('fonte').prefetch_related('relazioni__persona')
    dati_eventi = []
    for e in eventi.order_by('data', 'anno', 'numero_atto'):
        persone = ', '.join(f'{r.ruolo}: {r.persona.cognome} {r.persona.nomi}'.strip() for r in e.relazioni.all())
        data = e.data.strftime('%d/%m/%Y') if e.data else (e.anno or '')
        dati_eventi.append({'id': e.pk, 'tipo': e.tipo, 'data': str(data), 'persone': persone,
                            'tipo_h': f'<a href="/archivio/evento/{e.pk}/">{html.escape(e.tipo)}</a>'})
    prec, succ, totale = _pagine_vicine(part)
    nav = ''
    if prec:
        nav += f'<a href="/goocr/claude/pagina/{prec}/">← pagina precedente</a> '
    if succ:
        nav += f'<a href="/goocr/claude/pagina/{succ}/">pagina successiva →</a>'
    corpo = (
        f'<div class="riga"><h1>{html.escape(part.document.name)} · p.{part.order + 1} di {totale}</h1>'
        f'<span class="muto">{html.escape(part.document.project.name) if part.document.project else ""}</span> {nav}</div>'
        + msg +
        '<form method="post" id="pag">{% csrf_token %}'
        '<div style="display:grid;grid-template-columns:minmax(260px,1fr) minmax(360px,1.2fr);gap:14px;align-items:start">'
        f'<div style="position:sticky;top:8px"><div id="rit-box" style="position:relative;display:inline-block;width:100%;user-select:none"><img id="rit-img" src="/goocr/claude/pagina/{part.pk}/immagine.jpg" alt="pagina" draggable="false" style="width:100%;border:1px solid var(--ln);display:block"><div id="rit-rett" style="display:none;position:absolute;border:2px dashed #e53935;background:rgba(229,57,53,.12);pointer-events:none"></div></div>__RITAG__</div>'
        '<div><div class="small muted" style="margin-bottom:4px">Righe: il testo modificato va nella lettura manuale</div>'
        + tabella([{'k': 'n', 'n': 'N.', 'cls': 'num muted'}, {'k': 'testo', 'n': 'Testo', 'h': True},
                   {'k': 'fonte', 'n': 'Lettura', 'cls': 'muted'}], dati_righe, ordina='n', blocco=100000)
        .replace('style="overflow-x:auto"', 'id="pag-righe" style="overflow-x:auto;max-height:75vh;overflow:auto"', 1) +
        '<p><button>Salva le letture</button></p></div></div></form>'
        + _JS_RIGHE +
        '<h2 style="margin-top:16px">Eventi di questa pagina</h2>'
        + (tabella([{'k': 'tipo', 'n': 'Tipo', 'h': True}, {'k': 'data', 'n': 'Data', 'tipo': 'data'},
                    {'k': 'persone', 'n': 'Persone', 'cls': 'wr'}], dati_eventi, ordina='data')
           if dati_eventi else '<p class="muto">Nessun evento estratto da questa pagina.</p>')
    )
    from .ui import guscio
    from django.middleware.csrf import get_token
    corpo = corpo.replace('{% csrf_token %}', f'<input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">')
    corpo = corpo.replace('__RITAG__', _RITAGLIO_HTML.replace('__PK__', str(part.pk))) + _JS_STRISCIA
    return guscio(request, 'Pagina ' + part.document.name, 'tra', corpo)


_RITAGLIO_HTML = """
<div class="card flat" style="padding:8px 12px;margin-top:10px">
<b>Ritaglio della pagina</b> <span class="small muted">Trascina sull'immagine il riquadro buono (senza giornale, senza bordi). Dopo la segmentazione, con l'opzione «Ritagli» del comune accesa, le righe fuori dal riquadro vengono tolte.</span>
<div class="row wrap" style="gap:8px;margin-top:6px">
<button type="button" id="rit-salva" class="btn btn-f btn-s">Salva il ritaglio</button>
<button type="button" id="rit-togli" class="btn btn-o btn-s">Togli il riquadro</button>
<span class="small muted" id="rit-msg"></span>
</div></div>
<script>window.addEventListener("load",function(){
var box=document.getElementById("rit-box"),img=document.getElementById("rit-img"),rett=document.getElementById("rit-rett"),msg=document.getElementById("rit-msg");
var a=null,b=null,pk="__PK__",fine=null;
function punto(e){var r=img.getBoundingClientRect();return {x:Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),y:Math.min(1,Math.max(0,(e.clientY-r.top)/r.height))}}
function disegna(){if(!a||!b)return;var r=img.getBoundingClientRect();rett.style.display="block";
rett.style.left=(Math.min(a.x,b.x)*100)+"%";rett.style.top=(Math.min(a.y,b.y)*100)+"%";
rett.style.width=(Math.abs(a.x-b.x)*100)+"%";rett.style.height=(Math.abs(a.y-b.y)*100)+"%"}
img.addEventListener("mousedown",function(e){a=punto(e);b=a;fine=null;disegna();e.preventDefault()});
document.addEventListener("mousemove",function(e){if(a&&!fine){b=punto(e);disegna()}});
document.addEventListener("mouseup",function(e){if(a&&!fine){b=punto(e);fine=true;disegna();msg.textContent="Riquadro pronto: premi Salva."}});
document.getElementById("rit-togli").onclick=function(){a=b=null;fine=null;rett.style.display="none";msg.textContent="Riquadro tolto (il salvataggio lo tiene spento)."};
document.getElementById("rit-salva").onclick=function(){if(!a||!b){msg.textContent="Trascina prima un riquadro.";return}
var x0=Math.min(a.x,b.x),x1=Math.max(a.x,b.x),y0=Math.min(a.y,b.y),y1=Math.max(a.y,b.y);
if(x1-x0<0.02||y1-y0<0.02){msg.textContent="Riquadro troppo piccolo.";return}
fetch("/goocr/claude/pagina/"+pk+"/ritaglio.json",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify({x0:x0,y0:y0,x1:x1,y1:y1})})
.then(function(r){return r.json()}).then(function(x){msg.textContent=x.messaggio||"salvato"}).catch(function(e){msg.textContent="Errore: "+e})}
});</script>
"""

_JS_STRISCIA = """<div id="ed-striscia" style="display:none;position:fixed;z-index:999;pointer-events:none;background:#fff;border:1px solid #bbb;border-radius:4px;box-shadow:0 4px 14px rgba(0,0,0,.3);padding:4px"><img id="ed-striscia-img" style="display:block;max-width:min(900px,80vw);max-height:200px"></div>
<script>window.addEventListener("load",function(){var box=document.getElementById("ed-striscia"),img=document.getElementById("ed-striscia-img"),last="";
document.addEventListener("mouseover",function(e){var t=e.target.closest&&e.target.closest("textarea[data-riga]");if(!t){box.style.display="none";return}
var l=t.dataset.riga;if(l!==last){last=l;img.src="/goocr/claude/mani/striscia/"+l+".png"}box.style.display="block"});
document.addEventListener("mousemove",function(e){box.style.left=Math.min(e.clientX+16,window.innerWidth-420)+"px";box.style.top=Math.min(e.clientY+16,window.innerHeight-230)+"px"});});</script>
"""


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


def conteggi_comuni(user):
    """Per comune: pagine segmentate, pagine trascritte (Oracolo, modelli o manuale), pagine corrette a mano."""
    from core.models import DocumentPart, LineTranscription
    from .pagine import PREFISSO_MANUALE as PREFISSO
    docs = _documenti(user)
    comune_di, seg = {}, collections.Counter()
    for p in DocumentPart.objects.filter(document__in=docs).values('pk', 'document__project_id', 'workflow_state'):
        comune_di[p['pk']] = p['document__project_id']
        if p['workflow_state'] in STATI_SEGMENTATE:
            seg[p['document__project_id']] += 1
    # conteggi fatti dal database (prima si scaricavano tutte le trascrizioni dell'archivio: lentissimo)
    from django.db.models import Count, Q
    from core.models import LineTranscription as LT, Transcription
    # prima le trascrizioni (tabella piccola), poi le righe per id: evita di filtrare il nome su milioni di righe
    tid_tr = list(Transcription.objects.filter(Q(name='Claude') | Q(name__startswith='kraken:') | Q(name__startswith=PREFISSO)).values_list('pk', 'name'))
    tid_corr = [pk for pk, nome in tid_tr if nome.startswith(PREFISSO)]
    per_comune = lambda ids: {r['line__document_part__document__project_id']: r['n'] for r in
                              LT.objects.filter(transcription_id__in=ids, line__document_part__document__in=docs)
                              .values('line__document_part__document__project_id').annotate(n=Count('line__document_part_id', distinct=True))}
    trascr = per_comune([pk for pk, _ in tid_tr])
    corr = per_comune(tid_corr)
    return {c: {'segmentate': seg[c], 'trascritte': trascr.get(c, 0), 'corrette': corr.get(c, 0)} for c in set(comune_di.values())}


@login_required
def ritaglio(request, part_pk):
    """Salva il riquadro di ritaglio (frazioni 0-1 dell'immagine) per la pagina. POST {x0,y0,x1,y1}."""
    import json
    from django.http import JsonResponse
    from .ritagli import salva_riquadro
    part = _parte(request.user, part_pk)
    try:
        d = json.loads(request.body or b'{}')
        x0, y0, x1, y1 = (float(d[k]) for k in ('x0', 'y0', 'x1', 'y1'))
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'messaggio': 'Dati del riquadro non validi.'}, status=400)
    with Image.open(part.image.file.name) as im:
        w, h = im.size
    salva_riquadro(part, round(x0 * w), round(y0 * h), round(x1 * w), round(y1 * h))
    return JsonResponse({'messaggio': 'Ritaglio salvato. Si applica alla prossima segmentazione con l\'opzione Ritagli accesa.'})
