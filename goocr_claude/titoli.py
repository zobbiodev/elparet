"""elParet: titoli di chi firma gli atti (arciprete, curato, parroco, economo, delegato, ufficiale, sindaco…).

Il titolo cambia con il registro (prima del 1806 l'arciprete, poi il delegato dell'ufficiale dello stato civile, poi
il parroco o il curato negli allegati). Ogni titolo ha le sue parole («arcip», «delegat»…). Il rilevatore conta
le parole nelle trascrizioni di un registro e dice quale titolo domina e con quale quota: è il titolo che lo scrittore
usa in quel registro. Non sceglie lo scrittore: lo caratterizza."""
from collections import Counter

TITOLI = {
    'arciprete': ['arcip'],
    'curato': ['curato'],
    'parroco': ['parroco'],
    'economo': ['economo'],
    'delegato': ['delegat'],
    'ufficiale': ['uffic', 'offic'],
    'sindaco': ['sindaco'],
    'segretario': ['segretario'],
    'notaio': ['notaio'],
    'podestà': ['podest'],
    'sacerdote': ['sacerd', 'prete'],
}


def parole_titolo(testo):
    """Titoli trovati in un testo (una riga o un registro intero), con il conto per titolo."""
    t = testo.lower()
    for frase in ("dall'uffic", "dall' uffic", "dell'uffic", "dell' uffic", "dall'offic", "dell'offic", "dall' offic", "dell' offic"):
        t = t.replace(frase, " ")          # «delegato dall'ufficiale»: il firmatario è il delegato
    conto = Counter()
    for titolo, radici in TITOLI.items():
        for r in radici:
            conto[titolo] += t.count(r)
    return +conto


def titolo_registro(documento_nome, minimo=5):
    """Titolo dominante di un registro (dalle trascrizioni di Oracolo). Restituisce (titolo, quota %, conteggi)."""
    from core.models import LineTranscription
    testi = LineTranscription.objects.filter(transcription__name__icontains='Claude', line__document_part__document__name=documento_nome) \
        .exclude(content='').values_list('content', flat=True)
    conto = Counter()
    for t in testi.iterator(chunk_size=3000):
        conto.update(parole_titolo(t))
    tot = sum(conto.values())
    if tot < minimo:
        return None, 0, dict(conto)
    titolo, n = conto.most_common(1)[0]
    return titolo, round(100 * n / tot), dict(conto.most_common(5))
