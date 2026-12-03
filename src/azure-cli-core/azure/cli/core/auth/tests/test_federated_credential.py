# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import unittest
from unittest import mock

from azure.cli.core.auth.federated_credential import get_federated_id_token, get_github_audience
from knack.util import CLIError

PUBLIC_AUDIENCE = 'api://AzureADTokenExchange'

GITHUB_ENV = {
    'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://github.example/token',
    'ACTIONS_ID_TOKEN_REQUEST_TOKEN': 'request_token'
}

AZURE_PIPELINES_ENV = {
    'SYSTEM_OIDCREQUESTURI': 'https://vstoken.dev.azure.com/org/',
    'SYSTEM_ACCESSTOKEN': 'system_access_token',
    'AZURESUBSCRIPTION_SERVICE_CONNECTION_ID': 'sc-guid'
}


class TestFederatedCredential(unittest.TestCase):
    """Tests for the OIDC ID token callback used by 'az login --federated-credential-provider'."""

    @mock.patch.dict(os.environ, {**GITHUB_ENV, 'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://github.example/token?foo=bar'},
                     clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'})

        token = get_federated_id_token('github', PUBLIC_AUDIENCE)

        assert token == 'fresh_id_token'
        # The audience is appended to the GitHub request URL, and the request token is used as bearer.
        called_url = get_mock.call_args.args[0]
        assert called_url == 'https://github.example/token?foo=bar&audience=api%3A%2F%2FAzureADTokenExchange'
        assert get_mock.call_args.kwargs['headers']['Authorization'] == 'bearer request_token'
        # A timeout is always passed so a network stall fails fast instead of hanging the CI job.
        assert get_mock.call_args.kwargs['timeout'] is not None
        # Redirects aren't followed, so the bearer token can't be forwarded to another URL.
        assert get_mock.call_args.kwargs['allow_redirects'] is False

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_sovereign_audience(self, get_mock):
        # When the request URL has no query string, the audience is appended with '?'.
        get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'})

        get_federated_id_token('github', 'api://AzureADTokenExchangeUSGov')

        called_url = get_mock.call_args.args[0]
        assert called_url == 'https://github.example/token?audience=api%3A%2F%2FAzureADTokenExchangeUSGov'

    @mock.patch.dict(os.environ, {**GITHUB_ENV, 'ACTIONS_ID_TOKEN_REQUEST_TOKEN': ' request_token\n'}, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_strips_request_token(self, get_mock):
        # A trailing newline, e.g. from a value read from a file, would otherwise make the header invalid.
        get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'})

        get_federated_id_token('github', PUBLIC_AUDIENCE)

        assert get_mock.call_args.kwargs['headers']['Authorization'] == 'bearer request_token'

    @mock.patch.dict(os.environ, {}, clear=True)
    def test_get_federated_id_token_github_missing_id_token_permission(self):
        # Without 'id-token: write', GitHub doesn't set the request env vars; the error should say so.
        with self.assertRaisesRegex(CLIError, "'--federated-credential-provider github' requires .*id-token: write"):
            get_federated_id_token('github', PUBLIC_AUDIENCE)

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_timeout(self, get_mock, sleep_mock):
        import requests
        get_mock.side_effect = requests.exceptions.Timeout()
        with self.assertRaisesRegex(CLIError, 'Timed out requesting an ID token from GitHub Actions'):
            get_federated_id_token('github', PUBLIC_AUDIENCE)
        # 3 attempts, waiting 1s and then 2s between them.
        assert get_mock.call_count == 3
        assert [c.args[0] for c in sleep_mock.call_args_list] == [1, 2]

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_retries_transient_failures(self, get_mock, sleep_mock):
        import requests
        get_mock.side_effect = [
            requests.exceptions.ConnectionError('connection reset'),
            mock.MagicMock(status_code=503, reason='Service Unavailable'),
            mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'}),
        ]

        assert get_federated_id_token('github', PUBLIC_AUDIENCE) == 'fresh_id_token'
        assert get_mock.call_count == 3
        assert [c.args[0] for c in sleep_mock.call_args_list] == [1, 2]

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_gives_up_on_persistent_5xx(self, get_mock, sleep_mock):
        get_mock.return_value = mock.MagicMock(status_code=503, reason='Service Unavailable')
        with self.assertRaisesRegex(CLIError, 'Failed to retrieve an ID token from GitHub Actions: '
                                              '503 Service Unavailable'):
            get_federated_id_token('github', PUBLIC_AUDIENCE)
        assert get_mock.call_count == 3

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_http_error(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=403, reason='Forbidden')
        with self.assertRaisesRegex(CLIError, 'Failed to retrieve an ID token from GitHub Actions: 403 Forbidden'):
            get_federated_id_token('github', PUBLIC_AUDIENCE)
        # Client errors won't succeed on retry, so they fail straight away.
        get_mock.assert_called_once()

    @mock.patch.dict(os.environ, {**GITHUB_ENV, 'ACTIONS_ID_TOKEN_REQUEST_URL': 'http://github.example/token'},
                     clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_rejects_http_url(self, get_mock):
        # The request carries the CI bearer token, so it's never sent over plain HTTP.
        with self.assertRaisesRegex(CLIError, "ACTIONS_ID_TOKEN_REQUEST_URL isn't an https:// URL, so Azure CLI "
                                              "won't send the request token to it. GitHub Actions sets this"):
            get_federated_id_token('github', PUBLIC_AUDIENCE)
        get_mock.assert_not_called()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_redirect_fails(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=302, reason='Found',
                                               headers={'Location': 'http://elsewhere.example/'})
        with self.assertRaisesRegex(CLIError, 'Failed to retrieve an ID token from GitHub Actions: 302 Found'):
            get_federated_id_token('github', PUBLIC_AUDIENCE)
        get_mock.assert_called_once()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_invalid_json(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=200, json=mock.MagicMock(side_effect=ValueError('not json')))
        with self.assertRaisesRegex(CLIError, 'did not return an ID token'):
            get_federated_id_token('github', PUBLIC_AUDIENCE)

    @mock.patch.dict(os.environ, AZURE_PIPELINES_ENV, clear=True)
    @mock.patch('requests.post')
    def test_get_federated_id_token_azure_pipelines(self, post_mock):
        post_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'oidcToken': 'ado_id_token'})

        token = get_federated_id_token('azure-pipelines')

        assert token == 'ado_id_token'
        # Trailing slash on the request URI is trimmed; api-version and service connection are appended.
        # The oidctoken API has no audience parameter, so none is sent.
        called_url = post_mock.call_args.args[0]
        assert called_url == 'https://vstoken.dev.azure.com/org?api-version=7.1&serviceConnectionId=sc-guid'
        headers = post_mock.call_args.kwargs['headers']
        assert headers['Authorization'] == 'bearer system_access_token'
        assert headers['X-TFS-FedAuthRedirect'] == 'Suppress'
        assert post_mock.call_args.kwargs['allow_redirects'] is False

    @mock.patch.dict(os.environ, AZURE_PIPELINES_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.post')
    def test_get_federated_id_token_azure_pipelines_retries_429(self, post_mock, sleep_mock):
        post_mock.side_effect = [
            mock.MagicMock(status_code=429, reason='Too Many Requests'),
            mock.MagicMock(status_code=200, json=lambda: {'oidcToken': 'ado_id_token'}),
        ]

        assert get_federated_id_token('azure-pipelines') == 'ado_id_token'
        assert post_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    @mock.patch.dict(os.environ, {**AZURE_PIPELINES_ENV,
                                  'SYSTEM_OIDCREQUESTURI': 'https://vstoken.dev.azure.com/org/?api-version=7.1'},
                     clear=True)
    @mock.patch('requests.post')
    def test_get_federated_id_token_azure_pipelines_existing_query(self, post_mock):
        post_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'oidcToken': 'ado_id_token'})

        get_federated_id_token('azure-pipelines')

        # The existing api-version is kept rather than added twice.
        called_url = post_mock.call_args.args[0]
        assert called_url == 'https://vstoken.dev.azure.com/org?api-version=7.1&serviceConnectionId=sc-guid'

    @mock.patch.dict(os.environ, {**AZURE_PIPELINES_ENV, 'SYSTEM_OIDCREQUESTURI': 'http://vstoken.dev.azure.com/org/'},
                     clear=True)
    @mock.patch('requests.post')
    def test_get_federated_id_token_azure_pipelines_rejects_http_url(self, post_mock):
        with self.assertRaisesRegex(CLIError, "SYSTEM_OIDCREQUESTURI isn't an https:// URL, so Azure CLI "
                                              "won't send the request token to it. Azure Pipelines sets this"):
            get_federated_id_token('azure-pipelines')
        post_mock.assert_not_called()

    @mock.patch.dict(os.environ, {**AZURE_PIPELINES_ENV, 'SYSTEM_ACCESSTOKEN': 'secret_token\r\nx'}, clear=True)
    @mock.patch('requests.post')
    def test_get_federated_id_token_azure_pipelines_rejects_token_with_line_break(self, post_mock):
        # The error names the variable but never includes the token, and no request is sent.
        with self.assertRaisesRegex(CLIError, "SYSTEM_ACCESSTOKEN is empty or contains a line break") as cm:
            get_federated_id_token('azure-pipelines')
        assert 'secret_token' not in str(cm.exception)
        post_mock.assert_not_called()

    @mock.patch.dict(os.environ, {}, clear=True)
    def test_get_federated_id_token_azure_pipelines_missing_env(self):
        # The error lists every variable that is missing.
        with self.assertRaisesRegex(CLIError, "'--federated-credential-provider azure-pipelines' requires environment "
                                              "variable\\(s\\): SYSTEM_OIDCREQUESTURI, SYSTEM_ACCESSTOKEN, "
                                              "AZURESUBSCRIPTION_SERVICE_CONNECTION_ID"):
            get_federated_id_token('azure-pipelines')

    def test_get_federated_id_token_unknown_provider(self):
        # Only reachable with a saved login from a newer CLI or a hand-edited one.
        with self.assertRaisesRegex(CLIError, "Unknown federated credential provider 'gitlab'"):
            get_federated_id_token('gitlab')

    def test_get_github_audience(self):
        # Sovereign clouds map to their own audience, matched on the login server host.
        assert get_github_audience('https://login.microsoftonline.us') == 'api://AzureADTokenExchangeUSGov'
        assert get_github_audience('https://login.microsoftonline.us/') == 'api://AzureADTokenExchangeUSGov'
        assert get_github_audience('https://LOGIN.MICROSOFTONLINE.US') == 'api://AzureADTokenExchangeUSGov'
        assert get_github_audience('https://login.chinacloudapi.cn') == 'api://AzureADTokenExchangeChina'
        # The public cloud and unlisted clouds use the public cloud audience.
        assert get_github_audience('https://login.microsoftonline.com') == PUBLIC_AUDIENCE
        assert get_github_audience('https://login.sovcloud-identity.fr') == PUBLIC_AUDIENCE
        assert get_github_audience(None) == PUBLIC_AUDIENCE


if __name__ == '__main__':
    unittest.main()
