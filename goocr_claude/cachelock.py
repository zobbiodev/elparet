"""elParet: un calcolo costoso in cache, fatto da un solo thread alla volta.

Con più thread nel web, `cache.get_or_set` fa partire lo stesso calcolo in tutti i thread che trovano la cache
vuota (valanga): cinque richieste di `lavori/comuni.json` insieme costavano da 5 a 57 secondi l'una. Qui il primo
thread prende un lucchetto in cache e calcola; gli altri aspettano il risultato (fino a `attesa` secondi) e, se
non arriva, calcolano per conto loro.
"""
import time

from django.core.cache import cache


def una_volta(chiave, calcolo, ttl, attesa=8.0, lucchetto_ttl=120):
    """Il valore in cache sotto `chiave`, o il risultato di `calcolo()` messo in cache per `ttl` secondi."""
    v = cache.get(chiave)
    if v is not None:
        return v
    lucchetto = chiave + ':lock'
    if cache.add(lucchetto, 1, lucchetto_ttl):
        try:
            v = calcolo()
            cache.set(chiave, v, ttl)
            return v
        finally:
            cache.delete(lucchetto)
    fine = time.monotonic() + attesa
    while time.monotonic() < fine:
        time.sleep(0.25)
        v = cache.get(chiave)
        if v is not None:
            return v
    return calcolo()
