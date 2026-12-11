cmake_minimum_required(VERSION 3.24)
project(person-blur LANGUAGES C)

# Linux build of the Person Blur OBS filter. The macOS bundle build lives in ../CMakeLists.txt and
# is untouched. libobs headers and the link come from the installed OBS (pkg-config libobs), so
# the module matches the OBS it is installed into.
find_package(PkgConfig REQUIRED)
pkg_check_modules(LIBOBS REQUIRED libobs)
# Arch's libobs.pc reports no include directory; its headers sit directly in /usr/include/obs.
find_path(OBS_MODULE_INCLUDE_DIR obs-module.h PATH_SUFFIXES obs libobs REQUIRED)

# Static library built from ../../person-blur/capi (cargo build --release -p person-blur-capi).
set(PERSON_BLUR_CAPI_DIR "" CACHE PATH "directory holding libperson_blur_capi.a")
if(NOT PERSON_BLUR_CAPI_DIR)
  message(FATAL_ERROR "PERSON_BLUR_CAPI_DIR is required")
endif()

set(CMAKE_C_STANDARD 17)
add_library(person-blur MODULE ../src/person-blur-filter.c)
target_include_directories(person-blur PRIVATE ${LIBOBS_INCLUDE_DIRS} ${OBS_MODULE_INCLUDE_DIR}
  ${CMAKE_CURRENT_SOURCE_DIR}/../../person-blur/capi/include)
target_compile_options(person-blur PRIVATE -Wall -Wextra -Wno-unused-parameter -fPIC)
target_compile_definitions(person-blur PRIVATE HAVE_OBSCONFIG_H)
target_link_directories(person-blur PRIVATE ${PERSON_BLUR_CAPI_DIR})
target_link_libraries(person-blur PRIVATE person_blur_capi ${LIBOBS_LIBRARIES} m pthread dl)
set_target_properties(person-blur PROPERTIES PREFIX "")
