"""elParet: il flusso di lavoro in un disegno: caricamenti, catena di montaggio (1-4, con la vettorizzazione
separata dalla rete neurale), correzioni, addestramento, autopilota, controllo di coerenza, code.
Disegno statico in SVG; i colori usano le variabili del tema."""
import html

W, H = 1180, 560
BW, PASSO = 124, 146          # larghezza di un riquadro e passo orizzontale


def x(i):
    return 20 + i * PASSO


def _box(px, py, pw, ph, titolo, testo='', tipo='fase'):
    dash = ' stroke-dasharray="6 4"' if tipo == 'controllo' else ''
    fill = 'var(--zb)' if tipo in ('carico', 'addestra') else 'var(--surf)'
    righe = [f'<tspan x="{px + pw / 2}" dy="0">{html.escape(titolo)}</tspan>']
    for r in (testo.split('\n') if testo else []):
        righe.append(f'<tspan x="{px + pw / 2}" dy="15" font-size="10.5" font-weight="400" fill="var(--mu)">{html.escape(r)}</tspan>')
    return (f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="8" fill="{fill}" stroke="var(--ln)" stroke-width="1.5"{dash}/>'
            f'<text x="{px + pw / 2}" y="{py + 22}" text-anchor="middle" font-size="12" font-weight="600" fill="currentColor">'
            + ''.join(righe) + '</text>')


def _freccia(pts, tratteggio=False, etichetta=None, pos=None):
    d = 'M' + ' L'.join(f'{px},{py}' for px, py in pts)
    dash = ' stroke-dasharray="5 4"' if tratteggio else ''
    out = f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="1.6" marker-end="url(#fr)"{dash}/>'
    if etichetta and pos:
        out += (f'<text x="{pos[0]}" y="{pos[1]}" font-size="11" fill="var(--mu)" text-anchor="middle">'
                f'{html.escape(etichetta)}</text>')
    return out


def flowchart_svg():
    e = []
    y1, h1 = 70, 80
    # fila 1: caricamento e catena di montaggio
    e.append(_box(x(0), y1, BW, h1, 'Caricamento', 'zip Antenati\no upload', 'carico'))
    e.append(_box(x(1), y1, BW, h1, 'Conversione', 'immagine\nautomatica', 'carico'))
    e.append(_box(x(2), y1, BW, h1, '1a. Rete neurale', 'segmentazione\nGPU (o CPU)'))
    e.append(_box(x(3), y1, BW, h1, '1b. Vettorizzazione', 'linee e regioni\nsempre CPU'))
    e.append(_box(x(4), y1, BW, h1, '2. Pulizia pagina', 'ritaglio e strisce\nCPU, se accesi'))
    e.append(_box(x(5), y1, BW, h1, '3. Trascrizione', 'modello kraken\nGPU, coda live'))
    e.append(_box(x(6), y1, BW, h1, '4. Indicizzazione', 'pagina per pagina\nCPU'))
    e.append(_box(x(7), y1, BW, h1, 'Archivio', 'eventi, persone,\nalbero, Excel'))
    cy1 = y1 + h1 / 2
    for i in range(7):
        e.append(_freccia([(x(i) + BW, cy1), (x(i + 1), cy1)]))
    bottom1 = y1 + h1
    # fila 2: chi alimenta e corregge la catena
    y2, h2 = 250, 80
    e.append(_box(x(0), y2, BW, h2, 'Lotto Antenati', 'crea i registri e\nli fa segmentare', 'carico'))
    e.append(_box(x(2), y2, x(4) + BW - x(2), h2, 'Autopilota (ogni 10 min)',
                  'segmenta tutto → applica l\'ultimo modello\n→ aggiorna archivio → addestra → ricomincia', 'addestra'))
    e.append(_box(x(6), y2, BW, h2, 'Correzione a mano', 'editor di pagina\n(fa rifare l\'indice)'))
    e.append(_box(x(7), y2, BW, h2, 'Addestramento', 'con 256 righe nuove\nda Oracolo o utente'))
    cy2 = y2 + h2 / 2
    e.append(_freccia([(x(0) + BW / 2, y1 + h1), (x(0) + BW / 2, y2)]))          # lotto -> caricamento
    e.append(_freccia([(x(7) + BW / 2, y2), (x(7) + BW / 2, y2 - 14), (x(5) + BW - 14, y2 - 14), (x(5) + BW - 14, bottom1)],
                      etichetta='modello nuovo', pos=(x(6) + 6, y2 - 20)))
    e.append(_freccia([(x(6) + BW / 2, y2), (x(6) + BW / 2, bottom1)], etichetta='indice da rifare',
                      pos=(x(6) + BW / 2 + 6, y2 - 60)))
    # fila 3: controllo di coerenza e code
    y3, h3 = 390, 92
    larg_ctrl = 2 * BW + PASSO - 20
    e.append(_box(x(0), y3, larg_ctrl, h3, 'Controllo di coerenza (ogni 5 min)',
                  'confronta gli istanti di ogni pagina: se una fase è più vecchia\n'
                  'di quella che la precede, la rimette in coda con le fasi a valle', 'controllo'))
    e.append(_box(x(4) - 4, y3, 3 * BW + 2 * 10, h3, 'Code di lavoro',
                  'GPU: rete neurale e trascrizione · CPU: vettorizzazione, pulizia, indice\n'
                  'live: trascrizione prioritaria · sospesi ripresi dopo 1 ora', 'carico'))
    e.append(_freccia([(x(0) + larg_ctrl / 2, y3), (x(0) + larg_ctrl / 2, bottom1 + 4), (x(2) + BW / 2 - 14, bottom1 + 4)],
                      tratteggio=True))
    e.append(_freccia([(x(2) + BW / 2 + 14, bottom1 + 4), (x(5) + BW / 2, bottom1 + 4)], tratteggio=True))
    e.append(_freccia([(x(4) - 4 + 3 * BW / 2 + 10, y3), (x(4) - 4 + 3 * BW / 2 + 10, bottom1 + 4), (x(6) + BW / 2 + 20, bottom1 + 4)],
                      tratteggio=True))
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
