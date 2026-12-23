# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

# pylint: disable=line-too-long, too-many-statements

from azure.cli.core.commands import CliCommandType

from ._client_factory import cf_configstore, cf_configstore_operations, cf_replicas, cf_nsp_configurations
from ._format import (configstore_credential_format,
                      configstore_identity_format,
                      configstore_output_format,
                      keyvalue_entry_format,
                      featureflag_entry_format,
                      enhanced_featureflag_entry_format,
                      featurefilter_entry_format,
                      deleted_configstore_output_format,
                      configstore_replica_output_format,
                      configstore_snapshot_output_format,
                      configstore_nsp_output_format)


def load_command_table(self, _):

    configstore_custom_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.custom#{}',
        table_transformer=configstore_output_format,
        client_factory=cf_configstore
    )

    configstore_identity_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.custom#{}',
        table_transformer=configstore_identity_format,
        client_factory=cf_configstore
    )

    configstore_credential_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.custom#{}',
        table_transformer=configstore_credential_format,
        client_factory=cf_configstore
    )

    configstore_keyvalue_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.keyvalue#{}',
        table_transformer=keyvalue_entry_format,
        client_factory=cf_configstore_operations
    )

    configstore_replica_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.custom#{}',
        table_transformer=configstore_replica_output_format,
        client_factory=cf_replicas
    )

    configstore_snapshot_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.snapshot#{}',
        table_transformer=configstore_snapshot_output_format
    )

    configstore_nsp_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.network_security_perimeter#{}',
        table_transformer=configstore_nsp_output_format,
        client_factory=cf_nsp_configurations
    )

    configstore_enhanced_featureflag_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.enhanced_feature#{}',
        table_transformer=enhanced_featureflag_entry_format
    )

    def get_custom_sdk(custom_module, client_factory, table_transformer):
        """Returns a CliCommandType instance with specified operation template based on the given custom module name.
        This is useful when the command is not defined in the default 'custom' module but instead in a module under
        'operations' package."""
        return CliCommandType(
            operations_tmpl='azure.cli.command_modules.appconfig.{}#'.format(custom_module) + '{}',
            client_factory=client_factory,
            table_transformer=table_transformer
        )

    # Management Plane Commands
    with self.command_group('appconfig', configstore_custom_util) as g:
        g.command('create', 'create_configstore')
        g.command('delete', 'delete_configstore', confirmation=True)
        g.command('update', 'update_configstore')
        g.command('list', 'list_configstore')
        g.command('list-deleted', 'list_deleted_configstore', table_transformer=deleted_configstore_output_format)
        g.command('recover', 'recover_deleted_configstore', confirmation=True)
        g.command('purge', 'purge_deleted_configstore', confirmation=True)
        g.show_command('show', 'show_configstore')
        g.show_command('show-deleted', 'show_deleted_configstore', table_transformer=deleted_configstore_output_format)

    with self.command_group('appconfig replica', configstore_replica_util) as g:
        g.command('list', 'list_replica')
        g.command('create', 'create_replica')
        g.command('delete', 'delete_replica')
        g.show_command('show', 'show_replica')

    with self.command_group('appconfig credential', configstore_credential_util) as g:
        g.command('list', 'list_credential')
        g.command('regenerate', 'regenerate_credential')

    with self.command_group('appconfig identity', configstore_identity_util) as g:
        g.command('assign', 'assign_managed_identity')
        g.command('remove', 'remove_managed_identity')
        g.show_command('show', 'show_managed_identity')

    with self.command_group('appconfig revision', configstore_keyvalue_util) as g:
        g.command('list', 'list_revision')

    # Data Plane Commands
    with self.command_group('appconfig kv', configstore_keyvalue_util) as g:
        g.command('set', 'set_key')
        g.command('delete', 'delete_key')
        g.show_command('show', 'show_key')
        g.command('list', 'list_key')
        g.command('lock', 'lock_key')
        g.command('unlock', 'unlock_key')
        g.command('restore', 'restore_key')
        g.command('import', 'import_config')
        g.command('export', 'export_config')
        g.command('set-keyvault', 'set_keyvault')
        g.command('set-snapshot-reference', 'set_snapshot_reference')

    # FeatureManagement Commands
    enhanced_feature_transfer_util = CliCommandType(
        operations_tmpl='azure.cli.command_modules.appconfig.enhanced_feature_import_export#{}'
    )
    with self.command_group('appconfig enhanced-feature-flag', enhanced_feature_transfer_util, is_preview=True) as g:
        g.command('import', 'import_feature_flags')
        g.command('export', 'export_feature_flags')

    with self.command_group('appconfig feature',
                            custom_command_type=get_custom_sdk('feature',
                                                               cf_configstore_operations,
                                                               featureflag_entry_format)) as g:
        g.custom_command('set', 'set_feature')
        g.custom_command('delete', 'delete_feature')
        g.custom_show_command('show', 'show_feature')
        g.custom_command('list', 'list_feature')
        g.custom_command('lock', 'lock_feature')
        g.custom_command('unlock', 'unlock_feature')
        g.custom_command('enable', 'enable_feature')
        g.custom_command('disable', 'disable_feature')

    with self.command_group('appconfig feature filter',
                            custom_command_type=get_custom_sdk('feature',
                                                               cf_configstore_operations,
                                                               featurefilter_entry_format)) as g:
        g.custom_command('add', 'add_filter')
        g.custom_command('update', 'update_filter')
        g.custom_command('delete', 'delete_filter')
        g.custom_show_command('show', 'show_filter')
        g.custom_command('list', 'list_filter')

    # Enhanced FeatureManagement Commands
    with self.command_group('appconfig enhanced-feature-flag',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('set', 'set_feature')
        g.custom_command('delete', 'delete_feature')
        g.custom_show_command('show', 'show_feature')
        g.custom_command('list', 'list_feature')
        g.custom_command('enable', 'enable_feature')
        g.custom_command('disable', 'disable_feature')

    with self.command_group('appconfig enhanced-feature-flag audience',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('set', 'set_audience')

    with self.command_group('appconfig enhanced-feature-flag audience users',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('add', 'add_audience_users')
        g.custom_command('remove', 'remove_audience_users')

    with self.command_group('appconfig enhanced-feature-flag audience groups',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('add', 'add_audience_groups')
        g.custom_command('remove', 'remove_audience_groups')

    with self.command_group('appconfig enhanced-feature-flag audience excluded-users',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('add', 'add_audience_excluded_users')
        g.custom_command('remove', 'remove_audience_excluded_users')

    with self.command_group('appconfig enhanced-feature-flag audience excluded-groups',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('add', 'add_audience_excluded_groups')
        g.custom_command('remove', 'remove_audience_excluded_groups')

    with self.command_group('appconfig enhanced-feature-flag schedule',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('set', 'set_schedule')

    with self.command_group('appconfig enhanced-feature-flag telemetry',
                            custom_command_type=configstore_enhanced_featureflag_util, is_preview=True) as g:
        g.custom_command('enable', 'enable_telemetry')
        g.custom_command('disable', 'disable_telemetry')

    # Snapshot Commands
    with self.command_group('appconfig snapshot', configstore_snapshot_util) as g:
        g.command('create', 'create_snapshot')
        g.show_command('show', 'show_snapshot')
        g.command('list', 'list_snapshots')
        g.command('archive', 'archive_snapshot')
        g.command('recover', 'recover_snapshot')

    # NSP Commands
    with self.command_group('appconfig network-security-perimeter-configuration', configstore_nsp_util, is_preview=True) as g:
        g.command('list', 'list_nsp_configurations')
        g.show_command('show', 'show_nsp_configuration')
        g.command('reconcile', 'reconcile_nsp_configuration')
