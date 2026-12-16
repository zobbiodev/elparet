"""elParet: pagine di richieste (con storico e messaggi) e coda di lavoro dell'agente del browser. I cambi di stato che
spettano a Bruno (inviata, risposta, chiusa) si fanno da qui."""
import html

from django.contrib.auth.decorators import login_required
from django.http import Http404

from .api_contatti import richiesta_json
from .models import STATI_RICHIESTA, LavoroMH, Richiesta
from .ui import guscio, tabella

CSS = """<style>.rq{padding:8px 12px;display:flex;flex-direction:column;gap:8px}.rq h1{font-size:20px;margin:0}.rq h2{font-size:15px;margin:0 0 4px}
.rq .grid{display:grid;grid-template-columns:max-content 1fr;gap:3px 14px}.rq .k{color:var(--mu);font-size:var(--fs2)}
.rq .st{display:inline-block;border:1px solid var(--ol);border-radius:8px;padding:0 6px;font-size:var(--fs2)}
.rq textarea,.rq input,.rq select{font:inherit;color:var(--tx);background:var(--surf);border:1px solid var(--ln);border-radius:4px;padding:2px 6px}
.rq textarea{width:100%;box-sizing:border-box;min-height:60px}.rq .msg{font-size:var(--fs2)}.rq pre{white-space:pre-wrap;margin:0;font:inherit}</style>"""


def _esc(x):
    return html.escape(str(x or ''))


@login_required
def richieste_pagina(request):
    dati = []
    for r in Richiesta.objects.select_related('contatto', 'persona').order_by('-aggiornato'):
        p = r.persona
        dati.append({'id': r.pk, 'chiave': r.chiave, 'chiave_h': f'<a href="/goocr/claude/richiesta/{r.pk}/">{_esc(r.chiave)}</a>',
                     'stato': r.stato, 'oggetto': r.oggetto, 'perche': r.perche,
                     'persona': f'{p.nomi} {p.cognome}' if p else '',
                     'persona_h': f'<a href="/goocr/claude/persona/{p.pk}/">{_esc(p.nomi)} {_esc(p.cognome)}</a>' if p else '',
                     'contatto': r.contatto.nome if r.contatto_id else '',
                     'verificato': ('sì' if r.contatto.verificato else 'no') if r.contatto_id else '',
                     'proposta_da': r.proposta_da, 'aggiornata': r.aggiornato.strftime('%d/%m/%Y')})
    tab = tabella([{'k': 'chiave', 'n': 'Richiesta', 'h': True}, {'k': 'stato', 'n': 'Stato'}, {'k': 'contatto', 'n': 'A chi', 'cls': 'wr'},
                   {'k': 'verificato', 'n': 'Indirizzo verificato'}, {'k': 'oggetto', 'n': 'Documento', 'cls': 'wr'},
                   {'k': 'perche', 'n': 'Perché', 'cls': 'wr'}, {'k': 'persona', 'n': 'Persona', 'h': True},
                   {'k': 'proposta_da', 'n': 'Proposta da'}, {'k': 'aggiornata', 'n': 'Aggiornata'}], dati, ordina='aggiornata', dir=-1)
    corpo = (CSS + '<div class="rq"><div><h1>Richieste a persone ed enti</h1><p class="small muted">Stati: proposta (Ricercatore) → '
             'in preparazione (Claude della chat) → da inviare (tocca a Bruno) → inviata → risposta → chiusa, oppure sospesa. '
             'Nessun agente invia niente. <a href="/goocr/claude/lavori/">Coda dell\'agente del browser</a></p></div>' + tab + '</div>')
    return guscio(request, 'Richieste', 'albero', corpo)


SCRIPT = r"""
(function(){var box=document.getElementById('rq'),ID=box.dataset.id,msg=document.getElementById('rq-msg');
function post(u,c){return fetch(u,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf(),'X-Elparet-Pagina':'1'},body:JSON.stringify(c)}).then(function(r){return r.json().then(function(d){if(!r.ok)throw new Error(d.errore||r.status);return d})})}
function ok(){location.reload()}function err(e){msg.textContent='Errore: '+e.message;msg.style.color='#c62828'}
document.getElementById('rq-stato').addEventListener('click',function(){var c={autore:box.dataset.utente,stato:document.getElementById('rq-nuovo').value,nota:document.getElementById('rq-nota').value};
 var ev=document.getElementById('rq-ev').value.trim();if(ev){c.evidenza={evento_id:+ev,ruolo:document.getElementById('rq-ruolo').value||'soggetto',certezza:'documentato'}}
 post('/goocr/claude/api/richieste/'+ID,c).then(ok).catch(err)});
document.getElementById('rq-mess').addEventListener('click',function(){var c={autore:box.dataset.utente};document.querySelectorAll('#rq-m [data-k]').forEach(function(i){if(i.value)c[i.dataset.k]=i.value});
 post('/goocr/claude/api/richieste/'+ID+'/messaggi',c).then(ok).catch(err)});
})();
"""


@login_required
def richiesta_pagina(request, pk):
    r = Richiesta.objects.filter(pk=pk).first()
    if r is None:
        raise Http404
    d = richiesta_json(r, True)
    c = d.get('contatto') or {}
    p = d.get('persona')
    storico = ''.join(f'<li>{_esc(s.get("quando"))} · {_esc(s.get("da") or "—")} → <b>{_esc(s["a"])}</b> · {_esc(s.get("autore"))}'
                      + (f' · {_esc(s.get("nota"))}' if s.get('nota') else '') + '</li>' for s in d.get('storico', []))
    mess = ''.join(f'<div class="card flat" style="margin:4px 0"><div class="small muted">{_esc(m.get("data"))} · {_esc(m["direzione"])} · '
                   f'{_esc(m.get("mezzo"))} · {_esc(m.get("autore"))}' + (f' · thread {_esc(m["thread_gmail"])}' if m.get('thread_gmail') else '')
                   + f'</div><pre>{_esc(m.get("testo"))}</pre></div>' for m in d.get('messaggi', []))
    stati = ''.join(f'<option{" selected" if s == r.stato else ""}>{s}</option>' for s in STATI_RICHIESTA)
    corpo = (CSS + f'<div class="rq" id="rq" data-id="{r.pk}" data-utente="{_esc(request.user.username)}">'
             f'<div><h1>{_esc(r.chiave)} <span class="st">{_esc(r.stato)}</span></h1>'
             '<a class="small" href="/goocr/claude/richieste/">tutte le richieste</a></div>'
             '<section class="card"><div class="grid">'
             f'<div class="k">Documento</div><div>{_esc(r.oggetto)}</div>'
             f'<div class="k">Perché</div><div>{_esc(r.perche)}</div>'
             f'<div class="k">Persona</div><div>' + (f'<a href="/goocr/claude/persona/{p["id"]}/">{_esc(p["nome"])}</a>' if p else '<i>non collegata</i>') + '</div>'
             f'<div class="k">A chi</div><div>{_esc(c.get("nome"))}<br><span class="small">{_esc(c.get("email"))} {_esc(c.get("telefono"))} {_esc(c.get("indirizzo"))}</span></div>'
             f'<div class="k">Indirizzo</div><div>' + (f'verificato: {_esc(c.get("fonte_verifica"))}' if c.get('verificato') else '<b>non verificato</b>') + '</div>'
             f'<div class="k">Proposta da</div><div>{_esc(r.proposta_da)}</div>'
             f'<div class="k">Note</div><div><pre>{_esc(r.note)}</pre></div>'
             + (f'<div class="k">Evidenza</div><div>evidenza {r.evidenza_id} sulla persona</div>' if r.evidenza_id else '') +
             '</div></section>'
             '<section class="card"><h2>Cambia stato</h2><div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">'
             f'<select id="rq-nuovo">{stati}</select><input id="rq-nota" placeholder="nota" size="40">'
             '<span class="small muted">con «risposta»: atto ricevuto in elParet →</span><input id="rq-ev" placeholder="id evento" size="9">'
             '<input id="rq-ruolo" placeholder="ruolo (soggetto, padre…)" size="16">'
             '<button id="rq-stato" class="btn btn-f btn-s">Salva</button><span class="msg" id="rq-msg"></span></div></section>'
             f'<section class="card"><h2>Messaggi</h2>{mess or "<p class=small><i>Nessuno.</i></p>"}'
             '<div id="rq-m" style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px"><input data-k="data" placeholder="GG/MM/AAAA" size="10">'
             '<select data-k="direzione"><option>inviato</option><option>ricevuto</option><option>bozza</option></select>'
             '<select data-k="mezzo"><option>email</option><option>lettera</option><option>telefono</option><option>di persona</option><option>modulo web</option></select>'
             '<input data-k="thread_gmail" placeholder="thread Gmail" size="18"><textarea data-k="testo" placeholder="testo"></textarea>'
             '<button id="rq-mess" class="btn btn-o btn-s">Aggiungi messaggio</button></div></section>'
             f'<section class="card"><h2>Storico</h2><ul class="small">{storico}</ul></section></div>')
    return guscio(request, r.chiave, 'albero', corpo, SCRIPT)


@login_required
def lavori_pagina(request):
    dati = [{'id': x.pk, 'profilo': x.profilo_mh,
             'profilo_h': (f'<a href="/goocr/claude/persona/{x.persona_id}/">{_esc(x.profilo_mh)}</a>' if x.persona_id else _esc(x.profilo_mh)),
             'azione': x.azione, 'campo': x.campo, 'valore': x.valore, 'foto': x.foto, 'stato': x.stato, 'esito': x.esito,
             'proposto_da': x.proposto_da, 'eseguito_da': x.eseguito_da, 'data': x.data.strftime('%d/%m/%Y')}
            for x in LavoroMH.objects.order_by('-data')]
    tab = tabella([{'k': 'id', 'n': 'N.', 'cls': 'num'}, {'k': 'profilo', 'n': 'Profilo MH', 'h': True}, {'k': 'azione', 'n': 'Azione'},
                   {'k': 'campo', 'n': 'Campo'}, {'k': 'valore', 'n': 'Valore', 'cls': 'wr'}, {'k': 'foto', 'n': 'Foto', 'cls': 'wr'},
                   {'k': 'stato', 'n': 'Stato'}, {'k': 'esito', 'n': 'Esito', 'cls': 'wr'}, {'k': 'proposto_da', 'n': 'Proposto da'},
                   {'k': 'eseguito_da', 'n': 'Eseguito da'}, {'k': 'data', 'n': 'Data'}], dati, ordina='id', dir=-1)
    corpo = (CSS + '<div class="rq"><div><h1>Coda dell\'agente del browser</h1><p class="small muted">Istruzioni complete per caricare su '
             'MyHeritage: l\'agente non decide niente. Fuori dalla coda, sempre: unioni, scollegamenti, cancellazioni '
             '(il programma le rifiuta). I cambi di data li propone solo il Ricercatore, con la fonte. <a href="/goocr/claude/lavori/allineare/">Da allineare con MyHeritage</a> · <a href="/goocr/claude/richieste/">Richieste</a></p></div>' + tab + '</div>')
    return guscio(request, 'Coda del browser', 'albero', corpo)
