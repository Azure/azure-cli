# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
import io
import json
import unittest
from contextlib import contextmanager
from unittest import mock
from urllib.parse import parse_qs, urlparse
from types import SimpleNamespace
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from urllib.parse import urlparse

from azure.mgmt.web import WebSiteManagementClient
from knack.util import CLIError
from azure.cli.command_modules.appservice import custom
from azure.cli.command_modules.appservice.custom import (
    enable_zip_deploy_functionapp,
    enable_zip_deploy,
    enable_zip_deploy_flex,
    check_flex_app_after_deployment,
    add_remote_build_app_settings,
    remove_remote_build_app_settings,
    config_source_control,
    validate_app_settings_in_scm,
    update_container_settings_functionapp,
    list_function_keys,
    migrate_consumption_to_flex,
    _upgrade_consumption_to_flex_in_place,
    _build_flex_function_app_config,
    _prepare_flex_deployment_storage,
    _prepare_flex_deployment_storage_identity,
    revert_flex_migration,
    assign_identity,
    create_functionapp,
    delete_always_ready_settings,
    get_deployment_configs,
    list_flexconsumption_locations,
    remove_identity,
    set_update_strategy_config,
    show_functionapp,
    update_always_ready_settings,
    update_app_settings_functionapp,
    update_deployment_configs,
    update_runtime_config,
    update_scale_config)
from azure.cli.core.profiles import ResourceType
from azure.cli.core.azclierror import (AzureInternalError, UnclassifiedUserFault, HTTPError)
from azure.cli.core.azclierror import (ResourceNotFoundError, MutuallyExclusiveArgumentError,
                                        RequiredArgumentMissingError, ValidationError, ArgumentUsageError)

TEST_DIR = os.path.abspath(os.path.join(os.path.abspath(__file__), '..'))


def _get_test_cmd():
    from azure.cli.core.mock import DummyCli
    from azure.cli.core import AzCommandsLoader
    from azure.cli.core.commands import AzCliCommand
    cli_ctx = DummyCli()
    loader = AzCommandsLoader(cli_ctx, resource_type=ResourceType.MGMT_APPSERVICE)
    cmd = AzCliCommand(loader, 'test', None)
    cmd.command_kwargs = {'resource_type': ResourceType.MGMT_APPSERVICE}
    cmd.cli_ctx = cli_ctx
    return cmd


def _get_zip_deploy_headers(username, password, cmd_mock_client):
    from urllib3.util import make_headers
    from azure.cli.core.util import get_az_user_agent

    headers = make_headers(basic_auth='{0}:{1}'.format(username, password))
    headers['Content-Type'] = 'application/octet-stream'
    headers['Cache-Control'] = 'no-cache'
    headers['User-Agent'] = get_az_user_agent()
    headers['x-ms-client-request-id'] = cmd_mock_client.data['headers']['x-ms-client-request-id']
    return headers


def _get_flex_zip_deploy_headers(cmd_mock_client):
    from urllib3.util import make_headers
    from azure.cli.core.util import get_az_user_agent

    headers = make_headers()
    headers['Authorization'] = "Bearer 1234"
    headers['Content-Type'] = 'application/zip'
    headers['Cache-Control'] = 'no-cache'
    headers['User-Agent'] = get_az_user_agent()
    headers['x-ms-client-request-id'] = cmd_mock_client.data['headers']['x-ms-client-request-id']
    return headers


class TestFlexAppHealthCheck(unittest.TestCase):
    def setUp(self):
        self.cmd = mock.Mock()
        patches = mock.patch.multiple(custom, _generic_site_operation=mock.DEFAULT, list_host_keys=mock.DEFAULT)
        self.mocks = patches.start()
        self.addCleanup(patches.stop)
        self.site = self.mocks['_generic_site_operation']
        self.keys = self.mocks['list_host_keys']
        self.site.return_value = SimpleNamespace(
            default_host_name='app.azurewebsites.net',
            host_name_ssl_states=[SimpleNamespace(host_type='Standard', name='custom.example.com')])
        self.keys.return_value = SimpleNamespace(master_key='fake-master-key')
        for attribute, target in (
                ('get', 'requests.get'),
                ('sleep', 'azure.cli.command_modules.appservice.custom.time.sleep'),
                ('disable_verify', 'azure.cli.core.util.should_disable_connection_verify')):
            patcher = mock.patch(target)
            setattr(self, attribute, patcher.start())
            self.addCleanup(patcher.stop)
        self.disable_verify.return_value = False
        self.get.return_value.status_code = 200

    def test_functionapp_health_uses_default_hostname(self):
        for hostname in ('app.azurewebsites.net', 'app.azurewebsites.us', 'app.chinacloudsites.cn',
                         'App-unique.westus-01.azurewebsites.net'):
            with self.subTest(hostname=hostname):
                self.site.return_value.default_host_name = hostname
                self.assertEqual(custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app'),
                                 'Deployment was successful.')
                self.get.assert_called_with(
                    'https://{}/admin/host/status'.format(hostname),
                    headers={'x-functions-key': 'fake-master-key'}, verify=True, allow_redirects=False)
        self.site.assert_called_with(self.cmd.cli_ctx, 'rg', 'app', 'get')

    def test_functionapp_health_invalid_hostname_fails_before_keys(self):
        for hostname in (None, '', 123, 'https://app.example.com', 'user@app.example.com',
                         'app.example.com:443', 'app.example.com/path', 'app.example.com?query',
                         'app.example.com#fragment', 'app.example.com\\other', ' app.example.com',
                         'app.example.com\n', 'app..example.com', '-app.example.com',
                         'app-.example.com', 'app%2eexample.com', 'app_example.com',
                         'a' * 64 + '.example.com', '.'.join(['a' * 63] * 4)):
            with self.subTest(hostname=hostname):
                self.site.return_value.default_host_name = hostname
                with self.assertRaisesRegex(ResourceNotFoundError, 'Failed to retrieve Host Uri'):
                    custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
                self.keys.assert_not_called()
                self.get.assert_not_called()

    def test_functionapp_health_redirect_is_terminal(self):
        for status in range(300, 400):
            with self.subTest(status=status):
                self.get.reset_mock()
                self.get.side_effect = [SimpleNamespace(status_code=status),
                                        AssertionError('A redirect must not be retried')]
                with self.assertRaisesRegex(CLIError, 'app appears to be unhealthy'):
                    custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
                self.assertEqual(self.get.call_count, 1)
                self.assertFalse(self.get.call_args.kwargs['allow_redirects'])

    def test_functionapp_health_non_redirect_retries(self):
        for status in (403, 500, 503):
            with self.subTest(status=status):
                self.get.reset_mock()
                self.get.side_effect = [SimpleNamespace(status_code=status, reason='Forbidden'),
                                        SimpleNamespace(status_code=200)]
                self.assertEqual(custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app'),
                                 'Deployment was successful.')
                self.assertEqual(self.get.call_count, 2)

    def test_functionapp_health_retries_are_bounded(self):
        for status in (403, 500):
            with self.subTest(status=status):
                self.get.reset_mock()
                self.get.side_effect = [SimpleNamespace(status_code=status, reason='Forbidden')] * 15 + [
                    AssertionError('Health check exceeded its retry limit')]
                with self.assertRaisesRegex(CLIError, 'app appears to be unhealthy'):
                    custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
                self.assertEqual(self.get.call_count, 15)

    def test_functionapp_health_key_fetch_failure(self):
        self.keys.side_effect = CLIError('Key retrieval failed')
        with self.assertRaisesRegex(ResourceNotFoundError, 'Failed to fetch host key'):
            custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
        self.get.assert_not_called()

    def test_functionapp_health_tls_verification_setting(self):
        self.disable_verify.return_value = True
        custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
        self.assertFalse(self.get.call_args.kwargs['verify'])

    def test_functionapp_health_tls_failure_is_not_suppressed(self):
        from requests.exceptions import SSLError
        self.get.side_effect = SSLError('Certificate verification failed')
        with self.assertRaises(SSLError):
            custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
        self.get.assert_called_once()
        self.assertTrue(self.get.call_args.kwargs['verify'])

    def test_functionapp_health_other_success_status_remains_unhealthy(self):
        self.get.return_value.status_code = 202
        with self.assertRaisesRegex(CLIError, 'app appears to be unhealthy'):
            custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
        self.get.assert_called_once()

    def test_functionapp_health_key_stays_on_default_origin_loopback(self):
        import requests

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.server.observed.append((self.path, self.headers.get('x-functions-key')))
                self.send_response(302 if self.server.redirect_target else 200)
                if self.server.redirect_target:
                    self.send_header('Location', self.server.redirect_target)
                self.end_headers()

            def log_message(self, format, *args):
                pass

        servers = []
        for _ in range(2):
            server = HTTPServer(('127.0.0.1', 0), Handler)
            server.observed = []
            server.redirect_target = None
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
            self.addCleanup(server.server_close)
            self.addCleanup(thread.join, 5)
            self.addCleanup(server.shutdown)
            thread.start()
            servers.append(server)

        default, other = servers
        origins = {
            'app.azurewebsites.net': 'http://127.0.0.1:{}'.format(default.server_port),
            'custom.example.com': 'http://127.0.0.1:{}'.format(other.server_port)
        }
        session = requests.Session()
        session.trust_env = False
        self.addCleanup(session.close)

        def loopback_get(url, **kwargs):
            parsed = urlparse(url)
            # Keep real Requests redirect handling, but send initial requests only to loopback.
            return session.get(origins[parsed.hostname] + parsed.path, timeout=5, **kwargs)

        self.get.side_effect = loopback_get
        with self.subTest(disclosure_path='custom hostname first'):
            self.assertEqual(custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app'),
                             'Deployment was successful.')
            self.assertEqual(other.observed, [])
            self.assertEqual(default.observed, [('/admin/host/status', 'fake-master-key')])

        default.observed.clear()
        other.observed.clear()
        self.site.return_value.host_name_ssl_states = [
            SimpleNamespace(host_type='Standard', name='app.azurewebsites.net')]
        default.redirect_target = origins['custom.example.com'] + '/redirect-target'
        with self.subTest(disclosure_path='cross-origin redirect'):
            with self.assertRaisesRegex(CLIError, 'app appears to be unhealthy'):
                custom.check_flex_app_after_deployment(self.cmd, 'rg', 'app')
            self.assertEqual(other.observed, [])
            self.assertEqual(default.observed, [('/admin/host/status', 'fake-master-key')])


class TestFunctionappMocked(unittest.TestCase):
    def setUp(self):
        self.client = WebSiteManagementClient(mock.MagicMock(), '123455678')

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.parse_resource_id')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.enable_zip_deploy')
    @mock.patch('azure.cli.command_modules.appservice.custom.add_remote_build_app_settings')
    def test_functionapp_zip_deploy_flow(self,
                                         add_remote_build_app_settings_mock,
                                         enable_zip_deploy_mock,
                                         is_flex_functionapp_mock,
                                         parse_resource_id_mock,
                                         web_client_factory_mock):
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        # action
        enable_zip_deploy_functionapp(cmd_mock, 'rg', 'name', 'src', build_remote=True, timeout=None, slot=None)

        # assert
        parse_resource_id_mock.assert_called_once()
        enable_zip_deploy_mock.assert_called_once()
        add_remote_build_app_settings_mock.assert_called_once()

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.parse_resource_id')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.enable_zip_deploy')
    @mock.patch('azure.cli.command_modules.appservice.custom.remove_remote_build_app_settings')
    def test_functionapp_zip_deploy_flow(self,
                                         remove_remote_build_app_settings_mock,
                                         enable_zip_deploy_mock,
                                         is_flex_functionapp_mock,
                                         parse_resource_id_mock,
                                         web_client_factory_mock):
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        # action
        enable_zip_deploy_functionapp(cmd_mock, 'rg', 'name', 'src', build_remote=False, timeout=None, slot=None)

        # assert
        parse_resource_id_mock.assert_called_once()
        enable_zip_deploy_mock.assert_called_once()
        remove_remote_build_app_settings_mock.assert_called_once()

    @mock.patch('azure.cli.command_modules.appservice.custom.check_language_runtime')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.parse_resource_id')
    @mock.patch('azure.cli.command_modules.appservice.custom.validate_zip_deploy_app_setting_exists')
    @mock.patch('azure.cli.command_modules.appservice.custom.upload_zip_to_storage')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_plan_consumption', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=False)
    def test_functionapp_linux_consumption_non_remote_build(self,
                                                            is_flex_functionapp_mock,
                                                            is_plan_consumption_mock,
                                                            upload_zip_to_storage_mock,
                                                            validate_zip_deploy_app_setting_exists_mock,
                                                            parse_resource_id_mock,
                                                            web_client_factory_mock,
                                                            check_language_runtime_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        appservice_mock = mock.Mock()
        appservice_mock.reserved = True  # Marked app service as Linux

        web_client_mock = mock.Mock()
        web_client_mock.web_apps = mock.Mock()
        web_client_mock.web_apps.get = mock.Mock(return_value=appservice_mock)
        web_client_factory_mock.return_value = web_client_mock

        # action
        # Linux Consumption app should use update-storage to deploy when not using remote build
        enable_zip_deploy_functionapp(cmd_mock, 'rg', 'name', 'src', build_remote=False, timeout=None, slot=None)

        # assert
        web_client_mock.web_apps.get.assert_called_with('rg', 'name')
        upload_zip_to_storage_mock.assert_called_with(cmd_mock, 'rg', 'name', 'src', None)

    @mock.patch('azure.cli.command_modules.appservice.custom.check_language_runtime')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.parse_resource_id')
    @mock.patch('azure.cli.command_modules.appservice.custom.validate_zip_deploy_app_setting_exists')
    @mock.patch('azure.cli.command_modules.appservice.custom.upload_zip_to_storage')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_plan_consumption', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=False)
    def test_functionapp_linux_consumption_non_remote_build_with_slot(self,
                                                            is_flex_functionapp_mock,
                                                            is_plan_consumption_mock,
                                                            upload_zip_to_storage_mock,
                                                            validate_zip_deploy_app_setting_exists_mock,
                                                            parse_resource_id_mock,
                                                            web_client_factory_mock,
                                                            check_language_runtime_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        appservice_mock = mock.Mock()
        appservice_mock.reserved = True  # Marked app service as Linux

        web_client_mock = mock.Mock()
        web_client_mock.web_apps = mock.Mock()
        web_client_mock.web_apps.get = mock.Mock(return_value=appservice_mock)
        web_client_factory_mock.return_value = web_client_mock

        # action
        # Linux Consumption app should use update-storage to deploy when not using remote build
        enable_zip_deploy_functionapp(cmd_mock, 'rg', 'name', 'src', build_remote=False, timeout=None, slot='slot')

        # assert
        web_client_mock.web_apps.get.assert_called_with('rg', 'name')
        upload_zip_to_storage_mock.assert_called_with(cmd_mock, 'rg', 'name', 'src', 'slot')

    @mock.patch('azure.cli.command_modules.appservice.custom.check_language_runtime')
    @mock.patch('azure.cli.command_modules.appservice.custom.add_remote_build_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.parse_resource_id')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.enable_zip_deploy')
    def test_functionapp_remote_build_supports_linux(self,
                                                     enable_zip_deploy_mock,
                                                     is_flex_functionapp_mock,
                                                     parse_resource_id_mock,
                                                     web_client_factory_mock,
                                                     add_remote_build_app_settings_mock,
                                                     check_language_runtime_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        appservice_mock = mock.Mock()
        appservice_mock.reserved = True  # Marked app service as Linux

        web_client_mock = mock.Mock()
        web_client_mock.web_apps = mock.Mock()
        web_client_mock.web_apps.get = mock.Mock(return_value=appservice_mock)
        web_client_factory_mock.return_value = web_client_mock

        # action
        enable_zip_deploy_functionapp(cmd_mock, 'rg', 'name', 'src', build_remote=True, timeout=None, slot=None)

        # assert
        web_client_mock.web_apps.get.assert_called_with('rg', 'name')
        enable_zip_deploy_mock.assert_called_with(cmd_mock, 'rg', 'name', 'src', None, None)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://mock-scm')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_runtime_config')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers_flex')
    @mock.patch('requests.post', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._check_zip_deployment_status_flex')
    def test_enable_zip_deploy_flex(self,
                                    check_zip_deployment_status_mock,
                                    requests_post_mock,
                                    get_scm_site_headers_flex_mock,
                                    get_runtime_config_mock,
                                    get_scm_url_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        response = mock.MagicMock()
        response.status_code = 202
        requests_post_mock.return_value = response

        get_runtime_config_mock.return_value = {
            "name": "java",
        }

        expected_zip_deploy_headers = _get_flex_zip_deploy_headers(cmd_mock.cli_ctx)
        get_scm_site_headers_flex_mock.return_value = expected_zip_deploy_headers

        # action
        with mock.patch('builtins.open', new_callable=mock.mock_open, read_data='zip-content'):
            enable_zip_deploy_flex(cmd_mock, 'rg', 'name', 'src', slot=None, build_remote=True)

        # assert
        requests_post_mock.assert_called_with('https://mock-scm/api/publish?RemoteBuild=True&Deployer=az_cli', data='zip-content',
                                              headers=expected_zip_deploy_headers, verify=mock.ANY)
        # TODO improve authorization matcher
        check_zip_deployment_status_mock.assert_called_with(cmd_mock, 'rg', 'name',
                                                            'https://mock-scm/api/deployments/latest', None)

    @mock.patch('time.sleep')
    @mock.patch('requests.get', autospec=True)
    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.list_host_keys')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_host_url',
                return_value='https://mock-func.azurewebsites.net')
    def test_check_flex_app_after_deployment_success(self,
                                                     get_host_url_mock,
                                                     list_host_keys_mock,
                                                     should_disable_verify_mock,
                                                     requests_get_mock,
                                                     sleep_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        list_host_keys_mock.return_value = mock.Mock(master_key='master-key')
        response = mock.Mock(status_code=200, reason='OK')
        requests_get_mock.return_value = response

        # action
        result = check_flex_app_after_deployment(cmd_mock, 'rg', 'name')

        # assert
        self.assertEqual(result, "Deployment was successful.")
        requests_get_mock.assert_called_with('https://mock-func.azurewebsites.net/admin/host/status',
                                             headers={"x-functions-key": 'master-key'},
                                             verify=True, allow_redirects=False)

    @mock.patch('time.sleep')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_host_url', side_effect=ValueError())
    def test_check_flex_app_after_deployment_host_url_fetch_failure(self,
                                                                    get_host_url_mock,
                                                                    sleep_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        with self.assertRaises(ResourceNotFoundError):
            check_flex_app_after_deployment(cmd_mock, 'rg', 'name')

        # assert
        get_host_url_mock.assert_called_once_with(cmd_mock, 'rg', 'name')

    @mock.patch('time.sleep')
    @mock.patch('azure.cli.command_modules.appservice.custom.list_host_keys', side_effect=Exception())
    @mock.patch('azure.cli.command_modules.appservice.custom._get_host_url',
                return_value='https://mock-func.azurewebsites.net')
    def test_check_flex_app_after_deployment_host_key_fetch_failure(self,
                                                                    get_host_url_mock,
                                                                    list_host_keys_mock,
                                                                    sleep_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        with self.assertRaises(ResourceNotFoundError):
            check_flex_app_after_deployment(cmd_mock, 'rg', 'name')

        # assert
        list_host_keys_mock.assert_called_once_with(cmd_mock, 'rg', 'name')

    @mock.patch('time.sleep')
    @mock.patch('requests.get', autospec=True)
    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.list_host_keys')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_host_url',
                return_value='https://mock-func.azurewebsites.net')
    def test_check_flex_app_after_deployment_ip_restriction(self,
                                                            get_host_url_mock,
                                                            list_host_keys_mock,
                                                            should_disable_verify_mock,
                                                            requests_get_mock,
                                                            sleep_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        list_host_keys_mock.return_value = mock.Mock(master_key='master-key')
        requests_get_mock.return_value = mock.Mock(status_code=403, reason='Ip Forbidden')

        # action
        result = check_flex_app_after_deployment(cmd_mock, 'rg', 'name')

        # assert
        self.assertEqual(result, "Deployment was successful but health check failed due to IP restriction.")

    @mock.patch('time.sleep')
    @mock.patch('requests.get', autospec=True)
    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.list_host_keys')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_host_url',
                return_value='https://mock-func.azurewebsites.net')
    def test_check_flex_app_after_deployment_unhealthy(self,
                                                       get_host_url_mock,
                                                       list_host_keys_mock,
                                                       should_disable_verify_mock,
                                                       requests_get_mock,
                                                       sleep_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        list_host_keys_mock.return_value = mock.Mock(master_key='master-key')
        requests_get_mock.return_value = mock.Mock(status_code=500, reason='Internal Server Error')

        # action
        with self.assertRaises(CLIError):
            check_flex_app_after_deployment(cmd_mock, 'rg', 'name')

        # assert
        self.assertEqual(requests_get_mock.call_count, 15)


    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', side_effect=ValueError())
    def test_enable_zip_deploy_remote_build_no_scm_site(self,
                                                        get_scm_url_mock,
                                                        get_scm_headers_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        # action
        # When the function app is created before 8/1/2019, it cannot use remote build
        with self.assertRaises(CLIError):
            enable_zip_deploy(cmd_mock, 'rg', 'name', 'src', slot=None)

        # assert
        get_scm_url_mock.assert_called_with(cmd_mock, 'rg', 'name', None)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://mock-scm')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('requests.post', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._check_zip_deployment_status')
    def test_enable_zip_deploy_accepted(self,
                                        check_zip_deployment_status_mock,
                                        requests_post_mock,
                                        web_client_factory_mock,
                                        get_scm_url_mock,
                                        get_scm_headers_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        response = mock.MagicMock()
        response.status_code = 202
        requests_post_mock.return_value = response

        appservice_mock = mock.Mock()
        appservice_mock.kind = "functionapp"

        web_client_mock = mock.Mock()
        web_client_mock.web_apps = mock.Mock()
        web_client_mock.web_apps.get = mock.Mock(return_value=appservice_mock)
        web_client_factory_mock.return_value = web_client_mock

        expected_zip_deploy_headers = _get_zip_deploy_headers('usr', 'pwd', cmd_mock.cli_ctx)
        get_scm_headers_mock.return_value = expected_zip_deploy_headers

        # action
        with mock.patch('builtins.open', new_callable=mock.mock_open, read_data='zip-content'):
            enable_zip_deploy(cmd_mock, 'rg', 'name', 'src', slot=None)

        # assert
        requests_post_mock.assert_called_with('https://mock-scm/api/zipdeploy?isAsync=true&Deployer=az_cli_functions', data='zip-content',
                                              headers=expected_zip_deploy_headers, verify=mock.ANY)
        # TODO improve authorization matcher
        check_zip_deployment_status_mock.assert_called_with(cmd_mock, 'rg', 'name',
                                                            'https://mock-scm/api/deployments/latest', mock.ANY, None)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://mock-scm')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('requests.post', autospec=True)
    def test_enable_zip_deploy_conflict(self,
                                        requests_post_mock,
                                        web_client_factory_mock,
                                        get_scm_url_mock,
                                        get_scm_headers_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        response = mock.MagicMock()
        response.status_code = 409
        requests_post_mock.return_value = response

        appservice_mock = mock.Mock()
        appservice_mock.kind = "functionapp"

        web_client_mock = mock.Mock()
        web_client_mock.web_apps = mock.Mock()
        web_client_mock.web_apps.get = mock.Mock(return_value=appservice_mock)
        web_client_factory_mock.return_value = web_client_mock

        expected_zip_deploy_headers = _get_zip_deploy_headers('usr', 'pwd', cmd_mock.cli_ctx)
        get_scm_headers_mock.return_value = expected_zip_deploy_headers

        # action
        with mock.patch('builtins.open', new_callable=mock.mock_open, read_data='zip-content'):
            with self.assertRaises(UnclassifiedUserFault):
                enable_zip_deploy(cmd_mock, 'rg', 'name', 'src', slot=None)

        # assert
        requests_post_mock.assert_called_with('https://mock-scm/api/zipdeploy?isAsync=true&Deployer=az_cli_functions', data='zip-content',
                                              headers=expected_zip_deploy_headers, verify=mock.ANY)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://mock-scm')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('requests.post', autospec=True)
    def test_enable_zip_deploy_service_unavailable(self,
                                                   requests_post_mock,
                                                   web_client_factory_mock,
                                                   get_scm_url_mock,
                                                   get_scm_headers_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        response = mock.MagicMock()
        response.status_code = 503
        requests_post_mock.return_value = response

        appservice_mock = mock.Mock()
        appservice_mock.kind = "functionapp"

        web_client_mock = mock.Mock()
        web_client_mock.web_apps = mock.Mock()
        web_client_mock.web_apps.get = mock.Mock(return_value=appservice_mock)
        web_client_factory_mock.return_value = web_client_mock


        expected_zip_deploy_headers = _get_zip_deploy_headers('usr', 'pwd', cmd_mock.cli_ctx)
        get_scm_headers_mock.return_value = expected_zip_deploy_headers

        # action
        with mock.patch('builtins.open', new_callable=mock.mock_open, read_data='zip-content'):
            with self.assertRaises(AzureInternalError):
                enable_zip_deploy(cmd_mock, 'rg', 'name', 'src', slot=None)

        # assert
        requests_post_mock.assert_called_with('https://mock-scm/api/zipdeploy?isAsync=true&Deployer=az_cli_functions', data='zip-content',
                                              headers=expected_zip_deploy_headers, verify=mock.ANY)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_app_settings_from_scm', return_value={
        'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'
    })
    def test_validate_app_settings_in_scm_should_have(self, get_app_settings_from_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        should_have = ['SCM_DO_BUILD_DURING_DEPLOYMENT']

        # action
        result = validate_app_settings_in_scm(cmd_mock, 'rg', 'name', slot=None, should_have=should_have)

        # assert
        self.assertTrue(result)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_app_settings_from_scm', return_value={
        'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'
    })
    def test_validate_app_settings_in_scm_should_not_have(self, get_app_settings_from_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        should_not_have = ['ENABLE_ORYX_BUILD']

        # action
        result = validate_app_settings_in_scm(cmd_mock, 'rg', 'name', slot=None, should_not_have=should_not_have)

        # assert
        self.assertTrue(result)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_app_settings_from_scm', return_value={
        'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'
    })
    def test_validate_app_settings_in_scm_should_contain(self, get_app_settings_from_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        should_contain = {'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'}

        # action
        result = validate_app_settings_in_scm(cmd_mock, 'rg', 'name', slot=None, should_contain=should_contain)

        # assert
        self.assertTrue(result)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_app_settings_from_scm', return_value={
        'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'
    })
    def test_validate_app_settings_in_scm_should_have_failure(self, get_app_settings_from_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        should_have = ['ENABLE_ORYX_BUILD']

        # action
        result = validate_app_settings_in_scm(cmd_mock, 'rg', 'name', slot=None, should_have=should_have)

        # assert
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_app_settings_from_scm', return_value={
        'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'
    })
    def test_validate_app_Settings_in_scm_should_not_have_failure(self, get_app_settings_from_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        should_not_have = ['SCM_DO_BUILD_DURING_DEPLOYMENT']

        # action
        result = validate_app_settings_in_scm(cmd_mock, 'rg', 'name', slot=None, should_not_have=should_not_have)

        # assert
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_app_settings_from_scm', return_value={
        'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'
    })
    def test_validate_app_settings_in_scm_should_contain_failure(self, get_app_settings_from_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        should_contain = {'SCM_DO_BUILD_DURING_DEPLOYMENT': 'false'}

        # action
        result = validate_app_settings_in_scm(cmd_mock, 'rg', 'name', slot=None, should_contain=should_contain)

        # assert
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.appservice.custom.check_language_runtime')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp')
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom.update_functionapp_polling', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.update_container_settings', autospec=True)
    def test_update_container_settings_functionapp(self,
                                                   update_container_settings_mock,
                                                   update_functionapp_polling_mock,
                                                   site_op_mock,
                                                   is_centauri_functionapp_mock,
                                                   check_language_runtime_mock):
        # prepare
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        Site, DaprConfig, ResourceConfig = cmd_mock.get_models('Site', 'DaprConfig', 'ResourceConfig')
        site = Site(dapr_config=None, location='westus', name='name', resource_config=ResourceConfig())
        site_op_mock.return_value = site

        is_centauri_functionapp_mock.return_value = True

        check_language_runtime_mock.return_value = True

        # action
        update_container_settings_functionapp(cmd_mock, 'rg', 'name', workload_profile_name='d4', cpu=0.5, memory='1Gi')

        # assert
        updated_site = site
        updated_site.dapr_config = DaprConfig()
        update_functionapp_polling_mock.assert_called_with(cmd_mock, 'rg', 'name', updated_site)


    @mock.patch('azure.cli.command_modules.appservice.custom.validate_app_settings_in_scm', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.update_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.delete_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_app_settings', return_value=[])
    def test_add_remote_build_app_settings_add_scm_do_build_during_deployment(self,
                                                                              get_app_settings_mock,
                                                                              delete_app_settings_mock,
                                                                              update_app_settings_mock,
                                                                              validate_app_settings_in_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        add_remote_build_app_settings(cmd_mock, 'rg', 'name', slot=None)

        # assert
        update_app_settings_mock.assert_called_with(cmd_mock, 'rg', 'name', ['SCM_DO_BUILD_DURING_DEPLOYMENT=true'], None)
        validate_app_settings_in_scm_mock.assert_called_with(cmd_mock, 'rg', 'name', None,
                                                             should_contain={'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'},
                                                             should_not_have=[])

    @mock.patch('azure.cli.command_modules.appservice.custom.validate_app_settings_in_scm',
                return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.update_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.delete_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_app_settings', return_value=[
        {
            'name': 'WEBSITE_RUN_FROM_PACKAGE',
            'value': 'https://microsoft.com'
        },
        {
            'name': 'ENABLE_ORYX_BUILD',
            'value': 'true'
        }
    ])
    def test_add_remote_build_app_settings_remove_unnecessary_app_settings(self,
                                                                           get_app_settings_mock,
                                                                           delete_app_settings_mock,
                                                                           update_app_settings_mock,
                                                                           validate_app_settings_in_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        add_remote_build_app_settings(cmd_mock, 'rg', 'name', slot=None)

        # assert
        delete_app_settings_mock.assert_any_call(cmd_mock, 'rg', 'name', ['WEBSITE_RUN_FROM_PACKAGE'], None)
        delete_app_settings_mock.assert_any_call(cmd_mock, 'rg', 'name', ['ENABLE_ORYX_BUILD'], None)
        validate_app_settings_in_scm_mock.assert_called_with(cmd_mock, 'rg', 'name', None,
                                                             should_contain={'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'},
                                                             should_not_have=['WEBSITE_RUN_FROM_PACKAGE', 'ENABLE_ORYX_BUILD'])

    @mock.patch('azure.cli.command_modules.appservice.custom.validate_app_settings_in_scm', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.update_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.delete_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_app_settings', return_value=[{
        'name': 'SCM_DO_BUILD_DURING_DEPLOYMENT',
        'value': 'false'
    }])
    def test_add_remote_build_app_settings_change_scm_do_build_during_deployment(self,
                                                                                 get_app_settings_mock,
                                                                                 delete_app_settings_mock,
                                                                                 update_app_settings_mock,
                                                                                 validate_app_settings_in_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        add_remote_build_app_settings(cmd_mock, 'rg', 'name', slot=None)

        # assert
        update_app_settings_mock.assert_called_with(cmd_mock, 'rg', 'name', ['SCM_DO_BUILD_DURING_DEPLOYMENT=true'], None)
        validate_app_settings_in_scm_mock.assert_called_with(cmd_mock, 'rg', 'name', None,
                                                             should_contain={'SCM_DO_BUILD_DURING_DEPLOYMENT': 'true'},
                                                             should_not_have=[])

    @mock.patch('azure.cli.command_modules.appservice.custom.validate_app_settings_in_scm', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.update_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.delete_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_app_settings', return_value=[{
        'name': 'SCM_DO_BUILD_DURING_DEPLOYMENT',
        'value': 'true'
    }])
    def test_add_remote_build_app_settings_do_nothing(self,
                                                      get_app_settings_mock,
                                                      delete_app_settings_mock,
                                                      update_app_settings_mock,
                                                      validate_app_settings_in_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        add_remote_build_app_settings(cmd_mock, 'rg', 'name', slot=None)

        # assert
        update_app_settings_mock.assert_not_called()
        validate_app_settings_in_scm_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom.validate_app_settings_in_scm', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.update_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.delete_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_app_settings', return_value=[])
    def test_remove_remote_build_app_settings_disable_scm_do_build_during_deployment(self,
                                                                                     get_app_settings_mock,
                                                                                     delete_app_settings_mock,
                                                                                     update_app_settings_mock,
                                                                                     validate_app_settings_in_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        remove_remote_build_app_settings(cmd_mock, 'rg', 'name', slot=None)

        # assert
        update_app_settings_mock.assert_called_with(cmd_mock, 'rg', 'name', ['SCM_DO_BUILD_DURING_DEPLOYMENT=false'], None)
        validate_app_settings_in_scm_mock.assert_called_with(cmd_mock, 'rg', 'name', None,
                                                             should_contain={'SCM_DO_BUILD_DURING_DEPLOYMENT': 'false'})

    @mock.patch('azure.cli.command_modules.appservice.custom.validate_app_settings_in_scm', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.update_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.delete_app_settings')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_app_settings', return_value=[{
        'name': 'SCM_DO_BUILD_DURING_DEPLOYMENT',
        'value': 'false'
    }])
    def test_remove_remote_build_app_settings_do_nothing(self,
                                                         get_app_settings_mock,
                                                         delete_app_settings_mock,
                                                         update_app_settings_mock,
                                                         validate_app_settings_in_scm_mock):
        # prepare
        cmd_mock = _get_test_cmd()

        # action
        remove_remote_build_app_settings(cmd_mock, 'rg', 'name', slot=None)

        # assert
        update_app_settings_mock.assert_not_called()
        validate_app_settings_in_scm_mock.assert_not_called()


    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.utils._get_location_from_webapp')
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.LongRunningOperation.__call__', autospec=True)
    def test_config_source_control(self,
                                   long_running_operation_mock,
                                   site_op_mock,
                                   location_mock,
                                   web_client_factory_mock):
        # prepare
        client = mock.Mock()
        web_client_factory_mock.return_value = client

        location_mock.return_value = mock.MagicMock()

        site_op_mock.return_value = mock.MagicMock()

        cmd_mock = _get_test_cmd()

        SiteSourceControl, GitHubActionConfiguration, GitHubActionContainerConfiguration = cmd_mock.get_models('SiteSourceControl', 'GitHubActionConfiguration', 'GitHubActionContainerConfiguration')
        container_config = GitHubActionContainerConfiguration(username="username", password="password")
        github_action_config = GitHubActionConfiguration(container_configuration=container_config)
        source_control = SiteSourceControl(git_hub_action_configuration=github_action_config)

        long_running_operation_mock.return_value = source_control

        # action
        response = config_source_control(cmd_mock, 'rg', 'functionapp', 'https://github.com/yugang/azure-site-test')

        # assert
        self.assertEqual(response.git_hub_action_configuration.container_configuration.password, None)

    def test_flex_parse_raw_stacks_handles_empty_app_settings_dictionary(self):
        from azure.cli.command_modules.appservice.custom import _FlexFunctionAppStackRuntimeHelper

        # prepare
        cmd_mock = _get_test_cmd()
        go_stack = {
            'name': 'go',
            'properties': {'majorVersions': [{'minorVersions': [{
                'value': '1.0',
                'stackSettings': {'linuxRuntimeSettings': {
                    'appSettingsDictionary': {},
                    'Sku': [{'skuCode': 'FC1'}],
                    'gitHubActionSettings': {'isSupported': True},
                    'appInsightsSettings': {'isSupported': True},
                    'isDefault': True,
                }},
            }]}]},
        }

        # action
        with mock.patch.object(_FlexFunctionAppStackRuntimeHelper,
                               'get_flex_raw_function_app_stacks',
                               return_value=[go_stack]):
            matched = _FlexFunctionAppStackRuntimeHelper(cmd_mock, 'westcentralus', 'go').resolve('go', '1.0')

        # assert
        self.assertEqual(matched.name, 'go')
        self.assertEqual(matched.version, '1.0')

    def test_flex_parse_raw_stacks_prefers_functions_worker_runtime_when_present(self):
        # FUNCTIONS_WORKER_RUNTIME overrides runtime['name'] when set (e.g., dotnet-isolated under the dotnet stack).
        from azure.cli.command_modules.appservice.custom import _FlexFunctionAppStackRuntimeHelper

        # prepare
        cmd_mock = _get_test_cmd()
        dotnet_isolated_stack = {
            'name': 'dotnet',
            'properties': {'majorVersions': [{'minorVersions': [{
                'value': '8.0',
                'stackSettings': {'linuxRuntimeSettings': {
                    'appSettingsDictionary': {'FUNCTIONS_WORKER_RUNTIME': 'dotnet-isolated'},
                    'Sku': [{'skuCode': 'FC1'}],
                    'gitHubActionSettings': {'isSupported': True},
                    'appInsightsSettings': {'isSupported': True},
                    'isDefault': True,
                }},
            }]}]},
        }

        # action
        with mock.patch.object(_FlexFunctionAppStackRuntimeHelper,
                               'get_flex_raw_function_app_stacks',
                               return_value=[dotnet_isolated_stack]):
            matched = _FlexFunctionAppStackRuntimeHelper(
                cmd_mock, 'westcentralus', 'dotnet-isolated').resolve('dotnet-isolated', '8.0')

        # assert
        self.assertEqual(matched.name, 'dotnet-isolated')

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    def test_list_function_keys_unwraps_broken_string_dictionary(self, web_client_factory_mock):
        # azure-mgmt-web 11.0.0 deserializes flat dictionary responses with .properties = None
        from azure.mgmt.web import models as _models
        from azure.mgmt.web._utils.model_base import _deserialize

        broken = _deserialize(
            _models.StringDictionary,
            {'default': 'vvrX4LJY1JWbimFI28UM', 'myCustomKey': 'abc'})
        self.assertIsNone(broken.properties)

        cmd_mock = _get_test_cmd()
        client_mock = mock.MagicMock()
        client_mock.web_apps.list_function_keys.return_value = broken
        web_client_factory_mock.return_value = client_mock

        result = list_function_keys(cmd_mock, 'rg', 'app', 'httpget')

        self.assertEqual(result, {'default': 'vvrX4LJY1JWbimFI28UM', 'myCustomKey': 'abc'})
        client_mock.web_apps.list_function_keys.assert_called_once_with('rg', 'app', 'httpget')
        client_mock.web_apps.list_function_keys_slot.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    def test_list_function_keys_uses_properties_when_sdk_returns_enveloped_response(self, web_client_factory_mock):
        # Prefers .properties when populated (forward-compatible with a future SDK fix)
        fixed = mock.MagicMock()
        fixed.properties = {'default': 'abc'}

        cmd_mock = _get_test_cmd()
        client_mock = mock.MagicMock()
        client_mock.web_apps.list_function_keys_slot.return_value = fixed
        web_client_factory_mock.return_value = client_mock

        result = list_function_keys(cmd_mock, 'rg', 'app', 'httpget', slot='staging')

        self.assertEqual(result, {'default': 'abc'})
        client_mock.web_apps.list_function_keys_slot.assert_called_once_with('rg', 'app', 'httpget', 'staging')
        client_mock.web_apps.list_function_keys.assert_not_called()


class TestFlexMigrationInPlaceMocked(unittest.TestCase):
    """Unit tests for the --in-place flag on flex-migration start."""

    def test_in_place_payload_matches_create(self):
        flex_sku = {
            'functionAppConfigProperties': {'runtime': {'name': 'python', 'version': '3.11'}},
            'instanceMemoryMB': [{'isDefault': True, 'size': 2048}],
            'maximumInstanceCount': {'defaultValue': 100}
        }
        auth_config = {
            'type': 'StorageAccountConnectionString',
            'storageAccountConnectionStringName': 'DEPLOYMENT_STORAGE_CONNECTION_STRING'
        }

        config = _build_flex_function_app_config(
            'https://storage.blob.core.windows.net/deployment', auth_config, flex_sku,
            None, None, ['function=2'])

        self.assertEqual(config, {
            'deployment': {
                'storage': {
                    'type': 'blobContainer',
                    'value': 'https://storage.blob.core.windows.net/deployment',
                    'authentication': auth_config
                }
            },
            'runtime': {'name': 'python', 'version': '3.11'},
            'scaleAndConcurrency': {
                'maximumInstanceCount': 100,
                'instanceMemoryMB': 2048,
                'alwaysReady': [{'name': 'function', 'instanceCount': 2}]
            }
        })

    def test_in_place_put_uses_same_site_and_preserves_plan(self):
        original_plan_id = '/subscriptions/sub/resourceGroups/src-rg/providers/Microsoft.Web/serverfarms/cv1-plan'
        source = mock.MagicMock()
        source.location = 'eastus'
        source.server_farm_id = original_plan_id
        source.identity = None
        flex_client = mock.MagicMock()
        flex_client.web_apps.list_application_settings.return_value.properties = {
            'AzureWebJobsStorage': 'source-connection-string'
        }
        matched_runtime = mock.MagicMock()
        matched_runtime.sku = {
            'functionAppConfigProperties': {'runtime': {'name': 'python', 'version': '3.11'}},
            'instanceMemoryMB': [{'isDefault': True, 'size': 2048}],
            'maximumInstanceCount': {'defaultValue': 100}
        }

        patches = {
            '_prepare_flex_deployment_storage': mock.DEFAULT,
            '_FlexFunctionAppStackRuntimeHelper': mock.DEFAULT,
            '_prepare_flex_deployment_storage_identity': mock.DEFAULT,
            'web_client_factory': mock.DEFAULT,
            'LongRunningOperation': mock.DEFAULT,
            'get_functionapp': mock.DEFAULT
        }
        with mock.patch.multiple('azure.cli.command_modules.appservice.custom', **patches) as mocks:
            mocks['_prepare_flex_deployment_storage'].return_value = {
                'app_settings_to_add': [],
                'function_app_config': {
                    'deployment': {
                        'storage': {
                            'type': 'blobContainer',
                            'value': 'https://storage.blob.core.windows.net/deployment',
                            'authentication': {
                                'type': 'StorageAccountConnectionString',
                                'storageAccountConnectionStringName': 'AzureWebJobsStorage'
                            }
                        }
                    }
                }
            }
            mocks['_FlexFunctionAppStackRuntimeHelper'].return_value.resolve.return_value = matched_runtime
            mocks['web_client_factory'].return_value = flex_client

            _upgrade_consumption_to_flex_in_place(
                _get_test_cmd(), source, 'src-rg', 'src-app', 'storage', None, None,
                None, None, 'python', '3.11', None, None, None)

        flex_client.web_apps.begin_create_or_update.assert_called_once()
        resource_group, name, payload = flex_client.web_apps.begin_create_or_update.call_args.args
        self.assertEqual((resource_group, name), ('src-rg', 'src-app'))
        self.assertEqual(payload, {
            'location': 'eastus',
            'sku': {'name': 'FlexConsumption'},
            'properties': {
                'serverFarmId': original_plan_id,
                'functionAppConfig': {
                    'deployment': {
                        'storage': {
                            'type': 'blobContainer',
                            'value': 'https://storage.blob.core.windows.net/deployment',
                            'authentication': {
                                'type': 'StorageAccountConnectionString',
                                'storageAccountConnectionStringName': 'AzureWebJobsStorage'
                            }
                        }
                    }
                }
            }
        })
        flex_client.web_apps.update_application_settings.assert_not_called()
        flex_client.app_service_plans.begin_create_or_update.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom._validate_and_get_deployment_storage')
    def test_in_place_rejects_unsupported_deployment_storage(self, validate_storage_mock):
        flex_sku = {
            'functionAppConfigProperties': {'runtime': {'name': 'python', 'version': '3.11'}},
            'instanceMemoryMB': [{'isDefault': True, 'size': 2048}],
            'maximumInstanceCount': {'defaultValue': 100}
        }
        for sku, hns_enabled, expected_error in [
                ('Premium_LRS', False, 'Premium deployment storage'),
                ('Standard_LRS', True, 'ADLS Gen2 deployment storage')]:
            with self.subTest(sku=sku, hns_enabled=hns_enabled):
                deployment_storage = mock.MagicMock()
                deployment_storage.sku.name = sku
                deployment_storage.is_hns_enabled = hns_enabled
                validate_storage_mock.return_value = deployment_storage

                with self.assertRaises(ValidationError) as ctx:
                    _prepare_flex_deployment_storage(
                        _get_test_cmd(), 'src-rg', 'src-app', 'storage-name', None,
                        'StorageAccountConnectionString', None, 'eastus', flex_sku,
                        None, None, None, validate_for_in_place=True)

                self.assertIn(expected_error, str(ctx.exception))

    def test_in_place_requires_user_assigned_identity_value(self):
        cmd_mock = _get_test_cmd()
        source = mock.MagicMock()
        source.location = 'eastus'

        with self.assertRaises(ArgumentUsageError) as ctx:
            _upgrade_consumption_to_flex_in_place(
                cmd_mock, source, 'src-rg', 'src-app', 'storage-name', None, None,
                'UserAssignedIdentity', None, 'python', '3.11', None, None, None)

        self.assertIn('--deployment-storage-auth-value is required', str(ctx.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom._get_storage_connection_string')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_or_create_deployment_storage_container')
    @mock.patch('azure.cli.command_modules.appservice.custom._validate_and_get_deployment_storage')
    def test_flex_storage_setup_preserves_existing_connection_string_setting(
            self, validate_storage_mock, get_container_mock, get_connection_string_mock):
        deployment_storage = mock.MagicMock()
        deployment_storage.primary_endpoints.blob = 'https://storage.blob.core.windows.net/'
        validate_storage_mock.return_value = deployment_storage
        container = mock.MagicMock()
        container.name = 'deployment'
        get_container_mock.return_value = container
        flex_sku = {
            'functionAppConfigProperties': {'runtime': {'name': 'python', 'version': '3.11'}},
            'instanceMemoryMB': [{'isDefault': True, 'size': 2048}],
            'maximumInstanceCount': {'defaultValue': 100}
        }

        setup = _prepare_flex_deployment_storage(
            _get_test_cmd(), 'src-rg', 'src-app', 'storage-name', 'deployment',
            'StorageAccountConnectionString', 'CUSTOM_DEPLOYMENT_STORAGE', 'eastus', flex_sku,
            None, None, None, {'CUSTOM_DEPLOYMENT_STORAGE': 'existing-value'})

        self.assertEqual(setup['app_settings_to_add'], [])
        self.assertEqual(
            setup['function_app_config']['deployment']['storage']['authentication']
            ['storageAccountConnectionStringName'],
            'CUSTOM_DEPLOYMENT_STORAGE')
        get_connection_string_mock.assert_not_called()

    def test_in_place_polling_failure_retains_side_effects(self):
        source = mock.MagicMock()
        source.location = 'eastus'
        source.server_farm_id = 'cv1-plan-id'
        source.identity = None
        flex_client = mock.MagicMock()
        flex_client.web_apps.list_application_settings.return_value.properties = {
            'AzureWebJobsStorage': 'original-value'
        }
        matched_runtime = mock.MagicMock()
        matched_runtime.sku = {
            'functionAppConfigProperties': {'runtime': {'name': 'python', 'version': '3.11'}},
            'instanceMemoryMB': [{'isDefault': True, 'size': 2048}],
            'maximumInstanceCount': {'defaultValue': 100}
        }
        storage_setup = {
            'app_settings_to_add': [{'name': 'DEPLOYMENT_STORAGE_CONNECTION_STRING', 'value': 'new-value'}],
            'function_app_config': {'deployment': {'storage': {'authentication': {
                'type': 'StorageAccountConnectionString'}}}}
        }
        identity_changes = {'identity_added': True}

        patches = {
            '_prepare_flex_deployment_storage': mock.DEFAULT,
            '_prepare_flex_deployment_storage_identity': mock.DEFAULT,
            '_rollback_flex_deployment_storage_identity': mock.DEFAULT,
            '_cleanup_flex_deployment_storage': mock.DEFAULT,
            '_FlexFunctionAppStackRuntimeHelper': mock.DEFAULT,
            'web_client_factory': mock.DEFAULT,
            'LongRunningOperation': mock.DEFAULT
        }
        with mock.patch.multiple('azure.cli.command_modules.appservice.custom', **patches) as mocks:
            mocks['_prepare_flex_deployment_storage'].return_value = storage_setup
            mocks['_prepare_flex_deployment_storage_identity'].return_value = identity_changes
            mocks['_FlexFunctionAppStackRuntimeHelper'].return_value.resolve.return_value = matched_runtime
            mocks['web_client_factory'].return_value = flex_client
            mocks['LongRunningOperation'].return_value.side_effect = RuntimeError('upgrade failed')

            with self.assertRaisesRegex(RuntimeError, 'upgrade failed'):
                _upgrade_consumption_to_flex_in_place(
                    _get_test_cmd(), source, 'src-rg', 'src-app', 'storage', 'separate-storage', None,
                    None, None, 'python', '3.11', None, None, None)

        self.assertEqual(flex_client.web_apps.update_application_settings.call_count, 1)
        mocks['_rollback_flex_deployment_storage_identity'].assert_not_called()
        mocks['_cleanup_flex_deployment_storage'].assert_not_called()

    def test_in_place_put_rejection_rolls_back_only_unchanged_setting(self):
        source = mock.MagicMock()
        source.location = 'eastus'
        source.server_farm_id = 'cv1-plan-id'
        source.identity = None
        flex_client = mock.MagicMock()
        flex_client.web_apps.list_application_settings.side_effect = [
            mock.MagicMock(properties={'AzureWebJobsStorage': 'original-value'}),
            mock.MagicMock(properties={
                'AzureWebJobsStorage': 'original-value',
                'DEPLOYMENT_STORAGE_CONNECTION_STRING': 'new-value',
                'CONCURRENT_SETTING': 'preserve-me'
            })
        ]
        flex_client.web_apps.begin_create_or_update.side_effect = RuntimeError('request rejected')
        matched_runtime = mock.MagicMock()
        matched_runtime.sku = {
            'functionAppConfigProperties': {'runtime': {'name': 'python', 'version': '3.11'}},
            'instanceMemoryMB': [{'isDefault': True, 'size': 2048}],
            'maximumInstanceCount': {'defaultValue': 100}
        }
        storage_setup = {
            'app_settings_to_add': [{'name': 'DEPLOYMENT_STORAGE_CONNECTION_STRING', 'value': 'new-value'}],
            'function_app_config': {'deployment': {'storage': {'authentication': {
                'type': 'StorageAccountConnectionString'}}}}
        }
        identity_changes = {'identity_added': True}

        patches = {
            '_prepare_flex_deployment_storage': mock.DEFAULT,
            '_prepare_flex_deployment_storage_identity': mock.DEFAULT,
            '_rollback_flex_deployment_storage_identity': mock.DEFAULT,
            '_cleanup_flex_deployment_storage': mock.DEFAULT,
            '_FlexFunctionAppStackRuntimeHelper': mock.DEFAULT,
            'web_client_factory': mock.DEFAULT
        }
        with mock.patch.multiple('azure.cli.command_modules.appservice.custom', **patches) as mocks:
            mocks['_prepare_flex_deployment_storage'].return_value = storage_setup
            mocks['_prepare_flex_deployment_storage_identity'].return_value = identity_changes
            mocks['_FlexFunctionAppStackRuntimeHelper'].return_value.resolve.return_value = matched_runtime
            mocks['web_client_factory'].return_value = flex_client

            with self.assertRaisesRegex(RuntimeError, 'request rejected'):
                _upgrade_consumption_to_flex_in_place(
                    _get_test_cmd(), source, 'src-rg', 'src-app', 'storage', 'separate-storage', None,
                    None, None, 'python', '3.11', None, None, None)

        self.assertEqual(flex_client.web_apps.update_application_settings.call_count, 2)
        restored_settings = flex_client.web_apps.update_application_settings.call_args.args[2]
        self.assertEqual(restored_settings.properties, {
            'AzureWebJobsStorage': 'original-value',
            'CONCURRENT_SETTING': 'preserve-me'
        })
        mocks['_rollback_flex_deployment_storage_identity'].assert_called_once_with(
            mock.ANY, 'src-rg', 'src-app', identity_changes)
        mocks['_cleanup_flex_deployment_storage'].assert_called_once_with(
            mock.ANY, 'src-rg', storage_setup)

    @mock.patch('azure.cli.command_modules.appservice.custom._assign_deployment_storage_managed_identity_role')
    @mock.patch('azure.cli.command_modules.appservice.custom.'
                '_has_deployment_storage_role_assignment_on_resource', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.assign_identity')
    def test_in_place_prepares_user_assigned_identity(
            self, assign_identity_mock, has_role_assignment_mock, assign_role_mock):
        cmd_mock = _get_test_cmd()
        deployment_storage = mock.MagicMock()
        deployment_identity = mock.MagicMock()
        deployment_identity.principal_id = 'identity-principal-id'

        assignment = mock.MagicMock()
        assignment.id = 'role-assignment-id'
        assign_role_mock.return_value = assignment
        storage_setup = {
            'deployment_storage': deployment_storage,
            'deployment_storage_name': 'storage-name',
            'deployment_storage_auth_value': 'identity-resource-id',
            'user_assigned_identity': deployment_identity,
            'function_app_config': {
                'deployment': {'storage': {'authentication': {'type': 'UserAssignedIdentity'}}}
            }
        }

        changes = _prepare_flex_deployment_storage_identity(
            cmd_mock, 'src-rg', 'src-app', storage_setup)

        assign_identity_mock.assert_called_once_with(
            cmd_mock, 'src-rg', 'src-app', ['identity-resource-id'])
        has_role_assignment_mock.assert_called_once_with(
            cmd_mock.cli_ctx, deployment_storage, 'identity-principal-id')
        assign_role_mock.assert_called_once_with(
            cmd_mock.cli_ctx, deployment_storage, 'identity-principal-id')
        self.assertTrue(changes['identity_added'])
        self.assertEqual(changes['role_assignment_id'], 'role-assignment-id')

    @mock.patch('azure.cli.command_modules.appservice.custom._assign_deployment_storage_managed_identity_role')
    @mock.patch('azure.cli.command_modules.appservice.custom.'
                '_has_deployment_storage_role_assignment_on_resource', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.assign_identity')
    def test_in_place_prepares_system_assigned_identity(
            self, assign_identity_mock, has_role_assignment_mock, assign_role_mock):
        cmd_mock = _get_test_cmd()
        deployment_storage = mock.MagicMock()
        deployment_storage.id = 'storage-resource-id'
        assigned_identity = mock.MagicMock()
        assigned_identity.principal_id = 'system-principal-id'
        assign_identity_mock.return_value = assigned_identity
        assignment = mock.MagicMock()
        assignment.id = 'role-assignment-id'
        assign_role_mock.return_value = assignment
        storage_setup = {
            'deployment_storage': deployment_storage,
            'deployment_storage_name': 'storage-name',
            'deployment_storage_auth_value': None,
            'function_app_config': {
                'deployment': {'storage': {'authentication': {'type': 'SystemAssignedIdentity'}}}
            }
        }

        changes = _prepare_flex_deployment_storage_identity(
            cmd_mock, 'src-rg', 'src-app', storage_setup)

        assign_identity_mock.assert_called_once_with(
            cmd_mock, 'src-rg', 'src-app', ['[system]'])
        has_role_assignment_mock.assert_called_once_with(
            cmd_mock.cli_ctx, deployment_storage, 'system-principal-id')
        assign_role_mock.assert_called_once_with(
            cmd_mock.cli_ctx, deployment_storage, 'system-principal-id')
        self.assertTrue(changes['identity_added'])

    def test_in_place_rejects_target_name_arg(self):
        """--in-place with --name should raise MutuallyExclusiveArgumentError."""
        cmd_mock = _get_test_cmd()
        with self.assertRaises(MutuallyExclusiveArgumentError):
            migrate_consumption_to_flex(cmd_mock,
                                        source_resource_group='src-rg',
                                        source_name='src-app',
                                        resource_group=None,
                                        name='target-app',
                                        in_place=True)

    def test_in_place_rejects_target_resource_group_arg(self):
        """--in-place with --resource-group should raise MutuallyExclusiveArgumentError."""
        cmd_mock = _get_test_cmd()
        with self.assertRaises(MutuallyExclusiveArgumentError):
            migrate_consumption_to_flex(cmd_mock,
                                        source_resource_group='src-rg',
                                        source_name='src-app',
                                        resource_group='target-rg',
                                        name=None,
                                        in_place=True)

    def test_in_place_rejects_both_target_args(self):
        """--in-place with both --name and --resource-group should raise MutuallyExclusiveArgumentError."""
        cmd_mock = _get_test_cmd()
        with self.assertRaises(MutuallyExclusiveArgumentError):
            migrate_consumption_to_flex(cmd_mock,
                                        source_resource_group='src-rg',
                                        source_name='src-app',
                                        resource_group='target-rg',
                                        name='target-app',
                                        in_place=True)

    def test_side_by_side_requires_name(self):
        """Side-by-side (no --in-place) without --name should raise RequiredArgumentMissingError."""
        cmd_mock = _get_test_cmd()
        with self.assertRaises(RequiredArgumentMissingError):
            migrate_consumption_to_flex(cmd_mock,
                                        source_resource_group='src-rg',
                                        source_name='src-app',
                                        resource_group='target-rg',
                                        name=None,
                                        in_place=False)

    def test_side_by_side_requires_resource_group(self):
        """Side-by-side (no --in-place) without --resource-group should raise RequiredArgumentMissingError."""
        cmd_mock = _get_test_cmd()
        with self.assertRaises(RequiredArgumentMissingError):
            migrate_consumption_to_flex(cmd_mock,
                                        source_resource_group='src-rg',
                                        source_name='src-app',
                                        resource_group=None,
                                        name='target-app',
                                        in_place=False)

    def test_side_by_side_unchanged(self):
        source = mock.MagicMock()
        source.location = 'eastus'
        source.name = 'src-app'
        site_configs = mock.MagicMock()
        result = mock.sentinel.result
        patches = {
            'get_mgmt_service_client': mock.DEFAULT,
            'list_flexconsumption_locations': mock.DEFAULT,
            '_is_linux_consumption_function_app': mock.DEFAULT,
            'validate_flex_migration_eligibility_for_linux_consumption_app': mock.DEFAULT,
            'list_slots': mock.DEFAULT,
            'get_site_configs': mock.DEFAULT,
            '_get_functionapp_runtime_info_helper': mock.DEFAULT,
            'create_functionapp': mock.DEFAULT,
            '_migrate_app_settings': mock.DEFAULT,
            '_migrate_site_configs': mock.DEFAULT,
            '_migrate_site_properties': mock.DEFAULT,
            '_migrate_basic_publishing_credentials_policies': mock.DEFAULT,
            'get_functionapp': mock.DEFAULT
        }
        with mock.patch.multiple('azure.cli.command_modules.appservice.custom', **patches) as mocks:
            mocks['get_mgmt_service_client'].return_value.web_apps.get.return_value = source
            mocks['list_flexconsumption_locations'].return_value = [{'name': 'eastus'}]
            mocks['_is_linux_consumption_function_app'].return_value = True
            mocks['validate_flex_migration_eligibility_for_linux_consumption_app'].return_value = (True, [])
            mocks['list_slots'].return_value = []
            mocks['get_site_configs'].return_value = site_configs
            mocks['_get_functionapp_runtime_info_helper'].return_value = {
                'app_runtime': 'python',
                'app_runtime_version': '3.11'
            }
            mocks['get_functionapp'].return_value = result

            actual = migrate_consumption_to_flex(
                _get_test_cmd(), 'src-rg', 'src-app', resource_group='target-rg', name='target-app',
                storage_account='storage', skip_managed_identities=True, skip_access_restrictions=True,
                skip_storage_mount=True, skip_hostnames=True, skip_cors=True)

        self.assertIs(actual, result)
        mocks['create_functionapp'].assert_called_once_with(
            mock.ANY, 'target-rg', 'target-app', 'storage', flexconsumption_location='eastus',
            runtime='python', runtime_version='3.11', maximum_instance_count=None)
        mocks['_migrate_app_settings'].assert_called_once_with(
            mock.ANY, 'src-rg', 'src-app', 'target-rg', 'target-app', 'storage', host_storage_reused=False,
            deployment_storage_setting='DEPLOYMENT_STORAGE_CONNECTION_STRING')

    @mock.patch('azure.cli.command_modules.appservice.custom.get_mgmt_service_client')
    @mock.patch('azure.cli.command_modules.appservice.custom.list_flexconsumption_locations', return_value=[{'name': 'eastus'}])
    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=True)
    def test_in_place_rejects_already_flex(self, is_flex_mock, list_locations_mock, get_client_mock):
        """--in-place on an already-Flex app should raise ValidationError."""
        cmd_mock = _get_test_cmd()
        # Mock the web client to return a site
        client_mock = mock.MagicMock()
        site_mock = mock.MagicMock()
        site_mock.kind = 'functionapp,linux'
        site_mock.name = 'src-app'
        client_mock.web_apps.get.return_value = site_mock
        get_client_mock.return_value = client_mock

        with self.assertRaises(ValidationError) as ctx:
            migrate_consumption_to_flex(cmd_mock,
                                        source_resource_group='src-rg',
                                        source_name='src-app',
                                        in_place=True)
        self.assertIn('already on Flex Consumption', str(ctx.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.get_mgmt_service_client')
    @mock.patch('azure.cli.command_modules.appservice.custom.list_flexconsumption_locations', return_value=[{'name': 'eastus'}])
    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom._is_linux_consumption_function_app', return_value=False)
    def test_in_place_rejects_non_consumption(self, is_linux_consumption_mock, is_flex_mock,
                                               list_locations_mock, get_client_mock):
        """--in-place on a non-Consumption app should raise ValidationError."""
        cmd_mock = _get_test_cmd()
        client_mock = mock.MagicMock()
        site_mock = mock.MagicMock()
        site_mock.kind = 'functionapp'
        site_mock.name = 'src-app'
        client_mock.web_apps.get.return_value = site_mock
        get_client_mock.return_value = client_mock

        with self.assertRaises(ValidationError) as ctx:
            migrate_consumption_to_flex(cmd_mock,
                                        source_resource_group='src-rg',
                                        source_name='src-app',
                                        in_place=True)
        self.assertIn('not on a Linux Dynamic (Consumption) plan', str(ctx.exception))


class TestFlexMigrationRevertMocked(unittest.TestCase):

    @mock.patch('azure.cli.command_modules.appservice.custom.get_raw_functionapp',
                return_value={'properties': {'sku': 'Dynamic'}})
    def test_revert_rejects_non_flex_app(self, get_raw_functionapp_mock):
        cmd_mock = _get_test_cmd()

        with self.assertRaises(ValidationError) as ctx:
            revert_flex_migration(cmd_mock, 'src-rg', 'src-app')

        self.assertIn('not on Flex Consumption', str(ctx.exception))
        get_raw_functionapp_mock.assert_called_once_with(cmd_mock.cli_ctx, 'src-rg', 'src-app')

    @mock.patch('azure.cli.command_modules.appservice.custom.get_functionapp')
    @mock.patch('azure.cli.command_modules.appservice.custom.LongRunningOperation')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_raw_functionapp',
                return_value={'location': 'North Central US (Stage)',
                              'properties': {'sku': 'FlexConsumption'}})
    def test_revert_submits_dynamic_sku(self, get_raw_functionapp_mock, web_client_factory_mock,
                                        long_running_operation_mock, get_functionapp_mock):
        cmd_mock = _get_test_cmd()
        result_mock = mock.sentinel.result
        get_functionapp_mock.return_value = result_mock

        client_mock = mock.MagicMock()
        poller_mock = client_mock.web_apps.begin_create_or_update.return_value
        web_client_factory_mock.return_value = client_mock

        result = revert_flex_migration(cmd_mock, 'src-rg', 'src-app')

        self.assertIs(result, result_mock)
        request = client_mock.web_apps.begin_create_or_update.call_args.args[2]
        self.assertEqual(request, {
            'kind': 'functionapp,linux',
            'location': 'North Central US (Stage)',
            'properties': {
                'reserved': True,
                'sku': 'Dynamic'
            },
            'sku': {'name': 'Dynamic'}
        })
        client_mock.web_apps.get.assert_not_called()
        long_running_operation_mock.assert_called_once_with(cmd_mock.cli_ctx)
        long_running_operation_mock.return_value.assert_called_once_with(poller_mock)
        get_functionapp_mock.assert_called_once_with(cmd_mock, 'src-rg', 'src-app')


_REGISTRY_SUBSCRIPTION = '00000000-0000-0000-0000-000000000000'
_REGISTRY_SITE = 'subscriptions/{}/resourceGroups/rg/providers/Microsoft.Web/sites/app'.format(_REGISTRY_SUBSCRIPTION)
_REGISTRY_IDENTITY = ('/subscriptions/{}/resourceGroups/rg/providers/Microsoft.ManagedIdentity/'
                      'userAssignedIdentities/acr-pull'.format(_REGISTRY_SUBSCRIPTION))
_REGISTRY_DIGEST = 'sha256:' + 'a' * 64
_REGISTRY_SECRET = 'SENTINEL-REGISTRY-PASSWORD-2f9c'


def _flex_blob_site():
    return {
        'id': '/' + _REGISTRY_SITE,
        'name': 'app',
        'kind': 'functionapp,linux',
        'location': 'East US',
        'tags': {'team': 'functions'},
        'properties': {
            'sku': 'FlexConsumption',
            'serverFarmId': '/subscriptions/{}/resourceGroups/rg/providers/Microsoft.Web/serverfarms/plan'.format(
                _REGISTRY_SUBSCRIPTION),
            'unknownSiteProperty': {'keep': True},
            'functionAppConfig': {
                'deployment': {
                    'storage': {
                        'type': 'blobContainer',
                        'value': 'https://sa.blob.core.windows.net/app-package-app',
                        'authentication': {
                            'type': 'StorageAccountConnectionString',
                            'userAssignedIdentityResourceId': None,
                            'storageAccountConnectionStringName': 'DEPLOYMENT_STORAGE_CONNECTION_STRING'
                        }
                    }
                },
                'runtime': {'name': 'python', 'version': '3.11'},
                'scaleAndConcurrency': {
                    'alwaysReady': [{'name': 'http', 'instanceCount': 1}],
                    'maximumInstanceCount': 40,
                    'instanceMemoryMB': 4096,
                    'triggers': {'http': {'perInstanceConcurrency': 8}}
                },
                'siteUpdateStrategy': {'type': 'RollingUpdate'},
                'unknownFunctionAppConfigProperty': {'keep': True}
            }
        }
    }


def _non_flex_site():
    site = _flex_blob_site()
    site['properties']['sku'] = 'Dynamic'
    del site['properties']['functionAppConfig']
    return site


def _flex_registry_site():
    # Shape returned by the service: runtime is null and the fields of other authentication modes are null.
    site = _flex_blob_site()
    function_app_config = site['properties']['functionAppConfig']
    function_app_config['runtime'] = None
    function_app_config['deployment']['storage'] = {
        'type': 'Registry',
        'value': 'myacr.azurecr.io/app:v1',
        'authentication': {
            'type': 'UserAssignedIdentity',
            'userAssignedIdentityResourceId': _REGISTRY_IDENTITY,
            'storageAccountConnectionStringName': None,
            'usernameSettingName': None,
            'passwordSettingName': None,
            'serverUrl': None
        }
    }
    return site


def _with_registry_storage(site, storage):
    function_app_config = site['properties']['functionAppConfig']
    del function_app_config['runtime']
    function_app_config['deployment']['storage'] = storage
    return site


class _FakeArmSite:
    """Stands in for ARM behind requests.Session.send, so the real send_raw_request builds, sends and logs requests.

    Stores one site, echoes accepted PUT bodies, and serves a sentinel secret from the app settings endpoint.
    """

    def __init__(self, site, put_error=None):
        self.site = site
        self.put_error = put_error
        self.requests = []

    def send(self, _session, request, **_kwargs):
        import requests
        body = json.loads(request.body) if request.body else None
        self.requests.append((request.method, request.url, body))
        status, payload = 200, self.site
        if '/config/appsettings/list' in request.url:
            payload = {'properties': {'REGISTRY_PASSWORD': _REGISTRY_SECRET}}
        elif request.method == 'PUT':
            if self.put_error:
                status, payload = 400, self.put_error
            else:
                self.site = payload = body
        response = requests.Response()
        response.status_code = status
        response.reason = 'OK' if status == 200 else 'Bad Request'
        response.headers['Content-Type'] = 'application/json'
        response._content = json.dumps(payload).encode()  # pylint: disable=protected-access
        response.raw = mock.Mock()
        response.raw.stream.return_value = iter([response._content])  # pylint: disable=protected-access
        response.url = request.url
        return response

    def calls(self):
        return [(method, urlparse(url).path.lstrip('/'), parse_qs(urlparse(url).query)['api-version'][0])
                for method, url, _ in self.requests]


@contextmanager
def _fake_arm(site, put_error=None):
    arm = _FakeArmSite(site, put_error)
    with mock.patch('requests.Session.send', autospec=True, side_effect=arm.send), \
            mock.patch('azure.cli.core._profile.Profile.get_raw_token',
                       return_value=(('Bearer', 'token', None), _REGISTRY_SUBSCRIPTION, 'tenant')), \
            mock.patch('azure.cli.command_modules.appservice.utils.get_subscription_id',
                       return_value=_REGISTRY_SUBSCRIPTION), \
            mock.patch('azure.cli.core.commands.client_factory.get_subscription_id',
                       return_value=_REGISTRY_SUBSCRIPTION):
        yield arm


class TestFlexRegistryDeploymentConfigMocked(unittest.TestCase):
    """`functionapp deployment config set/show` and `functionapp show` with Registry storage, asserted on the HTTP
    requests sent to ARM."""

    def setUp(self):
        self.cmd = _get_test_cmd()

    def test_set_switches_blob_app_to_registry_with_exact_payload(self):
        basic_args = {'deployment_image_auth_type': 'Basic', 'deployment_image_username_setting': 'REGISTRY_USERNAME',
                      'deployment_image_password_setting': 'REGISTRY_PASSWORD'}
        basic_auth = {'type': 'Basic', 'usernameSettingName': 'REGISTRY_USERNAME',
                      'passwordSettingName': 'REGISTRY_PASSWORD'}
        cases = [
            ('Anonymous, tag only', 'mcr.microsoft.com/azure-functions/dotnet-isolated:4-dotnet-isolated8.0',
             {'deployment_image_auth_type': 'Anonymous'}, {'type': 'Anonymous'}),
            ('SystemAssignedIdentity, digest only', 'myacr.azurecr.io/app@' + _REGISTRY_DIGEST,
             {'deployment_image_auth_type': 'SystemAssignedIdentity'}, {'type': 'SystemAssignedIdentity'}),
            ('UserAssignedIdentity, tag and digest', 'myacr.azurecr.io/app:v1@' + _REGISTRY_DIGEST,
             {'deployment_image_auth_type': 'UserAssignedIdentity', 'deployment_image_identity': _REGISTRY_IDENTITY},
             {'type': 'UserAssignedIdentity', 'userAssignedIdentityResourceId': _REGISTRY_IDENTITY}),
            ('Basic', 'registry.contoso.com:5000/team/app:v1', basic_args, basic_auth),
        ]
        for case, image, auth_args, authentication in cases:
            with self.subTest(case):
                storage = {'type': 'Registry', 'value': image, 'authentication': authentication}
                with _fake_arm(_flex_blob_site()) as arm:
                    result = update_deployment_configs(self.cmd, 'rg', 'app', deployment_image=image, **auth_args)
                    shown = get_deployment_configs(self.cmd, 'rg', 'app')

                self.assertEqual(arm.calls(), [('GET', _REGISTRY_SITE, '2025-05-01'),
                                               ('PUT', _REGISTRY_SITE, '2025-05-01'),
                                               ('GET', _REGISTRY_SITE, '2023-12-01')])
                self.assertEqual(arm.requests[1][2], _with_registry_storage(_flex_blob_site(), storage))
                self.assertEqual(result, {'storage': storage})
                self.assertEqual(shown, {'storage': storage})

    def test_show_preserves_registry_configuration_and_keeps_blob_requests_unchanged(self):
        registry_deployment = _flex_registry_site()['properties']['functionAppConfig']['deployment']
        blob_deployment = _flex_blob_site()['properties']['functionAppConfig']['deployment']
        cases = [
            ('functionapp show, Registry', show_functionapp, _flex_registry_site,
             ['2023-12-01', '2023-12-01'], _flex_registry_site()),
            ('functionapp show, blob', show_functionapp, _flex_blob_site,
             ['2023-12-01', '2023-12-01'], _flex_blob_site()),
            ('deployment config show, Registry', get_deployment_configs, _flex_registry_site,
             ['2023-12-01'], registry_deployment),
            ('deployment config show, blob', get_deployment_configs, _flex_blob_site,
             ['2023-12-01'], blob_deployment),
        ]
        for case, show, site, api_versions, expected in cases:
            with self.subTest(case):
                with _fake_arm(site()) as arm:
                    result = show(self.cmd, 'rg', 'app')

                self.assertEqual(arm.calls(), [('GET', _REGISTRY_SITE, version) for version in api_versions])
                self.assertEqual(result, expected)

    def test_show_keeps_non_flex_apps_and_slots_on_the_existing_sdk_path(self):
        for slot in (None, 'staging'):
            with self.subTest(slot=slot):
                app, config = mock.Mock(), mock.Mock()
                with _fake_arm(_non_flex_site()) as arm, \
                        mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation',
                                   side_effect=[app, config]) as operation, \
                        mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp',
                                   return_value=False), \
                        mock.patch('azure.cli.command_modules.appservice.custom._rename_server_farm_props') as rename, \
                        mock.patch('azure.cli.command_modules.appservice.custom._fill_ftp_publishing_url') as fill_ftp:
                    result = show_functionapp(self.cmd, 'rg', 'app', slot)

                self.assertEqual(arm.calls(), [('GET', _REGISTRY_SITE, '2023-12-01')])
                self.assertEqual(operation.call_args_list, [
                    mock.call(self.cmd.cli_ctx, 'rg', 'app', 'get', slot),
                    mock.call(self.cmd.cli_ctx, 'rg', 'app', 'get_configuration', slot)])
                self.assertIs(result, app)
                self.assertIs(app.site_config, config)
                rename.assert_called_once_with(app)
                fill_ftp.assert_called_once_with(self.cmd, app, 'rg', 'app', slot)

    def test_set_on_registry_app_keeps_the_unspecified_image_or_authentication(self):
        cases = [
            ('image only', {'deployment_image': 'myacr.azurecr.io/app:v2'},
             {'type': 'Registry', 'value': 'myacr.azurecr.io/app:v2',
              'authentication': {'type': 'UserAssignedIdentity',
                                 'userAssignedIdentityResourceId': _REGISTRY_IDENTITY}}),
            ('authentication only', {'deployment_image_auth_type': 'SystemAssignedIdentity'},
             {'type': 'Registry', 'value': 'myacr.azurecr.io/app:v1',
              'authentication': {'type': 'SystemAssignedIdentity'}}),
        ]
        for case, args, storage in cases:
            with self.subTest(case):
                with _fake_arm(_flex_registry_site()) as arm:
                    update_deployment_configs(self.cmd, 'rg', 'app', **args)

                self.assertEqual([method for method, _, _ in arm.requests], ['GET', 'PUT'])
                self.assertEqual(arm.requests[1][2], _with_registry_storage(_flex_registry_site(), storage))

    def test_set_rejects_invalid_registry_arguments_without_writing(self):
        image_args = {'deployment_image': 'myacr.azurecr.io/app:v1', 'deployment_image_auth_type': 'Anonymous'}
        basic_args = {'deployment_image_auth_type': 'Basic', 'deployment_image_username_setting': 'REGISTRY_USERNAME',
                      'deployment_image_password_setting': 'REGISTRY_PASSWORD'}
        cases = [
            ('authentication argument without type', _flex_registry_site,
             {'deployment_image_identity': _REGISTRY_IDENTITY}, RequiredArgumentMissingError),
            ('empty image', _flex_registry_site,
             {'deployment_image': ''}, RequiredArgumentMissingError),
            ('empty user-assigned identity', _flex_registry_site,
             {'deployment_image_auth_type': 'UserAssignedIdentity', 'deployment_image_identity': ''},
             RequiredArgumentMissingError),
            ('Basic without password setting', _flex_registry_site,
             {'deployment_image_auth_type': 'Basic', 'deployment_image_username_setting': 'REGISTRY_USERNAME'},
             RequiredArgumentMissingError),
            ('identity with Basic', _flex_registry_site,
             dict(basic_args, deployment_image_identity=_REGISTRY_IDENTITY), ArgumentUsageError),
            ('Registry and blob arguments together', _flex_blob_site,
             dict(image_args, deployment_storage_auth_type='SystemAssignedIdentity'), MutuallyExclusiveArgumentError),
            ('switch from blob without authentication', _flex_blob_site,
             {'deployment_image': 'myacr.azurecr.io/app:v1'}, RequiredArgumentMissingError),
            ('switch from blob without image', _flex_blob_site,
             {'deployment_image_auth_type': 'Anonymous'}, RequiredArgumentMissingError),
            ('blob arguments on a Registry app', _flex_registry_site,
             {'deployment_storage_auth_type': 'SystemAssignedIdentity'}, ValidationError),
        ]
        for case, site, args, error in cases:
            with self.subTest(case):
                with _fake_arm(site()) as arm, self.assertRaises(error):
                    update_deployment_configs(self.cmd, 'rg', 'app', **args)
                self.assertNotIn('PUT', [method for method, _, _ in arm.requests])

    def test_set_requires_nonempty_image_and_authentication_on_existing_registry_apps(self):
        cases = [
            ('value', {'deployment_image_auth_type': 'Anonymous'}, '--deployment-image',
             [mock.sentinel.missing, None, '']),
            ('authentication', {'deployment_image': 'myacr.azurecr.io/app:v2'}, '--deployment-image-auth-type',
             [mock.sentinel.missing, None, {}, {'type': None}, {'type': ''}]),
        ]
        for field, args, required_argument, invalid_values in cases:
            for value in invalid_values:
                with self.subTest(field=field, value=value):
                    site = _flex_registry_site()
                    storage = site['properties']['functionAppConfig']['deployment']['storage']
                    if value is mock.sentinel.missing:
                        del storage[field]
                    else:
                        storage[field] = value
                    with _fake_arm(site) as arm:
                        with self.assertRaisesRegex(RequiredArgumentMissingError, required_argument):
                            update_deployment_configs(self.cmd, 'rg', 'app', **args)
                    self.assertNotIn('PUT', [method for method, _, _ in arm.requests])

    def test_set_can_repair_registry_storage_with_missing_image_and_authentication(self):
        site = _flex_registry_site()
        site['properties']['functionAppConfig']['deployment']['storage'].update(value=None, authentication=None)
        storage = {'type': 'Registry', 'value': 'myacr.azurecr.io/app:v2', 'authentication': {'type': 'Anonymous'}}
        with _fake_arm(site) as arm:
            result = update_deployment_configs(self.cmd, 'rg', 'app', deployment_image=storage['value'],
                                               deployment_image_auth_type='Anonymous')

        self.assertEqual([method for method, _, _ in arm.requests], ['GET', 'PUT'])
        self.assertEqual(arm.requests[-1][2], _with_registry_storage(site, storage))
        self.assertEqual(result, {'storage': storage})

    def test_set_surfaces_service_rejection_and_show_confirms_the_previous_config(self):
        # The CLI doesn't parse image references; the service rejects invalid ones with a field-scoped error.
        field_error = {'Code': 'BadRequest', 'Message': 'The parameter Site.FunctionAppConfig.Deployment.Storage.Value '
                                                        'has an invalid value.'}
        with _fake_arm(_flex_registry_site(), put_error=field_error) as arm:
            with self.assertRaises(HTTPError) as error:
                update_deployment_configs(self.cmd, 'rg', 'app', deployment_image='myacr.azurecr.io/App:Latest!')
            shown = get_deployment_configs(self.cmd, 'rg', 'app')

        self.assertIn('Site.FunctionAppConfig.Deployment.Storage.Value', str(error.exception))
        self.assertEqual([method for method, _, _ in arm.requests], ['GET', 'PUT', 'GET'])
        self.assertEqual(arm.requests[1][2]['properties']['functionAppConfig']['deployment']['storage']['value'],
                         'myacr.azurecr.io/App:Latest!')
        self.assertEqual(shown, _flex_registry_site()['properties']['functionAppConfig']['deployment'])

    def test_set_and_show_log_setting_names_but_never_registry_secrets(self):
        with _fake_arm(_flex_blob_site()), \
                self.assertLogs('cli.azure.cli.core.util', level='DEBUG') as logs:
            outputs = [
                update_deployment_configs(
                    self.cmd, 'rg', 'app', deployment_image='myacr.azurecr.io/app:v1',
                    deployment_image_auth_type='Basic', deployment_image_username_setting='REGISTRY_USERNAME',
                    deployment_image_password_setting='REGISTRY_PASSWORD'),
                get_deployment_configs(self.cmd, 'rg', 'app'),
                show_functionapp(self.cmd, 'rg', 'app')]

        debug_log, output = '\n'.join(logs.output), json.dumps(outputs)
        self.assertIn('"passwordSettingName": "REGISTRY_PASSWORD"', debug_log)
        self.assertEqual(output.count('"passwordSettingName": "REGISTRY_PASSWORD"'), 3)
        self.assertNotIn(_REGISTRY_SECRET, debug_log + output)

    def test_other_flex_config_writes_preserve_basic_registry_storage(self):
        cases = [
            ('scale', update_scale_config, {'maximum_instance_count': 50},
             'scaleAndConcurrency', 'maximumInstanceCount', 50),
            ('always-ready set', update_always_ready_settings, {'settings': ['http=2']},
             'scaleAndConcurrency', 'alwaysReady', [{'name': 'http', 'instanceCount': 2}]),
            ('always-ready delete', delete_always_ready_settings, {'setting_names': ['http']},
             'scaleAndConcurrency', 'alwaysReady', []),
            ('update strategy', set_update_strategy_config, {'strategy_type': 'Recreate'},
             'siteUpdateStrategy', 'type', 'Recreate'),
        ]
        # Preserve service-owned fields even when the CLI does not offer an argument to set them.
        authentication = {'type': 'Basic', 'usernameSettingName': 'REGISTRY_USERNAME',
                          'passwordSettingName': 'REGISTRY_PASSWORD', 'serverUrl': 'https://myacr.azurecr.io'}
        for case, update, args, section, field, expected in cases:
            with self.subTest(case):
                site = _flex_registry_site()
                site['properties']['functionAppConfig']['deployment']['storage']['authentication'].update(
                    authentication, userAssignedIdentityResourceId=None)
                with _fake_arm(site) as arm:
                    update(self.cmd, 'rg', 'app', **args)
                    shown = get_deployment_configs(self.cmd, 'rg', 'app')

                self.assertEqual(arm.calls(), [('GET', _REGISTRY_SITE, '2023-12-01'),
                                               ('PUT', _REGISTRY_SITE, '2025-05-01'),
                                               ('GET', _REGISTRY_SITE, '2023-12-01')])
                sent = arm.requests[1][2]['properties']['functionAppConfig']
                self.assertEqual(sent['deployment']['storage']['authentication'], authentication)
                self.assertEqual(shown['storage']['authentication'], authentication)
                self.assertEqual(shown['storage']['value'], 'myacr.azurecr.io/app:v1')
                self.assertNotIn('runtime', sent)
                self.assertEqual(sent[section][field], expected)
                self.assertEqual(sent['unknownFunctionAppConfigProperty'], {'keep': True})

    def test_other_flex_config_writes_keep_blob_requests_unchanged(self):
        cases = [
            ('scale', update_scale_config, {'maximum_instance_count': 50}),
            ('always-ready set', update_always_ready_settings, {'settings': ['http=2']}),
            ('always-ready delete', delete_always_ready_settings, {'setting_names': ['http']}),
            ('update strategy', set_update_strategy_config, {'strategy_type': 'Recreate'}),
        ]
        for case, update, args in cases:
            with self.subTest(case):
                site = _flex_blob_site()
                with _fake_arm(site) as arm:
                    update(self.cmd, 'rg', 'app', **args)

                self.assertEqual(arm.calls(), [('GET', _REGISTRY_SITE, '2023-12-01'),
                                               ('PUT', _REGISTRY_SITE, '2023-12-01')])
                sent = arm.requests[1][2]['properties']['functionAppConfig']
                self.assertEqual(sent['deployment'], site['properties']['functionAppConfig']['deployment'])
                self.assertEqual(sent['runtime'], {'name': 'python', 'version': '3.11'})

    def test_runtime_set_rejects_registry_storage_without_writing(self):
        with _fake_arm(_flex_registry_site()) as arm, self.assertRaisesRegex(ValidationError, 'Registry.*runtime'):
            update_runtime_config(self.cmd, 'rg', 'app', runtime_version='3.12')

        self.assertEqual(arm.calls(), [('GET', _REGISTRY_SITE, '2023-12-01')])

    def test_app_settings_set_skips_the_runtime_check_for_registry_storage(self):
        with _fake_arm(_flex_registry_site()), \
                mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory') as client_factory, \
                mock.patch('azure.cli.command_modules.appservice.custom.get_app_settings', return_value=[]), \
                mock.patch('azure.cli.command_modules.appservice.custom.update_app_settings') as update_settings:
            client_factory.return_value.web_apps.get.return_value = mock.Mock(kind='functionapp,linux', reserved=True)
            update_app_settings_functionapp(self.cmd, 'rg', 'app', settings=['REGISTRY_USERNAME=myacr'])

        update_settings.assert_called_once_with(self.cmd, 'rg', 'app', ['REGISTRY_USERNAME=myacr'], None, None)


class TestFlexRegistryIdentityMocked(unittest.TestCase):
    def test_identity_changes_preserve_registry_authentication_and_blob_requests(self):
        from azure.core.credentials import AccessToken

        credential = mock.Mock()
        credential.get_token.return_value = AccessToken('token', 2147483647)

        def client_factory(_cli_ctx, api_version=None):
            return WebSiteManagementClient(credential, _REGISTRY_SUBSCRIPTION,
                                           api_version=api_version or '2023-12-01')

        actions = [
            ('assign', assign_identity, None, 'SystemAssigned'),
            ('remove', remove_identity, {'type': 'SystemAssigned'}, 'None'),
        ]
        storage_cases = [
            ('Registry Basic', _flex_registry_site, ['2023-12-01', '2023-12-01']),
            ('Blob', _flex_blob_site, ['2023-12-01', '2023-12-01']),
            ('Non-Flex', _non_flex_site, ['2023-12-01', '2023-12-01']),
        ]
        for action, update, starting_identity, expected_identity_type in actions:
            for storage_type, make_site, versions in storage_cases:
                with self.subTest(action=action, storage=storage_type):
                    site = make_site()
                    if starting_identity:
                        site['identity'] = starting_identity
                    if storage_type == 'Registry Basic':
                        site['properties']['functionAppConfig']['deployment']['storage']['authentication'].update(
                            type='Basic', userAssignedIdentityResourceId=None,
                            usernameSettingName='REGISTRY_USERNAME', passwordSettingName='REGISTRY_PASSWORD')
                    cmd = _get_test_cmd()
                    with _fake_arm(site) as arm, \
                            mock.patch('azure.cli.command_modules.appservice._appservice_utils.web_client_factory',
                                       side_effect=client_factory), \
                            mock.patch('azure.cli.command_modules.appservice.custom.LongRunningOperation',
                                       side_effect=lambda _ctx: lambda poller: poller.result()):
                        identity = update(cmd, 'rg', 'app', ['[system]'])

                    self.assertEqual(arm.calls(), [(method, _REGISTRY_SITE, version) for method, version in
                                                   zip(['GET'] * (len(versions) - 1) + ['PUT'], versions)])
                    sent = arm.requests[-1][2]
                    self.assertEqual(sent['identity']['type'], expected_identity_type)
                    self.assertIsNotNone(identity)
                    if storage_type == 'Non-Flex':
                        self.assertNotIn('functionAppConfig', sent['properties'])
                        continue
                    config = sent['properties']['functionAppConfig']
                    if storage_type == 'Registry Basic':
                        self.assertEqual(config['deployment']['storage']['authentication'], {
                            'type': 'Basic', 'usernameSettingName': 'REGISTRY_USERNAME',
                            'passwordSettingName': 'REGISTRY_PASSWORD'})
                        self.assertNotIn('runtime', config)
                        self.assertEqual(config['unknownFunctionAppConfigProperty'], {'keep': True})
                    else:
                        self.assertEqual(config['deployment'], site['properties']['functionAppConfig']['deployment'])
                        self.assertEqual(config['runtime'], {'name': 'python', 'version': '3.11'})


class TestFlexRegistryCreateMocked(unittest.TestCase):
    """`functionapp create --deployment-image` builds a Registry functionAppConfig without a runtime."""

    def setUp(self):
        self.cmd = _get_test_cmd()
        self.web_client_factory = self._patch('web_client_factory')
        self._patch('list_flexconsumption_locations', return_value=[{'name': 'eastus'}])
        self._patch('is_storage_account_network_restricted', return_value=False)
        self._patch('_validate_and_get_connection_string', return_value='storage-connection-string')
        self._patch('create_flex_app_service_plan', return_value=mock.Mock(id='plan-id'))
        self._patch('LongRunningOperation')
        self._patch('_set_remote_or_local_git')
        self.create_app_insights = self._patch('try_create_workspace_based_application_insights')
        self.assign_identity = self._patch('assign_identity')
        self.get_raw_functionapp = self._patch('get_raw_functionapp')
        self.runtime_helper = self._patch('_FlexFunctionAppStackRuntimeHelper')
        self.prepare_storage = self._patch('_prepare_flex_deployment_storage')
        self.prepare_storage_identity = self._patch('_prepare_flex_deployment_storage_identity')

    def _patch(self, name, **kwargs):
        patcher = mock.patch('azure.cli.command_modules.appservice.custom.' + name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _created_site(self):
        self.web_client_factory.assert_called_with(self.cmd.cli_ctx, api_version='2025-05-01')
        return self.web_client_factory.return_value.web_apps.begin_create_or_update.call_args.args[2].as_dict()

    def test_create_sends_registry_config_without_runtime_and_with_default_scale(self):
        acr = ('/subscriptions/{}/resourceGroups/rg/providers/Microsoft.ContainerRegistry/registries/myacr'
               .format(_REGISTRY_SUBSCRIPTION))
        image = 'myacr.azurecr.io/app@' + _REGISTRY_DIGEST

        result = create_functionapp(self.cmd, 'rg', 'app', 'sa', flexconsumption_location='eastus',
                                    deployment_image=image, deployment_image_auth_type='SystemAssignedIdentity',
                                    assign_identities=['[system]'], role='AcrPull', scope=acr)

        site = self._created_site()
        self.assertEqual(site['properties']['functionAppConfig'], {
            'deployment': {'storage': {'type': 'Registry', 'value': image,
                                       'authentication': {'type': 'SystemAssignedIdentity'}}},
            'scaleAndConcurrency': {'maximumInstanceCount': 1000, 'instanceMemoryMB': 2048, 'alwaysReady': []},
            'siteUpdateStrategy': {'type': 'Recreate'}
        })
        # None of the legacy Linux-container markers: container kind, linuxFxVersion or DOCKER_* app settings.
        self.assertEqual(site['kind'], 'functionapp,linux')
        self.assertNotIn('linuxFxVersion', site['properties']['siteConfig'])
        self.assertEqual([setting['name'] for setting in site['properties']['siteConfig']['appSettings']],
                         ['AzureWebJobsStorage'])
        self.runtime_helper.assert_not_called()
        self.prepare_storage.assert_not_called()
        self.prepare_storage_identity.assert_not_called()
        self.create_app_insights.assert_called_once()
        self.assign_identity.assert_called_once_with(self.cmd, 'rg', 'app', ['[system]'], 'AcrPull', None, acr)
        self.get_raw_functionapp.assert_called_once_with(self.cmd.cli_ctx, 'rg', 'app', api_version='2025-05-01')
        self.assertIs(result, self.get_raw_functionapp.return_value)

    def test_create_with_basic_authentication_uses_explicit_scale_settings(self):
        create_functionapp(self.cmd, 'rg', 'app', 'sa', flexconsumption_location='eastus',
                           deployment_image='registry.contoso.com/team/app:v1', deployment_image_auth_type='Basic',
                           deployment_image_username_setting='REGISTRY_USERNAME',
                           deployment_image_password_setting='REGISTRY_PASSWORD',
                           instance_memory=4096, maximum_instance_count=40, always_ready_instances=['http=2'],
                           disable_app_insights='true')

        self.assertEqual(self._created_site()['properties']['functionAppConfig'], {
            'deployment': {'storage': {'type': 'Registry', 'value': 'registry.contoso.com/team/app:v1',
                                       'authentication': {'type': 'Basic', 'usernameSettingName': 'REGISTRY_USERNAME',
                                                          'passwordSettingName': 'REGISTRY_PASSWORD'}}},
            'scaleAndConcurrency': {'maximumInstanceCount': 40, 'instanceMemoryMB': 4096,
                                    'alwaysReady': [{'name': 'http', 'instanceCount': 2}]},
            'siteUpdateStrategy': {'type': 'Recreate'}
        })
        self.create_app_insights.assert_not_called()

    def test_create_rejects_conflicting_registry_arguments_before_calling_azure(self):
        registry_args = {'flexconsumption_location': 'eastus', 'deployment_image': 'myacr.azurecr.io/app:v1',
                         'deployment_image_auth_type': 'Anonymous'}
        cases = [
            ('runtime', {'runtime': 'python'}, MutuallyExclusiveArgumentError),
            ('blob deployment storage', {'deployment_storage_name': 'sa2'}, MutuallyExclusiveArgumentError),
            ('legacy registry credentials', {'registry_password': 'password'}, MutuallyExclusiveArgumentError),
            ('container app environment', {'environment': 'env'}, MutuallyExclusiveArgumentError),
            ('missing authentication type', {'deployment_image_auth_type': None}, RequiredArgumentMissingError),
            ('missing image', {'deployment_image': None}, RequiredArgumentMissingError),
            ('not Flex Consumption', {'flexconsumption_location': None, 'plan': 'plan'}, RequiredArgumentMissingError),
        ]
        for case, overrides, error in cases:
            with self.subTest(case), self.assertRaises(error):
                create_functionapp(self.cmd, 'rg', 'app', 'sa', **dict(registry_args, **overrides))
        self.web_client_factory.assert_not_called()


class TestFlexRegistryArgumentParsing(unittest.TestCase):

    def test_registry_arguments_and_aliases_reach_both_commands(self):
        from azure.cli.core.mock import DummyCli
        no_auth_fields = {'deployment_image_identity': None, 'deployment_image_username_setting': None,
                          'deployment_image_password_setting': None}
        cases = [
            ('create_functionapp',
             ['functionapp', 'create', '-g', 'rg', '-n', 'app', '-s', 'sa', '--flexconsumption-location', 'eastus',
              '--deployment-image', 'myacr.azurecr.io/app:v1@' + _REGISTRY_DIGEST,
              '--diat', 'userassignedidentity', '--dii', _REGISTRY_IDENTITY],
             dict(no_auth_fields, deployment_image='myacr.azurecr.io/app:v1@' + _REGISTRY_DIGEST,
                  deployment_image_auth_type='UserAssignedIdentity', deployment_image_identity=_REGISTRY_IDENTITY)),
            ('update_deployment_configs',
             ['functionapp', 'deployment', 'config', 'set', '-g', 'rg', '-n', 'app',
              '--deployment-image', 'myacr.azurecr.io/app:v1', '--diat', 'basic', '--dius', 'REGISTRY_USERNAME',
              '--dips', 'REGISTRY_PASSWORD'],
             dict(no_auth_fields, deployment_image='myacr.azurecr.io/app:v1', deployment_image_auth_type='Basic',
                  deployment_image_username_setting='REGISTRY_USERNAME',
                  deployment_image_password_setting='REGISTRY_PASSWORD')),
        ]
        for handler, args, expected in cases:
            with self.subTest(handler), \
                    mock.patch('azure.cli.command_modules.appservice.custom.' + handler, autospec=True,
                               return_value={}) as handler_mock, \
                    mock.patch('azure.cli.command_modules.appservice.commands.validate_is_flex_functionapp'):
                self.assertEqual(DummyCli().invoke(args, out_file=io.StringIO()), 0)
                received = handler_mock.call_args.kwargs
                self.assertEqual({key: received[key] for key in expected}, expected)
                for flag in ('--deployment-image-server-url', '--diurl'):
                    with self.subTest(handler=handler, flag=flag), self.assertRaises(SystemExit) as error:
                        DummyCli().invoke(args + [flag, 'https://myacr.azurecr.io'], out_file=io.StringIO())
                    self.assertEqual(error.exception.code, 2)
                handler_mock.assert_called_once()


class TestFlexConsumptionLocationsMocked(unittest.TestCase):

    @mock.patch('azure.cli.command_modules.appservice.custom.get_subscription_locations',
                return_value=['eastus', 'northcentralusstage'])
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    def test_stage_geo_region_names_match_subscription_locations(self, web_client_factory, _):
        web_client_factory.return_value.list_geo_regions.return_value = [
            SimpleNamespace(name='East US', org_domain='PUBLIC;FLEXCONSUMPTION;FCZONEREDUNDANCY'),
            SimpleNamespace(name='North Central US (Stage)', org_domain='PUBLIC;FLEXCONSUMPTION;FCZONEREDUNDANCY'),
            SimpleNamespace(name='West Europe', org_domain='PUBLIC;FLEXCONSUMPTION')]
        cmd = _get_test_cmd()

        expected = [{'name': 'eastus'}, {'name': 'northcentralus(stage)'}]
        self.assertEqual(list_flexconsumption_locations(cmd), expected)


# Flex migration storage: when no storage account is named, migration reuses the access the source app already
# has. Keys are read, roles are assigned, and containers are created only on a storage account named explicitly.
_CUSTOM = 'azure.cli.command_modules.appservice.custom.'
_LIST_STORAGE_ACCOUNTS = 'azure.cli.command_modules.storage.operations.account.list_storage_accounts'
_SUBSCRIPTION = '00000000-0000-0000-0000-000000000000'
_BLOB_DATA_CONTRIBUTOR = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
_BLOB_DATA_OWNER = 'b7e6dc6d-f1e8-4753-8033-0f276bb0955b'
_READER = 'acdd72a7-3385-48ef-bd42-f606fba81ae7'
_SOURCE_CONNECTION = ('DefaultEndpointsProtocol=https;AccountName=srcappstore;'
                      'AccountKey=veryFakedStorageAccountKey==;EndpointSuffix=core.windows.net')
_FLEX_SKU = {
    'functionAppConfigProperties': {'runtime': {'name': 'python', 'version': '3.11'}},
    'instanceMemoryMB': [{'isDefault': True, 'size': 2048}],
    'maximumInstanceCount': {'defaultValue': 100}
}
# Storage settings that name a different account than the app's connection string.
_CONFLICTING_STORAGE_SETTINGS = {
    'account name after the connection string': {
        'AzureWebJobsStorage': _SOURCE_CONNECTION, 'AzureWebJobsStorage__accountName': 'otherstore'},
    'account name before the connection string': {
        'AzureWebJobsStorage__accountName': 'otherstore', 'AzureWebJobsStorage': _SOURCE_CONNECTION},
    'blob service URI': {
        'AzureWebJobsStorage': _SOURCE_CONNECTION,
        'AzureWebJobsStorage__blobServiceUri': 'https://otherstore.blob.core.windows.net'},
    'queue service URI': {
        'AzureWebJobsStorage': _SOURCE_CONNECTION,
        'AzureWebJobsStorage__queueServiceUri': 'https://otherstore.queue.core.windows.net'},
}
_IDENTITY_STORAGE_SETTINGS = {'AzureWebJobsStorage__accountName': 'srcappstore',
                              'AzureWebJobsStorage__credential': 'managedidentity'}


def _app_settings(values):
    return [{'name': name, 'value': value, 'slotSetting': False} for name, value in values.items()]


def _storage_account_id(name, resource_group):
    return '/subscriptions/{}/resourceGroups/{}/providers/Microsoft.Storage/storageAccounts/{}'.format(
        _SUBSCRIPTION, resource_group, name)


def _storage_account(name, resource_group):
    return SimpleNamespace(name=name, id=_storage_account_id(name, resource_group),
                           sku=SimpleNamespace(name='Standard_LRS'), is_hns_enabled=False,
                           primary_endpoints=SimpleNamespace(blob='https://{}.blob.core.windows.net/'.format(name)))


def _get_storage_account(cli_ctx, resource_group, name):
    if name.startswith('/subscriptions/'):
        resource_group, name = name.split('/')[4], name.split('/')[-1]
    return _storage_account(name, resource_group)


def _role_assignment(role, scope, principal='source-principal', condition=None):
    return SimpleNamespace(
        role_definition_id='/subscriptions/{}/providers/Microsoft.Authorization/roleDefinitions/{}'.format(
            _SUBSCRIPTION, role),
        scope=scope, principal_id=principal, condition=condition)


class _PatchingTestCase(unittest.TestCase):

    def patch(self, name, target=None, **kwargs):
        patcher = mock.patch(target or _CUSTOM + name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()


class _StorageProvisioningSpies:
    """Patches every call that reads storage keys, assigns roles, or creates containers."""

    def __init__(self, test):
        self.list_keys = test.patch('_get_storage_connection_string', return_value='new-connection-string')
        self.validate_and_list_keys = test.patch('_validate_and_get_connection_string')
        self.assign_role = test.patch('_assign_deployment_storage_managed_identity_role')
        self.arm_container = test.patch('_get_or_create_deployment_storage_container',
                                        return_value=SimpleNamespace(name='app-package-arm'))
        self.blob_service = mock.MagicMock(scheme='https', primary_hostname='srcappstore.blob.core.windows.net')
        self.blob_service.get_account_information.return_value = {'sku_name': 'Standard_LRS',
                                                                   'is_hns_enabled': False}
        self.blob_service_factory = test.patch('_get_blob_service_client_from_connection_string',
                                               return_value=self.blob_service)

    def assert_nothing_provisioned(self):
        self.list_keys.assert_not_called()
        self.validate_and_list_keys.assert_not_called()
        self.assign_role.assert_not_called()
        self.arm_container.assert_not_called()
        self.blob_service.create_container.assert_not_called()


class TestFlexMigrationSourceStorageMocked(unittest.TestCase):

    def test_connection_string_source(self):
        host = custom._get_source_host_storage('src', _app_settings({'AzureWebJobsStorage': _SOURCE_CONNECTION}))
        self.assertEqual((host['account_name'], host['connection_string_setting']),
                         ('srcappstore', 'AzureWebJobsStorage'))

    def test_identity_source(self):
        host = custom._get_source_host_storage('src', _app_settings(_IDENTITY_STORAGE_SETTINGS))
        self.assertEqual((host['account_name'], host['connection_string_setting']), ('srcappstore', None))
        self.assertEqual(host['settings'], _IDENTITY_STORAGE_SETTINGS)

    def test_settings_for_the_same_account_are_accepted(self):
        host = custom._get_source_host_storage('src', _app_settings({
            'AzureWebJobsStorage': _SOURCE_CONNECTION, 'AzureWebJobsStorage__accountName': 'SrcAppStore'}))
        self.assertEqual(host['account_name'], 'srcappstore')

    def test_settings_naming_different_accounts_are_rejected(self):
        for case, values in _CONFLICTING_STORAGE_SETTINGS.items():
            with self.subTest(case), self.assertRaisesRegex(ValidationError, 'reference different storage accounts'):
                custom._get_source_host_storage('src', _app_settings(values))

    @mock.patch(_CUSTOM + 'get_mgmt_service_client')
    def test_deployment_storage_authentication_requires_a_named_account(self, get_client_mock):
        options = {'deployment_storage_auth_type': 'SystemAssignedIdentity',
                   'deployment_storage_auth_value': 'DEPLOYMENT_STORAGE_CONNECTION_STRING'}
        for target in ({'resource_group': 'app-rg', 'name': 'src-flex'}, {'in_place': True}):
            for option, value in options.items():
                with self.subTest(target=target, option=option), \
                        self.assertRaisesRegex(RequiredArgumentMissingError, '--deployment-storage-name'):
                    migrate_consumption_to_flex(_get_test_cmd(), 'app-rg', 'src', **target, **{option: value})
        get_client_mock.assert_not_called()


class TestFlexMigrationInPlaceStorageMocked(_PatchingTestCase):

    def setUp(self):
        self.cmd = _get_test_cmd()
        self.spies = _StorageProvisioningSpies(self)
        self.flex_client = mock.MagicMock()
        self.patch('web_client_factory', return_value=self.flex_client)
        self.patch('_FlexFunctionAppStackRuntimeHelper').return_value.resolve.return_value = \
            SimpleNamespace(sku=_FLEX_SKU)
        self.patch('LongRunningOperation')
        self.patch('get_functionapp')
        self.assign_identity = self.patch('assign_identity', return_value=SimpleNamespace(principal_id='app-principal'))
        self.auth_client = mock.MagicMock()
        self.patch('get_mgmt_service_client', return_value=self.auth_client)
        self.validate_storage = self.patch('_validate_and_get_deployment_storage', side_effect=_get_storage_account)
        self.list_accounts = self.patch('list_storage_accounts', target=_LIST_STORAGE_ACCOUNTS, return_value=[
            _storage_account('srcappstore', 'app-rg'), _storage_account('otherstore', 'app-rg')])
        self.source = SimpleNamespace(location='eastus', server_farm_id='cv1-plan',
                                      identity=SimpleNamespace(type='SystemAssigned', principal_id='app-principal',
                                                               user_assigned_identities=None))

    def _upgrade(self, values, container=None, storage_account=None):
        self.patch('get_app_settings', return_value=_app_settings(values))
        self.flex_client.web_apps.list_application_settings.return_value.properties = dict(values)
        return custom._upgrade_consumption_to_flex_in_place(
            self.cmd, self.source, 'app-rg', 'src', storage_account, None, container, None, None, 'python', '3.11',
            None, None, None)

    def _submitted_storage(self):
        payload = self.flex_client.web_apps.begin_create_or_update.call_args.args[2]
        return payload['properties']['functionAppConfig']['deployment']['storage']

    def _assert_no_changes(self):
        self.spies.assert_nothing_provisioned()
        self.flex_client.web_apps.update_application_settings.assert_not_called()
        self.flex_client.web_apps.begin_create_or_update.assert_not_called()

    def test_conflicting_settings_stop_before_any_change(self):
        for case, values in _CONFLICTING_STORAGE_SETTINGS.items():
            with self.subTest(case), self.assertRaisesRegex(ValidationError, 'reference different storage accounts'):
                self._upgrade(values)
        self._assert_no_changes()

    def test_identity_without_access_to_the_configured_account_stops_before_any_change(self):
        self.auth_client.role_assignments.list_for_subscription.return_value = [
            _role_assignment(_BLOB_DATA_CONTRIBUTOR, _storage_account_id('srcappstore', 'app-rg'),
                             principal='app-principal')]

        with self.assertRaisesRegex(ValidationError, 'Migration stopped before making changes'):
            self._upgrade({'AzureWebJobsStorage__accountName': 'otherstore',
                           'AzureWebJobsStorage__credential': 'managedidentity'})

        self._assert_no_changes()
        self.assign_identity.assert_not_called()

    def test_connection_string_app_reuses_its_own_credential(self):
        self._upgrade({'AzureWebJobsStorage': _SOURCE_CONNECTION})

        self.assertEqual(self._submitted_storage()['authentication'], {
            'type': 'StorageAccountConnectionString', 'storageAccountConnectionStringName': 'AzureWebJobsStorage'})
        self.assertRegex(self._submitted_storage()['value'],
                         r'^https://srcappstore\.blob\.core\.windows\.net/app-package-src-\d{7}$')
        self.spies.blob_service_factory.assert_called_once_with(self.cmd, _SOURCE_CONNECTION)
        self.spies.blob_service.create_container.assert_called_once()
        self.spies.list_keys.assert_not_called()
        self.spies.assign_role.assert_not_called()
        self.spies.arm_container.assert_not_called()
        self.validate_storage.assert_not_called()
        self.flex_client.web_apps.update_application_settings.assert_not_called()

    def test_existing_container_is_validated_without_new_access(self):
        self.list_accounts.side_effect = lambda cmd, rg=None: \
            [] if rg == 'app-rg' else [_storage_account('srcappstore', 'storage-rg')]

        self._upgrade({'AzureWebJobsStorage': _SOURCE_CONNECTION}, container='deployments')

        account_id = _storage_account_id('srcappstore', 'storage-rg')
        self.assertEqual(self._submitted_storage()['authentication'], {
            'type': 'StorageAccountConnectionString', 'storageAccountConnectionStringName': 'AzureWebJobsStorage'})
        self.validate_storage.assert_called_once_with(mock.ANY, 'app-rg', account_id)
        self.spies.arm_container.assert_called_once_with(mock.ANY, 'app-rg', 'src', account_id, 'deployments')
        self.spies.list_keys.assert_not_called()
        self.spies.assign_role.assert_not_called()
        self.spies.blob_service.create_container.assert_not_called()
        self.flex_client.web_apps.update_application_settings.assert_not_called()

    def test_named_account_does_not_reuse_a_connection_string_for_another_account(self):
        self._upgrade({'AzureWebJobsStorage': _SOURCE_CONNECTION}, storage_account='otherstore')

        self.assertEqual(self._submitted_storage()['authentication'], {
            'type': 'StorageAccountConnectionString',
            'storageAccountConnectionStringName': 'DEPLOYMENT_STORAGE_CONNECTION_STRING'})
        self.spies.arm_container.assert_called_once_with(mock.ANY, 'app-rg', 'src', 'otherstore', None)
        self.spies.list_keys.assert_called_once()

    def test_identity_app_with_verified_access_uses_its_identity_without_new_roles(self):
        self.auth_client.role_assignments.list_for_subscription.return_value = [
            _role_assignment(_READER, '/subscriptions/{}'.format(_SUBSCRIPTION), principal='app-principal'),
            _role_assignment(_BLOB_DATA_OWNER, '/subscriptions/{}/resourceGroups/app-rg'.format(_SUBSCRIPTION),
                             principal='app-principal')]

        self._upgrade(_IDENTITY_STORAGE_SETTINGS)

        self.assertEqual(self._submitted_storage()['authentication'], {'type': 'SystemAssignedIdentity'})
        self.spies.arm_container.assert_called_once_with(
            mock.ANY, 'app-rg', 'src', _storage_account_id('srcappstore', 'app-rg'), None)
        self.spies.list_keys.assert_not_called()
        self.spies.assign_role.assert_not_called()
        self.flex_client.web_apps.update_application_settings.assert_not_called()

    def test_user_assigned_identity_used_for_host_storage_is_reused(self):
        uai_id = ('/subscriptions/{}/resourceGroups/app-rg/providers/Microsoft.ManagedIdentity/'
                  'userAssignedIdentities/app-uai'.format(_SUBSCRIPTION))
        self.source.identity = SimpleNamespace(type='UserAssigned', principal_id=None, user_assigned_identities={
            uai_id: SimpleNamespace(client_id='uai-client', principal_id='uai-principal')})
        self.patch('_get_or_create_user_assigned_identity',
                   return_value=SimpleNamespace(id=uai_id, principal_id='uai-principal'))
        list_assignments = self.auth_client.role_assignments.list_for_subscription
        list_assignments.return_value = [_role_assignment(
            _BLOB_DATA_CONTRIBUTOR, _storage_account_id('srcappstore', 'app-rg'), principal='uai-principal')]

        for setting, value in (('AzureWebJobsStorage__clientId', 'uai-client'),
                               ('AzureWebJobsStorage__managedIdentityResourceId', uai_id.upper())):
            with self.subTest(setting):
                self.flex_client.reset_mock()
                list_assignments.reset_mock()

                self._upgrade(dict(_IDENTITY_STORAGE_SETTINGS, **{setting: value}))

                self.assertEqual(self._submitted_storage()['authentication'],
                                 {'type': 'UserAssignedIdentity', 'userAssignedIdentityResourceId': uai_id})
                list_assignments.assert_called_once_with(filter="principalId eq 'uai-principal'")
        self.spies.list_keys.assert_not_called()
        self.spies.assign_role.assert_not_called()

    def test_conditional_role_assignments_are_not_treated_as_access(self):
        self.auth_client.role_assignments.list_for_subscription.return_value = [
            _role_assignment(_BLOB_DATA_CONTRIBUTOR, _storage_account_id('srcappstore', 'app-rg'),
                             principal='app-principal',
                             condition="@Resource[...containers:name] StringEquals 'other'")]

        with self.assertRaisesRegex(ValidationError, 'no verified blob data access'):
            self._upgrade(_IDENTITY_STORAGE_SETTINGS)
        self._assert_no_changes()


class TestFlexMigrationSideBySideStorageMocked(_PatchingTestCase):

    def setUp(self):
        self.cmd = _get_test_cmd()
        self.spies = _StorageProvisioningSpies(self)
        self.source = SimpleNamespace(location='eastus', name='src',
                                      identity=SimpleNamespace(type='SystemAssigned', principal_id='source-principal',
                                                               user_assigned_identities=None))
        self.patch('get_mgmt_service_client').return_value.web_apps.get.return_value = self.source
        self.patch('list_flexconsumption_locations', return_value=[{'name': 'eastus'}])
        self.patch('_is_linux_consumption_function_app', return_value=True)
        self.patch('validate_flex_migration_eligibility_for_linux_consumption_app', return_value=(True, []))
        self.patch('list_slots', return_value=[])
        self.patch('get_site_configs')
        self.patch('_get_functionapp_runtime_info_helper',
                   return_value={'app_runtime': 'python', 'app_runtime_version': '3.11'})
        self.create_functionapp = self.patch('create_functionapp')
        self.migrate_app_settings = self.patch('_migrate_app_settings')
        for name in ('_migrate_site_configs', '_migrate_site_properties',
                     '_migrate_basic_publishing_credentials_policies', '_migrate_managed_identities_and_roles',
                     'get_functionapp'):
            self.patch(name)
        accounts = [_storage_account('srcappstore', 'app-rg'), _storage_account('otherstore', 'other-rg')]
        self.list_accounts = self.patch(
            'list_storage_accounts', target=_LIST_STORAGE_ACCOUNTS,
            side_effect=lambda cmd, rg=None: [a for a in accounts if rg is None or a.id.split('/')[4] == rg])

    def _migrate(self, values, **kwargs):
        self.patch('get_app_settings', return_value=_app_settings(values))
        options = dict(skip_managed_identities=True, skip_access_restrictions=True, skip_storage_mount=True,
                       skip_hostnames=True, skip_cors=True)
        options.update(kwargs)
        return migrate_consumption_to_flex(self.cmd, 'app-rg', 'src', resource_group='app-rg', name='src-flex',
                                           **options)

    def test_conflicting_settings_stop_before_the_app_is_created(self):
        for case, values in _CONFLICTING_STORAGE_SETTINGS.items():
            with self.subTest(case), self.assertRaisesRegex(ValidationError, 'reference different storage accounts'):
                self._migrate(values)
        self.create_functionapp.assert_not_called()
        self.spies.assert_nothing_provisioned()

    def test_connection_string_source_is_copied_unchanged(self):
        self._migrate({'AzureWebJobsStorage': _SOURCE_CONNECTION})

        self.create_functionapp.assert_called_once_with(
            self.cmd, 'app-rg', 'src-flex', _storage_account_id('srcappstore', 'app-rg'),
            flexconsumption_location='eastus', runtime='python', runtime_version='3.11', maximum_instance_count=None,
            host_storage_app_settings={'AzureWebJobsStorage': _SOURCE_CONNECTION},
            deployment_storage_name=None, deployment_storage_auth_type='StorageAccountConnectionString',
            deployment_storage_auth_value='AzureWebJobsStorage',
            deployment_container_connection_string=_SOURCE_CONNECTION,
            allow_deployment_storage_role_assignment=False)
        self.migrate_app_settings.assert_called_once_with(
            self.cmd, 'app-rg', 'src', 'app-rg', 'src-flex', _storage_account_id('srcappstore', 'app-rg'),
            host_storage_reused=True, deployment_storage_setting='AzureWebJobsStorage')
        self.list_accounts.assert_called_once_with(self.cmd, 'app-rg')

    def test_identity_source_requires_access_held_by_the_source_identity(self):
        find_access = self.patch('_find_storage_account_with_identity_access',
                                 return_value=_storage_account('srcappstore', 'app-rg'))
        self.patch('show_identity', return_value=SimpleNamespace(principal_id='target-principal'))
        self.patch('_validate_and_get_deployment_storage', side_effect=_get_storage_account)
        has_access = self.patch('_has_deployment_storage_role_assignment_on_resource', return_value=True)

        self._migrate(_IDENTITY_STORAGE_SETTINGS, skip_managed_identities=False)

        find_access.assert_called_once_with(self.cmd, 'srcappstore', 'source-principal')
        kwargs = self.create_functionapp.call_args.kwargs
        self.assertEqual((kwargs['deployment_storage_name'], kwargs['deployment_storage_auth_type'],
                          kwargs['deployment_container_connection_string'],
                          kwargs['allow_deployment_storage_role_assignment']),
                         (_storage_account_id('srcappstore', 'app-rg'), 'SystemAssignedIdentity', None, False))
        self.assertEqual(has_access.call_args.args[2], 'target-principal')

    def test_missing_target_identity_access_is_reported(self):
        self.patch('_find_storage_account_with_identity_access', return_value=_storage_account('srcappstore', 'app-rg'))
        self.patch('show_identity', return_value=SimpleNamespace(principal_id='target-principal'))
        self.patch('_validate_and_get_deployment_storage', side_effect=_get_storage_account)
        self.patch('_has_deployment_storage_role_assignment_on_resource', return_value=False)

        with self.assertRaisesRegex(ValidationError, "identity 'target-principal' doesn't have Storage Blob Data"):
            self._migrate(_IDENTITY_STORAGE_SETTINGS, skip_managed_identities=False)
        self.create_functionapp.assert_called_once()

    def test_identity_source_without_role_migration_requires_explicit_deployment_storage(self):
        with self.assertRaisesRegex(RequiredArgumentMissingError, '--deployment-storage-name'):
            self._migrate(_IDENTITY_STORAGE_SETTINGS, skip_managed_identities=True)
        self.create_functionapp.assert_not_called()

    def test_container_name_alone_applies_to_the_reused_storage_access(self):
        self._migrate({'AzureWebJobsStorage': _SOURCE_CONNECTION}, deployment_storage_container_name='deployments')

        kwargs = self.create_functionapp.call_args.kwargs
        self.assertEqual((kwargs['deployment_storage_container_name'], kwargs['deployment_container_connection_string'],
                          kwargs['allow_deployment_storage_role_assignment']),
                         ('deployments', _SOURCE_CONNECTION, False))

    def test_named_deployment_storage_is_used_with_the_source_host_settings(self):
        self._migrate({'AzureWebJobsStorage': _SOURCE_CONNECTION}, deployment_storage_name='deploystore',
                      deployment_storage_auth_type='SystemAssignedIdentity')

        self.create_functionapp.assert_called_once_with(
            self.cmd, 'app-rg', 'src-flex', _storage_account_id('srcappstore', 'app-rg'),
            flexconsumption_location='eastus', runtime='python', runtime_version='3.11', maximum_instance_count=None,
            deployment_storage_name='deploystore', deployment_storage_auth_type='SystemAssignedIdentity',
            host_storage_app_settings={'AzureWebJobsStorage': _SOURCE_CONNECTION})

    def test_explicit_storage_options_reach_app_creation(self):
        self._migrate({'AzureWebJobsStorage': _SOURCE_CONNECTION}, storage_account='newstore',
                      deployment_storage_name='deploystore', deployment_storage_auth_type='SystemAssignedIdentity')

        self.create_functionapp.assert_called_once_with(
            self.cmd, 'app-rg', 'src-flex', 'newstore', flexconsumption_location='eastus', runtime='python',
            runtime_version='3.11', maximum_instance_count=None, deployment_storage_name='deploystore',
            deployment_storage_auth_type='SystemAssignedIdentity')


class TestFlexCreateWithReusedHostStorageMocked(_PatchingTestCase):

    def setUp(self):
        self.cmd = _get_test_cmd()
        self.web_client_factory = self.patch('web_client_factory')
        self.patch('list_flexconsumption_locations', return_value=[{'name': 'eastus'}])
        self.patch('is_storage_account_network_restricted', return_value=False)
        self.list_keys = self.patch('_validate_and_get_connection_string')
        self.patch('create_flex_app_service_plan', return_value=mock.Mock(id='plan-id'))
        self.patch('LongRunningOperation')
        self.patch('_set_remote_or_local_git')
        self.patch('get_raw_functionapp')
        self.patch('_FlexFunctionAppStackRuntimeHelper').return_value.resolve.return_value = \
            SimpleNamespace(sku=_FLEX_SKU, app_insights=False)
        self.prepare_storage = self.patch('_prepare_flex_deployment_storage', return_value={
            'app_settings_to_add': [], 'deployment_storage_auth_value': 'AzureWebJobsStorage',
            'function_app_config': {'deployment': {'storage': {'type': 'blobContainer', 'value': 'url'}}}})
        self.prepare_identity = self.patch('_prepare_flex_deployment_storage_identity')

    def _submitted_app_settings(self):
        site = self.web_client_factory.return_value.web_apps.begin_create_or_update.call_args.args[2].as_dict()
        return site['properties']['siteConfig']['appSettings']

    def test_create_copies_host_settings_without_reading_keys(self):
        create_functionapp(
            self.cmd, 'rg', 'src-flex', _storage_account_id('srcappstore', 'app-rg'), flexconsumption_location='eastus',
            runtime='python', runtime_version='3.11', disable_app_insights='true',
            host_storage_app_settings={'AzureWebJobsStorage': _SOURCE_CONNECTION},
            deployment_storage_auth_type='StorageAccountConnectionString',
            deployment_storage_auth_value='AzureWebJobsStorage',
            deployment_container_connection_string=_SOURCE_CONNECTION,
            allow_deployment_storage_role_assignment=False)

        self.assertEqual(self._submitted_app_settings(), [{'name': 'AzureWebJobsStorage', 'value': _SOURCE_CONNECTION}])
        self.list_keys.assert_not_called()
        self.assertEqual(self.prepare_storage.call_args.kwargs['container_connection_string'], _SOURCE_CONNECTION)
        self.assertFalse(self.prepare_identity.call_args.kwargs['allow_role_assignment'])

    def test_regular_create_is_unchanged(self):
        self.list_keys.return_value = 'retrieved-connection-string'

        create_functionapp(self.cmd, 'rg', 'app', 'sa', flexconsumption_location='eastus', runtime='python',
                           runtime_version='3.11', disable_app_insights='true')

        self.assertEqual(self._submitted_app_settings(),
                         [{'name': 'AzureWebJobsStorage', 'value': 'retrieved-connection-string'}])
        self.assertIsNone(self.prepare_storage.call_args.kwargs['container_connection_string'])
        self.assertTrue(self.prepare_identity.call_args.kwargs['allow_role_assignment'])

    def test_internal_arguments_are_not_exposed_on_the_command(self):
        from azure.cli.core.mock import DummyCli
        args = ['functionapp', 'create', '-g', 'rg', '-n', 'app', '-s', 'sa', '--flexconsumption-location', 'eastus',
                '--deployment-image', 'myacr.azurecr.io/app:v1@' + _REGISTRY_DIGEST,
                '--diat', 'userassignedidentity', '--dii', _REGISTRY_IDENTITY]
        with mock.patch(_CUSTOM + 'create_functionapp', autospec=True, return_value={}) as handler_mock:
            self.assertEqual(DummyCli().invoke(args, out_file=io.StringIO()), 0)
            for flag in ('--host-storage-app-settings', '--deployment-container-connection-string',
                         '--allow-deployment-storage-role-assignment'):
                with self.subTest(flag), self.assertRaises(SystemExit) as error:
                    DummyCli().invoke(args + [flag, 'value'], out_file=io.StringIO())
                self.assertEqual(error.exception.code, 2)
        received = handler_mock.call_args.kwargs
        self.assertEqual((received['host_storage_app_settings'], received['deployment_container_connection_string'],
                          received['allow_deployment_storage_role_assignment']), (None, None, True))


class TestFlexDeploymentStorageAccessMocked(_PatchingTestCase):

    def setUp(self):
        self.cmd = _get_test_cmd()
        self.spies = _StorageProvisioningSpies(self)
        self.validate_storage = self.patch('_validate_and_get_deployment_storage')

    def test_container_is_created_with_the_apps_credential(self):
        setup = _prepare_flex_deployment_storage(
            self.cmd, 'rg', 'src', 'srcappstore', None, 'StorageAccountConnectionString', 'AzureWebJobsStorage',
            'eastus', _FLEX_SKU, None, None, None, container_connection_string=_SOURCE_CONNECTION)

        self.assertEqual(setup['app_settings_to_add'], [])
        self.assertRegex(setup['function_app_config']['deployment']['storage']['value'],
                         r'^https://srcappstore\.blob\.core\.windows\.net/app-package-src-\d{7}$')
        self.spies.blob_service.create_container.assert_called_once()
        self.validate_storage.assert_not_called()
        self.spies.list_keys.assert_not_called()
        self.spies.arm_container.assert_not_called()

    def test_a_credential_that_does_not_work_fails_without_fallback(self):
        self.spies.blob_service.create_container.side_effect = RuntimeError('AuthenticationFailed')

        with self.assertRaisesRegex(RuntimeError, 'AuthenticationFailed'):
            _prepare_flex_deployment_storage(
                self.cmd, 'rg', 'src', 'otherstore', None, 'StorageAccountConnectionString', 'AzureWebJobsStorage',
                'eastus', _FLEX_SKU, None, None, None,
                container_connection_string='AccountName=otherstore;AccountKey=veryFakedStorageAccountKey==')
        self.spies.list_keys.assert_not_called()
        self.spies.arm_container.assert_not_called()

    def test_in_place_storage_checks_use_the_apps_credential(self):
        self.spies.blob_service.get_account_information.return_value = {'sku_name': 'Premium_LRS'}

        with self.assertRaisesRegex(ValidationError, 'Premium deployment storage'):
            _prepare_flex_deployment_storage(
                self.cmd, 'rg', 'src', 'srcappstore', None, 'StorageAccountConnectionString', 'AzureWebJobsStorage',
                'eastus', _FLEX_SKU, None, None, None, validate_for_in_place=True,
                container_connection_string=_SOURCE_CONNECTION)
        self.spies.blob_service.create_container.assert_not_called()

    def test_role_assignment_can_be_disabled(self):
        has_role = self.patch('_has_deployment_storage_role_assignment_on_resource', return_value=False)
        self.patch('assign_identity', return_value=SimpleNamespace(principal_id='principal'))
        storage_setup = {'deployment_storage': _storage_account('srcappstore', 'rg'),
                         'deployment_storage_name': 'srcappstore', 'deployment_storage_auth_value': None,
                         'function_app_config': {'deployment': {'storage': {'authentication': {
                             'type': 'SystemAssignedIdentity'}}}}}

        changes = _prepare_flex_deployment_storage_identity(self.cmd, 'rg', 'app', storage_setup,
                                                            allow_role_assignment=False)

        self.assertIsNone(changes['role_assignment_id'])
        has_role.assert_not_called()
        self.spies.assign_role.assert_not_called()

    def test_existing_owner_role_counts_as_deployment_access(self):
        auth_client = self.patch('get_mgmt_service_client').return_value
        auth_client.role_assignments.list_for_scope.return_value = [_role_assignment(
            _BLOB_DATA_OWNER, '/subscriptions/{}/resourceGroups/rg'.format(_SUBSCRIPTION), principal='principal')]

        self.assertTrue(custom._has_deployment_storage_role_assignment_on_resource(
            self.cmd.cli_ctx, _storage_account('srcappstore', 'rg'), 'principal'))


class TestFlexMigrationCopiedSettingsMocked(_PatchingTestCase):

    def test_role_assignment_conditions_are_preserved(self):
        create = self.patch('create_role_assignment',
                            target='azure.cli.command_modules.role.custom.create_role_assignment')
        condition = "@Resource[Microsoft.Storage/storageAccounts/blobServices/containers:name] StringEquals 'a'"

        custom._migrate_role_assignments(_get_test_cmd(), [{
            'roleDefinitionId': '/providers/Microsoft.Authorization/roleDefinitions/' + _BLOB_DATA_CONTRIBUTOR,
            'roleDefinitionName': 'Storage Blob Data Contributor', 'scope': _storage_account_id('data', 'rg'),
            'condition': condition, 'conditionVersion': '2.0'}], 'target-principal')

        self.assertEqual((create.call_args.kwargs['condition'], create.call_args.kwargs['condition_version']),
                         (condition, '2.0'))

    def test_reused_host_storage_settings_are_not_rewritten(self):
        self.patch('get_app_settings', return_value=_app_settings(dict(_IDENTITY_STORAGE_SETTINGS, OTHER='1')))
        update = self.patch('update_app_settings')
        delete = self.patch('delete_app_settings')

        custom._migrate_app_settings(_get_test_cmd(), 'rg', 'src', 'rg', 'src-flex', 'srcappstore',
                                     host_storage_reused=True)

        update.assert_called_once_with(mock.ANY, 'rg', 'src-flex', ['OTHER=1'])
        delete.assert_not_called()

    def test_target_deployment_storage_setting_is_not_overwritten(self):
        self.patch('get_app_settings', return_value=_app_settings({'DEPLOYMENT_STORAGE_CONNECTION_STRING': 'source',
                                                                   'OTHER': '1'}))
        update = self.patch('update_app_settings')
        self.patch('delete_app_settings')

        custom._migrate_app_settings(_get_test_cmd(), 'rg', 'src', 'rg', 'src-flex', 'newstore',
                                     deployment_storage_setting='DEPLOYMENT_STORAGE_CONNECTION_STRING')

        update.assert_called_once_with(mock.ANY, 'rg', 'src-flex', ['OTHER=1'])


class TestFunctionappPlanUpdateMocked(unittest.TestCase):

    def _update(self, safe_params=(), sku_name='EP1', tier='ElasticPremium', **kwargs):
        cmd = _get_test_cmd()
        cmd.cli_ctx.data['safe_params'] = list(safe_params)
        SkuDescription, AppServicePlan = cmd.get_models('SkuDescription', 'AppServicePlan')
        plan = AppServicePlan(location='eastus', maximum_elastic_worker_count=1,
                              sku=SkuDescription(name=sku_name, tier=tier, capacity=1))
        with mock.patch.object(custom.logger, 'warning') as warning:
            result = custom.update_functionapp_app_service_plan(cmd, plan, **kwargs)
        return result, warning

    def test_max_burst_only_does_not_warn(self):
        plan, warning = self._update(max_burst='5')

        self.assertEqual(plan.maximum_elastic_worker_count, 5)
        self.assertEqual((plan.sku.name, plan.sku.capacity), ('EP1', 1))
        warning.assert_not_called()

    def test_all_options_are_applied(self):
        plan, warning = self._update(sku='EP2', number_of_workers='3', max_burst='5')

        self.assertEqual(plan.maximum_elastic_worker_count, 5)
        self.assertEqual((plan.sku.name, plan.sku.tier, plan.sku.capacity), ('EP2', 'ElasticPremium', 3))
        warning.assert_not_called()

    def test_max_burst_is_checked_against_the_new_sku(self):
        plan, _ = self._update(sku_name='S1', tier='Standard', sku='EP1', max_burst='5')
        self.assertEqual(plan.maximum_elastic_worker_count, 5)

        with self.assertRaises(ValidationError):
            self._update(sku='S1', max_burst='5')

    def test_no_options_warns_once_with_supported_options(self):
        _, warning = self._update()

        warning.assert_called_once()
        message = warning.call_args.args[0] % warning.call_args.args[1:]
        self.assertIn("['--number-of-workers', '--sku', '--max-burst']", message)

    def test_generic_set_does_not_warn(self):
        _, warning = self._update(safe_params=['--set'])

        warning.assert_not_called()
