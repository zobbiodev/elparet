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
          .values_list('pk', 'line_id', 'line__document_part_id', 'line__document_part__document_id',
                       'line__document_part__document__name', 'line__document_part__order', 'line__order',
                       'content', 'version_author', 'version_updated_at', 'transcription__name')[:LIMITE])
    righe = []
    for pk, riga_id, parte, doc, registro, ordine_parte, ordine_riga, testo, autore, quando, nome in qs:
        righe.append({'id': pk, 'riga_id': riga_id, 'parte': parte, 'registro': registro, 'pagina': ordine_parte + 1, 'riga': ordine_riga + 1,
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
/* pannello laterale destro, come nell'archivio: dettaglio della riga e immagine della pagina */
function pannello(r){var p=document.getElementById('ver-pannello');
 if(!p){p=document.createElement('div');p.id='ver-pannello';p.className='app';
  p.setAttribute('style','position:fixed;top:0;right:0;bottom:0;width:min(680px,100vw);overflow:auto;background:var(--bg,#fff);color:var(--tx,#202124);font-size:var(--fs,14px);box-shadow:-4px 0 18px rgba(0,0,0,.25);z-index:1000;padding:12px 14px;box-sizing:border-box;display:none');
  p.innerHTML='<div class="row" style="justify-content:space-between;align-items:center"><b data-titolo></b><button class="btn btn-o btn-s" data-chiudi>✕ chiudi</button></div><div data-corpo style="margin-top:10px"></div>';
  (document.getElementById('elp')||document.body).appendChild(p);
  p.querySelector('[data-chiudi]').onclick=function(){p.style.display='none'};
  document.addEventListener('keydown',function(e){if(e.key==='Escape')p.style.display='none'})}
 var E=ELP.esc;
 p.querySelector('[data-titolo]').textContent=r.registro+' · pagina '+r.pagina+', riga '+r.riga;
 p.querySelector('[data-corpo]').innerHTML='<p><b>Testo corretto</b><br>'+E(r.testo)+'</p>'+
  '<p class="small muted">Utente '+E(r.autore)+' · modificato il '+E(r.modificato)+'</p>'+
  '<div class="card" style="padding:6px;margin-top:8px"><div class="small muted" style="margin-bottom:4px">Riga nell\'immagine (clic = pagina intera nell\'editor)</div>'+
  '<a href="'+E(r.editor)+'" style="display:block;line-height:0"><img src="/archivio/riga/'+r.riga_id+'.png" alt="riga" style="max-width:100%;height:auto;border:1px solid var(--ln)"></a></div>'+
  '<p><a class="btn btn-f btn-s" href="'+E(r.editor)+'">Apri nell\'editor</a></p>';
 p.style.display='block'}
var tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'modificato',dir:-1,conta:document.getElementById('conta'),
 clic:function(r){pannello(r)}});
fetch('/goocr/claude/verifica/dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 document.getElementById('tot').textContent=d.righe.length+' righe'+(d.completo?'':' (prime '+d.limite+')');tab.dati(d.righe)});
"""
    return guscio(request, 'Verifica manuale', 'verifica', corpo, js)
