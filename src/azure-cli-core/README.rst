Microsoft Azure CLI Core Module
==================================

Configuration directory permissions
===================================

On POSIX systems, Azure CLI creates new per-user configuration and extension
root directories with owner-only permissions (``0700``, subject to the process
umask). This includes custom configuration and user extension locations.
Existing directory permissions, parent directory permissions, and system-wide
extension directory permissions are not changed. Administrators should review
existing locations separately and ensure that untrusted users cannot modify
or replace configuration or extension directories.

Release History
===============

See `Release History on GitHub <https://github.com/Azure/azure-cli/blob/dev/src/azure-cli-core/HISTORY.rst>`__.
