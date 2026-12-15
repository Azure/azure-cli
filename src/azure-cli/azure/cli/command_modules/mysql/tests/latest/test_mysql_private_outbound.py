# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import requests
from azure.core.credentials import AccessToken
from azure.core.pipeline.transport import RequestsTransport
from azure.mgmt.mysqlflexibleservers import MySQLManagementClient, models
from azure.cli.core.azclierror import InvalidArgumentValueError
from azure.cli.core.mock import DummyCli
from azure.cli.command_modules.mysql import _client_factory, _validators, custom
from .test_mysql_custom import _FakeArgumentContext
from ..._params import load_arguments


class MysqlPrivateOutboundTest(unittest.TestCase):
    subscription = '00000000-0000-0000-0000-000000000000'
    subnet = ('/subscriptions/' + subscription +
              '/resourceGroups/testGroup/providers/Microsoft.Network/virtualNetworks/vnet/subnets/outbound')
    server_id = ('/subscriptions/' + subscription +
                 '/resourceGroups/testGroup/providers/Microsoft.DBforMySQL/flexibleServers/testserver')

    def setUp(self):
        self.cmd = SimpleNamespace(cli_ctx=MagicMock())
        self.session = MagicMock()
        self.session.request.side_effect = self._request
        self.requests = []
        credential = MagicMock(spec=['get_token'])
        credential.get_token.return_value = AccessToken('test-token', 4102444800)
        self.client = MySQLManagementClient(
            credential, self.subscription, base_url='https://management.example.test',
            api_version=_client_factory.MYSQL_FLEXIBLE_PRIVATE_OUTBOUND_API_VERSION,
            transport=RequestsTransport(session=self.session), retry_total=0)
        self.addCleanup(self.client.close)

    def _request(self, method, url, **kwargs):
        parsed = urlsplit(url)
        self.assertEqual(self.server_id, parsed.path)
        self.assertEqual(['2025-12-01-preview'], parse_qs(parsed.query)['api-version'])
        body = json.loads(kwargs['data']) if kwargs.get('data') else None
        self.requests.append((method, body))
        response = requests.Response()
        response.status_code = 200
        response.url = url
        response.headers['Content-Type'] = 'application/json'
        result = self._instance().as_dict()
        result['properties']['state'] = 'Ready'
        response._content = json.dumps(result).encode('utf-8')
        response.raw = io.BytesIO(response._content)
        response.request = requests.Request(method, url).prepare()
        return response

    def _instance(self, delegated_subnet=None):
        return models.Server(
            id=self.server_id, name='testserver', location='eastus',
            sku=models.MySQLServerSku(name='Standard_D4ds_v4', tier='GeneralPurpose'),
            storage=models.Storage(storage_size_gb=32, iops=300, auto_grow='Enabled'),
            backup=models.Backup(backup_retention_days=7),
            high_availability=models.HighAvailability(mode='Disabled'),
            network=models.Network(public_network_access='Enabled',
                                   delegated_subnet_resource_id=delegated_subnet),
            maintenance_policy=models.MaintenancePolicy(patch_strategy='Regular'))

    def _update(self, **kwargs):
        instance = kwargs.pop('instance', self._instance())
        with patch.object(custom, 'mysql_arguments_validator'), \
                patch.object(custom, 'get_mysql_list_skus_info', return_value={'iops_info': {}}), \
                patch.object(custom, '_determine_iops', return_value=300), \
                patch.object(custom, 'build_identity_and_data_encryption', return_value=(None, None)):
            return custom.flexible_server_update_custom_func(
                self.cmd, self.client.servers, instance, **kwargs)

    def test_mysql_private_outbound_create_serializes_separate_property(self):
        db_context = SimpleNamespace(logging_name='MySQL', server_client=MagicMock())
        db_context.server_client.begin_create.side_effect = \
            lambda group, name, parameters: self.client.servers.begin_create(
                group, name, parameters, polling=False)
        with patch.object(custom, 'resolve_poller', side_effect=lambda poller, *_: poller.result()):
            custom._create_server(
                db_context, self.cmd, 'testGroup', 'testserver',
                tags={'keep': 'value'}, location='eastus',
                sku=models.MySQLServerSku(name='Standard_D4ds_v4', tier='GeneralPurpose'),
                administrator_login='testadmin', administrator_login_password='test-password',
                storage=None, backup=None,
                network=models.Network(public_network_access='Enabled'),
                version='8.4', high_availability=None, availability_zone=None,
                identity=None, data_encryption=None, database_port=None, maintenance_policy=None,
                private_outbound_subnet=self.subnet)
        method, body = self.requests[0]
        self.assertEqual('PUT', method)
        self.assertEqual(self.subnet, body['properties']['privateOutboundSubnetResourceId'])
        self.assertEqual({'publicNetworkAccess': 'Enabled'}, body['properties']['network'])
        self.assertEqual({'keep': 'value'}, body['tags'])

    def test_mysql_private_outbound_create_forwards_argument_without_provisioning_inbound(self):
        network = models.Network(public_network_access='Disabled')
        result = self._instance()
        with patch.object(custom, 'generate_missing_parameters', return_value=('eastus', 'testGroup', 'testserver')), \
                patch.object(custom, 'mysql_arguments_validator'), \
                patch.object(custom, 'get_mysql_list_skus_info', return_value={'iops_info': {}}), \
                patch.object(custom, '_determine_iops', return_value=300), \
                patch.object(custom, 'build_identity_and_data_encryption', return_value=(None, None)), \
                patch.object(custom, 'flexible_server_provision_network_resource', return_value=(network, -1, -1)) as provision, \
                patch.object(custom, '_create_server', return_value=result) as create, \
                patch.object(custom, '_create_database'), \
                patch.object(custom, '_update_local_contexts'):
            custom.flexible_server_create(
                self.cmd, self.client.servers, resource_group_name='testGroup', server_name='testserver',
                private_outbound_subnet=self.subnet, public_access='None',
                tier='GeneralPurpose', sku_name='Standard_D4ds_v4')
        self.assertEqual(self.subnet, create.call_args.kwargs['private_outbound_subnet'])
        self.assertIs(network, create.call_args.kwargs['network'])
        self.assertIsNone(provision.call_args.kwargs['subnet'])
        self.assertIsNone(provision.call_args.kwargs['vnet'])
        self.assertEqual('None', provision.call_args.kwargs['public_access'])

    def test_mysql_private_outbound_update_serializes_and_preserves_network(self):
        parameters = self._update(private_outbound_subnet=self.subnet, tags={'keep': 'value'})
        self.client.servers.begin_update('testGroup', 'testserver', parameters, polling=False)
        method, body = self.requests[0]
        self.assertEqual('PATCH', method)
        self.assertEqual(self.subnet, body['properties']['privateOutboundSubnetResourceId'])
        self.assertEqual({'publicNetworkAccess': 'Enabled'}, body['properties']['network'])
        self.assertEqual({'keep': 'value'}, body['tags'])

    def test_mysql_private_outbound_omission_does_not_clear_existing_property(self):
        instance = self._instance()
        instance['properties']['privateOutboundSubnetResourceId'] = self.subnet
        parameters = self._update(instance=instance)
        self.assertIsInstance(parameters, models.ServerForUpdate)
        self.assertNotIn('privateOutboundSubnetResourceId', parameters.as_dict()['properties'])
        self.assertEqual('Enabled', parameters.network.public_network_access)

    def test_mysql_private_outbound_invalid_ids_rejected(self):
        for value in ('', 'outbound', self.subnet.rsplit('/subnets/', 1)[0],
                      self.server_id, self.subnet + '/providers/Microsoft.Other/items/item'):
            with self.subTest(value=value), self.assertRaises(InvalidArgumentValueError):
                _validators.validate_private_outbound_subnet(SimpleNamespace(private_outbound_subnet=value))
        _validators.validate_private_outbound_subnet(SimpleNamespace(private_outbound_subnet=self.subnet))
        _validators.validate_private_outbound_subnet(SimpleNamespace(private_outbound_subnet=self.subnet.upper()))

    def test_mysql_private_outbound_cli_rejects_invalid_ids_before_side_effects(self):
        for command in ('create', 'update'):
            for value in ('invalid', self.server_id):
                with self.subTest(command=command, value=value):
                    self._assert_cli_validation_error(command, ['--private-outbound-subnet', value],
                                                      '--private-outbound-subnet must')

    def test_mysql_private_outbound_cli_create_rejects_inbound_arguments_before_side_effects(self):
        for argument in ('--subnet', '--vnet', '--private-dns-zone',
                         '--subnet-prefixes', '--address-prefixes'):
            with self.subTest(argument=argument):
                self._assert_cli_validation_error(
                    'create', ['--private-outbound-subnet', self.subnet, argument, 'value'],
                    'cannot be combined with private-access networking arguments')

    def test_mysql_private_outbound_cli_update_rejects_maintenance_before_get(self):
        self._assert_cli_validation_error(
            'update', ['--outbound-subnet', self.subnet, '--maintenance-window', 'Fri:13:00'],
            'separately from --maintenance-window')

    def _assert_cli_validation_error(self, command, arguments, message):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(_client_factory, 'get_mgmt_service_client', return_value=self.client), \
                patch.object(custom, 'generate_missing_parameters') as generate, \
                patch.object(self.client.servers, 'get') as getter, \
                self.assertLogs('cli.azure.cli.core.azclierror', level='ERROR') as errors, \
                redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                exit_code = DummyCli().invoke(
                    ['mysql', 'flexible-server', command, '-g', 'testGroup', '-n', 'missing-server'] + arguments,
                    out_file=stdout)
            except SystemExit as ex:
                exit_code = ex.code
        self.assertNotEqual(0, exit_code)
        diagnostics = stderr.getvalue() + '\n'.join(errors.output)
        self.assertIn(message, diagnostics)
        generate.assert_not_called()
        getter.assert_not_called()
        self.session.request.assert_not_called()

    def test_mysql_private_outbound_update_rejects_existing_vnet(self):
        with self.assertRaises(InvalidArgumentValueError):
            self._update(instance=self._instance(delegated_subnet=self.subnet),
                         private_outbound_subnet=self.subnet)

    def test_mysql_private_outbound_arguments_registered_only_for_create_and_update(self):
        registrations = []
        loader = MagicMock()
        loader.argument_context.side_effect = \
            lambda command: _FakeArgumentContext(command, registrations)
        load_arguments(loader, None)
        arguments = [(command, settings) for command, name, settings in registrations
                     if name == 'private_outbound_subnet']
        self.assertEqual(['mysql flexible-server create', 'mysql flexible-server update'],
                         [command for command, _ in arguments])
        for _, settings in arguments:
            self.assertEqual(['--private-outbound-subnet', '--outbound-subnet'], settings['options_list'])
            self.assertTrue(settings['is_preview'])

    def test_mysql_private_outbound_factory_pins_december_without_changing_default(self):
        with patch.object(_client_factory, 'get_mysql_flexible_management_client') as factory:
            _client_factory.cf_mysql_flexible_servers_private_outbound(
                self.cmd.cli_ctx, {'private_outbound_subnet': self.subnet})
        factory.assert_called_once_with(self.cmd.cli_ctx, api_version='2025-12-01-preview')
        for arguments in ({}, {'private_outbound_subnet': None}):
            with self.subTest(arguments=arguments), \
                    patch.object(_client_factory, 'get_mysql_flexible_management_client') as factory:
                _client_factory.cf_mysql_flexible_servers_private_outbound(self.cmd.cli_ctx, arguments)
                factory.assert_called_once_with(self.cmd.cli_ctx, api_version='2025-06-01-preview')

    def test_mysql_private_outbound_cli_update_gets_and_patches_with_december_api(self):
        command = 'mysql flexible-server update -g testGroup -n testserver --private-outbound-subnet {} --set tags.extra=value'.format(self.subnet)
        self._assert_cli_update(command)

    def test_mysql_private_outbound_cli_update_accepts_shorter_alias(self):
        command = 'mysql flexible-server update -g testGroup -n testserver --outbound-subnet {} --set tags.extra=value'.format(self.subnet)
        self._assert_cli_update(command)

    def _assert_cli_update(self, command):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(_client_factory, 'get_mgmt_service_client', return_value=self.client) as factory, \
                patch.object(custom, 'mysql_arguments_validator'), \
                patch.object(custom, 'get_mysql_list_skus_info', return_value={'iops_info': {}}), \
                patch.object(custom, '_determine_iops', return_value=300), \
                patch.object(custom, 'build_identity_and_data_encryption', return_value=(None, None)), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = DummyCli().invoke(command.split(), out_file=stdout)
        self.assertEqual(0, exit_code, stderr.getvalue())
        self.assertEqual(['GET', 'PATCH'], [method for method, _ in self.requests])
        body = self.requests[-1][1]
        self.assertEqual(self.subnet, body['properties']['privateOutboundSubnetResourceId'])
        self.assertEqual({'extra': 'value'}, body['tags'])
        for call in factory.call_args_list:
            self.assertEqual('2025-12-01-preview', call.kwargs['api_version'])

    def test_mysql_private_outbound_cli_help(self):
        for command in ('create', 'update'):
            stdout, stderr = io.StringIO(), io.StringIO()
            with self.subTest(command=command), redirect_stdout(stdout), redirect_stderr(stderr):
                try:
                    exit_code = DummyCli().invoke([
                        'mysql', 'flexible-server', command, '--help'], out_file=stdout)
                except SystemExit as ex:
                    exit_code = ex.code
                self.assertEqual(0, exit_code, stderr.getvalue())
                self.assertIn('--private-outbound-subnet', stdout.getvalue())
                self.assertNotIn('ERROR:', stderr.getvalue())
