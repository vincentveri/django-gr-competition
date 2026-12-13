"""Dropbox storage whose credentials live in the database (see DropboxToken)."""
import os
from datetime import timedelta, timezone as dt_timezone

from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from django.utils.deconstruct import deconstructible
from django.views.decorators.debug import sensitive_variables
from dropbox import Dropbox, DropboxOAuth2FlowNoRedirect
from dropbox.exceptions import AuthError
from storages.backends.dropbox import DropboxStorage
from storages.base import BaseStorage

# Renew a bit before the real expiry, so a token never expires in the middle of a request.
MARGINE_SCADENZA = timedelta(minutes=5)


class DropboxNonAutorizzato(ImproperlyConfigured):
    pass


def _credenziali_app():
    app_key, app_secret = os.getenv("DJANGO_APP_KEY"), os.getenv("DJANGO_APP_SECRET")
    if not app_key or not app_secret:
        raise DropboxNonAutorizzato("DJANGO_APP_KEY e DJANGO_APP_SECRET non sono impostate.")
    return app_key, app_secret


def _naive_utc(value):
    """The Dropbox SDK works with naive UTC datetimes."""
    return value.astimezone(dt_timezone.utc).replace(tzinfo=None) if value else None


def _aware_utc(value):
    return value.replace(tzinfo=dt_timezone.utc) if value else None


def flusso_oauth():
    app_key, app_secret = _credenziali_app()
    # "offline" makes Dropbox return a refresh token along with the short-lived access token.
    return DropboxOAuth2FlowNoRedirect(app_key, app_secret, token_access_type="offline")


@sensitive_variables()
def scambia_codice(codice):
    """Exchange a (single-use) authorization code for tokens and save them."""
    from .models import DropboxToken

    risultato = flusso_oauth().finish(codice)
    token, _ = DropboxToken.objects.update_or_create(
        pk=DropboxToken.PK,
        defaults={
            "access_token": risultato.access_token,
            "refresh_token": risultato.refresh_token or "",
            "expires_at": _aware_utc(risultato.expires_at),
        },
    )
    return token


@sensitive_variables()
def crea_client(timeout):
    """A Dropbox client using the saved token, renewing and saving it first if expired."""
    from .models import DropboxToken

    token = DropboxToken.objects.filter(pk=DropboxToken.PK).first()
    if token is None:
        raise DropboxNonAutorizzato("Dropbox non è autorizzato: inserisci il codice di autorizzazione.")
    app_key, app_secret = _credenziali_app()
    scaduto = token.expires_at is not None and token.expires_at <= timezone.now() + MARGINE_SCADENZA
    if scaduto and not token.refresh_token:
        raise DropboxNonAutorizzato("Il token Dropbox è scaduto: inserisci un nuovo codice di autorizzazione.")

    client = Dropbox(
        token.access_token,
        oauth2_refresh_token=token.refresh_token or None,
        oauth2_access_token_expiration=_naive_utc(token.expires_at),
        app_key=app_key,
        app_secret=app_secret,
        timeout=timeout,
    )
    if scaduto:
        client.refresh_access_token()
        # The SDK has no public getter for the renewed token.
        token.access_token = client._oauth2_access_token
        token.expires_at = _aware_utc(client._oauth2_access_token_expiration)
        token.save(update_fields=["access_token", "expires_at", "updated_at"])
    return client


@deconstructible
class DatabaseTokenDropboxStorage(DropboxStorage):
    def __init__(self, **settings):
        # Skip DropboxStorage.__init__: it requires a fixed token and builds the client once.
        BaseStorage.__init__(self, **settings)

    @property
    def client(self):
        return crea_client(self.timeout)

    def url(self, name):
        # A missing or revoked token must not break the pages that only link to the files.
        try:
            return super().url(name)
        except (DropboxNonAutorizzato, AuthError):
            return ""
