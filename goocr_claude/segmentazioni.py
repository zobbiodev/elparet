"""elParet: interruttore della segmentazione (coda «default», servita da celery-main).

Spento = il worker smette di prendere nuove segmentazioni; quelle in corso finiscono.
Non ferma il container (niente Docker dal web): usa il controllo remoto di Celery sulla coda.
Lo stato è in cache senza scadenza. Se celery-main si riavvia, riparte a prendere lavoro:
lo stato in cache resta «in pausa» finché non lo cambi di nuovo dall'interruttore.
"""
import json

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse

CHIAVE = 'goocr:segmentazioni:pausa'
CODE = ('default', 'live')   # segmentazione e trascrizione: il pulsante «sospendi calcoli» le ferma insieme


def in_pausa():
    return bool(cache.get(CHIAVE))


def imposta(pausa):
    """Restituisce (ok, messaggio). Se il worker non risponde, lo stato non cambia."""
    from escriptorium.celery import app as celery_app
    try:
        # solo i worker che servono la coda «default» (celery-main): gli altri non vanno toccati
        vivi = celery_app.control.inspect(timeout=3).active_queues() or {}
        workers = [w for w, code in vivi.items() if any(q.get('name') in CODE for q in code)]
        if not workers:
            # nessun worker risponde (per esempio celery-main in pausa): non cambio lo stato
            return False, 'Nessun worker ha risposto (celery-main è fermo o in pausa): stato non cambiato.'
        comando = celery_app.control.cancel_consumer if pausa else celery_app.control.add_consumer
        risposte = []
        for coda in CODE:
            risposte += comando(coda, destination=workers, reply=True, timeout=5) or []
    except Exception as e:
        return False, f'Il worker non risponde ({type(e).__name__}): stato non cambiato.'
    if not risposte:
        return False, 'Nessun worker ha confermato: stato non cambiato.'
    cache.set(CHIAVE, bool(pausa), timeout=None)
    return True, 'Segmentazioni in pausa.' if pausa else 'Segmentazioni riprese.'


@login_required
def segmentazioni(request):
    messaggio = ''
    if request.method == 'POST':
        try:
            dati = json.loads(request.body or b'{}')
        except ValueError:
            dati = {}
        if 'pausa' in dati:
            _, messaggio = imposta(bool(dati['pausa']))
    return JsonResponse({'pausa': in_pausa(), 'messaggio': messaggio})
