"""python manage.py importa_quaderno <esportazione.json>: porta in elParet il quaderno esportato dall'artefatto.
Si può ripetere (per esempio quando arriva una collezione nuova): aggiunge e aggiorna, non tocca le voci cambiate in elParet."""
import json

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Importa il quaderno di ricerca esportato dall\'artefatto'

    def add_arguments(self, parser):
        parser.add_argument('file')

    def handle(self, file, **kw):
        from goocr_claude import quaderno
        quaderno.importa(json.load(open(file, encoding='utf-8-sig')), log=lambda x: self.stdout.write(str(x)))
