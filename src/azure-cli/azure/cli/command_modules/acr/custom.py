# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

# pylint: disable=too-many-locals

import os
import re
import shutil
from knack.util import CLIError
from knack.log import get_logger
from azure.cli.core.azclierror import InvalidArgumentValueError, RequiredArgumentMissingError
from azure.cli.core.util import user_confirmation
from ._constants import AbacRoleAssignmentMode, get_managed_sku, get_premium_sku
from ._utils import (
    get_registry_by_name,
    validate_managed_registry,
    validate_sku_update,
    get_resource_group_name_by_registry_name,
    resolve_identity_client_id
)
from ._docker_utils import get_login_credentials, EMPTY_GUID
from .network_rule import NETWORK_RULE_NOT_SUPPORTED

logger = get_logger(__name__)
DEF_DIAG_SETTINGS_NAME_TEMPLATE = '{}-diagnostic-settings'
SYSTEM_ASSIGNED_IDENTITY_ALIAS = '[system]'
DENY_ACTION = 'Deny'
DOMAIN_NAME_LABEL_SCOPE_UNSECURE = 'Unsecure'
DOMAIN_NAME_LABEL_SCOPE_RESOURCE_GROUP_REUSE = 'ResourceGroupReuse'
REGIONAL_ENDPOINTS_NOT_SUPPORTED = "Regional endpoints are only supported for managed registries in Premium SKU."
REGIONAL_ENDPOINTS_NOT_SUPPORTED_FOR_DCT = "Regional endpoints cannot be enabled when Content Trust is enabled. " \
                                           "Please disable Content Trust and try again."


def acr_check_name(cmd, client, registry_name, resource_group_name=None, dnl_scope=DOMAIN_NAME_LABEL_SCOPE_UNSECURE):
    if dnl_scope.lower() == DOMAIN_NAME_LABEL_SCOPE_RESOURCE_GROUP_REUSE.lower() and resource_group_name is None:
        raise RequiredArgumentMissingError("Resource group name is required for domain name label scope " +
                                           DOMAIN_NAME_LABEL_SCOPE_RESOURCE_GROUP_REUSE)
    domain_name_label_scope = _get_domain_name_label_scope(cmd, dnl_scope)
    if domain_name_label_scope:
        RegistryNameCheckRequest = cmd.get_models('RegistryNameCheckRequest')
        registry_check_name_request = RegistryNameCheckRequest(
            name=registry_name,
            type='Microsoft.ContainerRegistry/registries',
            resource_group_name=resource_group_name,
            auto_generated_domain_name_label_scope=domain_name_label_scope)
    else:
        raise RequiredArgumentMissingError("Invalid domain name label scope. The allowed values are 'Unsecure'," +
                                           " 'TenantReuse', 'SubscriptionReuse', 'ResourceGroupReuse' or 'NoReuse'.")
    return client.check_name_availability(registry_check_name_request)


def acr_list(client, resource_group_name=None):
    if resource_group_name:
        return client.list_by_resource_group(resource_group_name)
    return client.list()


def acr_create(cmd,
               client,
               registry_name,
               resource_group_name,
               sku,
               location=None,
               admin_enabled=False,
               default_action=None,
               workspace=None,
               identity=None,
               key_encryption_key=None,
               public_network_enabled=None,
               zone_redundancy=None,
               allow_trusted_services=None,
               allow_exports=None,
               tags=None,
               allow_metadata_search=None,
               dnl_scope=None,
               role_assignment_mode=None,
               regional_endpoints=None,
               data_endpoint_enabled=None,
               endpoint_protocol=None,
               writable_cache_repos=None):
    if default_action and sku not in get_premium_sku(cmd):
        raise CLIError(NETWORK_RULE_NOT_SUPPORTED)

    if sku not in get_managed_sku(cmd):
        raise CLIError("Classic SKU is no longer supported. Please select a managed SKU.")

    if re.match(r'\w*[A-Z]\w*', registry_name):
        raise InvalidArgumentValueError("argument error: Registry name must use only lowercase.")

    if re.match(r'\w*[-]\w*', registry_name):
        raise InvalidArgumentValueError("argument error: Registry name cannot contain dashes.")

    Registry, Sku, NetworkRuleSet = cmd.get_models('Registry', 'Sku', 'NetworkRuleSet')
    registry = Registry(location=location, sku=Sku(name=sku), admin_user_enabled=admin_enabled,
                        zone_redundancy=zone_redundancy, tags=tags)
    if default_action:
        registry.network_rule_set = NetworkRuleSet(default_action=default_action)

    if public_network_enabled is not None:
        _configure_public_network_access(cmd, registry, public_network_enabled)

    if identity or key_encryption_key:
        _configure_cmk(cmd, registry, resource_group_name, identity, key_encryption_key)

    if allow_metadata_search is not None:
        _configure_metadata_search(cmd, registry, allow_metadata_search)

    if dnl_scope is not None:
        _configure_domain_name_label_scope(cmd, registry, dnl_scope)

    if role_assignment_mode is not None:
        _configure_role_assignment_mode(cmd, registry, role_assignment_mode)

    if regional_endpoints is not None:
        _configure_regional_endpoints(cmd, registry, sku, regional_endpoints)

    if data_endpoint_enabled is not None:
        registry.data_endpoint_enabled = data_endpoint_enabled

    if endpoint_protocol is not None:
        registry.endpoint_protocol = endpoint_protocol

    if writable_cache_repos is not None:
        registry.writable_cache_repos = writable_cache_repos

    _handle_network_bypass(cmd, registry, allow_trusted_services)
    _handle_export_policy(cmd, registry, allow_exports)

    lro_poller = client.begin_create(resource_group_name, registry_name, registry)

    if workspace:
        from azure.mgmt.core.tools import is_valid_resource_id, resource_id
        from azure.cli.core.commands import LongRunningOperation
        from azure.cli.core.commands.client_factory import get_subscription_id
        acr = LongRunningOperation(cmd.cli_ctx)(lro_poller)
        if not is_valid_resource_id(workspace):
            workspace = resource_id(subscription=get_subscription_id(cmd.cli_ctx),
                                    resource_group=resource_group_name,
                                    namespace='microsoft.OperationalInsights',
                                    type='workspaces',
                                    name=workspace)
        _create_diagnostic_settings(cmd.cli_ctx, acr, workspace)
        return acr

    return lro_poller


def acr_delete(cmd, client, registry_name, resource_group_name=None, yes=False):
    user_confirmation("Are you sure you want to delete the registry '{}'?".format(registry_name), yes)
    resource_group_name = get_resource_group_name_by_registry_name(cmd.cli_ctx, registry_name, resource_group_name)
    return client.begin_delete(resource_group_name, registry_name)


def acr_show(cmd, client, registry_name, resource_group_name=None):
    resource_group_name = get_resource_group_name_by_registry_name(cmd.cli_ctx, registry_name, resource_group_name)
    return client.get(resource_group_name, registry_name)


def acr_update_custom(cmd,
                      instance,
                      sku=None,
                      admin_enabled=None,
                      default_action=None,
                      data_endpoint_enabled=None,
                      public_network_enabled=None,
                      allow_trusted_services=None,
                      anonymous_pull_enabled=None,
                      allow_exports=None,
                      tags=None,
                      allow_metadata_search=None,
                      role_assignment_mode=None,
                      regional_endpoints=None,
                      endpoint_protocol=None,
                      writable_cache_repos=None):
    if sku is not None:
        Sku = cmd.get_models('Sku')
        instance.sku = Sku(name=sku)

    if admin_enabled is not None:
        instance.admin_user_enabled = admin_enabled

    if tags is not None:
        instance.tags = tags

    if data_endpoint_enabled is not None:
        instance.data_endpoint_enabled = data_endpoint_enabled

    if public_network_enabled is not None:
        _configure_public_network_access(cmd, instance, public_network_enabled)

    if anonymous_pull_enabled is not None:
        instance.anonymous_pull_enabled = anonymous_pull_enabled

    if default_action is not None:
        _configure_default_action(cmd, instance, default_action)

    if allow_metadata_search is not None:
        _configure_metadata_search(cmd, instance, allow_metadata_search)

    if role_assignment_mode is not None:
        _configure_role_assignment_mode(cmd, instance, role_assignment_mode)

    if regional_endpoints is not None:
        _configure_regional_endpoints(cmd, instance, sku, regional_endpoints)

    if endpoint_protocol is not None:
        instance.endpoint_protocol = endpoint_protocol

    if writable_cache_repos is not None:
        instance.writable_cache_repos = writable_cache_repos

    _handle_network_bypass(cmd, instance, allow_trusted_services)
    _handle_export_policy(cmd, instance, allow_exports)

    return instance


def _configure_public_network_access(cmd, registry, enabled):
    PublicNetworkAccess = cmd.get_models('PublicNetworkAccess')
    registry.public_network_access = (PublicNetworkAccess.enabled if enabled else PublicNetworkAccess.disabled)
    if enabled:
        registry.public_network_access = PublicNetworkAccess.enabled
    else:
        registry.public_network_access = PublicNetworkAccess.disabled
        _configure_default_action(cmd, registry, DENY_ACTION)
        logger.warning('Disabling the public endpoint overrides all firewall configurations.')


def _configure_default_action(cmd, registry, action):
    NetworkRuleSet = cmd.get_models('NetworkRuleSet')
    registry.network_rule_set = NetworkRuleSet(default_action=action)


def _handle_network_bypass(cmd, registry, allow_trusted_services):
    if allow_trusted_services is not None:
        NetworkRuleBypassOptions = cmd.get_models('NetworkRuleBypassOptions')
        registry.network_rule_bypass_options = (NetworkRuleBypassOptions.azure_services
                                                if allow_trusted_services else NetworkRuleBypassOptions.none)


def _handle_export_policy(cmd, registry, allow_exports):
    if allow_exports is not None:
        Policies, ExportPolicy, ExportPolicyStatus = cmd.get_models('Policies', 'ExportPolicy', 'ExportPolicyStatus')

        if registry.policies is None:
            registry.policies = Policies()

        status = ExportPolicyStatus.DISABLED if not allow_exports else ExportPolicyStatus.ENABLED
        try:
            registry.policies.export_policy.status = status
        except AttributeError:
            registry.policies.export_policy = ExportPolicy(status=status)


def acr_update_get(cmd):
    """Returns an empty RegistryUpdateParameters object.
    """
    RegistryUpdateParameters = cmd.get_models('RegistryUpdateParameters')
    return RegistryUpdateParameters()


def acr_update_set(cmd,
                   client,
                   registry_name,
                   resource_group_name=None,
                   parameters=None):
    registry, resource_group_name = get_registry_by_name(cmd.cli_ctx, registry_name, resource_group_name)

    if parameters.network_rule_set and registry.sku.name not in get_premium_sku(cmd):
        raise CLIError(NETWORK_RULE_NOT_SUPPORTED)

    validate_sku_update(cmd, registry.sku.name, parameters.sku)

    # Determine the effective SKU (new SKU if being updated, otherwise current SKU)
    sku = parameters.sku.name if parameters.sku else registry.sku.name

    RegionalEndpoints = cmd.get_models('RegionalEndpoints')
    if parameters.regional_endpoints == RegionalEndpoints.ENABLED:
        # Regional endpoints require Premium SKU, validate registry tier compatibility
        if sku not in get_premium_sku(cmd):
            raise CLIError(REGIONAL_ENDPOINTS_NOT_SUPPORTED)

        # Regional endpoints are incompatible with Docker Content Trust (DCT), check for conflicts
        if registry.policies and registry.policies.trust_policy and registry.policies.trust_policy.status == 'enabled':
            raise CLIError(REGIONAL_ENDPOINTS_NOT_SUPPORTED_FOR_DCT)

        # Recommend enabling data endpoints for optimal performance when using regional endpoints
        if registry.data_endpoint_enabled is False:
            logger.warning(
                "It is recommended to also enable dedicated data endpoints "
                "(--enable-data-endpoint) for optimal in-region performance "
                "when using regional endpoints."
            )

    return client.begin_update(resource_group_name, registry_name, parameters)


def acr_show_endpoints(cmd,
                       registry_name,
                       resource_group_name=None):
    registry, resource_group_name = get_registry_by_name(cmd.cli_ctx, registry_name, resource_group_name)
    info = {
        'loginServer': registry.login_server,
        'dataEndpoints': []
    }
    if registry.data_endpoint_enabled:
        for host in registry.data_endpoint_host_names:
            info['dataEndpoints'].append({
                'region': host.split('.')[1],
                'endpoint': host,
            })
    else:
        logger.warning('To configure client firewall w/o using wildcard storage blob urls, '
                       'use "az acr update --name %s --data-endpoint-enabled" to enable dedicated '
                       'data endpoints.', registry_name)
        from ._client_factory import cf_acr_replications
        replicate_client = cf_acr_replications(cmd.cli_ctx)
        replicates = list(replicate_client.list(resource_group_name, registry_name))
        for r in replicates:
            info['dataEndpoints'].append({
                'region': r.location,
                'endpoint': '*.blob.' + cmd.cli_ctx.cloud.suffixes.storage_endpoint,
            })
        if not replicates:
            info['dataEndpoints'].append({
                'region': registry.location,
                'endpoint': '*.blob.' + cmd.cli_ctx.cloud.suffixes.storage_endpoint,
            })

    RegionalEndpoints = cmd.get_models('RegionalEndpoints')
    if registry.regional_endpoints == RegionalEndpoints.ENABLED:
        info['regionalEndpoints'] = []
        for host in registry.regional_endpoint_host_names:
            info['regionalEndpoints'].append({
                'region': host.split('.')[1],
                'endpoint': host,
            })

    return info


def acr_login(cmd,
              registry_name,
              resource_group_name=None,
              suffix=None,
              username=None,
              password=None,
              expose_token=False,
              endpoint=None):
    if expose_token:
        if username or password:
            raise CLIError("`--expose-token` cannot be combined with `--username` or `--password`.")

        if endpoint:
            raise CLIError("`--expose-token` cannot be combined with `--endpoint`.")

        login_server, _, password = get_login_credentials(
            cmd=cmd,
            registry_name=registry_name,
            suffix=suffix,
            username=username,
            password=password,
            resource_group_name=resource_group_name)

        logger.warning("Note: The token in both the accessToken and refreshToken fields is "
                       "an ACR Refresh Token, not an ACR Access Token. This ACR Refresh Token cannot be used "
                       "directly to authenticate with registry APIs such as pushing/pulling images and listing "
                       "repositories/tags. This ACR Refresh Token must be subsequently exchanged for an ACR Access."
                       "Please see https://aka.ms/acr/auth/oauth")

        logger.warning("You can perform manual login using the provided refresh token below, "
                       "for example: 'docker login loginServer -u %s -p refreshToken'", EMPTY_GUID)

        token_info = {
            "loginServer": login_server,
            "username": EMPTY_GUID,
            "accessToken": password,
            "refreshToken": password
        }

        return token_info

    return _acr_login(cmd, registry_name, resource_group_name=resource_group_name,
                      suffix=suffix, username=username, password=password, endpoint=endpoint)


def _acr_login(cmd, registry_name, resource_group_name=None, suffix=None, username=None,
               password=None, endpoint=None, *, docker_command=None):
    """Log in using a previously resolved Docker executable when one is supplied."""
    tips = "You may want to use 'az acr login -n {} --expose-token' to get a refresh token, " \
           "which does not require Docker to be installed.".format(registry_name)

    from azure.cli.core.util import in_cloud_console
    if in_cloud_console():
        raise CLIError("This command requires running the docker daemon, "
                       "which is not supported in Azure Cloud Shell. " + tips)

    if docker_command is None:
        try:
            docker_command, _ = get_docker_command()
        except CLIError as e:
            logger.warning(tips)
            raise e

    login_server, username, password = get_login_credentials(
        cmd=cmd,
        registry_name=registry_name,
        suffix=suffix,
        username=username,
        password=password,
        resource_group_name=resource_group_name)

    # warn casing difference caused by ACR normalizing to lower on login_server
    parts = login_server.split('.')
    if registry_name != parts[0] and registry_name.lower() == parts[0]:
        logger.warning('Uppercase characters are detected in the registry name. When using its server url in '
                       'docker commands, to avoid authentication errors, use all lowercase.')

    if endpoint:
        registry, _ = get_registry_by_name(cmd.cli_ctx, registry_name, resource_group_name)
        matching_endpoint = None

        RegionalEndpoints = cmd.get_models('RegionalEndpoints')
        if registry.regional_endpoints == RegionalEndpoints.ENABLED and registry.regional_endpoint_host_names:
            # Build the expected regional endpoint prefix: registryname.region.geo.
            # Use login_server hostname (before the first dot) to account for the DNL suffix if set.
            login_server_name = registry.login_server.split('.')[0]
            regional_endpoint_prefix = f"{login_server_name}.{endpoint}.geo.".lower()
            matching_endpoint = next(
                (url for url in registry.regional_endpoint_host_names
                 if url.lower().strip().startswith(regional_endpoint_prefix)), None)

        if matching_endpoint:
            logger.warning("Logging in to regional endpoint: %s", matching_endpoint)
            _perform_registry_login(matching_endpoint, docker_command, username, password)
        else:
            raise CLIError(
                "Regional endpoint for '{}' not found. Aborting login. "
                "Run 'az acr show-endpoints -n {}' to list available regional endpoints.".format(
                    endpoint, registry_name)
            )
    else:
        _perform_registry_login(login_server, docker_command, username, password)


def _perform_registry_login(login_server, docker_command, username, password):
    from subprocess import PIPE, Popen
    logger.debug("Invoking '%s login --username %s --password-stdin %s'",
                 docker_command, username, login_server)
    stdin_error_msg = (
        "Failed to pass credentials to '{cmd}' via stdin. "
        "Please ensure '{cmd}' supports --password-stdin.".format(cmd=docker_command)
    )
    try:
        p = Popen([docker_command, "login",
                   "--username", username,
                   "--password-stdin",
                   login_server], stdin=PIPE, stderr=PIPE)
        _, stderr = p.communicate(input=password.encode())
        return_code = p.returncode
    except (BrokenPipeError, OSError):
        raise CLIError(stdin_error_msg)

    if stderr or return_code != 0:
        if b'error storing credentials' in stderr and b'stub received bad data' in stderr \
           and _check_wincred(login_server):
            # Retry once after disabling wincred
            try:
                p = Popen([docker_command, "login",
                           "--username", username,
                           "--password-stdin",
                           login_server], stdin=PIPE, stderr=PIPE)
                _, retry_stderr = p.communicate(input=password.encode())
            except (BrokenPipeError, OSError):
                raise CLIError(stdin_error_msg)
            if p.returncode != 0:
                if retry_stderr:
                    logger.warning(retry_stderr.decode())
                raise CLIError('Login failed.')
            return

        stderr_messages = stderr.decode()
        logger.warning(stderr_messages)

        # Raise error only if docker returns non-zero
        if return_code != 0:
            raise CLIError('Login failed.')


def acr_show_usage(cmd, client, registry_name, resource_group_name=None):
    _, resource_group_name = validate_managed_registry(cmd,
                                                       registry_name,
                                                       resource_group_name,
                                                       "Usage is only supported for managed registries.")
    return client.list_usages(resource_group_name, registry_name)


def _validate_command_path(docker_command, is_diagnostics_context=False):
    """Validate that the resolved binary is not located in the current working directory."""
    resolved_path = shutil.which(docker_command)
    if resolved_path:
        try:
            cwd = os.path.abspath(os.getcwd())

            # Check pre-symlink path (where PATH found the entry)
            resolved_dir = os.path.dirname(os.path.abspath(resolved_path))
            # Check post-symlink path (where it ultimately points)
            real_dir = os.path.dirname(os.path.realpath(resolved_path))

            def _is_same_dir(dir1, dir2):
                """Use samefile to compare directories by filesystem identity, not string path.
                This handles cases where the same directory has different path representations
                (e.g., short names like PROGRA~1, junctions, or mapped drives)."""
                try:
                    return os.path.samefile(dir1, dir2)
                except (OSError, ValueError):
                    return (os.path.normcase(os.path.normpath(dir1)) ==
                            os.path.normcase(os.path.normpath(dir2)))

            if _is_same_dir(resolved_dir, cwd) or _is_same_dir(real_dir, cwd):
                resolved_real = os.path.realpath(resolved_path)
                msg = (
                    "Refusing to use '{}' resolved at '{}' because it is located in the current "
                    "working directory. Set the DOCKER_COMMAND environment variable "
                    "to an absolute path of the trusted binary to override."
                ).format(docker_command, resolved_real)
                if is_diagnostics_context:
                    logger.warning(msg)
                    return True
                raise CLIError(msg)
        except (ValueError, OSError):
            # Cannot verify path safety — fail closed
            if is_diagnostics_context:
                logger.warning("Unable to verify binary path safety.")
                return True
            raise CLIError("Unable to verify binary path safety.")
    return False


def _resolve_docker_command(is_diagnostics_context=False):
    """Resolve the docker/podman command name and validate it is not in CWD."""
    from ._errors import DOCKER_COMMAND_ERROR
    if os.getenv('DOCKER_COMMAND'):
        docker_command = os.getenv('DOCKER_COMMAND')
        if not os.path.isabs(docker_command):
            if _validate_command_path(docker_command, is_diagnostics_context):
                return None, DOCKER_COMMAND_ERROR
    else:
        docker_command = 'docker'
        if not shutil.which('docker') and shutil.which('podman'):
            docker_command = 'podman'
        if _validate_command_path(docker_command, is_diagnostics_context):
            return None, DOCKER_COMMAND_ERROR
    return docker_command, None


def _try_wsl_exe_fallback(docker_command, is_diagnostics_context):
    """Retry with .exe suffix for WSL environments where the binary is not directly discoverable."""
    from subprocess import PIPE, Popen, CalledProcessError
    from ._errors import DOCKER_COMMAND_ERROR, DOCKER_DAEMON_ERROR
    docker_command = f'{docker_command}.exe'
    if _validate_command_path(docker_command, is_diagnostics_context):
        return None, DOCKER_COMMAND_ERROR
    try:
        p = Popen([docker_command, "ps"], stdout=PIPE, stderr=PIPE)
        _, stderr = p.communicate()
    except OSError as e:
        logger.debug("Could not run '%s' command. Exception: %s", docker_command, str(e))
        if is_diagnostics_context:
            return None, DOCKER_COMMAND_ERROR
        raise CLIError(DOCKER_COMMAND_ERROR.get_error_message())
    except CalledProcessError as e:
        logger.debug("Could not run '%s' command. Exception: %s", docker_command, str(e))
        if is_diagnostics_context:
            return docker_command, DOCKER_DAEMON_ERROR
        raise CLIError(DOCKER_DAEMON_ERROR.get_error_message())
    if stderr:
        if is_diagnostics_context:
            return None, DOCKER_COMMAND_ERROR.set_error_message(stderr.decode())
        raise CLIError(DOCKER_COMMAND_ERROR.set_error_message(stderr.decode()).get_error_message())
    return docker_command, None


def get_docker_command(is_diagnostics_context=False):
    from ._errors import DOCKER_COMMAND_ERROR, DOCKER_DAEMON_ERROR
    docker_command, error = _resolve_docker_command(is_diagnostics_context)
    if error:
        return docker_command, error

    from subprocess import PIPE, Popen, CalledProcessError
    try:
        p = Popen([docker_command, "ps"], stdout=PIPE, stderr=PIPE)
        _, stderr = p.communicate()
    except OSError as e:
        logger.debug("Could not run '%s' command. Exception: %s", docker_command, str(e))
        # The executable may not be discoverable in WSL so retry *.exe once
        return _try_wsl_exe_fallback(docker_command, is_diagnostics_context)
    except CalledProcessError as e:
        logger.debug("Could not run '%s' command. Exception: %s", docker_command, str(e))
        if is_diagnostics_context:
            return docker_command, DOCKER_DAEMON_ERROR
        raise CLIError(DOCKER_DAEMON_ERROR.get_error_message())

    if stderr:
        if is_diagnostics_context:
            return None, DOCKER_COMMAND_ERROR.set_error_message(stderr.decode())
        raise CLIError(DOCKER_COMMAND_ERROR.set_error_message(stderr.decode()).get_error_message())

    return docker_command, None


def _check_wincred(login_server):
    import platform
    if platform.system() == 'Windows':
        import json
        from os.path import expanduser, isfile, join
        docker_directory = join(expanduser('~'), '.docker')
        config_path = join(docker_directory, 'config.json')
        logger.debug("Docker config file path %s", config_path)
        if isfile(config_path):
            with open(config_path) as input_file:
                content = json.load(input_file)
                input_file.close()
            wincred = content.pop('credsStore', None)
            if wincred and wincred.lower() == 'wincred':
                # Ask for confirmation
                from knack.prompting import prompt_y_n, NoTTYException
                message = "This operation will disable wincred and use file system to store docker credentials." \
                          " All registries that are currently logged in will be logged out." \
                          "\nAre you sure you want to continue?"
                try:
                    if prompt_y_n(message):
                        with open(config_path, 'w') as output_file:
                            json.dump(content, output_file, indent=4)
                            output_file.close()
                        return True
                    return False
                except NoTTYException:
                    return False
            # Don't update config file or retry as this doesn't seem to be a wincred issue
            return False

        content = {
            "auths": {
                login_server: {}
            }
        }
        try:
            os.makedirs(docker_directory)
        except OSError as e:
            logger.debug("Could not create docker directory '%s'. Exception: %s", docker_directory, str(e))
        with open(config_path, 'w') as output_file:
            json.dump(content, output_file, indent=4)
            output_file.close()
        return True

    return False


def _create_diagnostic_settings(cli_ctx, acr, workspace):
    from azure.mgmt.monitor import MonitorManagementClient
    from azure.mgmt.monitor.models import (DiagnosticSettingsResource, RetentionPolicy,
                                           LogSettings, MetricSettings)
    from azure.cli.core.commands.client_factory import get_mgmt_service_client

    client = get_mgmt_service_client(cli_ctx, MonitorManagementClient)
    def_retention_policy = RetentionPolicy(enabled=True, days=0)
    logs = [
        LogSettings(enabled=True, category="ContainerRegistryRepositoryEvents", retention_policy=def_retention_policy),
        LogSettings(enabled=True, category="ContainerRegistryLoginEvents", retention_policy=def_retention_policy)
    ]
    metrics = [MetricSettings(enabled=True, category="AllMetrics", retention_policy=def_retention_policy)]
    parameters = DiagnosticSettingsResource(workspace_id=workspace, metrics=metrics, logs=logs)

    client.diagnostic_settings.create_or_update(resource_uri=acr.id, parameters=parameters,
                                                name=DEF_DIAG_SETTINGS_NAME_TEMPLATE.format(acr.name))


def _configure_cmk(cmd, registry, resource_group_name, identity, key_encryption_key):
    from azure.cli.core.commands.client_factory import get_subscription_id

    if bool(identity) != bool(key_encryption_key):
        raise CLIError("Usage error: --identity and --key-encryption-key must be both supplied")

    identity = _ensure_identity_resource_id(subscription_id=get_subscription_id(cmd.cli_ctx),
                                            resource_group=resource_group_name,
                                            resource=identity)

    identity_client_id = resolve_identity_client_id(cmd.cli_ctx, identity)

    KeyVaultProperties, EncryptionProperty = cmd.get_models('KeyVaultProperties', 'EncryptionProperty')
    registry.encryption = EncryptionProperty(status='enabled', key_vault_properties=KeyVaultProperties(
        key_identifier=key_encryption_key, identity=identity_client_id))

    ResourceIdentityType, IdentityProperties = cmd.get_models('ResourceIdentityType', 'IdentityProperties')
    registry.identity = IdentityProperties(type=ResourceIdentityType.user_assigned,
                                           user_assigned_identities={identity: {}})


def assign_identity(cmd, client, registry_name, identities, resource_group_name=None):
    from azure.cli.core.commands.client_factory import get_subscription_id
    assign_system_identity, assign_user_identities = _analyze_identities(identities)
    registry, resource_group_name = get_registry_by_name(cmd.cli_ctx, registry_name, resource_group_name)

    IdentityProperties, ResourceIdentityType = cmd.get_models('IdentityProperties', 'ResourceIdentityType')

    # ensure registry.identity is set and is of type IdentityProperties
    registry.identity = registry.identity or IdentityProperties(type=ResourceIdentityType.none)

    if assign_system_identity and registry.identity.type.lower() != ResourceIdentityType.system_assigned.lower():
        registry.identity.type = (ResourceIdentityType.system_assigned
                                  if registry.identity.type.lower() == ResourceIdentityType.none.lower()
                                  else ResourceIdentityType.system_assigned_user_assigned)
    if assign_user_identities and registry.identity.type.lower() != ResourceIdentityType.user_assigned.lower():
        registry.identity.type = (ResourceIdentityType.user_assigned
                                  if registry.identity.type.lower() == ResourceIdentityType.none.lower()
                                  else ResourceIdentityType.system_assigned_user_assigned)

    if assign_user_identities:
        subscription_id = get_subscription_id(cmd.cli_ctx)
        registry.identity.user_assigned_identities = registry.identity.user_assigned_identities or {}

        for r in assign_user_identities:
            r = _ensure_identity_resource_id(subscription_id, resource_group_name, r)
            registry.identity.user_assigned_identities[r] = {}

    return client.begin_update(resource_group_name, registry_name, registry)


def show_identity(cmd, client, registry_name, resource_group_name=None):
    return acr_show(cmd, client, registry_name, resource_group_name).identity


def remove_identity(cmd, client, registry_name, identities, resource_group_name=None):
    from azure.cli.core.commands.client_factory import get_subscription_id
    remove_system_identity, remove_user_identities = _analyze_identities(identities)
    registry, resource_group_name = get_registry_by_name(cmd.cli_ctx, registry_name, resource_group_name)

    ResourceIdentityType = cmd.get_models('ResourceIdentityType')

    # if registry.identity is not set or is none, return the registry.
    if not registry.identity or registry.identity.type == ResourceIdentityType.none:
        raise CLIError("The registry {} has no system or user assigned identities.".format(registry_name))

    if remove_system_identity:
        if registry.identity.type.lower() == ResourceIdentityType.user_assigned.lower():
            raise CLIError("The registry does not have a system identity assigned.")
        _validate_cmk_identity_removal(registry, SYSTEM_ASSIGNED_IDENTITY_ALIAS, 'system')
        registry.identity.type = (ResourceIdentityType.none
                                  if registry.identity.type.lower() == ResourceIdentityType.system_assigned.lower()
                                  else ResourceIdentityType.user_assigned)
        # if we have no system assigned identitiy then set identity object to none
        registry.identity.principal_id = None
        registry.identity.tenant_id = None

    if remove_user_identities:
        subscription_id = get_subscription_id(cmd.cli_ctx)
        registry.identity.user_assigned_identities = registry.identity.user_assigned_identities or {}

        for id_to_remove in remove_user_identities:
            original_identity = id_to_remove
            was_removed = False

            id_to_remove = _ensure_identity_resource_id(subscription_id, resource_group_name, id_to_remove)

            # remove identity if it exists even if case is different
            for existing_identity in registry.identity.user_assigned_identities.copy():
                if existing_identity.lower() == id_to_remove.lower():
                    identity_properties = registry.identity.user_assigned_identities[existing_identity]
                    _validate_cmk_identity_removal(
                        registry, existing_identity,
                        identity_properties.client_id if identity_properties else None)
                    registry.identity.user_assigned_identities.pop(existing_identity)
                    was_removed = True
                    break

            if not was_removed:
                raise CLIError("The registry does not have specified user identity '{}' assigned, "
                               "so it cannot be removed.".format(original_identity))

        # all user assigned identities are gone
        if not registry.identity.user_assigned_identities:
            registry.identity.user_assigned_identities = None  # required for put
            registry.identity.type = (ResourceIdentityType.none
                                      if registry.identity.type.lower() == ResourceIdentityType.user_assigned.lower()
                                      else ResourceIdentityType.system_assigned)

    # this method should be named create_or_update as it calls the PUT method
    return client.begin_create(resource_group_name, registry_name, registry)


def show_encryption(cmd, client, registry_name, resource_group_name=None):
    return acr_show(cmd, client, registry_name, resource_group_name).encryption


def rotate_key(cmd, client, registry_name, identity=None, key_encryption_key=None, resource_group_name=None):
    registry, resource_group_name = get_registry_by_name(cmd.cli_ctx, registry_name, resource_group_name)
    if not registry.encryption or not registry.encryption.key_vault_properties:
        raise CLIError('usage error: key rotation is only applicable to registries with CMK enabled')
    if key_encryption_key:
        registry.encryption.key_vault_properties.key_identifier = key_encryption_key
    if identity:
        try:
            import uuid
            uuid.UUID(identity)
            client_id = identity
        except ValueError:
            from azure.cli.core.commands.client_factory import get_subscription_id
            if identity == SYSTEM_ASSIGNED_IDENTITY_ALIAS:
                client_id = 'system'  # reserved word on ACR service
            else:
                identity = _ensure_identity_resource_id(subscription_id=get_subscription_id(cmd.cli_ctx),
                                                        resource_group=resource_group_name,
                                                        resource=identity)
                client_id = resolve_identity_client_id(cmd.cli_ctx, identity)

        registry.encryption.key_vault_properties.identity = client_id

    return client.begin_update(resource_group_name, registry_name, registry)


def _validate_cmk_identity_removal(registry, identity, client_id):
    encryption = registry.encryption
    if not encryption or encryption.status.lower() != 'enabled':
        return

    key_vault_properties = encryption.key_vault_properties
    if not key_vault_properties or not key_vault_properties.identity:
        raise InvalidArgumentValueError(
            "Cannot remove identity '{}' because the registry's encryption identity is unavailable.".format(identity),
            recommendation="Inspect the registry's encryption settings before retrying.")

    encryption_identity = key_vault_properties.identity.lower()
    if encryption_identity == 'system' and identity != SYSTEM_ASSIGNED_IDENTITY_ALIAS:
        return

    if not client_id:
        raise InvalidArgumentValueError(
            "Cannot verify whether identity '{}' is used for encryption because its client ID is unavailable."
            .format(identity),
            recommendation="Inspect the registry's identity settings before retrying.")

    if encryption_identity == client_id.lower():
        raise InvalidArgumentValueError(
            "Identity '{}' is used for customer-managed encryption and cannot be removed.".format(identity),
            recommendation="Assign a replacement identity, switch encryption with "
                           "'az acr encryption rotate-key --identity', then remove the old identity.")


def _analyze_identities(identities):
    identities = identities or []
    return SYSTEM_ASSIGNED_IDENTITY_ALIAS in identities, [x for x in identities if x != SYSTEM_ASSIGNED_IDENTITY_ALIAS]


def _ensure_identity_resource_id(subscription_id, resource_group, resource):
    from azure.mgmt.core.tools import resource_id, is_valid_resource_id
    if is_valid_resource_id(resource):
        return resource
    return resource_id(subscription=subscription_id,
                       resource_group=resource_group,
                       namespace='Microsoft.ManagedIdentity',
                       type='userAssignedIdentities',
                       name=resource)


def list_private_link_resources(cmd, client, registry_name, resource_group_name=None):
    resource_group_name = get_resource_group_name_by_registry_name(cmd.cli_ctx, registry_name, resource_group_name)
    return client.list_private_link_resources(resource_group_name, registry_name)


def _configure_metadata_search(cmd, registry, enabled):
    MetadataSearch = cmd.get_models('MetadataSearch')
    registry.metadata_search = (MetadataSearch.enabled if enabled else MetadataSearch.disabled)


def _configure_domain_name_label_scope(cmd, registry, scope):
    registry.auto_generated_domain_name_label_scope = _get_domain_name_label_scope(cmd, scope)


def _get_domain_name_label_scope(cmd, scope):
    if DomainNameLabelScope := cmd.get_models('AutoGeneratedDomainNameLabelScope'):
        return DomainNameLabelScope(scope).value
    return DOMAIN_NAME_LABEL_SCOPE_UNSECURE


def _configure_role_assignment_mode(cmd, registry, role_assignment_mode):
    RoleAssignmentMode = cmd.get_models('RoleAssignmentMode')
    mode = RoleAssignmentMode.LEGACY_REGISTRY_PERMISSIONS
    if role_assignment_mode == AbacRoleAssignmentMode.ABAC.value:
        mode = RoleAssignmentMode.ABAC_REPOSITORY_PERMISSIONS
        logger.warning(
            "Warning: You have successfully updated the registry authentication mode to enable RBAC "
            "Registry + ABAC Repository Permissions. ACR Tasks within the registry that do not have "
            "an assigned identity for source registry access will not have data plane access to the "
            "registry. To configure source registry data plane access for your existing Tasks, you "
            "must explicitly assign an Entra identity for accessing the source registry using the "
            "'--source-registry-auth-id' flag in 'az acr task update'. Please refer to "
            "https://aka.ms/acr/auth/abac for more details.")
    registry.role_assignment_mode = mode


def _configure_regional_endpoints(cmd, registry, sku, regional_endpoints):
    RegionalEndpoints = cmd.get_models('RegionalEndpoints')

    if regional_endpoints == RegionalEndpoints.ENABLED and sku and sku not in get_premium_sku(cmd):
        raise CLIError(REGIONAL_ENDPOINTS_NOT_SUPPORTED)

    registry.regional_endpoints = regional_endpoints
