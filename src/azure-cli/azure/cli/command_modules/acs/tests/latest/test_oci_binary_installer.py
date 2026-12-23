# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

import requests
from azure.cli.command_modules.acs._oci_binary_installer import (
    MEDIA_TYPE_OCI_INDEX,
    OciRegistryClient,
    create_session,
    extract_single_file,
    binary_path_in_archive,
    get_archive_layer,
    install_binary_from_registry,
    latest_stable_tag,
    parse_bearer_challenge,
    select_platform,
)
from azure.cli.core.azclierror import ClientRequestError, InvalidArgumentValueError, ResourceNotFoundError

REGISTRY = "registry.example"
REPO = "aks/packages/cli/azure/kubelogin"
CHALLENGE = 'Bearer realm="https://registry.example/oauth2/token",service="registry.example",scope="x"'
PLATFORMS = [("linux", "amd64"), ("linux", "arm64"), ("darwin", "amd64"), ("darwin", "arm64"), ("windows", "amd64")]


def _digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _member(os_name, arch):
    return binary_path_in_archive("kubelogin", os_name, arch)


def _zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


class _FlakyRegistryServer:
    """Local HTTP registry: anonymous token endpoint plus tags/list (bearer required), and blobs. `failures` maps a
    path to the failures it returns first, in order: an HTTP status, "drop" (close the connection without a
    response) or "cut" (blob only: send the headers and part of the body, then close)."""

    def __init__(self, failures, blob=b""):
        self.failures = {path: list(items) for path, items in failures.items()}
        self.hits, self.headers, self.blob = {}, {}, blob
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):  # pylint: disable=arguments-differ
                pass

            def _reply(self, status, body=b"", headers=None):
                self.send_response(status)
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # pylint: disable=invalid-name
                path = self.path.split("?", 1)[0]
                owner.hits[path] = owner.hits.get(path, 0) + 1
                owner.headers[path] = dict(self.headers)
                pending = owner.failures.get(path)
                failure = pending.pop(0) if pending else None
                if failure == "drop":
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                if failure == "cut":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(owner.blob)))
                    self.end_headers()
                    self.wfile.write(owner.blob[:len(owner.blob) // 2])
                    self.wfile.flush()
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                if failure:
                    self._reply(failure)
                elif path == "/oauth2/token":
                    self._reply(200, json.dumps({"access_token": "anon-token"}).encode())
                elif self.headers.get("Authorization") != "Bearer anon-token":
                    challenge = 'Bearer realm="http://{}/oauth2/token",service="local"'.format(owner.address)
                    self._reply(401, headers={"WWW-Authenticate": challenge})
                elif path.endswith("/tags/list"):
                    self._reply(200, json.dumps({"tags": ["v0.2.22"]}).encode())
                else:
                    self._reply(200, owner.blob)

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = "127.0.0.1:{}".format(self._server.server_address[1])
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()


class FakeResponse:
    def __init__(self, status_code=200, body=b"", headers=None):
        self.status_code = status_code
        self.content = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = headers or {}

    def json(self):
        return json.loads(self.content)

    def iter_content(self, chunk_size=1):
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i:i + chunk_size]

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FakeRegistry:
    """In-memory registry serving one release zip per platform; requires a bearer token."""

    def __init__(self, tags=("v0.2.21", "v0.2.22"), blob_override=None, raw=False, name="kubelogin",
                 token_failures=()):
        self.tags = list(tags)
        self.calls = []
        # Responses (FakeResponse) or exceptions returned by the token endpoint before it succeeds.
        self.token_failures = list(token_failures)
        self.blobs, self.manifests, entries = {}, {}, []
        for os_name, arch in PLATFORMS:
            binary = "{}-{}-binary".format(os_name, arch)
            if raw:
                content = binary.encode()
                title = name + (".exe" if os_name == "windows" else "")
            else:
                content = _zip({binary_path_in_archive(name, os_name, arch): binary})
                title = "{}-{}-{}.zip".format(name, "win" if os_name == "windows" else os_name, arch)
            self.blobs[_digest(content)] = blob_override if blob_override is not None else content
            manifest = json.dumps({
                "mediaType": "application/vnd.oci.image.manifest.v1+json",
                "layers": [{"mediaType": "application/vnd.oci.image.layer.v1.tar", "digest": _digest(content),
                            "size": len(content),
                            "annotations": {"org.opencontainers.image.title": title}}],
            }).encode()
            self.manifests[_digest(manifest)] = manifest
            entries.append({"digest": _digest(manifest), "platform": {"os": os_name, "architecture": arch}})
        self.index = json.dumps({"mediaType": MEDIA_TYPE_OCI_INDEX, "manifests": entries}).encode()

    def get(self, url, headers=None, params=None, **_):
        self.calls.append((url, dict(headers or {}), params))
        if url == "https://registry.example/oauth2/token":
            if self.token_failures:
                failure = self.token_failures.pop(0)
                if isinstance(failure, Exception):
                    raise failure
                return failure
            return FakeResponse(body={"access_token": "anon-token"})
        if (headers or {}).get("Authorization") != "Bearer anon-token":
            return FakeResponse(401, headers={"WWW-Authenticate": CHALLENGE})
        # Any repository: path after /v2/<repo>/ (tags/list, manifests/<ref>, blobs/<digest>).
        path = re.split(r"/v2/.+?/(?=tags/list$|manifests/|blobs/)", url, maxsplit=1)[1]
        if path == "tags/list":
            return FakeResponse(body={"name": REPO, "tags": self.tags})
        if path.startswith("manifests/"):
            ref = path[len("manifests/"):]
            if ref in self.tags:
                return FakeResponse(body=self.index)
            if ref in self.manifests:
                return FakeResponse(body=self.manifests[ref])
            return FakeResponse(404)
        if path.startswith("blobs/"):
            return FakeResponse(body=self.blobs[path[len("blobs/"):]])
        return FakeResponse(404)


class TestKubeloginOci(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    def _client(self, registry):
        session = mock.MagicMock()
        session.get.side_effect = registry.get
        return OciRegistryClient(REGISTRY, REPO, session=session, backoff=0)

    def test_parse_bearer_challenge(self):
        params = parse_bearer_challenge(CHALLENGE)
        self.assertEqual(params["realm"], "https://registry.example/oauth2/token")
        self.assertEqual(params["service"], "registry.example")
        with self.assertRaises(ClientRequestError):
            parse_bearer_challenge('Basic realm="x"')

    def test_anonymous_token_flow(self):
        registry = FakeRegistry()
        self.assertEqual(self._client(registry).list_tags(), ["v0.2.21", "v0.2.22"])
        token_call = [c for c in registry.calls if c[0].endswith("/oauth2/token")]
        self.assertEqual(len(token_call), 1)
        self.assertEqual(token_call[0][2], {"service": "registry.example", "scope": "repository:{}:pull".format(REPO)})
        self.assertEqual(registry.calls[-1][1]["Authorization"], "Bearer anon-token")

    @staticmethod
    def _token_calls(registry):
        return [c for c in registry.calls if c[0].endswith("/oauth2/token")]

    def test_token_request_gives_up_with_client_request_error(self):
        for failure, message in ((FakeResponse(503), "anonymous token .*HTTP 503"),
                                 (requests.ConnectionError("reset"), "Failed to reach registry .*oauth2/token")):
            with self.subTest(failure=failure):
                registry = FakeRegistry(token_failures=[failure])
                with self.assertRaisesRegex(ClientRequestError, message):
                    self._client(registry).list_tags()

    def test_token_request_non_retryable_error(self):
        registry = FakeRegistry(token_failures=[FakeResponse(403)])
        with self.assertRaisesRegex(ClientRequestError, "anonymous token .*HTTP 403"):
            self._client(registry).list_tags()
        self.assertEqual(len(self._token_calls(registry)), 1)

    def test_token_request_invalid_json(self):
        registry = FakeRegistry(token_failures=[FakeResponse(body=b"not json")])
        with self.assertRaisesRegex(ClientRequestError, "Invalid response for token request"):
            self._client(registry).list_tags()

    def test_invalid_json_responses_become_client_request_error(self):
        for responses, call, message in (
                ([FakeResponse(body=b"<html>proxy</html>")], lambda c: c.list_tags(), "Invalid response for tags"),
                ([FakeResponse(body=b"not json")], lambda c: c.get_manifest("v0.2.22", [MEDIA_TYPE_OCI_INDEX]),
                 "Invalid response for manifest")):
            with self.subTest(message=message):
                session = mock.MagicMock()
                session.get.side_effect = responses
                with self.assertRaisesRegex(ClientRequestError, message):
                    call(OciRegistryClient(REGISTRY, REPO, session=session))

    def test_token_request_sends_no_registry_token(self):
        registry = FakeRegistry()
        client = self._client(registry)
        client._token = "stale-token"  # pylint: disable=protected-access
        client._authenticate(CHALLENGE)  # pylint: disable=protected-access
        token_call = self._token_calls(registry)[0]
        self.assertNotIn("Authorization", token_call[1])
        self.assertEqual(token_call[2], {"service": "registry.example", "scope": "repository:{}:pull".format(REPO)})

    def test_latest_stable_tag(self):
        self.assertEqual(latest_stable_tag(["v0.2.9", "v0.2.22", "v0.2.10", "v0.3.0-rc.1", "latest", "0.9.9"]),
                         "v0.2.22")
        self.assertIsNone(latest_stable_tag(["latest", "v1.0.0-beta"]))
        self.assertEqual(self._client(FakeRegistry(tags=["v0.2.9", "v0.2.10", "v1.0.0-rc.1"])).resolve_latest_version(),
                         "v0.2.10")

    def test_list_tags_follows_pagination(self):
        session = mock.MagicMock()
        session.get.side_effect = [
            FakeResponse(body={"tags": ["v0.2.20"]}, headers={"Link": '</v2/{}/tags/list?last=v0.2.20&n=1>; rel="next"'.format(REPO)}),
            FakeResponse(body={"tags": ["v0.2.21"]}),
        ]
        client = OciRegistryClient(REGISTRY, REPO, session=session, backoff=0)
        self.assertEqual(client.list_tags(), ["v0.2.20", "v0.2.21"])
        self.assertEqual(session.get.call_args_list[1][0][0],
                         "https://registry.example/v2/{}/tags/list?last=v0.2.20&n=1".format(REPO))

    def test_select_platform(self):
        index = json.loads(FakeRegistry().index)
        for os_name, arch in PLATFORMS:
            self.assertEqual(select_platform(index, os_name, arch)["platform"], {"os": os_name, "architecture": arch})
        self.assertIsNone(select_platform(index, "windows", "arm64"))

    def test_get_platform_manifest_and_download(self):
        registry = FakeRegistry()
        client = self._client(registry)
        for os_name, arch in PLATFORMS:
            layer = get_archive_layer(client.get_platform_manifest("v0.2.22", os_name, arch))
            archive = os.path.join(self.temp_dir, "{}-{}.zip".format(os_name, arch))
            client.download_blob(layer, archive)
            binary = os.path.join(self.temp_dir, "{}-{}".format(os_name, arch))
            extract_single_file(archive, _member(os_name, arch), binary)
            with open(binary, "rb") as f:
                self.assertEqual(f.read(), "{}-{}-binary".format(os_name, arch).encode())

    def test_missing_platform(self):
        with self.assertRaisesRegex(ResourceNotFoundError, "not available for platform linux/s390x"):
            self._client(FakeRegistry()).get_platform_manifest("v0.2.22", "linux", "s390x")

    def test_missing_version(self):
        with self.assertRaisesRegex(ResourceNotFoundError, "v9.9.9 was not found"):
            self._client(FakeRegistry()).get_platform_manifest("v9.9.9", "linux", "amd64")

    def test_digest_mismatch(self):
        client = self._client(FakeRegistry(blob_override=b"tampered-archive!"))
        layer = get_archive_layer(client.get_platform_manifest("v0.2.22", "linux", "amd64"))
        layer = dict(layer, size=len(b"tampered-archive!"))
        with self.assertRaisesRegex(ClientRequestError, "Digest mismatch"):
            client.download_blob(layer, os.path.join(self.temp_dir, "kubelogin.zip"))

    def test_size_mismatch(self):
        client = self._client(FakeRegistry(blob_override=b"short"))
        layer = get_archive_layer(client.get_platform_manifest("v0.2.22", "linux", "amd64"))
        with self.assertRaisesRegex(ClientRequestError, "Size mismatch"):
            client.download_blob(layer, os.path.join(self.temp_dir, "kubelogin.zip"))

    def test_unexpected_layer_format(self):
        zip_layer = {"mediaType": "application/vnd.oci.image.layer.v1.tar",
                     "annotations": {"org.opencontainers.image.title": "kubelogin-linux-amd64.zip"}}
        self.assertIs(get_archive_layer({"layers": [zip_layer]}), zip_layer)
        cases = [
            [],
            [zip_layer, zip_layer],
            [{"mediaType": "application/vnd.oci.image.layer.v1.tar",
              "annotations": {"org.opencontainers.image.title": "kubectl"}}],
            [{"mediaType": "application/vnd.oci.image.layer.v1.tar"}],
        ]
        for layers in cases:
            with self.subTest(layers=layers):
                with self.assertRaises(ClientRequestError):
                    get_archive_layer({"layers": layers})

    def test_extract_single_file_rejects_unexpected_content(self):
        archive = os.path.join(self.temp_dir, "a.zip")
        dest = os.path.join(self.temp_dir, "out")
        cases = [
            {"bin/linux_amd64/kubelogin": "x", "bin/linux_amd64/extra": "y"},
            {"bin/linux_arm64/kubelogin": "x"},
            {},
        ]
        for files in cases:
            with self.subTest(files=list(files)):
                with open(archive, "wb") as f:
                    f.write(_zip(files))
                with self.assertRaisesRegex(ClientRequestError, "Unexpected archive content"):
                    extract_single_file(archive, "bin/linux_amd64/kubelogin", dest)
        with open(archive, "wb") as f:
            f.write(b"not a zip")
        with self.assertRaisesRegex(ClientRequestError, "not a valid zip"):
            extract_single_file(archive, "bin/linux_amd64/kubelogin", dest)

    def test_transport_errors_become_client_request_error(self):
        for error in (requests.ConnectionError("reset"), requests.Timeout(),
                      requests.exceptions.RetryError("too many 503 error responses"),
                      requests.TooManyRedirects("Exceeded 30 redirects."), requests.exceptions.InvalidSchema("ftp"),
                      requests.exceptions.ContentDecodingError("bad gzip")):
            with self.subTest(error=error):
                session = mock.MagicMock()
                session.get.side_effect = error
                with self.assertRaisesRegex(ClientRequestError, "Failed to reach registry"):
                    OciRegistryClient(REGISTRY, REPO, session=session).list_tags()

    def test_session_retry_policy(self):
        retry = create_session(3, 1.0).get_adapter("https://registry.example/").max_retries
        self.assertEqual(retry.total, 3)
        self.assertEqual(retry.backoff_factor, 1.0)
        self.assertEqual(set(retry.status_forcelist), {429, 500, 502, 503, 504})
        self.assertEqual(set(retry.allowed_methods), {"GET"})
        self.assertTrue(retry.respect_retry_after_header)
        self.assertFalse(retry.raise_on_status)
        # Retry-After is capped at 60 s, also on the retry objects urllib3 derives for later attempts.
        for policy in (retry, retry.increment(method="GET", url="/", response=mock.Mock(status=503, headers={}))):
            with self.subTest(policy=policy):
                self.assertEqual(policy.get_retry_after(mock.Mock(headers={"Retry-After": "86400"})), 60)
                self.assertEqual(policy.get_retry_after(mock.Mock(headers={"Retry-After": "5"})), 5)
                self.assertIsNone(policy.get_retry_after(mock.Mock(headers={})))

    def test_session_does_not_need_retry_after_max(self):
        # urllib3 < 2.6.3 (e.g. 2.0.7) has no Retry(retry_after_max=...): create_session must not pass it.
        from urllib3.util.retry import Retry
        original_init = Retry.__init__

        def old_urllib3_init(self, *args, **kwargs):
            if "retry_after_max" in kwargs:
                raise TypeError("__init__() got an unexpected keyword argument 'retry_after_max'")
            original_init(self, *args, **kwargs)

        with mock.patch.object(Retry, "__init__", old_urllib3_init):
            retry = create_session(3, 1.0).get_adapter("https://registry.example/").max_retries
        self.assertEqual(retry.total, 3)

    def test_session_retries_over_the_wire(self):
        # Real HTTP to a local server, so the urllib3 Retry policy of create_session is exercised end to end:
        # the anonymous token request and the registry requests are retried on 503 and on dropped connections.
        server = _FlakyRegistryServer({"/oauth2/token": [503, "drop"], "/v2/{}/tags/list".format(REPO): [503]})
        try:
            session = create_session(3, 0)
            session.mount("http://", session.get_adapter("https://registry.example/"))
            client = OciRegistryClient(server.address, REPO, session=session)
            client._url = lambda path: "http://{}/v2/{}/{}".format(server.address, REPO, path)  # pylint: disable=protected-access
            self.assertEqual(client.list_tags(), ["v0.2.22"])
            self.assertEqual(server.hits["/oauth2/token"], 3)
            self.assertNotIn("Authorization", server.headers["/oauth2/token"])
            self.assertEqual(server.hits["/v2/{}/tags/list".format(REPO)], 3)  # 401, 503, 200
        finally:
            server.close()

        server = _FlakyRegistryServer({"/oauth2/token": [503] * 5})
        try:
            session = create_session(2, 0)
            session.mount("http://", session.get_adapter("https://registry.example/"))
            client = OciRegistryClient(server.address, REPO, session=session)
            client._url = lambda path: "http://{}/v2/{}/{}".format(server.address, REPO, path)  # pylint: disable=protected-access
            with self.assertRaisesRegex(ClientRequestError, "anonymous token .*HTTP 503"):
                client.list_tags()
            self.assertEqual(server.hits["/oauth2/token"], 3)
        finally:
            server.close()

    def _local_client(self, server, retries=3):
        session = create_session(retries, 0)
        session.mount("http://", session.get_adapter("https://registry.example/"))
        client = OciRegistryClient(server.address, REPO, session=session, retries=retries, backoff=0)
        client._url = lambda path: "http://{}/v2/{}/{}".format(server.address, REPO, path)  # pylint: disable=protected-access
        return client

    def test_blob_download_retries_interrupted_stream(self):
        blob = os.urandom(256 * 1024)
        descriptor = {"digest": _digest(blob), "size": len(blob)}
        server = _FlakyRegistryServer({"/v2/{}/blobs/{}".format(REPO, descriptor["digest"]): ["cut", "cut"]}, blob=blob)
        try:
            destination = os.path.join(self.temp_dir, "blob")
            self._local_client(server).download_blob(descriptor, destination)
            with open(destination, "rb") as f:
                self.assertEqual(f.read(), blob)  # rewritten from the start, no bytes left over from cut attempts
            self.assertEqual(server.hits["/v2/{}/blobs/{}".format(REPO, descriptor["digest"])], 4)  # 2 cut, 401, ok
        finally:
            server.close()

    def test_blob_download_gives_up_with_client_request_error(self):
        blob = os.urandom(64 * 1024)
        descriptor = {"digest": _digest(blob), "size": len(blob)}
        blob_path = "/v2/{}/blobs/{}".format(REPO, descriptor["digest"])
        server = _FlakyRegistryServer({blob_path: ["cut"] * 10}, blob=blob)
        try:
            with self.assertRaisesRegex(ClientRequestError, "Failed to download blob"):
                self._local_client(server, retries=2).download_blob(descriptor, os.path.join(self.temp_dir, "blob"))
            self.assertEqual(server.hits[blob_path], 3)  # retries + 1 attempts, each cut mid-body
        finally:
            server.close()

    def test_only_oci_media_types_requested(self):
        # The artifacts are OCI only: the index request accepts only the OCI index, the platform manifest only
        # the OCI manifest (no Docker manifest list / Docker v2 manifest).
        registry = FakeRegistry()
        self._client(registry).get_platform_manifest("v0.2.22", "linux", "amd64")
        accepts = [c[1].get("Accept") for c in registry.calls if "/manifests/" in c[0] and c[1].get("Authorization")]
        self.assertEqual(accepts, ["application/vnd.oci.image.index.v1+json",
                                   "application/vnd.oci.image.manifest.v1+json"])

    def test_blob_descriptor_without_valid_size_rejected(self):
        content = b"blob"
        for size in (None, "4", -1, True):
            with self.subTest(size=size):
                descriptor = {"digest": _digest(content)}
                if size is not None:
                    descriptor["size"] = size
                session = mock.MagicMock()
                with self.assertRaisesRegex(ClientRequestError, "has no valid size"):
                    OciRegistryClient(REGISTRY, REPO, session=session).download_blob(
                        descriptor, os.path.join(self.temp_dir, "blob"))
                session.get.assert_not_called()

    def test_unsupported_digest_algorithm_rejected(self):
        content = b'{"layers": []}'
        sha512 = "sha512:" + hashlib.sha512(content).hexdigest()
        # Manifest fetched by a non-sha256 digest is rejected instead of being accepted unverified.
        session = mock.MagicMock()
        session.get.side_effect = [FakeResponse(body=content)]
        with self.assertRaisesRegex(ClientRequestError, "Unsupported digest algorithm for manifest"):
            OciRegistryClient(REGISTRY, REPO, session=session).get_manifest(sha512, [MEDIA_TYPE_OCI_INDEX])
        # Blob with a non-sha256 digest is rejected before it is downloaded.
        session = mock.MagicMock()
        with self.assertRaisesRegex(ClientRequestError, "Unsupported digest algorithm for blob"):
            OciRegistryClient(REGISTRY, REPO, session=session).download_blob(
                {"digest": sha512, "size": len(content)}, os.path.join(self.temp_dir, "blob"))
        session.get.assert_not_called()
        # Tags are not digests and are not verified.
        session = mock.MagicMock()
        session.get.side_effect = [FakeResponse(body=content)]
        self.assertEqual(OciRegistryClient(REGISTRY, REPO, session=session).get_manifest(
            "v0.2.22", [MEDIA_TYPE_OCI_INDEX]), {"layers": []})

    def test_blob_decoding_error_not_retried(self):
        blob = b"blob"
        response = FakeResponse(body=blob)
        response.iter_content = mock.Mock(side_effect=requests.exceptions.ContentDecodingError("bad gzip"))
        session = mock.MagicMock()
        session.get.return_value = response
        with self.assertRaisesRegex(ClientRequestError, "Failed to download blob .*bad gzip"):
            OciRegistryClient(REGISTRY, REPO, session=session).download_blob(
                {"digest": _digest(blob), "size": len(blob)}, os.path.join(self.temp_dir, "blob"))
        self.assertEqual(session.get.call_count, 1)

    def test_blob_digest_mismatch_not_retried(self):
        registry = FakeRegistry(blob_override=b"tampered-archive!")
        client = self._client(registry)
        layer = dict(get_archive_layer(client.get_platform_manifest("v0.2.22", "linux", "amd64")),
                     size=len(b"tampered-archive!"))
        with self.assertRaisesRegex(ClientRequestError, "Digest mismatch"):
            client.download_blob(layer, os.path.join(self.temp_dir, "kubelogin.zip"))
        self.assertEqual(len([c for c in registry.calls if "/blobs/" in c[0]]), 1)

    def test_install_keeps_existing_binary_on_failure(self):
        install_location = os.path.join(self.temp_dir, "kubelogin")
        with open(install_location, "wb") as f:
            f.write(b"old")
        for registry, name in ((FakeRegistry(blob_override=b"tampered-archive!"), "kubelogin"),
                               (FakeRegistry(), "unexpected")):
            with mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls:
                session_cls.return_value.get.side_effect = registry.get
                with self.assertRaises(ClientRequestError):
                    install_binary_from_registry(REGISTRY, REPO, name, "v0.2.22", "linux", "amd64",
                                                 install_location)
            with open(install_location, "rb") as f:
                self.assertEqual(f.read(), b"old")
            self.assertEqual(os.listdir(self.temp_dir), ["kubelogin"])

    def test_install_latest(self):
        install_location = os.path.join(self.temp_dir, "kubelogin")
        registry = FakeRegistry()
        with mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls:
            session_cls.return_value.get.side_effect = registry.get
            version = install_binary_from_registry(REGISTRY, REPO, "kubelogin", "latest", "darwin", "arm64",
                                                   install_location)
        self.assertEqual(version, "v0.2.22")
        with open(install_location, "rb") as f:
            self.assertEqual(f.read(), b"darwin-arm64-binary")
        self.assertEqual(os.listdir(self.temp_dir), ["kubelogin"])

    def test_install_stages_in_private_directory(self):
        # Downloads are written only inside a fresh 0700 directory in the install directory, never to a
        # predictable path next to the target.
        install_location = os.path.join(self.temp_dir, "kubelogin")
        written = []
        real_open = open

        def tracking_open(path, mode="r", *args, **kwargs):
            if "w" in mode:
                written.append(os.path.abspath(path))
            return real_open(path, mode, *args, **kwargs)

        registry = FakeRegistry()
        with mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls, \
                mock.patch("azure.cli.command_modules.acs._oci_binary_installer.open", tracking_open, create=True):
            session_cls.return_value.get.side_effect = registry.get
            install_binary_from_registry(REGISTRY, REPO, "kubelogin", "v0.2.22", "linux", "amd64", install_location)
        self.assertTrue(written)
        staging_dirs = {os.path.dirname(path) for path in written}
        self.assertEqual(len(staging_dirs), 1)
        staging_dir = staging_dirs.pop()
        self.assertEqual(os.path.dirname(staging_dir), os.path.abspath(self.temp_dir))
        self.assertNotEqual(staging_dir, os.path.abspath(self.temp_dir))
        self.assertEqual(os.listdir(self.temp_dir), ["kubelogin"])

    @unittest.skipIf(os.name == "nt", "creating symlinks requires extra privileges on Windows")
    def test_install_does_not_follow_planted_symlinks(self):
        # A symlink planted at the previously predictable staging paths must not be written through, even when
        # the download fails validation.
        install_location = os.path.join(self.temp_dir, "kubelogin")
        victim = os.path.join(self.temp_dir, "victim")
        with open(victim, "wb") as f:
            f.write(b"victim")
        for suffix in (".zip", ".download"):
            os.symlink(victim, os.path.join(self.temp_dir, ".kubelogin.{}{}".format(os.getpid(), suffix)))
        for registry in (FakeRegistry(blob_override=b"tampered-archive!"), FakeRegistry()):
            with mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls:
                session_cls.return_value.get.side_effect = registry.get
                try:
                    install_binary_from_registry(REGISTRY, REPO, "kubelogin", "v0.2.22", "linux", "amd64",
                                                 install_location)
                except ClientRequestError:
                    pass
            with open(victim, "rb") as f:
                self.assertEqual(f.read(), b"victim")

    def _install(self, registry, *args):
        with mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls:
            session_cls.return_value.get.side_effect = registry.get
            return install_binary_from_registry(REGISTRY, REPO, *args)

    def test_binary_path_in_archive(self):
        self.assertEqual(binary_path_in_archive("kubectl", "linux", "arm64"), "bin/linux_arm64/kubectl")
        self.assertEqual(binary_path_in_archive("kubectl", "windows", "amd64"), "bin/windows_amd64/kubectl.exe")

    def test_install_kubectl_zip(self):
        for os_name, arch in PLATFORMS:
            with self.subTest(platform="{}/{}".format(os_name, arch)):
                install_location = os.path.join(self.temp_dir, "kubectl")
                self.assertEqual(self._install(FakeRegistry(name="kubectl"), "kubectl", "v0.2.22", os_name, arch,
                                               install_location), "v0.2.22")
                with open(install_location, "rb") as f:
                    self.assertEqual(f.read(), "{}-{}-binary".format(os_name, arch).encode())
                self.assertEqual(os.listdir(self.temp_dir), ["kubectl"])

    def test_install_rejects_raw_binary_layer(self):
        install_location = os.path.join(self.temp_dir, "kubectl")
        with open(install_location, "wb") as f:
            f.write(b"old")
        with self.assertRaisesRegex(ClientRequestError, "expected one zip layer"):
            self._install(FakeRegistry(raw=True, name="kubectl"), "kubectl", "v0.2.22", "linux", "amd64",
                          install_location)
        with open(install_location, "rb") as f:
            self.assertEqual(f.read(), b"old")


class TestDirectInstallIntegrity(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.cmd = mock.MagicMock()
        self.cmd.cli_ctx.cloud.name = "AzureCloud"
        self.system = self.enterContext(mock.patch("azure.cli.command_modules.acs.custom.platform.system",
                                                   return_value="Linux"))
        self.post_install = self.enterContext(mock.patch("azure.cli.command_modules.acs.custom.handle_windows_post_install"))
        self.metadata = self.enterContext(mock.patch("azure.cli.command_modules.acs.custom._urlopen_read"))
        self.download = self.enterContext(mock.patch("urllib.request.build_opener")).return_value.open

    def test_windows_kubectl_verifies_the_resolved_release(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl

        self.system.return_value = "Windows"
        self.metadata.return_value = b"v1.34.1\n"
        data = b"kubectl" * 160000
        self.download.side_effect = [io.BytesIO(hashlib.sha256(data).hexdigest().encode()), io.BytesIO(data)]
        location = os.path.join(self.directory, "kubectl.exe")
        k8s_install_kubectl(self.cmd, install_location=location, arch="amd64")
        url = "https://dl.k8s.io/release/v1.34.1/bin/windows/amd64/kubectl.exe"
        self.assertEqual([c.args[0].full_url for c in self.download.call_args_list], [url + ".sha256", url])
        with open(location, "rb") as f:
            self.assertEqual(f.read(), data)
        self.post_install.assert_called_once_with(self.directory, "kubectl.exe")

    def test_kubelogin_verifies_zip_before_selecting_platform(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin

        self.metadata.return_value = b'{"tag_name":"v0.2.23"}'
        data = _zip({_member("linux", "arm64"): b"selected", _member("windows", "amd64"): b"other"})
        checksum = hashlib.sha256(data).hexdigest().upper().encode() + b"  kubelogin.zip\r\n"
        self.download.side_effect = [io.BytesIO(checksum), io.BytesIO(data)]
        location = os.path.join(self.directory, "kubelogin")
        k8s_install_kubelogin(self.cmd, install_location=location, arch="arm64", gh_token="test-only")
        url = "https://github.com/Azure/kubelogin/releases/download/v0.2.23/kubelogin.zip"
        requests_made = [c.args[0] for c in self.download.call_args_list]
        self.assertEqual([r.full_url for r in requests_made], [url + ".sha256", url])
        self.assertTrue(all(r.get_header("Authorization") is None for r in requests_made))
        with open(location, "rb") as f:
            self.assertEqual(f.read(), b"selected")
        self.assertEqual(os.listdir(self.directory), ["kubelogin"])

    def test_mirror_mismatch_preserves_installation_and_skips_extraction(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl, k8s_install_kubelogin

        self.system.return_value = "Windows"
        self.metadata.return_value = b"unexpected"
        location = os.path.join(self.directory, "client.exe")
        with open(location, "wb") as f:
            f.write(b"existing")
        for install, asset in ((k8s_install_kubectl, "bin/windows/amd64/kubectl.exe"),
                               (k8s_install_kubelogin, "kubelogin.zip")):
            with self.subTest(asset=asset), mock.patch("zipfile.ZipFile") as archive:
                self.download.reset_mock()
                self.download.side_effect = [io.BytesIO(b"0" * 64), io.BytesIO(b"unexpected")]
                with self.assertRaisesRegex(ClientRequestError, "did not match.*SHA-256"):
                    install(self.cmd, client_version="1.2.3", install_location=location,
                            source_url="https://example.com/mirror", arch="amd64")
                url = "https://example.com/mirror/v1.2.3/" + asset
                self.assertEqual([c.args[0].full_url for c in self.download.call_args_list], [url + ".sha256", url])
                archive.assert_not_called()
                self.post_install.assert_not_called()
                with open(location, "rb") as f:
                    self.assertEqual(f.read(), b"existing")
                self.assertEqual(os.listdir(self.directory), ["client.exe"])

    def test_invalid_or_unavailable_checksum_prevents_download(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl

        location = os.path.join(self.directory, "kubectl")
        digest = b"f" * 64
        for checksum in (OSError("not found"), b"", b"g" * 64, digest + b"  other",
                         digest + b"\n" + digest, digest + b" " * 4096):
            with self.subTest(checksum=str(checksum)[:80]):
                self.download.reset_mock()
                self.download.side_effect = [io.BytesIO(checksum) if isinstance(checksum, bytes) else checksum]
                with self.assertRaisesRegex(ClientRequestError, "SHA-256"):
                    k8s_install_kubectl(self.cmd, client_version="1.2.3", install_location=location, arch="amd64")
                self.download.assert_called_once()
                self.assertEqual(os.listdir(self.directory), [])

    def test_verified_archive_missing_platform_preserves_installation(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin

        location = os.path.join(self.directory, "kubelogin")
        with open(location, "wb") as f:
            f.write(b"existing")
        data = _zip({_member("linux", "arm64"): b"other"})
        self.download.side_effect = [io.BytesIO(hashlib.sha256(data).hexdigest().encode()), io.BytesIO(data)]
        with self.assertRaisesRegex(ClientRequestError, "bin/linux_amd64/kubelogin"):
            k8s_install_kubelogin(self.cmd, client_version="0.2.23", install_location=location, arch="amd64")
        with open(location, "rb") as f:
            self.assertEqual(f.read(), b"existing")
        self.assertEqual(os.listdir(self.directory), ["kubelogin"])

    def test_rejects_insecure_mirror_before_access(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl, k8s_install_kubelogin

        for install in (k8s_install_kubectl, k8s_install_kubelogin):
            with self.subTest(tool=install.__name__), self.assertRaisesRegex(InvalidArgumentValueError, "HTTPS"):
                install(self.cmd, source_url="http://example.com", install_location=os.path.join(self.directory, "tool"))
        self.metadata.assert_not_called()
        self.download.assert_not_called()


class TestInstallKubeloginSource(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.install_location = os.path.join(self.temp_dir, "bin", "kubelogin")

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    @staticmethod
    def _cmd(cloud_name):
        cmd = mock.MagicMock()
        cmd.cli_ctx.cloud.name = cloud_name
        return cmd

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    def test_china_cloud_installs_from_mcr_azure_cn(self, mock_urlretrieve, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin

        def fake_install(registry, repository, name, version, os_name, arch, install_location):
            open(install_location, "w").close()
            return version
        mock_install.side_effect = fake_install
        k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="0.2.22",
                              install_location=self.install_location, arch="arm64")
        mock_install.assert_called_once_with("mcr.azure.cn", "aks/packages/cli/azure/kubelogin", "kubelogin",
                                             "v0.2.22", "linux", "arm64", self.install_location)
        mock_urlretrieve.assert_not_called()
        self.assertTrue(os.access(self.install_location, os.X_OK))

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Windows")
    @mock.patch("azure.cli.command_modules.acs.custom.handle_windows_post_install")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_china_cloud_windows_uses_windows_amd64(self, mock_install, _, __):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        mock_install.side_effect = lambda *args: open(args[6], "w").close()
        location = os.path.join(self.temp_dir, "kubelogin.exe")
        k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="latest", install_location=location,
                              arch="arm64")
        mock_install.assert_called_once_with("mcr.azure.cn", "aks/packages/cli/azure/kubelogin", "kubelogin",
                                             "latest", "windows", "amd64", location)

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_china_cloud_registry_failure_is_not_silently_replaced(self, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        mock_install.side_effect = ClientRequestError("Digest mismatch")
        with self.assertRaisesRegex(ClientRequestError, "mcr.azure.cn/aks/packages/cli/azure/kubelogin"):
            k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="0.2.22",
                                  install_location=self.install_location, arch="amd64")
        self.assertFalse(os.path.exists(self.install_location))

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_china_cloud_file_system_error_is_reported(self, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        from azure.cli.core.azclierror import FileOperationError
        mock_install.side_effect = PermissionError(13, "Permission denied")
        with self.assertRaises(FileOperationError) as ctx:
            k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="0.2.22",
                                  install_location=self.install_location, arch="amd64")
        self.assertIn('Failed to install kubelogin to "{}"'.format(self.install_location), str(ctx.exception))
        self.assertIn("Permission denied", str(ctx.exception))
        self.assertIn("--kubelogin-install-location", ctx.exception.recommendations[0])

    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    def test_china_cloud_explicit_source_url_uses_zip(self, mock_urlretrieve, mock_install):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        from azure.cli.command_modules.acs.tests.latest.utils import create_kubelogin_zip
        mock_urlretrieve.side_effect = create_kubelogin_zip
        location = os.path.join(self.temp_dir, "kubelogin.exe" if os.name == "nt" else "kubelogin")
        k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="0.2.22", install_location=location,
                              source_url="https://example.com/kubelogin", arch="amd64")
        mock_install.assert_not_called()
        self.assertEqual(mock_urlretrieve.call_args[0][0], "https://example.com/kubelogin/v0.2.22/kubelogin.zip")
        self.assertTrue(os.path.exists(location))

    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    def test_public_cloud_still_uses_github(self, mock_urlretrieve, mock_install):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        from azure.cli.command_modules.acs.tests.latest.utils import create_kubelogin_zip
        mock_urlretrieve.side_effect = create_kubelogin_zip
        location = os.path.join(self.temp_dir, "kubelogin.exe" if os.name == "nt" else "kubelogin")
        k8s_install_kubelogin(self._cmd("AzureCloud"), client_version="0.2.22", install_location=location,
                              arch="amd64")
        mock_install.assert_not_called()
        self.assertEqual(mock_urlretrieve.call_args[0][0],
                         "https://github.com/Azure/kubelogin/releases/download/v0.2.22/kubelogin.zip")


class TestInstallKubectlSource(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    @staticmethod
    def _cmd(cloud_name):
        cmd = mock.MagicMock()
        cmd.cli_ctx.cloud.name = cloud_name
        return cmd

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    @mock.patch("azure.cli.command_modules.acs.custom._urlopen_read")
    def test_china_cloud_installs_from_mcr_azure_cn(self, mock_urlopen_read, mock_urlretrieve, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl
        mock_install.side_effect = lambda *args: open(args[6], "w").close()
        location = os.path.join(self.temp_dir, "bin", "kubectl")
        for version, expected in (("1.37.2", "v1.37.2"), ("latest", "latest")):
            with self.subTest(version=version):
                mock_install.reset_mock()
                k8s_install_kubectl(self._cmd("AzureChinaCloud"), client_version=version, install_location=location,
                                    arch="arm64")
                mock_install.assert_called_once_with("mcr.azure.cn", "aks/packages/cli/kubernetes/kubectl",
                                                     "kubectl", expected, "linux", "arm64", location)
                self.assertTrue(os.access(location, os.X_OK))
        mock_urlretrieve.assert_not_called()
        mock_urlopen_read.assert_not_called()

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Windows")
    @mock.patch("azure.cli.command_modules.acs.custom.handle_windows_post_install")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_china_cloud_windows_uses_windows_amd64(self, mock_install, _, __):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl
        mock_install.side_effect = lambda *args: open(args[6], "w").close()
        location = os.path.join(self.temp_dir, "kubectl.exe")
        k8s_install_kubectl(self._cmd("AzureChinaCloud"), client_version="1.37.2", install_location=location,
                            arch="arm64")
        mock_install.assert_called_once_with("mcr.azure.cn", "aks/packages/cli/kubernetes/kubectl", "kubectl",
                                             "v1.37.2", "windows", "amd64", location)

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_china_cloud_registry_failure(self, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl
        mock_install.side_effect = ClientRequestError("not available for platform linux/amd64")
        location = os.path.join(self.temp_dir, "kubectl")
        with self.assertRaisesRegex(ClientRequestError, "mcr.azure.cn/aks/packages/cli/kubernetes/kubectl"):
            k8s_install_kubectl(self._cmd("AzureChinaCloud"), client_version="1.37.2", install_location=location,
                                arch="amd64")
        self.assertFalse(os.path.exists(location))

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_china_cloud_file_system_error_is_reported(self, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl
        from azure.cli.core.azclierror import FileOperationError
        location = os.path.join(self.temp_dir, "kubectl")
        # Error from the installer itself (staging / os.replace), and from the chmod after it.
        mock_install.side_effect = PermissionError(13, "Permission denied")
        with self.assertRaises(FileOperationError) as ctx:
            k8s_install_kubectl(self._cmd("AzureChinaCloud"), client_version="1.37.2", install_location=location,
                                arch="amd64")
        self.assertIn('Failed to install kubectl to "{}"'.format(location), str(ctx.exception))
        self.assertIn("--install-location", ctx.exception.recommendations[0])
        self.assertNotIn("--kubelogin-install-location", ctx.exception.recommendations[0])

        mock_install.side_effect = lambda *args: open(args[6], "w").close()
        with mock.patch("azure.cli.command_modules.acs.custom.os.chmod", side_effect=OSError(1, "Operation not permitted")):
            with self.assertRaisesRegex(FileOperationError, "Operation not permitted"):
                k8s_install_kubectl(self._cmd("AzureChinaCloud"), client_version="1.37.2", install_location=location,
                                    arch="amd64")

    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    def test_explicit_source_url_and_public_cloud_download_directly(self, mock_urlretrieve, mock_install):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl
        mock_urlretrieve.side_effect = lambda _, path: open(path, "w").close()
        location = os.path.join(self.temp_dir, "kubectl.exe" if os.name == "nt" else "kubectl")
        for cloud, source_url, prefix in (("AzureChinaCloud", "https://example.com/kubectl", "https://example.com/kubectl/"),
                                          ("AzureCloud", None, "https://dl.k8s.io/release/")):
            with self.subTest(cloud=cloud):
                k8s_install_kubectl(self._cmd(cloud), client_version="1.37.2", install_location=location,
                                    source_url=source_url, arch="amd64")
                self.assertTrue(mock_urlretrieve.call_args[0][0].startswith(prefix + "v1.37.2/bin/"))
        mock_install.assert_not_called()


class TestUnpublishedVersion(unittest.TestCase):
    """A pinned version (or platform) that is not published to mcr.azure.cn: the error recommends installing it
    from its upstream release with an explicit version and base source URL, and that recommendation works."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.temp_dir)

    @staticmethod
    def _cmd(cloud_name):
        cmd = mock.MagicMock()
        cmd.cli_ctx.cloud.name = cloud_name
        return cmd

    def _assert_not_found(self, install, version, expected_recommendation):
        location = os.path.join(self.temp_dir, "bin", "cli")
        with mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux"), \
                mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls:
            registry = FakeRegistry(tags=["v0.2.22", "v1.37.2"])
            session_cls.return_value.get.side_effect = registry.get
            with self.assertRaises(ResourceNotFoundError) as ctx:
                install(self._cmd("AzureChinaCloud"), client_version=version, install_location=location,
                        arch="amd64")
        self.assertIn("was not found", str(ctx.exception))
        self.assertEqual(ctx.exception.recommendations[0],
                         "To install this version from its upstream release instead, specify the version and the "
                         "source explicitly, for example: az aks install-cli " + expected_recommendation)
        self.assertFalse(os.path.exists(location))

    def test_kubectl_missing_version_recommends_explicit_source(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl
        for version in ("1.30.0", "v1.30.0"):
            with self.subTest(version=version):
                self._assert_not_found(k8s_install_kubectl, version,
                                       "--client-version 1.30.0 --base-src-url https://dl.k8s.io/release")

    def test_kubelogin_missing_version_recommends_explicit_source(self):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        self._assert_not_found(k8s_install_kubelogin, "0.1.4",
                               "--kubelogin-version 0.1.4 --kubelogin-base-src-url "
                               "https://github.com/Azure/kubelogin/releases/download")

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_missing_platform_recommends_explicit_source(self, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl
        mock_install.side_effect = ResourceNotFoundError("v1.37.2 is not available for platform linux/arm64.")
        with self.assertRaises(ResourceNotFoundError) as ctx:
            k8s_install_kubectl(self._cmd("AzureChinaCloud"), client_version="1.37.2",
                                install_location=os.path.join(self.temp_dir, "kubectl"), arch="arm64")
        self.assertIn("--client-version 1.37.2 --base-src-url https://dl.k8s.io/release",
                      ctx.exception.recommendations[0])

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    def test_recommended_override_installs_from_upstream(self, mock_urlretrieve, mock_install, _):
        # Following the recommendation in AzureChinaCloud bypasses the registry and downloads the pinned version.
        from azure.cli.command_modules.acs.custom import k8s_install_kubectl, k8s_install_kubelogin
        from azure.cli.command_modules.acs.tests.latest.utils import create_kubelogin_zip
        mock_urlretrieve.side_effect = lambda _, path: open(path, "w").close()
        k8s_install_kubectl(self._cmd("AzureChinaCloud"), client_version="1.30.0",
                            install_location=os.path.join(self.temp_dir, "kubectl"),
                            source_url="https://dl.k8s.io/release", arch="amd64")
        self.assertEqual(mock_urlretrieve.call_args[0][0], "https://dl.k8s.io/release/v1.30.0/bin/linux/amd64/kubectl")
        mock_urlretrieve.side_effect = create_kubelogin_zip
        k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="0.1.4",
                              install_location=os.path.join(self.temp_dir, "kubelogin"),
                              source_url="https://github.com/Azure/kubelogin/releases/download", arch="amd64")
        self.assertEqual(mock_urlretrieve.call_args[0][0],
                         "https://github.com/Azure/kubelogin/releases/download/v0.1.4/kubelogin.zip")
        mock_install.assert_not_called()

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    @mock.patch("azure.cli.command_modules.acs.custom._urlopen_read")
    def test_china_cloud_explicit_source_latest_resolves_from_registry_tags(
            self, mock_urlopen_read, mock_urlretrieve, mock_install, _):
        # --kubelogin-base-src-url without a version: `latest` is the highest vX.Y.Z tag in mcr.azure.cn
        # (not GitHub, not mirror.azure.cn), and the zip is downloaded from the given source.
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        from azure.cli.command_modules.acs.tests.latest.utils import create_kubelogin_zip
        mock_urlretrieve.side_effect = create_kubelogin_zip
        registry = FakeRegistry(tags=["v0.1.4", "v0.2.21", "v0.2.22", "v0.3.0-rc.1"])
        with mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls:
            session_cls.return_value.get.side_effect = registry.get
            k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="latest",
                                  install_location=os.path.join(self.temp_dir, "kubelogin"),
                                  source_url="https://example.com/kubelogin", arch="amd64")
        self.assertTrue(any(c[0] == "https://mcr.azure.cn/v2/aks/packages/cli/azure/kubelogin/tags/list"
                            for c in registry.calls))
        self.assertEqual(mock_urlretrieve.call_args[0][0], "https://example.com/kubelogin/v0.2.22/kubelogin.zip")
        mock_urlopen_read.assert_not_called()  # no GitHub API / mirror.azure.cn lookup
        mock_install.assert_not_called()  # the binary itself comes from the given source

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    def test_china_cloud_explicit_source_latest_registry_failure(self, mock_urlretrieve, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        with mock.patch("azure.cli.command_modules.acs._oci_binary_installer.requests.Session") as session_cls:
            session_cls.return_value.get.side_effect = requests.ConnectionError("reset")
            with self.assertRaises(ClientRequestError) as ctx:
                k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="latest",
                                      install_location=os.path.join(self.temp_dir, "kubelogin"),
                                      source_url="https://example.com/kubelogin", arch="amd64")
        self.assertIn("latest version of kubelogin from mcr.azure.cn/aks/packages/cli/azure/kubelogin",
                      str(ctx.exception))
        self.assertIn("--kubelogin-version", ctx.exception.recommendations[0])
        mock_urlretrieve.assert_not_called()

    @mock.patch("azure.cli.command_modules.acs.custom._urlretrieve")
    @mock.patch("azure.cli.command_modules.acs.custom._urlopen_read")
    def test_public_cloud_explicit_source_latest_resolves_from_github(self, mock_urlopen_read, mock_urlretrieve):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        from azure.cli.command_modules.acs.tests.latest.utils import create_kubelogin_zip
        mock_urlopen_read.return_value = json.dumps({"tag_name": "v0.2.22"}).encode()
        mock_urlretrieve.side_effect = create_kubelogin_zip
        k8s_install_kubelogin(self._cmd("AzureCloud"), client_version="latest",
                              install_location=os.path.join(self.temp_dir, "kubelogin.exe" if os.name == "nt"
                                                            else "kubelogin"),
                              source_url="https://example.com/kubelogin", arch="amd64")
        self.assertEqual(mock_urlopen_read.call_args[0][0],
                         "https://api.github.com/repos/Azure/kubelogin/releases/latest")

    @mock.patch("azure.cli.command_modules.acs.custom.platform.system", return_value="Linux")
    @mock.patch("azure.cli.command_modules.acs._oci_binary_installer.install_binary_from_registry")
    def test_other_registry_errors_keep_retry_recommendation(self, mock_install, _):
        from azure.cli.command_modules.acs.custom import k8s_install_kubelogin
        mock_install.side_effect = ClientRequestError("Failed to reach registry mcr.azure.cn")
        with self.assertRaises(ClientRequestError) as ctx:
            k8s_install_kubelogin(self._cmd("AzureChinaCloud"), client_version="0.2.22",
                                  install_location=os.path.join(self.temp_dir, "kubelogin"), arch="amd64")
        self.assertIn("Please retry later, or use --kubelogin-base-src-url", ctx.exception.recommendations[0])


if __name__ == "__main__":
    unittest.main()
