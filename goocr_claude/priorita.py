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
    from .accodamento import accoda
    from .autopilota import _utente
    user = _utente()
    m = modello_buono()
    if not user or not m:
        return 0
    nome = f'kraken:{m.name}'
    fatte = set(LineTranscription.objects.filter(transcription__name=nome).exclude(content='')
                .values_list('line__document_part_id', flat=True).distinct())
    in_coda = set(TaskReport.objects.filter(method='core.tasks.transcribe', done_at__isnull=True, workflow_state__in=(0, 1))
                  .values_list('document_part_id', flat=True))
    # pagine già passate da questo modello (anche se non hanno prodotto testo): non si rifanno, altrimenti
    # le pagine che danno righe vuote tornavano in coda ogni 5 minuti all'infinito (20/11: 28.000 lavori al giorno su 769 pagine)
    tentate = set(TaskReport.objects.filter(method='core.tasks.transcribe', ocr_model=m, workflow_state=TaskReport.WORKFLOW_STATE_DONE)
                  .values_list('document_part_id', flat=True))
    from core.models import Line
    con_righe = set(Line.objects.filter(document_part__workflow_state__in=STATI_SEGMENTATE)
                    .values_list('document_part_id', flat=True).distinct())
    da_fare = [pk for pk in DocumentPart.objects.filter(workflow_state__in=STATI_SEGMENTATE)
               .order_by('document_id', 'order').values_list('pk', flat=True)
               if pk not in fatte and pk not in in_coda and pk not in tentate and pk in con_righe][:limite]
    for pk in da_fare:
        pg = DocumentPart.objects.select_related('document').get(pk=pk)
        t, _ = Transcription.objects.get_or_create(document=pg.document, name=nome, archived=False)
        accoda(transcribe.si(instance_pks=[pk], model_pk=m.pk, user_pk=user.pk, transcription_pk=t.pk), 'live')
    if da_fare:
        log.info('goocr: %s pagine segmentate messe in trascrizione prioritaria con %s', len(da_fare), m.name)
    return len(da_fare)


PESO = {'massima': 2, 'alta': 1, 'normale': 0}
MOSSE_ID = 'elparet:priorita:ids'      # id dei lavori rimessi in coda con priorità (per non rifarli ogni 5 minuti)


def riordina():
    """Le pagine in attesa dei comuni con priorità alta o massima passano avanti: i lavori di trascrizione
    ancora non partiti vengono annullati e rimessi in coda pagina per pagina sulla coda live, il comune
    di priorità massima prima. Restituisce quante pagine sono state rimesse in coda."""
    from django.core.cache import cache
    from core.models import DocumentPart, Transcription
    from core.tasks import transcribe
    from escriptorium.celery import app as celery_app
    from reporting.models import TaskReport
    from django.db.models import Q
    from .models import OpzioniProgetto, PrioritaRegistro
    prio = {o.progetto_id: PESO.get(o.priorita, 0) for o in OpzioniProgetto.objects.exclude(priorita='normale')}
    prio_doc = {x.documento_id: PESO.get(x.priorita, 0) for x in PrioritaRegistro.objects.exclude(priorita='normale')}
    if not prio and not prio_doc:
        return 0
    gia = set(cache.get(MOSSE_ID) or [])
    aperti = TaskReport.objects.filter(method='core.tasks.transcribe', done_at__isnull=True, workflow_state=0).filter(
        Q(document_part__document__project_id__in=list(prio)) | Q(document_part__document_id__in=list(prio_doc)))
    # un lavoro si sposta solo se non è mai partito e non l'abbiamo già rimesso in coda noi
    gruppi = {}
    for r in aperti.select_related('document_part__document').order_by('queued_at'):   # tutti: un lavoro non va tagliato a metà
        if not r.task_id or r.task_id in gia or r.document_part_id is None:
            continue
        gruppi.setdefault(r.task_id, []).append(r)
    if not gruppi:
        return 0
    pezzi = []
    for tid, righe in gruppi.items():
        if any(r.workflow_state != 0 for r in righe):
            continue
        ref = righe[0]
        for r in righe:
            doc = r.document_part.document
            peso = max(prio.get(doc.project_id, 0), prio_doc.get(doc.pk, 0))   # il registro può alzare la priorità del comune
            pezzi.append((peso, r.queued_at, r.document_part_id, ref.ocr_model, ref.user_id, tid))
    if not pezzi:
        return 0
    pezzi.sort(key=lambda x: (-x[0], x[1]))
    nuovi = []
    for tid in set(p[5] for p in pezzi):
        celery_app.control.revoke(tid)
        TaskReport.objects.filter(task_id=tid, workflow_state=0).update(workflow_state=4)   # annullati: rimessi in coda sotto
    for prio_v, _q, pk, modello, utente, _tid in pezzi:
        pg = DocumentPart.objects.select_related('document').get(pk=pk)
        t, _ = Transcription.objects.get_or_create(document=pg.document, name=f'kraken:{modello.name}', archived=False)
        res = transcribe.si(instance_pks=[pk], model_pk=modello.pk, user_pk=utente, transcription_pk=t.pk).apply_async(queue='live')
        nuovi.append(res.id)
    cache.set(MOSSE_ID, (list(gia) + nuovi)[-20000:], 86400 * 2)
    log.info('goocr: %s pagine in attesa rimesse avanti per priorità di comune', len(pezzi))
    return len(pezzi)
