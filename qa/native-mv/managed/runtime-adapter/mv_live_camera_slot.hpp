#pragma once

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <link.h>

namespace mv_live_camera {
using Setter = void(*)(void *, float);
constexpr uintptr_t cameraSetterSlot = 0x75b81a8;
constexpr uintptr_t authorCaller = 0x2f63ea0;
constexpr uintptr_t correctionCaller = 0x2f5de4c;
constexpr uintptr_t cameraSetter = 0x42afc10;
constexpr double spanTolerance = 0.00001;

struct Span {
    double start;
    double duration;

    bool matches(const Span &other) const {
        return std::abs(start - other.start) <= spanTolerance &&
               std::abs(duration - other.duration) <= spanTolerance;
    }

    bool covers(double time) const { return start <= time && time < start + duration; }

    bool overlaps(const Span &other) const {
        return start + duration > other.start + spanTolerance &&
               other.start + other.duration > start + spanTolerance;
    }
};

inline bool validFov(double degrees) { return std::isfinite(degrees) && degrees >= 1 && degrees <= 179; }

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
    bool buildId(const uint8_t (&expected)[N]) const {
        for (size_t i = 0; i < count; ++i) {
            const auto &note = headers[i];
            if (note.p_type != PT_NOTE || note.p_filesz > 4096 ||
                !segment(note.p_vaddr, note.p_filesz, PF_R, PF_W)) continue;
            const auto *cursor = reinterpret_cast<const uint8_t *>(bias + note.p_vaddr);
            size_t remaining = note.p_filesz;
            while (remaining >= sizeof(ElfW(Nhdr))) {
                ElfW(Nhdr) entry;
                std::memcpy(&entry, cursor, sizeof(entry));
                cursor += sizeof(entry);
                remaining -= sizeof(entry);
                const auto name = (static_cast<size_t>(entry.n_namesz) + 3) & ~size_t{3};
                const auto desc = (static_cast<size_t>(entry.n_descsz) + 3) & ~size_t{3};
                if (name > remaining || desc > remaining - name) break;
                if (entry.n_type == NT_GNU_BUILD_ID && entry.n_namesz == 4 && entry.n_descsz == N &&
                    !std::memcmp(cursor, "GNU", 4) && !std::memcmp(cursor + name, expected, N)) return true;
                cursor += name + desc;
                remaining -= name + desc;
            }
        }
        return false;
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

    static constexpr uint8_t il2cppId[] = {
        0x2e, 0x8b, 0x2a, 0x7b, 0x76, 0xcc, 0x24, 0xbd, 0xe6, 0x35,
        0x56, 0x1b, 0x84, 0x2d, 0x98, 0x34, 0x46, 0xc0, 0x69, 0x9a,
    };
    static constexpr uint8_t unityId[] = {
        0xe8, 0xc9, 0xd4, 0x6c, 0xd7, 0xc5, 0xa4, 0x61, 0xc7, 0x23,
        0x00, 0x7e, 0x47, 0x14, 0xc3, 0x31, 0x8e, 0xd9, 0x55, 0x3c,
    };
    const auto &il = images.il2cpp;
    const auto &unity = images.unity;
    const uintptr_t resolved = reinterpret_cast<uintptr_t>(resolveIcall);
    const auto *bss = il.segment(cameraSetterSlot, sizeof(Setter), PF_R | PF_W, PF_X);
    return !images.ambiguous && il.headers && unity.headers && bss &&
        cameraSetterSlot - bss->p_vaddr >= bss->p_filesz && il.outsideRelro(cameraSetterSlot) &&
        il.buildId(il2cppId) && unity.buildId(unityId) &&
        resolved >= unity.bias && unity.segment(resolved - unity.bias, 4, PF_R | PF_X, PF_W) &&
        il.code(0x2f63e7c, authorRoute) && il.code(0x2f5de3c, correctionRoute) &&
        il.code(cameraSetter, setterRoute);
}

// Only UnityMain carries a selector. A caller on any other thread or from
// another stock code path always reaches the original setter unchanged.
class Lease {
    using Select = bool (*)(void *, float &) noexcept;
    using Correct = void (*)(void *, float &) noexcept;
    Setter *slot_ = nullptr;
    Setter stock_ = nullptr;
    void *camera_ = nullptr;
    void *context_ = nullptr;
    Select select_ = nullptr;
    Correct correct_ = nullptr;
    uintptr_t authorReturn_ = 0;
    uintptr_t correctionReturn_ = 0;
    bool selecting_ = false;
    bool corrected_ = false;
    bool correctionExpected_ = false;
    inline static std::atomic<Setter> original_{nullptr};
    inline static thread_local Lease *active_ = nullptr;

    [[gnu::noinline]] static void forward(void *camera, float degrees) {
        // The original IL2CPP wrapper restores x30 and tail branches here
        // with Camera* in x0 and Single in s0.
        const auto caller = reinterpret_cast<uintptr_t>(
            __builtin_extract_return_addr(__builtin_return_address(0)));
        const Setter original = original_.load(std::memory_order_acquire);
        const auto lease = active_;
        if (lease && camera == lease->camera_) {
            if (caller == lease->authorReturn_ && !lease->selecting_) {
                lease->selecting_ = true;
                lease->corrected_ = false;
                lease->select_(lease->context_, degrees);
                lease->selecting_ = false;
                lease->correctionExpected_ = true;
            } else if (caller == lease->correctionReturn_) {
                lease->corrected_ = true;
                const bool followsAuthor = lease->correctionExpected_;
                lease->correctionExpected_ = false;
                if (followsAuthor && lease->correct_) lease->correct_(lease->context_, degrees);
            }
        }
        original(camera, degrees);
    }

public:
    Lease() = default;
    ~Lease() { clear(); }
    Lease(const Lease &) = delete;
    Lease &operator=(const Lease &) = delete;

    bool attach(void *camera, void *context, Select select, Correct correct, void *resolved) {
#if !defined(__aarch64__)
        (void) camera; (void) context; (void) select; (void) correct; (void) resolved;
        return false;
#else
        if (slot_ || active_ || !camera || !resolved) return false;
        static_assert(sizeof(Setter) == 8, "The original Android icall cache uses an ARM64 word");
        Images images;
        dl_iterate_phdr(findImages, &images);
        if (!verifyImage(images, resolved)) return false;
        auto *slot = reinterpret_cast<Setter *>(images.il2cpp.bias + cameraSetterSlot);
        Setter expected = reinterpret_cast<Setter>(resolved);
        if (__atomic_load_n(slot, __ATOMIC_ACQUIRE) != expected) return false;
        original_.store(expected, std::memory_order_release);
        if (!__atomic_compare_exchange_n(slot, &expected, &forward, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return false;
        slot_ = slot;
        stock_ = expected;
        camera_ = camera;
        context_ = context;
        select_ = select;
        correct_ = correct;
        authorReturn_ = images.il2cpp.bias + authorCaller;
        correctionReturn_ = images.il2cpp.bias + correctionCaller;
        active_ = this;
        return true;
#endif
    }

    bool corrected() const { return corrected_; }
    bool attached() const { return slot_ != nullptr; }
    bool owned() const { return active_ == this; }

    bool clear() {
        if (!slot_) return true;
        if (active_ != this) return false;
        active_ = nullptr;
        Setter expected = &forward;
        const bool restored = __atomic_compare_exchange_n(slot_, &expected, stock_, false,
            __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
        slot_ = nullptr;
        stock_ = nullptr;
        correctionExpected_ = false;
        return restored;
    }
};
}  // namespace mv_live_camera
