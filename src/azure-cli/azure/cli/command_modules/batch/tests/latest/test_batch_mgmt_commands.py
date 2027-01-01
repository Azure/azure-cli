# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import configparser
import io
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from azure.mgmt.batch.models import Application, BatchAccount, BatchAccountIdentity, BatchAccountKeys
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.cli.command_modules.batch import _client_factory
from azure.cli.testsdk import (
    ScenarioTest, ResourceGroupPreparer, StorageAccountPreparer)
from azure.cli.testsdk.scenario_tests import AllowLargeResponse
from .batch_preparers import BatchMgmtScenarioMixin, mock_auto_storage_check
from .batch_request_matcher import register_batch_body_matcher

from .recording_processors import BatchAccountKeyReplacer, StorageSASReplacer


class BatchMgmtScenarioTests(ScenarioTest):

    def __init__(self, method_name):
        super().__init__(method_name, recording_processors=[
            BatchAccountKeyReplacer(),
            StorageSASReplacer()
        ])
        register_batch_body_matcher(self.vcr)

    @AllowLargeResponse()
    @ResourceGroupPreparer(location='eastus2')
    @StorageAccountPreparer(location='eastus2', name_prefix='clibatchteststor', kind='StorageV2')
    def test_batch_general_arm_cmd(self, resource_group, storage_account):
        account_name = self.create_random_name(prefix='clibatchtestacct', length=24)
        account_name2 = self.create_random_name(prefix='clibatchtestacct', length=24)
        self.kwargs.update({
            'rg': resource_group,
            'str_n': storage_account,
            'loc': 'eastus2',
            'acc': account_name,
            'acc2': account_name2,
            'ip': resource_group + 'ip',
            'poolname': 'batch_account_cmd_pool'
        })

        # test create storage account with default set
        storage_id = f"/subscriptions/{self.get_subscription_id()}/resourceGroups/{resource_group}/providers/Microsoft.Storage/storageAccounts/{storage_account}"

        # test create account with default set
        self.cmd('batch account create -g {rg} -n {acc} -l {loc}').assert_with_checks([
            self.check('name', '{acc}'),
            self.check('location', '{loc}'),
            self.check('resourceGroup', '{rg}')])

         # test create account with default set
        self.cmd('batch account create -g {rg} -n {acc2} -l {loc} --encryption-key-source Microsoft.Batch').assert_with_checks([
            self.check('name', '{acc2}'),
            self.check('location', '{loc}'),
            self.check('encryption.keySource', 'Microsoft.Batch'),
            self.check('resourceGroup', '{rg}')])

        if self.is_live or self.in_recording:
            time.sleep(100)

        self.cmd('batch account set -g {rg} -n {acc} --storage-account {str_n}').assert_with_checks([
            self.check('name', '{acc}'),
            self.check('location', '{loc}'),
            self.check('resourceGroup', '{rg}')])

        self.cmd('batch account show -g {rg} -n {acc}').assert_with_checks([
            self.check('name', '{acc}'),
            self.check('location', '{loc}'),
            self.check('resourceGroup', '{rg}'),
            self.check('autoStorage.storageAccountId', storage_id)])

        self.cmd('batch account autostorage-keys sync -g {rg} -n {acc}')

        keys = self.cmd('batch account keys list -g {rg} -n {acc}').assert_with_checks([
            self.check('primary != null', True),
            self.check('secondary != null', True)])

        keys2 = self.cmd('batch account keys renew -g {rg} -n {acc} --key-name primary').assert_with_checks([
            self.check('primary != null', True),
            self.check('secondary', keys.get_output_in_json()['secondary'])])

        self.assertNotEqual(keys.get_output_in_json()['primary'], keys2.get_output_in_json()['primary'])

        self.cmd('batch account outbound-endpoints -g {rg} -n {acc}').assert_with_checks([
            self.check('length(@)', 4),
            self.check('[0].category', 'Azure Batch'),
            self.check('[1].category', 'Azure Storage'),
            self.check('[2].category', 'Microsoft Package Repository'),
            self.check('[3].category', 'Azure Key Vault'),
            self.check('length([0].endpoints)', 2),
            self.check('ends_with([0].endpoints[0].domainName, `batch.azure.com`)', True)
        ])

        # test batch account delete
        self.cmd('batch account delete -g {rg} -n {acc} --yes')
        self.cmd('batch account delete -g {rg} -n {acc2} --yes')
        self.cmd('batch account show -g {rg} -n {acc}', expect_failure=True)
        self.cmd('batch account show -g {rg} -n {acc2}', expect_failure=True)

        self.cmd('batch location quotas show -l {loc}').assert_with_checks(
            [self.greater_than('accountQuota', 0)])

        self.cmd('batch location list-skus -l {loc}').assert_with_checks([
            self.check('length(@) >= `20`', True),  # Ensure at least 20 entries
            self.check('[?name==`Standard_D2s_v3`] | [0].familyName', 'standardDSv3Family'),
            self.check('[?name==`Standard_D2s_v3`] | [0].capabilities[?name==`vCPUs`] | [0].value', 2)
        ])


class BatchMgmtApplicationScenarioTests(BatchMgmtScenarioMixin, ScenarioTest):

    def __init__(self, method_name):
        super().__init__(method_name, recording_processors=[
            StorageSASReplacer()
        ])
        register_batch_body_matcher(self.vcr)

    def _application_summaries(self, timeout_seconds=300):
        """The data plane's application summaries, once they list the application's package version"""
        start_time = time.time()
        while True:
            summaries = self.batch_cmd('batch application summary list').get_output_in_json()
            if any(summary['id'] == self.kwargs['app'] and self.kwargs['app_p'] in (summary.get('versions') or [])
                   for summary in summaries):
                return summaries
            if time.time() - start_time > timeout_seconds:
                raise TimeoutError('Timed out waiting for the application summaries to list the package version')
            if self.is_live or self.in_recording:
                time.sleep(10)

    def _download_package(self):
        """Download the newest blob of the application's packages from the account's storage account. The service
        doesn't return a package's storageUrl any more once it's active."""
        self.kwargs['container'] = self.cmd(
            'storage container list --account-name {str_n} --account-key "{str_k}" '
            '--query "[?starts_with(name, \'app-{app}-\')].name | [0]" -o tsv').output.strip()
        self.kwargs['blob'] = self.cmd(
            'storage blob list --account-name {str_n} --account-key "{str_k}" -c {container} '
            '--query "sort_by(@, &properties.lastModified)[-1].name" -o tsv').output.strip()
        _, self.kwargs['download_file_name'] = tempfile.mkstemp()
        self.cmd('storage blob download --account-name {str_n} --account-key "{str_k}" -c {container} -n {blob} '
                 '--file "{download_file_name}"')
        with open(self.kwargs['download_file_name'], 'r') as f:
            return f.read()


    @ResourceGroupPreparer(location='eastus2')
    @StorageAccountPreparer(location='eastus2', name_prefix='clibatchteststor', kind='StorageV2')
    def test_batch_privateendpoint_cmd(self, resource_group, storage_account):
        account_name = self.create_random_name(prefix='clibatchtestacct', length=24)
        vnet_name = self.create_random_name(prefix='clibatchtestvn', length=24)
        pe_name = self.create_random_name(prefix='clibatchtestpe', length=24)

        _, package_file_name = tempfile.mkstemp()


        self.kwargs.update({
            'rg': resource_group,
            'str_n': storage_account,
            'loc': 'eastus2',
            'acc': account_name,
            'app': 'testapp',
            'app_p': '1.0',
            'app_f': package_file_name,
            'vnetname': vnet_name,
            'pename': pe_name
        })

        # test create account with default set
        batchaccount = self.cmd('batch account create -g {rg} -n {acc} -l {loc} --storage-account {str_n} --public-network-access Disabled').assert_with_checks([
            self.check('name', '{acc}'),
            self.check('location', '{loc}'),
            self.check('resourceGroup', '{rg}')]).get_output_in_json()

        self.kwargs['accountId'] = batchaccount['id']

        # create private endpoint
        self.cmd('network vnet create --resource-group {rg} --name {vnetname} -l {loc}')
        self.cmd('network vnet subnet create --resource-group {rg} --name default --vnet-name {vnetname} --address-prefixes 10.0.0.0/24')
        self.cmd('network vnet subnet update --name default --resource-group {rg} --vnet-name {vnetname} --disable-private-endpoint-network-policies true')
        self.cmd('network private-endpoint create -g {rg} -n {pename} --vnet-name {vnetname} --subnet default --private-connection-resource-id {accountId} --group-id batchAccount --connection-name {pename} -l {loc}')

        self.cmd('batch private-link-resource list --account-name {acc} --resource-group {rg}').assert_with_checks([
             self.check('length(@)', 2),
            self.check('[0].name', 'batchAccount')])

        self.cmd('batch private-link-resource show --account-name {acc} --resource-group {rg} --name batchAccount').assert_with_checks([
             self.check('name', 'batchAccount')])

        endpoints = self.cmd('batch private-endpoint-connection list --account-name {acc} --resource-group {rg}').get_output_in_json()
        self.kwargs['endpointId'] = endpoints[0]['name']
        self.cmd('batch private-endpoint-connection show --account-name {acc} --resource-group {rg} --name {endpointId}').assert_with_checks([
             self.check('name', '{endpointId}')])


    @ResourceGroupPreparer(location='eastus2')
    @StorageAccountPreparer(location='eastus2', name_prefix='clibatchteststor', kind='StorageV2')
    def test_batch_network_profile_cmd(self, resource_group, storage_account):
        account_name = self.create_random_name(prefix='clibatchtestacct', length=24)
        vnet_name = self.create_random_name(prefix='clibatchtestvn', length=24)
        pe_name = self.create_random_name(prefix='clibatchtestpe', length=24)

        _, package_file_name = tempfile.mkstemp()


        self.kwargs.update({
            'rg': resource_group,
            'str_n': storage_account,
            'loc': 'eastus2',
            'acc': account_name,
            'app': 'testapp',
            'app_p': '1.0',
            'app_f': package_file_name,
            'vnetname': vnet_name,
            'pename': pe_name
        })

        # test create account with default set
        batchaccount = self.cmd('batch account create -g {rg} -n {acc} -l {loc} --storage-account {str_n} --public-network-access Enabled').assert_with_checks([
            self.check('name', '{acc}'),
            self.check('location', '{loc}'),
            self.check('resourceGroup', '{rg}')]).get_output_in_json()

        self.kwargs['accountId'] = batchaccount['id']

        # create private endpoint
        output = self.cmd('batch account network-profile network-rule add -n {acc} -g {rg} --profile BatchAccount --ip-address 1.2.3.6').assert_with_checks([
            self.check('accountAccess.defaultAction', 'Allow'),
            self.check('accountAccess.ipRules[0].value', '1.2.3.6')]).get_output_in_json()

        # A rule in the other profile, to check below that changes to the BatchAccount profile leave it as it is
        self.cmd('batch account network-profile network-rule add -n {acc} -g {rg} --profile NodeManagement '
                 '--ip-address 1.2.3.7').assert_with_checks([
                     self.check('nodeManagementAccess.defaultAction', 'Allow'),
                     self.check('length(nodeManagementAccess.ipRules)', 1),
                     self.check('nodeManagementAccess.ipRules[0].value', '1.2.3.7'),
                     self.check('length(accountAccess.ipRules)', 1)])

        def unrelated_settings(account):
            """Account settings that the network commands must leave as they are"""
            return {'storageAccountId': account['autoStorage']['storageAccountId'],
                    'storageAuthenticationMode': account['autoStorage']['authenticationMode'],
                    'poolAllocationMode': account['poolAllocationMode'],
                    'encryption': account.get('encryption'),
                    'allowedAuthenticationModes': account.get('allowedAuthenticationModes')}

        profile = self.cmd('batch account network-profile show -n {acc} -g {rg}').assert_with_checks([
            self.check('accountAccess.defaultAction', 'Allow'),
            self.check('length(accountAccess.ipRules)', 1),
            self.check('accountAccess.ipRules[0].action', 'Allow'),
            self.check('accountAccess.ipRules[0].value', '1.2.3.6'),
            self.check('nodeManagementAccess.ipRules[0].value', '1.2.3.7')]).get_output_in_json()
        node_management_access = profile['nodeManagementAccess']

        # set changes the default action of one profile only, and keeps its rules
        account = self.cmd('batch account network-profile set -n {acc} -g {rg} --profile BatchAccount '
                           '--default-action Deny').assert_with_checks([
                               self.check('networkProfile.accountAccess.defaultAction', 'Deny'),
                               self.check('length(networkProfile.accountAccess.ipRules)', 1),
                               self.check('networkProfile.accountAccess.ipRules[0].value', '1.2.3.6'),
                               self.check('publicNetworkAccess', 'Enabled')]).get_output_in_json()
        self.assertEqual(account['networkProfile']['nodeManagementAccess'], node_management_access)
        self.assertEqual(unrelated_settings(account), unrelated_settings(batchaccount))

        self.cmd('batch account network-profile network-rule list -n {acc} -g {rg}').assert_with_checks([
            self.check('accountAccess.defaultAction', 'Deny'),
            self.check('length(accountAccess.ipRules)', 1),
            self.check('accountAccess.ipRules[0].value', '1.2.3.6')])

        # delete removes the rule and keeps the default action
        profile = self.cmd('batch account network-profile network-rule delete -n {acc} -g {rg} --profile BatchAccount '
                           '--ip-address 1.2.3.6 --yes').assert_with_checks([
                               self.check('accountAccess.defaultAction', 'Deny'),
                               self.check('length(accountAccess.ipRules || `[]`)', 0)]).get_output_in_json()
        self.assertEqual(profile['nodeManagementAccess'], node_management_access)

        # The network commands turn public network access on (they only take effect with it), so test turning it
        # off and on last. Neither change touches the network profile or the other settings.
        for access in ('Disabled', 'Enabled'):
            self.kwargs['access'] = access
            self.cmd('batch account set -n {acc} -g {rg} --public-network-access {access}')
            account = self.cmd('batch account show -n {acc} -g {rg}').assert_with_checks([
                self.check('publicNetworkAccess', access),
                self.check('networkProfile.accountAccess.defaultAction', 'Deny'),
                self.check('length(networkProfile.accountAccess.ipRules || `[]`)', 0)]).get_output_in_json()
            self.assertEqual(account['networkProfile']['nodeManagementAccess'], node_management_access)
            self.assertEqual(unrelated_settings(account), unrelated_settings(batchaccount))


    @ResourceGroupPreparer(location='eastus2')
    @StorageAccountPreparer(location='eastus2', name_prefix='clibatchteststor', kind='StorageV2')
    def test_batch_managed_identity_cmd(self, resource_group, storage_account):
        account_name = self.create_random_name(prefix='clibatchtestacct', length=24)
        vnet_name = self.create_random_name(prefix='clibatchtestvn', length=24)
        pe_name = self.create_random_name(prefix='clibatchtestpe', length=24)

        _, package_file_name = tempfile.mkstemp()


        self.kwargs.update({
            'rg': resource_group,
            'str_n': storage_account,
            'loc': 'eastus2',
            'acc': account_name,
            'app': 'testapp',
            'app_p': '1.0',
            'app_f': package_file_name,
            'vnetname': vnet_name,
            'pename': pe_name,
            'identity1': 'identity1',
            'identity2': 'identity2',
        })

        identity1_json = self. cmd('identity create -g {rg} -n {identity1}'). get_output_in_json()
        identity2_json = self. cmd('identity create -g {rg} -n {identity2}'). get_output_in_json()
        identity1_id = identity1_json['id']
        identity2_id = identity2_json['id']
        identity1_principalId = identity1_json['principalId']
        identity2_principalId = identity2_json['principalId']
        self. kwargs. update({
            'identity1_id': identity1_id,
            'identity1_principalId': identity1_principalId,
            'identity2_id': identity2_id,
            'identity2_principalId': identity2_principalId
        })

        # test create account with managed identity
        batchaccount = self.cmd('batch account create -g {rg} -n {acc} -l {loc} --storage-account {str_n} --mi-user-assigned {identity1_id}').assert_with_checks([
            self.check('name', '{acc}'),
            self.check('location', '{loc}'),
            self.check('resourceGroup', '{rg}'),
            self.check('identity.type', 'UserAssigned'),
            self. check('length(identity.userAssignedIdentities)', 1)]).get_output_in_json()

        # display the managed identity
        self. cmd('batch account identity show -g {rg} -n {acc}', checks=[
        self.check('type', 'UserAssigned')])

        # delete specific managed identity
        self. cmd('batch account identity remove -g {rg} -n {acc} --user-assigned {identity1_id} --yes', checks=[
        self. check('type', 'None'),
        self. check('userAssignedIdentities', 'None')])

        # create a managed identity to an existing accountS
        self. cmd('batch account identity assign -g {rg} -n {acc} --user-assigned {identity2_id}', checks=[
        self. check('type', 'UserAssigned'),
        self. check('length(userAssignedIdentities)', 1)])

        # delete all the managed identity
        self. cmd('batch account identity remove -g {rg} -n {acc} --user-assigned --yes', checks=[
        self. check('type', 'None'),
        self. check('userAssignedIdentities', 'None')])

        # create a managed identity to an existing accountS
        self. cmd('batch account identity assign -g {rg} -n {acc} --user-assigned {identity2_id}', checks=[
        self. check('type', 'UserAssigned'),
        self. check('length(userAssignedIdentities)', 1)])


    @ResourceGroupPreparer(location='eastus2')
    @StorageAccountPreparer(location='eastus2', name_prefix='clibatchteststor', kind='StorageV2')
    def test_batch_application_cmd(self, resource_group, storage_account, storage_account_info):
        account_name = self.create_random_name(prefix='clibatchtestacct', length=24)

        _, package_file_name = tempfile.mkstemp()

        self.kwargs.update({
            'rg': resource_group,
            'str_n': storage_account,
            'str_k': storage_account_info[1],
            'loc': 'eastus2',
            'acc': account_name,
            'app': 'testapp',
            'app_p': '1.0',
            'app_f': package_file_name
        })

        # test create account with default set
        self.cmd('batch account create -g {rg} -n {acc} -l {loc} --storage-account {str_n}').assert_with_checks([
            self.check('name', '{acc}'),
            self.check('location', '{loc}'),
            self.check('resourceGroup', '{rg}')])

        with open(package_file_name, 'w') as f:
            f.write('storage blob test sample file')

        # test create application with default set
        self.cmd('batch application create -g {rg} -n {acc} --application-name {app} ').assert_with_checks(
            [self.check('name', '{app}')])

        self.cmd('batch application list -g {rg} -n {acc}').assert_with_checks([
            self.check('length(@)', 1),
            self.check('[0].name', '{app}')])

        self.cmd('batch application package create -g {rg} -n {acc} --application-name {app}'
                 ' --version {app_p} --package-file "{app_f}"').assert_with_checks([
                     self.check('name', '{app_p}'),
                     self.check('state', 'Active')])

        # verify blob content
        self.assertEqual(self._download_package(), 'storage blob test sample file')

        # test overwriting blob content
        _, package_file_name_2 = tempfile.mkstemp()
        with open(package_file_name_2, 'w') as f:
            f.write('storage blob test overwrite file')
        self.kwargs.update({"package_file_name_2": package_file_name_2})

        self.cmd('batch application package create -g {rg} -n {acc} --application-name {app}'
                 ' --version {app_p} --package-file "{package_file_name_2}"').assert_with_checks([
            self.check('name', '{app_p}'),
            self.check('state', 'Active')])

        # verify blob content
        self.assertEqual(self._download_package(), 'storage blob test overwrite file')

        self.cmd('batch application package activate -g {rg} -n {acc} --application-name {app}'
                 ' --version {app_p} --format zip')

        self.cmd('batch application package show -g {rg} -n {acc} '
                 '--application-name {app} --version {app_p}').assert_with_checks([
                     self.check('name', '{app_p}'),
                     self.check('format', 'zip'),
                     self.check('state', 'Active')])

        self.cmd('batch application set -g {rg} -n {acc} --application-name {app} '
                 '--default-version {app_p}')

        self.cmd('batch application show -g {rg} -n {acc} --application-name {app}').assert_with_checks([
            self.check('name', '{app}'),
            self.check('defaultVersion', '{app_p}')])

        self.cmd('batch application package list -g {rg} -n {acc} --application-name {app}').assert_with_checks([
            self.check('length(@)', 1),
            self.check('[0].name', '{app_p}'),
            self.check('[0].state', 'Active'),
            self.check('[0].format', 'zip')])
        # az reads every page, so --maxresults shows only in the request's query, which playback matches
        self.cmd('batch application package list -g {rg} -n {acc} --application-name {app} --maxresults 1')

        # The data plane lists the application with its version. The commands sign in with Microsoft Entra ID, so
        # no account key goes into the recording (this class doesn't replace keys).
        self.set_account_info(account_name, resource_group)
        summaries = self._application_summaries()
        self.assertEqual([(summary['id'], summary['versions']) for summary in summaries],
                         [(self.kwargs['app'], [self.kwargs['app_p']])])
        self.batch_cmd('batch application summary show --application-id {app}').assert_with_checks([
            self.check('id', '{app}'),
            self.check('versions', [self.kwargs['app_p']])])

        # test batch applcation delete
        self.cmd('batch application package delete -g {rg} -n {acc} --application-name {app} '
                 '--version {app_p} --yes')
        self.cmd('batch application delete -g {rg} -n {acc} --application-name {app} --yes')
        self.cmd('batch application list -g {rg} -n {acc}').assert_with_checks(self.is_empty())


class BatchMgmtByosScenarioTests(BatchMgmtScenarioMixin,ScenarioTest):

    def __init__(self, method_name):
        super().__init__(method_name)
        register_batch_body_matcher(self.vcr)

    # Note for this test to run you subscrition needs to give access to batch https://learn.microsoft.com/azure/batch/batch-account-create-portal#allow-batch-to-access-the-subscription
    @ResourceGroupPreparer(location='eastus2')
    def test_batch_byos_account_cmd(self, resource_group):
        account_name = self.create_random_name(prefix='clibatchtestacct', length=24)
        kv_name = self.create_random_name('clibatchtestkv', 24)

        self.kwargs.update({
            'rg': resource_group,
            'byos_n': account_name,
            'byos_l': 'eastus2',
            'kv': kv_name,
            'obj_id': 'f520d84c-3fd3-4cc8-88d4-2ed25b00d27a',  # object id for Microsoft Azure Batch
            'perm_s': "get list set delete recover",
        })

        # test create keyvault for use with BYOS account
        self.cmd(
            'keyvault create -g {rg} -n {kv} -l {byos_l} --enabled-for-deployment true --enabled-for'
            '-disk-encryption true --enabled-for-template-deployment true --enable-rbac-authorization false').assert_with_checks(
            [
                self.check('name', '{kv}'),
                self.check('location', '{byos_l}'),
                self.check('resourceGroup', '{rg}'),
                self.check('length(properties.accessPolicies)', 1),
                self.check('properties.sku.name', 'standard')])
        self.cmd('keyvault set-policy -g {rg} -n {kv} --object-id {obj_id} '
                 '--secret-permissions {perm_s}')

        # test create account with BYOS
        self.cmd(
            'batch account create -g {rg} -n {byos_n} -l {byos_l} --keyvault {kv}').assert_with_checks(
            [
                self.check('name', '{byos_n}'),
                self.check('location', '{byos_l}'),
                self.check('resourceGroup', '{rg}')])

        self.set_account_info(account_name, resource_group)    

        self.batch_cmd('batch pool create --id xplatCreatedPool --vm-size "standard_d2s_v3" '
                        '--image "canonical:0001-com-ubuntu-server-focal:20_04-lts" '
                        '--node-agent-sku-id "batch.node.ubuntu 20.04" ')

        # test batch account delete
        self.cmd('batch account delete -g {rg} -n {byos_n} --yes')
        #self.cmd('batch account list -g {rg}').assert_with_checks(self.is_empty())

class TestBatchAccountPublicNetworkAccess(unittest.TestCase):
    """Run the commands that update a Batch account with its management client mocked, and check whether the
    update they send sets public network access."""

    USER_IDENTITY = ('/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/'
                     'Microsoft.ManagedIdentity/userAssignedIdentities/identity1')

    def setUp(self):
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        self.client = mock.Mock()
        self.client.get.side_effect = self._account
        self.client.update.side_effect = self._account
        factory_patch = mock.patch.object(_client_factory, 'mgmt_batch_account_client_factory',
                                          return_value=self.client)
        factory_patch.start()
        self.addCleanup(factory_patch.stop)

    @staticmethod
    def _account(*_, **__):
        """An account with public network access disabled, new for each request"""
        return BatchAccount(location='eastus', public_network_access='Disabled',
                            identity=BatchAccountIdentity(type='SystemAssigned'))

    def _update_sent(self, command):
        """Run the command and return the body of the account update it sends."""
        self.client.update.reset_mock()
        self.assertEqual(self.cli.invoke(command.split(), out_file=io.StringIO()), 0)
        self.client.update.assert_called_once()
        return self.client.update.call_args.kwargs['parameters'].as_dict()

    def test_batch_account_identity_keeps_public_network_access(self):
        for command in ['batch account identity assign -g rg -n acc --system-assigned',
                        f'batch account identity assign -g rg -n acc --user-assigned {self.USER_IDENTITY}',
                        'batch account identity remove -g rg -n acc --system-assigned --yes']:
            with self.subTest(command=command):
                body = self._update_sent(command)
                self.assertIn('identity', body)
                self.assertNotIn('publicNetworkAccess', body.get('properties', {}))

    def test_batch_account_network_profile_enables_public_network_access(self):
        # The network profile only takes effect when public network access is enabled
        for command in ['batch account network-profile set -g rg -n acc --profile BatchAccount --default-action Deny',
                        'batch account network-profile network-rule add -g rg -n acc --profile BatchAccount '
                        '--ip-address 1.2.3.4',
                        'batch account network-profile network-rule delete -g rg -n acc --profile BatchAccount '
                        '--ip-address 1.2.3.4 --yes']:
            with self.subTest(command=command):
                body = self._update_sent(command)
                self.assertIn('networkProfile', body['properties'])
                self.assertEqual(body['properties']['publicNetworkAccess'], 'Enabled')


class TestBatchAccountRequestBodies(unittest.TestCase):
    """Run `batch account create` and `batch account set` with their management client mocked, and check the bodies
    they send when no account property is given. They match what the CLI sent with azure-mgmt-batch 17.3.0, which
    left out an empty 'properties' object."""

    def setUp(self):
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        self.client = mock.Mock()
        self.client.update.return_value = BatchAccount(location='eastus')
        factory_patch = mock.patch.object(_client_factory, 'mgmt_batch_account_client_factory',
                                          return_value=self.client)
        factory_patch.start()
        self.addCleanup(factory_patch.stop)

    def _sent(self, command, operation):
        """Run the command and return the body it sends with the given client operation."""
        self.assertEqual(self.cli.invoke(command.split(), out_file=io.StringIO()), 0)
        getattr(self.client, operation).assert_called_once()
        return getattr(self.client, operation).call_args.kwargs['parameters'].as_dict()

    def test_batch_account_identity_remove_user_assigned(self):
        first, second = ('/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/'
                         f'Microsoft.ManagedIdentity/userAssignedIdentities/identity{number}' for number in (1, 2))
        user = {'type': 'UserAssigned', 'userAssignedIdentities': {first: {}}}
        system, none = {'type': 'SystemAssigned'}, {'type': 'None'}
        warning = (f"No user-assigned identity was removed. The account has only '{first}'. If you want to remove "
                   "this one, give only this ID, with the same upper and lower case.")
        logger = 'cli.azure.cli.command_modules.batch.custom'
        # The account's identity, the options, the identity in the update, and the account's identity after it
        for before, options, sent, after, warned in [
                (user, f'--user-assigned {second}', user, user, True),
                (user, f'--user-assigned {first.lower()}', user, user, True),
                (user, f'--user-assigned {second} {first}', user, user, True),
                (user, f'--user-assigned {first}', none, none, False),
                (user, f'--user-assigned {first} {second}', none, none, False),
                (user, '--user-assigned', none, none, False),
                (user, '--system-assigned', user, user, False),
                (system, f'--user-assigned {first}', system, system, False),
                # Azure's answer isn't up to date yet, or someone else removed the identity
                (user, f'--user-assigned {first}', none, user, False),
                (user, f'--user-assigned {second}', user, none, False)]:
            with self.subTest(before=before['type'], options=options, after=after['type']):
                self.client.update.reset_mock()
                self.client.get.side_effect = [
                    BatchAccount({'location': 'eastus', 'identity': identity}) for identity in (before, after)]
                with self.assertLogs(logger, 'WARNING') if warned else self.assertNoLogs(logger, 'WARNING') as logs:
                    self.assertEqual(self._sent(f'batch account identity remove -g rg -n acc --yes {options}',
                                                'update'), {'identity': sent})

                if warned:
                    self.assertEqual([record.getMessage() for record in logs.records], [warning])

    def test_batch_account_create_without_account_properties(self):
        self.assertEqual(self._sent('batch account create -g rg -n acc -l eastus --no-wait', 'begin_create'),
                         {'location': 'eastus'})

    def test_batch_account_create_with_identity_and_tags(self):
        # The identity and tags aren't account properties
        self.assertEqual(self._sent('batch account create -g rg -n acc -l eastus --mi-system-assigned true --tags a=b '
                                    '--no-wait', 'begin_create'),
                         {'location': 'eastus', 'identity': {'type': 'SystemAssigned'}, 'tags': {'a': 'b'}})

    def test_batch_account_set_tags(self):
        self.assertEqual(self._sent('batch account set -g rg -n acc --tags x=y', 'update'), {'tags': {'x': 'y'}})

    def test_batch_account_set_storage_account_with_managed_identity(self):
        storage_id = ('/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/'
                      'Microsoft.Storage/storageAccounts/storage1')
        storage = {'properties': {'autoStorage': {'storageAccountId': storage_id, 'authenticationMode': 'StorageKeys'}}}
        warning = ("'--storage-account' makes auto-storage use storage account keys, not the Batch account's managed "
                   "identity. To use the managed identity, open the Batch account in the Azure portal, and under "
                   "'Storage account', set 'Authentication mode' and, if your nodes use auto-storage, 'Node identity "
                   "reference'.")
        logger = 'cli.azure.cli.command_modules.batch.custom'
        for identity, options, body, warned in [
                ('SystemAssigned', f'--storage-account {storage_id}', storage, True),
                ('UserAssigned', f'--storage-account {storage_id}', storage, True),
                ('None', f'--storage-account {storage_id}', storage, False),
                (None, f'--storage-account {storage_id}', storage, False),
                ('SystemAssigned', '--tags x=y', {'tags': {'x': 'y'}}, False)]:
            with self.subTest(identity=identity, options=options):
                self.client.update.reset_mock()
                self.client.update.return_value = BatchAccount(
                    location='eastus', identity=BatchAccountIdentity(type=identity) if identity else None)
                with self.assertLogs(logger, 'WARNING') if warned else self.assertNoLogs(logger, 'WARNING') as logs:
                    self.assertEqual(self._sent(f'batch account set -g rg -n acc {options}', 'update'), body)

                if warned:
                    self.assertEqual([record.getMessage() for record in logs.records], [warning])


class TestBatchApplicationRequestBodies(unittest.TestCase):
    """Run `batch application set` with its management client mocked, and check the bodies it sends. They match what
    the CLI sent with azure-mgmt-batch 17.3.0: no empty 'properties' object, and --allow-updates as a boolean."""

    def setUp(self):
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        self.client = mock.Mock()
        self.client.update.return_value = Application()
        factory_patch = mock.patch.object(_client_factory, 'mgmt_application_client_factory',
                                          return_value=self.client)
        factory_patch.start()
        self.addCleanup(factory_patch.stop)
        # The commands' validator reads the account to check that it has auto-storage
        mock_auto_storage_check(self)

    def _sent(self, options):
        """Run `batch application set` with the given options and return the body it sends."""
        command = 'batch application set -g rg -n acc --application-name app' + options
        self.assertEqual(self.cli.invoke(command.split(), out_file=io.StringIO()), 0)
        self.client.update.assert_called_once()
        return self.client.update.call_args.kwargs['parameters'].as_dict()

    def test_batch_application_set_without_options(self):
        self.assertEqual(self._sent(''), {})

    def test_batch_application_set_allow_updates(self):
        self.assertEqual(self._sent(' --allow-updates true'), {'properties': {'allowUpdates': True}})

    def test_batch_application_set_default_version_and_display_name(self):
        self.assertEqual(self._sent(' --default-version 1.0 --display-name app1'),
                         {'properties': {'defaultVersion': '1.0', 'displayName': 'app1'}})


class TestBatchAccountLogin(unittest.TestCase):
    """Run `batch account login` with its management client mocked, and check the account settings it saves in the
    CLI config for the data-plane commands, and what --show prints, for both ways of signing in."""

    ENDPOINT = 'https://acc.eastus.batch.azure.com/'

    def setUp(self):
        # No Batch settings from AZURE_BATCH_* environment variables: they take precedence over the CLI config
        environ = {name: value for name, value in os.environ.items() if not name.startswith('AZURE_BATCH_')}
        environ_patch = mock.patch.dict(os.environ, environ, clear=True)
        environ_patch.start()
        self.addCleanup(environ_patch.stop)
        self.cli = DummyCli(random_config_dir=True)
        self.addCleanup(self.cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, self.cli.config.config_dir)
        self.client = mock.Mock()
        self.client.get.return_value = BatchAccount({
            'name': 'acc', 'location': 'eastus', 'properties': {'accountEndpoint': 'acc.eastus.batch.azure.com'}})
        self.client.get_keys.return_value = BatchAccountKeys({
            'accountName': 'acc', 'primary': 'fakePrimaryKey==', 'secondary': 'fakeSecondaryKey=='})
        factory_patch = mock.patch.object(_client_factory, 'mgmt_batch_account_client_factory',
                                          return_value=self.client)
        factory_patch.start()
        self.addCleanup(factory_patch.stop)

    def _login(self, options):
        """Run `batch account login` with the given options; return what it prints, as JSON (None if nothing)."""
        output = io.StringIO()
        self.assertEqual(self.cli.invoke(f'batch account login -g rg -n acc {options} -o json'.split(),
                                         out_file=output), 0)
        self.client.get.assert_called_with(resource_group_name='rg', account_name='acc')
        return json.loads(output.getvalue()) if output.getvalue().strip() else None

    def _saved(self):
        """The Batch settings in the CLI config file, as the next az command reads them"""
        config = configparser.ConfigParser()
        config.read(self.cli.config.config_path)
        return dict(config['batch']) if config.has_section('batch') else {}

    def test_batch_account_login_shared_key(self):
        shared_key_settings = {'account': 'acc', 'endpoint': self.ENDPOINT, 'auth_mode': 'shared_key',
                               'access_key': 'fakePrimaryKey=='}
        # From an empty config
        self.assertEqual(self._login('--shared-key-auth --show'), {
            'account': 'acc', 'endpoint': self.ENDPOINT, 'primaryKey': 'fakePrimaryKey==',
            'secondaryKey': 'fakeSecondaryKey=='})
        self.client.get_keys.assert_called_once_with(resource_group_name='rg', account_name='acc')
        self.assertEqual(self._saved(), shared_key_settings)

        # From a Microsoft Entra ID login, without --show
        self._login('')
        self.assertEqual(self._saved()['auth_mode'], 'aad')
        self.assertIsNone(self._login('--shared-key-auth'))
        self.assertEqual(self._saved(), shared_key_settings)

    def test_batch_account_login_entra_id(self):
        entra_id_settings = {'account': 'acc', 'endpoint': self.ENDPOINT, 'auth_mode': 'aad'}
        token = (('Bearer', 'fakeAccessToken', {'expiresOn': '2026-12-01 00:00:00.000000'}), 'fakeSubscription',
                 'fakeTenant')
        resource = self.cli.cloud.endpoints.batch_resource_id

        # From a shared-key login: the saved key is removed
        self._login('--shared-key-auth')
        self.assertEqual(self._saved()['access_key'], 'fakePrimaryKey==')
        self.client.get_keys.reset_mock()
        with mock.patch('azure.cli.command_modules.batch.custom.Profile') as profile:
            profile.return_value.get_raw_token.return_value = token
            shown = self._login('--show')
        profile.return_value.get_raw_token.assert_called_once_with(resource=resource)
        self.assertEqual(shown, {
            'account': 'acc', 'endpoint': self.ENDPOINT, 'tokenType': 'Bearer', 'accessToken': 'fakeAccessToken',
            'expiresOn': '2026-12-01 00:00:00.000000', 'subscription': 'fakeSubscription', 'tenant': 'fakeTenant',
            'resource': resource})
        self.assertEqual(self._saved(), entra_id_settings)

        # Again from a shared-key login, without --show: nothing printed and no token asked for
        self._login('--shared-key-auth')
        self.client.get_keys.reset_mock()
        with mock.patch('azure.cli.command_modules.batch.custom.Profile') as profile:
            self.assertIsNone(self._login(''))
        profile.assert_not_called()
        self.client.get_keys.assert_not_called()
        self.assertEqual(self._saved(), entra_id_settings)
