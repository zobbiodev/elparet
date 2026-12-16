"""elParet: il quaderno di ricerca (prima nel database dell'artefatto claude.ai). Ogni documento è una VoceQuaderno con i
dati com'erano. Import dall'esportazione JSON dell'artefatto: aggiunge e aggiorna, ma non sovrascrive mai una voce
toccata in elParet dopo l'import (la segnala). API: quaderno (GET elenco/ricerca, POST crea o aggiorna una voce),
quaderno/<collezione>/<chiave>. Pagina: /goocr/claude/quaderno/."""
import html
import json

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from .api import _corpo, _errore, _int, _json
from .models import VoceQuaderno


def importa(dati, log=print):
    """dati = l'esportazione dell'artefatto: {'collezioni': {nome: [{'id', 'data', 'updatedAt', 'version'}, …]}}."""
    cols = dati.get('collezioni') or dati.get('collections') or {}
    esito = {'nuove': 0, 'aggiornate': 0, 'uguali': 0, 'saltate_toccate_in_elparet': []}
    ora = timezone.now()
    with transaction.atomic():
        for nome, docs in cols.items():
            for d in docs:
                chiave, dato = str(d.get('id')), d.get('data')
                if dato is None:
                    continue
                v = VoceQuaderno.objects.filter(collezione=nome, chiave=chiave).first()
                if v is None:
                    VoceQuaderno.objects.create(collezione=nome, chiave=chiave, dati=dato, origine='artefatto',
                                                versione_origine=d.get('version'), aggiornato_origine=d.get('updatedAt') or '',
                                                importato=ora)
                    esito['nuove'] += 1
                elif v.dati == dato:
                    esito['uguali'] += 1
                elif v.importato and (v.aggiornato - v.importato).total_seconds() > 5:
                    esito['saltate_toccate_in_elparet'].append(f'{nome}/{chiave}')
                else:
                    VoceQuaderno.objects.filter(pk=v.pk).update(dati=dato, versione_origine=d.get('version'),
                                                                aggiornato_origine=d.get('updatedAt') or '', importato=ora, aggiornato=ora)
                    esito['aggiornate'] += 1
    log(esito)
    return esito


def voce_json(v, completa=True):
    d = {'collezione': v.collezione, 'chiave': v.chiave, 'origine': v.origine, 'autore': v.autore,
         'aggiornato': timezone.localtime(v.aggiornato).strftime('%d/%m/%Y %H:%M'), 'archiviata': v.archiviata or None}
    if completa:
        d['dati'] = v.dati
    return {k: x for k, x in d.items() if x not in (None, '')}


@login_required
def api_quaderno(request):
    """GET: collezioni e conteggi; ?collezione=…&q=testo&archiviate=1&limite=. POST {collezione, chiave, dati, unisci:true?,
    archiviata?, verificato_da}: crea o aggiorna una voce (unisci = aggiorna solo i campi dati passati)."""
    if request.method == 'POST':
        d = _corpo(request) or {}
        col, chiave = str(d.get('collezione') or '').strip()[:60], str(d.get('chiave') or '').strip()[:200]
        if not col or not chiave:
            return _errore('servono collezione e chiave')
        if 'dati' in d and not isinstance(d['dati'], dict):
            return _errore('dati: un oggetto JSON')
        v, nuova = VoceQuaderno.objects.get_or_create(collezione=col, chiave=chiave, defaults={'origine': 'elparet'})
        if 'dati' in d:
            v.dati = {**(v.dati or {}), **d['dati']} if d.get('unisci') else d['dati']
        if 'archiviata' in d:
            v.archiviata = bool(d['archiviata'])
        v.autore = str(d.get('verificato_da') or request.user.username)[:100]
        v.save()
        return _json({'ok': True, 'nuova': nuova, 'voce': voce_json(v)})
    g = request.GET
    if not g.get('collezione') and not g.get('q'):
        return _json({'collezioni': list(VoceQuaderno.objects.values('collezione').annotate(voci=Count('id')).order_by('collezione'))})
    q = VoceQuaderno.objects.all()
    if g.get('collezione'):
        q = q.filter(collezione=g['collezione'])
    if g.get('archiviate') != '1':
        q = q.filter(archiviata=False)
    if g.get('q'):
        t = g['q']
        q = [v for v in q if t.lower() in (v.chiave + json.dumps(v.dati, ensure_ascii=False)).lower()]
    voci = list(q)[: _int(g.get('limite'), 200, 1, 1000)]
    return _json({'totale': len(voci), 'voci': [voce_json(v) for v in voci]})


@login_required
def api_istruzioni(request):
    """Le istruzioni operative per gli agenti, da leggere PRIMA di cominciare un lavoro. Senza parametri: gli argomenti.
    ?argomento=scarico_antenati: la procedura. Stanno nel quaderno, collezione «istruzioni» (si correggono con POST api/quaderno);
    in mancanza si cerca la regola con lo stesso nome nella collezione «regole»."""
    arg = (request.GET.get('argomento') or '').strip()
    q = VoceQuaderno.objects.filter(archiviata=False)
    if not arg:
        return _json({'come': 'GET /goocr/claude/api/istruzioni?argomento=NOME prima di cominciare quel lavoro',
                      'argomenti': [{'argomento': v.chiave, 'titolo': (v.dati or {}).get('titolo', ''), 'per': (v.dati or {}).get('per', ''),
                                     'aggiornato': timezone.localtime(v.aggiornato).strftime('%d/%m/%Y %H:%M')}
                                    for v in q.filter(collezione='istruzioni').order_by('chiave')],
                      'regole': list(q.filter(collezione='regole').order_by('chiave').values_list('chiave', flat=True))})
    v = q.filter(collezione='istruzioni', chiave=arg).first() or q.filter(collezione='regole', chiave=arg).first()
    if v is None:
        return _errore('argomento inesistente: ' + arg + '. Elenco: GET /goocr/claude/api/istruzioni', 404)
    return _json({'argomento': arg, 'collezione': v.collezione, 'autore': v.autore,
                  'aggiornato': timezone.localtime(v.aggiornato).strftime('%d/%m/%Y %H:%M'), 'istruzioni': v.dati})


@login_required
def api_voce(request, collezione, chiave):
    v = VoceQuaderno.objects.filter(collezione=collezione, chiave=chiave).first()
    if v is None:
        return _errore('voce inesistente', 404)
    return _json(voce_json(v))


def _testo(x, n=400):
    if isinstance(x, (dict, list)):
        x = json.dumps(x, ensure_ascii=False)
    return str(x)[:n]


@login_required
def pagina(request):
    from .ui import guscio, tabella
    col = request.GET.get('collezione', '')
    conteggi = list(VoceQuaderno.objects.filter(archiviata=False).values('collezione').annotate(n=Count('id')).order_by('collezione'))
    chips = ''.join(f'<a class="chip{" on" if c["collezione"] == col else ""}" href="?collezione={html.escape(c["collezione"])}">'
                    f'{html.escape(c["collezione"])} {c["n"]}</a>' for c in conteggi)
    q = VoceQuaderno.objects.filter(archiviata=False)
    if col:
        q = q.filter(collezione=col)
    campi = []
    righe = []
    for v in q.order_by('collezione', 'chiave'):
        r = {'collezione': v.collezione, 'chiave': v.chiave, 'aggiornato': timezone.localtime(v.aggiornato).strftime('%d/%m/%Y'),
             'origine': v.origine}
        for k, x in (v.dati or {}).items():
            if col and k not in campi:
                campi.append(k)
            r['d_' + k] = _testo(x)
        if not col:
            r['contenuto'] = _testo({k: x for k, x in (v.dati or {}).items()}, 300)
        righe.append(r)
    cols = [{'k': 'collezione', 'n': 'Collezione'}, {'k': 'chiave', 'n': 'Chiave'}]
    if col:
        cols += [{'k': 'd_' + k, 'n': k, 'cls': 'wr'} for k in campi if k not in ('tables',)]
    else:
        cols.append({'k': 'contenuto', 'n': 'Contenuto', 'cls': 'wr muted'})
    cols += [{'k': 'aggiornato', 'n': 'Aggiornato'}, {'k': 'origine', 'n': 'Origine'}]
    from datetime import timedelta
    tutte = VoceQuaderno.objects.filter(archiviata=False)
    sett = timezone.now() - timedelta(days=7)
    num = [('Voci', tutte.count(), 'attive'), ('Collezioni', len(conteggi), ''),
           ('Nella collezione', len(righe), col or 'tutte'),
           ('Cambiate', tutte.filter(aggiornato__gte=sett).count(), 'ultimi 7 giorni'),
           ('Create in elParet', tutte.exclude(origine='artefatto').count(), 'non dall\'artefatto'),
           ('Archiviate', VoceQuaderno.objects.filter(archiviata=True).count(), '')]
    cont = ''.join(f'<div class="qd-n"><b>{n:,}</b><span>{t}</span><small>{html.escape(d)}</small></div>'.replace(',', '.') for t, n, d in num)
    corpo = ('<style>.qd-testa{position:sticky;top:var(--barh,44px);z-index:5;background:var(--bg);border-bottom:1px solid var(--ln);'
             'padding:6px 12px 5px;margin:calc(-1 * var(--py)) calc(-1 * var(--px)) 8px;box-shadow:0 2px 4px rgba(0,0,0,.06)}'
             '.qd-cont{display:flex;flex-wrap:wrap;gap:6px}.qd-n{display:flex;flex-direction:column;background:var(--surf);border:1px solid var(--ln);'
             'border-radius:8px;padding:3px 10px;min-width:78px;line-height:1.15}.qd-n b{font-size:17px;font-weight:500}.qd-n span{font-size:11px}'
             '.qd-n small{font-size:10px;color:var(--mu)}.qd-chips{display:flex;flex-wrap:wrap;gap:3px;margin-top:5px}'
             '.qd-chips .chip{padding:1px 8px;font-size:12px;min-height:0;border-radius:12px}</style>'
             f'<div class="qd-testa"><div class="qd-cont">{cont}</div>'
             f'<div class="qd-chips"><a class="chip{"" if col else " on"}" href="?">tutte</a>{chips}</div></div>'
             + tabella(cols, righe, ordina='chiave' if col else 'collezione'))
    return guscio(request, 'Quaderno di ricerca', 'albero', corpo)
