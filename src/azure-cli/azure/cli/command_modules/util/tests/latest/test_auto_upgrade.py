# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from azure.cli.core import __version__ as core_version
from azure.cli.command_modules.util.custom import _build_az_command

# Runs azure.cli as __main__ and records the auto-upgrade subprocess.call instead of upgrading.
_CHILD_SCRIPT = """
import json, runpy, subprocess, sys
from unittest import mock
calls = []
def fake_call(args, **kwargs):
    calls.append({'args': args if isinstance(args, str) else list(args), 'shell': kwargs.get('shell', False)})
    return 0
sys.argv = ['az', 'version', '-o', 'none']
with mock.patch.object(subprocess, 'call', side_effect=fake_call):
    try:
        runpy.run_module('azure.cli', run_name='__main__')
    except SystemExit:
        pass
with open(sys.argv_out, 'w') as f:
    json.dump(calls, f)
"""


class AutoUpgradeLaunchTest(unittest.TestCase):

    def test_auto_upgrade_does_not_launch_az_from_cwd(self):
        with tempfile.TemporaryDirectory() as cwd:
            # A planted az.cmd in the working directory must never be what auto-upgrade launches.
            open(os.path.join(cwd, 'az.cmd'), 'w').close()
            config_dir = os.path.join(cwd, '.azure')
            os.makedirs(config_dir)
            with open(os.path.join(config_dir, 'config'), 'w') as f:
                f.write('[auto-upgrade]\nenable = yes\nprompt = no\n')
            versions = {k: {'local': core_version, 'pypi': '999.0.0'} for k in ('azure-cli', 'core')}
            with open(os.path.join(config_dir, 'versionCheck.json'), 'w') as f:
                json.dump({'versions': versions, 'update_time': str(datetime.datetime.now())}, f)

            out_file = os.path.join(cwd, 'calls.json')
            script = _CHILD_SCRIPT.replace('sys.argv_out', repr(out_file))
            env = dict(os.environ, AZURE_CONFIG_DIR=config_dir, AZURE_CORE_COLLECT_TELEMETRY='no')
            result = subprocess.run([sys.executable, '-P', '-c', script], cwd=cwd, env=env,
                                    capture_output=True, text=True, timeout=300)
            self.assertTrue(os.path.isfile(out_file), result.stderr)
            with open(out_file) as f:
                calls = json.load(f)

            self.assertEqual(len(calls), 1, (calls, result.stdout, result.stderr))
            args = calls[0]['args']
            self.assertFalse(calls[0]['shell'])
            real_cwd = os.path.normcase(os.path.realpath(cwd))
            if isinstance(args, str):
                cmd_path, separator, command = args.partition(' /s /c ""')
                self.assertTrue(separator, args)
                launcher, quote, upgrade_args = command.partition('"')
                self.assertTrue(quote, args)
                self.assertEqual(upgrade_args, ' upgrade --all True -y"')
                for path in (cmd_path.strip('"'), launcher):
                    self.assertTrue(os.path.isabs(path), args)
                    self.assertNotEqual(os.path.normcase(os.path.dirname(os.path.realpath(path))), real_cwd, args)
            else:
                self.assertTrue(os.path.isabs(args[0]), args)
                self.assertEqual(args[-4:], ['upgrade', '--all', 'True', '-y'])
                for arg in args:
                    if os.path.isabs(arg):
                        self.assertNotEqual(os.path.normcase(os.path.dirname(os.path.realpath(arg))), real_cwd, args)


class BuildAzCommandTest(unittest.TestCase):

    def _command(self, system, resolved, args=None):
        args = args or ['upgrade', '--all', 'True', '-y']
        with mock.patch('platform.system', return_value=system), \
                mock.patch('azure.cli.core.util.get_safe_executable_path', side_effect=resolved.get), \
                mock.patch('azure.cli.core.util.get_python_module_cmd',
                           side_effect=lambda module: ['python', '-P', '-m', module]):
            return _build_az_command(args)

    def test_windows_runs_resolved_az_through_resolved_cmd(self):
        resolved = {'az': r'C:\CLI\wbin\az.cmd', 'cmd.exe': r'C:\Windows\System32\cmd.exe'}
        self.assertEqual(self._command('Windows', resolved),
                         r'C:\Windows\System32\cmd.exe /s /c ""C:\CLI\wbin\az.cmd" upgrade --all True -y"')

    def test_windows_uses_interpreter_for_launcher_path_with_percent(self):
        resolved = {'az': r'C:\CLI%test%\az.cmd', 'cmd.exe': r'C:\Windows\System32\cmd.exe'}
        self.assertEqual(self._command('Windows', resolved),
                         ['python', '-P', '-m', 'azure.cli', 'upgrade', '--all', 'True', '-y'])

    def test_windows_falls_back_to_interpreter_when_az_or_cmd_missing(self):
        for resolved in ({'cmd.exe': r'C:\Windows\System32\cmd.exe'}, {'az': r'C:\CLI\wbin\az.cmd'}):
            with self.subTest(resolved=resolved):
                self.assertEqual(self._command('Windows', resolved),
                                 ['python', '-P', '-m', 'azure.cli', 'upgrade', '--all', 'True', '-y'])

    def test_non_windows_uses_resolved_az(self):
        self.assertEqual(self._command('Linux', {'az': '/usr/bin/az'}),
                         ['/usr/bin/az', 'upgrade', '--all', 'True', '-y'])

    def test_non_windows_falls_back_to_interpreter_when_az_missing(self):
        self.assertEqual(self._command('Darwin', {}),
                         ['python', '-P', '-m', 'azure.cli', 'upgrade', '--all', 'True', '-y'])

    @unittest.skipUnless(os.name == 'nt', 'requires Windows cmd.exe')
    def test_windows_runs_batch_file_from_parenthesized_path(self):
        with tempfile.TemporaryDirectory() as cwd:
            launcher_dir = os.path.join(cwd, 'CLI(test)')
            os.makedirs(launcher_dir)
            launcher = os.path.join(launcher_dir, 'az.cmd')
            with open(launcher, 'w', encoding='ascii') as f:
                f.write('@echo off\necho %*\n')

            cmd_path = os.path.join(os.environ['SystemRoot'], 'System32', 'cmd.exe')
            resolved = {'az': launcher, 'cmd.exe': cmd_path}
            command = self._command('Windows', resolved, ['upgrade', 'argument with spaces'])
            result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=10)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'upgrade "argument with spaces"')


if __name__ == '__main__':
    unittest.main()
