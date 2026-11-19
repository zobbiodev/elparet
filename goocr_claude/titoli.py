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
# frasi che precedono il nome o il titolo di chi firma
FRASI_FIRMA = re.compile(r"(?:da me|p me|avanti di me|delegat[oa]|presenza d[eiell]+|notificante|sotto ?scritto)\s+([a-zà-ù']{4,})")
# parole comuni nelle frasi di firma che non sono titoli
NON_TITOLI = {'sottoscritto', 'presente', 'presenza', 'signori', 'testimonj', 'testimoni', 'sposi', 'parti', 'stato',
              'civile', 'comune', 'casa', 'ufficiale', 'officiale', 'sudetto', 'suddetto', 'stesso', 'detto', 'assieme',
              'unitamente', 'sottonotati', 'ispettore', 'signor', 'signora', 'iale', 'dell', 'arci', 'zeni', 'zeno',
              'domenico', 'giovanni', 'bortolo', 'francesco', 'pietro', 'marco', 'marc', 'giacomo', 'giuseppe', 'tomaso',
              'stefano', 'faustino', 'vincenzo', 'antonio', 'paolo', 'angelo', 'lorenzo', 'battista', 'batta', 'anna'}
PREFISSI_UFFICIO = ("dall'uffic", "dall' uffic", "dell'uffic", "dell' uffic", "dall'offic", "dell'offic", "dall' offic", "dell' offic")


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


def conta_titoli(testi, voc):
    """Conto per titolo delle parole del vocabolario approvato nelle righe date."""
    conto = Counter()
    for testo in testi:
        t = _pulito(testo)
        for radice, titolo in voc.items():
            conto[titolo] += t.count(radice)
    return +conto


def candidati(testi, voc):
    """Parole nelle frasi di firma che non sono nel vocabolario né tra le parole comuni: {parola: [occorrenze, confidenze]}."""
    out = {}
    for testo in testi:
        for m in FRASI_FIRMA.finditer(_pulito(testo)):
            w = m.group(1).strip("'")
            if len(w) < 5 or w in NON_TITOLI or any(r in w for r in voc):
                continue
            out.setdefault(w, 0)
            out[w] += 1
    return out


def registra_pagina(part):
    """Chiamata dall'indicizzazione per ogni pagina: aggiorna i candidati, le occorrenze del vocabolario e le righe di esempio."""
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
    testi = [t for _, t, _ in righe]
    for radice in voc:
        n = sum(_pulito(t).count(radice) for t in testi)
        if n:
            TitoloFirma.objects.filter(parola=radice).update(occorrenze=F('occorrenze') + n, ultimo_registro=registro[:200])
    for riga_id, testo, conf in righe:
        for w, n in candidati([testo], voc).items():
            obj, _ = TitoloFirma.objects.get_or_create(parola=w, defaults={'titolo': '', 'stato': 'candidato', 'primo_registro': registro[:200]})
            esempi = json.loads(obj.esempi or '[]')
            if len(esempi) < 3:
                esempi.append({'riga': riga_id, 'testo': testo[:200], 'conf': round(conf, 2) if conf is not None else None})
            obj.esempi = json.dumps(esempi, ensure_ascii=False)
            obj.occorrenze = F('occorrenze') + n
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
        if azione == 'approva' and not titolo:
            return JsonResponse({'errore': 'scrivi il titolo prima di approvare'}, status=400)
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


def pagina(request):
    """Scheda delle titoli della mano estensore: approvare i candidati, assegnare il titolo, scartarli o riportarli tra i candidati."""
    from django.http import Http404
    from .ui import guscio
    if not request.user.is_authenticated:
        raise Http404
    corpo = (
        '<section class="card" style="max-width:1100px;margin:12px auto;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Titoli della mano estensore</h2>'
        '<p class="small muted">Le parole candidate vengono dalle firme. Passa il mouse sulla striscia per leggere la riga e ciò che l\'OCR ha letto. '
        'Un candidato entra nel vocabolario solo quando lo approvi con un titolo. Gli scartati restano in fondo: li puoi riportare tra i candidati.</p>'
        '<div class="row wrap" style="gap:8px;margin:6px 0"><input id="tt-titolo" placeholder="titolo, es. delegato" style="width:200px">'
        '<button class="btn btn-f btn-s" id="tt-approva">Approva le righe scelte</button>'
        '<button class="btn btn-o btn-s" id="tt-scarta">Scarta le righe scelte</button>'
        '<button class="btn btn-o btn-s" id="tt-ripromuovi">Riporta tra i candidati</button><span class="small muted" id="tt-info"></span></div>'
        '<style>.tt-str{display:block;height:34px;max-width:260px;object-fit:contain;object-position:left;background:#fff;border:1px solid #ddd6c8;border-radius:3px;transition:transform .15s,height .15s}'
        '.tt-str:hover{height:auto;max-width:min(900px,80vw);transform:scale(1);position:relative;z-index:50;box-shadow:0 4px 16px rgba(0,0,0,.25)}</style>'
        '<div class="card flat" id="tt-tab"></div></section>'
        '<script>(function(){var tab=null;'
        'function carica(){fetch("/titoli.json",{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(d){'
        'var cols=[{k:"striscia",n:"Riga letta",html:function(r){return r.riga?\'<img class="tt-str" loading="lazy" src="/archivio/riga/\'+r.riga+\'.png" alt="">\':\'\'}},'
        '{k:"testo",n:"Lettura OCR",cls:"wr"},{k:"parola",n:"Parola",cls:"b"},{k:"occorrenze",n:"Occorrenze",cls:"num"},{k:"confidenza",n:"Conf. OCR",cls:"num"},'
        '{k:"registro",n:"Primo registro"},{k:"titolo",n:"Titolo",cls:"b"},{k:"stato",n:"Stato"}];'
        'document.getElementById("tt-tab").innerHTML="";tab=new ElTab(document.getElementById("tt-tab"),{cols:cols,fisse:0,scelta:true,ordina:"occorrenze",dir:-1});tab.dati(d.righe);'
        'document.getElementById("tt-info").textContent=d.righe.length+" voci"})}'
        'function invia(azione){var s=tab?tab.scelte():[];if(!s.length){document.getElementById("tt-info").textContent="Scegli almeno una riga.";return}'
        'fetch("/titoli.json",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},'
        'body:JSON.stringify({azione:azione,ids:s.map(function(x){return x.id}),titolo:document.getElementById("tt-titolo").value})})'
        '.then(function(r){return r.json()}).then(function(x){document.getElementById("tt-info").textContent=x.errore?x.errore:({approva:"Approvati ",scarta:"Scartati ",ripromuovi:"Riportati tra i candidati "}[azione])+x.ok+".";carica()})}'
        'document.getElementById("tt-approva").onclick=function(){invia("approva")};document.getElementById("tt-scarta").onclick=function(){invia("scarta")};'
        'document.getElementById("tt-ripromuovi").onclick=function(){invia("ripromuovi")};carica()})();</script>')
    return guscio(request, 'Titoli della mano estensore', 'ind', corpo)


def json_titoli(request):
    from django.http import Http404
    if not request.user.is_authenticated:
        raise Http404
    return _json_titoli(request)
