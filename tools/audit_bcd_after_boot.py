"""Compare BCD logical elements in the dedicated Linux hivex runtime without exposing values."""
import argparse
import hashlib
import json
import re
from pathlib import Path

import hivex

parser = argparse.ArgumentParser()
parser.add_argument('--candidate', default='r10')
parser.add_argument('--ordinary-baseline', action='store_true')
parser.add_argument('--experiment', required=True)
args = parser.parse_args()
assert re.fullmatch(r'r\d+', args.candidate)
assert re.fullmatch(r'EXP-\d{8}-R\d+', args.experiment)
workspace = Path(__file__).resolve().parent.parent
candidate = workspace / 'artifacts' / ('dada-kernel-debug-' + args.candidate) / 'BCD'
after = workspace / 'backups' / args.experiment / 'BCD-after-boot.private'
expected = json.loads((candidate.parent / 'verification.json').read_text())['candidate_sha256']
if args.ordinary_baseline:
    candidate = workspace / 'artifacts/winpe-arm64-26100/media/EFI/Microsoft/Boot/BCD'
    expected = '18582af647e3d089ff560500fa90ac8bf3cd55ba56011ed9707647f73bfa6e6c'
candidate_sha = hashlib.sha256(candidate.read_bytes()).hexdigest()
assert candidate_sha == expected


def snapshot(path):
    hive = hivex.Hivex(str(path))
    result = {}
    objects = hive.node_get_child(hive.root(), 'Objects')
    assert objects, 'BCD Objects missing'
    for obj in hive.node_children(objects):
        elements = hive.node_get_child(obj, 'Elements')
        if not elements:
            continue
        for element in hive.node_children(elements):
            value = hive.node_get_value(element, 'Element')
            assert value, 'BCD element value missing'
            result[hive.node_name(obj), hive.node_name(element)] = hive.value_value(value)
    return result


before, current = snapshot(candidate), snapshot(after)
result = dict(candidate_sha256=candidate_sha, after_boot_sha256=hashlib.sha256(after.read_bytes()).hexdigest(),
              changed_elements=[dict(object=key[0], element=key[1]) for key in sorted(set(before) | set(current))
                                if before.get(key) != current.get(key)],
              logical_elements_equal=before == current)
destination = workspace / 'logs' / args.experiment / 'bcd-after-boot-audit.json'
assert not destination.exists(), 'Preserve previous audit'
destination.parent.mkdir(parents=True, exist_ok=True)
destination.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
