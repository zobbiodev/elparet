"""elParet: stato della macchina (CPU, RAM, swap, GPU, processi di elParet).

Un lavoro ogni 30 secondi sulla coda «gpu» (il worker GPU, che ha nvidia-smi) misura e salva lo
stato in cache; la pagina Prestazioni lo legge. La web non vede la GPU."""
import shutil
import subprocess

from django.core.cache import cache

CHIAVE = 'elparet:macchina'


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
    return dati
