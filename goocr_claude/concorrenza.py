"""elParet: numero di processi di ogni coda (Impostazioni > Concorrenza dei worker).

Si cambia a caldo con il comando remoto di Celery (pool_grow / pool_shrink): non serve riavviare i container.
Il valore vale finché il worker resta acceso: al riavvio torna quello di .env (CELERY_*_CONC).
Code gestite: live (correzione in tempo reale), main (segmentazione), low-priority, gpu."""
from celery.worker.control import control_command
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, Http404
import html

CODE = {'live': 'Trascrizione live (correzione)', 'main': 'Segmentazione e default', 'low-priority': 'Lavori leggeri', 'gpu': 'GPU (macchina, addestramento)'}
MASSIMO = 8


def _app():
    from escriptorium.celery import app
    return app


def stato():
    """Per ogni coda: il nodo che la serve e i processi attuali. Chiede ai worker (timeout breve)."""
    ins = _app().control.inspect(timeout=10)   # un worker occupato risponde lento
    attive = ins.active_queues() or {}
    pool = ins.stats() or {}
    out = {}
    for nodo, code in attive.items():
        nomi = [c.get('name') for c in code]
        pl = (pool.get(nodo, {}).get('pool', {}) or {})
        n = len(pl.get('processes') or []) or pl.get('max-concurrency')   # processi attivi (cambiano con pool_grow)
        for q in nomi:
            q = 'main' if q in ('segment', 'default') else q   # il worker «main» serve le code segment e default
            if q in CODE:
                out[q] = {'nodo': nodo, 'processi': n}
    return out


def imposta(coda, n):
    """Porta la coda a n processi (grow o shrink sul suo nodo). Restituisce (attuale, nuovo)."""
    if coda not in CODE:
        raise ValueError('coda sconosciuta')
    if not 1 <= n <= MASSIMO:
        raise ValueError(f'tra 1 e {MASSIMO} processi')
    s = stato().get(coda)
    if not s or s['processi'] is None:
        raise ValueError(f'il worker della coda «{coda}» non risponde')
    attuale = s['processi']
    if n > attuale:
        _app().control.pool_grow(n - attuale, destination=[s['nodo']])
    elif n < attuale:
        _app().control.pool_shrink(attuale - n, destination=[s['nodo']])
    return attuale, n


@login_required
def concorrenza_json(request):
    if request.method == 'POST':
        import json
        try:
            d = json.loads(request.body or b'{}')
            attuale, nuovo = imposta(d.get('coda'), int(d.get('n')))
        except (ValueError, TypeError) as e:
            return JsonResponse({'errore': str(e)}, status=400)
        return JsonResponse({'coda': d.get('coda'), 'prima': attuale, 'ora': nuovo})
    return JsonResponse({'code': stato()})


def scheda():
    """Scheda in Impostazioni: un campo per coda, letto dai worker al momento dell'apertura."""
    try:
        st = stato()
    except Exception:
        st = {}
    from .ui import tabella
    dati = []
    for q, nome in CODE.items():
        v = st.get(q, {}).get('processi')
        qe = html.escape(q)
        dati.append({'id': q, 'lavoro': nome, 'coda': q, 'coda_h': f'<code>{qe}</code>', 'ora': '—' if v is None else str(v),
                     'imposta': str(v or 1),
                     'imposta_h': (f'<input type="number" min="1" max="{MASSIMO}" value="{v or 1}" data-coda="{qe}" style="width:64px">'
                                   f' <button class="btn btn-o btn-s" data-applica="{qe}">Applica</button> <span class="small muted" data-esito="{qe}"></span>')})
    tab = tabella([{'k': 'lavoro', 'n': 'Lavoro'}, {'k': 'coda', 'n': 'Coda', 'h': True}, {'k': 'ora', 'n': 'Ora', 'cls': 'num'},
                   {'k': 'imposta', 'n': 'Imposta', 'h': True}], dati, ordina='lavoro')
    return ('<section class="card" style="max-width:none;margin:8px;padding:var(--py) var(--px)">'
            '<h2 style="margin:0 0 4px">Concorrenza dei worker</h2>'
            '<p class="small muted">Quanti processi lavorano in parallelo su ogni coda. Più processi = più lavoro insieme, ma più CPU e memoria: '
            'se il server è lento, abbassa. Il valore resta finché il worker non si riavvia.</p>'
            + tab +
            # la tabella la disegna ElTab dopo questo script (e la ridisegna a ogni ordinamento): il clic si ascolta sul documento
            '<script>(function(){document.addEventListener("click",function(ev){var b=ev.target.closest&&ev.target.closest("[data-applica]");if(!b)return;'
            'var q=b.dataset.applica,n=document.querySelector("[data-coda=\'"+q+"\']").value,e=document.querySelector("[data-esito=\'"+q+"\']");e.textContent="…";'
            'fetch("/goocr/claude/concorrenza.json",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify({coda:q,n:+n})})'
            '.then(function(r){return r.json()}).then(function(j){e.textContent=j.errore?j.errore:"da "+j.prima+" a "+j.ora+" processi"})})})();</script>'
            '</section>')


@control_command()
def elparet_threads(state, **kwargs):
    """Risposta di ogni worker: processi figli e thread interni del suo processo principale (per il grafico in Lavori)."""
    import os
    import psutil
    p = psutil.Process(os.getpid())
    figli = p.children(recursive=True)
    thread = 0
    for x in [p] + figli:
        try:
            thread += x.num_threads()
        except psutil.Error:
            pass
    return {'processi': len(figli), 'thread': thread}


def misura_worker():
    """Somma dei processi e dei thread di tutti i worker (chiesta a ciascuno)."""
    risposte = _app().control.broadcast('elparet_threads', reply=True, timeout=3) or []
    processi = thread = 0
    for r in risposte:
        for dati in r.values():
            processi += dati.get('processi', 0)
            thread += dati.get('thread', 0)
    return {'processi': processi, 'thread': thread}
