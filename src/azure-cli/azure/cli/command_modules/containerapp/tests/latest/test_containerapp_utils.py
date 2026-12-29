# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
import json
import unittest
import os
import tempfile

from azure.cli.command_modules.containerapp._utils import (clean_null_values, load_cert_file, parse_env_var_flags,
                                                           parse_secret_flags)
from azure.cli.core.azclierror import CLIInternalError, ValidationError
from azure.cli.core.commands import _expand_file_prefixed_files

TEST_DIR = os.path.abspath(os.path.join(os.path.abspath(__file__), '..'))


class UtilsTest(unittest.TestCase):
    def test_clean_empty_values(self):
        test_dict = {

        }
        result = clean_null_values(test_dict)
        self.assertEqual({}, result)

        test_dict["properties"] = {}

        result_new = clean_null_values(test_dict)
        result_old = old_clean_null_values(test_dict)

        #  test remove empty {}
        expect_result = {}
        self.assertEqual(expect_result, result_new)
        self.assertEqual(result_new, result_old)

        test_dict = {
            "properties": {
                "environmentId": None,
                "test": {},
                "configuration": {
                    "secrets": None,
                    "activeRevisionsMode": None,
                    "ingress": {
                        "fqdn": None,
                        "external": None,
                        "targetPort": None,
                        "exposedPort": None,
                        "transport": None,
                        "traffic": [
                            {
                                "revisionName": None,
                                "weight": None,
                                "latestRevision": None,
                                "label": None
                            }
                        ],
                        "customDomains": None,
                        "allowInsecure": None,
                        "ipSecurityRestrictions": None,
                        "stickySessions": None,
                        "clientCertificateMode": None,
                        "corsPolicy": None
                    },
                    "registries": None,
                    "dapr": None,
                    "maxInactiveRevisions": None
                },
            },
        }

        #  test remove empty {}
        result_new = clean_null_values(test_dict)
        result_old = old_clean_null_values(test_dict)

        expect_result = {'properties': {'configuration': {'ingress': {'traffic': []}}}}
        self.assertEqual(expect_result, result_new)
        self.assertEqual(result_new, result_old)

        test_dict = {
            "properties": {
                "environmentId": None,
                "test": {},
                "configuration": {
                    "secrets": None,
                    "activeRevisionsMode": "Single",
                    "ingress": {
                        "fqdn": None,
                        "external": None,
                        "targetPort": 80,
                        "exposedPort": None,
                        "transport": "Auto",
                        "traffic": [
                            {
                                "revisionName": None,
                                "weight": 100,
                                "latestRevision": None,
                                "label": None
                            }
                        ],
                        "customDomains": None,
                        "allowInsecure": None,
                        "ipSecurityRestrictions": None,
                        "stickySessions": None,
                        "clientCertificateMode": None,
                        "corsPolicy": None
                    },
                    "registries": None,
                    "dapr": None,
                    "maxInactiveRevisions": None
                },
            },
        }

        result_new = clean_null_values(test_dict)
        result_old = old_clean_null_values(test_dict)

        expect_result = {
            'properties': {
                'configuration': {
                    'activeRevisionsMode': 'Single',
                    'ingress': {
                        'targetPort': 80,
                        'traffic': [
                            {
                                'weight': 100
                            }
                        ],
                        'transport': 'Auto'
                    }
                }
            }
        }
        self.assertEqual(expect_result, result_new)
        self.assertEqual(result_new, result_old)

        test_dict = {
            "properties": {
                "environmentId": None,
                "test": {
                    "secrets": "secretTest",
                },
                "configuration": {
                    "secrets": None,
                    "activeRevisionsMode": "Single",
                    "ingress": {
                        "fqdn": None,
                        "external": None,
                        "targetPort": 80,
                        "exposedPort": None,
                        "transport": "Auto",
                        "traffic": [
                            {
                                "revisionName": None,
                                "weight": 100,
                                "latestRevision": 0,
                                "label": None
                            }
                        ],
                        "customDomains": None,
                        "allowInsecure": 0,
                        "ipSecurityRestrictions": None,
                        "stickySessions": None,
                        "clientCertificateMode": None,
                        "corsPolicy": None
                    },
                    "registries": None,
                    "dapr": None,
                    "maxInactiveRevisions": None
                },
            },
        }

        result_new = clean_null_values(test_dict)
        result_old = old_clean_null_values(test_dict)
        expect_result_for_new = {
            'properties': {
                "test": {
                    "secrets": "secretTest",
                },
                'configuration': {
                    'activeRevisionsMode': 'Single',
                    'ingress': {
                        'targetPort': 80,
                        'traffic': [
                            {
                                'weight': 100,
                                'latestRevision': 0,
                            }
                        ],
                        'allowInsecure': 0,
                        'transport': 'Auto'
                    }
                }
            }
        }
        expect_result_for_old = {
            'properties': {
                "test": {
                    "secrets": "secretTest",
                },
                'configuration': {
                    'activeRevisionsMode': 'Single',
                    'ingress': {
                        'targetPort': 80,
                        'traffic': [
                            {
                                'weight': 100,
                            }
                        ],
                        'transport': 'Auto'
                    }
                }
            }
        }
        self.assertEqual(expect_result_for_new, result_new)
        self.assertEqual(expect_result_for_old, result_old)

    def test_clean_null_values_keeps_user_assigned_identities(self):
        identity_id = ("/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg"
                       "/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id")
        other_identity_id = identity_id + "2"
        test_dict = {
            "identity": {
                "type": "UserAssigned",
                "userAssignedIdentities": {
                    identity_id: {},
                    other_identity_id: {"principalId": None, "clientId": None},
                },
            },
            "properties": {
                "configuration": {
                    "registries": [{"server": "registry.azurecr.io", "identity": identity_id}],
                },
            },
        }

        result = clean_null_values(test_dict)

        self.assertEqual({
            "identity": {
                "type": "UserAssigned",
                "userAssignedIdentities": {
                    identity_id: {},
                    other_identity_id: {},
                },
            },
            "properties": {
                "configuration": {
                    "registries": [{"server": "registry.azurecr.io", "identity": identity_id}],
                },
            },
        }, result)

        # An empty or null map is still removed, as before
        for empty in ({}, None):
            self.assertEqual({"identity": {"type": "None"}},
                             clean_null_values({"identity": {"type": "None", "userAssignedIdentities": empty}}))

    def test_load_cert_file(self):
        pfx_file = os.path.join(TEST_DIR, 'data', 'cert.pfx')
        testpassword = 'test12'
        blob, thumbprint = load_cert_file(pfx_file, testpassword)
        self.assertEqual("8D2DC3BF7DF8D2BA32705E079A9C0015FE9CBC7062C8583FE19B7F068AFDC2C9", thumbprint)

        pfx_file = os.path.join(TEST_DIR, 'data', 'cert2.pfx')
        testpassword = ''
        blob, thumbprint = load_cert_file(pfx_file, testpassword)
        self.assertEqual("346C37A6F29AB35063AC42A470CB2F95DB2A068E3E14A17E80A258BE9713E2BF", thumbprint)

        # test load with wrong password
        pfx_file = os.path.join(TEST_DIR, 'data', 'cert2.pfx')
        testpassword = 'test12'
        thumbprint = ''
        try:
            blob, thumbprint = load_cert_file(pfx_file, testpassword)
        except CLIInternalError as e:
            self.assertIn('Invalid password or PKCS12 data', e.error_msg.error_msg)
        self.assertEqual('', thumbprint)

        pfx_file = os.path.join(TEST_DIR, 'data', 'cert2.pfx')
        blob, thumbprint = load_cert_file(pfx_file)
        self.assertEqual("346C37A6F29AB35063AC42A470CB2F95DB2A068E3E14A17E80A258BE9713E2BF", thumbprint)

        pem_file = os.path.join(TEST_DIR, 'data', 'cert.pem')
        blob, thumbprint = load_cert_file(pem_file)
        self.assertEqual("FEAD2E32FB423702763C1093ACD431E2A05CD55F1419F4BAA6CD5E64030EF499", thumbprint)

    def test_parse_env_var_flags(self):
        # A value that starts with "secretref:" references the secret named by the rest of the value
        self.assertEqual([
            {"name": "DB_PASSWORD", "secretRef": "db-password"},
            {"name": "GREETING", "value": "Hello, world"},
            {"name": "EMPTY", "value": ""},
        ], parse_env_var_flags(["DB_PASSWORD=secretref:db-password", "GREETING=Hello, world", "EMPTY="]))

    def test_parse_env_var_flags_secretref_not_at_start(self):
        # "secretref:" anywhere else in the value is plain text, not a secret reference
        self.assertEqual([
            {"name": "URL", "value": "http://x?q=secretref:y"},
        ], parse_env_var_flags(["URL=http://x?q=secretref:y"]))

    def test_parse_env_var_flags_secretref_twice(self):
        # A value that contains "secretref:" twice is kept whole, not cut at the first occurrence
        self.assertEqual([
            {"name": "NOTE", "value": "a secretref:b secretref:c"},
            {"name": "REF", "secretRef": "a-secretref:b"},
        ], parse_env_var_flags(["NOTE=a secretref:b secretref:c", "REF=secretref:a-secretref:b"]))


class EnvVarAndSecretFlagsTest(unittest.TestCase):
    KV_URL = "https://kv.vault.azure.net/secrets/b"

    def test_env_vars_key_value(self):
        self.assertEqual(
            [{"name": "A", "value": "1"}, {"name": "B", "secretRef": "s"}, {"name": "C", "value": "x=y"}],
            parse_env_var_flags(["A=1", "B=secretref:s", "C=x=y"]))

    def test_env_vars_json_object(self):
        self.assertEqual(
            [{"name": "A", "value": "1"}, {"name": "B", "secretRef": "s"}],
            parse_env_var_flags(['{"A": "1", "B": "secretref:s"}']))

    def test_env_vars_json_list_from_show(self):
        # Same shape as `az containerapp show --query "properties.template.containers[0].env"`
        env = [{"name": "A", "value": "x=y"},
               {"name": "B", "secretRef": "s", "value": None},
               {"name": "C", "value": ""}]
        self.assertEqual(
            [{"name": "A", "value": "x=y"}, {"name": "B", "secretRef": "s"}, {"name": "C", "value": ""}],
            parse_env_var_flags([json.dumps(env)]))

    def test_env_vars_json_list_keeps_literal_values(self):
        # List items are explicit: a value that looks like a reference stays a value
        env = [{"name": "A", "value": "secretref:literal"}, {"name": "B", "value": "x secretref:y"}]
        self.assertEqual(env, parse_env_var_flags([json.dumps(env)]))

    def test_env_vars_json_list_duplicates(self):
        with self.assertRaises(ValidationError):
            parse_env_var_flags(['[{"name": "A", "value": "1"}]', "A=2"])

    def test_env_vars_json_mixed_with_key_value_keeps_order(self):
        self.assertEqual(
            [{"name": "A", "value": "1"}, {"name": "B", "value": "2"}, {"name": "C", "value": "3"}],
            parse_env_var_flags(["A=1", '{"B": "2"}', "C=3"]))

    def test_env_vars_json_from_file(self):
        long_value = "x" * 20000
        with tempfile.TemporaryDirectory() as temp_dir:
            env_file = os.path.join(temp_dir, "env.json")
            with open(env_file, "w", encoding="utf-8") as f:
                json.dump({"LONG": long_value, "MULTILINE": "line1\nline2"}, f)
            env_vars = _expand_file_prefixed_files(["@" + env_file, "EXTRA=1"])
        self.assertEqual(
            [{"name": "LONG", "value": long_value},
             {"name": "MULTILINE", "value": "line1\nline2"},
             {"name": "EXTRA", "value": "1"}],
            parse_env_var_flags(env_vars))

    def test_env_vars_json_duplicates(self):
        with self.assertRaises(ValidationError):
            parse_env_var_flags(['{"A": "1"}', "A=2"])

    def test_env_vars_json_duplicate_keys(self):
        duplicates = {'{"A": "1", "A": "2"}': "A",
                      '{"A": "1", "B": "2", "A": "1"}': "A",
                      '[{"name": "A", "value": "1", "value": "2"}]': "value",
                      '[{"name": "A", "name": "B", "value": "1"}]': "name"}
        for env, key in duplicates.items():
            with self.assertRaisesRegex(ValidationError, f'Duplicate key "{key}"', msg=env):
                parse_env_var_flags([env])
        # keys are case sensitive, like the names of inline values
        self.assertEqual([{"name": "A", "value": "1"}, {"name": "a", "value": "2"}],
                         parse_env_var_flags(['{"A": "1", "a": "2"}']))

    def test_env_vars_json_key_with_equals_sign(self):
        with self.assertRaisesRegex(ValidationError, 'Invalid key "A=B"'):
            parse_env_var_flags(['{"A=B": "1"}'])
        self.assertEqual([{"name": "A", "value": "B=1"}], parse_env_var_flags(['{"A": "B=1"}']))

    def test_env_vars_json_invalid(self):
        invalid = ['{"A": 1}',
                   '[{"value": "1"}]',
                   '[{"name": "A"}]',
                   '[{"name": "A", "value": "1", "secretRef": "s"}]',
                   '["A=1"]']
        for env_var in invalid:
            with self.assertRaises(ValidationError, msg=env_var):
                parse_env_var_flags([env_var])

    def test_env_vars_not_json_falls_back_to_key_value(self):
        self.assertEqual([{"name": "{A", "value": "1"}], parse_env_var_flags(["{A=1"]))
        with self.assertRaises(ValidationError):
            parse_env_var_flags(["[not json"])

    def test_secrets_json_object(self):
        secrets = {"a": "x=y", "b": f"keyvaultref:{self.KV_URL},identityref:system"}
        self.assertEqual(
            [{"name": "a", "value": "x=y", "keyVaultUrl": "", "identity": ""},
             {"name": "b", "value": "", "keyVaultUrl": self.KV_URL, "identity": "system"}],
            parse_secret_flags([json.dumps(secrets)]))

    def test_secrets_json_list_from_secret_list(self):
        # Same shape as `az containerapp secret list --show-values`
        secrets = [{"name": "a", "value": "1"},
                   {"name": "b", "keyVaultUrl": self.KV_URL, "identity": "system", "value": None}]
        self.assertEqual(
            [{"name": "a", "value": "1", "keyVaultUrl": "", "identity": ""},
             {"name": "b", "value": "", "keyVaultUrl": self.KV_URL, "identity": "system"},
             {"name": "c", "value": "2", "keyVaultUrl": "", "identity": ""}],
            parse_secret_flags([json.dumps(secrets), "c=2"]))

    def test_secrets_json_list_keeps_literal_values(self):
        # List items are explicit: a value that looks like a Key Vault reference stays a value
        reference_like = f"keyvaultref:{self.KV_URL},identityref:system"
        secrets = [{"name": "a", "value": "keyvaultref:literal"}, {"name": "b", "value": reference_like}]
        self.assertEqual(
            [{"name": "a", "value": "keyvaultref:literal", "keyVaultUrl": "", "identity": ""},
             {"name": "b", "value": reference_like, "keyVaultUrl": "", "identity": ""}],
            parse_secret_flags([json.dumps(secrets)]))

    def test_secrets_json_list_duplicates(self):
        with self.assertRaises(ValidationError):
            parse_secret_flags(['[{"name": "a", "value": "1"}]', "a=2"])

    def test_secrets_json_duplicate_keys(self):
        duplicates = {'{"a": "1", "a": "2"}': "a",
                      '[{"name": "a", "value": "1", "value": "2"}]': "value"}
        for secret, key in duplicates.items():
            with self.assertRaisesRegex(ValidationError, f'Duplicate key "{key}"', msg=secret):
                parse_secret_flags([secret])

    def test_secrets_json_key_with_equals_sign(self):
        with self.assertRaisesRegex(ValidationError, 'Invalid key "a=b"'):
            parse_secret_flags(['{"a=b": "1"}'])

    def test_secrets_json_invalid(self):
        # `az containerapp show` lists secret names without values: they can't be set back as they are
        invalid = ['[{"name": "a"}]',
                   '[{"name": "a", "keyVaultUrl": "https://kv"}]',
                   '{"a": null}']
        for secret in invalid:
            with self.assertRaises(ValidationError, msg=secret):
                parse_secret_flags([secret])
        with self.assertRaises(ValidationError):
            parse_secret_flags(['{"a": "1"}', "a=2"])


# Remove null/None/empty properties in a model since the PATCH API will delete those. Not needed once we move to the SDK
# This old version will remove properties which value is 0
# The new version is to fix this bug and should not change other behaviors
def old_clean_null_values(d):
    if isinstance(d, dict):
        return {
            k: v
            for k, v in ((k, old_clean_null_values(v)) for k, v in d.items())
            if v or isinstance(v, list)
        }
    if isinstance(d, list):
        return [v for v in map(old_clean_null_values, d) if v]
    return d
