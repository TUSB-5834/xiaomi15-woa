/* SPDX-License-Identifier: GPL-3.0-or-later */
/*
 * dada-setup.exe — Native ARM64 Win32 installer, rollback, GPU/CPU/LUN utility
 * for Xiaomi 15 (dada / SM8750-AB) Windows 11 ARM64.
 *
 * Replaces all PowerShell (.ps1) installation, rollback, M3 toggle, CPU tuning,
 * and Android LUN hiding scripts with a single zero-dependency native Win32 binary.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wincrypt.h>
#include <setupapi.h>
#include <cfgmgr32.h>
#include <stdint.h>
#include <stddef.h>

/* ---- Minimal freestanding helpers (no external CRT DLL needed) ---- */
static void *mem_zero(void *dst, size_t n) {
    unsigned char *p = (unsigned char *)dst;
    while (n--) *p++ = 0;
    return dst;
}

static size_t wlen(const wchar_t *s) {
    size_t n = 0;
    while (s && s[n]) n++;
    return n;
}

static int wcmpi(const wchar_t *a, const wchar_t *b) {
    return CompareStringOrdinal(a, -1, b, -1, TRUE) - CSTR_EQUAL;
}

static void wcopy(wchar_t *dst, size_t cap, const wchar_t *src) {
    if (!cap) return;
    size_t i = 0;
    while (src && src[i] && i + 1 < cap) {
        dst[i] = src[i];
        i++;
    }
    dst[i] = 0;
}

static void wcat(wchar_t *dst, size_t cap, const wchar_t *src) {
    size_t n = wlen(dst);
    if (n < cap) wcopy(dst + n, cap - n, src);
}

static void wprint(const wchar_t *s) {
    HANDLE h = GetStdHandle(STD_OUTPUT_HANDLE);
    if (!h || h == INVALID_HANDLE_VALUE) return;
    DWORD written = 0;
    DWORD mode = 0;
    if (GetConsoleMode(h, &mode)) {
        WriteConsoleW(h, s, (DWORD)wlen(s), &written, NULL);
    } else {
        int need = WideCharToMultiByte(CP_UTF8, 0, s, -1, NULL, 0, NULL, NULL);
        if (need > 1) {
            char *buf = (char *)HeapAlloc(GetProcessHeap(), 0, (size_t)need);
            if (buf) {
                WideCharToMultiByte(CP_UTF8, 0, s, -1, buf, need, NULL, NULL);
                WriteFile(h, buf, (DWORD)(need - 1), &written, NULL);
                HeapFree(GetProcessHeap(), 0, buf);
            }
        }
    }
}

static void wprintln(const wchar_t *s) {
    wprint(s);
    wprint(L"\r\n");
}

static void wprint_u32(DWORD v) {
    wchar_t buf[32];
    int i = 0;
    if (v == 0) {
        wprint(L"0");
        return;
    }
    while (v && i < 30) {
        buf[i++] = (wchar_t)(L'0' + (v % 10));
        v /= 10;
    }
    for (int j = 0; j < i / 2; j++) {
        wchar_t t = buf[j];
        buf[j] = buf[i - 1 - j];
        buf[i - 1 - j] = t;
    }
    buf[i] = 0;
    wprint(buf);
}

static int parse_u32(const wchar_t *s, DWORD *out) {
    if (!s || !*s) return 0;
    DWORD base = 10;
    if (s[0] == L'0' && (s[1] == L'x' || s[1] == L'X')) {
        base = 16;
        s += 2;
    }
    DWORD val = 0;
    int any = 0;
    while (*s) {
        DWORD d;
        if (*s >= L'0' && *s <= L'9') d = (DWORD)(*s - L'0');
        else if (base == 16 && *s >= L'a' && *s <= L'f') d = (DWORD)(*s - L'a' + 10);
        else if (base == 16 && *s >= L'A' && *s <= L'F') d = (DWORD)(*s - L'A' + 10);
        else return 0;
        val = val * base + d;
        any = 1;
        s++;
    }
    if (!any) return 0;
    *out = val;
    return 1;
}

static int file_exists(const wchar_t *path) {
    DWORD attr = GetFileAttributesW(path);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

static int dir_exists(const wchar_t *path) {
    DWORD attr = GetFileAttributesW(path);
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY);
}

static void mkdir_p(const wchar_t *path) {
    wchar_t tmp[MAX_PATH];
    wcopy(tmp, MAX_PATH, path);
    for (wchar_t *p = tmp; *p; p++) {
        if (*p == L'\\' || *p == L'/') {
            if (p > tmp && p[-1] != L':') {
                wchar_t save = *p;
                *p = 0;
                CreateDirectoryW(tmp, NULL);
                *p = save;
            }
        }
    }
    CreateDirectoryW(tmp, NULL);
}

static void copy_dir_recursive(const wchar_t *src, const wchar_t *dst) {
    if (!dir_exists(src)) return;
    mkdir_p(dst);
    wchar_t pattern[MAX_PATH];
    wcopy(pattern, MAX_PATH, src);
    wcat(pattern, MAX_PATH, L"\\*");
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(pattern, &fd);
    if (h == INVALID_HANDLE_VALUE) return;
    do {
        if (wcmpi(fd.cFileName, L".") == 0 || wcmpi(fd.cFileName, L"..") == 0) continue;
        wchar_t s_item[MAX_PATH], d_item[MAX_PATH];
        wcopy(s_item, MAX_PATH, src);
        wcat(s_item, MAX_PATH, L"\\");
        wcat(s_item, MAX_PATH, fd.cFileName);
        wcopy(d_item, MAX_PATH, dst);
        wcat(d_item, MAX_PATH, L"\\");
        wcat(d_item, MAX_PATH, fd.cFileName);
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            copy_dir_recursive(s_item, d_item);
        } else {
            CopyFileW(s_item, d_item, FALSE);
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);
}

static DWORD run_cmd(const wchar_t *cmdline) {
    wchar_t mutable_cmd[1024];
    wcopy(mutable_cmd, 1024, cmdline);
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    mem_zero(&si, sizeof(si));
    mem_zero(&pi, sizeof(pi));
    si.cb = sizeof(si);
    if (!CreateProcessW(NULL, mutable_cmd, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
        return GetLastError();
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD rc = 1;
    GetExitCodeProcess(pi.hProcess, &rc);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return rc;
}

/* ---- Registry helpers ---- */
static LONG reg_set_dword(const wchar_t *subkey, const wchar_t *name, DWORD val) {
    HKEY hk = NULL;
    LONG rc = RegCreateKeyExW(HKEY_LOCAL_MACHINE, subkey, 0, NULL, 0, KEY_SET_VALUE, NULL, &hk, NULL);
    if (rc != ERROR_SUCCESS) return rc;
    rc = RegSetValueExW(hk, name, 0, REG_DWORD, (const BYTE *)&val, sizeof(val));
    RegCloseKey(hk);
    return rc;
}

static LONG reg_set_sz(const wchar_t *subkey, const wchar_t *name, const wchar_t *val) {
    HKEY hk = NULL;
    LONG rc = RegCreateKeyExW(HKEY_LOCAL_MACHINE, subkey, 0, NULL, 0, KEY_SET_VALUE, NULL, &hk, NULL);
    if (rc != ERROR_SUCCESS) return rc;
    rc = RegSetValueExW(hk, name, 0, REG_SZ, (const BYTE *)val, (DWORD)((wlen(val) + 1) * sizeof(wchar_t)));
    RegCloseKey(hk);
    return rc;
}

/* ---- Certificate import (LocalMachine\Root + LocalMachine\TrustedPublisher) ---- */
static int import_test_cert(const wchar_t *cer_path) {
    HANDLE hf = CreateFileW(cer_path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (hf == INVALID_HANDLE_VALUE) return 0;
    DWORD sz = GetFileSize(hf, NULL);
    if (sz == 0 || sz > 65536) {
        CloseHandle(hf);
        return 0;
    }
    BYTE *buf = (BYTE *)HeapAlloc(GetProcessHeap(), 0, sz);
    DWORD rd = 0;
    BOOL ok = buf && ReadFile(hf, buf, sz, &rd, NULL) && rd == sz;
    CloseHandle(hf);
    if (!ok) {
        if (buf) HeapFree(GetProcessHeap(), 0, buf);
        return 0;
    }
    const wchar_t *stores[2] = { L"ROOT", L"TrustedPublisher" };
    int imported = 1;
    for (int i = 0; i < 2; i++) {
        HCERTSTORE st = CertOpenStore(
            CERT_STORE_PROV_SYSTEM_W, 0, 0,
            CERT_SYSTEM_STORE_LOCAL_MACHINE | CERT_STORE_OPEN_EXISTING_FLAG,
            stores[i]);
        if (!st) {
            imported = 0;
            continue;
        }
        if (!CertAddEncodedCertificateToStore(
                st, X509_ASN_ENCODING | PKCS_7_ASN_ENCODING,
                buf, sz, CERT_STORE_ADD_REPLACE_EXISTING, NULL)) {
            imported = 0;
        }
        CertCloseStore(st, 0);
    }
    HeapFree(GetProcessHeap(), 0, buf);
    return imported;
}

/* ---- ROOT\DADA* virtual device node creation (replaces devgen / PnP scripts) ---- */
static const GUID GUID_DEVCLASS_SYSTEM = {
    0x4d36e97d, 0xe325, 0x11ce, { 0xbf, 0xc1, 0x08, 0x00, 0x2b, 0xe1, 0x03, 0x18 }
};

static int device_hwid_exists(const wchar_t *hwid) {
    HDEVINFO devs = SetupDiGetClassDevsW(NULL, NULL, NULL, DIGCF_ALLCLASSES);
    if (devs == INVALID_HANDLE_VALUE) return 0;
    SP_DEVINFO_DATA data;
    mem_zero(&data, sizeof(data));
    data.cbSize = sizeof(data);
    int found = 0;
    for (DWORD idx = 0; SetupDiEnumDeviceInfo(devs, idx, &data); idx++) {
        wchar_t buf[512];
        if (SetupDiGetDeviceRegistryPropertyW(devs, &data, SPDRP_HARDWAREID, NULL, (PBYTE)buf, sizeof(buf), NULL)) {
            for (const wchar_t *p = buf; *p; p += wlen(p) + 1) {
                if (wcmpi(p, hwid) == 0) {
                    found = 1;
                    break;
                }
            }
        }
        if (found) break;
    }
    SetupDiDestroyDeviceInfoList(devs);
    return found;
}

static int ensure_root_device(const wchar_t *hwid, const wchar_t *compat_id) {
    if (device_hwid_exists(hwid)) return 1;
    HDEVINFO devs = SetupDiCreateDeviceInfoList(&GUID_DEVCLASS_SYSTEM, NULL);
    if (devs == INVALID_HANDLE_VALUE) return 0;
    SP_DEVINFO_DATA data;
    mem_zero(&data, sizeof(data));
    data.cbSize = sizeof(data);
    if (!SetupDiCreateDeviceInfoW(devs, L"System", &GUID_DEVCLASS_SYSTEM, NULL, NULL, DICD_GENERATE_ID, &data)) {
        SetupDiDestroyDeviceInfoList(devs);
        return 0;
    }
    wchar_t multi[256];
    mem_zero(multi, sizeof(multi));
    wcopy(multi, 250, hwid);
    DWORD bytes = (DWORD)((wlen(hwid) + 2) * sizeof(wchar_t));
    if (!SetupDiSetDeviceRegistryPropertyW(devs, &data, SPDRP_HARDWAREID, (const BYTE *)multi, bytes)) {
        SetupDiDestroyDeviceInfoList(devs);
        return 0;
    }
    if (compat_id && *compat_id) {
        mem_zero(multi, sizeof(multi));
        wcopy(multi, 250, compat_id);
        bytes = (DWORD)((wlen(compat_id) + 2) * sizeof(wchar_t));
        SetupDiSetDeviceRegistryPropertyW(devs, &data, SPDRP_COMPATIBLEIDS, (const BYTE *)multi, bytes);
    }
    BOOL ok = SetupDiCallClassInstaller(DIF_REGISTERDEVICE, devs, &data);
    SetupDiDestroyDeviceInfoList(devs);
    return ok ? 1 : 0;
}

/* ---- Windows Service helper ---- */
static void ensure_service_running(const wchar_t *name, const wchar_t *display, const wchar_t *bin_path) {
    SC_HANDLE scm = OpenSCManagerW(NULL, NULL, SC_MANAGER_ALL_ACCESS);
    if (!scm) return;
    SC_HANDLE svc = OpenServiceW(scm, name, SERVICE_ALL_ACCESS);
    if (!svc) {
        svc = CreateServiceW(
            scm, name, display, SERVICE_ALL_ACCESS,
            SERVICE_WIN32_OWN_PROCESS, SERVICE_AUTO_START, SERVICE_ERROR_NORMAL,
            bin_path, NULL, NULL, NULL, NULL, NULL);
    } else {
        ChangeServiceConfigW(
            svc, SERVICE_NO_CHANGE, SERVICE_AUTO_START, SERVICE_NO_CHANGE,
            bin_path, NULL, NULL, NULL, NULL, NULL, display);
    }
    if (svc) {
        StartServiceW(svc, 0, NULL);
        CloseServiceHandle(svc);
    }
    CloseServiceHandle(scm);
}

static void stop_and_delete_service(const wchar_t *name) {
    SC_HANDLE scm = OpenSCManagerW(NULL, NULL, SC_MANAGER_ALL_ACCESS);
    if (!scm) return;
    SC_HANDLE svc = OpenServiceW(scm, name, SERVICE_ALL_ACCESS);
    if (svc) {
        SERVICE_STATUS st;
        ControlService(svc, SERVICE_CONTROL_STOP, &st);
        DeleteService(svc);
        CloseServiceHandle(svc);
    }
    CloseServiceHandle(scm);
}

/* ---- Driver table ---- */
typedef struct {
    const wchar_t *name;
    const wchar_t *inf_name;
    const wchar_t *root_hwid;
    const wchar_t *acpi_hwid;
    const wchar_t *compat_id;
} DRIVER_SPEC;

static const DRIVER_SPEC kDrivers[] = {
    { L"smmu",       L"dada_smmu.inf",         L"ROOT\\DADASMMU",      NULL,                 NULL },
    { L"touch",      L"dada_touch.inf",        NULL,                   L"ACPI\\DAD3910",     NULL },
    { L"wlan",       L"dada_wlan.inf",         NULL,                   L"ACPI\\DADW7861",    NULL },
    { L"bluetooth",  L"dada_bluetooth.inf",    L"ROOT\\DADABLUETOOTH", L"ACPI\\DADB7861",    NULL },
    { L"battery",    L"dada_battery.inf",      L"ROOT\\DADABATTERY",   NULL,                 NULL },
    { L"power",      L"dada_power.inf",        L"ROOT\\DADAPOWER",     NULL,                 NULL },
    { L"keys",       L"dada_keys.inf",         L"ROOT\\DADAKEYS",      L"ACPI\\DADK0001",    NULL },
    { L"cpupwr",     L"dada_cpupwr.inf",       NULL,                   NULL,                 NULL },
    { L"sensors",    L"dada_sensors.inf",      L"ROOT\\DADASENSORS",   NULL,                 NULL },
    { L"audio",      L"dada_audio.inf",        L"ROOT\\DADAAUDIO",     NULL,                 NULL },
    { L"haptics",    L"dada_haptics.inf",      L"ROOT\\DADAHAPTICS",   NULL,                 NULL },
    { L"nfc-hw",     L"dada_nfc_hw.inf",       L"ROOT\\DADANFCHW",     NULL,                 NULL },
    { L"nfc",        L"dada_nfc.inf",          L"ROOT\\DADANFC",       NULL,                 NULL },
    { L"ir",         L"dada_ir.inf",           L"ROOT\\DADAIR",        NULL,                 NULL },
    { L"modem",      L"dada_modem.inf",        L"ROOT\\DADAMODEM",     NULL,                 NULL },
    { L"wwan",       L"dada_wwan.inf",         L"ROOT\\DADAWWAN",      NULL,                 NULL },
    { L"fp",         L"dada_fp.inf",           L"ROOT\\DADAFP",        NULL,                 NULL },
    { L"isp",        L"dada_isp.inf",          L"ROOT\\DADAISP",       NULL,                 NULL },
    { L"isp-cam",    L"dada_cam_avstream.inf", L"ROOT\\DADACAM_AVSTREAM", NULL,              NULL },
    { L"npu-fastrpc",L"dada_cdsp.inf",         L"ROOT\\DADACDSP",      L"ACPI\\DADN8750",    NULL },
    { L"npu-mcdm",   L"dada_npu_mcdm.inf",     L"ROOT\\DADANPU",       NULL,                 L"MCDMTestDevice" },
    { L"qcdxkm8750", L"qcdxkm8750.inf",        NULL,                   L"ACPI\\QCOM0F36",    NULL },
};

static const size_t kDriverCount = sizeof(kDrivers) / sizeof(kDrivers[0]);

static void apply_gpu_defaults(void) {
    const wchar_t *k = L"SYSTEM\\CurrentControlSet\\Services\\qcdxkm8750\\Parameters";
    reg_set_dword(k, L"ChipIdOverride",         0x0070D500u);
    reg_set_dword(k, L"EnableUnifiedDisplay",   1u);
    reg_set_dword(k, L"EnableDpuDirectScanout", 1u);
    reg_set_dword(k, L"EnableDpuUbwc",          1u);
    reg_set_dword(k, L"EnableLtpoVrr",          1u);
    reg_set_dword(k, L"EnableLtpoIdle",         1u);
    reg_set_dword(k, L"LtpoIdleHz",             10u);
    reg_set_dword(k, L"EnableDirectFlipMpo",    2u);
    reg_set_dword(k, L"EnableIrisVpu",          2u);
    reg_set_dword(k, L"EnableHdr10",            1u);
    reg_set_dword(k, L"EnableHdrFp16",          1u);
    reg_set_dword(k, L"EnableHwCursor",         1u);
}

static void register_qcom_vpu_mfts(void) {
    static const wchar_t *mfts[4] = {
        L"C:\\Windows\\System32\\qcviddec_h264_mft_arm64x.dll",
        L"C:\\Windows\\System32\\qcviddec_hevc_mft_arm64x.dll",
        L"C:\\Windows\\System32\\qcvidenc_h264_mft_arm64x.dll",
        L"C:\\Windows\\System32\\qcvidenc_hevc_mft_arm64x.dll",
    };
    for (int i = 0; i < 4; i++) {
        if (file_exists(mfts[i])) {
            wchar_t cmd[512];
            wcopy(cmd, 512, L"regsvr32.exe /s \"");
            wcat(cmd, 512, mfts[i]);
            wcat(cmd, 512, L"\"");
            run_cmd(cmd);
        }
    }
}

static int find_inf_in_dir(const wchar_t *dir, const wchar_t *inf_name, wchar_t *out, size_t cap) {
    const wchar_t *subdirs[4] = { L"", L"\\package", L"\\package-hw", L"\\driver" };
    for (int i = 0; i < 4; i++) {
        wchar_t cand[MAX_PATH];
        wcopy(cand, MAX_PATH, dir);
        wcat(cand, MAX_PATH, subdirs[i]);
        wcat(cand, MAX_PATH, L"\\");
        wcat(cand, MAX_PATH, inf_name);
        if (file_exists(cand)) {
            wcopy(out, cap, cand);
            return 1;
        }
    }
    return 0;
}

static int install_one(const DRIVER_SPEC *spec, const wchar_t *dir) {
    wchar_t cer[MAX_PATH];
    wcopy(cer, MAX_PATH, dir);
    wcat(cer, MAX_PATH, L"\\dada-test.cer");
    if (file_exists(cer)) import_test_cert(cer);

    wchar_t inf_path[MAX_PATH];
    if (!find_inf_in_dir(dir, spec->inf_name, inf_path, MAX_PATH)) {
        wprint(L"  [skip] ");
        wprint(spec->name);
        wprint(L" (missing ");
        wprint(spec->inf_name);
        wprintln(L")");
        return 0;
    }

    if (spec->root_hwid) {
        if (!spec->acpi_hwid || !device_hwid_exists(spec->acpi_hwid)) {
            ensure_root_device(spec->root_hwid, spec->compat_id);
        }
    }

    if (wcmpi(spec->name, L"sensors") == 0) {
        mkdir_p(L"C:\\ProgramData\\Dada\\Sensors\\adsp");
        mkdir_p(L"C:\\ProgramData\\Dada\\Sensors\\ro");
        mkdir_p(L"C:\\Dada");
        wchar_t src[MAX_PATH];
        wcopy(src, MAX_PATH, dir);
        wcat(src, MAX_PATH, L"\\dada_sensors_collector.exe");
        if (file_exists(src)) CopyFileW(src, L"C:\\Dada\\dada_sensors_collector.exe", FALSE);
        wcopy(src, MAX_PATH, dir);
        wcat(src, MAX_PATH, L"\\ro");
        if (dir_exists(src)) copy_dir_recursive(src, L"C:\\ProgramData\\Dada\\Sensors\\ro");
    } else if (wcmpi(spec->name, L"qcdxkm8750") == 0) {
        mkdir_p(L"C:\\Dada\\M3\\firmware");
        const wchar_t *subs[3] = { L"vulkan", L"firmware", L"tools" };
        for (int i = 0; i < 3; i++) {
            wchar_t s[MAX_PATH], d[MAX_PATH];
            wcopy(s, MAX_PATH, dir);
            wcat(s, MAX_PATH, L"\\");
            wcat(s, MAX_PATH, subs[i]);
            wcopy(d, MAX_PATH, L"C:\\Dada\\M3\\");
            wcat(d, MAX_PATH, subs[i]);
            if (dir_exists(s)) copy_dir_recursive(s, d);
        }
        if (file_exists(L"C:\\Dada\\M3\\firmware\\vpu35_4v.mbn")) {
            CopyFileW(L"C:\\Dada\\M3\\firmware\\vpu35_4v.mbn",
                      L"C:\\Windows\\System32\\drivers\\vpu35_4v.mbn", FALSE);
        }
    }

    wprint(L"  -> Installing ");
    wprint(spec->name);
    wprint(L" (");
    wprint(inf_path);
    wprintln(L")");

    wchar_t cmd[768];
    wcopy(cmd, 768, L"pnputil.exe /add-driver \"");
    wcat(cmd, 768, inf_path);
    wcat(cmd, 768, L"\" /install");
    DWORD rc = run_cmd(cmd);
    if (rc != 0 && rc != 3010 && rc != 259) {
        wprint(L"  [FAIL] ");
        wprint(spec->name);
        wprint(L" pnputil exit=");
        wprint_u32(rc);
        wprintln(L"");
        return 1;
    }

    if (wcmpi(spec->name, L"qcdxkm8750") == 0) {
        apply_gpu_defaults();
        register_qcom_vpu_mfts();
    } else if (wcmpi(spec->name, L"bluetooth") == 0) {
        reg_set_dword(L"SYSTEM\\CurrentControlSet\\Services\\dada_bluetooth\\Parameters", L"EnableBluetooth", 1u);
    } else if (wcmpi(spec->name, L"keys") == 0) {
        reg_set_dword(L"SYSTEM\\CurrentControlSet\\Services\\dada_keys\\Parameters", L"InputMask", 7u);
    } else if (wcmpi(spec->name, L"cpupwr") == 0) {
        reg_set_dword(L"SYSTEM\\CurrentControlSet\\Services\\dada_cpupwr\\Parameters", L"EnableRuntime", 1u);
    } else if (wcmpi(spec->name, L"sensors") == 0) {
        if (file_exists(L"C:\\Windows\\System32\\dada_sensors_service.exe")) {
            ensure_service_running(L"dada_sensors_service", L"Xiaomi 15 ADSP Sensor Service",
                                   L"\"C:\\Windows\\System32\\dada_sensors_service.exe\"");
        }
    } else if (wcmpi(spec->name, L"modem") == 0) {
        if (file_exists(L"C:\\Windows\\System32\\dada_modem_service.exe")) {
            ensure_service_running(L"dada_modem_service", L"Xiaomi 15 MPSS Modem Service",
                                   L"\"C:\\Windows\\System32\\dada_modem_service.exe\"");
        }
    }

    wprint(L"  [OK]   ");
    wprintln(spec->name);
    return 0;
}

static void apply_shutdown_tuning(void) {
    run_cmd(L"powercfg.exe /h off");
    reg_set_dword(L"SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Power", L"HiberbootEnabled", 0u);
    reg_set_sz(L"SYSTEM\\CurrentControlSet\\Control", L"WaitToKillServiceTimeout", L"3000");
}

static void tune_cpu_scheduling(void) {
    run_cmd(L"powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR PERFBOOSTMODE 2");
    run_cmd(L"powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR PERFBOOSTMODE 2");
    run_cmd(L"powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_PROCESSOR IDLEDISABLE 0");
    run_cmd(L"powercfg.exe /setdcvalueindex SCHEME_CURRENT SUB_PROCESSOR IDLEDISABLE 0");
    run_cmd(L"powercfg.exe /setactive SCHEME_CURRENT");
    apply_shutdown_tuning();
    wprintln(L"[OK] Applied Xiaomi 15 CPU scheduling & shutdown tuning.");
}

static void hide_or_restore_luns(int restore) {
    /* Protect non-Windows UFS LUNs (Disk 1..5) from accidental Windows writes; never touch Disk 0 (sda). */
    const wchar_t *flag = restore ? L"0" : L"1";
    wprint(restore ? L"[INFO] Restoring " : L"[INFO] Hiding & write-protecting ");
    wprintln(L"non-Windows UFS LUNs (Disk 1..5); Disk 0 untouched.");
    for (int d = 1; d <= 5; d++) {
        wchar_t cmd[256];
        wcopy(cmd, 256, L"cmd.exe /c \"(echo select disk ");
        wchar_t num[4] = { (wchar_t)(L'0' + d), 0, 0, 0 };
        wcat(cmd, 256, num);
        wcat(cmd, 256, restore ? L" & echo attributes disk clear readonly & echo online disk"
                               : L" & echo attributes disk set readonly & echo offline disk");
        wcat(cmd, 256, L") | diskpart.exe >nul\"");
        run_cmd(cmd);
    }
    (void)flag;
    wprintln(L"[OK] UFS LUN policy applied.");
}

static void print_usage(void) {
    wprintln(L"dada-setup.exe — Xiaomi 15 (dada) Native ARM64 Driver Installer & Utility");
    wprintln(L"Usage:");
    wprintln(L"  dada-setup.exe install <module|all> <dir> [--skip-gpu]");
    wprintln(L"  dada-setup.exe rollback <service-name>");
    wprintln(L"  dada-setup.exe gpu-param <ParamName> <DwordValue>");
    wprintln(L"  dada-setup.exe gpu-register-mft");
    wprintln(L"  dada-setup.exe tune-cpu");
    wprintln(L"  dada-setup.exe hide-luns [--restore]");
    wprintln(L"  dada-setup.exe list");
}

/* Parse command line into argv without CRT */
static int split_cmdline(const wchar_t *cmd, wchar_t **argv, int max_args, wchar_t *storage, size_t cap) {
    int argc = 0;
    size_t pos = 0;
    const wchar_t *p = cmd;
    while (*p && argc < max_args) {
        while (*p == L' ' || *p == L'\t') p++;
        if (!*p) break;
        argv[argc++] = storage + pos;
        int in_quote = 0;
        while (*p) {
            if (*p == L'"') {
                in_quote = !in_quote;
                p++;
                continue;
            }
            if (!in_quote && (*p == L' ' || *p == L'\t')) break;
            if (pos + 1 < cap) storage[pos++] = *p;
            p++;
        }
        if (pos < cap) storage[pos++] = 0;
    }
    return argc;
}

void mainCRTStartup(void) {
    static wchar_t storage[4096];
    wchar_t *argv[32];
    int argc = split_cmdline(GetCommandLineW(), argv, 32, storage, 4096);
    int rc = 0;

    if (argc < 2) {
        print_usage();
        ExitProcess(0);
    }

    if (wcmpi(argv[1], L"list") == 0) {
        for (size_t i = 0; i < kDriverCount; i++) {
            wprint(L"  ");
            wprint(kDrivers[i].name);
            wprint(L"  ->  ");
            wprintln(kDrivers[i].inf_name);
        }
        ExitProcess(0);
    }

    if (wcmpi(argv[1], L"install") == 0 && argc >= 4) {
        const wchar_t *target = argv[2];
        const wchar_t *dir = argv[3];
        int skip_gpu = 0;
        for (int i = 4; i < argc; i++) {
            if (wcmpi(argv[i], L"--skip-gpu") == 0) skip_gpu = 1;
        }
        if (wcmpi(target, L"all") == 0) {
            wchar_t root_cer[MAX_PATH];
            wcopy(root_cer, MAX_PATH, dir);
            wcat(root_cer, MAX_PATH, L"\\dada-test.cer");
            if (file_exists(root_cer)) import_test_cert(root_cer);
            for (size_t i = 0; i < kDriverCount; i++) {
                if (skip_gpu && wcmpi(kDrivers[i].name, L"qcdxkm8750") == 0) continue;
                wchar_t sub[MAX_PATH];
                wcopy(sub, MAX_PATH, dir);
                wcat(sub, MAX_PATH, L"\\drivers\\");
                wcat(sub, MAX_PATH, kDrivers[i].name);
                if (!dir_exists(sub)) wcopy(sub, MAX_PATH, dir);
                rc |= install_one(&kDrivers[i], sub);
            }
            apply_shutdown_tuning();
        } else {
            int matched = 0;
            for (size_t i = 0; i < kDriverCount; i++) {
                if (wcmpi(kDrivers[i].name, target) == 0) {
                    matched = 1;
                    rc = install_one(&kDrivers[i], dir);
                    break;
                }
            }
            if (!matched) {
                wprint(L"[ERROR] Unknown module: ");
                wprintln(target);
                rc = 1;
            }
        }
    } else if (wcmpi(argv[1], L"rollback") == 0 && argc >= 3) {
        stop_and_delete_service(argv[2]);
        wprint(L"[OK] Stopped/removed service: ");
        wprintln(argv[2]);
    } else if (wcmpi(argv[1], L"gpu-param") == 0 && argc >= 4) {
        DWORD val = 0;
        if (!parse_u32(argv[3], &val)) {
            wprintln(L"[ERROR] Invalid DWORD value.");
            ExitProcess(1);
        }
        LONG r = reg_set_dword(L"SYSTEM\\CurrentControlSet\\Services\\qcdxkm8750\\Parameters", argv[2], val);
        if (r != ERROR_SUCCESS) {
            wprintln(L"[ERROR] RegSetValueExW failed (run as Administrator).");
            ExitProcess(1);
        }
        wprint(L"[OK] qcdxkm8750\\Parameters\\");
        wprint(argv[2]);
        wprint(L" = ");
        wprint_u32(val);
        wprintln(L"");
    } else if (wcmpi(argv[1], L"gpu-register-mft") == 0) {
        register_qcom_vpu_mfts();
        wprintln(L"[OK] Registered Qualcomm VPU35 MFTs.");
    } else if (wcmpi(argv[1], L"tune-cpu") == 0) {
        tune_cpu_scheduling();
    } else if (wcmpi(argv[1], L"hide-luns") == 0) {
        int restore = (argc >= 3 && wcmpi(argv[2], L"--restore") == 0);
        hide_or_restore_luns(restore);
    } else {
        print_usage();
        rc = 1;
    }
    ExitProcess((UINT)rc);
}
