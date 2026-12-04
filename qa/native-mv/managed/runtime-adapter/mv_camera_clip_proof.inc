    struct CameraClipProof {
        struct Lens { int32_t frame; float clipFov, cameraFov, projectionY; };
        struct CameraObjects { Ref work; Ref rendered; };
        struct GraphHandle {
            uintptr_t pointer;
            uint32_t version;
            uint32_t padding;
        };
        struct GraphClipCounts {
            size_t oldCount = 0, newCount = 0;
            float oldWeight = 0, newWeight = 0;
            size_t nodes = 0, edges = 0, rejected = 0;
            int32_t largestMixer = 0, firstRejectedCount = -1;
            std::string firstRejectedType;
            bool truncated = false;
        };
        struct CameraBinding {
            Ref animator, directorValue;
            int32_t outputCount, outputIndex, ancestorDepth;
            unsigned missingOutputCalls, foreignOutputCalls;
        };
        Game &game;
        const Class playable, animation, animationAsset, bundleClass, bundleRequest, assetRequest, asyncClass, single;
        const Method isDone, getBundle, loadAssets, getAssets, getClip, setClip, getName, getLength, getFps, isLegacy;
        uint32_t inFlight = 0, bundle = 0, owner = 0, track = 0, target = 0, original = 0, edited = 0;
        uint32_t reboundAnimator = 0, reboundDirectorValue = 0;
        bool replaced = false, done = false;
        bool graphObserved = false, rebound = false, reboundObserved = false;
        bool reboundByBindingCycle = false;
        int phase = 0;
        int32_t changedAt = -1;
        Lens baseline{}, preview{};
        Clock::time_point started{};
        std::chrono::seconds timeout{5};
#ifdef ELICHIKA_NATIVE_MV_CAMERA_FOV_SLOT_PROOF
        static constexpr float fixtureEditedFov = 30.0724869F;
        mv_fov_slot::Lease fovSlot;
        uint32_t slotCamera = 0;
        Clock::time_point fovPreviewSince{};
        bool fovPreviewObserved = false;
#endif

        explicit CameraClipProof(Game &g)
            : game(g),
              playable(g.klass("UnityEngine.Playables", "PlayableDirector")),
              animation(g.klass("UnityEngine", "AnimationClip")),
              animationAsset(g.klass("UnityEngine.Timeline","AnimationPlayableAsset")),
              bundleClass(g.klass("UnityEngine","AssetBundle")),
              bundleRequest(g.klass("UnityEngine","AssetBundleCreateRequest")),
              assetRequest(g.klass("UnityEngine","AssetBundleRequest")),
              asyncClass(g.klass("UnityEngine","AsyncOperation")),
              single(g.klass("System","Single")),
              isDone(g.method(asyncClass,"get_isDone",false,g.klass("System","Boolean"))),
              getBundle(g.method(bundleRequest,"get_assetBundle",false,bundleClass)),
              loadAssets(g.method(bundleClass,"LoadAllAssetsAsync",false,assetRequest,{g.klass("System","Type")})),
              getAssets(g.method(assetRequest,"get_allAssets",false,g.klass("UnityEngine","Object"),{},true)),
              getClip(g.method(animationAsset,"get_clip",false,animation)),
              setClip(g.method(animationAsset,"set_clip",false,g.klass("System","Void"),{animation})),
              getName(g.method(g.klass("UnityEngine","Object"),"get_name",false,g.klass("System","String"))),
              getLength(g.method(animation,"get_length",false,single)),
              getFps(g.method(animation,"get_frameRate",false,single)),
              isLegacy(g.method(animation,"get_legacy",false,g.klass("System","Boolean"))) {}

        ~CameraClipProof() {
#ifdef ELICHIKA_NATIVE_MV_CAMERA_FOV_SLOT_PROOF
            fovSlot.clear();
            free(slotCamera);
#endif
            free(inFlight);
            free(bundle);
            free(owner);
            free(track);
            free(target);
            free(edited);
            free(original);
            free(reboundAnimator);
            free(reboundDirectorValue);
        }

        void free(uint32_t &handle) {
            if (handle) game.api.gchandle_free(handle);
            handle = 0;
        }

        uint32_t hold(Ref object) {
            const auto handle = object ? game.api.gchandle_new(object,false) : 0;
            if (!handle) throw std::runtime_error("Camera proof could not retain an original object");
            return handle;
        }

        Ref object(uint32_t handle) {
            const Ref result = handle ? game.api.gchandle_get_target(handle) : nullptr;
            if (!result) throw std::runtime_error("Camera proof lost an original object");
            return result;
        }

        CameraObjects cameraObjects(Ref director) {
            const auto actor = game.klass("LLAS.Scene.Live","LiveDirectorBase");
            const auto cameraManager = game.klass("LLAS.Scene.Live.Components","LiveCoreCameraManager");
            const auto core = game.klass("LLAS.Scene.Live.Components","LiveCoreCamera");
            const auto cameraWork = game.klass("LLAS.Scene.Live.Components","LiveCoreCameraWork");
            const auto cameraClass = game.klass("UnityEngine","Camera");
            const Ref manager = game.call(game.method(actor,"get_CameraManager",false,cameraManager),director);
            const Ref camera = manager ? game.call(game.method(cameraManager,"get_MainCamera",false,core),manager) : nullptr;
            const Ref work = camera ? game.call(game.method(core,"get_CameraWork",false,cameraWork),camera) : nullptr;
            const Ref render = camera ? game.call(game.method(core,"get_Camera",false,cameraClass),camera) : nullptr;
            if (!work || !render) throw std::runtime_error("Camera proof could not find the active original camera");
            return {work, render};
        }

        Lens readLens(Ref director) {
            const auto [work, render] = cameraObjects(director);
            const Class cameraWork = game.klass("LLAS.Scene.Live.Components","LiveCoreCameraWork");
            const Class cameraClass = game.klass("UnityEngine","Camera");
            const Class matrix = game.klass("UnityEngine","Matrix4x4");
            const Ref projection = game.call(game.method(cameraClass,"get_projectionMatrix",false,matrix),render);
            if (!projection) throw std::runtime_error("Original camera did not publish a projection");
            Lens result{};
            game.api.field_get_value(work,game.field(cameraWork,"clipFov",single),&result.clipFov);
            game.api.field_get_value(projection,game.field(matrix,"m11",single),&result.projectionY);
            result.cameraFov = game.value<float>(game.method(cameraClass,"get_fieldOfView",false,single),render);
            result.frame = game.value<int32_t>(game.method(game.klass("UnityEngine","Time"),"get_frameCount",true,game.klass("System","Int32")));
            return result;
        }

        template<typename Callable> Callable unityCall(const char *name, bool *foreign = nullptr) {
            void *address = game.api.resolve_icall(name);
            Dl_info location{};
            const char *file = address && dladdr(address, &location) ? location.dli_fname : nullptr;
            const char *lastSlash = file ? std::strrchr(file, '/') : nullptr;
            const bool original = file && std::strcmp(lastSlash ? lastSlash + 1 : file, "libunity.so") == 0;
            if (foreign) *foreign = address && !original;
            return original ? reinterpret_cast<Callable>(address) : nullptr;
        }

        CameraBinding readBinding(Ref actor) {
            const Class unityObject = game.klass("UnityEngine", "Object");
            const Class animatorClass = game.klass("UnityEngine", "Animator");
            const Class gameObject = game.klass("UnityEngine", "GameObject");
            const Class component = game.klass("UnityEngine", "Component");
            const Class transform = game.klass("UnityEngine", "Transform");
            const Ref ownerObject = object(owner), trackObject = object(track);
            void *bindingArgs[] = {trackObject};
            const Ref binding = game.call(game.method(playable, "GetGenericBinding", false, unityObject, {unityObject}),
                                          ownerObject, bindingArgs);
            if (!binding) throw std::runtime_error("Original Camera1 has no director binding");
            Ref animator = binding;
            if (game.api.object_get_class(binding) == gameObject) {
                const Class type = game.klass("System", "Type");
                void *typeArgs[] = {game.api.type_get_object(game.api.class_get_type(animatorClass))};
                animator = game.call(game.method(gameObject, "GetComponent", false, component, {type}), binding, typeArgs);
            }
            if (!animator || game.api.object_get_class(animator) != animatorClass) {
                throw std::runtime_error("Original Camera1 is not bound to an Animator");
            }
            int32_t depth = -1;
            if (actor) {
                const Method getTransform = game.method(component, "get_transform", false, transform);
                const Method getParent = game.method(transform, "get_parent", false, transform);
                const Ref animatorTransform = game.call(getTransform, animator);
                Ref workTransform = game.call(getTransform, cameraObjects(actor).work);
                for (depth = 0; workTransform && workTransform != animatorTransform && depth < 5; ++depth) {
                    workTransform = game.call(getParent, workTransform);
                }
                if (!animatorTransform || workTransform != animatorTransform) {
                    throw std::runtime_error("Original Camera1 Animator does not own active camera work");
                }
            } else if (animator != object(reboundAnimator) || binding != object(reboundDirectorValue)) {
                throw std::runtime_error("Original Camera1 Animator changed before rollback");
            }

            // GL b25 has these original Unity internal calls but the managed
            // output enumeration and RebindPlayableGraphOutputs wrappers were stripped.
            const Class graph = game.klass("UnityEngine.Playables", "PlayableGraph");
            const Class handle = game.klass("UnityEngine.Playables", "PlayableOutputHandle");
            const Class animationOutput = game.klass("UnityEngine.Animations", "AnimationPlayableOutput");
            const Class boolean = game.klass("System", "Boolean");
            const Class type = game.klass("System", "Type");
            uint32_t alignment = 0;
            if (game.api.class_value_size(graph, &alignment) != sizeof(GraphHandle) || alignment != alignof(GraphHandle) ||
                game.api.class_value_size(handle, &alignment) != sizeof(GraphHandle) || alignment != alignof(GraphHandle)) {
                throw std::runtime_error("Original camera output handle ABI differs");
            }
            GraphHandle graphHandle = game.value<GraphHandle>(game.method(playable, "get_playableGraph", false, graph), ownerObject);
            void *graphArgs[] = {&graphHandle};
            if (!game.value<uint8_t>(game.method(graph, "IsValid_Injected", true, boolean, {graph}), nullptr, graphArgs)) {
                throw std::runtime_error("Original Camera1 output graph is not valid");
            }
            bool foreignCount = false, foreignGetAt = false, foreignReference = false;
            const auto getCount = unityCall<int32_t (*)(GraphHandle *)>(
                "UnityEngine.Playables.PlayableGraph::GetOutputCount_Injected", &foreignCount);
            const auto getAt = unityCall<bool (*)(GraphHandle *, int32_t, GraphHandle *)>(
                "UnityEngine.Playables.PlayableGraph::GetOutputInternal_Injected", &foreignGetAt);
            const auto getReference = unityCall<Ref (*)(GraphHandle *)>(
                "UnityEngine.Playables.PlayableOutputHandle::GetReferenceObject_Injected", &foreignReference);
            const unsigned missing = (!getCount ? 1U : 0U) | (!getAt ? 2U : 0U) | (!getReference ? 4U : 0U);
            const unsigned foreign = (foreignCount ? 1U : 0U) | (foreignGetAt ? 2U : 0U) | (foreignReference ? 4U : 0U);
            if (missing) return {animator, binding, 0, -1, depth, missing, foreign};
            const Method getType = game.method(handle, "GetPlayableOutputType_Injected", true, type, {handle});
            const Method getTarget = game.method(animationOutput, "InternalGetTarget", true, animatorClass, {handle});
            const int32_t count = getCount(&graphHandle);
            if (count <= 0 || count > 512) throw std::runtime_error("Original Camera1 output count is unsupported");
            int32_t indexOfCamera = -1, animatorOutputs = 0;
            for (int32_t index = 0; index < count; ++index) {
                GraphHandle output{};
                if (!getAt(&graphHandle, index, &output) || !output.pointer) continue;
                void *outputArgs[] = {&output};
                const Ref reflected = game.call(getType, nullptr, outputArgs);
                if (!reflected || game.api.class_from_system_type(reflected) != animationOutput) continue;
                if (game.call(getTarget, nullptr, outputArgs) != animator) continue;
                ++animatorOutputs;
                if (getReference(&output) == trackObject) indexOfCamera = index;
            }
            if (indexOfCamera < 0 || animatorOutputs != 1) {
                throw std::runtime_error("Original Camera1 output does not uniquely target its bound Animator (" +
                                         std::to_string(count) + " outputs, " + std::to_string(animatorOutputs) + " matching)");
            }
            return {animator, binding, count, indexOfCamera, depth, 0, 0};
        }

        void cycleBinding(Ref ownerObject, Ref key, Ref originalValue) {
            const Class unityObject = game.klass("UnityEngine", "Object");
            const Class noResult = game.klass("System", "Void");
            const Method set = game.method(playable, "SetGenericBinding", false, noResult, {unityObject, unityObject});
            const Method get = game.method(playable, "GetGenericBinding", false, unityObject, {unityObject});
            const Method evaluate = game.method(playable, "Evaluate", false, noResult);
            void *clearArgs[] = {key, nullptr};
            void *restoreArgs[] = {key, originalValue};
            void *readArgs[] = {key};
            try {
                game.call(set, ownerObject, clearArgs);
                if (game.call(get, ownerObject, readArgs)) {
                    throw std::runtime_error("Original Camera1 did not clear its binding");
                }
                game.call(evaluate, ownerObject);
                game.call(set, ownerObject, restoreArgs);
            } catch (...) {
                // Restore the captured binding even if the null readback or
                // reassignment failed. No other director slots are touched.
                game.call(set, ownerObject, restoreArgs);
                throw;
            }
            if (game.call(get, ownerObject, readArgs) != originalValue) {
                throw std::runtime_error("Original Camera1 did not restore its binding");
            }
        }

        CameraBinding rebindOutput(Ref actor) {
            const CameraBinding binding = readBinding(actor);
            const Ref ownerObject = object(owner);
            const auto rebindDirector = unityCall<void (*)(Ref)>("UnityEngine.Playables.PlayableDirector::RebindPlayableGraphOutputs");
            const Class noResult = game.klass("System", "Void");
            const Method rebindAnimator = game.method(game.klass("UnityEngine", "Animator"), "Rebind", false,
                                                       noResult, {game.klass("System", "Boolean")});
            const Method evaluate = game.method(playable, "Evaluate", false, noResult);
            const int32_t playState = game.value<int32_t>(game.getPlayState, ownerObject);
            const double time = game.value<double>(game.getTime, ownerObject);
            // Preserve the existing Camera1 binding and skip Animator default
            // values. Only the confirmed camera Animator is rebound.
            if (!reboundAnimator) reboundAnimator = hold(binding.animator);
            if (!reboundDirectorValue) reboundDirectorValue = hold(binding.directorValue);
            rebound = true;
            reboundByBindingCycle = !rebindDirector || binding.missingOutputCalls;
            if (reboundByBindingCycle) cycleBinding(ownerObject, object(track), binding.directorValue);
            else rebindDirector(ownerObject);
            uint8_t writeDefaults = 0;
            void *args[] = {&writeDefaults};
            game.call(rebindAnimator, binding.animator, args);
            game.call(evaluate, ownerObject);
            const CameraBinding found = readBinding(actor);
            if (found.animator != binding.animator || found.directorValue != binding.directorValue ||
                found.outputIndex != binding.outputIndex ||
                found.outputCount != binding.outputCount || game.value<int32_t>(game.getPlayState, ownerObject) != playState ||
                std::abs(game.value<double>(game.getTime, ownerObject) - time) > 0.0001) {
                throw std::runtime_error("Original Camera1 rebind changed the output, clock or play state");
            }
            return found;
        }

        GraphClipCounts inspectGraph(Ref timeline) {
            const Class graph = game.klass("UnityEngine.Playables", "PlayableGraph");
            const Class handle = game.klass("UnityEngine.Playables", "PlayableHandle");
            const Class animationPlayable = game.klass("UnityEngine.Animations", "AnimationClipPlayable");
            const Class integer = game.klass("System", "Int32");
            const Class noResult = game.klass("System", "Void");
            const Class boolean = game.klass("System", "Boolean");
            const Class type = game.klass("System", "Type");
            uint32_t alignment = 0;
            if (game.api.class_value_size(graph, &alignment) != sizeof(GraphHandle) || alignment != alignof(GraphHandle) ||
                game.api.class_value_size(handle, &alignment) != sizeof(GraphHandle) || alignment != alignof(GraphHandle)) {
                throw std::runtime_error("Original camera graph handle ABI differs");
            }
            GraphHandle value = game.value<GraphHandle>(game.method(playable,"get_playableGraph",false,graph), timeline);
            void *graphArgs[] = {&value};
            const Method valid = game.method(graph, "IsValid_Injected", true, boolean, {graph});
            if (!game.value<uint8_t>(valid, nullptr, graphArgs)) throw std::runtime_error("Original camera graph is not valid");
            int32_t roots = game.value<int32_t>(game.method(graph, "GetRootPlayableCount_Injected", true, integer, {graph}),
                                               nullptr, graphArgs);
            if (roots <= 0 || roots > 64) throw std::runtime_error("Original camera graph root count is unsupported");
            const Method rootAt = game.method(graph,"GetRootPlayableInternal_Injected",true,noResult,{graph,integer,handle});
            const Method nodeType = game.method(handle,"GetPlayableType_Injected",true,type,{handle});
            const Method nodeValid = game.method(handle,"IsValid_Injected",true,boolean,{handle});
            const Method nodeClip = game.method(animationPlayable,"GetAnimationClipInternal",true,animation,{handle});
            const Method inputs = game.method(handle,"GetInputCount_Injected",true,integer,{handle});
            const Method inputAt = game.method(handle,"GetInputHandle_Injected",true,noResult,{handle,integer,handle});
            const Method inputWeight = game.method(handle,"GetInputWeightFromIndex_Injected",true,single,{handle,integer});
            struct Node { GraphHandle handle; float weight; unsigned depth; };
            const auto priority = [](const Node &a, const Node &b) {
                return a.weight == b.weight ? a.depth > b.depth : a.weight < b.weight;
            };
            std::priority_queue<Node, std::vector<Node>, decltype(priority)> frontier(priority);
            GraphClipCounts counted{};
            const auto reject = [&](Class actual, int32_t count) {
                if (counted.rejected++ || !actual) return;
                const char *className = game.api.class_get_name(actual);
                counted.firstRejectedType = className ? std::string(className).substr(0, 40) : "unknown";
                counted.firstRejectedCount = count;
            };
            for (int32_t index = 0; index < roots; ++index) {
                Node root{{}, 1.0F, 0};
                void *args[] = {&value, &index, &root.handle};
                try {
                    game.call(rootAt, nullptr, args);
                    if (root.handle.pointer) frontier.push(root);
                } catch (const std::exception &) {
                    reject(graph, -1);
                }
            }
            const Ref stockClip = object(original), editedClip = edited ? object(edited) : nullptr;
            constexpr size_t nodeLimit = 2048, edgeLimit = 8192;
            constexpr int32_t mixerLimit = 2048;
            const auto deadline = Clock::now() + std::chrono::milliseconds(120);
            std::unordered_set<uintptr_t> visited;
            while (!frontier.empty() && counted.nodes < nodeLimit && Clock::now() < deadline) {
                auto node = frontier.top();
                frontier.pop();
                if (!visited.insert(node.handle.pointer).second) continue;
                void *args[] = {&node.handle};
                Class actual = nullptr;
                int32_t count = -1;
                try {
                    if (!game.value<uint8_t>(nodeValid, nullptr, args)) continue;
                    ++counted.nodes;
                    const Ref reflected = game.call(nodeType, nullptr, args);
                    actual = reflected ? game.api.class_from_system_type(reflected) : nullptr;
                    if (actual == animationPlayable) {
                        const Ref leaf = game.call(nodeClip, nullptr, args);
                        if (leaf && leaf == stockClip) {
                            ++counted.oldCount;
                            counted.oldWeight = std::max(counted.oldWeight, node.weight);
                        }
                        if (leaf && leaf == editedClip) {
                            ++counted.newCount;
                            counted.newWeight = std::max(counted.newWeight, node.weight);
                        }
                        continue;
                    }
                    count = game.value<int32_t>(inputs, nullptr, args);
                } catch (const std::exception &) {
                    reject(actual ? actual : handle, count);
                    continue;
                }
                if (count < 0) {
                    reject(actual ? actual : handle, count);
                    continue;
                }
                counted.largestMixer = std::max(counted.largestMixer, count);
                if (count > mixerLimit) {
                    reject(actual ? actual : handle, count);
                    counted.truncated = true;
                }
                if (count && node.depth >= 32) {
                    counted.truncated = true;
                    continue;
                }
                const int32_t readCount = std::min(count, mixerLimit);
                for (int32_t index = 0; index < readCount; ++index) {
                    if (counted.edges >= edgeLimit || Clock::now() >= deadline) {
                        counted.truncated = true;
                        break;
                    }
                    ++counted.edges;
                    Node child{{}, 0.0F, node.depth + 1};
                    void *inputArgs[] = {&node.handle, &index, &child.handle};
                    try {
                        game.call(inputAt, nullptr, inputArgs);
                        if (!child.handle.pointer) continue;
                        const float weight = node.weight * game.value<float>(inputWeight, nullptr, inputArgs);
                        child.weight = std::isfinite(weight) ? weight : 0;
                    } catch (const std::exception &) {
                        reject(actual ? actual : handle, count);
                    }
                    if (child.handle.pointer) frontier.push(child);
                }
            }
            counted.truncated |= !frontier.empty();
            return counted;
        }

        std::string graphDetail(Ref timeline) {
            try {
                const auto graph = inspectGraph(timeline);
                std::string status = " nodes=" + std::to_string(graph.nodes) + " stock=" + std::to_string(graph.oldCount) +
                       "/" + std::to_string(graph.oldWeight) + " edited=" + std::to_string(graph.newCount) +
                       "/" + std::to_string(graph.newWeight) + " maxInputs=" + std::to_string(graph.largestMixer) +
                       " rejected=" + std::to_string(graph.rejected);
                if (graph.rejected) {
                    status += ":" + std::to_string(graph.firstRejectedCount) + "/" + graph.firstRejectedType;
                }
                return status + (graph.truncated ? " truncated=1" : " truncated=0");
            } catch (const std::exception &error) {
                return std::string(" graphProbe=") + error.what();
            }
        }

        void begin(Ref director, Ref rootTimeline, const std::vector<uint8_t> &data) {
            const auto output = game.findEditableOutputs(director,rootTimeline).first;
            if (!output.track) throw std::runtime_error("Original Camera1 not found");
            const Class clip = game.klass("UnityEngine.Timeline","TimelineClip");
            const Class unityObj = game.klass("UnityEngine","Object");
            const Class real = game.klass("System","Double");
            const Method start = game.method(clip,"get_start",false,real);
            const Method duration = game.method(clip,"get_duration",false,real);
            const Method asset = game.method(clip,"get_asset",false,unityObj);
            const Ref clips = game.call(game.method(game.klass("UnityEngine.Timeline","TrackAsset"),"get_clips",false,clip,{},true),output.track);
            if (!clips || game.api.array_length(clips) != 36) throw std::runtime_error("Original Camera1 proof clip count differs");
            Ref selected = nullptr, source = nullptr;
            for (int32_t i=0; i<36; ++i) {
                const Ref candidate = game.arrayItem(clips,i);
                if (!candidate || std::abs(game.value<double>(start,candidate)) > 0.00001 ||
                    std::abs(game.value<double>(duration,candidate) - 442.0/60) > 0.00001) continue;
                const Ref playable = game.call(asset,candidate);
                if (!playable || game.api.object_get_class(playable) != animationAsset) continue;
                const Ref authored = game.call(getClip,playable);
                if (!authored || game.text(game.call(getName,authored)) != u"so2035_0000f_0442f_camera" ||
                    game.value<uint8_t>(isLegacy,authored)) continue;
                if (selected) throw std::runtime_error("Original Camera1 proof clip is ambiguous");
                selected = playable;
                source = authored;
            }
            if (!selected) throw std::runtime_error("Original Camera1 proof source clip not found");
            target=hold(selected);
            original=hold(source);
            owner=hold(output.director);
            track=hold(output.track);
            const Ref bytes = game.api.array_new(game.byte, data.size());
            if (!bytes) throw std::runtime_error("Original camera bundle allocation failed");
            const Class byteArray = game.api.object_get_class(bytes);
            const auto integer = game.klass("System","Int32");
            const auto marshal = game.klass("System.Runtime.InteropServices","Marshal");
            const auto access = game.method(marshal,"Copy",true,game.klass("System","Void"),
                                            {game.klass("System","IntPtr"),byteArray,integer,integer});
            auto storage = reinterpret_cast<uintptr_t>(data.data());
            int32_t zero=0;
            int32_t length=static_cast<int32_t>(data.size());
            void *copyArgs[]={&storage,bytes,&zero,&length};
            game.call(access,nullptr,copyArgs);
            void *loadArgs[]={bytes};
            inFlight=hold(game.call(game.method(bundleClass,"LoadFromMemoryAsync",true,bundleRequest,{byteArray}),nullptr,loadArgs));
        }

        void rebuild(Ref replacement) {
            const Ref timeline = object(owner);
            const Ref asset = object(target);
            const Class noResult=game.klass("System","Void");
            const bool wasPlaying=game.value<int32_t>(game.getPlayState,timeline)==playing;
            double seconds=game.value<double>(game.getTime,timeline);
            void *replaceArgs[]={replacement};
            game.call(setClip,asset,replaceArgs);
            if (game.call(getClip,asset)!=replacement) throw std::runtime_error("Original AnimationPlayableAsset rejected the clip");
            game.call(game.method(playable,"Stop",false,noResult),timeline);
            game.call(game.method(playable,"Play",false,noResult),timeline);
            void *positionArgs[]={&seconds};
            game.call(game.method(playable,"set_time",false,noResult,{game.klass("System","Double")}),timeline,positionArgs);
            game.call(game.method(playable,"Evaluate",false,noResult),timeline);
            if (!wasPlaying) game.call(game.method(playable,"Pause",false,noResult),timeline);
        }

        void unload() {
            if (!bundle) return;
            const auto method=game.method(bundleClass,"Unload",false,game.klass("System","Void"),{game.klass("System","Boolean")});
            uint8_t owned=1;
            void *args[]={&owned};
            game.call(method,object(bundle),args);
            free(bundle);
        }

        void restoreSource() {
            rebuild(object(original));
            replaced = false;
            if (rebound) rebindOutput(nullptr);
        }

        static bool near(float a,float b,float tolerance) { return std::abs(a-b)<tolerance; }

#ifdef ELICHIKA_NATIVE_MV_CAMERA_FOV_SLOT_PROOF
        void attachFovSlot(Ref director) {
            const auto [work, camera] = cameraObjects(director);
            (void)readBinding(director);
            const Class cameraType = game.klass("UnityEngine", "Camera");
            const Class workType = game.klass("LLAS.Scene.Live.Components", "LiveCoreCameraWork");
            const Class boolean = game.klass("System", "Boolean");
            const Class behaviour = game.klass("UnityEngine", "Behaviour");
            Ref stockWorkCamera = nullptr;
            game.api.field_get_value(work, game.field(workType, "cameraComponent", cameraType), &stockWorkCamera);
            if (stockWorkCamera != camera ||
                game.value<uint8_t>(game.method(cameraType, "get_orthographic", false, boolean), camera) ||
                game.value<uint8_t>(game.method(cameraType, "get_usePhysicalProperties", false, boolean), camera) ||
                !game.value<uint8_t>(game.method(behaviour, "get_isActiveAndEnabled", false, boolean), camera))
                throw std::runtime_error("Camera1 did not own a live stock perspective camera");
            slotCamera = hold(camera);
            const char *setter = "UnityEngine.Camera::set_fieldOfView(System.Single)";
            if (!fovSlot.attach(camera, fixtureEditedFov, game.api.resolve_icall(setter)))
                throw std::runtime_error("The exact original Camera1 FoV icall cache could not be leased");
        }

        std::optional<std::string> observeFovSlot(Ref director) {
            if (cameraObjects(director).rendered != object(slotCamera))
                throw std::runtime_error("Original Camera1 rendered camera changed");
            const Lens sample = readLens(director);
            const auto observed = fovSlot.observation();
            if (!observed.authoredCalls || !observed.correctionCalls || sample.frame <= changedAt) return {};
            const double projection = 1. / std::tan(sample.cameraFov * 0.00872664625997164788);
            if (!near(sample.clipFov, baseline.clipFov, .02F) ||
                !near(observed.stockDegrees, baseline.clipFov, .02F) ||
                !near(observed.authoredDegrees, fixtureEditedFov, .02F) ||
                sample.cameraFov <= baseline.cameraFov + 1.f ||
                !near(sample.cameraFov, observed.correctedDegrees, .02F) ||
                !std::isfinite(projection) || std::abs(projection - sample.projectionY) > .02 ||
                sample.projectionY >= baseline.projectionY - .05F) return {};
            if (!fovPreviewObserved) {
                fovPreviewObserved = true;
                fovPreviewSince = Clock::now();
                preview = sample;
                return "Original temporary camera slot projection frame=" + std::to_string(sample.frame) +
                    " stockAuthored=" + std::to_string(observed.stockDegrees) +
                    " applied=" + std::to_string(observed.authoredDegrees) +
                    " corrected=" + std::to_string(observed.correctedDegrees) +
                    " projectionY=" + std::to_string(sample.projectionY) +
                    " authorCalls=" + std::to_string(observed.authoredCalls) +
                    " correctionCalls=" + std::to_string(observed.correctionCalls);
            }
            if (Clock::now() - fovPreviewSince < std::chrono::milliseconds(1500)) return {};
            if (!fovSlot.clear()) throw std::runtime_error("Original camera FoV slot ownership changed before restoration");
            phase = 4;
            return {};
        }
#endif

        std::optional<std::string> tick(Ref director, Ref timeline, const PlaybackReading &reading, const std::vector<uint8_t> &data) {
            if (done || reading.position < 0.35) return {};
            try {
                if (phase && (Clock::now() > started + timeout || reading.position >= 7.25)) {
                    throw std::runtime_error("Original temporary camera proof exceeded the original shot");
                }
                if (phase==0) {
                    const Lens value=readLens(director);
                    if (!(near(value.clipFov,28.0724869F,0.02F) && value.projectionY>0 && reading.position < 1.1)) return {};
                    baseline=value;
                    begin(director,timeline,data);
                    started=Clock::now();
                    phase=1;
                    return "Original temporary camera loading frame=" + std::to_string(value.frame) +
                           " authored=" + std::to_string(value.clipFov) + " rendered=" + std::to_string(value.cameraFov) +
                           " projectionY=" + std::to_string(value.projectionY);
                }
                if (phase==1 && game.value<uint8_t>(isDone,object(inFlight))) {
                    bundle=hold(game.call(getBundle,object(inFlight)));
                    free(inFlight);
                    void *typeArgs[]={game.api.type_get_object(game.api.class_get_type(animation))};
                    inFlight=hold(game.call(loadAssets,object(bundle),typeArgs));
                    phase=2;
                }
                if (phase==2 && game.value<uint8_t>(isDone,object(inFlight))) {
                    const Ref assets=game.call(getAssets,object(inFlight));
                    if (!assets || game.api.array_length(assets)!=1) throw std::runtime_error("Temporary camera bundle is not a single clip");
                    const Ref replacement=game.arrayItem(assets,0);
                    const Ref source=object(original);
                    if (!replacement || game.api.object_get_class(replacement)!=animation ||
                        game.text(game.call(getName,replacement))!=game.text(game.call(getName,source)) ||
                        game.value<uint8_t>(isLegacy,replacement) ||
                        !near(game.value<float>(getLength,replacement),game.value<float>(getLength,source),0.001F) ||
                        !near(game.value<float>(getFps,replacement),game.value<float>(getFps,source),0.001F)) {
                        throw std::runtime_error("Temporary camera clip does not match the original source");
                    }
                    changedAt=readLens(director).frame;
#ifdef ELICHIKA_NATIVE_MV_CAMERA_FOV_SLOT_PROOF
                    attachFovSlot(director);
                    free(inFlight);
                    phase=3;
                    return "Original temporary camera leased exact setter frame=" + std::to_string(changedAt);
#else
                    const auto beforeGraph = graphDetail(object(owner));
                    edited=hold(replacement);
                    replaced=true;
                    rebuild(replacement);
                    free(inFlight);
                    phase=3;
                    return "Original temporary camera graph rebuilt frame="+std::to_string(changedAt)+beforeGraph;
#endif
                }
                if (phase==3) {
#ifdef ELICHIKA_NATIVE_MV_CAMERA_FOV_SLOT_PROOF
                    return observeFovSlot(director);
#else
                    const Lens sample=readLens(director);
                    if (sample.frame > changedAt && !graphObserved) {
                        graphObserved=true;
                        return "Original temporary camera active graph frame=" + std::to_string(sample.frame) +
                               " authored=" + std::to_string(sample.clipFov) + " rendered=" + std::to_string(sample.cameraFov) +
                               " projectionY=" + std::to_string(sample.projectionY) + graphDetail(object(owner));
                    }
                    if (sample.frame <= changedAt) return {};
                    if (!near(sample.clipFov,30.0724869F,0.02F) || sample.cameraFov <= baseline.cameraFov + 1.0F ||
                        sample.projectionY >= baseline.projectionY - 0.05F) {
                        if (!rebound && near(sample.clipFov, baseline.clipFov, 0.02F)) {
                            const auto binding = rebindOutput(director);
                            changedAt = sample.frame;
                            return "Original temporary camera rebound output frame=" + std::to_string(changedAt) +
                                   " slot=" + std::to_string(binding.outputIndex) + "/" + std::to_string(binding.outputCount) +
                                   " cameraDepth=" + std::to_string(binding.ancestorDepth) +
                                   " missingOutputCalls=" + std::to_string(binding.missingOutputCalls) +
                                   " foreignOutputCalls=" + std::to_string(binding.foreignOutputCalls) +
                                   (reboundByBindingCycle ? " binding=selected-track" : " binding=director");
                        }
                        if (rebound && !reboundObserved) {
                            reboundObserved = true;
                            return "Original temporary camera after rebind frame=" + std::to_string(sample.frame) +
                                   " authored=" + std::to_string(sample.clipFov) + " rendered=" + std::to_string(sample.cameraFov) +
                                   " projectionY=" + std::to_string(sample.projectionY) + graphDetail(object(owner));
                        }
                        return {};
                    }
                    preview=sample;
                    restoreSource();
                    phase=4;
                    return "Original temporary camera preview frame="+std::to_string(sample.frame)+" authored="+std::to_string(sample.clipFov)+
                           " rendered="+std::to_string(sample.cameraFov)+" projectionY="+std::to_string(sample.projectionY);
#endif
                }
                if (phase==4) {
                    const Lens sample=readLens(director);
                    if (sample.frame <= preview.frame || !near(baseline.clipFov,sample.clipFov,0.02F) ||
                        !near(baseline.cameraFov,sample.cameraFov,0.02F) || !near(baseline.projectionY,sample.projectionY,0.02F)) return {};
                    unload();
                    done=true;
                    return "Original temporary camera restored frame="+std::to_string(sample.frame)+" authored="+std::to_string(sample.clipFov)+
                           " rendered="+std::to_string(sample.cameraFov)+" projectionY="+std::to_string(sample.projectionY);
                }
                return {};
            } catch (...) {
                done=true;
#ifdef ELICHIKA_NATIVE_MV_CAMERA_FOV_SLOT_PROOF
                const bool restored = fovSlot.clear();
                free(slotCamera);
                if (!restored) throw std::runtime_error("Original camera FoV slot could not be restored");
#endif
                const auto initial = std::current_exception();
                if (replaced) {
                    try {
                        restoreSource();
                    } catch (const std::exception &error) {
                        if (!replaced) unload();
                        throw std::runtime_error(std::string("Original camera rollback failed: ") + error.what());
                    }
                }
                unload();
                std::rethrow_exception(initial);
            }
        }
    };
