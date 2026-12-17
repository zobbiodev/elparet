"""elParet: fascicoli di matrimonio. Le carte allegate (fedi di battesimo e di morte, consensi, pubblicazioni) stanno nel registro
una dietro l'altra, matrimonio per matrimonio. Qui si riconosce a quale coppia appartiene ogni carta.

Come: le coppie possibili vengono dagli atti di matrimonio, dalle pubblicazioni (con i quattro genitori) e dagli indici dello stesso comune,
più gli sposi nominati nei consensi del registro. Ogni carta prende un punteggio per ogni coppia (sposi, genitori, chi presenta la carta);
poi si sceglie la sequenza migliore lungo le pagine (Viterbi), perché le carte della stessa coppia sono vicine.
Una carta senza indizi propri entra nel fascicolo solo per posizione, e lo si dice. Se nessuna coppia torna, la carta resta fuori.

Non scrive mai sugli eventi né sull'albero: solo Fascicolo e Carta, che si possono ricostruire. Lo stato messo a mano (StatoCarta)
è separato e non viene mai toccato dalla ricostruzione."""
import os
import re
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache

from .interesse import norm, nomi_norm

# ---------------------------------------------------------------- nomi

_NOMI = {'ioannes': 'giovanni', 'ioanes': 'giovanni', 'ioanis': 'giovanni', 'ioanne': 'giovanni', 'gio': 'giovanni', 'gioani': 'giovanni', 'giovani': 'giovanni',
         'zuane': 'giovanni', 'giam': 'giovanni', 'giamaria': 'giovanni', 'giomaria': 'giovanni', 'gianmaria': 'giovanni', 'giovanmaria': 'giovanni',
         'giovanimaria': 'giovanni', 'giovamaria': 'giovanni', 'giambatista': 'battista', 'giobatista': 'battista', 'giovanbatista': 'battista', 'batista': 'battista',
         'bata': 'battista', 'baptista': 'battista', 'dominicus': 'domenico', 'dominici': 'domenico', 'franciscus': 'francesco', 'francisci': 'francesco', 'fran': 'francesco',
         'ioseph': 'giuseppe', 'iosephus': 'giuseppe', 'iosephi': 'giuseppe', 'giusepe': 'giuseppe', 'bernardinus': 'bernardino', 'bernardini': 'bernardino',
         'iacobus': 'giacomo', 'iacobi': 'giacomo', 'iacob': 'giacomo', 'iacomo': 'giacomo', 'petrus': 'pietro', 'petri': 'pietro', 'piero': 'pietro',
         'antonius': 'antonio', 'antoni': 'antonio', 'antonii': 'antonio', 'paulus': 'paolo', 'pauli': 'paolo', 'bartholomeus': 'bartolomeo', 'bartholomei': 'bartolomeo',
         'bartolameo': 'bartolomeo', 'bortolameo': 'bartolomeo', 'bortolo': 'bartolomeo', 'bartolo': 'bartolomeo', 'bortolomeo': 'bartolomeo', 'stephanus': 'stefano', 'stephani': 'stefano',
         'stefanus': 'stefano', 'andreas': 'andrea', 'laurentius': 'lorenzo', 'laurenti': 'lorenzo', 'angelus': 'angelo', 'angeli': 'angelo', 'aloisius': 'luigi', 'alovisio': 'luigi',
         'vincentius': 'vincenzo', 'vicenzo': 'vincenzo', 'vicentius': 'vincenzo', 'carolus': 'carlo', 'caroli': 'carlo', 'margarita': 'margherita', 'malgarita': 'margherita',
         'malgherita': 'margherita', 'margaritha': 'margherita', 'catharina': 'caterina', 'catarina': 'caterina', 'catherina': 'caterina', 'elisabeta': 'elisabetta', 'elisabeth': 'elisabetta',
         'isabeta': 'elisabetta', 'lisabeta': 'elisabetta', 'elisabetha': 'elisabetta', 'magdalena': 'maddalena', 'madalena': 'maddalena', 'iulia': 'giulia', 'iacoba': 'giacoma', 'bortolamea': 'bartolomea',
         'iacomina': 'giacoma', 'giacomina': 'giacoma', 'lucretia': 'lucrezia', 'ursula': 'orsola', 'ursola': 'orsola', 'ioanna': 'giovanna', 'zuana': 'giovanna', 'gioana': 'giovanna'}
_NOMI = {norm(k): norm(v) for k, v in _NOMI.items()}


@lru_cache(200000)
def nomi_di(s):
    """I nomi di battesimo in una forma sola: Joannes, Gio., Giommaria → giovani; Bortolo, Bartholomeus → bartolomeo."""
    out = []
    for t in nomi_norm(s or ''):
        t = _NOMI.get(t, t)
        if t not in out:
            out.append(t)
    return tuple(out)


@lru_cache(200000)
def cog_di(s):
    """Il cognome ridotto ai suoni che le grafie non cambiano (z=s, d=t, niente h, doppie semplici); «delle Donne» tutto attaccato."""
    n = norm(s).replace(' ', '').replace('ph', 'f').replace('h', '').replace('k', 'c').replace('z', 's').replace('d', 't').replace('sci', 'si')
    n = re.sub(r'(us|is)$', 'i', n) if len(n) > 5 else n
    return re.sub(r'(.)\1+', r'\1', n)


@lru_cache(600000)
def _lev(a, b):
    r = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, r[0] = r[0], i
        for j, y in enumerate(b, 1):
            p, r[j] = r[j], min(r[j] + 1, r[j - 1] + 1, p + (x != y))
    return r[-1]


@lru_cache(600000)
def sim(a, b):
    """0-1 fra due parole già ridotte."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    m = max(len(a), len(b))
    return 0.0 if abs(len(a) - len(b)) > m * .4 else 1 - _lev(*sorted((a, b))) / m


def sim_cog(a, b):
    return sim(cog_di(a), cog_di(b))


@lru_cache(300000)
def sim_nomi(a, b):
    """1 = primo nome uguale, 0.8 = un nome in comune, 0 = diversi, None = uno dei due manca."""
    a, b = nomi_di(a), nomi_di(b)
    if not a or not b:
        return None
    if sim(a[0], b[0]) >= .8 or ''.join(a) == ''.join(b):      # «Annamaria» e «Anna Maria»
        return 1.0
    if any(sim(x, y) >= .85 for x in a for y in b if x != 'maria' and y != 'maria'):
        return .8
    return 0.0


def stessa(p, q):
    """Quanto due (cognome, nomi) sono la stessa persona: 1 certa, 0.5 compatibile (manca il cognome), 0 no."""
    n = sim_nomi(p[1], q[1])
    if not n:
        return 0.0
    if not p[0] or not q[0]:
        return .5 if n == 1 else .3
    c = sim_cog(p[0], q[0])
    return (1.0 if n == 1 else .85) if c >= .74 else .35 if c >= .6 and n == 1 else 0.0


# ---------------------------------------------------------------- la carta

FIRMA = r'sindac|sindic|segretari|ufficial|uffizial|delegat|cancellier|notai|notaj|notar|podest|legalizz|autentic|arciprete|parroc|curat|paroc|rettore|vicario|prevost|giudice di pace'
RUOLI_FIRMA = ('Parroco', 'Ufficiale', 'Celebrante')
ESIBISCE = r'esib|produc|present[ea]|richied|instant|istant'
TIPI_CARTA = (('morte', r'\bmort|defunt|sepolt|obit'), ('battesimo', r'batte|battez|bapti'), ('nascita', r'nascita|\bnat[oa]\b'),
              ('consenso', r'consen|assen|rispett|avo |licenza|permess|adesione|consiglio di famiglia'), ('pubblicazione', r'pubblica|publica|denunz|opposiz'),
              ('matrimonio', r'matrimon|stato libero|nozze'))


def firmatario(ruolo, nomi, testo, professione=''):
    """Chi firma o autentica la carta (parroco, sindaco, segretario, notaio): non è una persona del fatto. Un testimone senza nome di
    battesimo è quasi sempre il sindaco o il segretario che firma col solo cognome."""
    if ruolo in RUOLI_FIRMA:
        return True
    if ruolo in ('Testimone', 'Altro'):
        return not (nomi or '').strip() or bool(re.search(FIRMA, f'{testo} {professione}', re.I))
    return False


def documento_di(avvisi):
    m = re.match(r'documento: ([^;]+)', avvisi or '')
    return m.group(1).strip() if m else ''


def luogo_di(avvisi):
    m = re.search(r'(?:^|; )(?:luogo): ([^;]+)', avvisi or '')
    return m.group(1).strip() if m else ''


def tipo_carta(doc):
    d = (doc or '').lower()
    primi = re.sub(r'\b(di|del|della|dei)\b.*', '', d) or d         # «fede di battesimo di …»: conta la testa
    m = re.match(r'\s*(?:fed[ei]|certificat[oi]|estratto|attestat[oi]|copia|atto|dichiarazione)\w*\s+(?:dell\'atto\s+)?(?:di|de|d\'|dell\')\s*(.+)', d)
    for testo in ((m.group(1)[:22] if m else primi), d):
        for t, rx in TIPI_CARTA:
            if re.search(rx, testo):
                return t
    return 'altro'


def _data(t):
    m = re.search(r'(\d{1,2})/(\d{1,2})/(1\d{3})', t or '')
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    except ValueError:
        return None


def carta_da(e):
    """Il contenuto utile di un evento «Allegato», come dizionario."""
    persone, firme = [], []
    for r in sorted(e.relazioni.all(), key=lambda r: r.pk):
        p = r.persona
        x = {'k': f'{r.ruolo}:{r.ordine}', 'ruolo': r.ruolo, 'c': p.cognome or '', 'n': p.nomi or '', 't': p.testo or '', 'sesso': p.sesso, 'pid': p.pk}
        (firme if firmatario(r.ruolo, p.nomi, p.testo, p.professione) else persone).append(x)
    m = re.search(r'atto ([\d/?]+)', e.data_testo or '')
    doc = documento_di(e.avvisi)
    return {'pk': e.pk, 'pag': e.fonte.pagina or 0, 'doc': doc, 'tipo': tipo_carta(doc), 'rilascio': _data(m.group(1)) if m else None, 'data': e.data, 'anno': e.anno,
            'luogo': luogo_di(e.avvisi), 'persone': persone, 'firme': firme, 'part': e.fonte.parte_id, 'numero': e.numero_atto}


def _sposi_della_carta(c):
    """(sposo, sposa) quando la carta parla della coppia che si sposa; nelle fedi di morte «Sposo» è il marito della defunta."""
    if c['tipo'] in ('morte', 'battesimo', 'nascita'):
        return None, None
    uno = lambda r: next((p for p in c['persone'] if p['ruolo'] == r and p['n']), None)
    return uno('Sposo'), uno('Sposa')


# ---------------------------------------------------------------- le coppie

class Coppia:
    """Una coppia che si sposa, con tutte le grafie viste. persone: {'sposo': [(c, n)], 'sposa': …, 'padre sposo': …}."""
    def __init__(self):
        self.persone = defaultdict(list)
        self.matrimoni, self.pubblicazioni, self.date, self.da_carte = [], [], [], False

    def metti(self, chi, c, n, capo=False):
        if (c or n) and (c, n) not in self.persone[chi]:
            self.persone[chi].insert(0, (c, n)) if capo else self.persone[chi].append((c, n))

    def punti(self, chi, p):
        return max((stessa(p, q) for q in self.persone.get(chi, ())), default=0.0)

    def nome(self, chi):
        """La grafia migliore: prima gli atti di matrimonio, poi le altre (l'ordine è quello di inserimento)."""
        v = self.persone.get(chi) or [('', '')]
        return max(v, key=lambda x: (bool(x[0]) + bool(x[1]), -v.index(x)))


def _stessa_coppia(a, sposo, sposa, d):
    if d and a.date and min(abs((x - d).days) for x in a.date) > 400:
        return False
    s, t = a.punti('sposo', sposo), a.punti('sposa', sposa)
    if min(s, t) >= .8 or (max(s, t) >= .99 and min(s, t) >= .35):
        return True
    # uno dei due è identico e dell'altro torna il nome ma non il cognome, letto male: basta se le date sono vicine
    vicine = d and a.date and min(abs((x - d).days) for x in a.date) <= 120
    chi, q = ('sposa', sposa) if s >= .99 else ('sposo', sposo)
    return bool(vicine and max(s, t) >= .99 and any(sim_nomi(n, q[1]) == 1 for _c, n in a.persone[chi]))


def coppie_del_comune(comune, anni, user_docs=None):
    """Le coppie note da matrimoni e pubblicazioni di un comune negli anni dati."""
    from .models import Evento
    qs = (Evento.objects.filter(tipo__in=('Matrimonio', 'Pubblicazione'), fonte__comune=comune, anno__gte=min(anni) - 1, anno__lte=max(anni) + 1)
          .select_related('fonte').prefetch_related('relazioni__persona'))
    out = []
    ordine = {('Matrimonio', 'Atto'): 0, ('Pubblicazione', 'Atto'): 1, ('Matrimonio', 'Indice'): 2}
    for e in sorted(qs, key=lambda e: (ordine.get((e.tipo, e.origine), 3), e.pk)):
        rel = defaultdict(list)
        for r in sorted(e.relazioni.all(), key=lambda r: (r.ordine, r.pk)):
            rel[r.ruolo].append((r.persona.cognome or '', r.persona.nomi or ''))
        con = rel.get('Coniuge', [])
        sposo = (rel.get('Sposo') or con[:1] or [None])[0]
        sposa = (rel.get('Sposa') or con[1:2] or [None])[0]
        if not sposo or not sposa or not sposo[1] or not sposa[1]:
            continue
        x = next((c for c in out if _stessa_coppia(c, sposo, sposa, e.data)), None)
        if x is None:
            x = Coppia()
            out.append(x)
        x.metti('sposo', *sposo)
        x.metti('sposa', *sposa)
        for ruolo, chi in (('Padre dello sposo', 'padre sposo'), ('Madre dello sposo', 'madre sposo'), ('Padre della sposa', 'padre sposa'), ('Madre della sposa', 'madre sposa')):
            for p in rel.get(ruolo, []):
                x.metti(chi, *p)
        if e.data:
            x.date.append(e.data)
        (x.matrimoni if e.tipo == 'Matrimonio' else x.pubblicazioni).append(e)
    return out


# ---------------------------------------------------------------- l'abbinamento

PARENTI = ('padre sposo', 'madre sposo', 'padre sposa', 'madre sposa')


def punteggio(c, x):
    """(punti, motivi) della carta c per la coppia x. Positivo = indizi propri, negativo = la carta parla d'altri."""
    punti, motivi = 0.0, []
    sposo, sposa = _sposi_della_carta(c)
    if sposo and sposa:
        a, b = x.punti('sposo', (sposo['c'], sposo['n'])), x.punti('sposa', (sposa['c'], sposa['n']))
        if a >= .8 and b >= .8:
            return 5.0, ['nomina entrambi gli sposi']
        if max(a, b) < .8 or min(a, b) < .35:
            return -3.0 + 2.5 * (max(a, b) >= .8), (['nomina uno degli sposi con un altro coniuge'] if max(a, b) >= .8 else [])
        return 3.0, ['nomina gli sposi, uno con grafia diversa']
    usati = set()
    intest = next((p for p in c['persone'] if p['ruolo'] == 'Intestatario'), None)
    for p in c['persone']:
        if p['ruolo'] in ('Padrino', 'Madrina') or not p['n']:
            continue
        q = (p['c'], p['n'])
        if p['ruolo'] == 'Testimone' and not re.search(ESIBISCE, p['t'], re.I):
            continue
        for chi in ('sposo', 'sposa'):
            if chi in usati:
                continue
            v = x.punti(chi, q)
            # un padre o una madre nella fede non sono gli sposi, anche se omonimi
            if v >= .8 and p['ruolo'] not in ('Padre', 'Madre') and not (c['tipo'] == 'morte' and p is intest):
                usati.add(chi)
                punti += 3 * v
                motivi.append({'Intestatario': f'è la fede dello {chi}' if chi == 'sposo' else f'è la fede della {chi}'}.get(p['ruolo'], f'nomina {"lo sposo" if chi == "sposo" else "la sposa"}'))
                break
        else:
            for chi in PARENTI:
                if chi in usati:
                    continue
                v = x.punti(chi, q)
                femmina = chi.startswith('madre')
                if p['ruolo'] in ('Padre', 'Sposo') and femmina or p['ruolo'] in ('Madre', 'Sposa') and not femmina:
                    continue
                if v >= .5:
                    usati.add(chi)
                    punti += (2.4 if p is intest else 1.5) * v
                    motivi.append(('è la fede di morte del ' if not femmina else 'è la fede di morte della ') + _di(chi) if p is intest and c['tipo'] == 'morte' and v >= .8
                                  else ('nomina il ' if not femmina else 'nomina la ') + _di(chi))
                    break
    nato = intest if c['tipo'] in ('battesimo', 'nascita') and intest and intest['n'] else None
    if nato and not usati & {'sposo', 'sposa'}:
        omonimo = next((chi for chi in ('sposo', 'sposa') if any((sim_nomi(nato['n'], n) or 0) >= .8 for _c, n in x.persone.get(chi, ()))), None)
        if omonimo:                            # nome giusto, cognome di un altro: cognome letto male, i genitori decidono
            punti += .6
            motivi.append(f'stesso nome {"dello sposo" if omonimo == "sposo" else "della sposa"}, cognome diverso')
        elif nato['c']:
            punti = min(punti, 1.0) - 1.6      # battesimo di qualcuno che non è nessuno dei due
    if not punti:
        soli = [p for p in c['persone'] if p['c'] and p['ruolo'] in ('Intestatario', 'Padre', 'Madre', 'Sposo', 'Sposa')]
        for chi in ('sposo', 'sposa'):
            if any(sim_cog(p['c'], q[0]) >= .74 for p in soli for q in x.persone.get(chi, ())):
                punti += .9
                motivi.append(f'stesso cognome {"dello" if chi == "sposo" else "della"} {chi}')
    if not punti:
        # fede di battesimo di una persona con nome e cognome che non c'entra con la coppia: quasi certamente un altro fascicolo
        return (-1.6 if c['tipo'] in ('battesimo', 'nascita') and intest and intest['c'] and intest['n'] else -.35), []
    return punti, motivi


def _di(chi):
    ruolo, di = chi.split()
    return f'{ruolo} {"dello" if di == "sposo" else "della"} {di}'


def _tempo(c, x):
    """Una carta rilasciata dopo il matrimonio, o un anno prima, non è di quel fascicolo."""
    d = c['rilascio']
    if not d or not x.date:
        return 0.0
    ultimo = max((m.data for m in x.matrimoni if m.data), default=None) or max(x.date)
    g = (ultimo - d).days
    return 0.0 if -20 <= g <= 240 else -.8 if -60 <= g <= 400 else -2.5


def sequenza(carte, coppie):
    """Per ogni carta l'indice della coppia (o None). Viterbi: cambiare fascicolo costa, restare senza indizi costa sempre di più
    quando la data di rilascio o la pagina si allontanano."""
    N = len(coppie)
    em = []
    for c in carte:
        riga = [punteggio(c, x) for x in coppie]
        em.append([min(p, 6.0) + _tempo(c, x) for (p, _m), x in zip(riga, coppie)] + [0.0])
    CAMBIO, FUORI = 1.3, .5
    costo, indietro = em[0][:] if em else [], []
    for j in range(N):
        costo[j] -= CAMBIO
    for i in range(1, len(carte)):
        a, b = carte[i - 1], carte[i]
        stacco = 0.0
        if a['rilascio'] and b['rilascio']:
            g = abs((a['rilascio'] - b['rilascio']).days)
            stacco = .25 if g <= 3 else 0.0 if g <= 30 else -.5
        if b['pag'] - a['pag'] > 5:
            stacco -= .4
        meglio = max(range(N + 1), key=costo.__getitem__)
        nuovo, da = [0.0] * (N + 1), [0] * (N + 1)
        for j in range(N + 1):
            resta = costo[j] + (stacco if j < N else 0.0)
            cambia = costo[meglio] - (CAMBIO if j < N else FUORI)
            if resta >= cambia:
                nuovo[j], da[j] = resta + em[i][j], j
            else:
                nuovo[j], da[j] = cambia + em[i][j], meglio
        costo = nuovo
        indietro.append(da)
    if not carte:
        return []
    j = max(range(N + 1), key=costo.__getitem__)
    out = [j]
    for da in reversed(indietro):
        j = da[j]
        out.append(j)
    return [None if j == N else j for j in reversed(out)]


def ruoli_precisi(c, x):
    """{«Padre:1»: {'di': 'sposo'|'sposa'|'intestatario', 'come': …}} per padri e madri. Solo quando la carta o il fascicolo lo dice:
    chi manca dal risultato è «non si sa»."""
    out = {}
    sposo, sposa = _sposi_della_carta(c)
    intest = next((p for p in c['persone'] if p['ruolo'] == 'Intestatario'), None)
    padri = [p for p in c['persone'] if p['ruolo'] in ('Padre', 'Madre')]
    chi = chi_e_intestatario(c, x) if x else ''
    for p in padri:
        t = p['t'].lower()
        m = re.search(r'(padre|madre|genitor\w*)[^,;]{0,25}(dello spos[oi]|della sposa|dello sposo)', t)
        if m:
            out[p['k']] = {'di': 'sposa' if 'sposa' in m.group(2) else 'sposo', 'come': 'scritto nella carta'}
            continue
        if c['tipo'] == 'morte' and intest and chi and chi not in ('sposo', 'sposa'):
            # nella fede di morte del padre dello sposo può comparire la madre dello sposo: è la vedova, non la madre del defunto
            base = 'padre' if p['ruolo'] == 'Padre' else 'madre'
            suo = next((s for s in ('sposo', 'sposa') if _di(f'{base} {s}') != chi and x.punti(f'{base} {s}', (p['c'], p['n'])) >= .8), None)
            if suo:
                out[p['k']] = {'di': suo, 'come': 'è il genitore noto dagli altri documenti del fascicolo'}
                continue
        if c['tipo'] in ('battesimo', 'nascita', 'morte') and intest:
            out[p['k']] = {'di': 'intestatario', 'come': 'genitore della persona della fede'}
            continue
        d = c['doc'].lower()
        soli = 'sposo' if re.search(r'genitori dello sposo|padre dello sposo|madre dello sposo', d) else 'sposa' if re.search(r'(genitori|padre|madre) della sposa', d) else ''
        if soli and len([q for q in padri if q['ruolo'] == p['ruolo']]) == 1:
            out[p['k']] = {'di': soli, 'come': 'scritto nel titolo della carta'}
            continue
        # la paternità scritta accanto allo sposo o alla sposa («di Angelo», «fu Vincenzo») e il cognome
        voti = Counter()
        for chi, s in (('sposo', sposo), ('sposa', sposa)):
            if not s:
                continue
            if p['ruolo'] == 'Padre':
                pat = re.search(r'\b(?:di|fu|del fu|quondam|q\.?m?\.?)\s+([A-Z][\w.]+(?: [A-Z][\w.]+)?)', s['t'])
                if pat and sim_nomi(pat.group(1), p['n']):
                    voti[chi] += 2
                if p['c'] and s['c'] and sim_cog(p['c'], s['c']) >= .74:
                    voti[chi] += 1
        if voti and (len(voti) == 1 or voti['sposo'] != voti['sposa']):
            out[p['k']] = {'di': voti.most_common(1)[0][0], 'come': 'paternità o cognome nella carta'}
            continue
        if x:
            q = (p['c'], p['n'])
            base = 'padre' if p['ruolo'] == 'Padre' else 'madre'
            a, b = x.punti(f'{base} sposo', q), x.punti(f'{base} sposa', q)
            if max(a, b) >= .8 and min(a, b) < .5:
                out[p['k']] = {'di': 'sposo' if a > b else 'sposa', 'come': 'dagli altri documenti del fascicolo'}
    # la madre scritta subito dopo un padre già assegnato, quando è l'unica coppia di genitori della carta
    if len(padri) == 2 and {p['ruolo'] for p in padri} == {'Padre', 'Madre'}:
        noti = [p for p in padri if p['k'] in out]
        if len(noti) == 1:
            altro = next(p for p in padri if p['k'] not in out)
            out[altro['k']] = {'di': out[noti[0]['k']]['di'], 'come': 'coniuge del genitore già riconosciuto nella stessa carta'}
    return out


def chi_e_intestatario(c, x):
    """Chi è, per la coppia, la persona della fede: sposo, sposa, padre dello sposo…; '' se non si sa."""
    p = next((p for p in c['persone'] if p['ruolo'] == 'Intestatario' and p['n']), None)
    if not p or not x:
        return ''
    q = (p['c'], p['n'])
    if c['tipo'] != 'morte':
        a, b = x.punti('sposo', q), x.punti('sposa', q)
        if max(a, b) >= .8 and a != b:
            return 'sposo' if a > b else 'sposa'
        # cognome letto male: bastano il nome giusto e i nomi di tutti e due i genitori
        g = {r: next((k['n'] for k in c['persone'] if k['ruolo'] == r and k['n']), '') for r in ('Padre', 'Madre')}
        si = [s for s in ('sposo', 'sposa') if any(sim_nomi(p['n'], n) == 1 for _c, n in x.persone[s])
              and all(g[r] and any(sim_nomi(g[r], n) == 1 for _c, n in x.persone.get(f'{r.lower()} {s}', ())) for r in g)]
        return si[0] if len(si) == 1 else ''
    v = sorted(((x.punti(chi, q), chi) for chi in PARENTI), reverse=True)
    if v[0][0] >= .8 and v[1][0] < v[0][0]:
        return _di(v[0][1])
    # nonni: «avo paterno di Bonaventura», con il nome di uno degli sposi
    t = f'{c["doc"]}; {p["t"]}'
    m = re.search(r'\b(av[oa]|nonn[oa])\s+(patern[oa]|matern[oa])(?:\s+(dello spos[oa]|della sposa)|\s+d[ie]l?l?a?\s+([\w ]+))?', t, re.I)
    if m:
        di = 'sposa' if m.group(3) and 'sposa' in m.group(3) else 'sposo' if m.group(3) else ''
        if not di and m.group(4):
            a, b = (max((sim_nomi(m.group(4), n) or 0 for _c, n in x.persone[k]), default=0) for k in ('sposo', 'sposa'))
            di = '' if a == b else 'sposo' if a > b else 'sposa'
        if di:
            return f'{"nonno" if m.group(1).lower() in ("avo", "nonno") else "nonna"} {m.group(2).lower()} {"dello sposo" if di == "sposo" else "della sposa"}'
    # la moglie di…: si sa di chi era moglie, non sempre che fosse la madre
    marito = next((k for k in c['persone'] if k['ruolo'] == 'Sposo' and k['n'] and not re.search(ESIBISCE + r'|figli|nipot', k['t'], re.I)), None)
    if marito and re.search(r'marit|mogli|vedov|uxor|vidua|coniug', f'{t} {marito["t"]}', re.I):
        h = (marito['c'], marito['n'])
        for chi in ('padre sposo', 'padre sposa'):
            if x.punti(chi, h) >= .8 and x.punti('sposo', h) < .8:
                return f'moglie del {_di(chi)}'
        # «Sposo» in una fede di morte di solito è lo sposo di oggi che la chiede: prima moglie solo se la carta dice «marito della defunta»
        if x.punti('sposo', h) >= .8 and re.search(r'marito della defunta|marito della morta|vedovo', marito['t'], re.I):
            return 'moglie precedente dello sposo'
    return ''


def analizza(documento):
    """(carte, coppie, assegnazioni) di un registro di allegati, senza scrivere niente."""
    from .models import Evento
    ev = list(Evento.objects.filter(tipo='Allegato', fonte__documento=documento).select_related('fonte').prefetch_related('relazioni__persona')
              .order_by('fonte__pagina', 'pk'))
    carte = [carta_da(e) for e in ev]
    if not carte:
        return [], [], []
    comune = ev[0].fonte.comune
    from .tabella import info_registro
    anni = [int(a) for a in re.findall(r'\d{4}', info_registro(documento.name).get('anni') or '')] or [c['rilascio'].year for c in carte if c['rilascio']] or [1810]
    coppie = coppie_del_comune(comune, anni)
    for c in carte:
        sposo, sposa = _sposi_della_carta(c)
        if not sposo or not sposa:
            continue
        x = next((k for k in coppie if _stessa_coppia(k, (sposo['c'], sposo['n']), (sposa['c'], sposa['n']), c['rilascio'])), None)
        if x is None:
            x = Coppia()
            x.da_carte = True
            coppie.append(x)
            if c['rilascio']:
                x.date.append(c['rilascio'])
        x.metti('sposo', sposo['c'], sposo['n'])
        x.metti('sposa', sposa['c'], sposa['n'])
        for k, r in ruoli_precisi(c, None).items():
            p = next(p for p in c['persone'] if p['k'] == k)
            if r['di'] in ('sposo', 'sposa'):
                x.metti(f'{p["ruolo"].lower()} {r["di"]}', p['c'], p['n'])
    for _giro in range(2):                     # secondo giro: con i genitori imparati dalle fedi di battesimo del primo
        scelte = sequenza(carte, coppie)
        for c, j in zip(carte, scelte):
            if j is None or c['tipo'] not in ('battesimo', 'nascita'):
                continue
            chi = chi_e_intestatario(c, coppie[j])
            if chi in ('sposo', 'sposa'):
                for p in c['persone']:
                    if p['ruolo'] in ('Padre', 'Madre') and p['n']:
                        coppie[j].metti(f'{p["ruolo"].lower()} {chi}', p['c'], p['n'])
        unite = _riunisci(scelte, coppie)
        if unite is not None:
            scelte = unite
    return carte, coppie, scelte


def _riunisci(scelte, coppie):
    """Una coppia nata da una o due carte sole, accanto al fascicolo di una coppia registrata con lo stesso sposo o la stessa sposa,
    è quella coppia con l'altro nome letto male."""
    tratti = []
    for i, j in enumerate(scelte):
        if tratti and tratti[-1][0] == j:
            tratti[-1][1].append(i)
        else:
            tratti.append((j, [i]))
    fuori, cambiato = list(scelte), False
    for n, (j, ii) in enumerate(tratti):
        if j is None or not coppie[j].da_carte or len(ii) > 2:
            continue
        for m in (n - 1, n + 1):
            k = tratti[m][0] if 0 <= m < len(tratti) else None
            if k is None or k == j or coppie[k].da_carte:
                continue
            a, b = coppie[j], coppie[k]
            if max(b.punti('sposo', a.nome('sposo')), b.punti('sposa', a.nome('sposa'))) >= .99:
                for i in ii:
                    fuori[i] = k
                for chi, v in a.persone.items():
                    if chi in PARENTI:
                        for q in v:
                            b.metti(chi, *q)
                cambiato = True
                break
    return fuori if cambiato else None


# ---------------------------------------------------------------- salvataggio

def _letta(part):
    from .oracolo_gemini.lotti import CARTELLA
    return os.path.exists(f'{CARTELLA}/libera_{part}_flash.json')


def _luogo_norm(s):
    return re.sub(r'\b(con|di|del|della|in|comune|parrocchia|contrada|terra|li|la|il)\b', ' ', norm(s)).strip()


def _fuori(luogo, comune):
    """Il fatto è di un altro comune? Confronto fra parole simili: «Salle marazino» è Sale Marasino."""
    l, c = _luogo_norm(luogo).split(), _luogo_norm(comune).split()
    if not l or not c:
        return None
    return not any(sim(cog_di(a), cog_di(b)) >= .72 for a in l if len(a) > 3 for b in c if len(b) > 3)


def ricostruisci(documento):
    """Rifà fascicoli e carte di un registro. Restituisce (fascicoli, carte nel fascicolo, carte fuori)."""
    from django.db import transaction
    from .models import Carta, Fascicolo
    carte, coppie, scelte = analizza(documento)
    if not carte:
        Fascicolo.objects.filter(documento=documento).delete()
        return 0, 0, 0
    comune = documento.project.name if documento.project_id else ''
    from .models import Evento
    comune_reg = Evento.objects.filter(pk=carte[0]['pk']).values_list('fonte__comune', flat=True).first() or comune
    pagine = {p.order + 1: p.pk for p in documento.parts.only('pk', 'order')}
    gruppi = defaultdict(list)
    for c, j in zip(carte, scelte):
        if j is not None:
            c['punti'], c['motivi'] = punteggio(c, coppie[j])
            g = gruppi[j]
            if not g or c['pag'] - g[-1][-1]['pag'] > 12:          # lontano: un altro matrimonio di omonimi, o una carta finita lì per sbaglio
                g.append([])
            g[-1].append(c)
    fatti = []
    for j, gg in gruppi.items():
        buoni = [g for g in gg if any(c['punti'] >= 2.5 for c in g)]
        if len(gg) > 1 and buoni:                                  # i gruppi senza nemmeno un indizio certo restano fuori
            gg = buoni
        fatti += [(j, g, len(gg)) for g in gg]
    dentro = {c['pk'] for _j, g, _n in fatti for c in g}
    nuove_carte, usate = [], Counter()
    with transaction.atomic():
        vecchi = {f.chiave: f for f in Fascicolo.objects.filter(documento=documento)}
        tenuti, di = set(), {}
        for j, cc, quanti in sorted(fatti, key=lambda g: (g[1][0]['pag'], g[1][0]['pk'])):
            x = coppie[j]
            certe = [c for c in cc if c['punti'] >= 2.5]
            entrambi = [c for c in certe if c['punti'] == 5.0 and c['motivi'] == ['nomina entrambi gli sposi'] or sum('spos' in m and 'fede' in m for m in c['motivi']) == 2]
            fedi = {m for c in certe for m in c['motivi'] if m in ('è la fede dello sposo', 'è la fede della sposa')}
            certo = bool(entrambi) or len(fedi) == 2 or (len(certe) >= 3 and bool(x.matrimoni or x.pubblicazioni))
            da, a = cc[0]['pag'], max(c['pag'] for c in cc)
            usate[da] += 1
            chiave = f'{documento.pk}:{da}' + ('' if usate[da] == 1 else chr(96 + usate[da]))
            tenuti.add(chiave)
            f = vecchi.get(chiave) or Fascicolo(documento=documento, chiave=chiave)
            f.da_pagina, f.a_pagina, f.comune = da, a, comune_reg
            (f.sposo_cognome, f.sposo_nomi), (f.sposa_cognome, f.sposa_nomi) = x.nome('sposo'), x.nome('sposa')
            f.persone = {k: [list(q) for q in v] for k, v in x.persone.items() if v}
            f.certezza = 'certo' if certo else 'probabile'
            f.motivo = (f'{len(entrambi)} carte nominano entrambi gli sposi' if len(entrambi) > 1 else 'una carta nomina entrambi gli sposi' if entrambi
                        else 'ci sono le fedi di tutti e due gli sposi' if len(fedi) == 2 else f'{len(certe)} carte con indizi propri' if certe else 'solo somiglianze di cognome o posizione')
            # l'atto di matrimonio: prima gli atti interi, poi le voci d'indice
            rilasci = [c['rilascio'] for c in cc if c['rilascio']]
            scarto = lambda e: 999 if not e.data or not rilasci else abs((e.data - max(rilasci)).days - 10)
            atti = sorted(x.matrimoni, key=lambda e: (scarto(e) // 60 if quanti > 1 else 0, e.origine != 'Atto', e.data is None, e.pk))
            if quanti > 1:
                f.certezza = 'probabile'
                f.motivo += f'; nel registro ci sono {quanti} gruppi di carte con gli stessi nomi, forse omonimi'
                atti = [e for e in atti if e.data and rilasci and -20 <= (e.data - max(rilasci)).days <= 240]
            f.matrimonio = atti[0] if atti else None
            f.matrimonio_certezza = ''
            if atti:
                d = atti[0].data
                nei_tempi = bool(d and rilasci and -20 <= (d - max(rilasci)).days <= 240)
                f.matrimonio_certezza = 'certo' if certo and nei_tempi and quanti == 1 else 'probabile'
            f.anno = (atti[0].anno if atti else None) or (max(rilasci).year if rilasci else None)
            f.altri_eventi = [e.pk for e in atti[1:] + x.pubblicazioni]
            con = {c['pag'] for c in cc}
            miei = {c['pk'] for c in cc}
            altre = {c['pag'] for c in carte if c['pk'] not in miei}
            # fino alla carta dopo: le pagine in coda di solito sono la continuazione dell'ultima
            dopo = min((c['pag'] for c in carte if c['pag'] > a), default=max(pagine, default=a) + 1)
            mancano = [n for n in range(da, dopo) if n not in con and n not in altre and n in pagine]
            f.non_lette = [n for n in mancano if not _letta(pagine[n])]
            f.senza_carte = [n for n in mancano if n not in f.non_lette]
            f.save()
            for c in cc:
                di[c['pk']] = (f, x)
        Carta.objects.filter(evento__fonte__documento=documento).delete()
        for c in carte:
            f, x = di.get(c['pk'], (None, None))
            p = c.get('punti', 0) if f else 0
            nuove_carte.append(Carta(
                evento_id=c['pk'], fascicolo=f, certezza='' if not f else 'certa' if p >= 2.5 else 'probabile' if p > .5 else 'posizione',
                motivo=('; '.join(c.get('motivi') or [] if f else []) or ('sta in mezzo alle altre carte del fascicolo' if f else 'nessuna coppia nota corrisponde'))[:300],
                tipo=c['tipo'], chi=chi_e_intestatario(c, x) if x else '', ruoli=ruoli_precisi(c, x), luogo=c['luogo'][:200], luogo_norm=_luogo_norm(c['luogo'])[:200],
                fuori_comune=_fuori(c['luogo'], comune_reg)))
        Carta.objects.bulk_create(nuove_carte)
        Fascicolo.objects.filter(documento=documento).exclude(chiave__in=tenuti).delete()
    return len(fatti), len(dentro), len(carte) - len(dentro)


def registri_da_rifare():
    """I registri con allegati nuovi o reindicizzati dopo l'ultima ricostruzione."""
    from django.db.models import F, Q
    from .models import Evento
    return list(Evento.objects.filter(tipo='Allegato', fonte__documento__isnull=False).filter(Q(carta=None) | Q(aggiornato__gt=F('carta__aggiornato')))
                .values_list('fonte__documento', flat=True).distinct().order_by())


def aggiorna_se_serve(massimo=6):
    """Alla lettura: rifà i registri cambiati (pochi per volta). Restituisce quanti ne restano."""
    from core.models import Document
    from django.core.cache import cache
    da_fare = registri_da_rifare()
    if not da_fare or not cache.add('elparet:fascicoli:lavoro', 1, 120):
        return len(da_fare)
    try:
        for d in Document.objects.filter(pk__in=da_fare[:massimo]):
            ricostruisci(d)
    finally:
        cache.delete('elparet:fascicoli:lavoro')
    return max(0, len(da_fare) - massimo)


# ---------------------------------------------------------------- stato delle carte

def impronta(e):
    """Che carta è, in breve: se la lettura cambia, uno stato messo prima va ricontrollato."""
    it = next((r.persona for r in sorted(e.relazioni.all(), key=lambda r: r.pk) if r.ruolo in ('Intestatario', 'Sposo')), None)
    return f'{tipo_carta(documento_di(e.avvisi))}|{cog_di(it.cognome) if it else ""}|{" ".join(nomi_di(it.nomi)[:1]) if it else ""}'[:200]


def _pagine_usate(parti):
    """{parte: [(persona, nome, titolo)]}: evidenze dell'albero con il link alla pagina (gli indizi non puntano alla carta)."""
    from .models import Evidenza
    parti = {p for p in parti if p}
    out = defaultdict(list)
    if parti:
        for e in Evidenza.objects.filter(annullata=False, url__contains='/claude/pagina/').select_related('persona'):
            m = re.search(r'/claude/pagina/(\d+)', e.url)
            if m and int(m.group(1)) in parti:
                out[int(m.group(1))].append((e.persona_id, f'{e.persona.nomi} {e.persona.cognome}'.strip(), e.titolo))
    return out


def arricchisci(eventi, righe):
    """Aggiunge alle righe dell'API, per gli allegati: fascicolo, chi è l'intestatario, di chi sono i genitori, luogo, stato, dove è già usata."""
    from core.models import DocumentPart
    from .fogli_doppi import copie_di
    from .models import Evidenza, StatoCarta
    coppie = [(e, r) for e, r in zip(eventi, righe) if e.tipo == 'Allegato']
    if not coppie:
        return
    fogli, doppie = copie_di({e.fonte.parte_id for e, _r in coppie if e.fonte.parte_id})
    nome_pag = {k: f'{d}:{o + 1}' for k, d, o in DocumentPart.objects.filter(pk__in=list(fogli)).values_list('pk', 'document_id', 'order')}
    altre = [x for v in doppie.values() for x in v]
    stati = {s.chiave: s for s in StatoCarta.objects.filter(chiave__in={e.chiave for e, _r in coppie} | {x.chiave for x in altre})}
    usate = _pagine_usate({e.fonte.parte_id for e, _r in coppie} | set(fogli))
    collegate = defaultdict(list)
    for v in Evidenza.objects.filter(evento__in={e.pk for e, _r in coppie} | {x.pk for x in altre}, annullata=False).select_related('persona'):
        collegate[v.evento_id].append((v.persona_id, f'{v.persona.nomi} {v.persona.cognome}'.strip(), v.titolo or 'evidenza sull\'evento'))
    for e, r in coppie:
        c = getattr(e, 'carta', None)
        if c:
            f = c.fascicolo
            r['tipo_carta'] = c.tipo
            r['luogo_fatto'] = c.luogo
            if c.fuori_comune:
                r['altro_luogo'] = True
            if f:
                r['fascicolo'] = {'id': f.chiave, 'sposi': f'{f.sposo_nomi} {f.sposo_cognome} × {f.sposa_nomi} {f.sposa_cognome}', 'carta': c.certezza, 'motivo': c.motivo}
            if any(x.ruolo == 'Intestatario' for x in e.relazioni.all()):
                r['intestatario_e'] = c.chi or 'non si sa'
            gen = []
            for x in sorted(e.relazioni.all(), key=lambda x: x.pk):
                if x.ruolo in ('Padre', 'Madre'):
                    k = c.ruoli.get(f'{x.ruolo}:{x.ordine}')
                    di = {'sposo': 'dello sposo', 'sposa': 'della sposa', 'intestatario': "dell'intestatario" + (f' ({c.chi})' if c.chi else '')}.get((k or {}).get('di'), 'non si sa di chi')
                    gen.append({'nome': f'{x.persona.nomi} {x.persona.cognome}'.strip(), 'ruolo': f'{x.ruolo.lower()} {di}', 'come': (k or {}).get('come', '')})
            if gen:
                r['genitori'] = gen
        s = stati.get(e.chiave)
        if s:
            r['stato'], r['stato_da'] = s.stato, f'{s.autore} {s.aggiornato:%d/%m/%Y}'.strip()
            if s.motivo:
                r['stato_motivo'] = s.motivo
            if s.impronta and s.impronta != impronta(e):
                r['stato_da_ricontrollare'] = 'la lettura della carta è cambiata dopo'
        elif e.corretto_a_mano or collegate.get(e.pk):
            r['stato'], r['stato_da'] = "letta sull'immagine", 'verifica o evidenza sulla carta'
        else:
            r['stato'] = 'da guardare'
            for x in doppie.get(e.pk, ()):                     # la stessa carta, fotografata in un altro registro, è già stata guardata
                sx = stati.get(x.chiave)
                if sx and sx.stato in EREDITATI or not sx and (x.corretto_a_mano or collegate.get(x.pk)):
                    r['stato'] = sx.stato if sx else EREDITATI[0]
                    r['stato_da'] = f'copia {nome_pag.get(x.fonte.parte_id)}' + (f' ({sx.autore} {sx.aggiornato:%d/%m/%Y})' if sx else '')
                    if sx and sx.motivo:
                        r['stato_motivo'] = sx.motivo
                    break
        if fogli.get(e.fonte.parte_id):
            r['stesso_foglio'] = [nome_pag[k] for k in fogli[e.fonte.parte_id] if k in nome_pag]
            if doppie.get(e.pk):
                r['copia_di'] = [x.pk for x in doppie[e.pk]]
        u = collegate.get(e.pk, []) + usate.get(e.fonte.parte_id, [])
        u += [(p, n, f'{t} (sulla copia {nome_pag.get(k)})') for k in fogli.get(e.fonte.parte_id, ()) for p, n, t in usate.get(k, [])]
        u += [(p, n, f'{t} (sulla copia {nome_pag.get(x.fonte.parte_id)})') for x in doppie.get(e.pk, ()) for p, n, t in collegate.get(x.pk, [])]
        if u:
            r['pagina_gia_usata'] = [{'persona_id': p, 'persona': n, 'evidenza': t} for p, n, t in dict.fromkeys(u)]


EREDITATI = ("letta sull'immagine", 'non è dei nostri')            # «non leggibile» no: l'altra foto può leggersi meglio


def _ereditati():
    """{stato: {eventi}}: le carte senza uno stato proprio che lo prendono dalla copia dello stesso foglio. Stesse regole di arricchisci."""
    from .fogli_doppi import copie_di
    from .models import Evento, Evidenza, StatoCarta
    _fogli, doppie = copie_di()
    out = defaultdict(set)
    if not doppie:
        return out
    ev = {e.pk: e for e in Evento.objects.filter(pk__in=list(doppie)).only('pk', 'chiave', 'corretto_a_mano')}
    stati = dict(StatoCarta.objects.filter(chiave__in=[e.chiave for e in ev.values()]).values_list('chiave', 'stato'))
    con = set(Evidenza.objects.filter(annullata=False, evento__in=list(doppie)).values_list('evento', flat=True))
    segnata = lambda e: e.corretto_a_mano or e.pk in con
    for pk, altre in doppie.items():
        if ev[pk].chiave in stati or segnata(ev[pk]):
            continue
        for x in altre:
            s = stati.get(x.chiave) or (EREDITATI[0] if segnata(x) else '')
            if s in EREDITATI:
                out[s].add(pk)
                break
    return out


def filtra_stato(qs, stato):
    from django.db.models import Q
    from .models import Evidenza, StatoCarta
    qs = qs.filter(tipo='Allegato')
    altri = StatoCarta.objects.exclude(stato='da guardare').values('chiave')
    segnate = Q(corretto_a_mano=True) | Q(pk__in=Evidenza.objects.filter(annullata=False, evento__isnull=False).values('evento'))
    eredi = _ereditati()
    if stato == 'da guardare':
        return qs.exclude(pk__in=set().union(*eredi.values())).exclude(chiave__in=altri).exclude(segnate & ~Q(chiave__in=StatoCarta.objects.filter(stato='da guardare').values('chiave')))
    giusti = Q(chiave__in=StatoCarta.objects.filter(stato=stato).values('chiave'))
    if stato == "letta sull'immagine":
        giusti |= segnate & ~Q(chiave__in=StatoCarta.objects.values('chiave'))
    return qs.filter(giusti | Q(pk__in=eredi.get(stato, ())))


def stato_da(s):
    """Le forme brevi accettate: letta, non nostra, illeggibile, da guardare."""
    s = re.sub(r'[_’]', lambda m: ' ' if m.group() == '_' else "'", (s or '').strip().lower())
    return {'letta': "letta sull'immagine", 'non nostra': 'non è dei nostri', 'non dei nostri': 'non è dei nostri', 'non e dei nostri': 'non è dei nostri',
            'non leggibile': 'non leggibile', 'illeggibile': 'non leggibile', 'da guardare': 'da guardare'}.get(s, s)


def filtra_luogo(qs, luogo):
    """Allegati con il fatto in un luogo, tollerando le grafie."""
    from .models import Carta
    cerca = [cog_di(x) for x in _luogo_norm(luogo).split() if len(x) > 2]
    tutti = Carta.objects.exclude(luogo_norm='').values_list('luogo_norm', flat=True).distinct().order_by()
    buoni = [l for l in tutti if cerca and all(any(sim(a, cog_di(b)) >= .78 for b in l.split()) for a in cerca)]
    return qs.filter(tipo='Allegato', carta__luogo_norm__in=buoni)


def relazioni_di_chi_firma():
    """Le relazioni degli allegati di chi firma o autentica: escluse dalla ricerca per cognome (si riottengono con firmatari=1)."""
    from django.db.models import Q
    from .models import Relazione
    rx = FIRMA.replace(r'\b', '')
    return (Relazione.objects.filter(evento__tipo='Allegato')
            .filter(Q(ruolo__in=RUOLI_FIRMA) | Q(ruolo__in=('Testimone', 'Altro')) & (Q(persona__nomi='') | Q(persona__testo__iregex=rx) | Q(persona__professione__iregex=rx))))
