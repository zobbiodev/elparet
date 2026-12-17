"""elParet: lo stesso foglio fotografato in più registri di allegati.
Il confronto è fra le immagini (stesse macchie, stessa scrittura), non fra le letture: due copie scritte a mano dello stesso atto non sono lo stesso foglio."""
import hashlib
from collections import defaultdict
from itertools import combinations

from .fascicoli import carta_da, cog_di, sim, sim_nomi

MINIMO = 100                                                       # punti in comune: lo stesso foglio ne ha da 126 in su, lo stesso timbro di un notaio fino a 79


def registri_da_confrontare():
    """Coppie di registri di allegati dello stesso progetto e dello stesso anno."""
    import re
    from core.models import Document
    from .models import Evento
    gruppi = defaultdict(list)
    for d in Document.objects.filter(pk__in=Evento.objects.filter(tipo='Allegato').values('fonte__documento')).order_by('pk'):
        m = re.search(r'(?<!\d)(1[5-9]\d\d)(?!\d)', d.name)
        if m:
            gruppi[d.project_id, m.group(1)].append(d)
    return [c for g in gruppi.values() for c in combinations(g, 2)]


def _tratti(parte):
    import cv2
    import numpy as np
    with open(parte.image.path, 'rb') as fh:
        segno = hashlib.md5(fh.read()).hexdigest()
    im = cv2.imread(parte.image.path, cv2.IMREAD_REDUCED_GRAYSCALE_4)
    if im is None:
        return segno, None, None
    k = 900 / max(im.shape)
    kp, d = cv2.SIFT_create(1200).detectAndCompute(cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), None)
    if d is None or len(kp) < 20:
        return segno, None, None
    return segno, np.float32([q.pt for q in kp]), np.sqrt(d / (d.sum(1, keepdims=True) + 1e-6)).astype('float32')


def in_comune(a, b):
    """Quanti punti delle due immagini si sovrappongono con un solo spostamento, senza deformare."""
    import cv2
    import numpy as np
    if a[0] == b[0]:
        return 9999
    if a[1] is None or b[1] is None:
        return 0
    ok = [c[0] for c in cv2.BFMatcher(cv2.NORM_L2).knnMatch(a[2], b[2], k=2) if len(c) == 2 and c[0].distance < .75 * c[1].distance]
    if len(ok) < MINIMO:
        return 0
    pa, pb = a[1][[x.queryIdx for x in ok]], b[1][[x.trainIdx for x in ok]]
    m, dentro = cv2.estimateAffinePartial2D(pa, pb, ransacReprojThreshold=5)
    if m is None or not .75 <= float(np.hypot(m[0, 0], m[1, 0])) <= 1.33:    # i fogli bianchi: tutto finisce su un punto solo
        return 0
    v = dentro.ravel().astype(bool)
    return len(np.unique(np.round(pb[v] / 4), axis=0)) if v.mean() > .5 else 0


def confronta(da, a, tratti):
    """[(punti, parte, parte)] dei fogli uguali fra due registri, ognuno una volta sola."""
    for d in (da, a):
        if d.pk not in tratti:
            tratti[d.pk] = [(p.pk, _tratti(p)) for p in d.parts.order_by('order')]
    prove = sorted(((in_comune(x, y), i, j) for i, x in tratti[da.pk] for j, y in tratti[a.pk]), reverse=True)
    presi, out = set(), []
    for n, i, j in prove:
        if n < MINIMO:
            break
        if i not in presi and j not in presi:
            presi |= {i, j}
            out.append((n, i, j))
    return out


def ricostruisci_copie(racconta=lambda s: None):
    """Rifà l'elenco dei fogli doppi di tutti gli allegati."""
    from django.db import transaction
    from .models import FoglioDoppio
    import cv2
    cv2.setNumThreads(4)                                           # senza, prende tutto il processore
    capo, punti, tratti = {}, {}, {}

    def radice(x):
        while capo.get(x, x) != x:
            x = capo[x]
        return x
    for da, a in registri_da_confrontare():
        trovati = confronta(da, a, tratti)
        racconta(f'{da.pk} {da.name} / {a.pk} {a.name}: {len(trovati)} fogli uguali')
        for n, i, j in trovati:
            ri, rj = sorted((radice(i), radice(j)))
            capo.setdefault(ri, ri)
            capo[rj] = ri
            for x in (i, j):
                capo.setdefault(x, ri)
                punti[x] = max(punti.get(x, 0), n)
    with transaction.atomic():
        FoglioDoppio.objects.all().delete()
        FoglioDoppio.objects.bulk_create(FoglioDoppio(parte_id=x, gruppo=radice(x), punti=n) for x, n in sorted(punti.items()))
    return len(punti)


# ---------------------------------------------------------------- dalle pagine alle carte

def _somiglia(a, b):
    """Quanto due letture dello stesso foglio sembrano la stessa carta."""
    if a['tipo'] != b['tipo'] and 'altro' not in (a['tipo'], b['tipo']):
        return 0
    p = 1.0 if a['tipo'] == b['tipo'] else 0
    if a['data'] and b['data']:
        p += 1 if a['data'] == b['data'] else .5 if abs((a['data'] - b['data']).days) < 3 else 0
    if a['numero'] and a['numero'] == b['numero']:
        p += .5
    uguali = tutte = 0
    for r in ('Intestatario', 'Sposo', 'Sposa', 'Padre', 'Madre'):
        aa, bb = ([q for q in c['persone'] if q['ruolo'] == r] for c in (a, b))
        if aa and bb:
            tutte += 1
            uguali += max((sim_nomi(x['n'], y['n']) or 0) * (1 if not x['c'] or not y['c'] or sim(cog_di(x['c']), cog_di(y['c'])) >= .6 else .5) for x in aa for y in bb)
    return p + (3 * uguali / tutte if tutte else 0)


def copie_di(parti=None):
    """({parte: [altre parti dello stesso foglio]}, {evento: [eventi che sono la stessa carta]}). Senza parti: tutte."""
    from .models import Evento, FoglioDoppio
    tutti = FoglioDoppio.objects.all()
    if parti is not None:
        tutti = tutti.filter(gruppo__in=FoglioDoppio.objects.filter(parte__in=parti).values('gruppo'))
    gruppi = defaultdict(list)
    for x, g in tutti.values_list('parte', 'gruppo'):
        gruppi[g].append(x)
    fogli = {x: [y for y in g if y != x] for g in gruppi.values() for x in g}
    if not fogli:
        return {}, {}
    per = defaultdict(list)
    for e in Evento.objects.filter(tipo='Allegato', fonte__parte__in=list(fogli)).select_related('fonte').prefetch_related('relazioni__persona').order_by('pk'):
        per[e.fonte.parte_id].append((e, carta_da(e)))
    carte = defaultdict(list)
    for g in gruppi.values():
        for x, y in combinations(g, 2):
            prove = sorted(((_somiglia(a, b), i, j) for i, (_e, a) in enumerate(per[x]) for j, (_f, b) in enumerate(per[y])), key=lambda t: (-t[0], t[1], t[2]))
            pi, pj = set(), set()
            for p, i, j in prove:
                if p < 2.2:
                    break
                if i not in pi and j not in pj:
                    pi.add(i)
                    pj.add(j)
                    carte[per[x][i][0].pk].append(per[y][j][0])
                    carte[per[y][j][0].pk].append(per[x][i][0])
    return fogli, dict(carte)
