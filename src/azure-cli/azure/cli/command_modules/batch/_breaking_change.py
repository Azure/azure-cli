# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

from azure.cli.core.breaking_change import (AzCLILogicChange, AzCLIOtherChange, register_command_deprecate,
                                            register_conditional_breaking_change)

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
# Printed by resize_pool (custom.py) only when it ignores a condition. The second one is for --abort
register_conditional_breaking_change('ifmatch', AzCLIOtherChange(
    'batch pool resize',
    "This command ignores '--if-match' and '--if-none-match' today, so the pool changes even if the condition isn't "
    f"met. From {TARGET_TEXT} on, the command will fail in that case. Until then, use '--if-unmodified-since' or "
    "'--if-modified-since' with 'lastModified' from 'az batch pool show' instead.",
    target_version=TARGET_VERSION))
register_conditional_breaking_change('ifmatchabort', AzCLIOtherChange(
    'batch pool resize',
    "With '--abort', this command ignores '--if-match', '--if-none-match', '--if-modified-since' and "
    f"'--if-unmodified-since' today, so the resize stops even if the condition isn't met. From {TARGET_TEXT} on, the "
    "command will fail in that case. Until then, check the pool's 'eTag' or 'lastModified' with 'az batch pool show' "
    "first.",
    target_version=TARGET_VERSION))
# Printed by replace_task (custom.py) only when it ignores a condition
register_conditional_breaking_change('ifmatch', AzCLIOtherChange(
    'batch task reset',
    "This command ignores '--if-match' and '--if-none-match' today, so the task changes even if the condition isn't "
    f"met. From {TARGET_TEXT} on, the command will fail in that case. Until then, use '--if-unmodified-since' or "
    "'--if-modified-since' with 'lastModified' from 'az batch task show' instead.",
    target_version=TARGET_VERSION))

# Printed by create_account (custom.py) only when it ignores the key
register_conditional_breaking_change('encryptionkey', AzCLIOtherChange(
    'batch account create',
    "Without '--encryption-key-source', this command ignores '--encryption-key-identifier' today, so the account gets "
    "a Microsoft-managed key. To switch it to your key, run 'az batch account set' with both options. For new "
    f"accounts, add '--encryption-key-source Microsoft.KeyVault'. From {TARGET_TEXT} on, this command will use the "
    "key without that option, and fail if the account can't use it.",
    target_version=TARGET_VERSION))
# Printed by update_account (custom.py) only when it ignores the key
register_conditional_breaking_change('encryptionkey', AzCLIOtherChange(
    'batch account set',
    "Without '--encryption-key-source', this command ignores '--encryption-key-identifier' today, so the account keeps "
    "its current encryption key. To use the new key, add '--encryption-key-source Microsoft.KeyVault'. From "
    f"{TARGET_TEXT} on, this command will use the key without that option, and fail if the account can't use it.",
    target_version=TARGET_VERSION))

# Printed by replace_pool (custom.py) only when it ignores start task options
register_conditional_breaking_change('starttask', AzCLIOtherChange(
    'batch pool reset',
    "Without '--start-task-command-line', this command ignores the other start task options today and removes the "
    f"pool's start task. From {TARGET_TEXT} on, this command will fail instead. To set a start task, add "
    "'--start-task-command-line'. To remove it, leave out all start task options.",
    target_version=TARGET_VERSION))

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
