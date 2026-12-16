import os
import uuid

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models


class Attrezzo(models.Model):

    class Meta:
        verbose_name = "Attrezzo"
        verbose_name_plural = "Attrezzi"

    TIPO_ATLETA = "atleta"
    TIPO_SQUADRA = "squadra"
    TIPO_CHOICES = [(TIPO_ATLETA, "Atleta"), (TIPO_SQUADRA, "Squadra")]

    nome = models.CharField(max_length=100)
    # Which kind of exercise the apparatus is shown for.
    tipo = models.CharField(max_length=10, choices=TIPO_CHOICES, default=TIPO_ATLETA)
    # Inactive apparatus are no longer offered when choosing an apparatus.
    is_active = models.BooleanField("Attivo", default=True)

    def __str__(self):
        return self.nome
    

class Categoria(models.Model):

    class Meta:
        verbose_name = "Categoria"
        verbose_name_plural = "Categorie"

    nome = models.CharField(max_length=100)

    def __str__(self):
        return self.nome


class Fascia(models.Model):

    class Meta:
        verbose_name = "Fascia"
        verbose_name_plural = "Fasce"

    nome = models.CharField(max_length=100)

    def __str__(self):
        return self.nome


class Livello(models.Model):

    class Meta:
        verbose_name = "Livello"
        verbose_name_plural = "Livelli"

    nome = models.CharField(max_length=100)

    def __str__(self):
        return self.nome


class Societa(models.Model):

    class Meta:
        verbose_name = "Società"
        verbose_name_plural = "Società"

    nome = models.CharField(max_length=100)
    codice_fiscale = models.CharField(max_length=100, unique=True)

    indirizzo = models.CharField(max_length=200, blank=True, null=True)
    numero_civico = models.CharField(max_length=10, blank=True, null=True)
    citta = models.CharField(max_length=100, blank=True, null=True)
    cap = models.CharField(max_length=10, blank=True, null=True)

    telefono = models.CharField(max_length=20, blank=True, null=True)
    email = models.EmailField()

    partita_iva = models.CharField(max_length=100, blank=True, null=True)

    def __str__(self):
        return self.nome
    

class Profilo(models.Model):
    """Links each user account to exactly one società."""

    class Meta:
        verbose_name = "Profilo"
        verbose_name_plural = "Profili"

    utente = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profilo")
    societa = models.ForeignKey(Societa, on_delete=models.PROTECT, related_name="profili")

    def __str__(self):
        return f"{self.utente} - {self.societa}"


class Atleta(models.Model):

    class Meta:
        verbose_name = "Atleta"
        verbose_name_plural = "Atleti"

    nome = models.CharField(max_length=100)
    cognome = models.CharField(max_length=100)

    anno_nascita = models.IntegerField(blank=True, null=True)

    email = models.EmailField(blank=True, null=True)

    societa = models.ForeignKey(Societa, on_delete=models.SET_NULL, blank=True, null=True)
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, blank=True, null=True)
    fascia = models.ForeignKey(Fascia, on_delete=models.SET_NULL, blank=True, null=True)
    livello = models.ForeignKey(Livello, on_delete=models.SET_NULL, blank=True, null=True)

    def __str__(self):
        return f"{self.nome} {self.cognome}"
    

class Squadra(models.Model):

    class Meta:
        verbose_name = "Squadra"
        verbose_name_plural = "Squadre"

    nome = models.CharField(max_length=100)
    anno = models.IntegerField(blank=True, null=True)

    societa = models.ForeignKey(Societa, on_delete=models.SET_NULL, blank=True, null=True)
    categoria = models.ForeignKey(Categoria, on_delete=models.SET_NULL, blank=True, null=True)
    fascia = models.ForeignKey(Fascia, on_delete=models.SET_NULL, blank=True, null=True)
    livello = models.ForeignKey(Livello, on_delete=models.SET_NULL, blank=True, null=True)

    atleti = models.ManyToManyField(Atleta, blank=True, related_name="squadre")

    def __str__(self):
        return self.nome


class Competizione(models.Model):

    class Meta:
        verbose_name = "Competizione"
        verbose_name_plural = "Competizioni"

    nome = models.CharField(max_length=100)
    data_inizio = models.DateField(blank=True, null=True)
    data_fine = models.DateField(blank=True, null=True)
    descrizione = models.TextField(blank=True, null=True)

    indirizzo = models.CharField(max_length=200, blank=True, null=True)
    numero_civico = models.CharField(max_length=10, blank=True, null=True)
    citta = models.CharField(max_length=100, blank=True, null=True)
    cap = models.CharField(max_length=10, blank=True, null=True)

    data_inizio_iscrizioni = models.DateField(blank=True, null=True)
    data_fine_iscrizioni = models.DateField(blank=True, null=True)
    
    data_termine_pagamento = models.DateField(blank=True, null=True)

    def __str__(self):
        return self.nome


def _nome_audio_univoco(filename):
    """Random name keeping the (lower-cased) extension, so uploads never collide on disk."""
    estensione = os.path.splitext(filename)[1].lower()
    return f"{uuid.uuid4().hex}{estensione}"


def percorso_audio_squadra(instance, filename):
    """Store uploads as esercizi/squadre/<squadra_id>/<unique name>."""
    return os.path.join("esercizi", "squadre", str(instance.squadra_id), _nome_audio_univoco(filename))


def percorso_audio(instance, filename):
    """Store uploads as esercizi/audio/<atleta_id>/<unique name>."""
    return os.path.join("esercizi", "audio", str(instance.atleta_id), _nome_audio_univoco(filename))


class AudioConNomeOriginale(models.Model):
    """Keeps the name of the uploaded file, since the stored file gets a generated unique name."""

    nome_originale_audio = models.CharField(max_length=255, blank=True, editable=False)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self.audio:
            self.nome_originale_audio = ""
        elif not self.audio._committed:  # a new file is being uploaded
            self.nome_originale_audio = os.path.basename(self.audio.name)[-255:]
        super().save(*args, **kwargs)

    @property
    def nome_file_audio(self):
        if not self.audio:
            return ""
        return self.nome_originale_audio or os.path.basename(self.audio.name)


class Esercizio(AudioConNomeOriginale):
    """Exercise: the combination of an athlete and an apparatus, with its music."""

    class Meta:
        verbose_name = "Esercizio"
        verbose_name_plural = "Esercizi"
        constraints = [
            models.UniqueConstraint(fields=["atleta", "attrezzo"], name="esercizio_unico_atleta_attrezzo"),
        ]

    atleta = models.ForeignKey(Atleta, on_delete=models.CASCADE, related_name="esercizi")
    attrezzo = models.ForeignKey(Attrezzo, on_delete=models.CASCADE, related_name="esercizi")

    # The file lives in MEDIA_ROOT; the database stores its relative path (including the filename).
    audio = models.FileField(
        upload_to=percorso_audio,
        blank=True,
        null=True,
        validators=[FileExtensionValidator(["mp3", "wav", "m4a", "ogg"])],
    )

    def __str__(self):
        return f"{self.atleta} - {self.attrezzo}"


class EsercizioSquadra(AudioConNomeOriginale):
    """Squad exercise: the combination of a squadra and an apparatus, with its music."""

    class Meta:
        verbose_name = "Esercizio di squadra"
        verbose_name_plural = "Esercizi di squadra"
        constraints = [
            models.UniqueConstraint(fields=["squadra", "attrezzo"], name="esercizio_squadra_unico"),
        ]

    squadra = models.ForeignKey(Squadra, on_delete=models.CASCADE, related_name="esercizi")
    attrezzo = models.ForeignKey(Attrezzo, on_delete=models.CASCADE, related_name="esercizi_squadra")

    audio = models.FileField(
        upload_to=percorso_audio_squadra,
        blank=True,
        null=True,
        validators=[FileExtensionValidator(["mp3", "wav", "m4a", "ogg"])],
    )

    def __str__(self):
        return f"{self.squadra} - {self.attrezzo}"


class OrdineGara(models.Model):
    """Entry of the public running order: which athlete or squadra performs with which apparatus, and when."""

    class Meta:
        verbose_name = "Ordine di gara"
        verbose_name_plural = "Ordini di gara"
        ordering = ["ordine", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["atleta", "attrezzo"], name="ordine_gara_unico_atleta_attrezzo"),
            models.UniqueConstraint(fields=["squadra", "attrezzo"], name="ordine_gara_unico_squadra_attrezzo"),
            models.CheckConstraint(
                condition=(
                    models.Q(atleta__isnull=False, squadra__isnull=True)
                    | models.Q(atleta__isnull=True, squadra__isnull=False)
                ),
                name="ordine_gara_atleta_o_squadra",
            ),
        ]

    ordine = models.PositiveIntegerField(db_index=True)
    # Time of the performance as hh:mm:ss, computed from the OrarioGara of the list.
    orario = models.CharField(max_length=8, blank=True, default="")
    # Time the athlete or squadra must be at the location: one hour before orario.
    orario_pedana = models.TimeField("Orario pedana prova", blank=True, null=True, default=None)
    rotazione = models.PositiveSmallIntegerField(default=1)
    # Exactly one of atleta / squadra is set.
    atleta = models.ForeignKey(Atleta, on_delete=models.CASCADE, blank=True, null=True, related_name="ordini_gara")
    squadra = models.ForeignKey(Squadra, on_delete=models.CASCADE, blank=True, null=True, related_name="ordini_gara")
    # Empty when the athlete or squadra has no exercise defined yet.
    attrezzo = models.ForeignKey(Attrezzo, on_delete=models.CASCADE, blank=True, null=True, related_name="ordini_gara")

    def __str__(self):
        return f"{self.ordine}. {self.atleta or self.squadra} - {self.attrezzo or 'senza attrezzo'}"


class OrarioGara(models.Model):
    """Start time and duration for a range of rows of the running order of one tipo.

    A list can have several ranges; where they overlap, the most recent one wins.
    """

    class Meta:
        verbose_name = "Orario di gara"
        verbose_name_plural = "Orari di gara"
        ordering = ["pk"]

    tipo = models.CharField(max_length=10, choices=Attrezzo.TIPO_CHOICES)
    inizio = models.CharField(max_length=8)
    durata = models.CharField(max_length=8)
    # Only the rows from `riga_inizio` to `stop` (1-based, inclusive) get a time;
    # empty means from the first row and up to the last one.
    riga_inizio = models.PositiveIntegerField(blank=True, null=True)
    stop = models.PositiveIntegerField(blank=True, null=True)

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.inizio} + {self.durata}"


class DropboxToken(models.Model):
    """The Dropbox credentials of the application (a single row)."""

    PK = 1

    class Meta:
        verbose_name = "Token Dropbox"
        verbose_name_plural = "Token Dropbox"

    access_token = models.TextField()
    refresh_token = models.TextField(blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return "Token Dropbox"
