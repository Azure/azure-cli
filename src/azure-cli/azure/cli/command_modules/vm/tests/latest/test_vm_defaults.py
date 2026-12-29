# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

# pylint: disable=line-too-long, too-many-lines

import argparse
import unittest
from unittest import mock

from knack.prompting import NoTTYException
from knack.util import CLIError

from azure.core.exceptions import HttpResponseError
from azure.cli.core.azclierror import InvalidArgumentValueError
from azure.cli.core.profiles import ResourceType

from azure.cli.command_modules.vm.custom import create_vmss
from azure.cli.command_modules.vm._template_builder import StorageProfile
from azure.cli.command_modules.vm._validators import (_validate_vm_vmss_create_vnet,
                                                      _validate_vmss_create_subnet,
                                                      _validate_vm_create_storage_account,
                                                      _validate_vm_vmss_create_auth,
                                                      _validate_vm_create_storage_profile,
                                                      _validate_vmss_create_load_balancer_or_app_gateway)


def _get_test_cmd():
    from azure.cli.core.mock import DummyCli
    from azure.cli.core import AzCommandsLoader
    from azure.cli.core.commands import AzCliCommand
    cli_ctx = DummyCli()
    loader = AzCommandsLoader(cli_ctx, resource_type=ResourceType.MGMT_COMPUTE)
    cmd = AzCliCommand(loader, 'test', None)
    cmd.command_kwargs = {'resource_type': ResourceType.MGMT_COMPUTE}
    cmd.cli_ctx = cli_ctx
    return cmd


def _mock_resource_client(cli_ctx, client_type, **kwargs):
    client = mock.MagicMock()
    if client_type is ResourceType.MGMT_RESOURCE_RESOURCES:
        def _mock_get(rg):
            def _get_mock_rg(name, location):
                mock_rg = mock.MagicMock()
                mock_rg.location = location
                mock_rg.name = name
                return mock_rg
            all_mocks = [
                _get_mock_rg('rg1', 'westus'),
                _get_mock_rg('rg2', 'eastus')
            ]
            return next((x for x in all_mocks if x.name == rg), _get_mock_rg(rg, 'unknown'))
        client.resource_groups.get = _mock_get
    elif client_type is ResourceType.MGMT_STORAGE:
        def _mock_list_by_resource_group(rg):
            def _get_mock_sa(name, rg, location, tier):
                mock_sa = mock.MagicMock()
                mock_sa.name = name
                mock_sa.resource_group = rg
                mock_sa.location = location
                mock_sa.sku.tier = tier
                return mock_sa
            all_mocks = [
                _get_mock_sa('sa1', 'rg1', 'eastus', 'Standard'),
                _get_mock_sa('sa2', 'rg1', 'eastus', 'Premium'),
                _get_mock_sa('sa3', 'rg1', 'westus', 'Standard'),
                _get_mock_sa('sa4', 'rg1', 'westus', 'Premium')
            ]
            return list(x for x in all_mocks if x.resource_group == rg)
        client.storage_accounts.list_by_resource_group = _mock_list_by_resource_group
    return client

def _mock_network_client_with_existing_vnet(*_, **kwargs):
    def _mock_list(command_args):

        def _get_mock_vnet(name, rg, location):
            vnet = mock.MagicMock()
            vnet.name = name
            vnet.rg = command_args['resource_group']
            vnet.location = location
            subnet = mock.MagicMock()
            subnet.name = '{}subnet'.format(name)
            subnet.address_prefix = '10.0.0.0/24'
            vnet.subnets = [subnet]
            return vnet
        all_mocks = [
            _get_mock_vnet('vnet1', 'rg1', 'eastus'),
            _get_mock_vnet('vnet2', 'rg1', 'westus'),
            _get_mock_vnet('vnet3', 'rg2', 'westus'),
            _get_mock_vnet('vnet4', 'rg2', 'eastus')
        ]
        return [x for x in all_mocks if x.rg == command_args['resource_group']]
    vnet_list = _mock_list
    return vnet_list


def _mock_network_client_with_existing_vnet_location(*_, **kwargs):
    def _mock_list(command_args):

        def _get_mock_vnet(name, rg, location):
            vnet = {}
            vnet['name'] = name
            vnet['rg'] = command_args['resource_group']
            vnet['location'] = location
            subnet = {}
            subnet['name'] = '{}subnet'.format(name)
            subnet['addressPrefix'] = '10.0.0.0/24'
            vnet['subnets'] = [subnet]
            return vnet
        all_mocks = [
            _get_mock_vnet('vnet1', 'rg1', 'eastus'),
            _get_mock_vnet('vnet2', 'rg1', 'westus'),
            _get_mock_vnet('vnet3', 'rg2', 'westus'),
            _get_mock_vnet('vnet4', 'rg2', 'eastus')
        ]
        return [x for x in all_mocks if x['rg'] == command_args['resource_group']]
    vnet_list = _mock_list
    return vnet_list


def _mock_network_client_with_existing_subnet(*_, **kwargs):
    def _mock_list(command_args):
        def _get_mock_vnet(name, rg, location):
            vnet = {}
            vnet['name'] = name
            vnet['rg'] = rg
            vnet['location'] = location
            subnet = {}
            subnet['name'] = '{}subnet'.format(name)
            subnet['addressPrefix'] = '10.0.0.0/24'
            vnet['subnets'] = [subnet]
            return vnet
        all_mocks = [
            _get_mock_vnet('vnet1', 'rg1', 'eastus'),
            _get_mock_vnet('vnet2', 'rg1', 'westus'),
        ]
        return [x for x in all_mocks if x['rg'] == command_args['resource_group']]
    subnet_list = _mock_list
    return subnet_list


class TestVMCreateDefaultVnet(unittest.TestCase):

    def _set_ns(self, rg, location=None):
        self.ns.resource_group_name = rg
        self.ns.location = location

    def setUp(self):
        ns = argparse.Namespace()
        ns.resource_group_name = None
        ns.subnet = None
        ns.vnet_name = None
        ns.vnet_type = None
        ns.location = None
        self.ns = ns

    @mock.patch('azure.cli.command_modules.vm.aaz.latest.network.vnet.List', _mock_network_client_with_existing_vnet)
    def test_no_matching_vnet(self):
        self._set_ns('emptyrg', 'eastus')
        _validate_vm_vmss_create_vnet(_get_test_cmd(), self.ns)
        self.assertIsNone(self.ns.vnet_name)
        self.assertIsNone(self.ns.subnet)
        self.assertEqual(self.ns.vnet_type, 'new')

    @mock.patch('azure.cli.command_modules.vm.aaz.latest.network.vnet.List', _mock_network_client_with_existing_vnet_location)
    def test_matching_vnet_specified_location(self):
        self._set_ns('rg1', 'eastus')
        _validate_vm_vmss_create_vnet(_get_test_cmd(), self.ns)
        self.assertEqual(self.ns.vnet_name, 'vnet1')
        self.assertEqual(self.ns.subnet, 'vnet1subnet')
        self.assertEqual(self.ns.vnet_type, 'existing')


class TestVMSSCreateDefaultVnet(unittest.TestCase):

    @staticmethod
    def _set_ns(rg, location=None):
        ns = argparse.Namespace()
        ns.resource_group_name = rg
        ns.location = location
        ns.subnet = None
        ns.vnet_name = None
        ns.vnet_type = None
        ns.disable_overprovision = None
        return ns

    @mock.patch('azure.cli.command_modules.vm.aaz.latest.network.vnet.List', _mock_network_client_with_existing_vnet_location)
    def test_matching_vnet_subnet_size_matching(self):
        ns = TestVMSSCreateDefaultVnet._set_ns('rg1', 'eastus')
        ns.instance_count = 5
        _validate_vm_vmss_create_vnet(_get_test_cmd(), ns, for_scale_set=True)
        self.assertEqual(ns.vnet_name, 'vnet1')
        self.assertEqual(ns.subnet, 'vnet1subnet')
        self.assertEqual(ns.vnet_type, 'existing')

    @mock.patch('azure.cli.command_modules.vm.aaz.latest.network.vnet.List', _mock_network_client_with_existing_subnet)
    def test_matching_vnet_no_subnet_size_matching(self):
        ns = TestVMSSCreateDefaultVnet._set_ns('rg1', 'eastus')
        ns.instance_count = 1000
        _validate_vm_vmss_create_vnet(_get_test_cmd(), ns, for_scale_set=True)
        self.assertIsNone(ns.vnet_name)
        self.assertIsNone(ns.subnet)
        self.assertEqual(ns.vnet_type, 'new')

        ns = TestVMSSCreateDefaultVnet._set_ns('rg1', 'eastus')
        ns.instance_count = 255
        _validate_vm_vmss_create_vnet(_get_test_cmd(), ns, for_scale_set=True)
        self.assertEqual(ns.vnet_type, 'new')

    def test_new_subnet_size_for_big_vmss_with_over_provision(self):
        ns = TestVMSSCreateDefaultVnet._set_ns('rg1', 'eastus')
        ns.vnet_type = 'new'
        ns.vnet_address_prefix = '10.0.0.0/16'
        ns.subnet_address_prefix = None
        ns.app_gateway_type = 'new'
        ns.app_gateway_subnet_address_prefix = '10.0.1.0/22'
        ns.instance_count = 1000
        # with over-provision, we has subnet size bigger than the capacity
        _validate_vmss_create_subnet(ns)
        self.assertEqual('10.0.0.0/21', ns.subnet_address_prefix)

    def test_new_subnet_size_for_big_vmss_without_over_provision(self):
        ns = TestVMSSCreateDefaultVnet._set_ns('rg1', 'eastus')
        ns.vnet_type = 'new'
        ns.vnet_address_prefix = '10.0.0.0/16'
        ns.subnet_address_prefix = None
        ns.app_gateway_type = 'new'
        ns.app_gateway_subnet_address_prefix = '10.0.1.0/22'
        ns.instance_count = 1000
        ns.disable_overprovision = True

        # w/o over-provision, we set subnet size just based on the capacity
        _validate_vmss_create_subnet(ns)
        self.assertEqual('10.0.0.0/22', ns.subnet_address_prefix)

    def test_new_subnet_size_for_small_vmss(self):
        ns = TestVMSSCreateDefaultVnet._set_ns('rg1', 'eastus')
        ns.vnet_type = 'new'
        ns.vnet_address_prefix = '10.0.0.0/16'
        ns.subnet_address_prefix = None
        ns.app_gateway_type = None
        ns.app_gateway_subnet_address_prefix = None
        ns.instance_count = 2
        _validate_vmss_create_subnet(ns)
        self.assertEqual('10.0.0.0/24', ns.subnet_address_prefix)


class TestVMCreateDefaultStorageAccount(unittest.TestCase):
    def __init__(self, methodName):
        super().__init__(methodName)
        self.ns = None

    def _set_ns(self, rg, location=None, tier='Standard'):
        ns = argparse.Namespace()
        ns.resource_group_name = rg
        ns.location = location
        ns.storage_sku = [tier]
        ns.storage_account = None
        ns.storage_account_type = None
        self.ns = ns

    @mock.patch('azure.cli.core.commands.client_factory.get_mgmt_service_client', _mock_resource_client)
    def test_no_matching_storage_account(self):
        self._set_ns('emptyrg', 'eastus')
        _validate_vm_create_storage_account(_get_test_cmd(), self.ns)
        self.assertIsNone(self.ns.storage_account)
        self.assertEqual(self.ns.storage_account_type, 'new')

    @mock.patch('azure.cli.core.commands.client_factory.get_mgmt_service_client', _mock_resource_client)
    def test_matching_storage_account_specified_location(self):
        self._set_ns('rg1', 'eastus')
        _validate_vm_create_storage_account(_get_test_cmd(), self.ns)
        self.assertEqual(self.ns.storage_account, 'sa1')
        self.assertEqual(self.ns.storage_account_type, 'existing')

        self._set_ns('rg1', 'eastus', 'Premium')
        _validate_vm_create_storage_account(_get_test_cmd(), self.ns)
        self.assertEqual(self.ns.storage_account, 'sa2')
        self.assertEqual(self.ns.storage_account_type, 'existing')


class TestVMVMSSDefaultImage(unittest.TestCase):

    @staticmethod
    def _set_ns(**kwargs):
        ns = argparse.Namespace(
            image=None, os_type=None, use_unmanaged_disk=False,
            attach_os_disk=None, storage_account=None, storage_container_name=None, os_disk_name=None,
            plan_name=None, plan_product=None, plan_publisher=None,
            enable_secure_boot=None, enable_vtpm=None, security_type=None,
            storage_sku=None, ultra_ssd_enabled=None,
            data_disk_sizes_gb=None, os_caching=None, data_caching=None,
            size='Standard_D2s_v3')
        vars(ns).update(kwargs)
        return ns

    @mock.patch('azure.cli.command_modules.vm._validators._show_vm_image',
                return_value={'osDiskImage': {'operatingSystem': 'Windows'}})
    def test_vm_vmss_default_image(self, _):
        for for_scale_set in (False, True):
            with self.subTest(for_scale_set=for_scale_set):
                ns = self._set_ns()
                _validate_vm_create_storage_profile(_get_test_cmd(), ns, for_scale_set=for_scale_set)

                self.assertEqual(ns.image,
                                 'MicrosoftWindowsServer:WindowsServer:2025-datacenter-azure-edition:latest')
                self.assertEqual((ns.os_publisher, ns.os_offer, ns.os_sku, ns.os_version),
                                 ('MicrosoftWindowsServer', 'WindowsServer', '2025-datacenter-azure-edition', 'latest'))
                self.assertEqual(ns.os_type, 'windows')
                self.assertEqual(ns.security_type, 'TrustedLaunch')
                self.assertIs(ns.enable_secure_boot, True)
                self.assertIs(ns.enable_vtpm, True)

    @mock.patch('azure.cli.command_modules.vm._validators._show_vm_image',
                return_value={'osDiskImage': {'operatingSystem': 'Windows'}})
    def test_vm_vmss_default_image_preserves_security_overrides(self, _):
        for for_scale_set in (False, True):
            for overrides, expected in (
                    ({'enable_secure_boot': False}, ('TrustedLaunch', False, True)),
                    ({'enable_vtpm': False}, ('TrustedLaunch', True, False)),
                    ({'security_type': 'Standard', 'enable_secure_boot': False, 'enable_vtpm': False},
                     ('Standard', False, False))):
                with self.subTest(for_scale_set=for_scale_set, overrides=overrides):
                    ns = self._set_ns(**overrides)
                    _validate_vm_create_storage_profile(_get_test_cmd(), ns, for_scale_set=for_scale_set)

                    self.assertEqual((ns.security_type, ns.enable_secure_boot, ns.enable_vtpm), expected)

    @mock.patch('azure.cli.command_modules.vm._validators._show_vm_image',
                return_value={'osDiskImage': {'operatingSystem': 'Windows'}})
    def test_vm_vmss_explicit_image_is_preserved(self, _):
        image = 'MicrosoftWindowsServer:WindowsServer:2022-datacenter-azure-edition:latest'
        for for_scale_set in (False, True):
            with self.subTest(for_scale_set=for_scale_set):
                ns = self._set_ns(image=image)
                _validate_vm_create_storage_profile(_get_test_cmd(), ns, for_scale_set=for_scale_set)

                self.assertEqual(ns.image, image)
                self.assertEqual(ns.os_sku, '2022-datacenter-azure-edition')
                self.assertIsNone(ns.security_type)
                self.assertIsNone(ns.enable_secure_boot)
                self.assertIsNone(ns.enable_vtpm)


class TestVMDefaultAuthType(unittest.TestCase):

    @staticmethod
    def _get_test_ssh_key():
        return 'ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAACAQCbIg1guRHbI0lV11wWDt1r2cUdcNd27CJsg+SfgC7miZeubtwUhbsPdhMQsfDyhOWHq1+ZL0M+nJZV63d/1dhmhtgyOqejUwrPlzKhydsbrsdUor+JmNJDdW01v7BXHyuymT8G4s09jCasNOwiufbP/qp72ruu0bIA1nySsvlf9pCQAuFkAnVnf/rFhUlOkhtRpwcq8SUNY2zRHR/EKb/4NWY1JzR4sa3q2fWIJdrrX0DvLoa5g9bIEd4Df79ba7v+yiUBOS0zT2ll+z4g9izHK3EO5d8hL4jYxcjKs+wcslSYRWrascfscLgMlMGh0CdKeNTDjHpGPncaf3Z+FwwwjWeuiNBxv7bJo13/8B/098KlVDl4GZqsoBCEjPyJfV6hO0y/LkRGkk7oHWKgeWAfKtfLItRp00eZ4fcJNK9kCaSMmEugoZWcI7NGbZXzqFWqbpRI7NcDP9+WIQ+i9U5vqWsqd/zng4kbuAJ6UuKqIzB0upYrLShfQE3SAck8oaLhJqqq56VfDuASNpJKidV+zq27HfSBmbXnkR/5AK337dc3MXKJypoK/QPMLKUAP5XLPbs+NddJQV7EZXd29DLgp+fRIg3edpKdO7ZErWhv7d+3Kws+e1Y+ypmR2WIVSwVyBEUfgv2C8Ts9gnTF4pNcEY/S2aBicz5Ew2+jdyGNQQ== test@example.com\n'

    @staticmethod
    def _set_ns():
        ns = argparse.Namespace()
        ns.storage_profile = None
        ns.ssh_key_value = None
        ns.ssh_dest_key_path = None
        ns.admin_password = None
        ns.generate_ssh_keys = None
        return ns

    @staticmethod
    def _new_linux_ns(authentication_type=None):
        ns = TestVMDefaultAuthType._set_ns()
        ns.os_type = "LINux"
        if authentication_type in ("password", "all"):
            ns.admin_username = 'user12345'
            ns.admin_password = 'verySecret!!!'
        if authentication_type in ("ssh", "all"):
            ns.ssh_key_value = [TestVMDefaultAuthType._get_test_ssh_key()]
        ns.authentication_type = authentication_type
        return ns

    @mock.patch('azure.cli.command_modules.vm._validators.validate_ssh_key', side_effect=AssertionError)
    @mock.patch('azure.cli.command_modules.vm._validators._prompt_for_password', side_effect=AssertionError)
    def test_specialized_gallery_image_without_credentials(self, prompt_password, validate_key):
        for storage_profile in (StorageProfile.ManagedCustomImage, StorageProfile.SharedGalleryImage,
                                StorageProfile.CommunityGalleryImage):
            for os_type in ('Windows', 'Linux'):
                with self.subTest(storage_profile=storage_profile, os_type=os_type):
                    ns = self._set_ns()
                    ns.storage_profile = storage_profile
                    ns.specialized = True
                    ns.os_type = os_type
                    ns.admin_username = None
                    ns.authentication_type = None
                    _validate_vm_vmss_create_auth(ns)
                    self.assertIsNone(ns.admin_username)
                    self.assertIsNone(ns.authentication_type)
        prompt_password.assert_not_called()
        validate_key.assert_not_called()

    @mock.patch('knack.prompting.prompt_pass', side_effect=NoTTYException)
    def test_generalized_gallery_image_requires_credentials(self, _):
        for specialized in (None, False):
            with self.subTest(specialized=specialized):
                ns = self._set_ns()
                ns.storage_profile = StorageProfile.ManagedCustomImage
                ns.specialized = specialized
                ns.os_type = 'Windows'
                ns.admin_username = 'user12345'
                ns.authentication_type = None
                with self.assertRaisesRegex(CLIError, 'Please specify password in non-interactive mode'):
                    _validate_vm_vmss_create_auth(ns)

    def test_default_windows(self):
        ns = TestVMDefaultAuthType._set_ns()
        ns.os_type = "WindowS"
        ns.authentication_type = None
        ns.admin_username = 'user12345'
        ns.admin_password = 'verySecret123'
        _validate_vm_vmss_create_auth(ns)
        self.assertEqual(ns.authentication_type, 'password')

    def test_windows_password_and_ssh_fails(self):
        ns = TestVMDefaultAuthType._set_ns()
        ns.os_type = "WindowS"
        ns.authentication_type = None
        ns.admin_username = 'user12345'
        ns.admin_password = 'verySecret123'
        ns.ssh_key_value = [self._get_test_ssh_key()]

        # test fails if authentication_type implicit
        with self.assertRaises(CLIError) as context:
            _validate_vm_vmss_create_auth(ns)
            self.assertTrue("SSH not supported for Windows VMs. Use password authentication." in str(context.exception))

        # test fails if authentication type explicit
        ns.authentication_type = 'all'
        with self.assertRaises(CLIError) as context:
            _validate_vm_vmss_create_auth(ns)
            self.assertTrue("SSH not supported for Windows VMs. Use password authentication." in str(context.exception))

    def test_default_linux(self):
        ns = TestVMDefaultAuthType._set_ns()
        ns.os_type = "LINux"
        ns.authentication_type = None
        test_user = 'user12345'
        ns.admin_username = test_user
        ns.admin_password = None
        ns.ssh_key_value = [self._get_test_ssh_key()]
        _validate_vm_vmss_create_auth(ns)
        self.assertEqual(ns.authentication_type, 'ssh')
        self.assertEqual(ns.ssh_dest_key_path, '/home/{}/.ssh/authorized_keys'.format(test_user))

    @mock.patch('azure.cli.command_modules.vm._validators.validate_ssh_key')
    def test_linux_mixed_case_admin_username(self, mock_validate_ssh_key):
        for authentication_type in (None, 'ssh', 'password', 'all'):
            with self.subTest(authentication_type=authentication_type):
                ns = self._new_linux_ns(authentication_type)
                ns.admin_username = 'AzureUser'
                mock_validate_ssh_key.reset_mock()

                _validate_vm_vmss_create_auth(ns)

                self.assertEqual(ns.admin_username, 'AzureUser')
                self.assertEqual(ns.authentication_type, authentication_type or 'ssh')
                if ns.authentication_type == 'password':
                    mock_validate_ssh_key.assert_not_called()
                else:
                    mock_validate_ssh_key.assert_called_once_with(ns, None)
                    self.assertEqual(ns.ssh_dest_key_path, '/home/AzureUser/.ssh/authorized_keys')

    def test_linux_with_password(self):
        ns = TestVMDefaultAuthType._set_ns()
        ns.os_type = "LINux"
        ns.authentication_type = 'password'
        ns.admin_username = 'user12345'
        ns.admin_password = 'verySecret!!!'
        _validate_vm_vmss_create_auth(ns)
        # still has 'password'
        self.assertEqual(ns.authentication_type, 'password')

        # throw when conflict with ssh key value
        ns.ssh_key_value = ['junk but does not matter']
        with self.assertRaises(CLIError) as context:
            _validate_vm_vmss_create_auth(ns)
            self.assertTrue("SSH key cannot be used with password authentication type." in str(context.exception))

    def test_linux_with_password_and_ssh_explicit(self):
        ns = TestVMDefaultAuthType._new_linux_ns(authentication_type="all")
        _validate_vm_vmss_create_auth(ns)
        self.assertEqual(ns.authentication_type, 'all')
        self.assertEqual(ns.ssh_dest_key_path, '/home/{}/.ssh/authorized_keys'.format(ns.admin_username))

    def test_linux_with_password_and_ssh_implicit(self):
        ns = TestVMDefaultAuthType._new_linux_ns(authentication_type="all")
        ns.authentication_type = None
        _validate_vm_vmss_create_auth(ns)
        self.assertEqual(ns.authentication_type, 'all')
        self.assertEqual(ns.ssh_dest_key_path, '/home/{}/.ssh/authorized_keys'.format(ns.admin_username))

class TestVMSSDefaults(unittest.TestCase):
    @classmethod
    def _set_up_ns(cls, ns):
        ns.zones, ns.platform_fault_domain_count = None, None

    @mock.patch('azure.cli.command_modules.vm.custom.get_subscription_id',
                return_value='00000000-0000-0000-0000-000000000000')
    @mock.patch('azure.cli.command_modules.vm.custom.get_mgmt_service_client')
    @mock.patch('azure.cli.command_modules.vm._validators._prompt_for_password', side_effect=AssertionError)
    @mock.patch('azure.cli.command_modules.vm._validators.validate_ssh_key', side_effect=AssertionError)
    def test_vmss_specialized_linux_patch_mode_template(self, validate_key, prompt_password, client, _):
        cmd = _get_test_cmd()
        cmd.supported_api_version = mock.Mock(return_value=False)
        cmd.get_models = mock.Mock(return_value=argparse.Namespace)
        deployments = client.return_value.deployments
        deployments.validate.side_effect = lambda rg, name, deployment: deployment.properties.template
        key = TestVMDefaultAuthType._get_test_ssh_key()

        for patch_mode in ('ImageDefault', 'AutomaticByPlatform'):
            for ssh_key_value in ([key], None):
                with self.subTest(patch_mode=patch_mode, explicit_key=ssh_key_value is not None):
                    ns = TestVMDefaultAuthType._set_ns()
                    ns.storage_profile = StorageProfile.ManagedCustomImage
                    ns.specialized = True
                    ns.os_type = 'Linux'
                    ns.admin_username = None
                    ns.authentication_type = None
                    ns.ssh_key_value = ssh_key_value
                    # Model an existing default public key without reading the user's SSH files.
                    with mock.patch('azure.cli.command_modules.vm._validators.os.path.exists', return_value=True), \
                            mock.patch('builtins.open', mock.mock_open(read_data=key)):
                        _validate_vm_vmss_create_auth(ns, cmd)
                    self.assertIsNone(ns.admin_username)
                    self.assertIsNone(ns.authentication_type)
                    self.assertIsNone(ns.ssh_dest_key_path)

                    template = create_vmss(
                        cmd, 'vmss', 'rg', location='eastus2', vm_sku='Standard_D2s_v3',
                        image='/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/'
                              'providers/Microsoft.Compute/galleries/gallery/images/image/versions/1.0.0',
                        orchestration_mode='Uniform', specialized=ns.specialized,
                        storage_profile=ns.storage_profile, disk_info={'os': {'storageAccountType': 'Standard_LRS'}},
                        os_type=ns.os_type, admin_username=ns.admin_username, admin_password=ns.admin_password,
                        authentication_type=ns.authentication_type, ssh_key_value=ns.ssh_key_value,
                        ssh_dest_key_path=ns.ssh_dest_key_path, patch_mode=patch_mode, validate=True)
                    vmss = next(resource for resource in template['resources']
                                if resource['type'] == 'Microsoft.Compute/virtualMachineScaleSets')
                    self.assertNotIn('osProfile', vmss['properties']['virtualMachineProfile'])
        prompt_password.assert_not_called()
        validate_key.assert_not_called()

    @mock.patch('azure.cli.command_modules.vm.aaz.latest.sig.image_version.Show')
    @mock.patch('azure.cli.command_modules.vm.aaz.latest.sig.image_definition.Show')
    def test_vmss_create_gallery_image_os_type_validation(self, definition_show, version_show):
        definition = definition_show.return_value
        version_show.return_value.return_value = {}
        namespace = argparse.Namespace(
            image='/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/'
                  'providers/Microsoft.Compute/galleries/gallery/images/image/versions/1.0.0',
            os_disk_name=None,
            storage_container_name=None,
            use_unmanaged_disk=False,
            storage_sku=None,
            ultra_ssd_enabled=None,
            vm_sku='Standard_D2s_v3',
            data_disk_sizes_gb=None,
            os_caching=None,
            data_caching=None,
        )
        cmd = _get_test_cmd()

        for os_type, mismatched in [('Linux', 'windows'), ('Windows', 'linux')]:
            with self.subTest(os_type=os_type):
                definition.return_value = {'osType': os_type}
                namespace.os_type = os_type.swapcase()
                _validate_vm_create_storage_profile(cmd, namespace, for_scale_set=True)
                self.assertEqual(namespace.os_type, os_type)

                namespace.os_type = mismatched
                with self.assertRaises(InvalidArgumentValueError):
                    _validate_vm_create_storage_profile(cmd, namespace, for_scale_set=True)

        for status_code in (404, 500):
            with self.subTest(status_code=status_code):
                error = HttpResponseError(message='Definition lookup failed')
                error.status_code = status_code
                definition.side_effect = error
                namespace.os_type = 'linux'
                with self.assertRaises(HttpResponseError) as raised:
                    _validate_vm_create_storage_profile(cmd, namespace, for_scale_set=True)
                self.assertIs(raised.exception, error)

    def test_vmss_default_std_lb(self):
        cmd = mock.MagicMock()
        lb_sku_mock = mock.MagicMock()
        lb_sku_mock.standard.value = 'Standard'
        lb_sku_mock.basic.value = 'Basic'
        cmd.get_models.return_value = lb_sku_mock

        # default to standard when single-placement-group is off
        ns = argparse.Namespace()
        ns.load_balancer, ns.application_gateway = None, None
        ns.app_gateway_subnet_address_prefix, ns.application_gateway = None, None
        ns.app_gateway_sku, ns.app_gateway_capacity = None, None
        ns.load_balancer_sku = None
        ns.single_placement_group = False
        _validate_vmss_create_load_balancer_or_app_gateway(cmd, ns)
        self.assertEqual(ns.load_balancer_sku, 'Standard')

        # error on conflicts
        ns = argparse.Namespace()
        ns.load_balancer, ns.application_gateway = None, None
        ns.app_gateway_subnet_address_prefix, ns.application_gateway = None, None
        ns.app_gateway_sku, ns.app_gateway_capacity = None, None
        ns.load_balancer_sku = 'Basic'
        ns.single_placement_group = False
        ns.zones = '1'
        self.assertRaises(CLIError, _validate_vmss_create_load_balancer_or_app_gateway, cmd, ns)


if __name__ == '__main__':
    unittest.main()
