# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import io
import os
import tarfile
import unittest
import zipfile
from unittest.mock import MagicMock, Mock, mock_open, patch

from azure.cli.command_modules.containerapp import _up_utils, _utils
from azure.cli.command_modules.containerapp._up_utils import ContainerApp
from azure.cli.core.azclierror import CLIError, ValidationError


class ContainerAppBuildpackTests(unittest.TestCase):
    @patch.object(_utils, "get_safe_executable_path", return_value=r"C:\Program Files\Docker\docker.exe")
    @patch.object(_utils.subprocess, "Popen")
    def test_docker_probe_uses_safe_path(self, popen, resolve):
        for returncode in (0, 1):
            with self.subTest(returncode=returncode):
                popen.reset_mock()
                process = popen.return_value.__enter__.return_value
                process.communicate.return_value = (b"", b"")
                process.returncode = returncode

                self.assertEqual(_utils.is_docker_running(), returncode == 0)

                popen.assert_called_once_with(
                    [resolve.return_value, "stats", "--no-stream"],
                    stdout=_utils.subprocess.PIPE, stderr=_utils.subprocess.PIPE)
        resolve.assert_called_with("docker")

    @patch.object(_utils, "get_safe_executable_path", return_value=None)
    @patch.object(_utils.subprocess, "Popen")
    def test_docker_probe_missing_safe_path_does_not_launch(self, popen, resolve):
        self.assertFalse(_utils.is_docker_running())
        resolve.assert_called_once_with("docker")
        popen.assert_not_called()

    @patch.object(_utils, "get_safe_executable_path", return_value=r"C:\Docker\docker.exe")
    @patch.object(_utils.subprocess, "Popen")
    def test_docker_probe_launch_failure(self, popen, resolve):
        for error in (OSError("Docker unavailable"), _utils.subprocess.SubprocessError("Docker failed")):
            with self.subTest(error=error):
                popen.side_effect = error
                self.assertFalse(_utils.is_docker_running())

    def test_pack_versioned_cache(self):
        for platform, executable in (("Linux", "pack"), ("Darwin", "pack"), ("Windows", "pack.exe")):
            with self.subTest(platform=platform):
                with patch.object(_utils.platform, "system", return_value=platform), \
                        patch.object(_utils.os.path, "exists", return_value=True), \
                        patch.object(_utils, "urlopen") as download:
                    path = _utils.get_pack_exec_path()

                self.assertEqual(os.path.basename(path), executable)
                self.assertEqual(os.path.basename(os.path.dirname(path)), "v0.40.10")
                download.assert_not_called()

    def test_pack_download(self):
        for platform, suffix, executable in (
                ("Linux", "linux.tgz", "pack"),
                ("Darwin", "macos.tgz", "pack"),
                ("Windows", "windows.zip", "pack.exe")):
            with self.subTest(platform=platform):
                archive = io.BytesIO()
                if platform == "Windows":
                    with zipfile.ZipFile(archive, "w") as compressed:
                        compressed.writestr(executable, b"pack executable")
                else:
                    with tarfile.open(fileobj=archive, mode="w:gz") as compressed:
                        entry = tarfile.TarInfo(executable)
                        entry.size = len(b"pack executable")
                        compressed.addfile(entry, io.BytesIO(b"pack executable"))
                archive.seek(0)
                output = mock_open()
                with patch.object(_utils.platform, "system", return_value=platform), \
                        patch.object(_utils.os.path, "exists", return_value=False), \
                        patch.object(_utils.os, "makedirs") as mkdir, \
                        patch.object(_utils.os, "access", return_value=True), \
                        patch.object(_utils, "urlopen", return_value=archive) as download, \
                        patch("builtins.open", output):
                    path = _utils.get_pack_exec_path()

                self.assertIsNotNone(path)
                self.assertEqual(os.path.basename(os.path.dirname(path)), "v0.40.10")
                mkdir.assert_called_once_with(os.path.dirname(path))
                download.assert_called_once_with(
                    f"https://github.com/buildpacks/pack/releases/download/v0.40.10/pack-v0.40.10-{suffix}")
                output.assert_called_once_with(path, "wb")
                output().write.assert_called_once_with(b"pack executable")

    @patch("azure.cli.command_modules.containerapp._up_utils.is_docker_running", return_value=True)
    @patch("azure.cli.command_modules.containerapp._up_utils.get_pack_exec_path", return_value="pack")
    @patch("azure.cli.command_modules.containerapp._up_utils.get_latest_buildpack_run_tag")
    @patch("azure.cli.command_modules.containerapp._up_utils.subprocess.Popen")
    def test_buildpack_command(self, popen, run_tag, pack_path, docker):
        for tag in (None, "run-dotnet-aspnet-7.0.9-cbl-mariner2.0"):
            for port in (None, 8080):
                with self.subTest(tag=tag, port=port):
                    popen.reset_mock()
                    run_tag.return_value = tag
                    process = popen.return_value.__enter__.return_value
                    process.returncode = 0
                    process.communicate.return_value = (b"", b"")
                    process.stdout.readline.return_value = b""
                    app = Mock(spec=ContainerApp)
                    app.registry_server = "registry.azurecr.io"
                    app.target_port = port

                    ContainerApp.build_container_from_source_with_buildpack(app, "app:tag", "source")

                    expected = [
                        "pack", "build", "registry.azurecr.io/app:tag",
                        "--builder", "mcr.microsoft.com/oryx/builder:builder-dotnet-7.0",
                        "--path", "source", "--lifecycle-image", "buildpacksio/lifecycle:0.21.28",
                    ]
                    if tag:
                        expected.extend(["--run-image", f"mcr.microsoft.com/oryx/builder:{tag}"])
                    if port:
                        expected.extend(["--env", f"PORT={port}"])
                    self.assertEqual(popen.call_count, 2)
                    self.assertEqual(popen.call_args_list[1].args[0], expected)
                    self.assertEqual(popen.call_args_list[0].args[0], [
                        "pack", "config", "default-builder", "mcr.microsoft.com/oryx/builder:builder-dotnet-7.0"])
                    app._docker_push_to_container_registry.assert_called_once_with(
                        "registry.azurecr.io/app:tag", False)

    @patch("azure.cli.command_modules.containerapp._up_utils.is_docker_running", return_value=True)
    @patch("azure.cli.command_modules.containerapp._up_utils.get_pack_exec_path", return_value="pack")
    @patch("azure.cli.command_modules.containerapp._up_utils.get_latest_buildpack_run_tag", return_value=None)
    @patch("azure.cli.command_modules.containerapp._up_utils.subprocess.Popen")
    def test_buildpack_failure_does_not_push(self, popen, run_tag, pack_path, docker):
        config = MagicMock()
        config.communicate.return_value = (b"", b"")
        config.returncode = 0
        build = MagicMock()
        build.communicate.return_value = (b"", b"")
        build.returncode = 1
        build.stdout.readline.return_value = b""
        popen.side_effect = [
            MagicMock(__enter__=Mock(return_value=config)),
            MagicMock(__enter__=Mock(return_value=build)),
        ]
        app = Mock(spec=ContainerApp)
        app.registry_server = "registry.azurecr.io"
        app.target_port = 8080

        with self.assertRaisesRegex(CLIError, "Non-zero exit code"):
            ContainerApp.build_container_from_source_with_buildpack(app, "app:tag", "source")

        app._docker_push_to_container_registry.assert_not_called()

    @patch("azure.cli.command_modules.containerapp._up_utils.is_docker_running", return_value=False)
    @patch("azure.cli.command_modules.containerapp._up_utils.get_pack_exec_path")
    @patch("azure.cli.command_modules.containerapp._up_utils.subprocess.Popen")
    def test_buildpack_requires_docker(self, popen, pack_path, docker):
        with self.assertRaisesRegex(ValidationError, "Docker is not running"):
            ContainerApp.build_container_from_source_with_buildpack(Mock(spec=ContainerApp), "app:tag", "source")
        pack_path.assert_not_called()
        popen.assert_not_called()

    @patch.object(_utils, "get_safe_executable_path", return_value=None)
    @patch.object(_up_utils, "get_latest_buildpack_run_tag", return_value=None)
    @patch.object(_up_utils, "get_pack_exec_path")
    @patch.object(_up_utils.subprocess, "Popen")
    def test_missing_docker_before_build_uses_acr_task(self, popen, pack_path, run_tag, resolve):
        app = ContainerApp.__new__(ContainerApp)
        app.image = "app:tag"
        app.registry_server = "registry.azurecr.io"
        app.build_container_from_source_with_acr_task = Mock()

        app.run_acr_build(None, "source", build_from_source=True)

        app.build_container_from_source_with_acr_task.assert_called_once_with("app:tag", "source")
        pack_path.assert_not_called()
        popen.assert_not_called()

    @patch.object(_up_utils, "_resolve_docker_executable", return_value=None)
    @patch.object(_up_utils, "is_docker_running", return_value=True)
    @patch.object(_up_utils, "get_pack_exec_path", return_value="pack")
    @patch.object(_up_utils, "get_latest_buildpack_run_tag", return_value=None)
    @patch.object(_up_utils.subprocess, "Popen")
    @patch("azure.cli.command_modules.acr.custom._acr_login")
    def test_missing_docker_after_build_does_not_use_acr_task(
            self, login, popen, run_tag, pack_path, docker, resolve):
        process = popen.return_value.__enter__.return_value
        process.returncode = 0
        process.communicate.return_value = (b"", b"")
        process.stdout.readline.return_value = b""
        app = ContainerApp.__new__(ContainerApp)
        app.image = "app:tag"
        app.registry_server = "registry.azurecr.io"
        app.target_port = None
        app.build_container_from_source_with_acr_task = Mock()

        with self.assertRaisesRegex(CLIError, "Docker executable could not be found"):
            app.run_acr_build(None, "source", build_from_source=True)

        self.assertEqual(popen.call_count, 2)
        self.assertEqual(popen.call_args_list[1].args[0][:2], ["pack", "build"])
        app.build_container_from_source_with_acr_task.assert_not_called()
        login.assert_not_called()

    @patch.object(_up_utils, "_resolve_docker_executable", return_value=r"C:\Program Files\Docker\docker.exe")
    @patch.object(_up_utils.subprocess, "Popen")
    def test_push_uses_safe_path(self, popen, resolve):
        process = popen.return_value.__enter__.return_value
        process.returncode = 0
        process.communicate.return_value = (b"", b"")
        app = ContainerApp.__new__(ContainerApp)

        app._docker_push_to_container_registry("registry.azurecr.io/app:tag")

        resolve.assert_called_once_with()
        popen.assert_called_once_with(
            [resolve.return_value, "push", "registry.azurecr.io/app:tag"],
            stdout=_up_utils.subprocess.PIPE, stderr=_up_utils.subprocess.PIPE)

    @patch.object(_up_utils, "_resolve_docker_executable", return_value=None)
    @patch.object(_up_utils.subprocess, "Popen")
    @patch("azure.cli.command_modules.acr.custom._acr_login")
    def test_push_missing_safe_path_does_not_launch(self, login, popen, resolve):
        app = ContainerApp.__new__(ContainerApp)

        with self.assertRaisesRegex(CLIError, "Docker executable could not be found") as error:
            app._docker_push_to_container_registry("registry.azurecr.io/app:tag")

        self.assertNotIsInstance(error.exception, ValidationError)
        resolve.assert_called_once_with()
        popen.assert_not_called()
        login.assert_not_called()

    @patch.object(_up_utils, "_resolve_docker_executable")
    @patch("azure.cli.command_modules.acr.custom._acr_login")
    @patch.object(_up_utils.subprocess, "Popen")
    def test_push_retry_keeps_safe_executable(self, popen, login, resolve):
        trusted_path = r"C:\Program Files\Docker\docker.exe"
        resolve.side_effect = [trusted_path, r"C:\OtherTools\docker.exe"]
        denied = MagicMock()
        denied.returncode = 1
        denied.communicate.return_value = (b"", b"unauthorized: authentication required")
        pushed = MagicMock()
        pushed.returncode = 0
        pushed.communicate.return_value = (b"", b"")
        popen.side_effect = [
            MagicMock(__enter__=Mock(return_value=denied)),
            MagicMock(__enter__=Mock(return_value=pushed)),
        ]
        app = ContainerApp.__new__(ContainerApp)
        app.cmd = Mock()
        app.cmd.command_kwargs = {}
        app.acr = Mock()
        app.acr.name = "registry"

        app._docker_push_to_container_registry("registry.azurecr.io/app:tag")

        resolve.assert_called_once_with()
        for invocation in popen.call_args_list:
            self.assertEqual(invocation.args[0][0], trusted_path)

    @patch.dict(os.environ, {"DOCKER_COMMAND": "original-docker"})
    @patch.object(_up_utils, "_resolve_docker_executable", return_value=r"C:\Program Files\Docker\docker.exe")
    @patch("azure.cli.command_modules.acr.custom._acr_login")
    @patch("azure.cli.command_modules.containerapp._up_utils.subprocess.Popen")
    def test_push_authentication_retry(self, popen, login, resolve):
        def check_login(cmd, registry, *, docker_command):
            self.assertEqual(docker_command, resolve.return_value)
            self.assertEqual(os.environ["DOCKER_COMMAND"], "original-docker")

        login.side_effect = check_login
        for error in (
                "unauthorized: authentication required",
                "error from registry: authentication required, visit https://aka.ms/acr/authorization"):
            for retry_succeeds in (True, False):
                with self.subTest(error=error, retry_succeeds=retry_succeeds):
                    popen.reset_mock()
                    login.reset_mock()
                    app = ContainerApp.__new__(ContainerApp)
                    app.cmd = Mock()
                    app.cmd.command_kwargs = {"resource_type": "original-type", "operation_group": "original-group"}
                    app.acr = Mock()
                    app.acr.name = "registry"
                    denied = MagicMock()
                    denied.returncode = 1
                    denied.communicate.return_value = (b"", error.encode())
                    retried = MagicMock()
                    retried.returncode = 0 if retry_succeeds else 1
                    retried.communicate.return_value = (b"", error.encode())
                    popen.side_effect = [
                        MagicMock(__enter__=Mock(return_value=denied)),
                        MagicMock(__enter__=Mock(return_value=retried)),
                    ]

                    if retry_succeeds:
                        app._docker_push_to_container_registry("registry.azurecr.io/app:tag")
                    else:
                        with self.assertRaisesRegex(CLIError, "authentication required"):
                            app._docker_push_to_container_registry("registry.azurecr.io/app:tag")

                    login.assert_called_once_with(app.cmd, "registry", docker_command=resolve.return_value)
                    self.assertEqual(popen.call_count, 2)
                    for invocation in popen.call_args_list:
                        self.assertEqual(invocation.args[0], [
                            resolve.return_value, "push", "registry.azurecr.io/app:tag"])
                    self.assertEqual(os.environ["DOCKER_COMMAND"], "original-docker")
                    self.assertEqual(app.cmd.command_kwargs, {
                        "resource_type": "original-type", "operation_group": "original-group"})

    @patch.object(_up_utils, "_resolve_docker_executable", return_value=r"C:\Docker\docker.exe")
    @patch("azure.cli.command_modules.acr.custom._acr_login")
    @patch.object(_up_utils.subprocess, "Popen")
    def test_push_restores_login_state(self, popen, login, resolve):
        for original_command, original_kwargs in (
                (None, {"unrelated": "preserved"}),
                ("", {"resource_type": None, "operation_group": None}),
                ("original-docker", {"resource_type": "original-type", "operation_group": "original-group"})):
            for login_fails in (False, True):
                with self.subTest(original_command=original_command, login_fails=login_fails), \
                        patch.dict(os.environ):
                    if original_command is None:
                        os.environ.pop("DOCKER_COMMAND", None)
                    else:
                        os.environ["DOCKER_COMMAND"] = original_command
                    app = ContainerApp.__new__(ContainerApp)
                    app.cmd = Mock()
                    app.cmd.command_kwargs = original_kwargs.copy()
                    app.acr = Mock()
                    app.acr.name = "registry"
                    denied = MagicMock()
                    denied.returncode = 1
                    denied.communicate.return_value = (b"", b"unauthorized: authentication required")
                    pushed = MagicMock()
                    pushed.returncode = 0
                    pushed.communicate.return_value = (b"", b"")
                    popen.reset_mock()
                    popen.side_effect = [
                        MagicMock(__enter__=Mock(return_value=denied)),
                        MagicMock(__enter__=Mock(return_value=pushed)),
                    ]
                    login.reset_mock()

                    def check_login(cmd, registry, *, docker_command):
                        from azure.cli.core.profiles import ResourceType
                        self.assertEqual(docker_command, resolve.return_value)
                        self.assertEqual(os.environ.get("DOCKER_COMMAND"), original_command)
                        self.assertEqual(cmd.command_kwargs["resource_type"], ResourceType.MGMT_CONTAINERREGISTRY)
                        self.assertEqual(cmd.command_kwargs["operation_group"], "webhooks")
                        if login_fails:
                            raise CLIError("Login failed")

                    login.side_effect = check_login
                    if login_fails:
                        with self.assertRaisesRegex(CLIError, "Login failed"):
                            app._docker_push_to_container_registry("registry.azurecr.io/app:tag")
                    else:
                        app._docker_push_to_container_registry("registry.azurecr.io/app:tag")

                    login.assert_called_once_with(app.cmd, "registry", docker_command=resolve.return_value)
                    self.assertEqual(popen.call_count, 1 if login_fails else 2)
                    self.assertEqual(app.cmd.command_kwargs, original_kwargs)
                    if original_command is None:
                        self.assertNotIn("DOCKER_COMMAND", os.environ)
                    else:
                        self.assertEqual(os.environ["DOCKER_COMMAND"], original_command)

    @patch.object(_up_utils, "_resolve_docker_executable", return_value=r"C:\Docker\docker.exe")
    @patch("azure.cli.command_modules.acr.custom._acr_login")
    @patch("azure.cli.command_modules.containerapp._up_utils.subprocess.Popen")
    def test_push_other_failures_do_not_login(self, popen, login, resolve):
        for image, error in (
                ("registry.azurecr.io/app:tag", "network connection failed"),
                ("registry.example.com/app:tag", "error from registry: authentication required")):
            with self.subTest(image=image, error=error):
                popen.reset_mock()
                process = popen.return_value.__enter__.return_value
                process.returncode = 1
                process.communicate.return_value = (b"", error.encode())
                app = ContainerApp.__new__(ContainerApp)

                with self.assertRaisesRegex(CLIError, error):
                    app._docker_push_to_container_registry(image)

                login.assert_not_called()
                self.assertEqual(popen.call_count, 1)
