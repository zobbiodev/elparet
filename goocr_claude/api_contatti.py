"""elParet: contatti e richieste a persone ed enti (v4 punto 8) e coda di lavoro per l'agente del browser (v4 punto 7).

Richieste: proposta → in preparazione → da inviare → inviata → risposta → chiusa (oppure sospesa). Ogni cambio di stato va nello
storico. Regole nel codice, non buone intenzioni:
- una richiesta nasce con il PERCHÉ (quale persona o legame dell'albero serve a documentare): senza, è rifiutata;
- nessun agente sposta una richiesta in inviata, risposta o chiusa: lo fa Bruno (dalla pagina, o con autore «bruno»);
  ogni cambio di stato via API dichiara chi lo fa (autore), senza default;
- «risposta» può portare il documento ottenuto, che diventa un'evidenza sulla persona per cui la richiesta era nata.
Coda di lavoro: istruzioni complete per l'agente economico che carica su MyHeritage. Fuori dalla coda, sempre: unioni,
scollegamenti, cancellazioni. I cambi di data (cambia_data) li mette in coda solo il Ricercatore, con la fonte: nessun'altra
approvazione (Bruno, 16/12/2026). Non si cancella niente: una richiesta si chiude, un lavoro si annulla."""
import json
import re

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from django.views.decorators.http import require_POST

from .api import _corpo, _errore, _int, _json, _pulisci
from .models import (AZIONI_LAVORO, STATI_LAVORO, STATI_RICHIESTA, STATI_SOLO_BRUNO, Contatto, Famiglia, LavoroMH, Messaggio,
                     PersonaAlbero, Richiesta, StoricoRichiesta)

AGENTI = ('ricercatore', 'contattatore', 'sviluppatore', 'claude', 'agente', 'browser')
TIPI_CONTATTO = ['parrocchia', 'comune', 'archivio', 'ricercatore', 'altro']


def _agente(autore):
    a = (autore or '').lower()
    return any(x in a for x in AGENTI)


def _gg(d):
    return timezone.localtime(d).strftime('%d/%m/%Y %H:%M') if d else ''


# ---------------------------------------------------------------- contatti

def contatto_json(c):
    return _pulisci({'id': c.pk, 'nome': c.nome, 'tipo': c.tipo, 'email': c.email, 'telefono': c.telefono, 'indirizzo': c.indirizzo,
                     'verificato': c.verificato, 'fonte_verifica': c.fonte_verifica, 'id_artefatto': c.id_artefatto, 'note': c.note,
                     'richieste': c.richieste.count()})


def salva_contatto(d, autore, c=None):
    c = c or Contatto(autore=autore)
    for k in ('nome', 'tipo', 'email', 'telefono', 'indirizzo', 'fonte_verifica', 'id_artefatto', 'note'):
        if k in d:
            setattr(c, k, str(d[k] or '').strip())
    if 'verificato' in d:
        c.verificato = bool(d['verificato'])
    if not c.nome:
        raise ValueError('serve nome')
    if c.tipo and c.tipo not in TIPI_CONTATTO:
        raise ValueError(f'tipo: uno di {", ".join(TIPI_CONTATTO)}')
    if c.verificato and not c.fonte_verifica:
        raise ValueError('verificato: true vuole fonte_verifica (dove è stato controllato l\'indirizzo)')
    c.save()
    return c


@login_required
def contatti(request):
    """GET ?q=&tipo=. POST {id?, nome, tipo, email, telefono, indirizzo, verificato, fonte_verifica, id_artefatto, note, autore}."""
    if request.method == 'POST':
        d = _corpo(request) or {}
        c = Contatto.objects.filter(pk=_int(d['id'], -1)).first() if d.get('id') else None
        if d.get('id') and c is None:
            return _errore('contatto inesistente', 404)
        try:
            c = salva_contatto(d, str(d.get('autore') or request.user.username)[:100], c)
        except ValueError as e:
            return _errore(str(e))
        return _json(contatto_json(c))
    q = Contatto.objects.all()
    g = request.GET
    if g.get('q'):
        q = q.filter(Q(nome__icontains=g['q']) | Q(email__icontains=g['q']) | Q(note__icontains=g['q']))
    if g.get('tipo'):
        q = q.filter(tipo=g['tipo'])
    return _json({'contatti': [contatto_json(c) for c in q.order_by('nome')]})


# ---------------------------------------------------------------- richieste

def richiesta_json(r, completa=False):
    from .api_albero import breve
    d = {'id': r.pk, 'chiave': r.chiave, 'stato': r.stato, 'oggetto': r.oggetto, 'perche': r.perche,
         'contatto': contatto_json(r.contatto) if r.contatto_id else None, 'persona': breve(r.persona) if r.persona_id else None,
         'altre_persone': [breve(x) for x in r.altre_persone.all()] or None,
         'perche_da_confermare': True if not r.perche_confermato else None,
         'famiglia_id': r.famiglia_id, 'proposta_da': r.proposta_da, 'evidenza_id': r.evidenza_id, 'note': r.note,
         'creata': _gg(r.creato), 'aggiornata': _gg(r.aggiornato), 'pagina': f'/goocr/claude/richiesta/{r.pk}/'}
    if completa:
        d['storico'] = [_pulisci({'da': s.da_stato, 'a': s.a_stato, 'autore': s.autore, 'nota': s.nota, 'quando': _gg(s.quando)})
                        for s in r.storico.order_by('quando', 'pk')]
        d['messaggi'] = [_pulisci({'id': m.pk, 'data': m.data.strftime('%d/%m/%Y') if m.data else '', 'direzione': m.direzione,
                                   'mezzo': m.mezzo, 'testo': m.testo, 'allegati': m.allegati, 'thread_gmail': m.thread_gmail,
                                   'autore': m.autore}) for m in r.messaggi.order_by('data', 'pk')]
    return _pulisci(d)


def _persona_da(d):
    if d.get('persona_id'):
        p = PersonaAlbero.objects.filter(pk=_int(d['persona_id'], -1)).first()
        if p is None:
            raise ValueError('persona_id: persona inesistente')
        return p
    if d.get('mh_id'):
        p = PersonaAlbero.objects.filter(mh_id=str(d['mh_id'])).first()
        if p is None:
            raise ValueError('mh_id: nessuna persona dell\'albero con questo profilo')
        return p
    return None


def _altre_persone(r, valori):
    """altre_persone: [mh_id o {persona_id}]: le altre persone o rami che la stessa richiesta documenta."""
    ps = []
    for v in valori or []:
        p = (PersonaAlbero.objects.filter(pk=_int(v.get('persona_id'), -1)).first() if isinstance(v, dict)
             else PersonaAlbero.objects.filter(mh_id=str(v)).first())
        if p is None:
            raise ValueError(f'altre_persone: {v} non trovata nell\'albero')
        ps.append(p)
    r.altre_persone.set(ps)


def cambia_stato(r, nuovo, autore, nota='', da_pagina=False):
    if nuovo not in STATI_RICHIESTA:
        raise ValueError(f'stato: uno di {", ".join(STATI_RICHIESTA)}')
    if not autore:
        raise ValueError('serve autore (chi cambia lo stato: ricercatore, contattatore, bruno…)')
    if (nuovo in STATI_SOLO_BRUNO or r.stato in STATI_SOLO_BRUNO) and (_agente(autore) or (not da_pagina and autore.lower() != 'bruno')):
        raise PermissionError(f'«{nuovo}»: tocca a Bruno. Nessun agente sposta una richiesta oltre «da inviare» '
                              f'(né la tocca dopo l\'invio, tranne che con i messaggi).')
    if nuovo != r.stato:
        StoricoRichiesta.objects.create(richiesta=r, da_stato=r.stato, a_stato=nuovo, autore=autore[:100], nota=nota)
        r.stato = nuovo
        r.save()


@login_required
def richieste(request):
    """GET ?stato=&persona=<id>&mh_id=&q=. POST nuova: {chiave, oggetto, perche, persona_id | mh_id, famiglia_id, contatto_id |
    contatto:{…}, note, autore} → stato «proposta»."""
    if request.method == 'POST':
        d = _corpo(request) or {}
        autore = str(d.get('autore') or '').strip()[:100]
        if not autore:
            return _errore('serve autore (chi propone: ricercatore, contattatore, bruno…)')
        if not str(d.get('perche') or '').strip():
            return _errore('serve perche: quale persona o quale legame dell\'albero la richiesta deve documentare')
        if not str(d.get('oggetto') or '').strip():
            return _errore('serve oggetto: quale documento si chiede')
        chiave = re.sub(r'[^a-z0-9_]+', '_', str(d.get('chiave') or '').lower()).strip('_')[:120]
        if not chiave:
            return _errore('serve chiave (es. comune_esempio_rossi)')
        if Richiesta.objects.filter(chiave=chiave).exists():
            return _errore('chiave già usata: per cambiare una richiesta usa richieste/<id>', 409)
        try:
            with transaction.atomic():
                persona = _persona_da(d)
                fam = Famiglia.objects.filter(pk=_int(d['famiglia_id'], -1)).first() if d.get('famiglia_id') else None
                if persona is None and fam is None:
                    raise ValueError('serve persona_id, mh_id o famiglia_id: la persona o il legame che la richiesta documenta')
                c = None
                if d.get('contatto_id'):
                    c = Contatto.objects.filter(pk=_int(d['contatto_id'], -1)).first()
                    if c is None:
                        raise ValueError('contatto_id inesistente')
                elif isinstance(d.get('contatto'), dict):
                    c = salva_contatto(d['contatto'], autore)
                r = Richiesta.objects.create(chiave=chiave, contatto=c, oggetto=d['oggetto'], perche=d['perche'], persona=persona,
                                             famiglia=fam, proposta_da=autore, note=str(d.get('note') or ''))
                if d.get('altre_persone'):
                    _altre_persone(r, d['altre_persone'])
                StoricoRichiesta.objects.create(richiesta=r, a_stato='proposta', autore=autore, nota='creata')
        except ValueError as e:
            return _errore(str(e))
        return _json(richiesta_json(r, True))
    q = Richiesta.objects.select_related('contatto', 'persona')
    g = request.GET
    if g.get('stato'):
        q = q.filter(stato=g['stato'])
    if g.get('persona'):
        q = q.filter(persona_id=_int(g['persona'], -1))
    if g.get('mh_id'):
        q = q.filter(persona__mh_id=g['mh_id'])
    if g.get('q'):
        q = q.filter(Q(oggetto__icontains=g['q']) | Q(perche__icontains=g['q']) | Q(chiave__icontains=g['q']) | Q(note__icontains=g['q']))
    return _json({'richieste': [richiesta_json(r) for r in q.order_by('-aggiornato')]})


def _richiesta(pk):
    r = Richiesta.objects.filter(Q(pk=_int(pk, -1)) | Q(chiave=str(pk))).select_related('contatto', 'persona').first()
    if r is None:
        raise Http404
    return r


@login_required
def richiesta(request, pk):
    """GET: la richiesta con storico e messaggi. POST {autore, stato?, nota?, oggetto?, perche?, persona_id?, contatto_id?, note?,
    evidenza?: {evento_id, ruolo, certezza, nota} | {tipo:'indizio', …} (solo con stato «risposta»)}."""
    r = _richiesta(pk)
    if request.method != 'POST':
        return _json(richiesta_json(r, True))
    d = _corpo(request) or {}
    autore = str(d.get('autore') or '').strip()[:100]
    if not autore:
        return _errore('serve autore')
    try:
        with transaction.atomic():
            for k in ('oggetto', 'perche', 'note'):
                if k in d:
                    if k == 'perche' and not str(d[k] or '').strip():
                        raise ValueError('il perché non si toglie')
                    setattr(r, k, str(d[k] or ''))
            if 'persona_id' in d or 'mh_id' in d:
                r.persona = _persona_da(d)
            if d.get('contatto_id'):
                r.contatto = Contatto.objects.get(pk=_int(d['contatto_id'], -1))
            if 'perche' in d and 'perche_confermato' not in d:
                r.perche_confermato = True                   # chi riscrive il perché lo conferma
            if 'perche_confermato' in d:
                r.perche_confermato = bool(d['perche_confermato'])
            r.save()
            if 'altre_persone' in d:
                _altre_persone(r, d['altre_persone'])
            if d.get('stato'):
                cambia_stato(r, d['stato'], autore, str(d.get('nota') or ''), da_pagina=request.headers.get('X-Elparet-Pagina') == '1')
            if isinstance(d.get('evidenza'), dict):
                if r.stato != 'risposta':
                    raise ValueError('il documento ricevuto si collega con lo stato «risposta»')
                if r.persona is None:
                    raise ValueError('la richiesta non ha una persona: aggiungi persona_id per registrare l\'evidenza')
                from .api_albero import aggiungi_evidenza
                ev, _n = aggiungi_evidenza(r.persona, {**d['evidenza'], 'nota': (d['evidenza'].get('nota') or '') +
                                                       f' [risposta alla richiesta {r.chiave}]'}, request.user, autore)
                r.evidenza = ev
                r.save()
    except PermissionError as e:
        return _errore(str(e), 403)
    except (ValueError, Contatto.DoesNotExist) as e:
        return _errore(str(e))
    return _json(richiesta_json(r, True))


@login_required
@require_POST
def richiesta_messaggi(request, pk):
    """{data (GG/MM/AAAA), direzione: inviato|ricevuto|bozza, mezzo, testo, allegati:[…], thread_gmail, autore}."""
    r = _richiesta(pk)
    d = _corpo(request) or {}
    if d.get('direzione') not in ('inviato', 'ricevuto', 'bozza'):
        return _errore('direzione: inviato, ricevuto o bozza')
    if not d.get('autore'):
        return _errore('serve autore')
    from .api_albero import data_libera
    m = Messaggio.objects.create(richiesta=r, data=data_libera(str(d.get('data') or ''))[0] or timezone.localdate(),
                                 direzione=d['direzione'], mezzo=str(d.get('mezzo') or '')[:20], testo=str(d.get('testo') or ''),
                                 allegati=d.get('allegati') if isinstance(d.get('allegati'), list) else [],
                                 thread_gmail=str(d.get('thread_gmail') or '')[:200], autore=str(d['autore'])[:100])
    return _json({'ok': True, 'messaggio_id': m.pk, 'richiesta': richiesta_json(r, True)})


# ---------------------------------------------------------------- coda di lavoro per l'agente del browser

CAMPI_DATA = ('nascita', 'morte', 'matrimonio', 'battesimo', 'sepoltura', 'data')
VIETATE = ('unisci', 'unione', 'merge', 'scollega', 'cancella', 'elimina', 'rimuovi', 'delete')


def _in_attesa_di(sc, prima_di=None):
    """Parenti della scheda che non sono ancora su MyHeritage ma hanno un crea_persona aperto: quando uno è fatto fa da aggancio."""
    ids = [x['elparet_id'] for x in sc['legami'] if not x['mh_id']]
    return [{'lavoro': x.pk, 'persona_id': x.persona_id, 'persona': f'{x.persona.nomi} {x.persona.cognome}'.strip()}
            for x in LavoroMH.objects.filter(azione='crea_persona', persona_id__in=ids, stato__in=('da fare', 'in corso'))
            .select_related('persona').order_by('data', 'pk') if prima_di is None or x.pk < prima_di]


def _sblocca(p):
    """p ha appena avuto il suo mh_id: i crea_persona dei parenti che lo aspettavano ricevono aggancio e istruzioni aggiornate."""
    for x in LavoroMH.objects.filter(azione='crea_persona', profilo_mh='', stato='da fare').exclude(persona=None).select_related('persona'):
        sc = scheda_crea(x.persona)
        if sc['aggancio'] and any(y['elparet_id'] == p.pk for y in sc['legami']):
            altro = x.istruzioni.partition(FINE_ISTRUZIONI)[2]
            x.profilo_mh, x.valore, x.istruzioni = sc['aggancio']['mh_id'], json.dumps(sc, ensure_ascii=False), istruzioni_crea(sc) + altro
            x.save()


def _chi_e(a):
    """Una persona detta per intero, con genitori e coniugi: basta per capire se è la stessa senza aprire altre schede."""
    sc = scheda_crea(a)
    anni = ', '.join(x for x in ('nascita ' + a.nascita if a.nascita else '', 'morte ' + a.morte if a.morte else '') if x) or 'senza date'
    di = lambda rel: ' e '.join(x['persona'] or '?' for x in sc['legami'] if x['relazione'].startswith(rel))
    return (f'{a.nomi} {a.cognome} (profilo {a.mh_id}, elParet {a.pk}; {anni}; genitori: {di("figli") or "non noti"}; '
            f'coniuge: {di("partner") or "non noto"}; figli: {di("genitore") or "nessuno"})')


def lavoro_json(x):
    sc = scheda_crea(x.persona) if x.azione == 'crea_persona' and x.persona_id and x.stato in ('da fare', 'in corso') else None
    return _pulisci({'aspetta': _in_attesa_di(sc, x.pk) if sc and not sc['aggancio'] else None,'id': x.pk, 'profilo_mh': x.profilo_mh, 'persona_id': x.persona_id, 'mh_id_nuovo': x.mh_id_nuovo, 'azione': x.azione, 'campo': x.campo,
                     'valore': x.valore, 'foto': x.foto, 'istruzioni': x.istruzioni, 'stato': x.stato, 'esito': x.esito,
                     'proposto_da': x.proposto_da, 'eseguito_da': x.eseguito_da, 'data': _gg(x.data), 'aggiornato': _gg(x.aggiornato),
                     'scheda': sc})


def scheda_crea(p):
    """Tutto ciò che serve per creare la persona su MyHeritage, preso da elParet: l'agente del browser non decide niente."""
    from .models import Famiglia
    leg = []
    for fo in p.famiglie_origine.select_related('famiglia__partner1', 'famiglia__partner2'):
        for g in (fo.famiglia.partner1, fo.famiglia.partner2):
            if g:
                leg.append({'relazione': ('figlia di' if p.sesso == 'F' else 'figlio di'), 'persona': f'{g.nomi} {g.cognome}'.strip(),
                            'mh_id': g.mh_id, 'elparet_id': g.pk})
    for f in Famiglia.objects.filter(Q(partner1=p) | Q(partner2=p)).select_related('partner1', 'partner2'):
        o = f.partner2 if f.partner1_id == p.pk else f.partner1
        if o:
            leg.append({'relazione': 'partner di', 'persona': f'{o.nomi} {o.cognome}'.strip(), 'mh_id': o.mh_id, 'elparet_id': o.pk,
                        'matrimonio': {'data': f.matrimonio, 'luogo': f.matrimonio_luogo}})
        for fi in f.figli.select_related('figlio'):
            k = fi.figlio
            leg.append({'relazione': 'genitore di', 'persona': f'{k.nomi} {k.cognome}'.strip(), 'mh_id': k.mh_id, 'elparet_id': k.pk})
    return {'elparet_id': p.pk, 'nomi': p.nomi, 'cognome': p.cognome, 'sesso': p.sesso or '?',
            'vivente': bool(p.vivente) if p.vivente is not None else (not p.morte and not p.morte_anno and bool(p.nascita_anno)
                                                                       and p.nascita_anno >= timezone.now().year - 100),
            'nascita': {'data': p.nascita, 'luogo': p.nascita_luogo}, 'morte': {'data': p.morte, 'luogo': p.morte_luogo},
            'professione': p.professione, 'residenza': p.domicilio,
            'legami': leg, 'aggancio': next((x for x in leg if x['mh_id']), None)}


FINE_ISTRUZIONI = 'Alla fine: fatto con mh_id.'


def istruzioni_crea(sc):
    a, attesa = sc['aggancio'], [] if sc['aggancio'] else _in_attesa_di(sc)
    righe = [f"Crea su MyHeritage: {sc['nomi']} {sc['cognome']} (sesso {sc['sesso']}, {'vivente' if sc['vivente'] else 'deceduto'})."]
    if a:
        righe.append(f"Aprila dal profilo {a['mh_id']} ({a['persona']}): aggiungi come {'figlio/figlia' if a['relazione'].startswith('figli') else ('genitore' if a['relazione'] == 'genitore di' else 'partner')}.")
    elif attesa:
        righe.append('ASPETTA: prima va creato un suo parente (' + '; '.join(f"lavoro {x['lavoro']}, {x['persona']}" for x in attesa) +
                     '). Quando è fatto, elParet scrive qui da quale profilo aprirla.')
    else:
        righe.append('Persona isolata: nessun parente su MyHeritage (procedura del profilo d\'appoggio, poi scollegarlo).')
    for k, t in (('nascita', 'Nascita'), ('morte', 'Morte')):
        if sc[k]['data'] or sc[k]['luogo']:
            righe.append(f"{t}: {sc[k]['data'] or '—'}{', ' + sc[k]['luogo'] if sc[k]['luogo'] else ''}.")
    for x in sc['legami']:
        if x is not a and x['mh_id']:
            righe.append(f"Controlla che risulti anche {x['relazione']} {x['persona']} ({x['mh_id']}).")
    righe.append('Prima di creare, cerca se esiste già: se sì, NON crearla, chiudi come fallito con l\'mh_id trovato. ' + FINE_ISTRUZIONI)
    return '\n'.join(righe)


def _famiglia_da(p, coniuge):
    """La famiglia di p con quel coniuge (mh_id). Senza coniuge va bene solo se p ha un matrimonio solo."""
    fam = [(f, f.partner2 if f.partner1_id == p.pk else f.partner1)
           for f in Famiglia.objects.filter(Q(partner1=p) | Q(partner2=p)).select_related('partner1', 'partner2')]
    fam = [(f, o) for f, o in fam if o]
    elenco = '; '.join(f'{o.nomi} {o.cognome} ({o.mh_id or "senza mh_id"})' for _f, o in fam) or 'nessuno'
    if coniuge:
        fam = [(f, o) for f, o in fam if o.mh_id == coniuge]
    if len(fam) != 1:
        raise ValueError(('in elParet ' + coniuge + ' non è un coniuge di ' if coniuge and not fam else 'serve coniuge_mh, il profilo del coniuge: ')
                         + f'{p.nomi} {p.cognome}. Coniugi in elParet: {elenco}')
    if not fam[0][1].mh_id:
        raise ValueError(f'il coniuge {fam[0][1].nomi} {fam[0][1].cognome} non ha un profilo MyHeritage: prima va creato (crea_persona)')
    return fam[0]


def _valida_cambio_data(d):
    """Correzione di una data di nascita, morte o matrimonio su MyHeritage: la propone solo il Ricercatore, con l'atto da cui viene, e
    il valore è quello che elParet ha adesso. Il valore vecchio (dall'ultimo GEDCOM) finisce nelle istruzioni: chi esegue controlla
    che ci sia ancora, così non si sovrascrive una correzione fatta nel frattempo. Per il matrimonio il campo salvato è
    «matrimonio con <mh_id del coniuge>»."""
    from . import allinea_mh
    from .api_albero import data_it
    if 'ricercatore' not in str(d.get('proposto_da') or '').lower():
        raise ValueError('cambia_data la mette in coda solo il Ricercatore (proposto_da: Ricercatore)')
    campo, mh = str(d.get('campo') or '').strip().lower(), str(d['profilo_mh'])
    if campo not in allinea_mh.DATE:
        raise ValueError('cambia_data: campo nascita, morte o matrimonio')
    fonte = str(d.get('fonte') or '').strip()
    if not fonte:
        raise ValueError('cambia_data vuole fonte: documento:pagina dell\'atto (es. 198:34)')
    p = PersonaAlbero.objects.filter(mh_id=mh).first()
    if p is None:
        raise ValueError(f'nessuna persona di elParet ha il profilo {mh}')
    if campo == 'matrimonio':
        f, o = _famiglia_da(p, str(d.get('coniuge_mh') or '').strip())
        nuovo, vecchio, dove = f.matrimonio, allinea_mh.matrimonio_su_myheritage(f), f'la famiglia {f.pk}'
        chi, salvato = f'{p.nomi} {p.cognome}) con {o.nomi} {o.cognome} (profilo {o.mh_id}', f'matrimonio con {o.mh_id}'
        occupati = {(mh, salvato), (o.mh_id, f'matrimonio con {mh}')}
    else:
        nuovo, vecchio, dove = getattr(p, campo), allinea_mh.su_myheritage(mh, campo), f'la persona {p.pk}'
        chi, salvato, occupati = f'{p.nomi} {p.cognome}', campo, {(mh, campo)}
    if not nuovo:
        raise ValueError(f'in elParet la data di {campo} è vuota: correggi prima {dove}')
    if d.get('valore') and not allinea_mh.uguale(campo, str(d['valore']), nuovo):
        raise ValueError(f'valore diverso da elParet ({data_it(nuovo)}): correggi prima {dove}, poi mettila in coda')
    if any((x.profilo_mh, x.campo.lower()) in occupati
           for x in LavoroMH.objects.filter(azione__in=('cambia_data', 'compila_campo'), stato__in=('da fare', 'in corso'))):
        raise ValueError(f'c\'è già un lavoro aperto per la data di {campo} di {mh}')
    if vecchio and allinea_mh.uguale(campo, vecchio, nuovo):
        raise ValueError(f'su MyHeritage la data di {campo} è già {data_it(nuovo)}')
    d['campo'], d['valore'] = salvato, data_it(nuovo)
    era = ('sul profilo deve esserci ancora «' + data_it(vecchio) + '»' if vecchio else 'nell\'ultimo GEDCOM la data è vuota' if vecchio == ''
           else ('la coppia' if campo == 'matrimonio' else 'il profilo') + ' non è nell\'ultimo GEDCOM: annota la data che trovi')
    d['istruzioni'] = (f'Profilo {mh} ({chi}): data di {campo} → {data_it(nuovo)}. Fonte: {fonte}. Prima di scrivere controlla: {era}. '
                       + ('Cambia solo il matrimonio con questo coniuge, non gli altri. ' if campo == 'matrimonio' else '')
                       + 'Se trovi un valore diverso dal vecchio e dal nuovo non toccarlo: chiudi come fallito e scrivi cosa c\'è.'
                       + (('\n' + str(d['istruzioni'])) if d.get('istruzioni') else ''))
    return p


def valida_lavoro(d):
    az = str(d.get('azione') or '')
    testo = ' '.join(str(d.get(k) or '') for k in ('azione', 'campo', 'istruzioni')).lower()
    if any(v in testo for v in VIETATE):
        raise ValueError('fuori dalla coda, sempre: unioni, scollegamenti, cancellazioni. Si decidono con Bruno.')
    if az not in AZIONI_LAVORO:
        raise ValueError(f'azione: una di {", ".join(AZIONI_LAVORO)}')
    if az == 'crea_persona':
        p = PersonaAlbero.objects.filter(pk=_int(d.get('persona_id'), -1)).first()
        if p is None:
            raise ValueError('crea_persona vuole persona_id: la persona di elParet da creare su MyHeritage')
        if p.mh_id:
            raise ValueError(f'la persona {p.pk} ha già il profilo MyHeritage {p.mh_id}')
        if LavoroMH.objects.filter(azione='crea_persona', persona=p, stato__in=('da fare', 'in corso')).exists():
            raise ValueError('c\'è già un lavoro crea_persona aperto per questa persona')
        sc = scheda_crea(p)
        if not sc['aggancio'] and not d.get('isolata') and not _in_attesa_di(sc):
            raise ValueError('nessun parente di questa persona ha un mh_id né un crea_persona in coda: metti in coda prima il parente, oppure manda isolata: true '
                             '(gruppo isolato, procedura del profilo d\'appoggio)')
        if not sc['nomi'] and not sc['cognome']:
            raise ValueError('la persona non ha né nome né cognome')
        doppi = [_chi_e(a) for a in PersonaAlbero.objects.exclude(mh_id='').exclude(pk=p.pk)
                 .filter(nomi__iexact=p.nomi, cognome__iexact=p.cognome)
                 if not (a.nascita_anno and p.nascita_anno and a.nascita_anno != p.nascita_anno)]
        if doppi and not d.get('non_doppione'):
            raise ValueError('esiste già su MyHeritage una persona così: ' + '; '.join(doppi[:5]) + (f'; e altre {len(doppi) - 5}' if len(doppi) > 5 else '') +
                             '. Se è lei, scrivi l\'mh_id sulla persona invece di crearla; se è un\'altra, rimanda con non_doppione: true')
        d['_scheda'] = sc
        if d.get('profilo_mh') and not re.fullmatch(r'\d{6,9}', str(d['profilo_mh'])):
            raise ValueError('profilo_mh: l\'id numerico del parente su MyHeritage')
        return p
    if not re.fullmatch(r'\d{6,9}', str(d.get('profilo_mh') or '')):
        raise ValueError('profilo_mh: l\'id numerico del profilo MyHeritage (es. 1234567)')
    if az == 'cambia_data':
        return _valida_cambio_data(d)
    if az == 'compila_campo' and not (d.get('campo') and d.get('valore')):
        raise ValueError('compila_campo vuole campo e valore')
    if az in ('aggiungi_foto', 'tagga_foto') and not d.get('foto'):
        raise ValueError(f'{az} vuole foto (percorso del file o URL)')
    if az in ('aggiungi_nota', 'aggiungi_fonte', 'aggiungi_fatto', 'tagga_foto') and not d.get('valore'):
        raise ValueError(f'{az} vuole valore (il testo completo, o le persone da taggare)')
    campo = str(d.get('campo') or '').lower()
    p = PersonaAlbero.objects.filter(mh_id=str(d['profilo_mh'])).first()
    if az == 'compila_campo' and any(x in campo for x in CAMPI_DATA):
        attuale = ''
        if p is not None:
            attuale = {'nascita': p.nascita, 'morte': p.morte}.get(next((x for x in ('nascita', 'morte') if x in campo), ''), '')
        if attuale or p is None or not any(x in campo for x in ('nascita', 'morte')):
            raise ValueError('compila_campo aggiunge solo una data di nascita o di morte che in elParet manca. Per correggerne una: '
                             'azione cambia_data, con fonte, proposta dal Ricercatore')
    return p


def _accoda(d):
    p = valida_lavoro(d)
    sc = d.pop('_scheda', None)
    if sc:                                                 # crea_persona: scheda completa e istruzioni generate da elParet
        d['profilo_mh'] = d.get('profilo_mh') or (sc['aggancio'] or {}).get('mh_id') or ''
        d['valore'] = json.dumps(sc, ensure_ascii=False)
        d['istruzioni'] = istruzioni_crea(sc) + (('\n' + str(d['istruzioni'])) if d.get('istruzioni') else '')
        PersonaAlbero.objects.filter(pk=p.pk).update(stato_mh='da caricare')
    return LavoroMH.objects.create(profilo_mh=str(d.get('profilo_mh') or ''), persona=p, azione=d['azione'], campo=str(d.get('campo') or '')[:100],
                                   valore=str(d.get('valore') or ''), foto=str(d.get('foto') or '')[:500],
                                   istruzioni=str(d.get('istruzioni') or ''), proposto_da=str(d['proposto_da'])[:100])


def _accoda_persone(d):
    """Più crea_persona insieme, in qualunque ordine: si accodano a partire da chi ha già un parente su MyHeritage, poi chi dipende
    da loro. Le rifiutate tornano col motivo; non_doppione qui è l'elenco degli id già controllati."""
    resto, sicure, fatti = list(dict.fromkeys(_int(x, -1) for x in d['persone'][:200])), d.get('non_doppione'), []
    sicure = {_int(x, -1) for x in sicure} if isinstance(sicure, list) else set()
    while True:
        prima, motivi = len(fatti), {}
        for pk in list(resto):
            try:
                fatti.append(_accoda({'azione': 'crea_persona', 'persona_id': pk, 'proposto_da': d['proposto_da'], 'non_doppione': pk in sicure}))
                resto.remove(pk)
            except ValueError as e:
                motivi[pk] = str(e)
        if len(fatti) == prima or not resto:
            break
    return {'in_coda': [lavoro_json(x) for x in fatti], 'rifiutate': [{'persona_id': pk, 'motivo': motivi[pk]} for pk in resto]}


@login_required
def lavori(request):
    """GET ?stato=&profilo_mh=&azione=. POST {profilo_mh, azione, campo, valore, foto, istruzioni, proposto_da}; crea_persona:
    {azione: crea_persona, persona_id (elParet, senza mh_id), isolata?, non_doppione?, istruzioni?}: la scheda (nome, sesso, vivente,
    nascita e morte con luogo, legami con gli mh_id dei parenti) e le istruzioni passo passo le scrive elParet, nel campo valore (JSON).
    cambia_data (solo il Ricercatore): {profilo_mh, campo nascita|morte|matrimonio, coniuge_mh (matrimonio), fonte doc:pag,
    proposto_da}: il valore lo prende da elParet.
    Più persone insieme, in qualunque ordine: {persone: [persona_id, …], non_doppione: [persona_id già controllati], proposto_da}.
    Chi dipende da una persona ancora in coda entra lo stesso, con «aspetta»; l'aggancio arriva quando il parente è fatto.
    Rifiuta senza un parente con mh_id o in coda (salvo isolata) e se su MyHeritage c'è già una persona con lo stesso nome e anno."""
    if request.method == 'POST':
        d = _corpo(request) or {}
        if not d.get('proposto_da'):
            return _errore('serve proposto_da')
        if isinstance(d.get('persone'), list):
            return _json(_accoda_persone(d))
        try:
            return _json(lavoro_json(_accoda(d)))
        except ValueError as e:
            return _errore(str(e))
    q = LavoroMH.objects.all()
    g = request.GET
    if g.get('stato'):
        q = q.filter(stato=g['stato'])
    if g.get('profilo_mh'):
        q = q.filter(profilo_mh=g['profilo_mh'])
    if g.get('azione'):
        q = q.filter(azione=g['azione'])
    return _json({'lavori': [lavoro_json(x) for x in q.order_by('data', 'pk')[:_int(g.get('limite'), 100, 1, 500)]]})


@login_required
@require_POST
def lavoro(request, pk):
    """{stato: in corso|fatto|fallito|annullato, esito, eseguito_da, mh_id (crea_persona fatto)}: chi esegue segna com'è andata.
    Per crea_persona, «fatto» vuole l'mh_id del profilo creato: viene scritto sulla persona di elParet (stato_mh «caricata»)."""
    x = LavoroMH.objects.filter(pk=pk).first()
    if x is None:
        raise Http404
    d = _corpo(request) or {}
    if d.get('stato') not in STATI_LAVORO:
        return _errore(f'stato: uno di {", ".join(STATI_LAVORO)}')
    if d['stato'] in ('fatto', 'fallito') and not d.get('esito'):
        return _errore('serve esito: cosa è successo (per fallito: il messaggio di MyHeritage o cosa non andava)')
    if x.stato in ('fatto', 'annullato'):
        return _errore(f'lavoro già {x.stato}: non si rifà. Se serve, crea un lavoro nuovo', 409)
    if x.azione == 'crea_persona' and d['stato'] == 'fallito' and d.get('mh_id'):   # esisteva già: si annota, decide Bruno
        x.mh_id_nuovo = str(d['mh_id'])[:50]
        d['esito'] = f"{d['esito']} [esiste già su MyHeritage: {x.mh_id_nuovo}; abbinarla alla persona di elParet lo decide Bruno]"
    if x.azione == 'crea_persona' and d['stato'] == 'fatto':
        nuovo = str(d.get('mh_id') or '').strip()
        if not re.fullmatch(r'\d{6,9}', nuovo):
            raise_ = 'crea_persona fatto vuole mh_id: il numero del profilo appena creato su MyHeritage (torna sulla persona di elParet)'
            return _errore(raise_)
        altra = PersonaAlbero.objects.filter(mh_id=nuovo).exclude(pk=x.persona_id).first()
        if altra:
            return _errore(f'mh_id {nuovo} è già della persona {altra.pk} ({altra.nomi} {altra.cognome}): controlla prima di chiudere', 409)
        # update(): non segna la persona come cambiata in elParet; dal prossimo GEDCOM arriva con lo stesso mh_id e si riconosce
        PersonaAlbero.objects.filter(pk=x.persona_id).update(mh_id=nuovo, stato_mh='caricata')
        from .libro import tocca_libro
        tocca_libro()
        x.mh_id_nuovo = nuovo
    x.stato = d['stato']
    if d.get('esito'):
        x.esito = (x.esito + '\n' if x.esito else '') + f'[{timezone.localtime().strftime("%d/%m/%Y %H:%M")}] {d["esito"]}'
    x.eseguito_da = str(d.get('eseguito_da') or x.eseguito_da)[:100]
    x.save()
    if x.azione == 'crea_persona' and x.stato == 'fatto' and x.persona_id:
        _sblocca(x.persona)
    return _json(lavoro_json(x))


@login_required
def attesa_mh(request):
    """Il giro verso MyHeritage in un colpo d'occhio: da_mettere_in_coda (create in elParet, «da caricare», senza lavoro aperto),
    in_coda (lavori crea_persona da fare / in corso, con scheda e istruzioni), falliti (con l'esito: esisteva già, errore…),
    da_controllare (persone di MyHeritage che l'applica del GEDCOM non ha creato né abbinato perché somigliano a una in attesa)."""
    import os
    from .albero_gedcom import DA_CONTROLLARE
    aperti = LavoroMH.objects.filter(azione='crea_persona', stato__in=('da fare', 'in corso'))
    attesa = PersonaAlbero.objects.filter(origine='elparet', mh_id='', stato_mh='da caricare').exclude(
        pk__in=aperti.values('persona_id'))
    dc = json.load(open(DA_CONTROLLARE)) if os.path.exists(DA_CONTROLLARE) else {}
    vive = set(PersonaAlbero.objects.filter(mh_id__in=list(dc)).values_list('mh_id', flat=True))
    return _json({
        'da_mettere_in_coda': [{'persona_id': a.pk, 'nome': f'{a.nomi} {a.cognome}'.strip(), 'nascita': a.nascita} for a in attesa],
        'in_coda': [lavoro_json(x) for x in aperti.order_by('data', 'pk')],
        'falliti': [lavoro_json(x) for x in LavoroMH.objects.filter(azione='crea_persona', stato='fallito').order_by('-aggiornato')[:100]],
        'da_controllare': [v for k, v in dc.items() if k not in vive],
    })
