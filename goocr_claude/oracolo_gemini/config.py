"""Configurazione dell'Oracolo temporaneo: tutto da variabili d'ambiente (oracolo-gemini.env), prezzi da prezzi.json."""
import datetime
import json
import os

CHIAVE_SOSPESO = 'oracolo_gemini_sospeso'


def _env(nome, predefinito=''):
    return (os.environ.get(nome) or predefinito).strip()


def scelto():
    """ORACOLO=claude-chat | gemini-vertex (predefinito claude-chat)."""
    return _env('ORACOLO', 'claude-chat').lower()


def scadenza():
    try:
        return datetime.date.fromisoformat(_env('ORACOLO_SCADENZA', '2027-01-03'))
    except ValueError:
        return datetime.date(2027, 1, 3)


FILE_TETTO = os.path.join(os.environ.get('MEDIA_ROOT', '/usr/src/app/media'), 'oracolo_gemini', 'tetto_eur.txt')


def tetto_eur():
    """ORACOLO_TETTO_EUR; il file tetto_eur.txt nella cartella dell'Oracolo, se c'è, lo sostituisce senza riavviare i container."""
    try:
        with open(FILE_TETTO, encoding='utf-8') as f:
            return float(f.read().strip())
    except (OSError, ValueError):
        pass
    try:
        return float(_env('ORACOLO_TETTO_EUR', '200'))
    except ValueError:
        return 200.0


def progetto():
    return _env('GOOGLE_CLOUD_PROJECT')


def regione():
    return _env('GOOGLE_CLOUD_LOCATION', 'europe-west1')


def modello(profilo):
    """Profili configurabili: flash (economico, batch) e pro (righe difficili). Gli ID non sono nel codice."""
    return _env('GEMINI_MODELLO_PRO' if profilo == 'pro' else 'GEMINI_MODELLO_FLASH')


def soglia_confidenza():
    """Righe di Kraken sotto questa confidenza media vanno alla correzione (funzione A)."""
    try:
        return float(_env('ORACOLO_SOGLIA_CONF', '0.80'))
    except ValueError:
        return 0.80


def righe_per_chiamata():
    """Quante righe per chiamata nella correzione: si riduce in automatico dopo un 429."""
    try:
        return max(1, int(_env('ORACOLO_RIGHE_PER_CHIAMATA', '15')))
    except ValueError:
        return 15


def prezzi():
    with open(os.path.join(os.path.dirname(__file__), 'prezzi.json'), encoding='utf-8') as f:
        return json.load(f)


def costo_eur(nome_modello, token_in, token_out, oggi=None):
    p = prezzi()
    oggi = oggi or datetime.date.today()
    fasce = p['modelli'].get(nome_modello)
    tariffa = p['predefinito']
    if fasce:
        for f in fasce:
            if f['fino_al'] is None or oggi <= datetime.date.fromisoformat(f['fino_al']):
                tariffa = f
                break
    usd = token_in / 1e6 * tariffa['ingresso'] + token_out / 1e6 * tariffa['uscita']
    return round(usd * p.get('usd_eur', 1.0), 5)
