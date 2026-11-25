/* One-second delay for PE collectors before networking is available. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

void mainCRTStartup(void)
{
    Sleep(1000);
    ExitProcess(0);
}
