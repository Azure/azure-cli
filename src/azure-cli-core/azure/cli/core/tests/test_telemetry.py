# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import configparser
import json
import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import mock


class TestCoreTelemetry(unittest.TestCase):
    def test_suppress_all_exceptions(self):
        self._impl(Exception, 'fallback')
        self._impl(Exception, None)
        self._impl(ImportError, 'fallback_for_import_error')
        self._impl(None, None)

    def _impl(self, exception_to_raise, fallback_return):
        from azure.cli.core.decorators import suppress_all_exceptions

        @suppress_all_exceptions(fallback_return=fallback_return)
        def _error_fn():
            if not exception_to_raise:
                return 'positive result'
            else:
                raise exception_to_raise()

        if not exception_to_raise:
            self.assertEqual(_error_fn(), 'positive result')
        else:
            self.assertEqual(_error_fn(), fallback_return)

    def test_extract_parameters_correctly(self):
        from azure.cli.core.commands import AzCliCommandInvoker
        args = ['vm', 'user', 'update', '-g', 'rg', '-n', 'vm1', '-u', 'user',
                '--ssh-key-value', '-----BEGIN PRIVATE KEY-----']
        self.assertEqual(['-g', '-n', '-u', '--ssh-key-value'], AzCliCommandInvoker._extract_parameter_names(args))

        args = ['vm', 'create', '--resource-group-name', 'rg', '--name', 'vm1', '--image', 'centos']
        self.assertEqual(['--resource-group-name', '--name', '--image'], AzCliCommandInvoker._extract_parameter_names(args))

        args = ['vm', 'show', '-g', 'rg', '--name', 'vm1', '-d', '--debug']
        self.assertEqual(['-g', '--name', '-d', '--debug'], AzCliCommandInvoker._extract_parameter_names(args))

    def test_cloud_forbid_telemetry(self):
        from unittest import mock
        from azure.cli.core import telemetry
        from azure.cli.core.mock import DummyCli
        from knack.completion import ARGCOMPLETE_ENV_NAME

        az_cli = DummyCli()
        telemetry.set_application(az_cli, ARGCOMPLETE_ENV_NAME)
        # mock user turns off telemetry
        with mock.patch('knack.config.CLIConfig.getboolean', return_value=False):
            self.assertFalse(telemetry.is_telemetry_enabled())
        # mock user turns on telemetry
        with mock.patch('knack.config.CLIConfig.getboolean', return_value=True):
            self.assertTrue(telemetry.is_telemetry_enabled())
            # mock to add current cloud name in CLOUDS_FORBIDDING_TELEMETRY
            with mock.patch('azure.cli.core.cloud.CLOUDS_FORBIDDING_TELEMETRY', [az_cli.cloud.name]):
                self.assertFalse(telemetry.is_telemetry_enabled())

    @mock.patch('azure.cli.core.util.get_az_version_string')
    def test_show_version_sets_telemetry_params(self, mock_get_version):
        """Test show_version telemetry state is same regardless of available updates."""
        from azure.cli.core.mock import DummyCli
        from azure.cli.core import telemetry
        from knack.completion import ARGCOMPLETE_ENV_NAME

        mock_get_version.return_value = ("azure-cli 2.80.0", ["core", "extension1"])

        telemetry.start()

        cli = DummyCli()
        telemetry.set_application(cli, ARGCOMPLETE_ENV_NAME)

        cli.show_version()

        session = telemetry._session
        self.assertEqual(session.command, "")
        self.assertEqual(session.parameters, ["--version"])
        self.assertIsNone(session.raw_command)


class TestCodingAgentDetection(unittest.TestCase):
    PRESENCE_RULES = (
        ('cowork', ('CLAUDE_CODE_IS_COWORK',)),
        ('claude', ('CLAUDECODE', 'CLAUDE_CODE', 'CLAUDE_CODE_ENTRYPOINT')),
        ('cursor', ('CURSOR_EDITOR', 'CURSOR_AI', 'CURSOR_TRACE_ID', 'CURSOR_AGENT')),
        ('gemini', ('GEMINI_CLI',)),
        ('copilot-cli', ('GITHUB_COPILOT_CLI_MODE', 'GH_COPILOT_WORKING_DIRECTORY',
                         'COPILOT_CLI', 'COPILOT_MODEL', 'COPILOT_ALLOW_ALL', 'COPILOT_GITHUB_TOKEN')),
        ('copilot-vscode', ('COPILOT_AGENT',)),
        ('codex', ('CODEX_CLI', 'CODEX_SANDBOX', 'CODEX_CI', 'CODEX_THREAD_ID')),
        ('amp', ('AMP_HOME',)),
        ('qwen', ('QWEN_CODE',)),
        ('droid', ('DROID_CLI',)),
        ('opencode', ('OPENCODE',)),
        ('zed', ('ZED_ENVIRONMENT', 'ZED_TERM')),
        ('kimi', ('KIMI_CLI',)),
        ('goose', ('GOOSE_TERMINAL', 'GOOSE_PROVIDER')),
        ('cline', ('CLINE_TASK_ID',)),
        ('roo', ('ROO_CODE_TASK_ID',)),
        ('windsurf', ('WINDSURF_SESSION',)),
        ('replit', ('REPL_ID',)),
        ('augment', ('AUGMENT_AGENT',)),
        ('antigravity', ('ANTIGRAVITY_AGENT',)),
        ('generic_agent', ('AGENT_CLI',)),
    )
    EXACT_RULES = (
        ('copilot-app', 'AI_AGENT', 'github_copilot_app_agent'),
        ('copilot-vscode', 'AI_AGENT', 'github_copilot_vscode_agent'),
        ('aider', 'OR_APP_NAME', 'Aider'),
        ('plandex', 'OR_APP_NAME', 'plandex'),
        ('openhands', 'OR_APP_NAME', 'OpenHands'),
    )
    LABEL_ORDER = (
        'cowork', 'claude', 'cursor', 'gemini', 'copilot-cli', 'copilot-app', 'copilot-vscode',
        'codex', 'aider', 'plandex', 'amp', 'qwen', 'droid', 'opencode', 'zed', 'kimi',
        'openhands', 'goose', 'cline', 'roo', 'windsurf', 'replit', 'augment', 'antigravity',
        'generic_agent',
    )

    def test_each_presence_marker_accepts_nonempty_values(self):
        from azure.cli.core.telemetry import _get_coding_agents

        for label, markers in self.PRESENCE_RULES:
            for marker in markers:
                for value in ('1', '0', 'false', ' \t'):
                    with self.subTest(marker=marker, value=value):
                        environment = {marker: value}
                        self.assertEqual(_get_coding_agents(environment), label)
                        self.assertEqual(environment, {marker: value})

    def test_exact_markers_accept_ascii_case_changes(self):
        from azure.cli.core.telemetry import _get_coding_agents

        for label, marker, value in self.EXACT_RULES:
            for candidate in (value, value.upper(), value.swapcase()):
                with self.subTest(marker=marker, value=candidate):
                    self.assertEqual(_get_coding_agents({marker: candidate}), label)

    def test_exact_markers_reject_other_padded_and_non_ascii_values(self):
        from azure.cli.core.telemetry import _get_coding_agents

        for _, marker, value in self.EXACT_RULES:
            for candidate in ('', '0', 'false', ' \t', 'unrelated', ' ' + value, value + ' ',
                              '\t' + value + '\n', value + '\u200b', '\uff21' + value[1:]):
                with self.subTest(marker=marker, value=candidate):
                    self.assertEqual(_get_coding_agents({marker: candidate}), '')
        for marker, candidate in (
                ('AI_AGENT', 'github_copilot_v\u017fcode_agent'),
                ('AI_AGENT', 'github_cop\u0131lot_app_agent'),
                ('OR_APP_NAME', 'A\u0131der'),
                ('OR_APP_NAME', 'OpenHand\u017f')):
            with self.subTest(marker=marker, value=candidate):
                self.assertEqual(_get_coding_agents({marker: candidate}), '')

    def test_missing_empty_and_unrecognized_markers(self):
        from azure.cli.core.telemetry import _get_coding_agents

        empty_markers = {marker: '' for _, markers in self.PRESENCE_RULES for marker in markers}
        empty_markers.update({marker: '' for _, marker, _ in self.EXACT_RULES})
        for environment in ({}, empty_markers, {'UNRECOGNIZED_AGENT': '1'},
                            {'COPILOT_AGENT_SESSION_ID': 'synthetic-auth-session'}):
            with self.subTest(environment=environment):
                self.assertEqual(_get_coding_agents(environment), '')

    def test_explicit_mapping_overrides_ambient_environment_and_retains_key_semantics(self):
        from azure.cli.core.telemetry import _get_coding_agents

        with mock.patch.dict(os.environ, {'COPILOT_CLI': '1'}, clear=True):
            self.assertEqual(_get_coding_agents(), 'copilot-cli')
            self.assertEqual(_get_coding_agents(None), 'copilot-cli')
            self.assertEqual(_get_coding_agents({}), '')
            self.assertEqual(_get_coding_agents({'claudecode': '1', 'ai_agent': 'github_copilot_app_agent'}), '')

    def test_all_matches_are_unique_and_in_baseline_order(self):
        from azure.cli.core.telemetry import _get_coding_agents

        environment = {marker: '1' for _, markers in reversed(self.PRESENCE_RULES)
                       for marker in reversed(markers)}
        for exact_label, marker, value in self.EXACT_RULES:
            with self.subTest(exact_label=exact_label):
                markers = dict(environment, **{marker: value})
                labels = {label for label, _ in self.PRESENCE_RULES} | {exact_label}
                expected = ', '.join(label for label in self.LABEL_ORDER if label in labels)
                self.assertEqual(_get_coding_agents(markers), expected)
        self.assertEqual(_get_coding_agents({
            'AI_AGENT': 'github_copilot_vscode_agent', 'COPILOT_AGENT': '1'
        }), 'copilot-vscode')

    def test_opencode_uses_only_dotnet_baseline_marker(self):
        from azure.cli.core.telemetry import _get_coding_agents

        for value in ('', '1', 'synthetic-pid'):
            with self.subTest(value=value):
                environment = {'OPENCODE_AI': value, 'OPENCODE_PID': value}
                self.assertEqual(_get_coding_agents(environment), '')
                environment['OPENCODE'] = ''
                self.assertEqual(_get_coding_agents(environment), '')
                environment['OPENCODE'] = '0'
                self.assertEqual(_get_coding_agents(environment), 'opencode')


class TestCodingAgentTelemetry(unittest.TestCase):
    def setUp(self):
        from azure.cli.core import telemetry

        self.telemetry = telemetry
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(mock.patch.dict(os.environ, {}, clear=True))
        # Both delivery entry points import save locally, including the synchronous dedicated-key path.
        self.save = self.patches.enter_context(mock.patch('azure.cli.telemetry.save'))
        self.patches.enter_context(mock.patch('azure.cli.core._environment.get_config_dir',
                                              return_value=r'C:\synthetic-telemetry-config'))
        self.config = configparser.ConfigParser()
        self.config.read_dict({
            'core': {'collect_telemetry': 'true', 'output': 'json'},
            'clients': {'show_secrets_warning': 'false'},
            'cloud': {'name': 'AzureCloud'},
        })
        application = SimpleNamespace(
            config=self.config, cloud=SimpleNamespace(name='AzureCloud'),
            data={'headers': {'x-ms-client-request-id': 'synthetic-request-id'}})
        self.session = telemetry.TelemetrySession(correlation_id='synthetic-correlation', application=application)
        self.session.event_id = 'synthetic-event'
        self.session.instrumentation_key = {'synthetic-instrumentation-key'}
        self.session.command = 'vm show'
        self.session.parameters = ['--name', '--resource-group']
        self.session.output_type = 'json'
        self.session.result = 'Success'
        self.session.user_agent = 'synthetic-user-agent'
        profile = mock.Mock()
        profile.get_installation_id.return_value = 'synthetic-installation'
        profile.get_current_account_user.return_value = 'synthetic-user'
        profile.get_subscription_id.return_value = 'synthetic-subscription'
        self.patches.enter_context(mock.patch.multiple(
            telemetry, _session=self.session,
            _get_config=mock.Mock(return_value=self.config),
            _get_profile=mock.Mock(return_value=profile),
            _get_core_version=mock.Mock(return_value='synthetic-core-version'),
            _get_hash_mac_address=mock.Mock(return_value='synthetic-mac-hash'),
            _get_hash_machine_id=mock.Mock(return_value='synthetic-machine'),
            _get_device_id=mock.Mock(return_value='synthetic-device'),
            _get_session_id=mock.Mock(return_value='synthetic-terminal-session')))

    def _command_and_fault_payload(self):
        self.session.events.clear()
        self.session.exceptions.clear()
        self.session.add_exception(ValueError('synthetic-fault'), 'synthetic-fault')
        payload = self.session.generate_payload()
        self.assertIsInstance(payload, str)
        events = json.loads(payload)['synthetic-instrumentation-key']
        self.assertEqual([event['name'] for event in events], ['azurecli/command', 'azurecli/fault'])
        return payload, events

    def _assert_existing_properties(self, events, auth_session, expected_agentic_session):
        prefix = self.telemetry.AZURE_CLI_PREFIX
        for event in events:
            properties = event['properties']
            self.assertEqual(properties[prefix + 'CoreVersion'], 'synthetic-core-version')
            self.assertEqual(properties[prefix + 'UserAgent'], 'synthetic-user-agent')
            self.assertEqual(properties[prefix + 'AgenticSession'], str(expected_agentic_session))
            self.assertEqual(properties[prefix + 'Params'], '--name,--resource-group')
            self.assertEqual(properties[prefix + 'DefaultOutputType'], 'json')
            self.assertEqual(properties[prefix + 'ClientRequestId'], 'synthetic-request-id')
            self.assertEqual(properties['Reserved.SessionId'], 'synthetic-terminal-session')
        self.assertEqual(events[0]['properties']['Reserved.DataModel.Action.Result'], 'Success')
        self.assertEqual(events[1]['properties']['Reserved.DataModel.Fault.TypeString'], 'ValueError')
        self.assertIs(self.session.agentic_session, auth_session)
        self.assertEqual(self.session.parameters, ['--name', '--resource-group'])

    def test_serialized_command_and_fault_emit_only_labels_and_preserve_auth_state(self):
        environment = {
            'COPILOT_GITHUB_TOKEN': 'synthetic-secret-token',
            'GH_COPILOT_WORKING_DIRECTORY': r'C:\synthetic-private-worktree',
            'CODEX_THREAD_ID': 'synthetic-private-thread',
            'COPILOT_AGENT_SESSION_ID': 'synthetic-private-auth-session',
            'AZURE_CLI_TEST_MARKER': 'synthetic-private-env-value',
        }
        with mock.patch.dict(os.environ, environment, clear=True):
            for agentic_session in (False, True):
                with self.subTest(agentic_session=agentic_session):
                    self.session.agentic_session = agentic_session
                    with mock.patch.object(self.telemetry, '_get_coding_agents',
                                           wraps=self.telemetry._get_coding_agents) as detector:
                        payload, events = self._command_and_fault_payload()
                    detector.assert_called_once_with()
                    self._assert_existing_properties(events, agentic_session, True)
                    for event in events:
                        properties = event['properties']
                        self.assertEqual(properties[self.telemetry.AZURE_CLI_PREFIX + 'CodingAgent'],
                                         'copilot-cli, codex')
                        self.assertEqual(properties[self.telemetry.AZURE_CLI_PREFIX + 'EnvironmentVariables'],
                                         '[_AZURE_CLI_TEST_MARKER_]')
                    for value in ('synthetic-secret-token', 'synthetic-private-worktree',
                                  'synthetic-private-thread', 'synthetic-private-auth-session',
                                  'synthetic-private-env-value'):
                        self.assertNotIn(value, payload)

    def test_serialized_property_is_empty_without_markers_even_with_agentic_auth(self):
        for environment in ({}, {'COPILOT_CLI': '', 'AI_AGENT': ''},
                            {'COPILOT_AGENT_SESSION_ID': 'synthetic-auth-only-session'}):
            for agentic_session in (False, True):
                with self.subTest(environment=environment, agentic_session=agentic_session):
                    self.session.agentic_session = agentic_session
                    with mock.patch.dict(os.environ, environment, clear=True):
                        payload, events = self._command_and_fault_payload()
                    self._assert_existing_properties(events, agentic_session, agentic_session)
                    for event in events:
                        self.assertEqual(event['properties'][self.telemetry.AZURE_CLI_PREFIX + 'CodingAgent'], '')
                    self.assertNotIn('synthetic-auth-only-session', payload)

    def test_detector_failure_omits_only_new_property(self):
        for agentic_session in (False, True):
            with self.subTest(agentic_session=agentic_session):
                self.session.agentic_session = agentic_session
                with mock.patch.object(self.telemetry, '_get_coding_agents',
                                       side_effect=RuntimeError('synthetic detector failure')) as detector:
                    _, events = self._command_and_fault_payload()
                detector.assert_called_once_with()
                self._assert_existing_properties(events, agentic_session, agentic_session)
                for event in events:
                    self.assertNotIn(self.telemetry.AZURE_CLI_PREFIX + 'CodingAgent', event['properties'])

    def test_detected_agents_set_flag_without_authentication(self):
        cases = [({markers[0]: '1'}, label)
                 for label, markers in TestCodingAgentDetection.PRESENCE_RULES]
        cases.extend(({marker: value}, label)
                     for label, marker, value in TestCodingAgentDetection.EXACT_RULES)
        for environment, expected in cases:
            with self.subTest(agent=expected):
                with mock.patch.dict(os.environ, environment, clear=True):
                    _, events = self._command_and_fault_payload()
                self._assert_existing_properties(events, False, True)
                for event in events:
                    self.assertEqual(event['properties'][self.telemetry.AZURE_CLI_PREFIX + 'CodingAgent'],
                                     expected)

    def test_successive_payloads_recheck_environment_without_caching(self):
        prefix = self.telemetry.AZURE_CLI_PREFIX
        for environment, expected in (({'CLAUDECODE': '1'}, 'claude'),
                                      ({'CODEX_CLI': '1'}, 'codex'), ({}, '')):
            with self.subTest(environment=environment):
                with mock.patch.dict(os.environ, environment, clear=True):
                    self.session.events.clear()
                    payload = self.session.generate_payload()
                events = json.loads(payload)['synthetic-instrumentation-key']
                self.assertEqual(len(events), 1)
                properties = events[0]['properties']
                self.assertEqual(properties[prefix + 'CodingAgent'], expected)
                self.assertEqual(properties[prefix + 'AgenticSession'], 'True' if expected else 'False')
                self.assertIs(self.session.agentic_session, False)

    def test_custom_events_and_suppressed_generation_do_not_add_detection(self):
        self.telemetry.add_extension_event('synthetic-extension', {'custom': 'extension'},
                                           instrumentation_key='synthetic-instrumentation-key')
        self.telemetry.add_interactive_event({'custom': 'interactive'},
                                             instrumentation_key='synthetic-instrumentation-key')
        original_events = json.loads(json.dumps(self.session.events))
        self.telemetry.suppress_new_events()
        with mock.patch.dict(os.environ, {'COPILOT_CLI': '1'}, clear=True), \
                mock.patch.object(self.telemetry, '_get_coding_agents') as detector:
            payload = self.session.generate_payload()
        detector.assert_not_called()
        self.assertEqual(json.loads(payload), original_events)
        self.telemetry.suppress_new_events(unsuppress=True)
        with mock.patch.dict(os.environ, {'COPILOT_CLI': '1'}, clear=True):
            events = json.loads(self.session.generate_payload())['synthetic-instrumentation-key']
        self.assertEqual(events[:2], original_events['synthetic-instrumentation-key'])
        self.assertEqual(events[2]['name'], 'azurecli/command')
        self.assertEqual(events[2]['properties'][self.telemetry.AZURE_CLI_PREFIX + 'CodingAgent'], 'copilot-cli')

    def test_consent_and_cloud_gates_skip_save_payload_and_detection(self):
        from azure.cli.core.cloud import CLOUDS_FORBIDDING_TELEMETRY

        cases = [(False, 'AzureCloud')] + [(True, name) for name in CLOUDS_FORBIDDING_TELEMETRY]
        for entry_point in (self.telemetry.conclude, self.telemetry.flush):
            for enabled, cloud_name in cases:
                with self.subTest(entry_point=entry_point.__name__, enabled=enabled, cloud=cloud_name):
                    self.config.set('core', 'collect_telemetry', str(enabled))
                    self.config.set('cloud', 'name', cloud_name)
                    self.session.application.cloud.name = cloud_name
                    self.save.reset_mock()
                    with mock.patch.dict(os.environ, {'COPILOT_CLI': '1'}, clear=True), \
                            mock.patch.object(self.session, 'generate_payload') as generate, \
                            mock.patch.object(self.telemetry, '_get_coding_agents') as detector:
                        entry_point()
                    self.save.assert_not_called()
                    generate.assert_not_called()
                    detector.assert_not_called()

    def test_allowed_conclude_and_flush_reach_only_mocked_save(self):
        for entry_point in (self.telemetry.conclude, self.telemetry.flush):
            with self.subTest(entry_point=entry_point.__name__):
                self.save.reset_mock()
                with mock.patch.dict(os.environ, {'COPILOT_CLI': '1'}, clear=True), \
                        mock.patch.object(self.session, 'generate_payload',
                                          wraps=self.session.generate_payload) as generate, \
                        mock.patch.object(self.telemetry, '_get_coding_agents',
                                          wraps=self.telemetry._get_coding_agents) as detector:
                    entry_point()
                generate.assert_called_once_with()
                detector.assert_called_once_with()
                self.save.assert_called_once()
                config_dir, payload = self.save.call_args.args
                self.assertEqual(config_dir, r'C:\synthetic-telemetry-config')
                events = json.loads(payload)['synthetic-instrumentation-key']
                self.assertTrue(events)
                self.assertEqual(events[-1]['properties'][self.telemetry.AZURE_CLI_PREFIX + 'CodingAgent'],
                                 'copilot-cli')
                self.assertEqual(events[-1]['properties'][self.telemetry.AZURE_CLI_PREFIX + 'AgenticSession'],
                                 'True')
                self.session.events.clear()
