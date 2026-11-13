"""goocr: scarica in sottofondo registri di Antenati nella cartella del lotto (v13, R4).

  python3 scarica_lista.py --cartella <cartella del lotto> --lista <file della lista>

Ogni riga della lista è un link, seguito facoltativamente dall'intervallo di pagine:
  https://antenati.cultura.gov.it/ark:/12657/an_ua123456 12-20   registro, pagine dalla 12 alla 20
  https://antenati.cultura.gov.it/ark:/12657/an_ua123456         registro, tutte le pagine
  https://.../Sale_Marasino_1812_Morti_pag1-43.zip               zip già pronto

Per un registro lo script legge l'elenco delle pagine (manifest IIIF), scarica le immagini alla dimensione
massima consentita, e crea uno zip nel formato che il lotto riconosce. Pausa tra le pagine; ogni immagine
ha TENTATIVI tentativi. Se si interrompe, salva lo zip delle pagine già scaricate, con il suffisso _parziale.
Il progresso va in «scaricamento.log» nella cartella del lotto. Non sovrascrive mai un file esistente.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile

DOMINI_AMMESSI = ('antenati.cultura.gov.it', 'antenati.san.beniculturali.it')
TENTATIVI = 3
ATTESA = 5
PAUSA_PAGINE = 1.5
INTESTAZIONI = {'User-Agent': 'Mozilla/5.0 (elParet, uso personale di ricerca)'}


def ammesso(url, domini=DOMINI_AMMESSI):
    p = urllib.parse.urlparse(url)
    if p.scheme not in ('http', 'https') or not p.hostname:
        return False
    return any(p.hostname == d or p.hostname.endswith('.' + d) for d in domini)


def ark_da_link(url):
    m = re.search(r'/ark:/12657/(an_ua\d+)', url)
    return m.group(1) if m else None


def nome_da_link(url):
    nome = urllib.parse.unquote(os.path.basename(urllib.parse.urlparse(url).path))
    return nome if nome.lower().endswith('.zip') else None


def etichetta(url):
    return nome_da_link(url) or ark_da_link(url) or url[:60]


def intervallo(testo, totale):
    """«12-20» → (12, 20); «12» → (12, 12); vuoto → tutte. Limitato alle pagine che esistono."""
    if not testo:
        return 1, totale
    da, _, a = testo.partition('-')
    da = max(1, int(da or 1))
    a = min(totale, int(a or da))
    if da > a:
        raise ValueError(f'intervallo non valido: {testo}')
    return da, a


def _get(url):
    req = urllib.request.Request(url, headers=INTESTAZIONI)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _con_tentativi(fn):
    ultimo = None
    for t in range(1, TENTATIVI + 1):
        try:
            return fn()
        except Exception as e:
            ultimo = e
            if t < TENTATIVI:
                time.sleep(ATTESA)
    raise ultimo


def manifest_del_registro(url):
    p = urllib.parse.urlparse(url)
    pagina = f'{p.scheme}://{p.netloc}/ark:/12657/{ark_da_link(url)}'
    html = _con_tentativi(lambda: _get(pagina)).decode('utf-8', 'replace')
    m = re.search(r"https?://dam-antenati[^\"'\s<]*/manifest", html)
    if not m:
        raise RuntimeError('elenco delle pagine non trovato')
    return json.loads(_con_tentativi(lambda: _get(m.group(0))))


def nome_registro(man):
    """Stesso nome del browser: ultimi due livelli del titolo + tipologia, senza caratteri strani."""
    titolo = re.sub(r'\s*\(oggi[^)]*\)', '', man.get('label') or 'Registro')
    parti = [x.strip() for x in titolo.split('>')][-2:]
    tipo = next((m.get('value', '') for m in man.get('metadata', []) if m.get('label') == 'Tipologia'), '')
    base = re.sub(r'[^\wÀ-ÿ]+', '_', '_'.join(parti) + '_' + tipo)
    return re.sub(r'_+', '_', base).strip('_')


def immagine(servizio, domini):
    """Immagine alla dimensione massima che il server consente (come fa il browser)."""
    if not ammesso(servizio, domini):
        raise RuntimeError('immagine su un dominio non ammesso')
    info = json.loads(_get(servizio + '/info.json'))
    profilo = next((p for p in info.get('profile', []) if isinstance(p, dict)), {})
    area = profilo.get('maxArea', 10_000_000)
    larghezza = min(info['width'], int((area * info['width'] / info['height']) ** 0.5))
    return _get(f'{servizio}/full/{larghezza},/0/default.jpg')


def scrive_zip(percorso, immagini):
    tmp = percorso + '.part'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_STORED) as z:
        for nome, dati in immagini:
            z.writestr(nome, dati)
    os.replace(tmp, percorso)


def scarica_registro(url, richiesta, cartella, domini, log, etich):
    man = manifest_del_registro(url)
    pagine = man['sequences'][0]['canvases']
    da, a = intervallo(richiesta, len(pagine))
    nome = nome_registro(man)
    immagini, interrotto = [], ''
    for n in range(da, a + 1):
        servizio = pagine[n - 1]['images'][0]['resource']['service']['@id']
        try:
            immagini.append((f'{nome}_pag{n:03d}.jpg', _con_tentativi(lambda s=servizio: immagine(s, domini))))
        except Exception as e:
            interrotto = f'pagina {n}: {type(e).__name__}: {e}'
            break
        if n < a:
            time.sleep(PAUSA_PAGINE)
    if not immagini:
        raise RuntimeError(interrotto or 'nessuna pagina scaricata')
    ultima = da + len(immagini) - 1
    file = f'{nome}_pag{da}-{ultima}' + ('_parziale' if interrotto else '') + '.zip'
    destinazione = os.path.join(cartella, file)
    if os.path.exists(destinazione):
        return f'{file}: già presente, non riscaricato'
    scrive_zip(destinazione, immagini)
    esito = f'{file}: {len(immagini)} pagine'
    if interrotto:
        esito += f' (interrotto a {interrotto})'
    return esito


def zip_valido(percorso):
    try:
        with zipfile.ZipFile(percorso) as z:
            if z.testzip() is not None:
                return False, 'file danneggiato'
            n = sum(1 for x in z.namelist() if x.lower().endswith(('.jpg', '.jpeg', '.png')))
            return (True, f'{n} immagini') if n else (False, 'nessuna immagine')
    except (zipfile.BadZipFile, OSError) as e:
        return False, f'non è uno zip valido ({type(e).__name__})'


def scarica_zip(url, cartella, domini):
    """Zip già pronto: scaricato in un file temporaneo, verificato, poi messo a posto."""
    nome = nome_da_link(url)
    destinazione = os.path.join(cartella, nome)
    if os.path.exists(destinazione):
        return f'{nome}: già presente, non riscaricato'
    tmp = destinazione + '.part'
    for t in range(1, TENTATIVI + 1):
        try:
            with open(tmp, 'wb') as f:
                f.write(_get(url))
            break
        except Exception as e:
            if t == TENTATIVI:
                raise
            time.sleep(ATTESA)
    valido, msg = zip_valido(tmp)
    if not valido:
        os.remove(tmp)
        raise RuntimeError(msg)
    os.replace(tmp, destinazione)
    return f'{nome}: scaricato e verificato ({msg})'


def main(argv=None, domini=DOMINI_AMMESSI):
    ap = argparse.ArgumentParser()
    ap.add_argument('--cartella', required=True)
    ap.add_argument('--lista', required=True)
    a = ap.parse_args(argv)
    log_path = os.path.join(a.cartella, 'scaricamento.log')

    def log(msg):
        with open(log_path, 'a', encoding='utf-8') as f:
            f.write(f"{time.strftime('%d/%m %H:%M:%S')} {msg}\n")

    with open(a.lista, encoding='utf-8', errors='replace') as f:
        righe = [r.split() for r in f if r.strip() and not r.lstrip().startswith('#')]
    voci, visti = [], set()
    for parti in righe:
        if parti[0] not in visti:
            visti.add(parti[0])
            voci.append((parti[0], parti[1] if len(parti) > 1 else ''))
    log(f'lista: {len(voci)} voci')
    ok = errori = saltati = 0
    for n, (url, richiesta) in enumerate(voci, 1):
        etich = etichetta(url)
        try:
            if not ammesso(url, domini):
                raise PermissionError('link non ammesso')
            if ark_da_link(url):
                esito = scarica_registro(url, richiesta, a.cartella, domini, log, etich)
            elif nome_da_link(url):
                esito = scarica_zip(url, a.cartella, domini)
            else:
                saltati += 1
                log(f'[{n}/{len(voci)}] saltato (né registro né zip): {url[:120]}')
                continue
            ok += 1
            log(f'[{n}/{len(voci)}] {etich}: {esito}')
        except Exception as e:
            errori += 1
            log(f'[{n}/{len(voci)}] {etich}: non riuscito ({type(e).__name__}: {e})')
    log(f'fine: {ok} riusciti, {errori} non riusciti, {saltati} saltati')
    return 0


if __name__ == '__main__':
    sys.exit(main())
