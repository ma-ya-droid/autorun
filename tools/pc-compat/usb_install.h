/* One-shot NetLoader bootstrap. Only publish the random staging file
 * after matching the supplied SHA-256. Never replace a different build. */
#include <arpa/inet.h>
#include <sys/socket.h>

static void install_report(const char *ticket, const char *status) {
    char message[96];
    snprintf(message, sizeof(message), "%.16s %s", ticket, status);
    if (R_FAILED(socketInitializeDefault())) return;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in addr = {.sin_family=AF_INET, .sin_port=htons(28772), .sin_addr.s_addr=INADDR_ANY};
    if (fd >= 0 && __nxlink_host.s_addr && !bind(fd, (struct sockaddr *)&addr, sizeof(addr))) {
        for (int i=0; i<160 && appletMainLoop(); ++i) {
            struct sockaddr_in from = {0};
            socklen_t len = sizeof(from);
            char buf[32];
            int n = recvfrom(fd, buf, sizeof(buf), MSG_DONTWAIT, (struct sockaddr *)&from, &len);
            if (n > 0 && from.sin_addr.s_addr == __nxlink_host.s_addr) {
                if (n == 19 && !memcmp(buf, "ok-", 3) && !memcmp(buf+3, ticket, 16)) break;
                if (n == 16 && !memcmp(buf, ticket, 16))
                    sendto(fd, message, strlen(message), 0, (struct sockaddr *)&from, len);
            }
            svcSleepThread(75000000ULL);
        }
    }
    if (fd >= 0) close(fd);
    socketExit();
}

static bool install_receiver(const char *ticket) {
    if (strlen(ticket) != 80 || strspn(ticket, "0123456789abcdef") != 80) return false;
    char src[112], digest[65];
    snprintf(src, sizeof(src), "sdmc:/switch/autorun-usb-%.16s.nro", ticket);
    consoleInit(NULL);
    note("Autorun USB Lab  /  checking SD copy");
    const char *status = "source mismatch";
    bool ok = false;
    struct stat st;
    uint8_t actual[32];
    if (appletGetAppletType() != AppletType_Application || !envHasNextLoad()) {
        status = "application mode required";
    } else if (!stat(src, &st) && st.st_size > 0 && st.st_size <= 2*MIB &&
               file_hash(src, st.st_size, actual)) {
        for (int i=0; i<32; ++i) snprintf(digest+2*i, 3, "%02x", actual[i]);
        if (!strcmp(digest, ticket+16)) {
            if (!absent(RECEIVER)) {
                ok = matches("sdmc:/switch", "autorun-usb.nro", actual);
                status = ok ? "already verified" : "different receiver exists";
            } else if (!rename(src, RECEIVER)) {
                ok = matches("sdmc:/switch", "autorun-usb.nro", actual);
                status = ok ? "installed" : "readback failed";
            } else status = "rename failed";
        }
    }
    note(status);
    install_report(ticket, status);
    if (!ok) svcSleepThread(5000000000ULL);
    consoleExit(NULL);
    return ok;
}
