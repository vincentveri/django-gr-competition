"""ZIP with the music of the running order, to be played offline."""
import logging
import os
import re
import unicodedata
import zipfile

from dropbox.exceptions import AuthError

from .dropbox_storage import DropboxNonAutorizzato
from .models import Esercizio, EsercizioSquadra

logger = logging.getLogger(__name__)


def musiche():
    """{(campo, atleta or squadra pk, attrezzo pk): audio file} for every exercise with music."""
    return {
        (campo, getattr(esercizio, f"{campo}_id"), esercizio.attrezzo_id): esercizio.audio
        for campo, modello in [("atleta", Esercizio), ("squadra", EsercizioSquadra)]
        for esercizio in modello.objects.exclude(audio="").exclude(audio=None)
    }


def musica_di(riga, file_audio):
    """The audio file of one row of the running order among `file_audio` (see musiche), or None."""
    campo = "atleta" if riga.atleta_id else "squadra"
    return file_audio.get((campo, getattr(riga, f"{campo}_id"), riga.attrezzo_id))


def _parte_nome(testo):
    """Upper case, with "_" in place of spaces and of anything not safe in a file name."""
    return re.sub(r"[\W_]+", "_", unicodedata.normalize("NFC", testo)).strip("_").upper()


def _nome_riga(numero, voce):
    """E.g. 001_CORPO_LIBERO_SOFIA_LONGO, without extension."""
    attrezzo = voce["riga"].attrezzo
    parti = [f"{numero:03}", attrezzo.nome if attrezzo else "", str(voce["partecipante"])]
    return "_".join(filter(None, map(_parte_nome, parti)))


class _Flusso:
    """Write-only file collecting the bytes of the ZIP until they are sent.

    Having no seek() nor tell(), it makes zipfile write the archive sequentially.
    """

    def __init__(self):
        self.dati = bytearray()

    def write(self, dati):
        self.dati += dati
        return len(dati)

    def flush(self):
        pass

    def svuota(self):
        dati = bytes(self.dati)
        self.dati.clear()
        return dati


def genera(voci):
    """Yield the ZIP of the music of `voci` (the rows of the running order, already sorted).

    Each file is numbered with the position of its row. Rows without music, or whose file cannot
    be read, are listed in MANCANTI.txt, so that nothing is missing unnoticed at the competition.
    One file at a time is kept in memory. Dropbox authorization errors are raised.
    """
    file_audio = musiche()
    mancanti = []
    flusso = _Flusso()
    # Audio is already compressed: level 0 only stores it. Plain ZIP_STORED is not used
    # because some programs cannot extract stored entries from a sequentially written ZIP.
    with zipfile.ZipFile(flusso, "w", zipfile.ZIP_DEFLATED, compresslevel=0) as archivio:
        for numero, voce in enumerate(voci, start=1):
            nome = _nome_riga(numero, voce)
            audio = musica_di(voce["riga"], file_audio)
            if not audio:
                mancanti.append(f"{nome}: musica non caricata")
                continue
            try:
                with audio.storage.open(audio.name, "rb") as sorgente:
                    contenuto = sorgente.read()
            except (DropboxNonAutorizzato, AuthError):
                raise
            except Exception:
                logger.exception("Musica non leggibile: %s", audio.name)
                mancanti.append(f"{nome}: errore durante il download del file")
                continue
            archivio.writestr(nome + os.path.splitext(audio.name)[1], contenuto)
            yield flusso.svuota()
        if mancanti:
            archivio.writestr("MANCANTI.txt", "\r\n".join(mancanti) + "\r\n")
    yield flusso.svuota()
