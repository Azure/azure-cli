# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
import os
import unittest
from unittest import mock

from azure.cli.command_modules.profile.custom import (
    list_subscriptions, get_access_token, login, logout, account_clear, _remove_adal_token_cache)

from azure.cli.core._profile import _TENANT_LEVEL_ACCOUNT_NAME
from azure.cli.core.mock import DummyCli
from knack.util import CLIError
from azure.cli.core.azclierror import ArgumentUsageError, MutuallyExclusiveArgumentError


class ProfileCommandTest(unittest.TestCase):
    @mock.patch('azure.cli.core.api.load_subscriptions', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.logger', autospec=True)
    def test_list_only_enabled_one(self, logger_mock, load_subscription_mock):
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        sub1 = {'state': 'Enabled'}
        sub2 = {'state': 'Overdued'}
        load_subscription_mock.return_value = [sub1, sub2]

        # list all
        self.assertEqual(2, len(list_subscriptions(cmd, all=True)))
        self.assertTrue(not logger_mock.warning.called)
        # list only enabled one
        result = list_subscriptions(cmd)
        self.assertEqual(1, len(result))
        self.assertEqual('Enabled', result[0]['state'])
        logger_mock.warning.assert_called_once_with(mock.ANY)

    @mock.patch('azure.cli.core._profile.Profile.get_raw_token', autospec=True)
    def test_get_raw_token(self, get_raw_token_mock):
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()

        timestamp = 1695270561
        datetime_local = '2023-09-21 04:29:21.000000'

        token_entry = {
            'accessToken': 'token123',
            'expires_on': timestamp,
            'expiresOn': datetime_local
        }
        get_raw_token_mock.return_value = (('bearer', 'token123', token_entry), 'sub123',  'tenant123')

        result = get_access_token(cmd)

        # assert
        get_raw_token_mock.assert_called_with(mock.ANY, None, None, None, None)
        expected_result = {
            'tokenType': 'bearer',
            'accessToken': 'token123',
            'expires_on': timestamp,
            'expiresOn': datetime_local,
            'subscription': 'sub123',
            'tenant': 'tenant123'
        }
        self.assertEqual(result, expected_result)

        # assert it takes customized resource, subscription
        resource = 'https://graph.microsoft.com/'
        subscription_id = '00000001-0000-0000-0000-000000000000'
        get_raw_token_mock.return_value = (('bearer', 'token123', token_entry), subscription_id, 'tenant123')
        result = get_access_token(cmd, subscription=subscription_id, resource=resource)
        get_raw_token_mock.assert_called_with(mock.ANY, resource, None, subscription_id, None)

        # assert it takes customized scopes
        get_access_token(cmd, scopes='https://graph.microsoft.com/.default')
        get_raw_token_mock.assert_called_with(mock.ANY, None, scopes='https://graph.microsoft.com/.default',
                                              subscription=None, tenant=None)

        # test get token with tenant
        tenant_id = '00000000-0000-0000-0000-000000000000'
        get_raw_token_mock.return_value = (('bearer', 'token123', token_entry), None, tenant_id)
        result = get_access_token(cmd, tenant=tenant_id)
        expected_result = {
            'tokenType': 'bearer',
            'accessToken': 'token123',
            'expires_on': timestamp,
            'expiresOn': datetime_local,
            'tenant': tenant_id
        }
        self.assertEqual(result, expected_result)
        get_raw_token_mock.assert_called_with(mock.ANY, None, None, None, tenant_id)

    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_login_with_mi(self, profile_mock):
        invoked = []

        def login_with_managed_identity_mock(*args, **kwargs):
            invoked.append(True)

        # mock the instance
        profile_instance = mock.MagicMock()
        profile_instance.login_with_managed_identity = login_with_managed_identity_mock
        # mock the constructor
        profile_mock.return_value = profile_instance

        # action
        cmd = mock.MagicMock()
        login(cmd, identity=True)

        # assert
        self.assertTrue(invoked)

    def test_login_validate_tenant(self):
        from azure.cli.command_modules.profile._validators import validate_tenant

        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        namespace = mock.MagicMock()

        microsoft_tenant_id = '72f988bf-86f1-41af-91ab-2d7cd011db47'

        # Test tenant is unchanged for None
        namespace.tenant = None
        validate_tenant(cmd, namespace)
        self.assertEqual(namespace.tenant, None)

        # Test tenant is unchanged for GUID
        namespace.tenant = microsoft_tenant_id
        validate_tenant(cmd, namespace)
        self.assertEqual(namespace.tenant, microsoft_tenant_id)

        # Test tenant is resolved for canonical name
        namespace.tenant = "microsoft.onmicrosoft.com"
        validate_tenant(cmd, namespace)
        self.assertEqual(namespace.tenant, microsoft_tenant_id)

        # Test tenant is resolved for domain name
        namespace.tenant = "microsoft.com"
        validate_tenant(cmd, namespace)
        self.assertEqual(namespace.tenant, microsoft_tenant_id)

        # Test error is raised for non-existing tenant
        namespace.tenant = "non-existing-tenant"
        with self.assertRaisesRegex(CLIError, 'Failed to resolve tenant'):
            validate_tenant(cmd, namespace)

        # Test error is raised for non-existing tenant
        namespace.tenant = "non-existing-tenant.onmicrosoft.com"
        with self.assertRaisesRegex(CLIError, 'Failed to resolve tenant'):
            validate_tenant(cmd, namespace)

    @mock.patch('azure.cli.command_modules.profile.custom._remove_adal_token_cache', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_logout(self, profile_mock, remove_adal_token_cache_mock):
        cmd = mock.MagicMock()

        profile_instance = mock.MagicMock()
        profile_instance.get_current_account_user.return_value = "user1"
        profile_mock.return_value = profile_instance

        # Log out without username
        logout(cmd)
        remove_adal_token_cache_mock.assert_called_once()
        profile_instance.get_current_account_user.assert_called_once()

        # Reset mock for next test
        remove_adal_token_cache_mock.reset_mock()
        profile_instance.get_current_account_user.reset_mock()

        # Log out with username
        logout(cmd, username='user2')
        remove_adal_token_cache_mock.assert_called_once()
        profile_instance.get_current_account_user.assert_not_called()
        profile_instance.logout.assert_called_with('user2')

    @mock.patch('azure.cli.command_modules.profile.custom._remove_adal_token_cache', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_account_clear(self, profile_mock, remove_adal_token_cache_mock):
        cmd = mock.MagicMock()

        profile_instance = mock.MagicMock()
        profile_mock.return_value = profile_instance

        account_clear(cmd)

        remove_adal_token_cache_mock.assert_called_once()
        profile_instance.logout_all.assert_called_once()

    def test_remove_adal_token_cache(self):
        # If accessTokens.json doesn't exist
        assert not _remove_adal_token_cache()

        # If accessTokens.json exists
        from azure.cli.core._environment import get_config_dir
        adal_token_cache = os.path.join(get_config_dir(), 'accessTokens.json')
        with open(adal_token_cache, 'w') as f:
            f.write("test_token_cache")
        assert _remove_adal_token_cache()
        assert not os.path.exists(adal_token_cache)


class TestLoginSubscriptionFilter(unittest.TestCase):
    """Tests for custom.login() with --skip-subscription-discovery and --subscription parameters."""

    def test_skip_subscription_discovery_requires_tenant(self):
        """--skip-subscription-discovery without --tenant raises CLIError."""
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        with self.assertRaisesRegex(CLIError, "'--skip-subscription-discovery' requires '--tenant'"):
            login(cmd, skip_subscription_discovery=True)

    def test_skip_subscription_discovery_without_tenant_with_subscription(self):
        """--skip-subscription-discovery --subscription S without --tenant raises CLIError."""
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        with self.assertRaisesRegex(CLIError, "'--skip-subscription-discovery' requires '--tenant'"):
            login(cmd, skip_subscription_discovery=True, subscription='sub-id')

    def test_skip_subscription_discovery_with_name_rejects_non_guid(self):
        """--skip-subscription-discovery --subscription 'My Sub' (a name, not GUID) raises CLIError."""
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        with self.assertRaisesRegex(CLIError, "must be a subscription ID"):
            login(cmd, tenant='tenant1', skip_subscription_discovery=True, subscription='My Subscription')

    @mock.patch('azure.cli.command_modules.profile.custom.sys')
    @mock.patch('azure.cli.command_modules.profile._subscription_selector.SubscriptionSelector', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_skip_subscription_discovery_bypasses_selector(self, profile_mock, selector_mock, sys_mock):
        """--skip-subscription-discovery should bypass the interactive selector."""
        tenant_id = 'test-tenant'
        profile_instance = mock.MagicMock()
        profile_instance.login.return_value = [
            {'id': tenant_id, 'name': _TENANT_LEVEL_ACCOUNT_NAME, 'isDefault': True,
             'environmentName': 'AzureCloud', 'tenantId': tenant_id}
        ]
        profile_mock.return_value = profile_instance

        # Simulate interactive TTY so selector would normally run
        sys_mock.stdin.isatty.return_value = True
        sys_mock.stdout.isatty.return_value = True

        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        cmd.cli_ctx.config = mock.MagicMock()
        cmd.cli_ctx.config.getboolean.return_value = True  # login_experience_v2 = True

        result = login(cmd, tenant=tenant_id, skip_subscription_discovery=True)

        # Assert selector was never instantiated because --skip-subscription-discovery bypasses it
        selector_mock.assert_not_called()
        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['name'], _TENANT_LEVEL_ACCOUNT_NAME)

    @mock.patch('azure.cli.command_modules.profile.custom.sys')
    @mock.patch('azure.cli.command_modules.profile._subscription_selector.SubscriptionSelector', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_default_subscription_bypasses_selector(self, profile_mock, selector_mock, sys_mock):
        """--subscription should bypass the interactive selector even without --skip-subscription-discovery."""
        sub_id = 'target-sub-id'
        profile_instance = mock.MagicMock()
        profile_instance.login.return_value = [
            {'id': sub_id, 'name': 'Target Sub', 'isDefault': True,
             'environmentName': 'AzureCloud', 'tenantId': 'tenant1'}
        ]
        profile_mock.return_value = profile_instance

        # Simulate interactive TTY so selector would normally run
        sys_mock.stdin.isatty.return_value = True
        sys_mock.stdout.isatty.return_value = True

        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        cmd.cli_ctx.config = mock.MagicMock()
        cmd.cli_ctx.config.getboolean.return_value = True  # login_experience_v2=True

        # Interactive login (no username) with --subscription
        result = login(cmd, tenant='tenant1', subscription=sub_id)

        # Assert selector was never instantiated because --subscription bypasses it
        selector_mock.assert_not_called()
        assert result is not None
        self.assertEqual(len(result), 1)

    @mock.patch('azure.cli.command_modules.profile.custom.sys')
    @mock.patch('azure.cli.command_modules.profile._subscription_selector.SubscriptionSelector', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_subscription_in_two_tenants_triggers_interactive_selector(self, profile_mock, selector_mock, sys_mock):
        """--subscription matching 2 tenants triggers the interactive selector."""
        sub_id = 'target-sub-id'
        sub_home = {'id': sub_id, 'name': 'Shared Sub', 'isDefault': True,
                    'environmentName': 'AzureCloud', 'tenantId': 'home-tenant'}
        sub_delegated = {'id': sub_id, 'name': 'Shared Sub', 'isDefault': False,
                         'environmentName': 'AzureCloud', 'tenantId': 'delegated-tenant'}

        profile_instance = mock.MagicMock()
        profile_instance.login.return_value = [sub_home, sub_delegated]
        profile_mock.return_value = profile_instance

        # Simulate interactive TTY
        sys_mock.stdin.isatty.return_value = True
        sys_mock.stdout.isatty.return_value = True

        # SubscriptionSelector returns the selected sub
        selector_instance = mock.MagicMock()
        selector_instance.return_value = sub_delegated
        selector_mock.return_value = selector_instance

        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        cmd.cli_ctx.config = mock.MagicMock()
        cmd.cli_ctx.config.getboolean.return_value = True  # login_experience_v2=True

        # Interactive login (no username) with --subscription that matches 2 tenants
        result = login(cmd, tenant='home-tenant', subscription=sub_id)

        # Assert selector was called with the 2 matching subs
        selector_mock.assert_called_once_with([sub_home, sub_delegated])
        # Assert set_active_subscription was called with the selected sub
        profile_instance.set_active_subscription.assert_called_once_with(sub_id)
        # Interactive selector returns None (prints announcement instead)
        self.assertIsNone(result)

    @mock.patch('azure.cli.command_modules.profile.custom.sys')
    @mock.patch('azure.cli.command_modules.profile._subscription_selector.SubscriptionSelector', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_single_filtered_subscription_bypasses_selector(self, profile_mock, selector_mock, sys_mock):
        """--subscription with 1 match should not show interactive selector."""
        sub_id = 'target-sub-id'
        profile_instance = mock.MagicMock()
        profile_instance.login.return_value = [
            {'id': sub_id, 'name': 'Target Sub', 'isDefault': True,
             'environmentName': 'AzureCloud', 'tenantId': 'tenant1'}
        ]
        profile_mock.return_value = profile_instance

        sys_mock.stdin.isatty.return_value = True
        sys_mock.stdout.isatty.return_value = True

        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        cmd.cli_ctx.config = mock.MagicMock()
        cmd.cli_ctx.config.getboolean.return_value = True  # login_experience_v2=True

        result = login(cmd, tenant='tenant1', subscription=sub_id)

        # Selector should not be shown for single filtered match
        selector_mock.assert_not_called()
        self.assertIsNotNone(result)
        self.assertEqual(len(result), 1)

    @mock.patch('azure.cli.command_modules.profile.custom.sys')
    @mock.patch('azure.cli.command_modules.profile._subscription_selector.SubscriptionSelector', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_single_unfiltered_subscription_shows_selector(self, profile_mock, selector_mock, sys_mock):
        """No --subscription with 1 sub should still show selector for backward compatibility."""
        sub = {'id': 'sub-1', 'name': 'Only Sub', 'isDefault': True,
               'environmentName': 'AzureCloud', 'tenantId': 'tenant1'}

        profile_instance = mock.MagicMock()
        profile_instance.login.return_value = [sub]
        profile_mock.return_value = profile_instance

        sys_mock.stdin.isatty.return_value = True
        sys_mock.stdout.isatty.return_value = True

        selector_instance = mock.MagicMock()
        selector_instance.return_value = sub
        selector_mock.return_value = selector_instance

        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        cmd.cli_ctx.config = mock.MagicMock()
        cmd.cli_ctx.config.getboolean.return_value = True  # login_experience_v2=True

        # Interactive login, no --subscription
        result = login(cmd)

        # Selector should be shown even with 1 sub (backward compat)
        selector_mock.assert_called_once_with([sub])
        self.assertIsNone(result)


class TestLoginFederatedCredentialProvider(unittest.TestCase):
    def test_federated_credential_provider_with_federated_token_raises(self):
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()

        with self.assertRaisesRegex(MutuallyExclusiveArgumentError,
                                    "'--federated-token' and '--federated-credential-provider' "
                                    "cannot be used together"):
            login(cmd, service_principal=True, username='app-id', tenant='tenant-id',
                  client_assertion='token', federated_credential_provider='github')

    def test_federated_credential_provider_with_password_raises(self):
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()

        with self.assertRaisesRegex(MutuallyExclusiveArgumentError, "'--federated-credential-provider' cannot be used with '--password'"):
            login(cmd, service_principal=True, username='app-id', tenant='tenant-id',
                  password='secret', federated_credential_provider='github')

    def test_federated_credential_provider_requires_service_principal(self):
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()

        with self.assertRaisesRegex(ArgumentUsageError,
                                    "'--federated-credential-provider' is only applicable with a "
                                    "service principal"):
            login(cmd, federated_credential_provider='github')

    @mock.patch('azure.cli.core.auth.identity.ServicePrincipalAuth.build_credential', autospec=True)
    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_federated_credential_provider_passed_to_build_credential(self, profile_mock, build_credential_mock):
        profile_instance = mock.MagicMock()
        profile_instance.login.return_value = []
        profile_mock.return_value = profile_instance
        build_credential_mock.return_value = {'federated_credential_provider': 'github'}

        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        cmd.cli_ctx.config = mock.MagicMock()
        cmd.cli_ctx.config.getboolean.return_value = False

        login(
            cmd,
            service_principal=True,
            username='app-id',
            tenant='tenant-id',
            scopes=['https://graph.microsoft.com/.default'],
            federated_credential_provider='github'
        )

        build_credential_mock.assert_called_once_with(
            client_secret=None,
            certificate=None,
            use_cert_sn_issuer=None,
            client_assertion=None,
            federated_credential_provider='github'
        )
        assert profile_instance.login.call_args.kwargs['scopes'] == ['https://graph.microsoft.com/.default']

    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    @mock.patch('requests.sessions.Session.request')
    def test_federated_credential_provider_rejects_non_public_cloud(self, request_mock, profile_mock):
        from azure.cli.core.cloud import (
            AZURE_CHINA_CLOUD, AZURE_US_GOV_CLOUD, AZURE_BLEU_CLOUD, AZURE_DELOS_CLOUD, Cloud, CloudEndpoints)

        clouds = [
            AZURE_US_GOV_CLOUD, AZURE_CHINA_CLOUD, AZURE_BLEU_CLOUD, AZURE_DELOS_CLOUD,
            Cloud('CustomGovAlias', endpoints=CloudEndpoints(active_directory='https://login.usgovcloudapi.net')),
            Cloud('CustomChinaAlias', endpoints=CloudEndpoints(active_directory='https://login.partner.microsoftonline.cn')),
            Cloud('AzureCloud', endpoints=CloudEndpoints(active_directory='https://login.microsoftonline.us')),
            Cloud('AzureCloud', endpoints=CloudEndpoints(active_directory='https://custom.example'))
        ]
        for cloud in clouds:
            with self.subTest(cloud=cloud.name):
                cmd = mock.MagicMock()
                cmd.cli_ctx = DummyCli()
                cmd.cli_ctx.cloud = cloud

                with self.assertRaisesRegex(ArgumentUsageError, "only supported in public Azure \\(AzureCloud\\)"):
                    login(cmd, service_principal=True, username='app-id', tenant='tenant-id',
                          federated_credential_provider='github')

        profile_mock.assert_not_called()
        request_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_public_cloud_authority_aliases_are_allowed(self, profile_mock):
        # Only the authority decides support; the cloud name is not trusted.
        from azure.cli.core.cloud import Cloud, CloudEndpoints
        profile_mock.return_value.login.return_value = []
        for name in ('AzureCloud', 'CustomCloud'):
            for host in ('login.microsoftonline.com', 'login.windows.net', 'login.microsoft.com', 'sts.windows.net'):
                with self.subTest(cloud=name, host=host):
                    cmd = mock.MagicMock()
                    cmd.cli_ctx = DummyCli()
                    cmd.cli_ctx.cloud = Cloud(name, endpoints=CloudEndpoints(active_directory=f'https://{host}/'))
                    login(cmd, service_principal=True, username='app-id', tenant='tenant-id',
                          federated_credential_provider='github')

        assert profile_mock.return_value.login.call_count == 8

    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    @mock.patch('requests.get')
    def test_tenant_domain_is_resolved_when_parsing_login(self, get_mock, profile_mock):
        # Goes through the real parser, so argument validators such as validate_tenant run as they do for users.
        # A command-level validator on 'login' would stop them running for every login.
        tenant_id = '00000000-0000-0000-0000-000000000001'
        get_mock.return_value = mock.Mock(
            status_code=200, json=lambda: {'issuer': f'https://login.microsoftonline.com/{tenant_id}/v2.0'})
        profile_mock.return_value.login.return_value = []

        base_args = ['login', '--service-principal', '--username', 'app-id',
                     '--tenant', 'contoso.onmicrosoft.com', '-o', 'none']
        cases = [
            (['--password', 'secret'], {'client_secret': 'secret'}),
            (['--federated-credential-provider', 'github'], {'federated_credential_provider': 'github'}),
            (['--fed-cred-provider', 'github'], {'federated_credential_provider': 'github'}),
        ]
        for credential_args, credential in cases:
            with self.subTest(args=credential_args):
                profile_mock.reset_mock()
                exit_code = DummyCli().invoke(base_args + credential_args)

                assert exit_code == 0
                assert profile_mock.return_value.login.call_args.args[2] == credential
                assert profile_mock.return_value.login.call_args.args[4] == tenant_id

    def test_loading_profile_commands_does_not_import_requests(self):
        # The provider names are argument choices, so they're needed whenever the profile module loads, for example
        # for 'az account show --help'. The token request code, which imports Requests, is only needed to log in.
        import subprocess
        import sys
        code = ('import sys; import azure.cli.command_modules.profile; '
                'print("requests" in sys.modules)')
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
        assert result.stdout.strip() == 'False'

    @mock.patch('azure.cli.command_modules.profile.custom.Profile', autospec=True)
    def test_static_federated_token_still_supports_sovereign_cloud(self, profile_mock):
        from azure.cli.core.cloud import AZURE_US_GOV_CLOUD
        profile_mock.return_value.login.return_value = []
        cmd = mock.MagicMock()
        cmd.cli_ctx = DummyCli()
        cmd.cli_ctx.cloud = AZURE_US_GOV_CLOUD
        cmd.cli_ctx.config = mock.MagicMock()
        cmd.cli_ctx.config.getboolean.return_value = False

        login(cmd, service_principal=True, username='app-id', tenant='tenant-id', client_assertion='static_token')

        assert profile_mock.return_value.login.call_args.args[2] == {'client_assertion': 'static_token'}
