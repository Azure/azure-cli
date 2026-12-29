# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from argparse import Namespace
from unittest import mock

from knack.util import CLIError

from azure.cli.command_modules.vm import _validators, _vm_utils
from azure.cli.command_modules.vm._constants import UPGRADE_SECURITY_HINT
from azure.cli.command_modules.vm._vm_utils import MSI_LOCAL_ID


def mock_echo_args(command_name, parameters):
    from azure.cli.core.mock import DummyCli
    try:
        # TODO: continue work on this...
        argv = ' '.join((command_name, parameters)).split()
        cli = DummyCli()
        cli.invoke(argv)
        command_table = cli.invocation.commands_loader.command_table
        prefunc = command_table[command_name].handler
        command_table[command_name].handler = lambda args: args
        cli.invoke(argv)
        parsed_namespace = None  # continue this too...
        return parsed_namespace
    finally:
        command_table[command_name].handler = prefunc


class TestVMValidators(unittest.TestCase):

    def _mock_get_subscription_id(_):
        return '00000000-0000-0000-0000-000000000000'

    @mock.patch('azure.cli.core.commands.client_factory.get_subscription_id', _mock_get_subscription_id)
    def test_vm_nics(self):

        from argparse import Namespace
        from azure.cli.command_modules.vm._validators import _validate_vm_create_nics

        def _get_test_cmd():
            from azure.cli.core.mock import DummyCli
            from azure.cli.core import AzCommandsLoader
            from azure.cli.core.commands import AzCliCommand
            from azure.cli.core.profiles import ResourceType
            cli_ctx = DummyCli()
            loader = AzCommandsLoader(cli_ctx, resource_type=ResourceType.MGMT_COMPUTE)
            cmd = AzCliCommand(loader, 'test', None)
            cmd.command_kwargs = {'resource_type': ResourceType.MGMT_COMPUTE}
            cmd.cli_ctx = cli_ctx
            return cmd

        for i in range(0, 100):
            ns = Namespace()
            ns.resource_group_name = 'rg'
            ns.nics = ['nic1', 'nic2']
            _validate_vm_create_nics(_get_test_cmd(), ns)

            nic1_expected = {
                "id": "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/networkInterfaces/nic1",
                "properties": {
                    "primary": True
                }
            }

            nic2_expected = {
                "id": "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers/Microsoft.Network/networkInterfaces/nic2",
                "properties": {
                    "primary": False
                }
            }
            self.assertEqual(ns.nics[0], nic1_expected)
            self.assertEqual(ns.nics[1], nic2_expected)


class TestVMZonePlacementPolicy(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from azure.cli.core.mock import DummyCli

        cli = DummyCli()
        invoker = cli.invocation_cls(
            cli_ctx=cli, commands_loader_cls=cli.commands_loader_cls,
            parser_cls=cli.parser_cls, help_cls=cli.help_cls)
        cli.invocation = invoker
        invoker.data['command_string'] = 'vm create'
        loader = invoker.commands_loader
        loader.load_command_table(['vm', 'create'])
        loader.load_arguments('vm create')
        loader.command_table = {'vm create': loader.command_table['vm create']}
        invoker.parser.load_command_table(loader)
        cls.parser = invoker.parser

    def test_vm_create_zone_placement_policy(self):
        for value, expected in (('Auto', 'Auto'), ('auto', 'Auto'), ('Any', 'Any'), ('any', 'Any')):
            with self.subTest(value=value):
                namespace = self.parser.parse_args([
                    'vm', 'create', '-g', 'rg', '-n', 'vm',
                    '--zone-placement-policy', value, '--include-zones', '1', '3',
                ])
                self.assertEqual(namespace.func.name, 'vm create')
                self.assertEqual(namespace.zone_placement_policy, expected)
                self.assertEqual(namespace.include_zones, ['1', '3'])

    def test_vm_create_invalid_zone_placement_policy(self):
        with self.assertRaises(SystemExit) as error:
            self.parser.parse_args([
                'vm', 'create', '-g', 'rg', '-n', 'vm', '--zone-placement-policy', 'invalid',
            ])
        self.assertEqual(error.exception.code, 2)


class TestVMTrustedLaunchWarnings(unittest.TestCase):

    @staticmethod
    def _marketplace_namespace(metadata):
        return Namespace(
            image='publisher:offer:sku:version',
            os_publisher='publisher', os_offer='offer', os_sku='sku', os_version='version',
            plan_name=None, plan_product=None, plan_publisher=None,
            security_type='ConfidentialVM',
            os_disk_security_encryption_type='DiskWithVMGuestState',
            enable_secure_boot=None, enable_vtpm=None,
            _vm_image_info_cache=metadata,
        )

    def test_vm_create_confidential_image_no_trusted_launch_warning(self):
        resource_prefix = (
            '/subscriptions/00000000-0000-0000-0000-000000000000'
            '/resourceGroups/rg/providers/Microsoft.Compute'
        )
        images = [
            resource_prefix + '/images/image',
            resource_prefix + '/galleries/gallery/images/image/versions/1.0.0',
            '/SharedGalleries/gallery/Images/image/Versions/1.0.0',
            '/CommunityGalleries/gallery/Images/image/Versions/1.0.0',
        ]
        for image in images:
            for security_type in ('ConfidentialVM', 'cOnFiDeNtIaLvM'):
                with self.subTest(image=image, security_type=security_type):
                    namespace = Namespace(
                        image=image, security_type=security_type,
                        os_disk_security_encryption_type='DiskWithVMGuestState',
                        enable_secure_boot=False, enable_vtpm=False,
                    )
                    before = vars(namespace).copy()
                    with mock.patch.object(_vm_utils.logger, 'warning') as warning:
                        _validators._validate_generation_version_and_trusted_launch(mock.Mock(), namespace)

                    self.assertEqual(vars(namespace), before)
                    self.assertNotIn(mock.call(UPGRADE_SECURITY_HINT), warning.call_args_list)

    def test_vm_image_trusted_launch_warning_other_security_types(self):
        for security_type, expected_warning in (
                ('Standard', True), ('TrustedLaunch', False), ('tRuStEdLaUnCh', False), (None, False)):
            with self.subTest(security_type=security_type):
                namespace = Namespace(security_type=security_type)
                with mock.patch.object(_vm_utils.logger, 'warning') as warning:
                    _vm_utils.validate_image_trusted_launch(namespace)

                self.assertEqual(mock.call(UPGRADE_SECURITY_HINT) in warning.call_args_list, expected_warning)
                self.assertEqual(namespace.security_type, security_type)

    def test_vm_create_confidential_marketplace_no_trusted_launch_warning(self):
        metadata_cases = [
            {'hyperVGeneration': 'V1', 'features': []},
            {'hyperVGeneration': 'V2', 'features': [
                {'name': 'SecurityType', 'value': 'ConfidentialVmSupported'}]},
            {'hyperVGeneration': 'V2', 'features': [
                {'name': 'SecurityType', 'value': 'TrustedLaunchAndConfidentialVmSupported'}]},
            {'hyperVGeneration': 'V2'},
            {},
        ]
        for metadata in metadata_cases:
            for security_type in ('ConfidentialVM', 'cOnFiDeNtIaLvM'):
                with self.subTest(metadata=metadata, security_type=security_type):
                    namespace = self._marketplace_namespace(metadata)
                    namespace.security_type = security_type
                    namespace.enable_secure_boot = False
                    namespace.enable_vtpm = False
                    before = vars(namespace).copy()
                    with mock.patch.object(_validators.logger, 'warning') as warning:
                        _validators._validate_generation_version_and_trusted_launch(mock.Mock(), namespace)

                    self.assertEqual(vars(namespace), before)
                    self.assertNotIn(mock.call(UPGRADE_SECURITY_HINT), warning.call_args_list)

    def test_vm_create_confidential_image_deprecation_warning(self):
        namespace = self._marketplace_namespace({
            'hyperVGeneration': 'V2',
            'features': [{'name': 'SecurityType', 'value': 'TrustedLaunchAndConfidentialVmSupported'}],
            'imageDeprecationStatus': {
                'imageState': 'ScheduledForDeprecation',
                'scheduledDeprecationTime': '2030-01-01T00:00:00+00:00',
            },
        })
        before = vars(namespace).copy()
        with mock.patch.object(_validators.logger, 'warning') as warning:
            _validators._validate_generation_version_and_trusted_launch(mock.Mock(), namespace)

        self.assertEqual(vars(namespace), before)
        self.assertTrue(any('scheduled for deprecation' in call.args[0] for call in warning.call_args_list))
        self.assertNotIn(mock.call(UPGRADE_SECURITY_HINT), warning.call_args_list)

    def test_vm_marketplace_trusted_launch_defaults(self):
        for capability in ('TrustedLaunchSupported', 'TrustedLaunchAndConfidentialVmSupported'):
            for security_type, secure_boot, vtpm, expected in (
                    (None, None, None, ('TrustedLaunch', True, True)),
                    ('TrustedLaunch', False, None, ('TrustedLaunch', False, True)),
                    ('TrustedLaunch', None, False, ('TrustedLaunch', True, False)),
                    ('Standard', None, None, ('Standard', None, None))):
                with self.subTest(capability=capability, security_type=security_type,
                                  secure_boot=secure_boot, vtpm=vtpm):
                    namespace = self._marketplace_namespace({
                        'hyperVGeneration': 'V2',
                        'features': [
                            {'name': 'IsAcceleratedNetworkSupported', 'value': 'True'},
                            {'name': 'SecurityType', 'value': capability},
                        ],
                    })
                    namespace.security_type = security_type
                    namespace.enable_secure_boot = secure_boot
                    namespace.enable_vtpm = vtpm
                    with mock.patch.object(_validators.logger, 'warning') as warning:
                        _validators._validate_generation_version_and_trusted_launch(mock.Mock(), namespace)

                    self.assertEqual((namespace.security_type, namespace.enable_secure_boot, namespace.enable_vtpm),
                                     expected)
                    self.assertNotIn(mock.call(UPGRADE_SECURITY_HINT), warning.call_args_list)

    def test_vm_marketplace_integrity_monitoring_identity(self):
        for enable_secure_boot, expected_identity in ((None, [MSI_LOCAL_ID]), (False, None)):
            with self.subTest(enable_secure_boot=enable_secure_boot):
                namespace = self._marketplace_namespace({
                    'hyperVGeneration': 'V2',
                    'features': [{'name': 'SecurityType', 'value': 'TrustedLaunchSupported'}],
                })
                namespace.security_type = None
                namespace.enable_secure_boot = enable_secure_boot
                namespace.enable_integrity_monitoring = True
                namespace.assign_identity = namespace.identity_scope = namespace.identity_role = None

                _validators._validate_vm_vmss_create_security(mock.Mock(), namespace)

                self.assertEqual(namespace.security_type, 'TrustedLaunch')
                self.assertEqual(namespace.assign_identity, expected_identity)

    def test_vm_marketplace_trusted_launch_no_defaults(self):
        for generation, capability, expected_warning in (
                ('V1', 'TrustedLaunchSupported', True),
                ('V2', 'ConfidentialVmSupported', True),
                ('V2', None, True),
                (None, 'TrustedLaunchSupported', False)):
            with self.subTest(generation=generation, capability=capability):
                namespace = self._marketplace_namespace({
                    'hyperVGeneration': generation,
                    'features': [{'name': 'SecurityType', 'value': capability}] if capability else [],
                })
                namespace.security_type = None
                before = vars(namespace).copy()
                with mock.patch.object(_validators.logger, 'warning') as warning:
                    _validators._validate_generation_version_and_trusted_launch(mock.Mock(), namespace)

                self.assertEqual(vars(namespace), before)
                self.assertEqual(mock.call(UPGRADE_SECURITY_HINT) in warning.call_args_list, expected_warning)

    def test_vm_create_confidential_image_lookup_error(self):
        namespace = self._marketplace_namespace({})
        with mock.patch.object(_validators, '_show_vm_image', side_effect=CLIError('image unavailable')):
            with self.assertRaisesRegex(CLIError, 'image unavailable'):
                _validators._validate_generation_version_and_trusted_launch(mock.Mock(), namespace)


# class TestArgumentParser(unittest.TestCase):
#    @classmethod
#    def setUpClass(cls):
#        pass

#    def test_parse_vm_show(self):

#        # If we use an ID as the positional parameter, we should
#        # extract the resource group and name from it...
#        args = mock_echo_args('vm show',
#                              '--id /subscriptions/00000000-0000-0000-0000-0123456789abc/resourceGroups/thisisaresourcegroup/providers/Microsoft.Compute/virtualMachines/thisisavmname')  # pylint: disable=line-too-long
#        self.assertDictEqual({
#            'resource_group_name': 'thisisaresourcegroup',
#            'vm_name': 'thisisavmname',
#            'show_details': False
#        }, args.result)

#        # Invalid resource ID should trigger the missing resource group
#        # parameter failure
#        with self.assertRaises(SystemExit):
#            mock_echo_args('vm show', '--id /broken')

#        # Got to provide a resource group if you are using a simple name and
#        # not an ID as a parameter
#        with self.assertRaises(SystemExit):
#            mock_echo_args('vm show', '--id missing-resource-group')

#    def test_parse_vm_list(self):
#        # Resource group name is optional for vm list, so
#        # we should see a successfully parsed namespace
#        args = mock_echo_args('vm list', '')
#        self.assertDictEqual({
#            'resource_group_name': None,
#            'show_details': False
#        }, args.result)

#        # if resource group name is specified, however,
#        # it should get passed through...
#        args = mock_echo_args('vm list', '-g hullo')
#        self.assertDictEqual({
#            'resource_group_name': 'hullo',
#            'show_details': False
#        }, args.result)

#    consistent_arguments = {
#        'resource_group_name': ('--resource-group', '-g'),
#        'virtual_machine_name': ('--vm-name',),
#    }

#    def test_command_consistency(self):
#        argv = ['vm']
#        AZ_CLI.initialize(Configuration())
#        command_table = AZ_CLI.configuration.get_command_table(argv)
#        vm_commands = ((vm_command, metadata) for vm_command, metadata
#                       in command_table.items() if vm_command.startswith('vm'))

#        for command_name, command_metadata in vm_commands:
#            for argument_name, expected_options_list in self.consistent_arguments.items():
#                try:
#                    actual_options_list = command_metadata.arguments[argument_name].options_list
#                    self.assertEqual(actual_options_list, expected_options_list,
#                                     'Argument {} of command {} has inconsistent flags'.format(
#                                         argument_name,
#                                         command_name
#                                     ))
#                except KeyError:
#                    pass


if __name__ == '__main__':
    unittest.main()
