# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import subprocess
import unittest
from unittest import mock

from azure.cli.core.azclierror import CLIError
from azure.cli.command_modules.acr import custom
from azure.cli.command_modules.acr.custom import _validate_command_path


class TestAcrLoginDockerCommand(unittest.TestCase):
    @mock.patch.dict(os.environ, {'DOCKER_COMMAND': r'C:\UserTools\docker.exe'})
    @mock.patch('azure.cli.core.util.in_cloud_console', return_value=False)
    @mock.patch.object(custom, 'get_login_credentials', return_value=('registry.azurecr.io', 'user', 'test-password'))
    @mock.patch('subprocess.Popen')
    def test_acr_login_preserves_user_docker_command(self, popen, credentials, cloud_console):
        process = popen.return_value
        process.returncode = 0
        process.communicate.return_value = (b'', b'')

        custom.acr_login(mock.Mock(), 'registry')

        self.assertEqual(popen.call_count, 2)
        self.assertEqual(popen.call_args_list[0].args[0], [r'C:\UserTools\docker.exe', 'ps'])
        self.assertEqual(popen.call_args_list[1].args[0][0:2], [r'C:\UserTools\docker.exe', 'login'])
        self.assertEqual(os.environ['DOCKER_COMMAND'], r'C:\UserTools\docker.exe')

    @mock.patch.dict(os.environ, {'DOCKER_COMMAND': 'unrelated-command'})
    @mock.patch('azure.cli.core.util.in_cloud_console', return_value=False)
    @mock.patch.object(custom, 'get_login_credentials', return_value=('registry.azurecr.io', 'user', 'test-password'))
    @mock.patch.object(custom, 'get_docker_command')
    @mock.patch('subprocess.Popen')
    def test_acr_login_explicit_path_does_not_change_override(self, popen, resolve, credentials, cloud_console):
        trusted_path = r'C:\Program Files\Docker\docker.exe'

        def communicate(**kwargs):
            self.assertEqual(os.environ['DOCKER_COMMAND'], 'unrelated-command')
            os.environ['DOCKER_COMMAND'] = 'concurrent-update'
            return b'', b''

        process = popen.return_value
        process.returncode = 0
        process.communicate.side_effect = communicate

        custom._acr_login(mock.Mock(), 'registry', docker_command=trusted_path)

        resolve.assert_not_called()
        popen.assert_called_once_with(
            [trusted_path, 'login', '--username', 'user', '--password-stdin', 'registry.azurecr.io'],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(os.environ['DOCKER_COMMAND'], 'concurrent-update')

    @mock.patch('azure.cli.core.util.in_cloud_console', return_value=False)
    @mock.patch.object(custom, 'get_login_credentials', return_value=('registry.azurecr.io', 'user', 'test-password'))
    @mock.patch.object(custom, 'get_docker_command')
    @mock.patch('subprocess.Popen', side_effect=OSError('Executable removed'))
    def test_acr_login_explicit_path_launch_failure_does_not_resolve(
            self, popen, resolve, credentials, cloud_console):
        with self.assertRaisesRegex(CLIError, 'Failed to pass credentials'):
            custom._acr_login(mock.Mock(), 'registry', docker_command=r'C:\Docker\docker.exe')

        resolve.assert_not_called()
        popen.assert_called_once()


class TestValidateCommandPath(unittest.TestCase):
    """Tests for _validate_command_path CWD validation logic."""

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_binary_in_cwd_is_blocked(self, mock_getcwd, mock_which):
        """A docker binary located directly in CWD should be rejected."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/home/user/repo/docker'

        with self.assertRaises(CLIError) as ctx:
            _validate_command_path('docker', is_diagnostics_context=False)
        self.assertIn('Refusing to use', str(ctx.exception))

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_binary_in_system_path_is_allowed(self, mock_getcwd, mock_which):
        """A docker binary in a system directory should be allowed."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/usr/bin/docker'

        result = _validate_command_path('docker', is_diagnostics_context=False)
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_binary_in_subdirectory_of_cwd_is_allowed(self, mock_getcwd, mock_which):
        """A docker binary in a subdirectory of CWD should be allowed (only direct CWD is blocked)."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/home/user/repo/tools/docker'

        result = _validate_command_path('docker', is_diagnostics_context=False)
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_binary_at_root_cwd_is_allowed(self, mock_getcwd, mock_which):
        """When CWD is filesystem root, system docker should not be blocked."""
        mock_getcwd.return_value = '/'
        mock_which.return_value = '/usr/bin/docker'

        result = _validate_command_path('docker', is_diagnostics_context=False)
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    def test_binary_not_found_is_allowed(self, mock_which):
        """When docker is not found at all, validation should pass (let downstream handle it)."""
        mock_which.return_value = None

        result = _validate_command_path('docker', is_diagnostics_context=False)
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_diagnostics_mode_returns_true_on_unsafe(self, mock_getcwd, mock_which):
        """In diagnostics mode, should return True (unsafe) instead of raising."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/home/user/repo/docker'

        result = _validate_command_path('docker', is_diagnostics_context=True)
        self.assertTrue(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_diagnostics_mode_returns_false_on_safe(self, mock_getcwd, mock_which):
        """In diagnostics mode, should return False (safe) for system-path docker."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/usr/bin/docker'

        result = _validate_command_path('docker', is_diagnostics_context=True)
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_windows_cwd_binary_is_blocked(self, mock_getcwd, mock_which):
        """A docker binary (with platform extension) in CWD should be blocked."""
        if os.name == 'nt':
            mock_getcwd.return_value = 'C:\\Users\\dev\\repo'
            mock_which.return_value = 'C:\\Users\\dev\\repo\\docker.exe'
        else:
            mock_getcwd.return_value = '/home/dev/repo'
            mock_which.return_value = '/home/dev/repo/docker'

        with self.assertRaises(CLIError):
            _validate_command_path('docker', is_diagnostics_context=False)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_windows_system_docker_is_allowed(self, mock_getcwd, mock_which):
        """Docker in a system directory (not CWD) should be allowed."""
        if os.name == 'nt':
            mock_getcwd.return_value = 'C:\\Users\\dev\\repo'
            mock_which.return_value = 'C:\\Program Files\\Docker\\docker.exe'
        else:
            mock_getcwd.return_value = '/home/dev/repo'
            mock_which.return_value = '/usr/local/bin/docker'

        result = _validate_command_path('docker', is_diagnostics_context=False)
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_windows_root_cwd_does_not_block_system_docker(self, mock_getcwd, mock_which):
        """When CWD is the filesystem root, system docker should not be blocked."""
        if os.name == 'nt':
            mock_getcwd.return_value = 'C:\\'
            mock_which.return_value = 'C:\\Program Files\\Docker\\docker.exe'
        else:
            mock_getcwd.return_value = '/'
            mock_which.return_value = '/usr/bin/docker'

        result = _validate_command_path('docker', is_diagnostics_context=False)
        self.assertFalse(result)

    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_error_message_includes_override_instruction(self, mock_getcwd, mock_which):
        """Error message should tell user how to override with DOCKER_COMMAND."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/home/user/repo/docker'

        with self.assertRaises(CLIError) as ctx:
            _validate_command_path('docker', is_diagnostics_context=False)
        self.assertIn('DOCKER_COMMAND', str(ctx.exception))
        self.assertIn('absolute path', str(ctx.exception))

    @mock.patch('azure.cli.command_modules.acr.custom.os.path.realpath')
    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_symlink_in_cwd_pointing_to_system_binary_is_blocked(self, mock_getcwd, mock_which, mock_realpath):
        """A symlink in CWD pointing to /usr/bin/docker should still be blocked (uses abspath, not realpath)."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/home/user/repo/docker'
        mock_realpath.return_value = '/usr/bin/docker'

        with self.assertRaises(CLIError):
            _validate_command_path('docker', is_diagnostics_context=False)

    @mock.patch('azure.cli.command_modules.acr.custom.os.path.realpath')
    @mock.patch('azure.cli.command_modules.acr.custom.os.path.abspath')
    @mock.patch('azure.cli.command_modules.acr.custom.shutil.which')
    @mock.patch('azure.cli.command_modules.acr.custom.os.getcwd')
    def test_system_binary_symlink_resolving_to_cwd_is_blocked(self, mock_getcwd, mock_which, mock_abspath,
                                                               mock_realpath):
        """A binary outside CWD whose realpath resolves into the CWD should be blocked."""
        mock_getcwd.return_value = '/home/user/repo'
        mock_which.return_value = '/usr/local/bin/docker'
        mock_abspath.side_effect = lambda p: p if p != '.' else '/home/user/repo'
        mock_realpath.return_value = '/home/user/repo/docker'

        with self.assertRaises(CLIError):
            _validate_command_path('docker', is_diagnostics_context=False)
