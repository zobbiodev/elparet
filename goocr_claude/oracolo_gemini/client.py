"""Chiamate a Gemini su Vertex AI: scelta dell'Oracolo, ritorno a claude-chat, retry sui 429, token e costo di ogni chiamata."""
import datetime
import json
import logging
import os
import random

import httpx
import time

from django.conf import settings
from django.db.models import Sum

from . import config

log = logging.getLogger('goocr')
FILE_SOSPESO = os.path.join(getattr(settings, 'MEDIA_ROOT', '/tmp'), 'oracolo_gemini_sospeso.json')
TENTATIVI_429 = 6


class OracoloNonDisponibile(Exception):
    """Gemini non si usa (scaduto, tetto, sospeso, non configurato): si torna all'Oracolo claude-chat."""


def spesa_eur():
    from ..models import ChiamataOracolo
    return float(ChiamataOracolo.objects.aggregate(s=Sum('costo_eur'))['s'] or 0)


def sospeso():
    try:
        with open(FILE_SOSPESO, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def sospendi(motivo):
    log.warning('goocr: Oracolo Gemini sospeso, si torna a claude-chat: %s', motivo)
    with open(FILE_SOSPESO, 'w', encoding='utf-8') as f:
        json.dump({'motivo': motivo[:500], 'quando': datetime.datetime.now().isoformat(timespec='seconds')}, f)


def riattiva():
    try:
        os.remove(FILE_SOSPESO)
    except OSError:
        pass


def stato():
    """(oracolo in uso, motivo). Gemini solo se scelto, configurato, non scaduto, sotto il tetto e non sospeso."""
    if config.scelto() != 'gemini-vertex':
        return 'claude-chat', 'ORACOLO=claude-chat nella configurazione'
    if datetime.date.today() > config.scadenza():
        return 'claude-chat', f'credito di prova scaduto il {config.scadenza():%d/%m/%Y}'
    if not config.progetto() or not config.modello('flash'):
        return 'claude-chat', 'manca GOOGLE_CLOUD_PROJECT o GEMINI_MODELLO_FLASH'
    if not os.path.exists(os.environ.get('GOOGLE_APPLICATION_CREDENTIALS', '')):
        return 'claude-chat', 'credenziali Google (ADC) non montate nel container'
    s = spesa_eur()
    if s >= config.tetto_eur():
        return 'claude-chat', f'tetto di spesa raggiunto: {s:.2f} € su {config.tetto_eur():.0f} €'
    sosp = sospeso()
    if sosp:
        return 'claude-chat', f"sospeso il {sosp['quando']}: {sosp['motivo']}"
    return 'gemini-vertex', f'attivo fino al {config.scadenza():%d/%m/%Y}, spesi {s:.2f} € su {config.tetto_eur():.0f} €'


def richiedi_attivo():
    oracolo, motivo = stato()
    if oracolo != 'gemini-vertex':
        log.warning('goocr: Oracolo Gemini non disponibile (%s): usare l\'Oracolo claude-chat', motivo)
        raise OracoloNonDisponibile(motivo)


_CLIENT = None


def _client():
    global _CLIENT
    if _CLIENT is None:
        from google import genai
        from google.genai import types
        # tempo massimo per chiamata (ms): una connessione che non risponde non deve bloccare il worker per ore
        _CLIENT = genai.Client(vertexai=True, project=config.progetto(), location=config.regione(),
                               http_options=types.HttpOptions(timeout=180_000))
    return _CLIENT


def _errore_fatale(e):
    """Errori che spengono Gemini: fatturazione, credito, permessi, quota esaurita (non il semplice 429 di ritmo)."""
    t = str(e).upper()
    return any(k in t for k in ('BILLING', 'CREDIT', 'PERMISSION_DENIED', 'QUOTA EXCEEDED FOR QUOTA METRIC', 'FREE TRIAL'))


def chiama(funzione, profilo, contenuti, schema, istruzioni, parte=None, temperatura=0.0, pensiero=None):
    """Chiama Gemini e restituisce il JSON della risposta (dict). Registra token e costo anche se la chiamata fallisce.
    Solleva OracoloNonDisponibile se Gemini non si può usare (o smette di potersi usare durante la chiamata)."""
    from google.genai import errors, types
    from ..models import ChiamataOracolo
    richiedi_attivo()
    nome = config.modello(profilo) or config.modello('flash')
    cfg = types.GenerateContentConfig(system_instruction=istruzioni, temperature=temperatura,
                                      response_mime_type='application/json', response_schema=schema,
                                      thinking_config=types.ThinkingConfig(thinking_level=pensiero) if pensiero else None)
    inizio, ultimo = time.time(), None
    for tentativo in range(TENTATIVI_429):
        try:
            r = _client().models.generate_content(model=nome, contents=contenuti, config=cfg)
            u = r.usage_metadata
            t_in = getattr(u, 'prompt_token_count', 0) or 0
            t_rag = getattr(u, 'thoughts_token_count', 0) or 0
            t_out = (getattr(u, 'candidates_token_count', 0) or 0) + t_rag
            costo = config.costo_eur(nome, t_in, t_out)
            try:
                dati = json.loads(r.text)
                esito, err = 'ok', ''
            except (TypeError, ValueError) as e:
                dati, esito, err = None, 'scartata', f'risposta non JSON: {e}'
            ChiamataOracolo.objects.create(funzione=funzione, profilo=profilo, modello=nome, parte=parte, token_ingresso=t_in,
                                           token_uscita=t_out, token_ragionamento=t_rag, costo_eur=costo,
                                           secondi=round(time.time() - inizio, 1), esito=esito, errore=err)
            if dati is None:
                raise ValueError(err)
            if spesa_eur() >= config.tetto_eur():
                sospendi(f'tetto di spesa di {config.tetto_eur():.0f} € raggiunto')
            return dati
        except errors.APIError as e:
            ultimo = e
            if _errore_fatale(e):
                sospendi(f'{getattr(e, "code", "")} {e}')
                ChiamataOracolo.objects.create(funzione=funzione, profilo=profilo, modello=nome, parte=parte, esito='errore',
                                               errore=str(e)[:500], secondi=round(time.time() - inizio, 1))
                raise OracoloNonDisponibile(str(e)) from e
            if getattr(e, 'code', None) in (429, 500, 503) and tentativo < TENTATIVI_429 - 1:
                attesa = min(120, 2 ** (tentativo + 2)) + random.uniform(0, 3)
                log.info('goocr: Gemini %s, nuovo tentativo tra %.0f s', getattr(e, 'code', ''), attesa)
                time.sleep(attesa)
                continue
            ChiamataOracolo.objects.create(funzione=funzione, profilo=profilo, modello=nome, parte=parte, esito='errore',
                                           errore=str(e)[:500], secondi=round(time.time() - inizio, 1))
            raise
        except (httpx.TransportError, ConnectionError, TimeoutError) as e:   # rete: connessione caduta, SSL interrotto
            ultimo = e
            if tentativo < TENTATIVI_429 - 1:
                attesa = min(60, 2 ** (tentativo + 2)) + random.uniform(0, 3)
                log.info('goocr: Gemini, errore di rete (%s), nuovo tentativo tra %.0f s', e, attesa)
                time.sleep(attesa)
                continue
            ChiamataOracolo.objects.create(funzione=funzione, profilo=profilo, modello=nome, parte=parte, esito='errore',
                                           errore=str(e)[:500], secondi=round(time.time() - inizio, 1))
            raise
    raise ultimo
