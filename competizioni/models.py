from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from anagrafiche.models import OrdineGara


def _voto(nome, massimo=None):
    """An optional score with two decimals, from 0 up to `massimo`."""
    validatori = [MinValueValidator(0)]
    if massimo is not None:
        validatori.append(MaxValueValidator(massimo))
    return models.DecimalField(nome, max_digits=5, decimal_places=2, blank=True, null=True, validators=validatori)


class Punteggio(models.Model):
    """The score of one row of the running order."""

    class Meta:
        verbose_name = "Punteggio"
        verbose_name_plural = "Punteggi"

    ordine_gara = models.OneToOneField(OrdineGara, on_delete=models.CASCADE, related_name="punteggio")
    esecuzione = _voto("Esecuzione", 10)
    difficolta = _voto("Difficoltà")
    artistico = _voto("Artistico", 10)
    penalita = _voto("Penalità")
    # Always derived from the other values, see calcola_totale().
    totale = models.DecimalField(max_digits=6, decimal_places=2, blank=True, null=True, editable=False)

    def calcola_totale(self):
        """difficolta + (10 - artistico) + (10 - esecuzione) - penalita.

        None until difficolta, artistico and esecuzione are all entered, so that a blank row does
        not look like a score of 20. A missing penalita counts as 0.
        """
        if None in (self.difficolta, self.artistico, self.esecuzione):
            return None
        totale = self.difficolta + (10 - self.artistico) + (10 - self.esecuzione) - (self.penalita or Decimal(0))
        return totale.quantize(Decimal("0.01"))

    def save(self, *args, **kwargs):
        self.totale = self.calcola_totale()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ordine_gara} - {self.totale if self.totale is not None else 'incompleto'}"
