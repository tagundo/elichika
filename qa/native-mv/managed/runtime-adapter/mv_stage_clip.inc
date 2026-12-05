    struct StageAnimationClip {
        struct RestPose {
            uint32_t handle;
            std::array<float, 3> position, scale;
            std::array<float, 4> rotation;
        };
        Game &game;
        uint32_t root = 0, timeline = 0, clip = 0;
        Method sampleAnimation = nullptr, destroy = nullptr;
        Method setPosition = nullptr, setScale = nullptr, setRotation = nullptr;
        std::vector<RestPose> rest;
        float duration = 0;
        double lastTime = -1;

        StageAnimationClip(Game &g, Ref stageRoot, Ref playable, const mv_stage_motion::Motion &motion)
            : game(g), duration(motion.duration) {
            const Class object = g.klass("UnityEngine", "Object"), gameObject = g.klass("UnityEngine", "GameObject");
            const Class transform = g.klass("UnityEngine", "Transform"), clipClass = g.klass("UnityEngine", "AnimationClip");
            const Class keyframe = g.klass("UnityEngine", "Keyframe"), curveClass = g.klass("UnityEngine", "AnimationCurve");
            const Class voidType = g.klass("System", "Void"), single = g.klass("System", "Single");
            const Class integer = g.klass("System", "Int32"), string = g.klass("System", "String");
            const auto clipCtor = g.method(clipClass, ".ctor", false, voidType);
            const auto curveCtor = g.method(curveClass, ".ctor", false, voidType);
            const auto keyCtor = g.method(keyframe, ".ctor", false, voidType, {single, single, single, single});
            const auto legacy = g.method(clipClass, "set_legacy", false, voidType, {g.klass("System", "Boolean")});
            const auto setCurve = g.method(clipClass, "SetCurve", false, voidType,
                                           {string, g.klass("System", "Type"), string, curveClass});
            const auto addKey = g.method(curveClass, "AddKey", false, integer, {keyframe});
            const auto findChild = g.method(transform, "Find", false, transform, {string});
            const auto childrenRoot = g.call(g.method(gameObject, "get_transform", false, transform), stageRoot);
            const auto transformType = g.api.type_get_object(g.api.class_get_type(transform));
            sampleAnimation = g.method(clipClass, "SampleAnimation", false, voidType, {gameObject, single});
            destroy = g.method(object, "Destroy", true, voidType, {object});
            const Class vector = g.klass("UnityEngine", "Vector3"), quaternion = g.klass("UnityEngine", "Quaternion");
            const auto getPosition = g.method(transform, "get_localPosition", false, vector);
            const auto getScale = g.method(transform, "get_localScale", false, vector);
            const auto getRotation = g.method(transform, "get_localRotation", false, quaternion);
            setPosition = g.method(transform, "set_localPosition", false, voidType, {vector});
            setScale = g.method(transform, "set_localScale", false, voidType, {vector});
            setRotation = g.method(transform, "set_localRotation", false, voidType, {quaternion});
            if (!childrenRoot || !transformType || motion.curves.empty()) {
                throw std::runtime_error("Stage animation has no compatible hierarchy or channels");
            }
            try {
                timeline = hold(playable);
                root = hold(stageRoot);
                const auto asset = g.api.object_new(clipClass);
                clip = hold(asset);
                g.call(clipCtor, asset);
                uint8_t enabled = 1;
                void *legacyArgs[] = {&enabled};
                g.call(legacy, asset, legacyArgs);
                std::set<std::string> seen;
                for (const auto &channel : motion.curves) {
                    const auto path = g.api.string_new(channel.path.c_str());
                    const auto property = g.api.string_new(mv_stage_motion::properties[channel.property]);
                    void *findArgs[] = {path};
                    const auto child = path ? g.call(findChild, childrenRoot, findArgs) : nullptr;
                    if (!property || !child) {
                        throw std::runtime_error("Stage animation target was not present in the loaded rig");
                    }
                    if (seen.insert(channel.path).second) {
                        auto position = g.value<std::array<float, 3>>(getPosition, child);
                        auto scale = g.value<std::array<float, 3>>(getScale, child);
                        auto rotation = g.value<std::array<float, 4>>(getRotation, child);
                        rest.push_back({0, position, scale, rotation});
                        rest.back().handle = hold(child);
                    }
                    const auto curve = g.api.object_new(curveClass);
                    const auto key = g.api.object_new(keyframe);
                    const auto keyData = key ? g.api.object_unbox(key) : nullptr;
                    if (!curve || !keyData) throw std::runtime_error("Unity could not allocate a stage curve");
                    g.call(curveCtor, curve);
                    for (auto value : channel.keys) {
                        if (value.hold) value.outgoing = std::numeric_limits<float>::infinity();
                        void *keyArgs[] = {&value.time, &value.value, &value.incoming, &value.outgoing};
                        g.call(keyCtor, keyData, keyArgs);
                        void *addArgs[] = {keyData};
                        if (g.value<int32_t>(addKey, curve, addArgs) < 0) {
                            throw std::runtime_error("Unity rejected an authored stage keyframe");
                        }
                    }
                    void *curveArgs[] = {path, transformType, property, curve};
                    g.call(setCurve, asset, curveArgs);
                }
                g.call(g.method(clipClass, "EnsureQuaternionContinuity", false, voidType), asset);
            } catch (...) {
                close();
                throw;
            }
        }

        StageAnimationClip(const StageAnimationClip &) = delete;
        StageAnimationClip &operator=(const StageAnimationClip &) = delete;

        ~StageAnimationClip() { release(); }

        bool sample() {
            const auto playable = object(timeline), stageRoot = object(root);
            if (!isAlive(playable) || !isAlive(stageRoot)) return false;
            const double time = game.value<double>(game.getTime, playable);
            if (!std::isfinite(time)) throw std::runtime_error("The original Unity stage clock is invalid");
            if (time == lastTime) return true;
            float position = static_cast<float>(std::clamp(time, 0.0, static_cast<double>(duration)));
            void *sampleArgs[] = {stageRoot, &position};
            game.call(sampleAnimation, object(clip), sampleArgs);
            lastTime = time;
            return true;
        }

        void close() noexcept {
            for (auto &pose : rest) {
                try {
                    const Ref joint = object(pose.handle);
                    if (!isAlive(joint)) continue;
                    void *position[] = {pose.position.data()}, *scale[] = {pose.scale.data()}, *rotation[] = {pose.rotation.data()};
                    game.call(setPosition, joint, position);
                    game.call(setScale, joint, scale);
                    game.call(setRotation, joint, rotation);
                } catch (...) {
                    // A partially unloaded scene may no longer accept transform changes.
                }
            }
            try {
                if (const Ref asset = object(clip)) {
                    void *args[] = {asset};
                    game.call(destroy, nullptr, args);
                }
            } catch (...) {
                // The original scene may already have released the Unity object.
            }
            release();
        }

        Ref object(uint32_t handle) const { return handle ? game.api.gchandle_get_target(handle) : nullptr; }

    private:
        bool isAlive(Ref object) {
            void *args[] = {object};
            return object && game.value<uint8_t>(game.alive, nullptr, args);
        }

        uint32_t hold(Ref value) {
            const auto handle = value ? game.api.gchandle_new(value, false) : 0;
            if (!handle) throw std::runtime_error("Unity could not root a stage animation object");
            return handle;
        }

        void release() noexcept {
            for (auto &pose : rest) {
                if (pose.handle) game.api.gchandle_free(pose.handle);
            }
            rest.clear();
            for (auto *handle : {&clip, &root, &timeline}) {
                if (*handle) game.api.gchandle_free(*handle);
                *handle = 0;
            }
        }
    };
