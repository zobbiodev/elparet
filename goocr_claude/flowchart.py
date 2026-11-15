"""elParet: flusso di lavoro a corsie, con le macro-fasi in alto su una riga, da sinistra a destra.
Regola del disegno: ogni uscita parte dal lato di sotto del riquadro, ogni ingresso arriva dal lato di sopra.
Le frecce passano solo negli spazi tra le corsie e tra le colonne, mai dentro i riquadri.
Attori (corsie): Oracolo, Genealogista, CPU, GPU, Archivio, Discendente.
Ogni riquadro ha l'elenco di ciò che entra (in alto) e di ciò che esce (in basso), e il tempo medio per pagina
misurato dai lavori recenti («n.d.» dove non si misura).
Regola dei dati: l'uscita di una fase è l'ingresso della fase a cui è collegata, con lo stesso nome."""
import html

BW, PASSO, X0 = 124, 134, 112
HDR_H, HDR_GAP = 20, 6
BOX_H = 90                 # altezza del riquadro
LANE_H = BOX_H + 16        # altezza della corsia
# colonna (0-based) di ogni fase: le colonne di una macro-fase sono contigue, nell'ordine del flusso
COL = {'carico': 0, 'conv': 1,
       'rete': 2, 'vett': 3, 'pul': 4, 'tra': 5, 'ind': 6,
       'orac': 7, 'corr': 8, 'addes': 9,
       'arch': 10, 'albero': 11, 'interesse': 12, 'stat': 13}
# corsia (attore) di ogni fase: 0 Oracolo, 1 Genealogista, 2 CPU, 3 GPU, 4 Archivio, 5 Discendente
LANE = {'orac': 0, 'carico': 1, 'corr': 1, 'addes': 1, 'conv': 2, 'vett': 2, 'pul': 2, 'ind': 2,
        'rete': 3, 'tra': 3, 'arch': 4, 'albero': 5, 'interesse': 5, 'stat': 5}
# macro-fasi, in ordine: nome, colore, fasi
MACRO = [('Dal documento all\'indice', '#2e6fbf', ['carico', 'conv']),
         ('Elaborazione', '#e67e22', ['rete', 'vett', 'pul', 'tra', 'ind']),
         ('Addestramento', '#8e44ad', ['orac', 'corr', 'addes']),
         ('Consultazione', '#27ae60', ['arch', 'albero', 'interesse', 'stat'])]
COLORE = {f: c for _, c, fasi in MACRO for f in fasi}
ATTORI = ['Oracolo', 'Genealogista', 'CPU', 'GPU', 'Archivio', 'Discendente']
PAGINA_DIRETTA = {'albero': '/goocr/claude/albero/', 'interesse': '/interesse/', 'stat': '/statistiche/'}
MAX_CAR = 22
# frecce: (da, a, tratteggiata). L'ordine conta: le frecce che partono dallo stesso riquadro si distribuiscono.
EDGES = [('carico', 'conv', False), ('conv', 'rete', False), ('rete', 'vett', False), ('vett', 'pul', False),
         ('pul', 'tra', False), ('tra', 'ind', False), ('ind', 'arch', False),
         ('tra', 'orac', True), ('tra', 'corr', True), ('orac', 'ind', False), ('orac', 'addes', False),
         ('corr', 'ind', True), ('addes', 'tra', True),
         ('arch', 'albero', False), ('arch', 'interesse', False), ('arch', 'stat', False)]
OFF = HDR_H + HDR_GAP + 12                  # spazio della riga delle macro-fasi sopra le corsie
NCOL = max(COL.values()) + 1
W = X0 + NCOL * PASSO + 20                  # larghezza totale: si scorre a destra
H = OFF + len(ATTORI) * LANE_H + 46


def _x(col):
    return X0 + col * PASSO


def _lane_top(nome):
    return OFF + LANE[nome] * LANE_H


def _corto(testo):
    return testo if len(testo) <= MAX_CAR else testo[:MAX_CAR - 1] + '…'


def _tempo(medie, metodo, disp):
    v = medie.get((metodo, disp))
    return f'{v[1]:.1f} s' if v else 'n.d.'


def _box(nome, titolo, ingressi, uscite, tempo, tipo='fase'):
    """Riquadro compatto: titolo, ingressi, uscite, tempo. Sfondo: gradiente della macro-fase."""
    x, y = _x(COL[nome]), _lane_top(nome) + 8
    colore = COLORE.get(nome, '#888888')
    cx = x + BW / 2
    ingressi = [ingressi] if isinstance(ingressi, str) else list(ingressi)
    uscite = [uscite] if isinstance(uscite, str) else list(uscite)
    e = [f'<rect x="{x}" y="{y}" width="{BW}" height="{BOX_H}" rx="6" fill="url(#g{_gid(colore)})" stroke="{colore}" stroke-width="2"/>',
         f'<text x="{cx}" y="{y + 12}" text-anchor="middle" font-size="11" font-weight="700" fill="currentColor">{html.escape(titolo)}</text>',
         f'<text x="{x + 6}" y="{y + 23}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">IN</text>']
    for i, t in enumerate(ingressi[:2]):
        e.append(f'<text x="{x + 8}" y="{y + 32 + i * 10}" font-size="10" fill="var(--tx)">· {html.escape(_corto(t))}</text>')
    e.append(f'<line x1="{x + 6}" y1="{y + 47}" x2="{x + BW - 6}" y2="{y + 47}" stroke="var(--ln)" stroke-width="1"/>')
    e.append(f'<text x="{x + 6}" y="{y + 58}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">OUT</text>')
    for i, t in enumerate(uscite[:2]):
        e.append(f'<text x="{x + 8}" y="{y + 67 + i * 10}" font-size="10" fill="var(--tx)">· {html.escape(_corto(t))}</text>')
    e.append(f'<text x="{x + 6}" y="{y + BOX_H - 4}" font-size="12" font-weight="700" fill="var(--p)">{html.escape(tempo)}</text>')
    return ''.join(e)


def _gid(colore):
    return colore.lstrip('#')


def _gradienti():
    """Un gradiente per colore: dal colore pieno in alto a quasi trasparente in basso."""
    out = []
    for colore in sorted(set(COLORE.values())):
        g = _gid(colore)
        out.append(f'<linearGradient id="g{g}" x1="0" y1="0" x2="0" y2="1">'
                   f'<stop offset="0" stop-color="{colore}" stop-opacity="0.38"/>'
                   f'<stop offset="1" stop-color="{colore}" stop-opacity="0.04"/></linearGradient>')
    return ''.join(out)


def flowchart_svg(medie=None):
    medie = medie or {}
    e = []
    # macro-fasi in una sola riga, da sinistra a destra
    for nome, colore, fasi in MACRO:
        c0 = min(COL[f] for f in fasi)
        c1 = max(COL[f] for f in fasi)
        x = _x(c0)
        w = _x(c1) - _x(c0) + BW
        e.append(f'<rect x="{x}" y="6" width="{w}" height="{HDR_H}" rx="5" fill="{colore}"/>')
        e.append(f'<text x="{x + 8}" y="20" font-size="11" font-weight="700" fill="#fff">{html.escape(nome)}</text>')
    # corsie
    for i, nome in enumerate(ATTORI):
        y = OFF + i * LANE_H
        e.append(f'<rect x="0" y="{y}" width="{W}" height="{LANE_H}" fill="var(--bg2)" opacity="0.5"/>')
        e.append(f'<text x="8" y="{y + LANE_H / 2 + 4}" font-size="12" font-weight="700" fill="var(--mu)">{nome}</text>')
    for i in range(len(ATTORI) + 1):
        y = OFF + i * LANE_H
        e.append(f'<line x1="0" y1="{y}" x2="{W}" y2="{y}" stroke="var(--mu)" stroke-opacity="0.45" stroke-width="1" stroke-dasharray="6 5"/>')
    # riquadri
    specs = {
        'carico': ('Caricamento', ['zip Antenati', 'upload'], ['pagine grezze'], 'n.d.', 'umano'),
        'conv': ('Conversione', ['pagine grezze'], ['immagini'], 'n.d.', 'fase'),
        'rete': ('1a Rete neurale', ['immagini'], ['mappa di calore'],
                 _tempo(medie, 'rete', 'GPU') if ('rete', 'GPU') in medie else _tempo(medie, 'rete', 'CPU'), 'fase'),
        'vett': ('1b Vettorizzazione', ['mappa di calore'], ['linee e regioni'], _tempo(medie, 'vettorizzazione', 'CPU'), 'fase'),
        'pul': ('2 Pulizia pagina', ['linee e regioni'], ['linee pulite'], _tempo(medie, 'pulizia', 'CPU'), 'fase'),
        'tra': ('3 Trascrizione', ['linee pulite', 'modello'], ['testo sicuro', 'pagine incerte'],
                _tempo(medie, 'transcribe', 'GPU') if ('transcribe', 'GPU') in medie else _tempo(medie, 'transcribe', 'CPU'), 'fase'),
        'ind': ('4 Indicizzazione', ['testo sicuro', 'letture verificate'], ['eventi di indice'], _tempo(medie, 'indicizza', 'CPU'), 'fase'),
        'orac': ('Oracolo', ['pagine incerte'], ['letture verificate'], 'manuale', 'umano'),
        'corr': ('Correzione a mano', ['pagine incerte'], ['letture verificate'], 'manuale', 'umano'),
        'addes': ('Addestramento', ['letture verificate'], ['modello'], 'ore (GPU)', 'umano'),
        'arch': ('Archivio', ['eventi di indice'], ['archivio'], 'istantaneo', 'nota'),
        'albero': ('Albero', ['archivio'], ['albero genealogico'], 'istantaneo', 'nota'),
        'interesse': ('Interesse', ['archivio'], ['pagine di interesse'], 'istantaneo', 'nota'),
        'stat': ('Statistiche', ['archivio'], ['grafici e conteggi'], 'istantaneo', 'nota'),
    }
    for nome, (titolo, ingr, uscite, tempo, tipo) in specs.items():
        s = _box(nome, titolo, ingr, uscite, tempo, tipo)
        dove = PAGINA_DIRETTA.get(nome, f'/goocr/claude/attivita/{nome}/')
        e.append(f'<a href="{dove}" style="cursor:pointer">{s}</a>')
    # frecce: esce dal lato di sotto, entra dal lato di sopra, passa solo negli spazi tra corsie e colonne
    uscite_di, entrate_in = {}, {}
    for i, (a, b, _) in enumerate(EDGES):
        uscite_di.setdefault(a, []).append(i)
        entrate_in.setdefault(b, []).append(i)

    def porta(gruppo, nome, i, sotto):
        lista = gruppo[nome]
        k = lista.index(i)
        dx = (k - (len(lista) - 1) / 2) * 14
        x = _x(COL[nome]) + BW / 2 + dx
        y = _lane_top(nome) + 8 + BOX_H if sotto else _lane_top(nome) + 8
        return x, y

    for i, (a, b, tratto) in enumerate(EDGES):
        sx, sy = porta(uscite_di, a, i, True)
        tx, ty = porta(entrate_in, b, i, False)
        la, lb = LANE[a], LANE[b]
        var = (i % 3 - 1) * 3
        yd = _lane_top(a) + BOX_H + 10 + var          # spazio sotto la corsia di partenza
        yu = _lane_top(b) - 4 + var                   # spazio sopra la corsia di arrivo
        if lb == la + 1:
            d = f'M{sx},{sy} V{yd} H{tx} V{ty}'
        else:
            # corridoio verticale nello spazio tra due colonne: a destra della partenza se si torna indietro,
            # a sinistra dell'arrivo se si va avanti
            xc = _x(COL[a]) + BW + 5 if tx < sx else _x(COL[b]) - 5
            d = f'M{sx},{sy} V{yd} H{xc} V{yu} H{tx} V{ty}'
        extra = ' stroke-dasharray="5 4"' if tratto else ''
        e.append(f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="1.5"{extra} marker-end="url(#fr)"/>')
    e.append(f'<text x="8" y="{H - 22}" font-size="11.5" fill="var(--mu)">Frecce continue: passaggio alla fase successiva. Tratteggiate: pagine incerte verso la correzione e l\'Oracolo, correzione verso l\'indice, modello nuovo verso la trascrizione.</text>')
    e.append(f'<text x="8" y="{H - 6}" font-size="11.5" fill="var(--mu)">Tempi: mediana per pagina dei lavori delle ultime 24 ore. n.d. = non misurato. La trascrizione e la rete usano la GPU quando il sistema la sceglie.</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" style="color:var(--tx)" role="img" aria-label="Flusso di lavoro di elParet">'
            '<defs><marker id="fr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker>' + _gradienti() + '</defs>' + ''.join(e) + '</svg>')
