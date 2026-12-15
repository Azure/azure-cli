# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import unittest
from unittest.mock import Mock, patch

from azure.core.pipeline import PipelineContext, PipelineRequest
from azure.core.rest import HttpRequest

from azure.cli.core.azclierror import HTTPError, ServiceError
from azure.cli.core.sdk.policies import get_custom_hook_policy


class TestAcquirePolicyToken(unittest.TestCase):

    def setUp(self):
        self.cli_ctx = Mock(data={'_acquire_policy_token': True})
        self.policy = get_custom_hook_policy(self.cli_ctx)
        self.request = PipelineRequest(
            HttpRequest(
                'DELETE',
                'https://management.azure.com/subscriptions/operation-sub/resourceGroups/test-rg'
                '/providers/Microsoft.Test/resources/test?api-version=2026-09-01'),
            PipelineContext(None))

    @patch('azure.cli.core.util.send_raw_request')
    def test_no_token_reports_policy_denial(self, send_raw_request):
        response = {
            'result': 'Failed',
            'results': [{'policyAction': 'Deny', 'policyEvaluationDetails': {'reason': 'Safety check failed'}}],
            'token': None
        }
        send_raw_request.return_value = Mock(
            status_code=200, content=json.dumps(response).encode('utf-8'))
        with self.assertRaises(ServiceError) as error:
            self.policy.on_request(self.request)
        self.assertEqual(
            str(error.exception),
            "(RequestDisallowedByPolicy) The operation was disallowed by policy. "
            f"See the policy response for more details. Response: {json.dumps(response)}")
        self.assertNotIn('x-ms-policy-external-evaluations', self.request.http_request.headers)

    @patch('azure.cli.core.util.send_raw_request')
    def test_token_is_added_to_request(self, send_raw_request):
        send_raw_request.return_value = Mock(status_code=200, content=b'{"token": "policy-token"}')
        self.policy.on_request(self.request)
        self.assertEqual(self.request.http_request.headers['x-ms-policy-external-evaluations'], 'policy-token')
        self.assertEqual(
            send_raw_request.call_args.args,
            (self.cli_ctx, 'POST',
             '/subscriptions/operation-sub/resourceGroups/test-rg/providers/Microsoft.Authorization/'
             'acquirePolicyToken?api-version=2026-07-01'))

    @patch('azure.cli.core.util.send_raw_request')
    def test_acquisition_uses_operation_scope(self, send_raw_request):
        cases = (
            ('/subscriptions/operation-sub/resourceGroups/test-rg/providers/Microsoft.Test/resources/test',
             '/subscriptions/operation-sub/resourceGroups/test-rg'),
            ('/subscriptions/operation-sub/resourceGroups/test-rg',
             '/subscriptions/operation-sub/resourceGroups/test-rg'),
            ('/subscriptions/operation-sub/resourceGroups/test-rg/',
             '/subscriptions/operation-sub/resourceGroups/test-rg'),
            ('/SUBSCRIPTIONS/operation-sub/RESOURCEGROUPS/test-rg/providers/Microsoft.Test/resources/test',
             '/SUBSCRIPTIONS/operation-sub/RESOURCEGROUPS/test-rg'),
            ('/subscriptions/operation-sub/resourceGroups/test%20rg/providers/Microsoft.Test/resources/test',
             '/subscriptions/operation-sub/resourceGroups/test%20rg'),
            ('/subscriptions/operation-sub/providers/Microsoft.Test/resources/test',
             '/subscriptions/operation-sub'),
            ('/subscriptions/operation-sub', '/subscriptions/operation-sub'),
            ('/subscriptions/operation-sub/providers/Microsoft.Test/resources/resourceGroups/test',
             '/subscriptions/operation-sub'),
            ('/test', '/subscriptions/{subscriptionId}'),
        )
        send_raw_request.return_value = Mock(status_code=200, content=b'{"token": "policy-token"}')
        for path, scope in cases:
            with self.subTest(path=path):
                uri = f'https://management.azure.com{path}?api-version=2026-09-01'
                self.request.http_request.url = uri

                self.policy.on_request(self.request)

                self.assertEqual(
                    send_raw_request.call_args.args,
                    (self.cli_ctx, 'POST',
                     f'{scope}/providers/Microsoft.Authorization/acquirePolicyToken?api-version=2026-07-01'))
                body = json.loads(send_raw_request.call_args.kwargs['body'])
                self.assertEqual(body['operation']['uri'], uri)
                self.assertEqual(body['operation']['httpMethod'], 'DELETE')
                self.assertEqual(self.request.http_request.headers['x-ms-policy-external-evaluations'], 'policy-token')

    @patch('azure.cli.core.util.send_raw_request')
    def test_acquisition_error_keeps_existing_message(self, send_raw_request):
        response = Mock(status_code=500, reason='Internal Server Error', text='Connection failed')
        send_raw_request.side_effect = HTTPError(f'{response.reason}({response.text})', response)

        with self.assertRaises(ServiceError) as error:
            self.policy.on_request(self.request)

        self.assertEqual(
            str(error.exception),
            'Failed to acquire policy token, exception: Internal Server Error(Connection failed)')

    @patch('azure.cli.core.util.send_raw_request')
    def test_get_request_skips_acquisition(self, send_raw_request):
        self.request.http_request.method = 'GET'
        self.policy.on_request(self.request)
        send_raw_request.assert_not_called()

    def test_change_reference_enables_hook(self):
        self.assertIsNotNone(get_custom_hook_policy(Mock(data={'_change_reference': 'change-reference'})))
