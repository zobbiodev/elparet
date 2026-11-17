"""elParet: albero genealogico da stampare, costruito dal GEDCOM caricato (vedi interesse.py).

Albero a ventaglio di antenati: la persona scelta a sinistra, i genitori a destra, poi i nonni, e così via.
Ogni persona è un riquadro con nome, anni di nascita e di morte, luogo. Dove manca un antenato
(vivente, non nel file, o sconosciuto) resta un riquadro vuoto tratteggiato.

Pagina di stampa: A4 orizzontale, il tasto «Stampa» apre la finestra di stampa del browser.
"""
import html
import os

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse

from .interesse import albero

W, H, GAP_X, GAP_Y = 210, 50, 70, 8
ROW = H + GAP_Y
MARGINE = 12
GENERAZIONI_MAX = 6


def _persone(user):
    a = albero(user)
    if not a:
        return {}, None
    return {p['id']: p for p in a.get('persone', [])}, a


def _nome(p):
    return f"{p.get('nomi', '')} {p.get('cognome', '')}".strip() or '(senza nome)'


def _anni(p):
    nasc, morte = p.get('nasc'), p.get('morte')
    if not nasc and not morte:
        return ''
    return f"{nasc or '?'} – {morte or '?'}"


def albero_svg(persone, radice, generazioni=4):
    """SVG dell'albero degli antenati di «radice» fino a «generazioni» generazioni."""
    G = max(1, min(GENERAZIONI_MAX, generazioni))
    righe_tot = 2 ** G
    larghezza = MARGINE * 2 + (G + 1) * W + G * GAP_X
    altezza = MARGINE * 2 + righe_tot * ROW
    pos = {}      # (generazione, slot) -> (x, y_centro, persona id o None)
    elementi = []

    def centro(g, k):
        span = 2 ** (G - g)
        return MARGINE + (k * span + span / 2) * ROW - GAP_Y / 2

    def xs(g):
        return MARGINE + g * (W + GAP_X)

    # riga di ciascuno: generazione g, slot k; padre = (g+1, 2k), madre = (g+1, 2k+1)
    def visita(g, k, pid):
        pos[(g, k)] = (xs(g), centro(g, k), pid)
        if g >= G:
            return
        p = persone.get(pid) if pid else None
        visita(g + 1, 2 * k, p.get('padre_id') if p and p.get('padre_id') in persone else None)
        visita(g + 1, 2 * k + 1, p.get('madre_id') if p and p.get('madre_id') in persone else None)

    visita(0, 0, radice if radice in persone else None)

    # linee: dal riquadro del figlio al riquadro del genitore
    for (g, k), (x, y, pid) in pos.items():
        if g >= G or pid is None:
            continue
        for figlio in (2 * k, 2 * k + 1):
            _, y2, pid2 = pos[(g + 1, figlio)]
            x1, x2 = x + W, xs(g + 1)
            xm = x1 + GAP_X / 2
            elementi.append(f'<path d="M{x1},{y} H{xm} V{y2} H{x2}" fill="none" stroke="#888" stroke-width="1"/>')

    for (g, k), (x, y, pid) in sorted(pos.items()):
        if pid is None:
            elementi.append(f'<rect x="{x}" y="{y - H / 2}" width="{W}" height="{H}" rx="4" fill="none" '
                            f'stroke="#bbb" stroke-dasharray="4 3"/>')
            continue
        p = persone[pid]
        riga1 = html.escape(_nome(p)[:34])
        riga2 = html.escape(_anni(p) + ('  ' + p['luoghi'].split(' | ')[0][:30] if p.get('luoghi') else ''))
        elementi.append(
            f'<g><rect x="{x}" y="{y - H / 2}" width="{W}" height="{H}" rx="4" fill="#fff" stroke="#333" stroke-width="1"/>'
            f'<text x="{x + 8}" y="{y - 6}" font-size="13" font-weight="600" font-family="Georgia,serif" fill="#111">{riga1}</text>'
            f'<text x="{x + 8}" y="{y + 12}" font-size="10.5" font-family="Roboto,Arial,sans-serif" fill="#444">{riga2}</text></g>')

    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {larghezza} {altezza}" '
            f'width="100%">' + ''.join(elementi) + '</svg>')


def _scelta(persone, selezionata):
    """Elenco delle persone per la scelta della radice (cognome, nome, anni)."""
    opzioni = []
    for pid, p in sorted(persone.items(), key=lambda x: (x[1].get('cognome') or '', x[1].get('nomi') or '')):
        sel = ' selected' if pid == selezionata else ''
        opzioni.append(f'<option value="{html.escape(pid)}"{sel}>{html.escape(_nome(p))} {html.escape(_anni(p))}</option>')
    return ''.join(opzioni)

SCRIPT_ZOOM = """
var el=document.getElementById('svg-albero');
if(el&&window.svgPanZoom){svgPanZoom(el,{zoomEnabled:true,controlIconsEnabled:true,fit:true,center:true,\n  minZoom:0.3,maxZoom:25,mouseWheelZoomEnabled:true,dblClickZoomEnabled:false});}
"""


@login_required
def libreria(request):
    """svg-pan-zoom 3.6.1 (BSD-2, github.com/ariutta/svg-pan-zoom): zoom e spostamento dell'albero."""
    percorso = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vendor', 'svg-pan-zoom.min.js')
    with open(percorso, encoding='utf-8') as f:
        return HttpResponse(f.read(), content_type='application/javascript')


@login_required
def genealogia(request):
    """Albero degli antenati del proprietario del GEDCOM, in una sola schermata: si adatta a larghezza e altezza."""
    from .ui import guscio
    persone, a = _persone(request.user)
    if a is None:
        corpo = ('<div class="box"><p>Nessun albero caricato. Carica il file GEDCOM nella scheda Interesse '
                 '(sezione «Albero»), poi torna qui.</p></div>')
        return guscio(request, 'Albero genealogico', 'albero', corpo, SCRIPT_ZOOM)
    if not a.get('radice_id') or a.get('radice_id') not in persone:
        corpo = ('<div class="box"><p>Per partire dal proprietario del GEDCOM ricarica il file nella scheda Interesse '
                 '(sezione «Albero»): il riepilogo attuale non lo contiene.</p></div>')
        return guscio(request, 'Albero genealogico', 'albero', corpo, SCRIPT_ZOOM)
    radice = request.GET.get('id') if request.GET.get('id') in persone else a['radice_id']
    try:
        gen = int(request.GET.get('gen', 4))
    except ValueError:
        gen = 4
    gen = max(2, min(GENERAZIONI_MAX, gen))
    svg = albero_svg(persone, radice, gen).replace(
        '<svg ', '<svg id="svg-albero" style="display:block;width:100%;height:calc(100vh - 168px);min-height:260px" ', 1)
    persona = persone.get(radice, {})
    corpo = (
        '<div class="riga" style="flex-wrap:wrap"><h1>Albero genealogico</h1>'
        f'<span class="muto">di {html.escape(_nome(persona) if persona else "")}</span>'
        '<a class="btn btn-o btn-s" href="/goocr/claude/fase/albero/" title="Una riga per persona del GEDCOM, con gli eventi collegati">Registro delle persone</a>'
        '<form method="get" class="riga" style="margin-left:auto;flex-wrap:wrap">'
        f'<label>Persona <select name="id" onchange="this.form.submit()" style="max-width:260px">{_scelta(persone, radice)}</select></label>'
        '<label>Generazioni <select name="gen" onchange="this.form.submit()">' +
        ''.join(f'<option{" selected" if n == gen else ""}>{n}</option>' for n in range(2, GENERAZIONI_MAX + 1)) +
        '</select></label></form></div>'
        '<div id="contenitore-albero" style="background:#fff;border:1px solid var(--ln);padding:6px;overflow:hidden">' + svg + '</div>'
        '<script src="/goocr/claude/albero/svg-pan-zoom.js"></script>'
        '<p class="muto" style="font-size:12px;margin:4px 0 0">Partenza: il proprietario del GEDCOM. '
        'Riquadri tratteggiati = antenato non noto.</p>')
    return guscio(request, 'Albero genealogico', 'albero', corpo, SCRIPT_ZOOM)
