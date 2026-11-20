import json, re, datetime
from django.db import transaction
from core.models import Document
from goocr_claude.models import Fonte, Evento, Persona, Relazione
G = json.load(open('/usr/src/app/media/giuseppe.json'))
doc = Document.objects.get(pk=293)
base = Fonte.objects.filter(documento=doc).exclude(archivio='').first()
def pulisci(s): return re.sub(r'\s+', ' ', (s or '').replace('?', '')).strip()
def dubbio(s): return '?' in (s or '')
def persona(ev, cognome, nomi, ruolo, ordine, sesso=''):
    if not (cognome or nomi): return
    p = Persona.objects.create(evento=ev, cognome=cognome, nomi=nomi, sesso=sesso)
    Relazione.objects.create(evento=ev, persona=p, ruolo=ruolo, ordine=ordine)
with transaction.atomic():
    f = Fonte.objects.create(documento=doc, parte=None, archivio=base.archivio if base else '', fondo=base.fondo if base else '',
        comune=base.comune if base else 'Sale Marasino', tipo_registro=base.tipo_registro if base else '', anni='1738-1766',
        registro=doc.name + ' (indice di Autore A)', tipo_documento='Nati', forma='Indice', periodo=base.periodo if base else '',
        tipo_pagina='Indice', link=f'/document/{doc.pk}/')
    n = 0
    for i, r in enumerate(G, 1):
        nome, cogn, data_t, padre, madre, nonno = (r + [''] * 6)[:6]
        m = re.match(r'^\s*(\d{1,2})/(\d{1,2})/(\d{4})', data_t or '')
        try: d = datetime.date(int(m[3]), int(m[2]), int(m[1])) if m else None
        except ValueError: d = None
        avv = [f'{k} incerto' for k, v in (('nome', nome), ('cognome', cogn), ('padre', padre), ('madre', madre), ('nonno paterno', nonno)) if dubbio(v)]
        if not d: avv.append('data non leggibile')
        ev = Evento.objects.create(fonte=f, chiave=f'giuseppe:{doc.pk}:{i}', tipo='Nascita', origine='Indice', data=d, data_testo=data_t[:300],
            anno=d.year if d else None, avvisi=('Indice di Autore A: ' + ', '.join(avv))[:500] if avv else 'Indice di Autore A',
            corretto_a_mano=True, autore='Autore A')
        c = pulisci(cogn)
        persona(ev, c, pulisci(nome), 'Neonato', 1)
        persona(ev, c, pulisci(padre), 'Padre', 1, 'M')
        persona(ev, '', pulisci(madre), 'Madre', 1, 'F')
        persona(ev, c, pulisci(nonno), 'Nonno paterno', 1, 'M')
        n += 1
print('IMPORTATI', n, 'fonte', f.pk, 'dubbi', Evento.objects.filter(fonte=f, avvisi__contains='incerto').count(), 'senza data', Evento.objects.filter(fonte=f, data=None).count())
