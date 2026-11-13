"""elParet: apre e chiude le voci del registro unico dei lavori (v13, R3)."""
from django.utils import timezone


def avvia(tipo, comune='', registro='', utente='', dispositivo=''):
    from .models import Lavoro
    return Lavoro.objects.create(tipo=tipo, comune=comune[:200], registro=registro[:300],
                                 utente=utente[:150], dispositivo=dispositivo[:30]).pk


def chiudi(pk, stato='fatto', messaggio=''):
    from .models import Lavoro
    if pk:
        Lavoro.objects.filter(pk=pk).update(stato=stato, fine=timezone.now(), messaggio=messaggio[:2000])


def confronto_dispositivi(giorni=14):
    """Durata media dei lavori di segmentazione e trascrizione per dispositivo (CPU, GPU), ultimi giorni.
    Il dispositivo lo scrive gpu.py nei messaggi di ogni lavoro ('goocr: dispositivo cuda:0 ...')."""
    import re
    from datetime import timedelta
    from reporting.models import TaskReport
    da = timezone.now() - timedelta(days=giorni)
    dati = {}
    qs = (TaskReport.objects.filter(workflow_state=3, done_at__gte=da, started_at__isnull=False,
                                    method__in=['core.tasks.segment', 'core.tasks.transcribe'])
          .values_list('method', 'started_at', 'done_at', 'messages'))
    rx = re.compile(r'goocr: dispositivo (\S+)')
    for metodo, inizio, fine, msg in qs.iterator():
        m = rx.search(msg or '')
        if not m or not fine:
            continue
        dispositivo = 'cpu' if m.group(1).startswith('cpu') else 'GPU' if m.group(1).startswith('cuda') else m.group(1)
        a = dati.setdefault((metodo.rsplit('.', 1)[-1], dispositivo), [0, 0.0])
        a[0] += 1
        a[1] += (fine - inizio).total_seconds()
    return sorted(((metodo, disp, n, round(tot / n, 1)) for (metodo, disp), (n, tot) in dati.items()))
