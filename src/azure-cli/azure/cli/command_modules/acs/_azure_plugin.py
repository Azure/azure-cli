# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

"""Native, host-owned installation of the full Azure plugin, after caller consent."""

import json
import os
import re
import signal
import subprocess
import sys

from knack.log import get_logger

from azure.cli.core.azclierror import (
    ClientRequestError, InvalidArgumentValueError, ResourceNotFoundError, ValidationError,
)
from azure.cli.core.util import get_safe_executable_path

logger = get_logger(__name__)

HOST_IDS = ('claude-code', 'github-copilot', 'codex')
HOST_LABELS = {'claude-code': 'Claude Code', 'github-copilot': 'GitHub Copilot CLI', 'codex': 'Codex CLI'}
_EXECUTABLES = {'claude-code': 'claude', 'github-copilot': 'copilot', 'codex': 'codex'}
_LIFECYCLE_GUIDANCE = {
    'claude-code': 'Update: claude plugin update azure@claude-plugins-official --scope user\n'
                   'Remove: claude plugin uninstall azure@claude-plugins-official --scope user',
    'github-copilot': 'Update: copilot plugin update azure@azure-skills\n'
                      'Remove: copilot plugin uninstall azure@azure-skills',
    'codex': 'Update (Git marketplaces only; marketplace-wide; affects other installed plugins from azure-skills): '
             'codex plugin marketplace upgrade azure-skills\n'
             'Local marketplaces: update the local source and follow Codex native plugin guidance to refresh it.\n'
             'Remove: codex plugin remove azure@azure-skills',
}
# Minimum stable releases documenting the JSON commands used here:
# https://github.com/github/copilot-cli/releases/tag/v1.0.85
# https://github.com/openai/codex/releases/tag/rust-v0.138.0
# Claude Code documents the commands but not their minimum version; detect capability instead.
_HOST_UPGRADE_GUIDANCE = {
    'claude-code': 'Upgrade Claude Code to a version supporting JSON inventory commands.',
    'github-copilot': 'Upgrade GitHub Copilot CLI to 1.0.85 or later for JSON inventory commands.',
    'codex': 'Upgrade Codex CLI to 0.138.0 or later for JSON inventory commands.',
}


def validate_plugin_options(install_azure_plugin=None, plugin_hosts=None):
    """Validate consent and normalize explicit hosts before binary installation."""
    if install_azure_plugin is not None and install_azure_plugin is not True:
        raise InvalidArgumentValueError('--install-azure-plugin is a switch; do not supply a true/false value.')
    if install_azure_plugin is None:
        if plugin_hosts is not None:
            raise InvalidArgumentValueError('--plugin-hosts requires --install-azure-plugin.')
        return None
    if not plugin_hosts or any(host not in HOST_IDS for host in plugin_hosts):
        raise InvalidArgumentValueError(
            '--install-azure-plugin requires --plugin-hosts with one or more of: ' + ', '.join(HOST_IDS))
    if _under_sudo():
        raise InvalidArgumentValueError(
            'Azure plugin setup cannot run under sudo. Run as the intended host user with writable binary paths.')
    return [host for host in HOST_IDS if host in plugin_hosts]


def _under_sudo():
    return bool(os.environ.get('SUDO_USER') or os.environ.get('SUDO_UID'))


def maybe_install_azure_plugin(cmd, install_azure_plugin=None, plugin_hosts=None):
    """Hint after both binaries succeed; only explicit flags authorize setup."""
    hosts = validate_plugin_options(install_azure_plugin, plugin_hosts)
    if install_azure_plugin is None:
        if (_under_sudo() or not sys.stdin.isatty() or
                cmd.cli_ctx.config.getboolean('core', 'disable_confirm_prompt', fallback=False)):
            return
        logger.warning('For optional Azure plugin setup, use --install-azure-plugin --plugin-hosts <host>.')
        return
    _disclose_setup()
    _install_selected_hosts(hosts)


def _install_selected_hosts(hosts):
    failures = []
    outcomes = []
    for host in hosts:
        try:
            installed = install_plugin(host)
        except KeyboardInterrupt:
            outcomes.append(f'{HOST_LABELS[host]}: interrupted; native state is uncertain.')
            # Cancellation must disclose partial state even with --only-show-errors.
            print(_setup_summary(outcomes), file=sys.stderr)
            raise
        except (ClientRequestError, ResourceNotFoundError, ValidationError) as ex:
            failures.append(ex)
            outcomes.append(f'{HOST_LABELS[host]}: failed. {ex}')
        else:
            status = ('installed; authentication/activation and hook trust may still be required' if installed else
                      'Azure already reported; plugin install skipped (a marketplace may have been added)')
            outcome = f'{HOST_LABELS[host]}: {status}.'
            outcomes.append(outcome)
            print(outcome, file=sys.stderr)
            if installed:
                print(_LIFECYCLE_GUIDANCE[host], file=sys.stderr)
    if failures:
        raise type(failures[0])(_setup_summary(outcomes)) from None


def _setup_summary(outcomes):
    summary = '\n'.join(outcomes)
    return ('Azure plugin setup did not complete for all selected hosts. '
            f'kubectl and kubelogin remain installed.\n{summary}\n'
            "Inspect and recover using each host's native plugin commands. "
            'No automatic retry or rollback was attempted.')


def _disclose_setup():
    # Consent context must remain visible even with --only-show-errors.
    print(
        'Installing the full Azure plugin (skills, MCP configuration and hooks) in native user/global scope, '
        'not repository scope. New installs require an installed host CLI and Node.js 22+ with npx on PATH. '
        'Azure authentication, MCP activation, hook trust and sovereign-cloud setup may still be required.\n'
        'Reported existing Azure plugins, including disabled ones, stay unchanged. Inventory absence authorizes '
        'native installation and enablement, including changes to hidden/stale preferences or registrations.\n'
        '@azure/mcp@latest is not pinned by the plugin version. Host policy, marketplace sources/pins and updates '
        'remain authoritative. Azure CLI installs no prerequisites and performs no Azure login or resource operations.',
        file=sys.stderr,
    )


def install_plugin(host_id: str) -> bool:
    """Install after consent; False means Azure was found and no plugin install ran.

    A marketplace may have been added before an existing installation became visible.
    Native inventory can hide stale registrations; consent covers native install-and-enable.
    """
    if host_id not in HOST_IDS:
        raise InvalidArgumentValueError(f'Unsupported Azure plugin host: {host_id}. Choose from {", ".join(HOST_IDS)}.')
    executable = get_safe_executable_path(_EXECUTABLES[host_id])
    if not executable:
        raise ResourceNotFoundError(_failure(host_id, 'prerequisite check',
                                             f'Install {_EXECUTABLES[host_id]} and make it available on PATH.'))
    args = ['plugin', 'list', '--available', '--json'] if host_id == 'codex' else ['plugin', 'list', '--json']
    inventory = _inventory(host_id, [executable, *args], 'plugin inventory')
    if _azure_registered(host_id, inventory):
        return False

    if host_id == 'github-copilot':
        _check_copilot_mcp(executable)
    if host_id == 'claude-code':
        marketplace = 'claude-plugins-official'
        source = 'anthropics/claude-plugins-official'
        flags = ['--scope', 'user']
    else:
        marketplace = 'azure-skills'
        source = 'microsoft/azure-skills'
        flags = ['--json'] if host_id == 'codex' else []

    markets = _inventory(host_id, [executable, 'plugin', 'marketplace', 'list', '--json'], 'marketplace inventory')
    if host_id == 'codex':
        markets = markets.get('marketplaces') if isinstance(markets, dict) else None
    origin = 'root' if host_id == 'codex' else 'source'
    if not isinstance(markets, list) or any(
            not isinstance(row, dict) or not _text(row.get('name')) or not _text(row.get(origin))
            for row in markets):
        raise ValidationError(_failure(host_id, 'marketplace inventory', 'Unrecognized native JSON schema.'))
    _check_runtime(host_id)
    if not any(row['name'] == marketplace for row in markets):
        _run(host_id, [executable, 'plugin', 'marketplace', 'add', source, *flags], 'marketplace add')
        # Adding a catalog can expose installed or live plugins hidden from the first inventory.
        inventory = _inventory(host_id, [executable, *args], 'plugin inventory')
        if _azure_registered(host_id, inventory):
            return False
    action = 'add' if host_id == 'codex' else 'install'
    _run(host_id, [executable, 'plugin', action, f'azure@{marketplace}', *flags], 'plugin install')
    return True


def _check_runtime(host_id):
    node = get_safe_executable_path('node')
    if not node or not get_safe_executable_path('npx'):
        raise ResourceNotFoundError(_failure(host_id, 'runtime prerequisite check',
                                             'Install Node.js 22 or later with node and npx available on PATH.'))
    result = _run(host_id, [node, '--version'], 'Node.js version check')
    version = re.fullmatch(r'v(\d+)\.\d+\.\d+', result.stdout.strip())
    if not version or int(version[1]) < 22:
        raise ValidationError(_failure(host_id, 'runtime prerequisite check',
                                       'Node.js 22 or later is required for a new Azure plugin installation. '
                                       f'Reported version: {_diagnostic(result.stdout)}'))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _azure_registered(host_id, inventory):
    error = _failure(host_id, 'plugin inventory', 'Unrecognized native JSON schema.')
    if host_id == 'codex':
        if not isinstance(inventory, dict) or not all(
                isinstance(inventory.get(key), list) for key in ('installed', 'available')):
            raise ValidationError(error)
        for key, installed in (('installed', True), ('available', False)):
            for row in inventory[key]:
                if (not isinstance(row, dict) or not _text(row.get('name')) or
                        not _text(row.get('marketplaceName')) or not isinstance(row.get('enabled'), bool)):
                    raise ValidationError(error)
                if (row.get('installed') is not installed or
                        row.get('pluginId') != f"{row['name']}@{row['marketplaceName']}"):
                    raise ValidationError(error)
        return any(row['name'] == 'azure' for row in inventory['installed'])

    identity = 'id' if host_id == 'claude-code' else 'name'
    origin = 'scope' if host_id == 'claude-code' else 'source'
    if not isinstance(inventory, list) or any(
            not isinstance(row, dict) or not _text(row.get(identity)) or
            not _text(row.get(origin)) or not isinstance(row.get('enabled'), bool)
            for row in inventory):
        raise ValidationError(error)
    return any(row[identity].split('@', 1)[0] == 'azure' for row in inventory)


def _check_copilot_mcp(executable):
    inventory = _inventory('github-copilot', [executable, 'mcp', 'list', '--json'], 'MCP inventory')
    servers = inventory.get('mcpServers') if isinstance(inventory, dict) else None
    if not isinstance(servers, dict) or any(
            not isinstance(row, dict) or not _text(row.get('source')) or not isinstance(row.get('enabled'), bool)
            for row in servers.values()):
        raise ValidationError(_failure('github-copilot', 'MCP inventory', 'Unrecognized native JSON schema.'))
    if 'azure' in servers:
        raise ValidationError(_failure('github-copilot', 'MCP inventory',
                                       'An existing azure MCP server could be shadowed by the Azure plugin. '
                                       'Resolve this collision manually before installing.'))


def _inventory(host_id, argv, operation):
    # All inventories can carry credentials: Git URLs as well as MCP args/env.
    result = _run(host_id, argv, operation, sensitive=True)
    # A warning may mean the host skipped unreadable configuration, not an empty inventory.
    if result.stderr.strip():
        detail = f'Native inventory warning: {_diagnostic(result.stderr, sensitive=True)}'
        raise ValidationError(_failure(host_id, operation, detail))
    try:
        return json.loads(result.stdout, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        detail = 'Invalid native JSON (malformed, too deeply nested or duplicate object members).'
        raise ValidationError(_failure(host_id, operation, detail)) from None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            # Do not put potentially sensitive keys or values in exception chains.
            raise ValueError('duplicate object member')
        result[key] = value
    return result


def _diagnostic(value, *, sensitive=False):
    if sensitive:
        return '[sensitive inventory output suppressed]'
    if isinstance(value, bytes):
        value = value.decode('utf-8', errors='replace')
    value = (value or '').strip()
    return value[:1500] + (' [truncated]' if len(value) > 1500 else '')


def _failure(host_id, operation, detail):
    return (f'{HOST_LABELS[host_id]}: {operation} failed. {detail} '
            "Inspect and recover using the host's native plugin commands; "
            'no automatic retry or rollback was attempted.')


def _stop_process_tree(process):
    # Own a POSIX session, or target only the Windows launcher's descendant tree.
    # This is not containment for a host that deliberately detaches its children.
    uncertain = False
    output = None
    try:
        if sys.platform == 'win32':
            taskkill = os.path.join(os.environ['SystemRoot'], 'System32', 'taskkill.exe')
            result = subprocess.run([taskkill, '/PID', str(process.pid), '/T', '/F'],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    timeout=5, check=False)
            uncertain = result.returncode != 0
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    except (OSError, subprocess.TimeoutExpired, KeyError):
        uncertain = True
    try:
        process.kill()
        output = process.communicate(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        uncertain = True
        try:
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass
    if uncertain:
        print('Native process-tree cleanup could not be confirmed; native state is uncertain. '
              "Inspect the host's running processes and recover using its native plugin commands.", file=sys.stderr)
    return output


def _safe_child_environment():
    environment = os.environ.copy()
    path = environment.get('PATH')
    if path is None:
        return environment
    try:
        cwd = os.path.normcase(os.path.realpath(os.getcwd()))
    except OSError:
        environment['PATH'] = ''
        return environment
    entries = []
    for entry in path.split(os.pathsep):
        candidate = entry.strip('"')
        if not candidate or not os.path.isabs(candidate):
            continue
        if os.path.normcase(os.path.realpath(candidate)) == cwd:
            continue
        entries.append(entry)
    environment['PATH'] = os.pathsep.join(entries)
    return environment


def _trusted_argv(host_id, argv, operation):
    if sys.platform == 'win32' or not os.path.isabs(argv[0]):
        return argv
    try:
        with open(argv[0], 'rb') as executable:
            shebang = executable.readline(256).rstrip(b'\r\n')
    except OSError:
        return argv
    if shebang != b'#!/usr/bin/env node':
        return argv
    node = get_safe_executable_path('node')
    if not node:
        raise ResourceNotFoundError(_failure(
            host_id, operation, 'Install Node.js 22 or later with node and npx available on PATH.'))
    return [node, *argv]


def _run(host_id, argv, operation, timeout=300, *, sensitive=False):
    argv = _trusted_argv(host_id, argv, operation)
    try:
        windows = sys.platform == 'win32'
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   encoding='utf-8', errors='replace', env=_safe_child_environment(),
                                   start_new_session=not windows,
                                   creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0)
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt) as ex:
            output = _stop_process_tree(process)
            if isinstance(ex, subprocess.TimeoutExpired) and output is not None:
                # Windows reader threads only return partial output after EOF.
                ex.stdout, ex.stderr = output
            raise
        finally:
            # POSIX has no pipe-reader threads. On Windows communicate owns and
            # closes its pipes; closing them here after failed cleanup can block.
            if not windows:
                process.stdout.close()
                process.stderr.close()
        result = subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)
    except subprocess.TimeoutExpired as ex:
        detail = (f'timed out after {timeout}s. {_diagnostic(ex.stdout, sensitive=sensitive)} '
                  f'{_diagnostic(ex.stderr, sensitive=sensitive)}')
        raise ClientRequestError(_failure(host_id, operation, detail)) from (None if sensitive else ex)
    except OSError as ex:
        detail = _diagnostic(str(ex), sensitive=sensitive)
        raise ClientRequestError(_failure(host_id, operation, detail)) from (None if sensitive else ex)
    if result.returncode:
        detail = (f'exit {result.returncode}. {_diagnostic(result.stdout, sensitive=sensitive)} '
                  f'{_diagnostic(result.stderr, sensitive=sensitive)}')
        # Match a single parser-error line, not arbitrary policy or inventory text.
        if sensitive and re.search(
                r'(?im)^[ \t]*error:[ \t]*(?:unknown|unrecognized|unsupported|unexpected) '
                r'''(?:command|subcommand|option|argument|flag)[ \t]+['"`]''', result.stderr):
            detail += (' The host rejected a required JSON inventory command or option. ' +
                       _HOST_UPGRADE_GUIDANCE[host_id])
        raise ClientRequestError(_failure(host_id, operation, detail))
    return result
