from django.urls import path

from . import addestra, campagna, cruscotto, fase, lavora_browser, prova_onnx, tempi as tempi_fasi, caricamento, editor, genealogia, gpu, lavori_comuni, revisioni, riavvio, segmentazioni, storico, stato, tabella, views, vocabolario, verifica, attivita

def views_macchina(request):
    from django.core.cache import cache
    from django.http import JsonResponse
    return JsonResponse(cache.get('elparet:macchina') or {})


urlpatterns = [
    path('', views.elenco, name='goocr-claude-elenco'),
    path('gpu.json', gpu.gpu, name='goocr-gpu'),
    path('macchina.json', views_macchina, name='goocr-macchina'),
    path('cruscotto.json', cruscotto.cruscotto_json, name='goocr-cruscotto'),
    path('fase/<str:chiave>/', fase.pagina, name='goocr-fase'),
    path('fase/<str:chiave>/registri.json', fase.registri_json, name='goocr-fase-registri'),
    path('fase/<str:chiave>/righe.json', fase.righe_json, name='goocr-fase-righe'),
    path('fase/<str:chiave>/azione.json', fase.azione_json, name='goocr-fase-azione'),
    path('tempi.json', tempi_fasi.tempi, name='goocr-tempi'),
    path('segmentazioni.json', segmentazioni.segmentazioni, name='goocr-segmentazioni'),
    path('prova/', prova_onnx.pagina, name='goocr-prova'),
    path('prova/modello.onnx', prova_onnx.modello, name='goocr-prova-modello'),
    path('prova-riga/', prova_onnx.pagina_riga, name='goocr-prova-riga'),
    path('lavora/', lavora_browser.pagina, name='goocr-lavora'),
    path('lavora/prossimo.json', lavora_browser.prossimo, name='goocr-lavora-prossimo'),
    path('lavora/modello.onnx', lavora_browser.modello, name='goocr-lavora-modello'),
    path('lavora/<int:pk>/righe.bin', lavora_browser.righe_bin, name='goocr-lavora-righe'),
    path('lavora/<int:pk>/risultato.json', lavora_browser.risultato, name='goocr-lavora-risultato'),
    path('prova-pagina/', prova_onnx.pagina_pagina, name='goocr-prova-pagina'),
    path('prova-pagina/dati.json', prova_onnx.dati_pagina, name='goocr-prova-pagina-dati'),
    path('prova-pagina/righe.bin', prova_onnx.binario_pagina, name='goocr-prova-pagina-bin'),
    path('prova-riga/modello.onnx', prova_onnx.modello_riga, name='goocr-prova-riga-modello'),
    path('lavori/comuni.json', lavori_comuni.comuni_dati, name='goocr-lavori-comuni'),
    path('impostazioni/', revisioni.impostazioni, name='goocr-impostazioni'),
    path('vocabolario/', vocabolario.vocabolario, name='goocr-vocabolario'),
    path('vocabolario.json', vocabolario.dati, name='goocr-vocabolario-dati'),
    path('pagina/<int:part_pk>/', editor.pagina, name='goocr-pagina'),
    path('pagina/<int:part_pk>/immagine.jpg', editor.pagina_immagine, name='goocr-pagina-immagine'),
    path('albero/', genealogia.genealogia, name='goocr-albero'),
    path('albero/svg-pan-zoom.js', genealogia.libreria, name='goocr-albero-libreria'),
    path('riavvio/', riavvio.riavvio, name='goocr-riavvio'),
    path('storico/', storico.api, name='goocr-storico-api'),
    path('upload/', caricamento.upload, name='goocr-upload'),
    path('antenati/', caricamento.antenati, name='goocr-antenati'),
    path('stato.json', stato.stato, name='goocr-stato'),
    path('stato/<int:pk>.json', stato.registro, name='goocr-stato-registro'),
    path('tabella/', tabella.elenco, name='goocr-tabella'),
    path('tabella/pagina/<int:part_pk>.json', tabella.pagina_json),
    path('tabella/documento/<int:doc_pk>.csv', tabella.documento_csv),
    path('tabella/progetto/<int:proj_pk>.csv', tabella.progetto_csv),
    path('addestra/', addestra.addestra, name='goocr-addestra'),
    path('verifica/', verifica.verifica, name='goocr-verifica'),
    path('verifica/dati.json', verifica.dati, name='goocr-verifica-dati'),
    path('verifica/evento/<int:pk>.json', verifica.evento_dati, name='goocr-verifica-evento'),
    path('attivita/<str:chiave>/', attivita.attivita, name='goocr-attivita'),
    path('campagna/', campagna.campagne, name='goocr-campagne'),
    path('campagna/nuova/', campagna.campagna_nuova, name='goocr-campagna-nuova'),
    path('campagna/<str:cid>/', campagna.campagna, name='goocr-campagna'),
    path('campagna/<str:cid>/lotto/<int:n>/', campagna.lotto, name='goocr-campagna-lotto'),
    path('<int:doc_pk>/', views.documento, name='goocr-claude-documento'),
    path('<int:doc_pk>/pacchetto/', views.pacchetto, name='goocr-claude-pacchetto'),
]
