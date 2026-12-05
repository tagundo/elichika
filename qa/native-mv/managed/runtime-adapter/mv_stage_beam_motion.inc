    struct StageBeamMotion {
        using Position = std::array<float, 3>;
        struct Emitter {
            uint32_t filter = 0, renderer = 0, original = 0, mesh = 0, positions = 0, boxed = 0;
            bool originallyVisible = false, visible = false;
            int32_t lastTick = -1;
            mv_stage_motion::Beam definition;
            std::vector<Position> baseline;
        };

        Game &game;
        std::vector<Emitter> emitters;
        Method setVisible, setSharedMesh, setVertices = nullptr, bounds, destroy;

        StageBeamMotion(Game &g, Ref root, const std::vector<mv_stage_motion::Beam> &definitions) : game(g) {
            const Class gameObject = g.klass("UnityEngine", "GameObject"), transform = g.klass("UnityEngine", "Transform");
            const Class renderer = g.klass("UnityEngine", "Renderer"), filter = g.klass("UnityEngine", "MeshFilter");
            const Class meshRenderer = g.klass("UnityEngine", "MeshRenderer"), mesh = g.klass("UnityEngine", "Mesh");
            const Class vector = g.klass("UnityEngine", "Vector3"), type = g.klass("System", "Type");
            const Class component = g.klass("UnityEngine", "Component"), object = g.klass("UnityEngine", "Object");
            const Class string = g.klass("System", "String"), noResult = g.klass("System", "Void");
            const Class boolean = g.klass("System", "Boolean"), integer = g.klass("System", "Int32");
            const auto findChild = g.method(transform, "Find", false, transform, {string});
            const auto getTransform = g.method(gameObject, "get_transform", false, transform);
            const auto getComponent = g.method(component, "GetComponent", false, component, {type});
            const auto getVisible = g.method(renderer, "get_enabled", false, boolean);
            const auto getSharedMesh = g.method(filter, "get_sharedMesh", false, mesh);
            const auto getMesh = g.method(filter, "get_mesh", false, mesh);
            const auto getReadable = g.method(mesh, "get_isReadable", false, boolean);
            const auto vertexCount = g.method(mesh, "get_vertexCount", false, integer);
            const auto getVertices = g.method(mesh, "get_vertices", false, vector, {}, true);
            const auto markDynamic = g.method(mesh, "MarkDynamic", false, noResult);
            setVisible = g.method(renderer, "set_enabled", false, noResult, {boolean});
            setSharedMesh = g.method(filter, "set_sharedMesh", false, noResult, {mesh});
            bounds = g.method(mesh, "RecalculateBounds", false, noResult);
            destroy = g.method(object, "Destroy", true, noResult, {object});
            const auto stageTransform = g.call(getTransform, root);
            const auto rendererType = g.api.type_get_object(g.api.class_get_type(meshRenderer));
            const auto filterType = g.api.type_get_object(g.api.class_get_type(filter));
            uint32_t alignment = 0;
            if (!stageTransform || !rendererType || !filterType || g.api.class_value_size(vector, &alignment) != sizeof(Position) ||
                alignment > alignof(Position)) {
                throw std::runtime_error("Original Unity stage laser geometry API is incompatible");
            }
            emitters.reserve(definitions.size());
            try {
                for (const auto &definition : definitions) {
                    auto &emitter = emitters.emplace_back();
                    emitter.definition = definition;
                    void *findArgs[] = {g.api.string_new(definition.path.c_str())};
                    const Ref joint = g.call(findChild, stageTransform, findArgs);
                    void *filterArgs[] = {filterType}, *rendererArgs[] = {rendererType};
                    const Ref meshFilter = joint ? g.call(getComponent, joint, filterArgs) : nullptr;
                    const Ref render = joint ? g.call(getComponent, joint, rendererArgs) : nullptr;
                    const Ref original = meshFilter ? g.call(getSharedMesh, meshFilter) : nullptr;
                    const int32_t expected = definition.rays * 18;
                    if (!render || !original || !g.value<uint8_t>(getReadable, original) ||
                        g.value<int32_t>(vertexCount, original) != expected) {
                        throw std::runtime_error("Stage laser requires its dedicated readable mesh and authored vertex count");
                    }
                    emitter.filter = keep(meshFilter);
                    emitter.renderer = keep(render);
                    emitter.original = keep(original);
                    emitter.visible = emitter.originallyVisible = g.value<uint8_t>(getVisible, render);
                    const Ref dynamic = g.call(getMesh, meshFilter);
                    if (!dynamic || dynamic == original) throw std::runtime_error("Unity did not isolate the stage laser mesh");
                    emitter.mesh = keep(dynamic);
                    g.call(markDynamic, dynamic);
                    const auto vertices = g.call(getVertices, dynamic);
                    if (!vertices || g.api.array_length(vertices) != static_cast<uintptr_t>(expected)) {
                        throw std::runtime_error("The authored laser mesh has invalid vertex storage");
                    }
                    emitter.positions = keep(vertices);
                    if (!setVertices) {
                        setVertices = g.method(mesh, "set_vertices", false, noResult, {g.api.object_get_class(vertices)});
                    }
                    emitter.baseline.reserve(expected);
                    for (int32_t i = 0; i < expected; ++i) {
                        const auto boxed = g.arrayItem(vertices, i);
                        const auto raw = boxed && g.api.object_get_class(boxed) == vector ? g.api.object_unbox(boxed) : nullptr;
                        if (!raw) throw std::runtime_error("Unity returned an invalid laser vertex");
                        Position position{};
                        std::memcpy(position.data(), raw, sizeof(position));
                        emitter.baseline.push_back(position);
                    }
                    validateBaseline(emitter);
                    Position zero{};
                    emitter.boxed = keep(g.api.value_box(vector, zero.data()));
                    visible(emitter, false);
                }
            } catch (...) {
                close();
                throw;
            }
        }

        StageBeamMotion(const StageBeamMotion &) = delete;
        StageBeamMotion &operator=(const StageBeamMotion &) = delete;
        ~StageBeamMotion() { release(); }

        void sample(double time) {
            for (auto &emitter : emitters) {
                const auto &beam = emitter.definition;
                auto span = std::upper_bound(beam.spans.begin(), beam.spans.end(), time,
                                             [](double moment, const auto &segment) { return moment < segment.start; });
                if (span == beam.spans.begin() || time >= (--span)->end) {
                    visible(emitter, false);
                    continue;
                }
                const auto tick = static_cast<int32_t>(std::floor((time - span->start + span->phase) * 60.0 + 1e-8));
                const bool lit = beam.interval == 0 || tick % (2 * beam.interval) < beam.interval;
                if (lit && tick != emitter.lastTick) updateVertices(emitter, tick);
                visible(emitter, lit);
            }
        }

        void close() noexcept {
            for (auto &emitter : emitters) {
                try {
                    if (const auto filter = target(emitter.filter); filter && emitter.original) {
                        void *args[] = {target(emitter.original)};
                        game.call(setSharedMesh, filter, args);
                    }
                    if (emitter.renderer) visible(emitter, emitter.originallyVisible);
                } catch (...) {
                    // The owning Unity scene may already be unloading.
                }
                try {
                    if (const auto mesh = target(emitter.mesh)) {
                        void *args[] = {mesh};
                        game.call(destroy, nullptr, args);
                    }
                } catch (...) {
                    // The original worker retires with its scene.
                }
            }
            release();
        }

    private:
        static std::array<double, 2> endpoint(const mv_stage_motion::Beam &beam, int ray, int tick) {
            constexpr double radians = 0.017453292519943295;
            const double angle = (135.0 + tick * static_cast<double>(beam.rotation) +
                                  ray * static_cast<double>(beam.spread) / beam.rays) * radians;
            return {beam.radius * std::cos(angle), beam.radius * std::sin(angle)};
        }

        static void validateBaseline(const Emitter &emitter) {
            const auto &beam = emitter.definition;
            const float direction = emitter.baseline[6][2] < 0 ? -1 : 1;
            const std::array<double, 3> fractions{0, beam.midpoint, 1};
            for (int ray = 0; ray < beam.rays; ++ray) {
                const auto center = endpoint(beam, ray, 0);
                for (int grid = 0; grid < 2; ++grid) {
                    for (int row = 0; row < 3; ++row) {
                        const auto fraction = fractions[row];
                        const auto width = beam.nearWidth + (beam.farWidth - beam.nearWidth) * fraction;
                        for (int lane = 0; lane < 3; ++lane) {
                            std::array<double, 3> expected{center[0] * fraction, center[1] * fraction,
                                                           beam.depth * direction * fraction};
                            expected[1 - grid] += lane == 0 ? 0 : lane == 1 ? width : -width;
                            const auto &actual = emitter.baseline[18 * ray + 9 * grid + 3 * row + lane];
                            for (int axis = 0; axis < 3; ++axis) {
                                if (!(std::abs(actual[axis] - expected[axis]) <= 0.001 + 0.00005 * std::abs(expected[axis]))) {
                                    throw std::runtime_error("The stage laser mesh does not match its authored tick-zero crossed grids");
                                }
                            }
                        }
                    }
                }
            }
        }

        void updateVertices(Emitter &emitter, int32_t tick) {
            const auto &beam = emitter.definition;
            const std::array<double, 3> fractions{0, beam.midpoint, 1};
            const Ref array = target(emitter.positions), box = target(emitter.boxed), mesh = target(emitter.mesh);
            auto raw = box ? game.api.object_unbox(box) : nullptr;
            if (!raw || !array || !mesh) throw std::runtime_error("The stage laser vertex storage was unloaded");
            int32_t index = 0;
            void *itemArgs[] = {box, &index};
            for (int ray = 0; ray < beam.rays; ++ray) {
                const auto base = endpoint(beam, ray, 0), next = endpoint(beam, ray, tick);
                for (int grid = 0; grid < 2; ++grid) {
                    for (double weight : fractions) {
                        const float dx = static_cast<float>((next[0] - base[0]) * weight);
                        const float dy = static_cast<float>((next[1] - base[1]) * weight);
                        for (int lane = 0; lane < 3; ++lane, ++index) {
                            auto position = emitter.baseline[index];
                            if (dx != 0) position[0] += dx;
                            if (dy != 0) position[1] += dy;
                            std::memcpy(raw, position.data(), sizeof(position));
                            game.call(game.setArrayItem, array, itemArgs);
                        }
                    }
                }
            }
            void *args[] = {array};
            game.call(setVertices, mesh, args);
            game.call(bounds, mesh);
            emitter.lastTick = tick;
        }

        void visible(Emitter &emitter, bool value) {
            if (value == emitter.visible) return;
            uint8_t enabled = value;
            void *args[] = {&enabled};
            game.call(setVisible, target(emitter.renderer), args);
            emitter.visible = value;
        }

        uint32_t keep(Ref object) {
            const auto handle = object ? game.api.gchandle_new(object, false) : 0;
            if (!handle) throw std::runtime_error("Unity could not retain a stage laser resource");
            return handle;
        }

        Ref target(uint32_t handle) const { return handle ? game.api.gchandle_get_target(handle) : nullptr; }

        void release() noexcept {
            for (auto &emitter : emitters) {
                for (const auto handle : {emitter.filter, emitter.renderer, emitter.original, emitter.mesh, emitter.positions, emitter.boxed}) {
                    if (handle) game.api.gchandle_free(handle);
                }
            }
            emitters.clear();
        }
    };
