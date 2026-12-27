# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import json
import os
import shlex
import tempfile
import unittest
from unittest import mock

from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.core.exceptions import ResourceNotFoundError


class TestBatchUsageErrors(unittest.TestCase):
    """Run commands that are missing something they need, with the HTTP call and the management client mocked.
    They fail before sending the request, with a clear message and no traceback."""

    ENDPOINT = 'https://test1.westus.batch.azure.com'
    ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
                    '--account-endpoint', ENDPOINT]
    UNEXPECTED_ERROR = 'The command failed with an unexpected error. Here is the traceback:'
    POOL_CREATE = ('batch pool create --id pool1 --vm-size Standard_D4ds_v5 --image canonical:ubuntu-24_04-lts:server '
                   '--node-agent-sku-id "batch.node.ubuntu 24.04" ')

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environ_patch = mock.patch.dict(os.environ, environ, clear=True)
        environ_patch.start()
        self.addCleanup(environ_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

        # The 'az batch account' commands use this client
        self.account_client = mock.MagicMock()
        mgmt_client = mock.Mock(batch_account=self.account_client)
        mgmt_patch = mock.patch('azure.cli.command_modules.batch._client_factory.batch_mgmt_client_factory',
                                return_value=mgmt_client)
        mgmt_patch.start()
        self.addCleanup(mgmt_patch.stop)

    @staticmethod
    def _response(request, **_):
        # The Batch service answers the actions (POST) with 202 and the rest with 200
        response = mock.Mock(status_code=202 if request.method == 'POST' else 200, headers={})
        response.json.return_value = {}
        return mock.Mock(http_response=response)

    def _invoke(self, command, batch_account_args=True, validation_error=False):
        """Run the command (a string, or a list of arguments); return its exit code and the Batch service requests it
        sends, by method and path. With validation_error, the command must end in SystemExit, as an argument
        validation error does."""
        args = (shlex.split(command) if isinstance(command, str) else list(command)) + \
            (self.ACCOUNT_ARGS if batch_account_args else [])
        with mock.patch('azure.core.pipeline.Pipeline.run', side_effect=self._response) as run:
            if validation_error:
                with self.assertRaises(SystemExit) as ex:
                    self.cli.invoke(args, out_file=io.StringIO())
                exit_code = ex.exception.code
            else:
                exit_code = self.cli.invoke(args, out_file=io.StringIO())
        requests = [f"{call.args[0].method} {call.args[0].url.split('?')[0][len(self.ENDPOINT):]}"
                    for call in run.call_args_list]
        return exit_code, requests

    def _assert_usage_error(self, command, exit_code, message, batch_account_args=True):
        """The command fails with this exit code and message, no traceback, and sends no Batch request."""
        with self.assertLogs('cli.azure.cli.core.azclierror', 'ERROR') as logs:
            # Argument validation errors end in SystemExit(2); the others return their exit code
            code, requests = self._invoke(command, batch_account_args, validation_error=exit_code == 2)
        errors = [record.getMessage() for record in logs.records]
        self.assertEqual(code, exit_code)
        self.assertIn(message, errors)
        self.assertNotIn(self.UNEXPECTED_ERROR, errors)
        self.assertEqual(requests, [])

    def test_batch_update_without_values(self):
        # These commands need a request body; without --json-file or any of its arguments there's nothing to send
        commands = [
            ('batch job set --job-id job1', 'Job'),
            ('batch job reset --job-id job1', 'Job'),
            ('batch job-schedule set --job-schedule-id schedule1', 'Job Schedule'),
            ('batch job-schedule reset --job-schedule-id schedule1', 'Job Schedule'),
            ('batch pool set --pool-id pool1', 'Pool'),
            ('batch node user reset --pool-id pool1 --node-id node1 --user-name user1', 'Content'),
        ]
        with tempfile.TemporaryDirectory() as folder:
            # An empty JSON file gives no request body either
            empty_file = os.path.join(folder, 'empty.json')
            with open(empty_file, 'w') as file:
                json.dump({}, file)
            commands.append((['batch', 'job', 'set', '--job-id', 'job1', '--json-file', empty_file], 'Job'))
            for command, group in commands:
                with self.subTest(command=command):
                    self._assert_usage_error(
                        command, 1, f"Specify at least one of the '{group} Arguments', or a non-empty --json-file.")

        # A command whose request body is optional still sends the request without one
        self.assertEqual(self._invoke('batch node reboot --pool-id pool1 --node-id node1'),
                         (0, ['POST /pools/pool1/nodes/node1/reboot']))

    def test_batch_json_file_without_an_object(self):
        # --json-file takes a JSON object; `task create` also takes a list of them
        content_error = 'The content of --json-file must be a JSON object.'
        task = {'id': 'task1', 'commandLine': 'cmd /c echo 1'}
        with tempfile.TemporaryDirectory() as folder:
            json_file = os.path.join(folder, 'body.json')

            def json_args(command, body):
                with open(json_file, 'w') as file:
                    json.dump(body, file)
                return shlex.split(command) + ['--json-file', json_file]

            cases = [
                # The code that most data-plane commands share
                ('batch node scheduling disable --pool-id pool1 --node-id node1', content_error,
                 [['requeue'], [{'nodeDisableSchedulingOption': 'requeue'}], 'requeue', 5]),
                ('batch pool create', content_error, [[{'id': 'pool1'}]]),
                # The commands that read the file themselves
                ('batch pool reset --pool-id pool1', content_error, [[{}], [], 'text', 5, None]),
                ('batch task reset --job-id job1 --task-id task1', content_error, [[{}], [], 'text', 5, None]),
                ('batch task create --job-id job1', 'Each task in --json-file must be a JSON object.',
                 [['task1'], [task, 'task2']]),
                ('batch task create --job-id job1', f"JSON file '{json_file}' is not formatted correctly.",
                 ['text', 5, None]),
            ]
            for command, message, bodies in cases:
                for body in bodies:
                    with self.subTest(command=command, body=body):
                        self._assert_usage_error(json_args(command, body), 1, message)

            # An empty list or null counts as no body, like an empty object: when the body is optional, the request
            # is still sent
            for body in ([], None, {}):
                with self.subTest(command='batch node reboot', body=body):
                    self.assertEqual(self._invoke(json_args('batch node reboot --pool-id pool1 --node-id node1', body)),
                                     (0, ['POST /pools/pool1/nodes/node1/reboot']))

            # `task create` takes an empty list, and `pool reset` an empty object. For `pool reset`, only the request
            # is checked: the mocked answer isn't the one it expects.
            self.assertEqual(self._invoke(json_args('batch task create --job-id job1', [])), (0, []))
            self.assertEqual(self._invoke(json_args('batch pool reset --pool-id pool1', {}))[1],
                             ['POST /pools/pool1/updateproperties'])

    def test_batch_missing_argument_named_as_typed(self):
        # The upgrade policy's mode is typed as --upgrade-policy-mode
        self._assert_usage_error(self.POOL_CREATE + '--disable-auto-rollback true', 2,
                                 'The following additional arguments are required:\n--upgrade-policy-mode')

        with tempfile.TemporaryDirectory() as folder:
            json_file = os.path.join(folder, 'pool.json')
            with open(json_file, 'w') as file:
                json.dump({'id': 'pool1'}, file)
            self._assert_usage_error(['batch', 'pool', 'create', '--json-file', json_file,
                                      '--upgrade-policy-mode', 'automatic'], 2,
                                     '--json-file cannot be combined with:\n--upgrade-policy-mode')

    def test_batch_network_profile_without_profile(self):
        commands = [
            'batch account network-profile set -g rg1 -n account1 --default-action Deny',
            'batch account network-profile network-rule add -g rg1 -n account1 --ip-address 1.2.3.4',
            'batch account network-profile network-rule delete -g rg1 -n account1 --ip-address 1.2.3.4 --yes',
        ]
        for command in commands:
            with self.subTest(command=command):
                self.account_client.reset_mock()
                self._assert_usage_error(command, 1, 'The following arguments are required: --profile',
                                         batch_account_args=False)
                # The account is read first, as before, so a missing account is still reported first
                self.account_client.get.assert_called_once_with('rg1', 'account1')
                self.account_client.update.assert_not_called()

        response = mock.Mock(status_code=404, reason='Not Found')
        response.json.return_value = {'error': {'code': 'ResourceNotFound', 'message': 'The account was not found.'}}
        self.account_client.get.side_effect = ResourceNotFoundError('The account was not found.', response=response)
        with self.assertLogs('cli.azure.cli.core.azclierror', 'ERROR'):
            self.assertEqual(self._invoke(commands[0], batch_account_args=False), (3, []))

    def test_batch_account_key_vault_encryption_without_key(self):
        for command in ['batch account create -g rg1 -n account1 -l westus --encryption-key-source Microsoft.KeyVault',
                        'batch account set -g rg1 -n account1 --encryption-key-source Microsoft.KeyVault']:
            with self.subTest(command=command):
                self._assert_usage_error(
                    command, 1, 'The --encryption-key-identifier property is required when '
                                '--encryption-key-source is set to Microsoft.KeyVault', batch_account_args=False)
                self.assertEqual(self.account_client.method_calls, [])

    def test_batch_account_without_name(self):
        # Without -g and -n, these commands use the account saved by 'az batch account login'
        message = ("Missing required arguments. Either specify --resource-group and --name, or log in to a Batch "
                   "account with 'az batch account login'.")
        for command in ['batch account show', 'batch account network-profile show -g rg1']:
            with self.subTest(command=command):
                self._assert_usage_error(command, 1, message, batch_account_args=False)
                self.assertEqual(self.account_client.method_calls, [])

        # A [batch] section without an endpoint
        self.cli.config.set_value('batch', 'account', 'account1')
        self._assert_usage_error('batch account show', 1, message, batch_account_args=False)
        self.assertEqual(self.account_client.method_calls, [])

        # A saved endpoint that no account in the subscription has: the accounts are still listed first
        self.cli.config.set_value('batch', 'endpoint', 'https://account1.westus.batch.azure.com/')
        self.account_client.list.return_value = []
        self._assert_usage_error('batch account show', 1, message, batch_account_args=False)
        self.account_client.list.assert_called_once_with()

    def test_batch_task_create_without_task(self):
        for command in ['batch task create --job-id job1', 'batch task create --job-id job1 --task-id task1']:
            with self.subTest(command=command):
                self._assert_usage_error(command, 1, 'Missing required arguments. Either --json-file, or both '
                                                     '--task-id and --command-line must be specified.')


if __name__ == '__main__':
    unittest.main()
