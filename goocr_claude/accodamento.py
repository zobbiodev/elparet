"""elParet: accodamento senza doppi.

Un lavoro già in coda (messaggio in Redis, non ancora iniziato) non va riaccodato. La chiave sta nella cache
condivisa (Redis): viene impostata quando il lavoro si accoda e tolta quando un worker lo inizia (segnale
task_prerun, in apps.py). Il controllo che leggeva solo i TaskReport non vedeva i messaggi in attesa, e così
la stessa pagina veniva rimessa in coda a ogni giro.
"""
import logging

from django.core.cache import cache

log = logging.getLogger('goocr')
TTL = 14 * 24 * 3600          # rete di sicurezza: una chiave orfana sparisce dopo due settimane
TASK_CON_PAGINE = {'core.tasks.transcribe', 'core.tasks.segment', 'goocr_claude.pulizia', 'goocr_claude.indicizza'}


def chiave(task, kwargs):
    kw = kwargs or {}
    pagine = ','.join(str(p) for p in (kw.get('instance_pks') or []))
    return f"elparet:coda:{task}:{pagine}:{kw.get('model_pk')}:{kw.get('transcription_pk')}:{kw.get('steps')}"


def accoda(firma, queue, **opzioni):
    """Accoda la firma Celery se il lavoro non è già in coda. Restituisce True se l'ha accodato."""
    k = chiave(firma['task'], firma.get('kwargs'))
    if not cache.add(k, 1, TTL):
        return False
    try:
        firma.apply_async(queue=queue, **opzioni)
    except Exception:
        cache.delete(k)
        raise
    return True


def libera(task_name, kwargs):
    """Chiamata quando un worker inizia il lavoro: il messaggio non è più in coda."""
    if task_name in TASK_CON_PAGINE:
        cache.delete(chiave(task_name, kwargs))


def chiudi_orfani(eta_minuti=30):
    """Chiude come annullati i record «in coda» che non hanno più un messaggio in Redis.
    Così il contatore del piè di pagina e la stima restano coerenti con le code reali."""
    import json
    from datetime import timedelta
    import redis
    from django.conf import settings
    from django.utils import timezone
    from reporting.models import TaskReport
    r = redis.Redis(host=settings.REDIS_HOST, port=settings.REDIS_PORT, db=0)
    ids = set()
    for q in ('default', 'live', 'low-priority', 'gpu', 'intensive-inference'):
        for raw in r.lrange(q, 0, -1):
            try:
                ids.add(json.loads(raw)['headers']['id'])
            except Exception:
                pass
    soglia = timezone.now() - timedelta(minutes=eta_minuti)
    orfani = TaskReport.objects.filter(workflow_state=0, queued_at__lt=soglia).exclude(task_id__in=list(ids))
    n = orfani.update(workflow_state=4, done_at=timezone.now(), messages='goocr: copia senza messaggio in coda, chiusa')
    if n:
        log.info('goocr: chiusi %s record in coda senza messaggio', n)
    return n
