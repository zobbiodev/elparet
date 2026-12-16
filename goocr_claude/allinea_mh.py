"""elParet: ciò che MyHeritage ha di diverso da elParet, campo per campo, rispetto all'ultimo GEDCOM esportato. Solo lettura:
non scrive nell'albero, non mette niente in coda. L'elenco si ricalcola a ogni apertura.

Il GEDCOM si conserva quando si lancia importa_albero con --confronta o --applica (media/elparet_albero/ultimo.ged; quello di prima
diventa precedente.ged). Il penultimo serve a capire CHI ha cambiato il dato: se MyHeritage è cambiato fra i due file ed elParet ha
ancora il valore vecchio, il più nuovo è MyHeritage e non va sovrascritto.

Verso: «elparet» = il valore di elParet è più nuovo, da portare su MyHeritage; «myheritage» = il più nuovo è là, o in elParet manca;
«da guardare» = cambiato da tutte e due le parti, o non si sa chi."""
import datetime
import hashlib
import json
import os
import re

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.utils import timezone

from .api import _json

CARTELLA = os.path.join(settings.MEDIA_ROOT, 'elparet_albero')
ULTIMO, PRECEDENTE, INFO = (os.path.join(CARTELLA, x) for x in ('ultimo.ged', 'precedente.ged', 'ultimo.json'))
CAMPI = (('cognome', 'Cognome'), ('nomi', 'Nome'), ('sesso', 'Sesso'), ('nascita', 'Data di nascita'), ('nascita_luogo', 'Luogo di nascita'),
         ('morte', 'Data di morte'), ('morte_luogo', 'Luogo di morte'))
ETICHETTE = dict(CAMPI, matrimonio='Data di matrimonio', matrimonio_luogo='Luogo di matrimonio')
DATE = ('nascita', 'morte', 'matrimonio')
VERSO = {'elparet': 'da portare su MyHeritage', 'myheritage': 'più nuovo su MyHeritage', 'da guardare': 'da guardare'}
_LETTI = {}


def info():
    try:
        return json.load(open(INFO))
    except (OSError, ValueError):
        return {}


def registra(testo, quando=None, nome=''):
    """Conserva il GEDCOM come «ultimo». Un file più vecchio di quello conservato non lo sostituisce. Ritorna vero se è nuovo."""
    quando = float(quando or timezone.now().timestamp())
    impronta, i = hashlib.sha1(testo.encode()).hexdigest(), info()
    if i and (impronta == i.get('impronta') or quando < i.get('quando', 0)):
        return False
    os.makedirs(CARTELLA, exist_ok=True)
    if os.path.exists(ULTIMO):
        os.replace(ULTIMO, PRECEDENTE)
    with open(ULTIMO + '.tmp', 'w', encoding='utf-8') as f:
        f.write(testo)
    os.replace(ULTIMO + '.tmp', ULTIMO)
    json.dump({'impronta': impronta, 'quando': quando, 'nome': nome}, open(INFO, 'w'))
    return True


def _leggi(percorso):
    """{mh_id: campi}, {codice famiglia: (data, luogo)} del GEDCOM; in memoria finché il file non cambia."""
    from .albero_gedcom import _campi_persona, leggi
    if not os.path.exists(percorso):
        return {}, {}
    chiave = (os.path.getmtime(percorso), os.path.getsize(percorso))
    if _LETTI.get(percorso, (None,))[0] != chiave:
        g = leggi(open(percorso, encoding='utf-8').read())
        per = {}
        for p in g['ind'].values():
            c = _campi_persona(p)
            per[c['mh_id']] = {k: c[k] for k, _ in CAMPI}
        fam = {x: {'matrimonio': f['marr'].get('DATE') or '', 'matrimonio_luogo': f['marr'].get('PLAC') or ''} for x, f in g['fam'].items()}
        _LETTI[percorso] = (chiave, per, fam)
    return _LETTI[percorso][1:]


def mostra(campo, v):
    from .api_albero import data_it
    return (data_it(v) if campo in DATE else (v or '')).strip()


def uguale(campo, a, b):
    n = lambda v: re.sub(r'\s+', ' ', mostra(campo, v)).lower()
    if campo in DATE:
        z = lambda v: re.sub(r'\b(\d)/', r'0\1/', n(v))
        return z(a) == z(b)
    return n(a) == n(b)


def su_myheritage(mh, campo):
    """Il valore nell'ultimo GEDCOM; None se il profilo non c'è."""
    c = _leggi(ULTIMO)[0].get(str(mh))
    return None if c is None else c[campo]


def matrimonio_su_myheritage(f):
    """La data di matrimonio nell'ultimo GEDCOM; None se la coppia non c'è."""
    c = _leggi(ULTIMO)[1].get(f.gedcom_id) if f.gedcom_id else None
    return None if c is None else c['matrimonio']


def verso(campo, el, mh, prima, nostro, toccata):
    """Chi ha il valore più nuovo. prima = valore nel GEDCOM precedente (None se non c'era)."""
    if not (el or '').strip():
        return 'myheritage'
    if nostro:
        return 'elparet'
    if prima is not None and not uguale(campo, prima, mh):           # MyHeritage è cambiato fra i due export
        return 'myheritage' if uguale(campo, prima, el) else 'da guardare'
    return 'elparet' if toccata else 'da guardare'


def _atti(ids):
    """{persona: [(tipo evento, testo della fonte, data)]}: gli atti in cui la persona è il soggetto."""
    from .excel import RUOLO_PRINCIPALE
    from .libro_fonti import cita, data_evento
    from .models import Evidenza
    out = {}
    for e in (Evidenza.objects.filter(persona_id__in=ids, tipo='atto', annullata=False, evento__isnull=False).exclude(certezza='ipotesi')
              .select_related('evento__fonte', 'persona_atto').prefetch_related('evento__verifiche')):
        ruolo = e.ruolo or (e.persona_atto.ruolo if e.persona_atto_id else '')
        if e.evento.tipo != 'Matrimonio' and ruolo != RUOLO_PRINCIPALE.get(e.evento.tipo):
            continue
        f = e.evento.fonte
        d, certa = data_evento(e.evento)
        out.setdefault(e.persona_id, []).append((e.evento.tipo, f'{cita(e.evento)} (doc {f.documento_id}{f":{f.pagina}" if f.pagina else ""})', d, certa))
    return out


def _fonte(campo, atti):
    tipi = {'nascita': ('Nascita', 'Battesimo'), 'morte': ('Morte', 'Sepoltura'), 'matrimonio': ('Matrimonio',)}.get(campo.split('_')[0])
    return '; '.join(dict.fromkeys(
        t + (f', {"" if certa else "registrato "}{d.strftime("%d/%m/%Y")}' if d and campo in DATE else '')
        for tipo, t, d, certa in atti if (tipi is None and tipo != 'Matrimonio') or (tipi and tipo in tipi)))


def _lavori(da):
    """(mh_id, campo) → stato, per i lavori aperti e per quelli fatti dopo l'ultimo GEDCOM (che non li può ancora mostrare)."""
    from django.db.models import Q
    from .models import LavoroMH
    out = {}
    for x in LavoroMH.objects.filter(Q(stato__in=('da fare', 'in corso')) | Q(stato='fatto', aggiornato__gt=da)).filter(azione__in=('compila_campo', 'cambia_data')):
        c = x.campo.lower()
        luogo, base = 'luogo' in c, next((k for k in ('nascita', 'morte', 'matrimonio', 'cognome', 'nom', 'sesso') if k in c), '')
        k = {'nom': 'nomi'}.get(base, base) + ('_luogo' if luogo else '')
        con = re.fullmatch(r'matrimonio con (\d+)', c)          # matrimonio: conta la coppia, da qualunque dei due profili
        out[(frozenset((x.profilo_mh, con.group(1))) if con else x.profilo_mh, k)] = f'lavoro {x.pk}: {x.stato}' + (', si conferma col prossimo GEDCOM' if x.stato == 'fatto' else '')
    return out


def differenze():
    """Le differenze fra elParet e l'ultimo GEDCOM: una riga per campo."""
    from .albero_gedcom import _toccata, campi_di_elparet
    from .models import Famiglia, PersonaAlbero
    per, fam = _leggi(ULTIMO)
    if not per:
        return None
    per0, fam0 = _leggi(PRECEDENTE)
    righe = []

    def confronta(a, o, campi, mh, prima, coniuge=None):
        nostri, toccata = campi_di_elparet(o), _toccata(o)
        for k in campi:
            el = getattr(o, k) or ''
            if not uguale(k, el, mh[k]):
                righe.append({'persona_id': a.pk, 'mh_id': a.mh_id, 'nome': f'{a.nomi} {a.cognome}'.strip() or '(senza nome)', 'campo': k,
                              'su_myheritage': mostra(k, mh[k]), 'in_elparet': mostra(k, el),
                              **({'coniuge_mh': coniuge.mh_id, 'coniuge': f'{coniuge.nomi} {coniuge.cognome}'.strip()} if coniuge else {}),
                              'verso': verso(k, el, mh[k], prima[k] if prima else None, k in nostri, toccata)})
    for a in PersonaAlbero.objects.filter(mh_id__in=list(per)).defer('note'):
        confronta(a, a, [k for k, _ in CAMPI], per[a.mh_id], per0.get(a.mh_id))
    for f in Famiglia.objects.filter(gedcom_id__in=list(fam)).select_related('partner1', 'partner2'):
        a = next((p for p in (f.partner1, f.partner2) if p and p.mh_id), None)
        if a:
            o = f.partner2 if a.pk == f.partner1_id else f.partner1
            confronta(a, f, ('matrimonio', 'matrimonio_luogo'), fam[f.gedcom_id], fam0.get(f.gedcom_id), o)
    atti = _atti({r['persona_id'] for r in righe})
    lav = _lavori(datetime.datetime.fromtimestamp(info()['quando'], datetime.timezone.utc))
    for r in righe:
        r['fonte'] = _fonte(r['campo'], atti.get(r['persona_id'], []))
        r['in_coda'] = lav.get((frozenset((r['mh_id'], r['coniuge_mh'])) if r.get('coniuge_mh') else r['mh_id'], r['campo']), '')
    ordine = list(VERSO)
    righe.sort(key=lambda r: (ordine.index(r['verso']), r['nome'].split()[-1], r['nome'], r['persona_id']))
    return righe


def _quando():
    i = info()
    return timezone.localtime(datetime.datetime.fromtimestamp(i['quando'], datetime.timezone.utc)).strftime('%d/%m/%Y %H:%M') if i else ''


@login_required
def api_allineare(request):
    """GET ?verso=elparet|myheritage|da guardare &campo= &mh_id=. Differenze fra elParet e l'ultimo GEDCOM di MyHeritage. È un elenco,
    non un ordine: ciò che va su MyHeritage passa dalla coda (le date con cambia_data, le propone il Ricercatore)."""
    righe = differenze()
    if righe is None:
        return _json({'gedcom': '', 'totale': 0, 'differenze': [], 'nota': 'nessun GEDCOM conservato: importa_albero <file> --confronta'})
    for k in ('verso', 'campo', 'mh_id'):
        if request.GET.get(k):
            righe = [r for r in righe if r[k] == request.GET[k]]
    return _json({'gedcom': _quando(), 'totale': len(righe), 'persone': len({r['mh_id'] for r in righe}),
                  'nota': 'fotografia del GEDCOM: ciò che è stato corretto su MyHeritage dopo quella data compare ancora, fino al prossimo export. '
                          'Prima di scrivere controlla che sul profilo ci sia ancora «su_myheritage». Le date si correggono con l\'azione cambia_data della coda, che propone il Ricercatore.',
                  'differenze': [{**r, 'campo_nome': ETICHETTE[r['campo']]} for r in righe]})


@login_required
def allineare_pagina(request):
    from .contatti_pagine import CSS, _esc
    from .ui import guscio, tabella
    righe = differenze()
    if righe is None:
        corpo = CSS + '<div class="rq"><h1>Da allineare con MyHeritage</h1><p>Nessun GEDCOM conservato: si registra col prossimo confronto.</p></div>'
        return guscio(request, 'Da allineare', 'albero', corpo)
    dati = [{'verso': VERSO[r['verso']], 'nome': r['nome'],
             'nome_h': f'<a href="/goocr/claude/persona/{r["persona_id"]}/">{_esc(r["nome"])}</a>', 'mh': r['mh_id'], 'campo': ETICHETTE[r['campo']] + (f' con {r["coniuge"]}' if r.get('coniuge') else ''),
             'su_mh': r['su_myheritage'] or '(vuoto)', 'qui': r['in_elparet'] or '(vuoto)', 'fonte': r['fonte'], 'coda': r['in_coda']} for r in righe]
    conta = {v: len({r['mh_id'] for r in righe if r['verso'] == v}) for v in VERSO}
    tab = tabella([{'k': 'nome', 'n': 'Persona', 'h': True}, {'k': 'mh', 'n': 'Profilo MH'}, {'k': 'verso', 'n': 'Cosa fare'}, {'k': 'campo', 'n': 'Dato'},
                   {'k': 'su_mh', 'n': 'Su MyHeritage', 'cls': 'wr'}, {'k': 'qui', 'n': 'In elParet', 'cls': 'wr'},
                   {'k': 'fonte', 'n': 'Atto', 'cls': 'wr'}, {'k': 'coda', 'n': 'In coda', 'cls': 'wr'}], dati, ordina='verso', fisse=1)
    corpo = (CSS + '<div class="rq"><div><h1>Da allineare con MyHeritage</h1><p class="small muted">Confronto con il GEDCOM del ' + _quando() +
             f': {conta["elparet"]} persone da portare su MyHeritage, {conta["myheritage"]} con un dato più nuovo là, {conta["da guardare"]} da guardare. '
             'Le correzioni fatte su MyHeritage dopo quella data compaiono ancora, fino al prossimo export. È solo un elenco: non scrive niente. '
             '<a href="/goocr/claude/lavori/">Coda dell\'agente del browser</a></p></div>' + tab + '</div>')
    return guscio(request, 'Da allineare', 'albero', corpo)
