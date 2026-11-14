"""elParet: il flusso di lavoro in un disegno: caricamenti, catena di montaggio (1-4), correzioni, addestramento,
autopilota, controllo di coerenza, code. Disegno statico in SVG; i colori usano le variabili del tema."""
import html

W, H = 1180, 560


def _box(x, y, w, h, titolo, testo='', tipo='fase'):
    dash = ' stroke-dasharray="6 4"' if tipo == 'controllo' else ''
    fill = {'fase': 'var(--surf)', 'carico': 'var(--zb)', 'controllo': 'var(--surf)', 'addestra': 'var(--zb)'}.get(tipo, 'var(--surf)')
    righe = [f'<tspan x="{x + w / 2}" dy="0">{html.escape(titolo)}</tspan>']
    for r in (testo.split('\n') if testo else []):
        righe.append(f'<tspan x="{x + w / 2}" dy="15" font-size="11" font-weight="400" fill="var(--mu)">{html.escape(r)}</tspan>')
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="var(--ln)" stroke-width="1.5"{dash}/>'
            f'<text x="{x + w / 2}" y="{y + 22}" text-anchor="middle" font-size="13" font-weight="600" fill="currentColor">'
            + ''.join(righe) + '</text>')


def _freccia(pts, tratteggio=False, etichetta=None, pos=None):
    d = 'M' + ' L'.join(f'{x},{y}' for x, y in pts)
    dash = ' stroke-dasharray="5 4"' if tratteggio else ''
    out = f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="1.6" marker-end="url(#fr)"{dash}/>'
    if etichetta and pos:
        out += (f'<text x="{pos[0]}" y="{pos[1]}" font-size="11" fill="var(--mu)" text-anchor="middle">'
                f'{html.escape(etichetta)}</text>')
    return out


def flowchart_svg():
    y1, h1, w, x = 70, 78, 140, lambda i: 20 + i * 158
    e = []
    # fila 1: caricamento e catena di montaggio
    e.append(_box(x(0), y1, w, h1, 'Caricamento', 'zip Antenati\no upload pagine', 'carico'))
    e.append(_box(x(1), y1, w, h1, 'Conversione', 'immagine\n(automatica)', 'carico'))
    e.append(_box(x(2), y1, w, h1, '1. Segmentazione', 'linee e regioni\nGPU'))
    e.append(_box(x(3), y1, w, h1, '2. Pulizia pagina', 'ritaglio e strisce\nCPU, solo se accesi'))
    e.append(_box(x(4), y1, w, h1, '3. Trascrizione', 'modello kraken\nGPU, coda live'))
    e.append(_box(x(5), y1, w, h1, '4. Indicizzazione', 'pagina per pagina\nCPU'))
    e.append(_box(x(6), y1, w, h1, 'Archivio', 'eventi, persone,\nalbero, Excel'))
    cy1 = y1 + h1 / 2
    for i in range(6):
        e.append(_freccia([(x(i) + w, cy1), (x(i + 1), cy1)]))
    # fila 2: chi alimenta e corregge la catena
    y2, h2 = 250, 78
    e.append(_box(x(0), y2, w, h2, 'Lotto Antenati', 'crea i registri e\nli fa segmentare', 'carico'))
    e.append(_box(x(2), y2, x(3) + w - x(2), h2, 'Autopilota (ogni 10 min)', 'segmenta tutto → applica l\'ultimo modello\n→ aggiorna archivio → addestra → ricomincia', 'addestra'))
    e.append(_box(x(5), y2, w, h2, 'Correzione a mano', 'editor di pagina\n(fa rifare l\'indice)'))
    e.append(_box(x(6), y2, w, h2, 'Addestramento', 'con 256 righe nuove\nda Oracolo o utente'))
    cy2 = y2 + h2 / 2
    e.append(_freccia([(x(0) + w / 2, y1 + h1), (x(0) + w / 2, y2)]))          # lotto -> caricamento
    e.append(_freccia([(x(6) + w / 2, y2), (x(6) + w / 2, y2 - 14), (x(4) + w - 14, y2 - 14), (x(4) + w - 14, y1 + h1)], etichetta='modello nuovo', pos=(x(5) + 20, y2 - 20)))
    e.append(_freccia([(x(5) + w / 2, y2), (x(5) + w / 2, y1 + h1)], etichetta='indice da rifare', pos=(x(5) + w / 2 + 6, y2 - 60)))
    # fila 3: controllo di coerenza e code
    y3, h3 = 390, 92
    e.append(_box(x(0), y3, 2 * w + 20, h3, 'Controllo di coerenza (ogni 5 min)',
                  'confronta gli istanti di ogni pagina: se una fase è più vecchia\n'
                  'di quella che la precede, la rimette in coda con le fasi a valle', 'controllo'))
    e.append(_box(x(3) + 10, y3, 3 * w, h3, 'Code di lavoro',
                  'GPU: segmentazione e trascrizione · CPU: pulizia e indice\n'
                  'live: trascrizione prioritaria · sospesi ripresi dopo 1 ora', 'carico'))
    e.append(_freccia([(x(0) + (2 * w + 20) / 2, y3), (x(0) + (2 * w + 20) / 2, y1 + h1 + 4), (x(2) + w / 2 - 14, y1 + h1 + 4)], tratteggio=True))
    e.append(_freccia([(x(2) + w / 2 + 14, y1 + h1 + 4), (x(4) + w / 2, y1 + h1 + 4)], tratteggio=True))
    e.append(_freccia([(x(3) + 10 + 3 * w / 2, y3), (x(3) + 10 + 3 * w / 2, y1 + h1 + 4), (x(5) + w / 2 + 20, y1 + h1 + 4)], tratteggio=True))
    # legenda
    ly = 512
    e.append(f'<text x="20" y="{ly}" font-size="12" fill="var(--mu)">Linee continue: il lavoro passa alla fase successiva. '
             f'Tratteggiate: il controllo rimette in coda, o l\'addestramento promuove un nuovo modello.</text>')
    e.append(f'<text x="20" y="{ly + 20}" font-size="12" fill="var(--mu)">Catena: una fase vale solo se più recente di quella che la precede. '
             f'Correggere una pagina a mano o cambiare ritaglio e strisce fa rifare le fasi a valle.</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px;color:var(--tx)" role="img" '
            f'aria-label="Flusso di lavoro di elParet">'
            '<defs><marker id="fr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>'
            + ''.join(e) + '</svg>')
