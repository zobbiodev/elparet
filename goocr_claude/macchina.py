"""elParet: stato della macchina (CPU, RAM, swap, GPU, processi di elParet).

Un lavoro ogni 30 secondi sulla coda «gpu» (il worker GPU, che ha nvidia-smi) misura e salva lo
stato in cache; la pagina Prestazioni lo legge. La web non vede la GPU."""
import shutil
import subprocess

from django.core.cache import cache
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required

CHIAVE = 'elparet:macchina'
STORIA = 'elparet:macchina:storia'
CAMPIONI = 720            # ogni 30 s: 6 ore di storico


def _gpu():
    exe = shutil.which('nvidia-smi')
    if not exe:
        return None
    try:
        out = subprocess.run([exe, '--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu',
                              '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=10).stdout.strip()
        nome, util, mem_u, mem_t, temp = [x.strip() for x in out.split(',')]
        return {'nome': nome, 'utilizzo': int(util), 'vram_usata': int(mem_u), 'vram_totale': int(mem_t), 'temperatura': int(temp)}
    except Exception:
        return None


def misura():
    import time
    import psutil
    cpu = psutil.cpu_percent(interval=1.0)
    ram = psutil.virtual_memory()
    swap = psutil.swap_memory()
    load = psutil.getloadavg()
    processi = [p for p in psutil.process_iter(['cmdline']) if any('celery' in c for c in (p.info['cmdline'] or []))]
    dati = {
        'quando': time.time(),
        'cpu': cpu, 'core': psutil.cpu_count(), 'carico': [round(x, 2) for x in load],
        'ram_usata_mb': int(ram.used / 2**20), 'ram_totale_mb': int(ram.total / 2**20), 'ram_percento': ram.percent,
        'swap_usata_mb': int(swap.used / 2**20), 'swap_totale_mb': int(swap.total / 2**20), 'swap_percento': swap.percent,
        'worker_celery': len(processi), 'gpu': _gpu(),
    }
    cache.set(CHIAVE, dati, 600)
    # storico permanente per il grafico (tabella MisuraMacchina). GPU non letta = campo vuoto, non zero.
    g = dati['gpu'] or {}
    pag_tra, pag_seg = _pagine_ultimo_minuto()
    try:
        from django.utils import timezone
        from .models import MisuraMacchina
        MisuraMacchina.objects.create(quando=timezone.now(), cpu=round(cpu, 1), ram=round(ram.percent, 1),
                                      gpu=g.get('utilizzo'), vram=round(100 * g['vram_usata'] / g['vram_totale'], 1) if g.get('vram_totale') else None,
                                      pag_tra=pag_tra, pag_seg=pag_seg)
    except Exception:
        import logging
        logging.getLogger('goocr').exception('goocr: campione della macchina non salvato')
    return dati


def _pagine_ultimo_minuto():
    """Pagine trascritte e segmentate negli ultimi 60 secondi (un lavoro finito = una pagina)."""
    from django.utils import timezone
    from datetime import timedelta
    from reporting.models import TaskReport
    da = timezone.now() - timedelta(seconds=60)
    try:
        base = TaskReport.objects.filter(workflow_state=TaskReport.WORKFLOW_STATE_DONE, done_at__gte=da)
        return base.filter(method='core.tasks.transcribe').count(), base.filter(method='core.tasks.segment').count()
    except Exception:
        return None, None


INTERVALLI = {'1h': 3600, '6h': 6 * 3600, '24h': 86400, '7g': 7 * 86400, '1m': 31 * 86400, 'tutto': None}


def _bucket(intervallo):
    """Ampiezza di ciascun punto del grafico: 30 s per le ore, più larga per gli intervalli lunghi (media)."""
    return {'1h': 30, '6h': 30, '24h': 300, '7g': 1800, '1m': 3600, 'tutto': 86400}[intervallo]


@login_required
def storia_json(request):
    """Storico permanente per il grafico: media per intervallo. Restituisce istanti (ISO, ora locale) e valori."""
    from django.db.models import Avg, Count
    from django.db.models.functions import TruncDay, TruncHour
    from django.utils import timezone
    from datetime import timedelta
    from .models import MisuraMacchina
    intervallo = request.GET.get('intervallo', '6h')
    if intervallo not in INTERVALLI:
        intervallo = '6h'
    durata = INTERVALLI[intervallo]
    qs = MisuraMacchina.objects.all()
    if durata:
        qs = qs.filter(quando__gte=timezone.now() - timedelta(seconds=durata))
    b = _bucket(intervallo)
    punti = []
    if intervallo in ('1h', '6h', '24h', '7g'):
        # raw o per blocchi di b secondi: si raggruppa in Python sui campioni (poche migliaia di righe)
        gruppi = {}
        for q in qs.values_list('quando', 'cpu', 'ram', 'gpu', 'vram', 'pag_tra', 'pag_seg').iterator(chunk_size=5000):
            t = int(q[0].timestamp()) // b * b
            gruppi.setdefault(t, []).append(q[1:])
        for t in sorted(gruppi):
            v = gruppi[t]
            def media(i):
                x = [r[i] for r in v if r[i] is not None]
                return round(sum(x) / len(x), 1) if x else None
            punti.append({'t': t, 'cpu': media(0), 'ram': media(1), 'gpu': media(2), 'vram': media(3), 'tra': media(4), 'seg': media(5)})
    else:
        trunc = TruncHour if intervallo == '1m' else TruncDay
        for r in qs.annotate(p=trunc('quando')).values('p').annotate(cpu=Avg('cpu'), ram=Avg('ram'), gpu=Avg('gpu'), vram=Avg('vram'),
                                                                    tra=Avg('pag_tra'), seg=Avg('pag_seg')).order_by('p'):
            punti.append({'t': int(r['p'].timestamp()), 'cpu': round(r['cpu'], 1) if r['cpu'] is not None else None,
                          'ram': round(r['ram'], 1) if r['ram'] is not None else None, 'gpu': round(r['gpu'], 1) if r['gpu'] is not None else None,
                          'vram': round(r['vram'], 1) if r['vram'] is not None else None,
                          'tra': round(r['tra'], 2) if r['tra'] is not None else None, 'seg': round(r['seg'], 2) if r['seg'] is not None else None})
    return JsonResponse({'intervallo': intervallo, 'punti': punti, 'campioni': qs.count() if intervallo == 'tutto' else None})
