# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
import contextlib
import io
import unittest
from unittest import mock

from azure.cli.command_modules.role.custom import _resolve_role_id
from azure.cli.core import get_default_cli

# pylint: disable=line-too-long


class TestRoleCustomCommands(unittest.TestCase):

    def test_resolve_role_id(self, ):
        mock_client = mock.Mock()
        mock_client._config.subscription_id = '123'
        test_role_id = 'b24988ac-6180-42a0-ab88-20f738123456'

        # action(using a logical name)
        result = _resolve_role_id(test_role_id, 'foobar', mock_client)

        # assert
        self.assertEqual('/subscriptions/123/providers/Microsoft.Authorization/roleDefinitions/{}'.format(test_role_id), result)

        # action (using a full id)
        test_full_id = '/subscriptions/0b1f6471-1bf0-4dda-aec3-cb9272123456/providers/microsoft.authorization/roleDefinitions/5370bbf4-6b73-4417-969b-8f2e6e123456'
        self.assertEqual(test_full_id, _resolve_role_id(test_full_id, 'foobar', mock_client))

    def test_role_assignment_argument_help(self):
        flags = ('--condition', '--condition-version', '--description')
        for operation in ('create', 'update', 'delete', 'list', 'list-changelogs'):
            with self.subTest(operation=operation):
                output = io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    try:
                        result = get_default_cli().invoke(['role', 'assignment', operation, '--help'], out_file=output)
                    except SystemExit as error:
                        result = error.code
                self.assertEqual(0, result, output.getvalue())
                help_text = output.getvalue()
                for flag in flags:
                    argument_lines = [line for line in help_text.splitlines()
                                      if line.strip().split(' ', 1)[0] == flag]
                    if operation == 'create':
                        self.assertEqual(1, len(argument_lines), help_text)
                        self.assertNotIn('[Preview]', argument_lines[0])
                        self.assertNotIn("Argument '{}' is in preview".format(flag), help_text)
                    else:
                        self.assertFalse(argument_lines, help_text)
                if operation == 'create':
                    self.assertIn('default to 2.0', help_text)
