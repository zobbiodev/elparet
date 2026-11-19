"""elParet: controllo delle letture di Oracolo prima di salvarle.

Una risposta di Oracolo è legata alle righe per id. Se la segmentazione è cambiata, il testo può finire sulla riga sbagliata.
Il controllo confronta, riga per riga, la lettura nuova con quella delle altre trascrizioni della stessa riga (i modelli di Kraken).
Se meno della metà delle righe confrontabili coincide, la pagina viene rifiutata. Le righe senza altra lettura non sono giudicate:
la pagina risulta «non verificata» e lo dice."""
import difflib

SOGLIA_RIGA = 0.5       # rapporto di somiglianza perché due letture coincidano
SOGLIA_PAGINA = 0.5     # quota di righe confrontabili che devono coincidere


def somiglianza(a, b):
    return difflib.SequenceMatcher(None, (a or '').lower(), (b or '').lower()).ratio()


def verifica_pagina(righe_nuove):
    """righe_nuove: {line_pk: testo}. Ritorna dict con totali, confrontabili, concordi, esito ('ok', 'rifiutata', 'non verificata')."""
    from core.models import LineTranscription
    from django.db.models import Q
    pk = list(righe_nuove)
    altre = {}
    for lt in (LineTranscription.objects.filter(line_id__in=pk).exclude(content='')
               .exclude(transcription__name='Claude').values_list('line_id', 'content')):
        altre.setdefault(lt[0], lt[1])
    confrontabili = [p for p in pk if p in altre]
    concordi = [p for p in confrontabili if somiglianza(righe_nuove[p], altre[p]) >= SOGLIA_RIGA]
    if not confrontabili:
        esito = 'non verificata'
    elif len(concordi) / len(confrontabili) >= SOGLIA_PAGINA:
        esito = 'ok'
    else:
        esito = 'rifiutata'
    return {'righe': len(pk), 'confrontabili': len(confrontabili), 'concordi': len(concordi), 'esito': esito}
