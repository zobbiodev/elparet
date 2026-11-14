"""elParet: esportazione Excel (compatibile Excel 2013) dell'archivio.

Fogli: Archivio (la stessa vista della pagina Archivio di elParet: stesse colonne, stesso ordine, stessi filtri;
con il flag «immagini» la striscia della riga letta è l'immagine del commento sul cognome), poi Fonti, Eventi,
Persone, Relazioni (i dati) e Leggimi. Tabelle in stile Excel 2013 «Medio 1»: intestazione nera, righe alternate grigie.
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


def _tabella(ws, nome, intestazioni, righe, larghezze=None, stile='TableStyleMedium1'):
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


def _fogli_dati(wb, eventi, base_url=''):
    """Fogli Fonti, Eventi, Persone, Relazioni. eventi: lista di Evento."""
    fonti = {e.fonte_id: e.fonte for e in eventi}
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



def _larghezze(intest, righe, minimo=6, massimo=60):
    out = []
    for i, h in enumerate(intest):
        lun = max([len(str(h))] + [len(str(r[i])) for r in righe[:3000] if r[i] is not None])
        out.append(max(minimo, min(massimo, lun + 2)))
    return out


MAX_IMMAGINI = 3000      # oltre, il file diventa troppo pesante da aprire
ALT_COMMENTO = 120       # px dell'immagine nel commento (cognome e data)
LARG_MAX_COMMENTO = 1400  # px di larghezza massima dell'immagine nel commento


def _immagini_righe(eventi, avanzamento=None):
    """{indice riga: PNG} con la striscia della prima riga di ogni evento (una pagina aperta una volta sola)."""
    import re
    from collections import defaultdict
    from PIL import Image, ImageOps
    from core.models import Line
    from .views import _ritaglio
    # chiave: n per il commento del cognome (prima riga), (n, 'd') per quello della data (seconda riga, se c'è)
    prima, data = {}, {}
    for n, e in enumerate(eventi[:MAX_IMMAGINI]):
        m = re.findall(r'\d+', e.righe or '')
        if m:
            prima[n] = int(m[0])
        if len(m) > 1:
            data[n] = int(m[1])
    voci_tutte = list(prima.items()) + [((n, 'd'), pk) for n, pk in data.items()]
    linee = {l.pk: l for l in Line.objects.filter(pk__in={pk for _, pk in voci_tutte}).select_related('document_part')}
    per_pagina = defaultdict(list)
    for chiave, pk in voci_tutte:
        if pk in linee:
            per_pagina[linee[pk].document_part_id].append((chiave, linee[pk]))
    out = {}
    for i, (pid, voci) in enumerate(per_pagina.items()):
        if avanzamento:
            avanzamento(i, len(per_pagina))
        try:
            with Image.open(voci[0][1].document_part.image.file.name) as im:
                im = ImageOps.exif_transpose(im).convert('L')
                for n, line in voci:
                    c = _ritaglio(im, line)
                    if c is None:
                        continue
                    w = min(LARG_MAX_COMMENTO, max(60, int(c.width * ALT_COMMENTO / c.height)))
                    c = c.resize((w, ALT_COMMENTO), Image.LANCZOS)
                    buf = io.BytesIO()
                    c.save(buf, 'PNG', optimize=True)
                    out[n] = (buf.getvalue(), w, ALT_COMMENTO)
        except Exception:
            continue
    return out


def _ancora(c0, r0, w, h, px):
    """Ancoraggio del commento a pixel reali: l'immagine conserva le sue proporzioni w×h anche con colonne di larghezza diversa.
    c0 = colonna di partenza (0-based), r0 = riga di partenza (0-based), px = larghezza in pixel di ogni colonna."""
    def larg(i):
        return px[i] if i < len(px) else 64
    off_l = 4
    rem, i = w + off_l, c0
    while rem > larg(i):
        rem -= larg(i)
        i += 1
    hpx = h + 2                                    # le righe sono alte 20 px
    return f'{c0}, {off_l}, {r0}, 2, {i}, {int(rem)}, {r0 + hpx // 20}, {hpx % 20}'


def _vml(note, px=None):
    """VML dei commenti in stile Excel, con l'immagine come riempimento. note: [(riga0, col0, w, h, rid)]."""
    forme = []
    for i, (r, c, w, h, rid) in enumerate(note):
        fill = (f'<v:fill o:relid="{rid}" o:title="" recolor="t" rotate="t" type="frame"/>' if rid
                else '<v:fill color2="#ffffe1"/>')
        ancora = _ancora(c + 1, max(0, r - 1), w, h, px or [])
        forme.append(
            f'<v:shape id="_x0000_s{1025 + i}" type="#_x0000_t202" style="position:absolute;margin-left:{(c + 1) * 48 + 10}pt;'
            f'margin-top:{r * 15 + 2}pt;width:{w * 0.75:.1f}pt;height:{h * 0.75:.1f}pt;z-index:{i + 1};visibility:hidden" '
            f'fillcolor="#ffffe1" o:insetmode="auto">{fill}<v:shadow on="t" color="black" obscured="t"/>'
            '<v:path o:connecttype="none"/><v:textbox style="mso-direction-alt:auto"><div style="text-align:left"></div></v:textbox>'
            f'<x:ClientData ObjectType="Note"><x:MoveWithCells/><x:SizeWithCells/>'
            f'<x:Anchor>{ancora}</x:Anchor>'
            f'<x:AutoFill>False</x:AutoFill><x:Row>{r}</x:Row><x:Column>{c}</x:Column></x:ClientData></v:shape>')
    return ('<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
            'xmlns:x="urn:schemas-microsoft-com:office:excel"><o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="1"/>'
            '</o:shapelayout><v:shapetype id="_x0000_t202" coordsize="21600,21600" o:spt="202" path="m,l,21600r21600,l21600,xe">'
            '<v:stroke joinstyle="miter"/><v:path gradientshapeok="t" o:connecttype="rect"/></v:shapetype>'
            + ''.join(forme) + '</xml>')


def _metti_immagini(xlsx, note, immagini, px=None):
    """Sostituisce il VML dei commenti del primo foglio con uno che ha le immagini come sfondo."""
    import re
    import zipfile
    zin = zipfile.ZipFile(io.BytesIO(xlsx))
    rels = zin.read('xl/worksheets/_rels/sheet1.xml.rels').decode()
    m = re.search(r'Target="/?(?:xl/)?([^"]*\.vml)"', rels)
    if not m:
        return xlsx
    vml = 'xl/' + m.group(1).lstrip('/').replace('../', '')
    vml_rels = vml.rsplit('/', 1)[0] + '/_rels/' + vml.rsplit('/', 1)[1] + '.rels'
    rel_xml = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    media = {}
    note2 = []
    for (r, c, n) in note:
        if n in immagini:
            dati, w, h = immagini[n]
            rid = f'rId{len(media) + 1}'
            media[rid] = (f'xl/media/elparet_riga{len(media) + 1}.png', dati)
            rel_xml.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" '
                           f'Target="../media/elparet_riga{len(media)}.png"/>')
            note2.append((r, c, w, h, rid))
        else:
            note2.append((r, c, 300, 40, ''))
    rel_xml.append('</Relationships>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for it in zin.infolist():
            d = zin.read(it.filename)
            if it.filename == vml:
                d = _vml(note2, px).encode()
            elif it.filename == '[Content_Types].xml' and b'Extension="png"' not in d:
                d = d.replace(b'<Default Extension="xml"', b'<Default Extension="png" ContentType="image/png"/><Default Extension="xml"', 1)
            z.writestr(it, d)
        z.writestr(vml_rels, ''.join(rel_xml))
        for nome, dati in media.values():
            z.writestr(nome, dati)
    return out.getvalue()


def crea_vista(user, q='', liv=0, immagini=False, base_url='', avanzamento=None, ids=None):
    """Excel con la stessa vista della pagina Archivio. ids: le righe visibili dopo i filtri (None = tutte).
    Restituisce i byte del file .xlsx."""
    from openpyxl.comments import Comment
    from .pagine import COLONNE_ARCHIVIO, righe_archivio
    lista, righe, _ = righe_archivio(user, q, liv, limite=200000)
    if ids is not None:
        scelte = {n for n, e in enumerate(lista) if e.pk in ids}
        lista = [e for n, e in enumerate(lista) if n in scelte]
        righe = [r for n, r in enumerate(righe) if n in scelte]
    from django.db.models import prefetch_related_objects
    prefetch_related_objects(lista, 'persone', 'relazioni')
    wb = Workbook()
    ws = wb.active
    ws.title = 'Archivio'
    intest = [n for _, n in COLONNE_ARCHIVIO]
    valori = [[r.get(k, '') if r.get(k, '') != '' else None for k, _ in COLONNE_ARCHIVIO] for r in righe]
    # la pagina è un numero: come testo Excel ordinerebbe 129 prima di 13
    col_pag = [k for k, _ in COLONNE_ARCHIVIO].index('pagina')
    valori = [[int(v) if i == col_pag and isinstance(v, str) and v.isdigit() else v for i, v in enumerate(r)]
              for r in valori]
    _tabella(ws, 'Archivio', intest, valori, _larghezze(intest, valori), stile='TableStyleMedium1')
    ws.freeze_panes = 'C2'                      # intestazione e prime 2 colonne fisse, come in elParet
    col_doc = [k for k, _ in COLONNE_ARCHIVIO].index('documento') + 1
    col_cog = [k for k, _ in COLONNE_ARCHIVIO].index('cognome') + 1
    for n, e in enumerate(lista):
        if e.fonte.link:
            cel = ws.cell(row=n + 2, column=col_doc)
            cel.hyperlink = base_url + e.fonte.link
    note = []
    if immagini:
        import re
        col_dat = [k for k, _ in COLONNE_ARCHIVIO].index('data') + 1
        for n in range(min(len(lista), MAX_IMMAGINI)):
            cel = ws.cell(row=n + 2, column=col_cog)
            com = Comment(' ', 'elParet')
            cel.comment = com
            note.append((n + 1, col_cog - 1, n))
            # data: immagine del ritaglio della data, se l'atto ha la sua riga (seconda riga collegata)
            if len(re.findall(r'\d+', lista[n].righe or '')) > 1:
                cel = ws.cell(row=n + 2, column=col_dat)
                cel.comment = Comment(' ', 'elParet')
                note.append((n + 1, col_dat - 1, (n, 'd')))
    _fogli_dati(wb, lista, base_url)
    ws2 = wb.create_sheet('Leggimi')
    for riga in [
        ['elParet - archivio'],
        ['Archivio', 'la stessa vista della pagina Archivio (stesse colonne, filtri di ricerca e interesse); clic su Documento = pagina nell\'editor'],
        ['Immagini', (f'la striscia della riga letta è nel commento del cognome (passa sopra la cella); al massimo {MAX_IMMAGINI} righe'
                      if immagini else 'non incluse (flag «immagini» accanto al pulsante Excel)')],
        ['Fonti, Eventi, Persone, Relazioni', 'i dati completi degli eventi esportati'],
        ['Fonte dei dati', 'elParet, basato su eScriptorium (EPHE/PSL, licenza MIT)'],
    ]:
        ws2.append(riga)
    ws2['A1'].font = Font(bold=True, size=13)
    ws2.column_dimensions['A'].width = 30
    ws2.column_dimensions['B'].width = 110
    wb.active = 0
    buf = io.BytesIO()
    wb.save(buf)
    dati = buf.getvalue()
    if immagini and note:
        # larghezza in pixel di ogni colonna del foglio (Calibri 11: ≈ 7 px per carattere + 5)
        px = [int((ws.column_dimensions[get_column_letter(i)].width or 8.43) * 7 + 5) for i in range(1, len(intest) + 2)]
        dati = _metti_immagini(dati, note, _immagini_righe(lista, avanzamento), px)
    return dati
