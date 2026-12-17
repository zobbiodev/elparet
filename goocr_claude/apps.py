"""elParet (fork goocr di eScriptorium): archivio indicizzato, scambio con Claude, pannello lavori,
interruttore GPU, campagne, addestramento, dati tabellari. Il codice di eScriptorium non viene modificato.
"""
from django.apps import AppConfig


class GoocrClaudeConfig(AppConfig):
    name = 'goocr_claude'
    verbose_name = 'elParet'

    def ready(self):
        from . import archivio_cache
        archivio_cache.collega()   # invalida la cache dell'Archivio a ogni modifica (anche dai worker)
        try:   # attività periodiche senza utente: fuori dal registro dei lavori di eScriptorium (prima: un errore a ogni giro)
            from django.conf import settings
            for nome in ('goocr_claude.autopilota', 'goocr_claude.cruscotto', 'goocr_claude.importa_antenati', 'goocr_claude.indice',
                         'goocr_claude.macchina', 'goocr_claude.orfani', 'goocr_claude.priorita', 'goocr_claude.progetti_cache',
                         'goocr_claude.sospesi', 'goocr_claude.oracolo_gemini'):
                if nome not in settings.REPORTING_TASKS_BLACKLIST:
                    settings.REPORTING_TASKS_BLACKLIST.append(nome)
        except Exception:
            pass
        from django.conf import settings
        # R6: autopilota ogni 10 minuti (no-op se spento, vedi autopilota.py)
        try:
            from escriptorium.celery import app as celery_app
            celery_app.conf.beat_schedule = dict(celery_app.conf.beat_schedule or {})
            # tick su low-priority (worker sempre libero): non restano in coda dietro alle segmentazioni; expires scarta i ritardatari
            celery_app.conf.beat_schedule['elparet-autopilota'] = {'task': 'goocr_claude.autopilota', 'schedule': 600.0, 'options': {'queue': 'low-priority', 'expires': 500}}
            celery_app.conf.beat_schedule['elparet-sospesi'] = {'task': 'goocr_claude.sospesi', 'schedule': 300.0, 'options': {'queue': 'low-priority', 'expires': 240}}
            celery_app.conf.beat_schedule['elparet-priorita'] = {'task': 'goocr_claude.priorita', 'schedule': 300.0, 'options': {'queue': 'low-priority', 'expires': 240}}
            celery_app.conf.beat_schedule['elparet-indice'] = {'task': 'goocr_claude.indice', 'schedule': 300.0, 'options': {'queue': 'low-priority', 'expires': 240}}
            celery_app.conf.beat_schedule['elparet-orfani'] = {'task': 'goocr_claude.orfani', 'schedule': 1800.0, 'options': {'queue': 'low-priority', 'expires': 1500}}
            celery_app.conf.beat_schedule['elparet-progetti'] = {'task': 'goocr_claude.progetti_cache', 'schedule': 60.0, 'options': {'queue': 'low-priority', 'expires': 50}}
            celery_app.conf.beat_schedule['elparet-cruscotto'] = {'task': 'goocr_claude.cruscotto', 'schedule': 120.0, 'options': {'queue': 'low-priority', 'expires': 100}}
            celery_app.conf.beat_schedule['elparet-importa-antenati'] = {'task': 'goocr_claude.importa_antenati', 'schedule': 120.0, 'options': {'queue': 'low-priority', 'expires': 100}}
            celery_app.conf.beat_schedule['elparet-macchina'] = {'task': 'goocr_claude.macchina', 'schedule': 30.0, 'options': {'queue': 'gpu', 'expires': 25}}
        except Exception:
            pass
        # un lavoro che inizia non è più in coda: si toglie la sua chiave di accodamento (accodamento.py)
        try:
            from celery.signals import task_prerun
            from .accodamento import libera

            def _inizia(sender=None, task=None, kwargs=None, **_):
                libera(getattr(task, 'name', ''), kwargs)
            task_prerun.connect(_inizia, weak=False, dispatch_uid='elparet-accodamento')
        except Exception:
            pass
        from django.urls import include, path
        from importlib import import_module

        import logging
        log = logging.getLogger(__name__)
        try:
            urls = import_module(settings.ROOT_URLCONF)
            if not getattr(urls, '_goocr_claude', False):
                from . import archivio, cruscotto, interesse, lotto, pagine, statistiche, trascritto
                urls.urlpatterns[0:0] = [
                    path('', pagine.archivio, name='elparet-home'),        # la home diventa l'archivio
                    path('archivio/dati.json', pagine.archivio_dati),
                    path('archivio/excel/immagini.json', pagine.excel_immagini),
                    path('archivio/aggiorna.json', pagine.archivio_aggiorna),
                    path('archivio/evento/<int:pk>.json', pagine.evento_dati),
                    path('archivio/riga/<int:line_pk>.png', pagine.riga_immagine),
                    path('archivio/evento/<int:pk>/', archivio.evento, name='elparet-evento'),
                    path('progetti/', lotto.progetti, name='elparet-progetti'),
                    path('progetti/dati.json', lotto.progetti_dati),
                    path('progetti/modifica.json', lotto.progetti_modifica),
                    path('progetti/unisci.json', lotto.progetti_unisci),
                    path('interesse/', interesse.interesse, name='elparet-interesse'),
                    path('interesse/dati.json', interesse.interesse_dati),
                    path('interesse/albero.json', interesse.interesse_albero),
                    path('interesse/ricalcola.json', interesse.interesse_ricalcola),
                    path('interesse/segna.json', interesse.interesse_segna),
                    path('interesse/campagna.json', interesse.interesse_campagna),
                    path('statistiche/', statistiche.statistiche, name='elparet-statistiche'),
                    path('statistiche/dati.json', statistiche.statistiche_dati),
                    path('statistiche/cognomi/', statistiche.pulizia_cognomi),
                    path('titoli/', __import__('goocr_claude.titoli', fromlist=['x']).pagina),
                    path('titoli.json', __import__('goocr_claude.titoli', fromlist=['x']).json_titoli),
                    path('scrittori/<int:pk>/', __import__('goocr_claude.scrittori_registro', fromlist=['x']).strisce_pagina),
                    path('scrittori/<int:pk>/strisce.png', __import__('goocr_claude.scrittori_registro', fromlist=['x']).strisce_png),
                    path('statistiche/cognomi.json', statistiche.pulizia_cognomi_json),
                    path('lotto/', lotto.lotto, name='elparet-lotto'),
                    path('lotto/carica.json', lotto.lotto_carica),
                    path('lotto/avvia.json', lotto.lotto_avvia),
                    path('lotto/stato.json', lotto.lotto_stato),
                    path('lotto/svuota.json', lotto.lotto_svuota),
                    path('documenti/', pagine.documenti, name='elparet-documenti'),
                    path('documenti/dati.json', pagine.documenti_dati),
                    path('documenti/trascrivi.json', pagine.documenti_trascrivi),
                    path('documenti/priorita.json', pagine.documenti_priorita),
                    path('documenti/<int:pk>/', pagine.pagine, name='elparet-pagine'),
                    path('documenti/<int:pk>/dati.json', pagine.pagine_dati),
                    path('documenti/<int:pk>/strisce.json', pagine.strisce_documento),
                    path('documenti/<int:pk>/trascritto.docx', lambda r, pk: trascritto.scarica(r, pagine._doc(r, pk))),
                    path('documenti/<int:pk>/pagina/<int:part_pk>/striscia.json', pagine.striscia_pagina),
                    path('documenti/<int:pk>/pagina/<int:part_pk>/ritaglia/', pagine.ritaglia),
                    path('documenti/<int:pk>/pagina/<int:part_pk>/ritaglia/dati.json', pagine.ritaglia_dati),
                    path('anteprima/<int:part_pk>.jpg', pagine.anteprima),
                    path('lavori/', cruscotto.pagina, name='elparet-lavori'),      # cruscotto dai dati in cache (cruscotto.py)
                    path('lavori/vecchia/', pagine.lavori, name='elparet-lavori-vecchia'),
                    path('flusso/', pagine.flusso, name='elparet-flusso'),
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
            from core.models import Project

            def nuovo_comune(sender, instance, created, **kw):
                if created:
                    from django.db import transaction
                    from .lotto import condividi_comune_nuovo
                    transaction.on_commit(lambda: condividi_comune_nuovo(instance.pk))
            post_save.connect(nuovo_comune, sender=Project, weak=False, dispatch_uid='elparet_comune_condiviso')
        except Exception:
            log.exception('elParet: impossibile collegare la condivisione dei comuni nuovi')
        try:
            from . import ritagli
            ritagli.collega_segnali()
        except Exception:
            log.exception('elParet: impossibile collegare la pulizia dopo la segmentazione')
        try:                                 # comando che ogni worker risponde (processi e thread, per il grafico in Lavori)
            from . import concorrenza  # noqa: F401
        except Exception:
            log.exception('goocr: comando di misura dei worker non registrato')
        try:
            from . import gpu
            gpu.collega_segnali()
        except Exception:
            log.exception('goocr: impossibile collegare l\'interruttore GPU')
        try:
            from . import fasi_segmentazione
            fasi_segmentazione.collega_segnali()
        except Exception:
            log.exception('goocr: impossibile misurare le sottofasi della segmentazione')
