"""goocr: estensioni (scambio con Claude, pannello lavori, interruttore GPU).

Aggiunge la pagina /goocr/claude/ :
- "Scarica pacchetto": uno zip con i ritagli delle righe numerati, da allegare in chat;
- "Importa risposta": si incolla il JSON restituito da Claude e il testo finisce
  nella trascrizione "Claude" del documento.
"""
from django.apps import AppConfig


class GoocrClaudeConfig(AppConfig):
    name = 'goocr_claude'
    verbose_name = 'goocr - scambio con Claude'

    def ready(self):
        from django.conf import settings
        from django.urls import include, path
        from importlib import import_module

        import logging
        log = logging.getLogger(__name__)
        try:
            urls = import_module(settings.ROOT_URLCONF)
            if not getattr(urls, '_goocr_claude', False):
                urls.urlpatterns.insert(0, path('goocr/claude/', include('goocr_claude.urls')))
                urls._goocr_claude = True
        except Exception:
            log.exception('goocr: impossibile registrare le pagine /goocr/claude/')
        try:
            from . import gpu
            gpu.collega_segnali()
        except Exception:
            log.exception('goocr: impossibile collegare l\'interruttore GPU')
