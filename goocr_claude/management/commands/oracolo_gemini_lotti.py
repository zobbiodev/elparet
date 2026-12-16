"""Oracolo Gemini in modalità batch (metà prezzo).
Uso:
  python manage.py oracolo_gemini_lotti lettura  --documenti 1 2 3 [--salta-fatte] [--prova N]
  python manage.py oracolo_gemini_lotti estratti --documenti 1 2 3 [--salta-fatte] [--prova N]
  python manage.py oracolo_gemini_lotti stato
  python manage.py oracolo_gemini_lotti elabora [--nome NOME]      (tutti i lotti finiti e non ancora elaborati)
  python manage.py oracolo_gemini_lotti catena --documenti ... | --cerca Iseo Zone   (lettura → estrazione → archivio, un lotto per comune)
  python manage.py oracolo_gemini_lotti attendi [--ogni 300]        (stato ogni N secondi, elabora quando finiscono)"""
import os
import time

from django.core.management.base import BaseCommand

from goocr_claude.oracolo_gemini import lotti
from goocr_claude.oracolo_gemini.funzioni import CARTELLA


class Command(BaseCommand):
    help = 'Lotti batch dell\'Oracolo Gemini'

    def add_arguments(self, parser):
        parser.add_argument('azione', choices=['lettura', 'estratti', 'stato', 'elabora', 'attendi', 'catena'])
        parser.add_argument('--documenti', nargs='*', type=int, default=[])
        parser.add_argument('--cerca', nargs='*', default=[], help='documenti il cui nome contiene una di queste parole (es. Iseo Zone)')
        parser.add_argument('--profilo', default='flash')
        parser.add_argument('--salta-fatte', action='store_true')
        parser.add_argument('--prova', type=int, default=0, help='solo le prime N pagine (per provare)')
        parser.add_argument('--nome', default='')
        parser.add_argument('--ogni', type=int, default=300)
        parser.add_argument('--segui', nargs='*', default=[], help='catena: resta in ascolto e manda anche i documenti nuovi con queste parole nel nome (es. indice)')

    def handle(self, *args, **o):
        scrivi = lambda m: self.stdout.write(m)
        a = o['azione']
        if o['cerca']:
            from django.db.models import Q
            from core.models import Document
            q = Q()
            for parola in o['cerca']:
                q |= Q(name__icontains=parola)
            o['documenti'] = list(o['documenti']) + list(Document.objects.filter(q).values_list('pk', flat=True))
            scrivi(f"{len(o['documenti'])} documenti scelti")
        if a in ('lettura', 'estratti'):
            from core.models import DocumentPart
            parti = list(DocumentPart.objects.filter(document_id__in=o['documenti']).select_related('document')
                         .order_by('document_id', 'order'))
            if o['salta_fatte']:
                pref = 'libera' if a == 'lettura' else 'estratti'
                parti = [p for p in parti if not os.path.exists(os.path.join(CARTELLA, f'{pref}_{p.pk}_{o["profilo"]}.json'))]
            if o['prova']:
                parti = parti[:o['prova']]
            scrivi(f'{len(parti)} pagine da inviare')
            lotti.invia(a, parti, o['profilo'], nome=o['nome'] or None, log_=scrivi)
        elif a == 'catena':
            lotti.catena(o['documenti'], o['profilo'], ogni=o['ogni'], log_=lambda m: (scrivi(m), self.stdout.flush()), segui=o['segui'])
        elif a == 'stato':
            for v in lotti.aggiorna_stati():
                scrivi(f"{v['nome']}: {v['funzione']} {len(v['pagine'])} pagine · {v['stato']}"
                       + (f" · elaborato: {v.get('fatte')} fatte, {len(v.get('mancanti', []))} mancanti, {v.get('costo_eur')} €"
                          if v['elaborato'] else ''))
        elif a == 'elabora':
            for v in lotti.aggiorna_stati():
                if not v['elaborato'] and (not o['nome'] or v['nome'] == o['nome']) and \
                        ('SUCCEEDED' in v['stato'] or 'PARTIALLY' in v['stato']):
                    lotti.elabora(v['nome'], log_=scrivi)
        elif a == 'attendi':
            while True:
                aperti = 0
                for v in lotti.aggiorna_stati():
                    if v['elaborato']:
                        continue
                    if 'SUCCEEDED' in v['stato'] or 'PARTIALLY' in v['stato']:
                        lotti.elabora(v['nome'], log_=scrivi)
                    elif any(k in v['stato'] for k in ('FAILED', 'CANCELLED', 'EXPIRED')):
                        scrivi(f"{v['nome']}: {v['stato']}")
                    else:
                        aperti += 1
                scrivi(f'{time.strftime("%H:%M:%S")} lotti aperti: {aperti}')
                if not aperti:
                    return
                time.sleep(o['ogni'])
