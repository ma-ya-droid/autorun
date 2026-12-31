/* Foreground receiver. Each connection authenticates a single operation.
 * The host test builds this same parser and SD code with a pipe in place of USB. */
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

#define PAGE 4096u
#define MIB (1024u*1024u)
#define LIMIT (256u*MIB)
#define RECEIVER "sdmc:/switch/autorun-usb.nro"
#define WINE "sdmc:/switch/wine"
#define RUNTIME "autorun-lab.nro"
#define MAGIC "ARLAB001"

struct game { const char *name, *exe; uint8_t sha[32]; };
#include "pair.h"

/* Little-endian. Header = Python <8s8s16s4I32s. Tag covers the challenge and header. */
struct message {
    char magic[8], op[8], id[16];
    uint32_t args[4];
    uint8_t digest[32], tag[32];
};
_Static_assert(sizeof(struct message) == 112, "USB header layout");
static uint8_t page[PAGE] __attribute__((aligned(PAGE)));
static uint8_t salt[32];
static char id[17], app[96], data[96];

#ifdef __SWITCH__
#include "usb_switch.h"
#else
#include "usb_test_host.h"
#endif

static bool equal(const uint8_t *a, const uint8_t *b) {
    unsigned diff = 0;
    for (int i = 0; i < 32; ++i) diff |= a[i] ^ b[i];
    return !diff;
}

static void tag(const struct message *msg, uint8_t out[32]) {
    uint8_t input[sizeof(salt) + offsetof(struct message, tag)];
    memcpy(input, salt, sizeof(salt));
    memcpy(input+sizeof(salt), msg, offsetof(struct message, tag));
    mac(out, input, sizeof(input));
}

static bool receive(struct message *msg, bool first) {
    if (!transfer(false, first)) return false;
    memcpy(msg, page, sizeof(*msg));
    uint8_t expected[32];
    tag(msg, expected);
    if (!equal(msg->tag, expected) || memcmp(msg->magic, MAGIC, 8)) return false;
    if (!first) return !memcmp(msg->id, id, 16);
    memcpy(id, msg->id, 16);
    return strspn(id, "0123456789abcdef") == 16;
}

static bool reply(const char *op, unsigned index, unsigned size, const uint8_t *digest) {
    struct message msg = {.args={index, size}};
    memcpy(msg.magic, MAGIC, 8);
    memcpy(msg.id, id, 16);
    memcpy(msg.op, op, strlen(op));
    if (digest) memcpy(msg.digest, digest, 32);
    tag(&msg, msg.tag);
    memset(page, 0, PAGE);
    memcpy(page, &msg, sizeof(msg));
    return transfer(true, false);
}

static int reject(const char *reason) {
    uint8_t text[32] = {0};
    memcpy(text, reason, strnlen(reason, sizeof(text)));
    note(reason);
    return reply("ERROR", 0, 0, text) ? 1 : 0;
}

static bool absent(const char *path) {
    return access(path, F_OK) && errno == ENOENT;
}

static bool file_hash(const char *path, size_t size, uint8_t digest[32]) {
    static uint8_t buf[128*1024];
    FILE *file = fopen(path, "rb");
    if (!file) return false;
    Hash ctx;
    hash_start(&ctx);
    while (size) {
        size_t n = size < sizeof(buf) ? size : sizeof(buf);
        if (fread(buf, 1, n, file) != n) { fclose(file); return false; }
        hash_add(&ctx, buf, n);
        size -= n;
    }
    bool ok = fgetc(file) == EOF && !ferror(file);
    fclose(file);
    hash_end(&ctx, digest);
    return ok;
}

static bool matches(const char *dir, const char *name, const uint8_t expected[32]) {
    char path[384];
    struct stat st;
    uint8_t actual[32];
    snprintf(path, sizeof(path), "%s/%s", dir, name);
    return !stat(path, &st) && S_ISREG(st.st_mode) && st.st_size > 0 && st.st_size <= 64*MIB &&
           file_hash(path, st.st_size, actual) && equal(actual, expected);
}

/* All files are new, and all comparison reads go through a separately opened handle. */
static bool save(const char *dir, const char *name, const void *buf, size_t size) {
    char path[384];
    uint8_t expected[32], actual[32];
    snprintf(path, sizeof(path), "%s/%s", dir, name);
    for (char *p = path + strlen(dir) + 1; *p; ++p) {
        if (*p != '/') continue;
        *p = 0;
        if (mkdir(path, 0777) && errno != EEXIST) return false;
        *p = '/';
    }
    int fd = open(path, O_CREAT|O_EXCL|O_WRONLY, 0666);
    if (fd < 0) return false;
    bool ok = write(fd, buf, size) == (ssize_t)size;
    if (close(fd) || !ok) return false;
    hash(expected, buf, size);
    return file_hash(path, size, actual) && equal(actual, expected);
}

/* No absolute paths, empty, dot, parent or trailing-space components, or FAT metacharacters. */
static bool safe_name(const char *s, unsigned n) {
    for (unsigned i = 0; i < n; i++) {
        if (s[i] < 32 || s[i] > 126 || strchr("\\:\"*?<>|", s[i])) return false;
        if (s[i] == '/' && (!i || s[i-1] == '/' || s[i-1] == '.' || s[i-1] == ' ')) return false;
    }
    return n && s[n-1] != '/' && s[n-1] != '.' && s[n-1] != ' ';
}

static bool unpack(const uint8_t *p, size_t left, const struct game *game) {
    unsigned files = 0;
    bool have_exe = false;
    while (left) {
        uint32_t n, size;
        char name[241];
        if (left < 8 || ++files > 8192) return false;
        memcpy(&n, p, 4);
        memcpy(&size, p+4, 4);
        p += 8;
        left -= 8;
        if (!n || n > 240 || size > 64*MIB || n + size > left || !safe_name((const char *)p, n))
            return false;
        memcpy(name, p, n);
        name[n] = 0;
        p += n;
        if (files == 1) {
            if (strcmp(name, RUNTIME) || size < 0x80 || memcmp(p+16, "NRO0", 4) ||
                !save(app, name, p, size)) return false;
        } else {
            if (!strcmp(name, game->exe)) {
                uint8_t digest[32];
                hash(digest, p, size);
                if (!equal(digest, game->sha)) return false;
                have_exe = true;
            }
            if (!save(data, name, p, size)) return false;
        }
        p += size;
        left -= n + size;
    }
    return have_exe;
}

/* A failed async I/O may still own the page. Reset USB before reusing it. */
enum installation { IO_ERROR, INVALID, INSTALLED };
static enum installation install(const struct message *cmd, const struct game *game) {
    uint32_t size = cmd->args[2];
    uLongf raw = cmd->args[3];
    uint8_t digest[32], *packed = malloc(size), *uncompressed = NULL;
    enum installation status = IO_ERROR;
    if (!packed) return INVALID;
    if (!reply("SEND", 0, 0, NULL)) goto done;
    for (uint32_t pos = 0; pos < size; pos += PAGE) {
        if (!transfer(false, false)) goto done;
        memcpy(packed+pos, page, size-pos < PAGE ? size-pos : PAGE);
    }
    status = INVALID;
    hash(digest, packed, size);
    if (!equal(digest, cmd->digest)) goto done;
    uncompressed = malloc(raw);
    if (!uncompressed || uncompress(uncompressed, &raw, packed, size) != Z_OK || raw != cmd->args[3])
        goto done;
    free(packed);
    packed = NULL;
    note("Checking files on SD...");
    if (!mkdir(app, 0777) && !mkdir(data, 0777) && unpack(uncompressed, raw, game))
        status = INSTALLED;
done:
    free(uncompressed);
    free(packed);
    return status;
}

/* 0 = reset transport, 1 = ready for another authenticated session, 2 = launch. */
static int run(const struct message *cmd, const struct game *game) {
    if (cmd->args[1] > 1 || !cmd->args[2] || cmd->args[2] > LIMIT ||
        !cmd->args[3] || cmd->args[3] > LIMIT) return reject("invalid bundle size or flags");
    if (access(WINE "/registry/components-2.done", R_OK)) return reject("initial setup required");
    if (!absent(WINE "/run-next.txt")) return reject("launcher queue not empty");
    if (!absent(app) || !absent(data)) return reject("run ID already used");
    if (!space_available(cmd->args[3] + 384*MIB)) return reject("not enough free SD space");
    note("Receiving test package...");
    enum installation status = install(cmd, game);
    if (status == IO_ERROR) return 0;
    if (status != INSTALLED) return reject("transfer or verification failed");
    if (!save(app, "usb.txt", "1\n", 2) ||
        (cmd->args[1] && !save(app, "box64.txt", "1\n", 2))) return reject("marker write failed");
    struct message next;
    if (!reply("CHECKED", 0, 0, NULL) || !receive(&next, false) || memcmp(next.op, "LAUNCH\0", 8))
        return 0;
    char ticket[64], path[128];
    int n = snprintf(ticket, sizeof(ticket), "v1 %s %s\n", id, game->name);
    snprintf(path, sizeof(path), "%s/" RUNTIME, app);
    if (!save(app, "request.txt", ticket, n)) return reject("ticket write failed");
    if (!schedule(path)) return reject("next load failed");
    /* Even if this final acknowledgement is lost, the host must never resend RUN. */
    reply("STARTED", 0, 0, NULL);
    return 2;
}

static int collect(const struct message *cmd, const struct game *game) {
    static const char *names[] = {"claimed.txt", "runtime.log", "before.jpg", "after.jpg"};
    static const unsigned limits[] = {64, 64*MIB, MIB, MIB};
    if (!matches(app, RUNTIME, cmd->digest) || !matches(data, game->exe, game->sha))
        return reject("unknown run or build mismatch");
    for (unsigned i = 0; i < 4; ++i) {
        char path[128];
        struct stat st;
        uint8_t digest[32];
        snprintf(path, sizeof(path), "%s/%s", app, names[i]);
        if (stat(path, &st)) {
            if (i < 2 || errno != ENOENT) return reject("missing claim or log");
            if (!reply("FILE", i, 0, NULL)) return 0;
            continue;
        }
        if (!S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > limits[i] ||
            !file_hash(path, st.st_size, digest)) return reject("invalid result file");
        if (!reply("FILE", i, st.st_size, digest)) return 0;
        FILE *file = fopen(path, "rb");
        if (!file) return 0;
        size_t left = st.st_size;
        while (left) {
            size_t n = left < PAGE ? left : PAGE;
            if (n < PAGE) memset(page, 0, PAGE);
            if (fread(page, 1, n, file) != n || !transfer(true, false)) { fclose(file); return 0; }
            left -= n;
        }
        fclose(file);
    }
    struct message ack;
    return receive(&ack, false) && !memcmp(ack.op, "ACK\0\0\0\0", 8) && reply("DONE", 0, 0, NULL);
}

static int session(void) {
    struct message cmd;
    uint8_t nonce[32];
    memset(salt, 0, sizeof(salt));
    if (!receive(&cmd, true) || memcmp(cmd.op, "PING\0\0\0", 8)) return 0;
    memcpy(salt, cmd.digest, 32);
    random_bytes(nonce, sizeof(nonce));
    if (!reply("PONG", 0, 0, nonce)) return 0;
    memcpy(salt, nonce, 32);
    if (!receive(&cmd, false)) return 0;
    if (!memcmp(cmd.op, "IDLE\0\0\0", 8)) return reply("IDLE", 0, 0, NULL);
    if (cmd.args[0] >= sizeof(games)/sizeof(*games)) return reject("unknown game");
    const struct game *game = &games[cmd.args[0]];
    snprintf(app, sizeof(app), "sdmc:/switch/autorun-lab-%s", id);
    snprintf(data, sizeof(data), WINE "/drive_c/autorun-lab-%s", id);
    if (!memcmp(cmd.op, "RUN\0\0\0\0", 8)) return run(&cmd, game);
    if (!memcmp(cmd.op, "READ\0\0\0", 8)) return collect(&cmd, game);
    return reject("invalid command");
}

#ifdef __SWITCH__
#include "usb_install.h"
#endif

int main(int argc, char **argv) {
#ifdef __SWITCH__
    if (argc == 2 && !strncmp(argv[1], "install-", 8) && !install_receiver(argv[1]+8))
        return 1;
#else
    (void)argc;
    (void)argv;
#endif
    return serve(session);
}
