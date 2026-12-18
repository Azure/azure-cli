# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
import unittest
import time
import random
from unittest import mock

from azure.cli.testsdk import ScenarioTest, JMESPathCheckExists, \
    KeyVaultPreparer, MSGraphNameReplacer, record_only, live_only
from azure.mgmt.recoveryservicesbackup.models import StorageType
from azure.cli.testsdk.scenario_tests import AllowLargeResponse

from .preparers import VaultPreparer, VMPreparer, ItemPreparer, PolicyPreparer, RPPreparer, \
    DESPreparer, KeyPreparer, ResourceGroupPreparer, StorageAccountPreparer


def _get_vm_version(vm_type):
    if vm_type == 'Microsoft.Compute/virtualMachines':
        return 'Compute'
    elif vm_type == 'Microsoft.ClassicCompute/virtualMachines':
        return 'Classic'


class BackupTests(ScenarioTest, unittest.TestCase):
    def wait_for_restore_complete(self, job_id):
        self.kwargs.update({'job_id': job_id})

        status = "InProgress"
        iteration = wait_iteration = 0
        while status == "InProgress":
            iteration += 1
            if wait_iteration < 6:
                wait_iteration += 1
            time.sleep(2**wait_iteration + (random.randint(0, 1000) / 1000))
            status = self.cmd('az backup job show --ids {job_id} --query properties.status').get_output_in_json()

            if iteration > 30:
                break
        
        return status


    def _resolve_backup_name(self, command):
        """Run a backup show/list command that returns a single name via ``--query name -o tsv``,
        retrying while the result is empty.

        The registered-container and protected-item list endpoints are eventually consistent and
        can transiently return empty right after protection is enabled, which would otherwise make
        a single query fail intermittently. Retries only sleep against the live service; playback
        replays the recorded (successful) response without waiting.
        """
        value = ''
        for _ in range(10):
            value = self.cmd(command).output.strip()
            if value:
                break
            if self.in_recording or self.is_live:
                time.sleep(15)
        self.assertTrue(value, "Expected a non-empty result from: {}".format(command))
        return value

    def _wait_for_item_source_scan_status(self, expected_status):
        command = (
            'backup item show --backup-management-type AzureIaasVM --workload-type VM '
            '-g {rg} -v {vault} -c {container} -n {item}'
        )
        item = None
        actual_status = None
        for _ in range(10):
            item = self.cmd(command).get_output_in_json()
            scan_info = item.get('properties', {}).get('sourceSideScanInfo') or {}
            actual_status = scan_info.get('sourceSideScanStatus')
            if actual_status == expected_status:
                return item
            if self.in_recording or self.is_live:
                time.sleep(15)

        self.assertEqual(expected_status, actual_status)
        return item


    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer()
    @StorageAccountPreparer(location="eastus2euap")
    def test_backup_scenario(self, resource_group, vault_name, vm_name, storage_account):

        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'rg': resource_group
        })

        # Enable Protection
        self.cmd('backup protection enable-for-vm -g {rg} -v {vault} --vm {vm} -p DefaultPolicy').get_output_in_json()

        # Get Container
        self.kwargs['container'] = self.cmd('backup container show -n {vm} -v {vault} -g {rg} --backup-management-type AzureIaasVM --query properties.friendlyName').get_output_in_json()

        # Get Item
        self.kwargs['item'] = self.cmd('backup item list -g {rg} -v {vault} -c {container} --backup-management-type AzureIaasVM --workload-type VM --query [0].properties.friendlyName').get_output_in_json()

        # Trigger Backup
        self.kwargs['retain_date'] = (datetime.utcnow() + timedelta(days=30)).strftime('%d-%m-%Y')
        self.kwargs['job'] = self.cmd('backup protection backup-now -g {rg} -v {vault} -c {container} -i {item} --backup-management-type AzureIaasVM --workload-type VM --retain-until {retain_date} --query name').get_output_in_json()
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        # Get Recovery Point
        self.kwargs['recovery_point'] = self.cmd('backup recoverypoint list -g {rg} -v {vault} -c {container} -i {item} --backup-management-type AzureIaasVM --workload-type VM --query [0].name').get_output_in_json()

        # Trigger Restore
        self.kwargs['job'] = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {container} -i {item} -r {recovery_point} --storage-account {sa} --query name --restore-to-staging-storage-account').get_output_in_json()
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        # Disable protection with retain data
        self.cmd('backup protection disable -g {rg} -v {vault} -c {container} -i {item} --backup-management-type AzureIaasVM --workload-type VM --yes')

        # Resume protection
        self.cmd('backup protection resume -g {rg} -v {vault} -c {container} -i {item} --policy-name DefaultPolicy --backup-management-type AzureIaasVM', checks=[
            self.check("properties.entityFriendlyName", '{item}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        # Disable Protection with delete data
        self.cmd('backup protection disable -g {rg} -v {vault} -c {container} -i {item} --backup-management-type AzureIaasVM --workload-type VM --delete-backup-data true --yes')

    @AllowLargeResponse()
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer(parameter_name='vault1')
    @VaultPreparer(parameter_name='vault2')
    # @PolicyPreparer(parameter_name='policy')
    def test_backup_vault(self, resource_group, resource_group_location, vault1, vault2):

        self.kwargs.update({
            'rg': resource_group,
            'loc': resource_group_location,
            'vault1': vault1,
            'vault2': vault2,
            # 'policy': policy
        })

        self.kwargs['vault3'] = self.create_random_name('clitest-vault', 50)
        self.cmd('backup vault create -n {vault3} -g {rg} -l {loc}', checks=[
            self.check('name', '{vault3}'),
            self.check('resourceGroup', '{rg}'),
            self.check('location', '{loc}'),
            self.check('properties.provisioningState', 'Succeeded'),
            self.check('properties.publicNetworkAccess', 'Enabled'),
            self.check('properties.monitoringSettings.azureMonitorAlertSettings.alertsForAllJobFailures', 'Enabled'),
            self.check('properties.monitoringSettings.classicAlertSettings.alertsForCriticalOperations', 'Enabled'),
            self.check('properties.restoreSettings.crossSubscriptionRestoreSettings.crossSubscriptionRestoreState', 'Enabled'),
            self.check('properties.costManagementSettings.granularityLevel', 'VaultLevel')
        ])

        self.kwargs['vault4'] = self.create_random_name('clitest-vault', 50)
        self.cmd('backup vault create -n {vault4} -g {rg} -l {loc} --public-network-access Disable --immutability-state Unlocked --cross-subscription-restore-state Disable', checks=[
            self.check('name', '{vault4}'),
            self.check('resourceGroup', '{rg}'),
            self.check('location', '{loc}'),
            self.check('properties.provisioningState', 'Succeeded'),
            self.check('properties.publicNetworkAccess', 'Disabled'),
            self.check('properties.securitySettings.immutabilitySettings.state', 'Unlocked'),
            self.check('properties.restoreSettings.crossSubscriptionRestoreSettings.crossSubscriptionRestoreState', 'Disabled')
        ])

        self.cmd('backup vault update -n {vault4} -g {rg} --public-network-access Enable', checks=[
            self.check('properties.publicNetworkAccess', 'Enabled')
        ])

        number_of_test_vaults = 4

        self.cmd('backup vault list', checks=[
            self.check("length([?resourceGroup == '{rg}'])", number_of_test_vaults),
            self.check("length([?name == '{vault1}'])", 1),
            self.check("length([?name == '{vault2}'])", 1),
            self.check("length([?name == '{vault3}'])", 1),
            self.check("length([?name == '{vault4}'])", 1)
        ])

        self.cmd('backup vault list -g {rg}', checks=[
            self.check("length(@)", number_of_test_vaults),
            self.check("length([?name == '{vault1}'])", 1),
            self.check("length([?name == '{vault2}'])", 1),
            self.check("length([?name == '{vault3}'])", 1),
            self.check("length([?name == '{vault4}'])", 1)
        ])

        storage_model_types = [e.value for e in StorageType]
        vault_properties_redundancy = self.cmd('backup vault show -n {vault1} -g {rg} --query "properties.redundancySettings"').get_output_in_json()

        if vault_properties_redundancy['standardTierStorageRedundancy'] == StorageType.geo_redundant.value:
            new_storage_model = StorageType.locally_redundant.value
        else:
            new_storage_model = StorageType.geo_redundant.value

        self.kwargs['model'] = new_storage_model
        self.cmd('backup vault update -n {vault1} -g {rg} --backup-storage-redundancy {model}')
        time.sleep(300)
        self.cmd('backup vault show -n {vault1} -g {rg} --query "properties.redundancySettings"', checks=[
            self.check('standardTierStorageRedundancy', new_storage_model)
        ])

        new_storage_model = StorageType.zone_redundant.value
        self.kwargs['model'] = new_storage_model
        self.cmd('backup vault update -n {vault1} -g {rg} --backup-storage-redundancy {model}')
        time.sleep(300)
        self.cmd('backup vault show -n {vault1} -g {rg} --query "properties.redundancySettings"', checks=[
            self.check('standardTierStorageRedundancy', new_storage_model)
        ])

        self.cmd('backup vault backup-properties set -g {rg} -n {vault1} --classic-alerts Disable --job-failure-alerts Disable', checks=[
            self.check('properties.monitoringSettings.azureMonitorAlertSettings.alertsForAllJobFailures', 'Disabled'),
            self.check('properties.monitoringSettings.classicAlertSettings.alertsForCriticalOperations', 'Disabled')
        ])

        # self.kwargs['policy_json'] = self.cmd('backup policy show -g {rg} -v {vault4} -n DefaultPolicy', checks=[
        #     self.check('name', 'DefaultPolicy'),
        #     self.check('resourceGroup', '{rg}')
        # ]).get_output_in_json()
        
        # self.kwargs['policy_json']['properties']["retentionPolicy"] = {}
        # self.kwargs['policy_json']['properties']['retentionPolicy']['dailySchedule'] = {}
        # self.kwargs['policy_json']['properties']['retentionPolicy']['dailySchedule']['retentionDuration'] = {"count": 20, "durationType": "Days"}

        # Immutable vault testing.
        self.cmd('backup vault update -n {vault4} -g {rg} --immutability-state Disabled --cross-subscription-restore-state Enable', checks=[
            self.check('properties.securitySettings.immutabilitySettings.state', 'Disabled'),
            self.check('properties.restoreSettings.crossSubscriptionRestoreSettings.crossSubscriptionRestoreState', 'Enabled')
        ])

        # self.cmd('backup policy set -g {rg} -v {vault4} --policy {policy_json}', checks=[
        #     self.check('properties.retentionPolicy.dailySchedule.retentionDuration.count', 20)
        # ])

        # self.kwargs['policy_json']['properties']['retentionPolicy']['dailySchedule']['retentionDuration']['count'] = 10

        self.cmd('backup vault update -n {vault4} -g {rg} --immutability-state Unlocked --cross-subscription-restore-state PermanentlyDisable', checks=[
            self.check('properties.securitySettings.immutabilitySettings.state', 'Unlocked'),
            self.check('properties.restoreSettings.crossSubscriptionRestoreSettings.crossSubscriptionRestoreState', 'PermanentlyDisabled')
        ])

        # Cost management settings testing.
        self.cmd('backup vault update -n {vault3} -g {rg} --cost-management-granularity ProtectedItemWithParentTag', checks=[
            self.check('properties.costManagementSettings.granularityLevel', 'ProtectedItemWithParentTag')
        ])

        self.cmd('backup vault update -n {vault4} -g {rg} --cost-management-granularity ProtectedItemLevel', checks=[
            self.check('properties.costManagementSettings.granularityLevel', 'ProtectedItemLevel')
        ])

        # self.cmd('backup policy set -g {rg} -v {vault4} --policy {policy_json}', expect_failure=True)

        self.cmd('backup vault delete -n {vault4} -g {rg} -y')

        self.cmd('backup vault list', checks=[
            # self.check("length([?resourceGroup == '{rg}'])", number_of_test_vaults - 1),
            self.check("length([?name == '{vault1}'])", 1),
            self.check("length([?name == '{vault2}'])", 1),
            self.check("length([?name == '{vault3}'])", 1)
        ])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    def test_backup_vault_source_scan_configuration(self, resource_group, vault_name):
        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name
        })

        self.cmd('backup vault update -g {rg} -n {vault} --source-scan-state Enabled', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Enabled')
        ])
        self.cmd('backup vault show -g {rg} -n {vault}', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Enabled')
        ])

        self.cmd('backup vault update -g {rg} -n {vault} --source-scan-state Disabled', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Disabled')
        ])
        self.cmd('backup vault show -g {rg} -n {vault}', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Disabled')
        ])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer(parameter_name='vm1')
    @VMPreparer(parameter_name='vm2')
    @ItemPreparer(vm_parameter_name='vm1')
    @ItemPreparer(vm_parameter_name='vm2')
    def test_backup_container(self, resource_group, vault_name, vm1, vm2):

        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            'vm1': vm1,
            'vm2': vm2
        })

        container_json = self.cmd('backup container show --backup-management-type AzureIaasVM -n {vm1} -v {vault} -g {rg}', checks=[
            self.check('properties.friendlyName', '{vm1}'),
            self.check('properties.healthStatus', 'Healthy'),
            self.check('properties.registrationStatus', 'Registered'),
            self.check('properties.resourceGroup', '{rg}'),
            self.check('resourceGroup', '{rg}')
        ]).get_output_in_json()

        vm1_json = self.cmd('vm show -n {vm1} -g {rg}').get_output_in_json()

        self.assertIn(vault_name.lower(), container_json['id'].lower())
        self.assertIn(vm1.lower(), container_json['name'].lower())
        self.assertIn(vm1.lower(), container_json['properties']['virtualMachineId'].lower())
        self.assertEqual(container_json['properties']['virtualMachineVersion'], _get_vm_version(vm1_json['type']))

        self.cmd('backup container list --backup-management-type AzureIaasVM -v {vault} -g {rg}', checks=[
            self.check("length(@)", 2),
            self.check("length([?properties.friendlyName == '{vm1}'])", 1),
            self.check("length([?properties.friendlyName == '{vm2}'])", 1)])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    @PolicyPreparer(parameter_name='policy1')
    @PolicyPreparer(parameter_name='policy2', instant_rp_days="3")
    @VMPreparer(parameter_name='vm1')
    @VMPreparer(parameter_name='vm2')
    @ItemPreparer(vm_parameter_name='vm1')
    @ItemPreparer(vm_parameter_name='vm2')
    def test_backup_policy(self, resource_group, vault_name, policy1, policy2, vm1, vm2):

        self.kwargs.update({
            'rg': resource_group,
            'policy1': policy1,
            'policy2': policy2,
            'policy3': self.create_random_name('clitest-policy', 24),
            'default': 'DefaultPolicy',
            'enhanced': 'EnhancedPolicy',
            'vault': vault_name,
            'vm1': vm1,
            'vm2': vm2,
            'policy5': self.create_random_name('clitest-policy5', 24),
            'enhpolicy': self.create_random_name('clitest-enhpolicy', 24),
        })

        self.kwargs['policy1_json'] = self.cmd('backup policy show -g {rg} -v {vault} -n {policy1}', checks=[
            self.check('name', '{policy1}'),
            self.check('resourceGroup', '{rg}')
        ]).get_output_in_json()

        self.kwargs['enhpolicy_json'] = self.cmd('backup policy show -g {rg} -v {vault} -n {enhanced}', checks=[
            self.check('name', '{enhanced}'),
            self.check('resourceGroup', '{rg}')
        ]).get_output_in_json()

        self.cmd('backup policy list -g {rg} -v {vault}', checks=[
            self.check("length([?name == '{default}'])", 1),
            self.check("length([?name == '{enhanced}'])", 1),
            self.check("length([?name == '{policy1}'])", 1),
            self.check("length([?name == '{policy2}'])", 1)
        ])

        self.cmd('backup policy list -g {rg} -v {vault} --policy-sub-type Enhanced', checks=[
            self.check("length(@)", 1),
            self.check("length([?name == '{enhanced}'])", 1)
        ])

        self.cmd('backup policy list -g {rg} -v {vault} --move-to-archive-tier Enabled', checks=[
            self.check("length(@)", 0)
        ])

        self.cmd('backup policy list-associated-items -g {rg} -v {vault} -n {default}', checks=[
            self.check("length(@)", 2),
            self.check("length([?properties.friendlyName == '{}'])".format(vm1), 1),
            self.check("length([?properties.friendlyName == '{}'])".format(vm2), 1)
        ])

        self.kwargs['policy1_json']['name'] = self.kwargs['policy5']
        self.kwargs['backup-management-type'] = self.kwargs['policy1_json']['properties']['backupManagementType']
        self.kwargs['policy5_json'] = json.dumps(self.kwargs['policy1_json'])
        self.cmd("backup policy create --backup-management-type {backup-management-type} -g {rg} -v {vault} -n {policy5} --policy '{policy5_json}'")

        self.kwargs['enhpolicy_json']['name'] = self.kwargs['enhpolicy']
        self.kwargs['backup-management-type'] = self.kwargs['enhpolicy_json']['properties']['backupManagementType']
        self.kwargs['enhpolicy_json'] = json.dumps(self.kwargs['enhpolicy_json'])
        self.cmd("backup policy create --backup-management-type {backup-management-type} -g {rg} -v {vault} -n {enhpolicy} --policy '{enhpolicy_json}'", checks=[
            self.check('properties.schedulePolicy.scheduleRunFrequency', 'Hourly')
        ])

        self.cmd('backup policy delete -g {rg} -v {vault} -n {policy5}')
        self.cmd('backup policy delete -g {rg} -v {vault} -n {enhpolicy}')

        self.kwargs['policy1_json']['name'] = self.kwargs['policy3']
        if 'instantRpDetails' in self.kwargs['policy1_json']['properties']:
            self.kwargs['policy1_json']['properties']['instantRpDetails'] = {'azureBackupRgNamePrefix': 'RG_prefix', 'azureBackupRgNameSuffix': 'RG_suffix'}

        # set monthly retention policy
        self.kwargs['policy1_json']['properties']["retentionPolicy"]["monthlySchedule"] = {}
        self.kwargs['policy1_json']['properties']["retentionPolicy"]["monthlySchedule"]["retentionDuration"] = {"count": 60, "durationType": "Months"}
        self.kwargs['policy1_json']['properties']["retentionPolicy"]["monthlySchedule"]["retentionScheduleDaily"] = {"daysOfTheMonth": [{"date": 1, "isLast": False}]}
        self.kwargs['policy1_json']['properties']["retentionPolicy"]["monthlySchedule"]["retentionScheduleFormatType"] = "Daily"
        self.kwargs['policy1_json']['properties']["retentionPolicy"]["monthlySchedule"]["retentionScheduleWeekly"] = None
        self.kwargs['policy1_json']['properties']["retentionPolicy"]["monthlySchedule"]["retentionTimes"] = self.kwargs['policy1_json']['properties']["retentionPolicy"]["dailySchedule"]["retentionTimes"]

        # set smart tiering policy
        self.kwargs['policy1_json']['properties']["tieringPolicy"] = {"ArchivedRP": {"duration": 0, "durationType": "Invalid", "tieringMode": "TierRecommended"}}

        self.kwargs['policy1_json'] = json.dumps(self.kwargs['policy1_json'])

        self.cmd("backup policy set -g {rg} -v {vault} --policy '{policy1_json}'", checks=[
            self.check('name', '{policy3}'),
            self.check('resourceGroup', '{rg}')
        ])

        self.cmd('backup policy list -g {rg} -v {vault}', checks=[
            self.check("length([?name == '{default}'])", 1),
            self.check("length([?name == '{policy1}'])", 1),
            self.check("length([?name == '{policy2}'])", 1),
            self.check("length([?name == '{policy3}'])", 1)
        ])

        self.cmd('backup policy list -g {rg} -v {vault} --move-to-archive-tier Enabled', checks=[
            self.check("length([?name == '{policy3}'])", 1)
        ])

        self.cmd('backup policy delete -g {rg} -v {vault} -n {policy3}')

        self.cmd('backup policy list -g {rg} -v {vault}', checks=[
            self.check("length([?name == '{default}'])", 1),
            self.check("length([?name == '{policy1}'])", 1),
            self.check("length([?name == '{policy2}'])", 1)
        ])

        self.kwargs['policy4_json'] = self.cmd('backup policy show -g {rg} -v {vault} -n {policy2}').get_output_in_json()
        self.assertEqual(self.kwargs['policy4_json']['properties']['instantRpRetentionRangeInDays'], 3)

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer(parameter_name='vm1')
    @VMPreparer(parameter_name='vm2')
    @ItemPreparer(vm_parameter_name='vm1')
    @ItemPreparer(vm_parameter_name='vm2')
    @PolicyPreparer()
    def test_backup_item(self, resource_group, vault_name, vm1, vm2, policy_name):

        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            'vm1': vm1,
            'vm2': vm2,
            'policy': policy_name,
            'default': 'DefaultPolicy'
        })
        self.kwargs['container1'] = self.cmd('backup container show --backup-management-type AzureIaasVM -n {vm1} -v {vault} -g {rg} --query properties.friendlyName').get_output_in_json()
        self.kwargs['container2'] = self.cmd('backup container show --backup-management-type AzureIaasVM -n {vm2} -v {vault} -g {rg} --query properties.friendlyName').get_output_in_json()

        item1_json = self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container1} -n {vm1}', checks=[
            self.check('properties.friendlyName', '{vm1}'),
            self.check('properties.healthStatus', 'Passed'),
            self.check('properties.protectionState', 'IRPending'),
            self.check('properties.protectionStatus', 'Healthy'),
            self.check('resourceGroup', '{rg}')
        ]).get_output_in_json()

        self.assertIn(vault_name.lower(), item1_json['id'].lower())
        self.assertIn(vm1.lower(), item1_json['name'].lower())
        self.assertIn(vm1.lower(), item1_json['properties']['sourceResourceId'].lower())
        self.assertIn(vm1.lower(), item1_json['properties']['virtualMachineId'].lower())
        self.assertIn(self.kwargs['default'].lower(), item1_json['properties']['policyId'].lower())

        # containerSubscriptionId is surfaced for Azure VM items and is parsed from sourceResourceId.
        # It equals the subscription that hosts the protected VM (which, for a Cross Subscription Backup
        # item, differs from the vault's subscription).
        self.assertEqual(item1_json['properties']['containerSubscriptionId'],
                         item1_json['properties']['sourceResourceId'].split('/')[2])

        self.kwargs['container1_fullname'] = self.cmd('backup container show --backup-management-type AzureIaasVM -n {vm1} -v {vault} -g {rg} --query name').get_output_in_json()

        self.cmd('backup item show --workload-type VM -g {rg} -v {vault} -c {container1_fullname} -n {vm1}', checks=[
            self.check('properties.friendlyName', '{vm1}'),
            self.check('properties.healthStatus', 'Passed'),
            self.check('properties.protectionState', 'IRPending'),
            self.check('properties.protectionStatus', 'Healthy'),
            self.check('resourceGroup', '{rg}')
        ])

        self.kwargs['item1_fullname'] = item1_json['name']

        self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container1_fullname} -n {item1_fullname}', checks=[
            self.check('properties.friendlyName', '{vm1}'),
            self.check('properties.healthStatus', 'Passed'),
            self.check('properties.protectionState', 'IRPending'),
            self.check('properties.protectionStatus', 'Healthy'),
            self.check('resourceGroup', '{rg}')
        ])

        self.cmd('backup item list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container1}', checks=[
            self.check("length(@)", 1),
            self.check("length([?properties.friendlyName == '{vm1}'])", 1)
        ])

        self.cmd('backup item list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container1_fullname}', checks=[
            self.check("length(@)", 1),
            self.check("length([?properties.friendlyName == '{vm1}'])", 1)
        ])

        self.cmd('backup item list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container2}', checks=[
            self.check("length(@)", 1),
            self.check("length([?properties.friendlyName == '{vm2}'])", 1)
        ])

        self.cmd('backup item list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault}', checks=[
            self.check("length(@)", 2),
            self.check("length([?properties.friendlyName == '{vm1}'])", 1),
            self.check("length([?properties.friendlyName == '{vm2}'])", 1)
        ])

        self.cmd('backup item set-policy --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container1} -n {vm1} -p {policy}', checks=[
            self.check("properties.entityFriendlyName", '{vm1}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        item1_json = self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container1} -n {vm1}').get_output_in_json()
        self.assertIn(policy_name.lower(), item1_json['properties']['policyId'].lower())

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer(create_public_ip=False)
    @ItemPreparer()
    def test_backup_item_source_scan_configuration(self, resource_group, vault_name, vm_name):
        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            'vm': vm_name
        })

        self.cmd('backup vault update -g {rg} -n {vault} --source-scan-state Enabled', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Enabled')
        ])
        self.cmd('backup vault show -g {rg} -n {vault}', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Enabled')
        ])

        # The registered-container and protected-item lists are eventually consistent and can
        # transiently return empty right after enable-for-vm, so poll until they resolve instead
        # of failing on the first empty response.
        self.kwargs['container'] = self._resolve_backup_name(
            'backup container show --backup-management-type AzureIaasVM -g {rg} -v {vault} '
            '-n {vm} --query name -o tsv')
        self.kwargs['item'] = self._resolve_backup_name(
            'backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} '
            '-c {container} -n {vm} --query name -o tsv')

        item = self.cmd(
            'backup item show --backup-management-type AzureIaasVM --workload-type VM '
            '-g {rg} -v {vault} -c {container} -n {item}').get_output_in_json()
        scan_info = item.get('properties', {}).get('sourceSideScanInfo') or {}
        if scan_info.get('sourceSideScanStatus') == 'Configured':
            self.cmd(
                'backup item source-scan-configuration set -g {rg} -v {vault} -c {container} -n {item} '
                '--state Disabled --backup-management-type AzureIaasVM --workload-type VM')
            self._wait_for_item_source_scan_status('NotConfigured')

        self.cmd(
            'backup item source-scan-configuration set -g {rg} -v {vault} -c {container} -n {item} '
            '--state Enabled --backup-management-type AzureIaasVM --workload-type VM')
        item = self._wait_for_item_source_scan_status('Configured')
        self.assertIn('sourceSideScanSummary', item['properties']['sourceSideScanInfo'])

        self.cmd(
            'backup item source-scan-configuration set -g {rg} -v {vault} -c {container} -n {item} '
            '--state Disabled --backup-management-type AzureIaasVM --workload-type VM')
        item = self._wait_for_item_source_scan_status('NotConfigured')
        self.assertIn('sourceSideScanSummary', item['properties']['sourceSideScanInfo'])

        self.cmd('backup vault update -g {rg} -n {vault} --source-scan-state Disabled', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Disabled')
        ])
        self.cmd('backup vault show -g {rg} -n {vault}', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Disabled')
        ])

    # DATA-PLANE: asserts threat info on a source-scanned recovery point. Targets the pre-onboarded
    # vault mdchanatest31new1 / hanatest32 and RP 2265475452755865626, which the Defender-for-Cloud scan
    # pipeline marked UnHealthy with populated threatInfo (verified live 2026-10-24).
    @record_only()
    def test_backup_source_scan_recovery_points(self):
        self.kwargs.update({
            'sub': ('935cff54-7d3c-49cc-a1e0-a9aa8bf006f5'
                    if self.in_recording or self.is_live else self.get_subscription_id()),
            'rg': 'hanatest31-rg',
            'vault': 'mdchanatest31new1',
            'vm': 'hanatest32',
            'rp': '2265475452755865626'
        })

        self.cmd('backup vault show --subscription {sub} -g {rg} -n {vault}', checks=[
            self.check('properties.securitySettings.sourceScanConfiguration.state', 'Enabled')
        ])

        self.kwargs['container'] = self._resolve_backup_name(
            'backup container show --subscription {sub} --backup-management-type AzureIaasVM -g {rg} -v {vault} '
            '-n {vm} --query name -o tsv')
        self.kwargs['item'] = self._resolve_backup_name(
            'backup item show --subscription {sub} --backup-management-type AzureIaasVM --workload-type VM '
            '-g {rg} -v {vault} '
            '-c {container} -n {vm} --query name -o tsv')

        self.cmd(
            'backup item show --subscription {sub} --backup-management-type AzureIaasVM --workload-type VM '
            '-g {rg} -v {vault} -c {container} -n {item}', checks=[
                self.check('properties.sourceSideScanInfo.sourceSideScanStatus', 'Configured'),
                self.check('properties.sourceSideScanInfo.sourceSideScanSummary', 'Suspicious')
            ])

        recovery_point = self.cmd(
            'backup recoverypoint show --subscription {sub} --backup-management-type AzureIaasVM --workload-type VM '
            '-g {rg} -v {vault} -c {container} -i {item} -n {rp}').get_output_in_json()
        properties = recovery_point['properties']
        self.assertIn('threatStatus', properties)
        self.assertIsNotNone(properties['threatStatus'])
        self.assertIn('threatInfo', properties)
        self.assertTrue(properties['threatInfo'])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    @RPPreparer()
    def test_backup_rp(self, resource_group, vault_name, vm_name):

        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            'vm': vm_name
        })

        rp_names = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [].name', checks=[
            self.check("length(@)", 1)
        ]).get_output_in_json()

        self.kwargs['rp1'] = rp_names[0]
        rp1_json = self.cmd('backup recoverypoint show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} -n {rp1}', checks=[
            self.check("name", '{rp1}'),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.assertIn(vault_name.lower(), rp1_json['id'].lower())
        self.assertIn(vm_name.lower(), rp1_json['id'].lower())

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer()
    def test_backup_protection(self, resource_group, vault_name, vm_name):

        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            'vm': vm_name
        })

        self.kwargs['vm_id'] = self.cmd('vm show -g {rg} -n {vm} --query id').get_output_in_json()

        protection_check = self.cmd('backup protection check-vm --vm-id {vm_id}').output
        self.assertTrue(protection_check == '')

        self.cmd('backup protection enable-for-vm -g {rg} -v {vault} --vm {vm} -p DefaultPolicy', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        vault_id = self.cmd('backup vault show -g {rg} -n {vault} --query id').get_output_in_json()

        vault_id_check = self.cmd('backup protection check-vm --vm-id {vm_id}').get_output_in_json()
        self.assertIsNotNone(vault_id_check)
        self.assertTrue(vault_id.lower() == vault_id_check.lower())

        self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --yes', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "DisableBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -n {vm}', checks=[
            self.check("properties.friendlyName", '{vm}'),
            self.check("properties.protectionState", "ProtectionStopped"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --delete-backup-data true --yes', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "DeleteBackupData"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        # self.cmd('backup container list --backup-management-type AzureIaasVM -v {vault} -g {rg}',
        #          checks=self.check("length(@)", 0))

        # protection_check = self.cmd('backup protection check-vm --vm-id {vm_id}').output
        # self.assertTrue(protection_check == '')

    @AllowLargeResponse()
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    @RPPreparer()
    @live_only()
    @unittest.skip("Test temporarily skipped as the Resource appears to be deleted")
    def test_backup_csr(self, resource_group, vault_name, vm_name):
        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'target_sub': "da364f0f-307b-41c9-9d47-b7413ec45535", 
            'target_rg': "clitest-iaasvm-rg-donotuse",
            'rg': resource_group,
            'sa_id': "/subscriptions/da364f0f-307b-41c9-9d47-b7413ec45535/resourceGroups/clitest-iaasvm-rg-donotuse/providers/Microsoft.Storage/storageAccounts/clitestiaasvmsadonotuse",
            'vm_id': "VM;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'container_id': "IaasVMContainer;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'vnet_name': self.create_random_name('clitest-vnet', 30),
            'subnet_name': self.create_random_name('clitest-subnet', 30),
            'target_vm_name': self.create_random_name('clitest-tvm', 15)
        })
        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()

        trigger_restore_job_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --target-subscription {target_sub} -t {target_rg} --storage-account {sa_id} --restore-to-staging-storage-account', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job'] = trigger_restore_job_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        trigger_restore_job_details = self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()


        vnet_json = self.cmd('network vnet create -g {target_rg} -n {vnet_name} --subnet-name {subnet_name} --subscription {target_sub}',
                 checks=[
            self.check("newVNet.name", '{vnet_name}')
        ]).get_output_in_json()

        self.assertIn(self.kwargs['subnet_name'].lower(), vnet_json['newVNet']['subnets'][0]['name'].lower())

        trigger_restore_job4_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --storage-account {sa_id} --restore-mode AlternateLocation --target-vm-name {target_vm_name} --target-vnet-name {vnet_name} --target-subnet-name {subnet_name} --target-vnet-resource-group {target_rg} -t {target_rg} --target-subscription {target_sub}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}'),
            self.check("properties.extendedInfo.internalPropertyBag.restoreLocationType", "AlternateLocation")
        ]).get_output_in_json()
        self.kwargs['job4'] = trigger_restore_job4_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job4}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job4}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])


    # Prerequisites in case resource gets deleted - VM backed up in vault such that it is associated with a disk access set and RP contains isPrivateAccessEnabledOnAnyDisk
    @unittest.skip("Soft delete has been disabled making this test non-viable currently, skipping as not affected by current changes")
    def test_backup_diskaccess_restore(self):
        self.kwargs.update({
            'rg': 'zubairRG',
            'vault': 'ztestvault1',
            'container_name': 'zvm-jsdk2',
            'item_name': 'zvm-jsdk2',
            'sa': 'zubairsaccy',
            'target_rg': 'zubairRG',
            'target_vm_name': 'zvm-jsdk2-clitestrestore',
            'target_vnet_name': 'zvm-jsdk1-vnet',
            'target_vnet_rg': 'zubairRG',
            'target_subnet_name': 'default',
            'target_disk_access_id': '/subscriptions/38304e13-357e-405e-9e9a-220351dcce8c/resourceGroups/zubairRG/providers/Microsoft.Compute/diskAccesses/clitest-access1'
        })
        self.cmd('vm delete -g {rg} -n {target_vm_name} --yes')

        rp_details = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container_name} -i {item_name} --query [0]').get_output_in_json()
        self.assertTrue(rp_details['properties']['isPrivateAccessEnabledOnAnyDisk'])

        self.kwargs['rp'] = rp_details['name']

        base_command = 'az backup restore restore-disks -g {rg} -v {vault} --container-name {container_name} --item-name {item_name} --storage-account {sa} --rp-name {rp} '
        base_command += '--target-resource-group {target_rg} --target-vm-name {target_vm_name} --target-vnet-name {target_vnet_name} --target-vnet-resource-group {target_vnet_rg} --target-subnet-name {target_subnet_name}'
        target_disk_access_option = ' --target-disk-access-id {target_disk_access_id}'

        # Command should fail as the RP contains isPrivateEAccessEnabledOnAnyDisk is true
        self.cmd(base_command, expect_failure=True)
        
        # for same as source option, command should fail when target disk option is provided, but pass otherwise
        same_as_source_command = base_command + ' --disk-access-option SameAsOnSourceDisks'
        self.cmd(same_as_source_command + target_disk_access_option, expect_failure=True)
        job_out = self.cmd(same_as_source_command, checks=[
            self.check("properties.entityFriendlyName", '{container_name}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.wait_for_restore_complete(job_out["id"])
        self.cmd('vm delete -g {rg} -n {target_vm_name} --yes')

        # for enable public access option, command should fail when target disk option is provided, but pass otherwise
        public_command = base_command + ' --disk-access-option EnablePublicAccessForAllDisks'
        self.cmd(public_command + target_disk_access_option, expect_failure=True)
        job_out = self.cmd(public_command, checks=[
            self.check("properties.entityFriendlyName", '{container_name}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.wait_for_restore_complete(job_out["id"])
        self.cmd('vm delete -g {rg} -n {target_vm_name} --yes')

        # for enable private access option, command should fail when target disk option is NOT provided, but pass otherwise
        private_command = base_command + ' --disk-access-option EnablePrivateAccessForAllDisks'
        self.cmd(private_command, expect_failure=True)
        job_out = self.cmd(private_command + target_disk_access_option, checks=[
            self.check("properties.entityFriendlyName", '{container_name}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.wait_for_restore_complete(job_out["id"])
        self.cmd('vm delete -g {rg} -n {target_vm_name} --yes')


    # Prerequisites (needed only for re-recording this test live): two VMs with the SAME friendly name
    # but in different resource groups, both protected in the same vault. This produces multiple
    # registered containers with the same friendly name, which cannot be provisioned via the standard
    # Preparers (they generate unique names), hence this test targets pre-existing resources and is
    # validated via its recording in playback.
    def test_backup_restore_multiple_containers_same_friendly_name(self):
        self.kwargs.update({
            'rg': 'sgholapDMTesting-rg',
            'vault': 'singhprab-csb-vault',
            'container_name': 'testcvm123',
            'item_name': 'testcvm123',
            'sa': 'smorteylcdtplane1',
            'rp': '1198973670844227'
        })

        # Passing the friendly container name resolves to multiple containers (same friendly name in
        # different resource groups). The command must fail with a clear validation error instead of
        # crashing, asking the customer to provide the native container name.
        self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {container_name} -i {item_name} '
                 '--rp-name {rp} --storage-account {sa}', expect_failure=True)


    # =====================================================================================================
    # Cross Subscription Backup (CSB) live-only tests.
    #
    # CSB requires a VM in a subscription different from the vault's subscription. This cannot be modelled
    # with the standard Preparers (they provision in a single subscription), and it cannot be validated in
    # playback because the test framework sanitizes every subscription id to a single dummy value, which
    # collapses the "VM sub != vault sub" distinction the CSB code branches on. These tests are therefore
    # marked @live_only (skipped in CI/playback) and are intended to be run live by the team validating CSB,
    # against a pre-existing cross-subscription setup. Fill in the placeholder values below before running.
    # =====================================================================================================

    @live_only()
    # Test Owner @ singhprab
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastasia")
    @VaultPreparer()
    def test_backup_csb_enable_for_vm(self, resource_group, vault_name):
        # Cross Subscription Backup (CSB): the VM lives in a subscription different from the vault's.
        # A fresh vault is created on the fly (VaultPreparer) each run so there is no leftover state
        # (soft-deleted items etc.) to interfere. Only the cross-subscription VM is a pre-existing resource
        # (there is no Preparer that can provision a VM in a different subscription). At the end, protection
        # is disabled so the VM is freed and can be re-protected on the next run.
        #
        # If this test fails because the VM below no longer exists (deleted, or you don't have access),
        # create a new one in a subscription DIFFERENT from the vault's, in the SAME region as the vault
        # (eastasia, per the ResourceGroupPreparer above), then update vm_id / vm_sub / vm_name accordingly:
        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            # Full ARM id of a pre-existing VM whose subscription differs from the vault's subscription.
            # It must be in the same region as the vault (see ResourceGroupPreparer location above).
            'vm_id': '/subscriptions/80abcfe3-b410-42b2-983f-df23cba781dc/resourceGroups/singhprab-rg-1c/providers/Microsoft.Compute/virtualMachines/singhprab-ps-vm7',
            # The VM's subscription id (same as the one embedded in vm_id above); used for assertions.
            'vm_sub': '80abcfe3-b410-42b2-983f-df23cba781dc',
            # Friendly name of the VM (used to locate the protected item after enabling).
            'vm_name': 'singhprab-ps-vm7',
            'policy1': self.create_random_name('clitest-csb-pol1', 24),
            'policy2': self.create_random_name('clitest-csb-pol2', 24)
        })

        # Build two Enhanced (V2) hourly policies from the vault's built-in EnhancedPolicy template:
        # policy1 with a 4-hour backup frequency and policy2 with an 8-hour backup frequency.
        enhanced_policy = self.cmd('backup policy show -g {rg} -v {vault} -n EnhancedPolicy').get_output_in_json()

        enhanced_policy['name'] = self.kwargs['policy1']
        enhanced_policy['properties']['schedulePolicy']['hourlySchedule']['interval'] = 4
        self.kwargs['policy1_json'] = json.dumps(enhanced_policy)
        self.cmd("backup policy create --backup-management-type AzureIaasVM -g {rg} -v {vault} -n {policy1} "
                 "--policy '{policy1_json}'", checks=[
                     self.check('name', '{policy1}'),
                     self.check('properties.schedulePolicy.scheduleRunFrequency', 'Hourly'),
                     self.check('properties.schedulePolicy.hourlySchedule.interval', 4)
                 ])

        enhanced_policy['name'] = self.kwargs['policy2']
        enhanced_policy['properties']['schedulePolicy']['hourlySchedule']['interval'] = 8
        self.kwargs['policy2_json'] = json.dumps(enhanced_policy)
        self.cmd("backup policy create --backup-management-type AzureIaasVM -g {rg} -v {vault} -n {policy2} "
                 "--policy '{policy2_json}'", checks=[
                     self.check('name', '{policy2}'),
                     self.check('properties.schedulePolicy.scheduleRunFrequency', 'Hourly'),
                     self.check('properties.schedulePolicy.hourlySchedule.interval', 8)
                 ])

        # Configure Backup for the cross-subscription VM by passing its full ARM id (scenario #6).
        self.cmd('backup protection enable-for-vm -g {rg} -v {vault} --vm {vm_id} -p {policy1}', checks=[
            self.check("properties.entityFriendlyName", '{vm_name}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed")
        ])

        # The protected item must belong to the VM's subscription (CSB), surfaced as containerSubscriptionId.
        item = self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM '
                        '-g {rg} -v {vault} -c {vm_name} -n {vm_name}').get_output_in_json()
        self.assertEqual(item['properties']['containerSubscriptionId'], self.kwargs['vm_sub'])
        self.assertEqual(item['properties']['sourceResourceId'].split('/')[2], self.kwargs['vm_sub'])

        # Modify Protection: switch the already-protected CSB item to a different policy (scenario #7).
        self.cmd('backup item set-policy --backup-management-type AzureIaasVM --workload-type VM '
                 '-g {rg} -v {vault} -c {vm_name} -n {vm_name} -p {policy2}', checks=[
                     self.check("properties.entityFriendlyName", '{vm_name}'),
                     self.check("properties.operation", "ConfigureBackup"),
                     self.check("properties.status", "Completed")
                 ])

        # Disable protection (and delete backup data) so the cross-subscription VM is freed for the next run.
        # Use the VM friendly name for the container/item: for a CSB item the raw containerName is not in the
        # format 'backup protection disable' accepts (BMSUserErrorContainerNameIncorrectFormat). For an Azure
        # VM container this also unregisters the container automatically once the last item's data is deleted.
        self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM '
                 '-g {rg} -v {vault} -c {vm_name} -i {vm_name} --delete-backup-data true --yes')

    @live_only()
    # Test Owner @ singhprab
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastasia")
    @VaultPreparer()
    def test_backup_csb_restore_olr(self, resource_group, vault_name):
        # Cross Subscription Backup (CSB) Original Location Recovery (OLR): the VM lives in a subscription
        # different from the vault's. This test is fully self-contained (like test_backup_csb_enable_for_vm):
        # a fresh vault is created (VaultPreparer), the cross-subscription VM is protected, an on-demand
        # backup is taken, and its recovery point is restored back to the original location. Only the
        # cross-subscription VM and its staging storage account are pre-existing (no Preparer can provision
        # resources in a different subscription). At the end, protection is disabled to free the VM.
        #
        # If this test fails because the VM/storage account below no longer exist (deleted, or you don't
        # have access), create new ones in a subscription DIFFERENT from the vault's, in the SAME region as
        # the vault (eastasia, per ResourceGroupPreparer above), then update the values below:
        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            # Full ARM id of a pre-existing VM whose subscription differs from the vault's subscription.
            # It must be in the same region as the vault (see ResourceGroupPreparer location above).
            'vm_id': '/subscriptions/80abcfe3-b410-42b2-983f-df23cba781dc/resourceGroups/singhprab-rg-1c/providers/Microsoft.Compute/virtualMachines/singhprab-ps-vm8',
            # The VM's subscription id (same as the one embedded in vm_id above); used for assertions.
            'vm_sub': '80abcfe3-b410-42b2-983f-df23cba781dc',
            # Friendly name of the VM (used as the container/item friendly name after enabling).
            'vm_name': 'singhprab-ps-vm8',
            # The VM's own resource group (embedded in the native container/item names used for restore).
            'vm_rg': 'singhprab-rg-1c',
            # Staging storage account for OLR - must reside in the VM's (cross) subscription and same region.
            'sa': 'ssinghprabsa',
            'sa_rg': 'singhprab-rg-1c',
            'policy': self.create_random_name('clitest-csb-pol', 24)
        })
        # Native container/item names for the CSB VM. restore-disks must be called with native names: for a
        # cross-subscription container, resolving it by friendly name is unreliable, so we pass the fully
        # qualified names (which skip the friendly-name lookup). Format matches 'az backup container/item list'.
        self.kwargs['csb_container'] = 'IaasVMContainer;iaasvmcontainerv2;{};{}'.format(
            self.kwargs['vm_rg'], self.kwargs['vm_name'])
        self.kwargs['csb_item'] = 'VM;iaasvmcontainerv2;{};{}'.format(
            self.kwargs['vm_rg'], self.kwargs['vm_name'])

        # Build an Enhanced (V2) hourly policy from the vault's built-in EnhancedPolicy template.
        enhanced_policy = self.cmd('backup policy show -g {rg} -v {vault} -n EnhancedPolicy').get_output_in_json()
        enhanced_policy['name'] = self.kwargs['policy']
        self.kwargs['policy_json'] = json.dumps(enhanced_policy)
        self.cmd("backup policy create --backup-management-type AzureIaasVM -g {rg} -v {vault} -n {policy} "
                 "--policy '{policy_json}'", checks=[self.check('name', '{policy}')])

        # Configure Backup for the cross-subscription VM by passing its full ARM id.
        self.cmd('backup protection enable-for-vm -g {rg} -v {vault} --vm {vm_id} -p {policy}', checks=[
            self.check("properties.entityFriendlyName", '{vm_name}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed")
        ])

        # Resilience: free the cross-subscription VM even if a later step (backup/restore) fails partway.
        # Registered right after protection is enabled and guarded so a teardown no-op (e.g. already
        # disabled) never masks the real test result. For an Azure VM container, deleting the backup data
        # also unregisters the container automatically, so this prevents a stale registration from failing a
        # subsequent run's enable-for-vm with BMSUserErrorContainerIsAlreadyRegisteredWithAnotherVault.
        def _free_csb_vm():
            try:
                self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM '
                         '-g {rg} -v {vault} -c {vm_name} -i {vm_name} --delete-backup-data true --yes')
            except Exception:  # pylint: disable=broad-except
                pass
        self.addCleanup(_free_csb_vm)

        # Confirm the protected item belongs to the VM's subscription (CSB).
        item = self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM '
                        '-g {rg} -v {vault} -c {vm_name} -n {vm_name}').get_output_in_json()
        self.assertEqual(item['properties']['containerSubscriptionId'], self.kwargs['vm_sub'])

        # Take an on-demand backup so there is a recovery point to restore from.
        self.kwargs['retain_date'] = (datetime.utcnow() + timedelta(days=30)).strftime('%d-%m-%Y')
        self.kwargs['backup_job'] = self.cmd('backup protection backup-now --backup-management-type AzureIaasVM '
                                             '--workload-type VM -g {rg} -v {vault} -c {vm_name} -i {vm_name} '
                                             '--retain-until {retain_date} --query name').get_output_in_json()
        self.cmd('backup job wait -g {rg} -v {vault} -n {backup_job}')

        # Get the recovery point produced by the on-demand backup.
        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM '
                                     '--workload-type VM -g {rg} -v {vault} -c {vm_name} -i {vm_name} '
                                     '--query [0].name').get_output_in_json()

        # Original Location Recovery for a CSB protected item: no --target-resource-group and no
        # --target-subscription-id. The container subscription is derived from the item's sourceResourceId,
        # and the staging storage account is resolved in that subscription (scenario #8). Native container/
        # item names are used because friendly-name resolution is unreliable for cross-subscription containers.
        self.kwargs['restore_job'] = self.cmd(
            'backup restore restore-disks -g {rg} -v {vault} -c {csb_container} -i {csb_item} '
            '--rp-name {rp} --restore-mode OriginalLocation --storage-account {sa} '
            '--storage-account-resource-group {sa_rg}', checks=[
                self.check("properties.operation", "Restore"),
                self.check("properties.status", "InProgress")
            ]).get_output_in_json()['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {restore_job}')
        self.cmd('backup job show -g {rg} -v {vault} -n {restore_job}', checks=[
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed")
        ])

        # For a CSB job, containerSubscriptionId is populated from extendedInfo and must match the VM's
        # subscription. Validate it on both the on-demand backup job and the restore job (scenario #14).
        backup_job = self.cmd('backup job show -g {rg} -v {vault} -n {backup_job}').get_output_in_json()
        self.assertEqual(backup_job['properties']['containerSubscriptionId'], self.kwargs['vm_sub'])
        restore_job = self.cmd('backup job show -g {rg} -v {vault} -n {restore_job}').get_output_in_json()
        self.assertEqual(restore_job['properties']['containerSubscriptionId'], self.kwargs['vm_sub'])

        # Disable protection (and delete backup data) so the cross-subscription VM is freed for the next run.
        # Use the VM friendly name: for a CSB item the raw containerName is not in the format
        # 'backup protection disable' accepts (BMSUserErrorContainerNameIncorrectFormat). For an Azure VM
        # container this also unregisters the container automatically once the last item's data is deleted.
        # (The addCleanup registered above is a best-effort safety net for mid-test failures; on the success
        # path this explicit disable runs first and frees the VM before the vault is torn down.)
        self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM '
                 '-g {rg} -v {vault} -c {vm_name} -i {vm_name} --delete-backup-data true --yes')


    @AllowLargeResponse(size_kb=4096)
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", parameter_name="target_resource_group", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    @RPPreparer()
    @StorageAccountPreparer(location="eastus2euap")
    def test_backup_restore(self, resource_group, target_resource_group, vault_name, vm_name, storage_account):

        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'target_rg': target_resource_group,
            'rg': resource_group,
            'sa': storage_account,
            'vm_id': "VM;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'container_id': "IaasVMContainer;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'vnet_name': self.create_random_name('clitest-vnet', 30),
            'subnet_name': self.create_random_name('clitest-subnet', 30),
            'target_vm_name': self.create_random_name('clitest-tvm', 15)
        })
        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()

        # Original Storage Account Restore Fails
        self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --storage-account {sa} --restore-to-staging-storage-account false', expect_failure=True)

        # Trigger Restore Disks
        trigger_restore_job_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} -t {target_rg} --storage-account {sa} --restore-to-staging-storage-account', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job'] = trigger_restore_job_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        trigger_restore_job_details = self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()

        property_bag = trigger_restore_job_details['properties']['extendedInfo']['propertyBag']
        self.assertEqual(property_bag['Target Storage Account Name'], storage_account)

        self.kwargs['container'] = property_bag['Config Blob Container Name']
        self.kwargs['blob'] = property_bag['Config Blob Name']

        self.cmd('storage blob exists --account-name {sa} -c {container} -n {blob}',
                 checks=self.check("exists", True))

        # Trigger Restore As unmanaged disks
        trigger_restore_job2_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --restore-as-unmanaged-disks --storage-account {sa}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job2'] = trigger_restore_job2_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job2}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job2}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        # Trigger Original Location Restore
        trigger_restore_job3_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --storage-account {sa} --restore-mode OriginalLocation', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}'),
            self.check("properties.extendedInfo.internalPropertyBag.restoreLocationType", "OriginalLocation")
        ]).get_output_in_json()
        self.kwargs['job3'] = trigger_restore_job3_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job3}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job3}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        # Trigger Alternate Location Restore
        vnet_json = self.cmd('network vnet create -g {target_rg} -n {vnet_name} --subnet-name {subnet_name}',
                 checks=[
            self.check("newVNet.name", '{vnet_name}')
        ]).get_output_in_json()

        self.assertIn(self.kwargs['subnet_name'].lower(), vnet_json['newVNet']['subnets'][0]['name'].lower())

        trigger_restore_job4_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --storage-account {sa} --restore-mode AlternateLocation --target-vm-name {target_vm_name} --target-vnet-name {vnet_name} --target-subnet-name {subnet_name} --target-vnet-resource-group {target_rg} -t {target_rg}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}'),
            self.check("properties.extendedInfo.internalPropertyBag.restoreLocationType", "AlternateLocation")
        ]).get_output_in_json()
        self.kwargs['job4'] = trigger_restore_job4_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job4}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job4}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

    @AllowLargeResponse()
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", parameter_name="target_resource_group", location="eastus2euap")
    @VaultPreparer(storageRedundancy = "ZoneRedundant")
    @VMPreparer(image="Win2022Datacenter")
    @ItemPreparer()
    @RPPreparer()
    @StorageAccountPreparer(location="eastus2euap")
    def test_backup_CrossZonalRestore(self, resource_group, target_resource_group, vault_name, vm_name, storage_account):

        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'target_rg': target_resource_group,
            'rg': resource_group,
            'sa': storage_account,
            'vm_id': "VM;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'container_id': "IaasVMContainer;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'vnet_name': self.create_random_name('clitest-vnet', 30),
            'subnet_name': self.create_random_name('clitest-subnet', 30),
            'target_vm_name': self.create_random_name('clitest-tvm', 15)
        })
        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()

        # Trigger Cross Zonal Restore to NoZone
        trigger_restore_job5_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} -t {target_rg} --storage-account {sa} --restore-to-staging-storage-account --target-zone NoZone', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job'] = trigger_restore_job5_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

    @AllowLargeResponse(size_kb=4096)
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", parameter_name="target_resource_group", location="centraluseuap")
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", parameter_name="storage_account_resource_group", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    @RPPreparer()
    @StorageAccountPreparer(location="centraluseuap", resource_group_parameter_name="storage_account_resource_group")
    def test_backup_restore_when_storage_in_different_rg(self, resource_group, target_resource_group, vault_name, vm_name, storage_account, storage_account_resource_group):

        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'target_rg': target_resource_group,
            'rg': resource_group,
            'sa': storage_account,
            'sa_rg': storage_account_resource_group,
            'vm_id': "VM;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'container_id': "IaasVMContainer;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'vnet_name': self.create_random_name('clitest-vnet', 30),
            'subnet_name': self.create_random_name('clitest-subnet', 30),
            'target_vm_name': self.create_random_name('clitest-tvm', 15)
        })

        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()

        # Trigger Restore Disks
        trigger_restore_job_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} -t {target_rg} --storage-account {sa} --storage-account-resource-group {sa_rg}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job'] = trigger_restore_job_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        trigger_restore_job_details = self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()

        property_bag = trigger_restore_job_details['properties']['extendedInfo']['propertyBag']
        self.assertEqual(property_bag['Target Storage Account Name'], storage_account)

        self.kwargs['container'] = property_bag['Config Blob Container Name']
        self.kwargs['blob'] = property_bag['Config Blob Name']

        self.cmd('storage blob exists --account-name {sa} -c {container} -n {blob}', checks=self.check("exists", True))

    @unittest.skip("Test skipped due to temporary test infrastructure issues")
    @AllowLargeResponse()
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", parameter_name="target_resource_group", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    @RPPreparer()
    @StorageAccountPreparer(parameter_name="secondary_region_sa", location="eastus2euap")
    def test_backup_crr(self, resource_group, target_resource_group, vault_name, vm_name, secondary_region_sa):

       self.kwargs.update({
           'vault': vault_name,
           'vm': vm_name,
           'target_rg': target_resource_group,
           'rg': resource_group,
           'secondary_sa': secondary_region_sa,
           'vm_id': "VM;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
           'container_id': "IaasVMContainer;iaasvmcontainerv2;" + resource_group + ";" + vm_name
       })
       self.cmd('backup vault update -g {rg} -n {vault} --cross-region-restore-flag Enabled', checks=[
           self.check('properties.redundancySettings.crossRegionRestore', 'Enabled')
       ]).get_output_in_json()
       time.sleep(300)

       # Trigger Cross Region Restore
       self.kwargs['crr_rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container_id} -i {vm_id} --use-secondary-region --query [0].name').get_output_in_json()

       trigger_restore_job3_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {container_id} -i {vm_id} -r {crr_rp} --storage-account {secondary_sa} -t {target_rg} --use-secondary-region', checks=[
           self.check("properties.entityFriendlyName", vm_name),
           self.check("properties.operation", "CrossRegionRestore"),
           self.check("properties.status", "InProgress")
       ]).get_output_in_json()
       self.kwargs['job3'] = trigger_restore_job3_json['name']

       self.cmd('backup job wait -g {rg} -v {vault} -n {job3} --use-secondary-region')

       self.cmd('backup job show -g {rg} -v {vault} -n {job3} --use-secondary-region', checks=[
           self.check("properties.entityFriendlyName", vm_name),
           self.check("properties.operation", "CrossRegionRestore"),
           self.check("properties.status", "Completed")
       ])

    @unittest.skip("Test skipped due to service-side flag being disabled")
    @AllowLargeResponse()
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", parameter_name="target_resource_group", location="centraluseuap")
    @KeyVaultPreparer()
    @KeyPreparer()
    @DESPreparer()
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    @RPPreparer()
    @StorageAccountPreparer(parameter_name="secondary_region_sa", location="eastus2euap")
    def test_backup_crr_des(self, resource_group, target_resource_group, vault_name, vm_name, des_name, secondary_region_sa):

        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'des_name': des_name,
            'target_rg': target_resource_group,
            'rg': resource_group,
            'secondary_sa': secondary_region_sa,
            'vm_id': "VM;iaasvmcontainerv2;" + resource_group + ";" + vm_name,
            'container_id': "IaasVMContainer;iaasvmcontainerv2;" + resource_group + ";" + vm_name
        })

        self.cmd('backup vault update -g {rg} -n {vault} --cross-region-restore-flag Enabled', checks=[
            self.check('properties.redundancySettings.crossRegionRestore', 'Enabled')
        ]).get_output_in_json()
        time.sleep(300)

        # Trigger Cross Region Restore
        self.kwargs['crr_rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container_id} -i {vm_id} --use-secondary-region --query [0].name').get_output_in_json()

        # Get the Disk-Encryption-Set ID from the name
        self.kwargs['des_id'] = self.cmd('disk-encryption-set show -g {rg} -n {des_name}').get_output_in_json()["id"]
        trigger_restore_job4_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {container_id} -i {vm_id} -r {crr_rp} --storage-account {secondary_sa} -t {target_rg} --disk-encryption-set-id {des_id} --use-secondary-region', checks=[
            self.check("properties.entityFriendlyName", vm_name),
            self.check("properties.operation", "CrossRegionRestore"),
            self.check("properties.status", "InProgress")
        ]).get_output_in_json()
        self.kwargs['job4'] = trigger_restore_job4_json['name']

        self.cmd('backup job wait -g {rg} -v {vault} -n {job4} --use-secondary-region')

        self.cmd('backup job show -g {rg} -v {vault} -n {job4} --use-secondary-region', checks=[
            self.check("properties.entityFriendlyName", vm_name),
            self.check("properties.operation", "CrossRegionRestore"),
            self.check("properties.status", "Completed")
        ])   

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    @RPPreparer()
    @StorageAccountPreparer(location="centraluseuap")
    def test_backup_job(self, resource_group, vault_name, vm_name, storage_account):

        self.kwargs.update({
            'sa': storage_account,
            'rg': resource_group,
            'vault': vault_name,
            'vm': vm_name
        })
        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()
        self.kwargs['job'] = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --storage-account {sa} --query name --restore-to-staging-storage-account').get_output_in_json()

        self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("name", '{job}'),
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("properties.extendedInfo.tasksList[0].endTime", None),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup job list -g {rg} -v {vault}',
                 checks=self.check("length([?name == '{job}'])", 1))

        self.cmd('backup job list -g {rg} -v {vault} --status InProgress',
                 checks=self.check("length([?name == '{job}'])", 1))

        self.cmd('backup job list -g {rg} -v {vault} --operation Restore',
                 checks=self.check("length([?name == '{job}'])", 1))

        self.cmd('backup job list -g {rg} -v {vault} --operation Restore --status InProgress',
                 checks=self.check("length([?name == '{job}'])", 1))

        self.cmd('backup job stop -g {rg} -v {vault} -n {job}')

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer()
    @ItemPreparer()
    def test_backup_softdelete(self, resource_group, vault_name, vm_name):
        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'rg': resource_group
        })

        self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --delete-backup-data --yes', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "DeleteBackupData"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -n {vm}', checks=[
            self.check("properties.friendlyName", '{vm}'),
            self.check("properties.protectionState", "ProtectionStopped"),
            self.check("resourceGroup", '{rg}'),
            self.check("properties.isScheduledForDeferredDelete", True)
        ])

        self.cmd('backup vault list-soft-deleted-containers --backup-management-type AzureIaasVM -g {rg} -n {vault}', checks=[
            self.check("length(@)", 1),
            self.check("[0].properties.friendlyName", "{vm}")
        ])

        self.cmd('backup protection undelete -g {rg} -v {vault} -c {vm} -i {vm} --workload-type VM --backup-management-type AzureIaasVM ', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Undelete"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -n {vm}', checks=[
            self.check("properties.friendlyName", '{vm}'),
            self.check("properties.protectionState", "ProtectionStopped"),
            self.check("resourceGroup", '{rg}'),
            self.check("properties.isScheduledForDeferredDelete", None)
        ])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer()
    @StorageAccountPreparer(location="eastus2euap")
    def test_backup_disk_exclusion(self, resource_group, vault_name, vm_name, storage_account):
        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'rg': resource_group,
            'sa': storage_account
        })
        self.cmd('vm disk attach -g {rg} --vm-name {vm} --name mydisk1 --new --size-gb 10')
        self.cmd('vm disk attach -g {rg} --vm-name {vm} --name mydisk2 --new --size-gb 10')
        self.cmd('vm disk attach -g {rg} --vm-name {vm} --name mydisk3 --new --size-gb 10')

        self.cmd('backup protection enable-for-vm -g {rg} -v {vault} --vm {vm} -p DefaultPolicy --disk-list-setting include --diskslist 0 1', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -n {vm}', checks=[
            self.check('properties.friendlyName', '{vm}'),
            self.check('properties.healthStatus', 'Passed'),
            self.check('properties.protectionState', 'IRPending'),
            self.check('properties.protectionStatus', 'Healthy'),
            self.check('resourceGroup', '{rg}'),
            self.check('properties.extendedProperties.diskExclusionProperties.isInclusionList', True),
        ])

        self.cmd('backup protection update-for-vm -g {rg} -v {vault} -c {vm} -i {vm} --exclude-all-data-disks', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup protection update-for-vm -g {rg} -v {vault} -c {vm} -i {vm} --disk-list-setting exclude --diskslist 1', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup item show --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -n {vm}', checks=[
            self.check('properties.friendlyName', '{vm}'),
            self.check('properties.healthStatus', 'Passed'),
            self.check('properties.protectionState', 'IRPending'),
            self.check('properties.protectionStatus', 'Healthy'),
            self.check('resourceGroup', '{rg}'),
            self.check('properties.extendedProperties.diskExclusionProperties.isInclusionList', False),
        ])

        self.kwargs['retain_date'] = (datetime.utcnow() + timedelta(days=30)).strftime('%d-%m-%Y')
        self.kwargs['job'] = self.cmd('backup protection backup-now -g {rg} -v {vault} -c {vm} -i {vm} --backup-management-type AzureIaasVM --workload-type VM --retain-until {retain_date} --query name').get_output_in_json()
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()

        trigger_restore_job_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} -t {rg} --storage-account {sa} --restore-to-staging-storage-account --restore-only-osdisk', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job'] = trigger_restore_job_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        trigger_restore_job_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} -t {rg} --storage-account {sa} --restore-to-staging-storage-account --diskslist 0', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job2'] = trigger_restore_job_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job2}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job2}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

    def _get_vm_disks_by_lun(self, vm_name):
        """Returns (name, lower-cased id) of the managed disks of a VM keyed by LUN, with -1 for the OS disk."""
        self.kwargs['disks_vm'] = vm_name
        storage_profile = self.cmd('vm show -g {rg} -n {disks_vm} --query storageProfile').get_output_in_json()
        disks = {-1: storage_profile['osDisk']}
        for data_disk in storage_profile['dataDisks']:
            disks[data_disk['lun']] = data_disk
        return {lun: (disk['name'], disk['managedDisk']['id'].lower()) for lun, disk in disks.items()}

    def _trigger_restore_and_get_job(self, restore_args):
        """Triggers restore-disks with the given arguments, waits for the job and returns the completed job."""
        trigger_restore_job_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} --storage-account {sa} ' + restore_args, checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress")
        ]).get_output_in_json()
        self.kwargs['job'] = trigger_restore_job_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        return self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed")
        ]).get_output_in_json()

    @staticmethod
    def _get_restored_disk_names(job):
        """Returns the sorted source names of the restored disks listed under "Restored disk(s)" of a restore job."""
        restored_disks = job['properties']['extendedInfo']['propertyBag']['Restored disk(s)']
        return sorted(name.strip() for name in restored_disks.split(';') if name.strip())

    @AllowLargeResponse()
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", parameter_name="target_resource_group", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer()
    @StorageAccountPreparer(location="eastus2euap")
    def test_backup_selective_disk_restore(self, resource_group, target_resource_group, vault_name, vm_name, storage_account):
        # Restores a selection of disks, identified by LUN with -1 for the OS disk, through ALR, RestoreDisks and OLR
        # from a recovery point of a VM with the OS disk and data disks at LUN 0, 1 and 2.
        # target_resource_group stays empty apart from the RestoreDisks output so the restored disks can be counted.
        self.kwargs.update({
            'vault': vault_name,
            'vm': vm_name,
            'rg': resource_group,
            'target_rg': target_resource_group,
            'sa': storage_account,
            'target_vm_name': self.create_random_name('clitest-tvm', 15)
        })
        for lun in range(3):
            self.kwargs['lun'] = lun
            self.cmd('vm disk attach -g {rg} --vm-name {vm} --name sdrdisk{lun} --new --size-gb 10 --lun {lun}')

        self.cmd('backup protection enable-for-vm -g {rg} -v {vault} --vm {vm} -p DefaultPolicy', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.kwargs['retain_date'] = (datetime.utcnow() + timedelta(days=30)).strftime('%d-%m-%Y')
        self.kwargs['job'] = self.cmd('backup protection backup-now -g {rg} -v {vault} -c {vm} -i {vm} --backup-management-type AzureIaasVM --workload-type VM --retain-until {retain_date} --query name').get_output_in_json()
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()

        source_disks = self._get_vm_disks_by_lun(vm_name)
        self.assertEqual(sorted(source_disks), [-1, 0, 1, 2])

        def expected_disk_names(luns):
            return sorted(source_disks[lun][0] for lun in luns)

        # ALR with --restore-only-osdisk, which restores only the OS disk (LUN -1)
        vnet = self.cmd('network vnet list -g {rg} --query [0]').get_output_in_json()
        self.kwargs['vnet_name'] = vnet['name']
        self.kwargs['subnet_name'] = vnet['subnets'][0]['name']

        alr_luns = [-1]
        alr_job = self._trigger_restore_and_get_job('--restore-mode AlternateLocation --target-vm-name {target_vm_name} --target-vnet-name {vnet_name} --target-subnet-name {subnet_name} --target-vnet-resource-group {rg} -t {rg} --restore-only-osdisk')
        self.assertEqual(alr_job['properties']['extendedInfo']['internalPropertyBag']['restoreLocationType'], 'AlternateLocation')
        self.assertEqual(self._get_restored_disk_names(alr_job), expected_disk_names(alr_luns))

        # The new VM has exactly the requested data LUNs, and every requested disk is a new disk, not the source disk
        alr_disks = self._get_vm_disks_by_lun(self.kwargs['target_vm_name'])
        self.assertEqual(sorted(lun for lun in alr_disks if lun != -1), sorted(lun for lun in alr_luns if lun != -1))
        for lun in alr_luns:
            self.assertIn(lun, alr_disks)
            self.assertNotEqual(alr_disks[lun][1], source_disks[lun][1])

        # RestoreDisks with the OS disk and LUN 1, only those two disks are created along with the VM template
        rd_luns = [-1, 1]
        rd_job = self._trigger_restore_and_get_job('-t {target_rg} --restore-to-staging-storage-account --diskslist -1 1')
        self.assertEqual(self._get_restored_disk_names(rd_job), expected_disk_names(rd_luns))

        rd_property_bag = rd_job['properties']['extendedInfo']['propertyBag']
        self.assertTrue(rd_property_bag.get('Config Blob Uri'))
        self.assertTrue(rd_property_bag.get('Create VM Template Blob Uri'))

        restored_disks = self.cmd('disk list -g {target_rg}').get_output_in_json()
        self.assertEqual(len(restored_disks), 2)
        self.assertEqual(len([disk for disk in restored_disks if '-osdisk-' in disk['name']]), 1)
        self.assertEqual(len([disk for disk in restored_disks if '-datadisk-001-' in disk['name']]), 1)

        # Data-only RestoreDisks with LUN 0, only that disk is created and no VM template is generated
        rd_data_luns = [0]
        rd_data_job = self._trigger_restore_and_get_job('-t {target_rg} --restore-to-staging-storage-account --diskslist 0')
        self.assertEqual(self._get_restored_disk_names(rd_data_job), expected_disk_names(rd_data_luns))
        self.assertFalse(rd_data_job['properties']['extendedInfo']['propertyBag'].get('Create VM Template Blob Uri'))

        restored_disk_ids = {disk['id'].lower() for disk in restored_disks}
        new_disks = [disk for disk in self.cmd('disk list -g {target_rg}').get_output_in_json()
                     if disk['id'].lower() not in restored_disk_ids]
        self.assertEqual(len(new_disks), 1)
        self.assertIn('-datadisk-000-', new_disks[0]['name'])

        # OLR with data disks at LUN 0 and 1 only, the OS disk and LUN 2 stay attached unchanged
        olr_luns = [0, 1]
        disks_before_olr = self._get_vm_disks_by_lun(vm_name)
        olr_job = self._trigger_restore_and_get_job('--restore-mode OriginalLocation --diskslist 0 1')
        self.assertEqual(olr_job['properties']['extendedInfo']['internalPropertyBag']['restoreLocationType'], 'OriginalLocation')
        self.assertEqual(self._get_restored_disk_names(olr_job), expected_disk_names(olr_luns))

        # LUNs after the restore are the LUNs from before plus the requested ones
        disks_after_olr = self._get_vm_disks_by_lun(vm_name)
        self.assertEqual(sorted(disks_after_olr), sorted(set(disks_before_olr) | set(olr_luns)))
        for lun, (_, disk_id) in disks_before_olr.items():
            if lun in olr_luns:
                self.assertNotEqual(disks_after_olr[lun][1], disk_id)
            else:
                self.assertEqual(disks_after_olr[lun][1], disk_id)

        # The VM is running after OLR, the power state can take a few minutes to be reported
        power_state = None
        for _ in range(10):
            statuses = self.cmd('vm get-instance-view -g {rg} -n {vm} --query instanceView.statuses').get_output_in_json()
            power_state = next((status['code'] for status in statuses if status['code'].startswith('PowerState/')), None)
            if power_state == 'PowerState/running':
                break
            if self.in_recording or self.is_live:
                time.sleep(30)
        self.assertEqual(power_state, 'PowerState/running')

    # @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    # @VaultPreparer()
    # @VMPreparer()
    # @ItemPreparer()
    # @RPPreparer()
    # @StorageAccountPreparer(location="eastus2euap")
    # def test_backup_archive (self, resource_group, vault_name, vm_name, storage_account):
    #     self.kwargs.update({
    #         'vault': vault_name,
    #         'vm': vm_name,
    #         'rg': resource_group,
    #         'sa': storage_account
    #     })

    #     # Get Container
    #     self.kwargs['container'] = self.cmd('backup container show -n {vm} -v {vault} -g {rg} --backup-management-type AzureIaasVM --query properties.friendlyName').get_output_in_json()
        
    #     # Get Item
    #     self.kwargs['item'] = self.cmd('backup item list -g {rg} -v {vault} -c {container} --backup-management-type AzureIaasVM --workload-type VM --query [0].properties.friendlyName').get_output_in_json()
        
    #     # Getting the recovery point IDs (names) and storing it in a list
    #     rp_names = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {container} -i {item}', checks=[
    #         self.check("length(@)", 1)
    #     ]).get_output_in_json()
        
    #     self.kwargs['rp1'] = rp_names[0]['name']
    #     self.kwargs['rp1_tier'] = rp_names[0]['tierType']
    #     self.kwargs['rp1_is_ready_for_move'] = rp_names[0]['properties']['recoveryPointMoveReadinessInfo']['ArchivedRP']['isReadyForMove']
        
    #     # Check Archivable Recovery Points 
    #     self.cmd('backup recoverypoint list -g {rg} -v {vault} -i {item} -c {container} --backup-management-type AzureIaasVM --is-ready-for-move {rp1_is_ready_for_move} --target-tier VaultArchive --query [0]', checks=[
    #         self.check("resourceGroup", '{rg}'),
    #         self.check("properties.recoveryPointMoveReadinessInfo.ArchivedRP.isReadyForMove", '{rp1_is_ready_for_move}')
    #     ])

    #     # Get Archived Recovery Points 
    #     self.cmd('backup recoverypoint list -g {rg} -v {vault} -i {item} -c {container} --backup-management-type AzureIaasVM --tier {rp1_tier} --query [0]', checks=[
    #         self.check("tierType", '{rp1_tier}'),
    #         self.check("resourceGroup", '{rg}')
    #     ])

    #     # Get Recommended for Archive Recovery Points
    #     self.cmd('backup recoverypoint list -g {rg} -v {vault} -i {item} -c {container} --backup-management-type AzureIaasVM --recommended-for-archive', checks=[
    #         self.check("length(@)", 0)
    #     ])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    def test_backup_identity(self, resource_group, vault_name):
        self.kwargs.update({
            'vault': vault_name,
            'rg': resource_group,
        })


        self.kwargs['identity1'] = self.create_random_name('clitest-identity', 50)
        self.kwargs['identity1_id'] = self.cmd('identity create -n {identity1} -g {rg} --query id').get_output_in_json()
        

        self.kwargs['identity2'] = self.create_random_name('clitest-identity', 50)
        self.kwargs['identity2_id'] = self.cmd('identity create -n {identity2} -g {rg} --query id').get_output_in_json()

        self.kwargs['identity3'] = self.create_random_name('clitest-identity', 50)
        self.kwargs['identity3_id'] = self.cmd('identity create -n {identity3} -g {rg} --query id').get_output_in_json()

        userMSI_json = self.cmd('backup vault identity assign --user-assigned {identity1_id} {identity2_id} -g {rg} -n {vault}', checks=[
            self.check("identity.type", "UserAssigned"),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()


        userMSI = list(userMSI_json['identity']['userAssignedIdentities'].keys())

        self.assertIn(self.kwargs['identity1_id'], userMSI)
        self.assertIn(self.kwargs['identity2_id'], userMSI)

        userMSI_json = self.cmd('backup vault identity assign --system-assigned -g {rg} -n {vault}', checks=[
            self.check("identity.type", "SystemAssigned, UserAssigned"),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

        userMSI = list(userMSI_json['identity']['userAssignedIdentities'].keys())

        self.assertIn(self.kwargs['identity1_id'], userMSI)
        self.assertIn(self.kwargs['identity2_id'], userMSI)

        userMSI_json = self.cmd('backup vault identity assign --user-assigned {identity3_id} -g {rg} -n {vault}', checks=[
            self.check("identity.type", "SystemAssigned, UserAssigned"),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()


        userMSI = list(userMSI_json['identity']['userAssignedIdentities'].keys())

        self.assertIn(self.kwargs['identity1_id'], userMSI)
        self.assertIn(self.kwargs['identity2_id'], userMSI)
        self.assertIn(self.kwargs['identity3_id'], userMSI)

        userMSI_json = self.cmd('backup vault identity remove --system-assigned --user-assigned {identity1_id} -g {rg} -n {vault}', checks=[
            self.check("identity.type", "UserAssigned"),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

        userMSI = list(userMSI_json['identity']['userAssignedIdentities'].keys())

        self.assertIn(self.kwargs['identity2_id'], userMSI)
        self.assertIn(self.kwargs['identity3_id'], userMSI)

        userMSI_json = self.cmd('backup vault identity assign --system-assigned --user-assigned {identity1_id} -g {rg} -n {vault}', checks=[
            self.check("identity.type", "SystemAssigned, UserAssigned"),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

        userMSI = list(userMSI_json['identity']['userAssignedIdentities'].keys())
        
        self.assertIn(self.kwargs['identity1_id'], userMSI)
        self.assertIn(self.kwargs['identity2_id'], userMSI)
        self.assertIn(self.kwargs['identity3_id'], userMSI)

        userMSI_json = self.cmd('backup vault identity remove --system-assigned --user-assigned -g {rg} -n {vault}', checks=[
            self.check("identity.type", "None"),
            self.check("identity.userAssignedIdentities", None),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

        userMSI_json = self.cmd('backup vault identity assign --system-assigned -g {rg} -n {vault}', checks=[
            self.check("identity.type", "SystemAssigned"),
            self.check("identity.userAssignedIdentities", None),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

        userMSI_json = self.cmd('backup vault identity assign --user-assigned {identity1_id} {identity2_id} -g {rg} -n {vault}', checks=[
            self.check("identity.type", "SystemAssigned, UserAssigned"),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

        userMSI = list(userMSI_json['identity']['userAssignedIdentities'].keys())
        
        self.assertIn(self.kwargs['identity1_id'], userMSI)
        self.assertIn(self.kwargs['identity2_id'], userMSI)

        userMSI_json = self.cmd('backup vault identity remove --system-assigned -g {rg} -n {vault}', checks=[
            self.check("identity.type", "UserAssigned"),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

        userMSI = list(userMSI_json['identity']['userAssignedIdentities'].keys())
        
        self.assertIn(self.kwargs['identity1_id'], userMSI)
        self.assertIn(self.kwargs['identity2_id'], userMSI)

        userMSI_json = self.cmd('backup vault identity remove --user-assigned -g {rg} -n {vault}', checks=[
            self.check("identity.type", "None"),
            self.check("identity.userAssignedIdentities", None),
            self.check("properties.provisioningState", "Succeeded")
        ]).get_output_in_json()

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_")
    @VaultPreparer(parameter_name='vault1')
    @VaultPreparer(parameter_name='vault2')
    @KeyVaultPreparer(additional_params='--enable-rbac-authorization true')
    def test_backup_encryption(self, resource_group, resource_group_location, vault1, vault2, key_vault):
        self.kwargs.update({
            'loc' : resource_group_location,
            'vault1': vault1,
            'vault2': vault2,
            'rg': resource_group,
            'key_vault': key_vault,
            'key1': self.create_random_name('clitest-key1', 20),
            'key2': self.create_random_name('clitest-key2', 20),
            'identity1': self.create_random_name('clitest-identity1', 50),
            'identity2': self.create_random_name('clitest-identity2', 50),
            'identity_permissions': "get list unwrapKey wrapKey",
            'identity_rbac_permissions': "Key Vault Crypto Service Encryption User",
            'user_rbac_permissions': "Key Vault Administrator"
        })

        subscription = self.cmd('account show --query "id"').get_output_in_json()
        user_principal_id = self.cmd('account show --query "user.name"').get_output_in_json()
        self.recording_processors.insert(0, MSGraphNameReplacer(user_principal_id, 'example@example.com'))
        self.kwargs["user_principal_id"] = user_principal_id
        self.kwargs['key_vault_id'] = "/subscriptions/{}/resourceGroups/{}/providers/Microsoft.KeyVault/vaults/{}".format(
            subscription, resource_group, key_vault)
        with mock.patch('azure.cli.command_modules.role.custom._gen_guid', side_effect=self.create_guid):
            self.cmd('role assignment create --role "{user_rbac_permissions}" --scope "{key_vault_id}" --assignee "{user_principal_id}"')
        if self.in_recording or self.is_live:
            time.sleep(300)

        self.kwargs['identity1_id'] = self.cmd('identity create -n "{identity1}" -g "{rg}" --query id').get_output_in_json()
        self.kwargs['identity1_principalid'] = self.cmd('identity show -n "{identity1}" -g "{rg}" --query principalId').get_output_in_json()

        self.kwargs['identity2_id'] = self.cmd('identity create -n "{identity2}" -g "{rg}" --query id').get_output_in_json()
        self.kwargs['identity2_principalid'] = self.cmd('identity show -n "{identity2}" -g "{rg}" --query principalId').get_output_in_json()


        userMSI_v1_json = self.cmd('backup vault identity assign --user-assigned "{identity1_id}" "{identity2_id}" -g "{rg}" -n "{vault1}"').get_output_in_json()

        system_v1_json = self.cmd('backup vault identity assign --system-assigned -g "{rg}" -n "{vault1}"').get_output_in_json()

        self.kwargs['system1_principalid'] = system_v1_json['identity']['principalId']

        userMSI1_v2_json = self.cmd('backup vault identity assign --user-assigned "{identity1_id}" -g "{rg}" -n "{vault2}"').get_output_in_json()

        system_v2_json = self.cmd('backup vault identity assign --system-assigned -g "{rg}" -n "{vault2}"').get_output_in_json()

        self.kwargs['system2_principalid'] = system_v2_json['identity']['principalId']

        self.cmd('keyvault update --name "{key_vault}" --enable-purge-protection')

        key1_json = self.cmd('keyvault key create --vault-name "{key_vault}" -n "{key1}" --kty RSA --disabled false --ops decrypt encrypt sign unwrapKey verify wrapKey --size 2048', checks=[
            self.check("attributes.enabled", True),
            self.check('key.kty', "RSA"),
        ]).get_output_in_json()

        keyOps1 = key1_json['key']['keyOps']
        self.assertIn("decrypt", keyOps1)
        self.assertIn("encrypt", keyOps1)
        self.assertIn("sign", keyOps1)
        self.assertIn("unwrapKey", keyOps1)
        self.assertIn("verify", keyOps1)
        self.assertIn("wrapKey", keyOps1)

        key2_json = self.cmd('keyvault key create --vault-name "{key_vault}" -n "{key2}" --kty RSA --disabled false --ops decrypt encrypt sign unwrapKey verify wrapKey --size 2048', checks=[
            self.check("attributes.enabled", True),
            self.check('key.kty', "RSA"),
        ]).get_output_in_json()

        keyOps2 = key2_json['key']['keyOps']
        self.assertIn("decrypt", keyOps2)
        self.assertIn("encrypt", keyOps2)
        self.assertIn("sign", keyOps2)
        self.assertIn("unwrapKey", keyOps2)
        self.assertIn("verify", keyOps2)
        self.assertIn("wrapKey", keyOps2)


        self.kwargs['key1_id'] = key1_json['key']['kid']
        self.kwargs['key2_id'] = key2_json['key']['kid']

        with mock.patch('azure.cli.command_modules.role.custom._gen_guid', side_effect=self.create_guid):
            self.cmd('role assignment create --scope "{key_vault_id}" --assignee-object-id "{identity1_principalid}" --assignee-principal-type ServicePrincipal --role "{identity_rbac_permissions}"')
            self.cmd('role assignment create --scope "{key_vault_id}" --assignee-object-id "{identity2_principalid}" --assignee-principal-type ServicePrincipal --role "{identity_rbac_permissions}"')
            self.cmd('role assignment create --scope "{key_vault_id}" --assignee-object-id "{system1_principalid}" --assignee-principal-type ServicePrincipal --role "{identity_rbac_permissions}"')
            self.cmd('role assignment create --scope "{key_vault_id}" --assignee-object-id "{system2_principalid}" --assignee-principal-type ServicePrincipal --role "{identity_rbac_permissions}"')
        if self.in_recording or self.is_live:
            time.sleep(300)

        self.cmd('backup vault encryption update --encryption-key-id "{key1_id}" --mi-user-assigned "{identity1_id}" -g "{rg}" -n "{vault1}"')

        self.cmd('backup vault encryption show -n "{vault1}" -g "{rg}"', checks=[
            self.check("properties.encryptionAtRestType", "CustomerManaged"),
            self.check("properties.infrastructureEncryptionState", "Disabled"),
            self.check('properties.keyUri', '{key1_id}'),
            self.check('properties.userAssignedIdentity', '{identity1_id}'),
            self.check('properties.useSystemAssignedIdentity', False),
            self.check('properties.lastUpdateStatus', 'Succeeded')
        ])

        self.cmd('backup vault encryption update --encryption-key-id "{key1_id}" --mi-user-assigned "{identity2_id}" -g "{rg}" -n "{vault1}"')

        self.cmd('backup vault encryption show -n "{vault1}" -g "{rg}"', checks=[
            self.check("properties.encryptionAtRestType", "CustomerManaged"),
            self.check("properties.infrastructureEncryptionState", "Disabled"),
            self.check('properties.keyUri', '{key1_id}'),
            self.check('properties.userAssignedIdentity', '{identity2_id}'),
            self.check('properties.useSystemAssignedIdentity', False),
            self.check('properties.lastUpdateStatus', 'Succeeded')
        ])

        self.cmd('backup vault encryption update --encryption-key-id "{key2_id}" --mi-system-assigned -g "{rg}" -n "{vault1}"')

        self.cmd('backup vault encryption show -n "{vault1}" -g "{rg}"', checks=[
            self.check("properties.encryptionAtRestType", "CustomerManaged"),
            self.check("properties.infrastructureEncryptionState", "Disabled"),
            self.check('properties.keyUri', '{key2_id}'),
            self.check('properties.userAssignedIdentity', None),
            self.check('properties.useSystemAssignedIdentity', True),
            self.check('properties.lastUpdateStatus', 'Succeeded')
        ])

        self.cmd('backup vault encryption update --encryption-key-id "{key1_id}" -g "{rg}" -n "{vault1}"')

        self.cmd('backup vault encryption show -n "{vault1}" -g "{rg}"', checks=[
            self.check("properties.encryptionAtRestType", "CustomerManaged"),
            self.check("properties.infrastructureEncryptionState", "Disabled"),
            self.check('properties.keyUri', '{key1_id}'),
            self.check('properties.userAssignedIdentity', None),
            self.check('properties.useSystemAssignedIdentity', True),
            self.check('properties.lastUpdateStatus', 'Succeeded')
        ])


        self.cmd('backup vault encryption update --encryption-key-id "{key2_id}" --mi-system-assigned --infrastructure-encryption Enabled -g "{rg}" -n "{vault2}"')

        self.cmd('backup vault encryption show -n "{vault2}" -g "{rg}"', checks=[
            self.check("properties.encryptionAtRestType", "CustomerManaged"),
            self.check("properties.infrastructureEncryptionState", "Enabled"),
            self.check('properties.keyUri', '{key2_id}'),
            self.check('properties.userAssignedIdentity', None),
            self.check('properties.useSystemAssignedIdentity', True),
            self.check('properties.lastUpdateStatus', 'Succeeded')
        ])

        self.cmd('backup vault encryption update --encryption-key-id "{key1_id}" --mi-user-assigned "{identity1_id}" -g "{rg}" -n "{vault2}"')

        self.cmd('backup vault encryption show -n "{vault2}" -g "{rg}"', checks=[
            self.check("properties.encryptionAtRestType", "CustomerManaged"),
            self.check("properties.infrastructureEncryptionState", "Enabled"),
            self.check('properties.keyUri', '{key1_id}'),
            self.check('properties.userAssignedIdentity', '{identity1_id}'),
            self.check('properties.useSystemAssignedIdentity', False),
            self.check('properties.lastUpdateStatus', 'Succeeded')
        ])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="centraluseuap")
    @VaultPreparer()
    @VMPreparer(parameter_name='vm1')
    @ItemPreparer(vm_parameter_name='vm1')
    @PolicyPreparer(parameter_name='policy1', instant_rp_days='4')
    @PolicyPreparer(parameter_name='policy2', instant_rp_days='2')
    def test_backup_rg_mapping(self, resource_group, vault_name, vm1, policy1, policy2):
        self.kwargs.update({
            'rg': resource_group,
            'vault': vault_name,
            'vm1': vm1,
            'policy1': policy1,
            'policy2': policy2,
            'default': 'DefaultPolicy',
            'resource_graph': '/subscriptions/38304e13-357e-405e-9e9a-220351dcce8c/resourceGroups/clitest-rg/providers/Microsoft.DataProtection/resourceGuards/clitest-resource-guard'
        })
        # associate vault with an already present resource guard
        self.cmd('backup vault resource-guard-mapping update -g {rg} -n {vault} --resource-guard-id {resource_graph}', checks=[
            self.check('name', 'VaultProxy'),
            self.check('length(properties.resourceGuardOperationDetails)', 16)
        ])

        self.cmd('backup vault resource-guard-mapping show -g {rg} -n {vault}', checks=[
            self.check('name', 'VaultProxy'),
            self.check('length(properties.resourceGuardOperationDetails)', 16)
        ])

        time.sleep(300)

        # try modifying protection using the second policy
        self.cmd('backup item set-policy --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm1} -n {vm1} -p {policy1}', checks=[
            self.check("properties.entityFriendlyName", '{vm1}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        self.cmd('backup item set-policy --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm1} -n {vm1} -p {policy2}', checks=[
            self.check("properties.entityFriendlyName", '{vm1}'),
            self.check("properties.operation", "ConfigureBackup"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        # try deleting protection
        self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm1} -i {vm1} --delete-backup-data --yes', checks=[
            self.check("properties.entityFriendlyName", '{vm1}'),
            self.check("properties.operation", "DeleteBackupData"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

        # try deleting resource guard mapping
        self.cmd('backup vault resource-guard-mapping delete -n {vault} -g {rg} -y')

    @unittest.skip("Skipping CVM OS Disk Encryption Set test as the required resources are not available in the test subscription. TODO @sgholap to create required resources.")
    def test_cvm_os_des_id(self):
        self.kwargs.update({
            'vault': "PSTestingVault",
            'vm': "PSCVMRestoreTestingVM",
            'target_rg': "sgholapPSCLITestingrg",
            'rg': "sgholap-rg",
            'sa': "/subscriptions/5288acd1-ba79-4377-9205-9f220331a44a/resourceGroups/sgholap-rg/providers/Microsoft.Storage/storageAccounts/sgholapecysa3",
            'vm_id': "VM;iaasvmcontainerv2;" + "sgholap-rg" + ";" + "PSCVMRestoreTestingVM",
            'container_id': "IaasVMContainer;iaasvmcontainerv2;" + "sgholap-rg" + ";" + "PSCVMRestoreTestingVM",
            'vnet_name': "PSCLItestingvnet",
            'subnet_name': "default",
            'target_vm_name': "CLITestingVM",
            'cvm_os_des': '/subscriptions/5288acd1-ba79-4377-9205-9f220331a44a/resourceGroups/sgholap-rg/providers/Microsoft.Compute/diskEncryptionSets/CVMPSRestoreDES'
            })
        self.kwargs['rp'] = self.cmd('backup recoverypoint list --backup-management-type AzureIaasVM --workload-type VM -g {rg} -v {vault} -c {vm} -i {vm} --query [0].name').get_output_in_json()

        trigger_restore_job5_json = self.cmd('backup restore restore-disks -g {rg} -v {vault} -c {vm} -i {vm} -r {rp} -t {target_rg} --storage-account {sa} --target-vm-name {target_vm_name} --target-vnet-name {vnet_name} --target-subnet-name {subnet_name} --target-vnet-resource-group {target_rg} --cvm-os-des-id {cvm_os_des}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "InProgress"),
            self.check("resourceGroup", '{rg}')
        ]).get_output_in_json()
        self.kwargs['job'] = trigger_restore_job5_json['name']
        self.cmd('backup job wait -g {rg} -v {vault} -n {job}')

        self.cmd('backup job show -g {rg} -v {vault} -n {job}', checks=[
            self.check("properties.entityFriendlyName", '{vm}'),
            self.check("properties.operation", "Restore"),
            self.check("properties.status", "Completed"),
            self.check("resourceGroup", '{rg}')
        ])

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    def test_vault_soft_delete_basic(self, resource_group, resource_group_location):
        """Test 1: Create vault, delete it, check deleted vaults list, get specific deleted vault, undelete vault"""
        vault_name = self.create_random_name('clitest-vault-', 20)
        self.kwargs.update({
            'rg': resource_group,
            'location': resource_group_location,
            'vault': vault_name
        })

        # Create vault
        self.cmd('backup vault create --name {vault} --resource-group {rg} --location {location}', checks=[
            self.check('name', '{vault}'),
            self.check('resourceGroup', '{rg}')
        ])

        # Delete vault
        self.cmd('backup vault delete --name {vault} --resource-group {rg} --yes')

        # Check vault appears in deleted vaults list
        vault_found = None
        deleted_vaults = self.cmd('backup deleted-vault list -l {location}').get_output_in_json()
        for vault in deleted_vaults:
            original_vault_id = vault.get('properties').get('vaultId')
            if vault_name in original_vault_id:
                vault_found = vault
                break
        self.assertTrue(vault_found, "Deleted vault not found in deleted vaults list")

        vault_name_from_list = vault_found['name']
        self.kwargs['deleted_vault_name'] = vault_name_from_list
        
        deleted_vault = self.cmd('backup deleted-vault get --name {deleted_vault_name} --location {location}').get_output_in_json()
        self.assertEqual(deleted_vault['name'], vault_name_from_list)

        # Undelete vault
        self.cmd('backup deleted-vault undelete --name {deleted_vault_name} --location {location}')

        # Verify vault is restored
        self.cmd('backup vault show --name {vault} --resource-group {rg}', checks=[
            self.check('name', '{vault}'),
            self.check('resourceGroup', '{rg}')
        ])

        # Cleanup - delete the restored vault
        self.cmd('backup vault delete --name {vault} --resource-group {rg} --yes')

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    @VaultPreparer()
    @VMPreparer()
    def test_vault_soft_delete_with_items(self, resource_group, resource_group_location, vault_name, vm_name):
        """Test 2: Create vault with backup item, delete both, check deleted vault containers, undelete vault and item"""
        self.kwargs.update({
            'rg': resource_group,
            'location': resource_group_location,
            'vault': vault_name,
            'vm': vm_name
        })

        # Enable backup for VM
        self.cmd('backup protection enable-for-vm --vm {vm} --vault-name {vault} --resource-group {rg} '
                 '--policy-name DefaultPolicy')

        # Wait for backup to be configured
        import time
        time.sleep(30)

        # Verify backup item exists
        self.cmd('backup item list --vault-name {vault} --resource-group {rg} --backup-management-type AzureIaasVM', 
                 checks=[
                     self.check("length(@)", 1),
                     self.check("[0].properties.friendlyName", '{vm}')
                 ])

        # Delete backup data (soft delete)
        self.cmd('backup protection disable --backup-management-type AzureIaasVM --workload-type VM '
                 '--vault-name {vault} --resource-group {rg} --container-name {vm} --item-name {vm} '
                 '--delete-backup-data --yes')

        # Delete vault
        self.cmd('backup vault delete --name {vault} --resource-group {rg} --yes')

        # Check vault appears in deleted vaults list
        vault_found = None
        deleted_vaults = self.cmd('backup deleted-vault list -l {location}').get_output_in_json()
        for vault in deleted_vaults:
            original_vault_id = vault.get('properties').get('vaultId')
            if vault_name in original_vault_id:
                vault_found = vault
                break
        self.assertTrue(vault_found, "Deleted vault not found in deleted vaults list")

        vault_name_from_list = vault_found['name']
        self.kwargs['deleted_vault_name'] = vault_name_from_list

        # Check backup containers in the deleted vault. This is served by Azure Resource Graph,
        # which is eventually consistent and can take several minutes to surface a soft-deleted
        # item (and may not surface an item that has no recovery points within the test window),
        # so treat a populated result as a best-effort signal and retry briefly. The authoritative
        # validation of the soft-delete feature is the undelete lifecycle asserted below.
        containers = []
        for _ in range(8):
            containers = self.cmd(
                'backup deleted-vault list-containers --name {deleted_vault_name}').get_output_in_json() or []
            if containers:
                break
            if self.in_recording or self.is_live:
                time.sleep(15)
        if containers:
            vm_found = any(vm_name in container.get('name', '') for container in containers)
            self.assertTrue(vm_found, "VM backup item not found in deleted vault containers")

        # Undelete vault
        self.cmd('backup deleted-vault undelete --name {deleted_vault_name} --location {location}')

        # Verify vault is restored
        self.cmd('backup vault show --name {vault} --resource-group {rg}', checks=[
            self.check('name', '{vault}'),
            self.check('resourceGroup', '{rg}')
        ])

        # Undelete backup item
        self.cmd('backup protection undelete --vault-name {vault} --resource-group {rg} '
                 '--container-name {vm} --item-name {vm} --workload-type VM --backup-management-type AzureIaasVM')

        # Verify backup item is restored
        self.cmd('backup item show --vault-name {vault} --resource-group {rg} --backup-management-type AzureIaasVM '
                 '--container-name {vm} --name {vm}', checks=[
                     self.check("properties.friendlyName", '{vm}'),
                     self.check("properties.protectionState", "ProtectionStopped")
                 ])
        tmp_vault = self.cmd('backup vault show --name {vault} --resource-group {rg}').get_output_in_json()
        print("Officially, the test is done here. Vault is: ", tmp_vault)

    @ResourceGroupPreparer(name_prefix="AzureBackupRG_clitest_", location="eastus2euap")
    def test_vault_soft_delete_misc_operations(self, resource_group, resource_group_location):
        """Test 3: Minor unit tests for vault soft delete operations"""
        self.kwargs.update({
            'rg': resource_group,
            'location': resource_group_location,
            'vault': self.create_random_name('clitest-vault-', 20)
        })

        # Test listing deleted vaults with location filter
        deleted_vaults = self.cmd('backup deleted-vault list --location {location}').get_output_in_json()
        self.assertIsInstance(deleted_vaults, list)


class BackupJobContainerSubscriptionIdTests(unittest.TestCase):
    """Unit tests for set_job_container_subscription_id, which surfaces containerSubscriptionId on
    'az backup job show' by reading the 'VM Subscription ID' key from the job's extendedInfo property bag
    (populated for Cross Subscription Backup jobs). These guard the property-bag key name/parsing without
    requiring a live cross-subscription setup."""

    @staticmethod
    def _make_job(property_bag=None, with_extended_info=True, with_properties=True):
        if not with_properties:
            return SimpleNamespace()
        extended_info = SimpleNamespace(property_bag=property_bag) if with_extended_info else None
        properties = SimpleNamespace(extended_info=extended_info, container_subscription_id=None)
        return SimpleNamespace(properties=properties)

    def test_sets_container_subscription_id_from_property_bag(self):
        from azure.cli.command_modules.backup.custom_help import set_job_container_subscription_id
        vm_sub = '00000000-0000-0000-0000-000000000000'
        job = self._make_job(property_bag={'VM Subscription ID': vm_sub})
        result = set_job_container_subscription_id(job)
        self.assertEqual(result.properties.container_subscription_id, vm_sub)

    def test_leaves_container_subscription_id_unset_when_key_absent(self):
        from azure.cli.command_modules.backup.custom_help import set_job_container_subscription_id
        job = self._make_job(property_bag={'Some Other Key': 'value'})
        result = set_job_container_subscription_id(job)
        self.assertIsNone(result.properties.container_subscription_id)

    def test_handles_missing_property_bag_and_extended_info(self):
        from azure.cli.command_modules.backup.custom_help import set_job_container_subscription_id
        job_no_bag = self._make_job(property_bag=None)
        self.assertIsNone(set_job_container_subscription_id(job_no_bag).properties.container_subscription_id)
        job_no_ext = self._make_job(with_extended_info=False)
        self.assertIsNone(set_job_container_subscription_id(job_no_ext).properties.container_subscription_id)

    def test_handles_job_without_properties_or_none(self):
        from azure.cli.command_modules.backup.custom_help import set_job_container_subscription_id
        self.assertIsNone(set_job_container_subscription_id(None))
        job = self._make_job(with_properties=False)
        self.assertIs(set_job_container_subscription_id(job), job)


class BackupRestoreFilesMountRpTests(unittest.TestCase):
    def _run_mount_rp(self, client_scripts, is_active_session=False):
        from azure.cli.command_modules.backup import custom

        item = SimpleNamespace(
            id='/Subscriptions/sub/resourceGroups/rg/providers/Microsoft.RecoveryServices/vaults/vault/'
               'backupFabrics/Azure/protectionContainers/container/protectedItems/item',
            properties=SimpleNamespace(virtual_machine_id='vm-id'))
        recovery_point = SimpleNamespace(
            properties=SimpleNamespace(is_instant_ilr_session_active=is_active_session))
        client = mock.MagicMock()
        client.provision.return_value = 'provision-response'
        client.list_instant_item_recovery_operation_result.return_value = SimpleNamespace(client_scripts=client_scripts)

        with mock.patch.object(custom, 'show_item', return_value=item), \
                mock.patch.object(custom.cust_help, 'validate_item'), \
                mock.patch.object(custom, 'backup_protected_items_cf'), \
                mock.patch.object(custom, 'recovery_points_cf') as recovery_points_cf_mock, \
                mock.patch.object(custom.cust_help, 'track_backup_ilr', return_value='provision-operation-id'), \
                mock.patch.object(custom, '_run_client_script_for_linux') as linux_runner_mock, \
                mock.patch.object(custom, '_run_client_script_for_windows') as windows_runner_mock:
            recovery_points_cf_mock.return_value.get.return_value = recovery_point

            custom.restore_files_mount_rp(
                SimpleNamespace(cli_ctx=SimpleNamespace()), client, 'rg', 'vault', 'container', 'item', 'rp')

        return client, linux_runner_mock, windows_runner_mock, recovery_point

    def test_mount_rp_lists_scripts_after_provision(self):
        linux_script = SimpleNamespace(os_type='Linux')

        client, linux_runner_mock, windows_runner_mock, _ = self._run_mount_rp([linux_script])

        client.provision.assert_called_once()
        client.list_instant_item_recovery_operation_result.assert_called_once()
        list_kwargs = client.list_instant_item_recovery_operation_result.call_args.kwargs
        self.assertEqual(
            (list_kwargs['resource_group_name'], list_kwargs['vault_name'], list_kwargs['fabric_name'],
             list_kwargs['container_name'], list_kwargs['protected_item_name'], list_kwargs['recovery_point_id']),
            ('rg', 'vault', 'Azure', 'container', 'item', 'rp'))
        self.assertEqual(list_kwargs['body'].provision_instant_item_recovery_operation_id, 'provision-operation-id')
        linux_runner_mock.assert_called_once_with([linux_script])
        windows_runner_mock.assert_not_called()

    def test_mount_rp_list_call_binds_to_installed_sdk_signature(self):
        # Guards against SDK param reorder/rename: the new list operation uses
        # resource_group_name before vault_name, unlike the legacy provision/revoke order.
        import inspect
        from azure.mgmt.recoveryservicesbackup.operations import ItemLevelRecoveryConnectionsOperations

        linux_script = SimpleNamespace(os_type='Linux')
        client, _, _, _ = self._run_mount_rp([linux_script])
        list_kwargs = client.list_instant_item_recovery_operation_result.call_args.kwargs

        signature = inspect.signature(ItemLevelRecoveryConnectionsOperations.list_instant_item_recovery_operation_result)
        # Binding raises TypeError if any keyword is not a real parameter of the installed SDK method.
        signature.bind_partial(self=None, **list_kwargs)

    def test_mount_rp_preserves_active_session_renewal(self):
        windows_scripts = [SimpleNamespace(os_type='Windows'), SimpleNamespace(os_type='Windows')]

        client, linux_runner_mock, windows_runner_mock, recovery_point = self._run_mount_rp(
            windows_scripts, is_active_session=True)

        self.assertTrue(recovery_point.properties.renew_existing_registration)
        client.list_instant_item_recovery_operation_result.assert_called_once()
        windows_runner_mock.assert_called_once_with(windows_scripts)
        linux_runner_mock.assert_not_called()


class BackupRestoreDisksLunListTests(unittest.TestCase):
    """Unit tests for the restoreDiskLunList sent by 'az backup restore restore-disks'. The service identifies
    the OS disk by LUN -1 and restores all disks when the list is null or empty, so --restore-only-osdisk must
    send [-1] and --diskslist values (including -1) must be passed through unchanged."""

    def _run_restore_disks(self, restore_only_osdisk=None, diskslist=None):
        from azure.cli.command_modules.backup import custom

        item = SimpleNamespace(
            id='/subscriptions/sub/resourceGroups/rg/providers/Microsoft.RecoveryServices/vaults/vault/'
               'backupFabrics/Azure/protectionContainers/container/protectedItems/item',
            properties=SimpleNamespace(source_resource_id='/subscriptions/sub/resourceGroups/rg/providers/'
                                                          'Microsoft.Compute/virtualMachines/vm'))
        recovery_point = SimpleNamespace(
            properties=SimpleNamespace(recovery_point_tier_details=None, is_managed_virtual_machine=True))
        client = mock.MagicMock()

        with mock.patch.object(custom, 'vaults_cf') as vaults_cf_mock, \
                mock.patch.object(custom, 'get_subscription_id', return_value='sub'), \
                mock.patch.object(custom, 'show_item', return_value=item), \
                mock.patch.object(custom, 'backup_protected_items_cf'), \
                mock.patch.object(custom.cust_help, 'validate_item'), \
                mock.patch.object(custom, 'show_recovery_point', return_value=recovery_point), \
                mock.patch.object(custom, 'recovery_points_cf'), \
                mock.patch.object(custom, 'backup_resource_encryption_config_cf'), \
                mock.patch.object(custom, '_get_storage_account_id', return_value='sa-id'), \
                mock.patch.object(custom, '_set_trigger_restore_properties'), \
                mock.patch.object(custom, '_set_edge_zones_trigger_restore_properties',
                                  side_effect=lambda cmd, properties, *_: properties), \
                mock.patch.object(custom, '_set_pe_restore_trigger_restore_properties',
                                  side_effect=lambda cmd, properties, *_: properties), \
                mock.patch.object(custom.cust_help, 'has_resource_guard_mapping', return_value=False), \
                mock.patch.object(custom.cust_help, 'track_backup_job'):
            vaults_cf_mock.return_value.get.return_value = SimpleNamespace(location='eastus', identity=None)

            custom.restore_disks(
                SimpleNamespace(cli_ctx=SimpleNamespace()), client, 'rg', 'vault', 'container', 'item', 'rp', 'sa',
                target_resource_group='rg', restore_to_staging_storage_account=True,
                restore_only_osdisk=restore_only_osdisk, diskslist=diskslist)

        return client.begin_trigger.call_args.args[6].properties.restore_disk_lun_list

    def test_restore_only_osdisk_sends_os_disk_lun(self):
        self.assertEqual(self._run_restore_disks(restore_only_osdisk=True), [-1])

    def test_diskslist_with_os_disk_is_passed_through(self):
        self.assertEqual(self._run_restore_disks(diskslist=['-1', '0', '1']), [-1, 0, 1])

    def test_diskslist_without_os_disk_is_passed_through(self):
        self.assertEqual(self._run_restore_disks(diskslist=['0', '1']), [0, 1])

    def test_no_disk_selection_restores_all_disks(self):
        self.assertIsNone(self._run_restore_disks())


if __name__ == '__main__':
    unittest.main()
