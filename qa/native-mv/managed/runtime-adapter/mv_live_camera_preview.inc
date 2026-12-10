    struct CameraPreview {
        using Span = mv_live_camera::Span;

        struct Clip {
            Span span;
            bool eligible;
        };
        struct Edit {
            size_t clip;
            float degrees;
        };
        struct Binding {
            Ref animator, work, camera;
        };
        struct OutputHandle {
            uintptr_t pointer;
            uint32_t version;
            uint32_t padding;
        };

#include "mv_free_camera.inc"

        Game &game;
        const Class playable, trackClass, clipClass, assetClass, cameraClass, workClass, real, single, boolean;
        const Method getTime, orthographic, physical, isEnabled, setStockFov;
        const Method getCameraManager, getMainCamera, getWork, getRenderCamera;
        const Field cameraComponent, clipFov;
        std::array<uint32_t, 7> retained{};
        enum { actorRef, ownerRef, trackRef, animatorRef, workRef, cameraRef, sceneManagerRef };
        std::vector<Clip> clips;
        std::array<Edit, MV_TIMELINE_EDIT_LIMIT> edits{};
        size_t count = 0;
        mv_live_camera::Lease lease;
        std::unique_ptr<FreeCamera> freeCamera;
        double sampledTime = -1;
        double observedTime = -1;
        size_t sampledClip = 0;
        float sampledFov = 0;
        unsigned sequence = 0;
        unsigned observedSequence = 0;
        int64_t revision = 0;
        bool observationPending = false;
        bool sampledInside = false;
        bool hasSample = false;
        const char *stockObservation = "stock";

        CameraPreview(Game &g, Ref actor, Ref sceneManager, const EditableOutput &output)
            : game(g),
              playable(g.klass("UnityEngine.Playables", "PlayableDirector")),
              trackClass(g.klass("UnityEngine.Timeline", "TrackAsset")),
              clipClass(g.klass("UnityEngine.Timeline", "TimelineClip")),
              assetClass(g.klass("UnityEngine.Timeline", "AnimationPlayableAsset")),
              cameraClass(g.klass("UnityEngine", "Camera")),
              workClass(g.klass("LLAS.Scene.Live.Components", "LiveCoreCameraWork")),
              real(g.klass("System", "Double")),
              single(g.klass("System", "Single")),
              boolean(g.klass("System", "Boolean")),
              getTime(g.method(playable, "get_time", false, real)),
              orthographic(g.method(cameraClass, "get_orthographic", false, boolean)),
              physical(g.method(cameraClass, "get_usePhysicalProperties", false, boolean)),
              isEnabled(g.method(g.klass("UnityEngine", "Behaviour"), "get_isActiveAndEnabled", false, boolean)),
              setStockFov(g.method(workClass, "CorrectFov", false, g.klass("System", "Void"))),
              getCameraManager(g.method(g.klass("LLAS.Scene.Live", "LiveDirectorBase"), "get_CameraManager", false,
                                        g.klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager"))),
              getMainCamera(g.method(g.klass("LLAS.Scene.Live.Components", "LiveCoreCameraManager"), "get_MainCamera",
                                     false, g.klass("LLAS.Scene.Live.Components", "LiveCoreCamera"))),
              getWork(g.method(g.klass("LLAS.Scene.Live.Components", "LiveCoreCamera"), "get_CameraWork", false, workClass)),
              getRenderCamera(g.method(g.klass("LLAS.Scene.Live.Components", "LiveCoreCamera"), "get_Camera", false,
                                       cameraClass)),
              cameraComponent(g.field(workClass, "cameraComponent", cameraClass)),
              clipFov(g.field(workClass, "clipFov", single)) {
            try {
                const auto binding = readBinding(actor, output);
                const std::array<Ref, 7> objects{actor, output.director, output.track, binding.animator,
                                                 binding.work, binding.camera, sceneManager};
                for (size_t index = 0; index < objects.size(); ++index) {
                    retained[index] = g.api.gchandle_new(objects[index], false);
                    if (!retained[index]) throw std::runtime_error("Original Camera1 object could not be retained");
                }
                readClips(output.track);
                // Probe the exact original slot and restore it before advertising availability.
                if (!attach(binding.camera) || !lease.clear()) {
                    throw std::runtime_error("Original GL camera setter ABI differs");
                }
            } catch (...) {
                release();
                throw;
            }
        }

        ~CameraPreview() { release(); }

        void release() {
            if (freeCamera && lease.owned()) {
                try { freeCamera->finishFrame(ref(cameraRef)); } catch (...) {}
            }
            lease.clear();
            for (const auto handle : retained) if (handle) game.api.gchandle_free(handle);
        }

        Ref ref(size_t index) {
            auto object = retained[index] ? game.api.gchandle_get_target(retained[index]) : nullptr;
            if (!object) throw std::runtime_error("Original Camera1 object is unavailable");
            return object;
        }

        bool perspective(Ref camera) {
            return game.value<uint8_t>(isEnabled, camera) && !game.value<uint8_t>(orthographic, camera) &&
                   !game.value<uint8_t>(physical, camera);
        }

        template<typename Call> Call internal(const char *name) {
            void *address = game.api.resolve_icall(name);
            if (!address) return nullptr;
            Dl_info info{};
            const char *path = dladdr(address, &info) ? info.dli_fname : nullptr;
            const char *slash = path ? std::strrchr(path, '/') : nullptr;
            if (!path || std::strcmp(slash ? slash + 1 : path, "libunity.so")) {
                throw std::runtime_error("Original Camera1 graph call resolved outside libunity");
            }
            return reinterpret_cast<Call>(address);
        }

        void requireOwnerOutput(const EditableOutput &output, Ref animator, Class animatorClass) {
            const Class graph = game.klass("UnityEngine.Playables", "PlayableGraph");
            const Class handle = game.klass("UnityEngine.Playables", "PlayableOutputHandle");
            const Class animationOutput = game.klass("UnityEngine.Animations", "AnimationPlayableOutput");
            const Class type = game.klass("System", "Type");
            uint32_t alignment = 0;
            if (game.api.class_value_size(graph, &alignment) != sizeof(OutputHandle) || alignment != alignof(OutputHandle) ||
                game.api.class_value_size(handle, &alignment) != sizeof(OutputHandle) || alignment != alignof(OutputHandle)) {
                throw std::runtime_error("Original Camera1 output ABI differs");
            }
            auto graphHandle = game.value<OutputHandle>(game.method(playable, "get_playableGraph", false, graph),
                                                       output.director);
            void *graphArgs[] = {&graphHandle};
            if (!game.value<uint8_t>(game.method(graph, "IsValid_Injected", true, boolean, {graph}), nullptr, graphArgs)) {
                throw std::runtime_error("Original Camera1 output graph is invalid");
            }
            const auto getCount = internal<int32_t (*)(OutputHandle *)>(
                "UnityEngine.Playables.PlayableGraph::GetOutputCount_Injected");
            const auto item = internal<bool (*)(OutputHandle *, int32_t, OutputHandle *)>(
                "UnityEngine.Playables.PlayableGraph::GetOutputInternal_Injected");
            const auto reference = internal<Ref (*)(OutputHandle *)>(
                "UnityEngine.Playables.PlayableOutputHandle::GetReferenceObject_Injected");
            // The stock runtime may omit these optional icalls. The exact
            // slot, director binding, Animator ancestry and active camera
            // identity remain mandatory before Camera1 is made available.
            if (!getCount || !item || !reference) return;
            const int32_t count = getCount(&graphHandle);
            const auto getType = game.method(handle, "GetPlayableOutputType_Injected", true, type, {handle});
            const auto getTarget = game.method(animationOutput, "InternalGetTarget", true, animatorClass, {handle});
            if (count <= 0 || count > 512) throw std::runtime_error("Original Camera1 output count is unsupported");
            int matching = 0;
            bool namedMatch = false;
            for (int32_t index = 0; index < count; ++index) {
                OutputHandle entry{};
                if (!item(&graphHandle, index, &entry) || !entry.pointer) continue;
                void *args[] = {&entry};
                const Ref outputType = game.call(getType, nullptr, args);
                if (!outputType || game.api.class_from_system_type(outputType) != animationOutput ||
                    game.call(getTarget, nullptr, args) != animator) continue;
                ++matching;
                namedMatch |= reference(&entry) == output.track;
            }
            if (matching != 1 || !namedMatch) throw std::runtime_error("Original Camera1 output is ambiguous");
        }

        Ref mainCamera(Ref actor) {
            const Ref manager = game.call(getCameraManager, actor);
            return manager ? game.call(getMainCamera, manager) : nullptr;
        }

        Binding readBinding(Ref actor, const EditableOutput &output, bool checkOutput = true) {
            const Class unityObject = game.klass("UnityEngine", "Object");
            const Class animatorClass = game.klass("UnityEngine", "Animator");
            const Class component = game.klass("UnityEngine", "Component");
            const Class transform = game.klass("UnityEngine", "Transform");
            const Ref main = mainCamera(actor);
            const Ref work = main ? game.call(getWork, main) : nullptr;
            const Ref camera = main ? game.call(getRenderCamera, main) : nullptr;
            Ref linkedCamera = nullptr;
            if (work) game.api.field_get_value(work, cameraComponent, &linkedCamera);
            if (!camera || linkedCamera != camera || !perspective(camera) || !game.value<uint8_t>(isEnabled, work)) {
                throw std::runtime_error("Original active perspective camera is unavailable");
            }
            const Method generic = game.method(playable, "GetGenericBinding", false, unityObject, {unityObject});
            void *args[] = {output.track};
            const Ref bound = game.call(generic, output.director, args);
            const Class gameObject = game.klass("UnityEngine", "GameObject");
            Ref animator = bound;
            if (bound && game.api.object_get_class(bound) == gameObject) {
                const Class type = game.klass("System", "Type");
                void *typeArgs[] = {game.api.type_get_object(game.api.class_get_type(animatorClass))};
                animator = game.call(game.method(gameObject, "GetComponent", false, component, {type}), bound, typeArgs);
            }
            if (!animator || game.api.object_get_class(animator) != animatorClass) {
                throw std::runtime_error("Original Camera1 has no verified Animator binding");
            }
            const Method getTransform = game.method(component, "get_transform", false, transform);
            const Method getParent = game.method(transform, "get_parent", false, transform);
            const Ref animatorTransform = game.call(getTransform, animator);
            Ref cursor = game.call(getTransform, work);
            for (int depth = 0; cursor && cursor != animatorTransform && depth < 5; ++depth) {
                cursor = game.call(getParent, cursor);
            }
            if (!animatorTransform || cursor != animatorTransform) {
                throw std::runtime_error("Original Camera1 Animator does not own the rendering camera");
            }
            if (checkOutput) requireOwnerOutput(output, animator, animatorClass);
            return {animator, work, camera};
        }

        void readClips(Ref track) {
            const Ref rows = game.call(game.method(trackClass, "get_clips", false, clipClass, {}, true), track);
            const auto length = rows ? game.api.array_length(rows) : 0;
            if (!length || length > 256) throw std::runtime_error("Original Camera1 clip count is unsupported");
            const auto start = game.method(clipClass, "get_start", false, real);
            const auto duration = game.method(clipClass, "get_duration", false, real);
            const Class unityObject = game.klass("UnityEngine", "Object");
            const auto asset = game.method(clipClass, "get_asset", false, unityObject);
            const auto animation = game.klass("UnityEngine", "AnimationClip");
            const auto getClip = game.method(assetClass, "get_clip", false, animation);
            clips.reserve(length);
            for (int32_t index = 0; index < static_cast<int32_t>(length); ++index) {
                const Ref clip = game.arrayItem(rows, index);
                const Ref playableAsset = clip ? game.call(asset, clip) : nullptr;
                if (!playableAsset) throw std::runtime_error("Original Camera1 clip asset is unavailable");
                const Span span{game.value<double>(start, clip), game.value<double>(duration, clip)};
                if (!std::isfinite(span.start) || !std::isfinite(span.duration) || span.start < 0 || span.duration <= 0) {
                    throw std::runtime_error("Original Camera1 clip span is invalid");
                }
                clips.push_back({span, game.api.object_get_class(playableAsset) == assetClass &&
                                       game.call(getClip, playableAsset)});
            }
            if (std::none_of(clips.begin(), clips.end(), [](const Clip &clip) { return clip.eligible; })) {
                throw std::runtime_error("Original Camera1 has no supported clips");
            }
        }

        bool attach(Ref camera) {
            return lease.attach(camera, this, &CameraPreview::select,
                &CameraPreview::correct,
                game.api.resolve_icall("UnityEngine.Camera::set_fieldOfView(System.Single)"));
        }

        bool activeCamera() {
            const Ref main = mainCamera(ref(actorRef));
            const Ref camera = ref(cameraRef), work = ref(workRef);
            Ref linked = nullptr;
            game.api.field_get_value(work, cameraComponent, &linked);
            return main && linked == camera && camera == game.call(getRenderCamera, main) &&
                work == game.call(getWork, main) && perspective(camera);
        }

        bool currentScene() {
            const Ref scene = ref(sceneManagerRef);
            return game.value<int32_t>(game.sceneId, scene) == mvScene &&
                !game.value<uint8_t>(game.sceneTransitioning, scene);
        }

        static void correct(void *context, float &degrees) noexcept {
            auto &self = *static_cast<CameraPreview *>(context);
            if (!self.freeCamera || !self.freeCamera->requested) return;
            try {
                if (self.currentScene() && self.activeCamera()) {
                    self.freeCamera->apply(self.ref(cameraRef), degrees);
                }
            } catch (...) {
                self.freeCamera->failed = true;
            }
        }

        bool setFreeCamera(Ref actor, const std::optional<MvFreeCameraPose> &pose, int64_t revision) {
            if (!freeCamera || actor != ref(actorRef)) return false;
            if (pose && (!currentScene() || !activeCamera() ||
                         (!lease.attached() && !attach(ref(cameraRef))))) return false;
            if (!pose && !count && !lease.clear()) return false;
            if (!freeCamera->requested) freeCamera->framesWithoutPose = 0;
            freeCamera->requested = pose;
            freeCamera->revision = revision;
            freeCamera->failed = false;
            return true;
        }

        static bool select(void *context, float &degrees) noexcept {
            auto &self = *static_cast<CameraPreview *>(context);
            try {
                if (!self.currentScene()) return false;
                // LateUpdate reads the original nested director at the current
                // frame; the Java render-loop tick precedes clip evaluation.
                const double time = self.game.value<double>(self.getTime, self.ref(ownerRef));
                if (!std::isfinite(time)) return false;
                const bool previouslyInside = self.sampledInside;
                self.sampledTime = time;
                self.sampledInside = false;
                for (size_t index = 0; index < self.count; ++index) {
                    const auto &edit = self.edits[index];
                    if (!self.clips[edit.clip].span.covers(time)) continue;
                    if (!self.activeCamera()) return false;
                    self.sampledInside = true;
                    self.sampledClip = edit.clip;
                    self.sampledFov = edit.degrees;
                    degrees = edit.degrees;
                    break;
                }
                if (!self.hasSample || previouslyInside != self.sampledInside ||
                    std::abs(time - self.observedTime) > 0.06) ++self.sequence;
                self.hasSample = true;
                return self.sampledInside;
            } catch (...) {
                // Forward the original setter if the scene changed during its frame.
            }
            return false;
        }

        bool clear(bool restore) {
            if ((!freeCamera || !freeCamera->requested) && !lease.clear()) return false;
            count = 0;
            if (restore) {
                const auto binding = readBinding(ref(actorRef), {ref(ownerRef), ref(trackRef)}, false);
                if (binding.work != ref(workRef) || binding.camera != ref(cameraRef) || binding.animator != ref(animatorRef)) {
                    return false;
                }
                if (!freeCamera || !freeCamera->requested) game.call(setStockFov, binding.work);
                observationPending = true;
                stockObservation = "restored";
            }
            return true;
        }

        bool replace(const PlaybackCommand &command, Ref actor) {
            if (actor != ref(actorRef)) return false;
            if (!command.editCount) {
                const bool changed = count != 0;
                if (!clear(changed)) return false;
                observationPending = true;
                if (!changed) {
                    stockObservation = "stock";
                    revision = command.id;
                }
                return true;
            }
            std::array<Edit, MV_TIMELINE_EDIT_LIMIT> next{};
            for (size_t index = 0; index < command.editCount; ++index) {
                const auto &edit = command.edits[index];
                const Span requested{edit.sourceStartSeconds, edit.sourceDurationSeconds};
                size_t match = clips.size();
                for (size_t i = 0; i < clips.size(); ++i) {
                    if (!clips[i].span.matches(requested)) continue;
                    if (match != clips.size()) return false;
                    match = i;
                }
                if (match == clips.size() || !clips[match].eligible) return false;
                for (size_t i = 0; i < clips.size(); ++i) {
                    if (i != match && clips[match].span.overlaps(clips[i].span)) return false;
                }
                for (size_t i = 0; i < index; ++i) if (next[i].clip == match) return false;
                next[index] = {match, static_cast<float>(edit.value)};
            }
            const auto binding = readBinding(actor, {ref(ownerRef), ref(trackRef)});
            if (binding.work != ref(workRef) || binding.camera != ref(cameraRef) || binding.animator != ref(animatorRef) ||
                (!lease.attached() && !attach(binding.camera))) return false;
            edits = next;
            count = command.editCount;
            revision = command.id;
            observedSequence = sequence;
            observationPending = false;
            hasSample = false;
            return true;
        }

        std::optional<std::string> readFrame() {
            if (freeCamera && freeCamera->requested) return {};
            const bool stockSample = observationPending;
            if (!stockSample && (!count || observedSequence == sequence || !lease.corrected() || !hasSample)) return {};
            const bool inside = !stockSample && sampledInside;
            const auto frame = game.value<int32_t>(game.method(game.klass("UnityEngine", "Time"),
                "get_frameCount", true, game.klass("System", "Int32")));
            const Class matrix = game.klass("UnityEngine", "Matrix4x4");
            const Ref camera = ref(cameraRef);
            const Ref projection = game.call(game.method(cameraClass, "get_projectionMatrix", false, matrix), camera);
            if (!projection) return {};
            float stock = 0, y = 0;
            game.api.field_get_value(ref(workRef), clipFov, &stock);
            game.api.field_get_value(projection, game.field(matrix, "m11", single), &y);
            const auto degrees = game.value<float>(game.method(cameraClass, "get_fieldOfView", false, single), camera);
            if (!std::isfinite(stock) || !std::isfinite(degrees) || !std::isfinite(y) || y <= 0) return {};
            const auto span = clips[sampledClip].span;
            const auto label = stockSample ? stockObservation : inside ? "preview" : "outside";
            const double time = stockSample ? game.value<double>(getTime, ref(ownerRef)) : sampledTime;
            observationPending = false;
            observedSequence = sequence;
            observedTime = time;
            return "Original Camera1 " + std::string(label) +
                " request=" + std::to_string(revision) + " frame=" + std::to_string(frame) +
                " time=" + std::to_string(time) + " span=" + std::to_string(span.start) + "/" +
                std::to_string(span.duration) + " stock=" + std::to_string(stock) + " requested=" +
                std::to_string(sampledFov) + " fov=" + std::to_string(degrees) + " projectionY=" + std::to_string(y);
        }
    };
