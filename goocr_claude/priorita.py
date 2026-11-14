"""elParet: la trascrizione prima della segmentazione.

Le pagine già segmentate e non ancora trascritte col modello attuale vanno sulla coda «live», separata dalla
segmentazione (che resta sulla coda di default). Così la trascrizione non aspetta le migliaia di segmentazioni.
Ogni 5 minuti (beat) prende le pagine nuove; le pagine già in coda non si duplicano.
"""
import logging
import os

log = logging.getLogger('goocr')
LIMITE = 400          # pagine per giro: la coda live non si riempie di colpo
STATI_SEGMENTATE = (6, 7, 8, 9)


def _produce_testo(modello):
    """Il modello ha scritto testo davvero: un modello che termina «bene» ma con righe vuote non è buono."""
    from core.models import LineTranscription
    return LineTranscription.objects.filter(transcription__name=f'kraken:{modello.name}').exclude(content='').exists()


def modello_buono():
    """Il modello con cui le ultime trascrizioni sono riuscite, se il suo file è davvero sul disco."""
    import os
    from reporting.models import TaskReport as TR
    for r in TR.objects.filter(method='core.tasks.transcribe', workflow_state=TR.WORKFLOW_STATE_DONE,
                               ocr_model__isnull=False).select_related('ocr_model').order_by('-done_at')[:20]:
        if r.ocr_model.file and os.path.exists(r.ocr_model.file.path) and _produce_testo(r.ocr_model):
            return r.ocr_model
    return None


def accoda(limite=LIMITE):
    from core.models import DocumentPart, LineTranscription, Transcription
    from core.tasks import transcribe
    from reporting.models import TaskReport
    from .autopilota import _utente
    user = _utente()
    m = modello_buono()
    if not user or not m:
        return 0
    nome = f'kraken:{m.name}'
    fatte = set(LineTranscription.objects.filter(transcription__name=nome).exclude(content='')
                .values_list('line__document_part_id', flat=True).distinct())
    in_coda = set(TaskReport.objects.filter(method='core.tasks.transcribe', done_at__isnull=True)
                  .values_list('document_part_id', flat=True))
    da_fare = [pk for pk in DocumentPart.objects.filter(workflow_state__in=STATI_SEGMENTATE)
               .order_by('document_id', 'order').values_list('pk', flat=True)
               if pk not in fatte and pk not in in_coda][:limite]
    for pk in da_fare:
        pg = DocumentPart.objects.select_related('document').get(pk=pk)
        t, _ = Transcription.objects.get_or_create(document=pg.document, name=nome, archived=False)
        transcribe.si(instance_pks=[pk], model_pk=m.pk, user_pk=user.pk, transcription_pk=t.pk).apply_async(queue='live')
    if da_fare:
        log.info('goocr: %s pagine segmentate messe in trascrizione prioritaria con %s', len(da_fare), m.name)
    return len(da_fare)
