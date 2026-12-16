"""How many medals (individuali) and cups (squadre) are needed for the podiums.

There is one podium for each combination of categoria and livello. Participants are taken from
the running order, and an athlete or squadra performing with several apparatus counts once.
"""
from .ordine_gara import TIPI, chiave_categoria, elenco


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
    """The podiums of one tipo, with the awards of each and the totals per place."""
    campo = TIPI[tipo][2]
    righe = (
        elenco(tipo)
        .order_by()
        .values_list(
            f"{campo}_id",
            f"{campo}__categoria_id", f"{campo}__categoria__nome",
            f"{campo}__livello_id", f"{campo}__livello__nome",
        )
        .distinct()
    )
    gruppi = {}
    for _, categoria_id, categoria, livello_id, livello in righe:
        chiave = (categoria_id, categoria, livello_id, livello)
        gruppi[chiave] = gruppi.get(chiave, 0) + 1

    def ordinamento(chiave):
        categoria_id, categoria, livello_id, livello = chiave
        per_categoria = (
            chiave_categoria(TIPI[tipo][0].categoria.field.related_model(pk=categoria_id, nome=categoria))
            if categoria_id else (2, 0, "", 0)
        )
        return (per_categoria, livello_id is None, (livello or "").casefold(), livello_id or 0)

    podi = [
        {
            "categoria": chiave[1],
            "livello": chiave[3],
            "partecipanti": gruppi[chiave],
            "premi": premi_per_podio(gruppi[chiave], extra),
        }
        for chiave in sorted(gruppi, key=ordinamento)
    ]
    totali = [sum(p["premi"][posto] for p in podi) for posto in range(3)]
    return {
        "podi": podi,
        "partecipanti": sum(gruppi.values()),
        "totali": totali,
        "totale": sum(totali),
    }
