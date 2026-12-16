from django.contrib import admin

from .models import Attrezzo, Categoria, Livello, Societa
from .models import Atleta, Competizione, Esercizio, Fascia, OrdineGara, Profilo, Squadra, EsercizioSquadra
    

admin.site.register(Attrezzo)
admin.site.register(Categoria)
admin.site.register(Livello)
admin.site.register(Societa)
admin.site.register(Atleta)
admin.site.register(Competizione)
admin.site.register(Fascia)
admin.site.register(Esercizio)
admin.site.register(Profilo)
admin.site.register(Squadra)
admin.site.register(EsercizioSquadra)


@admin.register(OrdineGara)
class OrdineGaraAdmin(admin.ModelAdmin):
    list_display = ("ordine", "orario", "orario_pedana", "atleta", "squadra", "rotazione", "attrezzo")
    list_display_links = ("atleta", "squadra")
    list_editable = ("ordine",)
    list_filter = ("attrezzo",)
    list_select_related = ("atleta", "squadra", "attrezzo")
    search_fields = ("atleta__nome", "atleta__cognome", "squadra__nome")
