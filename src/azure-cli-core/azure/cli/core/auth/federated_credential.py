# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

"""Get GitHub Actions OIDC ID tokens for `az login --federated-credential-provider` in public Azure.

The token is requested on demand rather than passed in once, while the GitHub Actions OIDC endpoint remains available.
"""

import os
import threading

from knack.log import get_logger
from requests.auth import AuthBase
from requests.exceptions import RequestException

from azure.cli.core.azclierror import (
    ArgumentUsageError, AzCLIError, AzureConnectionError, AzureResponseError, ClientRequestError,
    InvalidArgumentValueError, ValidationError)

from .constants import FEDERATED_CREDENTIAL_PROVIDER_GITHUB as PROVIDER_GITHUB
from .constants import FEDERATED_CREDENTIAL_PROVIDERS as PROVIDERS

logger = get_logger(__name__)

# MSAL may invoke the client_assertion callback from multiple threads, so token requests are serialized.
_federated_id_token_lock = threading.Lock()

# (connect, read) timeouts in seconds for OIDC ID token requests, so a network stall fails fast instead of
# hanging token acquisition on a long-running CI job.
_OIDC_HTTP_TIMEOUT = (10, 30)

# A refresh can happen in the middle of a long-running job, so transient failures are retried.
_OIDC_RETRY_DELAYS = (1, 2)  # seconds to wait before the 2nd and 3rd attempts
_OIDC_RETRY_STATUS_CODES = (429, 500, 502, 503, 504)

# Must match the audience of the app's federated identity credential in public Azure.
_GITHUB_AUDIENCE = 'api://AzureADTokenExchange'

_GITHUB_DISPLAY_NAME = 'GitHub Actions'
_GITHUB_REQUEST_URL_ENV = 'ACTIONS_ID_TOKEN_REQUEST_URL'
_GITHUB_REQUEST_TOKEN_ENV = 'ACTIONS_ID_TOKEN_REQUEST_TOKEN'

_PUBLIC_AUTHORITY_HOSTS = (
    'login.microsoftonline.com', 'login.windows.net', 'login.microsoft.com', 'sts.windows.net')


def check_federated_credential_authority(authority):
    """Reject non-public authorities before constructing MSAL or invoking the provider."""
    from urllib.parse import urlsplit
    try:
        endpoint = urlsplit(authority)
        supported = (endpoint.scheme == 'https' and endpoint.hostname in _PUBLIC_AUTHORITY_HOSTS and
                     endpoint.port in (None, 443) and endpoint.path in ('', '/') and
                     not (endpoint.username or endpoint.password or endpoint.query or endpoint.fragment))
    except ValueError:
        supported = False
    if not supported:
        raise ArgumentUsageError("'--federated-credential-provider' is only supported in public Azure (AzureCloud). "
                                 "Sovereign and custom authorities are not supported.")


def get_federated_id_token(provider):
    """Request an OIDC ID token from GitHub Actions.

    Used as MSAL's client_assertion callback when an access token cannot be served from cache.
    GitHub may return a still-valid ID token. Only the public Azure audience is supported.
    """
    try:
        with _federated_id_token_lock:
            if provider == PROVIDER_GITHUB:
                return _get_id_token_github()
        raise _unknown_provider_error(provider)
    except AzCLIError as ex:
        raise FederatedCredentialError(ex.error_msg) from None


class FederatedCredentialError(ClientRequestError, RequestException):  # pylint: disable=too-many-ancestors
    """The ID token request failed while getting a new access token.

    MSAL refreshes an access token early when Entra returns refresh_in, and only falls back to the still-valid cached
    token if the refresh raises a requests.RequestException. Deriving from it lets MSAL use the cached token. With no
    cached token, the error is reported as a ClientRequestError.
    """


def check_federated_credential_provider(provider):
    """Raise a ValidationError if the provider's environment variables are missing or can't be used. Sends no request.

    Called at login. MSAL can answer the login from an access token it already has for the service principal
    without calling the provider. Without this check, a missing variable would only show up when that cached
    token expires, partway through the job.
    """
    if provider == PROVIDER_GITHUB:
        _read_github_env()
    else:
        raise _unknown_provider_error(provider)


def _unknown_provider_error(provider):
    return InvalidArgumentValueError(
        f"Unknown federated credential provider '{provider}'. Supported values: {', '.join(PROVIDERS)}.")


def _require_env(provider, names, hint):
    """Return the values of the environment variables in names.

    Raise a ValidationError listing any that are missing.
    """
    values = [os.environ.get(name) for name in names]
    missing = [name for name, value in zip(names, values) if not value]
    if missing:
        raise ValidationError("'--federated-credential-provider {}' requires environment variable(s): {}. {}"
                              .format(provider, ', '.join(missing), hint))
    return values


def _require_https(name, url, hint):
    """Validate the HTTPS endpoint without exposing its value in parsing errors."""
    from urllib.parse import urlsplit
    try:
        endpoint = urlsplit(url)
        valid = (endpoint.scheme == 'https' and endpoint.hostname and endpoint.port != 0 and
                 not (endpoint.username or endpoint.password or endpoint.fragment) and
                 not any(ord(char) <= 32 or ord(char) == 127 for char in url))
    except ValueError:
        valid = False
    if not valid:
        raise ValidationError(f"{name} isn't an https:// URL, so Azure CLI won't send the request token to it. {hint}")


def _clean_request_token(name, token):
    """Return the CI system's bearer token without surrounding whitespace.

    Raise a ValidationError if it can't be sent in a header. The error never includes the token, because HTTP libraries
    quote the whole header value in their own errors.
    """
    token = token.strip()
    if not token or '\r' in token or '\n' in token:
        raise ValidationError(f"{name} is empty or contains a line break, so Azure CLI can't send it. "
                              "Check how the variable is set.")
    if any(not 33 <= ord(char) <= 126 for char in token):
        raise ValidationError(f"{name} contains invalid bearer token characters. Check how the variable is set.")
    return token


def _send_with_retries(display_name, method, url, headers, auth):
    """Send the ID token request, retrying timeouts, connection errors, 429 and 5xx responses.

    Returns the last response, or raises an AzureConnectionError or ClientRequestError if the provider can't be reached.
    """
    import time
    import requests
    delays = list(_OIDC_RETRY_DELAYS)
    while True:
        try:
            # Redirects aren't followed, so the bearer token is only ever sent to the validated HTTPS URL.
            response = method(url, headers=headers, auth=auth, timeout=_OIDC_HTTP_TIMEOUT, allow_redirects=False)
        except requests.exceptions.Timeout:
            if not delays:
                raise AzureConnectionError(
                    f'Timed out requesting an ID token from {display_name}. Please retry.') from None
            problem = 'timed out'
        except requests.exceptions.ConnectionError:
            if not delays:
                raise AzureConnectionError(f'Failed to reach the {display_name} OIDC endpoint. Please retry.') from None
            problem = 'connection failed'
        except requests.exceptions.RequestException:
            raise ClientRequestError(f'Failed to reach the {display_name} OIDC endpoint. Please retry.') from None
        else:
            if not delays or response.status_code not in _OIDC_RETRY_STATUS_CODES:
                return response
            problem = f'HTTP {response.status_code}'
            response.close()
        delay = delays.pop(0)
        logger.debug('ID token request to %s failed (%s). Retrying in %d seconds.', display_name, problem, delay)
        time.sleep(delay)


def _request_id_token(display_name, method, url, headers, auth, token_field):
    """Send an ID token request to the provider and return the token from the JSON response field."""
    response = _send_with_retries(display_name, method, url, headers, auth)
    try:
        # Do not include server-controlled reason phrases, bodies or request details in errors.
        if not 200 <= response.status_code < 300:
            raise AzureResponseError(f'Failed to retrieve an ID token from {display_name}: HTTP {response.status_code}')
        try:
            body = response.json()
        except ValueError:
            body = None
    finally:
        response.close()
    id_token = body.get(token_field) if isinstance(body, dict) else None
    if not isinstance(id_token, str) or not id_token.strip():
        raise AzureResponseError(f'{display_name} OIDC endpoint did not return an ID token.')
    # Never log the token value itself.
    logger.debug('Retrieved an ID token from %s.', display_name)
    return id_token


def _read_github_env():
    """Return the GitHub Actions ID token request URL and request token.

    Raise a ValidationError if they can't be used.

    GitHub only sets them when the workflow or job has the 'id-token: write' permission.
    """
    request_url, request_token = _require_env(
        PROVIDER_GITHUB,
        (_GITHUB_REQUEST_URL_ENV, _GITHUB_REQUEST_TOKEN_ENV),
        "Grant the workflow or job the 'id-token: write' permission.")
    _require_https(_GITHUB_REQUEST_URL_ENV, request_url,
                   "GitHub Actions sets this variable; check that the workflow doesn't override it.")
    return request_url, _clean_request_token(_GITHUB_REQUEST_TOKEN_ENV, request_token)


def _get_id_token_github():
    """Get an OIDC ID token from GitHub Actions.

    https://docs.github.com/en/actions/deployment/security-hardening-your-deployments/configuring-openid-connect-in-cloud-providers
    """
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    import requests

    request_url, request_token = _read_github_env()

    endpoint = urlsplit(request_url)
    query = [(key, value) for key, value in parse_qsl(endpoint.query, keep_blank_values=True) if key != 'audience']
    query.append(('audience', _GITHUB_AUDIENCE))
    url = urlunsplit(endpoint._replace(query=urlencode(query)))
    headers = {
        'Accept': 'application/json; api-version=2.0',
        'Content-Type': 'application/json'
    }
    return _request_id_token(_GITHUB_DISPLAY_NAME, requests.get, url, headers, _BearerAuth(request_token), 'value')


class _BearerAuth(AuthBase):  # pylint: disable=too-few-public-methods
    """Send the CI system's request token as a bearer token.

    Requests applies a matching or default .netrc entry when no auth handler is given, and that replaces an
    Authorization header set through headers=. An explicit handler keeps the bearer token.
    """

    def __init__(self, token):
        self._token = token

    def __call__(self, request):
        request.headers['Authorization'] = f'bearer {self._token}'
        return request
