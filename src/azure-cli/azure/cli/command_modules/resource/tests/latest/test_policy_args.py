# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest

from azure.cli.command_modules.resource.policy import (
    PolicyDefinitionCreate, PolicyDefinitionUpdate,
    PolicyDefinitionVersionCreate, PolicyDefinitionVersionUpdate)


class TestPolicyDefinitionArgs(unittest.TestCase):
    # pylint: disable=protected-access

    def test_policy_definition_create_requires_rules(self):
        # The service rejects create requests without properties.policyRule.
        self.assertTrue(PolicyDefinitionCreate._build_arguments_schema().rules._required)
        self.assertTrue(PolicyDefinitionVersionCreate._build_arguments_schema().rules._required)

    def test_policy_definition_update_rules_optional(self):
        self.assertFalse(PolicyDefinitionUpdate._build_arguments_schema().rules._required)
        self.assertFalse(PolicyDefinitionVersionUpdate._build_arguments_schema().rules._required)


if __name__ == '__main__':
    unittest.main()
