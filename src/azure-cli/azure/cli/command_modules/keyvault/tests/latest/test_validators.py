# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from knack.arguments import CLICommandArgument
from knack.util import CLIError

from azure.core.exceptions import HttpResponseError
from azure.cli.command_modules.keyvault import _validators
from azure.cli.core.azclierror import InvalidArgumentValueError
from azure.cli.core.cloud import (
    AZURE_CHINA_CLOUD,
    AZURE_PUBLIC_CLOUD,
    AZURE_US_GOV_CLOUD,
    Cloud,
    CloudSuffixes,
)
from azure.cli.core.profiles import ResourceType

from azure.cli.command_modules.keyvault._validators import (
    validate_deleted_vault_or_hsm_name,
    validate_vault_name_and_hsm_name,
    validate_vault_uri,
)


class _Config:
    def __init__(self, allowed_dns_suffixes=None):
        self._allowed_dns_suffixes = allowed_dns_suffixes

    def get(self, section, option, fallback=None):
        if section == 'keyvault' and option == 'allowed_dns_suffixes':
            return self._allowed_dns_suffixes or fallback
        return fallback


class _CliCtx:  # pylint: disable=too-few-public-methods
    def __init__(self, cloud=AZURE_PUBLIC_CLOUD, allowed_dns_suffixes=None):
        self.cloud = cloud
        self.config = _Config(allowed_dns_suffixes)
        self.data = {}


class VaultUriValidationTest(unittest.TestCase):

    def setUp(self):
        patcher = mock.patch.object(_validators, '_arm_confirms_vault_endpoint', return_value=False)
        self.arm_lookup = patcher.start()
        self.addCleanup(patcher.stop)

    def test_accepts_key_vault_and_mhsm_hosts(self):
        cli_ctx = _CliCtx()
        for uri in [
            'https://myvault.vault.azure.net',
            'https://myvault.vault.azure.net/',
            'https://myhsm.managedhsm.azure.net',
            # Managed HSM may use multi-level names for region support.
            'https://myhsm.eastus.managedhsm.azure.net',
        ]:
            self.assertTrue(validate_vault_uri(cli_ctx, uri).startswith('https://'))

    def test_normalizes_to_origin(self):
        cli_ctx = _CliCtx()
        self.assertEqual(
            validate_vault_uri(cli_ctx, 'https://myvault.vault.azure.net/secrets/s/version'),
            'https://myvault.vault.azure.net')

    def test_rejects_foreign_host(self):
        cli_ctx = _CliCtx()
        for uri in [
            'https://attacker.example/secrets/leak',
            'https://127.0.0.1:8443/secrets/leak',
            'https://vault.azure.net.attacker.example/secrets/leak',
        ]:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, uri)

    def test_rejects_suffix_look_alike(self):
        # Must not match '.vault.azure.net' without the separating dot.
        cli_ctx = _CliCtx()
        with self.assertRaises(InvalidArgumentValueError):
            validate_vault_uri(cli_ctx, 'https://maliciousvault.azure.net/secrets/s')

    def test_rejects_vault_name_template_escape(self):
        # '--vault-name <name>' is concatenated as 'https://{name}.vault.azure.net'; a name
        # carrying URL syntax must not be able to select a different host.
        cli_ctx = _CliCtx()
        for name in ['attacker.example#', 'attacker.example?', 'attacker.example/', 'user@attacker.example#']:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, 'https://{}.vault.azure.net'.format(name))

    def test_rejects_backslash_host_confusion(self):
        # urlparse keeps '\' in the host, but the HTTP transport treats it as a path separator and
        # would dial 'attacker.example'. The two parsers must not be allowed to disagree.
        cli_ctx = _CliCtx()
        for uri in [
            'https://attacker.example\\.vault.azure.net',
            'https://attacker.example\\.managedhsm.azure.net',
            'https://attacker.example\\@.vault.azure.net',
        ]:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, uri)

    def test_rejects_invalid_dns_labels(self):
        cli_ctx = _CliCtx()
        for uri in [
            'https://.attacker.example.vault.azure.net',   # empty leading label
            'https://a..b.vault.azure.net',                # empty inner label
            'https://-bad.vault.azure.net',                # label may not start with '-'
            'https://bad-.vault.azure.net',                # label may not end with '-'
            'https://attacker.example;.vault.azure.net',
            'https://attacker.example,.vault.azure.net',
            'https://attacker.example%2f.vault.azure.net',
            'https://{}.vault.azure.net'.format('a' * 64),  # label longer than 63 chars
        ]:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, uri)

    def test_accepts_valid_dns_labels(self):
        cli_ctx = _CliCtx()
        for uri in [
            'https://a.vault.azure.net',
            'https://my-vault-01.vault.azure.net',
            'https://{}.vault.azure.net'.format('a' * 63),
        ]:
            self.assertEqual(validate_vault_uri(cli_ctx, uri), uri)

    def test_rejects_non_https(self):
        cli_ctx = _CliCtx()
        for uri in ['http://myvault.vault.azure.net', 'ftp://myvault.vault.azure.net']:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, uri)

    def test_rejects_credentials_in_uri(self):
        cli_ctx = _CliCtx()
        with self.assertRaises(InvalidArgumentValueError):
            validate_vault_uri(cli_ctx, 'https://user:pass@myvault.vault.azure.net')

    def test_rejects_empty_userinfo(self):
        # urlparse reports empty userinfo as '' rather than None, so a truthiness check misses these.
        cli_ctx = _CliCtx()
        for uri in [
            'https://@myvault.vault.azure.net',
            'https://:@myvault.vault.azure.net',
            'https://@attacker.example.vault.azure.net',
        ]:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, uri)

    def test_does_not_echo_credentials_in_error(self):
        cli_ctx = _CliCtx()
        for password in ('test-prefix', 'test-prefix@test-suffix'):
            with self.subTest(password=password), self.assertRaisesRegex(
                    InvalidArgumentValueError, 'must not contain credentials') as ctx:
                validate_vault_uri(cli_ctx, f'https://test-user:{password}@example.invalid')
            for part in ('test-user', *password.split('@')):
                self.assertNotIn(part, str(ctx.exception))

    def test_trailing_dots(self):
        cli_ctx = _CliCtx()
        # A single DNS root terminator is legitimate and is normalized away.
        self.assertEqual(
            validate_vault_uri(cli_ctx, 'https://myvault.vault.azure.net.'),
            'https://myvault.vault.azure.net')
        # Anything beyond that leaves an empty label and is not a valid authority.
        for uri in ['https://myvault.vault.azure.net..', 'https://myvault.vault.azure.net...']:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, uri)

    def test_returned_origin_is_normalized(self):
        cli_ctx = _CliCtx()
        self.assertEqual(
            validate_vault_uri(cli_ctx, 'https://MyVault.Vault.Azure.Net/secrets/s'),
            'https://myvault.vault.azure.net')
        self.assertEqual(
            validate_vault_uri(cli_ctx, 'https://myvault.vault.azure.net:8443/secrets/s'),
            'https://myvault.vault.azure.net:8443')

    def test_rejects_malformed(self):
        cli_ctx = _CliCtx()
        for uri in [None, '', 'not-a-uri', 'https://', 'https://myvault.vault.azure.net:notaport']:
            with self.assertRaises(InvalidArgumentValueError):
                validate_vault_uri(cli_ctx, uri)

    def test_sovereign_clouds(self):
        for cloud, uri in [
            (AZURE_CHINA_CLOUD, 'https://myvault.vault.azure.cn'),
            (AZURE_CHINA_CLOUD, 'https://myhsm.managedhsm.azure.cn'),
            (AZURE_US_GOV_CLOUD, 'https://myvault.vault.usgovcloudapi.net'),
            (AZURE_US_GOV_CLOUD, 'https://myhsm.managedhsm.usgovcloudapi.net'),
        ]:
            cli_ctx = _CliCtx(cloud=cloud)
            self.assertEqual(validate_vault_uri(cli_ctx, uri), uri)

    def test_rejects_other_clouds_suffix(self):
        cli_ctx = _CliCtx(cloud=AZURE_CHINA_CLOUD)
        with self.assertRaises(InvalidArgumentValueError):
            validate_vault_uri(cli_ctx, 'https://myvault.vault.azure.net')

    @mock.patch('azure.cli.command_modules.keyvault._validators.logger.warning')
    def test_configured_suffix_allow_list(self, warning):
        cloud = Cloud('PrivateCloud', suffixes=CloudSuffixes())
        cli_ctx = _CliCtx(cloud=cloud, allowed_dns_suffixes='.vault.contoso.local,managedhsm.contoso.local')
        for host in ('myvault.vault.contoso.local', 'myhsm.managedhsm.contoso.local'):
            with self.subTest(host=host):
                origin = 'https://' + host
                self.assertEqual(validate_vault_uri(cli_ctx, origin + '/keys/sample'), origin)
                warning.assert_called_once()
                message = warning.call_args.args[0] % warning.call_args.args[1:]
                self.assertIn(host, message)
                self.assertIn('keyvault.allowed_dns_suffixes', message)
                self.assertNotIn('/keys/sample', message)
                warning.reset_mock()
        with self.assertRaises(InvalidArgumentValueError):
            validate_vault_uri(cli_ctx, 'https://attacker.example')
        warning.assert_called_once()
        self.arm_lookup.assert_called_once_with(cli_ctx, 'attacker.example', None)

    @mock.patch('azure.cli.command_modules.keyvault._validators.logger.warning')
    def test_cloud_suffix_takes_precedence_over_configured_suffix(self, warning):
        cli_ctx = _CliCtx(allowed_dns_suffixes='.vault.azure.net')
        uri = 'https://myvault.vault.azure.net'
        self.assertEqual(validate_vault_uri(cli_ctx, uri), uri)
        warning.assert_not_called()
        self.arm_lookup.assert_not_called()

    def test_cloud_without_suffixes_rejects_everything(self):
        cloud = Cloud('PrivateCloud', suffixes=CloudSuffixes())
        cli_ctx = _CliCtx(cloud=cloud)
        with self.assertRaises(InvalidArgumentValueError):
            validate_vault_uri(cli_ctx, 'https://myvault.vault.azure.net')


@mock.patch('azure.cli.command_modules.keyvault._validators.get_mgmt_service_client', autospec=True)
class ArmVaultEndpointTest(unittest.TestCase):

    def test_accepts_arm_vault_origin(self, get_client):
        cli_ctx = _CliCtx()
        cli_ctx.data['subscription_id'] = 'test-subscription'
        client = get_client.return_value
        client.vaults.list_by_subscription.return_value = [mock.Mock(properties=mock.Mock(
            vault_uri='https://PrivateVault.example:443/'))]
        with self.assertLogs(_validators.logger, level='WARNING') as logs:
            origin = validate_vault_uri(cli_ctx, 'https://privatevault.example/secrets/not-for-logs')
        self.assertEqual(origin, 'https://privatevault.example')
        self.assertNotIn('not-for-logs', ' '.join(logs.output))
        get_client.assert_called_once_with(cli_ctx, ResourceType.MGMT_KEYVAULT, subscription_id='test-subscription')
        client.managed_hsms.list_by_subscription.assert_not_called()

    def test_accepts_arm_hsm_even_without_vault_list_access(self, get_client):
        client = get_client.return_value
        client.vaults.list_by_subscription.side_effect = HttpResponseError('Forbidden')
        client.managed_hsms.list_by_subscription.return_value = [mock.Mock(properties=mock.Mock(
            hsm_uri='https://hsm.example:8443/'))]
        origin = 'https://hsm.example:8443'
        self.assertEqual(validate_vault_uri(_CliCtx(), origin + '/keys/sample'), origin)

    def test_rejects_nonmatching_arm_origins(self, get_client):
        client = get_client.return_value
        client.managed_hsms.list_by_subscription.return_value = []
        for endpoint in ('https://other.example', 'https://vault.example:8443', 'http://vault.example', None):
            with self.subTest(endpoint=endpoint):
                client.vaults.list_by_subscription.return_value = [mock.Mock(properties=mock.Mock(vault_uri=endpoint))]
                with self.assertRaises(InvalidArgumentValueError):
                    validate_vault_uri(_CliCtx(), 'https://vault.example')

    def test_cannot_verify_without_arm_access(self, get_client):
        get_client.side_effect = CLIError('Authentication unavailable')
        with self.assertRaisesRegex(InvalidArgumentValueError, 'Cannot verify'):
            validate_vault_uri(_CliCtx(), 'https://privatevault.example')

    def test_no_arm_lookup_for_trusted_or_malformed_urls(self, get_client):
        cli_ctx = _CliCtx(allowed_dns_suffixes='.custom.example')
        for origin in ('https://test.vault.azure.net', 'https://test.custom.example'):
            self.assertEqual(validate_vault_uri(cli_ctx, origin), origin)
        with self.assertRaises(InvalidArgumentValueError):
            validate_vault_uri(cli_ctx, 'http://vault.example')
        get_client.assert_not_called()


class DataPlaneClientCredentialGuardTest(unittest.TestCase):
    """An untrusted host must be rejected before any Azure AD token is acquired."""

    @staticmethod
    def _prepare(cli_ctx, command_args):
        from azure.cli.command_modules.keyvault import _client_factory

        with mock.patch.object(_client_factory, 'Profile') as profile_cls, \
            mock.patch.object(_validators, 'get_mgmt_service_client', autospec=True), \
                mock.patch.object(_client_factory, 'get_api_version', return_value='7.4'):
            profile_cls.return_value.get_login_credentials.return_value = ('credential', None, None)
            raised = None
            try:
                _client_factory._prepare_data_plane_azure_keyvault_client(  # pylint: disable=protected-access
                    cli_ctx, dict(command_args), ResourceType.DATA_KEYVAULT_SECRETS)
            except InvalidArgumentValueError as ex:
                raised = ex
            return raised, profile_cls

    def test_no_token_acquired_for_untrusted_host(self):
        cli_ctx = _CliCtx()
        for command_args in [
            {'identifier': 'https://attacker.example/secrets/leak'},
            {'identifier': 'https://127.0.0.1:8443/secrets/leak'},
            {'identifier': 'https://maliciousvault.azure.net/secrets/leak'},
            {'vault_base_url': 'https://attacker.example'},
            {'vault_base_url': 'https://attacker.example#.vault.azure.net'},
            {'vault_base_url': 'https://attacker.example\\.vault.azure.net'},
            {'hsm_name': 'https://attacker.example'},
        ]:
            raised, profile_cls = self._prepare(cli_ctx, command_args)
            self.assertIsNotNone(raised, 'expected rejection for {}'.format(command_args))
            profile_cls.assert_not_called()

    def test_token_acquired_for_trusted_host(self):
        cli_ctx = _CliCtx()
        for command_args in [
            {'identifier': 'https://myvault.vault.azure.net/secrets/s'},
            {'vault_base_url': 'https://myvault.vault.azure.net'},
            {'hsm_name': 'https://myhsm.managedhsm.azure.net'},
        ]:
            raised, profile_cls = self._prepare(cli_ctx, command_args)
            self.assertIsNone(raised)
            profile_cls.assert_called_once()


class _Command:
    def __init__(self, vault_name_options):
        self.arguments = {
            'vault_name': CLICommandArgument('vault_name', options_list=vault_name_options)
        }


class _Namespace:
    def __init__(self, vault_name_options=None, vault_name=None, hsm_name=None):
        if vault_name_options:
            self.cmd = _Command(vault_name_options)
        self.vault_name = vault_name
        self.hsm_name = hsm_name


class KeyVaultValidatorsTest(unittest.TestCase):
    def test_validate_vault_name_and_hsm_name(self):
        # the error message should match the option registered for the command
        with self.assertRaisesRegex(CLIError, r'Please specify --name/-n or --hsm-name\.'):
            validate_vault_name_and_hsm_name(_Namespace(vault_name_options=['--name', '-n']))

        with self.assertRaisesRegex(CLIError, r'--name/-n and --hsm-name are mutually exclusive\.'):
            validate_vault_name_and_hsm_name(
                _Namespace(vault_name_options=['--name', '-n'], vault_name='vault', hsm_name='hsm'))

        with self.assertRaisesRegex(CLIError, r'Please specify --vault-name or --hsm-name\.'):
            validate_vault_name_and_hsm_name(_Namespace(vault_name_options=['--vault-name']))

        # fall back to --vault-name when the vault name argument can't be resolved
        with self.assertRaisesRegex(CLIError, r'Please specify --vault-name or --hsm-name\.'):
            validate_vault_name_and_hsm_name(_Namespace())

        # no exception when just one of them is specified
        validate_vault_name_and_hsm_name(_Namespace(vault_name_options=['--name', '-n'], vault_name='vault'))
        validate_vault_name_and_hsm_name(_Namespace(vault_name_options=['--name', '-n'], hsm_name='hsm'))

    def test_validate_deleted_vault_or_hsm_name(self):
        ns = _Namespace(vault_name_options=['--name', '-n'])
        with self.assertRaisesRegex(CLIError, r'Please specify --name/-n or --hsm-name\.'):
            validate_deleted_vault_or_hsm_name(ns.cmd, ns)


_SUB = '00000000-0000-0000-0000-000000000000'


def _vault(rg, name):
    return {'id': f'/subscriptions/{_SUB}/resourceGroups/{rg}/providers/Microsoft.KeyVault/vaults/{name}',
            'name': name, 'type': 'Microsoft.KeyVault/vaults', 'location': 'eastus'}


def _two_page_vaults_list_client_factory(requested_urls):
    """Build the real KeyVaultManagementClient over a transport serving two pages from ARM /resources."""
    import io
    import requests
    import urllib3
    from azure.core.credentials import AccessToken
    from azure.core.pipeline.transport import RequestsTransport
    from azure.mgmt.keyvault import KeyVaultManagementClient

    next_link = (f'https://management.azure.com/subscriptions/{_SUB}/resources?'
                 '%24filter=resourceType+eq+%27Microsoft.KeyVault%2fvaults%27&api-version=2015-11-01&%24skiptoken=p2')
    pages = [{'value': [_vault('rg1', 'vault1')], 'nextLink': next_link},
             {'value': [_vault('rg2', 'vault2')]}]

    def _send(method, url, **kwargs):
        requested_urls.append(url)
        response = requests.Response()
        response.status_code = 200
        response.headers['Content-Type'] = 'application/json'
        response.raw = urllib3.HTTPResponse(body=io.BytesIO(json.dumps(pages[len(requested_urls) - 1]).encode()),
                                            status=200, preload_content=False)
        response.url = url
        return response

    session = mock.MagicMock()
    session.request.side_effect = _send

    class _Credential:
        def get_token(self, *scopes, **kwargs):
            return AccessToken('token', 9999999999)

    def _factory(cli_ctx, resource_type, **kwargs):
        client_kwargs = {'api_version': kwargs['api_version']} if kwargs.get('api_version') else {}
        return KeyVaultManagementClient(_Credential(), _SUB, transport=RequestsTransport(session=session),
                                        **client_kwargs)

    return _factory


class TestVaultsListPaging(unittest.TestCase):
    def test_list_vault_uses_2015_11_01_on_every_page(self):
        from azure.cli.command_modules.keyvault.custom import list_vault

        requested_urls = []
        with mock.patch('azure.cli.command_modules.keyvault._validators.get_mgmt_service_client',
                        _two_page_vaults_list_client_factory(requested_urls)):
            vaults = list_vault(mock.MagicMock(), client=None)

        self.assertEqual([v.name for v in vaults], ['vault1', 'vault2'])
        self.assertEqual(len(requested_urls), 2)
        for url in requested_urls:
            self.assertEqual(urlparse(url).path, f'/subscriptions/{_SUB}/resources')
            self.assertEqual(parse_qs(urlparse(url).query)['api-version'], ['2015-11-01'])


if __name__ == '__main__':
    unittest.main()
