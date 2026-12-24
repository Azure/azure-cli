# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import argparse
import unittest
from unittest import mock

from knack.util import CLIError

from azure.cli.command_modules.servicebus.aaz.latest.servicebus.namespace import network_rule_set as aaz_network_rule_set
from azure.cli.command_modules.servicebus.action import AlertAddVirtualNetwork
from azure.cli.command_modules.servicebus.operations.network_rule_set import (
    add_virtual_network_rule, remove_virtual_network_rule)


class VirtualNetworkRuleTest(unittest.TestCase):
    def _run(self, command, subnet_args, existing_rules=()):
        parser = argparse.ArgumentParser()
        parser.add_argument("--subnet", action=AlertAddVirtualNetwork, nargs="+")
        subnet = parser.parse_args(subnet_args).subnet
        with mock.patch.object(aaz_network_rule_set, "Show") as show, \
                mock.patch.object(aaz_network_rule_set, "Update") as update:
            show.return_value.return_value = {"virtualNetworkRules": list(existing_rules)}
            command(mock.Mock(), "rg", "ns", subnet=subnet)
            return update.return_value.call_args.kwargs["command_args"]["virtual_network_rules"]

    def test_add_with_ignore_missing_endpoint(self):
        for value, expected in (("True", True), ("False", False)):
            with self.subTest(value=value):
                rules = self._run(
                    add_virtual_network_rule, ["--subnet", "id=subnet1", "ignore-missing-endpoint=" + value])
                self.assertEqual(rules, [{"subnet": "subnet1", "ignore_missing_endpoint": expected}])

    def test_add_without_ignore_missing_endpoint(self):
        existing = [
            {"subnet": {"id": "subnet1"}, "ignoreMissingVnetServiceEndpoint": True},
            {"subnet": {"id": "subnet2"}},
        ]
        rules = self._run(add_virtual_network_rule, ["--subnet", "id=subnet3"], existing)
        self.assertEqual(rules, [
            {"subnet": "subnet1", "ignore_missing_endpoint": True},
            {"subnet": "subnet2"},
            {"subnet": "subnet3"},
        ])

    def test_add_existing_subnet_without_ignore_missing_endpoint(self):
        existing = [{"subnet": {"id": "subnet1"}, "ignoreMissingVnetServiceEndpoint": False}]
        with self.assertRaisesRegex(CLIError, "Duplicate Subnet-rules Found."):
            self._run(add_virtual_network_rule, ["--subnet", "id=Subnet1"], existing)

    def test_remove_keeps_rules_without_ignore_missing_endpoint(self):
        existing = [
            {"subnet": {"id": "subnet1"}, "ignoreMissingVnetServiceEndpoint": True},
            {"subnet": {"id": "subnet2"}},
        ]
        rules = self._run(remove_virtual_network_rule, ["--subnet", "id=subnet1"], existing)
        self.assertEqual(rules, [{"subnet": "subnet2"}])

    def test_subnet_id_is_required(self):
        with self.assertRaisesRegex(CLIError, "id is mandatory properties"):
            self._run(add_virtual_network_rule, ["--subnet", "ignore-missing-endpoint=True"])


if __name__ == "__main__":
    unittest.main()
