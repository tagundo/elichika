    struct StageAnimationClip {
        struct RestPose {
            uint32_t handle;
            std::array<float, 3> position, scale;
            std::array<float, 4> rotation;
        };
        Game &game;
        uint32_t root = 0, timeline = 0, clip = 0;
        uint32_t cameraDirector = 0, depthCamera = 0;
        bool addedDepth = false;
        Method sampleAnimation = nullptr, destroy = nullptr;
        Method setPosition = nullptr, setScale = nullptr, setRotation = nullptr;
        Method getCameraManager = nullptr, getMainCamera = nullptr, getRenderCamera = nullptr;
        Method getDepthMode = nullptr, setDepthMode = nullptr;
        std::vector<RestPose> rest;
        std::unique_ptr<StageMaterialMotion> materials;
        std::unique_ptr<StageBeamMotion> beams;
        std::unique_ptr<StageStoredMotion> stored;
        float duration = 0;
        double lastTime = -1;

        StageAnimationClip(Game &g, Ref director, Ref stageRoot, Ref playable, const mv_stage_motion::Motion &motion)
            : game(g), duration(motion.duration) {
            const Class object = g.klass("UnityEngine", "Object"), gameObject = g.klass("UnityEngine", "GameObject");
            const Class transform = g.klass("UnityEngine", "Transform"), clipClass = g.klass("UnityEngine", "AnimationClip");
            StageCurveBuilder builder(g);
            const Class voidType = g.klass("System", "Void"), single = g.klass("System", "Single");
            const Class string = g.klass("System", "String");
            const auto clipCtor = g.method(clipClass, ".ctor", false, voidType);
            const auto legacy = g.method(clipClass, "set_legacy", false, voidType, {g.klass("System", "Boolean")});
            const auto setCurve = g.method(clipClass, "SetCurve", false, voidType,
                                           {string, g.klass("System", "Type"), string, builder.curveClass});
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
            if (!childrenRoot || !transformType ||
                (motion.curves.empty() && motion.materialCurves.empty() && motion.beams.empty() && motion.storedTakes.empty())) {
                throw std::runtime_error("Stage animation has no compatible hierarchy or channels");
            }
            try {
                timeline = hold(playable);
                root = hold(stageRoot);
                if (motion.requiresCameraDepth) bindCameraDepth(director);
                if (!motion.materialCurves.empty()) {
                    materials = std::make_unique<StageMaterialMotion>(g, stageRoot, motion.materialCurves, builder);
                }
                if (!motion.beams.empty()) beams = std::make_unique<StageBeamMotion>(g, stageRoot, motion.beams);
                if (!motion.storedTakes.empty()) stored = std::make_unique<StageStoredMotion>(g, stageRoot, motion.storedTakes);
                if (motion.curves.empty()) return;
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
                    const auto curve = builder.build(channel.keys);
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
            if (cameraDirector) {
                if (!isAlive(object(cameraDirector))) return false;
                updateCameraDepth();
            }
            const double time = game.value<double>(game.getTime, playable);
            if (!std::isfinite(time)) throw std::runtime_error("The original Unity stage clock is invalid");
            if (time == lastTime) return true;
            float position = static_cast<float>(std::clamp(time, 0.0, static_cast<double>(duration)));
            if (clip) {
                void *sampleArgs[] = {stageRoot, &position};
                game.call(sampleAnimation, object(clip), sampleArgs);
            }
            if (materials) materials->sample(position);
            if (beams) beams->sample(std::clamp(time, 0.0, static_cast<double>(duration)));
            // After SampleAnimation: the stored take properties are disjoint from the clip's curves (MVSTG06 D8).
            if (stored) stored->sample(std::clamp(time, 0.0, static_cast<double>(duration)));
            lastTime = time;
            return true;
        }

        void close() noexcept {
            restoreCameraDepth();
            if (stored) stored->close();
            stored.reset();
            if (beams) beams->close();
            beams.reset();
            if (materials) materials->restore();
            materials.reset();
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

#ifdef ELICHIKA_NATIVE_MV_BEFORE_MOD_PROOF
        bool cameraHasDepth() {
            const Ref camera = object(depthCamera);
            return isAlive(camera) && (game.value<int32_t>(getDepthMode, camera) & depthFlag);
        }
#endif

    private:
        static constexpr int32_t depthFlag = 1; // UnityEngine.DepthTextureMode.Depth

        void bindCameraDepth(Ref director) {
            const Class base = game.klass("LLAS.Scene.Live", "LiveDirectorBase");
            const Class manager = game.klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager");
            const Class coreCamera = game.klass("LLAS.Scene.Live.Components", "LiveCoreCamera");
            const Class camera = game.klass("UnityEngine", "Camera");
            const Class mode = game.klass("UnityEngine", "DepthTextureMode");
            getCameraManager = game.method(base, "get_CameraManager", false, manager);
            getMainCamera = game.method(manager, "get_MainCamera", false, coreCamera);
            getRenderCamera = game.method(coreCamera, "get_Camera", false, camera);
            getDepthMode = game.method(camera, "get_depthTextureMode", false, mode);
            setDepthMode = game.method(camera, "set_depthTextureMode", false, game.klass("System", "Void"), {mode});
            cameraDirector = hold(director);
            updateCameraDepth();
            if (!depthCamera) throw std::runtime_error("Original stage motion requires a live MV depth camera");
        }

        void updateCameraDepth() {
            const Ref manager = game.call(getCameraManager, object(cameraDirector));
            const Ref main = manager ? game.call(getMainCamera, manager) : nullptr;
            const Ref camera = main ? game.call(getRenderCamera, main) : nullptr;
            if (!isAlive(camera)) {
                restoreCameraDepth();
                return;
            }
            if (camera != object(depthCamera)) restoreCameraDepth();
            const auto mode = game.value<int32_t>(getDepthMode, camera);
            if (!depthCamera) {
                depthCamera = hold(camera);
                addedDepth = !(mode & depthFlag);
            }
            if (!(mode & depthFlag)) {
                int32_t withDepth = mode | depthFlag;
                void *args[] = {&withDepth};
                game.call(setDepthMode, camera, args);
                if (!(game.value<int32_t>(getDepthMode, camera) & depthFlag)) {
                    throw std::runtime_error("Original MV camera did not enable the stage depth texture");
                }
            }
        }

        void restoreCameraDepth() noexcept {
            if (!depthCamera) return;
            try {
                const Ref camera = object(depthCamera);
                if (addedDepth && isAlive(camera)) {
                    const auto mode = game.value<int32_t>(getDepthMode, camera);
                    if (mode & depthFlag) {
                        int32_t withoutDepth = mode & ~depthFlag;
                        void *args[] = {&withoutDepth};
                        game.call(setDepthMode, camera, args);
                    }
                }
            } catch (...) {
                // The camera may already be unloading with the native scene.
            }
            game.api.gchandle_free(depthCamera);
            depthCamera = 0;
            addedDepth = false;
        }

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
            for (auto *handle : {&clip, &root, &timeline, &cameraDirector, &depthCamera}) {
                if (*handle) game.api.gchandle_free(*handle);
                *handle = 0;
            }
        }
    };
