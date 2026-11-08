from django.urls import path

from . import views

urlpatterns = [
    path('', views.elenco, name='goocr-claude-elenco'),
    path('<int:doc_pk>/', views.documento, name='goocr-claude-documento'),
    path('<int:doc_pk>/pacchetto/', views.pacchetto, name='goocr-claude-pacchetto'),
]
