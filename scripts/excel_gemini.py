"""Excel degli atti estratti da Gemini (estratti_<pk>_flash.json), un foglio per tipo di registro, un atto per riga.
Uso (fuori dal container, serve openpyxl):  python scripts/excel_gemini.py <dati.json> <cartella JSON> <file.xlsx>
dati.json: {"pagine": {part_pk: [doc_pk, nome documento, order]}} esportato da elParet."""
import datetime as dt
import glob
import json
import os
import re
import sys
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = 'http://localhost:8080'
TITOLI = {'nati': 'Nati', 'morti': 'Morti', 'matrimoni': 'Matrimoni', 'pubblicazioni': 'Pubblicazioni',
          'allegati': 'Allegati matrimoni', 'indice': 'Indici', 'popolazione': 'Popolazione 1866', 'cittadinanze': 'Cittadinanze'}
# ruolo principale (colonne separate) e altri ruoli (una colonna ciascuno, in quest'ordine)
PRINCIPALE = {'nati': ['neonato'], 'morti': ['defunto'], 'matrimoni': ['sposo', 'sposa'], 'pubblicazioni': ['sposo', 'sposa'],
              'allegati': ['intestatario'], 'indice': ['iscritto', 'sposo', 'sposa'], 'popolazione': ['componente'],
              'cittadinanze': ['richiedente']}
ALTRI = {'nati': ['padre', 'madre', 'dichiarante', 'levatrice', 'testimone', 'ufficiale'],
         'morti': ['coniuge', 'padre', 'madre', 'dichiarante', 'testimone', 'ufficiale'],
         'matrimoni': ['padre dello sposo', 'madre dello sposo', 'padre della sposa', 'madre della sposa', 'testimone', 'ufficiale'],
         'pubblicazioni': ['padre dello sposo', 'madre dello sposo', 'padre della sposa', 'madre della sposa', 'opponente', 'ufficiale'],
         'allegati': ['sposo', 'sposa', 'padre', 'madre', 'padrino', 'madrina', 'parroco', 'testimone'],
         'indice': [], 'popolazione': [], 'cittadinanze': ['padre', 'madre', 'coniuge', 'testimone', 'ufficiale']}
CAMPI = [('cognome', 'Cognome'), ('nomi', 'Nome'), ('sesso', 'Sesso'), ('eta', 'Età'), ('professione', 'Professione'),
         ('domicilio', 'Domicilio'), ('paternita', 'Paternità'), ('relazione', 'Relazione'), ('data_nascita', 'Data nascita'),
         ('luogo_nascita', 'Luogo nascita'), ('note', 'Note')]
CAMPI_TIPO = {'nati': ['cognome', 'nomi', 'sesso'], 'morti': ['cognome', 'nomi', 'eta', 'professione', 'domicilio', 'paternita', 'note'],
              'matrimoni': ['cognome', 'nomi', 'eta', 'professione', 'domicilio', 'luogo_nascita', 'note'],
              'pubblicazioni': ['cognome', 'nomi', 'eta', 'professione', 'domicilio', 'note'],
              'allegati': ['cognome', 'nomi', 'paternita', 'data_nascita', 'note'], 'indice': ['cognome', 'nomi'],
              'popolazione': ['cognome', 'nomi', 'sesso', 'paternita', 'relazione', 'data_nascita', 'luogo_nascita', 'professione', 'note'],
              'cittadinanze': ['cognome', 'nomi', 'eta', 'professione', 'domicilio']}
pul = lambda x: re.sub(r'\s+', ' ', str(x or '')).strip()
norm_ruolo = lambda r: pul(r).lower().replace("dell'", 'della ').replace('padre sposo', 'padre dello sposo') \
    .replace('madre sposo', 'madre dello sposo').replace('padre sposa', 'padre della sposa').replace('madre sposa', 'madre della sposa')


def nome(p):
    return pul(f"{p.get('nomi') or ''} {p.get('cognome') or ''}")


def dettagli(p):
    d = [pul(p.get(k)) for k in ('eta', 'professione', 'domicilio') if pul(p.get(k))]
    if pul(p.get('paternita')):
        d.append(pul(p['paternita']))
    if pul(p.get('note')):
        d.append(pul(p['note']))
    return nome(p) + (f" ({', '.join(d)})" if d else '')


def anno(*testi):
    for t in testi:
        m = re.search(r'(1[6-9]\d\d)', t or '')
        if m:
            return int(m.group(1))
    return None


def unisci_continuazioni(voci):
    """Popolazione: le righe «continuazione» (pagina a fronte) si uniscono alla persona con lo stesso numero famiglia/ordine
    nella pagina precedente, solo se il numero è univoco da tutte e due le parti; le altre restano righe a sé."""
    from collections import Counter
    cont = lambda a: 'continuaz' in (a.get('descrizione') or '').lower()
    chiave = lambda v: (v[3], v[4], pul(v[5].get('numero')))   # documento, pagina, numero
    base, n_base = {}, Counter()
    for v in voci:
        if not cont(v[5]) and pul(v[5].get('numero')):
            base[chiave(v)] = v
            n_base[chiave(v)] += 1
    n_cont = Counter((v[3], v[4], pul(v[5].get('numero'))) for v in voci if cont(v[5]))
    tenute = []
    for v in voci:
        a = v[5]
        k_prec = (v[3], v[4] - 1, pul(a.get('numero')))
        if cont(a) and pul(a.get('numero')) and n_base.get(k_prec) == 1 and n_cont[chiave(v)] == 1:
            dest = base[k_prec][5]
            pd = (dest.get('persone') or [{}])[0]
            for p in a.get('persone') or []:
                for c, val in p.items():
                    if val and not pd.get(c):
                        pd[c] = val
                    elif val and c == 'note' and val not in pd.get(c, ''):
                        pd[c] = pd[c] + '; ' + val
            if not dest.get('persone'):
                dest['persone'] = [pd]
            dest['righe_continuazione'] = f"pag. {v[4] + 1}: {a.get('prima_riga')}-{a.get('ultima_riga')}"
            continue
        tenute.append(v)
    return tenute


def main(dati, cartella, uscita):
    pagine = {int(k): v for k, v in json.load(open(dati))['pagine'].items()}
    per_tipo = defaultdict(list)
    for f in glob.glob(os.path.join(cartella, 'estratti_*_flash.json')):
        d = json.load(open(f, encoding='utf-8'))
        if d['part'] not in pagine:
            continue
        doc_pk, doc_nome, ordine = pagine[d['part']]
        for n, a in enumerate(d['atti'], 1):
            per_tipo[d['tipo']].append(((doc_nome, ordine, a.get('prima_riga') or 0, n), d['part'], doc_pk, doc_nome, ordine, a))
    if 'popolazione' in per_tipo:
        per_tipo['popolazione'] = unisci_continuazioni(per_tipo['popolazione'])
    wb = Workbook()
    wb.remove(wb.active)
    conteggi = {}
    for tipo in [t for t in TITOLI if t in per_tipo]:
        atti = sorted(per_tipo[tipo], key=lambda x: x[0])
        ws = wb.create_sheet(TITOLI[tipo])
        princ, altri, campi = PRINCIPALE[tipo], ALTRI[tipo], CAMPI_TIPO[tipo]
        intest = ['N.', 'Documento', 'Pagina', 'Righe', 'Numero', 'Anno', 'Data atto', 'Data evento', 'Ora', 'Luogo', 'Descrizione']
        if tipo in ('indice',):
            intest = ['N.', 'Documento', 'Pagina', 'Righe', 'Numero', 'Anno', 'Data atto', 'Foglio del registro']
        elif tipo == 'popolazione':
            intest = ['N.', 'Documento', 'Pagina', 'Righe', 'Famiglia/ordine', 'Anno nascita', 'Contrada', 'Descrizione']
        for r in princ:
            pref = '' if len(princ) == 1 or tipo == 'indice' and r == 'iscritto' else r.capitalize() + ' – '
            intest += [pref + dict(CAMPI)[c] for c in campi]
        intest += [r.capitalize() for r in altri] + ['Altre persone', 'Incerto', 'Pagina in elParet']
        ws.append(intest)
        for i, (_k, part, doc_pk, doc_nome, ordine, a) in enumerate(atti, 1):
            pr, ur = a.get('prima_riga'), a.get('ultima_riga')
            righe = f'{pr}-{ur}' if pr and ur and pr != ur else str(pr or ur or '')
            gruppi = defaultdict(list)
            for p in a.get('persone') or []:
                gruppi[norm_ruolo(p.get('ruolo'))].append(p)
            if a.get('righe_continuazione'):
                righe += f" + {a['righe_continuazione']}"
            if tipo == 'popolazione':
                p0 = (gruppi.get('componente') or [{}])[0]
                riga = [i, doc_nome, ordine + 1, righe, pul(a.get('numero')), anno(p0.get('data_nascita')),
                        pul(a.get('luogo')), pul(a.get('descrizione'))]
            else:
                riga = [i, doc_nome, ordine + 1, righe, pul(a.get('numero')),
                        anno(a.get('data_evento'), a.get('data_atto'), doc_nome), pul(a.get('data_atto'))]
            if tipo == 'popolazione':
                pass
            elif tipo == 'indice':
                riga += [pul(a.get('descrizione'))]
            else:
                riga += [pul(a.get('data_evento')), pul(a.get('ora_evento')), pul(a.get('luogo')), pul(a.get('descrizione'))]
            usati = set()
            for r in princ:
                p = (gruppi.get(r) or [{}])[0]
                if gruppi.get(r):
                    usati.add(r)
                riga += [pul(p.get(c)) for c in campi]
            for r in altri:
                riga.append(' · '.join(dettagli(p) for p in gruppi.get(r, [])))
                usati.add(r)
            extra = [f'{ruolo}: {dettagli(p)}' for ruolo, ps in gruppi.items() if ruolo not in usati for p in ps]
            extra += [f'{r} (2°): {dettagli(p)}' for r in princ for p in gruppi.get(r, [])[1:]]
            riga += [' · '.join(extra), pul(a.get('incerto')), f'{BASE}/goocr/claude/oracolo-gemini/libera/{part}/']
            ws.append(riga)
        conteggi[TITOLI[tipo]] = len(atti)
    note = wb.create_sheet('Note')
    for r in [['Atti', ', '.join(f'{k}: {v}' for k, v in conteggi.items())],
              ['Come', 'pagina intera letta da gemini-3.8-flash (Vertex AI, modalità batch), atti estratti dal testo letto, dicembre 2026'],
              ['Pagina', 'numero della pagina nel documento di elParet (1 = prima immagine)'],
              ['Righe', 'righe della lettura di Gemini su quella pagina (prima-ultima), come nella pagina «Pagina in elParet»'],
              ['Date', 'gg/mm/aaaa, come testo (Excel non gestisce date prima del 1900); «Anno» è un numero, per filtrare e ordinare'],
              ['Nomi', 'con la grafia del documento; abbreviazioni sciolte'],
              ['Persone', 'colonne per ruolo: nome cognome (età, professione, domicilio, paternità, note); più persone separate da «·»'],
              ['Link', 'si aprono con elParet acceso (http://localhost:8080)'],
              ['Creato', dt.datetime.now().strftime('%d/%m/%Y %H:%M')]]:
        note.append(r)
    formatta(wb)
    wb.save(uscita)
    print('FILE', uscita, conteggi)


def formatta(wb):
    base, link = Font(name='Arial', size=10), Font(name='Arial', size=10, color='0563C1', underline='single')
    testa, fondo = Font(name='Arial', size=10, bold=True, color='FFFFFF'), PatternFill('solid', fgColor='2F3E46')
    for w in wb.worksheets:
        if w.title == 'Note':
            for r in w.iter_rows():
                r[0].font = Font(name='Arial', size=10, bold=True)
                r[1].font = base
                r[1].alignment = Alignment(wrap_text=True, vertical='top')
            w.column_dimensions['A'].width, w.column_dimensions['B'].width = 14, 110
            continue
        for row in w.iter_rows(min_row=2):
            for c in row:
                c.font = base
                if isinstance(c.value, str) and c.value.startswith('http'):
                    c.hyperlink, c.value, c.font = c.value, 'apri', link
                    c.alignment = Alignment(horizontal='center')
                elif isinstance(c.value, int):
                    c.alignment = Alignment(horizontal='center')
        for c in w[1]:
            c.font, c.fill = testa, fondo
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        w.row_dimensions[1].height = 30
        w.auto_filter.ref = w.dimensions
        w.freeze_panes = 'E2'
        for col in w.columns:
            v = sorted(len(str(c.value)) for c in list(col)[1:] if c.value is not None)
            lun = v[int(len(v) * 0.95)] if v else 0
            w.column_dimensions[get_column_letter(col[0].column)].width = min(40, max(len(str(col[0].value)) * 0.9 + 2, lun + 2, 6))


if __name__ == '__main__':
    main(*sys.argv[1:4])
