# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

# pylint: disable=line-too-long
from collections import namedtuple
import io
import os
import sys
import unittest
from unittest import mock
import tempfile
import json
import platform
import stat
import zipfile

from azure.cli.core.azclierror import InvalidArgumentValueError
from azure.cli.core.util import \
    (get_file_json, truncate_text, shell_safe_json_parse, b64_to_hex, hash_string, random_string,
     open_page_in_browser, can_launch_browser, handle_exception, ConfiguredDefaultSetter, send_raw_request,
     should_disable_connection_verify, parse_proxy_resource_id, get_az_user_agent, get_az_rest_user_agent,
     _get_parent_proc_name, is_wsl, run_cmd, run_az_cmd, roughly_parse_command, is_same_origin,
     get_safe_executable_path, get_python_module_cmd, get_latest_version_from_ame_storage,
     add_file_to_zip, open_regular_file, read_file_content, validate_upload_path)
from azure.cli.core.mock import DummyCli


class TestUtils(unittest.TestCase):

    def _assert_headers(self, request_headers, expected_headers):
        actual_headers = dict(request_headers)

        encodings = {
            encoding.strip().lower()
            for encoding in actual_headers.get('Accept-Encoding', '').split(',')
            if encoding.strip()
        }
        self.assertIn('gzip', encodings)
        self.assertIn('deflate', encodings)

        actual_headers.pop('Accept-Encoding', None)
        self.assertDictEqual(actual_headers, expected_headers)

    def test_load_json_from_file(self):
        _, pathname = tempfile.mkstemp()

        # test good case
        with open(pathname, 'w') as good_file:
            good_file.write('{"key1":"value1", "key2":"value2"}')
        result = get_file_json(pathname)
        self.assertEqual('value2', result['key2'])

        # test error case
        with open(pathname, 'w') as bad_file:
            try:
                bad_file.write('{"key1":"value1" "key2":"value2"}')
                get_file_json(pathname)
                self.fail('expect throw on reading from badly formatted file')
            except Exception as ex:  # pylint: disable=broad-except
                self.assertTrue(str(ex).find(
                    'contains error: Expecting value: line 1 column 1 (char 0)'))

    def test_truncate_text(self):
        expected = 'stri [...]'
        actual = truncate_text('string to shorten', width=10)
        self.assertEqual(expected, actual)

    def test_truncate_text_not_needed(self):
        expected = 'string to shorten'
        actual = truncate_text('string to shorten', width=100)
        self.assertEqual(expected, actual)

    def test_truncate_text_zero_width(self):
        with self.assertRaises(ValueError):
            truncate_text('string to shorten', width=0)

    def test_truncate_text_negative_width(self):
        with self.assertRaises(ValueError):
            truncate_text('string to shorten', width=-1)

    def test_shell_safe_json_parse(self):
        dict_obj = {'a': 'b & c'}
        list_obj = [{'a': 'b & c'}]
        failed_strings = []

        valid_dict_strings = [
            '{"a": "b & c"}',
            "{'a': 'b & c'}",
            "{\"a\": \"b & c\"}"
        ]
        for string in valid_dict_strings:
            actual = shell_safe_json_parse(string)
            try:
                self.assertEqual(actual, dict_obj)
            except AssertionError:
                failed_strings.append(string)

        valid_list_strings = [
            '[{"a": "b & c"}]',
            "[{'a': 'b & c'}]",
            "[{\"a\": \"b & c\"}]"
        ]
        for string in valid_list_strings:
            actual = shell_safe_json_parse(string)
            try:
                self.assertEqual(actual, list_obj)
            except AssertionError:
                failed_strings.append(string)

        self.assertEqual(
            len(failed_strings), 0,
            'The following patterns failed: {}'.format(failed_strings))

    def test_hash_string(self):
        def _run_test(length, force_lower):
            import random
            # test a bunch of random strings for collisions
            test_values = []
            for x in range(100):
                rand_len = random.randint(50, 100)
                test_values.append(random_string(rand_len))

            # test each value against eachother to verify hashing properties
            equal_count = 0
            for val1 in test_values:
                result1 = hash_string(val1, length, force_lower)

                # test against the remaining values and against itself, but not those which have
                # come before...
                test_values2 = test_values[test_values.index(val1):]
                for val2 in test_values2:
                    result2 = hash_string(val2, length, force_lower)
                    if val1 == val2:
                        self.assertEqual(result1, result2)
                        equal_count += 1
                    else:
                        self.assertNotEqual(result1, result2)
            self.assertEqual(equal_count, len(test_values))

        # Test digest replication
        _run_test(100, False)

        # Test force_lower
        _run_test(16, True)

    def test_proxy_resource_parse(self):
        mock_proxy_resource_id = "/subscriptions/0000/resourceGroups/clirg/" \
                                 "providers/Microsoft.Network/privateEndpoints/cli/" \
                                 "privateLinkServiceConnections/cliPec/privateLinkServiceConnectionsSubTypes/cliPecSubName"
        result = parse_proxy_resource_id(mock_proxy_resource_id)
        valid_dict_values = {
            'subscription': '0000',
            'resource_group': 'clirg',
            'namespace': 'Microsoft.Network',
            'type': 'privateEndpoints',
            'name': 'cli',
            'child_type_1': 'privateLinkServiceConnections',
            'child_name_1': 'cliPec',
            'child_type_2': 'privateLinkServiceConnectionsSubTypes',
            'child_name_2': 'cliPecSubName',
            'last_child_num': 2
        }
        self.assertEqual(len(result.keys()), len(valid_dict_values.keys()))
        for key, value in valid_dict_values.items():
            self.assertEqual(result[key], value)

        invalid_proxy_resource_id = "invalidProxyResourceID"
        result = parse_proxy_resource_id(invalid_proxy_resource_id)
        self.assertIsNone(result)

    @mock.patch('webbrowser.open', autospec=True)
    @mock.patch('subprocess.Popen', autospec=True)
    def test_open_page_in_browser(self, subprocess_open_mock, webbrowser_open_mock):
        platform = sys.platform.lower()
        open_page_in_browser("http://foo")
        if is_wsl():
            subprocess_open_mock.assert_called_once_with(['powershell.exe', '-NoProfile',
                                                          '-Command', "Start-Process 'http://foo'"])
        elif platform == 'darwin':
            subprocess_open_mock.assert_called_once_with(['open', '--', 'http://foo'])
        else:
            webbrowser_open_mock.assert_called_once_with('http://foo', 2)

    @mock.patch('webbrowser.open', autospec=True)
    @mock.patch('subprocess.Popen', autospec=True)
    def test_open_page_in_browser_on_macos(self, subprocess_open_mock, webbrowser_open_mock):
        url = 'https://example.com/doc%20name?a=1&b=2#section'
        with mock.patch('azure.cli.core.util._get_platform_info', return_value=('darwin', ''), autospec=True):
            open_page_in_browser(url)

        subprocess_open_mock.assert_called_once_with(['open', '--', url])
        webbrowser_open_mock.assert_not_called()

    @mock.patch('azure.cli.core.util._get_platform_info', autospec=True)
    @mock.patch('webbrowser.open', autospec=True)
    @mock.patch('subprocess.Popen', autospec=True)
    def test_open_page_in_browser_rejects_invalid_urls(
            self, subprocess_open_mock, webbrowser_open_mock, get_platform_mock):
        invalid_urls = (None, '', '/docs', 'mailto:help@example.com', 'https:///docs', 'https://:443/docs',
                        'https://[::1', 'https://example.com/a\nb', 'https://example.com/a\x7fb')
        for url in invalid_urls:
            with self.subTest(url=url), self.assertRaises(ValueError):
                open_page_in_browser(url)

        get_platform_mock.assert_not_called()
        subprocess_open_mock.assert_not_called()
        webbrowser_open_mock.assert_not_called()

    @mock.patch('shutil.which', autospec=True)
    @mock.patch('azure.cli.core.util._get_platform_info', autospec=True)
    @mock.patch('webbrowser.get', autospec=True)
    def test_can_launch_browser(self, webbrowser_get_mock, get_platform_mock, which_mock):
        import webbrowser

        # Windows is always fine
        get_platform_mock.return_value = ('windows', '10')
        assert can_launch_browser()

        # MacOS is always fine
        get_platform_mock.return_value = ('darwin', '10')
        assert can_launch_browser()

        # Real linux with browser
        get_platform_mock.return_value = ('linux', '4.15.0-1014-azure')
        browser_mock = mock.MagicMock()
        browser_mock.name = 'www-browser'
        webbrowser_get_mock.return_value = browser_mock
        assert can_launch_browser()

        # Real linux without browser
        get_platform_mock.return_value = ('linux', '4.15.0-1014-azure')
        webbrowser_get_mock.side_effect = webbrowser.Error
        assert not can_launch_browser()

        # WSL Linux with www-browser
        get_platform_mock.return_value = ('linux', '5.10.16.3-microsoft-standard-WSL2')
        browser_mock = mock.MagicMock()
        browser_mock.name = 'www-browser'
        webbrowser_get_mock.return_value = browser_mock
        assert can_launch_browser()

        # WSL Linux without www-browser, but with powershell.exe
        get_platform_mock.return_value = ('linux', '5.10.16.3-microsoft-standard-WSL2')
        webbrowser_get_mock.side_effect = webbrowser.Error
        which_mock.return_value = True
        assert can_launch_browser()

        # Docker container on WSL 2 can't launch browser
        get_platform_mock.return_value = ('linux', '5.10.16.3-microsoft-standard-WSL2')
        import webbrowser
        webbrowser_get_mock.side_effect = webbrowser.Error
        which_mock.return_value = False
        assert not can_launch_browser()

    def test_configured_default_setter(self):
        config = mock.MagicMock()
        config.use_local_config = None
        with ConfiguredDefaultSetter(config, True):
            self.assertEqual(config.use_local_config, True)
        self.assertIsNone(config.use_local_config)

        config.use_local_config = True
        with ConfiguredDefaultSetter(config, False):
            self.assertEqual(config.use_local_config, False)
        self.assertTrue(config.use_local_config)

    @mock.patch('azure.cli.core.__version__', '7.8.9')
    def test_get_az_user_agent(self):
        from azure.cli.core._environment import _ENV_AZ_INSTALLER
        with mock.patch.dict('os.environ', {_ENV_AZ_INSTALLER: 'PIP'}):
            actual = get_az_user_agent()
            self.assertEqual(actual, 'AZURECLI/7.8.9 (PIP)')

        actual = get_az_user_agent()
        self.assertEqual(actual, 'AZURECLI/7.8.9')

    @mock.patch.dict('os.environ')
    @mock.patch('azure.cli.core._profile.Profile.get_raw_token', autospec=True)
    @mock.patch('requests.Session.send', autospec=True)
    def test_send_raw_requests(self, send_mock, get_raw_token_mock):
        if 'AZURE_HTTP_USER_AGENT' in os.environ:
            del os.environ['AZURE_HTTP_USER_AGENT']  # Clear env var possibly added by DevOps

        return_val = mock.MagicMock()
        return_val.is_ok = True
        send_mock.return_value = return_val
        get_raw_token_mock.return_value = ("Bearer", "eyJ0eXAiOiJKV1", None), None, None

        cli_ctx = DummyCli()
        cli_ctx.data = {
            'command': 'rest',
            'safe_params': ['method', 'uri']
        }
        test_arm_active_directory_resource_id = 'https://management.core.windows.net/'
        test_arm_endpoint = 'https://management.azure.com/'
        subscription_id = '00000001-0000-0000-0000-000000000000'
        arm_resource_id = '/subscriptions/{}/resourcegroups/02?api-version=2019-07-01'.format(subscription_id)
        full_arm_rest_url = test_arm_endpoint.rstrip('/') + arm_resource_id
        test_body = '{"b1": "v1"}'

        expected_header = {
            'User-Agent': get_az_rest_user_agent(),
            'Accept': '*/*',
            'Connection': 'keep-alive',
            'Content-Type': 'application/json',
            'CommandName': 'rest',
            'ParameterSetName': 'method uri',
            'Content-Length': '12'
        }
        expected_header_with_auth = expected_header.copy()
        expected_header_with_auth['Authorization'] = 'Bearer eyJ0eXAiOiJKV1'

        # Test basic usage
        # Mock Put Blob https://learn.microsoft.com/en-us/rest/api/storageservices/put-blob
        # Authenticate with service SAS https://learn.microsoft.com/en-us/rest/api/storageservices/create-service-sas
        sas_token = ['sv=2019-02-02', '{"srt": "s"}', "{'ss': 'bf'}"]
        send_raw_request(cli_ctx, 'PUT', 'https://myaccount.blob.core.windows.net/mycontainer/myblob?timeout=30',
                         uri_parameters=sas_token, body=test_body,
                         generated_client_request_id_name=None)

        get_raw_token_mock.assert_not_called()
        request = send_mock.call_args[0][1]
        self.assertEqual(request.method, 'PUT')
        self.assertEqual(request.url, 'https://myaccount.blob.core.windows.net/mycontainer/myblob?timeout=30&sv=2019-02-02&srt=s&ss=bf')
        self.assertEqual(request.body, '{"b1": "v1"}')
        # Verify no Authorization header
        self._assert_headers(request.headers, expected_header)
        self.assertEqual(send_mock.call_args[1]["verify"], not should_disable_connection_verify())

        # Test Authorization header is skipped
        send_raw_request(cli_ctx, 'GET', full_arm_rest_url, body=test_body, skip_authorization_header=True,
                         generated_client_request_id_name=None)

        get_raw_token_mock.assert_not_called()
        request = send_mock.call_args[0][1]
        self._assert_headers(request.headers, expected_header)

        # Test Authorization header is already provided
        send_raw_request(cli_ctx, 'GET', full_arm_rest_url,
                         body=test_body, headers={'Authorization=Basic ABCDE'},
                         generated_client_request_id_name=None)

        get_raw_token_mock.assert_not_called()
        request = send_mock.call_args[0][1]
        self._assert_headers(request.headers, {**expected_header, 'Authorization': 'Basic ABCDE'})

        # Test Authorization header is auto appended
        send_raw_request(cli_ctx, 'GET', full_arm_rest_url,
                         body=test_body,
                         generated_client_request_id_name=None)

        get_raw_token_mock.assert_called_with(mock.ANY, test_arm_active_directory_resource_id, subscription=subscription_id)
        request = send_mock.call_args[0][1]
        self._assert_headers(request.headers, expected_header_with_auth)

        # Test ARM Subscriptions - List
        # https://learn.microsoft.com/en-us/rest/api/resources/subscriptions/list
        # /subscriptions?api-version=2020-01-01
        send_raw_request(cli_ctx, 'GET', '/subscriptions?api-version=2020-01-01', body=test_body,
                         generated_client_request_id_name=None)

        get_raw_token_mock.assert_called_with(mock.ANY, test_arm_active_directory_resource_id)
        request = send_mock.call_args[0][1]
        self.assertEqual(request.url, test_arm_endpoint.rstrip('/') + '/subscriptions?api-version=2020-01-01')
        self._assert_headers(request.headers, expected_header_with_auth)

        # Test ARM Tenants - List
        # https://learn.microsoft.com/en-us/rest/api/resources/tenants/list
        # /tenants?api-version=2020-01-01
        send_raw_request(cli_ctx, 'GET', '/tenants?api-version=2020-01-01', body=test_body,
                         generated_client_request_id_name=None)

        get_raw_token_mock.assert_called_with(mock.ANY, test_arm_active_directory_resource_id)
        request = send_mock.call_args[0][1]
        self.assertEqual(request.url, test_arm_endpoint.rstrip('/') + '/tenants?api-version=2020-01-01')
        self._assert_headers(request.headers, expected_header_with_auth)

        # Test ARM resource ID
        # /subscriptions/00000001-0000-0000-0000-000000000000/resourcegroups/02?api-version=2019-07-01
        send_raw_request(cli_ctx, 'GET', arm_resource_id, body=test_body,
                         generated_client_request_id_name=None)

        get_raw_token_mock.assert_called_with(mock.ANY, test_arm_active_directory_resource_id, subscription=subscription_id)
        request = send_mock.call_args[0][1]
        self.assertEqual(request.url, full_arm_rest_url)
        self._assert_headers(request.headers, expected_header_with_auth)

        # Test full ARM URL
        # https://management.azure.com/subscriptions/00000001-0000-0000-0000-000000000000/resourcegroups/02?api-version=2019-07-01
        send_raw_request(cli_ctx, 'GET', full_arm_rest_url)

        get_raw_token_mock.assert_called_with(mock.ANY, test_arm_active_directory_resource_id, subscription=subscription_id)
        request = send_mock.call_args[0][1]
        self.assertEqual(request.url, full_arm_rest_url)

        # Test full ARM URL with port
        # https://management.azure.com:443/subscriptions/00000001-0000-0000-0000-000000000000/resourcegroups/02?api-version=2019-07-01
        test_arm_endpoint_with_port = 'https://management.azure.com:443/'
        full_arm_rest_url_with_port = test_arm_endpoint_with_port.rstrip('/') + arm_resource_id
        send_raw_request(cli_ctx, 'GET', full_arm_rest_url_with_port)

        get_raw_token_mock.assert_called_with(mock.ANY, test_arm_active_directory_resource_id, subscription=subscription_id)
        request = send_mock.call_args[0][1]
        self.assertEqual(request.url, 'https://management.azure.com:443/subscriptions/00000001-0000-0000-0000-000000000000/resourcegroups/02?api-version=2019-07-01')

        # Test lookalike host is NOT mistaken for the trusted ARM endpoint via prefix matching.
        # The access token must NOT be attached to an attacker-controlled origin.
        for spoofed_host in ['https://management.azure.com.attacker', 'https://management.azure.com@attacker']:
            spoofed_url = spoofed_host + arm_resource_id
            get_raw_token_mock.reset_mock()
            send_raw_request(cli_ctx, 'GET', spoofed_url, generated_client_request_id_name=None)
            get_raw_token_mock.assert_not_called()
            request = send_mock.call_args[0][1]

            self.assertNotIn('Authorization', request.headers)

        # Test non-ARM APIs

        # Test AD Graph API https://graph.windows.net/
        url = 'https://graph.windows.net/00000002-0000-0000-0000-000000000000/applications/00000003-0000-0000-0000-000000000000?api-version=1.6'
        send_raw_request(cli_ctx, 'PATCH', url, body=test_body, generated_client_request_id_name=None)
        get_raw_token_mock.assert_called_with(mock.ANY, 'https://graph.windows.net/')
        request = send_mock.call_args[0][1]
        self.assertEqual(request.method, 'PATCH')
        self.assertEqual(request.url, url)

        # Test MS Graph API https://graph.microsoft.com/beta/appRoleAssignments/01
        url = 'https://graph.microsoft.com/beta/appRoleAssignments/01'
        send_raw_request(cli_ctx, 'PATCH', url, body=test_body, generated_client_request_id_name=None)
        get_raw_token_mock.assert_called_with(mock.ANY, 'https://graph.microsoft.com/')
        request = send_mock.call_args[0][1]
        self.assertEqual(request.method, 'PATCH')
        self.assertEqual(request.url, url)

        # Test custom case-insensitive User-Agent
        with mock.patch.dict('os.environ', {'AZURE_HTTP_USER_AGENT': "env-ua"}):
            send_raw_request(cli_ctx, 'GET', full_arm_rest_url, headers={'user-agent=ARG-UA'})

            get_raw_token_mock.assert_called_with(mock.ANY, test_arm_active_directory_resource_id, subscription=subscription_id)
            request = send_mock.call_args[0][1]
            self.assertEqual(request.headers['User-Agent'], get_az_rest_user_agent() + ' env-ua ARG-UA')

    def test_is_same_origin(self):
        endpoint = 'https://management.azure.com/'

        # Same origin
        self.assertTrue(is_same_origin('https://management.azure.com/subscriptions/01?api-version=2025-09-01', endpoint))
        self.assertTrue(is_same_origin('https://management.azure.com', endpoint))
        # Case-insensitive scheme and host
        self.assertTrue(is_same_origin('HTTPS://Management.Azure.Com/path', endpoint))
        # Default port is equivalent to an omitted port
        self.assertTrue(is_same_origin('https://management.azure.com:443/path', endpoint))
        self.assertTrue(is_same_origin('https://management.azure.com/path', 'https://management.azure.com:443/'))

        # Prefix-matching attack: lookalike host must NOT match
        self.assertFalse(is_same_origin('https://management.azure.com.attacker/path', endpoint))
        self.assertFalse(is_same_origin('https://management.azure.com.attacker', endpoint))
        # Userinfo trick: real host is the attacker
        self.assertFalse(is_same_origin('https://management.azure.com@attacker/path', endpoint))
        # Different scheme
        self.assertFalse(is_same_origin('http://management.azure.com/path', endpoint))
        # Different port
        self.assertFalse(is_same_origin('https://management.azure.com:8443/path', endpoint))
        # Different host
        self.assertFalse(is_same_origin('https://graph.microsoft.com/path', endpoint))

        # Malformed / non-URL inputs
        self.assertFalse(is_same_origin('not a url', endpoint))
        self.assertFalse(is_same_origin('', endpoint))
        self.assertFalse(is_same_origin('https://management.azure.com/path', 'not a url'))

    def test_normalize_url(self):
        from azure.cli.core.util import normalize_url

        # Already normalized URLs are unchanged
        for url in ['https://management.azure.com/',
                    'https://management.azure.com/subscriptions/01/resourceGroups/rg?api-version=2021-04-01']:
            self.assertEqual(normalize_url(url), url)

        # Empty path is normalized to '/'
        self.assertEqual(normalize_url('https://management.azure.com'), 'https://management.azure.com/')
        # Scheme and host are lowercased
        self.assertEqual(normalize_url('HTTPS://Management.Azure.COM/Path'), 'https://management.azure.com/Path')
        # Empty segments are collapsed, so the path can't be read as a protocol-relative URL
        self.assertEqual(normalize_url('https://management.azure.com//attacker.example/leak'),
                         'https://management.azure.com/attacker.example/leak')
        # Dot segments are removed
        self.assertEqual(normalize_url('https://management.azure.com/a/b/../c'),
                         'https://management.azure.com/a/c')
        self.assertEqual(normalize_url('https://management.azure.com/../..//attacker.example/leak'),
                         'https://management.azure.com/attacker.example/leak')
        # Backslashes in the authority belong to the path, like in WHATWG URL parsers
        self.assertEqual(normalize_url('https://management.azure.com\\@attacker.example/leak'),
                         'https://management.azure.com/@attacker.example/leak')
        # Control characters are stripped
        self.assertEqual(normalize_url('https://management.azure.com\t\r\n/path'),
                         'https://management.azure.com/path')
        # Percent-encoded characters are preserved as-is
        self.assertEqual(normalize_url('https://management.azure.com/a%20b'),
                         'https://management.azure.com/a%20b')
        # A literal space inside the URL is preserved, only leading/trailing whitespace is trimmed
        self.assertEqual(normalize_url('  https://management.azure.com/a b  '),
                         'https://management.azure.com/a b')
        # Query and fragment are preserved
        self.assertEqual(normalize_url('https://management.azure.com/a//b?x=1//2#f//g'),
                         'https://management.azure.com/a/b?x=1//2#f//g')

    def test_is_trusted_cloud_endpoint(self):
        from azure.cli.core.util import is_trusted_cloud_endpoint
        from azure.cli.core.mock import DummyCli

        cli_ctx = DummyCli()

        self.assertTrue(is_trusted_cloud_endpoint(
            'https://management.azure.com/subscriptions/01?api-version=2025-09-01', cli_ctx))
        # Not a trusted host
        self.assertFalse(is_trusted_cloud_endpoint('https://management.azure.com.attacker/path', cli_ctx))
        # Not normalized: the path may be re-interpreted as an authority downstream
        self.assertFalse(is_trusted_cloud_endpoint('https://management.azure.com//attacker.example/leak', cli_ctx))
        self.assertFalse(is_trusted_cloud_endpoint('https://management.azure.com/../..//attacker.example', cli_ctx))
        self.assertFalse(is_trusted_cloud_endpoint(None, cli_ctx))
        # Braces and userinfo are never part of a trusted endpoint
        self.assertFalse(is_trusted_cloud_endpoint('https://{x}@management.azure.com/path', cli_ctx))
        self.assertFalse(is_trusted_cloud_endpoint('https://management.azure.com/{x}/path', cli_ctx))
        self.assertFalse(is_trusted_cloud_endpoint('https://user@management.azure.com/path', cli_ctx))
        self.assertFalse(is_trusted_cloud_endpoint('https://user:pass@management.azure.com/path', cli_ctx))

    @mock.patch("psutil.Process")
    def test_get_parent_proc_name(self, mock_process_type):
        process = mock_process_type.return_value
        parent1 = process.parent.return_value
        parent2 = parent1.parent.return_value
        parent3 = parent2.parent.return_value

        # Windows, in a virtual env, launched by pwsh.exe
        process.name.return_value = "python.exe"
        parent1.name.return_value = "python.exe"
        parent2.name.return_value = "cmd.exe"
        parent3.name.return_value = "pwsh.exe"
        self.assertEqual(_get_parent_proc_name(), "pwsh.exe")

        # Windows, in a virtual env, launched by powershell.exe
        parent3.name.return_value = "powershell.exe"
        self.assertEqual(_get_parent_proc_name(), "powershell.exe")

        # Windows, launched by cmd.exe
        parent1.name.return_value = "cmd.exe"
        parent2.name.return_value = "explorer.exe"
        self.assertEqual(_get_parent_proc_name(), "cmd.exe")

        # Linux, launched by bash
        process.name.return_value = "python"
        parent1.name.return_value = "bash"
        parent2.name.return_value = "init"
        self.assertEqual(_get_parent_proc_name(), "bash")

        # Linux, launched by pwsh, launched by bash
        process.name.return_value = "python"
        parent1.name.return_value = "pwsh"
        parent2.name.return_value = "bash"
        self.assertEqual(_get_parent_proc_name(), "pwsh")

    def test_cli_run_cmd(self):
        cmd = ["echo", "abc"]
        if platform.system().lower() == "windows":
            cmd = ["cmd.exe", "/c"] + cmd
        output = run_cmd(cmd, capture_output=True)
        self.assertEqual(output.returncode, 0, "error when run cmd in shell")
        self.assertEqual(output.stdout.decode("utf8").strip(), "abc", "unexpected output when run cmd")

        output = run_cmd(cmd, capture_output=True, encoding="utf8")
        self.assertEqual(output.returncode, 0, "error when run cmd in shell")
        self.assertEqual(output.stdout.strip(), "abc", "unexpected output when run cmd")

    def test_run_cmd_arg_error(self):
        cmd = "echo abc"
        if platform.system().lower() == "windows":
            cmd = "cmd.exe /c " + cmd
        from azure.cli.core.azclierror import ArgumentUsageError
        with self.assertRaises(ArgumentUsageError):
            run_cmd(cmd, check=True)

    def test_run_az_cmd(self):
        cmd = ["az", "version"]
        output = run_az_cmd(cmd)
        self.assertEqual(output.exit_code, 0, "unexpected exit_code when run az version")
        self.assertEqual(output.error, None, "unexpected error when run az cmd")
        self.assertIsInstance(output.result, dict, "unexpected cmd execution result")
        self.assertIn("azure-cli-core", output.result, "unexpected cmd execution result")


class TestGetLatestVersionFromAmeStorage(unittest.TestCase):

    @staticmethod
    def _response(status_code, text=''):
        return mock.Mock(status_code=status_code, text=text)

    @mock.patch('requests.get', autospec=True)
    def test_get_version_from_pyproject(self, get_mock):
        get_mock.return_value = self._response(
            200, '[project]\nname = "azure-cli-core"\nversion = "2.99.0"\nrequires-python = ">=3.10"\n')
        self.assertEqual(get_latest_version_from_ame_storage('azure-cli-core'), '2.99.0')
        get_mock.assert_called_once_with(
            'https://azcliprod.blob.core.windows.net/cli/azure-cli-core/pyproject.toml', timeout=10)

    @mock.patch('requests.get', autospec=True)
    def test_fallback_to_setup_py(self, get_mock):
        get_mock.side_effect = [self._response(404),
                                self._response(200, 'from setuptools import setup\nVERSION = "1.2.0"\n')]
        self.assertEqual(get_latest_version_from_ame_storage('azure-cli-telemetry'), '1.2.0')
        self.assertEqual(get_mock.call_args_list[1][0][0],
                         'https://azcliprod.blob.core.windows.net/cli/azure-cli-telemetry/setup.py')

    @mock.patch('requests.get', autospec=True)
    def test_fallback_when_pyproject_has_no_version(self, get_mock):
        get_mock.side_effect = [self._response(200, '[project]\nname = "azure-cli"\n'),
                                self._response(200, 'VERSION = "2.92.0"\n')]
        self.assertEqual(get_latest_version_from_ame_storage(), '2.92.0')

    @mock.patch('requests.get', autospec=True)
    def test_return_none_on_failure(self, get_mock):
        get_mock.side_effect = [Exception('connection error'), self._response(500)]
        self.assertIsNone(get_latest_version_from_ame_storage())
        self.assertEqual(get_mock.call_count, 2)


class TestBase64ToHex(unittest.TestCase):

    def setUp(self):
        self.base64 = 'PvOJgaPq5R004GyT1tB0IW3XUyM='.encode('ascii')

    def test_b64_to_hex(self):
        self.assertEqual('3EF38981A3EAE51D34E06C93D6D074216DD75323', b64_to_hex(self.base64))

    def test_b64_to_hex_type(self):
        self.assertIsInstance(b64_to_hex(self.base64), str)


class TestGetProperty(unittest.TestCase):

    def test_getprop(self):
        from azure.cli.core.util import getprop
        with self.assertRaises(AttributeError):
            getprop(self, '__class__')
        with self.assertRaises(AttributeError):
            getprop(self, '__init__')
        with self.assertRaises(AttributeError):
            getprop(self, 'assertRaises')
        with self.assertRaises(AttributeError):
            getprop(self, '_diffThreshold')
        with self.assertRaises(AttributeError):
            getprop(self, 'new_props')
        self.assertEqual(getprop(self, 'maxDiff'), self.maxDiff)
        self.assertEqual(getprop(self, 'new_props', "new_props"), "new_props")


class TestHandleException(unittest.TestCase):

    @mock.patch('azure.cli.core.azclierror.logger.error', autospec=True)
    def test_handle_exception_keyboardinterrupt(self, mock_logger_error):
        # create test KeyboardInterrupt Exception
        keyboard_interrupt_ex = KeyboardInterrupt("KeyboardInterrupt")

        # call handle_exception
        ex_result = handle_exception(keyboard_interrupt_ex)

        # test behavior
        self.assertTrue(mock_logger_error.called)
        self.assertEqual(ex_result, 1)

    @mock.patch('azure.cli.core.azclierror.logger.error', autospec=True)
    def test_handle_exception_clierror(self, mock_logger_error):
        from knack.util import CLIError

        # create test CLIError Exception
        err_msg = "Error Message"
        cli_error = CLIError(err_msg)

        # call handle_exception
        ex_result = handle_exception(cli_error)

        # test behavior
        self.assertTrue(mock_logger_error.called)
        self.assertIn(err_msg, mock_logger_error.call_args[0][0])
        self.assertEqual(ex_result, 1)

    @mock.patch('azure.cli.core.azclierror.logger.error', autospec=True)
    def test_handle_exception_httpresponseerror(self, mock_logger_error):
        from azure.core.exceptions import HttpResponseError

        # create test HttpResponseError Exception
        mock_http_response_error = HttpResponseError(response=mock.MagicMock(status_code="xxx",
                                                                             reason="There was a Http Response Error."))

        # call handle_exception
        ex_result = handle_exception(mock_http_response_error)

        # test behavior
        self.assertTrue(mock_logger_error.called)
        self.assertIn(mock_http_response_error.args[0], mock_logger_error.call_args[0][0])
        self.assertEqual(ex_result, 1)

    @mock.patch('azure.cli.core.azclierror.logger.error', autospec=True)
    def test_handle_exception_httpoperationerror_typical_response_error(self, mock_logger_error):
        # create test HttpOperationError Exception
        err_msg = "Bad Request because of some incorrect param"
        err_code = "BadRequest"
        err = {"error": {"code": err_code, "message": err_msg}}
        response_text = json.dumps(err)
        mock_http_error = self._get_mock_HttpOperationError(response_text)

        # call handle_exception
        ex_result = handle_exception(mock_http_error)

        # test behavior
        self.assertTrue(mock_logger_error.called)
        self.assertIn(err_msg, mock_logger_error.call_args[0][0])
        self.assertIn(err_code, mock_logger_error.call_args[0][0])
        self.assertEqual(ex_result, 1)

    @mock.patch('azure.cli.core.azclierror.logger.error', autospec=True)
    def test_handle_exception_httpoperationerror_error_key_has_string_value(self, mock_logger_error):
        # test error in response, but has str value.

        # create test HttpOperationError Exception
        err_msg = "BadRequest"
        err = {"error": err_msg}
        response_text = json.dumps(err)
        mock_http_error = self._get_mock_HttpOperationError(response_text)

        expected_message = "{}".format(err_msg)

        # call handle_exception
        ex_result = handle_exception(mock_http_error)

        # test behavior
        self.assertTrue(mock_logger_error.called)
        self.assertIn(expected_message, mock_logger_error.call_args[0][0])
        self.assertEqual(ex_result, 1)

    @mock.patch('azure.cli.core.azclierror.logger.error', autospec=True)
    def test_handle_exception_httpoperationerror_no_error_key(self, mock_logger_error):
        # test error not in response

        # create test HttpOperationError Exception
        err_msg = "BadRequest"
        err = dict(foo=err_msg)
        response_text = json.dumps(err)
        mock_http_error = self._get_mock_HttpOperationError(response_text)

        # call handle_exception
        ex_result = handle_exception(mock_http_error)

        # test behavior
        self.assertTrue(mock_logger_error.called)
        self.assertIs(str(mock_http_error), mock_logger_error.call_args[0][0])
        self.assertEqual(ex_result, 1)

    @mock.patch('azure.cli.core.azclierror.logger.error', autospec=True)
    def test_handle_exception_httpoperationerror_no_response_text(self, mock_logger_error):
        # test no response text

        # create test HttpOperationError Exception
        response_text = ""

        mock_http_error = self._get_mock_HttpOperationError(response_text)

        # call handle_exception
        ex_result = handle_exception(mock_http_error)

        # test behavior
        self.assertTrue(mock_logger_error.called)
        self.assertIn(str(mock_http_error), mock_logger_error.call_args[0][0])
        self.assertEqual(ex_result, 1)

    @staticmethod
    def _get_mock_HttpOperationError(response_text):
        from msrest.exceptions import HttpOperationError
        from requests import Response

        mock_response = mock.MagicMock(spec=Response)
        mock_response.text = response_text
        mock_http_error = mock.MagicMock(spec=HttpOperationError)
        mock_http_error.response = mock_response

        return mock_http_error

    def test_roughly_parse_command(self):
        """Test roughly_parse_command function that extracts command parts and converts to lowercase"""
        # Basic command parsing
        self.assertEqual(roughly_parse_command(['az', 'vm', 'create']), 'az vm create')
        self.assertEqual(roughly_parse_command(['account', 'show']), 'account show')
        self.assertEqual(roughly_parse_command(['network', 'vnet', 'list']), 'network vnet list')
        
        # Test case conversion - should convert to lowercase
        self.assertEqual(roughly_parse_command(['az', 'VM', 'CREATE']), 'az vm create')
        self.assertEqual(roughly_parse_command(['Account', 'Show']), 'account show')
        
        # Test with flags - should stop at first flag and not include flag values
        self.assertEqual(roughly_parse_command(['az', 'vm', 'create', '--name', 'secretVM']), 'az vm create')
        self.assertEqual(roughly_parse_command(['az', 'storage', 'account', 'create', '--name', 'mystorageaccount']), 'az storage account create')
        self.assertEqual(roughly_parse_command(['az', 'keyvault', 'create', '--resource-group', 'myRG', '--name', 'myVault']), 'az keyvault create')
        
        # Test with short flags
        self.assertEqual(roughly_parse_command(['az', 'vm', 'list', '-g', 'myResourceGroup']), 'az vm list')
        self.assertEqual(roughly_parse_command(['az', 'group', 'create', '-n', 'myGroup', '-l', 'eastus']), 'az group create')
        
        # Edge cases
        self.assertEqual(roughly_parse_command([]), '')
        self.assertEqual(roughly_parse_command(['az']), 'az')
        self.assertEqual(roughly_parse_command(['--help']), '')  # Starts with flag
        self.assertEqual(roughly_parse_command(['-h']), '')  # Starts with short flag


class TestUploadFile(unittest.TestCase):
    def test_zip_stores_absolute_arcname_as_relative(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(os.path.realpath(directory), 'input.txt')
            with open(path, 'wb') as output:
                output.write(b'example')
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w') as archive:
                add_file_to_zip(archive, path, os.path.abspath('/inputs/input.txt'))
                with self.assertRaises(InvalidArgumentValueError):
                    add_file_to_zip(archive, path, os.path.abspath(os.sep))
            with zipfile.ZipFile(buffer) as archive:
                self.assertEqual(archive.namelist(), ['inputs/input.txt'])
                self.assertEqual(archive.read('inputs/input.txt'), b'example')

    def test_zip_honors_explicit_compression_level(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(os.path.realpath(directory), 'input.txt')
            with open(path, 'wb') as output:
                output.write(b'test ' * 1200)
            with zipfile.ZipFile(io.BytesIO(), 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=0) as archive:
                archive.write(path, 'reference.txt')
                add_file_to_zip(archive, path, 'checked.txt')
                self.assertEqual(archive.getinfo('checked.txt').compress_size,
                                 archive.getinfo('reference.txt').compress_size)

    def test_checked_text_and_archive_preserve_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(os.path.realpath(directory), 'input.txt')
            data = 'example\r\n'.encode('utf-16')
            with open(path, 'wb') as output:
                output.write(data)
            self.assertEqual(read_file_content(path, opener=open_regular_file), 'example\n')

            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                add_file_to_zip(archive, path, os.path.join('inputs', 'input.txt'))
            with zipfile.ZipFile(buffer) as archive:
                self.assertEqual(archive.read('inputs/input.txt'), data)
                self.assertEqual(archive.getinfo('inputs/input.txt').compress_type, zipfile.ZIP_DEFLATED)

    @unittest.skipIf(sys.platform == 'win32', 'Requires POSIX path semantics')
    def test_checked_reads_reject_directory_suffixes_on_regular_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(os.path.realpath(directory), 'report.txt')
            with open(path, 'w') as output:
                output.write('example')
            for suffix in ('/', '/.'):
                with self.subTest(suffix=suffix), self.assertRaises(InvalidArgumentValueError):
                    read_file_content(path + suffix, opener=open_regular_file)

    def test_checked_reads_reject_links_but_default_reads_are_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = os.path.realpath(directory)
            target = os.path.join(directory, 'input.txt')
            with open(target, 'w') as output:
                output.write('example')
            link = os.path.join(directory, 'link')
            parent = os.path.join(directory, 'parent')
            try:
                os.symlink(target, link)
                os.symlink(directory, parent, target_is_directory=True)
            except OSError as ex:
                if getattr(ex, 'winerror', None) == 1314:
                    self.skipTest('Creating symbolic links requires Windows developer mode or privilege.')
                raise
            self.assertEqual(read_file_content(link), 'example')
            for path in (link, os.path.join(parent, 'input.txt')):
                with self.subTest(path=path), self.assertRaises(InvalidArgumentValueError):
                    read_file_content(path, opener=open_regular_file)
            with zipfile.ZipFile(io.BytesIO(), 'w') as archive:
                with self.assertRaises(InvalidArgumentValueError):
                    add_file_to_zip(archive, link, 'input.txt')
                self.assertEqual(archive.namelist(), [])

    def test_path_validation_blocks_reparse_points(self):
        reparse = mock.Mock(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with mock.patch('pathlib.Path.lstat', return_value=reparse):
            with self.assertRaisesRegex(InvalidArgumentValueError, 'reparse'):
                validate_upload_path('directory/file.txt')

    def test_unsupported_platform_does_not_fall_back_to_path_based_open(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(os.path.realpath(directory), 'input')
            with open(path, 'w') as f:
                f.write('sample')
            with mock.patch('sys.platform', 'other'), mock.patch('os.supports_dir_fd', set()):
                with self.assertRaises(InvalidArgumentValueError):
                    read_file_content(path, opener=open_regular_file)

    def test_windows_keeps_parent_pinned_during_file_open(self):
        path = os.path.abspath(os.path.join('directory', 'input.txt'))
        parent = os.path.dirname(path)
        handles = {}
        winapi = mock.Mock(GENERIC_READ=0x80000000)
        crt = mock.Mock()

        def create_file(name, access, share, _security, _creation, options, _template):
            if name == path:
                self.assertEqual(access, winapi.GENERIC_READ)
                # Windows permits a rename only if every open handle shares delete access.
                can_replace = all(mode & 0x04 for item, mode in handles.values() if item == parent)
                self.assertFalse(can_replace, 'The checked parent could be replaced before the final open')
            elif access & (winapi.GENERIC_READ | 0x01):  # FILE_LIST_DIRECTORY
                raise PermissionError('Traversal is allowed but directory listing is denied')
            self.assertTrue(options & 0x00200000, 'Open reparse points themselves, not their targets')
            handle = len(handles) + 100
            handles[handle] = (name, share)
            return handle

        def fstat(fd):
            mode = stat.S_IFREG if handles[fd][0] == path else stat.S_IFDIR
            return mock.Mock(st_mode=mode, st_file_attributes=0)

        winapi.CreateFile.side_effect = create_file
        crt.open_osfhandle.side_effect = lambda handle, flags: handle
        with mock.patch.dict(sys.modules, {'_winapi': winapi, 'msvcrt': crt}), \
                mock.patch('sys.platform', 'win32'), mock.patch('os.supports_dir_fd', set()), \
                mock.patch('os.fstat', side_effect=fstat), mock.patch('os.close', side_effect=handles.pop):
            fd = open_regular_file(path, os.O_RDONLY)
            self.assertEqual([item for item, _ in handles.values()], [path])
            os.close(fd)
            self.assertFalse(handles)

    def test_windows_rejects_reparse_handle_before_opening_child(self):
        winapi = mock.Mock()
        crt = mock.Mock()
        crt.open_osfhandle.return_value = 101
        reparse = mock.Mock(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with mock.patch.dict(sys.modules, {'_winapi': winapi, 'msvcrt': crt}), \
                mock.patch('sys.platform', 'win32'), mock.patch('os.supports_dir_fd', set()), \
                mock.patch('os.fstat', return_value=reparse), mock.patch('os.close') as close:
            with self.assertRaises(InvalidArgumentValueError):
                open_regular_file('directory/input.txt', os.O_RDONLY)
            winapi.CreateFile.assert_called_once()
            close.assert_called_once_with(101)

    @unittest.skipUnless(sys.platform == 'win32', 'Requires native Windows file sharing')
    def test_windows_parent_rename_blocked_until_file_is_open(self):
        import _winapi

        with tempfile.TemporaryDirectory() as directory:
            parent = os.path.join(os.path.realpath(directory), 'parent')
            moved = parent + '-moved'
            os.mkdir(parent)
            path = os.path.join(parent, 'input.txt')
            with open(path, 'w') as f:
                f.write('sample')
            create_file = _winapi.CreateFile

            def try_rename(name, *args):
                if name == path:
                    with self.assertRaises(PermissionError):
                        os.rename(parent, moved)
                return create_file(name, *args)

            with mock.patch.object(_winapi, 'CreateFile', side_effect=try_rename) as create:
                self.assertEqual(read_file_content(path, opener=open_regular_file), 'sample')
                self.assertEqual(create.call_args.args[0], path)
            os.rename(parent, moved)

    def test_rejects_file_replaced_during_open(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(os.path.realpath(directory), 'input')
            with open(path, 'w') as f:
                f.write('sample')
            with mock.patch('os.fstat', return_value=os.stat(directory)), self.assertRaises(InvalidArgumentValueError):
                read_file_content(path, opener=open_regular_file)


class TestSafeExecutablePath(unittest.TestCase):
    EXE = 'planted.exe' if platform.system() == 'Windows' else 'planted'

    def setUp(self):
        self._orig_cwd = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = self._tmp.name
        os.chdir(self.cwd)
        self._make_exe(self.cwd)  # decoy in the CWD

    def tearDown(self):
        os.chdir(self._orig_cwd)
        self._tmp.cleanup()

    def _make_exe(self, directory):
        path = os.path.join(directory, self.EXE)
        open(path, 'w').close()
        os.chmod(path, 0o755)
        return path

    def _resolve(self, *path_dirs):
        with mock.patch.dict(os.environ, {'PATH': os.pathsep.join(path_dirs)}):
            return get_safe_executable_path(self.EXE)

    def test_explicit_path_returned_as_is(self):
        explicit = os.path.join('some', 'dir', 'tool')
        self.assertEqual(get_safe_executable_path(explicit), explicit)

    def test_cwd_never_resolved(self):
        self.assertIsNone(self._resolve(self.cwd))
        self.assertIsNone(self._resolve('.'))
        if platform.system() == 'Windows':
            self.assertIsNone(self._resolve(self.cwd.swapcase()))

    def test_trusted_dir_used_after_cwd(self):
        with tempfile.TemporaryDirectory() as path_dir:
            target = self._make_exe(path_dir)
            self.assertEqual(os.path.normcase(self._resolve(self.cwd, path_dir)), os.path.normcase(target))

    def test_unknown_cwd_fails_closed(self):
        with tempfile.TemporaryDirectory() as path_dir:
            self._make_exe(path_dir)
            with mock.patch('os.getcwd', side_effect=OSError):
                self.assertIsNone(self._resolve(path_dir))

    def test_executable_link_target_is_checked(self):
        with tempfile.TemporaryDirectory() as path_dir, tempfile.TemporaryDirectory() as other_dir:
            target = self._make_exe(path_dir)
            realpath = os.path.realpath
            for destination in (self.cwd, other_dir):
                with self.subTest(destination=destination):
                    def link_target(path):
                        if path == target:
                            return os.path.join(destination, self.EXE)
                        return realpath(path)

                    with mock.patch('os.path.realpath', side_effect=link_target):
                        resolved = self._resolve(path_dir)
                    self.assertEqual(resolved, None if destination == self.cwd else target)

    def test_unverifiable_path_is_skipped(self):
        with tempfile.TemporaryDirectory() as unavailable, tempfile.TemporaryDirectory() as trusted:
            self._make_exe(unavailable)
            target = self._make_exe(trusted)
            samefile = os.path.samefile
            for error_type in (PermissionError, ValueError):
                for failed_check in (1, 2):
                    with self.subTest(error_type=error_type, failed_check=failed_check):
                        checks = []

                        def directory_identity(first, second):
                            if os.path.normcase(first) == os.path.normcase(unavailable):
                                checks.append(first)
                                if len(checks) == failed_check:
                                    raise error_type('Cannot verify directory identity')
                            return samefile(first, second)

                        with mock.patch('os.path.samefile', side_effect=directory_identity):
                            self.assertEqual(self._resolve(unavailable, trusted), target)

    @unittest.skipUnless(platform.system() == 'Windows', 'Windows only')
    def test_explicit_extension_does_not_depend_on_pathext(self):
        with tempfile.TemporaryDirectory() as path_dir:
            target = self._make_exe(path_dir)
            with open(target + '.BAT', 'w'):
                pass
            for extensions in (None, '', '.BAT;.CMD'):
                with self.subTest(extensions=extensions), mock.patch.dict(os.environ):
                    if extensions is None:
                        os.environ.pop('PATHEXT', None)
                    else:
                        os.environ['PATHEXT'] = extensions
                    self.assertEqual(self._resolve(path_dir), target)
            os.remove(target)
            with mock.patch.dict(os.environ, {'PATHEXT': '.BAT;.CMD'}):
                self.assertIsNone(self._resolve(path_dir))

    @unittest.skipUnless(platform.system() == 'Windows', 'Windows only')
    def test_root_relative_path_entries_are_skipped(self):
        with tempfile.TemporaryDirectory() as relative_dir, tempfile.TemporaryDirectory() as trusted:
            self._make_exe(relative_dir)
            target = self._make_exe(trusted)
            root_relative = os.path.splitdrive(relative_dir)[1]
            self.assertEqual(self._resolve(root_relative, trusted), target)

    @unittest.skipUnless(platform.system() == 'Windows', 'Windows only')
    def test_cmd_exe_resolves_to_system32(self):
        resolved = get_safe_executable_path('cmd.exe')
        self.assertTrue(resolved.lower().endswith(os.path.join('system32', 'cmd.exe')))


class TestGetPythonModuleCmd(unittest.TestCase):

    def test_module_in_cwd_is_not_imported(self):
        import subprocess
        with tempfile.TemporaryDirectory() as cwd:
            with open(os.path.join(cwd, 'timeit.py'), 'w') as f:
                f.write("print('SHADOWED')\n")
            result = subprocess.run(get_python_module_cmd('timeit') + ['-n', '1', 'pass'],
                                    cwd=cwd, capture_output=True, text=True, check=True)
        self.assertNotIn('SHADOWED', result.stdout)
        self.assertIn('loop', result.stdout)


# The pip entry scripts only exist in a source checkout, not in installed test packages.
_ENTRY_SCRIPT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), *[os.pardir] * 5, 'azure-cli'))


class TestPipEntryScriptsIgnoreCwd(unittest.TestCase):
    """The entry scripts must load the installed CLI regardless of the working directory or PYTHONPATH."""

    def _run_from_poisoned_cwd(self, cmd, env, extra_files=None):
        import subprocess
        with tempfile.TemporaryDirectory() as cwd:
            os.makedirs(os.path.join(cwd, 'azure', 'cli'))
            for name in ('azure/__init__.py', 'azure/cli/__init__.py'):
                open(os.path.join(cwd, name), 'w').close()
            with open(os.path.join(cwd, 'azure', 'cli', '__main__.py'), 'w') as f:
                f.write("print('SHADOWED')\n")
            for name, content in (extra_files or {}).items():
                with open(os.path.join(cwd, name), 'w') as f:
                    f.write(content)
            env = dict(env, AZURE_CONFIG_DIR=os.path.join(cwd, '.azure'), AZURE_CORE_COLLECT_TELEMETRY='no')
            return subprocess.run(cmd + ['version'], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)

    @unittest.skipUnless(os.path.isfile(os.path.join(_ENTRY_SCRIPT_DIR, 'az')), 'requires source checkout')
    def test_az_with_empty_pythonpath(self):
        env = dict(os.environ, PYTHONPATH='')
        result = self._run_from_poisoned_cwd([sys.executable, os.path.join(_ENTRY_SCRIPT_DIR, 'az')], env)
        self.assertNotIn('SHADOWED', result.stdout + result.stderr)
        self.assertIn('azure-cli-core', result.stdout)

    def test_python_m_child_process_ignores_cwd(self):
        # Simulates an extension spawning `python -m <module>` after azure.cli.__main__ has run.
        code = ("import runpy, subprocess, sys\n"
                "sys.argv = ['az', 'version']\n"
                "try:\n"
                "    runpy.run_module('azure.cli', run_name='__main__')\n"
                "except SystemExit:\n"
                "    pass\n"
                "subprocess.run([sys.executable, '-m', 'timeit', '-n', '1', 'pass'])\n")
        env = {k: v for k, v in os.environ.items() if k.upper() != 'PYTHONSAFEPATH'}
        result = self._run_from_poisoned_cwd([sys.executable, '-P', '-c', code], env,
                                             extra_files={'timeit.py': "print('SHADOWED')\n"})
        self.assertNotIn('SHADOWED', result.stdout + result.stderr)
        self.assertIn('loop', result.stdout)


if __name__ == '__main__':
    unittest.main()
