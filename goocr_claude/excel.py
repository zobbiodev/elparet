"""elParet: esportazione Excel (compatibile Excel 2013) dell'archivio A2A.

Fogli: Leggimi, Fonti, Eventi, Persone, Relazioni (tabelle Excel con i dati) e Vista
(una riga per evento, tutte formule INDEX/MATCH con riferimenti strutturati: si aggiorna
se si correggono i dati nelle tabelle).
"""
import io
import os
import sys

_VENDOR = os.path.join(os.path.dirname(__file__), 'vendor')
if _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)

from openpyxl import Workbook                      # noqa: E402
from openpyxl.styles import Font                   # noqa: E402
from openpyxl.utils import get_column_letter       # noqa: E402
from openpyxl.worksheet.table import Table, TableStyleInfo  # noqa: E402

from .models import RUOLO_PRINCIPALE  # noqa: E402


def _tabella(ws, nome, intestazioni, righe, larghezze=None, stile='TableStyleMedium2'):
    ws.append(intestazioni)
    for r in righe:
        ws.append(r)
    n = max(len(righe), 1)
    if not righe:
        ws.append([None] * len(intestazioni))
    ref = f'A1:{get_column_letter(len(intestazioni))}{n + 1}'
    t = Table(displayName=nome, ref=ref)
    t.tableStyleInfo = TableStyleInfo(name=stile, showRowStripes=True)
    ws.add_table(t)
    ws.freeze_panes = 'A2'
    for i, w in enumerate(larghezze or [], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    return n


def crea(eventi, base_url=''):
    """eventi: queryset di Evento (con fonte, persone, relazioni). Restituisce i byte del file .xlsx."""
    eventi = list(eventi.select_related('fonte').prefetch_related('persone', 'relazioni'))
    fonti = {e.fonte_id: e.fonte for e in eventi}
    wb = Workbook()
    wb.calculation.fullCalcOnLoad = True

    ws = wb.active
    ws.title = 'Leggimi'
    for riga in [
        ['elParet - archivio indicizzato (modello A2A, termini dei registri napoleonici)'],
        [''],
        ['Fonti', 'registri e pagine da cui vengono i dati, con tipo di documento (Nati, Morti, Matrimoni, '
                  'Pubblicazioni, Allegati), forma (Indice/Atti), periodo e tipo di pagina (Indice, Atto, Allegato...)'],
        ['Eventi', 'un atto o una voce d\'indice: Nascita, Morte, Matrimonio, Pubblicazione, Allegato'],
        ['Persone', 'le persone come compaiono in ciascun evento'],
        ['Relazioni', 'il ruolo di ogni persona nell\'evento (Neonato, Defunto, Coniuge, Padre, Madre, Testimone...)'],
        ['Vista', 'una riga per evento, solo formule: si aggiorna correggendo le altre tabelle'],
        [''],
        ['Nota', 'per aggiungere eventi a mano: una riga in Eventi e una riga in fondo alla tabella Vista (le formule si copiano da sole)'],
        ['Fonte dei dati', 'elParet, basato su eScriptorium (EPHE/PSL, licenza MIT)'],
    ]:
        ws.append(riga)
    ws['A1'].font = Font(bold=True, size=13)
    ws.column_dimensions['A'].width = 16
    ws.column_dimensions['B'].width = 110

    ws = wb.create_sheet('Fonti')
    _tabella(ws, 'Fonti', ['IdFonte', 'Archivio', 'Fondo', 'Comune', 'TipoRegistro', 'TipoDocumento', 'Forma', 'Periodo',
                           'Anni', 'Segnatura', 'Registro', 'Pagina', 'TipoPagina', 'Link'],
             [[f.pk, f.archivio, f.fondo, f.comune, f.tipo_registro, f.tipo_documento, f.forma, f.periodo, f.anni,
               f.segnatura, f.registro, f.pagina, f.tipo_pagina, base_url + f.link] for f in fonti.values()],
             [8, 28, 24, 18, 22, 14, 8, 13, 11, 11, 50, 8, 13, 50])

    ws = wb.create_sheet('Eventi')
    _tabella(ws, 'Eventi', ['IdEvento', 'IdFonte', 'Tipo', 'Origine', 'Data', 'Anno', 'Foglio', 'NumeroAtto', 'Luogo',
                            'RuoloPrincipale', 'Note', 'TestoData', 'Trascrizione', 'CorrettoAMano'],
             [[e.pk, e.fonte_id, e.tipo, e.origine, e.data, e.anno, e.foglio, e.numero_atto, e.luogo,
               RUOLO_PRINCIPALE.get(e.tipo, 'Altro'), e.avvisi, e.data_testo, e.trascrizione,
               'sì' if e.corretto_a_mano else ''] for e in eventi],
             [9, 8, 13, 9, 11, 7, 7, 10, 18, 15, 30, 40, 24, 12])
    for c in ws['E'][1:]:
        c.number_format = 'dd/mm/yyyy'

    persone = [p for e in eventi for p in e.persone.all()]
    ws = wb.create_sheet('Persone')
    _tabella(ws, 'Persone', ['IdPersona', 'IdEvento', 'Cognome', 'Nomi', 'Sesso', 'Eta', 'Professione', 'Domicilio', 'Testo'],
             [[p.pk, p.evento_id, p.cognome, p.nomi, p.sesso, p.eta, p.professione, p.domicilio, p.testo] for p in persone],
             [10, 9, 18, 26, 6, 8, 18, 18, 50])

    rel = [r for e in eventi for r in e.relazioni.all()]
    T = 'Relazioni[[#This Row],[{}]]'
    chiave = f'={T.format("IdEvento")}&"|"&{T.format("Ruolo")}&"|"&{T.format("Ordine")}'
    trova = f'MATCH({T.format("IdPersona")},Persone[IdPersona],0)'
    nome = f'=TRIM(INDEX(Persone[Cognome],{trova})&" "&INDEX(Persone[Nomi],{trova}))'
    ws = wb.create_sheet('Relazioni')
    _tabella(ws, 'Relazioni', ['IdEvento', 'IdPersona', 'Ruolo', 'Ordine', 'Chiave', 'NomeCompleto'],
             [[r.evento_id, r.persona_id, r.ruolo, r.ordine, chiave, nome] for r in rel],
             [9, 10, 18, 7, 26, 34])

    V = 'Vista[[#This Row],[IdEvento]]'
    ev = lambda col: f'INDEX(Eventi[{col}],MATCH({V},Eventi[IdEvento],0))'
    per = lambda ruolo, n=1: f'=IFERROR(INDEX(Relazioni[NomeCompleto],MATCH({V}&"|{ruolo}|{n}",Relazioni[Chiave],0)),"")'
    fonte = lambda col: f'=IFERROR(INDEX(Fonti[{col}],MATCH({ev("IdFonte")},Fonti[IdFonte],0))&"","")'
    colonne = [
        ('IdEvento', lambda i: f'=IFERROR(INDEX(Eventi[IdEvento],ROW()-ROW(Vista[[#Headers],[IdEvento]])),"")', 9),
        ('Tipo', lambda i: f'=IFERROR({ev("Tipo")}&"","")', 13),
        ('Data', lambda i: f'=IFERROR(IF({ev("Data")}="","",{ev("Data")}),"")', 11),
        ('Anno', lambda i: f'=IFERROR({ev("Anno")}&"","")', 7),
        ('Foglio', lambda i: f'=IFERROR({ev("Foglio")}&"","")', 7),
        ('Atto', lambda i: f'=IFERROR({ev("NumeroAtto")}&"","")', 7),
        ('Persona', lambda i: f'=IFERROR(INDEX(Relazioni[NomeCompleto],MATCH({V}&"|"&{ev("RuoloPrincipale")}&"|1",Relazioni[Chiave],0)),"")', 30),
        ('Padre', lambda i: per('Padre'), 22),
        ('Madre', lambda i: per('Madre'), 22),
        ('Coniuge', lambda i: per('Coniuge', 2), 30),
        ('Testimone1', lambda i: per('Testimone', 1), 22),
        ('Testimone2', lambda i: per('Testimone', 2), 22),
        ('TipoDocumento', lambda i: fonte('TipoDocumento'), 14),
        ('Forma', lambda i: fonte('Forma'), 8),
        ('Registro', lambda i: fonte('Registro'), 46),
        ('Pagina', lambda i: fonte('Pagina'), 7),
        ('TipoPagina', lambda i: fonte('TipoPagina'), 12),
        ('Immagine', lambda i: f'=IFERROR(HYPERLINK(INDEX(Fonti[Link],MATCH({ev("IdFonte")},Fonti[IdFonte],0)),"apri"),"")', 9),
        ('Note', lambda i: f'=IFERROR({ev("Note")}&"","")', 30),
    ]
    ws = wb.create_sheet('Vista', 1)
    _tabella(ws, 'Vista', [c[0] for c in colonne], [[c[1](i) for c in colonne] for i in range(len(eventi))],
             [c[2] for c in colonne], stile='TableStyleLight9')
    for c in ws['C'][1:]:
        c.number_format = 'dd/mm/yyyy'
    wb.active = 1

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
