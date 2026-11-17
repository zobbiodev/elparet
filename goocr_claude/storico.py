"""elParet: registro unico dei lavori (v13, R3).

- avvia / chiudi: aprono e chiudono una voce (indice, interesse, campagne, addestramento, lotto)
- aggiorna_addestramenti: chiude le voci di addestramento quando i loro task sono finiti
- api: endpoint per lo script del lotto, che ha solo il token API (non la sessione)
- confronto_dispositivi: velocità CPU e GPU dagli storici dei task
"""
import json
import re
from datetime import timedelta

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST


def avvia(tipo, comune='', registro='', utente='', dispositivo='', riferimento=''):
    from .models import Lavoro
    return Lavoro.objects.create(tipo=tipo, comune=comune[:200], registro=registro[:300],
                                 utente=utente[:150], dispositivo=dispositivo[:30],
                                 riferimento=str(riferimento)[:60]).pk


def chiudi(pk, stato='fatto', messaggio=''):
    from .models import Lavoro
    if pk:
        Lavoro.objects.filter(pk=pk).update(stato=stato, fine=timezone.now(), messaggio=messaggio[:2000])


def aggiorna_addestramenti():
    """Un addestramento è finito quando tutti i task del suo gruppo sono finiti (stato 3, 2 o 4)."""
    from reporting.models import TaskReport
    from .models import Lavoro
    for l in Lavoro.objects.filter(tipo='addestramento', stato='in_corso').exclude(riferimento=''):
        try:
            gruppo = int(l.riferimento)
        except ValueError:
            continue
        task = TaskReport.objects.filter(group_id=gruppo)
        if not task.exists() or task.filter(workflow_state__in=[0, 1]).exists():
            continue
        falliti = task.filter(workflow_state=2).count()
        annullati = task.filter(workflow_state=4).count()
        stato = 'errore' if falliti else 'interrotto' if annullati else 'fatto'
        fine = task.exclude(done_at=None).order_by('-done_at').values_list('done_at', flat=True).first()
        esito = f'{task.count()} task: {falliti} falliti, {annullati} annullati'
        Lavoro.objects.filter(pk=l.pk).update(stato=stato, fine=fine or timezone.now(),
                                              messaggio=(l.messaggio + ' · ' if l.messaggio else '') + esito)


def _utente_token(request):
    """Autenticazione con il token API (come eScriptorium): nessuna sessione, nessun CSRF."""
    from rest_framework.authentication import TokenAuthentication
    try:
        risultato = TokenAuthentication().authenticate(request)
    except Exception:
        return None
    return risultato[0] if risultato else None


@csrf_exempt
@require_POST
def api(request):
    utente = _utente_token(request)
    if utente is None:
        return JsonResponse({'errore': 'token non valido'}, status=403)
    try:
        dati = json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'errore': 'JSON non valido'}, status=400)
    azione = dati.get('azione')
    if azione == 'avvia':
        from .models import Lavoro
        tipi = dict(Lavoro.TIPI)
        if dati.get('tipo') not in tipi:
            return JsonResponse({'errore': 'tipo sconosciuto'}, status=400)
        pk = avvia(dati['tipo'], comune=str(dati.get('comune', '')), registro=str(dati.get('registro', '')),
                   utente=utente.username, dispositivo=str(dati.get('dispositivo', '')),
                   riferimento=str(dati.get('riferimento', '')))
        return JsonResponse({'pk': pk})
    if azione == 'chiudi':
        chiudi(int(dati.get('pk', 0)), dati.get('stato', 'fatto'), str(dati.get('messaggio', '')))
        return JsonResponse({'ok': True})
    return JsonResponse({'errore': 'azione sconosciuta'}, status=400)


def confronto_dispositivi(giorni=14, ore=None):
    """Tempo per pagina (mediana, lavori finiti da meno di 20 minuti) per fase e dispositivo, ultimi giorni.
    Il dispositivo lo scrive gpu.py nei messaggi di ogni lavoro ('goocr: dispositivo cuda:0 ...').
    L'indicizzazione non usa la scheda video: è sempre CPU."""
    import statistics
    from reporting.models import TaskReport
    da = timezone.now() - (timedelta(hours=ore) if ore else timedelta(days=giorni))
    dati = {}
    qs = (TaskReport.objects.filter(workflow_state=3, done_at__gte=da, started_at__isnull=False,
                                    method__in=['core.tasks.segment', 'core.tasks.transcribe', 'goocr_claude.indicizza', 'goocr_claude.pulizia'])
          .values_list('method', 'started_at', 'done_at', 'messages'))
    rx = re.compile(r'goocr: dispositivo (\S+)')
    rx_tra = re.compile(r'goocr: tra eseguita su (gpu|cpu)')
    rx_fasi = re.compile(r'goocr: tempi rete=([\d.]+) s vettorizzazione=([\d.]+) s pagine=(\d+)(?: memoria=(\d+) MB)?')
    rx_memoria = re.compile(r'memoria=(\d+) MB')
    for metodo, inizio, fine, msg in qs.iterator():
        if not fine:
            continue
        durata = (fine - inizio).total_seconds()
        if not 0 < durata < 1200:          # oltre 20 minuti: lavori sospesi, non misurano la fase
            continue
        if metodo.endswith('indicizza') or metodo.endswith('pulizia'):
            dispositivo = 'CPU'
        elif metodo.endswith('transcribe'):
            # dispositivo reale (scritto da gpu.dopo); il tag «dispositivo» è la scelta, non l'esecuzione
            m = rx_tra.search(msg or '')
            dispositivo = m.group(1).upper() if m else 'non registrato'
        else:
            m = rx.search(msg or '')
            if not m:
                continue
            dispositivo = nome_dispositivo(m.group(1))
        dati.setdefault((metodo.rsplit('.', 1)[-1], dispositivo), []).append(durata)
        # sottofasi della segmentazione: rete neurale (GPU o CPU) e vettorizzazione (CPU), per pagina
        m2 = rx_fasi.search(msg or '')
        if m2 and metodo.endswith('segment'):
            pagine = max(1, int(m2.group(3)))
            # dispositivo reale della rete: quello che kraken ha ricevuto (config=), non il tag del lavoro
            if 'config=gpu' in msg or 'corretta su gpu' in msg:
                dev_rete = 'GPU'
            elif 'config=cpu' in msg:
                dev_rete = 'CPU'
            else:
                dev_rete = None          # lavori senza il dispositivo reale: non si sa dove hanno girato
            if dev_rete:
                dati.setdefault(('rete', dev_rete), []).append(float(m2.group(1)) / pagine)
            dati.setdefault(('vettorizzazione', 'CPU'), []).append(float(m2.group(2)) / pagine)
    return sorted((metodo, disp, len(v), round(statistics.median(v), 1)) for (metodo, disp), v in dati.items())


def nome_dispositivo(x):
    """Come lo vede l'utente: CPU per il processore, GPU per la scheda video."""
    x = (x or '').strip()
    if x.startswith('cuda'):
        return 'GPU'
    if x.startswith('cpu'):
        return 'CPU'
    return x


def memoria_segmentazione(giorni=14):
    """Memoria di picco dei processi di segmentazione (MB): mediana e massimo, ultimi giorni."""
    import re
    import statistics
    from reporting.models import TaskReport
    da = timezone.now() - timedelta(days=giorni)
    rx = re.compile(r'memoria=(\d+) MB')
    valori = []
    for msg in TaskReport.objects.filter(method='core.tasks.segment', workflow_state=3, done_at__gte=da,
                                         messages__contains='memoria=').values_list('messages', flat=True).iterator():
        m = rx.search(msg or '')
        if m:
            valori.append(int(m.group(1)))
    if not valori:
        return None
    return {'mediana': round(statistics.median(valori)), 'massimo': max(valori), 'campioni': len(valori)}


def righe_al_secondo(ore=24):
    """Trascrizione misurata in righe al secondo, per dispositivo reale (gpu.dopo scrive «tra eseguita su»).
    Righe = linee con baseline della pagina (il conteggio avviene in SQL, a blocchi). Lavori finiti da meno di
    20 minuti, come confronto_dispositivi. Restituisce (dispositivo, lavori, righe, righe/s totali, mediana per lavoro)."""
    import statistics
    from core.models import Line
    from django.db.models import Count
    from reporting.models import TaskReport
    da = timezone.now() - timedelta(hours=ore)
    lavori = []
    rx = re.compile(r'goocr: tra eseguita su (gpu|cpu)')
    for part, inizio, fine, msg in (TaskReport.objects
            .filter(method='core.tasks.transcribe', workflow_state=3, done_at__gte=da, started_at__isnull=False,
                    document_part__isnull=False)
            .values_list('document_part_id', 'started_at', 'done_at', 'messages').iterator()):
        durata = (fine - inizio).total_seconds()
        m = rx.search(msg or '')
        if not m or not 0 < durata < 1200:
            continue
        lavori.append((part, m.group(1).upper(), durata))
    conteggi = {}
    ids = list({p for p, _, _ in lavori})
    for i in range(0, len(ids), 5000):
        for r in (Line.objects.filter(document_part_id__in=ids[i:i + 5000], baseline__isnull=False)
                  .values('document_part_id').annotate(n=Count('id'))):
            conteggi[r['document_part_id']] = r['n']
    gruppi = {}
    for part, disp, durata in lavori:
        n = conteggi.get(part, 0)
        if n:
            gruppi.setdefault(disp, []).append((n, durata))
    risultato = []
    for disp, v in sorted(gruppi.items()):
        righe = sum(n for n, _ in v)
        secondi = sum(d for _, d in v)
        mediana = statistics.median(n / d for n, d in v)
        risultato.append((disp, len(v), righe, round(righe / secondi, 2), round(mediana, 2)))
    return risultato
