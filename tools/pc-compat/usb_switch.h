/* One asynchronous libnx transfer at a time. The idle read can be cancelled
 * with +, and a disconnected or stalled peer cannot hold an active run. */
#include <switch.h>

typedef Sha256Context Hash;
#define hash_start sha256ContextCreate
#define hash_add sha256ContextUpdate
#define hash_end sha256ContextGetHash
#define hash sha256CalculateHash
#define random_bytes randomGet
static void mac(void *dst, const void *buf, size_t n) {
    hmacSha256CalculateMac(dst, pair_key, sizeof(pair_key), buf, n);
}

static bool space_available(unsigned bytes) {
    FsFileSystem *fs = fsdevGetDeviceFileSystem("sdmc");
    s64 space;
    return fs && R_SUCCEEDED(fsFsGetFreeSpace(fs, "/", &space)) && space >= bytes;
}

static bool schedule(const char *path) {
    return envHasNextLoad() && R_SUCCEEDED(envSetNextLoad(path, path));
}

static PadState pad;
static bool quit;

static void note(const char *text) {
    printf("  %s\n", text);
    consoleUpdate(NULL);
}

static bool active(void) {
    padUpdate(&pad);
    if (!appletMainLoop() || (padGetButtonsDown(&pad) & HidNpadButton_Plus)) quit = true;
    return !quit;
}

static bool transfer(bool writing, bool idle) {
    u32 urb, size = 0;
    if (quit) return false;
    Event *ev = writing ? usbCommsGetWriteCompletionEvent(0) : usbCommsGetReadCompletionEvent(0);
    if (!ev) return false;
    Result rc = writing ? usbCommsWriteAsync(page, PAGE, &urb, 0) : usbCommsReadAsync(page, PAGE, &urb, 0);
    if (R_FAILED(rc)) return false;
    u64 start = armGetSystemTick();
    for (;;) {
        rc = eventWait(ev, 50000000ULL);
        if (R_SUCCEEDED(rc)) break;
        UsbState state;
        if (R_VALUE(rc) != KERNELRESULT(TimedOut) || !active() ||
            R_FAILED(usbDsGetState(&state)) || state != UsbState_Configured ||
            (!idle && armTicksToNs(armGetSystemTick()-start) >= 15000000000ULL)) return false;
    }
    rc = writing ? usbCommsGetWriteResult(urb, &size, 0) : usbCommsGetReadResult(urb, &size, 0);
    return R_SUCCEEDED(rc) && size == PAGE;
}

static int serve(int (*session)(void)) {
    consoleInit(NULL);
    padConfigureInput(1, HidNpadStyleSet_NpadStandard);
    padInitializeDefault(&pad);
    note("Autorun Lab  /  USB 1       + to leave while waiting");
    if (appletGetAppletType() != AppletType_Application || !envHasNextLoad() || access(RECEIVER, R_OK)) {
        note("Use application mode and /switch/autorun-usb.nro");
        svcSleepThread(4000000000ULL);
        consoleExit(NULL);
        return 1;
    }
    const UsbCommsInterfaceInfo iface = {0xff, 0x41, 0x55};
    int result = 0;
    while (active()) {
        /* Standard libnx homebrew IDs. Also require the custom interface and the pairing key. */
        Result rc = usbCommsInitializeEx(1, &iface, 0x057e, 0x3000);
        if (R_FAILED(rc)) {
            printf("  USB init error %08x\n", rc);
            note("Check whether another USB application is active.");
            svcSleepThread(4000000000ULL);
            break;
        }
        note("Waiting for the paired PC...");
        do {
            UsbState state;
            while (active() && R_SUCCEEDED(rc = usbDsGetState(&state)) && state != UsbState_Configured)
                svcSleepThread(50000000ULL);
            if (quit) break;
            if (R_FAILED(rc)) { result = 0; break; }
            result = session();
            if (result == 1) note("Ready for the next test.");
        } while (result == 1 && active());
        if (result == 2) {
            note("Launching Autorun Lab...");
            svcSleepThread(250000000ULL);
        }
        usbCommsExit();
        if (result == 2 || quit) break;
        note("USB session ended. Reconnecting...");
        svcSleepThread(1000000000ULL);
    }
    consoleExit(NULL);
    return result == 2 || quit ? 0 : 1;
}
