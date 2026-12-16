"""elParet: pagine nuove (Archivio, Documenti, Pagine di un documento, Lavori in corso)
e i dati che usano (JSON), più l'anteprima delle immagini."""
import html
import io
import json
import re

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Avg, Count, Max
from django.http import Http404, HttpResponse, JsonResponse

from .archivio import _cerca, _documenti, _eventi
from .categorie import NON_UTILI, TIPO_DOC
from .models import Evento
from .tabella import info_registro
from .ui import guscio

PREFISSO_MANUALE = 'Manuale - '
CLAUDE_VERIFICATO = 'Claude verificato'      # righe corrette dall'oracolo Claude guardando l'immagine (API oracolo)
_ver = lambda nome: int((re.findall(r'(\d+)$', nome) or ['0'])[-1])


VERTICALI = ('indici', 'nati', 'morti', 'matrimoni', 'allegati')


def verticale(nome):
    """1 se il modello è verticale (addestrato su una sola categoria: lo dice il nome), 0 se generale."""
    n = nome.lower()
    return int(any(v in n for v in VERTICALI))


def priorita(nome):
    """Ordine di scelta della trascrizione: Manuale > Claude > kraken più recente."""
    if nome.startswith(PREFISSO_MANUALE):
        return (3, 0)
    if nome == CLAUDE_VERIFICATO:                # Claude verificato sull'immagine: sopra gli oracoli, sotto le correzioni a mano
        return (2, 5)
    if nome == 'Claude':
        return (2, 0)
    if nome.startswith('kraken:'):
        return (1, verticale(nome), _ver(nome))
    return (0, 0)


def chiave_uso(nome, quando=None):
    """Quale trascrizione è «in uso»: Manuale > Claude > trascrizione di macchina più recente (per data, non per
    numero di versione: un modello nuovo senza numero nel nome deve vincere su quelli vecchi)."""
    if nome.startswith(PREFISSO_MANUALE):
        return (3, 0)
    if nome == CLAUDE_VERIFICATO:                # Claude verificato sull'immagine: sopra gli oracoli, sotto le correzioni a mano
        return (2, 5)
    if nome == 'Claude':
        return (2, 0)
    if nome.startswith('kraken:'):
        return (1, quando.timestamp() if quando else 0)
    return (0, 0)


def _lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _forma(nome):
    n = nome.lower()
    return 'Indice' if 'indice' in n else 'Pubblicazioni' if 'pubblicazioni' in n else 'Allegati' if 'allegati' in n else 'Atti'


def _data(e):
    if e.data:
        return e.data.strftime('%d/%m/%Y')
    return f'??/??/{e.anno}' if e.anno else ''


# ---------------------------------------------------------------- Archivio
ARCHIVIO_JS = r"""
var tab, conta=document.getElementById('conta'), q=document.getElementById('q');
(function(){var u=new URLSearchParams(location.search).get('q');if(u)q.value=u})();
var COLS=[{k:'tipo',n:'Tipo'},{k:'data',n:'Data',tipo:'data'},{k:'cognome',n:'Cognome',cls:'p',html:vocCognome},{k:'nome',n:'Nome',cls:'p',html:vocNome},{k:'padre',n:'Padre'},
 {k:'conCognome',n:'Coniuge cognome'},{k:'conNome',n:'Coniuge nome'},{k:'comune',n:'Comune'},{k:'foglio',n:'Fog.',cls:'num'},{k:'atto',n:'Atto',cls:'num'},
 {k:'documento',n:'Documento',cls:'muted'},{k:'pagina',n:'Pagina',cls:'muted'},{k:'note',n:'Note'},{k:'interesse',n:'Interesse'},{k:'perche',n:'Perché'}];
var selInt=document.getElementById('int');selInt.value=ELP.ls('elp_interesse','0');selInt.onchange=function(){ELP.ss('elp_interesse',selInt.value);carica()};
var caricoAt=Date.now();
function carica(){caricoAt=Date.now();fetch('/archivio/dati.json?q='+encodeURIComponent(q.value)+'&interesse='+selInt.value,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 document.getElementById('stat').textContent=d.stat;var av=document.getElementById('avviso');if(av){av.textContent=d.avviso||'';av.hidden=!d.avviso};document.getElementById('var').textContent=d.varianti.length?'varianti: '+d.varianti.join(', '):'';
 document.getElementById('xls').href='/archivio/excel/?q='+encodeURIComponent(q.value)+'&interesse='+selInt.value;tab.dati(d.righe)})}
var xImg=document.getElementById('xls-img');xImg.checked=ELP.ls('elp_xls_img','')==='1';xImg.onchange=function(){ELP.ss('elp_xls_img',xImg.checked?'1':'')};
var xT=null;function xStato(x){var m=document.getElementById('msg');
 if(x.stato==='in corso'){m.innerHTML='<div class="snack">Preparo l\'Excel con le immagini'+(x.totale?': pagina '+x.fatti+' di '+x.totale:'')+'… puoi continuare a usare il sito.</div>';
  clearTimeout(xT);xT=setTimeout(function(){fetch('/archivio/excel/immagini.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(xStato)},3000)}
 else if(x.stato==='fatto'){m.innerHTML='<div class="snack">Excel con le immagini pronto ('+x.mb+' MB, '+x.secondi+' s). <a style="color:inherit" href="/archivio/excel/immagini.json?scarica=1">Scarica</a></div>';location.href='/archivio/excel/immagini.json?scarica=1'}
 else if(x.stato==='errore')m.innerHTML='<div class="snack">Excel non riuscito: '+ELP.esc(x.messaggio)+'</div>'}
document.getElementById('xls').onclick=function(ev){ev.preventDefault();
 var ids=tab.visibili.map(function(r){return r.id});
 if(xImg.checked){ELP.post('/archivio/excel/immagini.json',{q:q.value,interesse:selInt.value,ids:ids}).then(xStato);return}
 var f=document.createElement('form');f.method='POST';f.action='/archivio/excel/';
 [['csrfmiddlewaretoken',ELP.csrf()],['q',q.value],['interesse',selInt.value],['ids',ids.join(',')]].forEach(function(p){var i=document.createElement('input');i.type='hidden';i.name=p[0];i.value=p[1];f.appendChild(i)});
 document.body.appendChild(f);f.submit();f.remove()};
function dettaglio(r,td){td.innerHTML='<span class="muted">carico…</span>';
 fetch('/archivio/evento/'+r.id+'.json',{credentials:'same-origin'}).then(function(x){return x.json()}).then(function(d){disegna(d,td)})}
function disegna(d,td){var E=ELP.esc,e=d.evento,mod=td.dataset.mod==='1';
 /* le tabelle del pannello sono ElTab (regola: niente tabelle a mano); prima di ridisegnare si spengono le vecchie, che ascoltano su window */
 td.querySelectorAll('.eltab').forEach(function(b){if(b._elTab&&b._elTab.distruggi)b._elTab.distruggi()});
 var haManuale=d.trascrizioni.some(function(t){return String(t.nome).indexOf('Manuale - ')===0});
 var h='<div style="display:flex;flex-direction:column;gap:var(--g)"><div class="card flat" data-t-ev style="max-height:9999px"></div>'+
  (d.interesse&&d.interesse.parte?'<div class="card flat" data-t-int style="max-height:9999px"></div>':'')+
  (d.avviso?'<div class="snack">'+E(d.avviso)+'</div>':'')+
  '<div class="card flat" data-t-tr style="max-height:9999px"></div>';
 /* modifica della lettura manuale: un modulo sotto la tabella (i campi in una tabella ElTab si perderebbero a ogni riordino) */
 if(mod){h+='<div class="card flat" style="padding:8px"><div><b>'+E(d.manuale)+'</b> <span class="small muted">nuova riga</span></div>'+
   '<textarea class="" data-testo style="height:44px;width:100%">'+E(d.testoUso)+'</textarea>'+
   '<div class="small muted">una riga dell\'immagine per ogni parte separata da |</div>'+
   '<div class="small muted" style="margin-top:8px">dati estratti</div>'+
   '<div style="display:grid;grid-template-columns:max-content repeat(4,minmax(40px,1fr));gap:4px 8px;align-items:center">'+
   '<b class="small">Ruolo</b><b class="small">Cognome</b><b class="small">Nomi</b><b class="small">Età</b><b class="small">Professione</b>'+
   d.persone.map(function(p){return '<div data-p="'+p.id+'" style="display:contents"><span class="muted">'+E(p.ruolo)+'</span>'+['cognome','nomi','eta','professione'].map(function(c){return '<input data-c="'+c+'" value="'+E(p[c])+'" style="width:100%;min-width:'+(c==='eta'?40:80)+'px">'}).join('')+'</div>'}).join('')+
   '<select data-nuovo-ruolo><option value="">+ persona…</option>'+d.ruoli.map(function(r){return '<option>'+E(r)+'</option>'}).join('')+'</select><input data-nuovo-c="cognome"><input data-nuovo-c="nomi"><span></span><span></span>'+
   '</div><div style="margin-top:8px"><button class="btn btn-f btn-s" data-salva>Salva</button> <button class="btn btn-o btn-s" data-annulla>Annulla</button></div></div>'}
 else h+='<div class="wr small muted">In uso: Manuale se c\'è, poi Claude, poi il modello kraken più recente. Le letture dei modelli non si modificano: solo la lettura manuale.'+(haManuale?'':' <button class="btn btn-o btn-s" data-correggi>scrivi a mano</button>')+'</div>';
 td.innerHTML=h+'</div>';
 /* i pulsanti si collegano dopo ogni disegno delle tabelle (ElTab ridisegna al riordino) */
 var ri=d.interesse&&d.interesse.parte?{id:1,stelle:d.interesse.stelle||'—',motivo:d.interesse.motivo||'nessun abbinamento con l\'albero',manuale:d.interesse.manuale||'',nota:d.interesse.nota||''}:null;
 function lega(){
  td.querySelectorAll('[data-int]').forEach(function(b){b.onclick=function(){segnaP({parte:d.interesse.parte,manuale:d.interesse.manuale===b.dataset.int?'':b.dataset.int})}});
  var nt=td.querySelector('[data-nota]');if(nt&&ri)nt.oninput=function(){ri.nota=nt.value};
  var sn=td.querySelector('[data-salva-nota]');if(sn)sn.onclick=function(){segnaP({parte:d.interesse.parte,nota:td.querySelector('[data-nota]').value})};
  td.querySelectorAll('[data-cogn]').forEach(function(b){b.onclick=function(){manda({azione:'cognome',persona:+b.dataset.cogn,nuovo:b.dataset.c})}});
  td.querySelectorAll('[data-usa]').forEach(function(b){b.onclick=function(){manda({azione:'usa',nome:d.trascrizioni[+b.dataset.usa].nome})}});
  td.querySelectorAll('[data-correggi]').forEach(function(c){c.onclick=function(){td.dataset.mod='1';disegna(d,td)}});
  var a=td.querySelector('[data-annulla]');if(a)a.onclick=function(){td.dataset.mod='';disegna(d,td)};
  var s=td.querySelector('[data-salva]');if(s)s.onclick=function(){
   var pers=[].map.call(td.querySelectorAll('[data-p]'),function(tr){var o={id:+tr.dataset.p};tr.querySelectorAll('[data-c]').forEach(function(i){o[i.dataset.c]=i.value});return o});
   var nuovo={ruolo:td.querySelector('[data-nuovo-ruolo]').value};td.querySelectorAll('[data-nuovo-c]').forEach(function(i){nuovo[i.dataset.nuovoC]=i.value});
   manda({azione:'correggi',testo:td.querySelector('[data-testo]').value,persone:pers,nuovo:nuovo})}}
 var nulla=function(){};
 new ElTab(td.querySelector('[data-t-ev]'),{cols:[{k:'titolo',n:'Evento',cls:'b'},{k:'doc',n:'Fonte'},{k:'pag',n:'Pagina',cls:'num'},{k:'tipoPagina',n:'Tipo pagina'},
   {k:'foglio',n:'Fog.',cls:'num'},{k:'atto',n:'Atto',cls:'num'},{k:'stato',n:'Stato'},
   {k:'apri',n:'Apri',html:function(){return (e.editor?'<a class="btn btn-o btn-s" href="'+e.editor+'">Apri la pagina</a> ':'')+(d.schermo?'<a class="btn btn-f btn-s" href="'+d.schermo+'">Schermo unico</a>':'')}}],
  clic:nulla,dopo:lega}).dati([{id:1,titolo:e.titolo,doc:e.doc,pag:e.pag,tipoPagina:e.tipoPagina,foglio:e.foglio,atto:e.atto,stato:e.stato,apri:''}]);
 if(ri)new ElTab(td.querySelector('[data-t-int]'),{cols:[{k:'stelle',n:'Interesse',cls:'b'},{k:'motivo',n:'Perché (automatico)',cls:'wr'},
   {k:'manuale',n:'Pagina segnata a mano',html:function(){return '<span style="white-space:nowrap"><button class="btn btn-s '+(d.interesse.manuale==='si'?'btn-f':'btn-o')+'" data-int="si">★ Segnata</button> <button class="btn btn-s '+(d.interesse.manuale==='no'?'btn-f':'btn-o')+'" data-int="no">✕ Esclusa</button></span>'}},
   {k:'nota',n:'Nota: perché è importante',html:function(r){return '<div class="row"><input data-nota value="'+E(r.nota)+'" placeholder="es. probabile nascita del trisnonno" style="flex:1;min-width:160px"><button class="btn btn-o btn-s" data-salva-nota>Salva</button></div>'}}],
  clic:nulla,dopo:lega}).dati([ri]);
 var tt=new ElTab(td.querySelector('[data-t-tr]'),{cols:[{k:'nome',n:'Modello',cls:'b'},{k:'testo',n:'Testo letto',cls:'wr'},{k:'err',n:'Errore vs Oracolo',cls:'num'},
   {k:'uso',n:'In uso',html:function(r){return r.uso?'<span class="pill uso">in uso</span>'+(r.man?' <button class="btn btn-o btn-s" data-correggi title="modifica la lettura manuale"><span class="ms">edit</span></button>':''):'<button class="btn btn-o btn-s" data-usa="'+r.id+'">usa questa</button>'}}],
  ordina:'nome',clic:nulla,dopo:lega});
 /* la lettura in uso resta evidenziata (riga «aperta» di ElTab); copie dei dati, perché ElTab scrive _i nelle righe */
 d.trascrizioni.forEach(function(t,i){if(t.uso)tt.aperta=i});
 tt.dati(d.trascrizioni.map(function(t,i){return {id:i,nome:t.nome_vis||t.nome,testo:t.testo,err:t.err,uso:t.uso?'in uso':'',man:String(t.nome).indexOf('Manuale - ')===0}}));
 lega();
 function segnaP(o){ELP.post('/interesse/segna.json',o).then(function(x){d.interesse.manuale=x.manuale;d.interesse.nota=x.nota;disegna(d,td);carica()})}
 function manda(o){td.innerHTML='<span class="muted">salvo…</span>';ELP.post('/archivio/evento/'+d.evento.id+'.json',o).then(function(x){
  if(x.errore){td.innerHTML='<span class="snack">'+E(x.errore)+'</span>';return}td.dataset.mod='';disegna(x,td);carica()})}}
function vocPannello(){var p=document.getElementById('voc-pannello');
 if(!p){p=document.createElement('div');p.id='voc-pannello';
  p.setAttribute('style','position:fixed;top:0;right:0;bottom:0;width:min(680px,100vw);min-height:0;overflow:auto;background:var(--bg,#fff);color:var(--tx,#202124);font-size:var(--fs,14px);box-shadow:-4px 0 18px rgba(0,0,0,.25);z-index:1000;padding:12px 14px;box-sizing:border-box;display:none');
  p.innerHTML='<div class="row" style="justify-content:space-between;align-items:center"><b data-titolo>Evento</b><button class="btn btn-o btn-s" data-chiudi>✕ chiudi</button></div><div data-voc style="margin-bottom:10px"></div><div data-det></div>';
  var radice=document.getElementById('elp')||document.querySelector('.app')||document.body;
  if(!p.closest||!radice.closest('.app')){p.className='app'}
  radice.appendChild(p);
  p.querySelector('[data-chiudi]').onclick=function(){p.style.display='none'};
  document.addEventListener('keydown',function(e){if(e.key==='Escape')p.style.display='none'})}
 return p}
/* riga cliccata: barra laterale con tutto il dettaglio (come prima), nessuna espansione nella tabella */
function pannelloDettaglio(r){var p=vocPannello(),det=p.querySelector('[data-det]');
 p.querySelector('[data-voc]').innerHTML=vocSimili(r);det.innerHTML='<span class="muted">carico…</span>';p.style.display='block';
 fetch('/archivio/evento/'+r.id+'.json',{credentials:'same-origin'}).then(function(x){return x.json()}).then(function(d){
  var vb=p.querySelector('[data-voc]');if(vb&&!vb.querySelector('[data-vres]')){vb.innerHTML=vocSimili(Object.assign({},r,{simiCognome:(d.simi||{}).cognome,simiNome:(d.simi||{}).nome}),d)+immagini(d);vb.querySelectorAll('[data-cambia]').forEach(function(b){b.onclick=function(){cambiaCognome(r,+b.dataset.pers,b.dataset.nuovo,b.dataset.campo,b.dataset.da)}})}disegna(d,det)})}
/* clic su un cognome suggerito: cambia il cognome della persona nell'evento (e nelle trascrizioni a mano) */
function cambiaCognome(r,pers,nuovo,campo,da){ELP.post('/archivio/evento/'+r.id+'.json',{azione:'cognome',persona:pers,nuovo:nuovo,campo:campo,da:da}).then(function(x){
  if(x.errore){alert(x.errore);return}
  if(x.avviso)alert(x.avviso);
  fetch('/archivio/dati.json?q='+encodeURIComponent(q.value)+'&interesse='+selInt.value,{credentials:'same-origin'}).then(function(y){return y.json()}).then(function(d2){
   tab.dati(d2.righe);var nr=d2.righe.find(function(z){return z.id===r.id});if(nr)pannelloDettaglio(nr)})})}
/* righe dell'immagine: sotto le parole simili, in cima alla barra */
function immagini(d){var E=ELP.esc,e=d.evento||{};if(!(d.righe||[]).length)return '';
 return '<div class="card" style="padding:6px;margin-top:8px"><div class="small muted" style="margin-bottom:4px">Righe dell\'immagine (clic = pagina intera nell\'editor)</div>'+
  d.righe.map(function(id){return '<a href="'+E(e.editor||'#')+'" style="display:block;line-height:0;margin:2px 0"><img src="/archivio/riga/'+id+'.png" alt="riga" style="max-width:100%;height:auto;max-height:110px;border:1px solid var(--ln)"></a>'}).join('')+'</div>'}
function vocApri(w,c,v){var E=ELP.esc;
 var amb=[['pagina','Pagina',v.parte],['registro','Registro',v.documento],['comune','Comune',v.comune]].filter(function(a){return a[2]});
 var p=vocPannello(),vb=p.querySelector('[data-voc]');
 if(!amb.length){vb.innerHTML='<b>Vocabolario</b><p class="muted small">Non disponibile per questa fonte.</p>';p.style.display='block';return}
 var st={ambito:(amb.filter(function(a){return a[0]==='registro'})[0]||amb[0])[0],parola:w,cat:c};
 vb.innerHTML='<div style="border:1px solid var(--ln,#ddd);border-radius:6px;padding:8px"><b>Vocabolario</b>'+
  '<div class="small muted" style="margin:4px 0" data-amb-box></div><div data-vres></div></div>';
 function res(){return vb.querySelector('[data-vres]')}
 function q(){return 'ambito='+st.ambito+'&parte='+(v.parte||'')+'&documento='+(v.documento||'')+'&comune='+(v.comune||'')}
 function disegnaAmb(){vb.querySelector('[data-amb-box]').innerHTML='Ambito: '+amb.map(function(a){return a[0]===st.ambito?'<b>'+a[1]+'</b>':'<a href="#" data-amb="'+a[0]+'">'+a[1]+'</a>'}).join(' · ');
  vb.querySelectorAll('[data-amb]').forEach(function(a){a.onclick=function(e){e.preventDefault();st.ambito=a.dataset.amb;disegnaAmb();carica()}})}
 function carica(){res().innerHTML='<span class="muted">carico…</span>';
  fetch('/goocr/claude/vocabolario.json?'+q()+'&parola='+encodeURIComponent(st.parola)+'&cat='+st.cat,{credentials:'same-origin'}).then(function(r){return r.json()}).then(mostra)}
 function correggi(da){ELP.post('/goocr/claude/vocabolario.json',{azione:'correggi',da:da,a:st.parola,ambito:st.ambito,parte:v.parte||'',documento:v.documento||'',comune:v.comune||'',cat:st.cat}).then(mostra)}
 function mostra(x){if(x.errore){res().innerHTML='<span class="snack">'+E(x.errore)+'</span>';return}
  res().innerHTML='<div style="margin-top:6px"><i style="font-size:1.15em">'+E(x.parola)+'</i> <span class="muted">'+x.volte+' volte · '+E(x.etichetta||'non classificata')+' · '+(st.cat==='cognome'?'solo cognomi':'solo nomi')+'</span></div>'+
   (x.messaggio?'<div class="snack" style="margin:6px 0">'+E(x.messaggio)+'</div>':'')+
   (x.simili.length?'<div data-t-sim style="max-height:9999px"></div>':
    '<span class="muted small">nessuna parola simile in questa categoria</span>')+
   '<div class="small muted" style="margin-top:8px">La correzione cambia tutte le righe trascritte di questo ambito; la versione precedente resta nella storia di ogni riga.</div>';
  function legaFix(){res().querySelectorAll('[data-fix]').forEach(function(b){b.onclick=function(){correggi(b.dataset.fix)}})}
  var bs=res().querySelector('[data-t-sim]');
  if(bs)new ElTab(bs,{cols:[{k:'parola',n:'Parola simile',html:function(r){return '<i>'+E(r.parola)+'</i> <span class="muted">'+E(r.et)+'</span>'}},{k:'volte',n:'Quante volte',cls:'num'},
    {k:'fix',n:'Correzione',html:function(r){return '<button class="btn btn-f btn-s" data-fix="'+E(r.parola)+'">corregge in <i>'+E(x.parola)+'</i></button>'}}],
   ordina:'volte',dir:-1,clic:function(){},dopo:legaFix}).dati(x.simili.map(function(s,i){return {id:i,parola:s[0],volte:s[1],et:s[2],fix:''}}));
  legaFix()}
 p.style.display='block';disegnaAmb();carica()}
function vocCelle(testo,cat,r){var E=ELP.esc;if(!testo)return '';return E(String(testo).split(/\s+/).filter(Boolean).join(' '))}
/* barra laterale: parole simili del cognome e del nome della riga, cliccabili per correggere */
function vocColore(n){var t=Math.min(1,Math.log(Math.max(1,n))/Math.log(30)),h=Math.round(120*t);
 return 'background:linear-gradient(90deg,hsl('+h+',70%,92%),hsl('+h+',70%,70%));border:1px solid hsl('+h+',55%,50%)'}
/* barra laterale: suggerimenti per cognome (sinistra) e nome (destra), ordinati per frequenza */
function vocSimili(r,d){var E=ELP.esc,z=function(x){return x==null?'':String(x)};
 var pid=0;(((d&&d.persone)||[])).forEach(function(p){if(!pid&&p.cognome===r.cognome)pid=p.id});if(!pid&&d&&d.persone&&d.persone.length)pid=d.persone[0].id;
 function daTrascrizioni(liste){var out=[];(liste||[]).forEach(function(x){x[1].forEach(function(y){out.push([y[0],y[1],x[0]])})});return out}
 var cog=daTrascrizioni(r.simiCognome),nom=daTrascrizioni(r.simiNome),daArchivio=false;
 if(!cog.length&&d&&d.simili){daArchivio=true;cog=[];d.simili.forEach(function(s){(s.lista||[]).forEach(function(c){cog.push([c.c,c.n,r.cognome])})})}
 var pc=(r.cognome||'').split(/\s+/).filter(Boolean),pn=(r.nome||'').split(/\s+/).filter(Boolean);
 function zona(titolo,parole,elenco,cat,origine){
  function chip(x){var sty='padding:2px 7px;border-radius:9px;'+vocColore(x[1]);
   if(pid)return '<span data-cambia="1" data-pers="'+pid+'" data-campo="'+(cat==='cognome'?'cognome':'nomi')+'" data-da="'+E(x[2]||'')+'" data-nuovo="'+E(x[0])+'" title="clic = cambia '+(cat==='cognome'?'il cognome':'il nome')+' in questo" style="cursor:pointer;'+sty+'">'+E(x[0])+' <span class="muted">'+x[1]+'</span> <span class="voc-link" style="color:var(--mu);font-size:11px" title="vocabolario e correzione nelle trascrizioni" data-vw="'+E(x[0])+'" data-vc="'+cat+'" data-vp="'+E(z(r.vparte))+'" data-vd="'+E(z(r.vdoc))+'" data-vm="'+E(z(r.vcomune))+'">Aa</span></span>';
   return '<span class="voc-link" style="cursor:pointer;'+sty+'" data-vw="'+E(x[0])+'" data-vc="'+cat+'" data-vp="'+E(z(r.vparte))+'" data-vd="'+E(z(r.vdoc))+'" data-vm="'+E(z(r.vcomune))+'">'+E(x[0])+' <span class="muted">'+x[1]+'</span></span>'}
  var visti={},lista=elenco.slice().sort(function(a,b){return b[1]-a[1]||a[0].localeCompare(b[0])}).filter(function(x){if(visti[x[0]])return false;visti[x[0]]=1;return true});
  return '<div style="flex:1 1 240px;min-width:0"><div class="small muted">'+titolo+(origine?' · suggerimenti dall\'Archivio':'')+'</div>'+
   '<div style="font-weight:500;margin:2px 0 6px">'+E(parole.join(' ')||'—')+'</div>'+
   (lista.length?'<div style="display:flex;flex-wrap:wrap;gap:5px">'+lista.map(chip).join('')+'</div>':
   '<span class="muted small">nessuna parola simile</span>')+'</div>'}
 return '<div class="small muted" style="margin-bottom:6px">Parole simili: clic = vocabolario e correzione. Verde = molte occorrenze, rosso = una sola.</div>'+
  '<div style="display:flex;gap:18px;flex-wrap:wrap;align-items:flex-start">'+zona('Cognome',pc,cog,'cognome',daArchivio)+zona('Nome',pn,nom,'nome',false)+'</div>'}
function vocCognome(r){return vocCelle(r.cognome,'cognome',r)}
function vocNome(r){return vocCelle(r.nome,'nome',r)}
/* clic su una parola della tabella: apre il vocabolario a destra e non espande la riga */
document.addEventListener('click',function(e){var t=e.target.closest&&e.target.closest('.voc-link');if(!t)return;
 e.stopPropagation();e.preventDefault();vocApri(t.dataset.vw,t.dataset.vc,{parte:t.dataset.vp,documento:t.dataset.vd,comune:t.dataset.vm})},true);
tab=new ElTab(document.getElementById('tab'),{cols:ELP.tre(COLS,{comune:'in',documento:'in',pagina:'in',foglio:'in',atto:'in'}),gruppi:ELP.G,fisse:0,ordina:'data',conta:conta,clic:function(r){tab.aperta=r.id;tab.disegna();pannelloDettaglio(r)}});
document.getElementById('cerca').onsubmit=function(e){e.preventDefault();carica()};
var aggB=document.getElementById('agg'),aggT=null,aggVisto=false;
function aggStato(x){var m=document.getElementById('msg');
 if(x.stato==='in corso'){aggB.disabled=true;aggVisto=true;m.innerHTML='<div class="snack">Aggiorno l\'indice in sottofondo: '+x.fatti+' di '+x.totale+' registri. Puoi continuare a usare il sito.</div>';
  clearTimeout(aggT);aggT=setTimeout(function(){fetch('/archivio/aggiorna.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(aggStato)},3000)}
 else{aggB.disabled=false;if(x.stato==='fatto'&&(aggVisto||(x.fine&&x.fine*1000>caricoAt))){m.innerHTML='<div class="snack">'+ELP.esc(x.messaggio)+'</div>';aggVisto=false;carica()}}}
/* v13 (R2): l'archivio si aggiorna da solo anche se l'indice è stato rifatto da un'altra scheda o in automatico */
setInterval(function(){if(!aggB.disabled)fetch('/archivio/aggiorna.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(aggStato)},15000);
aggB.onclick=function(){aggVisto=true;ELP.post('/archivio/aggiorna.json',{}).then(aggStato)};
fetch('/archivio/aggiorna.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(aggStato);
carica();
"""


@login_required
def archivio(request):
    corpo = (
        '<div class="col"><div class="row wrap" style="align-items:baseline"><h1>Archivio</h1><span class="muted small" id="stat"></span></div>'
        '<div id="avviso" style="color:#c62828;font-weight:600" hidden></div>'
        '<div id="msg"></div>'
        '<form class="card row wrap" id="cerca"><div class="search-field"><span class="ms">search</span>'
        '<input id="q" placeholder="Cognome e nome (trova anche le varianti)" autofocus></div>'
        '<button class="btn btn-f" type="submit">Cerca</button>'
        '<label class="small">Interesse <select id="int"><option value="0">tutti gli eventi</option><option value="1">★ e più</option>'
        '<option value="2">★★ e più</option><option value="3">★★★ e segnate</option></select></label><span class="grow"></span>'
        '<button class="btn btn-t" type="button" id="agg"><span class="ms">sync</span>Aggiorna indice</button>'
        '<a class="btn btn-f" id="xls" href="/archivio/excel/"><span class="ms">download</span>Excel</a>'
        '<label class="small" title="La striscia della riga letta come immagine nel commento del cognome (file più pesante, preparato in sottofondo)">'
        '<input type="checkbox" id="xls-img"> immagini</label></form>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted" id="var"></span>'
        '<span class="muted">· titolo = ordina · ▾ = filtro · riga = dettagli e correzione</span> <a href="/goocr/claude/albero/">Albero</a></div>'
        '<div class="card flat" id="tab"></div></div>')
    return guscio(request, 'Archivio', 'archivio', corpo, ARCHIVIO_JS)


def _persone(e):
    rel = {}
    for r in e.relazioni.all():
        rel.setdefault((r.ruolo, r.ordine), r.persona)
    return rel


@login_required
def archivio_dati(request):
    from django.core.cache import cache as _cache
    from . import archivio_cache
    q, interesse = request.GET.get('q', ''), int(request.GET.get('interesse') or 0)
    k = archivio_cache.chiave(request.user.pk, q, interesse)
    gia = _cache.get(k)
    if gia is not None:
        return HttpResponse(gia, content_type='application/json')
    lista, righe, varianti = righe_archivio(request.user, q, interesse)
    stat = ' · '.join(f'{d["tipo"]} {d["n"]}' for d in _eventi(request.user).values('tipo').order_by().annotate(n=Count('pk')).order_by('tipo'))
    avviso = ''
    if len(lista) >= LIMITE_ARCHIVIO:
        avviso = (f'Attenzione: sono mostrate solo le prime {LIMITE_ARCHIVIO} righe. '
                  'Restringi con la ricerca o con il filtro Documento per vedere le altre.')
    risposta = json.dumps({'righe': righe, 'varianti': varianti[:40], 'avviso': avviso,
                           'stat': stat or 'archivio vuoto: premi «Aggiorna indice»'}, ensure_ascii=False)
    _cache.set(k, risposta, archivio_cache.TTL)
    return HttpResponse(risposta, content_type='application/json')


# colonne della vista Archivio: le stesse nella pagina e nell'Excel
COLONNE_ARCHIVIO = [('tipo', 'Tipo'), ('data', 'Data'), ('cognome', 'Cognome'), ('nome', 'Nome'), ('padre', 'Padre'),
                    ('conCognome', 'Coniuge cognome'), ('conNome', 'Coniuge nome'), ('comune', 'Comune'), ('foglio', 'Fog.'),
                    ('atto', 'Atto'), ('documento', 'Documento'), ('pagina', 'Pagina'), ('note', 'Note'),
                    ('interesse', 'Interesse'), ('perche', 'Perché')]


LIMITE_ARCHIVIO = 100000   # oltre questo numero di righe la vista mostra un avviso in rosso
# con 5000 le righe dei registri con anni più bassi tagliavano fuori gli altri (es. Battesimi: 231 su 1011)


def righe_archivio(user, q='', liv=0, limite=LIMITE_ARCHIVIO):
    """Gli eventi e le righe della vista Archivio (per la pagina e per l'Excel)."""
    from .interesse import STELLE, per_eventi, per_pagine
    from .models import Interesse, InteresseEvento, ruoli_soggetto
    ev, varianti = _cerca(user, q, '', '', '')
    if liv:
        from django.db.models import Q as Q_
        ev = ev.filter(Q_(chiave__in=InteresseEvento.objects.filter(livello__gte=liv).values('chiave')) |
                       Q_(fonte__parte__in=Interesse.objects.filter(manuale='si').values('parte'))
                       ).exclude(fonte__parte__in=Interesse.objects.filter(manuale='no').values('parte'))
    from django.db.models import Prefetch
    from .models import Relazione
    # una sola query per le persone (con il join), invece di due prefetch a cascata
    lista = list(ev.select_related('fonte__documento')
                 .prefetch_related(Prefetch('relazioni', queryset=Relazione.objects.select_related('persona')))
                 .order_by('anno', 'data', 'numero_atto')[:limite])
    ie = per_eventi([e.chiave for e in lista])
    ip = per_pagine({e.fonte.parte_id for e in lista if e.fonte.parte_id})
    righe = []
    for e in lista:
        rel = _persone(e)
        pr = next((rel[(r, 1)] for r in ruoli_soggetto(e.tipo) if (r, 1) in rel), None)
        pd, co = rel.get(('Padre', 1)), rel.get(('Coniuge', 2)) or rel.get(('Sposa', 1))
        f = e.fonte
        righe.append({'id': e.pk, 'tipo': e.tipo, 'data': _data(e),
                      'cognome': pr.cognome if pr else '', 'nome': pr.nomi if pr else '',
                      'padre': f'{pd.cognome} {pd.nomi}'.strip() if pd else '',
                      'conCognome': co.cognome if co else '', 'conNome': co.nomi if co else '',
                      'comune': f.comune, 'foglio': e.foglio or '', 'atto': e.numero_atto or '',
                      'vparte': f.parte_id or '', 'vdoc': f.documento_id or '',
                      'vcomune': (f.documento.project_id if f.documento_id else '') or '',
                      'documento': f.registro, 'pagina': str(f.pagina) if f.pagina else '', 'note': e.avvisi,
                      **_interesse_riga(ie.get(e.chiave), ip.get(f.parte_id), STELLE)})
    return lista, righe, varianti


def _interesse_riga(ev, pag, STELLE):
    """Colonne Interesse e Perché dell'archivio: livello dell'evento; la scelta a mano sulla pagina vince."""
    if pag is not None and pag.manuale == 'no':
        return {'interesse': '', 'perche': ''}
    lv, mot = ev or (0, '')
    if pag is not None and pag.manuale == 'si':
        return {'interesse': (STELLE[lv] + ' ' if lv else '') + 'segnata', 'perche': pag.nota or mot}
    return {'interesse': STELLE[lv], 'perche': mot}


CHIAVE_EXCEL = 'elparet:excel:{}'

_CODICE_EXCEL = """
import os, time
from django.core.cache import cache
from django.contrib.auth import get_user_model
from goocr_claude.excel import crea_vista
u = get_user_model().objects.get(pk=int(os.environ['ELP_UTENTE']))
K = 'elparet:excel:' + str(u.pk)
t0 = time.time()
def av(i, n):
    cache.set(K, {'stato': 'in corso', 'fatti': i, 'totale': n, 'inizio': t0}, 86400)
try:
    ids = {int(x) for x in os.environ.get('ELP_IDS', '').split(',') if x.strip().isdigit()} if os.environ.get('ELP_FILTRATO') else None
    dati = crea_vista(u, os.environ.get('ELP_Q', ''), int(os.environ.get('ELP_INT') or 0), True, os.environ.get('ELP_BASE', ''), av, ids)
    open(os.environ['ELP_FILE'], 'wb').write(dati)
    cache.set(K, {'stato': 'fatto', 'mb': round(len(dati) / 1048576, 1), 'secondi': round(time.time() - t0)}, 86400)
except Exception as e:
    cache.set(K, {'stato': 'errore', 'messaggio': f'{type(e).__name__}: {e}'}, 86400)
"""


def _file_excel(user):
    import os
    d = os.path.join(settings.MEDIA_ROOT, 'elparet_excel')
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f'{user.pk}.xlsx')


@login_required
def excel_immagini(request):
    """POST {q, interesse}: prepara in sottofondo l'Excel con le immagini nei commenti. GET: stato; ?scarica=1: il file."""
    import os
    import shutil
    import subprocess
    import time
    from django.http import FileResponse
    from django.utils import timezone
    k = CHIAVE_EXCEL.format(request.user.pk)
    st = cache.get(k) or {}
    if request.GET.get('scarica'):
        f = _file_excel(request.user)
        if not os.path.exists(f):
            raise Http404
        nome = 'elParet_' + timezone.localtime().strftime('%Y%m%d_%H%M') + '_immagini.xlsx'
        return FileResponse(open(f, 'rb'), as_attachment=True, filename=nome)
    if request.method == 'POST':
        if st.get('stato') == 'in corso' and time.time() - st.get('inizio', 0) < 3600:
            return JsonResponse(st)
        d = json.loads(request.body or '{}')
        st = {'stato': 'in corso', 'fatti': 0, 'totale': 0, 'inizio': time.time()}
        cache.set(k, st, 86400)
        py = shutil.which('python3') or shutil.which('python') or 'python'
        ids = d.get('ids')
        env = dict(os.environ, ELP_UTENTE=str(request.user.pk), ELP_CODICE=_CODICE_EXCEL, ELP_Q=str(d.get('q', '')),
                   ELP_INT=str(int(d.get('interesse') or 0)), ELP_FILE=_file_excel(request.user),
                   ELP_FILTRATO='1' if ids is not None else '', ELP_IDS=','.join(str(int(x)) for x in (ids or [])),
                   ELP_BASE=request.build_absolute_uri('/')[:-1])
        subprocess.Popen(['sh', '-c', f'nohup {py} manage.py shell -c "$ELP_CODICE" >/tmp/elparet_excel.log 2>&1 &'],
                         cwd=_cartella_manage(), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL).wait()
    return JsonResponse(st)


CHIAVE_INDICE = 'elparet:indice:stato'

_CODICE_INDICE = """
import time
from django.core.cache import cache
from django.contrib.auth import get_user_model
from goocr_claude.indice import aggiorna
from goocr_claude.archivio import _documenti
K = 'elparet:indice:stato'
u = get_user_model().objects.get(pk=int(__import__('os').environ['ELP_UTENTE']))
docs = list(_documenti(u))
from goocr_claude.storico import avvia, chiudi
lav = avvia('indice', utente=u.username)
t0 = time.time()
n = [0]
def log(*a):
    n[0] += 1
    cache.set(K, {'stato': 'in corso', 'fatti': n[0], 'totale': len(docs), 'inizio': t0, 'agg': time.time()}, 86400)
try:
    c, m, r = aggiorna(docs, log=log)
    msg = f"Indice aggiornato in {time.time() - t0:.0f} s: {c} eventi creati o aggiornati, {m} corretti a mano lasciati com'erano, {r} rimossi."
    from goocr_claude.interesse import albero, calcola as calcola_interesse
    if albero(u):
        cache.set(K, {'stato': 'in corso', 'fatti': len(docs), 'totale': len(docs), 'inizio': t0}, 86400)
        msg += ' ' + calcola_interesse(u)
except Exception as e:
    msg = f'Errore durante l aggiornamento: {type(e).__name__}: {e}'
chiudi(lav, 'errore' if msg.startswith('Errore') else 'fatto', msg)
cache.set(K, {'stato': 'fatto', 'messaggio': msg, 'fine': time.time()}, 86400)
"""


def _cartella_manage():
    import os
    from django.conf import settings
    for d in (str(settings.BASE_DIR), os.path.dirname(str(settings.BASE_DIR)), '/usr/src/app'):
        if os.path.exists(os.path.join(d, 'manage.py')):
            return d
    return '/usr/src/app'


@login_required
def archivio_aggiorna(request):
    """L'aggiornamento dell'indice gira in sottofondo (un processo a parte): il sito resta libero."""
    import os
    import shutil
    import subprocess
    import time
    st = cache.get(CHIAVE_INDICE) or {}
    # v12: "in corso" senza aggiornamenti da 15 minuti = processo morto (fantasma): si può rilanciare
    if st.get('stato') == 'in corso' and time.time() - st.get('agg', st.get('inizio', 0)) > 900:
        st = {'stato': 'interrotto', 'messaggio': 'Nessun avanzamento da oltre 15 minuti: il processo non risulta più attivo. Puoi rilanciarlo.', 'fine': time.time()}
        cache.set(CHIAVE_INDICE, st, 86400)
    if request.method == 'POST':
        if st.get('stato') == 'in corso' and time.time() - st.get('inizio', 0) < 3600:
            return JsonResponse(st)
        n = _documenti(request.user).count()
        st = {'stato': 'in corso', 'fatti': 0, 'totale': n, 'inizio': time.time()}
        cache.set(CHIAVE_INDICE, st, 86400)
        py = shutil.which('python3') or shutil.which('python') or 'python'
        env = dict(os.environ, ELP_UTENTE=str(request.user.pk), ELP_CODICE=_CODICE_INDICE)
        # sh avvia python in sottofondo ed esce subito: nessun processo resta appeso al server web
        subprocess.Popen(['sh', '-c', f'nohup {py} manage.py shell -c "$ELP_CODICE" >/tmp/elparet_indice.log 2>&1 &'],
                         cwd=_cartella_manage(), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL).wait()
    return JsonResponse(st)


def _righe_evento(e):
    return [int(x) for x in re.findall(r'\d+', e.righe or '')]


def _manuale(user):
    return PREFISSO_MANUALE + user.username


def _scrivi_righe(doc, user, testi, fonte):
    """Salva {line_pk: testo} nella trascrizione «Manuale - utente» del documento."""
    from core.models import Line, LineTranscription, Transcription
    tr, _ = Transcription.objects.get_or_create(document=doc, name=_manuale(user), archived=False)
    for pk, testo in testi.items():
        line = Line.objects.get(pk=pk, document_part__document=doc)
        lt, creata = LineTranscription.objects.get_or_create(line=line, transcription=tr)
        if not creata:
            lt.new_version()
        lt.version_author = user.username
        lt.version_source = fonte
        lt.content = testo
        lt.graphs = None
        lt.avg_confidence = None
        lt.save()
    # una correzione a mano cambia il testo della pagina: l'indice di quella pagina va rifatto (catena)
    from django.utils import timezone
    from .coerenza import segna
    for part in {line.document_part for line in Line.objects.filter(pk__in=testi.keys()).select_related('document_part')}:
        segna(part, trascritta_il=timezone.now())


def _evento_json(request, e):
    from core.models import LineTranscription
    from .models import RUOLI
    ids = _righe_evento(e)
    testi = {}
    for lt in (LineTranscription.objects.filter(line_id__in=ids).exclude(content='').exclude(transcription__name='elParet addestramento')
               .select_related('transcription').only('line_id', 'content', 'transcription__name')):
        testi.setdefault(lt.transcription.name, {})[lt.line_id] = lt.content
    unisci = lambda d: ' | '.join(d.get(i, '') for i in ids if d.get(i))
    nomi = sorted(testi, key=priorita, reverse=True)
    uso = nomi[0] if nomi else ''
    claude = unisci(testi['Claude']) if 'Claude' in testi else None
    tr = []
    for n in nomi:
        t = unisci(testi[n])
        err = ('riferimento' if n == 'Claude' else 'Oracolo non l\'ha letta' if claude is None
               else f'{100 * _lev(t, claude) / max(1, len(claude)):.1f}%'.replace('.', ','))
        # v13: il nome interno resta 'Claude' (dato), a schermo si vede 'Oracolo'
        tr.append({'nome': n, 'nome_vis': 'Oracolo' if n == 'Claude' else n, 'testo': t, 'err': err, 'uso': n == uso})
    f = e.fonte
    rel = e.relazioni.select_related('persona').order_by('ruolo', 'ordine')
    # parole simili solo per questa riga (la tabella non le calcola più: sarebbe lentissima)
    from .vocabolario import simili_righe
    principale = {'Nascita': 'Neonato', 'Morte': 'Defunto'}.get(e.tipo, 'Coniuge')
    pr_ = next((r.persona for r in rel if r.ruolo == principale and r.ordine == 1), None)
    riga = {'cognome': pr_.cognome if pr_ else '', 'nome': pr_.nomi if pr_ else '',
            'vdoc': f.documento_id or '', 'vcomune': (f.documento.project_id if f.documento_id else '') or ''}
    simi = simili_righe(request.user, [riga])[0] if pr_ else riga
    return {
        'evento': {'id': e.pk, 'titolo': f'{e.tipo} · {_data(e)}', 'doc': f.registro, 'pag': f.pagina or '',
                   'tipoPagina': f.tipo_pagina, 'foglio': e.foglio or '', 'atto': e.numero_atto or '',
                   'stato': 'corretto a mano' if e.corretto_a_mano else 'automatico',
                   'editor': f'/document/{f.documento_id}/part/{f.parte_id}/edit/' if f.parte_id else ''},
        'righe': ids, 'trascrizioni': tr, 'testoUso': unisci(testi[uso]) if uso else '', 'manuale': _manuale(request.user),
        'persone': [{'id': r.persona.pk, 'ruolo': r.ruolo + (f' {r.ordine}' if r.ordine > 1 else ''), 'cognome': r.persona.cognome,
                     'nomi': r.persona.nomi, 'eta': r.persona.eta, 'professione': r.persona.professione} for r in rel],
        'ruoli': RUOLI, 'interesse': _interesse_evento(e), 'comune': f.comune,
        'schermo': f'/goocr/claude/pagina/{f.parte_id}/' if f.parte_id else '',
        'simi': {'cognome': simi.get('simiCognome', []), 'nome': simi.get('simiNome', [])},
        'vocabolario': {'parte': f.parte_id, 'documento': f.documento_id,
                        'comune': f.documento.project_id if f.documento_id else None},
        'simili': [{'id': r.persona.pk, 'ruolo': r.ruolo, 'cognome': r.persona.cognome,
                    'lista': cognomi_simili(f.documento, r.persona.cognome)}
                   for r in rel if r.ruolo in ('Neonato', 'Defunto', 'Coniuge', 'Sposo', 'Sposa') and r.persona.cognome]}


def _norm_c(s):
    import unicodedata
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z]', '', s)


def _cognomi_comune(doc):
    """{cognome: occorrenze} di tutto il comune (progetto) del registro; in cache 10 minuti."""
    from .models import Persona
    pid = doc.project_id if doc else 0
    chiave = f'elparet:cognomi:{pid}'
    d = cache.get(chiave)
    if d is None:
        qs = Persona.objects.exclude(cognome='')
        qs = qs.filter(evento__fonte__documento__project_id=pid) if pid else qs.filter(evento__fonte__documento=doc)
        d = {}
        for c, n in qs.values_list('cognome').order_by().annotate(n=Count('pk')):
            c = (c or '').strip()
            if len(c) > 1:
                d[c] = d.get(c, 0) + n
        cache.set(chiave, d, 600)
    return d


def cognomi_simili(doc, cognome, quanti=12):
    """Cognomi del comune simili a quello letto (stessa iniziale o differenza piccola), i più vicini e frequenti prima."""
    a = _norm_c(cognome)
    if len(a) < 2:
        return []
    ris = []
    for c, n in _cognomi_comune(doc).items():
        b = _norm_c(c)
        if not b or b == a or c == cognome or abs(len(a) - len(b)) > 3:
            continue
        r = 1 - _lev(a, b) / max(len(a), len(b))
        if r >= 0.6 or (r >= 0.5 and a[:2] == b[:2]):
            ris.append((round(r, 2), n, c))
    ris.sort(key=lambda x: (-x[0], -x[1]))
    return [{'c': c, 'n': n, 'r': r} for r, n, c in ris[:quanti]]


def _interesse_evento(e):
    from .interesse import STELLE, livello_pagina
    from .models import Interesse, InteresseEvento
    ie = InteresseEvento.objects.filter(chiave=e.chiave).first()
    ip = Interesse.objects.filter(parte_id=e.fonte.parte_id).first() if e.fonte.parte_id else None
    return {'parte': e.fonte.parte_id, 'stelle': STELLE[ie.livello] if ie else '', 'motivo': ie.motivo if ie else '',
            'manuale': ip.manuale if ip else '', 'nota': ip.nota if ip else '',
            'pagina': STELLE[livello_pagina(ip)] if ip else ''}


@login_required
def evento_dati(request, pk):
    from .models import Persona, Relazione
    try:
        e = _eventi(request.user).select_related('fonte').get(pk=pk)
    except Evento.DoesNotExist:
        raise Http404
    if request.method == 'POST':
        d = json.loads(request.body or '{}')
        doc, ids = e.fonte.documento, _righe_evento(e)
        if not doc or not ids:
            return JsonResponse({'errore': 'Questo evento non è collegato a righe di una pagina.'})
        if d.get('azione') == 'usa':
            from core.models import LineTranscription
            testi = {lt.line_id: lt.content for lt in LineTranscription.objects.filter(
                line_id__in=ids, transcription__document=doc, transcription__name=d.get('nome', ''))}
            if not testi:
                return JsonResponse({'errore': 'Trascrizione non trovata.'})
            _scrivi_righe(doc, request.user, testi, 'elParet: usa ' + d.get('nome', ''))
            from .indice import aggiorna
            aggiorna([doc], log=lambda *_: None)
            e = Evento.objects.filter(chiave=e.chiave).select_related('fonte').first() or e
        elif d.get('azione') == 'cognome':
            # un clic su un cognome simile: corregge la persona e la riga (Manuale), che servirà agli addestramenti
            per = Persona.objects.filter(pk=d.get('persona'), evento=e).first()
            nuovo = str(d.get('nuovo', '')).strip()[:300]
            if not per or not nuovo:
                return JsonResponse({'errore': 'Persona o cognome mancante.'})
            campo = 'nomi' if d.get('campo') == 'nomi' else 'cognome'
            attuale = getattr(per, campo) or ''
            # cognome: tutto il campo; nome: solo la parola suggerita (da), le altre restano
            vecchio = str(d.get('da') or attuale).strip()[:300] or attuale
            from core.models import LineTranscription
            testi = {}
            for lt in (LineTranscription.objects.filter(line_id__in=ids).exclude(content='')
                       .exclude(transcription__name='elParet addestramento').select_related('transcription')):
                testi.setdefault(lt.line_id, []).append((chiave_uso(lt.transcription.name, lt.version_updated_at), lt.content))
            uso = {i: max(v)[1] for i, v in testi.items()}
            rx = re.compile(re.escape(vecchio), re.I) if vecchio else None
            trovata = next((i for i in ids if rx and i in uso and rx.search(uso[i])), None)
            avviso = ''
            if trovata:
                uso[trovata] = rx.sub(nuovo, uso[trovata], count=1)
                _scrivi_righe(doc, request.user, {i: uso[i] for i in ids if i in uso}, f'elParet: cognome {vecchio} -> {nuovo}')
            else:
                avviso = (f'«{vecchio}» non è nel testo della riga: ho corretto il cognome in archivio, ma per l\'addestramento '
                          'correggi anche il testo con «Correggi».')
            setattr(per, campo, attuale.replace(vecchio, nuovo, 1) if vecchio != attuale else nuovo)
            per.save()
            e.corretto_a_mano = True
            e.save()
            cache.delete(f'elparet:cognomi:{doc.project_id or 0}')
            r = _evento_json(request, e)
            r['avviso'] = avviso or f'Cognome corretto: {vecchio} → {nuovo} (riga {_manuale(request.user)}, servirà agli addestramenti).'
            return JsonResponse(r)
        elif d.get('azione') == 'correggi':
            parti = [p.strip() for p in d.get('testo', '').split('|')]
            if len(parti) != len(ids):
                parti = [d.get('testo', '').strip()] + [None] * (len(ids) - 1)
            _scrivi_righe(doc, request.user, {i: p for i, p in zip(ids, parti) if p is not None}, 'elParet: correzione a mano')
            for p in d.get('persone', []):
                per = Persona.objects.filter(pk=p.get('id'), evento=e).first()
                if per:
                    for c in ('cognome', 'nomi', 'eta', 'professione'):
                        if c in p:
                            setattr(per, c, str(p[c]).strip()[:300])
                    per.save()
            n = d.get('nuovo') or {}
            if n.get('ruolo') and (n.get('cognome') or n.get('nomi')):
                np = Persona.objects.create(evento=e, cognome=n.get('cognome', '')[:300], nomi=n.get('nomi', '')[:300])
                Relazione.objects.create(evento=e, persona=np, ruolo=n['ruolo'], ordine=e.relazioni.filter(ruolo=n['ruolo']).count() + 1)
            e.corretto_a_mano = True
            e.save()
    return JsonResponse(_evento_json(request, e))


# ---------------------------------------------------------------- Documenti e pagine
def _statistiche(doc):
    """Per pagina: righe, trascrizioni presenti, confidenza media del kraken più recente."""
    from core.models import Line, LineTranscription
    righe = dict(Line.objects.filter(document_part__document=doc).values_list('document_part').order_by().annotate(n=Count('pk')))
    tr = {}
    for x in (LineTranscription.objects.filter(line__document_part__document=doc).exclude(content='')
              .values('line__document_part', 'transcription__name').order_by().annotate(n=Count('pk'), c=Avg('avg_confidence'), u=Max('version_updated_at'))):
        tr.setdefault(x['line__document_part'], {})[x['transcription__name']] = (x['n'], x['c'], x['u'])
    return righe, tr


def _tipi_pagina(doc):
    from .models import PaginaAuto
    tipi = dict(PaginaAuto.objects.filter(parte__document=doc).values_list('parte_id', 'tipo'))
    for p in doc.parts.filter(typology__isnull=False).select_related('typology'):
        tipi[p.pk] = p.typology.name
    return tipi


def _conf(d):
    kr = [n for n in d if n.startswith('kraken:') and d[n][1] is not None]
    if not kr:
        return None
    return d[max(kr, key=_ver)][1]


@login_required
def documenti(request):
    corpo = (
        '<div class="col"><div class="row wrap"><a class="btn btn-o btn-s" href="/progetti/"><span class="ms">location_city</span>Comuni</a><span class="muted">›</span>'
        '<h1 id="tit">Documenti</h1><span class="muted small" id="tot"></span><span class="grow"></span>'
        '<a class="btn btn-o" href="/lotto/"><span class="ms">upload</span>Carica lotto zip</a>'
        '<button class="chip" id="ant"><span class="ms">visibility_off</span>Mostra anteprima</button>'
        '<a class="btn btn-f" href="/projects/"><span class="ms">upload</span>Nuovo documento</a></div>'
        '<div class="card row wrap"><b>Trascrivi con un modello</b><select id="mod"></select>'
        '<button class="btn btn-f" id="trasc"><span class="ms">play_arrow</span>Trascrivi i registri elencati</button>'
        '<span class="small muted">solo trascrizione, sulle pagine già segmentate dei registri visibili qui sotto (usa i filtri per sceglierne una parte). '
        'Il testo va nella trascrizione «kraken:nome del modello»; le altre restano.</span><span id="trasc-m"></span></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· titolo = ordina · ▾ = filtro · riga = pagine del registro</span></div>'
        '<div class="card flat" id="tab"></div></div>')
    js = r"""
var COLS=[{k:'n',n:'N.',cls:'num'},{k:'nome',n:'Registro',cls:'p'},{k:'priorita',n:'Priorità',html:function(r){return '<select data-docpri="'+r.id+'" style="font-size:12px">'+['normale','alta','massima'].map(function(x){return '<option value="'+x+'"'+(r.priorita===x?' selected':'')+'>'+x+'</option>'}).join('')+'</select>'}},{k:'tipo',n:'Tipo'},{k:'forma',n:'Forma'},{k:'comune',n:'Comune'},{k:'anni',n:'Anni'},
 {k:'pagine',n:'Pagine',cls:'num'},{k:'utili',n:'Pagine utili',cls:'num'},{k:'segm',n:'Segmentate',cls:'num'},{k:'tras',n:'Trascritte',cls:'num'},{k:'claude',n:'Lette da Oracolo',cls:'num'},{k:'conf',n:'Confidenza media',cls:'num'},
 {k:'eventi',n:'Eventi indicizzati',cls:'num'},{k:'modello',n:'Trascrizione'}];
var box=document.getElementById('tab'),tab=new ElTab(box,{cols:COLS,ordina:'nome',conta:document.getElementById('conta'),clic:function(r){location.href='/documenti/'+r.id+'/'}});
box.addEventListener('change',function(e){var t=e.target;if(!t.dataset.docpri)return;ELP.post('/documenti/priorita.json',{documento:+t.dataset.docpri,priorita:t.value}).then(function(x){document.getElementById('tot').textContent=x.messaggio})});
new ElAnteprima(box,document.getElementById('ant'),function(i){var r=tab.righe[i];return{src:r.anteprima?'/anteprima/'+r.anteprima+'.jpg':'',testo:r.nome+' · frontespizio'}});
fetch('/documenti/dati.json'+location.search,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){document.getElementById('tot').textContent=d.righe.length+' registri · '+d.pagine+' pagine';if(d.progetto)document.getElementById('tit').textContent=d.progetto;tab.dati(d.righe);
 document.getElementById('mod').innerHTML=d.modelli.map(function(m){return '<option value="'+m.id+'">'+ELP.esc(m.nome)+'</option>'}).join('')});
document.getElementById('trasc').onclick=function(){var ids=tab.visibili.map(function(r){return r.id}),sel=document.getElementById('mod');
 if(!ids.length)return;if(!confirm('Trascrivere '+ids.length+' registri con '+sel.options[sel.selectedIndex].text+'?'))return;
 ELP.post('/documenti/trascrivi.json',{modello:+sel.value,documenti:ids}).then(function(x){document.getElementById('trasc-m').innerHTML='<span class="snack">'+ELP.esc(x.messaggio)+'</span>'})};
"""
    return guscio(request, 'Documenti', 'documenti', corpo, js)


def _dati_documenti(docs):
    """v13 (R2): stessi numeri di _statistiche/_tipi_pagina per ogni registro, ma in poche query per tutti
    i registri insieme (prima ne servivano circa 5 per registro: 2.600 query e 19 s con 519 registri)."""
    from core.models import DocumentPart, Line, LineTranscription
    from .models import PaginaAuto
    ids = list(docs.values_list('pk', flat=True))
    segmentate = {}
    for doc_id, parte in Line.objects.filter(document_part__document_id__in=ids).values_list('document_part__document_id', 'document_part').distinct():
        segmentate.setdefault(doc_id, set()).add(parte)
    parti, tipi = {}, {}
    for pk, doc_id in DocumentPart.objects.filter(document_id__in=ids).order_by('order').values_list('pk', 'document_id'):
        parti.setdefault(doc_id, []).append(pk)
    for parte_id, tipo in PaginaAuto.objects.filter(parte__document_id__in=ids).values_list('parte_id', 'tipo'):
        tipi[parte_id] = tipo
    for pk, nome in DocumentPart.objects.filter(document_id__in=ids, typology__isnull=False).values_list('pk', 'typology__name'):
        tipi[pk] = nome
    righe_tr = (LineTranscription.objects.filter(line__document_part__document_id__in=ids).exclude(content='')
                .values('line__document_part', 'line__document_part__document_id', 'transcription__name')
                .annotate(n=Count('pk'), c=Avg('avg_confidence')))
    tutti, claude, trascritte = {}, {}, {}
    for x in righe_tr:
        doc_id, nome, k, c = x['line__document_part__document_id'], x['transcription__name'], x['n'], x['c']
        trascritte.setdefault(doc_id, set()).add(x['line__document_part'])
        a = tutti.setdefault(doc_id, {}).setdefault(nome, [0, 0.0, 0])
        a[0] += k
        if c is not None:
            a[1] += c * k
            a[2] += k
        if nome == 'Claude':                      # pagine lette da Claude: una volta per pagina
            claude.setdefault(doc_id, set()).add(x['line__document_part'])
    return {'parti': parti, 'tipi': tipi, 'tutti': tutti,
            'claude': {d: len(v) for d, v in claude.items()},
            'segmentate': {d: len(v) for d, v in segmentate.items()},
            'trascritte': {d: len(v) for d, v in trascritte.items()}}


@login_required
def documenti_dati(request):
    from .models import Fonte
    eventi = dict(Evento.objects.filter(fonte__documento__in=_documenti(request.user))
                  .values_list('fonte__documento').order_by().annotate(n=Count('pk')))
    righe, tot = [], 0
    docs = _documenti(request.user)
    from .models import PrioritaRegistro
    pri_reg = dict(PrioritaRegistro.objects.filter(documento__in=docs).values_list('documento_id', 'priorita'))
    nome_prog = ''
    if request.GET.get('progetto', '').isdigit():
        docs = docs.filter(project_id=int(request.GET['progetto']))
        d0 = docs.select_related('project').first()
        nome_prog = d0.project.name if d0 and d0.project_id else ''
    dati = _dati_documenti(docs)
    tipi = dati['tipi']
    for i, doc in enumerate(docs.order_by('name'), 1):
        parti = dati['parti'].get(doc.pk, [])
        tot += len(parti)
        tutti = dati['tutti'].get(doc.pk, {})
        kr = [n for n in tutti if n.startswith('kraken:')]
        ultimo = max(kr, key=_ver) if kr else ''
        conf = (tutti[ultimo][1] / tutti[ultimo][2]) if ultimo and tutti[ultimo][2] else None
        front = next((p for p in parti if tipi.get(p) == 'Frontespizio'), parti[1] if len(parti) > 1 else (parti[0] if parti else None))
        info = info_registro(doc.name)
        righe.append({'id': doc.pk, 'n': i, 'nome': doc.name, 'tipo': TIPO_DOC.get(info['tipo'], ''), 'forma': _forma(doc.name),
                      'comune': info['comune'], 'anni': info['anni'], 'pagine': len(parti),
                      'utili': sum(1 for p in parti if tipi.get(p) not in NON_UTILI),
                      'claude': dati['claude'].get(doc.pk, 0),
                      'segm': f"{dati['segmentate'].get(doc.pk, 0)} / {len(parti)}",
                      'tras': f"{dati['trascritte'].get(doc.pk, 0)} / {len(parti)}",
                      'conf': f'{100 * conf:.1f}%'.replace('.', ',') if conf is not None else '',
                      'eventi': eventi.get(doc.pk, '') or '', 'modello': ultimo, 'anteprima': front,
                      'priorita': pri_reg.get(doc.pk, 'normale')})
    from core.models import OcrModel
    modelli = [{'id': m.pk, 'nome': m.name} for m in OcrModel.objects.filter(job=OcrModel.MODEL_JOB_RECOGNIZE)
               .for_user_read(request.user).exclude(file='').order_by('-pk')]
    return JsonResponse({'righe': righe, 'pagine': tot, 'modelli': modelli, 'progetto': nome_prog})


@login_required
def documenti_priorita(request):
    """Priorità di un registro (eccezione alla priorità del comune): normale, alta, massima."""
    from .models import PrioritaRegistro
    if request.method != 'POST':
        raise Http404
    d = json.loads(request.body or '{}')
    doc = _documenti(request.user).filter(pk=int(d.get('documento', 0))).first()
    if not doc or d.get('priorita') not in ('normale', 'alta', 'massima'):
        return JsonResponse({'messaggio': 'Registro non trovato o priorità non valida.'}, status=400)
    PrioritaRegistro.objects.update_or_create(documento=doc, defaults={'priorita': d['priorita']})
    return JsonResponse({'messaggio': f'«{doc.name}»: priorità {d["priorita"]}.'})


def trascrivi_documenti(user, modello_pk, doc_pks):
    """Una trascrizione per documento (tutte le pagine segmentate), con il modello dato. Restituisce (registri, pagine)."""
    from core.models import DocumentPart, OcrModel, Transcription
    from core.tasks import transcribe
    from .accodamento import accoda
    m = OcrModel.objects.filter(job=OcrModel.MODEL_JOB_RECOGNIZE).for_user_read(user).get(pk=modello_pk)
    nd = npg = 0
    for doc in _documenti(user).filter(pk__in=doc_pks).distinct():
        parti = list(DocumentPart.objects.filter(document=doc, lines__isnull=False).distinct()
                     .order_by('order').values_list('pk', flat=True))
        if not parti:
            continue
        tr, _ = Transcription.objects.get_or_create(document=doc, name=f'kraken:{m.name}', archived=False)
        # coda live (la default resta alla segmentazione), senza doppi
        accoda(transcribe.si(instance_pks=parti, model_pk=m.pk, user_pk=user.pk, transcription_pk=tr.pk), 'live')
        nd += 1
        npg += len(parti)
    return m, nd, npg


@login_required
def documenti_trascrivi(request):
    if request.method != 'POST':
        raise Http404
    d = json.loads(request.body or '{}')
    try:
        m, nd, npg = trascrivi_documenti(request.user, int(d['modello']), [int(x) for x in d.get('documenti', [])])
        msg = f'Avviata la trascrizione con {m.name}: {nd} registri, {npg} pagine. La segui in «Lavori in corso».'
    except Exception as e:
        msg = f'Errore: {type(e).__name__}: {e}'
    return JsonResponse({'messaggio': msg})


def _doc(request, pk):
    try:
        return _documenti(request.user).get(pk=pk)
    except Exception:
        raise Http404


@login_required
def pagine(request, pk):
    doc = _doc(request, pk)
    info = info_registro(doc.name)
    corpo = (
        '<div class="col"><div class="row wrap"><a class="btn btn-o btn-s" href="/progetti/"><span class="ms">location_city</span>Comuni</a><span class="muted">›</span>'
        + (f'<a class="btn btn-o btn-s" href="/documenti/?progetto={doc.project_id}">{html.escape(doc.project.name)}</a><span class="muted">›</span>' if doc.project_id else '') +
        f'<b>{doc.name}</b><span class="pill">{TIPO_DOC.get(info["tipo"], "")}</span><span class="pill">{_forma(doc.name)}</span><span class="pill">{info["anni"]}</span>'
        '<span class="grow"></span><button class="chip" id="ant"><span class="ms">visibility_off</span>Mostra anteprima</button>'
        f'<a class="btn btn-o" href="/document/{doc.pk}/edit/"><span class="ms">edit</span>Descrizione</a>'
        f'<a class="btn btn-f" href="/document/{doc.pk}/images/"><span class="ms">upload</span>Carica pagine</a>'
        f'<a class="btn btn-o" href="/documenti/{doc.pk}/trascritto.docx"><span class="ms">download</span>Scarica trascritto (.docx)</a></div>'
        '<div class="card row wrap"><b>Pezzi della pagina accanto</b><span class="small muted" id="str-i">cerco le colonne attaccate al bordo dell\'immagine…</span>'
        '<span class="grow"></span><button class="btn btn-f" id="str-v" disabled><span class="ms">content_cut</span>Togli tutte le strisce</button></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· clic su una pagina apre:</span>'
        '<div class="seg"><button data-modo="editor">l\'editor (con avanti e indietro)</button><button data-modo="ritaglia">il ritaglio (togli il pezzo di pagina accanto)</button></div></div>'
        '<div class="card flat" id="tab"></div></div>')
    js = r"""
var COLS=[{k:'n',n:'Pagina',cls:'num b'},{k:'tipo',n:'Tipo pagina'},{k:'righe',n:'Righe',cls:'num'},{k:'uso',n:'Trascrizione in uso'},{k:'conf',n:'Confidenza',cls:'num'},
 {k:'claude',n:'Letta da Oracolo'},{k:'manuale',n:'Corretta a mano'},{k:'eventi',n:'Eventi',cls:'num'},{k:'interesse',n:'Interesse'},{k:'striscia',n:'Righe della pagina accanto',cls:'num'}];
var modo=ELP.ls('elp_clic_pagina','editor');
function segna(){document.querySelectorAll('[data-modo]').forEach(function(b){b.classList.toggle('on',b.dataset.modo===modo)})}
document.querySelectorAll('[data-modo]').forEach(function(b){b.onclick=function(){modo=b.dataset.modo;ELP.ss('elp_clic_pagina',modo);segna()}});segna();
var box=document.getElementById('tab'),tab=new ElTab(box,{cols:COLS,ordina:'n',conta:document.getElementById('conta'),
 azioni:function(r){return '<button class="icon-btn" data-azione="int" title="Pagina di interesse: segna con una nota (vuota = togli il segno)">★</button>'},
 azione:function(a,r){var n=prompt('Pagina '+r.n+' di interesse: perché è importante? (lascia vuoto e OK per togliere il segno)',r.nota||'');if(n===null)return;
  ELP.post('/interesse/segna.json',n.trim()?{parte:r.id,manuale:'si',nota:n}:{parte:r.id,manuale:'',nota:''}).then(carica)},
 clic:function(r){location.href=modo==='ritaglia'?'pagina/'+r.id+'/ritaglia/':r.editor}});
new ElAnteprima(box,document.getElementById('ant'),function(i){var r=tab.righe[i];return{src:'/anteprima/'+r.id+'.jpg',testo:'pagina '+r.n+(r.tipo?' · '+r.tipo:'')}});
var righe=[];
function strisce(){fetch('strisce.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(s){var m={},n=0,np=0;
 s.pagine.forEach(function(p){m[p.id]=p;if(p.n){n+=p.n;np++}});
 righe.forEach(function(r){var p=m[r.id];r.striscia=p&&p.n?p.n+' a '+p.lato:''});tab.dati(righe);
 document.getElementById('str-i').textContent=n?n+' righe in '+np+' pagine (colonna stretta attaccata al bordo destro o sinistro). Controlla la colonna qui sotto o apri una pagina col ritaglio.':'Nessuna striscia trovata.';
 var b=document.getElementById('str-v');b.disabled=!n;b.onclick=function(){if(!confirm('Togliere '+n+' righe da '+np+' pagine? Non si può annullare.'))return;b.disabled=true;
  document.getElementById('str-i').textContent='Tolgo le righe e aggiorno l\u2019archivio…';
  ELP.post('strisce.json',{}).then(function(x){document.getElementById('str-i').textContent=x.messaggio;carica()})}})}
function carica(){fetch('dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){righe=d.righe;tab.dati(righe);strisce()})}
carica();
"""
    return guscio(request, doc.name, 'documenti', corpo, js)


def _int_pag(i):
    from .interesse import STELLE, livello_pagina
    if i is None:
        return ''
    if i.manuale == 'no':
        return 'esclusa'
    return (STELLE[livello_pagina(i)] + (' segnata' if i.manuale == 'si' else '')).strip()


@login_required
def pagine_dati(request, pk):
    from .models import Fonte
    doc = _doc(request, pk)
    righe_n, tr = _statistiche(doc)
    tipi = _tipi_pagina(doc)
    eventi = dict(Evento.objects.filter(fonte__parte__document=doc).values_list('fonte__parte').order_by().annotate(n=Count('pk')))
    from .interesse import per_pagine
    ip = per_pagine(doc.parts.values_list('pk', flat=True))
    out = []
    for p in doc.parts.order_by('order').only('pk', 'order'):
        d = tr.get(p.pk, {})
        uso = max(d, key=lambda nome: chiave_uso(nome, d[nome][2])) if d else ''
        c = _conf(d)
        out.append({'id': p.pk, 'n': p.order + 1, 'tipo': tipi.get(p.pk, ''), 'righe': righe_n.get(p.pk, 0), 'uso': uso,
                    'conf': f'{100 * c:.1f}%'.replace('.', ',') if c is not None else '',
                    'claude': 'sì' if 'Claude' in d else '', 'manuale': 'sì' if any(n.startswith(PREFISSO_MANUALE) for n in d) else '',
                    'eventi': eventi.get(p.pk, '') or '', 'editor': f'/document/{doc.pk}/part/{p.pk}/edit/',
                    'interesse': _int_pag(ip.get(p.pk)), 'nota': ip[p.pk].nota if p.pk in ip else ''})
    return JsonResponse({'righe': out})


@login_required
def anteprima(request, part_pk):
    from core.models import DocumentPart
    try:
        part = DocumentPart.objects.select_related('document').get(pk=part_pk, document__in=_documenti(request.user))
    except DocumentPart.DoesNotExist:
        raise Http404
    grande = request.GET.get('w') == 'g'
    linee = request.GET.get('linee') == '1'          # fase 8: le baseline disegnate sulla miniatura
    sfx = ''
    if linee:
        from django.db.models import Count, Max
        from core.models import Line
        a = Line.objects.filter(document_part=part).aggregate(n=Count('pk'), m=Max('pk'))
        sfx = f':l{a["n"]}-{a["m"]}'                 # cambia se la pagina viene risegmentata
    chiave = f'elparet:anteprima:{part.pk}:{"g" if grande else "p"}{sfx}'
    dati = cache.get(chiave)
    if dati is None:
        from PIL import Image, ImageDraw
        lato = (1400, 1400) if grande else (300, 420)
        with part.image.open('rb') as f:
            im = Image.open(f)
            ow, oh = im.size
            im.draft('RGB', (lato[0] * 2, lato[1] * 2))
            im = im.convert('RGB')
            im.thumbnail(lato)
            if linee and ow:
                from core.models import Line
                k = im.size[0] / ow
                d = ImageDraw.Draw(im)
                for (b,) in Line.objects.filter(document_part=part).exclude(baseline=None).values_list('baseline'):
                    try:
                        pts = [(float(x) * k, float(y) * k) for x, y in (json.loads(b) if isinstance(b, str) else b)]
                    except (ValueError, TypeError):
                        continue
                    if len(pts) >= 2:
                        d.line(pts, fill=(230, 30, 30), width=3 if grande else 1)
            buf = io.BytesIO()
            im.save(buf, 'JPEG', quality=72)
        dati = buf.getvalue()
        cache.set(chiave, dati, 60 * 60 * 24 * 7)
    resp = HttpResponse(dati, content_type='image/jpeg')
    resp['Cache-Control'] = 'private, max-age=86400'
    return resp


# ---------------------------------------------------------------- Lavori in corso
def _sottomenu():
    voci = [('corso', 'In corso', 'pending_actions'), ('comuni', 'Per comune', 'apartment'), ('storico', 'Storico', 'history')]
    return ('<div class="row wrap" style="margin:6px 0 10px">' + ''.join(
        f'<button class="btn {"btn-f" if k == "corso" else "btn-o"} btn-s" data-scelta="{k}"><span class="ms">{i}</span>{n}</button>'
        for k, n, i in voci) + '</div>')


def _medie_flowchart():
    """Mediane per pagina delle ultime 24 ore, per fase e dispositivo (dal registro dei lavori)."""
    from .storico import confronto_dispositivi
    return {(m, d): (n, t) for m, d, n, t in confronto_dispositivi(ore=24)}


def _storico_html(user):
    """Storico dei lavori dal registro unico, in ElTab (filtri e ordinamento come le altre tabelle). I dati vanno nella pagina come JSON."""
    import json
    import uuid
    from django.utils import timezone
    from .models import Lavoro
    from .storico import aggiorna_addestramenti, nome_dispositivo
    aggiorna_addestramenti()
    etichette = dict(Lavoro.TIPI)
    stati = dict(Lavoro.STATI)
    righe = list(Lavoro.objects.all().order_by('comune', 'registro', '-inizio')[:500])
    if not righe:
        return '<p class="muted small">Nessun lavoro registrato ancora.</p>'
    dati = []
    for l in righe:
        durata = l.durata_secondi()
        dati.append({
            'id': l.pk,
            'quando': timezone.localtime(l.inizio).strftime('%Y-%m-%d %H:%M'),
            'gruppo': (l.comune or 'Altri lavori') + (' · ' + l.registro if l.registro else ''),
            'lavoro': etichette.get(l.tipo, l.tipo),
            'esito': stati.get(l.stato, l.stato),
            'durata': '' if durata is None else f'{durata} s',
            'dispositivo': nome_dispositivo(l.dispositivo),
            'messaggio': (l.messaggio or '')[:200],
        })
    cols = [{'k': 'quando', 'n': 'Data e ora', 'cls': 'muted'}, {'k': 'gruppo', 'n': 'Comune · registro', 'cls': 'b'},
            {'k': 'lavoro', 'n': 'Lavoro'}, {'k': 'esito', 'n': 'Esito'}, {'k': 'durata', 'n': 'Durata', 'cls': 'num'},
            {'k': 'dispositivo', 'n': 'Dispositivo', 'cls': 'small'}, {'k': 'messaggio', 'n': 'Messaggio', 'cls': 'small wr'}]
    cfg = {'cols': cols, 'ordina': 'quando', 'dir': -1, 'dati': dati}
    attr = html.escape(json.dumps(cfg, ensure_ascii=False), quote=True)
    return ('<div class="card flat" data-eltab-json="' + attr + '"></div>')


FLUSSO_JS = r"""
/* flowchart: l'ordine degli attori si cambia trascinando il nome; mentre trascini compare una linea guida; si salva nel browser e si applica con ?ordine= */
(function(){var etich=document.querySelector('#flusso-box .flusso-etich');if(!etich)return;
 var corpo=document.querySelector('#flusso-box .flusso-corpo');
 var KEY='elp_ordine_flusso';
 function leggi(){try{return JSON.parse(localStorage.getItem(KEY)||'null')}catch(e){return null}}
 function salva(o){try{localStorage.setItem(KEY,JSON.stringify(o))}catch(e){}}
 function vai(o){var q=new URLSearchParams(location.search);if(o){q.set('ordine',o.join(','))}else{q.delete('ordine')}
  location.replace(location.pathname+(q.toString()?'?'+q.toString():'')+location.hash)}
 var salvato=leggi();
 if(!new URLSearchParams(location.search).get('ordine')&&salvato){vai(salvato);return}
 var off=+etich.dataset.off,lane=+etich.dataset.lane,H=etich.viewBox.baseVal.height+off;
 function attori(){return [].slice.call(etich.querySelectorAll('text.attore')).sort(function(a,b){return +a.getAttribute('y')-+b.getAttribute('y')})}
 var guida=null,trascinato=null,da=null;
 function scala(){var r=etich.getBoundingClientRect();return {top:r.top,sc:etich.viewBox.baseVal.height/r.height}}
 function indice(ev){var c=scala(),yv=off+(ev.clientY-c.top)*c.sc;return Math.max(0,Math.min(attori().length-1,Math.floor((yv-off)/lane)))}
 function mostra(k){if(!guida){guida=document.createElementNS('http://www.w3.org/2000/svg','line');guida.setAttribute('stroke','var(--p)');guida.setAttribute('stroke-width','4');guida.setAttribute('stroke-linecap','round');corpo.appendChild(guida)}
  var y=off+k*lane;guida.setAttribute('x1',corpo.viewBox.baseVal.x);guida.setAttribute('x2',corpo.viewBox.baseVal.x+corpo.viewBox.baseVal.width);guida.setAttribute('y1',y);guida.setAttribute('y2',y)}
 attori().forEach(function(t){t.addEventListener('pointerdown',function(ev){trascinato=t.dataset.attore;da=attori().map(function(x){return x.dataset.attore}).indexOf(trascinato);
  t.setPointerCapture(ev.pointerId);t.setAttribute('fill','var(--p)');ev.preventDefault()})});
 etich.addEventListener('pointermove',function(ev){if(trascinato)mostra(indice(ev))});
 document.addEventListener('pointerup',function(ev){if(!trascinato)return;
  var k=indice(ev),ordine=attori().map(function(t){return t.dataset.attore});
  ordine.splice(da,1);ordine.splice(k,0,trascinato);
  trascinato=null;if(guida){guida.remove();guida=null}
  if(k===da){attori().forEach(function(t){t.setAttribute('fill','var(--mu)')});return}
  salva(ordine);vai(ordine)});
 var reset=document.getElementById('flusso-reset');
 if(reset)reset.onclick=function(){try{localStorage.removeItem(KEY)}catch(e){}vai(null)};
})();
"""


@login_required
def flusso(request):
    """Pagina del flusso di lavoro (non più una scheda di Lavori)."""
    from .flowchart import flowchart_svg
    corpo = ('<div class="col"><h1>Flusso di lavoro</h1>'
             '<div class="row small"><span class="muted">Trascina il nome di una corsia per spostarla: le frecce si ricalcolano.</span>'
             '<span class="grow"></span><button class="btn btn-o btn-s" id="flusso-reset">Ripristina ordine</button></div>'
             '<div class="card flat" style="padding:10px" id="flusso-box">'
             + flowchart_svg(_medie_flowchart(), [x for x in request.GET.get('ordine', '').split(',') if x])
             + '</div></div>')
    return guscio(request, 'Flusso di lavoro', 'flowchart', corpo, FLUSSO_JS)


@login_required
def lavori(request):
    corpo = (
        '<div class="col"><h1>Lavori</h1><div>'
        '<div class="card flat" id="macchina" style="padding:10px 12px;margin-bottom:12px"><span class="muted small">misura in corso…</span></div>'
        '<div class="row wrap" style="gap:8px;align-items:stretch">'
'<div class="card flat" style="padding:10px 14px;min-width:150px;flex:1 1 150px"><div class="small muted">In corso</div><div class="b" style="font-size:22px;" id="l-c"></div></div>'
'<div class="card flat" style="padding:10px 14px;min-width:150px;flex:1 1 150px"><div class="small muted">In coda</div><div class="b" style="font-size:22px;" id="l-q"></div></div>'
'<div class="card flat" style="padding:10px 14px;min-width:150px;flex:1 1 150px"><div class="small muted">Fatti</div><div class="b" style="font-size:22px;" id="l-f"></div></div>'
'<div class="card flat" style="padding:10px 14px;min-width:150px;flex:1 1 150px"><div class="small muted">Errori</div><div class="b" style="font-size:22px;" id="l-e"></div></div>'
        '<div class="card flat" style="padding:10px 14px;min-width:220px;flex:2 1 220px"><div class="small muted">Avanzamento</div><div class="row" style="margin-top:4px"><div class="prog"><div id="l-bar" style="width:0"></div></div><span id="l-p"></span></div></div>'
'<div class="card flat" style="padding:10px 14px;min-width:150px;flex:1 1 150px"><div class="small muted">Fine stimata</div><div class="b" style="font-size:22px;" id="l-eta"></div></div>'
        '</div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· aggiornamento ogni 3 secondi</span>'
        '<span class="grow"></span><span id="riav-s" class="small muted"></span>'
        '<button class="btn btn-o btn-s" id="riav"><span class="ms">restart_alt</span>Riavvio totale</button></div>'
        '<div class="card flat" id="tab"></div>'

        '<div class="small muted" id="caric-lavori" style="text-align:center;padding:8px"></div></div>'
        + '<h2 style="font-size:16px">Per comune</h2><div id="comuni-box"></div>'
        + '<h2 style="font-size:16px">Storico</h2><div>' + _storico_html(request.user) + '</div></div>')
    js = r"""
window.addEventListener('pageshow',function(e){if(e.persisted)location.reload()});

document.querySelectorAll('[data-scelta]').forEach(function(b){b.onclick=function(){
 document.querySelectorAll('[data-scelta]').forEach(function(x){x.className='btn btn-s '+(x===b?'btn-f':'btn-o')});
 document.querySelectorAll('[data-sez]').forEach(function(s){s.style.display=s.dataset.sez===b.dataset.scelta?'':'none'})}});
/* dal menu laterale: /lavori/#flowchart apre direttamente la scheda del flowchart */
var hb=document.querySelector('[data-scelta="'+location.hash.slice(1)+'"]');if(hb)hb.click();
document.getElementById('riav').onclick=function(){if(!confirm('Riavviare tutti i servizi di elParet? I lavori in corso si fermano.'))return;
 ELP.post('/goocr/claude/riavvio/',{azione:'chiedi'}).then(function(x){document.getElementById('riav-s').textContent=x.in_attesa?'riavvio richiesto: attendi lo script sul server':''})};
fetch('/goocr/claude/riavvio/',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(x){if(x.in_attesa)document.getElementById('riav-s').textContent='riavvio richiesto: attendi lo script sul server'});
var COLS=[{k:'stato',n:'Stato'},{k:'nome',n:'Lavoro',cls:'b'},{k:'comune',n:'Comune'},{k:'documento',n:'Documento'},{k:'stima',n:'Fine tra',cls:'num'},{k:'avanzamento',n:'Avanzamento'},{k:'pc',n:'%',cls:'num'},{k:'lavorato',n:'Lavorato',cls:'num'},{k:'stimato',n:'Stimato',cls:'num'},{k:'log',n:'Ultimo messaggio',cls:'muted'}];
var SOMME={};
function pieLavori(){var x=SOMME,fine=x.stima_secondi?new Date(Date.now()+x.stima_secondi*1000).toLocaleString('it-IT',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'';
 return {stato:'<b>Totale</b>',nome:'<b>'+(x.lavori||0)+' lavori</b>',comune:'in corso '+(x.in_corso||0),documento:'in coda '+(x.in_coda||0)+' · fatti '+(x.fatti||0)+' · errori '+(x.errori||0),
  stima:fine?'fine '+fine:'',lavorato:'<b>'+tempo(x.lavorato)+'</b>',stimato:'<b>'+tempo(x.stimato)+'</b>',log:'<b>restano '+tempo(x.stima_secondi)+'</b> (tempo di calendario)'}}
var tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'n',pie:pieLavori,conta:document.getElementById('conta'),clic:function(){}});
function mmss(s){if(s==null)return '';s=Math.round(s);var m=Math.floor(s/60);return m>=60?Math.floor(m/60)+' h '+(m%60)+' min':m?m+' min '+(s%60)+' s':s+' s'}
var N_LAVORI=500,TOT_LAVORI=0;   /* elenco limitato: il server non carica più l'intero lotto */
function tempo(s){s=Math.round(s||0);var h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?h+' h '+m+' min':m+' min'}
function giro(){fetch('/goocr/claude/stato.json?n=1',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 TOT_LAVORI=d.totale_lavori||0;SOMME=d.somme||{};
 var t=function(i,v){document.getElementById(i).textContent=v};t('l-c',d.in_corso);t('l-q',d.in_coda);t('l-f',d.fatti+' di '+d.totale);t('l-e',d.errori);t('l-p',d.percento+'%');
 document.getElementById('l-bar').style.width=d.percento+'%';
 t('l-eta',d.eta_secondi!=null?'~'+mmss(d.eta_secondi)+' ('+new Date(Date.now()+d.eta_secondi*1000).toLocaleTimeString('it-IT',{hour:'2-digit',minute:'2-digit'})+')':'')})}
/* la lista completa è pesante: si aggiorna ogni 15 secondi, non ogni 3 */
function lista(){fetch('/goocr/claude/stato.json?n='+N_LAVORI,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 SOMME=d.somme||{};
 var ms=d.mostrati||{};
 document.getElementById('caric-lavori').textContent=(d.lavori||[]).length?'In alto i lavori in corso, poi i primi '+(ms.in_coda||0)+' in coda su '+(d.in_coda||0)+', gli errori e i finiti negli ultimi 10 minuti. La colonna «Fine tra» dice quando finisce ciascuno.':'';
 var righe=(d.lavori||[]).map(function(l,i){return{id:l.id,n:i,stato:l.stato,nome:l.nome,comune:l.comune||'',documento:l.documento,stima:l.stima_secondi!=null?tempo(l.stima_secondi):'',avanzamento:l.avanzamento||'',pc:l.percento!=null?l.percento+'%':'',lavorato:l.lavorato==null?'—':mmss(l.lavorato),stimato:mmss(l.stimato),log:l.log}});
 tab.dati(righe)})}
giro();lista();setInterval(giro,5000);setInterval(lista,30000);
function macchina(){fetch('/goocr/claude/macchina.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(m){
 var el=document.getElementById('macchina'); if(!m||!m.quando){el.innerHTML='<span class="muted small">nessuna misura ancora: il worker GPU la aggiorna ogni 30 secondi</span>';return}
 var riga=function(k,v){return '<span><span class="muted small">'+k+'</span> <b>'+v+'</b></span>'};
 var g=m.gpu?riga('GPU',m.gpu.utilizzo+'%')+riga('VRAM',m.gpu.vram_usata+' / '+m.gpu.vram_totale+' MB')+riga('temperatura',m.gpu.temperatura+' °C'):riga('GPU','non disponibile');
 var ago=Math.round(Date.now()/1000-m.quando);
 el.innerHTML='<div class="row wrap" style="gap:18px">'+riga('CPU',Math.round(m.cpu)+'% di '+m.core+' core')+riga('carico',m.carico.join(' · '))+
  riga('RAM',m.ram_usata_mb+' / '+m.ram_totale_mb+' MB ('+Math.round(m.ram_percento)+'%)')+riga('swap',m.swap_usata_mb+' / '+m.swap_totale_mb+' MB ('+Math.round(m.swap_percento)+'%)')+
  g+'<span class="muted small">misurato '+ago+' s fa</span></div>'})}
macchina(); setInterval(macchina,15000);
var COLONNE_COMUNI=[{k:'nome',n:'Comune',cls:'b'},{k:'registri',n:'Registri',cls:'num'},{k:'pagine',n:'Pagine',cls:'num'},{k:'segm',n:'Segmentate',cls:'num'},{k:'tras',n:'Trascritte',cls:'num'},{k:'pulite',n:'Pulite',cls:'num'},{k:'ind',n:'Indicizzate',cls:'num'},{k:'coda_segm',n:'Coda segm.',cls:'num'},{k:'coda_tras',n:'Coda trasc.',cls:'num'},{k:'coda_ind',n:'Coda indice',cls:'num'},{k:'da_ind',n:'Da indicizzare',cls:'num'},{k:'in_corso',n:'In corso',cls:'num'},{k:'fine',n:'Fine stimata',cls:'num'}];
function pct2(a,b){return b?Math.round(100*a/b):0}
function fineTxt(s){return s?'~'+Math.round(s/3600)+' h ('+new Date(Date.now()+s*1000).toLocaleString('it-IT',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'})+')':'—'}
document.getElementById('comuni-box').innerHTML='<div class="card flat" id="tab-comuni"></div>';
var tabComuni=new ElTab(document.getElementById('tab-comuni'),{cols:COLONNE_COMUNI,ordina:'nome',clic:function(){},pie:function(righe){
 var s=function(k){return righe.reduce(function(a,r){return a+(r[k]||0)},0)};var pg=s('pagine'),sg=s('segmentate'),tr=s('trascritte'),sec=s('secondi_restanti');
 return {nome:'<b>Totale</b>',registri:'<b>'+s('registri')+'</b>',pagine:'<b>'+pg+'</b>',segm:'<b>'+sg+' ('+pct2(sg,pg)+'%)</b>',tras:'<b>'+tr+' ('+pct2(tr,pg)+'%)</b>',
  pulite:'<b>'+s('pulite')+'</b>',  ind:'<b>'+s('indicizzate')+' ('+pct2(s('indicizzate'),pg)+'%)</b>',coda_segm:'<b>'+s('coda_segm')+'</b>',coda_tras:'<b>'+s('coda_tras')+'</b>',coda_ind:'<b>'+s('coda_indice')+'</b>',da_ind:'<b>'+s('da_indicizzare')+'</b>',in_corso:'<b>'+s('in_corso')+'</b>',fine:'<b>'+fineTxt(sec)+'</b>'}}});
function comuni(){fetch('/goocr/claude/lavori/comuni.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 tabComuni.dati(d.comuni.map(function(c){return {id:c.id,nome:c.nome,registri:c.registri,pagine:c.pagine,segmentate:c.segmentate,trascritte:c.trascritte,
  coda_segm:c.coda_segm,coda_tras:c.coda_tras,coda_indice:c.coda_indice,da_indicizzare:c.da_indicizzare,indicizzate:c.indicizzate,in_corso:c.in_corso,secondi_restanti:c.secondi_restanti,ind:c.indicizzate+' ('+pct2(c.indicizzate,c.pagine)+'%)',coda_ind:c.coda_indice,da_ind:c.da_indicizzare,pulite:c.pulite,
  segm:c.segmentate+' ('+pct2(c.segmentate,c.pagine)+'%)',tras:c.trascritte+' ('+pct2(c.trascritte,c.pagine)+'%)',fine:fineTxt(c.secondi_restanti)}}))})}
comuni();setInterval(comuni,30000);
"""
    return guscio(request, 'Lavori in corso', 'lavori', corpo, js)


@login_required
def riga_immagine(request, line_pk):
    """Ritaglio di una riga dall'immagine della pagina (per correggere al volo)."""
    from core.models import Line
    from PIL import Image, ImageOps
    from .views import _ritaglio
    try:
        line = Line.objects.select_related('document_part').get(pk=line_pk, document_part__document__in=_documenti(request.user))
    except Line.DoesNotExist:
        raise Http404
    chiave = f'elparet:riga:{line.pk}:{hash(str(line.mask or line.baseline))}'
    dati = cache.get(chiave)
    if dati is None:
        with Image.open(line.document_part.image.file.name) as im:
            im = ImageOps.exif_transpose(im).convert('L')
            c = _ritaglio(im, line)
        if c is None:
            raise Http404
        buf = io.BytesIO()
        c.save(buf, 'PNG', optimize=True)
        dati = buf.getvalue()
        cache.set(chiave, dati, 60 * 60 * 24 * 30)
    resp = HttpResponse(dati, content_type='image/png')
    resp['Cache-Control'] = 'private, max-age=86400'
    return resp


# ---------------------------------------------------------------- Ritaglio: togliere righe fuori dalla pagina
def _parte(request, doc_pk, part_pk):
    from core.models import DocumentPart
    try:
        return DocumentPart.objects.select_related('document').get(pk=part_pk, document_id=doc_pk, document__in=_documenti(request.user))
    except DocumentPart.DoesNotExist:
        raise Http404


def _centro(pts):
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


@login_required
def ritaglia(request, pk, part_pk):
    part = _parte(request, pk, part_pk)
    doc = part.document
    corpo = (
        '<div class="col"><div class="row wrap"><a class="btn btn-o btn-s" href="/documenti/"><span class="ms">folder_open</span>Documenti</a><span class="muted">›</span>'
        f'<a class="btn btn-o btn-s" href="/documenti/{doc.pk}/">{html.escape(doc.name)}</a><span class="muted">›</span>'
        f'<b>Ritaglio della pagina {part.order + 1}</b><span class="grow"></span>'
        '<a class="btn btn-o btn-s" id="prec"><span class="ms">chevron_left</span>Precedente</a><a class="btn btn-o btn-s" id="succ">Successiva<span class="ms">chevron_right</span></a></div>'
        '<div class="card row wrap small"><span>Trascina sull\'immagine il riquadro della <b>pagina da tenere</b>. '
        'Le righe fuori (in rosso) vengono cancellate con le loro trascrizioni, e l\'archivio si aggiorna (spariscono le voci che non hanno più righe).</span>'
        '<span class="grow"></span><button class="btn btn-o btn-s" id="prima">Usa il riquadro della pagina precedente</button>'
        '<button class="btn btn-o btn-s" id="tutto">Riquadro su tutta la pagina</button>'
        '<button class="btn btn-f" id="vai"><span class="ms">content_cut</span><span id="vai-t">Cancella le righe fuori</span></button></div>'
        '<div id="msg"></div>'
        '<div class="card flat" style="overflow:auto"><div id="pag" style="position:relative;display:inline-block;user-select:none;cursor:crosshair;line-height:0">'
        f'<img id="img" src="/anteprima/{part.pk}.jpg?w=g" alt="" draggable="false" style="display:block;max-height:78vh;width:auto">'
        '<div id="rq" style="position:absolute;border:2px dashed var(--p);background:rgba(120,140,160,.08);pointer-events:none"></div></div></div></div>')
    js = r"""
var D=null,R=null,img=document.getElementById('img'),pag=document.getElementById('pag'),rq=document.getElementById('rq'),scala=1;
function carica(){fetch('dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){D=d;
 document.getElementById('prec').href=d.prec?'../../'+d.prec+'/ritaglia/':'#';document.getElementById('succ').href=d.succ?'../../'+d.succ+'/ritaglia/':'#';
 if(img.complete)pronto();else img.onload=pronto})}
function pronto(){scala=img.clientWidth/D.larghezza;pag.querySelectorAll('.lin').forEach(function(x){x.remove()});
 D.righe.forEach(function(l){var e=document.createElement('div');e.className='lin';e.title=l.testo;
  e.style.cssText='position:absolute;pointer-events:none;border:1px solid;left:'+l.x0*scala+'px;top:'+l.y0*scala+'px;width:'+Math.max(2,(l.x1-l.x0)*scala)+'px;height:'+Math.max(2,(l.y1-l.y0)*scala)+'px';
  e._l=l;pag.appendChild(e)});
 if(!R)R={x0:0,y0:0,x1:D.larghezza,y1:D.altezza};disegna()}
function dentro(l){return l.cx>=R.x0&&l.cx<=R.x1&&l.cy>=R.y0&&l.cy<=R.y1}
function disegna(){rq.style.left=R.x0*scala+'px';rq.style.top=R.y0*scala+'px';rq.style.width=(R.x1-R.x0)*scala+'px';rq.style.height=(R.y1-R.y0)*scala+'px';
 var fuori=0;pag.querySelectorAll('.lin').forEach(function(e){var ok=dentro(e._l);if(!ok)fuori++;e.style.borderColor=ok?'rgba(60,140,80,.8)':'#d93025';e.style.background=ok?'rgba(60,140,80,.12)':'rgba(217,48,37,.25)'});
 document.getElementById('vai-t').textContent=fuori?'Cancella le '+fuori+' righe fuori':'Nessuna riga fuori';document.getElementById('vai').disabled=!fuori}
var giu=null;
pag.addEventListener('mousedown',function(e){var b=pag.getBoundingClientRect();giu={x:(e.clientX-b.left)/scala,y:(e.clientY-b.top)/scala};e.preventDefault()});
addEventListener('mousemove',function(e){if(!giu)return;var b=pag.getBoundingClientRect(),x=Math.max(0,Math.min(D.larghezza,(e.clientX-b.left)/scala)),y=Math.max(0,Math.min(D.altezza,(e.clientY-b.top)/scala));
 R={x0:Math.min(giu.x,x),y0:Math.min(giu.y,y),x1:Math.max(giu.x,x),y1:Math.max(giu.y,y)};disegna()});
addEventListener('mouseup',function(){if(giu&&R.x1-R.x0>20&&R.y1-R.y0>20)ELP.ss('elp_riquadro',JSON.stringify(R));giu=null});
document.getElementById('tutto').onclick=function(){R={x0:0,y0:0,x1:D.larghezza,y1:D.altezza};disegna()};
document.getElementById('prima').onclick=function(){try{var p=JSON.parse(ELP.ls('elp_riquadro','null'));if(p){R=p;disegna()}}catch(e){}};
document.getElementById('vai').onclick=function(){var b=this;if(!confirm(b.textContent+'? Non si può annullare.'))return;b.disabled=true;
 document.getElementById('msg').innerHTML='<div class="snack">Cancello e aggiorno l’archivio…</div>';
 ELP.post('dati.json',R).then(function(x){document.getElementById('msg').innerHTML='<div class="snack">'+ELP.esc(x.messaggio)+'</div>';carica()})};
addEventListener('resize',function(){if(D)pronto()});
carica();
"""
    return guscio(request, f'Ritaglio pagina {part.order + 1}', 'documenti', corpo, js)


@login_required
def ritaglia_dati(request, pk, part_pk):
    from PIL import Image
    part = _parte(request, pk, part_pk)
    doc = part.document
    if request.method == 'POST':
        r = json.loads(request.body or '{}')
        x0, y0, x1, y1 = (float(r[k]) for k in ('x0', 'y0', 'x1', 'y1'))
        fuori = lambda c: c is not None and not (x0 <= c[0] <= x1 and y0 <= c[1] <= y1)
        via = [l.pk for l in part.lines.all() if fuori(_centro(l.baseline or l.mask))]
        part.lines.filter(pk__in=via).delete()
        from .ritagli import salva_riquadro
        salva_riquadro(part, x0, y0, x1, y1)
        blocchi = 0
        try:
            for b in part.blocks.all():
                if fuori(_centro(b.box)) and not part.lines.filter(block=b).exists():
                    b.delete()
                    blocchi += 1
        except Exception:
            pass
        if hasattr(part, 'recalculate_ordering'):
            try:
                part.recalculate_ordering()
            except Exception:
                pass
        from .indice import aggiorna
        prima = Evento.objects.filter(fonte__documento=doc).count()
        aggiorna([doc], log=lambda *_: None)
        dopo = Evento.objects.filter(fonte__documento=doc).count()
        msg = (f'Cancellate {len(via)} righe' + (f' e {blocchi} riquadri' if blocchi else '') +
               f'. Archivio aggiornato: {max(0, prima - dopo)} voci tolte da questo registro.')
        return JsonResponse({'messaggio': msg})
    with part.image.open('rb') as f:
        larghezza, altezza = Image.open(f).size
    from .tabella import testi_pagina
    try:
        testi = testi_pagina(part)
    except Exception:
        testi = {}
    righe = []
    for l in part.lines.all():
        pts = l.mask or l.baseline
        if not pts:
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        c = _centro(l.baseline or l.mask)
        righe.append({'id': l.pk, 'x0': min(xs), 'y0': min(ys), 'x1': max(xs), 'y1': max(ys), 'cx': c[0], 'cy': c[1],
                      'testo': (testi.get(l.pk) or ('', ''))[0] if isinstance(testi.get(l.pk), tuple) else str(testi.get(l.pk) or '')})
    ordine = list(doc.parts.order_by('order').values_list('pk', flat=True))
    i = ordine.index(part.pk)
    return JsonResponse({'larghezza': larghezza, 'altezza': altezza, 'righe': righe,
                         'prec': ordine[i - 1] if i > 0 else None, 'succ': ordine[i + 1] if i + 1 < len(ordine) else None})


# ---------------------------------------------------------------- Striscia della pagina accanto
BORDO = 0.05     # una riga «tocca il bordo» se arriva entro il 5% dal lato dell'immagine
MIN_RIGHE = 3    # servono almeno 3 righe sullo stesso bordo per dire che è una colonna della pagina accanto


def _larghezza(part):
    from PIL import Image
    chiave = f'elparet:larghezza:{part.pk}'
    w = cache.get(chiave)
    if w is None:
        with part.image.open('rb') as f:
            w = Image.open(f).size[0]
        cache.set(chiave, w, 60 * 60 * 24 * 30)
    return w


def striscia(part):
    """Righe della colonna della pagina accanto: strette e attaccate al bordo sinistro o destro dell'immagine.
    Restituisce (lato, [pk delle righe]); lato = 'destra', 'sinistra' o ''."""
    w = _larghezza(part)
    dx, sx = [], []
    for l in part.lines.all().only('pk', 'baseline', 'mask'):
        pts = l.mask or l.baseline
        if not pts:
            continue
        xs = [p[0] for p in pts]
        x0, x1 = min(xs), max(xs)
        if x1 - x0 > 0.35 * w:
            continue                      # riga lunga: è della pagina vera
        if x1 >= w * (1 - BORDO):
            dx.append(l.pk)
        elif x0 <= w * BORDO:
            sx.append(l.pk)
    lato, righe = max((('destra', dx), ('sinistra', sx)), key=lambda x: len(x[1]))
    return (lato, righe) if len(righe) >= MIN_RIGHE else ('', [])


def _togli(doc, parti):
    """Cancella le strisce delle pagine date e aggiorna l'archivio del registro."""
    tot = np = 0
    for part in parti:
        lato, righe = striscia(part)
        if righe:
            from .ritagli import salva_striscia
            salva_striscia(part, lato, part.lines.filter(pk__in=righe).only('pk', 'baseline', 'mask'))
            part.lines.filter(pk__in=righe).delete()
            tot += len(righe)
            np += 1
            if hasattr(part, 'recalculate_ordering'):
                try:
                    part.recalculate_ordering()
                except Exception:
                    pass
    if not tot:
        return 'Nessuna striscia da togliere.'
    from .indice import aggiorna
    prima = Evento.objects.filter(fonte__documento=doc).count()
    aggiorna([doc], log=lambda *_: None)
    dopo = Evento.objects.filter(fonte__documento=doc).count()
    return f'Tolte {tot} righe della pagina accanto da {np} pagine. Archivio aggiornato: {max(0, prima - dopo)} voci in meno.'


@login_required
def striscia_pagina(request, pk, part_pk):
    part = _parte(request, pk, part_pk)
    if request.method == 'POST':
        return JsonResponse({'messaggio': _togli(part.document, [part])})
    lato, righe = striscia(part)
    return JsonResponse({'lato': lato, 'n': len(righe), 'righe': righe})


@login_required
def strisce_documento(request, pk):
    doc = _doc(request, pk)
    parti = list(doc.parts.order_by('order'))
    if request.method == 'POST':
        sel = set(json.loads(request.body or '{}').get('parti') or [p.pk for p in parti])
        return JsonResponse({'messaggio': _togli(doc, [p for p in parti if p.pk in sel])})
    out = []
    for p in parti:
        try:
            lato, righe = striscia(p)
        except Exception:
            lato, righe = '', []
        out.append({'id': p.pk, 'n': len(righe), 'lato': lato})
    return JsonResponse({'pagine': out})
