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

# Printed by transform_remote_login_settings only when Batch opened the port by default. The command's help has it too.
DEFAULT_PORT_TAG = 'defaultport'
DEFAULT_PORT_MESSAGE = (
    # "At the latest", because Batch can also close the port earlier, for older API versions too
    f"By {TARGET_TEXT} at the latest, 'az batch pool create' will stop opening a public SSH or RDP port by default, "
    "and 'az batch node remote-login-settings show' will fail for new pools that rely on it. To keep access to new "
    "pools, create them from a JSON file with an inbound NAT pool for port 22 or 3389, limited to your own addresses. "
    # The docs of API version 2024-02-01.19.0 say that it refuses both ports
    f"If Azure refuses the port, do it after updating to {TARGET_VERSION}. "
    "For an example, run 'az batch pool create -h'.")

register_conditional_breaking_change(DEFAULT_PORT_TAG, AzCLIOtherChange(
    'batch node remote-login-settings show', DEFAULT_PORT_MESSAGE, target_version=TARGET_VERSION))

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
