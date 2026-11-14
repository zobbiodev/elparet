"""elParet: estrazione dei battesimi (atti di nascita in prosa) dalla trascrizione migliore di ogni pagina.

Un atto di battesimo inizia con «NOME figlio/figlia di PADRE e di MADRE». Per ogni atto si ricavano:
- nome del battezzato (le parole prima di «figlio/figlia di») e cognome, preso dal padre (linea paterna);
- padre (nome e cognome) e madre;
- data (giorno, mese, anno), se si riconosce nel testo dell'atto.
Le righe restituite hanno le stesse chiavi di tabella.righe_indice, così passano dallo stesso percorso di
scrittura degli eventi (indice.py). È una prima versione: le letture incerte restano segnalate in «avvisi».
"""
import re

from .tabella import _data, _mese, _y, _x, NOME_MESE

RX_FIGLIO = re.compile(r'\b(?:figli[oa]|fig\.?[oa]?\.?|f\.[oa]\.?)\s*(?:di|del|q\.?m\.?|fu)\b', re.I)
RX_PADRE = re.compile(r'^(?P<padre>[^,;]+?)\s*(?:,|;|\se\s|\sed\s)', re.I)
RX_MADRE = re.compile(r'\b(?:e\s+di|e|ed)\s+(?P<madre>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ.\s]{1,40}?)\s*(?=,|\s(?:Leg|Mog|moglie|nacque|nato|naque|nat)|$)', re.I)


def _pulisci(t):
    t = re.sub(r'\[[^\]]*\]', ' ', t)          # [?] e simili: lettura incerta, tolta dal nome
    t = re.sub(r'[^\w\s\'’àèéìòù-]', ' ', t)
    return re.sub(r'\s+', ' ', t).strip(' -')


def _mese_intestazione(t):
    """Mese e anno dell'intestazione della pagina, anche quando l'anno viene prima («1738 S 16 Aprile»)."""
    m = re.search(r'(1[78]\d\d)\W{0,8}[A-Za-z]{0,3}\W{0,4}(\d{1,2})\W{0,4}([A-Za-zàèéìòù]{3,})', t)
    if m:
        ms = _mese(m.group(3))
        if ms:
            return (int(m.group(2)), ms, int(m.group(1)))
    return _data(t)


def testo_pagina(part, testi):
    """Testo della pagina nell'ordine di lettura (dall'alto in basso, da sinistra a destra)."""
    lines = [l for l in part.lines.all() if (l.baseline or l.mask) and l.pk in testi]
    lines.sort(key=lambda l: (round(_y(l) / 40), _x(l)))
    return ' '.join(testi[l.pk][0].strip() for l in lines if testi[l.pk][0].strip())


def atti(testo):
    """Ogni atto come (testo del battezzato prima di «figlio di», testo dell'atto)."""
    marche = list(RX_FIGLIO.finditer(testo))
    out = []
    for i, m in enumerate(marche):
        fine = marche[i + 1].start() if i + 1 < len(marche) else len(testo)
        inizio_prec = marche[i - 1].end() if i else 0
        # il nome del battezzato sta tra la fine dell'atto precedente e «figlio di»
        prima = testo[max(inizio_prec, m.start() - 120):m.start()]
        nome = re.split(r'[.;:]', prima)[-1] if prima else ''
        out.append((nome, testo[m.start():fine]))
    return out


def righe_battesimi(part, testi):
    """Righe nel formato di tabella.righe_indice, una per atto di battesimo della pagina."""
    from .tabella import info_registro
    info = info_registro(part.document.name)
    testo = testo_pagina(part, testi)
    righe = []
    for n, (nome_txt, atto) in enumerate(atti(testo), 1):
        resto = RX_FIGLIO.sub('', atto, count=1).strip()
        mp = RX_PADRE.match(resto)
        padre_txt = _pulisci(mp.group('padre'))[:60] if mp else _pulisci(resto.split(',')[0])[:60]
        mm = RX_MADRE.search(resto[len(mp.group(0)) - 1:] if mp else resto)
        madre_txt = _pulisci(mm.group('madre'))[:60] if mm else ''
        nome = _pulisci(nome_txt)
        parti_padre = padre_txt.split()
        cognome = parti_padre[-1] if len(parti_padre) >= 2 else ''
        avvisi = []
        if not nome:
            avvisi.append('nome del battezzato non letto')
        if not cognome:
            avvisi.append('cognome del padre non letto')
        if not madre_txt:
            avvisi.append('madre non letta')
        if '[' in atto:
            avvisi.append('lettura incerta')
        dt = _data(atto)
        g = ms = a = None
        if dt:
            g, ms, a = dt
        else:
            # nell'atto il giorno è «nacque il … 15»; mese e anno stanno nell'intestazione della pagina
            mg = re.search(r'nacqu\w*\s+(?:il\s+|li\s+)?(?:g\.?\s*[oa]?\.?\s*)?(\d{1,2})\b', atto, re.I)
            pag = _mese_intestazione(testo)
            if mg and pag:
                g, ms, a = int(mg.group(1)), pag[1], pag[2]
                avvisi.append('data dall\'intestazione')
            else:
                avvisi.append('data non letta')
        iso = ''
        if g and ms and a:
            try:
                from datetime import date as D
                iso = D(a, ms, g).isoformat()
            except ValueError:
                avvisi.append('data impossibile')
        righe.append({
            'tipo': info['tipo'], 'fonte': 'atto', 'comune': info['comune'], 'anni_registro': info['anni'],
            'registro': part.document.name, 'pagina': part.order + 1,
            'cognome': cognome, 'nomi': ' '.join(nome.split()) if nome else '', 'padre': padre_txt,
            'coniuge_cognome': '', 'coniuge_nomi': '', 'data_iso': iso,
            'giorno': g or '', 'mese': NOME_MESE[ms] if ms else '', 'anno': a or '',
            'foglio': '', 'atto': '', 'eta': '', 'nascita_stimata': '', 'professione': '', 'domicilio': '',
            'avvisi': '; '.join(avvisi), 'testo_nome': nome_txt.strip()[-80:], 'testo_data': '',
            'trascrizione': 'testo della pagina', 'madre': madre_txt,
            'id_righe': f'att{n}', 'link': f'/document/{part.document_id}/part/{part.pk}/edit/',
        })
    return righe


def e_battesimi(nome_registro):
    return 'battesim' in nome_registro.lower()
