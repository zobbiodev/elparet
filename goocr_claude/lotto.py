"""elParet: Progetti e caricamento in massa degli zip di Antenati dal browser.

Gli zip si caricano a pezzi (2 MB) in una cartella del server; poi lotto_antenati.py, avviato in un
processo a parte, crea i documenti con i metadati (le etichette le mette elParet da solo), carica le
pagine, segmenta e trascrive. Il registro del lavoro si legge nella pagina."""
import html
import json
import os
import re
import shutil
import subprocess

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import Http404, JsonResponse

from .archivio import _documenti
from .models import Evento
from .ui import guscio

PEZZO = 2 * 1024 * 1024


def _cartella(user):
    d = os.path.join(settings.MEDIA_ROOT, 'elparet_lotto', str(user.pk))
    os.makedirs(d, exist_ok=True)
    return d


def condividi_comune_nuovo(pk):
    """Un comune appena creato (anche dall'importazione, che lo crea con l'utente che la avvia) si condivide con chi vede già
    tutti gli altri comuni: prima restava visibile solo a chi l'aveva creato (Provaglio d'Iseo, 17/12/2026)."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q
    from core.models import Project
    p = Project.objects.filter(pk=pk).first()
    if p is None:
        return
    altri = Project.objects.exclude(pk=pk)
    n = altri.count()
    if not n:
        return
    for u in get_user_model().objects.filter(is_active=True).exclude(pk=p.owner_id):
        if altri.filter(Q(owner=u) | Q(shared_with_users=u) | Q(shared_with_groups__user=u)).distinct().count() == n:
            p.shared_with_users.add(u)


def chiudi_lotti_orfani():
    """Le voci «lotto» ancora «in corso» quando nessuno script di importazione gira più: il processo è finito senza chiuderle
    (riavvio del servizio, spegnimento del PC). Si chiudono come «interrotto»; quelle appena aperte (2 minuti) si lasciano stare."""
    import datetime
    from django.utils import timezone
    from .models import Lavoro
    base = os.path.join(settings.MEDIA_ROOT, 'elparet_lotto')
    for u in (os.listdir(base) if os.path.isdir(base) else []):
        try:
            pid = int(open(os.path.join(base, u, 'lotto.pid')).read().strip())
            with open(f'/proc/{pid}/stat') as s:
                if s.read().split(') ', 1)[1][:1] != 'Z':
                    return 0                           # un'importazione gira: le sue voci sono vere
        except Exception:
            continue
    return Lavoro.objects.filter(tipo='lotto', stato='in_corso', inizio__lt=timezone.now() - datetime.timedelta(minutes=2)).update(
        stato='interrotto', fine=timezone.now(), messaggio='Chiuso da solo: lo script di importazione non era più in funzione.')


def _progetti(user):
    from django.db.models import Q
    from core.models import Project
    pids = set(_documenti(user).values_list('project_id', flat=True))
    q = Q(pk__in=pids)
    if hasattr(Project, 'owner'):
        q |= Q(owner=user)
    return Project.objects.filter(q).distinct().order_by('name')


# ---------------------------------------------------------------- Progetti
@login_required
def progetti(request):
    corpo = (
        '<div class="col"><div class="row wrap"><h1>Comuni</h1><span class="grow"></span>'
        '<a class="btn btn-o" href="/projects/"><span class="ms">add</span>Nuovo comune</a>'
        '<a class="btn btn-f" href="/lotto/"><span class="ms">upload</span>Carica un lotto di zip Antenati</a></div>'
        '<div class="row wrap small"><span id="conta"></span><span class="muted">· riga = registri del comune · ☐ = scegli per unire · '
        '<span class="ms" style="font-size:inherit">edit</span> = rinomina</span><span class="grow"></span><span id="unisci"></span></div>'
        '<div class="card flat" id="tab"></div>'
        '<div class="small muted">Pulizia dopo la segmentazione (spenta di base), vale anche quando risegmenti dall\'editor: '
        '<b>Ritagli</b> = toglie le righe fuori dal riquadro salvato quando hai usato «Ritaglia» o «Togli le righe della pagina accanto»; '
        '<b>Strisce</b> = riconosce da sola la colonna della pagina accanto e la toglie. Quello che viene tolto è scritto nel resoconto del lavoro di segmentazione.</div>'
        '<div id="msg"></div></div>')
    js = r"""
var E=ELP.esc,msg=document.getElementById('msg'),un=document.getElementById('unisci');
function sw(r,k){return '<label class="small" style="cursor:pointer;display:inline-flex;align-items:center;gap:4px;line-height:1"><input type="checkbox" style="margin:0" data-op="'+k+'"'+(r[k]?' checked':'')+(r.mio?'':' disabled')+'> '+(r[k]?'accesa':'spenta')+'</label>'}
function pri(r){var o=['normale','alta','massima'];var h='<span style="display:inline-flex;border:1px solid #9aa0a6;border-radius:14px;overflow:hidden">';o.forEach(function(x){var on=r.priorita===x;h+='<button type="button" data-op="priorita" data-val="'+x+'"'+(r.mio?'':' disabled')+' style="border:0;padding:3px 10px;font:12px Roboto,system-ui,sans-serif;cursor:'+(r.mio?'pointer':'default')+';background:'+(on?'#d3e3fd':'#fff')+';color:'+(on?'#041e49':'#3c4043')+';font-weight:'+(on?'600':'400')+'">'+x+'</button>'});return h+'</span>'}
var COLS=[{k:'nome',n:'Comune',cls:'p'},{k:'priorita',n:'Priorità',html:pri},{k:'documenti',n:'Registri',cls:'num'},{k:'pagine',n:'Pagine',cls:'num'},{k:'segmentate',n:'Segmentate',cls:'num'},{k:'trascritte',n:'Trascritte',cls:'num'},{k:'corrette',n:'Corrette a mano',cls:'num'},{k:'eventi',n:'Eventi indicizzati',cls:'num'},
 {k:'nritagli',n:'Riquadri salvati',cls:'num'},{k:'ritagli_t',n:'Ritagli',html:function(r){return sw(r,'ritagli')}},{k:'strisce_t',n:'Strisce',html:function(r){return sw(r,'strisce')}}];
var tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'nome',conta:document.getElementById('conta'),scelta:true,
 azioni:function(r){return r.mio?'<button class="icon-btn" data-azione="nome" title="Rinomina" style="width:22px;height:22px"><span class="ms" style="font-size:16px">edit</span></button>':''},
 azione:function(a,r){if(a!=='nome')return;var n=prompt('Nuovo nome del comune «'+r.nome+'» (vale anche per la colonna Comune dell\'archivio):',r.nome);if(!n||n===r.nome)return;
  ELP.post('/progetti/modifica.json',{id:r.id,nome:n}).then(fine)},
 cambio:function(sc){if(sc.length<2){un.innerHTML=sc.length?'<span class="muted">scegline almeno 2 per unirli</span>':'';return}
  un.innerHTML='Unisci '+sc.length+' comuni in <select id="dest">'+sc.map(function(r){return '<option value="'+r.id+'">'+E(r.nome)+'</option>'}).join('')+'</select> <button class="btn btn-f btn-s" id="vai-un"><span class="ms">merge</span>Unisci</button>';
  document.getElementById('vai-un').onclick=function(){var d=+document.getElementById('dest').value,dn=sc.find(function(r){return r.id===d}),alt=sc.filter(function(r){return r.id!==d});
   var nd=alt.reduce(function(t,r){return t+r.documenti},0);
   if(!confirm('Spostare '+nd+' registri da '+alt.map(function(r){return '«'+r.nome+'»'}).join(', ')+' in «'+dn.nome+'»?\nIl nome del comune nell\'archivio diventa quello di destinazione. I comuni svuotati vengono eliminati (i registri no). Non si torna indietro con un clic.'))return;
   ELP.post('/progetti/unisci.json',{ids:sc.map(function(r){return r.id}),dest:d}).then(function(x){tab.scelti={};un.innerHTML='';fine(x)})}},
 clic:function(r){location.href='/documenti/?progetto='+r.id}});
document.getElementById('tab').addEventListener('click',function(e){var b=e.target.closest('button[data-op="priorita"]');if(!b||b.disabled)return;e.stopPropagation();var r=tab.righe[+b.closest('tr').dataset.i];ELP.post('/progetti/modifica.json',{id:r.id,priorita:b.dataset.val}).then(fine)},true);
document.getElementById('tab').addEventListener('change',function(e){var t=e.target;if(!t.dataset.op)return;var r=tab.righe[+t.closest('tr').dataset.i],o={id:r.id};o[t.dataset.op]=t.type==='checkbox'?t.checked:t.value;
 ELP.post('/progetti/modifica.json',o).then(fine)});
function fine(x){if(x&&x.messaggio)msg.innerHTML='<span class="snack">'+E(x.messaggio)+'</span>';carica()}
function carica(){fetch('/progetti/dati.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 d.righe.forEach(function(r){r.ritagli_t=r.ritagli?'accesa':'spenta';r.strisce_t=r.strisce?'accesa':'spenta'});tab.dati(d.righe)})}
carica();
"""
    return guscio(request, 'Comuni', 'documenti', corpo, js)


def allinea_comune(p):
    """La colonna Comune dell'archivio prende il nome del comune (progetto): dopo rinomina, unione o caricamento.
    Restituisce quante pagine sono state corrette."""
    from .models import Fonte
    qs = Fonte.objects.filter(documento__project=p).exclude(comune=p.name)
    vecchi = set(qs.values_list('comune', flat=True))
    if not vecchi:
        return 0
    n = qs.update(comune=p.name)
    Evento.objects.filter(fonte__documento__project=p, luogo__in=vecchi).update(luogo=p.name)
    from django.core.cache import cache
    try:
        cache.delete_pattern('elparet:statistiche:*')
    except Exception:
        pass
    return n


def _mio(p, user):
    return user.is_superuser or getattr(p, 'owner_id', None) == user.pk


def aggiorna_progetti_cache():
    """Ricalcola l'elenco dei comuni per ogni utente attivo e lo mette in cache per dieci minuti (lo chiama il worker ogni minuto)."""
    from django.core.cache import cache
    from users.models import User
    n = 0
    for u in User.objects.filter(is_active=True):
        cache.set(f'progetti:dati:{u.pk}', _costruisci_progetti(u), 600)
        n += 1
    return n


@login_required
def progetti_dati(request):
    """Elenco dei comuni. Il conteggio pesa su milioni di righe: il risultato resta in cache un minuto per utente."""
    from django.core.cache import cache
    chiave = f'progetti:dati:{request.user.pk}'
    dati = cache.get(chiave)
    if dati is None:
        dati = _costruisci_progetti(request.user)
        cache.set(chiave, dati, 600)
    return JsonResponse(dati)


def _costruisci_progetti(user):
    from core.models import DocumentPart
    from .models import OpzioniProgetto, Ritaglio
    docs = _documenti(user)
    nd = dict(docs.values_list('project_id').order_by().annotate(n=Count('pk', distinct=True)))
    npg = dict(DocumentPart.objects.filter(document__in=docs).values_list('document__project_id').order_by().annotate(n=Count('pk', distinct=True)))
    nev = dict(Evento.objects.filter(fonte__documento__in=docs).values_list('fonte__documento__project_id').order_by().annotate(n=Count('pk', distinct=True)))
    nrit = dict(Ritaglio.objects.filter(parte__document__in=docs).values_list('parte__document__project_id').order_by().annotate(n=Count('pk', distinct=True)))
    from .editor import conteggi_comuni
    flusso = conteggi_comuni(user)
    op = {o.progetto_id: o for o in OpzioniProgetto.objects.all()}
    for p in _progetti(user):          # nomi del comune uguali ovunque nell'archivio
        allinea_comune(p)
    righe = [{'id': p.pk, 'nome': p.name, 'documenti': nd.get(p.pk, 0), 'pagine': npg.get(p.pk, 0), 'eventi': nev.get(p.pk, '') or '',
              'nritagli': nrit.get(p.pk, '') or '', 'segmentate': flusso.get(p.pk, {}).get('segmentate', 0),
              'trascritte': flusso.get(p.pk, {}).get('trascritte', 0), 'corrette': flusso.get(p.pk, {}).get('corrette', 0),
              'ritagli': bool(op.get(p.pk) and op[p.pk].ritagli),
              'strisce': bool(op.get(p.pk) and op[p.pk].strisce), 'priorita': op[p.pk].priorita if op.get(p.pk) else 'normale',
              'mio': _mio(p, user)}
             for p in _progetti(user)]
    return {'righe': righe}


@login_required
def progetti_modifica(request):
    """Rinomina un progetto o accende/spegne la pulizia dopo la segmentazione."""
    if request.method != 'POST':
        raise Http404
    from .ritagli import imposta
    d = json.loads(request.body or '{}')
    p = _progetti(request.user).filter(pk=int(d.get('id', 0))).first()
    if not p or not _mio(p, request.user):
        return JsonResponse({'messaggio': 'Comune non trovato o non tuo.'}, status=403)
    if 'nome' in d:
        nome = (d['nome'] or '').strip()[:500]
        if not nome:
            return JsonResponse({'messaggio': 'Il nome non può essere vuoto.'})
        vecchio, p.name = p.name, nome
        p.save()
        allinea_comune(p)
        return JsonResponse({'messaggio': f'«{vecchio}» ora si chiama «{nome}».'})
    if 'priorita' in d:
        o = imposta(p.pk, priorita=d['priorita'])
        return JsonResponse({'messaggio': f'«{p.name}»: priorità {o.priorita}. Le pagine in attesa di questo comune passano avanti.'})
    o = imposta(p.pk, **{k: d[k] for k in ('ritagli', 'strisce') if k in d})
    acc = [n for n, v in (('ritagli', o.ritagli), ('strisce', o.strisce)) if v]
    return JsonResponse({'messaggio': f'«{p.name}»: pulizia dopo la segmentazione ' + (('accesa per ' + ' e '.join(acc)) if acc else 'spenta') + '.'})


def unisci(user, ids, dest_pk):
    """Sposta tutti i registri dei progetti ids in dest_pk (etichette e condivisioni comprese) ed elimina i progetti svuotati."""
    from django.db import transaction
    from core.models import Document
    try:
        from core.models import DocumentTag
    except ImportError:
        DocumentTag = None
    progetti = {p.pk: p for p in _progetti(user).filter(pk__in=ids)}
    dest = progetti.get(dest_pk)
    if not dest or len(progetti) < 2 or not all(_mio(p, user) for p in progetti.values()):
        return 'Servono almeno 2 comuni tuoi, compreso quello di destinazione.'
    spostati = tolti = 0
    with transaction.atomic():
        for p in progetti.values():
            if p.pk == dest.pk:
                continue
            for rel in ('shared_with_users', 'shared_with_groups'):
                if hasattr(p, rel):
                    getattr(dest, rel).add(*getattr(p, rel).all())
            for doc in Document._base_manager.filter(project=p):
                vecchie = list(doc.tags.all()) if DocumentTag and hasattr(doc, 'tags') else []
                doc.project = dest
                doc.save(update_fields=['project'])
                for t in vecchie:
                    if t.project_id != dest.pk:
                        nuova, _ = DocumentTag.objects.get_or_create(project=dest, name=t.name,
                                                                     defaults={'color': getattr(t, 'color', None) or '#888888'})
                        doc.tags.remove(t)
                        doc.tags.add(nuova)
                spostati += 1
            if not Document._base_manager.filter(project=p).exists():
                p.delete()
                tolti += 1
        allinea_comune(dest)
    return f'Spostati {spostati} registri in «{dest.name}»; eliminati {tolti} comuni vuoti.'


@login_required
def progetti_unisci(request):
    if request.method != 'POST':
        raise Http404
    d = json.loads(request.body or '{}')
    return JsonResponse({'messaggio': unisci(request.user, [int(x) for x in d.get('ids', [])], int(d.get('dest', 0)))})


# ---------------------------------------------------------------- Lotto di zip
def _stato_lotto(user):
    d = _cartella(user)
    log = os.path.join(d, 'lotto.log')
    righe = []
    if os.path.exists(log):
        with open(log, encoding='utf-8', errors='replace') as f:
            righe = f.read().splitlines()[-200:]
    pid = None
    try:
        pid = int(open(os.path.join(d, 'lotto.pid')).read().strip())
        os.kill(pid, 0)
        with open(f'/proc/{pid}/stat') as s:          # un processo finito ma non raccolto ("zombie") non conta
            attivo = s.read().split(') ', 1)[1][:1] != 'Z'
    except Exception:
        attivo = False
    if not attivo:
        chiudi_lotti_orfani()
    from .lotto_antenati import analizza, elementi
    zips = []
    for percorso in elementi(d):
        nome = os.path.basename(percorso)
        if nome:
            info = analizza(nome) or {}
            m = info.get('metadati', {})
            mb_tot = (sum(os.path.getsize(os.path.join(percorso, f)) for f in os.listdir(percorso)) if os.path.isdir(percorso) else os.path.getsize(percorso)) / 1048576
            zips.append({'id': nome, 'file': nome, 'mb': round(mb_tot, 1),
                         'registro': info.get('nome', '(nome non riconosciuto: verrà saltato)'), 'tipo': m.get('Tipo', ''),
                         'anni': m.get('Anni', ''), 'comune': m.get('Comune', ''), 'pagine': info.get('pagine', '')})
    try:
        coda = len(json.load(open(os.path.join(d, 'lotto_coda.json'), encoding='utf-8')))
    except (OSError, ValueError):
        coda = 0
    return {'attivo': attivo, 'log': righe, 'zip': zips, 'coda': coda}


@login_required
def lotto(request):
    from core.models import OcrModel
    progetti = ''.join(f'<option>{html.escape(p.name)}</option>' for p in _progetti(request.user)) + '<option value="">＋ nuovo comune…</option>'
    modelli = ''.join(f'<option>{html.escape(m.name)}</option>' for m in OcrModel.objects.filter(job=OcrModel.MODEL_JOB_RECOGNIZE)
                      .for_user_read(request.user).exclude(file='').order_by('-pk'))
    corpo = (
        '<div class="col"><div class="row wrap"><a class="btn btn-o btn-s" href="/progetti/"><span class="ms">location_city</span>Comuni</a>'
        '<span class="muted">›</span><h1>Carica un lotto di zip Antenati</h1></div>'
        '<div class="card flat" style="display:grid;grid-template-columns:max-content max-content 1fr;gap:8px 14px;align-items:center;padding:10px 12px">'
        '<div class="b">1. File</div><div><input type="file" id="file" accept=".zip" multiple></div>'
        '<div class="wr muted small">Scegli tutti gli zip insieme (Ctrl+A nella cartella). Il nome deve essere come quello di Antenati, '
        'es. Sale_con_Marasino_1808_Morti_pag1-43.zip: da lì vengono comune, anni, tipo e indice.</div>'
        f'<div class="b">2. Comune</div><div><select id="prog">{progetti}</select> <input id="prog-n" placeholder="nome del nuovo comune" style="display:none"></div>'
        '<div class="wr muted small">«＋ nuovo comune…» in fondo all\'elenco per crearne uno. Scrivilo come vuoi vederlo in archivio, es. Sale Marasino.</div>'
        f'<div class="b">3. Modello</div><div><select id="mod">{modelli}</select></div><div class="wr muted small">Per la trascrizione dopo la segmentazione (solo righe).</div>'
        '<div class="b">4. Opzioni</div><div><label><input type="checkbox" id="ind"> solo gli indici</label> · registri in segmentazione insieme '
        '<input id="fin" value="0" size="2" style="width:48px"><br><label><input type="checkbox" id="str"> togli le strisce della pagina accanto dopo la segmentazione</label></div>'
        '<div class="wr muted small">0 = tutti insieme (li mette tutti in coda, li vedi in Lavori in corso). Gli indici vengono comunque fatti per primi. '
        'La pulizia delle strisce resta accesa per il comune (la spegni in Comuni).</div>'
        '<div class="b">5. Carica</div><div><button class="btn btn-f" id="vai"><span class="ms">upload</span>Carica gli zip sul server</button> '
        '<button class="btn btn-o btn-s" id="svuota">Svuota la cartella</button></div>'
        '<div class="wr muted small">Solo il trasferimento dal PC al server (si vede nella colonna Caricamento). Non avvia niente.</div>'
        '<div class="b">6. Avvia</div><div><button class="btn btn-f" id="riprendi"><span class="ms">play_arrow</span>Avvia</button> <span id="coda" class="small muted"></span></div>'
        '<div class="wr muted small">Fase 1: crea tutti i registri e carica le pagine; ogni zip importato per intero viene cancellato. '
        'Fase 2: segmentazione e poi trascrizione. Se si ferma, «Avvia» riprende da dove era (anche senza zip).</div>'
        '<div class="b">7. Recupera</div><div><button class="btn btn-f" id="recupera"><span class="ms">auto_fix_high</span>Segmenta e trascrivi quello che manca</button> '
        '<label class="small"><input type="checkbox" id="solocom"> solo il comune del passo 2</label></div>'
        '<div class="wr muted small">Non serve nessuno zip: guarda i documenti già sul server e segmenta e trascrive (modello del passo 3) '
        'le pagine mai segmentate o mai trascritte, indici per primi. Le pagine già fatte o in corso non si toccano.</div>'
        '<div></div><div id="msg" class="wr" style="grid-column:2 / 4"></div>'
        '</div>'
        '<div class="row wrap small"><b>Zip sul server</b><span id="conta"></span></div><div class="card flat" id="tab"></div>'
        '<div class="row wrap small"><b>Registro del lavoro</b><span class="muted" id="att"></span></div>'
        '<div class="card flat" id="log" style="max-height:45vh;overflow:auto"></div></div>')
    js = r"""
var PEZZO=%PEZZO%,E=ELP.esc,msg=document.getElementById('msg');
var COLS=[{k:'file',n:'File'},{k:'mb',n:'MB',cls:'num'},{k:'registro',n:'Registro'},{k:'comune',n:'Comune'},{k:'tipo',n:'Tipo'},{k:'anni',n:'Anni'},{k:'pagine',n:'Pagine',cls:'num'},{k:'caricato',n:'Caricamento',cls:'num'}];
var tab=new ElTab(document.getElementById('tab'),{cols:COLS,ordina:'file',conta:document.getElementById('conta'),clic:function(){}}),prog={};
/* registro del lavoro: righe nell'ordine del file (colonna #), tutte disegnate (sono al massimo 200) */
var logTab=new ElTab(document.getElementById('log'),{cols:[{k:'n',n:'#',cls:'num muted'},{k:'ora',n:'Ora'},{k:'messaggio',n:'Messaggio',cls:'wr'}],ordina:'n',blocco:1000,clic:function(){}});
var selP=document.getElementById('prog'),nuovoP=document.getElementById('prog-n');
try{var u=localStorage.getItem('elp_lotto_prog');if(u&&[].some.call(selP.options,function(o){return o.value===u}))selP.value=u}catch(e){}
function vediP(){nuovoP.style.display=selP.value===''?'':'none';if(selP.value==='')nuovoP.focus()}selP.onchange=function(){vediP();try{localStorage.setItem('elp_lotto_prog',selP.value)}catch(e){}};vediP();
function progetto(){return selP.value||nuovoP.value.trim()}
function stato(){fetch('/lotto/stato.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 document.getElementById('riprendi').disabled=d.attivo;document.getElementById('recupera').disabled=d.attivo;document.getElementById('vai').disabled=document.getElementById('vai').dataset.occ==='1';
 document.getElementById('coda').textContent=d.attivo?'in corso':(d.zip.length?d.zip.length+' zip da importare':'')+(d.coda?(d.zip.length?' · ':'')+d.coda+' registri importati da finire':'');
 tab.dati(d.zip.map(function(z){z.caricato=prog[z.file]||'sul server';return z}));
 var l=document.getElementById('log'),giu=l.scrollTop+l.clientHeight>=l.scrollHeight-20;
 var err=!d.attivo&&d.log.length&&/Error|Traceback/.test(d.log.slice(-3).join(' '));
 document.getElementById('att').textContent=d.attivo?'· in corso (si aggiorna ogni 5 secondi)':err?'· FERMO PER ERRORE: vedi le ultime righe':'· fermo';
 logTab.dati(d.log.map(function(r,i){var m=r.match(/^\[(\d\d:\d\d:\d\d)\] (.*)$/);return {id:i,n:i+1,ora:m?m[1]:'',messaggio:m?m[2]:r}}));
 if(giu||!l.dataset.v){l.scrollTop=l.scrollHeight;l.dataset.v=1}})}
function invia(f){return new Promise(function(ok,ko){var off=0;
 function giro(){var p=f.slice(off,off+PEZZO);fetch('/lotto/carica.json?nome='+encodeURIComponent(f.name)+'&offset='+off,{method:'POST',credentials:'same-origin',
  headers:{'X-CSRFToken':ELP.csrf(),'Content-Type':'application/octet-stream'},body:p}).then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json()}).then(function(){
   off+=p.size;prog[f.name]=Math.round(100*off/f.size)+'%';msg.innerHTML='<span class="snack">'+E(f.name)+': '+prog[f.name]+'</span>';
   if(off<f.size)giro();else ok()}).catch(ko)}giro()})}
function avvia(){if(!progetto()){msg.textContent='Scrivi il nome del nuovo comune.';return}return ELP.post('/lotto/avvia.json',{progetto:progetto(),modello:document.getElementById('mod').value,
 solo_indici:document.getElementById('ind').checked,strisce:document.getElementById('str').checked,finestra:+document.getElementById('fin').value||0}).then(function(x){msg.innerHTML='<span class="snack">'+E(x.messaggio)+'</span>';stato()})}
document.getElementById('vai').onclick=function(){var fs=[].slice.call(document.getElementById('file').files);if(!fs.length){msg.textContent='Scegli prima gli zip (passo 1).';return}
 var b=this;b.disabled=true;b.dataset.occ='1';var i=0;(function prossimo(){if(i>=fs.length){b.disabled=false;b.dataset.occ='';msg.innerHTML='<span class="snack">'+fs.length+' zip caricati sul server. Ora premi «Avvia» (passo 6).</span>';stato();return}
  invia(fs[i]).then(function(){i++;stato();prossimo()}).catch(function(e){b.disabled=false;b.dataset.occ='';msg.innerHTML='<span class="snack">Errore su '+E(fs[i].name)+': '+E(e.message)+'</span>'})})()};
document.getElementById('riprendi').onclick=avvia;
document.getElementById('recupera').onclick=function(){var so=document.getElementById('solocom').checked;if(so&&!selP.value){msg.textContent='Scegli il comune al passo 2.';return}
 ELP.post('/lotto/avvia.json',{recupera:true,solo_comune:so,progetto:selP.value||'',modello:document.getElementById('mod').value,
  finestra:+document.getElementById('fin').value||0}).then(function(x){msg.innerHTML='<span class="snack">'+E(x.messaggio)+'</span>';stato()})};
document.getElementById('svuota').onclick=function(){if(confirm('Cancellare gli zip caricati sul server? I documenti già creati restano.'))ELP.post('/lotto/svuota.json',{}).then(function(x){msg.innerHTML='<span class="snack">'+E(x.messaggio||'Fatto.')+'</span>';stato()})};
stato();setInterval(stato,5000);
""".replace('%PEZZO%', str(PEZZO))
    return guscio(request, 'Carica lotto', 'documenti', corpo, js)


@login_required
def lotto_carica(request):
    if request.method != 'POST':
        raise Http404
    nome = os.path.basename(request.GET.get('nome', ''))
    if not nome.lower().endswith('.zip') or not re.match(r'^[\w .()\-]+$', nome):
        return JsonResponse({'errore': 'nome non valido'}, status=400)
    off = int(request.GET.get('offset', 0))
    p = os.path.join(_cartella(request.user), nome)
    with open(p, 'r+b' if off and os.path.exists(p) else 'wb') as f:
        f.seek(off)
        f.write(request.body)
        f.truncate()
    return JsonResponse({'ok': True, 'dimensione': os.path.getsize(p)})


@login_required
def lotto_avvia(request):
    if request.method != 'POST':
        raise Http404
    from rest_framework.authtoken.models import Token
    d = json.loads(request.body or '{}')
    st = _stato_lotto(request.user)
    if st['attivo']:
        return JsonResponse({'messaggio': 'Un lotto è già in corso: lo segui qui sotto.'})
    rec = bool(d.get('recupera'))
    if not rec and not st['zip'] and not st['coda']:
        return JsonResponse({'messaggio': 'Niente da fare: nessuno zip sul server e nessun registro da finire.'})
    nome_prog = d.get('progetto') or 'Sale con Marasino'
    nota = ''
    if d.get('strisce') and not rec:
        from .ritagli import imposta
        try:
            p = _progetti(request.user).filter(name=nome_prog).first()
            if not p:
                from core.models import Project
                p = Project.objects.create(name=nome_prog, owner=request.user)
            imposta(p.pk, strisce=True)
            nota = ' Pulizia delle strisce accesa per il comune.'
        except Exception as e:
            nota = f' Pulizia delle strisce NON accesa ({e}): accendila in Comuni.'
    cart = _cartella(request.user)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lotto_antenati.py')
    py = shutil.which('python3') or shutil.which('python') or 'python'
    arg = [py, '-u', script, '--cartella', cart, '--progetto', nome_prog,
           '--modello', d.get('modello', ''), '--finestra', str(max(0, min(999, int(d.get('finestra') or 0))))]
    if rec:
        arg += ['--recupera'] + (['--solo-comune'] if d.get('solo_comune') else [])
    else:
        arg.append('--cancella-zip')
    if d.get('solo_indici') and not rec:
        arg.append('--solo-indici')
    env = dict(os.environ, ELP_TOKEN=Token.objects.get_or_create(user=request.user)[0].key,
               ELP_BASE=os.environ.get('ELP_BASE', 'http://nginx'), ELP_HOST=os.environ.get('ELP_HOST', 'localhost'))
    import shlex
    cmd = ' '.join(shlex.quote(a) for a in arg)
    # sh avvia lo script in sottofondo, scrive il pid ed esce subito: il server web resta libero
    subprocess.run(['sh', '-c', f'nohup {cmd} >>lotto.log 2>&1 & echo $! > lotto.pid'], cwd=cart, env=env,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    if rec:
        return JsonResponse({'messaggio': 'Recupero avviato: cerco i registri con pagine mai segmentate o mai trascritte'
                             + (f' nel comune «{nome_prog}»' if d.get('solo_comune') else ' in tutti i comuni')
                             + ' e li segmento e trascrivo con il modello scelto. Lo segui nel registro qui sotto; puoi chiudere la pagina.'})
    return JsonResponse({'messaggio': f'Lotto avviato: {len(st["zip"])} zip da importare e {st["coda"]} registri da finire, comune «{nome_prog}». '
                                      'Controlla qui sotto che compaiano i registri caricati; poi puoi chiudere la pagina.' + nota})


@login_required
def lotto_stato(request):
    return JsonResponse(_stato_lotto(request.user))


@login_required
def lotto_svuota(request):
    if request.method != 'POST':
        raise Http404
    if _stato_lotto(request.user)['attivo']:
        return JsonResponse({'messaggio': 'Non cancello: il lotto è in corso e sta usando gli zip. Ognuno si cancella da solo appena importato '
                                          '(con questa versione); altrimenti svuota quando il lotto è fermo.'})
    cart = _cartella(request.user)
    n = 0
    for f in os.listdir(cart):
        if f.lower().endswith('.zip'):
            os.remove(os.path.join(cart, f))
            n += 1
    return JsonResponse({'messaggio': f'Cancellati {n} zip dal server. I registri già creati restano.'})
