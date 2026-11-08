from django.urls import path

from . import gpu, stato, views

urlpatterns = [
    path('', views.elenco, name='goocr-claude-elenco'),
    path('gpu.json', gpu.gpu, name='goocr-gpu'),
    path('stato.json', stato.stato, name='goocr-stato'),
    path('stato/<int:pk>.json', stato.registro, name='goocr-stato-registro'),
    path('<int:doc_pk>/', views.documento, name='goocr-claude-documento'),
    path('<int:doc_pk>/pacchetto/', views.pacchetto, name='goocr-claude-pacchetto'),
]
