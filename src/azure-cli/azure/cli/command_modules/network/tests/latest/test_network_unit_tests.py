# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import stat
import tempfile
from types import SimpleNamespace
import unittest

from copy import deepcopy
from unittest import mock

from azure.cli.core.aaz import AAZUndefined
from azure.cli.core.azclierror import ArgumentUsageError, FileOperationError, InvalidArgumentValueError
from knack.util import CLIError


class TestNetworkUnitTests(unittest.TestCase):
    def test_network_private_endpoint_approval_reference_custom_logic(self):
        from azure.cli.command_modules.network.custom import PrivateEndpointCreate, PrivateEndpointUpdate

        reference_id = ('/subscriptions/00000000-0000-0000-0000-000000000000/'
                        'resourceGroups/test-rg/providers/Microsoft.Network/privateEndpoints/approved')
        create = PrivateEndpointCreate.__new__(PrivateEndpointCreate)
        create.ctx = SimpleNamespace(args=SimpleNamespace(
            approval_reference_id=reference_id,
            manual_request=True,
            connection_name='connection',
            group_ids=['group'],
            request_message=AAZUndefined,
            private_connection_resource_id='/subscriptions/test/resource',
            manual_private_link_service_connections=AAZUndefined,
            private_link_service_connections=AAZUndefined,
            subnet=AAZUndefined,
            subnet_id=AAZUndefined,
            edge_zone=AAZUndefined,
            edge_zone_type=AAZUndefined,
        ))
        create.pre_operations()
        connection = create.ctx.args.manual_private_link_service_connections[0]
        self.assertEqual(connection['approval_reference']['private_endpoint_id'], reference_id)

        create.ctx.args.manual_request = False
        with self.assertRaises(ArgumentUsageError):
            create.pre_operations()

        update = PrivateEndpointUpdate.__new__(PrivateEndpointUpdate)
        update.ctx = SimpleNamespace(args=SimpleNamespace(
            approval_reference_id=reference_id,
            request_message=AAZUndefined,
        ))
        instance = mock.MagicMock()
        manual_connection = mock.MagicMock()
        instance.properties.manual_private_link_service_connections = [manual_connection]
        update.pre_instance_update(instance)
        self.assertEqual(
            manual_connection.properties.approval_reference,
            {'private_endpoint_id': reference_id}
        )
        instance.properties.manual_private_link_service_connections = []
        with self.assertRaises(ArgumentUsageError):
            update.pre_instance_update(instance)

    def test_application_gateway_subresource_preserves_hsm_schema(self):
        from azure.cli.command_modules.network.aaz.latest.network.application_gateway.address_pool import Create

        self.assertEqual(Create._aaz_info['version'], '2026-05-01')
        schemas = [
            Create.ApplicationGatewaysGet._build_schema_on_200(),
            Create.ApplicationGatewaysCreateOrUpdate._build_schema_on_200_201(),
        ]
        for schema in schemas:
            hsm = schema.properties.ssl_certificates.Element.properties.hsm
            self.assertIsNotNone(hsm.key_id)
            self.assertIsNotNone(hsm.public_cert_data)

    def test_application_gateway_template_confidential_compute(self):
        from azure.cli.command_modules.network._template_builder import AG_VERSION, build_application_gateway_resource

        def build(**kwargs):
            return build_application_gateway_resource(
                None, 'ag1', 'westus', {}, 'Standard_v2', 'Standard_v2', 2, None, 80, None, 'Dynamic', 100,
                None, None, None, 'Disabled', 'Http', 80, 'http', 'Basic', 'pip-id', 'subnet-id',
                0, None, None, None, None, None, None, None, None, **kwargs)

        ag = build(enable_confidential_compute=True)
        self.assertEqual(ag['apiVersion'], '2026-05-01')
        self.assertTrue(ag['properties']['enableConfidentialCompute'])

        ag = build()
        self.assertEqual(ag['apiVersion'], AG_VERSION)
        self.assertNotIn('enableConfidentialCompute', ag['properties'])

    def test_network_get_nic_ip_config(self):
        from azure.cli.command_modules.network.custom import _get_nic_ip_config

        # 1 -  Test that if ip_configurations property is null, error is thrown
        nic = mock.MagicMock()
        nic.ip_configurations = None
        with self.assertRaises(CLIError):
            _get_nic_ip_config(nic, 'test')

        def mock_ip_config(name, value):
            fake = mock.MagicMock()
            fake.name = name
            fake.value = value
            return fake

        nic = mock.MagicMock()
        nic.ip_configurations = [mock_ip_config('test1', '1'), mock_ip_config('test2', '2'),
                                 mock_ip_config('test3', '3')]
        # 2 - Test that if ip_configurations is not null but no match, error is thrown
        with self.assertRaises(CLIError):
            _get_nic_ip_config(nic, 'test4')

        # 3 - Test that match is returned
        self.assertEqual(_get_nic_ip_config(nic, 'test2').value, '2')

    def test_network_upsert(self):
        from azure.cli.core.commands import upsert_to_collection

        obj1 = mock.MagicMock()
        obj1.key = 'object1'
        obj1.value = 'cat'

        obj2 = mock.MagicMock()
        obj2.key = 'object2'
        obj2.value = 'dog'

        # 1 - verify upsert to a null collection
        parent_with_null_collection = mock.MagicMock()
        parent_with_null_collection.collection = None
        upsert_to_collection(parent_with_null_collection, 'collection', obj1, 'key')
        result = parent_with_null_collection.collection
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].value, 'cat')

        # 2 - verify upsert to an empty collection
        parent_with_empty_collection = mock.MagicMock()
        parent_with_empty_collection.collection = []
        upsert_to_collection(parent_with_empty_collection, 'collection', obj1, 'key')
        result = parent_with_empty_collection.collection
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].value, 'cat')

        # 3 - verify can add more than one
        upsert_to_collection(parent_with_empty_collection, 'collection', obj2, 'key')
        result = parent_with_empty_collection.collection
        self.assertEqual(len(result), 2)
        self.assertEqual(result[1].value, 'dog')

        # 4 - verify update to existing collection
        obj2.value = 'noodle'
        upsert_to_collection(parent_with_empty_collection, 'collection', obj2, 'key')
        result = parent_with_empty_collection.collection
        self.assertEqual(len(result), 2)
        self.assertEqual(result[1].value, 'noodle')


class TestExpressRouteMultiCloud(unittest.TestCase):
    def setUp(self):
        self.resource = {
            'name': 'circuit',
            'location': 'eastus2',
            'sku': {'name': 'MultiCloud_MeteredData', 'tier': 'MultiCloud', 'family': 'MeteredData'},
            'properties': {
                'partnerAccountId': 'original-account',
                'activationKey': 'original-key',
                'resiliencyLevel': 'Maximum',
                'serviceProviderProvisioningState': 'DeProvisioned',
                'serviceProviderProperties': {
                    'serviceProviderName': 'AWS', 'peeringLocation': 'uswest2', 'bandwidthInMbps': 200,
                },
            },
        }

    def _command(self, command_type, **arguments):
        from azure.cli.core import AzCli
        from azure.cli.core.aaz._command_ctx import AAZCommandCtx

        cli = mock.MagicMock(spec=AzCli)
        cli.data = {}
        cli.cloud = mock.MagicMock()
        command = command_type(cli_ctx=cli)
        command.ctx = AAZCommandCtx(cli, command.get_arguments_schema(), {
            'name': 'circuit', 'resource_group': 'rg',
            'subscription': '00000000-0000-0000-0000-000000000000',
            **arguments,
        })
        command.ctx.get_http_client = mock.Mock()
        command.ctx.format_args()
        return command

    def test_create_multicloud_provisioning(self):
        from azure.cli.command_modules.network.custom import ExpressRouteCreate

        for argument, field in [('partner_account_id', 'partnerAccountId'), ('activation_key', 'activationKey')]:
            with self.subTest(argument=argument):
                command = self._command(
                    ExpressRouteCreate, location='eastus2', bandwidth=['200'], provider='AWS',
                    peering_location='uswest2', sku_tier='MultiCloud', sku_family='MeteredData',
                    **{argument: 'test-value+/='})
                command.pre_operations()
                operation = command.ExpressRouteCircuitsCreateOrUpdate(command.ctx)
                self.assertEqual(operation.query_parameters['api-version'], '2025-09-01')
                self.assertEqual(operation.content, {
                    'location': 'eastus2',
                    'sku': self.resource['sku'],
                    'properties': {
                        field: 'test-value+/=',
                        'serviceProviderProperties': self.resource['properties']['serviceProviderProperties'],
                    },
                })

    def test_update_multicloud_provisioning(self):
        from azure.cli.command_modules.network.custom import ExpressRouteUpdate

        cases = [
            {'partner_account_id': 'updated-account'},
            {'activation_key': 'updated-key'},
            {'partner_account_id': ''},
            {'activation_key': ''},
            {'partner_account_id': None},
            {'activation_key': None},
            {'tags': {'purpose': 'test'}},
            {'sku_tier': 'MultiCloud', 'sku_family': 'MeteredData'},
        ]
        for arguments in cases:
            with self.subTest(arguments=arguments):
                command = self._command(ExpressRouteUpdate, **arguments)
                command.pre_operations()
                command.ctx.set_var(
                    'instance', deepcopy(self.resource), command.ExpressRouteCircuitsGet._build_schema_on_200)
                command.InstanceUpdateByJson(command.ctx)()
                command.post_instance_update(command.ctx.vars.instance)
                operation = command.ExpressRouteCircuitsCreateOrUpdate(command.ctx)
                body = operation.content
                self.assertEqual(operation.query_parameters['api-version'], '2025-09-01')
                self.assertEqual(body['sku'], self.resource['sku'])
                for argument, field in [('partner_account_id', 'partnerAccountId'), ('activation_key', 'activationKey')]:
                    if argument in arguments and arguments[argument] is None:
                        self.assertNotIn(field, body['properties'])
                    else:
                        self.assertEqual(
                            body['properties'][field], arguments.get(argument, self.resource['properties'][field]))
                self.assertEqual(
                    body['properties']['serviceProviderProperties'],
                    self.resource['properties']['serviceProviderProperties'])
                self.assertNotIn('resiliencyLevel', body['properties'])
                if 'tags' in arguments:
                    self.assertEqual(body['tags'], arguments['tags'])

    def test_multicloud_output_and_read_only_resiliency(self):
        from azure.cli.core.aaz import AAZCommand
        from azure.cli.command_modules.network.custom import ExpressRouteCreate, ExpressRouteUpdate
        from azure.cli.command_modules.network.aaz.latest.network.express_route import List, Show, Wait

        operations = [
            (ExpressRouteCreate.ExpressRouteCircuitsCreateOrUpdate._build_schema_on_200_201, False),
            (ExpressRouteUpdate.ExpressRouteCircuitsGet._build_schema_on_200, False),
            (ExpressRouteUpdate.ExpressRouteCircuitsCreateOrUpdate._build_schema_on_200_201, False),
            (Show.ExpressRouteCircuitsGet._build_schema_on_200, False),
            (List.ExpressRouteCircuitsList._build_schema_on_200, True),
            (List.ExpressRouteCircuitsListAll._build_schema_on_200, True),
            (Wait.ExpressRouteCircuitsGet._build_schema_on_200, False),
        ]
        for schema_builder, is_list in operations:
            for level in ['Standard', 'High', 'Maximum']:
                with self.subTest(operation=schema_builder.__qualname__, resiliency=level):
                    resource = deepcopy(self.resource)
                    resource['properties']['resiliencyLevel'] = level
                    schema = schema_builder()
                    data = {'value': [resource]} if is_list else resource
                    value = schema._ValueCls(schema=schema, data=schema.process_data(data))
                    output = AAZCommand.deserialize_output(value)
                    if is_list:
                        output = output['value'][0]
                    for field in ['partnerAccountId', 'activationKey', 'resiliencyLevel',
                                  'serviceProviderProvisioningState']:
                        self.assertEqual(output[field], resource['properties'][field])

        for command_type in [ExpressRouteCreate, ExpressRouteUpdate]:
            command = self._command(command_type, location='eastus2')
            self.assertNotIn('resiliency_level', dict(command._cli_arguments_loader()))


class TestVpnConnectionCertAuthNoSharedKey(unittest.TestCase):
    """Unit test to verify that --shared-key is not required when --auth-type Certificate is used."""

    def _build_namespace(self, auth_type=None, shared_key=None):
        namespace = mock.MagicMock()
        namespace.resource_group_name = 'test-rg'
        namespace.vnet_gateway1 = ('/subscriptions/00000000-0000-0000-0000-000000000000/'
                                   'resourceGroups/test-rg/providers/Microsoft.Network/'
                                   'virtualNetworkGateways/gw1')
        namespace.local_gateway2 = ('/subscriptions/00000000-0000-0000-0000-000000000000/'
                                    'resourceGroups/test-rg/providers/Microsoft.Network/'
                                    'localNetworkGateways/lgw2')
        namespace.vnet_gateway2 = None
        namespace.express_route_circuit2 = None
        namespace.shared_key = shared_key
        namespace.shared_key_keyvault_id = None
        namespace.auth_type = auth_type
        namespace.tags = None
        namespace.location = 'eastus'
        return namespace

    def test_cert_auth_without_shared_key_should_not_raise(self):
        """--auth-type Certificate should not require --shared-key."""
        from azure.cli.command_modules.network._validators import process_vpn_connection_create_namespace

        cmd = mock.MagicMock()
        namespace = self._build_namespace(auth_type='Certificate', shared_key=None)

        try:
            process_vpn_connection_create_namespace(cmd, namespace)
        except CLIError as e:
            if '--shared-key is required' in str(e):
                self.fail(
                    'Raised CLIError for missing --shared-key even though '
                    '--auth-type Certificate was specified.')

    def test_no_shared_key_without_cert_auth_should_raise(self):
        """without --auth-type Certificate, missing --shared-key must raise CLIError."""
        from azure.cli.command_modules.network._validators import process_vpn_connection_create_namespace

        cmd = mock.MagicMock()
        namespace = self._build_namespace(auth_type=None, shared_key=None)

        with self.assertRaises(CLIError) as ctx:
            process_vpn_connection_create_namespace(cmd, namespace)
        self.assertIn('--shared-key is required', str(ctx.exception))


class TestPrivateEndpointConnectionUrl(unittest.TestCase):
    PROVIDER = 'Microsoft.Storage/storageAccounts'
    CONNECTION_ID = ('/subscriptions/{}/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/account'
                     '/privateEndpointConnections/{}')

    INVALID_SEGMENTS = [
        '',
        '.',
        '..',
        '../other',
        '../../other?api-version=2024-07-01#',
        '..\\other',
        '%2e%2e',
        '%2e%2e%2fother',
        'name?api-version=2024-07-01',
        'name#',
        'name\t',
        '.\n.',
    ]

    def setUp(self):
        from azure.cli.command_modules.network.private_link_resource_and_endpoint_connections import (
            custom, resource_providers)
        self.custom = custom
        custom.register_providers()
        self.cmd = mock.MagicMock()
        patcher = mock.patch.object(resource_providers, 'send_raw_request')
        self.send = patcher.start()
        self.addCleanup(patcher.stop)

    def _operations(self, resource_group_name='rg', resource_name='account', name='connection'):
        connection = (self.cmd, resource_group_name, resource_name, self.PROVIDER, name)
        resource = (self.cmd, resource_group_name, resource_name, self.PROVIDER)
        return [
            lambda: self.custom.show_private_endpoint_connection(*connection),
            lambda: self.custom.remove_private_endpoint_connection(*connection),
            lambda: self.custom.approve_private_endpoint_connection(*connection),
            lambda: self.custom.reject_private_endpoint_connection(*connection),
        ], [
            lambda: self.custom.list_private_endpoint_connection(*resource),
            lambda: self.custom.list_private_link_resource(*resource),
        ]

    def test_invalid_segment_sends_no_request(self):
        for value in self.INVALID_SEGMENTS:
            on_connection, _ = self._operations(name=value)
            by_resource = sum(self._operations(resource_name=value), [])
            by_group = sum(self._operations(resource_group_name=value), [])
            for operation in on_connection + by_resource + by_group:
                with self.subTest(value=value), self.assertRaises(InvalidArgumentValueError):
                    operation()
        self.send.assert_not_called()

    def test_ordinary_names_are_unchanged(self):
        name = 'account.7c5f1f0c-connection_1'
        self.custom.remove_private_endpoint_connection(self.cmd, 'my-rg_1.test', 'account', self.PROVIDER, name)

        self.send.assert_called_once_with(
            self.cmd.cli_ctx, 'delete',
            '/subscriptions/{subscriptionId}/resourceGroups/my-rg_1.test/providers/Microsoft.Storage/storageAccounts/'
            'account/privateEndpointConnections/' + name + '?api-version=2019-06-01')

    def test_other_characters_are_encoded(self):
        self.custom.remove_private_endpoint_connection(
            self.cmd, 'rg (test)', 'account', self.PROVIDER, '{subscriptionId}&a=b')

        url = self.send.call_args[0][2]
        self.assertIn('/resourceGroups/rg%20%28test%29/', url)
        self.assertIn('/privateEndpointConnections/%7BsubscriptionId%7D%26a%3Db?api-version=', url)

    def test_connection_id(self):
        from azure.cli.command_modules.network._validators import process_private_endpoint_connection_id_argument

        def process(connection_id):
            namespace = SimpleNamespace(resource_group_name=None, name=None, resource_provider=None,
                                        resource_name=None, connection_id=connection_id)
            self.cmd.cli_ctx.data = {}
            process_private_endpoint_connection_id_argument(self.cmd, namespace)
            return namespace

        namespace = process(self.CONNECTION_ID.format('sub', 'connection'))
        self.assertEqual(
            ('rg', 'account', self.PROVIDER, 'connection'),
            (namespace.resource_group_name, namespace.resource_name, namespace.resource_provider, namespace.name))
        self.assertEqual('sub', self.cmd.cli_ctx.data['subscription_id'])

        for subscription in ('..', 'sub?a=b#', '%2e%2e'):
            with self.subTest(subscription=subscription), self.assertRaises(InvalidArgumentValueError):
                process(self.CONNECTION_ID.format(subscription, 'connection'))
        for invalid_id in ('not-an-id', self.CONNECTION_ID.format('sub', 'c').rsplit('/', 2)[0]):
            with self.subTest(invalid_id=invalid_id), self.assertRaises(CLIError):
                process(invalid_id)


class TestOutputFile(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = os.path.join(directory.name, 'loa.pdf')
        self.target = os.path.join(directory.name, 'target')

    def _download(self):
        from azure.cli.command_modules.network.custom import download_generated_loa_as_pdf

        with mock.patch('azure.cli.command_modules.network.aaz.latest.network.express_route.port.GenerateLoa') as loa:
            loa.return_value.return_value = {'encodedContent': 'bmV3DQo='}
            download_generated_loa_as_pdf(mock.MagicMock(), 'rg', 'port', 'customer', self.path)

    def _read(self, path):
        with open(path, 'rb') as f:
            return f.read()

    def test_existing_file_is_replaced(self):
        with open(self.path, 'wb') as f:
            f.write(b'longer old content')
        self._download()
        self.assertEqual(b'new\r\n', self._read(self.path))

    @unittest.skipIf(os.name == 'nt', 'File modes are not enforced on Windows')
    def test_new_file_is_private(self):
        self._download()
        self.assertEqual(0o600, stat.S_IMODE(os.stat(self.path).st_mode))

    def test_symbolic_link_is_not_followed(self):
        with open(self.target, 'wb') as f:
            f.write(b'old')
        try:
            os.symlink(self.target, self.path)
        except OSError:
            self.skipTest('Creating symbolic links is not allowed here')
        with self.assertRaises(FileOperationError):
            self._download()
        self.assertEqual(b'old', self._read(self.target))


if __name__ == '__main__':
    unittest.main()
