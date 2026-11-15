"""elParet: verifica manuale. Archivio delle sole righe modificate a mano (trascrizione «Manuale - utente»).

- /goocr/claude/verifica/             pagina con la tabella
- /goocr/claude/verifica/dati.json    righe modificate a mano, solo dei registri visibili all'utente
"""
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

from .archivio import _documenti, _eventi
from .pagine import PREFISSO_MANUALE
from .ui import guscio

LIMITE = 50000


def _mappa_righe_evento(user):
    """{id riga: id evento} per gli atti d'indice dei registri visibili: la riga del cognome e quella della data."""
    import re
    from .models import Evento
    mappa = {}
    for pk, righe in Evento.objects.filter(pk__in=_eventi(user).values('pk'), origine='Indice').values_list('pk', 'righe'):
        for n in re.findall(r'\d+', righe or ''):
            mappa.setdefault(int(n), pk)
    return mappa


@login_required
def evento_dati(request, pk):
    """Un atto con i suoi campi (per la correzione) e le strisce delle sue righe. POST: salva i campi."""
    import json
    from datetime import date
    from django.http import Http404
    from .models import Evento, Persona
    try:
        e = _eventi(request.user).select_related('fonte__parte').get(pk=pk)
    except Evento.DoesNotExist:
        raise Http404
    if request.method == 'POST':
        d = json.loads(request.body or '{}')
        e.data_testo = str(d.get('data_testo', e.data_testo))[:300]
        try:
            e.data = date.fromisoformat(d['data']) if d.get('data') else None
        except (ValueError, KeyError):
            return JsonResponse({'errore': 'Data non valida (formato AAAA-MM-GG)'}, status=400)
        anno = str(d.get('anno', '')).strip()
        e.anno = int(anno) if anno.isdigit() else None
        e.corretto_a_mano = True
        e.save()
        for x in d.get('persone', []):
            per = Persona.objects.filter(pk=x.get('id'), evento=e).first()
            if per:
                for campo in ('cognome', 'nomi', 'eta'):
                    if campo in x:
                        setattr(per, campo, str(x[campo]).strip()[:300])
                per.save()
        return JsonResponse({'ok': True})
    righe = [int(n) for n in __import__('re').findall(r'\d+', e.righe or '')]
    striscia = {'nomi': righe[0] if righe else None, 'data': righe[1] if len(righe) > 1 else None}
    persone = [{'id': per.pk, 'ruolo': r.ruolo + (f' {r.ordine}' if r.ordine > 1 else ''), 'cognome': per.cognome,
                'nomi': per.nomi, 'eta': per.eta} for r in e.relazioni.select_related('persona').order_by('ruolo', 'ordine')
               for per in [r.persona]]
    return JsonResponse({'pk': e.pk, 'registro': e.fonte.comune and e.fonte.parte and e.fonte.parte.document.name or '',
                         'data': e.data.isoformat() if e.data else '', 'data_testo': e.data_testo, 'anno': e.anno or '',
                         'persone': persone,
                         'strisce': {k: (f'/archivio/riga/{v}.png' if v else '') for k, v in striscia.items()}})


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
    evento_di = _mappa_righe_evento(request.user)
    righe = []
    for pk, riga_id, parte, doc, registro, ordine_parte, ordine_riga, testo, autore, quando, nome in qs:
        righe.append({'id': pk, 'riga_id': riga_id, 'parte': parte, 'registro': registro, 'pagina': ordine_parte + 1, 'riga': ordine_riga + 1,
                      'testo': testo, 'autore': autore or nome.replace(PREFISSO_MANUALE, '', 1),
                      'modificato': quando.strftime('%Y-%m-%d %H:%M') if quando else '',
                      'editor': f'/document/{doc}/part/{parte}/edit/', 'evento': evento_di.get(riga_id)})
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
/* pannello laterale destro, come nell'archivio: campi dell'atto con le strisce, oppure la riga */
function contenitore(){var p=document.getElementById('ver-pannello');
 if(!p){p=document.createElement('div');p.id='ver-pannello';p.className='app';
  p.setAttribute('style','position:fixed;top:0;right:0;bottom:0;width:min(680px,100vw);overflow:auto;background:var(--bg,#fff);color:var(--tx,#202124);font-size:var(--fs,14px);box-shadow:-4px 0 18px rgba(0,0,0,.25);z-index:1000;padding:12px 14px;box-sizing:border-box');
  p.innerHTML='<div class="row" style="justify-content:space-between;align-items:center"><b data-titolo></b><button class="btn btn-o btn-s" data-chiudi>✕ chiudi</button></div><div data-corpo style="margin-top:10px"></div>';
  (document.getElementById('elp')||document.body).appendChild(p);
  p.querySelector('[data-chiudi]').onclick=function(){p.style.display='none'};
  document.addEventListener('keydown',function(e){if(e.key==='Escape')p.style.display='none'})}
 return p}
function riga(r){var p=contenitore(),E=ELP.esc;
 p.querySelector('[data-titolo]').textContent=r.registro+' · pagina '+r.pagina+', riga '+r.riga;
 p.querySelector('[data-corpo]').innerHTML='<p><b>Testo corretto</b><br>'+E(r.testo)+'</p>'+
  '<p class="small muted">Utente '+E(r.autore)+' · modificato il '+E(r.modificato)+'</p>'+
  '<div class="card" style="padding:6px;margin-top:8px"><div class="small muted" style="margin-bottom:4px">Riga nell\'immagine (clic = pagina intera nell\'editor)</div>'+
  '<a href="'+E(r.editor)+'" style="display:block;line-height:0"><img src="/archivio/riga/'+r.riga_id+'.png" alt="riga" style="max-width:100%;height:auto;border:1px solid var(--ln)"></a></div>'+
  '<p><a class="btn btn-f btn-s" href="'+E(r.editor)+'">Apri nell\'editor</a></p>';
 p.style.display='block'}
/* atto d'indice: ogni campo modificabile, accanto alla sua striscia */
function atto(pk){var p=contenitore(),E=ELP.esc,c=p.querySelector('[data-corpo]');
 p.querySelector('[data-titolo]').textContent='Atto · caricamento…';p.style.display='block';
 fetch('/goocr/claude/verifica/evento/'+pk+'.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(a){
  p.querySelector('[data-titolo]').textContent='Atto · '+(a.registro||'')+' · '+(a.anno||'anno ?');
  var st=a.strisce||{};
  function campo(etich,nome,val,striscia,larg){return '<div style="display:flex;gap:10px;align-items:flex-start;margin:6px 0">'+
    '<div style="flex:0 0 '+(larg||180)+'px"><div class="small muted">'+E(etich)+'</div><input data-f="'+nome+'" value="'+E(val||'')+'" style="width:100%"></div>'+
    (striscia?'<img src="'+E(striscia)+'" alt="striscia" style="max-width:100%;height:auto;border:1px solid var(--ln);flex:1 1 auto">':'')+'</div>'}
  var html='<div class="small muted">Correggi i campi: ogni campo ha accanto la sua striscia.</div>';
  html+=campo('Data (AAAA-MM-GG)','data',a.data,st.data);
  html+=campo('Anno','anno',a.anno,st.data,120);
  html+=campo('Data come scritta','data_testo',a.data_testo,st.data);
  (a.persone||[]).forEach(function(x){
    html+='<div class="small muted" style="margin-top:10px"><b>'+E(x.ruolo)+'</b></div>';
    html+='<div data-persona="'+x.id+'">'+campo('Cognome','cognome_'+x.id,x.cognome,st.nomi)+campo('Nome','nomi_'+x.id,x.nomi,st.nomi)+campo('Età','eta_'+x.id,x.eta,'')+'</div>'});
  html+='<p><button class="btn btn-f btn-s" data-salva>Salva</button> <span class="small muted" data-esito></span></p>';
  c.innerHTML=html;
  c.querySelector('[data-salva]').onclick=function(){var pay={data:'',anno:'',data_testo:'',persone:[]};
   c.querySelectorAll('[data-f]').forEach(function(i){var k=i.dataset.f;
    if(k==='data')pay.data=i.value.trim();else if(k==='anno')pay.anno=i.value.trim();else if(k==='data_testo')pay.data_testo=i.value;
    else{var m=k.match(/^(cognome|nomi|eta)_(\d+)$/);if(m){var id=+m[2],q=pay.persone.filter(function(z){return z.id===id})[0];
     if(!q){q={id:id};pay.persone.push(q)}q[m[1]]=i.value}}});
   ELP.post('/goocr/claude/verifica/evento/'+pk+'.json',pay).then(function(x){
    c.querySelector('[data-esito]').textContent=x.errore?('Errore: '+x.errore):'Salvato (atto marcato corretto a mano)'}).catch(function(e){c.querySelector('[data-esito]').textContent='Errore: '+e})}
 })}
var tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'modificato',dir:-1,conta:document.getElementById('conta'),
 clic:function(r){if(r.evento)atto(r.evento);else riga(r)}});
fetch('/goocr/claude/verifica/dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 document.getElementById('tot').textContent=d.righe.length+' righe'+(d.completo?'':' (prime '+d.limite+')');tab.dati(d.righe)});
"""
    return guscio(request, 'Verifica manuale', 'verifica', corpo, js)
