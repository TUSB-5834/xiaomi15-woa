/* Start PE WLAN dependencies and wait for their actual SCM state. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static const struct { const WCHAR *wide; const char *name; } services[] = {
    { L"NativeWifiP", "NativeWifiP" }, { L"Ndisuio", "Ndisuio" },
    { L"WinHttpAutoProxySvc", "WinHttpAutoProxySvc" }, { L"Wcmsvc", "Wcmsvc" },
    { L"WlanSvc", "WlanSvc" }, { L"Dhcp", "Dhcp" }, { L"Dnscache", "Dnscache" }
};
static char output[1024];
static DWORD used;
static void text(const char *s) { while (*s && used < sizeof(output)) output[used++] = *s++; }
static void number(DWORD value)
{
    char digits[10]; DWORD count = 0;
    do { digits[count++] = (char)('0' + value % 10); value /= 10; } while (value);
    while (count) text((char[]){ digits[--count], 0 });
}
static void field(const char *name, DWORD value)
{
    text(",\""); text(name); text("\":"); number(value);
}
static void report(unsigned service, DWORD start_error, DWORD error,
                   const SERVICE_STATUS_PROCESS *state, DWORD elapsed)
{
    DWORD written; used = 0;
    text("{\"service\":\""); text(services[service].name); text("\"");
    field("startError", start_error); field("error", error);
    field("state", state->dwCurrentState); field("win32Exit", state->dwWin32ExitCode);
    field("serviceExit", state->dwServiceSpecificExitCode); field("checkpoint", state->dwCheckPoint);
    field("waitHintMs", state->dwWaitHint); field("elapsedMs", elapsed); text("}\r\n");
    WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), output, used, &written, NULL);
    FlushFileBuffers(GetStdHandle(STD_OUTPUT_HANDLE));
}
void mainCRTStartup(void)
{
    const WCHAR *line = GetCommandLineW(); WCHAR argument[64]; DWORD count = 0;
    if (*line == L'"') { line++; while (*line && *line != L'"') line++; if (*line) line++; }
    else while (*line && *line != L' ' && *line != L'\t') line++;
    while (*line == L' ' || *line == L'\t') line++;
    while (*line && *line != L' ' && *line != L'\t' && count < 63) argument[count++] = *line++;
    argument[count] = 0;
    while (*line == L' ' || *line == L'\t') line++;
    if (!count || *line) ExitProcess(ERROR_INVALID_PARAMETER);
    unsigned selected = sizeof(services) / sizeof(services[0]);
    for (unsigned i = 0; i < sizeof(services) / sizeof(services[0]); i++) {
        DWORD j = 0;
        while (argument[j] && argument[j] == services[i].wide[j]) j++;
        if (!argument[j] && !services[i].wide[j]) { selected = i; break; }
    }
    if (selected == sizeof(services) / sizeof(services[0])) ExitProcess(ERROR_INVALID_PARAMETER);
    SERVICE_STATUS_PROCESS state = { 0 }; DWORD bytes, error = 0, start_error = 0;
    SC_HANDLE manager = OpenSCManagerW(NULL, NULL, SC_MANAGER_CONNECT);
    SC_HANDLE service = manager ? OpenServiceW(manager, services[selected].wide,
                                               SERVICE_START | SERVICE_QUERY_STATUS) : NULL;
    if (!service) error = GetLastError();
    ULONGLONG started = GetTickCount64();
    if (!error && !QueryServiceStatusEx(service, SC_STATUS_PROCESS_INFO, (BYTE *)&state, sizeof(state), &bytes))
        error = GetLastError();
    report(selected, 0, error, &state, 0);
    if (!error && state.dwCurrentState != SERVICE_RUNNING && state.dwCurrentState != SERVICE_START_PENDING) {
        if (!StartServiceW(service, 0, NULL)) {
            start_error = GetLastError();
            if (start_error != ERROR_SERVICE_ALREADY_RUNNING) error = start_error;
        }
    }
    while (!error) {
        if (!QueryServiceStatusEx(service, SC_STATUS_PROCESS_INFO, (BYTE *)&state, sizeof(state), &bytes)) {
            error = GetLastError(); break;
        }
        if (state.dwCurrentState == SERVICE_RUNNING) break;
        if (state.dwCurrentState == SERVICE_STOPPED) {
            error = state.dwWin32ExitCode ? state.dwWin32ExitCode : ERROR_SERVICE_NOT_ACTIVE; break;
        }
        if (GetTickCount64() - started >= 30000) { error = ERROR_TIMEOUT; break; }
        Sleep(250);
    }
    report(selected, start_error, error, &state, (DWORD)(GetTickCount64() - started));
    if (service) CloseServiceHandle(service);
    if (manager) CloseServiceHandle(manager);
    ExitProcess(error ? 1 : 0);
}
