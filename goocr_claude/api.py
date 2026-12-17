"""elParet: API JSON per gli agenti (Claude) che usano elParet dal browser di Bruno (stessa origine, sessione già aperta).

Tutto sotto /goocr/claude/api/ (la radice /api/ è di eScriptorium). Elenco ed esempi: GET /goocr/claude/api/
Risposte piccole (paginate, senza campi vuoti); le immagini con Cache-Control. Le POST vogliono l'intestazione X-CSRFToken
(il valore del cookie csrftoken). Nessuna cancellazione: una verifica conserva i valori di prima.
"""
import difflib
import io
import json
import os
import re
import threading
import time
import unicodedata

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from .models import Evento, Evidenza, Ipotesi, Persona, PersonaAlbero, Relazione, Verifica, ruoli_soggetto, STATI_CARTA

MEDIA = '/usr/src/app/media'
WINDOWS_MEDIA = 'E:\\home\\bruno\\elparet_media\\'
CARTELLA_ESPORTA = os.path.join(MEDIA, 'esporta')            # copiata ogni minuto in C:\Users\bruno\elparet_export
WINDOWS_ESPORTA = 'C:\\Users\\bruno\\elparet_export\\'
ORACOLO = os.path.join(MEDIA, 'oracolo_gemini')
TTL = 600
TTL_CATALOGO = 6 * 3600                                      # i registri cambiano di rado

TIPI_API = ('nati', 'morti', 'matrimoni', 'pubblicazioni', 'allegati', 'indice', 'popolazione', 'parrocchiale')
TIPO_EVENTO = {'nati': 'Nascita', 'nascita': 'Nascita', 'morti': 'Morte', 'morte': 'Morte', 'matrimoni': 'Matrimonio',
               'matrimonio': 'Matrimonio', 'pubblicazioni': 'Pubblicazione', 'allegati': 'Allegato'}
RUOLI_API = {
    'soggetto': ('Neonato', 'Defunto', 'Sposo', 'Sposa', 'Coniuge', 'Intestatario'),
    'padre': ('Padre', 'Padre dello sposo', 'Padre della sposa'),
    'madre': ('Madre', 'Madre dello sposo', 'Madre della sposa'),
    'coniuge': ('Coniuge', 'Sposo', 'Sposa'),
    'testimone': ('Testimone',),
}
CAMPI_PERSONA = ('cognome', 'nomi', 'sesso', 'eta', 'professione', 'domicilio')


def _json(dati, status=200):
    return JsonResponse(dati, status=status, safe=False, json_dumps_params={'ensure_ascii': False, 'separators': (',', ':')})


def _errore(msg, status=400):
    return _json({'errore': msg}, status)


def _corpo(request):
    try:
        return json.loads(request.body or '{}')
    except ValueError:
        return None


def _int(v, predefinito=None, minimo=None, massimo=None):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return predefinito
    if minimo is not None:
        n = max(minimo, n)
    if massimo is not None:
        n = min(massimo, n)
    return n


def _pulisci(d):
    """Toglie i campi vuoti (anche annidati)."""
    if isinstance(d, dict):
        return {k: _pulisci(v) for k, v in d.items() if v not in (None, '', [], {}) and _pulisci(v) not in ('', [], {})}
    if isinstance(d, list):
        return [_pulisci(x) for x in d if x not in (None, '', [], {})]
    return d


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


# ---------------------------------------------------------------- catalogo

def _anni(nome):
    m = re.search(r'_(1[5-9]\d\d)(?:[_-](1[5-9]\d\d))?(?=_)', nome)
    if not m:
        return None, None
    da = int(m.group(1))
    return da, int(m.group(2)) if m.group(2) else da


def _tipo(nome):
    from .oracolo_gemini.estrazione import tipo_documento
    n = nome.lower()
    if 'parrocchia' in n:
        sotto = next((t for k, t in (('battesim', 'battesimi'), ('mort', 'morti'), ('matrim', 'matrimoni'),
                                     ('stato_anime', 'stato anime'), ('famigli', 'registro di famiglia'),
                                     ('cresim', 'cresime')) if k in n), '')
        return 'parrocchiale', sotto
    t = tipo_documento(nome) or ''
    sotto = ''
    if t == 'indice':
        sotto = tipo_documento(n.replace('indic', '')) or ''
    return t, sotto


def _pattern(image_name, doc_pk):
    if not image_name:
        return ''
    m = re.match(r'(.*_pag)(\d+)(\.\w+)$', image_name)
    if m:
        return f'{m.group(1)}{{n:0{len(m.group(2))}d}}{m.group(3)}'
    return image_name


def _catalogo(user):
    """Tutti i registri visibili all'utente, con anni, tipo, pagine e se hanno eventi nell'archivio (in cache 6 ore, rifatto appena un registro si aggiunge o si cancella)."""
    impronta = _documenti(user).aggregate(n=Count('pk'), m=Max('pk'))   # registro nuovo, cancellato o appena condiviso: catalogo da rifare
    k = f'elparet:api:catalogo:{user.pk}:{impronta["n"]}:{impronta["m"]}'
    c = cache.get(k)
    if c is not None:
        return c
    from core.models import DocumentPart
    docs = _documenti(user).select_related('project').annotate(n_pagine=Count('parts', distinct=True))
    con_eventi = set(Evento.objects.filter(fonte__documento__in=docs).values_list('fonte__documento_id', flat=True).distinct())
    prima = {}
    for dpk, im in DocumentPart.objects.filter(document__in=docs, order=0).values_list('document_id', 'image'):
        prima[dpk] = im
    c = []
    for d in docs:
        da, a = _anni(d.name)
        tipo, sotto = _tipo(d.name)
        pat = _pattern(prima.get(d.pk), d.pk)
        c.append({'doc_id': d.pk, 'comune': d.project.name if d.project else '', 'comune_id': d.project_id,
                  'nome_registro': d.name, 'anno_da': da, 'anno_a': a, 'tipo': tipo, 'sottotipo': sotto,
                  'n_pagine': d.n_pagine, 'pattern_file': pat,
                  'pattern_windows': (WINDOWS_MEDIA + pat.replace('/', '\\')) if pat else '',
                  'ha_indice_eventi': d.pk in con_eventi})
    c.sort(key=lambda r: (r['comune'], r['anno_da'] or 0, r['nome_registro']))
    cache.set(k, c, TTL_CATALOGO)
    return c


def _filtra_catalogo(user, p):
    righe = _catalogo(user)
    comune = (p.get('comune') or '').strip()
    if comune:
        if comune.isdigit():
            righe = [r for r in righe if r['comune_id'] == int(comune)]
        else:
            cn = _norm(comune)
            righe = [r for r in righe if cn in _norm(r['comune']) or cn in _norm(r['nome_registro'])]
    da, a = _int(p.get('anno_da')), _int(p.get('anno_a'))
    if da:
        righe = [r for r in righe if (r['anno_a'] or 0) >= da]
    if a:
        righe = [r for r in righe if (r['anno_da'] or 9999) <= a]
    tipo = (p.get('tipo') or '').strip().lower()
    if tipo:
        righe = [r for r in righe if tipo in (r['tipo'], r['sottotipo'])]
    return righe


@login_required
@require_GET
def registri(request):
    righe = _filtra_catalogo(request.user, request.GET)
    limite = _int(request.GET.get('limite'), 200, 1, 500)
    offset = _int(request.GET.get('offset'), 0, 0)
    campi = (request.GET.get('campi') or '').split(',') if request.GET.get('campi') else None
    pag = righe[offset:offset + limite]
    if campi:
        pag = [{k: r[k] for k in campi if k in r} for r in pag]
    else:
        pag = [{k: v for k, v in r.items() if k != 'pattern_windows'} for r in pag]
    return _json({'totale': len(righe), 'offset': offset, 'registri': [_pulisci(r) for r in pag]})


@login_required
@require_GET
def copertura(request):
    comune = (request.GET.get('comune') or '').strip()
    if not comune:
        return _errore('serve ?comune=<nome o id>')
    righe = _filtra_catalogo(request.user, {'comune': comune})
    if not righe:
        return _errore('nessun registro per questo comune', 404)
    anni = [x for r in righe for x in (r['anno_da'], r['anno_a']) if x]
    da = _int(request.GET.get('anno_da'), min(anni) if anni else None)
    a = _int(request.GET.get('anno_a'), max(anni) if anni else None)
    per_tipo = {}
    for r in righe:
        chiave = r['tipo'] + (f' {r["sottotipo"]}' if r['sottotipo'] else '')
        t = per_tipo.setdefault(chiave, {})
        for anno in range(r['anno_da'] or 0, (r['anno_a'] or 0) + 1):
            t.setdefault(anno, []).append(r['doc_id'])
    risposta = {}
    for chiave, t in sorted(per_tipo.items()):
        presenti = {anno: docs for anno, docs in t.items() if da and a and da <= anno <= a}
        risposta[chiave] = {'presenti': {str(k): v for k, v in sorted(presenti.items())},
                            'mancanti': [x for x in range(da, a + 1) if x not in t] if da and a else []}
    return _json({'comune': righe[0]['comune'], 'anno_da': da, 'anno_a': a, 'tipi': risposta,
                  'nota': 'mancante = nessun registro di quel tipo in elParet per quell\'anno (può esistere su Antenati)'})


# ---------------------------------------------------------------- pagine e immagini

def _documento(user, doc_id):
    d = _documenti(user).filter(pk=doc_id).first()
    if d is None:
        raise Http404
    return d


def _parte(user, doc_id, n):
    from core.models import DocumentPart
    p = DocumentPart.objects.select_related('document').filter(document__in=_documenti(user), document_id=doc_id,
                                                                order=int(n) - 1).first()
    if p is None:
        raise Http404
    return p


def _json_presenti(pk):
    return [x for x in ('libera', 'estratti', 'atti', 'morti', 'popolazione', 'statoanime')
            if os.path.exists(os.path.join(ORACOLO, f'{x}_{pk}_flash.json'))] + \
           (['kraken'] if os.path.exists(os.path.join(ORACOLO, f'estratti_{pk}_kraken.json')) else [])


@login_required
@require_GET
def pagine(request, doc_id):
    from PIL import Image
    d = _documento(request.user, doc_id)
    k = f'elparet:api:pagine:{d.pk}'
    righe = cache.get(k)
    if righe is None:
        righe = []
        for p in d.parts.order_by('order').only('pk', 'order', 'image'):
            try:
                with Image.open(os.path.join(MEDIA, p.image.name)) as im:
                    w, h = im.size
            except (OSError, ValueError):
                w = h = None
            righe.append({'n': p.order + 1, 'part_id': p.pk, 'file': p.image.name, 'larghezza': w, 'altezza': h})
        cache.set(k, righe, 3600)
    limite = _int(request.GET.get('limite'), 1000, 1, 1000)
    offset = _int(request.GET.get('offset'), 0, 0)
    out = []
    for r in righe[offset:offset + limite]:
        out.append({**r, 'url': f'/goocr/claude/api/img/{d.pk}/{r["n"]}', 'json': _json_presenti(r['part_id'])})
    return _json({'doc_id': d.pk, 'nome_registro': d.name, 'n_pagine': len(righe),
                  'base_windows': WINDOWS_MEDIA, 'pagine': [_pulisci(x) for x in out]})


def _crop(img, testo):
    if not testo:
        return img
    try:
        v = [float(x) for x in testo.split(',')]
    except ValueError:
        return img
    if len(v) != 4:
        return img
    if all(0 <= x <= 1 for x in v):
        v = [v[0] * img.width, v[1] * img.height, v[2] * img.width, v[3] * img.height]
    x0, y0, x1, y1 = (int(round(x)) for x in v)
    x0, x1 = sorted((max(0, x0), min(img.width, x1)))
    y0, y1 = sorted((max(0, y0), min(img.height, y1)))
    if x1 - x0 < 5 or y1 - y0 < 5:
        return img
    return img.crop((x0, y0, x1, y1))


def _elabora(path, w=1400, gray=False, crop='', autocontrast=False):
    from PIL import Image, ImageOps
    with Image.open(path) as im:
        if not crop:                                 # JPEG: decodifica già ridotta, molto più veloce (non col ritaglio in pixel)
            im.draft('RGB', (w, w))
        img = im.convert('L' if gray else 'RGB')
    img = _crop(img, crop)
    if w and img.width > w:
        img = img.resize((w, max(1, round(img.height * w / img.width))), Image.LANCZOS)
    if autocontrast:
        img = ImageOps.autocontrast(img, cutoff=1)
    return img


def _jpeg(img, qualita=85):
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=qualita, optimize=True)
    r = HttpResponse(buf.getvalue(), content_type='image/jpeg')
    r['Cache-Control'] = 'private, max-age=86400'
    return r


def _parametri_img(g):
    return {'w': _int(g.get('w'), 1400, 100, 4000), 'gray': g.get('gray') in ('1', 'true'),
            'crop': g.get('crop', ''), 'autocontrast': g.get('autocontrast') in ('1', 'true')}


@login_required
@require_GET
def immagine(request, doc_id, n):
    p = _parte(request.user, doc_id, n)
    return _jpeg(_elabora(os.path.join(MEDIA, p.image.name), **_parametri_img(request.GET)))


def _riquadro_righe(ids):
    """Riquadro (x0, y0, x1, y1) in pixel che contiene le righe indicate."""
    from core.models import Line
    xs, ys = [], []
    for mask, base in Line.objects.filter(pk__in=ids).values_list('mask', 'baseline'):
        for pt in (mask or base or []):
            xs.append(pt[0]); ys.append(pt[1])
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _riquadro_lettura(part_pk, prima, ultima):
    """Riquadro delle righe prima..ultima (numerate da 1) della lettura Gemini a pagina intera."""
    f = os.path.join(ORACOLO, f'libera_{part_pk}_flash.json')
    if not (prima and ultima and os.path.exists(f)):
        return None
    lette = json.load(open(f)).get('lette') or []
    boxes = [r['box'] for r in lette[int(prima) - 1:int(ultima)] if r.get('box')]
    if not boxes:
        return None
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _immagine_atto(p, numero, par, larga=True):
    """Ritaglio di un atto della pagina: dalle righe dell'evento in archivio, altrimenti dall'estrazione Gemini.
    None se l'atto non si trova o non ha righe."""
    from PIL import Image
    ids = []
    ev = Evento.objects.filter(fonte__parte=p, numero_atto=_int(numero, -1)).first()
    if ev and ev.righe:
        ids = [int(x) for x in re.findall(r'\d+', ev.righe)]
    box = _riquadro_righe(ids) if ids else None
    if not box:                                      # estrazione Gemini: righe di elParet, o riquadri della lettura Gemini
        f = os.path.join(ORACOLO, f'estratti_{p.pk}_flash.json')
        if os.path.exists(f):
            for a in json.load(open(f)).get('atti') or []:
                if str(a.get('numero') or '').strip() == str(numero):
                    box = _riquadro_righe(a.get('righe_id') or []) if a.get('righe_id') else None
                    if not box:
                        box = _riquadro_lettura(p.pk, a.get('prima_riga'), a.get('ultima_riga'))
                    break
    if not box:
        return None
    path = os.path.join(MEDIA, p.image.name)
    with Image.open(path) as im:
        W, H = im.size
    margine = 0.01 * H
    x0, y0, x1, y1 = box
    if larga:                                        # tutta la larghezza della pagina: note a margine comprese
        x0, x1 = 0, W
    crop = f'{max(0, x0 - margine)},{max(0, y0 - margine)},{min(W, x1 + margine)},{min(H, y1 + margine)}'
    return _elabora(path, **{**par, 'crop': crop})


def _riquadro_evento(e):
    """Riquadro delle righe di un evento, anche senza numero d'atto (registri parrocchiali). Una riga abbinata per sbaglio lontano dalle
    altre non conta: si tiene il gruppo di righe vicine più numeroso. Restituisce (x0, y0, x1, y1, righe)."""
    from core.models import Line
    from .api_oracolo import righe_atto
    B = []
    for mask, base in Line.objects.filter(pk__in=[int(x) for x in re.findall(r'\d+', e.righe or '')]).values_list('mask', 'baseline'):
        pts = mask or base or []
        if pts:
            B.append([min(q[0] for q in pts), min(q[1] for q in pts), max(q[0] for q in pts), max(q[1] for q in pts)])
    if not B:
        B = [list(x['bbox']) for x in righe_atto(e) if x.get('bbox')]
    if not B:
        return None
    B.sort(key=lambda b: b[1])
    alt = sorted(b[3] - b[1] for b in B)[len(B) // 2]
    gruppi, fondo = [[B[0]]], B[0][3]
    for b in B[1:]:
        if b[1] - fondo > 2 * alt:
            gruppi.append([])
        gruppi[-1].append(b)
        fondo = max(fondo, b[3])
    B = max(gruppi, key=len)
    return min(b[0] for b in B), min(b[1] for b in B), max(b[2] for b in B), max(b[3] for b in B), B


def _immagine_evento(e, p, par):
    """La striscia dell'atto di un evento; None se non si sa dove sta. Con il numero d'atto prende tutta la larghezza della pagina
    (note a margine); senza, solo la colonna delle sue righe: le foto dei registri parrocchiali hanno due pagine affiancate."""
    from PIL import Image
    if e.numero_atto and not e.righe:
        return _immagine_atto(p, e.numero_atto, par)
    box = _riquadro_evento(e)
    if not box:
        return None
    path = os.path.join(MEDIA, p.image.name)
    with Image.open(path) as im:
        W, H = im.size
    x0, y0, x1, y1 = box[:4]
    mx, my = 0.03 * W, 0.01 * H
    stretti = [b for b in box[4] if b[2] - b[0] <= 0.55 * W]
    if len(stretti) * 2 > len(box[4]):               # una riga che scavalca la piega si porta dietro la pagina accanto: non fa larghezza
        x0, x1 = min(b[0] for b in stretti), max(b[2] for b in stretti)
    if e.numero_atto:
        x0, x1 = 0, W
    return _elabora(path, **{**par, 'crop': f'{max(0, x0 - mx)},{max(0, y0 - my)},{min(W, x1 + mx)},{min(H, y1 + my)}'})


@login_required
@require_GET
def immagine_evento(request, pk):
    """La striscia dell'atto; se le righe non si conoscono, la pagina intera."""
    e = _evento(request.user, pk)
    if not e.fonte.parte_id:
        return _errore(f'evento {pk} senza pagina', 404)
    p, par = e.fonte.parte, _parametri_img(request.GET)
    return _jpeg(_immagine_evento(e, p, par) or _elabora(os.path.join(MEDIA, p.image.name), **par))


@login_required
@require_GET
def atto(request, doc_id, n, numero):
    p = _parte(request.user, doc_id, n)
    img = _immagine_atto(p, numero, _parametri_img(request.GET), larga=request.GET.get('larga', '1') == '1')
    if img is None:
        return _errore(f'atto {numero} non trovato sulla pagina {n} (o senza righe segmentate)', 404)
    return _jpeg(img)


def _immagine_foglio(user, voci, cols=4, w=900, gray=False, autocontrast=False):
    """Più pagine affiancate in un solo JPEG, ognuna con l'etichetta doc/pagina in alto a sinistra."""
    from PIL import Image, ImageDraw, ImageFont
    tasselli = []
    for v in voci[:24]:
        d, n = str(v).split(':', 1)
        p = _parte(user, _int(d, -1), _int(n, -1))
        tasselli.append((f'{d}/{n}', _elabora(os.path.join(MEDIA, p.image.name), w=w, gray=gray, autocontrast=autocontrast)))
    righe = (len(tasselli) + cols - 1) // cols
    alt = [max(t[1].height for t in tasselli[r * cols:(r + 1) * cols]) for r in range(righe)]
    spazio = 8
    tela = Image.new('L' if gray else 'RGB', (cols * w + (cols - 1) * spazio, sum(alt) + (righe - 1) * spazio), 255 if gray else (255, 255, 255))
    draw = ImageDraw.Draw(tela)
    try:
        font = ImageFont.load_default(size=max(18, w // 22))
    except TypeError:
        font = ImageFont.load_default()
    y = 0
    for r in range(righe):
        for c, (etichetta, img) in enumerate(tasselli[r * cols:(r + 1) * cols]):
            x = c * (w + spazio)
            tela.paste(img, (x, y))
            bb = draw.textbbox((x + 6, y + 6), etichetta, font=font)
            draw.rectangle((bb[0] - 4, bb[1] - 4, bb[2] + 4, bb[3] + 4), fill=0 if gray else (200, 0, 0))
            draw.text((x + 6, y + 6), etichetta, fill=255 if gray else (255, 255, 255), font=font)
        y += alt[r] + spazio
    return tela


@login_required
@require_GET
def foglio(request):
    voci = [x for x in (request.GET.get('pagine') or '').split(',') if ':' in x][:24]
    if not voci:
        return _errore('serve ?pagine=<doc>:<n>,<doc>:<n>,... (al massimo 24)')
    return _jpeg(_immagine_foglio(request.user, voci, cols=_int(request.GET.get('cols'), 4, 1, 8),
                                  w=_int(request.GET.get('w'), 900, 100, 1600), gray=request.GET.get('gray') in ('1', 'true'),
                                  autocontrast=request.GET.get('autocontrast') in ('1', 'true')), 80)


# ---------------------------------------------------------------- esportazione in blocco

DIRETTA = '/esporta_windows'                     # C:\\Users\\bruno\\elparet_export montata nel contenitore (scrittura diretta)
CARTELLA_STATO = os.path.join(MEDIA, 'esporta_stato')


def _cartella_uscita():
    return DIRETTA if os.path.isdir(DIRETTA) and os.access(DIRETTA, os.W_OK) else CARTELLA_ESPORTA


def _stato_esporta(nome):
    try:
        return json.load(open(os.path.join(CARTELLA_STATO, nome + '.json')))
    except (OSError, ValueError):
        return None


def _scrivi_stato(nome, stato):
    os.makedirs(CARTELLA_STATO, exist_ok=True)
    tmp = os.path.join(CARTELLA_STATO, nome + '.tmp')
    json.dump(stato, open(tmp, 'w'), ensure_ascii=False)
    os.replace(tmp, os.path.join(CARTELLA_STATO, nome + '.json'))


def _esegui_esporta(nome, cartella, lavori):
    import zipfile
    stato = _stato_esporta(nome)
    fatti = []
    for i, (file, produci) in enumerate(lavori, 1):
        try:
            img, file = produci(file)
            tmp = os.path.join(cartella, '~' + file + '.tmp')
            img.save(tmp, 'JPEG', quality=85, optimize=True)
            os.replace(tmp, os.path.join(cartella, file))
            fatti.append(file)
        except Exception as e:                      # una voce rotta non ferma le altre
            stato.setdefault('errori', []).append(f'{file}: {e}'[:200])
        stato['fatti'] = i
        if i % 5 == 0:
            _scrivi_stato(nome, stato)
    if stato.get('formato') == 'zip':
        tmp = os.path.join(cartella, f'~{nome}.zip.tmp')
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_STORED) as z:
            for f in fatti:
                z.write(os.path.join(cartella, f), f)
        os.replace(tmp, os.path.join(cartella, f'{nome}.zip'))
        for f in fatti:
            os.remove(os.path.join(cartella, f))
        fatti = [f'{nome}.zip']
    stato['file'] = fatti
    stato['stato'] = 'fatto'
    stato['su_windows'] = stato['diretta']           # scritta direttamente su C:: i file ci sono già tutti
    _scrivi_stato(nome, stato)


def _voci_esporta(user, d, par):
    """Le voci richieste come [(nome file, funzione che restituisce (immagine, nome file definitivo))]."""
    larga = d.get('larga', True) not in (False, 0, '0', 'false')
    lavori, n_fogli, n_crop = [], 0, 0

    def pagina(p, file):
        path = os.path.join(MEDIA, p.image.name)
        return lambda f: (_elabora(path, **par), f)

    def atto(p, numero, file):
        path = os.path.join(MEDIA, p.image.name)

        def fai(f):
            img = _immagine_atto(p, numero, par, larga=larga)
            if img is None:                          # ritaglio impossibile: la pagina intera, e lo dice il nome
                return _elabora(path, **par), f.replace('.jpg', '_pagina.jpg')
            return img, f
        return fai

    for v in d.get('pagine') or []:
        if isinstance(v, dict) and v.get('foglio'):
            n_fogli += 1
            voci = [str(x) for x in v['foglio']][:24]
            prima, ultima = voci[0].replace(':', '-'), voci[-1].replace(':', '-')
            file = f'foglio_{n_fogli:02d}_{prima}_{ultima}.jpg'
            cols, w = _int(v.get('cols'), 4, 1, 8), _int(v.get('w'), 900, 100, 1600)
            for x in voci:                           # controlla subito che le pagine esistano
                dd, nn = x.split(':', 1)
                _parte(user, _int(dd, -1), _int(nn, -1))
            lavori.append((file, lambda f, voci=voci, cols=cols, w=w: (
                _immagine_foglio(user, voci, cols=cols, w=w, gray=par['gray'], autocontrast=par['autocontrast']), f)))
            continue
        parti = str(v).split(':', 2)
        if len(parti) < 2:
            raise ValueError(f'voce non valida: {v}')
        doc, n = _int(parti[0], -1), _int(parti[1], -1)
        p = _parte(user, doc, n)
        extra = parti[2] if len(parti) > 2 else ''
        base = f'{doc}_{n:04d}'
        if extra.startswith('atto'):
            numero = extra[4:]
            lavori.append((f'{base}_atto{numero}.jpg', atto(p, numero, None)))
        elif extra.startswith('crop='):
            n_crop += 1
            path = os.path.join(MEDIA, p.image.name)
            lavori.append((f'{base}_crop{n_crop}.jpg', lambda f, path=path, c=extra[5:]: (_elabora(path, **{**par, 'crop': c}), f)))
        else:
            lavori.append((f'{base}.jpg', pagina(p, None)))
    for eid in d.get('eventi') or []:
        e = _evento(user, _int(eid, -1))
        f = e.fonte
        if not f.parte_id:
            raise ValueError(f'evento {eid} senza pagina')
        p = _parte(user, f.documento_id, f.parte.order + 1)
        base = f'ev{e.pk}_{f.documento_id}_{p.order + 1:04d}'
        if e.numero_atto:
            lavori.append((f'{base}_atto{e.numero_atto}.jpg', atto(p, e.numero_atto, None)))
        elif _riquadro_evento(e):
            lavori.append((f'{base}_ritaglio.jpg', lambda f, e=e, p=p: (_immagine_evento(e, p, par), f)))
        else:
            lavori.append((f'{base}_pagina.jpg', pagina(p, None)))
    return lavori


@login_required
def esporta(request, nome=None):
    """POST: prepara immagini, ritagli e fogli in C:\\Users\\bruno\\elparet_export\\<nome>\\ (lavora in sottofondo).
    GET /esporta/<nome>: a che punto è; GET /esporta/ = ultime esportazioni."""
    if request.method == 'GET':
        if not nome:
            nomi = sorted((f[:-5] for f in os.listdir(CARTELLA_STATO) if f.endswith('.json')), reverse=True)[:30] \
                if os.path.isdir(CARTELLA_STATO) else []
            return _json({'esportazioni': nomi})
        s = _stato_esporta(os.path.basename(nome))
        return _json(s) if s else _errore('esportazione sconosciuta', 404)
    if request.method != 'POST':
        return _errore('usa POST', 405)
    d = _corpo(request)
    if d is None:
        return _errore('JSON non valido')
    if d.get('doc_id') and not d.get('pagine'):
        doc = _documento(request.user, _int(d['doc_id'], -1))
        tot = doc.parts.count()
        da, a = _int(d.get('da'), 1, 1, tot), _int(d.get('a'), tot, 1, tot)
        d['pagine'] = [f'{doc.pk}:{n}' for n in range(da, a + 1)]
    par = {'w': _int(d.get('w'), 1600, 100, 6000), 'gray': bool(d.get('gray')), 'crop': '',
           'autocontrast': bool(d.get('autocontrast'))}
    try:
        lavori = _voci_esporta(request.user, d, par)
    except (ValueError, IndexError) as e:
        return _errore(str(e))
    if not lavori:
        return _errore('serve pagine:[...] (anche "doc:n:atto80", "doc:n:crop=x0,y0,x1,y1", {foglio:[...]}) o eventi:[...] o doc_id (+ da, a)')
    if len(lavori) > 500:
        return _errore('al massimo 500 voci per esportazione')
    prefisso = re.sub(r'[^A-Za-z0-9_-]+', '_', str(d.get('nome_prefisso') or 'esporta'))[:40]
    nome = time.strftime('%Y%m%d-%H%M%S') + '_' + prefisso
    uscita = _cartella_uscita()
    cartella = os.path.join(uscita, nome)
    os.makedirs(cartella, exist_ok=True)
    formato = 'zip' if d.get('formato') == 'zip' else 'jpg'
    diretta = uscita == DIRETTA
    stato = {'nome': nome, 'stato': 'in corso', 'totale': len(lavori), 'fatti': 0, 'formato': formato,
             'cartella_windows': WINDOWS_ESPORTA + nome, 'diretta': diretta, 'su_windows': False,
             'file_previsti': [f'{nome}.zip'] if formato == 'zip' else [f for f, _ in lavori],
             'nota': ('scritta direttamente su C:: quando stato = fatto, su_windows = true e i file sono già tutti lì; '
                      '«file» dà i nomi definitivi (un atto senza ritaglio diventa …_pagina.jpg)') if diretta else
                     'copia su C: entro circa un minuto dalla fine'}
    _scrivi_stato(nome, stato)
    threading.Thread(target=_esegui_esporta, args=(nome, cartella, lavori), daemon=True).start()
    return _json(stato)


# ---------------------------------------------------------------- eventi

def _norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z ]', '', s).strip()


def chiave_cognome(c):
    """Chiave approssimata per le varianti di grafia: doppie semplici, z=s, sci=si, d=t, h/j/y/k normalizzate."""
    n = _norm(c).replace(' ', '')
    n = n.replace('y', 'i').replace('j', 'i').replace('k', 'c').replace('h', '')
    n = n.replace('z', 's').replace('d', 't').replace('sci', 'si')
    return re.sub(r'(.)\1+', r'\1', n)


def _cognomi_indice():
    k = 'elparet:api:cognomi'
    c = cache.get(k)
    if c is None:
        c = {}
        for cog in Persona.objects.exclude(cognome='').values_list('cognome', flat=True).distinct().iterator():
            c.setdefault(chiave_cognome(cog), set()).add(cog)
        cache.set(k, c, TTL)
    return c


VOCALI = set('aeiou')


def _una_differenza(a, b, solo_vocali):
    """True se a e b differiscono per una sola lettera (sostituita, aggiunta o tolta); con solo_vocali la lettera è una vocale."""
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) == len(b):
        diff = [(x, y) for x, y in zip(a, b) if x != y]
        return len(diff) == 1 and (not solo_vocali or (diff[0][0] in VOCALI and diff[0][1] in VOCALI))
    corto, lungo = sorted((a, b), key=len)
    for i in range(len(lungo)):
        if lungo[:i] + lungo[i + 1:] == corto:
            return not solo_vocali or lungo[i] in VOCALI
    return False


def varianti(cognome, fuzzy=1):
    """fuzzy 0: stessa grafia normalizzata (maiuscole, accenti); 1: stessa chiave (doppie, z/s, sci/si, d/t) più una vocale
    diversa (Frasca/Frosca); 2: più una lettera qualsiasi diversa (errori di lettura); 3: somiglianza ampia."""
    idx = _cognomi_indice()
    ch = chiave_cognome(cognome)
    if not ch:
        return []
    if fuzzy <= 0:
        n = _norm(cognome).replace(' ', '')
        return sorted(c for cogs in idx.values() for c in cogs if _norm(c).replace(' ', '') == n)
    trovate = set(idx.get(ch, ()))
    for altra, cogs in idx.items():
        if altra == ch or altra[:1] != ch[:1]:
            continue
        if fuzzy >= 3:
            ok = abs(len(altra) - len(ch)) <= 2 and difflib.SequenceMatcher(None, altra, ch).ratio() >= (0.8 if len(ch) >= 6 else 0.86)
        else:
            ok = len(ch) >= 5 and _una_differenza(altra, ch, solo_vocali=fuzzy == 1)
        if ok:
            trovate |= cogs
    return sorted(trovate)


def _nome_persona(p, eta=True):
    if p is None:
        return ''
    s = f'{p.nomi} {p.cognome}'.strip()
    extra = [x for x in ((p.eta if eta else ''), p.professione) if x]
    return s + (f' ({", ".join(extra)})' if extra else '')


def _ruoli(e):
    rel = {}
    for r in e.relazioni.all():
        rel.setdefault(r.ruolo, []).append((r.ordine, r.persona))
    for v in rel.values():
        v.sort(key=lambda x: x[0])
    return rel


def _primo(rel, *ruoli):
    for r in ruoli:
        if rel.get(r):
            return rel[r][0][1]
    return None


def documento_allegato(e):
    """Che documento è un allegato («fede di morte») o una pubblicazione («seconda pubblicazione»): sta all'inizio degli avvisi."""
    m = re.match(r'documento: ([^;]+)', e.avvisi or '')
    return m.group(1).strip() if m else ''


def _compatto(e, mh):
    rel = _ruoli(e)
    f = e.fonte
    if e.tipo in ('Matrimonio', 'Pubblicazione'):
        con = rel.get('Coniuge', [])
        sogg = _primo(rel, 'Sposo') or (con[0][1] if con else None)
        coniuge = _primo(rel, 'Sposa') or (con[1][1] if len(con) > 1 else None)
    elif e.tipo == 'Allegato':
        sogg = _primo(rel, *ruoli_soggetto(e.tipo))
        coniuge = _primo(rel, 'Sposa', 'Coniuge')
        coniuge = None if coniuge is sogg else coniuge
    else:
        sogg = _primo(rel, 'Neonato', 'Defunto')
        coniuge = _primo(rel, 'Coniuge')
    padre = _primo(rel, 'Padre', 'Padre dello sposo')
    madre = _primo(rel, 'Madre', 'Madre dello sposo')
    d = {'id': e.pk, 'doc_id': f.documento_id, 'pagina': f.pagina, 'n_atto': e.numero_atto, 'anno': e.anno,
         'data_atto': e.data.strftime('%d/%m/%Y') if e.data else e.data_testo, 'tipo': e.tipo, 'origine': e.origine,
         'comune': f.comune, 'soggetto': _nome_persona(sogg), 'padre': _nome_persona(padre, False),
         'madre': _nome_persona(madre, False), 'coniuge': _nome_persona(coniuge),
         'testimoni': [_nome_persona(p) for _o, p in rel.get('Testimone', [])],
         'verificato': e.corretto_a_mano or None, 'mh_ids': mh.get(e.pk)}
    if e.tipo in ('Allegato', 'Pubblicazione'):
        d['documento'] = documento_allegato(e)
    if e.tipo == 'Allegato':
        d['date'] = e.data_testo                     # «atto» = rilascio, «evento» = fatto certificato
    if e.tipo in ('Matrimonio', 'Pubblicazione'):
        d['genitori_coniuge'] = ' / '.join(x for x in (_nome_persona(_primo(rel, 'Padre della sposa'), False),
                                                        _nome_persona(_primo(rel, 'Madre della sposa'), False)) if x)
    return _pulisci(d)


def _mh_per_eventi(ids):
    out = {}
    for ev, ruolo, mh in Evidenza.objects.filter(evento_id__in=ids, annullata=False).exclude(persona__mh_id='') \
            .values_list('evento_id', 'ruolo', 'persona__mh_id'):
        out.setdefault(ev, {})[(ruolo or 'persona').lower()] = mh
    return out


def _eventi_utente(user):
    return Evento.objects.filter(fonte__documento__in=_documenti(user))


def _distanza(a, b, massimo):
    """Distanza di modifica (Levenshtein) fra a e b; se supera massimo restituisce massimo + 1 (si ferma prima)."""
    if abs(len(a) - len(b)) > massimo:
        return massimo + 1
    prec = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prec[j] + 1, cur[j - 1] + 1, prec[j - 1] + (x != y)))
        if min(cur) > massimo:
            return massimo + 1
        prec = cur
    return prec[-1]


def _forma_simile(c):
    return _norm(c).replace(' ', '').replace('j', 'i')


def cognomi_simili(cognome, comune, massimo, gia=()):
    """Letture mai viste prima: i cognomi del comune (testimoni compresi) a distanza di modifica ≤ massimo dal cognome cercato,
    dopo j→i. Molti falsi positivi (Rossini, Bettoni…): vanno guardati sull'immagine. {grafia: distanza}, esclusi quelli in gia."""
    k = f'elparet:api:cognomi_comune:{_norm(comune or "tutti")}'
    tutti = cache.get(k)
    if tutti is None:
        q = Persona.objects.exclude(cognome='')
        if comune:
            q = q.filter(Q(evento__fonte__comune__icontains=comune) | Q(evento__fonte__documento__project__name__icontains=comune))
        tutti = sorted(set(q.values_list('cognome', flat=True).distinct()))
        cache.set(k, tutti, TTL)
    t = _forma_simile(cognome)
    out = {}
    for c in tutti:
        if c in gia:
            continue
        d = _distanza(_forma_simile(c), t, massimo)
        if d <= massimo:
            out[c] = d
    return out


def risolvi_varianti(g, comune=None):
    """Le grafie da cercare: varianti esplicite (varianti=…) o automatiche (cognome=…, fuzzy=…), meno escludi=…, più gli
    alias di lettura del comune (alias=1: grafie lette male e corrette dall'oracolo Claude). Restituisce (grafie, {alias: giusto})."""
    var = []
    if g.get('varianti'):                            # elenco esplicito: niente varianti automatiche
        scelte = {_norm(x).replace(' ', '') for x in g['varianti'].split(',') if x.strip()}
        var = sorted(c for cogs in _cognomi_indice().values() for c in cogs if _norm(c).replace(' ', '') in scelte)
    elif g.get('cognome'):
        var = varianti(g['cognome'], fuzzy=_int(g.get('fuzzy'), 1, 0, 3))
    alias_map = {}
    livello = _int(g.get('alias'), 0, 0, 2) if str(g.get('alias')) != 'true' else 1
    if var and livello:
        from .api_oracolo import alias_per
        alias_map = {k: v for k, v in alias_per(comune, var, livello).items() if k not in var}
        var = sorted(set(var) | set(alias_map))
    if var and g.get('escludi'):                     # escludi=Pez*,Piz*,Bug* (jolly * e ?): vale anche per gli alias
        import fnmatch
        modelli = [x.strip().lower() for x in g['escludi'].split(',') if x.strip()]
        var = [c for c in var if not any(fnmatch.fnmatch(c.lower(), m) for m in modelli)]
        alias_map = {k: v for k, v in alias_map.items() if k in var}
    return var, alias_map


@login_required
@require_GET
def eventi(request):
    from . import fascicoli as fasc
    g = request.GET
    ev = _eventi_utente(request.user)
    allegati = TIPO_EVENTO.get((g.get('tipo') or '').lower()) == 'Allegato' or any(g.get(k) for k in ('documento', 'stato', 'luogo', 'altro_luogo', 'fascicolo'))
    if allegati:
        fasc.aggiorna_se_serve()
    var = []
    ruolo = (g.get('ruolo') or 'qualsiasi').lower()
    ruoli = RUOLI_API.get(ruolo)
    var, alias_map = risolvi_varianti(g, g.get('comune'))
    simili_map = {}
    if g.get('simili') and g.get('cognome'):        # letture sbagliate mai viste: distanza di modifica, separate dagli alias
        simili_map = cognomi_simili(g['cognome'], g.get('comune'), _int(g.get('simili'), 1, 1, 3), set(var))
        if g.get('escludi'):
            import fnmatch
            modelli = [x.strip().lower() for x in g['escludi'].split(',') if x.strip()]
            simili_map = {c: d for c, d in simili_map.items() if not any(fnmatch.fnmatch(c.lower(), m) for m in modelli)}
        var = sorted(set(var) | set(simili_map))
    if g.get('cognome') or g.get('varianti'):
        if not var:
            return _json({'totale': 0, 'varianti': [], 'eventi': []})
        pers = Persona.objects.filter(cognome__in=var)
        if g.get('nome'):
            pers = pers.filter(nomi__icontains=g['nome'])
        if ruoli:
            pers = pers.filter(relazioni__ruolo__in=ruoli)
        if g.get('firmatari') != '1':                # allegati: parroci, sindaci, segretari e notai che firmano non contano
            pers = pers.exclude(relazioni__in=fasc.relazioni_di_chi_firma())
        ev = ev.filter(pk__in=pers.values('evento_id'))
    elif g.get('nome'):
        pers = Persona.objects.filter(nomi__icontains=g['nome'])
        if ruoli:
            pers = pers.filter(relazioni__ruolo__in=ruoli)
        ev = ev.filter(pk__in=pers.values('evento_id'))
    if g.get('padre'):                               # paternità: «fu Giuseppe», «Giuseppe»
        nome_padre = re.sub(r'^(fu|q\.?m\.?|quondam)\s+', '', g['padre'].strip(), flags=re.I)
        ev = ev.filter(Q(relazioni__ruolo__in=RUOLI_API['padre'], relazioni__persona__nomi__icontains=nome_padre) |
                       Q(persone__testo__icontains=nome_padre)).distinct()
    if g.get('comune'):
        c = g['comune']
        ev = ev.filter(Q(fonte__comune__icontains=c) | Q(fonte__documento__project__name__icontains=c) |
                       (Q(fonte__documento__project_id=int(c)) if c.isdigit() else Q(pk=None)))
    if g.get('anno_da'):
        ev = ev.filter(anno__gte=_int(g['anno_da'], 0))
    if g.get('anno_a'):
        ev = ev.filter(anno__lte=_int(g['anno_a'], 9999))
    if g.get('tipo'):
        t = TIPO_EVENTO.get(g['tipo'].lower(), g['tipo'].capitalize())
        ev = ev.filter(tipo=t)
    if g.get('doc_id'):
        ev = ev.filter(fonte__documento_id=_int(g['doc_id'], -1))
    if g.get('documento'):                           # allegati: che documento è («fede di morte», «battesimo», «consenso»)
        ev = ev.filter(tipo__in=('Allegato', 'Pubblicazione'), avvisi__istartswith='documento: ', avvisi__iregex=r'^documento: [^;]*' + re.escape(g['documento'].strip()))
    if g.get('stato'):
        st = fasc.stato_da(g['stato'])
        if st not in STATI_CARTA:
            return _errore('stato: ' + ', '.join(STATI_CARTA))
        ev = fasc.filtra_stato(ev, st)
    if g.get('luogo'):
        ev = fasc.filtra_luogo(ev, g['luogo'])
    if g.get('altro_luogo') in ('1', '0'):
        ev = ev.filter(tipo='Allegato', carta__fuori_comune=g['altro_luogo'] == '1')
    if g.get('fascicolo'):
        ev = ev.filter(carta__fascicolo__chiave=g['fascicolo'])
    if g.get('verificato') in ('1', '0'):
        ev = ev.filter(corretto_a_mano=g['verificato'] == '1')
    limite = _int(g.get('limite'), 100, 1, 200)
    offset = _int(g.get('offset'), 0, 0)
    totale = ev.count()
    pag = list(ev.select_related('fonte', 'carta__fascicolo').prefetch_related('relazioni__persona')
               .order_by('anno', 'data', 'fonte__documento_id', 'fonte__pagina', 'numero_atto', 'pk')[offset:offset + limite])
    mh = _mh_per_eventi([e.pk for e in pag])
    insieme = set(var)
    campi = [x.strip() for x in (g.get('campi') or '').split(',') if x.strip()]
    out = []
    compatti = [_compatto(e, mh) for e in pag]
    fasc.arricchisci(pag, compatti)
    for e, r in zip(pag, compatti):
        if insieme:                                   # la grafia che ha fatto trovare l'evento (nel ruolo cercato, se c'è)
            cand = [(rel.ruolo, rel.persona.cognome) for rel in e.relazioni.all() if rel.persona.cognome in insieme]
            pref = [c for ru, c in cand if not ruoli or ru in ruoli]
            if pref or cand:
                v = pref[0] if pref else cand[0][1]
                r['variante'] = (f'alias:{v}' if v in alias_map else f'simile:{v} ({simili_map[v]})' if v in simili_map else v)
        if campi:
            r = {k: v for k, v in r.items() if k in campi or k == 'id'}
        out.append(r)
    risp = {'totale': totale, 'offset': offset, 'varianti': [v for v in var if v not in simili_map][:80], 'eventi': out}
    if g.get('simili'):
        risp['simili'] = [{'grafia': c, 'distanza': d} for c, d in sorted(simili_map.items(), key=lambda x: (x[1], x[0]))]
    return _json(risp)


def _evento(user, pk):
    e = _eventi_utente(user).select_related('fonte', 'fonte__parte').filter(pk=pk).first()
    if e is None:
        raise Http404
    return e


def _completo(e):
    from .api_oracolo import collegamenti_json, correzioni_di
    f = e.fonte
    n = f.parte.order + 1 if f.parte else f.pagina
    persone = []
    for r in e.relazioni.select_related('persona').order_by('ruolo', 'ordine'):
        p = r.persona
        persone.append(_pulisci({'persona_id': p.pk, 'ruolo': r.ruolo, 'ordine': r.ordine if r.ordine > 1 else None,
                                 **{k: getattr(p, k) for k in CAMPI_PERSONA}, 'testo': p.testo,
                                 'albero': [{'id': x.persona_id, 'mh_id': x.persona.mh_id} for x in p.evidenze.filter(annullata=False).select_related('persona')]}))
    carta = {}
    if e.tipo == 'Allegato':
        from .fascicoli import arricchisci
        arricchisci([e], [carta])
        carta['documento'] = documento_allegato(e)
    return _pulisci({
        **carta,
        'id': e.pk, 'tipo': e.tipo, 'origine': e.origine, 'anno': e.anno,
        'data': e.data.strftime('%d/%m/%Y') if e.data else '', 'data_testo': e.data_testo, 'n_atto': e.numero_atto,
        'foglio': e.foglio, 'luogo': e.luogo, 'avvisi': e.avvisi, 'verificato': e.corretto_a_mano, 'autore': e.autore,
        'fonte': {'doc_id': f.documento_id, 'registro': f.registro or (f.documento.name if f.documento else ''),
                  'comune': f.comune, 'pagina': n, 'part_id': f.parte_id, 'tipo_registro': f.tipo_documento, 'anni': f.anni},
        'persone': persone,
        'immagine': f'/goocr/claude/api/img/{f.documento_id}/{n}' if f.documento_id and n else '',
        'ritaglio_atto': f'/goocr/claude/api/img/{f.documento_id}/{n}/atto/{e.numero_atto}' if e.numero_atto and n else '',
        'pagina_elparet': f'/goocr/claude/pagina/{f.parte_id}/' if f.parte_id else '',
        'verifiche': [{'id': v.pk, 'autore': v.autore, 'oracolo': v.oracolo, 'data': v.data, 'quando': v.creato.isoformat(timespec='minutes'),
                       'campi': v.campi, 'correzioni': correzioni_di(v), 'note': v.note} for v in e.verifiche.order_by('pk')],
        'righe': f'/goocr/claude/api/eventi/{e.pk}/righe',
        **collegamenti_json(e),
    })


@login_required
@require_GET
def evento(request, pk):
    return _json(_completo(_evento(request.user, pk)))


def _data(v):
    from datetime import date
    v = str(v).strip()
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})$', v)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return date.fromisoformat(v)


def _persona_per_ruolo(e, chiave):
    """«soggetto», «padre», «madre», «coniuge», o un ruolo dell'archivio («Padre della sposa»), con «:2» per l'ordine."""
    nome, _, ordine = chiave.partition(':')
    ordine = _int(ordine, 1)
    rel = _ruoli(e)
    if nome == 'soggetto':
        if e.tipo in ('Matrimonio', 'Pubblicazione'):
            return _primo(rel, 'Sposo') or (rel['Coniuge'][0][1] if rel.get('Coniuge') else None)
        return _primo(rel, 'Neonato', 'Defunto')
    if nome == 'coniuge' and e.tipo in ('Matrimonio', 'Pubblicazione'):
        return _primo(rel, 'Sposa') or (rel['Coniuge'][1][1] if len(rel.get('Coniuge', [])) > 1 else None)
    ruolo = {'padre': 'Padre', 'madre': 'Madre', 'coniuge': 'Coniuge', 'testimone': 'Testimone'}.get(nome.lower(), nome)
    for r, lista in rel.items():
        if r.lower() == ruolo.lower():
            for o, p in lista:
                if o == ordine:
                    return p
    return None


MAPPA_RUOLI = {
    'soggetto': 'Nascita: Neonato; Morte: Defunto; Matrimonio/Pubblicazione: Sposo, altrimenti il primo Coniuge',
    'coniuge': 'Matrimonio/Pubblicazione: Sposa, altrimenti il secondo Coniuge; Morte: Coniuge (il vedovo/la vedova)',
    'padre': 'Padre (ordine 1)', 'madre': 'Madre (ordine 1)', 'testimone[:n]': 'Testimone n (predefinito 1)',
    'altri': 'il nome esatto del ruolo nell\'archivio, maiuscole indifferenti, con :n per l\'ordine: Sposo, Sposa, Neonato, '
             'Defunto, Padre dello sposo, Madre della sposa, Ufficiale, Notificante, Padrino…; i ruoli presenti in un '
             'evento sono in eventi/<id> → persone[].ruolo',
}


@login_required
@require_POST
def verifica(request, pk):
    """{campi_corretti:{data, data_testo, anno, n_atto, luogo, soggetto:{nomi,cognome,...}, padre:{...},
    persone:[{persona_id, cognome, ...}]}, note, verificato_da, data}. Salva i valori di prima nella verifica."""
    e = _evento(request.user, pk)
    d = _corpo(request)
    if d is None:
        return _errore('JSON non valido')
    campi = d.get('campi_corretti') or {}
    if not isinstance(campi, dict):
        return _errore('campi_corretti deve essere un oggetto')
    prima, avvisi = {}, []
    try:
        if 'data' in campi:
            prima['data'] = e.data.isoformat() if e.data else ''
            e.data = _data(campi['data']) if campi['data'] else None
            if e.data and 'anno' not in campi:
                prima['anno'] = e.anno
                e.anno = e.data.year
    except ValueError:
        return _errore('data non valida (gg/mm/aaaa o aaaa-mm-gg)')
    for k, attr, conv in (('data_testo', 'data_testo', str), ('anno', 'anno', _int), ('n_atto', 'numero_atto', _int),
                          ('luogo', 'luogo', str)):
        if k in campi:
            prima[k] = getattr(e, attr)
            setattr(e, attr, conv(campi[k]) if campi[k] not in (None, '') else (None if conv is _int else ''))
    modifiche_persone = []
    for x in campi.get('persone') or []:
        p = Persona.objects.filter(pk=_int(x.get('persona_id') or x.get('id'), -1), evento=e).first()
        if p is None:
            avvisi.append(f'persona {x.get("persona_id") or x.get("id")} non è in questo evento')
            continue
        modifiche_persone.append((p, x))
    for chiave, x in campi.items():
        if chiave in ('data', 'data_testo', 'anno', 'n_atto', 'luogo', 'persone') or not isinstance(x, dict):
            continue
        p = _persona_per_ruolo(e, chiave)
        if p is None and not d.get('aggiungi_persone'):
            presenti = sorted({f'{r.ruolo}' + (f':{r.ordine}' if r.ordine > 1 else '') for r in e.relazioni.all()})
            return _errore(f'nessuna persona «{chiave}» in questo evento (ruoli presenti: {", ".join(presenti)}). '
                           'Niente è stato salvato. Per aggiungere davvero una persona nuova manda anche aggiungi_persone: true', 409)
        if p is None:                                 # persona che l'archivio non aveva: la si aggiunge (su richiesta esplicita)
            ruolo = {'soggetto': {'Nascita': 'Neonato', 'Morte': 'Defunto'}.get(e.tipo, 'Coniuge'), 'padre': 'Padre',
                     'madre': 'Madre', 'coniuge': 'Coniuge', 'testimone': 'Testimone'}.get(chiave.partition(':')[0], chiave.partition(':')[0])
            p = Persona.objects.create(evento=e)
            Relazione.objects.create(evento=e, persona=p, ruolo=ruolo, ordine=e.relazioni.filter(ruolo=ruolo).count() + 1)
            prima[chiave] = None
        modifiche_persone.append((p, x))
    for p, x in modifiche_persone:
        vecchio = {}
        for k in CAMPI_PERSONA:
            if k in x:
                vecchio[k] = getattr(p, k)
                setattr(p, k, str(x[k] or '').strip()[:300])
        if vecchio:
            p.save()
            prima.setdefault(f'persona {p.pk}', vecchio)
    autore = str(d.get('verificato_da') or request.user.username)[:100]
    e.corretto_a_mano = True
    e.autore = autore
    e.save()
    v = Verifica.objects.create(evento=e, campi=campi, prima=prima, note=str(d.get('note') or ''), autore=autore,
                                data=str(d.get('data') or '')[:30])
    return _json({'ok': True, 'verifica_id': v.pk, 'avvisi': avvisi, 'evento': _completo(e)})


def _albero_da(d, a=None):
    a = a or PersonaAlbero()
    for k in ('cognome', 'nomi', 'sesso', 'nascita', 'morte', 'mh_id', 'note'):
        if k in d:
            setattr(a, k, str(d[k] or '').strip())
    a.save()
    return a


@login_required
@require_POST
def collega_mh(request, pk):
    """{ruolo: soggetto|padre|madre|coniuge|<ruolo>[:n] | persona_id, mh_id, nomi?, cognome?}: lega la persona dell'atto
    al profilo MyHeritage (crea la persona dell'albero con quel mh_id se non c'è)."""
    e = _evento(request.user, pk)
    d = _corpo(request)
    if not d or not d.get('mh_id'):
        return _errore('serve mh_id')
    if d.get('persona_id'):
        p = Persona.objects.filter(pk=_int(d['persona_id'], -1), evento=e).first()
    else:
        p = _persona_per_ruolo(e, str(d.get('ruolo') or 'soggetto'))
    if p is None:
        return _errore('persona non trovata in questo evento', 404)
    from .api_albero import aggiungi_evidenza
    mh = str(d['mh_id']).strip()
    a = PersonaAlbero.objects.filter(mh_id=mh).first()
    creata = a is None
    if creata:
        a = _albero_da({'cognome': d.get('cognome') or p.cognome, 'nomi': d.get('nomi') or p.nomi, 'sesso': p.sesso, 'mh_id': mh})
        a.origine = 'elparet'
        a.save()
    try:
        ev, nuovo = aggiungi_evidenza(a, {'persona_atto_id': p.pk, 'certezza': d.get('certezza'), 'nota': d.get('nota')},
                                      request.user, str(d.get('verificato_da') or request.user.username)[:100])
    except ValueError as e:
        return _errore(str(e))
    return _json({'ok': True, 'persona_albero': a.pk, 'creata': creata, 'gia_collegata': not nuovo, 'persona_id': p.pk,
                  'evidenza_id': ev.pk})


# ---------------------------------------------------------------- persone dell'albero e ipotesi

def _ipotesi_di(a):
    return Ipotesi.objects.filter(Q(albero=a) | Q(altre=a)).select_related('albero').prefetch_related('altre').distinct().order_by('pk')


def _albero_json(a, completo=False):
    d = {'id': a.pk, 'cognome': a.cognome, 'nomi': a.nomi, 'sesso': a.sesso, 'nascita': a.nascita, 'morte': a.morte,
         'mh_id': a.mh_id, 'note': a.note, 'n_atti': a.evidenze.filter(tipo='atto', annullata=False).count()}
    if completo:
        d['ipotesi'] = [ipotesi_json(i) for i in _ipotesi_di(a)]
    return _pulisci(d)


def _albero(pk):
    a = PersonaAlbero.objects.filter(pk=pk).first()
    if a is None:
        raise Http404
    return a


def ipotesi_json(i):
    """Un'ipotesi con tutte le sue persone. nel_libro: null = da rivedere (resta nei «Ragionamenti»), true = sezione «Ipotesi», false = non si stampa."""
    persone = [i.albero] + [p for p in i.altre.all() if p.pk != i.albero_id]
    return {'id': i.pk, 'persona': i.albero_id, 'persone': [{'id': p.pk, 'nome': f'{p.nomi} {p.cognome}'.strip()} for p in persone],
            'testo': i.testo, 'stato': i.stato, 'forza': i.forza, 'motivo': i.motivo, 'contro': i.contro, 'decide': i.decide, 'fonti': i.fonti,
            'nel_libro': i.nel_libro, 'ordine': i.ordine, 'autore': i.autore, 'aggiornato': i.aggiornato.isoformat(timespec='minutes')}


@login_required
@require_GET
def ipotesi(request):
    """Tutte le ipotesi. Filtri: stato, nel_libro = da rivedere | si | no, persona, cognome. «libri»: dove esce; «vivente»: con «nascondi viventi» non esce."""
    from .libro import ipotesi_stampate
    g, q = request.GET, Ipotesi.objects.select_related('albero').prefetch_related('altre').order_by('pk')
    if g.get('stato'):
        q = q.filter(stato=g['stato'])
    if g.get('nel_libro'):
        scelta = {'da rivedere': None, 'si': True, 'sì': True, 'no': False}
        if g['nel_libro'].lower() not in scelta:
            return _errore('nel_libro: da rivedere, si oppure no')
        q = q.filter(nel_libro=scelta[g['nel_libro'].lower()])
    if g.get('persona'):
        q = q.filter(Q(albero=_int(g['persona'], -1)) | Q(altre=_int(g['persona'], -1)))
    if g.get('cognome'):
        q = q.filter(Q(albero__cognome__iexact=g['cognome']) | Q(altre__cognome__iexact=g['cognome']))
    st = ipotesi_stampate()
    return _json({'ipotesi': [{**ipotesi_json(i), **st.get(i.pk, {'libri': [], 'vivente': None})} for i in q.distinct()]})


@login_required
@require_POST
def persona_ipotesi(request, pk):
    """Crea o aggiorna un'ipotesi: {id?, testo, stato, forza, motivo, contro, decide, fonti:[...], persone:[id,...], nel_libro, ordine}."""
    from .libro import ipotesi_stampate, tocca_libro
    a = _albero(pk)
    d = _corpo(request)
    if not isinstance(d, dict):
        return _errore('serve un oggetto JSON')
    noti = {'id', 'testo', 'stato', 'forza', 'motivo', 'contro', 'decide', 'fonti', 'persone', 'nel_libro', 'ordine', 'autore', 'verificato_da'}
    if set(d) - noti:
        return _errore(f'campi sconosciuti: {sorted(set(d) - noti)}. Ammessi: {sorted(noti)}')
    if d.get('stato') and d['stato'] not in Ipotesi.STATI:
        return _errore(f'stato: uno di {Ipotesi.STATI}')
    if d.get('forza') and d['forza'] not in Ipotesi.FORZE:
        return _errore(f'forza: uno di {Ipotesi.FORZE}, oppure vuota')
    if d.get('nel_libro') not in (None, True, False) or isinstance(d.get('nel_libro'), (int, float)) and not isinstance(d['nel_libro'], bool):
        return _errore('nel_libro: true (sezione «Ipotesi»), false (non si stampa) oppure null (da rivedere)')
    if 'ordine' in d and (isinstance(d['ordine'], bool) or not isinstance(d['ordine'], int) or not 0 <= d['ordine'] <= 9998):
        return _errore('ordine: un numero intero da 0 a 9998 (0 = per forza)')
    altre = None
    if 'persone' in d:
        ids = d['persone'] if isinstance(d['persone'], list) else [d['persone']]
        altre = {_int(x, -1) for x in ids}
        manca = altre - set(PersonaAlbero.objects.filter(pk__in=altre).values_list('pk', flat=True))
        if manca:
            return _errore(f'persone: {len(manca)} id che non sono persone dell\'albero: {[x for x in ids if _int(x, -1) in manca]}')
    if d.get('id'):
        i = Ipotesi.objects.filter(Q(albero=a) | Q(altre=a), pk=_int(d['id'], -1)).first()
        if i is None:
            return _errore('ipotesi inesistente, o non riguarda questa persona', 404)
        if 'testo' in d and not str(d['testo'] or '').strip():
            return _errore('il testo non può restare vuoto')
    else:
        if not str(d.get('testo') or '').strip():
            return _errore('serve testo')
        i = Ipotesi(albero=a)
    for k in ('testo', 'motivo', 'contro', 'decide', 'forza'):
        if k in d:
            setattr(i, k, str(d[k] or ''))
    if d.get('stato'):
        i.stato = d['stato']
    if 'fonti' in d:
        i.fonti = d['fonti'] if isinstance(d['fonti'], list) else [d['fonti']]
    for k in ('nel_libro', 'ordine'):
        if k in d:
            setattr(i, k, d[k])
    i.autore = str(d.get('autore') or d.get('verificato_da') or request.user.username)[:100]
    i.save()
    if altre is not None:
        i.altre.set(altre - {i.albero_id})
    tocca_libro()                                          # le persone collegate non cambiano «aggiornato»
    return _json({**_albero_json(a, True), 'ipotesi_salvata': {**ipotesi_json(i), **ipotesi_stampate().get(i.pk, {'libri': [], 'vivente': None})}})


# ---------------------------------------------------------------- elenco

ENDPOINT = [
    ('GET', 'registri', 'Catalogo dei registri. Filtri: comune (nome o id), anno_da, anno_a, tipo (' + '|'.join(TIPI_API) +
     ' o sottotipo: battesimi, matrimoni…), limite, offset, campi=doc_id,nome_registro', 'registri?comune=Lumezzane&anno_da=1806&anno_a=1810&tipo=nati'),
    ('GET', 'copertura', 'Anni presenti/mancanti per tipo di registro di un comune', 'copertura?comune=Caino'),
    ('GET', 'documenti/<doc_id>/pagine', 'Pagine di un documento: n, part_id, file, larghezza, altezza, url, JSON disponibili', 'documenti/1436/pagine'),
    ('GET', 'img/<doc_id>/<n>', 'Immagine JPEG elaborata: w (100-4000, predefinito 1400), gray=1, autocontrast=1, crop=x0,y0,x1,y1 (frazioni 0-1 o pixel)', 'img/1436/25?w=1200&gray=1&crop=0,0.4,1,0.8'),
    ('GET', 'img/<doc_id>/<n>/atto/<numero>', 'Ritaglio di un atto (dalle righe dell\'evento o dell\'estrazione Gemini); larga=0 per stringere ai lati', 'img/1436/25/atto/69'),
    ('GET', 'foglio', 'Fino a 24 pagine affiancate in un JPEG con etichetta doc/pagina: pagine, cols, w (per pagina), gray', 'foglio?pagine=1436:24,1436:25,1436:26&cols=3&w=700'),
    ('POST', 'esporta', 'Immagini in blocco, scritte direttamente in C:\\Users\\bruno\\elparet_export\\<nome>\\ (in sottofondo, al massimo 500 voci). pagine: "doc:n" (pagina), "doc:n:atto80" (ritaglio dell\'atto; larga=false per stringere), "doc:n:crop=x0,y0,x1,y1", {foglio:["doc:n",...], cols, w}; oppure eventi:[id,...] (ritaglio dell\'atto di ogni evento, anche senza numero; pagina intera con _pagina nel nome solo se le righe non si conoscono); oppure doc_id + da, a. Opzioni comuni: w, gray, autocontrast, formato: jpg|zip, nome_prefisso. File: 231_0042.jpg, 231_0042_atto80.jpg, 231_0042_crop1.jpg, foglio_01_113-2_113-5.jpg, ev44036_231_0042_atto80.jpg', 'esporta  {"pagine":["231:42","231:42:atto80",{"foglio":["113:2","113:3","113:4","113:5"],"cols":2,"w":900}],"eventi":[44036],"nome_prefisso":"fam6"}'),
    ('GET', 'esporta/<nome>', 'Stato: fatti/totale, file (nomi definitivi), errori; su_windows=true quando i file sono tutti su C: (scrittura diretta: insieme a stato=fatto)', 'esporta/20261215-101500_fam6'),
    ('GET/POST', 'richieste', 'Richieste di documenti a persone ed enti. GET ?stato=&persona=&mh_id=&q=. POST {chiave, oggetto, perche (obbligatorio: quale persona o legame documenta), mh_id|persona_id|famiglia_id (obbligatorio), contatto_id|contatto:{nome,tipo,email,…}, note, autore} → stato proposta', 'richieste?stato=proposta'),
    ('GET/POST', 'richieste/<id o chiave>', 'Una richiesta con storico e messaggi. POST {autore, stato, nota, oggetto, perche, note, mh_id, contatto_id, evidenza}. Stati: proposta → in preparazione → da inviare → inviata → risposta → chiusa | sospesa. Gli agenti arrivano al massimo a «da inviare»: inviata, risposta e chiusa le segna Bruno dalla pagina (403). Con stato risposta, evidenza {evento_id, ruolo} o {tipo: indizio, titolo, etichetta} diventa un\'evidenza sulla persona', 'richieste/comune_esempio_rossi'),
    ('POST', 'richieste/<id o chiave>/messaggi', 'Messaggio di una richiesta: {data GG/MM/AAAA, direzione inviato|ricevuto|bozza, mezzo, testo, allegati, thread_gmail, autore}', ''),
    ('GET/POST', 'contatti', 'Persone ed enti. POST {id?, nome, tipo parrocchia|comune|archivio|ricercatore|altro, email, telefono, indirizzo, verificato (vuole fonte_verifica), id_artefatto, note}', 'contatti?q=Lumezzane'),
    ('GET/POST', 'lavori', 'Coda per l\'agente del browser (caricamenti su MyHeritage). POST {profilo_mh, azione compila_campo|aggiungi_nota|aggiungi_foto|tagga_foto|aggiungi_fonte|aggiungi_fatto, campo, valore, foto, istruzioni, proposto_da}. Per correggere una data: azione cambia_data {profilo_mh, campo nascita|morte|matrimonio, coniuge_mh (solo matrimonio), fonte doc:pag, proposto_da: Ricercatore}, il valore lo prende da elParet. Rifiuta unioni, scollegamenti e cancellazioni', 'lavori?stato=da%20fare'),
    ('GET', 'lavori/attesa', 'Il giro verso MyHeritage: da_mettere_in_coda, in_coda (scheda e istruzioni), falliti, da_controllare (persone di MyHeritage non create né abbinate dal GEDCOM perché somigliano a una in attesa)', 'lavori/attesa'),
    ('GET', 'lavori/allineare', 'Differenze fra elParet e l\'ultimo GEDCOM di MyHeritage, una riga per campo: su_myheritage, in_elparet, verso (elparet = da portare su MyHeritage; myheritage = più nuovo là, non sovrascrivere; da guardare), fonte, in_coda. Filtri verso, campo, mh_id. È un elenco: le correzioni passano dalla coda, le date con cambia_data', 'lavori/allineare?verso=elparet'),
    ('POST', 'lavori/<id>', 'Esito di un lavoro: {stato in corso|fatto|fallito|annullato, esito (obbligatorio per fatto e fallito), eseguito_da}. Un lavoro fatto non si rifà', ''),
    ('GET', 'eventi', 'Ricerca negli eventi: cognome con varianti di grafia (fuzzy=1 predefinito: doppie, z/s, sci/si, d/t e una vocale diversa; 0 = grafia esatta; 2 = anche una consonante diversa; 3 = somiglianza ampia); varianti=Rossetti,Roseti,Rosseti (elenco esplicito, al posto di cognome); escludi=Pez*,Piz*,Pase* (jolly); alias=1 (anche le grafie lette male già corrette dall\'oracolo Claude: variante «alias:Bossetti»; alias=2 anche gli alias ambigui, cioè grafie che sono anche cognomi veri); simili=1|2|3 (letture mai viste prima: tutti i cognomi del comune, testimoni compresi, a distanza di modifica ≤ N dopo j→i; elencati a parte in «simili» con la distanza, variante «simile:Martinj (2)»; molti falsi positivi, da guardare sull\'immagine; con escludi si tolgono); nome, padre («fu Giuseppe»), comune, anno_da, anno_a, tipo (nati|morti|matrimoni|pubblicazioni|allegati), documento (allegati e pubblicazioni: «fede di morte», «battesimo», «consenso», «seconda pubblicazione»), solo allegati: stato (da guardare|letta|non nostra|non leggibile), luogo (del fatto, grafie tollerate), altro_luogo=1 (fatto fuori dal comune del registro), fascicolo (id), firmatari=1 (conta anche parroci, sindaci, segretari e notai che firmano: di base esclusi) (per gli allegati la data è quella del fatto certificato, quindi anche del Settecento), ruolo (soggetto|padre|madre|coniuge|testimone|qualsiasi), doc_id, verificato=1|0, campi=id,anno,tipo,soggetto,padre,madre,variante, limite (≤200), offset. Ogni evento ha «variante»: la grafia che l\'ha fatto trovare', 'eventi?cognome=Rossetti&escludi=Pez*,Piz*,Pase*,Pasa*&comune=Lumezzane&ruolo=soggetto&campi=id,anno,tipo,soggetto,padre,variante'),
    ('GET', 'fascicoli', 'Le carte allegate raccolte per matrimonio (1806-1815): sposi, genitori, pagine, atto di matrimonio, certezza. Filtri cognome e nome (sposi e genitori; carte=1 cerca anche fra le altre persone delle carte), comune, anno_da, anno_a, doc_id, certezza=certo|probabile', 'fascicoli?cognome=Rossi&comune=Iseo'),
    ('GET', 'fascicoli/<id>', 'Un fascicolo con le carte in ordine: chi è ogni intestatario per la coppia, di chi sono i genitori, perché la carta sta lì, pagine mai lette. L\'id può essere una pagina qualunque del fascicolo', 'fascicoli/48:60'),
    ('GET', 'allegati/candidati', 'Carte che somigliano a persone dell\'albero, con punteggio, motivo e omonimi; escluse quelle già guardate (guardate=1 per riaverle). Filtri cognome, persona_id, antenati_di=<persona_id>, comune, forza=forte|media|debole. Proposte: non collega niente', 'allegati/candidati?cognome=Rossi&forza=forte'),
    ('POST', 'eventi/<id>/stato', 'Stato di un allegato: {stato: da guardare | letta sull\'immagine | non è dei nostri | non leggibile, motivo (obbligatorio per «non è dei nostri»), autore}. Resta anche se la pagina viene reindicizzata', ''),
    ('GET', 'eventi/<id>', 'Evento completo: persone con id, fonte, link immagine, ritaglio dell\'atto, verifiche', 'eventi/12345'),
    ('POST', 'eventi/<id>/verifica', 'Salva una lettura fatta sull\'immagine: {campi_corretti:{data:"16/07/1814", n_atto, luogo, soggetto:{nomi:"Catterina", cognome:"Ferrari"}, padre:{...}, "testimone:2":{...}, persone:[{persona_id, eta}]}, note, verificato_da:"claude", data}. I valori di prima restano nella verifica', 'eventi/12345/verifica'),
    ('GET', 'oracolo/tracciato', 'Claude come ORACOLO di elParet: tracciato, priorità, motivi e certezze, una lettura Gemini vera e una lettura Claude d\'esempio', 'oracolo/tracciato'),
    ('POST', 'oracolo/eventi', 'Atti mai estratti, letti sull\'immagine dall\'oracolo Claude: {atti: [{pagina doc:pag, numero, tipo, data_atto, data_evento, ora_evento, atto_matrimonio, nota, persone: [{ruolo, nomi, cognome, sesso, eta, professione, domicilio, nota}]}], autore}. Nascono corretti a mano: le riletture automatiche non li toccano né li duplicano. Assensi = Allegato, pubblicazioni = Pubblicazione, mai Matrimonio. Rifiuta un numero d\'atto già presente sulla pagina (si corregge con oracolo/letture)', ''),
    ('POST', 'oracolo/letture', 'Letture d\'oracolo Claude a lotti (≤100): {letture:[{evento_id, correzioni:[{campo, letto, corretto, motivo, certezza, nota, line_id, bbox}], righe:[{line_id, testo}], note, collega_atti:[id]} | {verifica_id, correzioni:[{campo|*, motivo, certezza}]}], verificato_da}', 'oracolo/letture'),
    ('GET', 'oracolo/correzioni', 'Tutte le correzioni (anche ricavate dalle verifiche vecchie): comune, cognome, campo, motivo, autore, oracolo, da; formato=jsonl per l\'addestramento', 'oracolo/correzioni?comune=Lumezzane&cognome=Rossetti'),
    ('GET/POST', 'oracolo/alias', 'Alias di lettura (grafie lette male → cognome giusto) dalle correzioni con motivo errore_lettura, con stato: attivo, ambiguo (la grafia compare come cognome in ≥3 atti non corretti del comune: Ferraro, Ferrari), escluso, confermato. alias=1 usa attivi e confermati, alias=2 anche gli ambigui. POST {comune, letto, giusto, stato: escluso|confermato|automatico, nota}', 'oracolo/alias?comune=Lumezzane&cognome=Rossetti'),
    ('GET', 'eventi/<id>/righe', 'Righe dell\'atto: line_id, riquadro, testo in uso e testo di ogni livello (per correggere la riga)', 'eventi/104655/righe'),
    ('POST', 'eventi/<id>/collega_atto', 'Voce d\'indice ↔ atto: {atto_id, certezza: verificato_immagine|dedotto, nota}', 'eventi/42657/collega_atto  {"atto_id":43443}'),
    ('GET', 'riconciliazione', 'Voci d\'indice senza atto e atti senza indice per un cognome in un comune, con candidati (stesso tipo, data ±giorni, nome simile, qualsiasi cognome) e punteggio 0-1; pagina probabile per le voci senza candidati. comune, cognome|varianti, escludi, alias=1, anno_da, anno_a, giorni (4), soglia (0.5)', 'riconciliazione?comune=Lumezzane&cognome=Rossetti&anno_da=1806&anno_a=1815&alias=1'),
    ('—', 'ruoli', 'Come si indica una persona in verifica e collega_mh: vedi il campo «ruoli» di questa pagina. Un ruolo che l\'evento non ha dà errore 409 e non salva niente; per aggiungere una persona nuova serve aggiungi_persone: true', ''),
    ('POST', 'eventi/<id>/collega_mh', 'Lega una persona dell\'atto a un profilo MyHeritage: {ruolo: soggetto|padre|madre|coniuge | persona_id, mh_id}', 'eventi/12345/collega_mh  {"ruolo":"soggetto","mh_id":"1234567"}'),
    ('GET/POST', 'persone', 'Persone dell\'albero. GET: cognome (varianti e nomi alternativi), nome, mh_id, nato_da, nato_a, senza_evidenze=1, ipotesi=stato, limite, offset. POST: {id? | mh_id?, cognome, nomi, sesso, nascita, nascita_luogo, morte, morte_luogo, professione, domicilio, soprannome, vivente, note} crea o aggiorna (date GG/MM/AAAA o testo dell\'atto)', 'persone?mh_id=1234567'),
    ('GET', 'persone/senza_evidenze', 'Persone senza nessun atto collegato (stessi filtri di persone)', 'persone/senza_evidenze?cognome=Rossetti&nato_a=1870'),
    ('GET', 'persone/<id>', 'Scheda: dati, genitori, fratelli, coniugi e figli, atti con ritaglio, indizi, nomi alternativi, ipotesi', 'persone/45'),
    ('GET/POST', 'persone/<id>/evidenze', 'Evidenze. POST {evento_id, ruolo | persona_atto_id, certezza: documentato|dedotto|ipotesi, nota} per un atto; {tipo:"indizio", etichetta: sm|fs|geni|rec|src|disc, titolo, url, testo, nota}; {id, annullata:true, nota} annulla (non cancella)', 'persone/45/evidenze'),
    ('POST', 'persone/<id>/nomi', 'Grafia alternativa: {cognome, nomi, tipo: atto|sposata|soprannome|altro, evento_id, nota}', 'persone/45/nomi'),
    ('GET/POST', 'famiglie', 'GET ?persona=<id>. POST {id?, partner1 (padre/marito), partner2 (madre/moglie), matrimonio, matrimonio_luogo, certezza, note, figli:[{persona_id, certezza}]}', 'famiglie?persona=45'),
    ('GET', 'famiglie/<id>', 'Una famiglia con i figli', 'famiglie/1'),
    ('POST', 'famiglie/<id>/figli', 'Aggiunge un figlio: {persona_id, certezza, nota}', 'famiglie/1/figli'),
    ('POST', 'persone/<id>/ipotesi', 'Crea o aggiorna un\'ipotesi: {id?, testo, stato: aperta|confermata|smentita, forza: forte|media|debole, motivo (a favore), contro, decide (documento), fonti:[...], persone:[id,...] (le altre persone), nel_libro: true|false|null, ordine}. Istruzioni: istruzioni?argomento=ipotesi_nel_libro', 'persone/1/ipotesi'),
    ('GET', 'ipotesi', 'Tutte le ipotesi, con i libri in cui escono. Filtri: stato, nel_libro (da rivedere|si|no), persona, cognome', 'ipotesi?nel_libro=da rivedere'),
]


@login_required
@require_GET
def indice(request):
    from django.middleware.csrf import get_token
    # prepara il catalogo per la prossima chiamata (se è già in cache, _catalogo torna subito)
    threading.Thread(target=_catalogo, args=(request.user,), daemon=True).start()
    base = '/goocr/claude/api/'
    return _json({
        'base': base,
        'istruzioni': 'GET /goocr/claude/api/istruzioni: le procedure per gli agenti. Leggi quella del tuo lavoro prima di cominciare.',
        'csrf_token': get_token(request),           # imposta anche il cookie csrftoken

        'autenticazione': 'sessione di elParet (stessa origine). Le POST vogliono l\'intestazione X-CSRFToken con il valore '
                          'del cookie csrftoken e Content-Type: application/json.',
        'come_fare_post': 'prima GET /goocr/claude/api/ e prendi csrf_token (TOKEN), poi:',
        'esempio_post': "fetch('/goocr/claude/api/eventi/1/verifica',{method:'POST',credentials:'same-origin',headers:"
                        "{'Content-Type':'application/json','X-CSRFToken':TOKEN},"
                        "body:JSON.stringify({campi_corretti:{n_atto:12},note:'letto sull\\'immagine',verificato_da:'claude'})})",
        'file_su_windows': {'media': WINDOWS_MEDIA + ' (sola lettura; anche \\\\wsl$\\Ubuntu\\home\\bruno\\elparet_media\\)',
                            'esportazioni': WINDOWS_ESPORTA,
                            'json_oracolo': WINDOWS_MEDIA + 'oracolo_gemini\\<tipo>_<part_id>_flash.json'},
        'ruoli': MAPPA_RUOLI,
        'endpoint': [{'metodo': m, 'url': base + u, 'cosa': c, 'esempio': (base + es) if es else ''} for m, u, c, es in ENDPOINT],
    })
