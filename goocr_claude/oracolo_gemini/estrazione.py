"""Estrazione degli atti dal testo già letto da Gemini (pagina intera), per ogni tipo di registro.

Uno schema unico per tutti i tipi: l'atto con numero, date, luogo e un elenco di persone con il loro ruolo. Le consegne
cambiano per tipo (nati, morti, matrimoni, pubblicazioni, allegati, indici, popolazione). Il risultato va in
estratti_<pk>_<profilo>.json (gli atti di battesimo del Settecento restano in atti_<pk>_<profilo>.json, con il loro schema).
"""
import json
import os
import re

from . import config
from .funzioni import CARTELLA, _lettura, _salva_json

TIPI = ('indice', 'allegati', 'pubblicazioni', 'matrimoni', 'morti', 'nati', 'popolazione', 'cittadinanze')


def tipo_documento(nome):
    n = nome.lower()
    for chiave, tipo in (('indic', 'indice'), ('allegat', 'allegati'), ('pubblicaz', 'pubblicazioni'), ('matrim', 'matrimoni'),
                         ('mort', 'morti'), ('popolaz', 'popolazione'), ('cittadin', 'cittadinanze'), ('nat', 'nati')):
        if chiave in n:
            return tipo
    return None


_PERSONA = {'type': 'OBJECT', 'required': ['ruolo'], 'properties': {
    'ruolo': {'type': 'STRING', 'description': 'uno dei ruoli elencati nella consegna'},
    'nomi': {'type': 'STRING'}, 'cognome': {'type': 'STRING'},
    'sesso': {'type': 'STRING', 'description': 'M o F se ricavabile, altrimenti vuoto'},
    'eta': {'type': 'STRING', 'description': 'età come scritta (es. «25 anni», «mesi 3»)'},
    'professione': {'type': 'STRING'}, 'domicilio': {'type': 'STRING', 'description': 'comune, contrada o casa'},
    'paternita': {'type': 'STRING', 'description': 'nome del padre se scritto accanto alla persona («di Giuseppe», «fu Pietro»)'},
    'data_nascita': {'type': 'STRING', 'description': 'GG/MM/AAAA'}, 'luogo_nascita': {'type': 'STRING'},
    'relazione': {'type': 'STRING', 'description': 'relazione col capo famiglia, o altra relazione scritta'},
    'note': {'type': 'STRING', 'description': 'stato civile, defunto («fu»), firma o non sa scrivere, altro'}}}

SCHEMA = {'type': 'OBJECT', 'required': ['atti'], 'properties': {'atti': {'type': 'ARRAY', 'items': {
    'type': 'OBJECT', 'required': ['prima_riga', 'ultima_riga', 'persone'], 'properties': {
        'prima_riga': {'type': 'INTEGER'}, 'ultima_riga': {'type': 'INTEGER'},
        'numero': {'type': 'STRING', 'description': 'numero dell\'atto, della voce o della famiglia, come scritto'},
        'data_atto': {'type': 'STRING', 'description': 'GG/MM/AAAA: data in cui l\'atto è redatto'},
        'data_evento': {'type': 'STRING', 'description': 'GG/MM/AAAA: nascita, morte, matrimonio, pubblicazione'},
        'ora_evento': {'type': 'STRING'},
        'luogo': {'type': 'STRING', 'description': 'comune / contrada dell\'evento'},
        'descrizione': {'type': 'STRING', 'description': 'per allegati: che documento è; per indici: foglio del registro'},
        'persone': {'type': 'ARRAY', 'items': _PERSONA},
        'incerto': {'type': 'STRING', 'description': 'cosa è dubbio o illeggibile, vuoto se nulla'}}}}}}

COMUNE = (
    'Qui sotto c\'è la trascrizione (già fatta) di una pagina, riga per riga e numerata, più come contesto la pagina '
    'precedente e l\'inizio della successiva. Estrai SOLO gli atti della pagina corrente: un atto cominciato nella pagina '
    'precedente appartiene a quella e non va estratto; un atto che comincia in fondo alla pagina corrente e continua nella '
    'successiva va estratto e completato con le righe della successiva. prima_riga e ultima_riga sono i numeri delle righe '
    'della pagina corrente.\n'
    'Regole: date in GG/MM/AAAA (date scritte in lettere: «il giorno venti sette Genaro mille otto cento e undeci» = '
    '27/01/1811); «detto», «sud.o», «suddetto» = stessa data/luogo già nominati; mesi abbreviati: Febb., Febb°, Febbr., Fbb = febbraio (02), mai settembre: la F corsiva somiglia a un 7, ma «Febb» finisce in bb senza la r; Sett., 7bre = 09; 8bre = 10; 9bre = 11; Xbre, 10bre = 12. '
    'Nomi e cognomi con la grafia del documento, senza correggerla né modernizzarla; sciogli solo le abbreviazioni '
    '(Gio.=Giovanni, Batta=Battista, Ant.o=Antonio, Fran.co=Francesco). «fu», «q.m», «quondam» = defunto: scrivilo in note '
    'della persona defunta, o in paternita («fu Pietro»). Se un dato è illeggibile lascialo vuoto e dillo in «incerto». '
    'Non inventare nulla: ciò che non c\'è resta vuoto. Se la pagina è vuota o è solo una copertina/intestazione, '
    'rispondi con atti vuoto.\n')

CONSEGNE = {
    'nati': ('Registro degli atti di NASCITA dello stato civile napoleonico (Regno d\'Italia, 1806-1815). Un atto per '
             'nascita. Ruoli: neonato (con sesso), padre, madre, dichiarante (se diverso dal padre: levatrice, '
             'parente…), testimone (uno per testimone), ufficiale (l\'ufficiale dello stato civile o il delegato), '
             'levatrice. data_atto = giorno in cui si presenta; data_evento e ora_evento = nascita; luogo = comune o '
             'contrada della nascita. Età, professione e domicilio delle persone se scritti.'),
    'morti': ('Registro degli atti di MORTE dello stato civile napoleonico (1806-1815). Un atto per defunto. Ruoli: defunto '
              '(con età, professione, domicilio, stato civile in note), coniuge (vivente o defunto), padre, madre, '
              'dichiarante (uno per dichiarante), testimone, ufficiale. data_atto = giorno della dichiarazione; '
              'data_evento e ora_evento = morte; luogo = dove è morto.'),
    'matrimoni': ('Registro degli atti di MATRIMONIO (e divorzio) dello stato civile napoleonico (1806-1815). Un atto per '
                  'matrimonio. Ruoli: sposo, sposa (con età, professione, domicilio, luogo_nascita), padre dello sposo, '
                  'madre dello sposo, padre della sposa, madre della sposa (scrivi «defunto» in note se «fu»), testimone '
                  '(uno per testimone), ufficiale. data_evento = celebrazione. Se è un divorzio scrivilo in descrizione. '
                  'I genitori degli sposi vanno SEMPRE come persone a sé con il loro ruolo (non solo nella relazione '
                  'dello sposo), anche se defunti (note: «defunto»).'),
    'pubblicazioni': ('Registro delle PUBBLICAZIONI di matrimonio e delle opposizioni (stato civile napoleonico, 1806-1815). '
                      'Un atto per pubblicazione (o opposizione). Ruoli: sposo, sposa, padre dello sposo, madre dello sposo, '
                      'padre della sposa, madre della sposa, opponente, ufficiale. data_atto = giorno della pubblicazione; '
                      'in descrizione scrivi «prima pubblicazione», «seconda pubblicazione», «opposizione» ecc. I genitori '
                      'degli sposi vanno SEMPRE come persone a sé con il loro ruolo, anche se defunti (note: «defunto»).'),
    'allegati': ('ALLEGATI agli atti di matrimonio (1806-1815): fedi di nascita o di battesimo, fedi di morte, consensi dei '
                 'genitori, certificati di pubblicazione, attestati. Un atto per documento allegato (anche se occupa più '
                 'pagine: estrailo dove comincia). descrizione = tipo di documento («fede di battesimo di …», «consenso '
                 'paterno», «fede di morte»). Ruoli: intestatario (la persona di cui è il documento: battezzato, defunto), '
                 'sposo, sposa, padre, madre, padrino, madrina, parroco (o chi firma), testimone. data_evento = data del '
                 'fatto certificato (nascita, battesimo, morte), data_atto = data del rilascio.'),
    'indice': ('TAVOLA ALFABETICA (indice) degli atti dello stato civile napoleonico: colonne «Cognome e Nome», «Data '
               'dell\'atto», «Foglio del registro». Una voce per riga dell\'indice (per i matrimoni una voce può avere sposo '
               'e sposa). Ruoli: iscritto (la persona dell\'indice), oppure sposo e sposa. data_atto = «Data dell\'atto» '
               'GG/MM/AAAA (l\'anno è quello del registro se non scritto); descrizione = foglio del registro come scritto; '
               'numero = numero dell\'atto se c\'è. Gli «idem», «id.», «detto» ripetono il valore della riga sopra.'),
    'popolazione': ('Registro di POPOLAZIONE (anagrafe del 1866): fogli di famiglia con colonne numero d\'ordine, cognome e '
                    'nome, paternità, maternità, relazione col capo famiglia, luogo e data di nascita, stato civile, '
                    'professione, ecc. Ogni foglio può continuare sulla pagina a fronte con altre colonne per le stesse '
                    'persone. Un atto per PERSONA (riga della tabella): numero = «<numero famiglia>/<numero d\'ordine>» '
                    '(es. «545/3»); persone = la sola persona con ruolo «componente», con nomi, cognome, paternita, '
                    'relazione, luogo_nascita, data_nascita, professione, note (maternità, stato civile, morte, '
                    'emigrazione, altre colonne). «id», «idem», «"» ripetono il valore sopra (il cognome della riga sopra). '
                    'luogo = contrada di abitazione della famiglia. Se la pagina contiene solo le colonne di destra di '
                    'persone già elencate nella pagina precedente (pagina a fronte, senza cognomi), estrai una voce per '
                    'riga con i dati di queste colonne e con numero = lo stesso «<famiglia>/<ordine>» della persona '
                    'corrispondente nella pagina precedente (la n-esima riga della tabella è la n-esima persona), e '
                    'descrizione = «continuazione»; nomi e cognome solo se scritti.'),
    'cittadinanze': ('Registro di CITTADINANZE (1866). Un atto per persona o dichiarazione. Ruoli: richiedente, padre, '
                     'madre, coniuge, testimone, ufficiale.'),
}

SISTEMA = ('Sei un archivista esperto di registri parrocchiali e di stato civile lombardi (Sale Marasino e Lago d\'Iseo, '
           'XVIII-XIX secolo). Estrai dati da trascrizioni già fatte; rispondi solo con il JSON richiesto.')


def testo_pagina(part_pk, profilo='flash'):
    d = _lettura(part_pk, profilo)
    return [r['testo'] for r in d['lette']] if d else None


INTESTAZIONE = re.compile(r'^\s*N[.°o]*\s*\d+\b', re.I)          # «N.o 12.», «N° 3»: inizio di un atto
DATA_SCRITTA = re.compile(r'(anno mille|mille\s*otto|\b1[78]\d\d\b)', re.I)
REGISTRI = ('nati', 'morti', 'matrimoni')


def atti_attesi(righe):
    """Quanti atti iniziano nella pagina, dalle intestazioni «N.o …» a inizio riga."""
    return sum(1 for r in righe or [] if INTESTAZIONE.match(r))


def sospetta(part_pk, tipo, profilo='flash'):
    """Estrazione da rifare: in un registro nessun atto ha la data, ma il testo letto ne ha di scritte (Gemini a volte
    risponde con un solo atto, senza numero né data, e campi pieni di commenti: pagina 2195 di Caino)."""
    if tipo not in REGISTRI:
        return False
    d, righe = letti(part_pk, profilo), testo_pagina(part_pk, profilo)
    atti = (d or {}).get('atti') or []
    if not atti or righe is None or any(a.get('data_atto') or a.get('data_evento') for a in atti):
        return False
    return len(DATA_SCRITTA.findall('\n'.join(righe))) >= 2


def contenuti(part, profilo='flash'):
    """Il prompt (testo) per una pagina; None se la pagina non è ancora stata letta."""
    from core.models import DocumentPart
    righe = testo_pagina(part.pk, profilo)
    if righe is None:
        return None
    tipo = tipo_documento(part.document.name) or 'nati'
    prec = DocumentPart.objects.filter(document_id=part.document_id, order=part.order - 1).first()
    succ = DocumentPart.objects.filter(document_id=part.document_id, order=part.order + 1).first()
    t_prec = testo_pagina(prec.pk, profilo) if prec else None
    t_succ = (testo_pagina(succ.pk, profilo) or [])[:12] if succ else []
    attesi = atti_attesi(righe) if tipo in REGISTRI else 0
    conta = (f'Nella pagina corrente iniziano {attesi} atti (righe «N.o …»): estraili tutti, ciascuno con numero e data, '
             'più l\'eventuale atto che continua dalla pagina precedente.\n') if attesi else ''
    return (f'Registro «{part.document.name}», pagina {part.order + 1}.\n' + CONSEGNE[tipo] + '\n' + COMUNE + '\n' + conta +
            '\n=== PAGINA PRECEDENTE (solo contesto) ===\n' + ('\n'.join(t_prec) if t_prec else '(nessuna)') +
            '\n\n=== PAGINA CORRENTE ===\n' + '\n'.join(f'{i}: {t}' for i, t in enumerate(righe, 1)) +
            '\n\n=== INIZIO DELLA PAGINA SUCCESSIVA (solo contesto) ===\n' + ('\n'.join(t_succ) or '(nessuna)'))


def salva(part, dati, profilo='flash'):
    """Righe di elParet abbinate a ogni atto, poi estratti_<pk>_<profilo>.json."""
    d = _lettura(part.pk, profilo) or {}
    riga_di = {i: int(pk) for pk, i in d.get('abbinate', {}).items()}
    atti = []
    for a in dati.get('atti') or []:
        p, u = a.get('prima_riga') or 0, a.get('ultima_riga') or a.get('prima_riga') or 0
        a['righe_id'] = [riga_di[i - 1] for i in range(p, u + 1) if (i - 1) in riga_di]
        atti.append(a)
    _salva_json(f'estratti_{part.pk}_{profilo}.json', {'part': part.pk, 'profilo': profilo, 'modello': config.modello(profilo),
                                                        'tipo': tipo_documento(part.document.name), 'atti': atti})
    return atti


def estrai(part, profilo='flash', pensiero='LOW'):
    """In tempo reale (per le prove): una chiamata, poi salva."""
    from .client import chiama
    c = contenuti(part, profilo)
    if c is None:
        raise ValueError(f'la pagina {part.pk} non è ancora stata letta da Gemini a pagina intera')
    dati = chiama('estratti', profilo, [c], SCHEMA, SISTEMA, parte=part.pk, pensiero=pensiero)
    return salva(part, dati, profilo)


def letti(part_pk, profilo='flash'):
    percorso = os.path.join(CARTELLA, f'estratti_{part_pk}_{profilo}.json')
    if not os.path.exists(percorso):
        return None
    with open(percorso, encoding='utf-8') as f:
        return json.load(f)
