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
    """Pagine (pk) che aspettano l'indice: decide il controllo di coerenza (coerenza.py)."""
    from .coerenza import da_fare
    return da_fare()['indice']


def accoda(limite=300):
    """Rimette in coda le fasi non più valide (vedi coerenza.py). Restituisce quante ne ha messe."""
    from .coerenza import pianifica
    n = pianifica(limite)
    cache.delete(K_CANDIDATE)
    return sum(n.values())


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
