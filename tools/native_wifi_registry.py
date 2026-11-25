"""Restore stock native Wi-Fi network-component registration without changing existing values."""


def child(hive, node, name):
    try:
        return hive.node_get_child(node, name)
    except RuntimeError:
        return 0


def descend(hive, path, create=False):
    node = hive.root()
    for name in path.split('/'):
        found = child(hive, node, name)
        node = found or (hive.node_add_child(node, name) if create else 0)
        if not node:
            raise ValueError('Missing registry path: ' + path)
    return node


def values(hive, node):
    return {hive.value_key(value): hive.value_value(value) for value in hive.node_values(node)}


def registry_values(hive):
    result = {}

    def visit(node, path):
        for name, value in values(hive, node).items():
            result[path, name] = value
        for sub in hive.node_children(node):
            visit(sub, path + '/' + hive.node_name(sub))

    visit(hive.root(), '')
    return result


def clone(source, src, target, dst):
    target.node_set_values(dst, [{'key': name, 't': kind, 'value': data}
                               for name, (kind, data) in values(source, src).items()])
    for sub in source.node_children(src):
        clone(source, sub, target, target.node_add_child(dst, source.node_name(sub)))


def restore_native_wifi(target, source):
    before = registry_values(target)
    network_path = 'ControlSet001/Control/Network'
    network = descend(source, network_path)
    restored = []
    setup2_restored = []
    found_native = False
    for category in source.node_children(network):
        for component in source.node_children(category):
            ndi = child(source, component, 'Ndi')
            service = values(source, ndi).get('Service') if ndi else None
            if not service or service[0] != 1:
                continue
            name = service[1].decode('utf-16le').rstrip('\0').casefold()
            if name not in ('nativewifip', 'ndisuio'):
                continue
            info = values(source, component)
            if name == 'nativewifip':
                expected = 'ms_nativewifip\0'.encode('utf-16le')
                if info.get('ComponentId') != (1, expected):
                    raise ValueError('Unexpected stock NativeWifiP component identity')
                found_native = True
            path = network_path + '/' + source.node_name(category)
            parent = descend(target, path, True)
            instance = source.node_name(component)
            if not child(target, parent, instance):
                clone(source, component, target, target.node_add_child(parent, instance))
                restored.append(path + '/' + instance)
            if name == 'nativewifip':
                setup2_path = 'ControlSet001/Control/NetworkSetup2/Filters'
                src_filter = descend(source, setup2_path + '/' + instance)
                dst_filters = descend(target, setup2_path, True)
                if not child(target, dst_filters, instance):
                    clone(source, src_filter, target, target.node_add_child(dst_filters, instance))
                    setup2_restored.append(setup2_path + '/' + instance)
    if not found_native:
        raise ValueError('Stock SYSTEM has no NativeWifiP network component')
    services = descend(target, 'ControlSet001/Services')
    source_services = descend(source, 'ControlSet001/Services')
    added_services = []
    for name in ('NativeWifiP', 'Ndisuio', 'WinHttpAutoProxySvc'):
        if child(target, services, name):
            continue
        node = child(source, source_services, name)
        if not node:
            raise ValueError('Missing stock dependency service: ' + name)
        clone(source, node, target, target.node_add_child(services, name))
        added_services.append(name)
    after = registry_values(target)
    if any(after.get(key) != value for key, value in before.items()):
        raise ValueError('Native Wi-Fi registration changed an existing registry value')
    return {'networkComponentsRestored': restored, 'networkSetup2FiltersRestored': setup2_restored,
            'dependencyServicesAdded': added_services,
            'existingRegistryValuesUnchanged': True,
            'registryValuesAdded': len(after) - len(before)}
