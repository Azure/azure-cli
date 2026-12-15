# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

AZURE_CLI_CLIENT_ID = '04b07795-8ddb-461a-bbee-02f9e1bf7b46'

ACCESS_TOKEN = 'access_token'
EXPIRES_IN = "expires_in"

# Values for 'az login --federated-credential-provider'. They're kept apart from the token request code in
# federated_credential.py, so loading the profile command module for its argument choices doesn't import Requests.
FEDERATED_CREDENTIAL_PROVIDER_GITHUB = 'github'
FEDERATED_CREDENTIAL_PROVIDERS = (FEDERATED_CREDENTIAL_PROVIDER_GITHUB,)
