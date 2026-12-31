/* Per-run SD staging and collection. The PC cannot select a filename, length,
 * checksum or executable over the network. They are part of this build. */
#include <switch.h>
#include <arpa/inet.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/select.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <zlib.h>

struct entry { const char *name; unsigned size, packed; u8 digest[32]; };
#include "manifest.h"
#define DIR "sdmc:/switch/autorun-lab-" RUN_ID
#define WINE "sdmc:/switch/wine"
#define FINAL (FRESH ? WINE : WINE "/drive_c/autorun-lab-" RUN_ID)
#define COUNT (sizeof(entries)/sizeof(entries[0]))
#define PORT 28772

static int exact(int fd, void *data, size_t count, int writing) {
    char *p = data;
    while (count) {
        int n = writing ? send(fd, p, count, 0) : recv(fd, p, count, 0);
        if (n <= 0) return 0;
        count -= n;
        p += n;
    }
    return 1;
}

static int say(int fd, const char *s) {
    return exact(fd, (void *)s, strlen(s), 1);
}

static int note(int fd, const char *s) {
    printf("  %s\n", s);
    consoleUpdate(NULL);
    if (fd >= 0) { say(fd, s); say(fd, "\n"); }
    return 0;
}

static int accept_pc(int listener) {
    u64 start = armGetSystemTick();
    while (appletMainLoop() && armTicksToNs(armGetSystemTick()-start) < 90000000000ULL) {
        fd_set readfds;
        FD_ZERO(&readfds);
        FD_SET(listener, &readfds);
        struct timeval wait = {1, 0};
        if (select(listener+1, &readfds, NULL, NULL, &wait) <= 0) continue;
        struct sockaddr_in addr = {0};
        socklen_t len = sizeof(addr);
        int client = accept(listener, (struct sockaddr *)&addr, &len);
        if (client < 0) continue;
        if (addr.sin_addr.s_addr != inet_addr(PC_IP)) { close(client); continue; }
        struct timeval limit = {40, 0};
        setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof(limit));
        setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit));
        char id[16];
        if (exact(client, id, sizeof(id), 0) && !memcmp(id, RUN_ID, sizeof(id))) return client;
        close(client);
    }
    return -1;
}

static int make_parents(char *path) {
    for (char *p = path + strlen(DIR) + 1; *p; ++p) {
        if (*p != '/') continue;
        *p = 0;
        int ok = !mkdir(path, 0777) || errno == EEXIST;
        *p = '/';
        if (!ok) return 0;
    }
    return 1;
}

static int check_hash(void *data, const struct entry *e) {
    u8 hash[32];
    sha256CalculateHash(hash, data, e->size);
    return !memcmp(hash, e->digest, sizeof(hash));
}

static int save_entry(int fd, const struct entry *e) {
    char path[384];
    snprintf(path, sizeof(path), DIR "/%s", e->name);
    u8 *packed = malloc(e->packed), *out = malloc(e->size + 1);
    uLongf size = e->size + 1;
    int ok = packed && out && exact(fd, packed, e->packed, 0)
        && uncompress(out, &size, packed, e->packed) == Z_OK && size == e->size
        && check_hash(out, e) && make_parents(path);
    free(packed);
    int file = ok ? open(path, O_WRONLY|O_CREAT|O_EXCL, 0666) : -1;
    if (file < 0) ok = 0;
    else {
        ok = write(file, out, size) == (ssize_t)size;
        if (close(file)) ok = 0;
    }
    if (ok) {
        FILE *check = fopen(path, "rb");
        ok = check && fread(out, 1, size+1, check) == size && !ferror(check) && check_hash(out, e);
        if (check) fclose(check);
    }
    free(out);
    return ok;
}

static int stage(int fd) {
    s64 available = 0;
    FsFileSystem *sd = fsdevGetDeviceFileSystem("sdmc");
    if (!envHasNextLoad() || appletGetAppletType() != AppletType_Application)
        return note(fd, "ERROR need application mode and next-load support");
    if (!sd || R_FAILED(fsFsGetFreeSpace(sd, "/", &available)) ||
        available < (s64)BYTES_REQUIRED + 384*1024*1024)
        return note(fd, "ERROR insufficient SD space or SD unavailable");
    if (access(FINAL, F_OK) == 0 || errno != ENOENT)
        return note(fd, "ERROR destination exists or unavailable; no overwrite");
    if (RETRY_SETUP && (!access(WINE "/registry/components-2.done", F_OK) ||
                        access(WINE "/drive_c/windows/autorun-setup.exe", R_OK)))
        return note(fd, "ERROR setup already complete or missing setup tool");
    if (!FRESH && !RETRY_SETUP && access(WINE "/registry/components-2.done", F_OK))
        return note(fd, "ERROR complete the initial setup first");
    if (mkdir(DIR, 0777)) return note(fd, "ERROR run directory already exists or cannot be created");
    note(fd, "READY");
    for (unsigned i = 0; i < COUNT; ++i) {
        if (!appletMainLoop() || !save_entry(fd, &entries[i])) {
            char error[320];
            snprintf(error, sizeof(error), "ERROR verification or write %u %s errno=%d", i, entries[i].name, errno);
            return note(fd, error);
        }
        if (!(i % 100) || i+1 == COUNT) {
            char progress[64];
            snprintf(progress, sizeof(progress), "Verified %u / %u", i+1, (unsigned)COUNT);
            note(fd, progress);
        }
    }
    if (access(FINAL, F_OK) == 0 || errno != ENOENT ||
        rename(FRESH ? DIR "/fresh" : DIR "/game", FINAL))
        return note(fd, "ERROR cannot publish verified directory");
    if (R_FAILED(envSetNextLoad(DIR "/autorun-lab.nro", DIR "/autorun-lab.nro")))
        return note(fd, "ERROR next load failed");
    note(fd, "LAUNCH");
    return 1;
}

/* Return only the fixed evidence files for this particular test. */
static int collect(int fd) {
    static const char *names[] = {"setup.log", "runtime.log", "before.jpg", "after.jpg", "claimed.txt"};
    note(fd, "RESULT");
    for (unsigned i = 0; i < sizeof(names)/sizeof(names[0]); i++) {
        char path[160];
        snprintf(path, sizeof(path), DIR "/%s", names[i]);
        struct stat st;
        u32 count = 0;
        if (!stat(path, &st) && S_ISREG(st.st_mode) && st.st_size > 0 &&
            st.st_size <= (i < 2 ? 64*1024*1024 : 1024*1024)) count = st.st_size;
        if (!exact(fd, &count, sizeof(count), 1)) return 0;
        if (!count) continue;
        FILE *file = fopen(path, "rb");
        if (!file) return 0;
        static u8 chunk[65536];
        while (count) {
            size_t n = count > sizeof(chunk) ? sizeof(chunk) : count;
            if (fread(chunk, 1, n, file) != n || !exact(fd, chunk, n, 1)) { fclose(file); return 0; }
            count -= n;
        }
        fclose(file);
    }
    note(fd, "DONE");
    /* Keep the socket service alive until the PC has drained the last JPEG.
     * An immediate socketExit can discard bytes still queued by send(). */
    char receipt[2];
    return exact(fd, receipt, sizeof(receipt), 0) && !memcmp(receipt, "OK", 2);
}

int main(int argc, char **argv) {
    consoleInit(NULL);
    int read_only = (argc == 2 && !strcmp(argv[1], "collect")) ||
        !access(DIR "/runtime.log", F_OK) || !access(DIR "/setup.log", F_OK);
    printf("\n  Autorun Lab  |  " RUN_ID "\n  %s\n\n",
           read_only ? "Returning results to PC" : "Installing a new verified test. Keep power connected.");
    consoleUpdate(NULL);
    int net = R_SUCCEEDED(socketInitializeDefault());
    int listener = net ? socket(AF_INET, SOCK_STREAM, 0) : -1;
    struct sockaddr_in addr = {.sin_family=AF_INET, .sin_port=htons(PORT), .sin_addr.s_addr=INADDR_ANY};
    int reuse = 1, ok = 0;
    if (listener >= 0) setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));
    if (listener >= 0 && !bind(listener, (struct sockaddr *)&addr, sizeof(addr)) && !listen(listener, 1)) {
        int fd = accept_pc(listener);
        if (fd >= 0) {
            ok = read_only ? collect(fd) : stage(fd);
            shutdown(fd, SHUT_WR);
            close(fd);
        } else note(-1, "ERROR PC timeout");
    } else note(-1, "ERROR no network");
    if (listener >= 0) close(listener);
    if (net) socketExit();
    svcSleepThread(ok ? 800000000LL : 10000000000LL);
    consoleExit(NULL);
    return ok ? 0 : 1;
}
