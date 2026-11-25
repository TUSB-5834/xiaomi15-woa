"""Build native ARM64 WinPE certificate, catalog, and WLAN status helpers."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import uuid
import datetime

ROOT = Path(__file__).resolve().parent.parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--signed', type=Path, required=True)
    parser.add_argument('--overlay', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--stock-catalog', type=Path, help='Verified stock WLAN catalog directory')
    args = parser.parse_args()
    output = args.output.resolve()
    output.relative_to(ROOT / 'artifacts')
    output.mkdir(parents=True, exist_ok=False)
    signed = args.signed.resolve(strict=True)
    receipt = json.loads((signed / 'verification.json').read_text())
    certificate = signed / 'dada-test.cer'
    if not receipt['catalogSignatureVerified'] or sha(certificate) != receipt['certificateSha256']:
        raise ValueError('Require the verified public test certificate')
    (output / 'diag_bootstrap_cert.h').write_text(
        'static const unsigned char DADA_DIAG_PUBLIC_CERT[] = {\n' +
        ','.join('0x%02x' % b for b in certificate.read_bytes()) + '\n};\n')
    current = datetime.datetime.now(datetime.timezone.utc)
    (output / 'dada_test_time.h').write_text('#define DADA_PE_BUILD_TIME {' +
        ','.join(str(n) for n in (current.year, current.month, 0, current.day,
                                 current.hour, current.minute, current.second, 0)) + '}\n')
    stock = None
    if args.stock_catalog:
        stock = json.loads((args.stock_catalog / 'verification.json').read_text())
        if not stock['signatureIntegrityVerified'] or not stock['catalogMembershipVerified']:
            raise ValueError('Require a verified original Microsoft catalog')
        if sha(args.stock_catalog / stock['catalogFile']) != stock['catalogSha256']:
            raise ValueError('Stock catalog changed')
        header = ('#define DADA_STOCK_CATALOG_PATH L"X:\\\\DadaWlan\\\\catalogs\\\\dada-stock-wlan-26100.cat"\n'
                  '#define DADA_STOCK_CATALOG_NAME L"dada-stock-wlan-26100.cat"\n'
                  'static const struct {const WCHAR *path; BYTE digest[32];} DADA_STOCK_MEMBERS[] = {\n')
        for name, info in stock['members'].items():
            if name not in ['WifiCx.sys', 'nwifi.sys']:
                raise ValueError('Unexpected stock WLAN member')
            header += ('{L"X:\\\\Windows\\\\System32\\\\drivers\\\\' + name + '",{'+
                       ','.join('0x%02x' % b for b in bytes.fromhex(info['authenticodeSha256'])) + '}},\n')
        (output / 'stock_catalog.h').write_text(header + '};\n')
    kit = Path('/mnt/d/Windows Kits/10')
    sdk = ROOT / 'environment/windows-driver-kit/sdk/c/Include/10.0.26100.0'
    clang, linker = '/usr/bin/clang-18', '/usr/bin/lld-link-18'
    builtin = subprocess.check_output([clang, '-print-resource-dir'], text=True).strip() + '/include'
    common = [clang, '--target=aarch64-windows-msvc', '-ivfsoverlay', str(args.overlay.resolve(strict=True)),
              '-std=c17', '-Os', '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-fno-builtin',
              '-nostdinc', '-fno-stack-protector', '-D_ARM64_=1', '-D_WIN64=1',
              '-DUNICODE', '-D_UNICODE', '-D_WIN32_WINNT=0x0a00',
              '-I', str(output), '-isystem', builtin, '-isystem', str(sdk / 'shared'),
              '-isystem', str(sdk / 'um'), '-isystem', str(kit / 'Include/10.0.26100.0/km/crt')]
    source = ROOT / 'sources/woa-oneplus-ace5-pro/src'
    outputs, commands = {}, []
    def run(argv):
        result = subprocess.run(argv, capture_output=True, text=True)
        commands.append({'argv': argv, 'returncode': result.returncode,
                         'output': result.stdout + result.stderr})
        (output / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    # Native import archives for documented system-DLL exports; no SDK runtime
    # library or Microsoft code is copied into these freestanding executables.
    for name, symbols in {
            'kernel32': ['ExitProcess', 'GetStdHandle', 'WriteFile', 'ReadFile', 'FlushFileBuffers',
                         'GetWindowsDirectoryW', 'CreateFileW', 'CloseHandle', 'GetLastError',
                         'DeviceIoControl', 'GetFileSizeEx', 'FindFirstVolumeW', 'FindNextVolumeW',
                         'FindVolumeClose', 'GetVolumeInformationW', 'Sleep', 'GetCommandLineW'],
            'advapi32': ['RegOpenKeyExW', 'RegCloseKey', 'RegCreateKeyExW', 'RegSetValueExW'],
            'ntdll': ['NtLoadDriver', 'RtlAdjustPrivilege', 'NtQuerySystemInformation'],
            'crypt32': ['CertCreateCertificateContext', 'CertOpenStore', 'CertAddCertificateContextToStore',
                        'CertCloseStore', 'CertFreeCertificateContext'],
            'wintrust': ['WinVerifyTrust', 'CryptCATAdminAcquireContext2', 'CryptCATAdminCalcHashFromFileHandle2',
                         'CryptCATAdminAddCatalog', 'CryptCATAdminReleaseCatalogContext', 'CryptCATAdminReleaseContext']}.items():
        if name == 'kernel32':
            symbols += ['GetSystemTime', 'SetSystemTime', 'SystemTimeToFileTime', 'CompareFileTime',
                        'CreateFileMappingW', 'MapViewOfFile', 'UnmapViewOfFile', 'GetEnvironmentVariableW',
                        'GetTickCount64', 'SetErrorMode', 'LoadLibraryExW', 'GetProcAddress', 'FreeLibrary']
        if name == 'advapi32':
            symbols += ['OpenSCManagerW', 'OpenServiceW', 'QueryServiceStatusEx', 'StartServiceW',
                        'CloseServiceHandle']
        definition = output / (name + '.def')
        definition.write_text('LIBRARY ' + name + '.dll\nEXPORTS\n' + '\n'.join(symbols) + '\n')
        run(['/usr/bin/llvm-dlltool-18', '-m', 'arm64', '-d', str(definition),
             '-l', str(output / (name + '.lib'))])
    layout = json.loads((ROOT / 'storage.layout.json').read_text())
    esp, disk = layout['esp'], layout['disk']
    config = ('#define EXPECTED_DISK_BYTES %dULL\n#define EXPECTED_ESP_START %dULL\n'
              '#define EXPECTED_ESP_BYTES %dULL\n' %
              (disk['bytes'], esp['startLba'] * disk['sectorBytes'], esp['bytes']))
    for name, guid in (('DISK_GUID', disk['uniqueGuid']), ('ESP_TYPE', esp['typeGuid']), ('ESP_GUID', esp['uniqueGuid'])):
        config += 'static const U8 EXPECTED_' + name + '[16]={' + ','.join(hex(b) for b in uuid.UUID(guid).bytes_le) + '};\n'
    (output / 'probe_config.h').write_text(config)
    units = [
            (ROOT / 'tools/wlan_pe_delay.c', 'DadaWlanDelay', ('kernel32',), [], 'mainCRTStartup'),
            (ROOT / 'tools/wlan_pe_service_start.c', 'DadaWlanServiceStart', ('kernel32', 'advapi32'), [], 'mainCRTStartup'),
            (ROOT / 'tools/wlan_pe_runtime_probe.c', 'DadaWlanRuntimeProbe', ('kernel32',), [], 'mainCRTStartup'),
            (source / 'dada-usb-power/diag_pe_bootstrap.c', 'DadaDiagBootstrap', ('kernel32', 'advapi32', 'crypt32'), [], 'mainCRTStartup'),
            (source / 'dada-wlan/collector.c', 'DadaWlanStatus', ('kernel32',), [], 'mainCRTStartup'),
            (source / 'dada-wlan/setup_trace.c', 'DadaWlanTraceSetup', ('kernel32', 'advapi32'), [], 'mainCRTStartup'),
            (ROOT / 'tools/pe_io_probe/probe.c', 'DadaESPPath', ('kernel32',), ['-DDADA_ESP_PATH_ONLY', '-DDADA_PROBE_REVISION=35'], 'MainCRTStartup')]
    if stock:
        units.append((source / 'dada-wlan/catalog_install.c', 'DadaWlanCatalogInstall',
                      ('kernel32', 'advapi32', 'wintrust'), [], 'mainCRTStartup'))
    for unit, name, libraries, extra, entry in units:
        obj, binary = output / (name + '.obj'), output / (name + '.exe')
        for argv in (common + extra + ['-c', str(unit), '-o', str(obj)],
                     [linker, str(obj), *(str(output / (lib + '.lib')) for lib in libraries),
                      '/machine:ARM64', '/entry:' + entry, '/subsystem:console', '/nodefaultlib',
                      '/dynamicbase', '/nxcompat', '/timestamp:0', '/out:' + str(binary)]):
            run(argv)
        outputs[name + '.exe'] = {'sha256': sha(binary), 'bytes': binary.stat().st_size, 'sourceSha256': sha(unit)}
    (output / 'verification.json').write_text(json.dumps({
        'outputs': outputs, 'publicCertificateSha256': sha(certificate),
        'stockCatalogSha256': stock['catalogSha256'] if stock else None,
        'privateKeyPackaged': False, 'hostCertificateStoreModified': False,
        'desktopGuardTestPassed': False, 'hardwareTested': False}, indent=2) + '\n')
    print(json.dumps(outputs, indent=2))


if __name__ == '__main__':
    main()
