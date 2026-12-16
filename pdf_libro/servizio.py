"""PDF navigabile del libro di famiglia.

POST /crea   {"html": documento completo, "titolo": …, "segnalibri": [[livello, titolo, pagina], …], "pagine": N}  → {"id": …}
GET  /<id>   202 finché lavora, 200 col PDF, 500 con l'errore, 404 se non c'è (i file si tolgono dopo un'ora).

Il documento arriva già diviso in pagine: qui si stampa com'è e si aggiungono i segnalibri. JavaScript spento e rete chiusa:
la pagina non può né eseguire codice né leggere altri file.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CARTELLA = tempfile.mkdtemp(prefix='pdf_')
LAVORI, DURATA = {}, 3600
UNO_ALLA_VOLTA = ThreadPoolExecutor(max_workers=1)

# Se i caratteri non sono identici a quelli del browser che ha impaginato, una pagina può risultare appena più alta: la si stringe.
STRINGI = """() => { let n = 0; for (const p of document.querySelectorAll('#book > .pg:not(.cov)')) {
  const q = p.getBoundingClientRect(), s = getComputedStyle(p), alto = q.top + parseFloat(s.paddingTop), fine = q.bottom - parseFloat(s.paddingBottom) + 2;
  const C = [...p.children].filter(x => getComputedStyle(x).position !== 'absolute'); if (!C.length) continue;
  const giu = () => Math.max(...C.map(x => x.getBoundingClientRect().bottom)); const z0 = C.map(x => parseFloat(getComputedStyle(x).zoom) || 1);
  for (let z = .98; giu() > fine && z > .6; z -= .02) { C.forEach((x, i) => x.style.zoom = z0[i] * z); if (z > .97) n++; } }
  return n }"""


def caratteri():
    """I caratteri del libro (Georgia, Consolas) presi da Windows, se la cartella è montata: il PDF esce uguale allo schermo."""
    dest = os.path.expanduser('~/.fonts')
    os.makedirs(dest, exist_ok=True)
    for f in glob.glob('/caratteri/*'):
        if re.fullmatch(r'(georgia[biz]?|consola[biz]?)\.ttf', os.path.basename(f).lower()):
            meta = os.path.join(dest, os.path.basename(f).lower())
            try:
                if not os.path.exists(meta):
                    shutil.copyfile(f, meta)
            except OSError as e:                  # senza un carattere il PDF si fa lo stesso, con uno simile
                print('carattere non copiato:', f, e)
    subprocess.run(['fc-cache', '-f', dest], check=False)


def crea(idl, d):
    from playwright.sync_api import sync_playwright
    from pypdf import PdfReader, PdfWriter
    sorgente, grezzo, finito = (os.path.join(CARTELLA, idl + x) for x in ('.html', '.0.pdf', '.pdf'))
    try:
        with open(sorgente, 'w', encoding='utf-8') as f:
            f.write(d.pop('html'))
        url = 'file://' + sorgente
        with sync_playwright() as p:
            b = p.chromium.launch(args=['--disable-dev-shm-usage'])
            c = b.new_context(java_script_enabled=False, viewport={'width': 1250, 'height': 900})
            c.route('**/*', lambda r: r.continue_() if r.request.url == url or r.request.url.startswith('data:') else r.abort())
            pg = c.new_page()
            pg.set_default_timeout(600000)
            pg.emulate_media(media='print')
            pg.goto(url, wait_until='load')
            strette = pg.evaluate(STRINGI)
            pg.pdf(path=grezzo, prefer_css_page_size=True, print_background=True)
            b.close()
        w = PdfWriter(clone_from=PdfReader(grezzo))
        n = len(w.pages)
        if n != d['pagine']:
            raise ValueError(f"pagine del PDF {n}, del libro {d['pagine']}")
        padri = {}
        for liv, titolo, pag in d['segnalibri']:
            padri[liv] = w.add_outline_item(str(titolo)[:200], int(pag), parent=padri.get(liv - 1) if liv else None, is_open=False)
        w.page_mode = '/UseOutlines'          # il lettore si apre con l'elenco dei segnalibri a lato
        w.add_metadata({'/Title': d['titolo'], '/Creator': 'elParet'})
        w.write(finito)
        LAVORI[idl].update(stato='fatto', file=finito)
        print(f"{d['titolo']}: {n} pagine, {strette} ristrette, {os.path.getsize(finito) // 1024} KB, {time.time() - LAVORI[idl]['t']:.0f} s")
    except Exception as e:
        traceback.print_exc()
        LAVORI[idl].update(stato='errore', errore=f'{type(e).__name__}: {str(e)[:300]}')
    finally:
        for f in (sorgente, grezzo):
            if os.path.exists(f):
                os.remove(f)


def pulisci():
    while True:
        time.sleep(300)
        for k, v in list(LAVORI.items()):
            if v['stato'] != 'lavora' and time.time() - v['t'] > DURATA:
                LAVORI.pop(k)
                if v.get('file') and os.path.exists(v['file']):
                    os.remove(v['file'])


class Risposte(BaseHTTPRequestHandler):
    def _manda(self, codice, corpo, tipo='application/json'):
        if not isinstance(corpo, bytes):
            corpo = json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(codice)
        self.send_header('Content-Type', tipo)
        self.send_header('Content-Length', str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_POST(self):
        try:
            d = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
            d['html'], d['titolo'], d['segnalibri'], d['pagine']
        except (ValueError, KeyError, TypeError):
            return self._manda(400, {'errore': 'richiesta non valida'})
        idl = uuid.uuid4().hex
        LAVORI[idl] = {'stato': 'lavora', 't': time.time()}
        UNO_ALLA_VOLTA.submit(crea, idl, d)
        self._manda(200, {'id': idl})

    def do_GET(self):
        v = LAVORI.get(self.path.strip('/'))
        if v is None:
            return self._manda(404, {'errore': 'PDF non trovato'})
        if v['stato'] == 'lavora':
            return self._manda(202, {'stato': 'lavora'})
        if v['stato'] == 'errore':
            return self._manda(500, {'errore': v['errore']})
        with open(v['file'], 'rb') as f:
            self._manda(200, f.read(), 'application/pdf')

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    caratteri()
    threading.Thread(target=pulisci, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', 8010), Risposte).serve_forever()
