"""elParet: indice delle revisioni, nelle impostazioni (menu utente → Impostazioni).

L'elenco viene dalla storia git di goocr_claude/ (hash, data, titolo del commit).
Quando si fa un commit nuovo, aggiungi una riga in cima a REVISIONI.
"""
import html

from django.http import HttpResponse

from .ui import guscio

# (revisione, data, descrizione) — più recente in cima
REVISIONI = [
    ('f4d56c54', '2026-11-13', 'v12: correzione lavori fantasma e interruttore GPU'),
    ('9bcb7fa9', '2026-11-13', 'Punto di partenza della v12 (stato prima della correzione)'),
    ('bd1290c0', '2026-11-09', 'Interfaccia nuova: archivio, documenti, pagine, lavori, logo a strati'),
    ('33d6303a', '2026-11-09', 'Banco di prova fisso tra versioni del modello'),
    ('0c0ba5f6', '2026-11-09', 'Addestramento da collezione con pagine Claude, prove automatiche'),
    ('84ed556c', '2026-11-09', 'Campagne automatiche con Claude; lotto_antenati'),
    ('9f451fa6', '2026-11-08', 'Pannello lavori, interruttore GPU, scambio con Claude, ora italiana, controlli di salute'),
    ('6a1e4703', '2026-11-08', 'Scambio rapido con Claude via chat'),
]


def _scheda_video():
    from .gpu import FASI
    return (
        '<section class="card" style="max-width:900px;margin:16px auto;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Scheda video per fase</h2>'
        '<p class="small muted">Ogni fase sceglie la scheda video o il processore. «Automatico» usa la scheda video, '
        'e il processore solo mentre un addestramento è in corso (scelta più efficiente, predefinita). La scelta vale dal lavoro successivo.</p>'
        '<div style="overflow-x:auto"><table><thead><tr><th>Fase</th><th>Scelta</th><th>Ora usa</th></tr></thead><tbody>'
        + ''.join(
            f'<tr><td>{html.escape(nome)}</td><td><select data-fase="{f}">'
            '<option value="auto">automatico</option><option value="gpu">sempre scheda video</option>'
            '<option value="cpu">sempre processore</option></select></td><td class="small" id="uso-{f}"></td></tr>'
            for f, nome in FASI.items())
        + '</tbody></table></div>'
        '<script>(function(){var ops={credentials:"same-origin"};'
        'function carica(m){var o=Object.assign({},ops);if(m){o.method="POST";o.headers={"Content-Type":"application/json","X-CSRFToken":ELP.csrf()};o.body=JSON.stringify(m)}'
        'fetch("/goocr/claude/gpu.json",o).then(function(r){return r.json()}).then(function(d){d.fasi.forEach(function(x){'
        'var s=document.querySelector("select[data-fase="+JSON.stringify(x.fase)+"]");if(s)s.value=x.modo;'
        'var u=document.getElementById("uso-"+x.fase);if(u)u.textContent=(x.dispositivo==="cpu"?"processore":"scheda video")+" ("+x.motivo+")"})})}'
        'document.querySelectorAll("select[data-fase]").forEach(function(s){s.onchange=function(){carica({fase:s.dataset.fase,modo:s.value})}});'
        'carica();})();</script></section>')


def impostazioni(request):
    righe = ''.join(
        f'<tr><td class="muted">{html.escape(d)}</td><td><code>{html.escape(r)}</code></td>'
        f'<td>{html.escape(t)}</td></tr>'
        for r, d, t in REVISIONI)
    corpo = (
        '<section class="card" style="max-width:900px;margin:16px auto;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Indice delle revisioni</h2>'
        f'<p class="small muted">{len(REVISIONI)} revisioni di elParet, dalla più recente.</p>'
        '<div style="overflow-x:auto"><table><thead><tr><th>Data</th><th>Revisione</th><th>Descrizione</th></tr></thead>'
        f'<tbody>{righe}</tbody></table></div></section>')
    return guscio(request, 'Impostazioni', 'impostazioni', _scheda_video() + corpo)
