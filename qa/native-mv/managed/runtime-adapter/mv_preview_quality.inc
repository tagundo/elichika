    struct PreviewQuality {
        using HasKey = bool (*)(Ref);
        using GetInt = int32_t (*)(Ref, int32_t);

        static constexpr std::u16string_view key = u"LiveSettingQualityMode";
        static constexpr uintptr_t containsSlot = 0x75b6b50;
        static constexpr uintptr_t readSlot = 0x75b6b20;
        static constexpr uintptr_t containsCaller = 0x2e7524c;
        static constexpr uintptr_t readCaller = 0x2e75278;
        static constexpr std::array<uint8_t, 20> il2cppId{
            0x2e, 0x8b, 0x2a, 0x7b, 0x76, 0xcc, 0x24, 0xbd, 0xe6, 0x35,
            0x56, 0x1b, 0x84, 0x2d, 0x98, 0x34, 0x46, 0xc0, 0x69, 0x9a,
        };
        static constexpr std::array<uint8_t, 20> unityId{
            0xe8, 0xc9, 0xd4, 0x6c, 0xd7, 0xc5, 0xa4, 0x61, 0xc7, 0x23,
            0x00, 0x7e, 0x47, 0x14, 0xc3, 0x31, 0x8e, 0xd9, 0x55, 0x3c,
        };

        struct Image {
            uintptr_t base = 0;
            const ElfW(Phdr) *headers = nullptr;
            unsigned count = 0;
            unsigned matches = 0;

            bool contains(uintptr_t offset, size_t size, unsigned flags, bool uninitialized = false) const {
                for (unsigned i = 0; i < count; ++i) {
                    const auto &header = headers[i];
                    if (header.p_type != PT_LOAD || header.p_flags != flags || offset < header.p_vaddr) continue;
                    const auto relative = offset - header.p_vaddr;
                    if (relative <= header.p_memsz && size <= header.p_memsz - relative &&
                        (!uninitialized || relative >= header.p_filesz)) return true;
                }
                return false;
            }

            bool matchesBuild(const std::array<uint8_t, 20> &expected) const {
                if (matches != 1 || !base) return false;
                for (unsigned i = 0; i < count; ++i) {
                    const auto &header = headers[i];
                    if (header.p_type != PT_NOTE || header.p_filesz > 4096 ||
                        !contains(header.p_vaddr, header.p_filesz, PF_R | PF_X)) continue;
                    const auto *bytes = reinterpret_cast<const uint8_t *>(base + header.p_vaddr);
                    size_t remaining = header.p_filesz;
                    while (remaining >= sizeof(ElfW(Nhdr))) {
                        ElfW(Nhdr) note;
                        std::memcpy(&note, bytes, sizeof(note));
                        bytes += sizeof(note);
                        remaining -= sizeof(note);
                        const size_t nameLength = (static_cast<size_t>(note.n_namesz) + 3) & ~size_t{3};
                        const size_t descLength = (static_cast<size_t>(note.n_descsz) + 3) & ~size_t{3};
                        if (nameLength > remaining || descLength > remaining - nameLength) break;
                        if (note.n_type == NT_GNU_BUILD_ID && note.n_namesz == 4 && note.n_descsz == expected.size() &&
                            std::memcmp(bytes, "GNU\0", 4) == 0 &&
                            std::memcmp(bytes + nameLength, expected.data(), expected.size()) == 0) return true;
                        bytes += nameLength + descLength;
                        remaining -= nameLength + descLength;
                    }
                }
                return false;
            }

            template<size_t N> bool code(uintptr_t offset, const std::array<uint32_t, N> &words) const {
                return contains(offset, sizeof(words), PF_R | PF_X) &&
                    std::memcmp(reinterpret_cast<const void *>(base + offset), words.data(), sizeof(words)) == 0;
            }
        };

        struct Images { Image il2cpp; Image unity; };

        static int locate(dl_phdr_info *info, size_t, void *value) {
            auto &images = *static_cast<Images *>(value);
            const char *filename = info->dlpi_name;
            if (!filename) return 0;
            const char *slash = std::strrchr(filename, '/');
            const char *name = slash ? slash + 1 : filename;
            Image *image = nullptr;
            if (std::strcmp(name, "libil2cpp.so") == 0) image = &images.il2cpp;
            if (std::strcmp(name, "libunity.so") == 0) image = &images.unity;
            if (image) *image = {info->dlpi_addr, info->dlpi_phdr, info->dlpi_phnum, image->matches + 1};
            return 0;
        }

        static inline thread_local PreviewQuality *active = nullptr;
        static inline uintptr_t fallbackContains = 0;
        static inline uintptr_t fallbackRead = 0;

        Game &game;
        const Class settings;
        const int32_t mode;
        const Method getQuality;
        uintptr_t base = 0;
        bool installedContains = false, installedRead = false;
        bool sawContains = false, sawRead = false;

        PreviewQuality(Game &g, int32_t requested) : game(g),
            settings(g.klass("LLAS.DM.ValueObject", "LiveQualitySettingVO")), mode(requested),
            getQuality(g.method(settings, "get_Quality", false, g.klass("LLAS.DM.Dbapi", "LiveQualityMode"))) {}

        PreviewQuality(const PreviewQuality &) = delete;
        PreviewQuality &operator=(const PreviewQuality &) = delete;

        bool matchesCall(Ref value, uintptr_t returnPc, uintptr_t relative) const {
            return returnPc == base + relative && value && game.api.string_length(value) == static_cast<int32_t>(key.size()) &&
                std::u16string_view(game.api.string_chars(value), key.size()) == key;
        }

        static bool hasKey(Ref value) {
            const uintptr_t caller = reinterpret_cast<uintptr_t>(__builtin_extract_return_addr(__builtin_return_address(0)));
            if (active && active->matchesCall(value, caller, containsCaller)) {
                active->sawContains = true;
                return true;
            }
            return reinterpret_cast<HasKey>(__atomic_load_n(&fallbackContains, __ATOMIC_ACQUIRE))(value);
        }

        static int32_t getInt(Ref value, int32_t defaultValue) {
            const uintptr_t caller = reinterpret_cast<uintptr_t>(__builtin_extract_return_addr(__builtin_return_address(0)));
            if (active && active->matchesCall(value, caller, readCaller)) {
                active->sawRead = true;
                return active->mode;
            }
            return reinterpret_cast<GetInt>(__atomic_load_n(&fallbackRead, __ATOMIC_ACQUIRE))(value, defaultValue);
        }

        void install() {
            Images images;
            dl_iterate_phdr(locate, &images);
            const auto &il = images.il2cpp;
            if (active || !il.matchesBuild(il2cppId) || !images.unity.matchesBuild(unityId) ||
                !il.contains(containsSlot, sizeof(uintptr_t), PF_R | PF_W, true) ||
                !il.contains(readSlot, sizeof(uintptr_t), PF_R | PF_W, true) ||
                !il.code(containsCaller - 4, std::array{0x97e2eb8dU, 0x36000280U}) ||
                !il.code(readCaller - 4, std::array{0x97e2eae6U, 0xd0020c88U}) ||
                !il.code(0x40e9e30, std::array{0xb001a674U, 0xf945aa81U}) ||
                !il.code(0x40e9b3c, std::array{0xb001a675U, 0xf94592a2U}) ||
                !il.code(0x40e9e88, std::array{0xd61f0020U}) || !il.code(0x40e9b9c, std::array{0xd61f0040U})) {
                throw std::runtime_error("Original preview quality call binding is not recognized");
            }

            const Class prefs = game.klass("UnityEngine", "PlayerPrefs");
            const Class string = game.klass("System", "String");
            const Class integer = game.klass("System", "Int32");
            const Ref name = game.api.string_new("LiveSettingQualityMode");
            if (!name) throw std::runtime_error("Original preview quality key is unavailable");
            int32_t defaultValue = 0;
            void *args[] = {name, &defaultValue};
            game.call(game.method(prefs, "HasKey", true, game.klass("System", "Boolean"), {string}), nullptr, args);
            game.call(game.method(prefs, "GetInt", true, integer, {string, integer}), nullptr, args);

            uintptr_t has = reinterpret_cast<uintptr_t>(game.api.resolve_icall("UnityEngine.PlayerPrefs::HasKey(System.String)"));
            uintptr_t get = reinterpret_cast<uintptr_t>(game.api.resolve_icall("UnityEngine.PlayerPrefs::GetInt(System.String,System.Int32)"));
            const auto &unity = images.unity;
            if (has < unity.base || get < unity.base ||
                !unity.contains(has - unity.base, 4, PF_R | PF_X) || !unity.contains(get - unity.base, 4, PF_R | PF_X)) {
                throw std::runtime_error("Original preview quality read target is not in stock Unity");
            }

            base = il.base;
            __atomic_store_n(&fallbackContains, has, __ATOMIC_RELEASE);
            __atomic_store_n(&fallbackRead, get, __ATOMIC_RELEASE);
            active = this;
            installedContains = replace(containsSlot, has, reinterpret_cast<uintptr_t>(hasKey));
            installedRead = installedContains && replace(readSlot, get, reinterpret_cast<uintptr_t>(getInt));
            if (!installedRead) throw std::runtime_error("Original preview quality native cache changed");
        }

        bool replace(uintptr_t slot, uintptr_t expected, uintptr_t replacement) const {
            auto *cell = reinterpret_cast<uintptr_t *>(base + slot);
            return __atomic_compare_exchange_n(cell, &expected, replacement, false, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);
        }

        bool matches(Ref quality) const {
            return sawContains && sawRead && game.api.object_get_class(quality) == settings &&
                game.value<int32_t>(getQuality, quality) == mode;
        }

        bool restore() {
            if (active == this) active = nullptr;
            const bool gotRead = !installedRead || replace(readSlot, reinterpret_cast<uintptr_t>(getInt),
                __atomic_load_n(&fallbackRead, __ATOMIC_ACQUIRE));
            const bool gotContains = !installedContains || replace(containsSlot, reinterpret_cast<uintptr_t>(hasKey),
                __atomic_load_n(&fallbackContains, __ATOMIC_ACQUIRE));
            return gotRead && gotContains;
        }
    };
