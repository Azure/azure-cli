# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import re
from collections.abc import Mapping

from azure.cli.core.breaking_change import (AzCLILogicChange, AzCLIOtherChange, register_command_deprecate,
                                            register_conditional_breaking_change, register_output_breaking_change)

# The target version of every pre-announcement in this file: the CLI's breaking change release in June 2027.
# The messages are custom, so they include it too, as TARGET_TEXT.
TARGET_VERSION = '2.100.0'
TARGET_TEXT = f'{TARGET_VERSION} (June 2027)'

register_output_breaking_change(
    'batch pool node-counts list',
    description="Every pool's 'dedicated' and 'lowPriority' groups will each have two new counts: 'deallocated' and "
                "'deallocating'. If you deallocate nodes, other counts can change too",
    target_version=TARGET_VERSION,
    guide=f"Before {TARGET_TEXT}, allow both new keys in strict JSON checks, and with '-o tsv', name each count in "
          "'--query' instead of printing a whole group"
)

register_command_deprecate(
    'batch pool usage-metrics list',
    target_version=TARGET_VERSION,
    message=f"This command has been deprecated and will be removed in {TARGET_TEXT}. The Azure Batch "
            "service retired the pool usage metrics API on September 30, 2024, so this command always returns an "
            "error. For more information, see https://github.com/Azure/Batch/issues/140."
)

# Printed by validate_retained_data_option only when the value 'retaineddata' is used
RETAINED_DATA_TAG = 'retaineddata'


def _register_retained_data_removal(command, option):
    register_conditional_breaking_change(RETAINED_DATA_TAG, AzCLIOtherChange(
        command,
        f"The value 'retaineddata' of '{option}' has been deprecated and will be removed in {TARGET_TEXT}, "
        "because Azure Batch API version 2026-10-01 removes it. Upload task data to Azure Storage in your task "
        "and use 'taskcompletion' instead.",
        arg=option,
        target_version=TARGET_VERSION))


_register_retained_data_removal('batch pool resize', '--node-deallocation-option')
_register_retained_data_removal('batch node delete', '--node-deallocation-option')
_register_retained_data_removal('batch node reboot', '--node-reboot-option')

# Printed by validate_true_false_option only when the option gets a value other than 'true' (any letter case)
TRUE_FALSE_TAG = 'truefalse'

register_conditional_breaking_change(TRUE_FALSE_TAG, AzCLILogicChange(
    'batch application set',
    "'--allow-updates false' will stop package versions from being overwritten",
    target_version=TARGET_VERSION,
    detail="From then on, only 'true' or 'false' (any letter case) will be accepted, and '--allow-updates' alone will "
           "mean 'true'. Today any value except an empty one lets package versions be overwritten, even 'false'. To "
           f"keep allowing overwrites, use 'true' before {TARGET_TEXT}."))
register_conditional_breaking_change(TRUE_FALSE_TAG, AzCLILogicChange(
    'batch account create',
    "'--mi-system-assigned false' will create the account without a system-assigned identity",
    target_version=TARGET_VERSION,
    detail="From then on, only 'true' or 'false' (any letter case) will be accepted, and '--mi-system-assigned' alone "
           "will mean 'true'. Today any value except an empty one gives the account a system-assigned identity, even "
           "'false', unless a user-assigned identity is also given. To keep getting a system-assigned identity, use "
           f"'true' before {TARGET_TEXT}."))

# The pre-announcements below depend on the request: warn_breaking_changes (_validators.py) prints them just before it's
# sent, only when their condition is true. By tag, a function of the command's name and the request's arguments.
CONDITIONS = {}


def _register_if(condition, tag, change):
    CONDITIONS[tag] = condition
    register_conditional_breaking_change(tag, change)


def _sets_node_communication_mode(command, request):
    return bool(_pool_values(command, request, 'targetNodeCommunicationMode'))


for _command in [f'batch {group} {action}' for group in ('pool', 'job', 'job-schedule')
                 for action in ('create', 'set', 'reset')]:
    _register_if(_sets_node_communication_mode, 'jsonfilemode', AzCLIOtherChange(
        _command,
        "When the request includes 'targetNodeCommunicationMode' from '--json-file' (for a pool, or for an auto pool "
        f"in a job or job schedule), Azure CLI {TARGET_TEXT} will leave it out of the request, because Azure Batch API "
        "version 2026-10-01 doesn't have the property. Remove it from the file." + (
            " If the file sets nothing else, remove the command: nothing will be left to update."
            if _command == 'batch pool set' else ""),
        arg='--json-file',
        target_version=TARGET_VERSION))

# The commands whose request can describe a new pool: 'pool create', and the others for an auto pool
_NEW_POOL_COMMANDS = ['batch pool create'] + [
    f'batch {group} {action}' for group in ('job', 'job-schedule') for action in ('create', 'set', 'reset')]


def _sets_resource_tags(command, request):
    return bool(_pool_values(command, request, 'resourceTags'))


# Not for 'pool set' and 'pool reset', which can't set resourceTags with today's API version
for _command in _NEW_POOL_COMMANDS:
    _register_if(_sets_resource_tags, 'jsonfiletags', AzCLIOtherChange(
        _command,
        "When the request includes 'resourceTags' from '--json-file' (for a pool, or for an auto pool in a job or job "
        f"schedule), the command will fail in {TARGET_TEXT}, because Azure Batch API version 2026-10-01 doesn't have "
        "the property. Remove it from the file by then. To tag a pool, create it with a Bicep file or an ARM template "
        "and set 'tags' on it. Jobs and job schedules can use that pool instead of an auto pool. For more information, "
        "see https://learn.microsoft.com/azure/templates/microsoft.batch/batchaccounts/pools.",
        arg='--json-file',
        target_version=TARGET_VERSION))


def _sets_certificates(command, request):
    """Whether a pool gets certificates. An empty list doesn't count, because 2.100.0 leaves it out of the request."""
    return any(_pool_values(command, request, 'certificateReferences'))


# Not for 'pool reset', which always sends an empty list
for _command in _NEW_POOL_COMMANDS + ['batch pool set']:
    _register_if(_sets_certificates, 'jsonfilecertificates', AzCLIOtherChange(
        _command,
        "When the request includes certificates in 'certificateReferences' from '--json-file', the command will fail "
        f"in Azure CLI {TARGET_TEXT}, because Azure Batch retired certificates in February 2024, and its API version "
        "2026-10-01 doesn't have the property. Remove it from the file by then. " + (
            "If the file sets nothing else, remove the command: nothing will be left to update. "
            if _command == 'batch pool set' else "") +
        "If your nodes need certificates, create a new pool from a Bicep file or an ARM template, with a user-assigned "
        "managed identity and the Key Vault VM extension, and let jobs and job schedules use it instead of an auto "
        "pool: see https://learn.microsoft.com/azure/batch/batch-certificate-migration-guide.",
        arg='--json-file',
        target_version=TARGET_VERSION))

# Where the body of a request describes a pool, by command group
_AUTO_POOL = ('poolInfo', 'autoPoolSpecification', 'pool')
_POOL_PATHS = {'pool': (), 'job': _AUTO_POOL, 'job-schedule': ('jobSpecification',) + _AUTO_POOL}


def _pool_values(command, request, name):
    """The values that a request gives to a pool property, for a pool or for the auto pool of a job or job schedule.
    Property names match in any letter case."""
    values = request.values()
    for key in _POOL_PATHS[command.split()[1]] + (name,):
        values = [value for item in values if isinstance(item, Mapping)
                  for item_key, value in item.items() if item_key.lower() == key.lower()]
    return values


def _formula_sets_retained_data(command, request):
    """Whether an autoscale formula sets the node deallocation option, also by its old name, to 'retaineddata'."""
    formulas = _pool_values(command, request, 'autoScaleFormula') + [request.get('auto_scale_formula')]
    return any(re.search(r'\$(Node|TVM)DeallocationOption\s*=\s*retaineddata\b', str(formula), re.IGNORECASE)
               for formula in formulas)


for _command in _NEW_POOL_COMMANDS + ['batch pool autoscale enable', 'batch pool autoscale evaluate']:
    _register_if(_formula_sets_retained_data, 'retaineddataformula', AzCLIOtherChange(
        _command,
        "When an autoscale formula sets '$NodeDeallocationOption' (or '$TVMDeallocationOption', its old name) to "
        f"'retaineddata', this command may fail from {TARGET_TEXT} on, because Azure Batch API version 2026-10-01 "
        "removes the value. Upload task data to Azure Storage in your task and use 'taskcompletion' in the formula "
        "instead.",
        target_version=TARGET_VERSION))

# The pre-announcements below depend on the answer: warn_breaking_changes prints them before the output, only when their
# condition is true. By tag, a function of the command's name, the request's arguments and the answer.
ANSWER_CONDITIONS = {}


def _register_if_answer(condition, tag, change):
    ANSWER_CONDITIONS[tag] = condition
    register_conditional_breaking_change(tag, change)


def _has_offline_node(command, request, answer):  # pylint: disable=unused-argument
    """Whether a node is 'offline', or --filter names that state. Other runs don't warn, because most people never
    deallocate nodes: az batch has no command for it."""
    return "'offline'" in str(request.get('filter')).lower() or any(
        node.get('state') == 'offline' for node in _resources(answer))


for _command in ['batch node list', 'batch node show']:
    _register_if_answer(_has_offline_node, 'nodestates', AzCLIOtherChange(
        _command,
        f"If you deallocate nodes, the output will change in {TARGET_TEXT}: these nodes can show the new states "
        "'deallocated' and 'deallocating' instead of the state they show today, also in the '--filter' of 'az batch "
        "node list'. By then, make scripts that check these nodes' state handle both new states, for example with "
        "'--query'. 'deallocating' means that it isn't finished yet.",
        target_version=TARGET_VERSION))


def _resources(answer):
    """The resources in an answer, which has one of them or a list."""
    return [item for item in (answer if isinstance(answer, list) else [answer]) if isinstance(item, Mapping)]


def _has_usage_stats(command, request, answer):  # pylint: disable=unused-argument
    """Whether a pool has stats.usageStats. Pools only have stats with --expand stats."""
    return any('usageStats' in (pool.get('stats') or {}) for pool in _resources(answer))


for _command in ['batch pool list', 'batch pool show']:
    _register_if_answer(_has_usage_stats, 'usagestats', AzCLIOtherChange(
        _command,
        f"The output will be changed in {TARGET_VERSION}. 'stats.usageStats' will be removed, because Azure Batch API "
        "version 2026-10-01 doesn't return it. 'stats.resourceStats' stays. Stop reading 'stats.usageStats' before "
        f"{TARGET_TEXT}.",
        target_version=TARGET_VERSION))
