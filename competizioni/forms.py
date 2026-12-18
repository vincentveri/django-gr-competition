from django import forms

from .models import Punteggio


class PunteggioForm(forms.ModelForm):
    class Meta:
        model = Punteggio
        fields = ["esecuzione", "difficolta", "artistico", "penalita"]
