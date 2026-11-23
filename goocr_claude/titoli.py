"""elParet: titoli di chi firma gli atti (arciprete, curato, parroco, economo, delegato, ufficiale, sindaco…).

Il vocabolario sta nel database (TitoloFirma), non nel codice. Il seme iniziale è in SEME: si inserisce una volta sola.
L'indicizzazione (registra_pagina) conta le parole del vocabolario approvato nelle trascrizioni di ogni pagina, e cerca
candidati nuovi nelle frasi di firma («da me», «p me», «presenza di», «delegato»…). I candidati restano in attesa:
diventano titoli solo quando un umano li approva, perché l'OCR sbaglia. Ogni candidato ha la confidenza media dell'OCR.
Il titolo dominante di un registro (TitoloRegistro) è quello che lo scrittore usa in quel registro, con la sua quota."""
import re
from collections import Counter

SEME = {
    'arciprete': ['arcip'], 'curato': ['curato'], 'parroco': ['parroco'], 'economo': ['economo'],
    'delegato': ['delegat'], 'ufficiale': ['uffic', 'offic'], 'sindaco': ['sindaco'], 'segretario': ['segretario'],
    'notaio': ['notaio'], 'podestà': ['podest'], 'sacerdote': ['sacerd', 'prete'],
}
def semina():
    """Il seme (SEME) non viene più inserito nel database: le parole di base sono cancellate dalla scheda
    perché non derivano da nessuna frase. Resta nel codice solo per proporre il titolo di una frase nuova."""
    return None


def titolo_da_radice(frase):
    """Titolo proposto per una frase, dalla radice di base (SEME, nel codice)."""
    prima = frase.split()[0] if frase.split() else ''
    return next((titolo for titolo, radici in SEME.items() for r in radici if prima.startswith(r)), '')


def vocabolario():
    from .models import TitoloFirma
    return dict(TitoloFirma.objects.filter(stato='approvato').values_list('parola', 'titolo'))


def _pulito(testo):
    t = testo.lower()
    for f in PREFISSI_UFFICIO:
        t = t.replace(f, ' ')          # «delegato dall'ufficiale»: il firmatario è il delegato
    return t


# parole che possono seguire un titolo nella stessa frase («ufficiale dello stato civile»), ma non sono nomi di persona
CONNETTIVI = {'dello', 'della', 'dell', 'dall', 'del', 'dei', 'degli', 'delle', 'di', 'stato', 'civile', 'ufficiale', 'officiale',
              'delegato', 'comune', 'sale', 'marasino', 'con', 'generale', 'regio', 'il', 'la', 'lo', 'parrocchia', 'parrocchiale'}
CODA_NON_TITOLO = {'il', 'la', 'lo', 'di', 'del', 'con', 'e', 'ed', 'a', 'al', 'dell', 'dall', 'della', 'dello'}
RADICI_TITOLO = ['arcip', 'curato', 'parroco', 'economo', 'delegat', 'uffic', 'offic', 'sindaco', 'segretario', 'notaio', 'podest', 'sacerd', 'prete']
_PAROLE = re.compile(r"[a-zà-ù]+", re.IGNORECASE)


def frasi_posizioni(testo):
    """Frasi intere che contengono un titolo, con la posizione nel testo. Il testo può unire più righe (anche di pagine
    diverse): la frase può essere spezzata tra una riga e l'altra. Ritorna [(inizio, frase)]."""
    parole = [(m.start(), m.group(0).lower()) for m in _PAROLE.finditer(testo)]
    out = []
    k = 0
    while k < len(parole):
        if any(parole[k][1].startswith(r) for r in RADICI_TITOLO):
            fine = k + 1
            while fine < len(parole) and fine - k < 6 and parole[fine][1] in CONNETTIVI:
                fine += 1
            while fine > k + 1 and parole[fine - 1][1] in CODA_NON_TITOLO:
                fine -= 1
            if fine > k + 1:                   # una parola sola è già contata dalla radice
                out.append((parole[k][0], parole[fine - 1][0] + len(parole[fine - 1][1]), ' '.join(w for _, w in parole[k:fine])))
            k = max(fine, k + 1)
        else:
            k += 1
    return out


def frasi_titolo(testo):
    return [f for _, _, f in frasi_posizioni(testo)]


def firmatario(testo, inizio):
    """Il nome scritto subito prima della parola del titolo (per esempio «Paolo Antonioli Delegato»): le parole con la
    maiuscola che la precedono senza interruzioni, fino a tre. Se prima c'è una parola minuscola («avanti di me Delegato») non c'è nome."""
    prima = testo[max(0, inizio - 80):inizio].split()
    nomi = []
    for tok in reversed(prima):
        parola = tok.strip(",.;:()[]'\"")
        if not re.match(r"^[A-ZÀ-Ù][a-zà-ù']+$", parola) or parola.lower() in CONNETTIVI or any(parola.lower().startswith(r) for r in RADICI_TITOLO):
            break
        nomi.insert(0, parola)
        if len(nomi) == 3:
            break
    return ' '.join(nomi)


def conta_titoli(testi, voc):
    """Conto per titolo. Prima le frasi approvate (le più lunghe per prime), poi le radici sul testo rimasto."""
    conto = Counter()
    for testo in testi:
        t = testo.lower()
        for frase in sorted((f for f in voc if ' ' in f), key=len, reverse=True):
            n = t.count(frase)
            if n:
                conto[voc[frase]] += n
                t = t.replace(frase, ' ')
        for radice, titolo in voc.items():
            if ' ' not in radice:
                conto[titolo] += t.count(radice)
    return +conto


def _migliori(part):
    """Una lettura per riga (la migliore: Manuale > Claude > Kraken più recente), in ordine di riga:
    [(line_id, testo, confidenza)]. Come nel trascritto e nell'indice."""
    from core.models import LineTranscription
    from .trascritto import _chiave
    migliore = {}
    for lid, nome, quando, testo, conf in (LineTranscription.objects.filter(line__document_part=part).exclude(content='')
                                           .values_list('line_id', 'transcription__name', 'version_updated_at', 'content', 'avg_confidence')):
        k = _chiave(nome, quando)
        if lid not in migliore or k > migliore[lid][0]:
            migliore[lid] = (k, testo, conf)
    ordine = list(LineTranscription.objects.filter(line__document_part=part).order_by('line__order').values_list('line_id', flat=True).distinct())
    return [(lid, migliore[lid][1], migliore[lid][2]) for lid in ordine if lid in migliore]


def registra_pagina(part):
    """Chiamata dall'indicizzazione per ogni pagina. Legge il testo come un flusso (righe unite nell'ordine di lettura),
    più l'inizio della pagina successiva, così una frase spezzata o un nome nella pagina dopo non si perdono. Conta
    una frase nella pagina in cui inizia."""
    import json
    from django.db.models import F
    from core.models import DocumentPart, LineTranscription
    from .models import TitoloFirma
    voc = vocabolario()
    righe = _migliori(part)
    if not righe:
        return
    registro = part.document.name
    # testo della pagina con la posizione di ogni riga
    testo, mappa, pos = '', [], 0
    for riga_id, t, conf in righe:
        mappa.append((pos, pos + len(t), riga_id, t, conf))
        testo += t + ' '
        pos = len(testo)
    # inizio della pagina successiva, per le frasi a cavallo tra le pagine (le sue righe hanno posizione propria)
    succ = DocumentPart.objects.filter(document=part.document, order=part.order + 1).first()
    coda_righe = []
    if succ is not None:
        coda_righe = _migliori(succ)[:3]
    for riga_id, t, conf in coda_righe:
        mappa.append((pos, pos + len(t), riga_id, t, conf))
        testo += t + ' '
        pos = len(testo)
    completo = testo
    # conteggio delle frasi approvate (solo quelle che iniziano in questa pagina)
    limite_pagina = len(testo) - sum(len(t) + 1 for _, t, _ in coda_righe)
    for frase in sorted((f for f in voc if ' ' in f), key=len, reverse=True):
        for m in re.finditer(re.escape(frase), completo.lower()):
            if m.start() < limite_pagina:
                obj = TitoloFirma.objects.filter(parola=frase).first()
                if obj is None:
                    continue
                esempi = json.loads(obj.esempi or '[]')
                if len(esempi) < 3:
                    coinvolte = [x for x in mappa if x[0] < m.end() and x[1] > m.start()]
                    esempi.append({'firmatario': firmatario(completo, m.start()),
                                   'righe': [{'riga': x[2], 'testo': x[3], 'conf': round(x[4], 2) if x[4] is not None else None} for x in coinvolte]})
                TitoloFirma.objects.filter(pk=obj.pk).update(occorrenze=F('occorrenze') + 1, ultimo_registro=registro[:200],
                                                             esempi=json.dumps(esempi, ensure_ascii=False))
    for inizio, fine, frase in frasi_posizioni(completo):
        if inizio >= limite_pagina or frase in voc:
            continue
        titolo_proposto = titolo_da_radice(frase)
        if not titolo_proposto:
            continue
        coinvolte = [m for m in mappa if m[0] < fine and m[1] > inizio]
        nome = firmatario(completo, inizio)
        obj, _ = TitoloFirma.objects.get_or_create(parola=frase[:60], defaults={'titolo': titolo_proposto, 'stato': 'candidato', 'primo_registro': registro[:200]})
        esempi = json.loads(obj.esempi or '[]')
        if len(esempi) < 3:
            esempi.append({'firmatario': nome,
                           'righe': [{'riga': m[2], 'testo': m[3], 'conf': round(m[4], 2) if m[4] is not None else None} for m in coinvolte]})
        obj.esempi = json.dumps(esempi, ensure_ascii=False)
        obj.occorrenze = F('occorrenze') + 1
        obj.ultimo_registro = registro[:200]
        conf = [m[4] for m in coinvolte if m[4] is not None]
        if conf:
            c = sum(conf) / len(conf)
            obj.confidenza = c if obj.confidenza is None else (obj.confidenza + c) / 2
        obj.save()


def titolo_registro(nome_registro):
    """Titolo dominante di un registro, dalle trascrizioni di Oracolo, e salvato in TitoloRegistro."""
    from core.models import LineTranscription
    from .models import TitoloRegistro
    testi = LineTranscription.objects.filter(transcription__name__icontains='Claude', line__document_part__document__name=nome_registro) \
        .exclude(content='').values_list('content', flat=True)
    conto = conta_titoli(list(testi.iterator(chunk_size=3000)), vocabolario())
    tot = sum(conto.values())
    titolo, quota = ('', 0)
    if tot >= 5:
        titolo, n = conto.most_common(1)[0]
        quota = round(100 * n / tot)
    TitoloRegistro.objects.update_or_create(registro=nome_registro, defaults={'titolo': titolo, 'quota': quota})
    return titolo, quota


def _linee(es):
    """Le righe coinvolte nel primo esempio. Gli esempi vecchi (una riga per voce) vengono letti come una riga sola."""
    if not es:
        return []
    e = es[0]
    if 'righe' in e:
        return e['righe']
    return [{'riga': e.get('riga'), 'testo': e.get('testo', ''), 'conf': e.get('conf')}]


def _json_titoli(request):
    """Elenco dei titoli (approvati e candidati). POST {ids:[…], azione:'approva'|'scarta', titolo:'…'} cambia lo stato."""
    import json
    from django.http import JsonResponse
    from .models import TitoloFirma
    if request.method == 'POST':
        d = json.loads(request.body or b'{}')
        azione, ids = d.get('azione'), [int(i) for i in d.get('ids') or []]
        titolo = (d.get('titolo') or '').strip().lower()[:60]
        if azione == 'approva':
            # senza titolo scritto si usa quello proposto per ciascuna frase (se c'è)
            for t in TitoloFirma.objects.filter(pk__in=ids):
                if not (titolo or t.titolo):
                    return JsonResponse({'errore': 'scrivi il titolo: questa frase non ha un titolo proposto'}, status=400)
                TitoloFirma.objects.filter(pk=t.pk).update(stato='approvato', titolo=titolo or t.titolo)
            return JsonResponse({'ok': len(ids)})
        if azione == 'correggi':
            from django.db import IntegrityError
            frase = ' '.join((d.get('frase') or '').lower().split())[:60]
            if len(ids) != 1 or not frase:
                return JsonResponse({'errore': 'scegli una riga e scrivi la frase corretta'}, status=400)
            try:
                TitoloFirma.objects.filter(pk=ids[0]).update(parola=frase)
            except IntegrityError:
                return JsonResponse({'errore': 'esiste già una voce con questa frase'}, status=400)
            return JsonResponse({'ok': 1})
        if azione == 'ripromuovi':
            return JsonResponse({'ok': TitoloFirma.objects.filter(pk__in=ids).update(stato='candidato')})
        if azione in ('approva', 'scarta'):
            q = TitoloFirma.objects.filter(pk__in=ids)
            if azione == 'approva':
                q.update(stato='approvato', titolo=titolo)
            else:
                q.update(stato='scartato')
            return JsonResponse({'ok': q.count()})
        return JsonResponse({'errore': 'azione non valida'}, status=400)
    import json as _j
    righe = []
    for t in TitoloFirma.objects.order_by('-occorrenze'):
        es = _j.loads(t.esempi or '[]')
        riga_ex = es[0] if es else {}
        linee = _linee(es)
        righe.append({'id': t.pk, 'parola': t.parola, 'titolo': t.titolo or '—', 'stato': t.stato, 'occorrenze': t.occorrenze,
                      'confidenza': round(t.confidenza * 100) if t.confidenza is not None else '', 'registro': t.primo_registro,
                      'testo': ' / '.join(x.get('testo', '') for x in linee),
                      'linee': _linee(es), 'letto': len(es), 'firmatario': (es[0].get('firmatario', '') if es else '')})
    righe.sort(key=lambda r: (r['stato'] == 'scartato', r['stato'] == 'approvato', -r['occorrenze']))
    return JsonResponse({'righe': righe})


from django.contrib.auth.decorators import login_required  # noqa: E402


@login_required
def pagina(request):
    """Scheda dei titoli della mano estensore: approvare, correggere la frase, scartare, riportare tra i candidati."""
    from .ui import guscio
    corpo = r"""
<section class="card" style="margin:8px;max-width:none;padding:var(--py) var(--px)">
  <h2 style="margin:0 0 4px">Titoli della mano estensore</h2>
  <p class="small muted">Passa il mouse sulla riga per vedere la striscia e la lettura dell'OCR. Scrivi la frase giusta nella casella e premi ✓ (o Invio) per salvarla. Approva con il titolo scritto, oppure con quello proposto se il campo è vuoto. Gli scartati restano in fondo.</p>
  <div class="row wrap" style="gap:8px;margin:6px 0">
    <input id="tt-titolo" placeholder="titolo, es. delegato" style="width:200px">
    <button class="btn btn-f btn-s" id="tt-approva">Approva le righe scelte</button>
    <button class="btn btn-o btn-s" id="tt-scarta">Scarta le righe scelte</button>
    <button class="btn btn-o btn-s" id="tt-ripromuovi">Riporta tra i candidati</button>
    <span class="small muted" id="tt-info"></span>
  </div>
  <div id="tt-popup" style="display:none;position:fixed;z-index:2000;pointer-events:none;background:#fffdf8;border:1px solid #b9ae98;border-radius:4px;box-shadow:0 6px 24px rgba(0,0,0,.3);padding:6px;max-width:min(720px,90vw)"></div>
  <div class="card flat" id="tt-tab"></div>
</section>
<script>
(function(){
  var tab = null, box = document.getElementById('tt-tab');
  function msg(t){ document.getElementById('tt-info').textContent = t; }
  function post(corpo){
    return fetch('/titoli.json', {method:'POST', credentials:'same-origin',
      headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()}, body:JSON.stringify(corpo)}).then(function(r){ return r.json(); });
  }
  function stato(s){
    var m = {approvato:['#d7f0dd','#14532d','APPROVATO'], candidato:['#fde9c4','#7c4a00','CANDIDATO'], scartato:['#e5e7eb','#374151','SCARTATO']}[s] || ['#eee','#333',s];
    return '<span style="display:inline-block;padding:2px 9px;border-radius:10px;font-weight:700;font-size:11px;white-space:nowrap;background:'+m[0]+';color:'+m[1]+'">'+m[2]+'</span>';
  }
  function fraseHtml(r){
    return '<span style="white-space:nowrap"><input class="tt-in" data-id="'+r.id+'" value="'+ELP.esc(r.parola)+'" style="width:calc(100% - 66px);min-width:200px;box-sizing:border-box"> '
      + '<button class="btn btn-f tt-ok" data-ok="'+r.id+'" title="salva la frase (anche Invio)" style="padding:2px 10px;font-size:12px">Salva</button></span>';
  }
  function correggi(id){
    var inp = box.querySelector('input[data-id="'+id+'"]');
    if(!inp) return;
    msg('Salvo la frase…');
    post({azione:'correggi', ids:[+id], frase: inp.value}).then(function(x){
      if(x.errore){ msg(x.errore); inp.style.borderColor = '#c62828'; return; }
      msg('Frase salvata.'); carica();
    }).catch(function(){ msg('Errore di rete: la frase non è stata salvata.'); });
  }
  function invia(azione){
    var s = tab ? tab.scelte() : [];
    if(!s.length){ msg('Scegli almeno una riga (casella a sinistra).'); return; }
    post({azione:azione, ids:s.map(function(x){ return x.id; }), titolo: document.getElementById('tt-titolo').value})
      .then(function(x){
        var nomi = {approva:'Approvate ', scarta:'Scartate ', ripromuovi:'Riportate tra i candidati: '};
        msg(x.errore ? x.errore : (nomi[azione] + x.ok + '.'));
        carica();
      }).catch(function(){ msg('Errore di rete.'); });
  }
  function carica(){
    fetch('/titoli.json', {credentials:'same-origin'}).then(function(r){ return r.json(); }).then(function(d){
      var cols = ELP.tre([
        {k:'testo', n:'Lettura OCR', cls:'wr', html:function(r){ var t = r.testo || ''; return '<span title="' + ELP.esc(t) + '">' + ELP.esc(t.length > 70 ? t.slice(0, 70) + '…' : t) + '</span>'; }},
        {k:'parola', n:'Frase', cls:'b', html:fraseHtml},
        {k:'occorrenze', n:'Occorrenze', cls:'num'},
        {k:'confidenza', n:'Conf. OCR', cls:'num', html:function(r){ return (r.confidenza === '' || r.confidenza == null) ? '—' : ELP.esc(r.confidenza) + '%'; }},
        {k:'registro', n:'Primo registro', html:function(r){ var t = r.registro || ''; return '<span title="' + ELP.esc(t) + '">' + ELP.esc(t.length > 34 ? t.slice(0, 34) + '…' : t) + '</span>'; }},
        {k:'titolo', n:'Titolo', cls:'b'},
        {k:'stato', n:'Stato', html:function(r){ return stato(r.stato); }}
      ], {testo:'in', parola:'in', occorrenze:'in', confidenza:'par', registro:'par', titolo:'out', stato:'out'});
      box.innerHTML = '';
      tab = new ElTab(box, {cols:cols, gruppi:ELP.G, scelta:true, fisse:0, ordina:'occorrenze', dir:-1});
      tab.dati(d.righe);
      msg(d.righe.length + ' voci');
    }).catch(function(){ msg('Non riesco a caricare i titoli: ricarica la pagina.'); });
  }
  /* ascoltatori una sola volta, in fase di cattura: il ✓ e Invio agiscono prima che la tabella si ridisegni */
  box.addEventListener('click', function(e){
    var b = e.target.closest && e.target.closest('[data-ok]');
    if(!b) return;
    e.stopPropagation(); e.preventDefault();
    correggi(b.getAttribute('data-ok'));
  }, true);
  box.addEventListener('keydown', function(e){
    if(e.key === 'Enter' && e.target.classList && e.target.classList.contains('tt-in')){
      e.preventDefault(); correggi(e.target.getAttribute('data-id'));
    }
  });
  box.addEventListener('mouseover', function(e){
    var tr = e.target.closest && e.target.closest('tr[data-i]');
    var pop = document.getElementById('tt-popup');
    var r = tr && tab ? tab.righe[+tr.dataset.i] : null;
    var l = r && r.linee ? r.linee : [];
    if(!l.length){ pop.style.display = 'none'; return; }
    pop.innerHTML = l.map(function(x){
      return '<div style="margin-bottom:6px"><img src="/archivio/riga/' + x.riga + '.png" alt="" style="display:block;max-width:100%;background:#fff">'
        + '<div class="small">' + ELP.esc(x.testo) + '</div></div>';
    }).join('') + (r.firmatario ? '<div class="small muted">Firmatario: ' + ELP.esc(r.firmatario) + '</div>' : '');
    pop.style.display = 'block';
  });
  box.addEventListener('mousemove', function(e){
    var pop = document.getElementById('tt-popup');
    if(pop.style.display === 'none') return;
    var x = e.clientX + 18, y = e.clientY + 18;
    if(x + pop.offsetWidth > window.innerWidth) x = e.clientX - pop.offsetWidth - 18;
    if(y + pop.offsetHeight > window.innerHeight) y = window.innerHeight - pop.offsetHeight - 8;
    pop.style.left = x + 'px'; pop.style.top = y + 'px';
  });
  box.addEventListener('mouseleave', function(){ document.getElementById('tt-popup').style.display = 'none'; });
  document.getElementById('tt-approva').onclick = function(){ invia('approva'); };
  document.getElementById('tt-scarta').onclick = function(){ invia('scarta'); };
  document.getElementById('tt-ripromuovi').onclick = function(){ invia('ripromuovi'); };
  carica();
})();
</script>
"""
    return guscio(request, 'Titoli della mano estensore', 'ind', corpo)


@login_required
def json_titoli(request):
    return _json_titoli(request)
