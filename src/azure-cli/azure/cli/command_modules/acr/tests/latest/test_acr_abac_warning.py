# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import re
import unittest
from unittest import mock

from azure.cli.core.mock import DummyCli
from azure.cli.command_modules.acr import ACRCommandsLoader
from azure.cli.command_modules.acr._constants import AbacRoleAssignmentMode
from azure.cli.command_modules.acr.custom import _configure_role_assignment_mode


def _get_command_options(command):
    """Return every option string (e.g. '--source-acr-auth-id') that *command* accepts."""
    cli = DummyCli(commands_loader_cls=ACRCommandsLoader)
    loader = ACRCommandsLoader(cli)
    cli.invocation = mock.MagicMock()
    cli.invocation.commands_loader = loader
    cli.invocation.data = {'command_string': command}
    loader.command_name = command
    loader.load_command_table(None)
    loader.command_table = {command: loader.command_table[command]}
    loader.command_table[command].load_arguments()
    loader.load_arguments(command)
    loader._update_command_definitions()
    return {option
            for argument in loader.command_table[command].arguments.values()
            for option in (argument.type.settings.get('options_list') or [])
            if isinstance(option, str)}


class AcrAbacWarningTests(unittest.TestCase):
    """Regression test for https://github.com/Azure/azure-cli/issues/34547.

    The warning printed when a registry is switched to `--role-assignment-mode rbac-abac`
    tells the user which `az acr task update` flag assigns a source registry identity.
    That flag must exist on `az acr task update`.
    """

    def test_abac_warning_names_existing_task_update_flag(self):
        cmd = mock.MagicMock()
        registry = mock.MagicMock()
        with mock.patch('azure.cli.command_modules.acr.custom.logger') as logger:
            _configure_role_assignment_mode(cmd, registry, AbacRoleAssignmentMode.ABAC.value)

        logger.warning.assert_called_once()
        message = logger.warning.call_args[0][0]
        flags = re.findall(r"'(--[a-z0-9-]+)' flag in 'az acr task update'", message)
        self.assertEqual(len(flags), 1, message)
        self.assertIn(flags[0], _get_command_options('acr task update'))

    def test_rbac_mode_does_not_warn(self):
        cmd = mock.MagicMock()
        registry = mock.MagicMock()
        with mock.patch('azure.cli.command_modules.acr.custom.logger') as logger:
            _configure_role_assignment_mode(cmd, registry, AbacRoleAssignmentMode.RBAC.value)

        logger.warning.assert_not_called()


if __name__ == '__main__':
    unittest.main()
