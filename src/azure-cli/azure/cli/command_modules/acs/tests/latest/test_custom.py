# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import base64
import json
import os
import hashlib
import io
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
import datetime
from contextlib import contextmanager
from dateutil.parser import parse

import yaml
from azure.cli.command_modules.acs import _upload
from azure.cli.command_modules.acs import custom as acs_custom
from azure.cli.command_modules.acs._consts import (
    CONST_AZURE_POLICY_ADDON_NAME,
    CONST_CONTAINER_INSIGHTS_DEFAULT_SYSLOG_PORT,
    CONST_CONTAINER_NETWORK_LOGS_DISABLED,
    CONST_CONTAINER_NETWORK_LOGS_ENABLED,
    CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME,
    CONST_KUBE_DASHBOARD_ADDON_NAME,
    CONST_MONITORING_ADDON_NAME,
    CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID,
    CONST_MONITORING_USING_AAD_MSI_AUTH,
)
from azure.cli.command_modules.acs.addonconfiguration import (
    _create_or_update_dcr_with_table_readiness_retry,
    _resolve_dcr_settings_from_existing,
    add_monitoring_role_assignment,
    create_data_collection_endpoint,
    ensure_default_log_analytics_workspace_for_monitoring,
    warn_on_legacy_monitoring_auth,
)
from azure.cli.command_modules.acs.custom import (
    _download_aks_desktop_asset,
    _extract_aks_desktop_archive,
    _get_aks_desktop_platform,
    _get_aks_desktop_release,
    _get_command_context,
    _get_latest_kubelogin_version,
    _launch_aks_desktop_installer,
    _select_aks_desktop_asset,
    _update_addons,
    aks_install_desktop,
    aks_agentpool_add,
    aks_agentpool_auto_scale_add,
    aks_agentpool_auto_scale_delete,
    aks_agentpool_auto_scale_update,
    aks_agentpool_get_rollback_versions,
    aks_agentpool_rollback,
    aks_agentpool_upgrade,
    aks_disable_addons,
    aks_enable_addons,
    aks_stop,
    aks_upgrade,
    is_monitoring_addon_enabled,
    k8s_install_kubectl,
    k8s_install_kubelogin,
    merge_kubernetes_configurations,
    _update_upgrade_settings,
)
from azure.cli.command_modules.acs.managed_cluster_decorator import (
    AKSManagedClusterModels,
)
from azure.cli.command_modules.acs.tests.latest.mocks import (
    MockCLI,
    MockClient,
    MockCmd,
    MockUrlretrieveUrlValidator,
)
from azure.cli.command_modules.acs.tests.latest.utils import (
    create_kubelogin_zip,
    get_test_data_file_path,
    symlink_or_skip,
)
from azure.cli.core.util import CLIError
from azure.cli.core.profiles import ResourceType
from azure.core.exceptions import HttpResponseError
from azure.mgmt.containerservice.models import (
    ManagedClusterAddonProfile,
)
from azure.cli.core.azclierror import (
    ClientRequestError,
    FileOperationError,
    InvalidArgumentValueError,
    RequiredArgumentMissingError,
    ResourceNotFoundError,
    ValidationError,
)


class AcsCustomCommandTest(unittest.TestCase):
    def setUp(self):
        self.cli = MockCLI()
        # Synthetic archives contain fake executable bytes: never inspect them with host ldd.
        for target, result in (
            ('azure.cli.command_modules.acs.custom.get_safe_executable_path', '/usr/bin/ldd'),
            ('azure.cli.core.util.run_cmd', subprocess.CompletedProcess([], 0, 'libc.so.6 => /lib/libc.so.6 (0x1)', '')),
        ):
            patcher = mock.patch(target, return_value=result)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.models = AKSManagedClusterModels(MockCmd(self.cli), ResourceType.MGMT_CONTAINERSERVICE)

    def test_merge_credentials_non_existent(self):
        self.assertRaises(CLIError, merge_kubernetes_configurations, 'non', 'existent', False)

    def test_merge_credentials_broken_yaml(self):
        existing = tempfile.NamedTemporaryFile(delete=False)
        existing.close()
        addition = tempfile.NamedTemporaryFile(delete=False)
        addition.close()
        with open(existing.name, 'w+') as stream:
            stream.write('{ broken')
        self.addCleanup(os.remove, existing.name)

        obj2 = {
            'clusters': [
                'cluster2'
            ],
            'contexts': [
                'context2'
            ],
            'users': [
                'user2'
            ],
            'current-context': 'cluster2',
        }

        with open(addition.name, 'w+') as stream:
            yaml.safe_dump(obj2, stream)
        self.addCleanup(os.remove, addition.name)

        self.assertRaises(CLIError, merge_kubernetes_configurations, existing.name, addition.name, False)

    def test_merge_credentials(self):
        existing = tempfile.NamedTemporaryFile(delete=False)
        existing.close()
        addition = tempfile.NamedTemporaryFile(delete=False)
        addition.close()
        obj1 = {
            'clusters': [
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://aztest-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'cluster1'
                }
            ],
            'contexts': [
                {
                    'context': {
                        'cluster': 'aztest',
                        'user': 'clusterUser_aztest_aztest'
                    },
                    'name': 'context1'
                }
            ],
            'current-context': 'context1',
            'kind': 'Config',
            'preferences': {},
            'users': [
                {
                    'name': 'user1',
                    'user': {
                        'client-certificate-data': 'clientcertificatedata1',
                        'client-key-data': 'clientkeydata1',
                        'token': 'token1'
                    }
                }
            ]
        }
        with open(existing.name, 'w+') as stream:
            yaml.safe_dump(obj1, stream)
        self.addCleanup(os.remove, existing.name)

        obj2 = {
            'clusters': [
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://aztest-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'cluster2'
                }
            ],
            'contexts': [
                {
                    'context': {
                        'cluster': 'aztest',
                        'user': 'clusterUser_aztest_aztest'
                    },
                    'name': 'context2'
                }
            ],
            'current-context': 'aztest',
            'kind': 'Config',
            'preferences': {},
            'users': [
                {
                    'name': 'user2',
                    'user': {
                        'client-certificate-data': 'clientcertificatedata1',
                        'client-key-data': 'clientkeydata1',
                        'token': 'token1'
                    }
                }
            ]
        }

        with open(addition.name, 'w+') as stream:
            yaml.safe_dump(obj2, stream)
        self.addCleanup(os.remove, addition.name)

        merge_kubernetes_configurations(existing.name, addition.name, False)

        with open(existing.name, 'r') as stream:
            merged = yaml.safe_load(stream)
        self.assertEqual(len(merged['clusters']), 2)
        self.assertEqual(merged['clusters'], [obj1['clusters'][0], obj2['clusters'][0]])
        self.assertEqual(len(merged['contexts']), 2)
        self.assertEqual(merged['contexts'], [obj1['contexts'][0], obj2['contexts'][0]])
        self.assertEqual(len(merged['users']), 2)
        self.assertEqual(merged['users'], [obj1['users'][0], obj2['users'][0]])
        self.assertEqual(merged['current-context'], obj2['current-context'])

    def test_merge_admin_credentials(self):
        existing = tempfile.NamedTemporaryFile(delete=False)
        existing.close()
        addition = tempfile.NamedTemporaryFile(delete=False)
        addition.close()
        obj1 = {
            'apiVersion': 'v1',
            'clusters': [
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://aztest-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'aztest'
                }
            ],
            'contexts': [
                {
                    'context': {
                        'cluster': 'aztest',
                        'user': 'clusterUser_aztest_aztest'
                    },
                    'name': 'aztest'
                }
            ],
            'current-context': 'aztest',
            'kind': 'Config',
            'preferences': {},
            'users': [
                {
                    'name': 'clusterUser_aztest_aztest',
                    'user': {
                        'client-certificate-data': 'clientcertificatedata1',
                        'client-key-data': 'clientkeydata1',
                        'token': 'token1'
                    }
                }
            ]
        }
        with open(existing.name, 'w+') as stream:
            yaml.safe_dump(obj1, stream)
        self.addCleanup(os.remove, existing.name)
        obj2 = {
            'apiVersion': 'v1',
            'clusters': [
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://aztest-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'aztest'
                }
            ],
            'contexts': [
                {
                    'context': {
                        'cluster': 'aztest',
                        'user': 'clusterAdmin_aztest_aztest'
                    },
                    'name': 'aztest'
                }
            ],
            'current-context': 'aztest',
            'kind': 'Config',
            'preferences': {},
            'users': [
                {
                    'name': 'clusterAdmin_aztest_aztest',
                    'user': {
                        'client-certificate-data': 'someclientcertificatedata2',
                        'client-key-data': 'someclientkeydata2',
                        'token': 'token2'
                    }
                }
            ]
        }
        with open(addition.name, 'w+') as stream:
            yaml.safe_dump(obj2, stream)
        self.addCleanup(os.remove, addition.name)

        merge_kubernetes_configurations(existing.name, addition.name, False)

        with open(existing.name, 'r') as stream:
            merged = yaml.safe_load(stream)
        self.assertEqual(len(merged['clusters']), 1)
        self.assertEqual([c['cluster'] for c in merged['clusters']],
                         [{'certificate-authority-data': 'certificateauthoritydata1',
                           'server': 'https://aztest-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'}])
        self.assertEqual(len(merged['contexts']), 2)
        self.assertEqual(merged['contexts'],
                         [{'context': {'cluster': 'aztest', 'user': 'clusterUser_aztest_aztest'},
                           'name': 'aztest'},
                          {'context': {'cluster': 'aztest', 'user': 'clusterAdmin_aztest_aztest'},
                           'name': 'aztest-admin'}])
        self.assertEqual(len(merged['users']), 2)
        self.assertEqual([u['name'] for u in merged['users']],
                         ['clusterUser_aztest_aztest', 'clusterAdmin_aztest_aztest'])
        self.assertEqual(merged['current-context'], 'aztest-admin')

    def test_merge_credentials_missing(self):
        existing = tempfile.NamedTemporaryFile(delete=False)
        existing.close()
        addition = tempfile.NamedTemporaryFile(delete=False)
        addition.close()
        obj1 = {
            'clusters': None,
            'contexts': [
                {
                    'context': {
                        'cluster': 'aztest',
                        'user': 'clusterUser_aztest_aztest'
                    },
                    'name': 'context1'
                }
            ],
            'current-context': 'context1',
            'kind': 'Config',
            'preferences': {},
            'users': [
                {
                    'name': 'user1',
                    'user': {
                        'client-certificate-data': 'clientcertificatedata1',
                        'client-key-data': 'clientkeydata1',
                        'token': 'token1'
                    }
                }
            ]
        }
        with open(existing.name, 'w+') as stream:
            yaml.safe_dump(obj1, stream)
        self.addCleanup(os.remove, existing.name)

        obj2 = {
            'clusters': [
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://aztest-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'cluster2'
                }
            ],
            'contexts': [
                {
                    'context': {
                        'cluster': 'aztest',
                        'user': 'clusterUser_aztest_aztest'
                    },
                    'name': 'context2'
                }
            ],
            'current-context': 'context2',
            'kind': 'Config',
            'preferences': {},
            'users': None
        }

        with open(addition.name, 'w+') as stream:
            yaml.safe_dump(obj2, stream)
        self.addCleanup(os.remove, addition.name)

        merge_kubernetes_configurations(existing.name, addition.name, False)

        with open(existing.name, 'r') as stream:
            merged = yaml.safe_load(stream)
        self.assertEqual(len(merged['clusters']), 1)
        self.assertEqual(merged['clusters'], [obj2['clusters'][0]])
        self.assertEqual(len(merged['contexts']), 2)
        self.assertEqual(merged['contexts'], [obj1['contexts'][0], obj2['contexts'][0]])
        self.assertEqual(len(merged['users']), 1)
        self.assertEqual(merged['users'], [obj1['users'][0]])
        self.assertEqual(merged['current-context'], obj2['current-context'])

    def test_merge_credentials_already_present(self):
        existing = tempfile.NamedTemporaryFile(delete=False)
        existing.close()
        addition = tempfile.NamedTemporaryFile(delete=False)
        addition.close()
        obj1 = {
            'clusters': [
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://cluster1-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'cluster1'
                },
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://cluster2-aztest-abc123-abcd1234.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'cluster2'
                }
            ],
            'contexts': [
                {
                    'context': {
                        'cluster': 'cluster1',
                        'user': 'cluster1User_aztest_aztest'
                    },
                    'name': 'context1'
                },
                {
                    'context': {
                        'cluster': 'cluster1',
                        'user': 'cluster1User_aztest_aztest'
                    },
                    'name': 'context2'
                }
            ],
            'users': [
                {
                    'name': 'cluster1User_aztest_aztest',
                    'user': {
                        'client-certificate-data': 'someclientcertificatedata2',
                        'client-key-data': 'someclientkeydata2',
                        'token': 'token2'
                    }
                },
                {
                    'name': 'cluster2User_aztest_aztest',
                    'user': {
                        'client-certificate-data': 'someclientcertificatedata2',
                        'client-key-data': 'someclientkeydata2',
                        'token': 'token2'
                    }
                }
            ],
            'current-context': 'context1',
        }
        with open(existing.name, 'w+') as stream:
            yaml.safe_dump(obj1, stream)

        obj2 = {
            'clusters': [
                {
                    'cluster': {
                        'certificate-authority-data': 'certificateauthoritydata1',
                        'server': 'https://other2-aztest-abc456-abcd4567.hcp.eastus.azmk8s.io:443'
                    },
                    'name': 'cluster2'
                }
            ],
            'contexts': [
                {
                    'context': {
                        'cluster': 'cluster2',
                        'user': 'cluster1_aztest_aztest'
                    },
                    'name': 'context2'
                }
            ],
            'users': [
                {
                    'name': 'cluster2User_aztest_aztest',
                    'user': {
                        'client-certificate-data': 'someclientcertificatedata2',
                        'client-key-data': 'someclientkeydata2',
                        'token': 'token3'
                    }
                }
            ],
            'current-context': 'some-context',
        }

        with open(addition.name, 'w+') as stream:
            yaml.safe_dump(obj2, stream)
        with self.assertRaises(CLIError):
            merge_kubernetes_configurations(existing.name, addition.name, False)

        merge_kubernetes_configurations(existing.name, addition.name, True)
        self.addCleanup(os.remove, addition.name)

        with open(existing.name, 'r') as stream:
            merged = yaml.safe_load(stream)
        self.addCleanup(os.remove, existing.name)

        self.assertEqual(len(merged['clusters']), 2)
        expected_clusters = [
            obj1['clusters'][0],
            obj2['clusters'][0]
        ]
        self.assertEqual(merged['clusters'], expected_clusters)
        self.assertEqual(len(merged['contexts']), 2)
        expected_contexts = [
            obj1['contexts'][0],
            obj2['contexts'][0]
        ]
        self.assertEqual(merged['contexts'], expected_contexts)
        self.assertEqual(len(merged['users']), 2)
        expected_users = [
            obj1['users'][0],
            obj2['users'][0]
        ]
        self.assertEqual(merged['users'], expected_users)
        self.assertEqual(merged['current-context'], obj2['current-context'])

    @unittest.skipIf(os.name == 'nt', 'Symlink test not applicable on Windows')
    def test_merge_credentials_rejects_symlink(self):
        # Create a real kubeconfig file and a symlink pointing to it
        target = tempfile.NamedTemporaryFile(delete=False, suffix='.kubeconfig')
        target.close()
        with open(target.name, 'w') as f:
            yaml.safe_dump({'clusters': [], 'contexts': [], 'users': [],
                            'current-context': '', 'kind': 'Config'}, f)
        self.addCleanup(os.remove, target.name)

        symlink_path = target.name + '.link'
        os.symlink(target.name, symlink_path)
        self.addCleanup(lambda: os.remove(symlink_path) if os.path.islink(symlink_path) else None)

        addition = tempfile.NamedTemporaryFile(delete=False)
        addition.close()
        obj = {
            'clusters': [{'cluster': {'server': 'https://test'}, 'name': 'c1'}],
            'contexts': [{'context': {'cluster': 'c1', 'user': 'u1'}, 'name': 'ctx1'}],
            'users': [{'name': 'u1', 'user': {'token': 'tok'}}],
            'current-context': 'ctx1',
        }
        with open(addition.name, 'w') as f:
            yaml.safe_dump(obj, f)
        self.addCleanup(os.remove, addition.name)

        # Should raise CLIError when existing_file is a symlink
        with self.assertRaises(CLIError):
            merge_kubernetes_configurations(symlink_path, addition.name, False)

        # Verify the symlink target was not modified
        with open(target.name, 'r') as f:
            content = yaml.safe_load(f)
        self.assertEqual(content['clusters'], [])

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location', return_value='eastus')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client', autospec=True)
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client', autospec=True)
    def test_update_addons(self, rg_def, get_resource_groups_client, get_resources_client):
        # http_application_routing enabled
        instance = mock.MagicMock()
        instance.addon_profiles = None

        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'http_application_routing', enable=True)
        self.assertIn(CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME, instance.addon_profiles)
        addon_profile = instance.addon_profiles[CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME]
        self.assertTrue(addon_profile.enabled)

        # http_application_routing disabled
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'http_application_routing', enable=False)
        addon_profile = instance.addon_profiles[CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME]
        self.assertFalse(addon_profile.enabled)

        # monitoring added
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'monitoring', enable=True)
        monitoring_addon_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertTrue(monitoring_addon_profile.enabled)
        routing_addon_profile = instance.addon_profiles[CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME]
        self.assertFalse(routing_addon_profile.enabled)

        # monitoring disabled, routing enabled
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'monitoring', enable=False)
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'http_application_routing', enable=True)
        monitoring_addon_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertFalse(monitoring_addon_profile.enabled)
        routing_addon_profile = instance.addon_profiles[CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME]
        self.assertTrue(routing_addon_profile.enabled)
        self.assertEqual(sorted(list(instance.addon_profiles)), [CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME, CONST_MONITORING_ADDON_NAME])

        # azurepolicy added
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'azure-policy', enable=True)
        azurepolicy_addon_profile = instance.addon_profiles[CONST_AZURE_POLICY_ADDON_NAME]
        self.assertTrue(azurepolicy_addon_profile.enabled)
        routing_addon_profile = instance.addon_profiles[CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME]
        self.assertTrue(routing_addon_profile.enabled)
        monitoring_addon_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertFalse(monitoring_addon_profile.enabled)

        # azurepolicy disabled, routing enabled
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'azure-policy', enable=False)
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'http_application_routing', enable=True)
        azurepolicy_addon_profile = instance.addon_profiles[CONST_AZURE_POLICY_ADDON_NAME]
        self.assertFalse(azurepolicy_addon_profile.enabled)
        monitoring_addon_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertFalse(monitoring_addon_profile.enabled)
        routing_addon_profile = instance.addon_profiles[CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME]
        self.assertTrue(routing_addon_profile.enabled)
        self.assertEqual(sorted(list(instance.addon_profiles)), [CONST_AZURE_POLICY_ADDON_NAME, CONST_HTTP_APPLICATION_ROUTING_ADDON_NAME, CONST_MONITORING_ADDON_NAME])

        # kube-dashboard disabled, no existing dashboard addon profile
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'kube-dashboard', enable=False)
        dashboard_addon_profile = instance.addon_profiles[CONST_KUBE_DASHBOARD_ADDON_NAME]
        self.assertFalse(dashboard_addon_profile.enabled)

        # kube-dashboard enabled, no existing dashboard addon profile
        instance.addon_profiles.pop(CONST_KUBE_DASHBOARD_ADDON_NAME, None)
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'kube-dashboard', enable=True)
        dashboard_addon_profile = instance.addon_profiles[CONST_KUBE_DASHBOARD_ADDON_NAME]
        self.assertTrue(dashboard_addon_profile.enabled)

        # kube-dashboard disabled, there's existing dashboard addon profile
        instance.addon_profiles.pop(CONST_KUBE_DASHBOARD_ADDON_NAME, None)
        # test lower cased key name
        instance.addon_profiles['kubedashboard'] = ManagedClusterAddonProfile(enabled=True)
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'kube-dashboard', enable=False)
        dashboard_addon_profile = instance.addon_profiles[CONST_KUBE_DASHBOARD_ADDON_NAME]
        self.assertFalse(dashboard_addon_profile.enabled)

        # kube-dashboard enabled, there's existing dashboard addon profile
        instance.addon_profiles.pop(CONST_KUBE_DASHBOARD_ADDON_NAME, None)
        # test lower cased key name
        instance.addon_profiles['kubedashboard'] = ManagedClusterAddonProfile(enabled=False)
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'kube-dashboard', enable=True)
        dashboard_addon_profile = instance.addon_profiles[CONST_KUBE_DASHBOARD_ADDON_NAME]
        self.assertTrue(dashboard_addon_profile.enabled)

        # monitoring enabled and then enabled again should error
        instance = mock.Mock()
        instance.addon_profiles = None
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'monitoring', enable=True)
        with self.assertRaises(CLIError):
            instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                      'clitest000001', 'clitest000001', 'monitoring', enable=True)

        # virtual-node enabled
        instance = mock.MagicMock()
        instance.addon_profiles = None
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'virtual-node', enable=True, subnet_name='foo')
        self.assertIn('aciConnectorLinux', instance.addon_profiles)
        addon_profile = instance.addon_profiles['aciConnectorLinux']
        self.assertTrue(addon_profile.enabled)

        # virtual-node disabled
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'virtual-node', enable=False)
        addon_profile = instance.addon_profiles['aciConnectorLinux']
        self.assertFalse(addon_profile.enabled)

        # ingress-appgw enabled
        instance = mock.MagicMock()
        instance.addon_profiles = None
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'ingress-appgw', enable=True, appgw_subnet_cidr='10.2.0.0/16')
        self.assertIn('ingressApplicationGateway', instance.addon_profiles)
        addon_profile = instance.addon_profiles['ingressApplicationGateway']
        self.assertTrue(addon_profile.enabled)

        # ingress-appgw disabled
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'ingress-appgw', enable=False)
        addon_profile = instance.addon_profiles['ingressApplicationGateway']
        self.assertFalse(addon_profile.enabled)

        # monitoring enable with camelCase addon key does NOT preserve enableRetinaNetworkFlags
        instance = mock.MagicMock()
        instance.addon_profiles = {
            "omsAgent": ManagedClusterAddonProfile(
                enabled=False,
                config={
                    'logAnalyticsWorkspaceResourceID': '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/ws',
                    CONST_MONITORING_USING_AAD_MSI_AUTH: 'true',
                    'enableRetinaNetworkFlags': 'True',
                },
            ),
        }
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'monitoring', enable=True)
        monitoring_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertTrue(monitoring_profile.enabled)
        self.assertIsNone(monitoring_profile.config.get('enableRetinaNetworkFlags'))

        # monitoring disable sets config to None
        instance = mock.MagicMock()
        instance.addon_profiles = {
            CONST_MONITORING_ADDON_NAME: ManagedClusterAddonProfile(
                enabled=True,
                config={
                    'logAnalyticsWorkspaceResourceID': '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/ws',
                    CONST_MONITORING_USING_AAD_MSI_AUTH: 'true',
                    'enableRetinaNetworkFlags': 'True',
                },
            ),
        }
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'monitoring', enable=False)
        monitoring_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertFalse(monitoring_profile.enabled)
        self.assertIsNone(monitoring_profile.config)

        # monitoring disable without CNL also sets config to None
        instance = mock.MagicMock()
        instance.addon_profiles = {
            CONST_MONITORING_ADDON_NAME: ManagedClusterAddonProfile(
                enabled=True,
                config={
                    'logAnalyticsWorkspaceResourceID': '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/ws',
                    CONST_MONITORING_USING_AAD_MSI_AUTH: 'true',
                },
            ),
        }
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'monitoring', enable=False)
        monitoring_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertFalse(monitoring_profile.enabled)
        self.assertIsNone(monitoring_profile.config)

        # monitoring disable with camelCase key (omsAgent) sets config to None
        instance = mock.MagicMock()
        instance.addon_profiles = {
            "omsAgent": ManagedClusterAddonProfile(
                enabled=True,
                config={
                    'logAnalyticsWorkspaceResourceID': '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/ws',
                    CONST_MONITORING_USING_AAD_MSI_AUTH: 'true',
                    'enableRetinaNetworkFlags': 'True',
                },
            ),
        }
        # The addon key normalization in _update_addons remaps camelCase to lowercase
        instance = _update_addons(MockCmd(self.cli), instance, '00000000-0000-0000-0000-000000000000',
                                  'clitest000001', 'clitest000001', 'monitoring', enable=False)
        monitoring_profile = instance.addon_profiles[CONST_MONITORING_ADDON_NAME]
        self.assertFalse(monitoring_profile.enabled)
        self.assertIsNone(monitoring_profile.config)

    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_k8s_install_kubectl_emit_warnings(self, logger_mock, mock_url_retrieve):
        mock_url_retrieve.side_effect = lambda _, install_location: open(install_location, 'a').close()
        try:
            temp_dir = tempfile.mkdtemp()  # tempfile.TemporaryDirectory() is no available on 2.7
            test_location = os.path.join(temp_dir, 'kubectl')
            k8s_install_kubectl(mock.MagicMock(), client_version='1.2.3', install_location=test_location)
            self.assertEqual(mock_url_retrieve.call_count, 1)
            # 3 warnings, 1st for arch, 2nd for download result, 3rd for updating PATH
            self.assertEqual(logger_mock.warning.call_count, 3)  # 3 warnings, one for download result
        finally:
            shutil.rmtree(temp_dir)

    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_k8s_install_kubectl_create_installation_dir(self, logger_mock, mock_url_retrieve):
        mock_url_retrieve.side_effect = lambda _, install_location: open(install_location, 'a').close()
        try:
            temp_dir = tempfile.mkdtemp()  # tempfile.TemporaryDirectory() is no available on 2.7
            test_location = os.path.join(temp_dir, 'foo', 'kubectl')
            k8s_install_kubectl(mock.MagicMock(), client_version='1.2.3', install_location=test_location)
            self.assertTrue(os.path.exists(test_location))
        finally:
            shutil.rmtree(temp_dir)

    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_k8s_install_kubelogin_emit_warnings(self, logger_mock, mock_url_retrieve):
        mock_url_retrieve.side_effect = create_kubelogin_zip
        try:
            temp_dir = os.path.realpath(tempfile.mkdtemp())  # tempfile.TemporaryDirectory() is no available on 2.7
            test_location = os.path.join(temp_dir, 'kubelogin')
            k8s_install_kubelogin(mock.MagicMock(), client_version='0.0.4', install_location=test_location, arch="amd64")
            self.assertEqual(mock_url_retrieve.call_count, 1)
            # 3 warnings, 1st for download result, 2nd for moving file, 3rd for updating PATH
            self.assertEqual(logger_mock.warning.call_count, 3)  # 3 warnings, one for download result
        finally:
            shutil.rmtree(temp_dir)

    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_k8s_install_kubelogin_create_installation_dir(self, logger_mock, mock_url_retrieve):
        mock_url_retrieve.side_effect = create_kubelogin_zip
        try:
            temp_dir = tempfile.mkdtemp()  # tempfile.TemporaryDirectory() is no available on 2.7
            test_location = os.path.join(temp_dir, 'foo', 'kubelogin')
            k8s_install_kubelogin(mock.MagicMock(), client_version='0.0.4', install_location=test_location, arch="amd64")
            self.assertTrue(os.path.exists(test_location))
        finally:
            shutil.rmtree(temp_dir)

    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_k8s_install_kubectl_with_custom_source_url(self, logger_mock, mock_url_retrieve):
        mock_url_retrieve.side_effect = lambda _, install_location: open(install_location, 'a').close()
        try:
            temp_dir = tempfile.mkdtemp()
            test_location = os.path.join(temp_dir, 'foo', 'kubectl')
            test_ver = '1.2.5'
            test_source_url = 'https://example.com/releases'
            k8s_install_kubectl(mock.MagicMock(), client_version=test_ver, install_location=test_location, source_url=test_source_url)
            mock_url_retrieve.assert_called_with(MockUrlretrieveUrlValidator(test_source_url, test_ver), mock.ANY)
        finally:
            shutil.rmtree(temp_dir)

    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    def test_k8s_install_kubelogin_with_custom_source_url(self, mock_url_retrieve):
        mock_url_retrieve.side_effect = create_kubelogin_zip
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(acs_custom, 'handle_windows_post_install'):
            location = os.path.join(directory, 'kubelogin.exe' if os.name == 'nt' else 'kubelogin')
            k8s_install_kubelogin(MockCmd(self.cli), client_version='v1.2.6-rc.1', install_location=location,
                                  source_url='https://example.com/releases', arch='amd64')
            mock_url_retrieve.assert_called_once_with('https://example.com/releases/v1.2.6-rc.1/kubelogin.zip', mock.ANY)
            self.assertTrue(os.path.isfile(location))

    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    def test_install_cli_rejects_invalid_versions_before_download(self, read, download):
        cmd = MockCmd(self.cli)
        with self.assertRaises(InvalidArgumentValueError):
            acs_custom.k8s_install_cli(cmd, kubelogin_version="1.2.3/extra")
        read.assert_not_called()
        for install, metadata in ((k8s_install_kubectl, b"v1.2.3/extra"),
                                  (k8s_install_kubelogin, b'{"tag_name":"v1.2.3/extra"}')):
            with self.subTest(install=install.__name__), self.assertRaises(ClientRequestError):
                read.return_value = metadata
                install(cmd, client_version="latest", arch="amd64")
        download.assert_not_called()

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_k8s_install_kubelogin_with_gh_token(self, logger_mock, mock_url_retrieve, mock_urlopen_read):
        """Test that gh_token parameter is properly passed to HTTP requests when installing kubelogin."""
        # Mock the GitHub API response for latest release
        mock_urlopen_read.return_value = b'{"tag_name": "v0.0.30"}'
        # Mock the zip file download
        mock_url_retrieve.side_effect = create_kubelogin_zip
        
        try:
            temp_dir = tempfile.mkdtemp()
            test_location = os.path.join(temp_dir, 'foo', 'kubelogin')
            test_gh_token = 'ghp_test_token_123'
            
            # Install kubelogin with gh_token
            k8s_install_kubelogin(
                mock.MagicMock(),
                client_version='latest',
                install_location=test_location,
                arch="amd64",
                gh_token=test_gh_token
            )
            
            # Verify gh_token was passed to _urlopen_read for GitHub API call
            mock_urlopen_read.assert_called_once()
            call_args = mock_urlopen_read.call_args
            self.assertEqual(call_args.kwargs.get('gh_token'), test_gh_token)
            
            # Verify the installation completed
            self.assertTrue(os.path.exists(test_location))
        finally:
            shutil.rmtree(temp_dir)

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    @mock.patch('azure.cli.command_modules.acs.custom._urlretrieve')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_k8s_install_kubelogin_latest_version_fallback(self, logger_mock, mock_url_retrieve, mock_urlopen_read):
        """Test that the version file is used to install kubelogin when the GitHub API is rate limited."""
        mock_urlopen_read.side_effect = [
            HTTPError('https://api.github.com/repos/Azure/kubelogin/releases/latest', 403, 'rate limited', None, None),
            b'v0.0.30',
        ]
        mock_url_retrieve.side_effect = create_kubelogin_zip

        try:
            temp_dir = tempfile.mkdtemp()
            test_location = os.path.join(temp_dir, 'foo', 'kubelogin')

            k8s_install_kubelogin(
                mock.MagicMock(), client_version='latest', install_location=test_location,
                arch="amd64", gh_token='ghp_test_token_123')

            fallback_call = mock_urlopen_read.call_args_list[1]
            self.assertEqual(
                fallback_call[0][0],
                'https://github.com/Azure/kubelogin/releases/latest/download/kubelogin-version.txt')
            self.assertIsNone(fallback_call.kwargs.get('gh_token'))
            mock_url_retrieve.assert_called_with(
                MockUrlretrieveUrlValidator('https://github.com/Azure/kubelogin/releases/download', 'v0.0.30'),
                mock.ANY)
            self.assertTrue(
                any('rate limit was exceeded' in str(call) for call in logger_mock.warning.call_args_list))
        finally:
            shutil.rmtree(temp_dir)

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_get_latest_kubelogin_version_fallback_only_on_rate_limit(self, logger_mock, mock_urlopen_read):
        """Test that the version file is only used for a rate limit, other failures are surfaced as they are."""
        api_url = 'https://api.github.com/repos/Azure/kubelogin/releases/latest'
        cases = [
            (HTTPError(api_url, 429, 'too many requests', None, None), True),
            (HTTPError(api_url, 500, 'internal server error', None, None), False),
            (URLError('[Errno -2] Name or service not known'), False),
        ]
        for error, expect_fallback in cases:
            with self.subTest(error=error):
                mock_urlopen_read.reset_mock()
                mock_urlopen_read.side_effect = [error, b'v0.0.30']

                if expect_fallback:
                    self.assertEqual(_get_latest_kubelogin_version(), 'v0.0.30')
                    self.assertEqual(mock_urlopen_read.call_count, 2)
                else:
                    with self.assertRaises(type(error)) as cm:
                        _get_latest_kubelogin_version()
                    self.assertIs(cm.exception, error)
                    mock_urlopen_read.assert_called_once()

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_get_latest_kubelogin_version_fallback_without_tag_prefix(self, logger_mock, mock_urlopen_read):
        """Test that a bare version is normalized to the release tag used to build the download url."""
        mock_urlopen_read.side_effect = [
            HTTPError('https://api.github.com/repos/Azure/kubelogin/releases/latest', 403, 'rate limited', None, None),
            b'0.0.30\n',
        ]

        self.assertEqual(_get_latest_kubelogin_version(), 'v0.0.30')

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_get_latest_kubelogin_version_all_sources_fail(self, logger_mock, mock_urlopen_read):
        """Test that both failures are reported when the GitHub API and the version file are unavailable."""
        mock_urlopen_read.side_effect = [
            HTTPError('https://api.github.com/repos/Azure/kubelogin/releases/latest', 403, 'rate limited', None, None),
            HTTPError('https://github.com/Azure/kubelogin/releases/latest/download/kubelogin-version.txt',
                      500, 'internal server error', None, None),
        ]

        with self.assertRaises(ClientRequestError) as cm:
            _get_latest_kubelogin_version()
        self.assertIn('403', str(cm.exception))
        self.assertIn('500', str(cm.exception))

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    @mock.patch('azure.cli.command_modules.acs.custom.logger')
    def test_get_latest_kubelogin_version_unexpected_fallback_content(self, logger_mock, mock_urlopen_read):
        """Test that content which is not exactly a version is rejected, not used to build the download url."""
        for content in (b'<html>not found</html>', b'v0.0.30/../../evil', b'\xff\xfe\x00binary'):
            with self.subTest(content=content):
                mock_urlopen_read.reset_mock()
                mock_urlopen_read.side_effect = [
                    HTTPError('https://api.github.com/repos/Azure/kubelogin/releases/latest',
                              403, 'rate limited', None, None),
                    content,
                ]

                with self.assertRaises(ClientRequestError):
                    _get_latest_kubelogin_version()

    def test_aks_install_desktop_platform(self):
        cases = [
            ('Windows', 'AMD64', ('win', 'x64')),
            ('Windows', 'arm64', ('win', 'arm64')),
            ('Darwin', 'x86_64', ('mac', 'x64')),
            ('Darwin', 'aarch64', ('mac', 'arm64')),
            ('Linux', 'x86_64', ('linux', 'x64')),
            ('Linux', 'armv7l', ('linux', 'armv7l')),
        ]
        for system, machine, expected in cases:
            with self.subTest(system=system, machine=machine):
                with mock.patch(
                        'azure.cli.command_modules.acs.custom.platform.system',
                        return_value=system), mock.patch(
                            'azure.cli.command_modules.acs.custom.platform.machine',
                            return_value=machine):
                    self.assertEqual(_get_aks_desktop_platform(), expected)

    @mock.patch('azure.cli.command_modules.acs.custom.platform.machine', return_value='mips64')
    @mock.patch('azure.cli.command_modules.acs.custom.platform.system', return_value='Linux')
    def test_aks_install_desktop_unsupported_architecture(self, _, __):
        with self.assertRaises(ValidationError):
            _get_aks_desktop_platform()

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    def test_aks_install_desktop_specific_version(self, mock_urlopen_read):
        mock_urlopen_read.return_value = b'{"tag_name": "v0.9.1", "assets": []}'
        release, version = _get_aks_desktop_release('0.9.1')
        self.assertEqual(version, '0.9.1')
        self.assertEqual(release['tag_name'], 'v0.9.1')
        mock_urlopen_read.assert_called_once_with(
            'https://api.github.com/repos/Azure/aks-desktop/releases/tags/v0.9.1', gh_token=None)

    @mock.patch.dict(os.environ, {'GH_TOKEN': 'ignored-by-release-helper'})
    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    def test_aks_install_desktop_metadata_authentication(self, mock_urlopen_read):
        mock_urlopen_read.return_value = b'{"tag_name": "v0.9.1", "assets": []}'
        for version, endpoint in ((None, 'latest'), ('0.9.1', 'tags/v0.9.1'), ('v0.9.1', 'tags/v0.9.1')):
            for token in (None, 'fake-gh-token'):
                with self.subTest(version=version, token=token):
                    mock_urlopen_read.reset_mock()
                    release, release_version = _get_aks_desktop_release(version, gh_token=token)
                    self.assertEqual(release['tag_name'], 'v0.9.1')
                    self.assertEqual(release_version, '0.9.1')
                    mock_urlopen_read.assert_called_once_with(
                        'https://api.github.com/repos/Azure/aks-desktop/releases/' + endpoint, gh_token=token)

    @mock.patch('http.client.HTTPSConnection.connect', side_effect=AssertionError('Network connection blocked'))
    def test_aks_install_desktop_rejects_newlines_in_token(self, mock_connect):
        secret = 'fake-sensitive-token'
        for version in (None, '0.9.1'):
            for newline in ('\r', '\n', '\r\n'):
                with self.subTest(version=version, newline=repr(newline)):
                    # Keep the real urllib header validation: it can echo malformed credentials.
                    with self.assertRaises(InvalidArgumentValueError) as cm:
                        _get_aks_desktop_release(version, gh_token=secret + newline)
                    self.assertIn('GitHub token', str(cm.exception))
                    self.assertNotIn(secret, str(cm.exception))
                    self.assertNotIn(secret, ' '.join(cm.exception.recommendations))
                    mock_connect.assert_not_called()

    @mock.patch('http.client.HTTPSConnection.connect', side_effect=AssertionError('Network connection blocked'))
    def test_aks_install_desktop_valid_token_reaches_transport(self, mock_connect):
        for token in (None, 'fake-sensitive-token'):
            with self.subTest(token=token):
                mock_connect.reset_mock()
                with self.assertRaisesRegex(AssertionError, 'Network connection blocked'):
                    _get_aks_desktop_release(gh_token=token)
                mock_connect.assert_called_once()

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    def test_aks_install_desktop_rejects_empty_version(self, mock_urlopen_read):
        mock_urlopen_read.return_value = b'{"tag_name": "v0.9.1", "assets": []}'
        for version in ('', ' ', '\t', 'v'):
            with self.subTest(version=version):
                mock_urlopen_read.reset_mock()
                with self.assertRaises(InvalidArgumentValueError):
                    _get_aks_desktop_release(version)
                mock_urlopen_read.assert_not_called()

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    def test_aks_install_desktop_metadata_rate_limit(self, mock_urlopen_read):
        url = 'https://api.github.com/repos/Azure/aks-desktop/releases/latest'
        for status, headers in ((429, None), (403, {'X-RateLimit-Remaining': '0'}),
                                (403, {'Retry-After': '60'})):
            for token in (None, 'fake-gh-token'):
                with self.subTest(status=status, headers=headers, token=token):
                    mock_urlopen_read.reset_mock()
                    error = HTTPError(url, status, 'Forbidden', headers, None)
                    self.addCleanup(error.close)
                    mock_urlopen_read.side_effect = error
                    kwargs = {'gh_token': token} if token else {}
                    with self.assertRaises(ClientRequestError) as cm:
                        _get_aks_desktop_release(**kwargs)
                    message = str(cm.exception)
                    recommendation = ' '.join(cm.exception.recommendations)
                    self.assertIn('rate limit', message.lower())
                    self.assertIn(str(status), message)
                    self.assertIn(url, message)
                    self.assertIn('wait', recommendation.lower())
                    if token:
                        self.assertIn('quota', recommendation.lower())
                        self.assertNotIn('--gh-token', recommendation)
                    else:
                        self.assertIn('GH_TOKEN', recommendation)
                        self.assertNotIn('--gh-token', recommendation)
                        self.assertIn('reset', recommendation.lower())
                    self.assertNotIn('--version', recommendation)
                    self.assertNotIn('fake-gh-token', message + recommendation)
                    mock_urlopen_read.assert_called_once()

    @mock.patch('azure.cli.command_modules.acs.custom._urlopen_read')
    def test_aks_install_desktop_metadata_errors(self, mock_urlopen_read):
        url = 'https://api.github.com/repos/Azure/aks-desktop/releases/latest'
        cases = [
            (HTTPError(url, 403, 'Forbidden', None, None), '403'),
            (HTTPError(url, 403, 'Forbidden', {'X-RateLimit-Remaining': '10'}, None), '403'),
            (HTTPError(url, 401, 'Unauthorized', None, None), '401'),
            (HTTPError(url, 404, 'Not Found', None, None), '404'),
            (URLError('network unavailable'), 'network unavailable'),
            (b'not JSON', 'Expecting value'),
        ]
        for response, context in cases:
            with self.subTest(context=context, response=response):
                mock_urlopen_read.reset_mock()
                if isinstance(response, HTTPError):
                    self.addCleanup(response.close)
                mock_urlopen_read.side_effect = response if isinstance(response, Exception) else None
                mock_urlopen_read.return_value = response
                with self.assertRaises(ClientRequestError) as cm:
                    _get_aks_desktop_release()
                message = str(cm.exception)
                recommendation = ' '.join(cm.exception.recommendations)
                self.assertIn('release metadata', message)
                self.assertIn(url, message)
                self.assertIn(context, message)
                self.assertNotIn('rate limit', message.lower())
                self.assertNotIn('--version', recommendation)
                mock_urlopen_read.assert_called_once()

    @mock.patch('azure.cli.command_modules.acs.custom._launch_aks_desktop_installer')
    @mock.patch('urllib.request.build_opener')
    @mock.patch('azure.cli.command_modules.acs.custom.urlopen')
    @mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform', return_value=('win', 'x64'))
    def test_aks_install_desktop_token_only_reaches_metadata(
            self, _, mock_urlopen, mock_build_opener, mock_launch):
        metadata = (
            b'{"tag_name": "v0.9.1", "assets": [{"name": "aks-desktop-0.9.1-win-x64.exe",'
            b'"browser_download_url": "https://github.com/Azure/aks-desktop/releases/download/v0.9.1/'
            b'aks-desktop-0.9.1-win-x64.exe", "digest": "sha256:' +
            hashlib.sha256(b'installer').hexdigest().encode() + b'"}]}')

        def launch(path, system, version):
            with open(path, 'rb') as installer:
                self.assertEqual(installer.read(), b'installer')

        mock_launch.side_effect = launch
        cases = [
            ({}, None, None),
            ({'GH_TOKEN': ''}, None, None),
            ({'GH_TOKEN': 'environment-token'}, None, 'Bearer environment-token'),
            ({'GH_TOKEN': 'environment-token'}, 'explicit-token', 'Bearer explicit-token'),
            ({'GH_TOKEN': 'environment-token'}, '', None),
            ({'GH_TOKEN': 'invalid\r\ntoken'}, 'explicit-token', 'Bearer explicit-token'),
        ]
        for environment, explicit, authorization in cases:
            with self.subTest(environment=environment, explicit=explicit), \
                    mock.patch.dict(os.environ, environment, clear=True):
                mock_urlopen.reset_mock()
                mock_build_opener.reset_mock()
                mock_launch.reset_mock()
                mock_urlopen.return_value = io.BytesIO(metadata)
                mock_build_opener.return_value.open.return_value = io.BytesIO(b'installer')
                aks_install_desktop(None, version='0.9.1', gh_token=explicit)
                mock_urlopen.assert_called_once()
                metadata_request = mock_urlopen.call_args[0][0]
                self.assertEqual(metadata_request.full_url,
                                 'https://api.github.com/repos/Azure/aks-desktop/releases/tags/v0.9.1')
                self.assertEqual(metadata_request.get_header('Authorization'), authorization)
                mock_build_opener.return_value.open.assert_called_once()
                request = mock_build_opener.return_value.open.call_args[0][0]
                self.assertEqual(request.full_url,
                                 'https://github.com/Azure/aks-desktop/releases/download/v0.9.1/'
                                 'aks-desktop-0.9.1-win-x64.exe')
                self.assertIsNone(request.get_header('Authorization'))
                self.assertNotIn('token', str(request.header_items()))
                mock_launch.assert_called_once()

    @mock.patch('http.client.HTTPSConnection.connect', side_effect=AssertionError('Network connection blocked'))
    @mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform', return_value=('win', 'x64'))
    def test_aks_install_desktop_rejects_newlines_in_environment_token(self, _, mock_connect):
        secret = 'fake-environment-secret'
        for newline in ('\r', '\n', '\r\n'):
            with self.subTest(newline=repr(newline)), \
                    mock.patch.dict(os.environ, {'GH_TOKEN': secret + newline}):
                with self.assertRaises(InvalidArgumentValueError) as cm:
                    aks_install_desktop(None)
                self.assertIn('GitHub token', str(cm.exception))
                self.assertNotIn(secret, str(cm.exception))
                self.assertNotIn(secret, ' '.join(cm.exception.recommendations))
                mock_connect.assert_not_called()

    @mock.patch.dict(os.environ, {'DISPLAY': ':0'})
    @mock.patch('azure.cli.command_modules.acs.custom.get_safe_executable_path', return_value='/usr/bin/xdg-open')
    @mock.patch('azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                return_value={'ID': 'ubuntu', 'ID_LIKE': 'debian'})
    def test_aks_install_desktop_selects_native_linux_package(self, _, __):
        release = {
            'assets': [
                {'name': 'aks-desktop-0.9.1-linux-x64.tar.gz'},
                {'name': 'aks-desktop_0.9.1-1_amd64.deb'},
            ]
        }
        asset = _select_aks_desktop_asset(
            release, '0.9.1', 'linux', 'x64')
        self.assertEqual(asset['name'], 'aks-desktop_0.9.1-1_amd64.deb')

    def test_aks_install_desktop_arm64_package_compatibility(self):
        deb = {'name': 'aks-desktop_0.9.1-1_arm64.deb'}
        archive = {'name': 'aks-desktop-0.9.1-linux-arm64.tar.gz'}
        cases = [
            ({'DISPLAY': ':0'}, {'ID': 'debian'}, '/usr/bin/xdg-open', True, [deb, archive], deb),
            ({'WAYLAND_DISPLAY': 'wayland-0'}, {'ID': 'ubuntu'}, '/usr/bin/xdg-open', True, [deb, archive], deb),
            ({'DISPLAY': ':0'}, {'ID': 'mint', 'ID_LIKE': 'ubuntu debian'}, '/usr/bin/xdg-open', True, [deb, archive], deb),
            ({}, {'ID': 'ubuntu'}, '/usr/bin/xdg-open', True, [deb, archive], archive),
            ({'DISPLAY': ':0'}, {'ID': 'fedora'}, '/usr/bin/xdg-open', True, [deb, archive], archive),
            ({'DISPLAY': ':0'}, {}, '/usr/bin/xdg-open', True, [deb, archive], archive),
            ({'DISPLAY': ':0'}, {'ID': 'ubuntu'}, None, True, [deb, archive], archive),
            ({'DISPLAY': ':0'}, {'ID': 'ubuntu'}, '/usr/bin/xdg-open', False, [deb, archive], archive),
            ({'DISPLAY': ':0'}, {'ID': 'ubuntu'}, '/usr/bin/xdg-open', True, [archive], archive),
        ]
        for environment, distro, launcher, prefer_deb, assets, expected in cases:
            with self.subTest(environment=environment, distro=distro, launcher=launcher, assets=assets,
                              prefer_deb=prefer_deb), mock.patch.dict(os.environ, environment, clear=True), \
                    mock.patch('platform.freedesktop_os_release', return_value=distro), \
                    mock.patch.object(acs_custom, 'get_safe_executable_path', return_value=launcher):
                self.assertEqual(_select_aks_desktop_asset(
                    {'assets': assets}, '0.9.1', 'linux', 'arm64', prefer_deb=prefer_deb), expected)
        with mock.patch.dict(os.environ, {'DISPLAY': ':0'}), \
                mock.patch('platform.freedesktop_os_release', return_value={'ID': 'debian'}), \
                mock.patch.object(acs_custom, 'get_safe_executable_path', return_value='/usr/bin/xdg-open'):
            with self.assertRaisesRegex(ClientRequestError, 'multiple artifacts'):
                _select_aks_desktop_asset({'assets': [deb, deb, archive]}, '0.9.1', 'linux', 'arm64')
            armv7_archive = {'name': 'aks-desktop-0.9.1-linux-armv7l.tar.gz'}
            self.assertEqual(_select_aks_desktop_asset(
                {'assets': [{'name': 'aks-desktop_0.9.1-1_armhf.deb'}, armv7_archive]},
                '0.9.1', 'linux', 'armv7l'), armv7_archive)
        with mock.patch.dict(os.environ, {'DISPLAY': ':0'}), \
                mock.patch('platform.freedesktop_os_release', side_effect=OSError('unavailable')):
            self.assertEqual(_select_aks_desktop_asset(
                {'assets': [deb, archive]}, '0.9.1', 'linux', 'arm64'), archive)

    def test_aks_install_desktop_dependency_missing_libraries(self):
        for status in (0, 1):
            for stream in ('stdout', 'stderr', 'both'):
                output = ('\tlibnspr4.so => not found\nlibnss3.so => not found\n'
                          'libasound.so.2 => not found\nlibnspr4.so => not found\n')
                result = subprocess.CompletedProcess(
                    [], status, output if stream != 'stderr' else '', output if stream != 'stdout' else '')
                with self.subTest(status=status, stream=stream), \
                        mock.patch('azure.cli.core.util.run_cmd', return_value=result), \
                        self.assertRaises(ValidationError) as error:
                    acs_custom._check_aks_desktop_dependencies('/staged/aks-desktop')
                message = str(error.exception)
                self.assertIn('libasound.so.2, libnspr4.so, libnss3.so', message)
                self.assertEqual(message.count('libnspr4.so'), 1)
                self.assertIn('Install the packages that provide these library files, then retry.', message)

    def test_aks_install_desktop_dependency_inspection_arguments(self):
        environment = {'LC_ALL': 'fr_FR.UTF-8', 'LD_LIBRARY_PATH': '/custom/lib', 'PATH': '/usr/bin'}
        with mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(acs_custom, 'get_safe_executable_path', return_value='/usr/bin/ldd') as resolve, \
                mock.patch('azure.cli.core.util.run_cmd', return_value=subprocess.CompletedProcess(
                    [], 0, 'libc.so.6 => /lib/libc.so.6 (0x1)\n', '')) as run, \
                mock.patch.object(acs_custom.logger, 'warning') as warning:
            acs_custom._check_aks_desktop_dependencies('relative app/aks-desktop')
            resolve.assert_called_once_with('ldd')
            run.assert_called_once_with(
                ['/usr/bin/ldd', os.path.abspath('relative app/aks-desktop')],
                capture_output=True, encoding='utf-8', check=False, timeout=30,
                env={**environment, 'LC_ALL': 'C'})
            warning.assert_not_called()
            self.assertEqual(dict(os.environ), environment)

    def test_aks_install_desktop_inconclusive_inspection_warns_and_launches(self):
        cases = [
            (None, None),
            ('/usr/bin/ldd', FileNotFoundError('ldd disappeared')),
            ('/usr/bin/ldd', OSError('inspection failed')),
            ('/usr/bin/ldd', subprocess.TimeoutExpired(['/usr/bin/ldd'], 30)),
            ('/usr/bin/ldd', UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'invalid byte')),
            ('/usr/bin/ldd', UnicodeError('unusable output')),
            ('/usr/bin/ldd', subprocess.CompletedProcess([], 1, '', 'not a dynamic executable')),
            ('/usr/bin/ldd', subprocess.CompletedProcess([], 1, 'libc.so.6 => /lib/libc.so.6 (0x1)', '')),
            ('/usr/bin/ldd', subprocess.CompletedProcess([], 0, '', '')),
            ('/usr/bin/ldd', subprocess.CompletedProcess([], 0, 'unexpected output', '')),
            ('/usr/bin/ldd', subprocess.CompletedProcess([], 0, 'warning: libfake.so => not found', '')),
        ]
        for resolver, result in cases:
            with self.subTest(resolver=resolver, result=result), tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                self._write_aks_desktop_archive(archive_path, [('aks-desktop', tarfile.REGTYPE, '')])
                with mock.patch('os.path.expanduser', return_value=temp_dir), \
                        mock.patch.object(acs_custom, 'get_safe_executable_path', return_value=resolver), \
                        mock.patch('azure.cli.core.util.run_cmd',
                                   **({'side_effect': result} if isinstance(result, Exception)
                                      else {'return_value': result})) as run, \
                        mock.patch('subprocess.Popen') as popen, \
                        self.assertLogs(acs_custom.logger.name, level='WARNING') as logs:
                    _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                executable = os.path.join(temp_dir, '.local', 'share', 'aks-desktop', '0.9.1', 'aks-desktop')
                with open(executable, 'rb') as installed:
                    self.assertEqual(installed.read(), b'executable')
                popen.assert_called_once_with([executable])
                self.assertTrue(any('dependencies' in line and 'launch' in line for line in logs.output))
                self.assertEqual(os.listdir(os.path.dirname(os.path.dirname(executable))), ['0.9.1'])
                if resolver is None:
                    run.assert_not_called()

    def test_aks_install_desktop_linux_package_compatibility(self):
        deb = 'aks-desktop_0.9.1-1_amd64.deb'
        archive = 'aks-desktop-0.9.1-linux-x64.tar.gz'
        release = {'assets': [{'name': deb}, {'name': archive}]}
        cases = [
            ({'ID': 'debian'}, '/usr/bin/xdg-open', {'DISPLAY': ':0'}, deb),
            ({'ID': 'linuxmint', 'ID_LIKE': 'ubuntu debian'}, '/usr/bin/xdg-open', {'DISPLAY': ':0'}, deb),
            ({'ID': 'ubuntu'}, '/usr/bin/xdg-open', {'WAYLAND_DISPLAY': 'wayland-0'}, deb),
            ({'ID': 'ubuntu'}, '/usr/bin/xdg-open', {}, archive),
            ({'ID': 'ubuntu'}, '/usr/bin/xdg-open', {'DISPLAY': '', 'WAYLAND_DISPLAY': ''}, archive),
            ({'ID': 'fedora'}, '/usr/bin/xdg-open', {'DISPLAY': ':0'}, archive),
            ({'ID': 'rhel', 'ID_LIKE': 'fedora'}, '/usr/bin/xdg-open', {'DISPLAY': ':0'}, archive),
            ({'ID': 'arch'}, '/usr/bin/xdg-open', {'DISPLAY': ':0'}, archive),
            ({}, '/usr/bin/xdg-open', {'DISPLAY': ':0'}, archive),
            ({'ID': 'ubuntu'}, None, {'DISPLAY': ':0'}, archive),
        ]
        for os_release, launcher, environment, expected in cases:
            with self.subTest(os_release=os_release, launcher=launcher, environment=environment), \
                    mock.patch.dict(os.environ, environment, clear=True), mock.patch(
                        'azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                        return_value=os_release), mock.patch(
                            'azure.cli.command_modules.acs.custom.get_safe_executable_path', return_value=launcher):
                asset = _select_aks_desktop_asset(release, '0.9.1', 'linux', 'x64')
                self.assertEqual(asset['name'], expected)

    @mock.patch.dict(os.environ, {'DISPLAY': ':0'})
    @mock.patch('azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                side_effect=OSError('os-release unavailable'))
    def test_aks_install_desktop_missing_os_release_uses_archive(self, mock_os_release):
        release = {'assets': [
            {'name': 'aks-desktop_0.9.1-1_amd64.deb'},
            {'name': 'aks-desktop-0.9.1-linux-x64.tar.gz'},
        ]}
        asset = _select_aks_desktop_asset(release, '0.9.1', 'linux', 'x64')
        self.assertEqual(asset['name'], 'aks-desktop-0.9.1-linux-x64.tar.gz')
        mock_os_release.assert_called_once_with()

    @mock.patch.dict(os.environ, {'DISPLAY': ':0'})
    @mock.patch('azure.cli.command_modules.acs.custom.get_safe_executable_path', return_value='/usr/bin/xdg-open')
    @mock.patch('azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                return_value={'ID': 'debian'})
    def test_aks_install_desktop_missing_deb_uses_archive(self, mock_os_release, mock_which):
        release = {'assets': [{'name': 'aks-desktop-0.9.1-linux-x64.tar.gz'}]}
        asset = _select_aks_desktop_asset(release, '0.9.1', 'linux', 'x64')
        self.assertEqual(asset['name'], 'aks-desktop-0.9.1-linux-x64.tar.gz')
        mock_os_release.assert_called_once_with()
        mock_which.assert_called_once_with('xdg-open')

    @mock.patch('azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                return_value={'ID': 'fedora'})
    def test_aks_install_desktop_rejects_incompatible_only_asset(self, _):
        with self.assertRaises(ResourceNotFoundError):
            _select_aks_desktop_asset(
                {'assets': [{'name': 'aks-desktop_0.9.1-1_amd64.deb'}]},
                '0.9.1', 'linux', 'x64')

    def test_aks_install_desktop_missing_asset(self):
        with self.assertRaises(ResourceNotFoundError):
            _select_aks_desktop_asset(
                {'assets': []}, '0.9.1', 'mac', 'arm64')

    @mock.patch('urllib.request.build_opener')
    def test_aks_install_desktop_verifies_download_digest(self, mock_build_opener):
        content = b'AKS Desktop'
        response = mock.MagicMock()
        response.__enter__.return_value.read.side_effect = [content, b'']
        mock_build_opener.return_value.open.return_value = response
        asset = {
            'browser_download_url':
                'https://github.com/Azure/aks-desktop/releases/download/v0.9.1/'
                'aks-desktop-0.9.1-win-x64.exe',
            'digest': 'sha256:' + hashlib.sha256(content).hexdigest(),
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = os.path.join(temp_dir, 'installer.exe')
            _download_aks_desktop_asset(asset, destination)
            with open(destination, 'rb') as downloaded:
                self.assertEqual(downloaded.read(), content)

    @mock.patch('urllib.request.build_opener')
    def test_aks_install_desktop_rejects_invalid_digest(self, mock_build_opener):
        cases = [{}, *({'digest': digest} for digest in (
            None, 123, [], {}, '', 'sha256:', 'sha256:' + 'a' * 63,
            'sha256:' + 'a' * 65, 'sha256:' + 'g' * 64, 'sha512:' + 'a' * 64))]
        for metadata in cases:
            with self.subTest(metadata=metadata), tempfile.TemporaryDirectory() as temp_dir:
                asset = {
                    'browser_download_url':
                        'https://github.com/Azure/aks-desktop/releases/download/v0.9.1/installer.exe',
                    **metadata,
                }
                destination = os.path.join(temp_dir, 'installer.exe')
                with self.assertRaisesRegex(ClientRequestError, 'valid SHA-256 digest'):
                    _download_aks_desktop_asset(asset, destination)
                mock_build_opener.assert_not_called()
                self.assertFalse(os.path.exists(destination))

    @mock.patch('azure.cli.command_modules.acs.custom._launch_aks_desktop_installer')
    @mock.patch('urllib.request.build_opener')
    @mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_release')
    @mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform', return_value=('win', 'x64'))
    def test_aks_install_desktop_digest_failure_prevents_launch(
            self, _, mock_release, mock_build_opener, mock_launch):
        for digest, error in ((None, 'valid SHA-256 digest'), ('sha256:' + '0' * 64, 'did not match')):
            with self.subTest(digest=digest):
                mock_build_opener.reset_mock()
                response = mock.MagicMock()
                response.__enter__.return_value.read.side_effect = [b'installer', b'']
                mock_build_opener.return_value.open.return_value = response
                mock_release.return_value = ({'assets': [{
                    'name': 'aks-desktop-0.9.1-win-x64.exe',
                    'browser_download_url':
                        'https://github.com/Azure/aks-desktop/releases/download/v0.9.1/'
                        'aks-desktop-0.9.1-win-x64.exe',
                    'digest': digest,
                }]}, '0.9.1')
                with self.assertRaisesRegex(ClientRequestError, error):
                    aks_install_desktop(None)
                mock_launch.assert_not_called()
                if digest is None:
                    mock_build_opener.assert_not_called()
                else:
                    mock_build_opener.return_value.open.assert_called_once()

    @contextmanager
    def _aks_desktop_archive_extractor(self, fallback):
        def legacy_extractall(archive, path='.', members=None, *, numeric_owner=False):
            raise AssertionError('The compatibility extractor must not call extractall')

        if fallback:
            with mock.patch.object(tarfile, 'data_filter', None, create=True), \
                    mock.patch.object(tarfile.TarFile, 'extractall', legacy_extractall):
                yield
        else:
            if not hasattr(tarfile, 'data_filter'):
                self.skipTest('Native tar extraction filters unavailable')
            # Exercise both filter API states; extraction always uses the strict CLI validator.
            with mock.patch.object(tarfile.TarFile, 'extractall', legacy_extractall), \
                    mock.patch.object(tarfile.TarFile, 'extraction_filter',
                                   staticmethod(lambda member, path: member), create=True):
                yield

    @staticmethod
    def _write_aks_desktop_archive(archive_path, members):
        with tarfile.open(archive_path, 'w:gz') as archive:
            for name, member_type, linkname in members:
                member = tarfile.TarInfo(name)
                member.type = member_type
                member.linkname = linkname
                member.mode = 0o755
                if member.isfile():
                    member.size = len(b'executable')
                    archive.addfile(member, io.BytesIO(b'executable'))
                else:
                    archive.addfile(member)

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_rejects_unsafe_members(self):
        cases = [
            [('dir', tarfile.DIRTYPE, ''), ('dir/foo', tarfile.SYMTYPE, '.'),
             ('dir/foo/../../../outside', tarfile.REGTYPE, '')],
            [('dir', tarfile.DIRTYPE, ''), ('dir/link', tarfile.LNKTYPE, '../outside'),
             ('dir/link', tarfile.REGTYPE, '')],
            [('../outside', tarfile.REGTYPE, '')],
            [('aks-desktop/', tarfile.SYMTYPE, '../outside')],
            [('aks-desktop\\', tarfile.SYMTYPE, '../outside')],
            [('aks-desktop/', tarfile.LNKTYPE, 'missing')],
            [('aks-desktop\\', tarfile.LNKTYPE, 'missing')],
            [('pipe', tarfile.FIFOTYPE, '')],
            [('device', tarfile.CHRTYPE, '')],
            [('device', tarfile.BLKTYPE, '')],
            [('unknown', b'Z', '')],
            [('aks-desktop', tarfile.SYMTYPE, '/etc/passwd')],
            [('aks-desktop', tarfile.LNKTYPE, '/etc/passwd')],
        ]
        for fallback in (False, True):
            for members in cases:
                with self.subTest(fallback=fallback, members=members), \
                        self._aks_desktop_archive_extractor(fallback), \
                        tempfile.TemporaryDirectory() as temp_dir:
                    archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                    destination = os.path.join(temp_dir, 'install')
                    outside = os.path.join(temp_dir, 'outside')
                    with open(outside, 'wb') as sentinel:
                        sentinel.write(b'unchanged')
                    self._write_aks_desktop_archive(archive_path, members)
                    with self.assertRaises(FileOperationError):
                        _extract_aks_desktop_archive(archive_path, destination)
                    with open(outside, 'rb') as sentinel:
                        self.assertEqual(sentinel.read(), b'unchanged')
                    for name in ('pipe', 'device', 'unknown', 'aks-desktop'):
                        self.assertFalse(os.path.lexists(os.path.join(destination, name)))

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_contains_normalized_traversal(self):
        name = 'dir/foo/../../outside'
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                destination = os.path.join(temp_dir, 'install')
                outside = os.path.join(temp_dir, 'outside')
                with open(outside, 'wb') as sentinel:
                    sentinel.write(b'unchanged')
                self._write_aks_desktop_archive(archive_path, [
                    ('dir', tarfile.DIRTYPE, ''),
                    ('dir/foo', tarfile.SYMTYPE, '.'),
                    (name, tarfile.REGTYPE, ''),
                ])
                # The CLI validator rejects this path even when tarfile would normalize it.
                with self.assertRaisesRegex(FileOperationError, 'Archive path escapes the extraction directory'):
                    _extract_aks_desktop_archive(archive_path, destination)
                self.assertFalse(os.path.lexists(os.path.join(destination, 'outside')))
                with open(outside, 'rb') as sentinel:
                    self.assertEqual(sentinel.read(), b'unchanged')

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_rejects_existing_escaping_symlinks(self):
        cases = [
            [('link/aks-desktop', tarfile.REGTYPE, '')],
            [('link', tarfile.REGTYPE, '')],
            [('link/dir', tarfile.DIRTYPE, '')],
            [('link', tarfile.SYMTYPE, 'safe')],
            [('hardlink', tarfile.LNKTYPE, 'link/aks-desktop')],
        ]
        for fallback in (False, True):
            for members in cases:
                with self.subTest(fallback=fallback, members=members), \
                        self._aks_desktop_archive_extractor(fallback), \
                        tempfile.TemporaryDirectory() as temp_dir:
                    archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                    destination = os.path.join(temp_dir, 'install')
                    outside = os.path.join(temp_dir, 'outside')
                    os.mkdir(destination)
                    os.mkdir(outside)
                    sentinel_path = os.path.join(outside, 'aks-desktop')
                    with open(sentinel_path, 'wb') as sentinel:
                        sentinel.write(b'unchanged')
                    os.symlink(outside, os.path.join(destination, 'link'))
                    self._write_aks_desktop_archive(archive_path, members)
                    with self.assertRaises(FileOperationError):
                        _extract_aks_desktop_archive(archive_path, destination)
                    with open(sentinel_path, 'rb') as sentinel:
                        self.assertEqual(sentinel.read(), b'unchanged')
                    self.assertEqual(os.listdir(outside), ['aks-desktop'])

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_preserves_safe_links(self):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                destination = os.path.join(temp_dir, 'install')
                self._write_aks_desktop_archive(archive_path, [
                    ('app/aks-desktop', tarfile.REGTYPE, ''),
                    ('app/subdir/symlink', tarfile.SYMTYPE, '../aks-desktop'),
                    ('app/hardlink', tarfile.LNKTYPE, 'app/aks-desktop'),
                    ('alias', tarfile.SYMTYPE, 'app'),
                    ('alias/resource', tarfile.REGTYPE, ''),
                ])
                _extract_aks_desktop_archive(archive_path, destination)
                for name in ('aks-desktop', 'subdir/symlink', 'hardlink', 'resource'):
                    with open(os.path.join(destination, 'app', name), 'rb') as executable:
                        self.assertEqual(executable.read(), b'executable')
                executable_path = os.path.join(destination, 'app', 'aks-desktop')
                self.assertTrue(os.stat(executable_path).st_mode & 0o100)
                self.assertEqual(os.readlink(os.path.join(destination, 'app', 'subdir', 'symlink')),
                                 '../aks-desktop')
                self.assertTrue(os.path.samefile(executable_path, os.path.join(destination, 'app', 'hardlink')))
                self.assertFalse(os.path.islink(os.path.join(destination, 'app', 'hardlink')))

    def test_aks_install_desktop_archive_supports_legacy_python(self):
        with self._aks_desktop_archive_extractor(True), tempfile.TemporaryDirectory() as temp_dir:
            archive_path = os.path.join(temp_dir, 'installer.tar.gz')
            destination = os.path.join(temp_dir, 'install')
            self._write_aks_desktop_archive(archive_path, [('aks-desktop', tarfile.REGTYPE, '')])
            _extract_aks_desktop_archive(archive_path, destination)
            with open(os.path.join(destination, 'aks-desktop'), 'rb') as executable:
                self.assertEqual(executable.read(), b'executable')

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_resolves_forward_hardlinks(self):
        with self._aks_desktop_archive_extractor(True), tempfile.TemporaryDirectory() as temp_dir:
            archive_path = os.path.join(temp_dir, 'installer.tar.gz')
            destination = os.path.join(temp_dir, 'install')
            self._write_aks_desktop_archive(archive_path, [
                ('app/first', tarfile.LNKTYPE, 'app/second'),
                ('app/second', tarfile.LNKTYPE, 'app/aks-desktop'),
                ('app/aks-desktop', tarfile.REGTYPE, ''),
            ])
            _extract_aks_desktop_archive(archive_path, destination)
            for name in ('first', 'second'):
                link = os.path.join(destination, 'app', name)
                self.assertFalse(os.path.islink(link))
                self.assertTrue(os.path.samefile(link, os.path.join(destination, 'app', 'aks-desktop')))
                with open(link, 'rb') as executable:
                    self.assertEqual(executable.read(), b'executable')

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_rejects_deferred_hardlink_collisions(self):
        for link_name, later_name in [('a', 'a'), ('alias/a', 'dir/a')]:
            with self.subTest(link_name=link_name), self._aks_desktop_archive_extractor(True), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                destination = os.path.join(temp_dir, 'install')
                with tarfile.open(archive_path, 'w:gz') as archive:
                    alias = tarfile.TarInfo('alias')
                    alias.type = tarfile.SYMTYPE
                    alias.linkname = 'dir'
                    archive.addfile(alias)
                    link = tarfile.TarInfo(link_name)
                    link.type = tarfile.LNKTYPE
                    link.linkname = 'b'
                    link.mode = 0o755
                    archive.addfile(link)
                    for name, content, mode in [(later_name, b'later-a', 0o600), ('b', b'b-content', 0o755)]:
                        member = tarfile.TarInfo(name)
                        member.size = len(content)
                        member.mode = mode
                        archive.addfile(member, io.BytesIO(content))
                with self.assertRaisesRegex(FileOperationError, 'Ambiguous.*deferred.*hardlink'):
                    _extract_aks_desktop_archive(archive_path, destination)
                for name, content, mode in [(later_name, b'later-a', 0o600), ('b', b'b-content', 0o755)]:
                    path = os.path.join(destination, name)
                    with open(path, 'rb') as extracted:
                        self.assertEqual(extracted.read(), content)
                    self.assertEqual(os.stat(path).st_mode & 0o777, mode)
                self.assertFalse(os.path.samefile(os.path.join(destination, later_name),
                                                  os.path.join(destination, 'b')))

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_rejects_deferred_hardlink_parent_rebinding(self):
        with self._aks_desktop_archive_extractor(True), tempfile.TemporaryDirectory() as temp_dir:
            archive_path = os.path.join(temp_dir, 'installer.tar.gz')
            destination = os.path.join(temp_dir, 'install')
            self._write_aks_desktop_archive(archive_path, [
                ('alias', tarfile.SYMTYPE, 'first'),
                ('alias/a', tarfile.LNKTYPE, 'b'),
                ('alias', tarfile.SYMTYPE, 'second'),
                ('b', tarfile.REGTYPE, ''),
            ])
            with self.assertRaisesRegex(FileOperationError, 'Ambiguous.*deferred.*hardlink'):
                _extract_aks_desktop_archive(archive_path, destination)
            self.assertEqual(os.readlink(os.path.join(destination, 'alias')), 'second')
            self.assertFalse(os.path.lexists(os.path.join(destination, 'first')))
            self.assertFalse(os.path.lexists(os.path.join(destination, 'second')))
            with open(os.path.join(destination, 'b'), 'rb') as extracted:
                self.assertEqual(extracted.read(), b'executable')

    def test_aks_install_desktop_archive_rejects_unresolved_hardlinks(self):
        cases = [
            [('first', tarfile.LNKTYPE, 'second'), ('second', tarfile.LNKTYPE, 'first')],
            [('first', tarfile.LNKTYPE, 'missing')],
            [('dir', tarfile.DIRTYPE, ''), ('first', tarfile.LNKTYPE, 'dir')],
        ]
        for members in cases:
            with self.subTest(members=members), self._aks_desktop_archive_extractor(True), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                destination = os.path.join(temp_dir, 'install')
                self._write_aks_desktop_archive(archive_path, members)
                with self.assertRaisesRegex(FileOperationError, 'hardlink'):
                    _extract_aks_desktop_archive(archive_path, destination)
                self.assertFalse(os.path.lexists(os.path.join(destination, 'first')))

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_rejects_root_replacement(self):
        for member_type in (tarfile.SYMTYPE, tarfile.LNKTYPE):
            for name in ('.', 'app/..', 'alias'):
                with self.subTest(member_type=member_type, name=name), \
                        self._aks_desktop_archive_extractor(True), \
                        tempfile.TemporaryDirectory() as temp_dir:
                    archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                    destination = os.path.join(temp_dir, 'install')
                    os.mkdir(destination)
                    os.symlink('.', os.path.join(destination, 'alias'))
                    self._write_aks_desktop_archive(archive_path, [
                        ('aks-desktop', tarfile.REGTYPE, ''),
                        (name, member_type, 'aks-desktop'),
                    ])
                    with self.assertRaises(FileOperationError):
                        _extract_aks_desktop_archive(archive_path, destination)
                    self.assertTrue(os.path.isdir(destination))
                    self.assertFalse(os.path.islink(destination))

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_normalizes_safe_symlink_targets(self):
        with self._aks_desktop_archive_extractor(True), tempfile.TemporaryDirectory() as temp_dir:
            archive_path = os.path.join(temp_dir, 'installer.tar.gz')
            destination = os.path.join(temp_dir, 'install')
            self._write_aks_desktop_archive(archive_path, [
                ('app/aks-desktop', tarfile.REGTYPE, ''),
                ('app/link', tarfile.SYMTYPE, 'unused/../aks-desktop'),
            ])
            _extract_aks_desktop_archive(archive_path, destination)
            link = os.path.join(destination, 'app', 'link')
            self.assertEqual(os.readlink(link), 'aks-desktop')
            with open(link, 'rb') as executable:
                self.assertEqual(executable.read(), b'executable')

    def test_aks_install_desktop_archive_does_not_create_outside_parents(self):
        with self._aks_desktop_archive_extractor(True), tempfile.TemporaryDirectory() as temp_dir:
            archive_path = os.path.join(temp_dir, 'installer.tar.gz')
            destination = os.path.join(temp_dir, 'install')
            self._write_aks_desktop_archive(archive_path, [
                ('../outside/../install/app/aks-desktop', tarfile.REGTYPE, ''),
            ])
            _extract_aks_desktop_archive(archive_path, destination)
            self.assertFalse(os.path.lexists(os.path.join(temp_dir, 'outside')))
            with open(os.path.join(destination, 'app', 'aks-desktop'), 'rb') as executable:
                self.assertEqual(executable.read(), b'executable')

    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen')
    def test_aks_install_desktop_archive_failure_does_not_launch(self, mock_popen):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                self._write_aks_desktop_archive(archive_path, [
                    ('aks-desktop', tarfile.REGTYPE, ''),
                    ('../outside', tarfile.REGTYPE, ''),
                ])
                with mock.patch('os.path.expanduser', return_value=temp_dir):
                    with self.assertRaises(FileOperationError):
                        _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                mock_popen.assert_not_called()
                self.assertEqual(os.listdir(os.path.join(temp_dir, '.local', 'share', 'aks-desktop')), [])

    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen')
    def test_aks_install_desktop_archive_reinstall_preserves_old_on_failure(self, mock_popen):
        for fallback in (False, True):
            for failure in ('missing-executable', 'extract', 'chmod', 'backup', 'publish'):
                with self.subTest(fallback=fallback, failure=failure), \
                        self._aks_desktop_archive_extractor(fallback), \
                        tempfile.TemporaryDirectory() as temp_dir:
                    mock_popen.reset_mock()
                    archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                    install_root = os.path.join(temp_dir, '.local', 'share', 'aks-desktop')
                    install_dir = os.path.join(install_root, '0.9.1')
                    os.makedirs(install_dir)
                    for name in ('aks-desktop', 'stale'):
                        with open(os.path.join(install_dir, name), 'wb') as output:
                            output.write(b'old installation')
                    members = [('app/resource', tarfile.REGTYPE, '')]
                    if failure != 'missing-executable':
                        members.append(('app/aks-desktop', tarfile.REGTYPE, ''))
                    if failure == 'extract':
                        members.append(('../outside', tarfile.REGTYPE, ''))
                    self._write_aks_desktop_archive(archive_path, members)
                    real_replace, real_chmod = os.replace, os.chmod
                    publication_attempts = []

                    def replace(source, destination):
                        if failure == 'backup' and source == install_dir:
                            raise OSError('backup failed')
                        if failure == 'publish' and destination == install_dir:
                            publication_attempts.append(source)
                            if len(publication_attempts) == 1:
                                raise OSError('publication failed')
                        return real_replace(source, destination)

                    def chmod(path, mode, *args, **kwargs):
                        if failure == 'chmod' and os.path.basename(path) == 'aks-desktop':
                            raise OSError('chmod failed')
                        return real_chmod(path, mode, *args, **kwargs)

                    with (
                        mock.patch('os.path.expanduser', return_value=temp_dir),
                        mock.patch('azure.cli.command_modules.acs.custom.os.replace', side_effect=replace),
                        mock.patch('azure.cli.command_modules.acs.custom.os.chmod', side_effect=chmod),
                    ):
                        with self.assertRaises(FileOperationError):
                            _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                    mock_popen.assert_not_called()
                    for name in ('aks-desktop', 'stale'):
                        with open(os.path.join(install_dir, name), 'rb') as installed:
                            self.assertEqual(installed.read(), b'old installation')
                    self.assertEqual(sorted(os.listdir(install_dir)), ['aks-desktop', 'stale'])
                    self.assertEqual(os.listdir(install_root), ['0.9.1'])
                    if failure == 'publish':
                        self.assertEqual(len(publication_attempts), 2)

    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen')
    def test_aks_install_desktop_archive_reinstall_replaces_contents(self, mock_popen):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                install_root = os.path.join(temp_dir, '.local', 'share', 'aks-desktop')
                install_dir = os.path.join(install_root, '0.9.1')
                os.makedirs(install_dir)
                with open(os.path.join(install_dir, 'stale'), 'wb') as output:
                    output.write(b'old installation')
                with tarfile.open(archive_path, 'w:gz') as archive:
                    member = tarfile.TarInfo('app/aks-desktop')
                    member.mode = 0o600
                    member.size = len(b'new executable')
                    archive.addfile(member, io.BytesIO(b'new executable'))
                real_replace = os.replace
                staged_dirs = []

                def replace(source, destination):
                    if destination == install_dir:
                        staged_dirs.append(source)
                        self.assertEqual(os.path.dirname(source), install_root)
                        self.assertNotEqual(source, install_dir)
                        executable = os.path.join(source, 'app', 'aks-desktop')
                        self.assertTrue(os.stat(executable).st_mode & 0o100)
                    return real_replace(source, destination)

                with mock.patch('os.path.expanduser', return_value=temp_dir), \
                        mock.patch('azure.cli.command_modules.acs.custom.os.replace', side_effect=replace):
                    _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                    _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                self.assertEqual(len(staged_dirs), 2)
                self.assertNotEqual(staged_dirs[0], staged_dirs[1])
                self.assertEqual(os.listdir(install_root), ['0.9.1'])
                self.assertEqual(os.listdir(install_dir), ['app'])
                executable = os.path.join(install_dir, 'app', 'aks-desktop')
                with open(executable, 'rb') as installed:
                    self.assertEqual(installed.read(), b'new executable')
                self.assertEqual(mock_popen.call_args_list, [mock.call([executable]), mock.call([executable])])
                mock_popen.reset_mock()

    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen')
    def test_aks_install_desktop_archive_backup_cleanup_failure_still_launches(self, mock_popen):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                mock_popen.reset_mock()
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                install_root = os.path.join(temp_dir, '.local', 'share', 'aks-desktop')
                install_dir = os.path.join(install_root, '0.9.1')
                os.makedirs(os.path.join(install_dir, 'resources'))
                with open(os.path.join(install_dir, 'resources', 'old'), 'wb') as output:
                    output.write(b'old resources')
                self._write_aks_desktop_archive(archive_path, [('aks-desktop', tarfile.REGTYPE, '')])
                real_rmtree = shutil.rmtree
                backups = []

                def remove_tree(path, *args, **kwargs):
                    if os.path.basename(path).startswith('.0.9.1-backup-'):
                        backups.append(path)
                        raise PermissionError('backup cleanup denied')
                    return real_rmtree(path, *args, **kwargs)

                with mock.patch('os.path.expanduser', return_value=temp_dir), \
                        mock.patch('azure.cli.command_modules.acs.custom.shutil.rmtree', side_effect=remove_tree), \
                        mock.patch('azure.cli.command_modules.acs.custom.logger.warning') as warning:
                    _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                executable = os.path.join(install_dir, 'aks-desktop')
                mock_popen.assert_called_once_with([executable])
                with open(executable, 'rb') as installed:
                    self.assertEqual(installed.read(), b'executable')
                self.assertEqual(len(backups), 1)
                self.assertTrue(os.path.isdir(backups[0]))
                self.assertEqual(sorted(os.listdir(install_root)), [os.path.basename(backups[0]), '0.9.1'])
                self.assertIn(backups[0], str(warning.call_args_list))
                self.assertIn('backup cleanup denied', str(warning.call_args_list))

    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen')
    def test_aks_install_desktop_archive_interrupted_publication_preserves_old(self, mock_popen):
        for interruption in ('after-backup', 'publish'):
            with self.subTest(interruption=interruption), tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                install_root = os.path.join(temp_dir, '.local', 'share', 'aks-desktop')
                install_dir = os.path.join(install_root, '0.9.1')
                os.makedirs(install_dir)
                with open(os.path.join(install_dir, 'aks-desktop'), 'wb') as output:
                    output.write(b'old executable')
                self._write_aks_desktop_archive(archive_path, [('aks-desktop', tarfile.REGTYPE, '')])
                real_replace = os.replace
                interrupted = []

                def replace(source, destination):
                    if interruption == 'after-backup' and source == install_dir:
                        real_replace(source, destination)
                        interrupted.append(source)
                        raise KeyboardInterrupt()
                    if interruption == 'publish' and destination == install_dir and not interrupted:
                        interrupted.append(source)
                        raise KeyboardInterrupt()
                    return real_replace(source, destination)

                with mock.patch('os.path.expanduser', return_value=temp_dir), \
                        mock.patch('azure.cli.command_modules.acs.custom.os.replace', side_effect=replace):
                    with self.assertRaises(KeyboardInterrupt):
                        _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                mock_popen.assert_not_called()
                with open(os.path.join(install_dir, 'aks-desktop'), 'rb') as installed:
                    self.assertEqual(installed.read(), b'old executable')
                self.assertEqual(os.listdir(install_root), ['0.9.1'])

    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen')
    def test_aks_install_desktop_archive_failed_rollback_retains_backup(self, mock_popen):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                install_root = os.path.join(temp_dir, '.local', 'share', 'aks-desktop')
                install_dir = os.path.join(install_root, '0.9.1')
                os.makedirs(install_dir)
                with open(os.path.join(install_dir, 'aks-desktop'), 'wb') as output:
                    output.write(b'old executable')
                self._write_aks_desktop_archive(archive_path, [('aks-desktop', tarfile.REGTYPE, '')])
                real_replace = os.replace
                backups = []

                def replace(source, destination):
                    if source == install_dir:
                        backups.append(destination)
                    if destination == install_dir:
                        raise OSError('publication or rollback failed')
                    return real_replace(source, destination)

                with mock.patch('os.path.expanduser', return_value=temp_dir), \
                        mock.patch('azure.cli.command_modules.acs.custom.os.replace', side_effect=replace):
                    with self.assertRaises(FileOperationError) as cm:
                        _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                mock_popen.assert_not_called()
                self.assertEqual(len(backups), 1)
                self.assertIn(backups[0], str(cm.exception))
                self.assertIn('rollback', str(cm.exception).lower())
                with open(os.path.join(backups[0], 'aks-desktop'), 'rb') as installed:
                    self.assertEqual(installed.read(), b'old executable')
                self.assertFalse(os.path.lexists(install_dir))
                self.assertEqual(len(os.listdir(install_root)), 1)

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen')
    def test_aks_install_desktop_archive_rejects_existing_file_or_symlink(self, mock_popen):
        for fallback in (False, True):
            for existing_type in ('file', 'symlink'):
                with self.subTest(fallback=fallback, existing_type=existing_type), \
                        self._aks_desktop_archive_extractor(fallback), \
                        tempfile.TemporaryDirectory() as temp_dir:
                    mock_popen.reset_mock()
                    archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                    install_root = os.path.join(temp_dir, '.local', 'share', 'aks-desktop')
                    install_dir = os.path.join(install_root, '0.9.1')
                    outside = os.path.join(temp_dir, 'outside')
                    os.makedirs(install_root)
                    os.mkdir(outside)
                    sentinel = os.path.join(outside, 'aks-desktop') if existing_type == 'symlink' else install_dir
                    with open(sentinel, 'wb') as output:
                        output.write(b'user data')
                    if existing_type == 'symlink':
                        os.symlink(outside, install_dir)
                    self._write_aks_desktop_archive(archive_path, [('aks-desktop', tarfile.REGTYPE, '')])
                    with mock.patch('os.path.expanduser', return_value=temp_dir):
                        with self.assertRaises(FileOperationError):
                            _launch_aks_desktop_installer(archive_path, 'linux', '0.9.1')
                    mock_popen.assert_not_called()
                    with open(sentinel, 'rb') as installed:
                        self.assertEqual(installed.read(), b'user data')
                    self.assertEqual(os.path.islink(install_dir), existing_type == 'symlink')
                    self.assertEqual(os.listdir(install_root), ['0.9.1'])

    @unittest.skipIf(os.name == 'nt', 'Requires POSIX permissions')
    def test_aks_install_desktop_archive_sanitizes_permissions(self):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                destination = os.path.join(temp_dir, 'install')
                with tarfile.open(archive_path, 'w:gz') as archive:
                    directory = tarfile.TarInfo('app')
                    directory.type = tarfile.DIRTYPE
                    directory.mode = 0
                    archive.addfile(directory)
                    for name, mode in [('executable', 0o7777), ('data', 0o7033)]:
                        member = tarfile.TarInfo('app/' + name)
                        member.mode = mode
                        member.uid = member.gid = 12345
                        member.uname = member.gname = 'untrusted'
                        archive.addfile(member)
                _extract_aks_desktop_archive(archive_path, destination)
                self.assertEqual(os.stat(os.path.join(destination, 'app')).st_mode & 0o700, 0o700)
                for name, mode in [('executable', 0o755), ('data', 0o600)]:
                    info = os.stat(os.path.join(destination, 'app', name))
                    self.assertEqual(info.st_mode & 0o7777, mode)
                    self.assertEqual(info.st_uid, os.getuid())
                    self.assertEqual(info.st_gid, os.getgid())

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_replaces_link_leaf_without_following(self):
        for fallback in (False, True):
            with self.subTest(fallback=fallback), self._aks_desktop_archive_extractor(fallback), \
                    tempfile.TemporaryDirectory() as temp_dir:
                archive_path = os.path.join(temp_dir, 'installer.tar.gz')
                destination = os.path.join(temp_dir, 'install')
                self._write_aks_desktop_archive(archive_path, [
                    ('old', tarfile.REGTYPE, ''),
                    ('new', tarfile.REGTYPE, ''),
                    ('alias', tarfile.SYMTYPE, 'old'),
                    ('alias', tarfile.SYMTYPE, 'new'),
                ])
                _extract_aks_desktop_archive(archive_path, destination)
                self.assertEqual(os.readlink(os.path.join(destination, 'alias')), 'new')
                self.assertFalse(os.path.islink(os.path.join(destination, 'old')))

    @unittest.skipIf(os.name == 'nt', 'Requires Linux archive link semantics')
    def test_aks_install_desktop_archive_compat_replaces_hardlink_leaf_without_following(self):
        # Native tarfile behavior for hardlinks replacing symlinks varies across Python versions.
        with self._aks_desktop_archive_extractor(True), tempfile.TemporaryDirectory() as temp_dir:
            archive_path = os.path.join(temp_dir, 'installer.tar.gz')
            destination = os.path.join(temp_dir, 'install')
            self._write_aks_desktop_archive(archive_path, [
                ('old', tarfile.REGTYPE, ''),
                ('new', tarfile.REGTYPE, ''),
                ('hardlink', tarfile.SYMTYPE, 'old'),
                ('hardlink', tarfile.LNKTYPE, 'new'),
            ])
            _extract_aks_desktop_archive(archive_path, destination)
            self.assertFalse(os.path.islink(os.path.join(destination, 'old')))
            self.assertFalse(os.path.islink(os.path.join(destination, 'hardlink')))
            self.assertTrue(os.path.samefile(os.path.join(destination, 'hardlink'),
                                             os.path.join(destination, 'new')))

    @mock.patch('azure.cli.command_modules.acs.custom.subprocess.run')
    def test_aks_install_desktop_launches_without_shell(self, mock_run):
        cases = [
            ('win', 'aks-desktop-0.9.1-win-x64.exe', []),
            ('mac', 'aks-desktop-0.9.1-mac-arm64.dmg', ['open']),
            ('linux', 'aks-desktop_0.9.1-1_arm64.deb', ['xdg-open']),
        ]
        for system, installer, launcher in cases:
            resolved_launcher = os.path.abspath(os.path.join('trusted tools', launcher[0])) if launcher else None
            with (
                self.subTest(system=system),
                mock.patch.object(acs_custom, 'get_safe_executable_path', return_value=resolved_launcher) as resolve,
                mock.patch('azure.cli.core.util.run_cmd') as inspection,
            ):
                mock_run.reset_mock()
                _launch_aks_desktop_installer(installer, system, '0.9.1')
                expected = [resolved_launcher, installer] if launcher else [installer]
                mock_run.assert_called_once_with(expected, check=True)
                if launcher:
                    resolve.assert_called_once_with(launcher[0])
                else:
                    resolve.assert_not_called()
                inspection.assert_not_called()

    def test_aks_install_desktop_retains_gui_installer(self):
        cases = [
            ('mac', 'arm64', 'aks-desktop-0.9.1-mac-arm64.dmg', 'open'),
            ('linux', 'x64', 'aks-desktop_0.9.1-1_amd64.deb', 'xdg-open'),
        ]
        for system, arch, name, launcher in cases:
            with self.subTest(system=system), tempfile.TemporaryDirectory() as config_dir:
                paths = []
                resolved_launcher = os.path.abspath(os.path.join('trusted tools', launcher))

                def download(asset, path):
                    with open(path, 'wb') as output:
                        output.write(b'installer')

                def launch(args, check):
                    self.assertEqual(args[0], resolved_launcher)
                    self.assertTrue(check)
                    self.assertTrue(os.path.isfile(args[1]))
                    paths.append(args[1])

                with (
                    mock.patch.dict(os.environ, {'AZURE_CONFIG_DIR': config_dir, 'DISPLAY': ':0'}),
                    mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform',
                               return_value=(system, arch)),
                    mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_release',
                               return_value=({'assets': [{'name': name}]}, '0.9.1')),
                    mock.patch('azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                               return_value={'ID': 'debian'}),
                    mock.patch.object(acs_custom, 'get_safe_executable_path', return_value=resolved_launcher),
                    mock.patch('azure.cli.command_modules.acs.custom._download_aks_desktop_asset', side_effect=download),
                    mock.patch('azure.cli.command_modules.acs.custom.subprocess.run', side_effect=launch),
                ):
                    aks_install_desktop(None, version='0.9.1')
                    aks_install_desktop(None, version='0.9.1')

                # A dispatched GUI may read the package only after this command returns.
                self.assertEqual(len(paths), 2)
                self.assertNotEqual(paths[0], paths[1])
                for path in paths:
                    self.assertTrue(os.path.isfile(path))
                    self.assertEqual(os.path.commonpath((config_dir, path)), config_dir)
                    with open(path, 'rb') as installer:
                        self.assertEqual(installer.read(), b'installer')

    def test_aks_install_desktop_failed_deb_handoff_uses_archive(self):
        deb = 'aks-desktop_0.9.1-1_amd64.deb'
        archive = 'aks-desktop-0.9.1-linux-x64.tar.gz'
        failures = [subprocess.CalledProcessError(3, ['xdg-open']),
                    FileNotFoundError(2, 'not found', 'xdg-open'),
                    PermissionError(13, 'permission denied', 'xdg-open')]
        for failure in failures:
            for archive_result in ('success', 'missing', 'invalid'):
                with self.subTest(failure=failure, archive_result=archive_result), \
                        tempfile.TemporaryDirectory() as temp_dir:
                    assets = [{'name': deb}] if archive_result == 'missing' else [{'name': deb}, {'name': archive}]
                    paths = []

                    def download(asset, path):
                        if paths:
                            self.assertFalse(os.path.exists(os.path.dirname(paths[0])))
                        paths.append(path)
                        if asset['name'] == deb:
                            with open(path, 'wb') as output:
                                output.write(b'installer')
                        else:
                            name = 'resource' if archive_result == 'invalid' else 'aks-desktop'
                            self._write_aks_desktop_archive(path, [(name, tarfile.REGTYPE, '')])

                    with (
                        mock.patch.dict(os.environ, {'AZURE_CONFIG_DIR': temp_dir, 'DISPLAY': ':0'}),
                        mock.patch('os.path.expanduser', return_value=temp_dir),
                        mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform',
                                   return_value=('linux', 'x64')),
                        mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_release',
                                   return_value=({'assets': assets}, '0.9.1')) as release,
                        mock.patch('azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                                   return_value={'ID': 'ubuntu'}),
                        mock.patch.object(acs_custom, 'get_safe_executable_path', return_value='/bin/xdg-open'),
                        mock.patch('azure.cli.command_modules.acs.custom._download_aks_desktop_asset',
                                   side_effect=download),
                        mock.patch('azure.cli.command_modules.acs.custom.subprocess.run',
                                   side_effect=failure) as run,
                        mock.patch('azure.cli.command_modules.acs.custom.subprocess.Popen') as popen,
                    ):
                        if archive_result == 'success':
                            aks_install_desktop(None)
                            executable = os.path.join(
                                temp_dir, '.local', 'share', 'aks-desktop', '0.9.1', 'aks-desktop')
                            popen.assert_called_once_with([executable])
                            with open(executable, 'rb') as installed:
                                self.assertEqual(installed.read(), b'executable')
                        elif archive_result == 'invalid':
                            with self.assertRaisesRegex(FileOperationError, 'expected executable'):
                                aks_install_desktop(None)
                            popen.assert_not_called()
                            self.assertEqual(os.listdir(os.path.join(temp_dir, '.local', 'share', 'aks-desktop')), [])
                        else:
                            with self.assertRaises((ClientRequestError, FileOperationError)) as cm:
                                aks_install_desktop(None)
                            self.assertIn('code 3' if isinstance(failure, subprocess.CalledProcessError)
                                          else 'xdg-open', str(cm.exception))
                            popen.assert_not_called()
                        release.assert_called_once()
                        run.assert_called_once_with(['/bin/xdg-open', paths[0]], check=True)
                    self.assertEqual([os.path.basename(path) for path in paths],
                                     [deb] if archive_result == 'missing' else [deb, archive])
                    for path in paths:
                        self.assertFalse(os.path.exists(os.path.dirname(path)))

    def test_aks_install_desktop_deb_download_failure_does_not_fallback(self):
        deb = 'aks-desktop_0.9.1-1_amd64.deb'
        archive = 'aks-desktop-0.9.1-linux-x64.tar.gz'
        for failure in ('missing-digest', 'mismatch', 'network'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as config_dir:
                asset = {
                    'name': deb,
                    'browser_download_url': 'https://github.com/Azure/aks-desktop/releases/download/v0.9.1/' + deb,
                    'digest': None if failure == 'missing-digest' else 'sha256:' + '0' * 64,
                }
                with (
                    mock.patch.dict(os.environ, {'AZURE_CONFIG_DIR': config_dir, 'DISPLAY': ':0'}),
                    mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform',
                               return_value=('linux', 'x64')),
                    mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_release',
                               return_value=({'assets': [asset, {'name': archive}]}, '0.9.1')),
                    mock.patch('azure.cli.command_modules.acs.custom.platform.freedesktop_os_release',
                               return_value={'ID': 'debian'}),
                    mock.patch.object(acs_custom, 'get_safe_executable_path', return_value='/bin/xdg-open'),
                    mock.patch('urllib.request.build_opener') as opener,
                    mock.patch('azure.cli.command_modules.acs.custom._launch_aks_desktop_installer') as launch,
                ):
                    opener.return_value.open.return_value = io.BytesIO(b'invalid installer')
                    if failure == 'network':
                        opener.return_value.open.side_effect = URLError('network unavailable')
                    with self.assertRaises(ClientRequestError):
                        aks_install_desktop(None)
                    launch.assert_not_called()
                    self.assertEqual(opener.return_value.open.call_count, 0 if failure == 'missing-digest' else 1)
                    self.assertEqual(os.listdir(os.path.join(config_dir, 'aks-desktop', 'installers')), [])

    def test_aks_install_desktop_cleans_installer_after_failure(self):
        for failure in ('download', 'launch'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as config_dir:
                paths = []

                def download(asset, path):
                    paths.append(path)
                    with open(path, 'wb') as output:
                        output.write(b'partial installer')
                    if failure == 'download':
                        raise ClientRequestError('download failed')

                with (
                    mock.patch.dict(os.environ, {'AZURE_CONFIG_DIR': config_dir}),
                    mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform',
                               return_value=('mac', 'arm64')),
                    mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_release',
                               return_value=({'assets': [{'name': 'aks-desktop-0.9.1-mac-arm64.dmg'}]}, '0.9.1')),
                    mock.patch('azure.cli.command_modules.acs.custom._download_aks_desktop_asset', side_effect=download),
                    mock.patch.object(acs_custom, 'get_safe_executable_path', return_value='/usr/bin/open'),
                    mock.patch('azure.cli.command_modules.acs.custom.subprocess.run',
                               side_effect=ClientRequestError('launch failed')),
                ):
                    with self.assertRaises(ClientRequestError):
                        aks_install_desktop(None)
                self.assertEqual(len(paths), 1)
                self.assertFalse(os.path.exists(os.path.dirname(paths[0])))

    @mock.patch('azure.cli.command_modules.acs.custom._launch_aks_desktop_installer')
    @mock.patch('azure.cli.command_modules.acs.custom._download_aks_desktop_asset')
    @mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_release')
    @mock.patch('azure.cli.command_modules.acs.custom._get_aks_desktop_platform')
    def test_aks_install_desktop_cleans_synchronous_installer(self, mock_platform, mock_release,
                                                              mock_download, mock_launch):
        def download(asset, path):
            with open(path, 'wb') as output:
                output.write(b'installer')

        def launch(path, system, version):
            with open(path, 'rb') as installer:
                self.assertEqual(installer.read(), b'installer')

        mock_download.side_effect = download
        mock_launch.side_effect = launch
        cases = [
            ('win', 'x64', 'aks-desktop-0.9.1-win-x64.exe'),
            ('linux', 'arm64', 'aks-desktop-0.9.1-linux-arm64.tar.gz'),
        ]
        for system, arch, name in cases:
            with self.subTest(system=system):
                mock_download.reset_mock()
                mock_launch.reset_mock()
                mock_platform.return_value = (system, arch)
                mock_release.return_value = ({'assets': [{'name': name}]}, '0.9.1')
                aks_install_desktop(None)
                mock_download.assert_called_once()
                installer_path = mock_download.call_args[0][1]
                mock_launch.assert_called_once_with(installer_path, system, '0.9.1')
                self.assertFalse(os.path.exists(installer_path))
                self.assertFalse(os.path.exists(os.path.dirname(installer_path)))

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location', return_value='eastus')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client', autospec=True)
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client', autospec=True)
    def test_update_upgrade_settings(self, rg_def, get_resource_groups_client, get_resources_client):
        instance = mock.MagicMock()

        # Should not update mc if unset
        instance.upgrade_settings = None
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=False, upgrade_override_until=None)
        self.assertIsNone(instance.upgrade_settings)

        instance.upgrade_settings = self.models.ClusterUpgradeSettings(
            override_settings = self.models.UpgradeOverrideSettings(
                force_upgrade = True,
                until=parse("2023-04-01T13:00:00Z")
            )
        )
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=False, upgrade_override_until=None)
        self.assertTrue(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertEqual(instance.upgrade_settings.override_settings.until, parse("2023-04-01T13:00:00Z"))

        # force_upgrade True
        instance.upgrade_settings = None
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=True, disable_force_upgrade=False, upgrade_override_until=None)
        self.assertTrue(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertGreater(instance.upgrade_settings.override_settings.until.timestamp(), (datetime.datetime.utcnow() + datetime.timedelta(days=2)).timestamp())
        self.assertLess(instance.upgrade_settings.override_settings.until.timestamp(), (datetime.datetime.utcnow() + datetime.timedelta(days=4)).timestamp())

        instance.upgrade_settings = self.models.ClusterUpgradeSettings(
            override_settings = self.models.UpgradeOverrideSettings(
                force_upgrade = False
            )
        )
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=True, disable_force_upgrade=False, upgrade_override_until=None)
        self.assertTrue(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertGreater(instance.upgrade_settings.override_settings.until.timestamp(), (datetime.datetime.utcnow() + datetime.timedelta(days=2)).timestamp())
        self.assertLess(instance.upgrade_settings.override_settings.until.timestamp(), (datetime.datetime.utcnow() + datetime.timedelta(days=4)).timestamp())

        # force_upgrade False
        instance.upgrade_settings = None
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=True, upgrade_override_until=None)
        self.assertFalse(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertIsNone(instance.upgrade_settings.override_settings.until)

        instance.upgrade_settings = None
        instance.upgrade_settings = self.models.ClusterUpgradeSettings(
            override_settings = self.models.UpgradeOverrideSettings(
                force_upgrade = True
            )
        )
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=True, upgrade_override_until=None)
        self.assertFalse(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertIsNone(instance.upgrade_settings.override_settings.until)

        # Update util
        instance.upgrade_settings = None
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=False, upgrade_override_until="2024-01-01T13:00:00Z")
        self.assertIsNone(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertEqual(instance.upgrade_settings.override_settings.until, parse("2024-01-01T13:00:00Z"))
        
        instance.upgrade_settings = None
        instance.upgrade_settings = self.models.ClusterUpgradeSettings(
            override_settings = self.models.UpgradeOverrideSettings(
                until=parse("2023-04-01T13:00:00Z")
            )
        )
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=False, upgrade_override_until="2024-01-01T13:00:00Z")
        self.assertIsNone(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertEqual(instance.upgrade_settings.override_settings.until, parse("2024-01-01T13:00:00Z"))

        with self.assertRaises(InvalidArgumentValueError):
            _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=False, upgrade_override_until="abc")

         # Set both force_upgrade and until 
        instance.upgrade_settings = None
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=True, disable_force_upgrade=False, upgrade_override_until="2024-01-01T13:00:00Z")
        self.assertTrue(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertEqual(instance.upgrade_settings.override_settings.until, parse("2024-01-01T13:00:00Z"))
        
        instance.upgrade_settings = self.models.ClusterUpgradeSettings(
            override_settings = self.models.UpgradeOverrideSettings(
                force_upgrade = True,
                until=parse("2023-04-01T13:00:00Z")
            )
        )
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=False, disable_force_upgrade=True, upgrade_override_until="2024-01-01T13:00:00Z")
        self.assertFalse(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertEqual(instance.upgrade_settings.override_settings.until, parse("2024-01-01T13:00:00Z"))

        instance.upgrade_settings = self.models.ClusterUpgradeSettings(
            override_settings = self.models.UpgradeOverrideSettings(
                force_upgrade = False,
                until=parse("2023-04-01T13:00:00Z")
            )
        )
        instance = _update_upgrade_settings(MockCmd(self.cli), instance, enable_force_upgrade=True, disable_force_upgrade=False, upgrade_override_until="2024-01-01T13:00:00Z")
        self.assertTrue(instance.upgrade_settings.override_settings.force_upgrade)
        self.assertEqual(instance.upgrade_settings.override_settings.until, parse("2024-01-01T13:00:00Z"))


class AksExternalToolsTest(unittest.TestCase):
    def test_aks_kubectl_ignores_working_directory(self):
        cmd = mock.Mock()
        cmd.get_models.return_value = ManagedClusterAddonProfile
        client = mock.Mock()
        client.get.return_value.kubernetes_version = '1.18.0'
        client.get.return_value.addon_profiles = {
            CONST_KUBE_DASHBOARD_ADDON_NAME: ManagedClusterAddonProfile(enabled=True),
        }
        version = {'clientVersion': {'minor': '32'},
                   'serverVersion': {'minor': '32', 'gitVersion': 'v1.32.0'}}
        mkstemp = tempfile.mkstemp
        with tempfile.TemporaryDirectory() as directory:
            working_directory = os.path.join(directory, 'work')
            tools_directory = os.path.join(directory, 'tools')
            executable_name = 'kubectl.exe' if os.name == 'nt' else 'kubectl'
            for executable_directory in (working_directory, tools_directory):
                os.mkdir(executable_directory)
                executable = os.path.join(executable_directory, executable_name)
                with open(executable, 'w'):
                    pass
                os.chmod(executable, 0o700)

            original_directory = os.getcwd()
            try:
                os.chdir(working_directory)
                for command in ('browse', 'check-acr'):
                    handler = acs_custom.aks_browse if command == 'browse' else acs_custom.aks_check_acr
                    arguments = {'disable_browser': True} if command == 'browse' else {'acr': 'registry.azurecr.io'}
                    for entry in ('', '.', working_directory):
                        for trusted in (True, False):
                            search_path = [entry, tools_directory] if trusted else [entry]
                            with (
                                self.subTest(command=command, entry=entry, trusted=trusted),
                                mock.patch.dict(os.environ, {
                                    'PATH': os.pathsep.join(search_path),
                                    'PATHEXT': '.exe',
                                    'SystemRoot': os.path.join(directory, 'system'),
                                }),
                                mock.patch.object(acs_custom, 'aks_get_credentials') as credentials,
                                mock.patch.object(acs_custom.tempfile, 'mkstemp',
                                                  side_effect=lambda: mkstemp(dir=directory)),
                                mock.patch.object(acs_custom, 'in_cloud_console', return_value=False),
                                mock.patch.object(acs_custom, 'get_cmd_test_hook_data', return_value=None),
                                mock.patch.object(acs_custom.subprocess, 'Popen') as popen,
                                mock.patch.object(acs_custom.subprocess, 'check_output') as output,
                                mock.patch('sys.stdout', new_callable=io.StringIO),
                            ):
                                popen.return_value.communicate.return_value = (json.dumps(version).encode(), None)
                                output.side_effect = ['pod/dashboard', '9090', ''] if command == 'browse' else None
                                output.return_value = 'ok'

                                if trusted:
                                    handler(cmd, client, 'rg', 'cluster', **arguments)
                                    expected = os.path.join(tools_directory, executable_name)
                                    self.assertTrue(output.called)
                                    for call in output.call_args_list + popen.call_args_list:
                                        self.assertEqual(call.args[0][0], expected)
                                else:
                                    error = FileOperationError if command == 'browse' else ValidationError
                                    with self.assertRaisesRegex(error, 'Can not find kubectl'):
                                        handler(cmd, client, 'rg', 'cluster', **arguments)
                                    credentials.assert_not_called()
                                    output.assert_not_called()
                                    popen.assert_not_called()
            finally:
                os.chdir(original_directory)

    def test_aks_desktop_missing_launchers_do_not_spawn(self):
        for system, installer, launcher in (
            ('mac', 'installer.dmg', 'open'),
            ('linux', 'installer.deb', 'xdg-open'),
        ):
            with (
                self.subTest(system=system),
                mock.patch.object(acs_custom, 'get_safe_executable_path', return_value=None),
                mock.patch.object(acs_custom.subprocess, 'run') as run,
            ):
                with self.assertRaisesRegex(FileOperationError, launcher):
                    _launch_aks_desktop_installer(installer, system, '0.9.1')
                run.assert_not_called()

    def test_aks_windows_path_tools_do_not_use_shell(self):
        reg = os.path.abspath(os.path.join('trusted tools', 'reg.exe'))
        setx = os.path.abspath(os.path.join('trusted tools', 'setx.exe'))
        install_dir = r'C:\Tools & SDK (preview)\bin'
        for suffix in ('', ';'):
            user_path = r'C:\User Tools;%USERPROFILE%\bin' + suffix
            with (
                self.subTest(suffix=suffix),
                mock.patch.object(acs_custom, 'get_safe_executable_path',
                                  side_effect={'reg.exe': reg, 'setx.exe': setx}.get) as resolve,
                mock.patch.object(acs_custom.subprocess, 'run') as run,
                mock.patch.object(acs_custom, 'log_windows_successful_installation_warning') as success,
                mock.patch.object(acs_custom, 'log_windows_post_installation_manual_steps_warning') as manual,
            ):
                run.return_value.stdout = '    path    REG_EXPAND_SZ    ' + user_path
                acs_custom.append_install_dir_to_windows_user_path(install_dir, 'kubectl')

                self.assertEqual(resolve.call_args_list, [mock.call('reg.exe'), mock.call('setx.exe')])
                expected_path = user_path + ('' if suffix else ';') + install_dir + suffix
                self.assertEqual(run.call_args_list, [
                    mock.call([reg, 'query', r'HKCU\Environment', '/v', 'path'],
                              check=True, capture_output=True, text=True),
                    mock.call([setx, 'path', expected_path], check=True, capture_output=True),
                ])
                success.assert_called_once_with(install_dir)
                manual.assert_not_called()

    def test_aks_windows_path_missing_tools_warn(self):
        install_dir = r'C:\Tools\bin'
        for missing in ('reg.exe', 'setx.exe'):
            with (
                self.subTest(missing=missing),
                mock.patch.object(acs_custom, 'get_safe_executable_path',
                                  side_effect=lambda name, missing=missing: None if name == missing else
                                  os.path.abspath(os.path.join('tools', name))),
                mock.patch.object(acs_custom.subprocess, 'run') as run,
                mock.patch.object(acs_custom, 'log_windows_successful_installation_warning') as success,
                mock.patch.object(acs_custom, 'log_windows_post_installation_manual_steps_warning') as manual,
            ):
                run.return_value.stdout = r'    path    REG_SZ    C:\Existing'
                acs_custom.append_install_dir_to_windows_user_path(install_dir, 'kubectl')

                self.assertEqual(run.call_count, 0 if missing == 'reg.exe' else 1)
                success.assert_not_called()
                manual.assert_called_once_with(install_dir, 'kubectl')

    def test_aks_windows_path_failures_warn(self):
        for failed_tool in ('reg.exe', 'setx.exe'):
            errors = [OSError('Cannot launch tool'), subprocess.CalledProcessError(1, [failed_tool])]
            if failed_tool == 'reg.exe':
                errors.append(UnicodeDecodeError('utf-8', b'\xff', 0, 1, 'Invalid output'))
            for error in errors:
                with (
                    self.subTest(failed_tool=failed_tool, error=error),
                    mock.patch.object(acs_custom, 'get_safe_executable_path',
                                      side_effect=lambda name: os.path.abspath(os.path.join('tools', name))),
                    mock.patch.object(acs_custom.subprocess, 'run') as run,
                    mock.patch.object(acs_custom, 'log_windows_successful_installation_warning') as success,
                    mock.patch.object(acs_custom, 'log_windows_post_installation_manual_steps_warning') as manual,
                ):
                    result = mock.Mock(stdout=r'    path    REG_SZ    C:\Existing')
                    run.side_effect = [error] if failed_tool == 'reg.exe' else [result, error]
                    acs_custom.append_install_dir_to_windows_user_path(r'C:\Tools\bin', 'kubectl')
                    success.assert_not_called()
                    manual.assert_called_once_with(r'C:\Tools\bin', 'kubectl')


class AksGetCredentialsTest(unittest.TestCase):
    def setUp(self):
        self.cmd = mock.Mock()
        self.cmd.cli_ctx.cloud.profile = "latest"
        self.kubeconfig = yaml.safe_dump({
            "apiVersion": "v1",
            "kind": "Config",
            "clusters": [{"name": "cluster", "cluster": {"server": "https://example.com"}}],
            "contexts": [{"name": "cluster", "context": {"cluster": "cluster", "user": "cluster-user"}}],
            "current-context": "cluster",
            "users": [{
                "name": "cluster-user",
                "user": {"exec": {"command": "kubelogin", "args": ["get-token", "--login", "devicecode"]}},
            }],
        })
        self.client = mock.Mock()
        self.client.list_cluster_user_credentials.return_value.kubeconfigs = [
            mock.Mock(value=self.kubeconfig.encode("utf-8")),
        ]

    def test_aks_get_credentials_converts_selected_file(self):
        nested_path = os.path.join("config dir", "config")
        absolute_path = os.path.abspath(nested_path)
        default_path = os.path.join(os.path.expanduser("~"), ".kube", "config")
        kubelogin_path = os.path.abspath(os.path.join("tools", "kubelogin"))
        for path, environment, selected_path in (
            ("config", "inherited-config", "config"),
            (nested_path, "inherited-config", nested_path),
            (absolute_path, "inherited-config", absolute_path),
            (default_path, os.pathsep.join(("env-config", "unused-config")), "env-config"),
        ):
            with (
                self.subTest(path=path),
                mock.patch.dict(os.environ, {"KUBECONFIG": environment}),
                mock.patch.object(acs_custom, "_print_or_merge_credentials") as merge,
                mock.patch.object(acs_custom, "get_safe_executable_path", return_value=kubelogin_path) as resolve,
                mock.patch.object(acs_custom.subprocess, "run") as run,
            ):
                acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path=path)

                merge.assert_called_once_with(selected_path, self.kubeconfig, False, None)
                resolve.assert_called_once_with("kubelogin")
                run.assert_called_once_with(
                    [kubelogin_path, "convert-kubeconfig", "-l", "azurecli",
                     "--kubeconfig", os.path.realpath(selected_path)],
                    check=True,
                )

    @unittest.skipIf(os.name == "nt", "Requires a POSIX executable script.")
    def test_aks_get_credentials_converts_relative_file(self):
        with tempfile.TemporaryDirectory() as directory:
            tools_directory = os.path.join(directory, "tools")
            os.mkdir(tools_directory)
            kubelogin_path = os.path.join(tools_directory, "kubelogin")
            unrelated_path = os.path.join(directory, "unrelated-config")
            selected_path = os.path.join(directory, "config")
            with open(kubelogin_path, "w") as stream:
                stream.write(
                    "#!{}\n"
                    "import os, sys\n"
                    "from pathlib import Path\n"
                    "path = (sys.argv[sys.argv.index('--kubeconfig') + 1] if '--kubeconfig' in sys.argv\n"
                    "        else os.environ['KUBECONFIG'])\n"
                    "config = Path(path)\n"
                    "config.write_text(config.read_text().replace('devicecode', 'azurecli'))\n".format(sys.executable)
                )
            os.chmod(kubelogin_path, 0o700)
            with open(unrelated_path, "w") as stream:
                stream.write(self.kubeconfig)
            original_directory = os.getcwd()
            try:
                os.chdir(directory)
                with mock.patch.dict(os.environ, {
                    "PATH": tools_directory + os.pathsep + os.environ.get("PATH", ""),
                    "KUBECONFIG": unrelated_path,
                }):
                    acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path="config")
            finally:
                os.chdir(original_directory)

            with open(selected_path) as stream:
                config = yaml.safe_load(stream)
            self.assertEqual(config["users"][0]["user"]["exec"]["args"][-1], "azurecli")
            with open(unrelated_path) as stream:
                self.assertEqual(stream.read(), self.kubeconfig)

    @unittest.skipIf(os.name == "nt", "Requires directory symlinks.")
    def test_aks_get_credentials_converts_symlink_parent_path(self):
        def convert(args, check):
            self.assertTrue(check)
            path = args[args.index("--kubeconfig") + 1]
            with open(path, "r+") as stream:
                content = stream.read()
                stream.seek(0)
                stream.write(content.replace("devicecode", "azurecli"))
                stream.truncate()

        with tempfile.TemporaryDirectory() as directory:
            real_directory = os.path.join(directory, "actual")
            nested_directory = os.path.join(real_directory, "nested")
            os.makedirs(nested_directory)
            os.symlink(nested_directory, os.path.join(directory, "linked"), target_is_directory=True)
            original_directory = os.getcwd()
            try:
                os.chdir(directory)
                for source in ("relative", "absolute", "environment"):
                    filename = source + "-config"
                    selected_path = os.path.join("linked", "..", filename)
                    if source != "relative":
                        selected_path = os.path.join(directory, selected_path)
                    output_path = os.path.join(real_directory, filename)
                    unrelated_path = os.path.join(directory, filename)
                    with open(unrelated_path, "w") as stream:
                        stream.write(self.kubeconfig)
                    path = (os.path.join(os.path.expanduser("~"), ".kube", "config")
                            if source == "environment" else selected_path)
                    with (
                        self.subTest(source=source),
                        mock.patch.dict(os.environ, {"KUBECONFIG": selected_path}),
                        mock.patch.object(acs_custom, "get_safe_executable_path",
                                          return_value=os.path.join(directory, "kubelogin")),
                        mock.patch.object(acs_custom.subprocess, "run", side_effect=convert),
                    ):
                        acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path=path)

                        with open(output_path) as stream:
                            config = yaml.safe_load(stream)
                        self.assertEqual(config["users"][0]["user"]["exec"]["args"][-1], "azurecli")
                        with open(unrelated_path) as stream:
                            self.assertEqual(stream.read(), self.kubeconfig)
            finally:
                os.chdir(original_directory)

    @unittest.skipIf(os.name == "nt", "Requires file symlinks.")
    def test_aks_get_credentials_rejects_symlink_file_before_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            target_path = os.path.join(directory, "target")
            link_path = os.path.join(directory, "config")
            with open(target_path, "w") as stream:
                stream.write(self.kubeconfig)
            os.symlink(target_path, link_path)
            with (
                mock.patch.object(acs_custom, "get_safe_executable_path") as resolve,
                mock.patch.object(acs_custom.subprocess, "run") as run,
            ):
                with self.assertRaisesRegex(CLIError, "symbolic link"):
                    acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path=link_path)

            resolve.assert_not_called()
            run.assert_not_called()
            self.assertTrue(os.path.islink(link_path))
            with open(target_path) as stream:
                self.assertEqual(stream.read(), self.kubeconfig)

    def test_aks_get_credentials_stdout_skips_conversion(self):
        with (
            mock.patch("sys.stdout", new_callable=io.StringIO) as stdout,
            mock.patch.object(acs_custom, "get_safe_executable_path") as resolve,
            mock.patch.object(acs_custom.subprocess, "run") as run,
        ):
            acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path="-")

        self.assertEqual(stdout.getvalue(), self.kubeconfig + "\n")
        resolve.assert_not_called()
        run.assert_not_called()

    def test_aks_get_credentials_other_auth_skips_conversion(self):
        self.client.list_cluster_user_credentials.return_value.kubeconfigs[0].value = (
            self.kubeconfig.replace("devicecode", "azurecli").encode("utf-8")
        )
        with (
            mock.patch.object(acs_custom, "_print_or_merge_credentials"),
            mock.patch.object(acs_custom, "get_safe_executable_path") as resolve,
            mock.patch.object(acs_custom.subprocess, "run") as run,
        ):
            acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path="config")

        resolve.assert_not_called()
        run.assert_not_called()

    def test_aks_get_credentials_conversion_failures_warn(self):
        executable = os.path.abspath(os.path.join("tools", "kubelogin"))
        for kubelogin_path, error, message in (
            (None, None, "Please install kubelogin"),
            (executable, subprocess.CalledProcessError(1, [executable]), "Failed to convert kubeconfig"),
            (executable, OSError("Cannot execute kubelogin"), "Error running kubelogin"),
        ):
            with (
                self.subTest(message=message),
                mock.patch.object(acs_custom, "_print_or_merge_credentials"),
                mock.patch.object(acs_custom, "get_safe_executable_path", return_value=kubelogin_path),
                mock.patch.object(acs_custom.subprocess, "run", side_effect=error) as run,
                mock.patch.object(acs_custom, "logger") as logger,
            ):
                acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path="config")

                logger.warning.assert_called_once()
                self.assertIn(message, logger.warning.call_args[0][0])
                if kubelogin_path is None:
                    run.assert_not_called()


class AksGetCredentialsExecutableTest(unittest.TestCase):
    def setUp(self):
        self.cmd = mock.Mock()
        self.cmd.cli_ctx.cloud.profile = "latest"
        kubeconfig = yaml.safe_dump({
            "users": [{
                "user": {"exec": {"command": "kubelogin", "args": ["get-token", "--login", "devicecode"]}},
            }],
        })
        self.client = mock.Mock()
        self.client.list_cluster_user_credentials.return_value.kubeconfigs = [
            mock.Mock(value=kubeconfig.encode("utf-8")),
        ]

    def test_aks_get_credentials_ignores_working_directory_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            working_directory = os.path.join(directory, "work")
            tools_directory = os.path.join(directory, "tools")
            executable_name = "kubelogin.exe" if os.name == "nt" else "kubelogin"
            for executable_directory in (working_directory, tools_directory):
                os.mkdir(executable_directory)
                executable_path = os.path.join(executable_directory, executable_name)
                with open(executable_path, "w"):
                    pass
                os.chmod(executable_path, 0o700)

            original_directory = os.getcwd()
            try:
                os.chdir(working_directory)
                for path_entry in ("", ".", working_directory):
                    for trusted_directory in (tools_directory, None):
                        search_path = [path_entry]
                        if trusted_directory:
                            search_path.append(trusted_directory)
                        with (
                            self.subTest(path_entry=path_entry, trusted_directory=trusted_directory),
                            mock.patch.dict(os.environ, {
                                "PATH": os.pathsep.join(search_path),
                                "PATHEXT": ".exe",
                                "SystemRoot": os.path.join(directory, "system"),
                            }),
                            mock.patch.object(acs_custom, "_print_or_merge_credentials"),
                            mock.patch.object(acs_custom.subprocess, "run") as run,
                            mock.patch.object(acs_custom, "logger") as logger,
                        ):
                            config_path = os.path.join("configs", "config")
                            acs_custom.aks_get_credentials(self.cmd, self.client, "rg", "cluster", path=config_path)

                            if trusted_directory:
                                run.assert_called_once_with(
                                    [os.path.join(tools_directory, executable_name),
                                     "convert-kubeconfig", "-l", "azurecli",
                                     "--kubeconfig", os.path.realpath(config_path)],
                                    check=True,
                                )
                            else:
                                run.assert_not_called()
                                self.assertIn("Please install kubelogin", logger.warning.call_args[0][0])
            finally:
                os.chdir(original_directory)

    def test_aks_get_credentials_conversion_failures_warn(self):
        kubelogin_path = os.path.abspath(os.path.join("tools", "kubelogin"))
        for error, message in (
            (subprocess.CalledProcessError(1, [kubelogin_path]), "Failed to convert kubeconfig"),
            (OSError("Cannot execute kubelogin"), "Error running kubelogin"),
        ):
            with (
                self.subTest(message=message),
                mock.patch.object(acs_custom, "_print_or_merge_credentials"),
                mock.patch.object(acs_custom, "get_safe_executable_path", return_value=kubelogin_path),
                mock.patch.object(acs_custom.subprocess, "run", side_effect=error) as run,
                mock.patch.object(acs_custom, "logger") as logger,
            ):
                acs_custom.aks_get_credentials(
                    self.cmd, self.client, "rg", "cluster", path=os.path.join("configs", "config")
                )

                run.assert_called_once_with(
                    [kubelogin_path, "convert-kubeconfig", "-l", "azurecli",
                     "--kubeconfig", os.path.realpath(os.path.join("configs", "config"))],
                    check=True,
                )
                logger.warning.assert_called_once()
                self.assertIn(message, logger.warning.call_args[0][0])


class TestAKSCommand(unittest.TestCase):
    def setUp(self):
        self.cli_ctx = MockCLI()
        self.cmd = MockCmd(self.cli_ctx)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)
        self.client = MockClient()

    def test_aks_stop(self):
        # public cluster: call begin_stop
        mc_1 = self.models.ManagedCluster(location="test_location")
        self.client.get = mock.Mock(
            return_value=mc_1
        )
        self.client.begin_stop = mock.Mock(
            return_value=None
        )
        self.assertEqual(aks_stop(self.cmd, self.client, "rg", "name"), None)

        # private cluster: call begin_stop
        mc_2 = self.models.ManagedCluster(location="test_location")
        api_server_access_profile = self.models.ManagedClusterAPIServerAccessProfile()
        api_server_access_profile.enable_private_cluster = True
        mc_2.api_server_access_profile = api_server_access_profile
        self.client.get = mock.Mock(
            return_value=mc_2
        )
        self.client.begin_stop = mock.Mock(
            return_value=None
        )
        self.assertEqual(aks_stop(self.cmd, self.client, "rg", "name", False), None)

    def test_aks_upgrade_node_image_only_skips_machines_mode_pool(self):
        """Machines mode pools must be skipped during --node-image-only to avoid a known client-side error."""
        machines_pool = self.models.ManagedClusterAgentPoolProfile(name="machinespool", mode="Machines", type="VirtualMachines")
        vmss_pool = self.models.ManagedClusterAgentPoolProfile(name="nodepool1", mode="User", type="VirtualMachineScaleSets")
        mc = self.models.ManagedCluster(location="test_location")
        mc.agent_pool_profiles = [machines_pool, vmss_pool]
        mc.pod_identity_profile = None
        mc.kubernetes_version = "1.24.0"
        mc.provisioning_state = "Succeeded"
        mc.max_agent_pools = 10

        self.client.get = mock.Mock(return_value=mc)

        with mock.patch("azure.cli.command_modules.acs.custom.cf_agent_pools") as mock_cf, \
             mock.patch("azure.cli.command_modules.acs.custom._upgrade_single_nodepool_image_version") as mock_upgrade:
            mock_cf.return_value = mock.Mock()

            aks_upgrade(self.cmd, self.client, "rg", "name", node_image_only=True, yes=True)

            # Only the VMSS pool should be upgraded; the Machines mode pool must be skipped.
            upgraded_pools = [call.args[4] for call in mock_upgrade.call_args_list]
            self.assertNotIn("machinespool", upgraded_pools)
            self.assertIn("nodepool1", upgraded_pools)

    def test_aks_upgrade_kubernetes_version_skips_machines_mode_pool(self):
        """Machines mode pools must be skipped during Kubernetes version upgrade to avoid a known client-side error."""
        machines_pool = self.models.ManagedClusterAgentPoolProfile(name="machinespool", mode="Machines", type="VirtualMachines")
        vmss_pool = self.models.ManagedClusterAgentPoolProfile(name="nodepool1", mode="User", type="VirtualMachineScaleSets")
        mc = self.models.ManagedCluster(location="test_location")
        mc.agent_pool_profiles = [machines_pool, vmss_pool]
        mc.pod_identity_profile = None
        mc.kubernetes_version = "1.24.0"
        mc.provisioning_state = "Succeeded"
        mc.max_agent_pools = 10
        mc.service_principal_profile = None

        self.client.get = mock.Mock(return_value=mc)
        self.client.begin_create_or_update = mock.Mock(return_value=None)

        aks_upgrade(self.cmd, self.client, "rg", "name", kubernetes_version="1.25.0", yes=True)

        # Machines mode pool must not have orchestrator_version set; VMSS pool must be upgraded.
        self.assertIsNone(machines_pool.orchestrator_version)
        self.assertEqual(vmss_pool.orchestrator_version, "1.25.0")

    @staticmethod
    def _build_vms_agentpool(
        pool_type="VirtualMachines",
        manual_profiles=None,
        autoscale_profiles=None,
    ):
        if manual_profiles is None:
            manual_profiles = []
        instance = mock.Mock()
        instance.properties = mock.Mock()
        instance.properties.type_properties_type = pool_type
        instance.type_properties_type = pool_type
        instance.virtual_machines_profile = mock.Mock()
        instance.virtual_machines_profile.scale = mock.Mock()
        instance.virtual_machines_profile.scale.manual = manual_profiles
        instance.virtual_machines_profile.scale.autoscale = autoscale_profiles
        return instance

    def test_aks_agentpool_auto_scale_add_success(self):
        class AutoScaleProfile:
            def __init__(self, size, min_count, max_count):
                self.size = size
                self.min_count = min_count
                self.max_count = max_count

        instance = self._build_vms_agentpool(autoscale_profiles=None)
        self.client.get = mock.Mock(return_value=instance)
        self.client.begin_create_or_update = mock.Mock(return_value="ok")
        self.cmd.get_models = mock.Mock(return_value=AutoScaleProfile)

        result = aks_agentpool_auto_scale_add(
            self.cmd,
            self.client,
            "rg",
            "mc",
            "np",
            "Standard_D4s_v3",
            2,
            5,
        )

        self.assertEqual(result, "ok")
        self.assertEqual(len(instance.virtual_machines_profile.scale.autoscale), 1)
        profile = instance.virtual_machines_profile.scale.autoscale[0]
        self.assertEqual(profile.size, "Standard_D4s_v3")
        self.assertEqual(profile.min_count, 2)
        self.assertEqual(profile.max_count, 5)

    def test_aks_agentpool_auto_scale_add_non_vms_pool(self):
        instance = self._build_vms_agentpool(pool_type="VirtualMachineScaleSets", autoscale_profiles=[])
        self.client.get = mock.Mock(return_value=instance)

        with self.assertRaises(ClientRequestError):
            aks_agentpool_auto_scale_add(
                self.cmd,
                self.client,
                "rg",
                "mc",
                "np",
                "Standard_D4s_v3",
                1,
                3,
            )

    def test_aks_agentpool_auto_scale_update_missing_required(self):
        with self.assertRaises(RequiredArgumentMissingError):
            aks_agentpool_auto_scale_update(
                self.cmd,
                self.client,
                "rg",
                "mc",
                "np",
                "Standard_D2s_v3",
            )

    def test_aks_agentpool_auto_scale_update_profile_not_found(self):
        profile = mock.Mock(size="Standard_D2s_v3", min_count=1, max_count=3)
        instance = self._build_vms_agentpool(autoscale_profiles=[profile])
        self.client.get = mock.Mock(return_value=instance)

        with self.assertRaisesRegex(InvalidArgumentValueError, "doesn't exist"):
            aks_agentpool_auto_scale_update(
                self.cmd,
                self.client,
                "rg",
                "mc",
                "np",
                "Standard_D4s_v3",
                min_count=2,
            )

    def test_aks_agentpool_auto_scale_update_success(self):
        profile = mock.Mock(size="Standard_D2s_v3", min_count=1, max_count=3)
        instance = self._build_vms_agentpool(autoscale_profiles=[profile])
        self.client.get = mock.Mock(return_value=instance)
        self.client.begin_create_or_update = mock.Mock(return_value="ok")

        result = aks_agentpool_auto_scale_update(
            self.cmd,
            self.client,
            "rg",
            "mc",
            "np",
            "Standard_D2s_v3",
            node_vm_size="Standard_D8s_v3",
            min_count=2,
            max_count=6,
        )

        self.assertEqual(result, "ok")
        self.assertEqual(profile.size, "Standard_D8s_v3")
        self.assertEqual(profile.min_count, 2)
        self.assertEqual(profile.max_count, 6)

    def test_aks_agentpool_auto_scale_delete_non_vms_pool(self):
        instance = self._build_vms_agentpool(pool_type="VirtualMachineScaleSets", autoscale_profiles=[])
        self.client.get = mock.Mock(return_value=instance)

        with self.assertRaises(ClientRequestError):
            aks_agentpool_auto_scale_delete(
                self.cmd,
                self.client,
                "rg",
                "mc",
                "np",
                "Standard_D2s_v3",
            )

    def test_aks_agentpool_auto_scale_delete_profile_not_found(self):
        profile = mock.Mock(size="Standard_D2s_v3", min_count=1, max_count=3)
        instance = self._build_vms_agentpool(autoscale_profiles=[profile])
        self.client.get = mock.Mock(return_value=instance)

        with self.assertRaisesRegex(InvalidArgumentValueError, "doesn't exist"):
            aks_agentpool_auto_scale_delete(
                self.cmd,
                self.client,
                "rg",
                "mc",
                "np",
                "Standard_D4s_v3",
            )

    def test_aks_agentpool_auto_scale_delete_success(self):
        profile_1 = mock.Mock(size="Standard_D2s_v3", min_count=1, max_count=3)
        profile_2 = mock.Mock(size="Standard_D4s_v3", min_count=2, max_count=5)
        instance = self._build_vms_agentpool(autoscale_profiles=[profile_1, profile_2])
        self.client.get = mock.Mock(return_value=instance)
        self.client.begin_create_or_update = mock.Mock(return_value="ok")

        result = aks_agentpool_auto_scale_delete(
            self.cmd,
            self.client,
            "rg",
            "mc",
            "np",
            "Standard_D4s_v3",
        )

        self.assertEqual(result, "ok")
        self.assertEqual(len(instance.virtual_machines_profile.scale.autoscale), 1)
        self.assertEqual(instance.virtual_machines_profile.scale.autoscale[0].size, "Standard_D2s_v3")


class TestRunCommand(unittest.TestCase):
    def test_upload_fallback_requires_safe_traversal(self):
        with (
            mock.patch.object(_upload, "util", SimpleNamespace()),
            mock.patch("sys.platform", "other"),
            mock.patch("os.supports_dir_fd", set()),
            self.assertRaises(InvalidArgumentValueError),
        ):
            _get_command_context([get_test_data_file_path("ns.yaml")])

    def test_windows_upload_fallback_pins_parents_and_rejects_reparse_handles(self):
        path = get_test_data_file_path("ns.yaml")
        handles = {}
        winapi = mock.Mock(GENERIC_READ=0x80000000)
        crt = mock.Mock()

        def create_file(name, access, share, _security, _creation, options, _template):
            parent = os.path.dirname(name)
            if parent != name:
                self.assertIn(parent, handles.values())
            if name == path:
                self.assertEqual(access, winapi.GENERIC_READ)
            else:
                self.assertFalse(access & (winapi.GENERIC_READ | 0x01), "Cannot require directory listing")
            self.assertEqual(share, 1)  # FILE_SHARE_READ excludes writes and renames.
            self.assertTrue(options & 0x00200000)  # FILE_FLAG_OPEN_REPARSE_POINT
            handle = 100 + len(handles)
            handles[handle] = name
            return handle

        def fstat(fd):
            name = handles[fd]
            return SimpleNamespace(
                st_mode=stat.S_IFREG if name == path else stat.S_IFDIR,
                st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if name == redirected else 0,
            )

        winapi.CreateFile.side_effect = create_file
        crt.open_osfhandle.side_effect = lambda handle, flags: handle
        with (
            mock.patch.object(_upload, "util", SimpleNamespace()),
            mock.patch.dict(sys.modules, {"_winapi": winapi, "msvcrt": crt}),
            mock.patch("sys.platform", "win32"),
            mock.patch("os.supports_dir_fd", set()),
            mock.patch("os.fstat", side_effect=fstat),
            mock.patch("os.close", side_effect=handles.pop),
        ):
            for redirected in (os.path.dirname(path), path):
                with self.subTest(redirected=redirected):
                    with self.assertRaises(InvalidArgumentValueError):
                        _get_command_context([path])
                    self.assertEqual(winapi.CreateFile.call_args.args[0], redirected)
                    self.assertFalse(handles)

    def test_command_context_rejects_linked_attachments(self):
        with tempfile.TemporaryDirectory() as root, mock.patch('os.getcwd', return_value=root):
            link = os.path.join(root, 'alias')
            symlink_or_skip(get_test_data_file_path('ns.yaml'), link)
            for files in (['.'], [link]):
                with self.subTest(files=files), self.assertRaises(InvalidArgumentValueError):
                    _get_command_context(files)
            os.unlink(link)
            symlink_or_skip(os.path.dirname(get_test_data_file_path('ns.yaml')), link, target_is_directory=True)
            with self.assertRaises(InvalidArgumentValueError):
                _get_command_context(['.'])

    def test_command_context_keeps_relative_paths_and_binary_content(self):
        with tempfile.TemporaryDirectory() as root, mock.patch('os.getcwd', return_value=os.path.realpath(root)):
            os.mkdir(os.path.join(root, 'inputs'))
            with open(os.path.join(root, 'inputs', 'data'), 'wb') as f:
                f.write(b'\x00\xff')
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(_get_command_context(['.'])))) as archive:
                self.assertEqual(archive.namelist(), ['inputs/data'])
                self.assertEqual(archive.read('inputs/data'), b'\x00\xff')

    def test_get_command_context_invalid_file(self):
        with self.assertRaises(CLIError) as cm:
            _get_command_context([get_test_data_file_path("notexistingfile")])
        self.assertIn('notexistingfile is not valid file, or not accessable.', str(
            cm.exception))

    def test_get_command_context_mixed(self):
        with self.assertRaises(CLIError) as cm:
            _get_command_context(
                [".", get_test_data_file_path("ns.yaml")])
        self.assertEqual(str(
            cm.exception), '. is used to attach current folder, not expecting other attachements.')

    def test_get_command_context_empty(self):
        context = _get_command_context([])
        self.assertEqual(context, "")

    def test_get_command_context_valid(self):
        context = _get_command_context(
            [get_test_data_file_path("ns.yaml"), get_test_data_file_path("dummy.json")])
        self.assertNotEqual(context, '')

    @staticmethod
    def _command_result(provisioning_state, exit_code=None):
        return mock.Mock(
            provisioning_state=provisioning_state, exit_code=exit_code, logs="logs", reason="reason",
            started_at="start", finished_at="finish", id="id")

    @staticmethod
    def _cli_ctx(safe_params):
        return mock.Mock(data={"safe_params": safe_params})

    def _registered_exit_code(self, cli_ctx):
        """Return the exit code the CLI would exit with after rendering output, or None if it would exit normally."""
        if not cli_ctx.register_event.called:
            return None
        event_name, handler = cli_ctx.register_event.call_args[0]
        self.assertEqual(event_name, "Cli.SuccessfulExecute")
        with self.assertRaises(SystemExit) as cm:
            handler(cli_ctx, result=None)
        return cm.exception.code

    def _result_exit_code(self, command_result, safe_params, **kwargs):
        """Run `az aks command result` against a mocked client; return (return value, CLI exit code)."""
        cmd = mock.Mock(cli_ctx=self._cli_ctx(safe_params))
        client = mock.Mock()
        client.get_command_result.return_value = command_result
        returned = acs_custom.aks_command_result(cmd, client, "rg", "name", command_id="id", **kwargs)
        return returned, self._registered_exit_code(cmd.cli_ctx)

    def test_print_command_result_never_exits(self):
        # without --propagate-exit-code the existing behavior is kept: no exit, whatever the result
        for result in (self._command_result("Succeeded", exit_code=0), self._command_result("Succeeded", exit_code=3),
                       self._command_result("Failed"), self._command_result("Running")):
            self.assertIsNone(acs_custom._print_command_result(self._cli_ctx(["--command"]), result))

    def test_print_command_result_returns_object_for_explicit_output(self):
        result = self._command_result("Succeeded", exit_code=3)
        self.assertIs(acs_custom._print_command_result(self._cli_ctx(["--command", "-o"]), result), result)

    def test_command_result_without_flag_exits_normally(self):
        for result in (self._command_result("Succeeded", exit_code=3), self._command_result("Failed")):
            for safe_params in (["--command-id"], ["--command-id", "-o"]):
                _, exit_code = self._result_exit_code(result, safe_params)
                self.assertIsNone(exit_code)

    def test_command_result_propagates_exit_code(self):
        cases = [
            (self._command_result("Succeeded", exit_code=0), None),
            (self._command_result("Succeeded", exit_code=3), 3),
            (self._command_result("Failed"), 1),
            (self._command_result("Failed", exit_code=7), 7),
            (self._command_result("Running"), None),
        ]
        for result, expected in cases:
            returned, exit_code = self._result_exit_code(result, ["--command-id"], propagate_exit_code=True)
            self.assertIsNone(returned)
            self.assertEqual(exit_code, expected)

    def test_command_result_propagates_exit_code_with_explicit_output(self):
        # the result object is still returned for rendering; the exit happens after that
        for result, expected in ((self._command_result("Succeeded", exit_code=3), 3),
                                 (self._command_result("Failed"), 1)):
            for output_param in ("-o", "--output"):
                returned, exit_code = self._result_exit_code(
                    result, ["--command-id", output_param], propagate_exit_code=True)
                self.assertIs(returned, result)
                self.assertEqual(exit_code, expected)

    def test_command_result_in_progress_ignores_flag(self):
        returned, exit_code = self._result_exit_code(None, ["--command-id"], propagate_exit_code=True)
        self.assertIsNone(returned)
        self.assertIsNone(exit_code)

    def _invoke(self, command_result, safe_params, **kwargs):
        """Run `az aks command invoke` against a mocked client; return (return value, CLI exit code, client)."""
        cmd = mock.Mock(cli_ctx=self._cli_ctx(safe_params))
        client = mock.Mock()
        client.get.return_value = mock.Mock(aad_profile=None)
        poller = mock.Mock()
        poller.done.return_value = True
        poller.result.return_value = command_result
        poller.polling_method.return_value._initial_response.http_response.headers = {
            "location": "https://management.azure.com/commandResults/abc123?api-version=2025-01-01"}
        with mock.patch.object(acs_custom, "sdk_no_wait", return_value=poller), \
                mock.patch.object(acs_custom, "_aks_command_result_in_progess_helper"):
            returned = acs_custom.aks_runcommand(cmd, client, "rg", "name", command_string="kubectl get pods", **kwargs)
        return returned, self._registered_exit_code(cmd.cli_ctx)

    def test_invoke_without_flag_exits_normally(self):
        _, exit_code = self._invoke(self._command_result("Succeeded", exit_code=3), ["--command"])
        self.assertIsNone(exit_code)

    def test_invoke_propagates_exit_code(self):
        for result, expected in ((self._command_result("Succeeded", exit_code=0), None),
                                 (self._command_result("Succeeded", exit_code=3), 3),
                                 (self._command_result("Failed"), 1)):
            returned, exit_code = self._invoke(result, ["--command"], propagate_exit_code=True)
            self.assertIsNone(returned)
            self.assertEqual(exit_code, expected)

    def test_invoke_propagates_exit_code_with_explicit_output(self):
        result = self._command_result("Succeeded", exit_code=3)
        returned, exit_code = self._invoke(result, ["--command", "-o"], propagate_exit_code=True)
        self.assertIs(returned, result)
        self.assertEqual(exit_code, 3)

    def test_invoke_no_wait_ignores_flag(self):
        _, exit_code = self._invoke(None, ["--command", "--no-wait"], no_wait=True, propagate_exit_code=True)
        self.assertIsNone(exit_code)


class TestAddonConfigurationAzureBleuCloud(unittest.TestCase):
    """Test cases for AzureBleu Cloud region mapping in addon configuration."""

    def setUp(self):
        self.cli = MockCLI()
        self.cmd = MockCmd(self.cli)
        # Set cloud name to AzureBleuCloud
        self.cmd.cli_ctx.cloud.name = 'AzureBleuCloud'

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location')
    def test_bleufrancecentral_region_mapping(self, mock_get_rg_location, mock_get_rg_client, mock_get_resources_client):
        """Test that bleufrancecentral region maps correctly."""
        # Arrange
        mock_get_rg_location.return_value = 'bleufrancecentral'
        subscription_id = '00000000-0000-0000-0000-000000000000'
        resource_group_name = 'test-rg'
        
        # Mock resource group client
        mock_rg_client = mock.Mock()
        mock_rg_client.check_existence.return_value = False
        mock_rg_client.create_or_update = mock.Mock()
        mock_get_rg_client.return_value = mock_rg_client
        
        # Mock resources client
        mock_resources_client = mock.Mock()
        mock_poller = mock.Mock()
        mock_result = mock.Mock()
        mock_result.id = f'/subscriptions/{subscription_id}/resourceGroups/DefaultResourceGroup-BLEUC/providers/Microsoft.OperationalInsights/workspaces/DefaultWorkspace-{subscription_id}-BLEUC'
        mock_poller.result.return_value = mock_result
        mock_poller.done.return_value = True
        mock_resources_client.begin_create_or_update_by_id.return_value = mock_poller
        mock_get_resources_client.return_value = mock_resources_client
        
        # Mock get_models for GenericResource
        self.cmd.get_models = mock.Mock(return_value=mock.Mock)
        
        # Act
        result = ensure_default_log_analytics_workspace_for_monitoring(
            self.cmd, subscription_id, resource_group_name
        )
        
        # Assert
        # Verify the resource group was created with correct region
        mock_rg_client.create_or_update.assert_called_once_with(
            'DefaultResourceGroup-BLEUC',
            {'location': 'bleufrancecentral'}
        )
        
        # Verify the workspace resource ID contains the correct region code
        self.assertIn('DefaultResourceGroup-BLEUC', result)
        self.assertIn(f'DefaultWorkspace-{subscription_id}-BLEUC', result)

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location')
    def test_bleufrancesouth_region_mapping(self, mock_get_rg_location, mock_get_rg_client, mock_get_resources_client):
        """Test that bleufrancesouth region maps correctly."""
        # Arrange
        mock_get_rg_location.return_value = 'bleufrancesouth'
        subscription_id = '00000000-0000-0000-0000-000000000000'
        resource_group_name = 'test-rg'
        
        # Mock resource group client
        mock_rg_client = mock.Mock()
        mock_rg_client.check_existence.return_value = False
        mock_rg_client.create_or_update = mock.Mock()
        mock_get_rg_client.return_value = mock_rg_client
        
        # Mock resources client
        mock_resources_client = mock.Mock()
        mock_poller = mock.Mock()
        mock_result = mock.Mock()
        mock_result.id = f'/subscriptions/{subscription_id}/resourceGroups/DefaultResourceGroup-BLEUS/providers/Microsoft.OperationalInsights/workspaces/DefaultWorkspace-{subscription_id}-BLEUS'
        mock_poller.result.return_value = mock_result
        mock_poller.done.return_value = True
        mock_resources_client.begin_create_or_update_by_id.return_value = mock_poller
        mock_get_resources_client.return_value = mock_resources_client
        
        # Mock get_models for GenericResource
        self.cmd.get_models = mock.Mock(return_value=mock.Mock)
        
        # Act
        result = ensure_default_log_analytics_workspace_for_monitoring(
            self.cmd, subscription_id, resource_group_name
        )
        
        # Assert
        # Verify the resource group was created with correct region
        mock_rg_client.create_or_update.assert_called_once_with(
            'DefaultResourceGroup-BLEUS',
            {'location': 'bleufrancesouth'}
        )
        
        # Verify the workspace resource ID contains the correct region code
        self.assertIn('DefaultResourceGroup-BLEUS', result)
        self.assertIn(f'DefaultWorkspace-{subscription_id}-BLEUS', result)

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location')
    def test_unknown_bleu_region_defaults_to_bleufrancecentral(self, mock_get_rg_location, mock_get_rg_client, mock_get_resources_client):
        """Test that unknown regions in AzureBleu cloud default to bleufrancecentral."""
        # Arrange
        mock_get_rg_location.return_value = 'unknownregion'
        subscription_id = '00000000-0000-0000-0000-000000000000'
        resource_group_name = 'test-rg'
        
        # Mock resource group client
        mock_rg_client = mock.Mock()
        mock_rg_client.check_existence.return_value = False
        mock_rg_client.create_or_update = mock.Mock()
        mock_get_rg_client.return_value = mock_rg_client
        
        # Mock resources client
        mock_resources_client = mock.Mock()
        mock_poller = mock.Mock()
        mock_result = mock.Mock()
        mock_result.id = f'/subscriptions/{subscription_id}/resourceGroups/DefaultResourceGroup-BLEUC/providers/Microsoft.OperationalInsights/workspaces/DefaultWorkspace-{subscription_id}-BLEUC'
        mock_poller.result.return_value = mock_result
        mock_poller.done.return_value = True
        mock_resources_client.begin_create_or_update_by_id.return_value = mock_poller
        mock_get_resources_client.return_value = mock_resources_client
        
        # Mock get_models for GenericResource
        self.cmd.get_models = mock.Mock(return_value=mock.Mock)
        
        # Act
        result = ensure_default_log_analytics_workspace_for_monitoring(
            self.cmd, subscription_id, resource_group_name
        )
        
        # Assert
        # Verify the resource group was created with default region
        mock_rg_client.create_or_update.assert_called_once_with(
            'DefaultResourceGroup-BLEUC',
            {'location': 'bleufrancecentral'}
        )
        
        # Verify the workspace resource ID contains the default region code
        self.assertIn('DefaultResourceGroup-BLEUC', result)
        self.assertIn(f'DefaultWorkspace-{subscription_id}-BLEUC', result)


class TestAddonConfigurationAzureDelosCloud(unittest.TestCase):
    """Test cases for AzureDelos Cloud region mapping in addon configuration."""

    def setUp(self):
        self.cli = MockCLI()
        self.cmd = MockCmd(self.cli)
        # Set cloud name to AzureDelosCloud
        self.cmd.cli_ctx.cloud.name = 'AzureDelosCloud'

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location')
    def test_deloscloudgermanycentral_region_mapping(self, mock_get_rg_location, mock_get_rg_client, mock_get_resources_client):
        """Test that deloscloudgermanycentral region maps correctly."""
        # Arrange
        mock_get_rg_location.return_value = 'deloscloudgermanycentral'
        subscription_id = '00000000-0000-0000-0000-000000000000'
        resource_group_name = 'test-rg'
        
        # Mock resource group client
        mock_rg_client = mock.Mock()
        mock_rg_client.check_existence.return_value = False
        mock_rg_client.create_or_update = mock.Mock()
        mock_get_rg_client.return_value = mock_rg_client
        
        # Mock resources client
        mock_resources_client = mock.Mock()
        mock_poller = mock.Mock()
        mock_result = mock.Mock()
        mock_result.id = f'/subscriptions/{subscription_id}/resourceGroups/DefaultResourceGroup-DELOSC/providers/Microsoft.OperationalInsights/workspaces/DefaultWorkspace-{subscription_id}-DELOSC'
        mock_poller.result.return_value = mock_result
        mock_poller.done.return_value = True
        mock_resources_client.begin_create_or_update_by_id.return_value = mock_poller
        mock_get_resources_client.return_value = mock_resources_client
        
        # Mock get_models for GenericResource
        self.cmd.get_models = mock.Mock(return_value=mock.Mock)
        
        # Act
        result = ensure_default_log_analytics_workspace_for_monitoring(
            self.cmd, subscription_id, resource_group_name
        )
        
        # Assert
        # Verify the resource group was created with correct region
        mock_rg_client.create_or_update.assert_called_once_with(
            'DefaultResourceGroup-DELOSC',
            {'location': 'deloscloudgermanycentral'}
        )
        
        # Verify the workspace resource ID contains the correct region code
        self.assertIn('DefaultResourceGroup-DELOSC', result)
        self.assertIn(f'DefaultWorkspace-{subscription_id}-DELOSC', result)

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location')
    def test_deloscloudgermanynorth_region_mapping(self, mock_get_rg_location, mock_get_rg_client, mock_get_resources_client):
        """Test that deloscloudgermanynorth region maps correctly."""
        # Arrange
        mock_get_rg_location.return_value = 'deloscloudgermanynorth'
        subscription_id = '00000000-0000-0000-0000-000000000000'
        resource_group_name = 'test-rg'
        
        # Mock resource group client
        mock_rg_client = mock.Mock()
        mock_rg_client.check_existence.return_value = False
        mock_rg_client.create_or_update = mock.Mock()
        mock_get_rg_client.return_value = mock_rg_client
        
        # Mock resources client
        mock_resources_client = mock.Mock()
        mock_poller = mock.Mock()
        mock_result = mock.Mock()
        mock_result.id = f'/subscriptions/{subscription_id}/resourceGroups/DefaultResourceGroup-DELOSN/providers/Microsoft.OperationalInsights/workspaces/DefaultWorkspace-{subscription_id}-DELOSN'
        mock_poller.result.return_value = mock_result
        mock_poller.done.return_value = True
        mock_resources_client.begin_create_or_update_by_id.return_value = mock_poller
        mock_get_resources_client.return_value = mock_resources_client
        
        # Mock get_models for GenericResource
        self.cmd.get_models = mock.Mock(return_value=mock.Mock)
        
        # Act
        result = ensure_default_log_analytics_workspace_for_monitoring(
            self.cmd, subscription_id, resource_group_name
        )
        
        # Assert
        # Verify the resource group was created with correct region
        mock_rg_client.create_or_update.assert_called_once_with(
            'DefaultResourceGroup-DELOSN',
            {'location': 'deloscloudgermanynorth'}
        )
        
        # Verify the workspace resource ID contains the correct region code
        self.assertIn('DefaultResourceGroup-DELOSN', result)
        self.assertIn(f'DefaultWorkspace-{subscription_id}-DELOSN', result)

    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resources_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_resource_groups_client')
    @mock.patch('azure.cli.command_modules.acs.addonconfiguration.get_rg_location')
    def test_unknown_delos_region_defaults_to_deloscloudgermanycentral(self, mock_get_rg_location, mock_get_rg_client, mock_get_resources_client):
        """Test that unknown regions in AzureDelos cloud default to deloscloudgermanycentral."""
        # Arrange
        mock_get_rg_location.return_value = 'unknownregion'
        subscription_id = '00000000-0000-0000-0000-000000000000'
        resource_group_name = 'test-rg'
        
        # Mock resource group client
        mock_rg_client = mock.Mock()
        mock_rg_client.check_existence.return_value = False
        mock_rg_client.create_or_update = mock.Mock()
        mock_get_rg_client.return_value = mock_rg_client
        
        # Mock resources client
        mock_resources_client = mock.Mock()
        mock_poller = mock.Mock()
        mock_result = mock.Mock()
        mock_result.id = f'/subscriptions/{subscription_id}/resourceGroups/DefaultResourceGroup-DELOSC/providers/Microsoft.OperationalInsights/workspaces/DefaultWorkspace-{subscription_id}-DELOSC'
        mock_poller.result.return_value = mock_result
        mock_poller.done.return_value = True
        mock_resources_client.begin_create_or_update_by_id.return_value = mock_poller
        mock_get_resources_client.return_value = mock_resources_client
        
        # Mock get_models for GenericResource
        self.cmd.get_models = mock.Mock(return_value=mock.Mock)
        
        # Act
        result = ensure_default_log_analytics_workspace_for_monitoring(
            self.cmd, subscription_id, resource_group_name
        )
        
        # Assert
        # Verify the resource group was created with default region
        mock_rg_client.create_or_update.assert_called_once_with(
            'DefaultResourceGroup-DELOSC',
            {'location': 'deloscloudgermanycentral'}
        )
        
        # Verify the workspace resource ID contains the default region code
        self.assertIn('DefaultResourceGroup-DELOSC', result)
        self.assertIn(f'DefaultWorkspace-{subscription_id}-DELOSC', result)


class TestIsMonitoringAddonEnabled(unittest.TestCase):
    """Tests for the is_monitoring_addon_enabled helper in custom.py."""

    def test_monitoring_enabled_with_lowercase_key(self):
        instance = mock.Mock()
        instance.addon_profiles = {
            CONST_MONITORING_ADDON_NAME: ManagedClusterAddonProfile(enabled=True, config={}),
        }
        self.assertTrue(is_monitoring_addon_enabled("monitoring", instance))

    def test_monitoring_enabled_with_camelcase_key(self):
        instance = mock.Mock()
        instance.addon_profiles = {
            "omsAgent": ManagedClusterAddonProfile(enabled=True, config={}),
        }
        self.assertTrue(is_monitoring_addon_enabled("monitoring", instance))

    def test_monitoring_disabled_with_camelcase_key(self):
        instance = mock.Mock()
        instance.addon_profiles = {
            "omsAgent": ManagedClusterAddonProfile(enabled=False, config={}),
        }
        self.assertFalse(is_monitoring_addon_enabled("monitoring", instance))

    def test_no_monitoring_addon_at_all(self):
        instance = mock.Mock()
        instance.addon_profiles = {}
        self.assertFalse(is_monitoring_addon_enabled("monitoring", instance))

    def test_non_monitoring_addon(self):
        instance = mock.Mock()
        instance.addon_profiles = {
            CONST_MONITORING_ADDON_NAME: ManagedClusterAddonProfile(enabled=True, config={}),
        }
        self.assertFalse(is_monitoring_addon_enabled("http_application_routing", instance))


class TestAksEnableAddonsAutoHLSM(unittest.TestCase):
    """Tests for auto-detection of HLSM when CNL is active in aks_enable_addons."""

    def setUp(self):
        self.cli = MockCLI()
        self.cmd = MockCmd(self.cli)

    def _build_instance(self, cnl_flag=None, addon_key=CONST_MONITORING_ADDON_NAME):
        """Build a mock cluster instance with monitoring addon."""
        config = {
            'logAnalyticsWorkspaceResourceID': '/subscriptions/sub/resourceGroups/rg/providers/Microsoft.OperationalInsights/workspaces/ws',
            CONST_MONITORING_USING_AAD_MSI_AUTH: 'true',
        }
        if cnl_flag is not None:
            config['enableRetinaNetworkFlags'] = cnl_flag
        instance = mock.MagicMock()
        instance.addon_profiles = {
            addon_key: ManagedClusterAddonProfile(enabled=True, config=config),
        }
        instance.service_principal_profile.client_id = "msi"
        instance.api_server_access_profile = None
        instance.location = "eastus"
        return instance

    @mock.patch("azure.cli.command_modules.acs.custom.ensure_container_insights_for_monitoring")
    @mock.patch("azure.cli.command_modules.acs.custom.LongRunningOperation")
    @mock.patch("azure.cli.command_modules.acs.custom._update_addons")
    @mock.patch("azure.cli.command_modules.acs.custom.get_subscription_id", return_value="00000000-0000-0000-0000-000000000000")
    def test_hlsm_auto_enabled_when_cnl_active(self, _mock_sub, mock_update, mock_lro, mock_ensure):
        """When CNL is active and HLSM not set, HLSM should auto-enable."""
        instance = self._build_instance(cnl_flag="True")
        mock_update.return_value = instance
        mock_lro.return_value = lambda x: instance
        client = mock.Mock()
        client.get.return_value = instance

        aks_enable_addons(self.cmd, client, "rg", "cluster", "monitoring")

        mock_ensure.assert_called_once()
        _, kwargs = mock_ensure.call_args
        self.assertTrue(kwargs.get("enable_high_log_scale_mode"))

    @mock.patch("azure.cli.command_modules.acs.custom.ensure_container_insights_for_monitoring")
    @mock.patch("azure.cli.command_modules.acs.custom.LongRunningOperation")
    @mock.patch("azure.cli.command_modules.acs.custom._update_addons")
    @mock.patch("azure.cli.command_modules.acs.custom.get_subscription_id", return_value="00000000-0000-0000-0000-000000000000")
    def test_hlsm_not_auto_enabled_when_cnl_inactive(self, _mock_sub, mock_update, mock_lro, mock_ensure):
        """When CNL is not active and HLSM not set, HLSM should remain None."""
        instance = self._build_instance(cnl_flag=None)
        mock_update.return_value = instance
        mock_lro.return_value = lambda x: instance
        client = mock.Mock()
        client.get.return_value = instance

        aks_enable_addons(self.cmd, client, "rg", "cluster", "monitoring")

        mock_ensure.assert_called_once()
        _, kwargs = mock_ensure.call_args
        self.assertIsNone(kwargs.get("enable_high_log_scale_mode"))

    @mock.patch("azure.cli.command_modules.acs.custom.ensure_container_insights_for_monitoring")
    @mock.patch("azure.cli.command_modules.acs.custom.LongRunningOperation")
    @mock.patch("azure.cli.command_modules.acs.custom._update_addons")
    @mock.patch("azure.cli.command_modules.acs.custom.get_subscription_id", return_value="00000000-0000-0000-0000-000000000000")
    def test_hlsm_explicit_true_not_overridden(self, _mock_sub, mock_update, mock_lro, mock_ensure):
        """When HLSM is explicitly True, auto-detection should not change it."""
        instance = self._build_instance(cnl_flag="True")
        mock_update.return_value = instance
        mock_lro.return_value = lambda x: instance
        client = mock.Mock()
        client.get.return_value = instance

        aks_enable_addons(self.cmd, client, "rg", "cluster", "monitoring",
                          enable_high_log_scale_mode=True)

        mock_ensure.assert_called_once()
        _, kwargs = mock_ensure.call_args
        self.assertTrue(kwargs.get("enable_high_log_scale_mode"))

    @mock.patch("azure.cli.command_modules.acs.custom.ensure_container_insights_for_monitoring")
    @mock.patch("azure.cli.command_modules.acs.custom.LongRunningOperation")
    @mock.patch("azure.cli.command_modules.acs.custom._update_addons")
    @mock.patch("azure.cli.command_modules.acs.custom.get_subscription_id", return_value="00000000-0000-0000-0000-000000000000")
    def test_hlsm_explicit_false_not_overridden_by_cnl(self, _mock_sub, mock_update, mock_lro, mock_ensure):
        """When HLSM is explicitly False, auto-detection should not override even with CNL active."""
        instance = self._build_instance(cnl_flag="True")
        mock_update.return_value = instance
        mock_lro.return_value = lambda x: instance
        client = mock.Mock()
        client.get.return_value = instance

        aks_enable_addons(self.cmd, client, "rg", "cluster", "monitoring",
                          enable_high_log_scale_mode=False)

        mock_ensure.assert_called_once()
        _, kwargs = mock_ensure.call_args
        self.assertFalse(kwargs.get("enable_high_log_scale_mode"))

    @mock.patch("azure.cli.command_modules.acs.custom.ensure_container_insights_for_monitoring")
    @mock.patch("azure.cli.command_modules.acs.custom.LongRunningOperation")
    @mock.patch("azure.cli.command_modules.acs.custom._update_addons")
    @mock.patch("azure.cli.command_modules.acs.custom.get_subscription_id", return_value="00000000-0000-0000-0000-000000000000")
    def test_hlsm_auto_enabled_with_cnl_lowercase_true(self, _mock_sub, mock_update, mock_lro, mock_ensure):
        """CNL flag value 'true' (lowercase) should also trigger auto-HLSM."""
        instance = self._build_instance(cnl_flag="true")
        mock_update.return_value = instance
        mock_lro.return_value = lambda x: instance
        client = mock.Mock()
        client.get.return_value = instance

        aks_enable_addons(self.cmd, client, "rg", "cluster", "monitoring")

        mock_ensure.assert_called_once()
        _, kwargs = mock_ensure.call_args
        self.assertTrue(kwargs.get("enable_high_log_scale_mode"))

    @mock.patch("azure.cli.command_modules.acs.custom.ensure_container_insights_for_monitoring")
    @mock.patch("azure.cli.command_modules.acs.custom.LongRunningOperation")
    @mock.patch("azure.cli.command_modules.acs.custom._update_addons")
    @mock.patch("azure.cli.command_modules.acs.custom.get_subscription_id", return_value="00000000-0000-0000-0000-000000000000")
    def test_hlsm_not_auto_enabled_when_cnl_false(self, _mock_sub, mock_update, mock_lro, mock_ensure):
        """When CNL flag is 'false', HLSM should not auto-enable."""
        instance = self._build_instance(cnl_flag="false")
        mock_update.return_value = instance
        mock_lro.return_value = lambda x: instance
        client = mock.Mock()
        client.get.return_value = instance

        aks_enable_addons(self.cmd, client, "rg", "cluster", "monitoring")

        mock_ensure.assert_called_once()
        _, kwargs = mock_ensure.call_args
        self.assertIsNone(kwargs.get("enable_high_log_scale_mode"))


class AksAgentpoolAddManagedGPUTest(unittest.TestCase):
    def setUp(self):
        self.cli = MockCLI()
        self.cmd = MockCmd(self.cli)

    @mock.patch("azure.cli.command_modules.acs.agentpool_decorator.cf_agent_pools")
    @mock.patch("azure.cli.command_modules.acs.agentpool_decorator.sdk_no_wait")
    def test_aks_agentpool_add_managed_gpu(self, mock_sdk_no_wait, mock_cf_agent_pools):
        mock_cf_agent_pools.return_value.list.return_value = []
        client = mock.Mock()
        for no_wait in (False, True):
            with self.subTest(no_wait=no_wait):
                mock_sdk_no_wait.reset_mock()
                result = aks_agentpool_add(
                    self.cmd,
                    client,
                    resource_group_name="rg",
                    cluster_name="cluster",
                    nodepool_name="gpunp",
                    node_vm_size="Standard_NC6s_v3",
                    enable_managed_gpu=True,
                    no_wait=no_wait,
                )

                self.assertIs(result, mock_sdk_no_wait.return_value)
                mock_sdk_no_wait.assert_called_once()
                args = mock_sdk_no_wait.call_args.args
                self.assertEqual(
                    args[:5], (no_wait, client.begin_create_or_update, "rg", "cluster", "gpunp")
                )
                self.assertEqual(
                    args[5].as_dict()["properties"]["gpuProfile"],
                    {"driver": "Install", "nvidia": {"managementMode": "Managed"}},
                )


class AksAgentpoolUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.cli = MockCLI()
        self.cmd = MockCmd(self.cli)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)

    @mock.patch("azure.cli.command_modules.acs.custom.sdk_no_wait")
    def test_aks_agentpool_upgrade_sets_max_unavailable(self, mock_sdk_no_wait):
        """Test that max_unavailable is set on upgrade_settings during agentpool upgrade."""
        AgentPoolUpgradeSettings = self.cmd.get_models(
            "AgentPoolUpgradeSettings",
            resource_type=ResourceType.MGMT_CONTAINERSERVICE,
            operation_group="managed_clusters",
        )
        instance = mock.Mock()
        instance.orchestrator_version = "1.32.0"
        instance.provisioning_state = "Succeeded"
        instance.upgrade_settings = AgentPoolUpgradeSettings()

        client = mock.Mock()
        client.get.return_value = instance

        aks_agentpool_upgrade(
            self.cmd,
            client,
            resource_group_name="rg",
            cluster_name="cluster",
            nodepool_name="nodepool1",
            kubernetes_version="1.33.0",
            max_unavailable="5",
            yes=True,
        )

        self.assertEqual(instance.upgrade_settings.max_unavailable, "5")
        mock_sdk_no_wait.assert_called_once()


class AksAgentpoolRollbackTest(unittest.TestCase):
    def setUp(self):
        self.cli = MockCLI()
        self.cmd = MockCmd(self.cli)

    def test_aks_agentpool_get_rollback_versions_returns_recently_used_versions(self):
        versions = [
            mock.Mock(
                orchestrator_version="1.32.1",
                node_image_version="AKSUbuntu-2204gen2containerd-202605.12.0",
                timestamp=datetime.datetime(2026, 5, 1),
            )
        ]
        upgrade_profile = mock.Mock(recently_used_versions=versions)
        client = mock.Mock()
        client.get_upgrade_profile.return_value = upgrade_profile

        result = aks_agentpool_get_rollback_versions(self.cmd, client, "rg", "cluster", "nodepool1")

        self.assertEqual(result, versions)
        client.get_upgrade_profile.assert_called_once_with("rg", "cluster", "nodepool1")

    @mock.patch("azure.cli.command_modules.acs._client_factory.cf_managed_clusters")
    @mock.patch("azure.cli.command_modules.acs.custom.sdk_no_wait")
    def test_aks_agentpool_rollback_uses_most_recent_version(self, mock_sdk_no_wait, mock_cf_managed_clusters):
        older_version = mock.Mock(
            orchestrator_version="1.31.9",
            node_image_version="AKSUbuntu-2204gen2containerd-202604.10.0",
            timestamp=datetime.datetime(2026, 4, 1),
        )
        most_recent_version = mock.Mock(
            orchestrator_version="1.32.1",
            node_image_version="AKSUbuntu-2204gen2containerd-202605.12.0",
            timestamp=datetime.datetime(2026, 5, 1),
        )
        upgrade_profile = mock.Mock(recently_used_versions=[older_version, most_recent_version])
        agentpool = mock.Mock()
        client = mock.Mock()
        client.get_upgrade_profile.return_value = upgrade_profile
        client.get.return_value = agentpool
        mock_cf_managed_clusters.return_value.get.return_value = mock.Mock(auto_upgrade_profile=None)
        mock_sdk_no_wait.return_value = "rollback-result"

        result = aks_agentpool_rollback(
            self.cmd,
            client,
            resource_group_name="rg",
            cluster_name="cluster",
            nodepool_name="nodepool1",
            aks_custom_headers="Header=Value",
            if_match="etag",
            no_wait=True,
        )

        self.assertEqual(result, "rollback-result")
        self.assertEqual(agentpool.orchestrator_version, "1.32.1")
        self.assertEqual(agentpool.node_image_version, "AKSUbuntu-2204gen2containerd-202605.12.0")
        mock_sdk_no_wait.assert_called_once()
        args, kwargs = mock_sdk_no_wait.call_args
        self.assertEqual(
            args[:6],
            (True, client.begin_create_or_update, "rg", "cluster", "nodepool1", agentpool),
        )
        self.assertEqual(kwargs["headers"], {"Header": "Value"})
        self.assertEqual(kwargs["etag"], "etag")

    @mock.patch("azure.cli.command_modules.acs._client_factory.cf_managed_clusters")
    @mock.patch("azure.cli.command_modules.acs.custom.sdk_no_wait")
    def test_aks_agentpool_rollback_raises_when_no_recent_versions(self, mock_sdk_no_wait, mock_cf_managed_clusters):
        upgrade_profile = mock.Mock(recently_used_versions=[])
        client = mock.Mock()
        client.get_upgrade_profile.return_value = upgrade_profile
        mock_cf_managed_clusters.return_value.get.return_value = mock.Mock(auto_upgrade_profile=None)

        with self.assertRaises(CLIError):
            aks_agentpool_rollback(self.cmd, client, "rg", "cluster", "nodepool1")

        mock_sdk_no_wait.assert_not_called()

    @mock.patch("azure.cli.command_modules.acs._client_factory.cf_managed_clusters")
    @mock.patch("azure.cli.command_modules.acs.custom.sdk_no_wait")
    def test_aks_agentpool_rollback_warns_node_image_only_for_node_os_channel(
        self, mock_sdk_no_wait, mock_cf_managed_clusters
    ):
        rollback_version = mock.Mock(
            orchestrator_version="1.34.8",
            node_image_version="AKSUbuntu-2204gen2containerd-202607.20.0",
            timestamp=datetime.datetime(2026, 8, 5),
        )
        client = mock.Mock()
        client.get_upgrade_profile.return_value = mock.Mock(recently_used_versions=[rollback_version])
        client.get.return_value = mock.Mock()
        mock_cf_managed_clusters.return_value.get.return_value = mock.Mock(
            auto_upgrade_profile=mock.Mock(
                upgrade_channel=mock.Mock(value="none"),
                node_os_upgrade_channel=mock.Mock(value="NodeImage"),
            )
        )

        with mock.patch("azure.cli.command_modules.acs.custom.logger.warning") as mock_warning:
            aks_agentpool_rollback(self.cmd, client, "rg", "cluster", "nodepool1")

        mock_warning.assert_called_once()
        warning = mock_warning.call_args.args[0]
        self.assertIn("The orchestrator version rollback will proceed", warning)
        self.assertIn("the node image rollback will not succeed", warning)
        self.assertNotIn("Rollback will not succeed until auto-upgrade is disabled", warning)
        mock_sdk_no_wait.assert_called_once()

    @mock.patch("azure.cli.command_modules.acs._client_factory.cf_managed_clusters")
    @mock.patch("azure.cli.command_modules.acs.custom.sdk_no_wait")
    def test_aks_agentpool_rollback_prioritizes_upgrade_channel_warning(
        self, mock_sdk_no_wait, mock_cf_managed_clusters
    ):
        rollback_version = mock.Mock(
            orchestrator_version="1.34.8",
            node_image_version="AKSUbuntu-2204gen2containerd-202607.20.0",
            timestamp=datetime.datetime(2026, 8, 5),
        )
        client = mock.Mock()
        client.get_upgrade_profile.return_value = mock.Mock(recently_used_versions=[rollback_version])
        client.get.return_value = mock.Mock()
        mock_cf_managed_clusters.return_value.get.return_value = mock.Mock(
            auto_upgrade_profile=mock.Mock(
                upgrade_channel=mock.Mock(value="stable"),
                node_os_upgrade_channel=mock.Mock(value="NodeImage"),
            )
        )

        with mock.patch("azure.cli.command_modules.acs.custom.logger.warning") as mock_warning:
            aks_agentpool_rollback(self.cmd, client, "rg", "cluster", "nodepool1")

        mock_warning.assert_called_once()
        warning = mock_warning.call_args.args[0]
        self.assertIn("Rollback will not succeed until auto-upgrade is disabled", warning)
        self.assertNotIn("nodeOSUpgradeChannel", warning)
        self.assertNotIn("The orchestrator version rollback will proceed", warning)
        mock_sdk_no_wait.assert_called_once()


class DcrTableReadinessRetryTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch(
            "azure.cli.command_modules.acs.addonconfiguration.time.sleep",
            return_value=None,
        )
        self.addCleanup(patcher.stop)
        self.mock_sleep = patcher.start()
        self.resources = mock.Mock()

    def test_succeeds_without_retry(self):
        result = _create_or_update_dcr_with_table_readiness_retry(
            self.resources, "dcr-id", "2022-06-01", {"properties": {}}
        )

        self.assertIs(result, self.resources.begin_create_or_update_by_id.return_value)
        self.resources.begin_create_or_update_by_id.assert_called_once_with(
            "dcr-id", "2022-06-01", {"properties": {}}
        )
        self.mock_sleep.assert_not_called()

    def test_retries_invalid_output_table_with_delay(self):
        expected = mock.Mock()
        self.resources.begin_create_or_update_by_id.side_effect = [
            CLIError("invalidoutputtable: output table is not ready"),
            CLIError("INVALIDOUTPUTTABLE: output table is not ready"),
            expected,
        ]

        result = _create_or_update_dcr_with_table_readiness_retry(
            self.resources, "dcr-id", "2022-06-01", {"properties": {}}
        )

        self.assertIs(result, expected)
        self.assertEqual(self.resources.begin_create_or_update_by_id.call_count, 3)
        self.assertEqual(self.mock_sleep.call_count, 2)

    def test_raises_after_readiness_retry_limit(self):
        from azure.cli.command_modules.acs.addonconfiguration import (
            _DCR_TABLE_READINESS_MAX_RETRIES,
        )

        self.resources.begin_create_or_update_by_id.side_effect = CLIError(
            "InvalidOutputTable: output table is not ready"
        )

        with self.assertRaisesRegex(CLIError, "InvalidOutputTable"):
            _create_or_update_dcr_with_table_readiness_retry(
                self.resources, "dcr-id", "2022-06-01", {"properties": {}}
            )

        self.assertEqual(
            self.resources.begin_create_or_update_by_id.call_count,
            _DCR_TABLE_READINESS_MAX_RETRIES + 1,
        )
        self.assertEqual(
            self.mock_sleep.call_count,
            _DCR_TABLE_READINESS_MAX_RETRIES,
        )

    def test_other_errors_keep_three_attempt_limit(self):
        self.resources.begin_create_or_update_by_id.side_effect = CLIError(
            "unrelated failure"
        )

        with self.assertRaisesRegex(CLIError, "unrelated failure"):
            _create_or_update_dcr_with_table_readiness_retry(
                self.resources, "dcr-id", "2022-06-01", {"properties": {}}
            )

        self.assertEqual(self.resources.begin_create_or_update_by_id.call_count, 3)
        self.mock_sleep.assert_not_called()


class TestWarnOnLegacyMonitoringAuth(unittest.TestCase):
    def _warn_mock(self):
        return mock.patch("azure.cli.command_modules.acs.addonconfiguration.logger.warning")

    def test_warns_for_explicit_false_with_monitoring_addon(self):
        with self._warn_mock() as warn:
            warn_on_legacy_monitoring_auth(False, "monitoring")
        warn.assert_called_once()
        self.assertIn("legacy shared key authentication", warn.call_args[0][0])

    def test_warns_when_monitoring_is_one_of_several_addons(self):
        with self._warn_mock() as warn:
            warn_on_legacy_monitoring_auth(False, "monitoring,virtual-node")
        warn.assert_called_once()

    def test_no_warning_when_msi_auth_is_true(self):
        with self._warn_mock() as warn:
            warn_on_legacy_monitoring_auth(True, "monitoring")
        warn.assert_not_called()

    def test_no_warning_when_msi_auth_is_not_specified(self):
        with self._warn_mock() as warn:
            warn_on_legacy_monitoring_auth(None, "monitoring")
        warn.assert_not_called()

    def test_no_warning_without_monitoring_addon(self):
        with self._warn_mock() as warn:
            warn_on_legacy_monitoring_auth(False, "virtual-node")
        warn.assert_not_called()

    def test_no_warning_without_addons(self):
        with self._warn_mock() as warn:
            warn_on_legacy_monitoring_auth(False, None)
        warn.assert_not_called()

    def test_silent_for_addon_names_that_merely_contain_monitoring(self):
        # A substring check would misfire on these, so the list is matched token by token.
        for addons in ("monitoring-preview", "notmonitoring"):
            with self._warn_mock() as warn:
                warn_on_legacy_monitoring_auth(False, addons)
            warn.assert_not_called()

    def test_tolerates_whitespace_and_casing_in_the_addon_list(self):
        with self._warn_mock() as warn:
            warn_on_legacy_monitoring_auth(False, " azure-policy , Monitoring ")
        warn.assert_called_once()


class TestMonitoringValidatorRegistration(unittest.TestCase):
    """The monitoring cross-flag validators must stay wired to the commands.

    These validators inspect the whole namespace, so the CLI runs them for every invocation as
    long as each is attached to at least one argument of the command -- it does not matter which
    one. Nothing else asserts that they are still attached, and detaching one would silently drop
    every cross-flag check it performs, leaving combinations such as
    --enable-prometheus-metrics-scraping without --enable-azure-monitor-logs, or duplicate
    OpenTelemetry HTTP/gRPC ports, accepted and then ignored.
    """

    def _arguments(self, command_name):
        import argparse

        from azure.cli.command_modules.acs import ContainerServiceCommandsLoader
        from azure.cli.core.mock import DummyCli

        class _Invocation:
            def __init__(self, command_string):
                self.data = {"command_string": command_string}
                self.parser = argparse.ArgumentParser()

        cli_ctx = DummyCli()
        cli_ctx.invocation = _Invocation(command_name)
        loader = ContainerServiceCommandsLoader(cli_ctx)
        loader.load_command_table(command_name.split())
        loader.command_table[command_name].load_arguments()
        loader.load_arguments(command_name)
        return {
            dest: arg.settings
            for dest, arg in loader.argument_registry.arguments.get(command_name, {}).items()
        }

    def test_validator_is_attached_to_create_and_update(self):
        for command_name, validator_name in (
            ("aks create", "validate_container_insights_settings_for_create"),
            ("aks update", "validate_container_insights_settings_for_update"),
            ("aks create", "validate_azure_monitor_and_opentelemetry_for_create"),
            ("aks update", "validate_azure_monitor_and_opentelemetry_for_update"),
        ):
            arguments = self._arguments(command_name)
            attached = [
                dest
                for dest, settings in arguments.items()
                if getattr(settings.get("validator"), "__name__", "") == validator_name
            ]
            self.assertTrue(
                attached,
                "{} has no argument carrying {}, so its cross-flag validation never "
                "runs.".format(command_name, validator_name),
            )

    def test_container_insights_flags_are_registered_on_create_and_update(self):
        # The validators read these off the namespace, so they can only reject bad combinations
        # while they remain registered on the command.
        for command_name in ("aks create", "aks update"):
            arguments = self._arguments(command_name)
            for dest in (
                "enable_prometheus_metrics_scraping",
                "disable_prometheus_metrics_scraping",
                "syslog_port",
                "opentelemetry_metrics_port_http",
                "opentelemetry_metrics_port_grpc",
                "opentelemetry_logs_traces_port_http",
                "opentelemetry_logs_traces_port_grpc",
            ):
                self.assertIn(dest, arguments, command_name)


class AKSDisableAddonsMonitoringTestCase(unittest.TestCase):
    """`az aks disable-addons -a monitoring` must behave like --disable-azure-monitor-logs."""

    def setUp(self):
        self.cli = MockCLI()
        self.cmd = MockCmd(self.cli)
        self.models = AKSManagedClusterModels(self.cmd, ResourceType.MGMT_CONTAINERSERVICE)

    def _instance(self, otlp_logs_traces=True):
        app_monitoring = self.models.ManagedClusterAzureMonitorProfileAppMonitoring()
        if otlp_logs_traces:
            app_monitoring.open_telemetry_logs_and_traces = (
                self.models.ManagedClusterAzureMonitorProfileAppMonitoringOpenTelemetryLogsAndTraces(
                    enabled=True, http_port=4320, grpc_port=4319
                )
            )
        return self.models.ManagedCluster(
            location="test_location",
            addon_profiles={
                CONST_MONITORING_ADDON_NAME: self.models.ManagedClusterAddonProfile(
                    enabled=True,
                    config={
                        CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "test_workspace",
                        CONST_MONITORING_USING_AAD_MSI_AUTH: "true",
                    },
                )
            },
            azure_monitor_profile=self.models.ManagedClusterAzureMonitorProfile(
                container_insights=self.models.ManagedClusterAzureMonitorProfileContainerInsights(
                    enabled=True,
                    log_analytics_workspace_resource_id="test_workspace",
                    syslog_port=2832,
                    disable_prometheus_metrics_scraping=True,
                    container_network_logs=CONST_CONTAINER_NETWORK_LOGS_ENABLED,
                ),
                app_monitoring=app_monitoring,
            ),
        )

    def _run(self, instance, addons="monitoring", answer=True, yes=False):
        """Drive aks_disable_addons, recording prompts and cleanups in the order they happen."""
        order = []
        # Recorded on self as well, so assertions still see it when the call raises.
        self.last_order = order
        client = mock.MagicMock()
        client.get.return_value = instance

        def ask(msg, default=None):
            order.append("prompt")
            self.assertIn("OpenTelemetry logs and traces", msg)
            return answer

        def cleanup(*args, **kwargs):
            order.append("dcra_cleanup")

        def put(no_wait, put_func, rg, name, mc, **kwargs):
            order.append("put")
            return mc

        with mock.patch(
            "azure.cli.command_modules.acs.custom.get_subscription_id",
            return_value="test_sub_id",
        ), mock.patch(
            "azure.cli.command_modules.acs.custom.prompt_y_n", side_effect=ask
        ), mock.patch(
            "azure.cli.command_modules.acs.custom.ensure_container_insights_for_monitoring",
            side_effect=cleanup,
        ), mock.patch(
            "azure.cli.command_modules.acs.custom.sdk_no_wait", side_effect=put
        ):
            result = aks_disable_addons(
                self.cmd, client, "test_rg", "test_name", addons, yes=yes
            )
        return order, result

    def _assert_container_insights_reset(self, instance):
        container_insights = instance.azure_monitor_profile.container_insights
        self.assertFalse(container_insights.enabled)
        self.assertEqual(
            container_insights.syslog_port, CONST_CONTAINER_INSIGHTS_DEFAULT_SYSLOG_PORT
        )
        self.assertFalse(container_insights.disable_prometheus_metrics_scraping)
        self.assertEqual(
            container_insights.container_network_logs, CONST_CONTAINER_NETWORK_LOGS_DISABLED
        )

    def test_declining_the_prompt_aborts_before_any_cleanup(self):
        instance = self._instance()
        order, result = self._run(instance, answer=False)

        # The prompt has to come first, and declining must leave the cluster completely untouched.
        self.assertEqual(order, ["prompt"])
        self.assertIsNone(result)
        self.assertTrue(instance.azure_monitor_profile.container_insights.enabled)
        self.assertEqual(instance.azure_monitor_profile.container_insights.syslog_port, 2832)
        self.assertTrue(
            instance.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces.enabled
        )

    def test_accepting_the_prompt_resets_settings_and_disables_opentelemetry(self):
        instance = self._instance()
        order, _ = self._run(instance)

        self.assertEqual(order, ["prompt", "dcra_cleanup", "put"])
        self._assert_container_insights_reset(instance)
        open_telemetry = (
            instance.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces
        )
        self.assertFalse(open_telemetry.enabled)
        self.assertIsNone(open_telemetry.http_port)
        self.assertIsNone(open_telemetry.grpc_port)

    def test_yes_skips_the_prompt(self):
        instance = self._instance()
        order, _ = self._run(instance, yes=True)

        self.assertEqual(order, ["dcra_cleanup", "put"])
        self._assert_container_insights_reset(instance)

    def test_settings_are_reset_even_without_opentelemetry(self):
        instance = self._instance(otlp_logs_traces=False)
        order, _ = self._run(instance)

        # Nothing to warn about, but a later --enable-azure-monitor-logs must still start clean.
        self.assertEqual(order, ["dcra_cleanup", "put"])
        self._assert_container_insights_reset(instance)

    def test_monitoring_is_recognised_alongside_other_addons(self):
        instance = self._instance()
        order, _ = self._run(
            instance,
            addons="kube-dashboard,monitoring",
        )

        self.assertEqual(order, ["prompt", "dcra_cleanup", "put"])
        self._assert_container_insights_reset(instance)

    def test_disabling_another_addon_leaves_monitoring_untouched(self):
        instance = self._instance()
        order, _ = self._run(instance, addons="kube-dashboard")

        self.assertEqual(order, ["put"])
        container_insights = instance.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(container_insights.syslog_port, 2832)
        self.assertTrue(
            instance.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces.enabled
        )

    def test_unknown_addon_rejected_before_any_cleanup(self):
        instance = self._instance()
        with self.assertRaises(CLIError) as cm:
            self._run(instance, addons="bogus-addon,monitoring")

        self.assertIn("Invalid addon name: bogus-addon", str(cm.exception))
        self._assert_nothing_happened(instance)

    def test_not_installed_addon_rejected_before_any_cleanup(self):
        # The reported case: azure-policy is not installed, so _update_addons raises -- but only
        # after the monitoring DCRA has been deleted, and the raise then skips the cluster PUT.
        # Monitoring would be left enabled with its association gone.
        instance = self._instance()
        with self.assertRaises(CLIError) as cm:
            self._run(instance, addons="azure-policy,monitoring")

        self.assertIn("is not installed", str(cm.exception))
        self._assert_nothing_happened(instance)

    def test_validation_runs_before_cleanup_regardless_of_addon_order(self):
        instance = self._instance()
        with self.assertRaises(CLIError):
            self._run(instance, addons="monitoring,azure-policy")

        self._assert_nothing_happened(instance)

    def test_addon_names_with_surrounding_whitespace_are_rejected_before_cleanup(self):
        """Whitespace must be parsed the same way everywhere, or cleanup outruns validation.

        _update_addons splits on ',' without stripping, so ' monitoring' is not a known addon and
        it raises. Anything here that stripped first would decide monitoring is being disabled,
        delete the association, and only then hit that raise -- which skips the cluster PUT and
        leaves monitoring enabled with nothing to collect into.
        """
        for addons in (" monitoring", "monitoring, kube-dashboard", "monitoring ,kube-dashboard"):
            with self.subTest(addons=addons):
                instance = self._instance()
                with self.assertRaises(CLIError) as cm:
                    self._run(instance, addons=addons)

                self.assertIn("Invalid addon name", str(cm.exception))
                self._assert_nothing_happened(instance)

    def test_installed_addon_alongside_monitoring_proceeds(self):
        instance = self._instance()
        instance.addon_profiles[CONST_AZURE_POLICY_ADDON_NAME] = (
            self.models.ManagedClusterAddonProfile(enabled=True)
        )
        order, _ = self._run(instance, addons="azure-policy,monitoring")

        self.assertEqual(order, ["prompt", "dcra_cleanup", "put"])
        self._assert_container_insights_reset(instance)

    def test_installed_addon_matched_case_insensitively(self):
        # _update_addons normalises existing profile keys case-insensitively, so the pre-flight
        # check must too, or a differently-cased profile key would be rejected as not installed.
        instance = self._instance()
        instance.addon_profiles["AzurePolicy"] = (
            self.models.ManagedClusterAddonProfile(enabled=True)
        )
        order, _ = self._run(instance, addons="azure-policy")

        self.assertEqual(order, ["put"])

    def _assert_nothing_happened(self, instance):
        """No prompt, no DCRA cleanup, no PUT, and the cluster payload left fully intact."""
        self.assertEqual(self.last_order, [])
        container_insights = instance.azure_monitor_profile.container_insights
        self.assertTrue(container_insights.enabled)
        self.assertEqual(container_insights.syslog_port, 2832)
        self.assertTrue(container_insights.disable_prometheus_metrics_scraping)
        self.assertEqual(
            container_insights.container_network_logs, CONST_CONTAINER_NETWORK_LOGS_ENABLED
        )
        self.assertTrue(
            instance.azure_monitor_profile.app_monitoring.open_telemetry_logs_and_traces.enabled
        )
        self.assertTrue(instance.addon_profiles[CONST_MONITORING_ADDON_NAME].enabled)


class TestResolveDcrSettingsFromExisting(unittest.TestCase):
    """Settings the caller did not supply are carried over from the DCR that already exists."""

    # The supported custom log configuration schema: interval, namespaceFilteringMode, namespaces,
    # enableContainerLogV2 and streams.
    CUSTOM_SETTINGS = {
        "interval": "5m",
        "namespaceFilteringMode": "Include",
        "namespaces": ["kube-system"],
        "enableContainerLogV2": True,
        "streams": ["Microsoft-Perf", "Microsoft-ContainerLogV2"],
    }

    def _dcr(self, syslog=False, streams=None, settings=None):
        data_sources = {
            "extensions": [
                {
                    "name": "ContainerInsightsExtension",
                    "extensionName": "ContainerInsights",
                    "streams": streams or ["Microsoft-ContainerInsights-Group-Default"],
                    "extensionSettings": (
                        {"dataCollectionSettings": settings} if settings else {}
                    ),
                }
            ]
        }
        if syslog:
            data_sources["syslog"] = [{"streams": ["Microsoft-Syslog"]}]
        return {"properties": {"dataSources": data_sources}}

    def test_syslog_inherited_when_not_specified(self):
        enable_syslog, _, _ = _resolve_dcr_settings_from_existing(
            self._dcr(syslog=True), None, None, None
        )
        self.assertTrue(enable_syslog)

    def test_syslog_absent_when_existing_dcr_has_none(self):
        enable_syslog, _, _ = _resolve_dcr_settings_from_existing(
            self._dcr(syslog=False), None, None, None
        )
        self.assertFalse(enable_syslog)

    def test_explicit_syslog_wins_over_existing(self):
        # Explicitly turning syslog off must not be overridden by the existing DCR having it.
        enable_syslog, _, _ = _resolve_dcr_settings_from_existing(
            self._dcr(syslog=True), False, None, None
        )
        self.assertFalse(enable_syslog)

    def test_high_log_scale_mode_inherited_from_streams(self):
        _, _, high_scale = _resolve_dcr_settings_from_existing(
            self._dcr(streams=["Microsoft-ContainerLogV2-HighScale"]), None, None, None
        )
        self.assertTrue(high_scale)

        _, _, high_scale = _resolve_dcr_settings_from_existing(
            self._dcr(streams=["Microsoft-ContainerLogV2"]), None, None, None
        )
        self.assertFalse(high_scale)

    def test_explicit_high_log_scale_mode_wins_over_existing(self):
        _, _, high_scale = _resolve_dcr_settings_from_existing(
            self._dcr(streams=["Microsoft-ContainerLogV2-HighScale"]), None, None, False
        )
        self.assertFalse(high_scale)

    def test_custom_settings_inherited_whole(self):
        _, settings, _ = _resolve_dcr_settings_from_existing(
            self._dcr(settings=self.CUSTOM_SETTINGS), None, None, None
        )
        self.assertEqual(settings, self.CUSTOM_SETTINGS)

    def test_supplied_settings_file_suppresses_inheritance(self):
        # An explicit --data-collection-settings replaces the stored settings outright.
        _, settings, _ = _resolve_dcr_settings_from_existing(
            self._dcr(settings=self.CUSTOM_SETTINGS), None, "/path/to/settings.json", None
        )
        self.assertIsNone(settings)

    def test_reconfiguring_syslog_preserves_everything_else(self):
        # The reported case: 'az aks update --enable-syslog' on a cluster using high log scale mode
        # and custom settings must not rebuild the DCR without them.
        enable_syslog, settings, high_scale = _resolve_dcr_settings_from_existing(
            self._dcr(
                syslog=False,
                streams=["Microsoft-ContainerLogV2-HighScale"],
                settings=self.CUSTOM_SETTINGS,
            ),
            True,
            None,
            None,
        )
        self.assertTrue(enable_syslog)
        self.assertTrue(high_scale)
        self.assertEqual(settings, self.CUSTOM_SETTINGS)

    def test_reconfiguring_settings_preserves_syslog(self):
        # The converse: a standalone --data-collection-settings must not drop existing syslog.
        enable_syslog, settings, _ = _resolve_dcr_settings_from_existing(
            self._dcr(syslog=True), None, "/path/to/settings.json", None
        )
        self.assertTrue(enable_syslog)
        self.assertIsNone(settings)

    def test_missing_or_empty_dcr_is_safe(self):
        for existing in (None, {}, {"properties": {}}, {"properties": {"dataSources": {}}}):
            with self.subTest(existing=existing):
                enable_syslog, settings, high_scale = _resolve_dcr_settings_from_existing(
                    existing, None, None, None
                )
                self.assertFalse(enable_syslog)
                self.assertIsNone(settings)
                self.assertFalse(high_scale)

    def test_non_container_insights_extension_ignored(self):
        existing = {
            "properties": {
                "dataSources": {
                    "extensions": [
                        {
                            "extensionName": "SomethingElse",
                            "streams": ["Microsoft-ContainerLogV2-HighScale"],
                            "extensionSettings": {
                                "dataCollectionSettings": {"interval": "9m"}
                            },
                        }
                    ]
                }
            }
        }
        _, settings, high_scale = _resolve_dcr_settings_from_existing(existing, None, None, None)
        self.assertIsNone(settings)
        self.assertFalse(high_scale)


class TestEnsureContainerInsightsDcrInheritance(unittest.TestCase):
    """The DCR body that is actually written carries over settings the caller did not supply.

    _resolve_dcr_settings_from_existing is unit tested above; these drive the real
    ensure_container_insights_for_monitoring so that the merge staying wired into the DCR
    rebuild is covered too.
    """

    WORKSPACE_ID = (
        "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg"
        "/providers/Microsoft.OperationalInsights/workspaces/ws"
    )
    CUSTOM_SETTINGS = {
        "interval": "5m",
        "namespaceFilteringMode": "Include",
        "namespaces": ["kube-system"],
        "enableContainerLogV2": True,
        "streams": ["Microsoft-Perf", "Microsoft-ContainerLogV2-HighScale"],
    }

    def _existing_dcr(self, syslog=False, streams=None, settings=None, tags=None):
        extension = {
            "name": "ContainerInsightsExtension",
            "extensionName": "ContainerInsights",
            "streams": streams or ["Microsoft-ContainerInsights-Group-Default"],
            "extensionSettings": (
                {"dataCollectionSettings": settings} if settings else {}
            ),
        }
        data_sources = {"extensions": [extension]}
        if syslog:
            data_sources["syslog"] = [{"streams": ["Microsoft-Syslog"]}]
        dcr = {"properties": {"dataSources": data_sources}}
        if tags is not None:
            dcr["tags"] = tags
        return dcr

    def _run(self, existing_dcr, **kwargs):
        """Drive the real function and return the DCR body it wrote."""
        from azure.cli.command_modules.acs.addonconfiguration import (
            ensure_container_insights_for_monitoring,
        )
        from azure.cli.command_modules.acs._consts import (
            CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID,
        )

        cmd = mock.Mock()
        cmd.cli_ctx.cloud.endpoints.resource_manager = "https://management.azure.com"
        addon = mock.Mock(
            enabled=True,
            config={CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: self.WORKSPACE_ID},
        )

        def fake_send_raw_request(cli_ctx, method, url, **_):
            resp = mock.Mock()
            if "dataCollectionRules" in url:
                if existing_dcr is None:
                    raise CLIError("ResourceNotFound: no such DCR")
                resp.text = json.dumps(existing_dcr)
            elif "/locations?" in url:
                resp.text = json.dumps(
                    {"value": [{"displayName": "East US", "name": "eastus"}]}
                )
            else:
                raise AssertionError("unexpected request to " + url)
            return resp

        resources = mock.Mock()
        resources.get_by_id.return_value = mock.Mock(location="East US")

        base = "azure.cli.command_modules.acs.addonconfiguration."
        with mock.patch(base + "send_raw_request", side_effect=fake_send_raw_request), \
                mock.patch(base + "get_resources_client", return_value=resources), \
                mock.patch(
                    base + "create_data_collection_endpoint", return_value="dce-id"
                ) as mock_dce, \
                mock.patch(
                    base + "_create_or_update_dcr_with_table_readiness_retry"
                ) as mock_put:
            call_kwargs = {
                "remove_monitoring": False,
                "aad_route": True,
                "create_dcr": True,
                "create_dcra": False,
                "enable_syslog": None,
                "data_collection_settings": None,
                "enable_high_log_scale_mode": None,
                "preserve_existing_dcr_settings": True,
            }
            call_kwargs.update(kwargs)
            ensure_container_insights_for_monitoring(
                cmd, addon, "sub-id", "rg", "cluster", "eastus", **call_kwargs
            )

        self.assertEqual(mock_put.call_count, 1)
        self.mock_dce = mock_dce
        return mock_put.call_args[0][3]

    @staticmethod
    def _ci_extension(body):
        extensions = body["properties"]["dataSources"]["extensions"]
        return next(e for e in extensions if e["extensionName"] == "ContainerInsights")

    def test_syslog_and_high_scale_and_settings_all_inherited(self):
        body = self._run(
            self._existing_dcr(
                syslog=True,
                streams=["Microsoft-ContainerLogV2-HighScale"],
                settings=self.CUSTOM_SETTINGS,
            )
        )

        # syslog survives even though it was not supplied on the command line
        self.assertIn("syslog", body["properties"]["dataSources"])
        extension = self._ci_extension(body)
        # so do the custom data collection settings, with the high scale streams intact
        self.assertEqual(
            extension["extensionSettings"]["dataCollectionSettings"],
            self.CUSTOM_SETTINGS,
        )
        self.assertIn("Microsoft-ContainerLogV2-HighScale", extension["streams"])
        # and high log scale mode still provisions its ingestion DCE
        self.mock_dce.assert_called_once()
        self.assertEqual(body["properties"]["dataCollectionEndpointId"], "dce-id")

    def test_high_scale_streams_normalised_when_high_scale_turned_off(self):
        body = self._run(
            self._existing_dcr(
                streams=["Microsoft-ContainerLogV2-HighScale"],
                settings=self.CUSTOM_SETTINGS,
            ),
            enable_high_log_scale_mode=False,
        )

        extension = self._ci_extension(body)
        streams = extension["extensionSettings"]["dataCollectionSettings"]["streams"]
        self.assertIn("Microsoft-ContainerLogV2", streams)
        self.assertNotIn("Microsoft-ContainerLogV2-HighScale", streams)
        self.assertNotIn("Microsoft-ContainerLogV2-HighScale", extension["streams"])
        self.mock_dce.assert_not_called()
        self.assertIsNone(body["properties"]["dataCollectionEndpointId"])

    def test_explicit_flags_win_over_existing(self):
        body = self._run(
            self._existing_dcr(syslog=True, streams=["Microsoft-ContainerLogV2-HighScale"]),
            enable_syslog=False,
            enable_high_log_scale_mode=False,
        )

        self.assertNotIn("syslog", body["properties"]["dataSources"])
        self.assertNotIn(
            "Microsoft-ContainerLogV2-HighScale", self._ci_extension(body)["streams"]
        )

    def test_enabling_syslog_keeps_existing_high_scale_and_settings(self):
        body = self._run(
            self._existing_dcr(
                streams=["Microsoft-ContainerLogV2-HighScale"],
                settings=self.CUSTOM_SETTINGS,
            ),
            enable_syslog=True,
        )

        self.assertIn("syslog", body["properties"]["dataSources"])
        extension = self._ci_extension(body)
        self.assertEqual(
            extension["extensionSettings"]["dataCollectionSettings"],
            self.CUSTOM_SETTINGS,
        )
        self.assertEqual(body["properties"]["dataCollectionEndpointId"], "dce-id")

    def test_supplied_settings_win_over_existing(self):
        supplied = {"enableContainerLogV2": True, "streams": ["Microsoft-Perf"]}
        with mock.patch(
            "azure.cli.command_modules.acs.addonconfiguration._get_data_collection_settings",
            return_value=dict(supplied),
        ):
            body = self._run(
                self._existing_dcr(settings=self.CUSTOM_SETTINGS),
                data_collection_settings="settings.json",
                enable_high_log_scale_mode=False,
            )

        extension = self._ci_extension(body)
        self.assertEqual(
            extension["extensionSettings"]["dataCollectionSettings"], supplied
        )

    def test_tags_are_preserved(self):
        body = self._run(self._existing_dcr(tags={"team": "monitoring"}))

        self.assertEqual(body["tags"], {"team": "monitoring"})

    def test_fresh_cluster_uses_defaults(self):
        body = self._run(None)

        self.assertNotIn("syslog", body["properties"]["dataSources"])
        extension = self._ci_extension(body)
        self.assertEqual(
            extension["extensionSettings"]["dataCollectionSettings"],
            {"enableContainerLogV2": True},
        )
        self.assertEqual(extension["streams"], ["Microsoft-ContainerInsights-Group-Default"])
        self.mock_dce.assert_not_called()
        self.assertEqual(body["tags"], {})

    def test_module_level_stream_list_is_not_mutated(self):
        """High log scale mode rewrites the stream list in place, so it must rewrite a copy."""
        from azure.cli.command_modules.acs import addonconfiguration

        streams = ["Microsoft-ContainerLog", "Microsoft-ContainerLogV2", "Microsoft-Perf"]
        with mock.patch.object(
            addonconfiguration, "ContainerInsightsStreams", streams
        ):
            self._run(self._existing_dcr(streams=["Microsoft-ContainerLogV2-HighScale"]))
            # the in-place rewrite to the high scale stream must not leak into the global
            self.assertEqual(
                streams,
                ["Microsoft-ContainerLog", "Microsoft-ContainerLogV2", "Microsoft-Perf"],
            )

    def test_fresh_onboarding_ignores_leftover_dcr(self):
        """Disabling monitoring leaves the DCR behind; re-enabling must not inherit from it."""
        body = self._run(
            self._existing_dcr(
                syslog=True,
                streams=["Microsoft-ContainerLogV2-HighScale"],
                settings=self.CUSTOM_SETTINGS,
                tags={"team": "monitoring"},
            ),
            preserve_existing_dcr_settings=False,
        )

        self.assertNotIn("syslog", body["properties"]["dataSources"])
        extension = self._ci_extension(body)
        self.assertEqual(
            extension["extensionSettings"]["dataCollectionSettings"],
            {"enableContainerLogV2": True},
        )
        self.assertEqual(extension["streams"], ["Microsoft-ContainerInsights-Group-Default"])
        self.mock_dce.assert_not_called()
        self.assertIsNone(body["properties"]["dataCollectionEndpointId"])
        # customer-added tags are resource metadata, not collection settings, so they still survive
        self.assertEqual(body["tags"], {"team": "monitoring"})

    def test_fresh_onboarding_still_applies_supplied_settings(self):
        body = self._run(
            self._existing_dcr(streams=["Microsoft-ContainerLogV2-HighScale"]),
            preserve_existing_dcr_settings=False,
            enable_syslog=True,
        )

        self.assertIn("syslog", body["properties"]["dataSources"])
        self.assertNotIn(
            "Microsoft-ContainerLogV2-HighScale", self._ci_extension(body)["streams"]
        )


class TestAddMonitoringRoleAssignment(unittest.TestCase):
    """Cover add_monitoring_role_assignment, whose body was previously only ever mocked.

    The 'Monitoring Metrics Publisher' grant is only needed when the monitoring addon
    authenticates with a service principal or the addon's own MSI. When it authenticates
    with AAD/managed identity (useAADAuth) no role assignment is required at all.
    """

    ROLE = "Monitoring Metrics Publisher"
    CLUSTER_ID = "/subscriptions/1234/resourceGroups/rg/providers/Microsoft.ContainerService/managedClusters/c"

    def _cluster(self, client_id="msi", addon_identity=None, use_aad_auth="true", config=True):
        addon = mock.MagicMock()
        addon.identity = addon_identity
        if config:
            addon.config = {CONST_MONITORING_LOG_ANALYTICS_WORKSPACE_RESOURCE_ID: "/ws"}
            if use_aad_auth is not None:
                addon.config[CONST_MONITORING_USING_AAD_MSI_AUTH] = use_aad_auth
        else:
            addon.config = None
        result = mock.MagicMock()
        result.addon_profiles = {CONST_MONITORING_ADDON_NAME: addon}
        result.service_principal_profile.client_id = client_id
        return result

    def _run(self, result):
        with mock.patch(
            "azure.cli.command_modules.acs.addonconfiguration.add_role_assignment",
            return_value=True,
        ) as add_role, mock.patch(
            "azure.cli.command_modules.acs.addonconfiguration.logger"
        ) as log:
            add_monitoring_role_assignment(result, self.CLUSTER_ID, mock.MagicMock())
        self.warnings = " ".join(str(c) for c in log.warning.call_args_list)
        return add_role

    def assertNoMissingIdentityWarning(self):
        # the user-visible symptom of the bug: a spurious warning on a correctly
        # configured AAD-auth cluster
        self.assertNotIn("Could not find service principal", self.warnings)

    def test_msi_auth_cluster_skips_role_assignment(self):
        # An MSI cluster onboarded through the Azure Monitor profile reports useAADAuth=true
        # and carries the literal "msi" sentinel as its service principal client id.
        add_role = self._run(self._cluster(client_id="msi", addon_identity=None))
        add_role.assert_not_called()
        self.assertNoMissingIdentityWarning()

    def test_msi_auth_skips_role_assignment_even_when_addon_identity_present(self):
        # Clusters migrated from legacy auth can retain the addon identity. useAADAuth still
        # wins, so no unnecessary RBAC grant may be issued against it.
        addon_identity = mock.MagicMock()
        addon_identity.object_id = "addon-msi-object-id"
        add_role = self._run(self._cluster(client_id="msi", addon_identity=addon_identity))
        add_role.assert_not_called()
        self.assertNoMissingIdentityWarning()

    def test_use_aad_auth_false_is_not_treated_as_enabled(self):
        # The config value is the *string* "false"; a bare truthiness check would wrongly
        # treat it as AAD auth and skip a role assignment that is genuinely required.
        addon_identity = mock.MagicMock()
        addon_identity.object_id = "addon-msi-object-id"
        add_role = self._run(
            self._cluster(client_id="msi", addon_identity=addon_identity, use_aad_auth="false")
        )
        add_role.assert_called_once()
        self.assertEqual(add_role.call_args[0][1], self.ROLE)
        self.assertEqual(add_role.call_args[0][2], "addon-msi-object-id")
        self.assertFalse(add_role.call_args[0][3])  # is_service_principal

    def test_use_aad_auth_is_case_insensitive(self):
        addon_identity = mock.MagicMock()
        addon_identity.object_id = "addon-msi-object-id"
        add_role = self._run(
            self._cluster(client_id="msi", addon_identity=addon_identity, use_aad_auth="True")
        )
        add_role.assert_not_called()

    def test_service_principal_cluster_gets_role_assignment(self):
        add_role = self._run(self._cluster(client_id="sp-client-id", use_aad_auth="false"))
        add_role.assert_called_once()
        self.assertEqual(add_role.call_args[0][2], "sp-client-id")
        self.assertTrue(add_role.call_args[0][3])  # is_service_principal

    def test_missing_addon_profiles_does_not_raise(self):
        # A cluster onboarded purely through the Azure Monitor profile may come back with no
        # addon profiles at all; indexing into None used to raise TypeError.
        result = mock.MagicMock()
        result.addon_profiles = None
        result.service_principal_profile.client_id = "msi"
        add_role = self._run(result)
        add_role.assert_not_called()

    def test_missing_addon_config_does_not_raise(self):
        add_role = self._run(self._cluster(client_id="msi", config=False))
        add_role.assert_not_called()


class TestCreateDataCollectionEndpointNetworkAccess(unittest.TestCase):
    """The ingestion DCE must not have its network configuration reopened by an unrelated update.

    create_data_collection_endpoint is a create_or_update, and is_ampls is derived purely from
    whether --ampls-resource-id was supplied on the current command. Since that flag is only
    passed on the command that links the scope, every later reconfiguration of an onboarded
    cluster ('az aks update --enable-syslog', for example) arrives with is_ampls False. Without
    the read-back below that would flip an existing private endpoint to publicNetworkAccess
    Enabled, silently exposing it.
    """

    DCE_ID = (
        "/subscriptions/sub-id/resourceGroups/rg"
        "/providers/Microsoft.Insights/dataCollectionEndpoints/MSCI-ingest-eastus-cluster"
    )

    def _run(self, existing_access, is_ampls=False):
        """Drive the real function and return (written body, GET mock)."""
        cmd = mock.Mock()
        cmd.cli_ctx.cloud.endpoints.resource_manager = "https://management.azure.com"

        def fake_send_raw_request(cli_ctx, method, url, **_):
            self.assertEqual(method, "GET")
            self.assertIn("dataCollectionEndpoints", url)
            if existing_access is None:
                raise CLIError("ResourceNotFound: no such DCE")
            resp = mock.Mock()
            resp.text = json.dumps(
                {"properties": {"networkAcls": {"publicNetworkAccess": existing_access}}}
            )
            return resp

        resources = mock.Mock()
        base = "azure.cli.command_modules.acs.addonconfiguration."
        with mock.patch(
            base + "send_raw_request", side_effect=fake_send_raw_request
        ) as mock_get, mock.patch(base + "get_resources_client", return_value=resources):
            returned_id = create_data_collection_endpoint(
                cmd, "sub-id", "rg", "eastus", "MSCI-ingest-eastus-cluster", is_ampls
            )

        self.assertEqual(returned_id, self.DCE_ID)
        resources.begin_create_or_update_by_id.assert_called_once()
        body = resources.begin_create_or_update_by_id.call_args[0][2]
        return body, mock_get

    @staticmethod
    def _access(body):
        return body["properties"]["networkAcls"]["publicNetworkAccess"]

    def test_existing_private_endpoint_is_not_reopened(self):
        # the regression: a syslog-only update must leave an AMPLS endpoint private
        body, _ = self._run("Disabled", is_ampls=False)
        self.assertEqual(self._access(body), "Disabled")

    def test_existing_public_endpoint_stays_public(self):
        body, _ = self._run("Enabled", is_ampls=False)
        self.assertEqual(self._access(body), "Enabled")

    def test_missing_endpoint_defaults_to_public(self):
        # first onboarding without AMPLS: nothing to preserve, keep the documented default
        body, _ = self._run(None, is_ampls=False)
        self.assertEqual(self._access(body), "Enabled")

    def test_unrecognised_access_value_is_preserved_verbatim(self):
        body, _ = self._run("SecuredByPerimeter", is_ampls=False)
        self.assertEqual(self._access(body), "SecuredByPerimeter")

    def test_ampls_forces_private_without_reading_the_existing_endpoint(self):
        # an explicit --ampls-resource-id is the one case that may change the configuration
        body, mock_get = self._run("Enabled", is_ampls=True)
        self.assertEqual(self._access(body), "Disabled")
        mock_get.assert_not_called()

    def test_location_and_kind_are_unchanged(self):
        body, _ = self._run("Disabled", is_ampls=False)
        self.assertEqual(body["location"], "eastus")
        self.assertEqual(body["kind"], "Linux")


if __name__ == "__main__":
    unittest.main()
