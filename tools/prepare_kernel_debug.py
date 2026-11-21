"""Create an offline kernel-only EEM BCD with the dedicated Linux hivex runtime."""
import hashlib
import json
import secrets
import struct
from pathlib import Path

import hivex

workspace = Path(__file__).resolve().parent.parent
baseline = workspace / 'artifacts/winpe-arm64-26100/media/EFI/Microsoft/Boot/BCD'
output = workspace / 'artifacts/dada-kernel-debug-corrected-hivex'
if output.exists():
    raise SystemExit('Preserve existing candidate; choose a new experiment for changes')
assert hashlib.sha256(baseline.read_bytes()).hexdigest() == '18582af647e3d089ff560500fa90ac8bf3cd55ba56011ed9707647f73bfa6e6c'
output.mkdir()
hive = hivex.Hivex(str(baseline), write=True)
objects = hive.node_get_child(hive.root(), 'Objects')


def snapshot(h):
    result = {}
    for obj in h.node_children(h.node_get_child(h.root(), 'Objects')):
        for element in h.node_children(h.node_get_child(obj, 'Elements')):
            result[h.node_name(obj), h.node_name(element)] = h.value_value(h.node_get_value(element, 'Element'))
    return result


def set_element(guid, element, kind, data):
    obj = hive.node_get_child(objects, guid)
    assert obj, 'Expected BCD object missing'
    parent = hive.node_get_child(obj, 'Elements')
    node = hive.node_get_child(parent, element) or hive.node_add_child(parent, element)
    hive.node_set_value(node, dict(key='Element', t=kind, value=data))
    changes[guid, element] = (kind, data)


def base36(number):
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    result = ''
    while number:
        number, digit = divmod(number, 36)
        result = digits[digit] + result
    return result or '0'


before = snapshot(hive)
assert all(element != '16000010' for _, element in before), 'Baseline must have no early bootdebug'
changes = {}
debug = '{4636856e-540f-4170-a130-a84776f4c654}'
loader = '{7619dcc9-fafe-11d9-b411-000476eba25f}'
key = '.'.join(base36(secrets.randbits(64)) for _ in range(4))
set_element(debug, '15000011', 3, struct.pack('<Q', 3))  # NET debugger type
set_element(debug, '12000019', 1, '0\0'.encode('utf-16le'))  # First DBG2 entry
set_element(debug, '1500001a', 3, struct.pack('<Q', 0xA9FEFFFF))
set_element(debug, '1500001b', 3, struct.pack('<Q', 50005))
set_element(debug, '1200001d', 1, (key + '\0').encode('utf-16le'))
set_element(debug, '1600001c', 3, b'\0')  # DHCP off; native BCDEdit verified
set_element(loader, '260000a0', 3, b'\1')  # Kernel debugger enabled
hive.commit(str(output / 'BCD'))
after = snapshot(hivex.Hivex(str(output / 'BCD')))
assert set(after) == set(before) | set(changes)
assert all(after[k] == value for k, value in before.items() if k not in changes)
assert all(after[k] == value for k, value in changes.items())
assert all(element != '16000010' for _, element in after)
(output / 'connection.private.json').write_text(json.dumps(dict(port=50005, key=key), indent=2) + '\n')
receipt = dict(baseline_sha256=hashlib.sha256(baseline.read_bytes()).hexdigest(),
               candidate_sha256=hashlib.sha256((output / 'BCD').read_bytes()).hexdigest(),
               bootdebug='absent on all objects', kernel_debug=True, debugtype='NET', busparams='0',
               hostip='169.254.255.255', port=50005, dhcp=False,
               changed_elements=[dict(object=obj, element=element) for obj, element in changes],
               unchanged_elements_verified=True, hardware_result='not-tested')
(output / 'verification.json').write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt, indent=2))
