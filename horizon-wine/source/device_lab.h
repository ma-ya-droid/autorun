/* Built only into the dedicated test NRO. No interpreter, remote input or
 * arbitrary targets. The PC creates a fresh pair of directories per run. */
#ifndef WINE_NX_DEVICE_LAB_H
#define WINE_NX_DEVICE_LAB_H

#define LAB_PREFIX "sdmc:/switch/autorun-lab-"
#define LAB_SUFFIX "/autorun-lab.nro"
#define LAB_ID_LEN 16
#define LAB_USB_RECEIVER "sdmc:/switch/autorun-usb.nro"

struct lab_case
{
    const char *name, *exe;
    unsigned int delay_ms;
    int key, x, y;
};

static const struct lab_case lab_cases[] =
{
    { "cave", "Doukutsu.exe", 14000, 'Z', 0, 0 },
    { "mines", "mines.exe", 8000, 0, 124, 162 },
    { "question", "renpy.exe", 18000, 0, 157, 275 },
};

static struct
{
    char id[LAB_ID_LEN + 1], dir[96], target[256];
    const struct lab_case *game;
    int running, pressed, sampled, setup;
    unsigned int phase;
    uint64_t start, due;
} lab;

/* The SD ticket can select only our fixed USB receiver or the per-run
 * NetLoader relay. Never accept a return path from the guest. */
static void lab_return_path( char *path, size_t size )
{
    char marker[128];
    snprintf( marker, sizeof(marker), "%s/usb.txt", lab.dir );
    if (!lab.setup && !access( marker, F_OK ))
        snprintf( path, size, "%s", LAB_USB_RECEIVER );
    else
        snprintf( path, size, "sdmc:/switch/autorun-deploy-%s.nro", lab.id );
}

/* Require the exact directory, file name, token and a single-use ticket.
 * A duplicate launch must not truncate even an incomplete set of results. */
static FILE *lab_claim( const char *nro )
{
    const char *id;
    char ticket[128], used[128], path[128], line[64], expected[64];
    size_t i, length;
    FILE *file;

    if (strncmp( nro, LAB_PREFIX, sizeof(LAB_PREFIX) - 1 )) return NULL;
    id = nro + sizeof(LAB_PREFIX) - 1;
    if (strspn( id, "0123456789abcdef" ) != LAB_ID_LEN || strcmp( id + LAB_ID_LEN, LAB_SUFFIX )) return NULL;
    snprintf( lab.id, sizeof(lab.id), "%.*s", LAB_ID_LEN, id );
    snprintf( lab.dir, sizeof(lab.dir), LAB_PREFIX "%s", lab.id );
    snprintf( ticket, sizeof(ticket), "%s/setup-request.txt", lab.dir );
    lab.setup = !access( ticket, F_OK );
    snprintf( path, sizeof(path), "%s/%s.log", lab.dir, lab.setup ? "setup" : "runtime" );
    if (!lab.setup) snprintf( ticket, sizeof(ticket), "%s/request.txt", lab.dir );
    snprintf( used, sizeof(used), "%s/%sclaimed.txt", lab.dir, lab.setup ? "setup-" : "" );
    if (!access( path, F_OK ) || !access( used, F_OK ) || !(file = fopen( ticket, "rb" ))) return NULL;
    length = fread( line, 1, sizeof(line), file );
    fclose( file );
    for (i = 0; i < sizeof(lab_cases) / sizeof(lab_cases[0]); i++)
    {
        int n = snprintf( expected, sizeof(expected), "v1 %s %s\n", lab.id, lab_cases[i].name );
        if (n <= 0 || (size_t)n != length || memcmp( line, expected, length )) continue;
        if (rename( ticket, used )) return NULL;
        lab.game = &lab_cases[i];
        if (lab.setup) snprintf( lab.target, sizeof(lab.target), WINE_DRIVE_C "/windows/autorun-setup.exe" );
        else snprintf( lab.target, sizeof(lab.target), WINE_DRIVE_C "/autorun-lab-%s/%s", lab.id, lab.game->exe );
        return fopen( path, "wb" );
    }
    return NULL;
}

/* Only the log flusher advances the script. The normal input poll must
 * acknowledge both edges, even if a game is slow to start polling. */
enum lab_event { LAB_WAIT, LAB_DOWN, LAB_UP, LAB_FINISH, LAB_TIMEOUT, LAB_UNFOCUSED };

static enum lab_event lab_advance( uint64_t ms, unsigned int frames, int focused, int sampled )
{
    if (!focused) return LAB_UNFOCUSED;
    if (ms >= 120000) return LAB_TIMEOUT;
    switch (lab.phase)
    {
    case 0:
        if (frames)
        {
            lab.due = ms + lab.game->delay_ms;
            lab.phase = 1;
        }
        break;
    case 1:
        if (ms >= lab.due)
        {
            lab.phase = 2;
            return LAB_DOWN;
        }
        break;
    case 2:
        if (sampled)
        {
            lab.phase = 3;
            return LAB_UP;
        }
        break;
    case 3:
        if (!sampled)
        {
            lab.due = ms + 4000;
            lab.phase = 4;
        }
        break;
    case 4:
        if (ms >= lab.due) return LAB_FINISH;
        break;
    }
    return LAB_WAIT;
}

#endif
