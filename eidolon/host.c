// Private bounded Wayland host. Only Hyprland connects here.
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
struct output {
  struct wlr_xdg_toplevel *top;
  struct wl_listener commit, destroy;
  int width, height;
};
static struct output outputs[3];
static int count, capacity, result = 1;
static struct wl_display *display;
static struct wl_event_source *timer;
static int dimension(const char *arg, int minimum) {
  char *end;
  long value = strtol(arg, &end, 10);
  return *end || value < minimum || value > 3840 ? 0 : (int)value;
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
    result = 1;
    wl_display_terminate(display);
    return -1;
  }
  for (int i = 0; i < count; i++)
    if (outputs[i].top)
      wlr_surface_send_frame_done(outputs[i].top->base->surface, &ts);
  return 0;
}
static void commit(struct wl_listener *listener, void *data) {
  (void)data;
  struct output *out = wl_container_of(listener, out, commit);
  if (out->top->base->initial_commit)
    wlr_xdg_toplevel_set_size(out->top, out->width, out->height);
}
// Loss of any private surface invalidates the entire capture.
static void destroy(struct wl_listener *listener, void *data) {
  (void)data;
  struct output *out = wl_container_of(listener, out, destroy);
  wl_list_remove(&out->commit.link);
  wl_list_remove(&out->destroy.link);
  out->top = NULL;
  wl_display_terminate(display);
}
static void created(struct wl_listener *listener, void *data) {
  (void)listener;
  if (count >= capacity) {
    result = 2;
    wl_display_terminate(display);
    return;
  }
  struct output *out = &outputs[count++];
  out->top = data;
  out->commit.notify = commit;
  out->destroy.notify = destroy;
  wl_signal_add(&out->top->base->surface->events.commit, &out->commit);
  wl_signal_add(&out->top->events.destroy, &out->destroy);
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
  if (argc < 4 || argc > 8 || argc % 2)
    return 1;
  capacity = (argc - 2) / 2;
  int pixels = 0;
  for (int i = 0; i < capacity; ++i) {
    struct output *out = &outputs[i];
    out->width = dimension(argv[1 + 2 * i], 320);
    out->height = dimension(argv[2 + 2 * i], 240);
    int area = out->width * out->height;
    pixels += area;
    if (!out->width || !out->height || area > 5200000 || pixels > 10000000)
      return 1;
  }
  int fd = open(argv[argc - 1], O_RDWR | O_NOFOLLOW | O_CLOEXEC);
  if (fd < 0)
    return 1;
  struct stat st;
  struct wlr_renderer *renderer = NULL;
  struct wl_event_source *terminate = NULL;
  result = 1;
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
    result = 0;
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
  return result;
}
