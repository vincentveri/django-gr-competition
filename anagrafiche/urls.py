from django.contrib.auth import views as auth_views
from django.urls import path

from . import views
from .forms import AccessoForm

urlpatterns = [
    path('', views.home, name='home'),
    path('accedi/', auth_views.LoginView.as_view(
        template_name='anagrafiche/accedi.html',
        authentication_form=AccessoForm,
        redirect_authenticated_user=True,
    ), name='login'),
    path('esci/', auth_views.LogoutView.as_view(), name='logout'),
    path('registrazione/', views.registrazione, name='registrazione'),
    path('societa/', views.lista_societa, name='lista_societa'),
    path('societa/nuova/', views.crea_societa, name='crea_societa'),
    path('atleti/', views.lista_atleti, name='lista_atleti'),
    path('atleti/report/', views.report_atleti, name='report_atleti'),
    path('atleti/multiplo/', views.crea_atleti_multipli, name='crea_atleti_multipli'),
    path('atleti/<int:pk>/', views.dettaglio_atleta, name='dettaglio_atleta'),
    path('atleti/nuovo/', views.crea_atleta, name='crea_atleta'),
    path('squadre/', views.lista_squadre, name='lista_squadre'),
    path('squadre/report/', views.report_squadre, name='report_squadre'),
    path('squadre/nuova/', views.crea_squadra, name='crea_squadra'),
    path('squadre/<int:pk>/', views.dettaglio_squadra, name='dettaglio_squadra'),
    path('ordine-gara/', views.genera_ordine_gara, name='genera_ordine_gara'),
    path('ordine-gara/pedana/', views.pedana_ordine_gara, name='pedana_ordine_gara'),
    path('ordine-gara/elimina-tutto/', views.svuota_ordine_gara, name='svuota_ordine_gara'),
    path('ordine-gara/righe/<int:pk>/attrezzo/', views.attrezzo_ordine_gara, name='attrezzo_ordine_gara'),
    path('ordine-gara/righe/<int:pk>/audio/', views.audio_ordine_gara, name='audio_ordine_gara'),
    path('ordine-gara/righe/<int:pk>/elimina/', views.elimina_ordine_gara, name='elimina_ordine_gara'),
    path('ordine-gara/elenco/', views.elenco_ordine_gara, name='elenco_ordine_gara'),
    path('ordine-gara/elenco/pdf/', views.pdf_ordine_gara, name='pdf_ordine_gara'),
    path('ordine-gara/elenco/zip/', views.zip_ordine_gara, name='zip_ordine_gara'),
    path('ordine-gara/<str:tipo>/', views.modifica_ordine_gara, name='ordine_gara'),
    path('ordine-gara/<str:tipo>/orari/', views.orari_ordine_gara, name='orari_ordine_gara'),
    path('ordine-gara/<str:tipo>/orari/azzera/', views.azzera_orari_ordine_gara, name='azzera_orari_ordine_gara'),
    path('ordine-gara/<str:tipo>/aggiungi/', views.aggiungi_ordine_gara, name='aggiungi_ordine_gara'),
    path('ordine-gara/<str:tipo>/riordina/', views.riordina_ordine_gara, name='riordina_ordine_gara'),
    path('premiazioni/', views.report_premiazioni, name='report_premiazioni'),
    path('impostazioni/dropbox/', views.autorizza_dropbox, name='autorizza_dropbox'),
    path('attrezzi/', views.lista_attrezzi, name='lista_attrezzi'),
    path('attrezzi/nuovo/', views.crea_attrezzo, name='crea_attrezzo'),
]
