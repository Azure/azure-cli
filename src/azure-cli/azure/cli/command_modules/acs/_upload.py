# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

"""Checked AKS inputs for CLI builds that predate the shared Core upload helpers."""

import os
import stat
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

from azure.cli.core import util
from azure.cli.core.azclierror import FileOperationError, InvalidArgumentValueError


def validate_upload_path(path, *, allow_missing=False):
    if not allow_missing and hasattr(util, 'validate_upload_path'):
        return util.validate_upload_path(path)
    path = Path(path)
    for component in reversed((path, *path.parents)):
        try:
            info = component.lstat()
        except OSError as ex:
            # Key generation may create missing directories, but '..' could return to an unchecked existing path.
            if allow_missing and isinstance(ex, FileNotFoundError) and '..' not in path.relative_to(component).parts:
                return None
            raise InvalidArgumentValueError(f"Cannot access '{path}'. Specify a readable path.") from ex
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise InvalidArgumentValueError(f"Specify a path without links or reparse points for '{path}'.")
    return info


def _open_windows_no_follow(name, flags):
    try:
        import _winapi
        import msvcrt
    except ImportError as ex:
        raise FileOperationError("This runtime cannot safely open Windows files for upload.") from ex

    file_traverse = 0x00000020
    file_read_attributes = 0x00000080
    file_share_read = 0x00000001
    file_flag_open_reparse_point = 0x00200000
    file_flag_backup_semantics = 0x02000000

    def open_component(component, access, expected_type, cleanup):
        # Deny write and delete sharing until the leaf has been opened and checked.
        handle = _winapi.CreateFile(str(component), access, file_share_read, _winapi.NULL,
                                    _winapi.OPEN_EXISTING, file_flag_open_reparse_point | file_flag_backup_semantics,
                                    _winapi.NULL)
        try:
            fd = msvcrt.open_osfhandle(handle, flags)
        except OSError:
            _winapi.CloseHandle(handle)
            raise
        cleanup.callback(os.close, fd)
        info = os.fstat(fd)
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or not expected_type(info.st_mode):
            raise InvalidArgumentValueError(f"Specify a regular file without links or reparse points for '{name}'.")
        return fd

    path = Path(os.path.abspath(name))
    with ExitStack() as target:
        with ExitStack() as directories:
            # Pin parents without requiring permission to list their contents.
            for parent in reversed(path.parents):
                open_component(parent, file_traverse | file_read_attributes, stat.S_ISDIR, directories)
            fd = open_component(path, _winapi.GENERIC_READ, stat.S_ISREG, target)
        target.pop_all()  # Transfer ownership of the checked file descriptor to open().
        return fd


def _open_no_follow(name, flags):
    if sys.platform == 'win32':
        return _open_windows_no_follow(name, flags)
    if os.open not in os.supports_dir_fd or not all(
            hasattr(os, attr) for attr in ('O_DIRECTORY', 'O_NOFOLLOW', 'O_NONBLOCK')):
        raise InvalidArgumentValueError("This platform cannot safely open files for upload.")

    # Keep parent directories pinned until the file is open.
    parts = Path(name).parts
    parent = None
    with ExitStack() as directories:
        for part in parts[:-1]:
            parent = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, 'O_PATH', os.O_RDONLY), dir_fd=parent)
            directories.callback(os.close, parent)
        return os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)


@contextmanager
def _open_upload(path):
    if hasattr(util, 'open_regular_file'):
        with open(path, 'rb', opener=util.open_regular_file) as source:
            yield source
        return

    info = validate_upload_path(path)
    if not stat.S_ISREG(info.st_mode):
        raise InvalidArgumentValueError(f"Specify a regular file for '{path}'.")
    with ExitStack() as stack:
        try:
            source = stack.enter_context(open(path, 'rb', opener=_open_no_follow))
            if not os.path.samestat(info, os.fstat(source.fileno())):
                raise InvalidArgumentValueError(f"File '{path}' changed while opening it.")
        except OSError as ex:
            raise InvalidArgumentValueError(f"Cannot open '{path}'. Specify a readable regular file.") from ex
        yield source


def read_upload_text(path):
    with _open_upload(path) as source:
        data = source.read()
    for encoding in ('utf-8-sig', 'utf-16', 'utf-16le', 'utf-16be'):
        try:
            return data.decode(encoding).replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeError:
            continue
    raise InvalidArgumentValueError(f"Cannot decode '{path}'. Specify a text file.")


def add_file_to_zip(archive, path, arcname):
    if hasattr(util, 'add_file_to_zip'):
        return util.add_file_to_zip(archive, path, arcname)

    import shutil
    import time
    import zipfile

    with _open_upload(path) as source:
        info = os.fstat(source.fileno())
        entry = zipfile.ZipInfo(os.path.normpath(arcname), time.localtime(info.st_mtime)[:6])
        entry.external_attr = (info.st_mode & 0xffff) << 16
        entry.file_size = info.st_size
        entry.compress_type = archive.compression
        with archive.open(entry, 'w') as destination:
            shutil.copyfileobj(source, destination)
