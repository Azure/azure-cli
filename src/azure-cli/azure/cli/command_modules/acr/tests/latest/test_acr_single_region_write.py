# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlparse

from azure.core.credentials import AccessToken
from azure.core.pipeline.transport import HttpResponse, HttpTransport
from azure.mgmt.containerregistry import ContainerRegistryManagementClient, models
from knack.arguments import ignore_type

from azure.cli.command_modules.acr import ACRCommandsLoader
from azure.cli.command_modules.acr.custom import (
    acr_create,
    acr_list,
    acr_show,
    acr_update_custom,
    acr_update_get,
    acr_update_set,
)
from azure.cli.core.azclierror import ArgumentUsageError
from azure.cli.core.mock import DummyCli
from azure.cli.core.parser import AzCliCommandParser
from azure.cli.core.util import todict


def _get_cmd():
    cmd = mock.MagicMock()

    def get_models(*names):
        result = tuple(getattr(models, name) for name in names)
        return result[0] if len(result) == 1 else result

    cmd.get_models.side_effect = get_models
    return cmd


def _get_parser(action):
    cli = DummyCli()
    loader = ACRCommandsLoader(cli)
    cli.invocation = mock.MagicMock(commands_loader=loader)
    command_name = 'acr ' + action
    loader.command_name = command_name
    loader.load_command_table(command_name.split())
    with loader.argument_context('') as context:
        context.argument('cmd', ignore_type)
    loader.load_arguments(command_name)
    command = loader.command_table[command_name]
    loader.command_table = {command_name: command}
    command.load_arguments()
    loader._update_command_definitions()  # pylint: disable=protected-access
    parser = AzCliCommandParser(cli)
    parser.load_command_table(loader)
    return parser


def _parse(parser, action, options):
    args = ['acr', action, '--name', 'testregistry', '--resource-group', 'testresourcegroup']
    if action == 'create':
        args += ['--sku', 'Standard', '--location', 'westus']
    return parser.parse_args(args + options)


class SingleRegionWriteArgumentTests(unittest.TestCase):

    def test_acr_single_region_write_parser(self):
        for action in ('create', 'update'):
            parser = _get_parser(action)
            for value in (None, 'Enabled', 'Disabled', 'enabled', 'disabled'):
                with self.subTest(action=action, value=value):
                    options = [] if value is None else ['--single-region-write', value]
                    args = _parse(parser, action, options)
                    self.assertEqual(args.single_region_write, value.capitalize() if value else None)

    def test_acr_single_region_write_invalid_values(self):
        for action in ('create', 'update'):
            parser = _get_parser(action)
            for options in (['--single-region-write'], ['--single-region-write', ''],
                            ['--single-region-write', 'true'], ['--single-region-write', 'false'],
                            ['--single-region-write', 'FutureValue']):
                with self.subTest(action=action, options=options):
                    with self.assertRaises(SystemExit):
                        _parse(parser, action, options)

    def test_acr_single_region_write_omission(self):
        cmd = _get_cmd()
        client = mock.MagicMock()
        acr_create(cmd, client, 'testregistry', 'testresourcegroup', 'Standard', location='westus')
        registry = client.begin_create.call_args.args[2]
        self.assertNotIn('singleRegionWrite', registry.as_dict().get('properties', {}))
        parameters = acr_update_custom(cmd, acr_update_get(cmd), tags={'key': 'value'})
        self.assertEqual(parameters.tags, {'key': 'value'})
        self.assertNotIn('singleRegionWrite', parameters.as_dict().get('properties', {}))

    def test_acr_single_region_write_unsupported_sdk(self):
        cmd = _get_cmd()
        client = mock.MagicMock()
        original_get_models = cmd.get_models.side_effect

        def legacy_models(*names):
            if names == ('Registry', 'Sku', 'NetworkRuleSet'):
                return SimpleNamespace, models.Sku, models.NetworkRuleSet
            return original_get_models(*names)

        cmd.get_models.side_effect = legacy_models
        for value in ('Enabled', 'Disabled'):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ArgumentUsageError, 'SDK does not support --single-region-write'):
                    acr_create(cmd, client, 'testregistry', 'testresourcegroup', 'Standard',
                               location='westus', single_region_write=value)
                with self.assertRaisesRegex(ArgumentUsageError, 'SDK does not support --single-region-write'):
                    acr_update_custom(cmd, SimpleNamespace(), single_region_write=value)
        client.begin_create.assert_not_called()

    def test_acr_regional_endpoints_payload_without_single_region_write(self):
        cmd = _get_cmd()
        for value in ('Enabled', 'Disabled'):
            with self.subTest(value=value):
                client = mock.MagicMock()
                acr_create(cmd, client, 'testregistry', 'testresourcegroup', 'Premium',
                           location='westus', regional_endpoints=value)
                registry = client.begin_create.call_args.args[2]
                parameters = acr_update_custom(cmd, acr_update_get(cmd), regional_endpoints=value)
                for model in (registry, parameters):
                    properties = model.as_dict()['properties']
                    self.assertEqual(properties['regionalEndpoints'], value)
                    self.assertNotIn('singleRegionWrite', properties)


class _RegistryResponse(HttpResponse):
    def __init__(self, request, body):
        super().__init__(request, None)
        self.status_code = 200
        self.headers = {'Content-Type': 'application/json'}
        self.content_type = 'application/json'
        self._body = json.dumps(body).encode()

    def body(self):
        return self._body

    def json(self):
        return json.loads(self._body)

    def read(self):
        return self._body

    def iter_bytes(self):
        yield self._body

    def iter_raw(self):
        yield self._body

    def close(self):
        pass


@unittest.skipUnless(hasattr(models.Registry(), 'single_region_write'),
                     'Requires the unreleased single-region-write SDK; dependency release is pending.')
class SingleRegionWriteSdkTests(unittest.TestCase):

    def test_acr_single_region_write_sdk_requests(self):
        cmd = _get_cmd()
        credential = mock.Mock()
        credential.get_token.return_value = AccessToken('offline-token', 4102444800)
        for action in ('create', 'update'):
            parser = _get_parser(action)
            for value in (None, 'Enabled', 'Disabled'):
                with self.subTest(action=action, value=value):
                    options = [] if value is None else ['--single-region-write', value]
                    args = _parse(parser, action, options)
                    transport = mock.MagicMock(spec=HttpTransport)
                    response = {'location': 'westus', 'sku': {'name': 'Standard'},
                                'properties': {'provisioningState': 'Succeeded'}}
                    if value is not None:
                        response['properties']['singleRegionWrite'] = value
                    transport.send.side_effect = lambda request, **kwargs: _RegistryResponse(request, response)
                    with ContainerRegistryManagementClient(
                            credential, '00000000-0000-0000-0000-000000000001', transport=transport) as sdk:
                        if action == 'create':
                            result = acr_create(
                                cmd, sdk.registries, args.registry_name, args.resource_group_name, args.sku,
                                location=args.location, single_region_write=args.single_region_write)
                        else:
                            parameters = acr_update_custom(
                                cmd, acr_update_get(cmd), single_region_write=args.single_region_write,
                                tags={'key': 'value'})
                            current = models.Registry(location='westus', sku=models.Sku(name='Standard'),
                                                      single_region_write='Enabled')
                            with mock.patch('azure.cli.command_modules.acr.custom.get_registry_by_name',
                                            return_value=(current, args.resource_group_name)):
                                result = acr_update_set(
                                    cmd, sdk.registries, args.registry_name, args.resource_group_name, parameters)
                        restored = result.result()
                    request = transport.send.call_args.args[0]
                    self.assertEqual(request.method, 'PUT' if action == 'create' else 'PATCH')
                    self.assertEqual(parse_qs(urlparse(request.url).query)['api-version'], ['2027-02-01-preview'])
                    properties = json.loads(request.body).get('properties', {})
                    if value is None:
                        self.assertNotIn('singleRegionWrite', properties)
                    else:
                        self.assertEqual(properties['singleRegionWrite'], value)
                        self.assertIsInstance(properties['singleRegionWrite'], str)
                        self.assertEqual(restored.single_region_write, value)

    def test_acr_single_region_write_show_and_list_readback(self):
        cmd = _get_cmd()
        for value in ('Enabled', 'Disabled', 'FutureValue'):
            with self.subTest(value=value):
                registry = models.Registry({'properties': {'singleRegionWrite': value}})
                client = mock.MagicMock()
                client.get.return_value = registry
                client.list.return_value = [registry]
                client.list_by_resource_group.return_value = [registry]
                with mock.patch('azure.cli.command_modules.acr.custom.get_resource_group_name_by_registry_name',
                                return_value='testresourcegroup'):
                    shown = acr_show(cmd, client, 'testregistry', 'testresourcegroup')
                for result in (shown, acr_list(client)[0], acr_list(client, 'testresourcegroup')[0]):
                    self.assertEqual(result.single_region_write, value)
                    self.assertEqual(result.as_dict()['properties']['singleRegionWrite'], value)
                    self.assertEqual(todict(result)['singleRegionWrite'], value)

    def test_acr_single_region_write_update_omission_preserves_model(self):
        cmd = _get_cmd()
        for value in ('Enabled', 'Disabled', 'FutureValue'):
            with self.subTest(value=value):
                parameters = models.RegistryUpdateParameters(single_region_write=value)
                result = acr_update_custom(cmd, parameters, admin_enabled=True)
                self.assertEqual(result.single_region_write, value)
