# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from unittest import mock

from azure.cli.command_modules.acr import check_health


class TestAcrCheckHealth(unittest.TestCase):
    def test_check_health_does_not_invoke_helm(self):
        with mock.patch('azure.cli.core.util.in_cloud_console', return_value=False), \
                mock.patch.object(check_health, '_get_docker_status_and_version') as docker_check, \
                mock.patch.object(check_health, '_subprocess_communicate') as communicate, \
                self.assertLogs(check_health.logger, level='WARNING') as logs:
            check_health.acr_check_health(cmd=mock.Mock(), yes=True)

        docker_check.assert_called_once_with(False, True)
        communicate.assert_not_called()
        self.assertIn(check_health.FAQ_MESSAGE, '\n'.join(logs.output))
