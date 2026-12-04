    struct CameraClipProof {
        struct Lens { int32_t frame; float clipFov, cameraFov, projectionY; };
        Game &game;
        const Class playable, animation, animationAsset, bundleClass, bundleRequest, assetRequest, asyncClass, single;
        const Method isDone, getBundle, loadAssets, getAssets, getClip, setClip, getName, getLength, getFps, isLegacy;
        uint32_t inFlight = 0, bundle = 0, owner = 0, target = 0, original = 0;
        bool replaced = false, done = false;
        int phase = 0;
        int32_t changedAt = -1;
        Lens baseline{}, preview{};
        Clock::time_point started{};
        std::chrono::seconds timeout{5};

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
            free(inFlight);
            free(bundle);
            free(owner);
            free(target);
            free(original);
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

        Lens readLens(Ref director) {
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

        void begin(Ref director, Ref rootTimeline, const std::vector<uint8_t> &data) {
            const auto track = game.findEditableOutputs(director,rootTimeline).first;
            if (!track.track) throw std::runtime_error("Original Camera1 not found");
            const Class clip = game.klass("UnityEngine.Timeline","TimelineClip");
            const Class unityObj = game.klass("UnityEngine","Object");
            const Class real = game.klass("System","Double");
            const Method start = game.method(clip,"get_start",false,real);
            const Method duration = game.method(clip,"get_duration",false,real);
            const Method asset = game.method(clip,"get_asset",false,unityObj);
            const Ref clips = game.call(game.method(game.klass("UnityEngine.Timeline","TrackAsset"),"get_clips",false,clip,{},true),track.track);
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
            owner=hold(track.director);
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

        void rebuild(Ref replacement, const PlaybackReading &reading) {
            const Ref timeline = object(owner);
            const Ref asset = object(target);
            const Class noResult=game.klass("System","Void");
            const bool wasPlaying=game.value<int32_t>(game.getPlayState,timeline)==playing;
            void *replaceArgs[]={replacement};
            game.call(setClip,asset,replaceArgs);
            if (game.call(getClip,asset)!=replacement) throw std::runtime_error("Original AnimationPlayableAsset rejected the clip");
            game.call(game.method(playable,"Stop",false,noResult),timeline);
            game.call(game.method(playable,"Play",false,noResult),timeline);
            double seconds=reading.position;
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

        static bool near(float a,float b,float tolerance) { return std::abs(a-b)<tolerance; }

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
                    replaced=true;
                    rebuild(replacement,reading);
                    free(inFlight);
                    phase=3;
                    return "Original temporary camera graph rebuilt frame="+std::to_string(changedAt);
                }
                if (phase==3) {
                    const Lens sample=readLens(director);
                    if (sample.frame <= changedAt || !near(sample.clipFov,30.0724869F,0.02F) ||
                        sample.cameraFov <= baseline.cameraFov + 1.0F || sample.projectionY >= baseline.projectionY - 0.05F) return {};
                    preview=sample;
                    rebuild(object(original),reading);
                    replaced=false;
                    phase=4;
                    return "Original temporary camera preview frame="+std::to_string(sample.frame)+" authored="+std::to_string(sample.clipFov)+
                           " rendered="+std::to_string(sample.cameraFov)+" projectionY="+std::to_string(sample.projectionY);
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
                if (replaced) rebuild(object(original),reading);
                unload();
                throw;
            }
        }
    };
