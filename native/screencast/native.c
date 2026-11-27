#define _POSIX_C_SOURCE 200809L

#include <wayland-client.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <poll.h>
#include <errno.h>
#include <time.h>

#include "screencast-client.h"

#define MAX_STREAMS 6

static volatile sig_atomic_t stopping;
static struct wl_display *display;
static struct zkde_screencast_unstable_v1 *manager;
static uint32_t protocol_version;

struct stream_state {
    struct zkde_screencast_stream_unstable_v1 *proxy;
    int index;
    uint32_t node;
    int ready;
    int failed;
};

static struct stream_state streams[MAX_STREAMS];

static void stop_handler(int sig)
{
    (void)sig;
    stopping = 1;
}

static long long monotonic_ms(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);

    return (long long)ts.tv_sec * 1000
        + ts.tv_nsec / 1000000;
}

static void global_added(
    void *data,
    struct wl_registry *registry,
    uint32_t name,
    const char *interface,
    uint32_t version)
{
    (void)data;

    if (strcmp(
        interface,
        "zkde_screencast_unstable_v1"
    ) != 0) {
        return;
    }

    if (manager || version < 2) {
        return;
    }

    protocol_version = version > 5 ? 5 : version;

    manager = wl_registry_bind(
        registry,
        name,
        &zkde_screencast_unstable_v1_interface,
        protocol_version
    );
}

static void global_removed(
    void *data,
    struct wl_registry *registry,
    uint32_t name)
{
    (void)data;
    (void)registry;
    (void)name;
}

static const struct wl_registry_listener registry_listener = {
    .global = global_added,
    .global_remove = global_removed,
};

static void stream_created(
    void *data,
    struct zkde_screencast_stream_unstable_v1 *proxy,
    uint32_t node)
{
    (void)proxy;

    struct stream_state *s = data;

    s->node = node;
    s->ready = node != 0;
    s->failed = node == 0;

    printf(
        "STREAM_CREATED index=%d node=%u\n",
        s->index,
        node
    );

    fflush(stdout);
}

static void stream_failed(
    void *data,
    struct zkde_screencast_stream_unstable_v1 *proxy,
    const char *error)
{
    (void)proxy;

    struct stream_state *s = data;

    s->failed = 1;

    fprintf(
        stderr,
        "STREAM_FAILED index=%d error=%s\n",
        s->index,
        error ? error : "unknown"
    );
}

static void stream_closed(
    void *data,
    struct zkde_screencast_stream_unstable_v1 *proxy)
{
    (void)proxy;

    struct stream_state *s = data;

    s->failed = 1;

    fprintf(
        stderr,
        "STREAM_CLOSED index=%d\n",
        s->index
    );
}

static const struct zkde_screencast_stream_unstable_v1_listener
stream_listener = {
    .created = stream_created,
    .failed = stream_failed,
    .closed = stream_closed,
};

static int pump(int timeout_ms)
{
    while (wl_display_prepare_read(display) != 0) {
        if (wl_display_dispatch_pending(display) < 0) {
            return -1;
        }
    }

    short events = POLLIN;

    if (wl_display_flush(display) < 0) {
        if (errno != EAGAIN) {
            wl_display_cancel_read(display);
            return -1;
        }

        events |= POLLOUT;
    }

    struct pollfd pfd = {
        .fd = wl_display_get_fd(display),
        .events = events,
    };

    int rc = poll(&pfd, 1, timeout_ms);

    if (rc < 0) {
        wl_display_cancel_read(display);

        return errno == EINTR ? 0 : -1;
    }

    if (pfd.revents & (POLLERR | POLLHUP | POLLNVAL)) {
        wl_display_cancel_read(display);
        return -1;
    }

    if (rc > 0 && (pfd.revents & POLLIN)) {
        if (wl_display_read_events(display) < 0) {
            return -1;
        }
    } else {
        wl_display_cancel_read(display);
    }

    if (wl_display_dispatch_pending(display) < 0) {
        return -1;
    }

    return 0;
}

int main(int argc, char **argv)
{
    int count = 0;
    int width = 1920;
    int height = 1080;
    double scale = 1.0;

    int rc = 1;

    setvbuf(stdout, NULL, _IOLBF, 0);

    signal(SIGINT, stop_handler);
    signal(SIGTERM, stop_handler);

    if (argc == 2 && strcmp(argv[1], "--check") == 0) {
        count = 0;
    } else if (argc == 3 || argc == 6) {

        if (argc == 6) {
            width = atoi(argv[3]);
            height = atoi(argv[4]);
            scale = atof(argv[5]);

            if (width < 640 || width > 3840 ||
                height < 480 || height > 2160 ||
                !(scale == 1.0 || scale == 1.5 ||
                  scale == 2.0) ||
                width * scale > 3840 ||
                height * scale > 2160) {
                return 2;
            }
        }

        count = atoi(argv[1]);

        if (count < 1 || count > MAX_STREAMS) {
            return 2;
        }
    } else {
        return 2;
    }

    display = wl_display_connect(NULL);

    if (!display) {
        fprintf(stderr, "WAYLAND_CONNECT_FAILED\n");
        return 3;
    }

    struct wl_registry *registry =
        wl_display_get_registry(display);

    wl_registry_add_listener(
        registry,
        &registry_listener,
        NULL
    );

    if (wl_display_roundtrip(display) < 0) {
        goto cleanup;
    }

    printf(
        "AUTHORIZATION=%s VERSION=%u\n",
        manager ? "YES" : "NO",
        protocol_version
    );

    if (count == 0) {
        rc = 0;
        goto cleanup;
    }

    if (!manager) {
        goto cleanup;
    }

    for (int i = 0; i < count; ++i) {
        if (stopping) {
            goto cleanup;
        }

        char name[128];

        snprintf(
            name,
            sizeof(name),
            "vrp-%s-%d",
            argv[2],
            i + 1
        );

        streams[i].index = i + 1;

        streams[i].proxy =
            zkde_screencast_unstable_v1_stream_virtual_output(
                manager,
                name,
                width,
                height,
                wl_fixed_from_double(scale),
                1
            );

        if (!streams[i].proxy) {
            goto cleanup;
        }

        zkde_screencast_stream_unstable_v1_add_listener(
            streams[i].proxy,
            &stream_listener,
            &streams[i]
        );

        long long deadline = monotonic_ms() + 15000;

        while (!streams[i].ready &&
               !streams[i].failed &&
               !stopping) {
            if (monotonic_ms() >= deadline ||
                pump(100) < 0) {
                goto cleanup;
            }
        }

        if (!streams[i].ready ||
            streams[i].failed ||
            stopping) {
            goto cleanup;
        }

        for (int j = 0; j < i; ++j) {
            if (streams[j].failed ||
                streams[j].node == streams[i].node) {
                goto cleanup;
            }
        }
    }

    printf("ALL_STREAMS_READY count=%d\n", count);

    /*
     * 親プロセスが保持期間を管理する。
     * 異常時を含め、最大180秒で終了する。
     */
    long long deadline = monotonic_ms() + 900000;

    while (!stopping && monotonic_ms() < deadline) {
        if (pump(100) < 0) {
            goto cleanup;
        }

        for (int i = 0; i < count; ++i) {
            if (streams[i].failed) {
                goto cleanup;
            }
        }
    }

    if (stopping) {
        rc = 0;
    }

cleanup:
    for (int i = count - 1; i >= 0; --i) {
        if (streams[i].proxy) {
            zkde_screencast_stream_unstable_v1_close(
                streams[i].proxy
            );

            streams[i].proxy = NULL;
        }
    }

    if (manager) {
        zkde_screencast_unstable_v1_destroy(manager);
    }

    wl_registry_destroy(registry);

    wl_display_flush(display);
    wl_display_disconnect(display);

    printf("NATIVE_CLIENT_EXIT=%d\n", rc);

    return rc;
}
