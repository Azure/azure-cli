# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import platform
import re
import shutil
import subprocess
import datetime
import stat
from urllib.parse import urlparse
from urllib.request import urlopen
from azure.cli.core._profile import Profile
from azure.cli.core.api import get_config_dir
from knack.log import get_logger
from knack.util import CLIError
from packaging.version import InvalidVersion, parse as parse_version

logger = get_logger(__name__)


STORAGE_RESOURCE_ENDPOINT = "https://storage.azure.com"
SERVICES = {'blob', 'file'}
AZCOPY_VERSION = '10.13.0'


class AzCopy:
    def __init__(self, creds=None):
        self.system = platform.system()
        install_location = os.path.realpath(_get_default_install_location())
        self.executable = None
        if os.path.isfile(install_location):
            self.executable = install_location
            version = self.check_version()
            if not _is_supported_version(version):
                self.executable = None
        else:
            executable_name = "azcopy.exe" if self.system == "Windows" else "azcopy"
            system_executable = _resolve_system_executable(
                executable_name, require_exact_name=self.system == "Windows")
            if system_executable:
                self.executable = system_executable
                version = self.check_version()
                if not _is_supported_version(version):
                    self.executable = None
        self.creds = creds
        if not self.executable:
            logger.warning("Azcopy not found, installing at %s", install_location)
            self.install_azcopy(install_location)
            self.executable = install_location

    def install_azcopy(self, install_location):
        install_dir = os.path.dirname(install_location)
        if not os.path.exists(install_dir):
            os.makedirs(install_dir)
        file_extension = 'zip'
        if self.system == 'Windows':
            if platform.machine().endswith('64'):
                file_url = 'https://aka.ms/downloadazcopy-v10-windows'
                if _verify_url(file_url) is None:
                    file_url = _verify_url('https://aka.ms/InstallAzCopyForCLIWindowsX64')
            else:
                file_url = 'https://aka.ms/downloadazcopy-v10-windows-32bit'
                if _verify_url(file_url) is None:
                    file_url = _verify_url('https://aka.ms/InstallAzCopyForCLIWindows')
        elif self.system == 'Linux':
            file_extension = 'tar.gz'
            file_url = 'https://aka.ms/downloadazcopy-v10-linux'
            if _verify_url(file_url) is None:
                file_url = _verify_url('https://aka.ms/InstallAzCopyForCLILinux')
        elif self.system == 'Darwin':
            file_url = 'https://aka.ms/downloadazcopy-v10-mac'
            if _verify_url(file_url) is None:
                file_url = _verify_url('https://aka.ms/InstallAzCopyForCLIDarwin')
        else:
            raise CLIError('Azcopy executable does not exist for {}.'.format(self.system))
        azcopy_install_guide = 'https://learn.microsoft.com/azure/storage/common/storage-use-azcopy-v10'
        if not file_url:
            raise CLIError('Error while attempting to download azcopy. You could manually install the azcopy '
                           'executable to {} by following the guide here: {}'.format(install_dir,
                                                                                     azcopy_install_guide))
        try:
            os.chmod(install_dir, os.stat(install_dir).st_mode | stat.S_IWUSR)
            _urlretrieve(file_url, install_location, file_extension)
            os.chmod(install_location,
                     os.stat(install_location).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        except (OSError, CLIError) as err:
            raise CLIError('Error while attempting to download azcopy from {}. You could manually install the azcopy '
                           'executable to {} by following the guide here: {} '
                           '({})'.format(file_url, install_dir, azcopy_install_guide, err))

    def check_version(self):
        try:
            args = [self.executable] + ["--version"]
            out_bytes = subprocess.check_output(args)
            out_text = out_bytes.decode('utf-8')
            match = re.search(r"azcopy version (.+?)(?:\r?\n|$)", out_text)
            return match.group(1) if match else ""
        except (OSError, subprocess.CalledProcessError, UnicodeError):
            return ""

    def run_command(self, args):
        args = [self.executable] + args
        args_hides = args.copy()
        for i, v in enumerate(args_hides):
            if v.find('sig') > 0:
                args_hides[i] = v[0:v.index('sig') + 4]
        logger.warning("Azcopy command: %s", args_hides)
        env_kwargs = {}
        if self.creds and self.creds.tenant_id:
            env_kwargs = {'AZCOPY_TENANT_ID': self.creds.tenant_id,
                          'AZCOPY_AUTO_LOGIN_TYPE': 'AzCLI'}
        result = subprocess.call(args, env=dict(os.environ, **env_kwargs))
        if result > 0:
            raise CLIError('Failed to perform {} operation.'.format(args[1]))

    def copy(self, source, destination, flags=None):
        flags = flags or []
        self.run_command(['copy', source, destination] + flags)

    def remove(self, target, flags=None):
        flags = flags or []
        self.run_command(['remove', target] + flags)

    def sync(self, source, destination, flags=None):
        flags = flags or []
        self.run_command(['sync', source, destination] + flags)


def _resolve_system_executable(executable, require_exact_name=False):
    resolved_path = shutil.which(executable)
    if not resolved_path:
        return None
    if (require_exact_name and
            os.path.normcase(os.path.basename(resolved_path)) != os.path.normcase(executable)):
        logger.warning("Ignoring %s because PATH resolved it to an unexpected file type.", executable)
        return None
    if not os.path.isabs(resolved_path):
        logger.warning("Ignoring %s because PATH resolved it to a relative path.", executable)
        return None

    try:
        cwd = os.path.abspath(os.getcwd())
        resolved_real_path = os.path.realpath(resolved_path)
        resolved_dirs = (
            os.path.dirname(resolved_path),
            os.path.dirname(resolved_real_path),
        )
    except (OSError, ValueError):
        logger.warning("Ignoring %s because its path could not be validated.", executable)
        return None

    for resolved_dir in resolved_dirs:
        try:
            is_cwd = os.path.samefile(resolved_dir, cwd)
        except (OSError, ValueError):
            is_cwd = (os.path.normcase(os.path.normpath(resolved_dir)) ==
                      os.path.normcase(os.path.normpath(cwd)))
        if is_cwd:
            logger.warning("Ignoring %s found in the current working directory.", executable)
            return None

    return resolved_path


def _is_supported_version(version):
    if not version:
        return False
    try:
        return parse_version(version) >= parse_version(AZCOPY_VERSION)
    except InvalidVersion:
        return False


class AzCopyCredentials:  # pylint: disable=too-few-public-methods
    def __init__(self, sas_token=None, token_info=None, tenant_id=None):
        self.sas_token = sas_token
        self.token_info = token_info
        self.tenant_id = tenant_id


def login_auth_for_azcopy(cmd):
    raw_token = Profile(cli_ctx=cmd.cli_ctx).get_raw_token(resource=STORAGE_RESOURCE_ENDPOINT)
    token_info = raw_token[0][2]
    try:
        token_info = _unserialize_non_msi_token_payload(token_info)
    except KeyError:  # unserialized MSI token payload
        # if msi token, only get the tenant_id, AzCopy will get the account token from AzCLI directly
        tenant_id = raw_token[2]
        return AzCopyCredentials(tenant_id=tenant_id)
    return AzCopyCredentials(token_info=token_info)


def client_auth_for_azcopy(cmd, client):
    # prefer oauth mode, if account-key/sas-token is not provided
    is_oauth = True
    credential = client.credential
    sas_indicators = ["sig=", "sv=", "sr=", "se=", "sp="]
    if credential:
        if isinstance(credential, dict) and "account_key" in credential:
            is_oauth = False
        elif hasattr(credential, "account_key"):
            is_oauth = False
        elif isinstance(credential, str):
            for indicator in sas_indicators:
                if indicator in credential:
                    is_oauth = False
                    break
    elif getattr(client, "url", None):
        query = urlparse(client.url).query
        if any(indicator in query for indicator in sas_indicators):
            is_oauth = False

    if is_oauth:
        raw_token = Profile(cli_ctx=cmd.cli_ctx).get_raw_token(resource=STORAGE_RESOURCE_ENDPOINT)
        token_info = raw_token[0][2]
        try:
            token_info = _unserialize_non_msi_token_payload(token_info)
        except KeyError:  # unserialized token payload
            # if msi token, only get the tenant_id, AzCopy will get the account token from AzCLI directly
            tenant_id = raw_token[2]
            return AzCopyCredentials(tenant_id=tenant_id)
        return AzCopyCredentials(token_info=token_info)

    return None


def _unserialize_non_msi_token_payload(token_info):
    import jwt  # pylint: disable=import-error

    parsed_authority = urlparse(token_info['_authority'])
    decode = jwt.decode(token_info['accessToken'], algorithms=['RS256'], options={"verify_signature": False})
    return {
        'access_token': token_info['accessToken'],
        'refresh_token': token_info['refreshToken'],
        'expires_in': str(token_info['expiresIn']),
        'not_before': str(decode['nbf']),
        'expires_on': str(int((datetime.datetime.strptime(
            token_info['expiresOn'], "%Y-%m-%d %H:%M:%S.%f")).timestamp())),
        'resource': STORAGE_RESOURCE_ENDPOINT,
        'token_type': token_info['tokenType'],
        '_tenant': parsed_authority.path.strip('/'),
        '_client_id': token_info['_clientId'],
        '_ad_endpoint': '{uri.scheme}://{uri.netloc}'.format(uri=parsed_authority)
    }


def _generate_sas_token(cmd, account_name, account_key, service, resource_types='sco', permissions='rwdlacup',
                        protocol=None):
    kwargs = {
        'account_name': account_name,
        'account_key': account_key,
        'resource_types': resource_types,
        'permission': permissions,
        'protocol': protocol
    }
    from ..util import create_short_lived_blob_service_sas_track2, create_short_lived_file_service_sas_track2
    if service == 'blob':
        sas_token = create_short_lived_blob_service_sas_track2(cmd, **kwargs)
    elif service == 'file':
        sas_token = create_short_lived_file_service_sas_track2(cmd, **kwargs)
    return sas_token


def _get_default_install_location():
    system = platform.system()
    _config_dir = get_config_dir()
    _azcopy_installation_dir = os.path.join(_config_dir, "bin")
    if system == 'Windows':
        install_location = os.path.join(_azcopy_installation_dir, 'azcopy.exe')
    elif system in ('Linux', 'Darwin'):
        install_location = os.path.join(_azcopy_installation_dir, 'azcopy')
    else:
        raise CLIError('The {} platform is not currently supported. If you want to know which platforms are supported, '
                       'please refer to the document for supported platforms: '
                       'https://learn.microsoft.com/en-us/azure/storage/common/storage-use-azcopy-v10#download-azcopy'
                       .format(system))
    return install_location


def _urlretrieve(url, install_location, file_extension):
    import io
    logger.warning('Downloading AzCopy from %s', url)
    res = urlopen(url)
    if res.status != 200:
        raise CLIError('Invalid downloading url {}'.format(url))
    compressedFile = io.BytesIO(res.read())
    if file_extension == 'zip':
        try:
            import zipfile
            zip_file = zipfile.ZipFile(compressedFile)
            for fileName in zip_file.namelist():
                if fileName.endswith('azcopy') or fileName.endswith('azcopy.exe'):
                    with open(install_location, 'wb') as f:
                        f.write(zip_file.read(fileName))
        except Exception as ex:  # pylint: disable=broad-except
            raise CLIError(ex)
    else:
        try:
            import tarfile
            with tarfile.open(fileobj=compressedFile, mode="r:gz") as tar:
                for tarinfo in tar:
                    if tarinfo.isfile() and tarinfo.name.endswith('azcopy'):
                        with open(install_location, 'wb') as f:
                            f.write(tar.extractfile(tarinfo).read())
        except Exception as ex:  # pylint: disable=broad-except
            raise CLIError(ex)


def _verify_url(url):
    from urllib.error import HTTPError, URLError
    try:
        response = urlopen(url)
        if response.code == 200:
            return url
        return None
    except (HTTPError, URLError):
        logger.warning('There is an error downloading from the url: %s', url)
        return None
