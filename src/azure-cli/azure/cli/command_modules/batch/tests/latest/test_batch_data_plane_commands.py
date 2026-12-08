# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import datetime
import tempfile
import time

from azure.cli.testsdk import ScenarioTest, ResourceGroupPreparer, StorageAccountPreparer
from knack.util import CLIError
from .batch_preparers import BatchAccountPreparer, BatchScenarioMixin
from .batch_request_matcher import register_batch_body_matcher

from .recording_processors import BatchAccountKeyReplacer, BatchNodeLogsContainerUrlReplacer, StorageSASReplacer

# A throwaway public key for a node user. The tests never sign in to a node, and the private key wasn't kept.
SSH_PUBLIC_KEY = ('ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQDaLeWWjQ9W+5w3JBou+VDGsVn2YL2NxRTxCOZBKt4IzSKw2GCxqDjG940n'
                  'zFdmAfOJZK8DMvWeTbEzqTJ9F25CfmTdv8nrkrT2FzTcoAJjcMMwWq11e63mvXS0x99N3qOtQuPGA94xTiF2Mf5Pp/xGYNPL'
                  'Lmkv2iNXrkWJ0yrsV2y2zoq0HNR36s0yV0zGYqdT0aqAxXEVoO8tTlT/oCyJRqWyU2cA2mki19bi+wvSCwuaV4ipNLlfZhmV'
                  'XyP/BdYKOWTrqRnYWJc3IhacoodfuDwRjQYxmWBePQTWC4zRFXt9ZXTCgLVH8UlD9QVsNi4QnsxVyNRsk48zvFc2UGy7')


class BatchDataPlaneScenarioTests(BatchScenarioMixin, ScenarioTest):

    def __init__(self, method_name):
        super().__init__(method_name, recording_processors=[
            BatchAccountKeyReplacer(),
            StorageSASReplacer(),
            BatchNodeLogsContainerUrlReplacer()
        ])
        register_batch_body_matcher(self.vcr)

    def _get_test_data_file(self, filename):
        filepath = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'data', filename)
        self.assertTrue(os.path.isfile(filepath), 'File {} does not exist.'.format(filepath))
        return filepath

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_pool_cmd(
            self,
            resource_group,
            batch_account_name):
        endpoint = self.get_account_endpoint(
            batch_account_name,
            resource_group).replace("https://", "")
        key = self.get_account_key(
            batch_account_name,
            resource_group)

        self.kwargs.update({
            'p_id': 'xplatCreatedPool',
            'c_file': self._get_test_data_file('batchCreatePool.json'),
            'u_file': self._get_test_data_file('batchUpdatePool.json'),
            'acc_n': batch_account_name,
            'acc_k': key,
            'acc_u': endpoint
        })
        self.batch_cmd('batch pool create --json-file "{c_file}"')
        result = self.batch_cmd('batch pool create --id pool_image1 --vm-size Standard_DS1_v2 '
                                '--image a:b:c --node-agent-sku-id "batch.node.windows amd64"',
                                expect_failure=True)

        result = self.batch_cmd('batch pool create --id pool_image1 --vm-size Standard_DS1_v2 '
                                '--image /subscriptions/11111111-1111-1111-1111-111111111111'
                                '/resourceGroups/test_rg/providers/Microsoft.Compute/images/custom_image '
                                '--node-agent-sku-id "batch.node.windows amd64"',
                                expect_failure=True)

        result = self.batch_cmd('batch pool create --id pool_image1 --vm-size Standard_DS1_v2 '
                                '--image canonical:0001-com-ubuntu-server-jammy:22_04-lts --node-agent-sku-id "batch.node.ubuntu 22.04" '
                                '--disk-encryption-targets "TemporaryDisk"')

        self.wait_for_pool_steady("pool_image1")

        result = self.batch_cmd('batch pool show --pool-id {p_id}').assert_with_checks([
            self.check('allocationState', 'steady'),
            self.check('id', 'xplatCreatedPool'),
            self.check('startTask.commandLine', "cmd /c echo test"),
            self.check('startTask.userIdentity.autoUser.elevationLevel', "admin")])

        target = result.get_output_in_json()['currentLowPriorityNodes']
        self.batch_cmd('batch pool resize --pool-id {p_id} --target-dedicated-nodes 0 --target-low-priority-nodes 3 --resize-timeout PT0H20M')
        self.batch_cmd('batch pool show --pool-id {p_id}').assert_with_checks([
            self.check('allocationState', 'resizing'),
            self.check('targetLowPriorityNodes', 3),
            self.check('id', 'xplatCreatedPool')])

        self.batch_cmd('batch pool resize --pool-id {p_id} --abort')

        self.wait_for_pool_steady("xplatCreatedPool")

        self.batch_cmd('batch pool node-counts list').assert_with_checks([
            self.check('length(@)', 2),
            self.check('[1].poolId', 'xplatCreatedPool')])

        self.batch_cmd('batch pool show --pool-id {p_id}').assert_with_checks([
            self.check('allocationState', 'steady'),
            self.check('id', 'xplatCreatedPool'),
            self.check('currentLowPriorityNodes', target),
            self.check('targetLowPriorityNodes', 3),
            self.check('metadata', None)])

        # Set a property which will be cleared by the subsequent reset command
        self.batch_cmd('batch pool set --pool-id {p_id} --metadata foo=bar')
        self.batch_cmd('batch pool show --pool-id {p_id}').assert_with_checks([
            self.check('id', 'xplatCreatedPool'),
            self.check('length(metadata)', 1),
            self.check('metadata[0].name', 'foo'),
            self.check('metadata[0].value', 'bar')])

        self.batch_cmd('batch pool reset --pool-id {p_id} --json-file "{u_file}"').assert_with_checks([
            self.check('allocationState', 'steady'),
            self.check('id', 'xplatCreatedPool'),
            self.check('startTask.commandLine', "cmd /c echo updated"),
            self.check('metadata', None)])

        self.batch_cmd('batch pool reset --pool-id {p_id} --start-task-command-line hostname '
                       '--start-task-resource-files hello.txt=https://contoso.net/hello.txt --metadata a=b c=d').assert_with_checks([
                           self.check('allocationState', 'steady'),
                           self.check('id', 'xplatCreatedPool'),
                           self.check('startTask.commandLine', "hostname"),
                           self.check('length(metadata)', 2),
                           self.check('metadata[0].name', 'a'),
                           self.check('metadata[1].value', 'd')])

        # test that deprecated --target-communication for pool reset
        with self.assertRaises(SystemExit):
            self.batch_cmd('batch pool reset --pool-id {p_id} --target-communication classic')

        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_pool_trustedLaunch_cmd(
            self,
            resource_group,
            batch_account_name):
        endpoint = self.get_account_endpoint(
            batch_account_name,
            resource_group).replace("https://", "")
        key = self.get_account_key(
            batch_account_name,
            resource_group)

        self.kwargs.update({
            'p_id': 'xplatCreatedPool',
            'acc_n': batch_account_name,
            'acc_k': key,
            'acc_u': endpoint
        })

        self.batch_cmd('batch pool create --id {p_id} --vm-size "standard_d2s_v3" '
                        '--image "canonical:0001-com-ubuntu-server-jammy:22_04-lts-gen2" '
                        '--node-agent-sku-id "batch.node.ubuntu 22.04" '
                        '--target-dedicated-nodes 2 '
                        '--security-type "TrustedLaunch" '
                        '--encryption-at-host true '
                        '--enable-secure-boot true '
                        '--enable-vtpm true')

        res = self.batch_cmd('batch pool show --pool-id {p_id}').get_output_in_json()

        self.assertTrue(res['virtualMachineConfiguration']['securityProfile']['securityType'])
        self.assertTrue(res['virtualMachineConfiguration']['securityProfile']['encryptionAtHost'])
        self.assertTrue(res['virtualMachineConfiguration']['securityProfile']['uefiSettings']['secureBootEnabled'])
        self.assertTrue(res['virtualMachineConfiguration']['securityProfile']['uefiSettings']['vTpmEnabled'])

        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_pool_osDisk_cmd(
            self,
            resource_group,
            batch_account_name):
        endpoint = self.get_account_endpoint(
            batch_account_name,
            resource_group).replace("https://", "")
        key = self.get_account_key(
            batch_account_name,
            resource_group)

        self.kwargs.update({
            'p_id': 'xplatCreatedPool',
            'acc_n': batch_account_name,
            'acc_k': key,
            'acc_u': endpoint
        })

        self.batch_cmd('batch pool create --id {p_id} --vm-size "standard_d2s_v3" '
                        '--image "canonical:0001-com-ubuntu-server-focal:20_04-lts" '
                        '--node-agent-sku-id "batch.node.ubuntu 20.04" '
                        '--target-dedicated-nodes 2 '
                        '--os-disk-size 100 '
                        '--os-disk-caching ReadWrite '
                        '--placement "CacheDisk" '
                        '--storage-account-type "StandardSSD_LRS" ')

        res = self.batch_cmd('batch pool show --pool-id {p_id}').get_output_in_json()
        print(res)

        self.assertTrue(res['virtualMachineConfiguration']['nodeAgentSkuId'])
        self.assertTrue(res['virtualMachineConfiguration']['osDisk']['caching'])
        self.assertTrue(res['virtualMachineConfiguration']['osDisk']['managedDisk']['storageAccountType'])
        self.assertTrue(res['virtualMachineConfiguration']['osDisk']['diskSizeGb'])
        self.assertTrue(res['virtualMachineConfiguration']['osDisk']['ephemeralOsDiskSettings']['placement'])

        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_pool_upgradePolicy_cmd(
            self,
            resource_group,
            batch_account_name):
        endpoint = self.get_account_endpoint(
            batch_account_name,
            resource_group).replace("https://", "")
        key = self.get_account_key(
            batch_account_name,
            resource_group)

        self.kwargs.update({
            'p_id': 'xplatCreatedPool',
            'acc_n': batch_account_name,
            'acc_k': key,
            'acc_u': endpoint
        })

        self.batch_cmd('batch pool create --id {p_id} --vm-size "standard_d4s_v3" '
                        '--image "MicrosoftWindowsServer:WindowsServer:2016-datacenter-smalldisk" '
                        '--node-agent-sku-id "batch.node.windows amd64" '
                        '--policy "zonal" '
                        '--target-dedicated-nodes 2 '
                        '--upgrade-policy-mode "automatic" '
                        '--disable-auto-rollback '
                        '--enable-auto-os-upgrade '
                        '--defer-os-rolling-upgrade '
                        '--use-rolling-upgrade-policy '
                        '--enable-cross-zone-upgrade '
                        '--max-batch-instance-percent 20 '
                        '--max-unhealthy-instance-percent 20 '
                        '--max-unhealthy-upgraded-instance-percent 20 '
                        '--pause-time-between-batches "PT0S" '
                        '--prioritize-unhealthy-instances '
                        '--rollback-failed-instances-on-policy-breach ')

        res = self.batch_cmd('batch pool show --pool-id {p_id}').get_output_in_json()
        print(res)

        self.assertTrue(res['upgradePolicy']['mode'])
        self.assertTrue(res['upgradePolicy']['automaticOsUpgradePolicy']['disableAutomaticRollback'])
        self.assertTrue(res['upgradePolicy']['automaticOsUpgradePolicy']['enableAutomaticOsUpgrade'])
        self.assertTrue(res['upgradePolicy']['automaticOsUpgradePolicy']['osRollingUpgradeDeferral'])
        self.assertTrue(res['upgradePolicy']['automaticOsUpgradePolicy']['useRollingUpgradePolicy'])
        self.assertTrue(res['upgradePolicy']['rollingUpgradePolicy']['enableCrossZoneUpgrade'])
        self.assertEqual(res['upgradePolicy']['rollingUpgradePolicy']['maxBatchInstancePercent'], 20)
        self.assertEqual(res['upgradePolicy']['rollingUpgradePolicy']['maxUnhealthyInstancePercent'], 20)
        self.assertEqual(res['upgradePolicy']['rollingUpgradePolicy']['maxUnhealthyUpgradedInstancePercent'], 20)
        self.assertTrue(res['upgradePolicy']['rollingUpgradePolicy']['pauseTimeBetweenBatches'], '')
        self.assertTrue(res['upgradePolicy']['rollingUpgradePolicy']['prioritizeUnhealthyInstances'])
        self.assertTrue(res['upgradePolicy']['rollingUpgradePolicy']['rollbackFailedInstancesOnPolicyBreach'])

        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_pool_enableAcceleratedNetworking_cmd(
            self,
            resource_group,
            batch_account_name):
        endpoint = self.get_account_endpoint(
            batch_account_name,
            resource_group).replace("https://", "")
        key = self.get_account_key(
            batch_account_name,
            resource_group)

        self.kwargs.update({
            'p_id': 'xplatCreatedPool',
            'acc_n': batch_account_name,
            'acc_k': key,
            'acc_u': endpoint
        })
        self.batch_cmd('batch pool create --id {p_id} --image "MicrosoftWindowsServer:WindowsServer:2016-datacenter-smalldisk"  --target-dedicated-nodes 2 --vm-size "standard_d2_v2" --node-agent-sku-id "batch.node.windows amd64" --accelerated-networking true')

        self.assertTrue(self.batch_cmd('batch pool show --pool-id {p_id}').get_output_in_json()['networkConfiguration']['enableAcceleratedNetworking'])

        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_job_conditional_requests(self, resource_group, batch_account_name):
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'p_id': 'cli-test-conditional-pool',
            'j_id': 'cli-test-job-conditional',
            # Fixed times, before the job exists and far in the future. Playback doesn't compare headers.
            'before': '2026-01-01T00:00:00Z',
            'future': '2050-01-01T00:00:00Z'
        })
        not_met = r'\(ConditionNotMet\)'

        # A pool with no nodes, so no VMs
        self.batch_cmd('batch pool create --id {p_id} --vm-size Standard_DS1_v2 '
                       '--image canonical:ubuntu-24_04-lts:server --node-agent-sku-id "batch.node.ubuntu 24.04"')
        self.batch_cmd('batch job create --id {j_id} --pool-id {p_id}')
        self.kwargs['etag'] = self.batch_cmd('batch job show --job-id {j_id}').get_output_in_json()['eTag']

        # Each kind of condition once met and once not (412). Each request sets another priority, so only the
        # requests that were done change the job.
        self.batch_cmd('batch job set --job-id {j_id} --priority 1 --if-match {etag}')
        with self.assertRaisesRegex(CLIError, not_met):
            self.batch_cmd('batch job set --job-id {j_id} --priority 2 --if-match {etag}')

        self.batch_cmd('batch job set --job-id {j_id} --priority 3 --if-none-match {etag}')
        self.kwargs['etag'] = self.batch_cmd('batch job show --job-id {j_id}').get_output_in_json()['eTag']
        with self.assertRaisesRegex(CLIError, not_met):
            self.batch_cmd('batch job set --job-id {j_id} --priority 4 --if-none-match {etag}')

        self.batch_cmd('batch job set --job-id {j_id} --priority 5 --if-modified-since {before}')
        with self.assertRaisesRegex(CLIError, not_met):
            self.batch_cmd('batch job set --job-id {j_id} --priority 6 --if-modified-since {future}')

        with self.assertRaisesRegex(CLIError, not_met):
            self.batch_cmd('batch job set --job-id {j_id} --priority 7 --if-unmodified-since {before}')
        self.batch_cmd('batch job set --job-id {j_id} --priority 8 --if-unmodified-since {future}')

        self.batch_cmd('batch job show --job-id {j_id}').assert_with_checks([
            self.check('priority', 8)])

        self.batch_cmd('batch job delete --job-id {j_id} --yes')
        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_job_list_cmd(
            self,
            resource_group,
            batch_account_name):
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'j_id': 'xplatJob',
            'js_id': 'xplatJobScheduleJobTests',
            'j_file': self._get_test_data_file('batchCreateJob.json'),
            'js_file': self._get_test_data_file('batchCreateJobScheduleForJobTests.json')
        })

        self.batch_cmd('batch job-schedule create --json-file "{js_file}"')
        self.addCleanup(lambda: self.batch_cmd('batch job-schedule delete --job-schedule-id {js_id} --yes'))

        self.batch_cmd('batch job create --json-file "{j_file}"')
        self.batch_cmd('batch job list --job-schedule-id {js_id}').assert_with_checks([
            self.check('length(@)', 1),
            self.check('[0].id', 'xplatJobScheduleJobTests:job-1')])

        result = self.batch_cmd('batch job list') \
            .assert_with_checks([self.check('length(@)', 2)]) \
            .get_output_in_json()

        self.assertTrue(any([i for i in result if i['id'] == 'xplatJobScheduleJobTests:job-1']))
        self.assertTrue(any([i for i in result if i['id'] == 'xplatJob']))

        self.batch_cmd('batch job delete --job-id {j_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_job_schedule_cmd(self, resource_group, batch_account_name):
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'p_id': 'cli-test-schedule-pool',
            'js_id': 'cli-test-job-schedule',
            # In the future, so the schedule creates no job; the service allows at most 3650 days from now. A fixed
            # value: playback compares request bodies.
            'not_until': '2036-01-01T00:00:00Z'
        })

        # A pool with no nodes, so no VMs, for the jobs the schedule would create. If the test fails, cleanups delete
        # the pool and the schedule: their IDs are fixed, so with a reused account they'd make the next run fail. A
        # run that passes deletes them itself and sends no more requests.
        passed = []
        self.batch_cmd('batch pool create --id {p_id} --vm-size Standard_DS1_v2 '
                       '--image canonical:ubuntu-24_04-lts:server --node-agent-sku-id "batch.node.ubuntu 24.04"')
        self.addCleanup(self.delete_after_failure, passed, 'batch pool delete --pool-id {p_id} --yes')

        self.batch_cmd('batch job-schedule create --id {js_id} --pool-id {p_id} --do-not-run-until {not_until} '
                       '--recurrence-interval PT6H --metadata stage=create --job-metadata source=schedule')
        self.addCleanup(self.delete_after_failure, passed,
                        'batch job-schedule delete --job-schedule-id {js_id} --yes')
        self.batch_cmd('batch job-schedule show --job-schedule-id {js_id}').assert_with_checks([
            self.check('id', '{js_id}'),
            self.check('state', 'active'),
            self.check("starts_with(schedule.doNotRunUntil, '2036-01-01T00:00:00')", True),
            self.check('schedule.recurrenceInterval', 'PT6H'),
            self.check('jobSpecification.poolInfo.poolId', '{p_id}'),
            self.check('length(metadata)', 1),
            self.check('metadata[0].name', 'stage'),
            self.check('metadata[0].value', 'create'),
            self.check('length(jobSpecification.metadata)', 1),
            self.check('jobSpecification.metadata[0].name', 'source'),
            self.check('jobSpecification.metadata[0].value', 'schedule')])

        # Only this test's schedule: the account may hold others (BatchAccountPreparer can reuse an account)
        self.batch_cmd('batch job-schedule list').assert_with_checks([
            self.check("[?id=='{js_id}'].state", ['active'])])

        # set changes only what it's given
        self.batch_cmd('batch job-schedule set --job-schedule-id {js_id} --metadata stage=set')
        self.batch_cmd('batch job-schedule show --job-schedule-id {js_id}').assert_with_checks([
            self.check('length(metadata)', 1),
            self.check('metadata[0].name', 'stage'),
            self.check('metadata[0].value', 'set'),
            self.check("starts_with(schedule.doNotRunUntil, '2036-01-01T00:00:00')", True),
            self.check('schedule.recurrenceInterval', 'PT6H'),
            self.check('jobSpecification.poolInfo.poolId', '{p_id}'),
            self.check('jobSpecification.metadata[0].value', 'schedule')])

        # reset replaces the whole schedule, so it needs the same doNotRunUntil, or the schedule would create a job
        # right away
        self.batch_cmd('batch job-schedule reset --job-schedule-id {js_id} --pool-id {p_id} '
                       '--do-not-run-until {not_until}')
        self.batch_cmd('batch job-schedule show --job-schedule-id {js_id}').assert_with_checks([
            self.check('state', 'active'),
            self.check("starts_with(schedule.doNotRunUntil, '2036-01-01T00:00:00')", True),
            self.check('schedule.recurrenceInterval', None),
            self.check('jobSpecification.poolInfo.poolId', '{p_id}'),
            self.check('length(metadata || `[]`)', 0),
            self.check('length(jobSpecification.metadata || `[]`)', 0)])

        self.batch_cmd('batch job-schedule disable --job-schedule-id {js_id}')
        self.wait_for_job_schedule_state(self.kwargs['js_id'], 'disabled')

        self.batch_cmd('batch job-schedule enable --job-schedule-id {js_id}')
        self.wait_for_job_schedule_state(self.kwargs['js_id'], 'active')

        # stop passes through terminating
        self.batch_cmd('batch job-schedule stop --job-schedule-id {js_id}')
        self.wait_for_job_schedule_state(self.kwargs['js_id'], 'completed')

        # The schedule never created a job
        self.batch_cmd('batch job list --job-schedule-id {js_id}').assert_with_checks([self.is_empty()])

        self.batch_cmd('batch job-schedule delete --job-schedule-id {js_id} --yes')
        self.wait_for_job_schedule_state(self.kwargs['js_id'], None)
        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')
        passed.append(True)

    @ResourceGroupPreparer()
    @BatchAccountPreparer(location='eastus2')
    def test_batch_task_create_cmd(self, resource_group, batch_account_name):
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'j_id': 'xplatJobForTaskTests',
            't_id': 'xplatTask',
            'j_file': self._get_test_data_file('batchCreateJobForTaskTests.json'),
            't_file': self._get_test_data_file('batchCreateTask.json'),
            'ts_file': self._get_test_data_file('batchCreateMultiTasks.json')
        })

        self.batch_cmd('batch job create --json-file "{j_file}"')
        self.addCleanup(lambda: self.batch_cmd('batch job delete --job-id {j_id} --yes'))

        self.batch_cmd('batch task create --job-id {j_id} --json-file "{t_file}"').assert_with_checks([
            self.check('id', 'xplatTask'),
            self.check('commandLine', 'cmd /c dir /s')])

        self.batch_cmd('batch task show --job-id {j_id} --task-id {t_id}').assert_with_checks([
            self.check('userIdentity.autoUser.scope', 'pool')])

        self.batch_cmd('batch task delete --job-id {j_id} --task-id {t_id} --yes')

        self.batch_cmd('batch task create --job-id {j_id} --task-id aaa'
                       ' --command-line "ping 127.0.0.1 -n 30" --max-wall-clock-time P3Y6M4DT12H30M5S').assert_with_checks([
                           self.check('id', 'aaa'),
                           self.check('commandLine', 'ping 127.0.0.1 -n 30')])

        task_result = self.batch_cmd('batch job task-counts show --job-id {j_id}').get_output_in_json()
        if self.is_live or self.in_recording or task_result["taskCounts"]["active"] == 0:
            time.sleep(10)

        task_result = self.batch_cmd('batch job task-counts show --job-id {j_id}').get_output_in_json()

        self.assertEqual(task_result["taskCounts"]["completed"], 0)
        self.assertEqual(task_result["taskCounts"]["active"], 1)
        self.assertEqual(task_result["taskSlotCounts"]["completed"], 0)
        self.assertEqual(task_result["taskSlotCounts"]["active"], 1)

        self.batch_cmd('batch task delete --job-id {j_id} --task-id aaa --yes')

        result = self.batch_cmd('batch task create --job-id {j_id} --json-file "{ts_file}"')
        result = result.get_output_in_json()
        self.assertEqual(len(result), 3)
        self.assertTrue(any([i for i in result if i['taskId'] == 'xplatTask1']))

    @ResourceGroupPreparer()
    @BatchAccountPreparer(location='eastus2')
    def test_batch_file_download_cmd(self, resource_group, batch_account_name):
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'j_id': 'xplatJobForTaskTests',
            't_id': 'xplatTask1',
            'p_id': 'xplatTestPool',
            'j_file': self._get_test_data_file('batchCreateJobForTaskTests.json'),
            'p_file': self._get_test_data_file('batchCreateTestPool.json'),
            'ts_file': self._get_test_data_file('batchCreateMultiTasks.json')
        })
        # create a pool, job and task
        self.batch_cmd('batch pool create --json-file "{p_file}"')
        try:
            self.batch_cmd('batch job create --json-file "{j_file}"')
            self.batch_cmd('batch task create --job-id {j_id} --json-file "{ts_file}"')

            # The 3 Windows nodes take several minutes to start and run their start task before the tasks run
            self.wait_for_task_complete("xplatJobForTaskTests", 3, timeout_seconds=900)

            temp_dir = self.create_temp_dir()

            # verify task file download
            task_stdout = os.path.join(temp_dir, "task_stdout.txt")
            self.kwargs.update({'task_stdout': task_stdout})
            self.batch_cmd('batch task file download --destination "{task_stdout}" --file-path stdout.txt --job-id {j_id} --task-id {t_id}')
            self.assertTrue(os.path.isfile(task_stdout), f'File {task_stdout} does not exist.')
            self.assertGreater(os.path.getsize(task_stdout), 0, f'File {task_stdout} is empty.')

            task_stdout_range = os.path.join(temp_dir, "task_stdout_range.txt")
            self.kwargs.update({'task_stdout_range': task_stdout_range})
            self.batch_cmd('batch task file download --destination "{task_stdout_range}" --file-path stdout.txt --job-id {j_id} --task-id {t_id} --start-range 1 --end-range 2')
            self.assertTrue(os.path.isfile(task_stdout_range), f'File {task_stdout_range} does not exist.')
            self.assertEqual(os.path.getsize(task_stdout_range), 2)

            self.assertGreater(os.path.getsize(task_stdout), os.path.getsize(task_stdout_range), f'File {task_stdout_range} should be smaller due to range limits.')

            # verify node file download, on a node that has run its start task (so its startup files exist)
            nodes = self.batch_cmd('batch node list --pool-id {p_id}').get_output_in_json()
            nodes = [node for node in nodes if (node.get('startTaskInfo') or {}).get('result') == 'success']
            self.assertTrue(len(nodes) > 0)
            self.kwargs.update({'node1': nodes[0]['id']})

            node_stdout = os.path.join(temp_dir, "node_stdout.txt")
            self.kwargs.update({'node_stdout': node_stdout})
            self.batch_cmd('batch node file download --destination "{node_stdout}" --file-path startup/stdout.txt --node-id {node1} --pool-id {p_id}')
            self.assertTrue(os.path.isfile(node_stdout), f'File {node_stdout} does not exist.')
            self.assertGreater(os.path.getsize(node_stdout), 0, f'File {node_stdout} is empty.')

            node_stdout_range = os.path.join(temp_dir, "node_stdout_range.txt")
            self.kwargs.update({'node_stdout_range': node_stdout_range})
            self.batch_cmd('batch node file download --destination "{node_stdout_range}" --file-path startup/stdout.txt --node-id {node1} --pool-id {p_id} --start-range 1 --end-range 2')
            self.assertTrue(os.path.isfile(node_stdout_range), f'File {node_stdout_range} does not exist.')
            self.assertEqual(os.path.getsize(node_stdout_range), 2)

            self.assertGreater(os.path.getsize(node_stdout), os.path.getsize(node_stdout_range), f'File {node_stdout_range} should be smaller due to range limits.')

            # task file list and delete
            task_files = self.batch_cmd('batch task file list --job-id {j_id} --task-id {t_id}').get_output_in_json()
            self.assertTrue({'stdout.txt', 'stderr.txt'} <= {f['name'] for f in task_files})
            self.batch_cmd('batch task file delete --job-id {j_id} --task-id {t_id} --file-path stderr.txt --yes')
            task_files = self.batch_cmd('batch task file list --job-id {j_id} --task-id {t_id}').get_output_in_json()
            self.assertIn('stdout.txt', [f['name'] for f in task_files])
            self.assertNotIn('stderr.txt', [f['name'] for f in task_files])

            # node file list and delete; Windows nodes may name the files with backslashes
            self.kwargs['startup_files'] = "startswith(name, 'startup')"
            node_files = self.batch_cmd('batch node file list --pool-id {p_id} --node-id {node1} --recursive '
                                        '--filter "{startup_files}"').get_output_in_json()
            self.assertTrue({'startup/stdout.txt', 'startup/stderr.txt'} <=
                            {f['name'].replace('\\', '/') for f in node_files})
            self.batch_cmd('batch node file delete --pool-id {p_id} --node-id {node1} --file-path startup/stderr.txt '
                           '--yes')
            node_files = self.batch_cmd('batch node file list --pool-id {p_id} --node-id {node1} --recursive '
                                        '--filter "{startup_files}"').get_output_in_json()
            self.assertIn('startup/stdout.txt', [f['name'].replace('\\', '/') for f in node_files])
            self.assertNotIn('startup/stderr.txt', [f['name'].replace('\\', '/') for f in node_files])
        finally:
            # The pool runs 3 Windows VMs. Delete it here, also when the test fails: the preparers clean up
            # before the test's cleanups run.
            self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer(location='eastus2')
    def test_batch_jobs_and_tasks(self, resource_group, batch_account_name):
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'p_id': 'xplatJobForTaskTests',
            'j_id': "cli-test-job-1",
            't_id': 'cli-test-task-1'
        })

        # test create pool using parameters
        self.batch_cmd('batch pool create --id {p_id} --vm-size Standard_DS1_v2 '
                                '--image canonical:0001-com-ubuntu-server-jammy:22_04-lts --node-agent-sku-id "batch.node.ubuntu 22.04" '
                                '--disk-encryption-targets "TemporaryDisk"')

        # test create job with missing parameters
        self.kwargs['start'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self.assertRaises(SystemExit):
            self.batch_cmd('batch job create --id {j_id} --metadata test=value '
                           '--job-manager-task-environment-settings a=b '
                           '--job-max-task-retry-count 5 ')

        # test create job
        self.batch_cmd('batch job create --id {j_id} --metadata test=value '
                       '--job-max-task-retry-count 5 '
                       '--job-manager-task-id JobManager '
                       '--job-manager-task-command-line "cmd /c set AZ_BATCH_TASK_ID" '
                       '--job-manager-task-environment-settings '
                       'CLI_TEST_VAR=CLI_TEST_VAR_VALUE --pool-id {p_id}')

        # test get job
        self.batch_cmd('batch job show --job-id {j_id}').assert_with_checks([
            self.check('onAllTasksComplete', 'noaction'),
            self.check('constraints.maxTaskRetryCount', 5),
            self.check('jobManagerTask.id', 'JobManager'),
            self.check('jobManagerTask.environmentSettings[0].name', 'CLI_TEST_VAR'),
            self.check('jobManagerTask.environmentSettings[0].value', 'CLI_TEST_VAR_VALUE'),
            self.check('metadata[0].name', 'test'),
            self.check('metadata[0].value', 'value')])

        # test bad enum value
        with self.assertRaises(CLIError):
            self.batch_cmd('batch job set --job-id {j_id} --on-all-tasks-complete badValue ')

        # test patch job
        self.batch_cmd('batch job set --job-id {j_id} --job-max-wall-clock-time P3Y6M4DT12H30M5S '
                       '--on-all-tasks-complete terminatejob')
        self.batch_cmd('batch job show --job-id {j_id}').assert_with_checks([
            self.check('onAllTasksComplete', 'terminatejob'),
            self.check('constraints.maxTaskRetryCount', 0),
            self.check('constraints.maxWallClockTime', 'P1279DT12H30M5S'),
            self.check('jobManagerTask.id', 'JobManager'),
            self.check('jobManagerTask.environmentSettings[0].name', 'CLI_TEST_VAR'),
            self.check('jobManagerTask.environmentSettings[0].value', 'CLI_TEST_VAR_VALUE'),
            self.check('metadata[0].name', 'test'),
            self.check('metadata[0].value', 'value')])

        # test filter/header argument
        self.batch_cmd('batch job reset --job-id {j_id} --pool-id {p_id} --on-all-tasks-complete '
                       'terminatejob --if-unmodified-since {start}', expect_failure=True)

        # test reset job
        self.batch_cmd('batch job reset --job-id {j_id} --pool-id {p_id}  '
                       '--on-all-tasks-complete terminatejob ')
        job = self.batch_cmd('batch job show --job-id {j_id}').assert_with_checks([
            self.check('constraints.maxTaskRetryCount', 0),
            self.check('metadata', None)])

        job = job.get_output_in_json()
        self.assertFalse(job['constraints']['maxWallClockTime'] == '1279 days, 12:30:05')

        # task list (already have a job manager task)
        task_list = self.batch_cmd('batch task list --job-id {j_id}').get_output_in_json()
        self.assertEqual(len(task_list), 1)

        # task create
        self.batch_cmd('batch task create --job-id {j_id} --task-id {t_id} --command-line "sleep 60"').assert_with_checks([
            self.check('id', 'cli-test-task-1'),
            self.check('commandLine', 'sleep 60'),
            self.check('constraints.maxTaskRetryCount', 0)])

        # task show
        self.batch_cmd('batch task show --job-id {j_id} --task-id {t_id}').assert_with_checks([
            self.check('id', 'cli-test-task-1'),
            self.check('userIdentity.autoUser.scope', 'pool'),
            self.check('requiredSlots', 1),
            self.check('constraints.maxTaskRetryCount', 0)])

        # task list shows 2nd task
        task_list = self.batch_cmd('batch task list --job-id {j_id}').get_output_in_json()
        self.assertEqual(len(task_list), 2)

        # task reset
        self.batch_cmd('batch task reset --job-id {j_id} --task-id {t_id} --max-task-retry-count 3 --max-wall-clock-time PT0H20M --retention-time P3Y6M4DT12H30M5S')
        self.batch_cmd('batch task show --job-id {j_id} --task-id {t_id}').assert_with_checks([
            self.check('id', 'cli-test-task-1'),
            self.check('constraints.maxTaskRetryCount', 3)])

        # task stop
        self.batch_cmd('batch task stop --job-id {j_id} --task-id {t_id}')
        self.batch_cmd('batch task show --job-id {j_id} --task-id {t_id}').assert_with_checks([
            self.check('id', 'cli-test-task-1'),
            self.check('state', 'completed'),
            self.check('executionInfo.failureInfo.category', 'UserError')])

        # task reactivate
        self.batch_cmd('batch task reactivate --job-id {j_id} --task-id {t_id}')
        self.batch_cmd('batch task show --job-id {j_id} --task-id {t_id}').assert_with_checks([
            self.check('id', 'cli-test-task-1'),
            self.check('state', 'active')])

        # task delete
        self.batch_cmd('batch task delete --job-id {j_id} --task-id {t_id} --yes')

    @ResourceGroupPreparer()
    @StorageAccountPreparer(location='eastus2', name_prefix='clibatchteststor', kind='StorageV2')
    @BatchAccountPreparer()
    def test_batch_job_lifecycle(self, resource_group, batch_account_name):
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'p_id': 'cli-test-lifecycle-pool',
            'j_id': 'cli-test-job-lifecycle',
            'j_prep': 'cli-test-job-prep',
            'j_file': self._get_test_data_file('batchCreateJobWithPreparationTask.json')
        })

        # A pool with no nodes, so no VMs: the jobs need a pool but run no tasks
        self.batch_cmd('batch pool create --id {p_id} --vm-size Standard_DS1_v2 '
                       '--image canonical:ubuntu-24_04-lts:server --node-agent-sku-id "batch.node.ubuntu 24.04"')

        # Not 'terminatejob': a job with no tasks counts as having all tasks complete, so it would end right away
        self.batch_cmd('batch job create --id {j_id} --pool-id {p_id} --on-all-tasks-complete noaction '
                       '--metadata purpose=lifecycle owner=cli --job-max-wall-clock-time P1D')
        self.batch_cmd('batch job show --job-id {j_id}').assert_with_checks([
            self.check('state', 'active'),
            self.check('poolInfo.poolId', '{p_id}'),
            self.check('onAllTasksComplete', 'noaction'),
            self.check('constraints.maxWallClockTime', 'P1D'),
            self.check('length(metadata)', 2),
            self.check("metadata[?name=='purpose'].value", ['lifecycle']),
            self.check("metadata[?name=='owner'].value", ['cli'])])

        # The job passes through disabling, enabling and terminating
        self.batch_cmd('batch job disable --job-id {j_id} --disable-tasks requeue')
        self.wait_for_job_state(self.kwargs['j_id'], 'disabled')

        self.batch_cmd('batch job enable --job-id {j_id}')
        self.wait_for_job_state(self.kwargs['j_id'], 'active')

        self.batch_cmd('batch job stop --job-id {j_id} --terminate-reason "Stopped by the CLI test"')
        self.wait_for_job_state(self.kwargs['j_id'], 'completed')
        self.batch_cmd('batch job show --job-id {j_id}').assert_with_checks([
            self.check('state', 'completed'),
            self.check('executionInfo.terminateReason', 'Stopped by the CLI test')])

        # The CLI sets a job preparation task only from a JSON file
        self.batch_cmd('batch job create --json-file "{j_file}"')
        self.batch_cmd('batch job show --job-id {j_prep}').assert_with_checks([
            self.check('state', 'active'),
            self.check('poolInfo.poolId', '{p_id}'),
            self.check('jobPreparationTask.id', 'cli-test-job-preparation'),
            self.check('jobPreparationTask.commandLine', "/bin/sh -c 'echo prepare'")])

        # The status is kept per node, and the pool has none
        self.batch_cmd('batch job prep-release-status list --job-id {j_prep}').assert_with_checks([
            self.check('@', [])])

        # Without --terminate-reason the service gives its default reason
        self.batch_cmd('batch job stop --job-id {j_prep}')
        self.wait_for_job_state(self.kwargs['j_prep'], 'completed')
        self.batch_cmd('batch job show --job-id {j_prep}').assert_with_checks([
            self.check('state', 'completed'),
            self.check('executionInfo.terminateReason', 'UserTerminate')])

        self.batch_cmd('batch job delete --job-id {j_id} --yes')
        self.batch_cmd('batch job delete --job-id {j_prep} --yes')
        self.batch_cmd('batch pool delete --pool-id {p_id} --yes')

    @ResourceGroupPreparer()
    @BatchAccountPreparer()
    def test_batch_pools_and_nodes(
            self,
            resource_group,
            storage_account,
            storage_account_info,
            batch_account_name):  # pylint:disable=too-many-statements
        self.set_account_info(batch_account_name, resource_group)
        self.kwargs.update({
            'pool_i': "azure-cli-test-iaas",
            'pool_j': "azure-cli-test-json",
            'str_n': storage_account,
            'str_k': storage_account_info[1]
        })

        # test create pool using parameters
        self.batch_cmd('batch pool create --id {pool_i} --vm-size Standard_DS1_v2 '
                       '--image canonical:0001-com-ubuntu-server-jammy:22_04-lts '
                       '--node-agent-sku-id "batch.node.ubuntu 22.04"')
        
        # test that deprecated --target-communication argument causes argparse error
        with self.assertRaises(SystemExit):
            self.batch_cmd('batch pool create --id test-deprecated-arg --vm-size Standard_DS1_v2 '
                           '--image Canonical:UbuntuServer:18.04-LTS '
                           '--node-agent-sku-id "batch.node.ubuntu 18.04" '
                           '--target-communication classic')

        # test that removed --resource-tags argument causes argparse error
        with self.assertLogs('cli.azure.cli.core.azclierror', 'ERROR') as logs, \
                self.assertRaises(SystemExit) as ex:
            self.batch_cmd('batch pool create --id test-deprecated-arg --vm-size Standard_DS1_v2 '
                           '--image Canonical:UbuntuServer:18.04-LTS '
                           '--node-agent-sku-id "batch.node.ubuntu 18.04" '
                           '--resource-tags key=value')
        self.assertEqual(ex.exception.code, 2)
        self.assertIn('unrecognized arguments: --resource-tags key=value',
                      [record.getMessage() for record in logs.records])
        
        # test that the deprecated targetNodeCommunicationMode property is not included in pool show output
        pool_result = self.batch_cmd('batch pool show --pool-id {pool_i}').get_output_in_json()
        self.assertNotIn('targetNodeCommunicationMode', pool_result, 'targetNodeCommunicationMode should not be present in pool output')

        # test create pool with missing parameters
        with self.assertRaises(SystemExit):
            self.batch_cmd('batch pool create --id missing-params-test --image Canonical:UbuntuServer:18.04-LTS')

        # test create pool with invalid vm size
        with self.assertRaisesRegex(CLIError, r"The value provided for one of the properties in the request body is invalid"):
            self.batch_cmd('batch pool create --id invalid-size-test --vm-size thisisinvalid '
                           '--image Canonical:UbuntuServer:16.04.0-LTS --node-agent-sku-id '
                           '"batch.node.ubuntu 16.04"')

        # test create pool with missing optional parameters
        with self.assertRaises(SystemExit):
            self.batch_cmd('batch pool create --id missing-optional-test --vm-size Standard_DS1_v2 '
                           '--start-task-wait-for-success')

        # test create pool from JSON file
        self.kwargs['json'] = self._get_test_data_file('batch-pool-create.json').replace('\\', '\\\\')
        self.batch_cmd('batch pool create --json-file "{json}"')
        self.batch_cmd('batch pool show --pool-id azure-cli-test-json').assert_with_checks([
            self.check('userAccounts[0].name', 'cliTestUser'),
            self.check('startTask.userIdentity.username', 'cliTestUser'),
            self.check('taskSlotsPerNode', 3)
        ])

        # test create pool from non-existant JSON file
        with self.assertRaises(SystemExit):
            self.batch_cmd('batch pool create --json-file batch-pool-create-missing.json')

        # test create pool from invalid JSON file
        with self.assertRaises(CLIError):
            self.kwargs['json'] = self._get_test_data_file('batch-pool-create-invalid.json').replace('\\', '\\\\')
            self.batch_cmd('batch pool create --json-file "{json}"')

        # test create pool from JSON file with additional parameters
        with self.assertRaises(SystemExit):
            self.kwargs['json'] = self._get_test_data_file('batch-pool-create.json').replace('\\', '\\\\')
            self.batch_cmd('batch pool create --json-file "{json}" --vm-size small')

        # test list pools
        pool_list = self.batch_cmd('batch pool list')
        pool_list = pool_list.get_output_in_json()
        self.assertEqual(len(pool_list), 2)
        pool_ids = sorted([p['id'] for p in pool_list])
        self.assertEqual(pool_ids, ["azure-cli-test-iaas", "azure-cli-test-json"])

        # test list pools with select
        pool_list = self.batch_cmd('batch pool list --filter "id eq \'{pool_i}\'"').get_output_in_json()
        self.assertEqual(len(pool_list), 1)

        self.wait_for_pool_steady("azure-cli-test-iaas")

        # test resize pool
        self.batch_cmd('batch pool resize --pool-id {pool_i} --target-dedicated-nodes 0 --target-low-priority-nodes 5')
        self.batch_cmd('batch pool show --pool-id {pool_i} '
                       '--select "allocationState, targetLowPriorityNodes"').assert_with_checks([
                           self.check('targetLowPriorityNodes', 5)])

        # test cancel pool resize
        self.batch_cmd('batch pool resize --pool-id {pool_i} --abort')

        # test enable autoscale
        self.batch_cmd('batch pool autoscale enable --pool-id {pool_i} '
                       '--auto-scale-formula "$TargetLowPriorityNodes=3"')
        self.batch_cmd('batch pool show --pool-id {pool_i} --select "enableAutoScale"').assert_with_checks([
            self.check('enableAutoScale', True)])

        # test evaluate autoscale
        self.batch_cmd('batch pool autoscale evaluate --pool-id {pool_i} '
                       '--auto-scale-formula "$TargetLowPriorityNodes=3"')

        # test disable autoscale
        self.batch_cmd('batch pool autoscale disable --pool-id {pool_i}')
        self.batch_cmd('batch pool show --pool-id {pool_i} --select "enableAutoScale"').assert_with_checks([
            self.check('enableAutoScale', False)])

        # Pool list usage metrics command exists but the API is retired; newer service builds no longer know the URI
        # TODO: Remove this test when the usage metrics CLI command is removed
        with self.assertRaisesRegex(CLIError, r"Pool list usage metrics API was retired|"
                                              r"The requested URI does not represent any resource"):
            self.batch_cmd('batch pool usage-metrics list')

        # TODO: Test update pool from JSON file

        # test patch pool using parameters
        current = self.batch_cmd('batch pool show --pool-id {pool_j} --select "startTask"').get_output_in_json()
        self.batch_cmd('batch pool set --pool-id {pool_j} --start-task-command-line new_value')
        updated = self.batch_cmd('batch pool show --pool-id {pool_j} --select "startTask"').get_output_in_json()
        self.assertNotEqual(current['startTask']['commandLine'], updated['startTask']['commandLine'])

        # test list node agent skus
        self.batch_cmd('batch pool supported-images list')

        # test deprecated --target-communication for pool set
        with self.assertRaises(SystemExit):
            self.batch_cmd('batch pool set --pool-id {pool_i} --target-communication classic')

        # test app package reference
        self.batch_cmd('batch pool set --pool-id {pool_i} --application-package-references does-not-exist',
                       expect_failure=True)

        self.wait_for_pool_steady("azure-cli-test-iaas")

        # scale up to test node commands
        self.batch_cmd('batch pool resize --pool-id {pool_i} --target-dedicated-nodes 1')
        self.wait_for_pool_steady("azure-cli-test-iaas")

        # node list
        node_list = self.batch_cmd("batch node list --pool-id {pool_i}").get_output_in_json()
        self.assertEqual(len(node_list), 1)
        self.kwargs.update({'node1': node_list[0]['id']})

        # test that deprecated currentNodeCommunicationMode property is not present in pool output
        self.assertNotIn('currentNodeCommunicationMode', node_list, 'currentNodeCommunicationMode should not be present in pool output')

        # node show
        self.batch_cmd('batch node show --pool-id {pool_i} --node-id {node1}').assert_with_checks([
            self.check('id', self.kwargs['node1']),
            self.check('isDedicated', True)])

        # Batch adds node users only on an idle or running node, and a steady pool's node may still be starting
        self.wait_for_node_state(self.kwargs['pool_i'], self.kwargs['node1'], ['idle', 'running'])

        # node remote-login-settings show (no port is opened and nobody signs in)
        self.batch_cmd('batch node remote-login-settings show --pool-id {pool_i} --node-id {node1}').assert_with_checks(
            [self.check('type(remoteLoginIpAddress)', 'string'),
             self.check('type(remoteLoginPort)', 'number')])

        # node user create, reset and delete, with a public key rather than a password (a Linux node); fixed expiry
        # times, because playback compares request bodies, and less than 10 years ahead (the service's limit for
        # job schedule times)
        self.kwargs.update({'user': 'clitestuser', 'ssh_key': SSH_PUBLIC_KEY})
        self.batch_cmd('batch node user create --pool-id {pool_i} --node-id {node1} --name {user} --is-admin '
                       '--ssh-public-key "{ssh_key}" --expiry-time 2036-01-01T00:00:00Z')
        self.batch_cmd('batch node user reset --pool-id {pool_i} --node-id {node1} --user-name {user} '
                       '--ssh-public-key "{ssh_key}" --expiry-time 2036-02-01T00:00:00Z')
        self.batch_cmd('batch node user delete --pool-id {pool_i} --node-id {node1} --user-name {user} --yes')

        # node service-logs upload, to a container in the test's storage account. Only a live run makes a SAS URL
        # (write-only, for an hour); the recording and playback hold a fixed fake one. The logs start at a fixed
        # time in the past, and the test doesn't download them.
        self.cmd('storage container create --account-name {str_n} --account-key "{str_k}" --auth-mode key '
                 '-n batch-node-logs')
        self.kwargs['container_url'] = BatchNodeLogsContainerUrlReplacer.FAKE_URL
        if self.in_recording:
            self.kwargs['sas_expiry'] = (datetime.datetime.now(datetime.timezone.utc) +
                                         datetime.timedelta(hours=1)).strftime('%Y-%m-%dT%H:%MZ')
            sas = self.cmd('storage container generate-sas --account-name {str_n} --account-key "{str_k}" '
                           '--auth-mode key -n batch-node-logs --permissions w --expiry {sas_expiry} --https-only '
                           '-o tsv').output
            self.kwargs['container_url'] = (f'https://{storage_account}.blob.core.windows.net/batch-node-logs?'
                                            f'{sas.strip()}')
        self.batch_cmd('batch node service-logs upload --pool-id {pool_i} --node-id {node1} '
                       '--container-url "{container_url}" --start-time 2026-11-01T00:00:00Z').assert_with_checks([
                           self.check('type(virtualDirectoryName)', 'string'),
                           self.check('numberOfFilesUploaded > `0`', True)])

        # node scheduling disable and enable. With the default option: today --node-disable-scheduling-option is sent
        # wrapped in a second object, which the service rejects (400 InvalidRequestBody)
        self.batch_cmd('batch node scheduling disable --pool-id {pool_i} --node-id {node1}')
        self.batch_cmd('batch node show --pool-id {pool_i} --node-id {node1}').assert_with_checks([
            self.check('schedulingState', 'disabled')])
        self.batch_cmd('batch node scheduling enable --pool-id {pool_i} --node-id {node1}')
        self.batch_cmd('batch node show --pool-id {pool_i} --node-id {node1}').assert_with_checks([
            self.check('schedulingState', 'enabled')])
        # A reboot needs an idle or running node
        self.wait_for_node_state(self.kwargs['pool_i'], self.kwargs['node1'], ['idle', 'running'])

        # node reboot
        self.batch_cmd('batch node reboot --pool-id {pool_i} --node-id {node1}')
        self.batch_cmd('batch node show --pool-id {pool_i} --node-id {node1}').assert_with_checks([
            self.check('id', self.kwargs['node1']),
            self.check('state', 'rebooting')])

        # node delete
        self.batch_cmd('batch node delete --pool-id {pool_i} --node-list {node1}')

        # pool delete
        self.batch_cmd('batch pool delete --pool-id {pool_i} --yes')

    def wait_for_node_state(self, pool_id, node_id, states, timeout_seconds=900):
        start_time = time.time()
        while True:
            node = self.batch_cmd(f"batch node show --pool-id {pool_id} --node-id {node_id}").get_output_in_json()
            if node["state"] in states:
                return
            elapsed_seconds = time.time() - start_time
            if elapsed_seconds > timeout_seconds:
                raise TimeoutError(f"Timed out waiting for node {node_id} to be {' or '.join(states)}; "
                                   f"it is {node['state']}")
            if self.is_live or self.in_recording:
                time.sleep(15)

    def wait_for_pool_steady(self, pool_id, timeout_seconds=120):
        start_time = time.time()
        while True:
            pool = self.batch_cmd(f"batch pool show --pool-id {pool_id}").get_output_in_json()
            if pool["allocationState"] == "steady":
                return
            elapsed_seconds = time.time() - start_time
            if elapsed_seconds > timeout_seconds:
                raise TimeoutError("Timed out waiting for pool to reach steady state")
            if self.is_live or self.in_recording:
                time.sleep(2)

    def wait_for_job_state(self, job_id, state, timeout_seconds=300):
        start_time = time.time()
        while True:
            job = self.batch_cmd(f"batch job show --job-id {job_id}").get_output_in_json()
            if job["state"] == state:
                return
            elapsed_seconds = time.time() - start_time
            if elapsed_seconds > timeout_seconds:
                raise TimeoutError(f"Timed out waiting for job {job_id} to reach the {state} state")
            if self.is_live or self.in_recording:
                time.sleep(5)

    def wait_for_task_complete(self, job_id, tasks=0, timeout_seconds=300):
        start_time = time.time()

        while True:
            task_result = self.batch_cmd(f"batch job task-counts show --job-id {job_id}").get_output_in_json()
            if task_result["taskCounts"]["completed"] == tasks:
                return
            elapsed_seconds = time.time() - start_time
            if elapsed_seconds > timeout_seconds:
                raise TimeoutError(f"Timed out waiting for {tasks} tasks of job {job_id} to complete")

            if self.is_live or self.in_recording:
                time.sleep(30)

    def wait_for_job_schedule_state(self, job_schedule_id, state, timeout_seconds=300):
        """Wait for the job schedule to reach the state, or with state None to be deleted. It reads the list, so the
        requests differ from those of a command that waits by reading the job schedule itself."""
        start_time = time.time()
        while True:
            job_schedules = self.batch_cmd("batch job-schedule list").get_output_in_json()
            current = next((js["state"] for js in job_schedules if js["id"] == job_schedule_id), None)
            if current == state:
                return
            elapsed_seconds = time.time() - start_time
            if elapsed_seconds > timeout_seconds:
                raise TimeoutError(f"Timed out waiting for job schedule {job_schedule_id} to reach the {state} state")
            if self.is_live or self.in_recording:
                time.sleep(5)

    def delete_after_failure(self, passed, command):
        """A cleanup for a failed test: run the delete command unless the test passed, and ignore its failure (the
        resource may be gone already, the endpoint may not answer, or, in playback, the request isn't in the
        recording)."""
        from azure.core.exceptions import ServiceRequestError, ServiceResponseError
        if passed:
            return
        try:
            self.batch_cmd(command)
        except (CLIError, AssertionError, ServiceRequestError, ServiceResponseError):
            pass
