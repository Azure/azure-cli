# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------


def transform_ip_addresses(result):
    from collections import OrderedDict
    transformed = []
    for r in result:
        network = r['virtualMachine']['network']
        public = network.get('publicIpAddresses')
        public_ip_addresses = ','.join([p['ipAddress'] for p in public if p['ipAddress']]) if public else None
        private = network.get('privateIpAddresses')
        private_ip_addresses = ','.join(private) if private else None
        entry = OrderedDict([('virtualMachine', r['virtualMachine']['name']),
                             ('publicIPAddresses', public_ip_addresses),
                             ('privateIPAddresses', private_ip_addresses)])
        transformed.append(entry)

    return transformed


def transform_vm(vm):
    from collections import OrderedDict
    result = OrderedDict([('name', vm['name']),
                          ('resourceGroup', vm['resourceGroup']),
                          ('powerState', vm.get('powerState')),
                          ('publicIps', vm.get('publicIps')),
                          ('fqdns', vm.get('fqdns')),
                          ('location', vm['location'])])
    if 'zones' in vm:
        result['zones'] = ','.join(vm['zones']) if vm['zones'] else ''
    return result


def transform_vm_create_output(result):
    from azure.mgmt.core.tools import parse_resource_id
    from collections import OrderedDict
    try:
        resource_group = result.get('resource_group', None) or parse_resource_id(result['id'])['resource_group']
        output = OrderedDict([('id', result['id']),
                              ('resourceGroup', resource_group),
                              ('powerState', result.get('powerState', '')),
                              ('publicIpAddress', result.get('publicIps', '')),
                              ('fqdns', result.get('fqdns', '')),
                              ('privateIpAddress', result.get('privateIps', '')),
                              ('macAddress', result.get('macAddresses', '')),
                              ('location', result.get('location', ''))])
        if result.get('identity', None):
            output['identity'] = result['identity']
        if 'zones' in result:  # output 'zones' column even the property value is None
            output['zones'] = result['zones'][0] if result['zones'] else ''
        return output
    except AttributeError:
        from msrest.pipeline import ClientRawResponse
        return None if isinstance(result, ClientRawResponse) else result


def transform_vm_list(vm_list):
    return [transform_vm(v) for v in vm_list]


# flattern out important fields (single member arrays) to be displayed in the table output
def transform_sku_for_table_output(skus):
    from collections import OrderedDict
    result = []
    for k in skus:
        order_dict = OrderedDict()
        order_dict['resourceType'] = k['resourceType']
        location_info = k.get('locationInfo') or []
        locations = k.get('locations') or []
        if not locations and location_info and location_info[0].get('location'):
            locations = [location_info[0]['location']]
        order_dict['locations'] = str(locations) if len(locations) > 1 else next(iter(locations), None)
        order_dict['name'] = k['name']
        if location_info:
            order_dict['zones'] = ','.join(sorted(location_info[0].get('zones') or []))
        else:
            order_dict['zones'] = 'None'
        if k.get('restrictions'):
            reasons = []
            for x in k['restrictions']:
                reason = x.get('reasonCode') or 'None'
                restriction_type = x.get('type')
                if restriction_type:
                    reason += ', type: ' + restriction_type
                info = x.get('restrictionInfo') or {}
                restricted_locations = info.get('locations')
                if not restricted_locations and restriction_type == 'Location' and location_info and \
                        location_info[0].get('extendedLocations'):
                    restricted_locations = x.get('values')
                if restricted_locations:
                    reason += ', locations: ' + ','.join(restricted_locations)
                if info.get('zones'):
                    reason += ', zones: ' + ','.join(info['zones'])
                reasons.append(reason)
            order_dict['restrictions'] = str(reasons) if len(reasons) > 1 else reasons[0]
        else:
            order_dict['restrictions'] = 'None'
        for k2 in order_dict:
            order_dict[k2] = order_dict[k2] if order_dict[k2] is not None else 'None'
        result.append(order_dict)
    return result


transform_extension_show_table_output = '{Name:name, ProvisioningState:provisioningState, Publisher:publisher, ' \
                                        'Version:typeHandlerVersion, AutoUpgradeMinorVersion:autoUpgradeMinorVersion}'


transform_disk_create_table_output = '{Name:name, ResourceGroup:resourceGroup, Location:location, Zones: ' \
                                     '(!zones && \' \') || join(` `, zones), Sku:sku.name, OsType:osType, ' \
                                     'SizeGb:diskSizeGb, ProvisioningState:provisioningState}'


transform_disk_show_table_output = '{Name:name, ResourceGroup:resourceGroup, Location:location, Zones: ' \
                                   '(!zones && \' \') || join(` `, zones), Sku:sku.name, OsType:osType, ' \
                                   'SizeGb:diskSizeGB, ProvisioningState:provisioningState}'


def get_vmss_table_output_transformer(loader, for_list=True):
    transform = '{Name:name, ResourceGroup:resourceGroup, Location:location, $zone$Capacity:sku.capacity, ' \
                'Overprovision:overprovision, UpgradePolicy:upgradePolicy.mode}'
    transform = transform.replace('$zone$', 'Zones: (!zones && \' \') || join(\' \', zones), '
                                  if loader.supported_api_version(min_api='2017-03-30') else ' ')
    return transform if not for_list else '[].' + transform


transform_vmss_list_with_zones_table_output = '[].{Name:name, ResourceGroup:resourceGroup, Location:location, ' \
                                              'Zones: (!zones && \' \') || join(\' \', zones), ' \
                                              'Capacity:sku.capacity, Overprovision:overprovision, ' \
                                              'UpgradePolicy:upgradePolicy.mode}'

transform_vmss_list_without_zones_table_output = '[].{Name:name, ResourceGroup:resourceGroup, Location:location, ' \
                                                 'Capacity:sku.capacity, Overprovision:overprovision, ' \
                                                 'UpgradePolicy:upgradePolicy.mode}'


def transform_vm_encryption_show_table_output(result):
    from collections import OrderedDict
    if result.get("status", []):
        status_dict = result["status"][0]
        return OrderedDict([("status", status_dict.get("displayStatus", "N/A")),
                            ("message", status_dict.get("message", "N/A"))])
    return result


def transform_log_analytics_query_output(result):
    from collections import OrderedDict
    tables_output = []

    def _transform_query_output(table):
        name = table.name
        rows = table.rows
        column_names = table.columns
        table_output = []
        for row in rows:
            item = OrderedDict()
            item['TableName'] = name
            for index, value in enumerate(row):
                item[column_names[index]] = str(value)
            table_output.append(item)
        return table_output

    for table in result.tables:
        table_output = _transform_query_output(table)
        tables_output.extend(table_output)

    return tables_output
