"""elParet: misura le sottofasi della segmentazione nel worker: rete neurale (GPU o CPU) e vettorizzazione
(regioni e linee, sempre CPU). Il tempo di ogni sottofase finisce nel registro del lavoro di segmentazione
(riga «goocr: tempi rete=… vettorizzazione=… pagine=…»)."""
import logging
import time

log = logging.getLogger('goocr')
_INFO = {}
_acc = {}          # tempi del lavoro in corso in questo processo (un lavoro alla volta per processo)
_ORIG = {}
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


def installa():
    """Avvolge le funzioni di kraken che fanno le sottofasi (una volta per processo).
    La segmentazione di eScriptorium passa da kraken.lib.vgsl.spred: rete (_compute_segmentation_map)
    e vettorizzazione (vec_regions, vec_lines)."""
    try:
        from kraken.lib.vgsl import spred
    except Exception:
        return False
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
        try:
            from reporting.models import TaskReport
            n = len((kwargs or {}).get('instance_pks') or []) or 1
            import resource
            picco_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024   # memoria di picco del processo
            msg = (f"goocr: tempi rete={_acc.get('rete', 0):.1f} s vettorizzazione={_acc.get('vettorizzazione', 0):.1f} s "
                   f"pagine={n} memoria={picco_mb:.0f} MB immagine={_INFO.get('immagine', '?')} tensore={_INFO.get('tensore', '?')}")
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
