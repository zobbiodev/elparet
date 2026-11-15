"""elParet: flusso di lavoro a corsie, con le macro-fasi in alto su una riga, da sinistra a destra.
Regola del disegno: ogni uscita parte dal lato di sotto del riquadro, ogni ingresso arriva dal lato di sopra.
Le frecce passano solo negli spazi tra le corsie e tra le colonne, mai dentro i riquadri.
L'ordine degli attori (corsie) si può cambiare trascinando il nome dell'attore: lo decide il parametro `ordine`.
Ogni riquadro ha l'elenco di ciò che entra (in alto) e di ciò che esce (in basso), e il tempo medio per pagina
misurato dai lavori recenti («n.d.» dove non si misura).
Regola dei dati: l'uscita di una fase è l'ingresso della fase a cui è collegata, con lo stesso nome."""
import html

BW, PASSO, X0 = 124, 134, 112
HDR_H, HDR_GAP = 20, 6
BOX_H = 80                  # altezza del riquadro
PAD = 14                    # spazio tra il riquadro e le linee della corsia
LANE_H = BOX_H + 2 * PAD    # altezza di una corsia
# colonna (0-based) di ogni fase: le colonne di una macro-fase sono contigue, nell'ordine del flusso
COL = {'carico': 0, 'conv': 1,
       'rete': 2, 'vett': 3, 'pul': 4, 'tra': 5, 'ind': 6,
       'orac': 7, 'corr': 8, 'addes': 9,
       'arch': 10, 'albero': 11, 'interesse': 12, 'stat': 13}
# attore (corsia) di ogni fase
ATTORE_DI = {'orac': 'Oracolo', 'carico': 'Genealogista', 'corr': 'Genealogista', 'addes': 'Genealogista',
             'conv': 'CPU', 'vett': 'CPU', 'pul': 'CPU', 'ind': 'CPU',
             'rete': 'GPU', 'tra': 'GPU',
             'arch': 'Archivio', 'albero': 'Discendente', 'interesse': 'Discendente', 'stat': 'Discendente'}
ATTORI = ['Oracolo', 'Genealogista', 'CPU', 'GPU', 'Archivio', 'Discendente']
# macro-fasi, in ordine: nome, colore, fasi
MACRO = [('Dal documento all\'indice', '#2e6fbf', ['carico', 'conv']),
         ('Elaborazione', '#e67e22', ['rete', 'vett', 'pul', 'tra', 'ind']),
         ('Addestramento', '#8e44ad', ['orac', 'corr', 'addes']),
         ('Consultazione', '#27ae60', ['arch', 'albero', 'interesse', 'stat'])]
COLORE = {f: c for _, c, fasi in MACRO for f in fasi}
PAGINA_DIRETTA = {'albero': '/goocr/claude/albero/', 'interesse': '/interesse/', 'stat': '/statistiche/'}
MAX_CAR = 22
# frecce: (da, a, tratteggiata). L'ordine conta: le frecce che partono o arrivano allo stesso riquadro si distribuiscono.
EDGES = [('carico', 'conv', False), ('conv', 'rete', False), ('rete', 'vett', False), ('vett', 'pul', False),
         ('pul', 'tra', False), ('tra', 'ind', False), ('ind', 'arch', False),
         ('tra', 'orac', True), ('tra', 'corr', True), ('orac', 'ind', False), ('orac', 'addes', False),
         ('corr', 'ind', True), ('addes', 'tra', True),
         ('arch', 'albero', False), ('arch', 'interesse', False), ('arch', 'stat', False)]
OFF = HDR_H + HDR_GAP + 12                  # spazio della riga delle macro-fasi sopra le corsie
NCOL = max(COL.values()) + 1
W = X0 + NCOL * PASSO + 20                  # larghezza totale: si scorre a destra


def ordine_valido(ordine):
    """L'ordine degli attori, se è una permutazione valida; altrimenti quello di default."""
    if ordine and sorted(ordine) == sorted(ATTORI):
        return list(ordine)
    return list(ATTORI)


def _corto(testo):
    return testo if len(testo) <= MAX_CAR else testo[:MAX_CAR - 1] + '…'


def _tempo(medie, metodo, disp):
    v = medie.get((metodo, disp))
    return f'{v[1]:.1f} s' if v else 'n.d.'


def _gid(colore):
    return colore.lstrip('#')


def _box(nome, x, y, titolo, ingressi, uscite, tempo, tipo='fase'):
    """Riquadro compatto: titolo, ingressi, uscite, tempo (a destra dell'uscita). Sfondo: gradiente della macro-fase."""
    colore = COLORE.get(nome, '#888888')
    cx = x + BW / 2
    ingressi = [ingressi] if isinstance(ingressi, str) else list(ingressi)
    uscite = [uscite] if isinstance(uscite, str) else list(uscite)
    e = [f'<rect x="{x}" y="{y}" width="{BW}" height="{BOX_H}" rx="6" fill="url(#g{_gid(colore)})" stroke="{colore}" stroke-width="2"/>',
         f'<text x="{cx}" y="{y + 12}" text-anchor="middle" font-size="11" font-weight="700" fill="currentColor">{html.escape(titolo)}</text>',
         f'<text x="{x + 6}" y="{y + 23}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">IN</text>']
    for i, t in enumerate(ingressi[:2]):
        e.append(f'<text x="{x + 8}" y="{y + 32 + i * 10}" font-size="10" fill="var(--tx)">· {html.escape(_corto(t))}</text>')
    e.append(f'<line x1="{x + 6}" y1="{y + 44}" x2="{x + BW - 6}" y2="{y + 44}" stroke="var(--ln)" stroke-width="1"/>')
    e.append(f'<text x="{x + 6}" y="{y + 55}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">OUT</text>')
    e.append(f'<text x="{x + BW - 6}" y="{y + 55}" text-anchor="end" font-size="11" font-weight="700" fill="var(--p)">{html.escape(tempo)}</text>')
    for i, t in enumerate(uscite[:2]):
        e.append(f'<text x="{x + 8}" y="{y + 65 + i * 10}" font-size="10" fill="var(--tx)">· {html.escape(_corto(t))}</text>')
    return ''.join(e)


def _gradienti():
    out = []
    for colore in sorted(set(COLORE.values())):
        g = _gid(colore)
        out.append(f'<linearGradient id="g{g}" x1="0" y1="0" x2="0" y2="1">'
                   f'<stop offset="0" stop-color="{colore}" stop-opacity="0.38"/>'
                   f'<stop offset="1" stop-color="{colore}" stop-opacity="0.04"/></linearGradient>')
    return ''.join(out)


def flowchart_svg(medie=None, ordine=None):
    medie = medie or {}
    ordine = ordine_valido(ordine)
    riga = {a: i for i, a in enumerate(ordine)}                  # attore -> posizione (corsia)
    LANE = {f: riga[a] for f, a in ATTORE_DI.items()}             # fase -> corsia
    H = OFF + len(ATTORI) * LANE_H + 46

    def top_corsia(nome):
        return OFF + LANE[nome] * LANE_H

    e = []
    # macro-fasi in una sola riga, da sinistra a destra
    for nome, colore, fasi in MACRO:
        c0 = min(COL[f] for f in fasi)
        c1 = max(COL[f] for f in fasi)
        x = X0 + c0 * PASSO
        w = X0 + c1 * PASSO - x + BW
        e.append(f'<rect x="{x}" y="6" width="{w}" height="{HDR_H}" rx="5" fill="{colore}"/>')
        e.append(f'<text x="{x + 8}" y="20" font-size="11" font-weight="700" fill="#fff">{html.escape(nome)}</text>')
    # corsie, nell'ordine scelto
    for i, nome in enumerate(ordine):
        y = OFF + i * LANE_H
        e.append(f'<rect x="0" y="{y}" width="{W}" height="{LANE_H}" fill="var(--bg2)" opacity="0.5"/>')
        e.append(f'<text class="attore" data-attore="{html.escape(nome)}" x="8" y="{y + LANE_H / 2 + 4}" font-size="12" '
                 f'font-weight="700" fill="var(--mu)" style="cursor:grab">{html.escape(nome)} ⇅</text>')
    for i in range(len(ordine) + 1):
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
        x = X0 + COL[nome] * PASSO
        y = top_corsia(nome) + PAD
        s = _box(nome, x, y, titolo, ingr, uscite, tempo, tipo)
        dove = PAGINA_DIRETTA.get(nome, f'/goocr/claude/attivita/{nome}/')
        e.append(f'<a href="{dove}" style="cursor:pointer">{s}</a>')
    # frecce: esce dal lato di sotto, entra dal lato di sopra, passa solo negli spazi tra corsie e colonne
    uscite_di, entrate_in = {}, {}
    for i, (a, b, _) in enumerate(EDGES):
        uscite_di.setdefault(a, []).append(i)
        entrate_in.setdefault(b, []).append(i)

    def porta(gruppo, nome, i, sotto):
        lista = gruppo[nome]
        dx = (lista.index(i) - (len(lista) - 1) / 2) * 14
        x = X0 + COL[nome] * PASSO + BW / 2 + dx
        y = top_corsia(nome) + PAD + BOX_H if sotto else top_corsia(nome) + PAD
        return x, y

    for i, (a, b, tratto) in enumerate(EDGES):
        sx, sy = porta(uscite_di, a, i, True)
        tx, ty = porta(entrate_in, b, i, False)
        la, lb = LANE[a], LANE[b]
        var = (i % 3 - 1) * 3
        yd = top_corsia(a) + LANE_H + var          # spazio sotto la corsia di partenza
        yu = top_corsia(b) + var                   # spazio sopra la corsia di arrivo
        if lb == la + 1:
            d = f'M{sx},{sy} V{yd} H{tx} V{ty}'
        else:
            # corridoio verticale nello spazio tra due colonne: a destra della partenza se si torna indietro,
            # a sinistra dell'arrivo se si va avanti
            xc = X0 + COL[a] * PASSO + BW + 5 if tx < sx else X0 + COL[b] * PASSO - 5
            d = f'M{sx},{sy} V{yd} H{xc} V{yu} H{tx} V{ty}'
        extra = ' stroke-dasharray="5 4"' if tratto else ''
        e.append(f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="1.5"{extra} marker-end="url(#fr)"/>')
    e.append(f'<text x="8" y="{H - 22}" font-size="11.5" fill="var(--mu)">Frecce continue: passaggio alla fase successiva. Tratteggiate: pagine incerte verso la correzione e l\'Oracolo, correzione verso l\'indice, modello nuovo verso la trascrizione.</text>')
    e.append(f'<text x="8" y="{H - 6}" font-size="11.5" fill="var(--mu)">Tempi: mediana per pagina dei lavori delle ultime 24 ore. n.d. = non misurato. Trascina il nome di un attore per cambiare l\'ordine delle corsie.</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" data-off="{OFF}" data-lane="{LANE_H}" style="color:var(--tx)" role="img" aria-label="Flusso di lavoro di elParet">'
            '<defs><marker id="fr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker>' + _gradienti() + '</defs>' + ''.join(e) + '</svg>')
