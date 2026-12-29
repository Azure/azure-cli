# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from unittest import mock
from types import SimpleNamespace

from azure.cli.core.azclierror import ArgumentUsageError, MutuallyExclusiveArgumentError, ValidationError

from azure.cli.command_modules.appservice._constants import ISOLATED_V4_SKUS
from azure.cli.command_modules.appservice._validators import (
    _normalize_http_headers,
    _normalize_ip_address_list,
    _validate_asp_sku,
    _validate_ip_address_existence,
    _validate_service_tag_existence,
    validate_add_vnet,
    validate_asp_create,
)
from azure.cli.command_modules.appservice.utils import get_sku_tier


class ValidateAppServicePlanCreateTest(unittest.TestCase):
    @staticmethod
    def _make_namespace(is_linux=None, hyper_v=False, is_managed_instance=False):
        return SimpleNamespace(
            tags=None,
            is_linux=is_linux,
            hyper_v=hyper_v,
            is_managed_instance=is_managed_instance,
            sku='P1V4',
            app_service_environment=None,
            zone_redundant=False,
        )

    def test_managed_instance_defaults_to_windows(self):
        namespace = self._make_namespace(is_managed_instance=True)

        validate_asp_create(namespace)

        self.assertFalse(namespace.is_linux)

    def test_managed_instance_rejects_linux(self):
        namespace = self._make_namespace(is_linux=True, is_managed_instance=True)

        with self.assertRaisesRegex(MutuallyExclusiveArgumentError,
                                    '--is-managed-instance creates a Windows plan'):
            validate_asp_create(namespace)

    def test_managed_instance_rejects_hyper_v(self):
        namespace = self._make_namespace(hyper_v=True, is_managed_instance=True)

        with self.assertRaisesRegex(MutuallyExclusiveArgumentError,
                                    '--hyper-v and --is-managed-instance cannot be used together'):
            validate_asp_create(namespace)


class ValidateAddVnetTest(unittest.TestCase):
    VNET_ID = '/subscriptions/vnet-sub/resourceGroups/vnet-rg/providers/Microsoft.Network/virtualNetworks/vnet1'
    SUBNET_ID = VNET_ID + '/subnets/subnet1'

    def _validate(self, subnet, vnet=None, vnet_location='westus2'):
        cmd = mock.MagicMock()
        cmd.cli_ctx.data = {'subscription_id': 'app-sub'}
        namespace = SimpleNamespace(resource_group_name='app-rg', name='app', slot=None, subnet=subnet, vnet=vnet)
        lookups = []

        def show_vnet(command_args):
            lookups.append((cmd.cli_ctx.data['subscription_id'], command_args['resource_group'], command_args['name']))
            return {'location': vnet_location}

        validators = 'azure.cli.command_modules.appservice._validators.'
        with mock.patch(validators + 'VNetShow', return_value=show_vnet), \
                mock.patch(validators + 'get_subscription_id', return_value='app-sub'), \
                mock.patch(validators + '_normalize_location', side_effect=lambda _, location: location), \
                mock.patch(validators + '_generic_site_operation', return_value=SimpleNamespace(location='westus2')):
            validate_add_vnet(cmd, namespace)

        self.assertEqual(cmd.cli_ctx.data['subscription_id'], 'app-sub')
        return lookups

    def test_subnet_id_without_vnet_looks_up_parent_vnet(self):
        self.assertEqual(self._validate(self.SUBNET_ID), [('vnet-sub', 'vnet-rg', 'vnet1')])

    def test_subnet_id_without_vnet_checks_location(self):
        with self.assertRaisesRegex(ValidationError, 'different locations'):
            self._validate(self.SUBNET_ID, vnet_location='eastus')

    def test_subnet_name_without_vnet_is_rejected(self):
        with self.assertRaisesRegex(ArgumentUsageError, 'include --vnet argument'):
            self._validate('subnet1')

    def test_subnet_name_with_vnet(self):
        self.assertEqual(self._validate('subnet1', vnet='vnet1'), [('app-sub', 'app-rg', 'vnet1')])
        self.assertEqual(self._validate('subnet1', vnet=self.VNET_ID), [('vnet-sub', 'vnet-rg', 'vnet1')])


class ValidateAppServicePlanSkuTest(unittest.TestCase):
    def test_isolated_v4_skus_are_supported_for_ase_plans(self):
        for sku in ISOLATED_V4_SKUS:
            with self.subTest(sku=sku):
                self.assertEqual(get_sku_tier(sku), 'IsolatedV4')
                _validate_asp_sku(sku, app_service_environment='ase', zone_redundant=False)

    def test_isolated_v4_skus_support_zone_redundancy(self):
        for sku in ISOLATED_V4_SKUS:
            with self.subTest(sku=sku):
                _validate_asp_sku(sku, app_service_environment='ase', zone_redundant=True)

    def test_isolated_v4_skus_require_ase(self):
        for sku in ISOLATED_V4_SKUS:
            with self.subTest(sku=sku):
                with self.assertRaises(ValidationError):
                    _validate_asp_sku(sku, app_service_environment=None, zone_redundant=False)


class _StubRule:
    """Minimal stand-in for azure.mgmt.web.models.IpSecurityRestriction."""

    def __init__(self, ip_address, headers=None):
        self.ip_address = ip_address
        self.headers = headers


class NormalizeHttpHeadersTest(unittest.TestCase):
    def test_none_and_empty_normalize_equally(self):
        self.assertEqual(_normalize_http_headers(None), {})
        self.assertEqual(_normalize_http_headers([]), {})
        self.assertEqual(_normalize_http_headers({}), {})

    def test_cli_form_lowercases_header_names(self):
        result = _normalize_http_headers(['X-Forwarded-For=10.0.0.1/32'])
        self.assertEqual(result, {'x-forwarded-for': frozenset({'10.0.0.1/32'})})

    def test_cli_form_repeated_names_accumulate(self):
        result = _normalize_http_headers([
            'x-forwarded-for=10.0.0.1/32',
            'x-forwarded-for=10.0.0.2/32',
        ])
        self.assertEqual(result, {'x-forwarded-for': frozenset({'10.0.0.1/32', '10.0.0.2/32'})})

    def test_sdk_form_value_order_insensitive(self):
        a = _normalize_http_headers({'x-forwarded-for': ['10.0.0.1/32', '10.0.0.2/32']})
        b = _normalize_http_headers({'x-forwarded-for': ['10.0.0.2/32', '10.0.0.1/32']})
        self.assertEqual(a, b)

    def test_cli_and_sdk_forms_compare_equal(self):
        cli = _normalize_http_headers([
            'x-forwarded-for=10.0.0.1/32',
            'x-forwarded-for=10.0.0.2/32',
        ])
        sdk = _normalize_http_headers({'x-forwarded-for': ['10.0.0.2/32', '10.0.0.1/32']})
        self.assertEqual(cli, sdk)

    def test_drops_empty_values(self):
        self.assertEqual(_normalize_http_headers(['x-forwarded-for=']), {})
        self.assertEqual(_normalize_http_headers({'x-forwarded-for': [None, '']}), {})

    def test_ignores_malformed_cli_entries_without_equals(self):
        self.assertEqual(_normalize_http_headers(['no-equals-here']), {})


class NormalizeIpAddressListTest(unittest.TestCase):
    def test_empty_inputs(self):
        self.assertEqual(_normalize_ip_address_list(None), frozenset())
        self.assertEqual(_normalize_ip_address_list(''), frozenset())

    def test_single_cidr(self):
        self.assertEqual(
            _normalize_ip_address_list('10.0.0.1/32'),
            frozenset({'10.0.0.1/32'}),
        )

    def test_order_independent(self):
        a = _normalize_ip_address_list('10.0.0.1/32,10.0.0.2/32')
        b = _normalize_ip_address_list('10.0.0.2/32,10.0.0.1/32')
        self.assertEqual(a, b)

    def test_strips_whitespace_around_entries(self):
        self.assertEqual(
            _normalize_ip_address_list('10.0.0.1/32, 10.0.0.2/32'),
            frozenset({'10.0.0.1/32', '10.0.0.2/32'}),
        )


class ValidateIpAddressExistenceTest(unittest.TestCase):
    def _make_namespace(self, ip_address, http_headers=None, scm_site=False):
        ns = mock.MagicMock()
        ns.resource_group_name = 'rg'
        ns.name = 'app'
        ns.slot = None
        ns.scm_site = scm_site
        ns.ip_address = ip_address
        ns.http_headers = http_headers
        return ns

    def _patch_configs(self, rules):
        configs = mock.MagicMock()
        configs.ip_security_restrictions = rules
        configs.scm_ip_security_restrictions = []
        return mock.patch(
            'azure.cli.command_modules.appservice._validators._generic_site_operation',
            return_value=configs,
        )

    def test_blocks_exact_duplicate_no_headers(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace('36.12.195.236/32')
        with self._patch_configs([_StubRule('36.12.195.236/32')]):
            with self.assertRaises(ArgumentUsageError) as ctx:
                _validate_ip_address_existence(cmd, ns)
        msg = str(ctx.exception)
        self.assertIn('already exists', msg)
        self.assertNotIn('HTTP header filter', msg)
        self.assertIn('add a --http-header filter', msg)

    def test_allows_same_ip_with_different_xff(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace(
            '36.12.195.236/32',
            http_headers=['x-forwarded-for=10.0.0.2/32'],
        )
        existing = _StubRule(
            '36.12.195.236/32',
            headers={'x-forwarded-for': ['10.0.0.1/32']},
        )
        with self._patch_configs([existing]):
            try:
                _validate_ip_address_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('Different XFF filter should be allowed')

    def test_allows_same_ip_with_headers_vs_no_headers(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace(
            '36.12.195.236/32',
            http_headers=['x-forwarded-for=10.0.0.1/32'],
        )
        with self._patch_configs([_StubRule('36.12.195.236/32', headers=None)]):
            try:
                _validate_ip_address_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('Existing rule without headers should not block a header-filtered rule')

    def test_blocks_same_ip_and_identical_headers(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace(
            '36.12.195.236/32',
            http_headers=['x-forwarded-for=10.0.0.1/32'],
        )
        existing = _StubRule(
            '36.12.195.236/32',
            headers={'x-forwarded-for': ['10.0.0.1/32']},
        )
        with self._patch_configs([existing]):
            with self.assertRaises(ArgumentUsageError) as ctx:
                _validate_ip_address_existence(cmd, ns)
        msg = str(ctx.exception)
        self.assertIn('HTTP header filter', msg)
        self.assertIn('vary the --http-header values', msg)

    def test_blocks_when_value_order_differs_for_same_header(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace(
            '36.12.195.236/32',
            http_headers=[
                'x-forwarded-for=10.0.0.2/32',
                'x-forwarded-for=10.0.0.1/32',
            ],
        )
        existing = _StubRule(
            '36.12.195.236/32',
            headers={'x-forwarded-for': ['10.0.0.1/32', '10.0.0.2/32']},
        )
        with self._patch_configs([existing]):
            with self.assertRaises(ArgumentUsageError):
                _validate_ip_address_existence(cmd, ns)

    def test_allows_different_ip(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace('36.12.195.236/32')
        with self._patch_configs([_StubRule('1.2.3.4/32')]):
            try:
                _validate_ip_address_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('Different IP should not be blocked')

    def test_handles_none_access_rules(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace('10.0.0.1/32')
        with self._patch_configs(None):
            try:
                _validate_ip_address_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('No existing rules should not raise')

    def test_multi_ip_blocks_when_order_differs_but_set_matches(self):
        """Comma-separated IP lists in a single rule are unordered for ARM purposes."""
        cmd = mock.MagicMock()
        ns = self._make_namespace('10.0.0.2/32,10.0.0.1/32')
        existing = _StubRule('10.0.0.1/32,10.0.0.2/32')
        with self._patch_configs([existing]):
            with self.assertRaises(ArgumentUsageError):
                _validate_ip_address_existence(cmd, ns)

    def test_multi_ip_allows_when_set_differs(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace('10.0.0.1/32,10.0.0.3/32')
        existing = _StubRule('10.0.0.1/32,10.0.0.2/32')
        with self._patch_configs([existing]):
            try:
                _validate_ip_address_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('Different IP set should not be blocked')

    def test_scm_path_is_isolated_from_main(self):
        """scm_site=True must inspect scm_ip_security_restrictions only."""
        cmd = mock.MagicMock()
        ns = self._make_namespace('36.12.195.236/32', scm_site=True)
        configs = mock.MagicMock()
        configs.ip_security_restrictions = [_StubRule('36.12.195.236/32')]
        configs.scm_ip_security_restrictions = []
        with mock.patch(
            'azure.cli.command_modules.appservice._validators._generic_site_operation',
            return_value=configs,
        ):
            try:
                _validate_ip_address_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('Main-site duplicate must not affect SCM path')

    def test_namespace_without_http_headers_attr(self):
        """Real argparse Namespaces may omit http_headers when not declared."""
        from types import SimpleNamespace
        cmd = mock.MagicMock()
        ns = SimpleNamespace(
            resource_group_name='rg',
            name='app',
            slot=None,
            scm_site=False,
            ip_address='10.0.0.1/32',
        )
        with self._patch_configs([]):
            try:
                _validate_ip_address_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('Missing http_headers attribute should be treated as no headers')


class ValidateServiceTagExistenceTest(unittest.TestCase):
    def _make_namespace(self, service_tag, http_headers=None, scm_site=False):
        ns = mock.MagicMock()
        ns.resource_group_name = 'rg'
        ns.name = 'app'
        ns.slot = None
        ns.scm_site = scm_site
        ns.service_tag = service_tag
        ns.http_headers = http_headers
        return ns

    def _patch_configs(self, rules):
        configs = mock.MagicMock()
        configs.ip_security_restrictions = rules
        configs.scm_ip_security_restrictions = []
        return mock.patch(
            'azure.cli.command_modules.appservice._validators._generic_site_operation',
            return_value=configs,
        )

    def test_blocks_exact_duplicate(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace('AzureFrontDoor.Backend')
        with self._patch_configs([_StubRule('AzureFrontDoor.Backend')]):
            with self.assertRaises(ArgumentUsageError):
                _validate_service_tag_existence(cmd, ns)

    def test_allows_same_tag_with_different_fdid(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace(
            'AzureFrontDoor.Backend',
            http_headers=['x-azure-fdid=22222222-2222-2222-2222-222222222222'],
        )
        existing = _StubRule(
            'AzureFrontDoor.Backend',
            headers={'x-azure-fdid': ['11111111-1111-1111-1111-111111111111']},
        )
        with self._patch_configs([existing]):
            try:
                _validate_service_tag_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('Different x-azure-fdid filter should be allowed')

    def test_blocks_when_tag_and_headers_match(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace(
            'AzureFrontDoor.Backend',
            http_headers=['x-azure-fdid=11111111-1111-1111-1111-111111111111'],
        )
        existing = _StubRule(
            'AzureFrontDoor.Backend',
            headers={'x-azure-fdid': ['11111111-1111-1111-1111-111111111111']},
        )
        with self._patch_configs([existing]):
            with self.assertRaises(ArgumentUsageError):
                _validate_service_tag_existence(cmd, ns)

    def test_handles_none_access_rules(self):
        cmd = mock.MagicMock()
        ns = self._make_namespace('AzureFrontDoor.Backend')
        with self._patch_configs(None):
            try:
                _validate_service_tag_existence(cmd, ns)
            except ArgumentUsageError:
                self.fail('No existing rules should not raise')


if __name__ == '__main__':
    unittest.main()
