#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Private-sysroot path redirection for unprivileged headless runs.

   Xvfb invokes the compiled-in /usr/bin/xkbcomp through /bin/sh and writes its
   keymap under /tmp; WebKitGTK spawns its helper processes from a compiled-in
   directory under /usr/lib. Neither path can be populated without root, so
   these wrappers redirect the two prefixes into the caller's private tree.
   QA_XKBCOMP=/path/to/xkbcomp
   QA_TMPDIR=/path/for/xkm/files
   QA_WEBKIT_ROOT=/sysroot/usr/lib/x86_64-linux-gnu/webkit2gtk-4.1
*/
static const char *map_path(const char *path) {
    if (!path) return path;
    static __thread char buf[4096];
    const char *base = NULL;
    const char *rest = NULL;
    if (strncmp(path, "/tmp/server-", 12) == 0) {
        base = getenv("QA_TMPDIR");
        rest = path + 5;
    } else if (strncmp(path, "/usr/lib/x86_64-linux-gnu/webkit2gtk-4.1", 40) == 0) {
        base = getenv("QA_WEBKIT_ROOT");
        rest = path + 40;
    }
    if (!base || !*base) return path;
    if (rest[0] == '/') rest++;
    snprintf(buf, sizeof buf, "%s/%s", base, rest);
    return buf;
}

static const char *map_exe(const char *path) {
    const char *target = getenv("QA_XKBCOMP");
    if (target && path && strcmp(path, "/usr/bin/xkbcomp") == 0) return target;
    return map_path(path);
}

FILE *fopen(const char *path, const char *mode) {
    static FILE *(*real)(const char *, const char *);
    if (!real) real = dlsym(RTLD_NEXT, "fopen");
    return real(map_path(path), mode);
}
FILE *fopen64(const char *path, const char *mode) {
    static FILE *(*real)(const char *, const char *);
    if (!real) real = dlsym(RTLD_NEXT, "fopen64");
    return real(map_path(path), mode);
}
int open(const char *path, int flags, ...) {
    static int (*real)(const char *, int, ...);
    if (!real) real = dlsym(RTLD_NEXT, "open");
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return real(map_path(path), flags, mode);
}
int open64(const char *path, int flags, ...) {
    static int (*real)(const char *, int, ...);
    if (!real) real = dlsym(RTLD_NEXT, "open64");
    mode_t mode = 0;
    if (flags & O_CREAT) { va_list ap; va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap); }
    return real(map_path(path), flags, mode);
}
int unlink(const char *path) {
    static int (*real)(const char *);
    if (!real) real = dlsym(RTLD_NEXT, "unlink");
    return real(map_path(path));
}
int remove(const char *path) {
    static int (*real)(const char *);
    if (!real) real = dlsym(RTLD_NEXT, "remove");
    return real(map_path(path));
}
int execve(const char *path, char *const argv[], char *const envp[]) {
    static int (*real)(const char *, char *const[], char *const[]);
    if (!real) real = dlsym(RTLD_NEXT, "execve");
    return real(map_exe(path), argv, envp);
}
int execv(const char *path, char *const argv[]) {
    static int (*real)(const char *, char *const[]);
    if (!real) real = dlsym(RTLD_NEXT, "execv");
    return real(map_exe(path), argv);
}
int execvp(const char *file, char *const argv[]) {
    static int (*real)(const char *, char *const[]);
    if (!real) real = dlsym(RTLD_NEXT, "execvp");
    return real(map_exe(file), argv);
}
int posix_spawn(pid_t *pid, const char *path,
                const posix_spawn_file_actions_t *fa,
                const posix_spawnattr_t *attr,
                char *const argv[], char *const envp[]) {
    static int (*real)(pid_t *, const char *, const posix_spawn_file_actions_t *,
                       const posix_spawnattr_t *, char *const[], char *const[]);
    if (!real) real = dlsym(RTLD_NEXT, "posix_spawn");
    return real(pid, map_exe(path), fa, attr, argv, envp);
}
