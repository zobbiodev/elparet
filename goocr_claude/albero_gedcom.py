"""elParet: import del GEDCOM di MyHeritage nelle tabelle dell'albero (una volta sola), confronto e applicazione di un GEDCOM nuovo.

L'import NON si ripete. Un GEDCOM nuovo si confronta (rapporto, niente scritture) e si applica secondo la DIREZIONE DELLA
VERITÀ scritta in impostazioni.json ('verita'):
- 'myheritage' (migrazione in corso): applica() porta in elParet persone, famiglie, figli, nomi e indizi nuovi o cambiati,
  ma salta e segnala ogni persona o famiglia cambiata in elParet dopo l'ultima sincronizzazione;
- 'elparet' (elParet è la fonte): applica() si rifiuta, salvo voce per voce (solo=[mh_id o @F…@ scelti]).
Non cancella mai: chi sparisce da MyHeritage finisce solo nel rapporto. mh_id = 1000000 + numero dell'INDI (@I512345@ → 1512345), come gli id dei profili MyHeritage.
"""
import json
import os
import re
import time

from django.conf import settings
from django.db import transaction
from django.db.models import Q

ETICHETTA_TIPO = {'smart matching': 'sm', 'discovery': 'disc'}


def leggi(testo):
    """{'ind': {xref: {...}}, 'fam': {...}, 'sour': {...}}: lettura completa (CONC/CONT ricuciti)."""
    righe = []
    for r in testo.lstrip('﻿').splitlines():
        m = re.match(r'\s*(\d+)\s+(@[^@]+@\s+)?(\w+)\s?(.*)$', r)
        if not m:
            if righe and r.strip():          # MyHeritage lascia a capo veri dentro NOTE e TEXT
                righe[-1][3] += '\n' + r
            continue
        lv, xid, tag, val = int(m.group(1)), (m.group(2) or '').strip(), m.group(3), m.group(4)
        if tag in ('CONC', 'CONT') and righe:
            righe[-1][3] += ('\n' if tag == 'CONT' else '') + val
            continue
        righe.append([lv, xid, tag, val.strip() if tag not in ('TEXT', 'NOTE') else val])
    ind, fam, sour = {}, {}, {}
    pila = []          # [(livello, tag, oggetto)]
    cur = None
    for lv, xid, tag, val in righe:
        if lv == 0:
            pila = []
            if tag == 'INDI':
                cur = ind.setdefault(xid, {'id': xid, 'nomi': '', 'cognome': '', 'sesso': '', 'famc': [], 'fams': [], 'ev': {},
                                           'nomi_alt': [], 'soprannome': '', 'occu': [], 'resi': [], 'note': [], 'sour': []})
            elif tag == 'FAM':
                cur = fam.setdefault(xid, {'id': xid, 'husb': None, 'wife': None, 'chil': [], 'marr': {}})
            elif tag == 'SOUR':
                cur = sour.setdefault(xid, {'id': xid})
            else:
                cur = None
            continue
        if cur is None:
            continue
        pila = [p for p in pila if p[0] < lv]
        padre = pila[-1] if pila else None
        if 'ev' in cur:                                    # persona
            if lv == 1:
                if tag == 'NAME':
                    if not cur.get('_nome'):            # come libri.py: vale il primo NAME, nomi = prima della barra
                        cur['_nome'] = True
                        g = re.match(r'([^/]*)/?([^/]*)/?', val)
                        cur['nomi'], cur['cognome'] = g.group(1).strip(), g.group(2).strip()
                    else:
                        cur['nomi_alt'].append({'cognome': (re.findall(r'/([^/]*)/', val) or [''])[0].strip(),
                                                'nomi': re.sub(r'/[^/]*/', '', val).strip(), 'tipo': 'altro'})
                elif tag == 'SEX':
                    cur['sesso'] = val[:1]
                elif tag == 'FAMC':
                    cur['famc'].append(val)
                elif tag == 'FAMS':
                    cur['fams'].append(val)
                elif tag in ('BIRT', 'CHR', 'BAPM', 'DEAT', 'BURI'):
                    cur['ev'].setdefault(tag, {'Y': val == 'Y'})
                elif tag == 'OCCU' and val:
                    cur['occu'].append(val)
                elif tag == 'RESI':
                    cur['resi'].append({})
                elif tag == 'NOTE' and val and not val.startswith('@'):
                    cur['note'].append(val)
                elif tag == 'SOUR':
                    cur['sour'].append({'ref': val, 'page': '', 'testo': '', 'even': ''})
            elif lv == 2 and padre:
                ptag = padre[1]
                if ptag == 'NAME' and tag == '_MARNM' and val:
                    cur['nomi_alt'].append({'cognome': val, 'nomi': cur['nomi'], 'tipo': 'sposata'})
                elif ptag == 'NAME' and tag == 'NICK' and val:
                    cur['soprannome'] = val
                elif ptag in ('BIRT', 'CHR', 'BAPM', 'DEAT', 'BURI') and tag in ('DATE', 'PLAC'):
                    cur['ev'][ptag][tag] = val
                elif ptag == 'RESI' and tag in ('PLAC', 'ADDR', 'DATE') and cur['resi']:
                    cur['resi'][-1][tag] = val
                elif ptag == 'SOUR' and cur['sour']:
                    if tag == 'PAGE':
                        cur['sour'][-1]['page'] = val
                    elif tag == 'EVEN':
                        cur['sour'][-1]['even'] = val
            elif lv == 3 and padre and padre[1] == 'DATA' and tag == 'TEXT' and cur['sour']:
                cur['sour'][-1]['testo'] = val
        elif 'husb' in cur:                                # famiglia
            if lv == 1:
                if tag == 'HUSB':
                    cur['husb'] = val
                elif tag == 'WIFE':
                    cur['wife'] = val
                elif tag == 'CHIL':
                    cur['chil'].append(val)
            elif lv == 2 and padre and padre[1] == 'MARR' and tag in ('DATE', 'PLAC'):
                cur['marr'][tag] = val
        else:                                              # fonte
            if lv == 1 and tag in ('TITL', 'AUTH', '_TYPE', 'TEXT', 'PUBL', '_MEDI'):
                cur[tag] = val
        pila.append((lv, tag))
    return {'ind': ind, 'fam': fam, 'sour': sour}


def mh_id(xref):
    m = re.search(r'(\d+)', xref or '')
    return str(1000000 + int(m.group(1))) if m else ''


def etichetta(fonte):
    t = (fonte.get('_TYPE') or '').lower()
    titolo = (fonte.get('TITL') or '').lower()
    if t in ETICHETTA_TIPO:
        return ETICHETTA_TIPO[t]
    if 'familysearch' in titolo:
        return 'fs'
    if 'geni' in titolo.split() or titolo.startswith('geni'):
        return 'geni'
    if t == 'collection':
        return 'rec'
    return 'src'


def _testo_html(t):
    t = re.sub(r'<br\s*/?>|</p>', '\n', t or '')
    t = re.sub(r'<[^>]+>', '', t)
    return re.sub(r'\n{3,}', '\n\n', t).strip()


def _campi_persona(p):
    from .api_albero import data_gedcom
    ev = p['ev']
    nasc = ev.get('BIRT') or ev.get('CHR') or ev.get('BAPM') or {}
    morte = ev.get('DEAT') or ev.get('BURI') or {}
    nd, na = data_gedcom(nasc.get('DATE'))
    md, ma = data_gedcom(morte.get('DATE'))
    morto = bool(morte)
    vivente = False if morto else (True if (na and na > time.localtime().tm_year - 105) else None)
    resi = p['resi'][-1] if p['resi'] else {}
    return {'cognome': p['cognome'][:200], 'nomi': p['nomi'][:300], 'sesso': p['sesso'],
            'nascita': (nasc.get('DATE') or '')[:200], 'nascita_data': nd, 'nascita_anno': na, 'nascita_luogo': (nasc.get('PLAC') or '')[:300],
            'morte': (morte.get('DATE') or '')[:200], 'morte_data': md, 'morte_anno': ma, 'morte_luogo': (morte.get('PLAC') or '')[:300],
            'professione': '; '.join(p['occu'])[:300], 'domicilio': (resi.get('PLAC') or resi.get('ADDR') or '')[:300],
            'soprannome': p['soprannome'][:200], 'vivente': vivente, 'gedcom_id': p['id'], 'mh_id': mh_id(p['id']),
            'note': '\n\n'.join(_testo_html(n) for n in p['note'])}


def importa(testo, log=print):
    """Primo import. Rifiuta se l'albero è già stato importato. Le persone già create in elParet con lo stesso mh_id
    (collega_mh) vengono completate, non duplicate."""
    from .models import Evidenza, Famiglia, FiglioFamiglia, NomeAlternativo, PersonaAlbero
    if PersonaAlbero.objects.filter(origine='myheritage').exists():
        raise RuntimeError('l\'albero è già stato importato: un GEDCOM nuovo si può solo confrontare (--confronta)')
    g = leggi(testo)
    log(f'GEDCOM: {len(g["ind"])} persone, {len(g["fam"])} famiglie, {len(g["sour"])} fonti')
    with transaction.atomic():
        esistenti = {a.mh_id: a for a in PersonaAlbero.objects.exclude(mh_id='')}
        per_x, nuove, completate = {}, [], 0
        for ordine, (x, p) in enumerate(g['ind'].items()):
            c = _campi_persona(p)
            c['gedcom_ordine'] = ordine
            a = esistenti.get(c['mh_id'])
            if a is not None:
                vecchie = a.note
                for k, v in c.items():
                    setattr(a, k, v)
                if vecchie:
                    a.note = (c['note'] + '\n\n' if c['note'] else '') + f'[elParet prima dell\'import] {vecchie}'
                a.origine = 'myheritage'
                a.save()
                completate += 1
                per_x[x] = a
            else:
                a = PersonaAlbero(origine='myheritage', **c)
                nuove.append(a)
                per_x[x] = a
        from django.utils import timezone
        for a in nuove:
            a.sincronizzato = timezone.now()
        PersonaAlbero.objects.bulk_create(nuove, batch_size=1000)
        log(f'persone: {len(nuove)} nuove, {completate} già in elParet (da collega_mh) completate')
        nomi = [NomeAlternativo(persona=per_x[x], cognome=n['cognome'][:200], nomi=n['nomi'][:300], tipo=n['tipo'], nota='GEDCOM')
                for x, p in g['ind'].items() for n in p['nomi_alt'] if n['cognome'] or n['nomi']]
        NomeAlternativo.objects.bulk_create(nomi, batch_size=1000)
        fams, figli = [], []
        for xf, f in g['fam'].items():
            from .api_albero import data_gedcom
            md, ma = data_gedcom(f['marr'].get('DATE'))
            fam = Famiglia(partner1=per_x.get(f['husb']), partner2=per_x.get(f['wife']), matrimonio=(f['marr'].get('DATE') or '')[:200],
                           matrimonio_data=md, matrimonio_anno=ma, matrimonio_luogo=(f['marr'].get('PLAC') or '')[:300],
                           gedcom_id=xf, origine='myheritage')
            fams.append((fam, f))
        Famiglia.objects.bulk_create([f for f, _ in fams], batch_size=1000)
        for fam, f in fams:
            for i, c in enumerate(f['chil'], 1):
                if c in per_x:
                    figli.append(FiglioFamiglia(famiglia=fam, figlio=per_x[c], ordine=i))
        FiglioFamiglia.objects.bulk_create(figli, batch_size=1000, ignore_conflicts=True)
        log(f'famiglie: {len(fams)}, legami figlio: {len(figli)}, nomi alternativi: {len(nomi)}')
        ind = []
        for x, p in g['ind'].items():
            for s in p['sour']:
                fonte = g['sour'].get(s['ref'], {})
                ind.append(Evidenza(persona=per_x[x], tipo='indizio', etichetta=etichetta(fonte),
                                    titolo=(fonte.get('TITL') or fonte.get('AUTH') or '')[:300], url=s['page'][:500],
                                    testo=_testo_html(s['testo'] or s['even']), origine='myheritage'))
        Evidenza.objects.bulk_create(ind, batch_size=1000)
        log(f'indizi (fonti MyHeritage): {len(ind)}')
    return {'persone_nuove': len(nuove), 'completate': completate, 'famiglie': len(fams), 'figli': len(figli), 'indizi': len(ind)}


def ripara_testi(testo):
    """Riscrive note e testi delle fonti importati, se nessuno li ha toccati dopo l'import (correzione del lettore)."""
    from .models import Evidenza, PersonaAlbero
    g = leggi(testo)
    from datetime import timedelta
    from django.db.models import Max
    n = 0
    fine_import = PersonaAlbero.objects.filter(origine='myheritage').aggregate(m=Max('creato'))['m'] + timedelta(minutes=10)
    with transaction.atomic():
        for a in PersonaAlbero.objects.filter(origine='myheritage', aggiornato__lte=fine_import).exclude(gedcom_id=''):
            p = g['ind'].get(a.gedcom_id)
            if p:
                nuove = _campi_persona(p)['note']
                segno = "[elParet prima dell'import]"
                if segno in a.note:
                    nuove = (nuove + '\n\n' if nuove else '') + a.note[a.note.index(segno):]
                if nuove != a.note:
                    PersonaAlbero.objects.filter(pk=a.pk).update(note=nuove)
                    n += 1
    return n


def ripara_nomi(testo):
    """Allinea cognome, nomi e sesso delle persone importate alla lettura di libri.py, se nessuno le ha toccate dopo l'import."""
    from datetime import timedelta
    from django.db.models import Max
    from .models import PersonaAlbero
    g = leggi(testo)
    fine_import = PersonaAlbero.objects.filter(origine='myheritage').aggregate(m=Max('creato'))['m'] + timedelta(minutes=10)
    cambiate = []
    for a in PersonaAlbero.objects.filter(origine='myheritage', aggiornato__lte=fine_import).exclude(gedcom_id=''):
        p = g['ind'].get(a.gedcom_id)
        if p and (a.cognome, a.nomi, a.sesso) != (p['cognome'][:200], p['nomi'][:300], p['sesso']):
            a.cognome, a.nomi, a.sesso = p['cognome'][:200], p['nomi'][:300], p['sesso']
            cambiate.append(a)
    PersonaAlbero.objects.bulk_update(cambiate, ['cognome', 'nomi', 'sesso'], batch_size=1000)
    return len(cambiate)


def _norm(t):
    return re.sub(r'\s+', ' ', (t or '').strip().lower())


def in_attesa_su_mh():
    """Solo le persone che aspettiamo noi: create in elParet, senza mh_id, stato_mh «da caricare»: (nomi, cognome) -> [persone]."""
    from .models import PersonaAlbero
    out = {}
    for a in PersonaAlbero.objects.filter(origine='elparet', mh_id='', stato_mh='da caricare'):
        out.setdefault((_norm(a.nomi), _norm(a.cognome)), []).append(a)
    return out


def parenti_gedcom(g):
    """xref della persona -> mh_id di genitori, partner e figli nel GEDCOM."""
    par = {}
    for f in g['fam'].values():
        coppia = [x for x in (f['husb'], f['wife']) if x]
        for x in coppia:
            par.setdefault(x, set()).update(mh_id(y) for y in coppia + f['chil'] if y != x)
        for c in f['chil']:
            par.setdefault(c, set()).update(mh_id(y) for y in coppia)
    return par


def parenti_elparet(a):
    from .models import Famiglia
    s = set()
    for fo in a.famiglie_origine.select_related('famiglia__partner1', 'famiglia__partner2'):
        s.update(x.mh_id for x in (fo.famiglia.partner1, fo.famiglia.partner2) if x and x.mh_id)
    for f in Famiglia.objects.filter(Q(partner1=a) | Q(partner2=a)).select_related('partner1', 'partner2'):
        s.update(x.mh_id for x in (f.partner1, f.partner2) if x and x.pk != a.pk and x.mh_id)
        s.update(f.figli.exclude(figlio__mh_id='').values_list('figlio__mh_id', flat=True))
    return s


def abbina_in_attesa(c, attesa, parenti_mh=frozenset()):
    """Persona nuova del GEDCOM che è una di elParet «da caricare» (l'mh_id non è tornato dalla coda). Si abbina SOLO se:
    stesso nome e cognome, anno di nascita uguale o assente in entrambe, almeno un parente (genitore, partner o figlio) con
    lo stesso mh_id da tutte e due le parti, e un solo candidato così. Altrimenti (None, motivo) se il nome coincide: da controllare."""
    cand = attesa.get((_norm(c['nomi']), _norm(c['cognome'])), [])
    if not cand:
        return None, ''
    m = re.search(r'\d{4}', c.get('nascita') or '')
    anno = int(m.group()) if m else None
    giusti = [a for a in cand if a.nascita_anno == anno and parenti_elparet(a) & set(parenti_mh)]
    if len(giusti) == 1:
        return giusti[0], ''
    return None, (f'stesso nome di {", ".join(str(a.pk) for a in cand)} (creata in elParet, in attesa di MyHeritage) ma '
                  + ('più candidati' if len(giusti) > 1 else 'anno o parenti non combaciano') + ': non abbinata, da controllare')


DA_CONTROLLARE = os.path.join(settings.MEDIA_ROOT, 'elparet_albero', 'da_controllare.json')


def segna_da_controllare(c, motivo):
    """Persone di MyHeritage non create né abbinate dall'applica perché somigliano a una persona in attesa: restano qui
    finché Bruno non decide (api/lavori/attesa le mostra)."""
    os.makedirs(os.path.dirname(DA_CONTROLLARE), exist_ok=True)
    d = json.load(open(DA_CONTROLLARE)) if os.path.exists(DA_CONTROLLARE) else {}
    d[c['mh_id']] = {'mh_id': c['mh_id'], 'nome': f'{c["nomi"]} {c["cognome"]}'.strip(), 'nascita': c.get('nascita', ''),
                     'motivo': motivo, 'quando': time.strftime('%d/%m/%Y %H:%M')}
    json.dump(d, open(DA_CONTROLLARE, 'w'), ensure_ascii=False, indent=1)


def confronta(testo):
    """Differenze tra un GEDCOM nuovo e l'albero in elParet. Non scrive niente nell'albero: restituisce il rapporto."""
    from .models import PersonaAlbero
    g = leggi(testo)
    per_mh = {a.mh_id: a for a in PersonaAlbero.objects.exclude(mh_id='')}
    attesa = in_attesa_su_mh()
    par_g = parenti_gedcom(g)
    nuove, diverse = [], []
    campi = ('cognome', 'nomi', 'sesso', 'nascita', 'nascita_luogo', 'morte', 'morte_luogo')
    for x, p in g['ind'].items():
        c = _campi_persona(p)
        a = per_mh.get(c['mh_id'])
        if a is None:
            b, dubbio = abbina_in_attesa(c, attesa, par_g.get(x, ()))
            nuove.append({'mh_id': c['mh_id'], 'nome': f'{c["nomi"]} {c["cognome"]}'.strip(), 'nascita': c['nascita'],
                          **({'abbinata_a_elparet': b.pk} if b else {}), **({'attenzione': dubbio} if dubbio else {})})
            continue
        d = {k: {'elparet': getattr(a, k), 'gedcom': c[k]} for k in campi
             if k not in campi_di_elparet(a) and (getattr(a, k) or '') != (c[k] or '')}
        if d:
            diverse.append({'id': a.pk, 'mh_id': a.mh_id, 'nome': f'{a.nomi} {a.cognome}'.strip(), 'differenze': d})
    mh_ged = {mh_id(x) for x in g['ind']}
    solo_elparet = [{'id': a.pk, 'mh_id': a.mh_id, 'nome': f'{a.nomi} {a.cognome}'.strip()} for m, a in per_mh.items() if m not in mh_ged]
    rapporto = {'quando': time.strftime('%d/%m/%Y %H:%M'), 'nuove_nel_gedcom': nuove, 'diverse': diverse,
                'solo_in_elparet': solo_elparet,
                'riepilogo': {'nuove_nel_gedcom': len(nuove), 'diverse': len(diverse), 'solo_in_elparet': len(solo_elparet)}}
    d = os.path.join(settings.MEDIA_ROOT, 'elparet_albero')
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, time.strftime('confronto_%Y%m%d-%H%M.json'))
    json.dump(rapporto, open(f, 'w'), ensure_ascii=False, indent=1)
    rapporto['file'] = f
    return rapporto


class DirezioneVerita(RuntimeError):
    pass


def campi_di_elparet(a):
    """I campi di cui elParet è proprietario (dati ricavati dagli atti): l'import GEDCOM non li scrive."""
    return {k for k, v in (getattr(a, 'proprieta', None) or {}).items() if (v or {}).get('da') == 'elparet'}


def _toccata(o, soglia=5):
    """Cambiata in elParet dopo l'ultima sincronizzazione da MyHeritage (o, se mai sincronizzata, dopo la creazione)."""
    rif = max(x for x in (o.sincronizzato, o.creato) if x)   # creata durante un applica lungo: conta la creazione, non l'inizio
    return (o.aggiornato - rif).total_seconds() > soglia


def applica(testo, solo=None, log=print):
    """Applica un GEDCOM nuovo secondo impostazioni['verita']. solo = insieme di mh_id / @F…@ da applicare (voce per voce)."""
    from django.utils import timezone
    from . import libri
    from .api_albero import impostazioni
    from .models import Evidenza, Famiglia, FiglioFamiglia, NomeAlternativo, PersonaAlbero
    verita = impostazioni()['verita']
    if verita != 'myheritage' and not solo:
        raise DirezioneVerita("elParet comanda (verita='elparet'): un GEDCOM non si applica in blocco. Usa --confronta e poi "
                              "--applica --solo con le voci scelte una per una.")
    vale = (lambda k: True) if not solo else (lambda k: k in solo)
    g = leggi(testo)
    ora = timezone.now()
    es = {'verita': verita, 'persone_nuove': 0, 'persone_aggiornate': 0, 'persone_uguali': 0, 'famiglie_nuove': 0,
          'famiglie_aggiornate': 0, 'figli_aggiunti': 0, 'nomi_aggiunti': 0, 'indizi_aggiunti': 0,
          'rifiutate_cambiate_in_elparet': [], 'figli_tolti_su_myheritage_non_applicati': [], 'sparite_da_myheritage': []}
    campi = ('cognome', 'nomi', 'sesso', 'nascita', 'nascita_data', 'nascita_anno', 'nascita_luogo', 'morte', 'morte_data',
             'morte_anno', 'morte_luogo', 'professione', 'domicilio', 'soprannome', 'vivente', 'note', 'gedcom_id')
    with transaction.atomic():
        per_mh = {a.mh_id: a for a in PersonaAlbero.objects.exclude(mh_id='')}
        attesa = in_attesa_su_mh()
        par_g = parenti_gedcom(g)
        per_x = {}
        for ordine, (x, p) in enumerate(g['ind'].items()):
            c = _campi_persona(p)
            a = per_mh.get(c['mh_id'])
            if a is not None:
                per_x[x] = a
            if not vale(c['mh_id']):
                continue
            if a is None:
                b, dubbio = abbina_in_attesa(c, attesa, par_g.get(x, ()))
                if b is not None:                    # creata in elParet e già su MyHeritage: si abbina, non si duplica
                    PersonaAlbero.objects.filter(pk=b.pk).update(mh_id=c['mh_id'], gedcom_id=c.get('gedcom_id', ''), stato_mh='caricata')
                    b.mh_id = c['mh_id']
                    per_x[x] = per_mh[c['mh_id']] = b
                    es.setdefault('abbinate_a_elparet', []).append(f'persona {b.pk} {b.nomi} {b.cognome} = {c["mh_id"]}')
                    continue
                if dubbio:
                    es.setdefault('possibili_doppioni_non_create', []).append(f'{c["mh_id"]} {c["nomi"]} {c["cognome"]}: {dubbio}')
                    segna_da_controllare(c, dubbio)
                    continue
                a = PersonaAlbero.objects.create(origine='myheritage', gedcom_ordine=ordine, sincronizzato=ora, **c)
                per_x[x] = a
                es['persone_nuove'] += 1
                continue
            if _toccata(a):
                es['rifiutate_cambiate_in_elparet'].append(f'persona {a.pk} {a.mh_id} {a.nomi} {a.cognome}')
                continue
            for k in campi_di_elparet(a):              # proprietà elparet: l'import non li tocca, nemmeno per svuotarli
                c.pop(k, None)
            segno = "[elParet prima dell'import]"
            if segno in a.note:
                c['note'] = (c['note'] + '\n\n' if c['note'] else '') + a.note[a.note.index(segno):]
            elif a.origine != 'myheritage' and a.note:
                c['note'] = (c['note'] + '\n\n' if c['note'] else '') + f'{segno} {a.note}'
            diverso = any(getattr(a, k) != v for k, v in c.items() if k in campi)
            PersonaAlbero.objects.filter(pk=a.pk).update(**{k: v for k, v in c.items() if k in campi}, origine='myheritage',
                                                         gedcom_ordine=ordine, sincronizzato=ora,
                                                         **({'aggiornato': ora} if diverso else {}))
            es['persone_aggiornate' if diverso else 'persone_uguali'] += 1
        mh_ged = {mh_id(x) for x in g['ind']}
        es['sparite_da_myheritage'] = [f'{m} {a.nomi} {a.cognome}' for m, a in per_mh.items() if m not in mh_ged and a.origine == 'myheritage']
        # nomi alternativi nuovi
        for x, p in g['ind'].items():
            a = per_x.get(x)
            if a is None or not vale(a.mh_id):
                continue
            esistenti = set(NomeAlternativo.objects.filter(persona=a).values_list('cognome', 'nomi'))
            for n in p['nomi_alt']:
                k = (n['cognome'][:200], n['nomi'][:300])
                if (k[0] or k[1]) and k not in esistenti:
                    NomeAlternativo.objects.create(persona=a, cognome=k[0], nomi=k[1], tipo=n['tipo'], nota='GEDCOM')
                    es['nomi_aggiunti'] += 1
        # famiglie
        per_f = {f.gedcom_id: f for f in Famiglia.objects.exclude(gedcom_id='')}
        from .api_albero import data_gedcom
        for xf, f in g['fam'].items():
            if not vale(xf) and not (solo and any(vale(mh_id(y)) for y in (f['husb'], f['wife']))):
                continue
            md, ma = data_gedcom(f['marr'].get('DATE'))
            dati = {'partner1': per_x.get(f['husb']), 'partner2': per_x.get(f['wife']), 'matrimonio': (f['marr'].get('DATE') or '')[:200],
                    'matrimonio_data': md, 'matrimonio_anno': ma, 'matrimonio_luogo': (f['marr'].get('PLAC') or '')[:300]}
            fam = per_f.get(xf)
            if fam is None and (dati['partner1'] or dati['partner2']):    # famiglia creata in elParet con gli stessi partner: si abbina
                p1, p2 = dati['partner1'], dati['partner2']
                fam = Famiglia.objects.filter(gedcom_id='').filter(
                    Q(partner1=p1, partner2=p2) | Q(partner1=p2, partner2=p1)).first()
                if fam is not None:
                    Famiglia.objects.filter(pk=fam.pk).update(gedcom_id=xf)
                    es.setdefault('famiglie_abbinate_a_elparet', []).append(f'famiglia {fam.pk} = {xf}')
                    fam.gedcom_id = xf
            if fam is None:
                fam = Famiglia.objects.create(gedcom_id=xf, origine='myheritage', sincronizzato=ora, **dati)
                es['famiglie_nuove'] += 1
            elif _toccata(fam):
                es['rifiutate_cambiate_in_elparet'].append(f'famiglia {fam.pk} {xf}')
                continue
            else:
                diverso = any(getattr(fam, k) != v for k, v in dati.items())
                Famiglia.objects.filter(pk=fam.pk).update(**dati, sincronizzato=ora, **({'aggiornato': ora} if diverso else {}))
                es['famiglie_aggiornate'] += diverso
            gia = dict(FiglioFamiglia.objects.filter(famiglia=fam).values_list('figlio_id', 'ordine'))
            figli_ged = [per_x[c] for c in f['chil'] if c in per_x]
            for i, figlio in enumerate(figli_ged, 1):
                if figlio.pk not in gia:
                    FiglioFamiglia.objects.create(famiglia=fam, figlio=figlio, ordine=i)
                    es['figli_aggiunti'] += 1
            tolti = set(gia) - {x.pk for x in figli_ged}
            if tolti:
                es['figli_tolti_su_myheritage_non_applicati'].append(f'famiglia {fam.pk} {xf}: persone {sorted(tolti)}')
        # indizi nuovi (come libri.load_evid)
        import tempfile
        with tempfile.NamedTemporaryFile('w', suffix='.ged', encoding='utf-8', delete=False) as t:
            t.write(testo)
        E = libri.load_evid(t.name)
        os.unlink(t.name)
        presenti = {}
        for pid, k, ti in Evidenza.objects.filter(tipo='indizio').values_list('persona_id', 'etichetta', 'titolo'):
            presenti.setdefault(pid, set()).add((k, ti))
        nuovi = []
        for x, L in E.items():
            a = per_x.get(x)
            if a is None or not vale(a.mh_id):
                continue
            for e in L:
                if (e['k'], e['t'][:300]) not in presenti.get(a.pk, set()):
                    nuovi.append(Evidenza(persona=a, tipo='indizio', etichetta=e['k'], titolo=e['t'][:300], url=e.get('u', '')[:500],
                                          origine='myheritage'))
        Evidenza.objects.bulk_create(nuovi)
        es['indizi_aggiunti'] = len(nuovi)
    log(es)
    return es
