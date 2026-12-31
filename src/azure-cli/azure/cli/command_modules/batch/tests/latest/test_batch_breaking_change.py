# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import argparse
import io
import json
import os
import runpy
import unittest
from unittest import mock

from azure.batch._operations._patch import BatchClientOperationsMixin
from azure.cli.command_modules.batch import _client_factory
from azure.cli.command_modules.batch._validators import validate_retained_data_option
from azure.cli.core.breaking_change import AzCLILogicChange, ExactVersion, upcoming_breaking_changes
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.mgmt.batch.models import Application

from .batch_preparers import mock_auto_storage_check

# Printed when '--allow-updates' or '--mi-system-assigned' gets a value other than 'true'
TRUE_FALSE_MESSAGES = {
    'batch application set':
        "'--allow-updates false' will stop package versions from being overwritten in 2.100.0. From then on, only "
        "'true' or 'false' (any letter case) will be accepted, and '--allow-updates' alone will mean 'true'. Today "
        "any value except an empty one lets package versions be overwritten, even 'false'. To keep allowing "
        "overwrites, use 'true' before 2.100.0 (June 2027).",
    'batch account create':
        "'--mi-system-assigned false' will create the account without a system-assigned identity in 2.100.0. From "
        "then on, only 'true' or 'false' (any letter case) will be accepted, and '--mi-system-assigned' alone will "
        "mean 'true'. Today any value except an empty one gives the account a system-assigned identity, even "
        "'false', unless a user-assigned identity is also given. To keep getting a system-assigned identity, use "
        "'true' before 2.100.0 (June 2027).",
}


class TestBatchBreakingChange(unittest.TestCase):

    def test_batch_preannouncements(self):
        with mock.patch.dict(upcoming_breaking_changes, clear=True):
            module = runpy.run_module('azure.cli.command_modules.batch._breaking_change')
            self.assertEqual(module['TARGET_VERSION'], '2.100.0')
            self.assertEqual(sorted(upcoming_breaking_changes), [
                'batch account create.truefalse',
                'batch application set.truefalse',
                'batch node delete.retaineddata',
                'batch node reboot.retaineddata',
                'batch pool resize.retaineddata',
                'batch pool usage-metrics list'])
            for name, changes in upcoming_breaking_changes.items():
                self.assertEqual(len(changes), 1)
                # A fixed version number: the default report skips date targets, and the next window can move
                self.assertIsInstance(changes[0].target_version, ExactVersion)
                self.assertEqual(changes[0].target_version.version(), '2.100.0')
                if not name.endswith('.truefalse'):
                    self.assertIn('will be removed in 2.100.0 (June 2027)', changes[0].message)
            for command, message in TRUE_FALSE_MESSAGES.items():
                logic_change = upcoming_breaking_changes[f'{command}.truefalse'][0]
                self.assertIsInstance(logic_change, AzCLILogicChange)
                self.assertEqual(logic_change.message, message)


class TestBatchRetainedDataWarning(unittest.TestCase):
    """Run the commands that accept 'retaineddata' with the SDK calls mocked, so nothing is sent to the service."""

    ACCOUNT_ARGS = ['--account-name', 'clibatch', '--account-key', 'BatchAccountKey',
                    '--account-endpoint', 'https://clibatch.eastus.batch.azure.com']
    # SDK operation: (command line, option that accepts 'retaineddata')
    COMMANDS = {
        'resize_pool': (['batch', 'pool', 'resize', '--pool-id', 'mypool', '--target-dedicated-nodes', '1'],
                        '--node-deallocation-option'),
        'remove_nodes': (['batch', 'node', 'delete', '--pool-id', 'mypool', '--node-list', 'node1'],
                         '--node-deallocation-option'),
        'reboot_node': (['batch', 'node', 'reboot', '--pool-id', 'mypool', '--node-id', 'node1'],
                        '--node-reboot-option'),
    }
    # SDK operation: (command line for --json-file, JSON body without the value, JSON name of the value)
    JSON_COMMANDS = {
        'remove_nodes': (['batch', 'node', 'delete', '--pool-id', 'mypool'], {'nodeList': ['node1']},
                         'nodeDeallocationOption'),
        'reboot_node': (['batch', 'node', 'reboot', '--pool-id', 'mypool', '--node-id', 'node1'], {},
                        'nodeRebootOption'),
    }
    LOGGER = 'cli.azure.cli.command_modules.batch._validators'

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environ_patch = mock.patch.dict(os.environ, environ, clear=True)
        environ_patch.start()
        self.addCleanup(environ_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

        self.operations = {}
        for name in self.COMMANDS:
            # The CLI builds the command's arguments from the SDK method's docstring, so the mock keeps it
            docstring = getattr(BatchClientOperationsMixin, name).__doc__
            operation_patch = mock.patch.object(BatchClientOperationsMixin, name, autospec=True, return_value=None)
            self.operations[name] = operation_patch.start()
            self.addCleanup(operation_patch.stop)
            self.operations[name].__doc__ = docstring

    def _invoke(self, operation, args):
        self.operations[operation].reset_mock()
        self.assertEqual(self.cli.invoke(args + self.ACCOUNT_ARGS, out_file=io.StringIO()), 0)
        self.operations[operation].assert_called_once()

    def _json_file(self, name, content):
        # In the test's own config folder, which is removed after the test
        path = os.path.join(self.cli.config.config_dir, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_batch_retained_data_warning(self):
        for operation, (args, option) in self.COMMANDS.items():
            for value in ['retaineddata', 'RetainedData']:
                with self.subTest(command=' '.join(args[:3]), value=value):
                    with self.assertLogs(self.LOGGER, 'WARNING') as logs:
                        self._invoke(operation, args + [option, value])
                    self.assertEqual(len(logs.records), 1)
                    self.assertIn(f"The value 'retaineddata' of '{option}' has been deprecated and will be removed",
                                  logs.records[0].getMessage())

    def test_batch_other_values_no_warning(self):
        for operation, (args, option) in self.COMMANDS.items():
            for extra_args in [[option, 'requeue'], [option, 'terminate'], [option, 'taskcompletion'], []]:
                with self.subTest(command=' '.join(args[:3]), args=extra_args):
                    with self.assertNoLogs(self.LOGGER, 'WARNING'):
                        self._invoke(operation, args + extra_args)

    def test_batch_retained_data_json_file_warning(self):
        for operation, (args, body, key) in self.JSON_COMMANDS.items():
            option = self.COMMANDS[operation][1]
            for value in ['retaineddata', 'RetainedData']:
                with self.subTest(command=' '.join(args[:3]), value=value):
                    json_file = self._json_file('body.json', json.dumps(dict(body, **{key: value})))
                    with self.assertLogs(self.LOGGER, 'WARNING') as logs:
                        self._invoke(operation, args + ['--json-file', json_file])
                    self.assertEqual(len(logs.records), 1)
                    self.assertIn(f"The value 'retaineddata' of '{option}' has been deprecated and will be removed",
                                  logs.records[0].getMessage())

    def test_batch_other_values_json_file_no_warning(self):
        for operation, (args, body, key) in self.JSON_COMMANDS.items():
            for value in ['requeue', 'terminate', 'taskcompletion', None]:
                with self.subTest(command=' '.join(args[:3]), value=value):
                    json_file = self._json_file('body.json', json.dumps(dict(body, **{key: value}) if value else body))
                    with self.assertNoLogs(self.LOGGER, 'WARNING'):
                        self._invoke(operation, args + ['--json-file', json_file])

    def test_batch_json_file_is_read_once(self):
        # A pipe, such as /dev/stdin or bash's <(...), is empty when it's read again
        for operation, (args, body, key) in self.JSON_COMMANDS.items():
            for value, check_logs in [('retaineddata', self.assertLogs), ('requeue', self.assertNoLogs)]:
                with self.subTest(command=' '.join(args[:3]), value=value):
                    content = dict(body, **{key: value})
                    with mock.patch('azure.cli.core.util.read_file_content',
                                    side_effect=[json.dumps(content), '']) as read_file, \
                            check_logs(self.LOGGER, 'WARNING'):
                        self._invoke(operation, args + ['--json-file', '/dev/stdin'])
                    read_file.assert_called_once()
                    self.assertIn(content, self.operations[operation].call_args.kwargs.values())

    def test_batch_retained_data_option_and_json_file(self):
        # --json-file can't be combined with the option: one warning, then the usual error
        for operation, (args, body, key) in self.JSON_COMMANDS.items():
            option = self.COMMANDS[operation][1]
            json_file = self._json_file('body.json', json.dumps(dict(body, **{key: 'retaineddata'})))
            with self.subTest(command=' '.join(args[:3])):
                self.operations[operation].reset_mock()
                with self.assertLogs('cli', 'WARNING') as logs, self.assertRaises(SystemExit) as ex:
                    self.cli.invoke(args + [option, 'retaineddata', '--json-file', json_file] + self.ACCOUNT_ARGS,
                                    out_file=io.StringIO())
                self.assertEqual(ex.exception.code, 2)
                self.assertEqual([record.name for record in logs.records],
                                 [self.LOGGER, 'cli.azure.cli.core.azclierror'])
                self.operations[operation].assert_not_called()

    def test_batch_unreadable_json_file(self):
        # The usual --json-file errors: exit code 2 for a missing file, 1 for invalid JSON
        missing = os.path.join(self.cli.config.config_dir, 'missing.json')
        invalid = self._json_file('invalid.json', '{"nodeRebootOption": ')
        cases = [(missing, 2, 'Cannot access JSON request file: ' + missing),
                 (invalid, 1, f"Failed to parse file '{invalid}' with exception:")]
        for operation, (args, _, _) in self.JSON_COMMANDS.items():
            for json_file, exit_code, error in cases:
                with self.subTest(command=' '.join(args[:3]), json_file=os.path.basename(json_file)):
                    self.operations[operation].reset_mock()
                    with self.assertNoLogs(self.LOGGER, 'WARNING'), \
                            self.assertLogs('cli.azure.cli.core.azclierror', 'ERROR') as logs:
                        try:
                            code = self.cli.invoke(args + ['--json-file', json_file] + self.ACCOUNT_ARGS,
                                                   out_file=io.StringIO())
                        except SystemExit as ex:
                            code = ex.code
                    self.assertEqual(code, exit_code)
                    self.assertTrue(logs.records[0].getMessage().startswith(error))
                    self.operations[operation].assert_not_called()

    def test_batch_retained_data_loaded_json_body(self):
        namespace = argparse.Namespace(command='batch node reboot', node_reboot_option=None,
                                       json_file={'nodeRebootOption': 'retaineddata'})
        with self.assertLogs(self.LOGGER, 'WARNING') as logs:
            validate_retained_data_option(namespace)
        self.assertEqual(len(logs.records), 1)


class TestBatchTrueFalseWarning(unittest.TestCase):
    """Run `batch application set --allow-updates` and `batch account create --mi-system-assigned` with their
    management clients mocked, so nothing is sent to the service. A value other than 'true' prints the
    pre-announcement, and the request stays as it is today: any value except an empty one means true."""

    LOGGER = 'cli.azure.cli.command_modules.batch._validators'
    # (value that prints the pre-announcement, whether today's request treats it as true)
    WARNED_VALUES = [('false', True), ('False', True), ('FALSE', True), ('no', True), ('0', True), ('yes', True),
                     ('1', True), ('', False)]

    def setUp(self):
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        self.client = mock.Mock()
        self.client.update.return_value = Application()
        for factory in ['mgmt_application_client_factory', 'mgmt_batch_account_client_factory']:
            factory_patch = mock.patch.object(_client_factory, factory, return_value=self.client)
            factory_patch.start()
            self.addCleanup(factory_patch.stop)
        # The application commands' validator reads the account to check that it has auto-storage
        mock_auto_storage_check(self)

    def _sent(self, args, operation):
        """Run the command and return the body it sends with the given client operation."""
        getattr(self.client, operation).reset_mock()
        self.assertEqual(self.cli.invoke(args, out_file=io.StringIO()), 0)
        getattr(self.client, operation).assert_called_once()
        return getattr(self.client, operation).call_args.kwargs['parameters'].as_dict()

    def _application_set(self, extra_args):
        return self._sent(['batch', 'application', 'set', '-g', 'rg', '-n', 'acc', '--application-name', 'app']
                          + extra_args, 'update')

    def _account_create(self, extra_args):
        return self._sent(['batch', 'account', 'create', '-g', 'rg', '-n', 'acc', '-l', 'eastus', '--no-wait']
                          + extra_args, 'begin_create')

    def test_batch_application_set_allow_updates_warning(self):
        for value, today in self.WARNED_VALUES:
            with self.subTest(value=value):
                with self.assertLogs(self.LOGGER, 'WARNING') as logs:
                    body = self._application_set([f'--allow-updates={value}'])
                self.assertEqual([record.getMessage() for record in logs.records],
                                 [TRUE_FALSE_MESSAGES['batch application set']])
                self.assertEqual(body, {'properties': {'allowUpdates': today}})

    def test_batch_account_create_mi_system_assigned_warning(self):
        for value, today in self.WARNED_VALUES:
            with self.subTest(value=value):
                with self.assertLogs(self.LOGGER, 'WARNING') as logs:
                    body = self._account_create([f'--mi-system-assigned={value}'])
                self.assertEqual([record.getMessage() for record in logs.records],
                                 [TRUE_FALSE_MESSAGES['batch account create']])
                self.assertEqual(body, dict({'location': 'eastus'},
                                            **({'identity': {'type': 'SystemAssigned'}} if today else {})))

    def test_batch_true_or_no_value_no_warning(self):
        for value in ['true', 'True', 'TRUE']:
            with self.subTest(value=value), self.assertNoLogs(self.LOGGER, 'WARNING'):
                self.assertEqual(self._application_set(['--allow-updates', value]),
                                 {'properties': {'allowUpdates': True}})
                self.assertEqual(self._account_create(['--mi-system-assigned', value]),
                                 {'location': 'eastus', 'identity': {'type': 'SystemAssigned'}})
        with self.subTest(value=None), self.assertNoLogs(self.LOGGER, 'WARNING'):
            self.assertEqual(self._application_set(['--display-name', 'app1']),
                             {'properties': {'displayName': 'app1'}})
            self.assertEqual(self._account_create([]), {'location': 'eastus'})

    def test_batch_bare_option_still_needs_a_value(self):
        """The option alone is announced to mean 'true' only from 2.100.0: today it still needs a value."""
        for option, operation, args in [
                ('--allow-updates', 'update', ['batch', 'application', 'set', '-g', 'rg', '-n', 'acc',
                                               '--application-name', 'app']),
                ('--mi-system-assigned', 'begin_create', ['batch', 'account', 'create', '-g', 'rg', '-n', 'acc',
                                                          '-l', 'eastus', '--no-wait'])]:
            with self.subTest(option=option):
                getattr(self.client, operation).reset_mock()
                with self.assertNoLogs(self.LOGGER, 'WARNING'), \
                        self.assertLogs('cli.azure.cli.core.azclierror', 'ERROR') as logs, \
                        self.assertRaises(SystemExit) as ex:
                    self.cli.invoke(args + [option], out_file=io.StringIO())
                self.assertEqual(ex.exception.code, 2)
                self.assertIn(f'argument {option}: expected one argument',
                              [record.getMessage() for record in logs.records])
                getattr(self.client, operation).assert_not_called()
