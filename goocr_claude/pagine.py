"""elParet: pagine nuove (Archivio, Documenti, Pagine di un documento, Lavori in corso)
e i dati che usano (JSON), più l'anteprima delle immagini."""
import io
import json
import re

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Avg, Count
from django.http import Http404, HttpResponse, JsonResponse

from .archivio import _cerca, _documenti, _eventi
from .categorie import NON_UTILI, TIPO_DOC
from .models import Evento
from .tabella import info_registro
from .ui import guscio

PREFISSO_MANUALE = 'Manuale - '
_ver = lambda nome: int((re.findall(r'(\d+)$', nome) or ['0'])[-1])


def priorita(nome):
    """Ordine di scelta della trascrizione: Manuale > Claude > kraken più recente."""
    if nome.startswith(PREFISSO_MANUALE):
        return (3, 0)
    if nome == 'Claude':
        return (2, 0)
    if nome.startswith('kraken:'):
        return (1, _ver(nome))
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
var COLS=[{k:'tipo',n:'Tipo'},{k:'data',n:'Data',tipo:'data'},{k:'cognome',n:'Cognome',cls:'p'},{k:'nome',n:'Nome',cls:'p'},{k:'padre',n:'Padre'},
 {k:'conCognome',n:'Coniuge cognome'},{k:'conNome',n:'Coniuge nome'},{k:'comune',n:'Comune'},{k:'foglio',n:'Fog.',cls:'num'},{k:'atto',n:'Atto',cls:'num'},
 {k:'documento',n:'Documento',cls:'muted'},{k:'pagina',n:'Pagina',cls:'muted'},{k:'note',n:'Note'}];
function carica(){fetch('/archivio/dati.json?q='+encodeURIComponent(q.value),{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 document.getElementById('stat').textContent=d.stat;document.getElementById('var').textContent=d.varianti.length?'varianti: '+d.varianti.join(', '):'';
 document.getElementById('xls').href='/archivio/excel/?q='+encodeURIComponent(q.value);tab.dati(d.righe)})}
function dettaglio(r,td){td.innerHTML='<span class="muted">carico…</span>';
 fetch('/archivio/evento/'+r.id+'.json',{credentials:'same-origin'}).then(function(x){return x.json()}).then(function(d){disegna(d,td)})}
function disegna(d,td){var E=ELP.esc,e=d.evento,mod=td.dataset.mod==='1';
 var h='<div style="display:flex;flex-direction:column;gap:var(--g)"><div class="card flat"><table><thead><tr><th>Evento</th><th>Fonte</th><th>Pagina</th><th>Tipo pagina</th><th>Fog.</th><th>Atto</th><th>Stato</th><th></th></tr></thead><tbody><tr>'+
  '<td class="b">'+E(e.titolo)+'</td><td>'+E(e.doc)+'</td><td class="num">'+E(e.pag)+'</td><td>'+E(e.tipoPagina)+'</td><td class="num">'+E(e.foglio)+'</td><td class="num">'+E(e.atto)+'</td><td>'+E(e.stato)+'</td>'+
  '<td>'+(e.editor?'<a class="btn btn-o btn-s" href="'+e.editor+'">Apri la pagina</a>':'')+'</td></tr></tbody></table></div>'+
  '<div class="card flat"><table><thead><tr><th>Modello</th><th>Testo letto</th><th>Errore vs Claude</th><th>In uso</th></tr></thead><tbody>';
 d.trascrizioni.forEach(function(t,i){h+='<tr'+(t.uso?' class="sel"':'')+'><td class="b">'+E(t.nome)+'</td><td class="serif wr">'+E(t.testo)+'</td><td class="num">'+E(t.err)+'</td><td>'+
  (t.uso?'<span class="pill uso">in uso</span>':'<button class="btn btn-o btn-s" data-usa="'+i+'">usa questa</button>')+'</td></tr>'});
 if(mod){h+='<tr class="sel"><td class="b">'+E(d.manuale)+'<div class="small muted">nuova riga</div></td><td colspan="2" class="wr"><textarea class="serif" data-testo style="height:44px">'+E(d.testoUso)+'</textarea>'+
   '<div class="small muted">una riga dell\'immagine per ogni parte separata da |</div></td><td><button class="btn btn-f btn-s" data-salva>Salva</button> <button class="btn btn-o btn-s" data-annulla>Annulla</button></td></tr>'+
   '<tr class="sel"><td class="small muted">dati estratti</td><td colspan="3" class="wr"><table><thead><tr><th>Ruolo</th><th>Cognome</th><th>Nomi</th><th>Età</th><th>Professione</th></tr></thead><tbody>'+
   d.persone.map(function(p){return '<tr data-p="'+p.id+'"><td class="muted">'+E(p.ruolo)+'</td>'+['cognome','nomi','eta','professione'].map(function(c){return '<td><input data-c="'+c+'" value="'+E(p[c])+'" style="width:100%;min-width:'+(c==='eta'?40:80)+'px"></td>'}).join('')+'</tr>'}).join('')+
   '<tr><td><select data-nuovo-ruolo><option value="">+ persona…</option>'+d.ruoli.map(function(r){return '<option>'+E(r)+'</option>'}).join('')+'</select></td><td><input data-nuovo-c="cognome"></td><td><input data-nuovo-c="nomi"></td><td colspan="2"></td></tr>'+
   '</tbody></table></td></tr>'}
 else h+='<tr><td colspan="4" class="wr"><button class="btn btn-t btn-s" data-correggi><span class="ms">edit</span>Correggi (nuova riga '+E(d.manuale)+')</button> <span class="small muted">In uso: Manuale se c\'è, poi Claude, poi il modello kraken più recente.</span></td></tr>';
 td.innerHTML=h+'</tbody></table></div></div>';
 td.querySelectorAll('[data-usa]').forEach(function(b){b.onclick=function(){manda({azione:'usa',nome:d.trascrizioni[+b.dataset.usa].nome})}});
 var c=td.querySelector('[data-correggi]');if(c)c.onclick=function(){td.dataset.mod='1';disegna(d,td)};
 var a=td.querySelector('[data-annulla]');if(a)a.onclick=function(){td.dataset.mod='';disegna(d,td)};
 var s=td.querySelector('[data-salva]');if(s)s.onclick=function(){
  var pers=[].map.call(td.querySelectorAll('tr[data-p]'),function(tr){var o={id:+tr.dataset.p};tr.querySelectorAll('[data-c]').forEach(function(i){o[i.dataset.c]=i.value});return o});
  var nuovo={ruolo:td.querySelector('[data-nuovo-ruolo]').value};td.querySelectorAll('[data-nuovo-c]').forEach(function(i){nuovo[i.dataset.nuovoC]=i.value});
  manda({azione:'correggi',testo:td.querySelector('[data-testo]').value,persone:pers,nuovo:nuovo})};
 function manda(o){td.innerHTML='<span class="muted">salvo…</span>';ELP.post('/archivio/evento/'+d.evento.id+'.json',o).then(function(x){
  if(x.errore){td.innerHTML='<span class="snack">'+E(x.errore)+'</span>';return}td.dataset.mod='';disegna(x,td);carica()})}}
tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'data',conta:conta,dettaglio:dettaglio});
document.getElementById('cerca').onsubmit=function(e){e.preventDefault();carica()};
var aggB=document.getElementById('agg'),aggT=null,aggVisto=false;
function aggStato(x){var m=document.getElementById('msg');
 if(x.stato==='in corso'){aggB.disabled=true;aggVisto=true;m.innerHTML='<div class="snack">Aggiorno l\'indice in sottofondo: '+x.fatti+' di '+x.totale+' registri. Puoi continuare a usare il sito.</div>';
  clearTimeout(aggT);aggT=setTimeout(function(){fetch('/archivio/aggiorna.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(aggStato)},3000)}
 else{aggB.disabled=false;if(x.stato==='fatto'&&aggVisto){m.innerHTML='<div class="snack">'+ELP.esc(x.messaggio)+'</div>';aggVisto=false;carica()}}}
aggB.onclick=function(){aggVisto=true;ELP.post('/archivio/aggiorna.json',{}).then(aggStato)};
fetch('/archivio/aggiorna.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(aggStato);
carica();
"""


@login_required
def archivio(request):
    corpo = (
        '<div class="col"><div class="row wrap" style="align-items:baseline"><h1>Archivio</h1><span class="muted small" id="stat"></span></div>'
        '<div id="msg"></div>'
        '<form class="card row wrap" id="cerca"><div class="search-field"><span class="ms">search</span>'
        '<input id="q" placeholder="Cognome e nome (trova anche le varianti)" autofocus></div>'
        '<button class="btn btn-f" type="submit">Cerca</button><span class="grow"></span>'
        '<button class="btn btn-t" type="button" id="agg"><span class="ms">sync</span>Aggiorna indice</button>'
        '<a class="btn btn-f" id="xls" href="/archivio/excel/"><span class="ms">download</span>Excel</a></form>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted" id="var"></span>'
        '<span class="muted">· titolo = ordina · ▾ = filtro · riga = dettagli e correzione</span></div>'
        '<div class="card flat" id="tab"></div></div>')
    return guscio(request, 'Archivio', 'archivio', corpo, ARCHIVIO_JS)


def _persone(e):
    rel = {}
    for r in e.relazioni.all():
        rel.setdefault((r.ruolo, r.ordine), r.persona)
    return rel


@login_required
def archivio_dati(request):
    ev, varianti = _cerca(request.user, request.GET.get('q', ''), '', '', '')
    righe = []
    for e in ev.select_related('fonte').prefetch_related('relazioni__persona').order_by('anno', 'data', 'numero_atto')[:5000]:
        rel = _persone(e)
        pr = rel.get(({'Nascita': 'Neonato', 'Morte': 'Defunto'}.get(e.tipo, 'Coniuge'), 1))
        pd, co = rel.get(('Padre', 1)), rel.get(('Coniuge', 2))
        f = e.fonte
        righe.append({'id': e.pk, 'tipo': e.tipo, 'data': _data(e),
                      'cognome': pr.cognome if pr else '', 'nome': pr.nomi if pr else '',
                      'padre': f'{pd.cognome} {pd.nomi}'.strip() if pd else '',
                      'conCognome': co.cognome if co else '', 'conNome': co.nomi if co else '',
                      'comune': f.comune, 'foglio': e.foglio or '', 'atto': e.numero_atto or '',
                      'documento': f.registro, 'pagina': f'p.{f.pagina} · {f.tipo_pagina}'.rstrip(' ·'), 'note': e.avvisi})
    stat = ' · '.join(f'{d["tipo"]} {d["n"]}' for d in _eventi(request.user).values('tipo').annotate(n=Count('pk')).order_by('tipo'))
    return JsonResponse({'righe': righe, 'varianti': varianti[:40], 'stat': stat or 'archivio vuoto: premi «Aggiorna indice»'})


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
t0 = time.time()
n = [0]
def log(*a):
    n[0] += 1
    cache.set(K, {'stato': 'in corso', 'fatti': n[0], 'totale': len(docs), 'inizio': t0}, 86400)
try:
    c, m, r = aggiorna(docs, log=log)
    msg = f"Indice aggiornato in {time.time() - t0:.0f} s: {c} eventi creati o aggiornati, {m} corretti a mano lasciati com'erano, {r} rimossi."
except Exception as e:
    msg = f'Errore durante l aggiornamento: {type(e).__name__}: {e}'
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


def _evento_json(request, e):
    from core.models import LineTranscription
    from .models import RUOLI
    ids = _righe_evento(e)
    testi = {}
    for lt in (LineTranscription.objects.filter(line_id__in=ids).exclude(content='')
               .select_related('transcription').only('line_id', 'content', 'transcription__name')):
        testi.setdefault(lt.transcription.name, {})[lt.line_id] = lt.content
    unisci = lambda d: ' | '.join(d.get(i, '') for i in ids if d.get(i))
    nomi = sorted(testi, key=priorita, reverse=True)
    uso = nomi[0] if nomi else ''
    claude = unisci(testi['Claude']) if 'Claude' in testi else None
    tr = []
    for n in nomi:
        t = unisci(testi[n])
        err = ('riferimento' if n == 'Claude' else 'Claude non l\'ha letta' if claude is None
               else f'{100 * _lev(t, claude) / max(1, len(claude)):.1f}%'.replace('.', ','))
        tr.append({'nome': n, 'testo': t, 'err': err, 'uso': n == uso})
    f = e.fonte
    rel = e.relazioni.select_related('persona').order_by('ruolo', 'ordine')
    return {
        'evento': {'id': e.pk, 'titolo': f'{e.tipo} · {_data(e)}', 'doc': f.registro, 'pag': f.pagina or '',
                   'tipoPagina': f.tipo_pagina, 'foglio': e.foglio or '', 'atto': e.numero_atto or '',
                   'stato': 'corretto a mano' if e.corretto_a_mano else 'automatico',
                   'editor': f'/document/{f.documento_id}/part/{f.parte_id}/edit/' if f.parte_id else ''},
        'trascrizioni': tr, 'testoUso': unisci(testi[uso]) if uso else '', 'manuale': _manuale(request.user),
        'persone': [{'id': r.persona.pk, 'ruolo': r.ruolo + (f' {r.ordine}' if r.ordine > 1 else ''), 'cognome': r.persona.cognome,
                     'nomi': r.persona.nomi, 'eta': r.persona.eta, 'professione': r.persona.professione} for r in rel],
        'ruoli': RUOLI}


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
    righe = dict(Line.objects.filter(document_part__document=doc).values_list('document_part').annotate(n=Count('pk')))
    tr = {}
    for x in (LineTranscription.objects.filter(line__document_part__document=doc).exclude(content='')
              .values('line__document_part', 'transcription__name').annotate(n=Count('pk'), c=Avg('avg_confidence'))):
        tr.setdefault(x['line__document_part'], {})[x['transcription__name']] = (x['n'], x['c'])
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
        '<div class="col"><div class="row wrap"><h1>Documenti</h1><span class="muted small" id="tot"></span><span class="grow"></span>'
        '<button class="chip" id="ant"><span class="ms">visibility_off</span>Mostra anteprima</button>'
        '<a class="btn btn-f" href="/projects/"><span class="ms">upload</span>Nuovo documento</a></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· titolo = ordina · ▾ = filtro · riga = pagine del registro</span></div>'
        '<div class="card flat" id="tab"></div></div>')
    js = r"""
var COLS=[{k:'n',n:'N.',cls:'num'},{k:'nome',n:'Registro',cls:'p'},{k:'tipo',n:'Tipo'},{k:'forma',n:'Forma'},{k:'comune',n:'Comune'},{k:'anni',n:'Anni'},
 {k:'pagine',n:'Pagine',cls:'num'},{k:'utili',n:'Pagine utili',cls:'num'},{k:'claude',n:'Lette da Claude',cls:'num'},{k:'conf',n:'Confidenza media',cls:'num'},
 {k:'eventi',n:'Eventi indicizzati',cls:'num'},{k:'modello',n:'Trascrizione'}];
var box=document.getElementById('tab'),tab=new ElTab(box,{cols:COLS,ordina:'nome',conta:document.getElementById('conta'),clic:function(r){location.href='/documenti/'+r.id+'/'}});
new ElAnteprima(box,document.getElementById('ant'),function(i){var r=tab.righe[i];return{src:r.anteprima?'/anteprima/'+r.anteprima+'.jpg':'',testo:r.nome+' · frontespizio'}});
fetch('/documenti/dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){document.getElementById('tot').textContent=d.righe.length+' registri · '+d.pagine+' pagine';tab.dati(d.righe)});
"""
    return guscio(request, 'Documenti', 'documenti', corpo, js)


@login_required
def documenti_dati(request):
    from .models import Fonte
    eventi = dict(Evento.objects.filter(fonte__documento__in=_documenti(request.user))
                  .values_list('fonte__documento').annotate(n=Count('pk')))
    righe, tot = [], 0
    for i, doc in enumerate(_documenti(request.user).order_by('name'), 1):
        parti = list(doc.parts.order_by('order').values_list('pk', flat=True))
        tot += len(parti)
        _, tr = _statistiche(doc)
        tipi = _tipi_pagina(doc)
        tutti = {}
        for d in tr.values():
            for n, (k, c) in d.items():
                a = tutti.setdefault(n, [0, 0.0, 0])
                a[0] += k
                if c is not None:
                    a[1] += c * k
                    a[2] += k
        kr = [n for n in tutti if n.startswith('kraken:')]
        ultimo = max(kr, key=_ver) if kr else ''
        conf = (tutti[ultimo][1] / tutti[ultimo][2]) if ultimo and tutti[ultimo][2] else None
        front = next((p for p in parti if tipi.get(p) == 'Frontespizio'), parti[1] if len(parti) > 1 else (parti[0] if parti else None))
        info = info_registro(doc.name)
        righe.append({'id': doc.pk, 'n': i, 'nome': doc.name, 'tipo': TIPO_DOC.get(info['tipo'], ''), 'forma': _forma(doc.name),
                      'comune': info['comune'], 'anni': info['anni'], 'pagine': len(parti),
                      'utili': sum(1 for p in parti if tipi.get(p) not in NON_UTILI),
                      'claude': sum(1 for d in tr.values() if 'Claude' in d),
                      'conf': f'{100 * conf:.1f}%'.replace('.', ',') if conf is not None else '',
                      'eventi': eventi.get(doc.pk, '') or '', 'modello': ultimo, 'anteprima': front})
    return JsonResponse({'righe': righe, 'pagine': tot})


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
        '<div class="col"><div class="row wrap"><a class="btn btn-o btn-s" href="/documenti/"><span class="ms">folder_open</span>Documenti</a><span class="muted">›</span>'
        f'<b>{doc.name}</b><span class="pill">{TIPO_DOC.get(info["tipo"], "")}</span><span class="pill">{_forma(doc.name)}</span><span class="pill">{info["anni"]}</span>'
        '<span class="grow"></span><button class="chip" id="ant"><span class="ms">visibility_off</span>Mostra anteprima</button>'
        f'<a class="btn btn-o" href="/document/{doc.pk}/edit/"><span class="ms">edit</span>Descrizione</a>'
        f'<a class="btn btn-f" href="/document/{doc.pk}/images/"><span class="ms">upload</span>Carica pagine</a></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· riga = apri la pagina nell\'editor (con avanti e indietro)</span></div>'
        '<div class="card flat" id="tab"></div></div>')
    js = r"""
var COLS=[{k:'n',n:'Pagina',cls:'num b'},{k:'tipo',n:'Tipo pagina'},{k:'righe',n:'Righe',cls:'num'},{k:'uso',n:'Trascrizione in uso'},{k:'conf',n:'Confidenza',cls:'num'},
 {k:'claude',n:'Letta da Claude'},{k:'manuale',n:'Corretta a mano'},{k:'eventi',n:'Eventi',cls:'num'}];
var box=document.getElementById('tab'),tab=new ElTab(box,{cols:COLS,ordina:'n',conta:document.getElementById('conta'),clic:function(r){location.href=r.editor}});
new ElAnteprima(box,document.getElementById('ant'),function(i){var r=tab.righe[i];return{src:'/anteprima/'+r.id+'.jpg',testo:'pagina '+r.n+(r.tipo?' · '+r.tipo:'')}});
fetch('dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){tab.dati(d.righe)});
"""
    return guscio(request, doc.name, 'documenti', corpo, js)


@login_required
def pagine_dati(request, pk):
    from .models import Fonte
    doc = _doc(request, pk)
    righe_n, tr = _statistiche(doc)
    tipi = _tipi_pagina(doc)
    eventi = dict(Evento.objects.filter(fonte__parte__document=doc).values_list('fonte__parte').annotate(n=Count('pk')))
    out = []
    for p in doc.parts.order_by('order').only('pk', 'order'):
        d = tr.get(p.pk, {})
        uso = max(d, key=priorita) if d else ''
        c = _conf(d)
        out.append({'id': p.pk, 'n': p.order + 1, 'tipo': tipi.get(p.pk, ''), 'righe': righe_n.get(p.pk, 0), 'uso': uso,
                    'conf': f'{100 * c:.1f}%'.replace('.', ',') if c is not None else '',
                    'claude': 'sì' if 'Claude' in d else '', 'manuale': 'sì' if any(n.startswith(PREFISSO_MANUALE) for n in d) else '',
                    'eventi': eventi.get(p.pk, '') or '', 'editor': f'/document/{doc.pk}/part/{p.pk}/edit/'})
    return JsonResponse({'righe': out})


@login_required
def anteprima(request, part_pk):
    from core.models import DocumentPart
    try:
        part = DocumentPart.objects.select_related('document').get(pk=part_pk, document__in=_documenti(request.user))
    except DocumentPart.DoesNotExist:
        raise Http404
    chiave = f'elparet:anteprima:{part.pk}'
    dati = cache.get(chiave)
    if dati is None:
        from PIL import Image
        with part.image.open('rb') as f:
            im = Image.open(f)
            im.draft('RGB', (600, 800))
            im = im.convert('RGB')
            im.thumbnail((300, 420))
            buf = io.BytesIO()
            im.save(buf, 'JPEG', quality=72)
        dati = buf.getvalue()
        cache.set(chiave, dati, 60 * 60 * 24 * 7)
    resp = HttpResponse(dati, content_type='image/jpeg')
    resp['Cache-Control'] = 'private, max-age=86400'
    return resp


# ---------------------------------------------------------------- Lavori in corso
@login_required
def lavori(request):
    corpo = (
        '<div class="col"><h1>Lavori in corso</h1>'
        '<div class="card flat"><table><thead><tr><th>In corso</th><th>In coda</th><th>Fatti</th><th>Errori</th><th>Avanzamento</th><th>Fine stimata</th>'
        '<th>Segmentazione e trascrizione su</th><th>Prossimi lavori</th></tr></thead><tbody><tr>'
        '<td class="num b" id="l-c"></td><td class="num b" id="l-q"></td><td class="num b" id="l-f"></td><td class="num b" id="l-e"></td>'
        '<td style="min-width:150px"><div class="row"><div class="prog"><div id="l-bar" style="width:0"></div></div><span id="l-p"></span></div></td>'
        '<td id="l-eta"></td><td><select id="gpu"><option value="auto">automatico</option><option value="gpu">sempre scheda video</option>'
        '<option value="cpu">sempre processore</option></select></td><td class="wr muted" id="gpu-i"></td></tr></tbody></table></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· aggiornamento ogni 3 secondi</span></div>'
        '<div class="card flat" id="tab"></div></div>')
    js = r"""
var COLS=[{k:'stato',n:'Stato'},{k:'nome',n:'Lavoro',cls:'b'},{k:'documento',n:'Documento'},{k:'durata',n:'Durata',cls:'num'},{k:'log',n:'Ultimo messaggio',cls:'muted wr'}];
var tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'n',conta:document.getElementById('conta'),clic:function(){}});
function mmss(s){if(s==null)return '';s=Math.round(s);var m=Math.floor(s/60);return m>=60?Math.floor(m/60)+' h '+(m%60)+' min':m?m+' min '+(s%60)+' s':s+' s'}
function giro(){fetch('/goocr/claude/stato.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 var t=function(i,v){document.getElementById(i).textContent=v};t('l-c',d.in_corso);t('l-q',d.in_coda);t('l-f',d.fatti+' di '+d.totale);t('l-e',d.errori);t('l-p',d.percento+'%');
 document.getElementById('l-bar').style.width=d.percento+'%';
 t('l-eta',d.eta_secondi!=null?'~'+mmss(d.eta_secondi)+' ('+new Date(Date.now()+d.eta_secondi*1000).toLocaleTimeString('it-IT',{hour:'2-digit',minute:'2-digit'})+')':'');
 tab.dati((d.lavori||[]).map(function(l,i){return{id:l.id,n:i,stato:l.stato,nome:l.nome,documento:l.documento,durata:mmss(l.secondi),log:l.log}}))})}
function gpu(m){var o={credentials:'same-origin'};if(m){o.method='POST';o.headers={'Content-Type':'application/json','X-CSRFToken':ELP.csrf()};o.body=JSON.stringify({modo:m})}
 fetch('/goocr/claude/gpu.json',o).then(function(r){return r.json()}).then(function(d){document.getElementById('gpu').value=d.modo;
  document.getElementById('gpu-i').textContent=(d.dispositivo==='cpu'?'processore':'scheda video')+' ('+d.motivo+')'})}
document.getElementById('gpu').onchange=function(){gpu(this.value)};
gpu();giro();setInterval(giro,3000);setInterval(function(){gpu()},15000);
"""
    return guscio(request, 'Lavori in corso', 'lavori', corpo, js)
