"""elParet: fascicoli di matrimonio, stato delle carte e carte che somigliano a persone dell'albero. API per il Ricercatore e pagine."""
import time
from collections import defaultdict

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Max
from django.http import Http404
from django.views.decorators.http import require_GET, require_POST

from . import api
from .api import _corpo, _documenti, _errore, _int, _json, _pulisci
from .fascicoli import (PARENTI, _di, aggiorna_se_serve, arricchisci, carta_da, cog_di, firmatario, impronta, sim, sim_cog, sim_nomi, stato_da)
from .models import STATI_CARTA, Evento, Fascicolo, FiglioFamiglia, Famiglia, NomeAlternativo, PersonaAlbero, StatoCarta

CHI = {'sposo': 'sposo', 'sposa': 'sposa', **{p: _di(p) for p in PARENTI}}


def _fascicoli(user):
    return Fascicolo.objects.filter(documento__in=_documenti(user)).select_related('documento', 'matrimonio')


def _nome(q):
    return f'{q[1]} {q[0]}'.strip()


def _breve(f, n=None):
    m = f.matrimonio
    return {'id': f.chiave, 'sposi': f'{f.sposo_nomi} {f.sposo_cognome} × {f.sposa_nomi} {f.sposa_cognome}', 'comune': f.comune, 'anno': f.anno,
            'doc_id': f.documento_id, 'pagine': f'{f.da_pagina}-{f.a_pagina}' if f.a_pagina != f.da_pagina else str(f.da_pagina), 'carte': n,
            'certezza': f.certezza, 'motivo': f.motivo, 'pagine_non_lette': f.non_lette,
            'genitori': {_di(k): ' / '.join(_nome(q) for q in f.persone[k][:3]) for k in PARENTI if f.persone.get(k)},
            'matrimonio': {'evento_id': m.pk, 'data': m.data.strftime('%d/%m/%Y') if m.data else str(m.anno or ''), 'da': m.origine.lower(), 'abbinamento': f.matrimonio_certezza} if m else None}


def _cerca(user, g):
    from django.db.models import Count, Q
    qs = _fascicoli(user).annotate(n=Count('carte'))
    if g.get('comune'):
        qs = qs.filter(Q(comune__icontains=g['comune']) | Q(documento__project__name__icontains=g['comune']))
    if g.get('doc_id'):
        qs = qs.filter(documento_id=_int(g['doc_id'], -1))
    for k, campo in (('anno_da', 'anno__gte'), ('anno_a', 'anno__lte')):
        if g.get(k):
            qs = qs.filter(**{campo: _int(g[k], 0)})
    if g.get('certezza'):
        qs = qs.filter(certezza=g['certezza'])
    out = []
    nelle_carte = defaultdict(set)
    if g.get('cognome') and g.get('carte') == '1':              # anche chi compare solo nelle carte (nonni, prime mogli, testimoni veri)
        for f, ruolo, c, n, t, pr in (Evento.objects.filter(carta__fascicolo__in=qs.values('pk')).values_list(
                'carta__fascicolo', 'relazioni__ruolo', 'relazioni__persona__cognome', 'relazioni__persona__nomi', 'relazioni__persona__testo', 'relazioni__persona__professione')):
            if c and not firmatario(ruolo, n, t or '', pr or '') and sim_cog(c, g['cognome']) >= .8:
                nelle_carte[f].add(f'{ruolo.lower()}: {n} {c}')
    for f in qs.order_by('comune', 'anno', 'documento_id', 'da_pagina'):
        dove = []
        if g.get('cognome') or g.get('nome'):
            for chi, v in f.persone.items():
                for c, n in v:
                    if (not g.get('cognome') or (c and sim_cog(c, g['cognome']) >= .8)) and (not g.get('nome') or (sim_nomi(n, g['nome']) or 0) >= .8):
                        dove.append(f'{CHI.get(chi, chi)}: {n} {c}')
                        break
            dove += sorted(nelle_carte.get(f.pk, ()))
            if not dove:
                continue
        out.append((f, dove))
    return out


@login_required
@require_GET
def fascicoli(request):
    """GET ?cognome= &nome= &comune= &anno_da= &anno_a= &doc_id= &certezza=certo|probabile &carte=1 (cerca anche fra le persone delle carte)."""
    restano = aggiorna_se_serve()
    tutti = _cerca(request.user, request.GET)
    lim, off = _int(request.GET.get('limite'), 100, 1, 500), _int(request.GET.get('offset'), 0, 0)
    r = {'totale': len(tutti), 'offset': off, 'fascicoli': [_pulisci({**_breve(f, f.n), 'trovato_come': d}) for f, d in tutti[off:off + lim]]}
    if restano:
        r['avviso'] = f'{restano} registri cambiati sono ancora da ricostruire: ripeti fra poco'
    return _json(r)


def _uno(user, chiave):
    f = _fascicoli(user).filter(chiave=chiave).first()
    if f is None:                                              # 48:60 dentro il fascicolo 48:57
        d, _, p = chiave.partition(':')
        if d.isdigit() and p.isdigit():
            f = _fascicoli(user).filter(documento_id=int(d), carte__evento__fonte__pagina=int(p)).first()
    if f is None:
        raise Http404('fascicolo non trovato')
    return f


def _carte(f):
    ev = list(Evento.objects.filter(carta__fascicolo=f).select_related('fonte', 'carta__fascicolo').prefetch_related('relazioni__persona').order_by('fonte__pagina', 'pk'))
    righe = [api._compatto(e, {}) for e in ev]
    arricchisci(ev, righe)
    for r in righe:
        r['carta_nel_fascicolo'] = (r.pop('fascicolo', None) or {}).get('carta')
        r['perche'] = next((e.carta.motivo for e in ev if e.pk == r['id']), '')
    return ev, righe


@login_required
@require_GET
def fascicolo(request, chiave):
    """Un fascicolo con le carte in ordine. La chiave può essere anche una pagina qualunque del fascicolo (48:60)."""
    f = _uno(request.user, chiave)
    _ev, righe = _carte(f)
    altri = Evento.objects.filter(pk__in=f.altri_eventi).select_related('fonte')
    return _json(_pulisci({
        **_breve(f, len(righe)), 'grafie': {CHI.get(k, k): [_nome(q) for q in v] for k, v in f.persone.items()},
        'pagine_senza_carte': f.senza_carte, 'nota_pagine': 'pagine_senza_carte: lette, ma non vi comincia nessuna carta (di solito continuano quella prima). pagine_non_lette: mai lette.',
        'altri_atti': [{'evento_id': e.pk, 'tipo': e.tipo, 'da': e.origine.lower(), 'data': e.data.strftime('%d/%m/%Y') if e.data else '', 'pagina': f'{e.fonte.documento_id}:{e.fonte.pagina}'} for e in altri],
        'elenco_carte': righe}))


@login_required
@require_POST
def stato_carta(request, pk):
    """{stato: da guardare | letta | non nostra | non leggibile, motivo, autore}. «non nostra» vuole il motivo."""
    e = Evento.objects.filter(pk=pk, tipo='Allegato', fonte__documento__in=_documenti(request.user)).prefetch_related('relazioni__persona').first()
    if e is None:
        return _errore('allegato non trovato', 404)
    d = _corpo(request)
    if not isinstance(d, dict):
        return _errore('corpo JSON non valido')
    s = stato_da(d.get('stato'))
    if s not in STATI_CARTA:
        return _errore('stato: ' + ', '.join(STATI_CARTA))
    motivo = str(d.get('motivo') or '').strip()
    if s == 'non è dei nostri' and not motivo:
        return _errore('per «non è dei nostri» serve il motivo: eviterà di riguardarla')
    autore = str(d.get('autore') or request.user.username)[:100]
    x, _nuovo = StatoCarta.objects.get_or_create(chiave=e.chiave, defaults={'stato': s})
    if not _nuovo:
        x.storico = (x.storico + [{'stato': x.stato, 'motivo': x.motivo, 'autore': x.autore, 'quando': x.aggiornato.isoformat(timespec='minutes')}])[-20:]
    x.stato, x.motivo, x.autore, x.impronta = s, motivo, autore, impronta(e)
    x.save()
    return _json({'ok': True, 'id': e.pk, 'stato': s, 'motivo': motivo, 'autore': autore})


# ---------------------------------------------------------------- carte che somigliano a persone dell'albero

def _albero():
    """{id: scheda} delle persone con cognome e nome, con padre, madre e coniugi."""
    per = {p['id']: {**p, 'grafie': {p['cognome']}, 'padri': [], 'madri': [], 'coniugi': []} for p in PersonaAlbero.objects.values(
        'id', 'cognome', 'nomi', 'sesso', 'nascita_data', 'nascita_anno', 'morte_data', 'morte_anno', 'mh_id', 'vivente')}
    for pid, c in NomeAlternativo.objects.exclude(cognome='').values_list('persona_id', 'cognome'):
        if pid in per:
            per[pid]['grafie'].add(c)
    fam = {}
    for f in Famiglia.objects.values('id', 'partner1_id', 'partner2_id'):
        fam[f['id']] = (f['partner1_id'], f['partner2_id'])
        a, b = fam[f['id']]
        if a in per and b in per:
            per[a]['coniugi'].append(b)
            per[b]['coniugi'].append(a)
    for fid, figlio in FiglioFamiglia.objects.values_list('famiglia_id', 'figlio_id'):
        for g in fam.get(fid, ()):
            if g in per and figlio in per:
                per[figlio]['madri' if per[g]['sesso'] == 'F' else 'padri'].append(g)
    _epoche(per)
    return per


def _epoche(per):
    """Aggiunge a ogni persona «nato_fra»: gli anni in cui può essere nata, ricavati da morte, nozze, figli, genitori e coniugi
    quando la nascita non c'è. Finestre larghe: servono a escludere gli altri secoli, non a datare. None = non si sa niente."""
    oggi = time.localtime().tm_year
    nozze, figli = defaultdict(list), defaultdict(list)
    for a, b, m in Famiglia.objects.filter(matrimonio_anno__isnull=False).values_list('partner1_id', 'partner2_id', 'matrimonio_anno'):
        for x in (a, b):
            nozze[x].append(m)
    for t in per.values():
        for g in t['padri'] + t['madri']:
            figli[g].append(t['id'])
    largo = {}
    for i, t in per.items():
        n, m = t['nascita_anno'], t['morte_anno']
        lo, hi = (n, n) if n else (0, 9999)
        if not n:
            if m:
                lo, hi = max(lo, m - 105), min(hi, m)
            for a in nozze[i]:
                lo, hi = max(lo, a - 75), min(hi, a - 13)
            if t['vivente']:
                lo = max(lo, oggi - 110)
        largo[i] = (lo, hi)
    for _giro in range(12):
        mosso = False
        for i, t in per.items():
            if t['nascita_anno']:
                continue
            lo, hi = largo[i]
            for g in t['padri'] + t['madri']:
                a, b = largo[g]
                lo, hi = max(lo, a + 13), min(hi, b + (52 if per[g]['sesso'] == 'F' else 80))
            for f in figli[i]:
                a, b = largo[f]
                lo, hi = max(lo, a - (52 if t['sesso'] == 'F' else 80)), min(hi, b - 13)
            for c in t['coniugi']:
                a, b = largo[c]
                lo, hi = max(lo, a - 50), min(hi, b + 50)
            if (lo, hi) != largo[i] and lo <= hi:                  # date che si contraddicono nell'albero: non si stringe
                largo[i], mosso = (lo, hi), True
        if not mosso:
            break
    for i, t in per.items():
        lo, hi = largo[i]
        t['nato_fra'] = None if lo == 0 and hi == 9999 else (lo, hi)
        t['ultimo_figlio'] = max((per[f]['nascita_anno'] for f in figli[i] if per[f]['nascita_anno']), default=None)


def _fuori_epoca(chi, t):
    """La carta parla di un'altra epoca rispetto alla persona dell'albero?"""
    anno = lambda d: d[1] or d[0].year
    if t['nascita_anno'] or not t['nato_fra']:                     # la nascita nota la controlla _confronta
        return False
    lo, hi = t['nato_fra']
    if chi.get('nato') and not lo - 8 <= anno(chi['nato']) <= hi + 8:  # l'anno delle fedi è letto in automatico: sbaglia anche di 5
        return True
    if chi.get('sposato') and (lo > chi['sposato'] - 13 or hi < chi['sposato'] - 80):
        return True
    if chi.get('figlio_sposato') and lo > chi['figlio_sposato'] - 26:
        return True
    if chi.get('morto'):
        m = anno(chi['morto'])
        if not lo - 1 <= m <= hi + 106 or t['ultimo_figlio'] and m < t['ultimo_figlio'] - 1:
            return True
    return False


def _confronta(chi, t, per):
    """(punti, motivi) fra una persona delle carte e una dell'albero; None se si escludono."""
    c = max((sim_cog(chi['c'], g) for g in t['grafie'] if g), default=0)
    n = sim_nomi(chi['n'], t['nomi'])
    if c < .8 or not n:
        return None
    if chi.get('sesso') and t['sesso'] and chi['sesso'] != t['sesso']:
        return None
    if _fuori_epoca(chi, t):
        return None
    punti, perche = (1.0 if c >= .99 else .6) + (1.0 if n == 1 else .4), ['cognome e nome' if c >= .99 else 'nome, cognome simile']
    for campo, d in (('nascita', chi.get('nato')), ('morte', chi.get('morto'))):
        anno = t[f'{campo}_anno']
        if d and anno:
            g = abs((d[1] or d[0].year) - anno)
            if d[0] and t[f'{campo}_data'] == d[0]:
                punti += 4
                perche.append(f'stessa data di {campo}')
            elif g <= 1:
                punti += 1.6
                perche.append(f'{campo} {anno}')
            elif g <= 4:
                punti += .5
                perche.append(f'{campo} vicina ({anno})')
            elif g > 8:
                return None
            else:
                punti -= 1
    if chi.get('sposato') and t['nascita_anno'] and not 13 <= chi['sposato'] - t['nascita_anno'] <= 75:
        return None
    if chi.get('sposato') and t['morte_anno'] and t['morte_anno'] < chi['sposato'] and not chi.get('morto'):
        return None
    if chi.get('morto') and t['nascita_anno'] and (chi['morto'][1] or chi['morto'][0].year) < t['nascita_anno']:
        return None
    legami = 0
    for voce, ids in (('padre', t['padri']), ('madre', t['madri'])):
        q = chi.get(voce)
        if not q or not ids:
            continue
        v = max(((sim_nomi(q[1], per[i]['nomi']) or 0) - (.5 if voce == 'madre' and q[0] and per[i]['cognome'] and sim_cog(q[0], per[i]['cognome']) < .6 else 0), i) for i in ids)
        if v[0] >= .8:
            legami += 1
            punti += 2.2
            perche.append(f'{voce} {per[v[1]]["nomi"]}')
        elif all(per[i]['nomi'] for i in ids) and q[1]:
            punti -= 2.5
            perche.append(f'{voce} diverso' if voce == 'padre' else 'madre diversa')
    if chi.get('coniuge') and t['coniugi']:
        v = max((((sim_nomi(chi['coniuge'][1], per[i]['nomi']) or 0) * (1 if not chi['coniuge'][0] or not per[i]['cognome'] or sim_cog(chi['coniuge'][0], per[i]['cognome']) >= .72 else 0), i) for i in t['coniugi']))
        if v[0] >= .8:
            legami += 1
            punti += 2.6
            perche.append(f'coniuge {per[v[1]]["nomi"]} {per[v[1]]["cognome"]}')
    return punti, perche, legami


def _persone_da_cercare(e):
    """Le persone di una carta di cui si sa abbastanza: l'intestatario della fede, o gli sposi del fascicolo per le altre carte."""
    c = carta_da(e)
    x = e.carta
    f = x.fascicolo
    uno = lambda r: next(((p['c'], p['n']) for p in c['persone'] if p['ruolo'] == r and p['n']), None)
    it = next((p for p in c['persone'] if p['ruolo'] == 'Intestatario' and p['n']), None)
    quando = (e.data, e.anno) if e.anno else None
    out = []
    if it and x.tipo in ('battesimo', 'nascita', 'morte'):
        g = uno('Padre')
        q = {'c': it['c'], 'n': it['n'], 'sesso': it['sesso'], 'chi': x.chi or 'intestatario'}
        dal_fascicolo = False
        if not q['c'] and f and x.chi:                         # «Giacoma, moglie del padre della sposa»: il cognome del marito dal fascicolo
            k = next((k for k in ('padre sposo', 'padre sposa') if _di(k) in x.chi), None)
            if k and f.persone.get(k):
                q['c'], dal_fascicolo = f.persone[k][0][0], True
            elif x.chi in ('sposo', 'sposa'):
                q['c'], dal_fascicolo = f.persone[x.chi][0][0], True
        if x.tipo == 'morte':
            q['morto'] = quando
            m = uno('Sposo')
            if m and x.chi.startswith(('moglie', 'madre')):
                q['coniuge'] = m
        else:
            q['nato'] = quando
            if f and x.chi in ('sposo', 'sposa'):
                q['sposato'] = f.anno
                q['coniuge'] = tuple(f.persone['sposa' if x.chi == 'sposo' else 'sposo'][0])
        if f and x.chi.startswith(('padre', 'madre')):
            q['figlio_sposato'] = f.anno
        if g:
            q['padre'] = g
        if uno('Madre'):
            q['madre'] = uno('Madre')
        if q['c']:
            out.append({**q, 'cognome_dal_fascicolo': dal_fascicolo})
    elif f and not it or f and x.tipo in ('consenso', 'pubblicazione', 'matrimonio', 'altro'):
        for s, o in (('sposo', 'sposa'), ('sposa', 'sposo')):
            if not uno('Sposo' if s == 'sposo' else 'Sposa'):
                continue
            c0, n0 = f.persone[s][0]
            q = {'c': c0, 'n': n0, 'sesso': 'M' if s == 'sposo' else 'F', 'chi': s, 'sposato': f.anno, 'coniuge': tuple(f.persone[o][0])}
            for g in ('padre', 'madre'):
                if f.persone.get(f'{g} {s}'):
                    q[g] = tuple(f.persone[f'{g} {s}'][0])
            if c0:
                out.append(q)
    return out


def _fra(lo, hi):
    return f'dopo il {lo}' if hi == 9999 else f'prima del {hi}' if not lo else f'{lo}-{hi}'


def _candidati(user):
    """Tutte le somiglianze, in cache finché non cambiano albero o fascicoli."""
    segno = (PersonaAlbero.objects.aggregate(m=Max('aggiornato'))['m'], Famiglia.objects.aggregate(m=Max('aggiornato'))['m'],
             FiglioFamiglia.objects.count(), NomeAlternativo.objects.count(), Fascicolo.objects.aggregate(m=Max('aggiornato'))['m'])
    chiave = f'elparet:carte-albero2:{user.pk}'
    gia = cache.get(chiave)
    if gia and gia[0] == str(segno):
        return gia[1]
    per = _albero()
    per_cog = defaultdict(list)
    for t in per.values():
        if t['nomi']:
            for g in t['grafie']:
                if g:
                    per_cog[cog_di(g)].append(t['id'])
    vicini = {}

    def simili(c):
        k = cog_di(c)
        if k not in vicini:
            vicini[k] = [i for g, ids in per_cog.items() if g[:1] == k[:1] and sim(k, g) >= .8 for i in ids]
        return vicini[k]
    out = []
    ev = (Evento.objects.filter(tipo='Allegato', carta__isnull=False, fonte__documento__in=_documenti(user)).select_related('fonte', 'carta__fascicolo')
          .prefetch_related('relazioni__persona'))
    for e in ev:
        for q in _persone_da_cercare(e):
            trovati = []
            for i in dict.fromkeys(simili(q['c'])):
                r = _confronta(q, per[i], per)
                if r and r[0] >= 3.5 and (r[2] or 'stessa data' in ' '.join(r[1])):
                    trovati.append((round(r[0], 1), i, r[1], r[2]))
            trovati.sort(key=lambda r: -r[0])
            for n, (p, i, perche, legami) in enumerate(trovati[:3]):
                omonimi = sum(1 for r in trovati if r[0] >= p - .5) - 1
                forte = p >= 6 and not any('divers' in m for m in perche) and not omonimi
                out.append({'evento_id': e.pk, 'persona_id': i, 'punti': p, 'forza': 'forte' if forte else 'media' if p >= 4.5 else 'debole',
                            'nella_carta': f'{q["n"]} {q["c"]}'.strip(), 'come': q['chi'], 'nell_albero': f'{per[i]["nomi"]} {per[i]["cognome"]}',
                            'anni': f'{per[i]["nascita_anno"] or "?"}-{per[i]["morte_anno"] or "?"}',
                            'nato_fra': '' if per[i]['nascita_anno'] or not per[i]['nato_fra'] else _fra(*per[i]['nato_fra']), 'mh_id': per[i]['mh_id'], 'motivo': ', '.join(perche),
                            'omonimi': omonimi, 'cog': sorted({cog_di(q['c']), *(cog_di(g) for g in per[i]['grafie'] if g)}),
                            'nota': 'cognome preso dal fascicolo, nella carta non c\'è' if q.get('cognome_dal_fascicolo') else ''})
    cache.set(chiave, (str(segno), out), 6 * 3600)
    return out


def _antenati(pid):
    """La persona e i suoi antenati."""
    su = defaultdict(list)
    fam = {f['id']: (f['partner1_id'], f['partner2_id']) for f in Famiglia.objects.values('id', 'partner1_id', 'partner2_id')}
    for fid, figlio in FiglioFamiglia.objects.values_list('famiglia_id', 'figlio_id'):
        su[figlio] += [g for g in fam.get(fid, ()) if g]
    visti, coda = set(), [pid]
    while coda:
        x = coda.pop()
        if x not in visti:
            visti.add(x)
            coda += su[x]
    return visti


@login_required
@require_GET
def candidati(request):
    """GET ?cognome= &persona_id= &antenati_di=<persona_id> &comune= &forza=forte|media|debole &guardate=1 &limite= &offset=.
    Carte che somigliano a persone dell'albero. È un elenco di proposte: non collega niente."""
    g = request.GET
    t0 = time.time()
    aggiorna_se_serve()
    righe = _candidati(request.user)
    if g.get('cognome'):
        k = cog_di(g['cognome'])
        righe = [r for r in righe if any(sim(k, c) >= .8 for c in r['cog'])]
    if g.get('persona_id'):
        righe = [r for r in righe if r['persona_id'] == _int(g['persona_id'], -1)]
    if g.get('antenati_di'):
        su = _antenati(_int(g['antenati_di'], -1))
        righe = [r for r in righe if r['persona_id'] in su]
    if g.get('forza'):
        righe = [r for r in righe if r['forza'] == g['forza']]
    ev = {e.pk: e for e in Evento.objects.filter(pk__in={r['evento_id'] for r in righe}).select_related('fonte', 'carta__fascicolo').prefetch_related('relazioni__persona')}
    if g.get('comune'):
        ev = {k: e for k, e in ev.items() if g['comune'].lower() in (e.fonte.comune or '').lower()}
    lista = list(ev.values())
    dett = [api._compatto(e, {}) for e in lista]
    arricchisci(lista, dett)
    dett = {d['id']: d for d in dett}
    out, guardate = [], 0
    for r in sorted((r for r in righe if r['evento_id'] in dett), key=lambda r: (-r['punti'], r['evento_id'])):
        d = dett[r['evento_id']]
        usata = any(u['persona_id'] == r['persona_id'] for u in d.get('pagina_gia_usata', []))
        if d['stato'] != 'da guardare' or usata:
            guardate += 1
            if g.get('guardate') != '1':
                continue
        out.append(_pulisci({**{k: v for k, v in r.items() if k != 'cog'}, 'pagina': f'{d["doc_id"]}:{d["pagina"]}', 'comune': d.get('comune'), 'documento': d.get('documento'),
                             'date': d.get('date'), 'fascicolo': (d.get('fascicolo') or {}).get('id'), 'sposi': (d.get('fascicolo') or {}).get('sposi'), 'stato': d['stato'], 'stesso_foglio': d.get('stesso_foglio'), 'copia_di': d.get('copia_di'),
                             'gia_evidenza_di_questa_persona': usata, 'pagina_gia_usata_per': [u['persona'] for u in d.get('pagina_gia_usata', []) if u['persona_id'] != r['persona_id']]}))
    lim, off = _int(g.get('limite'), 100, 1, 500), _int(g.get('offset'), 0, 0)
    return _json({'totale': len(out), 'per_forza': {k: sum(r['forza'] == k for r in out) for k in ('forte', 'media', 'debole')}, 'gia_guardate_escluse': guardate if g.get('guardate') != '1' else 0,
                  'nota': 'proposte, non prove: guardare l\'immagine. omonimi = altre persone dell\'albero con lo stesso punteggio.', 'secondi': round(time.time() - t0, 1),
                  'offset': off, 'candidati': out[off:off + lim]})


# ---------------------------------------------------------------- pagine

@login_required
def fascicoli_pagina(request):
    from .contatti_pagine import CSS, _esc
    from .ui import guscio, tabella
    aggiorna_se_serve()
    dati = []
    for f, _d in _cerca(request.user, {}):
        m = f.matrimonio
        dati.append({'sposo': f'{f.sposo_cognome} {f.sposo_nomi}'.strip(), 'sposo_h': f'<a href="/goocr/claude/fascicoli/{f.chiave}/">{_esc(f"{f.sposo_cognome} {f.sposo_nomi}".strip())}</a>',
                     'sposa': f'{f.sposa_cognome} {f.sposa_nomi}'.strip(), 'comune': f.comune, 'anno': str(f.anno or ''),
                     'matrimonio': (m.data.strftime('%d/%m/%Y') if m.data else str(m.anno or '')) if m else '', 'carte': f.n,
                     'certezza': f.certezza, 'genitori': '; '.join(f'{_di(k)}: {_nome(f.persone[k][0])}' for k in PARENTI if f.persone.get(k)),
                     'non_lette': len(f.non_lette) or '', 'pagine': f'{f.documento_id}:{f.da_pagina}-{f.a_pagina}'})
    tab = tabella([{'k': 'sposo', 'n': 'Sposo', 'h': True}, {'k': 'sposa', 'n': 'Sposa'}, {'k': 'comune', 'n': 'Comune'}, {'k': 'anno', 'n': 'Anno', 'cls': 'num'},
                   {'k': 'matrimonio', 'n': 'Matrimonio', 'tipo': 'data'}, {'k': 'carte', 'n': 'Carte', 'cls': 'num'}, {'k': 'certezza', 'n': 'Certezza'},
                   {'k': 'genitori', 'n': 'Genitori', 'cls': 'wr'}, {'k': 'non_lette', 'n': 'Pagine non lette', 'cls': 'num'}, {'k': 'pagine', 'n': 'Registro e pagine'}], dati, ordina='sposo')
    corpo = (CSS + f'<div class="rq"><div><h1>Fascicoli di matrimonio</h1><p class="small muted">Le carte portate per sposarsi (1806-1815), raccolte per coppia: {len(dati)} fascicoli. '
             'Il raggruppamento è automatico: «probabile» vuol dire che gli indizi sono deboli.</p></div>' + tab + '</div>')
    return guscio(request, 'Fascicoli di matrimonio', 'albero', corpo)


SCRIPT = r"""
(function(){var m=document.getElementById('fa-msg');document.querySelectorAll('.fa-st').forEach(function(s){s.addEventListener('change',function(){
 var c={stato:s.value,autore:document.getElementById('fa').dataset.utente};if(s.value==='non è dei nostri'){c.motivo=prompt('Perché non è dei nostri?')||'';if(!c.motivo){s.value=s.dataset.prima;return}}
 fetch('/goocr/claude/api/eventi/'+s.dataset.id+'/stato',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf(),'X-Elparet-Pagina':'1'},body:JSON.stringify(c)})
 .then(function(r){return r.json().then(function(d){if(!r.ok)throw new Error(d.errore||r.status);s.dataset.prima=s.value;m.textContent='Salvato.'})}).catch(function(e){s.value=s.dataset.prima;m.textContent='Errore: '+e.message})})})})();
"""


@login_required
def fascicolo_pagina(request, chiave):
    from .contatti_pagine import CSS, _esc
    from .ui import guscio, tabella
    f = _uno(request.user, chiave)
    ev, righe = _carte(f)
    dati = []
    for e, r in zip(ev, righe):
        scelte = ''.join(f'<option{" selected" if s == r["stato"] else ""}>{_esc(s)}</option>' for s in STATI_CARTA)
        gen = '; '.join(f'{g["ruolo"]}: {g["nome"]}' for g in r.get('genitori', []))
        dati.append({'pag': r['pagina'], 'pag_h': f'<a href="/goocr/claude/pagina/{e.fonte.parte_id}/">{r["pagina"]}</a>', 'doc': r.get('documento') or '(senza titolo)',
                     'chi': r.get('soggetto', ''), 'e': r.get('intestatario_e', ''), 'data': r.get('date', ''), 'luogo': r.get('luogo_fatto', ''), 'gen': gen,
                     'cert': {'certa': 'certa', 'probabile': 'probabile', 'posizione': 'solo posizione'}.get(e.carta.certezza, ''), 'perche': e.carta.motivo,
                     'usata': '; '.join(dict.fromkeys(u['persona'] for u in r.get('pagina_gia_usata', []))),
                     'stato': r['stato'], 'stato_h': f'<select class="fa-st" data-id="{e.pk}" data-prima="{_esc(r["stato"])}" title="{_esc(r.get("stato_motivo", ""))}">{scelte}</select>'})
    tab = tabella([{'k': 'pag', 'n': 'Pagina', 'cls': 'num', 'h': True}, {'k': 'doc', 'n': 'Carta', 'cls': 'wr'}, {'k': 'chi', 'n': 'Persona', 'cls': 'wr'}, {'k': 'e', 'n': 'Chi è'}, {'k': 'stato', 'n': 'Stato', 'h': True},
                   {'k': 'data', 'n': 'Rilascio e fatto', 'cls': 'wr'}, {'k': 'luogo', 'n': 'Luogo del fatto'}, {'k': 'gen', 'n': 'Genitori', 'cls': 'wr'},
                   {'k': 'cert', 'n': 'Nel fascicolo'}, {'k': 'perche', 'n': 'Perché', 'cls': 'wr'}, {'k': 'usata', 'n': 'Già usata per', 'cls': 'wr'}],
                  dati, ordina='pag')
    m = f.matrimonio
    voci = [(_di(k).capitalize(), ' / '.join(_nome(q) for q in f.persone[k][:3])) for k in PARENTI if f.persone.get(k)]
    voci.append(('Matrimonio', (f'<a href="/archivio/evento/{m.pk}/">{m.data.strftime("%d/%m/%Y") if m.data else m.anno}</a>, da {"atto" if m.origine == "Atto" else "indice"}, abbinamento {f.matrimonio_certezza}') if m else 'atto non trovato'))
    voci.append(('Raggruppamento', f'{f.certezza}: {_esc(f.motivo)}'))
    voci.append(('Registro', f'{_esc(f.documento.name)}, pagine {f.da_pagina}-{f.a_pagina}'))
    if f.non_lette:
        voci.append(('Pagine mai lette', ', '.join(map(str, f.non_lette))))
    if f.senza_carte:
        voci.append(('Pagine di continuazione', ', '.join(map(str, f.senza_carte))))
    html = {'Matrimonio', 'Raggruppamento', 'Registro'}
    griglia = ''.join(f'<div class="k">{_esc(k)}</div><div>{v if k in html else _esc(v)}</div>' for k, v in voci)
    corpo = (CSS + f'<div class="rq" id="fa" data-utente="{_esc(request.user.username)}"><div><p class="small"><a href="/goocr/claude/fascicoli/">Fascicoli di matrimonio</a></p>'
             f'<h1>{_esc(f.sposo_nomi)} {_esc(f.sposo_cognome)} × {_esc(f.sposa_nomi)} {_esc(f.sposa_cognome)}</h1><p class="small muted">{_esc(f.comune)}, {f.anno or ""}. <span id="fa-msg"></span></p></div>'
             f'<div class="grid">{griglia}</div>' + tab + '</div>')
    return guscio(request, 'Fascicolo', 'albero', corpo, SCRIPT)
