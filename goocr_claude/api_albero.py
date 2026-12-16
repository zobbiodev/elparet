"""elParet: persone e famiglie dell'albero dentro elParet (API /goocr/claude/api/persone, famiglie, evidenze).

elParet è l'archivio di riferimento: MyHeritage resta per Smart Match, DNA e contatti. Il GEDCOM di MyHeritage si importa
una volta sola (comando `importa_albero`); dopo, un nuovo GEDCOM si può solo CONFRONTARE, mai sovrascrivere.

Modello (GEDCOM minimo): PersonaAlbero, Famiglia (partner1, partner2, matrimonio) con FiglioFamiglia, NomeAlternativo,
Evidenza (persona ↔ atto dell'archivio, o indizio esterno), Ipotesi. Ogni legame ha una certezza: documentato, dedotto,
ipotesi (vuoto = importato da MyHeritage, ancora da valutare). Le date: testo originale + data e anno normalizzati;
a schermo sempre GG/MM/AAAA. Niente cancellazioni via API: un'evidenza sbagliata si annulla (resta la traccia).
"""
import re
from datetime import date

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import api
from .api import _corpo, _errore, _int, _json, _pulisci
from .models import (CERTEZZE_LEGAME, Evento, Evidenza, Famiglia, FiglioFamiglia, Ipotesi, NomeAlternativo, Persona,
                     PersonaAlbero)

MESI_GED = {m: i for i, m in enumerate(('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'), 1)}
CAMPI_PERSONA = ('cognome', 'nomi', 'sesso', 'nascita_luogo', 'morte_luogo', 'professione', 'domicilio', 'soprannome', 'mh_id', 'note')
IMPOSTAZIONI_VUOTE = {'verita': 'myheritage', 'radice_gedcom': '', 'nome_radice': '', 'curatore': '', 'sito_myheritage': '', 'nome_albero_myheritage': '',
                      'data_import': ''}


def impostazioni():
    """Dati personali dell'albero, FUORI dal repository (che è pubblico): media/elparet_albero/impostazioni.json.
    radice_gedcom = @I…@ della persona da cui si contano gli antenati; sito_myheritage = id del sito nei link ai profili.
    verita = chi comanda fra MyHeritage ed elParet: 'myheritage' (migrazione in corso: un GEDCOM nuovo si applica, tranne le
    voci cambiate in elParet) oppure 'elparet' (elParet è la fonte: un GEDCOM si confronta e si applica solo voce per voce)."""
    import json
    import os
    from django.conf import settings
    try:
        with open(os.path.join(settings.MEDIA_ROOT, 'elparet_albero', 'impostazioni.json'), encoding='utf-8') as f:
            return {**IMPOSTAZIONI_VUOTE, **json.load(f)}
    except (OSError, ValueError):
        return dict(IMPOSTAZIONI_VUOTE)


def url_mh(mh_id):
    sito = impostazioni()['sito_myheritage']
    return f'https://www.myheritage.it/profile-{sito}-{mh_id}/x' if sito and mh_id else ''


# ---------------------------------------------------------------- date

def data_gedcom(testo):
    """«23 APR 1813» → (date, 1813); «ABT 1800», «BET 1800 AND 1810», «1813» → (None, anno)."""
    t = (testo or '').strip().upper()
    m = re.fullmatch(r'(\d{1,2}) ([A-Z]{3}) (\d{4})', t)
    if m and m.group(2) in MESI_GED:
        try:
            return date(int(m.group(3)), MESI_GED[m.group(2)], int(m.group(1))), int(m.group(3))
        except ValueError:
            pass
    a = re.search(r'\b(1[0-9]{3}|20[0-9]{2})\b', t)
    return None, int(a.group(1)) if a else None


def data_libera(testo):
    """GG/MM/AAAA, AAAA-MM-GG, AAAA o testo GEDCOM → (date, anno). Il testo originale si conserva a parte."""
    t = (testo or '').strip()
    m = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{4})', t)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))), int(m.group(3))
        except ValueError:
            return None, int(m.group(3))
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), int(m.group(1))
        except ValueError:
            return None, int(m.group(1))
    return data_gedcom(t)


PREFISSI = (('ABT', 'circa'), ('EST', 'circa'), ('CAL', 'circa'), ('BEF', 'prima del'), ('AFT', 'dopo il'),
            ('FROM', 'dal'), ('TO', 'al'), ('BET', 'tra'), ('AND', 'e'), ('INT', ''))


def data_it(testo):
    """«ABT 1767» → «circa 1767», «BET 1800 AND 1810» → «tra 1800 e 1810», «23 APR 1813» → «23/04/1813»."""
    t = (testo or '').strip()
    out = []
    for parola in t.split():
        out.append(dict(PREFISSI).get(parola.upper(), parola))
    t = ' '.join(x for x in out if x)
    def _gma(m):
        return f'{int(m.group(1)):02d}/{MESI_GED[m.group(2).upper()]:02d}/{m.group(3)}'
    t = re.sub(r'\b(\d{1,2}) ([A-Za-z]{3}) (\d{4})\b', lambda m: _gma(m) if m.group(2).upper() in MESI_GED else m.group(0), t)
    t = re.sub(r'\b([A-Za-z]{3}) (\d{4})\b', lambda m: f'{MESI_GED[m.group(1).upper()]:02d}/{m.group(2)}' if m.group(1).upper() in MESI_GED else m.group(0), t)
    return t


def gg(d, anno=None, testo=''):
    if d:
        return d.strftime('%d/%m/%Y')
    if testo:
        return data_it(testo)
    return str(anno) if anno else ''


# ---------------------------------------------------------------- persone: JSON

def nome(a):
    return f'{a.nomi} {a.cognome}'.strip() or '(senza nome)'


def breve(a):
    if a is None:
        return None
    return _pulisci({'id': a.pk, 'nome': nome(a), 'sesso': a.sesso,
                     'nascita': gg(a.nascita_data, a.nascita_anno, a.nascita), 'morte': gg(a.morte_data, a.morte_anno, a.morte),
                     'mh_id': a.mh_id, 'vivente': a.vivente or None, 'origine': a.origine if a.origine != 'myheritage' else None,
                     'stato_mh': a.stato_mh})


def _famiglie_di(a):
    return Famiglia.objects.filter(Q(partner1=a) | Q(partner2=a)).select_related('partner1', 'partner2').prefetch_related('figli__figlio')


def _genitori(a):
    out = []
    for ff in a.famiglie_origine.select_related('famiglia__partner1', 'famiglia__partner2'):
        f = ff.famiglia
        out.append(_pulisci({'famiglia_id': f.pk, 'certezza': ff.certezza, 'padre': breve(f.partner1), 'madre': breve(f.partner2),
                             'fratelli': [breve(x.figlio) for x in f.figli.select_related('figlio').order_by('ordine', 'pk') if x.figlio_id != a.pk]}))
    return out


def evidenza_json(ev):
    d = {'id': ev.pk, 'tipo': ev.tipo, 'etichetta': ev.etichetta, 'certezza': ev.certezza, 'ruolo': ev.ruolo, 'nota': ev.nota,
         'titolo': ev.titolo, 'url': ev.url, 'testo': ev.testo[:300] if ev.testo else '', 'autore': ev.autore,
         'annullata': ev.annullata or None}
    e = ev.evento
    if e is not None:
        f = e.fonte
        n = f.parte.order + 1 if f.parte_id else f.pagina
        d.update({'evento_id': e.pk, 'evento': f'{e.tipo} {gg(e.data, e.anno, e.data_testo)}', 'comune': f.comune,
                  'registro': f.registro or (f.documento.name if f.documento_id else ''), 'doc_id': f.documento_id,
                  'pagina': n, 'n_atto': e.numero_atto, 'verificato': e.corretto_a_mano or None,
                  'come_scritto': api._nome_persona(ev.persona_atto) if ev.persona_atto_id else None,
                  'ritaglio': f'/goocr/claude/api/img/evento/{e.pk}' if f.parte_id else
                              (f'/goocr/claude/api/img/{f.documento_id}/{n}' if n else ''),
                  'esporta': f'{f.documento_id}:{n}:atto{e.numero_atto}' if e.numero_atto and n else f'{f.documento_id}:{n}'})
    return _pulisci(d)


def scheda(a):
    fam = []
    for f in _famiglie_di(a):
        altro = f.partner2 if f.partner1_id == a.pk else f.partner1
        fam.append(_pulisci({'famiglia_id': f.pk, 'coniuge': breve(altro), 'certezza': f.certezza,
                             'matrimonio': gg(f.matrimonio_data, f.matrimonio_anno, f.matrimonio), 'matrimonio_luogo': f.matrimonio_luogo,
                             'figli': [_pulisci({**(breve(x.figlio) or {}), 'certezza': x.certezza}) for x in
                                       sorted(f.figli.all(), key=lambda x: (x.ordine, x.figlio.nascita_anno or 9999, x.pk))],
                             'note': f.note}))
    evid = list(a.evidenze.select_related('evento__fonte__parte', 'evento__fonte__documento', 'persona_atto')
                .order_by('annullata', 'tipo', 'evento__anno', 'pk'))
    return _pulisci({
        'id': a.pk, 'cognome': a.cognome, 'nomi': a.nomi, 'sesso': a.sesso, 'soprannome': a.soprannome,
        'nascita': {'data': gg(a.nascita_data, a.nascita_anno), 'testo': a.nascita, 'luogo': a.nascita_luogo},
        'morte': {'data': gg(a.morte_data, a.morte_anno), 'testo': a.morte, 'luogo': a.morte_luogo},
        'professione': a.professione, 'domicilio': a.domicilio, 'vivente': a.vivente, 'note': a.note,
        'mh_id': a.mh_id, 'myheritage': url_mh(a.mh_id), 'origine': a.origine, 'stato_mh': a.stato_mh,
        'proprieta': a.proprieta or None,
        'nomi_alternativi': [_pulisci({'id': n.pk, 'cognome': n.cognome, 'nomi': n.nomi, 'tipo': n.tipo, 'evento_id': n.evento_id, 'nota': n.nota})
                             for n in a.nomi_alternativi.all()],
        'genitori': _genitori(a), 'famiglie': fam,
        'evidenze_atti': [evidenza_json(e) for e in evid if e.tipo == 'atto'],
        'indizi': [evidenza_json(e) for e in evid if e.tipo != 'atto'],
        'ipotesi': [api.ipotesi_json(i) for i in api._ipotesi_di(a)],
        'pagina': f'/goocr/claude/persona/{a.pk}/',
    })


# ---------------------------------------------------------------- scrittura

def _certezza(v, campo='certezza'):
    if v in (None, ''):
        return ''
    if v not in CERTEZZE_LEGAME:
        raise ValueError(f'{campo}: una di {", ".join(CERTEZZE_LEGAME)}')
    return v


def aggiorna_persona(a, d):
    """Scrive i campi dati. nascita/morte: GG/MM/AAAA, AAAA o testo dell'atto (il testo resta com'è, la data si ricava)."""
    for k in CAMPI_PERSONA:
        if k in d:
            setattr(a, k, str(d[k] or '').strip()[:300] if k != 'note' else str(d[k] or ''))
    for ev in ('nascita', 'morte'):
        if ev in d:
            testo = str(d[ev] or '').strip()
            dt, anno = data_libera(testo)
            setattr(a, ev, testo[:200])
            setattr(a, f'{ev}_data', dt)
            setattr(a, f'{ev}_anno', anno)
    if 'vivente' in d:
        a.vivente = None if d['vivente'] is None else bool(d['vivente'])
    if a.sesso and a.sesso not in ('M', 'F', 'U'):
        raise ValueError('sesso: M, F o U (sconosciuto)')
    if not a.origine:
        a.origine = 'elparet'
    if a.origine == 'elparet' and not a.mh_id and not a.stato_mh:
        a.stato_mh = 'da caricare'                      # nata in elParet: va creata su MyHeritage (coda: crea_persona)
    if a.mh_id and a.stato_mh == 'da caricare':
        a.stato_mh = 'caricata'
    a.save()
    return a


def aggiungi_evidenza(a, d, user, autore):
    """{evento_id + ruolo | persona_atto_id, tipo: atto|indizio, certezza, nota, etichetta, titolo, url, testo}."""
    tipo = d.get('tipo') or ('atto' if d.get('evento_id') or d.get('persona_atto_id') else 'indizio')
    if tipo not in ('atto', 'indizio'):
        raise ValueError('tipo: atto o indizio')
    ev = pa = None
    ruolo = ''
    if d.get('persona_atto_id'):
        pa = Persona.objects.filter(pk=_int(d['persona_atto_id'], -1), evento__in=api._eventi_utente(user)).first()
        if pa is None:
            raise ValueError('persona_atto_id: persona non trovata negli atti')
        ev = pa.evento
    elif d.get('evento_id'):
        ev = api._evento(user, _int(d['evento_id'], -1))
        if d.get('ruolo'):
            pa = api._persona_per_ruolo(ev, str(d['ruolo']))
            if pa is None:
                presenti = sorted({r.ruolo + (f':{r.ordine}' if r.ordine > 1 else '') for r in ev.relazioni.all()})
                raise ValueError(f'nessuna persona «{d["ruolo"]}» nell\'evento {ev.pk} (ruoli presenti: {", ".join(presenti)})')
    elif tipo == 'atto':
        raise ValueError('un\'evidenza di tipo atto vuole evento_id (+ ruolo) o persona_atto_id')
    if pa is not None:
        ruolo = pa.relazioni.values_list('ruolo', flat=True).first() or ''
    if ev is not None:
        gia = Evidenza.objects.filter(persona=a, evento=ev, persona_atto=pa, annullata=False).first()
        if gia:
            return gia, False
    etichetta = d.get('etichetta') or ('atto' if tipo == 'atto' else 'src')
    if etichetta not in Evidenza.ETICHETTE:
        raise ValueError(f'etichetta: una di {", ".join(Evidenza.ETICHETTE)}')
    e = Evidenza.objects.create(persona=a, evento=ev, persona_atto=pa, ruolo=ruolo, tipo=tipo,
                                certezza=_certezza(d.get('certezza')), etichetta=etichetta, titolo=str(d.get('titolo') or '')[:300],
                                url=str(d.get('url') or '')[:500], testo=str(d.get('testo') or ''), nota=str(d.get('nota') or ''),
                                autore=autore, origine='elparet')
    return e, True


def _autore(d, request):
    return str(d.get('verificato_da') or d.get('autore') or request.user.username)[:100]


def _persona(pk):
    a = PersonaAlbero.objects.filter(pk=pk).first()
    if a is None:
        raise Http404
    return a


# ---------------------------------------------------------------- viste

@login_required
def persone(request):
    """GET ricerca: cognome (varianti), nome, mh_id, origine (elparet|myheritage), stato_mh (da caricare|caricata), senza_mh=1,
    nato_da, nato_a, senza_evidenze=1, ipotesi=stato, limite, offset.
    POST crea o aggiorna: {id? | mh_id?, cognome, nomi, sesso, nascita, nascita_luogo, morte, morte_luogo, professione,
    domicilio, soprannome, vivente, note}."""
    if request.method == 'POST':
        d = _corpo(request)
        if not d:
            return _errore('JSON non valido')
        a = None
        if d.get('id'):
            a = PersonaAlbero.objects.filter(pk=_int(d['id'], -1)).first()
            if a is None:
                return _errore('persona inesistente', 404)
        elif d.get('mh_id'):
            a = PersonaAlbero.objects.filter(mh_id=str(d['mh_id']).strip()).first()
        try:
            with transaction.atomic():
                a = aggiorna_persona(a or PersonaAlbero(), d)
        except ValueError as e:
            return _errore(str(e))
        return _json(scheda(a))
    g = request.GET
    q = PersonaAlbero.objects.all()
    if g.get('cognome'):
        chiavi = {api.chiave_cognome(c) for c in api.varianti(g['cognome'], _int(g.get('fuzzy'), 1, 0, 3))} | {api.chiave_cognome(g['cognome'])}
        cognomi = [c for c in PersonaAlbero.objects.values_list('cognome', flat=True).distinct() if api.chiave_cognome(c) in chiavi]
        alt = NomeAlternativo.objects.filter(cognome__in=[c for c in NomeAlternativo.objects.values_list('cognome', flat=True).distinct()
                                                          if api.chiave_cognome(c) in chiavi]).values('persona_id')
        q = q.filter(Q(cognome__in=cognomi) | Q(pk__in=alt))
    if g.get('nome'):
        q = q.filter(nomi__icontains=g['nome'])
    if g.get('origine'):                             # elparet | myheritage
        q = q.filter(origine=g['origine'])
    if g.get('stato_mh'):                            # da caricare | caricata
        q = q.filter(stato_mh=g['stato_mh'])
    if g.get('senza_mh') == '1':
        q = q.filter(mh_id='')
    if g.get('mh_id'):
        q = q.filter(mh_id=g['mh_id'])
    if g.get('nato_da'):
        q = q.filter(nascita_anno__gte=_int(g['nato_da'], 0))
    if g.get('nato_a'):
        q = q.filter(nascita_anno__lte=_int(g['nato_a'], 9999))
    if g.get('senza_evidenze') == '1':
        q = q.exclude(evidenze__tipo='atto', evidenze__annullata=False)
    if g.get('ipotesi'):
        q = q.filter(ipotesi__stato=g['ipotesi'])
    q = q.distinct().annotate(n_atti=Count('evidenze', filter=Q(evidenze__tipo='atto', evidenze__annullata=False), distinct=True))
    limite, offset = _int(g.get('limite'), 100, 1, 500), _int(g.get('offset'), 0, 0)
    out = [_pulisci({**(breve(a) or {}), 'atti': a.n_atti}) for a in q.order_by('cognome', 'nascita_anno', 'nomi', 'pk')[offset:offset + limite]]
    return _json({'totale': q.count(), 'offset': offset, 'persone': out})


@login_required
@require_GET
def persona(request, pk):
    return _json(scheda(_persona(pk)))


@login_required
def persona_evidenze(request, pk):
    """GET: le evidenze. POST {evento_id, ruolo | persona_atto_id, certezza, nota} per un atto, oppure {tipo: "indizio",
    etichetta: sm|fs|geni|rec|src|disc, titolo, url, testo, nota}. POST {id, annullata: true, nota}: annulla (non cancella)."""
    a = _persona(pk)
    if request.method == 'POST':
        d = _corpo(request) or {}
        autore = _autore(d, request)
        try:
            with transaction.atomic():
                if d.get('id'):
                    e = Evidenza.objects.filter(pk=_int(d['id'], -1), persona=a).first()
                    if e is None:
                        return _errore('evidenza inesistente', 404)
                    if 'certezza' in d:
                        e.certezza = _certezza(d['certezza'])
                    if 'annullata' in d:
                        e.annullata = bool(d['annullata'])
                    if d.get('nota'):
                        e.nota = (e.nota + '\n' if e.nota else '') + f'[{autore}] {d["nota"]}'
                    e.save()
                    from .libro import tocca_libro
                    tocca_libro()
                    nuova = False
                else:
                    e, nuova = aggiungi_evidenza(a, d, request.user, autore)
        except ValueError as err:
            return _errore(str(err))
        return _json({'ok': True, 'nuova': nuova, 'evidenza': evidenza_json(e)})
    evid = a.evidenze.select_related('evento__fonte__parte', 'evento__fonte__documento', 'persona_atto').order_by('annullata', 'tipo', 'evento__anno', 'pk')
    return _json({'persona': breve(a), 'evidenze': [evidenza_json(e) for e in evid]})


@login_required
@require_POST
def persona_nomi(request, pk):
    """{cognome, nomi, tipo: atto|sposata|soprannome|altro, evento_id, nota}: aggiunge una grafia alternativa."""
    a = _persona(pk)
    d = _corpo(request) or {}
    if not (d.get('cognome') or d.get('nomi')):
        return _errore('servono cognome o nomi')
    ev = api._evento(request.user, _int(d['evento_id'], -1)) if d.get('evento_id') else None
    n, _ = NomeAlternativo.objects.get_or_create(persona=a, cognome=str(d.get('cognome') or '')[:200], nomi=str(d.get('nomi') or '')[:300],
                                                 defaults={'tipo': str(d.get('tipo') or 'atto')[:30], 'evento': ev, 'nota': str(d.get('nota') or '')[:500]})
    return _json(scheda(a))


@login_required
def famiglie(request):
    """POST crea o aggiorna una famiglia: {id?, partner1, partner2 (id persona), matrimonio (GG/MM/AAAA o testo),
    matrimonio_luogo, certezza, note, figli: [{persona_id, certezza}]}. GET ?persona=<id>: le famiglie della persona."""
    if request.method == 'GET':
        a = _persona(_int(request.GET.get('persona'), -1))
        return _json({'persona': breve(a), 'famiglie': scheda(a).get('famiglie', []), 'genitori': _genitori(a)})
    if request.method != 'POST':
        return _errore('usa POST', 405)
    d = _corpo(request) or {}
    try:
        with transaction.atomic():
            if d.get('id'):
                f = Famiglia.objects.filter(pk=_int(d['id'], -1)).first()
                if f is None:
                    return _errore('famiglia inesistente', 404)
            else:
                f = Famiglia(origine='elparet')
            for k in ('partner1', 'partner2'):
                if k in d:
                    setattr(f, k, _persona(_int(d[k], -1)) if d[k] else None)
            if not f.partner1_id and not f.partner2_id:
                return _errore('serve almeno un partner (partner1 = padre/marito, partner2 = madre/moglie)')
            if 'matrimonio' in d:
                f.matrimonio = str(d['matrimonio'] or '')[:200]
                f.matrimonio_data, f.matrimonio_anno = data_libera(f.matrimonio)
            for k in ('matrimonio_luogo', 'note'):
                if k in d:
                    setattr(f, k, str(d[k] or ''))
            if 'certezza' in d:
                f.certezza = _certezza(d['certezza'])
            f.save()
            for x in d.get('figli') or []:
                _aggiungi_figlio(f, x)
    except ValueError as e:
        return _errore(str(e))
    return _json(_famiglia_json(f))


def _aggiungi_figlio(f, x):
    figlio = _persona(_int(x.get('persona_id'), -1))
    ff, nuovo = FiglioFamiglia.objects.get_or_create(famiglia=f, figlio=figlio, defaults={
        'certezza': _certezza(x.get('certezza')), 'nota': str(x.get('nota') or '')[:500], 'ordine': f.figli.count() + 1})
    if not nuovo and ('certezza' in x or x.get('nota')):
        if 'certezza' in x:
            ff.certezza = _certezza(x['certezza'])
        if x.get('nota'):
            ff.nota = str(x['nota'])[:500]
        ff.save()
        from .libro import tocca_libro
        tocca_libro()
    return ff


def _famiglia_json(f):
    return _pulisci({'id': f.pk, 'partner1': breve(f.partner1), 'partner2': breve(f.partner2), 'certezza': f.certezza,
                     'matrimonio': gg(f.matrimonio_data, f.matrimonio_anno, f.matrimonio), 'matrimonio_testo': f.matrimonio,
                     'matrimonio_luogo': f.matrimonio_luogo, 'note': f.note, 'origine': f.origine,
                     'figli': [_pulisci({**(breve(x.figlio) or {}), 'certezza': x.certezza, 'nota': x.nota})
                               for x in f.figli.select_related('figlio').order_by('ordine', 'pk')]})


@login_required
@require_GET
def famiglia(request, pk):
    f = Famiglia.objects.filter(pk=pk).select_related('partner1', 'partner2').first()
    if f is None:
        raise Http404
    return _json(_famiglia_json(f))


@login_required
@require_POST
def famiglia_figli(request, pk):
    """{persona_id, certezza, nota}: aggiunge un figlio alla famiglia (o cambia la certezza del legame)."""
    f = Famiglia.objects.filter(pk=pk).first()
    if f is None:
        raise Http404
    try:
        _aggiungi_figlio(f, _corpo(request) or {})
    except ValueError as e:
        return _errore(str(e))
    return _json(_famiglia_json(f))


@login_required
@require_GET
def senza_evidenze(request):
    """Chi nell'albero non è appoggiato a nessun atto: per cognome (varianti) e anni di nascita, prima i nati prima."""
    g = request.GET.copy()
    g['senza_evidenze'] = '1'
    request.GET = g
    return persone(request)


CAMPI_DI_ELPARET = ('domicilio', 'professione', 'soprannome')


@login_required
@require_POST
def persona_campi(request, pk):
    """Dati ricavati dagli atti, di proprietà di elParet: {campo: domicilio|professione|soprannome, valore, fonte («doc:pag», obbligatoria),
    autore}. Non segna la persona come cambiata in elParet (l'import GEDCOM continua ad aggiornare gli altri campi) e l'import non li
    sovrascrive mai. {campo, restituisci: true} riconsegna il campo a MyHeritage (al prossimo import riprende il valore del GEDCOM)."""
    a = PersonaAlbero.objects.filter(pk=pk).first()
    if a is None:
        raise Http404
    d = _corpo(request) or {}
    campo = d.get('campo')
    if campo not in CAMPI_DI_ELPARET:
        return _errore(f'campo: uno di {", ".join(CAMPI_DI_ELPARET)}')
    autore = str(d.get('autore') or request.user.username)[:100]
    prop = dict(a.proprieta or {})
    if d.get('restituisci'):
        prop.pop(campo, None)
        PersonaAlbero.objects.filter(pk=pk).update(proprieta=prop)      # update(): «aggiornato» resta com'era
        a.refresh_from_db()
        return _json(scheda(a))
    if not str(d.get('fonte') or '').strip():
        return _errore('serve fonte: documento:pagina dell\'atto da cui viene il dato (es. 245:4)')
    valore = str(d.get('valore') or '').strip()[:300]
    prop[campo] = {'da': 'elparet', 'fonte': str(d['fonte'])[:300], 'autore': autore,
                   'quando': timezone.localtime().strftime('%d/%m/%Y %H:%M'), 'prima': getattr(a, campo)}
    PersonaAlbero.objects.filter(pk=pk).update(**{campo: valore}, proprieta=prop)
    from .libro import tocca_libro
    tocca_libro()
    a.refresh_from_db()
    return _json(scheda(a))
