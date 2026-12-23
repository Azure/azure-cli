# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
"""The options of every `az batch` command, compared with a list saved in data/options_snapshot.json.

Customers notice when an option is added, removed or renamed, becomes required, takes other values, gets another
default or does something else with its value (a flag that sets false instead of true), and when a command or option
is deprecated or its help announces a breaking change. Most data-plane options are generated from the azure-batch SDK
(_command_type.py), so an SDK update can change them without any change in this module. This test builds each
command's parser with the same steps as `az <command>` (AzCliCommandInvoker.execute) and compares what it would accept
with the saved list. Options that azure-cli adds to every command (--debug, --output, --query, --subscription, ...)
are left out.

The data-plane commands check what the SDK requires when they run, not in argparse (BatchArgumentTree in
_command_type.py; --json-file skips the check). "sdk_required" marks the options a command asks for when none is
given, and "requires" lists the options it asks for when only that option is given. Hidden fields that a validator
fills from another option (`pool create --image` fills --publisher, --offer, ...) can't be given, so their list is
"requires_when_filled".

To write the file instead (for example after a change that should change options), set
BATCH_UPDATE_OPTIONS_SNAPSHOT=1, run the test, and review the diff.
"""

import argparse
import json
import os
import re
import unittest
from unittest import mock

from knack.arguments import ArgumentsContext, IgnoreAction
from knack.deprecation import Deprecated
from knack.events import (EVENT_INVOKER_CMD_TBL_LOADED, EVENT_INVOKER_POST_CMD_TBL_CREATE,
                          EVENT_INVOKER_PRE_CMD_TBL_CREATE)
from knack.parser import CLICommandParser
from azure.cli.core.breaking_change import (MergedStatusTag, UpcomingBreakingChangeTag,
                                            _argument_breaking_change_action)
from azure.cli.core.commands.events import (EVENT_INVOKER_POST_LOAD_ARGUMENTS, EVENT_INVOKER_PRE_CMD_TBL_TRUNCATE,
                                            EVENT_INVOKER_PRE_LOAD_ARGUMENTS)
from azure.cli.core.mock import DummyCli
from azure.cli.core.util import rmtree_with_retry
from azure.cli.command_modules.batch._command_type import BatchArgumentTree

SNAPSHOT = os.path.join(os.path.dirname(__file__), 'data', 'options_snapshot.json')
UPDATE_SNAPSHOT = os.environ.get('BATCH_UPDATE_OPTIONS_SNAPSHOT') == '1'
# Options azure-cli adds to every command, besides the global ones (--debug, --output, ...)
CORE_OPTIONS = {'help', 'cmd', '_subscription', '_change_reference', '_acquire_policy_token'}
# Data-plane options list the SDK's enum values in their help, for example 'Known values are: "a", "b", and "c".'
KNOWN_VALUES = re.compile(r'Known values are: (.*?)\.(?:\s|$)')
# argparse's actions by exact class ('extend' subclasses 'append'), and the bare Action that a notice wrapper gets when
# no action is given: its wrapper stores the value
ARGPARSE_ACTIONS = argparse.ArgumentParser()._registries['action']  # pylint: disable=protected-access
ARGPARSE_KINDS = {argparse.Action: 'store', **{cls: name for name, cls in ARGPARSE_ACTIONS.items() if name}}
# Subclasses of an option's own action that knack (deprecated, preview and experimental arguments and options) and
# azure-cli core (breaking changes) make to show their notices; they can be stacked
NOTICE_WRAPPERS = {('knack.arguments', 'DeprecatedArgumentAction'), ('knack.arguments', 'DeprecatedOptionAction'),
                   ('knack.arguments', 'PreviewArgumentAction'), ('knack.arguments', 'ExperimentalArgumentAction'),
                   ('azure.cli.core.breaking_change', 'ArgumentBreakingChangeAction')}


def _status(info):
    """Deprecations and pre-announced breaking changes set on a command or option: the tag and message az shows in the
    help and when the command or option is used, and their settings. A MergedStatusTag holds several and joins them in
    no fixed order, so they are sorted."""
    status = []
    for tag in info.tags if isinstance(info, MergedStatusTag) else [info]:
        entry = {'tag': tag._get_tag(tag), 'message': tag._get_message(tag)}  # pylint: disable=protected-access
        # Settings as given, not their effect at this CLI version: hidden() would change when azure-cli releases the
        # hide version
        entry.update({name: getattr(tag, name) for name in ('redirect', 'hide', 'expiration', 'always_display')
                      if getattr(tag, name, None)})
        status.append(entry)
    return sorted(status, key=lambda entry: json.dumps(entry, sort_keys=True))


def _kind(action):
    """The option's own action, under any notice wrappers: argparse's name for it (store_true, append, ...) or the
    class name of a custom action."""
    cls = type(action)
    while (cls.__module__, cls.__name__) in NOTICE_WRAPPERS:
        cls = cls.__bases__[0]
    return ARGPARSE_KINDS.get(cls, cls.__name__)


def _json(value):
    """The value as it reads in JSON, or its repr if it isn't JSON."""
    try:
        return json.loads(json.dumps(value))
    except TypeError:
        return repr(value)


def _argument_tree(command):
    """The BatchArgumentTree of a data-plane command with a request body, found through its argument loader."""
    for cell in getattr(command.arguments_loader, '__closure__', None) or ():  # The AzureBatchDataPlaneCommand
        tree = getattr(cell.cell_contents, 'parser', None)
        if isinstance(tree, BatchArgumentTree) and tree._request_param:  # pylint: disable=protected-access
            return tree
    return None


def _sdk_requirements(command):
    """What the command asks for when it runs, from its own check (BatchArgumentTree._parse): the options it requires
    when none is given, and for each option, the other options it requires when only that one is given."""
    tree = _argument_tree(command)
    if tree is None:
        return set(), {}
    names = [name for name, _ in tree]

    def required(given=None):
        namespace = argparse.Namespace(**{name: name == given or None for name in names})
        return set(tree._parse(namespace, tree._request_param['name'], True))  # pylint: disable=protected-access

    always = required()
    return always, {name: required(name) - always - {name} for name in names}


def _option(action, sdk_required, requires):
    """What a customer can see and pass for one option, leaving out what isn't set. `requires` names options."""
    option = {}
    if action.required:
        option['required'] = True
    if action.dest in sdk_required:
        option['sdk_required'] = True
    if requires:
        option['requires_when_filled' if isinstance(action, IgnoreAction) else 'requires'] = requires
    if action.choices is not None:
        option['choices'] = list(action.choices)
    known_values = KNOWN_VALUES.search(action.help) if isinstance(action.help, str) else None
    if known_values:
        option['known_values'] = re.findall(r'"([^"]*)"', known_values.group(1))
    # A flag's default matters too: the data-plane commands send False, but leave out None
    if action.default is not None:
        option['default'] = _json(action.default)
    if action.nargs is not None:
        option['nargs'] = action.nargs
    kind = _kind(action)
    if kind != 'store':
        option['kind'] = kind
    # Kept when it's 0 or False too: store_true and store_false differ in it
    if action.const is not None:
        option['const'] = _json(action.const)
    if action.type is not None:
        option['type'] = getattr(action.type, '__name__', repr(action.type))
    if action.help == argparse.SUPPRESS:
        option['hidden'] = True
    if getattr(action, 'deprecate_info', None):
        option['status'] = _status(action.deprecate_info)
    deprecated_names = {str(name): _status(name.deprecate_info) for name in action.option_strings
                        if getattr(name, 'deprecate_info', None)}
    if deprecated_names:
        option['deprecated_names'] = deprecated_names
    return option


def _command(cli, name):
    """Build the command's parser the way `az <name> ...` does, without running the command."""
    invoker = cli.invocation_cls(cli_ctx=cli, commands_loader_cls=cli.commands_loader_cls,
                                 parser_cls=cli.parser_cls, help_cls=cli.help_cls)
    cli.invocation = invoker
    loader = invoker.commands_loader
    args = name.split()
    cli.raise_event(EVENT_INVOKER_PRE_CMD_TBL_CREATE, args=args)
    loader.load_command_table(args)
    cli.raise_event(EVENT_INVOKER_PRE_CMD_TBL_TRUNCATE, load_cmd_tbl_func=loader.load_command_table, args=args)
    names = sorted(command for command in loader.command_table if command.startswith('batch '))
    if name not in loader.command_table:
        return names, None, None
    invoker.data['command_string'] = name
    loader.command_table = {name: loader.command_table[name]}
    loader.command_name = name
    cli.raise_event(EVENT_INVOKER_PRE_LOAD_ARGUMENTS, commands_loader=loader)
    loader.load_arguments(name)
    cli.raise_event(EVENT_INVOKER_POST_LOAD_ARGUMENTS, commands_loader=loader)
    cli.raise_event(EVENT_INVOKER_POST_CMD_TBL_CREATE, commands_loader=loader)
    invoker.parser.cli_ctx = cli
    invoker.parser.load_command_table(loader)
    cli.raise_event(EVENT_INVOKER_CMD_TBL_LOADED, cmd_tbl=loader.command_table, parser=invoker.parser)
    return names, loader.command_table[name], invoker.parser.subparser_map.get(name)


def _snapshot(cli, names=None):
    """The options of the given commands, or of every `az batch` command."""
    snapshot = {}
    for name in names or _command(cli, 'batch')[0]:
        _, command, parser = _command(cli, name)
        if parser is None:  # Expired: knack leaves it out of the parser, so az doesn't offer it
            continue
        global_options = {action.dest for parent in parser.parents for action in parent._actions}
        sdk_required, requires = _sdk_requirements(command)
        option_names = {action.dest: action.option_strings[0] for action in parser._actions if action.option_strings}
        entry = {}
        if command.deprecate_info:
            entry['status'] = _status(command.deprecate_info)
        entry['options'] = {
            ' '.join(action.option_strings): _option(
                action, sdk_required, sorted(option_names.get(dest, dest) for dest in requires.get(action.dest, ())))
            for action in parser._actions
            if action.dest not in global_options and action.dest not in CORE_OPTIONS}
        entry['options'] = dict(sorted(entry['options'].items()))
        snapshot[name] = entry
    return snapshot


def _dumps(snapshot):
    """JSON with one line for each option, so a change shows as a one-line diff."""
    commands = []
    for name, entry in snapshot.items():
        lines = [f'    {json.dumps(key)}: {json.dumps(value)}' for key, value in entry.items() if key != 'options']
        options = ',\n'.join(f'      {json.dumps(key)}: {json.dumps(value)}' for key, value in entry['options'].items())
        lines.append('    "options": {\n' + options + '\n    }')
        commands.append(f'  {json.dumps(name)}: {{\n' + ',\n'.join(lines) + '\n  }')
    return '{\n' + ',\n'.join(commands) + '\n}\n'


def _same(old, new):
    """Equal as JSON, which tells 0 and 1 from false and true (Python's == doesn't)."""
    return json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True)


def _differences(saved, current):
    differences = []
    for name in sorted(set(saved) | set(current)):
        if name not in current:
            differences.append(f'removed command: {name}')
            continue
        if name not in saved:
            differences.append(f'added command: {name} {json.dumps(current[name])}')
            continue
        before, after = saved[name], current[name]
        if not _same(before.get('status'), after.get('status')):
            differences.append(f'{name}: status {json.dumps(before.get("status"))} -> '
                               f'{json.dumps(after.get("status"))}')
        for option in sorted(set(before['options']) | set(after['options'])):
            old, new = before['options'].get(option), after['options'].get(option)
            if _same(old, new):
                continue
            if new is None:
                differences.append(f'{name}: removed {option} {json.dumps(old)}')
            elif old is None:
                differences.append(f'{name}: added {option} {json.dumps(new)}')
            else:
                differences.append(f'{name}: changed {option} {json.dumps(old)} -> {json.dumps(new)}')
    return differences


class TestBatchOptionsSnapshot(unittest.TestCase):

    def _cli(self):
        # No defaults from AZURE_BATCH_* or AZURE_DEFAULTS_* environment variables or the CLI config, and no command
        # log files (the commands don't run, so nothing would close them)
        environ = {name: value for name, value in os.environ.items()
                   if not name.startswith(('AZURE_BATCH_', 'AZURE_DEFAULTS_'))}
        environ['AZURE_LOGGING_ENABLE_LOG_FILE'] = 'false'
        # Only this module's commands: an installed extension can add or override `az batch` commands
        for patch in (mock.patch.dict(os.environ, environ, clear=True),
                      mock.patch('azure.cli.core.extension.get_extensions', return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)
        cli = DummyCli(random_config_dir=True)
        self.addCleanup(cli.env_patch.stop)
        self.addCleanup(rmtree_with_retry, cli.config.config_dir)
        return cli

    def test_batch_options_match_snapshot(self):
        current = _snapshot(self._cli())
        if UPDATE_SNAPSHOT:
            with open(SNAPSHOT, 'w', encoding='utf-8', newline='\n') as f:
                f.write(_dumps(current))
            self.skipTest(f'Wrote {SNAPSHOT}')
        with open(SNAPSHOT, encoding='utf-8') as f:
            saved = json.load(f)

        differences = _differences(saved, current)
        if differences:
            self.fail('The az batch options changed. If that is intended, update ' + SNAPSHOT +
                      ' (set BATCH_UPDATE_OPTIONS_SNAPSHOT=1 and run this test):\n' + '\n'.join(differences))

    def test_batch_options_snapshot_finds_changes(self):
        saved = {'batch pool show': {'options': {'--pool-id': {'required': True}, '--select': {'nargs': '+'}}},
                 'batch pool list': {'options': {}}}
        current = {'batch pool show': {'status': [{'tag': '[Deprecated]', 'message': 'Deprecated.'}],
                                       'options': {'--pool-id': {}, '--expand': {'nargs': '+'}}},
                   'batch pool delete': {'options': {}}}

        self.assertEqual(_differences(saved, current), [
            'added command: batch pool delete {"options": {}}',
            'removed command: batch pool list',
            'batch pool show: status null -> [{"tag": "[Deprecated]", "message": "Deprecated."}]',
            'batch pool show: added --expand {"nargs": "+"}',
            'batch pool show: changed --pool-id {"required": true} -> {}',
            'batch pool show: removed --select {"nargs": "+"}'])
        # Compared as JSON: a const or default that changes from 0 to False is a change
        self.assertEqual(_differences({'batch pool list': {'options': {'--a': {'const': 0}}}},
                                      {'batch pool list': {'options': {'--a': {'const': False}}}}),
                         ['batch pool list: changed --a {"const": 0} -> {"const": false}'])

        # A flag that defaults to False (sent in a request body) is recorded, unlike one that defaults to None; its
        # action and const tell store_true from store_false
        parser = argparse.ArgumentParser()
        self.assertEqual(_option(parser.add_argument('--a', action='store_true'), set(), []),
                         {'default': False, 'nargs': 0, 'kind': 'store_true', 'const': True})
        self.assertEqual(_option(parser.add_argument('--b', action='store_true', default=None), set(), []),
                         {'nargs': 0, 'kind': 'store_true', 'const': True})
        store_false = parser.add_argument('--c', action='store_false', default=None)
        self.assertEqual(_option(store_false, set(), []), {'nargs': 0, 'kind': 'store_false', 'const': False})

        # Notices merged into one tag are listed in a fixed order
        cli = mock.Mock(enable_color=False)
        notices = [UpcomingBreakingChangeTag(cli, 'command', 'batch pool reset', message_func=lambda _, text=text: text)
                   for text in ('B notice', 'A notice')]
        self.assertEqual(_status(MergedStatusTag(cli, *notices)),
                         [{'tag': '[Breaking Change]', 'message': 'A notice'},
                          {'tag': '[Breaking Change]', 'message': 'B notice'}])

        # Settings are saved as given: a hide version is kept even after this CLI version reaches it
        cli.get_cli_version.return_value = '2.100.0'
        notices = [Deprecated(cli, 'option', '--a', redirect='--b', hide='2.99.0', message_func=lambda _: 'Old.'),
                   UpcomingBreakingChangeTag(cli, 'option', '--c', message_func=lambda _: 'New.', always_display=True)]
        self.assertTrue(notices[0].hidden())
        self.assertEqual(_status(notices[0]),
                         [{'tag': '[Deprecated]', 'message': 'Old.', 'redirect': '--b', 'hide': '2.99.0'}])
        self.assertEqual(_status(notices[1]),
                         [{'tag': '[Breaking Change]', 'message': 'New.', 'always_display': True}])

        # The kind is the option's own action: 'extend' isn't 'append', a custom class keeps its name, and the notice
        # wrappers that knack and azure-cli core stack on it are looked through (a bare Action under them stores)
        # pylint: disable=protected-access
        context = ArgumentsContext(mock.Mock(cli_ctx=cli), 'batch pool create')
        wrapped = context._handle_deprecations('d', action=type(store_false),
                                               deprecate_info=Deprecated(cli, 'argument', '--d'))
        wrapped = context._handle_previews('d', is_preview=True, action=wrapped)['action']
        wrapped = _argument_breaking_change_action(cli, UpcomingBreakingChangeTag(cli, 'argument', '--d'), wrapped)
        bare = context._handle_deprecations('e', deprecate_info=Deprecated(cli, 'argument', '--e'))
        self.assertEqual([_kind(parser.add_argument(name, **kwargs)) for name, kwargs in [
            ('--d', {'action': wrapped}), ('--e', {'action': bare}), ('--f', {'action': 'extend', 'nargs': '+'}),
            ('--g', {'action': IgnoreAction})]], ['store_false', 'store', 'extend', 'IgnoreAction'])

        # A deprecated alias keeps its notice, so a changed setting shows (here an expiration not reached yet)
        def alias_option(expiration):
            argument = mock.Mock(options={'dest': 'h'}, options_list=[
                '--h', Deprecated(cli, 'option', '--old-h', redirect='--h', expiration=expiration)])
            return _option(CLICommandParser._add_argument(argparse.ArgumentParser(), argument), set(), [])

        message = "This option has been deprecated and will be removed in version '3.0.0'. Use '--h' instead."
        self.assertEqual(alias_option('3.0.0'), {'deprecated_names': {'--old-h': [
            {'tag': '[Deprecated]', 'message': message, 'redirect': '--h', 'expiration': '3.0.0'}]}})
        self.assertNotEqual(alias_option('3.1.0'), alias_option('3.0.0'))

        # A command whose deprecation has expired isn't in the parser (knack): the snapshot leaves it out, as a removed
        # command, instead of failing
        cli, expired = self._cli(), []

        def expire(cli_ctx, commands_loader, **_):
            if 'batch pool show' in commands_loader.command_table:
                commands_loader.command_table['batch pool show'].deprecate_info = Deprecated(
                    cli_ctx, 'command', 'batch pool show', expiration='2.0.0')
                expired.append('batch pool show')

        cli.register_event(EVENT_INVOKER_POST_CMD_TBL_CREATE, expire)
        self.assertEqual(list(_snapshot(cli, ['batch pool list', 'batch pool show'])), ['batch pool list'])
        self.assertEqual(expired, ['batch pool show'])
