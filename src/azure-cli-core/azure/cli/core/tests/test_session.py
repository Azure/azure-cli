# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
import tempfile
import unittest
from pathlib import Path

from azure.cli.core._session import Session


class TestSession(unittest.TestCase):

    def test_load_resets_file_with_invalid_utf8(self):
        with tempfile.TemporaryDirectory() as config_dir:
            profile = Path(config_dir) / 'azureProfile.json'
            profile.write_bytes(b'{"subscriptions": ["\xff"]}')

            session = Session()
            with self.assertLogs(level='WARNING'):
                session.load(profile)

            self.assertEqual(session.data, {})
            self.assertEqual(json.loads(profile.read_text(encoding='utf-8-sig')), {})
