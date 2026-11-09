"""elParet (fork goocr di eScriptorium): archivio indicizzato, scambio con Claude, pannello lavori,
interruttore GPU, campagne, addestramento, dati tabellari. Il codice di eScriptorium non viene modificato.
"""
from django.apps import AppConfig


class GoocrClaudeConfig(AppConfig):
    name = 'goocr_claude'
    verbose_name = 'elParet'

    def ready(self):
        from django.conf import settings
        from django.urls import include, path
        from importlib import import_module

        import logging
        log = logging.getLogger(__name__)
        try:
            urls = import_module(settings.ROOT_URLCONF)
            if not getattr(urls, '_goocr_claude', False):
                from . import archivio, pagine
                urls.urlpatterns[0:0] = [
                    path('', pagine.archivio, name='elparet-home'),        # la home diventa l'archivio
                    path('archivio/dati.json', pagine.archivio_dati),
                    path('archivio/aggiorna.json', pagine.archivio_aggiorna),
                    path('archivio/evento/<int:pk>.json', pagine.evento_dati),
                    path('archivio/evento/<int:pk>/', archivio.evento, name='elparet-evento'),
                    path('documenti/', pagine.documenti, name='elparet-documenti'),
                    path('documenti/dati.json', pagine.documenti_dati),
                    path('documenti/<int:pk>/', pagine.pagine, name='elparet-pagine'),
                    path('documenti/<int:pk>/dati.json', pagine.pagine_dati),
                    path('anteprima/<int:part_pk>.jpg', pagine.anteprima),
                    path('lavori/', pagine.lavori, name='elparet-lavori'),
                    path('archivio/excel/', archivio.excel, name='elparet-excel'),
                    path('goocr/claude/', include('goocr_claude.urls')),
                ]
                urls._goocr_claude = True
        except Exception:
            log.exception('goocr: impossibile registrare le pagine /goocr/claude/')
        try:
            from django.db.models.signals import post_save
            from core.models import Document

            def nuovo_documento(sender, instance, created, **kw):
                if created:
                    try:
                        from .categorie import etichetta
                        etichetta(instance)
                    except Exception:
                        log.exception('elParet: etichette non assegnate')
            post_save.connect(nuovo_documento, sender=Document, weak=False, dispatch_uid='elparet_etichette')
        except Exception:
            log.exception('elParet: impossibile collegare le etichette automatiche')
        try:
            from . import gpu
            gpu.collega_segnali()
        except Exception:
            log.exception('goocr: impossibile collegare l\'interruttore GPU')
