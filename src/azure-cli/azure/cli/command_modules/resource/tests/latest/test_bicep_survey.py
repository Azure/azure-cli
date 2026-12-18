# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from knack.events import EVENT_CLI_POST_EXECUTE
from knack.util import CommandResultItem

from azure.cli.command_modules.resource import _bicep_survey
from azure.cli.command_modules.resource._bicep import BicepInstallation, run_bicep_command
from azure.cli.command_modules.resource._bicep_survey import (
    BICEP_SURVEY_MESSAGE,
    BICEP_SURVEY_URL,
    register_bicep_survey_hook,
)
from azure.cli.command_modules.resource.custom import (
    _prepare_stacks_templates_and_parameters,
    _process_template_file,
    export_group_as_template,
)
from azure.cli.core.mock import DummyCli
import semver


class _TTYStringIO(io.StringIO):
    def __init__(self, is_tty=True):
        super().__init__()
        self._is_tty = is_tty

    def isatty(self):
        return self._is_tty


class TestBicepSurvey(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = temp_dir.name
        self.bicep_note_path = os.path.join(self.root, "bicep_survey.json")
        self.az_note_path = os.path.join(self.root, "az_survey.json")
        self.fixed_now = datetime(2026, 12, 8, 22, 15, 0, tzinfo=timezone.utc)

        self.cli_ctx = DummyCli(random_config_dir=True)
        self.cli_ctx.enable_color = False
        self.cli_ctx.result = CommandResultItem(None, exit_code=0)

        self.stderr = _TTYStringIO(is_tty=True)
        self.stdout = _TTYStringIO(is_tty=True)

        env_patcher = mock.patch.dict(os.environ)
        env_patcher.start()
        self.addCleanup(env_patcher.stop)
        for env_var in _bicep_survey._CI_ENV_VARS:
            os.environ.pop(env_var, None)

        for target, replacement in (
            ("azure.cli.command_modules.resource._bicep_survey.GLOBAL_BICEP_SURVEY_NOTE_PATH", self.bicep_note_path),
            ("azure.cli.command_modules.resource._bicep_survey.GLOBAL_SURVEY_NOTE_PATH", self.az_note_path),
            ("azure.cli.command_modules.resource._bicep_survey._utc_now", lambda: self.fixed_now),
            ("sys.stderr", self.stderr),
            ("sys.stdout", self.stdout),
        ):
            patcher = mock.patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

        session_stub = SimpleNamespace(show_survey_message=False)
        session_patcher = mock.patch("azure.cli.command_modules.resource._bicep_survey.telemetry._session", session_stub)
        self.telemetry_session = session_patcher.start()
        self.addCleanup(session_patcher.stop)

    def _write_json(self, path, payload):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f)

    def _read_json(self, path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def test_first_run_initializes_three_day_grace_period_without_prompting(self):
        register_bicep_survey_hook(self.cli_ctx)
        self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)

        self.assertEqual("", self.stderr.getvalue())
        self.assertEqual(
            {
                "last_prompt_time": "",
                "next_prompt_time": "2026-12-11T22:15:00Z",
            },
            self._read_json(self.bicep_note_path),
        )

    def test_prompts_when_due_updates_180_day_cooldown_and_preserves_unknown_keys(self):
        self._write_json(
            self.bicep_note_path,
            {
                "last_prompt_time": "2026-05-01T10:00:00.1234567Z",
                "next_prompt_time": "2026-12-08T22:15:00Z",
                "source": "vscode-bicep",
            },
        )

        register_bicep_survey_hook(self.cli_ctx)
        self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)

        self.assertIn(BICEP_SURVEY_MESSAGE, self.stderr.getvalue())
        self.assertIn(BICEP_SURVEY_URL, self.stderr.getvalue())
        self.assertEqual("", self.stdout.getvalue())
        self.assertEqual(
            {
                "last_prompt_time": "2026-12-08T22:15:00Z",
                "next_prompt_time": "2027-06-06T22:15:00Z",
                "source": "vscode-bicep",
            },
            self._read_json(self.bicep_note_path),
        )

    def test_skips_during_180_day_cooldown_and_accepts_timestamps_without_z_or_with_fractions(self):
        for timestamp in (
            "2026-12-09T00:00:00",
            "2026-12-09T00:00:00Z",
            "2026-12-09T00:00:00.250Z",
            "2026-12-09T00:00:00.1234567Z",
        ):
            with self.subTest(next_prompt_time=timestamp):
                self._write_json(
                    self.bicep_note_path,
                    {
                        "last_prompt_time": "2026-06-12T00:00:00",
                        "next_prompt_time": timestamp,
                    },
                )
                cli_ctx = DummyCli(random_config_dir=True)
                cli_ctx.enable_color = False
                cli_ctx.result = CommandResultItem(None, exit_code=0)

                register_bicep_survey_hook(cli_ctx)
                cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)

                self.assertEqual("", self.stderr.getvalue())

    def test_skips_when_stderr_not_tty_or_in_ci_environment(self):
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )

        non_tty_stderr = _TTYStringIO(is_tty=False)
        with mock.patch("sys.stderr", non_tty_stderr):
            register_bicep_survey_hook(self.cli_ctx)
            self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertEqual("", non_tty_stderr.getvalue())

        for env_var, env_val in (
            ("TF_BUILD", "True"),
            ("GITHUB_ACTIONS", "true"),
            ("CI", "1"),
            ("JENKINS_URL", "https://jenkins.example.com"),
            ("SYSTEM_TEAMFOUNDATIONCOLLECTIONURI", "https://dev.azure.com/contoso/"),
        ):
            with self.subTest(env_var=env_var):
                cli_ctx = DummyCli(random_config_dir=True)
                cli_ctx.enable_color = False
                cli_ctx.result = CommandResultItem(None, exit_code=0)
                with mock.patch.dict(os.environ, {env_var: env_val}):
                    register_bicep_survey_hook(cli_ctx)
                    cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
                self.assertEqual("", self.stderr.getvalue())

        # Falsy CI variable values should not suppress the prompt
        falsy_ctx = DummyCli(random_config_dir=True)
        falsy_ctx.enable_color = False
        falsy_ctx.result = CommandResultItem(None, exit_code=0)
        with mock.patch.dict(os.environ, {"CI": "false", "GITHUB_ACTIONS": "0", "TF_BUILD": ""}):
            register_bicep_survey_hook(falsy_ctx)
            falsy_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertIn(BICEP_SURVEY_MESSAGE, self.stderr.getvalue())

    def test_respects_core_survey_message_opt_out(self):
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )
        self.cli_ctx.config.set_value("core", "survey_message", "false")

        register_bicep_survey_hook(self.cli_ctx)
        self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)

        self.assertEqual("", self.stderr.getvalue())

    def test_backs_off_for_core_az_survey_within_30_days_or_same_invocation(self):
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )

        # 1. Core intercept_survey already prompted on this invocation
        self.telemetry_session.show_survey_message = True
        register_bicep_survey_hook(self.cli_ctx)
        self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertEqual("", self.stderr.getvalue())
        self.telemetry_session.show_survey_message = False

        # 2. az_survey.json prompted 15 days ago (< 30 days)
        self._write_json(
            self.az_note_path,
            {
                "last_prompt_time": "2026-11-23T22:15:00",
                "next_prompt_time": "2027-05-22T22:15:00",
            },
        )
        cli_ctx_recent = DummyCli(random_config_dir=True)
        cli_ctx_recent.enable_color = False
        cli_ctx_recent.result = CommandResultItem(None, exit_code=0)
        register_bicep_survey_hook(cli_ctx_recent)
        cli_ctx_recent.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertEqual("", self.stderr.getvalue())

        # 3. az_survey.json prompted 31 days ago (>= 30 days) and not due now -> allowed
        self._write_json(
            self.az_note_path,
            {
                "last_prompt_time": "2026-11-07T22:15:00",
                "next_prompt_time": "2027-05-06T22:15:00",
            },
        )
        cli_ctx_allowed = DummyCli(random_config_dir=True)
        cli_ctx_allowed.enable_color = False
        cli_ctx_allowed.result = CommandResultItem(None, exit_code=0)
        register_bicep_survey_hook(cli_ctx_allowed)
        cli_ctx_allowed.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertIn(BICEP_SURVEY_MESSAGE, self.stderr.getvalue())

    def test_run_bicep_command_defers_banner_until_successful_post_execute(self):
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )
        installation = BicepInstallation(semver.VersionInfo.parse("0.31.92"), "bicep")

        with mock.patch("azure.cli.command_modules.resource._bicep._run_command", return_value='{"$schema": "test"}'):
            output = run_bicep_command(self.cli_ctx, ["build", "--stdout", "main.bicep"], installation=installation)

        # Nothing printed mid-execution
        self.assertEqual('{"$schema": "test"}', output)
        self.assertEqual("", self.stderr.getvalue())
        self.assertEqual("", self.stdout.getvalue())

        # Failed command execution suppresses the banner
        failed_ctx = DummyCli(random_config_dir=True)
        failed_ctx.enable_color = False
        failed_ctx.result = CommandResultItem(None, error=RuntimeError("boom"), exit_code=1)
        register_bicep_survey_hook(failed_ctx)
        failed_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertEqual("", self.stderr.getvalue())

        # Successful post-execute prints once to stderr
        self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertIn(BICEP_SURVEY_MESSAGE, self.stderr.getvalue())
        self.assertEqual("", self.stdout.getvalue())

    def test_survey_io_failure_never_raises(self):
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )
        register_bicep_survey_hook(self.cli_ctx)
        with mock.patch(
            "azure.cli.command_modules.resource._bicep_survey._write_bicep_survey_note",
            side_effect=OSError("read-only filesystem"),
        ):
            self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)

        self.assertEqual("", self.stderr.getvalue())

    def test_styled_banner_uses_survey_style_and_falls_back_to_stderr(self):
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )
        styled_ctx = DummyCli(random_config_dir=True)
        styled_ctx.enable_color = True
        styled_ctx.result = CommandResultItem(None, exit_code=0)

        with mock.patch("azure.cli.command_modules.resource._bicep_survey.print_styled_text") as styled_mock:
            register_bicep_survey_hook(styled_ctx)
            styled_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
            self.assertEqual(3, styled_mock.call_count)
            middle_call_arg = styled_mock.call_args_list[1].args[0]
            self.assertEqual(BICEP_SURVEY_MESSAGE, middle_call_arg[0][1])

        # Fallback to plain stderr if print_styled_text fails
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )
        fallback_ctx = DummyCli(random_config_dir=True)
        fallback_ctx.enable_color = True
        fallback_ctx.result = CommandResultItem(None, exit_code=0)
        with mock.patch(
            "azure.cli.command_modules.resource._bicep_survey.print_styled_text",
            side_effect=RuntimeError("terminal style failure"),
        ):
            register_bicep_survey_hook(fallback_ctx)
            fallback_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertIn(BICEP_SURVEY_MESSAGE, self.stderr.getvalue())

    def test_non_bicep_json_commands_do_not_trigger_survey(self):
        self._write_json(
            self.bicep_note_path,
            {"last_prompt_time": "", "next_prompt_time": "2026-12-01T00:00:00Z"},
        )
        arm_json_path = os.path.join(self.root, "template.json")
        self._write_json(
            arm_json_path,
            {
                "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
                "contentVersion": "1.0.0.0",
                "resources": [],
            },
        )
        cmd = SimpleNamespace(cli_ctx=self.cli_ctx)

        _process_template_file(cmd, arm_json_path, "resourceGroup")
        self.assertNotIn(_bicep_survey._BICEP_SURVEY_REGISTERED_KEY, self.cli_ctx.data)

        stack_props = SimpleNamespace(template=None, template_link=None)
        stack_cmd = SimpleNamespace(cli_ctx=self.cli_ctx)
        _prepare_stacks_templates_and_parameters(
            stack_cmd,
            "resourceGroup",
            stack_props,
            arm_json_path,
            None,
            None,
            None,
            None,
        )
        self.assertNotIn(_bicep_survey._BICEP_SURVEY_REGISTERED_KEY, self.cli_ctx.data)

        self.cli_ctx.raise_event(EVENT_CLI_POST_EXECUTE)
        self.assertEqual("", self.stderr.getvalue())

    def test_group_export_triggers_only_for_bicep_format(self):
        rcf = mock.MagicMock()
        poller_result = SimpleNamespace(error=None, template={"resources": []}, output="resource stg ...")
        export_cmd = mock.MagicMock()
        export_cmd.cli_ctx = self.cli_ctx
        export_cmd.supported_api_version.return_value = True

        with mock.patch("azure.cli.command_modules.resource.custom._resource_client_factory", return_value=rcf), \
                mock.patch("azure.cli.command_modules.resource.custom.LongRunningOperation", return_value=lambda _: poller_result):
            json_out = export_group_as_template(export_cmd, "my-rg", export_format="json")
            self.assertEqual({"resources": []}, json_out)
            self.assertNotIn(_bicep_survey._BICEP_SURVEY_REGISTERED_KEY, self.cli_ctx.data)

            poller_result.error = SimpleNamespace(message="export warning", details=[])
            err_out = export_group_as_template(export_cmd, "my-rg", export_format="bicep")
            self.assertEqual("resource stg ...", err_out)
            self.assertNotIn(_bicep_survey._BICEP_SURVEY_REGISTERED_KEY, self.cli_ctx.data)

            poller_result.error = None
            bicep_out = export_group_as_template(export_cmd, "my-rg", export_format="bicep")
            self.assertEqual("resource stg ...", bicep_out)
            self.assertTrue(self.cli_ctx.data.get(_bicep_survey._BICEP_SURVEY_REGISTERED_KEY))


if __name__ == "__main__":
    unittest.main()
