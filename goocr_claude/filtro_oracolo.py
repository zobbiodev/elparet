"""elParet: filtro riga per riga delle letture di Oracolo all'import di una campagna.

Una lettura entra solo se si può verificare che sta sulla riga giusta, confrontandola con le trascrizioni dei modelli Kraken
della stessa riga (riferimenti; per ogni confronto vale il modello che somiglia di più, perché i modelli sbagliano in punti diversi):
- vuota: entra solo se anche i riferimenti sono (quasi) vuoti;
- non verificabile: nessun riferimento ha testo;
- troppo lunga: più di 1,8 volte il riferimento più lungo (+10 caratteri): di solito sono righe unite;
- diversa: somiglianza con la stessa riga sotto 0,5 (testo inventato o di un'altra riga);
- spostata: una riga vicina (fino a 3 sopra o sotto) somiglia molto di più della stessa riga.
"""
import difflib
from collections import defaultdict

SOGLIA = 0.5
LUNGHEZZA_MAX = 1.8
VICINE = 3
MARGINE_SPOSTATA = 0.15

MOTIVI = {'vuota': 'vuota ma la riga ha testo', 'non verificabile': 'nessuna lettura di riferimento',
          'troppo lunga': 'troppo lunga (righe unite)', 'diversa': 'diversa dalla riga (inventata o di altra riga)',
          'spostata': 'spostata (somiglia a una riga vicina)'}


def somiglianza(a, b):
    return difflib.SequenceMatcher(None, (a or '').lower(), (b or '').lower(), autojunk=False).ratio()


def _riferimenti(parti):
    """{part_pk: (ordine delle righe [pk], {line_pk: [testi dei modelli]})}."""
    from core.models import Line, LineTranscription
    out = {}
    for part_pk in parti:
        ordine = list(Line.objects.filter(document_part_id=part_pk).order_by('order', 'pk').values_list('pk', flat=True))
        testi = defaultdict(list)
        for lid, c in (LineTranscription.objects.filter(line__document_part_id=part_pk)
                       .exclude(transcription__name='Claude').exclude(content='').values_list('line_id', 'content')):
            if c.strip():
                testi[lid].append(c.strip())
        out[part_pk] = (ordine, testi)
    return out


def filtra(righe, linee, rif_nome=None):
    """righe: {line_pk: testo}; linee: {line_pk: Line}. Ritorna (accettate {pk: testo}, scartate {pk: (motivo, testo, riferimento)}).
    rif_nome non serve più (si usano tutti i modelli): resta per compatibilità."""
    rif = _riferimenti({l.document_part_id for l in linee.values()})
    ok, scarti = {}, {}
    for pk, testo in righe.items():
        g = str(testo or '').strip()
        ordine, testi = rif[linee[pk].document_part_id]
        refs = testi.get(pk, [])
        lungo = max(refs, key=len, default='')
        if not g:
            if len(lungo) < 5:
                ok[pk] = ''
            else:
                scarti[pk] = ('vuota', g, lungo)
            continue
        if len(lungo) < 3:
            scarti[pk] = ('non verificabile', g, lungo)
            continue
        if len(g) > LUNGHEZZA_MAX * len(lungo) + 10:
            scarti[pk] = ('troppo lunga', g, lungo)
            continue
        sims = [(somiglianza(g, r), r) for r in refs]
        s0, migliore = max(sims)
        if s0 < SOGLIA:
            scarti[pk] = ('diversa', g, migliore)
            continue
        i = ordine.index(pk) if pk in ordine else -1
        vicine = [v for j in range(max(0, i - VICINE), min(len(ordine), i + VICINE + 1)) if i >= 0 and j != i
                  for v in testi.get(ordine[j], []) if len(v) >= 5]
        smax = max([somiglianza(g, v) for v in vicine] or [0])
        if smax > s0 + MARGINE_SPOSTATA:
            scarti[pk] = ('spostata', g, migliore)
            continue
        ok[pk] = g
    return ok, scarti
