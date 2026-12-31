# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""The pre-announcements of what changes in 2.100.0 (June 2027), when `az batch` moves to a newer Azure Batch API.

Each command runs in this process against a made-up Batch service (requests.Session.send is mocked), so it builds its
real request and prints its real output. Each pre-announcement is printed once, only when it applies, and the requests,
the output and the exit codes stay as they are today.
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
from urllib3 import HTTPResponse
from azure.cli.command_modules.batch import _breaking_change
from azure.cli.core.breaking_change import upcoming_breaking_changes
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry


class TestBatchNewApiNotices(unittest.TestCase):

    ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
                    '--account-endpoint', 'https://test1.westus.batch.azure.com']
    # What the service answers when it's not 200
    STATUS_CODES = {'POST /pools': 201, 'POST /jobs': 201, 'POST /jobschedules': 201,
                    'POST /pools/pool1/updateproperties': 204}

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

    def _run(self, args, answer=None):
        """Run the command with `answer` as the service's JSON. Return its exit code, what it prints to stdout and to
        stderr, and the method, path and JSON body of each request it sends."""
        stdout, sent = io.StringIO(), []

        def send(session, request, **kwargs):  # pylint: disable=unused-argument
            name = f'{request.method} {urlsplit(request.url).path}'
            sent.append((name, json.loads(request.body) if request.body else None))
            response = requests.Response()
            response.status_code = self.STATUS_CODES.get(name, 200)
            response.headers['Content-Type'] = 'application/json'
            body = b'' if answer is None or response.status_code in (201, 204) else json.dumps(answer).encode()
            response.raw = HTTPResponse(body=io.BytesIO(body), preload_content=False)
            response.request, response.url = request, request.url
            return response

        # The CLI sets up its log handlers, which print the warnings, only if there are none yet, such as pytest's. So
        # each run starts without any, and leaves the loggers and the CLI's --only-show-errors setting as they were.
        with mock.patch.multiple(logging.root, handlers=[], level=logging.WARNING), \
                mock.patch.multiple(logging.getLogger('cli'), handlers=[], level=logging.NOTSET, propagate=True), \
                mock.patch.object(self.cli, 'only_show_errors', False), \
                mock.patch('requests.Session.send', autospec=True, side_effect=send), \
                mock.patch('sys.stdout', stdout), \
                mock.patch('sys.stderr', new_callable=io.StringIO) as stderr:
            try:
                exit_code = self.cli.invoke(args + self.ACCOUNT_ARGS, out_file=stdout)
            except SystemExit as ex:  # -h and argument errors end like this
                exit_code = ex.code
        return SimpleNamespace(exit_code=exit_code, stdout=stdout.getvalue(), stderr=stderr.getvalue(), sent=sent)

    def _registered(self, key_end):
        """The pre-announcements in _breaking_change.py whose key ends like this, as key: text. Each key has one."""
        with mock.patch.dict(upcoming_breaking_changes, clear=True):
            runpy.run_path(_breaking_change.__file__)
            found = {key: changes for key, changes in upcoming_breaking_changes.items() if key.endswith(key_end)}
        for key, changes in found.items():
            # A fixed version number: the default report skips date targets, and the next window can move
            self.assertEqual([str(change.target_version) for change in changes], ['in 2.100.0'], key)
        return {key: changes[0].message for key, changes in found.items()}

    def test_batch_node_counts(self):
        """Every run of `pool node-counts list` warns once, also without pools."""
        message = (
            "The output will be changed in 2.100.0. Every pool's 'dedicated' and 'lowPriority' groups will each have two "
            "new counts: 'deallocated' and 'deallocating'. If you deallocate nodes, other counts can change too. Before "
            "2.100.0 (June 2027), allow both new keys in strict JSON checks, and with '-o tsv', name each count in "
            "'--query' instead of printing a whole group.")
        self.assertEqual(self._registered('batch pool node-counts list'), {'batch pool node-counts list': message})

        pool = {'poolId': 'pool1', 'dedicated': {'creating': 0, 'idle': 2, 'total': 2},
                'lowPriority': {'creating': 1, 'idle': 0, 'total': 1}}
        for pools, extra_args, output, warnings in [
                ([pool], [], [pool], 1),
                ([], [], [], 1),
                ([pool], ['--query', '[].[poolId,dedicated.idle]'], [['pool1', 2]], 1),
                ([pool], ['--only-show-errors'], [pool], 0)]:
            with self.subTest(pools=len(pools), args=extra_args):
                run = self._run(['batch', 'pool', 'node-counts', 'list', '-o', 'json'] + extra_args, {'value': pools})
                self.assertEqual((run.exit_code, json.loads(run.stdout), run.stderr.count(message), run.sent),
                                 (0, output, warnings, [('GET /nodecounts', None)]))

    # Commands whose --json-file describes a pool, with the options they need and where the pool is in the file: it's
    # the whole file, or the auto pool of a job or job schedule
    AUTO_POOL = ('poolInfo', 'autoPoolSpecification', 'pool')
    POOL_FILES = {
        'batch pool create': ([], ()),
        'batch pool set': (['--pool-id', 'pool1'], ()),
        'batch pool reset': (['--pool-id', 'pool1'], ()),
        'batch job create': ([], AUTO_POOL),
        'batch job set': (['--job-id', 'job1'], AUTO_POOL),
        'batch job reset': (['--job-id', 'job1'], AUTO_POOL),
        'batch job-schedule create': ([], ('jobSpecification',) + AUTO_POOL),
        'batch job-schedule set': (['--job-schedule-id', 'schedule1'], ('jobSpecification',) + AUTO_POOL),
        'batch job-schedule reset': (['--job-schedule-id', 'schedule1'], ('jobSpecification',) + AUTO_POOL),
    }

    def _json_file(self, content):
        # In the test's own config folder, which is removed after the test
        path = os.path.join(self.cli.config.config_dir, 'body.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def _run_pool_file(self, command, pool):
        """Run the command with this pool in its --json-file, and return what it prints to stderr. The request must have
        the pool as it is in the file, without null values. `pool reset` sends those too, adds empty lists, and always
        empties the list of certificates."""
        args, path = self.POOL_FILES[command]
        body, sent = pool, {key: value for key, value in pool.items() if value is not None}
        if command == 'batch pool reset':
            sent = {'applicationPackageReferences': [], 'metadata': [], **pool, 'certificateReferences': []}
        for name in reversed(path):
            body, sent = {name: body}, {name: sent}
        run = self._run(command.split() + args + ['--json-file', self._json_file(body)],
                        {'id': 'pool1'} if command == 'batch pool reset' else None)
        self.assertEqual((run.exit_code, run.sent[0][1]), (0, sent), run.stderr)
        return run.stderr

    def test_batch_node_communication_mode(self):
        """A file that sets targetNodeCommunicationMode warns once."""
        mode = 'targetNodeCommunicationMode'
        messages = dict.fromkeys([f'{command}.jsonfilemode' for command in self.POOL_FILES], (
            "When the request includes 'targetNodeCommunicationMode' from '--json-file' (for a pool, or for an auto pool "
            "in a job or job schedule), Azure CLI 2.100.0 (June 2027) will leave it out of the request, because Azure "
            "Batch API version 2026-10-01 doesn't have the property. Remove it from the file."))
        # Without the property, a `pool set` file can have nothing left to update
        messages['batch pool set.jsonfilemode'] += (
            " If the file sets nothing else, remove the command: nothing will be left to update.")
        self.assertEqual(self._registered('.jsonfilemode'), messages)

        for command, pool, warnings in [(command, {mode: 'simplified'}, 1) for command in self.POOL_FILES] + [
                # Only `pool reset` sends a null value
                ('batch pool set', {mode: None}, 0),
                ('batch pool reset', {mode: None}, 1),
                ('batch pool create', {'metadata': [{'name': mode, 'value': 'simplified'}]}, 0),
                ('batch pool reset', {'metadata': [{'name': mode, 'value': 'simplified'}]}, 0)]:
            with self.subTest(command=command, pool=pool):
                message = messages[f'{command}.jsonfilemode']
                self.assertEqual(self._run_pool_file(command, pool).count(message), warnings)

        # Names match in any letter case. Outside the auto pool, the name isn't the pool's property.
        for body, warnings in [({'PoolInfo': {'autopoolspecification': {'POOL': {mode.upper(): 'simplified'}}}}, 1),
                               ({mode: 'simplified', 'poolInfo': {'poolId': 'pool1'}}, 0)]:
            with self.subTest(body=body):
                run = self._run(['batch', 'job', 'create', '--json-file', self._json_file(body)])
                self.assertEqual((run.exit_code, run.sent, run.stderr.count(messages['batch job create.jsonfilemode'])),
                                 (0, [('POST /jobs', body)], warnings))

    def test_batch_unusable_json_file(self):
        """A --json-file that can't be read, or that isn't a JSON object, fails as before: no request, and none of the
        pre-announcements that have a condition."""
        missing = os.path.join(self.cli.config.config_dir, 'missing.json')
        for command in ['batch pool create', 'batch pool reset', 'batch job-schedule set']:
            for content, exit_code in [(None, 2), ('{"resourceTags": ', 1), ([{'resourceTags': {}}], 1), ('5', 1)]:
                with self.subTest(command=command, content=content):
                    json_file = missing if content is None else self._json_file(content)
                    run = self._run(command.split() + self.POOL_FILES[command][0] + ['--json-file', json_file])
                    self.assertEqual((run.exit_code, run.sent), (exit_code, []))
                    for key, changes in upcoming_breaking_changes.items():
                        if key.startswith(f'{command}.'):
                            self.assertNotIn(changes[0].message, run.stderr)

    def test_batch_resource_tags(self):
        """A file that sets resourceTags for a new pool warns once. `pool set` and `pool reset` can't set it today."""
        message = (
            "When the request includes 'resourceTags' from '--json-file' (for a pool, or for an auto pool in a job or job "
            "schedule), the command will fail in 2.100.0 (June 2027), because Azure Batch API version 2026-10-01 doesn't "
            "have the property. Remove it from the file by then. To tag a pool, create it with a Bicep file or an ARM "
            "template and set 'tags' on it. Jobs and job schedules can use that pool instead of an auto pool. For more "
            "information, see https://learn.microsoft.com/azure/templates/microsoft.batch/batchaccounts/pools.")
        commands = [command for command in self.POOL_FILES if command not in ('batch pool set', 'batch pool reset')]
        self.assertEqual(self._registered('.jsonfiletags'), {f'{command}.jsonfiletags': message for command in commands})

        tags = {'department': 'finance'}
        for command, pool, warnings in [(command, {'resourceTags': tags}, int(command in commands))
                                        for command in self.POOL_FILES] + [
                ('batch pool create', {'resourceTags': {}}, 1),
                ('batch job create', {'RESOURCETAGS': tags}, 1),
                ('batch pool create', {'resourceTags': None}, 0),
                ('batch job create', {'metadata': [{'name': 'resourceTags', 'value': 'finance'}]}, 0)]:
            with self.subTest(command=command, pool=pool):
                self.assertEqual(self._run_pool_file(command, pool).count(message), warnings)

    def test_batch_certificates(self):
        """A file with certificates for a pool warns once. An empty list doesn't, because 2.100.0 leaves it out."""
        message = (
            "When the request includes certificates in 'certificateReferences' from '--json-file', the command will fail "
            "in Azure CLI 2.100.0 (June 2027), because Azure Batch retired certificates in February 2024, and its API "
            "version 2026-10-01 doesn't have the property. Remove it from the file by then. {}If your nodes need "
            "certificates, create a new pool from a Bicep file or an ARM template, with a user-assigned managed identity "
            "and the Key Vault VM extension, and let jobs and job schedules use it instead of an auto pool: see "
            "https://learn.microsoft.com/azure/batch/batch-certificate-migration-guide.")
        # Without the certificates, a `pool set` file can have nothing left to update. `pool reset` never sends them.
        nothing_left = "If the file sets nothing else, remove the command: nothing will be left to update. "
        messages = {
            f'{command}.jsonfilecertificates': message.format(nothing_left if command == 'batch pool set' else '')
            for command in self.POOL_FILES if command != 'batch pool reset'}
        self.assertEqual(self._registered('.jsonfilecertificates'), messages)

        name, certificate = 'certificateReferences', {'thumbprint': '0123456789ABCDEF', 'thumbprintAlgorithm': 'sha1'}
        for command, pool, warnings in [(command, {name: [certificate]}, int(command != 'batch pool reset'))
                                        for command in self.POOL_FILES] + [
                ('batch pool create', {name: [certificate, certificate], 'resourceTags': {'a': 'b'}}, 1),
                ('batch pool create', {name: []}, 0),
                ('batch pool set', {name: []}, 0),
                ('batch job-schedule set', {name: []}, 0),
                ('batch pool set', {name: None}, 0),
                ('batch job create', {'metadata': [{'name': name, 'value': '0123456789ABCDEF'}]}, 0)]:
            with self.subTest(command=command, pool=pool):
                stderr = self._run_pool_file(command, pool)
                self.assertEqual(stderr.count(messages.get(f'{command}.jsonfilecertificates', name)), warnings)

    def test_batch_no_warnings_in_help_or_when_hidden(self):
        """-h and --only-show-errors print no warning."""
        json_file = self._json_file({'targetNodeCommunicationMode': 'simplified', 'resourceTags': {'a': 'b'},
                                     'certificateReferences': [{'thumbprint': 'ab', 'thumbprintAlgorithm': 'sha1'}],
                                     'autoScaleFormula': '$NodeDeallocationOption = retaineddata;'})
        for args in [['pool', 'create', '--json-file', json_file],
                     ['pool', 'reset', '--pool-id', 'pool1', '--json-file', json_file],
                     ['node', 'list', '--pool-id', 'pool1', '--filter', "state eq 'offline'"],
                     ['pool', 'list', '--expand', 'stats']]:
            for option in ['-h', '--only-show-errors']:
                with self.subTest(args=args, option=option):
                    run = self._run(['batch'] + args + [option],
                                    {'value': [{'state': 'offline', 'stats': {'usageStats': {}}}]})
                    self.assertEqual((run.exit_code, bool(run.sent)), (0, option != '-h'))
                    self.assertNotIn('WARNING', run.stderr)

    def test_batch_retained_data_in_formula(self):
        """An autoscale formula that sets the node deallocation option to 'retaineddata' warns once, in a file and as an
        option."""
        message = (
            "When an autoscale formula sets '$NodeDeallocationOption' (or '$TVMDeallocationOption', its old name) to "
            "'retaineddata', this command may fail from 2.100.0 (June 2027) on, because Azure Batch API version "
            "2026-10-01 removes the value. Upload task data to Azure Storage in your task and use 'taskcompletion' in the "
            "formula instead.")
        files = [command for command in self.POOL_FILES if command not in ('batch pool set', 'batch pool reset')]
        self.assertEqual(self._registered('.retaineddataformula'), {
            f'{command}.retaineddataformula': message
            for command in files + ['batch pool autoscale enable', 'batch pool autoscale evaluate']})

        formula = '$TargetDedicatedNodes = 1; $NodeDeallocationOption = retaineddata;'
        for command, value, warnings in [(command, formula, 1) for command in files] + [
                ('batch pool create', '$nodedeallocationoption=RetainedData', 1),
                ('batch pool create', '$TVMDeallocationOption\n  = retaineddata;', 1),
                ('batch pool create', '$NodeDeallocationOption = taskcompletion; // retaineddata', 0)]:
            with self.subTest(command=command, formula=value):
                stderr = self._run_pool_file(command, {'enableAutoScale': True, 'autoScaleFormula': value})
                self.assertEqual(stderr.count(message), warnings)

        for action, option, value, warnings in [
                ('enable', '--auto-scale-formula', formula, 1),
                ('evaluate', '--auto-scale-formula', formula, 1),
                ('evaluate', '--json-file', formula, 1),
                ('enable', '--auto-scale-formula', '$TargetDedicatedNodes = 1;', 0)]:
            with self.subTest(action=action, option=option, formula=value):
                body = {'autoScaleFormula': value}
                run = self._run(['batch', 'pool', 'autoscale', action, '--pool-id', 'pool1', option,
                                 self._json_file(body) if option == '--json-file' else value], {'results': ''})
                self.assertEqual((run.exit_code, run.sent, run.stderr.count(message)),
                                 (0, [(f'POST /pools/pool1/{action}autoscale', body)], warnings), run.stderr)

    def test_batch_failing_check(self):
        """If the check for a pre-announcement fails, the command does and prints the same as without it."""
        for conditions, details in [(_breaking_change.CONDITIONS, [{'pool_id': 'pool1'}]),
                                    (_breaking_change.ANSWER_CONDITIONS, [{'pool_id': 'pool1'}, {'id': 'pool1'}])]:
            check = mock.Mock(side_effect=ValueError)
            with self.subTest(details=details), mock.patch.dict(conditions, broken=check), \
                    mock.patch.dict(upcoming_breaking_changes, {'batch pool show.broken': [mock.Mock(message='text')]}):
                run = self._run(['batch', 'pool', 'show', '--pool-id', 'pool1', '-o', 'json'], {'id': 'pool1'})
                check.assert_called_once_with('batch pool show', *details)
                self.assertEqual((run.exit_code, json.loads(run.stdout), run.stderr, run.sent),
                                 (0, {'id': 'pool1'}, '', [('GET /pools/pool1', None)]))

    def test_batch_node_states(self):
        """`node show` and `node list` warn once when a node is offline, `node list` also when --filter names that
        state."""
        message = (
            "If you deallocate nodes, the output will change in 2.100.0 (June 2027): these nodes can show the new states "
            "'deallocated' and 'deallocating' instead of the state they show today, also in the '--filter' of 'az batch "
            "node list'. By then, make scripts that check these nodes' state handle both new states, for example with "
            "'--query'. 'deallocating' means that it isn't finished yet.")
        self.assertEqual(self._registered('.nodestates'),
                         {'batch node list.nodestates': message, 'batch node show.nodestates': message})

        idle, offline = {'id': 'node1', 'state': 'idle'}, {'id': 'node2', 'state': 'offline'}
        for command, answer, extra_args, output, warnings in [
                ('show', offline, [], offline, 1),
                ('show', idle, [], idle, 0),
                ('list', [idle, offline, offline], [], [idle, offline, offline], 1),
                ('list', [offline], ['--query', '[].id'], ['node2'], 1),
                ('list', [idle], [], [idle], 0),
                ('list', [], ['--filter', "state eq 'offline'"], [], 1),
                ('list', [idle], ['--filter', "lastBootTime gt 2026-12-01 and state ne 'Offline'"], [idle], 1),
                ('list', [offline], ['--filter', "state eq 'offline'"], [offline], 1),
                # Not for 'idle' alone: most people who filter for idle nodes never deallocate one
                ('list', [idle], ['--filter', "state eq 'idle'"], [idle], 0),
                ('list', [offline], ['--filter', "state ne 'idle'"], [offline], 1),
                ('list', [], ['--filter', "state eq 'running'"], [], 0),
                # Without the state, as with --select, and answers that aren't nodes
                ('list', [{'id': 'node2'}], ['--select', 'id'], [{'id': 'node2'}], 0),
                ('show', {}, [], {}, 0)]:
            with self.subTest(command=command, answer=answer, args=extra_args):
                run = self._run(['batch', 'node', command, '--pool-id', 'pool1', '-o', 'json'] + extra_args + (
                    ['--node-id', 'node2'] if command == 'show' else []),
                    answer if command == 'show' else {'value': answer})
                self.assertEqual((run.exit_code, json.loads(run.stdout), run.stderr.count(message), len(run.sent)),
                                 (0, output, warnings, 1), run.stderr)

    def test_batch_refused_request(self):
        """Conditions on the request are checked before it's sent, so they also count if Azure refuses it. Those on the
        answer don't."""
        refused = {'code': 'PoolNotFound', 'message': {'lang': 'en-US', 'value': 'The specified pool does not exist.'}}
        for status_code, answer, exit_code, warnings in [(200, {'id': 'pool1'}, 0, ['WARNING: before', 'WARNING: after']),
                                                         (404, refused, 3, ['WARNING: before'])]:
            with self.subTest(status_code=status_code), \
                    mock.patch.dict(self.STATUS_CODES, {'GET /pools/pool1': status_code}), \
                    mock.patch.dict(_breaking_change.CONDITIONS, before=lambda *args: True), \
                    mock.patch.dict(_breaking_change.ANSWER_CONDITIONS, after=lambda *args: True), \
                    mock.patch.dict(upcoming_breaking_changes, {
                        f'batch pool show.{text}': [mock.Mock(message=text)] for text in ('before', 'after')}):
                run = self._run(['batch', 'pool', 'show', '--pool-id', 'pool1'], answer)
                self.assertEqual((run.exit_code, [line for line in run.stderr.splitlines() if 'WARNING' in line]),
                                 (exit_code, warnings), run.stderr)

    def test_batch_usage_stats(self):
        """`pool show` and `pool list` warn once when the answer has stats.usageStats."""
        message = (
            "The output will be changed in 2.100.0. 'stats.usageStats' will be removed, because Azure Batch API version "
            "2026-10-01 doesn't return it. 'stats.resourceStats' stays. Stop reading 'stats.usageStats' before 2.100.0 "
            "(June 2027).")
        self.assertEqual(self._registered('.usagestats'),
                         {'batch pool list.usagestats': message, 'batch pool show.usagestats': message})

        both = {'id': 'pool1', 'stats': {'usageStats': {'dedicatedCoreTime': 'PT1H'}, 'resourceStats': {}}}
        one = {'id': 'pool2', 'stats': {'resourceStats': {}}}
        for command, answer, extra_args, output, warnings in [
                ('show', both, ['--expand', 'stats'], both, 1),
                ('show', one, ['--expand', 'stats'], one, 0),
                ('show', {'id': 'pool1'}, [], {'id': 'pool1'}, 0),
                ('list', [one, both, both], ['--expand', 'stats'], [one, both, both], 1),
                ('list', [{'id': 'pool3', 'stats': None}, both], ['--expand', 'stats', '--query', '[].id'],
                 ['pool3', 'pool1'], 1),
                ('list', [one, {'id': 'pool3'}], ['--expand', 'stats'], [one, {'id': 'pool3'}], 0),
                ('list', [], ['--expand', 'stats'], [], 0)]:
            with self.subTest(command=command, answer=answer, args=extra_args):
                run = self._run(['batch', 'pool', command, '-o', 'json'] + extra_args + (
                    ['--pool-id', 'pool1'] if command == 'show' else []), answer if command == 'show' else {'value': answer})
                self.assertEqual((run.exit_code, json.loads(run.stdout), run.stderr.count(message), len(run.sent)),
                                 (0, output, warnings, 1), run.stderr)
