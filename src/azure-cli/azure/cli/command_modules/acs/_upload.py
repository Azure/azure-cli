# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

"""Checked AKS inputs for CLI builds that predate the shared Core upload helpers."""

import os
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path

from azure.cli.core import util
from azure.cli.core.azclierror import InvalidArgumentValueError


def validate_upload_path(path):
    if hasattr(util, 'validate_upload_path'):
        return util.validate_upload_path(path)
    path = Path(path)
    try:
        for component in reversed((path, *path.parents)):
            info = component.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise InvalidArgumentValueError(f"Specify a path without links or reparse points for '{path}'.")
    except OSError as ex:
        raise InvalidArgumentValueError(f"Cannot access '{path}'. Specify a readable path.") from ex
    return info


def _open_no_follow(name, flags):
    if os.open not in os.supports_dir_fd or not hasattr(os, 'O_NOFOLLOW'):
        return os.open(name, flags)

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
