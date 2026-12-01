#include <stdint.h>
#include <stdio.h>

__attribute__((noinline)) uint32_t meteor_toy_cookie(void) {
    return UINT32_C(0x41661b);
}

int main(void) {
    puts("owned-meteor-toy-ready");
    if (fflush(stdout) != 0)
        return 2;
    return getchar() == EOF ? 1 : 0;
}
