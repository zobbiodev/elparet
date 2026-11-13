"""goocr: scarica in sottofondo una lista di zip di Antenati nella cartella del lotto (v13, R4).

  python3 scarica_lista.py --cartella <cartella del lotto> --lista <file con un link per riga>

- accetta solo link ai domini ufficiali di Antenati (vedi DOMINI_AMMESSI)
- ogni zip scaricato viene controllato (integrità e numero di immagini); se non è valido viene scartato
- un file già presente non viene riscaricato né sovrascritto
- il progresso va in «scaricamento.log» nella cartella del lotto, riga per riga
"""
import argparse
import os
import shutil
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

DOMINI_AMMESSI = ('antenati.cultura.gov.it', 'antenati.san.beniculturali.it')
TENTATIVI = 3
ATTESA = 5


def ammesso(url, domini=DOMINI_AMMESSI):
    p = urllib.parse.urlparse(url)
    return p.scheme in ('http', 'https') and p.hostname in domini


def nome_da_link(url):
    nome = urllib.parse.unquote(os.path.basename(urllib.parse.urlparse(url).path))
    return nome if nome.lower().endswith('.zip') else None


def zip_valido(percorso):
    try:
        with zipfile.ZipFile(percorso) as z:
            if z.testzip() is not None:
                return False, 'file danneggiato'
            n = sum(1 for x in z.namelist() if x.lower().endswith(('.jpg', '.jpeg', '.png')))
            return (True, f'{n} immagini') if n else (False, 'nessuna immagine')
    except (zipfile.BadZipFile, OSError) as e:
        return False, f'non è uno zip valido ({type(e).__name__})'


def scarica(url, destinazione):
    """Scarica in un file temporaneo e lo sposta a destinazione solo a download completo."""
    for tentativo in range(1, TENTATIVI + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, tempfile.NamedTemporaryFile(delete=False) as tmp:
                shutil.copyfileobj(r, tmp)
                tmp_nome = tmp.name
            os.replace(tmp_nome, destinazione)
            return True, ''
        except Exception as e:
            if tentativo == TENTATIVI:
                return False, f'{type(e).__name__}: {e}'
            time.sleep(ATTESA)
    return False, 'sconosciuto'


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
        links = [riga.strip() for riga in f if riga.strip() and not riga.startswith('#')]
    links = list(dict.fromkeys(links))
    log(f'lista: {len(links)} link')
    scaricati = scartati = saltati = 0
    for n, url in enumerate(links, 1):
        nome = nome_da_link(url)
        if not ammesso(url, domini) or nome is None:
            log(f'[{n}/{len(links)}] saltato (link non ammesso o senza nome .zip): {url[:120]}')
            saltati += 1
            continue
        destinazione = os.path.join(a.cartella, nome)
        if os.path.exists(destinazione):
            log(f'[{n}/{len(links)}] {nome}: già presente, non riscaricato')
            saltati += 1
            continue
        ok, errore = scarica(url, destinazione)
        if not ok:
            log(f'[{n}/{len(links)}] {nome}: download non riuscito ({errore})')
            scartati += 1
            continue
        valido, msg = zip_valido(destinazione)
        if valido:
            log(f'[{n}/{len(links)}] {nome}: scaricato e verificato ({msg})')
            scaricati += 1
        else:
            os.remove(destinazione)
            log(f'[{n}/{len(links)}] {nome}: scartato ({msg})')
            scartati += 1
    log(f'fine: {scaricati} scaricati, {scartati} scartati, {saltati} saltati')
    return 0


if __name__ == '__main__':
    sys.exit(main())
