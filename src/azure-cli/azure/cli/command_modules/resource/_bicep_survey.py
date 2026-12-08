# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

from azure.cli.core import telemetry
from azure.cli.core._config import GLOBAL_CONFIG_DIR
from azure.cli.core.intercept_survey import (
    ERASE_IN_LINE,
    EXPERIENCE_PERIOD_IN_DAYS,
    GLOBAL_SURVEY_NOTE_PATH,
    NEW_LINE,
    PROMPT_INTERVAL_IN_DAYS,
    SURVEY_STYLE,
)
from azure.cli.core.style import print_styled_text
from knack.cli import CLI
from knack.events import EVENT_CLI_POST_EXECUTE
from knack.log import get_logger

_logger = get_logger(__name__)

BICEP_SURVEY_NOTE_NAME = "bicep_survey.json"
GLOBAL_BICEP_SURVEY_NOTE_PATH = os.path.join(GLOBAL_CONFIG_DIR, BICEP_SURVEY_NOTE_NAME)

AZ_SURVEY_BACKOFF_IN_DAYS = 30

BICEP_SURVEY_URL = "https://aka.ms/bicep-csat-cli"
BICEP_SURVEY_MESSAGE = (
    f"[Survey] Tell us what you think of Bicep. "
    f"This survey should take about 3 minutes: {BICEP_SURVEY_URL}"
)

_CI_ENV_VARS = (
    "TF_BUILD",
    "GITHUB_ACTIONS",
    "CI",
    "JENKINS_URL",
    "SYSTEM_TEAMFOUNDATIONCOLLECTIONURI",
)
_FALSY_ENV_VALUES = ("", "0", "false", "no", "off")
_FRACTIONAL_SECONDS_PATTERN = re.compile(r"\.(\d+)(?=[+-]\d{2}:\d{2}$|$)")

_BICEP_SURVEY_REGISTERED_KEY = "_bicep_survey_hook_registered"
_BICEP_SURVEY_PROMPTED_KEY = "_bicep_survey_prompted"


def _utc_now():
    return datetime.now(timezone.utc)


def _format_utc_timestamp(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc_timestamp(value):
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    text = _FRACTIONAL_SECONDS_PATTERN.sub(
        lambda match: "." + match.group(1)[:6].ljust(6, "0"),
        text,
    )
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _is_ci_environment():
    for env_var in _CI_ENV_VARS:
        value = os.environ.get(env_var)
        if value is not None and value.strip().lower() not in _FALSY_ENV_VALUES:
            return True
    return False


def _is_successful_execution(cli_ctx):
    if not isinstance(cli_ctx, CLI):
        return False
    data = getattr(cli_ctx, "data", None)
    if isinstance(data, dict):
        if data.get("completer_active", False) or data.get(_BICEP_SURVEY_PROMPTED_KEY, False):
            return False
    result = getattr(cli_ctx, "result", None)
    if result is None:
        return False
    return getattr(result, "exit_code", 1) == 0 and getattr(result, "error", None) is None


def _read_json_dict(path):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError) as ex:
        _logger.debug("Unable to read survey note '%s': %s", path, ex)
        return None
    return data if isinstance(data, dict) else None


def _should_skip_for_core_survey(utc_now):
    session = getattr(telemetry, "_session", None)
    if getattr(session, "show_survey_message", False):
        return True

    az_note = _read_json_dict(GLOBAL_SURVEY_NOTE_PATH)
    if az_note is None:
        return False

    last_prompt = _parse_utc_timestamp(az_note.get("last_prompt_time"))
    if last_prompt is not None and utc_now - last_prompt < timedelta(days=AZ_SURVEY_BACKOFF_IN_DAYS):
        return True

    next_prompt = _parse_utc_timestamp(az_note.get("next_prompt_time"))
    return next_prompt is not None and utc_now >= next_prompt


def _write_bicep_survey_note(note_path, survey_note):
    note_dir = os.path.dirname(note_path)
    if note_dir:
        os.makedirs(note_dir, exist_ok=True)
    with open(note_path, "w", encoding="utf-8") as f:
        json.dump(survey_note, f, indent=2)


def _check_and_prepare_bicep_survey_note(note_path, utc_now):
    grace_next_prompt = _format_utc_timestamp(utc_now + timedelta(days=EXPERIENCE_PERIOD_IN_DAYS))
    survey_note = _read_json_dict(note_path)
    if survey_note is None:
        _write_bicep_survey_note(note_path, {
            "last_prompt_time": "",
            "next_prompt_time": grace_next_prompt,
        })
        return None

    next_prompt_time = _parse_utc_timestamp(survey_note.get("next_prompt_time"))
    if next_prompt_time is None:
        survey_note.setdefault("last_prompt_time", "")
        survey_note["next_prompt_time"] = grace_next_prompt
        _write_bicep_survey_note(note_path, survey_note)
        return None

    return survey_note if utc_now >= next_prompt_time else None


def _print_bicep_survey_banner(cli_ctx):
    try:
        if getattr(cli_ctx, "enable_color", True):
            print_styled_text((SURVEY_STYLE, NEW_LINE))
            print_styled_text([
                (SURVEY_STYLE, BICEP_SURVEY_MESSAGE),
                (SURVEY_STYLE, ERASE_IN_LINE),
            ])
            print_styled_text((SURVEY_STYLE, NEW_LINE))
            return
    except Exception as ex:  # pylint: disable=broad-except
        _logger.debug("Styled Bicep survey banner failed; using plain stderr fallback: %s", ex)

    print(f"\n{BICEP_SURVEY_MESSAGE}\n", file=sys.stderr)


def _can_prompt_bicep_survey(cli_ctx):
    if not _is_successful_execution(cli_ctx):
        return False
    if sys.stderr is None or not hasattr(sys.stderr, "isatty") or not sys.stderr.isatty():
        return False
    if _is_ci_environment():
        return False
    return bool(cli_ctx.config.getboolean("core", "survey_message", True))


def prompt_bicep_survey_message(cli_ctx, **_kwargs):
    try:
        if not _can_prompt_bicep_survey(cli_ctx):
            return

        utc_now = _utc_now()
        if _should_skip_for_core_survey(utc_now):
            return

        survey_note = _check_and_prepare_bicep_survey_note(GLOBAL_BICEP_SURVEY_NOTE_PATH, utc_now)
        if survey_note is None:
            return

        survey_note["last_prompt_time"] = _format_utc_timestamp(utc_now)
        survey_note["next_prompt_time"] = _format_utc_timestamp(
            utc_now + timedelta(days=PROMPT_INTERVAL_IN_DAYS)
        )
        _write_bicep_survey_note(GLOBAL_BICEP_SURVEY_NOTE_PATH, survey_note)

        _print_bicep_survey_banner(cli_ctx)

        if isinstance(getattr(cli_ctx, "data", None), dict):
            cli_ctx.data[_BICEP_SURVEY_PROMPTED_KEY] = True
    except Exception as ex:  # pylint: disable=broad-except
        _logger.debug("Bicep survey prompt failed: %s", ex)


def register_bicep_survey_hook(cli_ctx):
    try:
        if not isinstance(cli_ctx, CLI):
            return
        data = getattr(cli_ctx, "data", None)
        if isinstance(data, dict):
            if data.get(_BICEP_SURVEY_REGISTERED_KEY, False):
                return
            data[_BICEP_SURVEY_REGISTERED_KEY] = True
        cli_ctx.register_event(EVENT_CLI_POST_EXECUTE, prompt_bicep_survey_message)
    except Exception as ex:  # pylint: disable=broad-except
        _logger.debug("Bicep survey hook registration failed: %s", ex)
