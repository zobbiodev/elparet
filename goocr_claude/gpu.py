"""goocr: interruttore della scheda video per segmentazione e trascrizione.

Modalità (salvata in Redis, condivisa da tutti i container):
  auto  scheda video, ma processore mentre un addestramento è in corso (predefinita)
  gpu   sempre scheda video
  cpu   sempre processore (scheda video libera per l'addestramento)
La scelta vale dal lavoro successivo: le pagine già in elaborazione finiscono come sono partite.
"""
import json
import os

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

CHIAVE = 'goocr:gpu_modo'
MODI = ('auto', 'gpu', 'cpu')
INFERENZA = ('segment', 'transcribe', 'recalculate_masks', 'forced_align')
ADDESTRAMENTO = ('train', 'train_from_collection', 'segtrain', 'segtrain_from_collection')


def _dispositivo_base():
    return os.getenv('KRAKEN_INFERENCE_DEVICE', 'cpu')


def modo():
    from django.core.cache import cache
    try:
        m = cache.get(CHIAVE)
    except Exception:
        m = None
    return m if m in MODI else 'auto'


def addestramento_in_corso():
    from reporting.models import TaskReport
    return TaskReport.objects.filter(
        workflow_state=1,
        method__in=['core.tasks.' + n for n in ADDESTRAMENTO]).exists()


def scegli():
    """Restituisce (dispositivo, motivo)."""
    base = _dispositivo_base()
    if not base.startswith('cuda'):
        return 'cpu', 'nessuna scheda video configurata'
    m = modo()
    if m == 'cpu':
        return 'cpu', 'scelto: sempre processore'
    if m == 'gpu':
        return base, 'scelto: sempre scheda video'
    if addestramento_in_corso():
        return 'cpu', 'automatico: addestramento in corso'
    return base, 'automatico: scheda video libera'


def collega_segnali():
    from celery.signals import task_postrun, task_prerun
    from django.conf import settings

    def prima(task_id=None, task=None, **kwargs):
        if task is None or task.name.rsplit('.', 1)[-1] not in INFERENZA:
            return
        try:
            dispositivo, motivo = scegli()
        except Exception:
            dispositivo, motivo = 'cpu', 'errore nella scelta'
        settings.KRAKEN_INFERENCE_DEVICE = dispositivo
        try:
            from reporting.models import TaskReport
            for r in TaskReport.objects.filter(task_id=task_id):
                r.append(f'goocr: dispositivo {dispositivo} ({motivo})')
        except Exception:
            pass

    def dopo(task=None, **kwargs):
        if task is None or task.name.rsplit('.', 1)[-1] not in INFERENZA:
            return
        if task.name.endswith('transcribe'):
            try:                                   # elParet: tipo di pagina appena c'è il testo
                from core.models import DocumentPart
                from .categorie import assegna
                pks = (kwargs.get('kwargs') or {}).get('instance_pks') or []
                for part in DocumentPart.objects.filter(pk__in=pks).select_related('document', 'typology'):
                    assegna(part)
            except Exception:
                pass
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    task_prerun.connect(prima, weak=False)
    task_postrun.connect(dopo, weak=False)


@login_required
def gpu(request):
    from django.core.cache import cache
    if request.method == 'POST':
        try:
            nuovo = json.loads(request.body or b'{}').get('modo')
        except ValueError:
            nuovo = None
        if nuovo in MODI:
            cache.set(CHIAVE, nuovo, timeout=None)
    dispositivo, motivo = scegli()
    return JsonResponse({'modo': modo(), 'dispositivo': dispositivo, 'motivo': motivo})
