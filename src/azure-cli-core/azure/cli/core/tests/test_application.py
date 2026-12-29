# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest

from unittest import mock
import os
import stat
import tempfile

from azure.cli.core import AzCommandsLoader, get_default_cli
from azure.cli.core.commands import AzCliCommand
from azure.cli.core.commands.validators import IterateAction

from azure.cli.core.mock import DummyCli

from knack.util import CLIError


class TestApplication(unittest.TestCase):
    def test_client_request_id_is_not_assigned_when_application_is_created(self):
        cli = DummyCli()
        self.assertNotIn('x-ms-client-request-id', cli.data['headers'])

    def test_client_request_id_is_refreshed_correctly(self):
        cli = DummyCli()
        cli.refresh_request_id()
        self.assertIn('x-ms-client-request-id', cli.data['headers'])

        old_id = cli.data['headers']['x-ms-client-request-id']

        cli.refresh_request_id()
        self.assertIn('x-ms-client-request-id', cli.data['headers'])
        self.assertNotEqual(old_id, cli.data['headers']['x-ms-client-request-id'])

    def test_client_request_id_is_refreshed_after_execution(self):
        def _handler(args):
            return True

        class TestCommandsLoader(AzCommandsLoader):

            def load_command_table(self, args):
                super().load_command_table(args)
                self.command_table = {'test': AzCliCommand(self, 'test', _handler)}
                return self.command_table

        cli = DummyCli(commands_loader_cls=TestCommandsLoader)

        cli.invoke(['test'])
        self.assertIn('x-ms-client-request-id', cli.data['headers'])
        old_id = cli.data['headers']['x-ms-client-request-id']

        cli.invoke(['test'])
        self.assertIn('x-ms-client-request-id', cli.data['headers'])
        self.assertNotEqual(old_id, cli.data['headers']['x-ms-client-request-id'])

    def test_application_register_and_call_handlers(self):
        handler_called = [False]

        def handler(*args, **kwargs):
            kwargs['args'][0] = True

        def other_handler(*args, **kwargs):
            self.assertEqual(kwargs['args'], 'secret sauce')

        cli = DummyCli()

        cli.raise_event('was_handler_called', args=handler_called)
        self.assertFalse(handler_called[0], "Raising event with no handlers registered somehow failed...")

        cli.register_event('was_handler_called', handler)
        self.assertFalse(handler_called[0])

        # Registered handler won't get called if event with different name
        # is raised...
        cli.raise_event('other_handler_called', args=handler_called)
        self.assertFalse(handler_called[0], 'Wrong handler called!')

        cli.raise_event('was_handler_called', args=handler_called)
        self.assertTrue(handler_called[0], "Handler didn't get called")

        cli.raise_event('other_handler_called', args='secret sauce')

    def test_expand_file_prefixed_files(self):
        f = tempfile.NamedTemporaryFile(delete=False)
        f.close()

        f_with_bom = tempfile.NamedTemporaryFile(delete=False)
        f_with_bom.close()

        with open(f.name, 'w+') as stream:
            stream.write('foo')

        from codecs import open as codecs_open
        with codecs_open(f_with_bom.name, encoding='utf-8-sig', mode='w+') as stream:
            stream.write('foo')

        cases = [
            [['bar=baz'], ['bar=baz']],
            [['bar', 'baz'], ['bar', 'baz']],
            [['bar=@{}'.format(f.name)], ['bar=foo']],
            [['bar=@{}'.format(f_with_bom.name)], ['bar=foo']],
            [['bar', '@{}'.format(f.name)], ['bar', 'foo']],
            [['bar', f.name], ['bar', f.name]],
            [['bar=name@company.com'], ['bar=name@company.com']],
            [['bar', 'name@company.com'], ['bar', 'name@company.com']],
            [['bar=mymongo=@connectionstring'], ['bar=mymongo=@connectionstring']],
            [['bar=@noneexisting'], ['bar=@noneexisting']]
        ]

        for test_case in cases:
            try:
                from azure.cli.core.commands import _expand_file_prefixed_files
                args = _expand_file_prefixed_files(test_case[0])  # pylint: disable=protected-access
                self.assertEqual(args, test_case[1], 'Failed for: {}'.format(test_case[0]))
            except CLIError as ex:
                self.fail('Unexpected error for {} ({}): {}'.format(test_case[0], args, ex))

        os.remove(f.name)


class TestConfigDirectoryPermissions(unittest.TestCase):

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.config_dir = os.path.join(temp_dir.name, 'config')
        env_patch = mock.patch.dict(os.environ, {'AZURE_CONFIG_DIR': self.config_dir})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        config_patch = mock.patch('azure.cli.core._config.GLOBAL_CONFIG_DIR', self.config_dir)
        config_patch.start()
        self.addCleanup(config_patch.stop)

    def test_new_config_directory_is_created_privately(self):
        with mock.patch('os.makedirs', wraps=os.makedirs) as makedirs:
            get_default_cli()

        creation = next(call for call in makedirs.call_args_list if call.args[0] == self.config_dir)
        self.assertEqual(creation, mock.call(self.config_dir, mode=0o700, exist_ok=True))

    @unittest.skipIf(os.name == 'nt', 'POSIX directory permissions are required')
    def test_new_config_directory_permissions_with_permissive_umask(self):
        old_umask = os.umask(0o002)
        try:
            get_default_cli()
        finally:
            os.umask(old_umask)

        self.assertEqual(stat.S_IMODE(os.stat(self.config_dir).st_mode), 0o700)

    def test_existing_config_permissions_and_settings_are_preserved(self):
        os.mkdir(self.config_dir)
        if os.name != 'nt':
            os.chmod(self.config_dir, 0o775)
        original_mode = stat.S_IMODE(os.stat(self.config_dir).st_mode)

        cli = get_default_cli()
        cli.config.set_value('core', 'only_show_errors', 'true')

        self.assertTrue(get_default_cli().config.getboolean('core', 'only_show_errors'))
        self.assertEqual(stat.S_IMODE(os.stat(self.config_dir).st_mode), original_mode)

    def test_config_directory_environment_override_is_created_privately(self):
        override_dir = os.path.join(os.path.dirname(self.config_dir), 'override')
        with mock.patch.dict(os.environ, {'AZURE_CONFIG_DIR': override_dir}), \
                mock.patch('os.makedirs', wraps=os.makedirs) as makedirs:
            cli = get_default_cli()

        self.assertEqual(cli.config.config_dir, override_dir)
        creation = next(call for call in makedirs.call_args_list if call.args[0] == override_dir)
        self.assertEqual(creation, mock.call(override_dir, mode=0o700, exist_ok=True))


if __name__ == '__main__':
    unittest.main()
