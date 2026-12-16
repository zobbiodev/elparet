"""elParet: task periodico dell'autopilota (R6). Il programmatore è in docker-compose (servizio celerybeat)."""
from celery import shared_task


@shared_task(name='goocr_claude.autopilota')
def passo_autopilota():
    from .autopilota import passo
    try:
        return passo()
    except Exception as e:  # un errore non deve fermare il programmatore
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.sospesi')
def riprendi_sospesi():
    from .sospesi import riprendi
    try:
        return riprendi()
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.priorita')
def trascrizione_prioritaria():
    from .priorita import accoda, riordina
    from .segmentazioni import in_pausa
    if in_pausa():           # calcoli sospesi dal pulsante: non accoda nulla
        return 'sospeso'
    try:
        riordina()
        return accoda()
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.indice')
def controlla_coerenza():
    """Ogni 5 minuti: rimette in coda le fasi non più valide della catena (pulizia, trascrizione, indice)."""
    from .coerenza import pianifica
    try:
        n = pianifica()
        return f"in coda: {n['pulizia']} puliture, {n['trascrizione']} trascrizioni, {n['indice']} indici"
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.pulizia')
def pulizia_pagina(instance_pks, user_pk=None, **kwargs):
    """Pulizia di una pagina (ritaglio e strisce) quando la pagina non è più valida."""
    from django.utils import timezone
    from core.models import DocumentPart
    from .coerenza import firma, segna
    from .ritagli import pulisci
    n = 0
    for part in DocumentPart.objects.filter(pk__in=instance_pks).select_related('document'):
        pulisci(part)
        segna(part, pulita_il=timezone.now(), pulita_con=firma(part.document.project_id))
        n += 1
    return f'{n} pagine pulite'


@shared_task(name='goocr_claude.indicizza')
def indicizza_pagina(instance_pks, **kwargs):
    """Indicizza una pagina d'indice (una pagina per lavoro, come segmentazione e trascrizione)."""
    from core.models import DocumentPart
    from .indice import indicizza_parte
    n = 0
    for part in DocumentPart.objects.filter(pk__in=instance_pks).select_related('document', 'document__project', 'typology'):
        indicizza_parte(part)
        n += 1
    return f'{n} pagine indicizzate'


@shared_task(name='goocr_claude.macchina')
def misura_macchina():
    from .macchina import misura
    try:
        misura()
        return 'stato macchina aggiornato'
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.orfani')
def chiudi_orfani():
    """Ogni 30 minuti: chiude i record «in coda» che non hanno più un messaggio in Redis (accodamento.py)."""
    from .accodamento import chiudi_orfani as chiudi
    try:
        return f'chiusi {chiudi()}'
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.cruscotto')
def cruscotto():
    """Ogni 2 minuti: calcola il cruscotto dei lavori e lo mette in cache (cruscotto.py). La pagina legge solo la cache."""
    from .cruscotto import aggiorna
    try:
        return f'cruscotto in {aggiorna()} s'
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.raccolta_antenati')
def raccolta_antenati(pk):
    """Un passo breve della raccolta dell'elenco dei registri di Antenati (raccolta_antenati.py); si rimette in coda da solo."""
    from .raccolta_antenati import passo
    try:
        if passo(pk):
            raccolta_antenati.apply_async(args=[pk], queue='low-priority', countdown=1)
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.importa_antenati')
def importa_antenati():
    """Ogni 2 minuti: se nel lotto ci sono registri ricevuti da Antenati (cartelle di pagine o zip) e nessuna importazione è in corso, la avvia."""
    from .antenati_import import controlla_tutti
    try:
        return controlla_tutti()
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.progetti_cache')
def progetti_cache():
    """Ogni minuto: ricalcola l'elenco dei comuni per ogni utente, così la pagina Comuni si apre subito."""
    from .lotto import aggiorna_progetti_cache
    try:
        return f'aggiornati {aggiorna_progetti_cache()} utenti'
    except Exception as e:
        return f'errore: {type(e).__name__}: {e}'


@shared_task(name='goocr_claude.oracolo_gemini')
def oracolo_gemini(funzione, part_pk, profilo='flash', user_pk=None):
    """Una pagina all'Oracolo temporaneo Gemini (funzione: pagina / correzione / tabella). Se Gemini non è più disponibile
    (scadenza, tetto, errore di fatturazione) la pagina resta all'Oracolo claude-chat: si registra e non si ripete."""
    import logging
    from django.contrib.auth import get_user_model
    from core.models import DocumentPart
    from .oracolo_gemini import funzioni
    from .oracolo_gemini.client import OracoloNonDisponibile
    user = get_user_model().objects.get(pk=user_pk) if user_pk else get_user_model().objects.filter(is_superuser=True).first()
    try:
        if funzione == 'confronto':
            return str(funzioni.confronta(user, pagine=part_pk or 5)['cer'])
        part = DocumentPart.objects.select_related('document').get(pk=part_pk)
        if funzione == 'correzione':
            return f'{len(funzioni.correggi_righe(part, user, profilo))} righe corrette'
        if funzione == 'atti':
            atti = funzioni.estrai_atti(part, profilo)
            from .indice import indicizza_parte
            creati, _m, rimossi = indicizza_parte(part)
            return f'{len(atti)} atti estratti, {creati} eventi scritti, {rimossi} rimossi'
        if funzione == 'libera':
            r = funzioni.trascrivi_pagina_libera(part, user, profilo)
            return (f"{r['lette']} righe lette, {r['salvate']} abbinate alle {r['righe']} righe di elParet; "
                    f"{r['senza_riga']} senza riga corrispondente, {r['righe_vuote']} righe di elParet senza lettura")
        if funzione == 'tabella':
            return f'{len(funzioni.estrai_tabella(part, profilo))} atti estratti'
        r = funzioni.trascrivi_pagina(part, user, profilo)
        return f"{r['salvate']} righe su {r['attese']}" + (f" ({'; '.join(r['avvisi'])})" if r['avvisi'] else '')
    except OracoloNonDisponibile as e:
        logging.getLogger('goocr').warning('goocr: pagina %s non mandata a Gemini (%s): resta all\'Oracolo claude-chat', part_pk, e)
        return f'Gemini non disponibile: {e}'
