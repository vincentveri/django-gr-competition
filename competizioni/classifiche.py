"""Rankings by totale.

There is one ranking for each combination of livello, categoria and attrezzo, with individuals and
squadre kept apart. Only the rows of the running order with a totale are ranked.
"""
from anagrafiche.models import Attrezzo
from anagrafiche.ordine_gara import chiave_attrezzo, chiave_categoria

from .models import Punteggio


def _chiave_livello(livello):
    return (1, "", 0) if livello is None else (0, livello.nome.casefold(), livello.pk)


def _ordina_categoria(categoria):
    return (1, ()) if categoria is None else (0, chiave_categoria(categoria))


def _voci(punteggi):
    """The entries of one ranking, best first. Equal totals share the position (1, 1, 3, ...)."""
    voci = []
    for punteggio, partecipante in sorted(punteggi, key=lambda p: (-p[0].totale, str(p[1]).casefold())):
        pari = voci and voci[-1]["punteggio"].totale == punteggio.totale
        posizione = voci[-1]["posizione"] if pari else len(voci) + 1
        voci.append({"posizione": posizione, "punteggio": punteggio, "partecipante": partecipante})
    return voci


def classifiche():
    """[{livello, categorie: [{categoria, classifiche: [{tipo, attrezzo, voci}]}]}], all sorted."""
    punteggi = Punteggio.objects.filter(totale__isnull=False).select_related(
        "ordine_gara__attrezzo",
        "ordine_gara__atleta__societa", "ordine_gara__atleta__categoria", "ordine_gara__atleta__livello",
        "ordine_gara__squadra__societa", "ordine_gara__squadra__categoria", "ordine_gara__squadra__livello",
    )

    gruppi = {}
    for punteggio in punteggi:
        riga = punteggio.ordine_gara
        partecipante = riga.atleta or riga.squadra
        tipo = Attrezzo.TIPO_ATLETA if riga.atleta_id else Attrezzo.TIPO_SQUADRA
        categorie = gruppi.setdefault(partecipante.livello, {})
        podi = categorie.setdefault(partecipante.categoria, {})
        podi.setdefault((tipo, riga.attrezzo), []).append((punteggio, partecipante))

    def ordina_podio(chiave):
        tipo, attrezzo = chiave
        return (tipo, chiave_attrezzo(attrezzo), attrezzo.pk if attrezzo else 0)

    return [
        {
            "livello": livello,
            "categorie": [
                {
                    "categoria": categoria,
                    "classifiche": [
                        {"tipo": tipo, "attrezzo": attrezzo, "voci": _voci(gruppi[livello][categoria][tipo, attrezzo])}
                        for tipo, attrezzo in sorted(gruppi[livello][categoria], key=ordina_podio)
                    ],
                }
                for categoria in sorted(gruppi[livello], key=_ordina_categoria)
            ],
        }
        for livello in sorted(gruppi, key=_chiave_livello)
    ]
