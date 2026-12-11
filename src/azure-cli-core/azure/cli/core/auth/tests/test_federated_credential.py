# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import unittest
from unittest import mock

from azure.cli.core.auth.federated_credential import (
    PROVIDERS, FederatedCredentialError, check_federated_credential_authority, check_federated_credential_provider,
    get_federated_id_token)
from azure.cli.core.azclierror import (
    ArgumentUsageError, ClientRequestError, InvalidArgumentValueError, ValidationError)
from requests.exceptions import RequestException

GITHUB_ENV = {
    'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://github.example/token',
    'ACTIONS_ID_TOKEN_REQUEST_TOKEN': 'request_token'
}


class TestFederatedCredential(unittest.TestCase):
    """Tests for the OIDC ID token callback used by 'az login --federated-credential-provider'."""

    def test_only_github_is_supported(self):
        assert PROVIDERS == ('github',)

    @mock.patch.dict(os.environ, {**GITHUB_ENV, 'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://github.example/token?foo=bar'},
                     clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'})

        token = get_federated_id_token('github')

        assert token == 'fresh_id_token'
        # The fixed public audience is appended to the request URL, and the request token is used as bearer.
        called_url = get_mock.call_args.args[0]
        assert called_url == 'https://github.example/token?foo=bar&audience=api%3A%2F%2FAzureADTokenExchange'
        assert self._bearer_header(get_mock) == 'bearer request_token'
        assert 'Authorization' not in get_mock.call_args.kwargs['headers']
        assert get_mock.call_args.kwargs['timeout'] == (10, 30)
        assert get_mock.call_args.kwargs['allow_redirects'] is False

    @staticmethod
    def _bearer_header(get_mock):
        import requests
        prepared = requests.Request('GET', get_mock.call_args.args[0]).prepare()
        return get_mock.call_args.kwargs['auth'](prepared).headers['Authorization']

    @mock.patch('requests.sessions.Session.send')
    def test_github_bearer_token_is_not_replaced_by_netrc(self, send_mock):
        # Without an auth handler, Requests replaces the Authorization header with Basic auth from a matching or
        # default .netrc entry. Goes through the real Requests preparation, like a runner with a .netrc file.
        import tempfile
        import requests
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"value": "fresh_id_token"}'
        send_mock.return_value = response
        with tempfile.TemporaryDirectory() as home:
            netrc_path = os.path.join(home, '.netrc')
            with open(netrc_path, 'w') as f:
                f.write('default login netrc_user password netrc_password\n')
            with mock.patch.dict(os.environ, {**GITHUB_ENV, 'NETRC': netrc_path}, clear=True):
                assert get_federated_id_token('github') == 'fresh_id_token'

        assert send_mock.call_args.args[0].headers['Authorization'] == 'bearer request_token'

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_without_query(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'})

        get_federated_id_token('github')

        assert get_mock.call_args.args[0] == (
            'https://github.example/token?audience=api%3A%2F%2FAzureADTokenExchange')
        get_mock.return_value.close.assert_called_once()

    @mock.patch.dict(os.environ, {
        **GITHUB_ENV, 'ACTIONS_ID_TOKEN_REQUEST_URL': 'https://github.example/token?audience=other&foo=bar&audience=again'},
        clear=True)
    @mock.patch('requests.get')
    def test_github_audience_is_always_fixed(self, get_mock):
        from urllib.parse import parse_qs, urlsplit
        get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'value': 'id_token'})

        get_federated_id_token('github')

        assert parse_qs(urlsplit(get_mock.call_args.args[0]).query) == {
            'foo': ['bar'], 'audience': ['api://AzureADTokenExchange']}

    @mock.patch.dict(os.environ, {**GITHUB_ENV, 'ACTIONS_ID_TOKEN_REQUEST_TOKEN': ' request_token\n'}, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_strips_request_token(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'})

        get_federated_id_token('github')

        assert self._bearer_header(get_mock) == 'bearer request_token'

    @mock.patch.dict(os.environ, {}, clear=True)
    def test_get_federated_id_token_github_missing_id_token_permission(self):
        with self.assertRaisesRegex(FederatedCredentialError, "'--federated-credential-provider github' requires .*id-token: write"):
            get_federated_id_token('github')

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_timeout(self, get_mock, sleep_mock):
        import requests
        get_mock.side_effect = requests.exceptions.Timeout()
        with self.assertRaisesRegex(FederatedCredentialError, 'Timed out requesting an ID token from GitHub Actions'):
            get_federated_id_token('github')
        assert get_mock.call_count == 3
        assert [c.args[0] for c in sleep_mock.call_args_list] == [1, 2]

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_request_exceptions_do_not_expose_request_secrets(self, get_mock, sleep_mock):
        import requests
        for error, attempts in ((requests.exceptions.ConnectionError, 3),
                                (requests.exceptions.InvalidHeader, 1)):
            with self.subTest(error=error):
                get_mock.reset_mock()
                get_mock.side_effect = error('request_token secret_url_query')
                with self.assertRaises(FederatedCredentialError) as cm:
                    get_federated_id_token('github')
                assert 'request_token' not in str(cm.exception)
                assert 'secret_url_query' not in str(cm.exception)
                assert cm.exception.__suppress_context__
                assert get_mock.call_count == attempts

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_retries_transient_failures(self, get_mock, sleep_mock):
        import requests
        unavailable = mock.MagicMock(status_code=503, reason='Service Unavailable')
        get_mock.side_effect = [
            requests.exceptions.ConnectionError('connection reset'),
            unavailable,
            mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'}),
        ]

        assert get_federated_id_token('github') == 'fresh_id_token'
        assert get_mock.call_count == 3
        assert [c.args[0] for c in sleep_mock.call_args_list] == [1, 2]
        unavailable.close.assert_called_once()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_retries_429(self, get_mock, sleep_mock):
        get_mock.side_effect = [
            mock.MagicMock(status_code=429, reason='Too Many Requests'),
            mock.MagicMock(status_code=200, json=lambda: {'value': 'fresh_id_token'}),
        ]

        assert get_federated_id_token('github') == 'fresh_id_token'
        assert get_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_gives_up_on_persistent_5xx(self, get_mock, sleep_mock):
        get_mock.return_value = mock.MagicMock(status_code=503, reason='Service Unavailable')
        with self.assertRaisesRegex(FederatedCredentialError,
                                    'Failed to retrieve an ID token from GitHub Actions: HTTP 503'):
            get_federated_id_token('github')
        assert get_mock.call_count == 3

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_http_error(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=403, reason='secret_request_token',
                                               json=lambda: {'value': 'secret_id_token'})
        with self.assertRaisesRegex(FederatedCredentialError,
                                    'Failed to retrieve an ID token from GitHub Actions: HTTP 403') as cm:
            get_federated_id_token('github')
        assert 'secret_id_token' not in str(cm.exception)
        assert 'secret_request_token' not in str(cm.exception)
        get_mock.assert_called_once()
        get_mock.return_value.close.assert_called_once()

    @mock.patch.dict(os.environ, {}, clear=True)
    def test_token_callback_errors_allow_msal_fallback(self):
        # MSAL only falls back to a still-valid cached token on a RequestException. Without a cached token, the error
        # is reported as a ClientRequestError.
        with self.assertRaises(FederatedCredentialError) as cm:
            get_federated_id_token('github')
        assert isinstance(cm.exception, ClientRequestError)
        assert isinstance(cm.exception, RequestException)
        assert 'id-token: write' in cm.exception.error_msg

        # Validation outside the token callback, such as at login, raises the specific error type.
        with self.assertRaises(ValidationError) as cm:
            check_federated_credential_provider('github')
        assert not isinstance(cm.exception, RequestException)

    @mock.patch.dict(os.environ, {**GITHUB_ENV, 'ACTIONS_ID_TOKEN_REQUEST_URL': 'http://github.example/token'},
                     clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_rejects_http_url(self, get_mock):
        with self.assertRaisesRegex(FederatedCredentialError,
                                    "ACTIONS_ID_TOKEN_REQUEST_URL isn't an https:// URL, so Azure CLI "
                                    "won't send the request token to it. GitHub Actions sets this"):
            get_federated_id_token('github')
        get_mock.assert_not_called()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_github_rejects_malformed_url_before_request(self, get_mock):
        urls = ('https://', 'https://[secret_url', 'https://github.example:invalid/token',
                'https://github.example/token#fragment', 'https://secret_url@github.example/token',
                'https://github.example/token\n')
        for url in urls:
            with self.subTest(url=url), mock.patch.dict(os.environ, {'ACTIONS_ID_TOKEN_REQUEST_URL': url}):
                with self.assertRaises(ValidationError) as cm:
                    check_federated_credential_provider('github')
                assert 'secret_url' not in str(cm.exception)
        get_mock.assert_not_called()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_github_rejects_non_bearer_header_characters(self, get_mock):
        for token in ('secret_token\tvalue', 'secret_token value', 'secret_token\u2603', 'secret_token\x1fvalue'):
            with self.subTest(token=token), mock.patch.dict(os.environ, {'ACTIONS_ID_TOKEN_REQUEST_TOKEN': token}):
                with self.assertRaisesRegex(ValidationError, 'invalid bearer token characters') as cm:
                    check_federated_credential_provider('github')
                assert 'secret_token' not in str(cm.exception)
        get_mock.assert_not_called()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_rejects_invalid_request_token(self, get_mock):
        for token in ('secret_token\r\nx', 'secret_token\nx', ' \r\n'):
            with self.subTest(token=repr(token)), mock.patch.dict(
                    os.environ, {'ACTIONS_ID_TOKEN_REQUEST_TOKEN': token}):
                with self.assertRaisesRegex(FederatedCredentialError, "ACTIONS_ID_TOKEN_REQUEST_TOKEN is empty or contains a line break") as cm:
                    get_federated_id_token('github')
                assert 'secret_token' not in str(cm.exception)
        get_mock.assert_not_called()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_redirect_fails(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=302, reason='Found',
                                               headers={'Location': 'http://elsewhere.example/'})
        with self.assertRaisesRegex(FederatedCredentialError, 'Failed to retrieve an ID token from GitHub Actions: HTTP 302'):
            get_federated_id_token('github')
        get_mock.assert_called_once()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_get_federated_id_token_github_invalid_json(self, get_mock):
        get_mock.return_value = mock.MagicMock(status_code=200, json=mock.MagicMock(side_effect=ValueError('not json')))
        with self.assertRaisesRegex(FederatedCredentialError, 'did not return an ID token'):
            get_federated_id_token('github')

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_github_rejects_missing_or_non_string_tokens(self, get_mock):
        for body in ({}, {'value': None}, {'value': ''}, {'value': '  '},
                     {'value': 123}, {'value': ['a', 'b']}, {'value': {'nested': 1}}, [], None):
            with self.subTest(body=body):
                get_mock.return_value = mock.MagicMock(status_code=200, json=lambda: body)
                with self.assertRaisesRegex(FederatedCredentialError, 'did not return an ID token'):
                    get_federated_id_token('github')
                get_mock.return_value.close.assert_called_once()

    def test_public_authority_aliases(self):
        for host in ('login.microsoftonline.com', 'login.windows.net', 'login.microsoft.com', 'sts.windows.net'):
            with self.subTest(host=host):
                check_federated_credential_authority(f'https://{host}')
                check_federated_credential_authority(f'https://{host.upper()}:443/')

    def test_rejects_non_public_authorities(self):
        for authority in ('https://login.microsoftonline.us', 'https://login.chinacloudapi.cn',
                          'https://login.usgovcloudapi.net', 'https://login.partner.microsoftonline.cn',
                          'https://custom.example', 'https://login.microsoftonline.com.attacker.example',
                          'http://login.microsoftonline.com', 'https://login.microsoftonline.com/custom',
                          'https://login.microsoftonline.com:8443', 'https://[invalid'):
            with self.subTest(authority=authority):
                with self.assertRaisesRegex(ArgumentUsageError, 'only supported in public Azure'):
                    check_federated_credential_authority(authority)

    @mock.patch('requests.post')
    @mock.patch('requests.get')
    def test_get_federated_id_token_unknown_provider(self, get_mock, post_mock):
        for provider in ('azure-pipelines', 'gitlab'):
            with self.subTest(provider=provider):
                with self.assertRaisesRegex(FederatedCredentialError,
                                            f"Unknown federated credential provider '{provider}'. "
                                            "Supported values: github"):
                    get_federated_id_token(provider)
                with self.assertRaisesRegex(InvalidArgumentValueError, f"Unknown federated credential provider '{provider}'"):
                    check_federated_credential_provider(provider)
        get_mock.assert_not_called()
        post_mock.assert_not_called()

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_check_federated_credential_provider(self, get_mock):
        check_federated_credential_provider('github')
        get_mock.assert_not_called()

    @mock.patch.dict(os.environ, {}, clear=True)
    def test_check_federated_credential_provider_missing_env(self):
        with self.assertRaisesRegex(ValidationError,
                                    "requires environment variable\\(s\\): ACTIONS_ID_TOKEN_REQUEST_URL, "
                                    "ACTIONS_ID_TOKEN_REQUEST_TOKEN.*id-token: write"):
            check_federated_credential_provider('github')

    @mock.patch.dict(os.environ, GITHUB_ENV, clear=True)
    @mock.patch('requests.get')
    def test_check_federated_credential_provider_invalid_env(self, get_mock):
        cases = [
            ('ACTIONS_ID_TOKEN_REQUEST_URL', 'http://github.example/token', "isn't an https:// URL"),
            ('ACTIONS_ID_TOKEN_REQUEST_TOKEN', 'secret_token\nx', 'contains a line break'),
            ('ACTIONS_ID_TOKEN_REQUEST_TOKEN', ' \n', 'is empty'),
        ]
        for name, value, message in cases:
            with self.subTest(name=name, value=value), mock.patch.dict(os.environ, {name: value}):
                with self.assertRaisesRegex(ValidationError, message) as cm:
                    check_federated_credential_provider('github')
                assert 'secret_token' not in str(cm.exception)
        get_mock.assert_not_called()


if __name__ == '__main__':
    unittest.main()
