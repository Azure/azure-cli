# coding=utf-8
# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

from knack.help_files import helps  # pylint: disable=unused-import
# pylint: disable=line-too-long, too-many-lines

helps['appconfig'] = """
type: group
short-summary: Manage App Configurations.
"""

helps['appconfig create'] = """
type: command
short-summary: Create an App Configuration.
examples:
  - name: Create an App Configuration store with name, location, sku, tags and resource group.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Standard --tags key1=value1 key2=value2
  - name: Create an App Configuration store with Developer sku
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Developer
  - name: Create a premium sku App Configuration store with a replica
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Premium --replica-name MyReplica --replica-location eastus
  - name: Create a premium sku App Configuration store without a replica
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Premium --no-replica
  - name: Create an App Configuration store with name, location, sku and resource group with system assigned identity.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Standard --assign-identity
  - name: Create an App Configuration store with name, location, sku and resource group with user assigned identity.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Standard --assign-identity /subscriptions/<SUBSCRIPTON ID>/resourcegroups/<RESOURCEGROUP>/providers/Microsoft.ManagedIdentity/userAssignedIdentities/myUserAssignedIdentity
  - name: Create an App Configuration store with name, location and resource group with public network access enabled and local auth disabled.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --enable-public-network --disable-local-auth
  - name: Create an App Configuration store with name, location and resource group with ARM authentication mode set to Pass-through.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --arm-auth-mode pass-through
  - name: Create an App Configuration store with name, location and resource group with ARM authentication mode set to Pass-through and private network access via ARM Private Link enabled.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --arm-auth-mode pass-through --enable-arm-private-network-access true
  - name: Create an App Configuration store with a key-value revision retention period of one day (in seconds).
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Standard --kv-revision-retention-period 86400
  - name: Create an App Configuration store linked to an Azure Front Door profile.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Standard --azure-front-door-profile /subscriptions/<SUBSCRIPTION_ID>/resourceGroups/<RESOURCEGROUP>/providers/Microsoft.Cdn/profiles/<PROFILE_NAME>
  - name: Create an App Configuration store with an Application Insights resource linked for telemetry collection.
    text: az appconfig create -g MyResourceGroup -n MyAppConfiguration -l westus --sku Standard --appinsights-resource /subscriptions/<SUBSCRIPTIONID>/resourceGroups/<RESOURCEGROUP>/providers/microsoft.insights/components/MyAppInsights
"""

helps['appconfig list-deleted'] = """
type: command
short-summary: List all deleted, but not yet purged App Configuration stores.
examples:
  - name: List all deleted, but not yet purged App Configuration stores.
    text: az appconfig list-deleted
"""

helps['appconfig show-deleted'] = """
type: command
short-summary: Show properties of a deleted, but not yet purged App Configuration store.
examples:
  - name: Show properties of a deleted App Configuration store named 'sample-app-configuration'.
    text: az appconfig show-deleted --name sample-app-configuration
"""

helps['appconfig purge'] = """
type: command
short-summary: Permanently delete an App Configuration store. Aka 'purge' the deleted App Configuration store.
examples:
  - name: Purge a deleted App Configuration store named 'sample-app-configuration'.
    text: az appconfig purge --name sample-app-configuration
"""

helps['appconfig recover'] = """
type: command
short-summary: Recover a previously deleted, but not yet purged App Configuration store.
examples:
  - name: Recover a deleted App Configuration store named 'sample-app-configuration'.
    text: az appconfig recover --name sample-app-configuration
"""

helps['appconfig identity'] = """
type: group
short-summary: Managed identities for App Configuration stores.
"""

helps['appconfig identity assign'] = """
type: command
short-summary: Update managed identities for an App Configuration store.
examples:
  - name: Enable the system-assigned identity for an existing App Configuration store
    text: az appconfig identity assign -g MyResourceGroup -n MyAppConfiguration
  - name: Assign a user-assigned managed identity for an existing App Configuration store
    text: az appconfig identity assign -g MyResourceGroup -n MyAppConfiguration --identities "/subscriptions/<SUBSCRIPTON ID>/resourcegroups/<RESOURCEGROUP>/providers/Microsoft.ManagedIdentity/userAssignedIdentities/myUserAssignedIdentity"
  - name: Assign both system-assigned and user assigned identities for an existing App Configuration store
    text: az appconfig identity assign -g MyResourceGroup -n MyAppConfiguration --identities [system] "/subscriptions/<SUBSCRIPTON ID>/resourcegroups/<RESOURCEGROUP>/providers/Microsoft.ManagedIdentity/userAssignedIdentities/myUserAssignedIdentity"
"""

helps['appconfig identity remove'] = """
type: command
short-summary: Remove managed identities for an App Configuration store.
examples:
  - name: Remove the system-assigned identity from a App Configuration store.
    text: az appconfig identity remove -g MyResourceGroup -n MyAppConfiguration
  - name: Remove a user assigned identity from a App Configuration store.
    text: az appconfig identity remove -g MyResourceGroup -n MyAppConfiguration --identities "/subscriptions/<SUBSCRIPTON ID>/resourcegroups/<RESOURCEGROUP>/providers/Microsoft.ManagedIdentity/userAssignedIdentities/myUserAssignedIdentity"
  - name: Remove all identities from an App Configuration store.
    text: az appconfig identity remove -g MyResourceGroup -n MyAppConfiguration --identities [all]
"""

helps['appconfig identity show'] = """
type: command
short-summary: Display managed identities for an App Configuration store.
examples:
  - name: Display managed identities for a task.
    text: az appconfig identity show -g MyResourceGroup -n MyAppConfiguration
"""

helps['appconfig credential'] = """
type: group
short-summary: Manage credentials for App Configuration stores.
"""

helps['appconfig credential list'] = """
type: command
short-summary: List access keys of an App Configuration store.
examples:
  - name: List access keys of an App Configuration store
    text: az appconfig credential list -g MyResourceGroup -n MyAppConfiguration
"""

helps['appconfig credential regenerate'] = """
type: command
short-summary: Regenerate an access key for an App Configuration store.
examples:
  - name: Regenerate a read only access key for an App Configuration store
    text: az appconfig credential regenerate -g MyResourceGroup -n MyAppConfiguration --id 0-l0-s0:8ldbreMVH+d7EjaSUg3H
"""

helps['appconfig delete'] = """
type: command
short-summary: Delete an App Configuration store.
examples:
  - name: Delete an App Configuration store under resource group
    text: az appconfig delete -g MyResourceGroup -n MyAppConfiguration
"""

helps['appconfig kv'] = """
type: group
short-summary: Manage key-values stored in an App Configuration store.
"""

helps['appconfig kv delete'] = """
type: command
short-summary: Delete key-values.
examples:
  - name: Delete a key using App Configuration store name without confirmation.
    text: az appconfig kv delete -n MyAppConfiguration --key color --label MyLabel --yes
  - name: Delete a key using connection string.
    text: az appconfig kv delete --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key color --label MyLabel
  - name: Delete a key using your 'az login' credentials and App Configuration store endpoint.
    text: az appconfig kv delete --endpoint https://myappconfiguration.azconfig.io --key color --auth-mode login --yes
  - name: Delete a key with key name "color" and has tags "tag1=value1" and "tag2=value2".
    text: az appconfig kv delete -n MyAppConfiguration --key color --tags tag1=value1 tag2=value2 --yes
"""

helps['appconfig enhanced-feature-flag import'] = """
type: command
short-summary: Import enhanced feature flags from a file or another App Configuration store.
long-summary: |
  File transfers default to appconfig/default: a JSON or YAML object containing
  feature_management.feature_flags, using id, conditions.client_filters and variants.configuration_value.
  Percentile allocation bounds use from/to in the default profile and percentile_from/percentile_to in appconfig/ffset.
  Use --profile appconfig/ffset for an items array of enhanced /ff resource objects with name,
  optional labels and tags, conditions.filters and variants.value/content_type.
  The export embeds profile: appconfig/ffset alongside items. Import detects it when --profile is omitted.
  An explicit --profile must agree with the file profile. Older bare arrays still require --profile appconfig/ffset.
  Legacy .NET feature-management and KVSet schemas are not supported. Read-only etag and last_modified
  properties are ignored. Labels default to null unless --label or --preserve-labels is specified.
  This command requires the enhanced feature flag client introduced with the enhanced-feature-flag command group.
  Default-profile filter parameters support native JSON values, including targeting audiences.
  Transfers stop on the first failure and report completed, failed and unattempted operations.
  Completed changes are not rolled back; strict deletions begin only after all writes succeed.
examples:
  - name: Import Microsoft Feature Management flags from JSON.
    text: az appconfig enhanced-feature-flag import -n MyAppConfiguration -s file --path flags.json --format json
  - name: Import enhanced flags from JSON, preserving labels and tags.
    text: az appconfig enhanced-feature-flag import -n MyAppConfiguration -s file --path flags.json --format json --profile appconfig/ffset --preserve-labels
  - name: Import matching flags from another store and assign a new label.
    text: az appconfig enhanced-feature-flag import -n MyAppConfiguration -s appconfig --src-name SourceStore --src-feature-name Beta* --src-label test --label production
  - name: Preview strict reconciliation of a destination label from YAML.
    text: az appconfig enhanced-feature-flag import -n MyAppConfiguration -s file --path flags.yaml --format yaml --label test --strict --dry-run
"""

helps['appconfig enhanced-feature-flag export'] = """
type: command
short-summary: Export enhanced feature flags to a file or another App Configuration store.
long-summary: |
  File transfers default to appconfig/default: a JSON or YAML object containing
  feature_management.feature_flags, using id, conditions.client_filters and variants.configuration_value.
  Percentile allocation bounds use from/to in the default profile and percentile_from/percentile_to in appconfig/ffset.
  This application format excludes labels, tags, etag and last_modified. Feature names must be unique;
  select a single label if a feature has multiple labels.
  Use --profile appconfig/ffset for an object containing profile: appconfig/ffset and an items array, preserving
  labels, tags and variant value/content_type but excluding etag and last_modified.
  Import detects the embedded profile when --profile is omitted.
  Legacy flags stored as key-values are not included.
  If --label is omitted, only flags with the null label are exported. Use --label "*" for all labels.
  Store transfers use the null destination label unless
  --dest-label or --preserve-labels is specified. Existing matching destination flags are not rewritten.
  Default-profile exports decode JSON-encoded filter parameters into native values.
  Store transfers stop on the first failure and report completed, failed and unattempted operations.
  Completed changes are not rolled back.
examples:
  - name: Export enhanced flags with all labels to JSON.
    text: az appconfig enhanced-feature-flag export -n MyAppConfiguration -d file --path flags.json --format json --profile appconfig/ffset --label "*"
  - name: Export enhanced flags with the null label to YAML.
    text: az appconfig enhanced-feature-flag export -n MyAppConfiguration -d file --path flags.yaml --format yaml --label ""
  - name: Copy enhanced flags between stores, preserving labels and replacing tags.
    text: az appconfig enhanced-feature-flag export -n MyAppConfiguration -d appconfig --dest-name DestinationStore --label "*" --preserve-labels --dest-tags team=app
  - name: Preview a filtered export without writing a file.
    text: az appconfig enhanced-feature-flag export -n MyAppConfiguration -d file --path flags.json --format json --feature-name Beta* --tags team=app --dry-run
"""

helps['appconfig kv export'] = """
type: command
short-summary: Export configurations to another place from your App Configuration store.
long-summary: |
  JSON exports with --profile appconfig/kvset contain profile: appconfig/kvset and an items array.
  Import detects this profile when --profile is omitted and the root contains an items array.
  Other root profile properties remain application key-values.
examples:
  - name: Export all keys and feature flags with label test to a json file. To use the Microsoft Feature Management schema when exporting feature flags to a file, set the environment variable AZURE_APPCONFIG_FM_COMPATIBLE to False.
    text: az appconfig kv export -n MyAppConfiguration --label test -d file --path D:/abc.json --format json
  - name: Export all keys with null label to an App Service application.
    text: az appconfig kv export -n MyAppConfiguration -d appservice --appservice-account MyAppService
  - name: Export all keys with label test excluding feature flags to a json file.
    text: az appconfig kv export -n MyAppConfiguration --label test -d file --path D:/abc.json --format json --skip-features
  - name: Export all keys and feature flags with all labels to another App Configuration store.
    text: az appconfig kv export -n MyAppConfiguration -d appconfig --dest-name AnotherAppConfiguration --key * --label * --preserve-labels
  - name: Export all keys and feature flags with all labels to another App Configuration store and overwrite destination labels.
    text: az appconfig kv export -n MyAppConfiguration -d appconfig --dest-name AnotherAppConfiguration --key * --label * --dest-label ExportedKeys
  - name: Export all keys to another App Configuration store using your 'az login' credentials.
    text: az appconfig kv export -d appconfig --endpoint https://myappconfiguration.azconfig.io --auth-mode login --dest-endpoint https://anotherappconfiguration.azconfig.io --dest-auth-mode login --key * --label * --preserve-labels
  - name: Export all keys and feature flags with label test using appconfig/kvset profile.
    text: az appconfig kv export -n MyAppConfiguration --label test -d file --path D:/abc.json --format json --profile appconfig/kvset
  - name: Export all keys to another App Configuration store from a snapshot of the source configuration
    text: az appconfig kv export -n MyAppConfiguration -d appconfig --dest-name AnotherAppConfiguration --snapshot MySnapshot
  - name: Export all keys and feature flags with specific tags to another App Configuration store.
    text: az appconfig kv export -n MyAppConfiguration -d appconfig --tags tag1=value1 tag2=value2 --dest-name AnotherAppConfiguration
  - name: Export all keys and feature flags to another App Configuration store and apply new tags.
    text: az appconfig kv export -n MyAppConfiguration -d appconfig --dest-name AnotherAppConfiguration --dest-tags newtag1=newvalue1
  - name: Preview the export result without making any changes to the App Configuration store.
    text: az appconfig kv export -n MyAppConfiguration --label test -d file --path D:/abc.json --format json --dry-run
"""

helps['appconfig kv import'] = """
type: command
short-summary: Import configurations into your App Configuration store from another place.
long-summary: |
  If --profile is omitted, use the profile embedded in a JSON file, otherwise use appconfig/default.
  An explicit --profile must agree with the file profile. Older KVSet files without profile metadata still require
  --profile appconfig/kvset. Detected profiles enforce the same argument restrictions as explicit profiles.
examples:
  - name: Import all keys and feature flags from a file and apply test label.
    text: az appconfig kv import -n MyAppConfiguration --label test -s file --path D:/abc.json --format json
  - name: Import all keys and feature flags with null label and apply new label from an App Configuration store.
    text: az appconfig kv import -n MyAppConfiguration -s appconfig --src-name AnotherAppConfiguration --label ImportedKeys
  - name: Import all keys from a snapshot of an App Configuration store.
    text: az appconfig kv import -n MyAppConfiguration -s appconfig --src-name AnotherAppConfiguration --src-snapshot MySnapshot
  - name: Import all keys and apply null label from an App Service application.
    text: az appconfig kv import -n MyAppConfiguration -s appservice --appservice-account MyAppService
  - name: Import all keys with label test and apply test2 label excluding feature flags from an App Configuration store.
    text: az appconfig kv import -n MyAppConfiguration -s appconfig --src-label test --label test2 --src-name AnotherAppConfiguration --skip-features
  - name: Import all keys and feature flags with all labels to another App Configuration store.
    text: az appconfig kv import -n MyAppConfiguration -s appconfig --src-name AnotherAppConfiguration --src-key * --src-label * --preserve-labels
  - name: Import all keys and feature flags from a JSON file and apply JSON content type.
    text: az appconfig kv import -n MyAppConfiguration -s file --path D:/abc.json --format json --separator . --content-type application/json
  - name: Import all keys to another App Configuration store using your 'az login' credentials.
    text: az appconfig kv import -s appconfig --endpoint https://myappconfiguration.azconfig.io --auth-mode login --src-endpoint https://anotherappconfiguration.azconfig.io --src-auth-mode login --src-key * --src-label * --preserve-labels
  - name: Import all keys and feature flags from a file using the appconfig/kvset format.
    text: az appconfig kv import -n MyAppConfiguration -s file --path D:/abc.json --format json --profile appconfig/kvset
  - name: Import all keys and feature flags with specific tags from an App Configuration store and apply new tags.
    text: az appconfig kv import -n MyAppConfiguration -s appconfig --src-name AnotherAppConfiguration --src-tags tag1=value1 tag2=value2 --tags newtag1=newvalue1
  - name: Import all keys and feature flags from a file and apply new tags.
    text: az appconfig kv import -n MyAppConfiguration -s file --path D:/abc.json --format json --tags tag1=value1
  - name: Preview the import result without making any changes to the App Configuration store.
    text: az appconfig kv import -n MyAppConfiguration -s file --path D:/abc.json --format json --dry-run

"""

helps['appconfig kv list'] = """
type: command
short-summary: List key-values.
examples:
  - name: List all key-values with null label.
    text: az appconfig kv list -n MyAppConfiguration --label \\0
  - name: List a specific key for any label start with v1. using connection string.
    text: az appconfig kv list --key color --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --label v1.*
  - name: List all keys with any labels and query only key, value and tags.
    text: az appconfig kv list --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --fields key value tags --datetime "2019-05-01T11:24:12Z"
  - name: List content of key vault reference with key prefix 'KVRef_' and only select key and value.
    text: az appconfig kv list -n MyAppConfiguration --key "KVRef_*" --resolve-keyvault --query "[*].{key:key, value:value}"
  - name: List key-values with multiple labels.
    text: az appconfig kv list --label test,prod,\\0 -n MyAppConfiguration
  - name: List all key-values with all labels using your 'az login' credentials.
    text: az appconfig kv list --endpoint https://myappconfiguration.azconfig.io --auth-mode login
  - name: List all key-values in a given snapshot of the app configuration store.
    text: az appconfig kv list --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --snapshot MySnapshot
  - name: List all key-values with specific tags
    text: az appconfig kv list -n MyAppConfiguration --tags tag1=value1 tag2=value2
  - name: List all key-values with tag name "tag1" with empty value
    text: az appconfig kv list -n MyAppConfiguration --tags tag1=
  - name: List all key-values with tag name "tag1" with null value
    text: az appconfig kv list -n MyAppConfiguration --tags tag1=\\0
  - name: List all key-values within a snapshot referenced by the key "MySnapshotRef".
    text: az appconfig kv list -n MyAppConfiguration --key MySnapshotRef --resolve-snapshot-references
"""

helps['appconfig kv lock'] = """
type: command
short-summary: Lock a key-value to prohibit write operations.
examples:
  - name: Lock a key-value using App Configuration store name.
    text: az appconfig kv lock -n MyAppConfiguration --key color --label test
  - name: Force locking a key-value using connection string.
    text: az appconfig kv lock --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key color --label test --yes
"""

helps['appconfig kv restore'] = """
type: command
short-summary: Restore key-values.
examples:
  - name: Restore all key-values to a specific point in time.
    text: az appconfig kv restore -n MyAppConfiguration --datetime "2019-05-01T11:24:12Z"
  - name: Restore a specific key for any label start with v1. using connection string to a specific point in time.
    text: az appconfig kv restore --key color --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --label v1.* --datetime "2019-05-01T11:24:12Z"
  - name: Restore all key-values with specific tags to a specific point in time.
    text: az appconfig kv restore -n MyAppConfiguration --tags tag1=value1 tag2=value2 --datetime "2019-05-01T11:24:12Z"
  - name: Preview the restore result without making any changes to the App Configuration store.
    text: az appconfig kv restore -n MyAppConfiguration --datetime "2019-05-01T11:24:12Z" --dry-run
"""

helps['appconfig kv set'] = """
type: command
short-summary: Set a key-value.
examples:
  - name: Set a key-value with label MyLabel.
    text: az appconfig kv set -n MyAppConfiguration --key color --label MyLabel --value red
  - name: Set a key with null label using connection string.
    text: az appconfig kv set --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key color --value red --tags key1=value1 key2=value2
  - name: Set a key with string value and JSON content type.
    text: az appconfig kv set -n MyAppConfiguration --key color --value \\"red\\" --content-type application/json
  - name: Set a key with list value and JSON content type.
    text: az appconfig kv set -n MyAppConfiguration --key options --value [1,2,3] --content-type application/activity+json;charset=utf-8
  - name: Set a key with null value and JSON content type.
    text: az appconfig kv set -n MyAppConfiguration --key foo --value null --content-type application/json
  - name: Set a key-value using your 'az login' credentials.
    text: az appconfig kv set --endpoint https://contoso.azconfig.io --key color --value red --auth-mode login
  - name: Set a key-value with a description.
    text: az appconfig kv set -n MyAppConfiguration --key color --value red --description "The theme color"
"""

helps['appconfig kv set-keyvault'] = """
type: command
short-summary: Set a keyvault reference.
examples:
  - name: Set a keyvault reference with label MyLabel.
    text: az appconfig kv set-keyvault -n MyAppConfiguration --key HostSecret --label MyLabel --secret-identifier https://contoso.vault.azure.net/Secrets/DummySecret/Dummyversion
  - name: Set a keyvault reference with null label and multiple tags using connection string.
    text: az appconfig kv set-keyvault --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key HostSecret --secret-identifier https://contoso.vault.azure.net/Secrets/DummySecret --tags tag1=value1 tag2=value2
  - name: Set a keyvault reference with a description.
    text: az appconfig kv set-keyvault -n MyAppConfiguration --key HostSecret --secret-identifier https://contoso.vault.azure.net/Secrets/DummySecret --description "Reference to the host secret"
"""

helps['appconfig kv set-snapshot-reference'] = """
type: command
short-summary: Set a snapshot reference.
examples:
  - name: Set a snapshot reference with label MyLabel.
    text: az appconfig kv set-snapshot-reference -n MyAppConfiguration --key MySnapshotRef --label MyLabel --snapshot-name MySnapshot
  - name: Set a snapshot reference using login-based authentication.
    text: az appconfig kv set-snapshot-reference --endpoint https://contoso.azconfig.io --key MySnapshotRef --snapshot-name MySnapshot --auth-mode login
  - name: Set a snapshot reference with tags using connection string.
    text: az appconfig kv set-snapshot-reference --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key MySnapshotRef --snapshot-name MySnapshot --tags tag1=value1 tag2=value2
  - name: Set a snapshot reference with a description.
    text: az appconfig kv set-snapshot-reference -n MyAppConfiguration --key MySnapshotRef --snapshot-name MySnapshot --description "Reference to MySnapshot"
"""

helps['appconfig kv show'] = """
type: command
short-summary: Show all attributes of a key-value.
examples:
  - name: Show a key-value using App Configuration store name with a specific label and datetime
    text: az appconfig kv show -n MyAppConfiguration --key color --label MyLabel --datetime "2019-05-01T11:24:12Z"
  - name: Show a key-value using connection string with label
    text: az appconfig kv show --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key color --label MyLabel
  - name: Show a key-value using your 'az login' credentials.
    text: az appconfig kv show --key color --auth-mode login --endpoint https://myappconfiguration.azconfig.io
"""

helps['appconfig kv unlock'] = """
type: command
short-summary: Unlock a key-value to gain write operations.
examples:
  - name: Unlock a key-value using App Configuration store name.
    text: az appconfig kv unlock -n MyAppConfiguration --key color --label test
  - name: Force unlocking a key-value using connection string.
    text: az appconfig kv unlock --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key color --label test --yes
"""

helps['appconfig list'] = """
type: command
short-summary: Lists all App Configuration stores under the current subscription.
examples:
  - name: List all App Configuration stores under a resource group
    text: az appconfig list -g MyResourceGroup
"""

helps['appconfig revision'] = """
type: group
short-summary: Manage revisions for key-values stored in an App Configuration store.
"""

helps['appconfig revision list'] = """
type: command
short-summary: Lists revision history of key-values.
examples:
  - name: List revision history of a key-value using App Configuration store name.
    text: az appconfig revision list -n MyAppConfiguration --key color --label test
  - name: List revision history of a key-value with multiple labels.
    text: az appconfig revision list -n MyAppConfiguration --key color --label test,prod,\\0
  - name: List revision history for key "color" with any labels using connection string
    text: az appconfig revision list --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --key color --datetime "2019-05-01T11:24:12Z"
  - name: List revision history for all items and query only key, value and last_modified.
    text: az appconfig revision list --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --fields key value last_modified
  - name: List revision history for all items with specific tags.
    text: az appconfig revision list -n MyAppConfiguration --tags tag1=value1 tag2=value2
  - name: List revision history for all items with tag name "tag1" with empty value.
    text: az appconfig revision list -n MyAppConfiguration --tags tag1=
  - name : List revision history for all items with tag name "tag1" with null value
    text: az appconfig revision list -n MyAppConfiguration --tags tag1=\\0
"""

helps['appconfig replica'] = """
type: group
short-summary: Manage replicas of an App Configuration store.
"""

helps['appconfig replica list'] = """
type: command
short-summary: List replicas of an App Configuration store.
examples:
  - name: List replicas of an App Configuration store.
    text: az appconfig replica list --store-name MyAppConfiguration
"""

helps['appconfig replica show'] = """
type: command
short-summary: Show details of a replica of an App Configuration store.
examples:
  - name: Show details of a replica of an App Configuration store.
    text: az appconfig replica show --store-name MyAppConfiguration --name MyReplicaName
"""

helps['appconfig replica create'] = """
type: command
short-summary: Create a new replica of an App Configuration store.
examples:
  - name: Create a new replica of an App Configuration store at a location.
    text: az appconfig replica create --store-name MyAppConfiguration --name MyReplicaName --location westus
"""

helps['appconfig replica delete'] = """
type: command
short-summary: Delete a replica of an App Configuration store.
examples:
  - name: Delete a replica of an App Configuration store.
    text: az appconfig replica delete --store-name MyAppConfiguration --name MyReplicaName
"""

helps['appconfig show'] = """
type: command
short-summary: Show properties of an App Configuration store.
examples:
  - name: Show properties of an App Configuration store
    text: az appconfig show -g MyResourceGroup -n MyAppConfiguration
"""

helps['appconfig update'] = """
type: command
short-summary: Update an App Configuration store.
examples:
  - name: Update tags of an App Configuration store
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --tags key1=value1 key2=value2
  - name: Upgrade sku of an App Configuration store to the standard tier
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --sku Standard
  - name: Upgrade sku of an App Configuration store to the premium tier
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --sku Premium
  - name: Enable customer encryption key with system assigned identity
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --encryption-key-name myKey --encryption-key-version keyVersion --encryption-key-vault https://keyVaultName.vault.azure.net
  - name: Remove customer encryption key
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --encryption-key-name ""
  - name: Update an App Configuration store to enable public network access and disable local auth.
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --enable-public-network true --disable-local-auth true
  - name: Update an App Configuration store to set ARM authentication mode set to Pass-through.
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --arm-auth-mode pass-through
  - name: Update an App Configuration store to set ARM authentication mode set to Pass-through and enable private network access via ARM Private Link.
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --arm-auth-mode pass-through --enable-arm-private-network-access true
  - name: Update an App Configuration store to set a key-value revision retention period of one day (in seconds).
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --kv-revision-retention-period 86400
  - name: Update an App Configuration store to link an Azure Front Door profile.
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --azure-front-door-profile /subscriptions/<SUBSCRIPTION_ID>/resourceGroups/<RESOURCEGROUP>/providers/Microsoft.Cdn/profiles/<PROFILE_NAME>
  - name: Update an App Configuration store to unlink an Azure Front Door profile.
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --azure-front-door-profile ""
  - name: Link an Application Insights resource to an App Configuration store for telemetry collection.
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --appinsights-resource /subscriptions/<SUBSCRIPTIONID>/resourceGroups/<RESOURCEGROUP>/providers/microsoft.insights/components/MyAppInsights
  - name: Unlink Application Insights from an App Configuration store.
    text: az appconfig update -g MyResourceGroup -n MyAppConfiguration --appinsights-resource ""
"""

helps['appconfig feature'] = """
    type: group
    short-summary: Manage feature flags stored in an App Configuration store.
    """

helps['appconfig feature set'] = """
    type: command
    short-summary: Set a feature flag.
    examples:
        - name: Set a feature flag with label MyLabel.
          text:
            az appconfig feature set -n MyAppConfiguration --feature color --label MyLabel
        - name: Set a feature flag with null label using connection string and set a description.
          text:
            az appconfig feature set --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --description "This is a colorful feature"
        - name: Set a feature flag using your 'az login' credentials.
          text:
            az appconfig feature set --endpoint https://myappconfiguration.azconfig.io --feature color --label MyLabel --auth-mode login
        - name: Set a feature flag with name "Beta" and custom key ".appconfig.featureflag/MyApp1:Beta".
          text:
            az appconfig feature set -n MyAppConfiguration --feature Beta --key .appconfig.featureflag/MyApp1:Beta
        - name: Set a feature flag with name "Beta" and custom key ".appconfig.featureflag/MyApp1:Beta" with tags "tag1=value1" and "tag2=value2".
          text:
            az appconfig feature set -n MyAppConfiguration --feature Beta --key .appconfig.featureflag/MyApp1:Beta --tags tag1=value1 tag2=value2
        - name: Set a feature flag with telemetry enabled.
          text:
            az appconfig feature set -n MyAppConfiguration --feature color --telemetry-enabled
        - name: Disable telemetry on a feature flag.
          text:
            az appconfig feature set -n MyAppConfiguration --feature color --telemetry-enabled false
    """

helps['appconfig feature delete'] = """
    type: command
    short-summary: Delete feature flag.
    examples:
        - name: Delete a feature using App Configuration store name without confirmation.
          text:
            az appconfig feature delete -n MyAppConfiguration --feature color --label MyLabel --yes
        - name: Delete a feature using connection string.
          text:
            az appconfig feature delete --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --label MyLabel
        - name: Delete a feature using App Configuration store endpoint and your 'az login' credentials.
          text:
            az appconfig feature delete --endpoint https://myappconfiguration.azconfig.io --feature color --auth-mode login
        - name: Delete a feature whose name is "Beta" but key is ".appconfig.featureflag/MyApp1:Beta".
          text:
            az appconfig feature delete -n MyAppConfiguration --key .appconfig.featureflag/MyApp1:Beta --yes
        - name: Delete a feature whose name is "Beta" but key is ".appconfig.featureflag/MyApp1:Beta" with tags "tag1=value1" and "tag2=value2".
          text:
            az appconfig feature delete -n MyAppConfiguration --key .appconfig.featureflag/MyApp1:Beta --tags tag1=value1 tag2=value2 --yes
    """

helps['appconfig feature show'] = """
    type: command
    short-summary: Show all attributes of a feature flag.
    examples:
        - name: Show a feature flag using App Configuration store name with a specific label
          text:
            az appconfig feature show -n MyAppConfiguration --feature color --label MyLabel
        - name: Show a feature flag using connection string and field filters
          text:
            az appconfig feature show --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --fields key locked conditions state
        - name: Show a feature flag using App Configuration store endpoint and your 'az login' credentials.
          text:
            az appconfig feature show --endpoint https://myappconfiguration.azconfig.io --feature color --auth-mode login
        - name: Show a feature whose name is "Beta" but key is ".appconfig.featureflag/MyApp1:Beta".
          text:
            az appconfig feature show -n MyAppConfiguration --key .appconfig.featureflag/MyApp1:Beta
    """

helps['appconfig feature list'] = """
    type: command
    short-summary: List feature flags.
    examples:
        - name: List all feature flags.
          text:
            az appconfig feature list -n MyAppConfiguration
        - name: List all feature flags with null labels.
          text:
            az appconfig feature list -n MyAppConfiguration --label \\0
        - name: List a specific feature for any label start with v1. using connection string.
          text:
            az appconfig feature list --feature color --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --label v1.*
        - name: List all features with any labels and query only key, state and conditions.
          text:
            az appconfig feature list --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --fields key state conditions
        - name: List 150 feature flags with any labels.
          text:
            az appconfig feature list --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx  --top 150
        - name: List feature flags with multiple labels.
          text:
            az appconfig feature list --label test,prod,\\0 -n MyAppConfiguration
        - name: List all features starting with "MyApp1".
          text:
            az appconfig feature list -n MyAppConfiguration --key .appconfig.featureflag/MyApp1*
        - name: List all feature flags with specific tags.
          text:
            az appconfig feature list -n MyAppConfiguration --tags tag1=value1 tag2=value2
        - name: List all feature flags with tag name "tag1" with empty value.
          text:
            az appconfig feature list -n MyAppConfiguration --tags tag1=
    """

helps['appconfig feature lock'] = """
    type: command
    short-summary: Lock a feature flag to prohibit write operations.
    examples:
        - name: Lock a feature using App Configuration store name.
          text:
            az appconfig feature lock -n MyAppConfiguration --feature color --label test
        - name: Force locking a feature using connection string.
          text:
            az appconfig feature lock --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --label test --yes
        - name: Lock a feature whose name is "Beta" but key is ".appconfig.featureflag/MyApp1:Beta".
          text:
            az appconfig feature lock -n MyAppConfiguration --key .appconfig.featureflag/MyApp1:Beta
    """

helps['appconfig feature unlock'] = """
    type: command
    short-summary: Unlock a feature to gain write operations.
    examples:
        - name: Unlock a feature using App Configuration store name.
          text:
            az appconfig feature unlock -n MyAppConfiguration --feature color --label test
        - name: Force unlocking a feature using connection string.
          text:
            az appconfig feature unlock --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --label test --yes
        - name: Unlock a feature whose name is "Beta" but key is ".appconfig.featureflag/MyApp1:Beta".
          text:
            az appconfig feature unlock -n MyAppConfiguration --key .appconfig.featureflag/MyApp1:Beta
    """

helps['appconfig feature enable'] = """
    type: command
    short-summary: Enable a feature flag to turn it ON for use.
    examples:
        - name: enable a feature using App Configuration store name.
          text:
            az appconfig feature enable -n MyAppConfiguration --feature color --label test
        - name: Force enabling a feature using connection string.
          text:
            az appconfig feature enable --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --label test --yes
        - name: Enable a feature whose name is "Beta" but key is ".appconfig.featureflag/MyApp1:Beta".
          text:
            az appconfig feature enable -n MyAppConfiguration --key .appconfig.featureflag/MyApp1:Beta
    """

helps['appconfig feature disable'] = """
    type: command
    short-summary: Disable a feature flag to turn it OFF for use.
    examples:
        - name: disable a feature using App Configuration store name.
          text:
            az appconfig feature disable -n MyAppConfiguration --feature color --label test
        - name: Force disabling a feature using connection string.
          text:
            az appconfig feature disable --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --label test --yes
        - name: Disable a feature whose name is "Beta" but key is ".appconfig.featureflag/MyApp1:Beta".
          text:
            az appconfig feature disable -n MyAppConfiguration --key .appconfig.featureflag/MyApp1:Beta
    """

helps['appconfig enhanced-feature-flag'] = """
    type: group
    short-summary: Manage enhanced feature flags stored in an App Configuration store.
    """

helps['appconfig enhanced-feature-flag set'] = """
    type: command
    short-summary: Set an enhanced feature flag.
    long-summary: |
        Without --flag, preserve unspecified properties and fail if another operation changes the flag before the write completes.
        Providing --flag replaces the entire flag unconditionally.
    examples:
        - name: Set an enhanced feature flag with label MyLabel.
          text:
            az appconfig enhanced-feature-flag set -n MyAppConfiguration --feature-name color --label MyLabel
        - name: Set an enhanced feature flag with null label using connection string and set a description.
          text:
            az appconfig enhanced-feature-flag set --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --feature-name color --description "This is a colorful feature"
        - name: Set an enhanced feature flag using your 'az login' credentials.
          text:
            az appconfig enhanced-feature-flag set --endpoint https://myappconfiguration.azconfig.io --feature-name color --label MyLabel --auth-mode login
        - name: Set an enhanced feature flag with tags "tag1=value1" and "tag2=value2".
          text:
            az appconfig enhanced-feature-flag set -n MyAppConfiguration --feature-name color --tags tag1=value1 tag2=value2
        - name: Set an enhanced feature flag with telemetry enabled.
          text:
            az appconfig enhanced-feature-flag set -n MyAppConfiguration --feature-name color --telemetry-enabled
        - name: Disable telemetry on an enhanced feature flag.
          text:
            az appconfig enhanced-feature-flag set -n MyAppConfiguration --feature-name color --telemetry-enabled false
        - name: Set the entire enhanced feature flag from an inline JSON object.
          text:
            az appconfig enhanced-feature-flag set -n MyAppConfiguration --flag '{"name":"Beta","enabled":true,"conditions":{"requirement_type":"Any","filters":[{"name":"Microsoft.TimeWindow","parameters":{"Start":"Wed, 01 Jan 2025 00:00:00 GMT"}}]}}'
        - name: Set the entire enhanced feature flag using shorthand syntax.
          text:
            az appconfig enhanced-feature-flag set -n MyAppConfiguration --flag "{name:Beta,enabled:true,conditions:{requirement_type:Any,filters:[{name:Microsoft.TimeWindow,parameters:{Start:'Wed, 01 Jan 2025 00:00:00 GMT'}}]}}"
        - name: Set the entire enhanced feature flag from a JSON file.
          text:
            az appconfig enhanced-feature-flag set -n MyAppConfiguration --flag @flag.json
        - name: Set the entire enhanced feature flag by reading the JSON from stdin.
          text:
            cat flag.json | az appconfig enhanced-feature-flag set -n MyAppConfiguration --flag @-
    """

helps['appconfig enhanced-feature-flag delete'] = """
    type: command
    short-summary: Delete enhanced feature flags.
    examples:
        - name: Delete an enhanced feature flag using App Configuration store name without confirmation.
          text:
            az appconfig enhanced-feature-flag delete -n MyAppConfiguration --feature-name color --label MyLabel --yes
        - name: Delete an enhanced feature flag using connection string.
          text:
            az appconfig enhanced-feature-flag delete --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --feature-name color --label MyLabel
        - name: Delete all enhanced feature flags with label MyLabel using App Configuration store name.
          text:
            az appconfig enhanced-feature-flag delete -n MyAppConfiguration --feature-name * --label MyLabel --yes
        - name: Delete all enhanced feature flags beginning with "MyApp" across all labels using App Configuration store name.
          text:
            az appconfig enhanced-feature-flag delete -n MyAppConfiguration --feature-name MyApp* --label * --yes
        - name: Delete an enhanced feature flag using App Configuration store endpoint and your 'az login' credentials.
          text:
            az appconfig enhanced-feature-flag delete --endpoint https://myappconfiguration.azconfig.io --feature-name color --auth-mode login
    """

helps['appconfig enhanced-feature-flag show'] = """
    type: command
    short-summary: Show all attributes of an enhanced feature flag.
    examples:
        - name: Show an enhanced feature flag using App Configuration store name with a specific label.
          text:
            az appconfig enhanced-feature-flag show -n MyAppConfiguration --feature-name color --label MyLabel
        - name: Show an enhanced feature flag using connection string and field filters.
          text:
            az appconfig enhanced-feature-flag show --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --feature-name color --fields name enabled conditions
        - name: Show an enhanced feature flag using App Configuration store endpoint and your 'az login' credentials.
          text:
            az appconfig enhanced-feature-flag show --endpoint https://myappconfiguration.azconfig.io --feature-name color --auth-mode login
    """

helps['appconfig enhanced-feature-flag list'] = """
    type: command
    short-summary: List enhanced feature flags.
    examples:
        - name: List all enhanced feature flags.
          text:
            az appconfig enhanced-feature-flag list -n MyAppConfiguration
        - name: List all enhanced feature flags with null labels/(No Label) in the portal.
          text:
            az appconfig enhanced-feature-flag list -n MyAppConfiguration --label \\0
        - name: List a specific feature for any label starting with v1. using connection string.
          text:
            az appconfig enhanced-feature-flag list --feature-name color --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --label v1.*
        - name: List all features with any labels and query only name, enabled and conditions.
          text:
            az appconfig enhanced-feature-flag list --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --fields name enabled conditions
        - name: List 150 enhanced feature flags with any labels.
          text:
            az appconfig enhanced-feature-flag list --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --top 150
        - name: List all enhanced feature flags with specific tags.
          text:
            az appconfig enhanced-feature-flag list -n MyAppConfiguration --tags tag1=value1 tag2=value2
    """

helps['appconfig enhanced-feature-flag enable'] = """
    type: command
    short-summary: Enable an enhanced feature flag to turn it ON for use.
    long-summary: Fail if another operation changes or deletes the flag before the update completes.
    examples:
        - name: Enable an enhanced feature flag using App Configuration store name.
          text:
            az appconfig enhanced-feature-flag enable -n MyAppConfiguration --feature-name color --label test
        - name: Force enabling an enhanced feature flag using connection string.
          text:
            az appconfig enhanced-feature-flag enable --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --feature-name color --label test --yes
    """

helps['appconfig enhanced-feature-flag disable'] = """
    type: command
    short-summary: Disable an enhanced feature flag to turn it OFF for use.
    long-summary: Fail if another operation changes or deletes the flag before the update completes.
    examples:
        - name: Disable an enhanced feature flag using App Configuration store name.
          text:
            az appconfig enhanced-feature-flag disable -n MyAppConfiguration --feature-name color --label test
        - name: Force disabling an enhanced feature flag using connection string.
          text:
            az appconfig enhanced-feature-flag disable --connection-string "Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx" --feature-name color --label test --yes
    """

helps['appconfig enhanced-feature-flag audience'] = """
    type: group
    short-summary: Manage the audience (targeting filter) of an enhanced feature flag.
    """

helps['appconfig enhanced-feature-flag audience set'] = """
    type: command
    short-summary: Set the audience of an enhanced feature flag.
    long-summary: |
        Update the Microsoft.Targeting filter of the feature flag, or add it if the flag has none. Only the specified values change, and each list replaces the existing list.
        If the flag has other filters, its requirement type decides how they combine: with Any (the default), the feature is on when any filter passes; with All, only when all filters pass. Use 'az appconfig enhanced-feature-flag set --requirement-type' to change it.
        Fail if the flag doesn't exist, has more than one targeting filter, or is changed by another operation before the update completes.
    examples:
        - name: Set the default rollout percentage to 50.
          text:
            az appconfig enhanced-feature-flag audience set -n MyAppConfiguration --feature-name Beta --default-percentage 50
        - name: Set the users and groups who get the feature.
          text:
            az appconfig enhanced-feature-flag audience set -n MyAppConfiguration --feature-name Beta --users alice@contoso.com bob@contoso.com --groups Ring0=100 Ring1=20
        - name: Exclude users and groups.
          text:
            az appconfig enhanced-feature-flag audience set -n MyAppConfiguration --feature-name Beta --excluded-users carol@contoso.com --excluded-groups Contractors
        - name: Clear the users.
          text:
            az appconfig enhanced-feature-flag audience set -n MyAppConfiguration --feature-name Beta --users ""
    """

helps['appconfig enhanced-feature-flag audience users'] = """
    type: group
    short-summary: Manage the users who get an enhanced feature flag.
    """

helps['appconfig enhanced-feature-flag audience users add'] = """
    type: command
    short-summary: Add users to the audience of an enhanced feature flag.
    long-summary: Add the Microsoft.Targeting filter if the flag has none. Skip users who are already in the audience.
    examples:
        - name: Add two users.
          text:
            az appconfig enhanced-feature-flag audience users add -n MyAppConfiguration --feature-name Beta --users alice@contoso.com bob@contoso.com
    """

helps['appconfig enhanced-feature-flag audience users remove'] = """
    type: command
    short-summary: Remove users from the audience of an enhanced feature flag.
    long-summary: Skip users who aren't in the audience.
    examples:
        - name: Remove a user.
          text:
            az appconfig enhanced-feature-flag audience users remove -n MyAppConfiguration --feature-name Beta --users bob@contoso.com
    """

helps['appconfig enhanced-feature-flag audience groups'] = """
    type: group
    short-summary: Manage the groups who get an enhanced feature flag.
    """

helps['appconfig enhanced-feature-flag audience groups add'] = """
    type: command
    short-summary: Add groups to the audience of an enhanced feature flag.
    long-summary: Add the Microsoft.Targeting filter if the flag has none. For a group that is already in the audience, update its percentage.
    examples:
        - name: Add two groups. All users in Ring0 and 20 percent of the users in Ring1 get the feature.
          text:
            az appconfig enhanced-feature-flag audience groups add -n MyAppConfiguration --feature-name Beta --groups Ring0=100 Ring1=20
    """

helps['appconfig enhanced-feature-flag audience groups remove'] = """
    type: command
    short-summary: Remove groups from the audience of an enhanced feature flag.
    long-summary: Skip groups that aren't in the audience.
    examples:
        - name: Remove a group.
          text:
            az appconfig enhanced-feature-flag audience groups remove -n MyAppConfiguration --feature-name Beta --groups Ring1
    """

helps['appconfig enhanced-feature-flag audience excluded-users'] = """
    type: group
    short-summary: Manage the users who never get an enhanced feature flag.
    """

helps['appconfig enhanced-feature-flag audience excluded-users add'] = """
    type: command
    short-summary: Exclude users from an enhanced feature flag.
    long-summary: Add the Microsoft.Targeting filter if the flag has none. Skip users who are already excluded.
    examples:
        - name: Exclude a user.
          text:
            az appconfig enhanced-feature-flag audience excluded-users add -n MyAppConfiguration --feature-name Beta --users carol@contoso.com
    """

helps['appconfig enhanced-feature-flag audience excluded-users remove'] = """
    type: command
    short-summary: Stop excluding users from an enhanced feature flag.
    long-summary: Skip users who aren't excluded.
    examples:
        - name: Stop excluding a user.
          text:
            az appconfig enhanced-feature-flag audience excluded-users remove -n MyAppConfiguration --feature-name Beta --users carol@contoso.com
    """

helps['appconfig enhanced-feature-flag audience excluded-groups'] = """
    type: group
    short-summary: Manage the groups whose users never get an enhanced feature flag.
    """

helps['appconfig enhanced-feature-flag audience excluded-groups add'] = """
    type: command
    short-summary: Exclude groups from an enhanced feature flag.
    long-summary: Add the Microsoft.Targeting filter if the flag has none. Skip groups that are already excluded.
    examples:
        - name: Exclude two groups.
          text:
            az appconfig enhanced-feature-flag audience excluded-groups add -n MyAppConfiguration --feature-name Beta --groups Contractors Vendors
    """

helps['appconfig enhanced-feature-flag audience excluded-groups remove'] = """
    type: command
    short-summary: Stop excluding groups from an enhanced feature flag.
    long-summary: Skip groups that aren't excluded.
    examples:
        - name: Stop excluding a group.
          text:
            az appconfig enhanced-feature-flag audience excluded-groups remove -n MyAppConfiguration --feature-name Beta --groups Vendors
    """

helps['appconfig enhanced-feature-flag schedule'] = """
    type: group
    short-summary: Manage the schedule (time window filter) of an enhanced feature flag.
    """

helps['appconfig enhanced-feature-flag schedule set'] = """
    type: command
    short-summary: Set the schedule of an enhanced feature flag.
    long-summary: |
        Update the Microsoft.TimeWindow filter of the feature flag, or add it if the flag has none. Only the specified values change. The schedule takes effect only when the flag is enabled.
        If the flag has other filters, its requirement type decides how they combine: with Any (the default), the feature is on when any filter passes; with All, only when all filters pass. Use 'az appconfig enhanced-feature-flag set --requirement-type' to change it.
        Fail if the flag doesn't exist, has more than one time window filter, has a recurring time window, or is changed by another operation before the update completes.
    examples:
        - name: Set the start time to 2027-01-01 00:00 PST.
          text:
            az appconfig enhanced-feature-flag schedule set -n MyAppConfiguration --feature-name Beta --start 2027-01-01T00:00:00-08:00
        - name: Set the start and end time.
          text:
            az appconfig enhanced-feature-flag schedule set -n MyAppConfiguration --feature-name Beta --start 2027-01-01T00:00:00Z --end 2027-02-01T00:00:00Z
        - name: Remove the end time.
          text:
            az appconfig enhanced-feature-flag schedule set -n MyAppConfiguration --feature-name Beta --end ""
    """

helps['appconfig enhanced-feature-flag telemetry'] = """
    type: group
    short-summary: Manage telemetry of an enhanced feature flag.
    """

helps['appconfig enhanced-feature-flag telemetry enable'] = """
    type: command
    short-summary: Enable telemetry for an enhanced feature flag.
    examples:
        - name: Enable telemetry for a feature flag with label MyLabel.
          text:
            az appconfig enhanced-feature-flag telemetry enable -n MyAppConfiguration --feature-name Beta --label MyLabel
    """

helps['appconfig enhanced-feature-flag telemetry disable'] = """
    type: command
    short-summary: Disable telemetry for an enhanced feature flag.
    examples:
        - name: Disable telemetry for a feature flag with label MyLabel.
          text:
            az appconfig enhanced-feature-flag telemetry disable -n MyAppConfiguration --feature-name Beta --label MyLabel
    """

helps['appconfig feature filter'] = """
    type: group
    short-summary: Manage filters associated with feature flags stored in an App Configuration store.
    """

helps['appconfig feature filter add'] = """
    type: command
    short-summary: Add a filter to a feature flag.
    examples:
        - name: Add a filter for feature 'color' with label MyLabel with name 'MyFilter' and 2 parameters.
          text:
            az appconfig feature filter add -n MyAppConfiguration --feature color --label MyLabel --filter-name MyFilter --filter-parameters Name=\\"Value\\" Name2=\\"Value2\\"
        - name: Insert a filter at index 2 (zero-based index) for feature 'color' with label MyLabel and filter name 'MyFilter' with no parameters
          text:
            az appconfig feature filter add -n MyAppConfiguration --feature color --label MyLabel --filter-name MyFilter --index 2
        - name: Add a filter with name 'MyFilter' using connection string.
          text:
            az appconfig feature filter add --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --filter-name MyFilter
        - name: Add a filter with name 'MyFilter' using App Configuration store endpoint and your 'az login' credentials.
          text:
            az appconfig feature filter add --endpoint=https://contoso.azconfig.io --feature color --filter-name MyFilter --auth-mode login
        - name: Add a filter for feature 'color' with label MyLabel with name 'MyFilter' and array parameters.
          text:
            az appconfig feature filter add -n MyAppConfiguration --feature color --label MyLabel --filter-name MyFilter --filter-parameters ArrayParam=[1,2,3]
    """

helps['appconfig feature filter update'] = """
  type: command
  short-summary: Update a filter in a feature flag.
  examples:
      - name: Update the filter for feature 'color' with label MyLabel with name 'MyFilter' and 2 parameters.
        text:
          az appconfig feature filter update -n MyAppConfiguration --feature color --label MyLabel --filter-name MyFilter --filter-parameters Name=\\"Value\\" Name2=\\"Value2\\"
      - name: Update the filter at index 2 (zero-based index) for feature 'color' with label MyLabel with name 'MyFilter' and 2 parameters.
        text:
          az appconfig feature filter update -n MyAppConfiguration --feature color --label MyLabel --filter-name MyFilter --filter-parameters Name=\\"Value\\" Name2=\\"Value2\\" --index 2
      - name: Update a filter for feature 'color' with label MyLabel and filter name 'MyFilter' with no parameters
        text:
          az appconfig feature filter update -n MyAppConfiguration --feature color --label MyLabel --filter-name MyFilter
      - name: Update the filter for feature 'color' with label MyLabel with name 'MyFilter' and array parameters.
        text:
          az appconfig feature filter update -n MyAppConfiguration --feature color --label MyLabel --filter-name MyFilter --filter-parameters ArrayParam=[1,2,3]
  """

helps['appconfig feature filter delete'] = """
    type: command
    short-summary: Delete a filter from a feature flag.
    examples:
        - name: Delete a filter from a feature using App Configuration store name without confirmation.
          text:
            az appconfig feature filter delete -n MyAppConfiguration --feature color --filter-name MyFilter --yes
        - name: Delete a filter from a feature when you have multiple filters with that same name.
          text:
            az appconfig feature filter delete --feature color --filter-name MyFilter --index 2 --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx
        - name: Delete all filters of a feature using App Configuration store name without confirmation.
          text:
            az appconfig feature filter delete -n MyAppConfiguration --feature color --label MyLabel --all --yes
    """

helps['appconfig feature filter show'] = """
    type: command
    short-summary: Show filters of a feature flag.
    examples:
        - name: Show one unique feature filter when you have multiple filters with that same name.
          text:
            az appconfig feature filter show -n MyAppConfiguration --feature color --filter-name MyFilter --index 2
        - name: Show all instances of a feature filter when you have multiple filters with that same name.
          text:
            az appconfig feature filter show --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx --feature color --filter-name MyFilter
    """

helps['appconfig feature filter list'] = """
    type: command
    short-summary: List all filters for a feature flag.
    examples:
        - name: List all filters for feature flag 'color'.
          text:
            az appconfig feature filter list -n MyAppConfiguration --feature color --all
        - name: List 150 filters for feature flag 'color'
          text:
            az appconfig feature filter list --connection-string Endpoint=https://contoso.azconfig.io;Id=xxx;Secret=xxx  --feature color --top 150
        - name: List all filters for feature flag 'color' using your 'az login' credentials.
          text:
            az appconfig feature filter list --endpoint https://myappconfiguration.azconfig.io --feature color --all --auth-mode login
    """


helps['appconfig snapshot'] = """
    type: group
    short-summary: Manage snapshots associated with an app configuration store.
    """

helps['appconfig network-security-perimeter-configuration'] = """
    type: group
    short-summary: Manage network security perimeter configurations for an App Configuration store.
    """

helps['appconfig network-security-perimeter-configuration list'] = """
    type: command
    short-summary: List all network security perimeter configurations for an App Configuration store.
    examples:
        - name: List all network security perimeter configurations for an App Configuration store.
          text:
            az appconfig network-security-perimeter-configuration list --store-name MyAppConfiguration -g MyResourceGroup
    """

helps['appconfig network-security-perimeter-configuration show'] = """
    type: command
    short-summary: Show a specific network security perimeter configuration for an App Configuration store.
    examples:
        - name: Show a network security perimeter configuration by name.
          text:
            az appconfig network-security-perimeter-configuration show --store-name MyAppConfiguration -g MyResourceGroup --name MyNspConfigurationName
    """

helps['appconfig network-security-perimeter-configuration reconcile'] = """
    type: command
    short-summary: Force a refresh of the specified network security perimeter configuration for an App Configuration store.
    examples:
        - name: Reconcile a network security perimeter configuration.
          text:
            az appconfig network-security-perimeter-configuration reconcile --store-name MyAppConfiguration -g MyResourceGroup --name MyNspConfigurationName
    """

helps['appconfig snapshot create'] = """
    type: command
    short-summary: Create an app configuration snapshot.
    examples:
        - name: Create a snapshot MySnapshot of all keys starting with 'Test' in configuration store MyAppConfiguration.
          text:
            az appconfig snapshot create -s MySnapshot -n MyAppConfiguration --filters '{\\"key\\":\\"Test*\\"}'
        - name: Create a snapshot MySnapshot of all keys starting with 'abc' and a retention period of 1 hour.
          text:
            az appconfig snapshot create -s MySnapshot -n MyAppConfiguration --filters '{\\"key\\":\\"abc*\\"}' --retention-period 3600
        - name: Create a snapshot of all keys starting with 'app/' and no label as default, then override the key-values with keys with the label 'prod' if they exist.
          text:
            az appconfig snapshot create -s MySnapshot -n MyAppConfiguration --filters '{\\"key\\":\\"app/*\\"}' '{\\"key\\":\\"app/*\\", \\"label\\":\\"prod\\"}' --composition-type 'key'
        - name: Create a snapshot of all keys starting with 'Test' and have tags 'tag1=value1' and 'tag2=value2'.
          text:
            az appconfig snapshot create -s MySnapshot -n MyAppConfiguration --filters '{\\"key\\":\\"Test*\\", \\"tags\\":[\\"tag1=value1\\", \\"tag2=value2\\"]}'
        - name: Create a snapshot MySnapshot with a description.
          text:
            az appconfig snapshot create -s MySnapshot -n MyAppConfiguration --filters '{\\"key\\":\\"Test*\\"}' --description "Snapshot of Test key-values"
    """

helps['appconfig snapshot show'] = """
    type: command
    short-summary: Show all attributes of an app configuration snapshot.
    examples:
        - name: Show an app configuration snapshot with name MySnapshot in configuration store MyAppConfiguration.
          text:
            az appconfig snapshot show -s MySnapshot -n MyAppConfiguration
    """

helps['appconfig snapshot list'] = """
    type: command
    short-summary: List snapshots.
    examples:
        - name: List all snapshots with names starting with the prefix 'abc'.
          text:
            az appconfig snapshot list -s abc* -n MyAppConfiguration
        - name: List all archived snapshots.
          text:
            az appconfig snapshot list --status archived -n MyAppConfiguration
        - name: List all provisioning snapshots with names starting with the prefix 'app'.
          text:
            az appconfig snapshot list -s app* --status provisioning -n MyAppConfiguration
        - name: List all failed and provisioning snapshots.
          text:
            az appconfig snapshot list --status failed provisioning -n MyAppConfiguration
    """

helps['appconfig snapshot archive'] = """
    type: command
    short-summary: Archive a snapshot.
    examples:
        - name: Archive snapshot MySnapshot in configuration store MyAppConfiguration.
          text:
            az appconfig snapshot archive -s MySnapshot -n MyAppConfiguration
    """

helps['appconfig snapshot recover'] = """
    type: command
    short-summary: Recover an archived snapshot.
    examples:
        - name: Recover snapshot MySnapshot in configuration store MyAppConfiguration.
          text:
            az appconfig snapshot recover -s MySnapshot -n MyAppConfiguration
    """
