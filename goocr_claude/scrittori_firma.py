"""elParet: firma della scrittura di ogni riga (impronta dell'immagine), per raggruppare le righe per scrittore.

La firma è un vettore fisso ricavato dal ritaglio della riga: scala di grigi, normalizzata in altezza e larghezza,
inchiostro per colonna e per fascia. Non richiede modelli: è la stessa per ogni riga, quindi confrontabile.
Il raggruppamento (similarità coseno) è in raggruppa(). Nessun dato esce dal server."""
import math

ALTEZZA, LARGHEZZA, FASCE = 24, 160, 12


def ritaglia(img, maschera):
    """Ritaglio della riga dal poligono della maschera, su sfondo bianco. img: PIL Image."""
    from PIL import Image, ImageDraw
    xs = [p[0] for p in maschera]; ys = [p[1] for p in maschera]
    x0, y0, x1, y1 = max(0, min(xs)), max(0, min(ys)), min(img.width, max(xs)), min(img.height, max(ys))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    gris = img.convert('L').crop((x0, y0, x1, y1))
    mk = Image.new('L', gris.size, 0)
    ImageDraw.Draw(mk).polygon([(x - x0, y - y0) for x, y in maschera], fill=255)
    fondo = Image.new('L', gris.size, 255)
    fondo.paste(gris, (0, 0), mk)
    return fondo


def firma(riga):
    """Vettore della firma (lista di float, lunghezza fissa) di un ritaglio PIL in scala di grigi."""
    from PIL import Image, ImageOps
    img = ImageOps.autocontrast(riga.resize((LARGHEZZA, ALTEZZA), Image.BILINEAR))
    px = img.load()
    inchiostro = [[(255 - px[x, y]) / 255.0 for x in range(LARGHEZZA)] for y in range(ALTEZZA)]
    # profilo per fasce orizzontali (dove sta l'inchiostro in altezza)
    fasce = [0.0] * FASCE
    for y in range(ALTEZZA):
        fasce[y * FASCE // ALTEZZA] += sum(inchiostro[y]) / LARGHEZZA
    # profilo per colonne a blocchi (dove sta l'inchiostro in lunghezza)
    blocchi = [0.0] * 20
    for x in range(LARGHEZZA):
        blocchi[x * 20 // LARGHEZZA] += sum(inchiostro[y][x] for y in range(ALTEZZA))
    v = fasce + [b / (ALTEZZA * LARGHEZZA / 20) for b in blocchi]
    norma = math.sqrt(sum(a * a for a in v)) or 1.0
    return [a / norma for a in v]


def similarita(a, b):
    return sum(x * y for x, y in zip(a, b))


def raggruppa(firme, soglia=0.93):
    """Raggruppamento semplice: ogni riga entra nel primo gruppo il cui rappresentante è abbastanza simile.
    firme: lista di (chiave, vettore). Restituisce {gruppo: [chiavi]}."""
    rappr, gruppi = [], {}
    for chiave, v in firme:
        best, bs = None, soglia
        for i, r in enumerate(rappr):
            s = similarita(v, r)
            if s >= bs:
                best, bs = i, s
        if best is None:
            rappr.append(v); best = len(rappr) - 1
        gruppi.setdefault(best, []).append(chiave)
    return gruppi


def firma_appresa(rete, riga):
    """Firma appresa: uscita dell'ultimo strato ricorrente della rete di trascrizione, mediata sulla larghezza
    della riga. rete: RecognitionTaskModel caricato; riga: ritaglio PIL. Restituisce lista di float normalizzata."""
    import torch
    h = 120
    w = max(16, int(riga.width * h / riga.height))
    x = torch.tensor(list(riga.convert('L').resize((w, h)).getdata()), dtype=torch.float32).view(h, w).div(255.0)
    out = {}
    gancio = rete.net.nn.L_16.register_forward_hook(lambda m, i, o: out.__setitem__('f', o))
    try:
        with torch.no_grad():
            rete.net(x.unsqueeze(0).unsqueeze(0))
    finally:
        gancio.remove()
    v = out['f'][0][0].mean(dim=(1, 2))
    v = v / (v.norm() + 1e-9)
    return v.tolist()
