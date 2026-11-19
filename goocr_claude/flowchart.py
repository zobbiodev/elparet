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
# ordine di flusso delle fasi: la colonna (0-based) di ciascuna è la sua posizione in questo elenco
from .fase import COLORE as COLORE_GRUPPO, FASI, url_fase  # noqa: E402  (fonte unica delle 20 fasi: SPECIFICHE D)
FLUSSO = [f[1] for f in FASI]
COL = {f: i for i, f in enumerate(FLUSSO)}
# voce del menu laterale di ogni fase (stessa numerazione del flowchart): la chiave della fase
MENU_FASE = {f: f for f in FLUSSO}
# corsie: ogni corsia ha un identificativo e un nome. Lo stesso attore può avere più corsie (es. GPU, CPU),
# così le frecce non si intrecciano: la corsia è il posto in cui si fa la fase.
LANES = [('antenati', 'Documenti Antenati'), ('gen', 'Genealogista'), ('cpu1', 'CPU'), ('gpu1', 'GPU'),
         ('gpu2', 'GPU'), ('orac', 'Oracolo'), ('cpu2', 'CPU'), ('arch', 'Archivio'), ('disc', 'Discendente')]
LANE_NOME = dict(LANES)
# corsia di ogni fase
FASE_LANE = {'scarico': 'antenati', 'carico': 'gen', 'corr': 'gen', 'ctrl': 'gen', 'modelli': 'gen', 'esporta': 'gen',
             'conv': 'cpu1', 'class': 'cpu1', 'vett': 'cpu1', 'pul': 'cpu1', 'rete': 'gpu1',
             'scrit': 'gpu1', 'tra': 'gpu2', 'addes': 'gpu2', 'ind': 'cpu2', 'camp': 'cpu2',
             'orac': 'orac', 'arch': 'arch', 'albero': 'disc', 'interesse': 'disc', 'stat': 'disc'}
# macro-fasi, in ordine: nome, colore, fasi
MACRO = [(g, c, [f[1] for f in FASI if f[2] == g]) for g, c in COLORE_GRUPPO.items()]
COLORE = {f: c for _, c, fasi in MACRO for f in fasi}
MAX_CAR = 22
# frecce: (da, a, tratteggiata). L'ordine conta: le frecce che partono o arrivano allo stesso riquadro si distribuiscono.
EDGES = [('scarico', 'carico', False), ('carico', 'conv', False), ('conv', 'class', False), ('class', 'rete', False),
         ('rete', 'vett', False), ('vett', 'pul', False), ('pul', 'ctrl', False), ('ctrl', 'scrit', False), ('scrit', 'tra', False),
         ('ctrl', 'rete', True),                                   # «risegmenta»: la pagina torna alla rete
         ('tra', 'ind', False), ('ind', 'arch', False),
         ('tra', 'corr', True), ('corr', 'ind', False),
         ('tra', 'camp', True), ('camp', 'orac', True), ('orac', 'addes', False), ('corr', 'addes', True),
         ('addes', 'modelli', False), ('modelli', 'tra', True),
         ('arch', 'albero', False), ('arch', 'interesse', False), ('arch', 'stat', False), ('arch', 'esporta', False),
         ('albero', 'esporta', False)]
OFF = HDR_H + HDR_GAP + 12                  # spazio della riga delle macro-fasi sopra le corsie
NCOL = max(COL.values()) + 1
W = X0 + NCOL * PASSO + 20                  # larghezza totale: si scorre a destra


def ordine_valido(ordine):
    """L'ordine delle corsie (identificativi), se è una permutazione valida; altrimenti quello di default."""
    ids = [l[0] for l in LANES]
    if ordine and sorted(ordine) == sorted(ids):
        return list(ordine)
    return ids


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
    titolo = titolo if len(titolo) <= 14 else titolo[:13] + '…'
    e = [f'<rect x="{x}" y="{y}" width="{BW}" height="{BOX_H}" rx="6" fill="url(#g{_gid(colore)})" stroke="{colore}" stroke-width="2"/>',
         f'<text x="{cx - 6}" y="{y + 12}" text-anchor="middle" font-size="11" font-weight="700" fill="currentColor">{html.escape(titolo)}</text>',
         f'<text x="{x + 6}" y="{y + 23}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">IN</text>']
    for i, t in enumerate(ingressi[:2]):
        e.append(f'<text x="{x + 8}" y="{y + 32 + i * 10}" font-size="10" fill="var(--tx)">· {html.escape(_corto(t))}</text>')
    e.append(f'<line x1="{x + 6}" y1="{y + 44}" x2="{x + BW - 6}" y2="{y + 44}" stroke="var(--ln)" stroke-width="1"/>')
    e.append(f'<text x="{x + 6}" y="{y + 55}" font-size="8" font-weight="700" letter-spacing="0.5" fill="var(--mu)">OUT</text>')
    e.append(f'<text x="{x + BW - 6}" y="{y + BOX_H - 5}" text-anchor="end" font-size="11" font-weight="700" fill="var(--p)">{html.escape(tempo)}</text>')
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
    """HTML del flusso: riga delle macro-fasi e colonna degli attori fisse mentre si scorre (come Excel)."""
    medie = medie or {}
    ordine = ordine_valido(ordine)
    riga = {a: i for i, a in enumerate(ordine)}                  # corsia -> posizione
    LANE = {f: riga[c] for f, c in FASE_LANE.items()}             # fase -> posizione della corsia
    H = OFF + len(LANES) * LANE_H + 46
    LW = X0                                                      # larghezza della colonna degli attori

    def top_corsia(nome):
        return OFF + LANE[nome] * LANE_H

    # riga delle macro-fasi (fissa in alto)
    intest = []
    for nome, colore, fasi in MACRO:
        c0 = min(COL[f] for f in fasi)
        c1 = max(COL[f] for f in fasi)
        x = X0 + c0 * PASSO
        w = X0 + c1 * PASSO - x + BW
        intest.append(f'<rect x="{x}" y="6" width="{w}" height="{HDR_H}" rx="5" fill="{colore}"/>')
        intest.append(f'<text x="{x + 8}" y="20" font-size="11" font-weight="700" fill="#fff" style="font-family:Roboto,system-ui,sans-serif;text-transform:uppercase;letter-spacing:.04em">{html.escape(nome)}</text>')
    # colonna degli attori (fissa a sinistra), con le stesse coordinate verticali del disegno
    etich = []
    for i, nome in enumerate(ordine):
        y = OFF + i * LANE_H
        etich.append(f'<rect x="0" y="{y}" width="{LW}" height="{LANE_H}" fill="var(--surf)"/>')
        parole = LANE_NOME[nome].split(' ')
        righe = [' '.join(parole[:1]), ' '.join(parole[1:])] if len(parole) > 1 else [LANE_NOME[nome]]
        righe[-1] = righe[-1] + ' ⇅'
        tspan = ''.join(f'<tspan x="8" dy="{0 if k == 0 else 14}">{html.escape(t)}</tspan>' for k, t in enumerate(righe))
        etich.append(f'<text class="attore" data-attore="{html.escape(nome)}" x="8" y="{y + LANE_H / 2 - (7 if len(righe) > 1 else -4)}" font-size="12" '
                     f'font-weight="700" fill="var(--mu)" style="cursor:grab;font-family:Roboto,system-ui,sans-serif;text-transform:uppercase;letter-spacing:.03em">{tspan}</text>')
    # corpo: corsie, riquadri, frecce
    e = []
    for i, nome in enumerate(ordine):
        y = OFF + i * LANE_H
        e.append(f'<rect x="{LW}" y="{y}" width="{W - LW}" height="{LANE_H}" fill="var(--bg2)" opacity="0.5"/>')
    for i in range(len(ordine) + 1):
        y = OFF + i * LANE_H
        e.append(f'<line x1="{LW}" y1="{y}" x2="{W}" y2="{y}" stroke="var(--mu)" stroke-opacity="0.45" stroke-width="1" stroke-dasharray="6 5"/>')
    specs = {
        'scarico': ('Scarico zip', ['registri scelti'], ['zip'], 'n.d.', 'umano'),
        'carico': ('Caricamento', ['zip', 'upload'], ['pagine grezze'], 'n.d.', 'umano'),
        'conv': ('Conversione', ['pagine grezze'], ['immagini'], 'n.d.', 'fase'),
        'rete': ('Rete neurale', ['immagini'], ['mappa di calore'],
                 _tempo(medie, 'rete', 'GPU') if ('rete', 'GPU') in medie else _tempo(medie, 'rete', 'CPU'), 'fase'),
        'vett': ('Vettorizzazione', ['mappa di calore'], ['linee e regioni'], _tempo(medie, 'vettorizzazione', 'CPU'), 'fase'),
        'pul': ('Pulizia pagina', ['linee e regioni'], ['linee pulite'], _tempo(medie, 'pulizia', 'CPU'), 'fase'),
        'tra': ('Trascrizione', ['linee pulite', 'modello'], ['testo sicuro', 'pagine incerte'],
                _tempo(medie, 'transcribe', 'GPU') if ('transcribe', 'GPU') in medie else _tempo(medie, 'transcribe', 'CPU'), 'fase'),
        'ind': ('Indicizzazione', ['trascrizione in uso'], ['eventi di indice'], _tempo(medie, 'indicizza', 'CPU'), 'fase'),
        'camp': ('Campagna Oracolo', ['pagine incerte'], ['lotti'], 'n.d.', 'fase'),
        'class': ('Classificazione', ['immagini'], ['tipo di pagina'], 'n.d.', 'fase'),
        'ctrl': ('Controllo', ['linee pulite'], ['esito: ok o risegmenta'], 'manuale', 'umano'),
        'scrit': ('Scrittore', ['righe'], ['scrittore per atto'], 'automatico', 'fase'),
        'modelli': ('Modelli', ['modelli provati'], ['modello per registro'], 'manuale', 'umano'),
        'esporta': ('Esporta', ['archivio', 'albero'], ['CSV, Excel, Word'], 'istantaneo', 'nota'),
        'orac': ('Oracolo', ['lotti'], ['letture verificate'], 'manuale', 'umano'),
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
        dove = url_fase(nome)
        num = FLUSSO.index(nome) + 1
        colore = COLORE.get(nome, '#888888')
        badge = (f'<circle cx="{x + BW - 11}" cy="{y + 11}" r="8" fill="{colore}" stroke="#fff" stroke-width="1.2"/>'
                 f'<text x="{x + BW - 11}" y="{y + 15}" text-anchor="middle" font-size="10" font-weight="700" fill="#fff">{num}</text>')
        e.append(f'<a href="{dove}" style="cursor:pointer">{_box(nome, x, y, titolo, ingr, uscite, tempo, tipo)}{badge}</a>')
    # frecce: esce dal lato di sotto, entra dal lato di sopra; passa solo negli spazi tra corsie e colonne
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

    # un'uscita verso più riquadri della stessa corsia: un solo tronco che si dirama
    raggruppate = {}
    for a, lista in uscite_di.items():
        b_lane = {LANE[EDGES[i][1]] for i in lista}
        if len(lista) > 1 and len(b_lane) == 1 and len({EDGES[i][2] for i in lista}) == 1:
            raggruppate[a] = lista
    gia = set()
    for a, lista in raggruppate.items():
        sx = X0 + COL[a] * PASSO + BW / 2
        sy = top_corsia(a) + PAD + BOX_H
        yd = top_corsia(a) + LANE_H
        tratto = EDGES[lista[0]][2]
        extra = ' stroke-dasharray="5 4"' if tratto else ''
        tx = [X0 + COL[EDGES[i][1]] * PASSO + BW / 2 for i in lista]
        e.append(f'<path d="M{sx},{sy} V{yd} H{max(tx)}" fill="none" stroke="currentColor" stroke-width="1.5"{extra}/>')
        for i, x in zip(lista, tx):
            b = EDGES[i][1]
            e.append(f'<path d="M{x},{yd} V{top_corsia(b) + PAD}" fill="none" stroke="currentColor" stroke-width="1.5"{extra} marker-end="url(#fr)"/>')
        gia.update(lista)
    for i, (a, b, tratto) in enumerate(EDGES):
        if i in gia:
            continue
        sx, sy = porta(uscite_di, a, i, True)
        tx, ty = porta(entrate_in, b, i, False)
        la, lb = LANE[a], LANE[b]
        var = (i % 3 - 1) * 3
        yd = top_corsia(a) + LANE_H + var
        yu = top_corsia(b) + var
        if lb == la + 1:
            d = f'M{sx},{sy} V{yd} H{tx} V{ty}'
        else:
            xc = X0 + COL[a] * PASSO + BW + 5 if tx < sx else X0 + COL[b] * PASSO - 5
            d = f'M{sx},{sy} V{yd} H{xc} V{yu} H{tx} V{ty}'
        extra = ' stroke-dasharray="5 4"' if tratto else ''
        e.append(f'<path d="{d}" fill="none" stroke="currentColor" stroke-width="1.5"{extra} marker-end="url(#fr)"/>')
    legenda = ('<text x="{x}" y="{y}" font-size="11.5" fill="var(--mu)">{t}</text>')
    e.append(legenda.format(x=X0 + 8, y=H - 22, t='Frecce continue: passaggio alla fase successiva. Tratteggiate: pagine incerte verso la correzione e l\'Oracolo, letture della correzione verso l\'addestramento, modello nuovo verso la trascrizione. L\'indicizzazione legge la trascrizione in uso.'))
    e.append(legenda.format(x=X0 + 8, y=H - 6, t='Tempi: mediana per pagina dei lavori delle ultime 24 ore. n.d. = non misurato. Trascina il nome di un attore per cambiare l\'ordine delle corsie.'))
    marker = ('<defs><marker id="fr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
              '<path d="M0,0 L10,5 L0,10 z" fill="currentColor"/></marker>' + _gradienti() + '</defs>')
    corpo_svg = (f'<svg class="flusso-corpo" viewBox="{LW} {OFF} {W - LW} {H - OFF}" width="{W - LW}" height="{H - OFF}" '
                 f'data-off="{OFF}" data-lane="{LANE_H}" style="color:var(--tx);display:block">{marker}{"".join(e)}</svg>')
    intest_svg = (f'<svg viewBox="{LW} 0 {W - LW} {OFF}" width="{W - LW}" height="{OFF}" style="display:block">'
                  + ''.join(intest) + '</svg>')
    etich_svg = (f'<svg class="flusso-etich" viewBox="0 {OFF} {LW} {H - OFF}" width="{LW}" height="{H - OFF}" '
                 f'data-off="{OFF}" data-lane="{LANE_H}" style="display:block">' + ''.join(etich) + '</svg>')
    return ('<div class="flusso-wrap" style="overflow:auto;max-height:76vh;position:relative">'
            f'<div style="display:grid;grid-template-columns:{LW}px {W - LW}px;width:{W}px">'
            f'<div style="position:sticky;top:0;left:0;z-index:6;background:var(--surf);height:{OFF}px"></div>'
            f'<div style="position:sticky;top:0;z-index:5;background:var(--surf)">{intest_svg}</div>'
            f'<div style="position:sticky;left:0;z-index:4;background:var(--surf)">{etich_svg}</div>'
            f'<div>{corpo_svg}</div>'
            '</div></div>')
