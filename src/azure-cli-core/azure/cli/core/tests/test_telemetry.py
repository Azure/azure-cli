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
    def setUp(self):
        from azure.cli.core import telemetry

        self.detect = telemetry._get_coding_agents
        self.rules = telemetry._CODING_AGENT_RULES
        self.empty_value_markers = telemetry._CODING_AGENT_EMPTY_VALUE_MARKERS
        self.label_order = [label for label, _ in self.rules]
        self.presence_markers = [(label, variable) for label, conditions in self.rules
                                 for variable, expected in conditions if expected is None]
        self.exact_markers = [(label, variable, expected) for label, conditions in self.rules
                              for variable, expected in conditions if expected is not None]

    def test_rules_are_consistent(self):
        self.assertEqual(len(self.label_order), len(set(self.label_order)))
        presence_variables = {marker for _, marker in self.presence_markers}
        for marker in self.empty_value_markers:
            self.assertIn(marker, presence_variables)
        for _, _, value in self.exact_markers:
            self.assertEqual(value, value.lower())

    def test_each_rule_reports_its_label_once(self):
        for label, conditions in self.rules:
            with self.subTest(label=label):
                environment = {variable: expected or '1' for variable, expected in conditions}
                self.assertEqual(self.detect(environment), label)

    def test_each_presence_marker_accepts_nonempty_values(self):
        for label, marker in self.presence_markers:
            for value in ('1', '0', 'false', ' \t'):
                with self.subTest(marker=marker, value=value):
                    environment = {marker: value}
                    self.assertEqual(self.detect(environment), label)
                    self.assertEqual(environment, {marker: value})

    def test_empty_value_markers_accept_empty_values(self):
        for label, marker in self.presence_markers:
            if marker in self.empty_value_markers:
                with self.subTest(marker=marker):
                    self.assertEqual(self.detect({marker: ''}), label)

    def test_opencode_ai_marker_requires_nonempty_value(self):
        self.assertEqual(self.detect({'OPENCODE_AI': '1'}), 'opencode')
        self.assertEqual(self.detect({'OPENCODE_AI': ''}), '')

    def test_exact_markers_accept_ascii_case_changes(self):
        for label, marker, value in self.exact_markers:
            for candidate in (value, value.upper(), value.swapcase(), value.title()):
                with self.subTest(marker=marker, value=candidate):
                    self.assertEqual(self.detect({marker: candidate}), label)

    def test_exact_markers_reject_other_padded_and_non_ascii_values(self):
        # Non-ASCII characters that case-fold to ASCII letters
        lookalikes = {'s': '\u017f', 'i': '\u0131', 'k': '\u212a'}
        for _, marker, value in self.exact_markers:
            candidates = ['', '0' if value != '0' else '2', 'false', ' \t', 'unrelated', ' ' + value, value + ' ',
                          '\t' + value + '\n', value + '\u200b', '\uff21' + value[1:]]
            candidates += [value.replace(ascii_char, lookalike, 1)
                           for ascii_char, lookalike in lookalikes.items() if ascii_char in value]
            for candidate in candidates:
                with self.subTest(marker=marker, value=candidate):
                    self.assertEqual(self.detect({marker: candidate}), '')

    def test_missing_empty_and_unrecognized_markers(self):
        empty_markers = {marker: '' for _, marker in self.presence_markers
                         if marker not in self.empty_value_markers}
        empty_markers.update({marker: '' for _, marker, _ in self.exact_markers})
        for environment in ({}, empty_markers, {'UNRECOGNIZED_AGENT': '1'},
                            {'COPILOT_AGENT_SESSION_ID': 'synthetic-auth-session'}):
            with self.subTest(environment=environment):
                self.assertEqual(self.detect(environment), '')

    def test_explicit_mapping_overrides_ambient_environment_and_retains_key_semantics(self):
        label, marker = self.presence_markers[0]
        lowercase_keys = {marker.lower(): '1'}
        lowercase_keys.update({variable.lower(): value for _, variable, value in self.exact_markers})
        with mock.patch.dict(os.environ, {marker: '1'}, clear=True):
            self.assertEqual(self.detect(), label)
            self.assertEqual(self.detect(None), label)
            self.assertEqual(self.detect({}), '')
            self.assertEqual(self.detect(lowercase_keys), '')

    def test_all_matches_are_unique_and_in_rule_order(self):
        environment = {marker: '1' for _, marker in reversed(self.presence_markers)}
        presence_labels = {label for label, _ in self.presence_markers}
        for exact_label, marker, value in self.exact_markers:
            with self.subTest(exact_label=exact_label):
                labels = presence_labels | {exact_label}
                expected = ', '.join(label for label in self.label_order if label in labels)
                self.assertEqual(self.detect(dict(environment, **{marker: value})), expected)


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
        cases = [({variable: expected or '1'}, label)
                 for label, conditions in self.telemetry._CODING_AGENT_RULES
                 for variable, expected in conditions]
        for environment, expected in cases:
            with self.subTest(agent=expected, environment=environment):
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
