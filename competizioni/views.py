import json

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils.formats import localize
from django.views.decorators.http import require_POST

from anagrafiche import ordine_gara
from anagrafiche.models import OrdineGara

from .classifiche import classifiche
from .forms import PunteggioForm
from .models import Punteggio


@login_required
def punteggi(request):
    """Superusers enter the scores, with the rows in the same order as the public running order."""
    if not request.user.is_superuser:
        raise PermissionDenied
    righe = ordine_gara.per_orario().select_related(
        "punteggio", "attrezzo",
        "atleta__societa", "atleta__categoria", "atleta__livello",
        "squadra__societa", "squadra__categoria", "squadra__livello",
    )
    voci = [
        {
            "riga": riga,
            "partecipante": riga.atleta or riga.squadra,
            # An unsaved empty one for the rows not scored yet.
            "punteggio": getattr(riga, "punteggio", None) or Punteggio(),
        }
        for riga in righe
    ]
    return render(request, "competizioni/punteggi.html", {"voci": voci})


@login_required
def lista_classifiche(request):
    """Superusers see the rankings, one tab for each livello."""
    if not request.user.is_superuser:
        raise PermissionDenied
    return render(request, "competizioni/classifiche.html", {"livelli": classifiche()})


@require_POST
@login_required
def salva_punteggio(request, pk):
    """Save the four values of one row and return its totale."""
    if not request.user.is_superuser:
        raise PermissionDenied
    try:
        dati = json.loads(request.body)
        # Both "7,5" and "7.5" are accepted.
        valori = {
            campo: str(dati[campo]).strip().replace(",", ".")
            for campo in PunteggioForm.Meta.fields
        }
    except (ValueError, TypeError, KeyError):
        return JsonResponse({"errore": "Richiesta non valida."}, status=400)

    with transaction.atomic():
        # The lock on the row prevents two requests from creating its Punteggio at the same time.
        riga = get_object_or_404(OrdineGara.objects.select_for_update(), pk=pk)
        punteggio = Punteggio.objects.filter(ordine_gara=riga).first() or Punteggio(ordine_gara=riga)
        form = PunteggioForm(valori, instance=punteggio)
        if not form.is_valid():
            errori = {campo: " ".join(messaggi) for campo, messaggi in form.errors.items()}
            return JsonResponse({"errori": errori}, status=400)
        punteggio = form.save()

    totale = "" if punteggio.totale is None else str(localize(punteggio.totale))
    return JsonResponse({"totale": totale})
