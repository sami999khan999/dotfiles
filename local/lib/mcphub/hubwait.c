/* hubwait.c — a thread's end of the agents' MCP hub: what every agent runs as its one server, `hub`.
 *
 *     hubwait <socket> <offer folder>      (compiled and started by local/bin/mcp-hub)
 *
 * It answers initialize, ping and tools/list from the files hublib.py keeps in the offer folder, and tells the agent when
 * its list changed (inotify): that's how a server added in the panel gets into a thread that is already open. A tool's call
 * goes to hub.py over the socket, connected only while it's needed. In C because every thread holds one, all day.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

typedef struct { const char *p; size_t n; } Span;
typedef struct { char *b; size_t used, room; } Buf;
typedef struct Call { char *id, *line; size_t n; struct Call *next; } Call;

static const char *sock_path, *offer;
static char folder[PATH_MAX];       /* the thread's project */
static Buf in, back;                /* from the agent, from the hub */
static Call *calls;                 /* sent to the hub and not answered yet */
static int hub = -1, ready, told;   /* told: it has asked for the tools */
static uint32_t knows;              /* the list it was given last */

static void *must(void *p) { if (!p) exit(1); return p; }

static int put(int fd, const char *p, size_t n) {
    while (n) {
        ssize_t w = write(fd, p, n);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) { if (fd == 1) exit(0); return -1; }        /* 1: the agent is gone */
        p += w; n -= (size_t)w;
    }
    return 0;
}

static void add(Buf *b, const char *p, size_t n) {
    if (b->room - b->used < n) b->b = must(realloc(b->b, b->room = b->room * 2 + n + 4096));
    memcpy(b->b + b->used, p, n);
    b->used += n;
}
static void say(Buf *b, const char *s) { add(b, s, strlen(s)); }

/* ---- JSON: only finding a key's value in an object (as in agentmux/browserwait.c) ---- */
static const char *space(const char *p, const char *e) {
    while (p < e && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) p++;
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
        else if (depth && strchr(",: \t\r\n", *p) && *p) { p++; continue; }
        else while (p < e && !(strchr(",:]}[{\" \t\r\n", *p) && *p)) p++;
        if (!depth) return p;
    }
    return NULL;
}

static int find(Span o, const char *key, Span *out) {        /* 1 found, 0 not there, -1 not an object it can read */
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

/* ---- the offer: which file is this thread's, and what's in it ---- */
static uint32_t crc(uint32_t c, const char *p, size_t n) {
    while (n--) {
        c ^= (unsigned char)*p++;
        for (int i = 0; i < 8; i++) c = (c >> 1) ^ (0xEDB88320u & -(c & 1));
    }
    return c;
}

static int above(const char *from, char *out, size_t room) {  /* the offer of from, or of the nearest folder over it */
    char dir[PATH_MAX];
    snprintf(dir, sizeof dir, "%s", from);
    for (;;) {
        snprintf(out, room, "%s/%08x.json", offer, ~crc(~0u, dir, strlen(dir)));
        if (!access(out, R_OK)) return 1;
        char *cut = strrchr(dir, '/');
        if (!cut || cut == dir) return 0;
        *cut = 0;
    }
}

static void mine(char *out, size_t room) {
    char path[PATH_MAX + 8], git[PATH_MAX];
    ssize_t n;
    int fd;
    if (above(folder, out, room)) return;
    snprintf(path, sizeof path, "%s/.git", folder);           /* a worktree: a file saying where its project is */
    if ((fd = open(path, O_RDONLY | O_CLOEXEC)) >= 0) {
        n = read(fd, git, sizeof git - 1);
        close(fd);
        if (n > 8) {
            git[n] = 0;
            char *cut = strstr(git, "/.git/worktrees/");
            if (!strncmp(git, "gitdir: ", 8) && cut) { *cut = 0; if (above(git + 8, out, room)) return; }
        }
    }
    snprintf(out, room, "%s/all.json", offer);
}

static Buf offered(int words) {      /* the tools/list result, or the servers' instructions */
    char path[PATH_MAX + 32], part[8192];
    Buf b = {0};
    ssize_t n;
    mine(path, sizeof path);
    if (words) strcpy(strrchr(path, '.'), ".words");
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) { say(&b, words ? "\"\"" : "{\"tools\":[]}"); return b; }
    while ((n = read(fd, part, sizeof part)) > 0) add(&b, part, (size_t)n);
    close(fd);
    return b;
}

/* ---- answers ---- */
static void reply(Span id, const char *kind, const char *p, size_t n) {
    Buf b = {0};
    say(&b, "{\"jsonrpc\":\"2.0\",\"id\":");
    add(&b, id.p, id.n);
    say(&b, ",\"");
    say(&b, kind);
    say(&b, "\":");
    add(&b, p, n);
    say(&b, "}\n");
    put(1, b.b, b.used);
    free(b.b);
}
static void error(Span id, const char *json) { reply(id, "error", json, strlen(json)); }

static void hello(Span id, Span params) {
    static const char *const old[] = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"};
    const char *use = "2025-06-18";
    Span v;
    Buf b = {0}, w = offered(1);
    if (params.p && find(params, "protocolVersion", &v) == 1)
        for (size_t i = 0; i < sizeof old / sizeof *old; i++) if (is(v, old[i])) use = old[i];
    say(&b, "{\"protocolVersion\":\"");
    say(&b, use);
    say(&b, "\",\"capabilities\":{\"tools\":{\"listChanged\":true}},\"serverInfo\":{\"name\":\"hub\",\"version\":\"1\"}");
    if (w.used > 2) { say(&b, ",\"instructions\":"); add(&b, w.b, w.used); }
    say(&b, "}");
    reply(id, "result", b.b, b.used);
    free(b.b);
    free(w.b);
}

static void changed(void) {          /* the offer folder did: this thread's list too? */
    static const char line[] = "{\"jsonrpc\":\"2.0\",\"method\":\"notifications/tools/list_changed\"}\n";
    Buf b = offered(0);
    uint32_t now = crc(~0u, b.b, b.used);
    free(b.b);
    if (!told || !ready || now == knows) return;
    knows = now;
    put(1, line, sizeof line - 1);
}

/* ---- the hub ---- */
static int join(void) {
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    Buf b = {0};
    if (hub >= 0) return 0;
    snprintf(a.sun_path, sizeof a.sun_path, "%s", sock_path);
    if ((hub = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0)) < 0) return -1;
    if (connect(hub, (struct sockaddr *)&a, sizeof a)) { close(hub); hub = -1; return -1; }
    say(&b, "{\"folder\":\"");
    for (const unsigned char *c = (unsigned char *)folder; *c; c++) {
        char esc[8];
        if (*c == '"' || *c == '\\' || *c < 32) { snprintf(esc, sizeof esc, "\\u%04x", *c); say(&b, esc); }
        else add(&b, (const char *)c, 1);
    }
    say(&b, "\"}\n");
    int bad = put(hub, b.b, b.used);
    free(b.b);
    back.used = 0;
    if (bad) { close(hub); hub = -1; }
    return bad;
}

static void drop(Call **at) {
    Call *c = *at;
    *at = c->next;
    free(c->id); free(c->line); free(c);
}

static void lost(int bye) {          /* it hung up. bye: it hadn't read what we just sent, so once more */
    close(hub);
    hub = -1;
    if (!calls) return;
    if (bye && !join()) {
        int bad = 0;
        for (Call *c = calls; c && !bad; c = c->next) bad = put(hub, c->line, c->n);
        if (!bad) return;
        close(hub);
        hub = -1;
    }
    while (calls) {
        error((Span){calls->id, strlen(calls->id)}, "{\"code\":-32603,\"message\":\"The MCP hub stopped during this call; it starts again at the next one.\"}");
        drop(&calls);
    }
}

static void ask(Span id, const char *line, size_t n) {
    Call *c = must(calloc(1, sizeof *c));
    c->id = must(strndup(id.p, id.n));
    c->line = must(malloc(n + 1));
    memcpy(c->line, line, n);
    c->line[n] = '\n';
    c->n = n + 1;
    c->next = calls;
    calls = c;
    if (join() || put(hub, c->line, c->n)) {
        if (hub >= 0) lost(1);       /* it was just leaving */
        else { error(id, "{\"code\":-32603,\"message\":\"The MCP hub isn't running (systemctl --user status mcphub.socket).\"}"); drop(&calls); }
    }
}

static int from_hub(const char *line, size_t n) {            /* 0: it says bye */
    Span m = {line, n}, id, x;
    if (find(m, "bye", &x) == 1) return 0;
    if (find(m, "method", &x) == 0 && find(m, "id", &id) == 1) {
        Call **at = &calls;
        while (*at && !(strlen((*at)->id) == id.n && !memcmp((*at)->id, id.p, id.n))) at = &(*at)->next;
        if (!*at) return 1;
        drop(at);
    }
    put(1, line, n + 1);             /* with its newline */
    return 1;
}

/* ---- the agent ---- */
static void from_agent(const char *line, size_t n) {
    Span m = {line, n}, method, id, params = {0}, cursor;
    if (space(line, line + n) == line + n || find(m, "method", &method) != 1) return;
    if (find(m, "params", &params) != 1) params.p = NULL;
    if (find(m, "id", &id) != 1) {
        if (is(method, "notifications/initialized")) ready = 1;
        else if (is(method, "notifications/cancelled") && hub >= 0) put(hub, line, n + 1);
        return;
    }
    if (is(method, "tools/call")) ask(id, line, n);
    else if (is(method, "tools/list")) {
        if (params.p && find(params, "cursor", &cursor) == 1 && *cursor.p == '"') { reply(id, "result", "{\"tools\":[]}", 12); return; }
        Buf b = offered(0);
        knows = crc(~0u, b.b, b.used);
        told = 1;
        reply(id, "result", b.b, b.used);
        free(b.b);
    }
    else if (is(method, "initialize")) hello(id, params);
    else if (is(method, "ping")) reply(id, "result", "{}", 2);
    else error(id, "{\"code\":-32601,\"message\":\"Method not found\"}");
}

static ssize_t fill(int fd, Buf *b) {
    if (b->room - b->used < 4096) b->b = must(realloc(b->b, b->room = b->room * 2 + 8192));
    ssize_t n = read(fd, b->b + b->used, b->room - b->used);
    if (n > 0) b->used += (size_t)n;
    return n;
}

static int lines(Buf *b, int hubs) {
    size_t from = 0;
    char *nl;
    int more = 1;
    while (more && from < b->used && (nl = memchr(b->b + from, '\n', b->used - from))) {
        size_t n = (size_t)(nl - b->b) - from;
        if (hubs) more = from_hub(b->b + from, n);
        else from_agent(b->b + from, n);
        from += n + 1;
    }
    memmove(b->b, b->b + from, b->used - from);
    b->used -= from;
    if (!b->used && b->room > 1 << 18) { free(b->b); *b = (Buf){0}; }      /* after a big one (a picture) */
    return more;
}

int main(int argc, char **argv) {
    if (argc < 3) return 2;
    sock_path = argv[1];
    offer = argv[2];
    signal(SIGPIPE, SIG_IGN);
    const char *project = getenv("CLAUDE_PROJECT_DIR");
    if (project && *project == '/') snprintf(folder, sizeof folder, "%s", project);
    else if (!getcwd(folder, sizeof folder)) strcpy(folder, "/");
    int ino = inotify_init1(IN_CLOEXEC | IN_NONBLOCK), due = 0;
    if (ino >= 0) inotify_add_watch(ino, offer, IN_MOVED_TO | IN_DELETE);
    for (;;) {
        struct pollfd p[3] = {{0, POLLIN, 0}, {ino, POLLIN, 0}, {hub, POLLIN, 0}};
        int n = poll(p, 3, due ? 150 : -1);                  /* several files change together: tell it once */
        if (n < 0 && errno != EINTR) return 1;
        if (!n && due) { due = 0; changed(); }
        if (n <= 0) continue;
        if (p[1].revents) {
            char drain[4096];
            while (read(ino, drain, sizeof drain) > 0) {}
            due = 1;
        }
        if (p[2].revents) {
            if (fill(hub, &back) <= 0) lost(0);
            else if (!lines(&back, 1)) lost(1);
        }
        if (p[0].revents) {
            if (fill(0, &in) <= 0) return 0;
            lines(&in, 0);
        }
    }
}
