# goocr: controllo della trascrizione "Claude" dell'indice e indice normalizzato in CSV
import csv, re
from collections import defaultdict
from datetime import date as D
from core.models import Document, LineTranscription

DOC = 'Sale_con_Marasino'
ANNI = range(1806, 1811)
MESI = [(r'genn|gen\b', 1), (r'febb|feb\b', 2), (r'marz|mar\b', 3), (r'apr', 4), (r'magg|mag\b', 5),
        (r'giug|giu\b', 6), (r'lugl|lug\b', 7), (r'agos|ago\b', 8), (r'sett|7bre', 9),
        (r'ott|8bre', 10), (r'nov|9bre', 11), (r'dic|xbre|10bre', 12)]
NOME_MESE = ['', 'gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio', 'agosto',
             'settembre', 'ottobre', 'novembre', 'dicembre']
STAMPATO = ('tavola', 'cognome', 'data dell', 'foglio', 'registro', 'dipart', 'cantone', 'comune', 'regno',
            'del registro', 'oglio registro', 'distretto', 'dall')
ESATTI = {'ann', 'del', 'oglio', 'nascite', 'matrimonj', 'morti', 'rubriche'}

def mese(t):
    for rx, n in MESI:
        if re.match(rx, t.lower()):
            return n
def leggi_data(t):
    m = re.search(r'(\d{1,2})\s*[\.,]?\s+([A-Za-z0-9][A-Za-z0-9\.^]*?)\s*[\.,]?\s+(1[78]\d\d)', t)
    return (int(m.group(1)), mese(m.group(2)), int(m.group(3))) if m else None
def num(rx, t):
    m = re.search(rx, t, re.I)
    return int(m.group(1)) if m else None
def y(l): p = l.baseline or l.mask; return sum(a[1] for a in p) / len(p)
def x(l): p = l.baseline or l.mask; return min(a[0] for a in p)

doc = Document.objects.filter(name__startswith=DOC).order_by('-pk').first()
lts = list(LineTranscription.objects.filter(line__document_part__document=doc, transcription__name='Claude')
           .exclude(content='').select_related('line', 'line__document_part'))
per_pagina = defaultdict(list)
for t in lts:
    per_pagina[t.line.document_part].append(t)

righe = []
extra = {}
for part, ts in sorted(per_pagina.items(), key=lambda kv: kv[0].order):
    testo = [t for t in ts if len(t.content.strip()) > 2 and not t.content.lower().startswith(STAMPATO)
             and t.content.lower().strip(' .') not in ESATTI]
    date = [t for t in testo if leggi_data(t.content)]
    nomi = [t for t in testo if t not in date and not any(c.isdigit() for c in t.content)]
    for d in date:   # pezzi della stessa riga a destra della data (es. "atto n.o 9")
        coda = [t for t in testo if t is not d and t not in date and t not in nomi
                and x(t.line) > x(d.line) and abs(y(t.line) - y(d.line)) < 40]
        extra[d.pk] = ' '.join(t.content.strip() for t in sorted(coda, key=lambda t: x(t.line)))
    usate = set()
    for n in sorted(nomi, key=lambda t: y(t.line)):
        cand = [d for d in date if x(d.line) > x(n.line) and d.pk not in usate]
        d = min(cand, key=lambda d: abs(y(d.line) - y(n.line))) if cand else None
        if d is not None and abs(y(d.line) - y(n.line)) > 80:
            d = None
        if d is not None:
            usate.add(d.pk)
        righe.append((part, n, d))
    for d in date:
        if d.pk not in usate:
            righe.append((part, None, d))

uscita = []
for part, n, d in righe:
    av = []
    nome = n.content.strip() if n else ''
    dt = (d.content.strip() + ' ' + extra.get(d.pk, '')).strip() if d else ''
    parti = nome.split()
    padre = ''
    m = re.search(r'\bf(?:igli|ig\.|\.)\w*\s+(?:di|del|q\.?m\.?|fu)\s+(.+)$', nome, re.I)
    nome_pulito = nome[:m.start()].strip() if m else nome
    if m:
        padre = m.group(1)
    cognome = nome_pulito.split()[0] if nome_pulito else ''
    nomi = ' '.join(nome_pulito.split()[1:])
    g = ms = a = None
    if d and leggi_data(dt):
        g, ms, a = leggi_data(dt)
    fo = num(r'fo[gl]\w*\.?\s*(\d+)', dt) if dt else None
    at = num(r'att\w*\.?\s*[-–]?\s*(?:n\.?\s*[o°º]?\.?\s*)?(\d+)', dt) if dt else None
    if at is None and dt and re.search(r'att\w*\.?\s*[-–]?\s*I\b', dt): at = 1
    iso = ''
    if not n: av.append('data senza nome')
    if not d: av.append('nome senza data')
    if n and len(parti) == 1: av.append('solo cognome: riga spezzata?')
    if n and parti and len(parti[-1]) <= 3 and not parti[-1].endswith('.') and parti[-1][0].isupper():
        av.append('nome forse troncato')
    if '[?]' in nome + dt or '[...]' in nome + dt: av.append('lettura incerta')
    if d:
        if a not in ANNI: av.append(f'anno {a} fuori 1806-1810')
        if ms is None: av.append('mese non riconosciuto')
        if g and ms and a:
            try: iso = D(a, ms, g).isoformat()
            except ValueError: av.append('data impossibile')
        if at is None: av.append('manca n. atto')
        if a and a >= 1808 and fo is None: av.append('manca foglio')
        lim = 8 if a and a <= 1807 else 4
        if fo and at and not (fo <= at <= lim * fo + 3): av.append(f'foglio {fo} e atto {at} poco coerenti')
    uscita.append({'pagina': part.order + 1, 'cognome': cognome, 'nomi': nomi, 'padre': padre,
                   'data_iso': iso, 'giorno': g or '', 'mese': NOME_MESE[ms] if ms else '', 'anno': a or '',
                   'foglio': fo or '', 'atto': at or '', 'avvisi': '; '.join(av),
                   'testo_nome': nome, 'testo_data': dt,
                   'id_riga_nome': n.line_id if n else '', 'id_riga_data': d.line_id if d else ''})

per_anno = defaultdict(list)
for u in uscita:
    if u['data_iso'] and u['atto']:
        per_anno[u['anno']].append(u)
def aggiungi(u, testo):
    if testo not in u['avvisi']:
        u['avvisi'] = (u['avvisi'] + '; ' if u['avvisi'] else '') + testo
for anno, lista in per_anno.items():
    visti = defaultdict(list)
    for u in lista:
        visti[u['atto']].append(u)
    for at, us in visti.items():
        if len(us) > 1:
            for u in us: aggiungi(u, f'atto {at} ripetuto nel {anno}')
    ordinati = sorted(lista, key=lambda u: u['atto'])
    for prima, dopo in zip(ordinati, ordinati[1:]):
        if dopo['data_iso'] < prima['data_iso']:
            for u in (prima, dopo): aggiungi(u, 'data e numero atto in ordine diverso')

with open('/tmp/indice_normalizzato.csv', 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(uscita[0].keys()), delimiter=';')
    w.writeheader(); w.writerows(uscita)

conta = defaultdict(int)
for u in uscita:
    for a in filter(None, u['avvisi'].split('; ')):
        conta[re.sub(r'\d+', 'N', a)] += 1
print(f"Voci dell'indice: {len(uscita)} | con avvisi: {sum(1 for u in uscita if u['avvisi'])}")
for k, v in sorted(conta.items(), key=lambda kv: -kv[1]):
    print(f'  {v:4d}  {k}')
