# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
#

import io
import os
import shlex
import unittest
from unittest import mock
from urllib.parse import urlsplit

import requests
from urllib3 import HTTPResponse
from azure.core.pipeline import PipelineContext, PipelineResponse
from azure.core.rest._requests_basic import RestRequestsTransportResponse

from azure.cli.command_modules.batch._exception_handler import batch_exception_handler
from azure.core.exceptions import (
    HttpResponseError,
    ResourceNotFoundError,
    ServiceRequestError
)
from azure.batch.models import BatchError, BatchErrorMessage, BatchErrorDetail
from azure.cli.core.azclierror import (
    AzureInternalError,
    BadRequestError,
    ForbiddenError,
    ResourceNotFoundError as AzCliResourceNotFoundError,
    UnauthorizedError,
)
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.cli.testsdk.patches import patch_load_cached_subscriptions, patch_retrieve_token_for_user

from json import JSONDecodeError, dumps


class TestBatchExceptionHandler(unittest.TestCase):

    def test_non_batch_err(self):
        err = ValueError("Not a Batch error")
        with self.assertRaisesRegex(ValueError, r"^Not a Batch error$"):
            batch_exception_handler(err)
    
    def test_response_err(self):
        err = batch_err(500, HttpResponseError, "Kaboom")
        with self.assertRaisesRegex(AzureInternalError, r"^Kaboom$"):
            batch_exception_handler(err)

    def test_response_err_empty_model(self):
        err = batch_err(500, HttpResponseError, "Kaboom",
                        model=BatchError())
        with self.assertRaisesRegex(AzureInternalError, r"^Kaboom$"):
            batch_exception_handler(err)

    def test_response_err_code_only(self):
        err = batch_err(504, HttpResponseError, "Kaboom",
                        model=BatchError(code="explosion"))
        with self.assertRaisesRegex(AzureInternalError, r"^\(explosion\)$"):
            batch_exception_handler(err)

    def test_response_err_json_parsing_err(self):
        err = batch_err(404, ResourceNotFoundError, "Kaboom",
                        model=BatchError(code="explosion"),
                        raise_parsing_err=True)
        # No code displayed because JSON parsing failed
        with self.assertRaisesRegex(AzCliResourceNotFoundError, r"^Kaboom$"):
            batch_exception_handler(err)

    def test_response_err_msg_and_code(self):
        err = batch_err(501, HttpResponseError, "Kaboom",
                        model=BatchError(code="explosion", message=BatchErrorMessage(lang="en-us", value="Blew up")))
        with self.assertRaisesRegex(AzureInternalError, r"^\(explosion\) Blew up$"):
            batch_exception_handler(err)

    def test_bad_request_err(self):
        err = batch_err(400, HttpResponseError, "Kaboom",
                        model=BatchError(code="explosion", message=BatchErrorMessage(lang="en-us", value="Blew up")))
        with self.assertRaisesRegex(BadRequestError, r"^\(explosion\) Blew up$"):
            batch_exception_handler(err)

    def test_unauthorized_err(self):
        err = batch_err(401, HttpResponseError, "Kaboom",
                        model=BatchError(code="explosion", message=BatchErrorMessage(lang="en-us", value="Blew up")))
        with self.assertRaisesRegex(UnauthorizedError, r"^\(explosion\) Blew up$"):
            batch_exception_handler(err)

    def test_forbidden_err(self):
        err = batch_err(403, HttpResponseError, "Kaboom",
                        model=BatchError(code="explosion", message=BatchErrorMessage(lang="en-us", value="Blew up")))
        with self.assertRaisesRegex(ForbiddenError, r"^\(explosion\) Blew up$"):
            batch_exception_handler(err)
    
    def test_resource_not_found_err(self):
        err = batch_err(404, ResourceNotFoundError, "Kaboom",
                        model=BatchError(code="explosion", message=BatchErrorMessage(lang="en-us", value="Blew up")))
        with self.assertRaisesRegex(AzCliResourceNotFoundError, r"^\(explosion\) Blew up$"):
            batch_exception_handler(err)

    def test_service_request_err(self):
        # Connection errors pass through unchanged; azure-cli-core maps them to ClientRequestError
        err = ServiceRequestError("Kaboom")
        with self.assertRaisesRegex(ServiceRequestError, r"^Kaboom$"):
            batch_exception_handler(err)

    def test_response_err_details(self):
        err = HttpResponseError("Kaboom")

        err_details = []

        detail1 = BatchErrorDetail()
        detail1.key = "key1"
        detail1.value = "value1"
        err_details.append(detail1)

        detail2 = BatchErrorDetail()
        detail2.value = "value2"
        err_details.append(detail2)

        detail3 = BatchErrorDetail()
        detail3.key = "key3"
        err_details.append(detail3)

        detail4 = BatchErrorDetail()
        err_details.append(detail4)

        err = batch_err(500, HttpResponseError, "Kaboom", model=BatchError(
            code="explosion",
            message=BatchErrorMessage(lang="en-us", value="Blew up"),
            values_property=err_details))

        # Key/value should never be null in practice, but since they are marked Optional,
        # the error handler shouldn't fail on nulls.
        with self.assertRaises(AzureInternalError) as context:
            batch_exception_handler(err)

        self.assertEqual(str(context.exception), "(explosion) Blew up\nkey1: value1\nNone: value2\nkey3: None\nNone: None")


def batch_err(status_code, cls, message, model=None, json=None, raise_parsing_err=False):
    err = cls(message)
    err.status_code = status_code
    if model:
        err.model = model
        err.response = FakeResponse(model.as_dict(), raise_parsing_err)
    if json:
        err.response = FakeResponse(json, raise_parsing_err)
    return err


class FakeResponse:

    def __init__(self, response_json, raise_parsing_err=False):
        self._json = response_json
        self._raise_parsing_err = raise_parsing_err

    def json(self):
        if self._raise_parsing_err:
            raise JSONDecodeError("Fake JSON parsing error", "fake docs", 10)
        return self._json


ENDPOINT = 'https://test1.westus.batch.azure.com'
ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==', '--account-endpoint', ENDPOINT]
ACCOUNTS = ('/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg1/providers/Microsoft.Batch/'
            'batchAccounts')
# The Batch service ends every error message with these lines
REQUEST_INFO = '\nRequestId:00000000-0000-0000-0000-000000000000\nTime:2026-11-17T05:10:39.6284324Z'
ARM_NOT_FOUND = ("The Resource 'Microsoft.Batch/batchAccounts/account1' under resource group 'rg1' was not found. "
                 "For more details please go to https://aka.ms/ARMResourceNotFoundFix")
ARM_FORBIDDEN = ("The client 'user@example.com' with object id '00000000-0000-0000-0000-000000000001' does not have "
                 "authorization to perform action 'Microsoft.Batch/batchAccounts/read' over scope '/subscriptions/"
                 "00000000-0000-0000-0000-000000000000/resourceGroups/rg1/providers/Microsoft.Batch' or the scope is "
                 "invalid. If access was recently granted, please refresh your credentials.")
ARM_CONFLICT = 'Another operation on this or dependent resource is in progress.'


def batch_error_body(code, message, *values):
    """An error answer of the Batch service, in the format recorded in the scenario tests."""
    body = {'odata.metadata': f'{ENDPOINT}/$metadata#Microsoft.Azure.Batch.Protocol.Entities.Container.errors/@Element',
            'code': code, 'message': {'lang': 'en-US', 'value': message + REQUEST_INFO}}
    if values:
        body['values'] = [{'key': key, 'value': value} for key, value in values]
    return body


class TestBatchCommandErrors(unittest.TestCase):
    """Run whole commands with the HTTP call mocked to answer with an error, and check the error message and the exit
    code that customers and their scripts see: 3 when a resource doesn't exist, 2 for missing arguments, else 1."""

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config, and no check for a newer az
        # (a network call)
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        for patch in (mock.patch.dict(os.environ, environ, clear=True),
                      mock.patch('azure.cli.core.util.handle_version_update')):
            patch.start()
            self.addCleanup(patch.stop)
        # A signed-in subscription for the management commands, as in playback tests
        patch_load_cached_subscriptions(self)
        patch_retrieve_token_for_user(self)

    def _run(self, command, status=None, body=None, content_type='application/json', error=None, exits=False):
        """Run the command; return its exit code, the error messages it logged and the requests it sent (method and
        path). Each request is answered with `status` and `body`, or raises `error`. With `exits`, the command must
        end with SystemExit instead of returning, as az does for argument errors and when a management `show` command
        gets a 404 (show_exception_handler in azure.cli.core.commands.arm)."""
        sent = []

        def run(request, **kwargs):  # pylint: disable=unused-argument
            sent.append(f'{request.method} {urlsplit(request.url).path}')
            if error:
                raise error
            internal_response = requests.Response()
            internal_response.status_code = status
            internal_response.headers['Content-Type'] = content_type
            content = body if isinstance(body, str) else dumps(body)
            internal_response.raw = HTTPResponse(body=io.BytesIO(content.encode()), preload_content=False)
            response = RestRequestsTransportResponse(request=request, internal_response=internal_response)
            response.read()
            return PipelineResponse(request, response, PipelineContext(None))

        cli = DummyCli(random_config_dir=True)
        self.addCleanup(cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, cli.config.config_dir)
        with self.assertLogs('cli.azure.cli.core.azclierror', 'ERROR') as logs, \
                mock.patch('azure.core.pipeline.Pipeline.run', side_effect=run):
            if exits:
                with self.assertRaises(SystemExit) as command_exit:
                    cli.invoke(shlex.split(command), out_file=io.StringIO())
                exit_code = command_exit.exception.code
            else:
                exit_code = cli.invoke(shlex.split(command), out_file=io.StringIO())
        return exit_code, [record.getMessage() for record in logs.records], sent

    def test_batch_data_plane_error_answers(self):
        cases = [
            ('batch pool show --pool-id pool1', 'GET /pools/pool1', 404, batch_error_body(
                'PoolNotFound', 'The specified pool does not exist.'),
             3, '(PoolNotFound) The specified pool does not exist.' + REQUEST_INFO),
            ('batch job set --job-id job1 --on-all-tasks-complete badValue', 'PATCH /jobs/job1', 400,
             batch_error_body(
                 'InvalidPropertyValue', 'The value provided for one of the properties in the request body is invalid.',
                 ('PropertyName', 'onAllTasksComplete'), ('PropertyValue', 'badValue')),
             1, '(InvalidPropertyValue) The value provided for one of the properties in the request body is invalid.' +
             REQUEST_INFO + '\nPropertyName: onAllTasksComplete\nPropertyValue: badValue'),
            ('batch pool set --pool-id pool1 --application-package-references does-not-exist', 'PATCH /pools/pool1',
             409, batch_error_body(
                 'InvalidApplicationPackageReferences',
                 'One or more of the specified application package references are invalid.',
                 ('does-not-exist', 'The specified application package does not exist.')),
             1, '(InvalidApplicationPackageReferences) One or more of the specified application package references '
                'are invalid.' + REQUEST_INFO + '\ndoes-not-exist: The specified application package does not exist.'),
            ('batch job reset --job-id job1 --pool-id pool1 --if-match 0x8DE0000000000001', 'PUT /jobs/job1', 412,
             batch_error_body('ConditionNotMet',
                              'The condition specified using HTTP conditional header(s) is not met.'),
             1, '(ConditionNotMet) The condition specified using HTTP conditional header(s) is not met.' +
             REQUEST_INFO),
            ('batch pool list', 'GET /pools', 401, batch_error_body(
                'AuthenticationFailed', 'Server failed to authenticate the request.',
                ('AuthenticationErrorDetail', 'The MAC signature found in the HTTP request is not the same as any '
                                              'computed signature.')),
             1, '(AuthenticationFailed) Server failed to authenticate the request.' + REQUEST_INFO +
             '\nAuthenticationErrorDetail: The MAC signature found in the HTTP request is not the same as any computed '
             'signature.'),
            ('batch job list', 'GET /jobs', 403, batch_error_body(
                'AuthorizationFailure', 'This request is not authorized to perform this operation.'),
             1, '(AuthorizationFailure) This request is not authorized to perform this operation.' + REQUEST_INFO),
            ('batch task show --job-id job1 --task-id task1', 'GET /jobs/job1/tasks/task1', 500, batch_error_body(
                'InternalError', 'Server encountered an internal error. Please try again after some time.'),
             1, '(InternalError) Server encountered an internal error. Please try again after some time.' +
             REQUEST_INFO),
            # The service retired this API: the command always gets this answer
            ('batch pool usage-metrics list', 'GET /poolusagemetrics', 400, batch_error_body(
                'InvalidUri', 'The requested URI does not represent any resource on the server.',
                ('UriPath', f'{ENDPOINT}/poolusagemetrics?api-version=2024-02-01.19.0'),
                ('ParseError', 'Unexpected subresource poolusagemetrics under account')),
             1, '(InvalidUri) The requested URI does not represent any resource on the server.' + REQUEST_INFO +
             f'\nUriPath: {ENDPOINT}/poolusagemetrics?api-version=2024-02-01.19.0'
             '\nParseError: Unexpected subresource poolusagemetrics under account'),
        ]
        for command, request, status, body, exit_code, message in cases:
            with self.subTest(command=command, status=status):
                self.assertEqual(self._run(' '.join([command] + ACCOUNT_ARGS), status, body),
                                 (exit_code, [message], [request]))

    def test_batch_management_error_answers(self):
        cases = [
            # `account show` exits (SystemExit) on a 404, through show_exception_handler in azure.cli.core.commands.arm
            # (the data-plane `pool show` above returns 3 instead)
            ('batch account show -g rg1 -n account1', f'GET {ACCOUNTS}/account1', 404, 'ResourceNotFound',
             ARM_NOT_FOUND, 3, True),
            ('batch account list -g rg1', f'GET {ACCOUNTS}', 403, 'AuthorizationFailed', ARM_FORBIDDEN, 1, False),
            ('batch account set -g rg1 -n account1 --tags a=b', f'PATCH {ACCOUNTS}/account1', 409,
             'AnotherOperationInProgress', ARM_CONFLICT, 1, False),
        ]
        for command, request, status, code, message, exit_code, exits in cases:
            with self.subTest(command=command, status=status):
                self.assertEqual(self._run(command, status, {'error': {'code': code, 'message': message}}, exits=exits),
                                 (exit_code, [f'({code}) {message}\nCode: {code}\nMessage: {message}'], [request]))

    def test_batch_errors_without_an_error_answer(self):
        # No connection to the account endpoint
        self.assertEqual(
            self._run(' '.join(['batch pool list'] + ACCOUNT_ARGS),
                      error=ServiceRequestError("Failed to resolve 'test1.westus.batch.azure.com'")),
            (1, ["Failed to resolve 'test1.westus.batch.azure.com'"], ['GET /pools']))
        # An option the SDK requires, checked before any request
        self.assertEqual(self._run(' '.join(['batch pool create --vm-size standard_d2s_v3'] + ACCOUNT_ARGS),
                                   exits=True),
                         (2, ['The following additional arguments are required:\n--id'], []))
        # No Batch account in the command, the environment variables or the CLI config
        self.assertEqual(self._run('batch pool list', exits=True),
                         (2, ['Specify batch account in command line or environment variable.'], []))

    def test_batch_error_answer_that_is_not_json(self):
        # A proxy or gateway can answer with HTML. For this 502, both azure-batch 15.0.0b1 and 16.0.0 try to read the
        # error answer as JSON: 15.0.0b1 lets the decode error escape, so az reports an unexpected error with a
        # traceback; 16.0.0 catches it and raises an HTTP error, so the move to it changes this message.
        self.assertEqual(
            self._run(' '.join(['batch node show --pool-id pool1 --node-id node1'] + ACCOUNT_ARGS), 502,
                      '<html><body>Bad Gateway</body></html>', content_type='text/html'),
            (1, ['The command failed with an unexpected error. Here is the traceback:',
                 'Expecting value: line 1 column 1 (char 0)'], ['GET /pools/pool1/nodes/node1']))
