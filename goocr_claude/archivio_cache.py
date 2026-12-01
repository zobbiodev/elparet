"""elParet: cache della lista Archivio per utente.

La lista (fino a ~14.000 eventi) è costosa da costruire. La cache vale finché l'archivio non cambia: ogni salvataggio o
cancellazione di eventi, persone, relazioni, fonti e interesse aumenta una versione condivisa (Redis), che fa
scadere le voci. Il TTL di 120 s copre anche le scritture in blocco, che non emettono segnali.
"""
from django.core.cache import cache

CHIAVE_VERSIONE = 'elparet:archivio:versione'
TTL = 120


def versione():
    v = cache.get(CHIAVE_VERSIONE)
    if v is None:
        cache.set(CHIAVE_VERSIONE, 1, timeout=None)
        v = 1
    return v


def invalida(*_a, **_k):
    try:
        cache.incr(CHIAVE_VERSIONE)
    except ValueError:
        cache.set(CHIAVE_VERSIONE, 2, timeout=None)


def chiave(utente_pk, q, interesse):
    return f'elparet:archivio:{utente_pk}:{versione()}:{q}:{interesse}'


def collega():
    from django.db.models.signals import post_save, post_delete
    from .models import Evento, Persona, Relazione, Fonte, Interesse, InteresseEvento
    for modello in (Evento, Persona, Relazione, Fonte, Interesse, InteresseEvento):
        post_save.connect(invalida, sender=modello, dispatch_uid=f'arch-cache-save-{modello.__name__}')
        post_delete.connect(invalida, sender=modello, dispatch_uid=f'arch-cache-del-{modello.__name__}')
