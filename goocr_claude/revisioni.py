"""elParet: indice delle revisioni, nelle impostazioni (menu utente → Impostazioni).

L'elenco viene dalla storia git di goocr_claude/ (hash, data, titolo del commit).
Quando si fa un commit nuovo, aggiungi una riga in cima a REVISIONI.
"""
import os
import html

from django.http import HttpResponse

from .ui import guscio

# (revisione, data, descrizione) — più recente in cima
REVISIONI = [
    ('f4d56c54', '2026-11-13', 'v12: correzione lavori fantasma e interruttore GPU'),
    ('9bcb7fa9', '2026-11-13', 'Punto di partenza della v12 (stato prima della correzione)'),
    ('bd1290c0', '2026-11-09', 'Interfaccia nuova: archivio, documenti, pagine, lavori, logo a strati'),
    ('33d6303a', '2026-11-09', 'Banco di prova fisso tra versioni del modello'),
    ('0c0ba5f6', '2026-11-09', 'Addestramento da collezione con pagine Claude, prove automatiche'),
    ('84ed556c', '2026-11-09', 'Campagne automatiche con Claude; lotto_antenati'),
    ('9f451fa6', '2026-11-08', 'Pannello lavori, interruttore GPU, scambio con Claude, ora italiana, controlli di salute'),
    ('6a1e4703', '2026-11-08', 'Scambio rapido con Claude via chat'),
]


def _nota_memoria():
    from .storico import memoria_segmentazione
    mem = memoria_segmentazione()
    riga = (f'<p class="small"><b>Memoria di picco per processo di segmentazione:</b> mediana {mem["mediana"]} MB, massimo {mem["massimo"]} MB ({mem["campioni"]} lavori)</p>' if mem else '')
    return riga + ('<p class="small"><b>Catena di montaggio:</b> 1 (1a rete, 1b vettorizzazione) → 2 → 3 → 4. '
                   'Una fase vale solo se è più recente di quella che la precede.</p>')


def _scheda_video():
    """Impostazioni delle fasi: scheda video (dove c'è una scelta), metodo di calcolo del tempo e valore fisso."""
    return (
        '<section class="card" style="max-width:none;margin:8px;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Fasi: dispositivo e tempi</h2>'
        '<p class="small muted">Scheda video: «automatico» usa la scheda video, e il processore solo mentre un addestramento è in corso '
        '(più efficiente, predefinito). Tempo: «mediana 24 ore» usa la misura reale per pagina (predefinito); «valore fisso» '
        'usa il numero che scrivi. Il tempo usato entra nelle stime di fine in Lavori e Comuni. Le misure sono mediane per pagina delle ultime 24 ore.</p>'
        '<div style="overflow-x:auto"><table><thead><tr><th>Fase</th><th>Scheda video</th><th>Tempo</th><th>Valore fisso (s per pagina)</th>'
        '<th class="num">Usato nelle stime</th><th class="num">Misura CPU</th><th class="num">Misura GPU</th><th class="num">Lavori misurati</th></tr></thead>'
        '<tbody id="fasi-tb"><tr><td class="muted">caricamento…</td></tr></tbody></table></div>'
        '<p class="small muted" id="fasi-nota"></p>'
        + _nota_memoria() +
        '<script>(function(){var CHIAVE_DISP={rete:"rete",vett:"vett",tras:"tra"};var DISP={},TP=null;'
        'function ok(){return {credentials:"same-origin"}}'
        'function post(u,corpo){var o=ok();o.method="POST";o.headers={"Content-Type":"application/json","X-CSRFToken":ELP.csrf()};o.body=JSON.stringify(corpo);'
        'return fetch(u,o).then(function(r){if(!r.ok)return r.text().then(function(t){throw new Error(t)});return r.json()})}'
        'function num(x){return x==null?"—":Number(x).toFixed(1)+" s"}'
        'function disegna(){var tb=document.getElementById("fasi-tb");if(!TP)return;tb.innerHTML="";'
        'TP.fasi.forEach(function(f){var tr=document.createElement("tr");var d=CHIAVE_DISP[f.fase];'
        'var td=d?"<select data-disp=\\""+d+"\\">"+"<option value=auto>automatico</option><option value=gpu>sempre scheda video</option><option value=cpu>sempre processore</option></select>":"<span class=muted>processore</span>";'
        'tr.innerHTML="<td>"+f.nome+"</td><td>"+td+"</td>"'
        '+"<td><select data-tempo=\\""+f.fase+"\\"><option value=mediana>mediana 24 ore</option><option value=fisso>valore fisso</option></select></td>"'
        '+"<td><input type=number step=0.1 min=0.01 data-fisso=\\""+f.fase+"\\" style=width:90px></td>"'
        '+"<td class=num><b>"+num(f.usato)+"</b></td><td class=num>"+num(f.cpu)+"</td><td class=num>"+num(f.gpu)+"</td>"'
        '+"<td class=\\"num muted small\\">"+Object.keys(f.n||{}).map(function(k){return k+" "+f.n[k]}).join(" · ")+"</td>";'
        'tb.appendChild(tr);'
        'tr.querySelector("[data-tempo]").value=f.metodo;var inp=tr.querySelector("[data-fisso]");inp.value=f.fisso==null?"":f.fisso;inp.disabled=f.metodo!=="fisso";'
        'if(d){var s=tr.querySelector("[data-disp]");if(DISP[d])s.value=DISP[d].modo}})}'
        'function carica(){fetch("/goocr/claude/tempi.json",ok()).then(function(r){return r.json()}).then(function(t){TP=t;disegna();'
        'return fetch("/goocr/claude/gpu.json",ok()).then(function(r){return r.json()}).then(function(g){DISP={};g.fasi.forEach(function(x){DISP[x.fase]=x});disegna()})})}'
        'document.addEventListener("change",function(e){var t=e.target;'
        'if(t.dataset.disp){post("/goocr/claude/gpu.json",{fase:t.dataset.disp,modo:t.value}).then(carica)}'
        'else if(t.dataset.tempo){var f=t.dataset.tempo;var inp=document.querySelector("[data-fisso=\\""+f+"\\"]");'
        'if(t.value==="fisso"&&!inp.value){document.getElementById("fasi-nota").textContent="Scrivi il valore fisso e premi invio.";inp.disabled=false;inp.focus();return}'
        'post("/goocr/claude/tempi.json",{fase:f,metodo:t.value,fisso:inp.value}).then(carica).catch(function(err){document.getElementById("fasi-nota").textContent=err.message})}'
        'else if(t.dataset.fisso){post("/goocr/claude/tempi.json",{fase:t.dataset.fisso,metodo:"fisso",fisso:t.value}).then(carica).catch(function(err){document.getElementById("fasi-nota").textContent=err.message})}});'
        'carica();})();</script></section>')


def _scheda_autopilota():
    """Autopilota: acceso/spento e modello da applicare (scelta esplicita: non cambia mai da solo)."""
    from . import autopilota as A
    s = A.stato()
    opz = ('<option value="">— nessuno: non trascrive —</option>'
           f'<option value="{A.ULTIMO}"{" selected" if s.get("predefinito") == A.ULTIMO else ""}>'
           'Ultimo modello addestrato (latest) — anche quelli di prova</option>') + ''.join(
        f'<option value="{html.escape(m.name)}"{" selected" if m.name == s.get("predefinito") else ""}>'
        f'{html.escape(m.name)} (pk {m.pk})</option>' for m in A.modelli_disponibili())
    storico = ''.join(f'<li>{html.escape(x.get("quando", ""))} · {html.escape(x.get("evento", ""))}'
                      + (f' — {html.escape(str(x.get("dettaglio")))}' if x.get('dettaglio') else '') + '</li>'
                      for x in s['storico'][:6])
    return (
        '<section class="card" style="max-width:none;margin:8px;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Autopilota</h2>'
        '<p class="small muted">Ogni 10 minuti fa un passo: trascrive a blocchi di 40 le pagine segmentate che il modello scelto '
        'non ha ancora letto (esclusi i Battesimi 1738-1816), aggiorna l\'archivio, poi, se ci sono almeno 256 righe nuove '
        'di Oracolo o corrette a mano, addestra un modello nuovo e lo confronta. Il modello da applicare è solo quello '
        'scelto qui: l\'autopilota non lo cambia mai da solo; se un suo modello va meglio lo scrive nello storico. '
        'Con «latest» usa sempre l\'ultimo modello addestrato, compresi quelli di prova: è il comportamento di prima. '
        'La segmentazione automatica è sospesa dal 20/11.</p>'
        f'<p>Stato: <b id="ap-stato">{"acceso" if s["attivo"] else "spento"}</b> '
        '<button id="ap-btn" class="btn" type="button">Cambia</button> · fase: '
        f'<span id="ap-fase">{html.escape(str(s.get("fase", "")))}</span></p>'
        f'<p>Modello dell\'autopilota: <select id="ap-mod">{opz}</select> '
        '<span id="ap-msg" class="small muted"></span></p>'
        f'<details><summary class="small">Ultimi eventi</summary><ul class="small" id="ap-sto">{storico}</ul></details>'
        '<script>(function(){var b=document.getElementById("ap-btn"),s=document.getElementById("ap-stato"),'
        'sel=document.getElementById("ap-mod"),m=document.getElementById("ap-msg"),f=document.getElementById("ap-fase");'
        'function manda(o){fetch("/goocr/claude/autopilota.json",{method:"POST",credentials:"same-origin",'
        'headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify(o)})'
        '.then(function(r){return r.json()}).then(function(d){if(d.errore){m.textContent=d.errore;return}'
        's.textContent=d.attivo?"acceso":"spento";sel.value=d.modello;f.textContent=d.fase||"";m.textContent=d.messaggio||""})'
        '.catch(function(e){m.textContent="Errore: "+e})}'
        'b.addEventListener("click",function(){manda({attivo:s.textContent!=="acceso"})});'
        'sel.addEventListener("change",function(){manda({modello:sel.value})});})();</script>'
        '</section>')


def _scheda_segmentazioni():
    """Interruttore della segmentazione: spento, il worker di celery-main non prende nuove pagine."""
    from .segmentazioni import in_pausa
    stato = 'in pausa' if in_pausa() else 'attive'
    return (
        '<section class="card" style="max-width:none;margin:8px;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Segmentazione</h2>'
        '<p class="small muted">Spento, il worker non prende nuove pagine da segmentare; quelle in corso finiscono. '
        'Non ferma il container: si può riprendere in qualsiasi momento. Se il worker si riavvia, '
        'lo stato resta quello impostato qui finché non lo cambi di nuovo.</p>'
        f'<p>Stato: <b id="seg-stato">{stato}</b> '
        '<button id="seg-btn" class="btn" type="button">Cambia</button> '
        '<span id="seg-msg" class="small muted"></span></p>'
        '<script>(function(){var b=document.getElementById("seg-btn"),s=document.getElementById("seg-stato"),'
        'm=document.getElementById("seg-msg");function vedi(d){s.textContent=d.pausa?"in pausa":"attive";m.textContent=d.messaggio||""}'
        'b.addEventListener("click",function(){var vuole=s.textContent!=="in pausa";'
        'fetch("/goocr/claude/segmentazioni.json",{method:"POST",credentials:"same-origin",'
        'headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify({pausa:vuole})})'
        '.then(function(r){return r.json()}).then(vedi).catch(function(e){m.textContent="Errore: "+e})});})();</script>'
        '</section>')


def _scheda_code():
    """Code di lavoro: i valori attuali (dal file .env) e che cosa cambiano."""
    import os
    righe = [
        ('CELERY_MAIN_CONC', 'Coda default: segmentazione delle pagine',
         'Quante segmentazioni girano insieme. Più alto = più pagine segmentate in parallelo, ma più memoria e più carico sulla GPU.', '2'),
        ('CELERY_LIVE_CONC', 'Coda live: trascrizione prioritaria e indicizzazione',
         'Quante pagine si trascrivono o si indicizzano insieme. Più alto = più veloce a finire, ma più CPU e memoria in uso.', '10'),
        ('CELERY_LOW_CONC', 'Coda low-priority: lavori di fondo',
         'Quanti lavori di sottofondo girano insieme. Non blocca il resto: basso è sufficiente.', '10'),
        ('OMP_THREADS_MAIN', 'Thread di calcolo per processo (segmentazione)',
         'Quanti thread usa ogni processo per i conti. Basso = meno contesa tra processi; alto = un processo più veloce.', '4'),
        ('OMP_THREADS_LIVE', 'Thread di calcolo per processo (coda live)',
         'Come sopra, per la coda live. Con più processi live conviene tenerlo basso per non saturare la CPU.', '2'),
    ]
    corpo = ''.join(
        f'<tr><td><code>{html.escape(n)}</code></td><td>{html.escape(d)}</td>'
        f'<td><b>{html.escape(os.environ.get(n, v))}</b></td><td class="muted">{html.escape(e)}</td></tr>'
        for n, d, e, v in righe)
    return (
        '<section class="card" style="max-width:none;margin:8px;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Code di lavoro</h2>'
        '<p class="small muted">Valori attuali e cosa cambiano. Per cambiarli si modifica il file .env sul server e si esegue '
        '<code>docker compose up -d</code> (un semplice riavvio non basta: i worker prendono i valori alla creazione).</p>'
        + _tabella_code(righe) + '</section>')


def _tabella_code(righe):
    from .ui import tabella
    dati = [{'parametro': n, 'uso': d, 'valore': os.environ.get(n, v), 'effetto': e} for n, d, e, v in righe]
    return tabella([{'k': 'parametro', 'n': 'Parametro', 'cls': 'b'}, {'k': 'uso', 'n': 'Coda / uso'},
                    {'k': 'valore', 'n': 'Valore', 'cls': 'num'}, {'k': 'effetto', 'n': 'Effetto', 'cls': 'muted wr'}], dati, ordina='parametro')


def _tabella_revisioni():
    from .ui import tabella
    dati = [{'data': d, 'revisione': r, 'descrizione': t} for r, d, t in REVISIONI]
    return tabella([{'k': 'data', 'n': 'Data', 'cls': 'muted'}, {'k': 'revisione', 'n': 'Revisione', 'cls': 'b'},
                    {'k': 'descrizione', 'n': 'Descrizione', 'cls': 'wr'}], dati, ordina='data', dir=-1)


def _scheda_concorrenza():
    from .concorrenza import scheda
    return scheda()


def impostazioni(request):
    righe = ''.join(
        f'<tr><td class="muted">{html.escape(d)}</td><td><code>{html.escape(r)}</code></td>'
        f'<td>{html.escape(t)}</td></tr>'
        for r, d, t in REVISIONI)
    corpo = (
        '<section class="card" style="max-width:none;margin:8px;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Indice delle revisioni</h2>'
        f'<p class="small muted">{len(REVISIONI)} revisioni di elParet, dalla più recente.</p>'
        + _tabella_revisioni() + '</section>')
    return guscio(request, 'Impostazioni', 'impostazioni', _scheda_code() + _scheda_autopilota() + _scheda_segmentazioni() + _scheda_video() + _scheda_concorrenza() + corpo)
