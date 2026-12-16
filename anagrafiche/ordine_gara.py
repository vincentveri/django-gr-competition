"""Generation of the running order (OrdineGara).

Athletes (or squadre) are grouped by categoria. Within a categoria:
- each one's apparatus are sorted by ORDINE_ATTREZZI: the first is performed in rotation 1,
  the second in rotation 2, and so on;
- rotation 1 is sorted by apparatus, following ORDINE_ATTREZZI;
- the following rotations keep the order of rotation 1, skipping who has no further apparatus.

Athletes with no apparatus are listed with an empty one, unless they belong to a squadra:
those only compete with their team and are left out.
"""
from django.db import transaction
from django.db.models import Prefetch

from .models import Atleta, Attrezzo, Esercizio, EsercizioSquadra, OrdineGara, Squadra


ORDINE_ATTREZZI = ["corpo libero", "cerchio", "nastro", "palla", "clavette"]

# tipo -> (participant model, exercise model, OrdineGara field, sort fields)
TIPI = {
    Attrezzo.TIPO_ATLETA: (Atleta, Esercizio, "atleta", ("cognome", "nome", "pk")),
    Attrezzo.TIPO_SQUADRA: (Squadra, EsercizioSquadra, "squadra", ("nome", "pk")),
}


def chiave_attrezzo(attrezzo):
    """Sort key: the apparatus in ORDINE_ATTREZZI first, then any other by name, then no apparatus."""
    if attrezzo is None:
        return (2, 0, "")
    nome = " ".join(attrezzo.nome.split()).casefold()
    if nome in ORDINE_ATTREZZI:
        return (0, ORDINE_ATTREZZI.index(nome), "")
    return (1, 0, nome)


def calcola(tipo, categorie, livelli):
    """Return the unsaved OrdineGara rows for the given categorie and livelli."""
    modello, modello_esercizio, campo, ordinamento = TIPI[tipo]
    partecipanti = (
        modello.objects.filter(categoria__in=categorie, livello__in=livelli)
        .select_related("categoria")
        .prefetch_related(Prefetch(
            "esercizi",
            queryset=modello_esercizio.objects
            .filter(attrezzo__tipo=tipo, attrezzo__is_active=True)
            .select_related("attrezzo"),
        ))
        .order_by(*ordinamento)
    )

    if tipo == Attrezzo.TIPO_ATLETA:
        partecipanti = partecipanti.prefetch_related("squadre")

    gruppi = {}
    for partecipante in partecipanti:
        attrezzi = sorted((e.attrezzo for e in partecipante.esercizi.all()), key=chiave_attrezzo)
        if not attrezzi and tipo == Attrezzo.TIPO_ATLETA and partecipante.squadre.all():
            continue
        # Anyone else with no exercise still gets a row, so they are not silently left out.
        gruppi.setdefault(partecipante.categoria, []).append((partecipante, attrezzi or [None]))

    righe = []
    for categoria in sorted(gruppi, key=lambda c: (c.nome.casefold(), c.pk)):
        # Stable sort: with the same first apparatus, the queryset order (by name) is kept.
        gruppo = sorted(gruppi[categoria], key=lambda voce: chiave_attrezzo(voce[1][0]))
        for indice in range(max(len(attrezzi) for _, attrezzi in gruppo)):
            for partecipante, attrezzi in gruppo:
                if indice < len(attrezzi):
                    righe.append(OrdineGara(
                        ordine=len(righe) + 1,
                        rotazione=indice + 1,
                        attrezzo=attrezzi[indice],
                        **{campo: partecipante},
                    ))
    return righe


def elenco(tipo):
    """The saved running order of athletes or of squadre."""
    campo = TIPI[tipo][2]
    return OrdineGara.objects.filter(**{f"{campo}__isnull": False})


@transaction.atomic
def sostituisci(tipo, righe):
    """Replace the saved running order of the given tipo (the other tipo is untouched)."""
    elenco(tipo).delete()
    OrdineGara.objects.bulk_create(righe)


@transaction.atomic
def cambia_attrezzo(riga, attrezzo):
    """Set the apparatus of a row.

    If the same athlete/squadra already has that apparatus in another row, the two rows swap
    their apparatus. Returns the rows that changed.
    """
    campo = "atleta" if riga.atleta_id else "squadra"
    altra = (
        OrdineGara.objects.select_for_update()
        .filter(attrezzo=attrezzo, **{f"{campo}_id": getattr(riga, f"{campo}_id")})
        .exclude(pk=riga.pk)
        .first()
    )
    precedente = riga.attrezzo_id
    if altra:
        # Free the value first: the unique constraint is checked at every statement.
        OrdineGara.objects.filter(pk=riga.pk).update(attrezzo=None)
        altra.attrezzo_id = precedente
        altra.save(update_fields=["attrezzo"])
    riga.attrezzo = attrezzo
    riga.save(update_fields=["attrezzo"])
    return [riga, altra] if altra else [riga]
