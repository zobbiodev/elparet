"""elParet: Claude come ORACOLO (API /goocr/claude/api/oracolo/...).

Claude (progetto GENEALOGIA) legge e corregge gli atti guardando l'immagine. Le sue letture usano le tabelle di sempre:
  - campi dell'atto e delle persone: Evento / Persona / Relazione (l'archivio), con l'evento «corretto a mano»;
  - ogni lettura: una Verifica con oracolo='claude' e l'elenco strutturato delle correzioni (letto → corretto, motivo,
    certezza, riga/riquadro), che serve per gli alias di lettura, per il confronto tra oracoli e per l'addestramento;
  - testo delle righe: livello di trascrizione «Claude verificato» (LineTranscription di eScriptorium), che vale più
    di Gemini e di Claude-chat e meno delle correzioni a mano di Bruno, ed entra nell'addestramento dopo di esse.
"""
import collections
import difflib
import json
import os
import re
from datetime import date, timedelta

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.views.decorators.http import require_GET, require_POST

from . import api
from .api import _corpo, _errore, _int, _json, _pulisci
from .models import CollegamentoIndiceAtto, Evento, Persona, Relazione, Verifica

ORACOLO = 'claude'
LIVELLO = 'Claude verificato'
MOTIVI = ('errore_lettura', 'variante_storica', 'errore_scrivano', 'dato_mancante')
CERTEZZE = ('verificato_immagine', 'dedotto')
CAMPI_EVENTO = {'data': 'data', 'data_testo': 'data_testo', 'anno': 'anno', 'n_atto': 'numero_atto', 'luogo': 'luogo'}
RUOLO_CREA = {'soggetto': None, 'padre': 'Padre', 'madre': 'Madre', 'coniuge': 'Coniuge', 'testimone': 'Testimone'}


# ---------------------------------------------------------------- correzioni

def _campo_persona(campo):
    """«padre.cognome», «testimone:2.eta», «Padre della sposa.nomi» → (ruolo[:n], attributo)."""
    ruolo, _, attr = campo.rpartition('.')
    return ruolo, attr


def _ruolo_di(p):
    r = p.relazioni.order_by('pk').first()
    if not r:
        return 'persona'
    return r.ruolo.lower() + (f':{r.ordine}' if r.ordine > 1 else '')


def _applica(e, campo, valore, aggiungi=False):
    """Scrive un campo dell'evento o di una persona. Restituisce (valore di prima, persona o None). Solleva ValueError."""
    if campo in CAMPI_EVENTO:
        attr = CAMPI_EVENTO[campo]
        prima = getattr(e, attr)
        if attr == 'data':
            prima = prima.strftime('%d/%m/%Y') if prima else ''
            e.data = api._data(valore) if valore else None
            if e.data:
                e.anno = e.data.year
        elif attr in ('anno', 'numero_atto'):
            setattr(e, attr, _int(valore))
        else:
            setattr(e, attr, str(valore or ''))
        return prima, None
    ruolo, attr = _campo_persona(campo)
    if not ruolo or attr not in api.CAMPI_PERSONA:
        raise ValueError(f'campo sconosciuto «{campo}»: usa {", ".join(CAMPI_EVENTO)} oppure <ruolo>[:n].<{"|".join(api.CAMPI_PERSONA)}>')
    p = api._persona_per_ruolo(e, ruolo)
    if p is None:
        if not aggiungi:
            presenti = sorted({r.ruolo + (f':{r.ordine}' if r.ordine > 1 else '') for r in e.relazioni.all()})
            raise ValueError(f'nessuna persona «{ruolo}» nell\'evento {e.pk} (ruoli presenti: {", ".join(presenti)}); '
                             'per aggiungerla manda aggiungi_persone: true')
        base = ruolo.partition(':')[0]
        nome_ruolo = RUOLO_CREA.get(base.lower(), base) or {'Nascita': 'Neonato', 'Morte': 'Defunto'}.get(e.tipo, 'Coniuge')
        p = Persona.objects.create(evento=e)
        Relazione.objects.create(evento=e, persona=p, ruolo=nome_ruolo, ordine=e.relazioni.filter(ruolo=nome_ruolo).count() + 1)
    prima = getattr(p, attr)
    setattr(p, attr, str(valore or '').strip()[:300])
    p.save()
    return prima, p


def correzioni_di(v):
    """Le correzioni di una verifica. Per le verifiche fatte prima del tracciato (solo campi e valori di prima) si ricavano
    confrontando i valori di prima con quelli scritti; motivo e certezza restano vuoti finché non li si aggiunge."""
    if v.correzioni:
        return v.correzioni
    out = []
    for k, vecchio in (v.prima or {}).items():
        if k.startswith('persona '):
            p = Persona.objects.filter(pk=_int(k[8:], -1)).first()
            if not p or not isinstance(vecchio, dict):
                continue
            ruolo = _ruolo_di(p)
            for attr, val in vecchio.items():
                out.append({'campo': f'{ruolo}.{attr}', 'letto': val, 'corretto': getattr(p, attr, ''), 'derivata': True})
        elif k in CAMPI_EVENTO or k == 'n_atto':
            out.append({'campo': k, 'letto': vecchio, 'corretto': (v.campi or {}).get(k), 'derivata': True})
    return out


def _bbox_riga(line_id):
    box = api._riquadro_righe([line_id])
    return [round(x) for x in box] if box else None


def _scrivi_righe(e, righe, autore):
    """Testo corretto di righe di eScriptorium nel livello «Claude verificato». Restituisce le correzioni di riga."""
    from core.models import Line, LineTranscription, Transcription
    from .tabella import testi_pagina
    out = []
    if not righe:
        return out
    if not e.fonte.parte_id:
        raise ValueError('l\'evento non ha una pagina di eScriptorium: le righe non si possono scrivere')
    part = e.fonte.parte
    attuali = testi_pagina(part)
    tr, _ = Transcription.objects.get_or_create(document=part.document, name=LIVELLO, archived=False)
    for r in righe:
        lid = _int(r.get('line_id'), -1)
        line = Line.objects.filter(pk=lid, document_part__document=part.document).first()
        if line is None:
            raise ValueError(f'riga {r.get("line_id")} non è di questo registro')
        testo = str(r.get('testo') or '').strip()
        prima, livello = attuali.get(lid, ('', ''))
        LineTranscription.objects.update_or_create(line=line, transcription=tr, defaults={'content': testo})
        out.append(_pulisci({'campo': 'riga', 'line_id': lid, 'letto': prima, 'livello_letto': livello, 'corretto': testo,
                             'motivo': r.get('motivo'), 'certezza': r.get('certezza') or 'verificato_immagine',
                             'nota': r.get('nota'), 'bbox': _bbox_riga(lid)}))
    return out


def _una_lettura(user, l, autore):
    if l.get('verifica_id'):                          # completa una verifica già fatta: motivi, certezze, note
        v = Verifica.objects.filter(pk=_int(l['verifica_id'], -1), evento__in=api._eventi_utente(user)).first()
        if v is None:
            raise ValueError(f'verifica {l["verifica_id"]} inesistente')
        corr = correzioni_di(v)
        per_campo = {c['campo']: c for c in (l.get('correzioni') or [])}
        for c in corr:
            agg = per_campo.get(c['campo']) or per_campo.get('*')
            if agg:
                for k in ('motivo', 'certezza', 'nota', 'line_id', 'bbox', 'letto'):
                    if agg.get(k) is not None and k in agg:
                        c[k] = agg[k]
                c.pop('derivata', None)
        _controlla(corr)
        v.correzioni, v.oracolo = corr, ORACOLO
        if l.get('note'):
            v.note = (v.note + '\n' if v.note else '') + str(l['note'])
        v.save()
        return {'evento_id': v.evento_id, 'verifica_id': v.pk, 'aggiornata': True, 'correzioni': len(corr)}
    e = api._evento(user, _int(l.get('evento_id'), -1))
    corr, prima, campi, avvisi = [], {}, {}, []
    aggiungi = bool(l.get('aggiungi_persone'))
    for c in l.get('correzioni') or []:
        campo = str(c.get('campo') or '')
        vecchio, p = _applica(e, campo, c.get('corretto'), aggiungi)
        letto = c.get('letto', vecchio)
        if 'letto' in c and str(c['letto'] or '') != str(vecchio or ''):
            avvisi.append(f'{campo}: in archivio c\'era «{vecchio}», tu hai indicato letto «{c["letto"]}»')
        voce = {'campo': campo, 'letto': letto, 'corretto': c.get('corretto'), 'motivo': c.get('motivo'),
                'certezza': c.get('certezza') or 'verificato_immagine', 'nota': c.get('nota'),
                'line_id': c.get('line_id'), 'bbox': c.get('bbox') or (_bbox_riga(c['line_id']) if c.get('line_id') else None)}
        if str(vecchio or '') != str(letto or ''):
            voce['in_archivio'] = vecchio
        if p is not None:
            voce['persona_id'] = p.pk
        corr.append(_pulisci(voce))
        prima[campo], campi[campo] = vecchio, c.get('corretto')
    corr += _scrivi_righe(e, l.get('righe') or [], autore)
    _controlla(corr)
    if not corr and not l.get('note'):
        raise ValueError('niente da salvare: servono correzioni, righe o note')
    e.corretto_a_mano = True
    e.autore = autore
    e.save()
    v = Verifica.objects.create(evento=e, oracolo=ORACOLO, correzioni=corr, campi=campi, prima=prima,
                                note=str(l.get('note') or ''), autore=autore, data=str(l.get('data') or '')[:30])
    for a in l.get('collega_atti') or []:            # comodità: collegamenti indice ↔ atto nella stessa lettura
        _collega(user, e, _int(a, -1), autore, 'verificato_immagine', '')
    return _pulisci({'evento_id': e.pk, 'verifica_id': v.pk, 'correzioni': len(corr), 'avvisi': avvisi})


def _controlla(corr):
    for c in corr:
        if c.get('motivo') and c['motivo'] not in MOTIVI:
            raise ValueError(f'motivo «{c["motivo"]}»: uno di {", ".join(MOTIVI)}')
        if c.get('certezza') and c['certezza'] not in CERTEZZE:
            raise ValueError(f'certezza «{c["certezza"]}»: una di {", ".join(CERTEZZE)}')


@login_required
@require_POST
def letture(request):
    """{letture:[{evento_id, correzioni:[{campo, letto, corretto, motivo, certezza, nota, line_id, bbox}], righe:[{line_id,
    testo, motivo, certezza, nota}], note, data, aggiungi_persone, collega_atti:[id]} | {verifica_id, correzioni:[{campo|*, motivo,
    certezza, nota}]}], verificato_da}. Ogni lettura è salvata per intero o per niente; un errore non ferma le altre."""
    d = _corpo(request)
    if d is None or not isinstance(d.get('letture'), list):
        return _errore('serve {letture:[...]}')
    if len(d['letture']) > 100:
        return _errore('al massimo 100 letture per chiamata')
    autore = str(d.get('verificato_da') or ORACOLO)[:100]
    esiti = []
    for i, l in enumerate(d['letture']):
        try:
            with transaction.atomic():
                esiti.append({'n': i, 'ok': True, **_una_lettura(request.user, l, autore)})
        except Exception as e:                          # Http404 compreso: evento non visibile
            esiti.append({'n': i, 'ok': False, 'evento_id': l.get('evento_id') or l.get('verifica_id'), 'errore': str(e) or type(e).__name__})
    cache.delete('elparet:api:alias')
    _versione_alias()
    return _json({'salvate': sum(1 for x in esiti if x['ok']), 'errori': sum(1 for x in esiti if not x['ok']), 'esiti': esiti})


def _contesto(e):
    f = e.fonte
    return _pulisci({'evento_id': e.pk, 'tipo': e.tipo, 'origine': e.origine, 'anno': e.anno, 'comune': f.comune,
                     'doc_id': f.documento_id, 'pagina': f.parte.order + 1 if f.parte_id else f.pagina, 'part_id': f.parte_id,
                     'n_atto': e.numero_atto, 'righe': [int(x) for x in re.findall(r'\d+', e.righe or '')]})


@login_required
@require_GET
def correzioni(request):
    """Tutte le correzioni (anche quelle ricavate dalle verifiche vecchie), per confronto tra oracoli e addestramento.
    Filtri: comune, cognome (sul valore letto o corretto), campo, motivo, autore, oracolo, da (AAAA-MM-GG); formato=jsonl."""
    g = request.GET
    vs = Verifica.objects.filter(evento__in=api._eventi_utente(request.user)).select_related('evento__fonte__parte').order_by('pk')
    if g.get('comune'):
        vs = vs.filter(Q(evento__fonte__comune__icontains=g['comune']) | Q(evento__fonte__documento__project__name__icontains=g['comune']))
    if g.get('autore'):
        vs = vs.filter(autore=g['autore'])
    if g.get('oracolo'):
        vs = vs.filter(oracolo=g['oracolo'])
    if g.get('da'):
        vs = vs.filter(creato__date__gte=g['da'])
    chiave = api.chiave_cognome(g['cognome']) if g.get('cognome') else None
    righe = []
    for v in vs:
        for c in correzioni_di(v):
            if g.get('motivo') and c.get('motivo') != g['motivo']:
                continue
            if g.get('campo') and not c.get('campo', '').endswith(g['campo']):
                continue
            if chiave and chiave not in (api.chiave_cognome(str(c.get('letto') or '')), api.chiave_cognome(str(c.get('corretto') or ''))):
                continue
            righe.append({**_contesto(v.evento), 'verifica_id': v.pk, 'autore': v.autore, 'oracolo': v.oracolo or None,
                          'quando': v.creato.isoformat(timespec='minutes'), **c})
    if g.get('formato') == 'jsonl':
        r = HttpResponse('\n'.join(json.dumps(_pulisci(x), ensure_ascii=False) for x in righe), content_type='application/x-ndjson; charset=utf-8')
        r['Content-Disposition'] = 'inline; filename="correzioni.jsonl"'
        return r
    limite, offset = _int(g.get('limite'), 200, 1, 1000), _int(g.get('offset'), 0, 0)
    return _json({'totale': len(righe), 'offset': offset, 'correzioni': [_pulisci(x) for x in righe[offset:offset + limite]]})


# ---------------------------------------------------------------- alias di lettura

def alias_comune():
    """{comune normalizzato: {cognome corretto: {cognome letto, ...}}} dalle correzioni di cognome con motivo errore_lettura."""
    a = cache.get('elparet:api:alias')
    if a is not None:
        return a
    a = {}
    for v in Verifica.objects.select_related('evento__fonte').iterator():
        for c in correzioni_di(v):
            if c.get('motivo') == 'errore_lettura' and str(c.get('campo', '')).endswith('.cognome') and c.get('letto') \
                    and c.get('corretto') and c['letto'] != c['corretto']:
                a.setdefault(api._norm(v.evento.fonte.comune), {}).setdefault(c['corretto'], set()).add(c['letto'])
    cache.set('elparet:api:alias', a, 600)
    return a


SOGLIA_AMBIGUO = 3          # atti NON corretti in cui la grafia «letta male» compare come cognome: oltre, è un cognome vero


def _decisioni():
    from .models import AliasLettura
    return {(api._norm(x.comune), x.letto, x.giusto): x for x in AliasLettura.objects.all()}


def _uso_reale(comune, letto, giusto):
    """Quanti atti del comune (non corretti) hanno un cognome con la stessa chiave di «letto» (Feraro = Ferraro)."""
    k = api.chiave_cognome(letto)
    if k == api.chiave_cognome(giusto):
        return 0
    grafie = api._cognomi_indice().get(k, set()) | {letto}
    q = Persona.objects.filter(cognome__in=grafie).exclude(evento__verifiche__isnull=False)
    if comune:
        q = q.filter(Q(evento__fonte__comune__icontains=comune) | Q(evento__fonte__documento__project__name__icontains=comune))
    return q.values('evento_id').distinct().count()


def alias_info(comune, cognomi=None):
    """Gli alias del comune con il loro stato: attivo, ambiguo (la grafia è anche un cognome vero in altri atti), escluso o
    confermato (decisione registrata con POST oracolo/alias)."""
    k = ('elparet:api:alias_info', cache.get('elparet:api:alias_ver', 0), api._norm(comune or ''), tuple(sorted(cognomi or [])))
    out = cache.get(str(k))
    if out is not None:
        return out
    cn = api._norm(comune or '')
    chiavi = {api.chiave_cognome(c) for c in cognomi} if cognomi else None
    dec = _decisioni()
    out = []
    for com, mappa in alias_comune().items():
        if cn and cn not in com:
            continue
        for giusto, letti in mappa.items():
            if chiavi is not None and api.chiave_cognome(giusto) not in chiavi:
                continue
            for l in sorted(letti):
                d = dec.get((com, l, giusto))
                n = _uso_reale(comune or com, l, giusto)
                stato = d.stato if d else ('ambiguo' if n >= SOGLIA_AMBIGUO else 'attivo')
                out.append(_pulisci({'comune': com, 'letto': l, 'giusto': giusto, 'stato': stato, 'atti_con_questo_cognome': n,
                                     'nota': d.nota if d else None}))
    cache.set(str(k), out, 600)
    return out


def alias_per(comune, cognomi, livello=1):
    """{grafia letta male: cognome giusto} per i cognomi dati nel comune. livello 1: alias attivi e confermati;
    2: anche gli ambigui (grafie che sono anche cognomi veri). Gli esclusi non si usano mai."""
    ammessi = {'attivo', 'confermato'} | ({'ambiguo'} if livello >= 2 else set())
    return {a['letto']: a['giusto'] for a in alias_info(comune, cognomi) if a['stato'] in ammessi}


@login_required
def alias(request):
    """GET: alias con stato (attivo / ambiguo / escluso / confermato) e quanti atti non corretti hanno quel cognome.
    POST {comune, letto, giusto, stato: escluso|confermato|automatico, nota}: decide su un alias."""
    from .models import AliasLettura
    if request.method == 'POST':
        d = _corpo(request) or {}
        if not all(d.get(k) for k in ('comune', 'letto', 'giusto', 'stato')):
            return _errore('servono comune, letto, giusto, stato')
        if d['stato'] not in ('escluso', 'confermato', 'automatico'):
            return _errore('stato: escluso | confermato | automatico (toglie la decisione)')
        com = api._norm(d['comune'])
        if d['stato'] == 'automatico':
            AliasLettura.objects.filter(comune=com, letto=d['letto'], giusto=d['giusto']).delete()
        else:
            AliasLettura.objects.update_or_create(comune=com, letto=d['letto'], giusto=d['giusto'], defaults={
                'stato': d['stato'], 'nota': str(d.get('nota') or '')[:500], 'autore': str(d.get('verificato_da') or request.user.username)[:100]})
        cache.delete('elparet:api:alias')
        _versione_alias()
        return _json({'ok': True, 'alias': alias_info(d['comune'], [d['giusto']])})
    g = request.GET
    cognomi = api.varianti(g['cognome'], 1) if g.get('cognome') else None
    return _json({'soglia_ambiguo': SOGLIA_AMBIGUO,
                  'uso': 'alias=1 usa gli alias attivi e confermati; alias=2 anche gli ambigui; gli esclusi mai',
                  'alias': alias_info(g.get('comune'), cognomi)})


def _versione_alias():
    """Fa scadere subito le informazioni sugli alias (cambia la chiave della cache)."""
    try:
        cache.incr('elparet:api:alias_ver')
    except ValueError:
        cache.set('elparet:api:alias_ver', 1, None)


# ---------------------------------------------------------------- righe di un atto

def righe_atto(e):
    """Le righe dell'evento: [{line_id | riga_gemini, bbox, testo (livello in uso), livello, livelli}]."""
    from core.models import Line, LineTranscription
    from .tabella import testi_righe
    f = e.fonte
    ids = [int(x) for x in re.findall(r'\d+', e.righe or '')]
    prima_ultima = None
    if not ids and f.parte_id:
        fj = os.path.join(api.ORACOLO, f'estratti_{f.parte_id}_flash.json')
        if os.path.exists(fj):
            atti = json.load(open(fj)).get('atti') or []
            scelto = next((a for a in atti if e.numero_atto and str(a.get('numero') or '').strip() == str(e.numero_atto)), None)
            k = re.fullmatch(rf'gem:{f.parte_id}:(\d+)', e.chiave or '')
            if scelto is None and k and 0 < int(k.group(1)) <= len(atti):   # senza numero (allegati): la chiave dice quale atto della pagina
                scelto = atti[int(k.group(1)) - 1]
            if scelto is not None:
                ids = scelto.get('righe_id') or []
                prima_ultima = (scelto.get('prima_riga'), scelto.get('ultima_riga'))
    righe = []
    if ids:
        in_uso = testi_righe(ids)
        livelli = collections.defaultdict(dict)
        for lid, nome, testo in LineTranscription.objects.filter(line_id__in=ids).exclude(content='').values_list(
                'line_id', 'transcription__name', 'content'):
            livelli[lid][nome] = testo
        for l in Line.objects.filter(pk__in=ids).order_by('order'):
            pts = l.mask or l.baseline or []
            box = [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)] if pts else None
            testo, liv = in_uso.get(l.pk, ('', ''))
            righe.append({'line_id': l.pk, 'bbox': box, 'testo': testo, 'livello': liv, 'livelli': livelli.get(l.pk, {})})
    elif f.parte_id:                                   # pagina letta solo da Gemini a pagina intera: righe senza id
        fl = os.path.join(api.ORACOLO, f'libera_{f.parte_id}_flash.json')
        if prima_ultima and os.path.exists(fl):
            lette = json.load(open(fl)).get('lette') or []
            for n in range(int(prima_ultima[0] or 1), int(prima_ultima[1] or 0) + 1):
                if 0 < n <= len(lette):
                    righe.append({'riga_gemini': n, 'bbox': lette[n - 1].get('box'), 'testo': lette[n - 1].get('testo'),
                                  'livello': 'Gemini (lettura a pagina intera, senza riga di eScriptorium)'})
    return righe


@login_required
@require_GET
def righe_evento(request, pk):
    """Le righe dell'atto con il riquadro e il testo di ogni livello (oracoli, modelli, correzioni): servono per correggere
    il testo di una riga (etichetta per l'HTR) con POST oracolo/letture {righe:[...]}."""
    e = api._evento(request.user, pk)
    f = e.fonte
    righe = righe_atto(e)
    return _json({'evento_id': e.pk, 'part_id': f.parte_id, 'nota_bbox': 'pixel dell\'immagine originale: [x0, y0, x1, y1]',
                  'righe': [_pulisci(r) for r in righe]})


# ---------------------------------------------------------------- indice ↔ atto

def _collega(user, a, b_id, autore, certezza, nota, punteggio=None):
    b = api._evento(user, b_id)
    if a.origine == 'Atto' and b.origine == 'Indice':
        a, b = b, a
    if a.origine != 'Indice' or b.origine != 'Atto':
        raise ValueError(f'servono una voce d\'indice e un atto (qui: {a.origine} {a.pk}, {b.origine} {b.pk})')
    c, nuovo = CollegamentoIndiceAtto.objects.get_or_create(indice=a, atto=b, defaults={
        'autore': autore, 'certezza': certezza, 'nota': nota[:500], 'punteggio': punteggio})
    return c, nuovo


@login_required
@require_POST
def collega_atto(request, pk):
    """{atto_id, certezza: verificato_immagine|dedotto, nota}: la voce d'indice <pk> corrisponde all'atto (o viceversa)."""
    d = _corpo(request) or {}
    if not d.get('atto_id'):
        return _errore('serve atto_id')
    if d.get('certezza') and d['certezza'] not in CERTEZZE:
        return _errore(f'certezza: una di {", ".join(CERTEZZE)}')
    try:
        c, nuovo = _collega(request.user, api._evento(request.user, pk), _int(d['atto_id'], -1),
                            str(d.get('verificato_da') or ORACOLO)[:100], d.get('certezza') or 'verificato_immagine', str(d.get('nota') or ''))
    except ValueError as e:
        return _errore(str(e))
    return _json({'ok': True, 'indice_id': c.indice_id, 'atto_id': c.atto_id, 'gia_collegati': not nuovo})


def collegamenti_json(e):
    return _pulisci({'atti_collegati': [{'atto_id': c.atto_id, 'certezza': c.certezza, 'autore': c.autore} for c in e.atti_collegati.all()],
                     'indici_collegati': [{'indice_id': c.indice_id, 'certezza': c.certezza, 'autore': c.autore} for c in e.indici_collegati.all()]})


# ---------------------------------------------------------------- riconciliazione

def _soggetto(e):
    rel = api._ruoli(e)
    if e.tipo in ('Matrimonio', 'Pubblicazione'):
        con = rel.get('Coniuge', [])
        return api._primo(rel, 'Sposo') or (con[0][1] if con else None)
    return api._primo(rel, 'Neonato', 'Defunto')


def _persone_chiave(e):
    """Nomi e cognomi utili al confronto: soggetto, padre, coniuge."""
    rel = api._ruoli(e)
    s = _soggetto(e)
    padre = api._primo(rel, 'Padre', 'Padre dello sposo')
    if e.tipo in ('Matrimonio', 'Pubblicazione'):
        con = rel.get('Coniuge', [])
        coniuge = api._primo(rel, 'Sposa') or (con[1][1] if len(con) > 1 else None)
    else:
        coniuge = api._primo(rel, 'Coniuge')
    return s, padre, coniuge


def _sim(a, b):
    a, b = api._norm(a or ''), api._norm(b or '')
    if not a or not b:
        return None
    a1, b1 = a.split()[0], b.split()[0]                 # il primo nome basta (Giovanni Battista / Gio Batta)
    return max(difflib.SequenceMatcher(None, a, b).ratio(), difflib.SequenceMatcher(None, a1, b1).ratio())


def _sim_cognome(a, b):
    a, b = api.chiave_cognome(a or ''), api.chiave_cognome(b or '')
    if not a or not b:
        return None
    return difflib.SequenceMatcher(None, a, b).ratio()


def _punteggio(i, a, giorni):
    if not i.data or not a.data:
        return None, None
    dd = abs((i.data - a.data).days)
    if dd > giorni:
        return None, dd
    si, pi, ci = _persone_chiave(i)
    sa, pa, ca = _persone_chiave(a)
    parti = [(0.35, 1 - dd / (giorni + 1))]
    for peso, x in ((0.3, _sim(si and si.nomi, sa and sa.nomi)), (0.15, _sim_cognome(si and si.cognome, sa and sa.cognome)),
                    (0.15, _sim(pi and pi.nomi, pa and pa.nomi)), (0.15, _sim(ci and ci.nomi, ca and ca.nomi))):
        if x is not None:
            parti.append((peso, x))
    tot = sum(p for p, _ in parti)
    return round(sum(p * x for p, x in parti) / tot, 3), dd


def _breve(e):
    r = api._compatto(e, {})
    return {k: r[k] for k in ('id', 'doc_id', 'pagina', 'n_atto', 'data_atto', 'tipo', 'soggetto', 'padre', 'madre', 'coniuge') if k in r}


def _pagina_probabile(user, comune, e):
    """Dove cercare l'atto di una voce d'indice: la pagina del registro degli atti con la data più vicina (prima o uguale),
    altrimenti una stima dalla posizione del giorno nell'anno."""
    tipo_api = {'Nascita': 'nati', 'Morte': 'morti', 'Matrimonio': 'matrimoni', 'Pubblicazione': 'pubblicazioni'}.get(e.tipo)
    if not tipo_api or not e.data:
        return []
    out = []
    for r in api._filtra_catalogo(user, {'comune': comune, 'tipo': tipo_api, 'anno_da': e.data.year, 'anno_a': e.data.year}):
        if r['tipo'] != tipo_api:
            continue
        date_pag = list(Evento.objects.filter(fonte__documento_id=r['doc_id'], origine='Atto', data__isnull=False)
                        .values_list('data', 'fonte__parte__order').order_by('data'))
        if date_pag:
            prima = [o for dt, o in date_pag if dt <= e.data]
            n = (max(prima) if prima else min(o for _dt, o in date_pag)) + 1
            metodo = 'date degli atti estratti'
        else:
            n = round(1 + (e.data.timetuple().tm_yday - 1) / 366 * max(0, r['n_pagine'] - 1))
            metodo = 'stima dal giorno dell\'anno (registro senza atti estratti)'
        out.append({'doc_id': r['doc_id'], 'registro': r['nome_registro'], 'pagina': n, 'anche': n + 1,
                    'esporta': f'{r["doc_id"]}:{n}', 'metodo': metodo})
    return out


@login_required
@require_GET
def riconciliazione(request):
    """Voci d'indice senza atto e atti senza voce d'indice, per un cognome (con varianti e alias) in un comune, con i candidati
    (stesso tipo, data entro ±giorni, nome simile, QUALSIASI cognome) e un punteggio da 0 a 1; per le voci senza candidati la
    pagina probabile del registro."""
    g = request.GET
    comune = (g.get('comune') or '').strip()
    if not comune or not (g.get('cognome') or g.get('varianti')):
        return _errore('servono comune e cognome (o varianti)')
    var, alias_map = api.risolvi_varianti(g, comune)
    if not var:
        return _json({'varianti': [], 'indice_senza_atto': [], 'atti_senza_indice': []})
    giorni = _int(g.get('giorni'), 4, 0, 30)
    soglia = float(g.get('soglia') or 0.5)
    base = api._eventi_utente(request.user).filter(Q(fonte__comune__icontains=comune) | Q(fonte__documento__project__name__icontains=comune))
    da, a = _int(g.get('anno_da')), _int(g.get('anno_a'))
    if da:
        base = base.filter(anno__gte=da)
    if a:
        base = base.filter(anno__lte=a)
    pref = lambda q: q.select_related('fonte__parte').prefetch_related('relazioni__persona')
    indici = list(pref(base.filter(origine='Indice', persone__cognome__in=var).distinct()).order_by('data', 'pk'))
    atti = list(pref(base.filter(origine='Atto', persone__cognome__in=var).exclude(tipo__in=('Allegato', 'Pubblicazione')).distinct()).order_by('data', 'pk'))
    tipi = {e.tipo for e in indici} | {'Pubblicazione'} if any(e.tipo == 'Matrimonio' for e in indici) else {e.tipo for e in indici}
    pool_atti = list(pref(base.filter(origine='Atto', tipo__in=tipi, data__isnull=False)))
    pool_ind = list(pref(base.filter(origine='Indice', tipo__in={e.tipo for e in atti}, data__isnull=False)))
    link = set(CollegamentoIndiceAtto.objects.filter(Q(indice__in=indici) | Q(atto__in=atti)).values_list('indice_id', 'atto_id'))
    ind_col = {i for i, _a in link}
    atti_col = {a for _i, a in link}
    stesso = lambda x, y: x.tipo == y.tipo or {x.tipo, y.tipo} == {'Matrimonio', 'Pubblicazione'}
    limite = _int(g.get('limite'), 30, 1, 300)
    offset = _int(g.get('offset'), 0, 0)
    alta = 0.85

    senza_atto = []
    for i in indici:
        if i.pk in ind_col:
            continue
        cand = []
        for x in pool_atti:
            if stesso(i, x):
                p, dd = _punteggio(i, x, giorni)
                if p is not None and p >= soglia:
                    cand.append((p, dd, x))
        cand.sort(key=lambda t: -t[0])
        voce = {'indice': _breve(i), 'candidati': [{'punteggio': p, 'giorni': dd, 'atto': _breve(x),
                                                     'gia_collegato': x.pk in atti_col or None} for p, dd, x in cand[:3]]}
        if not cand:
            voce['pagina_probabile'] = _pagina_probabile(request.user, comune, i)
        senza_atto.append(_pulisci(voce))

    senza_indice = []
    for x in atti:
        if x.pk in atti_col:
            continue
        cand = []
        for i in pool_ind:
            if stesso(i, x):
                p, dd = _punteggio(i, x, giorni)
                if p is not None and p >= soglia:
                    cand.append((p, dd, i))
        cand.sort(key=lambda t: -t[0])
        senza_indice.append(_pulisci({'atto': _breve(x), 'probabile': bool(cand and cand[0][0] >= alta) or None,
                                      'candidati': [{'punteggio': p, 'giorni': dd, 'indice': _breve(i)} for p, dd, i in cand[:3]]}))
    for v in senza_atto:
        v['probabile'] = bool(v.get('candidati') and v['candidati'][0]['punteggio'] >= alta) or None
    # prima i casi da guardare: senza candidati, poi quelli incerti, infine i probabili
    ordine = lambda v: (0 if not v.get('candidati') else 2 if v.get('probabile') else 1)
    senza_atto.sort(key=ordine)
    senza_indice.sort(key=ordine)
    if g.get('solo') == 'indice':
        senza_indice = []
    elif g.get('solo') == 'atti':
        senza_atto = []
    return _json({'comune': comune, 'varianti': var[:80], 'alias': alias_map, 'giorni': giorni, 'soglia': soglia,
                  'riepilogo': {'voci_indice': len(indici), 'atti': len(atti), 'collegati': len(link),
                                'indice_senza_atto': len(senza_atto),
                                'indice_senza_candidati': sum(1 for v in senza_atto if not v.get('candidati')),
                                'indice_probabili': sum(1 for v in senza_atto if v.get('probabile')),
                                'atti_senza_indice': len(senza_indice),
                                'atti_senza_candidati': sum(1 for v in senza_indice if not v.get('candidati')),
                                'atti_probabili': sum(1 for v in senza_indice if v.get('probabile'))},
                  'ordine': 'prima senza candidati, poi incerti, poi probabili (punteggio ≥ 0.85)', 'offset': offset,
                  'indice_senza_atto': [_pulisci(v) for v in senza_atto[offset:offset + limite]],
                  'atti_senza_indice': [_pulisci(v) for v in senza_indice[offset:offset + limite]],
                  'nota': 'i candidati non sono collegati: guarda le immagini e usa POST eventi/<indice>/collega_atto'})


# ---------------------------------------------------------------- tracciato

@login_required
@require_GET
def tracciato(request):
    """Il tracciato degli oracoli di elParet, con una lettura Gemini vera e una lettura Claude d'esempio."""
    esempio_gemini = {}
    try:
        part = 43245
        lib = json.load(open(os.path.join(api.ORACOLO, f'libera_{part}_flash.json')))
        est = json.load(open(os.path.join(api.ORACOLO, f'estratti_{part}_flash.json')))
        atto = next(a for a in est['atti'] if str(a.get('numero')) == '69')
        esempio_gemini = {
            'file_riga': f'oracolo_gemini/libera_{part}_flash.json',
            'riga': {'modello': lib.get('modello'), 'larghezza': lib.get('larghezza'), 'altezza': lib.get('altezza'),
                     'lette[0]': (lib.get('lette') or [None])[0]},
            'file_atto': f'oracolo_gemini/estratti_{part}_flash.json',
            'atto': atto,
            'evento_in_archivio': '/goocr/claude/api/eventi/104655',
        }
    except Exception as e:                          # il file d'esempio potrebbe mancare
        esempio_gemini = {'errore': str(e)}
    return _json({
        'oracoli': {
            'kraken': 'modelli locali: livelli di trascrizione «kraken:<modello>» (riga per riga); decennali anche in estratti_<part>_kraken.json',
            'gemini': 'livelli «Oracolo Gemini flash» (strisce) e «Oracolo Gemini flash pagina»; JSON in oracolo_gemini/: '
                      'libera_<part>_flash.json (righe con riquadro), estratti_<part>_flash.json (atti e persone); costi in ChiamataOracolo',
            'claude-chat': 'livello «Claude» (lettura delle strisce via chat)',
            'claude (tu)': f'livello «{LIVELLO}» per il testo delle righe + Verifica(oracolo=claude) con le correzioni strutturate; '
                           'i campi corretti vanno nell\'archivio (Evento/Persona) e l\'evento diventa «corretto a mano»',
        },
        'priorita_testo_riga': ['Manuale - <utente> (Bruno, a mano)', LIVELLO, 'Oracolo Gemini flash pagina', 'Oracolo Gemini flash',
                                'Claude', 'kraken più recente'],
        'addestramento_htr': f'strato «elParet addestramento»: Manuale, altrimenti {LIVELLO}, altrimenti Claude',
        'campi': {'evento': list(CAMPI_EVENTO), 'persona': '<ruolo>[:n].<attributo> con attributo in ' + ', '.join(api.CAMPI_PERSONA) +
                  ' e ruolo come in GET /goocr/claude/api/ → ruoli (soggetto, padre, madre, coniuge, testimone:2, Sposa, Padre della sposa…)'},
        'motivi': MOTIVI, 'certezze': CERTEZZE,
        'esempio_gemini': esempio_gemini,
        'esempio_claude': {
            'POST': '/goocr/claude/api/oracolo/letture',
            'corpo': {'verificato_da': 'claude', 'letture': [
                {'evento_id': 44467, 'data': '2026-12-15', 'note': 'letto sull\'immagine, pag. 31 atto 12',
                 'correzioni': [
                     {'campo': 'padre.cognome', 'letto': 'Bossetti', 'corretto': 'Rossetti', 'motivo': 'errore_lettura',
                      'certezza': 'verificato_immagine', 'line_id': 123456},
                     {'campo': 'madre.cognome', 'letto': 'Bossetti', 'corretto': 'Rossetti', 'motivo': 'errore_lettura', 'certezza': 'verificato_immagine'},
                     {'campo': 'data', 'corretto': '07/07/1814', 'motivo': 'dato_mancante', 'certezza': 'verificato_immagine'}],
                 'righe': [{'line_id': 123456, 'testo': 'il Sig.r Giovanni Rossetti figlio del fu Pietro', 'motivo': 'errore_lettura'}],
                 'collega_atti': [43252]},
                {'verifica_id': 1, 'correzioni': [{'campo': '*', 'motivo': 'errore_lettura', 'certezza': 'verificato_immagine'}]}]},
            'note': ['«letto» è il valore dell\'oracolo precedente come l\'hai visto; se non lo dai si prende quello dell\'archivio',
                     '«righe» scrive il testo corretto della riga nel livello Claude verificato (etichetta per l\'HTR): '
                     'gli id e il testo attuale delle righe li dà GET eventi/<id>/righe',
                     '«verifica_id» completa una verifica già fatta (per esempio quelle di un cognome intero) con motivo e certezza; '
                     'campo «*» = tutte le sue correzioni']},
        'rileggi_e_esporta': {'correzioni': 'GET /goocr/claude/api/oracolo/correzioni?comune=&cognome=&motivo=&formato=jsonl',
                              'alias': 'GET /goocr/claude/api/oracolo/alias?comune=Lumezzane&cognome=Rossetti',
                              'righe_atto': 'GET /goocr/claude/api/eventi/<id>/righe'},
        'da_fare': 'few-shot automatici nel prompt di Gemini, rilettura mirata (POST rileggi) ed esportazione ALTO/PAGE: '
                   'dopo 2-3 cognomi completati',
    })


# ---------------------------------------------------------------- eventi nuovi da una lettura d'oracolo (atti mai estratti)

def _tipo_oracolo(t):
    """Tipo d'evento e nota dal tipo scritto dal lettore: assensi e simili sono allegati, mai matrimoni (niente doppioni)."""
    s = (t or '').strip().lower()
    if 'pubblicazion' in s:
        return 'Pubblicazione', t
    if 'assens' in s or 'consens' in s or 'allegat' in s:
        return 'Allegato', t
    for k, v in (('nasc', 'Nascita'), ('nati', 'Nascita'), ('mort', 'Morte'), ('matrimon', 'Matrimonio')):
        if s.startswith(k):
            return v, ''
    return None, t


def oracolo_numeri(part):
    """Numeri d'atto creati dall'oracolo su una pagina; None se l'oracolo vi ha creato atti senza numero (pagina intera sua)."""
    nn = set()
    for numero in Evento.objects.filter(fonte__parte=part, chiave__startswith='orc:').values_list('numero_atto', flat=True):
        if numero is None:
            return None
        nn.add(numero)
    return nn


def _evento_oracolo(user, a, autore):
    import hashlib
    from core.models import DocumentPart
    from .indice import _data_gemini, _fonte, _intero, _metadati, RUOLI_NOTI
    from .tabella import info_registro
    m = re.fullmatch(r'\s*(\d+)\s*:\s*(\d+)\s*', str(a.get('pagina') or ''))
    if not m:
        raise ValueError('pagina: «documento:pagina», es. 175:6')
    part = DocumentPart.objects.filter(document_id=int(m.group(1)), order=int(m.group(2)) - 1,
                                       document__in=api._documenti(user)).select_related('document').first()
    if part is None:
        raise ValueError(f'pagina {a["pagina"]} non trovata')
    tipo, nota_tipo = _tipo_oracolo(a.get('tipo'))
    if not tipo:
        raise ValueError(f'tipo «{a.get("tipo")}»: Nascita, Morte, Matrimonio, Pubblicazione, Assenso (allegato)')
    persone = [p for p in a.get('persone') or [] if (p.get('cognome') or p.get('nomi'))]
    if not persone:
        raise ValueError('nessuna persona con nome o cognome')
    numero = _intero(str(a.get('numero') or ''))
    gia = Evento.objects.filter(fonte__parte=part, tipo=tipo, numero_atto=numero).exclude(chiave__startswith='orc:').first() if numero else None
    if gia:
        raise ValueError(f'esiste già l\'evento {gia.pk} ({tipo} n. {numero}) su questa pagina: correggilo con oracolo/letture')
    impronta = hashlib.sha1(json.dumps([a.get('tipo'), a.get('data_atto'), [(p.get('ruolo'), p.get('cognome'), p.get('nomi'))
                                                                             for p in persone]], ensure_ascii=False).encode()).hexdigest()[:10]
    chiave = f'orc:{part.pk}:{numero}' if numero else f'orc:{part.pk}:{impronta}'
    info = info_registro(part.document.name)
    fonte = _fonte(part, info, _metadati(part.document))
    data_ev = _data_gemini(a.get('data_evento') or a.get('data_atto'))
    ev = Evento.objects.filter(chiave=chiave).first() or Evento(chiave=chiave)
    nuovo = ev.pk is None
    ev.fonte, ev.tipo, ev.origine = fonte, tipo, 'Atto'
    ev.data = data_ev
    ev.anno = data_ev.year if data_ev else (int(re.search(r'1[5-9]\d\d', a.get('data_atto') or '').group())
                                             if re.search(r'1[5-9]\d\d', a.get('data_atto') or '') else None)
    ev.data_testo = '; '.join(x for x in (f"atto {a['data_atto']}" if a.get('data_atto') else '',
                                          f"evento {a['data_evento']}" if a.get('data_evento') else '') if x)[:300]
    ev.numero_atto = numero
    ev.luogo = fonte.comune
    ev.avvisi = '; '.join(x for x in (nota_tipo and f'tipo: {nota_tipo}', a.get('atto_matrimonio') and f"atto di matrimonio {a['atto_matrimonio']}",
                                      a.get('ora_evento') and f"ore: {a['ora_evento']}", a.get('nota')) if x)[:500]
    ev.trascrizione = 'Claude (oracolo, lettura sull\'immagine)'
    ev.corretto_a_mano, ev.autore = True, autore[:100]
    ev.save()
    ev.persone.all().delete()
    ordini = {}
    for p in persone:
        r = (p.get('ruolo') or '').strip()
        ruolo = r[:1].upper() + r[1:].lower() if r else 'Altro'
        extra = ''
        if ruolo not in RUOLI_NOTI:
            ruolo, extra = 'Altro', r
        ordini[ruolo] = ordini.get(ruolo, 0) + 1
        sesso = (p.get('sesso') or '').strip().upper()[:1]
        q = Persona.objects.create(evento=ev, cognome=(p.get('cognome') or '')[:200], nomi=(p.get('nomi') or '')[:300],
                                   sesso=sesso if sesso in ('M', 'F') else '', eta=str(p.get('eta') or '')[:50],
                                   professione=(p.get('professione') or '')[:200], domicilio=(p.get('domicilio') or '')[:200],
                                   testo=', '.join(x for x in (p.get('paternita'), extra, p.get('nota')) if x)[:500])
        Relazione.objects.create(evento=ev, persona=q, ruolo=ruolo[:50], ordine=ordini[ruolo])
    if a.get('indice_evento_id'):                    # voce d'indice dello stesso atto, se c'è
        _collega(user, ev, _int(a['indice_evento_id'], -1), autore, 'verificato_immagine', 'atto letto dall\'oracolo Claude')
    return ev, nuovo


@login_required
@require_POST
def eventi_oracolo(request):
    """Atti mai estratti, letti sull'immagine dall'oracolo Claude: {atti: [{pagina 'doc:pag', numero, tipo, data_atto, data_evento,
    ora_evento, atto_matrimonio, nota, indice_evento_id, persone: [{ruolo, nomi, cognome, sesso, eta, professione, domicilio, paternita ('del fu Antonio': nel testo, non nei nomi), nota}]}],
    autore}. indice_evento_id: la voce d'indice dello stesso atto, collegata con certezza verificato_immagine.
    Nascono «corretti a mano» (livello Claude verificato): una rilettura Gemini o Kraken della pagina non li sovrascrive e non crea
    doppioni (salta gli atti con lo stesso numero; su pagine dove l'oracolo ha messo atti senza numero, salta tutta la pagina).
    Assensi e consensi diventano Allegato, le pubblicazioni Pubblicazione: mai Matrimonio. Ripetere lo stesso atto lo aggiorna."""
    d = _corpo(request) or {}
    autore = str(d.get('autore') or '').strip()
    if not autore:
        return _errore('serve autore')
    atti = d.get('atti') if isinstance(d.get('atti'), list) else []
    if not atti:
        return _errore('serve atti: [ … ]')
    esiti = []
    for i, a in enumerate(atti):
        try:
            with transaction.atomic():
                ev, nuovo = _evento_oracolo(request.user, a, autore)
            esiti.append({'i': i, 'pagina': a.get('pagina'), 'evento_id': ev.pk, 'tipo': ev.tipo, 'nuovo': nuovo})
        except ValueError as e:
            esiti.append({'i': i, 'pagina': a.get('pagina'), 'errore': str(e)})
    return _json({'creati': sum(1 for x in esiti if x.get('nuovo')), 'aggiornati': sum(1 for x in esiti if x.get('evento_id') and not x.get('nuovo')),
                  'errori': sum(1 for x in esiti if x.get('errore')), 'esiti': esiti})
