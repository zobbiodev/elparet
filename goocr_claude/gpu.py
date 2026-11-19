import logging
"""goocr: interruttore della scheda video per segmentazione e trascrizione.

Modalità per fase (salvata in Redis, condivisa da tutti i container; si imposta in Impostazioni):
  auto  scheda video, ma processore mentre un addestramento è in corso (predefinita)
  gpu   sempre scheda video
  cpu   sempre processore (scheda video libera per l'addestramento)
Fasi: rete (1a rete neurale), vett (1b vettorizzazione, filtro Sato), tra (3 trascrizione).
La scelta vale dal lavoro successivo: le pagine già in elaborazione finiscono come sono partite.
"""
import json
import os

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

log = logging.getLogger('goocr')
CHIAVE = 'goocr:gpu_modo'
MODI = ('auto', 'gpu', 'cpu')
FASI = {'rete': '1a Rete neurale', 'vett': '1b Vettorizzazione (filtro Sato)', 'scrit': '2 Identificazione scrittore', 'tra': '3 Trascrizione'}
INFERENZA = ('segment', 'transcribe', 'recalculate_masks', 'forced_align')
ADDESTRAMENTO = ('train', 'train_from_collection', 'segtrain', 'segtrain_from_collection')
# Dispositivo reale dell'ultima trascrizione in questo processo, scritto da fasi_segmentazione.predict_r.
# Il tag «dispositivo» dei messaggi dice cosa è stato SCELTO, non cosa è girato: in «auto» la trascrizione
# sceglie cuda ma resta su CPU. Per misurare serve il dato reale (16/11, storico.confronto_dispositivi).
ULTIMO = {}


def _dispositivo_base():
    return os.getenv('KRAKEN_INFERENCE_DEVICE', 'cpu')


def modo(fase='rete'):
    from django.core.cache import cache
    try:
        m = cache.get(f'{CHIAVE}:{fase}')
    except Exception:
        m = None
    return m if m in MODI else 'auto'


def addestramento_in_corso():
    """Conta solo un addestramento che un worker sta davvero eseguendo (v12: non lo stato nel DB).
    Il controllo chiede ai worker (lento): il risultato resta in cache 5 secondi, così le fasi non lo ripetono."""
    from django.core.cache import cache
    from .vivi import addestramento_vivo
    try:
        return bool(cache.get_or_set('goocr:addestramento_vivo', addestramento_vivo, 5))
    except Exception:
        return addestramento_vivo()


def scegli(fase='rete'):
    """Restituisce (dispositivo, motivo) per la fase."""
    base = _dispositivo_base()
    if not base.startswith('cuda'):
        return 'cpu', 'nessuna scheda video configurata'
    m = modo(fase)
    if m == 'cpu':
        return 'cpu', 'scelto: sempre processore'
    if m == 'gpu':
        return base, 'scelto: sempre scheda video'
    if addestramento_in_corso():
        return 'cpu', 'automatico: addestramento in corso'
    return base, 'automatico: scheda video libera'


def usa_gpu(fase):
    return scegli(fase)[0].startswith('cuda')


def collega_segnali():
    from celery.signals import task_postrun, task_prerun
    from django.conf import settings

    def prima(task_id=None, task=None, **kwargs):
        if task is None or task.name.rsplit('.', 1)[-1] not in INFERENZA:
            return
        try:
            fase = 'rete' if task.name.rsplit('.', 1)[-1] == 'segment' else 'tra'
            dispositivo, motivo = scegli(fase)
        except Exception:
            dispositivo, motivo = 'cpu', 'errore nella scelta'
        settings.KRAKEN_INFERENCE_DEVICE = dispositivo
        ULTIMO.pop('tensore', None)                # il dispositivo reale si misura da zero per ogni lavoro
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
                    from django.utils import timezone
                    from .coerenza import segna
                    segna(part, trascritta_il=timezone.now())
            except Exception:
                pass
        task_id = kwargs.get('task_id')
        if task_id:
            try:
                from reporting.models import TaskReport
                # LA riga del dispositivo reale: dal tensore entrato nella rete (hook di torch, fasi_segmentazione).
                # Se nessun tensore è passato (lavoro vuoto, errore prima della rete) resta «non registrato».
                tens = ULTIMO.pop('tensore', None)
                eseguito = ('gpu' if tens.startswith('cuda') else 'cpu') + f' (tensore {tens})' if tens else 'non registrato'
                righe = [f'goocr: eseguito su {eseguito}']
                if task.name.endswith('transcribe'):   # vecchia riga (configurazione passata a kraken), per confronto
                    righe.append(f"goocr: tra eseguita su {ULTIMO.pop('tra', 'non registrato')}")
                for r in TaskReport.objects.filter(task_id=task_id):
                    for riga in righe:
                        r.append(riga)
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
            dati = json.loads(request.body or b'{}')
        except ValueError:
            dati = {}
        fase, nuovo = dati.get('fase', 'rete'), dati.get('modo')
        if fase in FASI and nuovo in MODI:
            vecchio = modo(fase)
            cache.set(f'{CHIAVE}:{fase}', nuovo, timeout=None)
            try:
                from .models import CambioModo
                CambioModo.objects.create(utente=request.user.username, fase=fase, da=vecchio, a=nuovo, dispositivo=scegli(fase)[0])
            except Exception:
                log.exception('goocr: cambio di modo non registrato')
    righe = []
    for f, nome in FASI.items():
        dispositivo, motivo = scegli(f)
        righe.append({'fase': f, 'nome': nome, 'modo': modo(f), 'dispositivo': dispositivo, 'motivo': motivo})
    return JsonResponse({'fasi': righe})
