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
import shlex
import subprocess
import time
import zipfile

from django.contrib.auth.decorators import login_required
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


_RX_LOG = re.compile(r'\] (?P<nome>[^:]+): (?P<esito>.*)$')


def _esiti_log(d):
    """Ultimo esito di ogni zip nel log dello scaricamento."""
    esiti = {}
    log = os.path.join(d, 'scaricamento.log')
    if os.path.exists(log):
        with open(log, encoding='utf-8', errors='replace') as f:
            for riga in f:
                m = _RX_LOG.search(riga.strip())
                if m:
                    esiti[m['nome']] = m['esito']
    return esiti


def _righe(d):
    """Una riga per zip: presenti nella cartella e in coda nella lista, senza doppioni."""
    from .scarica_lista import etichetta
    esiti = _esiti_log(d)
    righe = {}
    lista = os.path.join(d, 'scaricamento_lista.txt')
    if os.path.exists(lista):
        with open(lista, encoding='utf-8') as f:
            for riga in (x.split() for x in f if x.strip() and not x.lstrip().startswith('#')):
                nome = etichetta(riga[0])
                if nome not in righe:
                    righe[nome] = ('lista', esiti.get(nome, 'in coda'), '')
    for nome in sorted(os.listdir(d)):
        if not nome.lower().endswith('.zip'):
            continue
        ok, msg = verifica_zip(os.path.join(d, nome))
        mb = f'{os.path.getsize(os.path.join(d, nome)) / 1048576:.1f}'
        origine = 'lista' if nome in righe else 'caricato'
        if not ok:
            esito = msg
        elif not _riconosciuto(nome):
            esito = 'nome non riconosciuto'
        else:
            esito = msg
        righe[nome] = (origine, esito, mb)
    return righe


def _tabella(d):
    righe = _righe(d)
    if not righe:
        return '<tr><td colspan="4" class="muted">Cartella vuota.</td></tr>'
    corpo = []
    for nome, (origine, esito, mb) in sorted(righe.items()):
        ok = esito in ('in coda', 'scaricato e verificato') or 'immagini' in esito
        colore = '' if ok or esito == 'in coda' else ' style="color:#b00"'
        corpo.append(f'<tr><td>{html.escape(nome)}</td><td>{origine}</td><td class="num">{mb}</td>'
                     f'<td{colore}>{html.escape(esito)}</td></tr>')
    return ''.join(corpo)


def _in_corso(d):
    log = os.path.join(d, 'scaricamento.log')
    if not os.path.exists(log):
        return False
    with open(log, encoding='utf-8', errors='replace') as f:
        righe = f.read().splitlines()
    if not righe:
        return False
    return not righe[-1].split(' ', 2)[-1].startswith('fine:') and time.time() - os.path.getmtime(log) < 600


def _pagina(request, messaggio=''):
    d = _cartella(request.user)
    token = get_token(request)
    opt_tipi = ''.join(f'<option value="{t}">{t.replace("_", " ")}</option>' for t in TIPI)
    corpo = (
        '<div class="col"><div class="row wrap small" style="gap:8px;align-items:center"><h1 style="margin:0">Caricamento</h1>'
        '<a class="btn btn-o btn-s" href="/goocr/claude/antenati/">Apri Antenati (frame)</a></div>'
        + (f'<div class="small">{messaggio}</div>' if messaggio else '') +
        '<div class="card flat"><form method="post" enctype="multipart/form-data" class="row wrap small" style="gap:6px;align-items:center">'
        f'<input type="hidden" name="csrfmiddlewaretoken" value="{token}">'
        '<b>Zip o foto</b><input type="file" name="file" multiple accept=".zip,.jpg,.jpeg,.png,.heic,.heif">'
        '<input name="comune" placeholder="comune" size="16"><input name="anno" placeholder="anno" size="5" inputmode="numeric">'
        f'<select name="tipo">{opt_tipi}</select><button class="btn btn-f btn-s" type="submit">Carica</button></form></div>'
        '<div class="card flat"><form method="post" enctype="multipart/form-data" class="row wrap small" style="gap:6px;align-items:flex-start">'
        f'<input type="hidden" name="csrfmiddlewaretoken" value="{token}"><input type="hidden" name="azione" value="scarica">'
        '<b>Lista di registri</b><textarea name="lista" rows="3" style="width:420px" placeholder="un link per riga"></textarea>'
        '<input type="file" name="lista_file" accept=".txt">'
        '<button class="btn btn-f btn-s" type="submit"><span class="ms">download</span>Metti tutti in coda</button></form></div>'
        '<div class="card flat" style="overflow-x:auto"><table><thead><tr><th>File</th><th>Origine</th><th>MB</th><th>Esito</th></tr></thead>'
        f'<tbody>{_tabella(d)}</tbody></table></div></div>')
    return guscio(request, 'Caricamento', 'upload', corpo)


def _avvia_scarica(request, d):
    testo = request.POST.get('lista', '')
    if request.FILES.get('lista_file'):
        testo += '\n' + request.FILES['lista_file'].read().decode('utf-8', errors='replace')
    links = list(dict.fromkeys(x.strip() for x in testo.splitlines() if x.strip()))
    if not links:
        return '<span class="err">La lista è vuota.</span>'
    if _in_corso(d):
        return '<span class="err">C\'è già uno scaricamento in corso: aspetta che finisca.</span>'
    lista = os.path.join(d, 'scaricamento_lista.txt')
    with open(lista, 'w', encoding='utf-8') as f:
        f.write('\n'.join(links) + '\n')
    with open(os.path.join(d, 'scaricamento.log'), 'a', encoding='utf-8') as f:
        f.write(f"{time.strftime('%d/%m %H:%M:%S')} avvio: {len(links)} link\n")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scarica_lista.py')
    subprocess.Popen(['sh', '-c', f'nohup python3 {shlex.quote(script)} --cartella {shlex.quote(d)} --lista {shlex.quote(lista)} >/dev/null 2>&1 &'],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).wait()
    return f'<span class="ok">Messi in coda {len(links)} registri. Lo stato è nella tabella.</span>'


@login_required
def upload(request):
    if request.method != 'POST':
        return _pagina(request)
    d = _cartella(request.user)
    if request.POST.get('azione') == 'scarica':
        return _pagina(request, _avvia_scarica(request, d))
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


def _segnalibro():
    """Il codice dello script come indirizzo «javascript:» codificato: il browser lo esegue quando clicchi il segnalibro."""
    import urllib.parse
    percorso = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scarica_registri_antenati.js')
    try:
        with open(percorso, encoding='utf-8') as f:
            codice = f.read()
    except OSError:
        return '#'
    return 'javascript:' + urllib.parse.quote(codice, safe='')


@login_required
def antenati(request):
    """Antenati in un frame, nel tuo browser e con la tua sessione: si naviga qui, si scarica con lo script.
    Il frame non può essere letto da elParet (è un altro sito): niente download automatici da qui."""
    corpo = (
        '<div class="col"><div class="row wrap small" style="gap:8px;align-items:center">'
        '<h1 style="margin:0">Antenati</h1>'
        '<a class="btn btn-o btn-s" href="https://antenati.cultura.gov.it/" target="_blank" rel="noopener">Apri in una scheda</a>'
        f'<a class="btn btn-f btn-s" href="{_segnalibro()}" title="Trascinalo nella barra dei segnalibri, poi cliccalo sulla pagina di Antenati">'
        '<span class="ms">download</span>Scarica registri (trascina in segnalibri)</a>'
        '<span class="muted">Se la pagina resta vuota, il sito non permette di mostrarlo qui: usa «Apri in una scheda».</span></div>'
        '<iframe src="https://antenati.cultura.gov.it/" title="Antenati" '
        'style="width:100%;height:calc(100vh - 170px);border:1px solid var(--ln);border-radius:8px;margin-top:8px"></iframe></div>')
    return guscio(request, 'Antenati', 'upload', corpo)
