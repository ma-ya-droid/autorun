/* A one-shot, read-only preflight for the Autorun test runner. The only
 * datagram accepted is a run ID from this NRO's nxlink sender. */
#include <switch.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <malloc.h>
#include <unistd.h>

#define ROOT "sdmc:/switch/wine/"
#define LAB_PORT 28772

static int present(const char *name) {
    struct stat st;
    return stat(name, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0;
}

int main(int argc, char **argv) {
    consoleInit(NULL);
    printf("\x1b[2;3HAutorun   |   Switch hardware check\n");
    if (argc != 2 || strlen(argv[1]) != 16 || strspn(argv[1], "0123456789abcdef") != 16) {
        printf("\n  Start from pc.cmd device probe.\n");
        consoleUpdate(NULL);
        svcSleepThread(2000000000LL);
        consoleExit(NULL);
        return 1;
    }
    const char *id = argv[1];
    u64 base = 0, size = 0;
    int bits = 0;
    if (R_SUCCEEDED(svcGetInfo(&base, InfoType_AslrRegionAddress, CUR_PROCESS_HANDLE, 0)) &&
        R_SUCCEEDED(svcGetInfo(&size, InfoType_AslrRegionSize, CUR_PROCESS_HANDLE, 0)))
        bits = base + size <= 0x100000000ULL ? 32 : base + size <= 0x1000000000ULL ? 36 : 39;
    int app = appletGetAppletType() == AppletType_Application;
    int runtime = present(ROOT "wine-nx-runtime.nro");
    int setup = present(ROOT "registry/components-2.done");
    int dlls = present(ROOT "horizon-dlls/manifest.json");
    int x86 = present(ROOT "drive_c/windows/system32/libwow64fex.dll");
    int x64 = present(ROOT "drive_c/windows/system32/libarm64ecfex.dll");
    int pending = access(ROOT "run-next.txt", F_OK) == 0;
    printf("\n  ID          %s\n  App mode    %d      Address space   %d bits\n"
           "  Runtime     %d      Setup           %d\n  Manifest    %d      Pending launch  %d\n"
           "  FEX x86     %d      FEX x64         %d\n\n  1 = yes     0 = no\n",
           id, app, bits, runtime, setup, dlls, pending, x86, x64);
    consoleUpdate(NULL);
    svcSleepThread(300000000LL);
    Result capture = (Result)-1;
    u64 bytes = 0;
    void *buf = memalign(0x1000, 1024 * 1024);
    if (buf && appletMainLoop() && appletGetFocusState() == AppletFocusState_InFocus) {
        capture = capsscInitialize();
        if (R_SUCCEEDED(capture)) {
            capture = capsscCaptureJpegScreenShot(&bytes, buf, 1024 * 1024,
                                                 ViLayerStack_ApplicationForDebug, 1000000000LL);
            capsscExit();
        }
    }
    free(buf); /* the test image never leaves RAM */
    char report[512], ack[32];
    snprintf(ack, sizeof(ack), "ok-%s", id);
    snprintf(report, sizeof(report),
             "{\"id\":\"%s\",\"app\":%d,\"bits\":%d,\"runtime\":%d,\"setup\":%d,"
             "\"manifest\":%d,\"x86\":%d,\"x64\":%d,\"queue\":%d,"
             "\"capture_rc\":%u,\"capture_bytes\":%llu}",
             id, app, bits, runtime, setup, dlls, x86, x64, pending, capture, (unsigned long long)bytes);
    printf("\n  Capture     0x%08x  %llu bytes\n", capture, (unsigned long long)bytes);
    int net = R_SUCCEEDED(socketInitializeDefault());
    int fd = net ? socket(AF_INET, SOCK_DGRAM, 0) : -1;
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(LAB_PORT),
                               .sin_addr.s_addr = INADDR_ANY};
    int ready = fd >= 0 && __nxlink_host.s_addr && bind(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0;
    printf("  PC link     %s\n\n  Returning to hbmenu automatically.  + to close.\n",
           ready ? "waiting for result collection" : "unavailable - take a photo");
    padConfigureInput(1, HidNpadStyleSet_NpadStandard);
    PadState pad;
    padInitializeDefault(&pad);
    for (int frame = 0; frame < 3600 && appletMainLoop(); frame++) {
        padUpdate(&pad);
        if (padGetButtonsDown(&pad) & HidNpadButton_Plus) break;
        if (ready && frame % 4 == 0) {
            struct sockaddr_in from = {0};
            socklen_t len = sizeof(from);
            char msg[32];
            int n = recvfrom(fd, msg, sizeof(msg), MSG_DONTWAIT, (struct sockaddr *)&from, &len);
            if (n > 0 && from.sin_addr.s_addr == __nxlink_host.s_addr) {
                if (n == 19 && !memcmp(msg, ack, 19)) {
                    printf("\n  PC received results. Returning to hbmenu.\n");
                    consoleUpdate(NULL);
                    svcSleepThread(1800000000LL);
                    break;
                }
                if (n == 16 && !memcmp(msg, id, 16))
                    sendto(fd, report, strlen(report), 0, (struct sockaddr *)&from, len);
            }
        }
        consoleUpdate(NULL);
    }
    if (fd >= 0) close(fd);
    if (net) socketExit();
    consoleExit(NULL);
    return 0;
}
