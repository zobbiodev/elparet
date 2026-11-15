"""elParet: flusso di lavoro a corsie (Oracolo, utente, CPU, GPU, archivio, consultazione). Ogni riquadro ha
l'elenco di ciò che entra (in alto) e di ciò che esce (in basso) dalla fase, e il tempo medio per pagina
misurato dai lavori recenti (dati reali; «n.d.» dove non si misura)."""
import html

W, H = 1200, 812
BW, PASSO, X0 = 124, 134, 112
# l'Oracolo è un attore a sé, in alto a sinistra: produce le letture da cui partono addestramento e trascrizione
CORSIE = [('Oracolo', 30, 125), ('Utente', 155, 125), ('CPU', 280, 125), ('GPU', 405, 125),
          ('Archivio', 530, 125), ('Consultazione', 655, 125)]
# riquadri di sola consultazione: vanno alla loro pagina esistente, non a una pagina attività
PAGINA_DIRETTA = {'albero': '/goocr/claude/albero/', 'interesse': '/interesse/', 'stat': '/statistiche/'}
MAX_CAR = 22   # caratteri per riga dentro il riquadro


def _x(col):
    return X0 + col * PASSO


def _tempo(medie, metodo, disp):
    v = medie.get((metodo, disp))
    return f'{v[1]:.1f} s' if v else 'n.d.'


def _corto(testo):
    return testo if len(testo) <= MAX_CAR else testo[:MAX_CAR - 1] + '…'


def _box(col, corsia_y, altezza, titolo, ingressi, uscite, tempo, tipo='fase'):
    """Riquadro: titolo; in alto l'elenco degli ingressi; in basso l'elenco delle uscite; tempo a sinistra."""
    x, y = _x(col), corsia_y + 8
    h = altezza - 16
    fill = {'fase': 'var(--surf)', 'umano': 'var(--zb)', 'nota': 'var(--zb)'}.get(tipo, 'var(--surf)')
    cx = x + BW / 2
    ingressi = [ingressi] if isinstance(ingressi, str) else list(ingressi)
    uscite = [uscite] if isinstance(uscite, str) else list(uscite)
    e = [f'<rect x="{x}" y="{y}" width="{BW}" height="{h}" rx="7" fill="{fill}" stroke="var(--ln)" stroke-width="1.4"/>',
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
    # grigliato tratteggiato semitrasparente tra le righe (corsie)
    bordi = [y for _, y, _ in CORSIE] + [CORSIE[-1][1] + CORSIE[-1][2]]
    for y in bordi:
        e.append(f'<line x1="0" y1="{y}" x2="{W}" y2="{y}" stroke="var(--mu)" stroke-opacity="0.45" stroke-width="1" stroke-dasharray="6 5"/>')
    y_o, h_o = CORSIE[0][1], CORSIE[0][2]
    y_u, h_u = CORSIE[1][1], CORSIE[1][2]
    y_c, h_c = CORSIE[2][1], CORSIE[2][2]
    y_g, h_g = CORSIE[3][1], CORSIE[3][2]
    y_a, h_a = CORSIE[4][1], CORSIE[4][2]
    y_v, h_v = CORSIE[5][1], CORSIE[5][2]
    box = {}

    def add(nome, col, y, h, *args, **kw):
        s, geo = _box(col, y, h, *args, **kw)
        # ogni riquadro è un collegamento alla sua pagina di consultazione ed esecuzione
        dove = PAGINA_DIRETTA.get(nome, f'/goocr/claude/attivita/{nome}/')
        e.append(f'<a href="{dove}" style="cursor:pointer">{s}</a>')
        box[nome] = geo

    add('orac', 0, y_o, h_o, 'Oracolo', ['pagine incerte'], ['letture verificate'], 'manuale', 'umano')
    add('carico', 0, y_u, h_u, 'Caricamento', ['zip Antenati', 'upload'], ['pagine grezze'], 'n.d.', 'umano')
    add('conv', 1, y_c, h_c, 'Conversione', ['pagine grezze'], ['immagini'], 'n.d.')
    add('rete', 2, y_g, h_g, '1a Rete neurale', ['immagini'], ['mappa di calore'],
        _tempo(medie, 'rete', 'GPU') if ('rete', 'GPU') in medie else _tempo(medie, 'rete', 'CPU'))
    add('vett', 3, y_c, h_c, '1b Vettorizzazione', ['mappa di calore'], ['linee e regioni'],
        _tempo(medie, 'vettorizzazione', 'CPU'))
    add('pul', 4, y_c, h_c, '2 Pulizia pagina', ['linee e regioni'], ['linee pulite'],
        _tempo(medie, 'pulizia', 'CPU'))
    add('tra', 5, y_g, h_g, '3 Trascrizione', ['linee pulite', 'modello'], ['testo sicuro', 'pagine incerte'],
        _tempo(medie, 'transcribe', 'GPU') if ('transcribe', 'GPU') in medie else _tempo(medie, 'transcribe', 'CPU'))
    add('ind', 6, y_c, h_c, '4 Indicizzazione', ['testo sicuro', 'letture verificate'], ['eventi di indice'], _tempo(medie, 'indicizza', 'CPU'))
    add('arch', 7, y_a, h_a, 'Archivio', ['eventi di indice'], ['archivio'], 'istantaneo', 'nota')
    add('corr', 6, y_u, h_u, 'Correzione a mano', ['pagine incerte'], ['letture verificate'], 'manuale', 'umano')
    add('addes', 4, y_u, h_u, 'Addestramento', ['letture verificate'], ['modello'], 'ore (GPU)', 'umano')
    add('albero', 3, y_v, h_v, 'Albero', ['archivio'], ['albero genealogico'], 'istantaneo', 'nota')
    add('interesse', 4, y_v, h_v, 'Interesse', ['archivio'], ['pagine di interesse'], 'istantaneo', 'nota')
    add('stat', 5, y_v, h_v, 'Statistiche', ['archivio'], ['grafici e conteggi'], 'istantaneo', 'nota')

    def ch(a, b):
        e.append(_freccia(box[a], box[b]))
    for a, b in [('carico', 'conv'), ('conv', 'rete'), ('rete', 'vett'), ('vett', 'pul'), ('pul', 'tra'), ('tra', 'ind'), ('ind', 'arch')]:
        ch(a, b)
    # oracolo -> trascrizione e oracolo -> addestramento: uscite dal lato destro del riquadro, a quote diverse
    ox = box['orac'][0] + BW
    oy = box['orac'][1]
    xt = box['tra'][0] + 30
    # oracolo -> indicizzazione (letture verificate): corridoio a destra dei riquadri della colonna CPU
    xc = box['ind'][0] + BW + 6
    e.append(f'<path d="M{ox},{oy + 55} H{xc} V{box["ind"][1] + box["ind"][3] / 2} H{box["ind"][0] + BW}" fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#fr)"/>')
    # trascrizione -> oracolo (pagine incerte): dalla cima della trascrizione, poi a sinistra
    xt = box['tra'][0] + 100
    e.append(f'<path d="M{xt},{box["tra"][1]} V{oy + 85} H{ox}" fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#fr)"/>')
    xa = box['addes'][0] + BW / 2
    e.append(f'<path d="M{ox},{oy + 25} H{xa} V{box["addes"][1]}" fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#fr)"/>')
    # correzione a mano -> indicizzazione (verticale); addestramento -> trascrizione
    # trascrizione -> correzione a mano (pagine incerte), e correzione -> indicizzazione (letture verificate)
    e.append(f'<path d="M{box["tra"][0] + 118},{box["tra"][1]} V{box["corr"][1] + box["corr"][3] / 2} H{box["corr"][0]}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4" marker-end="url(#fr)"/>')
    e.append(f'<path d="M{box["corr"][0] + BW / 2},{box["corr"][1] + box["corr"][3]} V{box["ind"][1]}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4" marker-end="url(#fr)"/>')
    e.append(f'<path d="M{box["addes"][0] + BW},{box["addes"][1] + box["addes"][3] / 2} H{box["tra"][0] + BW / 2} V{box["tra"][1]}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4" marker-end="url(#fr)"/>')
    # archivio -> albero, interesse, statistiche: una dorsale sopra le loro caselle, con una freccia per ciascuna
    ya = box['arch'][1] + box['arch'][3] / 2
    yb = y_v + 4
    xd = 1020
    cons = ['albero', 'interesse', 'stat']
    cx = [box[c][0] + BW / 2 for c in cons]
    e.append(f'<path d="M{box["arch"][0]},{ya} H{xd} V{yb} H{min(cx)}" fill="none" stroke="currentColor" stroke-width="1.5"/>')
    for c, x in zip(cons, cx):
        e.append(f'<path d="M{x},{yb} V{box[c][1]}" fill="none" stroke="currentColor" stroke-width="1.5" marker-end="url(#fr)"/>')
    # legenda
    e.append(f'<text x="8" y="{H - 16}" font-size="11.5" fill="var(--mu)">Frecce continue: passaggio alla fase successiva. Tratteggiate: pagine incerte verso la correzione a mano, correzione verso l\'indice, modello nuovo verso la trascrizione.</text>')
    e.append(f'<text x="8" y="{H - 2}" font-size="11.5" fill="var(--mu)">Tempi: mediana per pagina dei lavori delle ultime 24 ore. n.d. = non misurato. La trascrizione e la rete usano la GPU quando il sistema la sceglie.</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px;color:var(--tx)" role="img" aria-label="Flusso di lavoro di elParet">'
            '<defs><marker id="fr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker></defs>' + ''.join(e) + '</svg>')
