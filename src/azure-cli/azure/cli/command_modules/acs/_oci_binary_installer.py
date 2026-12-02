# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

"""Minimal anonymous OCI registry client used by `az aks install-cli` to download AKS client binaries
(kubelogin, kubectl) published as OCI artifacts: one image index per `vX.Y.Z` tag, one manifest per
os/architecture whose single layer is a zip that contains exactly one file, the binary at
`bin/<os>_<arch>/<name>[.exe]`."""

import hashlib
import os
import re
import tempfile
import zipfile

import requests
from azure.cli.core.azclierror import ClientRequestError, ResourceNotFoundError
from azure.cli.core.decorators import retry
from knack.log import get_logger
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = get_logger(__name__)

MEDIA_TYPE_OCI_INDEX = "application/vnd.oci.image.index.v1+json"
MEDIA_TYPE_OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
ANNOTATION_TITLE = "org.opencontainers.image.title"

_RETRY_STATUS_CODES = (429, 500, 502, 503, 504)
# Upper bound for a server-sent Retry-After, so a large value cannot stall `az aks install-cli`.
_RETRY_AFTER_MAX = 60
_STABLE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
_BEARER_PARAM = re.compile(r'(\w+)="([^"]*)"')
_LINK_NEXT = re.compile(r'<([^>]+)>\s*;\s*rel="?next"?')
_CHUNK_SIZE = 1024 * 1024
# Failures while streaming a response body (after the headers), which the session's Retry does not cover.
_STREAM_ERRORS = (requests.exceptions.ChunkedEncodingError, requests.ConnectionError, requests.Timeout)


def parse_bearer_challenge(header):
    """Parse a `WWW-Authenticate: Bearer realm=...,service=...,scope=...` header."""
    if not header or not header.lower().startswith("bearer "):
        raise ClientRequestError("Unsupported registry authentication challenge: {}".format(header))
    return dict(_BEARER_PARAM.findall(header))


def latest_stable_tag(tags):
    """Return the highest `vX.Y.Z` tag; pre-release and other tags are ignored."""
    versions = []
    for tag in tags or []:
        match = _STABLE_TAG.match(tag)
        if match:
            versions.append((tuple(int(part) for part in match.groups()), tag))
    if not versions:
        return None
    return max(versions)[1]


def select_platform(index, os_name, architecture):
    """Return the manifest descriptor of the image index entry matching os/architecture."""
    for descriptor in index.get("manifests", []):
        platform = descriptor.get("platform") or {}
        if platform.get("os") == os_name and platform.get("architecture") == architecture:
            return descriptor
    return None


def get_archive_layer(manifest):
    """Return the descriptor of the single zip layer of a client binary manifest.

    The layer is identified by its title (`*.zip`); media types are not relied on."""
    layers = manifest.get("layers") or []
    titles = [(layer.get("annotations") or {}).get(ANNOTATION_TITLE, "") for layer in layers]
    if len(layers) != 1 or not titles[0].lower().endswith(".zip"):
        raise ClientRequestError(
            "Unexpected artifact format: expected one zip layer, got {}.".format(titles))
    return layers[0]


def extract_single_file(archive_path, expected_member, destination):
    """Extract `expected_member` from a zip that must contain exactly that one file."""
    try:
        with zipfile.ZipFile(archive_path) as archive:
            files = [info for info in archive.infolist() if not info.is_dir()]
            if len(files) != 1 or files[0].filename != expected_member:
                raise ClientRequestError("Unexpected archive content: expected only '{}', got {}.".format(
                    expected_member, [info.filename for info in files]))
            with archive.open(files[0]) as src, open(destination, "wb") as dst:
                while True:
                    chunk = src.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    dst.write(chunk)
    except zipfile.BadZipFile as ex:
        raise ClientRequestError("Downloaded archive is not a valid zip: {}".format(ex)) from ex


class _CappedRetry(Retry):
    """Retry that caps a server-sent Retry-After at _RETRY_AFTER_MAX seconds. urllib3's own `retry_after_max`
    parameter needs urllib3 >= 2.6.3, which azure-cli does not require."""

    def get_retry_after(self, response):
        retry_after = super().get_retry_after(response)
        return None if retry_after is None else min(retry_after, _RETRY_AFTER_MAX)


def create_session(retries, backoff):
    """requests session whose transport retries connection errors and 429/5xx responses (honoring Retry-After, capped
    at _RETRY_AFTER_MAX seconds) with exponential backoff. After the last retry the response is returned, so callers
    report its status."""
    retry_policy = _CappedRetry(total=retries, backoff_factor=backoff, status_forcelist=_RETRY_STATUS_CODES,
                                allowed_methods=frozenset({"GET"}), respect_retry_after_header=True,
                                raise_on_status=False)
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry_policy))
    return session


class OciRegistryClient:
    """Anonymous pull client for one repository of an OCI distribution registry."""

    def __init__(self, registry, repository, session=None, timeout=(10, 60), retries=3, backoff=1.0):
        self.registry = registry
        self.repository = repository
        self.session = session or create_session(retries, backoff)
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._token = None

    @property
    def reference(self):
        return "{}/{}".format(self.registry, self.repository)

    def _url(self, path):
        return "https://{}/v2/{}/{}".format(self.registry, self.repository, path)

    def _send(self, url, headers=None, stream=False, params=None, authorize=True):
        """GET through the session; retries on connection errors and 429/5xx come from the session's urllib3
        Retry policy. The registry token is attached only if `authorize` (never to the token request itself)."""
        headers = dict(headers or {})
        if authorize and self._token:
            headers["Authorization"] = "Bearer {}".format(self._token)
        try:
            return self.session.get(url, headers=headers, params=params, stream=stream, timeout=self.timeout,
                                    allow_redirects=True)
        except requests.RequestException as ex:
            raise ClientRequestError("Failed to reach registry {} ({}): {}".format(self.registry, url, ex)) from ex

    def _authenticate(self, challenge_header):
        params = parse_bearer_challenge(challenge_header)
        realm = params.get("realm")
        if not realm:
            raise ClientRequestError("Registry {} returned no token realm.".format(self.registry))
        query = {"service": params.get("service"), "scope": "repository:{}:pull".format(self.repository)}
        response = self._send(realm, params=query, authorize=False)
        if response.status_code != 200:
            raise ClientRequestError("Failed to get an anonymous token from {} (HTTP {}).".format(
                realm, response.status_code))
        body = _json(response, "token request to {}".format(realm))
        self._token = body.get("token") or body.get("access_token")
        if not self._token:
            raise ClientRequestError("Registry {} returned no anonymous token.".format(self.registry))

    def get(self, url, headers=None, stream=False):
        response = self._send(url, headers, stream)
        if response.status_code == 401 and not self._token:
            challenge = response.headers.get("WWW-Authenticate")
            response.close()
            self._authenticate(challenge)
            response = self._send(url, headers, stream)
        return response

    def list_tags(self):
        tags = []
        url = self._url("tags/list")
        while url:
            response = self.get(url)
            if response.status_code != 200:
                raise ClientRequestError("Failed to list tags of {} (HTTP {}).".format(
                    self.reference, response.status_code))
            tags.extend(_json(response, "tags of {}".format(self.reference)).get("tags") or [])
            match = _LINK_NEXT.search(response.headers.get("Link", ""))
            url = requests.compat.urljoin(url, match.group(1)) if match else None
        return tags

    def resolve_latest_version(self):
        tag = latest_stable_tag(self.list_tags())
        if not tag:
            raise ClientRequestError("No released version found in {}.".format(self.reference))
        return tag

    def get_manifest(self, reference, accept):
        response = self.get(self._url("manifests/{}".format(reference)), headers={"Accept": ", ".join(accept)})
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise ClientRequestError("Failed to get manifest {}:{} (HTTP {}).".format(
                self.reference, reference, response.status_code))
        content = response.content
        if ":" in reference:  # a digest reference (tags cannot contain ':')
            _verify_digest(content, reference, "manifest {}".format(reference))
        return _json(response, "manifest {}:{}".format(self.reference, reference))

    def get_platform_manifest(self, tag, os_name, architecture):
        index = self.get_manifest(tag, [MEDIA_TYPE_OCI_INDEX])
        if index is None:
            raise ResourceNotFoundError("Version {} was not found in {}.".format(tag, self.reference))
        descriptor = select_platform(index, os_name, architecture)
        if descriptor is None:
            raise ResourceNotFoundError("{}:{} is not available for platform {}/{}.".format(
                self.reference, tag, os_name, architecture))
        manifest = self.get_manifest(descriptor["digest"], [MEDIA_TYPE_OCI_MANIFEST])
        if manifest is None:
            raise ClientRequestError("Manifest {} was not found in {}.".format(descriptor["digest"], self.reference))
        return manifest

    def download_blob(self, descriptor, destination):
        """Stream a blob to `destination`, verifying its size and sha256 digest.

        The session retries until the response headers arrive; a transfer interrupted while streaming the body
        (connection reset, read timeout) is retried here as a whole, rewriting `destination` from the start.
        A size or digest mismatch of a complete transfer is not retried."""
        download = retry(retry_times=self.retries + 1, interval=self.backoff,
                         exceptions=_STREAM_ERRORS)(self._download_blob_once)
        try:
            download(descriptor, destination)
        except requests.RequestException as ex:  # transient stream errors after retries, or e.g. decoding errors
            raise ClientRequestError("Failed to download blob {} from {}: {}".format(
                descriptor["digest"], self.reference, ex)) from ex

    def _download_blob_once(self, descriptor, destination):
        digest = descriptor["digest"]
        _check_digest_algorithm(digest, "blob {}".format(digest))
        expected_size = descriptor.get("size")
        if not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size < 0:
            raise ClientRequestError("Blob descriptor {} has no valid size: {!r}.".format(digest, expected_size))
        response = self.get(self._url("blobs/{}".format(digest)), stream=True)
        if response.status_code != 200:
            response.close()
            raise ClientRequestError("Failed to download blob {} from {} (HTTP {}).".format(
                digest, self.reference, response.status_code))
        sha256 = hashlib.sha256()
        size = 0
        with response, open(destination, "wb") as f:
            for chunk in response.iter_content(chunk_size=_CHUNK_SIZE):
                if chunk:
                    sha256.update(chunk)
                    size += len(chunk)
                    f.write(chunk)
        if size != expected_size:
            raise ClientRequestError("Size mismatch for blob {}: expected {}, got {}.".format(
                digest, expected_size, size))
        if "sha256:" + sha256.hexdigest() != digest:
            raise ClientRequestError("Digest mismatch for blob {}: got sha256:{}.".format(digest, sha256.hexdigest()))


def _json(response, what):
    """Parse a JSON response body; an unexpected body is reported as a ClientRequestError."""
    try:
        return response.json()
    except ValueError as ex:
        raise ClientRequestError("Invalid response for {}: {}".format(what, ex)) from ex


def _check_digest_algorithm(digest, what):
    """Only sha256 digests are supported; reject anything else before using it."""
    if digest.split(":", 1)[0] != "sha256":
        raise ClientRequestError("Unsupported digest algorithm for {}: {}".format(what, digest))


def _verify_digest(content, digest, what):
    _check_digest_algorithm(digest, what)
    actual = "sha256:" + hashlib.sha256(content).hexdigest()
    if actual != digest:
        raise ClientRequestError("Digest mismatch for {}: got {}.".format(what, actual))


def binary_path_in_archive(name, os_name, architecture):
    """Path of the binary inside the zip layer, e.g. `bin/linux_amd64/kubectl`, `bin/windows_amd64/kubectl.exe`."""
    return "bin/{}_{}/{}{}".format(os_name, architecture, name, ".exe" if os_name == "windows" else "")


def install_binary_from_registry(registry, repository, name, version, os_name, architecture, install_location):
    """Install a client binary `name` (e.g. kubelogin, kubectl) published as an OCI artifact.

    Downloads the zip layer of `registry`/`repository`:`version` for `os_name`/`architecture`, extracts
    `bin/<os>_<arch>/<name>[.exe]` and atomically replaces `install_location`.
    `version` is a tag such as `v0.2.22`, or `latest` to use the highest released tag.
    On any failure the existing file at `install_location` is left untouched."""
    client = OciRegistryClient(registry, repository)
    if version == "latest":
        version = client.resolve_latest_version()
        logger.warning('No version specified, will install the latest version "%s" from "%s"', version,
                       client.reference)
    manifest = client.get_platform_manifest(version, os_name, architecture)
    layer = get_archive_layer(manifest)
    logger.warning('Downloading client to "%s" from "%s:%s" (%s/%s)', install_location, client.reference,
                   version, os_name, architecture)
    # Stage in a private (0700, unpredictable name) directory next to the target: nothing else can pre-create or
    # redirect the staging files, and os.replace stays an atomic rename on the same filesystem.
    install_dir = os.path.dirname(os.path.abspath(install_location))
    with tempfile.TemporaryDirectory(dir=install_dir, prefix=".{}-".format(os.path.basename(install_location))) \
            as staging_dir:
        archive_path = os.path.join(staging_dir, "archive.zip")
        binary_path = os.path.join(staging_dir, "binary")
        client.download_blob(layer, archive_path)
        extract_single_file(archive_path, binary_path_in_archive(name, os_name, architecture), binary_path)
        os.replace(binary_path, install_location)
    return version
