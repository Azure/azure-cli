# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
import io
import os
import sys
import types
import unittest
from unittest import mock
from collections.abc import Mapping

from azure.core.exceptions import HttpResponseError

from azure.mgmt.web import WebSiteManagementClient
from azure.mgmt.web.models import Site, SiteConfig
from knack.output import format_json, format_table, format_tsv
from knack.util import CLIError, CommandResultItem
from azure.cli.core.azclierror import (InvalidArgumentValueError,
                                       MutuallyExclusiveArgumentError,
                                       ArgumentUsageError,
                                       AzureResponseError,
                                       ResourceNotFoundError,
                                       RequiredArgumentMissingError,
                                       UnauthorizedError,
                                       ValidationError)
from knack.prompting import NoTTYException
from azure.cli.command_modules.appservice.custom import (set_deployment_user,
                                                         update_git_token, add_hostname,
                                                         update_site_configs,
                                                         get_external_ip,
                                                         view_in_browser,
                                                         sync_site_repo,
                                                         _match_host_names_from_cert,
                                                         bind_ssl_cert,
                                                         list_publish_profiles,
                                                         show_app,
                                                         get_streaming_log,
                                                         download_historical_logs,
                                                         validate_container_app_create_options,
                                                         restore_deleted_webapp,
                                                         list_snapshots,
                                                         restore_snapshot,
                                                         set_traffic_routing,
                                                         create_managed_ssl_cert,
                                                         add_github_actions,
                                                         update_app_settings,
                                                         update_application_settings_polling,
                                                         update_webapp,
                                                         list_startup_logs,
                                                         show_startup_log,
                                                         troubleshoot_config,
                                                         _extract_runtime_error,
                                                         _log_python_codeless_attach_deprecation,
                                                         _log_webapp_troubleshoot_config_tip,
                                                         troubleshoot_status,
                                                         troubleshoot_deployment,
                                                         show_secure_build_report,
                                                         show_webapp_runtime_version,
                                                         list_deployment_rollback_targets,
                                                         start_deployment_rollback,
                                                         _log_secure_build_report_summary,
                                                         _render_secure_build_table_report,
                                                         _terminal_hyperlink,
                                                         _show_secure_build_after_deployment,
                                                         create_webapp,
                                                         perform_onedeploy_webapp,
                                                         list_runtimes,
                                                         webapp_up,
                                                         _StackRuntimeHelper)
from azure.cli.command_modules.appservice.commands import (
    transform_troubleshoot_config_output,
    transform_secure_build_output,
    transform_troubleshoot_deployment_output,
    transform_site_output,
    transform_webapp_site_output,
    transform_web_output,
    transform_runtime_list_output,
    transform_runtime_version_output)
from azure.cli.command_modules.appservice._deployment_context_engine import EnrichedDeploymentError
from azure.cli.command_modules.appservice.utils import get_linux_runtime_list_command

# pylint: disable=line-too-long
from azure.cli.core.profiles import ResourceType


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


class TestWebappRuntimeSeparators(unittest.TestCase):

    @staticmethod
    def _helper():
        helper = _StackRuntimeHelper.__new__(_StackRuntimeHelper)
        helper._linux = True
        helper._windows = True
        helper._include_eol = False
        helper._stacks = [
            _StackRuntimeHelper.Runtime(
                display_name='PYTHON|3.14', linux=True, runtime_family='Python',
                configs={'linux_fx_version': 'PYTHON|3.14'}),
            _StackRuntimeHelper.Runtime(
                display_name='NODE|26', linux=False, runtime_family='Node',
                configs={'WEBSITE_NODE_DEFAULT_VERSION': '~26'}),
        ]
        return helper

    def test_colon_and_legacy_input_normalize_to_api_format(self):
        for runtime, expected in (
                ('PYTHON:3.14', 'PYTHON|3.14'),
                ('PYTHON|3.14', 'PYTHON|3.14'),
                ('NODE:26-lts', 'NODE|26-lts'),
                ('DOTNETCORE:10.0', 'DOTNETCORE|10.0'),
                ('PHP:8.4', 'PHP|8.4'),
                ('JAVA:21-java21', 'JAVA|21-java21'),
                ('java:1.8:Java SE:8', 'java|1.8|Java SE|8'),
                (None, None)):
            with self.subTest(runtime=runtime):
                self.assertEqual(_StackRuntimeHelper.remove_delimiters(runtime), expected)

    def test_listing_uses_colons_in_json_table_and_tsv(self):
        helper = self._helper()
        with mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', return_value=helper):
            rows = list_runtimes(mock.Mock())
        self.assertEqual([row['config'] for row in rows], ['PYTHON:3.14', 'NODE:26'])
        for formatter in (format_json, format_table, format_tsv):
            with self.subTest(formatter=formatter.__name__):
                output = formatter(CommandResultItem(rows, table_transformer=transform_runtime_list_output))
                self.assertIn('PYTHON:3.14', output)
                self.assertIn('NODE:26', output)
                self.assertNotIn('|', output)
        self.assertEqual(helper._stacks[0].configs['linux_fx_version'], 'PYTHON|3.14')

    def test_runtime_listing_round_trips_to_internal_catalog(self):
        helper = self._helper()
        for row in helper.get_stacks_as_table():
            with self.subTest(runtime=row['config']):
                normalized = _StackRuntimeHelper.remove_delimiters(row['config'])
                self.assertIsNotNone(helper.resolve(normalized, linux=row['os'] == 'Linux'))

    def test_runtime_rejection_commands_use_valid_family_filters(self):
        families = {
            'PYTHON': 'python', 'node': 'node', 'PHP': 'php',
            'DOTNET': 'dotnet', 'DOTNETCORE': 'dotnet', 'ASPNET': 'dotnet',
            'JAVA': 'java', 'TOMCAT': 'java', 'JBOSSEAP': 'java',
            'unknown': None, 'ruby': None,
        }
        for family, runtime_filter in families.items():
            for delimiter in (':', '|'):
                with self.subTest(family=family, delimiter=delimiter):
                    expected = "az webapp list-runtimes --os-type linux"
                    if runtime_filter:
                        expected += " --runtime {}".format(runtime_filter)
                    self.assertEqual(get_linux_runtime_list_command(family + delimiter + '99.99'), expected)
        self.assertEqual(get_linux_runtime_list_command(None),
                         'az webapp list-runtimes --os-type linux')

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_configs')
    def test_config_set_rejection_recommends_filtered_native_command(self, get_configs, _site_operation):
        for is_linux in (True, False):
            for delimiter in (':', '|'):
                with self.subTest(is_linux=is_linux, delimiter=delimiter):
                    get_configs.return_value = types.SimpleNamespace(
                        linux_fx_version='PYTHON|3.14' if is_linux else None)
                    with mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper',
                                    wraps=_StackRuntimeHelper) as helper_class:
                        helper_class.return_value = self._helper()
                        with self.assertRaises(ValidationError) as context:
                            update_site_configs(mock.Mock(), 'rg', 'app', runtime='PYTHON' + delimiter + '99.99')
                    if is_linux:
                        self.assertIn("Run 'az webapp list-runtimes --os-type linux --runtime python'",
                                      str(context.exception))
                        self.assertIn("PYTHON:99.99", str(context.exception))
                    else:
                        self.assertEqual(str(context.exception),
                                         "Windows runtime 'PYTHON|99.99' is not supported."
                                         "Run 'az webapp list-runtimes --os-type windows' to cross check")

    def test_webapp_up_rejection_preserves_existing_guidance(self):
        from azure.cli.command_modules.appservice import custom
        for os_type in ('linux', 'windows'):
            with self.subTest(os=os_type):
                with mock.patch.multiple(custom, web_client_factory=mock.DEFAULT,
                                         get_profile_username=mock.DEFAULT, get_site_availability=mock.DEFAULT):
                    with mock.patch.object(custom, '_StackRuntimeHelper', wraps=_StackRuntimeHelper) as helper_class:
                        helper_class.return_value = self._helper()
                        with self.assertRaises(ValidationError) as context:
                            webapp_up(_get_test_cmd(), name='app', os_type=os_type, runtime='PYTHON:99.99')
                self.assertEqual(str(context.exception),
                                 "{} runtime 'PYTHON|99.99' is not supported. "
                                 "Please check supported runtimes with: "
                                 "'az webapp list-runtimes --os {}'".format(os_type, os_type))


class TestWebappUpRetirement(unittest.TestCase):

    def setUp(self):
        from azure.cli.core.mock import DummyCli
        from azure.cli.command_modules.appservice import AppserviceCommandsLoader

        self.cli_ctx = DummyCli()
        self.loader = AppserviceCommandsLoader(self.cli_ctx)
        self.command = self.loader.load_command_table(['webapp', 'up'])['webapp up']

    def test_webapp_up_has_no_warning_metadata(self):
        self.assertIsNone(self.command.deprecate_info)

    def test_webapp_up_does_not_emit_native_deprecation_warning_for_both_os_types(self):
        import io
        from contextlib import redirect_stderr
        from argparse import Namespace
        from azure.cli.core.commands import AzCliCommandInvoker

        self.cli_ctx.only_show_errors = False
        invoker = AzCliCommandInvoker(self.cli_ctx)
        invoker.commands_loader = self.loader
        self.cli_ctx.invocation = invoker
        for os_type in ('Windows', 'Linux'):
            with self.subTest(os_type=os_type):
                captured_err = io.StringIO()
                with redirect_stderr(captured_err):
                    invoker.resolve_warnings(self.command, Namespace(func=self.command, os_type=os_type))

                self.assertEqual(captured_err.getvalue(), '')

    def test_webapp_up_rejects_execution_before_clients_or_handler_are_called(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from azure.cli.core.azclierror import logger as error_logger
        from azure.cli.core.mock import DummyCli

        argument_sets = [
            [],
            ['--os-type', 'Windows'],
            ['--os-type', 'Linux'],
            ['--os-type', 'Windows', '--dryrun'],
            ['--os-type', 'Linux', '--dryrun'],
            ['--dryrun'],
            ['--html'],
            ['--runtime', 'PYTHON:3.14'],
            ['--runtime', 'DOTNETCORE:10.0', '--os-type', 'Windows'],
            ['--runtime', 'DOTNETCORE:10.0', '--os-type', 'Linux'],
            ['--runtime', 'PYTHON:3.14', '--html'],
            ['--location', 'West US 2'],
            ['-l', 'West US 2'],
            ['--app-service-environment', 'MyAse', '--plan', 'MyPlan', '--sku', 'I1V2',
             '--name', 'MyApp', '--resource-group', 'MyResourceGroup'],
            ['--name', 'MyApp', '--resource-group', 'MyResourceGroup', '--location', 'westus2',
             '--enriched-errors', 'false', '--domain-name-scope', 'TenantReuse'],
            ['--logs', '--launch-browser', '--basic-auth', 'Enabled',
             '--track-status', 'false', '--enable-kudu-warmup', 'false'],
            ['-n', 'MyApp', '-g', 'MyResourceGroup', '-p', 'MyPlan', '-l', 'westus2',
             '-r', 'PYTHON:3.14', '-b', '-e', 'MyAse'],
            ['--ids', '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/sites/MyApp'],
            ['--ids', '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/sites/MyApp',
             '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/sites/MyOtherApp', '--name', 'MyApp'],
            ['--only-show-errors'],
        ]
        with (
            mock.patch('azure.cli.command_modules.appservice.custom.webapp_up', autospec=True) as handler,
            mock.patch('azure.cli.command_modules.appservice._validators.web_client_factory') as validator_client,
            mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory') as handler_client,
            mock.patch('azure.cli.core.commands.parameters.get_subscription_locations',
                       side_effect=AssertionError('Retired commands must not look up Azure locations')) as locations,
        ):
            for arguments in argument_sets:
                with self.subTest(arguments=arguments):
                    output = io.StringIO()
                    stderr = io.StringIO()
                    with (
                        redirect_stdout(output),
                        redirect_stderr(stderr),
                        self.assertLogs(error_logger, level='ERROR') as errors,
                    ):
                        exit_code = DummyCli().invoke(['webapp', 'up'] + arguments)

                    self.assertEqual(exit_code, 1)
                    self.assertEqual(output.getvalue(), '')
                    self.assertEqual(stderr.getvalue(), '')
                    self.assertEqual(len(errors.records), 1)
                    self.assertEqual(
                        errors.records[0].getMessage(),
                        "The 'az webapp up' command is deprecated and no longer supported for Azure App Service. "
                        "Use 'webapp create and webapp deploy' instead.")
                    handler.assert_not_called()
                    validator_client.assert_not_called()
                    handler_client.assert_not_called()
                    locations.assert_not_called()

    def test_webapp_up_help_explains_deprecation_and_migration_for_both_os_types(self):
        import io
        from contextlib import redirect_stdout

        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exit_context:
            self.cli_ctx.invoke(['webapp', 'up', '--help'])

        self.assertEqual(exit_context.exception.code, 0)
        rendered = ' '.join(output.getvalue().split())
        self.assertEqual(rendered.lower().count("use 'webapp create and webapp deploy' instead."), 1)
        self.assertNotIn('This command has been deprecated', rendered)
        self.assertIn(
            "The 'az webapp up' command is deprecated and no longer supported for Azure App Service. "
            "Use 'webapp create and webapp deploy' instead.", rendered)
        self.assertIn('Invocations exit with an error without creating or deploying resources.', rendered)
        self.assertIn('Legacy arguments are accepted only to report this error and are hidden from help.', rendered)
        self.assertIn('Show the retirement message. This command exits with an error.', rendered)
        self.assertNotIn('To migrate:', rendered)
        self.assertNotIn('Create a webapp and deploy code from a local workspace', rendered)
        for option in (
            '--name', '--resource-group', '--plan', '--location', '--sku', '--os-type',
            '--runtime', '--dryrun', '--logs', '--launch-browser', '--html',
            '--app-service-environment', '--basic-auth', '--track-status',
            '--enable-kudu-warmup', '--enriched-errors', '--domain-name-scope', '--ids',
        ):
            with self.subTest(option=option):
                self.assertNotIn(option, rendered)
        self.assertIn('Global Arguments', rendered)
        for option in ('--help', '--debug', '--verbose', '--output', '--only-show-errors', '--subscription'):
            with self.subTest(option=option):
                self.assertIn(option, rendered)

    def test_webapp_up_argument_hiding_does_not_affect_replacement_commands(self):
        import io
        from contextlib import redirect_stdout
        from azure.cli.core.mock import DummyCli

        for command, option in (('create', '--plan'), ('deploy', '--src-path')):
            with self.subTest(command=command):
                output = io.StringIO()
                with redirect_stdout(output), self.assertRaises(SystemExit) as exit_context:
                    DummyCli().invoke(['webapp', command, '--help'])

                self.assertEqual(exit_context.exception.code, 0)
                self.assertRegex(output.getvalue(), r'(?m)^Arguments\s*$')
                self.assertIn('--name', output.getvalue())
                self.assertIn('--resource-group', output.getvalue())
                self.assertIn(option, output.getvalue())

    def test_webapp_up_remains_discoverable_in_group_help(self):
        import io
        from contextlib import redirect_stdout

        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exit_context:
            self.cli_ctx.invoke(['webapp', '--help'])

        self.assertEqual(exit_context.exception.code, 0)
        self.assertRegex(output.getvalue(), r'\bup\s+:\s+Deprecated command')


class TestWebappOutputTransformers(unittest.TestCase):

    def test_transform_webapp_site_output_renames_server_farm_id_for_sdk_model(self):
        farm_id = '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/serverfarms/plan'
        site = Site(location='westus', server_farm_id=farm_id)

        result = transform_webapp_site_output(site)

        self.assertEqual(result['appServicePlanId'], farm_id)
        self.assertNotIn('serverFarmId', result)

    def test_transform_webapp_site_output_renames_server_farm_id_from_properties(self):
        farm_id = '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/serverfarms/plan'
        site = {
            'location': 'westus',
            'properties': {
                'serverFarmId': farm_id,
                'name': 'myapp',
            },
        }

        result = transform_webapp_site_output(site)

        self.assertEqual(result['appServicePlanId'], farm_id)
        self.assertNotIn('serverFarmId', result['properties'])

    def test_transform_site_output_preserves_server_farm_id_for_other_app_types(self):
        farm_id = '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/serverfarms/plan'
        sites = [
            {'serverFarmId': farm_id, 'name': 'app1'},
            {'appServicePlanId': farm_id, 'name': 'app2'},
        ]

        result = transform_site_output(sites)

        self.assertEqual([site['appServicePlanId'] for site in result], [farm_id, farm_id])
        self.assertEqual(result[0]['serverFarmId'], farm_id)

    def test_transform_web_output_uses_app_service_plan_name(self):
        farm_id = '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/serverfarms/plan'

        result = transform_web_output({'name': 'app', 'appServicePlanId': farm_id})

        self.assertEqual(result['appServicePlan'], 'plan')
        self.assertNotIn('appServicePlanId', result)

    def test_transform_web_output_tolerates_missing_app_service_plan_id(self):
        result = transform_web_output({'name': 'app', 'state': 'Running'})

        self.assertEqual(result, {'name': 'app', 'state': 'Running'})


class TestDeploymentRollbackMocked(unittest.TestCase):

    def setUp(self):
        patches = [
            mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False),
            mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                       return_value={'Authorization': 'Bearer token'}),
            mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                       return_value='https://myapp.scm.azurewebsites.net'),
            mock.patch('azure.cli.command_modules.appservice.custom._ensure_linux_webapp'),
            mock.patch('azure.cli.command_modules.appservice.custom.time.sleep'),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def _response(status_code, payload=None):
        response = mock.MagicMock(status_code=status_code)
        response.json.return_value = payload
        return response

    @mock.patch('requests.request')
    def test_list_targets_returns_payload(self, request_mock):
        payload = {'available': True, 'targets': [{'deploymentId': 'abc'}]}
        request_mock.return_value = self._response(200, payload)

        result = list_deployment_rollback_targets(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result, payload)
        request_mock.assert_called_once_with(
            'GET', 'https://myapp.scm.azurewebsites.net/api/deployments/rollback/targets',
            headers={'Authorization': 'Bearer token'}, json=None, timeout=120, verify=True)

    @mock.patch('requests.request')
    def test_rollback_feature_disabled_raises_not_found(self, request_mock):
        request_mock.return_value = self._response(404, {'error': 'Deployment rollback feature is disabled'})

        with self.assertRaises(ResourceNotFoundError):
            start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp')

    @mock.patch('requests.request')
    def test_start_bad_target_surfaces_kudu_error(self, request_mock):
        request_mock.return_value = self._response(400, {'error': "Target deployment 'x' not found"})

        with self.assertRaisesRegex(Exception, "Target deployment 'x' not found"):
            start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='x')
        self.assertEqual(request_mock.call_args.kwargs['json'], {'targetDeploymentId': 'x'})

    _TARGETS = {'available': True, 'targets': [
        {'deploymentId': 'd2', 'deployedAt': '2026-12-09T13:24:56Z', 'deployer': 'OneDeploy', 'status': 'Success'},
        {'deploymentId': 'd1', 'deployedAt': '2026-12-08T10:00:00Z', 'deploymentTag': 'v1', 'status': 'Success'}]}

    @mock.patch('azure.cli.command_modules.appservice.custom.sys.stderr', new_callable=io.StringIO)
    @mock.patch('knack.prompting.prompt', side_effect=['5', '2'])
    @mock.patch('knack.prompting.verify_is_a_tty')
    @mock.patch('requests.get')
    @mock.patch('requests.request')
    def test_start_without_target_prompts_for_target(self, request_mock, get_mock, _tty_mock, prompt_mock,
                                                     stderr_mock):
        payload = {'status': 'Success', 'deploymentId': 'r1'}
        request_mock.side_effect = [self._response(200, self._TARGETS), self._response(200, payload)]
        get_mock.return_value = self._response(200, [{'id': 'd3', 'active': True, 'status': 4,
                                                      'end_time': '2026-12-09T13:27:42.3235568Z'}])

        result = start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result, payload)
        self.assertEqual(prompt_mock.call_count, 2)
        self.assertEqual(request_mock.call_args.kwargs['json'], {'targetDeploymentId': 'd1'})
        output = stderr_mock.getvalue()
        self.assertIn('Current deployment', output)
        self.assertIn('2026-12-09 13:27:42', output)
        self.assertRegex(output, r'\n  1\s+2026-12-09 13:24:56\s+d2')
        self.assertRegex(output, r'\n  2\s+2026-12-08 10:00:00\s+d1\s+v1')

    @mock.patch('knack.prompting.verify_is_a_tty', side_effect=NoTTYException)
    @mock.patch('requests.request')
    def test_start_without_target_non_interactive_lists_targets(self, request_mock, _tty_mock):
        request_mock.return_value = self._response(200, self._TARGETS)

        with self.assertRaisesRegex(RequiredArgumentMissingError, r'--target-deployment-id(.|\n)*d2(.|\n)*d1'):
            start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp')
        self.assertEqual(request_mock.call_count, 1)

    @mock.patch('requests.request')
    def test_start_without_target_and_no_history_raises(self, request_mock):
        request_mock.return_value = self._response(200, {'available': False, 'reason': 'nostate'})

        with self.assertRaises(ResourceNotFoundError):
            start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp')
        self.assertEqual(request_mock.call_count, 1)

    @mock.patch('requests.get')
    @mock.patch('requests.request')
    def test_start_sync_rollback_does_not_poll(self, request_mock, get_mock):
        payload = {'status': 'Success', 'deploymentId': 'r1'}
        request_mock.return_value = self._response(200, payload)

        result = start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='d1')

        self.assertEqual(result, payload)
        get_mock.assert_not_called()

    @mock.patch('requests.get')
    @mock.patch('requests.request')
    def test_start_async_rollback_no_wait_does_not_poll(self, request_mock, get_mock):
        request_mock.return_value = self._response(202, {'status': 'InProgress', 'deploymentId': 'r1'})

        result = start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='d1',
                                           no_wait=True)

        self.assertEqual(result['status'], 'InProgress')
        get_mock.assert_not_called()

    @mock.patch('requests.get')
    @mock.patch('requests.request')
    def test_start_async_rollback_waits_for_success(self, request_mock, get_mock):
        request_mock.return_value = self._response(202, {'status': 'InProgress', 'deploymentId': 'r1'})
        get_mock.side_effect = [self._response(404), self._response(200, {'status': 1}),
                                self._response(200, {'status': 4})]

        result = start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='d1')

        self.assertEqual(result['status'], 'Success')
        self.assertEqual(get_mock.call_count, 3)
        self.assertEqual(get_mock.call_args.args[0], 'https://myapp.scm.azurewebsites.net/api/deployments/r1')

    @mock.patch('requests.get')
    @mock.patch('requests.request')
    def test_start_async_rollback_failure_raises(self, request_mock, get_mock):
        request_mock.return_value = self._response(202, {'status': 'InProgress', 'deploymentId': 'r1'})
        get_mock.return_value = self._response(200, {'status': 3, 'status_text': 'extract failed'})

        with self.assertRaisesRegex(AzureResponseError, 'extract failed'):
            start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='d1')

    @mock.patch('requests.request')
    def test_start_rejects_nonpositive_timeout_before_rollback(self, request_mock):
        for timeout in (0, -1):
            with self.assertRaises(InvalidArgumentValueError):
                start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='d1',
                                          timeout=timeout)
        request_mock.assert_not_called()

    @mock.patch('requests.get')
    @mock.patch('requests.request')
    def test_start_async_rollback_status_unauthorized_fails_fast(self, request_mock, get_mock):
        request_mock.return_value = self._response(202, {'status': 'InProgress', 'deploymentId': 'r1'})
        get_mock.return_value = self._response(401)

        with self.assertRaises(UnauthorizedError):
            start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='d1')
        self.assertEqual(get_mock.call_count, 1)

    @mock.patch('requests.get')
    @mock.patch('requests.request')
    def test_start_async_rollback_caps_status_request_to_remaining_wait(self, request_mock, get_mock):
        request_mock.return_value = self._response(202, {'status': 'InProgress', 'deploymentId': 'r1'})
        get_mock.return_value = self._response(200, {'status': 1})
        clock = [1000.0]

        def _sleep(seconds):
            clock[0] += seconds

        with mock.patch('azure.cli.command_modules.appservice.custom.time.time', side_effect=lambda: clock[0]), \
                mock.patch('azure.cli.command_modules.appservice.custom.time.sleep', side_effect=_sleep):
            with self.assertRaisesRegex(AzureResponseError, 'Timed out'):
                start_deployment_rollback(_get_test_cmd(), 'myRG', 'myApp', target_deployment_id='d1', timeout=3)

        get_mock.assert_called_once()
        self.assertEqual(get_mock.call_args.kwargs['timeout'], 1)
        self.assertEqual(clock[0], 1003.0)


class TestSecureBuildMocked(unittest.TestCase):

    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom._ensure_linux_webapp')
    @mock.patch('requests.get')
    def test_show_secure_build_returns_report(self, requests_get_mock, _ensure_linux_mock,
                                              _scm_url_mock, _headers_mock, _verify_mock):
        report = {
            'summary': {'packagesAssessed': 10, 'vulnerablePackages': 1, 'vulnerabilitiesFound': 1},
            'findings': [{'package': 'sample', 'version': '1.0', 'advisory': {
                'severity': 'CRITICAL', 'cve': 'CVE-2026-0001', 'firstPatchedVersion': '1.1'}}]
        }
        response = mock.MagicMock(status_code=200)
        response.json.return_value = report
        requests_get_mock.return_value = response

        result = show_secure_build_report(_get_test_cmd(), 'myRG', 'myApp', slot='staging', rescan=True)

        self.assertEqual(result['summary'], report['summary'])
        self.assertEqual(result['findings'], report['findings'])
        self.assertEqual(
            result['kuduUrl'],
            'https://myapp.scm.azurewebsites.net/securebuild')
        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/securebuild',
            headers={'Authorization': 'Bearer token'},
            params={'rescan': 'true'},
            timeout=330,
            verify=True)

    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers', return_value={})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://scm')
    @mock.patch('azure.cli.command_modules.appservice.custom._ensure_linux_webapp')
    @mock.patch('requests.get')
    def test_show_secure_build_404_is_unavailable(self, requests_get_mock, _ensure_linux_mock,
                                                  _scm_url_mock, _headers_mock, _verify_mock):
        requests_get_mock.return_value = mock.MagicMock(status_code=404)

        with self.assertRaises(ResourceNotFoundError):
            show_secure_build_report(_get_test_cmd(), 'myRG', 'myApp')

    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    @mock.patch('azure.cli.command_modules.appservice.custom._request_secure_build_report')
    def test_post_deployment_summary_does_not_raise(self, request_mock, logger_mock):
        request_mock.side_effect = AzureResponseError('scan failed')
        params = mock.MagicMock(
            is_linux_webapp=True,
            webapp_name='myApp',
            resource_group_name='myRG',
            slot=None,
            src_url=None,
            is_async_deployment=False,
            cmd=_get_test_cmd())

        _show_secure_build_after_deployment(params)

        logger_mock.warning.assert_called_once()
        self.assertIn('Deployment succeeded', logger_mock.warning.call_args.args[0])

    @mock.patch('azure.cli.command_modules.appservice.custom._print_secure_build_kudu_footer')
    @mock.patch('azure.cli.command_modules.appservice.custom._log_secure_build_report_summary')
    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    @mock.patch('azure.cli.command_modules.appservice.custom._request_secure_build_report')
    def test_post_deployment_shows_summary_and_link_for_same_report(
            self, request_mock, logger_mock, summary_mock, footer_mock):
        report = {'summary': {'vulnerabilitiesFound': 1}, 'kuduUrl': 'https://scm/securebuild'}
        request_mock.return_value = report
        params = mock.MagicMock(
            is_linux_webapp=True,
            webapp_name='myApp',
            resource_group_name='myRG',
            slot=None,
            src_url=None,
            is_async_deployment=False,
            cmd=_get_test_cmd())

        _show_secure_build_after_deployment(params)

        summary_mock.assert_called_once_with(report)
        footer_mock.assert_called_once_with(report)
        self.assertIn('view findings from this report', logger_mock.warning.call_args.args[0])

    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    @mock.patch('azure.cli.command_modules.appservice.custom._request_secure_build_report')
    def test_post_deployment_defers_secure_build_for_url_deployments(self, request_mock, logger_mock):
        cases = (
            ('https://example.com/app.zip', None, 'staging',
             'az webapp secure-build show --name myApp --resource-group myRG --slot staging'),
            ('https://example.com/app.zip', False, None,
             'az webapp secure-build show --name myApp --resource-group myRG'),
        )
        for src_url, is_async, slot, expected_command in cases:
            with self.subTest(src_url=src_url, is_async=is_async, slot=slot):
                logger_mock.reset_mock()
                params = mock.MagicMock(
                    is_linux_webapp=True,
                    webapp_name='myApp',
                    resource_group_name='myRG',
                    slot=slot,
                    src_url=src_url,
                    is_async_deployment=is_async,
                    cmd=_get_test_cmd())

                _show_secure_build_after_deployment(params)

                logger_mock.warning.assert_called_once_with(
                    "After the deployment completes, run '%s' to view Secure Build analysis.",
                    expected_command)
        request_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom._print_secure_build_kudu_footer')
    @mock.patch('azure.cli.command_modules.appservice.custom._log_secure_build_report_summary')
    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    @mock.patch('azure.cli.command_modules.appservice.custom._request_secure_build_report')
    def test_post_deployment_shows_secure_build_for_local_async_deployment(
            self, request_mock, logger_mock, summary_mock, footer_mock):
        report = {'summary': {'vulnerabilitiesFound': 1}, 'kuduUrl': 'https://scm/securebuild'}
        request_mock.return_value = report
        params = mock.MagicMock(
            is_linux_webapp=True,
            webapp_name='myApp',
            resource_group_name='myRG',
            slot=None,
            src_url=None,
            is_async_deployment=True,
            cmd=_get_test_cmd())

        _show_secure_build_after_deployment(params)

        request_mock.assert_called_once_with(params.cmd, 'myRG', 'myApp', None)
        summary_mock.assert_called_once_with(report)
        footer_mock.assert_called_once_with(report)
        logger_mock.warning.assert_called_once_with(
            "Run '%s' to view findings from this report in the CLI.",
            'az webapp secure-build show --name myApp --resource-group myRG')

    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    @mock.patch('azure.cli.command_modules.appservice.custom._request_secure_build_report')
    def test_post_deployment_secure_build_reports_linux_only_before_url_guidance(
            self, request_mock, logger_mock):
        params = mock.MagicMock(
            is_linux_webapp=False,
            webapp_name='myWindowsApp',
            resource_group_name='myRG',
            slot=None,
            src_url='https://example.com/app.zip',
            is_async_deployment=True,
            cmd=_get_test_cmd())

        _show_secure_build_after_deployment(params)

        logger_mock.warning.assert_called_once_with(
            'Secure Build analysis is currently supported only for Linux web apps.')
        request_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom._get_visit_url', return_value='https://myApp')
    @mock.patch('azure.cli.command_modules.appservice.custom._log_webapp_troubleshoot_status_tip')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_ondeploy_headers', return_value={})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_onedeploy_status_url', return_value='status-url')
    @mock.patch('azure.cli.command_modules.appservice.custom._build_onedeploy_url', return_value='deploy-url')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_onedeploy_request_body',
                return_value=('request-body', None))
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    def test_url_deployment_reports_submission_and_preserves_response(
            self, logger_mock, send_request_mock, _request_body_mock, _deploy_url_mock, _status_url_mock,
            _headers_mock, _troubleshoot_tip_mock, _visit_url_mock):
        from azure.cli.command_modules.appservice.custom import _make_onedeploy_request

        response_body = {'complete': False, 'status': 0, 'status_text': 'Receiving changes.'}
        response = mock.MagicMock(status_code=202, headers={'content-type': 'application/json'})
        response.json.return_value = {'properties': response_body}
        send_request_mock.return_value = response
        params = mock.MagicMock(
            src_url='https://example.com/app.zip',
            is_linux_webapp=True,
            is_functionapp=False,
            enable_kudu_warmup=False,
            track_status=True,
            show_secure_build=False,
            webapp_name='myApp',
            resource_group_name='myRG',
            slot=None,
            cmd=_get_test_cmd())

        result = _make_onedeploy_request(params)

        self.assertEqual(result, response_body)
        logger_mock.warning.assert_any_call('Deployment was submitted asynchronously')
        self.assertNotIn(
            mock.call('Deployment has completed successfully'),
            logger_mock.warning.call_args_list)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_visit_url', return_value='https://myApp')
    @mock.patch('azure.cli.command_modules.appservice.custom._check_runtimestatus_with_deploymentstatusapi')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_ondeploy_headers', return_value={})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_onedeploy_status_url', return_value='status-url')
    @mock.patch('azure.cli.command_modules.appservice.custom._build_onedeploy_url', return_value='deploy-url')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_onedeploy_request_body',
                return_value=('request-body', None))
    @mock.patch('requests.post')
    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    def test_local_async_deployment_reports_completion_and_preserves_response(
            self, logger_mock, post_mock, _request_body_mock, _deploy_url_mock, _status_url_mock,
            _headers_mock, deployment_status_mock, _visit_url_mock):
        from azure.cli.command_modules.appservice.custom import _make_onedeploy_request

        response_body = {'complete': False, 'status': 0, 'status_text': 'Receiving changes.'}
        post_mock.return_value = mock.MagicMock(status_code=202)
        deployment_status_mock.return_value = response_body
        params = mock.MagicMock(
            src_url=None,
            is_async_deployment=True,
            is_linux_webapp=True,
            is_functionapp=False,
            enable_kudu_warmup=False,
            track_status=True,
            show_secure_build=False,
            webapp_name='myApp',
            resource_group_name='myRG',
            slot=None,
            timeout=None,
            cmd=_get_test_cmd())

        result = _make_onedeploy_request(params)

        self.assertEqual(result, response_body)
        logger_mock.warning.assert_any_call('Deployment has completed successfully')
        self.assertNotIn(
            mock.call('Deployment was submitted asynchronously'),
            logger_mock.warning.call_args_list)

    @mock.patch('azure.cli.command_modules.appservice.custom._render_secure_build_table_report')
    def test_secure_build_table_output_renders_full_report(self, render_mock):
        report = {
            'findings': [{'package': 'sample', 'version': '1.0', 'advisory': {
                'severity': 'CRITICAL', 'advisoryId': 'GHSA-test', 'firstPatchedVersion': '1.1'}}]
        }

        rows = transform_secure_build_output(report)

        self.assertEqual(rows, [])
        render_mock.assert_called_once_with(report, file=sys.stdout)

    def test_secure_build_table_output_is_limited_to_twenty_findings(self):
        findings = [
            {'package': 'sample-{}'.format(index), 'version': '1.0', 'advisory': {}}
            for index in range(25)
        ]

        rows = transform_secure_build_output(findings)

        self.assertEqual(len(rows), 20)
        self.assertEqual(rows[-1]['Component'], 'sample-19')

    def test_secure_build_table_output_is_empty_without_findings(self):
        self.assertEqual(transform_secure_build_output([]), [])

    def test_secure_build_table_output_accepts_queried_findings(self):
        rows = transform_secure_build_output([
            {'package': 'sample', 'version': '1.0', 'advisory': {
                'severity': 'CRITICAL', 'advisoryId': 'GHSA-test',
                'firstPatchedVersion': '1.1'}}
        ])

        self.assertEqual(rows[0]['Component'], 'sample')
        self.assertEqual(rows[0]['Vulnerability'], 'GHSA-test')

    def test_secure_build_query_active_table_skips_rich_transformer(self):
        transformer = mock.MagicMock(side_effect=AssertionError(
            'The table transformer must not run after --query.'))
        queried_findings = [
            {'package': 'sample', 'version': '1.0', 'advisory': {
                'severity': 'CRITICAL', 'advisoryId': 'GHSA-test'}}
        ]

        output = format_table(CommandResultItem(
            queried_findings,
            table_transformer=transformer,
            is_query_active=True))

        transformer.assert_not_called()
        self.assertIn('Package', output)
        self.assertIn('sample', output)
        self.assertNotIn('Secure Build:', output)

    @mock.patch('azure.cli.command_modules.appservice.custom.print_styled_text')
    def test_secure_build_summary_includes_scan_context(self, print_styled_text_mock):
        _log_secure_build_report_summary({
            'deploymentId': 'deployment-1',
            'generatedAtUtc': '2026-09-25T10:00:00Z',
            'runtime': {'framework': 'PYTHON', 'version': '3.13'},
            'summary': {
                'packagesAssessed': 9,
                'vulnerabilitiesFound': 2,
                'vulnerablePackages': 1,
            },
            'findings': [{}, {}],
            'kuduUrl': 'https://myapp.scm.azurewebsites.net/securebuild',
        })

        summary_parts = print_styled_text_mock.call_args.args[0]
        summary_text = ''.join(part[1] for part in summary_parts)
        self.assertEqual(summary_parts[0][0].value, 'highlight')
        self.assertEqual(summary_parts[2][0].value, 'error')
        self.assertIn('Secure Build: Open source vulnerabilities in app packages', summary_text)
        self.assertIn('Secure Build found 2 critical vulnerabilities in 1 affected package.', summary_text)
        self.assertNotIn('scan completed', summary_text)
        self.assertNotIn('Summary', summary_text)
        self.assertIn('Deployment ID', summary_text)
        self.assertIn('deployment-1', summary_text)
        self.assertIn('Runtime', summary_text)
        self.assertIn('PYTHON 3.13', summary_text)
        self.assertIn('Packages scanned', summary_text)
        self.assertIn('Report generated', summary_text)
        self.assertIn('2026-09-25T10:00:00Z', summary_text)
        self.assertNotIn('-' * 72, summary_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.print_styled_text')
    def test_secure_build_table_report_reports_truncated_findings(self, print_styled_text_mock):
        _render_secure_build_table_report({
            'findings': [{} for _ in range(38)],
            'kuduUrl': 'https://myapp.scm.azurewebsites.net/securebuild',
        })

        _, findings_section = print_styled_text_mock.call_args_list[1].args[0]
        self.assertIn('Critical vulnerabilities (showing first 20 of 38)', findings_section)

    @mock.patch('azure.cli.command_modules.appservice.custom.print_styled_text')
    def test_secure_build_summary_styles_clean_result_as_success(self, print_styled_text_mock):
        _log_secure_build_report_summary({
            'findings': [],
            'kuduUrl': 'https://myapp.scm.azurewebsites.net/securebuild',
        })

        summary_parts = print_styled_text_mock.call_args.args[0]
        summary_text = ''.join(part[1] for part in summary_parts)
        success_parts = [part for part in summary_parts if part[0].value == 'success']
        self.assertEqual(len(success_parts), 1)
        self.assertEqual(
            success_parts[0][1],
            'Secure Build detected no critical vulnerabilities. '
            'The scanned packages have no matching alerts.')
        self.assertIn('Secure Build: Open source vulnerabilities in app packages', summary_text)
        self.assertNotIn('scan completed', summary_text)
        self.assertNotIn('Summary', summary_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.print_styled_text')
    def test_secure_build_table_report_ends_with_kudu_link(self, print_styled_text_mock):
        _render_secure_build_table_report({
            'findings': [{'package': 'sample', 'version': '1.0', 'advisory': {
                'severity': 'CRITICAL', 'advisoryId': 'GHSA-test',
                'detailsUrl': 'https://github.com/advisories/GHSA-test'}}],
            'kuduUrl': 'https://myapp.scm.azurewebsites.net/securebuild',
        })

        _, findings_section = print_styled_text_mock.call_args_list[1].args[0]
        self.assertIn('Critical vulnerabilities (1)\nComponent', findings_section)
        self.assertNotIn('showing first', findings_section)
        self.assertIn('GHSA-test', findings_section)
        self.assertIn('\x1b]8;;https://github.com/advisories/GHSA-test\x1b\\', findings_section)
        self.assertNotIn('\x1b[4m', findings_section)
        source_parts = print_styled_text_mock.call_args_list[-2].args[0]
        source_text = ''.join(part[1] for part in source_parts)
        self.assertIn('Source: https://github.com/advisories', source_text)
        self.assertIn(' (Critical vulnerabilities only).', source_text)
        self.assertNotIn('\x1b]8;;', source_text)
        self.assertNotIn('Kudu access is required', source_text)
        footer_parts = print_styled_text_mock.call_args_list[-1].args[0]
        footer_text = ''.join(part[1] for part in footer_parts)
        self.assertIn('\nTo view the full report, visit: ', footer_text)
        self.assertIn('https://myapp.scm.azurewebsites.net/securebuild', footer_text)
        self.assertNotIn('\x1b]8;;', footer_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.format_styled_text',
                return_value='<hyperlink>CVE-2026-0001</hyperlink>')
    def test_secure_build_vulnerability_uses_terminal_hyperlink(
            self, format_styled_text_mock):
        link = _terminal_hyperlink(
            'CVE-2026-0001', 'https://github.com/advisories/GHSA-test')

        style, label = format_styled_text_mock.call_args.args[0]
        self.assertEqual(style.value, 'hyperlink')
        self.assertEqual(label, 'CVE-2026-0001')
        self.assertIn('\x1b]8;;https://github.com/advisories/GHSA-test\x1b\\', link)
        self.assertIn('<hyperlink>CVE-2026-0001</hyperlink>', link)
        self.assertNotIn('\x1b[4m', link)
        self.assertTrue(link.endswith('\x1b]8;;\x1b\\'))


class TestTroubleshootDeploymentMocked(unittest.TestCase):

    def setUp(self):
        ensure_linux_patcher = mock.patch(
            'azure.cli.command_modules.appservice.custom._ensure_linux_webapp')
        self.ensure_linux_mock = ensure_linux_patcher.start()
        self.addCleanup(ensure_linux_patcher.stop)

    @mock.patch('requests.get')
    def test_troubleshoot_deployment_raises_on_windows(self, requests_get_mock):
        self.ensure_linux_mock.side_effect = ArgumentUsageError(
            "'az webapp troubleshoot deployment' is only supported for Linux web apps.")

        with self.assertRaises(ArgumentUsageError) as context:
            troubleshoot_deployment(_get_test_cmd(), 'myRG', 'myWindowsApp')

        self.assertIn(
            "'az webapp troubleshoot deployment' is only supported for Linux web apps.",
            str(context.exception))
        self.ensure_linux_mock.assert_called_once_with(
            mock.ANY, 'myRG', 'myWindowsApp', None,
            command_label="'az webapp troubleshoot deployment'")
        requests_get_mock.assert_not_called()

    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom._get_arm_deployment_status')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_deployment_combines_kudu_and_arm(
            self, requests_get_mock, _scm_url_mock, _headers_mock, arm_status_mock, _verify_mock):
        response = mock.MagicMock(status_code=200)
        response.json.return_value = {
            'id': 'deployment-1',
            'status': 4,
            'status_text': '',
            'complete': True,
            'active': True,
            'end_time': '2026-09-24T10:56:30Z',
            'deployer': 'OneDeploy',
            'provisioningState': 'Succeeded',
            'log_url': 'https://myapp.scm.azurewebsites.net/api/deployments/deployment-1/log',
        }
        requests_get_mock.return_value = response
        arm_status_mock.return_value = {
            'status': 'RuntimeSuccessful',
            'numberOfInstancesInProgress': 0,
            'numberOfInstancesSuccessful': 2,
            'numberOfInstancesFailed': 0,
        }

        result = troubleshoot_deployment(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result['deploymentId'], 'deployment-1')
        self.assertEqual(result['activeDeploymentId'], 'deployment-1')
        self.assertEqual(result['state'], 'RuntimeSuccessful')
        self.assertFalse(result['inProgress'])
        self.assertEqual(result['runtime']['instancesSuccessful'], 2)
        self.assertEqual(
            result['kuduUrl'],
            'https://myapp.scm.azurewebsites.net/api/deployments/deployment-1')
        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/deployments/latest',
            headers={'Authorization': 'Bearer token'},
            timeout=30,
            verify=True)

    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom._get_arm_deployment_status', return_value=None)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers', return_value={})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://scm')
    @mock.patch('requests.get')
    def test_troubleshoot_deployment_accepts_in_progress_response(
            self, requests_get_mock, _scm_url_mock, _headers_mock, _arm_status_mock, _verify_mock):
        response = mock.MagicMock(status_code=202)
        response.json.return_value = {
            'id': 'deployment-1',
            'status': 1,
            'status_text': 'Building and Deploying',
            'complete': False,
            'active': False,
            'start_time': '2026-09-24T10:56:30Z',
        }
        requests_get_mock.return_value = response

        result = troubleshoot_deployment(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result['state'], 'Building and Deploying')
        self.assertTrue(result['inProgress'])
        self.assertFalse(result['active'])
        self.assertEqual(result['kudu']['statusCode'], 202)
        self.assertEqual(
            result['kuduUrl'],
            'https://scm/api/deployments/deployment-1')

    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom._get_arm_deployment_status', return_value=None)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers', return_value={})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://scm')
    @mock.patch('requests.get')
    def test_troubleshoot_deployment_without_id_links_to_deployment_list(
            self, requests_get_mock, _scm_url_mock, _headers_mock, _arm_status_mock, _verify_mock):
        response = mock.MagicMock(status_code=200)
        response.json.return_value = {'status': 4, 'complete': True, 'active': True}
        requests_get_mock.return_value = response

        result = troubleshoot_deployment(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result['kuduUrl'], 'https://scm/api/deployments')

    @mock.patch('azure.cli.core.util.should_disable_connection_verify', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers', return_value={})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', return_value='https://scm')
    @mock.patch('requests.get')
    def test_troubleshoot_deployment_without_history(
            self, requests_get_mock, _scm_url_mock, _headers_mock, _verify_mock):
        requests_get_mock.return_value = mock.MagicMock(status_code=404)

        result = troubleshoot_deployment(_get_test_cmd(), 'myRG', 'myApp', slot='staging')

        self.assertEqual(result['state'], 'NoDeployment')
        self.assertFalse(result['inProgress'])
        self.assertEqual(result['slot'], 'staging')
        self.assertEqual(result['kuduUrl'], 'https://scm/api/deployments')

    def test_troubleshoot_deployment_table_output(self):
        rows = transform_troubleshoot_deployment_output({
            'deploymentId': 'deployment-1',
            'state': 'BuildInProgress',
            'inProgress': True,
            'complete': False,
            'active': False,
            'deployer': 'OneDeploy',
            'lastDeploymentTime': '2026-09-24T10:56:30Z',
            'runtime': {'instancesSuccessful': 1, 'instancesFailed': 0},
        })

        self.assertEqual(rows[0]['State'], 'BuildInProgress')
        self.assertFalse(rows[0]['Active'])
        self.assertEqual(rows[0]['Succeeded'], 1)
        self.assertEqual(rows[0]['Failed'], 0)
        self.assertEqual(list(rows[0]), [
            'DeploymentId', 'State', 'Active', 'Succeeded', 'Failed', 'LastDeploymentTime'])


class TestTroubleshootConfigDiscovery(unittest.TestCase):

    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    def test_tip_is_shown_for_linux_webapp(self, logger_mock):
        _log_webapp_troubleshoot_config_tip('myApp', 'myRG', True)

        logger_mock.warning.assert_called_once_with(
            "Tip: run 'az webapp troubleshoot config --name %s --resource-group %s --report' "
            "to validate app configuration and see recent runtime errors.",
            'myApp', 'myRG')

    @mock.patch('azure.cli.command_modules.appservice.custom.logger')
    def test_tip_is_hidden_for_windows_webapp(self, logger_mock):
        _log_webapp_troubleshoot_config_tip('myApp', 'myRG', False)

        logger_mock.warning.assert_not_called()


class TestWebappMocked(unittest.TestCase):
    def setUp(self):
        self.client = WebSiteManagementClient(mock.MagicMock(), '123455678')

    @mock.patch('azure.cli.command_modules.appservice.custom._update_site_source_control_properties_for_gh_action')
    @mock.patch('azure.cli.command_modules.appservice.custom._add_publish_profile_to_github')
    @mock.patch('azure.cli.command_modules.appservice.custom.prompt_y_n')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_app_runtime_info')
    @mock.patch('github.Github')
    @mock.patch('azure.cli.command_modules.appservice.custom.parse_resource_id')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_app_details')
    def test_webapp_github_actions_add(self, get_app_details_mock, web_client_factory_mock, site_availability_mock, *args):
        runtime = "NODE:26-lts"
        rg = "group"
        is_linux = True
        cmd = _get_test_cmd()
        get_app_details_mock.return_value = mock.Mock()
        get_app_details_mock.return_value.resource_group = rg
        web_client_factory_mock.return_value.app_service_plans.get.return_value.reserved = is_linux
        site_availability_mock.return_value.name_available = False

        with mock.patch('azure.cli.command_modules.appservice.custom._runtime_supports_github_actions', autospec=True) as m:
            add_github_actions(cmd, rg, "name", "repo", runtime, "token")
            m.assert_called_with(cmd=cmd, runtime_string="NODE|26", is_linux=is_linux)
            m.return_value = False
            with self.assertRaises(ValidationError) as context:
                add_github_actions(cmd, rg, "name", "repo", runtime, "token")
            self.assertIn("Run 'az webapp list-runtimes --os-type linux --runtime node'",
                          str(context.exception))
            web_client_factory_mock.return_value.app_service_plans.get.return_value.reserved = False
            with self.assertRaises(ValidationError) as context:
                add_github_actions(cmd, rg, "name", "repo", runtime, "token")
            self.assertEqual(str(context.exception),
                             "Runtime NODE|26 is not supported for GitHub Actions deployments.")

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    def test_set_deployment_user_creds(self, client_factory_mock):
        class MockClient:
            def update_publishing_user(self, user):
                # Don't do an actual call, just return the incoming user
                return user

        client_factory_mock.return_value = MockClient()

        # action
        user = set_deployment_user(_get_test_cmd(), 'admin', 'verySecret1')

        # assert things get wired up with a result returned
        assert user.publishing_user_name == 'admin'
        assert user.publishing_password == 'verySecret1'

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    def test_set_source_control_token(self, client_factory_mock):
        client = mock.Mock()
        client_factory_mock.return_value = client
        cmd_mock = _get_test_cmd()
        SourceControl, SourceControlProperties = cmd_mock.get_models('SourceControl', 'SourceControlProperties')
        sc = SourceControl(properties=SourceControlProperties(token='veryNiceToken'))
        client.update_source_control.return_value = sc

        # action
        result = update_git_token(cmd_mock, 'veryNiceToken')

        # assert things gets wired up
        self.assertEqual(result.token, None)

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    def test_set_domain_name(self, client_factory_mock):
        client = mock.Mock()
        client_factory_mock.return_value = client
        cmd_mock = _get_test_cmd()
        # set up the return value for getting a webapp
        Site, HostNameBinding = cmd_mock.get_models('Site', 'HostNameBinding')
        webapp = Site(location='westus')
        webapp.name = 'veryNiceWebApp'
        client.web_apps.get.return_value = webapp

        # set up the result value of putting a domain name
        domain = 'veryNiceDomain'
        binding = HostNameBinding(domain_id=domain,
                                  custom_host_name_dns_record_type='A',
                                  host_name_type='Managed')
        client.web_apps.create_or_update_host_name_binding.return_value = binding
        client.web_apps.create_or_update_host_name_binding_slot.return_value = binding
        # action
        result = add_hostname(cmd_mock, 'g1', webapp.name, domain)

        # assert
        self.assertEqual(result.domain_id, domain)

        # action- Slot
        result = add_hostname(cmd_mock, 'g1', webapp.name, domain, 'slot1')

        # assert
        self.assertEqual(result.domain_id, domain)

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    def test_get_external_ip_from_ase(self, client_factory_mock):
        client = mock.Mock()
        client_factory_mock.return_value = client
        cmd_mock = _get_test_cmd()
        # set up the web inside a ASE, with an ip based ssl binding
        HostingEnvironmentProfile = cmd_mock.get_models('HostingEnvironmentProfile')
        host_env = HostingEnvironmentProfile(id='id11')
        host_env.name = 'ase1'
        host_env.resource_group = 'myRg'

        HostNameSslState, SslState, Site, AddressResponse = \
            cmd_mock.get_models('HostNameSslState', 'SslState', 'Site', 'AddressResponse')

        host_ssl_state = HostNameSslState(ssl_state=SslState.ip_based_enabled, virtual_ip='1.2.3.4')
        client.web_apps.get.return_value = Site(name='antarctica', hosting_environment_profile=host_env,
                                                host_name_ssl_states=[host_ssl_state], location='westus')
        client.app_service_environments.list_vips.return_value = AddressResponse()

        # action
        result = get_external_ip(cmd_mock, 'myRg', 'myWeb')

        # assert, we return the virtual ip from the ip based ssl binding
        self.assertEqual('1.2.3.4', result['ip'])

        # tweak to have no ip based ssl binding, but it is in an internal load balancer
        host_ssl_state2 = HostNameSslState(ssl_state=SslState.sni_enabled)
        client.web_apps.get.return_value = Site(name='antarctica', hosting_environment_profile=host_env,
                                                host_name_ssl_states=[host_ssl_state2], location='westus')
        client.app_service_environments.list_vips.return_value = AddressResponse(internal_ip_address='4.3.2.1')

        # action
        result = get_external_ip(cmd_mock, 'myRg', 'myWeb')

        # assert, we take the ILB address
        self.assertEqual('4.3.2.1', result['ip'])

        # tweak to have no ip based ssl binding, and not in internal load balancer
        host_ssl_state2 = HostNameSslState(ssl_state=SslState.sni_enabled)
        client.web_apps.get.return_value = Site(name='antarctica', hosting_environment_profile=host_env,
                                                host_name_ssl_states=[host_ssl_state2], location='westus')
        client.app_service_environments.list_vips.return_value = AddressResponse(service_ip_address='1.1.1.1')

        # action
        result = get_external_ip(cmd_mock, 'myRg', 'myWeb')

        # assert, we take service ip
        self.assertEqual('1.1.1.1', result['ip'])

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._resolve_hostname_through_dns', autospec=True)
    def test_get_external_ip_from_dns(self, resolve_hostname_mock, client_factory_mock):
        client = mock.Mock()
        client_factory_mock.return_value = client
        cmd_mock = _get_test_cmd()
        # set up the web inside a ASE, with an ip based ssl binding
        Site = cmd_mock.get_models('Site')
        site = Site(name='antarctica', location='westus')
        site.default_host_name = 'myweb.com'
        client.web_apps.get.return_value = site

        # action
        get_external_ip(mock.MagicMock(), 'myRg', 'myWeb')

        # assert, we return the virtual ip from the ip based ssl binding
        resolve_hostname_mock.assert_called_with('myweb.com')

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp', autospec=True)
    def test_update_site_config(self, is_centauri_functionapp_mock, site_op_mock):

        cmd_mock = _get_test_cmd()
        SiteConfig = cmd_mock.get_models('SiteConfig')
        site_config = SiteConfig()
        site_op_mock.return_value = site_config

        is_centauri_functionapp_mock.return_value = False
        # action
        update_site_configs(cmd_mock, 'myRG', 'myweb', java_version='1.8')
        # assert
        self.assertEqual(site_config.java_version, '1.8')
        # point check some unrelated properties should stay at None
        self.assertEqual(site_config.use32_bit_worker_process, None)
        self.assertEqual(site_config.java_container, None)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp', autospec=True)
    def test_update_site_config_generic_configurations_camelcase(self, is_centauri_functionapp_mock, site_op_mock):
        """Verify that camelCase key=value properties in --generic-configurations (e.g. webJobsEnabled=false)
        are serialized under properties.webJobsEnabled (not at resource root) and that the string 'false'
        is coerced to boolean False (GitHub issue #33823)."""
        cmd_mock = _get_test_cmd()
        SiteConfigResource = cmd_mock.get_models('SiteConfigResource')
        SiteConfig = cmd_mock.get_models('SiteConfig')
        site_config_resource = SiteConfigResource()
        site_config_resource.properties = SiteConfig()
        site_op_mock.return_value = site_config_resource

        is_centauri_functionapp_mock.return_value = False
        # action: pass webJobsEnabled (camelCase, not a named SDK property) via generic_configurations
        update_site_configs(cmd_mock, 'myRG', 'myweb',
                            generic_configurations=['webJobsEnabled=false'])
        # assert: the property must be on properties (the SiteConfig child), not at resource root
        self.assertNotIn('webJobsEnabled', dict(site_config_resource))
        self.assertIn('webJobsEnabled', dict(site_config_resource.properties))
        # assert: string 'false' from key=value form must be coerced to boolean False
        self.assertIs(site_config_resource.properties['webJobsEnabled'], False)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp', autospec=True)
    def test_update_site_config_generic_configurations_camelcase_json(self, is_centauri_functionapp_mock, site_op_mock):
        """Verify that camelCase properties in --generic-configurations provided as JSON
        (e.g. {"webJobsEnabled": false}) are serialized under properties.webJobsEnabled."""
        cmd_mock = _get_test_cmd()
        SiteConfigResource = cmd_mock.get_models('SiteConfigResource')
        SiteConfig = cmd_mock.get_models('SiteConfig')
        site_config_resource = SiteConfigResource()
        site_config_resource.properties = SiteConfig()
        site_op_mock.return_value = site_config_resource

        is_centauri_functionapp_mock.return_value = False
        # action: pass webJobsEnabled as a JSON object
        update_site_configs(cmd_mock, 'myRG', 'myweb',
                            generic_configurations=['{"webJobsEnabled": false}'])
        # assert: property must be on the SiteConfig child (properties), not at resource root
        self.assertNotIn('webJobsEnabled', dict(site_config_resource))
        self.assertIn('webJobsEnabled', dict(site_config_resource.properties))
        self.assertIs(site_config_resource.properties['webJobsEnabled'], False)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp', autospec=True)
    def test_update_site_config_generic_configurations_request_body_serialization(
            self, is_centauri_functionapp_mock, site_op_mock):
        """Regression test: the serialized ARM request body must contain webJobsEnabled under
        'properties', never at the resource root.  A root-level webJobsEnabled is silently
        ignored by ARM, leaving properties.webJobsEnabled unchanged (the live bug)."""
        import json
        from azure.mgmt.web._utils.model_base import SdkJSONEncoder

        cmd_mock = _get_test_cmd()
        SiteConfigResource = cmd_mock.get_models('SiteConfigResource')
        SiteConfig = cmd_mock.get_models('SiteConfig')
        site_config_resource = SiteConfigResource()
        site_config_resource.properties = SiteConfig()
        site_config_resource.properties.always_on = True  # existing setting
        site_op_mock.return_value = site_config_resource

        is_centauri_functionapp_mock.return_value = False

        # Test key=value form
        update_site_configs(cmd_mock, 'myRG', 'myweb',
                            generic_configurations=['webJobsEnabled=false'])

        body = json.loads(json.dumps(site_config_resource, cls=SdkJSONEncoder, exclude_readonly=True))
        # webJobsEnabled must NOT appear at the resource root
        self.assertNotIn('webJobsEnabled', body,
                         "webJobsEnabled must not be at resource root; ARM ignores root-level props")
        # webJobsEnabled must appear under properties
        self.assertIn('properties', body)
        self.assertIn('webJobsEnabled', body['properties'])
        self.assertIs(body['properties']['webJobsEnabled'], False)

        # Test JSON-file form
        site_config_resource2 = SiteConfigResource()
        site_config_resource2.properties = SiteConfig()
        site_config_resource2.properties.always_on = True
        site_op_mock.return_value = site_config_resource2

        update_site_configs(cmd_mock, 'myRG', 'myweb',
                            generic_configurations=['{"webJobsEnabled": false}'])

        body2 = json.loads(json.dumps(site_config_resource2, cls=SdkJSONEncoder, exclude_readonly=True))
        self.assertNotIn('webJobsEnabled', body2,
                         "webJobsEnabled must not be at resource root; ARM ignores root-level props")
        self.assertIn('properties', body2)
        self.assertIn('webJobsEnabled', body2['properties'])
        self.assertIs(body2['properties']['webJobsEnabled'], False)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    def test_list_publish_profiles_on_slots(self, site_op_mock):
        site_op_mock.return_value = [b'<publishData><publishProfile publishUrl="ftp://123"/><publishProfile publishUrl="ftp://1234"/></publishData>']
        # action
        result = list_publish_profiles(mock.MagicMock(), 'myRG', 'myweb', 'slot1')
        # assert
        site_op_mock.assert_called_with(mock.ANY, 'myRG', 'myweb', 'list_publishing_profile_xml_with_secrets', 'slot1',
                                        {'format': 'WebDeploy'})
        self.assertTrue(result[0]['publishUrl'].startswith('ftp://123'))

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_streaming_log', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.open_page_in_browser', autospec=True)
    def test_browse_with_trace(self, webbrowser_mock, log_mock, site_op_mock):
        cmd_mock = _get_test_cmd()
        Site, HostNameSslState, SslState = cmd_mock.get_models('Site', 'HostNameSslState', 'SslState')
        site = Site(location='westus', name='antarctica')
        site.default_host_name = 'haha.com'
        site.enabled_host_names = [site.default_host_name]
        site.host_name_ssl_states = [HostNameSslState(name='does not matter',
                                                      ssl_state=SslState.ip_based_enabled)]

        site_op_mock.return_value = site
        # action
        view_in_browser(mock.MagicMock(), 'myRG', 'myweb', logs=True)
        # assert
        webbrowser_mock.assert_called_with('https://haha.com')
        log_mock.assert_called_with(mock.ANY, 'myRG', 'myweb', None, None)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._rename_server_farm_props', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._fill_ftp_publishing_url', autospec=True)
    def test_show_webapp(self, file_ftp_mock, rename_mock, is_centauri_functionapp_mock, site_op_mock):
        faked_web = mock.MagicMock()
        site_op_mock.return_value = faked_web
        is_centauri_functionapp_mock.return_value = False
        # action
        result = show_app(mock.MagicMock(), 'myRG', 'myweb', slot=None)
        # assert (we invoke the site op)
        self.assertEqual(faked_web, result)
        self.assertTrue(rename_mock.called)
        self.assertTrue(file_ftp_mock.called)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    def test_sync_repository_skip_bad_error(self, site_op_mock):
        resp = FakedResponse(200)  # because of bad spec, sdk throws on 200.
        setattr(resp, 'reason', 'bad error')
        site_op_mock.side_effect = HttpResponseError(response=resp)
        # action
        sync_site_repo(mock.MagicMock(), 'myRG', 'myweb')
        # assert
        pass  # if we are here, it means CLI has captured the bogus exception

    def test_match_host_names_from_cert(self):
        result = _match_host_names_from_cert(['*.mysite.com'], ['admin.mysite.com', 'log.mysite.com', 'mysite.com'])
        self.assertEqual(set(['admin.mysite.com', 'log.mysite.com']), result)

        result = _match_host_names_from_cert(['*.mysite.com', 'mysite.com'], ['admin.mysite.com', 'log.mysite.com', 'mysite.com'])
        self.assertEqual(set(['admin.mysite.com', 'log.mysite.com', 'mysite.com']), result)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers', return_value={"auth": "1245!"})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.ping_site', autospec=True)
    @mock.patch('threading.Thread', autospec=True)
    def test_log_stream_supply_cli_ctx(self, threading_mock, ping_site_mock, get_scm_url_mock, get_scm_site_headers_mock):

        # test exception to exit the streaming loop
        class ErrorToExitInfiniteLoop(Exception):
            pass

        threading_mock.side_effect = ErrorToExitInfiniteLoop('Expected error to exit early')
        get_scm_url_mock.return_value = 'http://great_url'
        ping_site_mock.return_value = None
        cmd_mock = mock.MagicMock()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock
        rg_name = "rg"
        app_name = "web1"

        try:
            # action
            get_streaming_log(cmd_mock, rg_name, app_name)
            self.fail('test exception was not thrown')
        except ErrorToExitInfiniteLoop:
            # assert
            get_scm_site_headers_mock.assert_called_with(cli_ctx_mock, app_name, rg_name, None)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_url', autospec=True)
    def test_log_stream_ping_site_failed(self, get_site_url_mock):
        import urllib3
        get_site_url_mock.return_value = 'http://unreachable-url'
        cmd_mock = mock.MagicMock()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock
        rg_name = "rg"
        app_name = "web1"

        try:
            # action
            get_streaming_log(cmd_mock, rg_name, app_name)
            self.fail('Exception not thrown even when site ping should fail')
        except urllib3.exceptions.MaxRetryError:
            # assert
            get_site_url_mock.assert_called_with(cmd_mock, rg_name, app_name, None)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    def test_restore_deleted_webapp(self, site_op_mock):
        cmd_mock = mock.MagicMock()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock
        DeletedAppRestoreRequest = cmd_mock.get_models('DeletedAppRestoreRequest')
        request = DeletedAppRestoreRequest(deleted_site_id='12345', recover_configuration=False)

        # action
        restore_deleted_webapp(cmd_mock, '12345', 'rg', 'web1', None, True)

        # assert
        site_op_mock.assert_called_with(cli_ctx_mock, 'rg', 'web1', 'begin_restore_from_deleted_app', None, request)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    def test_list_webapp_snapshots(self, site_op_mock):
        cmd_mock = mock.MagicMock()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        # action
        list_snapshots(cmd_mock, 'rg', 'web1', None)

        # assert
        site_op_mock.assert_called_with(cli_ctx_mock, 'rg', 'web1', 'list_snapshots', None)

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    def test_restore_snapshot(self, generic_site_op_mock, client_factory_mock):
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cli_ctx_mock.data = {'subscription_id': 'sub1'}
        cmd_mock.cli_ctx = cli_ctx_mock

        client = mock.MagicMock()
        client.web_apps.restore_snapshot_slot = mock.MagicMock()
        client.web_apps.restore_snapshot = mock.MagicMock()

        Site = cmd_mock.get_models('Site')
        site = Site(name='src_web', location='location')
        site.slot_name = 'src_slot'
        site.resouce_group = 'src_rg'
        site.id = '/subscriptions/sub1/resourceGroups/src_rg/providers/Microsoft.Web/sites/src_web/slots/src_slot'

        generic_site_op_mock.return_value = site

        client_factory_mock.return_value = client
        


        SnapshotRecoverySource, SnapshotRestoreRequest = \
            cmd_mock.get_models('SnapshotRecoverySource', 'SnapshotRestoreRequest')
        source = SnapshotRecoverySource(id='/subscriptions/sub1/resourceGroups/src_rg/providers/Microsoft.Web/sites/src_web/slots/src_slot', location='location')
        request = SnapshotRestoreRequest(overwrite=False, snapshot_time='2018-12-07T02:01:31.4708832Z',
                                         recovery_source=source, recover_configuration=False)
        overwrite_request = SnapshotRestoreRequest(overwrite=True, snapshot_time='2018-12-07T02:01:31.4708832Z', recover_configuration=True)

        # action
        restore_snapshot(cmd_mock, 'rg', 'web1', '2018-12-07T02:01:31.4708832Z', slot='slot1', restore_content_only=True,
                         source_resource_group='src_rg', source_name='src_web', source_slot='src_slot')
        restore_snapshot(cmd_mock, 'rg', 'web1', '2018-12-07T02:01:31.4708832Z', restore_content_only=False)

        # assert
        client.web_apps.begin_restore_snapshot_slot.assert_called_with('rg', 'web1', 'slot1', request)
        client.web_apps.begin_restore_snapshot.assert_called_with('rg', 'web1', overwrite_request)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers', return_value={"auth": "1245!"})
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._get_log', autospec=True)
    def test_download_log_supply_cli_ctx(self, get_log_mock, get_scm_url_mock, site_op_mock, *args):
        def test_result():
            res = mock.MagicMock()
            res.publishing_user_name, res.publishing_password = 'great_user', 'secret_password'
            return res
        test_scm_url = 'http://great_url'
        get_scm_url_mock.return_value = test_scm_url
        publish_cred_mock = mock.MagicMock()
        publish_cred_mock.result = test_result
        site_op_mock.return_value = publish_cred_mock
        cmd_mock = mock.MagicMock()
        cli_ctx_mock = mock.MagicMock()
        cmd_mock.cli_ctx = cli_ctx_mock

        # action
        download_historical_logs(cmd_mock, 'rg', 'web1')

        # assert
        get_log_mock.assert_called_with(test_scm_url + '/dump', {"auth": "1245!"}, None)

    def test_valid_linux_create_options(self):
        some_runtime = 'TOMCAT|8.5-jre8'
        test_docker_image = 'lukasz/great-image:123'
        test_multi_container_config = 'some_config.yaml'
        test_multi_container_type = 'COMPOSE'

        self.assertTrue(validate_container_app_create_options(some_runtime, None, None, None))
        self.assertTrue(validate_container_app_create_options(None, test_docker_image, None, None))
        self.assertTrue(validate_container_app_create_options(None, None, test_multi_container_config, test_multi_container_type))
        self.assertFalse(validate_container_app_create_options(some_runtime, None, test_multi_container_config, test_multi_container_type))
        self.assertFalse(validate_container_app_create_options(some_runtime, None, test_multi_container_config, None))
        self.assertFalse(validate_container_app_create_options(some_runtime, test_docker_image, test_multi_container_config, None))
        self.assertFalse(validate_container_app_create_options(None, None, test_multi_container_config, None))
        self.assertFalse(validate_container_app_create_options(None, None, None, None))

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_linux_webapp_create_no_runtime_raises_error(self, get_site_avail_mock,
                                                         stack_helper_mock, web_client_mock):
        cmd_mock = _get_test_cmd()
        SiteConfig, SkuDescription, NameValuePair = cmd_mock.get_models(
            'SiteConfig', 'SkuDescription', 'NameValuePair')
        cmd_mock.get_models = mock.MagicMock(return_value=(SiteConfig, SkuDescription, NameValuePair))

        # Mock a Linux plan (reserved=True)
        plan_info = mock.MagicMock()
        plan_info.reserved = True
        plan_info.location = 'eastus'
        plan_info.id = '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Web/serverfarms/plan'
        plan_info.sku = SkuDescription(name='F1')
        web_client_mock.return_value.app_service_plans.get.return_value = plan_info

        # Mock site availability (new app name)
        name_validation = mock.MagicMock()
        name_validation.name_available = True
        get_site_avail_mock.return_value = name_validation

        with self.assertRaises(ArgumentUsageError) as context:
            create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan')

        self.assertIn('Creating a Linux webapp requires one of the following', str(context.exception))
        self.assertIn('--runtime', str(context.exception))
        self.assertIn('--os-type linux', str(context.exception))

    @staticmethod
    def _configure_webapp_create_failure(get_site_avail_mock, stack_helper_mock, web_client_mock,
                                         is_linux, error):
        cmd_mock = _get_test_cmd()
        SiteConfig, SkuDescription, NameValuePair = cmd_mock.get_models(
            'SiteConfig', 'SkuDescription', 'NameValuePair')
        cmd_mock.get_models = mock.MagicMock(return_value=(SiteConfig, SkuDescription, NameValuePair))

        plan_info = mock.MagicMock()
        plan_info.name = 'test-plan'
        plan_info.reserved = is_linux
        plan_info.is_xenon = False
        plan_info.location = 'westus2'
        plan_info.id = '/subscriptions/sub/resourceGroups/test-rg/providers/Microsoft.Web/serverfarms/test-plan'
        plan_info.sku = SkuDescription(name='B1')
        web_client_mock.return_value.app_service_plans.get.return_value = plan_info
        web_client_mock.return_value.web_apps.begin_create_or_update.side_effect = error

        name_validation = mock.MagicMock()
        name_validation.name_available = True
        get_site_avail_mock.return_value = name_validation
        stack_helper_mock.return_value.get_default_version.return_value = '20.0'
        return cmd_mock

    def test_create_python_codeless_attach_warning_only_for_linux_python_and_not_webapp_up(self):
        for is_linux, runtime, using_webapp_up, warns in (
                (True, 'PYTHON|3.13', False, True),
                (True, 'PYTHON|3.13', True, False),
                (True, 'NODE|22-lts', False, False),
                (False, 'PYTHON|3.13', False, False)):
            with self.subTest(runtime=runtime, is_linux=is_linux, using_webapp_up=using_webapp_up), \
                    mock.patch.multiple(
                        'azure.cli.command_modules.appservice.custom',
                        get_site_availability=mock.DEFAULT, _StackRuntimeHelper=mock.DEFAULT,
                        web_client_factory=mock.DEFAULT, LongRunningOperation=mock.DEFAULT,
                        _set_remote_or_local_git=mock.DEFAULT, _fill_ftp_publishing_url=mock.DEFAULT,
                        _update_webapp_current_stack_property_if_needed=mock.DEFAULT, logger=mock.DEFAULT
                    ) as operations:
                cmd = self._configure_webapp_create_failure(
                    operations['get_site_availability'], operations['_StackRuntimeHelper'],
                    operations['web_client_factory'], is_linux, None)

                def set_runtime(cmd, stack, site_config):
                    if is_linux:
                        site_config.linux_fx_version = runtime
                    else:
                        site_config.windows_fx_version = runtime

                operations['_StackRuntimeHelper'].return_value.get_site_config_setter.return_value = set_runtime
                create_webapp(cmd, 'rg', 'app', 'plan', runtime=runtime, using_webapp_up=using_webapp_up)
                warnings = operations['logger'].warning.call_args_list
                deprecation_warnings = [call for call in warnings if 'Python codeless attach' in call.args[0]]
                self.assertEqual(len(deprecation_warnings), int(warns))
                if warns:
                    self.assertEqual(warnings[0], deprecation_warnings[0])

    def test_python_codeless_attach_warning_has_inline_link_or_plain_url(self):
        label = 'Microsoft OpenTelemetry Distro'
        url = 'https://learn.microsoft.com/en-us/azure/azure-monitor/app/opentelemetry-enable?tabs=python'
        for color, is_tty, modern, linked in (
                (True, True, True, True),
                (True, False, True, False),
                (True, True, False, False),
                (False, True, True, False)):
            with self.subTest(color=color, is_tty=is_tty, modern=modern), \
                    mock.patch('sys.stderr') as stderr, \
                    mock.patch('azure.cli.command_modules.appservice.custom.is_modern_terminal', return_value=modern), \
                    self.assertLogs('cli.azure.cli.command_modules.appservice.custom', level='WARNING') as logs:
                cmd = _get_test_cmd()
                cmd.cli_ctx.enable_color = color
                stderr.isatty.return_value = is_tty
                _log_python_codeless_attach_deprecation(cmd)

            message = logs.records[0].getMessage()
            deprecation_color = '\x1b[33m' if color and is_tty else ''
            if linked:
                deprecation_color = '\x1b[38;2;183;142;0m'
            self.assertTrue(message.startswith(
                f'{deprecation_color}Python codeless attach for Application Insights will be deprecated '
                'starting February 2027. Use the '))
            self.assertTrue(message.endswith('\n'))
            self.assertIn(' instead to keep collecting telemetry.', message)
            if linked:
                _, link = message.split(f'\x1b]8;;{url}\x1b\\', 1)
                link_text, trailing_text = link.split('\x1b]8;;\x1b\\', 1)
                self.assertIn(label, link_text)
                self.assertTrue(trailing_text.startswith(f'{deprecation_color} instead'))
                self.assertNotIn('Migration guide:', message)
            else:
                self.assertNotIn('\x1b]8;;', message)
                if not deprecation_color:
                    self.assertNotIn('\x1b', message)
                self.assertIn(f'Use the {label} instead', message)
                self.assertIn(f'\nMigration guide: {url}', message)

    def test_deploy_python_codeless_attach_warning_for_python_webapps(self):
        for kind, runtime, warns in (('app,linux', 'python|3.13', True), ('app,linux', 'NODE|22-lts', False),
                                     ('app,linux,container', 'DOCKER|python:3.13', False),
                                     ('app,linux', None, False), ('functionapp,linux', 'Python|3.12', False)):
            with self.subTest(kind=kind, runtime=runtime), mock.patch.multiple(
                    'azure.cli.command_modules.appservice.custom', _generic_site_operation=mock.DEFAULT,
                    _perform_onedeploy_internal=mock.DEFAULT, logger=mock.DEFAULT) as operations:
                cmd = _get_test_cmd()
                operations['_generic_site_operation'].return_value = Site(
                    location='westus', kind=kind, site_config=SiteConfig(linux_fx_version=runtime))

                result = perform_onedeploy_webapp(cmd, 'rg', 'app', slot='staging')

                operations['_generic_site_operation'].assert_called_once_with(cmd.cli_ctx, 'rg', 'app', 'get', 'staging')
                self.assertIs(result, operations['_perform_onedeploy_internal'].return_value)
                warning_count = sum('Python codeless attach' in call.args[0]
                                    for call in operations['logger'].warning.call_args_list)
                self.assertEqual(warning_count, int(warns))

    def test_appsettings_python_codeless_attach_warning_for_python_webapps(self):
        for command, kind, slot_runtime, site_read_fails, warns in (
                ('webapp config appsettings set', 'app,linux', 'PYTHON|3.13', False, True),
                ('webapp config appsettings set', 'app,linux', 'NODE|22-lts', False, False),
                ('webapp config appsettings set', 'functionapp,linux', 'Python|3.12', False, False),
                ('webapp config appsettings set', 'app,linux', 'PYTHON|3.13', True, False),
                ('functionapp config appsettings set', 'app,linux', 'PYTHON|3.13', False, False)):
            with self.subTest(command=command, kind=kind, slot_runtime=slot_runtime,
                              site_read_fails=site_read_fails), mock.patch.multiple(
                    'azure.cli.command_modules.appservice.custom', _generic_site_operation=mock.DEFAULT,
                    _generic_settings_operation=mock.DEFAULT, is_centauri_functionapp=mock.DEFAULT,
                    web_client_factory=mock.DEFAULT, logger=mock.DEFAULT) as operations:
                cmd = _get_test_cmd()
                cmd.name = command
                settings = types.SimpleNamespace(properties={})
                sites = {slot: Site(location='westus', kind=kind, site_config=SiteConfig(linux_fx_version=runtime))
                         for slot, runtime in ((None, 'NODE|22-lts'), ('staging', slot_runtime))}

                def site_operation(cli_ctx, resource_group_name, name, operation_name, slot=None):
                    if operation_name == 'list_application_settings':
                        return settings
                    if site_read_fails:
                        raise HttpResponseError('Site read not authorized')
                    return sites[slot]

                operations['_generic_site_operation'].side_effect = site_operation
                operations['_generic_settings_operation'].return_value = settings
                operations['is_centauri_functionapp'].return_value = False

                result = update_app_settings(cmd, 'rg', 'app', settings=['KEY=value'], slot='staging')

                self.assertEqual(result, [{'name': 'KEY', 'value': None, 'slotSetting': False}])
                operations['_generic_settings_operation'].assert_called_once()
                expected_calls = [mock.call(cmd.cli_ctx, 'rg', 'app', 'list_application_settings', 'staging')]
                if command.startswith('webapp '):
                    expected_calls.append(mock.call(cmd.cli_ctx, 'rg', 'app', 'get', 'staging'))
                self.assertEqual(operations['_generic_site_operation'].call_args_list, expected_calls)
                warning_count = sum('Python codeless attach' in call.args[0]
                                    for call in operations['logger'].warning.call_args_list)
                self.assertEqual(warning_count, int(warns))

    def test_python_codeless_attach_warning_failure_does_not_block_commands(self):
        python_webapp = Site(location='westus', kind='app,linux', site_config=SiteConfig(linux_fx_version='PYTHON|3.13'))
        for command in ('create', 'deploy', 'appsettings set'):
            with self.subTest(command=command), mock.patch.multiple(
                    'azure.cli.command_modules.appservice.custom', get_site_availability=mock.DEFAULT,
                    _StackRuntimeHelper=mock.DEFAULT, web_client_factory=mock.DEFAULT,
                    LongRunningOperation=mock.DEFAULT, _set_remote_or_local_git=mock.DEFAULT,
                    _fill_ftp_publishing_url=mock.DEFAULT, _update_webapp_current_stack_property_if_needed=mock.DEFAULT,
                    _generic_site_operation=mock.DEFAULT, _generic_settings_operation=mock.DEFAULT,
                    is_centauri_functionapp=mock.DEFAULT, _perform_onedeploy_internal=mock.DEFAULT,
                    _log_python_codeless_attach_deprecation=mock.DEFAULT, logger=mock.DEFAULT) as operations:
                operations['_log_python_codeless_attach_deprecation'].side_effect = RuntimeError('Terminal failure')
                if command == 'create':
                    cmd = self._configure_webapp_create_failure(
                        operations['get_site_availability'], operations['_StackRuntimeHelper'],
                        operations['web_client_factory'], True, None)

                    def set_runtime(cmd, stack, site_config):
                        site_config.linux_fx_version = 'PYTHON|3.13'

                    operations['_StackRuntimeHelper'].return_value.get_site_config_setter.return_value = set_runtime
                    result = create_webapp(cmd, 'rg', 'app', 'plan', runtime='PYTHON|3.13')
                    operations['web_client_factory'].return_value.web_apps.begin_create_or_update.assert_called_once()
                    self.assertIs(result, operations['LongRunningOperation'].return_value.return_value)
                elif command == 'deploy':
                    cmd = _get_test_cmd()
                    operations['_generic_site_operation'].return_value = python_webapp
                    result = perform_onedeploy_webapp(cmd, 'rg', 'app')
                    self.assertIs(result, operations['_perform_onedeploy_internal'].return_value)
                else:
                    cmd = _get_test_cmd()
                    cmd.name = 'webapp config appsettings set'
                    settings = types.SimpleNamespace(properties={})
                    operations['_generic_site_operation'].side_effect = [settings, RuntimeError('Unexpected')]
                    operations['_generic_settings_operation'].return_value = settings
                    operations['is_centauri_functionapp'].return_value = False
                    result = update_app_settings(cmd, 'rg', 'app', settings=['KEY=value'])
                    self.assertEqual(result, [{'name': 'KEY', 'value': None, 'slotSetting': False}])

                if command != 'appsettings set':
                    operations['_log_python_codeless_attach_deprecation'].assert_called_once_with(cmd)
                operations['logger'].debug.assert_any_call(
                    'Could not show the Python codeless attach deprecation warning: %s', 'RuntimeError')

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_webapp_create_logs_setting_names_without_values(self, get_site_avail_mock,
                                                             stack_helper_mock, web_client_mock):
        settings = {
            'APPLICATION_SECRET': 'FAKE_SENTINEL_app_7f83',
            'DOCKER_REGISTRY_SERVER_PASSWORD': 'FAKE_SENTINEL_registry_9b24',
        }
        for level in ('INFO', 'DEBUG'):
            for error in (None, RuntimeError('Create failed')):
                with self.subTest(level=level, error=error), mock.patch.multiple(
                        'azure.cli.command_modules.appservice.custom',
                        get_app_details=mock.DEFAULT, _generic_site_operation=mock.DEFAULT,
                        LongRunningOperation=mock.DEFAULT, _set_remote_or_local_git=mock.DEFAULT,
                        _fill_ftp_publishing_url=mock.DEFAULT) as operations:
                    cmd_mock = self._configure_webapp_create_failure(
                        get_site_avail_mock, stack_helper_mock, web_client_mock, False, error)
                    get_site_avail_mock.return_value.name_available = False
                    operations['get_app_details'].return_value.resource_group = 'test-rg'
                    operations['_generic_site_operation'].return_value.properties = settings

                    with self.assertLogs('cli.azure.cli.command_modules.appservice.custom', level=level) as logs:
                        if error is None:
                            result = create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan')
                            self.assertIs(result, operations['LongRunningOperation'].return_value.return_value)
                        else:
                            with self.assertRaises(RuntimeError) as context:
                                create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan')
                            self.assertIs(context.exception, error)

                    output = '\n'.join(logs.output)
                    for name, value in settings.items():
                        self.assertNotIn(value, output)
                        self.assertIn('Will set appsetting {}'.format(name), output)
                    operations['_generic_site_operation'].assert_called_once_with(
                        cmd_mock.cli_ctx, 'test-rg', 'test-app', 'list_application_settings')
                    request = web_client_mock.return_value.web_apps.begin_create_or_update.call_args.args[2]
                    self.assertEqual(
                        {setting.name: setting.value for setting in request.site_config.app_settings},
                        settings)

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_linux_webapp_create_enriches_control_plane_failure(self, get_site_avail_mock,
                                                                stack_helper_mock, web_client_mock):
        error = RuntimeError('Status Code: 400 Linux workers are unavailable due to capacity')
        cmd_mock = self._configure_webapp_create_failure(
            get_site_avail_mock, stack_helper_mock, web_client_mock, True, error)

        with self.assertRaises(EnrichedDeploymentError) as context:
            create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan',
                          container_image_name='nginx:latest', enriched_errors=True)

        self.assertIn('WEB APP CREATION FAILED', str(context.exception))
        self.assertIn('LinuxWorkersUnavailable', str(context.exception))
        self.assertIn('Runtime     : DOCKER|nginx:latest', str(context.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_linux_webapp_create_enriches_invalid_runtime(self, get_site_avail_mock,
                                                          stack_helper_mock, web_client_mock):
        cmd_mock = self._configure_webapp_create_failure(
            get_site_avail_mock, stack_helper_mock, web_client_mock, True, None)
        stack_helper_mock.remove_delimiters.return_value = 'PYTHON|99.99'
        stack_helper_mock.return_value.resolve.return_value = None

        with self.assertRaises(EnrichedDeploymentError) as context:
            create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan',
                          runtime='PYTHON:99.99', enriched_errors=True)

        self.assertIn('InvalidLinuxRuntime', str(context.exception))
        self.assertIn('Runtime     : PYTHON|99.99', str(context.exception))
        self.assertIn("az webapp list-runtimes --os-type linux --runtime python", str(context.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_linux_webapp_create_preserves_invalid_runtime_when_enrichment_disabled(
            self, get_site_avail_mock, stack_helper_mock, web_client_mock):
        cmd_mock = self._configure_webapp_create_failure(
            get_site_avail_mock, stack_helper_mock, web_client_mock, True, None)
        stack_helper_mock.remove_delimiters.return_value = 'PYTHON|99.99'
        stack_helper_mock.return_value.resolve.return_value = None

        with self.assertRaises(ValidationError) as context:
            create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan',
                          runtime='PYTHON:99.99', enriched_errors=False)

        self.assertIn("Linux Runtime 'PYTHON:99.99' is not supported", str(context.exception))
        self.assertIn("Run 'az webapp list-runtimes --os-type linux --runtime python'",
                      str(context.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_windows_webapp_create_rejection_preserves_existing_guidance(
            self, get_site_avail_mock, stack_helper_mock, web_client_mock):
        cmd_mock = self._configure_webapp_create_failure(
            get_site_avail_mock, stack_helper_mock, web_client_mock, False, None)
        stack_helper_mock.remove_delimiters.return_value = 'DOTNETCORE|99.99'
        stack_helper_mock.return_value.resolve.return_value = None

        with self.assertRaises(ValidationError) as context:
            create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan', runtime='DOTNETCORE:99.99')

        self.assertEqual(str(context.exception),
                         "Windows runtime 'DOTNETCORE|99.99' is not supported."
                         "Run 'az webapp list-runtimes --os-type windows' to cross check")
        web_client_mock.return_value.web_apps.begin_create_or_update.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_linux_webapp_create_preserves_failure_when_enrichment_disabled(self, get_site_avail_mock,
                                                                            stack_helper_mock, web_client_mock):
        error = RuntimeError('Status Code: 400 Linux workers are unavailable due to capacity')
        cmd_mock = self._configure_webapp_create_failure(
            get_site_avail_mock, stack_helper_mock, web_client_mock, True, error)

        with self.assertRaises(RuntimeError) as context:
            create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan',
                          container_image_name='nginx:latest', enriched_errors=False)

        self.assertIs(context.exception, error)

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.get_site_availability', autospec=True)
    def test_windows_webapp_create_preserves_failure_when_enrichment_enabled(self, get_site_avail_mock,
                                                                             stack_helper_mock, web_client_mock):
        error = RuntimeError('Status Code: 400 bad request')
        cmd_mock = self._configure_webapp_create_failure(
            get_site_avail_mock, stack_helper_mock, web_client_mock, False, error)

        with self.assertRaises(RuntimeError) as context:
            create_webapp(cmd_mock, 'test-rg', 'test-app', 'test-plan', enriched_errors=True)

        self.assertIs(context.exception, error)

    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._verify_hostname_binding', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory', autospec=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation', autospec=True)
    def test_create_managed_ssl_cert(self, generic_site_op_mock, client_factory_mock, verify_binding_mock, is_flex_mock):
        webapp_name = 'someWebAppName'
        rg_name = 'someRgName'
        farm_id = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg1/providers/Microsoft.Web/serverfarms/farm1'
        host_name = 'www.contoso.com'

        client = mock.MagicMock()
        client_factory_mock.return_value = client
        cmd_mock = _get_test_cmd()
        cli_ctx_mock = mock.MagicMock()
        cli_ctx_mock.data = {'subscription_id': 'sub1'}
        cmd_mock.cli_ctx = cli_ctx_mock
        Site, Certificate = cmd_mock.get_models('Site', 'Certificate')
        site = Site(name=webapp_name, location='westeurope')
        site.server_farm_id = farm_id
        generic_site_op_mock.return_value = site
        is_flex_mock.return_value = False

        verify_binding_mock.return_value = False
        with self.assertRaises(CLIError):
            create_managed_ssl_cert(cmd_mock, rg_name, webapp_name, host_name, None)

        verify_binding_mock.return_value = True
        create_managed_ssl_cert(cmd_mock, rg_name, webapp_name, host_name, None)

        cert_def = Certificate(location='westeurope', canonical_name=host_name,
                               server_farm_id=farm_id, password='')
        client.certificates.create_or_update.assert_called_once_with(name=host_name, resource_group_name=rg_name,
                                                                     certificate_envelope=cert_def)


    def test_update_app_settings_error_handling_no_parameters(self):
        """Test that MutuallyExclusiveArgumentError is raised when neither settings nor slot_settings are provided."""
        cmd_mock = _get_test_cmd()
        
        # Test missing both parameters - should fail early without calling any services
        with self.assertRaisesRegex(MutuallyExclusiveArgumentError, 
                                   "Please provide either --settings or --slot-settings parameter"):
            update_app_settings(cmd_mock, 'test-rg', 'test-app')

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom.shell_safe_json_parse')
    def test_update_app_settings_error_handling_invalid_format(self, mock_json_parse, mock_site_op):
        """Test that InvalidArgumentValueError is raised for invalid setting formats."""
        cmd_mock = _get_test_cmd()
        
        # Setup minimal mocks needed to reach the error handling code
        mock_app_settings = mock.MagicMock()
        mock_app_settings.properties = {}
        mock_site_op.return_value = mock_app_settings
        
        # Mock shell_safe_json_parse to raise InvalidArgumentValueError (simulating invalid JSON)
        mock_json_parse.side_effect = InvalidArgumentValueError("Invalid JSON format")
        
        # Test invalid format that can't be parsed as JSON or key=value
        invalid_setting = "invalid_format_no_equals_no_json"
        expected_message = r"Invalid setting format.*Expected 'key=value' format or valid JSON"
        
        with self.assertRaisesRegex(InvalidArgumentValueError, expected_message):
            update_app_settings(cmd_mock, 'test-rg', 'test-app', settings=[invalid_setting])

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom.shell_safe_json_parse')
    def test_update_app_settings_error_handling_invalid_format_no_equals(self, mock_json_parse, mock_site_op):
        """Test ValueError path when shell_safe_json_parse raises InvalidArgumentValueError and string contains no '='."""
        cmd_mock = _get_test_cmd()
        
        # Setup minimal mocks needed to reach the error handling code
        mock_app_settings = mock.MagicMock()
        mock_app_settings.properties = {}
        mock_site_op.return_value = mock_app_settings
        
        # Mock shell_safe_json_parse to raise InvalidArgumentValueError
        mock_json_parse.side_effect = InvalidArgumentValueError("Invalid JSON format")
        
        # Test invalid format with no equals sign - this should trigger ValueError in split('=', 1)
        invalid_setting_no_equals = "invalidformatthatcontainsnoequalsign"
        expected_message = r"Invalid setting format.*Expected 'key=value' format or valid JSON"
        
        with self.assertRaisesRegex(InvalidArgumentValueError, expected_message):
            update_app_settings(cmd_mock, 'test-rg', 'test-app', settings=[invalid_setting_no_equals])

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp')
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_settings_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom._build_app_settings_output')
    def test_update_app_settings_success_key_value_format(self, mock_build, mock_settings_op, mock_centauri, 
                                                         mock_client_factory, mock_site_op):
        """Test successful processing of key=value format settings."""
        cmd_mock = _get_test_cmd()
        
        # Setup mocks
        mock_app_settings = mock.MagicMock()
        mock_app_settings.properties = {}
        mock_site_op.return_value = mock_app_settings
        
        mock_client = mock.MagicMock()
        mock_client_factory.return_value = mock_client
        mock_centauri.return_value = False
        mock_settings_op.return_value = mock_app_settings
        mock_build.return_value = {"KEY1": "value1", "KEY2": "value2"}
        
        # Test valid key=value format
        result = update_app_settings(cmd_mock, 'test-rg', 'test-app', 
                                   settings=['KEY1=value1', 'KEY2=value2'])
        
        # Verify the function completed successfully
        self.assertEqual(result["KEY1"], "value1")
        self.assertEqual(result["KEY2"], "value2")
        mock_build.assert_called_once()

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_update_application_settings_polling_error_handling(self, mock_send_request):
        """Test that AzureResponseError is raised in polling function when appropriate."""
        cmd_mock = _get_test_cmd()
        
        # Mock an exception that doesn't have the expected structure
        class MockException(Exception):
            def __init__(self):
                self.response = mock.MagicMock()
                self.response.status_code = 400  # Not 202
                self.response.headers = {}
        
        # Mock _generic_settings_operation to raise the exception
        with mock.patch('azure.cli.command_modules.appservice.custom._generic_settings_operation') as mock_settings_op, \
             self.assertRaisesRegex(AzureResponseError, "Failed to update application settings"):
            mock_settings_op.side_effect = MockException()
            update_application_settings_polling(cmd_mock, 'test-rg', 'test-app', 
                                               mock.MagicMock(), None, mock.MagicMock())

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom.is_centauri_functionapp')
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_settings_operation')
    @mock.patch('azure.cli.command_modules.appservice.custom._build_app_settings_output')
    def test_update_app_settings_success_with_slot_settings(self, mock_build, mock_settings_op, mock_centauri,
                                                           mock_client_factory, mock_site_op):
        """Test successful processing with slot settings."""
        cmd_mock = _get_test_cmd()
        
        # Setup mocks
        mock_app_settings = mock.MagicMock()
        mock_app_settings.properties = {}
        mock_site_op.return_value = mock_app_settings
        
        mock_client = mock.MagicMock()
        mock_slot_config = mock.MagicMock()
        mock_slot_config.app_setting_names = []
        mock_client.web_apps.list_slot_configuration_names.return_value = mock_slot_config
        mock_client_factory.return_value = mock_client
        mock_centauri.return_value = False
        mock_settings_op.return_value = mock_app_settings
        mock_build.return_value = {"SLOT_KEY": "slot_value"}
        
        # Test with slot settings
        result = update_app_settings(cmd_mock, 'test-rg', 'test-app', 
                                   settings=['REGULAR_KEY=regular_value'],
                                   slot_settings=['SLOT_KEY=slot_value'])
        
        # Verify slot configuration was updated
        mock_client.web_apps.list_slot_configuration_names.assert_called_once()
        mock_client.web_apps.update_slot_configuration_names.assert_called_once()
        mock_build.assert_called_once()


class TestUpdateWebapp(unittest.TestCase):

    def _create_site_instance(self, cmd):
        Site = cmd.get_models('Site')
        SiteConfig = cmd.get_models('SiteConfig')
        site_config = SiteConfig(number_of_workers=1)
        instance = Site(location='eastus', site_config=site_config)
        instance.kind = 'app,linux'
        return instance

    def test_update_webapp_platform_release_channel_extended(self):
        cmd_mock = _get_test_cmd()
        instance = self._create_site_instance(cmd_mock)

        result = update_webapp(cmd_mock, instance, platform_release_channel='Extended')

        self.assertEqual(result.properties["platformReleaseChannel"], "Extended")

    def test_update_webapp_platform_release_channel_standard(self):
        cmd_mock = _get_test_cmd()
        instance = self._create_site_instance(cmd_mock)

        result = update_webapp(cmd_mock, instance, platform_release_channel='Standard')

        self.assertEqual(result.properties["platformReleaseChannel"], "Standard")

    def test_update_webapp_platform_release_channel_latest(self):
        cmd_mock = _get_test_cmd()
        instance = self._create_site_instance(cmd_mock)

        result = update_webapp(cmd_mock, instance, platform_release_channel='Latest')

        self.assertEqual(result.properties["platformReleaseChannel"], "Latest")


class TestStartupLogsMocked(unittest.TestCase):
    """Tests for az webapp log startup list/show commands."""

    def setUp(self):
        # Default: pretend the app is Linux so existing tests exercise the happy path.
        # Individual tests can re-patch these when they need different behavior.
        is_linux_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.is_linux_webapp',
            return_value=True)
        client_factory_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.web_client_factory')
        is_linux_patch.start()
        client_factory_patch.start()
        self.addCleanup(is_linux_patch.stop)
        self.addCleanup(client_factory_patch.stop)

    def _make_response(self, status_code=200, json_data=None, text='', headers=None, reason=''):
        resp = mock.MagicMock()
        resp.status_code = status_code
        resp.reason = reason
        resp.text = text
        resp.headers = headers or {}
        resp.json.return_value = json_data
        return resp

    # ---- list_startup_logs ----

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_list_startup_logs_success(self, requests_get_mock, _scm_url_mock, _headers_mock):
        files = [
            {'Filename': '2026_04_13_lw0sdlwk000002_success.log', 'Href': '/api/startuplogs/...'},
            {'Filename': '2026_04_13_lw0sdlwk000003_failure.log', 'Href': '/api/startuplogs/...'},
        ]
        requests_get_mock.return_value = self._make_response(200, json_data={'files': files})

        result = list_startup_logs(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result, files)
        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/startuplogs',
            headers={'Authorization': 'Bearer token'},
            params={}
        )

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_list_startup_logs_with_filters(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(200, json_data={'files': []})

        list_startup_logs(_get_test_cmd(), 'myRG', 'myApp', outcome='failure', instance='lw0sdlwk000002')

        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/startuplogs',
            headers={'Authorization': 'Bearer token'},
            params={'type': 'failure', 'instance': 'lw0sdlwk000002'}
        )

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_list_startup_logs_404_graceful(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(404)

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            result = list_startup_logs(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result, [])
        logger_mock.warning.assert_called_once()
        self.assertIn('platform version', logger_mock.warning.call_args[0][0])

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_list_startup_logs_500_raises(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(500, reason='Internal Server Error')

        with self.assertRaises(CLIError) as cm:
            list_startup_logs(_get_test_cmd(), 'myRG', 'myApp')
        self.assertIn('500', str(cm.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_list_startup_logs_with_slot(self, requests_get_mock, scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(200, json_data={'files': []})

        list_startup_logs(_get_test_cmd(), 'myRG', 'myApp', slot='staging')

        scm_url_mock.assert_called_once_with(mock.ANY, 'myRG', 'myApp', 'staging')

    # ---- show_startup_log ----

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_latest(self, requests_get_mock, _scm_url_mock, _headers_mock):
        log_text = 'Container started successfully.\nListening on port 8080.'
        requests_get_mock.return_value = self._make_response(
            200, text=log_text,
            headers={
                'Content-Type': 'text/plain',
                'X-StartupLog-Filename': '2026_04_13_lw0_success.log',
                'X-StartupLog-Date': '2026-04-13T10:00:00Z',
                'X-StartupLog-Instance': 'lw0sdlwk000002',
                'X-StartupLog-Outcome': 'success',
            }
        )

        result = show_startup_log(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result['content'], log_text)
        self.assertEqual(result['filename'], '2026_04_13_lw0_success.log')
        self.assertEqual(result['instance'], 'lw0sdlwk000002')
        self.assertEqual(result['outcome'], 'success')
        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/startuplogs?latest=true',
            headers={'Authorization': 'Bearer token'}
        )

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_specific_filename(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(
            200, text='log content',
            headers={'Content-Type': 'text/plain'}
        )

        show_startup_log(_get_test_cmd(), 'myRG', 'myApp', filename='2026_04_13_lw0_success.log')

        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/startuplogs/2026_04_13_lw0_success.log',
            headers={'Authorization': 'Bearer token'}
        )

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_with_instance(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(
            200, text='instance log content',
            headers={
                'Content-Type': 'text/plain',
                'X-StartupLog-Filename': '2026_04_13_lw0sdlwk000002_failure.log',
                'X-StartupLog-Instance': 'lw0sdlwk000002',
                'X-StartupLog-Outcome': 'failure',
            }
        )

        result = show_startup_log(_get_test_cmd(), 'myRG', 'myApp', instance='lw0sdlwk000002')

        self.assertEqual(result['content'], 'instance log content')
        self.assertEqual(result['instance'], 'lw0sdlwk000002')
        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/startuplogs?latest=true&instance=lw0sdlwk000002',
            headers={'Authorization': 'Bearer token'}
        )

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_404_no_filename(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(404)

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            result = show_startup_log(_get_test_cmd(), 'myRG', 'myApp')

        self.assertIsNone(result)
        self.assertIn('platform version', logger_mock.warning.call_args[0][0])

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_404_with_filename(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(404)

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            result = show_startup_log(_get_test_cmd(), 'myRG', 'myApp', filename='nonexistent.log')

        self.assertIsNone(result)
        self.assertIn('nonexistent.log', logger_mock.warning.call_args[0][1])

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_500_raises(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(500, reason='Internal Server Error')

        with self.assertRaises(CLIError) as cm:
            show_startup_log(_get_test_cmd(), 'myRG', 'myApp')
        self.assertIn('500', str(cm.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_json_response(self, requests_get_mock, _scm_url_mock, _headers_mock):
        json_data = {'filename': 'test.log', 'content': 'data'}
        requests_get_mock.return_value = self._make_response(
            200, json_data=json_data,
            headers={'Content-Type': 'application/json'}
        )

        result = show_startup_log(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result, json_data)

    # ---- Linux-only gating ----

    def test_list_startup_logs_raises_on_windows(self):
        with mock.patch('azure.cli.command_modules.appservice.custom.is_linux_webapp',
                        return_value=False):
            with self.assertRaises(ArgumentUsageError) as cm:
                list_startup_logs(_get_test_cmd(), 'myRG', 'myWindowsApp')
        self.assertIn('Linux', str(cm.exception))

    def test_show_startup_log_raises_on_windows(self):
        with mock.patch('azure.cli.command_modules.appservice.custom.is_linux_webapp',
                        return_value=False):
            with self.assertRaises(ArgumentUsageError) as cm:
                show_startup_log(_get_test_cmd(), 'myRG', 'myWindowsApp')
        self.assertIn('Linux', str(cm.exception))

    # ---- --filename / --instance mutual exclusion ----

    def test_show_startup_log_filename_and_instance_mutually_exclusive(self):
        with self.assertRaises(MutuallyExclusiveArgumentError) as cm:
            show_startup_log(_get_test_cmd(), 'myRG', 'myApp',
                             filename='2026_04_13_lw0_success.log',
                             instance='lw0sdlwk000002')
        self.assertIn('--filename', str(cm.exception))
        self.assertIn('--instance', str(cm.exception))

    # ---- 404 disambiguation when --instance is set ----

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_list_startup_logs_404_with_instance(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(404)

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            result = list_startup_logs(_get_test_cmd(), 'myRG', 'myApp', instance='lw0sdlwk000002')

        self.assertEqual(result, [])
        logger_mock.warning.assert_called_once()
        self.assertIn('instance', logger_mock.warning.call_args[0][0])
        self.assertEqual(logger_mock.warning.call_args[0][1], 'lw0sdlwk000002')

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_show_startup_log_404_with_instance(self, requests_get_mock, _scm_url_mock, _headers_mock):
        requests_get_mock.return_value = self._make_response(404)

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            result = show_startup_log(_get_test_cmd(), 'myRG', 'myApp', instance='lw0sdlwk000002')

        self.assertIsNone(result)
        logger_mock.warning.assert_called_once()
        self.assertIn('instance', logger_mock.warning.call_args[0][0])
        self.assertEqual(logger_mock.warning.call_args[0][1], 'lw0sdlwk000002')


class TestTroubleshootStatusMocked(unittest.TestCase):
    """Tests for az webapp troubleshoot status (ARM siteStatus + SCM startuplogs/summary)."""

    def setUp(self):
        is_linux_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.is_linux_webapp',
            return_value=True)
        client_factory_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.web_client_factory')
        sub_id_patch = mock.patch(
            'azure.cli.core.commands.client_factory.get_subscription_id',
            return_value='00000000-0000-0000-0000-000000000000')
        self.client_factory_mock = client_factory_patch.start()
        is_linux_patch.start()
        sub_id_patch.start()
        self.addCleanup(is_linux_patch.stop)
        self.addCleanup(client_factory_patch.stop)
        self.addCleanup(sub_id_patch.stop)
        # troubleshoot_status pins to API version '2024-11-01' explicitly, so the
        # SDK config value here just needs to be set to avoid a MagicMock leaking
        # into unrelated call sites; it is not what shows up in the assertion URLs.
        self.client_factory_mock.return_value._config.api_version = '2024-11-01'

        self.cmd = _get_test_cmd()
        self.cmd.cli_ctx.cloud.endpoints.resource_manager = 'https://management.azure.com'

    @staticmethod
    def _arm_response(items):
        return {'properties': items}

    @staticmethod
    def _instances_payload(mapping):
        """Build an ARM /instances response from {hex_id: machineName} mapping."""
        return {'value': [{'name': hex_id, 'properties': {'machineName': mn}}
                          for hex_id, mn in mapping.items()]}

    @staticmethod
    def _make_response(status_code=200, json_data=None, reason='', text=''):
        resp = mock.MagicMock()
        resp.status_code = status_code
        resp.reason = reason
        resp.text = text
        resp.json.return_value = json_data
        return resp

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_all_instances(self, requests_get_mock, send_raw_request_mock,
                                               _scm_url_mock, _headers_mock):
        arm_items = [
            {'instanceId': 'a3f1b', 'state': 'Started', 'action': 'SiteStarted',
             'lastError': None, 'lastErrorDetails': None, 'lastErrorTimestamp': None,
             'details': 'Site is running', 'detailsLevel': 'Information'},
            {'instanceId': 'b4d22', 'state': 'Starting', 'action': 'PullingImage',
             'lastError': None, 'lastErrorDetails': None, 'lastErrorTimestamp': None,
             'details': 'Pulling image', 'detailsLevel': 'Warning'},
        ]
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'a3f1b': 'lw0sdlwk0008PB', 'b4d22': 'lw1sdlwk0009EF'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_items))),
        ]
        # Real KuduLite response is a single list with one entry per instance.
        a3f1b_startup = {'Succeeded': 1, 'Failed': 0}
        b4d22_startup = {'Succeeded': 0, 'Failed': 3}
        requests_get_mock.return_value = self._make_response(200, json_data=[
            {'InstanceId': 'lw0sdlwk0008PB', 'Startup': a3f1b_startup},
            {'InstanceId': 'lw1sdlwk0009EF', 'Startup': b4d22_startup},
        ])

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp')

        self.assertEqual(result['instances'][0]['startup'], a3f1b_startup)
        self.assertEqual(result['instances'][1]['startup'], b4d22_startup)
        self.assertEqual(result['instances'][0]['machineName'], 'lw0sdlwk0008PB')
        self.assertEqual(result['instances'][1]['machineName'], 'lw1sdlwk0009EF')
        # ARM calls: instances FIRST (so we can resolve --instance), then siteStatus.
        arm_urls = [call.args[2] for call in send_raw_request_mock.call_args_list]
        self.assertEqual(arm_urls, [
            'https://management.azure.com/subscriptions/00000000-0000-0000-0000-000000000000'
            '/resourceGroups/myRG/providers/Microsoft.Web/sites/myApp/instances?api-version=2024-11-01',
            'https://management.azure.com/subscriptions/00000000-0000-0000-0000-000000000000'
            '/resourceGroups/myRG/providers/Microsoft.Web/sites/myApp/siteStatus?api-version=2024-11-01',
        ])
        # Single unfiltered SCM call returns every instance in one response.
        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/startuplogs/summary',
            headers={'Authorization': 'Bearer token'},
            timeout=30,
        )

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_preserves_orphan_startups_in_structured_output(
            self, requests_get_mock, send_raw_request_mock, _scm_url_mock, _headers_mock):
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload({}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response([]))),
        ]
        requests_get_mock.return_value = self._make_response(200, json_data=[
            {'InstanceId': 'previous-f', 'Startup': {
                'Succeeded': 0, 'Failed': 1, 'MostRecentFailure': '2026-10-09T18:00:00Z'}},
            {'InstanceId': 'previous-a', 'Startup': {
                'Succeeded': 1, 'Failed': 0, 'MostRecentSuccess': '2026-10-09T12:00:00Z'}},
            {'InstanceId': 'previous-e', 'Startup': {'Succeeded': 1, 'Failed': 0}},
            {'InstanceId': 'previous-b', 'Startup': {'Succeeded': 1, 'Failed': 0}},
            {'InstanceId': 'previous-d', 'Startup': {'Succeeded': 1, 'Failed': 0}},
            {'InstanceId': 'previous-c', 'Startup': {'Succeeded': 1, 'Failed': 0}},
        ])

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp')

        self.assertEqual(len(result['orphanStartups']), 6)
        self.assertEqual(
            [entry['InstanceId'] for entry in result['orphanStartups']],
            ['previous-a', 'previous-b', 'previous-c', 'previous-d', 'previous-e', 'previous-f'])
        self.assertEqual(
            result['orphanStartups'][-1]['Startup']['MostRecentFailure'],
            '2026-10-09T18:00:00Z')

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_single_instance(self, requests_get_mock, send_raw_request_mock,
                                                 _scm_url_mock, _headers_mock):
        arm_item = {'instanceId': '7c2d9', 'state': 'Stopped', 'action': 'SiteStopped',
                    'lastError': 'NoResponse', 'lastErrorDetails': 'Worker not reachable',
                    'lastErrorTimestamp': '2026-05-20T18:50:44Z',
                    'details': 'Stopped', 'detailsLevel': 'Error'}
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'7c2d9': 'lw0sdlwk0007AB'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_item))),
        ]
        startup_summary = {'Succeeded': 0, 'Failed': 4}
        requests_get_mock.return_value = self._make_response(
            200, json_data=[{'InstanceId': 'lw0sdlwk0007AB', 'Startup': startup_summary}])

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp', instance='7c2d9')

        self.assertEqual(result['instances'][0]['instanceId'], '7c2d9')
        self.assertEqual(result['instances'][0]['startup'], startup_summary)
        self.assertEqual(result['instances'][0]['machineName'], 'lw0sdlwk0007AB')
        arm_urls = [call.args[2] for call in send_raw_request_mock.call_args_list]
        self.assertEqual(arm_urls, [
            'https://management.azure.com/subscriptions/00000000-0000-0000-0000-000000000000'
            '/resourceGroups/myRG/providers/Microsoft.Web/sites/myApp/instances?api-version=2024-11-01',
            'https://management.azure.com/subscriptions/00000000-0000-0000-0000-000000000000'
            '/resourceGroups/myRG/providers/Microsoft.Web/sites/myApp/siteStatus/7c2d9'
            '?api-version=2024-11-01',
        ])
        requests_get_mock.assert_called_once_with(
            'https://myapp.scm.azurewebsites.net/api/startuplogs/summary?instance=lw0sdlwk0007AB',
            headers={'Authorization': 'Bearer token'},
            timeout=30,
        )

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_summary_404_returns_empty_startup(
            self, requests_get_mock, send_raw_request_mock, _scm_url_mock, _headers_mock):
        arm_items = [{'instanceId': 'abcde', 'state': 'Started', 'action': 'SiteStarted'}]
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'abcde': 'lw0sdlwk0001AA'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_items))),
        ]
        requests_get_mock.return_value = self._make_response(404)

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp')

        # A 404 from the /api/startuplogs/summary endpoint means the KuduLite
        # build doesn't recognize the route yet (feature not rolled out).
        # Surface that as a SummaryFetchStatus so users aren't misled into
        # thinking their site had no startup attempts.
        startup = result['instances'][0]['startup']
        self.assertIsNotNone(startup)
        self.assertIn('Startup summary is not available for this app', startup.get('SummaryFetchStatus', ''))
        self.assertIn("not rolled out to your app's region yet", startup.get('SummaryFetchStatus', ''))

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_summary_400_invalid_filename_surfaces_message(
            self, requests_get_mock, send_raw_request_mock, _scm_url_mock, _headers_mock):
        # Older KuduLite build routes /api/startuplogs/{filename} and has no
        # /summary sub-route, so it returns 400 "Invalid startup log filename."
        # This should surface as feature-not-available, not as "no startups".
        arm_items = [{'instanceId': 'abcde', 'state': 'Started', 'action': 'SiteStarted'}]
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'abcde': 'lw0sdlwk0001AA'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_items))),
        ]
        requests_get_mock.return_value = self._make_response(
            400, reason='BadRequest', text='Invalid startup log filename.')

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp')

        startup = result['instances'][0]['startup']
        self.assertIsNotNone(startup)
        msg = startup.get('SummaryFetchStatus', '')
        self.assertIn('Startup summary is not available for this app', msg)
        self.assertIn("not rolled out to your app's region yet", msg)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_summary_request_exception_surfaces_transport_error(
            self, requests_get_mock, send_raw_request_mock, _scm_url_mock, _headers_mock):
        # Regression: when requests.get raises a transport-level exception
        # (ConnectionError, timeout, TLS failure) the previous code left
        # SummaryFetchStatus unset, so callers couldn't tell whether SCM was
        # simply healthy-with-no-startups or unreachable. Ensure we surface a
        # meaningful message including the exception class.
        import requests as _requests
        arm_items = [{'instanceId': 'abcde', 'state': 'Started', 'action': 'SiteStarted'}]
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'abcde': 'lw0sdlwk0001AA'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_items))),
        ]
        requests_get_mock.side_effect = _requests.ConnectionError('boom')

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp')

        startup = result['instances'][0]['startup']
        self.assertIsNotNone(startup)
        msg = startup.get('SummaryFetchStatus', '')
        self.assertIn('Failed to reach SCM startup summary endpoint', msg)
        self.assertIn('ConnectionError', msg)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_troubleshoot_status_arm_404_with_instance(self, send_raw_request_mock,
                                                      _scm_url_mock, _headers_mock):
        error = HttpResponseError(message='Not found')
        error.status_code = 404
        send_raw_request_mock.side_effect = error

        with self.assertRaises(ResourceNotFoundError):
            troubleshoot_status(self.cmd, 'myRG', 'myApp', instance='7c2d9')

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_summary_500_surfaces_message(
            self, requests_get_mock, send_raw_request_mock, _scm_url_mock, _headers_mock):
        arm_items = [{'instanceId': 'abcde', 'state': 'Started', 'action': 'SiteStarted'}]
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'abcde': 'lw0sdlwk0001AA'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_items))),
        ]
        requests_get_mock.return_value = self._make_response(500, reason='Internal Server Error')

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp')

        # Non-200 -> feature-not-available message, not silent drop.
        startup = result['instances'][0]['startup']
        self.assertIsNotNone(startup)
        self.assertIn('Startup summary is not available for this app', startup.get('SummaryFetchStatus', ''))

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    def test_troubleshoot_status_machine_name_as_instance(
            self, requests_get_mock, send_raw_request_mock, _scm_url_mock, _headers_mock):
        """User passes a friendly machineName for --instance; we should resolve it to
        the hex ARM instanceId before calling /siteStatus."""
        arm_item = {'instanceId': '7c2d9', 'state': 'Started', 'action': 'SiteStarted'}
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'7c2d9': 'lw0sdlwk0007AB'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_item))),
        ]
        requests_get_mock.return_value = self._make_response(
            200, json_data=[{'InstanceId': 'lw0sdlwk0007AB',
                             'Startup': {'Succeeded': 1, 'Failed': 0}}])

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp', instance='lw0sdlwk0007AB')

        # ARM /siteStatus must use the hex id even though user passed the machine name.
        arm_urls = [call.args[2] for call in send_raw_request_mock.call_args_list]
        self.assertIn('/siteStatus/7c2d9?', arm_urls[1])
        self.assertEqual(result['instances'][0]['machineName'], 'lw0sdlwk0007AB')

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_troubleshoot_status_unknown_instance_raises(
            self, send_raw_request_mock, _scm_url_mock, _headers_mock):
        """User passes an --instance that matches neither hex id nor machineName."""
        send_raw_request_mock.return_value = mock.MagicMock(
            json=mock.MagicMock(return_value=self._instances_payload({'7c2d9': 'lw0sdlwk0007AB'})))

        with self.assertRaises(ResourceNotFoundError):
            troubleshoot_status(self.cmd, 'myRG', 'myApp', instance='does-not-exist')

    def test_troubleshoot_status_raises_on_windows(self):
        with mock.patch('azure.cli.command_modules.appservice.custom.is_linux_webapp',
                        return_value=False):
            with self.assertRaises(ArgumentUsageError) as cm:
                troubleshoot_status(self.cmd, 'myRG', 'myWindowsApp')
        self.assertIn('Linux', str(cm.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer token'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('requests.get')
    @mock.patch('azure.cli.command_modules.appservice._troubleshoot_status_report.render_report')
    def test_troubleshoot_status_report_flag_renders_and_returns_none(
            self, render_mock, requests_get_mock, send_raw_request_mock,
            _scm_url_mock, _headers_mock):
        """With --report, command calls the renderer and returns None (no structured payload)."""
        arm_item = {'instanceId': '7c2d9', 'state': 'Running'}
        send_raw_request_mock.side_effect = [
            mock.MagicMock(json=mock.MagicMock(return_value=self._instances_payload(
                {'7c2d9': 'lw0sdlwk0007AB'}))),
            mock.MagicMock(json=mock.MagicMock(return_value=self._arm_response(arm_item))),
        ]
        requests_get_mock.return_value = self._make_response(
            200, json_data=[{'InstanceId': 'lw0sdlwk0007AB',
                             'Startup': {'Succeeded': 1, 'Failed': 0}}])

        result = troubleshoot_status(self.cmd, 'myRG', 'myApp', report=True)

        self.assertIsNone(result)
        render_mock.assert_called_once()
        rendered_payload = render_mock.call_args.args[0]
        self.assertEqual(rendered_payload['name'], 'myApp')
        self.assertEqual(rendered_payload['instances'][0]['instanceId'], '7c2d9')
        self.assertEqual(
            rendered_payload['startupSummaryUrl'],
            'https://myapp.scm.azurewebsites.net/api/startuplogs/summary')

    def test_troubleshoot_status_report_supports_legacy_windows_encodings(self):
        from azure.cli.command_modules.appservice import _troubleshoot_status_report as report_module

        payload = {
            'name': 'myApp',
            'resourceGroup': 'myRG',
            'instances': [{
                'instanceId': '7c2d9',
                'machineName': 'lw0sdlwk0007AB',
                'state': 'Failed',
                'lastError': 'ContainerTimeout',
                'startup': {'Succeeded': 1, 'Failed': 1},
            }],
            'orphanStartups': [{
                'InstanceId': 'orphan',
                'Startup': {'Succeeded': 0, 'Failed': 1},
            }],
        }

        for encoding in ('cp1252', 'cp437'):
            with self.subTest(encoding=encoding):
                output = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors='strict')
                with mock.patch.object(report_module.sys, 'stdout', output):
                    report_module.render_report(payload)
                    output.flush()

    def test_troubleshoot_status_report_limits_orphan_startups(self):
        from azure.cli.command_modules.appservice import _troubleshoot_status_report as report_module

        payload = {
            'name': 'myApp',
            'startupSummaryUrl': 'https://myapp.scm.azurewebsites.net/api/startuplogs/summary',
            'orphanStartups': [{
                'InstanceId': 'orphan-{}'.format(index),
                'Startup': {'Succeeded': 0, 'Failed': 1},
            } for index in range(6)],
        }
        output = io.StringIO()

        with mock.patch.object(report_module.sys, 'stdout', output):
            report_module.render_report(payload)

        rendered = output.getvalue()
        for index in range(5):
            self.assertIn('Instance orphan-{} Startup Summary'.format(index), rendered)
        self.assertNotIn('Instance orphan-5 Startup Summary', rendered)
        self.assertIn(
            'Below startup records are from instances that no longer host the application '
            'but occurred within the last 24 hours. Limited to 5 instances.',
            rendered)
        self.assertIn(
            'To review the full 24-hour history, visit '
            'https://myapp.scm.azurewebsites.net/api/startuplogs/summary.',
            rendered)

    @mock.patch('atexit.register')
    def test_transform_troubleshoot_status_output_renders_error_columns(self, register_mock):
        # Regression: the LastError* columns exercise _format_dt only when
        # any instance has a visible error. A missing import there surfaces
        # as knack's opaque "Table output unavailable" message.
        from azure.cli.command_modules.appservice.commands import (
            transform_troubleshoot_status_output,
        )
        payload = {
            'name': 'myApp',
            'resourceGroup': 'myRG',
            'instances': [
                {
                    'instanceId': 'b6cc022ee0e1234567890',
                    'state': 'Stopped',
                    'details': 'container did not start',
                    'lastError': 'ContainerTimeout',
                    'lastErrorTimestamp': '2026-07-13T17:29:10Z',
                    'lastErrorDetails': 'boom',
                    'startup': {'Succeeded': 1, 'Failed': 2},
                },
            ],
        }
        rows = transform_troubleshoot_status_output(payload)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['InstanceId'], 'b6cc022ee0')
        self.assertEqual(row['LastError'], 'ContainerTimeout')
        self.assertIn('2026-07-13', row['LastErrorTimestamp'])
        self.assertEqual(row['LastErrorDetails'], 'boom')
        self.assertEqual(row['Succeeded (last 24h)'], 1)
        self.assertEqual(row['Failed (last 24h)'], 2)

        register_mock.assert_called_once()
        hint_callback = register_mock.call_args.args[0]
        for encoding in ('cp1252', 'cp437'):
            with self.subTest(encoding=encoding):
                buffer = io.BytesIO()
                output = io.TextIOWrapper(buffer, encoding=encoding, errors='strict')
                with mock.patch.object(sys, 'stderr', output):
                    hint_callback()
                    output.flush()
                rendered = buffer.getvalue().decode(encoding)
                self.assertIn('Hint:', rendered)
                self.assertIn('az webapp log tail -n myApp -g myRG', rendered)
                self.assertIn('az webapp log startup show -n myApp -g myRG', rendered)

        register_mock.reset_mock()
        transform_troubleshoot_status_output({
            'name': 'myApp',
            'resourceGroup': 'myRG',
            'instances': [{'instanceId': 'healthy', 'state': 'Started'}],
        })
        register_mock.assert_not_called()


class TestRuntimeFailedHintMocked(unittest.TestCase):
    """Tests that the TIP hint appears in RuntimeFailed and timeout errors."""

    def _make_deployment_response(self, status, num_in_progress=0, num_successful=0,
                                  num_failed=1, errors=None, failure_logs=None):
        return {
            'properties': {
                'status': status,
                'numberOfInstancesInProgress': str(num_in_progress),
                'numberOfInstancesSuccessful': str(num_successful),
                'numberOfInstancesFailed': str(num_failed),
                'errors': errors or [],
                'failedInstancesLogs': failure_logs,
            }
        }

    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.time.sleep')
    @mock.patch('azure.cli.command_modules.appservice.custom.time.time')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_runtime_failed_includes_startup_log_hint(self, send_raw_mock, time_mock,
                                                      sleep_mock, _scm_url_mock):
        from azure.cli.command_modules.appservice.custom import _poll_deployment_runtime_status

        time_mock.return_value = 10  # constant — never times out, RuntimeFailed triggers on first iteration
        resp_mock = mock.MagicMock()
        resp_mock.json.return_value = self._make_deployment_response('RuntimeFailed')
        send_raw_mock.return_value = resp_mock

        with self.assertRaises(CLIError) as cm:
            _poll_deployment_runtime_status(
                _get_test_cmd(), 'myRG', 'myApp', None,
                'https://management.azure.com/deploymentstatus', 'deploy-id-1'
            )

        error_msg = str(cm.exception)
        self.assertIn('az webapp log startup show -n myApp -g myRG', error_msg)
        self.assertIn('failed to start', error_msg)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('azure.cli.command_modules.appservice.custom.time.sleep')
    @mock.patch('azure.cli.command_modules.appservice.custom.time.time')
    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_timeout_includes_startup_log_hint(self, send_raw_mock, time_mock,
                                               sleep_mock, _scm_url_mock):
        from azure.cli.command_modules.appservice.custom import _poll_deployment_runtime_status
        import itertools

        # Advancing counter: each call returns 0, 1, 2, ... — exceeds timeout=1 after first loop
        time_mock.side_effect = itertools.count(0)
        resp_mock = mock.MagicMock()
        resp_mock.json.return_value = self._make_deployment_response('RuntimeStarting')
        send_raw_mock.return_value = resp_mock

        with self.assertRaises(CLIError) as cm:
            _poll_deployment_runtime_status(
                _get_test_cmd(), 'myRG', 'myApp', None,
                'https://management.azure.com/deploymentstatus', 'deploy-id-1',
                timeout=1
            )

        error_msg = str(cm.exception)
        self.assertIn('az webapp log startup show -n myApp -g myRG', error_msg)
        self.assertIn('Timeout', error_msg)


class FakedResponse:  # pylint: disable=too-few-public-methods
    def __init__(self, status_code):
        self.status_code = status_code


class TestOneDeployTag(unittest.TestCase):

    def test_scm_url_includes_encoded_deployment_tag(self):
        from azure.cli.command_modules.appservice.custom import OneDeployParams, _build_onedeploy_scm_url
        params = OneDeployParams()
        params.artifact_type = 'zip'
        params.tag = 'release 2026/08'

        with mock.patch('azure.cli.command_modules.appservice.custom._get_or_fetch_scm_url',
                        return_value='https://example.scm.azurewebsites.net'):
            result = _build_onedeploy_scm_url(params)

        self.assertEqual(
            result,
            'https://example.scm.azurewebsites.net/api/publish?type=zip&deploymentTag=release%202026%2F08')

    @mock.patch('azure.cli.command_modules.appservice.custom._perform_onedeploy_internal')
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    def test_webapp_deploy_ignores_deployment_tag_for_windows_webapp(self, site_operation_mock, perform_deploy_mock):
        from azure.cli.command_modules.appservice.custom import perform_onedeploy_webapp
        site_operation_mock.return_value = mock.MagicMock(kind='app', reserved=False)

        with mock.patch('azure.cli.command_modules.appservice.custom.logger.warning') as warning_mock:
            perform_onedeploy_webapp(mock.MagicMock(), 'myRG', 'myApp', deployment_tag='windows-tag')

        warning_mock.assert_any_call('--deploymentTag is only supported for Linux web apps and will be ignored.')
        self.assertIsNone(perform_deploy_mock.call_args.args[0].tag)

    @mock.patch('azure.cli.command_modules.appservice.custom._perform_onedeploy_internal')
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    def test_webapp_deploy_passes_secure_build_option(self, site_operation_mock, perform_deploy_mock):
        from azure.cli.command_modules.appservice.custom import perform_onedeploy_webapp
        site_operation_mock.return_value = mock.MagicMock(kind='app,linux', reserved=True)

        perform_onedeploy_webapp(
            mock.MagicMock(), 'myRG', 'myApp', show_secure_build=True)

        self.assertTrue(perform_deploy_mock.call_args.args[0].show_secure_build)

    def test_arm_body_includes_deployment_tag(self):
        import json
        from azure.cli.command_modules.appservice.custom import OneDeployParams, _get_onedeploy_request_body
        params = OneDeployParams()
        params.src_url = 'https://example.com/app.zip'
        params.artifact_type = 'zip'
        params.tag = 'release-2026-08'

        body, file_hash = _get_onedeploy_request_body(params)

        self.assertEqual(json.loads(body)['properties']['deploymentTag'], 'release-2026-08')
        self.assertIsNone(file_hash)


class TestCreateAppServicePlanDefaults(unittest.TestCase):
    """Tests for create_app_service_plan default SKU behavior"""

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_location_from_resource_group', return_value='eastus')
    def test_default_sku_is_p0v3_when_not_specified(self, mock_location, mock_client_factory):
        from azure.cli.command_modules.appservice.custom import create_app_service_plan
        mock_cmd = mock.MagicMock()
        mock_cmd.get_models.return_value = (mock.MagicMock(), mock.MagicMock(), mock.MagicMock())
        mock_cmd.cli_ctx = mock.MagicMock()
        mock_client = mock.MagicMock()
        mock_client_factory.return_value = mock_client

        # Call without sku parameter — should default to P0V3
        try:
            create_app_service_plan(mock_cmd, 'rg', 'plan', is_linux=True, hyper_v=False)
        except Exception:
            pass  # We don't care about downstream errors, just checking the SKU

        # Verify SkuDescription was called with P0V3 tier/name
        sku_description_cls = mock_cmd.get_models.return_value[1]
        sku_description_cls.assert_called()
        call_kwargs = sku_description_cls.call_args
        # The sku name should be normalized P0V3
        self.assertIn('P0V3', str(call_kwargs))

    def test_update_to_isolated_v4_sku_requires_ase(self):
        from azure.cli.command_modules.appservice.custom import update_app_service_plan
        instance = mock.MagicMock()
        instance.hosting_environment_profile = None
        instance.zone_redundant = False

        with self.assertRaises(ValidationError):
            update_app_service_plan(mock.MagicMock(), instance, sku='I1V4')

    @mock.patch('azure.cli.command_modules.appservice.custom._enable_managed_instance_properties')
    def test_update_to_isolated_v4_sku_on_ase(self, _):
        from azure.cli.command_modules.appservice.custom import update_app_service_plan
        instance = mock.MagicMock()
        instance.hosting_environment_profile = mock.MagicMock()
        instance.zone_redundant = False
        instance.sku.capacity = 1

        result = update_app_service_plan(mock.MagicMock(), instance, sku='I1MV4')

        self.assertEqual(result.sku.name, 'I1MV4')
        self.assertEqual(result.sku.tier, 'IsolatedV4')

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_location_from_resource_group', return_value='eastus')
    def test_is_linux_none_defaults_to_linux(self, mock_location, mock_client_factory):
        """When is_linux is omitted (None) and hyper_v is False, plan defaults to Linux (reserved=True).
        This matches the documented default: '--is-linux' defaults to true unless --hyper-v is specified.
        Windows plans must explicitly pass --is-linux false."""
        from azure.cli.command_modules.appservice.custom import create_app_service_plan
        mock_cmd = mock.MagicMock()
        mock_app_service_plan_cls = mock.MagicMock()
        mock_cmd.get_models.return_value = (mock.MagicMock(), mock.MagicMock(), mock_app_service_plan_cls)
        mock_cmd.cli_ctx = mock.MagicMock()
        mock_client = mock.MagicMock()
        mock_client_factory.return_value = mock_client

        try:
            create_app_service_plan(mock_cmd, 'rg', 'plan', is_linux=None, hyper_v=False)
        except Exception:
            pass

        # AppServicePlan should be constructed with reserved=True (Linux)
        mock_app_service_plan_cls.assert_called()
        call_kwargs = mock_app_service_plan_cls.call_args
        self.assertIn('reserved=True', str(call_kwargs))

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_location_from_resource_group', return_value='eastus')
    def test_is_linux_false_creates_windows_plan(self, mock_location, mock_client_factory):
        """When is_linux=False is explicitly passed, plan is created as Windows (reserved=False)."""
        from azure.cli.command_modules.appservice.custom import create_app_service_plan
        mock_cmd = mock.MagicMock()
        mock_app_service_plan_cls = mock.MagicMock()
        mock_cmd.get_models.return_value = (mock.MagicMock(), mock.MagicMock(), mock_app_service_plan_cls)
        mock_cmd.cli_ctx = mock.MagicMock()
        mock_client = mock.MagicMock()
        mock_client_factory.return_value = mock_client

        try:
            create_app_service_plan(mock_cmd, 'rg', 'plan', is_linux=False, hyper_v=False)
        except Exception:
            pass

        # AppServicePlan should be constructed with reserved=False (Windows)
        mock_app_service_plan_cls.assert_called()
        call_kwargs = mock_app_service_plan_cls.call_args
        self.assertIn('reserved=False', str(call_kwargs))

    @mock.patch('azure.cli.command_modules.appservice.custom.web_client_factory')
    @mock.patch('azure.cli.command_modules.appservice.custom._get_location_from_resource_group', return_value='eastus')
    def test_managed_instance_defaults_to_windows(self, mock_location, mock_client_factory):
        """When --is-managed-instance is specified, an omitted --is-linux defaults to false."""
        from azure.cli.command_modules.appservice.custom import create_app_service_plan
        from azure.mgmt.web.models import AppServicePlan, HostingEnvironmentProfile, SkuDescription
        mock_cmd = mock.MagicMock()
        mock_app_service_plan_cls = mock.MagicMock(wraps=AppServicePlan)
        mock_cmd.get_models.return_value = (
            HostingEnvironmentProfile,
            SkuDescription,
            mock_app_service_plan_cls,
        )
        mock_cmd.cli_ctx = mock.MagicMock()
        mock_client_factory.return_value = mock.MagicMock()

        mock_poller = mock.MagicMock()
        mock_poller.result.return_value = mock.sentinel.created_plan

        with mock.patch(
            'azure.cli.command_modules.appservice.custom.AppServicePlanCreate.__init__',
            return_value=None,
        ), mock.patch(
            'azure.cli.command_modules.appservice.custom.AppServicePlanCreate.__call__',
            autospec=True,
            return_value=mock_poller,
        ) as mock_create, mock.patch(
            'azure.cli.command_modules.appservice.custom.is_async_response',
            return_value=False,
        ):
            result = create_app_service_plan(
                mock_cmd, 'rg', 'plan',
                is_linux=None, hyper_v=False, is_managed_instance=True,
            )

        mock_app_service_plan_cls.assert_called_once()
        self.assertIs(mock_app_service_plan_cls.call_args.kwargs['reserved'], False)

        mock_create.assert_called_once()
        command_args = mock_create.call_args.kwargs['command_args']
        self.assertIs(command_args['reserved'], False)
        self.assertIs(command_args['is_custom_mode'], True)
        self.assertEqual(command_args['name'], 'plan')
        self.assertEqual(command_args['resource_group'], 'rg')

        mock_poller.result.assert_called_once_with()
        self.assertIs(result, mock.sentinel.created_plan)

    def test_managed_instance_rejects_linux(self):
        """Managed Instance on App Service supports only Windows plans."""
        from azure.cli.command_modules.appservice.custom import create_app_service_plan

        with self.assertRaisesRegex(MutuallyExclusiveArgumentError, '--is-managed-instance creates a Windows plan'):
            create_app_service_plan(mock.MagicMock(), 'rg', 'plan', is_linux=True, hyper_v=False,
                                    is_managed_instance=True)

    def test_managed_instance_rejects_hyper_v(self):
        """Managed Instance on App Service does not support Windows Containers."""
        from azure.cli.command_modules.appservice.custom import create_app_service_plan

        with self.assertRaisesRegex(MutuallyExclusiveArgumentError,
                                    '--hyper-v and --is-managed-instance cannot be used together'):
            create_app_service_plan(mock.MagicMock(), 'rg', 'plan', is_linux=None, hyper_v=True,
                                    is_managed_instance=True)


class TestOneDeployScmCache(unittest.TestCase):
    """Tests for the per-invocation SCM URL / SCM headers cache on OneDeployParams.

    The cache avoids duplicate `_get_scm_url` and `get_scm_site_headers` round
    trips between the publish leg and the status-poll leg of a single
    `az webapp deploy` invocation. See _perform_onedeploy_internal +
    _check_zip_deployment_status in custom.py.
    """

    def _make_params(self):
        from azure.cli.command_modules.appservice.custom import OneDeployParams
        params = OneDeployParams()
        params.cmd = mock.MagicMock()
        params.cmd.cli_ctx = mock.MagicMock()
        params.cmd.cli_ctx.data = {'headers': {'x-ms-client-request-id': 'req-1'}}
        params.resource_group_name = 'myRG'
        params.webapp_name = 'myApp'
        params.slot = None
        return params

    def test_get_or_fetch_scm_url_derives_from_cached_site(self):
        from azure.cli.command_modules.appservice.custom import _get_or_fetch_scm_url
        from azure.mgmt.web.models import HostType
        params = self._make_params()
        # Simulate a cached Site with a repository host
        repo_host = mock.MagicMock()
        repo_host.host_type = HostType.repository
        repo_host.name = 'myapp.scm.azurewebsites.net'
        std_host = mock.MagicMock()
        std_host.host_type = HostType.standard
        std_host.name = 'myapp.azurewebsites.net'
        params._cached_site = mock.MagicMock()
        params._cached_site.host_name_ssl_states = [std_host, repo_host]

        first = _get_or_fetch_scm_url(params)
        second = _get_or_fetch_scm_url(params)

        self.assertEqual(first, 'https://myapp.scm.azurewebsites.net')
        self.assertEqual(second, first)

    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    def test_get_or_fetch_scm_url_falls_back_when_no_cached_site(self, get_scm_url_mock):
        from azure.cli.command_modules.appservice.custom import _get_or_fetch_scm_url
        params = self._make_params()
        params._cached_site = None

        result = _get_or_fetch_scm_url(params)

        self.assertEqual(result, 'https://myapp.scm.azurewebsites.net')
        get_scm_url_mock.assert_called_once_with(params.cmd, 'myRG', 'myApp', None)

    def test_populate_cached_scm_headers_basic_auth_lowercase_key(self):
        # The basic-auth branch of get_scm_site_headers builds headers via
        # urllib3.util.make_headers(basic_auth=...), which uses a lowercase
        # 'authorization' key (verified with urllib3 in CI). The cache must
        # match case-insensitively so the customer's actual Windows + basic
        # auth code path is covered.
        from azure.cli.command_modules.appservice.custom import _populate_cached_scm_headers
        params = self._make_params()
        headers = {
            'authorization': 'Basic ****',
            'User-Agent': 'AzureCLI/2.86.0',
            'x-ms-client-request-id': 'req-1',
            'Content-Type': 'application/octet-stream',
            'Cache-Control': 'no-cache',
        }

        _populate_cached_scm_headers(params, headers)

        # Lowercase key preserved (byte-equivalent to a fresh fetch on this
        # path). User-Agent included. Request id and content-type excluded.
        self.assertEqual(set(params._cached_scm_headers.keys()), {'authorization', 'User-Agent'})
        self.assertEqual(params._cached_scm_headers['authorization'], 'Basic ****')

    def test_populate_cached_scm_headers_aad_capitalized_key(self):
        # The AAD branch of get_scm_site_headers sets headers["Authorization"]
        # (capitalized) for the Bearer token.
        from azure.cli.command_modules.appservice.custom import _populate_cached_scm_headers
        params = self._make_params()
        headers = {
            'Authorization': 'Bearer eyJ0eXAiOiJKV1QiLCJ...',
            'User-Agent': 'AzureCLI/2.86.0',
            'x-ms-client-request-id': 'req-1',
        }

        _populate_cached_scm_headers(params, headers)

        self.assertEqual(set(params._cached_scm_headers.keys()), {'Authorization', 'User-Agent'})
        self.assertEqual(params._cached_scm_headers['Authorization'], 'Bearer eyJ0eXAiOiJKV1QiLCJ...')

    def test_populate_cached_scm_headers_noop_without_authorization(self):
        from azure.cli.command_modules.appservice.custom import _populate_cached_scm_headers
        params = self._make_params()

        _populate_cached_scm_headers(params, {'Content-Type': 'application/octet-stream'})

        self.assertIsNone(params._cached_scm_headers)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers')
    @mock.patch('azure.cli.command_modules.appservice.custom.time.sleep')
    @mock.patch('requests.get')
    def test_check_zip_deployment_status_reuses_cached_headers(
            self, requests_get_mock, _sleep_mock, get_scm_site_headers_mock):
        from azure.cli.command_modules.appservice.custom import _check_zip_deployment_status
        params = self._make_params()
        params._cached_scm_headers = {
            'Authorization': 'Basic ****',
            'User-Agent': 'AzureCLI/test',
        }
        # If the cache is honored, get_scm_site_headers must not be called.
        get_scm_site_headers_mock.side_effect = AssertionError(
            'get_scm_site_headers must not be called when cache is populated')

        resp = mock.MagicMock()
        resp.status_code = 200
        resp.json.return_value = {'status': 4}
        requests_get_mock.return_value = resp

        result = _check_zip_deployment_status(
            params.cmd, 'myRG', 'myApp',
            'https://myapp.scm.azurewebsites.net/api/deployments/latest',
            None, timeout=10, deploy_params=params)

        self.assertEqual(result.get('status'), 4)
        # Auth + UA reused from cache; request id refreshed from cmd.
        sent_headers = requests_get_mock.call_args.kwargs['headers']
        self.assertEqual(sent_headers['Authorization'], 'Basic ****')
        self.assertEqual(sent_headers['User-Agent'], 'AzureCLI/test')
        self.assertEqual(sent_headers['x-ms-client-request-id'], 'req-1')

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers')
    @mock.patch('azure.cli.command_modules.appservice.custom.time.sleep')
    @mock.patch('requests.get')
    def test_check_zip_deployment_status_reuses_cached_headers_basic_auth(
            self, requests_get_mock, _sleep_mock, get_scm_site_headers_mock):
        # Integration-style test: feed the cache via _populate_cached_scm_headers
        # using the exact dict shape urllib3 produces on the basic-auth path
        # (lowercase 'authorization'), then verify the status poller forwards
        # the credential correctly. This is the customer's actual code path.
        from azure.cli.command_modules.appservice.custom import (
            _populate_cached_scm_headers, _check_zip_deployment_status)
        params = self._make_params()
        _populate_cached_scm_headers(params, {
            'authorization': 'Basic ****',  # lowercase from urllib3
            'User-Agent': 'AzureCLI/test',
            'x-ms-client-request-id': 'publish-leg-id',
            'Content-Type': 'application/octet-stream',
        })
        get_scm_site_headers_mock.side_effect = AssertionError(
            'get_scm_site_headers must not be called when cache is populated')

        resp = mock.MagicMock()
        resp.status_code = 200
        resp.json.return_value = {'status': 4}
        requests_get_mock.return_value = resp

        _check_zip_deployment_status(
            params.cmd, 'myRG', 'myApp',
            'https://myapp.scm.azurewebsites.net/api/deployments/latest',
            None, timeout=10, deploy_params=params)

        sent_headers = requests_get_mock.call_args.kwargs['headers']
        # Lowercase key faithfully forwarded — HTTP is case-insensitive so the
        # server treats this the same as 'Authorization'.
        self.assertEqual(sent_headers['authorization'], 'Basic ****')
        self.assertEqual(sent_headers['User-Agent'], 'AzureCLI/test')
        # Fresh request id, not the one from the publish leg.
        self.assertEqual(sent_headers['x-ms-client-request-id'], 'req-1')
        self.assertNotIn('Content-Type', sent_headers)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Bearer fresh', 'User-Agent': 'AzureCLI/test'})
    @mock.patch('azure.cli.command_modules.appservice.custom.time.sleep')
    @mock.patch('requests.get')
    def test_check_zip_deployment_status_falls_back_when_no_cache(
            self, requests_get_mock, _sleep_mock, get_scm_site_headers_mock):
        from azure.cli.command_modules.appservice.custom import _check_zip_deployment_status

        resp = mock.MagicMock()
        resp.status_code = 200
        resp.json.return_value = {'status': 4}
        requests_get_mock.return_value = resp

        # No deploy_params at all — legacy enable_zip_deploy call shape.
        cmd = mock.MagicMock()
        cmd.cli_ctx = mock.MagicMock()
        _check_zip_deployment_status(
            cmd, 'myRG', 'myApp',
            'https://myapp.scm.azurewebsites.net/api/deployments/latest',
            None, timeout=10)

        get_scm_site_headers_mock.assert_called_once_with(cmd.cli_ctx, 'myApp', 'myRG', None)

    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': 'Basic ****', 'User-Agent': 'AzureCLI/test'})
    @mock.patch('azure.cli.command_modules.appservice.custom.time.sleep')
    @mock.patch('requests.get')
    def test_check_zip_deployment_status_refreshes_on_401(
            self, requests_get_mock, _sleep_mock, get_scm_site_headers_mock):
        from azure.cli.command_modules.appservice.custom import _check_zip_deployment_status
        params = self._make_params()
        params._cached_scm_headers = {
            'Authorization': 'Basic ****',
            'User-Agent': 'AzureCLI/test',
        }

        resp_401 = mock.MagicMock()
        resp_401.status_code = 401
        resp_ok = mock.MagicMock()
        resp_ok.status_code = 200
        resp_ok.json.return_value = {'status': 4}
        requests_get_mock.side_effect = [resp_401, resp_ok]

        result = _check_zip_deployment_status(
            params.cmd, 'myRG', 'myApp',
            'https://myapp.scm.azurewebsites.net/api/deployments/latest',
            None, timeout=10, deploy_params=params)

        self.assertEqual(result.get('status'), 4)
        # After 401 we refetched once and replaced the cached headers. The
        # is_flex_hint defaults to None when params.is_functionapp is None
        # (test setup); the refresh respects whatever the hint helper returns.
        get_scm_site_headers_mock.assert_called_once_with(
            params.cmd.cli_ctx, 'myApp', 'myRG', None, is_flex_hint=None)
        self.assertEqual(params._cached_scm_headers['Authorization'], 'Basic ****')
        # Second request used the fresh credentials.
        second_call_headers = requests_get_mock.call_args_list[1].kwargs['headers']
        self.assertEqual(second_call_headers['Authorization'], 'Basic ****')

    @mock.patch('azure.cli.command_modules.appservice.custom._make_onedeploy_request')
    @mock.patch('azure.cli.command_modules.appservice.custom._update_artifact_type')
    def test_perform_onedeploy_internal_clears_cache_on_success(
            self, _update_type_mock, make_request_mock):
        from azure.cli.command_modules.appservice.custom import _perform_onedeploy_internal
        params = self._make_params()
        params.enriched_errors = False
        params.is_linux_webapp = False
        params.is_functionapp = False

        def _populate_and_succeed(_params):
            _params._cached_scm_headers = {'Authorization': 'Basic ****'}
            _params._cached_site = mock.MagicMock(name='site')
            return {'status': 'ok'}
        make_request_mock.side_effect = _populate_and_succeed

        result = _perform_onedeploy_internal(params)

        self.assertEqual(result, {'status': 'ok'})
        # finally block must drop all caches even on the happy path.
        self.assertIsNone(params._cached_scm_headers)
        self.assertIsNone(params._cached_site)

    @mock.patch('azure.cli.command_modules.appservice.custom._make_onedeploy_request')
    @mock.patch('azure.cli.command_modules.appservice.custom._update_artifact_type')
    def test_perform_onedeploy_internal_clears_cache_on_exception(
            self, _update_type_mock, make_request_mock):
        from azure.cli.command_modules.appservice.custom import _perform_onedeploy_internal
        params = self._make_params()
        params.enriched_errors = False
        params.is_linux_webapp = False
        params.is_functionapp = False

        def _populate_and_raise(_params):
            _params._cached_scm_headers = {'Authorization': 'Basic ****'}
            _params._cached_site = mock.MagicMock(name='site')
            raise RuntimeError('boom')
        make_request_mock.side_effect = _populate_and_raise

        with self.assertRaises(RuntimeError):
            _perform_onedeploy_internal(params)

        # finally block must drop all caches before the exception propagates,
        # so telemetry / outer handlers cannot see the credential.
        self.assertIsNone(params._cached_scm_headers)
        self.assertIsNone(params._cached_site)

    def test_one_deploy_params_repr_does_not_leak_credentials(self):
        from azure.cli.command_modules.appservice.custom import OneDeployParams
        params = OneDeployParams()
        params._cached_scm_headers = {'Authorization': 'Basic ****'}
        # The default repr is the object id; it must not contain attribute
        # values. If a future change adds a __repr__/__str__ that serializes
        # the cache, this test fails so the reviewer is forced to think about
        # the credential exposure.
        self.assertNotIn('Basic', repr(params))
        self.assertNotIn('c2VjcmV0', repr(params))
        self.assertNotIn('Basic', str(params))

    def test_known_is_flex_hint_web_app(self):
        # Web apps (is_functionapp=False) can never be FlexConsumption, so the
        # hint short-circuits the is_flex_functionapp ARM call.
        from azure.cli.command_modules.appservice.custom import _known_is_flex_hint
        params = self._make_params()
        params.is_functionapp = False
        self.assertEqual(_known_is_flex_hint(params), False)

    def test_known_is_flex_hint_function_app(self):
        # When the cached site has a sku, derive the answer directly.
        from azure.cli.command_modules.appservice.custom import _known_is_flex_hint
        params = self._make_params()
        params.is_functionapp = True
        # No cached site → cannot determine, return None
        params._cached_site = None
        self.assertIsNone(_known_is_flex_hint(params))
        # Cached site with FlexConsumption SKU → True
        params._cached_site = mock.MagicMock(sku='FlexConsumption')
        self.assertTrue(_known_is_flex_hint(params))
        # Cached site with different SKU → False
        params._cached_site = mock.MagicMock(sku='Dynamic')
        self.assertFalse(_known_is_flex_hint(params))

    def test_known_is_flex_hint_unknown(self):
        # Defensive: if is_functionapp hasn't been populated and no cached site,
        # don't pretend to know.
        from azure.cli.command_modules.appservice.custom import _known_is_flex_hint
        params = self._make_params()
        params.is_functionapp = None
        params._cached_site = None
        self.assertIsNone(_known_is_flex_hint(params))
        self.assertIsNone(_known_is_flex_hint(None))

    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp')
    @mock.patch('azure.cli.command_modules.appservice.custom.basic_auth_supported', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._get_site_credential',
                return_value=('user', 'pass'))
    @mock.patch('azure.cli.command_modules.appservice.custom.get_az_user_agent', return_value='AzureCLI/test')
    def test_get_scm_site_headers_skips_is_flex_when_hint_provided(
            self, _ua_mock, _cred_mock, _basic_auth_mock, is_flex_mock):
        # When the caller passes is_flex_hint=False, is_flex_functionapp must
        # not be invoked — saves one ARM call (GET /sites api 2023-12-01).
        from azure.cli.command_modules.appservice.custom import get_scm_site_headers
        cli_ctx = mock.MagicMock()
        cli_ctx.data = {'headers': {'x-ms-client-request-id': 'req-1'}}
        is_flex_mock.side_effect = AssertionError(
            'is_flex_functionapp must not be called when is_flex_hint is provided')

        headers = get_scm_site_headers(cli_ctx, 'myApp', 'myRG', None, is_flex_hint=False)

        # Basic-auth branch was selected because is_flex=False (from hint).
        is_flex_mock.assert_not_called()
        self.assertIn('authorization', headers)  # lowercase from urllib3
        self.assertTrue(headers['authorization'].startswith('Basic '))

    @mock.patch('azure.cli.command_modules.appservice.custom.is_flex_functionapp', return_value=False)
    @mock.patch('azure.cli.command_modules.appservice.custom.basic_auth_supported', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._get_site_credential',
                return_value=('user', 'pass'))
    @mock.patch('azure.cli.command_modules.appservice.custom.get_az_user_agent', return_value='AzureCLI/test')
    def test_get_scm_site_headers_calls_is_flex_when_no_hint(
            self, _ua_mock, _cred_mock, _basic_auth_mock, is_flex_mock):
        # Backward-compat: when no hint is provided (existing callers),
        # is_flex_functionapp is invoked exactly as before.
        from azure.cli.command_modules.appservice.custom import get_scm_site_headers
        cli_ctx = mock.MagicMock()
        cli_ctx.data = {'headers': {'x-ms-client-request-id': 'req-1'}}

        get_scm_site_headers(cli_ctx, 'myApp', 'myRG', None)

        is_flex_mock.assert_called_once_with(cli_ctx, 'myRG', 'myApp')


class TestOneDeploySiteCache(unittest.TestCase):
    """Tests for the per-invocation Site cache on OneDeployParams.

    The Site cache dedupes GET /sites calls between perform_onedeploy_webapp,
    _get_onedeploy_request_body (is_linux check),
    _check_runtimestatus_with_deploymentstatusapi (is_linux check), and the
    success-log URL builder. See _get_or_fetch_site / _get_or_fetch_is_linux_webapp
    / _get_visit_url / _url_from_site in custom.py.
    """

    def _make_params(self):
        from azure.cli.command_modules.appservice.custom import OneDeployParams
        params = OneDeployParams()
        params.cmd = mock.MagicMock()
        params.cmd.cli_ctx = mock.MagicMock()
        params.resource_group_name = 'myRG'
        params.webapp_name = 'myApp'
        params.slot = None
        return params

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    def test_get_or_fetch_site_caches_result(self, generic_op_mock):
        from azure.cli.command_modules.appservice.custom import _get_or_fetch_site
        params = self._make_params()
        sentinel_site = mock.MagicMock(name='site')
        generic_op_mock.return_value = sentinel_site

        first = _get_or_fetch_site(params)
        second = _get_or_fetch_site(params)
        third = _get_or_fetch_site(params)

        self.assertIs(first, sentinel_site)
        self.assertIs(second, sentinel_site)
        self.assertIs(third, sentinel_site)
        generic_op_mock.assert_called_once_with(
            params.cmd.cli_ctx, 'myRG', 'myApp', 'get', None)

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    def test_get_or_fetch_site_uses_slot_when_set(self, generic_op_mock):
        # When params.slot is set, the cached Site must be the slot's Site
        # (via get_slot under the hood), not the production Site. Slots have
        # their own host_name_ssl_states and enabled_host_names, so
        # _get_visit_url would otherwise show the wrong URL.
        from azure.cli.command_modules.appservice.custom import _get_or_fetch_site
        params = self._make_params()
        params.slot = 'staging'
        slot_site = mock.MagicMock(name='slotSite')
        generic_op_mock.return_value = slot_site

        result = _get_or_fetch_site(params)

        self.assertIs(result, slot_site)
        generic_op_mock.assert_called_once_with(
            params.cmd.cli_ctx, 'myRG', 'myApp', 'get', 'staging')

    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    def test_get_or_fetch_is_linux_webapp_uses_cached_value(self, generic_op_mock):
        # perform_onedeploy_webapp populates is_linux_webapp eagerly; the
        # helper must not re-fetch when the answer is already known.
        from azure.cli.command_modules.appservice.custom import _get_or_fetch_is_linux_webapp
        params = self._make_params()
        params.is_linux_webapp = True

        self.assertTrue(_get_or_fetch_is_linux_webapp(params))
        generic_op_mock.assert_not_called()

        params.is_linux_webapp = False
        self.assertFalse(_get_or_fetch_is_linux_webapp(params))
        generic_op_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom.is_linux_webapp', return_value=True)
    @mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation')
    def test_get_or_fetch_is_linux_webapp_lazy_fetch_for_functionapp(
            self, generic_op_mock, is_linux_mock):
        # perform_onedeploy_functionapp does NOT pre-populate is_linux_webapp,
        # so the first consumer must lazily fetch + cache the Site.
        from azure.cli.command_modules.appservice.custom import _get_or_fetch_is_linux_webapp
        params = self._make_params()
        params.is_linux_webapp = None
        site = mock.MagicMock(name='site')
        generic_op_mock.return_value = site

        first = _get_or_fetch_is_linux_webapp(params)
        second = _get_or_fetch_is_linux_webapp(params)

        self.assertTrue(first)
        self.assertTrue(second)
        # Site fetched exactly once even across multiple lookups.
        generic_op_mock.assert_called_once()
        is_linux_mock.assert_called_once_with(site)
        # Result is memoized on params for subsequent helpers (e.g. the
        # status poller).
        self.assertTrue(params.is_linux_webapp)
        self.assertIs(params._cached_site, site)

    def test_url_from_site_picks_https_when_ssl_enabled(self):
        from azure.cli.command_modules.appservice.custom import _url_from_site
        SslState = mock.MagicMock()
        SslState.disabled = 'Disabled'
        cmd = mock.MagicMock()
        cmd.get_models.return_value = SslState
        site = mock.MagicMock()
        site.enabled_host_names = ['custom.contoso.com', 'myapp.azurewebsites.net']
        site.host_name_ssl_states = [
            mock.MagicMock(ssl_state='SniEnabled'),
        ]

        self.assertEqual(
            _url_from_site(cmd, site), 'https://custom.contoso.com')

    def test_url_from_site_picks_http_when_no_ssl(self):
        from azure.cli.command_modules.appservice.custom import _url_from_site
        SslState = mock.MagicMock()
        SslState.disabled = 'Disabled'
        cmd = mock.MagicMock()
        cmd.get_models.return_value = SslState
        site = mock.MagicMock()
        site.enabled_host_names = ['myapp.azurewebsites.net']
        site.host_name_ssl_states = [
            mock.MagicMock(ssl_state='Disabled'),
            mock.MagicMock(ssl_state='Disabled'),
        ]

        self.assertEqual(
            _url_from_site(cmd, site), 'http://myapp.azurewebsites.net')

    @mock.patch('azure.cli.command_modules.appservice.custom._get_url')
    @mock.patch('azure.cli.command_modules.appservice.custom._url_from_site',
                return_value='https://myapp.azurewebsites.net')
    def test_get_visit_url_uses_cached_site(self, url_from_site_mock, get_url_mock):
        # When the Site is already cached (the common case after
        # perform_onedeploy_webapp), no fallback ARM call should be made.
        from azure.cli.command_modules.appservice.custom import _get_visit_url
        params = self._make_params()
        params._cached_site = mock.MagicMock(name='site')

        result = _get_visit_url(params)

        self.assertEqual(result, 'https://myapp.azurewebsites.net')
        url_from_site_mock.assert_called_once_with(params.cmd, params._cached_site)
        get_url_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom._get_url')
    @mock.patch('azure.cli.command_modules.appservice.custom._url_from_site',
                return_value='https://myapp-staging.azurewebsites.net')
    def test_get_visit_url_uses_cached_slot_site(self, url_from_site_mock, get_url_mock):
        # For slot deployments, perform_onedeploy_webapp fetches the slot's
        # Site, so _get_visit_url can still serve the URL from the cache.
        from azure.cli.command_modules.appservice.custom import _get_visit_url
        params = self._make_params()
        params.slot = 'staging'
        params._cached_site = mock.MagicMock(name='slotSite')

        result = _get_visit_url(params)

        self.assertEqual(result, 'https://myapp-staging.azurewebsites.net')
        url_from_site_mock.assert_called_once_with(params.cmd, params._cached_site)
        get_url_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom._get_url',
                return_value='https://myapp.azurewebsites.net')
    def test_get_visit_url_falls_back_when_no_cache(self, get_url_mock):
        # perform_onedeploy_functionapp does not populate _cached_site; in
        # that path we must still produce a URL via the standard helper.
        from azure.cli.command_modules.appservice.custom import _get_visit_url
        params = self._make_params()
        params._cached_site = None
        params.slot = None

        result = _get_visit_url(params)

        self.assertEqual(result, 'https://myapp.azurewebsites.net')
        get_url_mock.assert_called_once_with(params.cmd, 'myRG', 'myApp', None)


class TestTroubleshootConfigMocked(unittest.TestCase):
    """Tests for az webapp troubleshoot config."""

    def setUp(self):
        is_linux_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.is_linux_webapp',
            return_value=True)
        client_factory_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.web_client_factory')
        subscription_id_patch = mock.patch(
            'azure.cli.core.commands.client_factory.get_subscription_id',
            return_value='00000000-0000-0000-0000-000000000000')
        is_linux_patch.start()
        client_factory_patch.start()
        subscription_id_patch.start()
        self.addCleanup(is_linux_patch.stop)
        self.addCleanup(client_factory_patch.stop)
        self.addCleanup(subscription_id_patch.stop)

    def _scm_response(self, status_code=200, json_data=None):
        resp = mock.MagicMock()
        resp.status_code = status_code
        resp.json.return_value = json_data
        return resp

    def _arm_response(self, json_data):
        resp = mock.MagicMock()
        resp.json.return_value = json_data
        return resp

    @staticmethod
    def _printed_text(print_mock):
        text = ''
        for call in print_mock.call_args_list:
            for arg in call.args:
                if isinstance(arg, list):
                    for item in arg:
                        if isinstance(item, tuple) and len(item) > 1:
                            text += str(item[1])
                elif isinstance(arg, tuple) and len(arg) > 1:
                    text += str(arg[1])
                elif isinstance(arg, str):
                    text += arg
        return text

    def test_table_output_includes_config_written_time_in_details_header(self):
        result = transform_troubleshoot_config_output({
            'configCheck': {
                'WrittenAt': '2026-09-02T17:30:00Z',
                'Settings': [{
                    'Setting': 'alwaysOn',
                    'Value': 'true',
                    'Details': 'No issues detected.',
                }],
            },
        })

        self.assertEqual(
            list(result[0].keys()),
            ['Setting', 'Value', 'Details (Last Updated: 2026-09-02T17:30:00Z)'])

    def test_table_output_uses_details_header_when_written_time_is_missing(self):
        result = transform_troubleshoot_config_output({
            'configCheck': {
                'WrittenAt': '  ',
                'Settings': [{
                    'Setting': 'alwaysOn',
                    'Value': 'true',
                    'Details': 'No issues detected.',
                }],
            },
        })

        self.assertEqual(list(result[0].keys()), ['Setting', 'Value', 'Details'])

    def test_report_omits_empty_snapshot_metadata(self):
        from azure.cli.command_modules.appservice._troubleshoot_config_report import render_report

        payload = {
            'configCheck': {
                'MachineName': '  ',
                'WrittenAt': '',
                'Settings': [],
            },
        }
        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            render_report(payload)

        printed_text = self._printed_text(print_mock)
        self.assertNotIn('Instance:', printed_text)
        self.assertNotIn('Last Updated:', printed_text)

    def test_report_uses_requested_machine_when_response_omits_machine_name(self):
        from azure.cli.command_modules.appservice._troubleshoot_config_report import render_report

        payload = {
            'configCheck': {
                'WrittenAt': '2026-09-02T17:30:00Z',
                'Settings': [],
            },
            'requestedMachineName': 'pl0sdlwk000r7s',
        }
        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            render_report(payload)

        printed_text = self._printed_text(print_mock)
        self.assertIn('Instance:', printed_text)
        self.assertIn('pl0sdlwk000r7s', printed_text)

    def test_report_uses_instance_id_when_machine_name_and_filter_are_missing(self):
        from azure.cli.command_modules.appservice._troubleshoot_config_report import render_report

        payload = {
            'configCheck': {
                'InstanceId': 'f5105a099b0b07252d1991ca4444a69293f25b3fe8f8d948a2a5d46c82d33e9c5',
                'WrittenAt': '2026-09-02T17:30:00Z',
                'Settings': [],
            },
        }
        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            render_report(payload)

        printed_text = self._printed_text(print_mock)
        self.assertIn('Instance:', printed_text)
        self.assertIn('f5105a099b', printed_text)

    def test_report_supports_legacy_windows_encodings(self):
        from azure.cli.command_modules.appservice import _troubleshoot_config_report as report_module

        payload = {
            'name': 'myApp',
            'resourceGroup': 'myRG',
            'configCheck': {
                'Settings': [{
                    'Setting': 'alwaysOn',
                    'Value': 'false',
                    'Details': 'Enable Always On.',
                    'DetailsLevel': 'warning',
                }],
            },
            'runtimeError': {
                'instanceId': 'f5105a099b0b07252d1991ca4444a69293f25b3fe8f8d948a2a5d46c82d33e9c5',
                'state': 'Failed',
                'lastError': 'ContainerTimeout',
            },
        }

        for encoding in ('cp1252', 'cp437'):
            with self.subTest(encoding=encoding):
                output = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors='strict')
                with mock.patch.object(report_module.sys, 'stdout', output):
                    report_module.render_report(payload)
                    output.flush()

    # ---- _extract_runtime_error ----

    def test_extract_runtime_error_picks_latest_timestamp(self):
        arm = {'properties': [
            {'state': 'Started', 'lastError': None},
            {'state': 'Stopped', 'lastError': 'A', 'lastErrorTimestamp': '2026-07-01T00:00:00Z'},
            {'state': 'Stopped', 'lastError': 'B', 'lastErrorTimestamp': '2026-07-02T00:00:00Z'},
        ]}
        self.assertEqual(_extract_runtime_error(arm)['lastError'], 'B')

    def test_extract_runtime_error_uses_requested_instance(self):
        arm = {'properties': [
            {'instanceId': 'config-instance', 'state': 'Stopped',
             'lastError': 'ConfigWorkerError', 'lastErrorTimestamp': '2026-07-01T00:00:00Z'},
            {'instanceId': 'other-instance', 'state': 'Stopped',
             'lastError': 'NewerOtherWorkerError', 'lastErrorTimestamp': '2026-07-02T00:00:00Z'},
        ]}

        result = _extract_runtime_error(arm, instance_id='CONFIG-INSTANCE')

        self.assertEqual(result['instanceId'], 'config-instance')
        self.assertEqual(result['lastError'], 'ConfigWorkerError')

    def test_extract_runtime_error_returns_none_when_requested_instance_has_no_error(self):
        arm = {'properties': [
            {'instanceId': 'config-instance', 'state': 'Started', 'lastError': None},
            {'instanceId': 'other-instance', 'state': 'Stopped',
             'lastError': 'OtherWorkerError', 'lastErrorTimestamp': '2026-07-02T00:00:00Z'},
        ]}

        self.assertIsNone(_extract_runtime_error(arm, instance_id='config-instance'))

    def test_extract_runtime_error_returns_none_when_all_started(self):
        arm = {'properties': [{'state': 'Started', 'lastError': None}]}
        self.assertIsNone(_extract_runtime_error(arm))

    def test_extract_runtime_error_handles_single_dict_properties(self):
        arm = {'properties': {'state': 'Stopped', 'lastError': 'X'}}
        self.assertEqual(_extract_runtime_error(arm)['lastError'], 'X')

    def test_extract_runtime_error_handles_missing_properties(self):
        self.assertIsNone(_extract_runtime_error({}))
        self.assertIsNone(_extract_runtime_error(None))

    # ---- troubleshoot_config ----

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_success(self, requests_get_mock, _scm_url_mock,
                                         _headers_mock, send_raw_request_mock):
        from datetime import datetime, timezone
        fresh_ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        settings = [
            {'Setting': 'linuxFxVersion', 'Value': 'NODE|20-lts', 'Details': 'No issues detected'},
            {'Setting': 'alwaysOn', 'Value': 'false', 'Details': 'App may be unloaded when idle'},
        ]
        scm_body = {
            'SiteName': 'myApp',
            'InstanceId': 'abc123',
            'WrittenAt': '2026-07-07T18:12:29+00:00',
            'Settings': settings,
        }
        requests_get_mock.return_value = self._scm_response(200, json_data=scm_body)
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'instanceId': 'abc123', 'state': 'Stopped', 'lastError': 'ContainerTimeout',
             'lastErrorDetails': 'Container did not respond', 'lastErrorAction': 'WaitingForSiteToStart',
             'lastErrorTimestamp': fresh_ts},
            {'instanceId': 'other-instance', 'state': 'Stopped', 'lastError': 'OtherWorkerError',
             'lastErrorTimestamp': fresh_ts},
        ]})

        result = troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        self.assertEqual(result['name'], 'myApp')
        self.assertEqual(result['resourceGroup'], 'myRG')
        # configCheck is the verbatim SCM body — PascalCase keys preserved.
        self.assertEqual(result['configCheck'], scm_body)
        self.assertEqual(result['configCheck']['Settings'], settings)
        self.assertEqual(result['runtimeError']['lastError'], 'ContainerTimeout')
        self.assertEqual(result['runtimeError']['instanceId'], 'abc123')
        self.assertNotIn('configCheckStatus', result)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_filters_by_requested_instance(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        from datetime import datetime, timezone
        fresh_ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        requests_get_mock.return_value = self._scm_response(200, json_data={
            'SiteName': 'myApp',
            'InstanceId': 'website-instance-id',
            'Settings': [],
        })
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'instanceId': 'website-instance-id', 'state': 'Stopped',
             'lastError': 'RequestedWorkerError', 'lastErrorTimestamp': fresh_ts},
            {'instanceId': 'other-instance', 'state': 'Stopped',
             'lastError': 'NewerOtherWorkerError', 'lastErrorTimestamp': fresh_ts},
        ]})

        result = troubleshoot_config(
            _get_test_cmd(), 'myRG', 'myApp', instance='requested-instance')

        self.assertEqual(
            requests_get_mock.call_args.kwargs['params'],
            {'instance': 'requested-instance'})
        self.assertIsNone(requests_get_mock.call_args.kwargs['cookies'])
        self.assertEqual(result['runtimeError']['instanceId'], 'website-instance-id')
        self.assertEqual(result['runtimeError']['lastError'], 'RequestedWorkerError')

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_instance_filter_maps_worker_when_snapshot_is_missing(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        from datetime import datetime, timezone
        fresh_ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        requests_get_mock.return_value = self._scm_response(404)
        send_raw_request_mock.side_effect = [
            self._arm_response({'value': [
                {'name': 'website-instance-id',
                 'properties': {'machineName': 'requested-instance'}},
                {'name': 'other-instance-id',
                 'properties': {'machineName': 'other-instance'}},
            ]}),
            self._arm_response({'properties': [
                {'instanceId': 'website-instance-id', 'state': 'Stopped',
                 'lastError': 'RequestedWorkerError', 'lastErrorTimestamp': fresh_ts},
                {'instanceId': 'other-instance-id', 'state': 'Stopped',
                 'lastError': 'OtherWorkerError', 'lastErrorTimestamp': fresh_ts},
            ]}),
        ]

        result = troubleshoot_config(
            _get_test_cmd(), 'myRG', 'myApp', instance='REQUESTED-INSTANCE')

        config_calls = [
            call for call in requests_get_mock.call_args_list
            if call.args and call.args[0] == 'https://myapp.scm.azurewebsites.net/api/troubleshoot/config'
        ]
        self.assertEqual(len(config_calls), 1)
        self.assertEqual(send_raw_request_mock.call_count, 2)
        self.assertIn('/instances?', send_raw_request_mock.call_args_list[0].args[2])
        self.assertIn('/siteStatus?', send_raw_request_mock.call_args_list[1].args[2])
        self.assertEqual(result['runtimeError']['instanceId'], 'website-instance-id')
        self.assertEqual(result['runtimeError']['lastError'], 'RequestedWorkerError')

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_instance_filter_does_not_fall_back_to_another_worker(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        requests_get_mock.return_value = self._scm_response(404)
        send_raw_request_mock.return_value = self._arm_response({'value': [
            {'name': 'other-instance-id',
             'properties': {'machineName': 'other-instance'}},
        ]})

        result = troubleshoot_config(
            _get_test_cmd(), 'myRG', 'myApp', instance='requested-instance')

        self.assertNotIn('runtimeError', result)
        self.assertEqual(send_raw_request_mock.call_count, 1)
        self.assertIn('/instances?', send_raw_request_mock.call_args.args[2])

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_scm_404_returns_empty_settings(self, requests_get_mock,
                                                                _scm_url_mock, _headers_mock,
                                                                send_raw_request_mock):
        requests_get_mock.return_value = self._scm_response(404)
        send_raw_request_mock.return_value = self._arm_response({'properties': []})

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            result = troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        self.assertIsNone(result['configCheck'])
        self.assertNotIn('runtimeError', result)
        # Exactly one warning: the 404 -> feature-disabled message.
        logger_mock.warning.assert_any_call(
            'Configuration check feature is currently disabled. Please try again later.')

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_shows_feature_unavailable_on_404(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        # SCM returns 404 -> BUILT-IN CHECKS section prints the compact
        # feature-disabled message instead of the generic
        # retry-and-restart guidance.
        requests_get_mock.return_value = self._scm_response(404)
        send_raw_request_mock.return_value = self._arm_response({'properties': []})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp', report=True)

        printed_text = self._printed_text(print_mock)
        self.assertIn(
            'Configuration check feature is currently disabled. Please try again later.',
            printed_text)
        self.assertNotIn('Failed to retrieve built-in configuration checks', printed_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_shows_404_response_message(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        response = self._scm_response(404)
        response.text = (
            'Config check information for PL0SDLWK000R7S could not be retrieved. '
            'Please try a different instance.')
        requests_get_mock.return_value = response
        send_raw_request_mock.return_value = self._arm_response({'properties': []})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            troubleshoot_config(
                _get_test_cmd(), 'myRG', 'myApp', instance='PL0SDLWK000R7S', report=True)

        printed_text = self._printed_text(print_mock)
        self.assertIn(response.text, printed_text)
        self.assertNotIn('Configuration check feature is currently disabled', printed_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_troubleshoot_config_scm_transient_5xx_retries_then_succeeds(
            self, requests_get_mock, _sleep_mock, _scm_url_mock, _headers_mock,
            send_raw_request_mock):
        # First two calls fail with a transient 503, third returns the payload.
        requests_get_mock.side_effect = [
            self._scm_response(503),
            self._scm_response(503),
            self._scm_response(200, json_data={
                'SiteName': 'myApp', 'InstanceId': 'abc', 'WrittenAt': 't',
                'Settings': [{'Setting': 'alwaysOn', 'Value': 'true',
                              'Details': 'No issues detected'}],
            }),
        ]
        send_raw_request_mock.return_value = self._arm_response({'properties': []})

        result = troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        self.assertIsNotNone(result['configCheck'])
        self.assertEqual(len(result['configCheck']['Settings']), 1)
        self.assertEqual(requests_get_mock.call_count, 3)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('time.sleep')
    @mock.patch('requests.get')
    def test_troubleshoot_config_scm_persistent_5xx_gives_up_after_max_attempts(
            self, requests_get_mock, _sleep_mock, _scm_url_mock, _headers_mock,
            send_raw_request_mock):
        # All attempts return 503 → configCheck stays None after 3 tries.
        requests_get_mock.return_value = self._scm_response(503)
        send_raw_request_mock.return_value = self._arm_response({'properties': []})

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            result = troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        self.assertIsNone(result['configCheck'])
        self.assertEqual(requests_get_mock.call_count, 3)
        logger_mock.warning.assert_called()

    def test_runtime_error_is_recent_rejects_future_timestamp(self):
        # Regression: a clock-skewed or malformed timestamp that lands in the
        # future would produce a negative (now - parsed) delta which still
        # satisfies `<= 15min`, so stale/nonsense errors were being flagged
        # as recent. The gate must require a non-negative delta.
        from datetime import datetime, timezone, timedelta
        from azure.cli.command_modules.appservice.custom import _runtime_error_is_recent
        future_ts = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace('+00:00', 'Z')
        past_recent_ts = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat().replace('+00:00', 'Z')
        past_stale_ts = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat().replace('+00:00', 'Z')
        self.assertFalse(_runtime_error_is_recent({'lastErrorTimestamp': future_ts}))
        self.assertTrue(_runtime_error_is_recent({'lastErrorTimestamp': past_recent_ts}))
        self.assertFalse(_runtime_error_is_recent({'lastErrorTimestamp': past_stale_ts}))

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_structured_output_suppresses_stale_runtime_error(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        requests_get_mock.return_value = self._scm_response(200, json_data={
            'SiteName': 'myApp',
            'InstanceId': 'abc',
            'Settings': [],
        })
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'instanceId': 'abc', 'state': 'Stopped', 'lastError': 'ContainerTimeout',
             'lastErrorDetails': 'old error', 'lastErrorAction': 'None',
             'lastErrorTimestamp': '2026-07-01T00:00:00Z'},
        ]})

        result = troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        self.assertNotIn('runtimeError', result)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_no_runtime_error(self, requests_get_mock, _scm_url_mock,
                                                  _headers_mock, send_raw_request_mock):
        requests_get_mock.return_value = self._scm_response(200, json_data={
            'SiteName': 'myApp', 'InstanceId': 'abc', 'WrittenAt': 't',
            'Settings': [{'Setting': 'alwaysOn', 'Value': 'true',
                          'Details': 'No issues detected'}],
        })
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'instanceId': 'other-instance', 'state': 'Stopped',
             'lastError': 'OtherWorkerError', 'lastErrorTimestamp': '2026-07-02T00:00:00Z'},
        ]})

        result = troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        self.assertNotIn('runtimeError', result)
        self.assertEqual(len(result['configCheck']['Settings']), 1)
        self.assertEqual(result['configCheck']['SiteName'], 'myApp')

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_prints_and_returns_none(self, requests_get_mock,
                                                                _scm_url_mock, _headers_mock,
                                                                send_raw_request_mock):
        # The runtime-error section now renders only when the ARM
        # lastErrorTimestamp is within the last 15 minutes (or the built-in
        # check fetch failed). Use a fresh timestamp so the section renders.
        from datetime import datetime, timezone
        fresh_ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        requests_get_mock.return_value = self._scm_response(200, json_data={
            'SiteName': 'myApp',
            'MachineName': 'pl0sdlwk000r7s',
            'InstanceId': 'abc',
            'WrittenAt': '2026-09-02T17:30:00+00:00',
            'Settings': [
                {'Setting': 'linuxFxVersion', 'Value': 'NODE|20-lts',
                 'Details': 'No issues detected', 'DetailsLevel': 'info'},
                {'Setting': 'websitesPort', 'Value': '',
                 'Details': "App doesn't respond on expected port",
                 'DetailsLevel': 'warning'},
            ],
        })
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'instanceId': 'abc', 'state': 'Stopped', 'lastError': 'ImagePullUnauthorizedFailure',
             'lastErrorDetails': 'forbidden', 'lastErrorAction': 'StartingSiteContainers',
             'lastErrorTimestamp': fresh_ts},
        ]})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            result = troubleshoot_config(
                _get_test_cmd(), 'myRG', 'myApp', slot='staging', report=True)

        self.assertIsNone(result)
        printed_text = self._printed_text(print_mock)
        self.assertIn('BUILT-IN CHECKS', printed_text)
        self.assertIn('Instance:', printed_text)
        self.assertIn('pl0sdlwk000r7s', printed_text)
        self.assertIn('Last Updated:', printed_text)
        self.assertIn('2026-09-02 17:30:00 UTC', printed_text)
        self.assertLess(printed_text.index('Instance:'), printed_text.index('BUILT-IN CHECKS'))
        self.assertLess(printed_text.index('Last Updated:'), printed_text.index('BUILT-IN CHECKS'))
        self.assertIn('SITE RUNTIME ERROR RECOMMENDATION', printed_text)
        self.assertIn('ImagePullUnauthorizedFailure', printed_text)
        self.assertIn('Last Error', printed_text)
        self.assertIn('Last Error Details', printed_text)
        self.assertIn('Last Error Timestamp', printed_text)
        self.assertIn(
            'az webapp config appsettings set -n myApp -g myRG '
            '--slot staging --settings KEY=VALUE',
            printed_text)
        self.assertIn(
            'az webapp config set -n myApp -g myRG --slot staging --help',
            printed_text)
        self.assertIn(
            'az webapp log tail -n myApp -g myRG --slot staging',
            printed_text)
        # Removed labels should NOT appear.
        self.assertNotIn('Last runtime error', printed_text)
        self.assertNotIn('Action:', printed_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_suppresses_stale_runtime_error(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        # A stale ARM timestamp suppresses the runtime recommendation.
        requests_get_mock.return_value = self._scm_response(200, json_data={
            'SiteName': 'myApp', 'InstanceId': 'abc', 'WrittenAt': 't',
            'Settings': [
                {'Setting': 'linuxFxVersion', 'Value': 'NODE|20-lts',
                 'Details': 'No issues detected', 'DetailsLevel': 'info'},
                {'Setting': 'alwaysOn', 'Value': 'true',
                 'Details': 'No issues detected', 'DetailsLevel': 'info'},
            ],
        })
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'instanceId': 'abc', 'state': 'Started', 'lastError': 'ContainerTimeout',
             'lastErrorDetails': 'old error', 'lastErrorAction': 'None',
             'lastErrorTimestamp': '2026-07-01T00:00:00Z'},
        ]})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp', report=True)

        printed_text = self._printed_text(print_mock)
        self.assertIn('BUILT-IN CHECKS', printed_text)
        self.assertNotIn('SITE RUNTIME ERROR RECOMMENDATION', printed_text)
        self.assertNotIn('ContainerTimeout', printed_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_shows_runtime_when_error_is_fresh(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        # All settings clean, but ARM reports a runtime error whose timestamp
        # is within the last 15 minutes -> section should still render.
        from datetime import datetime, timezone, timedelta
        fresh_ts = (datetime.now(timezone.utc) - timedelta(minutes=2)).strftime(
            '%Y-%m-%dT%H:%M:%SZ')
        requests_get_mock.return_value = self._scm_response(200, json_data={
            'SiteName': 'myApp', 'InstanceId': 'abc', 'WrittenAt': 't',
            'Settings': [
                {'Setting': 'linuxFxVersion', 'Value': 'NODE|20-lts',
                 'Details': 'No issues detected', 'DetailsLevel': 'info'},
            ],
        })
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'instanceId': 'abc', 'state': 'Stopped', 'lastError': 'ContainerTimeout',
             'lastErrorDetails': 'fresh error', 'lastErrorAction': 'None',
             'lastErrorTimestamp': fresh_ts},
        ]})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp', report=True)

        printed_text = self._printed_text(print_mock)
        self.assertIn('SITE RUNTIME ERROR RECOMMENDATION', printed_text)
        self.assertIn('ContainerTimeout', printed_text)
        self.assertIn('fresh error', printed_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_does_not_use_generic_details_for_last_error(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        from datetime import datetime, timezone
        fresh_ts = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        requests_get_mock.return_value = self._scm_response(503)
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'state': 'Started', 'lastError': 'IssueStartingContainer',
             'lastErrorDetails': '', 'details': 'Site started successfully.',
             'lastErrorTimestamp': fresh_ts},
        ]})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp', report=True)

        printed_text = self._printed_text(print_mock)
        self.assertIn('IssueStartingContainer', printed_text)
        self.assertNotIn('Last Error Details', printed_text)
        self.assertNotIn('Site started successfully.', printed_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_shows_runtime_when_config_check_failed(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        # All SCM retries fail (persistent 503) -> configCheck is None. The
        # runtime section should render only when the ARM lastErrorTimestamp
        # is fresh: the timestamp gate is applied consistently regardless of
        # whether the built-in checks are available.
        from datetime import datetime, timezone, timedelta
        fresh_ts = (datetime.now(timezone.utc) - timedelta(minutes=2)).strftime(
            '%Y-%m-%dT%H:%M:%SZ')
        requests_get_mock.return_value = self._scm_response(503)
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'state': 'Stopped', 'lastError': 'ContainerTimeout',
             'lastErrorDetails': 'fresh error', 'lastErrorAction': 'None',
             'lastErrorTimestamp': fresh_ts},
        ]})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp', report=True)

        printed_text = self._printed_text(print_mock)
        self.assertIn('Failed to retrieve built-in configuration checks', printed_text)
        self.assertIn('SITE RUNTIME ERROR RECOMMENDATION', printed_text)
        self.assertIn('ContainerTimeout', printed_text)
        self.assertIn('fresh error', printed_text)
        self.assertIn('Hint:', printed_text)
        self.assertIn('az webapp log tail', printed_text)
        self.assertNotIn('Update flagged app setting', printed_text)
        self.assertNotIn('Review config options', printed_text)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_report_suppresses_runtime_when_config_check_failed_and_error_is_stale(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        # All SCM retries fail AND the ARM timestamp is stale -> runtime
        # section should NOT render. Config-check failure alone is not enough
        # to surface a stale runtime error.
        requests_get_mock.return_value = self._scm_response(503)
        send_raw_request_mock.return_value = self._arm_response({'properties': [
            {'state': 'Stopped', 'lastError': 'ContainerTimeout',
             'lastErrorDetails': 'stale error', 'lastErrorAction': 'None',
             'lastErrorTimestamp': '2026-07-01T00:00:00Z'},
        ]})

        with mock.patch(
                'azure.cli.command_modules.appservice._troubleshoot_config_report.print_styled_text') as print_mock:
            troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp', report=True)

        printed_text = self._printed_text(print_mock)
        self.assertIn('Failed to retrieve built-in configuration checks', printed_text)
        self.assertNotIn('SITE RUNTIME ERROR RECOMMENDATION', printed_text)

    def test_troubleshoot_config_raises_on_windows(self):
        with mock.patch(
                'azure.cli.command_modules.appservice.custom.is_linux_webapp',
                return_value=False):
            with self.assertRaises(ArgumentUsageError) as cm:
                troubleshoot_config(_get_test_cmd(), 'myRG', 'myWindowsApp')
        self.assertIn('Linux', str(cm.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_retries_across_instances_on_404(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        # First (unpinned) call and the first instance retry return 404 with
        # KuduLite's "not available" body; the second instance retry returns
        # the snapshot.
        settings = [{'Setting': 'linuxFxVersion', 'Value': 'NODE|20-lts',
                     'Details': 'No issues detected'}]
        good = self._scm_response(200, json_data={
            'SiteName': 'myApp', 'InstanceId': 'inst2', 'WrittenAt': 't',
            'Settings': settings,
        })
        bad = mock.MagicMock()
        bad.status_code = 404
        bad.text = 'Config check information is not available.'
        bad.json.side_effect = ValueError('not json')

        requests_get_mock.side_effect = [bad, bad, good]

        send_raw_request_mock.side_effect = [
            # ARM /instances response (retry lookup).
            self._arm_response({'value': [{'name': 'inst1'}, {'name': 'inst2'}]}),
            # ARM /siteStatus response.
            self._arm_response({'properties': []}),
        ]

        result = troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        self.assertIsNotNone(result['configCheck'])
        self.assertEqual(result['configCheck']['InstanceId'], 'inst2')
        # 3 SCM calls: unpinned, then per-instance retry twice.
        self.assertEqual(requests_get_mock.call_count, 3)
        # Second and third calls should carry ARR affinity cookies.
        self.assertEqual(
            requests_get_mock.call_args_list[1].kwargs['cookies'],
            {'ARRAffinity': 'inst1', 'ARRAffinitySameSite': 'inst1'})
        self.assertEqual(
            requests_get_mock.call_args_list[2].kwargs['cookies'],
            {'ARRAffinity': 'inst2', 'ARRAffinitySameSite': 'inst2'})

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    @mock.patch('azure.cli.command_modules.appservice.custom.get_scm_site_headers',
                return_value={'Authorization': '******'})
    @mock.patch('azure.cli.command_modules.appservice.custom._get_scm_url',
                return_value='https://myapp.scm.azurewebsites.net')
    @mock.patch('requests.get')
    def test_troubleshoot_config_suppresses_arm_error_response_body(
            self, requests_get_mock, _scm_url_mock, _headers_mock, send_raw_request_mock):
        unavailable = mock.MagicMock()
        unavailable.status_code = 503
        unavailable.reason = 'Service Unavailable'
        arm_error = HttpResponseError(
            message='<html>Azure services are not available right now.</html>',
            response=unavailable)
        requests_get_mock.return_value = self._scm_response(404)
        send_raw_request_mock.side_effect = [
            arm_error,
            self._arm_response({'properties': []}),
        ]

        with mock.patch('azure.cli.command_modules.appservice.custom.logger') as logger_mock:
            troubleshoot_config(_get_test_cmd(), 'myRG', 'myApp')

        warning = logger_mock.warning.call_args_list[0]
        rendered_warning = warning.args[0] % warning.args[1:]
        self.assertIn('status 503', rendered_warning)
        self.assertNotIn('<html>', rendered_warning)
        self.assertNotIn('Azure services are not available', rendered_warning)


class _TypespecContainerSettings(Mapping):
    """Mimics an azure-mgmt-web typespec/DPG container settings model.

    The current SDK returns models that behave like a read-only ``Mapping`` keyed
    by the raw camelCase API field names (e.g. ``runtimes``, ``isAutoUpdate``,
    ``java25Runtime``). They also expose the few fields the SDK explicitly models
    as snake_case attributes (``java8_runtime``/``java11_runtime``). Crucially,
    unknown fields are NOT surfaced via the old msrest ``additional_properties``
    dict -- that attribute stays empty. The list-runtimes regression came from
    reading only the typed attributes / ``additional_properties`` (which together
    cover at most Java 8/11) instead of the Mapping data, silently dropping
    Java 17/21/25.
    """

    def __init__(self, data, *, java8=None, java11=None, is_auto_update=False,
                 end_of_life_date=None):
        self._data = dict(data)
        self.java8_runtime = java8
        self.java11_runtime = java11
        self.is_auto_update = is_auto_update
        self.end_of_life_date = end_of_life_date
        self.is_hidden = False
        self.is_deprecated = False
        # Typespec models leave additional_properties empty (msrest-only concept).
        self.additional_properties = []

    def __getitem__(self, key):
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)


class TestStackRuntimeDotnetLinux(unittest.TestCase):

    def test_dotnet_github_actions_template_selection(self):
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper, _get_workflow_template

        for is_linux, platform in ((True, 'linux'), (False, 'windows')):
            for runtime_name in ('dotnet|11', 'DOTNET|11.0', 'DOTNETCORE|11.0', 'DOTNETCORE|10.0'):
                for normalize in (False, True):
                    with self.subTest(is_linux=is_linux, runtime_name=runtime_name, normalize=normalize):
                        runtime = (_StackRuntimeHelper.standardize_runtime_name(runtime_name)
                                   if normalize else runtime_name)
                        github = mock.Mock()

                        result = _get_workflow_template(github, runtime, is_linux)

                        github.get_repo.assert_called_once_with('Azure/actions-workflow-templates')
                        github.get_repo.return_value.get_contents.assert_called_once_with(
                            'AppService/{}/aspnet-core-webapp-on-azure.yml'.format(platform))
                        self.assertIs(result, github.get_repo.return_value.get_contents.return_value)

    @staticmethod
    def _new_helper(runtime_name):
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper
        helper = _StackRuntimeHelper.__new__(_StackRuntimeHelper)
        helper._include_eol = False
        helper._stacks = [
            helper.Runtime(
                display_name=runtime_name,
                configs={'linux_fx_version': runtime_name},
                linux=True)
        ]
        return helper

    def test_resolve_legacy_dotnet_11_with_canonical_catalog(self):
        helper = self._new_helper('dotnet|11')

        runtime = helper.resolve('DOTNETCORE|11.0', linux=True)

        self.assertEqual(runtime.display_name, 'dotnet|11')
        self.assertEqual(runtime.configs['linux_fx_version'], 'dotnet|11')

    def test_standardize_dotnet_runtime_name(self):
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper
        test_cases = {
            'DOTNETCORE|11.0': 'dotnet|11',
            'dotnet|11': 'dotnet|11',
            'DOTNET|11.0': 'dotnet|11',
            'DOTNETCORE|12.0': 'dotnet|12',
            'DOTNETCORE|10.0': 'DOTNETCORE|10.0',
        }

        for runtime_name, expected in test_cases.items():
            with self.subTest(runtime_name=runtime_name):
                self.assertEqual(
                    _StackRuntimeHelper.standardize_dotnet_runtime_name(runtime_name),
                    expected)

    def test_standardize_runtime_name_selects_dotnet_standardizer(self):
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper

        with mock.patch.object(
                _StackRuntimeHelper,
                'standardize_node_runtime_name',
                wraps=_StackRuntimeHelper.standardize_node_runtime_name) as node_standardizer:
            self.assertEqual(
                _StackRuntimeHelper.standardize_runtime_name('DOTNETCORE|11.0'),
                'dotnet|11')

        node_standardizer.assert_not_called()

    def test_resolve_canonical_dotnet_11_with_legacy_catalog(self):
        helper = self._new_helper('DOTNETCORE|11.0')

        runtime = helper.resolve('dotnet|11', linux=True)

        self.assertEqual(runtime.display_name, 'DOTNETCORE|11.0')
        self.assertEqual(runtime.configs['linux_fx_version'], 'DOTNETCORE|11.0')

    def test_parse_legacy_dotnet_11_catalog_unchanged(self):
        helper = self._new_helper('placeholder')
        parsed_results = []
        github_settings = types.SimpleNamespace(is_supported=True, supported_version='11.x')
        settings = types.SimpleNamespace(
            runtime_version='DOTNETCORE|11.0',
            end_of_life_date=None,
            git_hub_action_settings=github_settings)
        minor_version = types.SimpleNamespace(
            display_text='.NET 11 (STS)',
            stack_settings=types.SimpleNamespace(linux_runtime_settings=settings))

        with mock.patch.object(helper, '_get_valid_minor_versions', side_effect=[[], [minor_version]]):
            helper._parse_major_version_linux(
                types.SimpleNamespace(display_text='.NET 11'),
                parsed_results,
                set(),
                runtime_family='.NET')

        self.assertEqual(parsed_results[0].display_name, 'DOTNETCORE|11.0')
        self.assertEqual(parsed_results[0].configs['linux_fx_version'], 'DOTNETCORE|11.0')
        helper._stacks = parsed_results
        self.assertEqual(
            [row['config'] for row in helper.get_stacks_as_table()],
            ['DOTNETCORE:11.0'])

    def test_parse_windows_dotnet_catalog_unchanged(self):
        for display_text, expected_display_name, expected_config in (
                ('.NET 11 (STS)', 'dotnet|11', 'dotnet:11'),
                ('.NET 11.0 (STS)', 'dotnet|11.0', 'dotnet:11.0')):
            with self.subTest(display_text=display_text):
                helper = self._new_helper('placeholder')
                parsed_results = []
                settings = types.SimpleNamespace(
                    runtime_version='v11.0',
                    end_of_life_date=None,
                    git_hub_action_settings=types.SimpleNamespace(
                        is_supported=True, supported_version='11.x'))
                minor_version = types.SimpleNamespace(
                    display_text=display_text,
                    stack_settings=types.SimpleNamespace(windows_runtime_settings=settings))

                with mock.patch.object(helper, '_get_valid_minor_versions', side_effect=[[], [minor_version]]):
                    helper._parse_major_version_windows(
                        types.SimpleNamespace(display_text='.NET 11'),
                        parsed_results,
                        {'dotnet': 'net_framework_version', 'netcore': 'net_framework_version'},
                        runtime_family='.NET')

                helper._stacks = parsed_results
                self.assertEqual(
                    [row['config'] for row in helper.get_stacks_as_table()],
                    [expected_config])
                runtime = helper.resolve('dotnet|11')
                self.assertEqual(runtime.display_name, expected_display_name)
                self.assertEqual(runtime.configs['net_framework_version'], 'v11.0')


class TestStackRuntimeNodeStandardization(unittest.TestCase):
    @staticmethod
    def _new_helper():
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper
        helper = _StackRuntimeHelper.__new__(_StackRuntimeHelper)
        helper._linux = True
        helper._windows = True
        helper._include_eol = False
        helper._stacks = []
        helper.windows_config_mappings = {'node': 'WEBSITE_NODE_DEFAULT_VERSION'}
        return helper

    @staticmethod
    def _node_stack(version, display_text, linux_runtime):
        git_hub_action_settings = types.SimpleNamespace(is_supported=True, supported_version="{}.x".format(version))
        linux_settings = types.SimpleNamespace(
            runtime_version=linux_runtime,
            is_hidden=False,
            is_deprecated=False,
            end_of_life_date=None,
            git_hub_action_settings=git_hub_action_settings,
        )
        windows_settings = types.SimpleNamespace(
            runtime_version="~{}".format(version),
            is_hidden=False,
            is_deprecated=False,
            end_of_life_date=None,
            git_hub_action_settings=git_hub_action_settings,
        )
        minor = types.SimpleNamespace(
            display_text=display_text,
            stack_settings=types.SimpleNamespace(
                linux_container_settings=None,
                linux_runtime_settings=linux_settings,
                windows_container_settings=None,
                windows_runtime_settings=windows_settings,
            ),
        )
        major = types.SimpleNamespace(display_text=display_text, minor_versions=[minor])
        return types.SimpleNamespace(display_text='Node', major_versions=[major])

    def test_node_26_uses_standard_identifier_on_both_platforms(self):
        from azure.cli.command_modules.appservice.custom import _get_app_runtime_info_helper

        helper = self._new_helper()
        helper._parse_raw_stacks([self._node_stack('26', 'Node 26 LTS', 'NODE|26-lts')])

        self.assertEqual(
            [(runtime.os, runtime.display_name) for runtime in helper._stacks],
            [('Linux', 'NODE|26'), ('Windows', 'NODE|26')])
        self.assertEqual(
            [(row['os'], row['config']) for row in helper.get_stacks_as_table(runtime_filter='node')],
            [('Linux', 'NODE:26'), ('Windows', 'NODE:26')])
        self.assertEqual(helper.resolve('NODE|26', linux=True).configs['linux_fx_version'], 'NODE|26')
        self.assertEqual(
            helper.resolve('NODE|26', linux=False).configs['WEBSITE_NODE_DEFAULT_VERSION'], '~26')
        self.assertEqual(helper.resolve('NODE|26-lts', linux=True).configs['linux_fx_version'], 'NODE|26')
        self.assertEqual(
            helper.resolve('NODE|26LTS', linux=False).configs['WEBSITE_NODE_DEFAULT_VERSION'], '~26')

        with mock.patch('azure.cli.command_modules.appservice.custom._StackRuntimeHelper', return_value=helper):
            runtime_info = _get_app_runtime_info_helper(mock.Mock(), 'NODE|26-lts', '', True)

        self.assertEqual(runtime_info, {
            'display_name': 'NODE|26',
            'github_actions_version': '26.x',
        })

    def test_node_26_legacy_aliases_resolve_canonical_catalog(self):
        helper = self._new_helper()
        helper._parse_raw_stacks([self._node_stack('26', 'Node 26', 'NODE|26')])

        for linux in (True, False):
            for runtime_name in ('NODE|26', 'NODE|26-lts', 'NODE|26LTS'):
                with self.subTest(linux=linux, runtime_name=runtime_name):
                    self.assertEqual(helper.resolve(runtime_name, linux=linux).display_name, 'NODE|26')

    def test_older_node_identifiers_remain_unchanged(self):
        helper = self._new_helper()
        helper._parse_raw_stacks([self._node_stack('24', 'Node 24 LTS', 'NODE|24-lts')])

        self.assertEqual(
            [(runtime.os, runtime.display_name) for runtime in helper._stacks],
            [('Linux', 'NODE|24-lts'), ('Windows', 'NODE|24LTS')])

    def test_node_26_transition_identifiers_are_deduplicated(self):
        helper = self._new_helper()
        helper._parse_raw_stacks([
            self._node_stack('26', 'Node 26 LTS', 'NODE|26-lts'),
            self._node_stack('26', 'Node 26', 'NODE|26'),
        ])

        self.assertEqual(
            [(runtime.os, runtime.display_name) for runtime in helper._stacks],
            [('Linux', 'NODE|26'), ('Windows', 'NODE|26')])


class TestStackRuntimeJavaSELinux(unittest.TestCase):
    """Regression tests for `az webapp list-runtimes` Linux Java SE parsing.

    The displayed Linux Java SE runtimes come from a single aggregate auto-update
    container whose ``runtimes`` array enumerates every available Java major
    version (8/11/17/21/25). The azure-mgmt-web SDK now returns typespec models
    that preserve those fields via the Mapping interface rather than the typed
    java8/java11 attributes or msrest ``additional_properties``. These tests guard
    against the regression where newer Java versions were dropped because only the
    typed attributes / ``additional_properties`` were consulted, and against the
    aggregate container's position in the response mattering.
    """

    EXPECTED = {
        'JAVA|25-java25', 'JAVA|21-java21', 'JAVA|17-java17', 'JAVA|11-java11', 'JAVA|8-jre8',
    }
    EXPECTED_CONFIGS = {
        'JAVA:25-java25', 'JAVA:21-java21', 'JAVA:17-java17', 'JAVA:11-java11', 'JAVA:8-jre8',
    }

    FULL_RUNTIMES = [
        {'runtimeVersion': '8', 'runtime': 'JAVA|8-jre8'},
        {'runtimeVersion': '11', 'runtime': 'JAVA|11-java11'},
        {'runtimeVersion': '17', 'runtime': 'JAVA|17-java17'},
        {'runtimeVersion': '21', 'runtime': 'JAVA|21-java21'},
        {'runtimeVersion': '25', 'runtime': 'JAVA|25-java25'},
    ]

    @staticmethod
    def _minor(value, container_settings):
        stack_settings = types.SimpleNamespace(
            linux_container_settings=container_settings,
            linux_runtime_settings=None,
            windows_container_settings=None,
            windows_runtime_settings=None,
        )
        return types.SimpleNamespace(value=value, stack_settings=stack_settings)

    def _patch_minors(self):
        # Per-patch Java SE minors are always present in the API response, one per
        # build. They are NOT auto-update and must never drive the displayed output.
        return [
            self._minor('25.0.1', _TypespecContainerSettings(
                {'runtimes': [{'runtimeVersion': '25', 'runtime': 'JAVA|25.0.1'}]})),
            self._minor('21.0.9', _TypespecContainerSettings(
                {'runtimes': [{'runtimeVersion': '21', 'runtime': 'JAVA|21.0.9'}]})),
            self._minor('17.0.17', _TypespecContainerSettings(
                {'runtimes': [{'runtimeVersion': '17', 'runtime': 'JAVA|17.0.17'}]})),
            self._minor('11.0.29', _TypespecContainerSettings(
                {'runtimes': [{'runtimeVersion': '11', 'runtime': 'JAVA|11.0.29'}]})),
            self._minor('1.8.472', _TypespecContainerSettings(
                {'runtimes': [{'runtimeVersion': '8', 'runtime': 'JAVA|1.8.472'}]})),
        ]

    @staticmethod
    def _java_se_stack(minors):
        major = types.SimpleNamespace(
            display_text='Java SE (Embedded Web Server)',
            minor_versions=minors,
        )
        return types.SimpleNamespace(display_text='Java Containers', major_versions=[major])

    @staticmethod
    def _new_helper():
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper
        helper = _StackRuntimeHelper.__new__(_StackRuntimeHelper)
        helper._linux = True
        helper._windows = False
        helper._include_eol = False
        helper._stacks = []
        helper.windows_config_mappings = {'node': None}
        return helper

    def _java_se_configs(self, stack):
        helper = self._new_helper()
        helper._parse_raw_stacks([stack])
        rows = helper.get_stacks_as_table(runtime_filter='java', support_filter=None)
        return {r['config'] for r in rows if r['runtime'] == 'Java'}

    def test_aggregate_runtimes_array_complete(self):
        # Primary path: the aggregate auto-update container carries the full
        # 'runtimes' array via the typespec Mapping interface.
        aggregate = self._minor('SE', _TypespecContainerSettings(
            {'isAutoUpdate': True, 'runtimes': self.FULL_RUNTIMES}, is_auto_update=True))
        stack = self._java_se_stack([aggregate] + self._patch_minors())
        self.assertEqual(self._java_se_configs(stack), self.EXPECTED_CONFIGS)

    def test_aggregate_javaNNRuntime_keys(self):
        # Fallback path: no 'runtimes' array, but the Mapping exposes individual
        # javaNNRuntime camelCase keys for every available major version.
        aggregate = self._minor('SE', _TypespecContainerSettings(
            {
                'isAutoUpdate': True,
                'java8Runtime': 'JAVA|8-jre8',
                'java11Runtime': 'JAVA|11-java11',
                'java17Runtime': 'JAVA|17-java17',
                'java21Runtime': 'JAVA|21-java21',
                'java25Runtime': 'JAVA|25-java25',
            },
            is_auto_update=True))
        stack = self._java_se_stack([aggregate] + self._patch_minors())
        self.assertEqual(self._java_se_configs(stack), self.EXPECTED_CONFIGS)

    def test_aggregate_not_first_selected_by_auto_update(self):
        # The aggregate auto-update container must be chosen by its is_auto_update
        # flag, not its position -- here it is returned last, after the per-patch minors.
        aggregate = self._minor('SE', _TypespecContainerSettings(
            {'isAutoUpdate': True, 'runtimes': self.FULL_RUNTIMES}, is_auto_update=True))
        stack = self._java_se_stack(self._patch_minors() + [aggregate])
        self.assertEqual(self._java_se_configs(stack), self.EXPECTED_CONFIGS)

    def test_typed_attrs_only_expose_java_8_11_but_mapping_has_all(self):
        # Reproduces the exact regression: the SDK types only java8_runtime /
        # java11_runtime, and additional_properties is empty, but the full data is
        # available through the Mapping. The fix must read the Mapping, not just the
        # typed attributes, otherwise Java 17/21/25 are silently dropped.
        aggregate = self._minor('SE', _TypespecContainerSettings(
            {'isAutoUpdate': True, 'runtimes': self.FULL_RUNTIMES},
            java8='JAVA|8-jre8', java11='JAVA|11-java11', is_auto_update=True))
        # Sanity-check the model: typed attrs cover only 8/11, additional_properties empty.
        self.assertEqual(aggregate.stack_settings.linux_container_settings.additional_properties, [])
        stack = self._java_se_stack([aggregate] + self._patch_minors())
        self.assertEqual(self._java_se_configs(stack), self.EXPECTED_CONFIGS)

    def test_runtimes_array_entries_flagged_auto_update(self):
        # Entries derived from the aggregate must be flagged auto-update so they
        # survive the table filter that drops non-auto-update java rows.
        aggregate = self._minor('SE', _TypespecContainerSettings(
            {'isAutoUpdate': True, 'runtimes': self.FULL_RUNTIMES}, is_auto_update=True))
        stack = self._java_se_stack([aggregate] + self._patch_minors())
        helper = self._new_helper()
        helper._parse_raw_stacks([stack])
        java_runtimes = [s for s in helper._stacks if s.display_name in self.EXPECTED]
        self.assertEqual({s.display_name for s in java_runtimes}, self.EXPECTED)
        self.assertTrue(all(s.is_auto_update for s in java_runtimes))

    def test_get_container_settings_data_reads_mapping(self):
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper
        settings = _TypespecContainerSettings(
            {'isAutoUpdate': True, 'java25Runtime': 'JAVA|25-java25', 'runtimes': self.FULL_RUNTIMES},
            java8='JAVA|8-jre8', java11='JAVA|11-java11', is_auto_update=True)
        data = _StackRuntimeHelper._get_container_settings_data(settings)
        self.assertTrue(data.get('isAutoUpdate'))
        self.assertEqual(data.get('java25Runtime'), 'JAVA|25-java25')
        self.assertEqual(len(data.get('runtimes')), 5)

    def test_get_java_runtimes_from_container_settings_reads_mapping(self):
        from azure.cli.command_modules.appservice.custom import _StackRuntimeHelper
        settings = _TypespecContainerSettings(
            {'isAutoUpdate': True, 'runtimes': self.FULL_RUNTIMES},
            java8='JAVA|8-jre8', java11='JAVA|11-java11', is_auto_update=True)
        runtimes = _StackRuntimeHelper._get_java_runtimes_from_container_settings(settings)
        self.assertEqual({name for name, _, _ in runtimes}, self.EXPECTED)
        self.assertTrue(all(is_auto for _, _, is_auto in runtimes))

class TestSlotConfigurationFromSourceStorageMounts(unittest.TestCase):
 
     @staticmethod
     def _mount(access_key=None):
         from azure.mgmt.web.models import AzureStorageInfoValue
         return AzureStorageInfoValue(type='AzureFiles', account_name='myaccount', share_name='myshare',
                                      access_key=access_key, mount_path='/mnt/data')
 
     def _run(self, configuration_source, stored_mounts):
         from azure.mgmt.web.models import SiteConfig
         from azure.cli.command_modules.appservice.custom import update_slot_configuration_from_source
 
         site_config = SiteConfig(azure_storage_accounts={'data': self._mount()})
         calls = []
 
         def site_operation(cli_ctx, resource_group_name, name, operation_name, slot=None, *args, **kwargs):
             calls.append((operation_name, slot))
             if operation_name == 'list_azure_storage_accounts':
                 return mock.MagicMock(properties=stored_mounts)
             if operation_name in ('list_application_settings', 'list_connection_strings'):
                 return mock.MagicMock(properties={})
             return None
 
         client = mock.MagicMock()
         client.web_apps.list_slot_configuration_names.return_value = mock.MagicMock(
             app_setting_names=[], connection_string_names=[])
 
         with mock.patch('azure.cli.command_modules.appservice.custom.get_site_configs',
                         return_value=site_config), \
                 mock.patch('azure.cli.command_modules.appservice.custom._generic_site_operation',
                            side_effect=site_operation), \
                 mock.patch('azure.cli.command_modules.appservice.custom._generic_settings_operation'), \
                 mock.patch('azure.cli.command_modules.storage._client_factory.cf_sa_for_keys',
                            side_effect=AssertionError('storage account keys must not be queried')):
             update_slot_configuration_from_source(_get_test_cmd(), client, 'myRG', 'myApp', 'newslot',
                                                   configuration_source=configuration_source)
         return site_config, calls
 
     def test_copies_stored_mount_key_from_production(self):
         site_config, calls = self._run('myApp', {'data': self._mount(access_key='stored-key')})
 
         self.assertEqual(site_config.azure_storage_accounts['data'].access_key, 'stored-key')
         self.assertIn(('list_azure_storage_accounts', None), calls)
         self.assertIn(('update_configuration', 'newslot'), calls)
 
     def test_copies_stored_mount_key_from_source_slot(self):
         site_config, calls = self._run('staging', {'data': self._mount(access_key='stored-key')})
 
         self.assertEqual(site_config.azure_storage_accounts['data'].access_key, 'stored-key')
         self.assertIn(('list_azure_storage_accounts', 'staging'), calls)
 
     def test_leaves_key_unset_when_source_has_no_stored_mount(self):
         site_config, _ = self._run('myApp', {})
 
         self.assertIsNone(site_config.azure_storage_accounts['data'].access_key)

class TestShowWebappRuntimeVersionMocked(unittest.TestCase):
    """Tests for az webapp show-runtime-version."""

    def setUp(self):
        is_linux_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.is_linux_webapp',
            return_value=True)
        client_factory_patch = mock.patch(
            'azure.cli.command_modules.appservice.custom.web_client_factory')
        sub_id_patch = mock.patch(
            'azure.cli.core.commands.client_factory.get_subscription_id',
            return_value='00000000-0000-0000-0000-000000000000')
        cf_webapps_patch = mock.patch(
            'azure.cli.command_modules.appservice.commands.cf_webapps')
        self.is_linux_mock = is_linux_patch.start()
        self.client_factory_mock = client_factory_patch.start()
        sub_id_patch.start()
        cf_webapps_patch.start()
        self.addCleanup(is_linux_patch.stop)
        self.addCleanup(client_factory_patch.stop)
        self.addCleanup(sub_id_patch.stop)
        self.addCleanup(cf_webapps_patch.stop)

        self.mock_cmd = _get_test_cmd()
        self.mock_cmd.cli_ctx.cloud.endpoints.resource_manager = 'https://management.azure.com/'

    @staticmethod
    def _http_error(status_code, text=''):
        from azure.cli.core.azclierror import HTTPError
        resp = mock.MagicMock()
        resp.status_code = status_code
        resp.text = text
        return HTTPError('HTTP {}'.format(status_code), resp)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_show_webapp_runtime_version_success(self, send_raw_request_mock):
        send_raw_request_mock.return_value = mock.MagicMock(
            json=mock.MagicMock(return_value={'runtimeVersion': 'PYTHON-3.12.7'}))

        result = show_webapp_runtime_version(self.mock_cmd, 'myRG', 'myApp')

        self.assertEqual(result, {'runtimeVersion': 'PYTHON-3.12.7'})
        send_raw_request_mock.assert_called_once_with(
            self.mock_cmd.cli_ctx,
            'GET',
            'https://management.azure.com/subscriptions/00000000-0000-0000-0000-000000000000'
            '/resourceGroups/myRG/providers/Microsoft.Web/sites/myApp/runtimeVersion?api-version=2024-11-01')

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_show_webapp_runtime_version_slot(self, send_raw_request_mock):
        send_raw_request_mock.return_value = mock.MagicMock(
            json=mock.MagicMock(return_value={'runtimeVersion': 'NODE-20.18.1'}))

        result = show_webapp_runtime_version(self.mock_cmd, 'myRG', 'myApp', slot='staging')

        self.assertEqual(result, {'runtimeVersion': 'NODE-20.18.1'})
        self.client_factory_mock.return_value.web_apps.get_slot.assert_called_once_with(
            'myRG', 'myApp', 'staging')
        send_raw_request_mock.assert_called_once_with(
            self.mock_cmd.cli_ctx,
            'GET',
            'https://management.azure.com/subscriptions/00000000-0000-0000-0000-000000000000'
            '/resourceGroups/myRG/providers/Microsoft.Web/sites/myApp/slots/staging'
            '/runtimeVersion?api-version=2024-11-01')

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_show_webapp_runtime_version_rejects_windows_webapp(self, send_raw_request_mock):
        self.is_linux_mock.return_value = False

        with self.assertRaises(ArgumentUsageError) as ctx:
            show_webapp_runtime_version(self.mock_cmd, 'myRG', 'myWindowsApp')

        self.assertIn('only supported for Linux web apps', str(ctx.exception))
        send_raw_request_mock.assert_not_called()

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_show_webapp_runtime_version_404_raises_not_found_with_recommendation(self, send_raw_request_mock):
        send_raw_request_mock.side_effect = self._http_error(
            404, 'Runtime version information is not available.')

        with self.assertRaises(ResourceNotFoundError) as ctx:
            show_webapp_runtime_version(self.mock_cmd, 'myRG', 'myCustomContainerApp')

        self.assertIn("not available for web app 'myCustomContainerApp'", str(ctx.exception))
        self.assertTrue(any('Custom container images' in rec for rec in ctx.exception.recommendations))

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_show_webapp_runtime_version_503_raises_response_error(self, send_raw_request_mock):
        send_raw_request_mock.side_effect = self._http_error(
            503, 'Unable to read runtime version information.')

        with self.assertRaises(AzureResponseError) as ctx:
            show_webapp_runtime_version(self.mock_cmd, 'myRG', 'myApp', slot='staging')

        self.assertIn("slot 'staging' of web app 'myApp'", str(ctx.exception))

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_show_webapp_runtime_version_empty_value_raises_not_found(self, send_raw_request_mock):
        send_raw_request_mock.return_value = mock.MagicMock(
            json=mock.MagicMock(return_value={'runtimeVersion': '   '}))

        with self.assertRaises(ResourceNotFoundError):
            show_webapp_runtime_version(self.mock_cmd, 'myRG', 'myApp')

    def test_transform_runtime_version_output(self):
        rows = transform_runtime_version_output({'runtimeVersion': 'PYTHON-3.12.7'})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['RuntimeVersion'], 'PYTHON-3.12.7')
        self.assertEqual(transform_runtime_version_output(None), [])

    def cmd(self, command, expect_failure=False):
        from azure.cli.testsdk.base import ExecutionResult
        from azure.cli.testsdk.reverse_dependency import get_dummy_cli
        return ExecutionResult(get_dummy_cli(), command, expect_failure=expect_failure)

    @mock.patch('azure.cli.command_modules.appservice.custom.send_raw_request')
    def test_show_webapp_runtime_version_cli_invocation(self, send_raw_request_mock):
        send_raw_request_mock.return_value = mock.MagicMock(
            json=mock.MagicMock(return_value={'runtimeVersion': 'PYTHON-3.12.7'}))

        json_res = self.cmd('webapp show-runtime-version -g myRG -n myApp --slot staging')
        self.assertEqual(json_res.get_output_in_json(), {'runtimeVersion': 'PYTHON-3.12.7'})

        table_res = self.cmd('webapp show-runtime-version -g myRG -n myApp -o table')
        self.assertIn('RuntimeVersion', table_res.output)
        self.assertIn('PYTHON-3.12.7', table_res.output)


class TestSetTrafficRoutingMocked(unittest.TestCase):

    def setUp(self):
        self.client = mock.MagicMock()
        self.client.web_apps.get.return_value = mock.MagicMock(
            default_host_name='app-abc-eastus-test-admin-a1b2c3d4e5f6g7h8.eastus-01.azurewebsites.net')
        self.configs = mock.MagicMock()
        module = 'azure.cli.command_modules.appservice.custom.'
        for target, value in (('web_client_factory', self.client), ('get_site_configs', self.configs)):
            patcher = mock.patch(module + target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch(module + '_generic_site_operation')
        self.site_operation = patcher.start()
        self.addCleanup(patcher.stop)

    def test_uses_default_host_name_of_each_slot(self):
        host_names = {
            'group1': 'app-abc-eastus-test-adm-group1-h8g7f6e5d4c3b2a1.eastus-01.azurewebsites.net',
            'group2': 'app-abc-eastus-test-adm-group2-b2c3d4e5f6a7h8g1.eastus-01.azurewebsites.net',
        }
        self.client.web_apps.get_slot.side_effect = \
            lambda _rg, _name, slot: mock.MagicMock(default_host_name=host_names[slot])

        rules = set_traffic_routing(_get_test_cmd(), 'rg', 'app-abc-eastus-test-admin', ['group1=25', 'group2=12.5'])

        self.assertEqual([(r.name, r.action_host_name, r.reroute_percentage) for r in rules],
                         [('group1', host_names['group1'], 25.0), ('group2', host_names['group2'], 12.5)])
        self.site_operation.assert_called_once_with(
            mock.ANY, 'rg', 'app-abc-eastus-test-admin', 'update_configuration', None, self.configs)

    def test_missing_slot_does_not_update_configuration(self):
        self.client.web_apps.get_slot.side_effect = HttpResponseError('slot not found')

        with self.assertRaisesRegex(HttpResponseError, 'slot not found'):
            set_traffic_routing(_get_test_cmd(), 'rg', 'app-abc-eastus-test-admin', ['missing=25'])

        self.site_operation.assert_not_called()


if __name__ == '__main__':
    unittest.main()