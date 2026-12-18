from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.core.validators import MaxValueValidator
from django.db.models import Q
from django.forms import BaseInlineFormSet, BaseModelFormSet, inlineformset_factory, modelformset_factory

from .models import Atleta, Attrezzo, Categoria, Esercizio, EsercizioSquadra, Livello, Societa, Squadra
from .ordine_gara import TIPI, calcola, elenco, sovrascritte


EMPTY_LABEL = "-- Seleziona"


class SocietaForm(forms.ModelForm):
    class Meta:
        model = Societa
        fields = [
            "nome",
            "codice_fiscale",
            "partita_iva",
            "indirizzo",
            "numero_civico",
            "citta",
            "cap",
            "telefono",
            "email",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "input"

        self.fields['numero_civico'].label = "N.Civico"


class AtletaForm(forms.ModelForm):
    class Meta:
        model = Atleta
        fields = [
            "nome",
            "cognome",
            "anno_nascita",
            "societa",
            "categoria",
            "livello",
        ]
        labels = {
            "anno_nascita": "Anno di nascita",
            "societa": "Società",
        }

    def __init__(self, *args, societa=None, **kwargs):
        # When a società is given, the athlete always belongs to it and the field is not offered.
        super().__init__(*args, **kwargs)
        if societa is not None:
            del self.fields["societa"]
            self.instance.societa = societa
        for field in self.fields.values():
            field.widget.attrs["class"] = "input"

        for nome in ("societa", "categoria", "livello"):
            if nome in self.fields:
                self.fields[nome].empty_label = EMPTY_LABEL


def attrezzi_scelta(tipo, esercizio=None):
    """Active apparatus of the given type; an exercise keeps showing its own, even if since deactivated."""
    attivi = Q(is_active=True)
    if esercizio is not None and esercizio.attrezzo_id:
        attivi |= Q(pk=esercizio.attrezzo_id)
    return Attrezzo.objects.filter(attivi, tipo=tipo)


class EsercizioForm(forms.ModelForm):
    class Meta:
        model = Esercizio
        fields = ("attrezzo", "audio")
        labels = {"attrezzo": "Attrezzo", "audio": "File audio"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["attrezzo"].widget.attrs["class"] = "input"
        self.fields["attrezzo"].empty_label = EMPTY_LABEL
        self.fields["attrezzo"].queryset = attrezzi_scelta(Attrezzo.TIPO_ATLETA, self.instance)
        self.fields["audio"].widget.attrs.update({
            "class": "input",
            "accept": ".mp3,.wav,.m4a,.ogg,audio/*",
        })

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("attrezzo") and not cleaned.get("audio"):
            self.add_error("audio", "Il file audio è obbligatorio per l'attrezzo selezionato.")
        return cleaned


class BaseEsercizioFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        visti = set()
        for form in self.forms:
            if not hasattr(form, "cleaned_data") or form.cleaned_data.get("DELETE"):
                continue
            attrezzo = form.cleaned_data.get("attrezzo")
            if attrezzo is None:
                continue
            if attrezzo.pk in visti:
                raise forms.ValidationError(
                    f"L'attrezzo “{attrezzo}” è stato selezionato più volte: ogni attrezzo può essere definito una sola volta."
                )
            visti.add(attrezzo.pk)

        if any(form.errors for form in self.forms):
            return
        if not visti:
            raise forms.ValidationError("Devi caricare almeno un esercizio (attrezzo con file audio).")


def esercizio_formset_class(extra):
    return inlineformset_factory(
        Atleta,
        Esercizio,
        form=EsercizioForm,
        formset=BaseEsercizioFormSet,
        extra=extra,
        can_delete=True,
    )


class AttrezzoForm(forms.ModelForm):
    class Meta:
        model = Attrezzo
        fields = ["nome", "tipo", "is_active"]
        labels = {"tipo": "Mostrato per", "is_active": "Attivo"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for nome, field in self.fields.items():
            if nome != "is_active":
                field.widget.attrs["class"] = "input"


class BaseAtletaFormSet(BaseModelFormSet):
    def clean(self):
        super().clean()
        if any(form.errors for form in self.forms):
            return
        if not any(form.has_changed() for form in self.forms):
            raise forms.ValidationError("Inserisci almeno un atleta.")


AtletaFormSet = modelformset_factory(
    Atleta,
    form=AtletaForm,
    formset=BaseAtletaFormSet,
    extra=5,
)


class AccessoForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "input"
        self.fields["username"].label = "Email"
        self.fields["password"].label = "Password"

    def clean_username(self):
        # Accounts are created with their (lower-cased) email as username.
        username = self.cleaned_data["username"]
        return username.lower() if "@" in username else username


class AccountForm(UserCreationForm):
    """Registration account: the email is also the username."""

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("email",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "input"
        self.fields["email"].label = "Email"
        self.fields["email"].required = True
        self.fields["password1"].label = "Password"
        self.fields["password2"].label = "Conferma password"

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        user_model = get_user_model()
        max_len = user_model._meta.get_field("username").max_length
        if len(email) > max_len:
            raise forms.ValidationError(f"L'email non pu\u00f2 superare {max_len} caratteri.")
        if user_model.objects.filter(username__iexact=email).exists() or user_model.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Esiste gi\u00e0 un account con questa email.")
        return email

    def save(self, commit=True):
        self.instance.username = self.cleaned_data["email"]
        return super().save(commit)


class RegistrazioneSocietaForm(SocietaForm):
    """Società details at registration; its email is taken from the account."""

    class Meta(SocietaForm.Meta):
        fields = [f for f in SocietaForm.Meta.fields if f != "email"]


class SquadraForm(forms.ModelForm):
    """Squadra details. The società is forced for società users; superusers pick it."""

    class Meta:
        model = Squadra
        fields = ["nome", "anno", "categoria", "livello"]
        labels = {"anno": "Anno"}

    def __init__(self, *args, societa=None, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "input"
        for nome in ("categoria", "livello"):
            self.fields[nome].empty_label = EMPTY_LABEL
        if societa is None:
            self.fields["societa"] = forms.ModelChoiceField(
                queryset=Societa.objects.all(),
                label="Società",
                empty_label=EMPTY_LABEL,
                widget=forms.Select(attrs={"class": "input"}),
            )
        else:
            self.instance.societa = societa


class EsercizioSquadraForm(EsercizioForm):
    """Same rules as the athlete exercise form, but only squad apparatus are offered."""

    class Meta(EsercizioForm.Meta):
        model = EsercizioSquadra

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["attrezzo"].queryset = attrezzi_scelta(Attrezzo.TIPO_SQUADRA, self.instance)


def esercizio_squadra_formset_class(extra):
    return inlineformset_factory(
        Squadra,
        EsercizioSquadra,
        form=EsercizioSquadraForm,
        formset=BaseEsercizioFormSet,
        extra=extra,
        can_delete=True,
    )


class CodiceDropboxForm(forms.Form):
    codice = forms.CharField(
        label="Codice di autorizzazione",
        max_length=512,
        widget=forms.TextInput(attrs={"class": "input", "autocomplete": "off"}),
    )


class GeneraOrdineGaraForm(forms.Form):
    tipo = forms.ChoiceField(
        label="Genera per",
        choices=[(Attrezzo.TIPO_ATLETA, "Individuali"), (Attrezzo.TIPO_SQUADRA, "Squadre")],
        initial=Attrezzo.TIPO_ATLETA,
        widget=forms.RadioSelect,
    )
    categorie = forms.ModelMultipleChoiceField(
        label="Categorie",
        queryset=Categoria.objects.order_by("nome"),
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Seleziona almeno una categoria."},
    )
    livelli = forms.ModelMultipleChoiceField(
        label="Livelli",
        queryset=Livello.objects.order_by("nome"),
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Seleziona almeno un livello."},
    )
    sostituisci = forms.BooleanField(label="Sovrascrivi le righe esistenti", required=False)

    def clean(self):
        cleaned = super().clean()
        tipo, categorie, livelli = (cleaned.get(k) for k in ("tipo", "categorie", "livelli"))
        if not (tipo and categorie and livelli):
            return cleaned
        self.righe = calcola(tipo, categorie, livelli)
        if not self.righe:
            raise forms.ValidationError("Nessun risultato per le categorie e i livelli selezionati.")
        numero = sovrascritte(tipo, categorie, livelli, self.righe).count()
        if numero and not cleaned.get("sostituisci"):
            self.add_error(
                "sostituisci",
                f"L'ordine di gara contiene già {numero} {'riga' if numero == 1 else 'righe'} "
                "per le categorie e i livelli selezionati. Conferma per sovrascrivere: "
                "le modifiche fatte a mano a queste righe andranno perse.",
            )
        return cleaned


class AggiungiRigaForm(forms.Form):
    """Insert one athlete (or squadra) with one apparatus at a given position of the running order."""

    partecipante = forms.ModelChoiceField(
        queryset=None,
        empty_label=EMPTY_LABEL,
        widget=forms.Select(attrs={"class": "input"}),
        error_messages={"invalid_choice": "Scelta non disponibile."},
    )
    attrezzo = forms.ModelChoiceField(
        label="Attrezzo",
        queryset=None,
        empty_label=EMPTY_LABEL,
        widget=forms.Select(attrs={"class": "input"}),
    )
    posizione = forms.IntegerField(
        label="Posizione",
        min_value=1,
        widget=forms.NumberInput(attrs={"class": "input"}),
    )

    def __init__(self, tipo, *args, **kwargs):
        super().__init__(*args, **kwargs)
        modello, modello_esercizio, campo, ordinamento = TIPI[tipo]
        presenti = set(elenco(tipo).values_list(f"{campo}_id", "attrezzo_id"))
        # {participant pk: [pk of the apparatus not yet in the running order]}
        self.disponibili = {}
        for chi, attrezzo in modello_esercizio.objects.filter(
            attrezzo__tipo=tipo, attrezzo__is_active=True,
        ).values_list(f"{campo}_id", "attrezzo_id"):
            if (chi, attrezzo) not in presenti:
                self.disponibili.setdefault(chi, []).append(attrezzo)

        scelta = self.fields["partecipante"]
        scelta.label = "Squadra" if tipo == Attrezzo.TIPO_SQUADRA else "Atleta"
        nomi = ("nome",) if tipo == Attrezzo.TIPO_SQUADRA else ("cognome", "nome")
        scelta.queryset = modello.objects.filter(pk__in=self.disponibili).select_related("societa").order_by(*nomi, "pk")
        scelta.label_from_instance = lambda p: " · ".join(
            filter(None, [" ".join(getattr(p, n) for n in nomi), p.societa and str(p.societa)])
        )
        self.fields["attrezzo"].queryset = Attrezzo.objects.filter(tipo=tipo, is_active=True).order_by("nome")

        ultima = elenco(tipo).count() + 1
        posizione = self.fields["posizione"]
        posizione.initial = posizione.max_value = ultima
        posizione.validators.append(MaxValueValidator(ultima))
        posizione.widget.attrs.update({"min": 1, "max": ultima})
        posizione.help_text = f"Da 1 a {ultima}. Le righe successive scorrono di un posto."

    def clean(self):
        cleaned = super().clean()
        partecipante, attrezzo = cleaned.get("partecipante"), cleaned.get("attrezzo")
        if partecipante and attrezzo and attrezzo.pk not in self.disponibili[partecipante.pk]:
            self.add_error("attrezzo", "Attrezzo non previsto o già presente nell'ordine di gara.")
        return cleaned


class OrariGaraForm(forms.Form):
    inizio = forms.RegexField(
        label="Ora di inizio",
        regex=r"^([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\Z",
        error_messages={"invalid": "Inserisci un orario nel formato hh:mm:ss, ad esempio 09:00:00."},
        widget=forms.TextInput(attrs={"class": "input", "placeholder": "09:00:00"}),
    )
    durata = forms.RegexField(
        label="Durata",
        regex=r"^([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\Z",
        error_messages={"invalid": "Inserisci una durata nel formato hh:mm:ss, ad esempio 00:01:30."},
        widget=forms.TextInput(attrs={"class": "input", "placeholder": "00:01:30"}),
    )

    riga_inizio = forms.IntegerField(
        label="Riga di inizio",
        required=False,
        min_value=1,
        max_value=100000,
        help_text="Numero della prima riga a cui assegnare l'orario. Lascia vuoto per partire dalla prima.",
        widget=forms.NumberInput(attrs={"class": "input"}),
    )
    stop = forms.IntegerField(
        label="Stop contatore",
        required=False,
        min_value=1,
        max_value=100000,
        help_text="Numero dell'ultima riga a cui assegnare l'orario. Lascia vuoto per arrivare fino in fondo.",
        widget=forms.NumberInput(attrs={"class": "input"}),
    )

    def clean(self):
        cleaned = super().clean()
        prima, ultima = cleaned.get("riga_inizio"), cleaned.get("stop")
        if prima and ultima and ultima < prima:
            self.add_error("stop", "Lo stop non può essere precedente alla riga di inizio.")
        return cleaned

    def clean_durata(self):
        durata = self.cleaned_data["durata"]
        if durata == "00:00:00":
            raise forms.ValidationError("La durata deve essere maggiore di zero.")
        return durata


class PremiazioniForm(forms.Form):
    """Additional medals and cups for each podium, to cover athletes or squadre with the same score."""

    atleta_1 = forms.IntegerField(label="1° posto", required=False, min_value=0, max_value=100)
    atleta_2 = forms.IntegerField(label="2° posto", required=False, min_value=0, max_value=100)
    atleta_3 = forms.IntegerField(label="3° posto", required=False, min_value=0, max_value=100)
    squadra_1 = forms.IntegerField(label="1° posto", required=False, min_value=0, max_value=100)
    squadra_2 = forms.IntegerField(label="2° posto", required=False, min_value=0, max_value=100)
    squadra_3 = forms.IntegerField(label="3° posto", required=False, min_value=0, max_value=100)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({"class": "input", "placeholder": "0"})

    def extra(self, tipo):
        dati = getattr(self, "cleaned_data", {})
        return [dati.get(f"{tipo}_{posto}") or 0 for posto in (1, 2, 3)]
