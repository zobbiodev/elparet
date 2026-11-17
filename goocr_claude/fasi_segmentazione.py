"""elParet: misura le sottofasi della segmentazione nel worker: rete neurale (GPU o CPU) e vettorizzazione
(regioni e linee, sempre CPU). Il tempo di ogni sottofase finisce nel registro del lavoro di segmentazione
(riga «goocr: tempi rete=… vettorizzazione=… pagine=…»)."""
import logging
import os
import time

log = logging.getLogger('goocr')
_INFO = {}
_CONTA = {'n': 0}
_acc = {}          # tempi del lavoro in corso in questo processo (un lavoro alla volta per processo)
_ORIG = {}
_ORIGINALE_PRED = {}
_PROFILO = {'attivo': False, 'max': 3, 'fatti': 0, 'pr': None}


def _avvolgi(modulo, nome, chiave):
    f = getattr(modulo, nome, None)
    if f is None or (modulo.__name__, nome) in _ORIG:
        return
    _ORIG[(modulo.__name__, nome)] = f

    def misurato(*a, **k):
        t = time.perf_counter()
        try:
            return f(*a, **k)
        finally:
            _acc[chiave] = _acc.get(chiave, 0.0) + (time.perf_counter() - t)
    setattr(modulo, nome, misurato)


def _aggancia_tensore():
    """Verità fisica del dispositivo: un hook GLOBALE di torch (vale per ogni nn.Module del processo, qualunque
    oggetto kraken costruisca per l'inferenza) registra il dispositivo del primo tensore che entra in una rete durante
    il lavoro (gpu.ULTIMO['tensore']). Non dipende da configurazioni, scelte o tag: se il calcolo è avvenuto su cuda,
    il tensore era su cuda. gpu.dopo lo scrive nel TaskReport («goocr: eseguito su gpu|cpu (tensore cuda:0)») e
    dispositivo.reale legge solo quella riga. Gli hook sul singolo modello non bastano: kraken ricostruisce la rete
    in prepare_for_inference (provato il 17/11: 42 sottomoduli agganciati, nessuna chiamata)."""
    if 'hook_tensore' in _ORIG:
        return
    try:
        import torch
        from goocr_claude.gpu import ULTIMO

        def registra(_mod, ingressi):
            if 'tensore' in ULTIMO:
                return
            for x in ingressi:
                if isinstance(x, torch.Tensor):
                    ULTIMO['tensore'] = str(x.device)
                    return
        _ORIG['hook_tensore'] = torch.nn.modules.module.register_module_forward_pre_hook(registra)
    except Exception:
        log.exception('goocr: hook del dispositivo non installato')


def installa():
    """Avvolge le funzioni di kraken che fanno le sottofasi (una volta per processo).
    La segmentazione di eScriptorium passa da kraken.lib.vgsl.spred: rete (_compute_segmentation_map)
    e vettorizzazione (vec_regions, vec_lines)."""
    try:
        from kraken.lib.vgsl import spred
    except Exception:
        return False
    _aggancia_tensore()
    try:
        import core.tasks as _ct
        if not getattr(_ct, '_elparet_ptl', False):
            _ptl = _ct._to_ptl_device
            _ct._elparet_ptl = True

            def _to_ptl_device_spiato(device):
                uscita = _ptl(device)
                _INFO['ptl'] = f"ingresso={device!r} uscita={uscita}"
                return uscita
            _ct._to_ptl_device = _to_ptl_device_spiato
    except Exception:
        pass
    try:
        from kraken.tasks import SegmentationTaskModel
        if ('predict', 'SegmentationTaskModel') not in _ORIGINALE_PRED:
            _f = SegmentationTaskModel.predict
            _ORIGINALE_PRED[('predict', 'SegmentationTaskModel')] = _f

            def predict(self, im, config, *a, **k):
                from django.conf import settings as _st
                _INFO['predict'] = f"settings={getattr(_st, 'KRAKEN_INFERENCE_DEVICE', None)} config={getattr(config, 'accelerator', None)}/{getattr(config, 'device', None)}"
                # correzione: se il sistema ha scelto la GPU ma la configurazione arriva su CPU, usa la GPU
                try:
                    from goocr_claude.gpu import scegli
                    scelto, _motivo = scegli('rete')
                    if getattr(config, 'accelerator', None) == 'cpu' and scelto and scelto.startswith('cuda'):
                        from kraken.configs import SegmentationInferenceConfig
                        config = SegmentationInferenceConfig(accelerator='gpu', device=[int(scelto.split(':')[1])],
                                                             text_direction=getattr(config, 'text_direction', 'horizontal-lr'))
                        _INFO['predict'] += ' -> corretta su gpu'
                except Exception:
                    log.exception('goocr: correzione del dispositivo non riuscita')
                return _f(self, im, config, *a, **k)
            SegmentationTaskModel.predict = predict
    except Exception:
        pass
    # riconoscimento su GPU: eScriptorium 1.0 fissa accelerator='cpu' anche per la trascrizione (misurato il 16/11:
    # nvidia-smi a 0 % con quattro trascrizioni in corso). Stessa correzione della segmentazione, fase «tra».
    try:
        from kraken.tasks import RecognitionTaskModel
        if ('predict', 'RecognitionTaskModel') not in _ORIGINALE_PRED:
            _r = RecognitionTaskModel.predict
            _ORIGINALE_PRED[('predict', 'RecognitionTaskModel')] = _r

            def predict_r(self, im, segmentation, config, *a, **k):
                try:
                    from goocr_claude.gpu import modo, scegli
                    scelto, _motivo = scegli('tra')
                    # misurato il 16/11: riga per riga (batch 1, come fa eScriptorium) la GPU è più lenta della CPU
                    # (mediana 11,6 s contro 8,2 a pagina): si usa solo se scelta esplicitamente («gpu»), non in «auto».
                    # Con la trascrizione a batch (SPECIFICHE.md, H.3) la scelta automatica potrà tornare sulla GPU.
                    if modo('tra') == 'gpu' and getattr(config, 'accelerator', None) == 'cpu' and scelto and scelto.startswith('cuda'):
                        from kraken.configs import RecognitionInferenceConfig
                        campi = {c: getattr(config, c) for c in ('bidi_reordering', 'num_line_workers', 'padding', 'text_direction',
                                                                 'no_legacy_polygons', 'temperature') if hasattr(config, c)}
                        config = RecognitionInferenceConfig(accelerator='gpu', device=[int(scelto.split(':')[1])], **campi)
                        _INFO['predict_r'] = 'corretta su gpu'
                except Exception:
                    log.exception('goocr: correzione del dispositivo (riconoscimento) non riuscita')
                # dispositivo effettivo, per la misura: gpu.dopo lo scrive nel TaskReport della trascrizione
                from goocr_claude.gpu import ULTIMO
                ULTIMO['tra'] = 'gpu' if getattr(config, 'accelerator', None) == 'gpu' else 'cpu'
                return _r(self, im, segmentation, config, *a, **k)
            RecognitionTaskModel.predict = predict_r
    except Exception:
        pass
    # cache dei modelli per processo: eScriptorium ricarica il modello da disco a ogni pagina (0,5-2 s);
    # qui resta in memoria per (percorso, data del file), al massimo 3 modelli per tipo
    try:
        from kraken.tasks import RecognitionTaskModel, SegmentationTaskModel
        for cls_m in (RecognitionTaskModel, SegmentationTaskModel):
            if ('load_model', cls_m.__name__) in _ORIG:
                continue
            _lm = cls_m.load_model.__func__
            _ORIG[('load_model', cls_m.__name__)] = _lm
            _cache = {}

            def load_model(cls, path=None, _lm=_lm, _cache=_cache):
                k = None
                try:
                    k = (str(path), os.path.getmtime(path)) if path else ('predefinito', 0)
                    if k in _cache:
                        return _cache[k]
                except Exception:
                    k = None
                m = _lm(cls, path) if path else _lm(cls)
                if k is not None:
                    if len(_cache) >= 3:
                        _cache.pop(next(iter(_cache)))
                    _cache[k] = m
                return m
            cls_m.load_model = classmethod(load_model)
    except Exception:
        log.exception('goocr: cache dei modelli non installata')
    try:
        from . import trascrizione
        trascrizione.installa()
    except Exception:
        log.exception('goocr: trascrizione unica non installata')
    try:                                  # annullati nel database: non eseguiti anche se il messaggio è in coda
        from . import annullati
        annullati.installa()
    except Exception:
        log.exception('goocr: controllo degli annullati non installato')
    _avvolgi(spred, 'vec_regions', 'vettorizzazione')
    _avvolgi(spred, 'vec_lines', 'vettorizzazione')
    cls = spred.VGSLSegmentationInference
    if ('rete', cls.__name__) not in _ORIG:
        f = cls._compute_segmentation_map
        _ORIG[('rete', cls.__name__)] = f

        def rete(self, *a, **k):
            t = time.perf_counter()
            try:
                if a and hasattr(a[0], 'size'):
                    _INFO['immagine'] = f"{a[0].size} {a[0].mode}"
                _INFO['tensore'] = str(tuple(getattr(self, 'input', ())))
                from django.conf import settings as _st
                _cfg = getattr(self, '_inf_config', None)
                _INFO['dispositivo'] = f"settings={getattr(_st, 'KRAKEN_INFERENCE_DEVICE', None)} kraken={getattr(_cfg, 'accelerator', None)}/{getattr(_cfg, 'device', None)} nn={next(self.nn.parameters()).device}"
                return f(self, *a, **k)
            finally:
                _acc['rete'] = _acc.get('rete', 0.0) + (time.perf_counter() - t)
        cls._compute_segmentation_map = rete
    return True


def collega_segnali():
    from celery.signals import task_postrun, task_prerun
    installa()
    attiva_profilo_da_ambiente()
    from .sato_gpu import installa as sato_su_gpu
    sato_su_gpu()

    def prima(task_id=None, task=None, **kw):
        if task is not None and task.name.endswith('.segment'):
            _acc.clear()
            _INFO.clear()
            if _PROFILO['attivo'] and _PROFILO['fatti'] < _PROFILO['max']:
                import cProfile
                _PROFILO['pr'] = cProfile.Profile()
                _PROFILO['pr'].enable()

    def dopo(task_id=None, task=None, kwargs=None, **kw):
        if task is not None and task.name.endswith('.segment') and _PROFILO.get('pr') is not None:
            _salva_profilo(task_id)
        if task is None or not task.name.endswith('.segment') or not _acc:
            return
        _CONTA['n'] += 1
        try:
            from reporting.models import TaskReport
            n = len((kwargs or {}).get('instance_pks') or []) or 1
            import resource
            picco_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024   # memoria di picco del processo
            msg = (f"goocr: tempi rete={_acc.get('rete', 0):.1f} s vettorizzazione={_acc.get('vettorizzazione', 0):.1f} s "
                   f"pagine={n} memoria={picco_mb:.0f} MB immagine={_INFO.get('immagine', '?')} tensore={_INFO.get('tensore', '?')} {_INFO.get('dispositivo', '?')} {_INFO.get('predict', '?')} {_INFO.get('ptl', '?')} "
                   f"lavoro_del_processo={_CONTA['n']} pid={os.getpid()}")
            for r in TaskReport.objects.filter(task_id=task_id):
                r.append(msg)
        except Exception:
            log.exception('goocr: tempi della segmentazione non salvati')
        finally:
            _acc.clear()

    task_prerun.connect(prima, weak=False, dispatch_uid='goocr_fasi_prima')
    task_postrun.connect(dopo, weak=False, dispatch_uid='goocr_fasi_dopo')


def _salva_profilo(task_id):
    """Profilo (cProfile) di un lavoro di segmentazione in produzione, per i primi lavori (GOOCR_PROFILA=N)."""
    import io
    import os
    import pstats
    pr = _PROFILO['pr']
    _PROFILO['pr'] = None
    pr.disable()
    _PROFILO['fatti'] += 1
    cartella = '/usr/src/app/media/profili'
    os.makedirs(cartella, exist_ok=True)
    buf = io.StringIO()
    pstats.Stats(pr, stream=buf).sort_stats('cumulative').print_stats(45)
    with open(os.path.join(cartella, f'segmentazione_{_PROFILO["fatti"]}_{task_id}.txt'), 'w') as f:
        f.write(buf.getvalue())


def attiva_profilo_da_ambiente():
    import os
    try:
        n = int(os.getenv('GOOCR_PROFILA', '0'))
    except ValueError:
        n = 0
    if n > 0:
        _PROFILO.update(attivo=True, max=n)
