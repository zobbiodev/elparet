"""Pagina /oracolo-gemini/: stato dell'Oracolo temporaneo, spesa, avvio su un registro, registro delle chiamate."""
import html

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.middleware.csrf import get_token
from django.shortcuts import redirect

from . import config
from .client import riattiva, spesa_eur, stato

FUNZIONI = {'libera': 'B · pagina intera letta da Gemini, abbinata alle righe', 'pagina': 'B · pagina per strisce di righe', 'correzione': 'A · correzione delle righe incerte',
            'tabella': 'C · estrazione tabellare A2A'}


def _pagine(testo, totale):
    """«tutte», «1-5», «3,7,10-12» → numeri di pagina (da 1)."""
    testo = (testo or '').strip().lower()
    if testo in ('', 'tutte'):
        return list(range(1, totale + 1))
    out = []
    for pezzo in testo.replace(' ', '').split(','):
        a, _, b = pezzo.partition('-')
        if a.isdigit():
            out += list(range(int(a), int(b) + 1)) if b.isdigit() else [int(a)]
    return [n for n in dict.fromkeys(out) if 1 <= n <= totale]


@login_required
def pagina(request):
    from core.models import Document, DocumentPart
    from ..archivio import _documenti
    from ..models import ChiamataOracolo
    from ..tasks import oracolo_gemini
    from ..ui import guscio, tabella
    msg = ''
    if request.method == 'POST':
        azione = request.POST.get('azione')
        if azione == 'riattiva':
            riattiva()
            return redirect(request.path)
        if azione == 'confronta':
            oracolo_gemini.apply_async(kwargs={'funzione': 'confronto', 'part_pk': 5, 'user_pk': request.user.pk}, queue='low-priority')
            msg = 'Confronto avviato su 5 pagine con righe validate: il risultato compare nel registro delle chiamate e in media/oracolo_gemini/confronto.json.'
        if azione == 'avvia':
            try:
                pk_doc = int(request.POST.get('documento', '0').split(' ')[0])
                doc = _documenti(request.user).filter(pk=pk_doc).values_list('pk', flat=True).first()
                nome_doc = _documenti(request.user).filter(pk=pk_doc).values_list('name', flat=True).first() or ''
            except ValueError:
                doc = None
            if doc is None:
                msg = 'Registro non trovato.'
            else:
                parti = list(DocumentPart.objects.filter(document_id=doc).order_by('order').values_list('pk', flat=True))
                scelte = [parti[n - 1] for n in _pagine(request.POST.get('pagine'), len(parti))]
                funzione = request.POST.get('funzione') if request.POST.get('funzione') in FUNZIONI else 'pagina'
                profilo = 'pro' if request.POST.get('profilo') == 'pro' else 'flash'
                for pk in scelte:
                    oracolo_gemini.apply_async(kwargs={'funzione': funzione, 'part_pk': pk, 'profilo': profilo,
                                                       'user_pk': request.user.pk}, queue='low-priority')
                msg = f'{len(scelte)} pagine di «{html.escape(nome_doc)}» in coda ({FUNZIONI[funzione]}, profilo {profilo}).'
    oracolo, motivo = stato()
    spesa = spesa_eur()
    per = {(r['profilo'], r['funzione']): r for r in ChiamataOracolo.objects.values('profilo', 'funzione').annotate(
        n=Count('pk'), eur=Sum('costo_eur'), tin=Sum('token_ingresso'), tout=Sum('token_uscita'))}
    righe_tot = [{'profilo': p, 'funzione': f, 'n': r['n'], 'tin': r['tin'] or 0, 'tout': r['tout'] or 0,
                  'eur': float(r['eur'] or 0)} for (p, f), r in per.items()]
    chiamate = [{'quando': c.quando.strftime('%d/%m %H:%M:%S'), 'funzione': c.funzione, 'profilo': c.profilo, 'modello': c.modello,
                 'parte': c.parte or '', 'tin': c.token_ingresso, 'tout': c.token_uscita, 'rag': c.token_ragionamento,
                 'eur': float(c.costo_eur), 's': c.secondi, 'esito': c.esito, 'errore': c.errore}
                for c in ChiamataOracolo.objects.order_by('-quando')[:300]]
    docs = ''.join(f'<option value="{pk} — {html.escape(nome)}">' for pk, nome in _documenti(request.user).order_by('name').values_list('pk', 'name'))
    colore = '#2f6b3a' if oracolo == 'gemini-vertex' else '#b35c00'
    corpo = f"""
<div class="card" style="display:flex;gap:24px;flex-wrap:wrap;align-items:baseline">
  <div><b>Oracolo in uso</b><br><span style="color:{colore};font-weight:700">{oracolo}</span> · {html.escape(motivo)}</div>
  <div><b>Spesa registrata</b><br>{spesa:.2f} € su {config.tetto_eur():.0f} € · scadenza {config.scadenza():%d/%m/%Y}</div>
  <div><b>Modelli</b><br>flash: {html.escape(config.modello('flash') or '—')} · pro: {html.escape(config.modello('pro') or '—')} · {html.escape(config.regione())}</div>
  <form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">
    <button name="azione" value="riattiva">Riattiva dopo una sospensione</button></form>
</div>
{f'<p class="card">{msg}</p>' if msg else ''}
<form method="post" class="card" style="display:flex;gap:10px;flex-wrap:wrap;align-items:end">
  <input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">
  <label>Registro<br><input name="documento" list="og-doc" size="60" value="293 — Archivio parrocchiale Sale Marasino 1738-1816 Battesimi"></label>
  <datalist id="og-doc">{docs}</datalist>
  <label>Pagine<br><input name="pagine" value="1-5" size="10" title="tutte, 1-5, 3,7,10-12"></label>
  <label>Funzione<br><select name="funzione">{''.join(f'<option value="{k}">{v}</option>' for k, v in FUNZIONI.items())}</select></label>
  <label>Profilo<br><select name="profilo"><option value="flash">flash (economico)</option><option value="pro">pro (righe difficili)</option></select></label>
  <button name="azione" value="avvia">Manda a Gemini</button>
  <button name="azione" value="confronta" title="5 pagine con righe validate: Kraken, flash e pro, con il CER">Confronto con il CER</button>
</form>
<h3>Spesa per profilo e funzione</h3>
{tabella([{'k': 'profilo', 'n': 'Profilo'}, {'k': 'funzione', 'n': 'Funzione'}, {'k': 'n', 'n': 'Chiamate', 'cls': 'num'},
          {'k': 'tin', 'n': 'Token in ingresso', 'cls': 'num'}, {'k': 'tout', 'n': 'Token in uscita', 'cls': 'num'},
          {'k': 'eur', 'n': 'Costo stimato €', 'cls': 'num'}], righe_tot, 'eur', -1)}
<h3>Ultime chiamate</h3>
{tabella([{'k': 'quando', 'n': 'Quando'}, {'k': 'funzione', 'n': 'Funzione'}, {'k': 'profilo', 'n': 'Profilo'},
          {'k': 'modello', 'n': 'Modello'}, {'k': 'parte', 'n': 'Pagina (id)', 'cls': 'num'},
          {'k': 'tin', 'n': 'Token in', 'cls': 'num'}, {'k': 'tout', 'n': 'Token out', 'cls': 'num'},
          {'k': 'rag', 'n': 'di cui ragionamento', 'cls': 'num'}, {'k': 'eur', 'n': '€', 'cls': 'num'},
          {'k': 's', 'n': 'Secondi', 'cls': 'num'}, {'k': 'esito', 'n': 'Esito'}, {'k': 'errore', 'n': 'Errore'}], chiamate, 'quando', -1)}
<p>La spesa vera è nella console di Google Cloud (Fatturazione → Report), con qualche ora di ritardo: qui è la stima immediata.</p>
"""
    return guscio(request, 'Oracolo temporaneo Gemini', 'oracolo', corpo)


@login_required
def confronto_pagina(request, part_pk):
    """Sola lettura: l'immagine della pagina e, riga per riga, Gemini a confronto con le trascrizioni Kraken.
    Usa solo righe e trascrizioni (non l'editor), così funziona anche prima delle migrazioni di eScriptorium sui tipi."""
    from django.http import Http404
    from core.models import DocumentPart, Line, LineTranscription
    from ..archivio import _documenti
    from ..ui import guscio, tabella
    info = (DocumentPart.objects.filter(pk=part_pk, document__in=_documenti(request.user).values('pk'))
            .values('pk', 'order', 'image', 'document_id', 'document__name').first())
    if not info:
        raise Http404
    geo = list(Line.objects.filter(document_part_id=part_pk).order_by('order').values_list('pk', 'mask', 'baseline'))
    righe = [g[0] for g in geo]
    from PIL import Image as _Im
    from django.conf import settings as _st
    import os as _os, json as _json
    with _Im.open(_os.path.join(_st.MEDIA_ROOT, info['image'])) as _im:
        larg, alt = _im.size
    forme = []
    for _pk, mask, base in geo:
        pts = mask or base or []
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if not mask:   # solo linea di base: un rettangolo sopra
                ys = ys + [min(ys) - 60]
            forme.append({'p': ' '.join(f'{int(x)},{int(y)}' for x, y in pts) if mask else '',
                          'b': [min(xs), min(ys), max(xs), max(ys)]})
        else:
            forme.append(None)
    livelli = {}
    for lid, nome, testo in (LineTranscription.objects.filter(line__document_part_id=part_pk)
                             .values_list('line_id', 'transcription__name', 'content')):
        livelli.setdefault(nome, {})[lid] = testo
    gem = [n for n in livelli if n.startswith('Oracolo Gemini')]
    kr = sorted((n for n in livelli if n.startswith('kraken:')), key=lambda n: -sum(1 for t in livelli[n].values() if t))[:2]
    cols = [{'k': 'n', 'n': 'Riga', 'cls': 'num'}] + [{'k': f'c{i}', 'n': n.replace('kraken:', 'Kraken ')} for i, n in enumerate(gem + kr)]
    dati = []
    for i, lid in enumerate(righe, 1):
        r = {'n': i}
        for j, n in enumerate(gem + kr):
            r[f'c{j}'] = livelli[n].get(lid, '')
        dati.append(r)
    pagine = list(DocumentPart.objects.filter(document_id=info['document_id'], pk__in=LineTranscription.objects.filter(
        transcription__name__startswith='Oracolo Gemini').values('line__document_part_id')).order_by('order').values_list('pk', 'order'))
    nav = ' · '.join(f'<a href="../{pk}/">{o + 1}</a>' if pk != part_pk else f'<b>{o + 1}</b>' for pk, o in pagine)
    corpo = f"""<p class="card">{html.escape(info['document__name'])} · pagina {info['order'] + 1} · {len(righe)} righe ·
pagine trascritte da Gemini: {nav}</p>
<div style="display:grid;grid-template-columns:minmax(280px,38%) minmax(0,1fr);gap:12px;align-items:start">
<div id="og-pag" style="position:sticky;top:8px;min-width:0">
  <div style="position:relative">
    <img id="og-img" src="/media/{html.escape(info['image'])}" style="width:100%;display:block;border:1px solid #ccc">
    <svg id="og-svg" viewBox="0 0 {larg} {alt}" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none"></svg>
  </div>
</div>
<div style="min-width:0">
  <div id="og-zoom" class="card" style="position:sticky;top:8px;z-index:2;height:150px;box-sizing:border-box;overflow:hidden;background:#fff">
    <div style="font-size:12px;color:#666">Passa sopra una riga della tabella per vederla qui, ingrandita, e sull'immagine.</div>
  </div>
  <div id="og-tab" style="min-width:0;overflow-x:auto">{tabella(cols, dati, 'n', 1)}</div>
</div>
</div>
<script>
(function(){{
  var F = {_json.dumps(forme)}, W = {larg}, H = {alt}, SRC = "/media/{html.escape(info['image'])}";
  var svg = document.getElementById('og-svg'), zoom = document.getElementById('og-zoom'), ns = 'http://www.w3.org/2000/svg';
  var corrente = 0;
  function mostra(n){{
    if (n === corrente) return; corrente = n;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var f = F[n - 1]; if (!f) return;
    var el;
    if (f.p) {{ el = document.createElementNS(ns, 'polygon'); el.setAttribute('points', f.p); }}
    else {{ el = document.createElementNS(ns, 'rect'); el.setAttribute('x', f.b[0]); el.setAttribute('y', f.b[1]);
            el.setAttribute('width', f.b[2] - f.b[0]); el.setAttribute('height', f.b[3] - f.b[1]); }}
    el.setAttribute('fill', 'rgba(255,200,0,.30)'); el.setAttribute('stroke', '#d40000'); el.setAttribute('stroke-width', Math.max(3, W / 400));
    svg.appendChild(el);
    var bw = f.b[2] - f.b[0], bh = f.b[3] - f.b[1], m = bh * 0.35;
    var x0 = Math.max(0, f.b[0] - m), y0 = Math.max(0, f.b[1] - m), w = Math.min(W - x0, bw + 2 * m), h = Math.min(H - y0, bh + 2 * m);
    var larg = zoom.clientWidth - 24, sc = Math.min(larg / w, 110 / h);
    zoom.innerHTML = '<div style="font-size:12px;color:#666;margin-bottom:4px">Riga ' + n + ' nel documento originale</div>' +
      '<div style="width:' + Math.round(w * sc) + 'px;height:' + Math.round(h * sc) + 'px;background:url(' + SRC + ') no-repeat;' +
      'background-size:' + Math.round(W * sc) + 'px ' + Math.round(H * sc) + 'px;background-position:-' + Math.round(x0 * sc) + 'px -' + Math.round(y0 * sc) + 'px"></div>';
  }}
  document.getElementById('og-tab').addEventListener('mouseover', function(e){{
    var tr = e.target.closest('tr'); if (!tr || !tr.cells.length) return;
    var n = parseInt(tr.cells[0].textContent, 10); if (n > 0) mostra(n);
  }});
}})();
</script>"""
    return guscio(request, 'Trascrizione Gemini a confronto', 'oracolo', corpo)


@login_required
def lettura_libera(request, part_pk, profilo='flash'):
    """Sola lettura: la pagina letta da Gemini per intero (modalità «pagina intera»), riga per riga nel suo ordine;
    al passaggio del mouse il riquadro di Gemini si evidenzia sull'immagine e la riga originale compare ingrandita."""
    import json as _json
    import os as _os
    from django.conf import settings as _st
    from django.http import Http404
    from core.models import DocumentPart
    from ..archivio import _documenti
    from ..ui import guscio, tabella
    from .funzioni import CARTELLA
    info = (DocumentPart.objects.filter(pk=part_pk, document__in=_documenti(request.user).values('pk'))
            .values('pk', 'order', 'image', 'document_id', 'document__name').first())
    percorso = _os.path.join(CARTELLA, f'libera_{part_pk}_{profilo}.json')
    if not info or not _os.path.exists(percorso):
        raise Http404
    with open(percorso, encoding='utf-8') as f:
        d = _json.load(f)
    W, H = d['larghezza'], d['altezza']
    forme = [r['box'] for r in d['lette']]
    dati = [{'n': i, 'testo': r['testo']} for i, r in enumerate(d['lette'], 1)]
    altre = sorted(int(n.split('_')[1]) for n in _os.listdir(CARTELLA) if n.startswith('libera_') and n.endswith(f'_{profilo}.json'))
    ordine = dict(DocumentPart.objects.filter(pk__in=altre).values_list('pk', 'order'))
    nav = ' · '.join(f'<a href="../{pk}/">{ordine[pk] + 1}</a>' if pk != part_pk else f'<b>{ordine[pk] + 1}</b>'
                     for pk in sorted(altre, key=lambda k: ordine.get(k, 0)) if pk in ordine)
    src = '/media/' + html.escape(info['image'])
    corpo = f"""<p class="card">{html.escape(info['document__name'])} · pagina {info['order'] + 1} · {len(dati)} righe lette da Gemini ({profilo}, pagina intera) ·
altre pagine: {nav} · <a href="../../pagina/{part_pk}/">confronto con Kraken sulle righe di elParet</a></p>
<div style="display:grid;grid-template-columns:minmax(280px,38%) minmax(0,1fr);gap:12px;align-items:start">
<div style="position:sticky;top:8px;min-width:0"><div style="position:relative">
  <img src="{src}" style="width:100%;display:block;border:1px solid #ccc">
  <svg id="og-svg" viewBox="0 0 {W} {H}" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none"></svg>
</div></div>
<div style="min-width:0">
  <div id="og-zoom" class="card" style="position:sticky;top:8px;z-index:2;height:150px;box-sizing:border-box;overflow:hidden;background:#fff">
    <div style="font-size:12px;color:#666">Passa sopra una riga per vederla evidenziata sull'immagine e ingrandita qui. Il riquadro è quello indicato da Gemini: può essere spostato di mezza riga.</div>
  </div>
  <div id="og-tab" style="min-width:0;overflow-x:auto">{tabella([{'k': 'n', 'n': 'Riga', 'cls': 'num'}, {'k': 'testo', 'n': 'Lettura di Gemini'}], dati, 'n', 1)}</div>
</div></div>
<script>
(function(){{
  var F = {_json.dumps(forme)}, W = {W}, H = {H}, SRC = "{src}";
  var svg = document.getElementById('og-svg'), zoom = document.getElementById('og-zoom'), ns = 'http://www.w3.org/2000/svg', cur = 0;
  function mostra(n){{
    if (n === cur) return; cur = n;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    var b = F[n - 1]; if (!b) {{ zoom.innerHTML = '<div style="font-size:12px;color:#666">Riga ' + n + ': Gemini non ha indicato il riquadro</div>'; return; }}
    var el = document.createElementNS(ns, 'rect');
    el.setAttribute('x', b[0]); el.setAttribute('y', b[1]); el.setAttribute('width', b[2] - b[0]); el.setAttribute('height', b[3] - b[1]);
    el.setAttribute('fill', 'rgba(255,200,0,.30)'); el.setAttribute('stroke', '#d40000'); el.setAttribute('stroke-width', Math.max(3, W / 400));
    svg.appendChild(el);
    var bw = b[2] - b[0], bh = b[3] - b[1], m = bh * 0.6;
    var x0 = Math.max(0, b[0] - m), y0 = Math.max(0, b[1] - m), w = Math.min(W - x0, bw + 2 * m), h = Math.min(H - y0, bh + 2 * m);
    var sc = Math.min((zoom.clientWidth - 24) / w, 110 / h);
    zoom.innerHTML = '<div style="font-size:12px;color:#666;margin-bottom:4px">Riga ' + n + ' (riquadro di Gemini, con un margine sopra e sotto)</div>' +
      '<div style="width:' + Math.round(w * sc) + 'px;height:' + Math.round(h * sc) + 'px;background:url(' + SRC + ') no-repeat;background-size:' +
      Math.round(W * sc) + 'px ' + Math.round(H * sc) + 'px;background-position:-' + Math.round(x0 * sc) + 'px -' + Math.round(y0 * sc) + 'px"></div>';
  }}
  document.getElementById('og-tab').addEventListener('mouseover', function(e){{
    var tr = e.target.closest('tr'); if (!tr || !tr.cells.length) return;
    var n = parseInt(tr.cells[0].textContent, 10); if (n > 0) mostra(n);
  }});
}})();
</script>"""
    return guscio(request, 'Lettura di Gemini, pagina intera', 'oracolo', corpo)
