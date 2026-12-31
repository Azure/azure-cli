# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import json
import logging
import os
import runpy
import shlex
import unittest
import datetime
import tempfile
from unittest import mock
from urllib.parse import quote

import importlib
import inspect
import azure.batch
from azure.core import MatchConditions
#from azure.batch._client import BatchClientOperationsMixin
from azure.batch import models, BatchClient
from azure.batch._operations._patch import BatchClientOperationsMixin
from azure.core.credentials import AzureNamedKeyCredential

from azure.cli.core.breaking_change import upcoming_breaking_changes
from azure.cli.core.mock import DummyCli
from azure.cli.command_modules.batch import _breaking_change
from azure.cli.command_modules.batch import _validators
from azure.cli.command_modules.batch import _command_type
from azure.cli.core.util import rmtree_with_retry


class TestObj:  # pylint: disable=too-few-public-methods
    pass


class TestBatchValidators(unittest.TestCase):
    # pylint: disable=protected-access

    OTHER_ACCOUNT_WARNING = (
        "This command goes to Batch account 'test1', not to 'test2', because it uses the endpoint that 'az batch "
        "account login' or 'az config' saved. From 2.100.0 (June 2027) on, it will stop with an error instead. To use "
        "'test2', add its {}, or log in to it with 'az batch account login'. To keep using 'test1', correct "
        "'--account-name'.")

    def __init__(self, methodName):
        super().__init__(methodName)

    def test_batch_datetime_format(self):
        obj = _validators.datetime_format("2017-01-24T15:47:24Z")
        self.assertIsInstance(obj, datetime.datetime)

        # Lower case, more than 6 digits of fractional seconds, and UTC offsets are accepted
        obj = _validators.datetime_format("2017-01-24t15:47:24.1234567z")
        self.assertEqual(obj, datetime.datetime(2017, 1, 24, 15, 47, 24, 123456, tzinfo=datetime.timezone.utc))
        obj = _validators.datetime_format("2017-01-24T15:47:24+05:30")
        self.assertEqual(obj.utcoffset(), datetime.timedelta(hours=5, minutes=30))

        with self.assertRaises(ValueError):
            _validators.datetime_format("test")
        with self.assertRaises(ValueError):
            _validators.datetime_format("2017-01-24")
        with self.assertRaises(ValueError):
            _validators.datetime_format("2017-13-24T15:47:24Z")

    def test_batch_duration_format(self):
        # A valid duration is passed on as typed, so its years and months reach the service
        for value in ['P3Y6M4DT12H30M5S', 'P1M', 'PT15M', 'PT0H20M', 'PT0S']:
            self.assertEqual(_validators.duration_format(value), value)

        with self.assertRaises(ValueError):
            _validators.duration_format("test")
        with self.assertRaises(ValueError):
            _validators.duration_format("1 day, 0:00:00")

    def test_batch_metadata_item_format(self):
        meta = _validators.metadata_item_format("name=value")
        self.assertEqual(meta, {'name': 'name', 'value': 'value'})

        with self.assertRaises(ValueError):
            _validators.metadata_item_format("test")

        meta = _validators.metadata_item_format("name=value=other")
        self.assertEqual(meta, {'name': 'name', 'value': 'value=other'})

    def test_batch_environment_setting_format(self):
        env = _validators.environment_setting_format("name=value")
        self.assertEqual(env, {'name': 'name', 'value': 'value'})

        with self.assertRaises(ValueError):
            _validators.environment_setting_format("test")

        env = _validators.environment_setting_format("CONN=Server=tcp:x;Database=y")
        self.assertEqual(env, {'name': 'CONN', 'value': 'Server=tcp:x;Database=y'})

        env = _validators.environment_setting_format("TOKEN=YWJj==")
        self.assertEqual(env, {'name': 'TOKEN', 'value': 'YWJj=='})

    def test_batch_string_dictionary_format(self):
        result = _validators.string_dictionary_format("a=b c=d=e")
        self.assertEqual(result, {'a': 'b', 'c': 'd=e'})

        with self.assertRaises(ValueError):
            _validators.string_dictionary_format("a=b test")

        with self.assertRaises(ValueError):
            _validators.string_dictionary_format("")

    def test_batch_application_package_reference_format(self):
        ref = _validators.batch_application_package_reference_format("app_1")
        self.assertEqual(ref, {'applicationId': 'app_1'})

        ref = _validators.batch_application_package_reference_format("app#1")
        self.assertEqual(ref, {'applicationId': 'app', 'version': '1'})

        ref = _validators.batch_application_package_reference_format("app#1#RC")
        self.assertEqual(ref, {'applicationId': 'app', 'version': '1#RC'})

    def test_batch_task_id_ranges_format(self):
        id_range = _validators.batch_task_id_ranges_format("5-10")
        self.assertEqual(id_range, {'start': 5, 'end': 10})

        with self.assertRaises(ValueError):
            _validators.batch_task_id_ranges_format("5")

        with self.assertRaises(ValueError):
            _validators.batch_task_id_ranges_format("test")

        with self.assertRaises(ValueError):
            _validators.environment_setting_format("5-")

        with self.assertRaises(ValueError):
            _validators.environment_setting_format("5-test")

        with self.assertRaises(ValueError):
            _validators.environment_setting_format("start-end")

    def test_batch_resource_file_format(self):
        meta = _validators.resource_file_format("file=source")
        self.assertEqual(meta, {'filePath': 'file', 'httpUrl': 'source'})

        meta = _validators.resource_file_format("TestData.zip=https://teststorage.blob.core.windows.net/fgrp-47197bb4/"
                                                "TestData.zip?sv=2015-04-05&sr=b&sig=lk72w%3D&se="
                                                "2017-07-28T21%3A14%3A12Z&sp=rwd")
        self.assertEqual(meta, {
            'filePath': 'TestData.zip',
            'httpUrl': ("https://teststorage.blob.core.windows.net/fgrp-47197bb4/"
                         "TestData.zip?sv=2015-04-05&sr=b&sig=lk72w%3D&se=2017-07-28T21%3A14%3A12Z&sp=rwd")})

        with self.assertRaises(ValueError):
            _validators.resource_file_format("file")

    def test_batch_validate_options(self):
        ns = TestObj()
        _validators.validate_options(ns)
        self.assertFalse(hasattr(ns, 'ocp_range'))

        ns.start_range = "100"
        ns.end_range = None
        _validators.validate_options(ns)
        self.assertFalse(hasattr(ns, 'start_range'))
        self.assertFalse(hasattr(ns, 'end_range'))
        self.assertEqual(ns.ocp_range, "bytes=100-")

        del ns.ocp_range
        ns.start_range = None
        ns.end_range = 150
        _validators.validate_options(ns)
        self.assertFalse(hasattr(ns, 'start_range'))
        self.assertFalse(hasattr(ns, 'end_range'))
        self.assertEqual(ns.ocp_range, "bytes=0-150")

        del ns.ocp_range
        ns.start_range = 11
        ns.end_range = 22
        _validators.validate_options(ns)
        self.assertFalse(hasattr(ns, 'start_range'))
        self.assertFalse(hasattr(ns, 'end_range'))
        self.assertEqual(ns.ocp_range, "bytes=11-22")

    def test_batch_validate_client_parameters_saved_endpoint(self):
        cli = DummyCli(random_config_dir=True)
        self.addCleanup(cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, cli.config.config_dir)
        environment = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        endpoint, endpoint_2 = 'https://test1.westus.batch.azure.com', 'https://test2.westus.batch.azure.com'
        gateway, key = 'https://gateway.contoso.com', 'ZmFrZV9hY29jdW50X2tleQ=='
        # What `az batch account login` saves for test1, without and with --shared-key-auth
        login = {'account': 'test1', 'endpoint': endpoint, 'auth_mode': 'aad'}
        key_login = {**login, 'auth_mode': 'shared_key', 'access_key': key}
        test1, test2 = {'account_name': 'test1'}, {'account_name': 'test2'}
        resource_id = '/subscriptions/0/resourceGroups/test1/providers/Microsoft.Batch/batchAccounts/'
        add_endpoint = "endpoint with '--account-endpoint'"
        add_both = "endpoint and key with '--account-endpoint' and '--account-key'"
        logger = 'cli.azure.cli.command_modules.batch._validators'
        for config, options, environ, used, missing in [
                (login, test2, {}, endpoint, add_endpoint),
                (login, {**test2, 'account_key': key}, {}, endpoint, add_endpoint),
                (login, test2, {'AZURE_BATCH_ACCESS_KEY': key}, endpoint, add_endpoint),
                (login, test2, {'AZURE_BATCH_ACCOUNT': 'test2'}, endpoint, add_endpoint),
                (login, {'account_name': resource_id + 'test2'}, {}, endpoint, add_endpoint),
                (login, {'account_name': 'test2\r'}, {}, endpoint, add_endpoint),
                (key_login, test2, {}, endpoint, add_both),
                (key_login, {**test2, 'account_key': key}, {}, endpoint, add_endpoint),
                # No warning: the command goes to the account in --account-name
                (login, {'account_name': 'TEST1'}, {}, endpoint, None),
                (login, {'account_name': resource_id + 'test1'}, {}, endpoint, None),
                (login, {'account_name': 'test1.westus.batch.azure.com'}, {}, endpoint, None),
                (login, {'account_name': ' test1\r\n'}, {}, endpoint, None),
                (login, {'account_name': "'test1'"}, {}, endpoint, None),
                (login, {'account_name': '"test1"'}, {}, endpoint, None),
                (login, test1, {'AZURE_BATCH_ACCOUNT': 'test2'}, endpoint, None),
                ({**login, 'endpoint': endpoint_2}, test2, {}, endpoint_2, None),
                # No warning: the endpoint is given too, so it isn't the saved one
                (login, {**test2, 'account_endpoint': endpoint}, {}, endpoint, None),
                (login, test2, {'AZURE_BATCH_ENDPOINT': endpoint}, endpoint, None),
                # No warning: the variable can be older than the login
                (login, {}, {'AZURE_BATCH_ACCOUNT': 'test2'}, endpoint, None),
                # No warning: this endpoint doesn't show its account
                ({**login, 'endpoint': gateway}, test2, {}, gateway, None)]:
            with self.subTest(config=config, options=options, environ=environ):
                cli.config.remove_option('batch', 'access_key')
                for name, value in config.items():
                    cli.config.set_value('batch', name, value)
                ns = mock.Mock(**{'account_name': None, 'account_key': None, 'account_endpoint': None, **options})
                with mock.patch.dict(os.environ, {**environment, **environ}, clear=True), \
                        mock.patch('azure.cli.core._profile.Profile.get_login_credentials',
                                   return_value=(mock.Mock(), None, None)), \
                        self.assertLogs(logger, 'WARNING') if missing else self.assertNoLogs(logger, 'WARNING') as logs:
                    _validators.validate_client_parameters(mock.Mock(cli_ctx=cli), ns)

                if missing:
                    self.assertEqual([record.getMessage() for record in logs.records],
                                     [self.OTHER_ACCOUNT_WARNING.format(missing)])
                self.assertEqual(ns.account_endpoint, used)

    def test_batch_other_account_announcement(self):
        # The list of upcoming breaking changes has it once, for all commands, with a fixed version number
        with mock.patch.dict(upcoming_breaking_changes, clear=True):
            runpy.run_path(_breaking_change.__file__)
            changes = [(str(change.target_version), change.message)
                       for change in upcoming_breaking_changes['batch.otheraccount']]
        self.assertEqual(changes, [('in 2.100.0', (
            "If you give no endpoint, commands with an '--account-endpoint' option, such as 'az batch pool delete', "
            "use the one that 'az batch account login' or 'az config' saved, even if you name another account with "
            "'--account-name'. From 2.100.0 (June 2027) on, they will stop with an error in that case. To use the "
            "account that you name, add its endpoint with '--account-endpoint' (and its key, if you use keys), or log "
            "in to it with 'az batch account login'. To keep using the saved account, correct '--account-name'."))])

        # Until then, the command still runs. It prints one announcement, only to stderr, and none with
        # --only-show-errors.
        cli = DummyCli(random_config_dir=True)
        self.addCleanup(cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, cli.config.config_dir)
        cli.config.set_value('batch', 'endpoint', 'https://test1.westus.batch.azure.com')
        environ = {name: value for name, value in os.environ.items()
                   if not name.startswith('AZURE_BATCH_') and name != 'AZURE_CORE_ONLY_SHOW_ERRORS'}
        command = 'batch pool delete --pool-id pool1 --account-name test2 --yes'
        response = mock.Mock(http_response=mock.Mock(status_code=202, headers={}))
        for option, announced in [
                ('', ['WARNING: ' + self.OTHER_ACCOUNT_WARNING.format("endpoint with '--account-endpoint'")]),
                ('--only-show-errors', [])]:
            # The CLI adds the handlers that print its warnings only if there are none yet, such as pytest's
            with self.subTest(option=option), mock.patch.dict(os.environ, environ, clear=True), \
                    mock.patch.multiple(logging.root, handlers=[], level=logging.WARNING), \
                    mock.patch.multiple(logging.getLogger('cli'), handlers=[], level=logging.NOTSET, propagate=True), \
                    mock.patch.object(cli, 'only_show_errors', False), \
                    mock.patch('azure.cli.core._profile.Profile.get_login_credentials',
                               return_value=(mock.Mock(), None, None)), \
                    mock.patch('azure.core.pipeline.Pipeline.run', return_value=response) as run, \
                    mock.patch('sys.stdout', new_callable=io.StringIO) as stdout, \
                    mock.patch('sys.stderr', new_callable=io.StringIO) as stderr:
                exit_code = cli.invoke(f'{command} {option}'.split(), out_file=stdout)

                self.assertEqual((exit_code, stdout.getvalue()), (0, ''))
                self.assertEqual([line for line in stderr.getvalue().splitlines() if '2.100.0' in line], announced)
                request = run.call_args.args[0]
                self.assertEqual((request.method, request.url.split('?')[0]),
                                 ('DELETE', 'https://test1.westus.batch.azure.com/pools/pool1'))

    def test_batch_validate_file_destination(self):
        ns = TestObj()
        _validators.validate_file_destination(ns)
        self.assertFalse(hasattr(ns, 'destination'))

        ns.destination = os.path.dirname(__file__)
        ns.file_path = "wd/stdout.txt"
        _validators.validate_file_destination(ns)
        self.assertEqual(ns.destination, os.path.join(os.path.dirname(__file__), 'stdout.txt'))

        ns.destination = __file__
        with self.assertRaises(ValueError):
            _validators.validate_file_destination(ns)

        ns.destination = os.path.join(os.path.dirname(__file__), 'test.txt')
        _validators.validate_file_destination(ns)
        self.assertEqual(ns.destination, os.path.join(os.path.dirname(__file__), 'test.txt'))

        ns.destination = "X:\\test.txt"
        with self.assertRaises(ValueError):
            _validators.validate_file_destination(ns)


class TestBatchFileDownloadCommand(unittest.TestCase):

    commands = ['batch task file download --job-id job1 --task-id task1',
                'batch node file download --pool-id pool1 --node-id node1']

    @staticmethod
    def _invoke(command, destination):
        args = command.split() + [
            '--file-path', 'wd/path/to/file.txt', '--destination', destination,
            '--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
            '--account-endpoint', 'https://test1.westus.batch.azure.com']
        response = mock.Mock(status_code=200, headers={})
        response.iter_bytes.return_value = iter([b'file content'])
        # Mock the HTTP pipeline, so the real arguments, validators and SDK operation run without a Batch account
        with mock.patch('azure.core.pipeline.Pipeline.run', return_value=mock.Mock(http_response=response)) as run:
            try:
                exit_code = DummyCli().invoke(args)
            except SystemExit as ex:  # argument validation errors exit with code 2
                exit_code = ex.code
        return exit_code, run

    def test_batch_file_download_to_folder(self):
        for command in self.commands:
            with self.subTest(command=command), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                exit_code, _ = self._invoke(command, folder)

                self.assertEqual(exit_code, 0)
                self.assertEqual(os.listdir(folder), ['file.txt'])
                with open(os.path.join(folder, 'file.txt'), 'rb') as f:
                    self.assertEqual(f.read(), b'file content')

    def test_batch_file_download_to_file(self):
        for command in self.commands:
            with self.subTest(command=command), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                destination = os.path.join(folder, 'output.txt')
                exit_code, _ = self._invoke(command, destination)

                self.assertEqual(exit_code, 0)
                self.assertEqual(os.listdir(folder), ['output.txt'])
                with open(destination, 'rb') as f:
                    self.assertEqual(f.read(), b'file content')

                # An existing file is not overwritten, and nothing is downloaded
                exit_code, run = self._invoke(command, destination)

                self.assertEqual(exit_code, 2)
                run.assert_not_called()


class TestBatchFileShowCommand(unittest.TestCase):
    """Run 'az batch task file show' and 'az batch node file show' with the HTTP call mocked."""

    ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
                    '--account-endpoint', 'https://test1.westus.batch.azure.com']
    # The service returns the file properties as response headers, with these names and formats
    HEADERS = {
        'content-length': '17',
        'content-type': 'text/plain',
        'last-modified': 'Tue, 17 Nov 2026 09:30:00 GMT',
        'ocp-creation-time': 'Tue, 17 Nov 2026 08:00:00 GMT',
        'ocp-batch-file-isdirectory': 'False',
        'ocp-batch-file-mode': '0o100644',
        'etag': '0x8DE24A1B2C3D4E5',
        'request-id': '00000000-0000-0000-0000-000000000000',
    }
    # Command: the file URL that the service returns, URL-encoded, in 'ocp-batch-file-url'
    COMMANDS = {
        'batch task file show --job-id job1 --task-id task1 --file-path wd/stdout.txt':
            'https://test1.westus.batch.azure.com/jobs/job1/tasks/task1/files/wd/stdout.txt',
        'batch node file show --pool-id pool1 --node-id node1 --file-path startup/stdout.txt':
            'https://test1.westus.batch.azure.com/pools/pool1/nodes/node1/files/startup/stdout.txt',
    }

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environ_patch = mock.patch.dict(os.environ, environ, clear=True)
        environ_patch.start()
        self.addCleanup(environ_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

    def test_batch_file_show(self):
        for command, url in self.COMMANDS.items():
            with self.subTest(command=command):
                headers = dict(self.HEADERS, **{'ocp-batch-file-url': quote(url, safe='')})
                response = mock.Mock(spec=['status_code', 'headers'], status_code=200, headers=headers)
                out = io.StringIO()
                with mock.patch('azure.core.pipeline.Pipeline.run',
                                return_value=mock.Mock(http_response=response)) as run:
                    exit_code = self.cli.invoke(command.split() + self.ACCOUNT_ARGS, out_file=out)

                self.assertEqual(exit_code, 0)
                self.assertEqual(run.call_args.args[0].method, 'HEAD')
                self.assertNotIn('raw', run.call_args.kwargs)
                self.assertEqual(json.loads(out.getvalue()), {
                    'contentLength': 17,
                    'contentType': 'text/plain',
                    'creationTime': '2026-11-17T08:00:00+00:00',
                    'fileMode': '0o100644',
                    'isDirectory': False,
                    'lastModified': '2026-11-17T09:30:00+00:00',
                    'url': url})


class TestBatchParser(unittest.TestCase):
    # pylint: disable=protected-access

    def test_batch_build_prefix(self):
        resolved = _command_type._build_prefix('id', 'id', 'pool')
        self.assertEqual(resolved, 'id')

        resolved = _command_type._build_prefix('id', 'id', 'pool.start_task')
        self.assertEqual(resolved, 'start_task_id')

        resolved = _command_type._build_prefix('id', 'id', 'job_schedule.job_specification')
        self.assertEqual(resolved, 'job_id')

        resolved = _command_type._build_prefix('properties_id', 'id', 'pool.start_task.properties')
        self.assertEqual(resolved, 'start_task_id')

        resolved = _command_type._build_prefix('start_task_id', 'id', 'pool.start_task.properties')
        self.assertEqual(resolved, 'pool_id')

        resolved = _command_type._build_prefix('pool_id', 'id', 'pool.start_task.properties')
        self.assertEqual(resolved, 'pool_id')

    def test_batch_find_param_type(self):
        model = TestObj()
        model.__doc__ = """
    :param job: The Job to be created. Required.
    :type job: ~azure.batch.models.BatchJobCreateContent
    :keyword time_out_in_seconds: The maximum time that the server can spend processing the
    request, in seconds. The default is 30 seconds. If the value is larger than 30, the default
    will be used instead.". Default value is None.
    :paramtype time_out_in_seconds: int
    :keyword ocpdate: The time the request was issued. Client libraries typically set this to the
    current system clock time; set it explicitly if you are calling the REST API
    directly. Default value is None.
    :paramtype ocpdate: ~datetime.datetime
    :return: None
    :rtype: None
"""
        self.assertEqual(_command_type.find_param_type(model, 'job'), '~azure.batch.models.BatchJobCreateContent')

        model.__doc__ = """
    :param name: The name of the environment variable.
    :type name: str
    :param value: The value of the environment variable.
"""
        self.assertEqual(_command_type.find_param_type(model, 'name'), 'str')

        model.__doc__ = """
        :param pool_get_options: Additional parameters for the operation
        :type pool_get_options: ~azure.batch.models.PoolGetOptions
        :param dict custom_headers: headers that will be added to the request
"""
        self.assertEqual(_command_type.find_param_type(model, 'pool_get_options'),
                         '~azure.batch.models.PoolGetOptions')

        model.__doc__ = '''
    :param node_fill_type: How tasks should be distributed across compute
     nodes. Possible values include: 'spread', 'pack', 'unmapped'
    :type node_fill_type: str or ~azure.batch.models.ComputeNodeFillType
    """
'''
        self.assertEqual(_command_type.find_param_type(model, 'node_fill_type'),
                         'str or ~azure.batch.models.ComputeNodeFillType')

        model.__doc__ = """
    :param name: The name of the environment variable.
    :type name:str
    :raises: BatchException
"""
        self.assertEqual(_command_type.find_param_type(model, 'name'), 'str')

    def test_batch_find_param_help(self):
        model = TestObj()
        model.__doc__ = """
        :ivar pool_id: The id of the pool to get.
        :vartype pool_id: str
        :ivar pool_get_options: Additional parameters for the operation
        :vartype pool_get_options: ~azure.batch.models.PoolGetOptions
"""
        self.assertEqual(_command_type.find_param_help(model, 'pool_id'),
                         'The id of the pool to get.')
        self.assertEqual(_command_type.find_param_help(model, 'pool_get_options'),
                         'Additional parameters for the operation')

        model.__doc__ = """
    :ivar node_fill_type: How tasks should be distributed across compute
     nodes. Possible values include: 'spread', 'pack'
    :vartype node_fill_type: str or ~azure.batch.models.ComputeNodeFillType
"""
        self.assertEqual(_command_type.find_param_help(model, 'node_fill_type'),
                         "How tasks should be distributed across compute nodes. " +
                         "Possible values include: 'spread', 'pack'")

    def test_batch_find_return_type(self):
        model = TestObj()
        model.__doc__ = """
    :param node_fill_type: How tasks should be distributed across compute
     nodes. Possible values include: 'spread', 'pack'
    :type node_fill_type: str or ~azure.batch.models.ComputeNodeFillType
"""
        self.assertIsNone(_command_type.find_return_type(model))

        model.__doc__ = """
        :type callback: Callable[Bytes, response=None]
        :param operation_config: :ref:`Operation configuration
         overrides<msrest:optionsforoperations>`.
        :rtype: Generator or
         ~msrest.pipeline.ClientRawResponse
"""
        self.assertEqual(_command_type.find_return_type(model), 'Generator')

    def test_batch_class_name(self):
        type_str = "~azure.batch.models.BatchNodeFillType"
        self.assertEqual(_command_type.class_name(type_str),
                         "azure.batch.models.BatchNodeFillType")

        type_str = "str or ~azure.batch.models.BatchNodeFillType"
        self.assertEqual(_command_type.class_name(type_str),
                         "azure.batch.models.BatchNodeFillType")

    def test_batch_operations_name(self):
        op_str = "PythonTestCase"
        self.assertEqual(_command_type.operations_name(op_str), "python_test_case")

        op_str = "PythonTestCaseOperations"
        self.assertEqual(_command_type.operations_name(op_str), "python_test_case")

        op_str = "Python"
        self.assertEqual(_command_type.operations_name(op_str), "python")

        op_str = "python"
        self.assertEqual(_command_type.operations_name(op_str), "python")

    def test_batch_full_name(self):
        arg_details = {'path': 'pool.start_task', 'root': 'id'}
        self.assertEqual(_command_type.full_name(arg_details), 'pool.start_task.id')

    def test_batch_group_title(self):
        path = "pool"
        self.assertEqual(_command_type.group_title(path), "Pool")

        path = "pool_patch_parameter"
        self.assertEqual(_command_type.group_title(path), "Pool")

        path = "pool_update_parameter"
        self.assertEqual(_command_type.group_title(path), "Pool")

        path = "pool_update_properties_parameter"
        self.assertEqual(_command_type.group_title(path), "Pool Update Properties")

        path = "pool.start_task"
        self.assertEqual(_command_type.group_title(path), "Pool: Start Task")

        path = "pool.start_task.constraints"
        self.assertEqual(_command_type.group_title(path), "Pool: Start Task: Constraints")

    def test_batch_arg_name(self):
        self.assertEqual(_command_type.arg_name("pool_id"), "--pool-id")
        self.assertEqual(_command_type.arg_name("id"), "--id")
        self.assertEqual(_command_type.arg_name("start_task_id"), "--start-task-id")

    def test_batch_format_options_name(self):
        op = "azure.batch.operations.pool_opterations#PoolOperations.get"
        self.assertEqual(_command_type.format_options_name(op), "pool_get_options")

        op = "azure.batch.operations.pool_opterations#JobScheduleOperations.get"
        self.assertEqual(_command_type.format_options_name(op), "job_schedule_get_options")

    def test_batch_argument_tree(self):  # pylint: disable=too-many-statements
        tree = _command_type.BatchArgumentTree(None)
        self.assertEqual(list(tree), [])

        tree.set_request_param("pool", "azure.batch.models.PoolAddParameter")
        self.assertEqual(tree._request_param, {'name': 'pool', 'model': 'PoolAddParameter'})

        self.assertEqual(tree.dequeue_argument("id"), {})
        self.assertFalse(tree.existing("id"))

        tree.queue_argument('id', 'pool', 'id', {}, 'str', ['vm_size', 'id'])
        tree.queue_argument('vm_size', 'pool', 'vm_size', {}, 'str', ['vm_size', 'id'])
        tree.queue_argument('target_dedicated_nodes', 'pool', 'target_dedicated_nodes', {}, 'int',
                            ['vm_size', 'id'])
        tree.queue_argument('command_line', 'pool.start_task', 'command_line', {}, 'str',
                            ['command_line'])
        tree.queue_argument('run_elevated', 'pool.start_task', 'run_elevated', {}, 'bool',
                            ['command_line'])
        tree.queue_argument('node_agent_sku_id', 'pool.virtual_machine_configuration',
                            'node_agent_sku_id', {}, 'str',
                            ['node_agent_sku_id', 'image_reference.offer',
                             'image_reference.publisher'])
        tree.queue_argument('offer', 'pool.virtual_machine_configuration.image_reference',
                            'offer', {}, 'str', ['offer', 'publisher'])
        tree.queue_argument('publisher', 'pool.virtual_machine_configuration.image_reference',
                            'publisher', {}, 'str', ['offer', 'publisher'])
        tree.queue_argument('version', 'pool.virtual_machine_configuration.image_reference',
                            'version', {}, 'str', ['offer', 'publisher'])
        tree.queue_argument('subnet_id', 'pool.network_configuration', 'id', {}, 'str', ['id'])
        tree.queue_argument('os_family', 'pool.cloud_service_configuration', 'os_family', {},
                            'str', ['os_family'])
        tree.queue_argument('target_os_version', 'pool.cloud_service_configuration',
                            'target_os_version', {}, 'str', ['os_family'])

        self.assertEqual(len(list(tree)), 12)
        self.assertTrue(tree.existing('vm_size'))

        ns = TestObj()
        ns.id = None
        ns.vm_size = None
        ns.target_dedicated_nodes = 3
        ns.command_line = None
        ns.run_elevated = None
        ns.node_agent_sku_id = None
        ns.offer = None
        ns.publisher = None
        ns.version = None
        ns.subnet_id = None
        ns.os_family = None
        ns.target_os_version = None
        with self.assertRaises(ValueError):
            tree.parse(ns)
        ns.id = "test_pool"
        with self.assertRaises(ValueError):
            tree.parse(ns)
        ns.vm_size = "small"
        tree.parse(ns)
        ns.run_elevated = True
        with self.assertRaises(ValueError):
            tree.parse(ns)
        ns.command_line = "cmd"
        tree.parse(ns)
        ns.run_elevated = None
        tree.parse(ns)
        ns.offer = "offer"
        with self.assertRaises(ValueError):
            tree.parse(ns)
        ns.publisher = "publisher"
        with self.assertRaises(ValueError):
            tree.parse(ns)
        ns.node_agent_sku_id = "sku id"
        tree.parse(ns)

        siblings = tree._get_siblings("pool")
        self.assertEqual(sorted(siblings), ["id", "target_dedicated_nodes", "vm_size"])
        siblings = tree._get_siblings("pool.virtual_machine_configuration")
        self.assertEqual(sorted(siblings), ["node_agent_sku_id"])
        children = tree._get_children("pool.virtual_machine_configuration")
        self.assertEqual(sorted(children), ["node_agent_sku_id", "offer", "publisher", "version"])

        tree.dequeue_argument('node_agent_sku_id')
        self.assertEqual(len(list(tree)), 11)


class TestBatchLoader(unittest.TestCase):  # pylint: disable=protected-access

    def setUp(self):
        def get_client(*_):
            creds = AzureNamedKeyCredential('test1', 'ZmFrZV9hY29jdW50X2tleQ==')
            return BatchClient(credential=creds,  endpoint='https://test1.westus.batch.azure.com/')

        self.command_pool = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.create_pool',
            azure.batch._client.BatchClient.create_pool,
            client_factory=get_client)
        self.command_node = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.reboot_node',
            azure.batch._client.BatchClient.reboot_node,
            client_factory=get_client)
        self.command_job = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.create_job',
            azure.batch._client.BatchClient.create_job,
            client_factory=get_client)
        self.command_task = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.create_task',
            azure.batch._client.BatchClient.create_task,
            client_factory=get_client, flatten=1)
        self.command_file = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.get_task_file',
            azure.batch._client.BatchClient.get_task_file,
            client_factory=get_client)
        self.command_list = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.list_jobs',
            azure.batch._client.BatchClient.list_jobs,
            client_factory=get_client)
        self.command_delete = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.delete_pool',
            azure.batch._client.BatchClient.delete_pool,
            client_factory=get_client)
        self.command_conflicts = _command_type.AzureBatchDataPlaneCommand(
            'azure.batch._client#BatchClient.create_job_schedule',
            azure.batch._client.BatchClient.create_job_schedule,
            client_factory=get_client, flatten=4)
        return super().setUp()

    def test_batch_build_parameters(self):
        kwargs = {
            'id': 'poolid',
            'vm_size': 'small',
            'os_family': '4',
            'run_elevated': True,
            'command_line': 'cmd',
            'wait_for_success': None
        }
        params = {
            'id': {'path': 'pool', 'root': 'id'},
            'vm_size': {'path': 'pool', 'root': 'vm_size'},
            'os_family': {'path': 'pool.cloud_service_configuration', 'root': 'os_family'},
            'run_elevated': {'path': 'pool.start_task', 'root': 'run_elevated'},
            'command_line': {'path': 'pool.start_task', 'root': 'command_line'},
            'wait_for_success': {'path': 'pool.start_task', 'root': 'wait_for_success'}
        }
        for arg, details in params.items():
            value = kwargs.pop(arg)
            if value is None:
                continue
            params = self.command_pool._build_parameters(
                details['path'],
                kwargs,
                details['root'],
                value)

        request = {'pool': {'id': 'poolid', 'vm_size': 'small',
                            'cloud_service_configuration': {'os_family': '4'},
                            'start_task': {'run_elevated': True, 'command_line': 'cmd'}}}
        self.assertEqual(kwargs, request)

    def test_batch_should_flatten(self):
        self.assertFalse(self.command_task._should_flatten('task.depends_on'))
        self.assertTrue(self.command_task._should_flatten('task'))
        self.assertFalse(self.command_job._should_flatten(
            'job.job_manager_task.constraints.something'))
        self.assertTrue(self.command_job._should_flatten('job.job_manager_task.constraints'))

    def test_filter_args(self):
        
        # testing null removal
        kwargs = {
            'nullvalue': None,
            'valid': '20'
        }
        self.command_delete.filter_args(kwargs)
        self.assertEqual(kwargs, {'valid': '20'})

        # testing range
        # both start-range and end-range are present
        kwargs = {
            'start_range': '10',
            'end_range': '20'
        }
        self.command_delete.filter_args(kwargs)
        self.assertEqual(kwargs, {'ocp_range': 'bytes=10-20'})

        # only start-range is present
        kwargs = {
            'end_range': '20'
        }
        self.command_delete.filter_args(kwargs)
        self.assertEqual(kwargs, {'ocp_range': 'bytes=0-20'})

        # only end-range is present
        kwargs = {
            'start_range': '10'
        }
        self.command_delete.filter_args(kwargs)
        self.assertEqual(kwargs, {'ocp_range': 'bytes=10-'})

        # testing match conditions

        #testing if-match *
        kwargs = {
            'if_match': '*'
        }
        self.command_delete.filter_args(kwargs)
        self.assertEqual(kwargs, {'match_condition': MatchConditions.IfPresent})

        # testing if-match value
        kwargs = {
            'if_match': 'test'
        }
        self.command_delete.filter_args(kwargs)
        self.assertEqual(kwargs, {'etag': 'test', 'match_condition': MatchConditions.IfNotModified})

        # testing if-none-match value
        kwargs = {
            'if_none_match': 'test'
        }
        self.command_delete.filter_args(kwargs)
        self.assertEqual(kwargs, {'etag': 'test', 'match_condition': MatchConditions.IfModified})
        

    def test_batch_attribute_map(self):
        module = importlib.import_module("azure.batch.models")
        classes = [obj for name, obj in inspect.getmembers(module, inspect.isclass)]
        
        # go through all classes in the module and get the attribute and validation maps
        attribute_maps = {}
        validations = {}
        for classx in classes:
            if not (classx.__module__ == 'azure.batch.models._enums' or classx.__module__ == 'azure.batch.models._patch'):
              attribute_maps[classx.__name__] = self.command_delete.get_track1_attribute_map(classx)
              validations[classx.__name__] = self.command_delete.get_track1_validations(classx)

        # verify that every attribute_map has a key and type
        for attribute_map in attribute_maps:
            for key, value in attribute_maps[attribute_map].items():
                self.assertTrue(attribute_maps[attribute_map][key] is not None)
                self.assertTrue(value is not None)
                self.assertTrue('key' in value and value['key'])
                self.assertTrue('type' in value and value['type'])

        # verify that every validation is one of three expected values
        for validation in validations:
            for key, value in validations[validation].items():
                self.assertTrue(validations[validation][key] is not None)
                self.assertTrue(value is not None)
                self.assertTrue(value in [{'required': False}, {'required': True}, {'readonly': True}])

        self.assertTrue(True)

    def test_batch_get_model_attrs(self):
        self.command_job.parser = mock.Mock(_request_param={'name': 'job'})
        attrs = list(self.command_job._get_attrs(models.ResourceFile, 'task.resource_files'))
        self.assertEqual(len(attrs), 7)
        attrs = list(self.command_job._get_attrs(models.BatchJobManagerTask, 'job.job_manager_task'))
        self.assertEqual(len(attrs), 8)
        attrs = list(self.command_job._get_attrs(models.BatchJobCreateContent, 'job'))
        self.assertEqual(len(attrs), 11)

    def test_batch_load_arguments(self):
        # pylint: disable=too-many-statements
        handler = azure.batch._client.BatchClient.create_pool
        args = list(self.command_pool._load_transformed_arguments(handler))
        self.assertEqual(len(args), 46)
        self.assertFalse('yes' in [a for a, _ in args])
        self.assertFalse('resource_tags' in [a for a, _ in args])
        self.assertTrue('json_file' in [a for a, _ in args])
        self.assertFalse('destination' in [a for a, _ in args])
        self.assertTrue('application_package_references' in [a for a, _ in args])
        self.assertTrue('metadata' in [a for a, _ in args])
        self.assertTrue('task_slots_per_node' in [a for a, _ in args])
        self.assertTrue('account_endpoint' in [a for a, _ in args])
        handler = azure.batch._client.BatchClient.create_job
        args = list(self.command_job._load_transformed_arguments(handler))
        self.assertEqual(len(args), 21)
        self.assertFalse('yes' in [a for a, _ in args])
        self.assertTrue('json_file' in [a for a, _ in args])
        self.assertFalse('destination' in [a for a, _ in args])
        self.assertTrue('account_endpoint' in [a for a, _ in args])
        handler = azure.batch._client.BatchClient.create_task
        args = list(self.command_task._load_transformed_arguments(handler))
        self.assertEqual(len(args), 12)
        self.assertFalse('yes' in [a for a, _ in args])
        self.assertTrue('json_file' in [a for a, _ in args])
        self.assertFalse('destination' in [a for a, _ in args])
        handler = azure.batch._client.BatchClient.get_task_file
        args = list(self.command_file._load_transformed_arguments(handler))
        self.assertEqual(len(args), 8)
        self.assertFalse('yes' in [a for a, _ in args])
        self.assertFalse('json_file' in [a for a, _ in args])
        self.assertTrue('destination' in [a for a, _ in args])
        handler = azure.batch._client.BatchClient.list_jobs
        args = list(self.command_list._load_transformed_arguments(handler))
        self.assertEqual(len(args), 4)
        names = [a for a, _ in args]
        self.assertEqual(set(names), set(['cmd', 'account_name', 'account_key', 'account_endpoint']))
        self.assertFalse('yes' in [a for a, _ in args])
        self.assertFalse('json_file' in [a for a, _ in args])
        self.assertFalse('destination' in [a for a, _ in args])
        handler = azure.batch._client.BatchClient.delete_pool
        args = list(self.command_delete._load_transformed_arguments(handler))
        self.assertEqual(len(args), 6)
        self.assertTrue('yes' in [a for a, _ in args])
        self.assertFalse('json_file' in [a for a, _ in args])
        self.assertFalse('destination' in [a for a, _ in args])
        handler =azure.batch._client.BatchClient.create_job_schedule
        args = [a for a, _ in self.command_conflicts._load_transformed_arguments(handler)]
        self.assertEqual(len(args), 26)
        self.assertTrue('id' in args)
        self.assertTrue('job_manager_task_id' in args)
        self.assertFalse('job_manager_task_max_wall_clock_time' in args)
        self.assertTrue('job_max_wall_clock_time' in args)
        self.assertFalse('allow_low_priority_node' in args)
        self.assertFalse('yes' in args)
        self.assertTrue('json_file' in args)
        self.assertFalse('destination' in args)
        self.assertTrue('required_slots' in args)
        self.assertTrue('account_endpoint' in args)
        handler = azure.batch._client.BatchClient.reboot_node
        args = list(self.command_node._load_transformed_arguments(handler))
        self.assertEqual(len(args), 8)
        self.assertTrue('node_reboot_option' in [a for a, _ in args])
        # disabling check as this is a track1 logic and the track2 help lists out the options
        # option = [arg for (name, arg) in args if name == 'node_reboot_option'][0]
        # self.assertIsNotNone(option.choices)
        # self.assertFalse([a for a in option.choices if "'" in a])


class TestBatchTaskCreateCommand(unittest.TestCase):

    @staticmethod
    def _invoke(command):
        account = ('--account-name test1 --account-key ZmFrZV9hY29jdW50X2tleQ== '
                   '--account-endpoint https://test1.westus.batch.azure.com')
        with mock.patch.object(BatchClient, 'create_task') as create_task, \
                mock.patch.object(BatchClient, 'get_task', return_value=models.BatchTask({'id': 'task1'})):
            try:
                exit_code = DummyCli().invoke(shlex.split(f'{command} {account}'), out_file=io.StringIO())
            except SystemExit as ex:  # argument parsing errors exit with code 2
                exit_code = ex.code
        return exit_code, create_task

    def test_batch_task_create_environment_settings(self):
        sql_connection = ('Server=tcp:servername.database.windows.net,1433;Initial Catalog=mydb;'
                          'Persist Security Info=False;MultipleActiveResultSets=False;Encrypt=True')
        exit_code, create_task = self._invoke(
            'batch task create --job-id job1 --task-id task1 --command-line "cmd /c set" '
            f'--environment-settings SqlConnection="{sql_connection}" LOG_LEVEL=info')

        self.assertEqual(exit_code, 0)
        create_task.assert_called_once()
        self.assertEqual(create_task.call_args.kwargs['job_id'], 'job1')
        self.assertEqual(create_task.call_args.kwargs['task'].as_dict(), {
            'id': 'task1',
            'commandLine': 'cmd /c set',
            'environmentSettings': [
                {'name': 'SqlConnection', 'value': sql_connection},
                {'name': 'LOG_LEVEL', 'value': 'info'}]})

        # A setting without '=' is still rejected before any request is sent
        exit_code, create_task = self._invoke(
            'batch task create --job-id job1 --task-id task1 --command-line "cmd /c set" '
            '--environment-settings LOG_LEVEL')

        self.assertEqual(exit_code, 2)
        create_task.assert_not_called()


class TestBatchDurationOptions(unittest.TestCase):
    """Run commands that take ISO 8601 durations with the HTTP call mocked, and check the values they send."""

    ENDPOINT = 'https://test1.westus.batch.azure.com'
    ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
                    '--account-endpoint', ENDPOINT]
    # Command: (request that carries the durations, where each duration is in its JSON body: value sent)
    COMMANDS = {
        'batch job create --id job1 --pool-id pool1 --job-max-wall-clock-time P1M':
            ('POST /jobs', {'constraints.maxWallClockTime': 'P1M'}),
        'batch job set --job-id job1 --job-max-wall-clock-time P3Y6M4DT12H30M5S':
            ('PATCH /jobs/job1', {'constraints.maxWallClockTime': 'P3Y6M4DT12H30M5S'}),
        'batch task create --job-id job1 --task-id task1 --command-line "cmd /c dir" '
        '--max-wall-clock-time P3Y6M4DT12H30M5S --retention-time P1Y':
            ('POST /jobs/job1/tasks', {'constraints.maxWallClockTime': 'P3Y6M4DT12H30M5S',
                                       'constraints.retentionTime': 'P1Y'}),
        'batch task reset --job-id job1 --task-id task1 --max-wall-clock-time PT0H20M '
        '--retention-time P3Y6M4DT12H30M5S':
            ('PUT /jobs/job1/tasks/task1', {'constraints.maxWallClockTime': 'PT0H20M',
                                            'constraints.retentionTime': 'P3Y6M4DT12H30M5S'}),
        'batch pool create --id pool1 --vm-size Standard_D4ds_v5 --image canonical:ubuntu-24_04-lts:server '
        '--node-agent-sku-id "batch.node.ubuntu 24.04" --upgrade-policy-mode rolling '
        '--pause-time-between-batches PT0S':
            ('POST /pools', {'upgradePolicy.rollingUpgradePolicy.pauseTimeBetweenBatches': 'PT0S'}),
    }

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environ_patch = mock.patch.dict(os.environ, environ, clear=True)
        environ_patch.start()
        self.addCleanup(environ_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

    @staticmethod
    def _response(request, **_):
        # A create answers 201 and the rest 200; 'batch task create' then reads the new task
        response = mock.Mock(status_code=201 if request.method == 'POST' else 200, headers={})
        response.json.return_value = {'id': 'task1'}
        return mock.Mock(http_response=response)

    def _invoke(self, command):
        """Run the command; return its exit code and the JSON body of each request it sends, by method and path."""
        with mock.patch('azure.core.pipeline.Pipeline.run', side_effect=self._response) as run:
            try:
                exit_code = self.cli.invoke(shlex.split(command) + self.ACCOUNT_ARGS, out_file=io.StringIO())
            except SystemExit as ex:  # argument validation errors exit with code 2
                exit_code = ex.code
        bodies = {}
        for call in run.call_args_list:
            request = call.args[0]
            path = request.url.split('?')[0][len(self.ENDPOINT):]
            bodies[f'{request.method} {path}'] = json.loads(request.content) if request.content else None
        return exit_code, bodies

    def test_batch_duration_options_sent_as_typed(self):
        for command, (request, durations) in self.COMMANDS.items():
            with self.subTest(command=command):
                exit_code, bodies = self._invoke(command)

                self.assertEqual(exit_code, 0)
                self.assertIn(request, bodies)
                for path, value in durations.items():
                    sent = bodies[request]
                    for key in path.split('.'):
                        sent = sent[key]
                    self.assertEqual(sent, value, path)

    def test_batch_duration_option_invalid(self):
        # A value that isn't an ISO 8601 duration is still rejected before any request is sent
        exit_code, bodies = self._invoke('batch job set --job-id job1 --job-max-wall-clock-time "1 day"')

        self.assertEqual(exit_code, 2)
        self.assertEqual(bodies, {})


class TestBatchPoolCreate(unittest.TestCase):
    """Run 'az batch pool create' with the SDK's create_pool mocked, so nothing is sent to the service."""

    # The "two Ubuntu 24.04 compute nodes" example in the 'az batch pool create' help
    EXAMPLE_ARGS = ['batch', 'pool', 'create', '--id', 'mypool', '--vm-size', 'Standard_D4ds_v5',
                    '--target-dedicated-nodes', '2', '--image', 'canonical:ubuntu-24_04-lts:server',
                    '--node-agent-sku-id', 'batch.node.ubuntu 24.04',
                    '--account-name', 'clibatch', '--account-key', 'BatchAccountKey']
    ENDPOINT_ARGS = ['--account-endpoint', 'https://clibatch.eastus.batch.azure.com']

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environ_patch = mock.patch.dict(os.environ, environ, clear=True)
        environ_patch.start()
        self.addCleanup(environ_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

        # The CLI builds the command's arguments from the SDK method's docstring, so the mock keeps it
        docstring = BatchClientOperationsMixin.create_pool.__doc__
        create_pool_patch = mock.patch.object(BatchClientOperationsMixin, 'create_pool', autospec=True,
                                              return_value=None)
        self.create_pool = create_pool_patch.start()
        self.addCleanup(create_pool_patch.stop)
        self.create_pool.__doc__ = docstring

    def test_batch_pool_create_missing_endpoint(self):
        with self.assertLogs('cli.azure.cli.core.azclierror', 'ERROR') as logs, \
                self.assertRaises(SystemExit) as ex:
            self.cli.invoke(self.EXAMPLE_ARGS, out_file=io.StringIO())
        self.assertEqual(ex.exception.code, 2)
        self.assertIn('Specify batch endpoint in command line or environment variable.',
                      [record.getMessage() for record in logs.records])
        self.create_pool.assert_not_called()

    def test_batch_pool_create_ubuntu_example(self):
        self.assertEqual(self.cli.invoke(self.EXAMPLE_ARGS + self.ENDPOINT_ARGS, out_file=io.StringIO()), 0)
        self.create_pool.assert_called_once()
        # The CLI passes the --target-dedicated-nodes value on as a string; the service accepts it
        self.assertEqual(self.create_pool.call_args.kwargs['pool'], {
            'id': 'mypool',
            'vmSize': 'Standard_D4ds_v5',
            'targetDedicatedNodes': '2',
            'virtualMachineConfiguration': {
                'imageReference': {'publisher': 'canonical', 'offer': 'ubuntu-24_04-lts', 'sku': 'server'},
                'nodeAgentSKUId': 'batch.node.ubuntu 24.04'}})

    def test_batch_pool_create_gallery_image(self):
        image = ('/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/myresourcegroup/providers/'
                 'Microsoft.Compute/galleries/mygallery/images/myimage')
        for image_id in [image, image + '/versions/1.0.0']:
            with self.subTest(image_id=image_id):
                args = self.EXAMPLE_ARGS + self.ENDPOINT_ARGS
                args[args.index('--image') + 1] = image_id
                self.assertEqual(self.cli.invoke(args, out_file=io.StringIO()), 0)
                self.assertEqual(self.create_pool.call_args.kwargs['pool']['virtualMachineConfiguration'], {
                    'imageReference': {'virtualMachineImageId': image_id},
                    'nodeAgentSKUId': 'batch.node.ubuntu 24.04'})


class TestBatchConditionalHeaders(unittest.TestCase):
    """Run a command with each --if-* option and the HTTP call mocked, and check the header it sends. Playback
    compares the URL and the body of a request, not its headers."""

    ACCOUNT_ARGS = ['--account-name', 'test1', '--account-key', 'ZmFrZV9hY29jdW50X2tleQ==',
                    '--account-endpoint', 'https://test1.westus.batch.azure.com']
    CONDITIONAL_HEADERS = ['If-Match', 'If-None-Match', 'If-Modified-Since', 'If-Unmodified-Since']
    # Option: (header, value sent)
    OPTIONS = {
        '--if-match 0x8DE0000000000AA': ('If-Match', '"0x8DE0000000000AA"'),
        '--if-match *': ('If-Match', '*'),
        '--if-none-match 0x8DE0000000000AA': ('If-None-Match', '"0x8DE0000000000AA"'),
        '--if-modified-since 2026-01-01T00:00:00Z': ('If-Modified-Since', 'Thu, 01 Jan 2026 00:00:00 GMT'),
        '--if-unmodified-since 2026-01-01T00:00:00Z': ('If-Unmodified-Since', 'Thu, 01 Jan 2026 00:00:00 GMT'),
    }

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables or the CLI config
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environ_patch = mock.patch.dict(os.environ, environ, clear=True)
        environ_patch.start()
        self.addCleanup(environ_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)

    def test_batch_conditional_headers(self):
        for option, (header, value) in self.OPTIONS.items():
            with self.subTest(option=option):
                response = mock.Mock(status_code=200, headers={})
                with mock.patch('azure.core.pipeline.Pipeline.run',
                                return_value=mock.Mock(http_response=response)) as run:
                    exit_code = self.cli.invoke(shlex.split(f'batch job set --job-id job1 --priority 1 {option}') +
                                                self.ACCOUNT_ARGS, out_file=io.StringIO())

                self.assertEqual(exit_code, 0)
                run.assert_called_once()
                headers = run.call_args.args[0].headers
                self.assertEqual({name: headers.get(name) for name in self.CONDITIONAL_HEADERS if name in headers},
                                 {header: value})
