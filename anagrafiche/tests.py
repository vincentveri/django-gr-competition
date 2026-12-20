from django.test import TestCase

# Create your tests here.


import shutil
import tempfile
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from django.contrib.auth import get_user_model

from .dropbox_storage import DatabaseTokenDropboxStorage, DropboxNonAutorizzato, crea_client
from .models import Atleta, Attrezzo, DropboxToken, Esercizio, EsercizioSquadra, Profilo, Societa, Squadra

_MEDIA = tempfile.mkdtemp()
# Tests never touch the production (Dropbox) storage: uploads go to a temp folder.
_STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def login_con_societa(client, username="tester", nome="Societa Uno"):
    """Create a user with its own società and log them in. Returns the società."""
    societa = Societa.objects.create(nome=nome, codice_fiscale=f"CF-{username}", email=f"{username}@example.com")
    utente = get_user_model().objects.create_user(username, password="x")
    Profilo.objects.create(utente=utente, societa=societa)
    client.force_login(utente)
    return societa


@override_settings(MEDIA_ROOT=_MEDIA, STORAGES=_STORAGES)
class DettaglioAtletaTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    def setUp(self):
        self.societa = login_con_societa(self.client)
        self.atleta = Atleta.objects.create(nome="Ada", cognome="Rossi", societa=self.societa)
        self.fune = Attrezzo.objects.create(nome="Fune")
        self.palla = Attrezzo.objects.create(nome="Palla")
        self.url = reverse("dettaglio_atleta", args=[self.atleta.pk])

    def _data(self, rows):
        data = {
            "azione": "esercizi",
            "esercizi-TOTAL_FORMS": len(rows),
            "esercizi-INITIAL_FORMS": 0,
            "esercizi-MIN_NUM_FORMS": 0,
            "esercizi-MAX_NUM_FORMS": 1000,
        }
        for i, (attrezzo, audio) in enumerate(rows):
            data[f"esercizi-{i}-attrezzo"] = attrezzo.pk if attrezzo else ""
            if audio:
                data[f"esercizi-{i}-audio"] = audio
        return data

    def test_page_loads_with_one_row_per_free_attrezzo(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.context["formset"].forms), 2)

    def test_saves_multiple_exercises_with_audio(self):
        data = self._data([
            (self.fune, SimpleUploadedFile("fune.mp3", b"abc", "audio/mpeg")),
            (self.palla, SimpleUploadedFile("palla.wav", b"def", "audio/wav")),
        ])
        r = self.client.post(self.url, data)
        self.assertRedirects(r, self.url)
        self.assertEqual(Esercizio.objects.filter(atleta=self.atleta).count(), 2)
        e = Esercizio.objects.get(attrezzo=self.fune)
        self.assertEqual(e.nome_file_audio, "fune.mp3")
        self.assertIn(f"esercizi/audio/{self.atleta.pk}/", e.audio.name)

    def test_same_filename_gets_unique_stored_name_and_keeps_original(self):
        altro = Atleta.objects.create(nome="Bea", cognome="Verdi", societa=self.societa)
        e1 = Esercizio.objects.create(atleta=self.atleta, attrezzo=self.fune,
                                      audio=SimpleUploadedFile("musica.MP3", b"a", "audio/mpeg"))
        e2 = Esercizio.objects.create(atleta=altro, attrezzo=self.fune,
                                      audio=SimpleUploadedFile("musica.MP3", b"b", "audio/mpeg"))
        e3 = Esercizio.objects.create(atleta=self.atleta, attrezzo=self.palla,
                                      audio=SimpleUploadedFile("musica.MP3", b"c", "audio/mpeg"))
        nomi = {e1.audio.name, e2.audio.name, e3.audio.name}
        self.assertEqual(len(nomi), 3)
        for e in (e1, e2, e3):
            self.assertNotIn("musica", e.audio.name)
            self.assertTrue(e.audio.name.endswith(".mp3"))
            self.assertEqual(e.nome_file_audio, "musica.MP3")
        # Saving again without a new upload keeps the original name.
        e1.refresh_from_db()
        e1.save()
        self.assertEqual(e1.nome_file_audio, "musica.MP3")

    def test_duplicate_attrezzo_rejected(self):
        data = self._data([(self.fune, None), (self.fune, None)])
        r = self.client.post(self.url, data)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Esercizio.objects.count(), 0)
        self.assertTrue(r.context["formset"].non_form_errors())

    def test_invalid_extension_rejected(self):
        data = self._data([(self.fune, SimpleUploadedFile("x.exe", b"abc"))])
        r = self.client.post(self.url, data)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Esercizio.objects.count(), 0)

    def test_at_least_one_exercise_required(self):
        r = self.client.post(self.url, self._data([(None, None), (None, None)]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["formset"].non_form_errors())
        self.assertEqual(Esercizio.objects.count(), 0)

    def test_attrezzo_without_audio_rejected(self):
        data = self._data([
            (self.fune, SimpleUploadedFile("fune.mp3", b"abc", "audio/mpeg")),
            (self.palla, None),
        ])
        r = self.client.post(self.url, data)
        self.assertEqual(r.status_code, 200)
        self.assertIn("audio", r.context["formset"].forms[1].errors)
        self.assertEqual(Esercizio.objects.count(), 0)

    def test_optional_rows_may_stay_blank(self):
        data = self._data([
            (self.fune, SimpleUploadedFile("fune.mp3", b"abc", "audio/mpeg")),
            (None, None),
        ])
        r = self.client.post(self.url, data)
        self.assertRedirects(r, self.url)
        self.assertEqual(Esercizio.objects.count(), 1)


class InserimentoMultiploTests(TestCase):
    url = "/atleti/multiplo/"

    def setUp(self):
        self.societa = login_con_societa(self.client)

    def _data(self, rows):
        data = {"atleti-TOTAL_FORMS": len(rows), "atleti-INITIAL_FORMS": 0,
                "atleti-MIN_NUM_FORMS": 0, "atleti-MAX_NUM_FORMS": 1000}
        for i, (nome, cognome) in enumerate(rows):
            data[f"atleti-{i}-nome"] = nome
            data[f"atleti-{i}-cognome"] = cognome
        return data

    def test_page_loads(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_saves_multiple_and_skips_blank(self):
        r = self.client.post(self.url, self._data([("Ada", "Rossi"), ("Bea", "Verdi"), ("", "")]))
        self.assertRedirects(r, "/atleti/")
        self.assertEqual(Atleta.objects.count(), 2)

    def test_partial_row_rejected(self):
        r = self.client.post(self.url, self._data([("Ada", "Rossi"), ("Bea", "")]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Atleta.objects.count(), 0)

    def test_empty_submit_rejected(self):
        r = self.client.post(self.url, self._data([("", ""), ("", "")]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Atleta.objects.count(), 0)


class ModificaAtletaTests(TestCase):
    def setUp(self):
        self.societa = login_con_societa(self.client)
        self.atleta = Atleta.objects.create(nome="Ada", cognome="Rossi", societa=self.societa)
        self.url = reverse("dettaglio_atleta", args=[self.atleta.pk])

    def test_page_shows_both_forms(self):
        r = self.client.get(self.url)
        self.assertEqual(r.context["form"].instance, self.atleta)
        self.assertIn("formset", r.context)

    def test_edit_athlete_only(self):
        r = self.client.post(self.url, {"azione": "atleta", "nome": "Bea", "cognome": "Verdi"})
        self.assertRedirects(r, self.url)
        self.atleta.refresh_from_db()
        self.assertEqual((self.atleta.nome, self.atleta.cognome), ("Bea", "Verdi"))
        self.assertEqual(Esercizio.objects.count(), 0)

    def test_invalid_athlete_form_shows_errors(self):
        r = self.client.post(self.url, {"azione": "atleta", "nome": "", "cognome": "Verdi"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("nome", r.context["form"].errors)
        self.assertFalse(r.context["formset"].is_bound)
        self.atleta.refresh_from_db()
        self.assertEqual(self.atleta.nome, "Ada")


class AutenticazioneTests(TestCase):
    def _registrazione(self, **override):
        data = {
            "account-email": "mario@example.com",
            "account-password1": "Sup3rSegreta!xyz",
            "account-password2": "Sup3rSegreta!xyz",
            "societa-nome": "ASD Test",
            "societa-codice_fiscale": "ABC123",
        }
        data.update(override)
        return data

    def test_pages_require_login(self):
        for url in ["/atleti/", "/societa/", "/attrezzi/", "/atleti/multiplo/"]:
            r = self.client.get(url)
            self.assertRedirects(r, f"/accedi/?next={url}")

    def test_auth_pages_load(self):
        self.assertEqual(self.client.get("/accedi/").status_code, 200)
        self.assertEqual(self.client.get("/registrazione/").status_code, 200)

    def test_registration_sends_email_with_details(self):
        from django.core import mail
        self.client.post("/registrazione/", self._registrazione())
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["mario@example.com"])
        self.assertIn("ASD Test", msg.body)
        self.assertIn("ABC123", msg.body)
        self.assertNotIn("Sup3rSegreta", msg.body)

    def test_registration_survives_email_failure(self):
        from unittest import mock
        with mock.patch("anagrafiche.views.send_mail", side_effect=OSError("smtp down")):
            r = self.client.post("/registrazione/", self._registrazione())
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Profilo.objects.exists())

    def test_registration_creates_user_societa_and_profile(self):
        r = self.client.post("/registrazione/", self._registrazione())
        self.assertRedirects(r, "/societa/")
        user = get_user_model().objects.get(username="mario@example.com")
        self.assertEqual(user.profilo.societa.nome, "ASD Test")
        self.assertEqual(Profilo.objects.count(), 1)
        self.assertEqual(self.client.get("/atleti/").status_code, 200)  # logged in

    def test_email_is_username_and_societa_email(self):
        self.client.post("/registrazione/", self._registrazione(**{"account-email": "Mario@Example.com"}))
        user = get_user_model().objects.get()
        self.assertEqual(user.username, "mario@example.com")
        self.assertEqual(user.email, user.username)
        self.assertEqual(user.profilo.societa.email, "mario@example.com")

    def test_duplicate_email_rejected(self):
        self.client.post("/registrazione/", self._registrazione())
        self.client.post("/esci/")
        r = self.client.post("/registrazione/", self._registrazione(**{"societa-codice_fiscale": "ZZZ"}))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_login_with_email_is_case_insensitive(self):
        self.client.post("/registrazione/", self._registrazione())
        self.client.post("/esci/")
        r = self.client.post("/accedi/", {"username": "MARIO@example.com", "password": "Sup3rSegreta!xyz"})
        self.assertRedirects(r, "/societa/")

    def test_invalid_societa_creates_nothing(self):
        r = self.client.post("/registrazione/", self._registrazione(**{"societa-nome": ""}))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(get_user_model().objects.count(), 0)
        self.assertEqual(Profilo.objects.count(), 0)

    def test_duplicate_codice_fiscale_creates_nothing(self):
        self.client.post("/registrazione/", self._registrazione())
        self.client.post("/esci/")
        r = self.client.post("/registrazione/", self._registrazione(**{"account-email": "luigi@example.com"}))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_login_and_logout(self):
        get_user_model().objects.create_user("anna", password="Sup3rSegreta!xyz")
        r = self.client.post("/accedi/", {"username": "anna", "password": "Sup3rSegreta!xyz"})
        self.assertRedirects(r, "/societa/")
        self.client.post("/esci/")
        self.assertEqual(self.client.get("/atleti/").status_code, 302)


class IsolamentoSocietaTests(TestCase):
    def setUp(self):
        self.mia = login_con_societa(self.client, "mio", "Mia")
        self.altra = Societa.objects.create(nome="Altra", codice_fiscale="CF-altra", email="a@example.com")
        self.mio_atleta = Atleta.objects.create(nome="Mio", cognome="Atleta", societa=self.mia)
        self.altro_atleta = Atleta.objects.create(nome="Altro", cognome="Atleta", societa=self.altra)

    def test_list_shows_only_own_athletes(self):
        r = self.client.get("/atleti/")
        self.assertEqual(list(r.context["atleti_list"]), [self.mio_atleta])

    def test_societa_list_shows_only_own(self):
        r = self.client.get("/societa/")
        self.assertEqual([x["societa"] for x in r.context["riepiloghi"]], [self.mia])

    def test_root_redirects_to_login_when_anonymous(self):
        self.client.logout()
        self.assertRedirects(self.client.get("/"), "/accedi/")

    def test_root_redirects_to_summary_when_logged_in(self):
        self.assertRedirects(self.client.get("/"), "/societa/")

    def test_other_societa_athlete_is_404(self):
        self.assertEqual(self.client.get(f"/atleti/{self.altro_atleta.pk}/").status_code, 404)
        r = self.client.post(f"/atleti/{self.altro_atleta.pk}/", {"azione": "atleta", "nome": "X", "cognome": "Y"})
        self.assertEqual(r.status_code, 404)
        self.altro_atleta.refresh_from_db()
        self.assertEqual(self.altro_atleta.nome, "Altro")

    def test_new_athlete_is_forced_into_own_societa(self):
        self.client.post("/atleti/nuovo/", {"nome": "Nuova", "cognome": "Atleta", "societa": self.altra.pk})
        self.assertEqual(Atleta.objects.get(nome="Nuova").societa, self.mia)

    def test_edit_cannot_move_athlete_to_other_societa(self):
        self.client.post(f"/atleti/{self.mio_atleta.pk}/",
                         {"azione": "atleta", "nome": "Mio", "cognome": "Atleta", "societa": self.altra.pk})
        self.mio_atleta.refresh_from_db()
        self.assertEqual(self.mio_atleta.societa, self.mia)

    def test_bulk_insert_uses_own_societa(self):
        data = {"atleti-TOTAL_FORMS": 1, "atleti-INITIAL_FORMS": 0, "atleti-MIN_NUM_FORMS": 0,
                "atleti-MAX_NUM_FORMS": 1000, "atleti-0-nome": "B", "atleti-0-cognome": "C",
                "atleti-0-societa": self.altra.pk}
        self.client.post("/atleti/multiplo/", data)
        self.assertEqual(Atleta.objects.get(nome="B").societa, self.mia)

    def test_create_societa_forbidden_for_regular_user(self):
        self.assertEqual(self.client.get("/societa/nuova/").status_code, 403)

    def test_user_without_profile_sees_nothing(self):
        self.client.force_login(get_user_model().objects.create_user("orfano", password="x"))
        r = self.client.get("/atleti/")
        self.assertEqual(list(r.context["atleti_list"]), [])

    def test_superuser_sees_everything(self):
        self.client.force_login(get_user_model().objects.create_superuser("admin", "a@example.com", "x"))
        self.assertEqual(self.client.get("/atleti/").context["atleti_list"].count(), 2)
        self.assertEqual(self.client.get("/societa/nuova/").status_code, 200)


class SquadreTests(TestCase):
    url = "/squadre/nuova/"

    def setUp(self):
        self.mia = login_con_societa(self.client, "mio", "Mia")
        self.altra = Societa.objects.create(nome="Altra", codice_fiscale="CF-altra", email="a@example.com")
        self.mio_atleta = Atleta.objects.create(nome="Mio", cognome="Atleta", societa=self.mia)
        self.altro_atleta = Atleta.objects.create(nome="Altro", cognome="Atleta", societa=self.altra)

    def _data(self, atleti=(), nuovi=(), nome="Under 14"):
        data = {"nome": nome, "anno": "2012", "atleti": [str(a.pk) for a in atleti],
                "nuovi-TOTAL_FORMS": len(nuovi), "nuovi-INITIAL_FORMS": 0,
                "nuovi-MIN_NUM_FORMS": 0, "nuovi-MAX_NUM_FORMS": 1000}
        for i, (n, c) in enumerate(nuovi):
            data[f"nuovi-{i}-nome"] = n
            data[f"nuovi-{i}-cognome"] = c
        return data

    def test_list_shows_only_own_squadre(self):
        mia = Squadra.objects.create(nome="Mia", societa=self.mia)
        Squadra.objects.create(nome="Altrui", societa=self.altra)
        r = self.client.get("/squadre/")
        self.assertEqual(list(r.context["squadre_list"]), [mia])

    def test_page_lists_only_own_athletes(self):
        r = self.client.get(self.url)
        self.assertEqual(list(r.context["atleti_disponibili"]), [self.mio_atleta])

    def test_existing_and_new_athletes_saved_to_own_societa(self):
        r = self.client.post(self.url, self._data(atleti=[self.mio_atleta], nuovi=[("Nuova", "Atleta")]))
        self.assertRedirects(r, "/squadre/")
        squadra = Squadra.objects.get(nome="Under 14")
        self.assertEqual(squadra.societa, self.mia)
        self.assertEqual(set(squadra.atleti.values_list("nome", flat=True)), {"Mio", "Nuova"})
        self.assertEqual(Atleta.objects.get(nome="Nuova").societa, self.mia)

    def test_other_societa_athlete_rejected(self):
        r = self.client.post(self.url, self._data(atleti=[self.altro_atleta], nuovi=[("X", "Y")]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Squadra.objects.count(), 0)
        self.assertFalse(Atleta.objects.filter(nome="X").exists())

    def test_needs_at_least_one_athlete(self):
        r = self.client.post(self.url, self._data())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Squadra.objects.count(), 0)

    def test_partial_new_athlete_rejected(self):
        r = self.client.post(self.url, self._data(nuovi=[("Solo nome", "")]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Squadra.objects.count(), 0)


@override_settings(MEDIA_ROOT=_MEDIA, STORAGES=_STORAGES)
class EsercizioSquadraTests(TestCase):
    def setUp(self):
        self.mia = login_con_societa(self.client, "mio", "Mia")
        self.altra = Societa.objects.create(nome="Altra", codice_fiscale="CF-altra", email="a@example.com")
        self.squadra = Squadra.objects.create(nome="Under 14", societa=self.mia)
        self.altra_squadra = Squadra.objects.create(nome="Altrui", societa=self.altra)
        self.fune = Attrezzo.objects.create(nome="Fune", tipo=Attrezzo.TIPO_SQUADRA)
        self.palla = Attrezzo.objects.create(nome="Palla", tipo=Attrezzo.TIPO_SQUADRA)
        self.url = reverse("dettaglio_squadra", args=[self.squadra.pk])

    def _data(self, rows):
        data = {"esercizi-TOTAL_FORMS": len(rows), "esercizi-INITIAL_FORMS": 0,
                "esercizi-MIN_NUM_FORMS": 0, "esercizi-MAX_NUM_FORMS": 1000}
        for i, (attrezzo, audio) in enumerate(rows):
            data[f"esercizi-{i}-attrezzo"] = attrezzo.pk if attrezzo else ""
            if audio:
                data[f"esercizi-{i}-audio"] = audio
        return data

    def test_saves_squad_exercises_with_audio(self):
        r = self.client.post(self.url, self._data([
            (self.fune, SimpleUploadedFile("fune.mp3", b"abc", "audio/mpeg")),
            (self.palla, SimpleUploadedFile("palla.wav", b"def", "audio/wav")),
        ]))
        self.assertRedirects(r, self.url)
        self.assertEqual(EsercizioSquadra.objects.filter(squadra=self.squadra).count(), 2)
        e = EsercizioSquadra.objects.get(attrezzo=self.fune)
        self.assertEqual(e.nome_file_audio, "fune.mp3")
        self.assertIn(f"esercizi/squadre/{self.squadra.pk}/", e.audio.name)

    def test_audio_required_for_chosen_attrezzo(self):
        r = self.client.post(self.url, self._data([(self.fune, None)]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(EsercizioSquadra.objects.count(), 0)

    def test_duplicate_attrezzo_rejected(self):
        r = self.client.post(self.url, self._data([
            (self.fune, SimpleUploadedFile("a.mp3", b"abc")),
            (self.fune, SimpleUploadedFile("b.mp3", b"abc")),
        ]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(EsercizioSquadra.objects.count(), 0)

    def test_at_least_one_required(self):
        r = self.client.post(self.url, self._data([(None, None)]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(EsercizioSquadra.objects.count(), 0)

    def test_other_societa_squadra_is_404(self):
        url = reverse("dettaglio_squadra", args=[self.altra_squadra.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, self._data([(self.fune, None)])).status_code, 404)


@override_settings(MEDIA_ROOT=_MEDIA, STORAGES=_STORAGES)
class TipoAttrezzoTests(TestCase):
    def setUp(self):
        self.mia = login_con_societa(self.client, "mio", "Mia")
        self.atleta = Atleta.objects.create(nome="A", cognome="B", societa=self.mia)
        self.squadra = Squadra.objects.create(nome="S", societa=self.mia)
        self.fune = Attrezzo.objects.create(nome="Fune")  # default: atleta
        self.nastro = Attrezzo.objects.create(nome="Nastro", tipo=Attrezzo.TIPO_SQUADRA)

    def test_default_is_atleta(self):
        self.assertEqual(self.fune.tipo, Attrezzo.TIPO_ATLETA)

    def test_athlete_page_offers_only_atleta_attrezzi(self):
        r = self.client.get(f"/atleti/{self.atleta.pk}/")
        choices = list(r.context["formset"].empty_form.fields["attrezzo"].queryset)
        self.assertEqual(choices, [self.fune])

    def test_squadra_page_offers_only_squadra_attrezzi(self):
        r = self.client.get(f"/squadre/{self.squadra.pk}/")
        choices = list(r.context["formset"].empty_form.fields["attrezzo"].queryset)
        self.assertEqual(choices, [self.nastro])

    def test_athlete_cannot_use_squadra_attrezzo(self):
        data = {"azione": "esercizi", "esercizi-TOTAL_FORMS": 1, "esercizi-INITIAL_FORMS": 0,
                "esercizi-MIN_NUM_FORMS": 0, "esercizi-MAX_NUM_FORMS": 1000,
                "esercizi-0-attrezzo": self.nastro.pk,
                "esercizi-0-audio": SimpleUploadedFile("n.mp3", b"abc")}
        r = self.client.post(f"/atleti/{self.atleta.pk}/", data)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Esercizio.objects.count(), 0)


class AttrezzoAttivoTests(TestCase):
    def test_inactive_attrezzo_not_offered(self):
        from .forms import EsercizioForm
        attivo = Attrezzo.objects.create(nome="Fune")
        Attrezzo.objects.create(nome="Palla", is_active=False)
        self.assertTrue(Attrezzo.objects.get(pk=attivo.pk).is_active)
        self.assertEqual(list(EsercizioForm().fields["attrezzo"].queryset), [attivo])


@patch.dict("os.environ", {"DJANGO_APP_KEY": "key", "DJANGO_APP_SECRET": "secret"})
class DropboxTokenTests(TestCase):
    URL = "/impostazioni/dropbox/"

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin", password="x")

    def salva_token(self, scadenza, refresh="refresh"):
        return DropboxToken.objects.create(
            pk=DropboxToken.PK, access_token="vecchio", refresh_token=refresh,
            expires_at=timezone.now() + scadenza,
        )

    def test_solo_superuser(self):
        login_con_societa(self.client)
        self.assertEqual(self.client.get(self.URL).status_code, 403)

    def test_codice_scambiato_e_salvato(self):
        self.client.force_login(self.admin)
        risultato = SimpleNamespace(
            access_token="nuovo", refresh_token="refresh",
            expires_at=datetime.utcnow() + timedelta(hours=4),
        )
        with patch("anagrafiche.dropbox_storage.DropboxOAuth2FlowNoRedirect.finish", return_value=risultato):
            risposta = self.client.post(self.URL, {"codice": "abc"})
        self.assertContains(risposta, "nuovo")
        token = DropboxToken.objects.get()
        self.assertEqual((token.access_token, token.refresh_token), ("nuovo", "refresh"))

    def test_codice_rifiutato(self):
        self.client.force_login(self.admin)
        with patch("anagrafiche.dropbox_storage.DropboxOAuth2FlowNoRedirect.finish", side_effect=ValueError), \
                self.assertLogs("anagrafiche.views", "ERROR"):
            risposta = self.client.post(self.URL, {"codice": "abc"})
        self.assertContains(risposta, "Codice non accettato")
        self.assertFalse(DropboxToken.objects.exists())

    def test_token_scaduto_rinnovato_e_salvato(self):
        self.salva_token(timedelta(hours=-1))

        def rinnova(client, *args, **kwargs):
            client._oauth2_access_token = "rinnovato"
            client._oauth2_access_token_expiration = datetime.utcnow() + timedelta(hours=4)

        with patch("dropbox.Dropbox.refresh_access_token", autospec=True, side_effect=rinnova):
            crea_client(10)
        token = DropboxToken.objects.get()
        self.assertEqual(token.access_token, "rinnovato")
        self.assertGreater(token.expires_at, timezone.now() + timedelta(hours=3))

    def test_token_valido_non_rinnovato(self):
        self.salva_token(timedelta(hours=1))
        with patch("dropbox.Dropbox.refresh_access_token") as rinnova:
            crea_client(10)
        rinnova.assert_not_called()

    def test_senza_token(self):
        with self.assertRaises(DropboxNonAutorizzato):
            crea_client(10)
        self.assertEqual(DatabaseTokenDropboxStorage().url("a.mp3"), "")


class OrdineGaraTests(TestCase):
    def setUp(self):
        from .models import Categoria, Livello, OrdineGara

        self.OrdineGara = OrdineGara
        self.allieve = Categoria.objects.create(nome="Allieve")
        self.junior = Categoria.objects.create(nome="Junior")
        self.base = Livello.objects.create(nome="Base")
        self.oro = Livello.objects.create(nome="Oro")
        self.att = {
            n: Attrezzo.objects.create(nome=n)
            for n in ["Clavette", "Palla", "Nastro", "Cerchio", "Corpo libero", "Fune"]
        }
        admin = get_user_model().objects.create_superuser("admin", "admin@example.com", "x")
        self.client.force_login(admin)

    def atleta(self, cognome, attrezzi, categoria=None, livello=None):
        atleta = Atleta.objects.create(
            nome="A", cognome=cognome, categoria=categoria or self.allieve, livello=livello or self.base,
        )
        for nome in attrezzi:
            Esercizio.objects.create(atleta=atleta, attrezzo=self.att[nome])
        return atleta

    def genera(self, categorie=None, livelli=None, tipo="atleta", **extra):
        return self.client.post(reverse("genera_ordine_gara"), {
            "tipo": tipo,
            "categorie": [c.pk for c in categorie or [self.allieve]],
            "livelli": [l.pk for l in livelli or [self.base]],
            **extra,
        })

    def elenco(self):
        return [
            (r.atleta.cognome, r.rotazione, r.attrezzo.nome if r.attrezzo else None)
            for r in self.OrdineGara.objects.filter(atleta__isnull=False)
        ]

    def test_first_rotation_follows_apparatus_order(self):
        for cognome, nome in [("A", "Clavette"), ("B", "Palla"), ("C", "Nastro"),
                              ("D", "Cerchio"), ("E", "Corpo libero"), ("F", "Fune")]:
            self.atleta(cognome, [nome])
        self.assertRedirects(self.genera(), reverse("ordine_gara", args=["atleta"]))
        self.assertEqual([r[0] for r in self.elenco()], ["E", "D", "C", "B", "A", "F"])

    def test_second_rotation_keeps_order_of_first(self):
        self.atleta("Bianchi", ["Nastro", "Cerchio"])
        self.atleta("Rossi", ["Palla", "Corpo libero"])
        self.atleta("Verdi", ["Palla"])
        self.genera()
        self.assertEqual(self.elenco(), [
            ("Rossi", 1, "Corpo libero"), ("Bianchi", 1, "Cerchio"), ("Verdi", 1, "Palla"),
            ("Rossi", 2, "Palla"), ("Bianchi", 2, "Nastro"),
        ])

    def test_grouped_by_category(self):
        self.atleta("Rossi", ["Palla", "Clavette"], categoria=self.junior)
        self.atleta("Verdi", ["Cerchio", "Nastro"])
        self.genera(categorie=[self.junior, self.allieve])
        self.assertEqual([r[0] for r in self.elenco()], ["Verdi", "Verdi", "Rossi", "Rossi"])

    def test_categories_from_youngest_to_oldest(self):
        from .models import Categoria

        nomi = [
            "Esordienti", "Allieve 1 (2018-2017)", "allieve  2", "Allieve 3", "Allieve 4", "Allieve 5",
            "Junior 1", "Junior 2", "Senior 1", "Senior 2 (2009-prec.)", "Altra",
        ]
        categorie = {n: Categoria.objects.create(nome=n) for n in reversed(nomi)}
        for nome, categoria in categorie.items():
            self.atleta(nome, ["Palla"], categoria=categoria)
        self.genera(categorie=categorie.values())
        self.assertEqual([r[0] for r in self.elenco()], nomi)

    def test_same_apparatus_youngest_first(self):
        for cognome, anno, attrezzo in [("Aaa", 2019, "Palla"), ("Bbb", None, "Palla"),
                                        ("Ccc", 2021, "Palla"), ("Ddd", 2019, "Cerchio")]:
            atleta = self.atleta(cognome, [attrezzo])
            atleta.anno_nascita = anno
            atleta.save()
        self.genera()
        self.assertEqual([r[0] for r in self.elenco()], ["Ddd", "Ccc", "Aaa", "Bbb"])

    def test_filters_by_category_and_level(self):
        self.atleta("Dentro", ["Palla"])
        self.atleta("AltroLivello", ["Palla"], livello=self.oro)
        self.atleta("AltraCategoria", ["Palla"], categoria=self.junior)
        self.genera()
        self.assertEqual([r[0] for r in self.elenco()], ["Dentro"])
        self.genera(categorie=[self.allieve, self.junior], livelli=[self.base, self.oro], sostituisci="on")
        self.assertEqual(len(self.elenco()), 3)

    def test_athlete_without_exercises_is_last(self):
        self.atleta("Aaa", [])
        self.atleta("Zzz", ["Clavette"])
        self.genera()
        self.assertEqual(self.elenco(), [("Zzz", 1, "Clavette"), ("Aaa", 1, None)])

    def test_team_members_without_apparatus_are_excluded(self):
        squadra = Squadra.objects.create(nome="Stelle")
        squadra.atleti.add(self.atleta("SoloSquadra", []), self.atleta("Entrambi", ["Palla"]))
        self.atleta("SenzaNulla", [])
        self.genera()
        self.assertEqual(self.elenco(), [("Entrambi", 1, "Palla"), ("SenzaNulla", 1, None)])

    def test_replacing_requires_confirmation(self):
        self.atleta("Rossi", ["Palla"])
        self.genera()
        pk = self.OrdineGara.objects.get().pk
        self.assertContains(self.genera(), "Conferma per sovrascrivere")
        self.assertEqual(self.OrdineGara.objects.get().pk, pk)
        self.assertRedirects(self.genera(sostituisci="on"), reverse("ordine_gara", args=["atleta"]))
        self.assertNotEqual(self.OrdineGara.objects.get().pk, pk)

    def test_other_level_is_appended_without_confirmation(self):
        self.atleta("Base1", ["Palla"])
        self.atleta("Oro2", ["Palla"], livello=self.oro)
        self.atleta("Oro1", ["Cerchio"], livello=self.oro)
        self.genera()
        pk = self.OrdineGara.objects.get().pk
        self.assertRedirects(self.genera(livelli=[self.oro]), reverse("ordine_gara", args=["atleta"]))
        self.assertEqual([r[0] for r in self.elenco()], ["Base1", "Oro1", "Oro2"])
        self.assertEqual(list(self.OrdineGara.objects.values_list("ordine", flat=True)), [1, 2, 3])
        self.assertTrue(self.OrdineGara.objects.filter(pk=pk).exists())

    def test_other_category_same_level_is_appended(self):
        self.atleta("Rossi", ["Palla"])
        self.atleta("Verdi", ["Palla"], categoria=self.junior)
        self.genera()
        self.assertRedirects(self.genera(categorie=[self.junior]), reverse("ordine_gara", args=["atleta"]))
        self.assertEqual([r[0] for r in self.elenco()], ["Rossi", "Verdi"])

    def test_overwrite_touches_only_same_level_and_keeps_position(self):
        self.atleta("Base1", ["Palla"])
        self.atleta("Oro1", ["Palla"], livello=self.oro)
        self.genera()
        self.genera(livelli=[self.oro])
        oro = self.OrdineGara.objects.get(atleta__cognome="Oro1").pk
        self.atleta("Base2", ["Cerchio"])
        self.assertContains(self.genera(), "contiene gi\u00e0 1 riga")
        self.assertEqual([r[0] for r in self.elenco()], ["Base1", "Oro1"])
        self.genera(sostituisci="on")
        self.assertEqual([r[0] for r in self.elenco()], ["Base2", "Base1", "Oro1"])
        self.assertTrue(self.OrdineGara.objects.filter(pk=oro).exists())

    def test_athlete_moved_to_another_category_needs_confirmation(self):
        atleta = self.atleta("Rossi", ["Palla"])
        self.genera()
        atleta.categoria = self.junior
        atleta.save()
        self.assertContains(self.genera(categorie=[self.junior]), "Conferma per sovrascrivere")
        self.genera(categorie=[self.junior], sostituisci="on")
        self.assertEqual(len(self.elenco()), 1)

    def test_no_results_keeps_existing_list(self):
        self.atleta("Rossi", ["Palla"])
        self.genera()
        r = self.genera(categorie=[self.junior], sostituisci="on")
        self.assertContains(r, "Nessun risultato")
        self.assertEqual(len(self.elenco()), 1)

    def test_squadre_are_separate_from_individuals(self):
        self.atleta("Rossi", ["Palla"])
        self.genera()
        squadra = Squadra.objects.create(nome="Stelle", categoria=self.allieve, livello=self.base)
        fune = Attrezzo.objects.create(nome="Fune", tipo=Attrezzo.TIPO_SQUADRA)
        EsercizioSquadra.objects.create(squadra=squadra, attrezzo=fune)
        self.assertRedirects(self.genera(tipo="squadra"), reverse("ordine_gara", args=["squadra"]))
        riga = self.OrdineGara.objects.get(squadra__isnull=False)
        self.assertEqual((riga.squadra, riga.atleta, riga.attrezzo), (squadra, None, fune))
        self.assertEqual(len(self.elenco()), 1)
        self.assertContains(self.client.get(reverse("ordine_gara", args=["squadra"])), "Stelle")

    def riordina(self, ids):
        return self.client.post(
            reverse("riordina_ordine_gara", args=["atleta"]), {"ids": ids}, content_type="application/json",
        )

    def test_reorder(self):
        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        a, b, c = self.OrdineGara.objects.values_list("pk", flat=True)
        self.assertEqual(self.riordina([c, a, b]).status_code, 200)
        self.assertEqual([r[0] for r in self.elenco()], ["C", "A", "B"])

    def test_reorder_rejects_stale_or_duplicated_ids(self):
        for nome in ["A", "B"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        a, b = self.OrdineGara.objects.values_list("pk", flat=True)
        for ids in ([a], [a, a], [a, b, b], [a, b, 9999]):
            self.assertEqual(self.riordina(ids).status_code, 409)

    def cambia(self, riga, nome):
        return self.client.post(
            reverse("attrezzo_ordine_gara", args=[riga.pk]), {"attrezzo": self.att[nome].pk},
            content_type="application/json",
        )

    def test_change_apparatus(self):
        atleta = self.atleta("Rossi", ["Palla"])
        self.genera()
        Esercizio.objects.create(atleta=atleta, attrezzo=self.att["Nastro"])
        self.assertEqual(self.cambia(self.OrdineGara.objects.get(), "Nastro").status_code, 200)
        self.assertEqual(self.elenco(), [("Rossi", 1, "Nastro")])

    def test_select_offers_only_athlete_apparatus(self):
        self.atleta("Rossi", ["Palla", "Cerchio"])
        self.genera()
        r = self.client.get(reverse("ordine_gara", args=["atleta"]))
        for voce in r.context["voci"]:
            self.assertEqual([a.nome for a in voce["scelte"]], ["Cerchio", "Palla"])

    def test_apparatus_not_defined_for_athlete_rejected(self):
        self.atleta("Rossi", ["Palla"])
        self.genera()
        self.assertEqual(self.cambia(self.OrdineGara.objects.get(), "Nastro").status_code, 400)
        self.assertEqual(self.elenco(), [("Rossi", 1, "Palla")])

    def elimina(self, riga):
        return self.client.post(
            reverse("elimina_ordine_gara", args=[riga.pk]), {}, content_type="application/json",
        )

    def test_delete_row_renumbers_the_rest(self):
        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.assertEqual(self.elimina(self.OrdineGara.objects.get(atleta__cognome="B")).status_code, 200)
        self.assertEqual([r[0] for r in self.elenco()], ["A", "C"])
        self.assertEqual(list(self.OrdineGara.objects.values_list("ordine", flat=True)), [1, 2])
        self.assertTrue(Atleta.objects.filter(cognome="B").exists())

    def test_change_to_apparatus_of_other_rotation_swaps(self):
        self.atleta("Rossi", ["Cerchio", "Palla"])
        self.genera()
        r = self.cambia(self.OrdineGara.objects.get(rotazione=1), "Palla")
        self.assertEqual(len(r.json()["righe"]), 2)
        self.assertEqual(self.elenco(), [("Rossi", 1, "Palla"), ("Rossi", 2, "Cerchio")])

    def test_apparatus_of_wrong_type_rejected(self):
        self.atleta("Rossi", ["Palla"])
        self.genera()
        self.att["squadra"] = Attrezzo.objects.create(nome="Funi", tipo=Attrezzo.TIPO_SQUADRA)
        self.assertEqual(self.cambia(self.OrdineGara.objects.get(), "squadra").status_code, 400)

    def test_delete_all(self):
        self.atleta("Rossi", ["Palla"])
        self.genera()
        squadra = Squadra.objects.create(nome="Stelle", categoria=self.allieve, livello=self.base)
        self.genera(tipo="squadra")
        self.assertEqual(self.OrdineGara.objects.count(), 2)
        url = reverse("svuota_ordine_gara")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.OrdineGara.objects.count(), 2)
        self.assertRedirects(self.client.post(url), reverse("genera_ordine_gara"))
        self.assertFalse(self.OrdineGara.objects.exists())
        self.assertTrue(Squadra.objects.filter(pk=squadra.pk).exists())

    def imposta_orari(self, inizio="09:00:00", durata="00:01:30", tipo="atleta", stop="", riga_inizio=""):
        return self.client.post(reverse("orari_ordine_gara", args=[tipo]), {
            f"{tipo}-inizio": inizio, f"{tipo}-durata": durata, f"{tipo}-stop": stop, f"{tipo}-riga_inizio": riga_inizio,
        })

    def orari(self):
        return list(self.OrdineGara.objects.values_list("atleta__cognome", "orario"))

    def test_times_are_computed_from_start_and_duration(self):
        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.assertRedirects(self.imposta_orari(), reverse("genera_ordine_gara"))
        self.assertEqual(self.orari(), [("A", "09:00:00"), ("B", "09:01:30"), ("C", "09:03:00")])
        r = self.client.get(reverse("genera_ordine_gara"))
        self.assertEqual(r.context["elenchi"][0]["ultimo_orario"], "09:03:00")
        self.assertEqual(r.context["elenchi"][1]["ultimo_orario"], "")

    def test_times_follow_reorder_and_delete(self):
        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.imposta_orari()
        a, b, c = self.OrdineGara.objects.values_list("pk", flat=True)
        r = self.riordina([c, a, b])
        self.assertEqual(r.json()["orari"], {str(c): "09:00:00", str(a): "09:01:30", str(b): "09:03:00"})
        self.elimina(self.OrdineGara.objects.get(pk=a))
        self.assertEqual(self.orari(), [("C", "09:00:00"), ("B", "09:01:30")])

    def test_appended_rows_continue_the_times(self):
        self.atleta("A", ["Palla"])
        self.atleta("B", ["Palla"], livello=self.oro)
        self.genera()
        self.imposta_orari()
        self.genera(livelli=[self.oro])
        self.assertEqual(self.orari(), [("A", "09:00:00"), ("B", "09:01:30")])

    def test_stop_counter(self):
        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.imposta_orari(stop="2")
        self.assertEqual(self.orari(), [("A", "09:00:00"), ("B", "09:01:30"), ("C", "")])
        r = self.client.get(reverse("genera_ordine_gara"))
        self.assertEqual(r.context["elenchi"][0]["ultimo_orario"], "09:01:30")
        a, b, c = self.OrdineGara.objects.values_list("pk", flat=True)
        self.riordina([c, a, b])
        self.assertEqual(self.orari(), [("C", "09:00:00"), ("A", "09:01:30"), ("B", "")])
        self.imposta_orari()
        self.assertEqual(self.orari()[2], ("B", "09:03:00"))
        self.assertEqual(self.imposta_orari(stop="0").status_code, 200)

    def test_start_row(self):
        for nome in ["A", "B", "C", "D"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.imposta_orari(riga_inizio="2", stop="3")
        self.assertEqual(self.orari(), [("A", ""), ("B", "09:00:00"), ("C", "09:01:30"), ("D", "")])
        self.imposta_orari(riga_inizio="3")
        self.assertEqual(self.orari(), [("A", ""), ("B", "09:00:00"), ("C", "09:00:00"), ("D", "09:01:30")])
        r = self.imposta_orari(riga_inizio="3", stop="2")
        self.assertContains(r, "Lo stop non può essere precedente")

    def test_new_times_keep_the_other_rows(self):
        from .models import OrarioGara

        for nome in ["A", "B", "C", "D"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.imposta_orari(stop="2")
        self.imposta_orari(inizio="14:00:00", riga_inizio="3")
        self.assertEqual(self.orari(), [
            ("A", "09:00:00"), ("B", "09:01:30"), ("C", "14:00:00"), ("D", "14:01:30"),
        ])
        # Both ranges still apply after a reorder.
        a, b, c, d = self.OrdineGara.objects.values_list("pk", flat=True)
        self.riordina([d, b, c, a])
        self.assertEqual(self.orari(), [
            ("D", "09:00:00"), ("B", "09:01:30"), ("C", "14:00:00"), ("A", "14:01:30"),
        ])
        # A range in the middle only changes its own rows.
        self.imposta_orari(inizio="11:00:00", riga_inizio="2", stop="3")
        self.assertEqual([o for _, o in self.orari()], ["09:00:00", "11:00:00", "11:01:30", "14:01:30"])
        # A range covering everything replaces the previous ones.
        self.imposta_orari(inizio="16:00:00")
        self.assertEqual(OrarioGara.objects.count(), 1)

    def test_pedana_time(self):
        from datetime import time

        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        pedana = lambda: list(self.OrdineGara.objects.values_list("orario_pedana", flat=True))
        self.imposta_orari(stop="2")
        self.assertEqual(pedana(), [None, None, None])
        self.assertRedirects(self.client.post(reverse("pedana_ordine_gara")), reverse("genera_ordine_gara"))
        self.assertEqual(pedana(), [time(8, 0), time(8, 1, 30), None])
        # It follows later changes of the orario.
        self.imposta_orari(inizio="00:30:00", riga_inizio="3")
        self.assertEqual(pedana(), [time(8, 0), time(8, 1, 30), time(23, 30)])
        a, b, c = self.OrdineGara.objects.values_list("pk", flat=True)
        r = self.riordina([c, a, b])
        self.assertEqual(r.json()["pedana"], {str(c): "08:00:00", str(a): "08:01:30", str(b): "23:30:00"})
        self.client.post(reverse("azzera_orari_ordine_gara", args=["atleta"]))
        self.assertEqual(pedana(), [None, None, None])

    def test_reset_times_of_one_list_only(self):
        from .models import OrarioGara

        self.atleta("A", ["Palla"])
        self.genera()
        Squadra.objects.create(nome="Stelle", categoria=self.allieve, livello=self.base)
        self.genera(tipo="squadra")
        self.imposta_orari()
        self.imposta_orari(inizio="15:00:00", tipo="squadra")
        url = reverse("azzera_orari_ordine_gara", args=["atleta"])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse("genera_ordine_gara"))
        self.assertEqual(self.OrdineGara.objects.get(atleta__isnull=False).orario, "")
        self.assertEqual(self.OrdineGara.objects.get(squadra__isnull=False).orario, "15:00:00")
        self.assertEqual(list(OrarioGara.objects.values_list("tipo", flat=True)), ["squadra"])

    def test_invalid_times_are_rejected(self):
        self.atleta("A", ["Palla"])
        self.genera()
        for inizio, durata in [("9", "00:01:30"), ("25:00:00", "00:01:30"),
                               ("09:00:00", "90"), ("09:00:00", "00:00:00"), ("", "")]:
            self.assertEqual(self.imposta_orari(inizio, durata).status_code, 200)
        self.assertEqual(self.orari(), [("A", "")])

    def inserisci(self, atleta, attrezzo, posizione, tipo="atleta"):
        return self.client.post(reverse("aggiungi_ordine_gara", args=[tipo]), {
            "partecipante": atleta.pk, "attrezzo": self.att[attrezzo].pk, "posizione": posizione,
        })

    def orari_squadre(self):
        return list(self.OrdineGara.objects.filter(squadra__isnull=False).values_list("orario", flat=True))

    def squadre(self, quante):
        fune = Attrezzo.objects.create(nome="Funi", tipo=Attrezzo.TIPO_SQUADRA)
        for n in range(quante):
            squadra = Squadra.objects.create(nome=f"S{n}", categoria=self.allieve, livello=self.base)
            EsercizioSquadra.objects.create(squadra=squadra, attrezzo=fune)
        self.genera(tipo="squadra")

    def test_insert_moves_rows_and_times_of_both_lists(self):
        from datetime import time

        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.squadre(2)
        self.imposta_orari()
        self.imposta_orari(inizio="09:04:30", durata="00:03:00", tipo="squadra")
        self.client.post(reverse("pedana_ordine_gara"))
        nuova = self.atleta("N", ["Cerchio"])
        self.assertRedirects(self.inserisci(nuova, "Cerchio", 2), reverse("ordine_gara", args=["atleta"]))
        atlete = self.OrdineGara.objects.filter(atleta__isnull=False)
        self.assertEqual(
            list(atlete.values_list("atleta__cognome", "ordine", "orario", "orario_pedana")),
            [("A", 1, "09:00:00", time(8, 0)), ("N", 2, "09:01:30", time(8, 1, 30)),
             ("B", 3, "09:03:00", time(8, 3)), ("C", 4, "09:04:30", time(8, 4, 30))],
        )
        # The squadre performing after the new row are delayed by the same durata.
        self.assertEqual(self.orari_squadre(), ["09:06:00", "09:09:00"])

    def test_insert_delays_only_what_follows(self):
        for nome in ["A", "B", "C", "D"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.squadre(3)
        self.imposta_orari(stop="2")
        self.imposta_orari(inizio="14:00:00", riga_inizio="3")
        self.imposta_orari(inizio="08:00:00", durata="00:10:00", tipo="squadra", stop="1")
        self.imposta_orari(inizio="08:55:00", durata="00:10:00", tipo="squadra", riga_inizio="2")
        self.inserisci(self.atleta("N", ["Cerchio"]), "Cerchio", 2)
        self.assertEqual([r for r in self.orari() if r[0]], [
            ("A", "09:00:00"), ("N", "09:01:30"), ("B", "09:03:00"), ("C", "14:01:30"), ("D", "14:03:00"),
        ])
        self.assertEqual(self.orari_squadre(), ["08:00:00", "08:55:00", "09:06:30"])

    def test_insert_after_last_timed_row(self):
        for nome in ["A", "B", "C"]:
            self.atleta(nome, ["Palla"])
        self.genera()
        self.imposta_orari(stop="2")
        self.inserisci(self.atleta("N", ["Cerchio"]), "Cerchio", 3)
        self.assertEqual(self.orari(), [("A", "09:00:00"), ("B", "09:01:30"), ("N", "09:03:00"), ("C", "")])

    def test_insert_second_apparatus_numbers_rotations(self):
        atleta = self.atleta("Rossi", ["Palla"])
        self.genera()
        Esercizio.objects.create(atleta=atleta, attrezzo=self.att["Nastro"])
        self.inserisci(atleta, "Nastro", 1)
        self.assertEqual(self.elenco(), [("Rossi", 1, "Nastro"), ("Rossi", 2, "Palla")])
        self.assertEqual(self.orari(), [("Rossi", ""), ("Rossi", "")])

    def test_insert_rejects_invalid_choices(self):
        atleta = self.atleta("Rossi", ["Palla"])
        self.atleta("Verdi", ["Cerchio"])
        self.genera(categorie=[self.allieve])
        Esercizio.objects.create(atleta=atleta, attrezzo=self.att["Nastro"])
        for attrezzo, posizione in [("Palla", 1), ("Cerchio", 1), ("Nastro", 0), ("Nastro", 4)]:
            self.assertEqual(self.inserisci(atleta, attrezzo, posizione).status_code, 200)
        self.assertEqual(self.OrdineGara.objects.count(), 2)
        r = self.client.get(reverse("ordine_gara", args=["atleta"]))
        self.assertEqual(r.context["form"].disponibili, {atleta.pk: [self.att["Nastro"].pk]})

    def test_superuser_only(self):
        self.atleta("Rossi", ["Palla"])
        self.genera()
        riga = self.OrdineGara.objects.get()
        login_con_societa(self.client)
        self.assertEqual(self.client.post(reverse("svuota_ordine_gara")).status_code, 403)
        self.assertEqual(self.imposta_orari().status_code, 403)
        self.assertEqual(self.client.post(reverse("pedana_ordine_gara")).status_code, 403)
        self.assertEqual(self.client.post(reverse("azzera_orari_ordine_gara", args=["atleta"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("genera_ordine_gara")).status_code, 403)
        self.assertEqual(self.client.get(reverse("ordine_gara", args=["atleta"])).status_code, 403)
        self.assertEqual(self.riordina([riga.pk]).status_code, 403)
        self.assertEqual(self.cambia(riga, "Nastro").status_code, 403)
        self.assertEqual(self.elimina(riga).status_code, 403)
        self.assertEqual(self.inserisci(riga.atleta, "Nastro", 1).status_code, 403)
        self.assertTrue(self.OrdineGara.objects.filter(pk=riga.pk).exists())


class ElencoOrdineGaraTests(TestCase):
    def setUp(self):
        from .models import OrdineGara

        self.OrdineGara = OrdineGara
        self.url = reverse("elenco_ordine_gara")

    def test_requires_login(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])

    def test_individuals_and_squadre_together_by_time(self):
        login_con_societa(self.client)  # a regular user
        altra = Societa.objects.create(nome="Altra", codice_fiscale="ALTRA", email="altra@example.com")
        rossi = Atleta.objects.create(nome="Anna", cognome="Rossi", societa=altra)
        verdi = Atleta.objects.create(nome="Bea", cognome="Verdi")
        squadra = Squadra.objects.create(nome="Stelle", societa=altra)
        squadra.atleti.add(rossi, verdi)
        senza = self.OrdineGara.objects.create(ordine=1, atleta=verdi)
        tardi = self.OrdineGara.objects.create(ordine=2, atleta=rossi, orario="10:00:00")
        presto = self.OrdineGara.objects.create(ordine=9, squadra=squadra, orario="09:00:00")
        r = self.client.get(self.url)
        self.assertEqual([v["riga"] for v in r.context["voci"]], [presto, tardi, senza])
        for testo in ["Stelle", "Anna Rossi", "Bea Verdi", "Altra", "Ordine Gara"]:
            self.assertContains(r, testo)


    def test_music_button_for_superusers_only(self):
        attrezzo = Attrezzo.objects.create(nome="Palla")
        atleta = Atleta.objects.create(nome="Anna", cognome="Rossi")
        muta = Atleta.objects.create(nome="Bea", cognome="Verdi")
        Esercizio.objects.create(atleta=atleta, attrezzo=attrezzo, audio="esercizi/audio/1/brano.mp3")
        Esercizio.objects.create(atleta=muta, attrezzo=attrezzo)
        riga = self.OrdineGara.objects.create(ordine=1, atleta=atleta, attrezzo=attrezzo)
        senza = self.OrdineGara.objects.create(ordine=2, atleta=muta, attrezzo=attrezzo)
        url = reverse("audio_ordine_gara", args=[riga.pk])

        login_con_societa(self.client)
        self.assertNotContains(self.client.get(self.url), "data-audio")
        self.assertEqual(self.client.get(url).status_code, 403)

        self.client.force_login(get_user_model().objects.create_superuser("capo", "capo@example.com", "x"))
        r = self.client.get(self.url)
        self.assertContains(r, f'data-audio="{url}"')
        self.assertContains(r, "data-audio=", count=1)
        with patch.object(Esercizio.audio.field.storage, "url", return_value="https://files.example/brano.mp3"):
            self.assertRedirects(self.client.get(url), "https://files.example/brano.mp3", fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("audio_ordine_gara", args=[senza.pk])).status_code, 404)


    def test_zip_music(self):
        url = reverse("zip_ordine_gara")
        corpo = Attrezzo.objects.create(nome="Corpo libero")
        funi = Attrezzo.objects.create(nome="Funi", tipo=Attrezzo.TIPO_SQUADRA)
        sofia = Atleta.objects.create(nome="Sofia", cognome="Longo")
        muta = Atleta.objects.create(nome="Bea", cognome="Verdi")
        squadra = Squadra.objects.create(nome="Le Stelle")
        Esercizio.objects.create(atleta=sofia, attrezzo=corpo, audio="esercizi/audio/1/a.m4a")
        EsercizioSquadra.objects.create(squadra=squadra, attrezzo=funi, audio="esercizi/squadre/1/b.mp3")
        self.OrdineGara.objects.create(ordine=1, atleta=sofia, attrezzo=corpo, orario="10:00:00")
        self.OrdineGara.objects.create(ordine=2, atleta=muta, attrezzo=corpo, orario="09:30:00")
        self.OrdineGara.objects.create(ordine=3, squadra=squadra, attrezzo=funi, orario="09:00:00")

        login_con_societa(self.client)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotContains(self.client.get(self.url), url)

        self.client.force_login(get_user_model().objects.create_superuser("capo", "capo@example.com", "x"))
        self.assertContains(self.client.get(self.url), f'href="{url}"')
        storage = Esercizio.audio.field.storage
        with patch.object(storage, "open", side_effect=lambda nome, modo: ContentFile(nome.encode())):
            r = self.client.get(url)
            archivio = zipfile.ZipFile(BytesIO(b"".join(r.streaming_content)))
        self.assertIsNone(archivio.testzip())
        self.assertEqual(archivio.namelist(), [
            "001_FUNI_LE_STELLE.mp3", "003_CORPO_LIBERO_SOFIA_LONGO.m4a", "MANCANTI.txt",
        ])
        self.assertEqual(archivio.read("003_CORPO_LIBERO_SOFIA_LONGO.m4a"), b"esercizi/audio/1/a.m4a")
        self.assertIn(b"002_CORPO_LIBERO_BEA_VERDI", archivio.read("MANCANTI.txt"))

        with patch.object(storage, "open", side_effect=DropboxNonAutorizzato("no")):
            self.assertContains(self.client.get(url, follow=True), "autorizza di nuovo Dropbox")

    def test_pdf(self):
        url = reverse("pdf_ordine_gara")
        self.assertEqual(self.client.get(url).status_code, 302)  # login required
        login_con_societa(self.client)
        squadra = Squadra.objects.create(nome="Stelle & <Lune>")
        squadra.atleti.add(Atleta.objects.create(nome="Anna", cognome="Rossi"))
        self.OrdineGara.objects.create(ordine=1, squadra=squadra, orario="09:00:00")
        r = self.client.get(url)
        self.assertEqual(r["Content-Type"], "application/pdf")
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertContains(self.client.get(self.url), url)


    def test_pdf_categories_without_years(self):
        from .ordine_gara_pdf import _senza_anni

        self.assertEqual(_senza_anni("Allieve 1 (2018-2017)"), "Allieve 1")
        self.assertEqual(_senza_anni("Senior 2 (2009-prec.)"), "Senior 2")
        self.assertEqual(_senza_anni(None), "")


    def test_pdf_short_promo_level(self):
        from .ordine_gara_pdf import _livello_breve

        self.assertEqual(_livello_breve("Promo Base"), "P. Base")
        self.assertEqual(_livello_breve("Silver"), "Silver")
        self.assertEqual(_livello_breve(None), "")


class PremiazioniTests(TestCase):
    def setUp(self):
        from .models import Categoria, Livello, OrdineGara

        self.OrdineGara = OrdineGara
        self.allieve = Categoria.objects.create(nome="Allieve 1")
        self.esordienti = Categoria.objects.create(nome="Esordienti")
        self.base = Livello.objects.create(nome="Base")
        self.oro = Livello.objects.create(nome="Oro")
        self.palla = Attrezzo.objects.create(nome="Palla")
        self.nastro = Attrezzo.objects.create(nome="Nastro")
        admin = get_user_model().objects.create_superuser("admin", "admin@example.com", "x")
        self.client.force_login(admin)

    def atleti(self, quanti, categoria, livello, attrezzo=None):
        attrezzo = attrezzo or self.palla
        for i in range(quanti):
            atleta = Atleta.objects.create(nome="A", cognome=str(i), categoria=categoria, livello=livello)
            Esercizio.objects.create(atleta=atleta, attrezzo=attrezzo)
            self.OrdineGara.objects.create(ordine=1, atleta=atleta, attrezzo=attrezzo)

    def sezioni(self, **params):
        return self.client.get(reverse("report_premiazioni"), params).context["sezioni"]

    def test_places_limited_by_participants(self):
        from .premiazioni import premi_per_podio

        for partecipanti, attesi in [(0, [0, 0, 0]), (1, [1, 0, 0]), (2, [1, 1, 0]), (3, [1, 1, 1]), (10, [1, 1, 1])]:
            self.assertEqual(premi_per_podio(partecipanti, [0, 0, 0]), attesi)

    def test_extra_for_equal_scores_limited_by_participants(self):
        from .premiazioni import premi_per_podio

        self.assertEqual(premi_per_podio(10, [1, 2, 3]), [2, 3, 4])
        self.assertEqual(premi_per_podio(5, [1, 2, 3]), [2, 2, 1])
        self.assertEqual(premi_per_podio(2, [1, 1, 1]), [1, 1, 0])

    def test_one_podium_per_categoria_and_livello(self):
        self.atleti(5, self.allieve, self.base)
        self.atleti(2, self.allieve, self.oro)
        self.atleti(1, self.esordienti, self.base)
        medaglie = self.sezioni()[0]
        self.assertEqual(
            [(p["categoria"], p["livello"], p["premi"]) for p in medaglie["podi"]],
            [(self.esordienti, self.base, [1, 0, 0]), (self.allieve, self.base, [1, 1, 1]), (self.allieve, self.oro, [1, 1, 0])],
        )
        self.assertEqual((medaglie["totali"], medaglie["totale"]), ([3, 2, 1], 6))

    def test_one_podium_per_attrezzo(self):
        self.atleti(4, self.allieve, self.base, self.palla)
        self.atleti(2, self.allieve, self.base, self.nastro)
        medaglie = self.sezioni()[0]
        self.assertEqual(
            [(p["attrezzo"], p["partecipanti"], p["premi"]) for p in medaglie["podi"]],
            [(self.nastro, 2, [1, 1, 0]), (self.palla, 4, [1, 1, 1])],
        )

    def test_athlete_with_two_apparatus_is_in_two_podiums(self):
        atleta = Atleta.objects.create(nome="A", cognome="B", categoria=self.allieve, livello=self.base)
        for attrezzo in [self.palla, self.nastro]:
            Esercizio.objects.create(atleta=atleta, attrezzo=attrezzo)
            self.OrdineGara.objects.create(ordine=1, atleta=atleta, attrezzo=attrezzo)
        medaglie = self.sezioni()[0]
        self.assertEqual((len(medaglie["podi"]), medaglie["partecipanti"], medaglie["totali"]), (2, 1, [2, 0, 0]))

    def test_inactive_apparatus_is_not_counted(self):
        self.atleti(3, self.allieve, self.base)
        Attrezzo.objects.update(is_active=False)
        self.assertEqual(self.sezioni()[0]["podi"], [])

    def test_apparatus_no_longer_associated_is_not_counted(self):
        self.atleti(3, self.allieve, self.base)
        Esercizio.objects.first().delete()
        self.assertEqual(self.sezioni()[0]["podi"][0]["partecipanti"], 2)

    def test_row_without_apparatus_is_not_counted(self):
        atleta = Atleta.objects.create(nome="A", cognome="B", categoria=self.allieve, livello=self.base)
        self.OrdineGara.objects.create(ordine=1, atleta=atleta)
        self.assertEqual(self.sezioni()[0]["podi"], [])

    def test_athletes_not_in_the_running_order_are_not_counted(self):
        Atleta.objects.create(nome="A", cognome="B", categoria=self.allieve, livello=self.base)
        self.assertEqual(self.sezioni()[0]["totale"], 0)

    def test_cups_are_separate_and_have_their_own_extras(self):
        self.atleti(5, self.allieve, self.base)
        fune = Attrezzo.objects.create(nome="Fune", tipo=Attrezzo.TIPO_SQUADRA)
        for i in range(4):
            squadra = Squadra.objects.create(nome=str(i), categoria=self.allieve, livello=self.base)
            EsercizioSquadra.objects.create(squadra=squadra, attrezzo=fune)
            self.OrdineGara.objects.create(ordine=1, squadra=squadra, attrezzo=fune)
        medaglie, coppe = self.sezioni(squadra_3="1")
        self.assertEqual(medaglie["totali"], [1, 1, 1])
        self.assertEqual(coppe["totali"], [1, 1, 2])

    def test_invalid_extra_is_ignored_and_reported(self):
        self.atleti(5, self.allieve, self.base)
        r = self.client.get(reverse("report_premiazioni"), {"atleta_1": "-3"})
        self.assertEqual(r.context["sezioni"][0]["totali"], [1, 1, 1])
        self.assertTrue(r.context["sezioni"][0]["campi"][0].errors)

    def test_superuser_only(self):
        login_con_societa(self.client)
        self.assertEqual(self.client.get(reverse("report_premiazioni")).status_code, 403)
