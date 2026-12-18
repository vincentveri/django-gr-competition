from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from anagrafiche.models import Atleta, OrdineGara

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
