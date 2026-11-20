"""elParet: corregge i cognomi letti male in un registro usando come vocabolario i cognomi corretti a mano (es. l'indice di Autore A).
Corregge solo se la somiglianza è alta (>= SOGLIA) e il cognome letto è raro nell'archivio (quindi probabilmente un errore di lettura).
Il cognome originale resta scritto negli avvisi dell'evento. Una nuova indicizzazione del registro ricrea le persone e annulla la correzione."""
import re
from collections import Counter
from difflib import SequenceMatcher

from django.db import transaction

from .models import Evento, Persona

SOGLIA = 0.85
RARO = 3


def correggi(documento_id, autore='Autore A', prova=True):
    voc = Counter(Persona.objects.filter(evento__autore=autore).exclude(cognome='').values_list('cognome', flat=True))
    freq = Counter(Persona.objects.exclude(cognome='').values_list('cognome', flat=True))
    fatte = []
    ps = Persona.objects.filter(evento__fonte__documento_id=documento_id).exclude(evento__autore=autore).exclude(cognome='').select_related('evento')
    with transaction.atomic():
        for p in ps:
            c = p.cognome
            if c in voc or freq[c] > RARO:
                continue
            nuovo = max(voc, key=lambda v: SequenceMatcher(None, c.lower(), v.lower()).ratio())
            sc = SequenceMatcher(None, c.lower(), nuovo.lower()).ratio()
            if sc < SOGLIA:
                continue
            fatte.append((c, nuovo, round(sc, 2)))
            if prova:
                continue
            ev = p.evento
            for q in Persona.objects.filter(evento=ev):
                if q.cognome == c:
                    q.cognome = nuovo
                q.nomi = re.sub(r'\b' + re.escape(c) + r'\b', nuovo, q.nomi)
                q.save(update_fields=['cognome', 'nomi'])
            nota = f'cognome «{c}» corretto in «{nuovo}» dal vocabolario di {autore}'
            if nota not in ev.avvisi:
                ev.avvisi = (ev.avvisi + '; ' if ev.avvisi else '') + nota
                ev.save(update_fields=['avvisi'])
    return fatte
