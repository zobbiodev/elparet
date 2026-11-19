"""elParet: titoli di chi firma gli atti (arciprete, curato, parroco, economo, delegato, ufficiale, sindaco…).

Il vocabolario sta nel database (TitoloFirma), non nel codice. Il seme iniziale è in SEME: si inserisce una volta sola.
L'indicizzazione (registra_pagina) conta le parole del vocabolario approvato nelle trascrizioni di ogni pagina, e cerca
candidati nuovi nelle frasi di firma («da me», «p me», «presenza di», «delegato»…). I candidati restano in attesa:
diventano titoli solo quando un umano li approva, perché l'OCR sbaglia. Ogni candidato ha la confidenza media dell'OCR.
Il titolo dominante di un registro (TitoloRegistro) è quello che lo scrittore usa in quel registro, con la sua quota."""
import re
from collections import Counter

SEME = {
    'arciprete': ['arcip'], 'curato': ['curato'], 'parroco': ['parroco'], 'economo': ['economo'],
    'delegato': ['delegat'], 'ufficiale': ['uffic', 'offic'], 'sindaco': ['sindaco'], 'segretario': ['segretario'],
    'notaio': ['notaio'], 'podestà': ['podest'], 'sacerdote': ['sacerd', 'prete'],
}
# frasi che precedono il nome o il titolo di chi firma
FRASI_FIRMA = re.compile(r"(?:da me|p me|avanti di me|delegat[oa]|presenza d[eiell]+|notificante|sotto ?scritto)\s+([a-zà-ù']{4,})")
# parole comuni nelle frasi di firma che non sono titoli
NON_TITOLI = {'sottoscritto', 'presente', 'presenza', 'signori', 'testimonj', 'testimoni', 'sposi', 'parti', 'stato',
              'civile', 'comune', 'casa', 'ufficiale', 'officiale', 'sudetto', 'suddetto', 'stesso', 'detto', 'assieme',
              'unitamente', 'sottonotati', 'ispettore', 'signor', 'signora', 'iale', 'dell', 'arci', 'zeni', 'zeno',
              'domenico', 'giovanni', 'bortolo', 'francesco', 'pietro', 'marco', 'marc', 'giacomo', 'giuseppe', 'tomaso',
              'stefano', 'faustino', 'vincenzo', 'antonio', 'paolo', 'angelo', 'lorenzo', 'battista', 'batta', 'anna'}
PREFISSI_UFFICIO = ("dall'uffic", "dall' uffic", "dell'uffic", "dell' uffic", "dall'offic", "dell'offic", "dall' offic", "dell' offic")


def semina():
    """Inserisce il seme nel database (una volta: le voci già presenti restano come sono)."""
    from .models import TitoloFirma
    for titolo, radici in SEME.items():
        for r in radici:
            TitoloFirma.objects.get_or_create(parola=r, defaults={'titolo': titolo, 'stato': 'approvato'})


def vocabolario():
    from .models import TitoloFirma
    return dict(TitoloFirma.objects.filter(stato='approvato').values_list('parola', 'titolo'))


def _pulito(testo):
    t = testo.lower()
    for f in PREFISSI_UFFICIO:
        t = t.replace(f, ' ')          # «delegato dall'ufficiale»: il firmatario è il delegato
    return t


def conta_titoli(testi, voc):
    """Conto per titolo delle parole del vocabolario approvato nelle righe date."""
    conto = Counter()
    for testo in testi:
        t = _pulito(testo)
        for radice, titolo in voc.items():
            conto[titolo] += t.count(radice)
    return +conto


def candidati(testi, voc):
    """Parole nelle frasi di firma che non sono nel vocabolario né tra le parole comuni: {parola: [occorrenze, confidenze]}."""
    out = {}
    for testo in testi:
        for m in FRASI_FIRMA.finditer(_pulito(testo)):
            w = m.group(1).strip("'")
            if len(w) < 5 or w in NON_TITOLI or any(r in w for r in voc):
                continue
            out.setdefault(w, 0)
            out[w] += 1
    return out


def registra_pagina(part):
    """Chiamata dall'indicizzazione per ogni pagina: aggiorna i candidati e le occorrenze del vocabolario."""
    from django.db.models import F
    from core.models import LineTranscription
    from .models import TitoloFirma
    semina()
    voc = vocabolario()
    righe = LineTranscription.objects.filter(transcription__name__icontains='Claude', line__document_part=part) \
        .exclude(content='').values_list('content', 'avg_confidence')
    testi = [t for t, _ in righe]
    if not testi:
        return
    registro = part.document.name
    conf = [c for _, c in righe if c is not None]
    media = sum(conf) / len(conf) if conf else None
    for radice in voc:
        n = sum(_pulito(t).count(radice) for t in testi)
        if n:
            TitoloFirma.objects.filter(parola=radice).update(occorrenze=F('occorrenze') + n, ultimo_registro=registro[:200])
    for w, n in candidati(testi, voc).items():
        obj, nuovo = TitoloFirma.objects.get_or_create(parola=w, defaults={'titolo': '', 'stato': 'candidato', 'primo_registro': registro[:200]})
        obj.occorrenze = F('occorrenze') + n
        obj.ultimo_registro = registro[:200]
        obj.save(update_fields=['occorrenze', 'ultimo_registro'])
        if media is not None:
            obj.refresh_from_db()
            obj.confidenza = media if obj.confidenza is None else (obj.confidenza + media) / 2
            obj.save(update_fields=['confidenza'])


def titolo_registro(nome_registro):
    """Titolo dominante di un registro, dalle trascrizioni di Oracolo, e salvato in TitoloRegistro."""
    from core.models import LineTranscription
    from .models import TitoloRegistro
    testi = LineTranscription.objects.filter(transcription__name__icontains='Claude', line__document_part__document__name=nome_registro) \
        .exclude(content='').values_list('content', flat=True)
    conto = conta_titoli(list(testi.iterator(chunk_size=3000)), vocabolario())
    tot = sum(conto.values())
    titolo, quota = ('', 0)
    if tot >= 5:
        titolo, n = conto.most_common(1)[0]
        quota = round(100 * n / tot)
    TitoloRegistro.objects.update_or_create(registro=nome_registro, defaults={'titolo': titolo, 'quota': quota})
    return titolo, quota
