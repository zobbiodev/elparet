"""elParet: scheda dei cognomi candidati, per le righe di una pagina. Un click conferma il cognome: la riga
viene scritta nella trascrizione di prova (claude_console_claude_haiku-5-5) e marcata come confermata dall'utente."""
import base64
import html
import json
from collections import Counter

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods

NOME_TRASCR = 'claude_console_claude_haiku-5-5'
FONTE_STAMPA = 'Stampa (esclusa)'
FONTE_DATA = 'Data (non cognome)'
MAX_CANDIDATI = 6


def _candidati(doc):
    """Cognomi più frequenti negli indici del comune del registro (stessa fonte del contesto dell'Oracolo)."""
    from .models import Persona
    if not doc.project_id:
        return []
    nomi = Counter(Persona.objects.filter(evento__fonte__documento__project_id=doc.project_id, evento__origine='Indice')
                   .exclude(cognome='').values_list('cognome', flat=True))
    return [c for c, n in nomi.most_common(200) if c[:1].isupper() and len(c) >= 4 and n >= 2][:MAX_CANDIDATI * 4]


@login_required
def pagina(request, part_pk):
    from core.models import DocumentPart, Line, LineTranscription
    from .ui import guscio
    from .views import _documenti
    from .editor import _JS_STRISCIA
    part = DocumentPart.objects.select_related('document').get(pk=part_pk, document__in=_documenti(request.user))
    cand = _candidati(part.document)[:MAX_CANDIDATI]
    fatte = dict(LineTranscription.objects.filter(line__document_part=part, transcription__name=NOME_TRASCR)
                 .exclude(content='').values_list('line_id', 'content'))
    escluse = set(LineTranscription.objects.filter(line__document_part=part, transcription__name=NOME_TRASCR,
                                                   version_source__in=[FONTE_STAMPA, FONTE_DATA]).values_list('line_id', flat=True))
    date_ = dict(LineTranscription.objects.filter(line__document_part=part, transcription__name=NOME_TRASCR,
                                                  version_source=FONTE_DATA).values_list('line_id', 'content'))
    righe = []
    for n, l in enumerate(Line.objects.filter(document_part=part).order_by('order'), 1):
        if l.pk in escluse:
            if l.pk in date_:
                righe.append(f'<tr id="r{l.pk}"><td>{n}</td><td><img loading="lazy" src="/goocr/claude/mani/striscia/{l.pk}.png" style="max-height:60px;max-width:420px;background:#fff"></td><td colspan="2"><b>data:</b> {html.escape(date_[l.pk]) or "(non letta)"}</td></tr>')
            else:
                righe.append(f'<tr id="r{l.pk}"><td>{n}</td><td colspan="3" class="muted">stampa (esclusa)</td></tr>')
            continue
        bottoni = ''.join(
            f'<button class="{"btn btn-f btn-s" if i == 0 else "btn btn-o btn-s"}" title="{"suggerito (più frequente nel comune)" if i == 0 else ""}" '
            f'onclick="conf({l.pk},\'{html.escape(c, quote=True)}\')">{html.escape(c)}</button> '
            for i, c in enumerate(cand))
        stato = html.escape(fatte.get(l.pk, '')) or '<span class="muted">da confermare</span>'
        righe.append(
            f'<tr id="r{l.pk}"><td>{n}</td><td><img loading="lazy" src="/goocr/claude/mani/striscia/{l.pk}.png" '
            f'style="max-height:60px;max-width:420px;background:#fff"></td>'
            f'<td>{bottoni}<div class="row" style="margin-top:4px;gap:4px"><button class="btn btn-o btn-s" onclick="stampa({l.pk})">Giornale (escludi)</button><button class="btn btn-o btn-s" onclick="data_({l.pk})">È una data</button>'
            f'<input id="t{l.pk}" size="22" placeholder="altro..."><button class="btn btn-s" onclick="confT({l.pk})">Conferma</button>'
            f'<button class="btn btn-o btn-s" onclick="salta({l.pk})">Salta</button></div></td>'
            f'<td id="s{l.pk}">{stato}</td></tr>')
    corpo = (
        '<section class="card" style="margin:8px;max-width:none;padding:var(--py) var(--px)">'
        f'<h2 style="margin:0 0 4px">Cognomi candidati · {html.escape(part.document.name)} · pagina {part.order + 1}</h2>'
        '<p class="small muted">Un click sul cognome lo conferma per quella riga. «Salta» lascia la riga senza testo. '
        'Le conferme finiscono nella trascrizione claude_console_claude_haiku-5-5.</p>'
        '<table><tr><th>N.</th><th>Striscia</th><th>Cognomi candidati</th><th>Stato</th></tr>' + ''.join(righe) + '</table>'
        '<script>window.addEventListener("load",function(){});'
        'function conf(lid,testo){fetch("/goocr/claude/cognomi/"+lid+"/conferma.json",{method:"POST",credentials:"same-origin",'
        'headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify({testo:testo})})'
        '.then(function(r){return r.json()}).then(function(x){var s=document.getElementById("s"+lid);if(s)s.textContent=x.testo||"(saltata)"})}'
        'function togli(lid,txt){var r=document.getElementById("r"+lid);if(r)r.innerHTML="<td colspan=4 class=muted>"+txt+"</td>"}'
        'function stampa(lid){post(lid,{giornale:true}).then(function(){togli(lid,"stampa (esclusa)")})}'
        'function data_(lid){var v=document.getElementById("t"+lid).value.trim();post(lid,{data:true,testo:v}).then(function(){togli(lid,"data: "+(v||"(non letta)"))})}'
        'function post(lid,corpo){return fetch("/goocr/claude/cognomi/"+lid+"/conferma.json",{method:"POST",credentials:"same-origin",'
        'headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify(corpo)}).then(function(r){return r.json()})}'
        'function salta(lid){var r=document.getElementById("r"+lid);if(r)r.style.opacity=".4";var s=document.getElementById("s"+lid);if(s)s.textContent="saltata (non salvata)"}'
        'function confT(lid){var v=document.getElementById("t"+lid).value.trim();if(v)conf(lid,v)}'
        '</script></section>')
    return guscio(request, 'Cognomi candidati', 'scrit', corpo)


@require_http_methods(['POST'])
def conferma(request, lid):
    from core.models import Line, LineTranscription, Transcription
    if not request.user.is_authenticated:
        return JsonResponse({'errore': 'accesso'}, status=403)
    d = json.loads(request.body or b'{}')
    testo = str(d.get('testo', '')).strip()[:100]
    giornale = bool(d.get('giornale'))
    data = bool(d.get('data'))
    line = Line.objects.select_related('document_part__document').get(pk=lid)
    t, _ = Transcription.objects.get_or_create(document=line.document_part.document, name=NOME_TRASCR, archived=False)
    lt, _ = LineTranscription.objects.get_or_create(line=line, transcription=t, defaults={'content': ''})
    lt.content = '' if giornale else testo
    lt.version_author = request.user.username
    lt.version_source = FONTE_STAMPA if giornale else (FONTE_DATA if data else 'Confermato a mano (cognomi candidati)')
    lt.save()
    return JsonResponse({'testo': '(stampa, esclusa)' if giornale else ('data: ' + testo if data else (testo or '(saltata)'))})
