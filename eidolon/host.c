// Private single-surface Wayland host. Only Hyprland connects here.
// Aquamarine needs linux-dmabuf feedback, frame callbacks and xdg-shell v6.
#define WLR_USE_UNSTABLE
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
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
#include <wlr/render/wlr_renderer.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_xdg_shell.h>
static struct wlr_xdg_toplevel *top;
static struct wl_event_source *timer;
static struct wl_display *display;
static struct wl_listener on_commit, on_destroy;
static int width, height, status;

static int dimension(const char *arg, int minimum) {
  char *end;
  long value = strtol(arg, &end, 10);
  return *end || value < minimum || value > 4096 ? 0 : (int)value;
}

static int stop(int sig, void *data) {
  (void)sig;
  (void)data;
  wl_display_terminate(display);
  return 0;
}

static int tick(void *data) {
  (void)data;
  struct timespec ts;
  if (clock_gettime(CLOCK_MONOTONIC, &ts) < 0 ||
      wl_event_source_timer_update(timer, 16) < 0) {
    status = 1;
    wl_display_terminate(display);
    return -1;
  }
  if (top)
    wlr_surface_send_frame_done(top->base->surface, &ts);
  return 0;
}
static void commit(struct wl_listener *listener, void *data) {
  (void)listener;
  (void)data;
  if (top->base->initial_commit)
    wlr_xdg_toplevel_set_size(top, width, height);
}
static void destroy(struct wl_listener *listener, void *data) {
  (void)listener;
  (void)data;
  wl_list_remove(&on_commit.link);
  wl_list_remove(&on_destroy.link);
  top = NULL;
  wl_display_terminate(display);
}
static void created(struct wl_listener *listener, void *data) {
  (void)listener;
  if (top) {
    status = 2;
    wl_display_terminate(display);
    return;
  }
  top = data;
  on_commit.notify = commit;
  on_destroy.notify = destroy;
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
  width = dimension(argv[1], 320);
  height = dimension(argv[2], 240);
  if (!width || !height)
    return 1;

  int fd = open(argv[3], O_RDWR | O_NOFOLLOW | O_CLOEXEC);
  if (fd < 0)
    return 1;
  struct stat st;
  struct wlr_renderer *renderer = NULL;
  struct wl_event_source *terminate = NULL;
  status = 1;
  if (fstat(fd, &st) || !S_ISCHR(st.st_mode) ||
      major(st.st_rdev) != 226 || minor(st.st_rdev) < 128 ||
      minor(st.st_rdev) >= 192)
    goto cleanup;

  display = wl_display_create();
  if (!display)
    goto cleanup;
  renderer = wlr_gles2_renderer_create_with_drm_fd(fd);
  if (!renderer || !wlr_renderer_init_wl_display(renderer, display) ||
      !wlr_compositor_create(display, 6, renderer) ||
      !wlr_seat_create(display, "seat0"))
    goto cleanup;
  struct wlr_xdg_shell *shell = wlr_xdg_shell_create(display, 6);
  if (!shell)
    goto cleanup;
  static struct wl_listener listener = {.notify = created};
  wl_signal_add(&shell->events.new_toplevel, &listener);
  struct wl_event_loop *loop = wl_display_get_event_loop(display);
  timer = wl_event_loop_add_timer(loop, tick, NULL);
  terminate = wl_event_loop_add_signal(loop, SIGTERM, stop, NULL);
  if (timer && terminate && !tick(NULL) && !wl_display_add_socket(display, "parent")) {
    status = 0;
    wl_display_run(display);
  }
  wl_list_remove(&listener.link);

cleanup:
  if (terminate)
    wl_event_source_remove(terminate);
  if (timer)
    wl_event_source_remove(timer);
  if (display) {
    wl_display_destroy_clients(display);
    wl_display_destroy(display);
  }
  if (renderer)
    wlr_renderer_destroy(renderer);
  close(fd);
  return status;
}
