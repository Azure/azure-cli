# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os

from knack.config import CLIConfig

from azure.cli.core._environment import get_config_dir

GLOBAL_CONFIG_DIR = get_config_dir()
CONFIG_FILE_NAME = 'config'
GLOBAL_CONFIG_PATH = os.path.join(GLOBAL_CONFIG_DIR, CONFIG_FILE_NAME)
ENV_VAR_PREFIX = 'AZURE'
ENV_VAR_TEST_LIVE = 'AZURE_TEST_RUN_LIVE'


class AzCliConfig(CLIConfig):
    """Create private configuration directories before Knack initializes them."""

    def __init__(self, config_dir=None, config_env_var_prefix=None, **kwargs):
        config_dir = config_dir or self._DEFAULT_CONFIG_DIR
        config_env_var_prefix = config_env_var_prefix or self._DEFAULT_CONFIG_ENV_VAR_PREFIX
        effective_config_dir = os.environ.get(
            '{}_CONFIG_DIR'.format(config_env_var_prefix.upper()), os.path.expanduser(config_dir))
        os.makedirs(config_dir, mode=0o700, exist_ok=True)
        if effective_config_dir != config_dir:
            os.makedirs(effective_config_dir, mode=0o700, exist_ok=True)
        super().__init__(config_dir=config_dir, config_env_var_prefix=config_env_var_prefix, **kwargs)
