from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from anagrafiche.models import Atleta, Attrezzo, Categoria, Livello, OrdineGara

from .models import Punteggio


class PunteggiTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin", "admin@example.com", "x")
        self.client.force_login(self.admin)
        self.riga = OrdineGara.objects.create(
            ordine=1, orario="10:00:00", atleta=Atleta.objects.create(nome="Anna", cognome="Rossi"),
        )
        self.url = reverse("salva_punteggio", args=[self.riga.pk])

    def salva(self, **valori):
        dati = {"esecuzione": "", "difficolta": "", "artistico": "", "penalita": "", **valori}
        return self.client.post(self.url, dati, content_type="application/json")

    def test_totale_is_computed_and_saved(self):
        r = self.salva(difficolta="7,5", artistico="2.5", esecuzione="3", penalita="0,3", totale="99")
        self.assertEqual(r.json(), {"totale": "21,70"})
        self.assertEqual(Punteggio.objects.get(ordine_gara=self.riga).totale, Decimal("21.70"))

    def test_second_save_updates_and_missing_penalita_counts_as_zero(self):
        self.salva(difficolta="1", artistico="1", esecuzione="1", penalita="1")
        r = self.salva(difficolta="5", artistico="0", esecuzione="0")
        self.assertEqual(r.json(), {"totale": "25,00"})
        self.assertEqual(Punteggio.objects.count(), 1)

    def test_no_totale_until_the_three_scores_are_entered(self):
        r = self.salva(difficolta="5", artistico="2")
        self.assertEqual(r.json(), {"totale": ""})
        self.assertIsNone(Punteggio.objects.get().totale)

    def test_invalid_values_are_not_saved(self):
        for campo, valore in [("artistico", "11"), ("esecuzione", "-1"), ("difficolta", "abc"), ("penalita", "1.234")]:
            r = self.salva(**{campo: valore})
            self.assertEqual(r.status_code, 400)
            self.assertIn(campo, r.json()["errori"])
        self.assertFalse(Punteggio.objects.exists())

    def test_bad_request_and_missing_row(self):
        self.assertEqual(self.client.post(self.url, "x", content_type="application/json").status_code, 400)
        self.riga.delete()
        self.assertEqual(self.salva().status_code, 404)

    def test_page_orders_rows_by_time_and_totale_is_read_only(self):
        verdi = Atleta.objects.create(nome="Bea", cognome="Verdi")
        senza = OrdineGara.objects.create(ordine=2, atleta=verdi)
        presto = OrdineGara.objects.create(
            ordine=3, orario="09:00:00", atleta=Atleta.objects.create(nome="Cia", cognome="Neri"),
        )
        Punteggio.objects.create(ordine_gara=self.riga, difficolta=5, artistico=1, esecuzione=1)
        r = self.client.get(reverse("punteggi"))
        self.assertEqual([v["riga"] for v in r.context["voci"]], [presto, self.riga, senza])
        self.assertContains(r, 'name="totale" value="23,00" readonly')

    def test_superusers_only(self):
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))
        self.assertEqual(self.client.get(reverse("punteggi")).status_code, 403)
        self.assertEqual(self.salva().status_code, 403)


# The page has its own static files: don't require them in the collectstatic manifest.
@override_settings(STORAGES={"staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}})
class ClassificheTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("admin", "admin@example.com", "x"))
        self.url = reverse("classifiche")
        self.base = Livello.objects.create(nome="Base")
        self.oro = Livello.objects.create(nome="Oro")
        self.allieve = Categoria.objects.create(nome="Allieve 1")
        self.palla = Attrezzo.objects.create(nome="Palla")
        self.nastro = Attrezzo.objects.create(nome="Nastro")

    def voto(self, cognome, difficolta, livello=None, attrezzo=None):
        atleta = Atleta.objects.create(
            nome="A", cognome=cognome, categoria=self.allieve, livello=livello or self.base,
        )
        riga = OrdineGara.objects.create(ordine=1, atleta=atleta, attrezzo=attrezzo or self.palla)
        # With artistico and esecuzione at 10 the totale equals difficolta.
        return Punteggio.objects.create(ordine_gara=riga, difficolta=difficolta, artistico=10, esecuzione=10)

    def test_positions_by_totale_with_ties(self):
        for cognome, difficolta in [("D", 1), ("B", 8), ("A", 9), ("C", 8), ("E", 0)]:
            self.voto(cognome, difficolta)
        r = self.client.get(self.url)
        voci = r.context["livelli"][0]["categorie"][0]["classifiche"][0]["voci"]
        self.assertEqual(
            [(v["posizione"], v["partecipante"].cognome) for v in voci],
            [(1, "A"), (2, "B"), (2, "C"), (4, "D"), (5, "E")],
        )
        self.assertContains(r, 'class="posto-1"', count=1)
        self.assertContains(r, 'class="posto-2"', count=2)
        self.assertNotContains(r, 'class="posto-3"')

    def test_grouped_by_livello_categoria_and_attrezzo(self):
        self.voto("A", 5, livello=self.oro)
        self.voto("B", 5, attrezzo=self.nastro)
        self.voto("C", 5)
        livelli = self.client.get(self.url).context["livelli"]
        self.assertEqual([g["livello"] for g in livelli], [self.base, self.oro])
        self.assertEqual(
            [c["attrezzo"] for c in livelli[0]["categorie"][0]["classifiche"]], [self.nastro, self.palla],
        )

    def test_incomplete_scores_are_not_ranked(self):
        punteggio = self.voto("A", 5)
        punteggio.esecuzione = None
        punteggio.save()
        self.assertContains(self.client.get(self.url), "Nessun punteggio disponibile.")

    def test_superusers_only(self):
        self.client.force_login(get_user_model().objects.create_user("u", password="x"))
        self.assertEqual(self.client.get(self.url).status_code, 403)
