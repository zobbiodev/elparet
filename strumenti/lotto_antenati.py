#!/usr/bin/env python3
"""goocr: importa e trascrive in automatico una cartella di zip scaricati da Antenati.

Per ogni zip (es. Sale_con_Marasino_1808_Morti_pag1-43.zip):
  1. crea il documento nel progetto, con i metadati ricavati dal nome del file;
  2. carica le immagini in ordine di pagina;
  3. lancia la segmentazione;
  4. quando la segmentazione è finita, lancia la trascrizione con il modello scelto.
Lo script si può fermare e rilanciare: riprende da dove era arrivato, guardando lo stato
sul server (documenti già presenti, pagine già caricate, pagine già segmentate/trascritte).

Uso (in ~/progetti/goocr):
  python3 strumenti/lotto_antenati.py [--cartella DIR] [--modello SaleMarasino-v2]
         [--progetto "Sale con Marasino"] [--finestra 2] [--solo-indici] [--prova]
Solo libreria standard di Python.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zipfile

BASE = 'http://localhost:8080'
STATO_FINE = ('done', 'canceled')


def log(msg):
    print(f'[{dt.datetime.now():%H:%M:%S}] {msg}', flush=True)


# ---------------------------------------------------------------- API
class Api:
    def __init__(self, token):
        self.h = {'Authorization': f'Token {token}', 'Accept': 'application/json'}

    def _req(self, metodo, url, dati=None, tipo=None, tentativi=5):
        if not url.startswith('http'):
            url = BASE + url
        for t in range(tentativi):
            h = dict(self.h)
            if tipo:
                h['Content-Type'] = tipo
            req = urllib.request.Request(url, data=dati, method=metodo, headers=h)
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    corpo = r.read()
                    return json.loads(corpo) if corpo else None
            except urllib.error.HTTPError as e:
                testo = e.read().decode('utf-8', 'replace')[:400]
                if e.code in (502, 503, 504) and t < tentativi - 1:
                    time.sleep(10 * (t + 1)); continue
                raise RuntimeError(f'{metodo} {url} -> HTTP {e.code}: {testo}')
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if t < tentativi - 1:
                    time.sleep(10 * (t + 1)); continue
                raise RuntimeError(f'{metodo} {url} -> {e}')

    def get(self, url):
        return self._req('GET', url)

    def post(self, url, dati):
        return self._req('POST', url, json.dumps(dati).encode(), 'application/json')

    def tutti(self, url):
        """Segue la paginazione di DRF."""
        risultati = []
        sep = '&' if '?' in url else '?'
        url = f'{url}{sep}page_size=500'
        while url:
            r = self.get(url)
            if isinstance(r, list):
                return r
            risultati += r.get('results', [])
            url = r.get('next')
        return risultati

    def carica_immagine(self, doc_pk, nome, dati):
        confine = uuid.uuid4().hex
        corpo = (f'--{confine}\r\nContent-Disposition: form-data; name="image"; filename="{nome}"\r\n'
                 f'Content-Type: image/jpeg\r\n\r\n').encode() + dati + f'\r\n--{confine}--\r\n'.encode()
        return self._req('POST', f'/api/documents/{doc_pk}/parts/', corpo,
                         f'multipart/form-data; boundary={confine}')


def token_admin():
    codice = ("from rest_framework.authtoken.models import Token;"
              "from django.contrib.auth import get_user_model;"
              "u=get_user_model().objects.filter(is_superuser=True).order_by('pk').first();"
              "print('TOKEN='+Token.objects.get_or_create(user=u)[0].key)")
    out = subprocess.run(['docker', 'compose', 'exec', '-T', 'web', 'python', 'manage.py', 'shell', '-c', codice],
                         capture_output=True, text=True).stdout
    m = re.search(r'TOKEN=(\w+)', out)
    if not m:
        sys.exit('Impossibile ottenere il token API: eScriptorium è acceso? (docker compose ps)')
    return m.group(1)


# ---------------------------------------------------------------- nomi e metadati
RX = re.compile(r'^(?P<comune>.+?)_(?P<a1>1[5-9]\d\d)(?:_(?P<a2>1[5-9]\d\d))?_(?P<tipo>.+?)_pag(?P<p1>\d+)-(?P<p2>\d+)$')


def analizza(nome_zip):
    base = os.path.splitext(os.path.basename(nome_zip))[0]
    if re.search(r' \(\d+\)$', base):
        return None                      # copia doppia scaricata due volte
    m = RX.match(base)
    if not m:
        return None
    tipo = m['tipo'].replace('_', ' ')
    indice = tipo.endswith(' indice')
    if indice:
        tipo = tipo[:-len(' indice')] + ', indice'
    comune = m['comune'].replace('_', ' ')
    anni = m['a1'] + (f"-{m['a2']}" if m['a2'] else '')
    return {'nome': base, 'indice': indice, 'anno': int(m['a1']), 'pagine': int(m['p2']),
            'metadati': {'Archivio': 'Archivio di Stato di Brescia', 'Fondo': 'Stato civile napoleonico',
                         'Comune': comune, 'Tipo': tipo, 'Anni': anni, 'Pagine': m['p2'],
                         'Importato da': os.path.basename(nome_zip)}}


def immagini(zf):
    nomi = [n for n in zf.namelist() if n.lower().endswith(('.jpg', '.jpeg', '.png')) and not n.startswith('__MACOSX')]
    num = lambda n: int((re.findall(r'(\d+)', os.path.basename(n)) or ['0'])[-1])
    return sorted(nomi, key=num)


# ---------------------------------------------------------------- passi
def prepara(api, z, info, progetto_slug, esistenti):
    """Crea documento e metadati se mancano, carica le immagini mancanti. Restituisce il pk."""
    doc = esistenti.get(info['nome'])
    if doc is None:
        doc = api.post('/api/documents/', {'name': info['nome'], 'project': progetto_slug, 'main_script': 'Latin',
                                           'read_direction': 'ltr', 'line_offset': 0, 'show_confidence_viz': True})
        for k, v in info['metadati'].items():
            api.post(f"/api/documents/{doc['pk']}/metadata/", {'key': {'name': k}, 'value': str(v)})
        esistenti[info['nome']] = doc
        log(f"  creato documento {doc['pk']}")
    pk = doc['pk']
    gia = {p.get('original_filename') or p.get('filename') for p in api.tutti(f'/api/documents/{pk}/parts/')}
    with zipfile.ZipFile(z) as zf:
        nomi = immagini(zf)
        mancanti = [n for n in nomi if os.path.basename(n) not in gia]
        for i, n in enumerate(mancanti, 1):
            api.carica_immagine(pk, os.path.basename(n), zf.read(n))
            if i % 10 == 0 or i == len(mancanti):
                log(f'  caricate {i}/{len(mancanti)} immagini')
    return pk


def stato_pagine(api, pk):
    parti = api.tutti(f'/api/documents/{pk}/parts/')
    return parti, [p.get('workflow') or {} for p in parti]


def tutte(workflows, passo, stati=STATO_FINE):
    return bool(workflows) and all(w.get(passo) in stati for w in workflows)


def main():
    ap = argparse.ArgumentParser()
    dl = subprocess.run(['cmd.exe', '/c', 'echo %USERPROFILE%'], capture_output=True, text=True, errors='replace').stdout.strip()
    predefinita = subprocess.run(['wslpath', dl], capture_output=True, text=True).stdout.strip() + '/Downloads' if dl else '.'
    ap.add_argument('--cartella', default=predefinita)
    ap.add_argument('--modello', default='SaleMarasino-v2')
    ap.add_argument('--progetto', default='Sale con Marasino')
    ap.add_argument('--finestra', type=int, default=2, help='documenti in segmentazione contemporaneamente')
    ap.add_argument('--passi', default='lines', choices=['lines', 'both'], help='lines = solo righe (più veloce)')
    ap.add_argument('--solo-indici', action='store_true')
    ap.add_argument('--prova', action='store_true', help='mostra cosa farebbe, senza fare nulla')
    a = ap.parse_args()

    zips = sorted(os.path.join(a.cartella, f) for f in os.listdir(a.cartella) if f.lower().endswith('.zip'))
    lavori = []
    for z in zips:
        info = analizza(z)
        if info and (info['indice'] or not a.solo_indici):
            lavori.append((z, info))
        elif not info:
            log(f'salto (nome non riconosciuto o copia doppia): {os.path.basename(z)}')
    lavori.sort(key=lambda zi: (not zi[1]['indice'], zi[1]['anno'], zi[1]['nome']))
    tot_pag = sum(i['pagine'] for _, i in lavori)
    log(f'{len(lavori)} registri da trattare, {tot_pag} pagine; indici per primi')
    if a.prova:
        for z, i in lavori:
            print(f"  {'IND' if i['indice'] else '   '} {i['nome']:60} {i['pagine']:4} pag  {i['metadati']['Tipo']}")
        return

    api = Api(token_admin())
    progetti = api.tutti('/api/projects/')
    prog = next((p for p in progetti if p['name'] == a.progetto), None) or api.post('/api/projects/', {'name': a.progetto})
    log(f"progetto: {prog['name']} ({prog['slug']})")
    modelli = [m for m in api.tutti('/api/models/') if m.get('name') == a.modello]
    if not modelli:
        sys.exit(f'Modello {a.modello} non trovato in "I miei modelli"')
    modello_pk = max(m['pk'] for m in modelli)
    nome_trascr = f'kraken:{a.modello}'
    esistenti = {d['name']: d for d in api.tutti('/api/documents/')}

    coda = list(lavori)      # da preparare e segmentare
    in_seg = {}              # pk -> nome
    in_tra = {}              # pk -> nome
    finiti = 0
    while coda or in_seg or in_tra:
        # 1. tieni piena la finestra di segmentazione
        while coda and len(in_seg) < a.finestra:
            z, info = coda.pop(0)
            log(f"[{len(lavori) - len(coda)}/{len(lavori)}] {info['nome']}")
            try:
                pk = prepara(api, z, info, prog['slug'], esistenti)
                parti, wf = stato_pagine(api, pk)
                if tutte(wf, 'transcribe', ('done',)):
                    log('  già trascritto: salto'); finiti += 1; continue
                if tutte(wf, 'segment', ('done',)):
                    in_seg[pk] = info['nome']; continue          # passerà subito alla trascrizione
                for _ in range(60):                               # attende la conversione delle immagini
                    if all(w.get('convert') == 'done' for w in wf): break
                    time.sleep(5); parti, wf = stato_pagine(api, pk)
                da_seg = [p['pk'] for p, w in zip(parti, wf) if w.get('segment') not in ('done', 'pending', 'ongoing')]
                if da_seg:
                    api.post(f'/api/documents/{pk}/segment/', {'parts': da_seg, 'steps': a.passi, 'override': True})
                    log(f'  segmentazione avviata su {len(da_seg)} pagine')
                in_seg[pk] = info['nome']
            except Exception as e:
                log(f'  ERRORE: {e}')
        # 2. documenti segmentati -> trascrizione
        for pk, nome in list(in_seg.items()):
            try:
                parti, wf = stato_pagine(api, pk)
                if not tutte(wf, 'segment'):
                    continue
                tr = api.post(f'/api/documents/{pk}/transcriptions/', {'name': nome_trascr})
                ok = [p['pk'] for p, w in zip(parti, wf) if w.get('segment') == 'done']
                api.post(f'/api/documents/{pk}/transcribe/', {'parts': ok, 'model': modello_pk, 'transcription': tr['pk']})
                log(f'segmentato {nome}: trascrizione avviata su {len(ok)} pagine'
                    + (f' ({len(parti) - len(ok)} pagine con errore di segmentazione)' if len(ok) < len(parti) else ''))
                del in_seg[pk]; in_tra[pk] = nome
            except Exception as e:
                log(f'ERRORE su {nome}: {e}'); del in_seg[pk]
        # 3. trascrizioni finite
        for pk, nome in list(in_tra.items()):
            try:
                _, wf = stato_pagine(api, pk)
                if all(w.get('transcribe') in STATO_FINE or w.get('segment') == 'canceled' for w in wf):
                    finiti += 1; del in_tra[pk]
                    log(f'FINITO {nome} ({finiti}/{len(lavori)})')
            except Exception as e:
                log(f'ERRORE su {nome}: {e}')
        time.sleep(15)
    log(f'Tutto finito: {finiti}/{len(lavori)} registri.')


if __name__ == '__main__':
    main()
