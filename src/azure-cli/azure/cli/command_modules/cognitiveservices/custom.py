# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import re

from knack.log import get_logger
from azure.cli.core.util import sdk_no_wait
from azure.core.serialization import NULL

from azure.mgmt.cognitiveservices.models import Account as CognitiveServicesAccount, Sku, \
    VirtualNetworkRule, IpRule, NetworkRuleSet, NetworkRuleAction, \
    AccountProperties as CognitiveServicesAccountProperties, ApiProperties as CognitiveServicesAccountApiProperties, \
    Identity, ResourceIdentityType as IdentityType, UserAssignedIdentity, \
    ManagedClusterAgentHostingConfiguration, \
    Deployment, DeploymentModel, DeploymentScaleSettings, DeploymentProperties, \
    CommitmentPlan, CommitmentPlanProperties, CommitmentPeriod, CostControlConnections, \
    ConnectionPropertiesV2BasicResource, ConnectionUpdateContent, \
    Project, ProjectProperties, \
    RegenerateKeyParameters, \
    ManagedNetworkSettingsPropertiesBasicResource, ManagedNetworkSettingsProperties, \
    ManagedNetworkSettingsEx, \
    OutboundRuleBasicResource, FqdnOutboundRule, \
    PrivateEndpointOutboundRule, PrivateEndpointOutboundRuleDestination, \
    ServiceTagOutboundRule, ServiceTagOutboundRuleDestination, \
    Compute, ClusterComputeProperties, Pool
from azure.cli.command_modules.cognitiveservices._client_factory import (
    cf_accounts,
    cf_deleted_accounts,
    cf_resource_skus,
)
from azure.cli.core.azclierror import (
    AzureResponseError,
    BadRequestError,
    RequiredArgumentMissingError,
    InvalidArgumentValueError,
)
from azure.cli.command_modules.cognitiveservices._utils import load_connection_from_source, compose_identity, \
    _load_source_as_dict

logger = get_logger(__name__)


def regenerate_key(client, resource_group_name, account_name, key_name):
    """
    Regenerate a key for an Azure Cognitive Services account.
    """
    parameters = RegenerateKeyParameters(key_name=key_name)
    return client.regenerate_key(resource_group_name, account_name, parameters)


def list_resources(client, resource_group_name=None):
    """
    List all Azure Cognitive Services accounts.
    """
    if resource_group_name:
        return client.list_by_resource_group(resource_group_name)
    return client.list()


def _build_restore_identity(deleted_account, account_name):
    properties = getattr(deleted_account, "properties", None)
    configurations = getattr(properties, "agent_hosting_configurations", None) or ()
    if not any(getattr(cfg, "hosting_type", None) == "ManagedCluster" for cfg in configurations):
        return None

    deleted_identity = getattr(deleted_account, "identity", None)
    identity_type = getattr(deleted_identity, "type", None)
    existing_uamis = getattr(deleted_identity, "user_assigned_identities", None)
    if not identity_type or not existing_uamis:
        raise AzureResponseError(
            f"Cannot recover agent-hosted account '{account_name}' because the soft-deleted account "
            "response is missing user-assigned managed identity metadata."
        )

    return Identity(
        type=identity_type,
        user_assigned_identities={
            resource_id: UserAssignedIdentity()
            for resource_id in existing_uamis
        },
    )


def recover(cmd, client, location, resource_group_name, account_name):
    """
    Recover a deleted Azure Cognitive Services account.
    """
    from azure.core.exceptions import (
        HttpResponseError,
        ResourceNotFoundError as CoreResourceNotFoundError,
    )

    deleted_account = None
    try:
        deleted_account = cf_deleted_accounts(cmd.cli_ctx).get(
            location, resource_group_name, account_name
        )
    except CoreResourceNotFoundError:
        pass
    except HttpResponseError as ex:
        if ex.status_code != 403:
            raise
        logger.info(
            "Skipping deleted-account metadata check for '%s' due to insufficient permissions.",
            account_name,
        )

    properties = CognitiveServicesAccountProperties()
    properties.restore = True
    params = CognitiveServicesAccount(properties=properties)
    params.location = location
    if deleted_account is not None:
        params.identity = _build_restore_identity(deleted_account, account_name)

    return client.begin_create(resource_group_name, account_name, params)


def list_usages(client, resource_group_name, account_name):
    """
    List usages for Azure Cognitive Services account.
    """
    return client.list_usages(resource_group_name, account_name).value


def list_kinds(client):
    """
    List all valid kinds for Azure Cognitive Services account.

    :param client: the ResourceSkusOperations
    :return: a list
    """
    # The client should be ResourceSkusOperations, and list() should return a list of SKUs for all regions.
    # The sku will have "kind" and we use that to extract full list of kinds.
    kinds = {x.kind for x in client.list()}
    return sorted(list(kinds))


def list_skus(
    cmd, kind=None, location=None, resource_group_name=None, account_name=None
):
    """
    List skus for Azure Cognitive Services account.
    """
    if resource_group_name is not None or account_name is not None:
        logger.warning(
            "list-skus with an existing account has been deprecated and will be removed in a future release."
        )
        if resource_group_name is None:
            # account_name must not be None
            raise RequiredArgumentMissingError("--resource-group is required when --name is specified.")
        # keep the original behavior to avoid breaking changes
        return cf_accounts(cmd.cli_ctx).list_skus(resource_group_name, account_name)

    # in other cases, use kind and location to filter SKUs
    def _filter_sku(_sku):
        if kind is not None:
            if _sku.kind != kind:
                return False
        if location is not None:
            if location.lower() not in [x.lower() for x in _sku.locations]:
                return False
        return True

    return [x for x in cf_resource_skus(cmd.cli_ctx).list() if _filter_sku(x)]


def _is_valid_kind_change(current_kind, target_kind):
    valid_upgrades = {"AIServices": ["OpenAI"], "OpenAI": ["AIServices"]}
    return target_kind in valid_upgrades.get(current_kind, [])


def _kind_uses_project_management(kind):
    return kind in ["AIServices"]


def _build_agent_hosting_models(
    agent_hosting_cluster,
    agent_hosting_storage,
    agent_hosting_management_identity,
    agent_hosting_workload_identity,
):
    if agent_hosting_cluster is None:
        return None, None

    hosting_configuration = ManagedClusterAgentHostingConfiguration(
        name="default",
        hosting_management_identity_resource_id=agent_hosting_management_identity,
        workload_identity_resource_id=agent_hosting_workload_identity,
        cluster_resource_id=agent_hosting_cluster,
        storage_account_resource_id=agent_hosting_storage,
    )
    user_assigned_identities = {
        agent_hosting_management_identity: UserAssignedIdentity()
    }
    return [hosting_configuration], user_assigned_identities


def create(  # pylint: disable=too-many-locals
    cmd,
    client,
    resource_group_name,
    account_name,
    sku_name,
    kind,
    location,
    custom_domain=None,
    tags=None,
    api_properties=None,
    assign_identity=False,
    storage=None,
    encryption=None,
    allow_project_management=None,
    yes=None,
    agent_hosting_cluster=None,
    agent_hosting_storage=None,
    agent_hosting_management_identity=None,
    agent_hosting_workload_identity=None,
):  # pylint: disable=unused-argument
    """
    Create an Azure Cognitive Services account.
    """

    sku = Sku(name=sku_name)

    if _kind_uses_project_management(kind) and allow_project_management is None:
        allow_project_management = True

    properties = CognitiveServicesAccountProperties()
    if api_properties is not None:
        api_properties = CognitiveServicesAccountApiProperties._deserialize(  # pylint: disable=protected-access
            api_properties, []
        )
        properties.api_properties = api_properties
    if custom_domain:
        properties.custom_sub_domain_name = custom_domain

    if storage is not None:
        properties.user_owned_storage = json.loads(storage)

    if encryption is not None:
        properties.encryption = json.loads(encryption)

    from ._agent_hosting import prepare_agent_hosting
    from ._agent_hosting_preflight import validate_resource_ids
    validate_resource_ids(
        cluster=agent_hosting_cluster, storage=agent_hosting_storage,
        management_identity=agent_hosting_management_identity,
        workload_identity=agent_hosting_workload_identity)
    if agent_hosting_cluster is not None:
        resolved = prepare_agent_hosting(
            cmd, resource_group_name, account_name, location, tags,
            kind=kind, custom_domain=custom_domain,
            cluster=agent_hosting_cluster, storage=agent_hosting_storage,
            management_identity=agent_hosting_management_identity,
            workload_identity=agent_hosting_workload_identity)
        agent_hosting_storage = resolved['storage']
        agent_hosting_management_identity = resolved['management_identity']
        agent_hosting_workload_identity = resolved['workload_identity']

    hosting_configurations, user_assigned_identities = _build_agent_hosting_models(
        agent_hosting_cluster,
        agent_hosting_storage,
        agent_hosting_management_identity,
        agent_hosting_workload_identity,
    )
    if hosting_configurations is not None:
        properties.agent_hosting_configurations = hosting_configurations

    properties.allow_project_management = allow_project_management
    params = CognitiveServicesAccount(sku=sku, kind=kind, location=location,
                                      properties=properties, tags=tags)
    has_system_identity = bool(assign_identity or allow_project_management)
    if has_system_identity or user_assigned_identities:
        if has_system_identity and user_assigned_identities:
            identity_type = IdentityType.SYSTEM_ASSIGNED_USER_ASSIGNED
        elif user_assigned_identities:
            identity_type = IdentityType.USER_ASSIGNED
        else:
            identity_type = IdentityType.SYSTEM_ASSIGNED
        params.identity = Identity(
            type=identity_type,
            user_assigned_identities=user_assigned_identities,
        )

    return client.begin_create(resource_group_name, account_name, params)


def _validate_account_connection_id(connection_id, resource_group_name, account_name, option_name):
    """
    Ensure connection_id is the resource ID of a connection on the given account.
    """
    from azure.mgmt.core.tools import is_valid_resource_id, parse_resource_id

    expected_format = (
        '/subscriptions/{subscriptionId}/resourceGroups/{resourceGroupName}/providers/'
        'Microsoft.CognitiveServices/accounts/{accountName}/connections/{connectionName}'
    )
    if not is_valid_resource_id(connection_id):
        raise InvalidArgumentValueError(
            f'{option_name} must be a connection resource ID in the format {expected_format}, or null.'
        )

    parts = parse_resource_id(connection_id)
    is_account_connection = (
        parts.get('namespace', '').lower() == 'microsoft.cognitiveservices' and
        parts.get('type', '').lower() == 'accounts' and
        parts.get('last_child_num') == 1 and
        parts.get('child_type_1', '').lower() == 'connections'
    )
    if not is_account_connection:
        raise InvalidArgumentValueError(
            f'{option_name} must be the resource ID of a connection on a Cognitive Services account, '
            f'in the format {expected_format}. Do not pass the Application Insights component ID.'
        )

    is_same_account = (
        parts.get('name', '').lower() == account_name.lower() and
        parts.get('resource_group', '').lower() == resource_group_name.lower()
    )
    if not is_same_account:
        raise InvalidArgumentValueError(
            f"{option_name} must reference a connection on account '{account_name}' "
            f"in resource group '{resource_group_name}'."
        )


def update(
    client,
    resource_group_name,
    account_name,
    sku_name=None,
    custom_domain=None,
    tags=None,
    api_properties=None,
    storage=None,
    encryption=None,
    allow_project_management=None,
    kind=None,
    cost_control_app_insights_connection=None,
):
    """
    Update an Azure Cognitive Services account.
    """
    if cost_control_app_insights_connection not in (None, 'null'):
        _validate_account_connection_id(
            cost_control_app_insights_connection, resource_group_name, account_name,
            '--cost-control-app-insights-connection'
        )

    sa = None
    if sku_name is None:
        sa = client.get(resource_group_name, account_name)
        sku_name = sa.sku.name

    sku = Sku(name=sku_name)

    properties = CognitiveServicesAccountProperties()
    if api_properties is not None:
        api_properties = CognitiveServicesAccountApiProperties._deserialize(  # pylint: disable=protected-access
            api_properties, []
        )
        properties.api_properties = api_properties
    if custom_domain:
        properties.custom_sub_domain_name = custom_domain
    if allow_project_management is not None:
        properties.allow_project_management = allow_project_management
    if storage is not None:
        properties.user_owned_storage = json.loads(storage)
    if encryption is not None:
        properties.encryption = json.loads(encryption)
    if cost_control_app_insights_connection is not None:
        if cost_control_app_insights_connection == 'null':
            # Clear only this field so other cost-control connection properties are preserved.
            app_insights_connection_id = NULL
        else:
            app_insights_connection_id = cost_control_app_insights_connection
        properties.cost_control_connections = CostControlConnections(
            app_insights_connection_id=app_insights_connection_id
        )

    if kind is not None:
        if sa is None:
            sa = client.get(resource_group_name, account_name)
        if kind != sa.kind and not _is_valid_kind_change(sa.kind, kind):
            raise BadRequestError("Changing the account kind from '{}' to '{}' is not supported.".format(sa.kind, kind))
        if _kind_uses_project_management(kind) and allow_project_management is None:
            properties.allow_project_management = True

    params = CognitiveServicesAccount(kind=kind, sku=sku, properties=properties, tags=tags)

    return client.begin_update(resource_group_name, account_name, params)


def default_network_acls():
    rules = NetworkRuleSet()
    rules.default_action = NetworkRuleAction.deny
    rules.ip_rules = []
    rules.virtual_network_rules = []
    return rules


def list_network_rules(client, resource_group_name, account_name):
    """
    List network rules for Azure Cognitive Services account.
    """
    sa = client.get(resource_group_name, account_name)
    rules = sa.properties.network_acls
    if rules is None:
        rules = default_network_acls()
    return rules


def add_network_rule(
    client,
    resource_group_name,
    account_name,
    subnet=None,
    vnet_name=None,
    ip_address=None,
):  # pylint: disable=unused-argument
    """
    Add a network rule for Azure Cognitive Services account.
    """
    sa = client.get(resource_group_name, account_name)
    rules = sa.properties.network_acls
    if rules is None:
        rules = default_network_acls()

    if subnet:
        from azure.mgmt.core.tools import is_valid_resource_id

        if not is_valid_resource_id(subnet):
            raise InvalidArgumentValueError(
                f"Expected fully qualified resource ID: got '{subnet}'"
            )

        if not rules.virtual_network_rules:
            rules.virtual_network_rules = []
        rules.virtual_network_rules.append(
            VirtualNetworkRule(id=subnet, ignore_missing_vnet_service_endpoint=True)
        )
    if ip_address:
        if not rules.ip_rules:
            rules.ip_rules = []
        rules.ip_rules.append(IpRule(value=ip_address))

    properties = CognitiveServicesAccountProperties()
    properties.network_acls = rules
    params = CognitiveServicesAccount(properties=properties)

    return client.begin_update(resource_group_name, account_name, params)


def remove_network_rule(
    client,
    resource_group_name,
    account_name,
    ip_address=None,
    subnet=None,
    vnet_name=None,
):  # pylint: disable=unused-argument
    """
    Remove a network rule for Azure Cognitive Services account.
    """
    sa = client.get(resource_group_name, account_name)
    rules = sa.properties.network_acls
    if rules is None:
        # nothing to update, but return the object
        return client.update(resource_group_name, account_name)

    if subnet:
        rules.virtual_network_rules = [
            x for x in rules.virtual_network_rules if not x.id.endswith(subnet)
        ]
    if ip_address:
        rules.ip_rules = [x for x in rules.ip_rules if x.value != ip_address]

    properties = CognitiveServicesAccountProperties()
    properties.network_acls = rules
    params = CognitiveServicesAccount(properties=properties)

    return client.begin_update(resource_group_name, account_name, params)


def identity_assign(client, resource_group_name, account_name):
    """
    Assign the identity for Azure Cognitive Services account.
    """
    params = CognitiveServicesAccount()
    params.identity = Identity(type=IdentityType.SYSTEM_ASSIGNED)
    sa = client.begin_update(resource_group_name, account_name, params).result()
    return sa.identity if sa.identity else {}


def identity_remove(client, resource_group_name, account_name):
    """
    Remove the identity for Azure Cognitive Services account.
    """
    params = CognitiveServicesAccount()
    params.identity = Identity(type=IdentityType.NONE)
    return client.begin_update(resource_group_name, account_name, params)


def identity_show(client, resource_group_name, account_name):
    """
    Show the identity for Azure Cognitive Services account.
    """
    sa = client.get(resource_group_name, account_name)
    return sa.identity if sa.identity else {}


def deployment_begin_create_or_update(
        client, resource_group_name, account_name, deployment_name,
        model_format, model_name, model_version, model_source=None,
        sku_name=None, sku_capacity=None,
        scale_settings_scale_type=None, scale_settings_capacity=None,
        spillover_deployment_name=None,
        organization_name=None, industry=None, country=None):
    """
    Create a deployment for Azure Cognitive Services account.
    """
    provider_data = None
    provider_arguments = {
        '--organization-name': organization_name,
        '--industry': industry,
        '--country': country,
    }
    if model_format.lower() == 'anthropic' or any(value is not None for value in provider_arguments.values()):
        for option, value in provider_arguments.items():
            if value is None:
                raise RequiredArgumentMissingError(
                    f"Specify {option} together with --organization-name, --industry, and --country.")
            if not value.strip():
                raise InvalidArgumentValueError(f"{option} must not be empty or whitespace.")

        country_code = country.strip()
        if not re.fullmatch(r'[A-Za-z]{2}', country_code):
            raise InvalidArgumentValueError(
                "--country must be a two-letter ISO 3166-1 alpha-2 country code, such as 'US'.")
        provider_data = {
            'organizationName': organization_name,
            'industry': industry,
            'countryCode': country_code.upper(),
        }

    dpy = Deployment()
    dpy.properties = DeploymentProperties()
    if provider_data is not None:
        # The SDK has no typed property for this field yet; its mapping interface preserves it on the wire.
        dpy.properties['modelProviderData'] = provider_data
    dpy.properties.model = DeploymentModel()
    dpy.properties.model.format = model_format
    dpy.properties.model.name = model_name
    dpy.properties.model.version = model_version
    if model_source is not None:
        dpy.properties.model.source = model_source
    if sku_name is not None:
        dpy.sku = Sku(name=sku_name)
        dpy.sku.capacity = sku_capacity
    if scale_settings_scale_type is not None:
        dpy.properties.scale_settings = DeploymentScaleSettings()
        dpy.properties.scale_settings.scale_type = scale_settings_scale_type
        dpy.properties.scale_settings.capacity = scale_settings_capacity
    if spillover_deployment_name is not None:
        dpy.properties.spillover_deployment_name = spillover_deployment_name
    return client.begin_create_or_update(resource_group_name, account_name, deployment_name, dpy, polling=False)


def managed_compute_deployment_create(
        client, resource_group_name, account_name, deployment_name,
        model, deployment_template=None, accelerator_type=None,
        version_upgrade_option=None,
        sku_name=None, sku_capacity=None, tags=None):
    """
    Create a managed compute deployment for Azure Cognitive Services account.
    """
    from azure.mgmt.cognitiveservices.models import ManagedComputeDeployment, ManagedComputeDeploymentProperties
    properties = ManagedComputeDeploymentProperties(
        model=model,
        deployment_template=deployment_template,
        accelerator_type=accelerator_type,
        version_upgrade_option=version_upgrade_option,
    )
    deployment = ManagedComputeDeployment(properties=properties)
    if sku_name is not None:
        deployment.sku = Sku(name=sku_name, capacity=sku_capacity)
    if tags is not None:
        deployment.tags = tags
    return client.begin_create_or_update(
        resource_group_name, account_name, deployment_name, deployment)


def managed_compute_deployment_update(
        client, resource_group_name, account_name, deployment_name,
        sku_name=None, sku_capacity=None, tags=None):
    """
    Update a managed compute deployment for Azure Cognitive Services account.
    Only SKU (name/capacity) and tags can be updated.
    """
    from azure.mgmt.cognitiveservices.models import PatchResourceSku
    patch = PatchResourceSku()
    if sku_name is not None or sku_capacity is not None:
        patch.sku = Sku(name=sku_name, capacity=sku_capacity)
    if tags is not None:
        patch.tags = tags
    return client.begin_update(
        resource_group_name, account_name, deployment_name, patch)


def managed_compute_deployment_show(client, resource_group_name, account_name, deployment_name):
    """
    Show a managed compute deployment for Azure Cognitive Services account.
    """
    return client.get(resource_group_name, account_name, deployment_name)


def managed_compute_deployment_list(client, resource_group_name, account_name):
    """
    List managed compute deployments for Azure Cognitive Services account.
    """
    return client.list(resource_group_name, account_name)


def managed_compute_deployment_delete(client, resource_group_name, account_name, deployment_name):
    """
    Delete a managed compute deployment from Azure Cognitive Services account.
    """
    return client.begin_delete(resource_group_name, account_name, deployment_name)


def adapter_deployment_create(
        client, resource_group_name, account_name, adapter_deployment_name,
        source_model_id, target_deployment_name):
    """
    Create (or replace / re-target) a LoRA adapter deployment attached to a managed compute deployment.
    """
    from azure.mgmt.cognitiveservices.models import AdapterDeployment, AdapterDeploymentProperties
    properties = AdapterDeploymentProperties(
        source_model_id=source_model_id,
        target_deployment_name=target_deployment_name,
    )
    adapter_deployment = AdapterDeployment(properties=properties)
    return client.begin_create_or_update(
        resource_group_name, account_name, adapter_deployment_name, adapter_deployment)


def adapter_deployment_show(client, resource_group_name, account_name, adapter_deployment_name):
    """
    Show an adapter deployment for Azure Cognitive Services account.
    """
    return client.get(resource_group_name, account_name, adapter_deployment_name)


def adapter_deployment_list(client, resource_group_name, account_name):
    """
    List adapter deployments for Azure Cognitive Services account.
    """
    return client.list(resource_group_name, account_name)


def adapter_deployment_delete(client, resource_group_name, account_name, adapter_deployment_name):
    """
    Delete an adapter deployment from Azure Cognitive Services account.
    """
    return client.begin_delete(resource_group_name, account_name, adapter_deployment_name)


def commitment_plan_create_or_update(
    client,
    resource_group_name,
    account_name,
    commitment_plan_name,
    hosting_model,
    plan_type,
    auto_renew,
    current_tier=None,
    current_count=None,
    next_tier=None,
    next_count=None,
):
    """
    Create a commitment plan for Azure Cognitive Services account.
    """
    plan = CommitmentPlan()
    plan.properties = CommitmentPlanProperties()
    plan.properties.hosting_model = hosting_model
    plan.properties.plan_type = plan_type
    if current_tier is not None or current_count is not None:
        plan.properties.current = CommitmentPeriod()
        plan.properties.current.tier = current_tier
        plan.properties.current.count = current_count
    if next_tier is not None or next_count is not None:
        plan.properties.next = CommitmentPeriod()
        plan.properties.next.tier = next_tier
        plan.properties.next.count = next_count
    plan.properties.auto_renew = auto_renew
    return client.create_or_update(
        resource_group_name, account_name, commitment_plan_name, plan
    )


# --------------------------------------------------------------------------------------------
# Managed Network commands
# --------------------------------------------------------------------------------------------


_ISOLATION_MODE_MAP = {
    'allow_internet_outbound': 'AllowInternetOutbound',
    'allow_only_approved_outbound': 'AllowOnlyApprovedOutbound',
}


def managed_network_create(
    client,
    resource_group_name,
    account_name,
    managed_network,
    managed_network_name='default',
    firewall_sku=None,
):
    """
    Create a managed network for an Azure Cognitive Services account.
    """
    isolation_mode = _ISOLATION_MODE_MAP.get(managed_network, managed_network)
    managed_network_settings = ManagedNetworkSettingsEx(
        isolation_mode=isolation_mode,
        firewall_sku=firewall_sku,
    )
    properties = ManagedNetworkSettingsProperties(managed_network=managed_network_settings)
    body = ManagedNetworkSettingsPropertiesBasicResource(properties=properties)
    return client.begin_put(resource_group_name, account_name, managed_network_name, body)


def managed_network_update(
    client,
    resource_group_name,
    account_name,
    managed_network_name='default',
    managed_network=None,
    firewall_sku=None,
):
    """
    Update managed network settings for an Azure Cognitive Services account.
    """
    isolation_mode = _ISOLATION_MODE_MAP.get(managed_network, managed_network) if managed_network else None
    managed_network_settings = ManagedNetworkSettingsEx(
        isolation_mode=isolation_mode,
        firewall_sku=firewall_sku,
    )
    properties = ManagedNetworkSettingsProperties(managed_network=managed_network_settings)
    body = ManagedNetworkSettingsPropertiesBasicResource(properties=properties)
    return client.begin_patch(resource_group_name, account_name, managed_network_name, body)


def managed_network_provision(
    client,
    resource_group_name,
    account_name,
    managed_network_name='default',
):
    """
    Provision the managed network for an Azure Cognitive Services account.
    """
    # Pass body as pre-serialized bytes to work around an issue where empty dict {}
    # is falsy in Python, causing content_type to be set to None while body is still serialized.
    return client.begin_provision_managed_network(resource_group_name, account_name, managed_network_name, body=b'{}')


def managed_network_show(
    client,
    resource_group_name,
    account_name,
    managed_network_name='default',
):
    """
    Show managed network settings for an Azure Cognitive Services account.
    """
    return client.get(resource_group_name, account_name, managed_network_name)


# --------------------------------------------------------------------------------------------
# Outbound Rule commands
# --------------------------------------------------------------------------------------------


_RULE_TYPE_MAP = {
    'fqdn': 'FQDN',
    'privateendpoint': 'PrivateEndpoint',
    'servicetag': 'ServiceTag',
}


def _build_outbound_rule(rule_type, category=None, destination=None, subresource_target=None):
    """Build an outbound rule SDK model object based on rule type."""
    normalized_type = _RULE_TYPE_MAP.get(rule_type.lower(), rule_type)

    if normalized_type == 'FQDN':
        return FqdnOutboundRule(
            category=category,
            destination=destination
        )
    if normalized_type == 'PrivateEndpoint':
        # PrivateEndpoint requires a structured destination object
        if isinstance(destination, PrivateEndpointOutboundRuleDestination):
            dest_obj = destination
        elif isinstance(destination, dict):
            dest_obj = PrivateEndpointOutboundRuleDestination(**destination)
        elif isinstance(destination, str):
            try:
                dest_dict = json.loads(destination)
                dest_obj = PrivateEndpointOutboundRuleDestination(**dest_dict)
            except (json.JSONDecodeError, TypeError):
                dest_obj = PrivateEndpointOutboundRuleDestination(
                    service_resource_id=destination,
                    subresource_target=subresource_target
                )
        else:
            dest_obj = PrivateEndpointOutboundRuleDestination(
                service_resource_id=destination,
                subresource_target=subresource_target
            )
        return PrivateEndpointOutboundRule(
            category=category,
            destination=dest_obj
        )
    if normalized_type == 'ServiceTag':
        # ServiceTag requires a structured destination object with serviceTag field
        # Map camelCase keys (from JSON examples) to snake_case (SDK model kwargs)
        _service_tag_key_map = {
            'serviceTag': 'service_tag',
            'portRanges': 'port_ranges',
        }

        def _normalize_service_tag_keys(d):
            return {_service_tag_key_map.get(k, k): v for k, v in d.items()}

        if isinstance(destination, ServiceTagOutboundRuleDestination):
            dest_obj = destination
        elif isinstance(destination, dict):
            dest_obj = ServiceTagOutboundRuleDestination(**_normalize_service_tag_keys(destination))
        elif isinstance(destination, str):
            try:
                dest_dict = json.loads(destination)
                dest_obj = ServiceTagOutboundRuleDestination(**_normalize_service_tag_keys(dest_dict))
            except (json.JSONDecodeError, TypeError):
                dest_obj = ServiceTagOutboundRuleDestination(
                    service_tag=destination,
                    protocol='TCP',
                    port_ranges='443'
                )
        else:
            dest_obj = ServiceTagOutboundRuleDestination(
                service_tag=destination,
                protocol='TCP',
                port_ranges='443'
            )
        return ServiceTagOutboundRule(
            category=category,
            destination=dest_obj
        )
    raise InvalidArgumentValueError(
        f"Unknown rule type: {rule_type}. Must be one of: fqdn, privateendpoint, servicetag")


def outbound_rule_set(
    client,
    resource_group_name,
    account_name,
    rule_name,
    rule_type,
    managed_network_name='default',
    category=None,
    destination=None,
    subresource_target=None,
):
    """
    Create or update a single outbound rule for the managed network.
    """
    rule = _build_outbound_rule(rule_type, category=category, destination=destination,
                                subresource_target=subresource_target)
    body = OutboundRuleBasicResource(properties=rule)
    return client.begin_create_or_update(
        resource_group_name, account_name, managed_network_name, rule_name, body)


def outbound_rule_remove(
    client,
    resource_group_name,
    account_name,
    rule_name,
    managed_network_name='default',
):
    """
    Delete an outbound rule. Handles 404 during LRO polling when the resource
    is already gone before the poller checks status.
    """
    from azure.core.exceptions import HttpResponseError
    poller = client.begin_delete(
        resource_group_name, account_name, managed_network_name, rule_name)
    try:
        return poller.result()
    except HttpResponseError as ex:
        if ex.status_code == 404:
            return None
        raise


def outbound_rule_bulk_set(
    client,
    resource_group_name,
    account_name,
    file,
    managed_network_name='default',
):
    """
    Bulk create or update outbound rules from a YAML/JSON file.
    Uses individual set calls for each rule.
    """
    rules_dict = _load_source_as_dict(file)

    # Build the outbound rules list from file content
    outbound_rules = {}
    rules_data = rules_dict.get('rules', rules_dict)
    if isinstance(rules_data, dict):
        for name, rule_data in rules_data.items():
            rt = rule_data.get('type', 'FQDN')
            cat = rule_data.get('category', None)
            dest = rule_data.get('destination', None)
            subresource = rule_data.get('subresourceTarget', None)
            outbound_rules[name] = _build_outbound_rule(
                rt, category=cat, destination=dest, subresource_target=subresource)
    elif isinstance(rules_data, list):
        for rule_data in rules_data:
            name = rule_data.get('name')
            if not name:
                raise InvalidArgumentValueError(
                    "Each rule in the list must have a 'name' field.")
            rt = rule_data.get('type', 'FQDN')
            cat = rule_data.get('category', None)
            dest = rule_data.get('destination', None)
            subresource = rule_data.get('subresourceTarget', None)
            outbound_rules[name] = _build_outbound_rule(rt, category=cat, destination=dest,
                                                        subresource_target=subresource)

    # Create each rule individually
    results = []
    for rule_name, rule in outbound_rules.items():
        body = OutboundRuleBasicResource(properties=rule)
        poller = client.begin_create_or_update(
            resource_group_name, account_name, managed_network_name, rule_name, body)
        results.append(poller.result())
    return results


def project_create(
        client,
        resource_group_name,
        account_name,
        project_name,
        location,
        assign_identity=False,
        user_assigned_identity=None,
        description=None,
        display_name=None,
        no_wait=False,
):
    """
    Create a project for Azure Cognitive Services account.
    """
    project = Project(properties=ProjectProperties(display_name=display_name, description=description))
    project.location = location
    if user_assigned_identity is None:
        assign_identity = True
    project.identity = compose_identity(system_assigned=assign_identity, user_assigned_identity=user_assigned_identity)
    from azure.core.exceptions import HttpResponseError
    # azure-mgmt-cognitiveservices 15.0.0b6 accepted 201; 15.1.0b1 only accepts 200/202 and rejects 201.
    # Handle that exception until the service is fixed to return 202 instead of 201.
    try:
        return client.begin_create(resource_group_name, account_name, project_name, project, polling=no_wait)
    except HttpResponseError as ex:
        if ex.response is not None and ex.response.status_code == 201:
            return Project(ex.response.json())
        raise


def project_update(
    client,
    resource_group_name,
    account_name,
    project_name,
    description=None,
    display_name=None,
):
    """
    Update a project for Azure Cognitive Services account.
    """
    project_props = ProjectProperties()
    if description is not None:
        project_props.description = description
    if display_name is not None:
        project_props.display_name = display_name
    project = Project(properties=project_props)
    return client.begin_update(resource_group_name, account_name, project_name, project)


def project_delete(client, resource_group_name, account_name, project_name):
    """Delete a project. Works around SDK rejecting 200 OK (only accepts 202/204)."""
    from azure.core.exceptions import HttpResponseError
    try:
        return client.begin_delete(resource_group_name, account_name, project_name)
    except HttpResponseError as ex:
        if ex.response and ex.response.status_code == 200:
            return None
        raise


def account_connection_create(
    client,
    resource_group_name,
    account_name,
    connection_name,
    file,
):
    """
    Create a connection for Azure Cognitive Services account.
    """
    account_connection_properties = load_connection_from_source(source=file)
    account_connection = ConnectionPropertiesV2BasicResource(properties=account_connection_properties)

    return client.create(
        resource_group_name,
        account_name,
        connection_name,
        account_connection)


# This function is intended to be used with the 'generic_update_command' per
# https://github.com/Azure/azure-cli/blob/0b06b4f295766bcadaebdb7cf8fc05c7d6c9a5a8/doc/authoring_command_modules/authoring_commands.md#generic-update-commands
def account_connection_update(
    instance,
):
    """
    Update a connection for Azure Cognitive Services account.
    """
    account_connection = ConnectionUpdateContent(properties=instance.properties)
    return account_connection


def project_connection_create(
    client,
    resource_group_name,
    account_name,
    project_name,
    connection_name,
    file,
):
    """
    Create a connection for Azure Cognitive Services account.
    """
    project_connection_properties = load_connection_from_source(source=file)
    project_connection = ConnectionPropertiesV2BasicResource(properties=project_connection_properties)
    return client.create(
        resource_group_name,
        account_name,
        project_name,
        connection_name,
        project_connection)


# This function is intended to be used with the 'generic_update_command' per
# https://github.com/Azure/azure-cli/blob/0b06b4f295766bcadaebdb7cf8fc05c7d6c9a5a8/doc/authoring_command_modules/authoring_commands.md#generic-update-commands
def project_connection_update(
    instance,
):
    """
    Update a connection for Azure Cognitive Services account.
    """
    project_connection = ConnectionUpdateContent(properties=instance.properties)
    return project_connection


def compute_begin_create_or_update(
        client, resource_group_name, account_name, compute_name,
        location, pool_name, instance_type, node_count,
        vm_priority=None, no_wait=False):
    """
    Create a compute resource for Azure Cognitive Services account.
    """
    properties = ClusterComputeProperties(
        location=location,
        pools=[
            Pool(
                name=pool_name,
                instance_type=instance_type,
                node_count=node_count,
                vm_priority=vm_priority,
            )
        ],
    )
    resource = Compute(properties=properties)
    return sdk_no_wait(
        no_wait,
        client.begin_create_or_update,
        resource_group_name=resource_group_name,
        account_name=account_name,
        compute_name=compute_name,
        resource=resource,
    )


def compute_list(client, resource_group_name, account_name):
    return client.list(resource_group_name, account_name)


def compute_show(client, resource_group_name, account_name, compute_name):
    return client.get(resource_group_name, account_name, compute_name)


def compute_delete(client, resource_group_name, account_name, compute_name, no_wait=False):
    return sdk_no_wait(
        no_wait,
        client.begin_delete,
        resource_group_name, account_name, compute_name,
    )
