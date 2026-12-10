    // Private physical QA uses the original quality choice for scene load and
    // restores the exact previous preference as soon as the director owns it.
    // Never call PlayerPrefs.Save and never compile this into the app build.
    struct FloorQualityProof {
        struct NullableInt {
            int32_t value;
            uint8_t hasValue;
            uint8_t padding[3]{};
        };
        static constexpr int32_t highQuality = 10;

        Game &game;
        const Class integer, settings, mode, nullable;
        const Method getPreference, setPreference, getQuality, getStageControl;
        std::optional<NullableInt> previous;

        explicit FloorQualityProof(Game &g)
            : game(g), integer(g.klass("System", "Int32")),
              settings(g.klass("LLAS.DM.ValueObject", "LiveQualitySettingVO")),
              mode(g.klass("LLAS.DM.Dbapi", "LiveQualityMode")),
              nullable(g.api.class_from_type(g.api.method_get_return_type(
                  g.named_method(g.klass("DotUnder", "ASLocalStorage"), "get_LiveSettingQualityMode", 0)))),
              getPreference(g.method(g.klass("DotUnder", "ASLocalStorage"), "get_LiveSettingQualityMode", true, nullable)),
              setPreference(g.method(g.klass("DotUnder", "ASLocalStorage"), "set_LiveSettingQualityMode", true,
                                     g.klass("System", "Void"), {nullable})),
              getQuality(g.method(settings, "get_Quality", false, mode)),
              getStageControl(g.method(settings, "get_StageControl", false, g.klass("System", "Boolean"))) {
            uint32_t alignment = 0;
            if (!nullable || std::strcmp(g.api.class_get_name(nullable), "Nullable`1") ||
                g.api.class_value_size(nullable, &alignment) != sizeof(NullableInt) || alignment != alignof(NullableInt)) {
                throw std::runtime_error("Original preview quality preference has a different nullable type");
            }
        }

        NullableInt read() {
            const Ref boxed = game.call(getPreference);
            if (!boxed) return {0, 0};
            if (game.api.object_get_class(boxed) != integer) {
                throw std::runtime_error("Original preview quality preference did not box an integer");
            }
            return {*static_cast<const int32_t *>(game.api.object_unbox(boxed)), 1};
        }

        void select() {
            previous = read();
            NullableInt requested{highQuality, 1};
            void *args[] = {&requested};
            game.call(setPreference, nullptr, args);
            const NullableInt observed = read();
            if (!observed.hasValue || observed.value != highQuality) {
                throw std::runtime_error("Original isolated preview did not select High Quality");
            }
        }

        void verify(Ref quality) {
            if (game.api.object_get_class(quality) != settings || game.value<int32_t>(getQuality, quality) != highQuality ||
                !game.value<uint8_t>(getStageControl, quality)) {
                throw std::runtime_error("Original loaded MV did not enable Stage Control at High Quality");
            }
        }

        void restore() {
            if (!previous) return;
            void *args[] = {&*previous};
            game.call(setPreference, nullptr, args);
            const NullableInt observed = read();
            if (observed.hasValue != previous->hasValue || (observed.hasValue && observed.value != previous->value)) {
                throw std::runtime_error("Original isolated preview quality did not restore its previous preference");
            }
            previous.reset();
        }
    };
