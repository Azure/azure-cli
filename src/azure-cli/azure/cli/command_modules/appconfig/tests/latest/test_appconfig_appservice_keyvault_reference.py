# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
from unittest import TestCase
from unittest.mock import patch

from azure.cli.command_modules.appconfig import _kv_import_helpers
from azure.cli.command_modules.appconfig._constants import KeyVaultConstants


class AppServiceKeyVaultReferenceImportTests(TestCase):
    def import_setting(self, value):
        read = getattr(_kv_import_helpers, "__read_kv_from_app_service")
        settings = [{"name": "Secret", "value": value, "slotSetting": False}]
        with patch("azure.cli.command_modules.appservice.custom.get_app_settings", return_value=settings):
            key_values = read(None, {"resource_group": "group", "name": "app"})
        self.assertEqual(1, len(key_values))
        self.assertEqual(KeyVaultConstants.KEYVAULT_CONTENT_TYPE, key_values[0].content_type)
        return json.loads(key_values[0].value)["uri"]

    def test_reference_without_version(self):
        for reference in (
                "VaultName=myvault;SecretName=mysecret",
                "SecretName=mysecret;VaultName=myvault",
                " VaultName = myvault ; SecretName = mysecret ",
                "VaultName=myvault;SecretName=mysecret;SecretVersion=",
                "SecretUri=https://myvault.vault.azure.net/secrets/mysecret",
        ):
            with self.subTest(reference=reference):
                self.assertEqual(
                    "https://myvault.vault.azure.net/secrets/mysecret",
                    self.import_setting("@Microsoft.KeyVault({})".format(reference)))

    def test_reference_with_version(self):
        for reference in (
                "VaultName=myvault;SecretName=mysecret;SecretVersion=version1",
                "SecretVersion=version1;SecretName=mysecret;VaultName=myvault",
                "SecretUri=https://myvault.vault.azure.net/secrets/mysecret/version1",
        ):
            with self.subTest(reference=reference):
                self.assertEqual(
                    "https://myvault.vault.azure.net/secrets/mysecret/version1",
                    self.import_setting("@Microsoft.KeyVault({})".format(reference)))
