"""elParet: il trascritto di un registro in Word (.docx), una pagina per volta.

Per ogni riga si usa la trascrizione di priorità più alta (Manuale > Claude > kraken più recente), come nella
pagina. Ogni pagina ha come intestazione «Pagina N» (N = numero della pagina nel registro) e termina con
un'interruzione di pagina. Il file .docx è generato direttamente, senza librerie esterne.
"""
import io
import zipfile
from xml.sax.saxutils import escape

from django.http import HttpResponse



def _chiave(nome, quando):
    """Manuale > Claude > trascrizione di macchina più recente (per data di aggiornamento, non per numero di versione:
    un modello nuovo senza numero nel nome deve vincere su quelli vecchi)."""
    if nome.startswith('Manuale'):
        return (3, 0)
    if nome == 'Claude verificato':
        return (2, 5)
    if nome == 'Claude':
        return (2, 0)
    if nome.startswith('kraken:'):
        return (1, quando.timestamp() if quando else 0)
    return (0, 0)


def pagine_trascritte(doc):
    """[(numero pagina, [righe di testo])] per le pagine che hanno almeno una riga trascritta."""
    from core.models import LineTranscription
    migliore = {}     # line_pk -> (chiave, pagina, ordine pagina, ordine riga, testo)
    for lpk, parte, ordine_parte, ordine_riga, nome, quando, testo in (
            LineTranscription.objects.filter(transcription__document=doc).exclude(content='')
            .values_list('line_id', 'line__document_part_id', 'line__document_part__order', 'line__order',
                         'transcription__name', 'version_updated_at', 'content')):
        k = _chiave(nome, quando)
        if lpk not in migliore or k > migliore[lpk][0]:
            migliore[lpk] = (k, parte, ordine_parte, ordine_riga, testo)
    per_pagina = {}
    for _k, parte, ordine_parte, ordine_riga, testo in migliore.values():
        per_pagina.setdefault((ordine_parte, parte), []).append((ordine_riga, testo))
    out = []
    for (ordine_parte, parte), righe in sorted(per_pagina.items()):
        out.append((ordine_parte + 1, [t for _, t in sorted(righe)]))
    return out


def _paragrafo(testo, grassetto=False, pagina_dopo=False):
    corpo = ''
    if testo:
        rpr = '<w:rPr><w:b/></w:rPr>' if grassetto else ''
        corpo = f'<w:r>{rpr}<w:t xml:space="preserve">{escape(testo)}</w:t></w:r>'
    if pagina_dopo:
        corpo += '<w:r><w:br w:type="page"/></w:r>'
    return f'<w:p>{corpo}</w:p>'


def documento_docx(titolo, pagine):
    corpo = [_paragrafo(titolo, grassetto=True)]
    for i, (numero, righe) in enumerate(pagine):
        corpo.append(_paragrafo(f'Pagina {numero}', grassetto=True))
        corpo.extend(_paragrafo(r) for r in righe)
        corpo.append(_paragrafo('', pagina_dopo=(i < len(pagine) - 1)))
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body>' + ''.join(corpo) + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="708" w:footer="708" w:gutter="0"/>'
           '</w:sectPr></w:body></w:document>')
    tipi = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', tipi)
        z.writestr('_rels/.rels', rels)
        z.writestr('word/document.xml', xml)
    return buf.getvalue()


def scarica(request, doc):
    """Risposta HTTP con il trascritto del registro in .docx."""
    pagine = pagine_trascritte(doc)
    titolo = doc.name
    dati = documento_docx(titolo, pagine)
    nome = ''.join(c if c.isalnum() or c in ' -_' else '_' for c in doc.name).strip() or 'registro'
    from .esportazioni import registra
    registra(request.user, 'docx', f'trascritto del registro «{doc.name}»', f'{nome}.docx', len(pagine), len(dati))
    risposta = HttpResponse(dati, content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    risposta['Content-Disposition'] = f'attachment; filename="{nome}.docx"'
    return risposta
