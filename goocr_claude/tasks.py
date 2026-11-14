"""elParet: task periodico dell'autopilota (R6). Il programmatore è in docker-compose (servizio celerybeat)."""
from celery import shared_task


@shared_task(name='goocr_claude.autopilota')
def passo_autopilota():
    from .autopilota import passo
    try:
        return passo()
    except Exception as e:  # un errore non deve fermare il programmatore
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.sospesi')
def riprendi_sospesi():
    from .sospesi import riprendi
    try:
        return riprendi()
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.priorita')
def trascrizione_prioritaria():
    from .priorita import accoda
    try:
        return accoda()
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'
