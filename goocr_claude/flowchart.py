"""elParet: flusso di lavoro a corsie (utente, CPU, GPU, archivio). Per ogni fase: ingresso, uscita e il tempo
medio per pagina misurato dai lavori recenti (dati reali; «n.d.» dove non si misura)."""
import html

W, H = 1200, 600
LABEL_W = 96            # colonna con il nome della corsia
BW, PASSO, X0 = 124, 134, 112
CORSIE = [('Utente', 30, 110), ('CPU', 150, 130), ('GPU', 290, 110), ('Archivio', 410, 80)]


def _x(col):
    return X0 + col * PASSO


def _tempo(medie, metodo, disp):
    v = medie.get((metodo, disp))
    return f'{v[1]:.1f} s' if v else 'n.d.'


def _box(col, corsia_y, altezza, titolo, ingresso, uscita, tempo, tipo='fase'):
    x, y = _x(col), corsia_y + 10
    fill = {'fase': 'var(--surf)', 'umano': 'var(--zb)', 'nota': 'var(--zb)'}.get(tipo, 'var(--surf)')
    righe = [f'<tspan x="{x + BW / 2}" dy="0" font-size="11.5" font-weight="700">{html.escape(titolo)}</tspan>']
    for etichetta, testo in (('in', ingresso), ('out', uscita)):
        righe.append(f'<tspan x="{x + BW / 2}" dy="14" font-size="9.5" fill="var(--mu)">{etichetta}: {html.escape(testo)}</tspan>')
    righe.append(f'<tspan x="{x + BW / 2}" dy="15" font-size="11" font-weight="700" fill="currentColor">{html.escape(tempo)}</tspan>')
    out = (f'<rect x="{x}" y="{y}" width="{BW}" height="{altezza - 20}" rx="7" fill="{fill}" stroke="var(--ln)" stroke-width="1.4"/>'
           f'<text x="{x + BW / 2}" y="{y + 17}" text-anchor="middle" fill="currentColor">' + ''.join(righe) + '</text>')
    return out, (x, y, BW, altezza - 20)


def _freccia(a, b):
    """Freccia dal bordo destro di a al bordo sinistro di b (linea a gomito)."""
    x1, y1 = a[0] + a[2], a[1] + a[3] / 2
    x2, y2 = b[0], b[1] + b[3] / 2
    xm = (x1 + x2) / 2
    d = f'M{x1},{y1} H{xm} V{y2} H{x2}'
    return f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#fr)"/>'


def flowchart_svg(medie=None):
    medie = medie or {}
    e = []
    # corsie
    for nome, y, h in CORSIE:
        e.append(f'<rect x="0" y="{y}" width="{W}" height="{h}" fill="var(--bg2)" opacity="0.5"/>')
        e.append(f'<text x="8" y="{y + h / 2 + 4}" font-size="12" font-weight="700" fill="var(--mu)">{nome}</text>')
    y_u, h_u = CORSIE[0][1], CORSIE[0][2]
    y_c, h_c = CORSIE[1][1], CORSIE[1][2]
    y_g, h_g = CORSIE[2][1], CORSIE[2][2]
    y_a, h_a = CORSIE[3][1], CORSIE[3][2]
    box = {}
    def add(nome, col, y, h, *args, **kw):
        s, geo = _box(col, y, h, *args, **kw)
        e.append(s); box[nome] = geo

    add('carico', 0, y_u, h_u, 'Caricamento', 'zip Antenati o upload', 'pagine grezze', 'n.d.', 'umano')
    add('conv', 1, y_c, h_c, 'Conversione', 'pagina grezza', 'immagine', 'n.d.')
    add('rete', 2, y_g, h_g, '1a Rete neurale', 'immagine', 'mappa di calore',
        _tempo(medie, 'rete', 'GPU') if ('rete', 'GPU') in medie else _tempo(medie, 'rete', 'CPU'))
    add('vett', 3, y_c, h_c, '1b Vettorizzazione', 'mappa di calore', 'linee e regioni',
        _tempo(medie, 'vettorizzazione', 'CPU') + ' (Sato su GPU)')
    add('pul', 4, y_c, h_c, '2 Pulizia pagina', 'linee', 'linee pulite', _tempo(medie, 'pulizia', 'CPU'))
    add('tra', 5, y_g, h_g, '3 Trascrizione', 'linee pulite e modello', 'testo per riga',
        _tempo(medie, 'transcribe', 'GPU') if ('transcribe', 'GPU') in medie else _tempo(medie, 'transcribe', 'CPU'))
    add('ind', 6, y_c, h_c, '4 Indicizzazione', 'testo per riga', 'eventi di indice', _tempo(medie, 'indicizza', 'CPU'))
    add('arch', 7, y_a, h_a, 'Archivio', 'eventi e persone', 'ricerca, albero, Excel', 'istantaneo', 'nota')
    add('corr', 6, y_u, h_u, 'Correzione a mano', 'editor di pagina', 'letture corrette', 'manuale', 'umano')
    add('addes', 4, y_u, h_u, 'Addestramento', '256 righe nuove', 'modello nuovo', 'ore (GPU)', 'umano')

    def ch(a, b):
        e.append(_freccia(box[a], box[b]))
    for a, b in [('carico', 'conv'), ('conv', 'rete'), ('rete', 'vett'), ('vett', 'pul'), ('pul', 'tra'), ('tra', 'ind'), ('ind', 'arch')]:
        ch(a, b)
    # correzione a mano -> indicizzazione (verticale); addestramento -> trascrizione
    e.append(f'<path d="M{box["corr"][0] + BW / 2},{box["corr"][1] + box["corr"][3]} V{box["ind"][1]}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4" marker-end="url(#fr)"/>')
    e.append(f'<path d="M{box["addes"][0] + BW},{box["addes"][1] + box["addes"][3] / 2} H{box["tra"][0] + BW / 2} V{box["tra"][1]}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4" marker-end="url(#fr)"/>')
    # legenda
    e.append(f'<text x="8" y="{H - 14}" font-size="11.5" fill="var(--mu)">Frecce continue: passaggio alla fase successiva. Tratteggiate: correzione a mano verso l\'indice, e modello nuovo verso la trascrizione.</text>')
    e.append(f'<text x="8" y="{H - 0}" font-size="11.5" fill="var(--mu)">Tempi: mediana per pagina dei lavori delle ultime 24 ore. n.d. = non misurato. La trascrizione e la rete usano la GPU quando il sistema la sceglie.</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px;color:var(--tx)" role="img" aria-label="Flusso di lavoro di elParet">'
            '<defs><marker id="fr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>' + ''.join(e) + '</svg>')
