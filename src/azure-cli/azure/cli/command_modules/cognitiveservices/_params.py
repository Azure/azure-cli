# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import re
from knack.arguments import CLIArgumentType
from knack.log import get_logger

from azure.cli.core.commands.parameters import (
    tags_type,
    get_enum_type,
    get_three_state_flag,
    resource_group_name_type,
    get_resource_name_completion_list,
    get_location_type,
)
from azure.cli.core.util import shell_safe_json_parse, CLIError

from azure.cli.core.commands.validators import get_default_location_from_resource_group, validate_tag
from azure.cli.core.decorators import Completer

from azure.cli.command_modules.cognitiveservices._client_factory import cf_resource_skus

from azure.mgmt.cognitiveservices.models import (
    KeyName,
    DeploymentScaleType,
    HostingModel,
    VmPriority,
)

logger = get_logger(__name__)
name_arg_type = CLIArgumentType(options_list=["--name", "-n"], metavar="NAME")


def extract_key_values_pairs(api_properties):
    api_properties_dict = {}
    for item in api_properties:
        api_properties_dict.update(validate_tag(item))
    return api_properties_dict


def validate_api_properties(ns):
    """Extracts JSON format or 'a=b c=d' format as api properties"""
    api_properties = ns.api_properties

    if api_properties is None:
        return

    if len(api_properties) > 1:
        ns.api_properties = extract_key_values_pairs(api_properties)
    else:
        string = api_properties[0]
        try:
            ns.api_properties = shell_safe_json_parse(string)
            return
        except CLIError:
            result = extract_key_values_pairs([string])
            if _is_suspected_json(string):
                logger.warning(
                    "Api properties looks like a JSON format but not valid, interpreted as key=value pairs:"
                    " %s",
                    str(result),
                )
            ns.api_properties = result
            return


def _is_suspected_json(string):
    """If the string looks like a JSON"""
    if string.startswith("{") or string.startswith("'{") or string.startswith('"{'):
        return True
    if string.startswith("[") or string.startswith("'[") or string.startswith('"['):
        return True
    if re.match(r"^['\"\s]*{.+}|\[.+\]['\"\s]*$", string):
        return True

    return False


api_properties_type = CLIArgumentType(
    validator=validate_api_properties,
    help="Api properties in JSON format or a=b c=d format. Some cognitive services (i.e. QnA Maker) "
    "require extra api properties to create the account.",
    nargs="*",
)


def _sku_filter(cmd, namespace):
    """
    Get a list of ResourceSku and filter by existing conditions: 'kind', 'location' and 'sku_name'
    """
    kind = getattr(namespace, "kind", None)
    location = getattr(namespace, "location", None)
    sku_name = getattr(namespace, "sku_name", None)

    def _filter_sku(_sku):
        if sku_name is not None:
            if _sku.name != sku_name:
                return False
        if kind is not None:
            if _sku.kind != kind:
                return False
        if location is not None:
            if location.lower() not in [x.lower() for x in _sku.locations]:
                return False
        return True

    return [x for x in cf_resource_skus(cmd.cli_ctx).list() if _filter_sku(x)]


def _validate_subnet(cmd, namespace):
    from azure.mgmt.core.tools import resource_id, is_valid_resource_id
    from azure.cli.core.commands.client_factory import get_subscription_id

    subnet = namespace.subnet
    subnet_is_id = is_valid_resource_id(subnet)
    vnet = namespace.vnet_name

    if (subnet_is_id and not vnet) or (not subnet and not vnet):
        return
    if subnet and not subnet_is_id and vnet:
        namespace.subnet = resource_id(
            subscription=get_subscription_id(cmd.cli_ctx),
            resource_group=namespace.resource_group_name,
            namespace="Microsoft.Network",
            type="virtualNetworks",
            name=vnet,
            child_type_1="subnets",
            child_name_1=subnet,
        )


def _validate_user_assigned_identity(cmd, namespace):
    from azure.mgmt.core.tools import resource_id, is_valid_resource_id
    from azure.cli.core.commands.client_factory import get_subscription_id
    if namespace.user_assigned_identity:
        identity = namespace.user_assigned_identity
        if not is_valid_resource_id(identity):
            namespace.user_assigned_identity = resource_id(
                subscription=get_subscription_id(cmd.cli_ctx),
                resource_group=namespace.resource_group_name,
                namespace='Microsoft.ManagedIdentity',
                type='userAssignedIdentities',
                name=identity)


@Completer
def sku_name_completer(
    cmd, prefix, namespace, **kwargs
):  # pylint: disable=unused-argument
    names = {x.name for x in _sku_filter(cmd, namespace)}
    # TODO: For deployment
    return sorted(list(names))


@Completer
def kind_completer(cmd, prefix, namespace, **kwargs):  # pylint: disable=unused-argument
    kinds = {x.kind for x in _sku_filter(cmd, namespace)}
    return sorted(list(kinds))


@Completer
def location_completer(
    cmd, prefix, namespace, **kwargs
):  # pylint: disable=unused-argument
    names = {location for x in _sku_filter(cmd, namespace) for location in x.locations}
    return [x.lower() for x in sorted(list(names))]


def load_arguments(self, _):
    with self.argument_context("cognitiveservices") as c:
        c.argument(
            "account_name",
            arg_type=name_arg_type,
            help="cognitive service account name",
            completer=get_resource_name_completion_list(
                "Microsoft.CognitiveServices/accounts"
            ),
        )
        c.argument(
            "location",
            arg_type=get_location_type(self.cli_ctx),
            completer=location_completer,
        )
        c.argument("resource_group_name", arg_type=resource_group_name_type)
        c.argument(
            "sku_name",
            options_list=["--sku", "--sku-name"],
            help="Name of the Sku of Cognitive Services account/deployment",
            completer=sku_name_completer,
        )
        c.argument(
            "sku_capacity",
            options_list=["--capacity", "--sku-capacity"],
            help="Capacity value of the Sku of Cognitive Services account/deployment.",
        )
        c.argument(
            "kind",
            help="the API name of cognitive services account",
            completer=kind_completer,
        )
        c.argument("tags", tags_type)
        c.argument(
            "key_name",
            required=True,
            help="Key name to generate",
            arg_type=get_enum_type(KeyName),
        )
        c.argument("api_properties", api_properties_type)
        c.argument(
            "custom_domain",
            help="User domain assigned to the account. Name is the CNAME source.",
        )
        c.argument(
            "storage",
            help="The storage accounts for this resource, in JSON array format.",
        )
        c.argument(
            "encryption",
            help="The encryption properties for this resource, in JSON format.",
        )

    with self.argument_context(
        "cognitiveservices account", arg_group="AI Services"
    ) as c:
        c.argument(
            "allow_project_management",
            options_list=["--manage-projects", "--allow-project-management"],
            arg_type=get_three_state_flag(),
            help="AIServices kind only. Enables project management.  Default true.",
        )

    with self.argument_context("cognitiveservices account create") as c:
        c.argument(
            "assign_identity",
            help="Generate and assign an Azure Active Directory Identity for this account.",
        )
        c.argument(
            "yes", action="store_true", help="Do not prompt for terms confirmation"
        )

    with self.argument_context(
        "cognitiveservices account create", arg_group="Agent Hosting"
    ) as c:
        c.argument(
            "agent_hosting_cluster",
            is_preview=True,
            help="ARM resource ID of the customer-owned AKS cluster. Run preflight, prepare missing Storage "
                 "and managed identities, and create the account with agent hosting.",
        )
        c.argument(
            "agent_hosting_storage",
            is_preview=True,
            help="ARM resource ID of existing Storage to validate and reuse. Create Storage when omitted. "
                 "Requires --agent-hosting-cluster.",
        )
        c.argument(
            "agent_hosting_management_identity",
            options_list=["--agent-hosting-management-identity", "--agent-hosting-mi"],
            is_preview=True,
            help="ARM resource ID of the hosting-management user-assigned identity. "
                 "Validate and reuse when supplied; create when omitted. Automatically assigned to the account. "
                 "Requires --agent-hosting-cluster.",
        )
        c.argument(
            "agent_hosting_workload_identity",
            options_list=["--agent-hosting-workload-identity", "--agent-hosting-wi"],
            is_preview=True,
            help="ARM resource ID of the workload user-assigned identity. "
                 "Validate and reuse when supplied; create when omitted. Not assigned to the account. "
                 "Requires --agent-hosting-cluster.",
        )

    with self.argument_context(
        "cognitiveservices account update", arg_group="AI Services"
    ) as c:
        c.argument(
            "kind",
            arg_type=get_enum_type(data=["AIServices", "OpenAI"]),
            help="The target API name to transform the existing account into.",
        )

    with self.argument_context("cognitiveservices account network-rule") as c:
        c.argument("ip_address", help="IPv4 address or CIDR range.")
        c.argument(
            "subnet",
            help="Name or ID of subnet. If name is supplied, `--vnet-name` must be supplied.",
        )
        c.argument(
            "vnet_name", help="Name of a virtual network.", validator=_validate_subnet
        )

    with self.argument_context("cognitiveservices account deployment") as c:
        c.argument("deployment_name", help="Cognitive Services account deployment name")

    with self.argument_context(
        "cognitiveservices account deployment", arg_group="DeploymentModel"
    ) as c:
        c.argument(
            "model_name", help="Cognitive Services account deployment model name."
        )
        c.argument(
            "model_format", help="Cognitive Services account deployment model format."
        )
        c.argument(
            "model_version", help="Cognitive Services account deployment model version."
        )
        c.argument(
            "model_source", help="Cognitive Services account deployment model source."
        )

    with self.argument_context(
        "cognitiveservices account deployment", arg_group="DeploymentScaleSettings"
    ) as c:
        c.argument(
            "scale_settings_scale_type",
            get_enum_type(DeploymentScaleType),
            options_list=["--scale-type", "--scale-settings-scale-type"],
            help="Cognitive Services account deployment scale settings scale type.",
        )
        c.argument(
            "scale_settings_capacity",
            options_list=["--scale-capacity", "--scale-settings-capacity"],
            help="Cognitive Services account deployment scale settings capacity.",
        )

    with self.argument_context("cognitiveservices account commitment-plan") as c:
        c.argument(
            "commitment_plan_name",
            help="Cognitive Services account commitment plan name",
        )
        c.argument("plan_type", help="Cognitive Services account commitment plan type")
        c.argument(
            "hosting_model",
            get_enum_type(HostingModel),
            help="Cognitive Services account hosting model",
        )
        c.argument(
            "auto_renew",
            arg_type=get_three_state_flag(),
            help="A boolean indicating whether to apply auto renew.",
        )

    with self.argument_context(
        "cognitiveservices account commitment-plan",
        arg_group="Current CommitmentPeriod",
    ) as c:
        c.argument(
            "current_count",
            help="Cognitive Services account commitment plan current commitment period count.",
        )
        c.argument(
            "current_tier",
            help="Cognitive Services account commitment plan current commitment period tier.",
        )

    with self.argument_context(
        "cognitiveservices account commitment-plan", arg_group="Next CommitmentPeriod"
    ) as c:
        c.argument(
            "next_count",
            help="Cognitive Services account commitment plan next commitment period count.",
        )
        c.argument(
            "next_tier",
            help="Cognitive Services account commitment plan next commitment period tier.",
        )

    with self.argument_context('cognitiveservices') as c:
        c.argument('account_name', arg_type=name_arg_type, help='cognitive service account name',
                   completer=get_resource_name_completion_list('Microsoft.CognitiveServices/accounts'))
        c.argument('location', arg_type=get_location_type(self.cli_ctx),
                   completer=location_completer)
        c.argument('resource_group_name', arg_type=resource_group_name_type)
        c.argument('sku_name', options_list=['--sku', '--sku-name'],
                   help='Name of the Sku of Cognitive Services account/deployment',
                   completer=sku_name_completer)
        c.argument('sku_capacity', options_list=['--capacity', '--sku-capacity'],
                   help='Capacity value of the Sku of Cognitive Services account/deployment.')
        c.argument('kind', help='the API name of cognitive services account',
                   completer=kind_completer)
        c.argument('tags', tags_type)
        c.argument('key_name', required=True, help='Key name to generate', arg_type=get_enum_type(KeyName))
        c.argument('api_properties', api_properties_type)
        c.argument('custom_domain', help='User domain assigned to the account. Name is the CNAME source.')
        c.argument('storage', help='The storage accounts for this resource, in JSON array format.')
        c.argument('encryption', help='The encryption properties for this resource, in JSON format.')

    with self.argument_context('cognitiveservices account', arg_group="AI Services") as c:
        c.argument('allow_project_management',
                   options_list=['--manage-projects', '--allow-project-management'],
                   arg_type=get_three_state_flag(),
                   help='AIServices kind only. Enables project management.  Default true.')

    with self.argument_context('cognitiveservices account create') as c:
        c.argument('assign_identity', help='Generate and assign an Azure Active Directory Identity for this account.')
        c.argument('yes', action='store_true', help='Do not prompt for terms confirmation')

    with self.argument_context('cognitiveservices account update', arg_group="AI Services") as c:
        c.argument('kind',
                   arg_type=get_enum_type(data=['AIServices', 'OpenAI']),
                   help='The target API name to transform the existing account into.')
        c.argument('cost_control_app_insights_connection',
                   options_list=['--cost-control-app-insights-connection', '--cc-app-insights'],
                   is_preview=True,
                   help='Resource ID of an Application Insights connection on this account, used for cost-control '
                        'telemetry. Format: /subscriptions/{subscriptionId}/resourceGroups/{resourceGroupName}/'
                        'providers/Microsoft.CognitiveServices/accounts/{accountName}/connections/{connectionName}. '
                        'This is the connection ID, not the Application Insights component ID. '
                        'Use "null" to remove the connection. Omit to leave it unchanged.')

    with self.argument_context('cognitiveservices account network-rule') as c:
        c.argument('ip_address', help='IPv4 address or CIDR range.')
        c.argument('subnet', help='Name or ID of subnet. If name is supplied, `--vnet-name` must be supplied.')
        c.argument('vnet_name', help='Name of a virtual network.', validator=_validate_subnet)

    with self.argument_context('cognitiveservices account deployment') as c:
        c.argument('deployment_name', help='Cognitive Services account deployment name')
        c.argument('spillover_deployment_name',
                   options_list=['--spillover-deployment-name', '--spillover-name'],
                   help='The name of the standard deployment to use as a spillover when at capacity.')

    with self.argument_context('cognitiveservices account deployment', arg_group='DeploymentModel') as c:
        c.argument('model_name', help='Cognitive Services account deployment model name.')
        c.argument('model_format', help='Cognitive Services account deployment model format.')
        c.argument('model_version', help='Cognitive Services account deployment model version.')
        c.argument('model_source', help='Cognitive Services account deployment model source.')

    with self.argument_context('cognitiveservices account deployment create', arg_group='Model provider') as c:
        c.argument('organization_name',
                   help='Name of the organization using the Anthropic model. '
                        'Required for Anthropic deployments. Specify together with --industry and --country.')
        c.argument('industry',
                   help='Industry of the organization using the Anthropic model, such as Law. '
                        'Required for Anthropic deployments. Specify together with --organization-name and --country.')
        c.argument('country', options_list=['--country', '--country-code'],
                   help='Two-letter ISO 3166-1 alpha-2 country code of the organization, such as US. '
                        'Required for Anthropic deployments. Specify together with --organization-name and --industry.')

    with self.argument_context('cognitiveservices account deployment', arg_group='DeploymentScaleSettings') as c:
        c.argument(
            'scale_settings_scale_type', get_enum_type(DeploymentScaleType),
            options_list=['--scale-type', '--scale-settings-scale-type'],
            help='Cognitive Services account deployment scale settings scale type.')
        c.argument(
            'scale_settings_capacity', options_list=['--scale-capacity', '--scale-settings-capacity'],
            help='Cognitive Services account deployment scale settings capacity.')

    with self.argument_context('cognitiveservices account managed-compute-deployment') as c:
        c.argument('deployment_name', help='Managed compute deployment name.')

    with self.argument_context('cognitiveservices account managed-compute-deployment create') as c:
        c.argument('model', help='AzureML registry model URI '
                   '(e.g., azureml://registries/{registry}/models/{model}/versions/{version}).')
        c.argument('deployment_template', options_list=['--deployment-template'],
                   help='AzureML registry deployment template URI '
                   '(e.g., azureml://registries/{registry}/deploymenttemplates/{template}/versions/{version}).')
        c.argument('accelerator_type', options_list=['--accelerator-type'],
                   help='GPU accelerator type (e.g., H100_80GB).')
        c.argument('version_upgrade_option', options_list=['--version-upgrade-option'],
                   help='Version upgrade policy. Allowed values: OnceNewDefaultVersionAvailable, '
                   'OnceCurrentVersionExpired, NoAutoUpgrade.')

    with self.argument_context('cognitiveservices account managed-compute-deployment update') as c:
        c.argument('tags', tags_type)

    with self.argument_context('cognitiveservices account adapter-deployment') as c:
        c.argument('adapter_deployment_name',
                   options_list=['--adapter-deployment-name', '--adapter-name'],
                   help='Adapter deployment name.')

    with self.argument_context('cognitiveservices account adapter-deployment create') as c:
        c.argument('source_model_id', options_list=['--source-model-id'],
                   help='Immutable Foundry fine-tuning LoRA output model URI '
                   '(e.g., azureai://accounts/{account}/projects/{project}/models/{model}/versions/{version}).')
        c.argument('target_deployment_name', options_list=['--target-deployment-name'],
                   help='Name of the existing managed compute parent deployment (resolved within '
                   'the same account) that will serve this adapter. Re-specify to re-target an '
                   'existing adapter deployment.')

    with self.argument_context('cognitiveservices account commitment-plan') as c:
        c.argument('commitment_plan_name', help='Cognitive Services account commitment plan name')
        c.argument('plan_type', help='Cognitive Services account commitment plan type')
        c.argument('hosting_model', get_enum_type(HostingModel), help='Cognitive Services account hosting model')
        c.argument(
            'auto_renew', arg_type=get_three_state_flag(),
            help='A boolean indicating whether to apply auto renew.')

    with self.argument_context('cognitiveservices account commitment-plan', arg_group='Current CommitmentPeriod') as c:
        c.argument('current_count', help='Cognitive Services account commitment plan current commitment period count.')
        c.argument('current_tier', help='Cognitive Services account commitment plan current commitment period tier.')

    with self.argument_context('cognitiveservices account commitment-plan', arg_group='Next CommitmentPeriod') as c:
        c.argument('next_count', help='Cognitive Services account commitment plan next commitment period count.')
        c.argument('next_tier', help='Cognitive Services account commitment plan next commitment period tier.')

    with self.argument_context('cognitiveservices account managed-network') as c:
        c.argument('managed_network_name',
                   options_list=['--managed-network-name'],
                   help='Name of the managed network. Only "default" is supported.',
                   default='default')

    with self.argument_context('cognitiveservices account managed-network create') as c:
        c.argument('managed_network',
                   options_list=['--managed-network'],
                   arg_type=get_enum_type(['allow_internet_outbound', 'allow_only_approved_outbound']),
                   help='Isolation mode for the managed network.',
                   required=True)
        c.argument('firewall_sku',
                   options_list=['--firewall-sku'],
                   arg_type=get_enum_type(['Basic', 'Standard']),
                   help='Firewall SKU for the managed network.')

    with self.argument_context('cognitiveservices account managed-network update') as c:
        c.argument('managed_network',
                   options_list=['--managed-network'],
                   arg_type=get_enum_type(['allow_internet_outbound', 'allow_only_approved_outbound']),
                   help='Isolation mode for the managed network.')
        c.argument('firewall_sku',
                   options_list=['--firewall-sku'],
                   arg_type=get_enum_type(['Basic', 'Standard']),
                   help='Firewall SKU for the managed network.')

    with self.argument_context('cognitiveservices account managed-network outbound-rule') as c:
        c.argument('managed_network_name',
                   options_list=['--managed-network-name'],
                   help='Name of the managed network. Only "default" is supported.',
                   default='default',
                   required=False)
        c.argument('rule_name',
                   options_list=['--rule'],
                   help='Name of the outbound rule.')

    with self.argument_context('cognitiveservices account managed-network outbound-rule set') as c:
        c.argument('rule_type',
                   options_list=['--type'],
                   arg_type=get_enum_type(['fqdn', 'privateendpoint', 'servicetag']),
                   help='Type of the outbound rule.',
                   required=True)
        c.argument('category',
                   options_list=['--category'],
                   arg_type=get_enum_type(['Required', 'Recommended', 'UserDefined', 'Dependency']),
                   help='Category of the outbound rule.')
        c.argument('destination',
                   options_list=['--destination'],
                   help='Destination for the outbound rule. '
                        'For FQDN rules, this is the FQDN string. '
                        'For PrivateEndpoint rules, this is the service resource ID. '
                        'For ServiceTag rules, provide a JSON string.')
        c.argument('subresource_target',
                   options_list=['--subresource-target'],
                   help='Subresource target for PrivateEndpoint outbound rules '
                        '(e.g. blob, table, queue, file, web, dfs).')

    with self.argument_context('cognitiveservices account managed-network outbound-rule bulk-set') as c:
        c.argument('file',
                   options_list=['--file'],
                   help='Path to a YAML or JSON file containing outbound rules definition.',
                   required=True)

    with self.argument_context('cognitiveservices account project') as c:
        c.argument('project_name', options_list=['--project-name', '-p'],
                   help='Cognitive Services account project name')
        c.argument('location', arg_type=get_location_type(self.cli_ctx),
                   completer=location_completer)
        c.argument('description', help='Description of the project.')
        c.argument('display_name', help='Display name of the project.')

    with self.argument_context('cognitiveservices account project', arg_group='Project Identity') as c:
        c.argument("assign_identity",
                   options_list=['--include-system-identity', '--assign-identity'],
                   help=('Use with --user-assigned-identity to generate and assign a '
                         'system managed Azure Active Directory Identity for this project.'))
        c.argument('user_assigned_identity',
                   help=('User assigned identity resource ID to use for the project. '
                         'If not specified, a system assigned identity will be used.'),
                   validator=_validate_user_assigned_identity)

    with self.argument_context('cognitiveservices account project create') as c:
        c.argument('description', help='Description of the project.')
        c.argument('display_name', help='Display name of the project.')

    with self.argument_context('cognitiveservices account project connection') as c:
        c.argument('connection_name', help='Cognitive Services account connection name')
        c.argument('file', help='Path to the connection file in JSON or YAML format.')

    with self.argument_context('cognitiveservices account connection') as c:
        c.argument('connection_name', help='Cognitive Services account connection name')
        c.argument('file', help='Path to the connection file in JSON or YAML format.')

    with self.argument_context('cognitiveservices account compute') as c:
        c.argument('compute_name', help='Cognitive Services account compute name.')

    with self.argument_context('cognitiveservices account compute create') as c:
        c.argument(
            'location', arg_type=get_location_type(self.cli_ctx), required=False,
            validator=get_default_location_from_resource_group,
            help='Location for the compute resource. If omitted, uses the configured default '
                 'location or the resource group location.')
        c.argument('pool_name', arg_group='Pool', help='Name of the compute pool.')
        c.argument('instance_type', arg_group='Pool',
                   help='VM instance type for the pool (e.g. Standard_DS3_v2).')
        c.argument('node_count', arg_group='Pool', type=int,
                   help='Number of nodes in the pool.')
        c.argument(
            'vm_priority', arg_group='Pool', arg_type=get_enum_type(VmPriority),
            help='VM priority for the pool.')
