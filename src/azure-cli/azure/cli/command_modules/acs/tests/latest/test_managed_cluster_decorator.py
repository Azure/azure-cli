# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import importlib
import json
import os
import tempfile
import unittest
from unittest import mock
from unittest.mock import Mock, call, patch, ANY

from azure.cli.command_modules.acs._consts import (
    ADDONS,
    CONST_ACC_SGX_QUOTE_HELPER_ENABLED,
    CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME,
    CONST_AZURE_POLICY_ADDON_NAME,
    CONST_CONFCOM_ADDON_NAME,
    CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME,
    CONST_INGRESS_APPGW_ADDON_NAME,
    CONST_INGRESS_APPGW_APPLICATION_GATEWAY_ID,
    CONST_INGRESS_APPGW_APPLICATION_GATEWAY_NAME,
    CONST_INGRESS_APPGW_SUBNET_CIDR,
    CONST_INGRESS_APPGW_SUBNET_ID,
    CONST_INGRESS_APPGW_WATCH_NAMESPACE,
    CONST_KUBE_DASHBOARD_ADDON_NAME,
    CONST_MONITORING_ADDON_NAME,
    CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID,
    CONST_OPEN_SERVICE_MESH_ADDON_NAME,
    CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
    CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY,
    CONST_OUTBOUND_TYPE_MANAGED_NAT_GATEWAY,
    CONST_OUTBOUND_TYPE_LOAD_BALANCER,
    CONST_PRIVATE_DNS_ZONE_NONE,
    CONST_PRIVATE_DNS_ZONE_SYSTEM,
    CONST_ROTATION_POLL_INTERVAL,
    CONST_SECRET_ROTATION_ENABLED,
    CONST_VIRTUAL_NODE_ADDON_NAME,
    CONST_VIRTUAL_NODE_SUBNET_NAME,
    CONST_MONITORING_USING_AAD_MSI_AUTH,
    CONST_CONTAINER_NETWORK_LOGS_ENABLED,
    CONST_CONTAINER_NETWORK_LOGS_DISABLED,
    CONST_MONITORING_ENABLE_RETINA_NETWORK_FLAGS,
    CONST_CONTAINER_INSIGHTS_DEFAULT_SYSLOG_PORT,
    CONST_LOAD_BALANCER_SKU_STANDARD,
    CONST_LOAD_BALANCER_SKU_BASIC,
    CONST_APP_ROUTING_ISTIO_MODE_ENABLED,
    CONST_APP_ROUTING_ISTIO_MODE_DISABLED,
    CONST_MANAGED_GATEWAY_INSTALLATION_DISABLED,
    CONST_MANAGED_GATEWAY_INSTALLATION_STANDARD,
    CONST_DEFAULT_NODE_OS_TYPE,
    CONST_VIRTUAL_MACHINE_SCALE_SETS,
    CONST_NODEPOOL_MODE_SYSTEM,
    CONST_DEFAULT_NODE_VM_SIZE,
    CONST_LOAD_BALANCER_BACKEND_POOL_TYPE_NODE_IP,
    DecoratorEarlyExitException,
    DecoratorMode,
    AgentPoolDecoratorMode,
    CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_START,
    CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_COMPLETE,
    CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_ROLLBACK,
    CONST_AZURE_SERVICE_MESH_MODE_DISABLED,
    CONST_AZURE_SERVICE_MESH_DEFAULT_EGRESS_NAMESPACE,
    CONST_ARTIFACT_SOURCE_DIRECT,
    CONST_AVAILABILITY_SET,
    CONST_SSH_ACCESS_LOCALUSER,
    CONST_SSH_ACCESS_DISABLED,
    CONST_SCALE_SET_PRIORITY_REGULAR,
    CONST_VIRTUAL_MACHINES,
    CONST_ACNS_DATAPATH_ACCELERATION_MODE_BPFVETH,
    CONST_ACNS_DATAPATH_ACCELERATION_MODE_NONE,
    CONST_MANAGED_CLUSTER_SKU_NAME_AUTOMATIC,
)
from azure.cli.command_modules.acs.agentpool_decorator import AKSAgentPoolContext, AKSAgentPoolParamDict
from azure.cli.command_modules.acs._validators import validate_ip_ranges
from azure.cli.command_modules.acs.managed_cluster_decorator import (
    CONST_DATA_COLLECTION_SETTINGS_MAX_CHARS,
    _is_container_network_logs_enabled_on_mc,
    _is_private_cluster_on_mc,
    AKSManagedClusterContext,
    AKSManagedClusterCreateDecorator,
    AKSManagedClusterModels,
    AKSManagedClusterParamDict,
    AKSManagedClusterUpdateDecorator,
)
from azure.cli.command_modules.acs.tests.latest.data.certs import CUSTOM_CA_TEST_CERT_STR
from azure.cli.command_modules.acs.tests.latest.mocks import (
    MockCLI,
    MockClient,
    MockCmd,
)
from azure.cli.command_modules.acs.tests.latest.utils import get_test_data_file_path, symlink_or_skip
from azure.cli.core.azclierror import (
    ArgumentUsageError,
    AzureInternalError,
    AzCLIError,
    CLIInternalError,
    InvalidArgumentValueError,
    MutuallyExclusiveArgumentError,
    NoTTYError,
    RequiredArgumentMissingError,
    UnknownError,
)
from azure.cli.core.profiles import ResourceType
from azure.core.exceptions import HttpResponseError
from knack.prompting import NoTTYException
import datetime
from dateutil.parser import parse


class AKSManagedClusterModelsTestCase(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)

    def test_models(self):
        models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)

        # load models directly (instead of through the `get_sdk` method provided by the cli component)
        module_name = "azure.mgmt.containerservice.models"
        module = importlib.import_module(module_name)

        # load balancer models
        self.assertEqual(
            models.load_balancer_models.ManagedClusterLoadBalancerProfile,
            getattr(module, "ManagedClusterLoadBalancerProfile"),
        )
        self.assertEqual(
            models.load_balancer_models.ManagedClusterLoadBalancerProfileManagedOutboundIPs,
            getattr(module, "ManagedClusterLoadBalancerProfileManagedOutboundIPs"),
        )
        self.assertEqual(
            models.load_balancer_models.ManagedClusterLoadBalancerProfileOutboundIPs,
            getattr(module, "ManagedClusterLoadBalancerProfileOutboundIPs"),
        )
        self.assertEqual(
            models.load_balancer_models.ManagedClusterLoadBalancerProfileOutboundIPPrefixes,
            getattr(module, "ManagedClusterLoadBalancerProfileOutboundIPPrefixes"),
        )
        self.assertEqual(
            models.load_balancer_models.ResourceReference,
            getattr(module, "ResourceReference"),
        )
        # nat gateway models
        self.assertEqual(
            models.nat_gateway_models.ManagedClusterNATGatewayProfile,
            getattr(module, "ManagedClusterNATGatewayProfile"),
        )
        self.assertEqual(
            models.nat_gateway_models.ManagedClusterManagedOutboundIPProfile,
            getattr(module, "ManagedClusterManagedOutboundIPProfile"),
        )


ACR_ID = "/subscriptions/sub/resourceGroups/rg/providers/Microsoft.ContainerRegistry/registries/myacr"


class AKSManagedClusterContextTestCase(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)

    def test__init__(self):
        # fail on not passing dictionary-like parameters
        with self.assertRaises(CLIInternalError):
            AKSManagedClusterContext(self.cmd, [], self.models, DecoratorMode.CREATE)
        # fail on not passing decorator_mode with Enum type DecoratorMode
        with self.assertRaises(CLIInternalError):
            AKSManagedClusterContext(self.cmd, AKSManagedClusterParamDict({}), self.models, 1)

    def test_attach_mc(self):
        ctx_1 = AKSManagedClusterContext(self.cmd, AKSManagedClusterParamDict({}), self.models, DecoratorMode.CREATE)
        mc = self.models.ManagedCluster(location="test_location")
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.mc, mc)
        # fail on attach again
        with self.assertRaises(CLIInternalError):
            ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.existing_mc, None)

    def test_attach_existing_mc(self):
        ctx_1 = AKSManagedClusterContext(self.cmd, AKSManagedClusterParamDict({}), self.models, DecoratorMode.UPDATE)
        mc = self.models.ManagedCluster(location="test_location")
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.existing_mc, mc)
        # fail on attach again
        with self.assertRaises(CLIInternalError):
            ctx_1.attach_existing_mc(mc)

    def test_attach_agentpool_context(self):
        ctx_1 = AKSManagedClusterContext(self.cmd, AKSManagedClusterParamDict({}), self.models, DecoratorMode.CREATE)
        agentpool_ctx_1 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_1.attach_agentpool_context(agentpool_ctx_1)
        self.assertEqual(ctx_1.agentpool_context, agentpool_ctx_1)
        # fail on attach again
        with self.assertRaises(CLIInternalError):
            ctx_1.attach_agentpool_context(agentpool_ctx_1)

    def test_validate_cluster_autoscaler_profile(self):
        ctx = AKSManagedClusterContext(self.cmd, AKSManagedClusterParamDict({}), self.models, DecoratorMode.CREATE)
        # default
        s1 = None
        t1 = ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s1)
        g1 = None
        self.assertEqual(t1, g1)

        # invalid type
        s2 = set()
        # fail on invalid type
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s2)

        # empty list
        s3 = []
        t3 = ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s3)
        g3 = {}
        self.assertEqual(t3, g3)

        # empty dict
        s4 = {}
        t4 = ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s4)
        g4 = {}
        self.assertEqual(t4, g4)

        # empty key & empty value
        s5 = ["="]
        # fail on empty key
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s5)

        # non-empty key & empty value
        s6 = ["scan-interval="]
        t6 = ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s6)
        g6 = {"scan-interval": ""}
        self.assertEqual(t6, g6)

        # invalid key
        s7 = ["bad-key=val"]
        # fail on invalid key
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s7)

        # valid key
        s8 = ["scan-interval=20s", "scale-down-delay-after-add=15m"]
        t8 = ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s8)
        g8 = {"scan-interval": "20s", "scale-down-delay-after-add": "15m"}
        self.assertEqual(t8, g8)

        # two pairs of empty key & empty value
        s9 = ["=", "="]
        # fail on empty key
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s9)

        # additional empty key & empty value
        s10 = ["scan-interval=20s", "="]
        # fail on empty key
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s10)

        # SDK boolean values
        s11 = [
            "daemonset-eviction-for-empty-nodes=true",
            "daemonset-eviction-for-occupied-nodes=FALSE",
            "ignore-daemonsets-utilization=True",
            "balance-similar-node-groups=true",
        ]
        t11 = ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s11)
        g11 = {
            "daemonset-eviction-for-empty-nodes": True,
            "daemonset-eviction-for-occupied-nodes": False,
            "ignore-daemonsets-utilization": True,
            "balance-similar-node-groups": "true",
        }
        self.assertEqual(t11, g11)

        # already-normalized SDK boolean values
        s12 = {
            "daemonset-eviction-for-empty-nodes": False,
            "daemonset-eviction-for-occupied-nodes": True,
            "ignore-daemonsets-utilization": False,
        }
        t12 = ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile(s12)
        self.assertEqual(t12, s12)

        # invalid SDK boolean value
        for key in (
            "daemonset-eviction-for-empty-nodes",
            "daemonset-eviction-for-occupied-nodes",
            "ignore-daemonsets-utilization",
        ):
            with self.subTest(key=key), self.assertRaises(InvalidArgumentValueError):
                ctx._AKSManagedClusterContext__validate_cluster_autoscaler_profile({key: "yes"})

    def test_validate_gmsa_options(self):
        # default
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.CREATE,
        )
        ctx._AKSManagedClusterContext__validate_gmsa_options(False, False, None, None, False)
        ctx._AKSManagedClusterContext__validate_gmsa_options(True, False, None, None, True)
        ctx._AKSManagedClusterContext__validate_gmsa_options(False, True, None, None, False)

        # fail on yes & prompt_y_n not specified
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=False,
        ), self.assertRaises(DecoratorEarlyExitException):
            ctx._AKSManagedClusterContext__validate_gmsa_options(True, False, None, None, False)

        # fail on gmsa_root_domain_name not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx._AKSManagedClusterContext__validate_gmsa_options(True, False, "test_gmsa_dns_server", None, False)

        # fail on enable_windows_gmsa not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx._AKSManagedClusterContext__validate_gmsa_options(False, False, None, "test_gmsa_root_domain_name", False)

        # fail on enable_windows_gmsa not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx._AKSManagedClusterContext__validate_gmsa_options(
                False, False, "test_gmsa_dns_server", "test_gmsa_root_domain_name", False
            )

        # fail on disable_windows_gmsa specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_gmsa_options(True, True, None, None, False)

        # fail on disable_windows_gmsa specified but gmsa_dns_server specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_gmsa_options(False, True, "test_gmsa_dns_server", None, False)

        # fail on disable_windows_gmsa specified but gmsa_root_domain_name specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx._AKSManagedClusterContext__validate_gmsa_options(False, True, None, "test_gmsa_root_domain_name", False)

    def test_get_if_match(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_0.get_if_match(), None)

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"if_match": "abc"}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_if_match(), "abc")
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"if_match": ""}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_if_match(), "")

    def test_get_if_none_match(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_0.get_if_none_match(), None)

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"if_none_match": "abc"}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_if_none_match(), "abc")
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"if_none_match": ""}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_if_none_match(), "")

    def test_get_subscription_id(self):
        ctx_1 = AKSManagedClusterContext(self.cmd, AKSManagedClusterParamDict({}), self.models, DecoratorMode.CREATE)
        ctx_1.set_intermediate("subscription_id", "test_subscription_id")
        self.assertEqual(
            ctx_1.get_subscription_id(),
            "test_subscription_id",
        )
        ctx_1.remove_intermediate("subscription_id")
        self.assertEqual(ctx_1.get_intermediate("subscription_id"), None)
        mock_profile = Mock(get_subscription_id=Mock(return_value="test_subscription_id"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile",
            return_value=mock_profile,
        ):
            self.assertEqual(
                ctx_1.get_subscription_id(),
                "test_subscription_id",
            )
            mock_profile.get_subscription_id.assert_called_once()

    def test_get_resource_group_name(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"resource_group_name": "test_rg_name"}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_resource_group_name(), "test_rg_name")

    def test_get_name(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"name": "test_name"}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_name(), "test_name")

    def test_get_location(self):
        # default & dynamic completion
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"location": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.get_rg_location",
            return_value="test_location",
        ) as mock_get_rg_location:
            self.assertEqual(ctx_1._get_location(read_only=True), None)
            self.assertEqual(ctx_1.get_intermediate("location"), None)
            self.assertEqual(ctx_1.get_location(), "test_location")
            self.assertEqual(ctx_1.get_intermediate("location"), "test_location")
            self.assertEqual(ctx_1.get_location(), "test_location")
        mock_get_rg_location.assert_called_once()
        mc = self.models.ManagedCluster(location="test_mc_location")
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_location(), "test_mc_location")

    def test_get_tags(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "tags": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_tags(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            tags={},
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_tags(), {})

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "tags": {"xyz": "100"},
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            tags={},
        )
        ctx_2.attach_mc(mc_2)
        self.assertEqual(ctx_2.get_tags(), {"xyz": "100"})

    def test_get_kubernetes_version(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"kubernetes_version": ""}),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_1 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"kubernetes_version": ""}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_1.attach_agentpool_context(agentpool_ctx_1)
        self.assertEqual(ctx_1.get_kubernetes_version(), "")

    def test_get_dns_name_prefix(self):
        # default & dynamic completion
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "dns_name_prefix": None,
                    "fqdn_subdomain": None,
                    "name": "1234_test_name",
                    "resource_group_name": "test_rg_name",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        ctx_1.set_intermediate("subscription_id", "1234-5678")
        self.assertEqual(ctx_1._get_dns_name_prefix(read_only=True), None)
        self.assertEqual(ctx_1.get_dns_name_prefix(), "a1234testn-testrgname-1234-5")
        mc = self.models.ManagedCluster(location="test_location", dns_prefix="test_mc_dns_name_prefix")
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_dns_name_prefix(), "test_mc_dns_name_prefix")

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "dns_name_prefix": "test_dns_name_prefix",
                    "fqdn_subdomain": "test_fqdn_subdomain",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive dns_name_prefix and fqdn_subdomain
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_dns_name_prefix()

    def test_get_node_osdisk_diskencryptionset_id(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "node_osdisk_diskencryptionset_id": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_node_osdisk_diskencryptionset_id(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            disk_encryption_set_id="test_node_osdisk_diskencryptionset_id",
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_node_osdisk_diskencryptionset_id(),
            "test_node_osdisk_diskencryptionset_id",
        )

    def test_get_ssh_key_value_and_no_ssh_key(self):
        import paramiko

        key = paramiko.RSAKey.generate(2048)
        public_key = "{} {}".format(key.get_name(), key.get_base64())
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"ssh_key_value": public_key, "no_ssh_key": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_ssh_key_value_and_no_ssh_key(), (public_key, False))
        ssh_config = self.models.ContainerServiceSshConfiguration(
            public_keys=[self.models.ContainerServiceSshPublicKey(key_data="test_mc_ssh_key_value")]
        )
        linux_profile = self.models.ContainerServiceLinuxProfile(admin_username="test_user", ssh=ssh_config)
        mc = self.models.ManagedCluster(location="test_location", linux_profile=linux_profile)
        ctx_1.attach_mc(mc)
        # fail on invalid key
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(
                ctx_1.get_ssh_key_value_and_no_ssh_key(),
                "test_mc_ssh_key_value",
            )

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"ssh_key_value": "fake-key", "no_ssh_key": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid key
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_ssh_key_value_and_no_ssh_key()

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"ssh_key_value": "fake-key", "no_ssh_key": True}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_ssh_key_value_and_no_ssh_key(), ("fake-key", True))
        ssh_config_3 = self.models.ContainerServiceSshConfiguration(
            public_keys=[self.models.ContainerServiceSshPublicKey(key_data="test_mc_ssh_key_value")]
        )
        linux_profile_3 = self.models.ContainerServiceLinuxProfile(admin_username="test_user", ssh=ssh_config_3)
        mc_3 = self.models.ManagedCluster(location="test_location", linux_profile=linux_profile_3)
        ctx_3.attach_mc(mc_3)
        # fail on inconsistent state
        with self.assertRaises(CLIInternalError):
            self.assertEqual(
                ctx_3.get_ssh_key_value_and_no_ssh_key(),
                "test_mc_ssh_key_value",
            )

    def test_get_admin_username(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"admin_username": "azureuser"}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_admin_username(), "azureuser")
        ssh_config = self.models.ContainerServiceSshConfiguration(public_keys=[])
        linux_profile = self.models.ContainerServiceLinuxProfile(admin_username="test_mc_user", ssh=ssh_config)
        mc = self.models.ManagedCluster(location="test_location", linux_profile=linux_profile)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_admin_username(), "test_mc_user")

    def test_get_windows_admin_username_and_password(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"windows_admin_username": None, "windows_admin_password": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_windows_admin_username_and_password(), (None, None))
        windows_profile = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_mc_win_admin",
        )
        mc = self.models.ManagedCluster(location="test_location", windows_profile=windows_profile)
        ctx_1.attach_mc(mc)
        # fail on inconsistent state
        with self.assertRaises(CLIInternalError):
            self.assertEqual(
                ctx_1.get_windows_admin_username_and_password(),
                ("test_mc_win_admin", "test_mc_win_admin_password"),
            )

        # dynamic completion
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "windows_admin_username": None,
                    "windows_admin_password": "test_win_admin_pd",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on no tty
        with patch(
            "knack.prompting.verify_is_a_tty",
            side_effect=NoTTYException,
        ), self.assertRaises(NoTTYError):
            ctx_2.get_windows_admin_username_and_password()
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt",
            return_value="test_win_admin_name",
        ):
            self.assertEqual(
                ctx_2._get_windows_admin_username_and_password(read_only=True),
                (None, "test_win_admin_pd"),
            )
            self.assertEqual(
                ctx_2.get_windows_admin_username_and_password(),
                ("test_win_admin_name", "test_win_admin_pd"),
            )
        windows_profile = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_mc_win_admin_name",
            admin_password="test_mc_win_admin_pd",
        )
        mc = self.models.ManagedCluster(location="test_location", windows_profile=windows_profile)
        ctx_2.attach_mc(mc)
        self.assertEqual(
            ctx_2.get_windows_admin_username_and_password(),
            ("test_mc_win_admin_name", "test_mc_win_admin_pd"),
        )

        # dynamic completion
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "windows_admin_username": "test_win_admin_name",
                    "windows_admin_password": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on no tty
        with patch(
            "knack.prompting.verify_is_a_tty",
            side_effect=NoTTYException,
        ), self.assertRaises(NoTTYError):
            ctx_3.get_windows_admin_username_and_password()
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_pass",
            return_value="test_win_admin_pd",
        ):
            self.assertEqual(
                ctx_3.get_windows_admin_username_and_password(),
                ("test_win_admin_name", "test_win_admin_pd"),
            )

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "windows_admin_username": None,
                    "windows_admin_password": None,
                    "enable_windows_gmsa": False,
                    "gmsa_dns_server": None,
                    "gmsa_root_domain_name": "test_gmsa_root_domain_name",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on windows admin username/password not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_windows_admin_username_and_password()

    def test_get_windows_admin_password(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"windows_admin_password": None}),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_windows_admin_password(), None)

    def test_get_enable_ahub(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_ahub": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_ahub(), False)
        windows_profile = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_mc_win_admin",
            admin_password="test_mc_win_admin_password",
            license_type="Windows_Server",
        )
        mc = self.models.ManagedCluster(location="test_location", windows_profile=windows_profile)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_ahub(), True)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_ahub": True, "disable_ahub": True}),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on mutually exclusive disable_ahub and enable_ahub
        with self.assertRaises(MutuallyExclusiveArgumentError):
            self.assertEqual(ctx_2.get_enable_ahub(), True)

    def test_get_disable_ahub(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_ahub": False}),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_ahub(), False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_ahub": True, "disable_ahub": True}),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on mutually exclusive disable_ahub and enable_ahub
        with self.assertRaises(MutuallyExclusiveArgumentError):
            self.assertEqual(ctx_2.get_disable_ahub(), True)
    
    def test_get_sku_name(self):
        ctx1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"sku": "automatic"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx1.get_sku_name(), "automatic")

        ctx2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        mc2 = self.models.ManagedCluster(
            location="test_location",
            sku = self.models.ManagedClusterSKU(name="Automatic", tier="Standard")
        )
        ctx2.attach_mc(mc2)
        self.assertEqual(ctx2.get_sku_name(), "automatic")

        ctx3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        mc3 = self.models.ManagedCluster(
            location="test_location",
            sku = None
        )
        ctx3.attach_mc(mc3)
        self.assertEqual(ctx3.get_sku_name(), "base")

    def test_get_enable_windows_gmsa(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_windows_gmsa": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_windows_gmsa(), False)
        windows_gmsa_profile_1 = self.models.WindowsGmsaProfile(enabled=True)
        windows_profile_1 = self.models.ManagedClusterWindowsProfile(
            admin_username="test_admin_username",
            gmsa_profile=windows_gmsa_profile_1,
        )
        mc = self.models.ManagedCluster(location="test_location", windows_profile=windows_profile_1)
        ctx_1.attach_mc(mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=True,
        ):
            self.assertEqual(ctx_1.get_enable_windows_gmsa(), True)

    def test_get_gmsa_dns_server_and_root_domain_name(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_windows_gmsa": False,
                    "gmsa_dns_server": None,
                    "gmsa_root_domain_name": None,
                    "disable_windows_gmsa": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_gmsa_dns_server_and_root_domain_name(), (None, None))
        windows_gmsa_profile_1 = self.models.WindowsGmsaProfile(
            enabled=True,
            dns_server="test_dns_server",
            root_domain_name="test_root_domain_name",
        )
        windows_profile_1 = self.models.ManagedClusterWindowsProfile(
            admin_username="test_admin_username",
            gmsa_profile=windows_gmsa_profile_1,
        )
        mc = self.models.ManagedCluster(location="test_location", windows_profile=windows_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_gmsa_dns_server_and_root_domain_name(),
            ("test_dns_server", "test_root_domain_name"),
        )

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_windows_gmsa": True,
                    "gmsa_dns_server": "test_gmsa_dns_server",
                    "gmsa_root_domain_name": "test_gmsa_root_domain_name",
                    "disable_windows_gmsa": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        windows_gmsa_profile_2 = self.models.WindowsGmsaProfile(
            enabled=True,
            dns_server="test_dns_server",
            root_domain_name=None,
        )
        windows_profile_2 = self.models.ManagedClusterWindowsProfile(
            admin_username="test_admin_username",
            gmsa_profile=windows_gmsa_profile_2,
        )
        mc = self.models.ManagedCluster(location="test_location", windows_profile=windows_profile_2)
        ctx_2.attach_mc(mc)
        # fail on inconsistent state
        with self.assertRaises(CLIInternalError):
            ctx_2.get_gmsa_dns_server_and_root_domain_name()

    def test_get_disable_windows_gmsa(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_windows_gmsa": False,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_windows_gmsa(), False)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_disable_windows_gmsa(), False)

    def test_get_service_principal_and_client_secret(
        self,
    ):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": True,
                    "service_principal": None,
                    "client_secret": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(
            ctx_1.get_service_principal_and_client_secret(),
            (None, None),
        )

        # custom
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": True,
                    "service_principal": "test_service_principal",
                    "client_secret": "test_client_secret",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(
            ctx_2.get_service_principal_and_client_secret(),
            ("test_service_principal", "test_client_secret"),
        )

        # custom
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": True,
                    "service_principal": None,
                    "client_secret": "test_client_secret",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on service_principal not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_service_principal_and_client_secret()

        # custom
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": True,
                    "service_principal": "test_service_principal",
                    "client_secret": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on client_secret not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_service_principal_and_client_secret()

        # custom
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": True,
                    "service_principal": "test_service_principal",
                    "client_secret": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        sp_profile_5 = self.models.ManagedClusterServicePrincipalProfile(
            client_id=None, secret="test_client_secret"
        )
        mc_5 = self.models.ManagedCluster(location="test_location", service_principal_profile=sp_profile_5)
        ctx_5.attach_mc(mc_5)
        # fail on inconsistent state
        with self.assertRaises(CLIInternalError):
            ctx_5.get_service_principal_and_client_secret()

    def test_get_enable_managed_identity(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": True,
                    "service_principal": None,
                    "client_secret": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_managed_identity(), True)
        identity = self.models.ManagedClusterIdentity()
        mc = self.models.ManagedCluster(location="test_location", identity=identity)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1._get_enable_managed_identity(read_only=True), False)
        self.assertEqual(ctx_1.get_enable_managed_identity(), True)

        # dynamic completion
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": True,
                    "service_principal": "test_service_principal",
                    "client_secret": "test_client_secret",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2._get_enable_managed_identity(read_only=True), True)
        # fail on mutually exclusive enable_managed_identity and service_principal/client_secret
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_enable_managed_identity()

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": False,
                    "service_principal": "test_service_principal",
                    "client_secret": "test_client_secret",
                    "assign_identity": "test_assign_identity",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on enable_managed_identity not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_enable_managed_identity()

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_4.get_enable_managed_identity(), True)

        # custom value
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": False,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_5.get_enable_managed_identity(), False)
        mc_5 = self.models.ManagedCluster(location="test_location", identity=self.models.ManagedClusterIdentity(
            type="SystemAssigned"
        ))
        ctx_5.attach_mc(mc_5)
        self.assertEqual(ctx_5.get_enable_managed_identity(), False)

    def test_get_skip_subnet_role_assignment(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"skip_subnet_role_assignment": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_skip_subnet_role_assignment(), False)

    def test_get_assign_identity(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"assign_identity": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_assign_identity(), None)
        user_assigned_identity = {
            "test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        identity = self.models.ManagedClusterIdentity(
            type="UserAssigned", user_assigned_identities=user_assigned_identity
        )
        mc = self.models.ManagedCluster(location="test_location", identity=identity)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_assign_identity(), "test_assign_identity")

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_managed_identity": False,
                    "service_principal": "test_service_principal",
                    "client_secret": "test_client_secret",
                    "assign_identity": "test_assign_identity",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on enable_managed_identity not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_2.get_assign_identity()

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "assign_identity": None,
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on assign_identity not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_assign_identity()

    def test_get_identity_by_msi_client(self):
        # custom value
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "assign_identity": "/subscriptions/1234/resourcegroups/test_rg/providers/microsoft.managedidentity/userassignedidentities/5678",
                    "enable_managed_identity": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        identity_obj = Mock(client_id="1234-5678", principal_id="8765-4321")
        msi_client = Mock(user_assigned_identities=Mock(get=Mock(return_value=identity_obj)))
        with patch(
            "azure.cli.command_modules.acs._helpers.get_msi_client",
            return_value=msi_client,
        ) as get_msi_client:
            identity = ctx_1.get_identity_by_msi_client(ctx_1.get_assign_identity())
            self.assertEqual(identity.client_id, "1234-5678")
            self.assertEqual(identity.principal_id, "8765-4321")
            get_msi_client.assert_called_once_with(self.cmd.cli_ctx, "1234")
            msi_client.user_assigned_identities.get.assert_called_once_with(
                resource_group_name="test_rg", resource_name="5678"
            )

    def test_get_user_assigned_identity_client_id(self):
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"assign_identity": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on assign_identity not provided
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_1.get_user_assigned_identity_client_id()

        # custom value
        identity_obj = Mock(
            client_id="test_client_id",
        )
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext.get_identity_by_msi_client",
            return_value=identity_obj,
        ) as get_identity_helper:
            ctx_2 = AKSManagedClusterContext(
                self.cmd,
                AKSManagedClusterParamDict(
                    {
                        "assign_identity": "test_assign_identity",
                        "enable_managed_identity": True,
                    }
                ),
                self.models,
                DecoratorMode.CREATE,
            )
            self.assertEqual(ctx_2.get_user_assigned_identity_client_id(), "test_client_id")
            get_identity_helper.assert_called_with("test_assign_identity")
            self.assertEqual(ctx_2.get_user_assigned_identity_client_id("custom_assign_identity"), "test_client_id")
            get_identity_helper.assert_called_with("custom_assign_identity")

    def test_get_user_assigned_identity_object_id(self):
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"assign_identity": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on assign_identity not provided
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_1.get_user_assigned_identity_object_id()

        # custom value
        identity_obj = Mock(
            principal_id="test_principal_id",
        )
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext.get_identity_by_msi_client",
            return_value=identity_obj,
        ) as get_identity_helper:
            ctx_2 = AKSManagedClusterContext(
                self.cmd,
                AKSManagedClusterParamDict(
                    {
                        "assign_identity": "test_assign_identity",
                        "enable_managed_identity": True,
                    }
                ),
                self.models,
                DecoratorMode.CREATE,
            )
            self.assertEqual(ctx_2.get_user_assigned_identity_object_id(), "test_principal_id")
            get_identity_helper.assert_called_with("test_assign_identity")
            self.assertEqual(ctx_2.get_user_assigned_identity_object_id("custom_assign_identity"), "test_principal_id")
            get_identity_helper.assert_called_with("custom_assign_identity")

    def test_get_attach_acr(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"attach_acr": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_attach_acr(), None)

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "attach_acr": "test_attach_acr",
                    "enable_managed_identity": True,
                    "no_wait": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive enable_managed_identity and no_wait
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_attach_acr()

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "attach_acr": "test_attach_acr",
                    "enable_managed_identity": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on service_principal/client_secret not specified
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext._get_enable_managed_identity",
            return_value=False,
        ), self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_attach_acr()

        # custom value (update mode)
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "attach_acr": "myacr",
                    "resource_group_name": "rg",
                    "enable_managed_identity": True,
                    "no_wait": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_4.set_intermediate("subscription_id", "sub")
        self.assertEqual(ctx_4.get_attach_acr(), ACR_ID)

        # custom value
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "attach_acr": ACR_ID,
                    "resource_group_name": "other",
                    "enable_managed_identity": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_5.get_attach_acr(), ACR_ID)

    def test_get_detach_acr(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"detach_acr": None}),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_detach_acr(), None)

    def test_get_assignee_from_identity_or_sp_profile(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on no mc attached and no client id found
        with self.assertRaises(UnknownError):
            ctx_1.get_assignee_from_identity_or_sp_profile()

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.UPDATE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
        )
        ctx_2.attach_mc(mc_2)
        # fail on kubelet identity not found
        with self.assertRaises(UnknownError):
            ctx_2.get_assignee_from_identity_or_sp_profile()

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.UPDATE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="UserAssigned"),
            identity_profile={
                "kubeletidentity": self.models.UserAssignedIdentity(
                    client_id="test_client_id", object_id="test_object_id"
                )
            },
        )
        ctx_3.attach_mc(mc_3)
        self.assertEqual(
            ctx_3.get_assignee_from_identity_or_sp_profile(),
            ("test_object_id", False),
        )

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.UPDATE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(client_id="test_client_id"),
        )
        ctx_4.attach_mc(mc_4)
        self.assertEqual(
            ctx_4.get_assignee_from_identity_or_sp_profile(),
            ("test_client_id", True),
        )

    def test_get_load_balancer_sku(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"load_balancer_sku": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_sku(), CONST_LOAD_BALANCER_SKU_STANDARD)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"load_balancer_sku": CONST_LOAD_BALANCER_SKU_BASIC}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_load_balancer_sku(), CONST_LOAD_BALANCER_SKU_BASIC)

        # invalid parameter with validation
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_sku": CONST_LOAD_BALANCER_SKU_BASIC,
                    "api_server_authorized_ip_ranges": "test_api_server_authorized_ip_ranges",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid load_balancer_sku (basic) when api_server_authorized_ip_ranges is assigned
        with self.assertRaises(InvalidArgumentValueError):
            ctx_3.get_load_balancer_sku()

        # invalid parameter with validation
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_sku": CONST_LOAD_BALANCER_SKU_BASIC,
                    "enable_private_cluster": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid load_balancer_sku (basic) when enable_private_cluster is specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_4.get_load_balancer_sku()

        # custom value (lower case)
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"load_balancer_sku": "STANDARD"}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_5.get_load_balancer_sku(), "standard")

        # UPDATE mode: None parameter should return None (not default)
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"load_balancer_sku": None}),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_6.get_load_balancer_sku(), None)

        # UPDATE mode: custom value should be returned
        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"load_balancer_sku": CONST_LOAD_BALANCER_SKU_STANDARD}),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_7.get_load_balancer_sku(), CONST_LOAD_BALANCER_SKU_STANDARD)

        # UPDATE mode: read from existing mc when parameter is None
        mc_8 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku=CONST_LOAD_BALANCER_SKU_BASIC
            ),
        )
        ctx_8 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"load_balancer_sku": None}),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_8.attach_mc(mc_8)
        self.assertEqual(ctx_8.get_load_balancer_sku(), CONST_LOAD_BALANCER_SKU_BASIC)

    def test_get_load_balancer_managed_outbound_ip_count(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_managed_outbound_ip_count": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_managed_outbound_ip_count(), None)
        ctx_1_notnull = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_managed_outbound_ip_count": 10,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1_notnull.get_load_balancer_managed_outbound_ip_count(), 10)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_managed_outbound_ip_count": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            managed_outbound_i_ps=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileManagedOutboundIPs(
                count=10
            )
        )
        network_profile_2 = self.models.ContainerServiceNetworkProfile(load_balancer_profile=load_balancer_profile_2)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_load_balancer_managed_outbound_ip_count(), None)

    def test_get_load_balancer_managed_outbound_ipv6_count(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_managed_outbound_ipv6_count": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_managed_outbound_ipv6_count(), None)
        ctx_1_notnull = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_managed_outbound_ipv6_count": 10,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1_notnull.get_load_balancer_managed_outbound_ipv6_count(), 10)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_managed_outbound_ipv6_count": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            managed_outbound_i_ps=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileManagedOutboundIPs(
                count=10
            )
        )
        network_profile_2 = self.models.ContainerServiceNetworkProfile(load_balancer_profile=load_balancer_profile_2)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_load_balancer_managed_outbound_ipv6_count(), None)

    def test_get_load_balancer_backend_pool_type(self):
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_backend_pool_type": "nodeIP",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx.get_load_balancer_backend_pool_type(), "nodeIP")

    def test_get_load_balancer_outbound_ips(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ips": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_outbound_ips(), None)
        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ips": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            outbound_i_ps=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileOutboundIPs(
                public_i_ps=[self.models.load_balancer_models.ResourceReference(id="test_public_ip")]
            )
        )
        network_profile_2 = self.models.ContainerServiceNetworkProfile(load_balancer_profile=load_balancer_profile_2)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_load_balancer_outbound_ips(), None)

    def test_get_load_balancer_outbound_ip_prefixes(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ip_prefixes": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_outbound_ip_prefixes(), None)
        ctx_1_notnull = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ip_prefixes": "fakeids",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1_notnull.get_load_balancer_outbound_ip_prefixes(), "fakeids")
        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ip_prefixes": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_load_balancer_outbound_ip_prefixes(), None)
        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            outbound_ip_prefixes=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileOutboundIPPrefixes(
                public_ip_prefixes=[self.models.load_balancer_models.ResourceReference(id="test_public_ip_prefix")]
            )
        )
        network_profile_2 = self.models.ContainerServiceNetworkProfile(load_balancer_profile=load_balancer_profile_2)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_load_balancer_outbound_ip_prefixes(), None)

    def test_get_load_balancer_outbound_ports(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ports": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_outbound_ports(), None)
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ports": 10,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_outbound_ports(), 10)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_outbound_ports": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_load_balancer_outbound_ports(), None)
        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            allocated_outbound_ports=10
        )
        network_profile_2 = self.models.ContainerServiceNetworkProfile(load_balancer_profile=load_balancer_profile_2)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_load_balancer_outbound_ports(), None)

    def test_get_load_balancer_idle_timeout(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_idle_timeout": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_load_balancer_idle_timeout(), None)

        ctx_1_notnull = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_idle_timeout": 10,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1_notnull.get_load_balancer_idle_timeout(), 10)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_idle_timeout": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_load_balancer_idle_timeout(), None)
        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            idle_timeout_in_minutes=10
        )
        network_profile_2 = self.models.ContainerServiceNetworkProfile(load_balancer_profile=load_balancer_profile_2)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_load_balancer_idle_timeout(), None)
        # custom value
        ctx_2_notnull = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_idle_timeout": 20,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2_notnull.get_load_balancer_idle_timeout(), 20)
        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            idle_timeout_in_minutes=10
        )
        network_profile_2 = self.models.ContainerServiceNetworkProfile(load_balancer_profile=load_balancer_profile_2)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        ctx_2_notnull.attach_mc(mc)
        self.assertEqual(ctx_2_notnull.get_load_balancer_idle_timeout(), 20)

    def test_get_nat_gateway_managed_outbound_ip_count(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"nat_gateway_managed_outbound_ip_count": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_nat_gateway_managed_outbound_ip_count(), None)

                # default
        ctx_1_notnull = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"nat_gateway_managed_outbound_ip_count": 2}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1_notnull.get_nat_gateway_managed_outbound_ip_count(), 2)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"nat_gateway_managed_outbound_ip_count": None}),
            self.models,
            DecoratorMode.UPDATE,
        )
        nat_gateway_profile = self.models.nat_gateway_models.ManagedClusterNATGatewayProfile(
            managed_outbound_ip_profile=self.models.nat_gateway_models.ManagedClusterManagedOutboundIPProfile(count=10)
        )
        network_profile = self.models.ContainerServiceNetworkProfile(nat_gateway_profile=nat_gateway_profile)
        mc = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile,
        )
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_nat_gateway_managed_outbound_ip_count(), None)

        ctx_2_notnull = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"nat_gateway_managed_outbound_ip_count": 15}),
            self.models,
            DecoratorMode.UPDATE,
        )
        nat_gateway_profile = self.models.nat_gateway_models.ManagedClusterNATGatewayProfile(
            managed_outbound_ip_profile=self.models.nat_gateway_models.ManagedClusterManagedOutboundIPProfile(count=10)
        )
        network_profile = self.models.ContainerServiceNetworkProfile(nat_gateway_profile=nat_gateway_profile)
        mc = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile,
        )
        ctx_2_notnull.attach_mc(mc)
        self.assertEqual(ctx_2_notnull.get_nat_gateway_managed_outbound_ip_count(), 15)

    def test_get_nat_gateway_idle_timeout(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"nat_gateway_idle_timeout": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_nat_gateway_idle_timeout(), None)
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"nat_gateway_idle_timeout": None}),
            self.models,
            DecoratorMode.UPDATE,
        )
        nat_gateway_profile = self.models.nat_gateway_models.ManagedClusterNATGatewayProfile(
            idle_timeout_in_minutes=20,
        )
        network_profile = self.models.ContainerServiceNetworkProfile(nat_gateway_profile=nat_gateway_profile)
        mc = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile,
        )
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_nat_gateway_idle_timeout(), None)

    def test_get_enable_app_routing_istio(self):
        # default value
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_app_routing_istio(), False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_app_routing_istio": True}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_enable_app_routing_istio(), True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_app_routing_istio": False}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_enable_app_routing_istio(), False)

        # update value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_app_routing_istio": True}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_4.get_enable_app_routing_istio(), True)

    def test_get_disable_app_routing_istio(self):
        # default value
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_app_routing_istio(), False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_app_routing_istio": True}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_disable_app_routing_istio(), True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_app_routing_istio": False}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_3.get_disable_app_routing_istio(), False)

    def test_get_enable_gateway_api(self):
        # default value
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        gateway_api_1 = ctx_1.get_enable_gateway_api()
        self.assertEqual(gateway_api_1, False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_gateway_api": True}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        gateway_api_2 = ctx_2.get_enable_gateway_api()
        self.assertEqual(gateway_api_2, True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_gateway_api": False}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        gateway_api_3 = ctx_3.get_enable_gateway_api()
        self.assertEqual(gateway_api_3, False)

    def test_get_disable_gateway_api(self):
        # default value
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        disable_gateway_api_1 = ctx_1.get_disable_gateway_api()
        self.assertEqual(disable_gateway_api_1, False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_gateway_api": True}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        disable_gateway_api_2 = ctx_2.get_disable_gateway_api()
        self.assertEqual(disable_gateway_api_2, True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_gateway_api": False}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        disable_gateway_api_3 = ctx_3.get_disable_gateway_api()
        self.assertEqual(disable_gateway_api_3, False)

    def test_get_outbound_type(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_1.agentpool_context = mock.MagicMock()
        ctx_1.agentpool_context.get_vnet_subnet_id.return_value = None
        self.assertEqual(ctx_1._get_outbound_type(read_only=True), None)
        self.assertEqual(ctx_1.get_outbound_type(), CONST_OUTBOUND_TYPE_LOAD_BALANCER) # auto-fill
        network_profile_1 = self.models.ContainerServiceNetworkProfile(outbound_type="test_outbound_type")
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_outbound_type(), "test_outbound_type")

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
                    "load_balancer_sku": "basic",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        ctx_2.agentpool_context = mock.MagicMock()
        ctx_2.agentpool_context.get_vnet_subnet_id.return_value = None
        # fail on invalid load_balancer_sku (basic) when outbound_type is CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_outbound_type()

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_3 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_3.attach_agentpool_context(agentpool_ctx_3)
        # fail on vnet_subnet_id not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_outbound_type()

        # invalid parameter
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
                    "vnet_subnet_id": "test_vnet_subnet_id",
                    "load_balancer_managed_outbound_ip_count": 10,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_4 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_4.attach_agentpool_context(agentpool_ctx_4)
        # fail on mutually exclusive outbound_type and managed_outbound_ip_count/outbound_ips/outbound_ip_prefixes of
        # load balancer
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_4.get_outbound_type()

        # invalid parameter
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
                    "vnet_subnet_id": "test_vnet_subnet_id",
                    "nat_gateway_managed_outbound_ip_count": 10
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_5 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_5.attach_agentpool_context(agentpool_ctx_5)
        # fail on mutually exclusive outbound_type and managed_outbound_ip_count/outbound_ips/outbound_ip_prefixes of
        # load balancer
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_5.get_outbound_type()

        # invalid parameter
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
                    "vnet_subnet_id": "test_vnet_subnet_id",
                    "load_balancer_managed_outbound_ipv6_count": 10,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_6 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_6.attach_agentpool_context(agentpool_ctx_6)
        # fail on mutually exclusive outbound_type and managed_outbound_ipv6_count on
        # load balancer
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_6.get_outbound_type()
        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
                    "vnet_subnet_id": "test_vnet_subnet_id",
                    "nat_gateway_managed_outbound_ip_count": 10,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_7 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_7.attach_agentpool_context(agentpool_ctx_7)
        # fail on mutually exclusive outbound_type and nat_gateway_managed_outbound_ip_count on
        # nat gateway
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_7.get_outbound_type()
        
        network_profile_1 = self.models.ContainerServiceNetworkProfile(outbound_type="test_outbound_type")
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        # existing value should not be validated
        ctx_8 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_8.agentpool_context = mock.MagicMock()
        ctx_8.agentpool_context.get_vnet_subnet_id.return_value = None
        ctx_8.attach_mc(mc)
        existingOutboundType = ctx_8.get_outbound_type()
        self.assertEqual(existingOutboundType, "test_outbound_type")

        network_profile_1 = self.models.ContainerServiceNetworkProfile(outbound_type=CONST_OUTBOUND_TYPE_MANAGED_NAT_GATEWAY)
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        ctx_9 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "outbound_type": CONST_OUTBOUND_TYPE_MANAGED_NAT_GATEWAY,
                    "vnet_subnet_id": "test_vnet_subnet_id"
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        agentpool_ctx_9 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.UPDATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_9.attach_agentpool_context(agentpool_ctx_9)
        ctx_9.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            ctx_9.get_outbound_type()
        
        ctx_10 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"sku": "automatic", "outbound_type": "loadBalancer"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_10.agentpool_context = mock.MagicMock()
        ctx_10.agentpool_context.get_vnet_subnet_id.return_value = None
        outbound_type_10 = ctx_10.get_outbound_type()
        expect_outbound_type_10 = CONST_OUTBOUND_TYPE_MANAGED_NAT_GATEWAY
        self.assertEqual(outbound_type_10,expect_outbound_type_10)

        ctx_11 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"outbound_type": "loadBalancer"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_11.agentpool_context = mock.MagicMock()
        ctx_11.agentpool_context.get_vnet_subnet_id.return_value = None
        outbound_type_11 = ctx_11.get_outbound_type()
        expect_outbound_type_11 = CONST_OUTBOUND_TYPE_LOAD_BALANCER
        self.assertEqual(outbound_type_11,expect_outbound_type_11)

        ctx_12 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"sku": "automatic", "vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_12.agentpool_context = mock.MagicMock()
        ctx_12.agentpool_context.get_vnet_subnet_id.return_value = "test_vnet_subnet_id"
        outbound_type_12 = ctx_12.get_outbound_type()
        expect_outbound_type_12 = CONST_OUTBOUND_TYPE_LOAD_BALANCER
        self.assertEqual(outbound_type_12,expect_outbound_type_12)

        ctx_13 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"sku": "automatic"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_13.agentpool_context = mock.MagicMock()
        ctx_13.agentpool_context.get_vnet_subnet_id.return_value = None
        outbound_type_13 = ctx_13._get_outbound_type()
        expect_outbound_type_13 = CONST_OUTBOUND_TYPE_MANAGED_NAT_GATEWAY
        self.assertEqual(outbound_type_13,expect_outbound_type_13)

        network_profile_14 = self.models.ContainerServiceNetworkProfile(
            outbound_type=CONST_OUTBOUND_TYPE_LOAD_BALANCER
        )
        mc_14 = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile_14,
            sku=self.models.ManagedClusterSKU(name="Automatic"),
        )
        ctx_14 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_14.agentpool_context = mock.MagicMock()
        ctx_14.agentpool_context.get_vnet_subnet_id.return_value = None
        ctx_14.attach_mc(mc_14)
        self.assertEqual(ctx_14.get_outbound_type(), CONST_OUTBOUND_TYPE_LOAD_BALANCER)

        network_profile_14_0 = self.models.ContainerServiceNetworkProfile(
            outbound_type=CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY
        )
        mc_14_0 = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile_14_0,
            sku=self.models.ManagedClusterSKU(name="Base"),
        )
        ctx_14_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"sku": "base"}),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_14_0.agentpool_context = mock.MagicMock()
        ctx_14_0.agentpool_context.get_vnet_subnet_id.return_value = None
        ctx_14_0.attach_mc(mc_14_0)
        self.assertEqual(ctx_14_0.get_outbound_type(), CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY)

        hosted_system_profile_existing_byo = self.models.ManagedClusterHostedSystemProfile()
        hosted_system_profile_existing_byo.system_node_subnet_id = (
            "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/sys"
        )
        hosted_system_profile_existing_byo.node_subnet_id = (
            "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/node"
        )
        mc_existing_byo = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile_14,
            sku=self.models.ManagedClusterSKU(name="Automatic"),
            hosted_system_profile=hosted_system_profile_existing_byo,
        )
        for outbound_type in [
            CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
            CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY,
        ]:
            ctx_existing_byo = AKSManagedClusterContext(
                self.cmd,
                AKSManagedClusterParamDict({"outbound_type": outbound_type}),
                self.models,
                DecoratorMode.UPDATE,
            )
            ctx_existing_byo.agentpool_context = mock.MagicMock()
            ctx_existing_byo.agentpool_context.get_vnet_subnet_id.return_value = None
            ctx_existing_byo.attach_mc(mc_existing_byo)
            self.assertEqual(ctx_existing_byo.get_outbound_type(), outbound_type)

        ctx_14_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "sku": "automatic",
                "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_14_1.agentpool_context = mock.MagicMock()
        ctx_14_1.agentpool_context.get_vnet_subnet_id.return_value = None
        with self.assertRaisesRegex(
            RequiredArgumentMissingError,
            "Automatic cluster using Managed System Pool BYO VNet",
        ):
            ctx_14_1.get_outbound_type()

        ctx_14_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "sku": "automatic",
                "outbound_type": CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_14_2.agentpool_context = mock.MagicMock()
        ctx_14_2.agentpool_context.get_vnet_subnet_id.return_value = None
        with self.assertRaisesRegex(
            RequiredArgumentMissingError,
            "Automatic cluster using Managed System Pool BYO VNet",
        ):
            ctx_14_2.get_outbound_type()

        byo_params = {
            "sku": "automatic",
            "system_node_subnet_id": "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/sys",
            "node_subnet_id": "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/node",
            "apiserver_subnet_id": "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/api",
        }
        ctx_15 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({**byo_params, "outbound_type": CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_15.agentpool_context = mock.MagicMock()
        ctx_15.agentpool_context.get_vnet_subnet_id.return_value = None
        self.assertEqual(ctx_15.get_outbound_type(), CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY)

        ctx_16 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({**byo_params, "outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_16.agentpool_context = mock.MagicMock()
        ctx_16.agentpool_context.get_vnet_subnet_id.return_value = None
        self.assertEqual(ctx_16.get_outbound_type(), CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING)

        ctx_17 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({**byo_params, "outbound_type": CONST_OUTBOUND_TYPE_MANAGED_NAT_GATEWAY}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx_17.agentpool_context = mock.MagicMock()
        ctx_17.agentpool_context.get_vnet_subnet_id.return_value = None
        with self.assertRaises(InvalidArgumentValueError):
            ctx_17.get_outbound_type()

        # update to UDR on a BYO VNet cluster (subnet known from agentpool) should succeed
        ctx_18 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {"outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING}
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_18.agentpool_context = mock.MagicMock()
        ctx_18.agentpool_context.get_vnet_subnet_id.return_value = "test_vnet_subnet_id"
        self.assertEqual(
            ctx_18.get_outbound_type(), CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING
        )

        # update to userAssignedNATGateway on a BYO VNet cluster (subnet known from agentpool) should succeed
        ctx_18_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {"outbound_type": CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY}
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_18_1.agentpool_context = mock.MagicMock()
        ctx_18_1.agentpool_context.get_vnet_subnet_id.return_value = "test_vnet_subnet_id"
        self.assertEqual(
            ctx_18_1.get_outbound_type(), CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY
        )

        # update to UDR on a managed VNet cluster (no subnet) should fail with a clear error,
        # not ask for --vnet-subnet-id (which is not registered for 'aks update')
        ctx_19 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {"outbound_type": CONST_OUTBOUND_TYPE_USER_DEFINED_ROUTING}
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_19.agentpool_context = mock.MagicMock()
        ctx_19.agentpool_context.get_vnet_subnet_id.return_value = None
        with self.assertRaisesRegex(
            InvalidArgumentValueError,
            "only supported for clusters using a custom",
        ):
            ctx_19.get_outbound_type()

        # update to userAssignedNATGateway on a managed VNet cluster (no subnet) should fail with a clear error
        ctx_20 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {"outbound_type": CONST_OUTBOUND_TYPE_USER_ASSIGNED_NAT_GATEWAY}
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_20.agentpool_context = mock.MagicMock()
        ctx_20.agentpool_context.get_vnet_subnet_id.return_value = None
        with self.assertRaisesRegex(
            InvalidArgumentValueError,
            "only supported for clusters using a custom",
        ):
            ctx_20.get_outbound_type()

    def test_get_network_plugin_mode(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_plugin_mode": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_network_plugin_mode(), None)
        network_profile_1 = self.models.ContainerServiceNetworkProfile(network_plugin_mode="test_network_plugin_mode")
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_network_plugin_mode(), "test_network_plugin_mode")

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "pod_cidr": "test_pod_cidr",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # empty on network_plugin not specified
        self.assertEqual(ctx_2.get_network_plugin_mode(), None)

        # custom
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "pod_cidr": "test_pod_cidr",
                    "network_plugin": "azure",
                    "network_plugin_mode": "overlay",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_network_plugin_mode(), "overlay")

    def test_get_network_plugin(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_plugin": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_network_plugin(), None)
        network_profile_1 = self.models.ContainerServiceNetworkProfile(network_plugin="test_network_plugin")
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_network_plugin(), "test_network_plugin")

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "pod_cidr": "test_pod_cidr",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_2.get_network_plugin())

        # custom
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "pod_cidr": "test_pod_cidr",
                    "network_plugin": "azure"
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )

        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_3.get_network_plugin(), "azure")

        # test update returns azure
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_plugin": "azure",
                    "network_plugin_mode": "overlay"
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )

        self.assertEqual(ctx_4.get_network_plugin(), "azure")

        # test update returns the value already on the mc
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_plugin": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        network_profile_5 = self.models.ContainerServiceNetworkProfile(network_plugin="azure")
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_5)
        ctx_5.attach_mc(mc)
        self.assertEqual(ctx_5.get_network_plugin(), "azure")

        # test update from kubenet -> overlay
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_plugin": "azure",
                    "network_plugin_mode": "overlay",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        network_profile_6 = self.models.ContainerServiceNetworkProfile(network_plugin="kubenet", pod_cidr="100.112.0.0/12")
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_6)
        ctx_6.attach_mc(mc)
        self.assertEqual(ctx_6.get_network_plugin(), "azure")

    def test_mc_get_network_dataplane(self):
        # Default, not set.
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_network_dataplane(), None)

        # Set to cilium.
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_dataplane": "cilium",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_network_dataplane(), "cilium")

        # Set to azure.
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_dataplane": "azure",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_network_dataplane(), "azure")

    def test_get_pod_cidrs(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"pod_cidrs": None}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_pod_cidrs(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(pod_cidrs=["test_pod_cidrs"]),
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_pod_cidrs(),
            ["test_pod_cidrs"],
        )

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"pod_cidrs": ""}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_pod_cidrs(), [])

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"pod_cidrs": "10.244.0.0/16,2001:abcd::/64"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_pod_cidrs(), ["10.244.0.0/16", "2001:abcd::/64"])

    def test_get_service_cidrs(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"service_cidrs": None}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_service_cidrs(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(service_cidrs=["test_service_cidrs"]),
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_service_cidrs(),
            ["test_service_cidrs"],
        )

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"service_cidrs": ""}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_service_cidrs(), [])

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"service_cidrs": "10.244.0.0/16,2001:abcd::/64"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_service_cidrs(), ["10.244.0.0/16", "2001:abcd::/64"])

    def test_get_ip_families(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"ip_families": None}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_ip_families(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(ip_families=["test_ip_families"]),
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_ip_families(),
            ["test_ip_families"],
        )

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"ip_families": ""}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_ip_families(), [])

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"ip_families": "IPv4,IPv6"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )

        # test update
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"ip_families": "IPv4,IPv6"}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )

        self.assertEqual(ctx_3.get_ip_families(), ["IPv4", "IPv6"])

    def test_get_pod_cidr_and_service_cidr_and_dns_service_ip_and_docker_bridge_address_and_network_policy(
        self,
    ):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "pod_cidr": None,
                    "service_cidr": None,
                    "dns_service_ip": None,
                    "network_policy": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(
            ctx_1.get_pod_cidr_and_service_cidr_and_dns_service_ip_and_docker_bridge_address_and_network_policy(),
            (None, None, None, None, None),
        )
        network_profile_1 = self.models.ContainerServiceNetworkProfile(
            pod_cidr="test_pod_cidr",
            service_cidr="test_service_cidr",
            dns_service_ip="test_dns_service_ip",
        )
        mc = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_pod_cidr_and_service_cidr_and_dns_service_ip_and_docker_bridge_address_and_network_policy(),
            (
                "test_pod_cidr",
                "test_service_cidr",
                "test_dns_service_ip",
                None,
                None,
            ),
        )

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "pod_cidr": "test_pod_cidr",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on network_plugin not specified
        self.assertEqual(
            ctx_2.get_pod_cidr_and_service_cidr_and_dns_service_ip_and_docker_bridge_address_and_network_policy(),
            (
                "test_pod_cidr",
                None,
                None,
                None,
                None,
            )
        )

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "service_cidr": "test_service_cidr",
                    "dns_service_ip": "test_dns_service_ip",
                    "network_policy": "test_network_policy",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on network_plugin not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_pod_cidr_and_service_cidr_and_dns_service_ip_and_docker_bridge_address_and_network_policy()

        # require network_plugin when netpol is provided
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "network_policy": "test_network_policy",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on network_plugin not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_pod_cidr_and_service_cidr_and_dns_service_ip_and_docker_bridge_address_and_network_policy()

    def test_get_addon_consts(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.CREATE,
        )
        addon_consts = ctx_1.get_addon_consts()
        ground_truth_addon_consts = {
            "ADDONS": ADDONS,
            "CONST_ACC_SGX_QUOTE_HELPER_ENABLED": CONST_ACC_SGX_QUOTE_HELPER_ENABLED,
            "CONST_AZURE_POLICY_ADDON_NAME": CONST_AZURE_POLICY_ADDON_NAME,
            "CONST_CONFCOM_ADDON_NAME": CONST_CONFCOM_ADDON_NAME,
            "CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME": CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME,
            "CONST_INGRESS_APPGW_ADDON_NAME": CONST_INGRESS_APPGW_ADDON_NAME,
            "CONST_INGRESS_APPGW_APPLICATION_GATEWAY_ID": CONST_INGRESS_APPGW_APPLICATION_GATEWAY_ID,
            "CONST_INGRESS_APPGW_APPLICATION_GATEWAY_NAME": CONST_INGRESS_APPGW_APPLICATION_GATEWAY_NAME,
            "CONST_INGRESS_APPGW_SUBNET_CIDR": CONST_INGRESS_APPGW_SUBNET_CIDR,
            "CONST_INGRESS_APPGW_SUBNET_ID": CONST_INGRESS_APPGW_SUBNET_ID,
            "CONST_INGRESS_APPGW_WATCH_NAMESPACE": CONST_INGRESS_APPGW_WATCH_NAMESPACE,
            "CONST_KUBE_DASHBOARD_ADDON_NAME": CONST_KUBE_DASHBOARD_ADDON_NAME,
            "CONST_MONITORING_ADDON_NAME": CONST_MONITORING_ADDON_NAME,
            "CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID": CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID,
            "CONST_OPEN_SERVICE_MESH_ADDON_NAME": CONST_OPEN_SERVICE_MESH_ADDON_NAME,
            "CONST_VIRTUAL_NODE_ADDON_NAME": CONST_VIRTUAL_NODE_ADDON_NAME,
            "CONST_VIRTUAL_NODE_SUBNET_NAME": CONST_VIRTUAL_NODE_SUBNET_NAME,
            "CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME": CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME,
            "CONST_SECRET_ROTATION_ENABLED": CONST_SECRET_ROTATION_ENABLED,
            "CONST_ROTATION_POLL_INTERVAL": CONST_ROTATION_POLL_INTERVAL,
            "CONST_MONITORING_USING_AAD_MSI_AUTH": CONST_MONITORING_USING_AAD_MSI_AUTH,
        }
        self.assertEqual(addon_consts, ground_truth_addon_consts)

    def test_get_enable_addons(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_addons": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_1 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_1.attach_agentpool_context(agentpool_ctx_1)
        self.assertEqual(ctx_1.get_enable_addons(), [])

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_addons": "http_application_routing,monitoring",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_2 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_2.attach_agentpool_context(agentpool_ctx_2)
        self.assertEqual(
            ctx_2.get_enable_addons(),
            ["http_application_routing", "monitoring"],
        )

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_addons": "test_addon_1,test_addon_2",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_3 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_3.attach_agentpool_context(agentpool_ctx_3)
        # fail on invalid enable_addons
        with self.assertRaises(InvalidArgumentValueError):
            ctx_3.get_enable_addons()

        # invalid parameter
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_addons": "test_addon_1,test_addon_2,test_addon_1,test_addon_2",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_4 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_4.attach_agentpool_context(agentpool_ctx_4)
        # fail on invalid/duplicate enable_addons
        with self.assertRaises(InvalidArgumentValueError):
            ctx_4.get_enable_addons()

        # invalid parameter
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "workspace_resource_id": "/test_workspace_resource_id",
                    "enable_addons": "",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_5 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_5.attach_agentpool_context(agentpool_ctx_5)
        # fail on enable_addons (monitoring) not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_5.get_enable_addons()

        # invalid parameter
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_addons": "virtual-node",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        agentpool_ctx_6 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_6.attach_agentpool_context(agentpool_ctx_6)
        # fail on aci_subnet_name/vnet_subnet_id not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_6.get_enable_addons()

    def test_get_http_proxy_config(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"http_proxy_config": None}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_http_proxy_config(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            http_proxy_config=self.models.ManagedClusterHTTPProxyConfig(http_proxy="test_http_proxy"),
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_http_proxy_config(),
            self.models.ManagedClusterHTTPProxyConfig(http_proxy="test_http_proxy"),
        )

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"http_proxy_config": "fake-path"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        # fail on invalid file path
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_http_proxy_config()

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"http_proxy_config": get_test_data_file_path("invalidconfig.json")}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        # fail on invalid file path
        with self.assertRaises(InvalidArgumentValueError):
            ctx_3.get_http_proxy_config()

    def test_get_workspace_resource_id(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "workspace_resource_id": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1._get_workspace_resource_id(read_only=True), None)
        addon_profiles_1 = {
            CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "test_workspace_resource_id"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        # fail on enable_addons (monitoring) not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_1.get_workspace_resource_id()

        # custom value & dynamic completion
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_addons": "monitoring",
                    "workspace_resource_id": "test_workspace_resource_id/",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_workspace_resource_id(), "/test_workspace_resource_id")

        # dynamic completion
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_addons": "monitoring",
                    "resource_group_name": "test_rg_name",
                    "workspace_resource_id": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        ctx_3.set_intermediate("subscription_id", "test_subscription_id")
        get_resource_groups_client = Mock(check_existence=Mock(return_value=False))
        result = Mock(id="test_workspace_resource_id")
        async_poller = Mock(result=Mock(return_value=result), done=Mock(return_value=True))
        get_resources_client = Mock(begin_create_or_update_by_id=Mock(return_value=async_poller))
        with patch(
            "azure.cli.command_modules.acs.addonconfiguration.get_rg_location",
            return_value="test_location",
        ), patch(
            "azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client",
            return_value=get_resource_groups_client,
        ), patch(
            "azure.cli.command_modules.acs.addonconfiguration.get_resources_client",
            return_value=get_resources_client,
        ):
            self.assertEqual(ctx_3.get_workspace_resource_id(), "/test_workspace_resource_id")
        get_resource_groups_client.check_existence.assert_called_once_with("DefaultResourceGroup-EUS")
        get_resource_groups_client.create_or_update.assert_called_once_with("DefaultResourceGroup-EUS", {"location": "eastus"})
        default_workspace_resource_id = (
            "/subscriptions/{0}/resourceGroups/{1}/providers/Microsoft.OperationalInsights/workspaces/{2}".format(
                "test_subscription_id",
                "DefaultResourceGroup-EUS",
                "DefaultWorkspace-test_subscription_id-EUS",
            )
        )
        # the return values are func_name, args and kwargs
        _, args, _ = get_resources_client.begin_create_or_update_by_id.mock_calls[0]
        # not interested in mocking generic_resource, so we only check the first two args
        self.assertEqual(args[:2], (default_workspace_resource_id, "2015-11-01-preview"))

    def test_get_enable_msi_auth_for_monitoring(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_msi_auth_for_monitoring": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_msi_auth_for_monitoring(), False)
        addon_profiles_1 = {
            CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_msi_auth_for_monitoring(), True)

        # camelCase key (omsAgent) should also be resolved
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_msi_auth_for_monitoring": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        addon_profiles_2 = {
            "omsAgent": self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
            )
        }
        mc_2 = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_2)
        ctx_2.attach_mc(mc_2)
        self.assertEqual(ctx_2.get_enable_msi_auth_for_monitoring(), True)

    def test_get_virtual_node_addon_os_type(self):
        # default
        ctx_1 = AKSManagedClusterContext(self.cmd, AKSManagedClusterParamDict({}), self.models, DecoratorMode.CREATE)
        self.assertEqual(ctx_1.get_virtual_node_addon_os_type(), "Linux")

    def test_get_aci_subnet_name(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aci_subnet_name": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_aci_subnet_name(), None)
        addon_profiles_1 = {
            CONST_VIRTUAL_NODE_ADDON_NAME
            + ctx_1.get_virtual_node_addon_os_type(): self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_VIRTUAL_NODE_SUBNET_NAME: "test_aci_subnet_name"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_aci_subnet_name(), "test_aci_subnet_name")

    def test_get_appgw_name(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "appgw_name": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_appgw_name(), None)
        addon_profiles_1 = {
            CONST_INGRESS_APPGW_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_INGRESS_APPGW_APPLICATION_GATEWAY_NAME: "test_appgw_name"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_appgw_name(), "test_appgw_name")

    def test_get_appgw_subnet_cidr(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "appgw_subnet_cidr": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_appgw_subnet_cidr(), None)
        addon_profiles_1 = {
            CONST_INGRESS_APPGW_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_INGRESS_APPGW_SUBNET_CIDR: "test_appgw_subnet_cidr"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_appgw_subnet_cidr(), "test_appgw_subnet_cidr")

    def test_get_appgw_id(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "appgw_id": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_appgw_id(), None)
        addon_profiles_1 = {
            CONST_INGRESS_APPGW_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_INGRESS_APPGW_APPLICATION_GATEWAY_ID: "test_appgw_id"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_appgw_id(), "test_appgw_id")

    def test_get_appgw_subnet_id(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "appgw_subnet_id": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_appgw_subnet_id(), None)
        addon_profiles_1 = {
            CONST_INGRESS_APPGW_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_INGRESS_APPGW_SUBNET_ID: "test_appgw_subnet_id"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_appgw_subnet_id(), "test_appgw_subnet_id")

    def test_get_appgw_watch_namespace(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "appgw_watch_namespace": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_appgw_watch_namespace(), None)
        addon_profiles_1 = {
            CONST_INGRESS_APPGW_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_INGRESS_APPGW_WATCH_NAMESPACE: "test_appgw_watch_namespace"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_appgw_watch_namespace(), "test_appgw_watch_namespace")

    def test_get_enable_sgxquotehelper(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_sgxquotehelper": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_sgxquotehelper(), False)
        addon_profiles_1 = {
            CONST_CONFCOM_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_ACC_SGX_QUOTE_HELPER_ENABLED: "true"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_sgxquotehelper(), True)

    def test_get_enable_secret_rotation(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_secret_rotation": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_secret_rotation(), False)
        addon_profiles_1 = {
            CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_SECRET_ROTATION_ENABLED: "true"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_secret_rotation(), True)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_secret_rotation": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on azure keyvault secrets provider not enabled
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_enable_secret_rotation()

    def test_get_disable_secret_rotation(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_secret_rotation": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_disable_secret_rotation(), False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_secret_rotation": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on azure keyvault secrets provider not enabled
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_disable_secret_rotation()

    def test_get_rotation_poll_interval(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "rotation_poll_interval": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_rotation_poll_interval(), None)
        addon_profiles_1 = {
            CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_ROTATION_POLL_INTERVAL: "2m"},
            )
        }
        mc = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_rotation_poll_interval(), "2m")

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "rotation_poll_interval": "2m",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on azure keyvault secrets provider not enabled
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_rotation_poll_interval()

    def test_get_enable_aad(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_aad": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_aad(), False)
        aad_profile_1 = self.models.ManagedClusterAADProfile(
            managed=True,
        )
        mc = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_aad(), True)

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_aad": False,
                    "enable_azure_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on enable_aad not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_enable_aad()

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_aad": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        aad_profile_4 = self.models.ManagedClusterAADProfile(
            managed=True,
        )
        mc_4 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_4)
        ctx_4.attach_mc(mc_4)
        # fail on managed aad already enabled
        with self.assertRaises(InvalidArgumentValueError):
            ctx_4.get_enable_aad()

    def test_get_aad_tenant_id(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aad_tenant_id": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1._get_aad_tenant_id(read_only=True), None)
        self.assertEqual(ctx_1.get_aad_tenant_id(), None)
        aad_profile_1 = self.models.ManagedClusterAADProfile(
            tenant_id="test_aad_tenant_id",
        )
        mc = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_aad_tenant_id(), "test_aad_tenant_id")

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aad_tenant_id": "test_aad_tenant_id",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        aad_profile_3 = self.models.ManagedClusterAADProfile(
            managed=False,
        )
        mc_3 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_3)
        ctx_3.attach_mc(mc_3)
        # fail on managed aad not enabled
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(
                ctx_3.get_aad_tenant_id(),
                "test_aad_tenant_id",
            )

    def test_get_aad_admin_group_object_ids(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aad_admin_group_object_ids": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_aad_admin_group_object_ids(), None)
        aad_profile_1 = self.models.ManagedClusterAADProfile(
            admin_group_object_i_ds=["test_aad_admin_group_object_ids"],
        )
        mc = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_aad_admin_group_object_ids(),
            ["test_aad_admin_group_object_ids"],
        )

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aad_admin_group_object_ids": "test_value_1,test_value_2",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(
            ctx_2.get_aad_admin_group_object_ids(),
            ["test_value_1", "test_value_2"],
        )

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aad_admin_group_object_ids": "test_value_1,test_value_2",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        aad_profile_3 = self.models.ManagedClusterAADProfile(
            managed=False,
        )
        mc_3 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_3)
        ctx_3.attach_mc(mc_3)
        # fail on managed aad not enabled
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(
                ctx_3.get_aad_admin_group_object_ids(),
                ["test_value_1", "test_value_2"],
            )

    def test_get_disable_rbac(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_rbac": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_disable_rbac(), None)
        mc = self.models.ManagedCluster(location="test_location", enable_rbac=False)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_disable_rbac(), True)

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_rbac": True,
                    "enable_azure_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive disable_rbac and enable_azure_rbac
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_disable_rbac()

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_rbac": True,
                    "enable_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive disable_rbac and enable_rbac
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_3.get_disable_rbac()

    def test_get_enable_rbac(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_rbac": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_rbac(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            enable_rbac=True,
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_rbac(), True)

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_rbac": True,
                    "disable_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive disable_rbac and enable_rbac
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_enable_rbac()

    def test_get_enable_azure_rbac(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_rbac": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_azure_rbac(), False)
        aad_profile_1 = self.models.ManagedClusterAADProfile(
            managed=True,
            enable_azure_rbac=True,
        )
        mc = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_azure_rbac(), True)

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            DecoratorMode.CREATE,
        )
        aad_profile_2 = self.models.ManagedClusterAADProfile(
            managed=True,
            enable_azure_rbac=True,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            enable_rbac=False,
            aad_profile=aad_profile_2,
        )
        ctx_2.attach_mc(mc_2)
        # fail on mutually exclusive enable_azure_rbac and disable_rbac
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_enable_azure_rbac()

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_rbac": True,
                    "enable_aad": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on enable_aad not specified
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_3.get_enable_azure_rbac()

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        ctx_4.attach_mc(mc_4)
        # fail on managed aad not enabled
        with self.assertRaises(InvalidArgumentValueError):
            ctx_4.get_enable_azure_rbac()

        # custom value
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_rbac": True,
                    "disable_azure_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        aad_profile_5 = self.models.ManagedClusterAADProfile(
            managed=True,
        )
        mc_5 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_5)
        ctx_5.attach_mc(mc_5)
        # fail on mutually exclusive enable_azure_rbac and disable_azure_rbac
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_5.get_enable_azure_rbac()

    def test_get_disable_azure_rbac(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_azure_rbac": False,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_azure_rbac(), False)
        aad_profile_1 = self.models.ManagedClusterAADProfile(
            managed=True,
            enable_azure_rbac=False,
        )
        mc = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_1)
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_disable_azure_rbac(), False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_azure_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        aad_profile_2 = self.models.ManagedClusterAADProfile(
            managed=False,
        )
        mc_2 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_2)
        ctx_2.attach_mc(mc_2)
        # fail on managed aad not enabled
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_2.get_disable_azure_rbac(), True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_rbac": True,
                    "disable_azure_rbac": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        aad_profile_3 = self.models.ManagedClusterAADProfile(
            managed=True,
        )
        mc_3 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_3)
        ctx_3.attach_mc(mc_3)
        # fail on mutually exclusive enable_azure_rbac and disable_azure_rbac
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_3.get_disable_azure_rbac()

    def test_get_api_server_authorized_ip_ranges(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"api_server_authorized_ip_ranges": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(
            ctx_1.get_api_server_authorized_ip_ranges(),
            [],
        )
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile(
            authorized_ip_ranges=["test_mc_api_server_authorized_ip_ranges"]
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile,
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_api_server_authorized_ip_ranges(),
            ["test_mc_api_server_authorized_ip_ranges"],
        )

        # valid parameter with validation
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_sku": "standard",
                    "api_server_authorized_ip_ranges": "test_ip_range_1 , test_ip_range_2",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(
            ctx_2.get_api_server_authorized_ip_ranges(),
            ["test_ip_range_1", "test_ip_range_2"],
        )

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "load_balancer_sku": "basic",
                    "api_server_authorized_ip_ranges": "test_api_server_authorized_ip_ranges",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid load_balancer_sku (basic) when api_server_authorized_ip_ranges is assigned
        with self.assertRaises(InvalidArgumentValueError):
            ctx_3.get_api_server_authorized_ip_ranges()

        # invalid parameter
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "api_server_authorized_ip_ranges": "test_api_server_authorized_ip_ranges",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive enable_private_cluster and api_server_authorized_ip_ranges
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_4.get_api_server_authorized_ip_ranges()

        # default (update mode)
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "api_server_authorized_ip_ranges": None,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_5.get_api_server_authorized_ip_ranges(), None)

        # custom value (update mode)
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "api_server_authorized_ip_ranges": "",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_6.get_api_server_authorized_ip_ranges(), [])

        # custom value (update mode)
        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "api_server_authorized_ip_ranges": "test_api_server_authorized_ip_ranges",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_7 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=True,
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_7,
        )
        ctx_7.attach_mc(mc_7)
        # fail on mutually exclusive api_server_authorized_ip_ranges and private cluster
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_7.get_api_server_authorized_ip_ranges()

    def test_get_fqdn_subdomain(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"fqdn_subdomain": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_fqdn_subdomain(), None)
        mc = self.models.ManagedCluster(location="test_location", fqdn_subdomain="test_mc_fqdn_subdomain")
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_fqdn_subdomain(), "test_mc_fqdn_subdomain")

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "dns_name_prefix": "test_dns_name_prefix",
                    "fqdn_subdomain": "test_fqdn_subdomain",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive dns_name_prefix and fqdn_subdomain
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_fqdn_subdomain()

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "fqdn_subdomain": "test_fqdn_subdomain",
                    "private_dns_zone": "system",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on fqdn_subdomain specified and private_dns_zone equals to CONST_PRIVATE_DNS_ZONE_SYSTEM
        with self.assertRaises(InvalidArgumentValueError):
            ctx_3.get_fqdn_subdomain()

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "fqdn_subdomain": "test_fqdn_subdomain",
                    "private_dns_zone": "test_private_dns_zone",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid private_dns_zone when fqdn_subdomain is specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_4.get_fqdn_subdomain()

    def test_get_enable_private_cluster(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_private_cluster(), False)
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=True,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile,
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_enable_private_cluster(), True)

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "load_balancer_sku": "basic",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid load_balancer_sku (basic) when enable_private_cluster is specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_enable_private_cluster()

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "api_server_authorized_ip_ranges": "test_api_server_authorized_ip_ranges",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive enable_private_cluster and api_server_authorized_ip_ranges
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_3.get_enable_private_cluster()

        # invalid parameter
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": False,
                    "disable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on disable_public_fqdn specified when enable_private_cluster is not specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_4.get_enable_private_cluster()

        # invalid parameter
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": False,
                    "private_dns_zone": "system",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on private_dns_zone specified when enable_private_cluster is not specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_5.get_enable_private_cluster()

        # custom value
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_6 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=False,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_6,
        )
        ctx_6.attach_mc(mc_6)
        # fail on disable_public_fqdn specified when enable_private_cluster is not specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_6.get_enable_private_cluster()

        # custom value
        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_7 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=False,
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_7,
        )
        ctx_7.attach_mc(mc_7)
        # fail on enable_public_fqdn specified when private cluster is not enabled
        with self.assertRaises(InvalidArgumentValueError):
            ctx_7.get_enable_private_cluster()

        # custom value (update mode)
        ctx_8 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "api_server_authorized_ip_ranges": "test_api_server_authorized_ip_ranges",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_8 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=True,
        )
        mc_8 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_8,
        )
        ctx_8.attach_mc(mc_8)
        # fail on mutually exclusive api_server_authorized_ip_ranges and private cluster
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_8.get_enable_private_cluster()

        # update failure
        ctx_9 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_9 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_vnet_integration=False,
        )
        mc_9 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_9,
        )
        ctx_9.attach_mc(mc_9)
        # fail on ArgumentUsageError when trying to enable private cluster without apiserver vnet integration
        with self.assertRaises(ArgumentUsageError):
            ctx_9.get_enable_private_cluster()

        # update succeeded
        ctx_10 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "enable_apiserver_vnet_integration": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_10 = (
            self.models.ManagedClusterAPIServerAccessProfile()
        )
        mc_10 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_10,
        )
        ctx_10.attach_mc(mc_10)
        self.assertEqual(ctx_10.get_enable_private_cluster(), True)

        # update succeeded
        ctx_11 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_11 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_vnet_integration=True,
        )
        mc_11 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_11,
        )
        ctx_11.attach_mc(mc_11)
        self.assertEqual(ctx_11.get_enable_private_cluster(), True)

    def test_get_disable_private_cluster(self):
        # update failure
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_private_cluster": True,
                    "disable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_1 = self.models.ManagedClusterAPIServerAccessProfile()
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_1,
        )
        ctx_1.attach_mc(mc_1)
        # fail on disable_public_fqdn specified when disable_private_cluster is also specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_1.get_disable_private_cluster()

        # update failure
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_private_cluster": True,
                    "enable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_2 = self.models.ManagedClusterAPIServerAccessProfile()
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_2,
        )
        ctx_2.attach_mc(mc_2)
        # fail on disable_public_fqdn specified when disable_private_cluster is also specified
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_disable_private_cluster()

        # update failure
        ctx_9 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_private_cluster": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_9 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_vnet_integration=False,
        )
        mc_9 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_9,
        )
        ctx_9.attach_mc(mc_9)
        # fail on ArgumentUsageError when trying to disable private cluster without apiserver vnet integration
        with self.assertRaises(ArgumentUsageError):
            ctx_9.get_disable_private_cluster()

        # update succeeded
        ctx_10 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_private_cluster": True,
                    "enable_apiserver_vnet_integration": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_10 = (
            self.models.ManagedClusterAPIServerAccessProfile()
        )
        mc_10 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_10,
        )
        ctx_10.attach_mc(mc_10)
        self.assertEqual(ctx_10.get_disable_private_cluster(), True)

        # update succeeded
        ctx_11 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_private_cluster": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_11 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_vnet_integration=True,
        )
        mc_11 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_11,
        )
        ctx_11.attach_mc(mc_11)
        self.assertEqual(ctx_11.get_disable_private_cluster(), True)

    def test_get_disable_public_fqdn(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_public_fqdn": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_disable_public_fqdn(), False)
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster_public_fqdn=False,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile,
        )
        ctx_1.attach_mc(mc)
        # fail on disable_public_fqdn specified when enable_private_cluster is not specified
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_1.get_disable_public_fqdn(), True)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_public_fqdn": True,
                    "enable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on mutually exclusive disable_public_fqdn and enable_public_fqdn
        with self.assertRaises(MutuallyExclusiveArgumentError):
            self.assertEqual(ctx_2.get_disable_public_fqdn(), True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on private cluster not enabled in update mode
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_3.get_disable_public_fqdn(), True)

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_public_fqdn": True,
                    "private_dns_zone": "none",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_4 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=True,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_4,
        )
        ctx_4.attach_mc(mc_4)
        # fail on invalid private_dns_zone (none) when disable_public_fqdn is specified
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_4.get_disable_public_fqdn(), True)

    def test_get_enable_public_fqdn(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_public_fqdn": False,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_enable_public_fqdn(), False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_public_fqdn": True,
                    "enable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on mutually exclusive disable_public_fqdn and enable_public_fqdn
        with self.assertRaises(MutuallyExclusiveArgumentError):
            self.assertEqual(ctx_2.get_enable_public_fqdn(), True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_3 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=False,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_3,
        )
        ctx_3.attach_mc(mc_3)
        # fail on private cluster not enabled in update mode
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_3.get_enable_public_fqdn(), True)

    def test_get_enable_apiserver_vnet_integration(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_0.get_enable_apiserver_vnet_integration())

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_apiserver_vnet_integration(), False)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": False,
                    "enable_private_cluster": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile(
            enable_vnet_integration=True,
            enable_private_cluster=True,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile,
        )
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_enable_apiserver_vnet_integration(), True)

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": True,
                    "enable_private_cluster": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_enable_apiserver_vnet_integration(), True)

        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_5.get_enable_apiserver_vnet_integration()

        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile(
            enable_vnet_integration=True,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile,
        )
        ctx_6.attach_mc(mc)
        self.assertEqual(ctx_6.get_enable_apiserver_vnet_integration(), True)

    def test_get_apiserver_subnet_id(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        agentpool_ctx_0 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_0.attach_agentpool_context(agentpool_ctx_0)
        self.assertIsNone(ctx_0.get_apiserver_subnet_id())

        apiserver_subnet_id = "/subscriptions/fakesub/resourceGroups/fakerg/providers/Microsoft.Network/virtualNetworks/fakevnet/subnets/apiserver"
        vnet_subnet_id = "/subscriptions/fakesub/resourceGroups/fakerg/providers/Microsoft.Network/virtualNetworks/fakevnet/subnets/node"
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": True,
                    "enable_private_cluster": True,
                    "apiserver_subnet_id": apiserver_subnet_id,
                    "vnet_subnet_id": vnet_subnet_id,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        agentpool_ctx_1 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_1.attach_agentpool_context(agentpool_ctx_1)
        self.assertEqual(ctx_1.get_apiserver_subnet_id(), apiserver_subnet_id)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": True,
                    "enable_private_cluster": True,
                    "vnet_subnet_id": vnet_subnet_id,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        agentpool_ctx_2 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": vnet_subnet_id}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_2.attach_agentpool_context(agentpool_ctx_2)
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile()
        api_server_access_profile.subnet_id = apiserver_subnet_id
        mc = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile,
        )
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_apiserver_subnet_id(), apiserver_subnet_id)

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": True,
                    "apiserver_subnet_id": apiserver_subnet_id,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        agentpool_ctx_3 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.UPDATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_3.attach_agentpool_context(agentpool_ctx_3)
        self.assertEqual(ctx_3.get_apiserver_subnet_id(), apiserver_subnet_id)

        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "apiserver_subnet_id": apiserver_subnet_id,
                    "vnet_subnet_id": vnet_subnet_id,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        agentpool_ctx_4 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_4.attach_agentpool_context(agentpool_ctx_4)
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_apiserver_subnet_id()

        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_apiserver_vnet_integration": False,
                    "apiserver_subnet_id": apiserver_subnet_id,
                    "vnet_subnet_id": vnet_subnet_id,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        agentpool_ctx_5 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_5.attach_agentpool_context(agentpool_ctx_5)
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_5.get_apiserver_subnet_id()

        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "apiserver_subnet_id": apiserver_subnet_id,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        agentpool_ctx_6 = AKSAgentPoolContext(
            self.cmd,
            AKSAgentPoolParamDict({"vnet_subnet_id": "test_vnet_subnet_id"}),
            self.models,
            DecoratorMode.CREATE,
            AgentPoolDecoratorMode.MANAGED_CLUSTER,
        )
        ctx_6.attach_agentpool_context(agentpool_ctx_6)
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_6.get_apiserver_subnet_id()

    def test_byo_hosted_system_subnets_validation(self):
        system_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/sys"
        node_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/nod"
        api_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/api"

        # partial trio -> RequiredArgumentMissingError
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "sku": "automatic",
                "system_node_subnet_id": system_subnet,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx.validate_byo_hosted_system_subnets()

        # trio without --sku automatic -> RequiredArgumentMissingError
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "sku": "base",
                "system_node_subnet_id": system_subnet,
                "node_subnet_id": node_subnet,
                "apiserver_subnet_id": api_subnet,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx.validate_byo_hosted_system_subnets()

        # happy path: full trio + automatic
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "sku": "automatic",
                "system_node_subnet_id": system_subnet,
                "node_subnet_id": node_subnet,
                "apiserver_subnet_id": api_subnet,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx.validate_byo_hosted_system_subnets()
        self.assertEqual(ctx.get_system_node_subnet_id(), system_subnet)
        self.assertEqual(ctx.get_node_subnet_id(), node_subnet)
        self.assertTrue(ctx.get_enable_hosted_system())  # BYO trio implies enable_hosted_system

        # --enable-hosted-system without --sku automatic -> RequiredArgumentMissingError
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "sku": "base",
                "enable_hosted_system": True,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx.validate_byo_hosted_system_subnets()

        # happy path: --enable-hosted-system alone on automatic
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "sku": "automatic",
                "enable_hosted_system": True,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        ctx.validate_byo_hosted_system_subnets()
        self.assertTrue(ctx.get_enable_hosted_system())

    def test_get_private_dns_zone(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "private_dns_zone": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_private_dns_zone(), None)
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile(
            private_dns_zone="test_private_dns_zone",
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile,
        )
        ctx_1.attach_mc(mc)
        # fail on private_dns_zone specified when enable_private_cluster is not specified
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_1.get_private_dns_zone(), "test_private_dns_zone")

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "private_dns_zone": "test_private_dns_zone",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid private_dns_zone
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_2.get_private_dns_zone(), "test_private_dns_zone")

        # invalid parameter
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_private_cluster": True,
                    "private_dns_zone": CONST_PRIVATE_DNS_ZONE_SYSTEM,
                    "fqdn_subdomain": "test_fqdn_subdomain",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid private_dns_zone when fqdn_subdomain is specified
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_3.get_private_dns_zone(), CONST_PRIVATE_DNS_ZONE_SYSTEM)

        # custom value
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_public_fqdn": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        api_server_access_profile_4 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=True,
            private_dns_zone=CONST_PRIVATE_DNS_ZONE_NONE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_4,
        )
        ctx_4.attach_mc(mc_4)
        # fail on invalid private_dns_zone (none) when disable_public_fqdn is specified
        with self.assertRaises(InvalidArgumentValueError):
            self.assertEqual(ctx_4.get_private_dns_zone(), CONST_PRIVATE_DNS_ZONE_NONE)

    def test_get_user_assignd_identity_from_mc(self):
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        user_assigned_identity_1 = {
            "test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        identity_1 = self.models.ManagedClusterIdentity(
            type="UserAssigned",
            user_assigned_identities=user_assigned_identity_1,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_1,
        )
        ctx_1.attach_mc(mc_1)
        self.assertEqual(ctx_1.get_user_assignd_identity_from_mc(), "test_assign_identity")

    def test_get_assign_kubelet_identity(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "assign_identity": "test_assign_identity",
                    "assign_kubelet_identity": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_assign_kubelet_identity(), None)
        identity_profile = {
            "kubeletidentity": self.models.UserAssignedIdentity(
                resource_id="test_assign_kubelet_identity",
            )
        }
        mc = self.models.ManagedCluster(
            location="test_location",
            identity_profile=identity_profile,
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_assign_kubelet_identity(), "test_assign_kubelet_identity")

        # invalid parameter
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "assign_identity": None,
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on assign_identity not specified
        with self.assertRaises(RequiredArgumentMissingError):
            self.assertEqual(
                ctx_2.get_assign_kubelet_identity(),
                "test_assign_kubelet_identity",
            )

        # update
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "assign_identity": None,
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        user_assigned_identity_3 = {
            "test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        identity_3 = self.models.ManagedClusterIdentity(
            type="UserAssigned",
            user_assigned_identities=user_assigned_identity_3,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_3,
        )
        ctx_3.attach_mc(mc_3)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=True,
        ):
            self.assertEqual(
                ctx_3.get_assign_kubelet_identity(),
                "test_assign_kubelet_identity",
            )

        # update
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "assign_identity": None,
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on assign_identity not specified and not existed in mc
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=True,
        ), self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_assign_kubelet_identity()

        # update
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "assign_identity": None,
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on no confirm
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=False,
        ), self.assertRaises(DecoratorEarlyExitException):
            ctx_5.get_assign_kubelet_identity()

    def test_get_auto_upgrade_channel(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "auto_upgrade_channel": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_auto_upgrade_channel(), None)
        auto_upgrade_profile = self.models.ManagedClusterAutoUpgradeProfile(upgrade_channel="test_auto_upgrade_channel")
        mc = self.models.ManagedCluster(
            location="test_location",
            auto_upgrade_profile=auto_upgrade_profile,
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_auto_upgrade_channel(), "test_auto_upgrade_channel")

    def test_get_cluster_autoscaler_profile(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "cluster_autoscaler_profile": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_cluster_autoscaler_profile(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            auto_scaler_profile="test_cluster_autoscaler_profile",
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(
            ctx_1.get_cluster_autoscaler_profile(),
            "test_cluster_autoscaler_profile",
        )

        # custom value (update mode)
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "cluster_autoscaler_profile": {
                        "scan-interval": "30s",
                        "expander": "least-waste",
                    },
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        auto_scaler_profile_2 = self.models.ManagedClusterPropertiesAutoScalerProfile(
            scan_interval="10s",
            expander="random",
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            auto_scaler_profile=auto_scaler_profile_2,
        )
        ctx_2.attach_mc(mc_2)
        self.assertEqual(
            ctx_2._get_cluster_autoscaler_profile(read_only=True),
            {
                "scan-interval": "30s",
                "expander": "least-waste",
            },
        )
        print(ctx_2.get_cluster_autoscaler_profile())
        self.assertEqual(
            ctx_2.get_cluster_autoscaler_profile(),
            {
                "scan-interval": "30s",
                "expander": "least-waste",
            },
        )

    def test_get_disable_local_accounts(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_local_accounts": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_disable_local_accounts(), False)
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            disable_local_accounts=True,
        )
        ctx_1.attach_mc(mc_1)
        self.assertEqual(ctx_1.get_disable_local_accounts(), True)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_local_accounts": True, "enable_local_accounts": True}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_disable_local_accounts(), True)

        # custom value
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_local_accounts": True, "enable_local_accounts": True}),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on mutually exclusive disable_local_accounts and enable_local_accounts
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_3.get_disable_local_accounts()
        
        # automatic cluster needs to enable the disable_local_accounts
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"sku": "automatic"}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_4.get_disable_local_accounts(), True)

    def test_get_enable_local_accounts(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_local_accounts": False}),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_enable_local_accounts(), False)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_local_accounts": True, "disable_local_accounts": True}),
            self.models,
            DecoratorMode.UPDATE,
        )
        # fail on mutually exclusive disable_local_accounts and enable_local_accounts
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_enable_local_accounts()

    def test_get_edge_zone(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "edge_zone": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_edge_zone(), None)
        extended_location = self.models.ExtendedLocation(
            name="test_edge_zone",
            type=self.models.ExtendedLocationTypes.EDGE_ZONE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            extended_location=extended_location,
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_edge_zone(), "test_edge_zone")

    def test_get_node_resource_group(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"node_resource_group": None}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_node_resource_group(), None)
        mc = self.models.ManagedCluster(
            location="test_location",
            node_resource_group="test_node_resource_group",
        )
        ctx_1.attach_mc(mc)
        self.assertEqual(ctx_1.get_node_resource_group(), "test_node_resource_group")

    def test_get_enable_run_command(self):
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_run_command": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_run_command(), False)
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=False
            )
        )
        ctx_1.attach_mc(mc_1)
        self.assertEqual(ctx_1.get_enable_run_command(), True)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_run_command": True, "disable_run_command": True}),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on mutually exclusive enable_run_command and disable_run_command
        with self.assertRaises(MutuallyExclusiveArgumentError):
            self.assertEqual(ctx_2.get_enable_run_command(), True)

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_run_command": True}),
            self.models,
            DecoratorMode.UPDATE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=True
            )
        )
        ctx_3.attach_mc(mc_3)
        self.assertEqual(ctx_3.get_enable_run_command(), True)

    def test_get_disable_run_command(self):
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_run_command": False}),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_run_command(), False)
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=True
            )
        )
        ctx_1.attach_mc(mc_1)
        self.assertEqual(ctx_1.get_disable_run_command(), False)

    def test_get_defender_config(self):
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_defender": True,
                    "defender_config": get_test_data_file_path(
                        "defenderconfig.json"
                    ),
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        defender_config_1 = ctx_1.get_defender_config()
        ground_truth_defender_config_1 = self.models.ManagedClusterSecurityProfileDefender(
            log_analytics_workspace_resource_id="test_workspace_resource_id",
            security_monitoring=self.models.ManagedClusterSecurityProfileDefenderSecurityMonitoring(
                enabled=True
            ),
        )
        self.assertEqual(defender_config_1, ground_truth_defender_config_1)

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {"enable_defender": True, "defender_config": "fake-path"}
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        # fail on invalid file path
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_defender_config()

        # custom
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_defender": True}),
            self.models,
            DecoratorMode.UPDATE,
        )
        defender_config_3 = ctx_3.get_defender_config()
        ground_truth_defender_config_3 = self.models.ManagedClusterSecurityProfileDefender(
            security_monitoring=self.models.ManagedClusterSecurityProfileDefenderSecurityMonitoring(
                enabled=False,
            ),
        )
        self.assertEqual(defender_config_3, ground_truth_defender_config_3)

        # custom
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_defender": True}),
            self.models,
            DecoratorMode.UPDATE,
        )
        ctx_4.set_intermediate("subscription_id", "test_subscription_id")
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_default_log_analytics_workspace_for_monitoring",
            return_value="test_workspace_resource_id",
        ):
            defender_config_4 = ctx_4.get_defender_config()
        ground_truth_defender_config_4 = self.models.ManagedClusterSecurityProfileDefender(
            log_analytics_workspace_resource_id="test_workspace_resource_id",
            security_monitoring=self.models.ManagedClusterSecurityProfileDefenderSecurityMonitoring(
                enabled=True,
            ),
        )
        self.assertEqual(defender_config_4, ground_truth_defender_config_4)

    def test_get_workload_identity_profile__create_no_set(self):
        ctx = AKSManagedClusterContext(
            self.cmd, AKSManagedClusterParamDict({}), self.models, decorator_mode=DecoratorMode.CREATE
        )
        self.assertIsNone(ctx.get_workload_identity_profile())

    def test_get_workload_identity_profile__create_enable_without_oidc_issuer(self):
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_workload_identity": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx.get_workload_identity_profile()

    def test_get_workload_identity_profile__create_enable_with_oidc_issuer(self):
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_oidc_issuer": True,
                    "enable_workload_identity": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        profile = ctx.get_workload_identity_profile()
        self.assertTrue(profile.enabled)

    def test_get_workload_identity_profile__update_not_set(self):
        ctx = AKSManagedClusterContext(
            self.cmd, AKSManagedClusterParamDict({}), self.models, decorator_mode=DecoratorMode.UPDATE
        )
        ctx.attach_mc(self.models.ManagedCluster(location="test_location"))
        self.assertIsNone(ctx.get_workload_identity_profile())

    def test_get_workload_identity_profile__update_with_enable_and_disable(self):
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_workload_identity": True,
                    "disable_workload_identity": True,
                }
            ),
            self.models, decorator_mode=DecoratorMode.UPDATE
        )
        ctx.attach_mc(self.models.ManagedCluster(location="test_location"))
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx.get_workload_identity_profile()

    def test_get_workload_identity_profile__update_with_enable_without_oidc_issuer(self):
        ctx = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_workload_identity": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        ctx.attach_mc(self.models.ManagedCluster(location="test_location"))
        with self.assertRaises(RequiredArgumentMissingError):
            ctx.get_workload_identity_profile()

    def test_get_workload_identity_profile__update_with_enable(self):
        for previous_enablement_status in [
            None,  # preivous not set
            True,  # previous set to enabled=true
            False,  # previous set to enabled=false
        ]:
            ctx = AKSManagedClusterContext(
                self.cmd,
                AKSManagedClusterParamDict(
                    {
                        "enable_workload_identity": True,
                    }
                ),
                self.models,
                decorator_mode=DecoratorMode.UPDATE,
            )
            mc = self.models.ManagedCluster(location="test_location")
            mc.oidc_issuer_profile = self.models.ManagedClusterOIDCIssuerProfile(enabled=True)
            if previous_enablement_status is None:
                mc.security_profile = None
            else:
                mc.security_profile = self.models.ManagedClusterSecurityProfile(
                    workload_identity=self.models.ManagedClusterSecurityProfileWorkloadIdentity(
                        enabled=previous_enablement_status
                    )
                )
            ctx.attach_mc(mc)
            profile = ctx.get_workload_identity_profile()
            self.assertTrue(profile.enabled)

    def test_get_workload_identity_profile__update_with_disable(self):
        for previous_enablement_status in [
            None,  # preivous not set
            True,  # previous set to enabled=true
            False,  # previous set to enabled=false
        ]:
            ctx = AKSManagedClusterContext(
                self.cmd,
                AKSManagedClusterParamDict(
                    {
                        "disable_workload_identity": True,
                    }
                ),
                self.models,
                decorator_mode=DecoratorMode.UPDATE,
            )
            mc = self.models.ManagedCluster(location="test_location")
            mc.oidc_issuer_profile = self.models.ManagedClusterOIDCIssuerProfile(enabled=True)
            if previous_enablement_status is None:
                mc.security_profile = None
            else:
                mc.security_profile = self.models.ManagedClusterSecurityProfile(
                    workload_identity=self.models.ManagedClusterSecurityProfileWorkloadIdentity(
                        enabled=previous_enablement_status
                    )
                )
            ctx.attach_mc(mc)
            profile = ctx.get_workload_identity_profile()
            self.assertFalse(profile.enabled)

    def test_get_enable_azure_keyvault_kms(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_0.get_enable_azure_keyvault_kms())

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_azure_keyvault_kms(), False)

        key_id_1 = "https://fakekeyvault.vault.azure.net/secrets/fakekeyname/fakekeyversion"
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.azure_key_vault_kms = self.models.AzureKeyVaultKms(
            enabled=True,
            key_id=key_id_1,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_enable_azure_keyvault_kms(), True)

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.azure_key_vault_kms = self.models.AzureKeyVaultKms(
            enabled=True,
            key_id=key_id_1,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_3.attach_mc(mc)
        self.assertEqual(ctx_3.get_enable_azure_keyvault_kms(), False)

        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_enable_azure_keyvault_kms()

        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "azure_keyvault_kms_key_id": "test_azure_keyvault_kms_key_id",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_5.get_enable_azure_keyvault_kms()

    def test_get_disable_azure_keyvault_kms(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertIsNone(ctx_0.get_enable_azure_keyvault_kms())

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_azure_keyvault_kms": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_azure_keyvault_kms(), True)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_azure_keyvault_kms": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_disable_azure_keyvault_kms(), False)

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": True,
                    "disable_azure_keyvault_kms": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_3.get_disable_azure_keyvault_kms()

    def test_get_azure_keyvault_kms_key_id(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_0.get_azure_keyvault_kms_key_id())

        key_id_1 = "https://fakekeyvault.vault.azure.net/secrets/fakekeyname/fakekeyversion"
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": True,
                    "azure_keyvault_kms_key_id": key_id_1,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_azure_keyvault_kms_key_id(), key_id_1)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": True,
                    "azure_keyvault_kms_key_id": key_id_1,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        key_id_2 = "https://fakekeyvault2.vault.azure.net/secrets/fakekeyname2/fakekeyversion2"
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.azure_key_vault_kms = self.models.AzureKeyVaultKms(
            enabled=True,
            key_id=key_id_2,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_azure_keyvault_kms_key_id(), key_id_2)

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": True,
                    "azure_keyvault_kms_key_id": key_id_1,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.azure_key_vault_kms = self.models.AzureKeyVaultKms(
            enabled=True,
            key_id=key_id_2,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_3.attach_mc(mc)
        self.assertEqual(ctx_3.get_azure_keyvault_kms_key_id(), key_id_1)

        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "azure_keyvault_kms_key_id": key_id_1,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_azure_keyvault_kms_key_id()

        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_keyvault_kms": False,
                    "azure_keyvault_kms_key_id": key_id_1,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_5.get_azure_keyvault_kms_key_id()

    def test_get_azure_keyvault_kms_key_vault_network_access(self):
        key_vault_network_access_1 = "Public"
        key_vault_network_access_2 = "Private"

        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_0.get_azure_keyvault_kms_key_vault_network_access()

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "azure_keyvault_kms_key_vault_network_access": key_vault_network_access_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_1.get_azure_keyvault_kms_key_vault_network_access()

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": False,
                "azure_keyvault_kms_key_vault_network_access": key_vault_network_access_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_2.get_azure_keyvault_kms_key_vault_network_access()

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": key_vault_network_access_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_azure_keyvault_kms_key_vault_network_access(), key_vault_network_access_1)

        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": key_vault_network_access_2,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_azure_keyvault_kms_key_vault_network_access()

        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": key_vault_network_access_2,
                "azure_keyvault_kms_key_vault_resource_id": "fake-resource-id",
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_5.get_azure_keyvault_kms_key_vault_network_access(), key_vault_network_access_2)

        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": key_vault_network_access_2,
                "azure_keyvault_kms_key_vault_resource_id": "fake-resource-id",
            }),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.azure_key_vault_kms = self.models.AzureKeyVaultKms(
            enabled=True,
            key_vault_network_access=key_vault_network_access_1,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_6.attach_mc(mc)
        self.assertEqual(ctx_6.get_azure_keyvault_kms_key_vault_network_access(), key_vault_network_access_2)

    def test_get_azure_keyvault_kms_key_vault_resource_id(self):
        key_vault_resource_id_1 = "/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/providers/Microsoft.KeyVault/vaults/foo"
        key_vault_resource_id_2 = "/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/bar/providers/Microsoft.KeyVault/vaults/bar"

        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_0.get_azure_keyvault_kms_key_vault_resource_id())

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Public",
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_azure_keyvault_kms_key_vault_resource_id(), None)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Public",
                "azure_keyvault_kms_key_vault_resource_id": "",
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_azure_keyvault_kms_key_vault_resource_id(), "")

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Private",
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_azure_keyvault_kms_key_vault_resource_id(), key_vault_resource_id_1)

        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Private",
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.azure_key_vault_kms = self.models.AzureKeyVaultKms(
            enabled=True,
            key_vault_network_access="Private",
            key_vault_resource_id=key_vault_resource_id_2,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_4.attach_mc(mc)
        self.assertEqual(ctx_4.get_azure_keyvault_kms_key_vault_resource_id(), key_vault_resource_id_2)

        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Private",
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id_2,
            }),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.azure_key_vault_kms = self.models.AzureKeyVaultKms(
            enabled=True,
            key_vault_network_access="Private",
            key_vault_resource_id=key_vault_resource_id_1,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_5.attach_mc(mc)
        self.assertEqual(ctx_5.get_azure_keyvault_kms_key_vault_resource_id(), key_vault_resource_id_2)

        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_6.get_azure_keyvault_kms_key_vault_resource_id()

        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": False,
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_7.get_azure_keyvault_kms_key_vault_resource_id()

        # key vault resource id is allowed with "Public" network access
        ctx_8 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Public",
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id_1,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_8.get_azure_keyvault_kms_key_vault_resource_id(), key_vault_resource_id_1)

        # "Private" network access without a key vault resource id is rejected by
        # get_azure_keyvault_kms_key_vault_network_access
        ctx_9 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Private",
                "azure_keyvault_kms_key_vault_resource_id": "",
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_9.get_azure_keyvault_kms_key_vault_resource_id(), "")
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_9.get_azure_keyvault_kms_key_vault_network_access()

        # PMK enabled: key vault resource id is required
        ctx_10 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Public",
                "kms_infrastructure_encryption": "Enabled",
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_10.get_azure_keyvault_kms_key_vault_resource_id()

        # PMK enabled: key vault resource id is allowed with "Public" network access
        ctx_11 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_vault_network_access": "Public",
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id_1,
                "kms_infrastructure_encryption": "Enabled",
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_11.get_azure_keyvault_kms_key_vault_resource_id(), key_vault_resource_id_1)

    def test_get_kms_infrastructure_encryption(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_0.get_kms_infrastructure_encryption())

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"kms_infrastructure_encryption": "Enabled"}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_kms_infrastructure_encryption(), "Enabled")

        # backfill from the existing mc
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"kms_infrastructure_encryption": None}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.kubernetes_resource_object_encryption_profile = (
            self.models.KubernetesResourceObjectEncryptionProfile(infrastructure_encryption="Enabled")
        )
        mc = self.models.ManagedCluster(location="test_location", security_profile=security_profile)
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_kms_infrastructure_encryption(), "Enabled")

        # the value passed by the command takes precedence
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"kms_infrastructure_encryption": "Enabled"}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        ctx_3.attach_mc(self.models.ManagedCluster(location="test_location"))
        self.assertEqual(ctx_3.get_kms_infrastructure_encryption(), "Enabled")

    def test_get_enable_image_cleaner(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_0.get_enable_image_cleaner(), None)

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_image_cleaner": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_image_cleaner(), False)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_image_cleaner": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_enable_image_cleaner(), True)

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_image_cleaner": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_3.get_enable_image_cleaner(), False)

        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_image_cleaner": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_4.get_enable_image_cleaner(), True)

    def test_get_disable_image_cleaner(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_0.get_disable_image_cleaner(), None)

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_image_cleaner": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_image_cleaner(), True)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_image_cleaner": False,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_disable_image_cleaner(), False)

    def test_get_image_cleaner_interval_hours(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_0.get_image_cleaner_interval_hours())


        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_image_cleaner": True,
                    "image_cleaner_interval_hours": 24,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_image_cleaner_interval_hours(), 24)

        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "image_cleaner_interval_hours": 24,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_2.get_image_cleaner_interval_hours()

        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "image_cleaner_interval_hours": 24,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.image_cleaner = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=25,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_3.attach_mc(mc)
        self.assertEqual(ctx_3.get_image_cleaner_interval_hours(), 24)

        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "image_cleaner_interval_hours": 24,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.image_cleaner = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=False,
            interval_hours=25,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        ctx_4.attach_mc(mc)
        with self.assertRaises(RequiredArgumentMissingError):
            ctx_4.get_image_cleaner_interval_hours()

        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_image_cleaner": True,
                    "disable_image_cleaner": True,
                    "image_cleaner_interval_hours": 24,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_5.get_image_cleaner_interval_hours()

    def test_get_blob_driver(self):
        # create with blob driver enabled
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_blob_driver": True,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        ctx_1.attach_mc(mc_1)
        storage_profile_1 = self.models.ManagedClusterStorageProfile(
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(
                enabled=True,
            ),
        )
        self.assertEqual(ctx_1.get_storage_profile(), storage_profile_1)

        # create without blob driver enabled
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        ctx_2.attach_mc(mc_1)
        storage_profile_2 = self.models.ManagedClusterStorageProfile(
            blob_csi_driver=None,
        )
        self.assertEqual(ctx_2.get_storage_profile(), storage_profile_2)

        # update blob driver enabled
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_blob_driver": True,
                "yes": True,
            }),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        ctx_3.attach_mc(mc_1)
        storage_profile_3 = self.models.ManagedClusterStorageProfile(
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(
                enabled=True,
            ),
        )
        self.assertEqual(ctx_3.get_storage_profile(), storage_profile_3)

        # update blob driver disabled
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "disable_blob_driver": True,
                "yes": True,
            }),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        ctx_4.attach_mc(mc_1)
        storage_profile_4 = self.models.ManagedClusterStorageProfile(
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(
                enabled=False,
            ),
        )
        self.assertEqual(ctx_4.get_storage_profile(), storage_profile_4)

    def test_get_storage_profile(self):
        # create
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "disable_disk_driver": True,
            }),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        ctx_1.attach_mc(mc_1)
        ground_truth_storage_profile_1 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=self.models.ManagedClusterStorageProfileDiskCSIDriver(
                enabled=False,
            ),
            file_csi_driver=None,
            snapshot_controller=None,
            blob_csi_driver=None,
        )
        self.assertEqual(ctx_1.get_storage_profile(), ground_truth_storage_profile_1)

        # update
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({
                "enable_file_driver": True,
                "disable_snapshot_controller": True,
                "enable_blob_driver": True,
                "yes": True,
            }),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        storage_profile_2 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=self.models.ManagedClusterStorageProfileDiskCSIDriver(
                enabled=True,
            ),
            file_csi_driver=self.models.ManagedClusterStorageProfileFileCSIDriver(
                enabled=False,
            ),
            snapshot_controller=self.models.ManagedClusterStorageProfileSnapshotController(
                enabled=True,
            ),
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(
                enabled=False,
            ),
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            storage_profile=storage_profile_2,
        )
        ctx_2.attach_mc(mc_2)
        ground_truth_storage_profile_2 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=None,
            file_csi_driver=self.models.ManagedClusterStorageProfileFileCSIDriver(
                enabled=True,
            ),
            snapshot_controller=self.models.ManagedClusterStorageProfileSnapshotController(
                enabled=False,
            ),
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(
                enabled=True,
            ),
        )
        self.assertEqual(ctx_2.get_storage_profile(), ground_truth_storage_profile_2)

    def test_get_yes(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"yes": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_yes(), False)

    def test_get_no_wait(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"no_wait": False}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_no_wait(), False)

    def test_get_aks_custom_headers(self):
        # default
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aks_custom_headers": None,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_aks_custom_headers(), {})

        # custom value
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "aks_custom_headers": "abc=def,xyz=123",
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_aks_custom_headers(), {"abc": "def", "xyz": "123"})
        service_principal_profile_2 = self.models.ManagedClusterServicePrincipalProfile(
            client_id="test_service_principal", secret="test_client_secret"
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=service_principal_profile_2,
        )
        ctx_2.attach_mc(mc)
        self.assertEqual(ctx_2.get_aks_custom_headers(), {"abc": "def", "xyz": "123"})

    def test_get_force_upgrade(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_0.get_force_upgrade(), None)

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_force_upgrade": True}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_force_upgrade(), True)
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"enable_force_upgrade": False}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_force_upgrade(), False)
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_force_upgrade": True}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_3.get_force_upgrade(), False)
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"disable_force_upgrade": False}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_4.get_force_upgrade(), True)

    def test_get_upgrade_override_until(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_0.get_upgrade_override_until(), None)

        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "upgrade_override_until": "2022-11-01T13:00:00Z",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_upgrade_override_until(), "2022-11-01T13:00:00Z")

    def test_handle_enable_disable_asm(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_service_mesh": True,
                    "revision": "asm-1-18"
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode=CONST_AZURE_SERVICE_MESH_MODE_DISABLED,
            istio=self.models.IstioServiceMesh(),
        )
        new_profile, updated = ctx_0._handle_enable_disable_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(new_profile, self.models.ServiceMeshProfile(
            mode="Istio", istio=self.models.IstioServiceMesh(revisions=["asm-1-18"])
        ))

    def test_handle_istio_cni_asm(self):
        # Test set proxy redirection mechanism to CNIChaining
        ctx_cni = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "proxy_redirection_mechanism": "CNIChaining",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                revisions=["asm-1-18"],
                components=self.models.IstioComponents(),
            ),
        )
        new_profile, updated = ctx_cni._handle_istio_cni_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(
            new_profile.istio.components.proxy_redirection_mechanism,
            "CNIChaining",
        )

        # Test set proxy redirection mechanism to InitContainers
        ctx_init = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "proxy_redirection_mechanism": "InitContainers",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                revisions=["asm-1-18"],
                components=self.models.IstioComponents(
                    proxy_redirection_mechanism="CNIChaining"
                ),
            ),
        )
        new_profile, updated = ctx_init._handle_istio_cni_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(
            new_profile.istio.components.proxy_redirection_mechanism,
            "InitContainers",
        )

        # Test error when ASM is not enabled
        ctx_no_asm = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "proxy_redirection_mechanism": "CNIChaining",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        disabled_profile = self.models.ServiceMeshProfile(
            mode="Disabled",
        )
        with self.assertRaises(ArgumentUsageError):
            ctx_no_asm._handle_istio_cni_asm(disabled_profile)

        # Test no-op when proxy_redirection_mechanism is not specified
        ctx_noop = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(revisions=["asm-1-18"]),
        )
        new_profile, updated = ctx_noop._handle_istio_cni_asm(old_profile)
        self.assertEqual(updated, False)

        # Test idempotency: setting same mechanism raises error
        ctx_idempotent_cni = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "proxy_redirection_mechanism": "CNIChaining",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        already_cni_profile = self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                revisions=["asm-1-18"],
                components=self.models.IstioComponents(
                    proxy_redirection_mechanism="CNIChaining"
                ),
            ),
        )
        with self.assertRaises(ArgumentUsageError):
            ctx_idempotent_cni._handle_istio_cni_asm(already_cni_profile)

        # Test idempotency: setting InitContainers when already InitContainers raises error
        ctx_idempotent_init = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "proxy_redirection_mechanism": "InitContainers",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        already_init_profile = self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                revisions=["asm-1-18"],
                components=self.models.IstioComponents(
                    proxy_redirection_mechanism="InitContainers"
                ),
            ),
        )
        with self.assertRaises(ArgumentUsageError):
            ctx_idempotent_init._handle_istio_cni_asm(already_init_profile)

    def test_handle_ingress_gateways_asm(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_service_mesh": True,
                    "enable_ingress_gateway": True,
                    "ingress_gateway_type": "Internal",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode=CONST_AZURE_SERVICE_MESH_MODE_DISABLED,
            istio=self.models.IstioServiceMesh(),
        )
        new_profile, updated = ctx_0._handle_ingress_gateways_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(new_profile, self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                components=self.models.IstioComponents(
                    ingress_gateways=[
                        self.models.IstioIngressGateway(
                            mode="Internal",
                            enabled=True,
                        )
                    ]
                )
            ),
        ))
        # ASM was never enabled on the cluster
        old_profile = self.models.ServiceMeshProfile(
            mode=CONST_AZURE_SERVICE_MESH_MODE_DISABLED,
        )
        new_profile, updated = ctx_0._handle_ingress_gateways_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(new_profile, self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                components=self.models.IstioComponents(
                    ingress_gateways=[
                        self.models.IstioIngressGateway(
                            mode="Internal",
                            enabled=True,
                        )
                    ]
                )
            ),
        ))

    def test_handle_egress_gateways_asm(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_service_mesh": True,
                    "enable_egress_gateway": True,
                    "istio_egressgateway_name": "istio-egress-1",
                    "gateway_configuration_name": "istio-sgc-1",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode=CONST_AZURE_SERVICE_MESH_MODE_DISABLED,
            istio=self.models.IstioServiceMesh(),
        )
        new_profile, updated = ctx_0._handle_egress_gateways_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(new_profile, self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                components=self.models.IstioComponents(
                    egress_gateways=[
                        self.models.IstioEgressGateway(
                            enabled=True,
                            name="istio-egress-1",
                            namespace=CONST_AZURE_SERVICE_MESH_DEFAULT_EGRESS_NAMESPACE,
                            gateway_configuration_name="istio-sgc-1"
                        )
                    ]
                )
            ),
        ))
        # ASM was never enabled on the cluster
        old_profile = self.models.ServiceMeshProfile(
            mode=CONST_AZURE_SERVICE_MESH_MODE_DISABLED,
        )
        new_profile, updated = ctx_0._handle_egress_gateways_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(new_profile, self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                components=self.models.IstioComponents(
                    egress_gateways=[
                        self.models.IstioEgressGateway(
                            enabled=True,
                            name="istio-egress-1",
                            namespace=CONST_AZURE_SERVICE_MESH_DEFAULT_EGRESS_NAMESPACE,
                            gateway_configuration_name="istio-sgc-1"
                        )
                    ]
                )
            ),
        ))

    def test_handle_pluginca_asm(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_service_mesh": True,
                    "key_vault_id": "/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/providers/Microsoft.KeyVault/vaults/foo",
                    "ca_cert_object_name": "my-ca-cert",
                    "ca_key_object_name": "my-ca-key",
                    "root_cert_object_name": "my-root-cert",
                    "cert_chain_object_name": "my-cert-chain",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode=CONST_AZURE_SERVICE_MESH_MODE_DISABLED,
            istio=self.models.IstioServiceMesh(),
        )
        new_profile, updated = ctx_0._handle_pluginca_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(new_profile, self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(
                certificate_authority=self.models.IstioCertificateAuthority(
                    plugin=self.models.IstioPluginCertificateAuthority(
                        key_vault_id="/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/providers/Microsoft.KeyVault/vaults/foo",
                        cert_object_name="my-ca-cert",
                        key_object_name="my-ca-key",
                        root_cert_object_name="my-root-cert",
                        cert_chain_object_name="my-cert-chain",
                    )
                )
            ),
        ))

    def test_handle_upgrade_asm(self):
        ctx_0 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "mesh_upgrade_command": CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_START,
                    "revision": "asm-1-18",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        old_profile = self.models.ServiceMeshProfile(
            mode="Istio", istio=self.models.IstioServiceMesh(revisions=["asm-1-17"])
        )
        new_profile, updated = ctx_0._handle_upgrade_asm(old_profile)
        self.assertEqual(updated, True)
        self.assertEqual(new_profile, self.models.ServiceMeshProfile(
            mode="Istio",
            istio=self.models.IstioServiceMesh(revisions=["asm-1-17", "asm-1-18"]),
        ))

    def test_custom_ca_file_preserves_text_decoding(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(os.path.realpath(directory), "certs.txt")
            with open(path, "wb") as certs:
                certs.write("first\r\n\r\nsecond".encode("utf-16"))
            ctx = AKSManagedClusterContext(
                self.cmd, AKSManagedClusterParamDict({"custom_ca_trust_certificates": path}),
                self.models, DecoratorMode.CREATE,
            )
            self.assertEqual(ctx.get_custom_ca_trust_certificates(), [b"first", b"second"])

    def test_rejects_linked_cluster_input_files(self):
        with tempfile.TemporaryDirectory() as directory:
            link = os.path.join(directory, "link")
            symlink_or_skip(get_test_data_file_path("certs.txt"), link)
            ctx = AKSManagedClusterContext(
                self.cmd, AKSManagedClusterParamDict({"custom_ca_trust_certificates": link}),
                self.models, DecoratorMode.CREATE,
            )
            pool = AKSAgentPoolContext(
                self.cmd, AKSAgentPoolParamDict({"message_of_the_day": link}),
                self.models, DecoratorMode.CREATE, AgentPoolDecoratorMode.MANAGED_CLUSTER,
            )
            for getter in (ctx.get_custom_ca_trust_certificates, pool.get_message_of_the_day):
                with self.subTest(option=getter.__name__), self.assertRaises(InvalidArgumentValueError):
                    getter()

    def test_get_custom_ca_trust_certificates(self):
        # Test with None - should return None
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"custom_ca_trust_certificates": None}),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_custom_ca_trust_certificates(), None)

        # Test with empty string - should raise error
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"custom_ca_trust_certificates": ""}),
            self.models,
            DecoratorMode.CREATE,
        )
        with self.assertRaises(InvalidArgumentValueError):
            ctx_2.get_custom_ca_trust_certificates()

        # Test with valid file path - should return certificates
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"custom_ca_trust_certificates": get_test_data_file_path("certs.txt")}),
            self.models,
            DecoratorMode.CREATE,
        )
        certs = ctx_3.get_custom_ca_trust_certificates()
        self.assertIsNotNone(certs)
        self.assertEqual(len(certs), 2)

        # Test with empty file - should return empty list (for removal)
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({"custom_ca_trust_certificates": get_test_data_file_path("certs_empty.txt")}),
            self.models,
            DecoratorMode.CREATE,
        )
        certs_empty = ctx_4.get_custom_ca_trust_certificates()
        self.assertIsNotNone(certs_empty)
        self.assertEqual(certs_empty, [])

    def test_get_enable_azure_monitor_app_monitoring(self):
        # default value
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_monitor_app_monitoring": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_enable_azure_monitor_app_monitoring(), False)

        # custom value - enabled
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_monitor_app_monitoring": True,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_enable_azure_monitor_app_monitoring(), True)

        # create mode: mc-precedence - getter reads from mc when field is pre-populated
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_monitor_app_monitoring": False,
                }
            ),
            self.models,
            DecoratorMode.CREATE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                app_monitoring=self.models.ManagedClusterAzureMonitorProfileAppMonitoring(
                    auto_instrumentation=self.models.ManagedClusterAzureMonitorProfileAppMonitoringAutoInstrumentation(
                        enabled=True
                    )
                )
            )
        )
        ctx_3.attach_mc(mc_3)
        self.assertEqual(ctx_3.get_enable_azure_monitor_app_monitoring(), True)

    def test_get_disable_azure_monitor_app_monitoring(self):
        # default value
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_azure_monitor_app_monitoring": False,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_1.get_disable_azure_monitor_app_monitoring(), False)

        # custom value - disabled
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_azure_monitor_app_monitoring": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_2.get_disable_azure_monitor_app_monitoring(), True)

    def test_get_enable_disable_azure_monitor_app_monitoring_mutually_exclusive(self):
        # test mutually exclusive - both enabled raises error
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_monitor_app_monitoring": True,
                    "disable_azure_monitor_app_monitoring": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_1.get_enable_azure_monitor_app_monitoring()

        # test mutually exclusive from disable side
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_azure_monitor_app_monitoring": True,
                    "disable_azure_monitor_app_monitoring": True,
                }
            ),
            self.models,
            DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_2.get_disable_azure_monitor_app_monitoring()


class AKSManagedClusterCreateDecoratorTestCase(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def test_init(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        self.assertIsNotNone(dec_1.models)
        self.assertIsNotNone(dec_1.context)
        self.assertIsNotNone(dec_1.agentpool_decorator)
        self.assertIsNotNone(dec_1.agentpool_context)

    def test_ensure_mc(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1._ensure_mc(None)
        mc_1 = self.models.ManagedCluster(location="test_location")
        # fail on inconsistent mc with internal context
        with self.assertRaises(CLIInternalError):
            dec_1._ensure_mc(mc_1)

    def test_remove_restore_defaults_in_mc(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1._remove_defaults_in_mc(None)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1._restore_defaults_in_mc(None)
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1._remove_defaults_in_mc(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_mc_2 = dec_1._restore_defaults_in_mc(dec_mc_1)
        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_init_mc(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "location": "test_location",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec_mc = dec_1.init_mc()
        ground_truth_mc = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc, ground_truth_mc)
        self.assertEqual(dec_mc, dec_1.context.mc)

    def test_set_up_agentpool_profile(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "nodepool_name": "test_np_name",
                "node_vm_size": "Standard_DSx_vy",
                "os_sku": None,
                "snapshot_id": "test_snapshot_id",
                "vnet_subnet_id": "test_vnet_subnet_id",
                "pod_subnet_id": "test_pod_subnet_id",
                "pod_ip_allocation_mode": "DynamicIndividual",
                "enable_node_public_ip": True,
                "node_public_ip_prefix_id": "test_node_public_ip_prefix_id",
                "enable_cluster_autoscaler": True,
                "min_count": 5,
                "max_count": 20,
                "node_count": 10,
                "nodepool_tags": {"k1": "v1"},
                "nodepool_labels": {"k1": "v1", "k2": "v2"},
                "node_osdisk_size": 100,
                "node_osdisk_type": "test_os_disk_type",
                "vm_set_type": None,
                "zones": ["tz1", "tz2"],
                "ppg": "test_ppg_id",
                "max_pods": 50,
                "enable_encryption_at_host": True,
                "enable_ultra_ssd": True,
                "enable_fips_image": True,
                "message_of_the_day": get_test_data_file_path("invalidconfig.json"),
                "kubelet_config": None,
                "linux_os_config": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        mock_snapshot = Mock(
            kubernetes_version="",
            os_sku="snapshot_os_sku",
            os_type=None,
            vm_size="snapshot_vm_size",
        )
        with patch(
            "azure.cli.command_modules.acs.agentpool_decorator.get_snapshot_by_snapshot_id",
            return_value=mock_snapshot,
        ):
            dec_mc_1 = dec_1.set_up_agentpool_profile(mc_1)
        ground_truth_agentpool_profile_1 = self.models.ManagedClusterAgentPoolProfile(
            name="test_np_name",
            orchestrator_version="",
            vm_size="Standard_DSx_vy",
            os_type=CONST_DEFAULT_NODE_OS_TYPE,
            os_sku="snapshot_os_sku",
            creation_data=self.models.CreationData(source_resource_id="test_snapshot_id"),
            vnet_subnet_id="test_vnet_subnet_id",
            pod_subnet_id="test_pod_subnet_id",
            pod_ip_allocation_mode="DynamicIndividual",
            enable_node_public_ip=True,
            node_public_ip_prefix_id="test_node_public_ip_prefix_id",
            enable_auto_scaling=True,
            min_count=5,
            max_count=20,
            count=10,
            node_labels={"k1": "v1", "k2": "v2"},
            tags={"k1": "v1"},
            node_taints=[],
            os_disk_size_gb=100,
            os_disk_type="test_os_disk_type",
            upgrade_settings=self.models.AgentPoolUpgradeSettings(),
            type=CONST_VIRTUAL_MACHINE_SCALE_SETS,
            availability_zones=["tz1", "tz2"],
            proximity_placement_group_id="test_ppg_id",
            max_pods=50,
            enable_encryption_at_host=True,
            enable_ultra_ssd=True,
            enable_fips=True,
            message_of_the_day="W10=",  # base64 encode of "[]"
            mode=CONST_NODEPOOL_MODE_SYSTEM,
            scale_set_priority=CONST_SCALE_SET_PRIORITY_REGULAR,
        )
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location")
        ground_truth_mc_1.agent_pool_profiles = [ground_truth_agentpool_profile_1]
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Managed System Pool clusters get their system pool from hosted_system_profile,
        # so the CLI should not synthesize a default agent pool up front.
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "sku": "automatic",
                "enable_hosted_system": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_agentpool_profile(mc_2)
        self.assertIsNone(dec_mc_2.agent_pool_profiles)
        dec_2.set_up_hosted_system_profile(mc_2)
        self.assertTrue(mc_2.hosted_system_profile.enabled)

    def test_automatic_create_rejects_invalid_options_before_side_effects(self):
        from azure.cli.command_modules.acs.custom import aks_create

        subnet = "/subscriptions/sub/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/vnet/subnets/"
        for options, message in (
            (dict(vnet_subnet_id=subnet + "node", outbound_type="userDefinedRouting"), "--system-node-subnet-id"),
            (dict(enable_azure_container_storage="azureDisk", container_storage_version="1",
                  system_node_subnet_id=subnet + "system", node_subnet_id=subnet + "node",
                  apiserver_subnet_id=subnet + "api"), "user node pool"),
        ):
            with self.subTest(options=options), patch.object(
                AKSManagedClusterCreateDecorator, "process_add_role_assignment_for_vnet_subnet"
            ) as grant, patch.object(
                AKSManagedClusterCreateDecorator, "build_monitoring_addon_profile", return_value=None
            ) as monitoring, patch.object(
                AKSManagedClusterCreateDecorator, "set_up_azure_monitor_profile", side_effect=lambda mc: mc
            ) as metrics:
                client = Mock()
                client.get.return_value = None
                with self.assertRaisesRegex(InvalidArgumentValueError, message):
                    aks_create(self.cmd, client, "rg", "cluster", None, location="westus3",
                               sku="automatic", dns_name_prefix="cluster", **options)
                grant.assert_not_called()
                monitoring.assert_not_called()
                metrics.assert_not_called()
                client.begin_create_or_update.assert_not_called()

    def test_automatic_create_warns_for_ignored_security_options(self):
        for option in ("enable_fips_image", "enable_encryption_at_host"):
            with self.subTest(option=option):
                dec = AKSManagedClusterCreateDecorator(
                    self.cmd, self.client, {"sku": "automatic", option: True}, ResourceType.MGMT_CONTAINERSERVICE
                )
                mc = self.models.ManagedCluster(location="test_location")
                dec.context.attach_mc(mc)
                with self.assertLogs("cli", "WARNING") as logs:
                    dec.set_up_agentpool_profile(mc)
                self.assertIn("--" + option.replace("_", "-"), " ".join(logs.output))
                self.assertIsNone(mc.agent_pool_profiles)

    def test_automatic_create_leaves_system_pool_to_rp(self):
        dec = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "sku": "automatic",
                "nodepool_name": "nodepool1",
                "node_vm_size": "Standard_D4s_v5",
                "node_count": 3,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)

        dec.set_up_agentpool_profile(mc)
        dec.set_up_hosted_system_profile(mc)

        self.assertIsNone(mc.agent_pool_profiles)
        self.assertIsNone(mc.hosted_system_profile)
        properties = mc.as_dict().get("properties", {})
        self.assertNotIn("agentPoolProfiles", properties)
        self.assertNotIn("hostedSystemProfile", properties)

    def test_set_up_mc_properties(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "name": "test_cluster",
                "resource_group_name": "test_rg_name",
                "tags": {"t1": "v1"},
                "kubernetes_version": "test_kubernetes_version",
                "dns_name_prefix": None,
                "node_osdisk_diskencryptionset_id": "test_node_osdisk_diskencryptionset_id",
                "disable_local_accounts": True,
                "disable_rbac": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_mc_properties(None)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile",
            return_value=mock_profile,
        ):
            dec_mc_1 = dec_1.set_up_mc_properties(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            tags={"t1": "v1"},
            kubernetes_version="test_kubernetes_version",
            dns_prefix="testcluste-testrgname-1234-5",
            disk_encryption_set_id="test_node_osdisk_diskencryptionset_id",
            disable_local_accounts=True,
            enable_rbac=False,
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_linux_profile(self):
        import paramiko

        key = paramiko.RSAKey.generate(2048)
        public_key = "{} {}".format(key.get_name(), key.get_base64())
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "admin_username": "azureuser",
                "no_ssh_key": False,
                "ssh_key_value": public_key,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_linux_profile(None)
        dec_mc_1 = dec_1.set_up_linux_profile(mc_1)

        ssh_config_1 = self.models.ContainerServiceSshConfiguration(
            public_keys=[self.models.ContainerServiceSshPublicKey(key_data=public_key)]
        )
        linux_profile_1 = self.models.ContainerServiceLinuxProfile(admin_username="azureuser", ssh=ssh_config_1)
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location", linux_profile=linux_profile_1)
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "admin_username": "test_user",
                "no_ssh_key": True,
                "ssh_key_value": "test_key",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_linux_profile(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_set_up_linux_profile_automatic_sku_skips_ssh_key(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "sku": "automatic",
                "admin_username": "azureuser",
                "no_ssh_key": False,
                "ssh_key_value": "unused-for-managed-system-pool",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)

        dec_mc_1 = dec_1.set_up_linux_profile(mc_1)

        self.assertIs(dec_mc_1, mc_1)
        self.assertIsNone(dec_mc_1.linux_profile)

    def test_set_up_windows_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "windows_admin_username": None,
                "windows_admin_password": None,
                "enable_ahub": False,
                "enable_windows_gmsa": False,
                "gmsa_dns_server": None,
                "gmsa_root_domain_name": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_windows_profile(None)
        dec_mc_1 = dec_1.set_up_windows_profile(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "windows_admin_username": "test_win_admin_name",
                "windows_admin_password": None,
                "enable_ahub": True,
                "enable_windows_gmsa": True,
                "gmsa_dns_server": "test_gmsa_dns_server",
                "gmsa_root_domain_name": "test_gmsa_root_domain_name",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_pass",
            return_value="test_win_admin_pd",
        ):
            dec_mc_2 = dec_2.set_up_windows_profile(mc_2)

        gmsa_profile_2 = self.models.WindowsGmsaProfile(
            enabled=True,
            dns_server="test_gmsa_dns_server",
            root_domain_name="test_gmsa_root_domain_name",
        )
        windows_profile_2 = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_win_admin_name",
            admin_password="test_win_admin_pd",
            license_type="Windows_Server",
            gmsa_profile=gmsa_profile_2,
        )

        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location", windows_profile=windows_profile_2)
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "windows_admin_username": None,
                "windows_admin_password": None,
                "enable_ahub": True,
                "enable_windows_gmsa": True,
                "gmsa_dns_server": None,
                "gmsa_root_domain_name": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        with self.assertRaises(RequiredArgumentMissingError):
            dec_3.set_up_windows_profile(mc_3)

    def test_set_up_storage_profile(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"disable_disk_driver": True, "disable_file_driver": True, "disable_snapshot_controller": True, "enable_blob_driver": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_storage_profile(mc_1)
        storage_profile_1 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=self.models.ManagedClusterStorageProfileDiskCSIDriver(enabled=False),
            file_csi_driver=self.models.ManagedClusterStorageProfileFileCSIDriver(enabled=False),
            snapshot_controller=self.models.ManagedClusterStorageProfileSnapshotController(enabled=False),
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(enabled=True),
        )
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location", storage_profile=storage_profile_1)
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_service_principal_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "service_principal": None,
                "client_secret": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_service_principal_profile(None)
        dec_mc_1 = dec_1.set_up_service_principal_profile(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "service_principal": "test_service_principal",
                "client_secret": "test_client_secret",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        # fail on mutually exclusive enable_managed_identity and service_principal/client_secret
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_2.set_up_service_principal_profile(mc_2)

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": False,
                "service_principal": "test_service_principal",
                "client_secret": "test_client_secret",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_service_principal_profile(mc_3)
        service_principal_profile_3 = self.models.ManagedClusterServicePrincipalProfile(
            client_id="test_service_principal", secret="test_client_secret"
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=service_principal_profile_3,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_process_add_role_assignment_for_vnet_subnet(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "vnet_subnet_id": None,
                "skip_subnet_role_assignment": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.process_add_role_assignment_for_vnet_subnet(None)
        dec_1.process_add_role_assignment_for_vnet_subnet(mc_1)
        self.assertEqual(
            dec_1.context.get_intermediate("need_post_creation_vnet_permission_granting"),
            False,
        )

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "vnet_subnet_id": "test_vnet_subnet_id",
                "skip_subnet_role_assignment": False,
                "assign_identity": None,
                "yes": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.subnet_role_assignment_exists",
            return_value=False,
        ):
            dec_2.process_add_role_assignment_for_vnet_subnet(mc_2)
        self.assertEqual(
            dec_2.context.get_intermediate("need_post_creation_vnet_permission_granting"),
            True,
        )

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "vnet_subnet_id": "test_vnet_subnet_id",
                "skip_subnet_role_assignment": False,
                "assign_identity": None,
                "yes": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.subnet_role_assignment_exists",
            return_value=False,
        ):
            dec_3.process_add_role_assignment_for_vnet_subnet(mc_3)
        self.assertEqual(
            dec_3.context.get_intermediate("need_post_creation_vnet_permission_granting"),
            True,
        )

        # custom value
        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "vnet_subnet_id": "test_vnet_subnet_id",
                "skip_subnet_role_assignment": False,
                "assign_identity": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        service_principal_profile_4 = self.models.ManagedClusterServicePrincipalProfile(
            client_id="test_service_principal", secret="test_client_secret"
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=service_principal_profile_4,
        )
        dec_4.context.attach_mc(mc_4)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.subnet_role_assignment_exists",
            return_value=False,
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_role_assignment",
            return_value=True,
        ) as add_role_assignment:
            dec_4.process_add_role_assignment_for_vnet_subnet(mc_4)
        add_role_assignment.assert_called_once_with(
            self.cmd,
            "Network Contributor",
            "test_service_principal",
            scope="test_vnet_subnet_id",
        )
        self.assertEqual(
            dec_4.context.get_intermediate("need_post_creation_vnet_permission_granting"),
            False,
        )

        # custom value
        identity_obj = Mock(
            principal_id="test_object_id",
        )
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext.get_identity_by_msi_client",
            return_value=identity_obj,
        ):
            dec_5 = AKSManagedClusterCreateDecorator(
                self.cmd,
                self.client,
                {
                    "enable_managed_identity": True,
                    "vnet_subnet_id": "test_vnet_subnet_id",
                    "skip_subnet_role_assignment": False,
                    "assign_identity": "test_assign_identity",
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            mc_5 = self.models.ManagedCluster(
                location="test_location",
            )
            dec_5.context.attach_mc(mc_5)
            with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.subnet_role_assignment_exists",
                return_value=False,
            ), patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.add_role_assignment",
                return_value=False,
            ) as add_role_assignment:
                dec_5.process_add_role_assignment_for_vnet_subnet(mc_5)
            add_role_assignment.assert_called_once_with(
                self.cmd,
                "Network Contributor",
                "test_object_id",
                is_service_principal=False,
                scope="test_vnet_subnet_id",
            )
            self.assertEqual(
                dec_5.context.get_intermediate("need_post_creation_vnet_permission_granting"),
                False,
            )

        # BYO VNet for Managed System Pool with user-assigned identity grants all BYO subnets.
        system_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/system"
        node_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/node"
        api_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/api"
        identity_obj = Mock(
            principal_id="test_object_id",
        )
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext.get_identity_by_msi_client",
            return_value=identity_obj,
        ):
            dec_6 = AKSManagedClusterCreateDecorator(
                self.cmd,
                self.client,
                {
                    "enable_managed_identity": True,
                    "sku": "automatic",
                    "system_node_subnet_id": system_subnet,
                    "node_subnet_id": node_subnet,
                    "apiserver_subnet_id": api_subnet,
                    "skip_subnet_role_assignment": False,
                    "assign_identity": "test_assign_identity",
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            mc_6 = self.models.ManagedCluster(location="test_location")
            dec_6.context.attach_mc(mc_6)
            with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.subnet_role_assignment_exists",
                return_value=False,
            ), patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.add_role_assignment",
                return_value=True,
            ) as add_role_assignment:
                dec_6.process_add_role_assignment_for_vnet_subnet(mc_6)
            add_role_assignment.assert_has_calls([
                call(
                    self.cmd,
                    "Network Contributor",
                    "test_object_id",
                    is_service_principal=False,
                    scope=system_subnet,
                ),
                call(
                    self.cmd,
                    "Network Contributor",
                    "test_object_id",
                    is_service_principal=False,
                    scope=node_subnet,
                ),
                call(
                    self.cmd,
                    "Network Contributor",
                    "test_object_id",
                    is_service_principal=False,
                    scope=api_subnet,
                ),
            ])
            self.assertEqual(add_role_assignment.call_count, 3)
            self.assertEqual(
                dec_6.context.get_intermediate("need_post_creation_vnet_permission_granting"),
                False,
            )

        # BYO VNet for Managed System Pool with system-assigned identity defers all BYO subnets.
        dec_7 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "sku": "automatic",
                "system_node_subnet_id": system_subnet,
                "node_subnet_id": node_subnet,
                "apiserver_subnet_id": api_subnet,
                "skip_subnet_role_assignment": False,
                "assign_identity": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_7 = self.models.ManagedCluster(location="test_location")
        dec_7.context.attach_mc(mc_7)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.subnet_role_assignment_exists",
            return_value=False,
        ):
            dec_7.process_add_role_assignment_for_vnet_subnet(mc_7)
        self.assertEqual(
            dec_7.context.get_intermediate("need_post_creation_vnet_permission_granting"),
            True,
        )
        self.assertEqual(
            dec_7.context.get_intermediate("byo_hosted_system_subnets_pending_grant"),
            [system_subnet, node_subnet, api_subnet],
        )

    def test_process_attach_acr(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "attach_acr": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.process_attach_acr(None)
        dec_1.process_attach_acr(mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "attach_acr": "test_attach_acr",
                "enable_managed_identity": True,
                "no_wait": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        # fail on mutually exclusive attach_acr, enable_managed_identity and no_wait
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_2.process_attach_acr(mc_2)

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "attach_acr": "myacr",
                "resource_group_name": "rg",
                "enable_managed_identity": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        # fail on service_principal/client_secret not specified
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext._get_enable_managed_identity",
            return_value=False,
        ), self.assertRaises(RequiredArgumentMissingError):
            dec_3.process_attach_acr(mc_3)
        service_principal_profile_3 = self.models.ManagedClusterServicePrincipalProfile(
            client_id="test_service_principal", secret="test_client_secret"
        )
        mc_3.service_principal_profile = service_principal_profile_3
        dec_3.context.set_intermediate("subscription_id", "sub")
        with patch(
            "azure.cli.command_modules.acs._roleassignments.get_container_registry_client"
        ) as client, patch(
            "azure.cli.command_modules.acs._roleassignments.get_resource_by_name"
        ) as lookup, patch(
            "azure.cli.command_modules.acs._roleassignments.ensure_aks_acr_role_assignment"
        ) as ensure_assignment:
            client.return_value.registries.get.return_value = Mock(id=ACR_ID.lower())
            dec_3.process_attach_acr(mc_3)
        lookup.assert_not_called()
        client.assert_called_once_with(self.cmd.cli_ctx, subscription_id="sub")
        client.return_value.registries.get.assert_called_once_with("rg", "myacr")
        ensure_assignment.assert_called_once_with(self.cmd, "test_service_principal", ACR_ID.lower(), False, True, None)

    def test_attach_acr_checks_returned_scope_before_granting(self):
        from azure.cli.command_modules.acs._roleassignments import ensure_aks_acr

        with patch(
            "azure.cli.command_modules.acs._roleassignments.get_container_registry_client"
        ) as client, patch(
            "azure.cli.command_modules.acs._roleassignments.get_resource_by_name"
        ) as lookup, patch(
            "azure.cli.command_modules.acs._roleassignments.ensure_aks_acr_role_assignment"
        ) as ensure_assignment:
            registry = client.return_value.registries.get
            registry.return_value = Mock(id=ACR_ID.replace("/rg/", "/other/"))
            for value in (ACR_ID, "myacr", ACR_ID.replace("registries", "otherType")):
                with self.subTest(value=value), self.assertRaises(InvalidArgumentValueError):
                    ensure_aks_acr(self.cmd, "principal", value, "other-sub")
            ensure_assignment.assert_not_called()
            lookup.assert_not_called()
            registry.return_value = Mock(id=ACR_ID)
            ensure_aks_acr(self.cmd, "principal", ACR_ID, "other-sub")
            client.assert_called_with(self.cmd.cli_ctx, subscription_id="sub")
            ensure_assignment.assert_called_once_with(self.cmd, "principal", ACR_ID, False, True, None)

    def test_set_up_hosted_system_profile(self):
        system_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/system"
        node_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/node"
        api_subnet = "/subscriptions/s/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks/v/subnets/api"

        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "sku": "automatic",
                "system_node_subnet_id": system_subnet,
                "node_subnet_id": node_subnet,
                "apiserver_subnet_id": api_subnet,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)

        dec_1.set_up_hosted_system_profile(mc_1)

        self.assertTrue(mc_1.hosted_system_profile.enabled)
        self.assertEqual(mc_1.hosted_system_profile.system_node_subnet_id, system_subnet)
        self.assertEqual(mc_1.hosted_system_profile.node_subnet_id, node_subnet)
        self.assertIsNone(mc_1.agent_pool_profiles)

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "sku": "automatic",
                "enable_hosted_system": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        user_pool = self.models.ManagedClusterAgentPoolProfile(name="userpool")
        mc_2.agent_pool_profiles = [user_pool]

        dec_2.set_up_hosted_system_profile(mc_2)

        self.assertTrue(mc_2.hosted_system_profile.enabled)
        self.assertEqual(mc_2.agent_pool_profiles, [user_pool])

    def test_set_up_network_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "load_balancer_sku": None,
                "load_balancer_managed_outbound_ip_count": None,
                "load_balancer_outbound_ips": None,
                "load_balancer_outbound_ip_prefixes": None,
                "load_balancer_outbound_ports": None,
                "load_balancer_idle_timeout": None,
                "load_balancer_backend_pool_type": CONST_LOAD_BALANCER_BACKEND_POOL_TYPE_NODE_IP,
                "outbound_type": None,
                "pod_cidr": None,
                "service_cidr": None,
                "dns_service_ip": None,
                "network_policy": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_network_profile(None)
        dec_mc_1 = dec_1.set_up_network_profile(mc_1)

        network_profile_1 = self.models.ContainerServiceNetworkProfile(
            load_balancer_sku="standard",
            outbound_type="loadBalancer",
        )
        load_balancer_profile_1 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            backend_pool_type=CONST_LOAD_BALANCER_BACKEND_POOL_TYPE_NODE_IP,
        )
        network_profile_1.load_balancer_profile = load_balancer_profile_1
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "load_balancer_sku": None,
                "load_balancer_managed_outbound_ip_count": 3,
                "load_balancer_outbound_ips": None,
                "load_balancer_outbound_ip_prefixes": None,
                "load_balancer_outbound_ports": 5,
                "load_balancer_idle_timeout": None,
                "outbound_type": None,
                "network_plugin": "kubenet",
                "pod_cidr": "10.246.0.0/16",
                "service_cidr": None,
                "dns_service_ip": None,
                "network_policy": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_network_profile(mc_2)

        load_balancer_profile_2 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            managed_outbound_i_ps=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileManagedOutboundIPs(
                count=3
            ),
            allocated_outbound_ports=5,
        )

        network_profile_2 = self.models.ContainerServiceNetworkProfile(
            network_plugin="kubenet",
            pod_cidr="10.246.0.0/16",
            service_cidr=None,  # overwritten to None
            dns_service_ip=None,  # overwritten to None
            load_balancer_sku="standard",
            outbound_type="loadBalancer",
            load_balancer_profile=load_balancer_profile_2,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location", network_profile=network_profile_2)
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "load_balancer_sku": "basic",
                "load_balancer_managed_outbound_ip_count": None,
                "load_balancer_outbound_ips": None,
                "load_balancer_outbound_ip_prefixes": "test_ip_prefix_1,test_ip_prefix_2",
                "load_balancer_outbound_ports": None,
                "load_balancer_idle_timeout": 20,
                "outbound_type": None,
                "network_plugin": None,
                "pod_cidr": None,
                "service_cidr": None,
                "dns_service_ip": None,
                "network_policy": None,
                "nat_gateway_managed_outbound_ip_count": None,
                "nat_gateway_idle_timeout": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_network_profile(mc_3)

        network_profile_3 = self.models.ContainerServiceNetworkProfile(
            load_balancer_sku="basic",
        )
        ground_truth_mc_3 = self.models.ManagedCluster(location="test_location", network_profile=network_profile_3)
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_set_up_network_profile_ipv6(self):
        # custom value
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "load_balancer_sku": None,
                "load_balancer_managed_outbound_ip_count": 3,
                "load_balancer_managed_outbound_ipv6_count": 3,
                "load_balancer_outbound_ips": None,
                "load_balancer_outbound_ip_prefixes": None,
                "load_balancer_outbound_ports": 5,
                "load_balancer_idle_timeout": None,
                "outbound_type": None,
                "network_plugin": "kubenet",
                "pod_cidr": None,
                "service_cidr": None,
                "pod_cidrs": "10.246.0.0/16,2002:ab12::/64",
                "service_cidrs": "192.168.0.0/16,2001:abcd::/84",
                "ip_families": "ipv4,ipv6",
                "dns_service_ip": None,
                "network_policy": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_network_profile(mc_1)

        load_balancer_profile_1 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            managed_outbound_i_ps=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileManagedOutboundIPs(
                count=3,
                count_ipv6=3,
            ),
            allocated_outbound_ports=5,
        )

        network_profile_1 = self.models.ContainerServiceNetworkProfile(
            network_plugin="kubenet",
            pod_cidrs=["10.246.0.0/16", "2002:ab12::/64"],
            service_cidrs=["192.168.0.0/16", "2001:abcd::/84"],
            ip_families=["ipv4","ipv6"],
            pod_cidr=None, # overwritten to None
            service_cidr=None,  # overwritten to None
            dns_service_ip=None,  # overwritten to None
            load_balancer_sku="standard",
            outbound_type="loadBalancer",
            load_balancer_profile=load_balancer_profile_1,
        )
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location", network_profile=network_profile_1)
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_build_http_application_routing_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        http_application_routing_addon_profile = dec_1.build_http_application_routing_addon_profile()
        ground_truth_http_application_routing_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
        )
        self.assertEqual(
            http_application_routing_addon_profile,
            ground_truth_http_application_routing_addon_profile,
        )

    def test_build_kube_dashboard_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        kube_dashboard_addon_profile = dec_1.build_kube_dashboard_addon_profile()
        ground_truth_kube_dashboard_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
        )
        self.assertEqual(
            kube_dashboard_addon_profile,
            ground_truth_kube_dashboard_addon_profile,
        )

    def test_build_monitoring_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "location": "test_location",
                "enable_addons": "monitoring",
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_msi_auth_for_monitoring": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile",
            return_value=mock_profile,
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            self.assertEqual(dec_1.context.get_intermediate("monitoring_addon_enabled"), None)
            monitoring_addon_profile = dec_1.build_monitoring_addon_profile()
            ground_truth_monitoring_addon_profile = self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "/test_workspace_resource_id",
                    CONST_MONITORING_USING_AAD_MSI_AUTH: "false",
                },
            )
            self.assertEqual(monitoring_addon_profile, ground_truth_monitoring_addon_profile)
            self.assertEqual(dec_1.context.get_intermediate("monitoring_addon_enabled"), True)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_addons": "",
                "workspace_resource_id": "test_workspace_resource_id",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on enable_addons (monitoring) not specified
        with self.assertRaises(RequiredArgumentMissingError):
            dec_2.build_monitoring_addon_profile()

    def test_build_azure_policy_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        azure_policy_addon_profile = dec_1.build_azure_policy_addon_profile()
        ground_truth_azure_policy_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
        )
        self.assertEqual(azure_policy_addon_profile, ground_truth_azure_policy_addon_profile)

    def test_build_virtual_node_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"aci_subnet_name": "test_aci_subnet_name"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        self.assertEqual(dec_1.context.get_intermediate("virtual_node_addon_enabled"), None)
        virtual_node_addon_profile = dec_1.build_virtual_node_addon_profile()
        ground_truth_virtual_node_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={CONST_VIRTUAL_NODE_SUBNET_NAME: "test_aci_subnet_name"},
        )
        self.assertEqual(virtual_node_addon_profile, ground_truth_virtual_node_addon_profile)
        self.assertEqual(dec_1.context.get_intermediate("virtual_node_addon_enabled"), True)

    def test_build_ingress_appgw_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        self.assertEqual(dec_1.context.get_intermediate("ingress_appgw_addon_enabled"), None)
        ingress_appgw_addon_profile = dec_1.build_ingress_appgw_addon_profile()
        ground_truth_ingress_appgw_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        self.assertEqual(
            ingress_appgw_addon_profile,
            ground_truth_ingress_appgw_addon_profile,
        )
        self.assertEqual(dec_1.context.get_intermediate("ingress_appgw_addon_enabled"), True)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "appgw_name": "test_appgw_name",
                "appgw_subnet_cidr": "test_appgw_subnet_cidr",
                "appgw_id": "test_appgw_id",
                "appgw_subnet_id": "test_appgw_subnet_id",
                "appgw_watch_namespace": "test_appgw_watch_namespace",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        self.assertEqual(dec_2.context.get_intermediate("ingress_appgw_addon_enabled"), None)
        ingress_appgw_addon_profile = dec_2.build_ingress_appgw_addon_profile()
        ground_truth_ingress_appgw_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_INGRESS_APPGW_APPLICATION_GATEWAY_NAME: "test_appgw_name",
                CONST_INGRESS_APPGW_SUBNET_CIDR: "test_appgw_subnet_cidr",
                CONST_INGRESS_APPGW_APPLICATION_GATEWAY_ID: "test_appgw_id",
                CONST_INGRESS_APPGW_SUBNET_ID: "test_appgw_subnet_id",
                CONST_INGRESS_APPGW_WATCH_NAMESPACE: "test_appgw_watch_namespace",
            },
        )
        self.assertEqual(
            ingress_appgw_addon_profile,
            ground_truth_ingress_appgw_addon_profile,
        )
        self.assertEqual(dec_2.context.get_intermediate("ingress_appgw_addon_enabled"), True)

    def test_build_confcom_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        confcom_addon_profile = dec_1.build_confcom_addon_profile()
        ground_truth_confcom_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={CONST_ACC_SGX_QUOTE_HELPER_ENABLED: "false"},
        )
        self.assertEqual(confcom_addon_profile, ground_truth_confcom_addon_profile)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_sgxquotehelper": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        confcom_addon_profile = dec_2.build_confcom_addon_profile()
        ground_truth_confcom_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={CONST_ACC_SGX_QUOTE_HELPER_ENABLED: "true"},
        )
        self.assertEqual(confcom_addon_profile, ground_truth_confcom_addon_profile)

    def test_build_open_service_mesh_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        open_service_mesh_addon_profile = dec_1.build_open_service_mesh_addon_profile()
        ground_truth_open_service_mesh_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        self.assertEqual(
            open_service_mesh_addon_profile,
            ground_truth_open_service_mesh_addon_profile,
        )

    def test_build_azure_keyvault_secrets_provider_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        azure_keyvault_secrets_provider_addon_profile = dec_1.build_azure_keyvault_secrets_provider_addon_profile()
        ground_truth_azure_keyvault_secrets_provider_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_SECRET_ROTATION_ENABLED: "false",
                CONST_ROTATION_POLL_INTERVAL: "2m",
            },
        )
        self.assertEqual(
            azure_keyvault_secrets_provider_addon_profile,
            ground_truth_azure_keyvault_secrets_provider_addon_profile,
        )

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_secret_rotation": True, "rotation_poll_interval": "30m"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        azure_keyvault_secrets_provider_addon_profile = dec_2.build_azure_keyvault_secrets_provider_addon_profile()
        ground_truth_azure_keyvault_secrets_provider_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_SECRET_ROTATION_ENABLED: "true",
                CONST_ROTATION_POLL_INTERVAL: "30m",
            },
        )
        self.assertEqual(
            azure_keyvault_secrets_provider_addon_profile,
            ground_truth_azure_keyvault_secrets_provider_addon_profile,
        )

    def test_set_up_addon_profiles(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_addons": None,
                "workspace_resource_id": None,
                "enable_msi_auth_for_monitoring": None,
                "aci_subnet_name": None,
                "appgw_name": None,
                "appgw_subnet_cidr": None,
                "appgw_id": None,
                "appgw_subnet_id": None,
                "appgw_watch_namespace": None,
                "enable_sgxquotehelper": False,
                "enable_secret_rotation": False,
                "rotation_poll_interval": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_addon_profiles(None)
        dec_mc_1 = dec_1.set_up_addon_profiles(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location", addon_profiles={})
        self.assertEqual(dec_mc_1, ground_truth_mc_1)
        self.assertEqual(dec_1.context.get_intermediate("monitoring_addon_enabled"), None)
        self.assertEqual(dec_1.context.get_intermediate("virtual_node_addon_enabled"), None)
        self.assertEqual(dec_1.context.get_intermediate("ingress_appgw_addon_enabled"), None)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "location": "test_location",
                "vnet_subnet_id": "test_vnet_subnet_id",
                "enable_addons": "http_application_routing,monitoring,virtual-node,kube-dashboard,azure-policy,ingress-appgw,confcom,open-service-mesh,azure-keyvault-secrets-provider",
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_msi_auth_for_monitoring": False,
                "aci_subnet_name": "test_aci_subnet_name",
                "appgw_name": "test_appgw_name",
                "appgw_subnet_cidr": "test_appgw_subnet_cidr",
                "appgw_id": "test_appgw_id",
                "appgw_subnet_id": "test_appgw_subnet_id",
                "appgw_watch_namespace": "test_appgw_watch_namespace",
                "enable_sgxquotehelper": True,
                "enable_secret_rotation": True,
                "rotation_poll_interval": "30m",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile",
            return_value=mock_profile,
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            dec_mc_2 = dec_2.set_up_addon_profiles(mc_2)

        addon_profiles_2 = {
            CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
            ),
            CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "/test_workspace_resource_id",
                    CONST_MONITORING_USING_AAD_MSI_AUTH: "false",
                },
            ),
            CONST_VIRTUAL_NODE_ADDON_NAME
            + dec_2.context.get_virtual_node_addon_os_type(): self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_VIRTUAL_NODE_SUBNET_NAME: "test_aci_subnet_name"},
            ),
            CONST_KUBE_DASHBOARD_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
            ),
            CONST_AZURE_POLICY_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
            ),
            CONST_INGRESS_APPGW_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_INGRESS_APPGW_APPLICATION_GATEWAY_NAME: "test_appgw_name",
                    CONST_INGRESS_APPGW_APPLICATION_GATEWAY_ID: "test_appgw_id",
                    CONST_INGRESS_APPGW_SUBNET_ID: "test_appgw_subnet_id",
                    CONST_INGRESS_APPGW_SUBNET_CIDR: "test_appgw_subnet_cidr",
                    CONST_INGRESS_APPGW_WATCH_NAMESPACE: "test_appgw_watch_namespace",
                },
            ),
            CONST_CONFCOM_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={CONST_ACC_SGX_QUOTE_HELPER_ENABLED: "true"},
            ),
            CONST_OPEN_SERVICE_MESH_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={},
            ),
            CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_SECRET_ROTATION_ENABLED: "true",
                    CONST_ROTATION_POLL_INTERVAL: "30m",
                },
            ),
        }
        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location", addon_profiles=addon_profiles_2)
        self.assertEqual(dec_mc_2, ground_truth_mc_2)
        self.assertEqual(dec_2.context.get_intermediate("monitoring_addon_enabled"), True)
        self.assertEqual(dec_2.context.get_intermediate("virtual_node_addon_enabled"), True)
        self.assertEqual(dec_2.context.get_intermediate("ingress_appgw_addon_enabled"), True)

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_addons": "test_enable_addons",
                "workspace_resource_id": None,
                "aci_subnet_name": None,
                "appgw_name": None,
                "appgw_subnet_cidr": None,
                "appgw_id": None,
                "appgw_subnet_id": None,
                "appgw_watch_namespace": None,
                "enable_sgxquotehelper": False,
                "useAADAuth": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        # fail on invalid enable_addons
        with self.assertRaises(InvalidArgumentValueError):
            dec_3.set_up_addon_profiles(mc_3)

        # custom value
        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_addons": "virtual-node",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        dec_4.context.attach_mc(mc_4)
        # fail on aci_subnet_name/vnet_subnet_id not specified
        with self.assertRaises(RequiredArgumentMissingError):
            dec_4.set_up_addon_profiles(mc_4)
        
        # pass in sku automatic will enable the monitoring addon name omsagent
        dec_5 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "sku": "automatic",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec_5.context.set_intermediate("subscription_id", "test_subscription_id")
        mc_5 = self.models.ManagedCluster(location="test_location")
        dec_5.context.attach_mc(mc_5)
        dec_mc_sku_5 = dec_5.set_up_sku(mc_5)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring",
            return_value=None), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_default_log_analytics_workspace_for_monitoring",
            return_value = "test_workspace_resource_id",
        ):
            dec_mc_5 = dec_5.set_up_addon_profiles(dec_mc_sku_5)
        addon_profiles_5 = {
            CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "/test_workspace_resource_id",
                    CONST_MONITORING_USING_AAD_MSI_AUTH: "true",
                },
            ),
        }
        automaticSKU = self.models.ManagedClusterSKU(name="Automatic", tier="Standard")
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location", 
            sku = automaticSKU,
            addon_profiles=addon_profiles_5,
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)
        self.assertEqual(
            dec_5.context.get_intermediate("monitoring_addon_enabled"), True
        )

    def test_set_up_aad_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_aad": False,
                "aad_client_app_id": None,
                "aad_server_app_id": None,
                "aad_server_app_secret": None,
                "aad_tenant_id": None,
                "aad_admin_group_object_ids": None,
                "enable_azure_rbac": False,
                "disable_rbac": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_aad_profile(None)
        dec_mc_1 = dec_1.set_up_aad_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            properties={},
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_aad": True,
                "aad_client_app_id": None,
                "aad_server_app_id": None,
                "aad_server_app_secret": None,
                "aad_tenant_id": None,
                "aad_admin_group_object_ids": "test_value_1test_value_2",
                "enable_azure_rbac": True,
                "disable_rbac": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_aad_profile(mc_2)

        aad_profile_2 = self.models.ManagedClusterAADProfile(
            managed=True,
            enable_azure_rbac=True,
            admin_group_object_i_ds=["test_value_1test_value_2"],
        )
        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_2)
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_aad": True,
                "aad_client_app_id": None,
                "aad_server_app_id": None,
                "aad_server_app_secret": None,
                "aad_tenant_id": None,
                "aad_admin_group_object_ids": None,
                "enable_azure_rbac": True,
                "disable_rbac": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        dec_4.context.attach_mc(mc_4)
        # fail on mutually exclusive enable_azure_rbac and disable_rbac
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_4.set_up_aad_profile(mc_4)

    def test_set_up_api_server_access_profile_with_service_tags(self):
        ip_ranges = "AzureCloud.EastUS2, 193.168.1.0/24"
        validate_ip_ranges(Mock(api_server_authorized_ip_ranges=ip_ranges))

        for enable_vnet_integration in (False, True):
            dec = AKSManagedClusterCreateDecorator(
                self.cmd,
                self.client,
                {
                    "api_server_authorized_ip_ranges": ip_ranges,
                    "enable_private_cluster": False,
                    "enable_apiserver_vnet_integration": enable_vnet_integration,
                    "load_balancer_sku": "standard",
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            mc = self.models.ManagedCluster(location="test_location")
            dec.context.attach_mc(mc)
            result = dec.set_up_api_server_access_profile(mc)

            self.assertEqual(
                result.as_dict()["properties"]["apiServerAccessProfile"]["authorizedIPRanges"],
                ["AzureCloud.EastUS2", "193.168.1.0/24"],
            )
            self.assertEqual(
                result.api_server_access_profile.enable_vnet_integration,
                True if enable_vnet_integration else None,
            )

    def test_set_up_api_server_access_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": None,
                "enable_private_cluster": False,
                "disable_public_fqdn": False,
                "private_dns_zone": None,
                "fqdn_subdomain": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_api_server_access_profile(None)
        dec_mc_1 = dec_1.set_up_api_server_access_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            properties={},
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": "test_ip_1, test_ip_2",
                "enable_private_cluster": False,
                "disable_public_fqdn": False,
                "private_dns_zone": None,
                "fqdn_subdomain": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_api_server_access_profile(mc_2)

        api_server_access_profile_2 = self.models.ManagedClusterAPIServerAccessProfile(
            authorized_ip_ranges=["test_ip_1", "test_ip_2"],
            enable_private_cluster=None,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": None,
                "enable_private_cluster": True,
                "disable_public_fqdn": True,
                "private_dns_zone": None,
                "fqdn_subdomain": "test_fqdn_subdomain",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_api_server_access_profile(mc_3)

        api_server_access_profile_3 = self.models.ManagedClusterAPIServerAccessProfile(
            authorized_ip_ranges=[],
            enable_private_cluster=True,
            enable_private_cluster_public_fqdn=False,
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_3,
            fqdn_subdomain="test_fqdn_subdomain",
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # invalid value
        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": "test_api_server_authorized_ip_ranges",
                "enable_private_cluster": True,
                "disable_public_fqdn": False,
                "private_dns_zone": None,
                "fqdn_subdomain": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        dec_4.context.attach_mc(mc_4)
        # fail on mutually exclusive enable_private_cluster and api_server_authorized_ip_ranges
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_4.set_up_api_server_access_profile(mc_4)

        # invalid value
        dec_5 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": None,
                "enable_private_cluster": True,
                "disable_public_fqdn": False,
                "private_dns_zone": CONST_PRIVATE_DNS_ZONE_SYSTEM,
                "fqdn_subdomain": "test_fqdn_subdomain",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(location="test_location")
        dec_5.context.attach_mc(mc_5)
        # fail on invalid private_dns_zone when fqdn_subdomain is specified
        with self.assertRaises(InvalidArgumentValueError):
            dec_5.set_up_api_server_access_profile(mc_5)
        
        apiserver_subnet_id = "/subscriptions/fakesub/resourceGroups/fakerg/providers/Microsoft.Network/virtualNetworks/fakevnet/subnets/apiserver"
        vnet_subnet_id = "/subscriptions/fakesub/resourceGroups/fakerg/providers/Microsoft.Network/virtualNetworks/fakevnet/subnets/node"
        dec_6 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "apiserver_subnet_id": apiserver_subnet_id,
                "vnet_subnet_id": vnet_subnet_id,
                "sku": "automatic",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(location="test_location")
        dec_6.context.attach_mc(mc_6)
        dec_mc_6 = dec_6.set_up_api_server_access_profile(mc_6)
        ground_truth_api_server_access_profile_6 = self.models.ManagedClusterAPIServerAccessProfile(
            subnet_id=apiserver_subnet_id,
        )

        ground_truth_mc_6 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=ground_truth_api_server_access_profile_6,
        )
        self.assertEqual(dec_mc_6, ground_truth_mc_6)

    def test_set_up_identity(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": False,
                "service_principal": "test_service_principal",
                "client_secret": "test_client_secret",
                "assign_identity": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_identity(None)
        dec_mc_1 = dec_1.set_up_identity(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "assign_identity": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_identity(mc_2)

        identity_2 = self.models.ManagedClusterIdentity(
            type="SystemAssigned",
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "assign_identity": "test_assign_identity",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_identity(mc_3)

        user_assigned_identity_3 = {
            "test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        identity_3 = self.models.ManagedClusterIdentity(
            type="UserAssigned",
            user_assigned_identities=user_assigned_identity_3,
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_3,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # invalid value
        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": False,
                "service_principal": "test_service_principal",
                "client_secret": "test_client_secret",
                "assign_identity": "test_assign_identity",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        dec_4.context.attach_mc(mc_4)
        # fail on enable_managed_identity not specified
        with self.assertRaises(RequiredArgumentMissingError):
            dec_4.set_up_identity(mc_4)

        # custom, identity backfilled to msi as no sp specified
        dec_5 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(location="test_location")
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.set_up_identity(mc_5)
        identity_5 = self.models.ManagedClusterIdentity(
            type="SystemAssigned",
        )
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_5,
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)

    def test_set_up_identity_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "assign_identity": None,
                "assign_kubelet_identity": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_identity_profile(None)
        dec_mc_1 = dec_1.set_up_identity_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            properties={},
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        identity_obj_1 = Mock(
            client_id="test_assign_kubelet_identity_client_id",
            principal_id="test_assign_kubelet_identity_object_id",
        )
        identity_obj_2 = Mock(
            client_id="test_assign_identity_client_id",
            principal_id="test_assign_identity_object_id",
        )
        mock_ensure_method = Mock()
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext.get_identity_by_msi_client",
            side_effect=[identity_obj_1, identity_obj_2],
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_cluster_identity_permission_on_kubelet_identity"
        ) as mock_ensure_method:
            dec_2 = AKSManagedClusterCreateDecorator(
                self.cmd,
                self.client,
                {
                    "enable_managed_identity": True,
                    "assign_identity": "test_assign_identity",
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            mc_2 = self.models.ManagedCluster(location="test_location")
            dec_2.context.attach_mc(mc_2)
            dec_mc_2 = dec_2.set_up_identity_profile(mc_2)

            identity_profile_2 = {
                "kubeletidentity": self.models.UserAssignedIdentity(
                    resource_id="test_assign_kubelet_identity",
                    client_id="test_assign_kubelet_identity_client_id",
                    object_id="test_assign_kubelet_identity_object_id",
                )
            }
            ground_truth_mc_2 = self.models.ManagedCluster(
                location="test_location",
                identity_profile=identity_profile_2,
            )
            self.assertEqual(dec_mc_2, ground_truth_mc_2)
            mock_ensure_method.assert_called_once_with(
                self.cmd,
                "test_assign_identity_object_id",
                "test_assign_kubelet_identity",
            )

    def test_set_up_auto_upgrade_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "auto_upgrade_channel": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_auto_upgrade_profile(None)
        dec_mc_1 = dec_1.set_up_auto_upgrade_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            properties={},
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "auto_upgrade_channel": "test_auto_upgrade_channel",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_auto_upgrade_profile(mc_2)

        auto_upgrade_profile = self.models.ManagedClusterAutoUpgradeProfile(
            upgrade_channel="test_auto_upgrade_channel",
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            auto_upgrade_profile=auto_upgrade_profile,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_set_up_auto_scaler_profile(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "cluster_autoscaler_profile": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_auto_scaler_profile(None)
        dec_mc_1 = dec_1.set_up_auto_scaler_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            properties={},
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "cluster_autoscaler_profile": {"expander": "random"},
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_auto_scaler_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            auto_scaler_profile={"expander": "random"},
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_set_up_sku(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "tier": "free",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_sku(None)
        dec_mc_1 = dec_1.set_up_sku(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(name="Base", tier="Free"),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "tier": "standard",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_sku(mc_2)
        sku = self.models.ManagedClusterSKU(
            name="Base",
            tier="Standard",
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            sku=sku,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"sku": "automatic"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            sku=None,
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_sku(mc_3)
        automaticSKU = self.models.ManagedClusterSKU(name="Automatic", tier="Standard")
        expect_mc_3 = self.models.ManagedCluster(
            location="test_location",
            sku=automaticSKU,
        )
        self.assertEqual(dec_mc_3, expect_mc_3)

        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            sku=None,
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.set_up_sku(mc_4)
        baseSKU = self.models.ManagedClusterSKU(name="Base", tier="Free")
        expect_mc_4 = self.models.ManagedCluster(
            location="test_location",
            sku=baseSKU,
        )
        self.assertEqual(dec_mc_4, expect_mc_4)

    def test_set_up_extended_location(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "edge_zone": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_extended_location(None)
        dec_mc_1 = dec_1.set_up_extended_location(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "edge_zone": "test_edge_zone",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_extended_location(mc_2)
        extended_location = self.models.ExtendedLocation(
            name="test_edge_zone",
            type=self.models.ExtendedLocationTypes.EDGE_ZONE,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            extended_location=extended_location,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_set_up_node_resource_group(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"node_resource_group": "test_node_resource_group"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_node_resource_group(None)
        dec_mc_1 = dec_1.set_up_node_resource_group(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            node_resource_group="test_node_resource_group",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_defender(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_defender": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_1.context.set_intermediate("subscription_id", "test_subscription_id")

        with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_default_log_analytics_workspace_for_monitoring",
                return_value="test_workspace_resource_id",
        ):
            dec_mc_1 = dec_1.set_up_defender(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                defender=self.models.ManagedClusterSecurityProfileDefender(
                    log_analytics_workspace_resource_id="test_workspace_resource_id",
                    security_monitoring=self.models.ManagedClusterSecurityProfileDefenderSecurityMonitoring(
                        enabled=True
                    ),
                )
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_workload_identity_profile__default_value(self):
        dec = AKSManagedClusterCreateDecorator(self.cmd, self.client, {}, ResourceType.MGMT_CONTAINERSERVICE)
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        updated_mc = dec.set_up_workload_identity_profile(mc)
        self.assertIsNone(updated_mc.security_profile)

    def test_set_up_workload_identity_profile__default_value_with_security_profile(self):
        dec = AKSManagedClusterCreateDecorator(self.cmd, self.client, {}, ResourceType.MGMT_CONTAINERSERVICE)
        mc = self.models.ManagedCluster(location="test_location")
        mc.security_profile = self.models.ManagedClusterSecurityProfile()
        dec.context.attach_mc(mc)
        updated_mc = dec.set_up_workload_identity_profile(mc)
        self.assertIsNone(updated_mc.security_profile.workload_identity)

    def test_set_up_workload_identity_profile__enabled(self):
        dec = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_oidc_issuer": True,
                "enable_workload_identity": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        updated_mc = dec.set_up_workload_identity_profile(mc)
        self.assertTrue(updated_mc.security_profile.workload_identity.enabled)
    
    def test_set_up_azure_monitor_profile(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"sku": "automatic"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location = "test_location",
            identity = self.models.ManagedClusterIdentity(type="SystemAssigned"),
            )
        dec_1.context.attach_mc(mc_1)
        dec_1_mc_sku = dec_1.set_up_sku(mc_1)
        dec_mc_1 = dec_1.set_up_azure_monitor_profile(dec_1_mc_sku)
        azure_monitor_profiles_1 = self.models.ManagedClusterAzureMonitorProfile(
            metrics = self.models.ManagedClusterAzureMonitorProfileMetrics(
                enabled = False,
                kube_state_metrics = self.models.ManagedClusterAzureMonitorProfileKubeStateMetrics(
                metric_labels_allowlist = '',
                metric_annotations_allow_list = '',
                )
            )
        )
        automaticSKU = self.models.ManagedClusterSKU(name = "Automatic", tier = "Standard")
        ground_truth_mc_1 = self.models.ManagedCluster(
            location = "test_location", 
            sku = automaticSKU,
            azure_monitor_profile = azure_monitor_profiles_1,
            identity = self.models.ManagedClusterIdentity(type = "SystemAssigned"),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_azure_monitor_profile_app_monitoring_enabled(self):
        # Test enabling app monitoring on create with no existing azure_monitor_profile
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_monitor_app_monitoring": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_azure_monitor_profile(mc_1)

        self.assertIsNotNone(dec_mc_1.azure_monitor_profile)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation)
        self.assertTrue(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation.enabled)

    def test_set_up_azure_monitor_profile_app_monitoring_not_enabled(self):
        # Test that app monitoring is not set when flag is False
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_monitor_app_monitoring": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_azure_monitor_profile(mc_1)

        if dec_mc_1.azure_monitor_profile is not None:
            self.assertIsNone(dec_mc_1.azure_monitor_profile.app_monitoring)

    def test_set_up_azure_monitor_profile_app_monitoring_with_existing_metrics(self):
        # Test enabling app monitoring on a cluster that already has metrics profile
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_monitor_app_monitoring": True,
                "enable_azure_monitor_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_azure_monitor_profile(mc_1)

        # Both metrics and app_monitoring should be set
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.metrics)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation)
        self.assertTrue(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation.enabled)

    def test_set_up_azure_monitor_profile_defers_control_plane_on_create(self):
        # Greenfield --enable-control-plane-metrics must NOT set control_plane.enabled
        # on the initial cluster PUT. It is deferred to the addon_put step in
        # postprocessing (after DCRA creation) so the CCP collector pod is only
        # scheduled once its DCRA exists.
        dec = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_monitor_metrics": True,
                "enable_control_plane_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
        )
        dec.context.attach_mc(mc)
        dec_mc = dec.set_up_azure_monitor_profile(mc)

        # Parent AMP metrics is enabled on the initial PUT...
        self.assertIsNotNone(dec_mc.azure_monitor_profile)
        self.assertIsNotNone(dec_mc.azure_monitor_profile.metrics)
        # The initial PUT sets enabled=False; addon_put flips it to True after prerequisites.
        self.assertFalse(dec_mc.azure_monitor_profile.metrics.enabled)
        # ...but control_plane is deferred and must be None here.
        self.assertIsNone(dec_mc.azure_monitor_profile.metrics.control_plane)
        # Intermediate flag still set so postprocessing runs the prereqs/addon_put.
        self.assertTrue(dec.context.get_intermediate("azuremonitormetrics_addon_enabled"))

    def test_set_up_azure_monitor_profile_create_cp_without_amp_raises(self):
        # --enable-control-plane-metrics without --enable-azure-monitor-metrics on create
        # must fail validation early.
        dec = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_control_plane_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
        )
        dec.context.attach_mc(mc)
        with self.assertRaises(RequiredArgumentMissingError):
            dec.set_up_azure_monitor_profile(mc)

    def test_set_up_azure_service_mesh(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_azure_service_mesh_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_service_mesh": True,
                "revision": "asm-1-88"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_azure_service_mesh_profile(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-88"]
                )
            ),
        )

        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_service_mesh": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_azure_service_mesh_profile(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh()
            ),
        )

        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_set_up_bootstrap_profile(self):
        acr_id = (
            "/subscriptions/86a571c4-f67a-4e9d-a38d-0e7bdf981a57/resourceGroups/orpmM/providers/Microsoft.ContainerRegistry/registries/network-isolated-cache-acr-01"
        )

        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_bootstrap_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Cache",
                "bootstrap_container_registry_resource_id": acr_id,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_bootstrap_profile(mc_2)
        ground_truth_bootstrap_profile_2 = self.models.ManagedClusterBootstrapProfile(
            artifact_source="Cache",
            container_registry_id=acr_id,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=ground_truth_bootstrap_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Direct",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_bootstrap_profile(mc_3)
        ground_truth_bootstrap_profile_3 = self.models.ManagedClusterBootstrapProfile(
            artifact_source="Direct",
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=ground_truth_bootstrap_profile_3,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Direct",
                "bootstrap_container_registry_resource_id": acr_id,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        dec_4.context.attach_mc(mc_4)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_mc_4 = dec_4.set_up_bootstrap_profile(mc_4)

    def test_set_up_agentpool_profile_ssh_access(self):
        # no ssh_access specified, no change
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        agentpool_profile_1 = self.models.ManagedClusterAgentPoolProfile(name="nodepool1")
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[agentpool_profile_1],
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_agentpool_profile_ssh_access(mc_1)
        ground_truth_agentpool_profile_1 = self.models.ManagedClusterAgentPoolProfile(name="nodepool1")
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[ground_truth_agentpool_profile_1],
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # ssh_access specified, applied to all agent pool profiles
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"ssh_access": CONST_SSH_ACCESS_DISABLED},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        agentpool_profile_2 = self.models.ManagedClusterAgentPoolProfile(name="nodepool1")
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[agentpool_profile_2],
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_agentpool_profile_ssh_access(mc_2)
        ground_truth_agentpool_profile_2 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool1",
            security_profile=self.models.AgentPoolSecurityProfile(
                ssh_access=CONST_SSH_ACCESS_DISABLED,
            ),
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[ground_truth_agentpool_profile_2],
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_create_rejects_child_acr_before_subnet_role_assignment(self):
        from azure.cli.command_modules.acs.custom import aks_create

        providers = "/subscriptions/sub/resourceGroups/rg/providers/"
        self.cli_ctx.data["subscription_id"] = "sub"
        client = Mock()
        client.get.return_value = None
        with (
            patch("azure.cli.command_modules.acs.managed_cluster_decorator.subnet_role_assignment_exists",
                  return_value=False),
            patch.object(AKSManagedClusterContext, "get_user_assigned_identity_object_id", return_value="id"),
            patch("azure.cli.command_modules.acs.managed_cluster_decorator.add_role_assignment") as grant,
            patch.object(AKSManagedClusterCreateDecorator, "create_mc") as create,
            self.assertRaises(InvalidArgumentValueError),
        ):
            aks_create(
                self.cmd, client, "rg", "cluster", ssh_key_value=None, no_ssh_key=True, location="westus",
                assign_identity=providers + "Microsoft.ManagedIdentity/userAssignedIdentities/identity",
                vnet_subnet_id=providers + "Microsoft.Network/virtualNetworks/vnet/subnets/net",
                attach_acr=ACR_ID + "/replications/west",
            )
        grant.assert_not_called()
        create.assert_not_called()

    def test_construct_mc_profile_default(self):
        import inspect

        import paramiko
        from azure.cli.command_modules.acs.custom import aks_create

        optional_params = {}
        positional_params = []
        for _, v in inspect.signature(aks_create).parameters.items():
            if v.default != v.empty:
                optional_params[v.name] = v.default
            else:
                positional_params.append(v.name)
        ground_truth_positional_params = [
            "cmd",
            "client",
            "resource_group_name",
            "name",
            "ssh_key_value",
        ]
        self.assertEqual(positional_params, ground_truth_positional_params)

        # prepare ssh key
        key = paramiko.RSAKey.generate(2048)
        public_key = "{} {}".format(key.get_name(), key.get_base64())

        # prepare a dictionary of default parameters
        raw_param_dict = {
            "resource_group_name": "test_rg_name",
            "name": "test_name",
            "ssh_key_value": public_key,
        }
        raw_param_dict.update(optional_params)

        # default value in `aks_create`
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            raw_param_dict,
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.get_rg_location",
            return_value="test_location",
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile",
            return_value=mock_profile,
        ):
            dec_mc_1 = dec_1.construct_mc_profile_default()

        upgrade_settings_1 = self.models.AgentPoolUpgradeSettings()
        ground_truth_agentpool_1 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool1",
            orchestrator_version="",
            vm_size=CONST_DEFAULT_NODE_VM_SIZE,
            os_type=CONST_DEFAULT_NODE_OS_TYPE,
            enable_node_public_ip=False,
            enable_auto_scaling=False,
            count=3,
            node_taints=[],
            upgrade_settings=upgrade_settings_1,
            type=CONST_VIRTUAL_MACHINE_SCALE_SETS,
            enable_encryption_at_host=False,
            enable_ultra_ssd=False,
            enable_fips=False,
            mode=CONST_NODEPOOL_MODE_SYSTEM,
            scale_set_priority=CONST_SCALE_SET_PRIORITY_REGULAR,
            security_profile=self.models.AgentPoolSecurityProfile(
                ssh_access=CONST_SSH_ACCESS_LOCALUSER,
            ),
        )
        ssh_config_1 = self.models.ContainerServiceSshConfiguration(
            public_keys=[self.models.ContainerServiceSshPublicKey(key_data=public_key)]
        )
        linux_profile_1 = self.models.ContainerServiceLinuxProfile(admin_username="azureuser", ssh=ssh_config_1)
        network_profile_1 = self.models.ContainerServiceNetworkProfile(
            load_balancer_sku="standard",
            network_plugin=None,
            outbound_type="loadBalancer",
        )
        identity_1 = self.models.ManagedClusterIdentity(type="SystemAssigned")
        storage_profile_1 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=None,
            file_csi_driver=None,
            blob_csi_driver=None,
            snapshot_controller=None,
        )
        baseSKU = self.models.ManagedClusterSKU(name="Base", tier="Free")
        bootstrap_profile_1 = self.models.ManagedClusterBootstrapProfile(
            artifact_source=CONST_ARTIFACT_SOURCE_DIRECT,
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            dns_prefix="testname-testrgname-1234-5",
            kubernetes_version="",
            addon_profiles={},
            enable_rbac=True,
            agent_pool_profiles=[ground_truth_agentpool_1],
            linux_profile=linux_profile_1,
            network_profile=network_profile_1,
            identity=identity_1,
            storage_profile=storage_profile_1,
            sku=baseSKU,
            disable_local_accounts=False,
            bootstrap_profile=bootstrap_profile_1,
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_1.context.raw_param.print_usage_statistics()

    def test_check_is_postprocessing_required(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), False)
        dec_1.context.set_intermediate("monitoring_addon_enabled", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_1.context.remove_intermediate("monitoring_addon_enabled")
        dec_1.context.set_intermediate("ingress_appgw_addon_enabled", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_1.context.remove_intermediate("ingress_appgw_addon_enabled")
        dec_1.context.set_intermediate("virtual_node_addon_enabled", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_1.context.remove_intermediate("virtual_node_addon_enabled")
        dec_1.context.set_intermediate("need_post_creation_vnet_permission_granting", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_managed_identity": True, "attach_acr": ACR_ID},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        self.assertEqual(dec_2.check_is_postprocessing_required(mc_2), True)

    def test_immediate_processing_after_request(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"vnet_subnet_id": "test_vnet_subnet_id"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_1.context.set_intermediate("need_post_creation_vnet_permission_granting", True)
        self.client.get = Mock(return_value=Mock(identity=Mock(principal_id="test_principal_id")))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_role_assignment", return_value=False
        ) as mock_add:
            dec_1.immediate_processing_after_request(mc_1)
        mock_add.assert_called_once_with(
            self.cmd,
            "Network Contributor",
            "test_principal_id",
            scope="test_vnet_subnet_id",
            is_service_principal=False,
        )

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_2.context.set_intermediate("need_post_creation_vnet_permission_granting", True)
        dec_2.context.set_intermediate(
            "byo_hosted_system_subnets_pending_grant",
            ["test_system_subnet_id", "test_node_subnet_id", "test_api_subnet_id"],
        )
        self.client.get = Mock(return_value=Mock(identity=Mock(principal_id="test_principal_id")))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_role_assignment", return_value=True
        ) as mock_add:
            dec_2.immediate_processing_after_request(mc_2)
        mock_add.assert_has_calls([
            call(
                self.cmd,
                "Network Contributor",
                "test_principal_id",
                scope="test_system_subnet_id",
                is_service_principal=False,
            ),
            call(
                self.cmd,
                "Network Contributor",
                "test_principal_id",
                scope="test_node_subnet_id",
                is_service_principal=False,
            ),
            call(
                self.cmd,
                "Network Contributor",
                "test_principal_id",
                scope="test_api_subnet_id",
                is_service_principal=False,
            ),
        ])
        self.assertEqual(mock_add.call_count, 3)

    def test_postprocessing_after_mc_created(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_msi_auth_for_monitoring": False},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_1.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch("azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_monitoring_role_assignment"
        ) as mock_add:
            dec_1.postprocessing_after_mc_created(mc_1)
        mock_add.assert_called_once_with(mc_1, ANY, self.cmd)

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
                "enable_addons": "monitoring"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_2 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_2,
            },
        )
        dec_2.context.attach_mc(mc_2)
        dec_2.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile_2 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_2
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure:
            dec_2.postprocessing_after_mc_created(mc_2)
        mock_ensure.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_2,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=False,
            create_dcra=True,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=None,
            ampls_resource_id=None,
            enable_high_log_scale_mode=None,
        )

        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"vnet_subnet_id": "test_vnet_subnet_id", "enable_managed_identity": True, "attach_acr": ACR_ID},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_3.context.set_intermediate("ingress_appgw_addon_enabled", True)
        dec_3.context.set_intermediate("virtual_node_addon_enabled", True)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_ingress_appgw_addon_role_assignment"
        ) as mock_add_ingress_3, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_virtual_node_role_assignment"
        ) as mock_add_virtual_3:
            dec_3.postprocessing_after_mc_created(mc_3)
        mock_add_ingress_3.assert_called_once_with(mc_3, self.cmd)
        mock_add_virtual_3.assert_called_once_with(self.cmd, mc_3, "test_vnet_subnet_id")

        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_managed_identity": True, "attach_acr": ACR_ID},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            identity_profile={
                "kubeletidentity": self.models.UserAssignedIdentity(
                    client_id="test_client_id", object_id="test_object_id"
                )
            },
        )
        dec_4.context.attach_mc(mc_4)
        mock_profile_4 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_4
        ), patch("azure.cli.command_modules.acs.managed_cluster_decorator.ensure_aks_acr") as mock_ensure_4:
            dec_4.postprocessing_after_mc_created(mc_4)
        mock_ensure_4.assert_called_once_with(
            self.cmd,
            assignee="test_object_id",
            acr_name_or_id=ACR_ID,
            subscription_id="1234-5678-9012",
            is_service_principal=False,
            assignee_principal_type=None,
        )

        # Case 5: Create with enable_high_log_scale_mode=True + CNL
        # Verifies HLSM is passed through to ensure_container_insights_for_monitoring
        dec_5 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
                "enable_addons": "monitoring",
                "enable_container_network_logs": True,
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_5 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_5,
            },
        )
        dec_5.context.attach_mc(mc_5)
        dec_5.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile_5 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_5
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure_5:
            dec_5.postprocessing_after_mc_created(mc_5)
        mock_ensure_5.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_5,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=False,
            create_dcra=True,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=None,
            ampls_resource_id=None,
            enable_high_log_scale_mode=True,
        )

        # Case 6: Automatic SKU enables monitoring by default without --enable-addons,
        # so the DCR association must still be created
        dec_6 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
                "sku": CONST_MANAGED_CLUSTER_SKU_NAME_AUTOMATIC,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_6 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_6,
            },
        )
        dec_6.context.attach_mc(mc_6)
        dec_6.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile_6 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_6
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure_6:
            dec_6.postprocessing_after_mc_created(mc_6)
        mock_ensure_6.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_6,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=False,
            create_dcra=True,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=None,
            ampls_resource_id=None,
            enable_high_log_scale_mode=None,
        )

        # Case 7: non-Automatic SKU without --enable-addons or --enable-azure-monitor-logs
        # skips DCR association
        dec_7 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(enabled=True, config={}),
            },
        )
        dec_7.context.attach_mc(mc_7)
        dec_7.context.set_intermediate("monitoring_addon_enabled", True)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure_7:
            dec_7.postprocessing_after_mc_created(mc_7)
        mock_ensure_7.assert_not_called()

    def test_put_mc(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_msi_auth_for_monitoring": False},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.sdk_no_wait",
            return_value=mc_1,
        ):
            self.assertEqual(dec_1.put_mc(mc_1), mc_1)

        dec_1.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch("azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_monitoring_role_assignment"
        ) as mock_add, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.LongRunningOperation",
            return_value=Mock(return_value=mc_1),
        ):
            self.assertEqual(dec_1.put_mc(mc_1), mc_1)
        mock_add.assert_called_once_with(mc_1, ANY, self.cmd)

    def test_create_mc(self):
        # raise exception
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.create_mc(None)

        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        err_1 = HttpResponseError(message="not found in Active Directory tenant")
        # fail on mock HttpResponseError, max retry exceeded
        with self.assertRaises(AzCLIError), patch("time.sleep"), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterCreateDecorator.put_mc",
            side_effect=err_1,
        ):
            dec_1.create_mc(mc_1)

        # raise exception
        resp = Mock(
            reason="error reason",
            status_code=500,
            text=Mock(return_value="error text"),
        )
        err_2 = HttpResponseError(response=resp)
        # fail on mock HttpResponseError
        with self.assertRaises(AzureInternalError), patch("time.sleep"), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterCreateDecorator.put_mc",
            side_effect=[err_1, err_2],
        ):
            dec_1.create_mc(mc_1)

        # return mc
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterCreateDecorator.put_mc",
            return_value=mc_1,
        ):
            self.assertEqual(dec_1.create_mc(mc_1), mc_1)

    def test_set_up_http_proxy_config(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"http_proxy_config": get_test_data_file_path("httpproxyconfig.json")},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.set_up_http_proxy_config(None)
        dec_mc_1 = dec_1.set_up_http_proxy_config(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            http_proxy_config={
                "httpProxy": "http://cli-proxy-vm:3128/",
                "httpsProxy": "http://cli-proxy-vm:3128/",
                "noProxy": ["localhost", "127.0.0.1"],
                "trustedCa": "LS0tLS1CRUdJTiBDRVJUSUZJQ0FURS0tLS0tCk1JSUZHekNDQXdPZ0F3SUJBZ0lVT1FvajhDTFpkc2Vscjk3cnZJd3g1T0xEc3V3d0RRWUpLb1pJaHZjTkFRRUwKQlFBd0Z6RVZNQk1HQTFVRUF3d01ZMnhwTFhCeWIzaDVMWFp0TUI0WERUSXlNRE13T0RFMk5EUTBOMW9YRFRNeQpNRE13TlRFMk5EUTBOMW93RnpFVk1CTUdBMVVFQXd3TVkyeHBMWEJ5YjNoNUxYWnRNSUlDSWpBTkJna3Foa2lHCjl3MEJBUUVGQUFPQ0FnOEFNSUlDQ2dLQ0FnRUEvTVB0VjVCVFB0NmNxaTRSZE1sbXIzeUlzYTJ1anpjaHh2NGgKanNDMUR0blJnb3M1UzQxUEgwcmkrM3RUU1ZYMzJ5cndzWStyRDFZUnVwbTZsbUU3R2hVNUkwR2k5b3prU0YwWgpLS2FKaTJveXBVL0ZCK1FQcXpvQ1JzTUV3R0NibUtGVmw4VnVoeW5kWEs0YjRrYmxyOWJsL2V1d2Q3TThTYnZ6CldVam5lRHJRc2lJc3J6UFQ0S0FaTHFjdHpEZTRsbFBUN1lLYTMzaGlFUE9mdldpWitkcWthUUE5UDY0eFhTeW4KZkhYOHVWQUozdUJWSmVHeEQwcGtOSjdqT3J5YVV1SEh1Y1U4UzltSWpuS2pBQjVhUGpMSDV4QXM2bG1iMzEyMgp5KzF0bkVBbVhNNTBEK1VvRWpmUzZIT2I1cmRpcVhHdmMxS2JvS2p6a1BDUnh4MmE3MmN2ZWdVajZtZ0FKTHpnClRoRTFsbGNtVTRpemd4b0lNa1ZwR1RWT0xMbjFWRkt1TmhNWkN2RnZLZ25Lb0F2M0cwRlVuZldFYVJSalNObUQKTFlhTURUNUg5WnQycERJVWpVR1N0Q2w3Z1J6TUVuWXdKTzN5aURwZzQzbzVkUnlzVXlMOUpmRS9OaDdUZzYxOApuOGNKL1c3K1FZYllsanVyYXA4cjdRRlNyb2wzVkNoRkIrT29yNW5pK3ZvaFNBd0pmMFVsTXBHM3hXbXkxVUk0ClRGS2ZGR1JSVHpyUCs3Yk53WDVoSXZJeTVWdGd5YU9xSndUeGhpL0pkeHRPcjJ0QTVyQ1c3K0N0Z1N2emtxTkUKWHlyN3ZrWWdwNlk1TFpneTR0VWpLMEswT1VnVmRqQk9oRHBFenkvRkY4dzFGRVZnSjBxWS9yV2NMa0JIRFQ4Ugp2SmtoaW84Q0F3RUFBYU5mTUYwd0Z3WURWUjBSQkJBd0RvSU1ZMnhwTFhCeWIzaDVMWFp0TUJJR0ExVWRFd0VCCi93UUlNQVlCQWY4Q0FRQXdEd1lEVlIwUEFRSC9CQVVEQXdmbmdEQWRCZ05WSFNVRUZqQVVCZ2dyQmdFRkJRY0QKQWdZSUt3WUJCUVVIQXdFd0RRWUpLb1pJaHZjTkFRRUxCUUFEZ2dJQkFBb21qQ3lYdmFRT3hnWUs1MHNYTEIyKwp3QWZkc3g1bm5HZGd5Zmc0dXJXMlZtMTVEaEd2STdDL250cTBkWXkyNE4vVWJHN1VEWHZseUxJSkZxMVhQN25mCnBaRzBWQ2paNjlibXhLbTNaOG0wL0F3TXZpOGU5ZWR5OHY5a05CQ3dMR2tIYkE4WW85Q0lpUWdlbGZwcDF2VWgKYm5OQmhhRCtpdTZDZmlDTHdnSmIvaXc3ZW8vQ3lvWnF4K3RqWGFPMnpYdm00cC8rUUlmQU9ndEdRTEZVOGNmWgovZ1VyVHE1Z0ZxMCtQOUd5V3NBVEpGNnE3TDZXWlpqME91VHNlN2Y0Q1NpajZNbk9NTXhBK0pvYWhKejdsc1NpClRKSEl3RXA1ci9SeWhweWVwUXhGWWNVSDVKSmY5cmFoWExXWmkrOVRqeFNNMll5aHhmUlBzaVVFdUdEb2s3OFEKbS9RUGlDaTlKSmIxb2NtVGpBVjh4RFNob2NpdlhPRnlobjZMbjc3dkxqWStBYXZ0V0RoUXRocHVQeHNMdFZ6bQplMFNIMTFkRUxSdGI3NG1xWE9yTzdmdS8rSUJzM0pxTEUvVSt4dXhRdHZHOHZHMXlES0hIU1pxUzJoL1dzNGw0Ck5pQXNoSGdlaFFEUEJjWTl3WVl6ZkJnWnBPVU16ZERmNTB4K0ZTbFk0M1dPSkp6U3VRaDR5WjArM2t5Z3VDRjgKcm5NTFNjZXlTNGNpNExtSi9LQ1N1R2RmNlhWWXo4QkU5Z2pqanBDUDZxeTBVbFJlZldzL2lnL3djSysyYkYxVApuL1l2KzZnWGVDVEhKNzVxRElQbHA3RFJVVWswZmJNajRiSWthb2dXV2s0emYydThteFpMYTBsZVBLTktaTi9tCkdDdkZ3cjNlaSt1LzhjenA1RjdUCi0tLS0tRU5EIENFUlRJRklDQVRFLS0tLS0K",
            },
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_azure_keyvault_kms(self):
        key_id = "https://fakekeyvault.vault.azure.net/keys/fakekeyname"
        key_vault_resource_id = (
            "/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/"
            "providers/Microsoft.KeyVault/vaults/foo"
        )

        # no kms related changes
        dec_0 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.set_up_azure_keyvault_kms(mc_0)
        self.assertEqual(dec_mc_0, self.models.ManagedCluster(location="test_location"))

        # pmk only
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "kms_infrastructure_encryption": "Enabled",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_azure_keyvault_kms(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                kubernetes_resource_object_encryption_profile=(
                    self.models.KubernetesResourceObjectEncryptionProfile(infrastructure_encryption="Enabled")
                ),
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # unset pmk should not set the encryption profile
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "kms_infrastructure_encryption": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_azure_keyvault_kms(mc_2)
        self.assertEqual(dec_mc_2, self.models.ManagedCluster(location="test_location"))

        # pmk and cmk, the key vault resource id is set even with "Public" network access
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "kms_infrastructure_encryption": "Enabled",
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_id": key_id,
                "azure_keyvault_kms_key_vault_network_access": "Public",
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_azure_keyvault_kms(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                kubernetes_resource_object_encryption_profile=(
                    self.models.KubernetesResourceObjectEncryptionProfile(infrastructure_encryption="Enabled")
                ),
                azure_key_vault_kms=self.models.AzureKeyVaultKms(
                    enabled=True,
                    key_id=key_id,
                    key_vault_network_access="Public",
                    key_vault_resource_id=key_vault_resource_id,
                ),
            ),
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # cmk only with "Public" network access, the key vault resource id is not set
        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_id": key_id,
                "azure_keyvault_kms_key_vault_network_access": "Public",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.set_up_azure_keyvault_kms(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                azure_key_vault_kms=self.models.AzureKeyVaultKms(
                    enabled=True,
                    key_id=key_id,
                    key_vault_network_access="Public",
                ),
            ),
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

    def test_set_up_image_cleaner(self):
        dec_0 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.set_up_image_cleaner(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_image_cleaner": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_image_cleaner(mc_1)

        ground_truth_image_cleaner_profile_1 = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=7*24,
        )
        ground_truth_security_profile_1 = self.models.ManagedClusterSecurityProfile(
            image_cleaner=ground_truth_image_cleaner_profile_1,
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            security_profile=ground_truth_security_profile_1,
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_image_cleaner": True,
                "image_cleaner_interval_hours": 24
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_image_cleaner(mc_2)

        ground_truth_image_cleaner_profile_2 = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=24,
        )
        ground_truth_security_profile_2 = self.models.ManagedClusterSecurityProfile(
            image_cleaner=ground_truth_image_cleaner_profile_2,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=ground_truth_security_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_set_up_static_egress_gateway(self):
        dec_0 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.set_up_static_egress_gateway(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_static_egress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="kubenet"
            ),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_static_egress_gateway(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="kubenet",
                static_egress_gateway_profile=self.models.ManagedClusterStaticEgressGatewayProfile(
                    enabled=True,
                ),
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_static_egress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        with self.assertRaises(UnknownError):
            dec_2.set_up_static_egress_gateway(mc_2)

    def test_set_up_node_provisioning_profile(self):
        dec_0 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # Not specified case
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.set_up_node_provisioning_profile(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Set Mode to Auto
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "node_provisioning_mode": "Auto",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_node_provisioning_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            node_provisioning_profile=self.models.ManagedClusterNodeProvisioningProfile(
                mode="Auto",
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Set Mode to Auto and DefaultPools to None
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "node_provisioning_mode": "Auto",
                "node_provisioning_default_pools": "None",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_node_provisioning_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            node_provisioning_profile=self.models.ManagedClusterNodeProvisioningProfile(
                mode="Auto",
                default_node_pools="None",
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_set_up_upstream_kubescheduler_user_configuration(self):
        # Test default behavior - no configuration
        dec_0 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.set_up_upstream_kubescheduler_user_configuration(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Test enabling upstream kubescheduler user configuration
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_upstream_kubescheduler_user_configuration": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_upstream_kubescheduler_user_configuration(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.MANAGED_BY_CRD
                )
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Test with existing scheduler profile
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_upstream_kubescheduler_user_configuration": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.DEFAULT
                )
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_upstream_kubescheduler_user_configuration(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.MANAGED_BY_CRD
                )
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)


class AKSManagedClusterUpdateDecoratorTestCase(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def test_init(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        self.assertIsNotNone(dec_1.models)
        self.assertIsNotNone(dec_1.context)
        self.assertIsNotNone(dec_1.agentpool_decorator)
        self.assertIsNotNone(dec_1.agentpool_context)

    def test_check_raw_parameters(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on no updated parameter provided
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=False,
        ), self.assertRaises(RequiredArgumentMissingError):
            dec_1.check_raw_parameters()

        # unless user says they want to reconcile
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=True,
        ):
            dec_1.check_raw_parameters()

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "cluster_autoscaler_profile": {},
                "api_server_authorized_ip_ranges": "",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec_2.check_raw_parameters()

    def test_check_raw_parameters_explicit_false_three_state_flags(self):
        # three-state flags explicitly set to false are a real update request,
        # they must not be mistaken for "no argument specified"
        for param in ("enable_syslog", "enable_high_log_scale_mode"):
            with self.subTest(param=param):
                dec = AKSManagedClusterUpdateDecorator(
                    self.cmd,
                    self.client,
                    {param: False},
                    ResourceType.MGMT_CONTAINERSERVICE,
                )
                with patch(
                    "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
                    return_value=False,
                ) as prompt:
                    dec.check_raw_parameters()
                prompt.assert_not_called()

    def test_ensure_mc(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1._ensure_mc(None)
        mc_1 = self.models.ManagedCluster(location="test_location")
        # fail on inconsistent mc with internal context
        with self.assertRaises(CLIInternalError):
            dec_1._ensure_mc(mc_1)

    def test_fetch_mc(self):
        mock_mc = self.models.ManagedCluster(
            location="test_location",
        )
        self.client.get = Mock(return_value=mock_mc)
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "name": "test_cluster",
                "resource_group_name": "test_rg_name",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec_mc = dec_1.fetch_mc()
        ground_truth_mc = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc, ground_truth_mc)
        self.assertEqual(dec_mc, dec_1.context.mc)
        self.client.get.assert_called_once_with("test_rg_name", "test_cluster")

    def test_update_storage_profile(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"disable_disk_driver": True, "disable_file_driver": True, "enable_blob_driver": True, "disable_snapshot_controller": True, "yes": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        storage_profile_1 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=self.models.ManagedClusterStorageProfileDiskCSIDriver(enabled=True),
            file_csi_driver=self.models.ManagedClusterStorageProfileFileCSIDriver(enabled=True),
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(enabled=False),
            snapshot_controller=self.models.ManagedClusterStorageProfileSnapshotController(enabled=False),
        )
        mc_1 = self.models.ManagedCluster(location="test_location", storage_profile=storage_profile_1)
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_storage_profile(mc_1)
        ground_truth_storage_profile_1 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=self.models.ManagedClusterStorageProfileDiskCSIDriver(enabled=False),
            file_csi_driver=self.models.ManagedClusterStorageProfileFileCSIDriver(enabled=False),
            snapshot_controller=self.models.ManagedClusterStorageProfileSnapshotController(enabled=False),
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(enabled=True),
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", storage_profile=ground_truth_storage_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_disk_driver": True, "enable_file_driver": True, "enable_snapshot_controller": True, "disable_blob_driver": True, "yes": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        storage_profile_2 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=self.models.ManagedClusterStorageProfileDiskCSIDriver(enabled=False),
            file_csi_driver=self.models.ManagedClusterStorageProfileFileCSIDriver(enabled=False),
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(enabled=True),
            snapshot_controller=self.models.ManagedClusterStorageProfileSnapshotController(enabled=False),
        )
        mc_2 = self.models.ManagedCluster(location="test_location", storage_profile=storage_profile_2)
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_storage_profile(mc_2)
        ground_truth_storage_profile_2 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=self.models.ManagedClusterStorageProfileDiskCSIDriver(enabled=True),
            file_csi_driver=self.models.ManagedClusterStorageProfileFileCSIDriver(enabled=True),
            blob_csi_driver=self.models.ManagedClusterStorageProfileBlobCSIDriver(enabled=False),
            snapshot_controller=self.models.ManagedClusterStorageProfileSnapshotController(enabled=True),
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location", storage_profile=ground_truth_storage_profile_2
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_update_upgrade_settings(self):
        # Should not update mc if unset
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,

        )
        mc_0 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings()
        )
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_upgrade_settings(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings()
        )
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    force_upgrade=True,
                    until=parse("2023-04-01T13:00:00Z")
                )
            )
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_upgrade_settings(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    force_upgrade=True,
                    until=parse("2023-04-01T13:00:00Z")
                )
            )
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # force_upgrade false
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"disable_force_upgrade": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    force_upgrade=True,
                    until=parse("2099-04-01T13:00:00Z")
                )
            )
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_upgrade_settings(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    force_upgrade=False,
                    until=parse("2099-04-01T13:00:00Z")
                )
            )
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # force_upgrade true
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_force_upgrade": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_upgrade_settings(mc_3)
        self.assertEqual(dec_mc_3.upgrade_settings.override_settings.force_upgrade, True)
        self.assertGreater(dec_mc_3.upgrade_settings.override_settings.until.timestamp(), (datetime.datetime.utcnow() + datetime.timedelta(days=2)).timestamp())
        self.assertLess(dec_mc_3.upgrade_settings.override_settings.until.timestamp(), (datetime.datetime.utcnow() + datetime.timedelta(days=4)).timestamp())

        # Set Until
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"upgrade_override_until": "2023-04-01T13:00:00Z"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    until=parse("2023-01-01T13:00:00Z")
                )
            )
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_upgrade_settings(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    until=parse("2023-04-01T13:00:00Z")
                )
            )
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        # Set both fields
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_force_upgrade": True,
             "upgrade_override_until": "2023-04-01T13:00:00Z"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    force_upgrade=True,
                    until=parse("2023-05-01T13:00:00Z")
                )
            )
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_upgrade_settings(mc_5)
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    force_upgrade=True,
                    until=parse("2023-04-01T13:00:00Z")
                )
            )
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)

        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"upgrade_override_until": "abc"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            upgrade_settings=self.models.ClusterUpgradeSettings(
                override_settings = self.models.UpgradeOverrideSettings(
                    until=parse("2023-05-01T13:00:00Z")
                )
            )
        )
        dec_6.context.attach_mc(mc_6)
        with self.assertRaises(InvalidArgumentValueError):
            dec_6.update_upgrade_settings(mc_6)

    def test_update_agentpool_profile(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "update_cluster_autoscaler": True,
                "enable_cluster_autoscaler": False,
                "disable_cluster_autoscaler": False,
                "min_count": 3,
                "max_count": 10,
                "nodepool_labels": {"key1": "value1", "key2": "value2"},
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        agentpool_profile_1 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool1",
            count=3,
            enable_auto_scaling=True,
            min_count=1,
            max_count=5,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[agentpool_profile_1],
        )
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_agentpool_profile(None)
        dec_mc_1 = dec_1.update_agentpool_profile(mc_1)

        ground_truth_agentpool_profile_1 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool1",
            count=3,
            enable_auto_scaling=True,
            min_count=3,
            max_count=10,
            node_labels={"key1": "value1", "key2": "value2"},
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[ground_truth_agentpool_profile_1],
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "update_cluster_autoscaler": False,
                "enable_cluster_autoscaler": False,
                "disable_cluster_autoscaler": False,
                "min_count": None,
                "max_count": None,
                "nodepool_labels": {},
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        agentpool_profile_21 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool1",
            node_labels={"key1": "value1", "key2": "value2"},
        )
        agentpool_profile_22 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool2",
            node_labels={"key1": "value1", "key2": "value2"},
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[agentpool_profile_21, agentpool_profile_22],
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_agentpool_profile(mc_2)

        ground_truth_agentpool_profile_21 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool1",
            node_labels={},
        )
        ground_truth_agentpool_profile_22 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool2",
            node_labels={},
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[ground_truth_agentpool_profile_21, ground_truth_agentpool_profile_22],
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        # fail on incomplete mc object (no agent pool profiles)
        with self.assertRaises(UnknownError):
            dec_3.update_agentpool_profile(mc_3)

    def test_update_auto_scaler_profile(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "cluster_autoscaler_profile": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            auto_scaler_profile=self.models.ManagedClusterPropertiesAutoScalerProfile(
                scan_interval="10s",
            ),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_auto_scaler_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            auto_scaler_profile=self.models.ManagedClusterPropertiesAutoScalerProfile(
                scan_interval="10s",
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "cluster_autoscaler_profile": {},
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            auto_scaler_profile=self.models.ManagedClusterPropertiesAutoScalerProfile(
                scan_interval="10s",
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_auto_scaler_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            auto_scaler_profile={},
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_update_tags(self):
        # default value in `aks_create`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "tags": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            tags={"abc": "xyz"},
        )
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_tags(None)
        dec_mc_1 = dec_1.update_tags(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            tags={"abc": "xyz"},
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom_value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "tags": {},
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            tags={"abc": "xyz"},
        )
        dec_2.context.attach_mc(mc_2)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_2.update_tags(None)
        dec_mc_2 = dec_2.update_tags(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            tags={},
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_process_attach_detach_acr(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "attach_acr": None,
                "detach_acr": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            identity_profile={
                "kubeletidentity": self.models.UserAssignedIdentity(
                    client_id="test_client_id", object_id="test_object_id"
                )
            },
        )
        dec_1.context.attach_mc(mc_1)
        dec_1.context.set_intermediate("subscription_id", "test_subscription_id")
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.process_attach_detach_acr(None)
        dec_1.process_attach_detach_acr(mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "attach_acr": ACR_ID,
                "detach_acr": "test_detach_acr",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            identity_profile={
                "kubeletidentity": self.models.UserAssignedIdentity(
                    client_id="test_client_id", object_id="test_object_id"
                )
            },
        )
        dec_2.context.attach_mc(mc_2)
        dec_2.context.set_intermediate("subscription_id", "test_subscription_id")
        with patch("azure.cli.command_modules.acs.managed_cluster_decorator.ensure_aks_acr") as ensure_acr:
            dec_2.process_attach_detach_acr(mc_2)
            ensure_acr.assert_has_calls(
                [
                    call(
                        self.cmd,
                        assignee="test_object_id",
                        acr_name_or_id=ACR_ID,
                        subscription_id="test_subscription_id",
                        is_service_principal=False,
                        assignee_principal_type=None,
                    ),
                    call(
                        self.cmd,
                        assignee="test_object_id",
                        acr_name_or_id="test_detach_acr",
                        subscription_id="test_subscription_id",
                        detach=True,
                        is_service_principal=False,
                        assignee_principal_type=None,
                    ),
                ]
            )

    def test_update_sku(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "tier": "free",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(
                name="Base",
                tier="Free",
            ),
        )
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_sku(None)
        dec_mc_1 = dec_1.update_sku(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(
                name="Base",
                tier="Free",
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "tier": "free",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(
                name="Base",
                tier="Standard",
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_sku(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(
                name="Base",
                tier="Free",
            ),
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # custom value
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "tier": "standard",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(
                name="Base",
                tier="Free",
            ),
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_sku(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(
                name="Base",
                tier="Standard",
            ),
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)
    
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"sku": "automatic", "tier": "standard"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            sku=None,
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_sku(mc_5)
        automaticSKU = self.models.ManagedClusterSKU(name="Automatic", tier="Standard")
        expect_mc_5 = self.models.ManagedCluster(
            location="test_location",
            sku=automaticSKU,
        )
        self.assertEqual(dec_mc_5, expect_mc_5)

        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            sku=None,
        )
        dec_6.context.attach_mc(mc_6)
        dec_mc_6 = dec_6.update_sku(mc_6)
        baseSKU = self.models.ManagedClusterSKU(name="Base", tier="Free")
        expect_mc_6 = self.models.ManagedCluster(
            location="test_location",
            sku=baseSKU,
        )
        self.assertEqual(dec_mc_6, expect_mc_6)

    def test_update_load_balancer_profile(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "load_balancer_sku": None,
                "load_balancer_managed_outbound_ip_count": None,
                "load_balancer_outbound_ips": None,
                "load_balancer_outbound_ip_prefixes": None,
                "load_balancer_outbound_ports": None,
                "load_balancer_idle_timeout": None,
            },
            resource_type=ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_load_balancer_profile(None)

        load_balancer_profile_1 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile()
        network_profile_1 = self.models.ContainerServiceNetworkProfile(
            load_balancer_profile=load_balancer_profile_1,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile_1,
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_load_balancer_profile(mc_1)

        ground_truth_load_balancer_profile_1 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile()
        ground_truth_network_profile_1 = self.models.ContainerServiceNetworkProfile(
            load_balancer_profile=ground_truth_load_balancer_profile_1,
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=ground_truth_network_profile_1,
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        # fail on incomplete mc object (no network profile)
        with self.assertRaises(UnknownError):
            dec_2.update_load_balancer_profile(mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "load_balancer_sku": None,
                "load_balancer_managed_outbound_ip_count": None,
                "load_balancer_outbound_ips": None,
                "load_balancer_outbound_ip_prefixes": "test_ip_prefix_1,test_ip_prefix_2",
                "load_balancer_outbound_ports": 20,
                "load_balancer_idle_timeout": 30,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        load_balancer_profile_3 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            outbound_i_ps=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileOutboundIPs(
                public_i_ps=[
                    self.models.load_balancer_models.ResourceReference(id="test_ip_1"),
                    self.models.load_balancer_models.ResourceReference(id="test_ip_2"),
                ]
            ),
            allocated_outbound_ports=5,
        )
        network_profile_3 = self.models.ContainerServiceNetworkProfile(
            load_balancer_profile=load_balancer_profile_3,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=network_profile_3,
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_load_balancer_profile(mc_3)

        ground_truth_load_balancer_profile_3 = self.models.load_balancer_models.ManagedClusterLoadBalancerProfile(
            outbound_ip_prefixes=self.models.load_balancer_models.ManagedClusterLoadBalancerProfileOutboundIPPrefixes(
                public_ip_prefixes=[
                    self.models.load_balancer_models.ResourceReference(id="test_ip_prefix_1"),
                    self.models.load_balancer_models.ResourceReference(id="test_ip_prefix_2"),
                ]
            ),
            allocated_outbound_ports=20,
            idle_timeout_in_minutes=30,
        )
        ground_truth_network_profile_3 = self.models.ContainerServiceNetworkProfile(
            load_balancer_profile=ground_truth_load_balancer_profile_3,
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=ground_truth_network_profile_3,
        )
        print(dec_mc_3.network_profile.load_balancer_profile)
        print(ground_truth_mc_3.network_profile.load_balancer_profile)
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_update_network_profile_load_balancer_sku(self):
        # default (no update)
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku=CONST_LOAD_BALANCER_SKU_BASIC
            ),
        )
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_network_profile(None)
        dec_mc_1 = dec_1.update_network_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku=CONST_LOAD_BALANCER_SKU_BASIC
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # upgrade from basic to standard
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"load_balancer_sku": CONST_LOAD_BALANCER_SKU_STANDARD},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku=CONST_LOAD_BALANCER_SKU_BASIC
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_network_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku=CONST_LOAD_BALANCER_SKU_STANDARD
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_update_nat_gateway_profile(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "nat_gateway_managed_outbound_ip_count": None,
                "nat_gateway_idle_timeout": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_nat_gateway_profile(None)

        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                nat_gateway_profile=self.models.nat_gateway_models.ManagedClusterNATGatewayProfile(),
                load_balancer_sku="standard",
                outbound_type="managedNATGateway",
            ),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_nat_gateway_profile(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                nat_gateway_profile=self.models.nat_gateway_models.ManagedClusterNATGatewayProfile(),
                load_balancer_sku="standard",
                outbound_type="managedNATGateway",
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "nat_gateway_managed_outbound_ip_count": 5,
                "nat_gateway_idle_timeout": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        # fail on incomplete mc object (no network profile)
        with self.assertRaises(UnknownError):
            dec_2.update_nat_gateway_profile(mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "nat_gateway_managed_outbound_ip_count": 5,
                "nat_gateway_idle_timeout": 30,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                nat_gateway_profile=self.models.nat_gateway_models.ManagedClusterNATGatewayProfile(
                    managed_outbound_ip_profile=self.models.nat_gateway_models.ManagedClusterManagedOutboundIPProfile(
                        count=10
                    ),
                    idle_timeout_in_minutes=20,
                ),
                load_balancer_sku="standard",
                outbound_type="managedNATGateway"
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_nat_gateway_profile(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                nat_gateway_profile=self.models.nat_gateway_models.ManagedClusterNATGatewayProfile(
                    managed_outbound_ip_profile=self.models.nat_gateway_models.ManagedClusterManagedOutboundIPProfile(
                        count=5
                    ),
                    idle_timeout_in_minutes=30,
                ),
                load_balancer_sku="standard",
                outbound_type="managedNATGateway"
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_update_outbound_type(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "outbound_type": "managedNATGateway",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_outbound_type_in_network_profile(None)
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku="standard",
                outbound_type="loadBalancer",
            ),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_outbound_type_in_network_profile(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku="standard",
                outbound_type="managedNATGateway",
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "vnet_subnet_id": "test_vnet_subnet_id",
                "outbound_type": "managedNATGateway"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        with self.assertRaises(CLIInternalError):
            dec_1.update_outbound_type_in_network_profile(dec_2)

    def test_update_disable_local_accounts(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_local_accounts": False,
                "enable_local_accounts": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_disable_local_accounts(None)

        mc_1 = self.models.ManagedCluster(
            location="test_location",
            disable_local_accounts=True,
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_disable_local_accounts(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            disable_local_accounts=True,
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_local_accounts": True,
                "enable_local_accounts": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_2 = self.models.ManagedCluster(
            location="test_location",
            disable_local_accounts=False,
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_disable_local_accounts(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            disable_local_accounts=True,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_local_accounts": False,
                "enable_local_accounts": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_3 = self.models.ManagedCluster(
            location="test_location",
            disable_local_accounts=True,
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_disable_local_accounts(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            disable_local_accounts=False,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_update_api_server_access_profile_with_service_tags(self):
        for enable_vnet_integration in (False, True):
            mc = self.models.ManagedCluster(
                location="test_location",
                api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                    authorized_ip_ranges=[],
                    enable_private_cluster=False,
                    enable_vnet_integration=enable_vnet_integration,
                ),
            )
            for ip_ranges, expected in (
                ("AzureCloud.EastUS2, 193.168.1.0/24", ["AzureCloud.EastUS2", "193.168.1.0/24"]),
                (None, ["AzureCloud.EastUS2", "193.168.1.0/24"]),
                ("Storage", ["Storage"]),
                ("", []),
            ):
                validate_ip_ranges(Mock(api_server_authorized_ip_ranges=ip_ranges))
                dec = AKSManagedClusterUpdateDecorator(
                    self.cmd,
                    self.client,
                    {"api_server_authorized_ip_ranges": ip_ranges},
                    ResourceType.MGMT_CONTAINERSERVICE,
                )
                dec.context.attach_mc(mc)
                mc = dec.update_api_server_access_profile(mc)

                self.assertEqual(
                    mc.as_dict()["properties"]["apiServerAccessProfile"]["authorizedIPRanges"],
                    expected,
                )
                self.assertEqual(mc.api_server_access_profile.enable_vnet_integration, enable_vnet_integration)

    def test_update_api_server_access_profile(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": None,
                "disable_public_fqdn": False,
                "enable_public_fqdn": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_api_server_access_profile(None)

        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_api_server_access_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            properties={},
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": "",
                "disable_public_fqdn": True,
                "enable_public_fqdn": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        api_server_access_profile_2 = self.models.ManagedClusterAPIServerAccessProfile(
            authorized_ip_ranges=["test_ip_1", "test_ip_2"],
            enable_private_cluster=True,
            enable_private_cluster_public_fqdn=True,
            private_dns_zone=CONST_PRIVATE_DNS_ZONE_SYSTEM,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_2,
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_api_server_access_profile(mc_2)
        ground_truth_api_server_access_profile_2 = self.models.ManagedClusterAPIServerAccessProfile(
            authorized_ip_ranges=[],
            enable_private_cluster=True,
            enable_private_cluster_public_fqdn=False,
            private_dns_zone=CONST_PRIVATE_DNS_ZONE_SYSTEM,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=ground_truth_api_server_access_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "api_server_authorized_ip_ranges": None,
                "disable_public_fqdn": False,
                "enable_public_fqdn": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        api_server_access_profile_3 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=True,
            enable_private_cluster_public_fqdn=False,
            private_dns_zone=CONST_PRIVATE_DNS_ZONE_NONE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=api_server_access_profile_3,
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_api_server_access_profile(mc_3)
        ground_truth_api_server_access_profile_3 = self.models.ManagedClusterAPIServerAccessProfile(
            enable_private_cluster=True,
            enable_private_cluster_public_fqdn=True,
            private_dns_zone=CONST_PRIVATE_DNS_ZONE_NONE,
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=ground_truth_api_server_access_profile_3,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_update_windows_profile(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_ahub": False,
                "disable_ahub": False,
                "windows_admin_password": None,
                "enable_windows_gmsa": False,
                "gmsa_dns_server": None,
                "gmsa_root_domain_name": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_windows_profile(None)

        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_windows_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_ahub": True,
                "disable_ahub": False,
                "windows_admin_password": "test_admin_password",
                "enable_windows_gmsa": True,
                "gmsa_dns_server": "test_gmsa_dns_server",
                "gmsa_root_domain_name": "test_gmsa_root_domain_name",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        gmsa_profile_2 = self.models.WindowsGmsaProfile(
            enabled=True,
            dns_server="test_mc_gmsa_dns_server",
            root_domain_name="test_mc_gmsa_root_domain_name",
        )
        windows_profile_2 = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_mc_win_admin_name",
            admin_password="test_mc_win_admin_pd",
            gmsa_profile=gmsa_profile_2,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            windows_profile=windows_profile_2,
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_windows_profile(mc_2)

        ground_truth_gmsa_profile_2 = self.models.WindowsGmsaProfile(
            enabled=True,
            dns_server="test_gmsa_dns_server",
            root_domain_name="test_gmsa_root_domain_name",
        )
        ground_truth_windows_profile_2 = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_mc_win_admin_name",
            admin_password="test_admin_password",
            license_type="Windows_Server",
            gmsa_profile=ground_truth_gmsa_profile_2,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            windows_profile=ground_truth_windows_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_ahub": False,
                "disable_ahub": True,
                "windows_admin_password": None,
                "enable_windows_gmsa": False,
                "gmsa_dns_server": None,
                "gmsa_root_domain_name": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        windows_profile_3 = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_mc_win_admin_name",
            admin_password="test_mc_win_admin_pd",
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            windows_profile=windows_profile_3,
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_windows_profile(mc_3)

        ground_truth_windows_profile_3 = self.models.ManagedClusterWindowsProfile(
            # [SuppressMessage("Microsoft.Security", "CS002:SecretInNextLine", Justification="fake secrets in unit test")]
            admin_username="test_mc_win_admin_name",
            admin_password="test_mc_win_admin_pd",
            license_type="None",
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            windows_profile=ground_truth_windows_profile_3,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # custom value
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_ahub": True,
                "disable_ahub": False,
                "windows_admin_password": None,
                "enable_windows_gmsa": False,
                "gmsa_dns_server": None,
                "gmsa_root_domain_name": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_4.context.attach_mc(mc_4)
        # fail on incomplete mc object (no windows profile)
        with self.assertRaises(UnknownError):
            dec_4.update_windows_profile(mc_4)

        # custom value
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_ahub": False,
                "disable_ahub": False,
                "windows_admin_password": None,
                "enable_windows_gmsa": True,
                "gmsa_dns_server": None,
                "gmsa_root_domain_name": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_5.context.attach_mc(mc_5)
        # fail on incomplete mc object (no windows profile)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=True,
        ), self.assertRaises(UnknownError):
            dec_5.update_windows_profile(mc_5)

    def test_update_aad_profile(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_aad": False,
                "aad_tenant_id": None,
                "aad_admin_group_object_ids": None,
                "enable_azure_rbac": False,
                "disable_azure_rbac": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_aad_profile(None)

        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_aad_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_aad": True,
                "aad_tenant_id": None,
                "aad_admin_group_object_ids": None,
                "enable_azure_rbac": False,
                "disable_azure_rbac": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        aad_profile_2 = self.models.ManagedClusterAADProfile(
            managed=False,
        )
        mc_2 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_2)
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_aad_profile(mc_2)
        ground_truth_aad_profile_2 = self.models.ManagedClusterAADProfile(
            managed=True,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            aad_profile=ground_truth_aad_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_aad": False,
                "aad_tenant_id": "test_aad_tenant_id",
                "aad_admin_group_object_ids": "test_admin_1,test_admin_2",
                "enable_azure_rbac": True,
                "disable_azure_rbac": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        aad_profile_3 = self.models.ManagedClusterAADProfile(
            managed=True,
            enable_azure_rbac=False,
        )
        mc_3 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_3)
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_aad_profile(mc_3)
        ground_truth_aad_profile_3 = self.models.ManagedClusterAADProfile(
            managed=True,
            enable_azure_rbac=True,
            tenant_id="test_aad_tenant_id",
            admin_group_object_i_ds=["test_admin_1", "test_admin_2"],
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            aad_profile=ground_truth_aad_profile_3,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # custom value
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_aad": False,
                "aad_tenant_id": None,
                "aad_admin_group_object_ids": None,
                "enable_azure_rbac": False,
                "disable_azure_rbac": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        aad_profile_4 = self.models.ManagedClusterAADProfile(
            managed=True,
            tenant_id="test_aad_tenant_id",
            admin_group_object_i_ds=["test_admin_1", "test_admin_2"],
            enable_azure_rbac=True,
        )
        mc_4 = self.models.ManagedCluster(location="test_location", aad_profile=aad_profile_4)
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_aad_profile(mc_4)
        ground_truth_aad_profile_4 = self.models.ManagedClusterAADProfile(
            managed=True,
            tenant_id="test_aad_tenant_id",
            admin_group_object_i_ds=["test_admin_1", "test_admin_2"],
            enable_azure_rbac=False,
        )
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            aad_profile=ground_truth_aad_profile_4,
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

    def test_update_auto_upgrade_profile(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "auto_upgrade_channel": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_auto_upgrade_profile(None)

        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_auto_upgrade_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "auto_upgrade_channel": "stable",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_auto_upgrade_profile(mc_2)

        auto_upgrade_profile_2 = self.models.ManagedClusterAutoUpgradeProfile(upgrade_channel="stable")
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            auto_upgrade_profile=auto_upgrade_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_update_identity(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": False,
                "assign_identity": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_identity(None)

        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_identity(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Assigning a control plane identity implicitly enables managed identity.
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": False,
                "assign_identity": "test_assign_identity",
                "yes": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_2.context.attach_mc(mc_2)
        dec_2.update_identity(mc_2)
        self.assertEqual(mc_2.identity.type, "UserAssigned")
        self.assertEqual(list(mc_2.identity.user_assigned_identities), ["test_assign_identity"])

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "assign_identity": "test_assign_identity",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_3.context.attach_mc(mc_3)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=False,
        ):
            # fail on user does not confirm
            with self.assertRaises(DecoratorEarlyExitException):
                dec_3.update_identity(mc_3)

        # custom value
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "assign_identity": "test_assign_identity",
                "yes": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        identity_4 = self.models.ManagedClusterIdentity(type="SystemAssigned")
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_4,
        )
        dec_4.context.attach_mc(mc_4)
        dec_4.update_identity(mc_4)
        ground_truth_user_assigned_identity_4 = {
            "test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        ground_truth_identity_4 = self.models.ManagedClusterIdentity(
            type="UserAssigned",
            user_assigned_identities=ground_truth_user_assigned_identity_4,
        )
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            identity=ground_truth_identity_4,
        )
        self.assertEqual(mc_4, ground_truth_mc_4)

        # custom value
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "assign_identity": None,
                "yes": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        user_assigned_identity_5 = {
            "test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        identity_5 = self.models.ManagedClusterIdentity(
            type="UserAssigned",
            user_assigned_identities=user_assigned_identity_5,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_5,
        )
        dec_5.context.attach_mc(mc_5)
        dec_5.update_identity(mc_5)
        ground_truth_identity_5 = self.models.ManagedClusterIdentity(
            type="SystemAssigned",
        )
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            identity=ground_truth_identity_5,
        )
        self.assertEqual(mc_5, ground_truth_mc_5)
        # custom value
        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_managed_identity": True,
                "assign_identity": "test_assign_identity",
                "yes": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        user_assigned_identity_6 = {
            "original_test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        identity_6 = self.models.ManagedClusterIdentity(
            type="UserAssigned",
            user_assigned_identities=user_assigned_identity_6,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            identity=identity_6,
        )
        dec_6.context.attach_mc(mc_6)
        dec_6.update_identity(mc_6)
        ground_truth_user_assigned_identity_6 = {
            "test_assign_identity": self.models.ManagedServiceIdentityUserAssignedIdentitiesValue()
        }
        ground_truth_identity_6 = self.models.ManagedClusterIdentity(
            type="UserAssigned",
            user_assigned_identities=ground_truth_user_assigned_identity_6,
        )
        ground_truth_mc_6 = self.models.ManagedCluster(
            location="test_location",
            identity=ground_truth_identity_6,
        )
        self.assertEqual(mc_6, ground_truth_mc_6)

    def test_ensure_azure_keyvault_secrets_provider_addon_profile(self):
        # custom
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on addon azure-keyvault-secrets-provider not provided
        with self.assertRaises(InvalidArgumentValueError):
            dec_1.ensure_azure_keyvault_secrets_provider_addon_profile(None)

        # custom
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        azure_keyvault_secrets_provider_addon_profile_2 = (
            self.models.ManagedClusterAddonProfile(enabled=True)
        )
        dec_azure_keyvault_secrets_provider_addon_profile_2 = (
            dec_2.ensure_azure_keyvault_secrets_provider_addon_profile(
                azure_keyvault_secrets_provider_addon_profile_2
            )
        )
        ground_truth_azure_keyvault_secrets_provider_addon_profile_2 = (
            self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_SECRET_ROTATION_ENABLED: "false",
                    CONST_ROTATION_POLL_INTERVAL: "2m",
                },
            )
        )
        self.assertEqual(
            dec_azure_keyvault_secrets_provider_addon_profile_2,
            ground_truth_azure_keyvault_secrets_provider_addon_profile_2,
        )

    def test_update_azure_keyvault_secrets_provider_addon_profile(self):
        # default
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": False,
                "disable_secret_rotation": False,
                "rotation_poll_interval": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec_1.update_azure_keyvault_secrets_provider_addon_profile(None)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": True,
                "disable_secret_rotation": False,
                "rotation_poll_interval": "5m",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        azure_keyvault_secrets_provider_addon_profile_2 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_SECRET_ROTATION_ENABLED: "false",
                CONST_ROTATION_POLL_INTERVAL: "2m",
            },
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: azure_keyvault_secrets_provider_addon_profile_2
            },
        )
        dec_2.context.attach_mc(mc_2)
        dec_2.update_azure_keyvault_secrets_provider_addon_profile(azure_keyvault_secrets_provider_addon_profile_2)
        ground_truth_azure_keyvault_secrets_provider_addon_profile_2 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_SECRET_ROTATION_ENABLED: "true",
                CONST_ROTATION_POLL_INTERVAL: "5m",
            },
        )
        self.assertEqual(
            azure_keyvault_secrets_provider_addon_profile_2,
            ground_truth_azure_keyvault_secrets_provider_addon_profile_2,
        )

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": False,
                "disable_secret_rotation": True,
                "rotation_poll_interval": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        azure_keyvault_secrets_provider_addon_profile_3 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_SECRET_ROTATION_ENABLED: "true",
                CONST_ROTATION_POLL_INTERVAL: "2m",
            },
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: azure_keyvault_secrets_provider_addon_profile_3
            },
        )
        dec_3.context.attach_mc(mc_3)
        dec_3.update_azure_keyvault_secrets_provider_addon_profile(azure_keyvault_secrets_provider_addon_profile_3)
        ground_truth_azure_keyvault_secrets_provider_addon_profile_3 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_SECRET_ROTATION_ENABLED: "false",
                CONST_ROTATION_POLL_INTERVAL: "2m",
            },
        )
        self.assertEqual(
            azure_keyvault_secrets_provider_addon_profile_3,
            ground_truth_azure_keyvault_secrets_provider_addon_profile_3,
        )

        # custom value
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": True,
                "disable_secret_rotation": False,
                "rotation_poll_interval": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        azure_keyvault_secrets_provider_addon_profile_4 = self.models.ManagedClusterAddonProfile(enabled=False)
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: azure_keyvault_secrets_provider_addon_profile_4
            },
        )
        dec_4.context.attach_mc(mc_4)
        # fail on addon azure-keyvault-secrets-provider not enabled
        with self.assertRaises(InvalidArgumentValueError):
            dec_4.update_azure_keyvault_secrets_provider_addon_profile(azure_keyvault_secrets_provider_addon_profile_4)

        # backfill nil config to default then update
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": True,
                "disable_secret_rotation": False,
                "rotation_poll_interval": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        azure_keyvault_secrets_provider_addon_profile_5 = (
            self.models.ManagedClusterAddonProfile(enabled=True)
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: azure_keyvault_secrets_provider_addon_profile_5
            },
        )
        dec_5.context.attach_mc(mc_5)
        dec_azure_keyvault_secrets_provider_addon_profile_5 = (
            dec_5.update_azure_keyvault_secrets_provider_addon_profile(
                azure_keyvault_secrets_provider_addon_profile_5
            )
        )
        ground_truth_azure_keyvault_secrets_provider_addon_profile_5 = (
            self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_SECRET_ROTATION_ENABLED: "true",
                    CONST_ROTATION_POLL_INTERVAL: "2m",
                },
            )
        )
        self.assertEqual(
            dec_azure_keyvault_secrets_provider_addon_profile_5,
            ground_truth_azure_keyvault_secrets_provider_addon_profile_5,
        )

    def test_update_azure_keyvault_kms(self):
        key_id = "https://fakekeyvault.vault.azure.net/keys/fakekeyname"
        key_vault_resource_id = (
            "/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/"
            "providers/Microsoft.KeyVault/vaults/foo"
        )

        # no kms related changes
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_azure_keyvault_kms(mc_0)
        self.assertEqual(dec_mc_0, self.models.ManagedCluster(location="test_location"))

        # enable pmk only
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "kms_infrastructure_encryption": "Enabled",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_azure_keyvault_kms(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                kubernetes_resource_object_encryption_profile=(
                    self.models.KubernetesResourceObjectEncryptionProfile(infrastructure_encryption="Enabled")
                ),
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # enable pmk and cmk, the key vault resource id is kept with "Public" network access
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "kms_infrastructure_encryption": "Enabled",
                "enable_azure_keyvault_kms": True,
                "azure_keyvault_kms_key_id": key_id,
                "azure_keyvault_kms_key_vault_network_access": "Public",
                "azure_keyvault_kms_key_vault_resource_id": key_vault_resource_id,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_azure_keyvault_kms(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                kubernetes_resource_object_encryption_profile=(
                    self.models.KubernetesResourceObjectEncryptionProfile(infrastructure_encryption="Enabled")
                ),
                azure_key_vault_kms=self.models.AzureKeyVaultKms(
                    enabled=True,
                    key_id=key_id,
                    key_vault_network_access="Public",
                    key_vault_resource_id=key_vault_resource_id,
                ),
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # disable cmk, the pmk profile is preserved
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_azure_keyvault_kms": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                kubernetes_resource_object_encryption_profile=(
                    self.models.KubernetesResourceObjectEncryptionProfile(infrastructure_encryption="Enabled")
                ),
                azure_key_vault_kms=self.models.AzureKeyVaultKms(
                    enabled=True,
                    key_id=key_id,
                    key_vault_network_access="Public",
                ),
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_azure_keyvault_kms(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                kubernetes_resource_object_encryption_profile=(
                    self.models.KubernetesResourceObjectEncryptionProfile(infrastructure_encryption="Enabled")
                ),
                azure_key_vault_kms=self.models.AzureKeyVaultKms(
                    enabled=False,
                    key_id=key_id,
                    key_vault_network_access="Public",
                ),
            ),
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_update_image_cleaner(self):
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_image_cleaner(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_image_cleaner": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_image_cleaner(mc_1)

        ground_truth_image_cleaner_profile_1 = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=7*24,
        )
        ground_truth_security_profile_1 = self.models.ManagedClusterSecurityProfile(
            image_cleaner=ground_truth_image_cleaner_profile_1,
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            security_profile=ground_truth_security_profile_1,
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "image_cleaner_interval_hours": 24
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.image_cleaner = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=25,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_image_cleaner(mc_2)

        ground_truth_image_cleaner_profile_2 = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=24,
        )
        ground_truth_security_profile_2 = self.models.ManagedClusterSecurityProfile(
            image_cleaner=ground_truth_image_cleaner_profile_2,
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=ground_truth_security_profile_2,
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_image_cleaner": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.image_cleaner = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=False,
            interval_hours=25,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_image_cleaner(mc_3)

        ground_truth_image_cleaner_profile_3 = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=25,
        )
        ground_truth_security_profile_3 = self.models.ManagedClusterSecurityProfile(
            image_cleaner=ground_truth_image_cleaner_profile_3,
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            security_profile=ground_truth_security_profile_3,
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_image_cleaner": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.image_cleaner = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=25,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_image_cleaner(mc_4)

        ground_truth_image_cleaner_profile_4 = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=False,
            interval_hours=25,
        )
        ground_truth_security_profile_4 = self.models.ManagedClusterSecurityProfile(
            image_cleaner=ground_truth_image_cleaner_profile_4,
        )
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            security_profile=ground_truth_security_profile_4,
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_image_cleaner": True,
                "image_cleaner_interval_hours": 24,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        security_profile = self.models.ManagedClusterSecurityProfile()
        security_profile.image_cleaner = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=False,
            interval_hours=25,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            security_profile=security_profile,
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_image_cleaner(mc_5)

        ground_truth_image_cleaner_profile_5 = self.models.ManagedClusterSecurityProfileImageCleaner(
            enabled=True,
            interval_hours=24,
        )
        ground_truth_security_profile_5 = self.models.ManagedClusterSecurityProfile(
            image_cleaner=ground_truth_image_cleaner_profile_5,
        )
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            security_profile=ground_truth_security_profile_5,
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)

    def test_update_addon_profiles(self):
        # default value in `aks_update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": False,
                "disable_secret_rotation": False,
                "rotation_poll_interval": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_addon_profiles(None)

        monitoring_addon_profile_1 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        ingress_appgw_addon_profile_1 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        virtual_node_addon_profile_1 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_1,
                CONST_INGRESS_APPGW_ADDON_NAME: ingress_appgw_addon_profile_1,
                CONST_VIRTUAL_NODE_ADDON_NAME
                + dec_1.context.get_virtual_node_addon_os_type(): virtual_node_addon_profile_1,
            },
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_addon_profiles(mc_1)

        ground_truth_monitoring_addon_profile_1 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        ground_truth_ingress_appgw_addon_profile_1 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        ground_truth_virtual_node_addon_profile_1 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: ground_truth_monitoring_addon_profile_1,
                CONST_INGRESS_APPGW_ADDON_NAME: ground_truth_ingress_appgw_addon_profile_1,
                CONST_VIRTUAL_NODE_ADDON_NAME
                + dec_1.context.get_virtual_node_addon_os_type(): ground_truth_virtual_node_addon_profile_1,
            },
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)
        self.assertEqual(dec_1.context.get_intermediate("monitoring_addon_enabled"), True)
        self.assertEqual(dec_1.context.get_intermediate("ingress_appgw_addon_enabled"), True)
        self.assertEqual(dec_1.context.get_intermediate("virtual_node_addon_enabled"), True)

        # update addon azure_keyvault_secrets_provider with partial profile
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": True,
                "disable_secret_rotation": False,
                "rotation_poll_interval": "5m",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        azure_keyvault_secrets_provider_addon_profile_2 = (
            self.models.ManagedClusterAddonProfile(enabled=True)
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: azure_keyvault_secrets_provider_addon_profile_2
            },
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_addon_profiles(mc_2)

        ground_truth_azure_keyvault_secrets_provider_addon_profile_2 = (
            self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_SECRET_ROTATION_ENABLED: "true",
                    CONST_ROTATION_POLL_INTERVAL: "5m",
                },
            )
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: ground_truth_azure_keyvault_secrets_provider_addon_profile_2,
            },
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # update addon azure_keyvault_secrets_provider with no profile
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_secret_rotation": True,
                "disable_secret_rotation": False,
                "rotation_poll_interval": None,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_3.context.attach_mc(mc_3)
        # fail on addon azure-keyvault-secrets-provider not enabled
        with self.assertRaises(InvalidArgumentValueError):
            dec_3.update_addon_profiles(mc_3)

    def test_update_defender(self):
        # enable
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_defender": True,
                "defender_config": get_test_data_file_path(
                    "defenderconfig.json"
                ),
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_1.context.set_intermediate(
            "subscription_id", "test_subscription_id"
        )

        dec_mc_1 = dec_1.update_defender(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                defender=self.models.ManagedClusterSecurityProfileDefender(
                    log_analytics_workspace_resource_id="test_workspace_resource_id",
                    security_monitoring=self.models.ManagedClusterSecurityProfileDefenderSecurityMonitoring(
                        enabled=True
                    ),
                )
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # disable
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"disable_defender": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                defender=self.models.ManagedClusterSecurityProfileDefender(
                    log_analytics_workspace_resource_id="test_workspace_resource_id",
                    security_monitoring=self.models.ManagedClusterSecurityProfileDefenderSecurityMonitoring(
                        enabled=True
                    ),
                )
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_2.context.set_intermediate(
            "subscription_id", "test_subscription_id"
        )

        dec_mc_2 = dec_2.update_defender(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                defender=self.models.ManagedClusterSecurityProfileDefender(
                    security_monitoring=self.models.ManagedClusterSecurityProfileDefenderSecurityMonitoring(
                        enabled=False
                    ),
                )
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_update_workload_identity_profile__default_value(self):
        dec = AKSManagedClusterUpdateDecorator(self.cmd, self.client, {}, ResourceType.MGMT_CONTAINERSERVICE)
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        updated_mc = dec.update_workload_identity_profile(mc)
        self.assertIsNone(updated_mc.security_profile)

    def test_update_workload_identity_profile__enabled(self):
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_workload_identity": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(location="test_location")
        mc.oidc_issuer_profile = self.models.ManagedClusterOIDCIssuerProfile(enabled=True)
        dec.context.attach_mc(mc)
        updated_mc = dec.update_workload_identity_profile(mc)
        self.assertTrue(updated_mc.security_profile.workload_identity.enabled)

    def test_update_workload_identity_profile__disabled(self):
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_workload_identity": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(location="test_location")
        mc.oidc_issuer_profile = self.models.ManagedClusterOIDCIssuerProfile(enabled=True)
        dec.context.attach_mc(mc)
        updated_mc = dec.update_workload_identity_profile(mc)
        self.assertFalse(updated_mc.security_profile.workload_identity.enabled)

    def test_update_identity_profile(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_identity_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        cluster_identity_obj = Mock(
            client_id="test_cluster_identity_client_id",
            principal_id="test_cluster_identity_object_id",
        )
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext.get_identity_by_msi_client",
            side_effect=[cluster_identity_obj],
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_cluster_identity_permission_on_kubelet_identity",
            return_value=None,
        ):
            dec_2 = AKSManagedClusterUpdateDecorator(
                self.cmd,
                self.client,
                {
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                    "yes": True,
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            cluster_identity = self.models.ManagedClusterIdentity(
                type="UserAssigned",
                user_assigned_identities={"test_assign_identity": {}},
            )
            mc_2 = self.models.ManagedCluster(location="test_location", identity=cluster_identity)
            dec_2.context.attach_mc(mc_2)
            dec_mc_2 = dec_2.update_identity_profile(mc_2)

            identity_profile_2 = {
                "kubeletidentity": self.models.UserAssignedIdentity(
                    resource_id="test_assign_kubelet_identity",
                )
            }
            ground_truth_mc_2 = self.models.ManagedCluster(
                location="test_location",
                identity=cluster_identity,
                identity_profile=identity_profile_2,
            )
            self.assertEqual(dec_mc_2, ground_truth_mc_2)

        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=False,
        ), self.assertRaises(DecoratorEarlyExitException):
            dec_3 = AKSManagedClusterUpdateDecorator(
                self.cmd,
                self.client,
                {
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            cluster_identity = self.models.ManagedClusterIdentity(
                type="UserAssigned",
                user_assigned_identities={"test_assign_identity": {}},
            )
            mc_3 = self.models.ManagedCluster(location="test_location", identity=cluster_identity)
            dec_3.context.attach_mc(mc_3)
            dec_3.update_identity_profile(mc_3)

        with self.assertRaises(RequiredArgumentMissingError):
            dec_4 = AKSManagedClusterUpdateDecorator(
                self.cmd,
                self.client,
                {
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                    "yes": True,
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            mc_4 = self.models.ManagedCluster(location="test_location")
            dec_4.context.attach_mc(mc_4)
            dec_4.update_identity_profile(mc_4)

        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterContext.get_identity_by_msi_client",
            side_effect=[cluster_identity_obj],
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_cluster_identity_permission_on_kubelet_identity",
            return_value=None,
        ):
            dec_5 = AKSManagedClusterUpdateDecorator(
                self.cmd,
                self.client,
                {
                    "enable_managed_identity": True,
                    "assign_identity": "test_assign_identity",
                    "assign_kubelet_identity": "test_assign_kubelet_identity",
                    "yes": True,
                },
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            cluster_identity = self.models.ManagedClusterIdentity(
                type="UserAssigned",
                user_assigned_identities={"test_assign_identity": {}},
            )
            mc_5 = self.models.ManagedCluster(location="test_location", identity=cluster_identity)
            dec_5.context.attach_mc(mc_5)
            dec_mc_5 = dec_5.update_identity_profile(mc_5)

            identity_profile_5 = {
                "kubeletidentity": self.models.UserAssignedIdentity(
                    resource_id="test_assign_kubelet_identity",
                )
            }
            ground_truth_mc_5 = self.models.ManagedCluster(
                location="test_location",
                identity=cluster_identity,
                identity_profile=identity_profile_5,
            )
            self.assertEqual(dec_mc_5, ground_truth_mc_5)

    def test_update_network_plugin_settings(self):
        # default value in `aks_update`
        dec_1 =AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "pod_cidr": "100.64.0.0/10",
                "network_plugin_mode": "overlay",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                pod_cidr=None,
                service_cidr="192.168.0.0/16"
            ),
        )

        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_network_plugin_settings(None)
        dec_mc_1 = dec_1.update_network_plugin_settings(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                pod_cidr="100.64.0.0/10",
                service_cidr="192.168.0.0/16",
            ),
        )

        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # test expanding pod cidr
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "pod_cidr": "100.64.0.0/10",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16"
            ),
        )

        dec_2.context.attach_mc(mc_2)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_2.update_network_plugin_settings(None)
        dec_mc_2 = dec_2.update_network_plugin_settings(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                pod_cidr="100.64.0.0/10",
                service_cidr="192.168.0.0/16",
            ),
        )

        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # test no updates made with same network plugin mode
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "network_plugin_mode": "overlay",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16"
            ),
        )

        dec_3.context.attach_mc(mc_3)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_3.update_network_plugin_settings(None)
        dec_mc_3 = dec_3.update_network_plugin_settings(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )

        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # test update network dataplane
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "network_dataplane": "cilium",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16"
            ),
        )

        dec_4.context.attach_mc(mc_4)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_4.update_network_plugin_settings(None)
        dec_mc_4 = dec_4.update_network_plugin_settings(mc_4)

        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )

        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        # test no updates made with empty network plugin settings
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16"
            ),
        )

        dec_5.context.attach_mc(mc_5)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_5.update_network_plugin_settings(None)
        dec_mc_5 = dec_5.update_network_plugin_settings(mc_5)

        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )

        self.assertEqual(dec_mc_5, ground_truth_mc_5)

        # test update network policy
        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "network_policy": "azure",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_policy="",
            ),
        )

        dec_6.context.attach_mc(mc_6)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_6.update_network_plugin_settings(None)
        dec_mc_6 = dec_6.update_network_plugin_settings(mc_6)

        ground_truth_mc_6 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_policy="azure",
            ),
        )

        self.assertEqual(dec_mc_6, ground_truth_mc_6)

        # test update network policy
        dec_7 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "network_plugin": "azure",
                "network_plugin_mode": "overlay"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="kubenet",
            ),
        )

        dec_7.context.attach_mc(mc_7)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_7.update_network_plugin_settings(None)
        dec_mc_7 = dec_7.update_network_plugin_settings(mc_7)

        ground_truth_mc_7 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
            ),
        )

        self.assertEqual(dec_mc_7, ground_truth_mc_7)

        # (Uninstall NPM) test update network policy ("azure" => "none")
        dec_8 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "network_policy": "none",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_8 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_policy="azure",
            ),
        )

        dec_8.context.attach_mc(mc_8)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_8.update_network_plugin_settings(None)
        dec_mc_8 = dec_8.update_network_plugin_settings(mc_8)

        ground_truth_mc_8 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_policy="none",
            ),
        )

        self.assertEqual(dec_mc_8, ground_truth_mc_8)

        # (Uninstall NPM) test update network policy ("calico" => "none")
        dec_9 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "network_policy": "none",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_9 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_policy="calico",
            ),
        )

        dec_9.context.attach_mc(mc_9)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_9.update_network_plugin_settings(None)
        dec_mc_9 = dec_9.update_network_plugin_settings(mc_9)

        ground_truth_mc_9 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_policy="none",
            ),
        )

        self.assertEqual(dec_mc_9, ground_truth_mc_9)

        # update ip families
        dec_10 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "ip_families": "IPv4,IPv6",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_10 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                ip_families=["IPv4"],
            ),
        )

        dec_10.context.attach_mc(mc_10)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_10.update_network_profile(None)
        dec_mc_10 = dec_10.update_network_profile(mc_10)

        ground_truth_mc_10 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                ip_families=["IPv4", "IPv6"],
            ),
        )

        self.assertEqual(dec_mc_10, ground_truth_mc_10)

        # ip families cannot be updated when other fields are updated
        dec_11 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "network_plugin_mode": "overlay",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_11 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                ip_families=["IPv4", "IPv6"],
            ),
        )

        dec_11.context.attach_mc(mc_11)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_11.update_network_profile(None)
        dec_mc_11 = dec_11.update_network_profile(mc_11)

        ground_truth_mc_11 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                ip_families=["IPv4", "IPv6"],
            ),
        )

        self.assertEqual(dec_mc_11, ground_truth_mc_11)

    def _mock_get_keyvault_client(cli_ctx, subscription_id=None):
        free_mock_client = mock.MagicMock()
        return free_mock_client

    @mock.patch('azure.cli.command_modules.acs._client_factory.get_keyvault_client', _mock_get_keyvault_client)
    def test_update_app_routing_profile(self):
        # enable app routing
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_app_routing": True, "enable_kv": False},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_app_routing_profile(mc_1)
        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                enabled=True,
                nginx=None,
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # enable app routing with key vault
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_app_routing": True, "enable_kv": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_app_routing_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                )
            ),
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={
                        CONST_SECRET_ROTATION_ENABLED: "false",
                        CONST_ROTATION_POLL_INTERVAL: "2m",
                    },
                )
            },
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # disable app routing
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_app_routing": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_app_routing_profile(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=False,
                )
            ),
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)
        # add dns zone resource ids
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "dns_zone_resource_ids": "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_1.com, /subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_2.com",
                "add_dns_zone": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                )
            ),
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_app_routing_profile(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    dns_zone_resource_ids=[
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_1.com",
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_2.com",
                    ],
                )
            ),
        )

        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        # delete dns zone resource ids
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "dns_zone_resource_ids": "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_1.com",
                "delete_dns_zone": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    dns_zone_resource_ids=[
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_1.com",
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_2.com",
                    ],
                )
            ),
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_app_routing_profile(mc_5)
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True, dns_zone_resource_ids=["/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_2.com"]
                )
            ),
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)

        # update dns zone resource ids
        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "dns_zone_resource_ids": "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/privateDnsZones/testdnszone_3.com,/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/privateDnsZones/testdnszone_4.com",
                "update_dns_zone": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    dns_zone_resource_ids=[
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_1.com",
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_2.com",
                    ],
                )
            ),
        )
        dec_6.context.attach_mc(mc_6)
        dec_mc_6 = dec_6.update_app_routing_profile(mc_6)

        ground_truth_mc_6 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    dns_zone_resource_ids=[
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/privateDnsZones/testdnszone_3.com",
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/privateDnsZones/testdnszone_4.com",
                    ],
                )
            ),
        )
        self.assertEqual(dec_mc_6, ground_truth_mc_6)

        # list dns zone resource ids
        dec_7 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"list_dns_zones": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    dns_zone_resource_ids=[
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_1.com",
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_2.com",
                    ],
                )
            ),
        )
        dec_7.context.attach_mc(mc_7)
        dec_mc_7 = dec_7.update_app_routing_profile(mc_7)
        ground_truth_mc_7 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    dns_zone_resource_ids=[
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_1.com",
                        "/subscriptions/testsub/resourceGroups/testrg/providers/Microsoft.Network/dnsZones/testdnszone_2.com",
                    ],
                )
            ),
        )
        self.assertEqual(dec_mc_7, ground_truth_mc_7)

        # update app routing with key vault
        from azure.cli.core.mock import DummyCli
        from azure.cli.core.commands import AzCliCommand
        from azure.cli.core import AzCommandsLoader

        command_kwargs = {"operation_group": "vaults"}
        cli_ctx = DummyCli()
        self.cmd = AzCliCommand(AzCommandsLoader(cli_ctx), "mock-cmd", None, kwargs=command_kwargs)
        dec_8 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_kv": True, "keyvault_id": "/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/providers/Microsoft.KeyVault/vaults/foo"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_8 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                )
            ),
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=False,
                )
            }
        )
        mc_8.ingress_profile.web_app_routing.identity = self.models.UserAssignedIdentity(
            resource_id="test_resource_id",
            client_id="test_client_id",
            object_id="test_object_id",
        )
        dec_8.context.attach_mc(mc_8)
        dec_mc_8 = dec_8.update_app_routing_profile(mc_8)
        ground_truth_mc_8 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                ),
            ),
            addon_profiles={
                CONST_AZURE_KEYVAULT_SECRETS_PROVIDER_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={
                        CONST_SECRET_ROTATION_ENABLED: "false",
                        CONST_ROTATION_POLL_INTERVAL: "2m",
                    },
                )
            },
        )
        ground_truth_mc_8.ingress_profile.web_app_routing.identity = self.models.UserAssignedIdentity(
            resource_id="test_resource_id",
            client_id="test_client_id",
            object_id="test_object_id",
        )

        self.assertEqual(dec_mc_8, ground_truth_mc_8)

                # enable app routing with nginx specified
        dec_9 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_app_routing": True, "enable_kv": False, "nginx": "AnnotationControlled"},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_9 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_9.context.attach_mc(mc_9)
        dec_mc_9 = dec_9.update_app_routing_profile(mc_9)
        ground_truth_ingress_profile_9 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                enabled=True,
                nginx=self.models.ManagedClusterIngressProfileNginx(
                    default_ingress_controller_type="AnnotationControlled"
                )
            )
        )
        ground_truth_mc_9 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_9
        )
        self.assertEqual(dec_mc_9, ground_truth_mc_9)

    def test_update_ingress_profile_app_routing_istio(self):
        # Test enabling app routing istio on fresh cluster
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_app_routing_istio": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_ingress_profile_app_routing_istio(mc_1)

        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                gateway_api_implementations=self.models.ManagedClusterWebAppRoutingGatewayAPIImplementations(
                    app_routing_istio=self.models.ManagedClusterAppRoutingIstio(
                        mode=CONST_APP_ROUTING_ISTIO_MODE_ENABLED
                    )
                )
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Test disabling app routing istio
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"disable_app_routing_istio": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    gateway_api_implementations=self.models.ManagedClusterWebAppRoutingGatewayAPIImplementations(
                        app_routing_istio=self.models.ManagedClusterAppRoutingIstio(
                            mode=CONST_APP_ROUTING_ISTIO_MODE_ENABLED
                        )
                    )
                )
            )
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_ingress_profile_app_routing_istio(mc_2)

        ground_truth_ingress_profile_2 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                enabled=True,
                gateway_api_implementations=self.models.ManagedClusterWebAppRoutingGatewayAPIImplementations(
                    app_routing_istio=self.models.ManagedClusterAppRoutingIstio(
                        mode=CONST_APP_ROUTING_ISTIO_MODE_DISABLED
                    )
                )
            )
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_2
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # Test mutual exclusion - both enable and disable should raise exception
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec = AKSManagedClusterUpdateDecorator(
                self.cmd,
                self.client,
                {"enable_app_routing_istio": True, "disable_app_routing_istio": True},
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            mc = self.models.ManagedCluster(location="test_location")
            dec.context.attach_mc(mc)
            dec.update_ingress_profile_app_routing_istio(mc)

        # Test without any app_routing_istio parameters (should not modify anything)
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_ingress_profile_app_routing_istio(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # Test without any app_routing_istio parameters but with existing config (should not modify)
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    gateway_api_implementations=self.models.ManagedClusterWebAppRoutingGatewayAPIImplementations(
                        app_routing_istio=self.models.ManagedClusterAppRoutingIstio(
                            mode=CONST_APP_ROUTING_ISTIO_MODE_ENABLED
                        )
                    )
                )
            )
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_ingress_profile_app_routing_istio(mc_4)

        # Should remain unchanged
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                    enabled=True,
                    gateway_api_implementations=self.models.ManagedClusterWebAppRoutingGatewayAPIImplementations(
                        app_routing_istio=self.models.ManagedClusterAppRoutingIstio(
                            mode=CONST_APP_ROUTING_ISTIO_MODE_ENABLED
                        )
                    )
                )
            )
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

    def test_update_ingress_profile_gateway_api(self):
        # Test enabling Gateway API
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_gateway_api": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_ingress_profile_gateway_api(mc_1)

        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            gateway_api=self.models.ManagedClusterIngressProfileGatewayConfiguration(
                installation=CONST_MANAGED_GATEWAY_INSTALLATION_STANDARD
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Test with existing ingress profile and web_app_routing enabled
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_gateway_api": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(enabled=True)
            )
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_ingress_profile_gateway_api(mc_2)

        ground_truth_ingress_profile_2 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(enabled=True),
            gateway_api=self.models.ManagedClusterIngressProfileGatewayConfiguration(
                installation=CONST_MANAGED_GATEWAY_INSTALLATION_STANDARD
            )
        )
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_2
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # Test disable_gateway_api parameter
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"disable_gateway_api": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                gateway_api=self.models.ManagedClusterIngressProfileGatewayConfiguration(
                    installation=CONST_MANAGED_GATEWAY_INSTALLATION_STANDARD
                )
            )
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_ingress_profile_gateway_api(mc_3)

        ground_truth_ingress_profile_3 = self.models.ManagedClusterIngressProfile(
            gateway_api=self.models.ManagedClusterIngressProfileGatewayConfiguration(
                installation=CONST_MANAGED_GATEWAY_INSTALLATION_DISABLED
            )
        )
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_3
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # Test mutual exclusion - both enable and disable should raise exception
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec = AKSManagedClusterUpdateDecorator(
                self.cmd,
                self.client,
                {"enable_gateway_api": True, "disable_gateway_api": True},
                ResourceType.MGMT_CONTAINERSERVICE,
            )
            mc = self.models.ManagedCluster(
                location="test_location",
            )
            dec.context.attach_mc(mc)
            dec_mc = dec.update_ingress_profile_gateway_api(mc)

        # Test without any gateway_api parameters (should not modify anything)
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(location="test_location")
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_ingress_profile_gateway_api(mc_4)

        ground_truth_mc_4 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        # Test without any gateway_api parameters but with existing gateway_api configuration (should not modify)
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                gateway_api=self.models.ManagedClusterIngressProfileGatewayConfiguration(
                    installation=CONST_MANAGED_GATEWAY_INSTALLATION_STANDARD
                )
            )
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_ingress_profile_gateway_api(mc_5)

        # Should remain unchanged
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            ingress_profile=self.models.ManagedClusterIngressProfile(
                gateway_api=self.models.ManagedClusterIngressProfileGatewayConfiguration(
                    installation=CONST_MANAGED_GATEWAY_INSTALLATION_STANDARD
                )
            )
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)

    def test_enable_disable_ai_toolchain_operator(self):
        # Should not update mc if unset
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_ai_toolchain_operator(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Should error if both set
        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"disable_ai_toolchain_operator": True, "enable_ai_toolchain_operator": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_6.context.attach_mc(mc_6)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_6.update_ai_toolchain_operator(mc_6)

    def test_enable_disable_cost_analysis(self):
        # Should not update mc if unset
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_metrics_profile(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Should error if both set
        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"disable_cost_analysis": True, "enable_cost_analysis": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_6.context.attach_mc(mc_6)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_6.update_metrics_profile(mc_6)

    def test_update_bootstrap_profile(self):
        acr_id_1 = (
            "/subscriptions/86a571c4-f67a-4e9d-a38d-0e7bdf981a57/resourceGroups/orpmM/providers/Microsoft.ContainerRegistry/registries/network-isolated-cache-acr-01"
        )
        acr_id_2 = (
            "/subscriptions/86a571c4-f67a-4e9d-a38d-0e7bdf981a57/resourceGroups/orpmM/providers/Microsoft.ContainerRegistry/registries/network-isolated-cache-acr-02"
        )

        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Cache",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_bootstrap_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Cache",
                container_registry_id=None,
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Cache",
                "bootstrap_container_registry_resource_id": acr_id_1,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_bootstrap_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Cache",
                container_registry_id=acr_id_1,
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Cache",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Direct",
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_bootstrap_profile(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Cache",
                container_registry_id=None,
            ),
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Cache",
                "bootstrap_container_registry_resource_id": acr_id_1,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Direct",
            ),
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_bootstrap_profile(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Cache",
                container_registry_id=acr_id_1,
            ),
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Cache",
                "bootstrap_container_registry_resource_id": acr_id_2,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Cache",
                container_registry_id=acr_id_1,
            ),
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_bootstrap_profile(mc_5)
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            bootstrap_profile=self.models.ManagedClusterBootstrapProfile(
                artifact_source="Cache",
                container_registry_id=acr_id_2,
            ),
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)

        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "bootstrap_artifact_source": "Direct",
                "bootstrap_container_registry_resource_id": acr_id_1,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(location="test_location")
        dec_6.context.attach_mc(mc_6)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_mc_6 = dec_6.update_bootstrap_profile(mc_6)

    def test_update_rejects_linked_ca_before_acr_role_assignment(self):
        from azure.cli.command_modules.acs.custom import aks_update

        self.cli_ctx.data["subscription_id"] = "sub"
        client = Mock()
        client.get.return_value = self.models.ManagedCluster(
            location="westus",
            agent_pool_profiles=[self.models.ManagedClusterAgentPoolProfile(name="nodepool1")],
            network_profile=self.models.ContainerServiceNetworkProfile(load_balancer_sku="standard"),
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(client_id="principal"),
        )
        with tempfile.TemporaryDirectory() as directory:
            link = os.path.join(directory, "certs.txt")
            symlink_or_skip(get_test_data_file_path("certs.txt"), link)
            with (
                patch("azure.cli.command_modules.acs.managed_cluster_decorator.ensure_aks_acr") as grant,
                self.assertRaises(InvalidArgumentValueError),
            ):
                aks_update(self.cmd, client, "rg", "cluster", attach_acr="myacr", custom_ca_trust_certificates=link)
        grant.assert_not_called()
        client.begin_create_or_update.assert_not_called()

    def test_update_mc_profile_default(self):
        import inspect

        from azure.cli.command_modules.acs.custom import aks_update

        optional_params = {}
        positional_params = []
        for _, v in inspect.signature(aks_update).parameters.items():
            if v.default != v.empty:
                optional_params[v.name] = v.default
            else:
                positional_params.append(v.name)
        ground_truth_positional_params = [
            "cmd",
            "client",
            "resource_group_name",
            "name",
        ]
        self.assertEqual(positional_params, ground_truth_positional_params)

        # prepare a dictionary of default parameters
        raw_param_dict = {
            "resource_group_name": "test_rg_name",
            "name": "test_name",
        }
        raw_param_dict.update(optional_params)

        # default value in `update`
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            raw_param_dict,
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        mock_existing_mc = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[
                self.models.ManagedClusterAgentPoolProfile(
                    name="nodepool1",
                )
            ],
            network_profile=self.models.ContainerServiceNetworkProfile(
                load_balancer_sku="standard",
            ),
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            identity_profile={
                "kubeletidentity": self.models.UserAssignedIdentity(
                    resource_id="test_resource_id",
                    client_id="test_client_id",
                    object_id="test_object_id",
                )
            },
        )
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.get_rg_location",
            return_value="test_location",
        ), patch("azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile,), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterUpdateDecorator.check_raw_parameters",
            return_value=True,
        ), patch.object(
            self.client, "get", return_value=mock_existing_mc
        ):
            dec_mc_1 = dec_1.update_mc_profile_default()

        ground_truth_agent_pool_profile_1 = self.models.ManagedClusterAgentPoolProfile(
            name="nodepool1",
        )
        ground_truth_network_profile_1 = self.models.ContainerServiceNetworkProfile(
            load_balancer_sku="standard",
            outbound_type="loadBalancer",
        )
        ground_truth_identity_1 = self.models.ManagedClusterIdentity(type="SystemAssigned")
        ground_truth_identity_profile_1 = {
            "kubeletidentity": self.models.UserAssignedIdentity(
                resource_id="test_resource_id",
                client_id="test_client_id",
                object_id="test_object_id",
            )
        }
        ground_truth_storage_profile_1 = self.models.ManagedClusterStorageProfile(
            disk_csi_driver=None,
            file_csi_driver=None,
            blob_csi_driver=None,
            snapshot_controller=None,
        )
        baseSKU = self.models.ManagedClusterSKU(name="Base", tier="Free")
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[ground_truth_agent_pool_profile_1],
            network_profile=ground_truth_network_profile_1,
            identity=ground_truth_identity_1,
            identity_profile=ground_truth_identity_profile_1,
            storage_profile=ground_truth_storage_profile_1,
            sku=baseSKU,
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_1.context.raw_param.print_usage_statistics()

    def test_update_kubernetes_version_and_orchestrator_version(self):
        # First test case
        raw_param_dict = {
            "auto_upgrade_channel": "none",
        }
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            raw_param_dict,
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            kubernetes_version="1.18.14",
            agent_pool_profiles=[
                self.models.ManagedClusterAgentPoolProfile(
                    name="agentpool1",
                    orchestrator_version="1.18.14"
                ),
                self.models.ManagedClusterAgentPoolProfile(
                    name="agentpool2",
                    orchestrator_version="1.19.7"
                )
            ]
        )
        # Set current kubernetes version in the managed cluster
        mc_1.current_kubernetes_version = "1.21.2"

        # Set current orchestrator version in agent pool profiles
        mc_1.agent_pool_profiles[0].current_orchestrator_version = "1.21.2"
        mc_1.agent_pool_profiles[1].current_orchestrator_version = "1.21.2"

        dec_1.context.attach_mc(mc_1)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=True,
        ):
            updated_mc_1 = dec_1.update_kubernetes_version_and_orchestrator_version(mc_1)

        # Check if kubernetes_version is updated
        self.assertEqual(updated_mc_1.kubernetes_version, "1.21.2")
        # Check if orchestrator_version for each agent pool is updated
        for agent_pool in updated_mc_1.agent_pool_profiles:
            self.assertEqual(agent_pool.orchestrator_version, "1.21.2")

        # Second test case with both current_kubernetes_version and current_orchestrator_version as None
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            raw_param_dict,
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            kubernetes_version="1.18.14",
            agent_pool_profiles=[
                self.models.ManagedClusterAgentPoolProfile(
                    name="agentpool1",
                    orchestrator_version="1.18.14"
                ),
                self.models.ManagedClusterAgentPoolProfile(
                    name="agentpool2",
                    orchestrator_version="1.19.7"
                )
            ]
        )
        # Set current kubernetes version and orchestrator version to None
        mc_2.current_kubernetes_version = None
        mc_2.agent_pool_profiles[0].current_orchestrator_version = None
        mc_2.agent_pool_profiles[1].current_orchestrator_version = None

        dec_2.context.attach_mc(mc_2)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
            return_value=True,
        ):
            updated_mc_2 = dec_2.update_kubernetes_version_and_orchestrator_version(mc_2)

        # Check if kubernetes_version and orchestrator_version remain unchanged
        self.assertEqual(updated_mc_2.kubernetes_version, "1.18.14")
        self.assertEqual(updated_mc_2.agent_pool_profiles[0].orchestrator_version, "1.18.14")
        self.assertEqual(updated_mc_2.agent_pool_profiles[1].orchestrator_version, "1.19.7")

        # Third test case with both current_kubernetes_version and current_orchestrator_version as None
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            kubernetes_version="1.18.14",
            agent_pool_profiles=[
                self.models.ManagedClusterAgentPoolProfile(
                    name="agentpool1",
                    orchestrator_version="1.18.14"
                ),
                self.models.ManagedClusterAgentPoolProfile(
                    name="agentpool2",
                    orchestrator_version="1.19.7"
                )
            ]
        )
        # Set current kubernetes version and orchestrator version to 1.21.2
        mc_3.current_kubernetes_version = "1.21.2"
        mc_3.agent_pool_profiles[0].current_orchestrator_version = "1.21.2"
        mc_3.agent_pool_profiles[1].current_orchestrator_version = "1.21.2"

        dec_3.context.attach_mc(mc_3) # no prompt 
        updated_mc_3 = dec_3.update_kubernetes_version_and_orchestrator_version(mc_3)

        # Check if kubernetes_version and orchestrator_version remain unchanged
        self.assertEqual(updated_mc_3.kubernetes_version, "1.18.14")
        self.assertEqual(updated_mc_3.agent_pool_profiles[0].orchestrator_version, "1.18.14")
        self.assertEqual(updated_mc_3.agent_pool_profiles[1].orchestrator_version, "1.19.7")

    def test_check_is_postprocessing_required(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), False)
        dec_1.context.set_intermediate("monitoring_addon_enabled", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_1.context.remove_intermediate("monitoring_addon_enabled")
        dec_1.context.set_intermediate("monitoring_addon_postprocessing_required", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_1.context.remove_intermediate("monitoring_addon_postprocessing_required")
        dec_1.context.set_intermediate("ingress_appgw_addon_enabled", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_1.context.remove_intermediate("ingress_appgw_addon_enabled")
        dec_1.context.set_intermediate("virtual_node_addon_enabled", True)
        self.assertEqual(dec_1.check_is_postprocessing_required(mc_1), True)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"attach_acr": ACR_ID},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location", identity=self.models.ManagedClusterIdentity(type="SystemAssigned")
        )
        dec_2.context.attach_mc(mc_2)
        self.assertEqual(dec_2.check_is_postprocessing_required(mc_2), True)

    def test_immediate_processing_after_request(self):
        pass

    def test_postprocessing_after_mc_created(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_msi_auth_for_monitoring": False},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_1.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch("azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_monitoring_role_assignment"
        ) as mock_add:
            dec_1.postprocessing_after_mc_created(mc_1)
        mock_add.assert_called_once_with(mc_1, ANY, self.cmd)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
                "enable_addons": "monitoring"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_2 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={},
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_2,
            },
        )
        dec_2.context.attach_mc(mc_2)
        dec_2.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile_2 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_2
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure:
            dec_2.postprocessing_after_mc_created(mc_2)
        mock_ensure.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_2,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=False,
            create_dcra=True,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=False,
            ampls_resource_id=None,
            enable_high_log_scale_mode=None,
            preserve_existing_dcr_settings=True,
        )

        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"vnet_subnet_id": "test_vnet_subnet_id", "attach_acr": ACR_ID},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location", identity=self.models.ManagedClusterIdentity(type="SystemAssigned")
        )
        dec_3.context.attach_mc(mc_3)
        dec_3.context.set_intermediate("ingress_appgw_addon_enabled", True)
        dec_3.context.set_intermediate("virtual_node_addon_enabled", True)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_ingress_appgw_addon_role_assignment"
        ) as mock_add_ingress_3, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_virtual_node_role_assignment"
        ) as mock_add_virtual_3:
            dec_3.postprocessing_after_mc_created(mc_3)
        mock_add_ingress_3.assert_called_once_with(mc_3, self.cmd)
        mock_add_virtual_3.assert_called_once_with(self.cmd, mc_3, "test_vnet_subnet_id")

        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"attach_acr": ACR_ID},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            identity_profile={
                "kubeletidentity": self.models.UserAssignedIdentity(
                    client_id="test_client_id", object_id="test_object_id"
                )
            },
        )
        dec_4.context.attach_mc(mc_4)
        mock_profile_4 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_4
        ), patch("azure.cli.command_modules.acs.managed_cluster_decorator.ensure_aks_acr") as mock_ensure_4:
            dec_4.postprocessing_after_mc_created(mc_4)
        mock_ensure_4.assert_called_once_with(
            self.cmd,
            assignee="test_object_id",
            acr_name_or_id=ACR_ID,
            subscription_id="1234-5678-9012",
            is_service_principal=False,
            assignee_principal_type=None,
        )

        # Case 5: Update with HLSM=True via monitoring_addon_postprocessing_required
        # Verifies enable_high_log_scale_mode=True is passed and create_dcr=True for DCR update
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_5 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_5,
            },
        )
        dec_5.context.attach_mc(mc_5)
        dec_5.context.set_intermediate("monitoring_addon_enabled", True)
        dec_5.context.set_intermediate("monitoring_addon_postprocessing_required", True)
        mock_profile_5 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_5
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure_5:
            dec_5.postprocessing_after_mc_created(mc_5)
        mock_ensure_5.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_5,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=True,
            create_dcra=True,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=False,
            ampls_resource_id=None,
            enable_high_log_scale_mode=True,
            preserve_existing_dcr_settings=True,
        )

        # Case 6: Update postprocessing with camelCase addon key (omsAgent)
        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_6 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                "omsAgent": monitoring_addon_profile_6,
            },
        )
        dec_6.context.attach_mc(mc_6)
        dec_6.context.set_intermediate("monitoring_addon_enabled", True)
        dec_6.context.set_intermediate("monitoring_addon_postprocessing_required", True)
        mock_profile_6 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_6
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure_6:
            dec_6.postprocessing_after_mc_created(mc_6)
        mock_ensure_6.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_6,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=True,
            create_dcra=True,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=False,
            ampls_resource_id=None,
            enable_high_log_scale_mode=True,
            preserve_existing_dcr_settings=True,
        )

        # Case 7: Update with CNL enabled on an MSI cluster where monitoring was already enabled.
        # In the update flow, update_addon_profiles sets monitoring_addon_enabled=True
        # (because the addon is already present and enabled on the cluster).
        # get_enable_msi_auth_for_monitoring() returns False for MSI clusters where
        # service_principal_profile.client_id="msi", so the code enters the
        # "if not enable_msi_auth_for_monitoring:" branch. The fix ensures that when
        # monitoring_addon_postprocessing_required=True, the DCR is still updated
        # with aad_route=True inside that branch.
        dec_7 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": False,
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_7 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={
                CONST_MONITORING_USING_AAD_MSI_AUTH: "true",
                "enableRetinaNetworkFlags": "True",
            },
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_7,
            },
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(
                client_id="msi"
            ),
        )
        dec_7.context.attach_mc(mc_7)
        # monitoring_addon_enabled is True — set by update_addon_profiles because addon already exists
        dec_7.context.set_intermediate("monitoring_addon_enabled", True)
        dec_7.context.set_intermediate("monitoring_addon_postprocessing_required", True)
        mock_profile_7 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_7
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure_7:
            dec_7.postprocessing_after_mc_created(mc_7)
        mock_ensure_7.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_7,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=True,
            create_dcra=False,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=False,
            ampls_resource_id=None,
            enable_high_log_scale_mode=True,
            preserve_existing_dcr_settings=True,
        )

        # Case 8: Update with HLSM-only on an MSI cluster where monitoring was already enabled
        dec_8 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": False,
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        monitoring_addon_profile_8 = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
        )
        mc_8 = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: monitoring_addon_profile_8,
            },
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(
                client_id="msi"
            ),
        )
        dec_8.context.attach_mc(mc_8)
        # monitoring_addon_enabled is True — set by update_addon_profiles because addon already exists
        dec_8.context.set_intermediate("monitoring_addon_enabled", True)
        dec_8.context.set_intermediate("monitoring_addon_postprocessing_required", True)
        mock_profile_8 = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile_8
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring"
        ) as mock_ensure_8:
            dec_8.postprocessing_after_mc_created(mc_8)
        mock_ensure_8.assert_called_once_with(
            self.cmd,
            monitoring_addon_profile_8,
            "1234-5678-9012",
            "test_rg_name",
            "test_name",
            "test_location",
            remove_monitoring=False,
            aad_route=True,
            create_dcr=True,
            create_dcra=False,
            enable_syslog=None,
            data_collection_settings=None,
            is_private_cluster=False,
            ampls_resource_id=None,
            enable_high_log_scale_mode=True,
            preserve_existing_dcr_settings=True,
        )

    def test_put_mc(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"enable_msi_auth_for_monitoring": False},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.sdk_no_wait",
            return_value=mc_1,
        ):
            self.assertEqual(dec_1.put_mc(mc_1), mc_1)

        dec_1.context.set_intermediate("monitoring_addon_enabled", True)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch("azure.cli.command_modules.acs.managed_cluster_decorator.Profile", return_value=mock_profile), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.add_monitoring_role_assignment"
        ) as mock_add, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.LongRunningOperation",
            return_value=Mock(return_value=mc_1),
        ):
            self.assertEqual(dec_1.put_mc(mc_1), mc_1)
        mock_add.assert_called_once_with(mc_1, ANY, self.cmd)

    def test_update_mc(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        with patch("azure.cli.command_modules.acs.managed_cluster_decorator.AKSManagedClusterCreateDecorator.put_mc"):
            dec_1.update_mc(mc_1)

    def test_update_http_proxy_config(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"http_proxy_config": get_test_data_file_path("httpproxyconfig.json")},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_http_proxy_config(None)
        dec_mc_1 = dec_1.update_http_proxy_config(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            http_proxy_config={
                "httpProxy": "http://cli-proxy-vm:3128/",
                "httpsProxy": "http://cli-proxy-vm:3128/",
                "noProxy": ["localhost", "127.0.0.1"],
                "trustedCa": "LS0tLS1CRUdJTiBDRVJUSUZJQ0FURS0tLS0tCk1JSUZHekNDQXdPZ0F3SUJBZ0lVT1FvajhDTFpkc2Vscjk3cnZJd3g1T0xEc3V3d0RRWUpLb1pJaHZjTkFRRUwKQlFBd0Z6RVZNQk1HQTFVRUF3d01ZMnhwTFhCeWIzaDVMWFp0TUI0WERUSXlNRE13T0RFMk5EUTBOMW9YRFRNeQpNRE13TlRFMk5EUTBOMW93RnpFVk1CTUdBMVVFQXd3TVkyeHBMWEJ5YjNoNUxYWnRNSUlDSWpBTkJna3Foa2lHCjl3MEJBUUVGQUFPQ0FnOEFNSUlDQ2dLQ0FnRUEvTVB0VjVCVFB0NmNxaTRSZE1sbXIzeUlzYTJ1anpjaHh2NGgKanNDMUR0blJnb3M1UzQxUEgwcmkrM3RUU1ZYMzJ5cndzWStyRDFZUnVwbTZsbUU3R2hVNUkwR2k5b3prU0YwWgpLS2FKaTJveXBVL0ZCK1FQcXpvQ1JzTUV3R0NibUtGVmw4VnVoeW5kWEs0YjRrYmxyOWJsL2V1d2Q3TThTYnZ6CldVam5lRHJRc2lJc3J6UFQ0S0FaTHFjdHpEZTRsbFBUN1lLYTMzaGlFUE9mdldpWitkcWthUUE5UDY0eFhTeW4KZkhYOHVWQUozdUJWSmVHeEQwcGtOSjdqT3J5YVV1SEh1Y1U4UzltSWpuS2pBQjVhUGpMSDV4QXM2bG1iMzEyMgp5KzF0bkVBbVhNNTBEK1VvRWpmUzZIT2I1cmRpcVhHdmMxS2JvS2p6a1BDUnh4MmE3MmN2ZWdVajZtZ0FKTHpnClRoRTFsbGNtVTRpemd4b0lNa1ZwR1RWT0xMbjFWRkt1TmhNWkN2RnZLZ25Lb0F2M0cwRlVuZldFYVJSalNObUQKTFlhTURUNUg5WnQycERJVWpVR1N0Q2w3Z1J6TUVuWXdKTzN5aURwZzQzbzVkUnlzVXlMOUpmRS9OaDdUZzYxOApuOGNKL1c3K1FZYllsanVyYXA4cjdRRlNyb2wzVkNoRkIrT29yNW5pK3ZvaFNBd0pmMFVsTXBHM3hXbXkxVUk0ClRGS2ZGR1JSVHpyUCs3Yk53WDVoSXZJeTVWdGd5YU9xSndUeGhpL0pkeHRPcjJ0QTVyQ1c3K0N0Z1N2emtxTkUKWHlyN3ZrWWdwNlk1TFpneTR0VWpLMEswT1VnVmRqQk9oRHBFenkvRkY4dzFGRVZnSjBxWS9yV2NMa0JIRFQ4Ugp2SmtoaW84Q0F3RUFBYU5mTUYwd0Z3WURWUjBSQkJBd0RvSU1ZMnhwTFhCeWIzaDVMWFp0TUJJR0ExVWRFd0VCCi93UUlNQVlCQWY4Q0FRQXdEd1lEVlIwUEFRSC9CQVVEQXdmbmdEQWRCZ05WSFNVRUZqQVVCZ2dyQmdFRkJRY0QKQWdZSUt3WUJCUVVIQXdFd0RRWUpLb1pJaHZjTkFRRUxCUUFEZ2dJQkFBb21qQ3lYdmFRT3hnWUs1MHNYTEIyKwp3QWZkc3g1bm5HZGd5Zmc0dXJXMlZtMTVEaEd2STdDL250cTBkWXkyNE4vVWJHN1VEWHZseUxJSkZxMVhQN25mCnBaRzBWQ2paNjlibXhLbTNaOG0wL0F3TXZpOGU5ZWR5OHY5a05CQ3dMR2tIYkE4WW85Q0lpUWdlbGZwcDF2VWgKYm5OQmhhRCtpdTZDZmlDTHdnSmIvaXc3ZW8vQ3lvWnF4K3RqWGFPMnpYdm00cC8rUUlmQU9ndEdRTEZVOGNmWgovZ1VyVHE1Z0ZxMCtQOUd5V3NBVEpGNnE3TDZXWlpqME91VHNlN2Y0Q1NpajZNbk9NTXhBK0pvYWhKejdsc1NpClRKSEl3RXA1ci9SeWhweWVwUXhGWWNVSDVKSmY5cmFoWExXWmkrOVRqeFNNMll5aHhmUlBzaVVFdUdEb2s3OFEKbS9RUGlDaTlKSmIxb2NtVGpBVjh4RFNob2NpdlhPRnlobjZMbjc3dkxqWStBYXZ0V0RoUXRocHVQeHNMdFZ6bQplMFNIMTFkRUxSdGI3NG1xWE9yTzdmdS8rSUJzM0pxTEUvVSt4dXhRdHZHOHZHMXlES0hIU1pxUzJoL1dzNGw0Ck5pQXNoSGdlaFFEUEJjWTl3WVl6ZkJnWnBPVU16ZERmNTB4K0ZTbFk0M1dPSkp6U3VRaDR5WjArM2t5Z3VDRjgKcm5NTFNjZXlTNGNpNExtSi9LQ1N1R2RmNlhWWXo4QkU5Z2pqanBDUDZxeTBVbFJlZldzL2lnL3djSysyYkYxVApuL1l2KzZnWGVDVEhKNzVxRElQbHA3RFJVVWswZmJNajRiSWthb2dXV2s0emYydThteFpMYTBsZVBLTktaTi9tCkdDdkZ3cjNlaSt1LzhjenA1RjdUCi0tLS0tRU5EIENFUlRJRklDQVRFLS0tLS0K",
            },
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # custom value
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_http_proxy": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_2 = self.models.ManagedCluster(
            location="test_location",
            http_proxy_config = self.models.ManagedClusterHTTPProxyConfig(
                enabled=True,
                http_proxy="http://cli-proxy-vm:3128/",
                https_proxy="https://cli-proxy-vm:3129/",
            )
        )
        dec_2.context.attach_mc(mc_2)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_2.update_http_proxy_enabled(None)
        dec_mc_2 = dec_2.update_http_proxy_enabled(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            http_proxy_config = self.models.ManagedClusterHTTPProxyConfig(
                enabled=False,
                http_proxy="http://cli-proxy-vm:3128/",
                https_proxy="https://cli-proxy-vm:3129/",
            )
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_http_proxy": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_3 = self.models.ManagedCluster(
            location="test_location",
            http_proxy_config = self.models.ManagedClusterHTTPProxyConfig(
                enabled=False,
                http_proxy="http://cli-proxy-vm:3128/",
                https_proxy="https://cli-proxy-vm:3129/",
            )
        )
        dec_3.context.attach_mc(mc_3)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_3.update_http_proxy_enabled(None)
        dec_mc_3 = dec_3.update_http_proxy_enabled(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            http_proxy_config = self.models.ManagedClusterHTTPProxyConfig(
                enabled=True,
                http_proxy="http://cli-proxy-vm:3128/",
                https_proxy="https://cli-proxy-vm:3129/",
            )
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_update_service_mesh_profile(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_service_mesh": True,
                "revision": "asm-1-18"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_azure_service_mesh_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-18"]
                )
            )
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_service_mesh": True,
                "enable_ingress_gateway": True,
                "ingress_gateway_type": "Internal",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_azure_service_mesh_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    components=self.models.IstioComponents(
                        ingress_gateways=[
                            self.models.IstioIngressGateway(
                                mode="Internal",
                                enabled=True,
                            )
                        ]
                    )
                )
            )
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_service_mesh": True,
                "key_vault_id": "/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/providers/Microsoft.KeyVault/vaults/foo",
                "ca_cert_object_name": "my-ca-cert",
                "ca_key_object_name": "my-ca-key",
                "root_cert_object_name": "my-root-cert",
                "cert_chain_object_name": "my-cert-chain",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_azure_service_mesh_profile(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    certificate_authority=self.models.IstioCertificateAuthority(
                        plugin=self.models.IstioPluginCertificateAuthority(
                            key_vault_id='/subscriptions/8ecadfc9-d1a3-4ea4-b844-0d9f87e4d7c8/resourceGroups/foo/providers/Microsoft.KeyVault/vaults/foo',
                            cert_object_name='my-ca-cert',
                            key_object_name='my-ca-key',
                            root_cert_object_name='my-root-cert',
                            cert_chain_object_name='my-cert-chain',
                        )
                    )
                )
            )
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_service_mesh": True,
                "enable_egress_gateway": True,
                "istio_egressgateway_name": "istio-egress-1",
                "gateway_configuration_name": "istio-sgc-1",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_azure_service_mesh_profile(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    components=self.models.IstioComponents(
                        egress_gateways=[
                            self.models.IstioEgressGateway(
                                enabled=True,
                                name="istio-egress-1",
                                gateway_configuration_name="istio-sgc-1",
                                namespace=CONST_AZURE_SERVICE_MESH_DEFAULT_EGRESS_NAMESPACE,
                            )
                        ]
                    )
                ),
            ),
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        # aks mesh upgrade start
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "mesh_upgrade_command": CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_START,
                "revision": "asm-1-18"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17"]
                )
            )
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_azure_service_mesh_profile(mc_5)
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17", "asm-1-18"]
                )
            )
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)

        # aks mesh upgrade complete
        dec_6 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "mesh_upgrade_command": CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_COMPLETE
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17", "asm-1-18"]
                )
            )
        )
        dec_6.context.attach_mc(mc_6)
        with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
                return_value=True,
        ):
            dec_mc_6 = dec_6.update_azure_service_mesh_profile(mc_6)
        ground_truth_mc_6 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-18"]
                )
            )
        )
        self.assertEqual(dec_mc_6, ground_truth_mc_6)

        # aks mesh upgrade rollback
        dec_7 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "mesh_upgrade_command": CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_ROLLBACK
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17", "asm-1-18"]
                )
            )
        )
        dec_7.context.attach_mc(mc_7)
        with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n",
                return_value=True,
        ):
            dec_mc_7 = dec_7.update_azure_service_mesh_profile(mc_7)
        ground_truth_mc_7 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17"]
                )
            )
        )
        self.assertEqual(dec_mc_7, ground_truth_mc_7)

        # az aks mesh upgrade rollback - when upgrade is not in progress
        dec_8 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "mesh_upgrade_command": CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_ROLLBACK
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_8 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17"]
                )
            )
        )
        dec_8.context.attach_mc(mc_8)
        with self.assertRaises(ArgumentUsageError):
            dec_8.update_azure_service_mesh_profile(mc_8)

        # az aks mesh upgrade complete - when upgrade is not in progress
        dec_9 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "mesh_upgrade_command": CONST_AZURE_SERVICE_MESH_UPGRADE_COMMAND_COMPLETE
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_9 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17"]
                )
            )
        )
        dec_9.context.attach_mc(mc_9)
        with self.assertRaises(ArgumentUsageError):
            dec_9.update_azure_service_mesh_profile(mc_9)

        # az aks mesh enable - when azure service mesh has already been enabled
        dec_10 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_service_mesh": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_10 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Istio",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17"]
                )
            )
        )
        dec_10.context.attach_mc(mc_10)
        with self.assertRaises(ArgumentUsageError):
            dec_10.update_azure_service_mesh_profile(mc_10)

        # az aks mesh disable - when azure service mesh has already been disabled
        dec_10 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_azure_service_mesh": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_10 = self.models.ManagedCluster(
            location="test_location",
            service_mesh_profile=self.models.ServiceMeshProfile(
                mode="Disabled",
                istio=self.models.IstioServiceMesh(
                    revisions=["asm-1-17"]
                )
            )
        )
        dec_10.context.attach_mc(mc_10)
        with self.assertRaises(ArgumentUsageError):
            dec_10.update_azure_service_mesh_profile(mc_10)

        # az aks mesh disable - when azure service mesh was never enabled
        dec_11 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_azure_service_mesh": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_11 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_11.context.attach_mc(mc_11)
        with self.assertRaises(ArgumentUsageError):
            dec_11.update_azure_service_mesh_profile(mc_11)

        # az aks mesh disable-ingress-gateway - when azure service mesh was never enabled
        dec_12 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_ingress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_12 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_12.context.attach_mc(mc_12)
        with self.assertRaises(ArgumentUsageError):
            dec_12.update_azure_service_mesh_profile(mc_12)

        # az aks mesh disable-egress-gateway - when azure service mesh was never enabled
        dec_13 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_egress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_13 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_13.context.attach_mc(mc_13)
        with self.assertRaises(ArgumentUsageError):
            dec_13.update_azure_service_mesh_profile(mc_13)

    def test_set_up_app_routing_profile(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_app_routing": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_ingress_web_app_routing(mc_1)
        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                enabled=True,
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_setup_supportPlan(self):
        # default value in `aks_create`
        ltsDecorator = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "k8s_support_plan": "AKSLongTermSupport"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        premiumSKU = self.models.ManagedClusterSKU(
                name="Base",
                tier="Premium")
        premiumCluster = self.models.ManagedCluster(
            location="test_location",
            support_plan=None,
            sku=premiumSKU,
        )
        ltsDecorator.context.attach_mc(premiumCluster)

        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            ltsDecorator.set_up_k8s_support_plan(None)

        ltsClusterCalculated = ltsDecorator.set_up_k8s_support_plan(premiumCluster)
        expectedLTSCluster = self.models.ManagedCluster(
            location="test_location",
            support_plan="AKSLongTermSupport",
            sku=premiumSKU,
        )
        self.assertEqual(ltsClusterCalculated, expectedLTSCluster)

        nonLTSDecorator = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "k8s_support_plan": "KubernetesOfficial"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        nonLTSDecorator.context.attach_mc(premiumCluster)
        nonLTSClusterCalculated = nonLTSDecorator.set_up_k8s_support_plan(premiumCluster)
        expectedNonLTSCluster = self.models.ManagedCluster(
            location="test_location",
            support_plan="KubernetesOfficial",
            sku=premiumSKU,
        )
        self.assertEqual(nonLTSClusterCalculated, expectedNonLTSCluster)

    def test_set_up_custom_ca_trust_certificates(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"custom_ca_trust_certificates": get_test_data_file_path("certs.txt")},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_custom_ca_trust_certificates(mc_1)
        sec_profile = self.models.ManagedClusterSecurityProfile(
            custom_ca_trust_certificates=[str.encode(CUSTOM_CA_TEST_CERT_STR) for _ in range(2)]
        )
        ground_truth_mc_1 = self.models.ManagedCluster(location="test_location", security_profile=sec_profile)
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_run_command(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"disable_run_command": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_run_command(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
                api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                    disable_run_command=True
                )
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_ingress_web_app_routing(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_addons": "web_application_routing",
                "dns_zone_resource_ids": "test_dns_zone_resource_id",
                "app_routing_default_nginx_controller": "External"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_ingress_web_app_routing(mc_1)
        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                enabled=True,
                dns_zone_resource_ids=["test_dns_zone_resource_id"],
                nginx=self.models.ManagedClusterIngressProfileNginx(
                    default_ingress_controller_type="External"
                )
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_ingress_profile_app_routing_istio(self):
        # Test with enable_app_routing_istio parameter
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_app_routing_istio": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_ingress_profile_app_routing_istio(mc_1)

        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                gateway_api_implementations=self.models.ManagedClusterWebAppRoutingGatewayAPIImplementations(
                    app_routing_istio=self.models.ManagedClusterAppRoutingIstio(
                        mode=CONST_APP_ROUTING_ISTIO_MODE_ENABLED
                    )
                )
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Test without enable_app_routing_istio parameter (should not set anything)
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_ingress_profile_app_routing_istio(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # Test with enable_app_routing_istio=False (should not set anything)
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_app_routing_istio": False},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_ingress_profile_app_routing_istio(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_set_up_ingress_profile_gateway_api(self):
        # Test with enable_gateway_api parameter
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_gateway_api": True},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_ingress_profile_gateway_api(mc_1)

        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            gateway_api=self.models.ManagedClusterIngressProfileGatewayConfiguration(
                installation=CONST_MANAGED_GATEWAY_INSTALLATION_STANDARD
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Test without enable_gateway_api parameter (should not set gateway_api)
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_ingress_profile_gateway_api(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # Test with enable_gateway_api=False (should not set gateway_api)
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {"enable_gateway_api": False},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_ingress_profile_gateway_api(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_set_up_app_routing_profile_with_no_nginx(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_app_routing": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_ingress_web_app_routing(mc_1)
        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                enabled=True,
                nginx=None
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_set_up_app_routing_profile_with_specified_nginx(self):
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_app_routing": True,
                "app_routing_default_nginx_controller": "External",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_ingress_web_app_routing(mc_1)
        ground_truth_ingress_profile_1 = self.models.ManagedClusterIngressProfile(
            web_app_routing=self.models.ManagedClusterIngressProfileWebAppRouting(
                enabled=True,
                nginx=self.models.ManagedClusterIngressProfileNginx(default_ingress_controller_type="External")
            )
        )
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location", ingress_profile=ground_truth_ingress_profile_1
        )

        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_update_supportPlan(self):
        # default value in `aks_create`
        noopDecorator = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        premiumSKU = self.models.ManagedClusterSKU(
                name="Base",
                tier="Premium")
        ltsCluster = self.models.ManagedCluster(
            location="test_location",
            sku=premiumSKU,
            support_plan="AKSLongTermSupport",
        )
        noopDecorator.context.attach_mc(ltsCluster)

        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            noopDecorator.update_k8s_support_plan(None)

        ltsClusterCalculated = noopDecorator.update_k8s_support_plan(ltsCluster)
        self.assertEqual(ltsClusterCalculated, ltsCluster)

        disableLTSDecorator = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "k8s_support_plan": "KubernetesOfficial"
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        disableLTSDecorator.context.attach_mc(ltsCluster)
        nonLTSClusterCalculated = disableLTSDecorator.update_k8s_support_plan(ltsCluster)
        expectedNonLTSCluster = self.models.ManagedCluster(
            location="test_location",
            support_plan="KubernetesOfficial",
            sku=premiumSKU,
        )
        self.assertEqual(nonLTSClusterCalculated, expectedNonLTSCluster)

        normalCluster = self.models.ManagedCluster(
            location="test_location",
            sku=self.models.ManagedClusterSKU(
                name="Base",
                tier="Standard"),
            support_plan="KubernetesOfficial",
        )
        noopDecorator3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        noopDecorator3.context.attach_mc(normalCluster)
        normalClusterCalculated = noopDecorator3.update_k8s_support_plan(normalCluster)
        self.assertEqual(normalClusterCalculated, normalCluster)
    
    def test_mc_get_acns_enablement_with_perf(self):
        # Default, not set.
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_acns_enablement_with_perf(), (None, None, None, None))

        # Flag set to True.
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_acns_enablement_with_perf(), (True, None, None, None))

        # Flag set to True.
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_3.get_acns_enablement_with_perf(), (True, None, None, None))

        # Flag set to True and False.
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "disable_acns": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        # fail on get_acns mutual exclusive error
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_4.get_acns_enablement_with_perf()

        # Flag set to False.
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_acns": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_5.get_acns_enablement_with_perf(), (False, None, None, None))

        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "disable_acns_observability": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_6.get_acns_enablement_with_perf(), (True, False, None, None))

        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "disable_acns_security": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_7.get_acns_enablement_with_perf(), (True, None, False, None))

        ctx_8 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "acns_datapath_acceleration_mode": "BpfVeth",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_8.get_acns_enablement_with_perf(), (True, None, None, True))

        # Illegal flags
        ctx_9 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "disable_acns_security": True,
                    "disable_acns_observability": True,
                    # acns performance is None by default
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        # fail on get_acns mutual exclusive error
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_9.get_acns_enablement_with_perf()
        
        # Illegal flags
        ctx_10 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_acns": True,
                    "enable_acns_security": True,
                    "disable_acns_observability": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        # fail on get_acns mutual exclusive error
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_10.get_acns_enablement_with_perf()


        # only acns and perf flags
        ctx_11 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "disable_acns_security": True,
                    "disable_acns_observability": True,
                    "acns_datapath_acceleration_mode": "BpfVeth",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_11.get_acns_enablement_with_perf(), (True, False, False, True))


        # illegal flags with update
        ctx_12 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "disable_acns_security": True,
                    "disable_acns_observability": True,
                    "acns_datapath_acceleration_mode": "None",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        # fail on get_acns mutual exclusive error
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_12.get_acns_enablement_with_perf()

        # only acns and perf flags
        ctx_13 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "disable_acns_security": True,
                    "disable_acns_observability": True,
                    "acns_datapath_acceleration_mode": "BpfVeth",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_13.get_acns_enablement_with_perf(), (True, False, False, True))

    def test_mc_get_acns_datapath_acceleration_mode(self):
        # Default, not set.
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_1.get_acns_datapath_acceleration_mode())

        # BpfVeth with enable_acns.
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "acns_datapath_acceleration_mode": "BpfVeth",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE
        )
        self.assertEqual(ctx_2.get_acns_datapath_acceleration_mode(), "BpfVeth")

        # None value with enable_acns.
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "acns_datapath_acceleration_mode": "None"
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_acns_datapath_acceleration_mode(), "None")

        # unspecified with acns enabled.
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertIsNone(ctx_4.get_acns_datapath_acceleration_mode())

    def test_mc_get_acns_transit_encryption_type(self):
        # Default, not set.
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertIsNone(ctx_1.get_acns_transit_encryption_type())

        # WireGuard with enable_acns.
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "acns_transit_encryption_type": "WireGuard",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_acns_transit_encryption_type(), "WireGuard")

        # None value with enable_acns.
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "acns_transit_encryption_type": "None",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_acns_transit_encryption_type(), "None")

        # Mutual exclusivity with disable_acns_security.
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "enable_acns": True,
                    "acns_transit_encryption_type": "WireGuard",
                    "disable_acns_security": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_4.get_acns_transit_encryption_type()

        # Mutual exclusivity with disable_acns.
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "disable_acns": True,
                    "acns_transit_encryption_type": "WireGuard",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_5.get_acns_transit_encryption_type()

        # Requires enable_acns on create.
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_transit_encryption_type": "WireGuard",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_6.get_acns_transit_encryption_type()

        # Allowed on update without enable_acns.
        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_transit_encryption_type": "WireGuard",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_7.get_acns_transit_encryption_type(), "WireGuard")

    def test_update_network_profile_advanced_networking(self):
        # test update network dataplane
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16"
            ),
        )

        dec_1.context.attach_mc(mc_1)
        # fail on passing the wrong mc object
        with self.assertRaises(CLIInternalError):
            dec_1.update_network_profile_advanced_networking(None)
        dec_mc_1 = dec_1.update_network_profile_advanced_networking(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                    observability=self.models.AdvancedNetworkingObservability(enabled=True),
                    security=self.models.AdvancedNetworkingSecurity(enabled=True),
                ),
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

    def test_update_network_profile_advanced_networking_acns_no_performance(self):
        # Update mode - ACNS enabled without performance being set
        # Verify performance is None (not the string "None")
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
            ),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_network_profile_advanced_networking(mc_1)

        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking)
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.enabled, True)
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.observability.enabled, True)
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.security.enabled, True)
        self.assertIsNone(dec_mc_1.network_profile.advanced_networking.performance)

    def test_get_acns_advanced_networkpolicies(self):
        # Default, not set.
        ctx_1 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict({}),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_1.get_acns_advanced_networkpolicies(), None)

        # Set to "None" (valid value)
        ctx_2 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_advanced_networkpolicies": "None",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_2.get_acns_advanced_networkpolicies(), "None")

        # Set to "FQDN"
        ctx_3 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_advanced_networkpolicies": "FQDN",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_3.get_acns_advanced_networkpolicies(), "FQDN")

        # Set to "L7"
        ctx_4 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_advanced_networkpolicies": "L7",
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.CREATE,
        )
        self.assertEqual(ctx_4.get_acns_advanced_networkpolicies(), "L7")

        # Mutual exclusive error with disable_acns_security
        ctx_5 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_advanced_networkpolicies": "FQDN",
                    "disable_acns_security": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_5.get_acns_advanced_networkpolicies()

        # Mutual exclusive error with disable_acns
        ctx_6 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_advanced_networkpolicies": "L7",
                    "disable_acns": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_6.get_acns_advanced_networkpolicies()

        # Mutual exclusive error with both disable flags
        ctx_7 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_advanced_networkpolicies": "FQDN",
                    "disable_acns_security": True,
                    "disable_acns": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        with self.assertRaises(MutuallyExclusiveArgumentError):
            ctx_7.get_acns_advanced_networkpolicies()

        # Valid case with enable_acns
        ctx_8 = AKSManagedClusterContext(
            self.cmd,
            AKSManagedClusterParamDict(
                {
                    "acns_advanced_networkpolicies": "FQDN",
                    "enable_acns": True,
                }
            ),
            self.models,
            decorator_mode=DecoratorMode.UPDATE,
        )
        self.assertEqual(ctx_8.get_acns_advanced_networkpolicies(), "FQDN")

    def test_set_up_network_profile_acns_advanced_networkpolicies(self):
        # Create mode - set advanced network policies with new security object
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_advanced_networkpolicies": "FQDN",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_network_profile(mc_1)

        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking)
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking.security)
        self.assertEqual(
            dec_mc_1.network_profile.advanced_networking.security.advanced_network_policies,
            "FQDN"
        )

        # Create mode - set advanced network policies with existing security object
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "disable_acns_security": False,
                "acns_advanced_networkpolicies": "L7",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_network_profile(mc_2)

        self.assertIsNotNone(dec_mc_2.network_profile.advanced_networking)
        self.assertEqual(dec_mc_2.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_2.network_profile.advanced_networking.security)
        self.assertEqual(
            dec_mc_2.network_profile.advanced_networking.security.advanced_network_policies,
            "L7"
        )

        # Create mode - set advanced network policies to "None"
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_advanced_networkpolicies": "None",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_network_profile(mc_3)

        self.assertIsNotNone(dec_mc_3.network_profile.advanced_networking)
        self.assertEqual(dec_mc_3.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_3.network_profile.advanced_networking.security)
        self.assertEqual(
            dec_mc_3.network_profile.advanced_networking.security.advanced_network_policies,
            "None"
        )

    def test_set_up_network_profile_acns_performance(self):
        # Create mode - ACNS enabled with BpfVeth datapath acceleration mode
        dec_1 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_datapath_acceleration_mode": CONST_ACNS_DATAPATH_ACCELERATION_MODE_BPFVETH,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.set_up_network_profile(mc_1)

        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking)
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking.performance)
        self.assertEqual(
            dec_mc_1.network_profile.advanced_networking.performance.acceleration_mode,
            CONST_ACNS_DATAPATH_ACCELERATION_MODE_BPFVETH,
        )

        # Create mode - ACNS enabled with "None" datapath acceleration mode
        dec_2 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_datapath_acceleration_mode": CONST_ACNS_DATAPATH_ACCELERATION_MODE_NONE,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.set_up_network_profile(mc_2)

        self.assertIsNotNone(dec_mc_2.network_profile.advanced_networking)
        self.assertEqual(dec_mc_2.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_2.network_profile.advanced_networking.performance)
        self.assertEqual(
            dec_mc_2.network_profile.advanced_networking.performance.acceleration_mode,
            CONST_ACNS_DATAPATH_ACCELERATION_MODE_NONE,
        )

        # Create mode - ACNS enabled without performance being set
        # Verify performance is None (not the string "None")
        dec_3 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.set_up_network_profile(mc_3)

        self.assertIsNotNone(dec_mc_3.network_profile.advanced_networking)
        self.assertEqual(dec_mc_3.network_profile.advanced_networking.enabled, True)
        self.assertIsNone(dec_mc_3.network_profile.advanced_networking.performance)

    def test_update_network_profile_advanced_networking_with_networkpolicies(self):
        # Update mode - add advanced network policies with new security object
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_advanced_networkpolicies": "FQDN",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
            ),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_network_profile_advanced_networking(mc_1)

        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking)
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking.security)
        self.assertEqual(
            dec_mc_1.network_profile.advanced_networking.security.advanced_network_policies,
            "FQDN"
        )

        # Update mode - add advanced network policies with existing security enabled
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "enable_acns_security": True,
                "acns_advanced_networkpolicies": "L7",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_network_profile_advanced_networking(mc_2)

        self.assertIsNotNone(dec_mc_2.network_profile.advanced_networking)
        self.assertEqual(dec_mc_2.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_2.network_profile.advanced_networking.security)
        self.assertEqual(
            dec_mc_2.network_profile.advanced_networking.security.advanced_network_policies,
            "L7"
        )

        # Update mode - change advanced network policies value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_advanced_networkpolicies": "None",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                    security=self.models.AdvancedNetworkingSecurity(
                        enabled=True,
                        advanced_network_policies="FQDN",
                    ),
                ),
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_network_profile_advanced_networking(mc_3)

        self.assertIsNotNone(dec_mc_3.network_profile.advanced_networking)
        self.assertEqual(dec_mc_3.network_profile.advanced_networking.enabled, True)
        self.assertIsNotNone(dec_mc_3.network_profile.advanced_networking.security)
        self.assertEqual(
            dec_mc_3.network_profile.advanced_networking.security.advanced_network_policies,
            "None"
        )
        # Verify existing security.enabled is preserved
        self.assertEqual(dec_mc_3.network_profile.advanced_networking.security.enabled, True)

    def test_update_network_profile_advanced_networking_preserves_existing_state(self):
        # Test that updating only network policies preserves existing observability and security settings
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_advanced_networkpolicies": "L7",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                    observability=self.models.AdvancedNetworkingObservability(
                        enabled=True,
                    ),
                    security=self.models.AdvancedNetworkingSecurity(
                        enabled=True,
                        advanced_network_policies="FQDN",
                        transit_encryption=self.models.AdvancedNetworkingSecurityTransitEncryption(
                            type="WireGuard",
                        ),
                    ),
                ),
            ),
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_network_profile_advanced_networking(mc_1)

        # Verify the updated field changed
        self.assertEqual(
            dec_mc_1.network_profile.advanced_networking.security.advanced_network_policies,
            "L7"
        )
        # Verify existing observability is preserved
        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking.observability)
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.observability.enabled, True)
        # Verify existing security.enabled is preserved
        self.assertEqual(dec_mc_1.network_profile.advanced_networking.security.enabled, True)
        # Verify existing transit encryption is preserved
        self.assertIsNotNone(dec_mc_1.network_profile.advanced_networking.security.transit_encryption)
        self.assertEqual(
            dec_mc_1.network_profile.advanced_networking.security.transit_encryption.type,
            "WireGuard"
        )

        # Test that updating only observability preserves existing security settings
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "disable_acns_observability": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                    observability=self.models.AdvancedNetworkingObservability(
                        enabled=True,
                    ),
                    security=self.models.AdvancedNetworkingSecurity(
                        enabled=True,
                        advanced_network_policies="FQDN",
                    ),
                ),
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_network_profile_advanced_networking(mc_2)

        # Verify observability was updated
        self.assertEqual(dec_mc_2.network_profile.advanced_networking.observability.enabled, False)
        # Verify existing security is fully preserved
        self.assertIsNotNone(dec_mc_2.network_profile.advanced_networking.security)
        self.assertEqual(dec_mc_2.network_profile.advanced_networking.security.enabled, True)
        self.assertEqual(
            dec_mc_2.network_profile.advanced_networking.security.advanced_network_policies,
            "FQDN"
        )

        # Test that disabling ACNS preserves existing sub-objects (server may need them for state tracking)
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_acns": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                    observability=self.models.AdvancedNetworkingObservability(
                        enabled=True,
                    ),
                    security=self.models.AdvancedNetworkingSecurity(
                        enabled=True,
                        advanced_network_policies="FQDN",
                    ),
                ),
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_network_profile_advanced_networking(mc_3)

        # Verify ACNS disabled
        self.assertEqual(dec_mc_3.network_profile.advanced_networking.enabled, False)
        # Verify sub-objects are preserved but explicitly disabled
        self.assertIsNotNone(dec_mc_3.network_profile.advanced_networking.observability)
        self.assertEqual(dec_mc_3.network_profile.advanced_networking.observability.enabled, False)
        self.assertIsNotNone(dec_mc_3.network_profile.advanced_networking.security)
        self.assertEqual(dec_mc_3.network_profile.advanced_networking.security.enabled, False)

    def test_update_network_profile_advanced_networking_with_transit_encryption(self):
        # test update with transit encryption
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_transit_encryption_type": "WireGuard",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )

        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_network_profile_advanced_networking(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                    observability=self.models.AdvancedNetworkingObservability(enabled=True),
                    security=self.models.AdvancedNetworkingSecurity(
                        enabled=True,
                        transit_encryption=self.models.AdvancedNetworkingSecurityTransitEncryption(
                            type="WireGuard",
                        ),
                    ),
                ),
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # test update with transit encryption and security explicitly enabled
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "acns_transit_encryption_type": "WireGuard",
                "disable_acns_security": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )

        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_network_profile_advanced_networking(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                    observability=self.models.AdvancedNetworkingObservability(enabled=True),
                    security=self.models.AdvancedNetworkingSecurity(
                        enabled=True,
                        transit_encryption=self.models.AdvancedNetworkingSecurityTransitEncryption(
                            type="WireGuard",
                        ),
                    ),
                ),
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_update_custom_ca_certificates(self):
        # set to non-empty
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "custom_ca_trust_certificates": get_test_data_file_path("certs.txt"),
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_1.context.set_intermediate(
            "subscription_id", "test_subscription_id"
        )

        dec_mc_1 = dec_1.update_custom_ca_trust_certificates(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                custom_ca_trust_certificates=[str.encode(CUSTOM_CA_TEST_CERT_STR) for _ in range(2)]
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # set to empty
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {"custom_ca_trust_certificates": None},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                custom_ca_trust_certificates=None
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_2.context.set_intermediate(
            "subscription_id", "test_subscription_id"
        )

        dec_mc_2 = dec_2.update_custom_ca_trust_certificates(mc_2)

        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                custom_ca_trust_certificates=None
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # test removing certificates by providing empty file
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "custom_ca_trust_certificates": get_test_data_file_path("certs_empty.txt"),
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # Start with a cluster that has existing certificates
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                custom_ca_trust_certificates=[str.encode(CUSTOM_CA_TEST_CERT_STR) for _ in range(2)]
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_3.context.set_intermediate(
            "subscription_id", "test_subscription_id"
        )

        dec_mc_3 = dec_3.update_custom_ca_trust_certificates(mc_3)

        # After update with empty file, certificates should be removed (empty list)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            security_profile=self.models.ManagedClusterSecurityProfile(
                custom_ca_trust_certificates=[]
            ),
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_update_run_command(self):
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_run_command": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_run_command(mc_1)

        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=True
            )
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_run_command": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=True
            )
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_run_command(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=False
            )
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_run_command": False,
                "disable_run_command": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=True
            )
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_run_command(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                disable_run_command=True
            )
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_enable_disable_static_egress_gateway(self):
        # Should not update mc if unset
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_static_egress_gateway(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Should error if both set
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_static_egress_gateway": True,
                "enable_static_egress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_1.update_static_egress_gateway(mc_1)

        # Should error if network profile is not set
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_static_egress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_2.context.attach_mc(mc_2)
        with self.assertRaises(UnknownError):
            dec_2.update_static_egress_gateway(mc_2)

        # custom value
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_static_egress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="kubenet",
            ),
        )
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_static_egress_gateway(mc_3)
        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="kubenet",
                static_egress_gateway_profile=self.models.ManagedClusterStaticEgressGatewayProfile(
                    enabled=True,
                ),
            ),
        )
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

        # custom value
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_static_egress_gateway": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )

        mc_4 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="kubenet",
                static_egress_gateway_profile=self.models.ManagedClusterStaticEgressGatewayProfile(
                    enabled=True,
                ),
            ),
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_static_egress_gateway(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="kubenet",
                static_egress_gateway_profile=self.models.ManagedClusterStaticEgressGatewayProfile(
                    enabled=False,
                ),
            ),
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

    def test_update_vmas_to_vms(self):
        # Should not update mc if unset
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_vmas_to_vms(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(
            location="test_location",
        )
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Should raise error if trying to migrate non-vmas cluster to vms
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "migrate_vmas_to_vms": True,
                 "yes": True,
           },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        ap_1 = self.models.ManagedClusterAgentPoolProfile(
            name="test_np_name",
            type=CONST_VIRTUAL_MACHINE_SCALE_SETS,
        )
        mc_1.agent_pool_profiles = [ap_1]
        dec_1.context.attach_mc(mc_1)
        with self.assertRaises(ArgumentUsageError):
            dec_1.update_vmas_to_vms(mc_1)

        # Should raise error if cluster has more than 1 AP
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "migrate_vmas_to_vms": True,
                "yes": True,                
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        ap_2_1 = self.models.ManagedClusterAgentPoolProfile(
            name="test_np_name_1",
            type=CONST_AVAILABILITY_SET,
        )
        ap_2_2 = self.models.ManagedClusterAgentPoolProfile(
            name="test_np_name_2",
            type=CONST_AVAILABILITY_SET,
        )
        mc_2.agent_pool_profiles = [ap_2_1, ap_2_2]
        dec_2.context.attach_mc(mc_2)
        with self.assertRaises(ArgumentUsageError):
            dec_2.update_vmas_to_vms(mc_2)

        # Should migrate vmas-blb to vms-slb
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "migrate_vmas_to_vms": True,
                "yes": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
        )
        ap_3 = self.models.ManagedClusterAgentPoolProfile(
            name="test_np_name",
            type=CONST_AVAILABILITY_SET,
        )
        network_profile_3 = self.models.ContainerServiceNetworkProfile(
            load_balancer_sku=CONST_LOAD_BALANCER_SKU_BASIC,
        )
        mc_3.agent_pool_profiles = [ap_3]
        mc_3.network_profile = network_profile_3
        dec_3.context.attach_mc(mc_3)
        dec_mc_3 = dec_3.update_vmas_to_vms(mc_3)

        ground_truth_mc_3 = self.models.ManagedCluster(
            location="test_location",
        )
        ground_truth_ap_3 = self.models.ManagedClusterAgentPoolProfile(
            name="test_np_name",
            type=CONST_VIRTUAL_MACHINES,
        )
        ground_truth_network_profile_3 = self.models.ContainerServiceNetworkProfile(
            load_balancer_sku=CONST_LOAD_BALANCER_SKU_STANDARD,
        )
        ground_truth_mc_3.agent_pool_profiles = [ground_truth_ap_3]
        ground_truth_mc_3.network_profile = ground_truth_network_profile_3
        self.assertEqual(dec_mc_3, ground_truth_mc_3)

    def test_update_node_provisioning_profile(self):
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        # Not specified case
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_node_provisioning_profile(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Set Mode to Auto
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "node_provisioning_mode": "Auto",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_node_provisioning_profile(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            node_provisioning_profile=self.models.ManagedClusterNodeProvisioningProfile(
                mode="Auto",
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Set Mode to Auto and DefaultPools to None
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "node_provisioning_mode": "Auto",
                "node_provisioning_default_pools": "None",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_node_provisioning_profile(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            node_provisioning_profile=self.models.ManagedClusterNodeProvisioningProfile(
                mode="Auto",
                default_node_pools="None",
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

    def test_enable_container_network_logs(self):
        # Case 1: enable_acns, enable monitoring addons_profile, enable container_network_logs
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_monitoring_profile_flow_logs(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                ),
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Case 2: acns is enabled, monitoring is enabled, disable container network logs
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                ),
            ),
        )
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_monitoring_profile_flow_logs(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_DISABLED,
                ),
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # Case 3: enable_acns, enable_container_network_logs, but monitoring does not exist
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_acns": True,
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
        )
        dec_3.context.attach_mc(mc_3)
        with self.assertRaises(InvalidArgumentValueError):
            dec_3.update_monitoring_profile_flow_logs(mc_3)

        # Case 4: enable_acns, enable monitoring addons_profile, enable container_network_logs for ClusterCreate context
        dec_4 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "name": "test_name",
                "resource_group_name": "test_rg_name",
                "location": "test_location",
                "vnet_subnet_id": "test_vnet_subnet_id",
                "enable_addons": "monitoring",
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_msi_auth_for_monitoring": True,
                "enable_acns": True,
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )
        dec_4.context.set_intermediate("subscription_id", "test_subscription_id")
        dec_4.context.attach_mc(mc_4)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            dec_mc_4 = dec_4.set_up_addon_profiles(mc_4)
        ground_truth_mc_4 = {
            CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                enabled=True,
                config={
                    CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "/test_workspace_resource_id",
                    CONST_MONITORING_USING_AAD_MSI_AUTH: "true",
                },
            ),
        }
        self.assertEqual(dec_mc_4.addon_profiles["omsagent"], ground_truth_mc_4["omsagent"])
        self.assertEqual(
            dec_mc_4.azure_monitor_profile.container_insights.container_network_logs,
            CONST_CONTAINER_NETWORK_LOGS_ENABLED,
        )

        # Case 5: enable_acns and enable_container_network_logs without monitoring addon
        dec_5 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "name": "test_name",
                "resource_group_name": "test_rg_name",
                "location": "test_location",
                "vnet_subnet_id": "test_vnet_subnet_id",
                "enable_addons": "",
                "enable_acns": True,
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )
        dec_5.context.set_intermediate("subscription_id", "test_subscription_id")
        dec_5.context.attach_mc(mc_5)
        with self.assertRaises(InvalidArgumentValueError):
            with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring",
                return_value=None,
            ):
                dec_5.set_up_addon_profiles(mc_5)

        # Case 6: enable_monitoring addon with container_network_logs, but acns is not enabled
        dec_6 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "name": "test_name",
                "resource_group_name": "test_rg_name",
                "location": "test_location",
                "vnet_subnet_id": "test_vnet_subnet_id",
                "enable_addons": "monitoring",
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_msi_auth_for_monitoring": True,
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_6 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )
        dec_6.context.set_intermediate("subscription_id", "test_subscription_id")
        dec_6.context.attach_mc(mc_6)
        with self.assertRaises(InvalidArgumentValueError):
            with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring",
                return_value=None,
            ):
                dec_6.set_up_addon_profiles(mc_6)

        # Case 7: enable_container_network_logs for update with ACNS enabled, monitoring enabled, but NOT cilium
        dec_7 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_7 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="azure",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                )
            },
        )
        dec_7.context.attach_mc(mc_7)
        # Should fail since cilium network dataplane is required
        with self.assertRaises(InvalidArgumentValueError):
            dec_7.update_monitoring_profile_flow_logs(mc_7)

        # Case 8: enable_container_network_logs with enable_high_log_scale_mode explicitly set to False
        dec_8 = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            {
                "name": "test_name",
                "resource_group_name": "test_rg_name",
                "location": "test_location",
                "vnet_subnet_id": "test_vnet_subnet_id",
                "enable_addons": "monitoring",
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_msi_auth_for_monitoring": True,
                "enable_acns": True,
                "enable_container_network_logs": True,
                "enable_high_log_scale_mode": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_8 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                pod_cidr="100.64.0.0/16",
                service_cidr="192.168.0.0/16",
            ),
        )
        dec_8.context.set_intermediate("subscription_id", "test_subscription_id")
        dec_8.context.attach_mc(mc_8)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            with patch(
                "azure.cli.command_modules.acs.managed_cluster_decorator.ensure_container_insights_for_monitoring",
                return_value=None,
            ):
                dec_8.set_up_addon_profiles(mc_8)

        # Case 9: UPDATE - enable HLSM only (no CNL), monitoring with MSI auth enabled
        dec_9 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_9 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
        )
        dec_9.context.attach_mc(mc_9)
        dec_mc_9 = dec_9.update_monitoring_profile_flow_logs(mc_9)
        # HLSM should be enabled but CNL remains unset — no containerNetworkLogs change
        # The monitoring_addon_postprocessing_required intermediate should be set
        self.assertTrue(
            dec_9.context.get_intermediate("monitoring_addon_postprocessing_required")
        )
        # Verify HLSM is resolved to True
        self.assertEqual(dec_9.context.get_enable_high_log_scale_mode(), True)
        # Verify CNL was NOT set on the Azure Monitor profile (HLSM alone doesn't set it)
        self.assertIsNone(dec_mc_9.azure_monitor_profile)

        # Case 10: UPDATE - disable HLSM while CNL is active -> should ERROR
        dec_10 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_high_log_scale_mode": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_10 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                ),
            ),
        )
        dec_10.context.attach_mc(mc_10)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_10.update_monitoring_profile_flow_logs(mc_10)

        # Case 11: UPDATE - enable CNL + HLSM=true together
        dec_11 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_container_network_logs": True,
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_11 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
        )
        dec_11.context.attach_mc(mc_11)
        dec_mc_11 = dec_11.update_monitoring_profile_flow_logs(mc_11)
        self.assertEqual(
            dec_mc_11.azure_monitor_profile.container_insights.container_network_logs,
            CONST_CONTAINER_NETWORK_LOGS_ENABLED,
        )
        self.assertTrue(
            dec_11.context.get_intermediate("monitoring_addon_postprocessing_required")
        )
        # Verify HLSM is resolved to True
        self.assertEqual(dec_11.context.get_enable_high_log_scale_mode(), True)

        # Case 12: UPDATE - enable HLSM without monitoring addon -> should ERROR
        dec_12 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_12 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
        )
        dec_12.context.attach_mc(mc_12)
        with self.assertRaises(RequiredArgumentMissingError):
            dec_12.update_monitoring_profile_flow_logs(mc_12)

        # Case 13: UPDATE - enable HLSM without MSI auth -> should ERROR
        dec_13 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_13 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "false"},
                )
            },
        )
        dec_13.context.attach_mc(mc_13)
        with self.assertRaises(RequiredArgumentMissingError):
            dec_13.update_monitoring_profile_flow_logs(mc_13)

        # Case 14: UPDATE - enable CNL + HLSM=false -> should ERROR
        dec_14 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_container_network_logs": True,
                "enable_high_log_scale_mode": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_14 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsagent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
        )
        dec_14.context.attach_mc(mc_14)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_14.update_monitoring_profile_flow_logs(mc_14)

        # Case 15: UPDATE - enable HLSM with camelCase key (omsAgent)
        dec_15 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_high_log_scale_mode": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_15 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsAgent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
        )
        dec_15.context.attach_mc(mc_15)
        dec_mc_15 = dec_15.update_monitoring_profile_flow_logs(mc_15)
        self.assertTrue(
            dec_15.context.get_intermediate("monitoring_addon_postprocessing_required")
        )
        self.assertEqual(dec_15.context.get_enable_high_log_scale_mode(), True)

        # Case 16: UPDATE - enable CNL with camelCase key (omsAgent)
        dec_16 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_container_network_logs": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_16 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsAgent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
        )
        dec_16.context.attach_mc(mc_16)
        dec_mc_16 = dec_16.update_monitoring_profile_flow_logs(mc_16)
        self.assertEqual(
            dec_mc_16.azure_monitor_profile.container_insights.container_network_logs,
            CONST_CONTAINER_NETWORK_LOGS_ENABLED,
        )
        self.assertTrue(
            dec_16.context.get_intermediate("monitoring_addon_postprocessing_required")
        )

        # Case 17: UPDATE - disable HLSM with camelCase key, CNL active -> should ERROR
        dec_17 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_high_log_scale_mode": False,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_17 = self.models.ManagedCluster(
            location="test_location",
            network_profile=self.models.ContainerServiceNetworkProfile(
                network_plugin="azure",
                network_plugin_mode="overlay",
                network_dataplane="cilium",
                advanced_networking=self.models.AdvancedNetworking(
                    enabled=True,
                ),
            ),
            addon_profiles={
                "omsAgent": self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                ),
            ),
        )
        dec_17.context.attach_mc(mc_17)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_17.update_monitoring_profile_flow_logs(mc_17)

    def test_update_azure_monitor_profile_enable_app_monitoring(self):
        # Test enabling app monitoring on a cluster without existing azure_monitor_profile
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_monitor_app_monitoring": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_azure_monitor_profile(mc_1)

        self.assertIsNotNone(dec_mc_1.azure_monitor_profile)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation)
        self.assertTrue(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation.enabled)

    def test_update_azure_monitor_profile_enable_app_monitoring_with_existing_metrics(self):
        # Test enabling app monitoring on a cluster that already has metrics profile
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_azure_monitor_app_monitoring": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(
                    enabled=True,
                    kube_state_metrics=self.models.ManagedClusterAzureMonitorProfileKubeStateMetrics(
                        metric_labels_allowlist="",
                        metric_annotations_allow_list="",
                    )
                )
            )
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_azure_monitor_profile(mc_1)

        # app_monitoring should be added without overwriting existing metrics
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.metrics)
        self.assertTrue(dec_mc_1.azure_monitor_profile.metrics.enabled)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring)
        self.assertTrue(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation.enabled)

    def test_update_azure_monitor_profile_disable_app_monitoring(self):
        # Test disabling app monitoring on a cluster with existing azure_monitor_profile
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_azure_monitor_app_monitoring": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                app_monitoring=self.models.ManagedClusterAzureMonitorProfileAppMonitoring(
                    auto_instrumentation=self.models.ManagedClusterAzureMonitorProfileAppMonitoringAutoInstrumentation(
                        enabled=True
                    )
                )
            )
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_azure_monitor_profile(mc_1)

        self.assertIsNotNone(dec_mc_1.azure_monitor_profile)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation)
        self.assertFalse(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation.enabled)

    def test_update_azure_monitor_profile_disable_app_monitoring_no_existing_profile(self):
        # Test disabling app monitoring on a cluster with no existing azure_monitor_profile (null-safety)
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_azure_monitor_app_monitoring": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_azure_monitor_profile(mc_1)

        self.assertIsNotNone(dec_mc_1.azure_monitor_profile)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation)
        self.assertFalse(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation.enabled)

    def test_update_azure_monitor_profile_disable_app_monitoring_no_existing_app_monitoring(self):
        # Test disabling app monitoring on a cluster with azure_monitor_profile but no app_monitoring
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_azure_monitor_app_monitoring": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(
                    enabled=True,
                )
            )
        )
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_azure_monitor_profile(mc_1)

        self.assertIsNotNone(dec_mc_1.azure_monitor_profile)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.metrics)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring)
        self.assertIsNotNone(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation)
        self.assertFalse(dec_mc_1.azure_monitor_profile.app_monitoring.auto_instrumentation.enabled)

    def test_update_enable_control_plane_metrics_requires_parent_metrics(self):
        # Update path: --enable-control-plane-metrics on a cluster that has neither
        # Azure Monitor metrics already enabled nor --enable-azure-monitor-metrics in
        # the same command must raise RequiredArgumentMissingError.
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_control_plane_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
        )
        dec.context.attach_mc(mc)

        with self.assertRaises(RequiredArgumentMissingError):
            dec.context.get_enable_control_plane_metrics()

    def test_update_enable_control_plane_metrics_already_enabled_cluster_succeeds(self):
        # Update path: --enable-control-plane-metrics on a cluster that already has
        # Azure Monitor metrics enabled should succeed without requiring
        # --enable-azure-monitor-metrics.
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_control_plane_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(enabled=True)
            ),
        )
        dec.context.attach_mc(mc)

        self.assertTrue(dec.context.get_enable_control_plane_metrics())

        dec_mc = dec.update_azure_monitor_profile(mc)

        self.assertIsNotNone(dec_mc.azure_monitor_profile.metrics.control_plane)
        self.assertTrue(dec_mc.azure_monitor_profile.metrics.control_plane.enabled)

    def test_update_enable_control_plane_metrics_with_disable_metrics_raises(self):
        # Update path: --enable-control-plane-metrics combined with
        # --disable-azure-monitor-metrics in the same command must be rejected to
        # avoid producing an inconsistent payload.
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_control_plane_metrics": True,
                "disable_azure_monitor_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(enabled=True)
            ),
        )
        dec.context.attach_mc(mc)

        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec.context.get_enable_control_plane_metrics()

    def test_update_enable_control_plane_metrics_with_disable_control_plane_raises(self):
        # --enable-control-plane-metrics together with --disable-control-plane-metrics
        # in the same command must raise MutuallyExclusiveArgumentError.
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_control_plane_metrics": True,
                "disable_control_plane_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(enabled=True)
            ),
        )
        dec.context.attach_mc(mc)

        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec.context.get_enable_control_plane_metrics()

    def test_update_disable_control_plane_metrics_sets_enabled_false(self):
        # --disable-control-plane-metrics on a cluster that has it enabled should
        # produce a payload with control_plane.enabled=False.
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_control_plane_metrics": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(
                    enabled=True,
                    control_plane=self.models.ManagedClusterAzureMonitorProfileMetricsControlPlane(
                        enabled=True
                    ),
                )
            ),
        )
        dec.context.attach_mc(mc)

        dec_mc = dec.update_azure_monitor_profile(mc)

        self.assertIsNotNone(dec_mc.azure_monitor_profile.metrics.control_plane)
        self.assertFalse(dec_mc.azure_monitor_profile.metrics.control_plane.enabled)

    def test_update_upstream_kubescheduler_user_configuration(self):
        # Test default behavior - no configuration change
        dec_0 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {},
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_0 = self.models.ManagedCluster(location="test_location")
        dec_0.context.attach_mc(mc_0)
        dec_mc_0 = dec_0.update_upstream_kubescheduler_user_configuration(mc_0)
        ground_truth_mc_0 = self.models.ManagedCluster(location="test_location")
        self.assertEqual(dec_mc_0, ground_truth_mc_0)

        # Test enabling upstream kubescheduler user configuration
        dec_1 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_upstream_kubescheduler_user_configuration": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_1 = self.models.ManagedCluster(location="test_location")
        dec_1.context.attach_mc(mc_1)
        dec_mc_1 = dec_1.update_upstream_kubescheduler_user_configuration(mc_1)
        ground_truth_mc_1 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.MANAGED_BY_CRD
                )
            ),
        )
        self.assertEqual(dec_mc_1, ground_truth_mc_1)

        # Test disabling upstream kubescheduler user configuration
        dec_2 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_upstream_kubescheduler_user_configuration": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_2 = self.models.ManagedCluster(location="test_location")
        dec_2.context.attach_mc(mc_2)
        dec_mc_2 = dec_2.update_upstream_kubescheduler_user_configuration(mc_2)
        ground_truth_mc_2 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.DEFAULT
                )
            ),
        )
        self.assertEqual(dec_mc_2, ground_truth_mc_2)

        # Test mutual exclusivity - should raise exception when both enable and disable are specified
        dec_3 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_upstream_kubescheduler_user_configuration": True,
                "disable_upstream_kubescheduler_user_configuration": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_3 = self.models.ManagedCluster(location="test_location")
        dec_3.context.attach_mc(mc_3)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec_3.update_upstream_kubescheduler_user_configuration(mc_3)

        # Test enabling with existing scheduler profile being updated
        dec_4 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "enable_upstream_kubescheduler_user_configuration": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_4 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.DEFAULT
                )
            ),
        )
        dec_4.context.attach_mc(mc_4)
        dec_mc_4 = dec_4.update_upstream_kubescheduler_user_configuration(mc_4)
        ground_truth_mc_4 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.MANAGED_BY_CRD
                )
            ),
        )
        self.assertEqual(dec_mc_4, ground_truth_mc_4)

        # Test disabling with existing scheduler profile being updated
        dec_5 = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "disable_upstream_kubescheduler_user_configuration": True,
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc_5 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.MANAGED_BY_CRD
                )
            ),
        )
        dec_5.context.attach_mc(mc_5)
        dec_mc_5 = dec_5.update_upstream_kubescheduler_user_configuration(mc_5)
        ground_truth_mc_5 = self.models.ManagedCluster(
            location="test_location",
            scheduler_profile=self.models.SchedulerProfile(
                upstream=self.models.SchedulerInstanceProfile(
                    scheduler_config_mode=self.models.SchedulerConfigMode.DEFAULT
                )
            ),
        )
        self.assertEqual(dec_mc_5, ground_truth_mc_5)


class AKSAzureMonitorLogsCreateTestCase(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def _create_dec(self, raw_param):
        params = {
            "name": "test_name",
            "resource_group_name": "test_rg_name",
            "location": "test_location",
        }
        params.update(raw_param)
        dec = AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            params,
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec.context.set_intermediate("subscription_id", "test_subscription_id")
        return dec

    def test_enable_azure_monitor_logs_sets_container_insights(self):
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec._setup_azure_monitor_logs(mc)

        container_insights = mc.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(
            container_insights.log_analytics_workspace_resource_id, "/test_workspace_resource_id"
        )
        self.assertTrue(dec.context.get_intermediate("monitoring_addon_enabled"))
        # No legacy addon profile is written for the Azure Monitor profile path
        self.assertIsNone(mc.addon_profiles)

    def test_enable_azure_monitor_logs_creates_default_workspace(self):
        dec = self._create_dec({"enable_azure_monitor_logs": True})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_default_log_analytics_workspace_for_monitoring",
            return_value="test_default_workspace_resource_id",
        ):
            dec._setup_azure_monitor_logs(mc)
        self.assertEqual(
            mc.azure_monitor_profile.container_insights.log_analytics_workspace_resource_id,
            "/test_default_workspace_resource_id",
        )

    def test_enable_azure_monitor_logs_rejected_on_service_principal_cluster(self):
        """On create the service principal profile is populated from --service-principal before the
        addon profiles are set up, so the rejection applies there too."""
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(
                client_id="00000000-0000-0000-0000-000000000001", secret="secret"
            ),
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_default_log_analytics_workspace_for_monitoring",
        ) as ensure_workspace_mock:
            with self.assertRaises(ArgumentUsageError) as ctx:
                dec._setup_azure_monitor_logs(mc)

        self.assertIn("service principal", str(ctx.exception))
        ensure_workspace_mock.assert_not_called()

    def test_enable_azure_monitor_logs_allowed_on_msi_cluster(self):
        """Managed identity clusters report clientId 'msi'."""
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(
                client_id="msi"
            ),
        )
        dec.context.attach_mc(mc)
        dec._setup_azure_monitor_logs(mc)
        self.assertTrue(mc.azure_monitor_profile.container_insights.enabled)

    def test_enable_azure_monitor_logs_allowed_without_service_principal_profile(self):
        """A managed identity cluster may have no service principal profile at all."""
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec._setup_azure_monitor_logs(mc)
        self.assertTrue(mc.azure_monitor_profile.container_insights.enabled)

    def test_enable_azure_monitor_logs_applies_settings(self):
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
                "syslog_port": 28330,
                "disable_prometheus_metrics_scraping": True,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec._setup_azure_monitor_logs(mc)

        container_insights = mc.azure_monitor_profile.container_insights
        self.assertEqual(container_insights.syslog_port, 28330)
        self.assertTrue(container_insights.disable_prometheus_metrics_scraping)

    def test_settings_without_enable_azure_monitor_logs_errors(self):
        dec = self._create_dec({"syslog_port": 28330})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.context.get_syslog_port()

    def test_syslog_port_out_of_range_errors(self):
        dec = self._create_dec({"enable_azure_monitor_logs": True, "syslog_port": 70000})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.context.get_syslog_port()

    def test_enable_azure_monitor_logs_with_explicit_legacy_auth_errors(self):
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "enable_msi_auth_for_monitoring": False,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec.context.get_enable_azure_monitor_logs()

    def test_enable_azure_monitor_logs_forces_msi_auth(self):
        dec = self._create_dec({"enable_azure_monitor_logs": True})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        self.assertTrue(dec.context.get_enable_msi_auth_for_monitoring())

    def test_set_up_addon_profiles_authors_no_omsagent_addon(self):
        # R1: --enable-azure-monitor-logs must configure the Azure Monitor profile only.
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec_mc = dec.set_up_addon_profiles(mc)

        self.assertTrue(dec_mc.azure_monitor_profile.container_insights.enabled)
        self.assertEqual(
            dec_mc.azure_monitor_profile.container_insights.log_analytics_workspace_resource_id,
            "/test_workspace_resource_id",
        )
        self.assertNotIn(CONST_MONITORING_ADDON_NAME, dec_mc.addon_profiles or {})
        self.assertTrue(dec.context.get_intermediate("monitoring_addon_enabled"))

    def test_postprocessing_provisions_dcr_and_dcra_from_amp_profile(self):
        # R1 parity: DCR/DCE/DCRA/AMPLS provisioning must be driven off the Azure Monitor profile
        # and must not require the omsagent addon to exist.
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as settings_file:
            settings_file.write('{"interval": "1m"}')
            settings_path = settings_file.name
        self.addCleanup(os.unlink, settings_path)

        ampls_resource_id = (
            "/subscriptions/1234-5678/resourceGroups/test_rg_name/providers/"
            "microsoft.insights/privatelinkscopes/test_ampls"
        )
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_syslog": True,
                "data_collection_settings": settings_path,
                "ampls_resource_id": ampls_resource_id,
                "enable_high_log_scale_mode": True,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec.set_up_addon_profiles(mc)

        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ) as ensure_mock:
            dec.postprocessing_after_mc_created(mc)

        ensure_mock.assert_called_once()
        kwargs = ensure_mock.call_args.kwargs
        self.assertTrue(kwargs["aad_route"])
        self.assertTrue(kwargs["create_dcr"])
        self.assertTrue(kwargs["create_dcra"])
        self.assertTrue(kwargs["enable_syslog"])
        self.assertEqual(kwargs["data_collection_settings"], settings_path)
        self.assertEqual(kwargs["ampls_resource_id"], ampls_resource_id)
        self.assertTrue(kwargs["enable_high_log_scale_mode"])
        # The addon shim is synthesized from the Azure Monitor profile, not the omsagent addon
        addon_shim = ensure_mock.call_args.args[1]
        self.assertTrue(addon_shim.enabled)
        self.assertEqual(
            addon_shim.config[CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID],
            "/test_workspace_resource_id",
        )
        self.assertEqual(addon_shim.config[CONST_MONITORING_USING_AAD_MSI_AUTH], "true")

    def test_container_network_logs_written_to_azure_monitor_profile(self):
        # R1: --enable-container-network-logs maps to containerInsights.containerNetworkLogs
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_acns": True,
                "network_dataplane": "cilium",
                "enable_container_network_logs": True,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec_mc = dec.set_up_addon_profiles(mc)

        self.assertEqual(
            dec_mc.azure_monitor_profile.container_insights.container_network_logs,
            CONST_CONTAINER_NETWORK_LOGS_ENABLED,
        )
        self.assertNotIn(CONST_MONITORING_ADDON_NAME, dec_mc.addon_profiles or {})

    def test_enable_prometheus_scraping_leaves_field_false(self):
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_prometheus_metrics_scraping": True,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec._setup_azure_monitor_logs(mc)
        self.assertFalse(
            mc.azure_monitor_profile.container_insights.disable_prometheus_metrics_scraping
        )


class AKSAzureMonitorLogsUpdateTestCase(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def _update_dec(self, raw_param):
        params = {
            "name": "test_name",
            "resource_group_name": "test_rg_name",
        }
        params.update(raw_param)
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            params,
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec.context.set_intermediate("subscription_id", "test_subscription_id")
        return dec

    def test_enable_azure_monitor_logs_on_fresh_cluster(self):
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ) as ensure_mock:
            dec_mc = dec.update_azure_monitor_logs(mc)

        container_insights = dec_mc.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(
            container_insights.log_analytics_workspace_resource_id, "/test_workspace_resource_id"
        )
        # A fresh enable must provision the DCR and the DCRA, otherwise the agent is deployed with
        # no data collection rule attached and nothing is ingested.
        ensure_mock.assert_called_once()
        self.assertTrue(ensure_mock.call_args.kwargs["create_dcr"])
        self.assertTrue(ensure_mock.call_args.kwargs["create_dcra"])
        # And not queued for postprocessing, which would repeat the same work after the PUT.
        self.assertFalse(
            dec.context.get_intermediate(
                "monitoring_addon_postprocessing_required", default_value=False
            )
        )

    def test_enable_azure_monitor_logs_starts_from_a_clean_profile(self):
        """A re-enable must not inherit what the previous onboarding left behind.

        The RP preserves any containerInsights field that is absent from the request, so an old
        syslog port, scraping choice or container network logs setting would otherwise come back
        silently on the next --enable-azure-monitor-logs.
        """
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=False,
                    log_analytics_workspace_resource_id="/stale_workspace",
                    syslog_port=2832,
                    disable_prometheus_metrics_scraping=True,
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                )
            ),
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)

        container_insights = dec_mc.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(
            container_insights.log_analytics_workspace_resource_id, "/test_workspace_resource_id"
        )
        self.assertEqual(
            container_insights.syslog_port, CONST_CONTAINER_INSIGHTS_DEFAULT_SYSLOG_PORT
        )
        self.assertFalse(container_insights.disable_prometheus_metrics_scraping)
        self.assertEqual(
            container_insights.container_network_logs, CONST_CONTAINER_NETWORK_LOGS_DISABLED
        )

    def test_enable_azure_monitor_logs_keeps_settings_asked_for_in_the_same_command(self):
        """Starting from the defaults must not discard values supplied alongside the enable."""
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
                "enable_syslog": True,
                "syslog_port": 2833,
                "disable_prometheus_metrics_scraping": True,
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=False, syslog_port=2832
                )
            ),
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)

        container_insights = dec_mc.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(container_insights.syslog_port, 2833)
        self.assertTrue(container_insights.disable_prometheus_metrics_scraping)

    def test_enable_azure_monitor_logs_provisions_dcr_before_cluster_put(self):
        """The DCR and the DCRA are provisioned while the profile is being built, not deferred to
        postprocessing_after_mc_created.

        Postprocessing runs after the cluster PUT, so the RP has already rolled out the ama-logs
        DaemonSet by the time the DCRA appears. The agent then starts with nothing to download,
        backs off for several minutes before retrying, ingests nothing for that whole window and
        restarts once the configuration finally lands. 'az aks enable-addons -a monitoring' creates
        the artifacts before its PUT, and this flag has to match that ordering.
        """
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ) as ensure_mock:
            dec.update_azure_monitor_logs(mc)

        ensure_mock.assert_called_once()
        self.assertTrue(ensure_mock.call_args.kwargs["aad_route"])
        self.assertFalse(ensure_mock.call_args.kwargs["remove_monitoring"])

    def test_enable_azure_monitor_logs_does_not_inherit_leftover_dcr_settings(self):
        """Re-enabling is a fresh onboarding, so the leftover DCR must not be carried over.

        Disabling monitoring removes the association but leaves the DCR itself behind. If this
        path preserved its settings, '--enable-azure-monitor-logs' would silently come back with
        the previous onboarding's syslog, high log scale mode and custom data collection settings,
        instead of the documented defaults the container insights profile is reset to.
        """
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ) as ensure_mock:
            dec.update_azure_monitor_logs(mc)

        ensure_mock.assert_called_once()
        self.assertFalse(
            ensure_mock.call_args.kwargs.get("preserve_existing_dcr_settings", False)
        )

    def test_enable_azure_monitor_logs_on_legacy_auth_cluster_errors(self):
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "false"},
                )
            },
        )
        dec.context.attach_mc(mc)
        with self.assertRaises(ArgumentUsageError):
            dec.update_azure_monitor_logs(mc)

    def test_enable_azure_monitor_logs_on_disabled_legacy_addon_is_allowed(self):
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(enabled=False)
            },
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)
        self.assertTrue(dec_mc.azure_monitor_profile.container_insights.enabled)

    def test_enable_azure_monitor_logs_rejected_when_already_enabled(self):
        """Re-onboarding an already onboarded cluster is rejected, matching
        'az aks enable-addons -a monitoring'."""
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "/new_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="/old_workspace_resource_id",
                ),
            ),
        )
        dec.context.attach_mc(mc)
        with self.assertRaises(ArgumentUsageError) as ctx:
            dec.update_azure_monitor_logs(mc)

        message = str(ctx.exception)
        self.assertIn("already enabled for this managed cluster", message)
        self.assertIn("--disable-azure-monitor-logs", message)
        # the original workspace is left untouched
        self.assertEqual(
            mc.azure_monitor_profile.container_insights.log_analytics_workspace_resource_id,
            "/old_workspace_resource_id",
        )

    def test_enable_azure_monitor_logs_rejected_before_provisioning_default_workspace(self):
        """The already-enabled rejection must happen before a default workspace is created."""
        dec = self._update_dec({"enable_azure_monitor_logs": True})
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="/old_workspace_resource_id",
                ),
            ),
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_default_log_analytics_workspace_for_monitoring",
        ) as ensure_workspace_mock:
            with self.assertRaises(ArgumentUsageError):
                dec.update_azure_monitor_logs(mc)

        ensure_workspace_mock.assert_not_called()

    def test_enable_azure_monitor_logs_allowed_when_container_insights_disabled(self):
        """A disabled profile is a fresh onboarding, not a re-onboarding."""
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "/new_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=False,
                    log_analytics_workspace_resource_id="/old_workspace_resource_id",
                ),
            ),
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ) as ensure_mock:
            dec_mc = dec.update_azure_monitor_logs(mc)

        container_insights = dec_mc.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(
            container_insights.log_analytics_workspace_resource_id, "/new_workspace_resource_id"
        )
        # The DCR destination is rewritten up front, before the cluster PUT.
        ensure_mock.assert_called_once()
        self.assertTrue(ensure_mock.call_args.kwargs["create_dcr"])

    def test_legacy_auth_rejection_wins_over_already_enabled_rejection(self):
        """A legacy-auth cluster is also 'already enabled', but the migration message is the
        actionable one, so it must be the error the user sees."""
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_USING_AAD_MSI_AUTH: "false"},
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                ),
            ),
        )
        dec.context.attach_mc(mc)
        with self.assertRaises(ArgumentUsageError) as ctx:
            dec.update_azure_monitor_logs(mc)

        self.assertIn("legacy", str(ctx.exception))

    def test_enable_azure_monitor_logs_rejected_on_service_principal_cluster(self):
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(
                client_id="00000000-0000-0000-0000-000000000001"
            ),
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_default_log_analytics_workspace_for_monitoring",
        ) as ensure_workspace_mock:
            with self.assertRaises(ArgumentUsageError) as ctx:
                dec.update_azure_monitor_logs(mc)

        self.assertIn("service principal", str(ctx.exception))
        # rejected before any workspace is provisioned on the user's behalf
        ensure_workspace_mock.assert_not_called()

    def test_enable_azure_monitor_logs_allowed_on_msi_cluster(self):
        dec = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "test_workspace_resource_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            service_principal_profile=self.models.ManagedClusterServicePrincipalProfile(
                client_id="msi"
            ),
        )
        dec.context.attach_mc(mc)
        with patch.object(
            dec.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)

        self.assertTrue(dec_mc.azure_monitor_profile.container_insights.enabled)

    def test_disable_azure_monitor_logs(self):
        dec = self._update_dec({"disable_azure_monitor_logs": True})
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="/test_workspace_resource_id",
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                    syslog_port=29000,
                    disable_prometheus_metrics_scraping=True,
                ),
            ),
        )
        dec.context.attach_mc(mc)
        self.client.get = Mock(return_value=mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ) as ensure_mock:
            dec_mc = dec.update_azure_monitor_logs(mc)

        ensure_mock.assert_called_once()
        self.assertEqual(ensure_mock.call_args.kwargs["remove_monitoring"], True)
        self.assertEqual(ensure_mock.call_args.kwargs["aad_route"], True)

        container_insights = dec_mc.azure_monitor_profile.container_insights
        self.assertFalse(container_insights.enabled)
        # Every behavioural field is reset, so a later re-enable starts from a clean profile.
        self.assertEqual(
            container_insights.container_network_logs, CONST_CONTAINER_NETWORK_LOGS_DISABLED
        )
        self.assertEqual(
            container_insights.syslog_port, CONST_CONTAINER_INSIGHTS_DEFAULT_SYSLOG_PORT
        )
        self.assertFalse(container_insights.disable_prometheus_metrics_scraping)
        # The workspace id is deliberately preserved: blanking it makes the RP mirror an empty
        # string into the omsagent addon config, and ARM then rejects every later write of the
        # cluster with LinkedInvalidPropertyId.
        self.assertEqual(
            container_insights.log_analytics_workspace_resource_id, "/test_workspace_resource_id"
        )

    def test_disable_azure_monitor_logs_emits_every_default_field(self):
        """Every reset field must be present in the payload: the RP only overwrites fields it
        receives, so a field left out would survive the disable."""
        dec = self._update_dec({"disable_azure_monitor_logs": True})
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="/test_workspace_resource_id",
                    syslog_port=29000,
                ),
            ),
        )
        dec.context.attach_mc(mc)
        self.client.get = Mock(return_value=mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)

        payload = dict(dec_mc.azure_monitor_profile.container_insights)
        for field in (
            "enabled",
            "syslogPort",
            "disablePrometheusMetricsScraping",
            "containerNetworkLogs",
        ):
            self.assertIn(field, payload)

    def test_disable_azure_monitor_logs_reset_survives_reenable(self):
        """After a disable, re-enabling starts from a clean profile."""
        dec_disable = self._update_dec({"disable_azure_monitor_logs": True})
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="/test_workspace_resource_id",
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                    syslog_port=29000,
                    disable_prometheus_metrics_scraping=True,
                ),
            ),
        )
        dec_disable.context.attach_mc(mc)
        self.client.get = Mock(return_value=mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ):
            dec_disable.update_azure_monitor_logs(mc)

        dec_enable = self._update_dec(
            {
                "enable_azure_monitor_logs": True,
                "workspace_resource_id": "/new_workspace_resource_id",
            }
        )
        dec_enable.context.attach_mc(mc)
        with patch.object(
            dec_enable.context.external_functions,
            "ensure_container_insights_for_monitoring",
            return_value=None,
        ):
            dec_enable.update_azure_monitor_logs(mc)

        container_insights = mc.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(
            container_insights.log_analytics_workspace_resource_id, "/new_workspace_resource_id"
        )
        self.assertEqual(
            container_insights.container_network_logs, CONST_CONTAINER_NETWORK_LOGS_DISABLED
        )
        self.assertEqual(
            container_insights.syslog_port, CONST_CONTAINER_INSIGHTS_DEFAULT_SYSLOG_PORT
        )
        self.assertFalse(container_insights.disable_prometheus_metrics_scraping)

    def _mc_with_otlp_logs_traces(self, enabled=True):
        return self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="/test_workspace_resource_id",
                ),
                app_monitoring=self.models.ManagedClusterAzureMonitorProfileAppMonitoring(
                    open_telemetry_logs_and_traces=self.models.
                    ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryLogsAndTraces(
                        enabled=enabled, http_port=8080, grpc_port=8081
                    )
                ),
            ),
        )

    def test_disable_azure_monitor_logs_prompts_when_otlp_logs_and_traces_enabled(self):
        dec = self._update_dec({"disable_azure_monitor_logs": True, "yes": False})
        mc = self._mc_with_otlp_logs_traces()
        dec.context.attach_mc(mc)
        self.client.get = Mock(return_value=mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=True
        ) as prompt_mock, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)

        prompt_mock.assert_called_once()
        self.assertIn("OpenTelemetry logs and traces", prompt_mock.call_args[0][0])
        self.assertFalse(dec_mc.azure_monitor_profile.container_insights.enabled)
        otlp_logs = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        self.assertFalse(otlp_logs.enabled)
        self.assertIsNone(otlp_logs.http_port)
        self.assertIsNone(otlp_logs.grpc_port)

    def test_disable_azure_monitor_logs_aborts_when_confirmation_declined(self):
        dec = self._update_dec({"disable_azure_monitor_logs": True, "yes": False})
        mc = self._mc_with_otlp_logs_traces()
        dec.context.attach_mc(mc)
        self.client.get = Mock(return_value=mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=False
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ) as ensure_mock:
            with self.assertRaises(DecoratorEarlyExitException):
                dec.update_azure_monitor_logs(mc)

        # nothing was torn down and the profile is untouched
        ensure_mock.assert_not_called()
        self.assertTrue(mc.azure_monitor_profile.container_insights.enabled)
        self.assertTrue(
            mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces.enabled
        )

    def test_disable_azure_monitor_logs_skips_prompt_with_yes(self):
        dec = self._update_dec({"disable_azure_monitor_logs": True, "yes": True})
        mc = self._mc_with_otlp_logs_traces()
        dec.context.attach_mc(mc)
        self.client.get = Mock(return_value=mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=True
        ) as prompt_mock, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)

        prompt_mock.assert_not_called()
        self.assertFalse(dec_mc.azure_monitor_profile.container_insights.enabled)

    def test_disable_azure_monitor_logs_no_prompt_when_otlp_logs_disabled(self):
        dec = self._update_dec({"disable_azure_monitor_logs": True, "yes": False})
        mc = self._mc_with_otlp_logs_traces(enabled=False)
        dec.context.attach_mc(mc)
        self.client.get = Mock(return_value=mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=True
        ) as prompt_mock, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ):
            dec_mc = dec.update_azure_monitor_logs(mc)

        prompt_mock.assert_not_called()
        self.assertFalse(dec_mc.azure_monitor_profile.container_insights.enabled)

    def test_disable_azure_monitor_logs_noop_when_not_enabled(self):
        dec = self._update_dec({"disable_azure_monitor_logs": True})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring",
        ) as ensure_mock:
            dec_mc = dec.update_azure_monitor_logs(mc)
        ensure_mock.assert_not_called()
        self.assertIsNone(dec_mc.azure_monitor_profile)

    def test_enable_and_disable_azure_monitor_logs_errors(self):
        dec = self._update_dec(
            {"enable_azure_monitor_logs": True, "disable_azure_monitor_logs": True}
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec.context.get_enable_azure_monitor_logs()

    def test_enable_azure_monitor_logs_with_explicit_msi_auth_flag_errors(self):
        dec = self._update_dec(
            {"enable_azure_monitor_logs": True, "enable_msi_auth_for_monitoring": True}
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec.context.get_enable_azure_monitor_logs()

    def test_update_settings_on_already_enabled_cluster(self):
        dec = self._update_dec({"syslog_port": 28331})
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                ),
            ),
        )
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_logs_settings(mc)
        self.assertEqual(dec_mc.azure_monitor_profile.container_insights.syslog_port, 28331)

    def test_update_settings_on_legacy_addon_cluster(self):
        dec = self._update_dec({"disable_prometheus_metrics_scraping": True})
        mc = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(enabled=True)
            },
        )
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_logs_settings(mc)
        self.assertTrue(
            dec_mc.azure_monitor_profile.container_insights.disable_prometheus_metrics_scraping
        )

    def test_update_settings_without_monitoring_errors(self):
        dec = self._update_dec({"syslog_port": 28331})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.update_azure_monitor_logs_settings(mc)

    def test_update_settings_noop_when_no_flags(self):
        dec = self._update_dec({})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_logs_settings(mc)
        self.assertIsNone(dec_mc.azure_monitor_profile)

    def _mc_with_container_insights(self):
        return self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                ),
            ),
        )

    def _postprocessing_required(self, dec):
        return dec.context.get_intermediate(
            "monitoring_addon_postprocessing_required", default_value=False
        )

    def test_enable_syslog_requests_dcr_reprovisioning(self):
        # The syslog data source and the Microsoft-Syslog stream live in the DCR, so writing the
        # cluster alone would leave syslog uncollected.
        dec = self._update_dec({"enable_syslog": True, "syslog_port": 2833})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_logs_settings(mc)

        self.assertEqual(dec_mc.azure_monitor_profile.container_insights.syslog_port, 2833)
        self.assertTrue(self._postprocessing_required(dec))

    def test_disable_syslog_requests_dcr_reprovisioning(self):
        # Turning syslog off also changes the DCR shape, so it has to be re-provisioned to drop
        # the syslog data source.
        dec = self._update_dec({"enable_syslog": False, "syslog_port": 2833})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertTrue(self._postprocessing_required(dec))

    def test_syslog_port_alone_does_not_request_dcr_reprovisioning(self):
        # The port never reaches the DCR, so there is nothing to re-provision for it.
        dec = self._update_dec({"syslog_port": 2833})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertFalse(self._postprocessing_required(dec))

    def test_prometheus_scraping_alone_does_not_request_dcr_reprovisioning(self):
        dec = self._update_dec({"disable_prometheus_metrics_scraping": True})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertFalse(self._postprocessing_required(dec))

    def test_enable_syslog_with_enable_azure_monitor_logs_skips_dcr_reprovisioning(self):
        # The onboarding path already provisions the DCR inline before the cluster PUT, so asking
        # for postprocessing as well would repeat the same work afterwards.
        dec = self._update_dec(
            {"enable_azure_monitor_logs": True, "enable_syslog": True, "syslog_port": 2833}
        )
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertFalse(self._postprocessing_required(dec))

    def test_enable_syslog_with_disable_azure_monitor_logs_skips_dcr_reprovisioning(self):
        # Offboarding tears the DCR down, so it must not be recreated by the syslog flag.
        dec = self._update_dec({"disable_azure_monitor_logs": True, "enable_syslog": True})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertFalse(self._postprocessing_required(dec))

    def _settings_file(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as settings_file:
            settings_file.write('{"interval": "1m"}')
            settings_path = settings_file.name
        self.addCleanup(os.unlink, settings_path)
        return settings_path

    def test_data_collection_settings_requests_dcr_reprovisioning(self):
        # dataCollectionSettings only exists inside the DCR, so an update that does not
        # re-provision the rule would leave the previous collection settings in place.
        dec = self._update_dec({"data_collection_settings": self._settings_file()})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertTrue(self._postprocessing_required(dec))

    def test_ampls_resource_id_requests_dcr_reprovisioning(self):
        # The private link scope association is made while provisioning the DCR, so changing it
        # requires the rule to be provisioned again.
        dec = self._update_dec(
            {
                "ampls_resource_id": (
                    "/subscriptions/1234-5678/resourceGroups/test_rg_name/providers/"
                    "microsoft.insights/privatelinkscopes/test_ampls"
                )
            }
        )
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertTrue(self._postprocessing_required(dec))

    def test_data_collection_settings_with_disable_azure_monitor_logs_skips_dcr_reprovisioning(self):
        dec = self._update_dec(
            {
                "disable_azure_monitor_logs": True,
                "data_collection_settings": self._settings_file(),
            }
        )
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)
        dec.update_azure_monitor_logs_settings(mc)

        self.assertFalse(self._postprocessing_required(dec))

    def test_unreadable_data_collection_settings_fails_before_cluster_put(self):
        # Validating here keeps a bad path from being discovered only after the cluster has
        # already been updated.
        dec = self._update_dec({"data_collection_settings": "/tmp/does_not_exist_dcs.json"})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)

        with self.assertRaises(InvalidArgumentValueError):
            dec.update_azure_monitor_logs_settings(mc)

    def _settings_file_of_serialized_size(self, target_chars):
        # Build a settings file whose JSON payload is comfortably larger than the limit.
        payload = {"namespaces": ["ns-{:05d}-padding-padding".format(i) for i in range(target_chars // 25)]}
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as settings_file:
            json.dump(payload, settings_file)
            settings_path = settings_file.name
        self.addCleanup(os.unlink, settings_path)
        return settings_path

    def test_oversized_data_collection_settings_is_rejected(self):
        # The settings are embedded in the data collection rule request, which the service
        # rejects with an opaque "Request Header Fields Too Large" once they grow too big.
        # Fail here, with the actual size, instead of letting that happen after the cluster PUT.
        settings_path = self._settings_file_of_serialized_size(
            CONST_DATA_COLLECTION_SETTINGS_MAX_CHARS * 2
        )
        dec = self._update_dec({"data_collection_settings": settings_path})
        mc = self._mc_with_container_insights()
        dec.context.attach_mc(mc)

        with self.assertRaises(InvalidArgumentValueError) as cm:
            dec.update_azure_monitor_logs_settings(mc)
        self.assertIn(str(CONST_DATA_COLLECTION_SETTINGS_MAX_CHARS), str(cm.exception))

    def test_data_collection_settings_limit_measures_contents_not_path(self):
        # Measuring the path length instead of the parsed settings would never reach the limit,
        # so an oversized file would sail through while a small one could be dropped.
        settings_path = self._settings_file()
        self.assertLess(len(settings_path), CONST_DATA_COLLECTION_SETTINGS_MAX_CHARS)
        dec = self._update_dec({"data_collection_settings": settings_path})

        self.assertEqual(dec.context.get_data_collection_settings(), settings_path)



    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def _create_dec(self, raw_param):
        params = {
            "name": "test_name",
            "resource_group_name": "test_rg_name",
            "location": "test_location",
        }
        params.update(raw_param)
        return AKSManagedClusterCreateDecorator(
            self.cmd,
            self.client,
            params,
            ResourceType.MGMT_CONTAINERSERVICE,
        )

    def test_enable_opentelemetry_metrics_with_ports(self):
        dec = self._create_dec(
            {
                "enable_managed_identity": True,
                "enable_azure_monitor_metrics": True,
                "enable_opentelemetry_metrics": True,
                "opentelemetry_metrics_port_http": 4318,
                "opentelemetry_metrics_port_grpc": 4317,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec._setup_opentelemetry_metrics(mc)

        otlp = mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.http_port, 4318)
        self.assertEqual(otlp.grpc_port, 4317)

    def test_enable_opentelemetry_logs_traces_with_ports(self):
        dec = self._create_dec(
            {
                "enable_azure_monitor_logs": True,
                "enable_opentelemetry_logs_traces": True,
                "opentelemetry_logs_traces_port_http": 4320,
                "opentelemetry_logs_traces_port_grpc": 4319,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        dec._setup_opentelemetry_logs_traces(mc)

        otlp = mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.http_port, 4320)
        self.assertEqual(otlp.grpc_port, 4319)

    def test_opentelemetry_metrics_without_azure_monitor_metrics_errors(self):
        dec = self._create_dec({"enable_opentelemetry_metrics": True})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(ArgumentUsageError):
            dec.context.get_enable_opentelemetry_metrics()

    def test_opentelemetry_logs_traces_without_azure_monitor_logs_errors(self):
        dec = self._create_dec({"enable_opentelemetry_logs_traces": True})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(ArgumentUsageError):
            dec.context.get_enable_opentelemetry_logs_traces()

    def test_opentelemetry_logs_traces_with_monitoring_addon_allowed(self):
        dec = self._create_dec(
            {"enable_addons": "monitoring", "enable_opentelemetry_logs_traces": True}
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        self.assertTrue(dec.context.get_enable_opentelemetry_logs_traces())

    def test_opentelemetry_metrics_port_out_of_range_errors(self):
        dec = self._create_dec(
            {
                "enable_managed_identity": True,
                "enable_azure_monitor_metrics": True,
                "enable_opentelemetry_metrics": True,
                "opentelemetry_metrics_port_http": 70000,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.context.get_opentelemetry_metrics_port_http()

    def test_opentelemetry_metrics_port_without_enable_errors(self):
        dec = self._create_dec({"opentelemetry_metrics_port_http": 4318})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.context.get_opentelemetry_metrics_port_http()

    def test_enable_and_disable_opentelemetry_metrics_errors(self):
        dec = self._create_dec(
            {
                "enable_managed_identity": True,
                "enable_azure_monitor_metrics": True,
                "enable_opentelemetry_metrics": True,
                "disable_opentelemetry_metrics": True,
            }
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(MutuallyExclusiveArgumentError):
            dec.context.get_enable_opentelemetry_metrics()

    def test_set_up_azure_monitor_profile_wires_opentelemetry(self):
        dec = self._create_dec(
            {
                "enable_managed_identity": True,
                "enable_azure_monitor_metrics": True,
                "enable_opentelemetry_metrics": True,
                "opentelemetry_metrics_port_grpc": 4317,
                "enable_azure_monitor_logs": True,
                "enable_opentelemetry_logs_traces": True,
                "opentelemetry_logs_traces_port_grpc": 4319,
                "azure_monitor_workspace_resource_id": "test_workspace_id",
            }
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
        )
        dec.context.attach_mc(mc)
        dec_mc = dec.set_up_azure_monitor_profile(mc)

        app_monitoring = dec_mc.azure_monitor_profile.app_monitoring
        self.assertTrue(app_monitoring.open_telemetry_metrics.enabled)
        self.assertEqual(app_monitoring.open_telemetry_metrics.grpc_port, 4317)
        self.assertTrue(app_monitoring.open_telemetry_logs_and_traces.enabled)
        self.assertEqual(app_monitoring.open_telemetry_logs_and_traces.grpc_port, 4319)


class ContainerNetworkLogsEnabledOnMcTestCase(unittest.TestCase):
    """The Azure Monitor profile is the source of truth for container network logs."""

    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.addon_consts = {
            "CONST_MONITORING_ADDON_NAME": CONST_MONITORING_ADDON_NAME,
            "CONST_MONITORING_ENABLE_RETINA_NETWORK_FLAGS": CONST_MONITORING_ENABLE_RETINA_NETWORK_FLAGS,
        }

    def _mc(self, amp_value, legacy_value):
        mc = self.models.ManagedCluster(location="test_location")
        if amp_value is not None:
            mc.azure_monitor_profile = self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    container_network_logs=amp_value,
                )
            )
        if legacy_value is not None:
            mc.addon_profiles = {
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={CONST_MONITORING_ENABLE_RETINA_NETWORK_FLAGS: legacy_value},
                )
            }
        return mc

    def test_disabled_profile_wins_over_stale_legacy_config(self):
        # The legacy addon config key mirrors the profile server side, so it still reports the
        # previous value while an update is in flight. Reading it here would reject a command
        # that disables container network logs and high log scale mode together.
        mc = self._mc(CONST_CONTAINER_NETWORK_LOGS_DISABLED, "true")

        self.assertFalse(_is_container_network_logs_enabled_on_mc(mc, self.addon_consts))

    def test_enabled_profile_wins_over_stale_legacy_config(self):
        mc = self._mc(CONST_CONTAINER_NETWORK_LOGS_ENABLED, "false")

        self.assertTrue(_is_container_network_logs_enabled_on_mc(mc, self.addon_consts))

    def test_legacy_config_is_used_when_the_profile_says_nothing(self):
        # Clusters onboarded through the omsagent addon have no value on the profile.
        self.assertTrue(_is_container_network_logs_enabled_on_mc(self._mc(None, "true"), self.addon_consts))
        self.assertFalse(_is_container_network_logs_enabled_on_mc(self._mc(None, "false"), self.addon_consts))

    def test_disabled_when_neither_source_reports_anything(self):
        self.assertFalse(
            _is_container_network_logs_enabled_on_mc(self.models.ManagedCluster(location="l"), self.addon_consts)
        )


class AKSMonitoringDisableConfirmationTestCase(unittest.TestCase):
    """Both monitoring disables must be confirmed before either deletes collection resources."""

    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)

    def _dec_and_mc(self, raw_param, otlp_metrics=False, otlp_logs_traces=False):
        params = {"name": "test_name", "resource_group_name": "test_rg_name"}
        params.update(raw_param)

        class _Client:
            def get(self, rg, name):
                return self.cluster

        client = _Client()
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd, client, params, ResourceType.MGMT_CONTAINERSERVICE
        )
        app_monitoring = self.models.ManagedClusterAzureMonitorProfileAppMonitoring()
        if otlp_metrics:
            app_monitoring.open_telemetry_metrics = (
                self.models.ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryMetrics(
                    enabled=True, http_port=4318, grpc_port=4317
                )
            )
        if otlp_logs_traces:
            app_monitoring.open_telemetry_logs_and_traces = (
                self.models.ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryLogsAndTraces(
                    enabled=True, http_port=4320, grpc_port=4319
                )
            )
        mc = self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={
                        CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "test_workspace",
                        CONST_MONITORING_USING_AAD_MSI_AUTH: "true",
                    },
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(enabled=True),
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True, log_analytics_workspace_resource_id="test_workspace"
                ),
                app_monitoring=app_monitoring,
            ),
        )
        dec.context.attach_mc(mc)
        dec.context.set_intermediate("subscription_id", "test_sub_id")
        client.cluster = mc
        return dec, mc

    def _run(self, dec, mc, answers):
        """Drive the disable path, recording prompts and cleanups in the order they happen."""
        order = []
        remaining = list(answers)

        def ask(msg, default=None):
            order.append("prompt_logs" if "logs and traces" in msg else "prompt_metrics")
            return remaining.pop(0)

        prefix = "azure.cli.command_modules.acs.managed_cluster_decorator."
        with patch(
            prefix + "ensure_azure_monitor_profile_prerequisites",
            side_effect=lambda *a, **k: order.append("cleanup_metrics"),
        ), patch(
            prefix + "ensure_container_insights_for_monitoring",
            side_effect=lambda *a, **k: order.append("cleanup_logs"),
        ), patch(
            prefix + "prompt_y_n", side_effect=ask
        ):
            try:
                dec.confirm_monitoring_disables(mc)
                mc = dec.update_azure_monitor_profile(mc)
                mc = dec.update_azure_monitor_logs(mc)
                order.append("cluster_put")
            except DecoratorEarlyExitException:
                order.append("early_exit")
        return order

    def test_declining_logs_does_not_delete_metrics_resources(self):
        # The reported bug: metrics cleanup used to run before the logs question was asked, so
        # declining it left the cluster with metrics enabled but no collection resources.
        dec, mc = self._dec_and_mc(
            {"disable_azure_monitor_metrics": True, "disable_azure_monitor_logs": True},
            otlp_metrics=True,
            otlp_logs_traces=True,
        )
        order = self._run(dec, mc, [True, False])

        self.assertEqual(order, ["prompt_metrics", "prompt_logs", "early_exit"])
        self.assertNotIn("cleanup_metrics", order)
        self.assertNotIn("cleanup_logs", order)

    def test_declining_logs_without_opentelemetry_metrics_still_deletes_nothing(self):
        # Only the logs prompt is raised here, which is the exact combination reported: managed
        # metrics plus OpenTelemetry logs and traces, with no OpenTelemetry metrics.
        dec, mc = self._dec_and_mc(
            {"disable_azure_monitor_metrics": True, "disable_azure_monitor_logs": True},
            otlp_logs_traces=True,
        )
        order = self._run(dec, mc, [False])

        self.assertEqual(order, ["prompt_logs", "early_exit"])
        self.assertTrue(mc.azure_monitor_profile.metrics.enabled)

    def test_accepting_both_confirms_before_any_cleanup(self):
        dec, mc = self._dec_and_mc(
            {"disable_azure_monitor_metrics": True, "disable_azure_monitor_logs": True},
            otlp_metrics=True,
            otlp_logs_traces=True,
        )
        order = self._run(dec, mc, [True, True])

        self.assertEqual(
            order,
            [
                "prompt_metrics",
                "prompt_logs",
                "cleanup_metrics",
                "cleanup_logs",
                "cluster_put",
            ],
        )

    def test_each_confirmation_is_asked_only_once(self):
        # The handlers still prompt when driven directly, so the up front pass must stop them
        # asking the same question a second time.
        dec, mc = self._dec_and_mc(
            {"disable_azure_monitor_metrics": True, "disable_azure_monitor_logs": True},
            otlp_metrics=True,
            otlp_logs_traces=True,
        )
        order = self._run(dec, mc, [True, True])

        self.assertEqual(order.count("prompt_metrics"), 1)
        self.assertEqual(order.count("prompt_logs"), 1)

    def test_declining_metrics_stops_before_logs_cleanup(self):
        dec, mc = self._dec_and_mc(
            {"disable_azure_monitor_metrics": True, "disable_azure_monitor_logs": True},
            otlp_metrics=True,
            otlp_logs_traces=True,
        )
        order = self._run(dec, mc, [False])

        self.assertEqual(order, ["prompt_metrics", "early_exit"])

    def test_yes_skips_both_confirmations(self):
        dec, mc = self._dec_and_mc(
            {
                "disable_azure_monitor_metrics": True,
                "disable_azure_monitor_logs": True,
                "yes": True,
            },
            otlp_metrics=True,
            otlp_logs_traces=True,
        )
        order = self._run(dec, mc, [])

        self.assertEqual(order, ["cleanup_metrics", "cleanup_logs", "cluster_put"])

    def test_no_confirmation_without_opentelemetry(self):
        dec, mc = self._dec_and_mc(
            {"disable_azure_monitor_metrics": True, "disable_azure_monitor_logs": True}
        )
        order = self._run(dec, mc, [])

        self.assertEqual(order, ["cleanup_metrics", "cleanup_logs", "cluster_put"])

    def test_no_confirmation_when_nothing_is_being_disabled(self):
        dec, mc = self._dec_and_mc({}, otlp_metrics=True, otlp_logs_traces=True)
        order = self._run(dec, mc, [])

        self.assertNotIn("prompt_metrics", order)
        self.assertNotIn("prompt_logs", order)

    def test_update_pipeline_collects_confirmations_before_monitoring_is_touched(self):
        # The fix is an ordering guarantee inside the real update pipeline. Every other test in
        # this class drives confirm_monitoring_disables by hand, so none of them notices if
        # update_mc_profile_default stops calling it, or starts calling it after the monitoring
        # handlers have already deleted collection resources.
        import inspect

        from azure.cli.command_modules.acs.custom import aks_update

        raw_param_dict = {
            name: param.default
            for name, param in inspect.signature(aks_update).parameters.items()
            if param.default is not param.empty
        }
        raw_param_dict.update({"resource_group_name": "test_rg_name", "name": "test_name"})

        existing_mc = self.models.ManagedCluster(
            location="test_location",
            agent_pool_profiles=[self.models.ManagedClusterAgentPoolProfile(name="nodepool1")],
            network_profile=self.models.ContainerServiceNetworkProfile(load_balancer_sku="standard"),
            identity=self.models.ManagedClusterIdentity(type="SystemAssigned"),
            identity_profile={
                "kubeletidentity": self.models.UserAssignedIdentity(
                    resource_id="test_resource_id",
                    client_id="test_client_id",
                    object_id="test_object_id",
                )
            },
        )

        class _Client:
            def get(self, rg, name):  # pylint: disable=unused-argument
                return existing_mc

        dec = AKSManagedClusterUpdateDecorator(
            self.cmd, _Client(), raw_param_dict, ResourceType.MGMT_CONTAINERSERVICE
        )

        order = []
        real_confirm = AKSManagedClusterUpdateDecorator.confirm_monitoring_disables
        real_update = AKSManagedClusterUpdateDecorator.update_azure_monitor_profile

        def recording_confirm(self_, mc):
            order.append("confirm_monitoring_disables")
            return real_confirm(self_, mc)

        def recording_update(self_, mc):
            order.append("update_azure_monitor_profile")
            return real_update(self_, mc)

        prefix = "azure.cli.command_modules.acs.managed_cluster_decorator."
        with patch(
            prefix + "get_rg_location", return_value="test_location"
        ), patch(
            prefix + "Profile",
            return_value=Mock(get_subscription_id=Mock(return_value="1234-5678-9012")),
        ), patch.object(
            AKSManagedClusterUpdateDecorator, "check_raw_parameters", return_value=True
        ), patch.object(
            AKSManagedClusterUpdateDecorator, "confirm_monitoring_disables", recording_confirm
        ), patch.object(
            AKSManagedClusterUpdateDecorator, "update_azure_monitor_profile", recording_update
        ):
            dec.update_mc_profile_default()

        self.assertIn(
            "confirm_monitoring_disables",
            order,
            "update_mc_profile_default no longer collects the monitoring disable confirmations, "
            "so a declined prompt can leave a signal enabled without its collection resources.",
        )
        self.assertLess(
            order.index("confirm_monitoring_disables"),
            order.index("update_azure_monitor_profile"),
            "the monitoring disable confirmations must be collected before "
            "update_azure_monitor_profile runs any cleanup.",
        )


class AKSOpenTelemetryUpdateTestCase(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def _update_dec(self, raw_param):
        params = {
            "name": "test_name",
            "resource_group_name": "test_rg_name",
        }
        params.update(raw_param)
        return AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            params,
            ResourceType.MGMT_CONTAINERSERVICE,
        )

    def _mc_with_monitoring(self):
        return self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                metrics=self.models.ManagedClusterAzureMonitorProfileMetrics(enabled=True),
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                ),
            ),
        )

    def test_enable_opentelemetry_metrics_on_enabled_cluster(self):
        dec = self._update_dec(
            {"enable_opentelemetry_metrics": True, "opentelemetry_metrics_port_grpc": 4317}
        )
        mc = self._mc_with_monitoring()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.grpc_port, 4317)

    def test_enable_opentelemetry_logs_traces_on_enabled_cluster(self):
        dec = self._update_dec(
            {"enable_opentelemetry_logs_traces": True, "opentelemetry_logs_traces_port_http": 4320}
        )
        mc = self._mc_with_monitoring()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.http_port, 4320)

    def test_disable_opentelemetry_metrics_clears_ports(self):
        dec = self._update_dec({"disable_opentelemetry_metrics": True})
        mc = self._mc_with_monitoring()
        mc.azure_monitor_profile.app_monitoring = (
            self.models.ManagedClusterAzureMonitorProfileAppMonitoring(
                open_telemetry_metrics=(
                    self.models.ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryMetrics(
                        enabled=True, http_port=4318, grpc_port=4317
                    )
                ),
            )
        )
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics
        self.assertFalse(otlp.enabled)
        self.assertIsNone(otlp.http_port)
        self.assertIsNone(otlp.grpc_port)

    def test_disable_opentelemetry_logs_traces_clears_ports(self):
        dec = self._update_dec({"disable_opentelemetry_logs_traces": True})
        mc = self._mc_with_monitoring()
        otel_logs_cls = (
            self.models.ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryLogsAndTraces
        )
        mc.azure_monitor_profile.app_monitoring = (
            self.models.ManagedClusterAzureMonitorProfileAppMonitoring(
                open_telemetry_logs_and_traces=otel_logs_cls(
                    enabled=True, http_port=4320, grpc_port=4319
                ),
            )
        )
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        self.assertFalse(otlp.enabled)
        self.assertIsNone(otlp.http_port)
        self.assertIsNone(otlp.grpc_port)

    def test_enable_opentelemetry_metrics_without_metrics_enabled_errors(self):
        dec = self._update_dec({"enable_opentelemetry_metrics": True})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(ArgumentUsageError):
            dec.context.get_enable_opentelemetry_metrics()

    def test_enable_opentelemetry_logs_traces_without_logs_enabled_errors(self):
        dec = self._update_dec({"enable_opentelemetry_logs_traces": True})
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        with self.assertRaises(ArgumentUsageError):
            dec.context.get_enable_opentelemetry_logs_traces()

    def test_enable_opentelemetry_logs_traces_with_enable_azure_monitor_logs(self):
        dec = self._update_dec(
            {"enable_azure_monitor_logs": True, "enable_opentelemetry_logs_traces": True}
        )
        mc = self.models.ManagedCluster(location="test_location")
        dec.context.attach_mc(mc)
        self.assertTrue(dec.context.get_enable_opentelemetry_logs_traces())

    def test_opentelemetry_port_out_of_range_errors(self):
        dec = self._update_dec(
            {
                "enable_opentelemetry_metrics": True,
                "opentelemetry_metrics_port_grpc": 70000,
            }
        )
        mc = self._mc_with_monitoring()
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.update_azure_monitor_profile(mc)


    def _mc_with_otlp_metrics(self):
        mc = self._mc_with_monitoring()
        mc.azure_monitor_profile.app_monitoring = (
            self.models.ManagedClusterAzureMonitorProfileAppMonitoring(
                open_telemetry_metrics=(
                    self.models.ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryMetrics(
                        enabled=True, http_port=4318, grpc_port=4317
                    )
                ),
            )
        )
        return mc

    def test_disable_azure_monitor_metrics_also_disables_opentelemetry_metrics(self):
        # OpenTelemetry metrics are ingested through the managed Prometheus pipeline that Azure
        # Monitor metrics provisions, so disabling the parent has to take them down too.
        dec = self._update_dec({"disable_azure_monitor_metrics": True, "yes": True})
        mc = self._mc_with_otlp_metrics()
        dec.context.attach_mc(mc)
        dec.context.set_intermediate("subscription_id", "test_sub_id")
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_azure_monitor_profile_prerequisites"
        ):
            dec_mc = dec.update_azure_monitor_profile(mc)

        self.assertFalse(dec_mc.azure_monitor_profile.metrics.enabled)
        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics
        self.assertFalse(otlp.enabled)
        self.assertIsNone(otlp.http_port)
        self.assertIsNone(otlp.grpc_port)

    def test_disable_azure_monitor_metrics_prompts_when_opentelemetry_metrics_enabled(self):
        dec = self._update_dec({"disable_azure_monitor_metrics": True, "yes": False})
        mc = self._mc_with_otlp_metrics()
        dec.context.attach_mc(mc)
        dec.context.set_intermediate("subscription_id", "test_sub_id")
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=True
        ) as prompt_mock, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_azure_monitor_profile_prerequisites"
        ):
            dec_mc = dec.update_azure_monitor_profile(mc)

        prompt_mock.assert_called_once()
        self.assertIn("OpenTelemetry metrics", prompt_mock.call_args[0][0])
        self.assertFalse(dec_mc.azure_monitor_profile.metrics.enabled)
        self.assertFalse(dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics.enabled)

    def test_disable_azure_monitor_metrics_aborts_when_confirmation_declined(self):
        dec = self._update_dec({"disable_azure_monitor_metrics": True, "yes": False})
        mc = self._mc_with_otlp_metrics()
        dec.context.attach_mc(mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=False
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_azure_monitor_profile_prerequisites"
        ), self.assertRaises(DecoratorEarlyExitException):
            dec.update_azure_monitor_profile(mc)

        # Nothing is mutated when the user declines.
        self.assertTrue(mc.azure_monitor_profile.metrics.enabled)
        self.assertTrue(mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics.enabled)

    def test_disable_azure_monitor_metrics_no_prompt_when_opentelemetry_metrics_disabled(self):
        dec = self._update_dec({"disable_azure_monitor_metrics": True, "yes": False})
        mc = self._mc_with_monitoring()
        dec.context.attach_mc(mc)
        dec.context.set_intermediate("subscription_id", "test_sub_id")
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=True
        ) as prompt_mock, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_azure_monitor_profile_prerequisites"
        ):
            dec_mc = dec.update_azure_monitor_profile(mc)

        prompt_mock.assert_not_called()
        self.assertFalse(dec_mc.azure_monitor_profile.metrics.enabled)

    def test_disable_azure_monitor_metrics_noop_when_metrics_already_disabled(self):
        # Nothing to turn off, so the OpenTelemetry metrics settings are left alone and no
        # confirmation is asked for.
        dec = self._update_dec({"disable_azure_monitor_metrics": True, "yes": False})
        mc = self._mc_with_otlp_metrics()
        mc.azure_monitor_profile.metrics.enabled = False
        dec.context.attach_mc(mc)
        dec.context.set_intermediate("subscription_id", "test_sub_id")
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.prompt_y_n", return_value=True
        ) as prompt_mock, patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_azure_monitor_profile_prerequisites"
        ) as prereq_mock:
            dec_mc = dec.update_azure_monitor_profile(mc)

        prompt_mock.assert_not_called()
        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.http_port, 4318)
        # Leftover DCR/DCRA cleanup is still driven by the flag, not by cluster state.
        prereq_mock.assert_called_once()

    def _mc_with_otlp_logs_traces(self):
        mc = self._mc_with_monitoring()
        otel_logs_cls = (
            self.models.ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryLogsAndTraces
        )
        mc.azure_monitor_profile.app_monitoring = (
            self.models.ManagedClusterAzureMonitorProfileAppMonitoring(
                open_telemetry_logs_and_traces=otel_logs_cls(
                    enabled=True, http_port=4320, grpc_port=4319
                ),
            )
        )
        return mc

    def test_opentelemetry_logs_traces_port_only_update_applies(self):
        # A port may be changed on an already onboarded cluster without re-specifying
        # --enable-opentelemetry-logs-traces.
        dec = self._update_dec({"opentelemetry_logs_traces_port_http": 2331})
        mc = self._mc_with_otlp_logs_traces()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        self.assertEqual(otlp.http_port, 2331)
        # The receiver stays enabled and the port that was not supplied is preserved.
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.grpc_port, 4319)

    def test_opentelemetry_metrics_port_only_update_applies(self):
        dec = self._update_dec({"opentelemetry_metrics_port_grpc": 2332})
        mc = self._mc_with_otlp_metrics()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics
        self.assertEqual(otlp.grpc_port, 2332)
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.http_port, 4318)

    def test_opentelemetry_both_ports_only_update_applies(self):
        dec = self._update_dec(
            {
                "opentelemetry_logs_traces_port_http": 2331,
                "opentelemetry_logs_traces_port_grpc": 2333,
            }
        )
        mc = self._mc_with_otlp_logs_traces()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.http_port, 2331)
        self.assertEqual(otlp.grpc_port, 2333)

    def test_opentelemetry_logs_traces_port_only_on_disabled_cluster_errors(self):
        # Without the receiver already enabled the port has nothing to apply to, so the update
        # must fail loudly rather than silently doing nothing.
        dec = self._update_dec({"opentelemetry_logs_traces_port_http": 2331})
        mc = self._mc_with_monitoring()
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.update_azure_monitor_profile(mc)

    def test_opentelemetry_metrics_port_only_on_disabled_cluster_errors(self):
        dec = self._update_dec({"opentelemetry_metrics_port_grpc": 2332})
        mc = self._mc_with_monitoring()
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.update_azure_monitor_profile(mc)

    def test_update_without_opentelemetry_params_leaves_ports_untouched(self):
        # The port-only branch runs on every update, so an unrelated update must be a no-op.
        dec = self._update_dec({})
        mc = self._mc_with_otlp_logs_traces()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        self.assertTrue(otlp.enabled)
        self.assertEqual(otlp.http_port, 4320)
        self.assertEqual(otlp.grpc_port, 4319)

    def test_opentelemetry_metrics_port_with_disable_errors(self):
        # Disabling the receiver and setting one of its ports in the same command is
        # contradictory, so it must be rejected instead of silently dropping the port.
        dec = self._update_dec(
            {"disable_opentelemetry_metrics": True, "opentelemetry_metrics_port_http": 2331}
        )
        mc = self._mc_with_otlp_metrics()
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.update_azure_monitor_profile(mc)

    def test_opentelemetry_logs_traces_port_with_disable_errors(self):
        dec = self._update_dec(
            {
                "disable_opentelemetry_logs_traces": True,
                "opentelemetry_logs_traces_port_grpc": 2333,
            }
        )
        mc = self._mc_with_otlp_logs_traces()
        dec.context.attach_mc(mc)
        with self.assertRaises(InvalidArgumentValueError):
            dec.update_azure_monitor_profile(mc)

    def test_every_port_flag_is_rejected_alongside_its_disable(self):
        # Each of the four ports is read separately before the enable/disable dispatch, so each
        # one needs its own case: dropping any single read would silently accept the port again.
        cases = [
            ("disable_opentelemetry_metrics", "opentelemetry_metrics_port_http", True),
            ("disable_opentelemetry_metrics", "opentelemetry_metrics_port_grpc", True),
            ("disable_opentelemetry_logs_traces", "opentelemetry_logs_traces_port_http", False),
            ("disable_opentelemetry_logs_traces", "opentelemetry_logs_traces_port_grpc", False),
        ]
        for disable_flag, port_flag, is_metrics in cases:
            with self.subTest(disable=disable_flag, port=port_flag):
                dec = self._update_dec({disable_flag: True, port_flag: 2331})
                mc = self._mc_with_otlp_metrics() if is_metrics else self._mc_with_otlp_logs_traces()
                dec.context.attach_mc(mc)
                with self.assertRaises(InvalidArgumentValueError) as cm:
                    dec.update_azure_monitor_profile(mc)
                self.assertIn(port_flag.replace("_", "-"), str(cm.exception))
                self.assertIn(disable_flag.replace("_", "-"), str(cm.exception))

    def test_disable_opentelemetry_metrics_without_port_still_disables(self):
        # The eager port reads must not disturb a plain disable.
        dec = self._update_dec({"disable_opentelemetry_metrics": True})
        mc = self._mc_with_otlp_metrics()
        dec.context.attach_mc(mc)
        dec_mc = dec.update_azure_monitor_profile(mc)

        otlp = dec_mc.azure_monitor_profile.app_monitoring.open_telemetry_metrics
        self.assertFalse(otlp.enabled)


class AKSMonitoringAmplsPrivateClusterTestCase(unittest.TestCase):
    """--ampls-resource-id has to work on a cluster that is already private.

    ensure_container_insights_for_monitoring rejects an AMPLS resource id unless is_private_cluster
    is true, but get_enable_private_cluster() only falls back to the ManagedCluster in create mode.
    In update mode it returns the command line flag, so 'az aks update --ampls-resource-id <id>' on
    an already-private cluster reached the guard with None and failed. The private state is now
    taken from the cluster as well.
    """

    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def _private_cluster(self, enable_private_cluster):
        monitoring_addon_profile = self.models.ManagedClusterAddonProfile(
            enabled=True,
            config={CONST_MONITORING_USING_AAD_MSI_AUTH: "true"},
        )
        return self.models.ManagedCluster(
            location="test_location",
            addon_profiles={CONST_MONITORING_ADDON_NAME: monitoring_addon_profile},
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                enable_private_cluster=enable_private_cluster,
            ),
        )

    def _postprocess(self, mc, raw_params):
        """Drive the real postprocessing and return the is_private_cluster it provisioned with."""
        params = {
            "resource_group_name": "test_rg_name",
            "name": "test_name",
            "enable_msi_auth_for_monitoring": True,
        }
        params.update(raw_params)
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd, self.client, params, ResourceType.MGMT_CONTAINERSERVICE
        )
        dec.context.attach_mc(mc)
        dec.context.set_intermediate("monitoring_addon_enabled", True)
        dec.context.set_intermediate("monitoring_addon_postprocessing_required", True)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile",
            return_value=mock_profile,
        ), patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring"
        ) as mock_ensure:
            dec.postprocessing_after_mc_created(mc)
        mock_ensure.assert_called_once()
        return mock_ensure.call_args[1]

    def test_helper_reads_private_state_from_the_cluster(self):
        self.assertTrue(_is_private_cluster_on_mc(self._private_cluster(True)))
        self.assertFalse(_is_private_cluster_on_mc(self._private_cluster(False)))
        self.assertFalse(_is_private_cluster_on_mc(self._private_cluster(None)))

    def test_helper_tolerates_missing_profile_and_cluster(self):
        self.assertFalse(
            _is_private_cluster_on_mc(self.models.ManagedCluster(location="test_location"))
        )
        self.assertFalse(_is_private_cluster_on_mc(None))

    def test_ampls_update_on_already_private_cluster(self):
        # the regression: --ampls-resource-id alone, no --enable-private-cluster re-supplied
        kwargs = self._postprocess(
            self._private_cluster(True), {"ampls_resource_id": "/subscriptions/s/ampls/a"}
        )
        self.assertTrue(kwargs["is_private_cluster"])
        self.assertEqual(kwargs["ampls_resource_id"], "/subscriptions/s/ampls/a")

    def test_public_cluster_is_still_reported_as_public(self):
        # the guard in ensure_container_insights_for_monitoring must still reject this case
        kwargs = self._postprocess(
            self._private_cluster(False), {"ampls_resource_id": "/subscriptions/s/ampls/a"}
        )
        self.assertFalse(kwargs["is_private_cluster"])

    def test_command_line_flag_is_still_honoured(self):
        # --enable-private-cluster on update additionally requires apiserver vnet integration
        kwargs = self._postprocess(
            self._private_cluster(False),
            {
                "ampls_resource_id": "/subscriptions/s/ampls/a",
                "enable_private_cluster": True,
                "enable_apiserver_vnet_integration": True,
            },
        )
        self.assertTrue(kwargs["is_private_cluster"])

    def _provision(self, enable_private_cluster):
        """Drive the up-front DCR provisioning done by --enable-azure-monitor-logs."""
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_azure_monitor_logs": True,
                "ampls_resource_id": "/subscriptions/s/ampls/a",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        mc = self.models.ManagedCluster(
            location="test_location",
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="/subscriptions/s/workspaces/w",
                ),
            ),
            api_server_access_profile=self.models.ManagedClusterAPIServerAccessProfile(
                enable_private_cluster=enable_private_cluster,
            ),
        )
        dec.context.attach_mc(mc)
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator."
            "ensure_container_insights_for_monitoring"
        ) as mock_ensure, patch.object(
            dec.context, "get_subscription_id", return_value="1234-5678-9012"
        ):
            dec._provision_azure_monitor_logs_dcr(mc, dec.context.get_addon_consts())
        mock_ensure.assert_called_once()
        return mock_ensure.call_args[1]

    def test_provisioning_reads_private_state_from_the_cluster(self):
        self.assertTrue(self._provision(True)["is_private_cluster"])
        self.assertFalse(self._provision(False)["is_private_cluster"])

    def _run_real_guard(self, enable_private_cluster):
        """Drive the real ensure_container_insights_for_monitoring, AMPLS guard included.

        Mocking the provisioning call shows which value was passed; running the real function
        shows that the value is actually accepted. Execution is cut short at the workspace
        lookup, which is the first thing past the guard that would reach ARM.
        """
        reached_workspace_lookup = RuntimeError("reached the workspace lookup")
        mc = self._private_cluster(enable_private_cluster)
        mc.addon_profiles[CONST_MONITORING_ADDON_NAME].config[
            CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID
        ] = (
            "/subscriptions/1234-5678-9012/resourceGroups/rg/providers"
            "/microsoft.operationalinsights/workspaces/test_workspace"
        )
        dec = AKSManagedClusterUpdateDecorator(
            self.cmd,
            self.client,
            {
                "resource_group_name": "test_rg_name",
                "name": "test_name",
                "enable_msi_auth_for_monitoring": True,
                "ampls_resource_id": "/subscriptions/s/ampls/a",
            },
            ResourceType.MGMT_CONTAINERSERVICE,
        )
        dec.context.attach_mc(mc)
        dec.context.set_intermediate("monitoring_addon_enabled", True)
        dec.context.set_intermediate("monitoring_addon_postprocessing_required", True)
        mock_profile = Mock(get_subscription_id=Mock(return_value="1234-5678-9012"))
        with patch(
            "azure.cli.command_modules.acs.managed_cluster_decorator.Profile",
            return_value=mock_profile,
        ), patch(
            "azure.cli.command_modules.acs.addonconfiguration.get_resources_client",
            side_effect=reached_workspace_lookup,
        ):
            dec.postprocessing_after_mc_created(mc)

    def test_real_guard_accepts_an_already_private_cluster(self):
        # pre-fix this raised ArgumentUsageError rather than getting past the guard at all
        with self.assertRaises(RuntimeError) as ctx:
            self._run_real_guard(True)
        self.assertIn("reached the workspace lookup", str(ctx.exception))

    def test_real_guard_still_rejects_a_public_cluster(self):
        with self.assertRaises(ArgumentUsageError):
            self._run_real_guard(False)


if __name__ == "__main__":
    unittest.main()
