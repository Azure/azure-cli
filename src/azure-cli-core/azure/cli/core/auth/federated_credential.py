# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

"""Get OIDC ID tokens from CI/CD providers for `az login --federated-credential-provider`.

The token is fetched on demand rather than passed in once, so long-running jobs can keep getting new access tokens
after the first ID token expires.
"""

import os
import threading

from knack.log import get_logger
from knack.util import CLIError

logger = get_logger(__name__)

PROVIDER_GITHUB = 'github'
PROVIDER_AZURE_PIPELINES = 'azure-pipelines'
PROVIDERS = (PROVIDER_GITHUB, PROVIDER_AZURE_PIPELINES)

# MSAL may invoke the client_assertion callback from multiple threads, so token requests are serialized.
_federated_id_token_lock = threading.Lock()

# (connect, read) timeouts in seconds for OIDC ID token requests, so a network stall fails fast instead of
# hanging token acquisition on a long-running CI job.
_OIDC_HTTP_TIMEOUT = (10, 30)

# A refresh can happen in the middle of a long-running job, so transient failures are retried.
_OIDC_RETRY_DELAYS = (1, 2)  # seconds to wait before the 2nd and 3rd attempts
_OIDC_RETRY_STATUS_CODES = (429, 500, 502, 503, 504)

# Audience to request from GitHub Actions. It must match the audience of the app's federated identity credential,
# and Microsoft Entra's default differs per cloud. Keyed by the cloud's login server; the extra host for each cloud
# is an alias MSAL also recognizes. Other clouds use the public cloud audience.
# https://learn.microsoft.com/entra/workload-id/workload-identity-federation-config-app-trust-managed-identity
_PUBLIC_CLOUD_AUDIENCE = 'api://AzureADTokenExchange'
_SOVEREIGN_CLOUD_AUDIENCES = {
    'login.microsoftonline.us': 'api://AzureADTokenExchangeUSGov',
    'login.usgovcloudapi.net': 'api://AzureADTokenExchangeUSGov',
    'login.chinacloudapi.cn': 'api://AzureADTokenExchangeChina',
    'login.partner.microsoftonline.cn': 'api://AzureADTokenExchangeChina',
}

_GITHUB_DISPLAY_NAME = 'GitHub Actions'
_GITHUB_REQUEST_URL_ENV = 'ACTIONS_ID_TOKEN_REQUEST_URL'
_GITHUB_REQUEST_TOKEN_ENV = 'ACTIONS_ID_TOKEN_REQUEST_TOKEN'

_ADO_DISPLAY_NAME = 'Azure Pipelines'
# Predefined variable System.OidcRequestUri.
_ADO_REQUEST_URL_ENV = 'SYSTEM_OIDCREQUESTURI'
# Predefined variable System.AccessToken. It's a secret, so YAML pipelines must map it into the step's env.
_ADO_REQUEST_TOKEN_ENV = 'SYSTEM_ACCESSTOKEN'
# Set by the AzureCLI@2 and AzureCLI@3 tasks to the ID of the service connection the task runs with.
_ADO_SERVICE_CONNECTION_ENV = 'AZURESUBSCRIPTION_SERVICE_CONNECTION_ID'
_ADO_DEFAULT_API_VERSION = '7.1'


def get_federated_id_token(provider, audience=None):
    """Get a fresh OIDC ID token from a CI/CD provider.

    Used as MSAL's client_assertion callback for `az login --federated-credential-provider`, so MSAL can get a new
    ID token whenever it needs a new access token. audience is required for GitHub Actions (see get_github_audience);
    Azure Pipelines sets the token's audience itself.
    """
    with _federated_id_token_lock:
        if provider == PROVIDER_GITHUB:
            return _get_id_token_github(audience)
        if provider == PROVIDER_AZURE_PIPELINES:
            return _get_id_token_azure_pipelines()
    raise CLIError(f"Unknown federated credential provider '{provider}'. Supported values: {', '.join(PROVIDERS)}.")


def get_github_audience(login_endpoint):
    """Return the audience to request from GitHub Actions for the cloud with this login endpoint."""
    from urllib.parse import urlsplit
    host = (urlsplit(login_endpoint or '').hostname or '').lower()
    return _SOVEREIGN_CLOUD_AUDIENCES.get(host, _PUBLIC_CLOUD_AUDIENCE)


def _require_env(provider, names, hint):
    """Return the values of the environment variables in names, or raise a CLIError listing any that are missing."""
    values = [os.environ.get(name) for name in names]
    missing = [name for name, value in zip(names, values) if not value]
    if missing:
        raise CLIError("'--federated-credential-provider {}' requires environment variable(s): {}. {}"
                       .format(provider, ', '.join(missing), hint))
    return values


def _require_https(name, url, hint):
    """Raise a CLIError unless url uses HTTPS. The request carries the CI system's bearer token."""
    from urllib.parse import urlsplit
    if urlsplit(url).scheme != 'https':
        raise CLIError(f"{name} isn't an https:// URL, so Azure CLI won't send the request token to it. {hint}")


def _clean_request_token(name, token):
    """Return the CI system's bearer token without surrounding whitespace.

    Raise a CLIError if it can't be sent in a header. The error never includes the token, because HTTP libraries
    quote the whole header value in their own errors.
    """
    token = token.strip()
    if not token or '\r' in token or '\n' in token:
        raise CLIError(f"{name} is empty or contains a line break, so Azure CLI can't send it. "
                       "Check how the variable is set.")
    return token


def _send_with_retries(display_name, method, url, headers):
    """Send the ID token request, retrying timeouts, connection errors, 429 and 5xx responses.

    Returns the last response, or raises a CLIError if the provider can't be reached.
    """
    import time
    import requests
    delays = list(_OIDC_RETRY_DELAYS)
    while True:
        try:
            # Redirects aren't followed, so the bearer token is only ever sent to the validated HTTPS URL.
            response = method(url, headers=headers, timeout=_OIDC_HTTP_TIMEOUT, allow_redirects=False)
        except requests.exceptions.Timeout:
            if not delays:
                raise CLIError(f'Timed out requesting an ID token from {display_name}. Please retry.')
            problem = 'timed out'
        except requests.exceptions.ConnectionError as ex:
            if not delays:
                raise CLIError(f'Failed to reach the {display_name} OIDC endpoint: {ex}')
            problem = 'connection failed'
        except requests.exceptions.RequestException as ex:
            raise CLIError(f'Failed to reach the {display_name} OIDC endpoint: {ex}')
        else:
            if not delays or response.status_code not in _OIDC_RETRY_STATUS_CODES:
                return response
            problem = f'{response.status_code} {response.reason}'
        delay = delays.pop(0)
        logger.debug('ID token request to %s failed (%s). Retrying in %d seconds.', display_name, problem, delay)
        time.sleep(delay)


def _request_id_token(display_name, method, url, headers, token_field):
    """Send an ID token request to the provider and return the token from the JSON response field."""
    response = _send_with_retries(display_name, method, url, headers)
    # Anything other than 2xx fails, including a 3xx redirect.
    if not 200 <= response.status_code < 300:
        raise CLIError(f'Failed to retrieve an ID token from {display_name}: '
                       f'{response.status_code} {response.reason}')
    try:
        body = response.json()
    except ValueError:
        body = None
    id_token = body.get(token_field) if isinstance(body, dict) else None
    if not id_token:
        raise CLIError(f'{display_name} OIDC endpoint did not return an ID token.')
    # Never log the token value itself.
    logger.debug('Retrieved a fresh ID token from %s.', display_name)
    return id_token


def _get_id_token_github(audience):
    """Get an OIDC ID token from GitHub Actions.

    GitHub only sets the request URL and token when the workflow or job has the 'id-token: write' permission.
    https://docs.github.com/en/actions/deployment/security-hardening-your-deployments/configuring-openid-connect-in-cloud-providers
    """
    from urllib.parse import quote
    import requests

    request_url, request_token = _require_env(
        PROVIDER_GITHUB,
        (_GITHUB_REQUEST_URL_ENV, _GITHUB_REQUEST_TOKEN_ENV),
        "Grant the workflow or job the 'id-token: write' permission.")
    _require_https(_GITHUB_REQUEST_URL_ENV, request_url,
                   "GitHub Actions sets this variable; check that the workflow doesn't override it.")
    request_token = _clean_request_token(_GITHUB_REQUEST_TOKEN_ENV, request_token)

    # The request URL normally already has a query string (api-version), so append with the right separator.
    separator = '&' if '?' in request_url else '?'
    url = f"{request_url}{separator}audience={quote(audience, safe='')}"
    headers = {
        'Authorization': f'bearer {request_token}',
        'Accept': 'application/json; api-version=2.0',
        'Content-Type': 'application/json'
    }
    return _request_id_token(_GITHUB_DISPLAY_NAME, requests.get, url, headers, 'value')


def _get_id_token_azure_pipelines():
    """Get an OIDC ID token for a service connection from Azure Pipelines.

    Calls the pipeline's oidctoken API, authenticated with System.AccessToken. The API has no audience parameter.
    Inputs come from the environment:

    - SYSTEM_OIDCREQUESTURI: predefined variable System.OidcRequestUri
    - SYSTEM_ACCESSTOKEN: predefined variable System.AccessToken, which YAML pipelines must map into the step's env
    - AZURESUBSCRIPTION_SERVICE_CONNECTION_ID: set by the AzureCLI@2 and AzureCLI@3 tasks

    https://learn.microsoft.com/azure/devops/pipelines/build/variables
    https://learn.microsoft.com/rest/api/azure/devops/distributedtask/oidctoken/create
    """
    from urllib.parse import quote, parse_qsl, urlencode, urlsplit
    import requests

    request_url, request_token, service_connection_id = _require_env(
        PROVIDER_AZURE_PIPELINES,
        (_ADO_REQUEST_URL_ENV, _ADO_REQUEST_TOKEN_ENV, _ADO_SERVICE_CONNECTION_ENV),
        "Map System.AccessToken into the step's env as SYSTEM_ACCESSTOKEN, and run az in an AzureCLI@2 or "
        "AzureCLI@3 task, which sets AZURESUBSCRIPTION_SERVICE_CONNECTION_ID.")
    _require_https(_ADO_REQUEST_URL_ENV, request_url,
                   "Azure Pipelines sets this variable; check that the pipeline doesn't override it.")
    request_token = _clean_request_token(_ADO_REQUEST_TOKEN_ENV, request_token)

    parts = urlsplit(request_url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key != 'serviceConnectionId']
    if not any(key == 'api-version' for key, _ in query):
        query.append(('api-version', _ADO_DEFAULT_API_VERSION))
    query.append(('serviceConnectionId', service_connection_id))
    url = parts._replace(path=parts.path.rstrip('/'), query=urlencode(query, quote_via=quote)).geturl()
    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'bearer {request_token}',
        # Prevents the service from responding with a redirect HTTP status code.
        'X-TFS-FedAuthRedirect': 'Suppress',
    }
    return _request_id_token(_ADO_DISPLAY_NAME, requests.post, url, headers, 'oidcToken')
