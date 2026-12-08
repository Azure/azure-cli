# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

from azure.cli.core.breaking_change import (AzCLILogicChange, AzCLIOtherChange, register_command_deprecate,
                                            register_conditional_breaking_change, register_output_breaking_change)

# The target version of every pre-announcement in this file: the CLI's breaking change release in June 2027.
# The messages are custom, so they include it too, as TARGET_TEXT.
TARGET_VERSION = '2.100.0'
TARGET_TEXT = f'{TARGET_VERSION} (June 2027)'

register_command_deprecate(
    'batch pool usage-metrics list',
    target_version=TARGET_VERSION,
    message=f"This command has been deprecated and will be removed in {TARGET_TEXT}. The Azure Batch "
            "service retired the pool usage metrics API on September 30, 2024, so this command always returns an "
            "error. For more information, see https://github.com/Azure/Batch/issues/140."
)

register_output_breaking_change(
    'batch pool reset',
    description="'az batch pool reset' will print the pool in the same format as 'az batch pool show'",
    target_version=TARGET_VERSION,
    guide=f"Update scripts that read this output before {TARGET_TEXT}; 'az batch pool show' already prints that "
          "format"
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
