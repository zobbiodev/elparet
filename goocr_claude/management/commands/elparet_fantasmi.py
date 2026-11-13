from django.core.management.base import BaseCommand

from goocr_claude.vivi import interrompi


class Command(BaseCommand):
    help = ("Elenca i lavori elParet 'in corso' che nessun worker esegue (fantasmi). "
            "Con --applica li segna come annullati.")

    def add_arguments(self, parser):
        parser.add_argument('--applica', action='store_true',
                            help='scrive nel database (predefinito: solo elenco)')

    def handle(self, *args, applica=False, **opzioni):
        try:
            elenco = interrompi(applica=applica)
        except RuntimeError as e:
            self.stderr.write(str(e))
            return
        for pk, metodo, partito in elenco:
            quando = partito.strftime('%Y-%m-%d %H:%M') if partito else '-'
            self.stdout.write(f'{pk}\t{metodo}\tpartito {quando}')
        self.stdout.write(f"{'annullati' if applica else 'da annullare (usa --applica)'}: {len(elenco)}")
