"""elParet R7: editor di pagina a schermo unico, albero Comune > registro > pagina, flusso di lavoro (flowchart).

- /goocr/claude/pagina/<parte>/        immagine della pagina, righe (con la lettura manuale modificabile), eventi della pagina
- /goocr/claude/pagina/<parte>/immagine.jpg
- /goocr/claude/albero/                comuni, registri e pagine; per ogni registro i registri collegati (cognomi in comune)
- /goocr/claude/flusso/                per comune: pagine caricate, segmentate, trascritte, corrette a mano, in archivio
"""
import collections
import html
import io

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, HttpResponseRedirect
from PIL import Image

from .archivio import _pagina

LARGHEZZA_IMMAGINE = 1000
STATI_SEGMENTATE = (6, 7, 8, 9)
ETICHETTA_FONTE = {'Claude': 'Oracolo'}


def _parte(user, part_pk):
    from core.models import Document, DocumentPart
    p = DocumentPart.objects.select_related('document', 'document__project').filter(
        pk=part_pk, document__in=Document.objects.for_user(user)).first()
    if p is None:
        raise Http404
    return p


def _testo_migliore(part_pk):
    """Per ogni riga: la lettura da mostrare (manuale, poi Oracolo, poi modello) e il nome della sua trascrizione."""
    from core.models import LineTranscription
    from .pagine import priorita
    testi = collections.defaultdict(dict)
    for lt in (LineTranscription.objects.filter(line__document_part_id=part_pk).exclude(content='')
               .select_related('transcription')):
        testi[lt.line_id][lt.transcription.name] = lt.content
    out = {}
    for riga, per_nome in testi.items():
        nome = max(per_nome, key=priorita)
        out[riga] = (nome, per_nome[nome])
    return out


@login_required
def pagina_immagine(request, part_pk):
    part = _parte(request.user, part_pk)
    with part.image.open('rb') as f:
        img = Image.open(f).convert('RGB')
    if img.width > LARGHEZZA_IMMAGINE:
        img = img.resize((LARGHEZZA_IMMAGINE, round(img.height * LARGHEZZA_IMMAGINE / img.width)))
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=88)
    return HttpResponse(buf.getvalue(), content_type='image/jpeg')


def _pagine_vicine(part):
    from core.models import DocumentPart
    pagine = list(DocumentPart.objects.filter(document=part.document).order_by('order').values_list('pk', 'order'))
    i = next((k for k, (pk, _) in enumerate(pagine) if pk == part.pk), 0)
    prec = pagine[i - 1][0] if i > 0 else None
    succ = pagine[i + 1][0] if i + 1 < len(pagine) else None
    return prec, succ, len(pagine)


@login_required
def pagina(request, part_pk):
    from core.models import Line
    from .pagine import _manuale, _scrivi_righe, PREFISSO_MANUALE
    from .models import Evento, Persona
    part = _parte(request.user, part_pk)
    msg = ''
    if request.method == 'POST':
        cambi = {}
        for riga in Line.objects.filter(document_part=part):
            nuovo = request.POST.get(f'r_{riga.pk}')
            if nuovo is not None and nuovo.strip() != request.POST.get(f'v_{riga.pk}', '').strip():
                cambi[riga.pk] = nuovo.strip()
        if cambi:
            _scrivi_righe(part.document, request.user, cambi, 'elParet: editor pagina')
            msg = f'<p class="ok">Salvate {len(cambi)} righe nella lettura «{html.escape(_manuale(request.user))}».</p>'
        else:
            msg = '<p class="muto">Nessuna modifica da salvare.</p>'
    testi = _testo_migliore(part.pk)
    righe = list(Line.objects.filter(document_part=part).order_by('order'))
    corpo_righe = ''
    for n, riga in enumerate(righe, 1):
        nome, testo = testi.get(riga.pk, ('', ''))
        da_manuale = nome.startswith(PREFISSO_MANUALE)
        corpo_righe += (f'<tr><td class="num muted">{n}</td>'
                        f'<td><textarea name="r_{riga.pk}" rows="2" style="width:100%;font:inherit">{html.escape(testo)}</textarea>'
                        f'<input type="hidden" name="v_{riga.pk}" value="{html.escape(testo)}">'
                        f'<div class="small muted">{html.escape(ETICHETTA_FONTE.get(nome, nome)) or "nessuna lettura"}{" · manuale" if da_manuale else ""}</div></td></tr>')
    eventi = Evento.objects.filter(fonte__parte=part).select_related('fonte').prefetch_related('relazioni__persona')
    corpo_eventi = ''
    for e in eventi.order_by('data', 'anno', 'numero_atto'):
        persone = ', '.join(f'{r.ruolo}: {r.persona.cognome} {r.persona.nomi}'.strip() for r in e.relazioni.all())
        data = e.data.strftime('%d/%m/%Y') if e.data else (e.anno or '')
        corpo_eventi += (f'<tr><td><a href="/archivio/evento/{e.pk}/">{html.escape(e.tipo)}</a></td>'
                         f'<td>{html.escape(str(data))}</td><td>{html.escape(persone)}</td></tr>')
    prec, succ, totale = _pagine_vicine(part)
    nav = ''
    if prec:
        nav += f'<a href="/goocr/claude/pagina/{prec}/">← pagina precedente</a> '
    if succ:
        nav += f'<a href="/goocr/claude/pagina/{succ}/">pagina successiva →</a>'
    corpo = (
        f'<div class="riga"><h1>{html.escape(part.document.name)} · p.{part.order + 1} di {totale}</h1>'
        f'<span class="muto">{html.escape(part.document.project.name) if part.document.project else ""}</span> {nav}</div>'
        + msg +
        '<form method="post" id="pag">{% csrf_token %}'
        '<div style="display:grid;grid-template-columns:minmax(260px,1fr) minmax(360px,1.2fr);gap:14px;align-items:start">'
        f'<div style="position:sticky;top:8px"><img src="/goocr/claude/pagina/{part.pk}/immagine.jpg" alt="pagina" style="width:100%;border:1px solid var(--ln)"></div>'
        '<div><div class="small muted" style="margin-bottom:4px">Righe: il testo modificato va nella lettura manuale</div>'
        f'<div class="card flat" style="max-height:75vh;overflow:auto"><table><tbody>{corpo_righe}</tbody></table></div>'
        '<p><button>Salva le letture</button></p></div></div></form>'
        '<h2 style="margin-top:16px">Eventi di questa pagina</h2>'
        + ('<div class="card flat"><table><thead><tr><th>Tipo</th><th>Data</th><th>Persone</th></tr></thead>'
           f'<tbody>{corpo_eventi}</tbody></table></div>' if corpo_eventi else '<p class="muto">Nessun evento estratto da questa pagina.</p>')
    )
    return _pagina(request, 'Pagina', corpo)


def _cognomi_per_registro(user):
    from .models import Persona
    out = collections.defaultdict(set)
    for doc, cognome in Persona.objects.filter(evento__fonte__documento__in=_documenti(user)).values_list(
            'evento__fonte__documento_id', 'cognome'):
        if cognome:
            out[doc].add(cognome.lower())
    return out


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


@login_required
def albero(request):
    from core.models import DocumentPart
    docs = _documenti(request.user).select_related('project').order_by('name')
    cognomi = _cognomi_per_registro(request.user)
    nomi = {d.pk: d.name for d in docs}
    pagine_doc = collections.Counter(DocumentPart.objects.filter(document__in=docs).values_list('document_id', flat=True))
    corpo = ''
    comuni = collections.OrderedDict()
    for d in docs:
        comuni.setdefault(d.project, []).append(d)
    for comune, lista in sorted(comuni.items(), key=lambda x: (x[0].name if x[0] else '').lower()):
        nome_comune = comune.name if comune else '(senza comune)'
        totale = sum(pagine_doc[d.pk] for d in lista)
        corpo += f'<details open style="margin:6px 0"><summary><b>{html.escape(nome_comune)}</b> <span class="muto">{len(lista)} registri · {totale} pagine</span></summary>'
        for d in lista:
            mio = cognomi.get(d.pk, set())
            collegati = []
            for altro in docs:
                if altro.pk == d.pk:
                    continue
                condivisi = mio & cognomi.get(altro.pk, set())
                if condivisi:
                    collegati.append((len(condivisi), altro))
            collegati.sort(key=lambda x: -x[0])
            link = ', '.join(f'{html.escape(a.name)} <span class="muto">({n} cognomi in comune)</span>' for n, a in collegati[:5])
            corpo += (f'<details style="margin:4px 0 4px 18px"><summary>{html.escape(d.name)} '
                      f'<span class="muto">{pagine_doc[d.pk]} pagine</span></summary>'
                      f'<div class="small" style="margin:4px 0 6px 18px">Registri collegati: {link or "nessuno"}</div>')
            pagine = DocumentPart.objects.filter(document=d).order_by('order').values_list('pk', 'order')
            corpo += '<ul style="margin:0 0 6px 18px;columns:3">'
            for pk, ordine in pagine:
                corpo += f'<li><a href="/goocr/claude/pagina/{pk}/">p.{ordine + 1}</a></li>'
            corpo += '</ul></details>'
        corpo += '</details>'
    corpo = ('<div class="riga"><h1>Albero dei documenti</h1><span class="muto">comune › registro › pagina · '
             'i registri collegati condividono almeno un cognome</span></div>' + (corpo or '<p class="muto">Nessun documento.</p>'))
    return _pagina(request, 'Albero', corpo)


@login_required
def flusso(request):
    from core.models import DocumentPart, LineTranscription, Project
    from .models import Evento
    from .pagine import PREFISSO_MANUALE as PREFISSO
    docs = _documenti(request.user)
    parti = DocumentPart.objects.filter(document__in=docs).values('pk', 'document__project_id', 'workflow_state')
    tot, seg = collections.Counter(), collections.Counter()
    comune_di = {}
    for p in parti:
        c = p['document__project_id']
        comune_di[p['pk']] = c
        tot[c] += 1
        if p['workflow_state'] in STATI_SEGMENTATE:
            seg[c] += 1
    trascr_pagine, corr_pagine = set(), set()
    for pk, nome in (LineTranscription.objects.filter(line__document_part__document__in=docs)
                     .values_list('line__document_part_id', 'transcription__name').distinct()):
        if nome and (nome == 'Claude' or nome.startswith('kraken:') or nome.startswith(PREFISSO)):
            trascr_pagine.add(pk)
        if nome and nome.startswith(PREFISSO):
            corr_pagine.add(pk)
    trascr = collections.Counter(comune_di.get(pk) for pk in trascr_pagine)
    corr = collections.Counter(comune_di.get(pk) for pk in corr_pagine)
    archivio = collections.Counter(Evento.objects.filter(fonte__documento__in=docs).values_list(
        'fonte__documento__project_id', flat=True))
    nomi = dict(Project.objects.values_list('pk', 'name'))
    fasi = [('Caricate', tot), ('Segmentate', seg), ('Trascritte', trascr), ('Corrette a mano', corr), ('Eventi in archivio', archivio)]
    corpo = ('<div class="riga"><h1>Flusso di lavoro</h1><span class="muto">per comune: quante pagine sono arrivate a ogni fase</span></div>')
    for c in sorted(tot, key=lambda x: nomi.get(x, '').lower()):
        base = max(1, tot[c])
        riquadri = ''
        for i, (titolo, conta) in enumerate(fasi):
            n = conta.get(c, 0)
            pct = min(100, round(100 * n / base)) if titolo != 'Eventi in archivio' else None
            freccia = '<span class="muto" style="padding:0 4px;font-size:20px">→</span>' if i < len(fasi) - 1 else ''
            riquadri += (f'<div style="border:1px solid var(--ln);border-radius:6px;padding:6px 10px;min-width:120px;background:var(--surf)">'
                         f'<div class="small muted">{titolo}</div><div style="font-size:18px;font-weight:500">{n}</div>'
                         + (f'<div style="height:4px;background:var(--ln);border-radius:2px;margin-top:4px"><div style="height:4px;width:{pct}%;background:var(--p);border-radius:2px"></div></div>' if pct is not None else '')
                         + f'</div>{freccia}')
        corpo += (f'<div class="card flat" style="padding:10px;margin:8px 0"><div><b>{html.escape(nomi.get(c, "(senza comune)"))}</b> '
                  f'<span class="muto">{tot[c]} pagine</span></div>'
                  f'<div style="display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin-top:6px">{riquadri}</div></div>')
    return _pagina(request, 'Flusso', corpo or '<p class="muto">Nessun documento.</p>')
