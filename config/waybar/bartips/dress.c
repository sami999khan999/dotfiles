/* dress.c — what the bar and its cards draw differently in the Modern style (included by bartips.c).
 *
 * The style says so itself: its waybar.css defines the colour "modern". Then the drawings get round corners, a text
 * that doesn't fit fades out instead of ending in "…" (the cards', and the window's title on the bar), and the audio
 * graph (custom/visualizer) is drawn here, as wide as GTK makes it. In Terminal none of this does anything.
 */

static gboolean modern(void) {
    static int is = -1;   /* asked once: a change of style restarts waybar */
    if (is < 0) {
        GtkWidget *w = g_object_ref_sink(gtk_label_new(NULL));
        GdkRGBA c;
        is = gtk_style_context_lookup_color(gtk_widget_get_style_context(w), "modern", &c);
        g_object_unref(w);
    }
    return is;
}

/* a rectangle's path; in Modern its corners are round, r at most (99: a pill) */
static void shape(cairo_t *cr, double x, double y, double w, double h, double r) {
    r = modern() ? MIN(r, MIN(w, h) / 2) : 0;
    if (r <= 0) {
        cairo_rectangle(cr, x, y, w, h);
        return;
    }
    cairo_new_sub_path(cr);
    cairo_arc(cr, x + w - r, y + r, r, -G_PI / 2, 0);
    cairo_arc(cr, x + w - r, y + h - r, r, 0, G_PI / 2);
    cairo_arc(cr, x + r, y + h - r, r, G_PI / 2, G_PI);
    cairo_arc(cr, x + r, y + r, r, G_PI, 3 * G_PI / 2);
    cairo_close_path(cr);
}

/* w's box inside its margin with the CSS background drawn; returns the content's (inside border and padding) */
static GdkRectangle css_box(GtkWidget *w, cairo_t *cr) {
    GtkStyleContext *sc = gtk_widget_get_style_context(w);
    GtkStateFlags st = gtk_style_context_get_state(sc);
    GtkBorder m, b, p;
    gtk_style_context_get_margin(sc, st, &m);
    gtk_style_context_get_border(sc, st, &b);
    gtk_style_context_get_padding(sc, st, &p);
    int W = gtk_widget_get_allocated_width(w) - m.left - m.right, H = gtk_widget_get_allocated_height(w) - m.top - m.bottom;
    gtk_render_background(sc, cr, m.left, m.top, W, H);
    gtk_render_frame(sc, cr, m.left, m.top, W, H);
    GdkRectangle in = {m.left + b.left + p.left, m.top + b.top + p.top,
                       MAX(0, W - b.left - b.right - p.left - p.right), MAX(0, H - b.top - b.bottom - p.top - p.bottom)};
    return in;
}

/* A value's name ("temperature") as the style writes it: with a capital in Modern. Free it. */
static gchar *worded(const char *s) {
    gchar *t = g_strdup(s ? s : "");
    if (modern()) *t = g_ascii_toupper(*t);
    return t;
}

/* A part of a whole (Apps, Cache, Buffers): in Modern steps of one colour, amber and green being for states */
static const char *part_colour(const char *name) {
    if (!modern()) return name;
    return !g_strcmp0(name, "amber") ? "part2" : !g_strcmp0(name, "green") ? "part3" : name;
}

/* ---- text that doesn't fit ------------------------------------------------------------------------ */

#define FADE 28   /* px over which a cut text goes */

/* A label GTK would end in "…": the whole text instead, fading out where the room ends. One that fits is GTK's. */
static gboolean faded_draw(GtkWidget *w, cairo_t *cr, gpointer d) {
    PangoLayout *l = gtk_label_get_layout(GTK_LABEL(w));
    if (!pango_layout_is_ellipsized(l)) return FALSE;
    int x, y;
    GtkAllocation at;
    gtk_label_get_layout_offsets(GTK_LABEL(w), &x, &y);
    gtk_widget_get_allocation(w, &at);
    GdkRectangle in = css_box(w, cr);
    l = pango_layout_copy(l);
    pango_layout_set_ellipsize(l, PANGO_ELLIPSIZE_NONE);
    pango_layout_set_width(l, -1);
    GdkRGBA c;
    GtkStyleContext *sc = gtk_widget_get_style_context(w);
    gtk_style_context_get_color(sc, gtk_style_context_get_state(sc), &c);
    double fade = MIN(FADE, in.width / 2.0), end = in.x + in.width;
    cairo_save(cr);
    cairo_rectangle(cr, in.x, 0, in.width, at.height);
    cairo_clip(cr);
    cairo_push_group(cr);
    gdk_cairo_set_source_rgba(cr, &c);
    cairo_move_to(cr, in.x, y - at.y);
    pango_cairo_show_layout(cr, l);
    cairo_pop_group_to_source(cr);
    cairo_pattern_t *mask = cairo_pattern_create_linear(end - fade, 0, end, 0);
    cairo_pattern_add_color_stop_rgba(mask, 0, 0, 0, 0, 1);
    cairo_pattern_add_color_stop_rgba(mask, 1, 0, 0, 0, 0);
    cairo_mask(cr, mask);
    cairo_pattern_destroy(mask);
    cairo_restore(cr);
    g_object_unref(l);
    return TRUE;
}

static void fades(GtkWidget *label) {
    if (modern()) g_signal_connect(label, "draw", G_CALLBACK(faded_draw), NULL);
}

/* ---- the audio graph ------------------------------------------------------------------------------ */

#define LEVELS 64   /* visualizer.py's RAW_BARS */

/* the loudest of the levels that fall in part i of n, or between two of them where there are fewer than parts */
static double level_at(const double *v, int i, int n) {
    if (n <= LEVELS) {
        double top = 0;
        for (int k = i * LEVELS / n; k < MAX((i + 1) * LEVELS / n, i * LEVELS / n + 1); k++) top = MAX(top, v[k]);
        return top;
    }
    double at = (double)i / (n - 1) * (LEVELS - 1);
    int k = MIN((int)at, LEVELS - 2);
    return v[k] + (v[k + 1] - v[k]) * (at - k);
}

/* "wave", as visualizer.py's: three sine waves added up, for the bass, the mids and the treble */
static void wave_path(cairo_t *cr, const double *v, GdkRectangle in) {
    static const struct { int lo, hi; double waves, drift; } W[] = {{0, 8, 1.5, .35}, {8, 28, 4, -.8}, {28, 64, 9, 1.6}};
    static double height[3];
    double t = g_get_monotonic_time() / 1e6, sum = 0;
    for (int i = 0; i < 3; i++) {
        double mean = 0;
        for (int k = W[i].lo; k < W[i].hi; k++) mean += v[k] / (W[i].hi - W[i].lo);
        height[i] += (mean - height[i]) * .25;
        sum += height[i];
    }
    double loud = MIN(1, .15 + sum / 1.2) / MAX(sum, .001) * (in.height - 3) / 2, mid = in.y + in.height / 2.0;
    for (int x = 0; x <= in.width; x += 2) {
        double y = 0, u = (double)x / MAX(1, in.width);
        for (int i = 0; i < 3; i++) y += height[i] * sin(2 * G_PI * (W[i].waves * u + fmod(W[i].drift * t, 1)));
        cairo_line_to(cr, in.x + x, mid - y * loud * sin(G_PI * u));   /* still at both ends */
    }
}

static double levels[LEVELS];   /* the sound now, 0-1 */
static GtkWidget *graph;        /* the visualizer's label (weak) */

/* visualizer.py's levels, a byte each, on a socket of this waybar's: as the module's text, every frame laid the whole
   bar out again (twice the CPU); this way only the graph is drawn. Its name goes to the modules' scripts by their
   environment, so bartips is the first module of the bar (config.jsonc). */
static gboolean graph_heard(gint fd, GIOCondition c, gpointer d) {
    guint8 b[LEVELS];
    gboolean got = FALSE;
    while (recv(fd, b, sizeof b, MSG_DONTWAIT) == sizeof b) got = TRUE;   /* the newest, if some waited */
    if (!got) return G_SOURCE_CONTINUE;
    for (int i = 0; i < LEVELS; i++) levels[i] = b[i] / 255.0;
    if (graph) gtk_widget_queue_draw(graph);
    return G_SOURCE_CONTINUE;
}

static void graph_listen(void) {
    struct sockaddr_un at = {.sun_family = AF_UNIX};
    gchar *name = g_strdup_printf("bartips-graph-%d", getpid());
    int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    g_strlcpy(at.sun_path + 1, name, sizeof at.sun_path - 1);   /* a leading NUL: no file to leave behind */
    if (fd >= 0 && !bind(fd, (struct sockaddr *)&at, offsetof(struct sockaddr_un, sun_path) + 1 + strlen(name))) {
        g_setenv("BARTIPS_GRAPH", name, TRUE);
        g_unix_fd_add(fd, G_IO_IN, graph_heard, NULL);
    }
    g_free(name);
}

static gboolean graph_draw(GtkWidget *w, cairo_t *cr, gpointer d) {
    const double *v = levels;
    GtkStyleContext *sc = gtk_widget_get_style_context(w);
    GdkRectangle in = css_box(w, cr);
    if (in.width < 12) return TRUE;
    GdkRGBA c;
    gtk_style_context_get_color(sc, gtk_style_context_get_state(sc), &c);
    gdk_cairo_set_source_rgba(cr, &c);
    if (gtk_style_context_has_class(sc, "wave")) {
        cairo_set_line_width(cr, 1.75);
        cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
        cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
        wave_path(cr, v, in);
        cairo_stroke(cr);
        return TRUE;
    }
    if (gtk_style_context_has_class(sc, "solid")) {   /* one shape under a line */
        int n = MAX(2, in.width / 6);
        double step = (double)in.width / (n - 1), px = in.x, py = 0;
        for (int fill = 1; fill >= 0; fill--) {
            for (int i = 0; i < n; i++) {
                double x = in.x + i * step, y = in.y + in.height - 1 - level_at(v, i, n) * (in.height - 2);
                if (!i) cairo_move_to(cr, x, y);
                else cairo_curve_to(cr, (px + x) / 2, py, (px + x) / 2, y, x, y);
                px = x; py = y;
            }
            if (fill) {
                cairo_line_to(cr, in.x + in.width, in.y + in.height);
                cairo_line_to(cr, in.x, in.y + in.height);
                cairo_close_path(cr);
                cairo_set_source_rgba(cr, c.red, c.green, c.blue, c.alpha * .25);
                cairo_fill(cr);
                gdk_cairo_set_source_rgba(cr, &c);
            } else {
                cairo_set_line_width(cr, 1.5);
                cairo_stroke(cr);
            }
        }
        return TRUE;
    }
    gboolean mirror = gtk_style_context_has_class(sc, "mirror"), dots = gtk_style_context_has_class(sc, "dots");
    int bar = 3, pitch = 5, n = MAX(1, (in.width + pitch - bar) / pitch);
    double x0 = in.x + (in.width - (n * pitch - (pitch - bar))) / 2;   /* on whole pixels, the rest shared by both ends */
    for (int i = 0; i < n; i++) {
        int half = (n + 1) / 2, from = i < n / 2 ? n / 2 - 1 - i : i - n / 2;   /* mirror: the bass in the middle */
        double f = mirror ? level_at(v, from, half) : level_at(v, i, n), x = x0 + i * pitch;
        if (dots) {
            int rows = in.height / 5, lit = (int)ceil(f * rows);
            for (int r = 0; r < rows; r++) {
                cairo_set_source_rgba(cr, c.red, c.green, c.blue, c.alpha * (r < lit ? 1 : r ? 0 : .3));
                cairo_arc(cr, x + 1.5, in.y + in.height - 2 - r * 5, 1.5, 0, 2 * G_PI);
                cairo_fill(cr);
            }
            continue;
        }
        double h = MAX(bar, round(f * in.height));   /* silent, a dot */
        shape(cr, x, mirror ? in.y + (in.height - h) / 2 : in.y + in.height - h, bar, h, 99);
    }
    cairo_fill(cr);
    return TRUE;
}

/* A chip under the pointer (PRELIGHT) or pressed (ACTIVE). waybar marks the event box's child, but its custom modules,
   most of the bar, keep their label a box deeper: their :hover did nothing. w: that child; not into another module. */
static void chip_state(GtkWidget *w, GtkStateFlags flag, gboolean on) {
    if (!modern() || !w) return;
    if (GTK_IS_EVENT_BOX(w)) w = gtk_bin_get_child(GTK_BIN(w));
    if (GTK_IS_LABEL(w)) {
        if (on) gtk_widget_set_state_flags(w, flag, FALSE);
        else gtk_widget_unset_state_flags(w, flag);
    } else if (GTK_IS_BOX(w)) {
        GList *kids = gtk_container_get_children(GTK_CONTAINER(w)), *l;
        for (l = kids; l; l = l->next)
            if (GTK_IS_LABEL(l->data)) chip_state(l->data, flag, on);
        g_list_free(kids);
    }
}

static GtkWidget *text(const char *markup, const char *cls);   /* bartips.c */
static void add_rule(GtkWidget *box);

/* ---- room for everything ------------------------------------------------------------------------------ */

/* The stats that step aside when the bar is full (a small screen with a download, the phone, a warning… all at once),
   first to go first; one that warns stays, and one that's gone is a row of the processor's card. Before that the graph
   and the title shrink. Its contents are hidden, not its event box: waybar shows that again on every update. */
#define TITLE_ROOM 40    /* px more than the left side's least, where the title has a few characters */
#define GRAPH_LEAST 70
static struct { const char *name, *what; GtkWidget *label, *inner; int width; gboolean gone; } spare[] = {
    {"custom-fps", "frames a second"}, {"temperature", NULL}, {"custom-storage", "storage"}, {"custom-gpu", "graphics"}};
static GtkWidget *bar_left, *bar_right;   /* temperature: the card has it already */
static guint fit_soon;

static int natural_width(GtkWidget *w, gboolean least) {
    int min, nat;
    gtk_widget_get_preferred_width(w, &min, &nat);
    return least ? min : nat;
}

static gboolean fit(gpointer d) {
    fit_soon = 0;
    int over = natural_width(bar_left, TRUE) + TITLE_ROOM + natural_width(bar_right, FALSE)
               - gtk_widget_get_allocated_width(gtk_widget_get_toplevel(bar_right));
    if (graph && gtk_widget_get_mapped(graph)) over -= MAX(0, natural_width(graph, FALSE) - GRAPH_LEAST);
    for (guint i = 0; i < G_N_ELEMENTS(spare); i++)
        if (spare[i].gone) over += spare[i].width;   /* as if they all showed */
    for (guint i = 0; i < G_N_ELEMENTS(spare); i++) {
        if (!spare[i].label) continue;
        GtkStyleContext *sc = gtk_widget_get_style_context(spare[i].label);
        gboolean warns = gtk_style_context_has_class(sc, "alert") || gtk_style_context_has_class(sc, "critical");
        if (!spare[i].gone) spare[i].width = natural_width(spare[i].inner, FALSE);
        gboolean go = over > 0 && !warns && spare[i].width > 0;
        if (go) over -= spare[i].width;
        if (go != spare[i].gone) {
            spare[i].gone = go;
            gtk_widget_set_visible(spare[i].inner, !go);
        }
    }
    return G_SOURCE_REMOVE;
}

static void fit_later(void) {
    if (!fit_soon) fit_soon = g_idle_add(fit, NULL);
}

static void right_moved(GtkWidget *w, GdkRectangle *at, gpointer d) {
    static int x = -1;
    if (at->x != x) fit_later();   /* not when it's laid out again as it was */
    x = at->x;
}

/* a workspace more or less */
static void row_grew(GtkWidget *w, GdkRectangle *at, gpointer d) {
    static int width = -1;
    if (at->width != width) fit_later();
    width = at->width;
}

static void keep_room(GtkWidget *bar) {
    GtkWidget *w = find_named(bar, "custom-power"), *title = find_named(bar, "custom-window");
    for (; w && !gtk_style_context_has_class(gtk_widget_get_style_context(w), "modules-right"); w = gtk_widget_get_parent(w));
    for (; title && !gtk_style_context_has_class(gtk_widget_get_style_context(title), "modules-left"); title = gtk_widget_get_parent(title));
    if (!w || !title) return;
    bar_right = w;
    bar_left = title;
    for (guint i = 0; i < G_N_ELEMENTS(spare); i++) {
        GtkWidget *in = find_named(bar, spare[i].name);
        if (!in || !GTK_IS_LABEL(in)) continue;   /* switched off in Settings */
        spare[i].label = in;
        while (gtk_widget_get_parent(in) && !GTK_IS_EVENT_BOX(gtk_widget_get_parent(in))) in = gtk_widget_get_parent(in);
        spare[i].inner = in;
    }
    g_signal_connect(bar_right, "size-allocate", G_CALLBACK(right_moved), NULL);
    fit_later();
}

/* the values of those that are gone, for the processor's card (cards.c) */
static void quiet_rows(GtkWidget *into) {
    GtkWidget *grid = gtk_grid_new();
    int n = 0;
    gtk_grid_set_column_spacing(GTK_GRID(grid), 12);
    gtk_grid_set_row_spacing(GTK_GRID(grid), 5);
    for (guint i = 0; i < G_N_ELEMENTS(spare); i++) {
        if (!spare[i].gone || !spare[i].what) continue;
        const char *s = gtk_label_get_text(GTK_LABEL(spare[i].label));
        while (*s && !g_ascii_isdigit(*s)) s = g_utf8_next_char(s);   /* past the icon */
        if (!*s) continue;
        gchar *what = worded(spare[i].what), *value = g_strdup(s), *end = strstr(value, "\u2007");
        if (end) *end = 0;   /* bartip.chip's room for more digits */
        GtkWidget *a = text(what, "bartip-kv-what"), *b = text(value, "bartip-kv-value");
        gtk_label_set_xalign(GTK_LABEL(b), 1);
        gtk_widget_set_hexpand(b, TRUE);
        gtk_grid_attach(GTK_GRID(grid), a, 0, n, 1, 1);
        gtk_grid_attach(GTK_GRID(grid), b, 1, n++, 1, 1);
        g_free(what);
        g_free(value);
    }
    if (n) add_rule(into);
    gtk_box_pack_start(GTK_BOX(into), grid, FALSE, FALSE, 0);
}

/* ---- the current workspace's tile ------------------------------------------------------------------------ */

/* It slides to the workspace you go to, so it's drawn on the row, under the icons, not by their CSS. It moves only when
   the workspace changes: a tick callback for SLIDE_MS, then nothing. */
#define SLIDE_MS 160.0
static struct { double x, w, from_x, from_w, to_x, to_w; gint64 start; guint tick; gboolean seen; } tile;

static gboolean tile_step(GtkWidget *row, GdkFrameClock *clock, gpointer d) {
    double t = CLAMP((gdk_frame_clock_get_frame_time(clock) - tile.start) / 1000.0 / SLIDE_MS, 0, 1), e = 1 - pow(1 - t, 3);
    tile.x = tile.from_x + (tile.to_x - tile.from_x) * e;
    tile.w = tile.from_w + (tile.to_w - tile.from_w) * e;
    gtk_widget_queue_draw(row);
    if (t < 1) return G_SOURCE_CONTINUE;
    tile.tick = 0;
    return G_SOURCE_REMOVE;
}

static GtkWidget *active_label(GtkWidget *w) {
    if (GTK_IS_LABEL(w))
        return gtk_widget_get_mapped(w) && gtk_style_context_has_class(gtk_widget_get_style_context(w), "active") ? w : NULL;
    if (!GTK_IS_CONTAINER(w)) return NULL;
    GList *kids = gtk_container_get_children(GTK_CONTAINER(w)), *l;
    GtkWidget *hit = NULL;
    for (l = kids; l && !hit; l = l->next) hit = active_label(l->data);
    g_list_free(kids);
    return hit;
}

static gboolean tile_draw(GtkWidget *row, cairo_t *cr, gpointer d) {
    GtkWidget *now = active_label(row);
    int x, y;
    if (!now || !gtk_widget_translate_coordinates(now, row, 0, 0, &x, &y)) return FALSE;   /* a workspace without a button */
    GtkStyleContext *sc = gtk_widget_get_style_context(now);
    GtkBorder m;
    gtk_style_context_get_margin(sc, gtk_style_context_get_state(sc), &m);
    double tx = x + m.left, tw = gtk_widget_get_allocated_width(now) - m.left - m.right;
    if (tx != tile.to_x || tw != tile.to_w) {
        gboolean moves = TRUE;
        g_object_get(gtk_widget_get_settings(row), "gtk-enable-animations", &moves, NULL);
        tile.to_x = tx, tile.to_w = tw;
        if (!tile.seen || !moves) tile.x = tx, tile.w = tw;
        else {
            tile.from_x = tile.x, tile.from_w = tile.w;   /* from where it is, halfway too */
            tile.start = gdk_frame_clock_get_frame_time(gtk_widget_get_frame_clock(row));
            if (!tile.tick) tile.tick = gtk_widget_add_tick_callback(row, tile_step, NULL, NULL);
        }
        tile.seen = TRUE;
    }
    GdkRGBA c;
    if (!gtk_style_context_lookup_color(sc, "here", &c)) return FALSE;
    gdk_cairo_set_source_rgba(cr, &c);
    shape(cr, tile.x, y + m.top, tile.w, gtk_widget_get_allocated_height(now) - m.top - m.bottom, 6);
    cairo_fill(cr);
    return FALSE;
}

/* w just left of beside, in its box. waybar packs the right side from its end: there a later place is further left. */
static void pack_left_of(GtkWidget *w, GtkWidget *beside) {
    GtkBox *box = GTK_BOX(gtk_widget_get_parent(beside));
    GtkPackType from;
    int at;
    gtk_container_child_get(GTK_CONTAINER(box), beside, "position", &at, "pack-type", &from, NULL);
    if (from == GTK_PACK_END) gtk_box_pack_end(box, w, FALSE, FALSE, 0);
    else gtk_box_pack_start(box, w, FALSE, FALSE, 0);
    gtk_box_reorder_child(box, w, from == GTK_PACK_END ? at + 1 : at);
}

/* The audio graph goes beside the play button, whose sound it draws: config.jsonc has it at the end of the left side,
   where Terminal's fills the gap. */
static void graph_beside_play(GtkWidget *bar, GtkWidget *drawn) {
    GtkWidget *play = find_named(bar, "mpris"), *box = drawn, *right = play;
    while (box && !GTK_IS_EVENT_BOX(box)) box = gtk_widget_get_parent(box);
    while (right && !(gtk_widget_get_parent(right) && gtk_style_context_has_class(
               gtk_widget_get_style_context(gtk_widget_get_parent(right)), "modules-right"))) right = gtk_widget_get_parent(right);
    if (!box || !right) return;
    g_object_ref(box);
    gtk_container_remove(GTK_CONTAINER(gtk_widget_get_parent(box)), box);
    pack_left_of(box, right);
    g_object_unref(box);
}

/* ---- the lines between groups --------------------------------------------------------------------------- */

/* One before each group, there while something of the group shows (waybar hides an empty module's event box). With every
   chip as wide around its icon (waybar.css), that makes all the gaps equal, whatever shows. */
static const struct { const char *of[7]; } groups[] = {   /* their modules, from the left */
    {{"wsbuttons"}},
    {{"custom-wsgroups", "custom-window"}},
    {{"custom-visualizer"}},   /* its own: the line at the play button stays where it is as the graph comes and goes */
    {{"mpris"}},
    {{"custom-mirror", "custom-lsend", "custom-downloads", "custom-agentmux", "custom-codesync", "custom-hub"}},
    {{"stats"}},
    {{"custom-clock"}},
    {{"custom-notifications", "custom-load", "custom-idle-indicator", "custom-power"}}};

/* a group's line shows while one of its modules takes room: visible isn't enough, a stopped player (a Chrome tab
   with a paused video it let go) is visible with no width, and its line stood beside the next group's: two lines */
static gboolean takes_room(GtkWidget *w) {
    return gtk_widget_get_visible(w) && gtk_widget_get_allocated_width(w) > 1;
}

static void line_check(GtkWidget *w, gpointer line) {
    gboolean any = FALSE;
    for (GList *l = g_object_get_data(line, "group"); l; l = l->next) any |= takes_room(l->data);
    if (gtk_widget_get_visible(line) != any) gtk_widget_set_visible(line, any);   /* its width doesn't move theirs */
}

static void kid_sized(GtkWidget *w, GdkRectangle *r, gpointer line) {
    line_check(w, line);
}

static void group_lines(GtkWidget *bar) {
    for (guint i = 0; i < G_N_ELEMENTS(groups); i++) {
        GtkWidget *line = gtk_box_new(GTK_ORIENTATION_VERTICAL, 0), *first = NULL;
        GList *kids = NULL;
        gtk_style_context_add_class(gtk_widget_get_style_context(line), "group-line");
        for (int j = 0; groups[i].of[j]; j++) {
            GtkWidget *w = find_named(bar, groups[i].of[j]), *up;
            while (w && (up = gtk_widget_get_parent(w)) && !gtk_style_context_has_class(gtk_widget_get_style_context(up), "modules-left")
                   && !gtk_style_context_has_class(gtk_widget_get_style_context(up), "modules-right")) w = up;
            if (!w || !gtk_widget_get_parent(w)) continue;
            if (!first) first = w;
            kids = g_list_prepend(kids, w);
            g_signal_connect(w, "show", G_CALLBACK(line_check), line);
            g_signal_connect(w, "hide", G_CALLBACK(line_check), line);
            g_signal_connect(w, "size-allocate", G_CALLBACK(kid_sized), line);   /* emptied or filled */
        }
        if (!first) {
            gtk_widget_destroy(g_object_ref_sink(line));
            g_object_unref(line);
            continue;
        }
        g_object_set_data(G_OBJECT(line), "group", kids);   /* for as long as the bar */
        pack_left_of(line, first);
        line_check(NULL, line);
    }
}

/* the bar's own labels, once it's built */
static void dress(GtkWidget *bar) {
    if (!modern()) return;
    GtkWidget *title = find_named(bar, "custom-window"), *drawn = find_named(bar, "custom-visualizer");
    if (title && GTK_IS_LABEL(title)) fades(title);
    keep_room(bar);
    GtkWidget *row = find_named(bar, "wsbuttons");
    if (row) g_signal_connect(row, "draw", G_CALLBACK(tile_draw), NULL);
    if (row) g_signal_connect(row, "size-allocate", G_CALLBACK(row_grew), NULL);
    if (!drawn || !GTK_IS_LABEL(drawn)) {
        group_lines(bar);
        return;
    }
    g_set_weak_pointer(&graph, drawn);
    g_signal_connect(drawn, "draw", G_CALLBACK(graph_draw), NULL);
    graph_beside_play(bar, drawn);
    group_lines(bar);
}
