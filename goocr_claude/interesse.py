"""elParet: pagine di interesse = pagine dove probabilmente compare qualcuno del tuo albero.

- Carichi il GEDCOM (MyHeritage o altro): elParet tiene solo le persone nate o morte prima del 1940
  (nome, cognome, sesso, anni e luoghi di nascita/morte/matrimonio, genitori, coniugi) e calcola chi
  sono i tuoi antenati diretti (dalla prima persona del file, di solito tu).
- Il confronto con l'archivio dà a ogni evento un livello:
    3  ★★★  probabile antenato diretto (o figlio/a di un antenato: fratello o sorella di un avo)
    2  ★★   probabile persona dell'albero (parente)
    1  ★    solo il cognome di un antenato, nello stesso comune
  e un motivo leggibile («Defunto Serioli Battista ≈ Battista Serioli n. 1826 · trisnonno · nome, anno, padre»).
- La pagina prende il livello più alto dei suoi eventi. A mano puoi segnarla («segnata», con una nota)
  o escluderla (falso positivo): la scelta a mano vale sempre più di quella automatica.
"""
import json
import os
import re
import time
import unicodedata
from functools import lru_cache
from collections import defaultdict

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count
from django.http import Http404, JsonResponse

from .archivio import _documenti, _eventi
from .statistiche import anni_eta
from .ui import guscio

ANNO_LIMITE = 1940
STELLE = {3: '★★★', 2: '★★', 1: '★', 0: ''}
CHIAVE_CALCOLO = 'elparet:interesse:stato'
_ALIAS = {'gio': 'giovani', 'giovan': 'giovani', 'gian': 'giovani', 'gioani': 'giovani', 'zuane': 'giovani', 'joanes': 'giovani',
          'bta': 'batista', 'bata': 'batista', 'gb': 'giovani', 'giobata': 'giovani', 'bortolo': 'bartolomeo', 'bortolomeo': 'bartolomeo',
          'franc': 'francesco', 'franco': 'francesco', 'ant': 'antonio', 'gioseffo': 'giuseppe', 'iseppo': 'giuseppe', 'gius': 'giuseppe',
          'jacobus': 'giacomo', 'jacomo': 'giacomo', 'pietro': 'pietro', 'petrus': 'pietro', 'catarina': 'caterina', 'madalena': 'madalena',
          'domenego': 'domenico', 'dom': 'domenico', 'angiola': 'angela', 'anzola': 'angela', 'margarita': 'margherita', 'marg': 'margherita'}


# ---------------------------------------------------------------- nomi
@lru_cache(maxsize=200000)
def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    s = re.sub(r'[^a-z ]', ' ', s).replace('j', 'i').replace('y', 'i')
    return re.sub(r'(.)\1+', r'\1', re.sub(r'\s+', ' ', s)).strip()


@lru_cache(maxsize=200000)
def nomi_norm(s):
    return tuple(_ALIAS.get(t, t) for t in norm(s).split() if len(t) > 1 or t in ('g',))


@lru_cache(maxsize=400000)
def punti_nome(a, b):
    """2 = primo nome uguale, 1 = un nome in comune, 0 = niente."""
    a, b = nomi_norm(a), nomi_norm(b)
    if not a or not b:
        return 0
    if a[0] == b[0]:
        return 2
    return 1 if set(a) & set(b) else 0


def _anno(s):
    m = re.findall(r'\b(1[0-9]{3}|20[0-9]{2})\b', s or '')
    return int(m[-1]) if m else None


GRADI = {1: ('padre', 'madre'), 2: ('nonno', 'nonna'), 3: ('bisnonno', 'bisnonna'), 4: ('trisnonno', 'trisnonna'),
         5: ('quadrisavolo', 'quadrisavola'), 6: ('quinto avo', 'quinta ava'), 7: ('sesto avo', 'sesta ava')}


def grado(gen, sesso):
    if gen == 0:
        return 'tu'
    m, f = GRADI.get(gen, (f'avo di {gen}ª generazione', f'ava di {gen}ª generazione'))
    return f if sesso == 'F' else m


# ---------------------------------------------------------------- GEDCOM
def leggi_gedcom(testo):
    """Restituisce {'radice': nome, 'persone': [...]} con le sole persone fino al 1940."""
    ind, fam, cur, sub = {}, {}, None, None
    for riga in testo.splitlines():
        m = re.match(r'\s*(\d+)\s+(@[^@]+@\s+)?(\w+)\s?(.*)$', riga.lstrip('﻿'))
        if not m:
            continue
        lv, xid, tag, val = int(m.group(1)), (m.group(2) or '').strip(), m.group(3), m.group(4).strip()
        if lv == 0:
            sub = None
            if tag == 'INDI':
                cur = ind.setdefault(xid, {'id': xid, 'nomi': '', 'cognome': '', 'sesso': '', 'famc': [], 'fams': [], 'ev': {}})
            elif tag == 'FAM':
                cur = fam.setdefault(xid, {'husb': None, 'wife': None, 'chil': [], 'marr': None, 'marr_luogo': ''})
            else:
                cur = None
            continue
        if cur is None:
            continue
        if 'ev' in cur:
            if lv == 1:
                sub = tag
                if tag == 'NAME' and not cur['cognome']:
                    cur['cognome'] = (re.findall(r'/([^/]*)/', val) or [''])[0].strip()
                    cur['nomi'] = re.sub(r'/[^/]*/', '', val).strip()
                elif tag == 'SEX':
                    cur['sesso'] = val[:1]
                elif tag == 'FAMC':
                    cur['famc'].append(val)
                elif tag == 'FAMS':
                    cur['fams'].append(val)
            elif lv == 2 and sub in ('BIRT', 'DEAT', 'CHR', 'BURI') and tag in ('DATE', 'PLAC'):
                cur['ev'].setdefault(sub, {})[tag] = val
            elif lv == 2 and sub == 'NAME' and tag == 'GIVN' and not cur['nomi']:
                cur['nomi'] = val
        else:
            if lv == 1:
                sub = tag
                if tag == 'HUSB':
                    cur['husb'] = val
                elif tag == 'WIFE':
                    cur['wife'] = val
                elif tag == 'CHIL':
                    cur['chil'].append(val)
            elif lv == 2 and sub == 'MARR':
                if tag == 'DATE':
                    cur['marr'] = _anno(val)
                elif tag == 'PLAC':
                    cur['marr_luogo'] = val
    if not ind:
        raise ValueError('nessuna persona trovata: è un file GEDCOM (.ged)?')
    radice = next(iter(ind))
    # antenati diretti: generazione dalla radice
    gen, coda = {radice: 0}, [radice]
    while coda:
        x = coda.pop(0)
        for fc in ind[x]['famc'][:1]:
            f = fam.get(fc)
            for g in (f['husb'], f['wife']) if f else ():
                if g in ind and g not in gen:
                    gen[g] = gen[x] + 1
                    coda.append(g)
    nome = lambda x: f"{ind[x]['nomi']} {ind[x]['cognome']}".strip() if x in ind else ''
    persone = []
    for x, p in ind.items():
        ev = p['ev']
        nasc = _anno((ev.get('BIRT') or ev.get('CHR') or {}).get('DATE'))
        morte = _anno((ev.get('DEAT') or ev.get('BURI') or {}).get('DATE'))
        padre = madre = ''
        padre_id = madre_id = None
        for fc in p['famc'][:1]:
            f = fam.get(fc) or {}
            padre, madre = nome(f.get('husb')), nome(f.get('wife'))
            padre_id, madre_id = f.get('husb'), f.get('wife')
        coniugi, matr = [], []
        for fs in p['fams']:
            f = fam.get(fs) or {}
            altro = f.get('wife') if f.get('husb') == x else f.get('husb')
            if altro in ind:
                coniugi.append(nome(altro))
            if f.get('marr'):
                matr.append(f['marr'])
        luoghi = ' | '.join(v.get('PLAC', '') for v in ev.values() if v.get('PLAC'))
        persone.append({'id': x, 'nomi': p['nomi'], 'cognome': p['cognome'], 'sesso': p['sesso'], 'nasc': nasc, 'morte': morte,
                        'matr': matr, 'luoghi': luoghi, 'padre': padre, 'madre': madre, 'coniugi': coniugi,
                        'gen': gen.get(x), 'padre_id': padre_id, 'madre_id': madre_id})
    return {'radice': nome(radice), 'radice_id': radice, 'persone': persone, 'caricato': time.strftime('%d/%m/%Y %H:%M'),
            'totale_file': len(ind), 'antenati': sum(1 for x in gen if x != radice)}


def _file(user):
    d = os.path.join(settings.MEDIA_ROOT, 'elparet_albero')
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f'{user.pk}.json')


def albero(user):
    try:
        with open(_file(user), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- confronto
_VUOTE = {'con', 'di', 'del', 'della', 'in', 'val', 'san', 'sul', 'sotto', 'sopra', 'terme'}


@lru_cache(maxsize=100000)
def _stesso_comune(comune, luoghi):
    """'sale con marasino' ~ 'Sale Marasino, Brescia': tutte le parole significative del comune nei luoghi."""
    p = [x for x in comune.split() if x not in _VUOTE and len(x) > 2]
    l = norm(luoghi)
    return bool(p) and all(x in l for x in p)


def _descr(t):
    v = [f'n. {t["nasc"]}' if t['nasc'] else '', f'm. {t["morte"]}' if t['morte'] else '']
    luogo = (t['luoghi'].split('|')[0].split(',')[0].strip()) if t['luoghi'] else ''
    return f'{t["nomi"]} {t["cognome"]} ({", ".join(x for x in v if x) or "anni non noti"}{", " + luogo if luogo else ""})'


def confronta(ev, persone, indice, cognomi_antenati):
    """ev: dict (tipo, anno, comune); persone: [(ruolo, ordine, cognome, nomi, sesso, eta)].
    Restituisce (livello, punteggio, motivo, id persona dell'albero) del migliore abbinamento."""
    y, tipo, comune = ev['anno'], ev['tipo'], norm(ev['comune'])
    per_ruolo = {}
    for r in persone:
        per_ruolo.setdefault(r[0], []).append(r)
    principale = {'Nascita': 'Neonato', 'Morte': 'Defunto'}.get(tipo, 'Coniuge')
    p0 = (per_ruolo.get(principale) or [None])[0]
    cogn0 = p0[2] if p0 else ''
    padre_ev = (per_ruolo.get('Padre') or [None])[0]
    madre_ev = (per_ruolo.get('Madre') or [None])[0]
    coniugi_ev = per_ruolo.get('Coniuge', []) + per_ruolo.get('Sposo', []) + per_ruolo.get('Sposa', [])
    meglio = (0, 0, '', '')
    for r in persone:
        ruolo, ordine, cog, nomi, sesso, eta = r
        if ruolo == 'Padre' and not cog and tipo in ('Nascita', 'Morte'):
            cog = cogn0                   # negli indici il padre ha solo il nome
        if ruolo not in ('Neonato', 'Defunto', 'Coniuge', 'Sposo', 'Sposa', 'Padre', 'Madre') or not cog or not nomi:
            continue
        sesso = sesso or {'Padre': 'M', 'Madre': 'F', 'Sposo': 'M', 'Sposa': 'F'}.get(ruolo, '')
        for t in indice.get(norm(cog), ()):
            if sesso and t['sesso'] and sesso != t['sesso']:
                continue
            pn = punti_nome(nomi, t['nomi'])
            if not pn:
                continue
            anni, rel, perche = 0, 0, ['nome' if pn == 2 else 'un nome']
            if y:
                if ruolo == 'Neonato':
                    if t['nasc']:
                        d = abs(y - t['nasc'])
                        if d > 3:
                            continue
                        anni += 3 if d <= 1 else 1
                        perche.append('anno di nascita' + ('' if d == 0 else f' ±{d}'))
                    elif t['morte'] and t['morte'] < y:
                        continue
                elif ruolo == 'Defunto':
                    if t['morte']:
                        d = abs(y - t['morte'])
                        if d > 3:
                            continue
                        anni += 3 if d <= 1 else 1
                        perche.append('anno di morte' + ('' if d == 0 else f' ±{d}'))
                    elif t['nasc']:
                        if t['nasc'] > y:
                            continue
                        a = anni_eta(eta)
                        if a is not None and abs(y - a - t['nasc']) <= 2:
                            anni += 2
                            perche.append('età')
                elif ruolo in ('Coniuge', 'Sposo', 'Sposa'):
                    if any(abs(y - m) <= 1 for m in t['matr']):
                        anni += 3
                        perche.append('anno del matrimonio')
                    elif t['nasc'] and not 14 <= y - t['nasc'] <= 75:
                        continue
                else:                             # padre o madre: deve essere in età per esserlo
                    if t['nasc'] and not 14 <= y - t['nasc'] <= 70:
                        continue
                    if t['morte'] and t['morte'] < y - 1 and tipo == 'Nascita':
                        continue
            # parentele
            if ruolo in ('Neonato', 'Defunto', 'Coniuge', 'Sposo', 'Sposa'):
                if padre_ev and t['padre']:
                    pp = punti_nome(padre_ev[3], t['padre'].replace(t['cognome'], ''))
                    if pp:
                        rel += 2
                        perche.append(f'padre {padre_ev[3]}')
                    else:
                        rel -= 2
                if madre_ev and t['madre']:
                    if punti_nome(madre_ev[3], t['madre']):
                        rel += 1
                        perche.append(f'madre {madre_ev[3]}')
                    if madre_ev[2] and norm(madre_ev[2]) in norm(t['madre']):
                        rel += 1
                if ruolo in ('Coniuge', 'Sposo', 'Sposa'):
                    for c in coniugi_ev:
                        if c is not r and c[2] and any(norm(c[2]) in norm(x) for x in t['coniugi']):
                            rel += 3
                            perche.append(f'coniuge {c[2]}')
                            break
            else:                                 # padre/madre: l'altro genitore è il coniuge?
                altro = madre_ev if ruolo == 'Padre' else padre_ev
                if altro and t['coniugi']:
                    if altro[2] and any(norm(altro[2]) in norm(x) for x in t['coniugi']):
                        rel += 3
                        perche.append(f'coniuge {altro[2]}')
                    elif altro[3] and any(punti_nome(altro[3], x) for x in t['coniugi']):
                        rel += 1
            if comune and _stesso_comune(comune, t['luoghi']):
                rel += 1
                perche.append('comune')
            punti = pn + anni + rel
            if anni + rel < 3 or punti < 5:
                continue
            if t['gen'] and t['gen'] > 0:
                livello = 3
                chi = grado(t['gen'], t['sesso'])
                if ruolo in ('Padre', 'Madre'):
                    chi = f'{ruolo.lower()} nell\'atto = {chi}: figlio/a di un tuo avo'
            else:
                livello, chi = 2, 'nell\'albero'
            forza = 'molto probabile' if punti >= 8 else 'probabile'
            motivo = (f'{ruolo} {cog} {nomi} ≈ {_descr(t)} · {chi} · {forza}: {", ".join(perche)}')
            if (livello, punti) > meglio[:2]:
                meglio = (livello, punti, motivo, t['id'])
    if meglio[0]:
        return meglio
    if p0 and norm(cogn0) in cognomi_antenati:
        luoghi = cognomi_antenati[norm(cogn0)]
        if not luoghi or (comune and any(_stesso_comune(comune, l) for l in luoghi)):
            return 1, 0, f'cognome di un tuo avo ({cogn0})' + (f' a {ev["comune"]}' if ev['comune'] else ''), ''
    return 0, 0, '', ''


def calcola(user, log=lambda *a: None):
    """Ricalcola il livello di tutti gli eventi e delle pagine dell'utente. Restituisce il messaggio finale."""
    from .models import Interesse, InteresseEvento, Relazione
    a = albero(user)
    if not a:
        return 'Carica prima il GEDCOM.'
    indice = defaultdict(list)
    cognomi_antenati = defaultdict(set)
    for t in a['persone']:
        indice[norm(t['cognome'])].append(t)
        if t['gen']:
            cognomi_antenati[norm(t['cognome'])].update(norm(x) for x in t['luoghi'].split('|') if x.strip())
    ev = _eventi(user)
    eventi = {e['pk']: e for e in ev.values('pk', 'chiave', 'tipo', 'anno', 'fonte__comune', 'fonte__parte_id')}
    pers = defaultdict(list)
    for eid, ru, od, cg, nm, sx, eta in Relazione.objects.filter(evento__in=ev).values_list(
            'evento_id', 'ruolo', 'ordine', 'persona__cognome', 'persona__nomi', 'persona__sesso', 'persona__eta'):
        pers[eid].append((ru, od, cg, nm, sx, eta))
    nuovi, pagine = [], defaultdict(list)
    for i, (eid, e) in enumerate(eventi.items()):
        if i % 2000 == 0:
            log(i, len(eventi))
        lv, pt, mot, gid = confronta({'anno': e['anno'], 'tipo': e['tipo'], 'comune': e['fonte__comune'] or ''},
                                     pers.get(eid, []), indice, cognomi_antenati)
        if lv:
            nuovi.append(InteresseEvento(chiave=e['chiave'], parte_id=e['fonte__parte_id'], livello=lv, punti=pt,
                                         motivo=mot[:500], persona=gid))
            if e['fonte__parte_id']:
                pagine[e['fonte__parte_id']].append((lv, pt, mot))
    chiavi = [e['chiave'] for e in eventi.values()]
    for k in range(0, len(chiavi), 5000):
        InteresseEvento.objects.filter(chiave__in=chiavi[k:k + 5000]).delete()
    InteresseEvento.objects.bulk_create(nuovi, batch_size=2000)
    # pagine: livello più alto; i motivi dei migliori (max 3)
    parti = set(e['fonte__parte_id'] for e in eventi.values() if e['fonte__parte_id'])
    esistenti = {i.parte_id: i for i in Interesse.objects.filter(parte_id__in=parti)}
    crea, agg = [], []
    for pid in parti:
        m = sorted(pagine.get(pid, []), reverse=True)
        lv = m[0][0] if m else 0
        mot = ' || '.join(x[2] for x in m[:3]) + (f' || … e altri {len(m) - 3}' if len(m) > 3 else '')
        n = len([x for x in m if x[0] >= 2])
        i = esistenti.get(pid)
        if i:
            if (i.livello_auto, i.motivo_auto, i.eventi) != (lv, mot[:2000], n):
                i.livello_auto, i.motivo_auto, i.eventi = lv, mot[:2000], n
                agg.append(i)
        elif lv:
            crea.append(Interesse(parte_id=pid, livello_auto=lv, motivo_auto=mot[:2000], eventi=n))
    Interesse.objects.bulk_create(crea, batch_size=1000)
    Interesse.objects.bulk_update(agg, ['livello_auto', 'motivo_auto', 'eventi'], batch_size=1000)
    conta = defaultdict(int)
    for v in pagine.values():
        conta[max(v)[0]] += 1
    return (f'Interesse ricalcolato su {len(eventi)} eventi: {conta[3]} pagine ★★★, {conta[2]} ★★, {conta[1]} ★. '
            f'Eventi segnati: {len(nuovi)}.')


def per_eventi(chiavi):
    """{chiave: (livello, motivo)} per l'archivio."""
    from .models import InteresseEvento
    out = {}
    for k in range(0, len(chiavi), 5000):
        for c, lv, m in InteresseEvento.objects.filter(chiave__in=chiavi[k:k + 5000]).values_list('chiave', 'livello', 'motivo'):
            out[c] = (lv, m)
    return out


def per_pagine(parti):
    """{parte_id: Interesse}"""
    from .models import Interesse
    return {i.parte_id: i for i in Interesse.objects.filter(parte_id__in=list(parti))}


def livello_pagina(i):
    """Livello mostrato: 'esclusa' a mano = 0; segnata a mano = almeno 3."""
    if i is None:
        return 0
    if i.manuale == 'no':
        return 0
    return max(i.livello_auto, 3 if i.manuale == 'si' else 0)


# ---------------------------------------------------------------- calcolo in sottofondo
CODICE = """
import time
from django.core.cache import cache
from django.contrib.auth import get_user_model
from goocr_claude.interesse import calcola, CHIAVE_CALCOLO as K
u = get_user_model().objects.get(pk=int(__import__('os').environ['ELP_UTENTE']))
from goocr_claude.storico import avvia, chiudi
lav = avvia('interesse', utente=u.username)
t0 = time.time()
def log(i, n):
    cache.set(K, {'stato': 'in corso', 'fatti': i, 'totale': n, 'inizio': t0}, 86400)
try:
    msg = calcola(u, log) + f' ({time.time() - t0:.0f} s)'
except Exception as e:
    msg = f'Errore: {type(e).__name__}: {e}'
chiudi(lav, 'errore' if msg.startswith('Errore') else 'fatto', msg)
cache.set(K, {'stato': 'fatto', 'messaggio': msg, 'fine': time.time()}, 86400)
"""


def avvia_calcolo(user):
    import shutil
    import subprocess
    from .pagine import _cartella_manage
    st = cache.get(CHIAVE_CALCOLO) or {}
    if st.get('stato') == 'in corso' and time.time() - st.get('inizio', 0) < 3600:
        return st
    st = {'stato': 'in corso', 'fatti': 0, 'totale': 0, 'inizio': time.time()}
    cache.set(CHIAVE_CALCOLO, st, 86400)
    py = shutil.which('python3') or shutil.which('python') or 'python'
    env = dict(os.environ, ELP_UTENTE=str(user.pk), ELP_CODICE=CODICE)
    subprocess.Popen(['sh', '-c', f'nohup {py} manage.py shell -c "$ELP_CODICE" >/tmp/elparet_interesse.log 2>&1 &'],
                     cwd=_cartella_manage(), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL).wait()
    return st


# ---------------------------------------------------------------- pagine web
@login_required
def interesse(request):
    from core.models import Transcription
    nomi = sorted(set(Transcription.objects.filter(document__in=_documenti(request.user), name__startswith='kraken:')
                      .values_list('name', flat=True)))
    import html as H
    opt = ''.join(f'<option{" selected" if i == len(nomi) - 1 else ""}>{H.escape(n)}</option>' for i, n in enumerate(nomi))
    corpo = (
        '<div class="col"><div class="row wrap"><h1>Pagine di interesse</h1><span class="muted small" id="tot"></span></div>'
        # pannello dei comandi dell'albero (una sola riga, non dati): griglia, non tabella
        '<div class="card flat" style="display:grid;grid-template-columns:max-content 1fr max-content;gap:6px 12px;align-items:center;padding:8px 12px">'
        '<div class="b">Albero GEDCOM</div><div class="wr" id="alb">…</div>'
        '<div style="white-space:nowrap"><label class="btn btn-o btn-s"><span class="ms">upload_file</span>Carica .ged<input type="file" id="ged" accept=".ged" hidden></label> '
        '<button class="btn btn-f btn-s" id="ric"><span class="ms">sync</span>Ricalcola interesse</button></div></div>'
        '<div id="msg"></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· riga = editor della pagina · '
        '★ = segna a mano · ✕ = escludi (falso positivo) · nota = perché è importante</span><span class="grow"></span>'
        f'<span id="camp" class="row"><span class="muted">scegli le pagine con ☐ per una campagna Oracolo</span></span></div>'
        '<div class="card flat" id="tab"></div>'
        '<div class="small muted">Livelli automatici: ★★★ probabile antenato diretto (o figlio/a di un tuo avo, cioè un fratello o una sorella di un avo); '
        '★★ probabile persona dell\'albero; ★ solo il cognome di un avo nello stesso comune. «segnata» = scelta a mano, vale come ★★★. '
        'Si ricalcola da solo dopo «Aggiorna indice» in Archivio.</div></div>')
    js = r"""
var E=ELP.esc,msg=document.getElementById('msg');
var COLS=[{k:'stelle',n:'Livello'},{k:'segno',n:'A mano'},{k:'nome',n:'Nome',cls:'p'},{k:'cognome',n:'Cognome',cls:'p'},{k:'nascita',n:'Data di nascita'},{k:'registro',n:'Registro',cls:'p'},{k:'pagina',n:'Pag.',cls:'num'},{k:'tipo',n:'Tipo pagina'},
 {k:'eventi',n:'Eventi ★★+',cls:'num'},{k:'chi',n:'Perché (automatico)',cls:'wr',html:function(r){return E(r.chi).replace(/ \|\| /g,'<br>')}},{k:'nota',n:'Nota',cls:'wr'},{k:'claude',n:'Letta da Oracolo'},{k:'manuale_t',n:'Corretta a mano'}];
var tab=new ElTab(document.getElementById('tab'),{cols:ELP.tre(COLS,{registro:'in',pagina:'in',tipo:'in',nome:'in',cognome:'in',nascita:'in',eventi:'in',claude:'par',manuale_t:'par'}),gruppi:ELP.G,fisse:0,ordina:'liv',dir:-1,conta:document.getElementById('conta'),scelta:true,
 azioni:function(r){return '<button class="icon-btn" data-azione="si" title="Segna a mano">★</button><button class="icon-btn" data-azione="no" title="Escludi: non è interessante">✕</button>'+
  '<button class="icon-btn" data-azione="nota" title="Nota: perché è importante"><span class="ms">edit_note</span></button>'},
 azione:function(a,r){var o={parte:r.id};if(a==='nota'){var n=prompt('Perché questa pagina è importante?',r.nota||'');if(n===null)return;o.nota=n}
  else o.manuale=r.manuale===a?'':a;ELP.post('/interesse/segna.json',o).then(carica)},
 cambio:function(sc){var c=document.getElementById('camp');if(!sc.length){c.innerHTML='<span class="muted">scegli le pagine con ☐ per una campagna Oracolo</span>';return}
  c.innerHTML=sc.length+' pagine · trascrizione <select id="tr">%OPT%</select> <button class="btn btn-f btn-s" id="vai"><span class="ms">auto_awesome</span>Crea campagna Oracolo</button>';
  document.getElementById('vai').onclick=function(){ELP.post('/interesse/campagna.json',{parti:sc.map(function(r){return r.id}),trascrizione:document.getElementById('tr').value})
   .then(function(x){if(x.url)location.href=x.url;else msg.innerHTML='<span class="snack">'+E(x.messaggio)+'</span>'})}},
 clic:function(r){location.href=r.editor}});
function carica(){fetch('/interesse/dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 var a=d.albero;document.getElementById('alb').textContent=a?('radice '+a.radice+' · '+a.persone+' persone su '+a.totale_file+' del file · '+a.antenati+' antenati diretti · caricato il '+a.caricato):'non ancora caricato: esporta il GEDCOM da MyHeritage e caricalo qui';
 document.getElementById('tot').textContent=d.righe.length+' pagine';tab.dati(d.righe);stato(d.stato)})}
var T=null;function stato(x){if(!x)return;
 if(x.stato==='in corso'){msg.innerHTML='<div class="snack">Confronto l\'archivio con l\'albero: '+x.fatti+' di '+(x.totale||'…')+' eventi.</div>';clearTimeout(T);
  T=setTimeout(function(){fetch('/interesse/ricalcola.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(y){if(y.stato==='fatto'){msg.innerHTML='<div class="snack">'+E(y.messaggio)+'</div>';carica()}else stato(y)})},3000)}}
document.getElementById('ric').onclick=function(){ELP.post('/interesse/ricalcola.json',{}).then(stato)};
document.getElementById('ged').onchange=function(){var f=this.files[0];if(!f)return;var P=2*1024*1024,off=0;
 (function giro(){var p=f.slice(off,off+P),fine=off+p.size>=f.size;msg.innerHTML='<div class="snack">Carico '+E(f.name)+': '+Math.round(100*off/f.size)+'%</div>';
  fetch('/interesse/albero.json?offset='+off+(fine?'&fine=1':''),{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':ELP.csrf(),'Content-Type':'application/octet-stream'},body:p})
  .then(function(r){return r.json()}).then(function(x){off+=p.size;if(!fine){giro();return}msg.innerHTML='<div class="snack">'+E(x.messaggio)+'</div>';carica();if(x.stato)stato(x.stato)})
  .catch(function(e){msg.innerHTML='<div class="snack">Errore: '+E(e.message)+'</div>'})})()};
carica();
""".replace('%OPT%', opt.replace("'", "\\'"))
    return guscio(request, 'Pagine di interesse', 'interesse', corpo, js)


@login_required
def interesse_dati(request):
    from core.models import DocumentPart, LineTranscription
    from .models import Fonte, Interesse, InteresseEvento
    from .pagine import PREFISSO_MANUALE
    docs = _documenti(request.user)
    voci = list(Interesse.objects.filter(parte__document__in=docs).exclude(livello_auto=0, manuale='', nota='')
                .select_related('parte__document'))
    pks = [i.parte_id for i in voci]
    tipi = dict(Fonte.objects.filter(parte_id__in=pks).values_list('parte_id', 'tipo_pagina'))
    lette = defaultdict(set)
    for pid, nome in (LineTranscription.objects.filter(line__document_part_id__in=pks).exclude(content='')
                      .values_list('line__document_part_id', 'transcription__name').distinct()):
        lette[pid].add(nome)
    # persona principale della pagina: quella dell'evento con livello e punti più alti
    persona_di = {}
    for pid, gid in (InteresseEvento.objects.filter(parte_id__in=pks).order_by('-livello', '-punti')
                     .values_list('parte_id', 'persona')):
        persona_di.setdefault(pid, gid)
    alb = albero(request.user)
    per_id = {t['id']: t for t in (alb['persone'] if alb else [])}
    righe = []
    for i in voci:
        lv = livello_pagina(i)
        p = i.parte
        t = per_id.get(persona_di.get(p.pk), {})
        righe.append({'id': p.pk, 'liv': lv * 10 + (1 if i.manuale == 'si' else 0), 'stelle': STELLE[lv] if i.manuale != 'no' else '—',
                      'nome': t.get('nomi', ''), 'cognome': t.get('cognome', ''), 'nascita': t.get('nasc', '') or '',
                      'segno': {'si': 'segnata', 'no': 'esclusa'}.get(i.manuale, ''), 'manuale': i.manuale,
                      'registro': p.document.name, 'pagina': p.order + 1, 'tipo': tipi.get(p.pk, ''),
                      'eventi': i.eventi or '', 'chi': i.motivo_auto, 'nota': i.nota,
                      'claude': 'sì' if 'Claude' in lette[p.pk] else '',
                      'manuale_t': 'sì' if any(n.startswith(PREFISSO_MANUALE) for n in lette[p.pk]) else '',
                      'editor': f'/document/{p.document_id}/part/{p.pk}/edit/'})
    a = albero(request.user)
    info = {k: a[k] for k in ('radice', 'caricato', 'totale_file', 'antenati')} if a else None
    if info:
        info['persone'] = len(a['persone'])
    return JsonResponse({'righe': righe, 'albero': info, 'stato': cache.get(CHIAVE_CALCOLO)})


@login_required
def interesse_albero(request):
    """Il GEDCOM arriva a pezzi da 2 MB (?offset=…&fine=1 sull'ultimo): Django non accetta corpi più grandi."""
    if request.method != 'POST':
        raise Http404
    tmp = _file(request.user) + '.ged'
    off = int(request.GET.get('offset', 0))
    with open(tmp, 'r+b' if off and os.path.exists(tmp) else 'wb') as f:
        f.seek(off)
        f.write(request.body)
        f.truncate()
    if not request.GET.get('fine'):
        return JsonResponse({'ok': True})
    try:
        with open(tmp, encoding='utf-8-sig', errors='replace') as f:
            a = leggi_gedcom(f.read())
    except Exception as e:
        return JsonResponse({'messaggio': f'GEDCOM non letto: {e}'})
    with open(_file(request.user), 'w', encoding='utf-8') as f:
        json.dump(a, f, ensure_ascii=False)
    st = avvia_calcolo(request.user)
    return JsonResponse({'messaggio': f'Albero caricato: {len(a["persone"])} persone '
                                      f'({a["antenati"]} antenati diretti di {a["radice"]}). Confronto con l\'archivio avviato.',
                         'stato': st})


@login_required
def interesse_ricalcola(request):
    if request.method == 'POST':
        if not albero(request.user):
            return JsonResponse({'stato': 'fatto', 'messaggio': 'Carica prima il GEDCOM.'})
        return JsonResponse(avvia_calcolo(request.user))
    return JsonResponse(cache.get(CHIAVE_CALCOLO) or {})


@login_required
def interesse_segna(request):
    """{parte, manuale: 'si'|'no'|'', nota} — segno a mano su una pagina."""
    from core.models import DocumentPart
    from .models import Interesse, InteresseEvento
    if request.method != 'POST':
        pid = int(request.GET.get('parte', 0))
        if not DocumentPart.objects.filter(pk=pid, document__in=_documenti(request.user)).exists():
            raise Http404
        i = Interesse.objects.filter(parte_id=pid).first()
        lv = livello_pagina(i) if i else 0
        return JsonResponse({'manuale': i.manuale if i else '', 'nota': i.nota if i else '',
                             'stelle': STELLE[i.livello_auto] if i and i.manuale != 'no' else '',
                             'motivo': (i.motivo_auto.split(' || ')[0] if i else ''), 'livello': lv})
    d = json.loads(request.body or '{}')
    p = DocumentPart.objects.filter(pk=int(d.get('parte', 0)), document__in=_documenti(request.user)).first()
    if not p:
        return JsonResponse({'messaggio': 'Pagina non trovata.'}, status=404)
    i, _ = Interesse.objects.get_or_create(parte=p)
    if 'manuale' in d:
        i.manuale = d['manuale'] if d['manuale'] in ('si', 'no') else ''
    if 'nota' in d:
        i.nota = str(d['nota'] or '').strip()[:1000]
        if i.nota and not i.manuale:
            i.manuale = 'si'             # scrivere il perché vuol dire segnarla
    i.utente = request.user.username
    i.save()
    return JsonResponse({'messaggio': 'Salvato.', 'livello': livello_pagina(i), 'manuale': i.manuale, 'nota': i.nota})


@login_required
def interesse_campagna(request):
    if request.method != 'POST':
        raise Http404
    from .campagna import crea_da_parti
    d = json.loads(request.body or '{}')
    try:
        cid = crea_da_parti(request.user, [int(x) for x in d.get('parti', [])], d.get('trascrizione', ''))
    except ValueError as e:
        return JsonResponse({'messaggio': str(e)})
    return JsonResponse({'url': f'/goocr/claude/campagna/{cid}/'})
