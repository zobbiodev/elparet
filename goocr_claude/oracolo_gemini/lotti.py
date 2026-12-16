"""Oracolo Gemini in modalità batch (Vertex AI batch prediction): metà prezzo, risposte entro 24-72 ore.

Le richieste (JSONL) e le immagini vanno in un bucket Cloud Storage del progetto, con regola di cancellazione dopo 14 giorni;
le risposte tornano nello stesso bucket. Ogni lotto è registrato in lotti.json (cartella dell'Oracolo Gemini), con le pagine e
lo stato: «scarica» elabora le risposte con le stesse funzioni delle chiamate singole (elabora_libera, estrazione.salva) e
registra token e costo (a metà tariffa) in ChiamataOracolo.

Funzioni: lettura = pagina intera con riquadri (immagine), estratti = atti dal testo già letto (solo testo).
"""
import datetime
import json
import logging
import os
import time

from . import config
from .funzioni import CARTELLA, SCHEMA_LIBERA, consegna_libera, elabora_libera, immagine_pagina

log = logging.getLogger('goocr')
SCONTO_LOTTO = 0.5
FILE_LOTTI = os.path.join(CARTELLA, 'lotti.json')
GIORNI_BUCKET = 14


def bucket():
    return os.environ.get('GEMINI_BUCKET_LOTTI') or 'elparet-batch-' + config.progetto().split('-')[1]


def _token():
    import google.auth
    import google.auth.transport.requests as tr
    c, _p = google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
    c.refresh(tr.Request())
    return {'Authorization': 'Bearer ' + c.token}


def crea_bucket():
    import requests
    r = requests.post(f'https://storage.googleapis.com/storage/v1/b?project={config.progetto()}', headers=_token(), json={
        'name': bucket(), 'location': 'US', 'iamConfiguration': {'uniformBucketLevelAccess': {'enabled': True}},
        'lifecycle': {'rule': [{'action': {'type': 'Delete'}, 'condition': {'age': GIORNI_BUCKET}}]}}, timeout=60)
    if r.status_code not in (200, 409):
        raise RuntimeError(f'bucket: {r.status_code} {r.text[:300]}')


def carica(nome, dati, tipo, intestazioni=None):
    import requests
    for tentativo in range(5):
        try:
            r = requests.post(f'https://storage.googleapis.com/upload/storage/v1/b/{bucket()}/o?uploadType=media&name={nome}',
                              headers={**(intestazioni or _token()), 'Content-Type': tipo}, data=dati, timeout=300)
            if r.status_code == 200:
                return f'gs://{bucket()}/{nome}'
            err = f'{r.status_code} {r.text[:200]}'
        except requests.RequestException as e:
            err = str(e)
        time.sleep(2 ** tentativo)
    raise RuntimeError(f'caricamento di {nome}: {err}')


def _elenca(prefisso):
    import requests
    h, nomi, pagina = _token(), [], None
    while True:
        r = requests.get(f'https://storage.googleapis.com/storage/v1/b/{bucket()}/o', headers=h, timeout=60,
                         params={'prefix': prefisso, **({'pageToken': pagina} if pagina else {})}).json()
        nomi += [o['name'] for o in r.get('items', [])]
        pagina = r.get('nextPageToken')
        if not pagina:
            return nomi


def _scarica(nome):
    import requests
    from urllib.parse import quote
    r = requests.get(f'https://storage.googleapis.com/storage/v1/b/{bucket()}/o/{quote(nome, safe="")}?alt=media',
                     headers=_token(), timeout=600)
    r.raise_for_status()
    return r.content


_CLIENT = None


def _client():
    global _CLIENT   # tenuto in vita: un client temporaneo chiude la connessione prima della richiesta
    if _CLIENT is None:
        from google import genai
        _CLIENT = genai.Client(vertexai=True, project=config.progetto(), location=config.regione())
    return _CLIENT


def _registro():
    """Il registro dei lotti. Se esiste ma non si legge non si restituisce vuoto: si rimanderebbero (e pagherebbero) tutti i lotti."""
    if not os.path.exists(FILE_LOTTI):
        return []
    with open(FILE_LOTTI, encoding='utf-8') as f:
        return json.load(f)


def _scrivi_registro(lotti):
    """Scrittura atomica: file temporaneo e poi rinomina, così un'interruzione non lascia il registro a metà."""
    os.makedirs(CARTELLA, exist_ok=True)
    tmp = FILE_LOTTI + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(lotti, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, FILE_LOTTI)


def _modifica(cambia):
    """Lettura-modifica-scrittura del registro sotto chiave di file: catena e invii a mano girano in processi diversi,
    e chi riscrive una copia letta prima cancella i lotti aggiunti nel frattempo (successo il 12/12 con Brione)."""
    import fcntl
    os.makedirs(CARTELLA, exist_ok=True)
    with open(FILE_LOTTI + '.lock', 'w') as chiave:
        fcntl.flock(chiave, fcntl.LOCK_EX)
        lotti = _registro()
        cambia(lotti)
        _scrivi_registro(lotti)
    return lotti


def _richiesta(parti, sistema, schema, pensiero, parte_pk, funzione):
    cfg = {'temperature': 0.0, 'responseMimeType': 'application/json', 'responseSchema': schema}
    if pensiero:
        cfg['thinkingConfig'] = {'thinkingLevel': pensiero}
    return json.dumps({'request': {'contents': [{'role': 'user', 'parts': parti}],
                                   'systemInstruction': {'parts': [{'text': sistema}]}, 'generationConfig': cfg}}, ensure_ascii=False)


def invia(funzione, parti, profilo='flash', nome=None, log_=print):
    """Prepara e invia un lotto. funzione: 'lettura' (immagini) o 'estratti' (testo). Restituisce la voce del registro."""
    from .client import richiedi_attivo
    from .prompt import istruzioni
    richiedi_attivo()
    crea_bucket()
    nome = nome or f'{funzione}-{datetime.datetime.now():%Y%m%d-%H%M%S}'
    righe, pagine, saltate = [], [], []
    if funzione == 'lettura':
        from concurrent.futures import ThreadPoolExecutor
        sistema, h = istruzioni(), {'v': _token(), 't': time.time()}

        def una(part):
            if time.time() - h['t'] > 1800:            # il token dura un'ora: rinnovo ogni mezz'ora
                h['v'], h['t'] = _token(), time.time()
            jpeg, _w, _h = immagine_pagina(part)
            return carica(f'img/{part.pk}.jpg', jpeg, 'image/jpeg', h['v'])
        with ThreadPoolExecutor(max_workers=6) as ex:   # caricamento in parallelo: un'immagine alla volta è troppo lento
            for i, (part, uri) in enumerate(zip(parti, ex.map(una, parti)), 1):
                righe.append(_richiesta([{'text': consegna_libera(part)},
                                         {'fileData': {'fileUri': uri, 'mimeType': 'image/jpeg'},
                                          'mediaResolution': {'level': 'MEDIA_RESOLUTION_ULTRA_HIGH'}}],
                                        sistema, SCHEMA_LIBERA, None, part.pk, 'pagina_libera'))
                pagine.append(part.pk)
                if i % 200 == 0:
                    log_(f'  {i}/{len(parti)} immagini caricate')
    elif funzione == 'estratti':
        from . import estrazione
        for part in parti:
            c = estrazione.contenuti(part, profilo)
            if c is None:
                saltate.append(part.pk)
                continue
            righe.append(_richiesta([{'text': f'[id pagina elParet {part.pk}]\n' + c}], estrazione.SISTEMA, estrazione.SCHEMA, 'LOW', part.pk, 'estratti'))
            pagine.append(part.pk)
    else:
        raise ValueError(funzione)
    if not righe:
        raise ValueError('nessuna pagina da inviare')
    src = carica(f'lotti/{nome}/richieste.jsonl', ('\n'.join(righe) + '\n').encode('utf-8'), 'application/jsonl')
    from google.genai import types
    job = _client().batches.create(model=config.modello(profilo), src=src,
                                   config=types.CreateBatchJobConfig(display_name=nome, dest=f'gs://{bucket()}/lotti/{nome}/risposte'))
    voce = {'nome': nome, 'job': job.name, 'funzione': funzione, 'profilo': profilo, 'pagine': pagine, 'saltate': saltate,
            'inviato': datetime.datetime.now().isoformat(timespec='seconds'), 'stato': str(job.state), 'elaborato': False}
    _modifica(lambda lotti: lotti.append(voce))
    log_(f'lotto {nome}: {len(pagine)} pagine, job {job.name}')
    return voce


def aggiorna_stati():
    stati = {v['nome']: str(_client().batches.get(name=v['job']).state) for v in _registro() if not v['elaborato']}

    def cambia(lotti):
        for v in lotti:
            if v['nome'] in stati and not v['elaborato']:
                v['stato'] = stati[v['nome']]
    return _modifica(cambia)


def _pagina(req):
    """La pagina di una richiesta: dal nome dell'immagine (img/<pk>.jpg) o dall'id scritto all'inizio del testo."""
    import re
    testo = json.dumps(req.get('contents') or [], ensure_ascii=False)
    m = re.search(r'/img/(\d+)\.jpg', testo) or re.search(r'\[id pagina elParet (\d+)\]', testo)
    return int(m.group(1)) if m else 0


def _testo_risposta(risp):
    parti = ((risp.get('candidates') or [{}])[0].get('content') or {}).get('parts') or []
    return ''.join(p.get('text', '') for p in parti if not p.get('thought'))


def elabora(nome, user=None, log_=print):
    """Scarica le risposte di un lotto finito e le elabora; registra token e costo di ogni pagina."""
    from django.contrib.auth import get_user_model
    from core.models import DocumentPart
    from ..models import ChiamataOracolo
    from . import estrazione
    lotti = _registro()
    v = next(x for x in lotti if x['nome'] == nome)
    if 'SUCCEEDED' not in v['stato'] and 'PARTIALLY' not in v['stato']:
        raise ValueError(f'lotto {nome} non finito: {v["stato"]}')
    user = user or get_user_model().objects.filter(is_superuser=True).order_by('pk').first()
    modello = config.modello(v['profilo'])
    fatte, errori, costo_tot = set(), [], 0.0
    for nome_file in _elenca(f'lotti/{nome}/risposte'):
        if not nome_file.endswith('.jsonl'):
            continue
        for riga in _scarica(nome_file).decode('utf-8').splitlines():
            if not riga.strip():
                continue
            r = json.loads(riga)
            req = r.get('request') or {}
            pk = _pagina(req)
            risp = r.get('response') or {}
            u = risp.get('usageMetadata') or {}
            t_in, t_rag = u.get('promptTokenCount', 0), u.get('thoughtsTokenCount', 0)
            t_out = u.get('candidatesTokenCount', 0) + t_rag
            costo = round(config.costo_eur(modello, t_in, t_out) * SCONTO_LOTTO, 5)
            costo_tot += costo
            funz = 'pagina_libera' if v['funzione'] == 'lettura' else 'estratti'
            try:
                if r.get('status') and not risp:
                    raise ValueError(str(r['status'])[:300])
                dati = json.loads(_testo_risposta(risp))
                part = DocumentPart.objects.select_related('document').get(pk=pk)
                if v['funzione'] == 'lettura':
                    from PIL import Image, ImageOps
                    with Image.open(part.image.path) as im:
                        W, H = ImageOps.exif_transpose(im).size
                    elabora_libera(part, user, v['profilo'], dati, W, H)
                else:
                    estrazione.salva(part, dati, v['profilo'])
                fatte.add(pk)
                esito, err = 'ok', ''
            except Exception as e:   # una pagina sbagliata non ferma le altre: si rimanda
                errori.append(pk)
                esito, err = 'errore', f'{type(e).__name__}: {e}'[:500]
                log.warning('goocr: lotto %s, pagina %s: %s', nome, pk, err)
            ChiamataOracolo.objects.create(funzione=funz + '_lotto', profilo=v['profilo'], modello=modello, parte=pk or None,
                                           token_ingresso=t_in, token_uscita=t_out, token_ragionamento=t_rag,
                                           costo_eur=costo, secondi=0, esito=esito, errore=err)
    mancanti = [pk for pk in v['pagine'] if pk not in fatte]
    esito = dict(elaborato=True, fatte=len(fatte), mancanti=mancanti, costo_eur=round(costo_tot, 2),
                 elaborato_il=datetime.datetime.now().isoformat(timespec='seconds'))
    v.update(esito)
    _modifica(lambda lotti: next(x for x in lotti if x['nome'] == nome).update(esito))
    log_(f'lotto {nome}: {len(fatte)} pagine elaborate, {len(mancanti)} mancanti, {costo_tot:.2f} €')
    return v


# ---------------------------------------------------------------- catena: lettura → estrazione → archivio, comune per comune

def _comune(nome_doc):
    import re
    return re.split(r'_\d', nome_doc)[0]


TENTATIVI_RECUPERO = 2   # lotti di recupero per le pagine che un lotto non ha restituito


def _recupero(gruppi, profilo, esiste, log_):
    """A lotti finiti: le pagine ancora senza lettura (o senza estrazione) vanno in un lotto di recupero, in batch: le chiamate
    singole con tanti lotti in corso prendono 429. Restituisce True se ha inviato un lotto."""
    nomi = {v['nome'] for v in _registro()}
    tutte = [p for ps in gruppi.values() for p in ps]
    for funzione, pref in (('lettura', 'libera'), ('estratti', 'estratti')):
        if funzione == 'estratti' and any(not esiste('libera', p.pk) for p in tutte) and \
                f'recupero-lettura-{TENTATIVI_RECUPERO}' not in nomi:
            return False                      # prima si recuperano le letture
        if funzione == 'lettura':
            mancanti = [p for p in tutte if not esiste(pref, p.pk)]
        else:                                 # estrazioni mancanti, e quelle venute male (registri senza nessuna data)
            from .estrazione import sospetta, tipo_documento
            mancanti = [p for p in tutte if esiste('libera', p.pk) and
                        (not esiste(pref, p.pk) or sospetta(p.pk, tipo_documento(p.document.name), profilo))]
        if not mancanti:
            continue
        for n in range(1, TENTATIVI_RECUPERO + 1):
            nome = f'recupero-{funzione}-{n}'
            if nome not in nomi:
                log_(f'{nome}: {len(mancanti)} pagine')
                invia(funzione, mancanti, profilo, nome=nome, log_=log_)
                return True
    return False


def _segui(parole, gruppi, profilo, esiste, log_):
    """Documenti nuovi il cui nome contiene una delle parole (es. «indice»), importati per intero (pagine = N di «_pag1-N»), fermi
    da almeno 10 minuti e non ancora letti: un lotto di lettura per comune, con data e ora nel nome."""
    import re
    from datetime import timedelta
    from django.db.models import Count, Q
    from django.utils import timezone
    from core.models import Document, DocumentPart
    noti = {p.document_id for ps in gruppi.values() for p in ps}
    q = Q()
    for parola in parole:
        q |= Q(name__icontains=parola)
    pronti, in_corso = {}, set()
    for d in Document.objects.filter(q).exclude(pk__in=noti).annotate(n=Count('parts')):
        m = re.search(r'_pag1-(\d+)$', d.name)
        if not d.n or (m and d.n < int(m.group(1))) or d.updated_at > timezone.now() - timedelta(minutes=10):
            in_corso.add(_comune(d.name))              # importazione ancora in corso
        else:
            pronti.setdefault(_comune(d.name), []).append(d)
    nuovi = {}
    for comune, docs in pronti.items():
        if comune in in_corso:                         # il comune sta ancora arrivando: si manda intero al prossimo giro
            continue
        for d in docs:
            parti = list(DocumentPart.objects.filter(document=d).select_related('document').order_by('order'))
            gruppi.setdefault(comune, []).extend(parti)
            da = [p for p in parti if not esiste('libera', p.pk)]
            if da:
                nuovi.setdefault(comune, []).extend(da)
    for comune, da in nuovi.items():
        nome = f'lettura-{comune}'.lower()[:46] + time.strftime('-%m%d%H%M')
        log_(f'{comune}: {len(da)} pagine nuove da leggere')
        invia('lettura', da, profilo, nome=nome, log_=log_)


def catena(documenti, profilo='flash', ogni=300, log_=print, segui=()):
    """Per ogni comune: lotto di lettura; quando torna, pagine mancanti rifatte e lotto di estrazione; quando torna,
    mancanti rifatte e pagine indicizzate nell'archivio. Riprende da dove era (registro lotti.json, JSON già salvati)."""
    from collections import OrderedDict
    from django.contrib.auth import get_user_model
    from core.models import DocumentPart
    user = get_user_model().objects.filter(is_superuser=True).order_by('pk').first()
    esiste = lambda pref, pk: os.path.exists(os.path.join(CARTELLA, f'{pref}_{pk}_{profilo}.json'))
    gruppi = OrderedDict()
    for p in DocumentPart.objects.filter(document_id__in=documenti).select_related('document').order_by('document_id', 'order'):
        gruppi.setdefault(_comune(p.document.name), []).append(p)
    registro = _registro()
    nomi_lotti = {v['nome'] for v in registro}
    # pagine già in un lotto di lettura vivo: non si rimandano (il recupero finale ripesca quelle che non tornano)
    in_lotto = {pk for v in registro if v['funzione'] == 'lettura'
                and not any(k in v.get('stato', '') for k in ('FAILED', 'CANCELLED', 'EXPIRED')) for pk in v['pagine']}
    # 1. letture: un lotto per comune (le pagine già lette si saltano)
    for comune, parti in gruppi.items():
        da_leggere = [p for p in parti if not esiste('libera', p.pk) and p.pk not in in_lotto]
        nome = f'lettura-{comune}'.lower()[:60]
        if da_leggere and nome not in nomi_lotti:
            log_(f'{comune}: {len(da_leggere)} pagine da leggere')
            invia('lettura', da_leggere, profilo, nome=nome, log_=log_)
    # 2. attesa: lettura finita → estrazione; estrazione finita → archivio
    while True:
        try:
            if segui:
                _segui(segui, gruppi, profilo, esiste, log_)
            aperti = _giro(gruppi, profilo, esiste, user, log_)
        except Exception as e:   # rete, Google, disco: la catena gira da sola per ore, un errore non la deve fermare
            log.exception('goocr: catena Gemini, giro non riuscito')
            log_(f'{time.strftime("%d/%m %H:%M")} giro non riuscito ({type(e).__name__}: {str(e)[:200]}): riprovo tra {ogni} s')
            time.sleep(ogni)
            continue
        log_(f'{time.strftime("%d/%m %H:%M")} lotti aperti: {aperti}')
        if not aperti:
            if segui:                                  # in ascolto dei documenti nuovi: niente recupero né fine
                time.sleep(ogni)
                continue
            if _recupero(gruppi, profilo, esiste, log_):
                time.sleep(ogni)
                continue
            log_('catena finita')
            return
        time.sleep(ogni)


def _giro(gruppi, profilo, esiste, user, log_):
    """Un controllo di tutti i lotti della catena: elabora i finiti, manda le estrazioni, indicizza. Restituisce i lotti aperti."""
    aperti = 0
    for v in aggiorna_stati():
        if not v['nome'].startswith(('lettura-', 'estratti-', 'recupero-')) or v.get('catena_fatta'):
            continue
        comune_lotto = v['nome'].split('-', 1)[1]
        if any(k in v['stato'] for k in ('FAILED', 'CANCELLED', 'EXPIRED')):
            log_(f"{v['nome']}: {v['stato']}")
            continue
        if not v['elaborato']:
            if 'SUCCEEDED' in v['stato'] or 'PARTIALLY' in v['stato']:
                v = elabora(v['nome'], user, log_=log_)
            else:
                aperti += 1
                continue
        from core.models import DocumentPart
        parti = list(DocumentPart.objects.filter(pk__in=v['pagine']).select_related('document').order_by('document_id', 'order'))
        if v['funzione'] == 'lettura' and v['nome'].startswith('recupero-'):
            pass                                   # le estrazioni del recupero partono dal recupero stesso, a letture finite
        elif v['funzione'] == 'lettura':
            da_estrarre = [p for p in parti if esiste('libera', p.pk) and not esiste('estratti', p.pk)]
            if da_estrarre:
                invia('estratti', da_estrarre, profilo, nome=f'estratti-{comune_lotto}'[:62], log_=log_)
                aperti += 1
        else:
            from ..indice import indicizza_parte
            tot = [0, 0, 0]
            for p in parti:
                try:
                    tot = [a + b for a, b in zip(tot, indicizza_parte(p))]
                except Exception as e:
                    log_(f'  indicizzazione pagina {p.pk}: {type(e).__name__}: {str(e)[:150]}')
            log_(f'{comune_lotto}: archivio, {tot[0]} atti scritti, {tot[1]} corretti a mano lasciati, {tot[2]} vecchi rimossi')
        def fatta(lotti, nome=v['nome']):
            for x in lotti:
                if x['nome'] == nome:
                    x['catena_fatta'] = True
        _modifica(fatta)
    return aperti
