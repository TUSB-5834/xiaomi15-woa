/* Diagnose the stock WLAN service's system DLLs without invoking ServiceMain. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static const struct { const WCHAR *path; const char *name; const char *entry; } modules[] = {
    {L"wlansvc.dll", "wlansvc.dll", "WlanSvcMain"},
    {L"wlanmsm.dll", "wlanmsm.dll", NULL},
    {L"wlansec.dll", "wlansec.dll", NULL},
    {L"wlansvcpal.dll", "wlansvcpal.dll", NULL},
    {L"OneX.dll", "OneX.dll", NULL},
    {L"wfdprov.dll", "wfdprov.dll", "WFDProvGetInfo"},
    {L"WcnEapAuthProxy.dll", "WcnEapAuthProxy.dll", NULL},
    {L"TetheringIeProvider.dll", "TetheringIeProvider.dll", "VsIeProviderGetFunctionTable"},
    {L"WiFiDisplay.dll", "WiFiDisplay.dll", "VsIeProviderGetFunctionTable"},
    {L"WiFiNetworkManager.dll", "WiFiNetworkManager.dll", "PopulateFuncTable"},
    {L"dusmapi.dll", "dusmapi.dll", "DusmSetOperatorCost"},
    {L"wlgpclnt.dll", "wlgpclnt.dll", NULL},
    {L"EmbeddedModeSvcAPI.dll", "EmbeddedModeSvcAPI.dll", NULL},
    {L"ext-ms-win-wlan-grouppolicy-l1-1-0.dll", "ext-ms-win-wlan-grouppolicy-l1-1-0.dll", NULL},
    {L"ext-ms-win-shell-embeddedmode-l1-1-0.dll", "ext-ms-win-shell-embeddedmode-l1-1-0.dll", NULL},
    {L"ext-ms-win-networking-wlanstorage-l1-1-0.dll", "ext-ms-win-networking-wlanstorage-l1-1-0.dll", NULL}
};
static char output[512];
static DWORD used;
static void text(const char *s) { while (*s && used < sizeof(output)) output[used++] = *s++; }
static void number(DWORD value)
{
    char digits[10]; DWORD count = 0;
    do { digits[count++] = (char)('0' + value % 10); value /= 10; } while (value);
    while (count) text((char[]){digits[--count], 0});
}
static void report(unsigned index, const char *phase, DWORD error)
{
    DWORD written; used = 0;
    text("{\"module\":\""); text(modules[index].name); text("\",\"phase\":\"");
    text(phase); text("\",\"error\":"); number(error); text("}\r\n");
    WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), output, used, &written, NULL);
    FlushFileBuffers(GetStdHandle(STD_OUTPUT_HANDLE));
}
void mainCRTStartup(void)
{
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOOPENFILEERRORBOX);
    for (unsigned i = 0; i < sizeof(modules) / sizeof(modules[0]); i++) {
        report(i, "beforeLoad", 0);
        HMODULE library = LoadLibraryExW(modules[i].path, NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
        DWORD error = library ? 0 : GetLastError();
        report(i, "load", error);
        if (library) {
            if (modules[i].entry) {
                FARPROC entry = GetProcAddress(library, modules[i].entry);
                report(i, "export", entry ? 0 : GetLastError());
            }
            FreeLibrary(library);
        }
    }
    ExitProcess(0);
}
