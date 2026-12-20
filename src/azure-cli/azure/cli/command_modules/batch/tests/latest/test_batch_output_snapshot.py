# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""The whole output of `az batch` commands, in -o json and -o table, compared with data/output_snapshot/expected.json.

Each command runs in this process with its HTTP requests answered from data/output_snapshot/responses.json: for every
model the commands print, a service answer with every field the SDK's model knows filled in, each with its own value
where the type allows (generated once from the models of azure-batch 15.0.0b1 and azure-mgmt-batch 19.0.0). The SDK
turns the answer into its model and the module's real output code prints it, as for customers. So a key that is
renamed, dropped or added, a value printed with another type or format, or a changed table fails this test, for
example after an SDK update. Two list commands get their answer in two pages, to check that the next page is read.

To write expected.json instead (for example after a change that should change the output), set
BATCH_UPDATE_OUTPUT_SNAPSHOT=1, run the test, and review the diff.
"""

import difflib
import io
import json
import os
import shlex
import unittest
from unittest import mock
from urllib.parse import parse_qsl, quote, urlsplit

import requests
from urllib3 import HTTPResponse
from azure.core.pipeline import PipelineContext, PipelineResponse
from azure.core.rest._requests_basic import RestRequestsTransportResponse

from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.cli.testsdk.patches import (MOCKED_SUBSCRIPTION_ID, patch_load_cached_subscriptions,
                                       patch_retrieve_token_for_user)

DATA = os.path.join(os.path.dirname(__file__), 'data')
SNAPSHOT = os.path.join(DATA, 'output_snapshot', 'expected.json')
UPDATE_SNAPSHOT = os.environ.get('BATCH_UPDATE_OUTPUT_SNAPSHOT') == '1'
with open(os.path.join(DATA, 'output_snapshot', 'responses.json'), encoding='utf-8') as _file:
    ANSWERS = json.load(_file)

ENDPOINT = 'https://test1.westus.batch.azure.com'
ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==', '--account-endpoint', ENDPOINT]
SUBSCRIPTION = f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/providers/Microsoft.Batch'
ACCOUNTS = f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/resourceGroups/rg1/providers/Microsoft.Batch/batchAccounts'
ACCOUNT = f'{ACCOUNTS}/account1'
NEXT_PAGE = '$skiptoken=page2'
# The service returns file properties as response headers
FILE_HEADERS = {
    'Content-Length': '17', 'Content-Type': 'text/plain', 'Last-Modified': 'Tue, 17 Nov 2026 09:30:00 GMT',
    'ocp-creation-time': 'Tue, 17 Nov 2026 08:00:00 GMT', 'ocp-batch-file-isdirectory': 'False',
    'ocp-batch-file-mode': '0o100644', 'ocp-batch-file-url': quote(f'{ENDPOINT}/jobs/job1/tasks/task1/files/stdout.txt',
                                                                    safe='')}

# Command line: the answer to each request (method, path, and the page if not the first). A model name is answered
# with its responses.json entry, a list with one model name with a list of that entry, and a tuple is (status code,
# body, headers).
CASES = {
    'batch application summary list': {'GET /applications': ['BatchApplication']},
    'batch application summary show --application-id app1': {'GET /applications/app1': 'BatchApplication'},
    'batch job list': {'GET /jobs': ['BatchJob']},
    'batch job prep-release-status list --job-id job1': {
        'GET /jobs/job1/jobpreparationandreleasetaskstatus': ['BatchJobPreparationAndReleaseTaskStatus']},
    'batch job show --job-id job1': {'GET /jobs/job1': 'BatchJob'},
    'batch job task-counts show --job-id job1': {'GET /jobs/job1/taskcounts': 'BatchTaskCountsResult'},
    'batch job-schedule list': {'GET /jobschedules': ['BatchJobSchedule']},
    'batch job-schedule show --job-schedule-id schedule1': {'GET /jobschedules/schedule1': 'BatchJobSchedule'},
    'batch node file list --pool-id pool1 --node-id node1': {'GET /pools/pool1/nodes/node1/files': ['BatchNodeFile']},
    'batch node file show --pool-id pool1 --node-id node1 --file-path stdout.txt': {
        'HEAD /pools/pool1/nodes/node1/files/stdout.txt': (200, None, FILE_HEADERS)},
    'batch node list --pool-id pool1': {'GET /pools/pool1/nodes': ['BatchNode']},
    'batch node remote-login-settings show --pool-id pool1 --node-id node1': {
        'GET /pools/pool1/nodes/node1/remoteloginsettings': 'BatchNodeRemoteLoginSettings'},
    'batch node service-logs upload --pool-id pool1 --node-id node1 --container-url https://account1.blob.core.'
    'windows.net/logs --start-time 2026-11-01T00:00:00Z': {
        'POST /pools/pool1/nodes/node1/uploadbatchservicelogs': 'UploadBatchServiceLogsResult'},
    'batch node show --pool-id pool1 --node-id node1': {'GET /pools/pool1/nodes/node1': 'BatchNode'},
    'batch pool autoscale evaluate --pool-id pool1 --auto-scale-formula $TargetDedicatedNodes=1': {
        'POST /pools/pool1/evaluateautoscale': 'AutoScaleRun'},
    'batch pool list': {
        'GET /pools': (200, {'value': [ANSWERS['BatchPool']],
                             'odata.nextLink': f'{ENDPOINT}/pools?api-version=2024-02-01.19.0&{NEXT_PAGE}'}, None),
        f'GET /pools?{NEXT_PAGE}': (200, {'value': [{'id': 'pool2', 'displayName': 'Pool 2',
                                                     'vmSize': 'standard_d2s_v3'}]}, None)},
    'batch pool node-counts list': {'GET /nodecounts': ['BatchPoolNodeCounts']},
    'batch pool reset --pool-id pool1 --start-task-command-line hostname': {
        'POST /pools/pool1/updateproperties': (204, None, None), 'GET /pools/pool1': 'BatchPool'},
    'batch pool show --pool-id pool1': {'GET /pools/pool1': 'BatchPool'},
    'batch pool supported-images list': {'GET /supportedimages': ['BatchSupportedImage']},
    'batch task create --job-id job1 --json-file {data}/batchCreateMultiTasks.json': {
        'POST /jobs/job1/addtaskcollection': 'BatchTaskAddCollectionResult'},
    'batch task create --job-id job1 --task-id task1 --command-line hostname': {
        'POST /jobs/job1/tasks': (201, None, None), 'GET /jobs/job1/tasks/task1': 'BatchTask'},
    'batch task file list --job-id job1 --task-id task1': {'GET /jobs/job1/tasks/task1/files': ['BatchNodeFile']},
    'batch task file show --job-id job1 --task-id task1 --file-path stdout.txt': {
        'HEAD /jobs/job1/tasks/task1/files/stdout.txt': (200, None, FILE_HEADERS)},
    'batch task list --job-id job1': {'GET /jobs/job1/tasks': ['BatchTask']},
    'batch task show --job-id job1 --task-id task1': {'GET /jobs/job1/tasks/task1': 'BatchTask'},
    'batch task subtask list --job-id job1 --task-id task1': {
        'GET /jobs/job1/tasks/task1/subtasksinfo': ['BatchSubtask']},
    # Management plane
    'batch account identity show -g rg1 -n account1': {f'GET {ACCOUNT}': 'BatchAccount'},
    'batch account keys list -g rg1 -n account1': {f'POST {ACCOUNT}/listKeys': 'BatchAccountKeys'},
    'batch account keys renew -g rg1 -n account1 --key-name Primary': {
        f'POST {ACCOUNT}/regenerateKeys': 'BatchAccountKeys'},
    'batch account list -g rg1': {
        f'GET {ACCOUNTS}': (200, {'value': [ANSWERS['BatchAccount']],
                                  'nextLink': f'https://management.azure.com{ACCOUNTS}?{NEXT_PAGE}'}, None),
        f'GET {ACCOUNTS}?{NEXT_PAGE}': (
            200, {'value': [{'id': f'{ACCOUNTS}/account2', 'name': 'account2', 'location': 'westus'}]}, None)},
    'batch account network-profile network-rule list -g rg1 -n account1': {f'GET {ACCOUNT}': 'BatchAccount'},
    'batch account network-profile show -g rg1 -n account1': {f'GET {ACCOUNT}': 'BatchAccount'},
    'batch account outbound-endpoints -g rg1 -n account1': {
        f'GET {ACCOUNT}/outboundNetworkDependenciesEndpoints': ['OutboundEnvironmentEndpoint']},
    'batch account show -g rg1 -n account1': {f'GET {ACCOUNT}': 'BatchAccount'},
    'batch application list -g rg1 -n account1': {
        f'GET {ACCOUNT}': 'BatchAccount', f'GET {ACCOUNT}/applications': ['Application']},
    'batch application package list -g rg1 -n account1 --application-name app1': {
        f'GET {ACCOUNT}': 'BatchAccount', f'GET {ACCOUNT}/applications/app1/versions': ['ApplicationPackage']},
    'batch application package show -g rg1 -n account1 --application-name app1 --version-name 1.0': {
        f'GET {ACCOUNT}': 'BatchAccount', f'GET {ACCOUNT}/applications/app1/versions/1.0': 'ApplicationPackage'},
    'batch application show -g rg1 -n account1 --application-name app1': {
        f'GET {ACCOUNT}': 'BatchAccount', f'GET {ACCOUNT}/applications/app1': 'Application'},
    'batch location list-skus -l westus': {
        f'GET {SUBSCRIPTION}/locations/westus/virtualMachineSkus': ['SupportedSku']},
    'batch location quotas show -l westus': {f'GET {SUBSCRIPTION}/locations/westus/quotas': 'BatchLocationQuota'},
    'batch private-endpoint-connection list -g rg1 --account-name account1': {
        f'GET {ACCOUNT}/privateEndpointConnections': ['PrivateEndpointConnection']},
    'batch private-endpoint-connection show -g rg1 --account-name account1 -n connection1': {
        f'GET {ACCOUNT}/privateEndpointConnections/connection1': 'PrivateEndpointConnection'},
    'batch private-link-resource list -g rg1 --account-name account1': {
        f'GET {ACCOUNT}/privateLinkResources': ['PrivateLinkResource']},
    'batch private-link-resource show -g rg1 --account-name account1 -n batchAccount': {
        f'GET {ACCOUNT}/privateLinkResources/batchAccount': 'PrivateLinkResource'},
}


def _answer(spec, data_plane):
    if isinstance(spec, tuple):
        return spec
    if isinstance(spec, list):
        return 200, {'value': [ANSWERS[spec[0]]]}, None
    if data_plane:  # The Batch service sends OData metadata with each single object
        return 200, {'odata.metadata': f'{ENDPOINT}/$metadata#{spec}/@Element', **ANSWERS[spec]}, None
    return 200, ANSWERS[spec], None


def _lines(output, output_format):
    if output is None:
        return []
    return json.dumps(output, indent=2, sort_keys=True).splitlines() if output_format == 'json' else output


class TestBatchOutputSnapshot(unittest.TestCase):

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config, and no check for a newer az
        # (a network call)
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        for patch in (mock.patch.dict(os.environ, environ, clear=True),
                      mock.patch('azure.cli.core.util.handle_version_update')):
            patch.start()
            self.addCleanup(patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        # A signed-in subscription for the management commands, as in playback tests
        patch_load_cached_subscriptions(self)
        patch_retrieve_token_for_user(self)

    def _output(self, command, answers, output_format):
        """Run the command; return its JSON output, or its table output as a list of lines."""
        unexpected = []
        answered = set()

        def run(request, **kwargs):  # pylint: disable=unused-argument
            url = urlsplit(request.url)
            page = dict(parse_qsl(url.query)).get('$skiptoken')
            key = f'{request.method} {url.path}' + (f'?$skiptoken={page}' if page else '')
            # Each request once, so a list that asks for the same page again fails instead of looping
            if key not in answers or key in answered:
                unexpected.append(key)
                raise AssertionError(f'Unexpected request: {key}')
            answered.add(key)
            status_code, body, headers = _answer(answers[key], data_plane=not url.path.startswith('/subscriptions/'))
            internal_response = requests.Response()
            internal_response.status_code = status_code
            internal_response.headers.update(headers or {'Content-Type': 'application/json'})
            internal_response.raw = HTTPResponse(body=io.BytesIO(b'' if body is None else json.dumps(body).encode()),
                                                 preload_content=False)
            # The response azure-core's requests transport returns, read in full as for a call without streaming
            response = RestRequestsTransportResponse(request=request, internal_response=internal_response)
            response.read()
            return PipelineResponse(request, response, PipelineContext(None))

        args = [arg.format(data=DATA) for arg in shlex.split(command)] + ['-o', output_format]
        if not any(path.split()[1].startswith('/subscriptions/') for path in answers):
            args += ACCOUNT_ARGS
        output = io.StringIO()
        with mock.patch('azure.core.pipeline.Pipeline.run', side_effect=run):
            exit_code = self.cli.invoke(args, out_file=output)
        self.assertEqual(unexpected, [], command)
        self.assertEqual(exit_code, 0, command)
        return json.loads(output.getvalue()) if output_format == 'json' else output.getvalue().splitlines()

    def test_batch_output_matches_snapshot(self):
        current = {command: {output_format: self._output(command, answers, output_format)
                             for output_format in ('json', 'table')}
                   for command, answers in CASES.items()}
        if UPDATE_SNAPSHOT:
            with open(SNAPSHOT, 'w', encoding='utf-8', newline='\n') as f:
                json.dump(current, f, indent=2, sort_keys=True)
                f.write('\n')
            self.skipTest(f'Wrote {SNAPSHOT}')
        with open(SNAPSHOT, encoding='utf-8') as f:
            saved = json.load(f)

        differences = []
        for command in sorted(set(saved) | set(current)):
            for output_format in ('json', 'table'):
                # Compared as text: as Python values, 10 == 10.0 and 1 == True
                before = _lines(saved.get(command, {}).get(output_format), output_format)
                after = _lines(current.get(command, {}).get(output_format), output_format)
                if before != after:
                    differences.append(f'===== az {command} -o {output_format}')
                    differences.extend(difflib.unified_diff(before, after, 'saved', 'now', lineterm='', n=1))
        if differences:
            self.fail('The az batch output changed. If that is intended, update ' + SNAPSHOT +
                      ' (set BATCH_UPDATE_OUTPUT_SNAPSHOT=1 and run this test):\n' + '\n'.join(differences))
