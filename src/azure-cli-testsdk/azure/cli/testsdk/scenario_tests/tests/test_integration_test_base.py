# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from azure.cli.testsdk import ScenarioTest
from azure.cli.testsdk.scenario_tests.base import IntegrationTestBase, LiveTest, ReplayableTest


class TestIntegrationTestBase(unittest.TestCase):
    def test_integration_test_default_constructor(self):
        class MockTest(IntegrationTestBase):
            def __init__(self):
                super().__init__('sample_test')

            def sample_test(self):
                pass

        tb = MockTest()

        random_name = tb.create_random_name('example', 90)
        self.assertEqual(len(random_name), 90)
        self.assertTrue(random_name.startswith('example'))

        random_file = tb.create_temp_file(size_kb=16, full_random=False)
        self.addCleanup(lambda: os.remove(random_file))
        self.assertTrue(os.path.isfile(random_file))
        self.assertEqual(os.path.getsize(random_file), 16 * 1024)
        self.assertEqual(len(tb._cleanups), 1)  # pylint: disable=protected-access
        with open(random_file, 'rb') as fq:
            # the file is blank
            self.assertFalse(any(b for b in fq.read(16 * 1024) if b != '\x00'))

        random_file_2 = tb.create_temp_file(size_kb=8, full_random=True)
        self.addCleanup(lambda: os.remove(random_file_2))
        self.assertTrue(os.path.isfile(random_file_2))
        self.assertEqual(os.path.getsize(random_file_2), 8 * 1024)
        self.assertEqual(len(tb._cleanups), 2)  # pylint: disable=protected-access
        with open(random_file_2, 'rb') as fq:
            # the file is blank
            self.assertTrue(any(b for b in fq.read(8 * 1024) if b != '\x00'))

        random_file_3 = tb.create_temp_file(size_kb=8.5)
        self.addCleanup(lambda: os.remove(random_file_3))
        self.assertTrue(os.path.isfile(random_file_3))
        self.assertEqual(os.path.getsize(random_file_3), 8.5 * 1024)
        self.assertEqual(len(tb._cleanups), 3)  # pylint: disable=protected-access
        with open(random_file_3, 'rb') as fq:
            # the file is blank
            self.assertTrue(any(b for b in fq.read(int(8.5 * 1024)) if b != '\x00'))

        random_dir = tb.create_temp_dir()
        self.addCleanup(lambda: os.rmdir(random_dir))
        self.assertTrue(os.path.isdir(random_dir))
        self.assertEqual(len(tb._cleanups), 4)  # pylint: disable=protected-access

    def test_live_test_default_constructor(self):
        class MockTest(LiveTest):
            def __init__(self):
                super().__init__('sample_test')

            def sample_test(self):
                pass
        result = MockTest().run()
        self.assertTrue(result.skipped)

    def test_replayable_test_restores_environment_in_place(self):
        class MockTest(ReplayableTest):
            def sample_test(self):
                self.set_env('CHANGED', 'during')
                self.set_env('ADDED', 'temporary')
                self.pop_env('REMOVED')

        initial = {'CHANGED': 'before', 'REMOVED': 'present'}
        with patch.object(os, 'environ', initial.copy()):
            @patch.dict(os.environ, {'CHANGED': 'patched'})
            def later_test():
                self.assertEqual(os.environ['CHANGED'], 'patched')

            MockTest('sample_test').debug()
            self.assertEqual(os.environ, initial)
            later_test()


class TestScenarioConfigDir(unittest.TestCase):
    def setUp(self):
        self.original = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch('azure.cli.core._config.GLOBAL_CONFIG_DIR', self.original))
        self.enterContext(patch.dict(os.environ, AZURE_CONFIG_DIR=self.original))
        self.scenario = ScenarioTest('runTest', random_config_dir=True)
        self.addCleanup(self.scenario.cli_ctx.env_patch.stop)

    def test_teardown_restores_config_dir_for_child_processes(self):
        temporary = self.scenario.cli_ctx.config.config_dir
        self.assertNotEqual(temporary, self.original)
        self.assertEqual(os.environ['AZURE_CONFIG_DIR'], temporary)

        self.scenario.tearDown()

        inherited = subprocess.check_output(
            [sys.executable, '-I', '-c', 'import os; print(os.environ["AZURE_CONFIG_DIR"])'], text=True)
        self.assertEqual(inherited.strip(), self.original)
        self.assertEqual(os.environ['AZURE_CONFIG_DIR'], self.original)
        self.assertFalse(os.path.exists(temporary))

    def test_base_teardown_failure_still_cleans_up_config_dir(self):
        with patch.object(ReplayableTest, 'tearDown', side_effect=RuntimeError('base teardown failed')):
            with self.assertRaisesRegex(RuntimeError, 'base teardown failed'):
                self.scenario.tearDown()
        self.assertEqual(os.environ['AZURE_CONFIG_DIR'], self.original)
        self.assertFalse(os.path.exists(self.scenario.cli_ctx.config.config_dir))

    def test_directory_removal_failure_does_not_leak_config_patch(self):
        with patch('azure.cli.core.util.rmtree_with_retry', side_effect=OSError('cleanup failed')):
            with self.assertRaisesRegex(OSError, 'cleanup failed'):
                self.scenario.tearDown()
        self.assertEqual(os.environ['AZURE_CONFIG_DIR'], self.original)
