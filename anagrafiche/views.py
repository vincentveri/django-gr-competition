import itertools
import json
import logging

from django.contrib import messages
from django.core.mail import send_mail
from django.core.exceptions import PermissionDenied
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch
from django.http import Http404, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables

from dropbox.exceptions import AuthError

from .dropbox_storage import DropboxNonAutorizzato, flusso_oauth, scambia_codice
from . import ordine_gara, ordine_gara_pdf, ordine_gara_zip, premiazioni
from .forms import AggiungiRigaForm, GeneraOrdineGaraForm, OrariGaraForm, PremiazioniForm
from .forms import CodiceDropboxForm, AccountForm, RegistrazioneSocietaForm, AtletaForm, AtletaFormSet, AttrezzoForm, esercizio_formset_class, esercizio_squadra_formset_class, SocietaForm, SquadraForm
from django.forms import modelformset_factory

from .models import Atleta, Attrezzo, DropboxToken, Esercizio, EsercizioSquadra, OrarioGara, OrdineGara, Profilo, Societa, Squadra


logger = logging.getLogger(__name__)


def invia_email_registrazione(utente, societa):
    """Email the registration details (never the password) to the new account.

    A mail failure must not undo or block a completed registration, so it is only logged.
    """
    righe = [
        "Registrazione completata con successo.",
        "",
        "Account",
        f"  Email (username): {utente.email}",
        "",
        "Societ\u00e0",
        f"  Nome: {societa.nome}",
        f"  Codice fiscale: {societa.codice_fiscale}",
        f"  Partita IVA: {societa.partita_iva or '-'}",
        f"  Indirizzo: {' '.join(filter(None, [societa.indirizzo, societa.numero_civico])) or '-'}",
        f"  Citt\u00e0: {' '.join(filter(None, [societa.cap, societa.citta])) or '-'}",
        f"  Telefono: {societa.telefono or '-'}",
        f"  Email: {societa.email}",
    ]
    try:
        send_mail("Registrazione completata", "\n".join(righe), None, [utente.email])
    except Exception:
        logger.exception("Invio email di registrazione fallito per %s", utente.email)


def societa_utente(user):
    """The società the logged-in user belongs to (None if they have no profile)."""
    profilo = getattr(user, 'profilo', None)
    return profilo.societa if profilo else None


def societa_visibili(user):
    if user.is_superuser:
        return Societa.objects.all()
    societa = societa_utente(user)
    return Societa.objects.filter(pk=societa.pk) if societa else Societa.objects.none()


def atleti_visibili(user):
    """Athletes the user may see: only those of their own società (superusers see all)."""
    if user.is_superuser:
        return Atleta.objects.all()
    societa = societa_utente(user)
    return Atleta.objects.filter(societa=societa) if societa else Atleta.objects.none()


def societa_per_form(user):
    """The società to force on new/edited athletes (None lets superusers choose)."""
    return None if user.is_superuser else societa_utente(user)



def squadre_visibili(user):
    if user.is_superuser:
        return Squadra.objects.all()
    societa = societa_utente(user)
    return Squadra.objects.filter(societa=societa) if societa else Squadra.objects.none()


def home(request):
    """Root URL: the società summary when logged in, the login form otherwise."""
    if request.user.is_authenticated:
        return redirect('lista_societa')
    return redirect('login')


@login_required
def lista_societa(request):
    """Summary of the user's own società and its athletes (superusers see every società)."""
    riepiloghi = []
    for societa in societa_visibili(request.user):
        atleti = list(
            Atleta.objects.filter(societa=societa)
            .select_related('categoria', 'fascia', 'livello')
            .prefetch_related('squadre')
            .order_by('cognome', 'nome')
        )
        squadre = list(
            Squadra.objects.filter(societa=societa)
            .select_related('categoria', 'fascia', 'livello')
            .prefetch_related(
                Prefetch('atleti', queryset=Atleta.objects.order_by('cognome', 'nome')),
                Prefetch(
                    'esercizi',
                    queryset=EsercizioSquadra.objects.filter(attrezzo__tipo=Attrezzo.TIPO_SQUADRA, attrezzo__is_active=True)
                    .select_related('attrezzo')
                    .order_by('attrezzo__nome'),
                ),
            )
            .order_by('nome')
        )
        riepiloghi.append({
            'societa': societa,
            'atleti': atleti,
            'squadre': squadre,
            'num_squadre': len(squadre),
        })
    return render(request, 'anagrafiche/lista_societa.html', {'riepiloghi': riepiloghi})


@login_required
def crea_societa(request):
    # A società is created at registration; creating extra ones here is for superusers only.
    if not request.user.is_superuser:
        raise PermissionDenied
    form = SocietaForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('lista_societa')
    return render(request, 'anagrafiche/crea_societa.html', {'form': form})


@login_required
def lista_atleti(request):
    atleti = atleti_visibili(request.user).select_related('categoria', 'fascia', 'livello').prefetch_related('esercizi', 'squadre')
    attrezzi = list(Attrezzo.objects.filter(tipo=Attrezzo.TIPO_ATLETA, is_active=True).order_by('nome'))

    # One row per athlete; for each apparatus a boolean: does the athlete have that exercise?
    righe = []
    for atleta in atleti:
        assegnati = {e.attrezzo_id for e in atleta.esercizi.all()}
        righe.append({'atleta': atleta, 'flags': [a.pk in assegnati for a in attrezzi]})

    return render(request, 'anagrafiche/lista_atleti.html', {
        'atleti_list': atleti,
        'righe': righe,
        'attrezzi': attrezzi,
    })


@login_required
def crea_atleta(request):
    form = AtletaForm(request.POST or None, societa=societa_per_form(request.user))
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('lista_atleti')
    return render(request, 'anagrafiche/crea_atleta.html', {'form': form})


@login_required
def dettaglio_atleta(request, pk):
    atleta = get_object_or_404(atleti_visibili(request.user), pk=pk)

    # One blank exercise row for each apparatus not yet assigned to this athlete.
    libere = Attrezzo.objects.filter(tipo=Attrezzo.TIPO_ATLETA, is_active=True).exclude(esercizi__atleta=atleta).count()
    FormSet = esercizio_formset_class(extra=libere)

    # The page holds two independent forms, told apart by the submit button's "azione" value.
    azione = request.POST.get('azione') if request.method == 'POST' else None

    if azione == 'atleta':
        form = AtletaForm(request.POST, instance=atleta, societa=societa_per_form(request.user))
        if form.is_valid():
            form.save()
            messages.success(request, "Dati atleta salvati.")
            return redirect('dettaglio_atleta', pk=atleta.pk)
    else:
        form = AtletaForm(instance=atleta, societa=societa_per_form(request.user))

    if azione == 'esercizi':
        formset = FormSet(request.POST, request.FILES, instance=atleta)
        if formset.is_valid():
            formset.save()
            messages.success(request, "Esercizi salvati.")
            return redirect('dettaglio_atleta', pk=atleta.pk)
    else:
        formset = FormSet(instance=atleta)

    return render(request, 'anagrafiche/dettaglio_atleta.html', {
        'atleta': atleta,
        'form': form,
        'formset': formset,
    })


@login_required
def dettaglio_squadra(request, pk):
    squadra = get_object_or_404(squadre_visibili(request.user), pk=pk)

    # One blank row for each apparatus not yet assigned to this squadra.
    libere = Attrezzo.objects.filter(tipo=Attrezzo.TIPO_SQUADRA, is_active=True).exclude(esercizi_squadra__squadra=squadra).count()
    FormSet = esercizio_squadra_formset_class(extra=libere)

    if request.method == 'POST':
        formset = FormSet(request.POST, request.FILES, instance=squadra)
        if formset.is_valid():
            formset.save()
            messages.success(request, "Esercizi della squadra salvati.")
            return redirect('dettaglio_squadra', pk=squadra.pk)
    else:
        formset = FormSet(instance=squadra)
    return render(request, 'anagrafiche/dettaglio_squadra.html', {'squadra': squadra, 'formset': formset})


@login_required
def lista_attrezzi(request):
    attrezzi = Attrezzo.objects.order_by('nome')
    return render(request, 'anagrafiche/lista_attrezzi.html', {'attrezzi_list': attrezzi})


@login_required
def crea_attrezzo(request):
    form = AttrezzoForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        return redirect('lista_attrezzi')
    return render(request, 'anagrafiche/crea_attrezzo.html', {'form': form})


@login_required
def crea_atleti_multipli(request):
    queryset = Atleta.objects.none()
    form_kwargs = {'societa': societa_per_form(request.user)}
    if request.method == 'POST':
        formset = AtletaFormSet(request.POST, queryset=queryset, prefix='atleti', form_kwargs=form_kwargs)
        if formset.is_valid():
            salvati = formset.save()
            messages.success(request, f"{len(salvati)} atleti salvati.")
            return redirect('lista_atleti')
    else:
        formset = AtletaFormSet(queryset=queryset, prefix='atleti', form_kwargs=form_kwargs)
    return render(request, 'anagrafiche/crea_atleti_multipli.html', {
        'formset': formset,
        'mostra_societa': form_kwargs['societa'] is None,
    })


def registrazione(request):
    if request.user.is_authenticated:
        return redirect('lista_societa')

    account_form = AccountForm(request.POST or None, prefix='account')
    societa_form = RegistrazioneSocietaForm(request.POST or None, prefix='societa')

    if request.method == 'POST' and account_form.is_valid() and societa_form.is_valid():
        # Create the user, its società and the link between them together, or not at all.
        with transaction.atomic():
            utente = account_form.save()
            societa = societa_form.save(commit=False)
            societa.email = utente.email  # same email as the account
            societa.save()
            Profilo.objects.create(utente=utente, societa=societa)
        invia_email_registrazione(utente, societa)
        login(request, utente)
        messages.success(request, "Registrazione completata.")
        return redirect('lista_societa')

    return render(request, 'anagrafiche/registrazione.html', {
        'account_form': account_form,
        'societa_form': societa_form,
    })


@login_required
def lista_squadre(request):
    squadre = (
        squadre_visibili(request.user)
        .select_related('societa', 'categoria')
        .prefetch_related(
            'atleti',
            Prefetch(
                'esercizi',
                queryset=EsercizioSquadra.objects.filter(attrezzo__tipo=Attrezzo.TIPO_SQUADRA, attrezzo__is_active=True)
                .select_related('attrezzo')
                .order_by('attrezzo__nome'),
            ),
        )
    )
    return render(request, 'anagrafiche/lista_squadre.html', {'squadre_list': squadre})


@login_required
def crea_squadra(request):
    """Single form: squadra details, existing own athletes (searchable) and new athletes on the fly."""
    user = request.user
    societa_fissa = societa_per_form(user)
    NuoviFormSet = modelformset_factory(Atleta, form=AtletaForm, extra=3)
    erroreAtleti = None

    if request.method == 'POST':
        squadra_form = SquadraForm(request.POST, societa=societa_fissa)
        societa = None
        if squadra_form.is_valid():
            societa = societa_fissa or squadra_form.cleaned_data['societa']
        nuovi_formset = NuoviFormSet(
            request.POST, queryset=Atleta.objects.none(), prefix='nuovi',
            form_kwargs={'societa': societa},
        )
        ids = request.POST.getlist('atleti')
        esistenti = atleti_visibili(user).filter(pk__in=[i for i in ids if i.isdigit()]) if ids else Atleta.objects.none()
        if ids and esistenti.count() != len(set(ids)):
            erroreAtleti = "Uno o più atleti selezionati non sono validi."

        if squadra_form.is_valid() and nuovi_formset.is_valid() and not erroreAtleti:
            nuovi = [f for f in nuovi_formset.forms if f.has_changed()]
            if not esistenti.exists() and not nuovi:
                erroreAtleti = "Seleziona almeno un atleta o inseriscine uno nuovo."
            else:
                with transaction.atomic():
                    squadra = squadra_form.save(commit=False)
                    squadra.societa = societa
                    squadra.save()
                    atleti_nuovi = nuovi_formset.save()
                    squadra.atleti.add(*esistenti, *atleti_nuovi)
                messages.success(request, f"Squadra \u201c{squadra.nome}\u201d creata.")
                return redirect('lista_squadre')
    else:
        squadra_form = SquadraForm(societa=societa_fissa)
        nuovi_formset = NuoviFormSet(queryset=Atleta.objects.none(), prefix='nuovi',
                                     form_kwargs={'societa': societa_fissa})
        ids = []

    atleti_disponibili = atleti_visibili(user).select_related('societa').order_by('cognome', 'nome')
    return render(request, 'anagrafiche/crea_squadra.html', {
        'squadra_form': squadra_form,
        'nuovi_formset': nuovi_formset,
        'atleti_disponibili': atleti_disponibili,
        'selezionati': {int(i) for i in ids if i.isdigit()},
        'errore_atleti': erroreAtleti,
        'mostra_societa': societa_fissa is None,
    })


@sensitive_post_parameters('codice')
@sensitive_variables()
@never_cache
@login_required
def autorizza_dropbox(request):
    """Superusers paste the Dropbox authorization code here; the tokens are saved in the database."""
    if not request.user.is_superuser:
        raise PermissionDenied
    form = CodiceDropboxForm(request.POST or None)
    nuovo_token = None
    try:
        url_autorizzazione = flusso_oauth().start()
    except DropboxNonAutorizzato as errore:
        url_autorizzazione = None
        messages.error(request, str(errore))

    if url_autorizzazione and request.method == 'POST' and form.is_valid():
        try:
            nuovo_token = scambia_codice(form.cleaned_data['codice'])
        except Exception:
            logger.exception("Scambio del codice di autorizzazione Dropbox fallito")
            form.add_error('codice', "Codice non accettato: è monouso e scade in pochi minuti. Generane uno nuovo.")
        else:
            form = CodiceDropboxForm()

    return render(request, 'anagrafiche/autorizza_dropbox.html', {
        'form': form,
        'url_autorizzazione': url_autorizzazione,
        'token': nuovo_token or DropboxToken.objects.filter(pk=DropboxToken.PK).first(),
        'nuovo_token': nuovo_token,
    })


def raggruppa_per_livello_categoria(oggetti):
    """Group objects by livello first, then by categoria; missing values are listed last.

    The order of the objects within each group is preserved.
    """
    gruppi = {}
    for oggetto in oggetti:
        per_categoria = gruppi.setdefault(oggetto.livello, {})
        per_categoria.setdefault(oggetto.categoria, []).append(oggetto)

    def chiave(item):
        return (item[0] is None, item[0].nome.lower() if item[0] else '')

    return [
        {
            'livello': livello,
            'totale': sum(len(o) for o in categorie.values()),
            'categorie': [{'categoria': c, 'oggetti': o} for c, o in sorted(categorie.items(), key=chiave)],
        }
        for livello, categorie in sorted(gruppi.items(), key=chiave)
    ]


@login_required
def report_atleti(request):
    """Athletes grouped by livello first, then by categoria."""
    atleti = (
        atleti_visibili(request.user)
        .select_related('societa', 'categoria', 'livello')
        .prefetch_related('squadre')
        .order_by('cognome', 'nome')
    )
    return render(request, 'anagrafiche/report_atleti.html', {
        'livelli': raggruppa_per_livello_categoria(atleti),
    })


@login_required
def report_squadre(request):
    """Squadre grouped by livello first, then by categoria."""
    squadre = (
        squadre_visibili(request.user)
        .select_related('societa', 'categoria', 'livello')
        .prefetch_related(Prefetch('atleti', queryset=Atleta.objects.order_by('cognome', 'nome')))
        .order_by('nome')
    )
    return render(request, 'anagrafiche/report_squadre.html', {
        'livelli': raggruppa_per_livello_categoria(squadre),
    })


def _render_genera_ordine_gara(request, form, form_orari=None):
    """The ordine-gara page; `form_orari` is a submitted OrariGaraForm to show again with its errors."""
    elenchi = []
    for tipo, titolo in [(Attrezzo.TIPO_ATLETA, "Individuali"), (Attrezzo.TIPO_SQUADRA, "Squadre")]:
        if form_orari is not None and form_orari.prefix == tipo:
            orari = form_orari
        else:
            salvati = OrarioGara.objects.filter(tipo=tipo).values('inizio', 'durata', 'riga_inizio', 'stop').last()
            orari = OrariGaraForm(prefix=tipo, initial=salvati)
        ultima = ordine_gara.elenco(tipo).exclude(orario='').last()
        elenchi.append({
            'tipo': tipo, 'titolo': titolo, 'form': orari,
            'ultimo_orario': ultima.orario if ultima else "",
        })
    return render(request, 'anagrafiche/genera_ordine_gara.html', {'form': form, 'elenchi': elenchi})


@require_POST
@login_required
def orari_ordine_gara(request, tipo):
    """Save start time and duration of one list and compute the time of each of its rows."""
    if not request.user.is_superuser:
        raise PermissionDenied
    if tipo not in ordine_gara.TIPI:
        raise Http404
    form = OrariGaraForm(request.POST, prefix=tipo)
    if not form.is_valid():
        return _render_genera_ordine_gara(request, GeneraOrdineGaraForm(), form)
    ordine_gara.aggiungi_orari(tipo, **form.cleaned_data)
    messages.success(request, "Orari salvati.")
    return redirect('genera_ordine_gara')


@require_POST
@login_required
def azzera_orari_ordine_gara(request, tipo):
    if not request.user.is_superuser:
        raise PermissionDenied
    if tipo not in ordine_gara.TIPI:
        raise Http404
    ordine_gara.azzera_orari(tipo)
    messages.success(request, "Orari azzerati.")
    return redirect('genera_ordine_gara')


@require_POST
@login_required
def pedana_ordine_gara(request):
    """Calculate, for both lists, the time each row must be at the location."""
    if not request.user.is_superuser:
        raise PermissionDenied
    ordine_gara.calcola_orari_pedana()
    messages.success(request, "Orari pedana prova calcolati.")
    return redirect('genera_ordine_gara')


@login_required
def genera_ordine_gara(request):
    """Superusers choose categorie, livelli and tipo; the running order is generated from them."""
    if not request.user.is_superuser:
        raise PermissionDenied
    form = GeneraOrdineGaraForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        dati = form.cleaned_data
        ordine_gara.salva(dati['tipo'], dati['categorie'], dati['livelli'], form.righe)
        messages.success(request, "Ordine di gara generato.")
        return redirect('ordine_gara', tipo=dati['tipo'])
    return _render_genera_ordine_gara(request, form)


@login_required
def modifica_ordine_gara(request, tipo):
    """The generated running order, where rows can be reordered and their apparatus changed."""
    if not request.user.is_superuser:
        raise PermissionDenied
    if tipo not in ordine_gara.TIPI:
        raise Http404
    return _render_ordine_gara(request, tipo, AggiungiRigaForm(tipo))


@require_POST
@login_required
def aggiungi_ordine_gara(request, tipo):
    """Insert one athlete or squadra in a chosen position of the running order."""
    if not request.user.is_superuser:
        raise PermissionDenied
    if tipo not in ordine_gara.TIPI:
        raise Http404
    with transaction.atomic():
        form = AggiungiRigaForm(tipo, request.POST)
        if not form.is_valid():
            return _render_ordine_gara(request, tipo, form)
        riga = ordine_gara.inserisci(tipo, **form.cleaned_data)
    messages.success(request, f"Riga inserita alla posizione {riga.ordine}.")
    return redirect('ordine_gara', tipo=tipo)


def _render_ordine_gara(request, tipo, form):
    righe = ordine_gara.elenco(tipo).select_related(
        'attrezzo',
        'atleta__societa', 'atleta__categoria', 'atleta__livello',
        'squadra__societa', 'squadra__categoria', 'squadra__livello',
    ).prefetch_related('atleta__esercizi__attrezzo', 'squadra__esercizi__attrezzo')
    voci = []
    for riga in righe:
        partecipante = riga.atleta or riga.squadra
        scelte = sorted(
            (e.attrezzo for e in partecipante.esercizi.all() if e.attrezzo.is_active and e.attrezzo.tipo == tipo),
            key=ordine_gara.chiave_attrezzo,
        )
        if riga.attrezzo and riga.attrezzo not in scelte:  # deactivated after being assigned
            scelte.append(riga.attrezzo)
        voci.append({'riga': riga, 'partecipante': partecipante, 'scelte': scelte})
    return render(request, 'anagrafiche/ordine_gara.html', {'tipo': tipo, 'voci': voci, 'form': form})


def _orari_pedana(tipo):
    return {
        pk: orario.strftime('%H:%M:%S') if orario else ''
        for pk, orario in ordine_gara.elenco(tipo).values_list('pk', 'orario_pedana')
    }


@require_POST
@login_required
def riordina_ordine_gara(request, tipo):
    if not request.user.is_superuser:
        raise PermissionDenied
    if tipo not in ordine_gara.TIPI:
        raise Http404
    try:
        ids = [int(pk) for pk in json.loads(request.body)['ids']]
    except (ValueError, TypeError, KeyError):
        return JsonResponse({'errore': "Richiesta non valida."}, status=400)
    with transaction.atomic():
        righe = {r.pk: r for r in ordine_gara.elenco(tipo).select_for_update()}
        if len(ids) != len(righe) or set(ids) != righe.keys():
            return JsonResponse({'errore': "L'elenco è cambiato: ricarica la pagina."}, status=409)
        for posizione, pk in enumerate(ids, start=1):
            righe[pk].ordine = posizione
        OrdineGara.objects.bulk_update(righe.values(), ['ordine'])
        orari = ordine_gara.ricalcola_orari(tipo)
    return JsonResponse({'orari': orari, 'pedana': _orari_pedana(tipo)})


@require_POST
@login_required
def attrezzo_ordine_gara(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    riga = get_object_or_404(OrdineGara, pk=pk)
    tipo = Attrezzo.TIPO_ATLETA if riga.atleta_id else Attrezzo.TIPO_SQUADRA
    try:
        attrezzo_id = int(json.loads(request.body)['attrezzo'])
    except (ValueError, TypeError, KeyError):
        return JsonResponse({'errore': "Richiesta non valida."}, status=400)
    partecipante = riga.atleta or riga.squadra
    attrezzo = Attrezzo.objects.filter(
        pk=attrezzo_id, tipo=tipo, is_active=True,
        pk__in=partecipante.esercizi.values('attrezzo_id'),
    ).first()
    if attrezzo is None:
        return JsonResponse({'errore': "Attrezzo non valido."}, status=400)
    modificate = ordine_gara.cambia_attrezzo(riga, attrezzo)
    return JsonResponse({'righe': [{'id': r.pk, 'attrezzo': r.attrezzo_id} for r in modificate]})


@require_POST
@login_required
def elimina_ordine_gara(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    with transaction.atomic():
        riga = get_object_or_404(OrdineGara, pk=pk)
        tipo = Attrezzo.TIPO_ATLETA if riga.atleta_id else Attrezzo.TIPO_SQUADRA
        riga.delete()
        # Close the gap left in the numbering.
        rimaste = list(ordine_gara.elenco(tipo).select_for_update())
        for posizione, altra in enumerate(rimaste, start=1):
            altra.ordine = posizione
        OrdineGara.objects.bulk_update(rimaste, ['ordine'])
        orari = ordine_gara.ricalcola_orari(tipo)
    return JsonResponse({'orari': orari, 'pedana': _orari_pedana(tipo)})


@require_POST
@login_required
def svuota_ordine_gara(request):
    """Delete the whole running order, both individuals and squadre."""
    if not request.user.is_superuser:
        raise PermissionDenied
    with transaction.atomic():
        OrdineGara.objects.all().delete()
        OrarioGara.objects.all().delete()
    messages.success(request, "Ordine di gara eliminato.")
    return redirect('genera_ordine_gara')


def _voci_ordine_gara():
    """The rows of both lists by orario di gara, each with its athlete or squadra."""
    righe = (
        ordine_gara.per_orario()
        .select_related(
            'attrezzo',
            'atleta__societa', 'atleta__categoria', 'atleta__livello',
            'squadra__societa', 'squadra__categoria', 'squadra__livello',
        )
        .prefetch_related(Prefetch('squadra__atleti', queryset=Atleta.objects.order_by('cognome', 'nome')))
    )
    return [{'riga': riga, 'partecipante': riga.atleta or riga.squadra} for riga in righe]


@login_required
def elenco_ordine_gara(request):
    """Read-only running order for every logged-in user: individuali and squadre by orario di gara."""
    voci = _voci_ordine_gara()
    if request.user.is_superuser:
        file_audio = ordine_gara_zip.musiche()
        for voce in voci:
            voce['musica'] = bool(ordine_gara_zip.musica_di(voce['riga'], file_audio))
    return render(request, 'anagrafiche/elenco_ordine_gara.html', {
        'voci': voci,
        'con_musica': any(voce.get('musica') for voce in voci),
    })


@login_required
def pdf_ordine_gara(request):
    """The running order of elenco_ordine_gara as a PDF to print."""
    risposta = HttpResponse(ordine_gara_pdf.genera(_voci_ordine_gara()), content_type='application/pdf')
    risposta['Content-Disposition'] = 'inline; filename="ordine-gara.pdf"'
    return risposta


@login_required
def zip_ordine_gara(request):
    """Download the music of the whole running order as a ZIP (superusers only)."""
    if not request.user.is_superuser:
        raise PermissionDenied
    flusso = ordine_gara_zip.genera(_voci_ordine_gara())
    try:
        # Read the first file before answering, so that a Dropbox problem can still be reported.
        primo = next(flusso)
    except (DropboxNonAutorizzato, AuthError):
        messages.error(request, "Impossibile scaricare le musiche: autorizza di nuovo Dropbox.")
        return redirect('elenco_ordine_gara')
    risposta = StreamingHttpResponse(itertools.chain([primo], flusso), content_type='application/zip')
    risposta['Content-Disposition'] = 'attachment; filename="musiche-ordine-gara.zip"'
    return risposta


@login_required
def audio_ordine_gara(request, pk):
    """Redirect to the music of one row of the running order (superusers only).

    The file URL is asked to the storage only when played: with Dropbox each one is an API call.
    """
    if not request.user.is_superuser:
        raise PermissionDenied
    riga = get_object_or_404(OrdineGara, pk=pk)
    modello, campo = (Esercizio, 'atleta') if riga.atleta_id else (EsercizioSquadra, 'squadra')
    esercizio = modello.objects.filter(
        attrezzo_id=riga.attrezzo_id, **{f'{campo}_id': getattr(riga, f'{campo}_id')},
    ).first()
    url = esercizio.audio.url if esercizio and esercizio.audio else ''
    if not url:
        raise Http404("Musica non disponibile.")
    return redirect(url)


@login_required
def report_premiazioni(request):
    """Superusers see how many medals and cups to buy, per categoria and livello."""
    if not request.user.is_superuser:
        raise PermissionDenied
    form = PremiazioniForm(request.GET or None)
    if form.is_bound:
        form.is_valid()
    sezioni = []
    for tipo, titolo, premio, posti in [
        (Attrezzo.TIPO_ATLETA, "Individuali", "Medaglie", ["Oro", "Argento", "Bronzo"]),
        (Attrezzo.TIPO_SQUADRA, "Squadre", "Coppe", ["1° posto", "2° posto", "3° posto"]),
    ]:
        sezioni.append({
            'titolo': titolo, 'premio': premio, 'posti': posti,
            'campi': [form[f'{tipo}_{posto}'] for posto in (1, 2, 3)],
            **premiazioni.riepilogo(tipo, form.extra(tipo)),
        })
    for sezione in sezioni:
        sezione['acquisto'] = list(zip(sezione['posti'], sezione['totali']))
    return render(request, 'anagrafiche/report_premiazioni.html', {'sezioni': sezioni})
