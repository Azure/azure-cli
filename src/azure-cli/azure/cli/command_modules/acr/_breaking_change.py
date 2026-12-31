# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

from azure.cli.core.breaking_change import (register_command_group_deprecate)

content_trust_bc_msg = 'Content Trust is being deprecated and will be completely removed on March 31, 2028. ' \
                       'Refer to https://aka.ms/acr/dctdeprecation for details and transition guidance'

register_command_group_deprecate(command_group='acr config content-trust', message=content_trust_bc_msg)
