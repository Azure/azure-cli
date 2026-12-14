# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

# pylint: disable=line-too-long

import json
import os
import time
import unittest
from copy import copy
from unittest.mock import Mock, patch

from azure.appconfiguration import ConfigurationSetting
from knack.util import CLIError
from azure.cli.testsdk import (ResourceGroupPreparer, ScenarioTest, KeyVaultPreparer, live_only)
from azure.cli.command_modules.appconfig import keyvalue
from azure.cli.command_modules.appconfig._constants import KeyVaultConstants
from azure.cli.core.azclierror import RequiredArgumentMissingError, InvalidArgumentValueError, MutuallyExclusiveArgumentError
from azure.cli.core.cloud import AZURE_CHINA_CLOUD
from azure.cli.testsdk.scenario_tests import AllowLargeResponse
from azure.cli.command_modules.appconfig.tests.latest._test_utils import AppConfigResourceGroupPreparer, create_config_store, CredentialResponseSanitizer, register_appconfig_query_matcher, register_appconfig_recording_processors

TEST_DIR = os.path.abspath(os.path.join(os.path.abspath(__file__), '..'))


@patch('azure.keyvault.secrets.SecretClient', autospec=True)
@patch('azure.cli.command_modules.keyvault._client_factory.Profile', autospec=True)
class AppConfigVaultReferenceTest(unittest.TestCase):

    @staticmethod
    def _list_reference(uri, *, resolve):
        setting = ConfigurationSetting(key='database-password', value=json.dumps({'uri': uri}),
                                       content_type=KeyVaultConstants.KEYVAULT_CONTENT_TYPE)
        cmd = Mock()
        cmd.cli_ctx.cloud = copy(AZURE_CHINA_CLOUD)
        cmd.cli_ctx.cloud.profile = 'latest'
        cmd.cli_ctx.config.get.return_value = None
        cmd.cli_ctx.data = {'headers': {}, 'command': 'appconfig kv list', 'completer_active': False}
        with patch.object(keyvalue, 'get_appconfig_data_client') as get_store:
            get_store.return_value.list_configuration_settings.return_value = [setting]
            return keyvalue.list_key(cmd, resolve_keyvault=resolve)

    @patch('azure.cli.command_modules.keyvault._validators.get_mgmt_service_client', autospec=True)
    def test_rejects_reference_outside_active_cloud_before_vault_access(self, get_arm_client, profile, secret_client):
        with self.assertRaisesRegex(CLIError, 'AzureChinaCloud'):
            self._list_reference('https://example.invalid/secrets/password', resolve=True)
        get_arm_client.assert_called_once()
        profile.assert_not_called()
        secret_client.assert_not_called()

    @patch('azure.cli.command_modules.keyvault._validators.get_mgmt_service_client', autospec=True)
    def test_resolves_arm_confirmed_reference(self, get_arm_client, profile, secret_client):
        origin = 'https://privatevault.example'
        get_arm_client.return_value.vaults.list_by_subscription.return_value = [
            Mock(properties=Mock(vault_uri=origin + '/'))]
        profile.return_value.get_login_credentials.return_value = (Mock(), None, None)
        secret_client.return_value.get_secret.return_value.value = 'resolved value'

        result = self._list_reference(origin + '/secrets/password', resolve=True)

        self.assertEqual(result[0].value, 'resolved value')
        self.assertEqual(secret_client.call_args.kwargs['vault_url'], origin)

    def test_resolves_reference_in_active_cloud(self, profile, secret_client):
        credential = Mock()
        profile.return_value.get_login_credentials.return_value = (credential, None, None)
        secret_client.return_value.get_secret.return_value.value = 'resolved value'
        origin = 'https://test-vault.vault.azure.cn'

        result = self._list_reference(origin + '/secrets/password/version1', resolve=True)

        self.assertEqual(result[0].value, 'resolved value')
        self.assertEqual(secret_client.call_args.kwargs['vault_url'], origin)
        self.assertIs(secret_client.call_args.kwargs['credential'], credential)
        secret_client.return_value.get_secret.assert_called_once_with(name='password', version='version1')

    def test_leaves_reference_untouched_when_resolution_is_off(self, profile, secret_client):
        uri = 'https://example.invalid/secrets/password'
        result = self._list_reference(uri, resolve=False)
        self.assertEqual(result[0].value, json.dumps({'uri': uri}))
        profile.assert_not_called()
        secret_client.assert_not_called()


class AppConfigKVScenarioTest(ScenarioTest):

    def __init__(self, *args, **kwargs):
        kwargs["recording_processors"] = kwargs.get("recording_processors", []) + [CredentialResponseSanitizer()]
        super().__init__(*args, **kwargs)
        register_appconfig_query_matcher(self)
        register_appconfig_recording_processors(self)

    @AppConfigResourceGroupPreparer(parameter_name_for_location='location')
    @AllowLargeResponse()
    # Uses Entra ID auth (store created with local auth disabled). For live recording, set
    # AZURE_CLI_TEST_DEV_RESOURCE_GROUP_NAME to a group where you hold "App Configuration Data Owner".
    def test_azconfig_kv(self, resource_group, location):
        # Lowercase store-name prefix so the HTTP-lowercased '<name>.azconfig.io' host matches the
        # name registered with the recording name-replacer, keeping cassettes scrubbed for playback.
        config_store_prefix = 'kvtest'
        config_store_name = self.create_random_name(prefix=config_store_prefix, length=24)

        location = 'eastus'
        sku = 'standard'
        self.kwargs.update({
            'config_store_name': config_store_name,
            'rg_loc': location,
            'rg': resource_group,
            'sku': sku,
            'endpoint': 'https://' + config_store_name + '.azconfig.io'
        })
        # Create the store with local auth disabled and use Microsoft Entra ID (--auth-mode login)
        # for all data-plane operations.
        create_config_store(self, self.kwargs, disable_local_auth=True)

        entry_key = "Color"
        entry_label = 'v1.0.0'

        self.kwargs.update({
            'key': entry_key,
            'label': entry_label
        })

        # add a new key-value entry
        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} -y',
                 checks=[self.check('contentType', ""),
                         self.check('key', entry_key),
                         self.check('value', ""),
                         self.check('label', entry_label)])

        # edit a key-value entry
        updated_entry_value = "Green"
        entry_content_type = "text"

        self.kwargs.update({
            'value': updated_entry_value,
            'content_type': entry_content_type
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --value {value} --content-type {content_type} --label {label} -y',
                 checks=[self.check('contentType', entry_content_type),
                         self.check('key', entry_key),
                         self.check('value', updated_entry_value),
                         self.check('label', entry_label)])

        # add a new label
        updated_label = 'newlabel'
        self.kwargs.update({
            'label': updated_label
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --value {value} --content-type {content_type} --label {label} -y',
                 checks=[self.check('contentType', entry_content_type),
                         self.check('key', entry_key),
                         self.check('value', updated_entry_value),
                         self.check('label', updated_label)])

        # show a key-value
        self.cmd('appconfig kv show --endpoint {endpoint} --auth-mode login --key {key} --label {label}',
                 checks=[self.check('contentType', entry_content_type),
                         self.check('value', updated_entry_value),
                         self.check('label', updated_label)])

        list_keys = self.cmd(
            'appconfig kv list --endpoint {endpoint} --auth-mode login').get_output_in_json()
        assert len(list_keys) == 2

        revisions = self.cmd(
            'appconfig revision list --endpoint {endpoint} --auth-mode login --key {key} --label *').get_output_in_json()
        assert len(revisions) == 3

        # Confirm that delete action errors out for empty or whitespace key
        with self.assertRaisesRegex(RequiredArgumentMissingError, "Key cannot be empty."):
            self.cmd('appconfig kv delete --endpoint {endpoint} --auth-mode login --key " " -y')

        # IN CLI, since we support delete by key/label filters, return is a list of deleted items
        deleted = self.cmd('appconfig kv delete --endpoint {endpoint} --auth-mode login --key {key} --label {label} -y',
                           checks=[self.check('[0].key', entry_key),
                                   self.check('[0].contentType', entry_content_type),
                                   self.check('[0].value', updated_entry_value),
                                   self.check('[0].label', updated_label)]).get_output_in_json()

        deleted_time = deleted[0]['lastModified']

        # sleep a little over 1 second
        time.sleep(1.1)

        # set key-value entry with connection string, but to the original value
        # take a note of the deleted_time
        entry_value = "Red"

        self.kwargs.update({
            'value': entry_value,
            'timestamp': deleted_time
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --value {value} --content-type {content_type} --label {label} -y',
                 checks=[self.check('contentType', entry_content_type),
                         self.check('key', entry_key),
                         self.check('value', entry_value),
                         self.check('label', updated_label)])

        # Now restore to last modified and ensure that we find updated_entry_value
        self.cmd('appconfig kv restore --endpoint {endpoint} --auth-mode login --key {key} --label {label} --datetime {timestamp} -y')
        self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --key {key} --label {label}',
                 checks=[self.check('[0].contentType', entry_content_type),
                         self.check('[0].key', entry_key),
                         self.check('[0].value', updated_entry_value),
                         self.check('[0].label', updated_label)])

        # KeyVault reference tests
        keyvault_key = "HostSecrets"
        keyvault_id = "https://fake.vault.azure.net/secrets/fakesecret"
        keyvault_value = f"{{{json.dumps({'uri': keyvault_id})}}}"

        self.kwargs.update({
            'key': keyvault_key,
            'secret_identifier': keyvault_id
        })

        # Add new KeyVault ref
        self.cmd('appconfig kv set-keyvault --endpoint {endpoint} --auth-mode login --key {key} --secret-identifier {secret_identifier} -y',
                 checks=[self.check('contentType', KeyVaultConstants.KEYVAULT_CONTENT_TYPE),
                         self.check('key', keyvault_key),
                         self.check('value', keyvault_value)])

        # Update existing key to KeyVault ref
        self.kwargs.update({
            'key': entry_key,
            'label': updated_label
        })

        self.cmd('appconfig kv set-keyvault --endpoint {endpoint} --auth-mode login --key {key} --label {label} --secret-identifier {secret_identifier} -y',
                 checks=[self.check('contentType', KeyVaultConstants.KEYVAULT_CONTENT_TYPE),
                         self.check('key', entry_key),
                         self.check('value', keyvault_value),
                         self.check('label', updated_label)])

        # Delete KeyVault ref
        self.cmd('appconfig kv delete --endpoint {endpoint} --auth-mode login --key {key} --label {label} -y',
                 checks=[self.check('[0].key', entry_key),
                         self.check('[0].contentType', KeyVaultConstants.KEYVAULT_CONTENT_TYPE),
                         self.check('[0].value', keyvault_value),
                         self.check('[0].label', updated_label)])

        # add a key-value with null label
        kv_with_null_label = 'KvWithNullLabel'
        self.kwargs.update({
            'key': kv_with_null_label
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} -y',
                 checks=[self.check('key', kv_with_null_label),
                         self.check('label', None)])

        # List key-values with null label
        null_label_pattern = "\\0"
        self.kwargs.update({
            'null_label': null_label_pattern
        })
        list_keys = self.cmd(
            'appconfig kv list --endpoint {endpoint} --auth-mode login --label "{null_label}"').get_output_in_json()
        assert len(list_keys) == 2

        # List key-values with multiple labels
        multi_labels = entry_label + ',' + null_label_pattern
        self.kwargs.update({
            'multi_labels': multi_labels
        })
        list_keys = self.cmd(
            'appconfig kv list --endpoint {endpoint} --auth-mode login --label "{multi_labels}"').get_output_in_json()
        assert len(list_keys) == 3
    
        # # Filter by tags test

        # Set key-value with 5 tags
        key_with_tags = "KeyWithTags"
        label_with_tags = "labelWithTags"
        tags = {
            "tag1": "value1",
            "tag2": "value2",
            "tag3": "value3",
            "tag4": "value4",
            "tag5": "value5"
        }
        tags_str = ' '.join([f"{k}={v}" for k, v in tags.items()])

        self.kwargs.update({
            'key': key_with_tags,
            'label': label_with_tags,
            'tags': tags_str
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} --tags {tags} -y',
             checks=[self.check('key', key_with_tags),
             self.check('label', label_with_tags),
            self.check('tags', tags)])

        # List key-values with 5 tags
        list_keys = self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --key {key} --tags {tags}').get_output_in_json()
        assert(list_keys[0]['key'] == key_with_tags)
        assert(list_keys[0]['label'] == label_with_tags)
        assert(list_keys[0]['tags'] == tags)
        assert len(list_keys) == 1

        # Set key-value with tag1 only
        tag1_dict = {"tag1": "value1"}
        tag1 = ' '.join([f"{k}={v}" for k, v in tag1_dict.items()])
        label_with_tag1 = "labelWithTag1"
        self.kwargs.update({
            'label': label_with_tag1,
            'tag1': tag1
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} --tags {tag1} -y',
             checks=[self.check('key', key_with_tags),
                 self.check('label', label_with_tag1),
                 self.check('tags', tag1_dict)])

        # List key-values with tag1
        list_keys = self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --key {key} --tags {tag1}').get_output_in_json()
        assert len(list_keys) == 2

        # Set key-value with empty tag value
        empty_tag_value_dict = {"tag1": ""}
        tag_with_empty_value = ' '.join([f"{k}={v}" for k, v in empty_tag_value_dict.items()])
        label_with_empty_tag_value = "labelWithEmptyTagValue"
        self.kwargs.update({
            'label': label_with_empty_tag_value,
            'tag_with_empty_value': tag_with_empty_value
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} --tags {tag_with_empty_value} -y',
             checks=[self.check('key', key_with_tags),
                 self.check('label', label_with_empty_tag_value),
                 self.check('tags', empty_tag_value_dict)])

        # List key-values with tag with empty value
        list_keys = self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --key {key} --tags {tag_with_empty_value}').get_output_in_json()
        assert len(list_keys) == 1

        # Get all key-values with all tags
        list_keys = self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --key {key}').get_output_in_json()
        assert len(list_keys) == 3

        # Delete key-values with tags tag1=value1
        self.kwargs.update({
            'label': '*'
        })

        deleted_kvs = self.cmd('appconfig kv delete --endpoint {endpoint} --auth-mode login --key {key} --label {label} --tags {tag1} -y',
             checks=[self.check('[0].key', key_with_tags),
                    self.check('[0].label', label_with_tag1),
                    self.check('[0].tags', tag1_dict)]).get_output_in_json()
        assert(len(deleted_kvs) == 2)

        # Error if more than 5 tags are provided
        too_many_tags = {
            "tag1": "value1",
            "tag2": "value2",
            "tag3": "value3",
            "tag4": "value4",
            "tag5": "value5",
            "tag6": "value6"
        }
        too_many_tags_str = ' '.join([f"{k}={v}" for k, v in too_many_tags.items()])

        self.kwargs.update({
            'too_many_tags': too_many_tags_str
        })

        with self.assertRaisesRegex(InvalidArgumentValueError, "Too many tag filters provided. Maximum allowed is 5."):
            self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --tags {too_many_tags}')

        # Dry run and yes argument should not be used together
        with self.assertRaisesRegex(MutuallyExclusiveArgumentError, "The '--dry-run' and '--yes' options cannot be specified together."):
            self.cmd('appconfig kv restore --datetime "2019-05-01T11:24:12Z" --endpoint {endpoint} --auth-mode login --key {key} --label {label} --dry-run -y')

        # Description property: set with --description, verify it is returned, preserved on edit, and overwritten
        self.kwargs.update({
            'key': "DescKey",
            'value': "Red",
            'description': "The theme color"
        })
        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --value {value} --description "{description}" -y',
                 checks=[self.check('key', "DescKey"),
                         self.check('value', "Red"),
                         self.check('description', "The theme color")])

        # Description is returned by show
        self.cmd('appconfig kv show --endpoint {endpoint} --auth-mode login --key {key}',
                 checks=[self.check('description', "The theme color")])

        # Description is selectable via --fields
        partial_kv = self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --key {key} --fields description').get_output_in_json()
        self.assertEqual(partial_kv[0]['description'], "The theme color")
        self.assertNotIn('value', partial_kv[0])

        # Updating another property without --description preserves the existing description
        self.kwargs.update({'value': "Green"})
        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --value {value} -y',
                 checks=[self.check('value', "Green"),
                         self.check('description', "The theme color")])

        # Explicitly updating the description overwrites it
        self.kwargs.update({'description': "The updated theme color"})
        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --description "{description}" -y',
                 checks=[self.check('description', "The updated theme color")])


    @AllowLargeResponse()
    @ResourceGroupPreparer()
    @KeyVaultPreparer(additional_params="--enable-rbac-authorization false")
    @live_only()
    def test_resolve_keyvault(self, key_vault, resource_group):
        config_store_prefix = 'kvtest'
        config_store_name = self.create_random_name(prefix=config_store_prefix, length=24)

        location = 'eastus'
        sku = 'standard'
        self.kwargs.update({
            'config_store_name': config_store_name,
            'rg_loc': location,
            'rg': resource_group,
            'sku': sku,
            'endpoint': 'https://' + config_store_name + '.azconfig.io'
        })
        create_config_store(self, self.kwargs, disable_local_auth=True)

        # Export secret test
        secret_name = 'testSecret'
        secret_value = 'testValue'
        self.kwargs.update({
            'secret_name': secret_name,
            'secret_value': secret_value,
            'keyvault_name': key_vault
        })

        secret = self.cmd('az keyvault secret set --vault-name {keyvault_name} -n {secret_name} --value {secret_value}').get_output_in_json()
        self.kwargs.update({
            'secret_identifier': secret["id"]
        })

        self.cmd('appconfig kv set-keyvault --endpoint {endpoint} --auth-mode login --key {secret_name} --secret-identifier {secret_identifier} -y')

        self.cmd('appconfig kv list --endpoint {endpoint} --auth-mode login --resolve-keyvault',
                 checks=[self.check('[0].key', secret_name),
                         self.check('[0].value', secret_value)])

        exported_file_path = os.path.join(TEST_DIR, 'export_keyvault.json')

        self.kwargs.update({
            'import_source': 'file',
            'exported_file_path': exported_file_path,
            'imported_format': 'json',
        })

        self.cmd('appconfig kv export --endpoint {endpoint} --auth-mode login -d file --path "{exported_file_path}" --format json --resolve-keyvault -y')
        with open(exported_file_path) as json_file:
            exported_kvs = json.load(json_file)

        assert len(exported_kvs) == 1
        assert exported_kvs[secret_name] == secret_value
        os.remove(exported_file_path)

    @AppConfigResourceGroupPreparer(parameter_name_for_location='location')
    @AllowLargeResponse()
    # Uses Entra ID auth (store created with local auth disabled). For live runs set
    # AZURE_CLI_TEST_DEV_RESOURCE_GROUP_NAME to a resource group where the recording principal holds
    # "App Configuration Data Owner"; ResourceGroupNameReplacer scrubs that name out of recordings.
    def test_azconfig_kv_revision_list(self, resource_group, location):
        # Use an all-lowercase store name prefix. The data-plane endpoint is '<name>.azconfig.io'
        # and HTTP lowercases the host, so a mixed-case name would not match the (case-sensitive)
        # name registered with the recording name-replacer, leaving the live host unscrubbed in the
        # cassette and breaking playback. A lowercase name keeps recording and playback hosts aligned.
        config_store_prefix = 'kvrevisiontest'
        config_store_name = self.create_random_name(prefix=config_store_prefix, length=24)

        location = 'eastus'
        sku = 'standard'
        self.kwargs.update({
            'config_store_name': config_store_name,
            'rg_loc': location,
            'rg': resource_group,
            'sku': sku,
            'endpoint': 'https://' + config_store_name + '.azconfig.io'
        })
        # Create the store with local auth disabled and use Microsoft Entra ID (--auth-mode login)
        # for all data-plane operations. This relies on the recording principal already holding the
        # "App Configuration Data Owner" role at a scope that covers the store (e.g. subscription or
        # resource group), so no in-test role assignment or RBAC propagation wait is required.
        create_config_store(self, self.kwargs, disable_local_auth=True)

        entry_key = "Color"
        entry_label = 'v1.0.0'

        self.kwargs.update({
            'key': entry_key,
            'label': entry_label
        })

        # add a new key-value entry
        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} -y',
                 checks=[self.check('contentType', ""),
                         self.check('key', entry_key),
                         self.check('value', ""),
                         self.check('label', entry_label)])

        # edit a key-value entry
        updated_entry_value = "Green"
        entry_content_type = "text"

        self.kwargs.update({
            'value': updated_entry_value,
            'content_type': entry_content_type
        })

        self.cmd(
            'appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --value {value} --content-type {content_type} --label {label} -y',
            checks=[self.check('contentType', entry_content_type),
                    self.check('key', entry_key),
                    self.check('value', updated_entry_value),
                    self.check('label', entry_label)])

        # add a new label
        updated_label = 'newlabel'
        self.kwargs.update({
            'label': updated_label
        })

        self.cmd(
            'appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --value {value} --content-type {content_type} --label {label} -y',
            checks=[self.check('contentType', entry_content_type),
                    self.check('key', entry_key),
                    self.check('value', updated_entry_value),
                    self.check('label', updated_label)])

        revisions = self.cmd('appconfig revision list --endpoint {endpoint} --auth-mode login --key {key} --label * --top 2 --fields content_type etag label last_modified value').get_output_in_json()
        assert len(revisions) == 2

        assert revisions[0]['content_type'] == 'text'
        assert revisions[1]['content_type'] == 'text'
        assert revisions[0]['label'] == 'newlabel'
        assert revisions[1]['label'] == 'v1.0.0'
        assert revisions[0]['value'] == 'Green'
        assert revisions[1]['value'] == 'Green'
        assert revisions[0]['last_modified'] is not None
        assert revisions[1]['last_modified'] is not None
        assert revisions[1]['etag'] is not None
        assert revisions[0]['etag'] is not None
        assert 'key' not in revisions[0]
        assert 'key' not in revisions[1]
        assert 'locked' not in revisions[0]
        assert 'locked' not in revisions[1]
        assert 'tags' not in revisions[0]
        assert 'tags' not in revisions[1]

        # Filter by tags test
        key_with_tags = "KeyWithTags"
        label_with_tags = "labelWithTags"
        tags = {
            "tag1": "value1",
            "tag2": "value2",
            "tag3": "value3",
            "tag4": "value4",
            "tag5": "value5"
        }
        tags_str = ' '.join([f"{k}={v}" for k, v in tags.items()])

        self.kwargs.update({
            'key': key_with_tags,
            'label': label_with_tags,
            'tags': tags_str
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} --tags {tags} -y',
             checks=[self.check('key', key_with_tags),
                 self.check('label', label_with_tags),
                 self.check('tags', tags)])

        # List revisions with 5 tags
        list_keys = self.cmd('appconfig revision list --endpoint {endpoint} --auth-mode login --key {key} --tags {tags}').get_output_in_json()
        assert len(list_keys) == 1

        # Set key-value with tag1 only
        tag1_dict = {"tag1": "value1"}
        tag1 = ' '.join([f"{k}={v}" for k, v in tag1_dict.items()])
        label_with_tag1 = "labelWithTag1"
        self.kwargs.update({
            'label': label_with_tag1,
            'tag1': tag1
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} --tags {tag1} -y',
             checks=[self.check('key', key_with_tags),
                 self.check('label', label_with_tag1),
                    self.check('tags', tag1_dict)])

        # List revisions with tag1 = value1
        list_keys = self.cmd('appconfig revision list --endpoint {endpoint} --auth-mode login --key {key} --tags {tag1}').get_output_in_json()
        assert len(list_keys) == 2

        # Set key-value with empty tag value
        empty_tag_value_dict = {"tag1": ""}
        tag_with_empty_value = ' '.join([f"{k}={v}" for k, v in empty_tag_value_dict.items()])
        self.kwargs.update({
            'tag_with_empty_value': tag_with_empty_value
        })

        self.cmd('appconfig kv set --endpoint {endpoint} --auth-mode login --key {key} --label {label} --tags {tag_with_empty_value} -y',
             checks=[self.check('key', key_with_tags),
                    self.check('tags', empty_tag_value_dict)])

        # List revisions with tag with empty value
        list_keys = self.cmd('appconfig revision list --endpoint {endpoint} --auth-mode login --key {key} --tags {tag_with_empty_value}').get_output_in_json()
        assert len(list_keys) == 1

        # Get all key-value revisions for key with all tags
        revisions = self.cmd('appconfig revision list --endpoint {endpoint} --auth-mode login --key {key} --label *').get_output_in_json()
        assert len(revisions) == 3


