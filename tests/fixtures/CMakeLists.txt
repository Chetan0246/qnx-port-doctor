cmake_minimum_required(VERSION 3.16)
project(demo C)
add_executable(demo main.c)
# -lrt in a comment is fine
target_link_libraries(demo PRIVATE rt ${CMAKE_DL_LIBS} pthread)
set(CMAKE_C_FLAGS "${CMAKE_C_FLAGS} -fsplit-stack")
pkg_check_modules(SYSTEMD REQUIRED libsystemd)
