"""elParet: scheda Caricamento (v13, R4).

- zip scaricati da Antenati: si controllano (integrità e nome riconosciuto) e si mettono nella cartella del lotto
- foto a mano (JPG, PNG, HEIC): convertite in JPEG (qualità 90, lato lungo max 4000 px), originali conservati
  in «originali/», impacchettate in uno zip con il nome che il lotto riconosce
- nessun file viene sovrascritto: un nome già presente viene rifiutato
"""
import html
import io
import os
import re
import zipfile

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseRedirect
from django.middleware.csrf import get_token

from .ui import guscio

ESTENSIONI_FOTO = ('.jpg', '.jpeg', '.png', '.heic', '.heif')
TIPI = ['Nati', 'Morti', 'Matrimoni_e_Divorzi', 'Matrimoni_pubblicazioni_ed_opposizioni', 'Allegati']
LATO_MAX = 4000
QUALITA = 90


def _cartella(user):
    from .lotto import _cartella as cartella_lotto
    return cartella_lotto(user)


_VENDOR_HEIF = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vendor', '_heif')


def _heic_disponibile():
    """True se pillow-heif si carica: dall'immagine del contenitore oppure dalla copia in vendor/_heif
    (usata quando l'immagine non include la libreria)."""
    import sys
    try:
        import pillow_heif
    except ImportError:
        if os.path.isdir(_VENDOR_HEIF) and _VENDOR_HEIF not in sys.path:
            sys.path.append(_VENDOR_HEIF)
        try:
            import pillow_heif
        except ImportError:
            return False
    pillow_heif.register_heif_opener()
    return True


def _converti_foto(dati, nome):
    """Restituisce i byte JPEG della foto (HEIC incluso) con il lato lungo al massimo LATO_MAX."""
    from PIL import Image, ImageOps
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(dati)))
    img = img.convert('RGB')
    if max(img.size) > LATO_MAX:
        img.thumbnail((LATO_MAX, LATO_MAX))
    uscita = io.BytesIO()
    img.save(uscita, 'JPEG', quality=QUALITA)
    return uscita.getvalue()


def verifica_zip(percorso):
    """(ok, messaggio) per uno zip: integrità e numero di immagini."""
    try:
        with zipfile.ZipFile(percorso) as z:
            if z.testzip() is not None:
                return False, 'file danneggiato'
            immagini = [n for n in z.namelist() if n.lower().endswith(('.jpg', '.jpeg', '.png'))]
            if not immagini:
                return False, 'nessuna immagine dentro lo zip'
            return True, f'{len(immagini)} immagini'
    except (zipfile.BadZipFile, OSError) as e:
        return False, f'non è uno zip valido ({type(e).__name__})'


def _riconosciuto(nome):
    from .lotto_antenati import analizza
    try:
        return analizza(nome) is not None
    except Exception:
        return False


def _nome_pacchetto(comune, anno, tipo, pagine):
    comune_f = re.sub(r'[^0-9A-Za-zÀ-ÿ]+', '_', comune.strip()).strip('_')
    return f'{comune_f}_{anno}_{tipo}_pag1-{pagine}.zip'


def _elenco(d):
    righe = []
    for nome in sorted(os.listdir(d)):
        if not nome.lower().endswith('.zip'):
            continue
        ok, msg = verifica_zip(os.path.join(d, nome))
        riconosciuto = _riconosciuto(nome)
        stato = 'ok' if ok and riconosciuto else ('nome non riconosciuto (verrà saltato)' if ok else msg)
        colore = '' if ok and riconosciuto else ' style="color:#b00"'
        righe.append(f'<tr><td>{html.escape(nome)}</td><td class="num">{os.path.getsize(os.path.join(d, nome)) // 1048576} MB</td>'
                     f'<td{colore}>{html.escape(stato)}</td><td class="small muted">{html.escape(msg)}</td></tr>')
    return ''.join(righe) or '<tr><td colspan="4" class="muted">Nessuno zip nella cartella del lotto.</td></tr>'


def _pagina(request, messaggio=''):
    d = _cartella(request.user)
    heic = 'sì' if _heic_disponibile() else 'no (le foto HEIC vanno convertite prima, oppure installare pillow-heif)'
    opt_tipi = ''.join(f'<option value="{t}">{t.replace("_", " ")}</option>' for t in TIPI)
    corpo = (
        '<div class="col"><h1>Caricamento</h1>'
        f'<div class="small muted">HEIC disponibile: {html.escape(heic)}</div>'
        + (f'<div class="card flat">{messaggio}</div>' if messaggio else '') +
        '<form method="post" enctype="multipart/form-data" class="card flat" style="display:grid;gap:8px;max-width:760px">'
        f'<input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">'
        '<b>1. Zip scaricati da Antenati</b><span class="small muted">Vengono controllati e messi nella cartella del lotto.</span>'
        '<h3 style="margin:10px 0 0">2. Foto a mano</h3>'
        '<span class="small muted">Comune, anno e tipo servono per dare il nome allo zip che il lotto riconosce.</span>'
        '<label>Comune <input name="comune" size="30"></label>'
        '<label>Anno <input name="anno" size="6" inputmode="numeric"></label>'
        f'<label>Tipo <select name="tipo">{opt_tipi}</select></label>'
        '<label>File <input type="file" name="file" multiple accept=".zip,.jpg,.jpeg,.png,.heic,.heif"></label>'
        '<div><button class="btn btn-f" type="submit">Carica</button></div></form>'
        '<h2 style="font-size:16px">Cartella del lotto: verifica</h2>'
        '<div class="card flat" style="overflow-x:auto"><table><thead><tr><th>File</th><th>Dimensione</th><th>Esito</th><th>Dettaglio</th></tr></thead>'
        f'<tbody>{_elenco(d)}</tbody></table></div></div>')
    return guscio(request, 'Caricamento', 'upload', corpo)


@login_required
def upload(request):
    if request.method != 'POST':
        return _pagina(request)
    d = _cartella(request.user)
    esiti = []
    zip_f = [f for f in request.FILES.getlist('file') if f.name.lower().endswith('.zip')]
    foto = [f for f in request.FILES.getlist('file') if f.name.lower().endswith(ESTENSIONI_FOTO)]
    for f in zip_f:
        nome = os.path.basename(f.name)
        destinazione = os.path.join(d, nome)
        if os.path.exists(destinazione):
            esiti.append(f'<p class="err">{html.escape(nome)}: esiste già, non sovrascritto</p>')
            continue
        with open(destinazione, 'wb') as out:
            for pezzo in f.chunks():
                out.write(pezzo)
        ok, msg = verifica_zip(destinazione)
        if not ok:
            os.remove(destinazione)
            esiti.append(f'<p class="err">{html.escape(nome)}: {html.escape(msg)}, scartato</p>')
        else:
            esiti.append(f'<p class="ok">{html.escape(nome)}: caricato ({html.escape(msg)})</p>')
    if foto:
        comune = request.POST.get('comune', '').strip()
        anno = request.POST.get('anno', '').strip()
        tipo = request.POST.get('tipo', '')
        if not comune or not re.fullmatch(r'1[5-9]\d\d', anno) or tipo not in TIPI:
            esiti.append('<p class="err">Per le foto servono comune, anno (4 cifre) e tipo.</p>')
        else:
            esiti.append(_pacchetto(d, foto, comune, anno, tipo))
    return _pagina(request, ''.join(esiti))


def _pacchetto(d, foto, comune, anno, tipo):
    if not _heic_disponibile() and any(f.name.lower().endswith(('.heic', '.heif')) for f in foto):
        return '<p class="err">Le foto HEIC non si possono convertire su questo server: installare pillow-heif.</p>'
    nome_zip = _nome_pacchetto(comune, anno, tipo, len(foto))
    destinazione = os.path.join(d, nome_zip)
    if os.path.exists(destinazione):
        return f'<p class="err">{html.escape(nome_zip)} esiste già: cambia comune, anno o tipo, oppure rinomina il pacchetto precedente.</p>'
    originali = os.path.join(d, 'originali')
    os.makedirs(originali, exist_ok=True)
    try:
        with zipfile.ZipFile(destinazione, 'w', zipfile.ZIP_STORED) as z:
            for n, f in enumerate(sorted(foto, key=lambda x: x.name), 1):
                dati = f.read()
                with open(os.path.join(originali, f'{comune.replace(" ", "_")}_{anno}_{tipo}_{n:04d}_{os.path.basename(f.name)}'), 'wb') as o:
                    o.write(dati)
                z.writestr(f'{n:04d}.jpg', _converti_foto(dati, f.name))
    except Exception as e:
        if os.path.exists(destinazione):
            os.remove(destinazione)
        return f'<p class="err">Conversione non riuscita: {html.escape(type(e).__name__)}: {html.escape(str(e))}</p>'
    ok, msg = verifica_zip(destinazione)
    if not ok:
        os.remove(destinazione)
        return f'<p class="err">Pacchetto scartato: {html.escape(msg)}</p>'
    return (f'<p class="ok">{html.escape(nome_zip)}: {len(foto)} foto convertite in JPEG (originali in «originali»). '
            'Ora è pronto per il lotto.</p>')
