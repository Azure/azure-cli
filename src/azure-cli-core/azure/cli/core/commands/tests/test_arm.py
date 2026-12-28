# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import json
import unittest

import requests
from azure.core.exceptions import HttpResponseError
from azure.core.rest import HttpRequest
from azure.core.rest._requests_basic import RestRequestsTransportResponse

from azure.cli.core.azclierror import DeploymentError, InvalidTemplateError
from azure.cli.core.commands.arm import handle_template_based_exception


def _consumed_error_response(body, status_code=400):
    # Mimic the generated SDK error path: the request is sent with stream=True and the SDK calls
    # response.read() before raising, which consumes the underlying requests stream.
    internal_response = requests.Response()
    internal_response.status_code = status_code
    internal_response.headers['Content-Type'] = 'application/json'
    internal_response.raw = io.BytesIO(body.encode())
    response = RestRequestsTransportResponse(
        request=HttpRequest('PUT', 'https://management.azure.com/deployments/test'),
        internal_response=internal_response)
    response.read()
    return response


class TestHandleTemplateBasedException(unittest.TestCase):

    def test_consumed_response_raises_original_deployment_error(self):
        body = json.dumps({'error': {'code': 'InvalidTemplateDeployment',
                                     'message': "The template deployment 'vm_deploy' is not valid.",
                                     'details': [{'code': 'SkuNotAvailable',
                                                  'message': "The requested VM size 'Standard_B1s' is not available."}]}})
        ex = HttpResponseError(response=_consumed_error_response(body))

        with self.assertRaises(InvalidTemplateError) as ctx:
            handle_template_based_exception(ex)
        self.assertIn('SkuNotAvailable', str(ctx.exception))

    def test_consumed_response_other_error_code(self):
        body = json.dumps({'error': {'code': 'RequestDisallowedByPolicy', 'message': 'Disallowed by policy.'}})
        ex = HttpResponseError(response=_consumed_error_response(body, status_code=403))

        with self.assertRaises(DeploymentError) as ctx:
            handle_template_based_exception(ex)
        self.assertIn('RequestDisallowedByPolicy', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
