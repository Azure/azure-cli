# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""The pre-announcement that `az batch pool create` will stop opening a public SSH or RDP port by default, by 2.100.0
(June 2027) at the latest.

Each command runs in this process with the HTTP calls mocked (requests.Session.send), so it builds its real request and
prints its real output. The requests, the output and the exit codes stay as they are today.
"""

import io
import json
import logging
import os
import runpy
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlsplit

import requests
import yaml
from knack.help_files import helps
from urllib3 import HTTPResponse
from azure.cli.command_modules.batch import _breaking_change
from azure.cli.core.breaking_change import upcoming_breaking_changes
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry

# Printed by `batch node remote-login-settings show` for a port that Batch opened by default
MESSAGE = (
    "By 2.100.0 (June 2027) at the latest, 'az batch pool create' will stop opening a public SSH or RDP port by "
    "default, and 'az batch node remote-login-settings show' will fail for new pools that rely on it. To keep access "
    "to new pools, create them from a JSON file with an inbound NAT pool for port 22 or 3389, limited to your own "
    "addresses. If Azure refuses the port, do it after updating to 2.100.0. For an example, run 'az batch pool create "
    "-h'.")


class TestBatchRemoteLoginNotice(unittest.TestCase):

    ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
                    '--account-endpoint', 'https://test1.westus.batch.azure.com']

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config, warnings are shown, and no
        # checks for a newer az (network calls)
        environ = {name: value for name, value in os.environ.items()
                   if not name.startswith('AZURE_BATCH_') and name != 'AZURE_CORE_ONLY_SHOW_ERRORS'}
        for patch in (mock.patch.dict(os.environ, environ, clear=True),
                      mock.patch('azure.cli.core.util.handle_version_update'),
                      mock.patch('azure.cli.core.util.show_updates_available')):
            patch.start()
            self.addCleanup(patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

    def _run(self, args, answer, status_code=200):
        """Run the command with `answer` as the service's JSON. Return its exit code, what it prints to stdout and to
        stderr, and the method, path and JSON body of each request it sends."""
        stdout, sent = io.StringIO(), []

        def send(session, request, **kwargs):  # pylint: disable=unused-argument
            sent.append((f'{request.method} {urlsplit(request.url).path}',
                         json.loads(request.body) if request.body else None))
            response = requests.Response()
            response.status_code = status_code
            response.headers['Content-Type'] = 'application/json'
            response.raw = HTTPResponse(body=io.BytesIO(json.dumps(answer).encode()), preload_content=False)
            response.request, response.url = request, request.url
            return response

        # The CLI sets up its log handlers, which print the warning, only if there are none yet, such as pytest's. So
        # each run starts without any, and leaves the loggers and the CLI's --only-show-errors setting as they were.
        with mock.patch.multiple(logging.root, handlers=[], level=logging.WARNING), \
                mock.patch.multiple(logging.getLogger('cli'), handlers=[], level=logging.NOTSET, propagate=True), \
                mock.patch.object(self.cli, 'only_show_errors', False), \
                mock.patch('requests.Session.send', autospec=True, side_effect=send), \
                mock.patch('sys.stderr', new_callable=io.StringIO) as stderr:
            exit_code = self.cli.invoke(args + self.ACCOUNT_ARGS, out_file=stdout)
        return SimpleNamespace(exit_code=exit_code, stdout=stdout.getvalue(), stderr=stderr.getvalue(), sent=sent)

    def test_batch_default_port_preannouncement(self):
        with mock.patch.dict(upcoming_breaking_changes, clear=True):
            runpy.run_path(_breaking_change.__file__)
            changes = upcoming_breaking_changes['batch node remote-login-settings show.defaultport']
        # A fixed version number: the default report skips date targets, and the next window can move
        self.assertEqual([(change.message, str(change.target_version)) for change in changes],
                         [(MESSAGE, 'in 2.100.0')])

    def test_batch_default_port_warning(self):
        """Only a port that Batch opened by default (50000 to 55000) prints the warning, once."""
        show = 'batch node remote-login-settings show --pool-id pool1 --node-id node1 -o json'.split()
        for answer, extra_args, output, warnings in [
                ({'remoteLoginPort': 50000}, [], {'remoteLoginPort': 50000}, 1),
                ({'remoteLoginPort': 55000}, ['--query', 'remoteLoginPort'], 55000, 1),
                ({'remoteLoginPort': 50000}, ['--only-show-errors'], {'remoteLoginPort': 50000}, 0),
                ({'remoteLoginPort': 49999}, [], {'remoteLoginPort': 49999}, 0),
                ({'remoteLoginPort': 55001}, [], {'remoteLoginPort': 55001}, 0),
                # Unexpected answers
                ({}, [], {}, 0),
                ({'remoteLoginPort': 'unknown'}, [], {'remoteLoginPort': 'unknown'}, 0),
                ([], [], [], 0)]:
            with self.subTest(answer=answer, args=extra_args):
                run = self._run(show + extra_args, answer)
                self.assertEqual(run.exit_code, 0, run.stderr)
                self.assertEqual((json.loads(run.stdout), run.stderr.count(MESSAGE), run.sent),
                                 (output, warnings, [('GET /pools/pool1/nodes/node1/remoteloginsettings', None)]))

        # The error for a pool without the port stays as it is, without the warning
        run = self._run(show, {
            'code': 'OperationNotValidOnNode',
            'message': {'lang': 'en-US', 'value': 'The specified operation is not valid on the node.'},
            'values': [{'key': 'Reason', 'value': 'Remote login is disabled for this pool.'}]}, 409)
        self.assertEqual((run.exit_code, run.stdout), (1, ''))
        self.assertIn('Reason: Remote login is disabled for this pool.', run.stderr)
        self.assertNotIn(MESSAGE, run.stderr)

    def test_batch_pool_create_ssh_example(self):
        """The JSON file in the help of `batch pool create` opens port 22 only to the customer's own addresses, and the
        command sends it as it is, without a warning."""
        example = yaml.safe_load(helps['batch pool create'])['examples'][-1]['text']
        ssh_pool = json.loads(example[example.index('{'):])
        json_file = os.path.join(self.cli.config.config_dir, 'ssh-pool.json')
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(ssh_pool, f)

        run = self._run(['batch', 'pool', 'create', '--json-file', json_file], None, 201)

        self.assertEqual((run.exit_code, run.sent), (0, [('POST /pools', ssh_pool)]), run.stderr)
        self.assertNotIn('WARNING', run.stderr)
        nat_pool, = ssh_pool['networkConfiguration']['endpointConfiguration']['inboundNATPools']
        self.assertEqual(nat_pool['backendPort'], 22)
        # Without these rules, anyone on the internet can reach the port. The lowest priority number comes first.
        rules = sorted(nat_pool['networkSecurityGroupRules'], key=lambda rule: rule['priority'])
        self.assertEqual([(rule['access'], rule['sourceAddressPrefix']) for rule in rules],
                         [('allow', '203.0.113.0/24'), ('deny', '*')])
