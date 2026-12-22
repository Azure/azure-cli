# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

# pylint: disable=line-too-long

import copy
import json
from datetime import timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime

from knack.log import get_logger
from azure.appconfiguration import (FeatureFilter,
                                    FeatureFlag,
                                    FeatureFlagConditions,
                                    FeatureFlagTelemetryConfiguration)
from azure.core import MatchConditions
from azure.core.exceptions import HttpResponseError, ResourceNotFoundError, ResourceModifiedError
from azure.cli.core.util import user_confirmation
import azure.cli.core.azclierror as CLIErrors

from ._constants import FeatureFlagConstants, SearchFilterOptions, TargetingFilterConstants, TimeWindowFilterConstants
from ._utils import get_appconfig_feature_flag_client

logger = get_logger(__name__)

# Enhanced feature flag commands #


def set_feature(cmd,
                feature_name=None,
                name=None,
                label=None,
                description=None,
                requirement_type=None,
                telemetry_enabled=None,
                tags=None,
                flag=None,
                yes=False,
                connection_string=None,
                auth_mode="key",
                endpoint=None):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)
    match_condition = MatchConditions.Unconditionally

    if flag is not None:
        # --flag mirrors the data-plane /ff schema (also emitted by 'show'), so deserialize it with the SDK.
        flag_to_load = {k: v for k, v in flag.items()
                        if k not in (FeatureFlagConstants.LAST_MODIFIED, "etag")}
        if feature_name is not None:
            flag_to_load[FeatureFlagConstants.NAME] = feature_name
        if FeatureFlagConstants.CONDITIONS in flag_to_load:
            flag_to_load[FeatureFlagConstants.CONDITIONS] = _encode_filter_parameters(flag_to_load[FeatureFlagConstants.CONDITIONS])
        feature_flag = FeatureFlag.from_dict(flag_to_load)
        if label is not None:
            feature_flag.label = label
        if tags is not None:
            feature_flag.tags = tags
    else:
        try:
            feature_flag = feature_flag_client.get_feature_flag(name=feature_name, label=label)
        except ResourceNotFoundError:
            feature_flag = None
        except HttpResponseError as exception:
            raise CLIErrors.AzureResponseError("Failed to retrieve enhanced feature flag from config store. " + str(exception))

        if feature_flag is None:
            feature_flag = FeatureFlag(name=feature_name, enabled=False, label=label)
            match_condition = MatchConditions.IfMissing
        else:
            match_condition = MatchConditions.IfNotModified

        if description is not None:
            feature_flag.description = description

        if requirement_type is not None:
            if feature_flag.conditions is None:
                feature_flag.conditions = FeatureFlagConditions()
            feature_flag.conditions.requirement_type = requirement_type

        if telemetry_enabled is not None:
            if feature_flag.telemetry is None:
                feature_flag.telemetry = FeatureFlagTelemetryConfiguration(enabled=telemetry_enabled)
            else:
                feature_flag.telemetry.enabled = telemetry_enabled

        if tags is not None:
            feature_flag.tags = tags

    entry = json.dumps(_serialize_feature_flag(feature_flag), indent=2, sort_keys=True, ensure_ascii=False, default=str)
    confirmation_message = "Are you sure you want to set the enhanced feature flag: \n" + entry + "\n"
    user_confirmation(confirmation_message, yes)

    try:
        updated_feature_flag = feature_flag_client.set_feature_flag(feature_flag, match_condition=match_condition)
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError(str(exception))

    return _serialize_feature_flag(updated_feature_flag)


def show_feature(cmd,
                 feature_name,
                 name=None,
                 label=None,
                 fields=None,
                 connection_string=None,
                 auth_mode="key",
                 endpoint=None):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)

    try:
        feature_flag = feature_flag_client.get_feature_flag(name=feature_name, label=label)
    except ResourceNotFoundError:
        feature_flag = None
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError(str(exception))

    if feature_flag is None:
        raise CLIErrors.ResourceNotFoundError("Enhanced feature flag '{}' with label '{}' does not exist.".format(feature_name, label))

    return _serialize_feature_flag(feature_flag, fields)


def list_feature(cmd,
                 feature_name=None,
                 name=None,
                 label=None,
                 fields=None,
                 all_=False,
                 top=None,
                 tags=None,
                 connection_string=None,
                 auth_mode="key",
                 endpoint=None):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)

    try:
        feature_flags = feature_flag_client.list_feature_flags(name_filter=feature_name,
                                                               label_filter=label,
                                                               tags_filter=tags)
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError("Failed to read enhanced feature flag(s) that match the specified feature and label. " + str(exception))

    result = []
    count = 0
    for feature_flag in feature_flags:
        result.append(_serialize_feature_flag(feature_flag, fields))
        count += 1
        if not all_ and count >= (top if top is not None else 100):
            break

    return result


def delete_feature(cmd,
                   feature_name,
                   name=None,
                   label=None,
                   tags=None,
                   yes=False,
                   connection_string=None,
                   auth_mode="key",
                   endpoint=None):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)

    try:
        feature_flags = feature_flag_client.list_feature_flags(
            name_filter=feature_name,
            label_filter=SearchFilterOptions.EMPTY_LABEL if label is None else label,
            tags_filter=tags)
        feature_flags = list(feature_flags)
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError("Failed to read enhanced feature flag(s) that match the specified feature, label and tags. " + str(exception))

    confirmation_message = "Found '{}' feature flags matching the specified feature, label, and tags. Are you sure you want to delete these feature flags?".format(len(feature_flags))
    user_confirmation(confirmation_message, yes)

    deleted_feature_flags = []
    exception_messages = []
    for feature_flag in feature_flags:
        try:
            deleted_feature_flag = feature_flag_client.delete_feature_flag(name=feature_flag.name,
                                                                           label=feature_flag.label,
                                                                           etag=feature_flag.etag,
                                                                           match_condition=MatchConditions.IfNotModified)
            if deleted_feature_flag is not None:
                deleted_feature_flags.append(_serialize_feature_flag(deleted_feature_flag))
        except ResourceModifiedError:
            exception_messages.append("Failed to delete feature flag '{}' with label '{}' due to a conflicting operation.".format(feature_flag.name, feature_flag.label))
        except HttpResponseError as exception:
            exception_messages.append(str(exception))

    # Log errors if partially succeeded
    if exception_messages:
        if deleted_feature_flags:
            logger.error('Delete operation partially failed. The following error(s) occurred:\n%s\n',
                         json.dumps(exception_messages, indent=2, ensure_ascii=False))
        else:
            raise CLIErrors.AzureResponseError('Delete operation failed. \n' + json.dumps(exception_messages, indent=2, ensure_ascii=False))

    return deleted_feature_flags


def enable_feature(cmd,
                   feature_name,
                   name=None,
                   label=None,
                   yes=False,
                   connection_string=None,
                   auth_mode="key",
                   endpoint=None):
    return _set_feature_state(cmd, feature_name, enabled=True, name=name, label=label, yes=yes,
                              connection_string=connection_string, auth_mode=auth_mode, endpoint=endpoint)


def disable_feature(cmd,
                    feature_name,
                    name=None,
                    label=None,
                    yes=False,
                    connection_string=None,
                    auth_mode="key",
                    endpoint=None):
    return _set_feature_state(cmd, feature_name, enabled=False, name=name, label=label, yes=yes,
                              connection_string=connection_string, auth_mode=auth_mode, endpoint=endpoint)


def set_audience(cmd,
                 feature_name,
                 name=None,
                 label=None,
                 default_percentage=None,
                 users=None,
                 groups=None,
                 excluded_users=None,
                 excluded_groups=None,
                 yes=False,
                 connection_string=None,
                 auth_mode="key",
                 endpoint=None):
    def update(audience):
        if default_percentage is not None:
            audience[_get_key(audience, TargetingFilterConstants.DEFAULT_ROLLOUT_PERCENTAGE)] = default_percentage

        if users is not None:
            audience[_get_key(audience, TargetingFilterConstants.USERS)] = users

        if groups is not None:
            audience[_get_key(audience, TargetingFilterConstants.GROUPS)] = groups

        if excluded_users is not None:
            exclusion = _get_exclusion(audience, add_if_missing=bool(excluded_users))
            exclusion[_get_key(exclusion, TargetingFilterConstants.USERS)] = excluded_users

        if excluded_groups is not None:
            exclusion = _get_exclusion(audience, add_if_missing=bool(excluded_groups))
            exclusion[_get_key(exclusion, TargetingFilterConstants.GROUPS)] = excluded_groups

    # Clearing a list doesn't add a targeting filter.
    add_filter = default_percentage is not None or any((users, groups, excluded_users, excluded_groups))
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint, update, add_filter)


def add_audience_users(cmd,
                       feature_name,
                       users,
                       name=None,
                       label=None,
                       yes=False,
                       connection_string=None,
                       auth_mode="key",
                       endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _add_names(audience, TargetingFilterConstants.USERS, users),
                            add_filter=bool(users))


def remove_audience_users(cmd,
                          feature_name,
                          users,
                          name=None,
                          label=None,
                          yes=False,
                          connection_string=None,
                          auth_mode="key",
                          endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _remove_names(audience, TargetingFilterConstants.USERS, users),
                            add_filter=False)


def add_audience_groups(cmd,
                        feature_name,
                        groups,
                        name=None,
                        label=None,
                        yes=False,
                        connection_string=None,
                        auth_mode="key",
                        endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _add_groups(audience, groups),
                            add_filter=bool(groups))


def remove_audience_groups(cmd,
                           feature_name,
                           groups,
                           name=None,
                           label=None,
                           yes=False,
                           connection_string=None,
                           auth_mode="key",
                           endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _remove_groups(audience, groups),
                            add_filter=False)


def add_audience_excluded_users(cmd,
                                feature_name,
                                users,
                                name=None,
                                label=None,
                                yes=False,
                                connection_string=None,
                                auth_mode="key",
                                endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _add_names(_get_exclusion(audience, add_if_missing=bool(users)), TargetingFilterConstants.USERS, users),
                            add_filter=bool(users))


def remove_audience_excluded_users(cmd,
                                   feature_name,
                                   users,
                                   name=None,
                                   label=None,
                                   yes=False,
                                   connection_string=None,
                                   auth_mode="key",
                                   endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _remove_names(_get_exclusion(audience, add_if_missing=False), TargetingFilterConstants.USERS, users),
                            add_filter=False)


def add_audience_excluded_groups(cmd,
                                 feature_name,
                                 groups,
                                 name=None,
                                 label=None,
                                 yes=False,
                                 connection_string=None,
                                 auth_mode="key",
                                 endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _add_names(_get_exclusion(audience, add_if_missing=bool(groups)), TargetingFilterConstants.GROUPS, groups),
                            add_filter=bool(groups))


def remove_audience_excluded_groups(cmd,
                                    feature_name,
                                    groups,
                                    name=None,
                                    label=None,
                                    yes=False,
                                    connection_string=None,
                                    auth_mode="key",
                                    endpoint=None):
    return _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint,
                            lambda audience: _remove_names(_get_exclusion(audience, add_if_missing=False), TargetingFilterConstants.GROUPS, groups),
                            add_filter=False)


def set_schedule(cmd,
                 feature_name,
                 name=None,
                 label=None,
                 start=None,
                 end=None,
                 yes=False,
                 connection_string=None,
                 auth_mode="key",
                 endpoint=None):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)
    feature_flag = _get_feature_flag(feature_flag_client, feature_name, label)
    original = _snapshot(feature_flag)

    time_window_filter = _find_filter(feature_flag, TimeWindowFilterConstants.NAME)
    if time_window_filter is None:
        if not start and not end:
            # Only "" values were given, so there is nothing to remove.
            return _serialize_feature_flag(feature_flag)
        time_window_filter = _add_filter(feature_flag, TimeWindowFilterConstants.NAME)

    parameters = dict(time_window_filter.parameters or {})
    # A recurrence needs both a start and an end time, plus rules that this command doesn't check, so leave it to the portal or --flag.
    if parameters.get(_get_key(parameters, TimeWindowFilterConstants.RECURRENCE)):
        raise CLIErrors.ValidationError(
            "Enhanced feature flag '{}' has a recurring time window, which this command doesn't support. Use the Azure portal or 'az appconfig enhanced-feature-flag set --flag' to update it.".format(feature_flag.name))

    for key, value in ((TimeWindowFilterConstants.START, start), (TimeWindowFilterConstants.END, end)):
        key = _get_key(parameters, key)
        if value == "":
            parameters.pop(key, None)
        elif value is not None:
            parameters[key] = _format_time(value)

    start_value = parameters.get(_get_key(parameters, TimeWindowFilterConstants.START))
    end_value = parameters.get(_get_key(parameters, TimeWindowFilterConstants.END))
    if not start_value and not end_value:
        raise CLIErrors.RequiredArgumentMissingError("The schedule needs a start or an end time.")

    start_time = _parse_time(start_value)
    end_time = _parse_time(end_value)
    if start_time is not None and end_time is not None and end_time <= start_time:
        raise CLIErrors.InvalidArgumentValueError("The end time must be later than the start time.")

    time_window_filter.parameters = parameters

    return _update_feature_flag(feature_flag_client, feature_flag, original, yes)


def enable_telemetry(cmd,
                     feature_name,
                     name=None,
                     label=None,
                     yes=False,
                     connection_string=None,
                     auth_mode="key",
                     endpoint=None):
    return _set_telemetry_state(cmd, feature_name, True, name, label, yes, connection_string, auth_mode, endpoint)


def disable_telemetry(cmd,
                      feature_name,
                      name=None,
                      label=None,
                      yes=False,
                      connection_string=None,
                      auth_mode="key",
                      endpoint=None):
    return _set_telemetry_state(cmd, feature_name, False, name, label, yes, connection_string, auth_mode, endpoint)


def _set_feature_state(cmd, feature_name, enabled, name, label, yes, connection_string, auth_mode, endpoint):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)

    try:
        feature_flag = feature_flag_client.get_feature_flag(name=feature_name, label=label)
    except ResourceNotFoundError:
        feature_flag = None
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError("Failed to retrieve enhanced feature flag from config store. " + str(exception))

    if feature_flag is None:
        raise CLIErrors.ResourceNotFoundError("Enhanced feature flag '{}' with label '{}' not found.".format(feature_name, label))

    feature_flag.enabled = enabled
    action = "enable" if enabled else "disable"
    confirmation_message = "Are you sure you want to {} this enhanced feature flag '{}'?".format(action, feature_name)
    user_confirmation(confirmation_message, yes)

    try:
        updated_feature_flag = feature_flag_client.set_feature_flag(feature_flag, match_condition=MatchConditions.IfNotModified)
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError(str(exception))

    return _serialize_feature_flag(updated_feature_flag)


def _encode_filter_parameters(conditions):
    # Filter parameter values are strings in the data-plane API.
    # Encode other JSON values, such as the Audience object of a targeting filter, as JSON strings.
    # Otherwise the SDK converts them with str(), which is not JSON.
    if not isinstance(conditions, dict) or not isinstance(conditions.get(FeatureFlagConstants.FILTERS), list):
        return conditions

    filters = []
    for feature_filter in conditions[FeatureFlagConstants.FILTERS]:
        parameters = feature_filter.get(FeatureFlagConstants.FILTER_PARAMETERS) if isinstance(feature_filter, dict) else None
        if isinstance(parameters, dict):
            feature_filter = {
                **feature_filter,
                FeatureFlagConstants.FILTER_PARAMETERS: {key: _encode_filter_parameter(value) for key, value in parameters.items()}
            }
        filters.append(feature_filter)

    return {**conditions, FeatureFlagConstants.FILTERS: filters}


def _encode_filter_parameter(value):
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False)


def _get_feature_flag(feature_flag_client, feature_name, label):
    try:
        feature_flag = feature_flag_client.get_feature_flag(name=feature_name, label=label)
    except ResourceNotFoundError:
        feature_flag = None
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError("Failed to retrieve enhanced feature flag from config store. " + str(exception))

    if feature_flag is None:
        raise CLIErrors.ResourceNotFoundError("Enhanced feature flag '{}' with label '{}' not found.".format(feature_name, label))

    return feature_flag


def _find_filter(feature_flag, filter_name):
    # Match the filter name without case, with or without the "Microsoft." prefix.
    accepted_names = (filter_name.lower(), filter_name.split('.')[-1].lower())

    filters = (feature_flag.conditions.filters if feature_flag.conditions is not None else None) or []
    matches = [feature_filter for feature_filter in filters
               if feature_filter.name and feature_filter.name.lower() in accepted_names]

    if len(matches) > 1:
        raise CLIErrors.ValidationError(
            "Enhanced feature flag '{}' has more than one {} filter. Use 'az appconfig enhanced-feature-flag set --flag' to update it.".format(feature_flag.name, filter_name))

    return matches[0] if matches else None


def _add_filter(feature_flag, filter_name):
    if feature_flag.conditions is None:
        feature_flag.conditions = FeatureFlagConditions()

    feature_filter = FeatureFilter(name=filter_name, parameters={})
    feature_flag.conditions.filters = (feature_flag.conditions.filters or []) + [feature_filter]
    return feature_filter


def _update_audience(cmd, feature_name, name, label, yes, connection_string, auth_mode, endpoint, update, add_filter):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)
    feature_flag = _get_feature_flag(feature_flag_client, feature_name, label)
    original = _snapshot(feature_flag)

    targeting_filter = _find_filter(feature_flag, TargetingFilterConstants.NAME)
    new_filter = targeting_filter is None
    if new_filter:
        if not add_filter:
            return _serialize_feature_flag(feature_flag)
        targeting_filter = _add_filter(feature_flag, TargetingFilterConstants.NAME)

    audience = _load_audience(feature_flag, targeting_filter)
    updated_audience = copy.deepcopy(audience)
    update(updated_audience)

    if new_filter or updated_audience != audience:
        parameters = dict(targeting_filter.parameters or {})
        parameters[_get_key(parameters, TargetingFilterConstants.AUDIENCE)] = json.dumps(updated_audience, separators=(',', ':'), ensure_ascii=False)
        targeting_filter.parameters = parameters

    return _update_feature_flag(feature_flag_client, feature_flag, original, yes)


def _load_audience(feature_flag, targeting_filter):
    parameters = targeting_filter.parameters or {}
    value = parameters.get(_get_key(parameters, TargetingFilterConstants.AUDIENCE))
    if value is None:
        return {TargetingFilterConstants.USERS: [],
                TargetingFilterConstants.GROUPS: [],
                TargetingFilterConstants.DEFAULT_ROLLOUT_PERCENTAGE: 0}

    try:
        audience = json.loads(value)
    except (TypeError, ValueError):
        audience = None

    if not isinstance(audience, dict):
        raise CLIErrors.ValidationError(
            "The Audience of the targeting filter in enhanced feature flag '{}' is not a JSON object. Use 'az appconfig enhanced-feature-flag set --flag' to fix it.".format(feature_flag.name))

    return audience


def _get_key(mapping, key):
    # Match an existing key without case, so that the update keeps its casing and doesn't add a duplicate key.
    return next((existing for existing in mapping if existing.lower() == key.lower()), key)


def _get_exclusion(audience, add_if_missing):
    key = _get_key(audience, TargetingFilterConstants.EXCLUSION)
    if not isinstance(audience.get(key), dict):
        if not add_if_missing:
            # There is nothing to remove or clear, so return an empty exclusion that isn't saved.
            return {}
        audience[key] = {TargetingFilterConstants.USERS: [], TargetingFilterConstants.GROUPS: []}

    return audience[key]


def _add_names(container, key, names):
    key = _get_key(container, key)
    existing = container.get(key) if isinstance(container.get(key), list) else []
    added = [item for item in names if item not in existing]
    if added:
        container[key] = existing + added


def _remove_names(container, key, names):
    key = _get_key(container, key)
    if isinstance(container.get(key), list):
        container[key] = [item for item in container[key] if item not in names]


def _add_groups(audience, groups):
    key = _get_key(audience, TargetingFilterConstants.GROUPS)
    existing = audience.get(key) if isinstance(audience.get(key), list) else []
    for group in groups:
        group_name = group[TargetingFilterConstants.GROUP_NAME]
        match = next((item for item in existing if _get_group_name(item) == group_name), None)
        if match is None:
            existing.append(group)
        else:
            # The group is already in the audience, so only its percentage changes.
            match[_get_key(match, TargetingFilterConstants.GROUP_ROLLOUT_PERCENTAGE)] = group[TargetingFilterConstants.GROUP_ROLLOUT_PERCENTAGE]

    if groups:
        audience[key] = existing


def _remove_groups(audience, group_names):
    key = _get_key(audience, TargetingFilterConstants.GROUPS)
    if isinstance(audience.get(key), list):
        audience[key] = [item for item in audience[key] if _get_group_name(item) not in group_names]


def _get_group_name(group):
    return group.get(_get_key(group, TargetingFilterConstants.GROUP_NAME)) if isinstance(group, dict) else None


def _set_telemetry_state(cmd, feature_name, enabled, name, label, yes, connection_string, auth_mode, endpoint):
    feature_flag_client = get_appconfig_feature_flag_client(cmd, name, connection_string, auth_mode, endpoint)
    feature_flag = _get_feature_flag(feature_flag_client, feature_name, label)
    original = _snapshot(feature_flag)

    if feature_flag.telemetry is not None:
        feature_flag.telemetry.enabled = enabled
    elif enabled:
        feature_flag.telemetry = FeatureFlagTelemetryConfiguration(enabled=True)

    confirmation_message = "Are you sure you want to {} telemetry for the enhanced feature flag '{}'?".format("enable" if enabled else "disable", feature_name)
    return _update_feature_flag(feature_flag_client, feature_flag, original, yes, confirmation_message)


def _snapshot(feature_flag):
    return json.dumps(_serialize_feature_flag(feature_flag), sort_keys=True, default=str)


def _update_feature_flag(feature_flag_client, feature_flag, original, yes, confirmation_message=None):
    # Don't write the flag if the command didn't change it, e.g. when removing a user who isn't in the audience.
    if _snapshot(feature_flag) == original:
        return _serialize_feature_flag(feature_flag)

    if confirmation_message is None:
        entry = json.dumps(_serialize_feature_flag(feature_flag), indent=2, sort_keys=True, ensure_ascii=False, default=str)
        confirmation_message = "Are you sure you want to set the enhanced feature flag: \n" + entry + "\n"
    user_confirmation(confirmation_message, yes)

    try:
        updated_feature_flag = feature_flag_client.set_feature_flag(feature_flag, match_condition=MatchConditions.IfNotModified)
    except ResourceModifiedError:
        raise CLIErrors.AzureResponseError("Enhanced feature flag '{}' was changed by another operation. Run the command again.".format(feature_flag.name))
    except HttpResponseError as exception:
        raise CLIErrors.AzureResponseError(str(exception))

    return _serialize_feature_flag(updated_feature_flag)


def _format_time(value):
    # The time window filter uses the RFC 1123 format.
    # Keep the given offset, and write UTC as GMT.
    if value.utcoffset() == timedelta(0):
        return format_datetime(value.astimezone(timezone.utc), usegmt=True)
    return format_datetime(value)


def _parse_time(value):
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _serialize_feature_flag(feature_flag, fields=None):
    result = {
        FeatureFlagConstants.NAME: feature_flag.name,
        FeatureFlagConstants.ENABLED: feature_flag.enabled,
        FeatureFlagConstants.LABEL: feature_flag.label,
        FeatureFlagConstants.DESCRIPTION: feature_flag.description,
        FeatureFlagConstants.CONDITIONS: feature_flag.conditions.as_dict() if feature_flag.conditions is not None else None,
        FeatureFlagConstants.VARIANTS: [variant.as_dict() for variant in feature_flag.variants] if feature_flag.variants is not None else None,
        FeatureFlagConstants.ALLOCATION: feature_flag.allocation.as_dict() if feature_flag.allocation is not None else None,
        FeatureFlagConstants.TELEMETRY: feature_flag.telemetry.as_dict() if feature_flag.telemetry is not None else None,
        FeatureFlagConstants.TAGS: feature_flag.tags,
        FeatureFlagConstants.LAST_MODIFIED: feature_flag.last_modified,
    }

    if fields:
        return {field: result[field] for field in fields if field in result}

    return result
