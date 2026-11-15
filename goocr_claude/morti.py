"""elParet: estrazione dei morti (atti di morte in prosa) dalla trascrizione migliore di ogni pagina.

Un atto di morte inizia con «Il giorno … Anno mille …» e dice: «… il Cadavere dell'… NOME COGNOME morto/a …
di anni/mesi … figlio/a di … e di …» (genitori) oppure «… moglie di …». Per ogni atto si ricavano:
- nome e cognome del defunto (senza titoli come «Infante»);
- data della morte (giorno, mese dalla formula; anno e mese dall'intestazione se manca il giorno);
- età, come scritta nell'atto;
- genitori (padre e madre), se presenti; altrimenti la moglie, se presente.
Le letture incerte restano nel campo «avvisi», come per i battesimi (battesimi.py).
Le righe hanno le stesse chiavi di tabella.righe_indice, così passano da indice.py.
"""
import re

from .tabella import NOME_MESE, info_registro
from .battesimi import _testo_con_spans, _linea_a, _confidenza, _nomi_corti, _pulisci, _mese_intestazione, _mese_precedente

RX_ATTO = re.compile(r'\b[il1]\s?giorno\b', re.I)
RX_DEFUNTO = re.compile(r"cadavere\s+d\w*'?\s*(?:infante|infant|infanta|fanciullo|fanciulla|figlio|figlia|"
                        r"del|della|dello|dell'|di|de|dei)?\s*(?P<def>[^,;.]{3,60}?)\s+"
                        r"(?=(?:morto|morta|nato|nata|domiciliat|figlio|figlia|di\s+anni|di\s+mesi|di\s+giorni|d'anni))",
                        re.I)
RX_ETA = re.compile(r"\bdi\s+(?P<eta>(?:anni|mesi|giorni)\s+[\w' ]{2,30}?)(?=\s*(?:,|;|\.|di\s+prof|domicil|stat|figli|moglie|dai\s+|$))",
                    re.I)
RX_GENITORI = re.compile(r"dal+[aie]*\s+[Vv]iv[eo]nti\s+(?P<padre>[^,;]{3,60}?)\s+e\s+di\s+(?P<madre>[^,;]{3,60}?)"
                         r"\s*(?=,|;|\.|\s+coniug|\s+iugal|\s+Lavor|\s+di\s+prof)", re.I)
RX_MOGLIE = re.compile(r"\b(?:moglie|sposa|maritat[oa])\s+(?:di|del|dell'|della|del\s+fu)\s+(?P<m>[^,;.]{3,60})", re.I)
PAROLE_TITOLO = {'infante', 'infant', 'infanta', 'fifanto', 'fifante', 'infanto', 'fanto', 'fante', 'fanciullo', 'fanciulla', 'figlio', 'figlia', 'fu', 'del', 'della',
                 'dello', 'di', 'de', 'dei', 'sua', 'suo', 'moglie'}
NUMERI = {'uno': 1, 'due': 2, 'tre': 3, 'quattro': 4, 'cinque': 5, 'sei': 6, 'sette': 7, 'otto': 8, 'nove': 9,
          'dieci': 10, 'undici': 11, 'dodici': 12, 'tredici': 13, 'quattordici': 14, 'quindici': 15,
          'sedici': 16, 'diciassette': 17, 'diciotto': 18, 'diciannove': 19, 'venti': 20, 'ventuno': 21,
          'ventidue': 22, 'ventitre': 23, 'ventitré': 23, 'ventiquattro': 24, 'venticinque': 25, 'ventisei': 26,
          'ventisette': 27, 'ventotto': 28, 'ventinove': 29, 'trenta': 30, 'trentuno': 31, 'trentun': 31}


def e_morti(nome_registro):
    n = nome_registro.lower()
    return 'morti' in n and 'indice' not in n


def _giorno(atto):
    """Giorno della morte dalla formula «Il giorno … (numero in lettere) …»."""
    for parola in re.findall(r"[A-Za-zÀ-ÿ]+", atto[:120].lower()):
        if parola in NUMERI:
            return NUMERI[parola]
    return None


def _atti_morti(testo):
    """Ogni atto come (inizio, fine) nel testo della pagina: comincia con «Il giorno»."""
    marche = list(RX_ATTO.finditer(testo))
    return [(m.start(), marche[i + 1].start() if i + 1 < len(marche) else len(testo))
            for i, m in enumerate(marche)]


def _defunto(atto):
    """Nome e cognome del defunto, senza i titoli («Infante», «fu», «figlio di»)."""
    m = RX_DEFUNTO.search(atto)
    if not m:
        return '', ''
    parole = [p for p in _pulisci(m.group('def')).split() if p.lower() not in PAROLE_TITOLO]
    parole = [p for p in parole if re.fullmatch(r"[A-Za-zÀ-ÿ'\-]{3,}", p)]
    if len(parole) < 2:
        return '', ''
    return ' '.join(parole[:-1][:2]), parole[-1]


def righe_morti(part, testi):
    """Righe nel formato di tabella.righe_indice, una per atto di morte della pagina."""
    info = info_registro(part.document.name)
    testo, spans = _testo_con_spans(part, testi)
    pag_intest = _mese_intestazione(testo)
    prec_letto, mese_prec = False, None
    righe = []
    for n, (ini, fine) in enumerate(_atti_morti(testo), 1):
        atto = testo[ini:fine]
        cognome, nomi = _defunto(atto)
        avvisi = []
        if not cognome:
            avvisi.append('nome del defunto non letto')
        eta = ''
        me = RX_ETA.search(atto)
        if me:
            eta = _pulisci(me.group('eta'))[:40]
        else:
            avvisi.append('età non letta')
        g = _giorno(atto)
        ms = a = None
        if pag_intest:
            ms, a = pag_intest[1], pag_intest[2]
        else:
            if not prec_letto:
                mese_prec, prec_letto = _mese_precedente(part), True
            if mese_prec:
                ms, a = mese_prec[1], mese_prec[2]
                avvisi.append('mese e anno dalla pagina precedente')
        if ms is None:
            avvisi.append('data non letta')
        elif g is None:
            avvisi.append('giorno non letto')
        iso = ''
        if g and ms and a:
            try:
                from datetime import date as D
                iso = D(a, ms, g).isoformat()
            except ValueError:
                avvisi.append('data impossibile')
        # genitori (se presenti), altrimenti la moglie
        padre = madre = coniuge = ''
        mg = RX_GENITORI.search(atto)
        if mg:
            padre = _nomi_corti(_pulisci(mg.group('padre')))
            madre = _nomi_corti(_pulisci(mg.group('madre')))
        else:
            mm = RX_MOGLIE.search(atto)
            if mm:
                coniuge = _nomi_corti(_pulisci(mm.group('m')))
        if '[' in atto:
            avvisi.append('lettura incerta')
        c = _confidenza(spans, ini, fine)
        if c is not None and c < 0.6:
            avvisi.append('confidenza bassa (' + f'{c:.2f}'.replace('.', ',') + ')')
        riga_nome = _linea_a(spans, ini)
        righe.append({
            'righe_ids': f'{riga_nome or ""}',
            'tipo': info['tipo'], 'fonte': 'atto', 'comune': info['comune'], 'anni_registro': info['anni'],
            'registro': part.document.name, 'pagina': part.order + 1,
            'cognome': cognome, 'nomi': nomi, 'padre': padre, 'madre': madre, 'eta': eta,
            'coniuge_cognome': '', 'coniuge_nomi': coniuge,
            'data_iso': iso, 'giorno': g or '', 'mese': NOME_MESE[ms] if ms else '', 'anno': a or '',
            'foglio': '', 'atto': '', 'nascita_stimata': '', 'professione': '', 'domicilio': '',
            'avvisi': '; '.join(avvisi), 'testo_nome': atto[:80], 'testo_data': '',
            'trascrizione': 'testo della pagina',
            'id_righe': f'att{n}', 'link': f'/document/{part.document_id}/part/{part.pk}/edit/',
        })
    return righe
