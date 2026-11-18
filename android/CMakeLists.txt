cmake_minimum_required(VERSION 3.18)
project(android_playback_dependencies NONE)
if(POLICY CMP0135)
    cmake_policy(SET CMP0135 NEW)
endif()
include(ExternalProject)

# Keep each ABI's libraries private to its FFmpeg build. The two verified
# downloads can be reused by other ABIs and by offline rebuilds.
set(target_args
    -DCMAKE_TOOLCHAIN_FILE=${CMAKE_TOOLCHAIN_FILE}
    -DANDROID_ABI=${ANDROID_ABI} -DANDROID_PLATFORM=${ANDROID_PLATFORM}
    -DCMAKE_INSTALL_PREFIX=${CMAKE_INSTALL_PREFIX} -DCMAKE_INSTALL_LIBDIR=lib
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_POSITION_INDEPENDENT_CODE=ON
    -DBUILD_SHARED_LIBS=OFF)

ExternalProject_Add(xml2
    URL https://download.gnome.org/sources/libxml2/2.15/libxml2-2.15.4.tar.xz
    URL_HASH SHA256=98087fd181d9070724f3fbc65c7377db03038eb92bd882374daff44940138821
    DOWNLOAD_DIR "${ARCHIVE_CACHE}"
    CMAKE_ARGS ${target_args} -DLIBXML2_WITH_ICONV=OFF -DLIBXML2_WITH_MODULES=OFF
        -DLIBXML2_WITH_PROGRAMS=OFF -DLIBXML2_WITH_TESTS=OFF)

ExternalProject_Add(mbedtls
    URL https://github.com/Mbed-TLS/mbedtls/releases/download/mbedtls-3.6.8/mbedtls-3.6.8.tar.bz2
    URL_HASH SHA256=bc54b818e87f49c0b3281dd85d24adaede0e63b4e822e3fbd49c005a38b9595b
    DOWNLOAD_DIR "${ARCHIVE_CACHE}"
    CMAKE_ARGS ${target_args} -DENABLE_PROGRAMS=OFF -DENABLE_TESTING=OFF
        -DUSE_SHARED_MBEDTLS_LIBRARY=OFF)
