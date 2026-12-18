from django.urls import path

from . import views

urlpatterns = [
    path("punteggi/", views.punteggi, name="punteggi"),
    path("punteggi/<int:pk>/", views.salva_punteggio, name="salva_punteggio"),
]
