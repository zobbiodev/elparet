#!/usr/bin/env python3
"""goocr: importa e trascrive in automatico una cartella di zip scaricati da Antenati.

Per ogni zip (es. Sale_con_Marasino_1808_Morti_pag1-43.zip):
  1. crea il documento nel progetto, con i metadati ricavati dal nome del file;
  2. carica le immagini in ordine di pagina;
  (fase 1, per tutti gli zip; con --cancella-zip lo zip si cancella appena importato per intero)
  3. lancia la segmentazione;
  4. quando la segmentazione è finita, lancia la trascrizione con il modello scelto.
  (fase 2; i registri importati e non finiti restano in lotto_coda.json, così si riprende anche senza zip)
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
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

BASE = os.environ.get('ELP_BASE', 'http://localhost:8080')   # dentro docker: http://nginx
STATO_FINE = ('done', 'canceled')


def log(msg):
    print(f'[{dt.datetime.now():%H:%M:%S}] {msg}', flush=True)


# ---------------------------------------------------------------- API
class Api:
    def __init__(self, token):
        self.h = {'Authorization': f'Token {token}', 'Accept': 'application/json'}
        if os.environ.get('ELP_HOST'):
            self.h['Host'] = os.environ['ELP_HOST']

    def _req(self, metodo, url, dati=None, tipo=None, tentativi=5):
        if url.startswith('http'):
            p = urllib.parse.urlsplit(url)
            url = p.path + ('?' + p.query if p.query else '')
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


class CartellaZip:
    """Una cartella di pagine (JPEG) con la stessa interfaccia dello zip che serve qui (namelist, read, with): i registri scaricati dal
    Catalogo di elParet arrivano già come cartella e non passano più dallo zip."""
    def __init__(self, percorso):
        self.percorso = percorso

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def namelist(self):
        return sorted(f for f in os.listdir(self.percorso) if os.path.isfile(os.path.join(self.percorso, f)))

    def read(self, nome):
        with open(os.path.join(self.percorso, nome), 'rb') as f:
            return f.read()


def apri(z):
    return CartellaZip(z) if os.path.isdir(z) else zipfile.ZipFile(z)


def elementi(cartella):
    """Zip e cartelle di pagine da importare: i nomi che l'importazione riconosce (comune_anno_tipo_pagA-B)."""
    r = []
    for f in sorted(os.listdir(cartella)):
        p = os.path.join(cartella, f)
        if os.path.isdir(p) and RX.match(f) or f.lower().endswith('.zip'):
            r.append(p)
    return r


def rimuovi(z):
    """Toglie lo zip (o la cartella di pagine) e il .json dei metadati accanto."""
    if os.path.isdir(z):
        shutil.rmtree(z, ignore_errors=True)
    else:
        os.remove(z)
    try:
        os.remove(os.path.splitext(z)[0] + '.json')
    except OSError:
        pass


def analizza(nome_zip):
    base = os.path.splitext(os.path.basename(nome_zip))[0]
    if re.search(r' \(\d+\)$', base):
        return None                      # copia doppia scaricata due volte
    m = RX.match(base)
    if not m:
        return None
    tipo = m['tipo'].replace('_', ' ')
    indice = bool(re.search(r' indice\b', tipo))          # anche «Nati indice Parte 2»
    if indice:
        tipo = re.sub(r' indice\b', ', indice', tipo, count=1)
    comune = m['comune'].replace('_', ' ')
    anni = m['a1'] + (f"-{m['a2']}" if m['a2'] else '')
    meta = {'Archivio': 'Archivio di Stato di Brescia', 'Fondo': 'Stato civile napoleonico',
            'Comune': comune, 'Tipo': tipo, 'Anni': anni, 'Pagine': m['p2'], 'Importato da': os.path.basename(nome_zip)}
    try:       # zip scaricati dal Catalogo di elParet: accanto c'è un .json con archivio e fondo veri del registro
        with open(os.path.splitext(nome_zip)[0] + '.json', encoding='utf-8') as f:
            s = json.load(f)
        if s.get('archivio'):
            meta['Archivio'] = s['archivio']
        if s.get('fondo'):
            meta['Fondo'] = s['fondo']
        if s.get('segnatura'):
            meta['Segnatura'] = s['segnatura']
        if s.get('link'):
            meta['Link Antenati'] = s['link']
        progetto = s.get('progetto') or ''
    except (OSError, ValueError):
        progetto = ''
    return {'nome': base, 'indice': indice, 'anno': int(m['a1']), 'pagine': int(m['p2']), 'metadati': meta, 'progetto': progetto}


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
    with apri(z) as zf:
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
    try:
        dl = subprocess.run(['cmd.exe', '/c', 'echo %USERPROFILE%'], capture_output=True, text=True, errors='replace').stdout.strip()
        predefinita = subprocess.run(['wslpath', dl], capture_output=True, text=True).stdout.strip() + '/Downloads' if dl else '.'
    except Exception:                    # dentro docker (avviato dalla pagina «Carica lotto»)
        predefinita = '.'
    ap.add_argument('--cartella', default=predefinita)
    ap.add_argument('--modello', default='SaleMarasino-v2')
    ap.add_argument('--progetto', default='Sale con Marasino')
    ap.add_argument('--finestra', type=int, default=0, help='registri in segmentazione insieme (0 = tutti)')
    ap.add_argument('--passi', default='lines', choices=['lines', 'both'], help='lines = solo righe (più veloce)')
    ap.add_argument('--solo-indici', action='store_true')
    ap.add_argument('--prova', action='store_true', help='mostra cosa farebbe, senza fare nulla')
    ap.add_argument('--solo-importa', action='store_true', help='importa soltanto: niente segmentazione e trascrizione (le fa l\'autopilota o «Recupera»)')
    ap.add_argument('--progetto-automatico', action='store_true',
                    help='ogni registro va nel comune indicato dal suo file .json (o dal nome del file); se il comune non esiste lo crea')
    ap.add_argument('--recupera', action='store_true',
                    help='niente zip: segmenta e trascrive le pagine dei documenti già sul server che non lo sono mai state')
    ap.add_argument('--solo-comune', action='store_true', help='con --recupera: solo i documenti del comune (--progetto)')
    ap.add_argument('--cancella-zip', action='store_true', help='cancella ogni zip appena importato per intero')
    a = ap.parse_args()

    zips = [] if a.recupera else elementi(a.cartella)
    lavori = []
    for z in zips:
        info = analizza(z)
        if info and (info['indice'] or not a.solo_indici):
            lavori.append((z, info))
        elif not info:
            log(f'salto (nome non riconosciuto o copia doppia): {os.path.basename(z)}')
    lavori.sort(key=lambda zi: (not zi[1]['indice'], zi[1]['anno'], zi[1]['nome']))
    tot_pag = sum(i['pagine'] for _, i in lavori)
    log(f'{len(lavori)} zip da importare, {tot_pag} pagine; indici per primi')
    if a.prova:
        for z, i in lavori:
            print(f"  {'IND' if i['indice'] else '   '} {i['nome']:60} {i['pagine']:4} pag  {i['metadati']['Tipo']}")
        return

    api = Api(os.environ.get('ELP_TOKEN') or token_admin())
    progetti = api.tutti('/api/projects/')
    prog = next((p for p in progetti if p['name'] == a.progetto), None) if a.progetto else None
    if prog is None and not a.recupera and not a.progetto_automatico:
        prog = api.post('/api/projects/', {'name': a.progetto})
    if prog:
        log(f"progetto: {prog['name']} ({prog['slug']})")
    progetti_noti = {p['name']: p for p in progetti}

    def progetto_di(info):
        """Il comune del registro: quello del .json, altrimenti quello del nome del file; lo crea se manca (solo con --progetto-automatico)."""
        if not a.progetto_automatico:
            return prog
        nome = info.get('progetto') or info['metadati']['Comune']
        if nome not in progetti_noti:
            progetti_noti[nome] = api.post('/api/projects/', {'name': nome})
            log(f"  creato il comune «{nome}»")
        return progetti_noti[nome]
    if a.solo_importa:
        modello_pk, nome_trascr = None, ''
    else:
        modelli = [m for m in api.tutti('/api/models/') if m.get('name') == a.modello]
        if not modelli:
            sys.exit(f'Modello {a.modello} non trovato in "I miei modelli"')
        modello_pk = max(m['pk'] for m in modelli)
    nome_trascr = f'kraken:{a.modello}' if not a.solo_importa else ''
    esistenti = {d['name']: d for d in api.tutti('/api/documents/')}

    # la coda dei registri importati ma non ancora finiti resta in un file: se lo script si ferma, riprende da lì
    f_coda = os.path.join(a.cartella, 'lotto_coda.json')
    try:
        coda_f = json.load(open(f_coda, encoding='utf-8'))
    except (OSError, ValueError):
        coda_f = []
    salva = lambda: json.dump(coda_f, open(f_coda, 'w', encoding='utf-8'), ensure_ascii=False)

    # FASE 1: importa tutti gli zip (documento, metadati, immagini); a importazione completa lo zip si cancella
    log('FASE 1: importazione di tutti gli zip')
    for n, (z, info) in enumerate(lavori, 1):
        log(f"[{n}/{len(lavori)}] {info['nome']}")
        try:
            pk = prepara(api, z, info, progetto_di(info)['slug'], esistenti)
            with apri(z) as zf:
                attese = len(immagini(zf))
            caricate = len(api.tutti(f'/api/documents/{pk}/parts/'))
            if caricate < attese:
                log(f'  ATTENZIONE: {caricate} pagine su {attese}: lo zip resta sul server')
            elif a.cancella_zip:
                rimuovi(z)                                         # zip o cartella di pagine, e il .json dei metadati del Catalogo
                log('  importato: file temporanei cancellati dal server')
            if not any(c['pk'] == pk for c in coda_f):
                coda_f.append({'pk': pk, 'nome': info['nome'], 'indice': info['indice'], 'anno': info['anno']})
                salva()
        except Exception as e:
            log(f'  ERRORE: {e}')
    if a.solo_importa:
        log(f'IMPORTAZIONE finita: {len(lavori)} registri; segmentazione e trascrizione restano all\'autopilota o a «Recupera»')
        # registri arrivati mentre si importava: si riparte subito per loro, senza aspettare il controllo periodico (può essere spento).
        # Quelli già tentati e non riusciti non si ritentano qui: niente giri a vuoto.
        tentati = set(filter(None, os.environ.get('ELP_TENTATI', '').split('|'))) | {os.path.basename(z) for z in zips}
        if any(os.path.basename(z) not in tentati and analizza(z) for z in elementi(a.cartella)):
            os.environ['ELP_TENTATI'] = '|'.join(sorted(tentati))
            raise Riparti()                  # prima si chiude la voce di questo lotto, poi si riparte (sotto, in __main__)
        return
    if a.recupera:
        log('RECUPERO: cerco i documenti con pagine mai segmentate o mai trascritte' + (f' nel comune {a.progetto}' if a.solo_comune else ''))
        n_doc = 0
        for d in esistenti.values():
            if a.solo_comune and prog and d.get('project') not in (prog['slug'], prog['name'], prog.get('pk')):
                continue
            parti, wf = stato_pagine(api, d['pk'])
            n_doc += 1
            if not parti or tutte(wf, 'transcribe', ('done',)) or any(c['pk'] == d['pk'] for c in coda_f):
                continue
            m = re.search(r'(1[5-9]\d\d)', d['name'])
            coda_f.append({'pk': d['pk'], 'nome': d['name'], 'indice': bool(re.search(r'indic', d['name'], re.I)),
                           'anno': int(m.group(1)) if m else 0})
        salva()
        log(f'RECUPERO: {n_doc} documenti controllati, {len(coda_f)} da segmentare e/o trascrivere')
    coda_f.sort(key=lambda c: (not c['indice'], c['anno'], c['nome']))
    log(f'FASE 1 finita: {len(coda_f)} registri da segmentare e trascrivere')

    # FASE 2: segmentazione (al massimo «finestra» registri insieme, 0 = tutti) e poi trascrizione
    log('FASE 2: segmentazione e trascrizione')
    coda = list(coda_f)
    finestra = a.finestra if a.finestra > 0 else 10 ** 6
    in_seg, in_tra, finiti, totale, fermi = {}, {}, 0, len(coda_f), {}

    def togli(pk):
        coda_f[:] = [c for c in coda_f if c['pk'] != pk]
        salva()

    while coda or in_seg or in_tra:
        while coda and len(in_seg) < finestra:
            c = coda.pop(0)
            pk, nome = c['pk'], c['nome']
            try:
                parti, wf = stato_pagine(api, pk)
                if tutte(wf, 'transcribe', ('done',)):
                    log(f'{nome}: già trascritto'); finiti += 1; togli(pk); continue
                if tutte(wf, 'segment', ('done',)):
                    in_seg[pk] = nome; continue
                # niente attesa della conversione: le pagine senza il passo «convert» (già con immagine) si segmentano
                # subito; prima il lotto aspettava 10 minuti per registro e segmentava uno alla volta
                if not all(w.get('convert') == 'done' for w in wf):
                    log(f'{nome}: conversione non segnata come fatta: segmento comunque')
                da_seg = [p['pk'] for p, w in zip(parti, wf) if w.get('segment') not in ('done', 'pending', 'ongoing')]
                if da_seg:
                    api.post(f'/api/documents/{pk}/segment/', {'parts': da_seg, 'steps': a.passi, 'override': True})
                    log(f'{nome}: segmentazione avviata su {len(da_seg)} pagine')
                in_seg[pk] = nome
            except Exception as e:
                log(f'ERRORE su {nome}: {e}')
        for pk, nome in list(in_seg.items()):
            try:
                parti, wf = stato_pagine(api, pk)
                if not tutte(wf, 'segment'):
                    # bloccato (es. riavvio dei container a metà): dopo 30 minuti senza cambiamenti si rilancia
                    firma = tuple(w.get('segment') for w in wf)
                    if fermi.get(pk, (None,))[0] != firma:
                        fermi[pk] = (firma, time.time())
                    elif time.time() - fermi[pk][1] > 1800:
                        # 20/11: le pagine «pending» sono solo in fila (coda lunga): rilanciarle creava doppioni a migliaia
                        rif = [p['pk'] for p, w in zip(parti, wf) if w.get('segment') not in ('done', 'pending')]
                        if not rif:
                            fermi[pk] = (firma, time.time())
                            continue
                        api.post(f'/api/documents/{pk}/segment/', {'parts': rif, 'steps': a.passi, 'override': True})
                        log(f'{nome}: segmentazione ferma da 30 minuti, rilanciata su {len(rif)} pagine')
                        fermi[pk] = (firma, time.time())
                    continue
                tr = api.post(f'/api/documents/{pk}/transcriptions/', {'name': nome_trascr})
                ok = [p['pk'] for p, w in zip(parti, wf) if w.get('segment') == 'done'
                      and w.get('transcribe') not in ('done', 'pending', 'ongoing')]
                if ok:
                    api.post(f'/api/documents/{pk}/transcribe/', {'parts': ok, 'model': modello_pk, 'transcription': tr['pk']})
                log(f'segmentato {nome}: trascrizione avviata su {len(ok)} pagine'
                    + (f' ({len(parti) - len(ok)} già trascritte, in corso o con errore di segmentazione)' if len(ok) < len(parti) else ''))
                del in_seg[pk]; in_tra[pk] = nome
            except Exception as e:
                log(f'ERRORE su {nome}: {e}'); del in_seg[pk]
        for pk, nome in list(in_tra.items()):
            try:
                _, wf = stato_pagine(api, pk)
                if all(w.get('transcribe') in STATO_FINE or w.get('segment') == 'canceled' for w in wf):
                    finiti += 1; del in_tra[pk]; togli(pk)
                    log(f'FINITO {nome} ({finiti}/{totale})')
                else:
                    firma = ('t',) + tuple(w.get('transcribe') for w in wf)
                    if fermi.get(pk, (None,))[0] != firma:
                        fermi[pk] = (firma, time.time())
                    elif time.time() - fermi[pk][1] > 3600:
                        parti = api.tutti(f'/api/documents/{pk}/parts/')
                        rif = [p['pk'] for p in parti if (p.get('workflow') or {}).get('transcribe') not in STATO_FINE + ('pending',)
                               and (p.get('workflow') or {}).get('segment') == 'done']
                        if not rif:   # tutte in fila: non è un blocco
                            fermi[pk] = (firma, time.time())
                            continue
                        tr = api.post(f'/api/documents/{pk}/transcriptions/', {'name': nome_trascr})
                        api.post(f'/api/documents/{pk}/transcribe/', {'parts': rif, 'model': modello_pk, 'transcription': tr['pk']})
                        log(f'{nome}: trascrizione ferma da un\'ora, rilanciata su {len(rif)} pagine')
                        fermi[pk] = (firma, time.time())
            except Exception as e:
                log(f'ERRORE su {nome}: {e}')
        if coda or in_seg or in_tra:
            time.sleep(15)
    log(f'Tutto finito: {finiti}/{totale} registri.')


class Riparti(Exception):
    """Importazione finita ma sono arrivati altri zip: lo script riparte da capo. Prima ripartiva con execv dentro main(),
    e la voce del lotto restava «in corso» per sempre (17/12/2026: 66 voci aperte)."""


def _registro_avvio(cartella):
    """Apre la voce «lotto» nel registro dei lavori (v13, R3). Se il sito non risponde, il lotto va comunque avanti."""
    try:
        api = Api(os.environ.get('ELP_TOKEN') or token_admin())
        return api, api.post('/goocr/claude/storico/', {'azione': 'avvia', 'tipo': 'lotto',
                                                        'registro': os.path.basename(cartella.rstrip('/'))})['pk']
    except Exception:
        return None, None


def _registro_fine(api, pk, stato, messaggio):
    if api and pk:
        try:
            api.post('/goocr/claude/storico/', {'azione': 'chiudi', 'pk': pk, 'stato': stato, 'messaggio': messaggio[:2000]})
        except Exception:
            pass


if __name__ == '__main__':
    _cart = next((a for i, a in enumerate(sys.argv) if i and sys.argv[i - 1] == '--cartella'), '.')
    _api, _pk = _registro_avvio(_cart)
    _stato, _msg = 'fatto', 'completato'
    _riparti = False
    try:
        main()
    except Riparti:
        _riparti, _msg = True, 'completato; arrivati altri zip, riparte un nuovo lotto'
    except SystemExit as e:
        _stato = 'fatto' if e.code in (None, 0) else 'errore'
        _msg = '' if e.code in (None, 0) else str(e.code)
        raise
    except Exception as e:
        _stato, _msg = 'errore', f'{type(e).__name__}: {e}'
        raise
    finally:
        _registro_fine(_api, _pk, _stato, _msg or 'completato')
    if _riparti:
        sys.stdout.flush()
        os.execv(sys.executable, [sys.executable, '-u'] + sys.argv)
