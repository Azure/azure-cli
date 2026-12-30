# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""Compare all requests from Batch management commands, including lookups and follow-up calls.

To accept an intentional change, run with BATCH_UPDATE_MGMT_REQUEST_SNAPSHOT=1 and review the JSON diff.
"""

import io
import json
import os
import shlex
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

from urllib3 import HTTPResponse

from azure.cli.command_modules.batch import BatchCommandsLoader
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.cli.testsdk.patches import (MOCKED_SUBSCRIPTION_ID, patch_load_cached_subscriptions,
                                       patch_retrieve_token_for_user)

SNAPSHOT = os.path.join(os.path.dirname(__file__), 'data', 'mgmt_request_snapshot.json')
UPDATE = 'BATCH_UPDATE_MGMT_REQUEST_SNAPSHOT'
HINT = f'For an intentional change, set {UPDATE}=1, rerun and review the diff.'
GROUP = f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/resourceGroups/rg1/providers'
IDENTITY = f'{GROUP}/Microsoft.ManagedIdentity/userAssignedIdentities/id1'
STORAGE = f'{GROUP}/Microsoft.Storage/storageAccounts/store1'
ACCOUNT = '-g rg1 -n account1'
APP = f'{ACCOUNT} --application-name app1'
PACKAGE = f'{APP} --version-name 1.0'
PRIVATE = '-g rg1 --account-name account1'
ENCRYPTION = ('--encryption-key-source Microsoft.KeyVault '
              '--encryption-key-identifier https://vault1.vault.azure.net/keys/k1/v1')
COMMANDS = [
    'batch account list',
    'batch account list -g rg1',
    f'batch account show {ACCOUNT}',
    f'batch account create {ACCOUNT} -l westus',
    f'batch account create {ACCOUNT} -l westus --mi-system-assigned false',
    f'batch account create {ACCOUNT} -l westus --storage-account store1 --public-network-access Disabled '
    f'--tags project=test --mi-user-assigned {IDENTITY} {ENCRYPTION}',
    f'batch account create {ACCOUNT} -l westus --keyvault vault1 --mi-system-assigned true '
    '--encryption-key-source Microsoft.Batch --no-wait',
    f'batch account set {ACCOUNT} --tags project=test',
    f'batch account set {ACCOUNT} --storage-account {STORAGE} --public-network-access Enabled {ENCRYPTION}',
    f'batch account delete {ACCOUNT} --yes',
    f'batch account delete {ACCOUNT} --yes --no-wait',
    f'batch account autostorage-keys sync {ACCOUNT}',
    f'batch account keys list {ACCOUNT}',
    f'batch account keys renew {ACCOUNT} --key-name Secondary',
    f'batch account outbound-endpoints {ACCOUNT}',
    f'batch account identity show {ACCOUNT}',
    f'batch account identity assign {ACCOUNT} --system-assigned',
    f'batch account identity assign {ACCOUNT} --user-assigned {IDENTITY}',
    f'batch account identity remove {ACCOUNT} --system-assigned --yes',
    f'batch account identity remove {ACCOUNT} --user-assigned {IDENTITY} --yes',
    f'batch account network-profile show {ACCOUNT}',
    f'batch account network-profile network-rule list {ACCOUNT}',
    'batch account network-profile set -g rg1 -n newaccount --profile BatchAccount --default-action Deny',
    'batch account network-profile network-rule add -g rg1 -n newaccount --profile NodeManagement '
    '--ip-address 192.0.2.1',
    f'batch application list {ACCOUNT} --maxresults 2',
    f'batch application show {APP}',
    f'batch application create {APP}',
    f'batch application set {APP}',
    f'batch application set {APP} --allow-updates false',
    f'batch application set {APP} --allow-updates true --default-version 1.0 --display-name "My app"',
    f'batch application delete {APP} --yes',
    f'batch application package list {APP} --maxresults 3',
    f'batch application package show {PACKAGE}',
    f'batch application package create {PACKAGE} --package-file app.zip',
    f'batch application package create {ACCOUNT} --application-name newapp --version-name 2.0 --package-file app.zip',
    f'batch application package activate {PACKAGE} --format zip',
    f'batch application package delete {PACKAGE} --yes',
    'batch location quotas show -l westus',
    'batch location list-skus -l westus --maxresults 4 --filter "familyName eq \'standardDSv3Family\'"',
    f'batch private-endpoint-connection list {PRIVATE} --maxresults 5',
    f'batch private-endpoint-connection show {PRIVATE} -n connection1',
    f'batch private-link-resource list {PRIVATE} --maxresults 6',
    f'batch private-link-resource show {PRIVATE} -n batchAccount',
    f'batch account login {ACCOUNT}',
    f'batch account login {ACCOUNT} --shared-key-auth',
    'batch account show',
]
for _profile in ('BatchAccount', 'NodeManagement'):
    COMMANDS.extend([
        f'batch account network-profile set {ACCOUNT} --profile {_profile} --default-action Deny',
        f'batch account network-profile network-rule add {ACCOUNT} --profile {_profile} --ip-address 192.0.2.0/24',
        f'batch account network-profile network-rule delete {ACCOUNT} --profile {_profile} '
        '--ip-address 192.0.2.1 --yes',
    ])

ACCESS = {'defaultAction': 'Allow', 'ipRules': [{'action': 'Allow', 'value': '192.0.2.1'}]}
ACCOUNT_BODY = {
    'name': 'account1', 'location': 'westus',
    'identity': {'type': 'SystemAssigned,UserAssigned', 'principalId': 'system-principal', 'tenantId': 'tenant',
                 'userAssignedIdentities': {IDENTITY: {'principalId': 'user-principal', 'clientId': 'client'}}},
    'properties': {'accountEndpoint': 'account1.westus.batch.azure.com', 'provisioningState': 'Succeeded',
                   'autoStorage': {'storageAccountId': STORAGE},
                   'networkProfile': {'accountAccess': ACCESS, 'nodeManagementAccess': ACCESS}},
}
BLOB = 'store1.blob.core.windows.net'
COLLECTIONS = ('/batchAccounts', '/applications', '/versions', '/outboundNetworkDependenciesEndpoints',
               '/virtualMachineSkus', '/privateEndpointConnections', '/privateLinkResources')


def _page(url):
    items = [ACCOUNT_BODY] if url.path.endswith('/batchAccounts') else [{'name': 'item1'}]
    if '$skiptoken' in dict(parse_qsl(url.query)):
        return {'value': []}
    return {'value': items, 'nextLink': f'https://management.azure.com{url.path}?{url.query}&$skiptoken=page2'}


def _account_operation(method, url, headers):
    if method == 'PUT':
        path = f'{url.path}/operationResults/create'
    else:
        path = (f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/providers/Microsoft.Batch/locations/westus'
                '/accountOperationResults/delete')
    headers.update({'Location': f'https://management.azure.com{path}?{url.query}', 'Retry-After': '0'})
    return 202, None


def _answer(method, url, headers):  # pylint: disable=too-many-return-statements,too-many-branches
    path = url.path
    if url.netloc == BLOB:
        return 201, None
    if path.endswith('/batchAccounts/account1') and method in ('PUT', 'DELETE'):
        return _account_operation(method, url, headers)
    if method == 'DELETE' or path.endswith(('/syncAutoStorageKeys', '/accountOperationResults/delete')):
        return 204, None
    if path.endswith(('/batchAccounts/account1', '/operationResults/create')):
        return 200, ACCOUNT_BODY
    if path.endswith('/batchAccounts/newaccount'):
        return 200, {'name': 'newaccount', 'location': 'westus', 'properties': {}}
    if path.endswith(COLLECTIONS):
        return 200, _page(url)
    if path.endswith(('/listKeys', '/regenerateKeys')):
        return 200, {'primary': 'fake', 'secondary': 'fake2'}
    if path.endswith('/storageAccounts/store1'):
        return 200, {'id': STORAGE}
    if path.endswith('/vaults/vault1'):
        return 200, {'id': path, 'properties': {'vaultUri': 'https://vault1.vault.azure.net/'}}
    if method == 'GET' and path.endswith('/applications/newapp'):
        return 404, {'error': {'code': 'NotFound', 'message': 'Application not found'}}
    if '/versions/' in path:
        return 200, {'properties': {'storageUrl': f'https://{BLOB}/packages/app.zip'}}
    return 200, {}


def _save(version, cases):
    with open(SNAPSHOT, 'w', encoding='utf-8', newline='\n') as snapshot:
        snapshot.write('{\n  "api-version": ' + json.dumps(version) + ',\n  "commands": {\n')
        rows = []
        for command, requests in cases.items():
            lines = ',\n'.join('      ' + json.dumps(request, sort_keys=True) for request in requests)
            rows.append(f'    {json.dumps(command)}: [\n{lines}]')
        snapshot.write(',\n'.join(rows) + '\n  }\n}\n')


class TestBatchManagementRequests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(rmtree_with_retry, folder)
        environ = {k: v for k, v in os.environ.items() if not k.startswith('AZURE_') and k != 'ARM_CLOUD_METADATA_URL'}
        environ['NETRC'] = os.path.join(folder, 'no-netrc')
        self.sent = []
        self.versions = []
        for patch in (mock.patch.dict(os.environ, environ, clear=True),
                      mock.patch('azure.cli.core.cloud.CLOUD_CONFIG_FILE', os.path.join(folder, 'clouds.config')),
                      mock.patch('azure.cli.core.util.handle_version_update'),
                      mock.patch('urllib.request.urlopen', side_effect=AssertionError('Unexpected network call')),
                      mock.patch('requests.adapters.HTTPAdapter.send', autospec=True, side_effect=self._send)):
            patch.start()
            self.addCleanup(patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        patch_load_cached_subscriptions(self)
        patch_retrieve_token_for_user(self)
        self.package = os.path.join(self.cli.config.config_dir, 'app.zip')
        with open(self.package, 'wb') as package:
            package.write(b'package contents')

    def _send(self, adapter, request, *_args, **_kwargs):
        url = urlsplit(request.url)
        self.assertIn(url.netloc, ('management.azure.com', BLOB))
        self.assertLess(len(self.sent), 12, 'Too many requests for one command')
        query = parse_qsl(url.query, keep_blank_values=True)
        if '/providers/Microsoft.Batch/' in url.path:
            self.versions.append((url.path, [v for k, v in query if k == 'api-version']))
        record = {'method': request.method, 'host': url.netloc, 'path': url.path,
                  'query': sorted((k, v) for k, v in query if k != 'api-version')}
        if 'Content-Type' in request.headers:
            record['content-type'] = request.headers['Content-Type']
        if request.body:
            record['body'] = request.body.decode() if url.netloc == BLOB else json.loads(request.body)
        self.sent.append(record)
        headers = {'Content-Type': 'application/json'}
        status, body = _answer(request.method, url, headers)
        data = b'' if body is None else json.dumps(body).encode()
        headers['Content-Length'] = str(len(data))
        raw = HTTPResponse(body=io.BytesIO(data), headers=headers, status=status, preload_content=False,
                           decode_content=False, request_method=request.method)
        return adapter.build_response(request, raw)

    def _requests(self, command):
        self.sent = []
        if command == 'batch account show':
            self.cli.config.set_value('batch', 'endpoint', 'https://account1.westus.batch.azure.com/')
        args = [self.package if arg == 'app.zip' else arg for arg in shlex.split(command)]
        self.assertEqual(self.cli.invoke(args, out_file=io.StringIO()), 0, command)
        self.assertTrue(self.sent, command)
        return self.sent

    def test_batch_management_requests(self):
        table = BatchCommandsLoader(self.cli).load_command_table([])
        data_plane = ('batch application summary ', 'batch job ', 'batch job-schedule ', 'batch node ',
                      'batch pool ', 'batch task ')
        self.assertEqual({name for name in table if not name.startswith(data_plane)},
                         {command.split(' -', 1)[0] for command in COMMANDS})
        current = {command: self._requests(command) for command in COMMANDS}
        self.assertTrue(self.versions)
        version = self.versions[0][1]
        self.assertEqual(len(version), 1, HINT)
        self.assertTrue(version[0], HINT)
        for path, versions in self.versions:
            self.assertEqual(versions, version, f'{path}: {HINT}')
        if os.environ.get(UPDATE) == '1':
            _save(version[0], current)
            self.skipTest(f'Wrote {SNAPSHOT}')
        with open(SNAPSHOT, encoding='utf-8') as snapshot:
            saved = json.load(snapshot)
        self.assertEqual(saved['api-version'], version[0], HINT)
        self.assertEqual(saved['commands'].keys(), current.keys(), HINT)
        for command, requests in current.items():
            with self.subTest(command=command):
                # Compare as JSON so that true, 1 and 1.0 are distinct.
                self.assertMultiLineEqual(json.dumps(saved['commands'][command], indent=2, sort_keys=True),
                                          json.dumps(requests, indent=2, sort_keys=True), HINT)
