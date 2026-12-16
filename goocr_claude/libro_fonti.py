"""elParet: l'apparato critico dei libri di famiglia. Tutto si calcola dai dati già presenti, senza scrivere nulla nell'albero:
grado di prova dei legami genitori-figlio, disaccordi fra atto e albero, base delle date stimate, numeri Ahnentafel,
citazione estesa dei registri, copertura delle fonti per comune, testo introduttivo (quaderno, collezione «libri_intro»)."""
import datetime
import re

PROPRI = {'Neonato': 'N', 'Defunto': 'D', 'Sposo': 'M', 'Sposa': 'M'}
NOME_TIPO = {'N': 'nascita', 'M': 'matrimonio', 'D': 'morte'}
GENITORI = {'Neonato': {'Padre': 'il padre', 'Madre': 'la madre'}, 'Defunto': {'Padre': 'il padre', 'Madre': 'la madre'},
            'Sposo': {'Padre dello sposo': 'il padre', 'Madre dello sposo': 'la madre'},
            'Sposa': {'Padre della sposa': 'il padre', 'Madre della sposa': 'la madre'}}

# ---------------------------------------------------------------- età e date
_U = {'un': 1, 'uno': 1, 'una': 1, 'due': 2, 'tre': 3, 'quattro': 4, 'cinque': 5, 'sei': 6, 'sette': 7, 'otto': 8, 'nove': 9,
      'dieci': 10, 'undici': 11, 'dodici': 12, 'tredici': 13, 'quattordici': 14, 'quindici': 15, 'sedici': 16, 'diciassette': 17,
      'dicisette': 17, 'diciotto': 18, 'diciannove': 19, 'dicianove': 19}
_D = {'vent': 20, 'vint': 20, 'trent': 30, 'quarant': 40, 'cinquant': 50, 'sessant': 60, 'settant': 70, 'ottant': 80, 'novant': 90}


def anni_di(testo):
    """Gli anni d'età scritti in un atto, in cifre o in lettere («d'anni vintiotto circa», «anni settantaquattro»); None se
    non si legge, o se l'età è in mesi o giorni."""
    t = (testo or '').lower()
    if re.search(r'\b(mes[ie]|giorn[io]|or[ae]|settiman[ae])\b', t) and not re.search(r'\bann[io]\b', t):
        return None
    m = re.search(r'\d{1,3}', t)
    if m:
        return int(m.group()) if int(m.group()) <= 110 else None
    for p in re.findall(r'[a-zà-ù]+', t):
        if p in _U:
            return _U[p]
        for k, v in _D.items():
            if p.startswith(k):
                r = re.sub(r'^[aeiou]', '', p[len(k):]) if p[len(k):len(k) + 1] in ('a', 'i') else p[len(k):]
                if not r:
                    return v
                r = {'tré': 'tre'}.get(r, r)
                if r in _U and _U[r] < 10:
                    return v + _U[r]
    return None


def data_evento(e):
    """(data, certa): certa se l'atto dice la data del fatto; altrimenti è quella di registrazione o del battesimo."""
    m = re.search(r'(?:evento|nascita|morte|nato|nata)\s+(\d{1,2})/(\d{1,2})/(\d{4})', e.data_testo or '')
    corr = max((v for v in e.verifiche.all() if 'data' in (v.campi or {}) or 'data_testo' in (v.campi or {})), key=lambda v: v.pk, default=None)
    if corr and e.data and 'data' in corr.campi:           # corretta sull'immagine: vale più del testo della prima lettura. Nei
        return e.data, bool(m)                             # battesimi (testo senza la data del fatto) resta la data del battesimo
    if m:
        try:
            return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1))), True
        except ValueError:
            pass
    return e.data, False


def _gg(d):
    return d.strftime('%d/%m/%Y')


def disaccordo(tipo, albero, e):
    """La nota se l'atto proprio contraddice la data dell'albero; '' se va d'accordo. La data di registrazione o di battesimo può
    venire qualche giorno dopo il fatto: fino a 30 giorni (nascita) o 7 (morte) non è un disaccordo."""
    d, certa = data_evento(e)
    if not d or not albero or d == albero:
        return ''
    scarto = (d - albero).days
    if not certa and 0 < scarto <= (30 if tipo == 'N' else 7):
        return ''
    return (f'{NOME_TIPO[tipo]}: nell\'albero {_gg(albero)}, ' +
            (f'nell\'atto {cita(e)} si legge {_gg(d)}' if certa else f'ma l\'atto {cita(e)} risulta del {_gg(d)}'))


def voce_indice(e):
    """Vero se l'evento viene da un indice. Non basta origine «Indice»: i battesimi della parrocchia hanno quell'origine (letti da
    un elenco) ma sono il registro originale."""
    f = e.fonte
    if 'parrocchia' in (f.archivio or f.registro or '').lower():
        return 'indice' in (f.registro or '').lower()
    return e.origine == 'Indice'


def cita(e):
    f = e.fonte
    return ' '.join(x for x in (f.comune, str(e.anno or ''), f'p. {f.pagina}' if f.pagina else '', f'n. {e.numero_atto}' if e.numero_atto else '') if x)


# ---------------------------------------------------------------- calcolo per tutte le persone
def apparato(per_pk):
    """Dalle evidenze: {'note': {chiave: [testi]}, 'legami': {(famiglia_pk, figlio_pk): (grado, nota)}, 'atti': {chiavi con un atto}}."""
    from .models import Evidenza, Famiglia, FiglioFamiglia, Ipotesi
    per_evento, note, con_atti = {}, {}, set()
    q = (Evidenza.objects.filter(annullata=False, tipo='atto', evento__isnull=False)
         .select_related('persona', 'persona_atto', 'evento__fonte').prefetch_related('evento__verifiche').order_by('evento__anno', 'pk'))
    stime, visti = {}, set()
    for e in q:
        x = per_pk.get(e.persona_id)
        if not x:
            continue
        con_atti.add(x)
        if e.certezza == 'ipotesi':
            continue
        a, ev = e.persona, e.evento
        if e.certezza == 'documentato':
            per_evento.setdefault(ev.pk, []).append((e.persona_id, e.ruolo))
        t = PROPRI.get(e.ruolo)
        if t in ('N', 'D') and not voce_indice(ev):
            n = disaccordo(t, a.nascita_data if t == 'N' else a.morte_data, ev)
            if n and (x, n) not in visti:
                visti.add((x, n))
                note.setdefault(x, []).append(('conflitto', n))
        if re.match(r'\s*(ABT|EST|CAL|c\.|circa)', a.nascita or '', re.I) and a.nascita_anno and ev.anno and e.persona_atto:
            eta = anni_di(e.persona_atto.eta)
            if eta and abs(ev.anno - eta - a.nascita_anno) <= 1:
                peso = (abs(ev.anno - eta - a.nascita_anno), t != 'D', t != 'M')
                if x not in stime or peso < stime[x][0]:
                    stime[x] = (peso, f'nascita stimata c. {a.nascita_anno}: {eta} anni nell\'atto di {(ev.tipo or "").lower()} {cita(ev)}'
                                + (f' (come {e.ruolo.lower()})' if not t else ''))
    for x, (_, testo) in stime.items():
        note.setdefault(x, []).append(('stima', testo))
    # i ragionamenti scritti (aperti o confermati) non ancora rivisti per la sezione «Ipotesi»; le annotazioni tecniche sui doppioni non sono per il lettore
    for p, testo, motivo, fonti, stato in (Ipotesi.objects.filter(nel_libro__isnull=True).exclude(stato='smentita').exclude(testo__istartswith='doppione').order_by('pk')
                                           .values_list('albero_id', 'testo', 'motivo', 'fonti', 'stato')):
        if p in per_pk:
            f = '; '.join(str(x) for x in fonti if x) if isinstance(fonti, list) else str(fonti or '')
            note.setdefault(per_pk[p], []).append(('ragionamento', testo.strip().rstrip('.') + '. ' + (motivo.strip().rstrip('.') + '. ' if motivo.strip() else '')
                                                   + (f'Fonti: {f}. ' if f else '') + ('Confermato.' if stato == 'confermata' else 'Da confermare.'),
                                                   int(bool(viventi_citati(f'{testo} {motivo} {f}')))))
    for e in Evidenza.objects.filter(annullata=False, etichetta='rec', url__contains='/goocr/claude/pagina/').values_list('persona_id', flat=True):
        if e in per_pk:
            con_atti.add(per_pk[e])
    genitori = {pk: (a, b) for pk, a, b in Famiglia.objects.values_list('pk', 'partner1_id', 'partner2_id')}
    # un atto che nomina figlio e genitore, con le due identità documentate: il legame è scritto
    scritti = {}
    for ev, L in per_evento.items():
        for figlio, rf in L:
            for gen, rg in L:
                if rg in GENITORI.get(rf, {}):
                    scritti.setdefault((figlio, gen), (ev, GENITORI[rf][rg]))
    legami = {}
    for fam, figlio, cert, nota in FiglioFamiglia.objects.values_list('famiglia_id', 'figlio_id', 'certezza', 'nota'):
        if cert:
            legami[(fam, figlio)] = (cert, nota)
            continue
        chi = [scritti[(figlio, g)][1] for g in genitori.get(fam, ()) if (figlio, g) in scritti]
        if chi:
            legami[(fam, figlio)] = ('documentato', 'un atto nomina ' + ' e '.join(chi))
    return {'note': note, 'legami': legami, 'atti': con_atti}


def viventi_citati(testo, tranne=()):
    """I viventi dell'albero nominati per nome e cognome in un testo libero (per «nascondi viventi»). Lavora sui dati di libri.py già caricati."""
    from .libri import I, living
    t = ' ' + ' '.join(re.findall(r"[\w']+", (testo or '').lower())) + ' '
    out = {}
    for k, p in I.items():
        cog = ' '.join(re.findall(r"[\w']+", (p.get('sur') or '').lower()))
        if not cog or f' {cog} ' not in t or not living(p):
            continue
        nomi = (p.get('given') or '').lower().split()
        for n in {nomi[0], ' '.join(nomi)} if nomi else ():
            if f'{n} {cog}' not in tranne and (f' {n} {cog} ' in t or f' {cog} {n} ' in t):
                out[k] = f'{p["given"]} {p["sur"]}'
    return out


def ipotesi_nei_libri(libri):
    """{sid: [ipotesi]}: ogni ipotesi scelta per il libro va in tutti i libri dove c'è una delle sue persone, coniugi compresi.
    I codici di famiglia vengono dalle tavole, mai scritti a mano. «viv»: coinvolge o nomina un vivente."""
    from .libri import I, by, chiave, full, living
    from .models import Ipotesi
    dove = {}                                              # persona -> {sid: codice della famiglia ('' = non collegata)}
    for sid, b in libri.items():
        def metti(p, c):
            if p and p.get('id'):
                dove.setdefault(p['id'], {}).setdefault(sid, c)
        for t in b['tables']:                              # prima i capifamiglia: la loro famiglia vale più di quella dove sono figli
            metti(t['h'], t['c'])
        for t in b['tables']:
            for f in t['fam']:
                metti(f.get('w'), t['c'])
                for k in f['ch']:
                    metti(k, k.get('t') or t['c'])
                    for s in k.get('sp', []):
                        metti(s, k.get('t') or t['c'])
        for p in b['isolati']:
            metti(p, '')
    out = {}
    forza = {'forte': 0, 'media': 1, '': 2, 'debole': 3}
    q = Ipotesi.objects.filter(nel_libro=True).select_related('albero').prefetch_related('altre')
    for x in sorted(q, key=lambda x: (x.ordine or 9999, forza.get(x.forza, 2), x.pk)):
        chi = [x.albero] + [a for a in sorted(x.altre.all(), key=lambda a: a.pk) if a.pk != x.albero_id]
        ks = [k for k in (chiave(a) for a in chi) if k in I]
        fonti = [str(f) for f in (x.fonti if isinstance(x.fonti, list) else [x.fonti]) if f]
        morti = {f'{n} {(I[k].get("sur") or "").lower()}' for k in ks if not living(I[k])
                 for g in [(I[k].get('given') or '').lower().split()] if g for n in (g[0], ' '.join(g))}
        viv = {k: full(k) for k in ks if living(I[k])} | viventi_citati(' '.join([x.testo, x.motivo, x.contro, x.decide] + fonti), morti)
        for sid in {s for k in ks for s in dove.get(k, {})}:
            persone = []
            for k in ks:
                qui = dove.get(k, {})
                altro = next((s for s in qui if s != sid), None) if sid not in qui else None
                persone.append({'k': k, 'n': full(k), 'y': by(I[k]), 'c': qui.get(sid, ''),
                                'lib': f'libro {libri[altro]["cognome"]}' + (f', {qui[altro]}' if qui[altro] else '') if altro else ''})
            out.setdefault(sid, []).append({'id': x.pk, 'testo': x.testo.strip(), 'motivo': x.motivo.strip(), 'contro': x.contro.strip(),
                                            'decide': x.decide.strip(), 'forza': x.forza, 'stato': x.stato, 'fonti': fonti, 'persone': persone,
                                            **({'v': 1, 'viventi': [{'id': k, 'nome': n} for k, n in viv.items()]} if viv else {})})
    return out


def ahnentafel(radice, I, F):
    """{persona: numero più basso}: la radice è 1, il padre di n è 2n, la madre 2n+1."""
    out, coda = {}, [(radice, 1)] if radice in I else []
    while coda:
        i, n = coda.pop(0)
        if i in out or n.bit_length() > 40:
            continue
        out[i] = n
        for k, s in (('h', 0), ('w', 1)):
            g = next((F[f][k] for f in I[i]['famc'] if F.get(f, {}).get(k)), None)
            if g:
                coda.append((g, 2 * n + s))
    return out


# ---------------------------------------------------------------- appendici
def _anni_compatti(anni):
    out, s = [], sorted(anni)
    while s:
        a = b = s.pop(0)
        while s and s[0] == b + 1:
            b = s.pop(0)
        out.append(str(a) if a == b else f'{a}-{b}')
    return ', '.join(out)


def _forma(t):
    """Indice, allegati, supplemento o parte: distinguono i registri dello stesso comune, tipo e anno."""
    t = (t or '').lower()
    return tuple(bool(re.search(x, t)) for x in (r'indic', r'allegat', r'suppl', r'pubblicaz', r'nati\W+matrimoni\W+morti')) + tuple(re.findall(r'parte\s*(\w+)', t))


def _dal_catalogo(meta, comune, n_pagine):
    """Segnatura e link per i registri caricati prima che si salvassero: solo se il catalogo ne ha UNO con lo stesso comune,
    tipo e anni (o uno solo anche con lo stesso numero di pagine)."""
    from .antenati_catalogo import PORTALE, _parole_luogo, tipo_da_testo
    from .models import RegistroAntenati
    tipo = tipo_da_testo(meta.get('Tipo') or '')
    m = re.match(r'(\d{4})(?:\s*-\s*(\d{4}))?$', (meta.get('Anni') or '').strip())
    luogo = _parole_luogo(comune)
    if not (tipo and m and luogo) or 'parrocchia' in (meta.get('Archivio') or '').lower():
        return None
    da, a = int(m.group(1)), int(m.group(2) or m.group(1))
    forma = _forma(meta['Tipo'])
    c = [r for r in RegistroAntenati.objects.filter(tipo=tipo, anno_da=da) if (r.anno_a or r.anno_da) == a and _forma(r.titolo) == forma]
    esatti = [r for r in c if _parole_luogo(r.localita) == luogo]
    if not esatti:                                        # «Nave» per «Nave e Cortine»: solo se il posto possibile è uno
        esatti = [r for r in c if luogo < _parole_luogo(r.localita)]
        if len({r.localita for r in esatti}) > 1:
            return None
    c = esatti
    if len(c) > 1:
        c = [r for r in c if r.tot_pagine and r.tot_pagine == n_pagine]
    return {'segnatura': c[0].segnatura, 'link': f'{PORTALE}/ark:/12657/{c[0].ark}'} if len(c) == 1 else None


def registri_citati(user, atti, pagine=()):
    """Citazione estesa dei registri usati. atti = gli id degli eventi citati; pagine = gli id delle pagine citate senza atto."""
    from core.models import DocumentPart
    from .api import _documenti
    from .indice import _metadati
    from .models import Evento
    usati = {}
    for e in Evento.objects.filter(pk__in=atti).select_related('fonte'):
        if e.fonte.documento_id:
            usati.setdefault(e.fonte.documento_id, set()).add((e.fonte.pagina or 0, e.numero_atto or 0))
    for doc, ordine in DocumentPart.objects.filter(pk__in=pagine).values_list('document_id', 'order'):
        usati.setdefault(doc, set()).add((ordine + 1, 0))
    out, comuni = [], set()
    for d in _documenti(user).filter(pk__in=usati).select_related('project'):
        m = _metadati(d)
        comune = m.get('Comune') or (d.project.name if d.project else '')
        comuni.add(d.project_id)
        anno = re.search(r'\d{4}', m.get('Anni') or '')
        fondo = m.get('Fondo') or ''
        if anno and int(anno.group()) > 1815 and 'napoleonico' in fondo.lower():
            fondo = 'Stato civile'                       # metadato d'importazione sbagliato: il fondo napoleonico finisce nel 1815
        segn, link, catalogo = m.get('Segnatura') or '', m.get('Link Antenati') or '', False
        if not link:
            c = _dal_catalogo(m, comune, d.parts.count())
            if c:
                segn, link, catalogo = segn or c['segnatura'], c['link'], True
        voci = sorted(usati[d.pk])
        out.append({'doc': d.pk, 'archivio': m.get('Archivio') or '', 'fondo': fondo, 'comune': comune, 'tipo': m.get('Tipo') or '',
                    'anni': m.get('Anni') or '', 'segnatura': segn, 'link': link, 'catalogo': catalogo, 'fonte': m.get('Fonte') or '',
                    'nome': d.name, 'acquisito': d.created_at.strftime('%d/%m/%Y'), 'anno': int(anno.group()) if anno else 9999,
                    'voci': [f'p. {p}' + (f' n. {n}' if n else '') if p else f'n. {n}' if n else '' for p, n in voci]})
    out.sort(key=lambda r: (r['comune'], r['anno'], r['tipo']))
    return out, comuni


def copertura(user, comuni):
    """Per ogni comune dei registri citati: tipi, anni presenti in elParet, anni mancanti nel mezzo, registri letti."""
    from .api import _catalogo
    per = {}
    for r in _catalogo(user):
        if r['comune_id'] in comuni and r['anno_da']:
            tipo = r['tipo'] or 'altro'
            p = per.setdefault((r['comune'], (tipo + (f' ({r["sottotipo"]})' if r['sottotipo'] else '')).replace('_', ' ')), {'anni': set(), 'n': 0, 'letti': 0})
            p['anni'].update(range(r['anno_da'], (r['anno_a'] or r['anno_da']) + 1))
            p['n'] += 1
            p['letti'] += bool(r['ha_indice_eventi'])
    out = []
    for (comune, tipo), p in sorted(per.items()):
        manca = set(range(min(p['anni']), max(p['anni']) + 1)) - p['anni']
        out.append({'comune': comune, 'tipo': tipo, 'anni': _anni_compatti(p['anni']), 'mancano': _anni_compatti(manca),
                    'registri': p['n'], 'letti': p['letti']})
    return out


def introduzione(sid):
    from .models import VoceQuaderno
    v = VoceQuaderno.objects.filter(collezione='libri_intro', chiave=sid, archiviata=False).first()
    return str(v.dati.get('testo') or '') if v else ''
