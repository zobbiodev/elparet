"""goocr: dati in formato tabellare (schema unico per nati, morti, matrimoni...).

Uno schema solo per tutti i registri: una riga per evento, con la colonna "tipo"
(nascita, morte, matrimonio, pubblicazione, allegato) e "fonte" (indice o atto).
Ogni tipo riempie le colonne che ha; le altre restano vuote.

Per ora vengono estratti gli INDICI (abbinamento nome-data per posizione, metodo 1).
Per gli atti la riga per evento arriverà con la fase di estrazione.

  /goocr/claude/tabella/pagina/<part>.json   righe di una pagina (pannello sotto l'editor)
  /goocr/claude/tabella/documento/<doc>.csv  tutto un registro
  /goocr/claude/tabella/progetto/<id>.csv    tutti i registri di un progetto (0 = tutti)
  /goocr/claude/tabella/                     pagina con i link di scaricamento
"""
import csv
import html
import io
import re
from collections import defaultdict
from datetime import date as D

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse

from .views import STILE

COLONNE = ['tipo', 'fonte', 'comune', 'anni_registro', 'registro', 'pagina',
           'cognome', 'nomi', 'padre', 'coniuge_cognome', 'coniuge_nomi',
           'data_iso', 'giorno', 'mese', 'anno', 'foglio', 'atto',
           'eta', 'nascita_stimata', 'professione', 'domicilio',
           'avvisi', 'testo_nome', 'testo_data', 'trascrizione', 'id_righe', 'link']

MESI = [(r'genn|gen\b', 1), (r'febb|feb\b', 2), (r'marz|mar\b', 3), (r'apr', 4), (r'magg|mag\b', 5),
        (r'giug|giu\b', 6), (r'lugl|lug\b', 7), (r'agos|ago\b', 8), (r'sett|7bre', 9),
        (r'ott|8bre', 10), (r'nov|9bre', 11), (r'dic|xbre|10bre', 12)]
NOME_MESE = ['', 'gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio', 'agosto',
             'settembre', 'ottobre', 'novembre', 'dicembre']
STAMPATO = ('tavola', 'cognome', 'data dell', 'foglio', 'registro', 'dipart', 'cantone', 'comune', 'regno',
            'del registro', 'oglio registro', 'distretto', 'dall', 'nome degli sposi', 'sposi')
ESATTI = {'ann', 'del', 'oglio', 'nascite', 'matrimonj', 'morti', 'rubriche'}


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


# ---------------------------------------------------------------- descrizione del registro
def info_registro(nome):
    n = nome.lower()
    if 'allegati' in n:
        tipo = 'allegato'
    elif 'pubblicazioni' in n:
        tipo = 'pubblicazione'
    elif 'matrimoni' in n:
        tipo = 'matrimonio'
    elif 'morti' in n:
        tipo = 'morte'
    elif 'nati' in n or 'battesim' in n:
        tipo = 'nascita'
    else:
        tipo = ''
    m = re.match(r'^(?P<comune>.+?)_(?P<a1>1[5-9]\d\d)(?:_(?P<a2>1[5-9]\d\d))?_', nome)
    comune = m['comune'].replace('_', ' ') if m else ''
    anni = (m['a1'] + (f"-{m['a2']}" if m['a2'] else '')) if m else ''
    return {'tipo': tipo, 'fonte': 'indice' if 'indice' in n else 'atto', 'comune': comune, 'anni': anni}


# ---------------------------------------------------------------- testo scelto per ogni riga
def testi_pagina(part):
    """{line: testo} usando la trascrizione migliore disponibile per ogni riga:
    correzione a mano («Manuale - utente»), poi Claude verificato sull'immagine, poi Gemini (pagina intera prima delle strisce) e Claude, poi il modello kraken più recente."""
    from core.models import LineTranscription
    return _scegli_testi(LineTranscription.objects.filter(line__document_part=part))


def testi_righe(ids):
    """Come testi_pagina, ma solo per le righe indicate (anche di pagine diverse), in un colpo."""
    from core.models import LineTranscription
    return _scegli_testi(LineTranscription.objects.filter(line_id__in=ids))


def _scegli_testi(qs):
    ver = lambda nome: int((re.findall(r'(\d+)$', nome) or ['0'])[-1])
    scelte = {}
    # solo le colonne che servono: «graphs» (un JSON enorme per riga) rendeva lenta ogni lettura
    for line_id, testo, nome in qs.exclude(content='').values_list('line_id', 'content', 'transcription__name'):
        prio = ((3, 0) if nome.startswith('Manuale - ') else (2, 5) if nome == 'Claude verificato' else (2, 0) if nome == 'Claude'
                else (2, 2 if nome.endswith(' pagina') else 1) if nome.startswith('Oracolo Gemini')
                else ((1, int(any(v in nome.lower() for v in ('indici', 'nati', 'morti', 'matrimoni', 'allegati'))), ver(nome))
                      if nome.startswith('kraken:') else (0, 0)))
        if line_id not in scelte or prio > scelte[line_id][0]:
            scelte[line_id] = (prio, testo, nome)
    return {k: (v[1], v[2]) for k, v in scelte.items()}


def _mese(t):
    for rx, n in MESI:
        if re.match(rx, t.lower()):
            return n


def _data(t):
    m = re.search(r'(\d{1,2})\s*[\.,]?\s+([A-Za-z0-9][A-Za-z0-9\.^]*?)\s*[\.,]?\s+(1[78]\d\d)', t)
    return (int(m.group(1)), _mese(m.group(2)), int(m.group(3))) if m else None


def _num(rx, t):
    m = re.search(rx, t, re.I)
    return int(m.group(1)) if m else None


def _y(l):
    p = l.baseline or l.mask
    return sum(a[1] for a in p) / len(p)


def _x(l):
    p = l.baseline or l.mask
    return min(a[0] for a in p)


# ---------------------------------------------------------------- indici
def righe_indice(part, info, testi):
    lines = [l for l in part.lines.all() if (l.baseline or l.mask) and l.pk in testi]
    tx = lambda l: testi[l.pk][0].strip()
    testo = [l for l in lines if len(tx(l)) > 2 and not tx(l).lower().startswith(STAMPATO)
             and tx(l).lower().strip(' .') not in ESATTI]
    date = [l for l in testo if _data(tx(l))]
    nomi = [l for l in testo if l not in date and not any(c.isdigit() for c in tx(l))]
    ny = sorted(_y(l) for l in nomi)
    altezza = sorted(b - a for a, b in zip(ny, ny[1:]) if b - a > 5)
    passo = altezza[len(altezza) // 2] if altezza else 100      # distanza tipica tra due righe dell'indice
    tolleranza = min(max(40, passo * 0.6), 120)
    extra = {}
    for d in date:      # pezzi della stessa riga a destra della data ("atto n.o 9")
        coda = [t for t in testo if t is not d and t not in date and t not in nomi
                and _x(t) > _x(d) and abs(_y(t) - _y(d)) < tolleranza * 0.7]
        extra[d.pk] = ' '.join(tx(t) for t in sorted(coda, key=_x))
    usate, coppie = set(), []
    for n in sorted(nomi, key=_y):
        cand = [d for d in date if _x(d) > _x(n) and d.pk not in usate]
        d = min(cand, key=lambda d: abs(_y(d) - _y(n))) if cand else None
        if d is not None and abs(_y(d) - _y(n)) > tolleranza:
            d = None
        if d is not None:
            usate.add(d.pk)
        coppie.append((n, d))
    coppie += [(None, d) for d in date if d.pk not in usate]

    out = []
    for n, d in coppie:
        av = []
        nome = tx(n) if n else ''
        dt = ((tx(d) + ' ' + extra.get(d.pk, '')).strip()) if d else ''
        persona, coniuge = nome, ''
        if info['tipo'] == 'matrimonio':
            m = re.split(r'\s+con\s+', nome, maxsplit=1, flags=re.I)
            persona, coniuge = m[0], (m[1] if len(m) > 1 else '')
        padre = ''
        m = re.search(r'\bf(?:igli|ig\.|\.)\w*\s+(?:di|del|q\.?m\.?|fu)\s+(.+)$', persona, re.I)
        if m:
            padre, persona = m.group(1).strip(' -'), persona[:m.start()].strip()
        parti = persona.strip(' -').split()
        cparti = coniuge.strip(' -').split()
        g = ms = a = None
        if d and _data(dt):
            g, ms, a = _data(dt)
        fo = _num(r'fo[gl]\w*\.?\s*(\d+)', dt) if dt else None
        at = _num(r'att\w*\.?\s*[-–]?\s*(?:n\.?\s*[o°º]?\.?\s*)?(\d+)', dt) if dt else None
        iso = ''
        if g and ms and a:
            try:
                iso = D(a, ms, g).isoformat()
            except ValueError:
                av.append('data impossibile')
        if not n:
            av.append('data senza nome')
        if n and not d:
            av.append('nome senza data')
        if n and len(parti) == 1:
            av.append('solo cognome')
        if d and ms is None:
            av.append('mese non riconosciuto')
        if d and at is None:
            av.append('manca n. atto')
        if '[?]' in nome + dt or '[...]' in nome + dt:
            av.append('lettura incerta')
        trascr = sorted({testi[l.pk][1] for l in (n, d) if l is not None})
        out.append({
            'tipo': info['tipo'], 'fonte': 'indice', 'comune': info['comune'], 'anni_registro': info['anni'],
            'registro': part.document.name, 'pagina': part.order + 1,
            'cognome': parti[0] if parti else '', 'nomi': ' '.join(parti[1:]), 'padre': padre,
            'coniuge_cognome': cparti[0] if cparti else '', 'coniuge_nomi': ' '.join(cparti[1:]),
            'data_iso': iso, 'giorno': g or '', 'mese': NOME_MESE[ms] if ms else '', 'anno': a or '',
            'foglio': fo or '', 'atto': at or '', 'eta': '', 'nascita_stimata': '', 'professione': '', 'domicilio': '',
            'avvisi': '; '.join(av), 'testo_nome': nome, 'testo_data': dt, 'trascrizione': ', '.join(trascr),
            'id_righe': ' '.join(str(l.pk) for l in (n, d) if l is not None),
            'link': f'/document/{part.document_id}/part/{part.pk}/edit/',
            '_y': _y(n or d)})
    out.sort(key=lambda r: r.pop('_y'))
    return out


def righe_pagina(part):
    info = info_registro(part.document.name)
    if info['fonte'] != 'indice':
        from .battesimi import e_battesimi, righe_battesimi
        if e_battesimi(part.document.name):
            return info, righe_battesimi(part, testi_pagina(part))
        from .morti import e_morti, righe_morti
        if e_morti(part.document.name):
            # tutti gli atti: la lettura migliore di ogni pagina; le incertezze restano negli avvisi
            return info, righe_morti(part, testi_pagina(part))
        return info, []                     # altri atti: estrazione nella fase successiva
    return info, righe_indice(part, info, testi_pagina(part))


# ---------------------------------------------------------------- viste
def _csv(righe, nome, utente=None, selezione=''):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLONNE, delimiter=';', extrasaction='ignore')
    w.writeheader()
    w.writerows(righe)
    from .esportazioni import registra
    registra(utente, 'csv', selezione, nome, len(righe), len(buf.getvalue()))
    resp = HttpResponse('﻿' + buf.getvalue(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resp


@login_required
def pagina_json(request, part_pk):
    from core.models import DocumentPart
    try:
        part = DocumentPart.objects.select_related('document').get(pk=part_pk, document__in=_documenti(request.user))
    except DocumentPart.DoesNotExist:
        raise Http404
    info, righe = righe_pagina(part)
    return JsonResponse({'registro': part.document.name, 'documento': part.document_id, 'pagina': part.order + 1,
                         'tipo': info['tipo'], 'fonte': info['fonte'], 'colonne': COLONNE, 'righe': righe})


@login_required
def documento_csv(request, doc_pk):
    try:
        doc = _documenti(request.user).get(pk=doc_pk)
    except Exception:
        raise Http404
    righe = []
    for part in doc.parts.order_by('order').select_related('document'):
        righe += righe_pagina(part)[1]
    return _csv(righe, f'{doc.name}.csv', request.user, f'registro «{doc.name}»')


@login_required
def progetto_csv(request, proj_pk):
    docs = _documenti(request.user)
    if proj_pk:
        docs = docs.filter(project_id=proj_pk)
    righe = []
    for doc in docs.order_by('name'):
        if info_registro(doc.name)['fonte'] != 'indice':
            continue
        for part in doc.parts.order_by('order').select_related('document'):
            righe += righe_pagina(part)[1]
    righe.sort(key=lambda r: (r['cognome'].lower(), r['data_iso'] or '9999'))
    return _csv(righe, f'indice_unico_{proj_pk or "tutti"}.csv', request.user, f'indice unico · {"comune " + str(proj_pk) if proj_pk else "tutti i comuni"}')


@login_required
def elenco(request):
    docs = _documenti(request.user).select_related('project').order_by('name')
    progetti = {}
    for d in docs:
        if d.project_id:
            progetti[d.project_id] = d.project.name
    from .ui import tabella
    dati = []
    for d in docs:
        info = info_registro(d.name)
        dati.append({'registro': d.name, 'tipo': info['tipo'], 'fonte': info['fonte'],
                     'csv': 'CSV', 'csv_h': f'<a href="documento/{d.pk}.csv">CSV</a>'})
    tab = tabella([{'k': 'registro', 'n': 'Registro'}, {'k': 'tipo', 'n': 'Tipo'}, {'k': 'fonte', 'n': 'Fonte'},
                   {'k': 'csv', 'n': '', 'h': True}], dati)
    prog = ''.join(f'<li><a href="progetto/{k}.csv"><b>Indice unico: {html.escape(v)}</b></a></li>' for k, v in progetti.items())
    return HttpResponse('<!doctype html><meta charset=utf-8><title>Dati tabellari</title>' + STILE +
                        '<h1>Dati in formato tabellare</h1>'
                        '<p>Schema unico per tutti i registri (colonna <b>tipo</b>: nascita, morte, matrimonio, '
                        'pubblicazione, allegato; colonna <b>fonte</b>: indice o atto). Per ora sono estratti gli indici; '
                        'gli atti arriveranno con la fase di estrazione. CSV con separatore ; (si apre con Excel).</p>'
                        f'<ul>{prog}<li><a href="progetto/0.csv">Indice unico: tutti i progetti</a></li></ul>' +
                        tab +
                        '<p><a href="../">scambio con Oracolo</a> | <a href="/">eScriptorium</a></p>')
