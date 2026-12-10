    struct StageCurveBuilder {
        Game &game;
        Class curveClass, keyClass;
        Method curveCtor, keyCtor, addKey;

        StageCurveBuilder(Game &g) : game(g) {
            const Class noResult = g.klass("System", "Void"), single = g.klass("System", "Single");
            curveClass = g.klass("UnityEngine", "AnimationCurve");
            keyClass = g.klass("UnityEngine", "Keyframe");
            curveCtor = g.method(curveClass, ".ctor", false, noResult);
            keyCtor = g.method(keyClass, ".ctor", false, noResult, {single, single, single, single});
            addKey = g.method(curveClass, "AddKey", false, g.klass("System", "Int32"), {keyClass});
        }

        Ref build(const std::vector<mv_stage_motion::Key> &keys) {
            const Ref curve = game.api.object_new(curveClass), key = game.api.object_new(keyClass);
            const auto keyData = key ? game.api.object_unbox(key) : nullptr;
            if (!curve || !keyData) throw std::runtime_error("Unity could not allocate a stage curve");
            game.call(curveCtor, curve);
            for (auto value : keys) {
                if (value.hold) value.outgoing = std::numeric_limits<float>::infinity();
                void *keyArgs[] = {&value.time, &value.value, &value.incoming, &value.outgoing};
                game.call(keyCtor, keyData, keyArgs);
                void *addArgs[] = {keyData};
                if (game.value<int32_t>(addKey, curve, addArgs) < 0) {
                    throw std::runtime_error("Unity rejected an authored stage keyframe");
                }
            }
            return curve;
        }
    };

    struct StageMaterialMotion {
        struct Material { uint32_t handle = 0; int32_t id = 0; };
        struct Property {
            uint32_t material = 0;
            int32_t id = 0;
            Method setter = nullptr;
            std::array<float, 4> baseline{};
            std::array<uint32_t, 4> curves{};
        };
        Game &game;
        Method evaluate = nullptr;
        std::vector<uint32_t> materials;
        std::vector<Property> animated;
        bool dirty = false;

        StageMaterialMotion(Game &g, Ref stageRoot, const std::vector<mv_stage_motion::Curve> &curves,
                            StageCurveBuilder &builder) : game(g) {
            const Class material = g.klass("UnityEngine", "Material"), color = g.klass("UnityEngine", "Color");
            const Class vector = g.klass("UnityEngine", "Vector2"), noResult = g.klass("System", "Void");
            const Class integer = g.klass("System", "Int32"), single = g.klass("System", "Single");
            const Class boolean = g.klass("System", "Boolean"), string = g.klass("System", "String");
            evaluate = g.method(builder.curveClass, "Evaluate", false, single, {single});
            const auto setColor = g.method(material, "SetColor", false, noResult, {integer, color});
            const auto setOffset = g.method(material, "SetTextureOffset", false, noResult, {integer, vector});
            const auto getColor = g.method(material, "GetColor", false, color, {integer});
            const auto getOffset = g.method(material, "GetTextureOffset", false, vector, {integer});
            const bool usesShaftAlpha = std::any_of(curves.begin(), curves.end(), [](const auto &channel) {
                return channel.property == mv_stage_motion::shaftAlphaLane;
            });
            const auto setFloat = usesShaftAlpha ? g.method(material, "SetFloat", false, noResult, {integer, single}) : nullptr;
            const auto getFloat = usesShaftAlpha ? g.method(material, "GetFloat", false, single, {integer}) : nullptr;
            const auto hasProperty = g.method(material, "HasProperty", false, boolean, {integer});
            const auto propertyToId = g.method(g.klass("UnityEngine", "Shader"), "PropertyToID", true, integer, {string});

            std::map<std::u16string, Material> requested;
            for (const auto &channel : curves) {
                const auto name = fullName(g.api.string_new(channel.path.c_str()));
                if (name.empty()) throw std::runtime_error("Invalid Unity material animation name");
                requested.try_emplace(name);
            }
            std::map<std::pair<int32_t, uint8_t>, size_t> groups;
            try {
                materials.reserve(requested.size());
                findMaterials(stageRoot, requested);
                for (const auto &channel : curves) {
                    const auto name = fullName(g.api.string_new(channel.path.c_str()));
                    const auto &match = requested.at(name);
                    const bool scalar = channel.property == mv_stage_motion::shaftAlphaLane;
                    const uint8_t group = scalar ? mv_stage_motion::shaftAlphaGroup : channel.property / 4;
                    const uint8_t lane = scalar ? 0 : channel.property % 4;
                    const auto [entry, added] = groups.try_emplace({match.id, group}, animated.size());
                    if (added) {
                        void *idArgs[] = {g.api.string_new(mv_stage_motion::materialProperties[group])};
                        auto id = g.value<int32_t>(propertyToId, nullptr, idArgs);
                        void *propertyArgs[] = {&id};
                        const auto materialObject = target(match.handle);
                        if (!g.value<uint8_t>(hasProperty, materialObject, propertyArgs)) {
                            throw std::runtime_error("A stage material does not have the animated shader property");
                        }
                        animated.emplace_back();
                        auto &property = animated.back();
                        property.id = id;
                        if (scalar) {
                            property.setter = setFloat;
                            property.baseline[0] = g.value<float>(getFloat, materialObject, propertyArgs);
                        } else if (group == 2) {
                            property.setter = setOffset;
                            const auto offset = g.value<std::array<float, 2>>(getOffset, materialObject, propertyArgs);
                            std::copy(offset.begin(), offset.end(), property.baseline.begin());
                        } else {
                            property.setter = setColor;
                            property.baseline = g.value<std::array<float, 4>>(getColor, materialObject, propertyArgs);
                        }
                        property.material = match.handle;
                    }
                    auto &bound = animated[entry->second];
                    bound.curves[lane] = keep(builder.build(channel.keys));
                }
            } catch (...) {
                release();
                throw;
            }
        }

        StageMaterialMotion(const StageMaterialMotion &) = delete;
        StageMaterialMotion &operator=(const StageMaterialMotion &) = delete;
        ~StageMaterialMotion() { release(); }

        void sample(float time) {
            dirty = true;
            void *timeArgs[] = {&time};
            for (auto &property : animated) {
                auto value = property.baseline;
                for (size_t lane = 0; lane < property.curves.size(); ++lane) {
                    if (property.curves[lane]) {
                        value[lane] = game.value<float>(evaluate, target(property.curves[lane]), timeArgs);
                        if (!std::isfinite(value[lane])) throw std::runtime_error("Unity returned an invalid stage material value");
                    }
                }
                apply(property, value);
            }
        }

        void restore() noexcept {
            if (!dirty) return;
            for (auto &property : animated) {
                try {
                    apply(property, property.baseline);
                } catch (...) {
                    // Scene unload can destroy the material before the stage callback runs.
                }
            }
            dirty = false;
        }

    private:
        std::u16string fullName(Ref value) {
            const int32_t length = value ? game.api.string_length(value) : 0;
            const char16_t *chars = length > 0 && length <= 256 ? game.api.string_chars(value) : nullptr;
            return chars ? std::u16string(chars, static_cast<size_t>(length)) : std::u16string{};
        }

        void findMaterials(Ref stageRoot, std::map<std::u16string, Material> &requested) {
            const Class object = game.klass("UnityEngine", "Object"), string = game.klass("System", "String");
            const Class renderer = game.klass("UnityEngine", "Renderer"), material = game.klass("UnityEngine", "Material");
            const auto getName = game.method(object, "get_name", false, string);
            const auto getId = game.method(object, "GetInstanceID", false, game.klass("System", "Int32"));
            const Class boolean = game.klass("System", "Boolean"), type = game.klass("System", "Type");
            const auto components = game.method(game.klass("UnityEngine", "GameObject"), "GetComponentsInChildren", false,
                                                game.klass("UnityEngine", "Component"), {type, boolean}, true);
            const auto shared = game.method(renderer, "get_sharedMaterials", false, material, {}, true);
            uint8_t includeInactive = 1;
            void *args[] = {game.api.type_get_object(game.api.class_get_type(renderer)), &includeInactive};
            const Ref renderers = game.call(components, stageRoot, args);
            const auto count = renderers ? game.api.array_length(renderers) : 0;
            if (count > 512) throw std::runtime_error("The stage rig has too many renderers for material animation");
            for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
                const Ref component = game.arrayItem(renderers, i);
                const Ref slots = component ? game.call(shared, component) : nullptr;
                const auto slotCount = slots ? game.api.array_length(slots) : 0;
                if (slotCount > 64) throw std::runtime_error("A stage renderer has too many material slots");
                for (int32_t j = 0; j < static_cast<int32_t>(slotCount); ++j) {
                    const Ref item = game.arrayItem(slots, j);
                    if (!item) continue;
                    const auto match = requested.find(fullName(game.call(getName, item)));
                    if (match == requested.end()) continue;
                    const auto id = game.value<int32_t>(getId, item);
                    if (match->second.handle && match->second.id != id) {
                        throw std::runtime_error("The loaded stage has several distinct materials with an animated name");
                    }
                    if (!match->second.handle) {
                        materials.push_back(keep(item));
                        match->second = {materials.back(), id};
                    }
                }
            }
            for (const auto &entry : requested) {
                if (!entry.second.handle) throw std::runtime_error("An animated material is missing from the loaded stage rig");
            }
        }

        void apply(Property &property, std::array<float, 4> &value) {
            const auto material = target(property.material);
            void *aliveArgs[] = {material};
            if (!material || !game.value<uint8_t>(game.alive, nullptr, aliveArgs)) {
                throw std::runtime_error("A bound stage material was unloaded");
            }
            void *args[] = {&property.id, value.data()};
            game.call(property.setter, material, args);
        }

        uint32_t keep(Ref value) {
            const auto handle = value ? game.api.gchandle_new(value, false) : 0;
            if (!handle) throw std::runtime_error("Unity could not root an animated stage material value");
            return handle;
        }

        Ref target(uint32_t handle) const { return handle ? game.api.gchandle_get_target(handle) : nullptr; }

        void release() noexcept {
            for (const auto &property : animated) {
                for (const auto handle : property.curves) if (handle) game.api.gchandle_free(handle);
            }
            for (auto handle : materials) game.api.gchandle_free(handle);
        }
    };
