"""elParet: lavori sospesi = in corso da oltre un'ora senza fine (resti di un riavvio dei worker).

Non contano nel tempo di lavoro. Vengono ripresi subito sulla coda «live», che è separata da quella
di default e quindi non aspetta gli altri lavori in coda. Il lavoro sospeso originale viene chiuso come errore.
"""
import logging
from datetime import timedelta

from django.utils import timezone

SOGLIA = timedelta(hours=1)
log = logging.getLogger('goocr')


def sospesi_qs():
    from reporting.models import TaskReport
    return TaskReport.objects.filter(workflow_state=TaskReport.WORKFLOW_STATE_STARTED, done_at__isnull=True,
                                     started_at__lt=timezone.now() - SOGLIA, method='core.tasks.segment',
                                     document_part__isnull=False)


def riprendi(limite=200):
    """Chiude i sospesi e li rimette in coda «live». Restituisce quanti ne ha ripresi."""
    from core.tasks import segment
    from reporting.models import TaskReport
    from .accodamento import accoda
    n = 0
    for r in sospesi_qs()[:limite]:
        r.workflow_state = TaskReport.WORKFLOW_STATE_ERROR
        r.messages = (r.messages or '') + '\ngoocr: sospeso da oltre un\'ora, ripreso in priorità'
        r.save(update_fields=['workflow_state', 'messages'])
        accoda(segment.si(instance_pks=[r.document_part_id], user_pk=r.user_id, model_pk=r.ocr_model_id,
                          steps='lines', override=True), 'live')
        n += 1
    if n:
        log.info('goocr: ripresi %s lavori sospesi sulla coda live', n)
    return n
