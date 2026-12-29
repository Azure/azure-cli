# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import os
import tempfile
import unittest

from unittest import mock

from azure.mgmt.privatedns.models import (AaaaRecord, ARecord, CnameRecord, MxRecord, PtrRecord, RecordSet, SoaRecord,
                                          SrvRecord, TxtRecord)

CUSTOM = 'azure.cli.command_modules.privatedns.custom'


def _record_set(name, record_type, **records):
    record_set = RecordSet(ttl=3600, **records)
    record_set.name = name
    record_set.type = 'Microsoft.Network/privateDnsZones/' + record_type
    return record_set


class TestPrivateDnsZoneExport(unittest.TestCase):
    zone = 'example.com'

    def setUp(self):
        self.soa = _record_set('@', 'SOA', soa_record=SoaRecord(
            host='azureprivatedns.net', email='azureprivatedns-host.microsoft.com', serial_number=1,
            refresh_time=3600, retry_time=300, expire_time=2419200, minimum_ttl=10))

    def _export_and_import(self, record_sets):
        """ Export the record sets to a zone file, import that file, and return the lines of the file and the record
            sets that the import sends to the service.
        """
        from azure.cli.command_modules.privatedns.custom import export_zone, import_zone

        client = mock.MagicMock()
        client.record_sets.list_by_type.return_value = [self.soa]
        client.record_sets.list.return_value = [self.soa] + record_sets
        client.record_sets.get.return_value = self.soa

        with tempfile.TemporaryDirectory() as directory, \
                mock.patch(CUSTOM + '.get_mgmt_service_client', return_value=client), \
                mock.patch(CUSTOM + '.PrivateDNSZoneShow'):
            path = os.path.join(directory, 'zone.txt')
            export_zone(mock.MagicMock(), 'rg', self.zone, path)
            with open(path) as f:
                lines = [' '.join(line.split()) for line in f]
            import_zone(mock.MagicMock(), 'rg', self.zone, path)

        imported = {}
        for call in client.record_sets.create_or_update.call_args_list:
            _, _, record_type, name, record_set = call.args
            imported[(name, record_type)] = record_set
        return lines, imported

    def test_export_zone_writes_absolute_targets(self):
        targets = {
            'target.contoso.com': 'target.contoso.com.',
            'target.contoso.com.': 'target.contoso.com.',
            'target': 'target.',
            '.': '.',
        }
        for target, expected in targets.items():
            with self.subTest(target=target):
                lines, imported = self._export_and_import([
                    _record_set('mymx', 'MX', mx_records=[MxRecord(preference=10, exchange=target)]),
                    _record_set('myptr', 'PTR', ptr_records=[PtrRecord(ptrdname=target)]),
                    _record_set('mysrv', 'SRV', srv_records=[SrvRecord(priority=1, weight=2, port=3, target=target)]),
                ])
                self.assertIn('mymx 3600 IN MX 10 ' + expected, lines)
                self.assertIn('myptr 3600 IN PTR ' + expected, lines)
                self.assertIn('mysrv 3600 IN SRV 1 2 3 ' + expected, lines)

                self.assertEqual(imported[('mymx', 'mx')].mx_records[0].exchange, expected)
                self.assertEqual(imported[('myptr', 'ptr')].ptr_records[0].ptrdname, expected)
                self.assertEqual(imported[('mysrv', 'srv')].srv_records[0].target, expected)

    def test_export_zone_round_trip_keeps_all_record_types(self):
        def record_sets(dot):
            return [
                _record_set('mya', 'A', a_records=[ARecord(ipv4_address='10.0.0.1'), ARecord(ipv4_address='10.0.0.2')]),
                _record_set('myaaaa', 'AAAA', aaaa_records=[AaaaRecord(ipv6_address='2001:db8::1')]),
                _record_set('mycname', 'CNAME', cname_record=CnameRecord(cname='alias.contoso.com' + dot)),
                _record_set('mymx', 'MX', mx_records=[MxRecord(preference=10, exchange='mail1.contoso.com' + dot),
                                                      MxRecord(preference=20, exchange='mail2.contoso.com' + dot)]),
                _record_set('myptr', 'PTR', ptr_records=[PtrRecord(ptrdname='host.contoso.com' + dot)]),
                _record_set('mysrv', 'SRV', srv_records=[SrvRecord(priority=1, weight=2, port=3,
                                                                   target='srv.contoso.com' + dot)]),
                _record_set('mytxt', 'TXT', txt_records=[TxtRecord(value=['some text'])]),
            ]

        _, imported = self._export_and_import(record_sets(dot=''))
        imported.pop(('@', 'soa'))

        actual = {name: record_set.serialize() for (name, _), record_set in imported.items()}
        expected = {record_set.name: record_set.serialize() for record_set in record_sets(dot='.')}
        self.assertEqual(actual, expected)


if __name__ == '__main__':
    unittest.main()
