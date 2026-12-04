    struct FloorScene {
        struct Handle { uintptr_t pointer; uint32_t version, padding; };
        struct BoundClip { Ref clip; Ref prefab; double age; };

        Game &game;
        const Class graph, handle, playableValue, director, element, runtime, timeline, prefabBehaviour;
        const Class integer, real, single, boolean, systemObject, gameObject, component, particle;
        const Method getGraph, graphValid, rootCount, rootAt, nodeValid, script, inputCount, inputAt;
        const Method clipSource, clipPlayable, prefabSource, localTime;
        const Method activeSelf, activeHierarchy, setActive, getChildren, simulate, playParticles;
        const Field activeClips;
        const Class runtimeList;

        explicit FloorScene(Game &g)
            : game(g),
              graph(g.klass("UnityEngine.Playables", "PlayableGraph")),
              handle(g.klass("UnityEngine.Playables", "PlayableHandle")),
              playableValue(g.klass("UnityEngine.Playables", "Playable")),
              director(g.klass("UnityEngine.Playables", "PlayableDirector")),
              element(g.klass("UnityEngine.Timeline", "RuntimeElement")),
              runtime(g.klass("UnityEngine.Timeline", "RuntimeClip")),
              timeline(g.klass("UnityEngine.Timeline", "TimelinePlayable")),
              prefabBehaviour(g.klass("UnityEngine.Timeline", "PrefabControlPlayable")),
              integer(g.klass("System", "Int32")),
              real(g.klass("System", "Double")),
              single(g.klass("System", "Single")),
              boolean(g.klass("System", "Boolean")),
              systemObject(g.klass("System", "Object")),
              gameObject(g.klass("UnityEngine", "GameObject")),
              component(g.klass("UnityEngine", "Component")),
              particle(g.klass("UnityEngine", "ParticleSystem")),
              getGraph(g.method(director, "get_playableGraph", false, graph)),
              graphValid(g.method(graph, "IsValid_Injected", true, boolean, {graph})),
              rootCount(g.method(graph, "GetRootPlayableCount_Injected", true, integer, {graph})),
              rootAt(g.method(graph, "GetRootPlayableInternal_Injected", true, noResult(), {graph, integer, handle})),
              nodeValid(g.method(handle, "IsValid_Injected", true, boolean, {handle})),
              script(g.method(handle, "GetScriptInstance_Injected", true, systemObject, {handle})),
              inputCount(g.method(handle, "GetInputCount_Injected", true, integer, {handle})),
              inputAt(g.method(handle, "GetInputHandle_Injected", true, noResult(), {handle, integer, handle})),
              clipSource(g.method(runtime, "get_clip", false, clipClass())),
              clipPlayable(g.method(runtime, "get_playable", false, playableValue)),
              prefabSource(g.method(prefabBehaviour, "get_prefabInstance", false, gameObject)),
              localTime(g.method(clipClass(), "ToLocalTime", false, real, {real})),
              activeSelf(g.method(gameObject, "get_activeSelf", false, boolean)),
              activeHierarchy(g.method(gameObject, "get_activeInHierarchy", false, boolean)),
              setActive(g.method(gameObject, "SetActive", false, noResult(), {boolean})),
              getChildren(g.method(gameObject, "GetComponentsInChildren", false, component, {g.klass("System", "Type")}, true)),
              simulate(g.method(particle, "Simulate", false, noResult(), {single, boolean, boolean, boolean})),
              playParticles(g.method(particle, "Play", false, noResult(), {boolean})),
              activeClips(g.api.class_get_field_from_name(timeline, "m_CurrentListOfActiveClips")),
              runtimeList(activeClips ? g.api.class_from_type(g.api.field_get_type(activeClips)) : nullptr) {
            for (const Class type : {graph, handle, playableValue}) {
                uint32_t align = 0;
                if (g.api.class_value_size(type, &align) != sizeof(Handle) || align != alignof(Handle)) {
                    throw std::runtime_error("Original Floor playable handle ABI changed");
                }
            }
            if (!runtimeList || std::strcmp(g.api.class_get_name(runtimeList), "List`1") != 0) {
                throw std::runtime_error("Original Floor runtime clip list differs");
            }
        }

        Class noResult() { return game.klass("System", "Void"); }
        Class clipClass() { return game.klass("UnityEngine.Timeline", "TimelineClip"); }

        Ref scriptInstance(Handle &value) {
            if (!value.pointer) return nullptr;
            void *args[] = {&value};
            return game.value<uint8_t>(nodeValid, nullptr, args) ? game.call(script, nullptr, args) : nullptr;
        }

        Ref boundPrefab(Handle root) {
            std::array<Handle, 24> pending{};
            pending[0] = root;
            size_t next = 0, count = 1;
            Ref found = nullptr;
            while (next < count) {
                auto &node = pending[next++];
                if (!node.pointer) continue;
                void *args[] = {&node};
                if (!game.value<uint8_t>(nodeValid, nullptr, args)) continue;
                const Ref behaviour = game.call(script, nullptr, args);
                if (behaviour && game.api.object_get_class(behaviour) == prefabBehaviour) {
                    const Ref item = game.call(prefabSource, behaviour);
                    if (found || !item) throw std::runtime_error("Original Floor clip has ambiguous prefab control");
                    found = item;
                    continue;
                }
                const auto children = game.value<int32_t>(inputCount, nullptr, args);
                if (children < 0 || static_cast<size_t>(children) > pending.size() - count) {
                    throw std::runtime_error("Original Floor clip graph has an unsupported shape");
                }
                for (int32_t i = 0; i < children; ++i) {
                    void *input[] = {&node, &i, &pending[count++]};
                    game.call(inputAt, nullptr, input);
                }
            }
            if (!found) throw std::runtime_error("Original Floor clip has no live prefab");
            return found;
        }

        std::vector<BoundClip> read(Ref owningDirector, Ref floorTrack, Method getParent) {
            double time = game.value<double>(game.getTime, owningDirector);
            if (!std::isfinite(time)) throw std::runtime_error("Original Floor owner clock is unavailable");
            auto nativeGraph = game.value<Handle>(getGraph, owningDirector);
            void *graphArgs[] = {&nativeGraph};
            if (!game.value<uint8_t>(graphValid, nullptr, graphArgs)) {
                throw std::runtime_error("Original Floor graph is invalid");
            }
            const auto roots = game.value<int32_t>(rootCount, nullptr, graphArgs);
            if (roots <= 0 || roots > 64) throw std::runtime_error("Original Floor graph root count is unsupported");
            Ref compiled = nullptr;
            for (int32_t i = 0; i < roots; ++i) {
                Handle root{};
                void *rootArgs[] = {&nativeGraph, &i, &root};
                game.call(rootAt, nullptr, rootArgs);
                const Ref instance = scriptInstance(root);
                if (!instance || game.api.object_get_class(instance) != timeline) continue;
                if (compiled && compiled != instance) {
                    throw std::runtime_error("Multiple original Floor timeline graphs");
                }
                compiled = instance;
            }
            if (!compiled) throw std::runtime_error("Original Floor timeline graph is missing");
            Ref list = nullptr;
            game.api.field_get_value(compiled, activeClips, &list);
            if (!list || game.api.object_get_class(list) != runtimeList) {
                throw std::runtime_error("Original Floor active runtime list changed type");
            }
            int32_t size = -1;
            game.api.field_get_value(list, game.field(runtimeList, "_size", integer), &size);
            const Field items = game.api.class_get_field_from_name(runtimeList, "_items");
            const Class array = items ? game.api.class_from_type(game.api.field_get_type(items)) : nullptr;
            if (size < 0 || size > 1024 || !array || game.api.class_get_element_class(array) != element ||
                game.api.class_get_rank(array) != 1) {
                throw std::runtime_error("Original Floor active runtime array differs");
            }
            Ref elements = nullptr;
            game.api.field_get_value(list, items, &elements);
            if (!elements || game.api.array_length(elements) < static_cast<uintptr_t>(size)) {
                throw std::runtime_error("Original Floor active runtime array is unavailable");
            }
            std::vector<BoundClip> selected;
            for (int32_t i = 0; i < size; ++i) {
                const Ref entry = game.arrayItem(elements, i);
                if (!entry || game.api.object_get_class(entry) != runtime) continue;
                const Ref clip = game.call(clipSource, entry);
                if (!clip || game.call(getParent, clip) != floorTrack) continue;
                const Ref prefab = boundPrefab(game.value<Handle>(clipPlayable, entry));
                void *args[] = {&time};
                const double age = game.value<double>(localTime, clip, args);
                if (!std::isfinite(age) || age < 0 || age > 30 || selected.size() >= MV_TIMELINE_EDIT_LIMIT) {
                    throw std::runtime_error("Original Floor particle sample span is unsupported");
                }
                selected.push_back({clip, prefab, age});
            }
            return selected;
        }

        void sample(Ref owner, Ref track, Method getParent, const std::vector<Ref> &expected, bool playingNow) {
            const auto scheduled = read(owner, track, getParent);
            if (scheduled.size() != expected.size() || std::any_of(scheduled.begin(), scheduled.end(), [&](const BoundClip &bound) {
                    return std::find(expected.begin(), expected.end(), bound.clip) == expected.end();
                })) {
                throw std::runtime_error("Original Floor interval graph did not schedule the edited clip set (" +
                                         std::to_string(expected.size()) + "/" + std::to_string(scheduled.size()) + ")");
            }
            for (const auto &bound : scheduled) {
                uint8_t enabled = 1;
                if (!game.value<uint8_t>(activeSelf, bound.prefab)) {
                    void *enableArgs[] = {&enabled};
                    game.call(setActive, bound.prefab, enableArgs);
                }
                if (!game.value<uint8_t>(activeHierarchy, bound.prefab)) {
                    throw std::runtime_error("Original Floor playable prefab is hidden by its stage");
                }
                void *typeArgs[] = {game.api.type_get_object(game.api.class_get_type(particle))};
                const Ref systems = game.call(getChildren, bound.prefab, typeArgs);
                const auto count = systems ? game.api.array_length(systems) : 0;
                if (!count || count > 128) throw std::runtime_error("Original Floor prefab has unsupported particle systems");
                float age = static_cast<float>(bound.age);
                uint8_t withChildren = 0, restart = 1, fixed = 1;
                void *sampleArgs[] = {&age, &withChildren, &restart, &fixed};
                void *playArgs[] = {&withChildren};
                for (int32_t i = 0; i < static_cast<int32_t>(count); ++i) {
                    const Ref system = game.arrayItem(systems, i);
                    if (!system || game.api.object_get_class(system) != particle) {
                        throw std::runtime_error("Original Floor particle system lacks its actual Unity type");
                    }
                    game.call(simulate, system, sampleArgs);
                    if (playingNow) game.call(playParticles, system, playArgs);
                }
            }
        }
    };
