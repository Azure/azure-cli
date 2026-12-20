# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from itertools import combinations
from unittest import mock

from azure.core.exceptions import HttpResponseError, ResourceNotFoundError as CoreResourceNotFoundError
from azure.mgmt.cognitiveservices.models import Account as CognitiveServicesAccount
from azure.cli.core.azclierror import (
    AzureResponseError,
    InvalidArgumentValueError,
    RequiredArgumentMissingError,
)
from azure.cli.testsdk import ScenarioTest
from azure.cli.testsdk.scenario_tests.const import MOCKED_SUBSCRIPTION_ID

from azure.cli.command_modules.cognitiveservices.custom import (
    create as account_create,
    recover as account_recover,
    update as account_update,
)


class CognitiveServicesAgentHostingUnitTests(unittest.TestCase):
    RESOURCE_GROUP = 'myResourceGroup'
    ACCOUNT_NAME = 'myAccount'
    MANAGEMENT_IDENTITY = (
        f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}/providers/'
        'Microsoft.ManagedIdentity/userAssignedIdentities/account-control-plane'
    )
    WORKLOAD_IDENTITY = (
        f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}/providers/'
        'Microsoft.ManagedIdentity/userAssignedIdentities/aks-workload'
    )
    CLUSTER_ID = (
        f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}/providers/'
        'Microsoft.ContainerService/managedClusters/cluster1'
    )
    STORAGE_ID = (
        f'/subscriptions/{MOCKED_SUBSCRIPTION_ID}/resourceGroups/{RESOURCE_GROUP}/providers/'
        'Microsoft.Storage/storageAccounts/storage1'
    )
    HOSTING_ARGUMENTS = {
        'agent_hosting_cluster': CLUSTER_ID,
        'agent_hosting_storage': STORAGE_ID,
        'agent_hosting_management_identity': MANAGEMENT_IDENTITY,
        'agent_hosting_workload_identity': WORKLOAD_IDENTITY,
    }

    def setUp(self):
        patcher = mock.patch('azure.cli.command_modules.cognitiveservices._agent_hosting.prepare_agent_hosting')
        self.prepare = patcher.start()
        self.addCleanup(patcher.stop)
        self.prepare.return_value = {
            'storage': self.STORAGE_ID, 'management_identity': self.MANAGEMENT_IDENTITY,
            'workload_identity': self.WORKLOAD_IDENTITY,
        }

    def _call_create(self, include_hosting=True, **overrides):
        client = overrides.pop('client', mock.Mock())
        arguments = {
            'cmd': mock.Mock(),
            'client': client,
            'resource_group_name': self.RESOURCE_GROUP,
            'account_name': self.ACCOUNT_NAME,
            'sku_name': 'S0',
            'kind': 'AIServices',
            'location': 'westus',
        }
        if include_hosting:
            arguments.update(self.HOSTING_ARGUMENTS)
        arguments.update(overrides)
        result = account_create(**arguments)
        return client, result

    def _assert_invalid_hosting_arguments(self, arguments, option):
        client = mock.Mock()
        with self.assertRaisesRegex(InvalidArgumentValueError, option):
            self._call_create(client=client, **arguments)
        client.begin_create.assert_not_called()

    def test_agent_hosting_builds_expected_payload(self):
        client, result = self._call_create()

        self.assertIs(result, client.begin_create.return_value)
        client.get.assert_not_called()
        request = client.begin_create.call_args.args[2].as_dict()
        self.assertEqual(
            request['properties']['agentHostingConfigurations'],
            [{
                'name': 'default',
                'hostingManagementIdentityResourceId': self.MANAGEMENT_IDENTITY,
                'workloadIdentityResourceId': self.WORKLOAD_IDENTITY,
                'clusterResourceId': self.CLUSTER_ID,
                'storageAccountResourceId': self.STORAGE_ID,
                'hostingType': 'ManagedCluster',
            }],
        )
        self.assertNotIn('networkInjections', request['properties'])
        self.assertEqual(request['identity']['type'], 'SystemAssigned, UserAssigned')
        self.assertEqual(
            request['identity']['userAssignedIdentities'],
            {self.MANAGEMENT_IDENTITY: {}},
        )
        self.assertNotIn(self.WORKLOAD_IDENTITY, request['identity']['userAssignedIdentities'])

    def test_agent_hosting_uses_user_assigned_identity_without_system_identity(self):
        client, _ = self._call_create(kind='Face', assign_identity=False, allow_project_management=False)

        request = client.begin_create.call_args.args[2].as_dict()
        self.assertEqual(request['identity']['type'], 'UserAssigned')
        self.assertEqual(
            request['identity']['userAssignedIdentities'],
            {self.MANAGEMENT_IDENTITY: {}},
        )

    def test_agent_hosting_requires_cluster_and_accepts_optional_dependencies(self):
        for count in range(1, len(self.HOSTING_ARGUMENTS)):
            for provided in combinations(self.HOSTING_ARGUMENTS, count):
                with self.subTest(provided=provided):
                    client = mock.Mock()
                    arguments = {name: self.HOSTING_ARGUMENTS[name] for name in provided}
                    if 'agent_hosting_cluster' in provided:
                        self._call_create(client=client, include_hosting=False, **arguments)
                        client.begin_create.assert_called_once()
                    else:
                        with self.assertRaisesRegex(RequiredArgumentMissingError, '--agent-hosting-cluster'):
                            self._call_create(client=client, include_hosting=False, **arguments)
                        client.begin_create.assert_not_called()

    def test_agent_hosting_minimal_arguments_prepare_dependencies(self):
        client, _ = self._call_create(include_hosting=False, agent_hosting_cluster=self.CLUSTER_ID)
        self.prepare.assert_called_once()
        self.assertIsNone(self.prepare.call_args.kwargs['storage'])
        self.assertEqual(client.begin_create.call_args.args[2].as_dict()['properties']
                         ['agentHostingConfigurations'][0]['storageAccountResourceId'], self.STORAGE_ID)

    def test_agent_hosting_failed_preflight_does_not_submit_account(self):
        from azure.cli.core.azclierror import ValidationError
        self.prepare.side_effect = ValidationError('Preflight failed')
        client = mock.Mock()
        with self.assertRaisesRegex(ValidationError, 'Preflight failed'):
            self._call_create(client=client)
        client.begin_create.assert_not_called()

    def test_agent_hosting_rejects_empty_and_non_string_arguments(self):
        for argument in self.HOSTING_ARGUMENTS:
            invalid_values = ('', '   ', False, 0, 1, [], {})
            for value in invalid_values:
                with self.subTest(argument=argument, value=value):
                    self._assert_invalid_hosting_arguments(
                        {argument: value}, '--' + argument.replace('_', '-'),
                    )

    def test_agent_hosting_rejects_invalid_resource_ids(self):
        for argument in (
            'agent_hosting_cluster',
            'agent_hosting_management_identity',
            'agent_hosting_storage',
            'agent_hosting_workload_identity',
        ):
            for value in ('not-a-resource-id', 'null'):
                with self.subTest(argument=argument, value=value):
                    self._assert_invalid_hosting_arguments(
                        {argument: value}, '--' + argument.replace('_', '-'),
                    )

    def test_agent_hosting_non_byo_create_preserves_existing_payload(self):
        client, _ = self._call_create(include_hosting=False)

        request = client.begin_create.call_args.args[2].as_dict()
        self.assertNotIn('agentHostingConfigurations', request['properties'])
        self.assertNotIn('networkInjections', request['properties'])
        self.assertEqual(request['identity'], {'type': 'SystemAssigned'})

    def test_agent_hosting_account_update_omits_configuration(self):
        client = mock.Mock()

        account_update(
            client,
            self.RESOURCE_GROUP,
            self.ACCOUNT_NAME,
            sku_name='S0',
        )

        request = client.begin_update.call_args.args[2].as_dict()
        self.assertNotIn('agentHostingConfigurations', request['properties'])
        self.assertNotIn('networkInjections', request['properties'])

    @classmethod
    def _deleted_byo_account(cls, identity='default', extra_uami=None):
        payload = {
            'location': 'canadacentral',
            'properties': {
                'agentHostingConfigurations': [{
                    'name': 'default',
                    'hostingType': 'ManagedCluster',
                    'clusterResourceId': cls.CLUSTER_ID,
                    'storageAccountResourceId': cls.STORAGE_ID,
                    'hostingManagementIdentityResourceId': cls.MANAGEMENT_IDENTITY,
                    'workloadIdentityResourceId': cls.WORKLOAD_IDENTITY,
                }],
            },
        }
        if identity == 'default':
            uamis = {cls.MANAGEMENT_IDENTITY: {'principalId': 'p1', 'clientId': 'c1'}}
            if extra_uami:
                uamis[extra_uami] = {'principalId': 'p2', 'clientId': 'c2'}
            identity = {'type': 'SystemAssigned, UserAssigned', 'principalId': 'p0',
                        'tenantId': 't0', 'userAssignedIdentities': uamis}
        if identity is not None:
            payload['identity'] = identity
        return CognitiveServicesAccount(payload)

    def _call_recover(self, deleted_account=None, side_effect=None, location='canadacentral'):
        client = mock.Mock()
        with mock.patch('azure.cli.command_modules.cognitiveservices.custom.cf_deleted_accounts') as cf_deleted:
            cf_deleted.return_value.get.return_value = deleted_account
            cf_deleted.return_value.get.side_effect = side_effect
            result = account_recover(mock.Mock(), client, location, self.RESOURCE_GROUP, self.ACCOUNT_NAME)
        return client, cf_deleted.return_value.get, result

    def test_agent_hosting_recover_replays_original_identities_for_byo_aks(self):
        extra_uami = f'{self.MANAGEMENT_IDENTITY}-cmk'
        for identity_type in ('SystemAssigned, UserAssigned', 'UserAssigned'):
            with self.subTest(identity_type=identity_type):
                deleted = self._deleted_byo_account(extra_uami=extra_uami)
                deleted.identity.type = identity_type
                client, get_deleted, result = self._call_recover(deleted_account=deleted)

                self.assertIs(result, client.begin_create.return_value)
                get_deleted.assert_called_once_with('canadacentral', self.RESOURCE_GROUP, self.ACCOUNT_NAME)
                self.assertEqual(client.begin_create.call_args.args[2].as_dict(), {
                    'location': 'canadacentral',
                    'identity': {
                        'type': identity_type,
                        'userAssignedIdentities': {self.MANAGEMENT_IDENTITY: {}, extra_uami: {}},
                    },
                    'properties': {'restore': True},
                })

    def test_agent_hosting_recover_preserves_minimal_payload_for_other_cases(self):
        forbidden = HttpResponseError('Forbidden')
        forbidden.status_code = 403
        cases = [
            ({'deleted_account': CognitiveServicesAccount({
                'location': 'westus',
                'identity': {'type': 'SystemAssigned, UserAssigned',
                             'userAssignedIdentities': {self.MANAGEMENT_IDENTITY: {'principalId': 'p1'}}},
                'properties': {},
            })}),
            ({'deleted_account': CognitiveServicesAccount({
                'location': 'westus',
                'properties': {'agentHostingConfigurations': [{'name': 'default', 'hostingType': 'FutureType'}]},
            })}),
            ({'side_effect': CoreResourceNotFoundError('Not found')}),
            ({'side_effect': forbidden}),
        ]
        for index, kwargs in enumerate(cases):
            with self.subTest(case=index):
                client, _, _ = self._call_recover(location='westus', **kwargs)
                self.assertEqual(client.begin_create.call_args.args[2].as_dict(),
                                 {'location': 'westus', 'properties': {'restore': True}})

        unavailable = HttpResponseError('Service unavailable')
        unavailable.status_code = 503
        with self.assertRaisesRegex(HttpResponseError, 'Service unavailable'):
            self._call_recover(location='westus', side_effect=unavailable)

    def test_agent_hosting_recover_rejects_byo_aks_missing_identity_metadata(self):
        for identity in (None, {'type': 'UserAssigned', 'userAssignedIdentities': {}}):
            with self.subTest(identity=identity):
                deleted = self._deleted_byo_account(identity=identity)
                with self.assertRaisesRegex(
                    AzureResponseError, 'response is missing user-assigned managed identity metadata'
                ):
                    self._call_recover(deleted_account=deleted)


class CognitiveServicesAgentHostingScenarioTests(ScenarioTest):
    def setUp(self):
        super().setUp()
        patcher = mock.patch('azure.cli.command_modules.cognitiveservices._agent_hosting.prepare_agent_hosting')
        self.prepare = patcher.start()
        self.addCleanup(patcher.stop)
        self.prepare.return_value = {
            'storage': CognitiveServicesAgentHostingUnitTests.STORAGE_ID,
            'management_identity': CognitiveServicesAgentHostingUnitTests.MANAGEMENT_IDENTITY,
            'workload_identity': CognitiveServicesAgentHostingUnitTests.WORKLOAD_IDENTITY,
        }

    def test_cognitiveservices_agent_hosting_flattened_arguments(self):
        with mock.patch(
            'azure.cli.command_modules.cognitiveservices._client_factory.'
            'get_cognitiveservices_management_client'
        ) as get_management_client:
            accounts_client = mock.Mock()
            accounts_client.begin_create.return_value = None
            get_management_client.return_value.accounts = accounts_client

            self.cmd(
                'az cognitiveservices account create '
                '--name myAccount '
                '--resource-group myResourceGroup '
                '--kind AIServices '
                '--sku S0 '
                '--location westus '
                f'--agent-hosting-cluster {CognitiveServicesAgentHostingUnitTests.CLUSTER_ID} '
                f'--agent-hosting-storage {CognitiveServicesAgentHostingUnitTests.STORAGE_ID} '
                '--agent-hosting-management-identity '
                f'{CognitiveServicesAgentHostingUnitTests.MANAGEMENT_IDENTITY} '
                f'--agent-hosting-workload-identity {CognitiveServicesAgentHostingUnitTests.WORKLOAD_IDENTITY}'
            )

            self.assertEqual(
                self.prepare.call_args.kwargs,
                {
                    'kind': 'AIServices',
                    'custom_domain': None,
                    'cluster': CognitiveServicesAgentHostingUnitTests.CLUSTER_ID,
                    'storage': CognitiveServicesAgentHostingUnitTests.STORAGE_ID,
                    'management_identity': CognitiveServicesAgentHostingUnitTests.MANAGEMENT_IDENTITY,
                    'workload_identity': CognitiveServicesAgentHostingUnitTests.WORKLOAD_IDENTITY,
                },
            )
            accounts_client.begin_create.assert_called_once()

    def test_cognitiveservices_agent_hosting_identity_aliases(self):
        with mock.patch(
            'azure.cli.command_modules.cognitiveservices._client_factory.'
            'get_cognitiveservices_management_client'
        ) as get_management_client:
            accounts_client = mock.Mock()
            accounts_client.begin_create.return_value = None
            get_management_client.return_value.accounts = accounts_client

            self.cmd(
                'az cognitiveservices account create '
                '--name myAccount '
                '--resource-group myResourceGroup '
                '--kind AIServices '
                '--sku S0 '
                '--location westus '
                f'--agent-hosting-cluster {CognitiveServicesAgentHostingUnitTests.CLUSTER_ID} '
                f'--agent-hosting-storage {CognitiveServicesAgentHostingUnitTests.STORAGE_ID} '
                f'--agent-hosting-mi {CognitiveServicesAgentHostingUnitTests.MANAGEMENT_IDENTITY} '
                f'--agent-hosting-wi {CognitiveServicesAgentHostingUnitTests.WORKLOAD_IDENTITY}'
            )

            self.assertEqual(
                self.prepare.call_args.kwargs['management_identity'],
                CognitiveServicesAgentHostingUnitTests.MANAGEMENT_IDENTITY,
            )
            self.assertEqual(
                self.prepare.call_args.kwargs['workload_identity'],
                CognitiveServicesAgentHostingUnitTests.WORKLOAD_IDENTITY,
            )
            accounts_client.begin_create.assert_called_once()

    def test_cognitiveservices_agent_hosting_recover_command(self):
        with mock.patch(
            'azure.cli.command_modules.cognitiveservices._client_factory.'
            'get_cognitiveservices_management_client'
        ) as get_management_client:
            accounts_client = mock.Mock()
            accounts_client.begin_create.return_value = None
            get_management_client.return_value.accounts = accounts_client
            get_management_client.return_value.deleted_accounts.get.return_value = (
                CognitiveServicesAgentHostingUnitTests._deleted_byo_account()
            )

            self.cmd('az cognitiveservices account recover -l canadacentral -g myResourceGroup -n myAccount')

            self.assertEqual(accounts_client.begin_create.call_args.args[2].as_dict(), {
                'location': 'canadacentral',
                'identity': {
                    'type': 'SystemAssigned, UserAssigned',
                    'userAssignedIdentities': {CognitiveServicesAgentHostingUnitTests.MANAGEMENT_IDENTITY: {}},
                },
                'properties': {'restore': True},
            })
