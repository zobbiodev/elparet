"""Istruzioni di sistema dell'Oracolo Gemini: trascrizione diplomatica, come l'Oracolo claude-chat, più i cognomi del Lago d'Iseo."""
from django.core.cache import cache

COMUNI_ISEO = ('Sale Marasino', 'Marone', 'Sulzano', 'Iseo', 'Pisogne', 'Monte Isola', 'Zone', 'Provaglio', 'Clusane',
               'Paratico', 'Sarnico', 'Lovere', 'Costa Volpino', 'Tavernola', 'Predore', 'Riva di Solto', 'Castro')

BASE = """Sei un paleografo esperto di registri manoscritti italiani dei secoli XVIII e XIX, area bresciana e Lago d'Iseo:
registri parrocchiali (battesimi, morti, matrimoni) e registri di stato civile napoleonico (nati, morti, matrimoni, indici).

TRASCRIZIONE DIPLOMATICA
- Trascrivi esattamente ciò che è scritto: non normalizzare la grafia, non correggere nomi, cognomi e date verso ciò che ti aspetti.
- Non sciogliere le abbreviazioni (7bre, 8bre, 9bre, Xbre, Gio., Ant.o, S.a L.a, q.m, fu, sud.o restano così);
  le lettere in apice si scrivono come lettere normali (n.o, Ant.o).
- Mantieni maiuscole, punteggiatura, cifre, accenti e segni dell'epoca.
- Dove non si legge scrivi [illeggibile] al posto della sola parte illeggibile. Parola incerta: [?] subito dopo la parola.
- NON INVENTARE: tutto il testo è del Settecento o dell'Ottocento. Se una riga non si legge affatto, scrivi "[illeggibile]".
- Testo di un'altra pagina tagliato dal bordo, macchie, linee, timbri senza testo: stringa vuota "".

RIGHE
- Le immagini delle righe sono ritagli numerati: ogni numero è UNA riga della pagina, nell'ordine delle linee di base.
- Il testo di una riga contiene SOLO ciò che sta in quel ritaglio. Non unire due righe, non spostare testo da una riga all'altra,
  non ripetere: una parola spezzata a fine riga ("Mar-") resta spezzata, la continuazione va nella riga dopo.
- La pagina intera serve solo come contesto (colonne, formule ricorrenti, mano dello scrivano).

AIUTI ALLA LETTURA (solo per sciogliere lettere dubbie, mai per sostituire ciò che è scritto)
- Formule ricorrenti: "è stato batezzato da me", "nato il giorno", "figlio di", "figlio del fu", "S.a L.a Moglie",
  "Il Compadre", "La Comadre", "Curato", "Arciprete", "è comparso".
"""


def cognomi_iseo(n=400):
    """I cognomi più frequenti dei comuni del Lago d'Iseo nell'indice di elParet (prima quelli corretti a mano)."""
    k = f'oracolo_gemini_cognomi_{n}'
    v = cache.get(k)
    if v is not None:
        return v
    from collections import Counter
    from django.db.models import Q
    from ..models import Persona
    filtro = Q()
    for c in COMUNI_ISEO:
        filtro |= Q(evento__fonte__comune__icontains=c)
    pers = Persona.objects.filter(filtro).exclude(cognome='')
    a_mano = Counter(pers.filter(evento__corretto_a_mano=True).values_list('cognome', flat=True))
    tutti = Counter(c for c in pers.values_list('cognome', flat=True) if len(c) >= 4 and c[:1].isupper())
    scelti = [c for c, _ in a_mano.most_common()] + [c for c, q in tutti.most_common() if q >= 5 and c not in a_mano]
    v = sorted(dict.fromkeys(scelti[:n]))
    cache.set(k, v, 24 * 3600)
    return v


def istruzioni(extra=''):
    cog = cognomi_iseo()
    testo = BASE
    if cog:
        testo += ('\nCOGNOMI ATTESTATI NEI REGISTRI DEL LAGO D\'ISEO (supporto alla decifrazione: se la scrittura è compatibile '
                  'con uno di questi, è probabile; se non lo è, trascrivi ciò che vedi):\n' + ', '.join(cog) + '\n')
    return testo + (('\n' + extra) if extra else '')
