# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import re
from ipaddress import ip_network
from math import isclose, isnan

from azure.mgmt.containerservice.models import KubernetesSupportPlan
from azure.cli.command_modules.acs._consts import (
    CONST_MANAGED_CLUSTER_SKU_NAME_AUTOMATIC,
    CONST_MANAGED_CLUSTER_SKU_TIER_FREE,
    CONST_MANAGED_CLUSTER_SKU_TIER_STANDARD,
    CONST_MANAGED_CLUSTER_SKU_TIER_PREMIUM,
    CONST_OS_SKU_AZURELINUX,
    CONST_OS_SKU_CBLMARINER,
    CONST_OS_SKU_MARINER,
    CONST_NETWORK_POD_IP_ALLOCATION_MODE_DYNAMIC_INDIVIDUAL,
    CONST_NETWORK_POD_IP_ALLOCATION_MODE_STATIC_BLOCK,
    CONST_NODEPOOL_MODE_GATEWAY,
    CONST_AZURE_SERVICE_MESH_MAX_EGRESS_NAME_LENGTH,
    CONST_VIRTUAL_MACHINE_SCALE_SETS,
    CONST_AVAILABILITY_SET,
    CONST_VIRTUAL_MACHINES,
)
from azure.cli.core import keys
from azure.cli.core.azclierror import (
    ArgumentUsageError,
    InvalidArgumentValueError,
    MutuallyExclusiveArgumentError,
    RequiredArgumentMissingError,
)

from azure.cli.core.commands.validators import validate_tag
from azure.cli.core.util import CLIError
from knack.log import get_logger


logger = get_logger(__name__)


def validate_install_azure_plugin(namespace):
    """Validate install-cli's consent/host options before the command handler runs."""
    from azure.cli.command_modules.acs._azure_plugin import validate_plugin_options

    namespace.plugin_hosts = validate_plugin_options(
        namespace.install_azure_plugin, namespace.plugin_hosts)


def validate_ssh_key(namespace):
    if hasattr(namespace, 'no_ssh_key') and namespace.no_ssh_key:
        return
    # Automatic SKU clusters use a fully managed system node pool that rejects any SSH key
    # configuration. Skip reading/generating an SSH key so users don't need --no-ssh-key.
    if getattr(namespace, 'sku', None) is not None and \
            namespace.sku.lower() == CONST_MANAGED_CLUSTER_SKU_NAME_AUTOMATIC:
        # ssh_key_value defaults to "~/.ssh/id_rsa.pub" (expanded to an absolute path by
        # the arg's file_type); only treat a non-default value as an explicit user request.
        default_ssh_key_value = os.path.expanduser(os.path.join("~", ".ssh", "id_rsa.pub"))
        explicit_ssh_key = (
            namespace.ssh_key_value and
            os.path.expanduser(namespace.ssh_key_value) != default_ssh_key_value
        )
        if namespace.generate_ssh_keys or explicit_ssh_key:
            raise MutuallyExclusiveArgumentError(
                'SSH key configuration is not supported for the Automatic SKU. '
                'Do not specify "--ssh-key-value" or "--generate-ssh-keys" when using "--sku automatic".'
            )
        return
    string_or_file = (namespace.ssh_key_value or
                      os.path.join(os.path.expanduser('~'), '.ssh', 'id_rsa.pub'))
    content = string_or_file
    if os.path.exists(string_or_file):
        logger.info('Use existing SSH public key file: %s', string_or_file)
        with open(string_or_file, 'r') as f:
            content = f.read()
    elif not keys.is_valid_ssh_rsa_public_key(content):
        if namespace.generate_ssh_keys:
            # figure out appropriate file names:
            # 'base_name'(with private keys), and 'base_name.pub'(with public keys)
            public_key_filepath = string_or_file
            if public_key_filepath[-4:].lower() == '.pub':
                private_key_filepath = public_key_filepath[:-4]
            else:
                private_key_filepath = public_key_filepath + '.private'
            content = keys.generate_ssh_keys(private_key_filepath, public_key_filepath)
            logger.warning("SSH key files '%s' and '%s' have been generated under ~/.ssh to "
                           "allow SSH access to the VM. If using machines without "
                           "permanent storage like Azure Cloud Shell without an attached "
                           "file share, back up your keys to a safe location",
                           private_key_filepath, public_key_filepath)
        else:
            if (not content or str(content).strip() == "" or
                    (content == os.path.join(os.path.expanduser('~'), '.ssh', 'id_rsa.pub'))):
                namespace.no_ssh_key = True
                return
            raise CLIError(
                "The SSH key provided is not a valid RSA public key. "
                "Provide the contents of a valid SSH public key (for example, '~/.ssh/id_rsa.pub'), "
                "specify a path to a public key file, "
                "or add --generate-ssh-keys as a parameter to create a new key pair."
            )
    namespace.ssh_key_value = content


def validate_create_parameters(namespace):
    if not namespace.name:
        raise CLIError('--name has no value')
    if namespace.dns_name_prefix is not None and not namespace.dns_name_prefix:
        raise CLIError('--dns-prefix has no value')


def validate_ip_ranges(namespace):
    if not namespace.api_server_authorized_ip_ranges:
        return

    restrict_traffic_to_agentnodes = "0.0.0.0/32"
    allow_all_traffic = ""
    ip_ranges = [ip.strip() for ip in namespace.api_server_authorized_ip_ranges.split(",")]

    if restrict_traffic_to_agentnodes in ip_ranges and len(ip_ranges) > 1:
        raise CLIError("Setting --api-server-authorized-ip-ranges to 0.0.0.0/32 is not allowed with other IP ranges."
                       "Refer to https://aka.ms/aks/whitelist for more details")

    if allow_all_traffic in ip_ranges and len(ip_ranges) > 1:
        raise CLIError("--api-server-authorized-ip-ranges cannot be disabled and simultaneously enabled")

    for ip in ip_ranges:
        if ip in [restrict_traffic_to_agentnodes, allow_all_traffic]:
            continue
        try:
            ip = ip_network(ip)
            if not ip.is_global:
                raise CLIError("--api-server-authorized-ip-ranges must be global non-reserved addresses or CIDRs")
            if ip.version == 6:
                raise CLIError("--api-server-authorized-ip-ranges cannot be IPv6 addresses")
        except ValueError:
            raise CLIError("--api-server-authorized-ip-ranges should be a list of IPv4 addresses or CIDRs")


def validate_namespace_name(namespace):
    _validate_namespace_name(namespace.name)


def _validate_namespace_name(name):
    """
    Validates a Kubernetes namespace name.
    Raises ValueError if the name is invalid.
    """
    if name != "":
        if len(name) < 1 or len(name) > 63:
            raise ValueError("Namespace name must be between 1 and 63 characters.")
        pattern = r'^[a-z0-9]([-a-z0-9]*[a-z0-9])?$'
        if not re.match(pattern, name):
            raise ValueError(
                f"Invalid namespace '{name}'. Must consist of lower case alphanumeric characters or '-', "
                "and must start and end with an alphanumeric character."
            )


def validate_resource_quota(namespace):
    if namespace.cpu_request is not None:
        if not namespace.cpu_request.endswith("m"):
            raise ValueError("--cpu-request must be specified in millicores, like 200m")
    if namespace.cpu_limit is not None:
        if not namespace.cpu_limit.endswith("m"):
            raise ValueError("--cpu-limit must be specified in millicores, like 200m")
    pattern = r"^\d+(Ki|Mi|Gi|Ti|Pi|Ei)$"
    if namespace.memory_request is not None:
        if not re.match(pattern, namespace.memory_request):
            raise ValueError("--memory-request must be specified in the power-of-two equivalents form:"
                             "Ei, Pi, Ti, Gi, Mi, Ki.")
    if namespace.memory_limit is not None:
        if not re.match(pattern, namespace.memory_limit):
            raise ValueError("--memory-limit must be specified in the power-of-two equivalents form:"
                             "Ei, Pi, Ti, Gi, Mi, Ki.")


def validate_k8s_version(namespace):
    """Validates a string as a possible Kubernetes version. An empty string is also valid, which tells the server
    to use its default version."""
    if namespace.kubernetes_version:
        k8s_release_regex = re.compile(r'^[v|V]?(\d+\.\d+(?:\.\d+)?)$')
        found = k8s_release_regex.findall(namespace.kubernetes_version)
        if found:
            namespace.kubernetes_version = found[0]
        else:
            raise CLIError('--kubernetes-version should be the full version number or major.minor version number, '
                           'such as "1.7.12" or "1.7"')


def _validate_nodepool_name(nodepool_name):
    """Validates a nodepool name to be at most 39 characters, alphanumeric only."""
    if nodepool_name != "":
        if len(nodepool_name) > 39:
            raise InvalidArgumentValueError('--nodepool-name can contain at most 39 characters')
        if not nodepool_name.isalnum():
            raise InvalidArgumentValueError('--nodepool-name should contain only alphanumeric characters')


def validate_nodepool_name(namespace):
    """Validates a nodepool name to be at most 39 characters, alphanumeric only."""
    _validate_nodepool_name(namespace.nodepool_name)


def validate_agent_pool_name(namespace):
    """Validates a nodepool name to be at most 39 characters, alphanumeric only."""
    _validate_nodepool_name(namespace.agent_pool_name)


def validate_asm_egress_name(namespace):
    if namespace.istio_egressgateway_name is None:
        return
    name = namespace.istio_egressgateway_name
    asm_egress_name_regex = re.compile(r'^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$')
    match = asm_egress_name_regex.match(name)
    if not match or len(name) > CONST_AZURE_SERVICE_MESH_MAX_EGRESS_NAME_LENGTH:
        raise InvalidArgumentValueError(
            f"Istio egress name {name} is invalid. Name must be between 1 and "
            f"{CONST_AZURE_SERVICE_MESH_MAX_EGRESS_NAME_LENGTH} characters, must consist of lower case alphanumeric "
            "characters, '-' or '.', and must start and end with an alphanumeric character."
        )


def validate_kubectl_version(namespace):
    """Validates a string as a possible Kubernetes version."""
    k8s_release_regex = re.compile(r'^[v|V]?(\d+\.\d+\.\d+.*|latest)$')
    found = k8s_release_regex.findall(namespace.client_version)
    if found:
        namespace.client_version = found[0]
    else:
        raise CLIError('--client-version should be the full version number '
                       '(such as "1.11.8" or "1.12.6") or "latest"')


def validate_kubelogin_version(namespace):
    """Validates a string as a possible kubelogin version."""
    kubelogin_regex = re.compile(r'^[v|V]?(\d+\.\d+\.\d+.*|latest)$')
    found = kubelogin_regex.findall(namespace.kubelogin_version)
    if found:
        namespace.kubelogin_version = found[0]
    else:
        raise CLIError('--kubelogin-version should be the full version number '
                       '(such as "0.0.4") or "latest"')


def validate_linux_host_name(namespace):
    """Validates a string as a legal host name component.

    This validation will also occur server-side in the ARM API, but that may take
    a minute or two before the user sees it. So it's more user-friendly to validate
    in the CLI pre-flight.
    """
    # https://stackoverflow.com/questions/106179/regular-expression-to-match-dns-hostname-or-ip-address
    rfc1123_regex = re.compile(r'^[a-zA-Z0-9]$|^[a-zA-Z0-9][-_a-zA-Z0-9]{0,61}[a-zA-Z0-9]$')  # pylint:disable=line-too-long
    found = rfc1123_regex.findall(namespace.name)
    if not found:
        raise InvalidArgumentValueError('--name cannot exceed 63 characters and can only contain '
                                        'letters, numbers, underscores (_) or dashes (-).')


def validate_snapshot_name(namespace):
    """Validates a nodepool snapshot name to be alphanumeric and dashes."""
    rfc1123_regex = re.compile(r'^([a-zA-Z0-9]|[a-zA-Z0-9][a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])(\.([a-zA-Z0-9]|[a-zA-Z0-9][a-zA-Z0-9\-]{0,61}[a-zA-Z0-9]))*$')  # pylint:disable=line-too-long
    found = rfc1123_regex.findall(namespace.snapshot_name)
    if not found:
        raise InvalidArgumentValueError('--name cannot exceed 63 characters and can only contain '
                                        'letters, numbers, or dashes (-).')


def validate_vm_set_type(namespace):
    """Validates the vm set type string."""
    if namespace.vm_set_type is not None:
        if namespace.vm_set_type == '':
            return
        if (
            namespace.vm_set_type.lower() != CONST_VIRTUAL_MACHINE_SCALE_SETS.lower() and
            namespace.vm_set_type.lower() != CONST_AVAILABILITY_SET.lower() and
            namespace.vm_set_type.lower() != CONST_VIRTUAL_MACHINES.lower()
        ):
            raise CLIError("--vm-set-type can only be VirtualMachineScaleSets or AvailabilitySet or VirtualMachines")


def validate_load_balancer_sku(namespace):
    """Validates the load balancer sku string."""
    if namespace.load_balancer_sku is not None:
        if namespace.load_balancer_sku == '':
            return
        if namespace.load_balancer_sku.lower() != "basic" and namespace.load_balancer_sku.lower() != "standard":
            raise CLIError("--load-balancer-sku can only be standard or basic")


def validate_sku_tier(namespace):
    """Validates the sku tier string."""
    if namespace.tier is not None:
        if namespace.tier == '':
            return
        if namespace.tier.lower() not in (
                CONST_MANAGED_CLUSTER_SKU_TIER_FREE, CONST_MANAGED_CLUSTER_SKU_TIER_STANDARD,
                CONST_MANAGED_CLUSTER_SKU_TIER_PREMIUM):
            raise InvalidArgumentValueError("--tier can only be free, standard and premium")


def validate_k8s_support_plan(namespace):
    if namespace.k8s_support_plan is not None:
        if namespace.k8s_support_plan == '':
            return
        if namespace.k8s_support_plan.lower() not in (
                KubernetesSupportPlan.KUBERNETES_OFFICIAL.lower(), KubernetesSupportPlan.AKS_LONG_TERM_SUPPORT.lower()):
            raise InvalidArgumentValueError("--k8s-support-plan can only be KubernetesOfficial or AKSLongTermSupport")


def validate_load_balancer_outbound_ips(namespace):
    """validate load balancer profile outbound IP ids"""
    if namespace.load_balancer_outbound_ips is not None:
        ip_id_list = [x.strip() for x in namespace.load_balancer_outbound_ips.split(',')]
        if not all(ip_id_list):
            raise CLIError("--load-balancer-outbound-ips cannot contain whitespace")


def validate_load_balancer_outbound_ip_prefixes(namespace):
    """validate load balancer profile outbound IP prefix ids"""
    if namespace.load_balancer_outbound_ip_prefixes is not None:
        ip_prefix_id_list = [x.strip() for x in namespace.load_balancer_outbound_ip_prefixes.split(',')]
        if not all(ip_prefix_id_list):
            raise CLIError("--load-balancer-outbound-ip-prefixes cannot contain whitespace")


def validate_load_balancer_outbound_ports(namespace):
    """validate load balancer profile outbound allocated ports"""
    if namespace.load_balancer_outbound_ports is not None:
        if namespace.load_balancer_outbound_ports % 8 != 0:
            raise CLIError("--load-balancer-allocated-ports must be a multiple of 8")
        if namespace.load_balancer_outbound_ports < 0 or namespace.load_balancer_outbound_ports > 64000:
            raise CLIError("--load-balancer-allocated-ports must be in the range [0,64000]")


def validate_load_balancer_idle_timeout(namespace):
    """validate load balancer profile idle timeout"""
    if namespace.load_balancer_idle_timeout is not None:
        if namespace.load_balancer_idle_timeout < 4 or namespace.load_balancer_idle_timeout > 100:
            raise CLIError("--load-balancer-idle-timeout must be in the range [4,100]")


def validate_network_policy(namespace):
    """validate network policy to be in lowercase"""
    if namespace.network_policy is not None and namespace.network_policy.islower() is False:
        raise InvalidArgumentValueError("--network-policy should be provided in lowercase")


def validate_nat_gateway_managed_outbound_ip_count(namespace):
    """validate NAT gateway profile managed outbound IP count"""
    if namespace.nat_gateway_managed_outbound_ip_count is not None:
        if namespace.nat_gateway_managed_outbound_ip_count < 1 or namespace.nat_gateway_managed_outbound_ip_count > 16:
            raise InvalidArgumentValueError("--nat-gateway-managed-outbound-ip-count must be in the range [1,16]")


def validate_nat_gateway_idle_timeout(namespace):
    """validate NAT gateway profile idle timeout"""
    if namespace.nat_gateway_idle_timeout is not None:
        if namespace.nat_gateway_idle_timeout < 4 or namespace.nat_gateway_idle_timeout > 120:
            raise InvalidArgumentValueError("--nat-gateway-idle-timeout must be in the range [4,120]")


def validate_nat_gateway_managed_outbound_ipv6_count(namespace):
    """validate NAT gateway profile managed outbound IPv6 count (StandardV2, dual-stack only)"""
    ipv6_count = namespace.nat_gateway_managed_outbound_ipv6_count
    if ipv6_count is not None:
        if ipv6_count < 1 or ipv6_count > 16:
            raise InvalidArgumentValueError(
                "--nat-gateway-managed-outbound-ipv6-count must be in the range [1,16]"
            )


def validate_outbound_type_sku(namespace):
    """Validate --outbound-type-sku on create (managed NAT gateway SKU).

    The SKU only applies to the managed NAT gateway outbound type and, on create, drives building a
    NAT gateway profile, so --outbound-type must be set explicitly to managedNATGateway; omitting it
    defaults the cluster to loadBalancer and produces an incompatible request.
    """
    if getattr(namespace, 'nat_gateway_sku', None) is None:
        return
    if namespace.outbound_type != 'managedNATGateway':
        raise InvalidArgumentValueError(
            "--outbound-type-sku is only valid with --outbound-type managedNATGateway; "
            "specify --outbound-type managedNATGateway explicitly."
        )


def validate_outbound_type_sku_for_update(namespace):
    """Validate --outbound-type-sku on update (managed NAT gateway SKU).

    Unlike create, --outbound-type may be omitted when the cluster is already managed NAT gateway;
    only an explicit non-managed-NAT-gateway outbound type is rejected here. The update decorator
    additionally verifies the cluster's existing outbound type.
    """
    if getattr(namespace, 'nat_gateway_sku', None) is None:
        return
    if namespace.outbound_type is not None and namespace.outbound_type != 'managedNATGateway':
        raise InvalidArgumentValueError(
            "--outbound-type-sku is only valid with --outbound-type managedNATGateway."
        )


def _reject_nat_gateway_mixed_ip_allocation(namespace):
    """Managed outbound IP counts and BYO outbound IPs/prefixes are mutually exclusive (pick one).

    Mirrors the RP contract: a NAT gateway profile cannot carry both AKS-managed outbound IPs
    (--nat-gateway-managed-outbound-ip-count / --nat-gateway-managed-outbound-ipv6-count) and
    user-provided outbound IPs / IP prefixes.
    """
    has_managed = (getattr(namespace, 'nat_gateway_managed_outbound_ip_count', None) is not None or
                   getattr(namespace, 'nat_gateway_managed_outbound_ipv6_count', None) is not None)
    has_byo = (getattr(namespace, 'nat_gateway_outbound_ip_ids', None) is not None or
               getattr(namespace, 'nat_gateway_outbound_ip_prefix_ids', None) is not None)
    if has_managed and has_byo:
        raise MutuallyExclusiveArgumentError(
            "--nat-gateway-managed-outbound-ip-count / --nat-gateway-managed-outbound-ipv6-count "
            "cannot be combined with --nat-gateway-outbound-ips / --nat-gateway-outbound-ip-prefixes. "
            "Choose either AKS-managed outbound IPs or your own outbound IPs/IP prefixes."
        )


def validate_nat_gateway_v2_params(namespace):
    """Validate the V2-only NAT gateway params on create.

    The V2-only params (managed IPv6 count, BYO outbound IPs / IP prefixes) require the managed NAT
    gateway outbound type at the StandardV2 tier; the Standard (V1) SKU cannot carry them. Omitting
    --outbound-type-sku is tolerated and defaults to StandardV2 where the region supports it, so only
    an explicit Standard SKU is rejected here (region availability is enforced by the RP). On create
    --outbound-type must be set explicitly to managedNATGateway. Managed outbound IP counts and BYO
    outbound IPs/prefixes are mutually exclusive.
    """
    _reject_nat_gateway_mixed_ip_allocation(namespace)
    v2_params = [
        getattr(namespace, 'nat_gateway_managed_outbound_ipv6_count', None),
        getattr(namespace, 'nat_gateway_outbound_ip_ids', None),
        getattr(namespace, 'nat_gateway_outbound_ip_prefix_ids', None),
    ]
    if not any(p is not None for p in v2_params):
        return
    # Omitting the sku defaults to StandardV2 where supported, so only an explicit Standard is rejected.
    if namespace.outbound_type != 'managedNATGateway' or getattr(namespace, 'nat_gateway_sku', None) == 'Standard':
        raise InvalidArgumentValueError(
            "--nat-gateway-managed-outbound-ipv6-count, --nat-gateway-outbound-ips and "
            "--nat-gateway-outbound-ip-prefixes are only valid with --outbound-type managedNATGateway "
            "and --outbound-type-sku StandardV2; specify --outbound-type managedNATGateway explicitly."
        )


def validate_nat_gateway_v2_params_for_update(namespace):
    """Validate the V2-only NAT gateway params on update.

    The V2-only params (managed IPv6 count, BYO outbound IPs / IP prefixes) require the StandardV2
    tier. Unlike create, an omitted --outbound-type-sku is not a "default to StandardV2": on update
    the RP preserves the cluster's existing SKU (which may be Standard), so the V2-only params
    require an explicit --outbound-type-sku StandardV2. --outbound-type may be omitted when the
    cluster is already managed NAT gateway; an explicit non-managed-NAT-gateway outbound type is
    also rejected. Managed outbound IP counts and BYO outbound IPs/prefixes are mutually exclusive.
    """
    _reject_nat_gateway_mixed_ip_allocation(namespace)
    v2_params = [
        getattr(namespace, 'nat_gateway_managed_outbound_ipv6_count', None),
        getattr(namespace, 'nat_gateway_outbound_ip_ids', None),
        getattr(namespace, 'nat_gateway_outbound_ip_prefix_ids', None),
    ]
    if not any(p is not None for p in v2_params):
        return
    # On update the RP preserves the existing SKU (possibly Standard), so require an explicit StandardV2.
    if (namespace.outbound_type is not None and namespace.outbound_type != 'managedNATGateway') or \
            getattr(namespace, 'nat_gateway_sku', None) != 'StandardV2':
        raise InvalidArgumentValueError(
            "--nat-gateway-managed-outbound-ipv6-count, --nat-gateway-outbound-ips and "
            "--nat-gateway-outbound-ip-prefixes are only valid with --outbound-type managedNATGateway "
            "and --outbound-type-sku StandardV2."
        )


def validate_nodes_count(namespace):
    """Validates that min_count and max_count is set between 0-1000"""
    if namespace.min_count is not None:
        if namespace.min_count < 0 or namespace.min_count > 1000:
            raise CLIError('--min-count must be in the range [0,1000]')
    if namespace.max_count is not None:
        if namespace.max_count < 0 or namespace.max_count > 1000:
            raise CLIError('--max-count must be in the range [0,1000]')


def validate_nodepool_taints(namespace):
    """Validates that provided node labels is a valid format"""

    if hasattr(namespace, 'nodepool_taints'):
        taintsStr = namespace.nodepool_taints
    else:
        taintsStr = namespace.node_taints

    if taintsStr is None or taintsStr == '':
        return

    for taint in taintsStr.split(','):
        validate_taint(taint)


def validate_taint(taint):
    """Validates that provided taint is a valid format"""

    regex = re.compile(r"^[a-zA-Z\d][\w\-\.\/]{0,252}=[a-zA-Z\d][\w\-\.]{0,62}:(NoSchedule|PreferNoSchedule|NoExecute)$")  # pylint: disable=line-too-long

    if taint == "":
        return
    found = regex.findall(taint)
    if not found:
        raise ArgumentUsageError('Invalid node taint: %s' % taint)


def validate_priority(namespace):
    """Validates the node pool priority string."""
    if namespace.priority is not None:
        if namespace.priority == '':
            return
        if namespace.priority != "Spot" and \
                namespace.priority != "Regular":
            raise CLIError("--priority can only be Spot or Regular")


def validate_eviction_policy(namespace):
    """Validates the node pool priority string."""
    if namespace.eviction_policy is not None:
        if namespace.eviction_policy == '':
            return
        if namespace.eviction_policy != "Delete" and \
                namespace.eviction_policy != "Deallocate":
            raise CLIError("--eviction-policy can only be Delete or Deallocate")


def validate_spot_max_price(namespace):
    """Validates the spot node pool max price."""
    if not isnan(namespace.spot_max_price):
        if namespace.priority != "Spot":
            raise CLIError("--spot_max_price can only be set when --priority is Spot")
        if len(str(namespace.spot_max_price).split(".")) > 1 and len(str(namespace.spot_max_price).split(".")[1]) > 5:
            raise CLIError("--spot_max_price can only include up to 5 decimal places")
        if namespace.spot_max_price <= 0 and not isclose(namespace.spot_max_price, -1.0, rel_tol=1e-06):
            raise CLIError(
                "--spot_max_price can only be any decimal value greater than zero, or -1 which indicates "
                "default price to be up-to on-demand")


def validate_acr(namespace):
    if namespace.attach_acr and namespace.detach_acr:
        raise CLIError('Cannot specify "--attach-acr" and "--detach-acr" at the same time.')
    if namespace.assignee_principal_type and not namespace.attach_acr:
        raise CLIError('The "--assignee-principal-type" argument can only be used with "--attach-acr".')
    if namespace.attach_acr:
        # Validate assignee_principal_type if specified
        if namespace.assignee_principal_type:
            valid_types = ['User', 'ServicePrincipal', 'Group']
            if namespace.assignee_principal_type not in valid_types:
                raise CLIError(
                    f"Invalid value for --assignee_principal_type. "
                    f"Allowed values are: {', '.join(valid_types)}"
                )


def validate_nodepool_tags(ns):
    """ Extracts multiple space-separated tags in key[=value] format """
    if isinstance(ns.nodepool_tags, list):
        tags_dict = {}
        for item in ns.nodepool_tags:
            tags_dict.update(validate_tag(item))
        ns.nodepool_tags = tags_dict


def validate_vnet_subnet_id(namespace):
    _validate_subnet_id(namespace.vnet_subnet_id, "--vnet-subnet-id")


def validate_pod_subnet_id(namespace):
    _validate_subnet_id(namespace.pod_subnet_id, "--pod-subnet-id")


def validate_pod_ip_allocation_mode(namespace):
    """Validates the pod ip allocation mode string."""
    if namespace.pod_ip_allocation_mode is not None:
        if namespace.pod_ip_allocation_mode not in (
            CONST_NETWORK_POD_IP_ALLOCATION_MODE_DYNAMIC_INDIVIDUAL,
            CONST_NETWORK_POD_IP_ALLOCATION_MODE_STATIC_BLOCK,
        ):
            raise InvalidArgumentValueError("--pod-ip-allocation-mode can only be DynamicIndividual or StaticBlock")


def validate_apiserver_subnet_id(namespace):
    _validate_subnet_id(namespace.apiserver_subnet_id, "--apiserver-subnet-id")


def validate_system_node_subnet_id(namespace):
    _validate_subnet_id(namespace.system_node_subnet_id, "--system-node-subnet-id")


def validate_node_subnet_id(namespace):
    _validate_subnet_id(namespace.node_subnet_id, "--node-subnet-id")


def _validate_subnet_id(subnet_id, name):
    if subnet_id is None or subnet_id == '':
        return
    from azure.mgmt.core.tools import is_valid_resource_id
    if not is_valid_resource_id(subnet_id):
        raise InvalidArgumentValueError(name + " is not a valid Azure resource ID.")


def validate_ppg(namespace):
    if namespace.ppg is not None:
        if namespace.ppg == '':
            return
        from azure.mgmt.core.tools import is_valid_resource_id
        if not is_valid_resource_id(namespace.ppg):
            raise CLIError("--ppg is not a valid Azure resource ID.")


def validate_node_public_ip_tags(ns):
    if isinstance(ns.node_public_ip_tags, list):
        tags_dict = {}
        for item in ns.node_public_ip_tags:
            tags_dict.update(validate_tag(item))
        ns.node_public_ip_tags = tags_dict


def validate_nodepool_labels(namespace):
    """Validates that provided node labels is a valid format"""

    if hasattr(namespace, 'nodepool_labels'):
        labels = namespace.nodepool_labels
    else:
        labels = namespace.labels

    if labels is None:
        return

    if isinstance(labels, list):
        labels_dict = {}
        for item in labels:
            labels_dict.update(validate_label(item))
        after_validation_labels = labels_dict
    else:
        after_validation_labels = validate_label(labels)

    if hasattr(namespace, 'nodepool_labels'):
        namespace.nodepool_labels = after_validation_labels
    else:
        namespace.labels = after_validation_labels


def validate_label(label):
    """Validates that provided label is a valid format"""
    prefix_regex = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
    name_regex = re.compile(r"^([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9]$")
    value_regex = re.compile(r"^(([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9])?$")

    if label == "":
        return {}
    kv = label.split('=')
    if len(kv) != 2:
        raise CLIError("Invalid label: %s. Label definition must be of format name=value." % label)
    name_parts = kv[0].split('/')
    if len(name_parts) == 1:
        name = name_parts[0]
    elif len(name_parts) == 2:
        prefix = name_parts[0]
        if not prefix or len(prefix) > 253:
            raise CLIError("Invalid label: %s. Label prefix can't be empty or more than 253 chars." % label)
        if not prefix_regex.match(prefix):
            raise CLIError("Invalid label: %s. Prefix part a DNS-1123 label must consist of lower case alphanumeric "
                           "characters or '-', and must start and end with an alphanumeric character" % label)
        name = name_parts[1]
    else:
        raise CLIError("Invalid label: %s. A qualified name must consist of alphanumeric characters, '-', '_' "
                       "or '.', and must start and end with an alphanumeric character (e.g. 'MyName',  or "
                       "'my.name',  or '123-abc') with an optional DNS subdomain prefix and '/' "
                       "(e.g. 'example.com/MyName')" % label)

    # validate label name
    if not name or len(name) > 63:
        raise CLIError("Invalid label: %s. Label name can't be empty or more than 63 chars." % label)
    if not name_regex.match(name):
        raise CLIError("Invalid label: %s. A qualified name must consist of alphanumeric characters, '-', '_' "
                       "or '.', and must start and end with an alphanumeric character (e.g. 'MyName',  or "
                       "'my.name',  or '123-abc') with an optional DNS subdomain prefix and '/' (e.g. "
                       "'example.com/MyName')" % label)

    # validate label value
    if len(kv[1]) > 63:
        raise CLIError("Invalid label: %s. Label must not be more than 63 chars." % label)
    if not value_regex.match(kv[1]):
        raise CLIError("Invalid label: %s. A valid label must be an empty string or consist of alphanumeric "
                       "characters, '-', '_' or '.', and must start and end with an alphanumeric character" % label)

    return {kv[0]: kv[1]}


def validate_max_surge(namespace):
    """validates parameters like max surge are postive integers or percents. less strict than RP"""
    if namespace.max_surge is None:
        return
    int_or_percent = namespace.max_surge
    if int_or_percent.endswith('%'):
        int_or_percent = int_or_percent.rstrip('%')

    try:
        if int(int_or_percent) < 0:
            raise CLIError("--max-surge must be positive")
    except ValueError:
        raise CLIError("--max-surge should be an int or percentage")


def validate_max_unavailable(namespace):
    """validates parameters max unavailable are positive integers or percents."""
    if namespace.max_unavailable is None:
        return
    int_or_percent = namespace.max_unavailable
    if int_or_percent.endswith('%'):
        int_or_percent = int_or_percent.rstrip('%')

    try:
        if int(int_or_percent) < 0:
            raise InvalidArgumentValueError("--max-unavailable must be positive")
    except ValueError:
        raise InvalidArgumentValueError("--max-unavailable should be an int or percentage")


def validate_assign_identity(namespace):
    if namespace.assign_identity is not None:
        if namespace.assign_identity == '':
            return
        from azure.mgmt.core.tools import is_valid_resource_id
        if not is_valid_resource_id(namespace.assign_identity):
            raise InvalidArgumentValueError("--assign-identity is not a valid Azure resource ID.")


def validate_assign_kubelet_identity(namespace):
    if namespace.assign_kubelet_identity is not None:
        if namespace.assign_kubelet_identity == '':
            return
        from azure.mgmt.core.tools import is_valid_resource_id
        if not is_valid_resource_id(namespace.assign_kubelet_identity):
            raise InvalidArgumentValueError("--assign-kubelet-identity is not a valid Azure resource ID.")


def validate_nodepool_id(namespace):
    from azure.mgmt.core.tools import is_valid_resource_id
    if not is_valid_resource_id(namespace.nodepool_id):
        raise InvalidArgumentValueError("--nodepool-id is not a valid Azure resource ID.")


def validate_snapshot_id(namespace):
    if namespace.snapshot_id:
        from azure.mgmt.core.tools import is_valid_resource_id
        if not is_valid_resource_id(namespace.snapshot_id):
            raise InvalidArgumentValueError("--snapshot-id is not a valid Azure resource ID.")


def validate_host_group_id(namespace):
    if namespace.host_group_id:
        from azure.mgmt.core.tools import is_valid_resource_id
        if not is_valid_resource_id(namespace.host_group_id):
            raise InvalidArgumentValueError("--host-group-id is not a valid Azure resource ID.")


def validate_crg_id(namespace):
    if namespace.crg_id is None:
        return
    from azure.mgmt.core.tools import is_valid_resource_id
    if not is_valid_resource_id(namespace.crg_id):
        raise InvalidArgumentValueError(
            "--crg-id is not a valid Azure resource ID.")


def extract_comma_separated_string(
    raw_string,
    enable_strip=False,
    extract_kv=False,
    allow_empty_value=False,
    keep_none=False,
    default_value=None,
    allow_appending_values_to_same_key=False,
):
    """Extract comma-separated string.

    If enable_strip is specified, will remove leading and trailing whitespace before each operation on the string.
    If extract_kv is specified, will extract key value pairs from the string with "=" as the delimiter and this would
    return a dictionary, otherwise keep the entire string.
    Option allow_empty_value is valid since extract_kv is specified. When the number of string segments split by "="
    is 1, the first segment is retained as the key and empty string would be set as its corresponding value without
    raising an exception.
    Option allow_appending_values_to_same_key is valid since extract_kv is specified. For the same key, the new value
    is appended to the existing value separated by commas.
    If keep_none is specified, will return None when input is None. Otherwise will return default_value if input is
    None or empty string.
    """
    if raw_string is None:
        if keep_none:
            return None
        return default_value
    if enable_strip:
        raw_string = raw_string.strip()
    if raw_string == "":
        return default_value

    result = {} if extract_kv else []
    for item in raw_string.split(","):
        if enable_strip:
            item = item.strip()
        if extract_kv:
            kv_list = item.split("=")
            if len(kv_list) in [1, 2]:
                key = kv_list[0]
                value = ""
                if len(kv_list) == 2:
                    value = kv_list[1]
                if not allow_empty_value and (value == "" or value.isspace()):
                    raise InvalidArgumentValueError(
                        "Empty value not allowed. The value '{}' of key '{}' in '{}' is empty. Raw input '{}'.".format(
                            value, key, item, raw_string
                        )
                    )
                if enable_strip:
                    key = key.strip()
                    value = value.strip()
                if allow_appending_values_to_same_key and key in result:
                    value = "{},{}".format(result[key], value)
                result[key] = value
            else:
                raise InvalidArgumentValueError(
                    "The format of '{}' in '{}' is incorrect, correct format should be "
                    "'Key1=Value1,Key2=Value2'.".format(
                        item, raw_string
                    )
                )
        else:
            result.append(item)
    return result


def validate_credential_format(namespace):
    if namespace.credential_format and \
        namespace.credential_format.lower() != "azure" and \
            namespace.credential_format.lower() != "exec":
        raise InvalidArgumentValueError("--format can only be azure or exec.")


def validate_keyvault_secrets_provider_disable_and_enable_parameters(namespace):
    if namespace.disable_secret_rotation and namespace.enable_secret_rotation:
        raise MutuallyExclusiveArgumentError(
            "Providing both --disable-secret-rotation and --enable-secret-rotation flags is invalid"
        )


def validate_defender_config_parameter(namespace):
    if namespace.defender_config and not namespace.enable_defender:
        raise RequiredArgumentMissingError("Please specify --enable-defnder")


def validate_defender_disable_and_enable_parameters(namespace):
    if namespace.disable_defender and namespace.enable_defender:
        raise ArgumentUsageError('Providing both --disable-defender and --enable-defender flags is invalid')


def validate_azure_keyvault_kms_key_id(namespace):
    key_id = namespace.azure_keyvault_kms_key_id
    if key_id:
        # pylint:disable=line-too-long
        err_msg = '--azure-keyvault-kms-key-id is not a valid Key Vault key ID. See https://learn.microsoft.com/en-us/azure/key-vault/general/about-keys-secrets-certificates#vault-name-and-object-name'

        https_prefix = "https://"
        if not key_id.startswith(https_prefix):
            raise InvalidArgumentValueError(err_msg)

        # A versioned key ID has 4 segments ({vault-url}/keys/{key-name}/{key-version}), while a versionless
        # key ID has 3 segments ({vault-url}/keys/{key-name}). Versionless key IDs are required when KMS
        # infrastructure encryption (platform-managed keys) is enabled. Any other number of segments is invalid.
        segments = key_id[len(https_prefix):].split("/")
        if len(segments) not in (3, 4) or segments[1] != "keys":
            raise InvalidArgumentValueError(err_msg)


def validate_azure_keyvault_kms_key_vault_resource_id(namespace):
    key_vault_resource_id = namespace.azure_keyvault_kms_key_vault_resource_id
    if key_vault_resource_id is None or key_vault_resource_id == '':
        return
    from azure.mgmt.core.tools import is_valid_resource_id, parse_resource_id
    if not is_valid_resource_id(key_vault_resource_id):
        raise InvalidArgumentValueError("--azure-keyvault-kms-key-vault-resource-id is not a valid Azure resource ID.")

    try:
        parsed = parse_resource_id(key_vault_resource_id)
        provider = parsed.get('namespace', '').lower()
        if provider != 'microsoft.keyvault':
            raise InvalidArgumentValueError(
                "--azure-keyvault-kms-key-vault-resource-id must reference a Microsoft.KeyVault resource."
            )
        resource_type = parsed.get('type', '').lower()
        if resource_type not in ['vaults', 'managedhsms']:
            raise InvalidArgumentValueError(
                "--azure-keyvault-kms-key-vault-resource-id must reference a Key Vault "
                "(vaults) or Managed HSM (managedHSMs)."
            )
    except InvalidArgumentValueError:
        # Re-raise our validation errors
        raise
    except Exception as ex:
        raise InvalidArgumentValueError(
            f"--azure-keyvault-kms-key-vault-resource-id parsing failed: {str(ex)}"
        )


def validate_image_cleaner_enable_disable_mutually_exclusive(namespace):
    enable_image_cleaner = namespace.enable_image_cleaner
    disable_image_cleaner = namespace.disable_image_cleaner

    if enable_image_cleaner and disable_image_cleaner:
        raise MutuallyExclusiveArgumentError(
            "Cannot specify --enable-image-cleaner and --disable-image-cleaner at the same time."
        )


def _is_valid_host_name(value):
    if not value or len(value) > 253:
        return False
    label = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    return re.fullmatch(r"{0}(?:\.{0})*".format(label), value) is not None


def validate_registry_name(cmd, namespace):
    """Append login server endpoint suffix."""
    registry = namespace.acr
    if registry is not None and not _is_valid_host_name(registry):
        raise InvalidArgumentValueError(
            "--acr must be a registry name or login server host name, e.g. myacr.azurecr.io"
        )
    suffixes = cmd.cli_ctx.cloud.suffixes
    # Some clouds do not define 'acr_login_server_endpoint'
    from azure.cli.core.cloud import CloudSuffixNotSetException
    try:
        acr_suffix = suffixes.acr_login_server_endpoint
    except CloudSuffixNotSetException:
        acr_suffix = None
    if registry and acr_suffix:
        pos = registry.find(acr_suffix)
        if pos == -1:
            logger.warning("The login server endpoint suffix '%s' is automatically appended.", acr_suffix)
            namespace.acr = registry + acr_suffix


def sanitize_resource_id(resource_id):
    resource_id = resource_id.strip()
    if not resource_id.startswith("/"):
        resource_id = "/" + resource_id
    if resource_id.endswith("/"):
        resource_id = resource_id.rstrip("/")
    return resource_id.lower()


# pylint:disable=line-too-long
def validate_azuremonitor_privatelinkscope_resourceid(namespace):
    resource_id = namespace.ampls_resource_id
    if resource_id is None:
        return
    resource_id = sanitize_resource_id(resource_id)
    if (bool(re.match(r'/subscriptions/.*/resourcegroups/.*/providers/microsoft.insights/privatelinkscopes/.*', resource_id))) is False:
        raise InvalidArgumentValueError("--ampls-resource-id  not in the correct format. It should match `/subscriptions/<subscriptionId>/resourceGroups/<resourceGroupName>/providers/microsoft.insights/privatelinkscopes/<resourceName>`")


# pylint:disable=line-too-long
def validate_azuremonitorworkspaceresourceid(namespace):
    resource_id = namespace.azure_monitor_workspace_resource_id
    if resource_id is None:
        return
    resource_id = sanitize_resource_id(resource_id)
    if (bool(re.match(r'/subscriptions/.*/resourcegroups/.*/providers/microsoft.monitor/accounts/.*', resource_id))) is False:
        raise InvalidArgumentValueError("--azure-monitor-workspace-resource-id not in the correct format. It should match `/subscriptions/<subscriptionId>/resourceGroups/<resourceGroupName>/providers/microsoft.monitor/accounts/<resourceName>`")


# pylint:disable=line-too-long
def validate_grafanaresourceid(namespace):
    resource_id = namespace.grafana_resource_id
    if resource_id is None:
        return
    resource_id = sanitize_resource_id(resource_id)
    if (bool(re.match(r'/subscriptions/.*/resourcegroups/.*/providers/microsoft.dashboard/grafana/.*', resource_id))) is False:
        raise InvalidArgumentValueError("--grafana-resource-id not in the correct format. It should match `/subscriptions/<subscriptionId>/resourceGroups/<resourceGroupName>/providers/microsoft.dashboard/grafana/<resourceName>`")


def validate_os_sku(namespace):
    os_sku = namespace.os_sku
    if os_sku in [CONST_OS_SKU_MARINER, CONST_OS_SKU_CBLMARINER]:
        logger.warning(
            'The osSKU "%s" should be used going forward instead of "%s" or "%s". '
            'The osSKUs "%s" and "%s" will eventually be deprecated.',
            CONST_OS_SKU_AZURELINUX,
            CONST_OS_SKU_CBLMARINER,
            CONST_OS_SKU_MARINER,
            CONST_OS_SKU_CBLMARINER,
            CONST_OS_SKU_MARINER,
        )


def validate_utc_offset(namespace):
    """Validates --utc-offset for aks maintenanceconfiguration add/update commands."""
    if namespace.utc_offset is None:
        return
    # The regex here is used to match strings to the "+HH:MM" or "-HH:MM" time format.
    # The complete regex breakdown is as follows:
    # ^ matches the start of the string and $ matches to the end of the string, respectively.
    # [+-] match to either + or -
    # \d{2}:\d{2} will match to two digits followed by a colon and two digits. (example: +05:30 which is 5 hours and 30 minutes ahead or -12:00 which is 12 hours behind)
    utc_offset_regex = re.compile(r'^[+-]\d{2}:\d{2}$')
    found = utc_offset_regex.findall(namespace.utc_offset)
    if not found:
        raise InvalidArgumentValueError('--utc-offset must be in format: "+/-HH:mm". For example, "+05:30" and "-12:00".')


def validate_start_date(namespace):
    """Validates --start-date for aks maintenanceconfiguration add/update commands."""
    if namespace.start_date is None:
        return
    # The regex here is used to match strings to the "yyyy-MM-dd" date format.
    # The complete regex breakdown is as follows:
    # ^ matches the start of the string and $ matches to the end of the string, respectively.
    # ^\d{4}-\d{2}-\d{2} will match four digits, followed by a -, two digits, followed by a -. (example: 2023-01-01 which is January 1st 2023)
    start_dt_regex = re.compile(r'^\d{4}-\d{2}-\d{2}$')
    found = start_dt_regex.findall(namespace.start_date)
    if not found:
        raise InvalidArgumentValueError('--start-date must be in format: "yyyy-MM-dd". For example, "2023-01-01".')


def validate_start_time(namespace):
    """Validates --start-time for aks maintenanceconfiguration add/update commands."""
    if namespace.start_time is None:
        return
    # The regex here is used to match strings to the "HH:MM" or "HH:MM" time format.
    # The complete regex breakdown is as follows:
    # ^ matches the start of the string and $ matches to the end of the string, respectively.
    # \d{2}:\d{2} will match to two digits followed by a colon and two digits. (example: 09:30 which is 9 hours and 30 minutes or 17:00 which is 17 hours and 00 minutes)
    start_time_regex = re.compile(r'^\d{2}:\d{2}$')
    found = start_time_regex.findall(namespace.start_time)

    if not found:
        raise InvalidArgumentValueError('--start-time must be in format "HH:mm". For example, "09:30" and "17:00".')


def validate_force_upgrade_disable_and_enable_parameters(namespace):
    if namespace.disable_force_upgrade and namespace.enable_force_upgrade:
        raise MutuallyExclusiveArgumentError('Providing both --disable-force-upgrade and --enable-force-upgrade flags is invalid')


def validate_allowed_host_ports(namespace):
    if hasattr(namespace, "nodepool_allowed_host_ports"):
        host_ports = namespace.nodepool_allowed_host_ports
    else:
        host_ports = namespace.allowed_host_ports
    if not host_ports:
        return

    # Parse the port range. The format is either `<int>/<protocol>` or `<int>-<int>/<protocol>`.
    # e.g. `80/tcp` | `22/udp` | `4000-5000/tcp`
    regex = re.compile(r'^((\d+)|(\d+-\d+))/(tcp|udp)$')
    for port_range in host_ports:
        found = regex.findall(port_range.lower())
        if found:
            continue
        raise InvalidArgumentValueError(
            "--allowed-host-ports must be a space-separated list of port ranges in the format of <port-range>/<protocol>: '{}'".format(port_range)
        )


def validate_application_security_groups(namespace):
    is_nodepool_operation = False
    if hasattr((namespace), "nodepool_asg_ids"):
        is_nodepool_operation = True
        asg_ids = namespace.nodepool_asg_ids
        host_ports = namespace.nodepool_allowed_host_ports
    else:
        asg_ids = namespace.asg_ids
        host_ports = namespace.allowed_host_ports

    if not asg_ids:
        return

    if not host_ports:
        if is_nodepool_operation:
            raise ArgumentUsageError(
                '--nodepool-asg-ids must be used with --nodepool-allowed-host-ports'
            )
        raise ArgumentUsageError(
            '--asg-ids must be used with --allowed-host-ports'
        )

    from azure.mgmt.core.tools import is_valid_resource_id
    for asg in asg_ids:
        if not is_valid_resource_id(asg):
            raise InvalidArgumentValueError(asg + " is not a valid Azure resource ID.")


def validate_azure_service_mesh_revision(namespace):
    """Validates the user provided revision parameter for azure service mesh commands."""
    if namespace.revision is None:
        return
    revision = namespace.revision
    asm_revision_regex = re.compile(r'^asm-\d+-\d+$')
    found = asm_revision_regex.findall(revision)
    if not found:
        raise InvalidArgumentValueError(f"Revision {revision} is not supported by the service mesh add-on.")


def validate_disable_windows_outbound_nat(namespace):
    """Validates disable_windows_outbound_nat can only be used on Windows."""
    if namespace.disable_windows_outbound_nat:
        if hasattr(namespace, 'os_type') and str(namespace.os_type).lower() != "windows":
            raise ArgumentUsageError(
                '--disable-windows-outbound-nat can only be set for Windows nodepools')


def validate_message_of_the_day(namespace):
    """Validates message of the day can only be used on Linux."""
    if namespace.message_of_the_day is not None and namespace.message_of_the_day != "":
        if namespace.os_type is not None and namespace.os_type != "Linux":
            raise ArgumentUsageError(
                '--message-of-the-day can only be set for linux nodepools')


def validate_bootstrap_container_registry_resource_id(namespace):
    container_registry_resource_id = namespace.bootstrap_container_registry_resource_id
    if container_registry_resource_id is None or container_registry_resource_id == '':
        return
    from azure.mgmt.core.tools import is_valid_resource_id
    if not is_valid_resource_id(container_registry_resource_id):
        raise InvalidArgumentValueError("--bootstrap-container-registry-resource-id is not a valid Azure resource ID.")


def validate_custom_ca_trust_certificates(namespace):
    """Validates Custom CA Trust Certificates can only be used on Linux."""
    if namespace.custom_ca_trust_certificates is not None and namespace.custom_ca_trust_certificates != "":
        if hasattr(namespace, 'os_type') and namespace.os_type != "Linux":
            raise ArgumentUsageError(
                '--custom-ca-trust-certificates can only be set for linux nodepools')


def validate_gateway_prefix_size(namespace):
    """Validates the gateway prefix size."""
    if namespace.gateway_prefix_size is not None:
        if not hasattr(namespace, 'mode') or namespace.mode != CONST_NODEPOOL_MODE_GATEWAY:
            raise ArgumentUsageError("--gateway-prefix-size can only be set for Gateway-mode nodepools")
        if namespace.gateway_prefix_size < 28 or namespace.gateway_prefix_size > 31:
            raise InvalidArgumentValueError("--gateway-prefix-size must be in the range [28, 31]")


def validate_artifact_streaming(namespace):
    """Validates artifact streaming flags for mutual exclusivity and OS support."""
    enable_artifact_streaming = getattr(namespace, "enable_artifact_streaming", False)
    disable_artifact_streaming = getattr(namespace, "disable_artifact_streaming", False)

    if enable_artifact_streaming and disable_artifact_streaming:
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both --enable-artifact-streaming and --disable-artifact-streaming at the same time."
        )

    if hasattr(namespace, "os_type") and str(namespace.os_type).lower() == "windows":
        if enable_artifact_streaming:
            raise ArgumentUsageError('--enable-artifact-streaming can only be set for Linux nodepools')
        if disable_artifact_streaming:
            raise ArgumentUsageError('--disable-artifact-streaming can only be set for Linux nodepools')


def _reject_msi_auth_flag_with_azure_monitor_logs(namespace, explicit_values):
    """Reject --enable-msi-auth-for-monitoring alongside --enable-azure-monitor-logs.

    Onboarding through the Azure Monitor profile is managed identity only, so the auth flag has no
    meaning there. ``explicit_values`` differs by command because the flag's default does: it is
    ``True`` on create, where only an explicit ``false`` is distinguishable from the default, and
    ``None`` on update, where any value is explicit.
    """
    if not getattr(namespace, "enable_azure_monitor_logs", False):
        return
    if getattr(namespace, "enable_msi_auth_for_monitoring", None) in explicit_values:
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both '--enable-azure-monitor-logs' and "
            "'--enable-msi-auth-for-monitoring'. '--enable-azure-monitor-logs' onboards through "
            "the Azure Monitor profile, which always uses managed identity authentication."
        )


def validate_azure_monitor_logs_and_enable_addons(namespace):
    """Validate that enable_azure_monitor_logs and enable_addons don't conflict."""
    if getattr(namespace, "enable_azure_monitor_logs", False):
        enable_addons = getattr(namespace, "enable_addons", None)
        if enable_addons and "monitoring" in enable_addons:
            raise ArgumentUsageError(
                "Cannot specify both '--enable-azure-monitor-logs' and '--enable-addons monitoring'. "
                "Use either '--enable-azure-monitor-logs' or '--enable-addons monitoring'."
            )
    # On create the flag defaults to True, so only an explicit false is detectable here.
    _reject_msi_auth_flag_with_azure_monitor_logs(namespace, (False,))


def validate_azure_monitor_logs_enable_disable(namespace):
    """Validate that enable and disable azure monitor logs parameters don't conflict."""
    if (
        getattr(namespace, "enable_azure_monitor_logs", False) and
        getattr(namespace, "disable_azure_monitor_logs", False)
    ):
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both '--enable-azure-monitor-logs' and '--disable-azure-monitor-logs'. "
            "Use either '--enable-azure-monitor-logs' or '--disable-azure-monitor-logs'."
        )
    # On update the flag defaults to None, so any value is an explicit use.
    _reject_msi_auth_flag_with_azure_monitor_logs(namespace, (True, False))


def _specified_container_insights_setting_flags(namespace):
    """Return the AMP containerInsights tuning flags explicitly present on the command line."""
    flags = []
    if getattr(namespace, "syslog_port", None) is not None:
        flags.append("--syslog-port")
    if getattr(namespace, "enable_prometheus_metrics_scraping", False):
        flags.append("--enable-prometheus-metrics-scraping")
    if getattr(namespace, "disable_prometheus_metrics_scraping", False):
        flags.append("--disable-prometheus-metrics-scraping")
    return flags


def _validate_container_insights_settings_common(namespace):
    """Validations for the containerInsights tuning flags that do not depend on cluster state."""
    if (
        getattr(namespace, "enable_prometheus_metrics_scraping", False) and
        getattr(namespace, "disable_prometheus_metrics_scraping", False)
    ):
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both --enable-prometheus-metrics-scraping and "
            "--disable-prometheus-metrics-scraping at the same time."
        )

    syslog_port = getattr(namespace, "syslog_port", None)
    if syslog_port is not None and not 1 <= syslog_port <= 65535:
        raise InvalidArgumentValueError(
            f"--syslog-port must be a valid TCP port between 1 and 65535, got {syslog_port}."
        )

    flags = _specified_container_insights_setting_flags(namespace)
    if flags and getattr(namespace, "disable_azure_monitor_logs", False):
        raise ArgumentUsageError(
            f"{', '.join(flags)} cannot be specified with --disable-azure-monitor-logs."
        )


def validate_container_insights_settings_for_create(namespace):
    """Validate the containerInsights tuning flags for create operations."""
    _validate_container_insights_settings_common(namespace)

    flags = _specified_container_insights_setting_flags(namespace)
    if flags and not getattr(namespace, "enable_azure_monitor_logs", False):
        raise ArgumentUsageError(
            f"{', '.join(flags)} requires Azure Monitor logs to be enabled. "
            "Please add --enable-azure-monitor-logs to your command."
        )


def validate_container_insights_settings_for_update(namespace):
    """Validate the containerInsights tuning flags for update operations."""
    _validate_container_insights_settings_common(namespace)
    # Whether Azure Monitor logs is already enabled on the cluster is only visible once the
    # ManagedCluster has been fetched, so that dependency check is deferred to the decorator.


def validate_opentelemetry_ports(namespace):
    """Validate that the OpenTelemetry HTTP and gRPC ports are in range and all distinct."""
    ports = [
        ("--opentelemetry-metrics-port-http", getattr(namespace, "opentelemetry_metrics_port_http", None)),
        ("--opentelemetry-metrics-port-grpc", getattr(namespace, "opentelemetry_metrics_port_grpc", None)),
        ("--opentelemetry-logs-traces-port-http", getattr(namespace, "opentelemetry_logs_traces_port_http", None)),
        ("--opentelemetry-logs-traces-port-grpc", getattr(namespace, "opentelemetry_logs_traces_port_grpc", None)),
    ]

    for flag, port in ports:
        if port is not None and not 1 <= port <= 65535:
            raise ArgumentUsageError(
                f"OpenTelemetry port {flag} must be between 1 and 65535, got {port}."
            )

    # All specified OpenTelemetry ports (HTTP and gRPC, metrics and logs/traces) must be distinct
    specified = [(flag, port) for flag, port in ports if port is not None]
    for i, (flag_i, port_i) in enumerate(specified):
        for flag_j, port_j in specified[i + 1:]:
            if port_i == port_j:
                raise ArgumentUsageError(
                    "OpenTelemetry ports must all be different. "
                    f"{flag_i} and {flag_j} cannot both be set to {port_i}."
                )


def validate_opentelemetry_ports_not_disabled(namespace):
    """Reject OpenTelemetry port flags that target a receiver being disabled.

    The decorator's port getters enforce this too, but only after cleanup of the
    Azure Monitor collection resources has already run. Validating here fails the
    command before any destructive work happens.
    """
    metrics_disables = (
        ("--disable-azure-monitor-metrics", "disable_azure_monitor_metrics"),
        ("--disable-opentelemetry-metrics", "disable_opentelemetry_metrics"),
    )
    logs_traces_disables = (
        ("--disable-azure-monitor-logs", "disable_azure_monitor_logs"),
        ("--disable-opentelemetry-logs-traces", "disable_opentelemetry_logs_traces"),
    )
    ports = (
        ("--opentelemetry-metrics-port-http", "opentelemetry_metrics_port_http", metrics_disables),
        ("--opentelemetry-metrics-port-grpc", "opentelemetry_metrics_port_grpc", metrics_disables),
        ("--opentelemetry-logs-traces-port-http", "opentelemetry_logs_traces_port_http", logs_traces_disables),
        ("--opentelemetry-logs-traces-port-grpc", "opentelemetry_logs_traces_port_grpc", logs_traces_disables),
    )
    for port_flag, port_attr, disables in ports:
        if getattr(namespace, port_attr, None) is None:
            continue
        for disable_flag, disable_attr in disables:
            if getattr(namespace, disable_attr, False):
                raise InvalidArgumentValueError(
                    f"{port_flag} cannot be specified when {disable_flag} is used."
                )


def validate_opentelemetry_metrics_dependencies(namespace):
    """Validate OpenTelemetry metrics dependencies for create operations."""
    enable_otlp_metrics = getattr(namespace, "enable_opentelemetry_metrics", False)
    disable_otlp_metrics = getattr(namespace, "disable_opentelemetry_metrics", False)

    if enable_otlp_metrics and disable_otlp_metrics:
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both --enable-opentelemetry-metrics and --disable-opentelemetry-metrics "
            "at the same time."
        )

    # For create operations, require explicit Azure Monitor metrics enablement
    if enable_otlp_metrics and not getattr(namespace, "enable_azure_monitor_metrics", False):
        raise ArgumentUsageError(
            "OpenTelemetry metrics requires Azure Monitor metrics to be enabled. "
            "Please add --enable-azure-monitor-metrics to your command."
        )


def validate_opentelemetry_metrics_dependencies_for_update(namespace):
    """Validate OpenTelemetry metrics dependencies for update operations."""
    enable_otlp_metrics = getattr(namespace, "enable_opentelemetry_metrics", False)
    disable_otlp_metrics = getattr(namespace, "disable_opentelemetry_metrics", False)

    if enable_otlp_metrics and disable_otlp_metrics:
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both --enable-opentelemetry-metrics and --disable-opentelemetry-metrics "
            "at the same time."
        )
    # Whether Azure Monitor metrics is already enabled on the cluster is only visible once the
    # ManagedCluster has been fetched, so that dependency check is deferred to the decorator.


def validate_opentelemetry_logs_traces_dependencies(namespace):
    """Validate OpenTelemetry logs and traces dependencies for create operations."""
    enable_otlp_logs = getattr(namespace, "enable_opentelemetry_logs_traces", False)
    disable_otlp_logs = getattr(namespace, "disable_opentelemetry_logs_traces", False)

    if enable_otlp_logs and disable_otlp_logs:
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both --enable-opentelemetry-logs-traces and "
            "--disable-opentelemetry-logs-traces at the same time."
        )

    # For create operations, Azure Monitor logs must be enabled by the same command, either
    # through the Azure Monitor profile or the legacy monitoring addon.
    enable_addons = getattr(namespace, "enable_addons", None)
    azure_monitor_logs_enabled = (
        getattr(namespace, "enable_azure_monitor_logs", False) or
        (enable_addons and "monitoring" in enable_addons)
    )
    if enable_otlp_logs and not azure_monitor_logs_enabled:
        raise ArgumentUsageError(
            "OpenTelemetry logs and traces requires Azure Monitor logs to be enabled. "
            "Please add --enable-azure-monitor-logs to your command."
        )


def validate_opentelemetry_logs_traces_dependencies_for_update(namespace):
    """Validate OpenTelemetry logs and traces dependencies for update operations."""
    enable_otlp_logs = getattr(namespace, "enable_opentelemetry_logs_traces", False)
    disable_otlp_logs = getattr(namespace, "disable_opentelemetry_logs_traces", False)

    if enable_otlp_logs and disable_otlp_logs:
        raise MutuallyExclusiveArgumentError(
            "Cannot specify both --enable-opentelemetry-logs-traces and "
            "--disable-opentelemetry-logs-traces at the same time."
        )
    # Whether Azure Monitor logs is already enabled on the cluster is only visible once the
    # ManagedCluster has been fetched, so that dependency check is deferred to the decorator.


def validate_azure_monitor_and_opentelemetry_for_create(namespace):
    """Main validator for Azure Monitor and OpenTelemetry configurations for create operations."""
    validate_opentelemetry_ports(namespace)
    validate_opentelemetry_ports_not_disabled(namespace)
    validate_opentelemetry_metrics_dependencies(namespace)
    validate_opentelemetry_logs_traces_dependencies(namespace)


def validate_azure_monitor_and_opentelemetry_for_update(namespace):
    """Main validator for Azure Monitor and OpenTelemetry configurations for update operations."""
    validate_opentelemetry_ports(namespace)
    validate_opentelemetry_ports_not_disabled(namespace)
    validate_opentelemetry_metrics_dependencies_for_update(namespace)
    validate_opentelemetry_logs_traces_dependencies_for_update(namespace)
