# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import sys
import tempfile
import unittest
from unittest import mock

from msal_extensions.persistence import PersistenceNotFound

from azure.cli.core.auth.persistence import build_persistence


class ItemNotFound(Exception):
    ITEM_NOT_FOUND = -25300
    exit_status = ITEM_NOT_FOUND


class TestKeychainPersistence(unittest.TestCase):

    def setUp(self):
        # Exercise MSAL's account selection without touching the login keychain.
        self.items = {}
        self.keychain = mock.MagicMock()
        self.keychain.KeychainError = ItemNotFound
        client = self.keychain.Keychain.return_value.__enter__.return_value
        client.set_generic_password.side_effect = self._save
        client.get_generic_password.side_effect = self._load
        self.enterContext(mock.patch.dict(sys.modules, {'msal_extensions.osx': self.keychain}))
        self.enterContext(mock.patch.object(sys, 'platform', 'darwin'))
        self.directory = self.enterContext(tempfile.TemporaryDirectory())

    def _save(self, service, account, value):
        self.items[service, account] = value

    def _load(self, service, account):
        if (service, account) not in self.items:
            raise ItemNotFound
        return self.items[service, account]

    def _store(self, *parts):
        return build_persistence(os.path.join(self.directory, *parts), encrypt=True)

    def test_keychain_name_and_isolation(self):
        self._store('msal_token_cache').save('first cache')
        self._store('service_principal_entries').save('secrets')
        self._store('other', 'msal_token_cache').save('second cache')

        self.assertEqual({service for service, _ in self.items}, {'Microsoft Azure CLI'})
        self.assertEqual(self._store('msal_token_cache').load(), 'first cache')
        self.assertEqual(self._store('service_principal_entries').load(), 'secrets')
        self.assertEqual(self._store('other', 'msal_token_cache').load(), 'second cache')

    @unittest.skipIf(os.name == 'nt', 'Requires POSIX directory symlinks')
    def test_config_symlink_shares_cache_with_target(self):
        target = os.path.join(self.directory, 'config')
        os.mkdir(target)
        os.symlink(target, os.path.join(self.directory, 'alias'))

        self._store('alias', 'msal_token_cache').save('first cache')
        self.assertEqual(self._store('config', 'msal_token_cache').load(), 'first cache')

    def test_legacy_item_is_never_accessed(self):
        legacy = ('my_service_name', 'my_account_name')
        self.items[legacy] = 'unknown owner'
        with self.assertRaises(PersistenceNotFound):
            self._store('msal_token_cache').load()
        self._store('msal_token_cache').save('new cache')
        self.assertEqual(self.items[legacy], 'unknown owner')
        self.assertEqual(self._store('msal_token_cache').load(), 'new cache')
        for call in self.keychain.mock_calls:
            self.assertNotEqual(call.args[:2], legacy)
