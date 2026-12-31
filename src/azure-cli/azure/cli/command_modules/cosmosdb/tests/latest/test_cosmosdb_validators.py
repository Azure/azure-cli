# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from unittest import mock

from azure.cli.command_modules.cosmosdb._validators import (
    _parse_resource_path,
    validate_role_definition_id,
    validate_scope,
    validate_virtual_network_rules,
)

ACCOUNT_ID = "/subscriptions/sub/resourceGroups/rg/providers/Microsoft.DocumentDB/databaseAccounts/acct"
ROLE_DEFINITION_GUID = "00000000-0000-0000-0000-000000000002"


class TestCosmosDBParseResourcePath(unittest.TestCase):

    def test_fully_qualified_scope_is_kept_whatever_its_casing(self):
        for scope in [
            ACCOUNT_ID,
            ACCOUNT_ID.replace("resourceGroups", "resourcegroups"),
            ACCOUNT_ID.replace("Microsoft.DocumentDB", "Microsoft.DocumentDb"),
            ACCOUNT_ID.lower(),
            ACCOUNT_ID.replace("resourceGroups", "resourcegroups") + "/dbs/db1",
        ]:
            with self.subTest(scope=scope):
                self.assertEqual(_parse_resource_path(scope, True, None, "sub", "rg", "acct"), scope)

    def test_relative_scope_is_prefixed_with_the_account(self):
        self.assertEqual(_parse_resource_path("/dbs/db1", True, None, "sub", "rg", "acct"), ACCOUNT_ID + "/dbs/db1")

    def test_role_definition_id_is_parsed_whatever_its_casing(self):
        for account_id in [ACCOUNT_ID, ACCOUNT_ID.replace("resourceGroups", "resourcegroups"),
                           ACCOUNT_ID.replace("Microsoft.DocumentDB", "Microsoft.DocumentDb")]:
            role_definition_id = account_id + "/sqlRoleDefinitions/" + ROLE_DEFINITION_GUID
            with self.subTest(role_definition_id=role_definition_id):
                self.assertEqual(_parse_resource_path(role_definition_id, False, "sqlRoleDefinitions"),
                                 ROLE_DEFINITION_GUID)
                self.assertEqual(_parse_resource_path(role_definition_id, True, "sqlRoleDefinitions",
                                                      "sub", "rg", "acct"),
                                 role_definition_id)

    def test_role_definition_guid_is_kept(self):
        self.assertEqual(_parse_resource_path(ROLE_DEFINITION_GUID, False, "sqlRoleDefinitions"), ROLE_DEFINITION_GUID)


class TestCosmosDBRoleValidators(unittest.TestCase):

    @mock.patch("azure.cli.command_modules.cosmosdb._validators.get_subscription_id", return_value="sub")
    def test_validate_scope_does_not_repeat_a_lowercase_resource_group_segment(self, _):
        scope = ACCOUNT_ID.replace("resourceGroups", "resourcegroups")
        ns = mock.Mock(scope=scope, resource_group_name="rg", account_name="acct")
        validate_scope(mock.Mock(), ns)
        self.assertEqual(ns.scope, scope)

    def test_validate_role_definition_id_extracts_the_guid(self):
        ns = mock.Mock(role_definition_id=ACCOUNT_ID.replace("Microsoft.DocumentDB", "Microsoft.DocumentDb") +
                       "/sqlRoleDefinitions/" + ROLE_DEFINITION_GUID)
        validate_role_definition_id(ns)
        self.assertEqual(ns.role_definition_id, ROLE_DEFINITION_GUID)


class TestCosmosDBVirtualNetworkRules(unittest.TestCase):

    SUBNET_1 = "/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/vnet/subnets/s1"
    SUBNET_2 = "/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/vnet/subnets/s2"

    def _rule_ids(self, value):
        ns = mock.MagicMock(virtual_network_rules=value)
        validate_virtual_network_rules(ns)
        return [rule.id for rule in ns.virtual_network_rules]

    def test_comma_clears_all_rules(self):
        self.assertEqual(self._rule_ids([","]), [])

    def test_empty_string_clears_all_rules(self):
        self.assertEqual(self._rule_ids([""]), [])

    def test_space_separated_rules(self):
        self.assertEqual(self._rule_ids([self.SUBNET_1, self.SUBNET_2]), [self.SUBNET_1, self.SUBNET_2])

    def test_comma_separated_rules(self):
        self.assertEqual(self._rule_ids([self.SUBNET_1 + "," + self.SUBNET_2]), [self.SUBNET_1, self.SUBNET_2])

    def test_not_given_is_left_alone(self):
        ns = mock.MagicMock(virtual_network_rules=None)
        validate_virtual_network_rules(ns)
        self.assertIsNone(ns.virtual_network_rules)


if __name__ == "__main__":
    unittest.main()
