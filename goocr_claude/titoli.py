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
    """Inserisce il seme nel database (una volta: le voci già presenti restano come sono)."""
    from .models import TitoloFirma
    for titolo, radici in SEME.items():
        for r in radici:
            TitoloFirma.objects.get_or_create(parola=r, defaults={'titolo': titolo, 'stato': 'approvato'})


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
_PAROLE = re.compile(r"[a-zà-ù]+")


def frasi_titolo(testo):
    """Frasi intere che contengono un titolo: la parola del titolo più le parole di ufficio che la seguono, fermandosi
    prima di un nome proprio. «Delegato dall'Ufficiale dello Stato Civile» → «delegato dall ufficiale dello stato civile»."""
    parole = _PAROLE.findall(testo.lower())
    out = []
    k = 0
    while k < len(parole):
        if any(parole[k].startswith(r) for r in RADICI_TITOLO):
            fine = k + 1
            while fine < len(parole) and fine - k < 6 and parole[fine] in CONNETTIVI:
                fine += 1
            while fine > k + 1 and parole[fine - 1] in CODA_NON_TITOLO:
                fine -= 1
            if fine > k + 1:                   # una parola sola è già contata dalla radice
                out.append(' '.join(parole[k:fine]))
            k = max(fine, k + 1)
        else:
            k += 1
    return out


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


def registra_pagina(part):
    """Chiamata dall'indicizzazione per ogni pagina: aggiorna le occorrenze delle frasi approvate, aggiunge le frasi
    candidate (con il titolo proposto dalla radice) e salva fino a tre righe di esempio per ciascuna."""
    import json
    from django.db.models import F
    from core.models import LineTranscription
    from .models import TitoloFirma
    semina()
    voc = vocabolario()
    righe = list(LineTranscription.objects.filter(transcription__name__icontains='Claude', line__document_part=part)
                 .exclude(content='').values_list('line_id', 'content', 'avg_confidence'))
    if not righe:
        return
    registro = part.document.name
    for riga_id, testo, conf in righe:
        for frase in frasi_titolo(testo):
            if frase in voc:
                TitoloFirma.objects.filter(parola=frase).update(occorrenze=F('occorrenze') + 1, ultimo_registro=registro[:200])
                continue
            titolo_proposto = next((t for rad, t in voc.items() if ' ' not in rad and frase.split()[0].startswith(rad)), '')
            if not titolo_proposto:
                continue
            obj, _ = TitoloFirma.objects.get_or_create(parola=frase[:60], defaults={'titolo': titolo_proposto, 'stato': 'candidato', 'primo_registro': registro[:200]})
            esempi = json.loads(obj.esempi or '[]')
            if len(esempi) < 3:
                esempi.append({'riga': riga_id, 'testo': testo[:200], 'conf': round(conf, 2) if conf is not None else None})
            obj.esempi = json.dumps(esempi, ensure_ascii=False)
            obj.occorrenze = F('occorrenze') + 1
            obj.ultimo_registro = registro[:200]
            if conf is not None:
                obj.confidenza = conf if obj.confidenza is None else (obj.confidenza + conf) / 2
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
        righe.append({'id': t.pk, 'parola': t.parola, 'titolo': t.titolo or '—', 'stato': t.stato, 'occorrenze': t.occorrenze,
                      'confidenza': round(t.confidenza or 0, 1), 'registro': t.primo_registro,
                      'riga': riga_ex.get('riga', ''), 'testo': riga_ex.get('testo', ''), 'letto': len(es)})
    righe.sort(key=lambda r: (r['stato'] == 'scartato', r['stato'] == 'approvato', -r['occorrenze']))
    return JsonResponse({'righe': righe})


from django.contrib.auth.decorators import login_required  # noqa: E402


@login_required
def pagina(request):
    """Scheda delle titoli della mano estensore: approvare i candidati, assegnare il titolo, scartarli o riportarli tra i candidati."""
    from .ui import guscio
    corpo = (
        '<section class="card" style="max-width:1100px;margin:12px auto;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Titoli della mano estensore</h2>'
        '<p class="small muted">Le parole candidate vengono dalle firme. Passa il mouse sulla riga per vedere la striscia e ciò che l\'OCR ha letto. Puoi correggere la frase prima di approvarla. '
        'Un candidato entra nel vocabolario solo quando lo approvi con un titolo. Gli scartati restano in fondo: li puoi riportare tra i candidati.</p>'
        '<div class="row wrap" style="gap:8px;margin:6px 0"><input id="tt-titolo" placeholder="titolo, es. delegato" style="width:200px">'
        '<button class="btn btn-f btn-s" id="tt-approva">Approva le righe scelte</button>'
        '<button class="btn btn-o btn-s" id="tt-scarta">Scarta le righe scelte</button>'
        '<button class="btn btn-o btn-s" id="tt-ripromuovi">Riporta tra i candidati</button><span class="small muted" id="tt-info"></span></div>'
        '<div id="tt-popup" style="display:none;position:fixed;z-index:2000;pointer-events:none;background:#fffdf8;border:1px solid #b9ae98;border-radius:4px;box-shadow:0 6px 24px rgba(0,0,0,.3);padding:6px;max-width:min(720px,90vw)"><img id="tt-popup-img" alt="" style="display:block;max-width:100%;background:#fff"><div id="tt-popup-testo" class="small" style="margin-top:4px"></div></div>'
        '<div class="card flat" id="tt-tab"></div></section>'
        '<script>(function(){var tab=null;'
        'function carica(){fetch("/titoli.json",{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(d){'
        'var cols=ELP.tre([{k:"testo",n:"Lettura OCR",cls:"wr"},{k:"parola",n:"Frase",cls:"b",html:function(r){return "<span style=\'white-space:nowrap\'><input class=\'tt-in\' data-id=\'"+r.id+"\' value=\'"+ELP.esc(r.parola)+"\' style=\'width:240px\'> <button class=\'btn btn-o btn-s\' data-ok=\'"+r.id+"\' title=\'conferma la frase\'>&#10003;</button></span>"}},{k:"occorrenze",n:"Occorrenze",cls:"num"},{k:"confidenza",n:"Conf. OCR",cls:"num"},{k:"registro",n:"Primo registro"},{k:"titolo",n:"Titolo",cls:"b"},{k:"stato",n:"Stato"}],{testo:"in",parola:"in",occorrenze:"in",confidenza:"par",registro:"par",titolo:"out",stato:"out"});'
        'document.getElementById("tt-tab").innerHTML="";tab=new ElTab(document.getElementById("tt-tab"),{cols:cols,gruppi:ELP.G,scelta:true,fisse:0,ordina:"occorrenze",dir:-1});tab.dati(d.righe);'
        'var box=document.getElementById("tt-tab");box.onmouseover=function(e){var tr=e.target.closest&&e.target.closest("tr[data-i]");if(!tr){return}'
        'var r=tab.righe[+tr.dataset.i];var pop=document.getElementById("tt-popup");if(!r||!r.riga){pop.style.display="none";return}'
        'document.getElementById("tt-popup-img").src="/archivio/riga/"+r.riga+".png";document.getElementById("tt-popup-testo").textContent=r.testo||"";pop.style.display="block"};'
        'box.onmousemove=function(e){var pop=document.getElementById("tt-popup");if(pop.style.display==="none"){return}var x=e.clientX+18,y=e.clientY+18;'
        'if(x+pop.offsetWidth>window.innerWidth)x=e.clientX-pop.offsetWidth-18;if(y+pop.offsetHeight>window.innerHeight)y=window.innerHeight-pop.offsetHeight-8;pop.style.left=x+"px";pop.style.top=y+"px"};'
        'box.onmouseleave=function(){document.getElementById("tt-popup").style.display="none"};'
        'document.getElementById("tt-info").textContent=d.righe.length+" voci"})}'
        'function invia(azione){var s=tab?tab.scelte():[];if(!s.length){document.getElementById("tt-info").textContent="Scegli almeno una riga.";return}'
        'fetch("/titoli.json",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},'
        'body:JSON.stringify({azione:azione,ids:s.map(function(x){return x.id}),titolo:document.getElementById("tt-titolo").value})})'
        '.then(function(r){return r.json()}).then(function(x){document.getElementById("tt-info").textContent=x.errore?x.errore:({approva:"Approvati ",scarta:"Scartati ",ripromuovi:"Riportati tra i candidati "}[azione])+x.ok+".";carica()})}'
        'function correggi(id){var inp=document.querySelector(\'#tt-tab input[data-id="\'+id+\'"]\');if(!inp)return;'
        'fetch("/titoli.json",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify({azione:"correggi",ids:[+id],frase:inp.value})})'
        '.then(function(r){return r.json()}).then(function(x){document.getElementById("tt-info").textContent=x.errore?x.errore:"Frase corretta.";carica()})}'
        'var box0=document.getElementById("tt-tab");'
        'box0.addEventListener("click",function(e){var b=e.target.closest("[data-ok]");if(!b)return;e.stopPropagation();correggi(b.dataset.ok)});'
        'box0.addEventListener("keydown",function(e){if(e.key!=="Enter"||!e.target.classList.contains("tt-in"))return;e.preventDefault();correggi(e.target.dataset.id)});'
        'document.getElementById("tt-approva").onclick=function(){invia("approva")};document.getElementById("tt-scarta").onclick=function(){invia("scarta")};'
        'document.getElementById("tt-ripromuovi").onclick=function(){invia("ripromuovi")};carica()})();</script>')
    return guscio(request, 'Titoli della mano estensore', 'ind', corpo)


@login_required
def json_titoli(request):
    return _json_titoli(request)
