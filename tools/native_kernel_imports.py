"""Preserve the WDK's code, data and constant import ABI for native LLVM."""
from pathlib import Path
import struct


def kernel_import_types(library):
    data = Path(library).read_bytes()
    if not data.startswith(b'!<arch>\n'):
        raise ValueError('Not a COFF archive')
    offset = 8
    result = {}
    while offset < len(data):
        if offset + 60 > len(data) or data[offset + 58:offset + 60] != b'`\n':
            raise ValueError('Invalid COFF archive member')
        size = int(data[offset + 48:offset + 58])
        start = offset + 60
        end = start + size
        if size < 0 or end + (size % 2) > len(data):
            raise ValueError('Truncated COFF archive member')
        body = data[start:end]
        offset = end + (size % 2)
        if not body.startswith(b'\0\0\xff\xff'):
            continue
        if len(body) < 20:
            raise ValueError('Truncated COFF import header')
        _, _, version, machine, _, byte_count, _, flags = struct.unpack_from('<HHHHIIHH', body)
        # Bigobj COFF records share this signature but are not short imports.
        if version != 0:
            continue
        if byte_count != len(body) - 20:
            raise ValueError('Invalid COFF import payload length')
        fields = body[20:].split(b'\0')
        if len(fields) < 3 or not fields[0] or not fields[1]:
            raise ValueError('Invalid COFF import names')
        name, dll = (field.decode('ascii') for field in fields[:2])
        if dll.lower() != 'ntoskrnl.exe':
            continue
        kind = flags & 3
        if machine != 0xaa64 or kind == 3:
            raise ValueError('Require valid ARM64 kernel imports')
        if name in result and result[name] != kind:
            raise ValueError('Conflicting COFF import types: ' + name)
        result[name] = kind
    if not result:
        raise ValueError('No ARM64 kernel imports found')
    return result


def kernel_import_definition(export_names, reference_library):
    types = kernel_import_types(reference_library)
    # WDM declares this as an indirect external, rather than dllimport data.
    # CONSTANT aliases PsThreadType to its IAT slot; CODE emits a jump thunk
    # whose instructions would be dereferenced as a pointer and crash D0 entry.
    if types.get('PsThreadType') != 2:
        raise ValueError('Require the WDK PsThreadType CONSTANT import ABI')
    qualifiers = ('', ' DATA', ' CONSTANT')
    lines = [name + qualifiers[types.get(name, 0)] for name in export_names]
    return 'LIBRARY ntoskrnl.exe\nEXPORTS\n' + '\n'.join(lines) + '\n'
