/* Exercise the NRO's real ticket parser and timing on an empty temporary disk. */
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <sys/stat.h>
#define WINE_DRIVE_C "sdmc:/switch/wine/drive_c"
#include "../../horizon-wine/source/device_lab.h"

#define TOKEN "0123456789abcdef"
#define DIR LAB_PREFIX TOKEN
#define NRO DIR LAB_SUFFIX

static void request( const char *line )
{
    FILE *file = fopen( DIR "/request.txt", "wb" );
    assert( file );
    fputs( line, file );
    assert( !fclose( file ) );
}

int main( void )
{
    FILE *log;
    char relay[128];
    assert( !mkdir( "sdmc:", 0700 ) );
    assert( !mkdir( "sdmc:/switch", 0700 ) );
    assert( !mkdir( DIR, 0700 ) );
    assert( !lab_claim( "sdmc:/switch/wine/wine-nx-runtime.nro" ) );
    assert( !lab_claim( NRO ) );
    request( "v1 0123456789abcde0 cave\n" );
    assert( !lab_claim( NRO ) );
    request( "v1 " TOKEN " ../game\n" );
    assert( !lab_claim( NRO ) );
    request( "v1 " TOKEN " cave\nextra\n" );
    assert( !lab_claim( NRO ) );
    request( "v1 " TOKEN " cave\n" );
    assert( !lab_claim( DIR "0" LAB_SUFFIX ) );
    assert( !lab_claim( DIR "/other.nro" ) );
    log = lab_claim( NRO );
    assert( log && !strcmp( lab.target, WINE_DRIVE_C "/autorun-lab-" TOKEN "/Doukutsu.exe" ) );
    lab_return_path( relay, sizeof(relay) );
    assert( !strcmp( relay, "sdmc:/switch/autorun-deploy-" TOKEN ".nro" ) );
    FILE *marker = fopen( DIR "/usb.txt", "wb" );
    assert( marker && !fclose( marker ) );
    lab_return_path( relay, sizeof(relay) );
    assert( !strcmp( relay, LAB_USB_RECEIVER ) );
    fputs( "original", log );
    fclose( log );
    request( "v1 " TOKEN " mines\n" );
    assert( !lab_claim( NRO ) );
    log = fopen( DIR "/runtime.log", "rb" );
    assert( log && fgetc( log ) == 'o' );
    fclose( log );
    assert( lab_advance( 10000, 0, 1, 0 ) == LAB_WAIT );
    assert( lab_advance( 11000, 1, 1, 0 ) == LAB_WAIT );
    assert( lab_advance( 24999, 1, 1, 0 ) == LAB_WAIT );
    assert( lab_advance( 25000, 2, 1, 0 ) == LAB_DOWN );
    assert( lab_advance( 25200, 2, 1, 0 ) == LAB_WAIT );
    assert( lab_advance( 25400, 3, 1, 1 ) == LAB_UP );
    assert( lab_advance( 25600, 4, 1, 1 ) == LAB_WAIT );
    assert( lab_advance( 26000, 4, 1, 0 ) == LAB_WAIT );
    assert( lab_advance( 29999, 4, 1, 0 ) == LAB_WAIT );
    assert( lab_advance( 30000, 5, 1, 0 ) == LAB_FINISH );
    lab.phase = 0;
    assert( lab_advance( 120000, 0, 1, 0 ) == LAB_TIMEOUT );
    assert( lab_advance( 22000, 3, 0, 0 ) == LAB_UNFOCUSED );
    assert( !rename( DIR "/request.txt", DIR "/setup-request.txt" ) );
    log = lab_claim( NRO );
    assert( log && lab.setup && !strcmp( lab.target, WINE_DRIVE_C "/windows/autorun-setup.exe" ) );
    lab_return_path( relay, sizeof(relay) );
    assert( !strcmp( relay, "sdmc:/switch/autorun-deploy-" TOKEN ".nro" ) );
    fclose( log );
    assert( !lab_claim( NRO ) );
    puts( "Lab ticket and timeline tests passed" );
    return 0;
}
