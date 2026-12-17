"""elParet: dati dei «libri di famiglia» per cognome. È libri.py di Claude della chat (progetto GENEALOGIA), con la sola
sorgente cambiata: prima il GEDCOM di MyHeritage, ora le tabelle dell'albero di elParet (PersonaAlbero, Famiglia,
FiglioFamiglia, Evidenza). Le strutture I, F, EVID hanno le stesse chiavi di prima; ordinamento, formati, codici delle
tavole ed etichette sono le regole decise nel tempo e restano com'erano. Non riscriverle qui senza il proprietario dell'albero.
EVID sono gli indizi (le citazioni di MyHeritage), come prima; gli atti dell'archivio collegati alle persone escono da
atti_per_mh() nella forma della collezione «fonti» del quaderno, che l'impaginatore mostrava già accanto agli indizi.
Una persona creata in elParet ha chiave @P<id>@ al posto di @I<n>@."""
import re, json, sys, collections, os
GED = None
ME = ''   # la radice (chi conta le generazioni): da impostazioni.json, fuori dal repository
MES = {'JAN':1,'FEB':2,'MAR':3,'APR':4,'MAY':5,'JUN':6,'JUL':7,'AUG':8,'SEP':9,'OCT':10,'NOV':11,'DEC':12,
       'GEN':1,'MAG':5,'GIU':6,'LUG':7,'AGO':8,'SET':9,'OTT':10,'DIC':12}
QUAL = {'ABT':'c.','EST':'c.','CAL':'c.','BEF':'prima del','AFT':'dopo il'}

def fdate(s):
    if not s: return ''
    s = s.strip(); t = s.upper().split()
    q = ''
    if t and t[0] in QUAL: q = QUAL[t[0]] + ' '; t = t[1:]
    if t and t[0] in ('FROM','BET','TO'): return s.lower()
    if len(t) == 3 and t[1][:3] in MES and t[0].isdigit(): return f"{q}{int(t[0]):02d}/{MES[t[1][:3]]:02d}/{t[2]}"
    if len(t) == 2 and t[0][:3] in MES: return f"{q}{MES[t[0][:3]]:02d}/{t[1]}"
    if len(t) == 1: return q + t[0]
    return s

def year(s):
    m = re.search(r'(\d{4})', s or ''); return int(m.group(1)) if m else None

def place(p):
    from .libro_luoghi import breve          # forma breve dalla tabella dei luoghi (quaderno, collezione «luoghi»)
    return breve(p)


# --- evidenze (citazioni SOUR del GEDCOM) ---
def load_evid(path):
    S = {}; EV = {}; cur = None; scur = None; ind = None; cit = None; clv = 0
    for line in open(path, encoding='utf-8-sig'):
        line = line.rstrip('\n\r')
        m = re.match(r'^(\d+) (@[^@]+@ )?(\S+) ?(.*)$', line)
        if not m: continue
        lv, xid, tag, val = int(m.group(1)), (m.group(2) or '').strip(), m.group(3), m.group(4)
        if lv == 0:
            ind = xid if tag == 'INDI' else None
            scur = S.setdefault(xid, {}) if tag == 'SOUR' else None
            cit = None; continue
        if scur is not None and lv == 1 and tag in ('TITL', '_TYPE', 'AUTH'): scur[tag] = val
        if ind:
            if cit is not None and lv <= clv: cit = None
            if tag == 'SOUR' and val.startswith('@'):
                cit = {'s': val}; clv = lv; EV.setdefault(ind, []).append(cit)
            elif cit is not None and tag == 'PAGE' and lv == clv + 1: cit['u'] = val
            elif cit is not None and tag == 'ROLE' and re.match(r'\d+:\d+', val): cit['r'] = val
    out = {}
    for i, L in EV.items():
        seen = set(); r = []
        for c in L:
            so = S.get(c['s'], {}); ty = so.get('_TYPE', '')
            k = {'Smart Matching': 'sm', 'Collection': 'rec', 'Discovery': 'disc'}.get(ty, 'src')
            t = re.sub(r'<[^>]+>', ' ', so.get('TITL', '')).strip()
            if k == 'sm' and so.get('AUTH'): t = f"{t} ({so['AUTH']})"
            if k == 'rec':
                if 'FamilySearch' in t: k = 'fs'
                elif t.startswith('Geni'): k = 'geni'
            key = (k, t)
            if key in seen: continue
            seen.add(key); e = {'k': k, 't': t}
            if c.get('u', '').startswith('http'): e['u'] = c['u']
            elif c.get('r'):
                col, item = c['r'].split(':')[:2]
                e['u'] = f'https://www.myheritage.it/research/collection-{col}/x?itemId={item}&action=showRecord'
            r.append(e)
        out[i] = r
    return out
EVID, I, F = {}, {}, {}
APP = {'note': {}, 'legami': {}, 'atti': set()}   # apparato critico: libro_fonti.apparato()
AHN = {}                                         # numeri Ahnentafel (Sosa-Stradonitz) degli antenati della radice


def _ev_db(testo, luogo, morto_senza_data=False):
    """Evento nella forma del GEDCOM letto da libri.py: {'d': data, 'p': luogo} (o {'y': True} se c'è solo «morto»)."""
    if testo or luogo:
        o = {'y': False}
        if testo:
            o['d'] = testo
        if luogo:
            o['p'] = luogo
        return o
    return {'y': True} if morto_senza_data else None


def chiave(a):
    return a.gedcom_id or f'@P{a.pk}@'


def carica_da_db():
    """Riempie I, F, EVID dalle tabelle di elParet, con le stesse chiavi che libri.py leggeva dal GEDCOM."""
    from .models import Evidenza, Famiglia, FiglioFamiglia, PersonaAlbero, VoceQuaderno
    I.clear(); F.clear(); EVID.clear()
    per_pk = {}
    from django.db.models import F as Fx
    for a in PersonaAlbero.objects.order_by(Fx('gedcom_ordine').asc(nulls_last=True), 'pk').iterator():
        x = chiave(a)
        p = {'id': x, 'famc': [], 'fams': [], 'given': a.nomi, 'sur': a.cognome, 'pk': a.pk, 'mh': a.mh_id}
        if a.sesso:
            p['sex'] = a.sesso
        b = _ev_db(a.nascita, a.nascita_luogo)
        if b:
            p['BIRT'] = b
        d = _ev_db(a.morte, a.morte_luogo, a.vivente is False)
        if d:
            p['DEAT'] = d
        if a.professione:
            p['occ'] = a.professione.split('; ')[0]   # libri.py usava il primo OCCU
        if a.soprannome:
            p['nick'] = a.soprannome
        if a.domicilio:
            p['dom'] = re.sub(r'^(contrada|contr\.|c\.da)\s+', '', a.domicilio.split(',')[0].strip(), flags=re.I)   # contrada (atti o residenza MH)
        I[x] = p
        per_pk[a.pk] = x
    fam_pk = {}
    for f in Famiglia.objects.all().order_by('pk').iterator():
        fx = f.gedcom_id or f'@G{f.pk}@'
        o = {'id': fx, 'ch': []}
        if f.partner1_id in per_pk:
            o['h'] = per_pk[f.partner1_id]
            I[o['h']]['fams'].append(fx)
        if f.partner2_id in per_pk:
            o['w'] = per_pk[f.partner2_id]
            I[o['w']]['fams'].append(fx)
        m = _ev_db(f.matrimonio, f.matrimonio_luogo)
        if m:
            o['MARR'] = m
        o['pk'] = f.pk
        F[fx] = o
        fam_pk[f.pk] = fx
    def num(fx):
        m = re.search(r'(\d+)', fx)
        return (0 if fx.startswith('@F') else 1, int(m.group(1)) if m else 0)
    for x in I.values():          # FAMS come nell'INDI del GEDCOM (ordine numerico); poi le famiglie nate in elParet
        x['fams'].sort(key=num)
    for ff in FiglioFamiglia.objects.order_by('famiglia_id', 'ordine', 'pk').values_list('famiglia_id', 'figlio_id'):
        fx, c = fam_pk.get(ff[0]), per_pk.get(ff[1])
        if fx and c:
            F[fx]['ch'].append(c)
            I[c]['famc'].append(fx)
    from .libro_fonti import ahnentafel, apparato
    APP.update(apparato(per_pk))
    for (f, c), v in list(APP['legami'].items()):
        APP['legami'][(fam_pk.get(f), per_pk.get(c))] = APP['legami'].pop((f, c))
    AHN.clear()
    AHN.update(ahnentafel(ME, I, F))
    for k, v in VoceQuaderno.objects.filter(collezione='fonti', archiviata=False).values_list('chiave', 'dati'):
        if v.get('atti'):
            APP['atti'].update(x for x, p in I.items() if p['mh'] and p['mh'] == str(v.get('mh') or k))
    for e in (Evidenza.objects.filter(annullata=False).exclude(tipo='atto').exclude(etichetta='rec', url__contains=PAGINA_ELPARET).order_by('persona_id', 'pk')
              .values_list('persona_id', 'etichetta', 'titolo', 'url')):
        x = per_pk.get(e[0])
        if x:
            o = {'k': e[1] or 'src', 't': e[2]}
            if e[3]:
                o['u'] = e[3]
            EVID.setdefault(x, []).append(o)


PAGINA_ELPARET = '/goocr/claude/pagina/'     # indizio «rec» che è in realtà una pagina di registro vista in elParet
TIPO_LETTERA = {'nascita': 'N', 'battesimo': 'N', 'matrimonio': 'M', 'morte': 'D', 'sepoltura': 'D'}


def atti_per_mh():
    """Gli atti dell'archivio collegati alle persone, nella forma della collezione «fonti» del quaderno che l'impaginatore
    legge (FONTI_C[mh] = [{t: N|M|D, reg, pag, n, nota, ep, fonte}]): il riferimento all'atto resta sempre."""
    from .models import Evidenza, VoceQuaderno
    out = {}
    for v in VoceQuaderno.objects.filter(collezione='fonti', archiviata=False):   # atti verificati del quaderno, come prima
        if v.dati.get('atti'):
            out.setdefault(str(v.dati.get('mh') or v.chiave), []).extend(v.dati['atti'])
    visti = {(k, a.get('t'), str(a.get('pag') or ''), str(a.get('n') or '')) for k, L in out.items() for a in L}
    q = (Evidenza.objects.filter(annullata=False, tipo='atto', evento__isnull=False)
         .select_related('persona', 'evento__fonte__parte').order_by('evento__anno', 'pk'))
    from .libro_fonti import PROPRI, voce_indice
    propri = {}
    for e in q:
        ev, f = e.evento, e.evento.fonte
        chiave = e.persona.mh_id or f'P{e.persona_id}'
        t = TIPO_LETTERA.get((ev.tipo or '').lower(), (ev.tipo or '?')[:1].upper())
        pag = f.parte.order + 1 if f.parte_id else f.pagina
        reg = ' '.join(x for x in (f.comune, ev.tipo, str(ev.anno or '')) if x)
        data = ev.data.strftime('%d/%m/%Y') if ev.data else ev.data_testo
        nota = '; '.join(x for x in (data, e.ruolo, e.certezza, e.nota) if x)
        if (chiave, t, str(pag or ''), str(ev.numero_atto or '')) in visti:
            continue
        mio = PROPRI.get(e.ruolo) == t                       # l'atto della persona, non uno in cui compare (padre, padrino…)
        voce = {'t': t, 'reg': reg, 'pag': pag or '', 'n': ev.numero_atto or '', 'nota': nota, 'ep': ev.pk, 'fonte': 'elParet',
                'anno': ev.anno, 'r': '' if mio else (e.ruolo or 'citato').lower()}
        if e.certezza in ('dedotto', 'ipotesi'):
            voce['cz'] = e.certezza
        voce['doc'] = f.documento_id
        if voce_indice(ev):
            voce['indice'] = True
        if mio:
            propri.setdefault((chiave, t), []).append(voce)
        out.setdefault(chiave, []).append(voce)
    # la voce d'indice e l'atto dello stesso battesimo (o morte, o matrimonio) sono una prova sola: per la persona e per chi vi
    # compare (padre, madre…). Il battesimo in parrocchia e la nascita in comune restano due: sono registri diversi.
    uguali = {}
    for (chiave, t), L in propri.items():
        atti = [v for v in L if not v.get('indice')]
        for v in (v for v in L if v.get('indice')):
            c = [a for a in atti if a['anno'] and v['anno'] and abs(a['anno'] - v['anno']) <= (0 if t == 'M' else 1)]
            if c:
                uguali[v['ep']] = min(c, key=lambda a: (a['doc'] != v['doc'], str(a['n']) != str(v['n'])))['ep']
    for chiave, L in out.items():
        per_ep = {(v.get('ep'), v.get('r')): v for v in L}
        for v in list(L):
            a = per_ep.get((uguali.get(v.get('ep')), v.get('r'))) if v.get('indice') else None
            if a:
                a.setdefault('ind', []).append(v['ep'])
                L.remove(v)
    # pagine di registro collegate senza l'atto (popolazione, stati d'anime, battesimi non ancora in archivio)
    for e in Evidenza.objects.filter(annullata=False, etichetta='rec', url__contains=PAGINA_ELPARET).select_related('persona').order_by('pk'):
        m = re.search(r'/goocr/claude/pagina/(\d+)/', e.url)
        voce = {'t': '', 'k': 'Registro', 'reg': e.titolo, 'nota': '; '.join(x for x in (e.testo, e.certezza) if x), 'fonte': 'elParet', 'r': ''}
        if m:
            voce['u'], voce['parte'] = f'/goocr/claude/pagina/{m.group(1)}/', int(m.group(1))
        if e.certezza in ('dedotto', 'ipotesi'):
            voce['cz'] = e.certezza
        out.setdefault(e.persona.mh_id or f'P{e.persona_id}', []).append(voce)
    return out


def ev(p, t): return p.get(t) or {}
def by(p):
    return year(ev(p, 'BIRT').get('d')) or year(ev(p, 'BAPM').get('d')) or year(ev(p, 'CHR').get('d'))
def dead(p): return bool(p.get('DEAT'))
def living(p):
    if dead(p): return False
    b = by(p)
    return b is None or b >= 1926
def surn(p): return (p.get('sur') or '').strip().title()

def father(i):
    for f in I[i]['famc']:
        h = F.get(f, {}).get('h')
        if h: return h
def parents(i):
    r = []
    for f in I[i]['famc']:
        for k in 'hw':
            if F.get(f, {}).get(k): r.append(F[f][k])
    return r

# antenati della radice, con generazione
anc = {}


def calcola_antenati():
    anc.clear()
    if ME not in I:
        return
    st = [(ME, 0)]
    while st:
        i, g = st.pop()
        if i in anc and anc[i] <= g: continue
        anc[i] = g
        for p in parents(i): st.append((p, g + 1))

def nm(i):
    p = I[i]; return (p.get('given') or '?').strip()
def full(i):
    p = I[i]; return ((p.get('given') or '?') + ' ' + (p.get('sur') or '')).strip()

def pinfo(i, with_place=True):
    p = I[i]
    if living(p):
        # dei viventi escono nome e anno di nascita (deciso da Bruno il 16/12/2026; «nascondi viventi» li toglie del tutto):
        # né date complete, né luoghi, né fonti lasciano il server (pagina, file scaricato e PDF)
        return {'id': i, 'n': nm(i), 'cg': surn(p), 'viv': 1} | ({'b': str(by(p))} if by(p) else {})
    b = ev(p, 'BIRT'); d = ev(p, 'DEAT')
    bd = fdate(b.get('d')) or (('batt. ' + fdate(ev(p, 'BAPM').get('d'))) if ev(p, 'BAPM').get('d') else '')
    o = {'id': i, 'n': nm(i), 'cg': surn(p), 'b': bd, 'd': fdate(d.get('d')) or ('†' if dead(p) and not d.get('d') else '')}
    if with_place:
        if place(b.get('p')): o['bp'] = place(b.get('p'))
        if place(d.get('p')): o['dp'] = place(d.get('p'))
    if p.get('nick'): o['nick'] = p['nick']
    if p.get('occ'): o['occ'] = p['occ'][:60]
    if with_place and p.get('dom'): o['dom'] = p['dom']
    if i in anc: o['anc'] = anc[i]
    if AHN.get(i, 0) > 1: o['ahn'] = AHN[i]
    if APP['note'].get(i): o['note'] = APP['note'][i]
    if EVID.get(i): o['ev'] = EVID[i]
    return o

def mhid(i):
    if I.get(i, {}).get('mh'):
        return I[i]['mh']
    m = re.match(r'@I(\d+)@', i); return str(1000000 + int(m.group(1))) if m else ''

def children_of(i, fam):
    return sorted(F[fam]['ch'], key=lambda c: (by(I[c]) or 9999))

def statistiche_gruppo(t, figli, mogli, code, g_of):
    """Numeri di un gruppo per la sua pagina: sangue = capifamiglia e figli (non le mogli)."""
    sangue = list(dict.fromkeys(list(t) + figli))
    dy = lambda x: year(ev(I[x], 'DEAT').get('d'))
    eta = {x: dy(x) - by(I[x]) for x in sangue if by(I[x]) and dy(x) and 0 <= dy(x) - by(I[x]) < 110}
    adulti = [a for a in eta.values() if a >= 15]
    nfigli = {x: sum(len(F.get(f, {}).get('ch', [])) for f in I[x]['fams']) for x in t}
    grande = max(t, key=lambda x: nfigli[x]) if t else None
    longevo = max((x for x in eta if not living(I[x])), key=lambda x: eta[x], default=None)
    primo = lambda x: (I[x].get('given') or '').split()[0].title() if (I[x].get('given') or '').split() else ''
    nomi = lambda sx: [n for n, _ in collections.Counter(primo(x) for x in sangue if I[x].get('sex') == sx and primo(x) not in ('', '?', 'N.N.')).most_common(4)]
    nasc = collections.Counter((by(I[x]) // 25) * 25 for x in sangue if by(I[x]))
    nascd = collections.Counter((by(I[x]) // 25) * 25 for x in sangue if by(I[x]) and not living(I[x]))
    gen = max((g_of(x) for x in t), default=0) + (2 if figli else 1)
    return {
        'generazioni': gen, 'sangue': len(sangue), 'mogli': len(mogli),
        'maschi': sum(1 for x in sangue if I[x].get('sex') == 'M'), 'femmine': sum(1 for x in sangue if I[x].get('sex') == 'F'),
        'matrimoni': sum(len(I[x]['fams']) for x in t), 'seconde_nozze': sum(1 for x in t if len(I[x]['fams']) > 1),
        'figli_media': round(sum(nfigli.values()) / len(t), 1) if t else 0,
        'piu_numerosa': {'c': code[grande], 'n': nm(grande), 'figli': nfigli[grande], 'viv': living(I[grande])} if grande else None,
        'vita_media_adulti': round(sum(adulti) / len(adulti)) if adulti else None, 'con_eta': len(eta),
        'morti_bambini': sum(1 for a in eta.values() if a < 5),
        'piu_longevo': {'n': nm(longevo), 'c': code.get(longevo) or '', 'eta': eta[longevo], 'da': by(I[longevo]), 'a': dy(longevo)} if longevo else None,
        'viventi': sum(1 for x in sangue if living(I[x])), 'antenati': sum(1 for x in sangue if x in anc),
        'con_atti': sum(1 for x in sangue if x in APP['atti']),
        'solo_indizi': sum(1 for x in sangue if x not in APP['atti'] and any(e['k'] != 'disc' for e in EVID.get(x, []))),
        'adulti_con_eta': len(adulti),
        'nomi_m': nomi('M'), 'nomi_f': nomi('F'),
        'mestieri': [m for m, _ in collections.Counter((I[x].get('occ') or '').split(';')[0].strip().lower() for x in sangue if I[x].get('occ')).most_common(4)],
        'nascite': sorted(nasc.items()), 'nascite_d': sorted(nascd.items()),
    }


def distinta(sid_di):
    """I cognomi degli antenati a livelli, come una distinta base: ogni libro una volta sola, sotto il cognome in cui è entrato con il
    matrimonio più vicino a noi. sid_di = {cognome: sid} dei libri. Righe nell'ordine di lettura: nonno (4-7), livello, sid, l'uomo più
    vicino a noi con quel cognome (o l'antenata, se lui non si conosce), chi è entrata e con chi è sposata."""
    R = {n: i for i, n in AHN.items()}
    cog = lambda n: surn(I[R[n]]) if n in R else ''
    primo, uomo = {}, {}
    for n in sorted(R):
        S = cog(n)
        if S in sid_di:
            primo.setdefault(S, n)
            if n >= 4 and n % 2 == 0:
                uomo.setdefault(S, n)
    sotto, radici = collections.defaultdict(list), []
    for S, n in primo.items():                           # dal più vicino a noi
        s = n >> 1
        while s and cog(s) not in sid_di:                # chi non ha cognome non fa da ponte: si passa a chi viene dopo
            s >>= 1
        if n < 8 or not s:
            q = n
            while q < 4:
                q *= 2
            radici.append((q >> (q.bit_length() - 3), S))
        else:
            sotto[cog(s)].append((n, S))
    out = []
    def giu(S, liv, q):
        n = primo[S]; u = uomo.get(S); c = R.get(n ^ 1) if n > 1 else None
        out.append({'q': q, 'l': liv, 'sid': sid_di[S], 'chi': nm(R[u or n]), 'uomo': bool(u)}
                   | ({'entra': full(R[n]), 'con': full(c) if c else ''} if liv and n % 2 else {}))
        for _n, x in sorted(sotto[S]):
            giu(x, liv + 1, q)
    for q, S in sorted(radici):
        giu(S, 0, q)
    return out

def build(S):
    mem = [i for i in I if surn(I[i]) == S]
    memset = set(mem)
    def sfather(i):
        f = father(i); return f if f and f in memset else None
    def has_children(i): return any(F.get(f, {}).get('ch') for f in I[i]['fams'])
    # radici patrilineari
    roots = [i for i in mem if not sfather(i)]
    def desc_tables(r):
        out = []; st = [r]
        while st:
            x = st.pop()
            if I[x].get('sex') == 'M' and has_children(x): out.append(x)
            if I[x].get('sex') == 'M':
                for f in I[x]['fams']:
                    st.extend(c for c in F.get(f, {}).get('ch', []) if c in memset)
        return out
    groups = []
    for r in roots:
        t = desc_tables(r)
        if t: groups.append((r, t))
    # cognome entrato con un'antenata di cui non si conosce ancora il padre: il libro parte da lei, con marito e figli
    madri = not groups
    if madri:
        groups = [(i, [i]) for i in mem if i in anc and has_children(i)]
    def altro(f, x):                                     # l'altro della coppia: la moglie, o il marito se la famiglia è intestata a lei
        o = F.get(f) or {}
        return o.get('w') if o.get('w') != x else o.get('h')
    # ordina per numero di persone del gruppo (capifamiglia, mogli, figli), poi famiglie e anno: la nostra linea non ha precedenza
    def gkey(g):
        r, t = g
        pers = set(t) | {c for x in t for f in I[x]['fams'] for c in F.get(f, {}).get('ch', [])} \
            | ({F.get(f, {}).get('w') for x in t for f in I[x]['fams']} - {None})
        return (-len(pers), -len(t), by(I[r]) or 9999)
    groups.sort(key=gkey)
    LET = 'ABCDEFGHJKLMNOPQRSTUVWZ'
    code = {}; tables = []; grp = []
    for gi, (r, t) in enumerate(groups):
        L = LET[gi] if gi < len(LET) else LET[gi // len(LET) - 1] + LET[gi % len(LET)]
        # generazione rispetto alla radice
        gen = {}
        def g_of(x):
            if x in gen: return gen[x]
            f = sfather(x); gen[x] = 0 if not f else g_of(f) + 1; return gen[x]
        t.sort(key=lambda x: (g_of(x), by(I[x]) or 9999))
        for k, x in enumerate(t): code[x] = f"{L}{k + 1:02d}"          # lettera del gruppo + numero della famiglia: A01, A02…
        places = collections.Counter(place(ev(I[x], 'BIRT').get('p')) for x in t if place(ev(I[x], 'BIRT').get('p')))
        figli = [c for x in t for f in I[x]['fams'] for c in F.get(f, {}).get('ch', [])]
        if not places:                                   # capifamiglia senza luogo: quello di nascita dei figli
            places = collections.Counter(place(ev(I[c], 'BIRT').get('p')) for c in figli if place(ev(I[c], 'BIRT').get('p')))
        yrs = [by(I[x]) for x in t if by(I[x])]
        yrd = [by(I[x]) for x in t if by(I[x]) and not living(I[x])]      # senza i viventi, per «nascondi viventi»
        # contrada: del capostipite se nota (documentata), altrimenti la più frequente fra capifamiglia e figli (dedotta)
        contrada, dedotta = I[r].get('dom', ''), False
        if not contrada:
            dom = collections.Counter(I[x]['dom'] for x in list(t) + figli if I[x].get('dom'))
            if dom:
                contrada, dedotta = dom.most_common(1)[0][0], True
        mogli = {altro(f, x) for x in t for f in I[x]['fams']} - {None}
        grp.append({'L': L, 'root': pinfo(r), 'n': len(t), 'persone': len(set(t) | set(figli) | mogli), 'anc': any(x in anc for x in t),
                    'stat': statistiche_gruppo(t, figli, mogli, code, g_of),
                    'luoghi': [p for p, _ in places.most_common(3)], 'da': min(yrs) if yrs else None, 'a': max(yrs) if yrs else None, 'da_d': min(yrd) if yrd else None, 'a_d': max(yrd) if yrd else None,
                    'contrada': contrada, 'contrada_dedotta': dedotta})
    for gi, (r, t) in enumerate(groups):
        for x in t:
            # linea dalla radice
            line = []; y = x
            while y:
                line.append({'n': nm(y), 'y': (None if living(I[y]) else by(I[y])), 'c': code.get(y, '')}); y = sfather(y)
            line.reverse()
            fams = []
            for f in I[x]['fams']:
                fa = F.get(f) or {}
                w = altro(f, x)
                mr = fa.get('MARR') or {}
                kids = []
                for c in children_of(x, f):
                    ci = pinfo(c)
                    sp = []
                    for cf in I[c]['fams']:
                        o = F.get(cf, {}).get('w' if I[c].get('sex') == 'M' else 'h')
                        if o:
                            cm = F.get(cf, {}).get('MARR') or {}
                            viv = living(I[o]) or living(I[c])
                            sp.append(pinfo(o, False) | {'cg': surn(I[o]), 'm': '' if viv else fdate(cm.get('d')), 'mp': '' if viv else place(cm.get('p'))})
                    if sp: ci['sp'] = sp
                    if c in code: ci['t'] = code[c]
                    ci['s'] = I[c].get('sex', '')
                    if (f, c) in APP['legami'] and not ci.get('viv'): ci['leg'] = APP['legami'][(f, c)]
                    kids.append(ci)
                viv_c = living(I[x]) or bool(w and living(I[w]))
                fams.append({'w': (pinfo(w) if w else None), 'm': '' if viv_c else fdate(mr.get('d')), 'mp': '' if viv_c else place(mr.get('p')), 'ch': kids})
            fams.sort(key=lambda f: min([year(k.get('b')) or 9999 for k in f['ch']] or [9999]))
            h = pinfo(x); h['mh'] = mhid(x)
            ft = sfather(x)
            fo = next((F[f] for f in I[x]['famc'] if f in F), {})          # famiglia d'origine: padre e madre sopra l'albero
            tables.append({'pa': pinfo(fo['h'], False) if fo.get('h') else None, 'mo': pinfo(fo['w'], False) if fo.get('w') else None,
                           'leg': next((APP['legami'][(f, x)] for f in I[x]['famc'] if (f, x) in APP['legami']), None),
                           'c': code[x], 'g': groups[gi][1].index(x) if False else None, 'h': h, 'f': code.get(ft) if ft else None,
                           'line': line, 'fam': fams} | ({'madre': 1} if madri else {}))
    # linea della radice: dal capostipite del cognome tra gli antenati fino alla radice
    ancS = [i for i in anc if surn(I[i]) == S]
    nostra = []
    if ancS:
        top = max(ancS, key=lambda i: anc[i])
        # scendi da top alla radice lungo gli antenati
        path = [top]; cur = top
        while cur != ME:
            nxt = [c for f in I[cur]['fams'] for c in F.get(f, {}).get('ch', []) if c in anc and anc[c] == anc[cur] - 1]
            if not nxt: break
            cur = nxt[0]; path.append(cur)
        for p in path:
            o = {'n': full(p) if surn(I[p]) != S else nm(p), 'y': None if living(I[p]) else by(I[p]), 'c': code.get(p, ''), 'sur': surn(I[p]) == S, 'ahn': AHN.get(p), 'viv': living(I[p])}
            nostra.append(o)
    # persone senza tavola (radici isolate)
    tabled = set(code)
    covered = set()
    for t in tables:
        covered.add(t['h']['id'])
        for f in t['fam']:
            for k in f['ch']: covered.add(k['id'])
    iso = [pinfo(i) for i in mem if i not in covered]
    iso.sort(key=lambda o: (year(o.get('b')) or 9999, o['n']))
    # indice nomi
    idx = []
    for t in tables:
        idx.append({'n': t['h']['n'], 'y': year(t['h'].get('b')), 'c': t['c'], 'k': 'capo'} | ({'v': 1} if t['h'].get('viv') else {}))
        for f in t['fam']:
            for k in f['ch']:
                if not k.get('t') and not madri:          # qui i figli portano il cognome del padre: stanno nel suo libro
                    idx.append({'n': k['n'], 'y': year(k.get('b')), 'c': t['c'], 'k': 'figlio'} | ({'v': 1} if k.get('viv') else {}))
    idx.sort(key=lambda o: (o['n'].lower(), o['y'] or 9999))
    allp = collections.Counter(place(ev(I[i], 'BIRT').get('p')) for i in mem if place(ev(I[i], 'BIRT').get('p')))
    yrs = [by(I[i]) for i in mem if by(I[i])]
    yrd = [by(I[i]) for i in mem if by(I[i]) and not living(I[i])]
    nick = sorted({I[i]['nick'] for i in mem if I[i].get('nick')})
    return {'cognome': S, 'persone': len(mem), 'tavole': len(tables), 'gruppi': grp, 'tables': tables, 'nostra': nostra,
            'isolati': iso, 'indice': idx, 'luoghi': [[p, n] for p, n in allp.most_common(8)],
            'da': min(yrs) if yrs else None, 'a': max(yrs) if yrs else None, 'da_d': min(yrd) if yrd else None, 'a_d': max(yrd) if yrd else None, 'soprannomi': nick,
            'gen_radice': min([anc[i] for i in ancS]) if ancS else None, 'antenati': len(ancS)} \
        | ({'madri': [nm(r) for r, _t in groups], 'genitori': [full(p) for r, _t in groups for p in parents(r)]} if madri else {})

def genera():
    """Tutti i libri: [(sid, dati del libro con 'tables')], nell'ordine di libri.py (prima i cognomi più vicini alla radice)."""
    global ME
    from .api_albero import impostazioni
    ME = impostazioni()['radice_gedcom']
    from . import libro_luoghi
    libro_luoghi.carica()
    carica_da_db()
    calcola_antenati()
    cnt = collections.Counter(surn(I[i]) for i in anc if surn(I[i]))
    lst = []
    for S, n in cnt.most_common():
        b = build(S)
        if b['tavole'] == 0: continue
        lst.append((S, b))
    lst.sort(key=lambda x: (x[1]['gen_radice'], -x[1]['antenati']))
    out = []
    for k, (S, b) in enumerate(lst):
        b['ord'] = k
        b['sid'] = re.sub(r'[^a-z]', '', S.lower())
        out.append((b['sid'], b))
    return out
