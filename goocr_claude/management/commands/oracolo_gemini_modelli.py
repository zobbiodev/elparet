"""Elenca i modelli Gemini raggiungibili dal progetto e dalla regione configurati, e prova quelli scelti (conteggio dei token, gratuito).
Uso: python manage.py oracolo_gemini_modelli [--regione global] [--prova gemini-x.y-flash ...]"""
from django.core.management.base import BaseCommand

from goocr_claude.oracolo_gemini import config


class Command(BaseCommand):
    help = 'Modelli Gemini disponibili su Vertex AI per l\'Oracolo temporaneo'

    def add_arguments(self, parser):
        parser.add_argument('--regione', default='')
        parser.add_argument('--prova', nargs='*', default=None)

    def handle(self, *args, **o):
        from google import genai
        regione = o['regione'] or config.regione()
        c = genai.Client(vertexai=True, project=config.progetto(), location=regione)
        self.stdout.write(f'progetto {config.progetto()} · regione {regione}')
        nomi = []
        try:
            for m in c.models.list(config={'query_base': True, 'page_size': 200}):
                nome = (m.name or '').rsplit('/', 1)[-1]
                if 'gemini' in nome:
                    nomi.append(nome)
            self.stdout.write('modelli Gemini elencati: ' + (', '.join(sorted(nomi)) or 'nessuno'))
        except Exception as e:
            self.stdout.write(f'elenco non disponibile ({type(e).__name__}: {str(e)[:200]})')
        prova = o['prova'] if o['prova'] is not None else [x for x in (config.modello('flash'), config.modello('pro')) if x]
        for nome in prova:
            try:
                n = c.models.count_tokens(model=nome, contents='prova').total_tokens
                self.stdout.write(f'OK   {nome}: raggiungibile in {regione} ({n} token di prova)')
            except Exception as e:
                self.stdout.write(f'NO   {nome}: {type(e).__name__} {str(e)[:200]}')
