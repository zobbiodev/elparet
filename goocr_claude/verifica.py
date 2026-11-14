"""elParet: verifica manuale. Archivio delle sole righe modificate a mano (trascrizione «Manuale - utente»).

- /goocr/claude/verifica/             pagina con la tabella
- /goocr/claude/verifica/dati.json    righe modificate a mano, solo dei registri visibili all'utente
"""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

from .archivio import _documenti
from .pagine import PREFISSO_MANUALE
from .ui import guscio

LIMITE = 50000


@login_required
def dati(request):
    from core.models import LineTranscription
    from django.db.models import Q
    qs = (LineTranscription.objects
          .filter(transcription__name__startswith=PREFISSO_MANUALE,
                  transcription__document__in=_documenti(request.user))
          .order_by('-version_updated_at')
          .values_list('pk', 'line__document_part_id', 'line__document_part__document_id',
                       'line__document_part__document__name', 'line__document_part__order', 'line__order',
                       'content', 'version_author', 'version_updated_at', 'transcription__name')[:LIMITE])
    righe = []
    for pk, parte, doc, registro, ordine_parte, ordine_riga, testo, autore, quando, nome in qs:
        righe.append({'id': pk, 'registro': registro, 'pagina': ordine_parte + 1, 'riga': ordine_riga + 1,
                      'testo': testo, 'autore': autore or nome.replace(PREFISSO_MANUALE, '', 1),
                      'modificato': quando.strftime('%Y-%m-%d %H:%M') if quando else '',
                      'editor': f'/document/{doc}/part/{parte}/edit/'})
    return JsonResponse({'righe': righe, 'limite': LIMITE, 'completo': len(righe) < LIMITE})


@login_required
def verifica(request):
    corpo = (
        '<div class="col"><div class="row wrap"><h1>Verifica manuale</h1><span class="muted small" id="tot"></span></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· solo le righe modificate a mano · '
        'riga = editor della pagina · ▾ = filtro</span></div>'
        '<div class="card flat" id="tab"></div></div>')
    js = r"""
var COLS=[{k:'registro',n:'Registro',cls:'p'},{k:'pagina',n:'Pag.',cls:'num'},{k:'riga',n:'Riga',cls:'num'},
 {k:'testo',n:'Testo corretto',cls:'wr'},{k:'autore',n:'Utente'},{k:'modificato',n:'Modificato il'}];
var tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'modificato',dir:-1,conta:document.getElementById('conta'),
 clic:function(r){location.href=r.editor}});
fetch('/goocr/claude/verifica/dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 document.getElementById('tot').textContent=d.righe.length+' righe'+(d.completo?'':' (prime '+d.limite+')');tab.dati(d.righe)});
"""
    return guscio(request, 'Verifica manuale', 'verifica', corpo, js)
