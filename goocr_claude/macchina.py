"""elParet: stato della macchina (CPU, RAM, swap, GPU, processi di elParet).

Un lavoro ogni 30 secondi sulla coda «gpu» (il worker GPU, che ha nvidia-smi) misura e salva lo
stato in cache; la pagina Prestazioni lo legge. La web non vede la GPU."""
import shutil
import subprocess

from django.core.cache import cache
from django.utils import timezone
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
    fasi = _pagine_ultimo_minuto() or {}
    try:
        from .concorrenza import misura_worker
        _proc = misura_worker()
    except Exception:
        _proc = {}
    try:
        from django.utils import timezone
        from .models import MisuraMacchina
        MisuraMacchina.objects.create(quando=timezone.now(), cpu=round(cpu, 1), ram=round(ram.percent, 1),
                                      gpu=g.get('utilizzo'), vram=round(100 * g['vram_usata'] / g['vram_totale'], 1) if g.get('vram_totale') else None,
                                      pag_tra=fasi.get('tra'), pag_seg=fasi.get('seg'), pag_seg_gpu=fasi.get('seg_gpu'),
                                      pag_tra_gpu=fasi.get('tra_gpu'), pag_conv=fasi.get('conv'), pag_pul=fasi.get('pul'), pag_ind=fasi.get('ind'),
                                      modi=_modi(), processi=_proc.get('processi'), thread=_proc.get('thread'))
    except Exception:
        import logging
        logging.getLogger('goocr').exception('goocr: campione della macchina non salvato')
    return dati


def _modi():
    """Modo impostato per ogni fase e dispositivo che ne risulta adesso (per vedere se la selezione funziona)."""
    from .gpu import FASI, modo, scegli
    return {f: {'modo': modo(f), 'dispositivo': scegli(f)[0]} for f in FASI}


def _pagine_ultimo_minuto():
    """Pagine finite negli ultimi 60 secondi per fase; trascrizione e segmentazione divise per dispositivo reale (dispositivo.reale)."""
    from django.utils import timezone
    from datetime import timedelta
    from reporting.models import TaskReport
    from .dispositivo import reale
    da = timezone.now() - timedelta(seconds=60)
    out = {'tra': 0, 'tra_gpu': 0, 'seg': 0, 'seg_gpu': 0, 'conv': 0, 'pul': 0, 'ind': 0}
    try:
        base = TaskReport.objects.filter(workflow_state=TaskReport.WORKFLOW_STATE_DONE, done_at__gte=da)
        for metodo, msg in base.values_list('method', 'messages'):
            nome = metodo.rsplit('.', 1)[-1]
            if nome == 'transcribe':
                out['tra'] += 1
                if reale(metodo, msg) == 'GPU':
                    out['tra_gpu'] += 1
            elif nome == 'segment':
                out['seg'] += 1
                if reale(metodo, msg) == 'GPU':
                    out['seg_gpu'] += 1
            elif nome in ('convert', 'generate_part_thumbnails', 'lossless_compression'):
                out['conv'] += 1
            elif nome == 'pulizia':
                out['pul'] += 1
            elif nome == 'indicizza':
                out['ind'] += 1
    except Exception:
        return None
    return out


INTERVALLI = {'1h': 3600, '6h': 6 * 3600, '24h': 86400, '7g': 7 * 86400, '1m': 31 * 86400, 'tutto': None}


def _bucket(intervallo):
    """Ampiezza di ciascun punto del grafico: 30 s per le ore, più larga per gli intervalli lunghi (media)."""
    return {'1h': 30, '6h': 30, '24h': 300, '7g': 1800, '1m': 3600, 'tutto': 86400}[intervallo]


CAMPI_STORIA = ['cpu', 'ram', 'gpu', 'vram', 'tra', 'tra_gpu', 'seg', 'seg_gpu', 'conv', 'pul', 'ind', 'proc', 'thr']
CAMPI_DB = {'cpu': 'cpu', 'ram': 'ram', 'gpu': 'gpu', 'vram': 'vram', 'tra': 'pag_tra', 'tra_gpu': 'pag_tra_gpu', 'seg': 'pag_seg',
            'seg_gpu': 'pag_seg_gpu', 'conv': 'pag_conv', 'pul': 'pag_pul', 'ind': 'pag_ind', 'proc': 'processi', 'thr': 'thread'}


@login_required
def storia_json(request):
    """Storico permanente per i grafici: media per blocco di tempo. Restituisce istanti (secondi) e valori (None = dato mancante)."""
    from django.db.models import Avg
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
        gruppi = {}
        colonne = [CAMPI_DB[c] for c in CAMPI_STORIA]
        for riga in qs.values_list('quando', *colonne, 'modi').iterator(chunk_size=5000):
            t = int(riga[0].timestamp()) // b * b
            gruppi.setdefault(t, []).append(riga[1:])
        for t in sorted(gruppi):
            v = gruppi[t]
            pt = {'t': t}
            for i, c in enumerate(CAMPI_STORIA):
                x = [r[i] for r in v if r[i] is not None]
                pt[c] = round(sum(x) / len(x), 2) if x else None
            ultimo = v[-1][-1] or {}                       # modalità impostata all'ultimo campione del blocco
            pt['mod_rete'] = (ultimo.get('rete') or {}).get('modo')
            pt['mod_tra'] = (ultimo.get('tra') or {}).get('modo')
            punti.append(pt)
    else:
        trunc = TruncHour if intervallo == '1m' else TruncDay
        anni = {c: Avg(CAMPI_DB[c]) for c in CAMPI_STORIA}
        for r in qs.annotate(p=trunc('quando')).values('p').annotate(**anni).order_by('p'):
            pt = {'t': int(r['p'].timestamp())}
            for c in CAMPI_STORIA:
                pt[c] = round(r[c], 2) if r[c] is not None else None
            punti.append(pt)
    return JsonResponse({'intervallo': intervallo, 'punti': punti})


@login_required
def cambi_json(request):
    """Ultimi cambi di modalità GPU/CPU/automatico per fase, con il dispositivo che ne è risultato."""
    from .models import CambioModo
    from .gpu import FASI
    righe = [{'quando': timezone.localtime(c.quando).strftime('%d/%m %H:%M:%S'), 'fase': FASI.get(c.fase, c.fase), 'da': c.da, 'a': c.a,
              'dispositivo': c.dispositivo, 'utente': c.utente} for c in CambioModo.objects.all()[:50]]
    return JsonResponse({'righe': righe})
