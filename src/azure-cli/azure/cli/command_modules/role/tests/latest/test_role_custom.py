# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
import contextlib
import io
import unittest
from unittest import mock

from azure.cli.command_modules.role.custom import _resolve_role_id
from azure.cli.core import get_default_cli

# pylint: disable=line-too-long


class TestRoleCustomCommands(unittest.TestCase):

    def test_resolve_role_id(self, ):
        mock_client = mock.Mock()
        mock_client._config.subscription_id = '123'
        test_role_id = 'b24988ac-6180-42a0-ab88-20f738123456'

        # action(using a logical name)
        result = _resolve_role_id(test_role_id, 'foobar', mock_client)

        # assert
        self.assertEqual('/subscriptions/123/providers/Microsoft.Authorization/roleDefinitions/{}'.format(test_role_id), result)

        # action (using a full id)
        test_full_id = '/subscriptions/0b1f6471-1bf0-4dda-aec3-cb9272123456/providers/microsoft.authorization/roleDefinitions/5370bbf4-6b73-4417-969b-8f2e6e123456'
        self.assertEqual(test_full_id, _resolve_role_id(test_full_id, 'foobar', mock_client))

    @staticmethod
    def _make_cert_and_csr(same_key=True):
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.primitives.serialization import Encoding
        from cryptography.x509.oid import NameOID

        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'KeyVault Generated')])
        csr_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cert_key = csr_key if same_key else rsa.generate_private_key(public_exponent=65537, key_size=2048)
        csr = x509.CertificateSigningRequestBuilder().subject_name(name).sign(csr_key, hashes.SHA256())
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(cert_key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now)
                .not_valid_after(now + datetime.timedelta(days=365)).sign(cert_key, hashes.SHA256()))
        return cert.public_bytes(Encoding.DER), csr.public_bytes(Encoding.DER)

    @staticmethod
    def _pipeline_response(method, status_code, csr):
        import base64
        import json
        pipeline_response = mock.Mock()
        pipeline_response.http_request.method = method
        pipeline_response.http_response.status_code = status_code
        body = {'csr': base64.b64encode(csr).decode('utf-8')} if csr else {}
        pipeline_response.http_response.text.return_value = json.dumps(body)
        return pipeline_response

    @contextlib.contextmanager
    def _mock_keyvault_create(self, poller_result, create_csr, later_csr=None):
        def begin_create_certificate(_name, _policy, raw_response_hook=lambda _: None):
            # Simulate the SDK: a key vault challenge, this request's create response, then polling reads by name
            raw_response_hook(self._pipeline_response('POST', 401, None))
            raw_response_hook(self._pipeline_response('POST', 202, create_csr))
            raw_response_hook(self._pipeline_response('GET', 200, later_csr))
            poller = mock.Mock()
            poller.result.return_value = poller_result
            return poller

        with mock.patch('azure.cli.command_modules.role.custom._get_keyvault_cert_client') as get_client_mock, \
                mock.patch('azure.cli.command_modules.keyvault._validators.build_certificate_policy') as policy_mock:
            kv_client = get_client_mock.return_value
            kv_client.begin_create_certificate.side_effect = begin_create_certificate
            kv_client.get_certificate_operation.return_value.csr = later_csr
            yield kv_client, policy_mock

    def _run_create_cert_with_keyvault(self, poller_result, create_csr, later_csr=None):
        from azure.cli.command_modules.role.custom import _create_self_signed_cert_with_keyvault
        cli_ctx = mock.Mock()
        cli_ctx.cloud.suffixes.keyvault_dns = '.vault.azure.net'
        with self._mock_keyvault_create(poller_result, create_csr, later_csr) as (kv_client, policy_mock):
            result = _create_self_signed_cert_with_keyvault(cli_ctx, 1, 'myvault', 'mycert')
        return result, policy_mock, kv_client

    def test_reset_credential_keeps_passwords_when_keyvault_cert_is_rejected(self):
        from azure.cli.command_modules.role.custom import _reset_credential
        from azure.cli.core.azclierror import AzureResponseError
        _, own_csr = self._make_cert_and_csr()
        other_cer, other_csr = self._make_cert_and_csr()
        cases = {
            'mismatched CSR': (own_csr, other_csr),
            'missing CSR': (None, other_csr),
        }
        for case, (create_csr, later_csr) in cases.items():
            with self.subTest(case):
                cmd = mock.Mock()
                cmd.cli_ctx.cloud.suffixes.keyvault_dns = '.vault.azure.net'
                graph_object = {'id': 'object-id', 'appId': 'app-id', 'keyCredentials': [],
                                'passwordCredentials': [{'keyId': 'password-key-id'}]}
                add_password, remove_password, patch = mock.Mock(), mock.Mock(), mock.Mock()
                with self._mock_keyvault_create(self._kv_certificate(other_cer), create_csr, later_csr), \
                        self.assertRaisesRegex(AzureResponseError, 'does not match the certificate created'):
                    _reset_credential(cmd, graph_object, add_password, remove_password, patch,
                                      create_cert=True, cert='mycert', keyvault='myvault')
                remove_password.assert_not_called()
                add_password.assert_not_called()
                patch.assert_not_called()

    @staticmethod
    def _kv_certificate(cer):
        from azure.keyvault.certificates import KeyVaultCertificate
        cert = mock.Mock(spec=KeyVaultCertificate)
        cert.cer = cer
        return cert

    def test_create_self_signed_cert_with_keyvault_does_not_reuse_key(self):
        import base64
        cer, csr = self._make_cert_and_csr()
        result, policy_mock, kv_client = self._run_create_cert_with_keyvault(self._kv_certificate(cer), csr)

        policy = policy_mock.call_args[0][1]
        self.assertIs(policy['key_properties']['reuse_key'], False)
        kv_client.begin_create_certificate.assert_called_once_with('mycert', policy_mock.return_value,
                                                                   raw_response_hook=mock.ANY)
        kv_client.get_certificate.assert_not_called()
        self.assertEqual(base64.b64encode(cer).decode('utf-8'), result[0])

    def test_create_self_signed_cert_with_keyvault_rejects_key_mismatch(self):
        from azure.cli.core.azclierror import AzureResponseError
        cer, csr = self._make_cert_and_csr(same_key=False)
        with self.assertRaisesRegex(AzureResponseError, 'does not match the certificate created by this request'):
            self._run_create_cert_with_keyvault(self._kv_certificate(cer), csr)

    def test_create_self_signed_cert_with_keyvault_rejects_other_request_certificate(self):
        # Another create for the same name completes before the poller reads the latest version, so the latest
        # version and the pending operation both belong to that other request and match each other.
        from azure.cli.core.azclierror import AzureResponseError
        _, own_csr = self._make_cert_and_csr()
        other_cer, other_csr = self._make_cert_and_csr()
        with self.assertRaisesRegex(AzureResponseError, 'does not match the certificate created by this request'):
            self._run_create_cert_with_keyvault(self._kv_certificate(other_cer), own_csr, later_csr=other_csr)

    def test_create_self_signed_cert_with_keyvault_rejects_missing_csr(self):
        from azure.cli.core.azclierror import AzureResponseError
        cer, csr = self._make_cert_and_csr()
        with self.assertRaisesRegex(AzureResponseError, 'does not match the certificate created by this request'):
            self._run_create_cert_with_keyvault(self._kv_certificate(cer), None, later_csr=csr)

    def test_create_self_signed_cert_with_keyvault_rejects_failed_operation(self):
        from azure.keyvault.certificates import CertificateOperation
        from azure.cli.core.azclierror import AzureResponseError
        operation = mock.Mock(spec=CertificateOperation)
        operation.status = 'failed'
        operation.status_details = 'boom'
        with self.assertRaisesRegex(AzureResponseError, "Failed to create certificate 'mycert'.*failed.*boom"):
            self._run_create_cert_with_keyvault(operation, b'')

    def test_role_assignment_argument_help(self):
        flags = ('--condition', '--condition-version', '--description')
        for operation in ('create', 'update', 'delete', 'list', 'list-changelogs'):
            with self.subTest(operation=operation):
                output = io.StringIO()
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    try:
                        result = get_default_cli().invoke(['role', 'assignment', operation, '--help'], out_file=output)
                    except SystemExit as error:
                        result = error.code
                self.assertEqual(0, result, output.getvalue())
                help_text = output.getvalue()
                for flag in flags:
                    argument_lines = [line for line in help_text.splitlines()
                                      if line.strip().split(' ', 1)[0] == flag]
                    if operation == 'create':
                        self.assertEqual(1, len(argument_lines), help_text)
                        self.assertNotIn('[Preview]', argument_lines[0])
                        self.assertNotIn("Argument '{}' is in preview".format(flag), help_text)
                    else:
                        self.assertFalse(argument_lines, help_text)
                if operation == 'create':
                    self.assertIn('default to 2.0', help_text)
