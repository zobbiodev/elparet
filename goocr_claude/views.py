import html
import io
import json
import zipfile

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.template import RequestContext, Template
from django.utils.text import slugify
from PIL import Image, ImageDraw, ImageFont, ImageOps

ALTEZZA_RIGA = 96        # px di ogni ritaglio nel foglio
LARGHEZZA_MAX = 1500     # px del ritaglio
RIGHE_PER_FOGLIO = 14
COLONNA_NUMERO = 90      # px a sinistra per il numero della riga
MARGINE = 0.25
TRASCRIZIONE = 'Claude'

STILE = """<style>
body{font:14px system-ui,sans-serif;margin:12px;color:#222}h1{font-size:20px;margin:0 0 8px}
table{border-collapse:collapse}td,th{padding:2px 8px;border-bottom:1px solid #ddd;text-align:left}
textarea{width:100%;height:220px;font:12px monospace}button{padding:6px 14px;margin:6px 0;cursor:pointer}
.ok{background:#e6f4ea;padding:6px}.err{background:#fde7e9;padding:6px}.box{border:1px solid #ccc;padding:8px 10px;margin:10px 0}
</style>"""


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


def _documento(user, pk):
    try:
        return _documenti(user).get(pk=pk)
    except Exception:
        raise Http404


def _font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _ritaglio(im, line):
    pts = line.mask or line.baseline or []
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if not line.mask:
        y0 -= 40
        y1 += 15
    h = max(y1 - y0, 10)
    box = (max(0, int(x0 - h * 0.3)), max(0, int(y0 - h * MARGINE)),
           min(im.width, int(x1 + h * 0.3)), min(im.height, int(y1 + h * MARGINE)))
    if box[2] - box[0] < 5 or box[3] - box[1] < 5:
        return None
    crop = im.crop(box)
    w = min(LARGHEZZA_MAX, max(32, int(crop.width * ALTEZZA_RIGA / crop.height)))
    return crop.resize((w, ALTEZZA_RIGA), Image.LANCZOS)


LATO_MINIATURA = 1800   # px del lato lungo della pagina intera


def _miniatura(im, numerate):
    """Pagina intera ridotta, con il numero di ogni riga accanto al suo inizio (in rosso)."""
    scala = min(1.0, LATO_MINIATURA / max(im.width, im.height))
    pag = im.resize((int(im.width * scala), int(im.height * scala)), Image.LANCZOS).convert('RGB')
    d = ImageDraw.Draw(pag)
    font = _font(22)
    for n, line, _c in numerate:
        pts = line.baseline or line.mask
        x, y = min(pts, key=lambda p: p[0])
        x, y = int(x * scala), int(y * scala)
        testo = str(n)
        box = d.textbbox((0, 0), testo, font=font)
        w, h = box[2] - box[0], box[3] - box[1]
        bx, by = max(0, x - w - 8), max(0, y - h - 6)
        d.rectangle((bx - 2, by - 2, bx + w + 4, by + h + 6), fill=(255, 255, 255), outline=(200, 0, 0))
        d.text((bx, by - box[1]), testo, fill=(200, 0, 0), font=font)
    buf = io.BytesIO()
    pag.save(buf, format='JPEG', quality=82, optimize=True)
    return buf.getvalue()


def _fogli(part, per_foglio=None, solo=None):
    """Restituisce [(nome_file, png_bytes)] e l'elenco [(n, line_pk)].
    solo: insieme di id di riga; i fogli e l'elenco contengono solo quelle (la numerazione resta quella della pagina)."""
    lines = list(part.lines.all())
    with Image.open(part.image.file.name) as im:
        im = ImageOps.exif_transpose(im).convert('L')
        ritagli = [(l, _ritaglio(im, l)) for l in lines]
        ritagli = [(l, c) for l, c in ritagli if c is not None]
        numerate = [(n, l, c) for n, (l, c) in enumerate(ritagli, start=1)]
        pagina = _miniatura(im, numerate)
    if solo is not None:
        numerate = [x for x in numerate if x[1].pk in solo]
    fogli = [(f'p{part.pk}_pagina_intera.jpg', pagina)]
    font = _font(40)
    per_foglio = per_foglio or RIGHE_PER_FOGLIO
    for k in range(0, len(numerate), per_foglio):
        gruppo = numerate[k:k + per_foglio]
        larghezza = COLONNA_NUMERO + max(c.width for _, _, c in gruppo) + 10
        passo = ALTEZZA_RIGA + 14
        foglio = Image.new('L', (larghezza, passo * len(gruppo) + 10), 255)
        d = ImageDraw.Draw(foglio)
        for i, (n, _l, c) in enumerate(gruppo):
            y = 5 + i * passo
            d.text((8, y + ALTEZZA_RIGA // 2 - 22), str(n), fill=0, font=font)
            foglio.paste(c, (COLONNA_NUMERO, y))
            d.line((0, y + ALTEZZA_RIGA + 7, larghezza, y + ALTEZZA_RIGA + 7), fill=170)
        buf = io.BytesIO()
        foglio.save(buf, format='PNG', optimize=True)
        fogli.append((f'p{part.pk}_righe_{gruppo[0][0]:03d}-{gruppo[-1][0]:03d}.png', buf.getvalue()))
    return fogli, [(n, l.pk) for n, l, _c in numerate]


@login_required
def elenco(request):
    righe = ''.join(
        f'<tr><td><a href="{d.pk}/">{d.name}</a></td><td>{d.parts.count()}</td></tr>'
        for d in _documenti(request.user).order_by('-pk'))
    t = Template('<!doctype html><meta charset=utf-8><title>Oracolo - documenti</title>' + STILE +
                 '<h1>Scambio con Oracolo: scegli il documento</h1>'
                 '<table><tr><th>Documento</th><th>Pagine</th></tr>' + righe + '</table>'
                 '<p><a href="campagna/"><b>Campagne automatiche (pagine scelte da goocr, a lotti)</b></a> | <a href="/">torna a eScriptorium</a></p>')
    return HttpResponse(t.render(RequestContext(request)))


@login_required
def pacchetto(request, doc_pk):
    doc = _documento(request.user, doc_pk)
    pks = [int(x) for x in request.GET.getlist('p') if x.isdigit()]
    parts = doc.parts.filter(pk__in=pks).order_by('order') if pks else doc.parts.none()
    manifest = {'formato': 'goocr-claude-1', 'documento': doc.name, 'documento_id': doc.pk, 'pagine': []}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_STORED) as z:
        for part in parts:
            fogli, righe = _fogli(part)
            for nome, dati in fogli:
                z.writestr(nome, dati)
            manifest['pagine'].append({'part': part.pk, 'titolo': part.title,
                                       'pagina_intera': fogli[0][0],
                                       'fogli': [n for n, _ in fogli[1:]],
                                       'righe': [{'n': n, 'line': lpk} for n, lpk in righe]})
        z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=1))
    nome = f'claude_{slugify(doc.name)[:40]}_{len(manifest["pagine"])}pag.zip'
    resp = HttpResponse(buf.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resp


def fonte_oracolo(dati):
    """Chi ha risposto: il modello che l'Oracolo dichiara nel campo "oracolo" del JSON."""
    nome = str(dati.get('oracolo') or '').strip()[:100]
    return f'Oracolo: {nome}' if nome else 'Oracolo (modello non dichiarato)'


def _importa(doc, testo, user):
    """Formato: {"oracolo": "<modello>", "righe": {"<id riga>": "testo", ...}} (gli id vengono dal manifest)."""
    from core.models import Line, LineTranscription, Transcription
    dati = json.loads(testo[testo.index('{'):testo.rindex('}') + 1])
    righe = dati['righe']
    fonte = fonte_oracolo(dati)
    # controllo prima di scrivere: pagina per pagina, le letture devono coincidere con le altre trascrizioni della riga
    from collections import defaultdict
    from .verifica_lettura import verifica_pagina
    per_pagina = defaultdict(dict)
    for line_pk, contenuto in righe.items():
        riga = Line.objects.only('pk', 'document_part_id').get(pk=int(line_pk), document_part__document=doc)
        per_pagina[riga.document_part_id][int(line_pk)] = str(contenuto)
    rifiutate = []
    for part_pk, nuove in per_pagina.items():
        esito = verifica_pagina(nuove)
        if esito['esito'] == 'rifiutata':
            rifiutate.append(f"pagina {part_pk}: {esito['concordi']} su {esito['confrontabili']} righe coincidono")
    if rifiutate:
        raise ValueError('lettura non coerente con la segmentazione, nulla salvato: ' + '; '.join(rifiutate[:5]))
    trascrizione, _ = Transcription.objects.get_or_create(document=doc, name=TRASCRIZIONE, archived=False)
    parti = set()
    for line_pk, contenuto in righe.items():
        line = Line.objects.select_related('document_part').get(
            pk=int(line_pk), document_part__document=doc)
        lt, creata = LineTranscription.objects.get_or_create(line=line, transcription=trascrizione)
        if not creata:
            lt.new_version()
        lt.version_author = user.username
        lt.version_source = fonte
        lt.content = str(contenuto)
        lt.graphs = None
        lt.avg_confidence = None
        lt.save()
        parti.add(line.document_part)
    for part in parti:
        part.workflow_state = max(part.workflow_state, part.WORKFLOW_STATE_TRANSCRIBING)
        part.calculate_progress()
        part.save()
    return len(righe), fonte


@login_required
def documento(request, doc_pk):
    doc = _documento(request.user, doc_pk)
    esito = ''
    if request.method == 'POST':
        try:
            n, fonte = _importa(doc, request.POST.get('risposta', ''), request.user)
            esito = f'<p class="ok">Importate {n} righe nella trascrizione "{TRASCRIZIONE}" ({html.escape(fonte)}).</p>'
        except Exception as e:
            esito = f'<p class="err">Errore: {type(e).__name__}: {e}</p>'
    parts = list(doc.parts.order_by('order'))
    righe = ''.join(
        f'<tr><td><input type="checkbox" name="p" value="{p.pk}"></td>'
        f'<td>{p.order + 1}</td><td>{p.title}</td><td>{p.lines.count()}</td></tr>' for p in parts)
    t = Template('<!doctype html><meta charset=utf-8><title>Oracolo - {{ nome }}</title>' + STILE +
                 '<h1>Scambio con Oracolo: {{ nome }}</h1>' + esito +
                 '<div class="box"><b>1. Scarica il pacchetto</b> e allegalo in chat a Claude. Contiene, per ogni pagina, la pagina intera ridotta con i numeri delle righe e i fogli con le righe ritagliate.'
                 '<form method="get" action="pacchetto/">'
                 '<p><button type="button" onclick="document.querySelectorAll(\'[name=p]\').forEach(c=>c.checked=true)">tutte</button> '
                 '<button type="button" onclick="document.querySelectorAll(\'[name=p]\').forEach(c=>c.checked=false)">nessuna</button></p>'
                 '<table><tr><th></th><th>N.</th><th>Pagina</th><th>Righe</th></tr>' + righe + '</table>'
                 '<button>Scarica pacchetto</button></form></div>'
                 '<div class="box"><b>2. Incolla la risposta di Claude</b> (il blocco JSON) e premi Importa.'
                 '<form method="post">{% csrf_token %}<textarea name="risposta"></textarea>'
                 '<button>Importa nella trascrizione "Claude"</button></form></div>'
                 '<p><a href="/document/{{ pk }}/images/">torna al documento</a> | <a href="../">altri documenti</a></p>')
    return HttpResponse(t.render(RequestContext(request, {'nome': doc.name, 'pk': doc.pk})))
