# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import os
from io import BytesIO
from unittest.mock import Mock, call, patch

from requests import Response
from urllib3.response import HTTPResponse

from azure.appconfiguration import FeatureFlag, FeatureFlagClient
from azure.core import MatchConditions
from azure.core.exceptions import HttpResponseError, ResourceExistsError, ResourceModifiedError, ResourceNotFoundError as SDKResourceNotFoundError
from azure.core.paging import ItemPaged
from azure.cli.testsdk import ScenarioTest
from azure.cli.core.azclierror import ResourceNotFoundError, MutuallyExclusiveArgumentError, RequiredArgumentMissingError, InvalidArgumentValueError, AzureResponseError, ValidationError
from azure.cli.command_modules.appconfig._constants import FeatureFlagConstants
from azure.cli.testsdk.scenario_tests import AllowLargeResponse
from azure.cli.command_modules.appconfig.tests.latest._test_utils import AppConfigResourceGroupPreparer, create_config_store, CredentialResponseSanitizer, register_appconfig_query_matcher, register_appconfig_recording_processors

TEST_DIR = os.path.abspath(os.path.join(os.path.abspath(__file__), '..'))


class AppConfigEnhancedFeatureSetTests(ScenarioTest):

    def test_enhanced_feature_set_flag_request_and_output(self):
        conditions = {
            'requirement_type': 'All',
            'filters': [{'name': 'Microsoft.TimeWindow',
                         'parameters': {'Start': 'Wed, 01 Jan 2025 00:00:00 GMT'}}]
        }
        variants = [
            {'name': 'Blue', 'value': 'blue', 'content_type': 'text/plain', 'status_override': 'Enabled'},
            {'name': 'Off', 'value': 'off', 'content_type': 'text/plain', 'status_override': 'Disabled'}
        ]
        allocation = {
            'default_when_disabled': 'Off',
            'default_when_enabled': 'Blue',
            'percentile': [{'variant': 'Blue', 'percentile_from': 0, 'percentile_to': 100}],
            'user': [{'variant': 'Blue', 'users': ['alice']}],
            'group': [{'variant': 'Blue', 'groups': ['team']}],
            'seed': 'test-seed'
        }
        full_flag = {
            'name': 'Beta', 'enabled': True, 'description': 'Full flag',
            'conditions': conditions, 'variants': variants, 'allocation': allocation,
            'telemetry': {'enabled': True, 'metadata': {'source': 'cli'}},
            'tags': {'previous': 'value'}
        }
        shorthand = (
            "{name:Beta,enabled:true,description:'Full flag',"
            "conditions:{requirement_type:All,filters:[{name:Microsoft.TimeWindow,"
            "parameters:{Start:'Wed, 01 Jan 2025 00:00:00 GMT'}}]},"
            "variants:[{name:Blue,value:blue,content_type:text/plain,status_override:Enabled},"
            "{name:Off,value:off,content_type:text/plain,status_override:Disabled}],"
            "allocation:{default_when_disabled:Off,default_when_enabled:Blue,"
            "percentile:[{variant:Blue,percentile_from:0,percentile_to:100}],"
            "user:[{variant:Blue,users:[alice]}],group:[{variant:Blue,groups:[team]}],seed:test-seed},"
            "telemetry:{enabled:true,metadata:{source:cli}},tags:{previous:value}}"
        )
        expected_request = {key: value for key, value in full_flag.items() if key != 'name'}
        expected_request['allocation'] = dict(
            allocation, percentile=[{'variant': 'Blue', 'from': 0, 'to': 100}])
        empty_flag = {
            'name': 'Beta', 'enabled': False, 'label': None, 'description': None,
            'conditions': None, 'variants': [], 'allocation': None,
            'telemetry': None, 'tags': {}, 'last_modified': None
        }

        for syntax, full_argument, replacement_argument in (
                ('JSON', "'{}'".format(json.dumps(full_flag)), '\'{"name":"Beta","enabled":false}\''),
                ('shorthand', '"{}"'.format(shorthand), '"{name:Beta,enabled:false}"')):
            with self.subTest(syntax=syntax):
                requests = []
                stored_flag = dict(empty_flag)

                def send(method, url, **kwargs):
                    body = json.loads(kwargs['data']) if method == 'PUT' else None
                    requests.append((method, body))
                    if method == 'PUT':
                        stored_flag.clear()
                        stored_flag.update(empty_flag)
                        stored_flag.update(body)
                    response = Response()
                    response.status_code = 200
                    response.headers['Content-Type'] = 'application/json'
                    response._content = json.dumps(stored_flag).encode('utf-8')
                    response.raw = HTTPResponse(body=BytesIO(response.content), preload_content=False)
                    return response

                with patch('requests.Session.request', side_effect=send), FeatureFlagClient.from_connection_string(
                        'Endpoint=https://example.azconfig.io;Id=test;Secret=c2VjcmV0') as client:
                    with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client',
                               return_value=client):
                        self.kwargs['flag_argument'] = full_argument
                        populated = self.cmd(
                            'appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io '
                            '--auth-mode login --flag {flag_argument} -y').get_output_in_json()
                        self.assertEqual(requests, [('PUT', expected_request)])
                        expected_output = dict(full_flag, label=None, last_modified=None)
                        self.assertEqual(populated, expected_output)
                        shown = self.cmd(
                            'appconfig enhanced-feature-flag show --endpoint https://example.azconfig.io '
                            '--auth-mode login --feature-name Beta').get_output_in_json()
                        self.assertEqual(shown, expected_output)

                        self.kwargs['flag_argument'] = replacement_argument
                        replaced = self.cmd(
                            'appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io '
                            '--auth-mode login --flag {flag_argument} -y').get_output_in_json()
                        self.assertEqual(requests[-1], ('PUT', {'enabled': False, 'tags': {}}))
                        self.assertEqual(replaced, empty_flag)
                        shown = self.cmd(
                            'appconfig enhanced-feature-flag show --endpoint https://example.azconfig.io '
                            '--auth-mode login --feature-name Beta').get_output_in_json()
                        self.assertEqual(shown, empty_flag)
                        self.assertEqual([method for method, _ in requests], ['PUT', 'GET', 'PUT', 'GET'])

    def test_enhanced_feature_set_requires_name(self):
        for arguments in ('', '--flag "{}"', '--flag "{name:null,enabled:false}"'):
            with self.subTest(arguments=arguments):
                self.kwargs['arguments'] = arguments
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    with self.assertRaisesRegex(RequiredArgumentMissingError, "name.*required"):
                        self.cmd('appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io '
                                 '--auth-mode login -y {arguments}')

                    get_client.assert_not_called()

    def test_enhanced_feature_set_name_sources(self):
        for arguments in (
                '--feature-name Beta',
                '--flag "{name:Beta,enabled:false}"',
                '--feature-name Beta --flag "{enabled:false}"',
                '--feature-name Beta --flag "{name:Beta,enabled:false}"'):
            with self.subTest(arguments=arguments):
                self.kwargs['arguments'] = arguments
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    client.get_feature_flag.return_value = FeatureFlag(name='Beta', enabled=False)
                    client.set_feature_flag.side_effect = lambda flag, **kwargs: flag

                    self.cmd('appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io '
                             '--auth-mode login -y {arguments}',
                             checks=[self.check('name', 'Beta'), self.check('enabled', False)])

                    client.set_feature_flag.assert_called_once()
                    self.assertEqual(client.set_feature_flag.call_args.args[0].name, 'Beta')

    def test_enhanced_feature_set_flag_conflicts(self):
        for arguments, conflicting_options in (
                ('--description updated', '--description'),
                ('--requirement-type All', '--requirement-type'),
                ('--telemetry-enabled true', '--telemetry-enabled'),
                ('--telemetry-enabled false', '--telemetry-enabled'),
                ('--description updated --requirement-type Any --telemetry-enabled false',
                 '--description, --requirement-type, --telemetry-enabled')):
            with self.subTest(arguments=arguments):
                self.kwargs.update({
                    'flag': '{"name":"Beta","enabled":false}',
                    'arguments': arguments
                })
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    with self.assertRaisesRegex(
                            MutuallyExclusiveArgumentError, '--flag cannot be combined with ' + conflicting_options):
                        self.cmd("appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io "
                                 "--auth-mode login --flag '{flag}' -y {arguments}")

                    get_client.assert_not_called()

    def test_enhanced_feature_set_flag_metadata_overrides(self):
        for arguments, expected_label, expected_tags in (
                ('', 'original', {'source': 'flag', 'original': 'value'}),
                ('--label override', 'override', {'source': 'flag', 'original': 'value'}),
                ('--tags source=cli added=value', 'original', {'source': 'cli', 'added': 'value'}),
                ('--label override --tags source=cli added=value',
                 'override', {'source': 'cli', 'added': 'value'})):
            with self.subTest(arguments=arguments):
                self.kwargs.update({
                    'flag': '{"name":"Beta","enabled":true,"label":"original","etag":"stale-etag",'
                            '"tags":{"source":"flag","original":"value"}}',
                    'arguments': arguments
                })
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    client.set_feature_flag.side_effect = lambda flag, **kwargs: flag

                    self.cmd("appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io "
                             "--auth-mode login --flag '{flag}' -y {arguments}",
                             checks=[self.check('name', 'Beta'),
                                     self.check('enabled', True),
                                     self.check('label', expected_label),
                                     self.check('tags', expected_tags)])

                    client.get_feature_flag.assert_not_called()
                    client.set_feature_flag.assert_called_once()
                    self.assertEqual(client.set_feature_flag.call_args.kwargs,
                                     {'match_condition': MatchConditions.Unconditionally})
                    submitted_flag = client.set_feature_flag.call_args.args[0]
                    self.assertIsNone(submitted_flag.etag)
                    self.assertEqual(submitted_flag.label, expected_label)
                    self.assertEqual(submitted_flag.tags, expected_tags)

    def test_enhanced_feature_set_flag_encodes_filter_parameters(self):
        self.kwargs['flag'] = json.dumps({
            'name': 'Beta',
            'enabled': True,
            'conditions': {
                'filters': [
                    {'name': 'Microsoft.Targeting',
                     'parameters': {'Audience': {'Users': ['alice'],
                                                 'Groups': [{'Name': 'Ring0', 'RolloutPercentage': 100}],
                                                 'DefaultRolloutPercentage': 50}}},
                    {'name': 'Microsoft.TimeWindow',
                     'parameters': {'Start': 'Wed, 01 Jan 2025 00:00:00 GMT'}},
                    {'name': 'Custom',
                     'parameters': {'Count': 5, 'Enabled': True, 'Empty': None}}
                ]
            }
        })
        expected_parameters = [
            {'Audience': '{"Users":["alice"],"Groups":[{"Name":"Ring0","RolloutPercentage":100}],"DefaultRolloutPercentage":50}'},
            {'Start': 'Wed, 01 Jan 2025 00:00:00 GMT'},
            {'Count': '5', 'Enabled': 'true', 'Empty': None}
        ]

        with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
            client = get_client.return_value
            client.set_feature_flag.side_effect = lambda flag, **kwargs: flag

            output = self.cmd("appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io "
                              "--auth-mode login --flag '{flag}' -y").get_output_in_json()

            submitted_flag = client.set_feature_flag.call_args.args[0]
            self.assertEqual([feature_filter.parameters for feature_filter in submitted_flag.conditions.filters],
                             expected_parameters)
            self.assertEqual([feature_filter['parameters'] for feature_filter in output['conditions']['filters']],
                             expected_parameters)

    def test_enhanced_feature_set_flag_non_object(self):
        for flag in ([], [1], True, 42, 'Beta'):
            with self.subTest(flag=flag):
                self.kwargs['flag'] = json.dumps(flag)
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    with self.assertRaisesRegex(InvalidArgumentValueError, '--flag must be a JSON object'):
                        self.cmd("appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io "
                                 "--auth-mode login --feature-name Beta --flag '{flag}' -y")

                    get_client.assert_not_called()

    def test_enhanced_feature_set_flag_null(self):
        for arguments in ('', '--feature-name Beta', '--feature-name Beta --description updated'):
            with self.subTest(arguments=arguments):
                self.kwargs['arguments'] = arguments
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    with self.assertRaisesRegex(InvalidArgumentValueError, '--flag must be a JSON object'):
                        self.cmd('appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io '
                                 '--auth-mode login --flag null -y {arguments}')

                    get_client.assert_not_called()

    def test_enhanced_feature_set_flag_name_types(self):
        for feature_name in (123, 0, True, False, [], ['Beta'], {}, {'name': 'Beta'}):
            for arguments in ('', '--feature-name Beta'):
                with self.subTest(feature_name=feature_name, arguments=arguments):
                    self.kwargs.update({
                        'flag': json.dumps({'name': feature_name, 'enabled': False}),
                        'arguments': arguments
                    })
                    with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                        with self.assertRaisesRegex(InvalidArgumentValueError, "name.*must be a string"):
                            self.cmd("appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io "
                                     "--auth-mode login --flag '{flag}' -y {arguments}")

                        get_client.assert_not_called()

    def test_enhanced_feature_set_flag_invalid_names(self):
        for feature_name in ('', 'Beta%', 'Beta:Feature'):
            for name_source in ('flag', 'feature-name'):
                with self.subTest(feature_name=feature_name, name_source=name_source):
                    self.kwargs.update({
                        'flag': json.dumps({'name': feature_name} if name_source == 'flag' else {'enabled': False}),
                        'arguments': '--feature-name "{}"'.format(feature_name) if name_source == 'feature-name' else ''
                    })
                    with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                        with self.assertRaisesRegex(InvalidArgumentValueError, 'Feature name cannot'):
                            self.cmd("appconfig enhanced-feature-flag set --endpoint https://example.azconfig.io "
                                     "--auth-mode login --flag '{flag}' -y {arguments}")

                        get_client.assert_not_called()


class AppConfigEnhancedFeatureConcurrencyTests(ScenarioTest):

    def test_enhanced_feature_conditional_request_headers(self):
        for operation, exists, arguments, expected_match, expected_none_match in (
                ('set', False, '--description created', None, '*'),
                ('set', True, '--description updated', '"original-etag"', None),
                ('enable', True, '', '"original-etag"', None),
                ('disable', True, '', '"original-etag"', None),
                ('set', True, '--flag "{name:Beta,enabled:true,etag:stale-etag}"', None, None)):
            with self.subTest(operation=operation, exists=exists, arguments=arguments):
                requests = []

                def send(method, url, **kwargs):
                    requests.append((method, kwargs['headers']))
                    response = Response()
                    response.status_code = 404 if method == 'GET' and not exists else 200
                    response.headers['Content-Type'] = 'application/json'
                    response.headers['ETag'] = '"original-etag"'
                    body = {'name': 'Beta', 'enabled': True, 'etag': 'original-etag'}
                    if method == 'PUT':
                        body.update(json.loads(kwargs['data']))
                    response._content = json.dumps(body).encode('utf-8')
                    response.raw = HTTPResponse(body=BytesIO(response.content), preload_content=False)
                    return response

                with patch('requests.Session.request', side_effect=send), FeatureFlagClient.from_connection_string(
                        'Endpoint=https://example.azconfig.io;Id=test;Secret=c2VjcmV0') as client:
                    with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client',
                               return_value=client):
                        self.kwargs.update({'operation': operation, 'arguments': arguments})
                        self.cmd('appconfig enhanced-feature-flag {operation} --endpoint https://example.azconfig.io '
                                 '--auth-mode login --feature-name Beta -y {arguments}')

                self.assertEqual([method for method, _ in requests],
                                 ['PUT'] if '--flag' in arguments else ['GET', 'PUT'])
                write_headers = requests[-1][1]
                self.assertEqual(write_headers.get('If-Match'), expected_match)
                self.assertEqual(write_headers.get('If-None-Match'), expected_none_match)

    def test_enhanced_feature_conditional_writes(self):
        for operation, exists, expected_condition in (
                ('set', False, MatchConditions.IfMissing),
                ('set', True, MatchConditions.IfNotModified),
                ('enable', True, MatchConditions.IfNotModified),
                ('disable', True, MatchConditions.IfNotModified)):
            with self.subTest(operation=operation, exists=exists):
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    if exists:
                        client.get_feature_flag.return_value = FeatureFlag(
                            name='Beta', enabled=True, description='preserved', etag='original-etag')
                    else:
                        client.get_feature_flag.side_effect = SDKResourceNotFoundError('Not found')
                    client.set_feature_flag.side_effect = lambda flag, **kwargs: flag
                    self.kwargs['operation'] = operation

                    self.cmd('appconfig enhanced-feature-flag {operation} --endpoint https://example.azconfig.io '
                             '--auth-mode login --feature-name Beta -y',
                             checks=[self.check('name', 'Beta'),
                                     self.check('enabled', exists and operation != 'disable'),
                                     self.check('description', 'preserved' if exists else None)])

                    client.get_feature_flag.assert_called_once_with(name='Beta', label=None)
                    client.set_feature_flag.assert_called_once()
                    self.assertEqual(client.set_feature_flag.call_args.kwargs, {'match_condition': expected_condition})
                    submitted_flag = client.set_feature_flag.call_args.args[0]
                    self.assertEqual(submitted_flag.etag, 'original-etag' if exists else None)

    def test_enhanced_feature_concurrent_write_errors(self):
        for operation, exists, error in (
                ('set', False, ResourceExistsError('Concurrent creation')),
                ('set', True, ResourceModifiedError('Concurrent update')),
                ('set', True, SDKResourceNotFoundError('Concurrent deletion')),
                ('enable', True, ResourceModifiedError('Concurrent update')),
                ('enable', True, SDKResourceNotFoundError('Concurrent deletion')),
                ('disable', True, ResourceModifiedError('Concurrent update')),
                ('disable', True, SDKResourceNotFoundError('Concurrent deletion'))):
            with self.subTest(operation=operation, exists=exists, error=type(error).__name__):
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    if exists:
                        client.get_feature_flag.return_value = FeatureFlag(name='Beta', enabled=False, etag='original-etag')
                    else:
                        client.get_feature_flag.side_effect = SDKResourceNotFoundError('Not found')
                    client.set_feature_flag.side_effect = error
                    self.kwargs['operation'] = operation

                    with self.assertRaisesRegex(AzureResponseError, str(error)):
                        self.cmd('appconfig enhanced-feature-flag {operation} --endpoint https://example.azconfig.io '
                                 '--auth-mode login --feature-name Beta -y')

                    client.set_feature_flag.assert_called_once()
                    expected_condition = MatchConditions.IfNotModified if exists else MatchConditions.IfMissing
                    self.assertEqual(client.set_feature_flag.call_args.kwargs, {'match_condition': expected_condition})


class AppConfigEnhancedFeatureDeleteTests(ScenarioTest):

    def test_enhanced_feature_delete_partial_failure_continues(self):
        flags = [FeatureFlag(name=name, enabled=False) for name in ('First', 'Second', 'Third', 'Fourth')]
        with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
            client = get_client.return_value
            client.list_feature_flags.return_value = flags
            client.delete_feature_flag.side_effect = [
                flags[0], HttpResponseError('Service unavailable'),
                ResourceModifiedError('Concurrent update'), flags[3]]

            with patch('azure.cli.command_modules.appconfig.enhanced_feature.logger') as logger:
                self.cmd('appconfig enhanced-feature-flag delete --endpoint https://example.azconfig.io '
                         '--auth-mode login --feature-name "*" -y',
                         checks=[self.check('[].name', ['First', 'Fourth'])])

                logger.error.assert_called_once()
                errors = json.loads(logger.error.call_args.args[1])
                self.assertIn('Service unavailable', errors[0])
                self.assertIn("Failed to delete feature flag 'Third'", errors[1])
                self.assertIn('conflicting operation', errors[1])

            self.assertEqual(client.delete_feature_flag.call_args_list, [
                call(name=flag.name, label=flag.label, etag=flag.etag,
                     match_condition=MatchConditions.IfNotModified) for flag in flags])

    def test_enhanced_feature_delete_all_failures_are_reported(self):
        flags = [FeatureFlag(name=name, enabled=False) for name in ('First', 'Second')]
        with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
            client = get_client.return_value
            client.list_feature_flags.return_value = flags
            client.delete_feature_flag.side_effect = [
                HttpResponseError('First failure'), HttpResponseError('Second failure')]

            with self.assertRaises(AzureResponseError) as error:
                self.cmd('appconfig enhanced-feature-flag delete --endpoint https://example.azconfig.io '
                         '--auth-mode login --feature-name "*" -y')

            self.assertIn('Delete operation failed.', str(error.exception))
            self.assertIn('First failure', str(error.exception))
            self.assertIn('Second failure', str(error.exception))
            self.assertEqual(client.delete_feature_flag.call_count, 2)

    def test_enhanced_feature_delete_requires_feature_name(self):
        with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
            with self.assertRaises(SystemExit) as error:
                self.cmd('appconfig enhanced-feature-flag delete --endpoint https://example.azconfig.io --auth-mode login -y')

            self.assertEqual(error.exception.code, 2)
            get_client.assert_not_called()

    def test_enhanced_feature_delete_explicit_selectors(self):
        for selector in ('Beta', 'Beta*', '*'):
            with self.subTest(selector=selector):
                feature_flag = FeatureFlag(name='Beta', enabled=False)
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    client.list_feature_flags.return_value = [feature_flag]
                    client.delete_feature_flag.return_value = feature_flag

                    self.cmd('appconfig enhanced-feature-flag delete --endpoint https://example.azconfig.io '
                             '--auth-mode login --feature-name "{}" -y'.format(selector),
                             checks=[self.check('[0].name', 'Beta')])

                    client.list_feature_flags.assert_called_once_with(
                        name_filter=selector, label_filter='\\0', tags_filter=None)
                    client.delete_feature_flag.assert_called_once_with(
                        name='Beta', label=None, etag=feature_flag.etag,
                        match_condition=MatchConditions.IfNotModified)


class AppConfigEnhancedFeatureListTests(ScenarioTest):

    def test_enhanced_feature_list_limits_and_pagination(self):
        for arguments, total, expected_count, expected_pages in (
                ('', 137, 100, 3),
                ('--top 1', 137, 1, 1),
                ('--top 55', 137, 55, 2),
                ('--top 120', 137, 120, 3),
                ('--all', 137, 137, 4),
                ('--all --top 1', 137, 137, 4),
                ('', 7, 7, 1),
                ('--top 55', 7, 7, 1),
                ('', 0, 0, 1)):
            with self.subTest(arguments=arguments, total=total):
                feature_flags = [FeatureFlag(name='Beta{}'.format(index), enabled=False)
                                 for index in range(total)]
                pages = [feature_flags[index:index + 40] for index in range(0, total, 40)] or [[]]
                get_next = Mock(side_effect=[
                    (str(index + 1) if index + 1 < len(pages) else None, page)
                    for index, page in enumerate(pages)
                ])
                self.kwargs['arguments'] = arguments
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    client.list_feature_flags.return_value = ItemPaged(get_next, lambda response: response)

                    self.cmd('appconfig enhanced-feature-flag list --endpoint https://example.azconfig.io '
                             '--auth-mode login {arguments}',
                             checks=[self.check('length(@)', expected_count),
                                     self.check('[].name', [flag.name for flag in feature_flags[:expected_count]])])

                    client.list_feature_flags.assert_called_once_with(
                        name_filter=None, label_filter=None, tags_filter=None)
                    self.assertEqual(get_next.call_args_list,
                                     [call(None)] + [call(str(index)) for index in range(1, expected_pages)])


class AppConfigEnhancedFeatureProjectionTests(ScenarioTest):

    def test_enhanced_feature_field_projection(self):
        flags = [
            {'name': 'Beta', 'enabled': True, 'description': 'First flag', 'tags': {'source': 'first'}},
            {'name': 'Gamma', 'enabled': False, 'description': 'Second flag', 'tags': {'source': 'second'}}
        ]
        for operation in ('show', 'list'):
            for fields in (['name', 'enabled'], ['description', 'tags']):
                with self.subTest(operation=operation, fields=fields):
                    with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                        client = get_client.return_value
                        client.get_feature_flag.return_value = FeatureFlag.from_dict(flags[0])
                        client.list_feature_flags.return_value = [FeatureFlag.from_dict(flag) for flag in flags]
                        self.kwargs.update({
                            'operation': operation,
                            'fields': ' '.join(fields),
                            'selector': '--feature-name Beta' if operation == 'show' else ''
                        })
                        output = self.cmd(
                            'appconfig enhanced-feature-flag {operation} --endpoint https://example.azconfig.io '
                            '--auth-mode login {selector} --fields {fields}').get_output_in_json()
                        items = [output] if operation == 'show' else output
                        expected_flags = flags[:1] if operation == 'show' else flags
                        self.assertEqual(len(items), len(expected_flags))
                        for item, flag in zip(items, expected_flags):
                            self.assertEqual(set(item), set(fields))
                            self.assertEqual(item, {field: flag[field] for field in fields})


class AppConfigEnhancedFeatureAudienceTests(ScenarioTest):

    def _set_audience(self, existing_flag, arguments):
        self.kwargs['arguments'] = arguments
        with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
            client = get_client.return_value
            client.get_feature_flag.return_value = FeatureFlag.from_dict(existing_flag)
            client.set_feature_flag.side_effect = lambda flag, **kwargs: flag

            self.cmd('appconfig enhanced-feature-flag audience set --endpoint https://example.azconfig.io '
                     '--auth-mode login --feature-name Beta -y {arguments}')

            self.assertEqual(client.set_feature_flag.call_args.kwargs, {'match_condition': MatchConditions.IfNotModified})
            return client.set_feature_flag.call_args.args[0]

    def test_enhanced_feature_audience_set_adds_targeting_filter(self):
        existing_flag = {
            'name': 'Beta', 'enabled': True, 'description': 'Beta flag',
            'conditions': {'filters': [{'name': 'Microsoft.TimeWindow', 'parameters': {'Start': 'Fri, 01 Jan 2027 08:00:00 GMT'}}]},
            'telemetry': {'enabled': True}, 'tags': {'team': 'checkout'}
        }
        expected_audience = {
            'Users': ['alice', 'bob'],
            'Groups': [{'Name': 'Ring0', 'RolloutPercentage': 100}, {'Name': 'dept=eng', 'RolloutPercentage': 50}],
            'DefaultRolloutPercentage': 12.5,
            'Exclusion': {'Users': ['carol'], 'Groups': ['Contractors']}
        }

        submitted_flag = self._set_audience(
            existing_flag,
            '--default-percentage 12.5 --users alice bob --groups Ring0=100 dept=eng=50 '
            '--excluded-users carol --excluded-groups Contractors')

        self.assertEqual([(feature_filter.name, feature_filter.parameters) for feature_filter in submitted_flag.conditions.filters], [
            ('Microsoft.TimeWindow', {'Start': 'Fri, 01 Jan 2027 08:00:00 GMT'}),
            ('Microsoft.Targeting', {'Audience': json.dumps(expected_audience, separators=(',', ':'))})
        ])
        self.assertEqual(submitted_flag.description, 'Beta flag')
        self.assertTrue(submitted_flag.telemetry.enabled)
        self.assertEqual(submitted_flag.tags, {'team': 'checkout'})

    def test_enhanced_feature_audience_set_updates_existing_audience(self):
        audience = {
            'Users': ['alice'],
            'Groups': [{'Name': 'Ring0', 'RolloutPercentage': 100}],
            'DefaultRolloutPercentage': 10,
            'Exclusion': {'Users': ['carol'], 'Groups': []}
        }
        existing_flag = {
            'name': 'Beta', 'enabled': True,
            'conditions': {'requirement_type': 'All',
                           'filters': [{'name': 'targeting', 'parameters': {'Audience': json.dumps(audience)}}]}
        }

        for arguments, changes in (
                ('--default-percentage 50', {'DefaultRolloutPercentage': 50}),
                ('--users ""', {'Users': []}),
                ('--groups Ring1=20', {'Groups': [{'Name': 'Ring1', 'RolloutPercentage': 20}]}),
                ('--excluded-groups Contractors', {'Exclusion': {'Users': ['carol'], 'Groups': ['Contractors']}})):
            with self.subTest(arguments=arguments):
                submitted_flag = self._set_audience(existing_flag, arguments)

                [targeting_filter] = submitted_flag.conditions.filters
                self.assertEqual(targeting_filter.name, 'targeting')
                self.assertEqual(json.loads(targeting_filter.parameters['Audience']), dict(audience, **changes))
                self.assertEqual(submitted_flag.conditions.requirement_type, 'All')

    def test_enhanced_feature_audience_set_invalid_arguments(self):
        for arguments, error_type, message in (
                ('', RequiredArgumentMissingError, 'Provide at least one of'),
                ('--default-percentage 101', InvalidArgumentValueError, 'Use a number from 0 to 100'),
                ('--default-percentage abc', InvalidArgumentValueError, 'Use a number from 0 to 100'),
                ('--groups Ring0', InvalidArgumentValueError, "Use 'Name=Percentage'"),
                ('--groups =50', InvalidArgumentValueError, "Use 'Name=Percentage'"),
                ('--groups Ring0=-1', InvalidArgumentValueError, 'Use a number from 0 to 100'),
                ('--groups Ring0=10 Ring0=20', InvalidArgumentValueError, 'specified more than once')):
            with self.subTest(arguments=arguments):
                self.kwargs['arguments'] = arguments
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    with self.assertRaisesRegex(error_type, message):
                        self.cmd('appconfig enhanced-feature-flag audience set --endpoint https://example.azconfig.io '
                                 '--auth-mode login --feature-name Beta -y {arguments}')

                    get_client.assert_not_called()

    def test_enhanced_feature_audience_set_existing_flag_errors(self):
        audience = json.dumps({'Users': [], 'Groups': [], 'DefaultRolloutPercentage': 10})
        for existing_flag, error_type, message in (
                (None, ResourceNotFoundError, "Enhanced feature flag 'Beta' with label 'None' not found"),
                ({'name': 'Beta', 'conditions': {'filters': [
                    {'name': 'Microsoft.Targeting', 'parameters': {'Audience': audience}},
                    {'name': 'Targeting', 'parameters': {'Audience': audience}}]}},
                 ValidationError, 'more than one Microsoft.Targeting filter'),
                ({'name': 'Beta', 'conditions': {'filters': [
                    {'name': 'Microsoft.Targeting', 'parameters': {'Audience': "OrderedDict({'Users': []})"}}]}},
                 ValidationError, 'is not a JSON object')):
            with self.subTest(existing_flag=existing_flag):
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    if existing_flag is None:
                        client.get_feature_flag.side_effect = SDKResourceNotFoundError('Not found')
                    else:
                        client.get_feature_flag.return_value = FeatureFlag.from_dict(existing_flag)

                    with self.assertRaisesRegex(error_type, message):
                        self.cmd('appconfig enhanced-feature-flag audience set --endpoint https://example.azconfig.io '
                                 '--auth-mode login --feature-name Beta -y --default-percentage 50')

                    client.set_feature_flag.assert_not_called()

    def test_enhanced_feature_audience_set_conflict(self):
        with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
            client = get_client.return_value
            client.get_feature_flag.return_value = FeatureFlag.from_dict({'name': 'Beta', 'enabled': True})
            client.set_feature_flag.side_effect = ResourceModifiedError('Precondition failed')

            with self.assertRaisesRegex(AzureResponseError, "Enhanced feature flag 'Beta' was changed by another operation"):
                self.cmd('appconfig enhanced-feature-flag audience set --endpoint https://example.azconfig.io '
                         '--auth-mode login --feature-name Beta -y --default-percentage 50')


class AppConfigEnhancedFeatureScheduleTests(ScenarioTest):

    def _set_schedule(self, existing_flag, arguments):
        self.kwargs['arguments'] = arguments
        with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
            client = get_client.return_value
            client.get_feature_flag.return_value = FeatureFlag.from_dict(existing_flag)
            client.set_feature_flag.side_effect = lambda flag, **kwargs: flag

            self.cmd('appconfig enhanced-feature-flag schedule set --endpoint https://example.azconfig.io '
                     '--auth-mode login --feature-name Beta -y {arguments}')

            self.assertEqual(client.set_feature_flag.call_args.kwargs, {'match_condition': MatchConditions.IfNotModified})
            return client.set_feature_flag.call_args.args[0]

    def test_enhanced_feature_schedule_set_adds_time_window_filter(self):
        targeting_parameters = {'Audience': '{"Users":[],"Groups":[],"DefaultRolloutPercentage":50}'}
        existing_flag = {
            'name': 'Beta', 'enabled': False,
            'conditions': {'filters': [{'name': 'Microsoft.Targeting', 'parameters': targeting_parameters}]}
        }

        for arguments, expected_parameters in (
                ('--start 2027-01-01T00:00:00-08:00', {'Start': 'Fri, 01 Jan 2027 00:00:00 -0800'}),
                ('--start 2027-01-01T08:00:00Z --end 2027-02-01T08:00:00Z',
                 {'Start': 'Fri, 01 Jan 2027 08:00:00 GMT', 'End': 'Mon, 01 Feb 2027 08:00:00 GMT'}),
                ('--end 2027-02-01T08:00:00', {'End': 'Mon, 01 Feb 2027 08:00:00 GMT'})):
            with self.subTest(arguments=arguments):
                submitted_flag = self._set_schedule(existing_flag, arguments)

                self.assertFalse(submitted_flag.enabled)
                self.assertEqual([(feature_filter.name, feature_filter.parameters) for feature_filter in submitted_flag.conditions.filters], [
                    ('Microsoft.Targeting', targeting_parameters),
                    ('Microsoft.TimeWindow', expected_parameters)
                ])

    def test_enhanced_feature_schedule_set_updates_existing_time_window(self):
        existing_flag = {
            'name': 'Beta', 'enabled': True,
            'conditions': {'filters': [{'name': 'TimeWindow', 'parameters': {
                'Start': 'Fri, 01 Jan 2027 08:00:00 GMT', 'End': 'Mon, 01 Feb 2027 08:00:00 GMT'}}]}
        }

        for arguments, expected_parameters in (
                ('--end 2027-03-01T08:00:00Z', {'Start': 'Fri, 01 Jan 2027 08:00:00 GMT', 'End': 'Mon, 01 Mar 2027 08:00:00 GMT'}),
                ('--end ""', {'Start': 'Fri, 01 Jan 2027 08:00:00 GMT'}),
                ('--start ""', {'End': 'Mon, 01 Feb 2027 08:00:00 GMT'})):
            with self.subTest(arguments=arguments):
                submitted_flag = self._set_schedule(existing_flag, arguments)

                [time_window_filter] = submitted_flag.conditions.filters
                self.assertEqual(time_window_filter.name, 'TimeWindow')
                self.assertEqual(time_window_filter.parameters, expected_parameters)
                self.assertTrue(submitted_flag.enabled)

    def test_enhanced_feature_schedule_set_invalid_arguments(self):
        for arguments, error_type, message in (
                ('', RequiredArgumentMissingError, 'Provide --start, --end or both'),
                ('--start 2027/01/01', InvalidArgumentValueError, 'Invalid --start value'),
                ('--start 2027-02-01T00:00:00Z --end 2027-01-01T00:00:00Z', InvalidArgumentValueError, '--end must be later than --start')):
            with self.subTest(arguments=arguments):
                self.kwargs['arguments'] = arguments
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    with self.assertRaisesRegex(error_type, message):
                        self.cmd('appconfig enhanced-feature-flag schedule set --endpoint https://example.azconfig.io '
                                 '--auth-mode login --feature-name Beta -y {arguments}')

                    get_client.assert_not_called()

    def test_enhanced_feature_schedule_set_existing_flag_errors(self):
        start_only = {'name': 'Beta', 'conditions': {'filters': [
            {'name': 'Microsoft.TimeWindow', 'parameters': {'Start': 'Mon, 01 Feb 2027 08:00:00 GMT'}}]}}
        two_time_windows = {'name': 'Beta', 'conditions': {'filters': [
            {'name': 'Microsoft.TimeWindow', 'parameters': {'Start': 'Mon, 01 Feb 2027 08:00:00 GMT'}},
            {'name': 'Microsoft.TimeWindow', 'parameters': {'End': 'Mon, 01 Mar 2027 08:00:00 GMT'}}]}}

        for existing_flag, arguments, error_type, message in (
                (two_time_windows, '--start 2027-01-01T00:00:00Z', ValidationError, 'more than one Microsoft.TimeWindow filter'),
                (start_only, '--end 2027-01-01T00:00:00Z', InvalidArgumentValueError, 'end time must be later than the start time'),
                (start_only, '--start ""', RequiredArgumentMissingError, 'needs a start or an end time')):
            with self.subTest(arguments=arguments):
                self.kwargs['arguments'] = arguments
                with patch('azure.cli.command_modules.appconfig.enhanced_feature.get_appconfig_feature_flag_client') as get_client:
                    client = get_client.return_value
                    client.get_feature_flag.return_value = FeatureFlag.from_dict(existing_flag)

                    with self.assertRaisesRegex(error_type, message):
                        self.cmd('appconfig enhanced-feature-flag schedule set --endpoint https://example.azconfig.io '
                                 '--auth-mode login --feature-name Beta -y {arguments}')

                    client.set_feature_flag.assert_not_called()


class AppConfigEnhancedFeatureScenarioTest(ScenarioTest):

    @staticmethod
    def _feature_flag_request_matcher(recorded, actual):
        for header in ('If-Match', 'If-None-Match'):
            assert recorded.headers.get(header) == actual.headers.get(header), \
                '{} differs from the recorded request'.format(header)
        if (recorded.method == actual.method == 'PUT'
                and recorded.path.startswith('/ff/') and actual.path.startswith('/ff/')):
            assert json.loads(recorded.body) == json.loads(actual.body), \
                'Feature flag body differs from the recorded request'

    def __init__(self, *args, **kwargs):
        kwargs["recording_processors"] = kwargs.get("recording_processors", []) + [CredentialResponseSanitizer()]
        super().__init__(*args, **kwargs)
        register_appconfig_query_matcher(self)
        register_appconfig_recording_processors(self)
        self.vcr.register_matcher('feature_flag_request', self._feature_flag_request_matcher)
        self.vcr.match_on = (*self.vcr.match_on, 'feature_flag_request')

    @AppConfigResourceGroupPreparer(parameter_name_for_location='location')
    @AllowLargeResponse()
    # Uses Entra ID auth (store created with local auth disabled). For live recording, set
    # AZURE_CLI_TEST_DEV_RESOURCE_GROUP_NAME to a group where you hold "App Configuration Data Owner".
    def test_azconfig_enhanced_feature(self, resource_group, location):
        config_store_name = self.create_random_name(prefix='enhancedfeature', length=24)

        location = 'eastus'
        sku = 'standard'
        self.kwargs.update({
            'config_store_name': config_store_name,
            'rg_loc': location,
            'rg': resource_group,
            'sku': sku,
            'endpoint': 'https://' + config_store_name + '.azconfig.io'
        })
        create_config_store(self, self.kwargs, disable_local_auth=True)

        entry_feature = 'Beta'
        entry_label = 'v1'

        self.kwargs.update({
            'feature_name': entry_feature,
            'label': entry_label
        })

        # Create a brand new enhanced feature flag entry (disabled by default)
        self.cmd('appconfig enhanced-feature-flag set --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} -y',
                 checks=[self.check('name', entry_feature),
                         self.check('enabled', False),
                         self.check('label', entry_label)])

        # Update an existing enhanced feature flag with a description and requirement type
        updated_entry_description = "Beta Testing Feature Flag"
        updated_requirement_type = FeatureFlagConstants.REQUIREMENT_TYPE_ANY
        self.kwargs.update({
            'description': updated_entry_description,
            'requirement_type': updated_requirement_type
        })
        self.cmd('appconfig enhanced-feature-flag set --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} --description "{description}" --requirement-type {requirement_type} -y',
                 checks=[self.check('name', entry_feature),
                         self.check('enabled', False),
                         self.check('label', entry_label),
                         self.check('description', updated_entry_description),
                         self.check('conditions.requirement_type', updated_requirement_type)])

        # Show the enhanced feature flag
        self.cmd('appconfig enhanced-feature-flag show --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label}',
                 checks=[self.check('name', entry_feature),
                         self.check('label', entry_label),
                         self.check('description', updated_entry_description)])

        # Show with field filters
        self.cmd('appconfig enhanced-feature-flag show --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} --fields name enabled',
                 checks=[self.check('name', entry_feature),
                         self.check('enabled', False),
                         self.check('sort(keys(@))', ['enabled', 'name'])])

        # Enable the enhanced feature flag
        self.cmd('appconfig enhanced-feature-flag enable --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} -y',
                 checks=[self.check('name', entry_feature),
                         self.check('enabled', True)])

        # Update telemetry and tags on the enabled flag - enabled state and description must be preserved
        self.cmd('appconfig enhanced-feature-flag set --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} --telemetry-enabled true --tags tag1=value1 tag2=value2 -y',
                 checks=[self.check('enabled', True),
                         self.check('description', updated_entry_description),
                         self.check('telemetry.enabled', True),
                         self.check('tags.tag1', 'value1'),
                         self.check('tags.tag2', 'value2'),
                         self.check('conditions.requirement_type', updated_requirement_type)])

        # Set the entire flag as raw JSON with --flag (full replace of all properties)
        audience = {
            'Users': ['alice'],
            'Groups': [{'Name': 'Ring0', 'RolloutPercentage': 100}],
            'DefaultRolloutPercentage': 50
        }
        self.kwargs['flag_json'] = json.dumps({
            'name': entry_feature,
            'enabled': True,
            'description': 'Set via --flag JSON',
            'conditions': {
                'requirement_type': 'All',
                'filters': [
                    {'name': 'Microsoft.TimeWindow',
                     'parameters': {'Start': 'Wed, 01 Jan 2025 00:00:00 GMT'}},
                    {'name': 'Microsoft.Targeting', 'parameters': {'Audience': audience}},
                    {'name': 'Custom', 'parameters': {'Count': 5, 'Enabled': False}}
                ]
            }
        })
        expected_filters = [
            {'name': 'Microsoft.TimeWindow',
             'parameters': {'Start': 'Wed, 01 Jan 2025 00:00:00 GMT'}},
            {'name': 'Microsoft.Targeting',
             'parameters': {'Audience': '{"Users":["alice"],"Groups":[{"Name":"Ring0","RolloutPercentage":100}],"DefaultRolloutPercentage":50}'}},
            {'name': 'Custom', 'parameters': {'Count': '5', 'Enabled': 'false'}}
        ]
        self.cmd("appconfig enhanced-feature-flag set --endpoint {endpoint} --auth-mode login --label {label} --flag '{flag_json}' -y",
                 checks=[self.check('name', entry_feature),
                         self.check('enabled', True),
                         self.check('description', 'Set via --flag JSON'),
                         self.check('conditions.requirement_type', 'All'),
                         self.check('conditions.filters', expected_filters),
                         self.check('telemetry', None),
                         self.check('tags', {})])

        self.cmd('appconfig enhanced-feature-flag show --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label}',
                 checks=[self.check('name', entry_feature),
                         self.check('label', entry_label),
                         self.check('conditions.filters', expected_filters)])

        # Overwrite the same flag with shorthand syntax - full replace drops the previous conditions
        self.kwargs['flag_shorthand'] = "{name:Beta,enabled:true,description:'Set via --flag shorthand'}"
        self.cmd('appconfig enhanced-feature-flag set --endpoint {endpoint} --auth-mode login --label {label} --flag "{flag_shorthand}" -y',
                 checks=[self.check('name', entry_feature),
                         self.check('enabled', True),
                         self.check('description', 'Set via --flag shorthand'),
                         self.check('conditions', None),
                         self.check('telemetry', None),
                         self.check('tags', {})])

        # --flag is mutually exclusive with content arguments (validated before any request)
        with self.assertRaisesRegex(MutuallyExclusiveArgumentError, "--flag cannot be combined with --description"):
            self.cmd("appconfig enhanced-feature-flag set --endpoint {endpoint} --auth-mode login --label {label} --flag '{flag_json}' --description x -y")

        # The name inside --flag must match --feature-name when both are provided
        self.kwargs['flag_mismatch'] = '{"name":"Delta","enabled":true}'
        with self.assertRaisesRegex(MutuallyExclusiveArgumentError, "Feature name mismatch"):
            self.cmd("appconfig enhanced-feature-flag set --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} --flag '{flag_mismatch}' -y")

        # Disable the enhanced feature flag
        self.cmd('appconfig enhanced-feature-flag disable --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} -y',
                 checks=[self.check('name', entry_feature),
                         self.check('enabled', False)])

        # List enhanced feature flags
        self.cmd('appconfig enhanced-feature-flag list --endpoint {endpoint} --auth-mode login --fields name enabled',
                 checks=[self.check('@', [{'name': entry_feature, 'enabled': False}])])

        # Delete the enhanced feature flag
        self.cmd('appconfig enhanced-feature-flag delete --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} -y',
                 checks=[self.check('[0].name', entry_feature),
                         self.check('[0].label', entry_label)])

        # Confirm deletion
        self.cmd('appconfig enhanced-feature-flag list --endpoint {endpoint} --auth-mode login',
                 checks=[self.is_empty()])

        # Show a non-existent enhanced feature flag should fail
        with self.assertRaisesRegex(ResourceNotFoundError, "Enhanced feature flag '{}' with label '{}' does not exist.".format(entry_feature, entry_label)):
            self.cmd('appconfig enhanced-feature-flag show --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label}')

        # Enable a non-existent enhanced feature flag should fail
        with self.assertRaisesRegex(ResourceNotFoundError, "Enhanced feature flag '{}' with label '{}' not found.".format(entry_feature, entry_label)):
            self.cmd('appconfig enhanced-feature-flag enable --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} -y')

        # Disable a non-existent enhanced feature flag should fail
        with self.assertRaisesRegex(ResourceNotFoundError, "Enhanced feature flag '{}' with label '{}' not found.".format(entry_feature, entry_label)):
            self.cmd('appconfig enhanced-feature-flag disable --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} -y')

        # Delete when no enhanced feature flag matches is a no-op that returns an empty result
        self.cmd('appconfig enhanced-feature-flag delete --endpoint {endpoint} --auth-mode login --feature-name {feature_name} --label {label} -y',
                 checks=[self.is_empty()])
