"""elParet: estrazione dei morti (atti di morte in prosa) dalla trascrizione migliore di ogni pagina.

Ogni atto comincia con l'intestazione stampata «Dipartimento del Mella … Comune di Sale …», poi
«Il giorno <numero in lettere> <mese> Anno mille ottocento <anno in lettere>». Nel corpo: «… riconosciuto il
Cadavere di NOME COGNOME morta/morto ieri … di anni … di professione … dai Viventi PADRE e di MADRE …» oppure
«… moglie di …». Per ogni atto si ricavano:
- nome e cognome del defunto (senza titoli come «Infante»);
- data della morte: giorno e mese dalla formula, anno dalla formula o dall'intestazione;
- età, come scritta nell'atto;
- genitori (padre e madre), se presenti; altrimenti la moglie, se presente.
Le numerazioni e i mesi in lettere vengono riconosciuti anche con errori di OCR (corrispondenza approssimata).
Le letture incerte restano nel campo «avvisi», come per i battesimi (battesimi.py).
Le righe hanno le stesse chiavi di tabella.righe_indice.
"""
import difflib
import re
from datetime import date

from .tabella import NOME_MESE, info_registro
from .battesimi import _testo_con_spans, _linea_a, _confidenza, _nomi_corti, _pulisci, _mese_intestazione, _mese_precedente

# intestazione stampata dell'atto: «Dipartimento del Mella», tollerando l'OCR
RX_ATTO = re.compile(r'\b[Dd]ipartim\w*\s+(?:(?:del|di|dl)\s+)?[MmNn]\w{2,5}', re.I)
RX_DEFUNTO = re.compile(r"[Cc]adavere\s+(?:d\w*'?\s*)?(?:infant\w*|infan\w*|fanciull\w*|figli\w*)?\s*"
                        r"(?P<def>[^;.]{3,70}?)\s*,?\s*(?=(?:[Mm]orta|[Mm]orto|[Mm]ort\w|[Jj]eri|[Ii]eri|[Qq]uest\w|[Nn]ata|[Nn]ato|"
                        r"[Dd]omicil\w*|di\s+an\w*|di\s+mes\w*|di\s+giorn\w*))")
RX_ETA = re.compile(r"\bdi\s+(?P<eta>(?:anni|mesi|giorni)\s+[\w' ]{2,30}?)(?=\s*(?:,|;|\.|di\s+prof|domicil|stat|figli|moglie|dai\s+|dal+\s|$))",
                    re.I)
RX_GENITORI = re.compile(r"\bd[ai]l*[ie]*\s+(?:ora\s+)?(?:defun\w*\W{0,3}\s*\w*|viv\w*)\s+(?P<padre>[^;]{3,60}?)"
                         r"\s*,?\s+e\s+(?:di\s+)?(?P<madre>[^,;]{3,60}?)"
                         r"\s*(?=,|;|\.|\s+coniug|\s+iugal|\s+Lavor|\s+di\s+prof|\s+di\s+prof)", re.I)
RX_MOGLIE = re.compile(r"\b(?:moglie|sposa|maritat[oa])\s+(?:di|del|dell'|della|del\s+fu)\s+(?P<m>[^,;.]{3,60})", re.I)
PAROLE_TITOLO = {'infante', 'infant', 'infanta', 'infanto', 'fifanto', 'fifante', 'fanto', 'fante', 'fanciullo',
                 'fanciulla', 'figlio', 'figlia', 'fu', 'del', 'della', 'dello', 'di', 'de', 'dei', 'sua', 'suo', 'moglie'}
NUMERI = {'uno': 1, 'due': 2, 'tre': 3, 'quattro': 4, 'cinque': 5, 'sei': 6, 'sette': 7, 'otto': 8, 'nove': 9,
          'dieci': 10, 'undici': 11, 'dodici': 12, 'tredici': 13, 'quattordici': 14, 'quindici': 15,
          'sedici': 16, 'diciassette': 17, 'diciotto': 18, 'diciannove': 19, 'venti': 20, 'ventuno': 21,
          'ventidue': 22, 'ventitre': 23, 'ventitré': 23, 'ventiquattro': 24, 'venticinque': 25, 'ventisei': 26,
          'ventisette': 27, 'ventotto': 28, 'ventinove': 29, 'trenta': 30, 'trentuno': 31, 'trentun': 31}
MESI = {'gennaio': 1, 'febbraio': 2, 'marzo': 3, 'aprile': 4, 'maggio': 5, 'giugno': 6, 'luglio': 7,
        'agosto': 8, 'settembre': 9, 'ottobre': 10, 'novembre': 11, 'dicembre': 12}


def e_morti(nome_registro):
    n = nome_registro.lower()
    return 'morti' in n and 'indice' not in n


def _norm(t):
    return re.sub(r'\s+', ' ', (t or '').lower()).strip()


def _vicino(parola, dizionario):
    """La chiave del dizionario più simile alla parola (per gli errori di OCR), o None."""
    if len(parola) < 4:
        return None
    m = difflib.get_close_matches(parola, list(dizionario), n=1, cutoff=0.72)
    return m[0] if m else None


def _parole(atto):
    return [p.lower() for p in re.findall(r"[A-Za-zÀ-ÿ]+", atto)]


def _giorno(atto):
    """Giorno della morte: il primo numero in lettere subito dopo la parola «giorno» (non l'intestazione)."""
    parole = _parole(atto)[:60]
    for i, p in enumerate(parole):
        if p == 'giorno' or _vicino(p, {'giorno': 0}):
            for q in parole[i + 1:i + 4]:
                k = _vicino(q, NUMERI)
                if k:
                    return NUMERI[k]
            return None
    return None


def _mese(atto):
    """Mese della morte: il primo nome di mese nella formula (con errori di OCR tollerati)."""
    for p in _parole(atto)[:20]:
        k = _vicino(p, MESI)
        if k:
            return MESI[k]
    return None


def _anno(atto):
    """Anno dalla formula «Anno mille ottocento <anno in lettere>»: 800 + numero."""
    parole = _parole(atto)[:40]
    for i, p in enumerate(parole):
        if _vicino(p, {'ottocento': 0}) and i + 1 < len(parole):
            for q in parole[i + 1:i + 3]:
                k = _vicino(q, NUMERI)
                if k:
                    return 1800 + NUMERI[k]
    return None


def _atti_morti(testo):
    """Ogni atto come (inizio, fine) nel testo della pagina: comincia con l'intestazione stampata."""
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
        ms = _mese(atto)
        a = _anno(atto)
        if ms is None or a is None:
            # mese e anno che mancano: dall'intestazione della pagina, poi dalla pagina precedente
            if pag_intest:
                ms = ms or pag_intest[1]
                a = a or pag_intest[2]
            else:
                if not prec_letto:
                    mese_prec, prec_letto = _mese_precedente(part), True
                if mese_prec:
                    ms = ms or mese_prec[1]
                    a = a or mese_prec[2]
                    avvisi.append('mese o anno dalla pagina precedente')
        if ms is None or a is None:
            avvisi.append('data non letta')
        elif g is None:
            avvisi.append('giorno non letto')
        iso = ''
        if g and ms and a:
            try:
                iso = date(a, ms, g).isoformat()
            except ValueError:
                avvisi.append('data impossibile')
        # genitori se presenti, altrimenti la moglie
        padre = madre = coniuge = ''
        mg = RX_GENITORI.search(atto)
        if mg:
            padre = _nomi_corti(_pulisci(mg.group('padre')))
            madre = _nomi_corti(_pulisci(mg.group('madre')))
        else:
            mm = RX_MOGLIE.search(atto)
            if mm:
                coniuge = _nomi_corti(_pulisci(mm.group('m')))
        # un genitore uguale al defunto è una lettura sbagliata: lo scarto e lo segnalo
        if cognome and nomi and padre and _norm(nomi) in _norm(padre) and _norm(cognome) in _norm(padre):
            padre = ''
            avvisi.append('padre incerto')
        if cognome and nomi and madre and _norm(nomi) in _norm(madre) and _norm(cognome) in _norm(madre):
            madre = ''
            avvisi.append('madre incerta')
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
