# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import re
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from azure.cli.command_modules.acr._archive_utils import IgnoreRule, _pack_source_code


class AcrArchiveUtilsTests(unittest.TestCase):
    def test_ignore_rule(self):
        test_data = (
            ("**/bin", "folder1/folder2/folder3/bin", True),
            ("**/bin", "user/roundrobin", False),
            ("**/bin", "user/bin/hello", False),
            ("**/bin", "bin", True),
            ("*/bin", "bin", False),
            ("**/bin", "user/bin", True),
            ("src/**/bin", "src/bin", True),
            ("src/**/bin", "src/a/b/bin", True),
            ("src/**/bin", "src/roundrobin", False),
            ("**//bin", "user/roundrobin", False),
            ("**/bin/**", "bin", False),
            ("**/bin/**", "bin/hello", True),
            ("**/bin/**", "user/bin", False),
            ("**/bin/**", "user/bin/hello", True),            
            ("**/bin/**", "user1/user2/bin/user3/user4", True),
            ("**/bin/**", "user/bin/roundroubin", True),
            ("**/bin/**", "user/roundroubin/bin", False),
            ("**/bin/**/bin", "bin", False),
            ("**/bin/**/bin", "user/roundroubin/abc/bin", False),
            ("**/bin/**/bin", "user/bin/roundroubin/roundroubin", False),
            ("**/bin/**/bin", "user/bin/abc/bin", True),
            ("**/bin/**/bin", "user/bin/roundroubin/bin/file", False),
            ("abc", "abc", True),
            ("*", "abc", True),
            ("*c", "abc", True),
            ("a*", "a", True),
            ("a*", "abc", True),
            ("a*", "ab/c", False),
            ("a*/b", "abc/b", True),
            ("a*/b", "a/c/b", False),
            ("a*b*c*d*e*/f", "axbxcxdxe/f", True),
            ("a*b*c*d*e*/f", "axbxcxdxexxx/f", True),
            ("a*b*c*d*e*/f", "axbxcxdxe/xxx/f", False),
            ("a*b*c*d*e*/f", "axbxcxdxexxx/fff", False),
            ("a*b?c*x", "abxbbxdbxebxczzx", True),
            ("a*b?c*x", "abxbbxdbxebxczzy", False),
            ("a?b", "a☺b", True),
            ("a?b", "a/b", False),
            ("a*b", "a/b", False),
            ("*x", "xxx", True),
        )
        for rule, value, expected in test_data:
            with self.subTest(expected=expected, value=value, rule=rule):
                item = IgnoreRule(rule=rule)
                matched = bool(re.match(item.pattern, value))
                self.assertEqual(expected, matched)

    def test_acr_pack_recursive_ignore(self):
        with TemporaryDirectory() as tmp:
            context = Path(tmp) / "context"
            (context / "logs").mkdir(parents=True)
            dockerfile = context / "Dockerfile"
            dockerfile.write_text("FROM scratch\n", encoding="utf-8")
            (context / ".dockerignore").write_text("**/*.log\n!**/keep.log\n", encoding="utf-8")
            for folder in (context, context / "logs"):
                (folder / "build.log").touch()
                (folder / "keep.log").touch()

            archive = Path(tmp) / "context.tar.gz"
            _pack_source_code(str(context), str(archive), str(dockerfile), "build.Dockerfile")
            with tarfile.open(archive) as tar:
                logs = {name for name in tar.getnames() if name.endswith(".log")}
            self.assertEqual(logs, {"keep.log", "logs/keep.log"})
