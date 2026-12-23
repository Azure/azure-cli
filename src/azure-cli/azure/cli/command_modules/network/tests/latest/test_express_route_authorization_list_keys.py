# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from unittest.mock import Mock, patch

from azure.core.pipeline.policies import ContentDecodePolicy
from azure.cli.core.aaz._command_ctx import AAZCommandCtx
from azure.cli.core.mock import DummyCli
from azure.cli.command_modules.network import NetworkCommandsLoader
from azure.cli.command_modules.network.custom import ExpressRouteAuthListKeys, ExpressRoutePortAuthorizationListKeys


class ExpressRouteAuthorizationListKeysTest(unittest.TestCase):

    def test_list_keys_returns_secret_authorization_key(self):
        cases = [
            ('network express-route auth list-keys', ExpressRouteAuthListKeys,
             {'circuit_name': 'test-circuit'}, '/expressRouteCircuits/test-circuit/authorizations/test-auth/listKeys'),
            ('network express-route port authorization list-keys', ExpressRoutePortAuthorizationListKeys,
             {'port_name': 'test-port'}, '/expressRoutePorts/test-port/authorizations/test-auth/listKeys'),
        ]
        for command_name, command_cls, parent_args, url_suffix in cases:
            with self.subTest(command=command_name):
                loader = NetworkCommandsLoader(cli_ctx=DummyCli())
                command = loader.load_command_table(command_name.split())[command_name]
                self.assertIsInstance(command, command_cls)

                response_body = {'authorizationKey': 'dummy-authorization-key'}
                session = Mock()
                session.http_response.status_code = 200
                session.context = {ContentDecodePolicy.CONTEXT_NAME: response_body}
                client = Mock()
                client.send_request.return_value = session

                # Mock only the HTTP client so secret filtering regressions in output are caught.
                with patch.object(AAZCommandCtx, 'get_http_client', return_value=client):
                    result = command({
                        'subscription': '00000000-0000-0000-0000-000000000000',
                        'resource_group': 'test-rg',
                        'name': 'test-auth',
                        **parent_args,
                    })

                url_template, url_params = client.format_url.call_args.args[0], client.format_url.call_args.kwargs
                url = url_template.format(**url_params)
                method, _, query = client._request.call_args.args[:3]
                self.assertEqual(method, 'POST')
                self.assertTrue(url.endswith(url_suffix), url)
                self.assertEqual(query['api-version'], '2026-01-01')
                self.assertEqual(result, response_body)


if __name__ == '__main__':
    unittest.main()
