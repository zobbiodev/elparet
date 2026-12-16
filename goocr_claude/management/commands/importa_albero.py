"""python manage.py importa_albero <file.ged>            primo import del GEDCOM di MyHeritage (una volta sola)
python manage.py importa_albero <file.ged> --confronta  differenze con l'albero di elParet (non scrive niente)
python manage.py importa_albero <file.ged> --applica [--solo 1234567,@F12345@]
    applica un GEDCOM nuovo secondo la direzione della verità (impostazioni.json, 'verita'): con 'myheritage' tutto tranne
    le voci cambiate in elParet; con 'elparet' solo le voci elencate in --solo"""
import os

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Importa il GEDCOM di MyHeritage nell\'albero di elParet (una volta sola), o lo confronta'

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--confronta', action='store_true')
        parser.add_argument('--applica', action='store_true')
        parser.add_argument('--solo', default='')

    def handle(self, file, confronta=False, applica=False, solo='', **kw):
        from goocr_claude import albero_gedcom, allinea_mh
        testo = open(file, encoding='utf-8-sig', errors='replace').read()
        if applica or confronta:                           # resta per l'elenco «da allineare»
            allinea_mh.registra(testo, os.path.getmtime(file), os.path.basename(file))
        if applica:
            voci = {x.strip() for x in solo.split(',') if x.strip()} or None
            albero_gedcom.applica(testo, voci, log=lambda x: self.stdout.write(str(x)))
        elif confronta:
            r = albero_gedcom.confronta(testo)
            self.stdout.write(f'{r["riepilogo"]} → {r["file"]}')
        else:
            self.stdout.write(str(albero_gedcom.importa(testo, log=self.stdout.write)))
