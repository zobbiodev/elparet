"""elParet: guscio comune delle pagine (barra in alto, menu utente con densità e colori,
logo a strati, orologio in basso, motore delle tabelle con ordinamento e filtri come Excel).
Le pagine di eScriptorium restano le sue; qui solo le pagine di elParet."""
import html
import re

from django.http import HttpResponse
from django.middleware.csrf import get_token

from . import logo_dati as LD

# v13: l'ordine segue le fasi: caricamento e segmentazione (Comuni), trascrizione (Campagne),
# addestramento sulle letture, indice (Archivio), poi uso dei dati; i lavori in corso restano in fondo
# schede del menù: le 20 fasi dalla fonte unica (fase.FASI), poi Comuni, Flowchart e il gruppo Controllo.
# Le chiavi vecchie delle pagine operative (upload, campagne, addestra, verifica) evidenziano la fase corrispondente.
from .fase import FASI as _FASI, ICONE as _ICONE, url_fase as _url_fase  # noqa: E402
SCHEDE = ([(f[1], f[3], _url_fase(f[1]), _ICONE[f[1]]) for f in _FASI]
          + [('documenti', 'Comuni', '/progetti/', 'location_city'),
             ('lavori', 'Lavori in corso', '/lavori/', 'pending_actions'),
             ('errori', 'Errori', '/goocr/claude/fase/errori/', 'error'),
             ('manutenzione', 'Manutenzione', '/goocr/claude/fase/manutenzione/', 'build'),
             ('flowchart', 'Flowchart', '/flusso/', 'account_tree')])
ALIAS_SCHEDA = {'upload': 'carico', 'campagne': 'camp', 'addestra': 'addes', 'verifica': 'corr', 'archivio': 'arch', 'statistiche': 'stat'}

CSS = r"""
*{box-sizing:border-box}body{margin:0}
.app{background:var(--bg);color:var(--tx);font-family:Roboto,system-ui,-apple-system,'Segoe UI',sans-serif;font-size:var(--fs);min-height:100vh;display:flex;flex-direction:column}
.app a{color:var(--p)}
.ms{font-family:'Material Symbols Outlined';font-weight:normal;font-style:normal;font-size:calc(var(--fs) + 5px);line-height:1;display:inline-block;white-space:nowrap;font-feature-settings:'liga';vertical-align:middle;overflow:hidden;max-width:1.2em}
.appbar{position:sticky;top:0;z-index:30;background:var(--bar);color:var(--bartx);display:flex;align-items:center;gap:var(--g);padding:0 var(--px);min-height:var(--barh);box-shadow:0 1px 3px rgba(0,0,0,.3)}
.logo-btn{display:flex;align-items:center;gap:8px;border:0;background:none;color:var(--bartx);padding:2px 8px 2px 2px;border-radius:20px;cursor:pointer;font:500 calc(var(--fs) + 4px) Roboto,system-ui,sans-serif}
.logo-btn button,.logo-btn a{border:0;background:none;color:var(--bartx)!important;cursor:pointer;font:inherit;text-decoration:none;padding:2px 6px;border-radius:16px;display:flex;align-items:center}
.logo-btn button:hover,.logo-btn a:hover{background:rgba(255,255,255,.12)}.logo-btn{padding:2px 0;gap:0}
.tabs{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none;min-width:0}
.tab{display:flex;align-items:center;gap:5px;color:var(--bartx)!important;opacity:.8;padding:var(--by) var(--bx);border-radius:16px;white-space:nowrap;font-weight:500;text-decoration:none}
.tab:hover{background:rgba(255,255,255,.1);opacity:1}.tab.on{background:rgba(255,255,255,.2);opacity:1}
.badge{background:#d93025;color:#fff;border-radius:10px;padding:0 6px;font-size:var(--fs2);font-weight:500}.badge:empty{display:none}
.ubtn{border:0;background:none;color:var(--bartx);border-radius:50%;width:34px;height:34px;display:inline-flex;align-items:center;justify-content:center;cursor:pointer}
.ubtn:hover{background:rgba(255,255,255,.18)}
.grow{flex-grow:1}
.main{flex-grow:1;padding:var(--py) var(--px) 16px;width:100%;max-width:none;margin:0 auto}
.col{display:flex;flex-direction:column;gap:var(--g)}.row{display:flex;gap:var(--g);align-items:center}.wrap{flex-wrap:wrap}
h1{margin:0;font-size:calc(var(--fs) + 6px);font-weight:400}h2{margin:0;font-size:calc(var(--fs) + 3px);font-weight:500}
.muted{color:var(--mu)}.small{font-size:var(--fs2)}
.card{background:var(--surf);border-radius:var(--r);box-shadow:0 1px 2px rgba(0,0,0,.15),0 1px 3px 1px rgba(0,0,0,.06);padding:var(--py) var(--px)}
.flat{padding:0;overflow:auto}
.btn{display:inline-flex;align-items:center;gap:5px;border:0;border-radius:16px;padding:var(--by) var(--bx);font:500 var(--fs) Roboto,system-ui,sans-serif;cursor:pointer;white-space:nowrap;text-decoration:none!important}
.btn-f{background:var(--p);color:var(--onp)!important}.btn-t{background:var(--pc);color:var(--onpc)!important}.btn-o{background:none;border:1px solid var(--ol);color:var(--p)!important}
.btn-s{padding:1px calc(var(--bx) - 4px);font-size:var(--fs2)}
.icon-btn{border:0;background:none;width:30px;height:30px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;cursor:pointer;color:var(--mu)}.icon-btn:hover{background:var(--hov)}
.tf,.main input:not([type=checkbox]):not([type=radio]):not([type=range]),.main select,.main textarea{border:1px solid var(--ol);border-radius:4px;padding:var(--by) var(--cx);background:var(--surf);color:var(--tx);font:var(--fs) Roboto,system-ui,sans-serif;min-width:0}
.main textarea{width:100%}
.main button:not(.btn):not(.icon-btn):not(.thb):not(.fbtn):not(.mi):not(.chip){border:0;border-radius:16px;padding:var(--by) var(--bx);background:var(--p);color:var(--onp);font:500 var(--fs) Roboto,system-ui,sans-serif;cursor:pointer}
.search-field{display:flex;align-items:center;gap:6px;border:1px solid var(--ln);border-radius:20px;padding:0 12px;background:var(--bg2);flex:1 1 280px;min-width:0;color:var(--mu)}
.search-field input{border:0!important;background:none!important;outline:none;flex-grow:1;padding:var(--by) 0!important}
.chip{display:inline-flex;align-items:center;gap:4px;border:1px solid var(--ln);border-radius:8px;padding:1px var(--cx);background:var(--surf);color:var(--tx)!important;font-size:var(--fs2);cursor:pointer;white-space:nowrap;text-decoration:none!important}
.chip.on{background:var(--pc);border-color:var(--pc);color:var(--onpc)!important}
.pill{display:inline-block;padding:0 7px;border-radius:9px;font-size:var(--fs2);font-weight:500;white-space:nowrap;background:var(--sel);color:var(--tx)}
.pill.uso{background:var(--p);color:var(--onp)}
.snack{background:#323232;color:#f1f1f1;border-radius:4px;padding:var(--by) var(--px)}
/* tabelle (anche quelle delle pagine vecchie) */
.app table{border-collapse:collapse;width:100%;background:var(--surf)}
.app th{text-align:left;font-weight:500;font-size:var(--fs2);line-height:1.15;color:var(--bartx);background:var(--bar);padding:var(--cy) var(--cx);white-space:normal;vertical-align:bottom}
.app td{padding:var(--cy) var(--cx);border-top:1px solid var(--ln);vertical-align:top;white-space:normal;overflow-wrap:anywhere}
.eltab td{white-space:nowrap;overflow-wrap:normal}
.eltab td.cella-a-capo{white-space:normal;overflow-wrap:anywhere}
.app td code,.app th code{white-space:nowrap;overflow-wrap:normal}
.app td+td{border-left:1px solid var(--ln)}.app th+th{border-left:1px solid rgba(255,255,255,.18)}
.app tbody>tr:nth-child(even),.app table>tr:nth-child(even){background:var(--zb)}
.app tr.click{cursor:pointer}.app tr.sel{background:var(--sel)!important}.app tr.click:hover{background:var(--hov)}
.app td.wr,.legacy td{white-space:normal}.app td.wr{min-width:220px}
.app .num{text-align:right;font-variant-numeric:tabular-nums}.app .b{font-weight:500}.app .p{color:var(--p);font-weight:500}
.app td.sub{background:var(--bg2)!important;padding:var(--py) var(--px) var(--py) 22px;white-space:normal}
.thb{border:0;background:none;padding:0 2px;font:500 var(--fs2) Roboto,system-ui,sans-serif;color:var(--bartx);cursor:pointer;text-align:left;line-height:1.15;white-space:normal}
.fbtn{cursor:pointer;border:1px solid rgba(255,255,255,.35);background:transparent;color:var(--bartx);border-radius:4px;padding:0 4px;font-size:10px;line-height:14px;margin-left:2px}
.fbtn.on{background:var(--bartx);color:var(--bar);border-color:var(--bartx)}
.eltab thead th{position:relative;padding-bottom:20px!important}.eltab thead th .thb{display:block}.eltab thead th[style*="right"] .thb{text-align:right;width:100%}.eltab thead th .fbtn{position:absolute;right:4px;bottom:3px;margin:0}
.fab-filtro{position:fixed;right:16px;bottom:44px;z-index:40;width:48px;height:48px;border-radius:50%;border:0;background:var(--p);color:#fff;box-shadow:0 3px 10px rgba(0,0,0,.3);display:flex;align-items:center;justify-content:center;cursor:pointer}
.serif{font-family:Georgia,serif}
.legacy .box{background:var(--surf);border-radius:var(--r);padding:var(--py) var(--px);margin:var(--g) 0;box-shadow:0 1px 2px rgba(0,0,0,.12)}
.legacy h1{margin:0 0 var(--g)}
.dd{position:fixed;z-index:50;width:280px;max-width:calc(100vw - 8px);background:var(--surf);color:var(--tx);border-radius:8px;box-shadow:0 4px 16px rgba(0,0,0,.3);padding:6px;display:flex;flex-direction:column;gap:2px}
.mi{text-align:left;border:0;background:none;padding:var(--by) 8px;border-radius:4px;cursor:pointer;font:var(--fs) Roboto,system-ui,sans-serif;display:flex;gap:8px;align-items:center;color:var(--tx);text-decoration:none!important}
.mi:hover{background:var(--hov)}
.dd .lst{max-height:220px;overflow:auto;display:flex;flex-direction:column;gap:1px;border:1px solid var(--ln);border-radius:4px;padding:4px}
.dd label{display:flex;gap:6px;align-items:center}
.menu-u{position:fixed;right:8px;top:calc(var(--barh) + 4px);z-index:52;width:340px;max-width:calc(100vw - 16px);background:var(--surf);color:var(--tx);border-radius:12px;box-shadow:0 4px 16px rgba(0,0,0,.3);padding:var(--py) var(--px);display:none;flex-direction:column;gap:var(--g)}
.menu-u.on{display:flex}
.menu-u td{white-space:normal;border-left:0!important}.menu-u tr{background:none!important}
.sw{width:28px;height:28px;border-radius:50%;border:2px solid var(--ln);cursor:pointer;padding:0}.sw.on{border:3px solid var(--p)}
.seg{display:inline-flex;border:1px solid var(--ol);border-radius:16px;overflow:hidden;max-width:100%;flex-wrap:wrap}
.seg button{border:0;border-left:1px solid var(--ol);background:none;padding:var(--by) var(--bx);font:500 var(--fs2) Roboto,system-ui,sans-serif;cursor:pointer;color:var(--tx)}
.seg button:first-child{border-left:0}.seg button.on{background:var(--pc);color:var(--onpc)}.main .seg button{background:none!important;color:var(--tx)!important;padding:2px 9px;font-size:12px}.main .seg button.on{background:var(--pc)!important;color:var(--onpc)!important;font-weight:600}
.scrim{position:fixed;inset:0;background:rgba(0,0,0,.4);z-index:60;display:none}.scrim.on{display:block}
.dialog{position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:61;width:960px;max-width:calc(100vw - 16px);max-height:calc(100vh - 16px);overflow:auto;background:var(--surf);color:var(--tx);border-radius:20px;box-shadow:0 8px 32px rgba(0,0,0,.35);padding:var(--py) var(--px);display:none;flex-direction:column;gap:var(--g)}
.dialog.on{display:flex}
.big{flex:0 0 auto;width:240px;max-width:100%}.big svg{width:100%;height:auto;display:block}
.lv{display:none}.app[data-liv="g"] .lv-g,.app[data-liv="n"] .lv-n,.app[data-liv="b"] .lv-b,.app[data-liv="t"] .lv-t,.app[data-liv="q"] .lv-q{display:block}
.legenda tr.hl{background:var(--pc)!important;color:var(--onpc)}
.big .foglia{cursor:pointer}.big.hov .foglia{opacity:.3}.big.hov .foglia.hl{opacity:1;stroke:#000;stroke-width:1}
.big.hov g[data-z]{opacity:.25}.big.hov g[data-z].hl{opacity:1}
.thumb{display:flex;flex-direction:column;align-items:center;gap:2px;border:2px solid transparent;border-radius:12px;background:var(--bg2);padding:4px 8px;cursor:pointer;font:500 var(--fs2) Roboto,system-ui,sans-serif;color:var(--mu)}
.thumb.on{border-color:var(--p);background:var(--pc);color:var(--onpc)}
.anteprima{position:fixed;z-index:70;pointer-events:none;background:var(--surf);border-radius:8px;box-shadow:0 6px 24px rgba(0,0,0,.35);padding:4px;display:none}
.anteprima.on{display:block}.anteprima img{display:block;max-width:300px;max-height:420px}
.anteprima div{font-size:var(--fs2);color:var(--mu);padding:2px 2px 0}
.prog{height:6px;background:var(--sel);border-radius:3px;overflow:hidden;min-width:60px;flex:1 1 60px}.prog div{height:6px;background:var(--p)}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block;margin-right:5px}
.foot{display:flex;gap:var(--g);align-items:center;padding:2px var(--px);font-size:var(--fs2);color:var(--mu);border-top:1px solid var(--ln);background:var(--surf);position:fixed;left:0;right:0;bottom:0;z-index:25}
.app{padding-bottom:calc(var(--fs2) + 10px)}
.app thead th{position:sticky;top:0;z-index:2}
.eltab{overflow:auto;overscroll-behavior:auto}
.eltab td.fz{position:sticky;z-index:1;background:var(--surf)}.eltab tbody>tr:nth-child(even)>td.fz{background:var(--zb)}
.eltab tfoot td{position:sticky;bottom:0;z-index:2;background:var(--surf);font-weight:600;border-top:2px solid var(--ol);white-space:nowrap}.eltab tfoot td.fz{z-index:4}
.eltab tr.sel>td.fz{background:var(--pc)}.eltab th.fz{position:sticky;z-index:3}
.eltab td.fz,.eltab th.fz{border-left:0!important;box-shadow:inset -1px 0 0 var(--ln)}.eltab th.fz{box-shadow:inset -1px 0 0 rgba(255,255,255,.18)}
.eltab .fz.fzl{box-shadow:inset -2px 0 0 var(--ol)}
@media (max-width:720px){.tab .tl,.logo-btn .tl{display:none}.tab{padding:var(--by) 8px}.main{padding:var(--py) 6px 12px}.dialog{top:auto;bottom:0;left:0;right:0;transform:none;width:auto;max-width:100%;border-radius:20px 20px 0 0;max-height:92vh}}
"""

TEMI = {
    'grigio': ('Grigi', '#3c4043', '#e8eaed', '--p:#5f6368;--onp:#fff;--pc:#e8eaed;--onpc:#202124;--bar:#3c4043;--bartx:#f1f3f4;--bg:#f1f3f4;--bg2:#f8f9fa;--surf:#fff;--tx:#202124;--mu:#5f6368;--ln:#dadce0;--ol:#80868b;--hov:#eceef1;--sel:#e3e5e8;--zb:#f7f8f9;'),
    'blu': ('Blu Brescia', '#1f4e9c', '#d8e2ff', '--p:#1f4e9c;--onp:#fff;--pc:#d8e2ff;--onpc:#001a41;--bar:#1f4e9c;--bartx:#eef2ff;--bg:#f3f4f9;--bg2:#f6f7fb;--surf:#fff;--tx:#1a1c20;--mu:#5d6068;--ln:#e1e2ec;--ol:#74777f;--hov:#eef2ff;--sel:#e3ebff;--zb:#f6f8fd;'),
    'verde': ('Verde lago', '#2e6b5e', '#cdeae2', '--p:#2e6b5e;--onp:#fff;--pc:#cdeae2;--onpc:#00201a;--bar:#2e6b5e;--bartx:#ecf7f3;--bg:#f2f5f4;--bg2:#f6f9f8;--surf:#fff;--tx:#191c1b;--mu:#58605d;--ln:#dbe3e0;--ol:#707975;--hov:#ecf5f1;--sel:#dcefe9;--zb:#f4f9f7;'),
    'scuro': ('Scuro', '#202124', '#3c4043', '--p:#a8c7fa;--onp:#062e6f;--pc:#3c4043;--onpc:#e8eaed;--bar:#202124;--bartx:#e8eaed;--bg:#131314;--bg2:#1b1c1d;--surf:#1f2021;--tx:#e8eaed;--mu:#9aa0a6;--ln:#3c4043;--ol:#8e918f;--hov:#28292a;--sel:#303134;--zb:#252627;'),
}

JS = r"""
(function(){
var T=%TEMI%, R=document.documentElement, A=document.getElementById('elp');
function ls(k,d){try{var v=localStorage.getItem(k);return v===null?d:v}catch(e){return d}}
function ss(k,v){try{localStorage.setItem(k,v)}catch(e){}}
function dens(L){var r=function(x){return Math.round(x*10)/10};
 return '--fs:'+r(11.5+.5*L)+'px;--fs2:'+r(10+.5*L)+'px;--cy:'+Math.max(0,L-2)+'px;--cx:'+(3+L)+'px;--by:'+r(1+.6*L)+'px;--bx:'+r(6+1.3*L)+'px;--g:'+(2+L)+'px;--py:'+(2+L)+'px;--px:'+(4+L)+'px;--barh:'+(36+2*L)+'px;--r:'+(4+L)+'px;'}
function aspetto(){var t=ls('elp_tema','grigio'),d=+ls('elp_dens','4');if(!T[t])t='grigio';
 A.setAttribute('style',T[t][3]+dens(d));if(A.classList.contains('elp-barra'))R.setAttribute('style',T[t][3]+dens(d));
 var dl=document.getElementById('dens-v');if(dl){dl.value=d;document.getElementById('dens-t').textContent='livello '+d+' di 10 · 1 = più compatto · predefinito 4'}
 document.querySelectorAll('.sw').forEach(function(b){b.classList.toggle('on',b.dataset.t===t)});
 var tn=document.getElementById('tema-n');if(tn)tn.textContent=T[t][0]}
window.ELP={ls:ls,ss:ss,
 /* tre gruppi di colonne (SPECIFICHE A): ELP.G va in `gruppi`; ELP.tre(cols,{chiave:'in'|'par'|'out'}) assegna il gruppo
    (le colonne non citate sono OUTPUT) e le riordina in modo che ogni gruppo sia contiguo. */
 G:[{k:'in',n:'INPUT',colore:'#5f6368'},{k:'par',n:'PARAMETRI',colore:'#8e44ad'},{k:'out',n:'OUTPUT',colore:'var(--p)'}],
 tre:function(cols,m){var ord={in:0,par:1,out:2};return cols.map(function(c,i){return Object.assign({},c,{g:m[c.k]||'out',_o:i})})
  .sort(function(a,b){return ord[a.g]-ord[b.g]||a._o-b._o})},
 trePos:function(cols,nIn,nPar){return cols.map(function(c,i){return Object.assign({},c,{g:i<nIn?'in':i<nIn+(nPar||0)?'par':'out'})})},
 csrf:function(){return (document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||'%CSRF%'},
 esc:function(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})},
 post:function(u,dati){return fetch(u,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},body:JSON.stringify(dati)}).then(function(r){return r.json()})}};
aspetto();
// menu utente
var mu=document.getElementById('menu-u');
document.getElementById('ubtn').onclick=function(e){e.stopPropagation();mu.classList.toggle('on')};
document.addEventListener('click',function(e){if(!mu.contains(e.target))mu.classList.remove('on')});
document.getElementById('dens-v').oninput=function(){ss('elp_dens',this.value);aspetto()};
document.getElementById('dens-m').onclick=function(){ss('elp_dens',Math.max(1,+ls('elp_dens','4')-1));aspetto()};
document.getElementById('dens-p').onclick=function(){ss('elp_dens',Math.min(10,+ls('elp_dens','4')+1));aspetto()};
document.querySelectorAll('.sw').forEach(function(b){b.onclick=function(){ss('elp_tema',b.dataset.t);aspetto()}});
// logo a strati
var LIV=['g','n','b','t','q'];
function liv(k){A.dataset.liv=k;ss('elp_liv',k);document.querySelectorAll('[data-liv-btn]').forEach(function(b){b.classList.toggle('on',b.dataset.livBtn===k)})}
liv(ls('elp_liv','g'));
var dlg=document.getElementById('dlg'),scr=document.getElementById('scrim');
function logo(on){dlg.classList.toggle('on',on);scr.classList.toggle('on',on)}
document.getElementById('logo-btn').onclick=function(){logo(true)};
document.querySelectorAll('[data-chiudi-logo]').forEach(function(b){b.onclick=function(){logo(false)}});
document.querySelectorAll('[data-liv-btn]').forEach(function(b){b.onclick=function(){liv(b.dataset.livBtn)}});
document.getElementById('liv-m').onclick=function(){liv(LIV[Math.max(0,LIV.indexOf(A.dataset.liv)-1)])};
document.getElementById('liv-p').onclick=function(){liv(LIV[Math.min(4,LIV.indexOf(A.dataset.liv)+1)])};
function evid(k,z){document.querySelectorAll('.big').forEach(function(b){b.classList.toggle('hov',!!k)});
 document.querySelectorAll('.dialog [data-k]').forEach(function(el){el.classList.toggle('hl',el.dataset.k===k)});
 document.querySelectorAll('.dialog g[data-z]').forEach(function(el){el.classList.toggle('hl',el.dataset.z===z)})}
dlg.addEventListener('mouseover',function(e){var el=e.target.closest('[data-k]');if(el)evid(el.dataset.k,el.dataset.z)});
dlg.addEventListener('mouseout',function(e){var el=e.target.closest('[data-k]');if(el)evid(null,null)});
// orologio
var GG=['domenica','lunedì','martedì','mercoledì','giovedì','venerdì','sabato'],p2=function(n){return(n<10?'0':'')+n};
function ora(){var d=new Date();document.getElementById('orologio').textContent=GG[d.getDay()]+' '+p2(d.getDate())+'/'+p2(d.getMonth()+1)+'/'+d.getFullYear()+' '+p2(d.getHours())+':'+p2(d.getMinutes())+':'+p2(d.getSeconds())}
ora();setInterval(ora,1000);
// lavori in corso: numero nella scheda
function badge(){var b=document.getElementById('foot-lavori');if(!b)return;
 var K='elp_foot';
 function leggi(){try{return JSON.parse(localStorage.getItem(K)||'null')}catch(e){return null}}
 function mostra(t,at){var m=Math.round((Date.now()-at)/60000);b.textContent=t+(m>=2?' · dati di '+m+' min fa':'')}
 b.textContent='aggiornamento…';
 if(badge.occupato)return;badge.occupato=true;
 var ctl=typeof AbortController!=='undefined'?new AbortController():null;
 var tm=setTimeout(function(){if(ctl)ctl.abort()},20000);
 /* cruscotto.json è solo cache (calcolato ogni 2 minuti dal worker): nessuna query dal piè di pagina */
 fetch('/goocr/claude/cruscotto.json',{credentials:'same-origin',signal:ctl?ctl.signal:undefined}).then(function(r){return r.json()}).then(function(d){
  if(!d.quando)return;
  var t;if(!(d.in_corso||d.in_coda))t='nessun lavoro in coda';
  else{var e=d.eta_secondi,f=e==null?'':(e>=172800?' · fine tra ~'+Math.floor(e/86400)+' g '+Math.round(e%86400/3600)+' h':e>=3600?' · fine tra ~'+Math.floor(e/3600)+' h '+Math.round(e%3600/60)+' min':' · fine tra ~'+Math.max(1,Math.round(e/60))+' min');
   t='in corso '+d.in_corso+' · in coda '+d.in_coda.toLocaleString('it-IT')+f}
  var at=Math.round(d.quando*1000);try{localStorage.setItem(K,JSON.stringify({t:t,at:at}))}catch(x){}
  mostra(t,at)
 }).catch(function(){var c2=leggi();if(c2){b.textContent=c2.t+' · dato non aggiornato'}}).then(function(){clearTimeout(tm);badge.occupato=false})}
badge();setInterval(badge,30000);
})();

/* Tabella con ordinamento e filtri come Excel. cols: [{k,n,tipo:'data'|'',cls}] */
/* pulsante di filtro in basso a destra: apre l'elenco colonne della tabella attiva (v13) */
var ELFAB=(function(){var tabelle=[],attiva=null,fab=null;
 function crea(){if(fab)return;fab=document.createElement('button');fab.className='fab-filtro';fab.title='Filtra le colonne della tabella';fab.setAttribute('aria-label','Filtra la tabella');
  fab.innerHTML='<span class="ms">filter_alt</span>';fab.onclick=function(e){e.stopPropagation();if(attiva)attiva.t.menu(fab)};(document.getElementById('elp')||document.body).appendChild(fab)}
 return {registra:function(t,box,o){crea();var voce={t:t,box:box,o:o};
  tabelle=tabelle.filter(function(v){return v.box!==box});tabelle.push(voce);          // una voce per riquadro: la tabella nuova sostituisce la vecchia
  if(!attiva||attiva.box===box||tabelle.indexOf(attiva)<0)attiva=voce;
  box._elfabVoce=voce;if(!box._elfabPd){box._elfabPd=1;box.addEventListener('pointerdown',function(){attiva=box._elfabVoce})}}};
})();

/* tabelle dichiarate nel server: <div data-eltab-json='{cols,dati,…}'> si costruisce da sola, anche se è inserita dopo il caricamento */
function elTabDaAttributo(box){
 if(!box||box.dataset.eltabFatto)return;box.dataset.eltabFatto='1';
 var c;try{c=JSON.parse(box.dataset.eltabJson)}catch(e){return}
 var dati=c.dati||[];delete c.dati;
 /* colonne con h:true: la cella mostra r[k+'_h'] (HTML già preparato e protetto dal server: link, pulsanti, campi);
    ordinamento e filtri usano r[k] (il testo semplice) */
 (c.cols||[]).forEach(function(x){if(x.h){var k=x.k;x.html=function(r){return r[k+'_h']!=null?String(r[k+'_h']):ELP.esc(r[k]==null?'':String(r[k]))}}});
 var t=new ElTab(box,c);t.dati(dati);
}
function elTabCerca(nodo){
 if(!nodo||nodo.nodeType!==1)return;
 if(nodo.matches&&nodo.matches('[data-eltab-json]'))elTabDaAttributo(nodo);
 if(nodo.querySelectorAll)nodo.querySelectorAll('[data-eltab-json]').forEach(elTabDaAttributo);
}
(function(){
 elTabCerca(document.body);
 new MutationObserver(function(ms){ms.forEach(function(m){m.addedNodes.forEach(elTabCerca)})}).observe(document.body,{childList:true,subtree:true});
})();
function ElTab(box,o){
 var s={col:o.ordina||o.cols[0].k,dir:o.dir||1},fl={},anni={},dd=null,self=this;
 /* una sola tabella attiva per riquadro: se ne nasce un'altra sullo stesso box (nuova ricerca) la vecchia smette di ascoltare. Prima restavano
    attive tutte: allo scorrimento ridisegnavano le loro righe nel box e il «seleziona tutto» valeva anche per loro (Catalogo Antenati, 17/11/2026) */
 var ascolti=[];function su(t,ev,fn,op){t.addEventListener(ev,fn,op);ascolti.push([t,ev,fn,op])}
 this.distruggi=function(){self.morto=true;ascolti.forEach(function(a){a[0].removeEventListener(a[1],a[2],a[3])})};
 if(box._elTab&&box._elTab.distruggi)box._elTab.distruggi();box._elTab=this;
 box.classList.add('eltab');ELFAB.registra(this,box,o);var nfz=(o.scelta?1:0)+(o.fisse==null?2:o.fisse);
 function altezza(){if(box.dataset.alt==='no')return;if(!box.dataset.alt){if(getComputedStyle(box).maxHeight!=='none'){box.dataset.alt='no';return}box.dataset.alt='auto'}
  var f=document.querySelector('#elp .foot'),fh=f?f.offsetHeight:0,top=box.getBoundingClientRect().top+scrollY;
  box.style.maxHeight=Math.max(260,innerHeight-top-fh-10)+'px'}
 /* gruppi di colonne (INPUT · PARAMETRI · OUTPUT): sovra-intestazione colorata e celle tinte; le celle fisse restano opache */
 if(o.gruppi&&!document.getElementById('eltab-nowrap')){var nw=document.createElement('style');nw.id='eltab-nowrap';nw.textContent='.eltab table.senza-a-capo{table-layout:fixed}.eltab table.senza-a-capo th,.eltab table.senza-a-capo td{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.eltab table.senza-a-capo th:not(.fz){position:relative}.eltab table.senza-a-capo thead th{white-space:normal;line-height:1.15;overflow:visible}.eltab table.senza-a-capo thead{position:sticky;top:0;z-index:4}.eltab table.senza-a-capo .rz{position:absolute;right:-3px;top:0;bottom:0;width:7px;cursor:col-resize;z-index:5}.eltab table.senza-a-capo .rz:hover,.eltab table.senza-a-capo .rz.on{background:color-mix(in srgb,var(--p,#888) 35%,transparent)}';document.head.appendChild(nw)}
 if(o.gruppi)o.gruppi.forEach(function(g){var id='eltab-g-'+g.k;if(document.getElementById(id))return;var st=document.createElement('style');st.id=id;
  st.textContent='.eltab th.gh-'+g.k+'{background:'+g.colore+'!important;color:#fff!important;border:0!important}.eltab th.gh-'+g.k+' .thb,.eltab th.gh-'+g.k+' .fbtn{color:#fff!important;background:transparent!important;border-color:transparent!important}.eltab td.g-'+g.k+':not(.fz){background:color-mix(in srgb,'+g.colore+' 8%,transparent)}.eltab tbody>tr:nth-child(even)>td.g-'+g.k+':not(.fz){background:color-mix(in srgb,'+g.colore+' 8%,var(--zb))}.eltab tr.sel>td.g-'+g.k+':not(.fz){background:var(--pc)}';document.head.appendChild(st)});
 function gcol(c){var g=c.g&&o.gruppi&&o.gruppi.find(function(x){return x.k===c.g});return g?g.colore:''}
 function fissa(){if(!nfz)return;var hr=box.querySelector('thead tr:last-child');if(!hr)return;var x=0,ths=hr.children,lefts=[];
  /* la larghezza reale di una colonna è quella della cella più larga (corpo o intestazione): con «senza a capo»
     il corpo è più largo del titolo, e misurare solo l'intestazione sovrapponeva la colonna successiva */
  var cs=(box.querySelector(':scope>table>tbody>tr')||hr).children;
  for(var i=0;i<nfz&&i<ths.length;i++){lefts.push(Math.floor(x));x+=Math.max(ths[i].getBoundingClientRect().width,cs[i]?cs[i].getBoundingClientRect().width:0)}
  [].forEach.call(box.querySelectorAll(':scope>table>thead>tr,:scope>table>tbody>tr'),function(tr){var c=tr.children;if(tr.classList.contains('gr')||c.length<nfz||(c[0].colSpan||1)>1)return;
   for(var i=0;i<lefts.length;i++){c[i].classList.add('fz');c[i].style.left=lefts[i]+'px';c[i].classList.toggle('fzl',i===lefts.length-1)}})}
 su(window,'resize',function(){altezza();if(o.gruppi)larghezze();fissa()});
 if(document.fonts&&document.fonts.ready)document.fonts.ready.then(fissa);   // col carattere definitivo le colonne cambiano larghezza
 var val=function(r,k){return r[k]==null?'':String(r[k])};
 var tipo={};o.cols.forEach(function(c){tipo[c.k]=c.tipo||''});
 var chiave=function(k,v){return tipo[k]==='data'?v.split('/').reverse().join('-'):v};
 var cmp=function(a,b){return a===b?0:a===''?1:b===''?-1:a.localeCompare(b,'it',{numeric:true,sensitivity:'base'})};
 var passa=function(r,salta){return o.cols.every(function(c){return c.k===salta||!(fl[c.k]||[]).includes(val(r,c.k))})};
 this.righe=[];this.visibili=[];this.aperta=null;this.scelti={};
 /* larghezze delle colonne (solo registri a gruppi): misurate la prima volta, poi trascinabili dal bordo
    dell'intestazione; ricordate nel browser. Il testo che non ci sta si tronca con i puntini, non va a capo. */
 var chiaveLarg='eltab-man:'+(o.chiave||location.pathname);
 /* manuali: solo le colonne che l'utente ha trascinato, ricordate nel browser. Le altre prendono la larghezza del
    loro contenuto e si allargano o restringono per riempire la finestra: niente spazio vuoto. */
 var manuali={};try{manuali=JSON.parse(localStorage.getItem(chiaveLarg))||{}}catch(e){manuali={}}
 var larg={};
 function chiaviColonne(){return (o.scelta?['_sel']:[]).concat(o.cols.map(function(c){return c.k})).concat(o.azioni?['_az']:[])}
 function larghezze(){var tb=box.querySelector('table');if(!tb)return;var keys=chiaviColonne(),hc=box.querySelectorAll('thead tr:last-child>th'),righe=tb.querySelectorAll('tbody tr');
  tb.querySelectorAll('colgroup').forEach(function(c){c.remove()});tb.style.tableLayout='auto';tb.style.width='auto';
  /* larghezza naturale: intestazione o contenuto delle prime 80 righe, la più larga */
  var nat={};keys.forEach(function(k,i){var m=0;if(hc[i]){var bt=hc[i].querySelector('.thb');var sw=bt?bt.style.whiteSpace:'';if(bt){bt.style.whiteSpace='nowrap';m=bt.getBoundingClientRect().width+26;bt.style.whiteSpace=sw}else{m=hc[i].getBoundingClientRect().width}}
   for(var r=0;r<righe.length&&r<80;r++){var td=righe[r].children[i];if(td)m=Math.max(m,td.getBoundingClientRect().width)}nat[k]=Math.ceil(m)+2});
  var W=box.clientWidth,fisse=0,libere=0;
  keys.forEach(function(k){if(manuali[k]!=null)fisse+=manuali[k];else libere+=nat[k]});
  var f=libere>0?(W-fisse)/libere:1;
  keys.forEach(function(k){larg[k]=manuali[k]!=null?manuali[k]:Math.max(40,Math.floor(nat[k]*Math.max(1,f)))});
  var somma=keys.reduce(function(t,k){return t+larg[k]},0);
  /* se il minimo porta fuori dallo schermo, si toglie dalle colonne libere più larghe (fino a 40 px) */
  var libereK=keys.filter(function(k){return manuali[k]==null});
  for(var g=0;g<300&&somma>W;g++){var mx=null,min=function(k){return Math.min(nat[k],120)};libereK.forEach(function(k){if(larg[k]>min(k)&&(mx==null||larg[k]>larg[mx]))mx=k});if(mx==null)break;var taglio=Math.min(somma-W,larg[mx]-min(mx));larg[mx]-=taglio;somma-=taglio}
  tb.insertAdjacentHTML('afterbegin','<colgroup>'+keys.map(function(k){return '<col data-k="'+k+'" style="width:'+larg[k]+'px">'}).join('')+'</colgroup>');
  tb.style.tableLayout='fixed';tb.style.width=somma+'px';
  hc.forEach(function(th,i){if(keys[i]&&!th.querySelector('.rz')){var z=document.createElement('span');z.className='rz';z.dataset.rz=keys[i];th.appendChild(z)}})}
 var trascina=null;
 su(box,'mousedown',function(e){var z=e.target.closest&&e.target.closest('.rz');if(!z)return;e.preventDefault();e.stopPropagation();
  var k=z.dataset.rz,col=box.querySelector('col[data-k="'+k+'"]');trascina={k:k,col:col,x:e.clientX,w:larg[k]||col.offsetWidth};z.classList.add('on')});
 su(window,'mousemove',function(e){if(!trascina)return;var w=Math.max(40,trascina.w+e.clientX-trascina.x);larg[trascina.k]=w;manuali[trascina.k]=w;trascina.col.style.width=w+'px'});
 su(window,'mouseup',function(){if(!trascina)return;var z=box.querySelector('.rz.on');if(z)z.classList.remove('on');trascina=null;
  try{localStorage.setItem(chiaveLarg,JSON.stringify(manuali))}catch(e){}fissa()});
 /* v13 (R2): si disegnano solo le righe viste; altre se si scorre in fondo */
 var BLOCCO=o.blocco||200,limite=BLOCCO;
 var fotogramma=0;   /* lo scorrimento della pagina e della tabella non rifà il calcolo a ogni evento: una volta per fotogramma */
 function piuRighe(){if(fotogramma)return;fotogramma=requestAnimationFrame(function(){fotogramma=0;
  if(self.morto||limite>=self.visibili.length)return;var vicino=(box.scrollHeight-box.scrollTop-box.clientHeight<400)||(box.getBoundingClientRect().bottom<innerHeight+400);
  if(vicino){limite+=BLOCCO;self.disegna()}})}
 su(box,'scroll',piuRighe,{passive:true});su(window,'scroll',piuRighe,{passive:true});
 this.scelte=function(){return self.righe.filter(function(r){return self.scelti[r.id]})};
 su(box,'change',function(e){var t=e.target;
  if(t.matches('[data-selall]')){self.visibili.forEach(function(r){if(t.checked)self.scelti[r.id]=1;else delete self.scelti[r.id]});self.disegna()}
  else if(t.matches('[data-sel]')){var r=self.righe[+t.closest('tr').dataset.i];if(t.checked)self.scelti[r.id]=1;else delete self.scelti[r.id]}
  else return;if(o.cambio)o.cambio(self.scelte())});
 this.menu=function(btn){chiudi();var rc=btn.getBoundingClientRect();dd=document.createElement('div');dd.className='dd';
  dd.style.left='auto';dd.style.top='auto';dd.style.right='16px';dd.style.bottom=(innerHeight-rc.top+6)+'px';
  dd.innerHTML='<div class="small muted" style="padding:4px 8px">Filtra per colonna</div>'+o.cols.map(function(c){var n=(fl[c.k]||[]).length;
   return '<button class="mi" data-fcol="'+c.k+'"><span class="ms">'+(n?'filter_alt':'filter_alt_off')+'</span>'+ELP.esc(c.n)+(n?' <span class="muted">('+n+' attivi)</span>':'')+'</button>'}).join('');
  dd.onclick=function(e){var b=e.target.closest('[data-fcol]');if(!b)return;filtro(b.dataset.fcol,{getBoundingClientRect:function(){return rc}})};
  (document.getElementById('elp')||document.body).appendChild(dd);setTimeout(function(){document.addEventListener('click',fuori,true)},0)};
 this.dati=function(r){r.forEach(function(x,i){x._i=i});this.righe=r;limite=BLOCCO;this.disegna()};
 this.disegna=function(){
  var vis=this.righe.filter(function(r){return passa(r,null)}).sort(function(a,b){return cmp(chiave(s.col,val(a,s.col)),chiave(s.col,val(b,s.col)))*s.dir});
  this.visibili=vis;
  var nc=o.cols.length+(o.scelta?1:0)+(o.azioni?1:0);
  var gr='';if(o.gruppi&&o.gruppi.length){var segs=[];if(o.scelta)segs.push({n:'',c:1});
   o.cols.forEach(function(c){var g=c.g&&o.gruppi.find(function(x){return x.k===c.g}),u=segs[segs.length-1];if(g&&u&&u.k===c.g)u.c++;else segs.push({k:g?c.g:null,n:g?g.n:'',col:g?g.colore:'',c:1})});
   if(o.azioni)segs.push({n:'',c:1});
   gr='<tr class="gr">'+segs.map(function(x){return '<th colspan="'+x.c+'" style="text-align:center;padding:2px 6px!important;font-weight:600;letter-spacing:.05em;'+(x.col?'background:'+x.col+';color:#fff;border:0':'')+'">'+ELP.esc(x.n)+'</th>'}).join('')+'</tr>'}
  var h='<table'+(o.gruppi?' class="senza-a-capo"':'')+'><thead>'+gr+'<tr>'+(o.scelta?'<th style="width:1%"><input type="checkbox" data-selall title="Seleziona tutte le righe visibili"></th>':'')+o.cols.map(function(c){var gc=gcol(c);return '<th'+(gc?' class="gh-'+c.g+'"':'')+(c.cls&&c.cls.indexOf('num')>=0?' style="text-align:right"':'')+'><button class="thb" data-ord="'+c.k+'">'+ELP.esc(c.n)+(s.col===c.k?(s.dir>0?' ▲':' ▼'):'')+'</button><button class="fbtn'+((fl[c.k]||[]).length?' on':'')+'" data-fil="'+c.k+'" title="Filtro">▾</button></th>'}).join('')+(o.azioni?'<th style="width:1%"></th>':'')+'</tr></thead><tbody>';
  vis.slice(0,limite).forEach(function(r,i){h+='<tr class="click'+(self.aperta===r.id?' sel':'')+'" data-i="'+r._i+'">'+(o.scelta?'<td style="width:1%"><input type="checkbox" data-sel'+(self.scelti[r.id]?' checked':'')+'></td>':'')+o.cols.map(function(c){return '<td class="'+(c.cls||'')+(c.g?' g-'+c.g:'')+'"'+(o.gruppi&&!c.html?' title="'+ELP.esc(val(r,c.k))+'"':'')+'>'+(c.html?c.html(r):ELP.esc(val(r,c.k)))+'</td>'}).join('')+(o.azioni?'<td style="width:1%;white-space:nowrap">'+o.azioni(r)+'</td>':'')+'</tr>';
   if(self.aperta===r.id&&o.dettaglio)h+='<tr><td class="sub" colspan="'+nc+'" data-det="'+r.id+'"></td></tr>'});
  var pie='';if(o.pie){var pt=o.pie(this.righe,vis)||{};pie='<tfoot><tr>'+(o.scelta?'<td></td>':'')+o.cols.map(function(c){return '<td class="'+(c.cls||'')+'">'+(pt[c.k]||'')+'</td>'}).join('')+(o.azioni?'<td></td>':'')+'</tr></tfoot>'}
  box.innerHTML=h+'</tbody>'+pie+'</table>';
  if(o.gruppi)larghezze();
  if(o.scelta){var sa=box.querySelector('[data-selall]');sa.checked=vis.length>0&&vis.every(function(r){return self.scelti[r.id]})}
  if(o.conta){var at=o.cols.filter(function(c){return(fl[c.k]||[]).length}).map(function(c){return c.n});
   o.conta.innerHTML='<b>'+vis.length+' righe</b>'+(at.length?' <span class="muted">filtri: '+ELP.esc(at.join(', '))+'</span> <button class="btn btn-o btn-s" data-pulisci>Cancella filtri</button>':'');
   var pb=o.conta.querySelector('[data-pulisci]');if(pb)pb.onclick=function(){fl={};self.disegna()}}
  if(self.aperta!=null&&o.dettaglio){var td=box.querySelector('[data-det]');if(td)o.dettaglio(self.righe.find(function(r){return r.id===self.aperta}),td)}
  var trg=box.querySelector('thead tr.gr');if(trg&&!o.gruppi){var hg=trg.getBoundingClientRect().height;[].forEach.call(box.querySelectorAll('thead tr:last-child>th'),function(th){th.style.top=hg+'px'})}
  altezza();fissa();
  if(o.dopo)o.dopo(box)};
 su(box,'click',function(e){
  var b=e.target.closest('[data-ord]');if(b){var k=b.dataset.ord;s={col:k,dir:s.col===k?-s.dir:1};self.disegna();return}
  b=e.target.closest('[data-fil]');if(b){e.stopPropagation();filtro(b.dataset.fil,b);return}
  b=e.target.closest('[data-azione]');if(b){var r0=self.righe[+b.closest('tr').dataset.i];if(o.azione)o.azione(b.dataset.azione,r0,b);return}
  if(e.target.closest('[data-sel],[data-selall],input,select,label,button,a'))return;
  var tr=e.target.closest('tr[data-i]');if(tr){var r=self.righe[+tr.dataset.i];if(o.clic)o.clic(r,e);else{self.aperta=self.aperta===r.id?null:r.id;self.disegna()}}});
 function chiudi(){if(dd){dd.remove();dd=null;document.removeEventListener('click',fuori,true)}}
 function fuori(e){if(dd&&!dd.contains(e.target))chiudi()}
 function filtro(k,btn){chiudi();var c=o.cols.find(function(x){return x.k===k}),cerca='';
  dd=document.createElement('div');dd.className='dd';var rc=btn.getBoundingClientRect();
  dd.style.left=Math.max(4,Math.min(rc.left-4,innerWidth-288))+'px';dd.style.top=(rc.bottom+2)+'px';document.getElementById('elp').appendChild(dd);
  function giro(){var conta={};self.righe.filter(function(r){return passa(r,k)}).forEach(function(r){var v=val(r,k);conta[v]=(conta[v]||0)+1});
   var ex=fl[k]||[];ex.forEach(function(v){if(!(v in conta))conta[v]=0});
   var vis=Object.keys(conta).filter(function(v){return !cerca||v.toLowerCase().indexOf(cerca)>=0}).sort(function(a,b){return cmp(chiave(k,a),chiave(k,b))});
   var tutti=vis.every(function(v){return ex.indexOf(v)<0}),voci=[];
   if(tipo[k]==='data'){var g={};vis.forEach(function(v){var y=v.slice(-4);(g[y]=g[y]||[]).push(v)});
    Object.keys(g).sort().forEach(function(y){var ds=g[y],tY=ds.every(function(v){return ex.indexOf(v)<0}),nY=ds.every(function(v){return ex.indexOf(v)>=0});
     voci.push({a:y,n:ds.reduce(function(t,v){return t+conta[v]},0),sel:tY,lab:y+(!tY&&!nY?' (in parte)':''),anno:ds,b:1});
     if(anni[k+y])ds.forEach(function(v){voci.push({v:v,n:conta[v],sel:ex.indexOf(v)<0,lab:v.indexOf('??')===0?'giorno e mese non letti':v,rientro:1})})})}
   else vis.forEach(function(v){voci.push({v:v,n:conta[v],sel:ex.indexOf(v)<0,lab:v===''?'(vuote)':v})});
   dd.innerHTML='<button class="mi" data-az><span class="ms">arrow_upward</span>Ordina dalla A alla Z</button><button class="mi" data-za><span class="ms">arrow_downward</span>Ordina dalla Z alla A</button>'+
    '<button class="mi" data-cl><span class="ms">filter_alt_off</span>Cancella filtro da «'+ELP.esc(c.n)+'»</button>'+
    '<input class="tf" placeholder="Cerca" value="'+ELP.esc(cerca)+'" data-cerca><div class="lst"><label><input type="checkbox" data-tutti'+(tutti?' checked':'')+'> (Seleziona tutto)</label>'+
    voci.map(function(x,i){return '<div style="display:flex;gap:4px;align-items:center;'+(x.rientro?'padding-left:18px;':'')+(x.b?'font-weight:500;':'')+'">'+(x.anno?'<button class="icon-btn" style="width:14px;height:14px" data-esp="'+x.a+'">'+(anni[k+x.a]?'▾':'▸')+'</button>':'')+
     '<label><input type="checkbox" data-v="'+i+'"'+(x.sel?' checked':'')+'> '+ELP.esc(x.lab)+' <span class="muted">('+x.n+')</span></label></div>'}).join('')+
    '</div><div class="row" style="justify-content:flex-end"><button class="btn btn-f btn-s" data-ok>OK</button></div>';
   var set=function(arr){fl[k]=arr;self.disegna()};
   dd.querySelector('[data-az]').onclick=function(){s={col:k,dir:1};chiudi();self.disegna()};
   dd.querySelector('[data-za]').onclick=function(){s={col:k,dir:-1};chiudi();self.disegna()};
   dd.querySelector('[data-cl]').onclick=function(){fl[k]=[];chiudi();self.disegna()};
   dd.querySelector('[data-ok]').onclick=chiudi;
   var ci=dd.querySelector('[data-cerca]');ci.oninput=function(){cerca=this.value.toLowerCase();var p=this.selectionStart;giro();var n=dd.querySelector('[data-cerca]');n.focus();n.setSelectionRange(p,p)};
   dd.querySelector('[data-tutti]').onchange=function(){var tt=vis;set(tutti?Array.from(new Set(ex.concat(tt))):ex.filter(function(v){return tt.indexOf(v)<0}));giro()};
   dd.querySelectorAll('[data-esp]').forEach(function(b){b.onclick=function(){anni[k+b.dataset.esp]=!anni[k+b.dataset.esp];giro()}});
   dd.querySelectorAll('[data-v]').forEach(function(cb){cb.onchange=function(){var x=voci[+cb.dataset.v];
    if(x.anno)set(x.sel?Array.from(new Set(ex.concat(x.anno))):ex.filter(function(v){return x.anno.indexOf(v)<0}));
    else set(ex.indexOf(x.v)>=0?ex.filter(function(v){return v!==x.v}):ex.concat([x.v]));giro()}})}
  giro();setTimeout(function(){document.addEventListener('click',fuori,true)},0)}
}

/* anteprima al passaggio del mouse, attivabile con un interruttore */
function ElAnteprima(box,interruttore,url){
 var p=document.createElement('div');p.className='anteprima';p.innerHTML='<img alt=""><div></div>';document.getElementById('elp').appendChild(p);
 var on=ELP.ls('elp_anteprima','0')==='1';
 function stato(){interruttore.classList.toggle('on',on);interruttore.querySelector('.ms').textContent=on?'visibility':'visibility_off'}
 stato();interruttore.onclick=function(){on=!on;ELP.ss('elp_anteprima',on?'1':'0');stato();if(!on)p.classList.remove('on')};
 box.addEventListener('mousemove',function(e){if(!on)return;var tr=e.target.closest('tr[data-i]');if(!tr){p.classList.remove('on');return}
  var u=url(+tr.dataset.i);if(!u.src){p.classList.remove('on');return}
  var img=p.querySelector('img');if(img.dataset.src!==u.src){img.dataset.src=u.src;img.src=u.src}p.querySelector('div').textContent=u.testo||'';
  p.classList.add('on');var x=e.clientX+18,y=e.clientY-40,w=p.offsetWidth,h=p.offsetHeight;
  if(x+w>innerWidth-8)x=e.clientX-w-18;if(y+h>innerHeight-8)y=innerHeight-h-8;p.style.left=x+'px';p.style.top=Math.max(4,y)+'px'});
 box.addEventListener('mouseleave',function(){p.classList.remove('on')})}
"""


def _menu_utente():
    sw = ''.join(f'<button class="sw" data-t="{k}" title="{n}" aria-label="{n}" style="background:linear-gradient(135deg,{b} 50%,{c} 50%)"></button>'
                 for k, (n, b, c, _) in TEMI.items())
    return (
        '<div class="menu-u" id="menu-u"><div class="row"><span class="ms">account_circle</span><b>{{UTENTE}}</b></div>'
        '<table><tbody>'
        '<tr><td class="muted">Densità</td><td><div class="row"><button class="icon-btn" id="dens-m" title="Più compatto"><span class="ms">remove</span></button>'
        '<input type="range" min="1" max="10" step="1" id="dens-v" aria-label="Densità" style="flex:1 1 auto;accent-color:var(--p)">'
        '<button class="icon-btn" id="dens-p" title="Più spazio"><span class="ms">add</span></button></div><div class="small muted" id="dens-t"></div></td></tr>'
        f'<tr><td class="muted">Colori</td><td><div class="row wrap" style="gap:6px">{sw}</div><div class="small muted" id="tema-n"></div></td></tr>'
        '</tbody></table>'
        # collegamento rapido per chi aiuta dalla rete locale: la pagina di lavoro nel browser (ONNX)
        '<a class="mi" href="/goocr/claude/lavora/" style="background:color-mix(in srgb,var(--p) 12%,transparent);font-weight:600"><span class="ms">bolt</span>Lavora: trascrivi dal browser</a>'
        '<div class="small muted">Strumenti di eScriptorium</div>'
        '<a class="mi" href="/projects/"><span class="ms">folder</span>Progetti</a>'
        '<a class="mi" href="/models/"><span class="ms">neurology</span>Modelli</a>'
        '<a class="mi" href="/goocr/claude/"><span class="ms">swap_horiz</span>Scambio con Oracolo per documento</a>'
        '<a class="mi" href="/goocr/claude/tabella/"><span class="ms">table</span>Dati tabellari (CSV)</a>'
        '<a class="mi" href="/goocr/claude/impostazioni/"><span class="ms">tune</span>Impostazioni</a>'
        '<a class="mi" href="/profile/"><span class="ms">person</span>Profilo</a>'
        '<a class="mi" href="/logout/"><span class="ms">logout</span>Esci</a></div>')


def _dialog_logo():
    seg = ''.join(f'<button data-liv-btn="{k}">{n}</button>' for k, n in zip(LD.K, LD.NOMI))
    big = ''.join(f'<div class="lv lv-{k}">{s}</div>' for k, s in zip(LD.K, LD.BIG))
    leg = ''.join(f'<div class="lv lv-{k}"><div style="margin-bottom:4px"><b>{n}</b> · {html.escape(t)}</div><div class="legenda" style="overflow:auto">{l}</div></div>'
                  for k, n, t, l in zip(LD.K, LD.NOMI, LD.TESTI, LD.LEGENDA))
    th = ''.join(f'<button class="thumb" data-liv-btn="{k}">{s}{n}</button>' for k, n, s in zip(LD.K, LD.NOMI, LD.THUMB))
    return (
        '<div class="scrim" id="scrim" data-chiudi-logo></div><div class="dialog" id="dlg" role="dialog" aria-label="Il logo">'
        '<div class="row"><h2>Il logo di elParet</h2><span class="grow"></span><button class="icon-btn" data-chiudi-logo aria-label="Chiudi"><span class="ms">close</span></button></div>'
        '<div class="row wrap"><button class="icon-btn" id="liv-m" title="Meno dettaglio" style="border:1px solid var(--ol)"><span class="ms">remove</span></button>'
        f'<div class="seg">{seg}</div><button class="icon-btn" id="liv-p" title="Più dettaglio" style="border:1px solid var(--ol)"><span class="ms">add</span></button></div>'
        f'<div class="row wrap" style="align-items:flex-start"><div class="big">{big}</div><div style="flex:1 1 360px;min-width:0">{leg}'
        '<div class="small muted" style="margin-top:4px">Passa sopra una foglia o una riga: si evidenziano la persona, la sua foglia e il simbolo del suo luogo. '
        'Luogo non noto: d\'ufficio quello del padre.</div></div></div>'
        f'<div class="row wrap">{th}</div></div>')


LATERALE_CSS = r"""
.appbar{position:sticky;top:0;z-index:30}
/* schede della barra: partono dal bordo destro del menu (--sw) e arrivano al fondo della barra, come linguette del foglio */
.barra-sub{position:absolute;top:0;bottom:0;left:var(--sw,212px);display:flex;align-items:stretch;gap:4px;padding-top:6px;transition:left .15s}
.barra-sub .btn{display:flex;align-items:center;border:0;margin:0;height:100%;padding:0 16px;border-radius:10px 10px 0 0;background:var(--bg2);color:var(--bar);font:400 13px Roboto,system-ui,sans-serif;cursor:pointer;text-decoration:none;white-space:nowrap}
.barra-sub .btn.btn-f{background:var(--bg);font-weight:700;color:#5f6368!important}
.barra-sub .btn.btn-o{font-weight:400}   /* scheda selezionata: testo grigio sul fondo chiaro (.btn-f altrove è bianco) */
.barra-sub .btn.btn-o{background:var(--bg2)}
.barra-sub .ms{font-size:17px;margin-right:6px}
.shell{display:flex;flex:1 0 auto;min-height:calc(100vh - var(--barh))}
.side{position:sticky;top:var(--barh);height:calc(100vh - var(--barh) - 36px);width:212px;flex:0 0 212px;background:var(--surf);border-right:1px solid var(--ln);display:flex;flex-direction:column;padding:8px 8px 12px;gap:2px;overflow-y:auto;overflow-x:hidden;transition:width .15s,flex-basis .15s}
.side.c{width:60px;flex-basis:60px;padding:8px 6px 12px}
.side .sbtn{display:flex;align-items:center;gap:12px;border:0;background:none;color:var(--tx);padding:8px 10px;border-radius:12px;cursor:pointer;font:500 var(--fs) Roboto,system-ui,sans-serif;text-decoration:none;white-space:nowrap;width:100%;text-align:left}
.side .sbtn:hover{background:var(--hov)}
.side .sbtn.on{background:var(--sel);color:var(--tx);font-weight:700}
.side .sbtn .ms{font-size:22px;flex:0 0 22px}
.side .sbtn .sl{overflow:hidden;text-overflow:ellipsis}
.side.c .sbtn{justify-content:center;padding:9px 0}
.side.c .sbtn .sl{display:none}
.side{overflow:hidden}
.side .snav{flex:1 1 auto;min-height:0;overflow-y:auto;overflow-x:hidden;display:flex;flex-direction:column;gap:2px;scrollbar-width:thin}
.side .sfondo{margin-top:0;border-top:1px solid var(--ln);padding-top:6px;flex:0 0 auto;background:var(--surf)}
.side .sbadge{margin-left:auto;flex:0 1 auto;min-width:0;max-width:112px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11px}
.side .sbtn .sl{flex:1 1 auto;min-width:0}
.side.c .sbadge{display:none}
.side .stog{justify-content:flex-start}
/* menu a nodi: ogni voce è un punto su una linea verticale; la linea si spezza tra un gruppo e l'altro, come nel flowchart */
.side .rot{position:relative}
.side .rot::before{content:"";position:absolute;left:12px;top:18px;bottom:18px;width:2px;background:var(--gc,var(--ln))}
.side .rot .sbtn{position:relative;padding:1px 10px 1px 26px;line-height:1.35}
.side .rot .sbtn .ms{font-size:18px;flex-basis:18px}
.side .rot .sbtn::before{content:"";position:absolute;left:8px;top:50%;width:10px;height:10px;margin-top:-5px;border-radius:50%;background:var(--surf);border:2px solid var(--gc,var(--ln));box-sizing:border-box;z-index:1}
.side .rot .sbtn.on::before{background:var(--gc,var(--p));border-color:var(--gc,var(--p))}
.side .rot .sbtn.num::before{display:none}
/* menu compresso: solo icone, niente numeri né linea; il nome del prodotto sparisce e resta il logo */
.side.c .rot::before{display:none}
.side.c .sfondo .sbtn,.side.c .rot .sbtn{width:40px;height:40px;padding:0;margin:0 auto;justify-content:center;border-radius:12px}
.side.c .rot .sbtn .ms,.side.c .sfondo .sbtn .ms{flex-basis:auto;font-size:22px}
.side.c .rot{display:flex;flex-direction:column;align-items:center;gap:4px}
.side.c .sfondo{display:flex;flex-direction:column;align-items:center;gap:4px}
.side.c .sfondo .stog{justify-content:center}
.side.c .sbtn .n{display:none}
/* piè di barra (Impostazioni, Comprimi): stessa misura delle voci del menu, niente blocchi più alti */
.side .sfondo .sbtn{padding:1px 10px 1px 10px;font-size:calc(var(--fs) - .5px);line-height:1.35;gap:10px;border-radius:10px}
.side .sfondo .sbtn .ms{font-size:18px;flex-basis:18px}
.side .sfondo{padding-top:4px;gap:0}
.side.c .sfondo .sbtn{width:36px;height:34px;border-radius:10px}
/* telefoni: barra ridotta a icone, come da compressa; il contenuto usa tutta la larghezza */
@media (max-width:720px){
 .side,.side.c{width:52px;flex-basis:52px;padding:6px 4px 8px}
 .side .sbtn .sl,.side .rot .sbtn .sl,.side .sfondo .sbtn .sl{display:none}
 .side .rot::before{display:none}
 .side .rot .sbtn{width:40px;height:34px;padding:0;margin:0 auto;justify-content:center;border-radius:10px}
 .side .rot .sbtn::before{display:none}
 .side .rot{display:flex;flex-direction:column;align-items:center;gap:2px}
 .side .sfondo .sbtn{width:40px;height:34px;padding:0;margin:0 auto;justify-content:center}
 .side .sfondo{display:flex;flex-direction:column;align-items:center}
 .side .sbadge{display:none}
 .eltab{max-width:100%}
 .cr-tre{min-width:0}
}
.side.c .rot .sbtn::before{display:none}
html[style*="--sw: 60px"] .logo-btn .tl{display:none}
.side .rot .sbtn .n{position:absolute;left:3px;top:50%;margin-top:-9px;width:18px;height:18px;border-radius:50%;border:2px solid var(--gc,var(--ln));background:var(--surf);font-size:10px;line-height:14px;text-align:center;font-weight:700;color:var(--tx)}
.side .rot .sbtn.on .n{background:var(--gc,var(--p));color:#fff}
.side .tt{color:var(--gc,inherit);font-weight:700;opacity:1}
.side .tr{margin-bottom:6px}
.side .tt{font-size:11px;opacity:.6;padding:0 10px 4px 26px;text-transform:uppercase;letter-spacing:.04em;line-height:1.3}
.side.c .tt{display:none}
.side.c{padding:8px 4px 12px}
.side.c .tr{margin-bottom:12px}
.side.c .rot .sbtn{justify-content:flex-start;padding:9px 0 9px 26px}
.main.guscio-main{min-width:0;flex:1 1 auto}
@media (max-width:720px){.side,.side.c{width:60px;flex-basis:60px;padding:8px 4px 12px}.side .tt{display:none}.side .rot .sbtn{justify-content:flex-start;padding:9px 0 9px 26px}.side .rot .sbtn .sl{display:none}.side .sbtn .ms{flex:0 0 auto}}
"""


# gruppi del menu laterale: la linea di ogni gruppo si spezza, come nel flowchart
GRUPPI_MENU = [('Panoramica', ['flowchart']),
               ('Caricamento', ['scarico', 'carico', 'conv', 'class', 'documenti']),
               ('Elaborazione', ['rete', 'vett', 'pul', 'ctrl', 'tra', 'ind', 'scrit']),
               ('Addestramento', ['corr', 'camp', 'orac', 'addes', 'modelli']),
               ('Consultazione', ['arch', 'albero', 'interesse', 'stat', 'esporta']),
               ('Controllo', ['lavori', 'errori', 'manutenzione'])]
# colore di ogni macro-fase: lo stesso del flowchart
# numero di fase: lo stesso del flowchart, mostrato al posto del puntino
from .flowchart import FLUSSO, MENU_FASE  # noqa: E402
NUM_MENU = {MENU_FASE[f]: i + 1 for i, f in enumerate(FLUSSO)}
NUM_MENU['flowchart'] = 0          # il flusso è il punto 0
COLORE_MENU = {'Caricamento': '#2e6fbf', 'Elaborazione': '#e67e22',
               'Addestramento': '#8e44ad', 'Consultazione': '#27ae60'}


def _laterale(scheda):
    scheda = ALIAS_SCHEDA.get(scheda, scheda)
    per_chiave = {k: (k, n, u, i) for k, n, u, i in SCHEDE}
    gruppi = []
    for titolo, chiavi in GRUPPI_MENU:
        voci = ''.join(
            f'<a class="sbtn{" on" if k == scheda else ""}{" num" if k in NUM_MENU else ""}" href="{per_chiave[k][2]}" title="{per_chiave[k][1]}">'
            + (f'<span class="n">{NUM_MENU[k]}</span>' if k in NUM_MENU else '')
            + f'<span class="ms">{per_chiave[k][3]}</span><span class="sl">{per_chiave[k][1]}</span></a>'
            for k in chiavi if k in per_chiave)
        colore = COLORE_MENU.get(titolo, 'var(--mu)')
        gruppi.append(f'<div class="tr" style="--gc:{colore}"><div class="tt">{titolo}</div><div class="rot">{voci}</div></div>')
    voci = ''.join(gruppi)
    return (
        '<aside class="side" id="side" aria-label="Menu"><div class="snav">'
        f'{voci}</div>'
        '<div class="sfondo"><a class="sbtn" href="/goocr/claude/impostazioni/" title="Impostazioni">'
        '<span class="ms">settings</span><span class="sl">Impostazioni</span></a>'
        '<button class="sbtn stog" id="side-t" title="Comprimi o espandi il menu"><span class="ms">menu</span><span class="sl">Comprimi</span></button></div>'
        '</aside>'
        '<script>(function(){var s=document.getElementById("side");if(!s)return;'
        'try{if(localStorage.getItem("elp_side")==="1")s.classList.add("c")}catch(e){}'
        'function sw(){document.documentElement.style.setProperty("--sw",s.classList.contains("c")?"60px":"212px")}sw();'
        'document.getElementById("side-t").onclick=function(){var c=!s.classList.contains("c");s.classList.toggle("c",c);'
        'try{localStorage.setItem("elp_side",c?"1":"0")}catch(e){}sw()};})();</script>')


def _tabs(scheda):
    scheda = ALIAS_SCHEDA.get(scheda, scheda)
    return ''.join(f'<a class="tab{" on" if k == scheda else ""}" href="{u}" title="{n}"><span class="ms">{i}</span><span class="tl">{n}</span>'
                   + ('<span class="badge" id="badge-lavori"></span>' if k == 'lavori' else '') + '</a>'
                   for k, n, u, i in SCHEDE)


def _js(request):
    temi = '{' + ','.join(f'"{k}":["{n}","{b}","{c}","{v}"]' for k, (n, b, c, v) in TEMI.items()) + '}'
    return JS.replace('%TEMI%', temi).replace('%CSRF%', get_token(request))


def _scopa(css):
    """Regole del guscio limitate a #elp, per inserirle nelle pagine di eScriptorium senza toccarne lo stile."""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)

    def regole(txt):
        res = ''
        for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', txt):
            sels = []
            for s in m.group(1).split(','):
                s = s.strip()
                if not s or s in ('*', 'body') or s.startswith(('.main', '.legacy')):
                    continue
                app = s == '.app' or s.startswith(('.app ', '.app[', '.app.', '.app:'))
                sels.append('#elp' + s[4:] if app else '#elp ' + s)
            if sels:
                res += ','.join(sels) + '{' + m.group(2) + '}'
        return res
    out, pos = [], 0
    for m in re.finditer(r'@media[^{]+\{((?:[^{}]*\{[^{}]*\})*)\s*\}', css):
        out.append(regole(css[pos:m.start()]))
        out.append(m.group(0).split('{', 1)[0] + '{' + regole(m.group(1)) + '}')
        pos = m.end()
    out.append(regole(css[pos:]))
    return ''.join(out)


BARRA_CSS = None


def barra(request, scheda=''):
    """Barra di elParet (menu, utente, logo, orologio) da mettere in cima alle pagine di eScriptorium."""
    global BARRA_CSS
    if BARRA_CSS is None:
        BARRA_CSS = _scopa(CSS) + (
            '#elp.elp-barra{min-height:0;display:block;background:none;position:sticky;top:0;z-index:1030;font-size:var(--fs);line-height:1.3}'
            '#elp .row{margin:0;flex-wrap:nowrap}#elp .row.wrap{flex-wrap:wrap}#elp button{line-height:normal}'
            '#elp .badge{line-height:1.4}#elp h2{color:var(--tx)}'
            '#elp .foot{position:fixed;right:0;left:auto;bottom:0;z-index:1030;border:1px solid var(--ln);border-radius:8px 0 0 0}#elp.elp-barra{padding-bottom:0}'
            '#elp .foot>span:first-child,#elp .foot>.grow{display:none}'
            'nav.navbar{display:none!important}'
            # pagine di eScriptorium (editor compreso) negli stessi colori di elParet, senza toccarne il codice
            'body{font-family:Roboto,system-ui,-apple-system,"Segoe UI",sans-serif!important;background:var(--bg)!important;color:var(--tx)}'
            'body a:not(.btn){color:var(--p)}.text-primary,.text-info{color:var(--p)!important}'
            '.btn-primary,.btn-info,.btn-success,.btn-secondary,.btn-dark,.btn-danger,.btn-warning{background:var(--p)!important;border-color:var(--p)!important;color:var(--onp)!important;box-shadow:none!important}'
            '.btn-primary:hover,.btn-info:hover,.btn-success:hover,.btn-secondary:hover,.btn-dark:hover,.btn-warning:hover{filter:brightness(1.15)}'
            '.btn-primary.active,.btn-info.active,.btn-success.active,.btn-secondary.active,.btn-warning.active,.btn-dark.active{background:var(--bar)!important;border-color:var(--bar)!important}'
            '.btn-outline-primary,.btn-outline-info,.btn-outline-secondary,.btn-outline-success,.btn-outline-dark,.btn-light{color:var(--p)!important;border-color:var(--ol)!important;background:var(--surf)!important}'
            '.btn-outline-primary.active,.btn-outline-info.active,.btn-outline-secondary.active,.btn-outline-success.active,.btn-outline-dark.active{background:var(--pc)!important;color:var(--onpc)!important}'
            '.badge-primary,.badge-info,.badge-success,.badge-secondary,.badge-warning{background:var(--p)!important;color:var(--onp)!important}'
            '.bg-primary,.bg-info,.bg-dark{background:var(--bar)!important}'
            '.nav-tabs{border-bottom:1px solid var(--ln)}.nav-tabs .nav-link{color:var(--p)}'
            '.nav-tabs .nav-link.active{color:var(--tx);background:var(--surf);border-color:var(--ln) var(--ln) var(--surf)}'
            '.card,.list-group-item,.modal-content,.dropdown-menu{background:var(--surf);color:var(--tx);border-color:var(--ln)}'
            '.table thead th{background:var(--bar);color:var(--bartx);border-color:var(--bar)}'
            '.form-control,.custom-select{border-color:var(--ol)}'
            '.alert-warning,.alert-info{background:var(--bg2);color:var(--tx);border-color:var(--ln)}')
    nav = ''.join(f'<span class="lv lv-{k}" style="line-height:0">{s}</span>' for k, s in zip(LD.K, LD.NAV))
    utente = html.escape(getattr(request.user, 'username', ''))
    return (
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;500;700&display=swap">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@20..48,400,0..1,0&display=block">'
        f'<style>{BARRA_CSS}</style><div class="app elp-barra" id="elp" data-liv="g">'
        f'<header class="appbar"><span class="logo-btn"><button id="logo-btn" title="Il logo spiegato">{nav}</button><a class="tl" href="/" title="Archivio">elParet</a></span>'
        f'<nav class="tabs">{_tabs(scheda)}</nav><div class="grow"></div>'
        f'<button class="ubtn" id="calc-pausa" title="Sospendi o riprendi segmentazione e trascrizione" style="width:auto;padding:0 10px;font:500 12px Roboto,system-ui,sans-serif">Sospendi calcoli</button><script>(function(){{var b=document.getElementById("calc-pausa");if(!b)return;var pausa=null;function vedi(){{fetch("/goocr/claude/segmentazioni.json",{{credentials:"same-origin"}}).then(function(r){{return r.json()}}).then(function(d){{pausa=d.pausa;b.textContent=pausa?"Riprendi calcoli":"Sospendi calcoli";b.style.background=pausa?"#c62828":""}})}}b.addEventListener("click",function(){{var vuole=!pausa;fetch("/goocr/claude/segmentazioni.json",{{method:"POST",credentials:"same-origin",headers:{{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()}},body:JSON.stringify({{pausa:vuole}})}}).then(function(r){{return r.json()}}).then(function(d){{pausa=d.pausa;b.textContent=pausa?"Riprendi calcoli":"Sospendi calcoli";b.style.background=pausa?"#c62828":"";if(d.messaggio)b.title=d.messaggio}})}});vedi();}})();</script><button class="ubtn" id="ubtn" title="{utente} · aspetto"><span class="ms">account_circle</span></button></header>'
        + _menu_utente().replace('{{UTENTE}}', utente)
        + '<footer class="foot"><span></span><span class="grow"></span><span id="orologio"></span></footer>'
        + _dialog_logo() + f'</div><script>{_js(request)}</script>').encode('utf-8')


def guscio(request, titolo, scheda, corpo, script='', legacy=False, barra=''):
    """Pagina completa di elParet. Nella barra in alto: il sotto-menù della fase (Registro e pagine operative)."""
    if not barra:
        from .fase import sottomenu
        barra = sottomenu(request.path)
    tabs = _tabs(scheda)
    nav = ''.join(f'<span class="lv lv-{k}" style="line-height:0">{s}</span>' for k, s in zip(LD.K, LD.NAV))
    js = _js(request)
    utente = html.escape(getattr(request.user, 'username', ''))
    return HttpResponse(
        '<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>elParet - {html.escape(titolo)}</title>'
        f'<link rel="icon" type="image/svg+xml" href="{LD.MARCA}">'
        f'<link rel="icon" type="image/png" sizes="32x32" href="{LD.FAV32}"><link rel="apple-touch-icon" sizes="180x180" href="{LD.FAV180}">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;500;700&display=swap">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@20..48,400,0..1,0&display=block">'
        f'<style>{CSS}{LATERALE_CSS}</style></head><body data-elparet-guscio="1"><div class="app" id="elp" data-liv="g">'
        f'<header class="appbar"><span class="logo-btn"><button id="logo-btn" title="Il logo spiegato">{nav}</button><a class="tl" href="/" title="Archivio">elParet</a></span>'
        + (f'<div class="barra-sub">{barra}</div>' if barra else '') +
        f'<div class="grow"></div>'
        f'<button class="ubtn" id="calc-pausa" title="Sospendi o riprendi segmentazione e trascrizione" style="width:auto;padding:0 10px;font:500 12px Roboto,system-ui,sans-serif">Sospendi calcoli</button><script>(function(){{var b=document.getElementById("calc-pausa");if(!b)return;var pausa=null;function vedi(){{fetch("/goocr/claude/segmentazioni.json",{{credentials:"same-origin"}}).then(function(r){{return r.json()}}).then(function(d){{pausa=d.pausa;b.textContent=pausa?"Riprendi calcoli":"Sospendi calcoli";b.style.background=pausa?"#c62828":""}})}}b.addEventListener("click",function(){{var vuole=!pausa;fetch("/goocr/claude/segmentazioni.json",{{method:"POST",credentials:"same-origin",headers:{{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()}},body:JSON.stringify({{pausa:vuole}})}}).then(function(r){{return r.json()}}).then(function(d){{pausa=d.pausa;b.textContent=pausa?"Riprendi calcoli":"Sospendi calcoli";b.style.background=pausa?"#c62828":"";if(d.messaggio)b.title=d.messaggio}})}});vedi();}})();</script><button class="ubtn" id="ubtn" title="{utente} · aspetto"><span class="ms">account_circle</span></button></header>'
        + _menu_utente().replace('{{UTENTE}}', utente) +
        '<div class="shell">' + _laterale(scheda) +
        f'<main class="main guscio-main{" legacy" if legacy else ""}">{corpo}</main></div>'
        '<footer class="foot"><span>elParet · basato su eScriptorium (EPHE/PSL, licenza MIT)</span><span class="grow"></span><span id="foot-lavori" style="font-weight:600;color:var(--tx)"></span><span id="orologio" style="margin-left:14px"></span></footer>'
        + _dialog_logo() + f'</div><script>{js}</script>' + (f'<script>{script}</script>' if script else '') + '</body></html>')


_RX_TIT = re.compile(r'<title>(.*?)</title>', re.S)
_RX_STILE = re.compile(r'<style>.*?</style>', re.S)


def avvolgi(request, contenuto):
    """Mette nel guscio le pagine vecchie di elParet (campagne, addestramento, scambio, CSV)."""
    testo = contenuto.decode('utf-8')
    m = _RX_TIT.search(testo)
    titolo = html.unescape(m.group(1)) if m else 'elParet'
    corpo = _RX_STILE.sub('', _RX_TIT.sub('', testo, count=1), count=1)
    corpo = corpo.replace('<!doctype html>', '').replace('<meta charset=utf-8>', '')
    p = request.path
    scheda = 'addestra' if '/addestra' in p else 'campagne' if p.startswith('/goocr/claude/') else ''
    return guscio(request, titolo, scheda, corpo, legacy=True).content


def tabella(cols, dati, ordina=None, dir=1, **opzioni):
    """Tabella ElTab dal server: cols = [{'k','n','cls'}], dati = lista di dizionari. Si costruisce nel browser (vedi elTabDaAttributo).
    Colonna con 'h': True: la cella mostra dati[i][k + '_h'] come HTML (già protetto con html.escape dal chiamante); ordinamento e
    filtri usano dati[i][k] (testo semplice). opzioni: altre opzioni di ElTab serializzabili (es. gruppi)."""
    import json
    cfg = {'cols': cols, 'dati': dati, 'ordina': ordina or cols[0]['k'], 'dir': dir, **opzioni}
    attr = html.escape(json.dumps(cfg, ensure_ascii=False), quote=True)
    return f'<div class="card flat" style="overflow-x:auto" data-eltab-json="{attr}"></div>'
