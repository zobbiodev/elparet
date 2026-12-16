"""elParet: estrazione dei battesimi (atti di nascita in prosa) dalla trascrizione migliore di ogni pagina.

Un atto di battesimo inizia con «NOME figlio/figlia di PADRE e di MADRE». Per ogni atto si ricavano:
- nome del battezzato (le parole prima di «figlio/figlia di») e cognome, preso dal padre (linea paterna);
- padre (nome e cognome) e madre;
- data (giorno, mese, anno): dall'atto, dall'intestazione della pagina, o dall'ultima pagina che la riporta.
Le righe restituite hanno le stesse chiavi di tabella.righe_indice, così passano dallo stesso percorso di
scrittura degli eventi (indice.py). Le letture incerte restano segnalate in «avvisi».
"""
import re

from .tabella import _data, _mese, _y, _x, NOME_MESE

RX_FIGLIO = re.compile(r'\b(?:figli[oa]|fig\.?[oa]?\.?|f\.[oa]\.?)\s*(?:di|del|q\.?m\.?|fu)\b', re.I)
RX_PADRE = re.compile(r'^(?P<padre>[^,;]+?)\s*(?:,|;|\se\s|\sed\s)', re.I)
RX_MADRE = re.compile(r'\b(?:e\s+di|e|ed)\s+(?P<madre>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ.\s]{1,40}?)\s*(?=,|\s(?:Leg|Mog|moglie|nacque|nato|naque|nat)|$)', re.I)

# parole che non sono nomi: formule dell'atto, aggettivi, abbreviazioni dei mesi (minuscolo).
# I nomi propri restano: «Gio», «Ant», «Marzo» (cognome) non sono qui.
PAROLE_NON_NOMI = {
    'sua', 'suo', 'moglie', 'nato', 'nata', 'figlia', 'figlio', 'fu', 'fù', 'di', 'del', 'della', 'dello',
    'da', 'me', 'per', 'ad', 'il', 'li', 'la', 'le', 'ed', 'detto', 'detta', 'compare', 'compadre', 'comparre',
    'battezzato', 'battezzata', 'sopradetto', 'sopradetta', 'quondam', 'nacque', 'naque', 'mog', 'leg',
    'nel', 'nei', 'con', 'che', 'xbre', 'adì', 'adi', 'co', 'ca',
}


def _pulisci(t):
    t = re.sub(r'\[[^\]]*\]', ' ', t)          # [?] e simili: lettura incerta, tolta dal nome
    t = re.sub(r'[^\w\s\'’àèéìòù-]', ' ', t)
    return re.sub(r'\s+', ' ', t).strip(' -')


def _parola_ok(p):
    """Una parola che può essere un nome: almeno 3 lettere, nessuna formula dell'atto."""
    return bool(re.fullmatch(r"[A-Za-zÀ-ÿ'\-]{3,}", p)) and p.lower() not in PAROLE_NON_NOMI


def _mese_intestazione(t):
    """Mese e anno dell'intestazione della pagina, anche quando l'anno viene prima («1738 S 16 Aprile»)."""
    m = re.search(r'(1[78]\d\d)\W{0,8}[A-Za-z]{0,3}\W{0,4}(\d{1,2})\W{0,4}([A-Za-zàèéìòù]{3,})', t)
    if m:
        ms = _mese(m.group(3))
        if ms:
            return (int(m.group(2)), ms, int(m.group(1)))
    return _data(t)


def _lettura_gemini(part, testi):
    """Se Gemini ha letto la pagina intera (oracolo_gemini/libera_<pk>_*.json) e nessuna riga è corretta a mano,
    il testo nel SUO ordine di lettura: sulle doppie pagine l'ordine per posizione delle righe mescola le due colonne.
    Restituisce (testo, spans) o None. Le letture senza riga di elParet entrano nel testo, con riga None."""
    import json
    import os
    from django.conf import settings
    if any(nome.startswith('Manuale - ') for _t, nome in testi.values()):
        return None
    cartella = os.path.join(settings.MEDIA_ROOT, 'oracolo_gemini')
    for profilo in ('pro', 'flash'):
        percorso = os.path.join(cartella, f'libera_{part.pk}_{profilo}.json')
        if os.path.exists(percorso):
            break
    else:
        return None
    with open(percorso, encoding='utf-8') as f:
        d = json.load(f)
    riga_di = {i: int(pk) for pk, i in d.get('abbinate', {}).items()}
    parti, spans, pos = [], [], 0
    for i, r in enumerate(d.get('lette') or []):
        t = (r.get('testo') or '').strip()
        if not t:
            continue
        spans.append((pos, pos + len(t), None, riga_di.get(i)))
        parti.append(t)
        pos += len(t) + 1
    return ' '.join(parti), spans


def _testo_con_spans(part, testi):
    """Testo della pagina nell'ordine di lettura, e per ogni riga il suo intervallo nel testo e la confidenza."""
    from core.models import LineTranscription
    gem = _lettura_gemini(part, testi)
    if gem:
        return gem
    lines = [l for l in part.lines.all() if (l.baseline or l.mask) and l.pk in testi]
    lines.sort(key=lambda l: (round(_y(l) / 40), _x(l)))
    nomi = {testi[l.pk][1] for l in lines}
    conf = {(lid, nome): c for lid, nome, c in LineTranscription.objects.filter(
        line__document_part=part, transcription__name__in=nomi).values_list('line_id', 'transcription__name', 'avg_confidence')}
    parti, spans, pos = [], [], 0
    for l in lines:
        t = testi[l.pk][0].strip()
        if not t:
            continue
        spans.append((pos, pos + len(t), conf.get((l.pk, testi[l.pk][1])), l.pk))
        parti.append(t)
        pos += len(t) + 1
    return ' '.join(parti), spans


def _confidenza(spans, a, b):
    """Confidenza media delle righe che toccano l'intervallo [a, b) dell'atto (None se non misurata)."""
    valori = [c for s, e, c, _ in spans if s < b and e > a and c is not None]
    return sum(valori) / len(valori) if valori else None


def _linea_a(spans, pos):
    """Id della riga che contiene la posizione pos del testo (None se la pagina non ha righe)."""
    for s, e, _, pk in spans:
        if s <= pos < e:
            return pk
    return spans[-1][3] if spans and pos >= spans[-1][1] else (spans[0][3] if spans else None)


def testo_pagina(part, testi):
    """Testo della pagina nell'ordine di lettura (dall'alto in basso, da sinistra a destra)."""
    return _testo_con_spans(part, testi)[0]


def _nomi_corti(testo, n=3):
    """Al massimo n parole che possono essere nomi: niente frasi intere e niente formule dentro un nome."""
    return ' '.join([p for p in testo.split() if _parola_ok(p)][:n])


def _ultimi_nomi(prima):
    """Il nome del battezzato: le ultime due parole che possono essere nomi prima di «figlio di».
    Si guarda solo il pezzo dopo l'ultimo segno di punteggiatura o di riga."""
    if not prima:
        return ''
    pezzo = re.split(r'[.;:—\n]', prima)[-1]
    return ' '.join([p for p in pezzo.split() if _parola_ok(p)][-2:])


def atti_pos(testo):
    """Ogni atto come (nome del battezzato, testo dell'atto, inizio, fine) nel testo della pagina."""
    marche = list(RX_FIGLIO.finditer(testo))
    out = []
    for i, m in enumerate(marche):
        fine = marche[i + 1].start() if i + 1 < len(marche) else len(testo)
        inizio_prec = marche[i - 1].end() if i else 0
        # il nome del battezzato sta tra la fine dell'atto precedente e «figlio di»
        prima = testo[max(inizio_prec, m.start() - 120):m.start()]
        out.append((_ultimi_nomi(prima), testo[m.start():fine], m.start(), fine))
    return out


def atti(testo):
    """Ogni atto come (testo del battezzato prima di «figlio di», testo dell'atto)."""
    return [(nome, atto) for nome, atto, _, _ in atti_pos(testo)]


def _padre_di(atto):
    resto = RX_FIGLIO.sub('', atto, count=1).strip()
    mp = RX_PADRE.match(resto)
    return _nomi_corti(_pulisci(mp.group('padre')) if mp else _pulisci(resto.split(',')[0]))


def _norm(t):
    return re.sub(r'\s+', ' ', (t or '').lower()).strip()


def _mese_precedente(part):
    """Mese e anno dell'ultima pagina precedente che li riporta nell'intestazione (il registro è in ordine di data)."""
    from core.models import DocumentPart
    from .tabella import testi_pagina
    for p in DocumentPart.objects.filter(document_id=part.document_id, order__lt=part.order).order_by('-order')[:6]:
        pag = _mese_intestazione(testo_pagina(p, testi_pagina(p)))
        if pag:
            return pag
    return None


def righe_battesimi(part, testi):
    """Righe nel formato di tabella.righe_indice, una per atto di battesimo della pagina."""
    gem = righe_atti_gemini(part)
    if gem is not None:
        return gem
    from core.models import DocumentPart
    from .tabella import info_registro, testi_pagina
    info = info_registro(part.document.name)
    testo, spans = _testo_con_spans(part, testi)
    elenco = atti_pos(testo)
    # atto spezzato fra due pagine: il primo atto di questa pagina può essere già l'ultimo della precedente
    prec = DocumentPart.objects.filter(document_id=part.document_id, order=part.order - 1).first()
    ultimo_prec = None
    if prec:
        a_prec = atti_pos(testo_pagina(prec, testi_pagina(prec)))
        if a_prec:
            ultimo_prec = (a_prec[-1][0], _padre_di(a_prec[-1][1]))
    if ultimo_prec and elenco and ultimo_prec[0] and ultimo_prec[1]:
        nome0, atto0 = elenco[0][0], elenco[0][1]
        if _norm(nome0) == _norm(ultimo_prec[0]) and _norm(_padre_di(atto0)) == _norm(ultimo_prec[1]):
            elenco = elenco[1:]                      # doppione: lo tiene la pagina precedente
    mese_prec = None
    mese_prec_letto = False
    righe = []
    for n, (nome_txt, atto, ini, fine) in enumerate(elenco, 1):
        resto = RX_FIGLIO.sub('', atto, count=1).strip()
        mp = RX_PADRE.match(resto)
        padre_txt = _padre_di(atto)
        mm = RX_MADRE.search(resto[len(mp.group(0)) - 1:] if mp else resto)
        madre_txt = _nomi_corti(_pulisci(mm.group('madre'))) if mm else ''
        nome = _nomi_corti(_pulisci(nome_txt), 2)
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
        c = _confidenza(spans, ini, fine)
        if c is not None and c < 0.6:
            avvisi.append('confidenza bassa (' + f'{c:.2f}'.replace('.', ',') + ')')
        dt = _data(atto)
        g = ms = a = None
        if dt:
            g, ms, a = dt
        else:
            # nell'atto il giorno è «nacque il … 15»; mese e anno stanno nell'intestazione della pagina
            mg = re.search(r'nacqu\w*\s+(?:il\s+|li\s+)?(?:g\.?\s*[oa]?\.?\s*)?(\d{1,2})\b', atto, re.I)
            pag = _mese_intestazione(testo)
            if not pag:
                # intestazione non letta: mese e anno dall'ultima pagina precedente che li riporta
                if not mese_prec_letto:
                    mese_prec, mese_prec_letto = _mese_precedente(part), True
                pag = mese_prec
                origine = 'data dalla pagina precedente'
            else:
                origine = 'data dall\'intestazione'
            if pag:
                ms, a = pag[1], pag[2]
                if mg:
                    g = int(mg.group(1))
                    avvisi.append(origine)
                else:
                    avvisi.append(origine.replace('data', 'mese e anno') + '; giorno non letto')
            else:
                avvisi.append('data non letta')
        iso = ''
        if g and ms and a:
            try:
                from datetime import date as D
                iso = D(a, ms, g).isoformat()
            except ValueError:
                avvisi.append('data impossibile')
        # righe dell'immagine nel commento: la riga del nome (cognome) e la riga della data («nacque il …»)
        riga_nome = _linea_a(spans, ini)
        mg_r = re.search(r'nacqu\w*', atto, re.I)
        riga_data = _linea_a(spans, ini + mg_r.start()) if mg_r else riga_nome
        righe.append({
            'righe_ids': f'{riga_nome or ""},{riga_data or ""}',
            'tipo': info['tipo'], 'fonte': 'atto', 'comune': info['comune'], 'anni_registro': info['anni'],
            'registro': part.document.name, 'pagina': part.order + 1,
            'cognome': cognome, 'nomi': nome, 'padre': padre_txt,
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


def righe_atti_gemini(part):
    """Se Gemini ha estratto gli atti della pagina (oracolo_gemini/atti_<pk>_*.json), le righe nel formato di
    righe_indice, con i ruoli in più (nonni, padrini, levatrice, celebrante) in «altri». Altrimenti None."""
    import json
    import os
    from django.conf import settings
    from .tabella import info_registro
    cartella = os.path.join(settings.MEDIA_ROOT, 'oracolo_gemini')
    for profilo in ('pro', 'flash'):
        percorso = os.path.join(cartella, f'atti_{part.pk}_{profilo}.json')
        if os.path.exists(percorso):
            break
    else:
        return None
    with open(percorso, encoding='utf-8') as f:
        d = json.load(f)
    info = info_registro(part.document.name)
    pulito = lambda x: re.sub(r'\s+', ' ', (x or '')).strip()
    righe = []
    for n, a in enumerate(d.get('atti') or [], 1):
        avvisi = []
        g = ms = an = None
        iso = ''
        m = re.match(r'\s*(\d{1,2})/(\d{1,2})/(\d{4})', a.get('data_battesimo') or '')
        if m:
            g, ms, an = int(m.group(1)), int(m.group(2)), int(m.group(3))
            try:
                from datetime import date as D
                iso = D(an, ms, g).isoformat()
            except ValueError:
                avvisi.append('data impossibile')
        else:
            avvisi.append('data non letta')
        neo = a.get('neonato') or {}
        pad, mad = a.get('padre') or {}, a.get('madre') or {}
        cognome = pulito(a.get('cognome')) or pulito(pad.get('cognome'))
        if a.get('data_nascita'):
            avvisi.append(f"nato il {a['data_nascita']}" + (f" {a['ora_nascita']}" if a.get('ora_nascita') else ''))
        if a.get('luogo'):
            avvisi.append(f"luogo: {pulito(a['luogo'])}")
        if a.get('incerto'):
            avvisi.append(f"incerto: {pulito(a['incerto'])}")
        altri = []
        for chiave, ruolo, sesso in (('nonno_paterno', 'Nonno paterno', 'M'), ('nonno_materno', 'Nonno materno', 'M'),
                                     ('padrino', 'Padrino', 'M'), ('madrina', 'Madrina', 'F'),
                                     ('levatrice', 'Levatrice', 'F'), ('celebrante', 'Celebrante', 'M')):
            x = a.get(chiave) or {}
            nomi = pulito(' '.join(v for v in (x.get('titolo'), x.get('nomi')) if v))
            if nomi or x.get('cognome'):
                altri.append((ruolo, pulito(x.get('cognome')), nomi, sesso))
        ids = a.get('righe_id') or []
        righe.append({
            'righe_ids': ','.join(str(i) for i in ids[:40]),
            'tipo': info['tipo'], 'fonte': 'atto', 'comune': info['comune'], 'anni_registro': info['anni'],
            'registro': part.document.name, 'pagina': part.order + 1,
            'cognome': cognome, 'nomi': pulito(neo.get('nomi')), 'sesso': neo.get('sesso') or '',
            'padre': pulito(pad.get('nomi')), 'padre_cognome': pulito(pad.get('cognome')) or cognome,
            'madre': pulito(mad.get('nomi')), 'madre_cognome': pulito(mad.get('cognome')),
            'coniuge_cognome': '', 'coniuge_nomi': '', 'data_iso': iso,
            'giorno': g or '', 'mese': NOME_MESE[ms] if ms and 1 <= ms <= 12 else '', 'anno': an or '',
            'foglio': '', 'atto': '', 'eta': '', 'nascita_stimata': '', 'professione': '', 'domicilio': '',
            'avvisi': '; '.join(avvisi), 'testo_nome': '', 'testo_data': (a.get('data_battesimo') or '')[:300],
            'trascrizione': f"Gemini {d.get('modello', '')}", 'altri': altri,
            'id_righe': f'att{n}', 'link': f'/document/{part.document_id}/part/{part.pk}/edit/',
        })
    return righe
