"""elParet: elenco delle persone dell'albero e scheda persona (dati modificabili, familiari navigabili, evidenze con i ritagli
degli atti, indizi, ipotesi, nomi alternativi, link al profilo MyHeritage). I dati arrivano da api_albero; le scritture passano
dalle stesse API usate dagli agenti (POST JSON con il token CSRF)."""
import html
import re

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404

from .api_albero import data_it, gg, scheda
from .models import PersonaAlbero
from .ui import guscio, tabella

COLORI = {'sm': '#f26b21', 'fs': '#87b940', 'geni': '#1b9bd7'}
NOMI_ETICHETTA = {'atto': 'atto', 'sm': 'MyHeritage', 'fs': 'FamilySearch', 'geni': 'Geni', 'rec': 'record', 'src': 'fonte',
                  'disc': 'Photo Discovery'}
CSS = """<style>
.sp{padding:8px 12px;display:flex;flex-direction:column;gap:8px}.sp h1{font-size:20px;margin:0}.sp h2{font-size:15px;margin:0 0 4px}
.sp .riga{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.sp .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:4px 12px}
.sp label{display:flex;flex-direction:column;font-size:var(--fs2);color:var(--mu)}.sp input,.sp select,.sp textarea{font:inherit;color:var(--tx);background:var(--surf);border:1px solid var(--ln);border-radius:4px;padding:2px 6px}
.sp textarea{width:100%;box-sizing:border-box;min-height:70px}.sp .et{display:inline-block;border-radius:8px;padding:0 6px;font-size:var(--fs2);border:1px solid var(--ln);white-space:nowrap}
.sp .cert{font-size:var(--fs2);color:var(--mu);border:1px dashed var(--ol);border-radius:8px;padding:0 5px}.sp .fam a{text-decoration:none}
.sp .fam{display:grid;grid-template-columns:max-content 1fr;gap:2px 14px}.sp .fam>.k{color:var(--mu);font-size:var(--fs2);padding-top:2px}.sp img.rit{max-width:520px;max-height:220px;background:#fff;border:1px solid var(--ln);cursor:zoom-in}
.sp .msg{font-size:var(--fs2)}.sp .vuoto{color:var(--mu);font-style:italic}
</style>"""


def _link(p):
    if not p:
        return '<span class="vuoto">non noto</span>'
    anni = ' – '.join(x for x in (p.get('nascita', ''), p.get('morte', '')) if x)
    return (f'<a href="/goocr/claude/persona/{p["id"]}/">{html.escape(p["nome"])}</a>'
            + (f' <span class="small muted">{html.escape(anni)}</span>' if anni else ''))


def _cert(c):
    return f' <span class="cert" title="certezza del legame">{html.escape(c)}</span>' if c else ''


def _etichetta(e):
    c = COLORI.get(e)
    stile = f'background:{c};color:#fff;border-color:{c}' if c else ''
    return f'<span class="et" style="{stile}">{html.escape(NOMI_ETICHETTA.get(e, e or ""))}</span>'


@login_required
def persone_pagina(request):
    """Tutte le persone dell'albero, in una tabella con filtri: chi ha atti, chi no, chi viene da MyHeritage o da elParet."""
    q = (PersonaAlbero.objects.annotate(
        n_atti=Count('evidenze', filter=Q(evidenze__tipo='atto', evidenze__annullata=False), distinct=True),
        n_ind=Count('evidenze', filter=Q(evidenze__tipo='indizio', evidenze__annullata=False), distinct=True))
        .order_by('cognome', 'nascita_anno', 'nomi'))
    from .models import Famiglia
    coniuge = {}
    for f in Famiglia.objects.filter(Q(partner1__cognome='', partner1__nomi='') | Q(partner2__cognome='', partner2__nomi='')).select_related('partner1', 'partner2'):
        for x, y in ((f.partner1, f.partner2), (f.partner2, f.partner1)):
            if x and not (x.cognome or x.nomi) and y:
                coniuge[x.pk] = f'{y.cognome} {y.nomi}'.strip()
    dati = []
    for a in q:
        nome = f'{a.cognome} {a.nomi}'.strip() or (f'Senza nome, coniuge di {coniuge[a.pk]}' if a.pk in coniuge else 'Senza nome')
        dati.append({'id': a.pk, 'nome': nome, 'nome_h': f'<a href="/goocr/claude/persona/{a.pk}/">{html.escape(nome)}</a>',
                     'sesso': a.sesso, 'nascita': gg(a.nascita_data, a.nascita_anno, a.nascita), 'n_anno': a.nascita_anno or '',
                     'luogo': a.nascita_luogo.split(',')[0], 'morte': gg(a.morte_data, a.morte_anno, a.morte),
                     'atti': a.n_atti, 'indizi': a.n_ind, 'soprannome': a.soprannome,
                     'vivente': 'sì' if a.vivente else '', 'mh': a.mh_id, 'origine': a.origine})
    tab = tabella([{'k': 'nome', 'n': 'Persona', 'h': True}, {'k': 'sesso', 'n': 'S'}, {'k': 'nascita', 'n': 'Nascita'},
                   {'k': 'n_anno', 'n': 'Anno', 'cls': 'num'}, {'k': 'luogo', 'n': 'Luogo di nascita'}, {'k': 'morte', 'n': 'Morte'},
                   {'k': 'soprannome', 'n': 'Detto'}, {'k': 'atti', 'n': 'Atti', 'cls': 'num'}, {'k': 'indizi', 'n': 'Indizi', 'cls': 'num'},
                   {'k': 'vivente', 'n': 'Vivente'}, {'k': 'mh', 'n': 'MyHeritage'}, {'k': 'origine', 'n': 'Origine'}],
                  dati, ordina='nome')
    corpo = (CSS + '<div class="sp"><div class="riga"><h1>Persone dell\'albero</h1>'
             f'<span class="small muted">{len(dati)} persone · «Atti» = evidenze dall\'archivio; 0 = non ancora appoggiata a un documento</span>'
             '<a class="btn btn-o" href="/goocr/claude/persona/nuova/"><span class="ms">person_add</span>Nuova persona</a></div>'
             + tab + '</div>')
    return guscio(request, 'Persone dell\'albero', 'albero', corpo)


def _form_dati(d):
    def campo(k, n, v, size=''):
        return f'<label>{n}<input data-k="{k}" value="{html.escape(str(v or ""))}"{size}></label>'
    sesso = ''.join(f'<option value="{v}"{" selected" if d.get("sesso", "") == v else ""}>{n}</option>'
                    for v, n in (('', '?'), ('M', 'M'), ('F', 'F')))
    viv = d.get('vivente')
    vivente = ''.join(f'<option value="{v}"{" selected" if str(viv).lower() == v else ""}>{n}</option>'
                      for v, n in (('none', 'non so'), ('true', 'sì'), ('false', 'no')))
    nasc, morte = d.get('nascita') or {}, d.get('morte') or {}

    def data_campo(x):
        t = x.get('testo') or ''
        return data_it(t) if t and (re.fullmatch(r'[0-9A-Za-z ]+', t)) else (t or x.get('data'))
    return (
        '<div class="grid">'
        + campo('cognome', 'Cognome', d.get('cognome')) + campo('nomi', 'Nomi', d.get('nomi'))
        + f'<label>Sesso<select data-k="sesso">{sesso}</select></label>'
        + campo('soprannome', 'Detto (soprannome)', d.get('soprannome'))
        + campo('nascita', 'Nascita: data GG/MM/AAAA o testo dell\'atto', data_campo(nasc))
        + campo('nascita_luogo', 'Luogo di nascita', nasc.get('luogo'))
        + campo('morte', 'Morte: data GG/MM/AAAA o testo dell\'atto', data_campo(morte))
        + campo('morte_luogo', 'Luogo di morte', morte.get('luogo'))
        + campo('professione', 'Professione', d.get('professione')) + campo('domicilio', 'Contrada / domicilio', d.get('domicilio'))
        + campo('mh_id', 'Profilo MyHeritage (id)', d.get('mh_id'))
        + f'<label>Vivente<select data-k="vivente">{vivente}</select></label></div>'
        f'<label style="margin-top:4px">Note<textarea data-k="note">{html.escape(d.get("note") or "")}</textarea></label>')


def _famiglia_html(d):
    righe = []
    for g in d.get('genitori', []):
        righe.append(f'<div class="k">Padre</div><div>{_link(g.get("padre"))}{_cert(g.get("certezza"))}</div>')
        righe.append(f'<div class="k">Madre</div><div>{_link(g.get("madre"))}</div>')
        if g.get('fratelli'):
            righe.append('<div class="k">Fratelli e sorelle</div><div>' + '<br>'.join(_link(f) for f in g['fratelli']) + '</div>')
    if not d.get('genitori'):
        righe.append('<div class="k">Genitori</div><div><span class="vuoto">non collegati</span></div>')
    for f in d.get('famiglie', []):
        matr = ' · '.join(x for x in (f.get('matrimonio', ''), f.get('matrimonio_luogo', '').split(',')[0]) if x)
        righe.append(f'<div class="k">Coniuge</div><div>{_link(f.get("coniuge"))}{_cert(f.get("certezza"))}'
                     + (f' <span class="small muted">matrimonio {html.escape(matr)}</span>' if matr else '')
                     + f' <span class="small muted">· famiglia {f["famiglia_id"]}</span></div>')
        if f.get('figli'):
            righe.append('<div class="k">Figli</div><div>' + '<br>'.join(_link(x) + _cert(x.get('certezza')) for x in f['figli']) + '</div>')
    return '<div class="fam">' + ''.join(righe) + '</div>'


def _evidenze_tab(lista):
    dati = []
    for e in lista:
        rit = e.get('ritaglio')
        dati.append({
            'id': e['id'], 'evento': e.get('evento', ''), 'evento_h': f'<a href="/archivio/evento/{e.get("evento_id")}/">{html.escape(e.get("evento", ""))}</a>' if e.get('evento_id') else '',
            'comune': e.get('comune', ''), 'registro': e.get('registro', ''),
            'pag': e.get('pagina', ''), 'atto': e.get('n_atto', ''), 'ruolo': e.get('ruolo', ''), 'come': e.get('come_scritto', ''),
            'certezza': e.get('certezza', ''), 'nota': e.get('nota', ''), 'stato': 'annullata' if e.get('annullata') else '',
            'img': rit or '', 'img_h': (f'<a href="{html.escape(rit)}?w=1600" target="_blank"><img class="rit" loading="lazy" src="{html.escape(rit)}?w=700"></a>' if rit else ''),
            'az': '', 'az_h': (f'<button class="btn btn-o btn-s" data-annulla="{e["id"]}" title="Annulla l\'evidenza: resta la traccia">annulla</button>'
                               if not e.get('annullata') else ''),
        })
    return tabella([{'k': 'evento', 'n': 'Evento', 'h': True}, {'k': 'comune', 'n': 'Comune'}, {'k': 'ruolo', 'n': 'Ruolo'},
                    {'k': 'come', 'n': 'Come è scritto', 'cls': 'wr'}, {'k': 'certezza', 'n': 'Certezza'},
                    {'k': 'img', 'n': 'Ritaglio dell\'atto', 'h': True}, {'k': 'registro', 'n': 'Registro', 'cls': 'muted wr'},
                    {'k': 'pag', 'n': 'Pag.', 'cls': 'num'}, {'k': 'atto', 'n': 'N.', 'cls': 'num'}, {'k': 'nota', 'n': 'Nota', 'cls': 'wr'},
                    {'k': 'stato', 'n': 'Stato'}, {'k': 'az', 'n': '', 'h': True}], dati, ordina='evento')


def _indizi_tab(lista):
    dati = []
    for e in lista:
        u = e.get('url', '')
        dati.append({'id': e['id'], 'et': NOMI_ETICHETTA.get(e.get('etichetta'), e.get('etichetta', '')), 'et_h': _etichetta(e.get('etichetta')),
                     'titolo': e.get('titolo', ''), 'titolo_h': (f'<a href="{html.escape(u)}" target="_blank">{html.escape(e.get("titolo") or u)}</a>' if u else html.escape(e.get('titolo', ''))),
                     'testo': e.get('testo', ''), 'certezza': e.get('certezza', ''), 'nota': e.get('nota', ''),
                     'stato': 'annullata' if e.get('annullata') else ''})
    return tabella([{'k': 'et', 'n': 'Tipo', 'h': True}, {'k': 'titolo', 'n': 'Fonte', 'h': True}, {'k': 'testo', 'n': 'Testo', 'cls': 'wr'},
                    {'k': 'certezza', 'n': 'Certezza'}, {'k': 'nota', 'n': 'Nota', 'cls': 'wr'}, {'k': 'stato', 'n': 'Stato'}], dati, ordina='et')


SCRIPT = r"""
(function(){
 var ID=document.getElementById('sp').dataset.id, msg=document.getElementById('sp-msg');
 function post(url,corpo){return fetch(url,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},body:JSON.stringify(corpo)})
   .then(function(r){return r.json().then(function(d){if(!r.ok)throw new Error(d.errore||r.status);return d})})}
 function dice(t,err){msg.textContent=t;msg.style.color=err?'#c62828':''}
 document.getElementById('sp-salva').addEventListener('click',function(){
   var d={};if(ID!=='nuova')d.id=+ID;
   document.querySelectorAll('#sp-dati [data-k]').forEach(function(i){var v=i.value;if(i.dataset.k==='vivente')v=v==='none'?null:v==='true';d[i.dataset.k]=v});
   post('/goocr/claude/api/persone',d).then(function(x){dice('Salvato.');if(ID==='nuova')location.href=x.pagina;else location.reload()}).catch(function(e){dice('Errore: '+e.message,1)})});
 var ev=document.getElementById('sp-ev');if(ev)ev.addEventListener('click',function(){
   var c={};document.querySelectorAll('#sp-nuova-ev [data-k]').forEach(function(i){if(i.value)c[i.dataset.k]=i.value});
   if(c.evento_id)c.evento_id=+c.evento_id;
   post('/goocr/claude/api/persone/'+ID+'/evidenze',c).then(function(x){dice(x.nuova?'Evidenza aggiunta.':'Era già registrata.');location.reload()}).catch(function(e){dice('Errore: '+e.message,1)})});
 var nm=document.getElementById('sp-nome');if(nm)nm.addEventListener('click',function(){
   var c={};document.querySelectorAll('#sp-nuovo-nome [data-k]').forEach(function(i){if(i.value)c[i.dataset.k]=i.value});
   post('/goocr/claude/api/persone/'+ID+'/nomi',c).then(function(){location.reload()}).catch(function(e){dice('Errore: '+e.message,1)})});
 document.addEventListener('click',function(e){var b=e.target.closest('[data-annulla]');if(!b)return;
   var nota=prompt('Perché annulli questa evidenza? (resta la traccia)');if(nota===null)return;
   post('/goocr/claude/api/persone/'+ID+'/evidenze',{id:+b.dataset.annulla,annullata:true,nota:nota}).then(function(){location.reload()}).catch(function(e){dice('Errore: '+e.message,1)})});
})();
"""


@login_required
def persona_pagina(request, pk=None):
    if pk is None:
        d = {'id': 'nuova', 'nomi_alternativi': [], 'genitori': [], 'famiglie': [], 'evidenze_atti': [], 'indizi': [], 'ipotesi': []}
        titolo = 'Nuova persona'
    else:
        a = PersonaAlbero.objects.filter(pk=pk).first()
        if a is None:
            raise Http404
        d = scheda(a)
        titolo = f'{a.nomi} {a.cognome}'.strip() or '(senza nome)'
    nasc, morte = (d.get('nascita') or {}), (d.get('morte') or {})
    anni = ' – '.join(x for x in (nasc.get('data', ''), morte.get('data', '')) if x)
    mh = (f'<a class="btn btn-o btn-s" href="{html.escape(d["myheritage"])}" target="_blank"><span class="ms">open_in_new</span>Profilo MyHeritage {html.escape(d["mh_id"])}</a>'
          if d.get('myheritage') else '')
    nomi_alt = ', '.join(f'{html.escape(n.get("nomi", ""))} {html.escape(n.get("cognome", ""))}'
                         f' <span class="small muted">({html.escape(n.get("tipo", ""))})</span>' for n in d.get('nomi_alternativi', []))
    ipotesi = ''.join(f'<li><b>{html.escape(i["stato"])}</b> · {html.escape(i["testo"])}'
                      + (f' <span class="small muted">— {html.escape(i["motivo"])}</span>' if i.get('motivo') else '')
                      + ''.join(f'<br><span class="small muted">{t}: {html.escape(i[k])}</span>' for k, t in (('contro', 'Cosa non torna'), ('decide', 'Documento che decide'), ('forza', 'Forza')) if i.get(k)) + '</li>'
                      for i in d.get('ipotesi', []))
    atti, indizi = d.get('evidenze_atti', []), [e for e in d.get('indizi', []) if e.get('etichetta') != 'disc']
    nascosti = len(d.get('indizi', [])) - len(indizi)
    certezze = '<option value="">certezza…</option>' + ''.join(f'<option>{c}</option>' for c in ('documentato', 'dedotto', 'ipotesi'))
    nuova = pk is None
    corpo = (
        CSS + f'<div class="sp" id="sp" data-id="{d["id"]}">'
        f'<div class="riga"><h1>{html.escape(titolo)}</h1><span class="muted">{html.escape(anni)}</span>'
        + (f'<span class="small muted">detto {html.escape(d["soprannome"])}</span>' if d.get('soprannome') else '')
        + mh + '<a class="btn btn-o btn-s" href="/goocr/claude/persone/">tutte le persone</a>'
        + ('' if nuova else f'<span class="small muted">id {d["id"]} · origine {html.escape(d.get("origine", ""))}</span>') + '</div>'
        '<section class="card" id="sp-dati"><h2>Dati</h2>' + _form_dati(d)
        + '<div class="riga" style="margin-top:6px"><button id="sp-salva" class="btn btn-f"><span class="ms">save</span>Salva</button>'
          '<span class="msg" id="sp-msg"></span></div></section>'
        + ('' if nuova else
           '<section class="card"><h2>Famiglia</h2>' + _famiglia_html(d) + '</section>'
           f'<section class="card"><h2>Atti ({len(atti)})</h2>'
           + (_evidenze_tab(atti) if atti else '<p class="vuoto">Nessun atto collegato: la persona non è ancora appoggiata a un documento.</p>')
           + '<div class="riga" id="sp-nuova-ev" style="margin-top:6px"><b class="small">Aggiungi un atto:</b>'
             '<input data-k="evento_id" placeholder="id evento" size="8"><input data-k="ruolo" placeholder="ruolo (soggetto, padre, madre…)" size="22">'
             f'<select data-k="certezza">{certezze}</select><input data-k="nota" placeholder="nota" size="40">'
             '<button id="sp-ev" class="btn btn-o btn-s"><span class="ms">add_link</span>Collega</button></div></section>'
           f'<section class="card"><h2>Indizi ({len(indizi)})</h2>'
           + (_indizi_tab(indizi) if indizi else '<p class="vuoto">Nessun indizio.</p>')
           + (f'<p class="small muted">{nascosti} da Photo Discovery non mostrati.</p>' if nascosti else '') + '</section>'
           '<section class="card"><h2>Nomi alternativi</h2>' + (f'<p>{nomi_alt}</p>' if nomi_alt else '<p class="vuoto">Nessuno.</p>')
           + '<div class="riga" id="sp-nuovo-nome"><input data-k="nomi" placeholder="nomi" size="16"><input data-k="cognome" placeholder="cognome come scritto" size="18">'
             '<select data-k="tipo"><option>atto</option><option>sposata</option><option>soprannome</option><option>altro</option></select>'
             '<input data-k="evento_id" placeholder="id evento (facoltativo)" size="14"><button id="sp-nome" class="btn btn-o btn-s">Aggiungi</button></div></section>'
           '<section class="card"><h2>Ipotesi</h2>' + (f'<ul>{ipotesi}</ul>' if ipotesi else '<p class="vuoto">Nessuna.</p>') + '</section>')
        + '</div>')
    return guscio(request, titolo, 'albero', corpo, SCRIPT)
