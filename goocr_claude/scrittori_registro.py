"""elParet: registro degli scrittori (fase 11, Identificazione scrittore).

Una riga per scrittore: anno di inizio e fine in cui compare negli atti (dagli eventi indicizzati), comuni in cui
si è visto, numero di atti e di righe. Le date vengono dagli eventi collegati alle righe (ScrittoreRiga.atto).
Finché la fase non ha assegnato gli scrittori, il registro è vuoto e lo dice."""
from collections import defaultdict


def _righe_scrittori(user=None, docs=None, opz=None):
    from .models import Evento, Scrittore, ScrittoreRiga
    limite = (opz or {}).get('limite') or 500
    assegnate = ScrittoreRiga.objects.exclude(scrittore=None).exclude(atto='').values_list('scrittore_id', 'atto', 'line_id')
    per_scrittore = defaultdict(lambda: {'atti': set(), 'righe': 0})
    atti_ids = set()
    for sid, atto, _ in assegnate.iterator(chunk_size=5000):
        per_scrittore[sid]['atti'].add(atto)
        per_scrittore[sid]['righe'] += 1
        if atto.isdigit():
            atti_ids.add(int(atto))
    eventi = {e['pk']: e for e in Evento.objects.filter(pk__in=atti_ids).values('pk', 'anno', 'fonte__comune')}
    nomi = dict(Scrittore.objects.values_list('pk', 'nome'))
    righe = []
    for sid, dati in per_scrittore.items():
        anni, comuni = [], set()
        for a in dati['atti']:
            e = eventi.get(int(a)) if a.isdigit() else None
            if e:
                if e['anno']:
                    anni.append(e['anno'])
                if e['fonte__comune']:
                    comuni.add(e['fonte__comune'])
        righe.append({
            'id': sid, 'scrittore': nomi.get(sid) or f'Scrittore {sid}',
            'inizio': min(anni) if anni else '', 'fine': max(anni) if anni else '',
            'comuni': ', '.join(sorted(comuni)), 'atti': len(dati['atti']), 'righe_n': dati['righe'],
        })
    righe.sort(key=lambda r: (r['inizio'] == '', r['inizio'], r['scrittore']))
    return {
        'colonne_input': [{'k': 'scrittore', 'n': 'Mano estensore'}],
        'colonne_parametri': [{'k': 'inizio', 'n': 'Dal', 'cls': 'num'}, {'k': 'fine', 'n': 'Al', 'cls': 'num'}],
        'colonne_output': [{'k': 'comuni', 'n': 'Comuni'}, {'k': 'atti', 'n': 'Atti', 'cls': 'num'},
                           {'k': 'righe_n', 'n': 'Righe', 'cls': 'num'}],
        'righe': righe[:limite], 'altre': len(righe) > limite, 'hover': 'riga', 'strisce': True,
    }


def strisce_png(request, pk):
    """Foglio PNG con le strisce di scrittura di uno scrittore (fino a 40 righe), ritagliate dalle pagine."""
    from django.http import HttpResponse, Http404
    from io import BytesIO
    from PIL import Image, ImageDraw
    from core.models import DocumentPart, Line
    from .models import ScrittoreRiga
    from . import scrittori_firma as sf
    if not request.user.is_authenticated:
        raise Http404
    righe = list(ScrittoreRiga.objects.filter(scrittore_id=pk).order_by('line_id').values_list('line_id', flat=True)[:40])
    W, H = 900, 60
    foglio = Image.new('RGB', (W, max(H, H * len(righe))), 'white')
    d = ImageDraw.Draw(foglio)
    cache = {}
    for i, lid in enumerate(righe):
        l = Line.objects.filter(pk=lid).values('document_part_id', 'mask').first()
        if not l:
            continue
        dp = l['document_part_id']
        if dp not in cache:
            cache.clear()
            cache[dp] = Image.open(DocumentPart.objects.get(pk=dp).image.path)
        r = sf.ritaglia(cache[dp], l['mask'])
        if r is None:
            continue
        h = 50
        w = min(W - 120, int(r.width * h / r.height))
        foglio.paste(r.convert('RGB').resize((w, h)), (120, i * H + 5))
        d.text((6, i * H + 20), f'#{lid}', fill='black')
    buf = BytesIO()
    foglio.save(buf, format='PNG')
    return HttpResponse(buf.getvalue(), content_type='image/png')


def strisce_pagina(request, pk):
    """Pagina con il foglio di strisce di uno scrittore."""
    from django.http import HttpResponse, Http404
    from .models import Scrittore
    if not request.user.is_authenticated:
        raise Http404
    s = Scrittore.objects.filter(pk=pk).first()
    if not s:
        raise Http404
    nome = s.nome or f'Scrittore {s.pk}'
    corpo = (f'<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
             f'<title>{nome} · strisce</title><style>body{{font:14px system-ui,sans-serif;margin:16px;background:#fffdf8;color:#24211c}}'
             f'img{{max-width:100%;border:1px solid #ddd6c8}}</style></head><body><h3>{nome}</h3>'
             f'<p>{s.note}</p><img src="/scrittori/{s.pk}/strisce.png" alt="strisce di scrittura"></body></html>')
    return HttpResponse(corpo)
