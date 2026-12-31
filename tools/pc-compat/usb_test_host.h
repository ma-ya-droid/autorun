/* The integration test uses a private temporary SD tree and two pipes.
 * No USB, real NRO launch or host device access in this build. */
#include <openssl/hmac.h>
#include <openssl/rand.h>
#include <openssl/sha.h>

typedef SHA256_CTX Hash;
#define hash_start SHA256_Init
#define hash_add SHA256_Update
#define hash_end(ctx, out) SHA256_Final(out, ctx)
#define hash(out, buf, n) SHA256(buf, n, out)
static void random_bytes(void *out, size_t n) {
    if (RAND_bytes(out, n) != 1) abort();
}
static void mac(void *out, const void *buf, size_t n) {
    if (!HMAC(EVP_sha256(), pair_key, sizeof(pair_key), buf, n, out, NULL)) abort();
}
static void note(const char *text) { (void)text; }
static bool space_available(unsigned bytes) { return bytes < 1024*MIB; }
static bool schedule(const char *path) {
    FILE *log = fopen("test-launches", "a");
    if (!log) return false;
    fprintf(log, "%s\n", path);
    return !fclose(log);
}
static bool transfer(bool writing, bool idle) {
    (void)idle;
    if (writing) return fwrite(page, 1, PAGE, stdout) == PAGE && !fflush(stdout);
    return fread(page, 1, PAGE, stdin) == PAGE;
}
static int serve(int (*session)(void)) {
    while (session() == 1) {}
    return 0;
}
