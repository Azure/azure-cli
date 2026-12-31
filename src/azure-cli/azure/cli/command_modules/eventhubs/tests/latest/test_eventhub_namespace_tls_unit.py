# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import json
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from knack.util import CLIError

from azure.cli.core import get_default_cli


class EventHubsNamespaceTlsTest(unittest.TestCase):
    def test_create_sends_tls_13(self):
        with patch('azure.cli.core.commands.client_factory.get_subscription_id',
                   return_value='00000000-0000-0000-0000-000000000000'), \
                patch('azure.cli.core.aaz._command_ctx.AAZCommandCtx.get_login_credential', return_value=Mock()), \
                patch('azure.cli.core.aaz._client.AAZMgmtClient.send_request',
                      side_effect=CLIError('Request captured')) as send:
            get_default_cli().invoke(
                'eventhubs namespace create -g rg --name eh-test-tls -l westus --minimum-tls-version 1.3'.split(),
                out_file=io.StringIO())

        send.assert_called_once()
        request = send.call_args.kwargs['request']
        self.assertEqual(request.method, 'PUT')
        self.assertEqual(parse_qs(urlsplit(request.url).query)['api-version'], ['2026-07-01-preview'])
        self.assertEqual(json.loads(request.body)['properties']['minimumTlsVersion'], '1.3')
