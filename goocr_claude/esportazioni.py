"""elParet: registra ogni esportazione (fase 20). Mai un errore qui deve impedire il download."""
import logging

log = logging.getLogger('goocr')


def registra(utente, formato, selezione, file, righe=None, byte=None):
    try:
        from .models import Esportazione
        Esportazione.objects.create(utente=getattr(utente, 'username', str(utente or ''))[:150], formato=formato,
                                    selezione=str(selezione or '')[:300], file=str(file or '')[:300], righe=righe, byte=byte)
    except Exception:
        log.exception('goocr: esportazione non registrata')
