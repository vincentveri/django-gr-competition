"""How many medals (individuali) and cups (squadre) are needed for the podiums.

There is one podium for each combination of categoria, livello and attrezzo. Participants are
taken from the running order: an athlete or squadra performing with several apparatus takes part
in one podium per apparatus.
"""
from django.db.models import Exists, OuterRef

from .ordine_gara import TIPI, chiave_attrezzo, chiave_categoria, elenco


def premi_per_podio(partecipanti, extra):
    """Awards for 1st, 2nd and 3rd place of one podium.

    One award per place, as long as there is a participant for it. `extra` holds the additional
    awards per place for equal scores; they are added from 1st place down, and the total never
    exceeds the number of participants.
    """
    premi = [1 if partecipanti > posto else 0 for posto in range(3)]
    disponibili = partecipanti - sum(premi)
    for posto, richiesti in enumerate(extra):
        aggiunti = min(richiesti, disponibili)
        premi[posto] += aggiunti
        disponibili -= aggiunti
    return premi


def riepilogo(tipo, extra):
    """The podiums of one tipo, with the awards of each and the totals per place.

    Only rows of the running order whose apparatus is active and still associated with the
    athlete or squadra (they have an exercise with it) are counted.
    """
    _, modello_esercizio, campo, _ = TIPI[tipo]
    associato = modello_esercizio.objects.filter(**{
        f"{campo}_id": OuterRef(f"{campo}_id"),
        "attrezzo_id": OuterRef("attrezzo_id"),
    })
    righe = (
        elenco(tipo)
        .filter(Exists(associato), attrezzo__is_active=True, attrezzo__tipo=tipo)
        .select_related(f"{campo}__categoria", f"{campo}__livello", "attrezzo")
    )

    gruppi = {}
    for riga in righe:
        partecipante = getattr(riga, campo)
        chiave = (partecipante.categoria, partecipante.livello, riga.attrezzo)
        gruppi.setdefault(chiave, set()).add(partecipante.pk)

    def ordinamento(chiave):
        categoria, livello, attrezzo = chiave
        return (
            categoria is None, chiave_categoria(categoria) if categoria else (),
            livello is None, (livello.nome.casefold(), livello.pk) if livello else (),
            chiave_attrezzo(attrezzo), attrezzo.pk,
        )

    podi = [
        {
            "categoria": chiave[0],
            "livello": chiave[1],
            "attrezzo": chiave[2],
            "partecipanti": len(gruppi[chiave]),
            "premi": premi_per_podio(len(gruppi[chiave]), extra),
        }
        for chiave in sorted(gruppi, key=ordinamento)
    ]
    totali = [sum(p["premi"][posto] for p in podi) for posto in range(3)]
    return {
        "podi": podi,
        # Distinct: who performs with several apparatus is in several podiums.
        "partecipanti": len(set().union(*gruppi.values())),
        "totali": totali,
        "totale": sum(totali),
    }
