"""elParet: tutti i lavori in coda (segmentazione e trascrizione) raggruppati per comune, con l'avanzamento di ogni comune.

- /goocr/claude/lavori/comuni.json   numeri per comune: registri, pagine, segmentate, trascritte, coda, in corso,
                                      e per registro quanto manca
"""
import collections
import os
import statistics
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import JsonResponse

from .editor import _documenti, conteggi_comuni

LAVORI = {'core.tasks.segment': 'segm', 'core.tasks.transcribe': 'tras', 'goocr_claude.indicizza': 'indice'}
TIPO = LAVORI
TEMPO_PREDEFINITO = {'segm': 46, 'tras': 185, 'indice': 2}   # secondi per pagina, se non ci sono dati recenti


def _tempi():
    """Secondi medi per pagina (ultimi 14 giorni) per segmentazione e trascrizione."""
    from django.utils import timezone
    from reporting.models import TaskReport
    da = timezone.now() - timedelta(days=14)
    out = {}
    for metodo, tipo in LAVORI.items():
        d = [x for x in ((f - i).total_seconds() for i, f in TaskReport.objects.filter(
            method=metodo, workflow_state=3, done_at__gte=da, started_at__isnull=False, done_at__isnull=False)
            .order_by('-done_at').values_list('started_at', 'done_at')[:300]) if 0 < x < 1200]
        out[tipo] = statistics.mean(d) if d else TEMPO_PREDEFINITO[tipo]
    return out


def _concorrenza():
    try:
        return max(1, int(os.getenv('CELERY_MAIN_CONC', '2')))
    except ValueError:
        return 2


@login_required
def comuni_dati(request):
    from core.models import DocumentPart
    from reporting.models import TaskReport
    docs = _documenti(request.user)
    nomi = {}
    for pk, nome in docs.order_by().values_list('project_id', 'project__name').distinct():
        nomi[pk] = nome or 'Senza comune'
    registri = dict(docs.order_by().values_list('project_id').annotate(n=Count('pk')))
    pagine = dict(DocumentPart.objects.filter(document__in=docs).order_by()
                  .values_list('document__project_id').annotate(n=Count('pk')))
    conta = conteggi_comuni(request.user)
    from django.core.cache import cache
    from .indice_auto import da_indicizzare
    progetto_di = dict(DocumentPart.objects.filter(document__in=docs).order_by().values_list('pk', 'document__project_id'))
    da_ind = collections.Counter(progetto_di.get(pk) for pk in cache.get_or_set('elparet:indice:pk_da_fare', da_indicizzare, 120)
                                 if pk in progetto_di)
    pulite = collections.Counter(progetto_di.get(pk) for pk in set(TaskReport.objects.filter(
        method='goocr_claude.pulizia', workflow_state=3, document_part__isnull=False).values_list('document_part_id', flat=True))
        if pk in progetto_di)
    indicizzate = collections.Counter(progetto_di.get(pk) for pk in set(TaskReport.objects.filter(
        method='goocr_claude.indicizza', workflow_state=3, document_part__isnull=False).values_list('document_part_id', flat=True))
        if pk in progetto_di)

    coda = collections.defaultdict(lambda: {'segm': 0, 'tras': 0, 'indice': 0, 'in_corso': 0})
    per_registro = collections.defaultdict(lambda: collections.defaultdict(lambda: {'segm': 0, 'tras': 0, 'indice': 0, 'in_corso': 0}))
    lavori = (TaskReport.objects.filter(done_at__isnull=True, method__in=list(LAVORI), document__in=docs)
              .values_list('document__project_id', 'document_id', 'method', 'workflow_state', 'document__name'))
    for progetto, _doc_id, metodo, stato, nome_doc in lavori:
        tipo = LAVORI[metodo]
        for bersaglio in (coda[progetto], per_registro[progetto][nome_doc]):
            bersaglio[tipo] += 1
            if stato == 1:
                bersaglio['in_corso'] += 1
        nomi.setdefault(progetto, 'Senza comune')

    comuni = []
    for pk in sorted(set(nomi) | set(registri), key=lambda k: nomi.get(k, '')):
        c = conta.get(pk, {})
        q = coda.get(pk, {'segm': 0, 'tras': 0, 'indice': 0, 'in_corso': 0})
        pag = pagine.get(pk, 0)
        comuni.append({
            'id': pk, 'nome': nomi.get(pk, 'Senza comune'), 'registri': registri.get(pk, 0), 'pagine': pag,
            'segmentate': c.get('segmentate', 0), 'trascritte': c.get('trascritte', 0), 'corrette': c.get('corrette', 0),
            'coda_segm': q['segm'], 'coda_tras': q['tras'], 'coda_indice': q['indice'], 'in_corso': q['in_corso'],
            'da_indicizzare': da_ind.get(pk, 0), 'indicizzate': indicizzate.get(pk, 0), 'pulite': pulite.get(pk, 0),
            'dettaglio': [{'registro': r, 'segm': v['segm'], 'tras': v['tras'], 'in_corso': v['in_corso']}
                          for r, v in sorted(per_registro.get(pk, {}).items())],
        })
    tempi = _tempi()
    conc = _concorrenza()
    for c in comuni:
        da_seg = max(0, c['pagine'] - c['segmentate'])
        da_tra = max(0, c['pagine'] - c['trascritte'])
        c['da_segmentare'], c['da_trascrivere'] = da_seg, da_tra
        c['secondi_restanti'] = round((da_seg * tempi['segm'] + da_tra * tempi['tras'] + c['da_indicizzare'] * tempi['indice']) / conc)
    totale = {k: sum(c[k] for c in comuni) for k in ('registri', 'pagine', 'segmentate', 'trascritte', 'coda_segm', 'coda_tras', 'in_corso')}
    totale['secondi_restanti'] = sum(c['secondi_restanti'] for c in comuni)
    return JsonResponse({'comuni': comuni, 'totale': totale, 'tempi': tempi, 'concorrenza': conc})
