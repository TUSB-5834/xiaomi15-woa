"""Offline registry API for private files; no hive is mounted under host HKLM."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import hashlib
import os
import struct

ROOT = Path(__file__).resolve().parent.parent


class PrivateHive:
    def __init__(self, path, writable=False):
        self.path = Path(path).resolve(strict=True)
        relative = self.path.relative_to(ROOT)
        if relative.parts[0] not in ('artifacts', 'scratch'):
            raise ValueError('Only copied artifact/scratch hives are allowed')
        self.writable = writable
        self.key = None
        self.api = ctypes.WinDLL(str(Path(os.environ['SystemRoot']) / 'System32/offreg.dll'))
        handle = wintypes.HANDLE
        pointer = ctypes.POINTER
        dword = wintypes.DWORD
        wide = wintypes.LPCWSTR
        signatures = {
            'OROpenHive': [wide, pointer(handle)], 'ORCloseHive': [handle],
            'OROpenKey': [handle, wide, pointer(handle)], 'ORCloseKey': [handle],
            'ORCreateKey': [handle, wide, wintypes.LPWSTR, dword, ctypes.c_void_p, pointer(handle), pointer(dword)],
            'ORGetValue': [handle, wide, wide, pointer(dword), ctypes.c_void_p, pointer(dword)],
            'ORSetValue': [handle, wide, dword, ctypes.c_void_p, dword],
            'OREnumKey': [handle, dword, wintypes.LPWSTR, pointer(dword), wintypes.LPWSTR, pointer(dword), ctypes.c_void_p],
            'OREnumValue': [handle, dword, wintypes.LPWSTR, pointer(dword), pointer(dword), ctypes.c_void_p, pointer(dword)],
            'ORSaveHive': [handle, wide, dword, dword],
        }
        for name, args in signatures.items():
            function = getattr(self.api, name)
            function.argtypes = args
            function.restype = dword

    @staticmethod
    def checked(code, name):
        if code:
            raise OSError(code, name + ' failed for a private offline file')

    def __enter__(self):
        self.original_sha256 = hashlib.sha256(self.path.read_bytes()).hexdigest()
        handle = wintypes.HANDLE()
        self.checked(self.api.OROpenHive(str(self.path), ctypes.byref(handle)), 'OROpenHive')
        self.key = handle
        return self

    def __exit__(self, kind, value, traceback):
        self.checked(self.api.ORCloseHive(self.key), 'ORCloseHive')
        self.key = None
        if hashlib.sha256(self.path.read_bytes()).hexdigest() != self.original_sha256:
            raise RuntimeError('Original private input hive unexpectedly changed')

    def get_value(self, path, name):
        kind, size = wintypes.DWORD(), wintypes.DWORD()
        self.checked(self.api.ORGetValue(self.key, path, name, ctypes.byref(kind), None, ctypes.byref(size)), 'ORGetValue(size)')
        data = ctypes.create_string_buffer(max(1, size.value))
        self.checked(self.api.ORGetValue(self.key, path, name, ctypes.byref(kind), data, ctypes.byref(size)), 'ORGetValue')
        return kind.value, data.raw[:size.value]

    def get_dword(self, path, name):
        kind, data = self.get_value(path, name)
        if kind != 4 or len(data) != 4:
            raise ValueError('Expected an offline REG_DWORD')
        return struct.unpack('<I', data)[0]

    def set_value(self, path, name, kind, data):
        if not self.writable:
            raise PermissionError('This offline hive is read-only')
        handle, disposition = wintypes.HANDLE(), wintypes.DWORD()
        self.checked(self.api.ORCreateKey(self.key, path, None, 0, None, ctypes.byref(handle), ctypes.byref(disposition)), 'ORCreateKey')
        try:
            buffer = ctypes.create_string_buffer(data)
            self.checked(self.api.ORSetValue(handle, name, kind, buffer, len(data)), 'ORSetValue')
        finally:
            self.checked(self.api.ORCloseKey(handle), 'ORCloseKey')

    def save_new(self, path):
        if not self.writable:
            raise PermissionError('This offline hive is read-only')
        target = Path(path).resolve()
        if target.relative_to(ROOT).parts[0] not in ('artifacts', 'scratch') or target.exists():
            raise ValueError('Save requires a new private workspace file')
        self.checked(self.api.ORSaveHive(self.key, str(target), 10, 0), 'ORSaveHive')

    def snapshot(self):
        result = {}

        def visit(key, path):
            entries = {}
            index = 0
            while True:
                name = ctypes.create_unicode_buffer(32768)
                name_size, data_size, kind = wintypes.DWORD(len(name)), wintypes.DWORD(), wintypes.DWORD()
                code = self.api.OREnumValue(key, index, name, ctypes.byref(name_size), ctypes.byref(kind), None, ctypes.byref(data_size))
                if code == 259:
                    break
                if code not in (0, 234):
                    self.checked(code, 'OREnumValue(size)')
                data = ctypes.create_string_buffer(max(1, data_size.value))
                name_size.value = len(name)
                self.checked(self.api.OREnumValue(key, index, name, ctypes.byref(name_size), ctypes.byref(kind), data, ctypes.byref(data_size)), 'OREnumValue')
                entries[name.value] = {'type': kind.value, 'value': data.raw[:data_size.value].hex()}
                index += 1
            result[path] = entries
            index = 0
            while True:
                name = ctypes.create_unicode_buffer(32768)
                name_size = wintypes.DWORD(len(name))
                code = self.api.OREnumKey(key, index, name, ctypes.byref(name_size), None, None, None)
                if code == 259:
                    break
                self.checked(code, 'OREnumKey')
                child = wintypes.HANDLE()
                self.checked(self.api.OROpenKey(key, name.value, ctypes.byref(child)), 'OROpenKey')
                try:
                    visit(child, path + '\\' + name.value if path else name.value)
                finally:
                    self.checked(self.api.ORCloseKey(child), 'ORCloseKey')
                index += 1

        visit(self.key, '')
        return result
