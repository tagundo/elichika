#pragma once

// This lease is compiled only into the private, exact b25 Android witness.
// It changes one resolved writable icall cache slot and modifies no code.
#if !defined(ELICHIKA_NATIVE_MV_CAMERA_FOV_SLOT_PROOF)
#error The FOV icall probe is restricted to the private native QA fixture.
#endif

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <link.h>

namespace mv_fov_slot {
using Setter = void(*)(void *, float);
constexpr uintptr_t cameraSetterSlot = 0x75b81a8;
constexpr uintptr_t authorCaller = 0x2f63ea0;
constexpr uintptr_t correctionCaller = 0x2f5de4c;
constexpr uintptr_t cameraSetter = 0x42afc10;

struct Returns {
    uintptr_t authored;
    uintptr_t corrected;
};

inline bool matches(const Returns &sites, uintptr_t caller, const void *expected, const void *camera) {
    return sites.authored && caller == sites.authored && expected && camera == expected;
}

struct Observation {
    uint32_t authoredCalls;
    uint32_t correctionCalls;
    float stockDegrees;
    float authoredDegrees;
    float correctedDegrees;
};

struct Active {
    std::atomic<Setter> original{nullptr};
    std::atomic<void *> camera{nullptr};
    std::atomic<uintptr_t> authoredReturn{0};
    std::atomic<uintptr_t> correctedReturn{0};
    std::atomic<uint32_t> authoredCalls{0};
    std::atomic<uint32_t> correctionCalls{0};
    std::atomic<float> stockDegrees{0.f};
    std::atomic<float> authoredDegrees{0.f};
    std::atomic<float> correctedDegrees{0.f};
};
inline Active session;

[[gnu::noinline]] inline void forward(void *camera, float degrees) {
    // The verified IL2CPP wrapper restores x30 then BRs to this function.
    // x0 is Camera*, s0 is Single, and x1 is the pointer it branched through.
    const uintptr_t caller = reinterpret_cast<uintptr_t>(
        __builtin_extract_return_addr(__builtin_return_address(0)));
    Setter setter = session.original.load(std::memory_order_acquire);
    if (!setter) __builtin_trap();
    const void *expected = session.camera.load(std::memory_order_acquire);
    const Returns sites{session.authoredReturn.load(std::memory_order_relaxed),
                        session.correctedReturn.load(std::memory_order_relaxed)};
    if (matches(sites, caller, expected, camera)) {
        session.stockDegrees.store(degrees, std::memory_order_relaxed);
        setter(camera, session.authoredDegrees.load(std::memory_order_relaxed));
        session.authoredCalls.fetch_add(1, std::memory_order_release);
        return;
    }
    setter(camera, degrees);
    if (expected && camera == expected && caller == sites.corrected) {
        session.correctedDegrees.store(degrees, std::memory_order_relaxed);
        session.correctionCalls.fetch_add(1, std::memory_order_release);
    }
}

struct Image {
    uintptr_t bias = 0;
    const ElfW(Phdr) *headers = nullptr;
    size_t count = 0;

    const ElfW(Phdr) *segment(uintptr_t offset, size_t length, unsigned flags, unsigned forbid) const {
        for (size_t i = 0; i < count; ++i) {
            const auto &p = headers[i];
            if (p.p_type == PT_LOAD && (p.p_flags & flags) == flags && !(p.p_flags & forbid) &&
                offset >= p.p_vaddr && offset - p.p_vaddr < p.p_memsz &&
                length <= p.p_memsz - (offset - p.p_vaddr)) return &p;
        }
        return nullptr;
    }

    bool outsideRelro(uintptr_t offset) const {
        for (size_t i = 0; i < count; ++i) {
            const auto &p = headers[i];
            if (p.p_type == PT_GNU_RELRO && offset >= p.p_vaddr && offset - p.p_vaddr < p.p_memsz) return false;
        }
        return true;
    }

    template<size_t N>
    bool code(uintptr_t offset, const uint32_t (&words)[N]) const {
        return segment(offset, sizeof(words), PF_R | PF_X, PF_W) &&
            !std::memcmp(reinterpret_cast<const void *>(bias + offset), words, sizeof(words));
    }
};

struct Images {
    Image il2cpp;
    Image unity;
    bool ambiguous = false;
};

inline int findImages(dl_phdr_info *row, size_t, void *context) {
    if (!row->dlpi_name || !*row->dlpi_name) return 0;
    auto &images = *static_cast<Images *>(context);
    const char *slash = std::strrchr(row->dlpi_name, '/');
    const char *name = slash ? slash + 1 : row->dlpi_name;
    Image *image = !std::strcmp(name, "libil2cpp.so") ? &images.il2cpp :
                   !std::strcmp(name, "libunity.so") ? &images.unity : nullptr;
    if (!image) return 0;
    if (image->headers) { images.ambiguous = true; return 1; }
    *image = {row->dlpi_addr, row->dlpi_phdr, row->dlpi_phnum};
    return 0;
}

inline bool verifyImage(const Images &images, void *resolveIcall) {
    static constexpr uint32_t authorRoute[] = {
        0xf9400e74, 0xbd402a68, 0xb5000074, 0xaa1f03e0, 0x97c0243e,
        0xaa1403e0, 0x4ea81d00, 0xaa1f03e1, 0x944d2f5d,
    };
    static constexpr uint32_t correctionRoute[] = {
        0x1e291900, 0xaa1403e0, 0xaa1f03e1, 0x944d4772, 0xf9400e74,
    };
    static constexpr uint32_t setterRoute[] = {
        0xfc1d0fe8, 0xa9014ff4, 0xa9027bfd, 0x910083fd, 0xb0019854, 0xf940d681, 0x4ea01c08,
        0xaa0003f3, 0xb50001e1, 0x9000a340, 0x910a1c00, 0x9773c8f6, 0xaa0003e1, 0xb5000121,
        0x9000a340, 0x910a1c00, 0xf90007e1, 0x9772fa15, 0xaa1f03e1, 0xaa1f03e2, 0x9772f4a5,
        0xf94007e1, 0xf900d681, 0xaa1303e0, 0xa9427bfd, 0xa9414ff4, 0x4ea81d00, 0xfc4307e8,
        0xd61f0020,
    };

    const auto &il = images.il2cpp;
    const auto &unity = images.unity;
    const uintptr_t resolved = reinterpret_cast<uintptr_t>(resolveIcall);
    const auto *bss = il.segment(cameraSetterSlot, sizeof(Setter), PF_R | PF_W, PF_X);
    return !images.ambiguous && il.headers && unity.headers && bss &&
        cameraSetterSlot - bss->p_vaddr >= bss->p_filesz && il.outsideRelro(cameraSetterSlot) &&
        resolved >= unity.bias && unity.segment(resolved - unity.bias, 4, PF_R | PF_X, PF_W) &&
        il.code(0x2f63e7c, authorRoute) && il.code(0x2f5de3c, correctionRoute) &&
        il.code(cameraSetter, setterRoute);
}

class Lease {
    Setter *slot_ = nullptr;
    Setter stock_ = nullptr;

public:
    Lease() = default;
    ~Lease() { clear(); }
    Lease(const Lease &) = delete;
    Lease &operator=(const Lease &) = delete;

    bool attach(void *camera, float authoredDegrees, void *resolved) {
        if (slot_ || !camera || !resolved || !std::isfinite(authoredDegrees) ||
            authoredDegrees < 5.f || authoredDegrees > 100.f ||
            session.camera.load(std::memory_order_acquire)) return false;
#if !defined(__aarch64__)
        return false;
#endif
        static_assert(sizeof(Setter) == 8, "The original Android icall slot is an ARM64 word");
        Images images;
        dl_iterate_phdr(findImages, &images);
        if (!verifyImage(images, resolved)) return false;
        auto *slot = reinterpret_cast<Setter *>(images.il2cpp.bias + cameraSetterSlot);
        Setter wanted = reinterpret_cast<Setter>(resolved);
        if (__atomic_load_n(slot, __ATOMIC_ACQUIRE) != wanted) return false;

        session.original.store(wanted, std::memory_order_release);
        session.authoredReturn.store(images.il2cpp.bias + authorCaller, std::memory_order_relaxed);
        session.correctedReturn.store(images.il2cpp.bias + correctionCaller, std::memory_order_relaxed);
        session.authoredCalls.store(0, std::memory_order_relaxed);
        session.correctionCalls.store(0, std::memory_order_relaxed);
        session.authoredDegrees.store(authoredDegrees, std::memory_order_relaxed);
        session.camera.store(camera, std::memory_order_release);
        if (!__atomic_compare_exchange_n(slot, &wanted, &forward, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            session.camera.store(nullptr, std::memory_order_release);
            return false;
        }
        slot_ = slot;
        stock_ = wanted;
        return true;
    }

    Observation observation() const {
        return {session.authoredCalls.load(std::memory_order_acquire),
                session.correctionCalls.load(std::memory_order_acquire),
                session.stockDegrees.load(std::memory_order_relaxed),
                session.authoredDegrees.load(std::memory_order_relaxed),
                session.correctedDegrees.load(std::memory_order_relaxed)};
    }

    bool clear() {
        if (!slot_) return true;
        session.camera.store(nullptr, std::memory_order_release);
        Setter expected = &forward;
        const bool restored = __atomic_compare_exchange_n(slot_, &expected, stock_, false,
            __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
        slot_ = nullptr;
        stock_ = nullptr;
        return restored;
    }
};
}
