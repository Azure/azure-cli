# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import json
import unittest
from unittest import mock
from urllib.parse import urlsplit

import requests
from urllib3 import HTTPResponse
from azure.core.pipeline import PipelineContext, PipelineResponse
from azure.core.rest._requests_basic import RestRequestsTransportResponse

from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.cli.testsdk.patches import (MOCKED_SUBSCRIPTION_ID, patch_load_cached_subscriptions,
                                       patch_retrieve_token_for_user)

PROVIDERS = f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/resourceGroups/rg1/providers'
POOL = f'{PROVIDERS}/Microsoft.Batch/batchAccounts/account1/pools/pool1'
ID1, ID2, ID3 = (f'{PROVIDERS}/Microsoft.ManagedIdentity/userAssignedIdentities/My_Identity{n}' for n in (1, 2, 3))
ETAG = 'W/"0x8DE45A1B2C3D4E5"'

# What the commands send: the request, its If-Match header and its body
GET = (f'GET {POOL}', None, None)


def _patch(identity, if_match=None):
    return f'PATCH {POOL}', if_match, {'identity': identity}


def _identity(*ids):
    """A pool's identity as Azure returns it"""
    return {'type': 'UserAssigned',
            'userAssignedIdentities': {key: {'clientId': 'client1', 'principalId': 'principal1'} for key in ids}}


def _pool(identity, **properties):
    """Azure's answer with this pool, which has no nodes unless the properties say so"""
    return 200, {'id': POOL, 'name': 'pool1', 'etag': ETAG, 'identity': identity, 'properties': {
        'allocationState': 'Steady', 'currentDedicatedNodes': 0, 'currentLowPriorityNodes': 0, **properties}}


def _resize(state, dedicated_nodes, low_priority_nodes):
    """The properties of a pool whose last or current resize has these targets"""
    return {'allocationState': state, 'resizeOperationStatus': {
        'targetDedicatedNodes': dedicated_nodes, 'targetLowPriorityNodes': low_priority_nodes}}


class TestBatchPoolIdentity(unittest.TestCase):
    """Run the `batch pool identity` commands with the HTTP pipeline mocked, and check the requests they send to the
    management API, what they print, and their warning and errors."""

    COMMAND_LOGGER = 'cli.azure.cli.command_modules.batch.custom'
    ERROR_LOGGER = 'cli.azure.cli.core.azclierror'

    def setUp(self):
        # No check for a newer az (a network call)
        version_patch = mock.patch('azure.cli.core.util.handle_version_update')
        version_patch.start()
        self.addCleanup(version_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        # A signed-in subscription, as in playback tests
        patch_load_cached_subscriptions(self)
        patch_retrieve_token_for_user(self)

    def _run(self, command, *answers, exit_code=0):
        """Run `batch pool identity <command>` for the pool, with these answers from Azure, one for each request.
        Return the requests, and the output as JSON (None if nothing is printed)."""
        sent, next_answer = [], iter(answers)

        def run(request, **_):
            sent.append((f'{request.method} {urlsplit(request.url).path}', request.headers.get('If-Match'),
                         json.loads(request.content) if request.content else None))
            status_code, body = next(next_answer)
            internal_response = requests.Response()
            internal_response.status_code = status_code
            internal_response.headers['Content-Type'] = 'application/json'
            internal_response.raw = HTTPResponse(body=io.BytesIO(json.dumps(body).encode()), preload_content=False)
            response = RestRequestsTransportResponse(request=request, internal_response=internal_response)
            response.read()
            return PipelineResponse(request, response, PipelineContext(None))

        output = io.StringIO()
        args = f'batch pool identity {command} -g rg1 --account-name account1 --pool-id pool1 -o json'.split()
        with mock.patch('azure.core.pipeline.Pipeline.run', side_effect=run):
            self.assertEqual(self.cli.invoke(args, out_file=output), exit_code)
        return sent, json.loads(output.getvalue() or 'null')

    def test_batch_pool_identity_assign(self):
        # The pool already has a third identity, which the request doesn't name
        sent, output = self._run(f'assign --user-assigned {ID1} {ID2}', _pool(_identity(ID1, ID2, ID3)))
        self.assertEqual(sent, [_patch({'type': 'UserAssigned', 'userAssignedIdentities': {ID1: {}, ID2: {}}})])
        self.assertEqual(output, _identity(ID1, ID2, ID3))

    def test_batch_pool_identity_remove(self):
        # Not the pool's first identity, and named twice, once with other capital letters
        sent, output = self._run(f'remove --yes --user-assigned {ID2.lower()} {ID2}', _pool(_identity(ID1, ID2)),
                                 _pool(_identity(ID1)))
        self.assertEqual(sent, [GET, _patch({'type': 'UserAssigned', 'userAssignedIdentities': {ID2: None}}, ETAG)])
        self.assertEqual(output, _identity(ID1))

    def test_batch_pool_identity_remove_all(self):
        answers = _pool(_identity(ID1, ID2)), _pool({'type': 'None'})
        # Without a value, which could be an empty shell variable: a warning says that all go
        with self.assertLogs(self.COMMAND_LOGGER, 'WARNING') as logs:
            without_value = self._run('remove --yes --user-assigned', *answers)
        self.assertEqual(logs.records[0].getMessage(), "Removing all identities from pool 'pool1'.")
        with self.assertNoLogs(self.COMMAND_LOGGER, 'WARNING'):
            by_id = self._run(f'remove --yes --user-assigned {ID2.upper()} {ID1}', *answers)
        for sent, output in (without_value, by_id):
            self.assertEqual(sent, [GET, _patch({'type': 'None'}, ETAG)])
            self.assertEqual(output, {'type': 'None', 'userAssignedIdentities': None})

    def test_batch_pool_identity_remove_unknown(self):
        # Nothing is sent, not even for the identity that the pool has
        for identity, unknown in ((_identity(ID1, ID2), ID3), ({'type': 'None'}, f'{ID1}, {ID3}'),
                                  (None, f'{ID1}, {ID3}')):
            with self.subTest(identity=identity):
                with self.assertLogs(self.ERROR_LOGGER, 'ERROR') as logs:
                    sent, _ = self._run(f'remove --yes --user-assigned {ID1} {ID3}', _pool(identity), exit_code=1)
                self.assertEqual(sent, [GET])
                self.assertIn(f"Pool 'pool1' doesn't have these identities: {unknown}. Nothing was removed.",
                              logs.output[0])

    def test_batch_pool_identity_remove_from_changed_pool(self):
        # Somebody changed the pool after the command read it: the error comes through, without a second try
        error = {'error': {'code': 'ConditionNotMet', 'message': 'The pool has changed.'}}
        with self.assertLogs(self.ERROR_LOGGER, 'ERROR') as logs:
            sent, _ = self._run('remove --yes --user-assigned', _pool(_identity(ID1)), (412, error), exit_code=1)
        self.assertEqual(sent, [GET, _patch({'type': 'None'}, ETAG)])
        self.assertIn('(ConditionNotMet) The pool has changed.', logs.output[0])

    def test_batch_pool_identity_warns_about_nodes(self):
        # The last two pools are adding their first nodes
        for nodes in ({'currentDedicatedNodes': 3}, {'currentLowPriorityNodes': 1}, _resize('Resizing', 2, 0),
                      _resize('Stopping', 0, 1)):
            with self.subTest(nodes=nodes):
                with self.assertLogs(self.COMMAND_LOGGER, 'WARNING') as logs:
                    sent, _ = self._run(f'assign --user-assigned {ID1}', _pool(_identity(ID1), **nodes))
                self.assertEqual(len(sent), 1)
                self.assertEqual(logs.records[0].getMessage(),
                                 "Pool 'pool1' has nodes, or is adding some. These nodes don't get the change, and "
                                 "new nodes can miss it too. To update all nodes, scale the pool to 0 dedicated and "
                                 "0 low-priority nodes, and then up again.")

    def test_batch_pool_identity_without_nodes(self):
        # New pools, which are also 'Resizing' at first, and one whose last resize ended without a node
        for nodes in ({'allocationState': 'Resizing'}, _resize('Resizing', 0, 0), _resize('Steady', 2, 0)):
            with self.subTest(nodes=nodes), self.assertNoLogs(self.COMMAND_LOGGER, 'WARNING'):
                self._run(f'assign --user-assigned {ID1}', _pool(_identity(ID1), **nodes))

    def test_batch_pool_identity_show(self):
        self.assertEqual(self._run('show', _pool(_identity(ID1))), ([GET], _identity(ID1)))
        self.assertEqual(self._run('show', _pool(None)), ([GET], None))

    def test_batch_pool_identity_sends_nothing(self):
        # 'remove' asks first
        with mock.patch('knack.commands.prompt_y_n', return_value=False) as prompt:
            self.assertEqual(self._run('remove --user-assigned', exit_code=1), ([], None))
        prompt.assert_called_once()
        # Both need --user-assigned, so 'remove' alone doesn't remove all
        for command in ('assign', 'assign --user-assigned', 'remove --yes'):
            with self.subTest(command=command), self.assertRaises(SystemExit) as ex:
                self._run(command)
            self.assertEqual(ex.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
