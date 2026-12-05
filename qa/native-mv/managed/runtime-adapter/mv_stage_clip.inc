    struct StageCurve {
        struct Key { float time, value, incoming, outgoing; bool hold = false; };
        std::string path;
        std::string property;
        std::vector<Key> keys;
    };

    struct StageAnimationClip {
        Game &game;
        uint32_t root = 0, timeline = 0, clip = 0;
        Method sampleAnimation = nullptr, destroy = nullptr, frameCount = nullptr;
        float duration = 0;
        double lastTime = -1;
        int32_t lastFrame = -1;

        StageAnimationClip(Game &g, Ref stageRoot, Ref playable, const std::vector<StageCurve> &curves) : game(g) {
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
            frameCount = g.method(g.klass("UnityEngine", "Time"), "get_frameCount", true, integer);
            if (!childrenRoot || !transformType || curves.empty() || curves.size() > 5120) {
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
                size_t totalKeys = 0;
                std::set<std::pair<std::string, std::string>> seen;
                for (const StageCurve &channel : curves) {
                    totalKeys += channel.keys.size();
                    if (channel.path.empty() || channel.path.size() > 512 || !propertySupported(channel.property) ||
                        channel.keys.empty() || totalKeys > 100000 || !seen.emplace(channel.path, channel.property).second) {
                        throw std::runtime_error("Stage animation contains an unsupported curve");
                    }
                    const auto path = g.api.string_new(channel.path.c_str());
                    const auto property = g.api.string_new(channel.property.c_str());
                    void *findArgs[] = {path};
                    if (!path || !property || !g.call(findChild, childrenRoot, findArgs)) {
                        throw std::runtime_error("Stage animation target was not present in the loaded rig");
                    }
                    const auto curve = g.api.object_new(curveClass);
                    const auto key = g.api.object_new(keyframe);
                    const auto keyData = key ? g.api.object_unbox(key) : nullptr;
                    if (!curve || !keyData) throw std::runtime_error("Unity could not allocate a stage curve");
                    g.call(curveCtor, curve);
                    float previous = -1;
                    for (auto value : channel.keys) {
                        if (!std::isfinite(value.time) || !std::isfinite(value.value) ||
                            !std::isfinite(value.incoming) || !std::isfinite(value.outgoing) || value.time < 0 ||
                            value.time <= previous || value.time > 900 || std::abs(value.value) > 10000) {
                            throw std::runtime_error("Stage animation has invalid keyframes");
                        }
                        if (value.hold) value.outgoing = std::numeric_limits<float>::infinity();
                        void *keyArgs[] = {&value.time, &value.value, &value.incoming, &value.outgoing};
                        g.call(keyCtor, keyData, keyArgs);
                        void *addArgs[] = {keyData};
                        if (g.value<int32_t>(addKey, curve, addArgs) < 0) {
                            throw std::runtime_error("Unity rejected an authored stage keyframe");
                        }
                        previous = value.time;
                    }
                    duration = std::max(duration, previous);
                    void *curveArgs[] = {path, transformType, property, curve};
                    g.call(setCurve, asset, curveArgs);
                }
                if (duration <= 0) throw std::runtime_error("Stage animation has no positive duration");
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
            const auto frame = game.value<int32_t>(frameCount);
            const auto playable = object(timeline), stageRoot = object(root);
            if (!isAlive(playable) || !isAlive(stageRoot)) return false;
            const double time = game.value<double>(game.getTime, playable);
            if (!std::isfinite(time) || time < 0 || (frame == lastFrame && time == lastTime)) return true;
            float position = static_cast<float>(std::min(time, static_cast<double>(duration)));
            void *sampleArgs[] = {stageRoot, &position};
            game.call(sampleAnimation, object(clip), sampleArgs);
            lastTime = time;
            lastFrame = frame;
            return true;
        }

        void close() noexcept {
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

        static bool propertySupported(std::string_view name) {
            constexpr std::string_view properties[]{"localPosition.x", "localPosition.y", "localPosition.z",
                "localRotation.x", "localRotation.y", "localRotation.z", "localRotation.w",
                "localScale.x", "localScale.y", "localScale.z"};
            return std::find(std::begin(properties), std::end(properties), name) != std::end(properties);
        }

        uint32_t hold(Ref value) {
            const auto handle = value ? game.api.gchandle_new(value, false) : 0;
            if (!handle) throw std::runtime_error("Unity could not root a stage animation object");
            return handle;
        }

        void release() noexcept {
            for (auto *handle : {&clip, &root, &timeline}) {
                if (*handle) game.api.gchandle_free(*handle);
                *handle = 0;
            }
        }
    };
