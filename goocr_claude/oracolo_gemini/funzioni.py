"""Le quattro funzioni dell'Oracolo temporaneo Gemini.

A correggi_righe: righe di Kraken sotto la soglia di confidenza, con la riga prima e dopo come contesto.
B trascrivi_pagina: pagina intera, righe nell'ordine delle linee di base, salvata in un livello importabile/esportabile da eScriptorium.
C estrai_tabella: estrazione A2A (nati / morti / matrimoni, date GG/MM/AAAA) abbinata alle righe per posizione.
confronta: lo stesso campione di righe validate a mano a Kraken e ai due profili, con il CER.

Uscita di A e B nello stesso formato dell'Oracolo claude-chat ({"oracolo", "righe": {id riga: testo}}), importata da
campagna.importa_globale: i due Oracoli sono intercambiabili."""
import io
import json
import os
import random
from collections import defaultdict

from django.conf import settings
from PIL import Image, ImageDraw, ImageOps

from . import config
from .client import chiama
from .prompt import istruzioni

LIVELLO = 'Oracolo Gemini {profilo}'
CARTELLA = os.path.join(getattr(settings, 'MEDIA_ROOT', '/tmp'), 'oracolo_gemini')


def _parte_immagine(dati, mime):
    from google.genai import types
    return types.Part.from_bytes(data=dati, mime_type=mime)


def _salva_json(nome, dati):
    os.makedirs(CARTELLA, exist_ok=True)
    with open(os.path.join(CARTELLA, nome), 'w', encoding='utf-8') as f:
        json.dump(dati, f, ensure_ascii=False, indent=1)


def _importa(user, righe, modello, profilo):
    """Stesso import dell'Oracolo claude-chat, nel livello «Oracolo Gemini <profilo>»."""
    from ..campagna import importa_globale
    testo = json.dumps({'oracolo': f'gemini-vertex {modello}', 'righe': {str(k): v for k, v in righe.items()}}, ensure_ascii=False)
    salvate, mancanti, _fonte, _scartate = importa_globale(user, testo, livello=LIVELLO.format(profilo=profilo))
    return salvate, mancanti


# ---------------------------------------------------------------- B: pagina intera

SCHEMA_PAGINA = {'type': 'OBJECT', 'required': ['righe'], 'properties': {'righe': {'type': 'ARRAY', 'items': {
    'type': 'OBJECT', 'required': ['n', 'testo'], 'properties': {'n': {'type': 'INTEGER'}, 'testo': {'type': 'STRING'}}}}}}


def _contenuti_pagina(part, solo=None, consegna=''):
    from ..views import _fogli
    fogli, numerate = _fogli(part, solo=solo)
    contenuti = [consegna or (f'Pagina {part.order + 1} del registro «{part.document.name}». Trascrivi ogni riga numerata. '
                              f'Righe da trascrivere: {len(numerate)} (numeri {numerate[0][0]}-{numerate[-1][0]}). '
                              'Rispondi con {"righe": [{"n": numero, "testo": "..."}]}, una voce per ogni numero.'),
                 'Pagina intera (solo contesto, numeri rossi accanto all\'inizio di ogni riga):',
                 _parte_immagine(fogli[0][1], 'image/jpeg')]
    for nome, dati in fogli[1:]:
        contenuti += [f'Righe ritagliate {nome.rsplit("_", 1)[-1][:-4]} (numero a sinistra):', _parte_immagine(dati, 'image/png')]
    return contenuti, numerate


def _controlla(lette, numerate):
    """Avvisi: righe mancanti o in più, e testo ripetuto tra righe vicine (righe unite o sfasate)."""
    attese = {n for n, _ in numerate}
    avvisi = []
    if set(lette) - attese:
        avvisi.append(f'numeri in più: {sorted(set(lette) - attese)[:10]}')
    if attese - set(lette):
        avvisi.append(f'righe mancanti: {sorted(attese - set(lette))[:10]}')
    ordine = sorted(lette)
    for a, b in zip(ordine, ordine[1:]):
        x, y = lette[a], lette[b]
        if len(x) >= 25 and any(x[i:i + 25] in y for i in range(0, len(x) - 24, 5)):
            avvisi.append(f'testo ripetuto tra le righe {a} e {b}')
    return avvisi


def trascrivi_pagina(part, user, profilo='flash', salva=True):
    """B: trascrive la pagina intera. Restituisce {'righe': {line_pk: testo}, 'avvisi': [...], 'salvate': n}."""
    contenuti, numerate = _contenuti_pagina(part)
    dati = chiama('pagina', profilo, contenuti, SCHEMA_PAGINA, istruzioni(), parte=part.pk)
    lette = {}
    for r in dati.get('righe') or []:
        try:
            lette[int(r['n'])] = str(r.get('testo') or '')
        except (KeyError, TypeError, ValueError):
            continue
    avvisi = _controlla(lette, numerate)
    per_n = dict(numerate)
    righe = {per_n[n]: t for n, t in lette.items() if n in per_n}
    salvate = 0
    if salva and righe:
        salvate, _ = _importa(user, righe, config.modello(profilo), profilo)
    _salva_json(f'pagina_{part.pk}_{profilo}.json', {'part': part.pk, 'profilo': profilo, 'avvisi': avvisi,
                                                      'righe': {str(k): v for k, v in righe.items()}})
    return {'righe': righe, 'avvisi': avvisi, 'salvate': salvate, 'attese': len(numerate)}


# ---------------------------------------------------------------- A: correzione delle righe incerte

SCHEMA_CORREZIONE = {'type': 'OBJECT', 'required': ['righe'], 'properties': {'righe': {'type': 'ARRAY', 'items': {
    'type': 'OBJECT', 'required': ['id', 'testo_corretto', 'confidenza_stimata', 'parole_incerte', 'note'], 'properties': {
        'id': {'type': 'INTEGER'}, 'testo_corretto': {'type': 'STRING'},
        'confidenza_stimata': {'type': 'NUMBER', 'minimum': 0, 'maximum': 1},
        'parole_incerte': {'type': 'ARRAY', 'items': {'type': 'STRING'}}, 'note': {'type': 'STRING'}}}}}}


def _immagine_contesto(im, linee, i, bande):
    """Riga i con la precedente e la successiva sopra e sotto, più chiare; la riga da correggere è incorniciata."""
    from ..views import _ritaglio
    pezzi = []
    for j, ruolo in ((i - 1, 'prima'), (i, 'riga'), (i + 1, 'dopo')):
        if 0 <= j < len(linee):
            c = _ritaglio(im, linee[j], bande.get(linee[j].pk))
            if c is not None:
                pezzi.append((ruolo, c if ruolo == 'riga' else c.point(lambda v: 255 - (255 - v) // 2)))
    if not pezzi:
        return None
    w = max(c.width for _, c in pezzi) + 12
    out = Image.new('L', (w, sum(c.height + 12 for _, c in pezzi)), 255)
    d, y = ImageDraw.Draw(out), 0
    for ruolo, c in pezzi:
        out.paste(c, (6, y + 6))
        if ruolo == 'riga':
            d.rectangle((2, y + 2, c.width + 9, y + c.height + 9), outline=0, width=3)
        y += c.height + 12
    buf = io.BytesIO()
    out.save(buf, format='PNG', optimize=True)
    return buf.getvalue()


def righe_incerte(part, soglia=None):
    """Righe della pagina la cui miglior trascrizione Kraken ha confidenza media sotto la soglia: [(line, testo, conf)]."""
    from core.models import LineTranscription
    soglia = config.soglia_confidenza() if soglia is None else soglia
    migliori = {}
    for lt in (LineTranscription.objects.filter(line__document_part=part, transcription__name__startswith='kraken:')
               .exclude(avg_confidence=None).select_related('line')):
        if lt.line_id not in migliori or lt.avg_confidence > migliori[lt.line_id].avg_confidence:
            migliori[lt.line_id] = lt
    return [(lt.line, lt.content, lt.avg_confidence) for lt in migliori.values() if lt.avg_confidence < soglia]


def correggi_righe(part, user, profilo='flash', soglia=None, salva=True):
    """A: corregge le righe incerte della pagina, a lotti (ORACOLO_RIGHE_PER_CHIAMATA). Restituisce l'elenco delle correzioni."""
    from ..views import _bande
    incerte = righe_incerte(part, soglia)
    if not incerte:
        return []
    linee = list(part.lines.all())
    pos = {l.pk: i for i, l in enumerate(linee)}
    bande = _bande(linee)
    with Image.open(part.image.file.name) as im:
        im = ImageOps.exif_transpose(im).convert('L')
        immagini = {l.pk: _immagine_contesto(im, linee, pos[l.pk], bande) for l, _t, _c in incerte}
    passo, esiti = config.righe_per_chiamata(), []
    for k in range(0, len(incerte), passo):
        gruppo = [x for x in incerte[k:k + passo] if immagini.get(x[0].pk)]
        contenuti = ['Correggi la riga incorniciata di ogni immagine (sopra e sotto, più chiare, la riga prima e dopo: solo contesto). '
                     'Per ogni id rispondi con testo_corretto (trascrizione diplomatica della sola riga incorniciata), '
                     'confidenza_stimata da 0 a 1, parole_incerte e note brevi.']
        for line, testo, conf in gruppo:
            contenuti += [f'id {line.pk}: lettura OCR «{testo}» (confidenza {conf:.2f})', _parte_immagine(immagini[line.pk], 'image/png')]
        dati = chiama('correzione', profilo, contenuti, SCHEMA_CORREZIONE, istruzioni(), parte=part.pk)
        validi = {x[0].pk for x in gruppo}
        esiti += [r for r in dati.get('righe') or [] if r.get('id') in validi]
    if salva and esiti:
        _importa(user, {r['id']: r['testo_corretto'] for r in esiti}, config.modello(profilo), profilo)
    _salva_json(f'correzione_{part.pk}_{profilo}.json', esiti)
    return esiti


# ---------------------------------------------------------------- C: estrazione tabellare A2A

TIPOLOGIE = ['nati', 'morti', 'matrimoni']
SCHEMA_TABELLA = {'type': 'OBJECT', 'required': ['atti'], 'properties': {'atti': {'type': 'ARRAY', 'items': {
    'type': 'OBJECT', 'required': ['prima_riga', 'tipologia', 'data'], 'properties': {
        'prima_riga': {'type': 'INTEGER'}, 'ultima_riga': {'type': 'INTEGER'},
        'tipologia': {'type': 'STRING', 'enum': TIPOLOGIE},
        'data': {'type': 'STRING', 'description': 'GG/MM/AAAA, vuota se non scritta'},
        'numero_atto': {'type': 'STRING'}, 'cognome': {'type': 'STRING'}, 'nome': {'type': 'STRING'},
        'padre': {'type': 'STRING'}, 'madre': {'type': 'STRING'}, 'coniuge': {'type': 'STRING'},
        'luogo': {'type': 'STRING'}, 'note': {'type': 'STRING'}}}}}}

CONSEGNA_TABELLA = ('Estrai gli atti della pagina in tabella A2A. Per ogni atto: prima_riga e ultima_riga (numeri delle righe in cui '
                    'è scritto), tipologia (nati, morti o matrimoni: nei registri napoleonici «Nascite», «Morti», «Matrimonj» e '
                    'gli indici; nei registri parrocchiali battesimi = nati), data in GG/MM/AAAA (giorno e mese a due cifre; '
                    'i mesi abbreviati: Febb., Febb°, Febbr., Fbb = febbraio (02), mai settembre: la F corsiva somiglia a un 7, ma «Febb» finisce in bb senza la r; Sett., 7bre = 09; 8bre = 10; 9bre = 11; Xbre, 10bre = 12), numero dell\'atto, cognome e nome della '
                    'persona principale, padre, madre, coniuge (matrimoni), luogo. Nomi e cognomi come scritti (diplomatici).')


def estrai_tabella(part, profilo='flash'):
    """C: atti della pagina; ogni atto è abbinato per posizione alle sue righe (id della prima e dell'ultima)."""
    contenuti, numerate = _contenuti_pagina(part, consegna=CONSEGNA_TABELLA)
    dati = chiama('tabella', profilo, contenuti, SCHEMA_TABELLA, istruzioni(), parte=part.pk)
    per_n = dict(numerate)
    atti = []
    for a in dati.get('atti') or []:
        a['riga_id'] = per_n.get(a.get('prima_riga'))
        a['righe_id'] = [per_n[n] for n in range(a.get('prima_riga') or 0, (a.get('ultima_riga') or a.get('prima_riga') or 0) + 1)
                         if n in per_n]
        atti.append(a)
    _salva_json(f'tabella_{part.pk}_{profilo}.json', atti)
    return atti


# ---------------------------------------------------------------- confronto con il CER

VALIDATE = ('Manuale', 'elParet addestramento')


def cer(rif, ipo):
    """Character Error Rate: distanza di Levenshtein / lunghezza del riferimento."""
    rif, ipo = rif or '', ipo or ''
    if not rif:
        return 0.0 if not ipo else 1.0
    prec = list(range(len(ipo) + 1))
    for i, a in enumerate(rif, 1):
        cur = [i]
        for j, b in enumerate(ipo, 1):
            cur.append(min(prec[j] + 1, cur[j - 1] + 1, prec[j - 1] + (a != b)))
        prec = cur
    return prec[-1] / len(rif)


def campione(pagine=10, seme=7):
    """Campione stratificato di pagine con righe validate a mano: strati = (scrivano, decennio, tipo di registro);
    si sceglie per pagina (split per pagina: tutte le righe validate della pagina, mai righe sparse)."""
    from core.models import LineTranscription
    from ..categorie import categoria_documento
    from ..models import ScrittoreRiga
    vali = defaultdict(dict)
    for lt in (LineTranscription.objects.filter(transcription__name__startswith=VALIDATE[0]) |
               LineTranscription.objects.filter(transcription__name=VALIDATE[1])).exclude(content='').select_related(
            'line__document_part__document'):
        vali[lt.line.document_part][lt.line_id] = lt.content
    scrivano = dict(ScrittoreRiga.objects.filter(line_id__in=[k for v in vali.values() for k in v]).values_list('line_id', 'scrittore_id'))
    strati = defaultdict(list)
    for part, righe in vali.items():
        import re
        anni = re.findall(r'1[6-9]\d\d', part.document.name)
        decennio = int(anni[0]) // 10 * 10 if anni else 0
        mano = next((scrivano[r] for r in righe if r in scrivano), 0)
        strati[(mano, decennio, categoria_documento(part.document)['tipo'])].append(part)
    rnd = random.Random(seme)
    chiavi = sorted(strati, key=str)
    rnd.shuffle(chiavi)
    scelte = []
    while len(scelte) < pagine and any(strati.values()):
        for k in chiavi:
            if strati[k] and len(scelte) < pagine:
                scelte.append(strati[k].pop(rnd.randrange(len(strati[k]))))
    return [(p, vali[p]) for p in scelte]


def confronta(user, pagine=5, profili=('flash', 'pro')):
    """Stesso campione a Kraken (ogni modello già trascritto) e ai profili Gemini; CER medio pesato sui caratteri.
    I profili Gemini leggono solo le righe validate (non salvano nulla)."""
    from core.models import LineTranscription
    tot = defaultdict(lambda: [0.0, 0])   # sistema -> [errori pesati, caratteri]
    dettaglio = []
    for part, vali in campione(pagine):
        for lt in LineTranscription.objects.filter(line_id__in=vali, transcription__name__startswith='kraken:'):
            n = len(vali[lt.line_id])
            tot[lt.transcription.name][0] += cer(vali[lt.line_id], lt.content) * n
            tot[lt.transcription.name][1] += n
        for profilo in profili:
            contenuti, numerate = _contenuti_pagina(part, solo=set(vali))
            dati = chiama('confronto', profilo, contenuti, SCHEMA_PAGINA, istruzioni(), parte=part.pk)
            per_n = dict(numerate)
            lette = {per_n.get(int(r['n'])): str(r.get('testo') or '') for r in dati.get('righe') or [] if str(r.get('n', '')).isdigit()}
            for pk, rif in vali.items():
                tot[f'gemini {profilo}'][0] += cer(rif, lette.get(pk, '')) * len(rif)
                tot[f'gemini {profilo}'][1] += len(rif)
        dettaglio.append({'part': part.pk, 'documento': part.document.name, 'pagina': part.order + 1, 'righe': len(vali)})
    esito = {'pagine': dettaglio, 'cer': {k: round(e / c, 4) for k, (e, c) in tot.items() if c}}
    _salva_json('confronto.json', esito)
    return esito


# ---------------------------------------------------------------- B2: pagina intera libera, con riquadri, abbinata alle righe

LATO_PAGINA = 3600   # px del lato lungo dell'immagine mandata (la scrittura è minuta: si chiede anche la risoluzione massima)
SOGLIA_ABBINAMENTO = 0.35

SCHEMA_LIBERA = {'type': 'OBJECT', 'required': ['righe'], 'properties': {'righe': {'type': 'ARRAY', 'items': {
    'type': 'OBJECT', 'required': ['testo', 'box_2d'], 'properties': {
        'testo': {'type': 'STRING'},
        'box_2d': {'type': 'ARRAY', 'items': {'type': 'INTEGER'},
                   'description': '[ymin, xmin, ymax, xmax] della riga, normalizzati 0-1000 sull\'immagine'}}}}}}

CONSEGNA_LIBERA = ('Trascrivi tutta la pagina (può essere una doppia pagina: prima la colonna o pagina di sinistra, poi quella di destra), '
                   'una voce per ogni riga di scrittura così come la vedi, nell\'ordine di lettura. Per ogni riga dai box_2d, il '
                   'riquadro stretto attorno alla sola riga: [ymin, xmin, ymax, xmax] normalizzati da 0 a 1000. Includi le note a '
                   'margine (nomi, date) come righe a sé, con il loro riquadro. Non trascrivere testo di altre pagine tagliato dal bordo.')


def _riquadri_righe(part):
    """[(line_pk, (x0, y0, x1, y1))] in pixel dell'immagine (mask, o linea di base con un'altezza stimata)."""
    from core.models import Line
    out = []
    for pk, mask, base in Line.objects.filter(document_part=part).order_by('order').values_list('pk', 'mask', 'baseline'):
        pts = mask or base or []
        if not pts:
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        y0 = min(ys) if mask else min(ys) - 60
        out.append((pk, (min(xs), y0, max(xs), max(ys) + (0 if mask else 10))))
    return out


def _sovrapposizione(a, b):
    """Quanto due riquadri sono la stessa riga: sovrapposizione verticale (rispetto al più basso) × orizzontale (rispetto al più stretto)."""
    oy = max(0, min(a[3], b[3]) - max(a[1], b[1])) / max(1, min(a[3] - a[1], b[3] - b[1]))
    ox = max(0, min(a[2], b[2]) - max(a[0], b[0])) / max(1, min(a[2] - a[0], b[2] - b[0]))
    return oy * ox


def abbina(lette, righe, soglia=SOGLIA_ABBINAMENTO):
    """lette: [(testo, box px)], righe: [(line_pk, box px)]. Abbinamento uno a uno, prima le coppie più sovrapposte.
    Restituisce ({line_pk: indice lettura}, letture senza riga [indici])."""
    coppie = sorted(((_sovrapposizione(b, r), i, pk) for i, (_t, b) in enumerate(lette) for pk, r in righe), reverse=True)
    usate_l, usate_r, abb = set(), set(), {}
    for s, i, pk in coppie:
        if s < soglia:
            break
        if i in usate_l or pk in usate_r:
            continue
        abb[pk] = i
        usate_l.add(i)
        usate_r.add(pk)
    return abb, [i for i in range(len(lette)) if i not in usate_l]


def trascrivi_pagina_libera(part, user, profilo='flash', salva=True):
    """B2: Gemini legge la pagina intera senza le nostre strisce, con un riquadro per riga; ogni riquadro va alla riga di
    elParet che si sovrappone di più. Salva nel livello «Oracolo Gemini <profilo> pagina»; le letture senza riga restano nel JSON."""
    from google.genai import types
    jpeg, W, H = immagine_pagina(part)
    immagine = types.Part(inline_data=types.Blob(data=jpeg, mime_type='image/jpeg'),
                          media_resolution=types.PartMediaResolution(level='MEDIA_RESOLUTION_ULTRA_HIGH'))
    contenuti = [consegna_libera(part), immagine]
    dati = chiama('pagina_libera', profilo, contenuti, SCHEMA_LIBERA, istruzioni(), parte=part.pk)
    return elabora_libera(part, user, profilo, dati, W, H, salva=salva)


def immagine_pagina(part):
    """(JPEG del lato lungo LATO_PAGINA, larghezza e altezza originali)."""
    with Image.open(part.image.path) as im:
        im = ImageOps.exif_transpose(im).convert('RGB')
        W, H = im.size
        scala = min(1.0, LATO_PAGINA / max(W, H))
        piccola = im.resize((int(W * scala), int(H * scala)), Image.LANCZOS) if scala < 1 else im
        buf = io.BytesIO()
        piccola.save(buf, format='JPEG', quality=88)
    return buf.getvalue(), W, H


def consegna_libera(part):
    return f'Pagina {part.order + 1} del registro «{part.document.name}». ' + CONSEGNA_LIBERA


def elabora_libera(part, user, profilo, dati, W, H, salva=True):
    """Dalla risposta di Gemini (dict con «righe») ai riquadri abbinati, al livello e al JSON libera_<pk>_<profilo>.json."""
    lette = []   # anche le righe senza riquadro valido: il testo non si perde, solo non si abbina
    for r in dati.get('righe') or []:
        b = r.get('box_2d') or []
        if len(b) == 4:
            y0, x0, y1, x1 = b
            lette.append((str(r.get('testo') or ''), (x0 / 1000 * W, y0 / 1000 * H, x1 / 1000 * W, y1 / 1000 * H)))
        else:
            lette.append((str(r.get('testo') or ''), None))
    righe = _riquadri_righe(part)
    con_box = [(i, l) for i, l in enumerate(lette) if l[1]]
    abb_c, _s = abbina([l for _i, l in con_box], righe)
    abb = {pk: con_box[j][0] for pk, j in abb_c.items()}
    senza = [i for i in range(len(lette)) if i not in set(abb.values())]
    testi = {pk: lette[i][0] for pk, i in abb.items()}
    salvate = 0
    if salva and testi:
        from ..campagna import importa_globale
        testo = json.dumps({'oracolo': f'gemini-vertex {config.modello(profilo)} pagina intera',
                            'righe': {str(k): v for k, v in testi.items()}}, ensure_ascii=False)
        salvate = importa_globale(user, testo, livello=LIVELLO.format(profilo=profilo) + ' pagina')[0]
    esito = {'part': part.pk, 'profilo': profilo, 'larghezza': W, 'altezza': H,
             'modello': config.modello(profilo), 'risposta': dati,
             'lette': [{'testo': t, 'box': [round(v) for v in b] if b else None} for t, b in lette],
             'abbinate': {str(pk): i for pk, i in abb.items()}, 'senza_riga': senza,
             'righe_senza_lettura': [pk for pk, _b in righe if pk not in abb]}
    _salva_json(f'libera_{part.pk}_{profilo}.json', esito)
    return {'salvate': salvate, 'lette': len(lette), 'righe': len(righe), 'senza_riga': len(senza),
            'righe_vuote': len(esito['righe_senza_lettura'])}


# ---------------------------------------------------------------- C2: atti di battesimo dal testo già letto (senza immagine)

_P = lambda descr='': {'type': 'OBJECT', 'description': descr, 'properties': {
    'nomi': {'type': 'STRING'}, 'cognome': {'type': 'STRING'}}}

SCHEMA_ATTI = {'type': 'OBJECT', 'required': ['atti'], 'properties': {'atti': {'type': 'ARRAY', 'items': {
    'type': 'OBJECT', 'required': ['prima_riga', 'ultima_riga', 'data_battesimo', 'neonato'], 'properties': {
        'prima_riga': {'type': 'INTEGER'}, 'ultima_riga': {'type': 'INTEGER'},
        'data_battesimo': {'type': 'STRING', 'description': 'GG/MM/AAAA; «d.o»/«detto» = stesso mese o anno dell\'atto precedente'},
        'data_nascita': {'type': 'STRING', 'description': 'GG/MM/AAAA se ricavabile («nato ieri», «questa notte», «il 3 d.o»)'},
        'ora_nascita': {'type': 'STRING'},
        'neonato': {'type': 'OBJECT', 'properties': {'nomi': {'type': 'STRING'}, 'sesso': {'type': 'STRING', 'description': 'M o F, vuoto se non ricavabile'}}},
        'cognome': {'type': 'STRING', 'description': 'cognome della famiglia (del padre), come scritto'},
        'padre': _P(), 'nonno_paterno': _P('padre del padre: «qm», «q.m», «del fu», «di»'), 'madre': _P(),
        'nonno_materno': _P(), 'padrino': _P('compadre, compare'), 'madrina': _P('commadre'),
        'levatrice': _P(), 'celebrante': {'type': 'OBJECT', 'properties': {
            'nomi': {'type': 'STRING'}, 'cognome': {'type': 'STRING'}, 'titolo': {'type': 'STRING'}}},
        'luogo': {'type': 'STRING', 'description': 'contrada o frazione se scritta'},
        'incerto': {'type': 'STRING', 'description': 'cosa è dubbio o illeggibile, vuoto se nulla'}}}}}}

CONSEGNA_ATTI = (
    'Qui sotto c\'è la trascrizione diplomatica (già fatta) di una pagina di un registro di battesimi del Settecento, '
    'riga per riga e numerata, più come contesto la pagina precedente e l\'inizio della successiva. Estrai SOLO gli atti '
    'della pagina corrente. Un atto cominciato nella pagina precedente appartiene a quella: non estrarlo. Un atto che '
    'comincia in fondo alla pagina corrente e continua nella successiva va estratto, completato con le righe della successiva.\n'
    'Regole: date in GG/MM/AAAA; «d.o», «detto», «sud.o» nelle date = stesso mese/anno dell\'atto precedente (anche della '
    'pagina precedente); mesi abbreviati: Febb., Febb°, Febbr., Fbb = febbraio (02), mai settembre: la F corsiva somiglia a un 7, ma «Febb» finisce in bb senza la r; Sett., 7bre = 09; 8bre = 10; 9bre = 11; Xbre, 10bre = 12. Nomi e cognomi con la grafia del documento, senza correggerla né '
    'modernizzarla («Cattarina» resta Cattarina, «Giuglia» resta Giuglia, «Gioseffo» resta Gioseffo); sciogli solo le '
    'abbreviazioni (Gio.=Giovanni, Batta=Battista, Ant.o=Antonio, Fran.co=Francesco, Bar.tto=Bartolomeo, Catta=Cattarina, '
    'Dom.ca=Domenica), con la grafia dell\'epoca. Se il giorno è illeggibile lascia il giorno vuoto («/06/1756»): non '
    'ricavarlo dagli atti vicini. «qm», «q.m», «quondam», «del fu» = padre defunto: va in nonno_paterno (o '
    'nonno_materno se riferito alla madre). «S. L.» / «sua legittima moglie» non è un cognome. La madre spesso non ha '
    'cognome: lascialo vuoto. Il celebrante è chi battezza («da me Arcip.te», «dal Rev. Curato D. …»). Non inventare: '
    'ciò che non c\'è resta vuoto; ciò che è dubbio va in «incerto».')


def _lettura(part_pk, profilo='flash'):
    percorso = os.path.join(CARTELLA, f'libera_{part_pk}_{profilo}.json')
    if not os.path.exists(percorso):
        return None
    with open(percorso, encoding='utf-8') as f:
        return json.load(f)


def estrai_atti(part, profilo='flash', pensiero='LOW'):
    """C2: gli atti di battesimo della pagina, dal testo letto da Gemini (nessuna immagine). Salva atti_<pk>_<profilo>.json;
    gli eventi dell'archivio li scrive il motore di indicizzazione (battesimi.righe_battesimi legge questo file)."""
    from core.models import DocumentPart
    d = _lettura(part.pk, profilo)
    if not d:
        raise ValueError(f'la pagina {part.pk} non è ancora stata letta da Gemini a pagina intera')
    righe = [r['testo'] for r in d['lette']]

    def testo_di(p):
        x = _lettura(p.pk, profilo) if p else None
        return '\n'.join(r['testo'] for r in x['lette']) if x else ''
    prec = DocumentPart.objects.filter(document_id=part.document_id, order=part.order - 1).first()
    succ = DocumentPart.objects.filter(document_id=part.document_id, order=part.order + 1).first()
    t_succ = testo_di(succ).split('\n')[:10]
    contenuti = [f'Registro «{part.document.name}», pagina {part.order + 1}.\n' + CONSEGNA_ATTI +
                 '\n\n=== PAGINA PRECEDENTE (solo contesto) ===\n' + (testo_di(prec) or '(nessuna)') +
                 '\n\n=== PAGINA CORRENTE ===\n' + '\n'.join(f'{i}: {t}' for i, t in enumerate(righe, 1)) +
                 '\n\n=== INIZIO DELLA PAGINA SUCCESSIVA (solo contesto) ===\n' + ('\n'.join(t_succ) or '(nessuna)')]
    sistema = ('Sei un archivista esperto di registri parrocchiali lombardi del Settecento (Sale Marasino e Lago d\'Iseo). '
               'Estrai dati da trascrizioni già fatte; rispondi solo con il JSON richiesto.')
    dati = chiama('atti', profilo, contenuti, SCHEMA_ATTI, sistema, parte=part.pk, pensiero=pensiero)
    riga_di = {i: int(pk) for pk, i in d.get('abbinate', {}).items()}
    atti = []
    for a in dati.get('atti') or []:
        p, u = a.get('prima_riga') or 0, a.get('ultima_riga') or a.get('prima_riga') or 0
        a['righe_id'] = [riga_di[i - 1] for i in range(p, u + 1) if (i - 1) in riga_di]
        atti.append(a)
    _salva_json(f'atti_{part.pk}_{profilo}.json', {'part': part.pk, 'profilo': profilo, 'modello': config.modello(profilo),
                                                    'atti': atti})
    return atti
