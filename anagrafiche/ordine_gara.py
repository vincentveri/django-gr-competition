"""Generation of the running order (OrdineGara).

Athletes (or squadre) are grouped by categoria, youngest categoria first (ORDINE_CATEGORIE).
Within a categoria:
- each one's apparatus are sorted by ORDINE_ATTREZZI: the first is performed in rotation 1,
  the second in rotation 2, and so on;
- rotation 1 is sorted by apparatus, following ORDINE_ATTREZZI; athletes with the same apparatus
  are sorted youngest first, then by name;
- the following rotations keep the order of rotation 1, skipping who has no further apparatus.

Athletes with no apparatus are listed with an empty one, unless they belong to a squadra:
those only compete with their team and are left out.
"""
import re
from datetime import time

from django.db import transaction
from django.db.models import F, Prefetch, Q

from .models import Atleta, Attrezzo, Esercizio, EsercizioSquadra, OrarioGara, OrdineGara, Squadra


ORDINE_ATTREZZI = ["corpo libero", "cerchio", "nastro", "palla", "clavette"]

# From the youngest to the oldest (birth years in the comments).
ORDINE_CATEGORIE = [
    "esordienti",  # 2021-2019
    "allieve 1",   # 2018-2017
    "allieve 2",   # 2016
    "allieve 3",   # 2015
    "allieve 4",   # 2014
    "allieve 5",   # 2013
    "junior 1",    # 2012
    "junior 2",    # 2011
    "senior 1",    # 2010
    "senior 2",    # 2009 and earlier
]

# tipo -> (participant model, exercise model, OrdineGara field, sort fields)
TIPI = {
    Attrezzo.TIPO_ATLETA: (Atleta, Esercizio, "atleta", (F("anno_nascita").desc(nulls_last=True), "cognome", "nome", "pk")),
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


def chiave_categoria(categoria):
    """Sort key: the categorie in ORDINE_CATEGORIE first, then any other by name."""
    # Ignore case, extra spaces and a trailing "(years)", e.g. "Allieve 1 (2018-2017)".
    nome = " ".join(re.sub(r"\(.*?\)", "", categoria.nome).split()).casefold()
    if nome in ORDINE_CATEGORIE:
        return (0, ORDINE_CATEGORIE.index(nome), "", categoria.pk)
    return (1, 0, nome, categoria.pk)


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
    for categoria in sorted(gruppi, key=chiave_categoria):
        # Stable sort: with the same first apparatus, the queryset order is kept.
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


def _secondi(testo):
    ore, minuti, secondi = map(int, testo.split(":"))
    return ore * 3600 + minuti * 60 + secondi


def _orario_pedana(orario):
    """One hour before the given hh:mm:ss orario (wrapping before midnight), or None without one."""
    if not orario:
        return None
    totale = (_secondi(orario) - 3600) % 86400
    return time(totale // 3600, totale // 60 % 60, totale % 60)


@transaction.atomic
def calcola_orari_pedana():
    """Save the orario_pedana of every row of both lists. Returns how many rows got a time."""
    righe = list(OrdineGara.objects.exclude(orario="").select_for_update())
    for riga in righe:
        riga.orario_pedana = _orario_pedana(riga.orario)
    OrdineGara.objects.bulk_update(righe, ["orario_pedana"])
    return len(righe)


@transaction.atomic
def ricalcola_orari(tipo):
    """Set the orario of every row from its position and the saved OrarioGara ranges.

    Each range covers the rows from `riga_inizio` to `stop`: the first gets `inizio`, the next
    `inizio` + `durata`, and so on. Ranges are applied oldest first, so a newer one wins where
    they overlap. Rows outside every range are left empty.
    To be called whenever rows are added, removed or reordered. Does nothing until a range has
    been entered. Once the orario_pedana of the list has been calculated, it is kept in sync.
    Returns {row pk: orario}.
    """
    intervalli = list(OrarioGara.objects.filter(tipo=tipo).order_by("pk"))
    righe = list(elenco(tipo).select_for_update())
    if intervalli:
        con_pedana = any(riga.orario_pedana is not None for riga in righe)
        for riga in righe:
            riga.orario = ""
        for intervallo in intervalli:
            inizio, durata = _secondi(intervallo.inizio), _secondi(intervallo.durata)
            prima = intervallo.riga_inizio or 1
            for indice, riga in enumerate(righe[prima - 1:intervallo.stop]):
                totale = (inizio + indice * durata) % 86400  # wraps after midnight
                riga.orario = f"{totale // 3600:02}:{totale // 60 % 60:02}:{totale % 60:02}"
        if con_pedana:
            for riga in righe:
                riga.orario_pedana = _orario_pedana(riga.orario)
        OrdineGara.objects.bulk_update(righe, ["orario", "orario_pedana"])
    return {riga.pk: riga.orario for riga in righe}


@transaction.atomic
def aggiungi_orari(tipo, inizio, durata, riga_inizio=None, stop=None):
    """Add a range of times to one list, keeping the times of the rows outside of it."""
    # Older ranges lying entirely inside the new one can no longer affect any row.
    coperti = OrarioGara.objects.filter(tipo=tipo)
    if (riga_inizio or 1) > 1:
        coperti = coperti.filter(riga_inizio__gte=riga_inizio)
    if stop:
        coperti = coperti.filter(stop__lte=stop)
    coperti.delete()
    OrarioGara.objects.create(tipo=tipo, inizio=inizio, durata=durata, riga_inizio=riga_inizio, stop=stop)
    ricalcola_orari(tipo)


@transaction.atomic
def azzera_orari(tipo):
    """Remove start time, duration and stop counter of one list, and the times of its rows."""
    OrarioGara.objects.filter(tipo=tipo).delete()
    elenco(tipo).update(orario="", orario_pedana=None)


def sovrascritte(tipo, categorie, livelli, righe):
    """The saved rows that generating `righe` for these categorie and livelli would overwrite.

    They are the rows of the same categoria and livello, plus any row of an athlete or squadra
    that is being generated again (e.g. listed earlier, before their categoria was changed).
    """
    campo = TIPI[tipo][2]
    return elenco(tipo).filter(
        Q(**{f"{campo}__categoria__in": categorie, f"{campo}__livello__in": livelli})
        | Q(**{f"{campo}_id__in": {getattr(r, f"{campo}_id") for r in righe}})
    )


@transaction.atomic
def salva(tipo, categorie, livelli, righe):
    """Add `righe` to the saved running order of the given tipo.

    If nothing is overwritten they go after the existing rows. Otherwise the overwritten rows
    are removed and the new ones take the place of the first of them. All other rows keep
    their relative order.
    """
    esistenti = list(elenco(tipo).select_for_update())
    da_togliere = set(sovrascritte(tipo, categorie, livelli, righe).values_list("pk", flat=True))
    punto = next((i for i, r in enumerate(esistenti) if r.pk in da_togliere), len(esistenti))
    restano = [r for r in esistenti if r.pk not in da_togliere]

    OrdineGara.objects.filter(pk__in=da_togliere).delete()
    finale = restano[:punto] + list(righe) + restano[punto:]
    for posizione, riga in enumerate(finale, start=1):
        riga.ordine = posizione
    OrdineGara.objects.bulk_update(restano, ["ordine"])
    OrdineGara.objects.bulk_create(righe)
    ricalcola_orari(tipo)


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
