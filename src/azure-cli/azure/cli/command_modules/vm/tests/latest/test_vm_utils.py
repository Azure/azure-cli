# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import unittest
from io import StringIO
from unittest import mock
from urllib.parse import parse_qs, unquote, urlencode, urlparse

from azure.core import PipelineClient
from azure.core.pipeline.policies import ContentDecodePolicy
from azure.cli.command_modules.vm._vm_utils import list_sku_info
from azure.cli.command_modules.vm.operations.vm import VMListSkus
from azure.cli.core.aaz._command_ctx import AAZCommandCtx
from azure.cli.core.mock import DummyCli


class TestListSkuInfo(unittest.TestCase):

    def setUp(self):
        self.cli_ctx = mock.MagicMock()
        patcher = mock.patch('azure.cli.command_modules.vm.operations.vm.VMListSkus')
        self.list_skus_cls = patcher.start()
        self.addCleanup(patcher.stop)
        self.list_skus = self.list_skus_cls.return_value
        self.skus = [
            {'name': 'Standard_D2s_v5', 'locations': ['eastus']},
            {'name': 'Standard_D4s_v5', 'locations': ['westus', 'EastUS']},
            {'name': 'Standard_D8s_v5', 'locations': ['westus']},
        ]
        self.list_skus.return_value = self.skus

    def test_location_filter(self):
        for location in ('eastus', 'EastUS', 'EASTUS'):
            with self.subTest(location=location):
                self.list_skus_cls.reset_mock()
                result = list_sku_info(self.cli_ctx, location)

                self.list_skus_cls.assert_called_once_with(cli_ctx=self.cli_ctx)
                self.list_skus.assert_called_once_with(command_args={'filter': "location eq 'eastus'"})
                self.assertEqual(result, self.skus[:2])

    def test_no_location(self):
        for location in (None, ''):
            with self.subTest(location=location):
                self.list_skus_cls.reset_mock()
                result = list_sku_info(self.cli_ctx, location)

                self.list_skus_cls.assert_called_once_with(cli_ctx=self.cli_ctx)
                self.list_skus.assert_called_once_with(command_args={})
                self.assertEqual(result, self.skus)

    def test_no_matching_location(self):
        self.assertEqual(list_sku_info(self.cli_ctx, 'centralus'), [])
        self.list_skus.assert_called_once_with(command_args={'filter': "location eq 'centralus'"})

    def test_empty_response(self):
        self.list_skus.return_value = []

        self.assertEqual(list_sku_info(self.cli_ctx, 'eastus'), [])

    def test_request_error_propagates(self):
        self.list_skus.side_effect = RuntimeError('SKU request failed')

        with self.assertRaisesRegex(RuntimeError, 'SKU request failed'):
            list_sku_info(self.cli_ctx, 'eastus')

    def test_restrictions_preserved(self):
        self.skus[0]['restrictions'] = [{
            'type': 'Location',
            'reasonCode': 'NotAvailableForSubscription',
            'values': ['eastus'],
        }]

        result = list_sku_info(self.cli_ctx, 'eastus')

        self.assertEqual(result, self.skus[:2])
        self.assertEqual(result[0]['restrictions'], self.skus[0]['restrictions'])

    def test_location_literal_escaped(self):
        list_sku_info(self.cli_ctx, "eastus' or location eq 'westus")

        self.list_skus.assert_called_once_with(command_args={
            'filter': "location eq 'eastus'' or location eq ''westus'",
        })

    def test_filter_serialized_as_query_parameter(self):
        list_sku_info(self.cli_ctx, 'eastus')
        command_args = self.list_skus.call_args.kwargs['command_args']
        with mock.patch('azure.cli.core.aaz._command_ctx.Profile'):
            ctx = AAZCommandCtx(
                cli_ctx=self.cli_ctx,
                schema=VMListSkus.get_arguments_schema(),
                command_args=command_args,
            )
        with mock.patch.object(ctx, 'get_http_client'):
            operation = VMListSkus.ResourceSkusList(ctx)

        self.assertEqual(unquote(operation.query_parameters['$filter']), "location eq 'eastus'")


class TestListSkuInfoRequests(unittest.TestCase):

    def test_paginated_requests(self):
        subscription_id = '00000000-0000-0000-0000-000000000000'
        endpoint = 'https://management.azure.com'
        path = '/subscriptions/{}/providers/Microsoft.Compute/skus'.format(subscription_id)
        skus = [
            {'name': 'Standard_D2s_v5', 'locations': ['eastus'], 'locationInfo': [
                {'location': 'eastus', 'zoneDetails': [{'name': ['1']}]},
            ]},
            {'name': 'Standard_D4s_v5', 'locations': ['eastus']},
        ]
        first_page_sku = dict(skus[0], locationInfo=[{
            'location': 'eastus', 'zoneDetails': [{'Name': ['1']}], 'extendedLocations': ['example'], 'type': 'EdgeZone',
        }])
        cli_ctx = DummyCli()

        for location in (None, 'eastus'):
            with self.subTest(location=location):
                query = {}
                if location:
                    query['$filter'] = "location eq 'eastus'"
                next_query = dict(query, **{'$skiptoken': 'next-page'})
                pages = [
                    {'value': [first_page_sku], 'nextLink': endpoint + path + '?' + urlencode(next_query)},
                    {'value': skus[1:]},
                ]
                sessions = []
                for page in pages:
                    session = mock.Mock()
                    session.http_response.status_code = 200
                    session.context = {ContentDecodePolicy.CONTEXT_NAME: page}
                    sessions.append(session)

                with PipelineClient(base_url=endpoint) as client, \
                        mock.patch.object(client, 'send_request', side_effect=sessions) as send_request, \
                        mock.patch.object(AAZCommandCtx, 'get_http_client', return_value=client), \
                        mock.patch.object(AAZCommandCtx, 'subscription_id',
                                          new_callable=mock.PropertyMock, return_value=subscription_id):
                    result = list(list_sku_info(cli_ctx, location))

                self.assertEqual(result, skus)
                self.assertEqual(send_request.call_count, 2)
                for call, expected_query in zip(send_request.call_args_list, (query, next_query)):
                    request = call.kwargs['request']
                    self.assertEqual(request.method, 'GET')
                    self.assertEqual(urlparse(request.url).path, path)
                    actual_query = parse_qs(urlparse(request.url).query)
                    actual_query.pop('api-version', None)
                    self.assertEqual(actual_query, {key: [value] for key, value in expected_query.items()})


class TestListEdgeZoneSkus(unittest.TestCase):

    def invoke_with_sku_pages(self, args, pages, default_location=None):
        sessions = []
        for page in pages:
            session = mock.Mock()
            session.http_response.status_code = 200
            session.context = {ContentDecodePolicy.CONTEXT_NAME: page}
            sessions.append(session)

        cli = DummyCli()
        output = StringIO()
        env = {'AZURE_DEFAULTS_LOCATION': default_location or ''}
        with PipelineClient(base_url='https://management.azure.com') as client, \
                mock.patch.object(client, 'send_request', side_effect=sessions) as send_request, \
                mock.patch.object(AAZCommandCtx, 'get_http_client', return_value=client), \
                mock.patch.object(AAZCommandCtx, 'subscription_id', new_callable=mock.PropertyMock,
                                  return_value='00000000-0000-0000-0000-000000000000'), \
                mock.patch.dict('os.environ', env):
            exit_code = cli.invoke(['vm', 'list-skus', *args], out_file=output)
        return exit_code, output.getvalue(), send_request

    def test_edge_zone_pagination(self):
        edge = {'location': 'WestUS', 'extendedLocations': ['LosAngeles'], 'type': 'edgezone'}
        next_link = 'https://management.azure.com/subscriptions/00000000-0000-0000-0000-000000000000/' \
                    'providers/Microsoft.Compute/skus?$skiptoken=opaque%2Bmarker'
        pages = [
            {'nextLink': next_link, 'value': [
                {'name': 'RegionOnly', 'locationInfo': [{'location': 'westus', 'zones': ['1']}]},
                {'name': 'WrongZone', 'locationInfo': [dict(edge, extendedLocations=['anotherzone'])]},
                {'name': 'WrongRegion', 'locationInfo': [{'location': 'westus'}, dict(edge, location='eastus')]},
                {'name': 'WrongType', 'locationInfo': [dict(edge, type='Region')]},
                {'name': 'MissingInfo', 'locationInfo': None},
                {'name': 'MissingZones', 'locationInfo': [dict(edge, extendedLocations=None)]},
            ]},
            {'value': [
                {'name': 'Standard_D2s', 'resourceType': 'virtualMachines', 'locationInfo': [
                    {'location': 'westus', 'zones': ['2']}, edge,
                ]},
                {'name': 'Standard_D4s', 'resourceType': 'virtualMachines', 'locationInfo': [
                    {'location': 'westus', 'extendedLocations': ['losangeles']},
                ]},
            ]},
        ]
        exit_code, output, send_request = self.invoke_with_sku_pages(
            ['-l', 'westus', '--edge-zone', 'LOSANGELES', '--all', '-o', 'json'], pages)

        self.assertEqual(exit_code, 0)
        result = json.loads(output)
        self.assertEqual([sku['name'] for sku in result], ['Standard_D2s', 'Standard_D4s'])
        self.assertEqual(result[0]['locationInfo'], [edge])
        self.assertEqual(send_request.call_count, 2)
        first, second = [urlparse(call.kwargs['request'].url) for call in send_request.call_args_list]
        query = parse_qs(first.query)
        self.assertEqual(query['$filter'], ["location eq 'westus'"])
        self.assertEqual(query['includeExtendedLocations'], ['true'])
        self.assertEqual(second.path, urlparse(next_link).path)
        self.assertEqual(parse_qs(second.query), parse_qs(urlparse(next_link).query))

    def test_edge_zone_restrictions_and_filters(self):
        edge = {'location': 'westus', 'extendedLocations': ['losangeles'], 'type': 'EdgeZone'}
        unavailable = {'type': 'Location', 'reasonCode': 'NotAvailableForSubscription'}
        skus = [
            ('Standard_D2', 'virtualMachines', [
                dict(unavailable, values=['westus']),
                dict(unavailable, values=['anotherzone']),
                dict(unavailable, type='Zone', values=['losangeles']),
                dict(unavailable, reasonCode='QuotaId', values=['losangeles']),
            ]),
            ('Standard_D4', 'virtualMachines', [dict(unavailable, values=['LosAngeles'])]),
            ('Standard_D8', 'virtualMachines', [
                dict(unavailable, restrictionInfo={'locations': ['LOSANGELES']}),
            ]),
            ('Standard_E2', 'virtualMachines', []),
            ('Standard_D_Disk', 'disks', []),
        ]
        pages = [{'value': [
            {'name': name, 'resourceType': resource_type, 'locationInfo': [edge], 'restrictions': restrictions}
            for name, resource_type, restrictions in skus
        ]}]
        args = ['--edge-zone', 'losangeles', '--size', 'Standard_D', '--resource-type', 'virtualMachines']
        exit_code, output, _ = self.invoke_with_sku_pages([*args, '-o', 'json'], pages, default_location='westus')
        self.assertEqual(exit_code, 0)
        self.assertEqual([sku['name'] for sku in json.loads(output)], ['Standard_D2'])

        exit_code, output, _ = self.invoke_with_sku_pages(
            [*args, '-l', 'westus', '--all', '-o', 'table'], pages)
        self.assertEqual(exit_code, 0)
        self.assertIn('Standard_D4', output)
        self.assertIn('Standard_D8', output)
        self.assertIn('NotAvailableForSubscription, type: Location, locations: LosAngeles', output)
        self.assertNotIn('Standard_E2', output)
        self.assertNotIn('Standard_D_Disk', output)

    def test_edge_zone_invalid_arguments_do_not_query_skus(self):
        cases = [
            (['--edge-zone', ''], '--edge-zone must not be empty.'),
            (['--edge-zone', 'losangeles'], '--edge-zone requires --location.'),
            (['-l', 'westus', '--edge-zone', 'losangeles', '-z', 'false'], '--edge-zone cannot be used with --zone.'),
        ]
        for args, message in cases:
            with self.subTest(args=args), mock.patch('azure.cli.core.AzCli.exception_handler', return_value=1) as on_error:
                exit_code, _, send_request = self.invoke_with_sku_pages(args, [])
                self.assertNotEqual(exit_code, 0)
                self.assertEqual(str(on_error.call_args.args[0]), message)
                send_request.assert_not_called()
