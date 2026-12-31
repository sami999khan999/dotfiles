/* video.c — the video a Chrome tab plays, in the player's card, included by media.c.
 *
 * Small JPEGs over a socket from local/lib/cardvideo/host.py (from the Desktop Companion extension, local/lib/chrome/video.js).
 * The socket is only there while a tab with a video is heard, and pictures are taken only while a card is connected, which
 * is while it's on screen. Until the first one comes, the cover is drawn in its place; paused, the last one stays.
 */
#include <errno.h>
#include <fcntl.h>
#include <turbojpeg.h>

#define VIDEO_W 300
#define VIDEO_H 169
#define PICTURE_MAX (1 << 20)   /* bytes: more isn't one of ours */

static struct {
    GtkWidget *area;          /* weak: gone when the card is rebuilt */
    cairo_surface_t *shot;    /* the picture shown */
    GByteArray *in;
    tjhandle jpeg;
    guint watch;              /* the socket's source; 0: not connected */
    int fd;
    gboolean had;             /* the card shown has a place for it */
} video;

static void video_leave(void) {
    if (!video.watch) return;
    g_source_remove(video.watch);
    video.watch = 0;
    close(video.fd);
}

static void video_decode(const guchar *data, gulong size) {
    int w, h, sub, space;
    if (!video.jpeg) video.jpeg = tjInitDecompress();
    if (!video.jpeg || tjDecompressHeader3(video.jpeg, data, size, &w, &h, &sub, &space) || w < 1 || h < 1 || w > 1024 || h > 1024) return;
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, w, h);
    if (cairo_surface_status(s) != CAIRO_STATUS_SUCCESS
        || tjDecompress2(video.jpeg, data, size, cairo_image_surface_get_data(s), w, cairo_image_surface_get_stride(s), h,
                         G_BYTE_ORDER == G_LITTLE_ENDIAN ? TJPF_BGRX : TJPF_XRGB, TJFLAG_FASTDCT)) {
        cairo_surface_destroy(s);
        return;
    }
    cairo_surface_mark_dirty(s);
    if (video.shot) cairo_surface_destroy(video.shot);
    video.shot = s;
    if (video.area) gtk_widget_queue_draw(video.area);
}

static gboolean video_read(gint fd, GIOCondition c, gpointer d) {
    static guchar buf[1 << 16];
    gssize n;
    gboolean over = FALSE;
    while ((n = read(fd, buf, sizeof buf)) > 0) g_byte_array_append(video.in, buf, n);
    if (n == 0 || (n < 0 && errno != EAGAIN && errno != EINTR)) over = TRUE;
    guint at = 0, last = 0, size = 0;   /* only the newest whole picture is drawn */
    while (video.in->len - at >= 4) {
        guint32 len;
        memcpy(&len, video.in->data + at, 4);
        len = GUINT32_FROM_BE(len);
        if (len > PICTURE_MAX) { over = TRUE; break; }
        if (video.in->len - at - 4 < len) break;
        last = at + 4; size = len;
        at += 4 + len;
    }
    if (size) video_decode(video.in->data + last, size);
    if (at) g_byte_array_remove_range(video.in, 0, at);
    if (!over) return G_SOURCE_CONTINUE;
    close(fd);
    video.watch = 0;
    return G_SOURCE_REMOVE;
}

/* TRUE: connected (now, or already) */
static gboolean video_join(void) {
    if (video.watch) return TRUE;
    struct sockaddr_un to = {.sun_family = AF_UNIX};
    g_snprintf(to.sun_path, sizeof to.sun_path, "%s/card-video.sock", g_get_user_runtime_dir());
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) return FALSE;
    if (connect(fd, (struct sockaddr *)&to, sizeof to)) { close(fd); return FALSE; }
    if (!video.in) video.in = g_byte_array_new();
    g_byte_array_set_size(video.in, 0);
    video.fd = fd;
    video.watch = g_unix_fd_add(fd, G_IO_IN | G_IO_HUP | G_IO_ERR, video_read, NULL);
    return TRUE;
}

/* the picture whole (a tall one between black sides); the cover fills the place, cut at its edges */
static gboolean video_draw(GtkWidget *w, cairo_t *cr, gpointer cover) {
    double W = gtk_widget_get_allocated_width(w), H = gtk_widget_get_allocated_height(w);
    if (modern()) shape(cr, 0, 0, W, H, 8);
    else cairo_rectangle(cr, 0, 0, W, H);
    cairo_clip(cr);
    cairo_set_source_rgb(cr, 0, 0, 0);
    cairo_paint(cr);
    double pw, ph;
    if (video.shot) {
        pw = cairo_image_surface_get_width(video.shot); ph = cairo_image_surface_get_height(video.shot);
    } else if (cover) {
        pw = gdk_pixbuf_get_width(cover); ph = gdk_pixbuf_get_height(cover);
    } else {
        return TRUE;
    }
    if (!video.shot && pw == ph && pw <= 256) {   /* the browser's own logo (no cover): small, in the middle */
        double s = MIN(1, 64 / pw);
        cairo_translate(cr, (W - pw * s) / 2, (H - ph * s) / 2);
        cairo_scale(cr, s, s);
        gdk_cairo_set_source_pixbuf(cr, cover, 0, 0);
        cairo_paint(cr);
        return TRUE;
    }
    double k = video.shot ? MIN(W / pw, H / ph) : MAX(W / pw, H / ph);
    if (video.shot && MAX(W / pw, H / ph) < k * 1.03) k = MAX(W / pw, H / ph);   /* no hairline of black by a rounding */
    cairo_translate(cr, (W - pw * k) / 2, (H - ph * k) / 2);
    cairo_scale(cr, k, k);
    if (video.shot) cairo_set_source_surface(cr, video.shot, 0, 0);
    else gdk_cairo_set_source_pixbuf(cr, cover, 0, 0);
    cairo_paint(cr);
    return TRUE;
}

static void video_hidden(GtkWidget *w, gpointer d) {
    if (w == video.area) video_leave();
}

/* cover: a picture for the time before the first one (taken over), or NULL. again: the same track, drawn anew */
static GtkWidget *video_new(GdkPixbuf *cover, gboolean again) {
    GtkWidget *a = gtk_drawing_area_new();
    gtk_widget_set_size_request(a, VIDEO_W, VIDEO_H);
    add_class(a, "bartip-video");
    if (!again) g_clear_pointer(&video.shot, cairo_surface_destroy);
    g_signal_connect_data(a, "draw", G_CALLBACK(video_draw), cover, cover ? (GClosureNotify)(void (*)(void))g_object_unref : NULL, 0);
    g_signal_connect(a, "unmap", G_CALLBACK(video_hidden), NULL);
    g_set_weak_pointer(&video.area, a);
    return a;
}
