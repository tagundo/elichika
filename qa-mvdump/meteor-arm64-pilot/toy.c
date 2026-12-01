#define _GNU_SOURCE
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

static _Atomic unsigned requested;
static _Atomic unsigned completed;
static _Atomic unsigned mark;
static _Atomic pid_t worker_tid;
static _Atomic int finished;

#define ANCHOR(n)                                                        \
    __attribute__((noinline, used, aligned(4))) static void anchor##n(   \
        unsigned round) {                                                \
        atomic_store_explicit(&mark, round * 16 + n, memory_order_release); \
    }

ANCHOR(1)
ANCHOR(2)
ANCHOR(3)
ANCHOR(4)
ANCHOR(5)
ANCHOR(6)
ANCHOR(7)
ANCHOR(8)

static void (*const anchors[])(unsigned) = {
    anchor1, anchor2, anchor3, anchor4, anchor5, anchor6, anchor7, anchor8,
};

static void nap(void) {
    const struct timespec delay = {.tv_nsec = 1000000};
    nanosleep(&delay, NULL);
}

static void *worker(void *unused) {
    (void) unused;
    atomic_store_explicit(&worker_tid, gettid(), memory_order_release);
    for (unsigned round = 1; !atomic_load(&finished) && round <= 4;) {
        if (atomic_load(&requested) < round) {
            nap();
            continue;
        }
        for (size_t index = 0; index < sizeof(anchors) / sizeof(*anchors); ++index)
            anchors[index](round);
        atomic_store_explicit(&completed, round++, memory_order_release);
    }
    return NULL;
}

int main(void) {
    pthread_t thread;
    if (pthread_create(&thread, NULL, worker, NULL) != 0)
        return 2;
    while (!atomic_load(&worker_tid))
        nap();
    printf("toy %ld", (long) atomic_load(&worker_tid));
    for (size_t index = 0; index < sizeof(anchors) / sizeof(*anchors); ++index)
        printf(" %" PRIxPTR, (uintptr_t) anchors[index]);
    putchar('\n');
    fflush(stdout);

    char line[64];
    while (fgets(line, sizeof(line), stdin)) {
        int allowed;
        char terminator;
        if (strcmp(line, "go\n") == 0 && atomic_load(&requested) < 4) {
            printf("scheduled %u\n", atomic_fetch_add(&requested, 1) + 1);
        } else if (strcmp(line, "state\n") == 0) {
            printf("state %u %u\n", atomic_load(&completed), atomic_load(&mark));
        } else if (sscanf(line, "permit %d%c", &allowed, &terminator) == 2 &&
                   allowed > 1 && terminator == '\n') {
            if (prctl(PR_SET_PTRACER, (unsigned long) allowed, 0UL, 0UL, 0UL) == 0)
                puts("permitted");
            else
                puts(errno == EINVAL ? "no-ptracer-policy" : "permission-unavailable");
        } else if (strcmp(line, "end\n") == 0) {
            break;
        } else {
            puts("protocol-rejected");
        }
        fflush(stdout);
    }
    atomic_store(&finished, 1);
    pthread_join(thread, NULL);
    return 0;
}
