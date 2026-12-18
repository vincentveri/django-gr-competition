from django.contrib import admin

from .models import Punteggio


@admin.register(Punteggio)
class PunteggioAdmin(admin.ModelAdmin):
    list_display = ("ordine_gara", "esecuzione", "difficolta", "artistico", "penalita", "totale")
    list_select_related = ("ordine_gara__atleta", "ordine_gara__squadra", "ordine_gara__attrezzo")
    readonly_fields = ("totale",)
