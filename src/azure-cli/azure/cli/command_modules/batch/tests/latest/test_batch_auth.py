# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""Which credential `az batch` data-plane commands use, checked without a network.

Each command runs in this process with requests.Session.send mocked, so azure-core's policies, including the Batch
shared key signing and the token policy, build the request as for customers. Signing in is mocked below azure-cli's
own credential adaptor: the `az login` credential gives a fake token and records the scopes it was asked for.
"""

import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import requests
from urllib3 import HTTPResponse

import azure.batch
from azure.cli.core.auth.credential_adaptor import CredentialAdaptor
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry

ENDPOINT = 'https://test1.westus.batch.azure.com'
KEY = 'ZmFrZV9hY29jdW50X2tleQ=='
SUBSCRIPTION = '00000000-0000-0000-0000-000000000000'
TENANT = '00000000-0000-0000-0000-000000000001'


class FakeMsalCredential:
    """The credential under `az login`: gives a fake token and records the scopes asked for."""

    def __init__(self):
        self.scopes = []

    def acquire_token(self, scopes, **kwargs):  # pylint: disable=unused-argument
        self.scopes.append(tuple(scopes))
        return {'access_token': 'fake-token', 'token_type': 'Bearer', 'expires_in': 3600}


class TestBatchDataPlaneAuth(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(rmtree_with_retry, self.folder)

    def _run(self, command, environ=None, config=None):
        """Run the command. Return its exit code, the Authorization header of each request it sent, the scopes of each
        token it asked for, and the credential its Batch client got. `environ` sets environment variables, such as
        AZURE_BATCH_ACCESS_KEY or AZURE_CLOUD_NAME, and `config` the [batch] settings of the CLI config."""
        authorization, clients = [], []
        msal_credential = FakeMsalCredential()
        batch_client = azure.batch.BatchClient

        def send(session, request, **kwargs):  # pylint: disable=unused-argument
            authorization.append(request.headers.get('Authorization'))
            response = requests.Response()
            response.status_code = 200
            response.headers['Content-Type'] = 'application/json'
            response.raw = HTTPResponse(body=io.BytesIO(b'{"value": []}'), preload_content=False)
            response.request, response.url = request, request.url
            return response

        def make_client(*args, **kwargs):
            clients.append(kwargs)
            return batch_client(*args, **kwargs)

        # No Batch settings but those of the case, the public cloud unless the case says otherwise, no cloud settings
        # or .netrc of this machine, and no check for a newer az (a network call)
        environment = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environment.update({'AZURE_CLOUD_NAME': 'AzureCloud', 'NETRC': os.path.join(self.folder, 'no-netrc')})
        with mock.patch.dict(os.environ, {**environment, **(environ or {})}, clear=True), \
                mock.patch('azure.cli.core.cloud.CLOUD_CONFIG_FILE', os.path.join(self.folder, 'clouds.config')), \
                mock.patch('azure.cli.core.util.handle_version_update'):
            cli = DummyCli(random_config_dir=True)
            self.addCleanup(rmtree_with_retry, cli.config.config_dir)
            for name, value in (config or {}).items():
                cli.config.set_value('batch', name, value)
            try:
                with mock.patch('azure.cli.core._profile.Profile.get_login_credentials',
                                return_value=(CredentialAdaptor(msal_credential), SUBSCRIPTION, TENANT)), \
                        mock.patch('azure.batch.BatchClient', side_effect=make_client), \
                        mock.patch('requests.Session.send', autospec=True, side_effect=send):
                    exit_code = cli.invoke(command.split(), out_file=io.StringIO())
            finally:
                cli.env_patch.stop()
        return SimpleNamespace(exit_code=exit_code, authorization=authorization, scopes=msal_credential.scopes,
                               credential=clients[0]['credential'] if clients else None)

    def assert_account_key(self, run):
        self.assertEqual(run.exit_code, 0)
        # The client signs with this account's key...
        self.assertEqual(tuple(run.credential.named_key), ('test1', KEY))
        self.assertEqual(len(run.authorization), 1)
        self.assertTrue(run.authorization[0].startswith('SharedKey test1:'), run.authorization[0])
        # ...and asks for no token, even when signed in with `az login`
        self.assertEqual(run.scopes, [])

    def test_batch_account_key(self):
        self.assert_account_key(self._run(
            f'batch pool list --account-name test1 --account-key {KEY} --account-endpoint {ENDPOINT}'))

    def test_batch_account_key_from_environment(self):
        self.assert_account_key(self._run('batch pool list', environ={
            'AZURE_BATCH_ACCOUNT': 'test1', 'AZURE_BATCH_ACCESS_KEY': KEY, 'AZURE_BATCH_ENDPOINT': ENDPOINT}))

    def test_batch_account_key_from_cli_config(self):
        # The settings `az batch account login --shared-key-auth` saves
        self.assert_account_key(self._run('batch pool list', config={
            'account': 'test1', 'access_key': KEY, 'endpoint': ENDPOINT, 'auth_mode': 'shared_key'}))

    def test_batch_account_key_ignored_after_microsoft_entra_id_login(self):
        # The settings `az batch account login` saves without --shared-key-auth
        config = {'account': 'test1', 'endpoint': ENDPOINT, 'auth_mode': 'aad'}
        for options, environ in [(f' --account-key {KEY}', {}), ('', {'AZURE_BATCH_ACCESS_KEY': KEY})]:
            with self.subTest(options=options, environ=environ):
                run = self._run('batch pool list' + options, environ=environ, config=config)

                self.assertEqual(run.exit_code, 0)
                self.assertEqual(run.authorization, ['Bearer fake-token'])

        # As the help of `az batch account login` says, this uses the key
        self.assert_account_key(self._run(
            f'batch pool list --account-key {KEY}', environ={'AZURE_BATCH_AUTH_MODE': 'shared_key'}, config=config))

    def test_batch_microsoft_entra_id_token(self):
        run = self._run(f'batch pool list --account-name test1 --account-endpoint {ENDPOINT}')

        self.assertEqual(run.exit_code, 0)
        self.assertIsInstance(run.credential, CredentialAdaptor)
        self.assertEqual(run.authorization, ['Bearer fake-token'])
        self.assertEqual(run.scopes, [('https://batch.core.windows.net//.default',)])

    def test_batch_microsoft_entra_id_token_scope_per_cloud(self):
        # Each cloud has its own Batch resource, so the token is asked for that cloud's scope
        for cloud, scope in [('AzureCloud', 'https://batch.core.windows.net//.default'),
                             ('AzureChinaCloud', 'https://batch.chinacloudapi.cn//.default'),
                             ('AzureUSGovernment', 'https://batch.core.usgovcloudapi.net//.default')]:
            with self.subTest(cloud=cloud):
                run = self._run(f'batch pool list --account-name test1 --account-endpoint {ENDPOINT}',
                                environ={'AZURE_CLOUD_NAME': cloud})

                self.assertEqual(run.exit_code, 0)
                self.assertEqual(run.authorization, ['Bearer fake-token'])
                self.assertEqual(run.scopes, [(scope,)])