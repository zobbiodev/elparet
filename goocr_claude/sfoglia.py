"""elParet: scheda «Sfoglia le pagine» della Trascrizione. A sinistra la pagina, a destra il suo testo.
Si sceglie il registro, la trascrizione (di default la migliore disponibile per ogni riga: Manuale > Claude > Kraken più
recente) e si sfoglia con le frecce. URL: /goocr/claude/fase/tra/sfoglia/?registro=<pk>&t=<nome trascrizione>&p=<pk pagina>
"""
import html

from django.http import Http404


def sfoglia(request):
    from core.models import DocumentPart, Line, LineTranscription, Transcription
    from .trascritto import _chiave
    from .views import _documenti
    from .ui import guscio
    docs = _documenti(request.user)
    q = request.GET
    part = None
    try:
        part = DocumentPart.objects.select_related('document').get(pk=int(q.get('p', 0)), document__in=docs)
    except (ValueError, DocumentPart.DoesNotExist):
        pass
    reg_pk = part.document_id if part else (int(q['registro']) if q.get('registro', '').isdigit() else None)
    if reg_pk is None or not docs.filter(pk=reg_pk).exists():
        if q.get('registro'):
            raise Http404
        return _scegli(request, docs)
    doc = docs.get(pk=reg_pk)
    scelta_t = q.get('t', '')
    nomi_t = sorted(set(Transcription.objects.filter(document=doc, archived=False).values_list('name', flat=True)))
    conteggi = _conteggi(doc, nomi_t)
    if part is None or part.document_id != reg_pk:
        part = DocumentPart.objects.filter(document=doc).order_by('order', 'pk').first()
        if part is None:
            raise Http404
    pagine = list(DocumentPart.objects.filter(document=doc).order_by('order', 'pk').values_list('pk', flat=True))
    i = pagine.index(part.pk)
    qs_t = '&t=' + html.escape(scelta_t, quote=True) if scelta_t else ''

    def link(pk):
        return f'?registro={doc.pk}&p={pk}{qs_t}'
    prima = link(pagine[i - 1]) if i > 0 else None
    dopo = link(pagine[i + 1]) if i + 1 < len(pagine) else None
    filtro = {'transcription__name': scelta_t} if scelta_t else {}
    migliore = {}
    for lid, nome, quando, testo in (LineTranscription.objects.filter(line__document_part=part, **filtro)
                                     .exclude(content='').values_list('line_id', 'transcription__name', 'version_updated_at', 'content')):
        k = _chiave(nome, quando)
        if lid not in migliore or k > migliore[lid][0]:
            migliore[lid] = (k, testo)
    ordine = list(Line.objects.filter(document_part=part).order_by('order', 'pk').values_list('pk', flat=True))
    righe = [(n + 1, migliore[l][1], l) for n, l in enumerate(ordine) if l in migliore]
    vuoto = 'Questa pagina non ha ancora una trascrizione' + (' «' + html.escape(scelta_t) + '»' if scelta_t else '') + '.'
    testo = '\n'.join(f'<span class="sf-r" data-lid="{lid}">{n:>3}  {html.escape(t)}</span>' for n, t, lid in righe) or vuoto

    def freccia(href, simbolo, nome):
        if href is None:
            return f'<span class="btn btn-o" style="opacity:.4">{simbolo}</span>'
        return f'<a class="btn btn-o" href="{href}" title="{nome}">{simbolo}</a>'
    opz_reg = ''.join(f'<option value="{d.pk}"{" selected" if d.pk == doc.pk else ""}>{html.escape(d.name.replace("Sale_con_Marasino_", ""))}</option>'
                      for d in docs.order_by('name'))
    stile_griglia = 'display:grid;grid-template-columns:minmax(240px,1fr) 90px 100px 100px 120px;gap:2px 14px;align-items:center;text-align:left;width:100%'
    def riga(nome, valore, c, attiva):
        celle = [nome] + ([_n(x) for x in c] if c else ['—', '—', '—', '—'])
        dati = ''.join(f'<span class="{"num" if i else ""}" style="text-align:{"right" if i else "left"}">{html.escape(v)}</span>'
                       for i, v in enumerate(celle))
        return (f'<button type="submit" name="t" value="{html.escape(valore, quote=True)}" class="mi" '
                f'style="{stile_griglia};border:0;background:{"var(--sel,#e8eaed)" if attiva else "none"};padding:4px 8px;cursor:pointer;font:inherit;color:inherit;border-radius:4px">'
                f'{dati}</button>')
    intestazione = ('<div class="small muted" style="' + stile_griglia + ';padding:2px 8px">'
                    '<span>Trascrizione</span><span style="text-align:right">Pagine</span><span style="text-align:right">Segmenti</span>'
                    '<span style="text-align:right">Parole</span><span style="text-align:right">Caratteri</span></div>')
    ordinate = sorted(nomi_t, key=lambda n: (-(conteggi.get(n) or (0,))[0], n))
    voci = riga('migliore per ogni riga', '', None, not scelta_t) + ''.join(
        riga(n, n, conteggi.get(n), n == scelta_t) for n in ordinate)
    corr = scelta_t or 'migliore per ogni riga'
    trigger = html.escape(corr) + ((' · ' + _riassunto(conteggi.get(scelta_t))) if scelta_t and conteggi.get(scelta_t) else '')
    # tendina delle pagine trascritte (con la trascrizione scelta, o con una qualsiasi se è «migliore»)
    from core.models import LineTranscription as LT
    con_testo = set(LT.objects.filter(line__document_part__document=doc, **filtro).exclude(content='')
                    .values_list('line__document_part_id', flat=True).distinct())
    tra = [p for p in pagine if p in con_testo or p == part.pk]
    opz_pag = ''.join(f'<option value="{p}"{" selected" if p == part.pk else ""}>pagina {pagine.index(p) + 1}'
                      f'{"" if p in con_testo else " (senza testo)"}</option>' for p in tra)
    selettore_p = (f'<label class="small muted">Pagina trascritta <select name="p" onchange="this.form.submit()">{opz_pag}</select></label>')
    selettore_t = ('<div style="position:relative;min-width:520px">'
                   '<details style="display:block"><summary class="btn btn-o btn-s" style="list-style:none;cursor:pointer;display:inline-flex">'
                   f'Trascrizione: {trigger} ▾</summary>'
                   '<div class="card flat" style="position:absolute;z-index:50;top:34px;right:0;min-width:720px;max-height:60vh;overflow:auto;padding:6px;box-shadow:0 4px 14px rgba(0,0,0,.25)">'
                   + intestazione + voci + '</div></details></div>')
    opz_reg = ''.join(f'<option value="{d.pk}"{" selected" if d.pk == doc.pk else ""}>{html.escape(d.name.replace("Sale_con_Marasino_", ""))}</option>'
                      for d in docs.order_by('name'))
    comandi = ('<form method="get" class="row wrap" style="gap:10px;align-items:center">'
               f'<label class="small muted">Registro <select name="registro" onchange="this.form.p.disabled=true;if(this.form.t)this.form.t.disabled=true;this.form.submit()">{opz_reg}</select></label>'
               + (f'<input type="hidden" name="t" value="{html.escape(scelta_t, quote=True)}">' if scelta_t else '')
               + selettore_t + selettore_p + '</form>')
    corpo = (
        f'<div class="card flat" style="padding:8px 12px;overflow:visible;position:relative;z-index:40">{comandi}</div>'
        '<div class="row wrap" style="gap:10px;align-items:center;margin-top:8px">'
        + freccia(prima, '◀ pagina prima', 'pagina precedente')
        + f'<b>{html.escape(doc.name.replace("Sale_con_Marasino_", ""))}</b><span class="muted small">pagina {i + 1} di {len(pagine)} · {len(righe)} righe</span>'
        + '<span class="grow"></span>' + freccia(dopo, 'pagina dopo ▶', 'pagina successiva')
        + '</div>'
        '<div class="row" style="gap:12px;align-items:flex-start;margin-top:10px">'
        f'<div class="card flat" style="flex:1 1 50%;min-width:0;padding:6px"><img src="/anteprima/{part.pk}.jpg?w=g" alt="pagina" style="width:100%;height:auto;display:block"></div>'
        f'<div class="card flat" style="flex:1 1 50%;min-width:0;max-height:82vh;overflow:auto;padding:10px 12px;font:14px/1.6 ui-monospace,Consolas,monospace;white-space:pre-wrap">{testo}</div>'
        '<div id="sf-striscia" style="display:none;position:fixed;z-index:999;pointer-events:none;background:#fff;border:1px solid #bbb;border-radius:4px;box-shadow:0 4px 14px rgba(0,0,0,.3);padding:4px"><img id="sf-img" style="display:block;max-width:min(900px,80vw);max-height:200px"></div>'
        '<style>.sf-r:hover{background:#fff3c4}</style>'
        '<script>(function(){var box=document.getElementById("sf-striscia"),img=document.getElementById("sf-img"),last="";'
        'document.addEventListener("mouseover",function(e){var r=e.target.closest(".sf-r");if(!r){box.style.display="none";return}'
        'var l=r.dataset.lid;if(l!==last){last=l;img.src="/goocr/claude/mani/striscia/"+l+".png"}box.style.display="block"});'
        'document.addEventListener("mousemove",function(e){box.style.left=Math.min(e.clientX+16,window.innerWidth-420)+"px";box.style.top=Math.min(e.clientY+16,window.innerHeight-230)+"px"});})();</script>'
        '</div>'
        '<script>document.addEventListener("keydown",function(e){if(/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName))return;'
        'var a=document.querySelector(\'a[title="pagina precedente"]\'),b=document.querySelector(\'a[title="pagina successiva"]\');'
        'if(e.key==="ArrowLeft"&&a)location.href=a.href;if(e.key==="ArrowRight"&&b)location.href=b.href;});</script>')
    return guscio(request, 'Sfoglia le pagine · ' + doc.name, 'tra', corpo)


def _conteggi(doc, nomi):
    """Per ogni trascrizione del registro: segmenti (righe con testo), parole e caratteri trascritti."""
    from core.models import LineTranscription
    out = {}
    for nome in nomi:
        seg = par = car = 0
        pagine = set()
        for parte, testo in LineTranscription.objects.filter(transcription__document=doc, transcription__name=nome,
                                                             transcription__archived=False).exclude(content='')\
                .values_list('line__document_part_id', 'content').iterator(chunk_size=5000):
            seg += 1
            par += len(testo.split())
            car += len(testo)
            pagine.add(parte)
        out[nome] = (len(pagine), seg, par, car)
    return out


def _n(x):
    return f'{x:,}'.replace(',', '.')


def _riassunto(c):
    if not c:
        return 'nessun testo'
    pag, seg, par, car = c
    return f'{_n(pag)} pagine, {_n(seg)} segmenti, {_n(par)} parole, {_n(car)} caratteri'


def _scegli(request, docs):
    from .ui import guscio
    opz = ''.join(f'<option value="{d.pk}">{html.escape(d.name.replace("Sale_con_Marasino_", ""))}</option>' for d in docs.order_by('name'))
    corpo = ('<div class="card flat" style="padding:14px"><form method="get" class="row wrap" style="gap:10px">'
             f'<label class="small muted">Registro <select name="registro">{opz}</select></label>'
             '<button class="btn btn-s">Apri</button></form></div>')
    return guscio(request, 'Sfoglia le pagine', 'tra', corpo)
