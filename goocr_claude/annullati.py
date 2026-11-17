"""elParet: un lavoro annullato nel database non deve più essere eseguito, anche se il suo messaggio è ancora in Redis.

Il 16-17/11 si sono trovati 5.633 messaggi di trascrizione annullati ancora in coda: annullare un lavoro cambia
lo stato del TaskReport (4) ma non toglie il messaggio dalla coda, e quando il worker lo prendeva il lavoro partiva.
Due punti, entrambi qui e non in eScriptorium:
- TaskReport.start() riporta lo stato a 1 (in lavorazione) anche per un lavoro annullato; a fine lavoro il
  record diventerebbe «completato», un falso successo. Il metodo non fa nulla se il record è annullato.
- Il task (transcribe, segment) esce subito se il suo TaskReport è annullato: nessun lavoro, nessuna scrittura.
Installato dal worker insieme alle altre patch (fasi_segmentazione.installa). Si spegne con
ELPARET_ANNULLATI=0.
"""
import logging
import os

log = logging.getLogger('goocr')
_FATTO = {}
TASK_CON_ANNULLAMENTO = ('transcribe', 'segment')


def _annullato(task_id):
    from reporting.models import TaskReport
    return TaskReport.objects.filter(task_id=task_id, workflow_state=TaskReport.WORKFLOW_STATE_CANCELED).exists()


def installa():
    if os.getenv('ELPARET_ANNULLATI', '1') == '0' or _FATTO.get('ok'):
        return
    try:
        from reporting import models as rm
        import core.tasks as ct
    except Exception:
        log.exception('goocr: controllo degli annullati non installato')
        return

    if not _FATTO.get('start'):
        _start = rm.TaskReport.start

        def start(self):
            if self.workflow_state == rm.TaskReport.WORKFLOW_STATE_CANCELED:
                log.info('goocr: lavoro %s annullato: non riportato in lavorazione', self.task_id)
                return
            return _start(self)
        rm.TaskReport.start = start
        _FATTO['start'] = True

    for nome in TASK_CON_ANNULLAMENTO:
        t = getattr(ct, nome, None)
        if t is None or getattr(t, '_elparet_annullati', False):
            continue
        _run = t.run

        def run(*args, _t=t, _run=_run, **kwargs):
            try:
                if _annullato(_t.request.id):
                    log.info('goocr: %s %s annullato nel database: non eseguito', _t.name, _t.request.id)
                    return None
            except Exception:
                log.exception('goocr: controllo dell\'annullamento non riuscito: eseguo il lavoro')
            return _run(*args, **kwargs)
        t.run = run
        t._elparet_annullati = True
    _FATTO['ok'] = True
