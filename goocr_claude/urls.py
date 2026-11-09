from django.urls import path

from . import addestra, campagna, gpu, stato, views

urlpatterns = [
    path('', views.elenco, name='goocr-claude-elenco'),
    path('gpu.json', gpu.gpu, name='goocr-gpu'),
    path('stato.json', stato.stato, name='goocr-stato'),
    path('stato/<int:pk>.json', stato.registro, name='goocr-stato-registro'),
    path('addestra/', addestra.addestra, name='goocr-addestra'),
    path('campagna/', campagna.campagne, name='goocr-campagne'),
    path('campagna/<str:cid>/', campagna.campagna, name='goocr-campagna'),
    path('campagna/<str:cid>/lotto/<int:n>/', campagna.lotto, name='goocr-campagna-lotto'),
    path('<int:doc_pk>/', views.documento, name='goocr-claude-documento'),
    path('<int:doc_pk>/pacchetto/', views.pacchetto, name='goocr-claude-pacchetto'),
]
