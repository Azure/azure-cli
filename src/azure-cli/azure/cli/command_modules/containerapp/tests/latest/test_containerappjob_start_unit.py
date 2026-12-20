# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import unittest
from unittest import mock

from azure.cli.command_modules.containerapp import custom


class ContainerAppJobStartImageTest(unittest.TestCase):
    @mock.patch.object(custom, "ContainerAppsJobClient")
    def test_containerappjob_start_keeps_requested_image(self, mock_client):
        identity_id = ("/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg/providers"
                       "/Microsoft.ManagedIdentity/userAssignedIdentities/identity")
        for registry_identity in (None, "system", "System", identity_id):
            with self.subTest(registry_identity=registry_identity):
                mock_client.reset_mock()

                custom.start_containerappsjob(
                    mock.Mock(), "rg", "job", image="sample.azurecr.io/app:v1", registry_identity=registry_identity)

                mock_client.start_job.assert_called_once()
                envelope = mock_client.start_job.call_args.kwargs["containerapp_job_start_envelope"]
                self.assertEqual([c["image"] for c in envelope["containers"]], ["sample.azurecr.io/app:v1"])


if __name__ == "__main__":
    unittest.main()
