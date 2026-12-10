    struct PerformerLighting {
        explicit PerformerLighting(Game &g, Ref director, Ref stageRoot, int32_t asset) : game(g) {
            const Class object = game.klass("UnityEngine", "Object"), boolean = game.klass("System", "Boolean");
            const Class string = game.klass("System", "String"), integer = game.klass("System", "Int32");
            const Class shader = game.klass("UnityEngine", "Shader"), material = game.klass("UnityEngine", "Material");
            const Class texture = game.klass("UnityEngine", "Texture"), voidType = game.klass("System", "Void");
            getName = game.method(object, "get_name", false, string);
            getId = game.method(object, "GetInstanceID", false, integer);
            getShader = game.method(material, "get_shader", false, shader);
            setShader = game.method(material, "set_shader", false, voidType, {shader});
            getKeywords = game.method(material, "get_shaderKeywords", false, string, {}, true);
            getQueue = game.method(material, "get_renderQueue", false, integer);
            setQueue = game.method(material, "set_renderQueue", false, voidType, {integer});
            getTexture = game.method(material, "get_mainTexture", false, texture);
            const Ref materialAsset = carrier(stageRoot);
            // The setter takes String[]. Its typed parameter is the actual array class.
            const auto probe = game.call(getKeywords, materialAsset);
            if (!probe) throw std::runtime_error("Original performer shader keyword array is unavailable");
            setKeywords = game.method(material, "set_shaderKeywords", false, voidType, {game.api.object_get_class(probe)});
            try {
                const Ref replacement = game.call(getShader, materialAsset);
                if (!isAlive(replacement) || !game.value<uint8_t>(game.method(shader, "get_isSupported", false, boolean), replacement)) {
                    throw std::runtime_error("The stage performer shader is unavailable on this device");
                }
                const auto name = game.text(game.call(getName, replacement));
                const std::string prefix = "Elichika/Member/stage_" + std::to_string(asset) + "_";
                constexpr std::u16string_view suffix = u"_balanced";
                const std::u16string expected(prefix.begin(), prefix.end());
                if (name.size() <= expected.size() + suffix.size() || name.size() > 128 ||
                    name.substr(0, expected.size()) != expected || name.substr(name.size() - suffix.size()) != suffix) {
                    throw std::runtime_error("The stage performer shader does not match the current MV");
                }
                const auto propertyToId = game.method(shader, "PropertyToID", true, integer, {string});
                const auto hasProperty = game.method(material, "HasProperty", false, boolean, {integer});
                const auto findPass = game.method(material, "FindPass", false, integer, {string});
                for (const char *property : {"_MainTex", "_TintColor", "_AmbientColor", "_RimlightColor",
                                             "_RimglightIntensity", "_CheekIntensity", "_MatcapTex", "_EmissiveTex"}) {
                    void *nameArgs[] = {game.api.string_new(property)};
                    auto id = game.value<int32_t>(propertyToId, nullptr, nameArgs);
                    void *idArgs[] = {&id};
                    if (!game.value<uint8_t>(hasProperty, materialAsset, idArgs)) {
                        throw std::runtime_error("The stage performer shader has an incompatible material interface");
                    }
                }
                for (const char *pass : {"MAIN", "OUTLINE", "DEPTH"}) {
                    void *args[] = {game.api.string_new(pass)};
                    if (game.value<int32_t>(findPass, materialAsset, args) < 0) {
                        throw std::runtime_error(std::string("The stage performer shader is missing ") + pass);
                    }
                }

                owner = keep(director);
                rig = keep(stageRoot);
                replacementShader = keep(replacement);
                collect(director);
                if (slots.empty()) throw std::runtime_error("The original MV has no compatible performer materials");
                for (auto &slot : slots) apply(slot);
            } catch (...) {
                close();
                throw;
            }
        }

        PerformerLighting(const PerformerLighting &) = delete;
        PerformerLighting &operator=(const PerformerLighting &) = delete;

        bool belongsTo(Ref director) {
            return director && director == target(owner) && isAlive(director) && isAlive(target(rig));
        }

        std::string summary() const {
            return "Original performer lighting materials=" + std::to_string(slots.size()) + " members=" + members;
        }

        void close() noexcept {
            const Ref replacement = target(replacementShader);
            for (auto it = slots.rbegin(); it != slots.rend(); ++it) {
                auto &slot = *it;
                try {
                    const Ref material = target(slot.material), shader = target(slot.shader);
                    if (slot.changed && isAlive(material) && isAlive(shader) && game.call(getShader, material) == replacement) {
                        void *args[] = {shader};
                        game.call(setShader, material, args);
                        restoreState(slot, material);
                    }
                } catch (...) {
                    // The original scene may have destroyed the material during exit.
                }
                release(slot.keywords);
                release(slot.shader);
                release(slot.material);
            }
            slots.clear();
            release(replacementShader);
            release(rig);
            release(owner);
        }

    private:
        struct Slot {
            uint32_t material = 0, shader = 0, keywords = 0;
            int32_t texture = 0, renderQueue = 0;
            bool changed = false;
        };
        Game &game;
        Method getName = nullptr, getId = nullptr, getShader = nullptr, setShader = nullptr;
        Method getKeywords = nullptr, setKeywords = nullptr, getQueue = nullptr, setQueue = nullptr, getTexture = nullptr;
        uint32_t owner = 0, rig = 0, replacementShader = 0;
        std::vector<Slot> slots;
        std::string members;

        Ref carrier(Ref stageRoot) {
            const Class gameObject = game.klass("UnityEngine", "GameObject"), transform = game.klass("UnityEngine", "Transform");
            const Class component = game.klass("UnityEngine", "Component"), type = game.klass("System", "Type");
            const Class string = game.klass("System", "String"), boolean = game.klass("System", "Boolean");
            const Class renderer = game.klass("UnityEngine", "Renderer"), filter = game.klass("UnityEngine", "MeshFilter");
            const Class material = game.klass("UnityEngine", "Material"), mesh = game.klass("UnityEngine", "Mesh");
            const auto root = game.call(game.method(gameObject, "get_transform", false, transform), stageRoot);
            void *path[] = {game.api.string_new("ElichikaPerformerLighting")};
            const Ref node = root ? game.call(game.method(transform, "Find", false, transform, {string}), root, path) : nullptr;
            if (!node || game.call(game.method(transform, "get_parent", false, transform), node) != root) {
                throw std::runtime_error("The active stage has no direct performer lighting carrier");
            }
            const Ref object = game.call(game.method(component, "get_gameObject", false, gameObject), node);
            const auto getComponents = game.method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
            uint8_t includeInactive = 1;
            void *rendererArgs[] = {game.api.type_get_object(game.api.class_get_type(renderer)), &includeInactive};
            const Ref renderers = game.call(getComponents, object, rendererArgs);
            const Ref draw = renderers && game.api.array_length(renderers) == 1 ? game.arrayItem(renderers, 0) : nullptr;
            if (!draw || game.api.object_get_class(draw) != game.klass("UnityEngine", "MeshRenderer") ||
                game.call(game.method(component, "get_gameObject", false, gameObject), draw) != object ||
                game.value<uint8_t>(game.method(renderer, "get_enabled", false, boolean), draw)) {
                throw std::runtime_error("The stage performer lighting carrier is not a disabled MeshRenderer");
            }
            const Ref materials = game.call(game.method(renderer, "get_sharedMaterials", false, material, {}, true), draw);
            const Ref result = materials && game.api.array_length(materials) == 1 ? game.arrayItem(materials, 0) : nullptr;
            void *filterArgs[] = {game.api.type_get_object(game.api.class_get_type(filter)), &includeInactive};
            const Ref filters = game.call(getComponents, object, filterArgs);
            for (uintptr_t i = 0, n = filters ? game.api.array_length(filters) : 0; i < n; ++i) {
                if (n > 1 || game.call(game.method(filter, "get_sharedMesh", false, mesh), game.arrayItem(filters, i))) {
                    throw std::runtime_error("The stage performer lighting carrier has geometry");
                }
            }
            if (!result) throw std::runtime_error("The stage performer lighting carrier has no material");
            return result;
        }

        void collect(Ref director) {
            const Class directorBase = game.klass("LLAS.Scene.Live", "LiveDirectorBase");
            const Class managerType = game.klass("LLAS.Scene.Live.Components", "LiveCoreMemberManager");
            const Class memberType = game.klass("LLAS.Scene.Live.Components", "LiveCoreMember");
            const Class memberBase = game.klass("LLAS.Components.Members", "CommonCoreMember");
            const Class memberInfo = game.klass("LLAS.Components.Members", "MemberInfo");
            const Class parts = game.klass("LLAS.Components.Members", "BodyPartManager");
            const Class animator = game.klass("UnityEngine", "Animator"), boolean = game.klass("System", "Boolean");
            const Class component = game.klass("UnityEngine", "Component"), gameObject = game.klass("UnityEngine", "GameObject");
            const Class transform = game.klass("UnityEngine", "Transform");
            const Class renderer = game.klass("UnityEngine", "Renderer"), material = game.klass("UnityEngine", "Material");
            const Class type = game.klass("System", "Type"), integer = game.klass("System", "Int32");
            const auto getParts = game.method(memberBase, "get_BodyParts", false, parts);
            const auto initialized = game.method(memberBase, "get_IsInitialized", false, boolean);
            const auto getMemberInfo = game.method(memberType, "get_MemberInfo", false, memberInfo);
            const auto getMemberId = game.method(memberInfo, "get_MasterId", false, integer);
            const auto getAnimator = game.method(parts, "get_Animator", false, animator);
            const auto getGameObject = game.method(component, "get_gameObject", false, gameObject);
            const auto getTransform = game.method(component, "get_transform", false, transform);
            const auto getParent = game.method(transform, "get_parent", false, transform);
            const auto getChildren = game.method(gameObject, "GetComponentsInChildren", false, component, {type, boolean}, true);
            const auto shared = game.method(renderer, "get_sharedMaterials", false, material, {}, true);
            const Ref manager = game.call(game.method(directorBase, "get_MemberManager", false, managerType), director);
            const Ref cast = manager ? game.call(game.method(managerType, "get_Members", false, memberType, {}, true), manager) : nullptr;
            const auto count = cast ? game.api.array_length(cast) : 0;
            if (!count || count > 12) throw std::runtime_error("The initialized original MV cast is unavailable");
            uint8_t includeInactive = 1;
            void *args[] = {game.api.type_get_object(game.api.class_get_type(renderer)), &includeInactive};
            std::set<int32_t> seen;
            std::set<int32_t> propMaterials;
            for (int32_t index = 0; index < static_cast<int32_t>(count); ++index) {
                const Ref member = game.arrayItem(cast, index);
                if (!member) continue;
                if (!game.value<uint8_t>(initialized, member)) {
                    throw std::runtime_error("An original MV performer has not finished material initialization");
                }
                const Ref body = game.call(getParts, member);
                const Ref animation = body ? game.call(getAnimator, body) : nullptr;
                const Ref model = animation ? game.call(getGameObject, animation) : nullptr;
                if (!model) throw std::runtime_error("An initialized original MV performer has no model");
                const Ref modelTransform = game.call(getTransform, animation);
                const Ref renderers = game.call(getChildren, model, args);
                const auto draws = renderers ? game.api.array_length(renderers) : 0;
                if (draws > 256) throw std::runtime_error("The original performer has too many renderers");
                std::set<int32_t> memberMaterials;
                for (int32_t i = 0; i < static_cast<int32_t>(draws); ++i) {
                    const Ref draw = game.arrayItem(renderers, i);
                    const Ref materials = draw ? game.call(shared, draw) : nullptr;
                    const auto materialCount = materials ? game.api.array_length(materials) : 0;
                    if (materialCount > 64) throw std::runtime_error("An original performer has too many material slots");
                    bool attachedProp = false;
                    Ref node = draw ? game.call(getTransform, draw) : nullptr;
                    for (unsigned depth = 0; node && node != modelTransform && depth < 64; ++depth) {
                        if (game.text(game.call(getName, node)) == u"ElichikaHandProp") {
                            attachedProp = true;
                            break;
                        }
                        node = game.call(getParent, node);
                    }
                    for (int32_t j = 0; j < static_cast<int32_t>(materialCount); ++j) {
                        const Ref item = game.arrayItem(materials, j);
                        const Ref shader = item ? game.call(getShader, item) : nullptr;
                        if (!shader || game.text(game.call(getName, shader)) != u"AS/Member") continue;
                        const int32_t id = game.value<int32_t>(getId, item);
                        if (attachedProp) {
                            propMaterials.insert(id);
                            continue;
                        }
                        memberMaterials.insert(id);
                        if (seen.insert(id).second) add(item, shader);
                    }
                }
                const Ref info = game.call(getMemberInfo, member);
                if (!members.empty()) members += ',';
                members += std::to_string(info ? game.value<int32_t>(getMemberId, info) : 0) + ':' +
                           std::to_string(memberMaterials.size());
            }
            for (int32_t id : propMaterials) {
                if (seen.count(id)) throw std::runtime_error("A performer shader material is shared with an attached prop");
            }
        }

        void add(Ref material, Ref shader) {
            if (slots.size() >= 512) throw std::runtime_error("The original MV has too many performer materials");
            slots.emplace_back();
            auto &slot = slots.back();
            slot.material = keep(material);
            slot.shader = keep(shader);
            slot.keywords = keep(game.call(getKeywords, material));
            slot.renderQueue = game.value<int32_t>(getQueue, material);
            slot.texture = mainTextureId(material);
        }

        int32_t mainTextureId(Ref material) {
            const Ref texture = game.call(getTexture, material);
            return texture ? game.value<int32_t>(getId, texture) : 0;
        }

        std::multiset<std::u16string> keywordNames(Ref array) {
            const auto count = array ? game.api.array_length(array) : 0;
            if (count > 128) throw std::runtime_error("An original performer has too many shader keywords");
            std::multiset<std::u16string> result;
            for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
                result.emplace(game.text(game.arrayItem(array, i)));
            }
            return result;
        }

        void restoreState(const Slot &slot, Ref material) {
            int32_t queue = slot.renderQueue;
            if (game.value<int32_t>(getQueue, material) != queue) {
                void *args[] = {&queue};
                game.call(setQueue, material, args);
            }
            const Ref original = target(slot.keywords);
            const auto expected = keywordNames(original);
            if (keywordNames(game.call(getKeywords, material)) == expected) return;
            void *args[] = {original};
            game.call(setKeywords, material, args);
            if (keywordNames(game.call(getKeywords, material)) != expected) {
                throw std::runtime_error("The original performer material rejected its shader keywords");
            }
        }

        void apply(Slot &slot) {
            const Ref material = target(slot.material), shader = target(replacementShader);
            if (!isAlive(material) || game.call(getShader, material) != target(slot.shader)) {
                throw std::runtime_error("The original performer material changed before lighting was bound");
            }
            void *args[] = {shader};
            slot.changed = true;
            game.call(setShader, material, args);
            restoreState(slot, material);
            if (game.call(getShader, material) != shader || mainTextureId(material) != slot.texture ||
                game.value<int32_t>(getQueue, material) != slot.renderQueue) {
                throw std::runtime_error("The original performer material did not keep its rendering state");
            }
        }

        bool isAlive(Ref value) {
            void *args[] = {value};
            return value && game.value<uint8_t>(game.alive, nullptr, args);
        }

        uint32_t keep(Ref value) {
            const uint32_t handle = value ? game.api.gchandle_new(value, false) : 0;
            if (!handle) throw std::runtime_error("Unity could not retain the stage performer lighting");
            return handle;
        }

        Ref target(uint32_t handle) const { return handle ? game.api.gchandle_get_target(handle) : nullptr; }

        void release(uint32_t &handle) {
            if (handle) game.api.gchandle_free(handle);
            handle = 0;
        }
    };
