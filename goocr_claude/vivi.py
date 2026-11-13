"""goocr: quali lavori girano davvero (v12).

Il database può dire "in corso" per lavori che un riavvio ha già ucciso (lavori fantasma).
Qui la fonte è Celery: i worker dicono cosa stanno eseguendo, in coda o riservato.
Se nessun worker risponde, le funzioni non decidono nulla su quella base.
"""
import time
from datetime import timedelta

from django.utils import timezone

TTL_CACHE = 5            # secondi: lo stato dei worker si chiede una volta ogni pochi secondi
ETA_MINIMA = 300         # secondi: un lavoro partito da meno di 5 minuti non è considerato fantasma
NOTA_FANTASMA = 'goocr: interrotto, nessun worker lo esegue (probabile riavvio dei contenitori)'

_cache = {'t': 0.0, 'v': None}


def _da_gruppo(gruppo, vivi):
    for lavori in (gruppo or {}).values():
        for lavoro in lavori or []:
            richiesta = lavoro.get('request') or lavoro
            if richiesta.get('id'):
                vivi[richiesta['id']] = richiesta.get('name', '')


def lavori_vivi(forza=False):
    """Dict {task_id: nome} dei lavori attivi, riservati o programmati.
    None se nessun worker risponde."""
    from escriptorium.celery import app as celery_app
    if not forza and time.time() - _cache['t'] < TTL_CACHE:
        return _cache['v']
    try:
        ispettore = celery_app.control.inspect(timeout=2.0)
        attivi = ispettore.active()
        if attivi is None:                      # nessuna risposta: non so cosa gira
            v = None
        else:
            v = {}
            _da_gruppo(attivi, v)
            _da_gruppo(ispettore.reserved(), v)
            _da_gruppo(ispettore.scheduled(), v)
    except Exception:
        v = None
    _cache.update(t=time.time(), v=v)
    return v


def addestramento_vivo():
    """True solo se un addestramento gira davvero (non conta lo stato nel database)."""
    from .gpu import ADDESTRAMENTO
    vivi = lavori_vivi()
    if not vivi:
        return False
    return any(nome.rsplit('.', 1)[-1] in ADDESTRAMENTO for nome in vivi.values())


def fantasmi(vivi):
    """TaskReport in stato 'in corso' che nessun worker sta eseguendo."""
    from reporting.models import TaskReport
    partiti_prima = timezone.now() - timedelta(seconds=ETA_MINIMA)
    return (TaskReport.objects.filter(workflow_state=1, started_at__lt=partiti_prima)
            .exclude(task_id__in=[k for k in vivi if k]))


def interrompi(applica=False):
    """Elenca i fantasmi; con applica=True li segna come annullati (stato 4).
    Restituisce [(pk, metodo, partito)]. Solleva RuntimeError se i worker non rispondono."""
    vivi = lavori_vivi(forza=True)
    if vivi is None:
        raise RuntimeError('nessun worker risponde: non segno nulla')
    qs = fantasmi(vivi)
    elenco = [(r.pk, r.method, r.started_at) for r in qs]
    if applica:
        ora = timezone.now()
        for r in qs:
            r.workflow_state = 4
            r.done_at = ora
            r.messages = (r.messages + '\n' if r.messages else '') + NOTA_FANTASMA
            r.save(update_fields=['workflow_state', 'done_at', 'messages'])
    return elenco
