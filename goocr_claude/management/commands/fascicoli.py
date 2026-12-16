"""Ricostruisce i fascicoli di matrimonio dai registri di allegati. manage.py fascicoli [--tutti] [--documento 48]
Da rifare con --tutti quando entrano nuovi atti di matrimonio o pubblicazioni: danno i nomi delle coppie."""
from core.models import Document
from django.core.management.base import BaseCommand

from goocr_claude.fascicoli import registri_da_rifare, ricostruisci


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, p):
        p.add_argument('--tutti', action='store_true')
        p.add_argument('--documento', type=int)

    def handle(self, *a, **o):
        from goocr_claude.models import Evento
        if o['documento']:
            pk = [o['documento']]
        elif o['tutti']:
            pk = list(Evento.objects.filter(tipo='Allegato').values_list('fonte__documento', flat=True).distinct().order_by())
        else:
            pk = registri_da_rifare()
        tot = [0, 0, 0]
        for d in Document.objects.filter(pk__in=pk).order_by('pk'):
            r = ricostruisci(d)
            tot = [x + y for x, y in zip(tot, r)]
        self.stdout.write(f'{len(pk)} registri: {tot[0]} fascicoli, {tot[1]} carte nei fascicoli, {tot[2]} fuori')
