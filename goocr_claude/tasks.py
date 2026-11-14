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


@shared_task(name='goocr_claude.indice')
def accoda_indice():
    from .indice_auto import accoda
    try:
        return f'{accoda()} pagine messe in indicizzazione'
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.indicizza')
def indicizza_pagina(instance_pks, **kwargs):
    """Indicizza una pagina d'indice (una pagina per lavoro, come segmentazione e trascrizione)."""
    from core.models import DocumentPart
    from .indice import indicizza_parte
    n = 0
    for part in DocumentPart.objects.filter(pk__in=instance_pks).select_related('document', 'document__project', 'typology'):
        indicizza_parte(part)
        n += 1
    return f'{n} pagine indicizzate'
