/* top.c — a notification's picture at the top of its text, not at its middle: swaync sets that in its code, where
   style.css can't reach. Built and preloaded by `start` (swaync.service.conf), it stands in front of the one GTK call
   swaync makes on each picture as it's drawn. Without it (not built, another swaync) the picture is just centred. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <gtk/gtk.h>

__attribute__((constructor)) static void once(void) {
  unsetenv("LD_PRELOAD");   /* not for what swaync starts */
}

void gtk_image_set_pixel_size(GtkImage *image, int size) {
  static void (*real)(GtkImage *, int);
  if (!real)
    real = (void (*)(GtkImage *, int))dlsym(RTLD_NEXT, "gtk_image_set_pixel_size");
  GtkWidget *w = GTK_WIDGET(image), *place = gtk_widget_get_parent(w);
  if (gtk_widget_has_css_class(w, "image") && GTK_IS_OVERLAY(place)) {
    gtk_widget_set_valign(place, GTK_ALIGN_START);
    gtk_widget_set_valign(w, GTK_ALIGN_START);
  }
  real(image, size);
}
