"""elParet: task periodico dell'autopilota (R6). Il programmatore è in docker-compose (servizio celerybeat)."""
from celery import shared_task


@shared_task(name='goocr_claude.autopilota')
def passo_autopilota():
    from .autopilota import passo
    try:
        return passo()
    except Exception as e:  # un errore non deve fermare il programmatore
        return f'errore: {type(e).__name__}: {e}'
