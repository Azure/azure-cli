# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
import os

from azure.cli.testsdk import ScenarioTest, ResourceGroupPreparer


TEST_DIR = os.path.abspath(os.path.join(os.path.abspath(__file__), '..'))

class CognitiveServicesConnectionLoadingTests(unittest.TestCase):
    INPUT_DATA_PATH: str = os.path.join(TEST_DIR, 'data')

    def test_load_connections(self):
        from azure.cli.command_modules.cognitiveservices._utils import load_connection_from_source
        for filename in os.listdir(self.INPUT_DATA_PATH):
            if filename.endswith('.yaml') or filename.endswith('.yml') or filename.endswith('.json'):
                conn = load_connection_from_source(os.path.join(self.INPUT_DATA_PATH, filename))
                self.assertIsNotNone(conn)
                self.assertIsNotNone(conn.category)


class CognitiveServicesCostControlConnectionValidationTests(unittest.TestCase):
    BASE = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers'

    def _update(self, connection_id, client, sku_name='S0'):
        from azure.cli.command_modules.cognitiveservices.custom import update
        update(client, 'rg', 'acct', sku_name=sku_name, cost_control_app_insights_connection=connection_id)

    def test_rejects_ids_that_are_not_connections_on_the_account(self):
        from unittest import mock
        from azure.cli.core.azclierror import InvalidArgumentValueError
        invalid_ids = {
            'malformed': 'not-a-resource-id',
            'app insights component': f'{self.BASE}/Microsoft.Insights/components/acct',
            'account itself': f'{self.BASE}/Microsoft.CognitiveServices/accounts/acct',
            'project connection': f'{self.BASE}/Microsoft.CognitiveServices/accounts/acct/projects/p/connections/c',
            'other account': f'{self.BASE}/Microsoft.CognitiveServices/accounts/other/connections/c',
            'other resource group': ('/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/other'
                                     '/providers/Microsoft.CognitiveServices/accounts/acct/connections/c'),
        }
        for case, connection_id in invalid_ids.items():
            client = mock.Mock()
            with self.subTest(case=case):
                # Without --sku, update() would otherwise GET the account first.
                with self.assertRaises(InvalidArgumentValueError):
                    self._update(connection_id, client, sku_name=None)
                self.assertEqual(client.mock_calls, [])

    def test_accepts_connection_on_the_account_ignoring_case(self):
        from unittest import mock
        connection_id = f'{self.BASE}/microsoft.cognitiveservices/ACCOUNTS/ACCT/Connections/c'.replace(
            'resourceGroups/rg', 'resourceGroups/RG')
        client = mock.Mock()
        self._update(connection_id, client)
        client.begin_update.assert_called_once()
        account = client.begin_update.call_args.args[2]
        self.assertEqual(account.properties.cost_control_connections.app_insights_connection_id, connection_id)


class CognitiveServicesAccountConnectionsTests(ScenarioTest):

    INPUT_DATA_PATH: str = os.path.join(TEST_DIR, 'data')

    @ResourceGroupPreparer(location='westus2')
    def test_cognitiveservices_account_update_cost_control_connection(self, resource_group):
        self.kwargs.update({
            'account_name': self.create_random_name('cog', 16),
            'location': 'westus2',
            'template': os.path.join(self.INPUT_DATA_PATH, 'templates', 'cost_control_connection.json'),
        })

        # Use az resource create because az cognitiveservices account create does not
        # expose disableLocalAuth, which some subscription policies require to be true.
        self.cmd(
            'resource create -g {rg} -n {account_name} '
            '--resource-type Microsoft.CognitiveServices/accounts --api-version 2026-11-15-preview '
            '--is-full-object --properties '
            '\'{{"location":"{location}","kind":"AIServices","sku":{{"name":"S0"}},'
            '"identity":{{"type":"SystemAssigned"}},'
            '"properties":{{"customSubDomainName":"{account_name}","allowProjectManagement":true,'
            '"disableLocalAuth":true}}}}\'',
            checks=[self.check('properties.disableLocalAuth', True)],
        )
        deployment = self.cmd(
            'deployment group create -g {rg} --template-file "{template}" --parameters accountName={account_name}'
        ).get_output_in_json()
        self.kwargs['connection_id'] = deployment['properties']['outputs']['connectionId']['value']

        self.cmd('cognitiveservices account update -g {rg} -n {account_name} '
                 '--cost-control-app-insights-connection {connection_id}')
        self.cmd('cognitiveservices account show -g {rg} -n {account_name}', checks=[
            self.check('properties.costControlConnections.appInsightsConnectionId', '{connection_id}',
                       case_sensitive=False),
        ])

        self.cmd('cognitiveservices account update -g {rg} -n {account_name} --cc-app-insights null')
        self.cmd('cognitiveservices account show -g {rg} -n {account_name}', checks=[
            self.check('properties.costControlConnections.appInsightsConnectionId', None),
        ])
    
    @ResourceGroupPreparer()
    def test_account_connections_from_file(self, resource_group):

        sname = self.create_random_name(prefix='cog', length=12)
        connname = self.create_random_name(prefix='conn', length=12)
        
        conn_file = os.path.join(self.INPUT_DATA_PATH, 'cogsvc_connection_container_registry_managed_identity.yaml')
        self.kwargs.update({
            'sname': sname,
            'connname': connname,
            'kind': 'AIServices',
            'sku': 'S0',
            'location': 'eastus',
            'connfile': conn_file
        })

        # test to create cognitive services account
        self.cmd('az cognitiveservices account create -n {sname} -g {rg} --kind {kind} --sku {sku} -l {location} --yes --assign-identity --allow-project-management true',
                 checks=[self.check('name', '{sname}'),
                         self.check('location', '{location}'),
                         self.check('sku.name', '{sku}'),
                         self.check('properties.allowProjectManagement', True)])

        acctconn = self.cmd('az cognitiveservices account connection create -n {sname} -g {rg} --connection-name {connname} --file "{connfile}"',
                           checks=[
                               self.check('properties.authType', 'ManagedIdentity'),
                               self.check('properties.category', "ContainerRegistry"),
                               self.check('name', '{connname}')]).get_output_in_json()

        ret= self.cmd('az cognitiveservices account connection list -n {sname} -g {rg}',
                                checks=[
                                    self.check('length(@)', 1)
                                ])
        self.assertEqual(ret.exit_code, 0)

        ret= self.cmd('az cognitiveservices account connection show -n {sname} -g {rg} --connection-name {connname}')
        self.assertEqual(ret.exit_code, 0)
        # delete the cognitive services account
        ret= self.cmd('az cognitiveservices account connection delete -n {sname} -g {rg} --connection-name {connname}')
        self.assertEqual(ret.exit_code, 0)
        ret = self.cmd('az cognitiveservices account delete -n {sname} -g {rg}')
        self.assertEqual(ret.exit_code, 0)


if __name__ == '__main__':
    unittest.main()
