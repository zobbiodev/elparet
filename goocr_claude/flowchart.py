"""elParet: flusso di lavoro a corsie (Oracolo, utente, CPU, GPU, archivio, consultazione), con le macro-fasi in alto.
Ogni macro-fase (Dal documento all'indice, Elaborazione, Addestramento, Consultazione) ha un colore; le fasi che
la compongono hanno lo stesso colore. Ogni riquadro ha l'elenco di ciò che entra (in alto) e di ciò che esce
(in basso) dalla fase, e il tempo medio per pagina misurato dai lavori recenti («n.d.» dove non si misura).
Regola: l'uscita di una fase è l'ingresso della fase a cui è collegata, con lo stesso nome."""
import html

BW, PASSO, X0 = 124, 134, 112
W = 1200
HDR_H, HDR_GAP = 20, 4
# colonne (0-based) di ogni fase: l'ordine da sinistra a destra è l'ordine del flusso
COL = {'carico': 0, 'conv': 1, 'rete': 2, 'vett': 3, 'pul': 4, 'tra': 5, 'ind': 6, 'orac': 6, 'corr': 6, 'addes': 7,
       'arch': 7, 'albero': 3, 'interesse': 4, 'stat': 5}
# macro-fasi: nome, colore, fasi che contiene
MACRO = [('Dal documento all\'indice', '#2e6fbf', ['carico', 'conv']),
         ('Elaborazione', '#e67e22', ['rete', 'vett', 'pul', 'tra', 'ind']),
         ('Addestramento', '#8e44ad', ['orac', 'corr', 'addes']),
         ('Consultazione', '#27ae60', ['arch', 'albero', 'interesse', 'stat'])]
COLORE = {f: c for _, c, fasi in MACRO for f in fasi}
# corsie (attore): nome, y di base, altezza
CORSIE_BASE = [('Oracolo', 30, 125), ('Utente', 155, 125), ('CPU', 280, 125), ('GPU', 405, 125),
               ('Archivio', 530, 125), ('Consultazione', 655, 125)]
# riquadri di sola consultazione: vanno alla loro pagina esistente, non a una pagina attività
PAGINA_DIRETTA = {'albero': '/goocr/claude/albero/', 'interesse': '/interesse/', 'stat': '/statistiche/'}
MAX_CAR = 22   # caratteri per riga dentro il riquadro


def _livelli():
    """Ogni macro-fase su una riga di intestazione; due macro che si sovrappongono in colonna vanno su righe diverse."""
    liv = []
    for _, _, fasi in MACRO:
        span = (min(COL[f] for f in fasi), max(COL[f] for f in fasi))
        n = 0
        while any(l == n and not (span[1] < s0 or span[0] > s1) for l, s0, s1 in liv):
            n += 1
        liv.append((n, span[0], span[1]))
    return liv


LIV = _livelli()
NLIV = max(l for l, _, _ in LIV) + 1
OFF = NLIV * (HDR_H + HDR_GAP) + 8          # spazio delle intestazioni sopra le corsie
CORSIE = [(n, y + OFF, h) for n, y, h in CORSIE_BASE]
H = CORSIE[-1][1] + CORSIE[-1][2] + 40


def _x(col):
    return X0 + col * PASSO


def _tempo(medie, metodo, disp):
    v = medie.get((metodo, disp))
    return f'{v[1]:.1f} s' if v else 'n.d.'


def _corto(testo):
    return testo if len(testo) <= MAX_CAR else testo[:MAX_CAR - 1] + '…'


def _box(nome, col, corsia_y, altezza, titolo, ingressi, uscite, tempo, tipo='fase'):
    """Riquadro: titolo; in alto l'elenco degli ingressi; in basso l'elenco delle uscite; tempo a sinistra.
    Il bordo ha il colore della sua macro-fase."""
    x, y = _x(col), corsia_y + 8
    h = altezza - 16
    fill = {'fase': 'var(--surf)', 'umano': 'var(--zb)', 'nota': 'var(--zb)'}.get(tipo, 'var(--surf)')
    colore = COLORE.get(nome, 'var(--ln)')
    cx = x + BW / 2
    ingressi = [ingressi] if isinstance(ingressi, str) else list(ingressi)
    uscite = [uscite] if isinstance(uscite, str) else list(uscite)
    e = [f'<rect x="{x}" y="{y}" width="{BW}" height="{h}" rx="7" fill="{fill}" stroke="{colore}" stroke-width="2.2"/>',
         f'<text x="{cx}" y="{y + 13}" text-anchor="middle" font-size="11" font-weight="700" fill="currentColor">{html.escape(titolo)}</text>',
         f'<text x="{x + 6}" y="{y + 25}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">IN</text>']
    for i, t in enumerate(ingressi[:2]):
        e.append(f'<text x="{x + 8}" y="{y + 35 + i * 10}" font-size="10" fill="var(--tx)">· {html.escape(_corto(t))}</text>')
    e.append(f'<line x1="{x + 6}" y1="{y + h - 52}" x2="{x + BW - 6}" y2="{y + h - 52}" stroke="var(--ln)" stroke-width="1"/>')
    e.append(f'<text x="{x + 6}" y="{y + h - 42}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">OUT</text>')
    for i, t in enumerate(uscite[:2]):
        e.append(f'<text x="{x + 8}" y="{y + h - 31 + i * 10}" font-size="10" fill="var(--tx)">· {html.escape(_corto(t))}</text>')
    e.append(f'<text x="{x + 6}" y="{y + h - 5}" text-anchor="start" font-size="13" font-weight="700" fill="var(--p)">{html.escape(tempo)}</text>')
    return ''.join(e), (x, y, BW, h)


def flowchart_svg(medie=None):
    medie = medie or {}
    e = []
    # intestazioni delle macro-fasi (colorate), una riga per sovrapposizione
    for (nome, colore, _), (liv, c0, c1) in zip(MACRO, LIV):
        x = _x(c0)
        w = _x(c1) - _x(c0) + BW
        y = 6 + liv * (HDR_H + HDR_GAP)
        e.append(f'<rect x="{x}" y="{y}" width="{w}" height="{HDR_H}" rx="5" fill="{colore}"/>')
        e.append(f'<text x="{x + 8}" y="{y + 14}" font-size="11" font-weight="700" fill="#fff">{html.escape(nome)}</text>')
    # corsie
    for nome, y, h in CORSIE:
        e.append(f'<rect x="0" y="{y}" width="{W}" height="{h}" fill="var(--bg2)" opacity="0.5"/>')
        e.append(f'<text x="8" y="{y + h / 2 + 4}" font-size="12" font-weight="700" fill="var(--mu)">{nome}</text>')
    # grigliato tratteggiato semitrasparente tra le righe (corsie)
    bordi = [y for _, y, _ in CORSIE] + [CORSIE[-1][1] + CORSIE[-1][2]]
    for y in bordi:
        e.append(f'<line x1="0" y1="{y}" x2="{W}" y2="{y}" stroke="var(--mu)" stroke-opacity="0.45" stroke-width="1" stroke-dasharray="6 5"/>')
    lane = {n: (y, h) for n, y, h in CORSIE}
    y_o, h_o = lane['Oracolo']
    y_u, h_u = lane['Utente']
    y_c, h_c = lane['CPU']
    y_g, h_g = lane['GPU']
    y_a, h_a = lane['Archivio']
    y_v, h_v = lane['Consultazione']
    box = {}

    def add(nome, corsia, *args, **kw):
        y, h = corsia
        s, geo = _box(nome, COL[nome], y, h, *args, **kw)
        # ogni riquadro è un collegamento alla sua pagina di consultazione ed esecuzione
        dove = PAGINA_DIRETTA.get(nome, f'/goocr/claude/attivita/{nome}/')
        e.append(f'<a href="{dove}" style="cursor:pointer">{s}</a>')
        box[nome] = geo

    # Dal documento all'indice
    add('carico', (y_u, h_u), 'Caricamento', ['zip Antenati', 'upload'], ['pagine grezze'], 'n.d.', 'umano')
    add('conv', (y_c, h_c), 'Conversione', ['pagine grezze'], ['immagini'], 'n.d.')
    # Elaborazione
    add('rete', (y_g, h_g), '1a Rete neurale', ['immagini'], ['mappa di calore'],
        _tempo(medie, 'rete', 'GPU') if ('rete', 'GPU') in medie else _tempo(medie, 'rete', 'CPU'))
    add('vett', (y_c, h_c), '1b Vettorizzazione', ['mappa di calore'], ['linee e regioni'],
        _tempo(medie, 'vettorizzazione', 'CPU'))
    add('pul', (y_c, h_c), '2 Pulizia pagina', ['linee e regioni'], ['linee pulite'],
        _tempo(medie, 'pulizia', 'CPU'))
    add('tra', (y_g, h_g), '3 Trascrizione', ['linee pulite', 'modello'], ['testo sicuro', 'pagine incerte'],
        _tempo(medie, 'transcribe', 'GPU') if ('transcribe', 'GPU') in medie else _tempo(medie, 'transcribe', 'CPU'))
    add('ind', (y_c, h_c), '4 Indicizzazione', ['testo sicuro', 'letture verificate'], ['eventi di indice'],
        _tempo(medie, 'indicizza', 'CPU'))
    # Addestramento: dopo la trascrizione, perché riceve le pagine incerte
    add('orac', (y_o, h_o), 'Oracolo', ['pagine incerte'], ['letture verificate'], 'manuale', 'umano')
    add('corr', (y_u, h_u), 'Correzione a mano', ['pagine incerte'], ['letture verificate'], 'manuale', 'umano')
    add('addes', (y_u, h_u), 'Addestramento', ['letture verificate'], ['modello'], 'ore (GPU)', 'umano')
    # Consultazione
    add('arch', (y_a, h_a), 'Archivio', ['eventi di indice'], ['archivio'], 'istantaneo', 'nota')
    add('albero', (y_v, h_v), 'Albero', ['archivio'], ['albero genealogico'], 'istantaneo', 'nota')
    add('interesse', (y_v, h_v), 'Interesse', ['archivio'], ['pagine di interesse'], 'istantaneo', 'nota')
    add('stat', (y_v, h_v), 'Statistiche', ['archivio'], ['grafici e conteggi'], 'istantaneo', 'nota')

    def ch(a, b):
        ax, ay, aw, ah = box[a]
        bx, by, bw, bh = box[b]
        x1, y1 = ax + aw, ay + ah / 2
        x2, y2 = bx, by + bh / 2
        xm = (x1 + x2) / 2
        e.append(f'<path d="M{x1},{y1} H{xm} V{y2} H{x2}" fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#fr)"/>')

    def linea(d, tratto=False):
        extra = ' stroke-dasharray="5 4"' if tratto else ''
        e.append(f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="1.5"{extra} marker-end="url(#fr)"/>')

    for a, b in [('carico', 'conv'), ('conv', 'rete'), ('rete', 'vett'), ('vett', 'pul'), ('pul', 'tra'), ('tra', 'ind'), ('ind', 'arch')]:
        ch(a, b)
    ox, oy, ow, oh = box['orac']
    ax_, ay_, aw_, ah_ = box['addes']
    ix, iy, iw, ih = box['ind']
    cx_, cy_, cw_, ch_ = box['corr']
    tx, ty, tw, th = box['tra']
    # trascrizione -> oracolo e -> correzione a mano (pagine incerte, tratteggiate)
    linea(f'M{tx + 52},{ty} V{oy + oh / 2} H{ox}', tratto=True)
    linea(f'M{tx + 96},{ty} V{cy_ + ch_ / 2} H{cx_}', tratto=True)
    # oracolo -> addestramento (letture verificate) e -> indicizzazione (corridoio a destra della colonna 6)
    linea(f'M{ox + ow},{oy + 25} H{ax_ + aw_ / 2} V{ay_}')
    linea(f'M{ox + ow},{oy + 55} H{ix + iw + 6} V{iy + ih / 2} H{ix + iw}')
    # correzione a mano -> indicizzazione (letture verificate)
    linea(f'M{cx_ + cw_ / 2},{cy_ + ch_} V{iy}', tratto=True)
    # addestramento -> trascrizione (modello nuovo): dalla base del riquadro, poi a sinistra fino alla trascrizione
    linea(f'M{ax_ + aw_ / 2},{ay_ + ah_} V{ty + th * 0.6} H{tx + tw}', tratto=True)
    # archivio -> albero, interesse, statistiche: una dorsale sopra le loro caselle, con una freccia per ciascuna
    ya = box['arch'][1] + box['arch'][3] / 2
    yb = y_v + 4
    xd = _x(6) + BW + 2
    cons = ['albero', 'interesse', 'stat']
    centri = [box[c][0] + BW / 2 for c in cons]
    e.append(f'<path d="M{box["arch"][0]},{ya} H{xd} V{yb} H{min(centri)}" fill="none" stroke="currentColor" stroke-width="1.5"/>')
    for c, x in zip(cons, centri):
        e.append(f'<path d="M{x},{yb} V{box[c][1]}" fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#fr)"/>')
    # legenda
    e.append(f'<text x="8" y="{H - 16}" font-size="11.5" fill="var(--mu)">Frecce continue: passaggio alla fase successiva. Tratteggiate: pagine incerte verso la correzione e l\'Oracolo, correzione verso l\'indice, modello nuovo verso la trascrizione.</text>')
    e.append(f'<text x="8" y="{H - 2}" font-size="11.5" fill="var(--mu)">Tempi: mediana per pagina dei lavori delle ultime 24 ore. n.d. = non misurato. La trascrizione e la rete usano la GPU quando il sistema la sceglie.</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px;color:var(--tx)" role="img" aria-label="Flusso di lavoro di elParet">'
            '<defs><marker id="fr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>' + ''.join(e) + '</svg>')
