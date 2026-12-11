    // MVSTG06 stored takes (mv_stage_takes.h, stage_stored_takes.py). Every time-varying SIFAC take is kept once
    // on its own clock; after the stage clip has been sampled, each stored joint property gets its take's pose at
    // the lane clock of the song time. The decoder refuses a stored (path, property) that a legacy curve or another
    // group also drives (D8), so these writes never fight SampleAnimation over a property.
    struct StageStoredMotion {
        struct Joint {
            uint32_t handle = 0;
            std::array<float, 3> position{}, scale{};
            std::array<float, 4> rotation{};
        };
        struct Binding {
            size_t target = 0, joint = 0;
        };

        Game &game;
        std::vector<mv_stage_takes::Group> groups;
        std::vector<std::vector<Binding>> bindings;  // per group, per target
        std::vector<Joint> joints;
        Method setPosition = nullptr, setScale = nullptr, setRotation = nullptr;

        StageStoredMotion(Game &g, Ref stageRoot, const std::vector<mv_stage_takes::Group> &definitions)
            : game(g), groups(definitions) {
            const Class gameObject = g.klass("UnityEngine", "GameObject"), transform = g.klass("UnityEngine", "Transform");
            const Class string = g.klass("System", "String"), voidType = g.klass("System", "Void");
            const Class vector = g.klass("UnityEngine", "Vector3"), quaternion = g.klass("UnityEngine", "Quaternion");
            const auto findChild = g.method(transform, "Find", false, transform, {string});
            const auto getTransform = g.method(gameObject, "get_transform", false, transform);
            const auto getPosition = g.method(transform, "get_localPosition", false, vector);
            const auto getScale = g.method(transform, "get_localScale", false, vector);
            const auto getRotation = g.method(transform, "get_localRotation", false, quaternion);
            setPosition = g.method(transform, "set_localPosition", false, voidType, {vector});
            setScale = g.method(transform, "set_localScale", false, voidType, {vector});
            setRotation = g.method(transform, "set_localRotation", false, voidType, {quaternion});
            const auto stageTransform = stageRoot ? g.call(getTransform, stageRoot) : nullptr;
            if (!stageTransform || groups.empty()) throw std::runtime_error("Stored stage takes have no compatible hierarchy");
            std::map<std::string, size_t> byPath;
            try {
                bindings.reserve(groups.size());
                for (const auto &group : groups) {
                    auto &rows = bindings.emplace_back();
                    rows.reserve(group.targets.size());
                    for (size_t index = 0; index < group.targets.size(); ++index) {
                        const auto &path = group.targets[index].path;
                        auto found = byPath.find(path);
                        if (found == byPath.end()) {
                            void *findArgs[] = {g.api.string_new(path.c_str())};
                            const Ref child = findArgs[0] ? g.call(findChild, stageTransform, findArgs) : nullptr;
                            if (!child) throw std::runtime_error("Stored stage take target was not present in the loaded rig");
                            Joint joint;
                            joint.position = g.value<std::array<float, 3>>(getPosition, child);
                            joint.scale = g.value<std::array<float, 3>>(getScale, child);
                            joint.rotation = g.value<std::array<float, 4>>(getRotation, child);
                            joint.handle = keep(child);
                            joints.push_back(joint);
                            found = byPath.emplace(path, joints.size() - 1).first;
                        }
                        rows.push_back({index, found->second});
                    }
                }
            } catch (...) {
                close();
                throw;
            }
        }

        StageStoredMotion(const StageStoredMotion &) = delete;
        StageStoredMotion &operator=(const StageStoredMotion &) = delete;
        ~StageStoredMotion() { release(); }

        // time: the stage clock clamped to [0, duration] in double, the same value the laser schedule uses.
        void sample(double time) {
            std::array<float, 4> pose{};
            for (size_t g = 0; g < groups.size(); ++g) {
                const auto &group = groups[g];
                const auto at = mv_stage_takes::clock(group, time);
                for (const auto &binding : bindings[g]) {
                    mv_stage_takes::evaluate(group, binding.target, at, pose.data());
                    const Ref joint = target(joints[binding.joint].handle);
                    if (!joint) throw std::runtime_error("A stored stage take joint was unloaded");
                    void *args[] = {pose.data()};
                    const auto kind = group.targets[binding.target].kind;
                    game.call(kind == mv_stage_takes::positionKind ? setPosition
                              : kind == mv_stage_takes::rotationKind ? setRotation : setScale, joint, args);
                }
            }
        }

        void close() noexcept {
            for (auto &joint : joints) {
                try {
                    const Ref value = target(joint.handle);
                    if (!value) continue;
                    void *position[] = {joint.position.data()}, *scale[] = {joint.scale.data()};
                    void *rotation[] = {joint.rotation.data()};
                    game.call(setPosition, value, position);
                    game.call(setScale, value, scale);
                    game.call(setRotation, value, rotation);
                } catch (...) {
                    // A partially unloaded scene may no longer accept transform changes.
                }
            }
            release();
        }

    private:
        uint32_t keep(Ref object) {
            const auto handle = object ? game.api.gchandle_new(object, false) : 0;
            if (!handle) throw std::runtime_error("Unity could not root a stored stage take joint");
            return handle;
        }

        Ref target(uint32_t handle) const { return handle ? game.api.gchandle_get_target(handle) : nullptr; }

        void release() noexcept {
            for (auto &joint : joints) {
                if (joint.handle) game.api.gchandle_free(joint.handle);
                joint.handle = 0;
            }
            joints.clear();
        }
    };
