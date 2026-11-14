"""elParet: indicizzazione come fase, una pagina alla volta (come segmentazione e trascrizione).

Una pagina va indicizzata quando è trascritta e non lo è ancora dopo l'ultima trascrizione.
Ogni pagina è un lavoro della coda «low-priority»: è lavoro di database e di testo, quindi usa la CPU
(la GPU non serve: misurato in Prestazioni). Il pilota controlla ogni 5 minuti.
La pagina «Aggiorna indice» di Archivio resta come ricostruzione completa.
"""
from django.core.cache import cache
from django.db.models import Max

METODO = 'goocr_claude.indicizza'
K_CANDIDATE = 'elparet:indice:da_fare'


def da_indicizzare():
    """Pagine (pk) trascritte che aspettano l'indice e non sono già in coda."""
    from core.models import LineTranscription
    from reporting.models import TaskReport
    tr = dict(TaskReport.objects.filter(method='core.tasks.transcribe', workflow_state=3, document_part__isnull=False)
              .values('document_part_id').annotate(t=Max('done_at')).values_list('document_part_id', 't'))
    con_testo = set(LineTranscription.objects.exclude(content='').values_list('line__document_part_id', flat=True).distinct())
    idx = dict(TaskReport.objects.filter(method=METODO, workflow_state=3, document_part__isnull=False)
               .values('document_part_id').annotate(t=Max('done_at')).values_list('document_part_id', 't'))
    in_coda = set(TaskReport.objects.filter(method=METODO, done_at__isnull=True, document_part__isnull=False)
                  .values_list('document_part_id', flat=True))
    out = []
    for pk in sorted(con_testo | set(tr), key=lambda k: k or 0):
        if not pk or pk in in_coda:
            continue
        ultima_tr, ultimo_idx = tr.get(pk), idx.get(pk)
        if ultimo_idx is None or (ultima_tr is not None and ultima_tr > ultimo_idx):
            out.append(pk)
    return out


def accoda(limite=300):
    """Mette in coda l'indice delle pagine in attesa, una per lavoro. Restituisce quante ne ha messe."""
    from django.contrib.auth import get_user_model
    from .tasks import indicizza_pagina
    utente = get_user_model().objects.filter(is_superuser=True).order_by('pk').first()
    pks = da_indicizzare()[:limite]
    for pk in pks:
        indicizza_pagina.si(instance_pks=[pk], user_pk=utente.pk if utente else None).apply_async(queue='low-priority')
    cache.delete(K_CANDIDATE)
    return len(pks)


def tempo_per_pagina():
    """Secondi per pagina (mediana degli ultimi 14 giorni); prima di avere misure, un valore prudente."""
    import statistics
    from datetime import timedelta
    from django.utils import timezone
    from reporting.models import TaskReport
    da = timezone.now() - timedelta(days=14)
    d = [(f - i).total_seconds() for i, f in TaskReport.objects.filter(
        method=METODO, workflow_state=3, done_at__gte=da, started_at__isnull=False, done_at__isnull=False)
        .values_list('started_at', 'done_at')[:2000]]
    d = [x for x in d if 0 < x < 1200]
    return statistics.median(d) if d else 2.0


def situazione(user):
    """Riga «Indicizzazione» della pagina Lavori: in corso, da fare, aggiornato."""
    from reporting.models import TaskReport
    in_corso = TaskReport.objects.filter(method=METODO, done_at__isnull=True).count()
    fatte = TaskReport.objects.filter(method=METODO, workflow_state=3).count()
    da_fare = cache.get(K_CANDIDATE)
    if da_fare is None:
        da_fare = len(da_indicizzare())
        cache.set(K_CANDIDATE, da_fare, 300)
    secondi = tempo_per_pagina()
    if in_corso or da_fare:
        stato = 'in corso' if in_corso else 'da aggiornare'
        totale = in_corso + da_fare
        return {'stato': stato, 'fatti': fatte, 'totale': totale + fatte,
                'percento': round(100 * fatte / (fatte + totale)) if fatte + totale else 0,
                'stima_secondi': int((in_corso + da_fare) * secondi), 'nuove': da_fare}
    return {'stato': 'aggiornato', 'fatti': fatte, 'totale': fatte, 'percento': 100, 'stima_secondi': 0, 'nuove': 0}
