// Private single-surface Wayland host. Only Hyprland connects here.
// Aquamarine needs linux-dmabuf feedback, frame callbacks and xdg-shell v6.
#define WLR_USE_UNSTABLE
#include <fcntl.h>
#include <stdlib.h>
#include <time.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <wlr/version.h>
#if WLR_VERSION_MAJOR != 0 || WLR_VERSION_MINOR != 20
#error "Eidolon requires wlroots 0.20 headers"
#endif
#include <wlr/render/gles2.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_xdg_shell.h>
static struct wlr_xdg_toplevel *top;
static struct wl_event_source *timer;
static int width, height;
static int tick(void *data) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  if (top)
    wlr_surface_send_frame_done(top->base->surface, &ts);
  return wl_event_source_timer_update(timer, 16);
}
static void commit(struct wl_listener *listener, void *data) {
  if (top->base->initial_commit)
    wlr_xdg_toplevel_set_size(top, width, height);
}
static void destroy(struct wl_listener *listener, void *data) { exit(0); }
static void created(struct wl_listener *listener, void *data) {
  if (top)
    exit(2);
  top = data;
  static struct wl_listener on_commit = {.notify = commit},
                            on_destroy = {.notify = destroy};
  wl_signal_add(&top->base->surface->events.commit, &on_commit);
  wl_signal_add(&top->events.destroy, &on_destroy);
}
int main(int argc, char **argv) {
  if (wlr_version_get_major() != 0 || wlr_version_get_minor() != 20) {
    fprintf(stderr, "wlroots ABI mismatch\n");
    return 1;
  }
  if (argc == 2 && !strcmp(argv[1], "--check")) {
    printf("wlroots 0.20.%d\n", wlr_version_get_micro());
    return 0;
  }
  if (argc != 4)
    return 1;
  width = atoi(argv[1]);
  height = atoi(argv[2]);
  if (width < 320 || height < 240 || width > 4096 || height > 4096)
    return 1;
  struct wl_display *d = wl_display_create();
  int fd = open(argv[3], O_RDWR | O_NOFOLLOW | O_CLOEXEC);
  struct stat st;
  if (fd < 0 || fstat(fd, &st) || !S_ISCHR(st.st_mode) ||
      major(st.st_rdev) != 226 || minor(st.st_rdev) < 128 ||
      minor(st.st_rdev) >= 192)
    return 1;
  struct wlr_renderer *r = wlr_gles2_renderer_create_with_drm_fd(fd);
  if (!r || !wlr_renderer_init_wl_display(r, d))
    return 1;
  wlr_compositor_create(d, 6, r);
  wlr_seat_create(d, "seat0");
  struct wlr_xdg_shell *shell = wlr_xdg_shell_create(d, 6);
  static struct wl_listener listener = {.notify = created};
  wl_signal_add(&shell->events.new_toplevel, &listener);
  timer = wl_event_loop_add_timer(wl_display_get_event_loop(d), tick, NULL);
  tick(NULL);
  if (wl_display_add_socket(d, "parent"))
    return 1;
  wl_display_run(d);
}
