# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""The pre-announcements for options that some `az batch` commands ignore today without an error, and will use or refuse
from 2.100.0 (June 2027) on.

Each command runs in this process with the HTTP calls mocked (requests.Session.send), so it builds its real request and
prints its real messages. A pre-announcement is printed once, only to stderr, and only when the command ignores an
option. The requests and the exit codes stay as they are today.
"""

import io
import json
import logging
import os
import runpy
import shlex
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlsplit

import requests
from urllib3 import HTTPResponse
from azure.cli.command_modules.batch import _breaking_change, _client_factory
from azure.cli.core.breaking_change import upcoming_breaking_changes
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.core.credentials import AccessToken
from azure.mgmt.batch import BatchManagementClient


class TestBatchIgnoredOptionsNotices(unittest.TestCase):

    ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
                    '--account-endpoint', 'https://test1.westus.batch.azure.com']
    # What the service answers when it's not 200
    STATUS_CODES = {'POST /pools/pool1/resize': 202, 'POST /pools/pool1/stopresize': 202,
                    'POST /pools/pool1/updateproperties': 204}
    KEY = 'https://vault1.vault.azure.net/keys/key1/version2'

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config, warnings are shown, and no
        # checks for a newer az (network calls)
        environ = {name: value for name, value in os.environ.items()
                   if not name.startswith('AZURE_BATCH_') and name != 'AZURE_CORE_ONLY_SHOW_ERRORS'}
        # The `batch account` commands need a sign-in. This one is made up.
        credential = mock.Mock(spec=['get_token'])
        credential.get_token.return_value = AccessToken('token', 4102444800)
        account_client = BatchManagementClient(credential, '00000000-0000-0000-0000-000000000000')
        for patch in (mock.patch.dict(os.environ, environ, clear=True),
                      mock.patch('azure.cli.core.util.handle_version_update'),
                      mock.patch('azure.cli.core.util.show_updates_available'),
                      mock.patch.object(_client_factory, 'batch_mgmt_client_factory', return_value=account_client)):
            patch.start()
            self.addCleanup(patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

    def _run(self, command, json_file=None):
        """Run the command, with this content as its --json-file. The made-up service answers with what the requests
        set. Return the exit code, what the command prints to stderr, and for each request its method and path, its JSON
        body, and its headers."""
        args = shlex.split(command)
        if args[1] != 'account':
            args += self.ACCOUNT_ARGS
        if json_file is not None:
            # In the test's own config folder, which is removed after the test
            path = os.path.join(self.cli.config.config_dir, 'body.json')
            with open(path, 'w', encoding='utf-8') as f:
                f.write(json_file)
            args += ['--json-file', path]
        run = SimpleNamespace(sent=[], headers=[])
        state = {'id': 'id1'}

        def send(session, request, **kwargs):  # pylint: disable=unused-argument
            # Without the subscription and the resource group of a `batch account` command
            name = f"{request.method} {urlsplit(request.url).path.split('/Microsoft.Batch')[-1]}"
            body = json.loads(request.body) if request.body else None
            run.sent.append((name, body))
            run.headers.append(dict(request.headers))
            state.update(body or {})
            response = requests.Response()
            response.status_code = self.STATUS_CODES.get(name, 200)
            response.headers['Content-Type'] = 'application/json'
            answer = json.dumps(state).encode() if response.status_code == 200 else b''
            response.raw = HTTPResponse(body=io.BytesIO(answer), preload_content=False)
            response.request, response.url = request, request.url
            return response

        # The CLI sets up its log handlers, which print the warnings, only if there are none yet, such as pytest's. So
        # each run starts without any, and leaves the loggers and the CLI's --only-show-errors setting as they were.
        with mock.patch.multiple(logging.root, handlers=[], level=logging.WARNING), \
                mock.patch.multiple(logging.getLogger('cli'), handlers=[], level=logging.NOTSET, propagate=True), \
                mock.patch.object(self.cli, 'only_show_errors', False), \
                mock.patch('requests.Session.send', autospec=True, side_effect=send), \
                mock.patch('sys.stdout', new_callable=io.StringIO) as stdout, \
                mock.patch('sys.stderr', new_callable=io.StringIO) as stderr:
            run.exit_code = self.cli.invoke(args, out_file=stdout)
        # On stdout, a pre-announcement would break scripts that read the output
        self.assertNotIn('2.100.0', stdout.getvalue())
        run.stderr = stderr.getvalue()
        return run

    def _assert_registered(self, key, message):
        """_breaking_change.py has one pre-announcement with this key, for a fixed version number: the default report
        skips date targets, and the next window can move."""
        with mock.patch.dict(upcoming_breaking_changes, clear=True):
            runpy.run_path(_breaking_change.__file__)
            changes = [(change.message, str(change.target_version)) for change in upcoming_breaking_changes[key]]
        self.assertEqual(changes, [(message, 'in 2.100.0')])

    def test_batch_pool_resize_and_task_reset_conditions(self):
        """`pool resize` and `task reset` warn when they ignore a condition: the request goes out without it."""
        resize = 'batch pool resize --pool-id pool1 --target-dedicated-nodes 1'
        abort = 'batch pool resize --pool-id pool1 --abort'
        reset = 'batch task reset --job-id job1 --task-id task1'
        messages = {
            resize: (
                "This command ignores '--if-match' and '--if-none-match' today, so the pool changes even if the "
                "condition isn't met. From 2.100.0 (June 2027) on, the command will fail in that case. Until then, use "
                "'--if-unmodified-since' or '--if-modified-since' with 'lastModified' from 'az batch pool show' "
                "instead."),
            abort: (
                "With '--abort', this command ignores '--if-match', '--if-none-match', '--if-modified-since' and "
                "'--if-unmodified-since' today, so the resize stops even if the condition isn't met. From 2.100.0 "
                "(June 2027) on, the command will fail in that case. Until then, check the pool's 'eTag' or "
                "'lastModified' with 'az batch pool show' first."),
            reset: (
                "This command ignores '--if-match' and '--if-none-match' today, so the task changes even if the "
                "condition isn't met. From 2.100.0 (June 2027) on, the command will fail in that case. Until then, use "
                "'--if-unmodified-since' or '--if-modified-since' with 'lastModified' from 'az batch task show' "
                "instead.")}
        self._assert_registered('batch pool resize.ifmatch', messages[resize])
        self._assert_registered('batch pool resize.ifmatchabort', messages[abort])
        self._assert_registered('batch task reset.ifmatch', messages[reset])

        date, date_sent = '2026-01-01T00:00:00Z', 'Thu, 01 Jan 2026 00:00:00 GMT'
        for command, options, conditions_sent, warnings in [
                (resize, '--if-match 0x1', {}, 1),
                (resize, '--if-none-match 0x1', {}, 1),
                (resize, f'--if-match 0x1 --if-unmodified-since {date}', {'If-Unmodified-Since': date_sent}, 1),
                (resize, '--if-match 0x1 --only-show-errors', {}, 0),
                (resize, '--if-match *', {}, 0),
                (resize, '--if-match ""', {}, 0),
                (resize, f'--if-modified-since {date}', {'If-Modified-Since': date_sent}, 0),
                (resize, '', {}, 0),
                (abort, '--if-match 0x1', {}, 1),
                (abort, '--if-none-match 0x1', {}, 1),
                (abort, f'--if-modified-since {date}', {}, 1),
                (abort, f'--if-unmodified-since {date}', {}, 1),
                (abort, f'--if-match * --if-unmodified-since {date}', {}, 1),
                (abort, '--if-match *', {}, 0),
                (abort, '', {}, 0),
                (reset, '--if-match 0x1', {}, 1),
                (reset, '--if-none-match 0x1', {}, 1),
                (reset, '--if-match *', {}, 0),
                (reset, f'--if-unmodified-since {date}', {'If-Unmodified-Since': date_sent}, 0),
                (reset, '', {}, 0)]:
            with self.subTest(command=command, options=options):
                run = self._run(f'{command} {options}')
                self.assertEqual((run.exit_code, len(run.sent)), (0, 1), run.stderr)
                self.assertEqual({name: value for name, value in run.headers[0].items() if name.startswith('If-')},
                                 conditions_sent)
                # The command's own message, and never one of the other two
                self.assertEqual({name: run.stderr.count(message) for name, message in messages.items()},
                                 {name: warnings if name == command else 0 for name in messages})

        # A file that can't be read stops the command before the request, without the warning
        for json_file, result in [('{"constraints": {"maxTaskRetryCount": 3}}', (0, 1, 1)),
                                  ('{"constraints": ', (1, 0, 0))]:
            with self.subTest(json_file=json_file):
                run = self._run(f'{reset} --if-match 0x1', json_file)
                self.assertEqual((run.exit_code, len(run.sent), run.stderr.count(messages[reset])), result)

    def test_batch_account_create_encryption_key(self):
        """`account create` warns when it ignores --encryption-key-identifier, because --encryption-key-source is
        missing."""
        message = (
            "Without '--encryption-key-source', this command ignores '--encryption-key-identifier' today, so the "
            "account gets a Microsoft-managed key. To switch it to your key, run 'az batch account set' with both "
            "options. For new accounts, add '--encryption-key-source Microsoft.KeyVault'. From 2.100.0 (June 2027) "
            "on, this command will use the key without that option, and fail if the account can't use it.")
        self._assert_registered('batch account create.encryptionkey', message)

        for options, source, warnings in [
                (f'--encryption-key-identifier {self.KEY}', None, 1),
                (f'--encryption-key-identifier {self.KEY} --no-wait', None, 1),
                (f'--encryption-key-identifier {self.KEY} --encryption-key-source Microsoft.KeyVault',
                 'Microsoft.KeyVault', 0),
                ('--encryption-key-identifier ""', None, 0)]:
            with self.subTest(options=options):
                run = self._run(f'batch account create -g rg1 -n account1 -l westus {options}')
                body = {'location': 'westus'}
                if source:
                    body['properties'] = {'encryption': {
                        'keySource': source, 'keyVaultProperties': {'keyIdentifier': self.KEY}}}
                self.assertEqual((run.exit_code, run.sent), (0, [('PUT /batchAccounts/account1', body)]), run.stderr)
                self.assertEqual(run.stderr.count(message), warnings)

    def test_batch_account_set_encryption_key(self):
        """`account set` warns when it ignores --encryption-key-identifier, because --encryption-key-source is
        missing."""
        message = (
            "Without '--encryption-key-source', this command ignores '--encryption-key-identifier' today, so the "
            "account keeps its current encryption key. To use the new key, add '--encryption-key-source "
            "Microsoft.KeyVault'. From 2.100.0 (June 2027) on, this command will use the key without that option, and "
            "fail if the account can't use it.")
        self._assert_registered('batch account set.encryptionkey', message)

        for options, source, warnings in [
                (f'--encryption-key-identifier {self.KEY}', None, 1),
                (f'--encryption-key-identifier {self.KEY} --encryption-key-source ""', None, 1),
                (f'--encryption-key-identifier {self.KEY} --only-show-errors', None, 0),
                (f'--encryption-key-identifier {self.KEY} --encryption-key-source Microsoft.KeyVault',
                 'Microsoft.KeyVault', 0),
                (f'--encryption-key-identifier {self.KEY} --encryption-key-source Microsoft.Batch',
                 'Microsoft.Batch', 0),
                ('--encryption-key-identifier ""', None, 0),
                ('', None, 0)]:
            with self.subTest(options=options):
                run = self._run(f'batch account set -g rg1 -n account1 {options}')
                body = {} if source is None else {'properties': {'encryption': {
                    'keySource': source, 'keyVaultProperties': {'keyIdentifier': self.KEY}}}}
                self.assertEqual((run.exit_code, run.sent), (0, [('PATCH /batchAccounts/account1', body)]), run.stderr)
                self.assertEqual(run.stderr.count(message), warnings)

    def test_batch_pool_reset_start_task_options(self):
        """`pool reset` warns when it ignores start task options, because --start-task-command-line is missing."""
        message = (
            "Without '--start-task-command-line', this command ignores the other start task options today and removes "
            "the pool's start task. From 2.100.0 (June 2027) on, this command will fail instead. To set a start task, "
            "add '--start-task-command-line'. To remove it, leave out all start task options.")
        self._assert_registered('batch pool reset.starttask', message)

        for options, json_file, start_task, warnings in [
                ('--start-task-wait-for-success', None, None, 1),
                ('--start-task-environment-settings a=b', None, None, 1),
                ('--start-task-resource-files a=https://example.com/a', None, None, 1),
                ('--start-task-max-task-retry-count 0', None, None, 1),
                ('--start-task-max-task-retry-count ""', None, None, 1),
                ('--start-task-command-line "" --start-task-wait-for-success', None, None, 1),
                ('--start-task-wait-for-success --only-show-errors', None, None, 0),
                ('--start-task-command-line hostname --start-task-wait-for-success', None,
                 {'commandLine': 'hostname', 'waitForSuccess': True}, 0),
                # These remove the start task on purpose
                ('--start-task-command-line ""', None, None, 0),
                ('', None, None, 0),
                # With a file, the help says that the other options are ignored
                ('--start-task-wait-for-success', '{"startTask": {"commandLine": "hostname"}}',
                 {'commandLine': 'hostname', 'resourceFiles': []}, 0)]:
            with self.subTest(options=options, json_file=json_file):
                run = self._run(f'batch pool reset --pool-id pool1 {options}', json_file)
                self.assertEqual((run.exit_code, [name for name, _ in run.sent]),
                                 (0, ['POST /pools/pool1/updateproperties', 'GET /pools/pool1']), run.stderr)
                self.assertEqual(run.sent[0][1].get('startTask'), start_task)
                self.assertEqual(run.stderr.count(message), warnings)


if __name__ == '__main__':
    unittest.main()
