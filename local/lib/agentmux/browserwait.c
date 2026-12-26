/* browserwait.c — the waiting half of the agents' browser server: what a thread that isn't using a browser holds.
 *
 *     browserwait <browsermcp.py> <server> [args…]      (compiled and started by local/bin/browser-mcp)
 *
 * It answers initialize, tools/list and ping (and server/discover, with no) from the answers browsermcp.py keeps in
 * ~/.cache/browser-mcp, and on anything else becomes browsermcp.py (exec: the same process, the same pipes), which runs the real server
 * and becomes this again once that has stopped. In C because Python alone is 5 MB, in every thread.
 *
 * What one hands the other is a memfd: the agent's initialize line, its "initialized" line (either may be
 * empty), then the input not dealt with yet. Whatever this can't read for sure, it leaves to browsermcp.py.
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct { const char *p; size_t n; } Span;

static char **args;                 /* args[1] = browsermcp.py, args[2…] = the server and its arguments */
static char *hello, *ready;         /* the two lines kept, without their newline */
static char *in; static size_t used, room;

static void put(int fd, const char *p, size_t n) {
    while (n) {
        ssize_t w = write(fd, p, n);
        if (w <= 0) exit(0);        /* the agent is gone */
        p += w; n -= (size_t)w;
    }
}

/* ---- JSON: only finding a key's value in an object ---- */
static const char *space(const char *p, const char *e) {
    while (p < e && strchr(" \t\r\n", *p) && *p) p++;
    return p;
}

static const char *skip(const char *p, const char *e) {      /* past the value at p; NULL if it isn't whole */
    int depth = 0;
    while (p < e) {
        if (*p == '"') {
            for (p++; p < e && *p != '"'; p++) if (*p == '\\') p++;
            if (p >= e) return NULL;
            p++;
        } else if (*p == '{' || *p == '[') { depth++; p++; continue; }
        else if (*p == '}' || *p == ']') { if (!depth) return NULL; depth--; p++; }
        else if (depth && strchr(",: \t", *p) && *p) { p++; continue; }
        else while (p < e && !(strchr(",:]}[{\" \t\r\n", *p) && *p)) p++;
        if (!depth) return p;
    }
    return NULL;
}

/* 1 found, 0 not there, -1 not an object it can read */
static int find(Span o, const char *key, Span *out) {
    const char *p = space(o.p, o.p + o.n), *e = o.p + o.n;
    int found = 0;
    if (p >= e || *p++ != '{') return -1;
    p = space(p, e);
    if (p < e && *p == '}') return 0;
    while (p < e && *p == '"') {
        const char *k = p, *v, *end;
        if (!(p = skip(p, e))) return -1;
        size_t kn = (size_t)(p - k);
        p = space(p, e);
        if (p >= e || *p != ':') return -1;
        v = space(p + 1, e);
        if (v >= e || !(end = skip(v, e)) || end == v) return -1;
        if (kn == strlen(key) + 2 && !memcmp(k + 1, key, kn - 2)) { *out = (Span){v, (size_t)(end - v)}; found = 1; }
        p = space(end, e);
        if (p < e && *p == '}') return found;
        if (p >= e || *p != ',') return -1;
        p = space(p + 1, e);
    }
    return -1;
}

static int is(Span s, const char *text) {
    return s.n == strlen(text) + 2 && *s.p == '"' && !memcmp(s.p + 1, text, s.n - 2);
}

/* ---- the kept answers: the file's name is browsermcp.py's Proxy.cache_path, keep them the same ---- */
static uint32_t crc(uint32_t c, const char *p, size_t n) {
    while (n--) {
        c ^= (unsigned char)*p++;
        for (int i = 0; i < 8; i++) c = (c >> 1) ^ (0xEDB88320u & -(c & 1));
    }
    return c;
}

static int kept(const char *what) {
    char path[PATH_MAX + 128], real[PATH_MAX], stamp[PATH_MAX + 96];
    struct stat st, slim;
    Span h = {hello, hello ? strlen(hello) : 0}, params, proto;
    if (!hello || find(h, "params", &params) != 1 || find(params, "protocolVersion", &proto) != 1
        || proto.n < 2 || *proto.p != '"' || memchr(proto.p, '\\', proto.n) || !realpath(args[2], real)) return -1;
    snprintf(path, sizeof path, "%s", args[1]);     /* browserslim.py, beside browsermcp.py */
    char *name = strrchr(path, '/');
    if (!name) return -1;
    snprintf(name, sizeof path - (size_t)(name - path), "/browserslim.py");
    if (stat(path, &slim)) return -1;
    for (;;) {
        char *cut = strrchr(real, '/');
        if (!cut || cut == real) return -1;
        *cut = 0;
        snprintf(path, sizeof path, "%s/package.json", real);
        if (!stat(path, &st)) break;
    }
    snprintf(stamp, sizeof stamp, "%s %lld%09ld %lld %lld%09ld", real, (long long)st.st_mtim.tv_sec, st.st_mtim.tv_nsec,
             (long long)st.st_size, (long long)slim.st_mtim.tv_sec, slim.st_mtim.tv_nsec);
    uint32_t c = crc(~0u, stamp, strlen(stamp));
    for (char **a = args + 3; *a; a++) c = crc(crc(c, "", 1), *a, strlen(*a));
    c = ~crc(crc(c, "", 1), proto.p + 1, proto.n - 2);
    const char *base = getenv("XDG_CACHE_HOME"), *home = getenv("HOME");
    if (base && *base) snprintf(path, sizeof path, "%s/browser-mcp/%08x.%s", base, c, what);
    else snprintf(path, sizeof path, "%s/.cache/browser-mcp/%08x.%s", home ? home : "", c, what);
    return open(path, O_RDONLY | O_CLOEXEC);
}

static void answer(Span id, int fd) {        /* fd: the result's JSON; -1 = {} */
    char buf[8192];
    ssize_t n;
    put(1, "{\"jsonrpc\":\"2.0\",\"id\":", 22);
    put(1, id.p, id.n);
    put(1, ",\"result\":", 10);
    if (fd < 0) put(1, "{}", 2);
    else {
        while ((n = read(fd, buf, sizeof buf)) > 0) put(1, buf, (size_t)n);
        close(fd);
    }
    put(1, "}\n", 2);
}

static void unknown(Span id) {
    static const char end[] = ",\"error\":{\"code\":-32601,\"message\":\"Method not found\"}}\n";
    put(1, "{\"jsonrpc\":\"2.0\",\"id\":", 22);
    put(1, id.p, id.n);
    put(1, end, sizeof end - 1);
}

/* ---- becoming browsermcp.py ---- */
static void hand_over(size_t from) {
    int fd = memfd_create("browser-mcp", 0), n = 0;
    char num[16], self[PATH_MAX];
    ssize_t len = readlink("/proc/self/exe", self, sizeof self - 1);
    if (fd < 0 || len < 0) exit(1);
    self[len] = 0;
    if (hello) put(fd, hello, strlen(hello));
    put(fd, "\n", 1);
    if (ready) put(fd, ready, strlen(ready));
    put(fd, "\n", 1);
    put(fd, in + from, used - from);
    lseek(fd, 0, SEEK_SET);
    snprintf(num, sizeof num, "%d", fd);
    while (args[n]) n++;
    char **v = calloc((size_t)n + 10, sizeof *v);
    if (!v) exit(1);
    char *head[] = {"/usr/bin/python3", "-I", "-S", args[1], "--waiter", self, num};
    memcpy(v, head, sizeof head);
    memcpy(v + 7, args + 2, (size_t)(n - 2) * sizeof *v);
    execv(v[0], v);
    perror("browserwait: python3");
    exit(1);
}

/* 0 = not for here */
static int handle(char *line, size_t n) {
    Span m = {line, n}, method, id, params, cursor;
    int has_method = find(m, "method", &method), has_id = find(m, "id", &id), fd;
    if (space(line, line + n) == line + n) return 1;
    if (has_method < 0 || memchr(line, 0, n)) return 0;
    if (!has_method) return 1;                      /* an answer to a server that has gone */
    if (memchr(method.p, '\\', method.n)) return 0;
    if (!has_id) {
        if (is(method, "notifications/initialized")) { free(ready); ready = strndup(line, n); }
        return 1;                                   /* the others are for a running server */
    }
    if (is(method, "ping")) { answer(id, -1); return 1; }
    if (is(method, "server/discover")) { unknown(id); return 1; }      /* newer agents ask it before initialize */
    if (is(method, "initialize")) {
        free(hello);
        hello = strndup(line, n);
        if ((fd = kept("initialize")) < 0) { free(hello); hello = NULL; return 0; }
        answer(id, fd);
        return 1;
    }
    if (is(method, "tools/list")) {
        if (find(m, "params", &params) == 1 && find(params, "cursor", &cursor) != 0) return 0;
        if ((fd = kept("tools")) < 0) return 0;
        answer(id, fd);
        return 1;
    }
    return 0;
}

static ssize_t fill(int fd) {
    if (room - used < 4096 && !(in = realloc(in, room = room * 2 + 8192))) exit(1);
    ssize_t n = read(fd, in + used, room - used);
    if (n > 0) used += (size_t)n;
    return n;
}

static void lines(void) {
    size_t from = 0;
    char *nl;
    while (from < used && (nl = memchr(in + from, '\n', used - from))) {
        if (!handle(in + from, (size_t)(nl - in) - from)) hand_over(from);
        from = (size_t)(nl - in) + 1;
    }
    if (!from) return;
    memmove(in, in + from, used - from);
    used -= from;
}

static char *kept_line(void) {              /* the first line of the input, taken out of it */
    char *nl = used ? memchr(in, '\n', used) : NULL, *s;
    if (!nl) return NULL;
    s = nl == in ? NULL : strndup(in, (size_t)(nl - in));
    used -= (size_t)(nl - in) + 1;
    memmove(in, nl + 1, used);
    return s;
}

int main(int argc, char **argv) {
    const char *from = getenv("BROWSER_MCP_FROM");      /* the memfd, when browsermcp.py became this */
    signal(SIGPIPE, SIG_DFL);
    if (argc < 3) return 2;
    args = argv;
    if (from) {
        int fd = atoi(from);
        while (fill(fd) > 0) {}
        close(fd);
        unsetenv("BROWSER_MCP_FROM");
        hello = kept_line();
        ready = kept_line();
        lines();
    }
    while (fill(0) > 0) lines();
    return 0;
}
