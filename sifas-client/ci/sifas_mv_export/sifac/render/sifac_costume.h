// Unity-thread Home and 3D MV preview. Never replace a pack or write into a game loader.
namespace wardrobe {
using diffusion::Retained;
using member_lighting::ScopedRef;
struct Api {
    Method create,done,bundle,all,assets,unload,lookup,owner,activeSelf,body,find,skin;
    Method current,member,suit,modelPath,pavement,loading,bones,name,mesh,putMesh;
    Method materials,putMaterials,submeshes,shapes,initialized,transform,enabled,shader,supported;
    Field navi,effect,guard,state,core,model,animation,camera,actor,shown,memberId;
    void *loader,*home,*gameObject,*parts,*renderer;
    bool ready;
    bool bind() {
        if(ready)return true;
        auto u=[](const char *n){return klass("UnityEngine",n);};
        auto nav=[](const char *n){return klass("LLAS.Components.Navi",n);};
        auto bundleClass=u("AssetBundle");
        auto component=u("Component");
        auto render=u("Renderer");
        auto common=klass("LLAS.Components.Members","CommonCoreMember");
        auto vo=klass("LLAS.DM","NaviDM/NaviMemberVO");
        auto modelClass=nav("NaviModel");
        const char *bytes[]={"System.Byte[]"};
        const char *boolean[]={"System.Boolean"};
        const char *type[]={"System.Type"};
        const char *list[]={"UnityEngine.Material[]"};
        const char *meshType[]={"UnityEngine.Mesh"};
        const char *text[]={"System.String"};
        home=klass("LLAS.Scene.EntryPoint","HomeScene");
        loader=klass("LLAS","LoadingManager");
        gameObject=u("GameObject");
        parts=klass("LLAS.Components.Members","BodyPartManager");
        renderer=u("SkinnedMeshRenderer");
        return ready=home && gameObject && parts && renderer && stage_preview::api.bind() &&
            method(&create,bundleClass,"LoadFromMemoryAsync",true,"UnityEngine.AssetBundleCreateRequest",1,bytes) &&
            method(&done,u("AsyncOperation"),"get_isDone",false,"System.Boolean",0) &&
            method(&bundle,u("AssetBundleCreateRequest"),"get_assetBundle",false,"UnityEngine.AssetBundle",0) &&
            method(&all,bundleClass,"LoadAllAssetsAsync",false,"UnityEngine.AssetBundleRequest",1,type) &&
            method(&assets,u("AssetBundleRequest"),"get_allAssets",false,"UnityEngine.Object[]",0) &&
            method(&unload,bundleClass,"Unload",false,"System.Void",1,boolean) &&
            method(&lookup,gameObject,"GetComponent",false,"UnityEngine.Component",1,type) &&
            method(&owner,component,"get_gameObject",false,"UnityEngine.GameObject",0) &&
            method(&activeSelf,gameObject,"get_activeSelf",false,"System.Boolean",0) &&
            method(&initialized,common,"get_IsInitialized",false,"System.Boolean",0) &&
            method(&body,common,"get_BodyParts",false,"LLAS.Components.Members.BodyPartManager",0) &&
            method(&transform,component,"get_transform",false,"UnityEngine.Transform",0) &&
            method(&find,u("Transform"),"Find",false,"UnityEngine.Transform",1,text) &&
            method(&skin,component,"GetComponent",false,"UnityEngine.Component",1,type) &&
            method(&current,klass("LLAS.DM","NaviDM"),"GetFavoriteNaviMemberVO",true,"LLAS.DM.NaviDM/NaviMemberVO",0) &&
            method(&member,vo,"get_MemberMasterId",false,"System.Int32",0) &&
            method(&suit,vo,"get_SuitMasterId",false,"System.Int32",0) &&
            method(&modelPath,vo,"get_SuitModelPathVO",false,"LLAS.DM.ValueObject.MemberModelPathVO",0) &&
            method(&pavement,klass("LLAS.DM.ValueObject","MemberModelPathVO"),"get_Pavement",false,"System.String",0) &&
            method(&loading,loader,"get_IsShowing",false,"System.Boolean",0) &&
            method(&bones,renderer,"get_bones",false,"UnityEngine.Transform[]",0) &&
            method(&name,u("Object"),"get_name",false,"System.String",0) &&
            method(&mesh,renderer,"get_sharedMesh",false,"UnityEngine.Mesh",0) &&
            method(&putMesh,renderer,"set_sharedMesh",false,"System.Void",1,meshType) &&
            method(&enabled,render,"get_enabled",false,"System.Boolean",0) &&
            method(&materials,render,"get_sharedMaterials",false,"UnityEngine.Material[]",0) &&
            method(&putMaterials,render,"set_sharedMaterials",false,"System.Void",1,list) &&
            method(&shader,u("Material"),"get_shader",false,"UnityEngine.Shader",0) &&
            method(&supported,u("Shader"),"get_isSupported",false,"System.Boolean",0) &&
            method(&submeshes,u("Mesh"),"get_subMeshCount",false,"System.Int32",0) &&
            method(&shapes,u("Mesh"),"get_blendShapeCount",false,"System.Int32",0) &&
            field(&navi,home,"navi","LLAS.Components.Navi.NaviHome",8) &&
            field(&effect,home,"naviChangeEffect","LLAS.NaviChangeEffect",8) &&
            field(&guard,nav("NaviSceneControllerWithBarrierBase"),"isLoadingBlock","System.Boolean",1) &&
            field(&state,nav("NaviSceneControllerAction"),"<NaviActionState>k__BackingField","LLAS.Components.Navi.NaviSceneControllerAction/NaviActionStates",4) &&
            field(&core,nav("NaviSceneControllerBase"),"naviCore","LLAS.Components.Navi.NaviCore",8) &&
            field(&model,nav("NaviCore"),"naviModel","LLAS.Components.Navi.NaviModel",8) &&
            field(&animation,modelClass,"naviAnimation","LLAS.Components.Navi.NaviAnimation",8) &&
            field(&camera,modelClass,"naviCamera","UnityEngine.Camera",8) &&
            field(&actor,modelClass,"naviMember","LLAS.Components.Navi.NaviMember",8) &&
            field(&shown,nav("NaviAnimation"),"naviMember","LLAS.Components.Navi.NaviMember",8) &&
            field(&memberId,nav("NaviMember"),"memberId","System.Int32",4);
    }
} api;
bool flag(const Method &query,void *obj,bool wanted) {
    uint8_t result=0;
    return value(query,obj,&result) && result==uint8_t(wanted);
}
void *component(void *parent,const Field &link) {
    void *child=queue::field_ref(parent,link);
    return alive(child)?child:nullptr;
}
void *typed(const Method &query,void *object,void *type) {
    void *args[]={type_object(known(type))};
    return args[0]?reference(query,object,args):nullptr;
}
void *skinOf(void *parts) {
    if(!alive(parts) || !instance(parts,known(api.parts)))return nullptr;
    void *args[]={e.string_new("mesh_body/Body")};
    void *node=args[0]?reference(api.find,reference(api.transform,parts),args):nullptr;
    void *skin=alive(node)?typed(api.skin,node,api.renderer):nullptr;
    return alive(skin) && instance(skin,known(api.renderer))?skin:nullptr;
}
// Match the loaded formation, never the user's latest saved deck. A new
// director, scene, asset or position must not inherit the old preview.
struct MVApi {
    Field pre,post,initialized,asset,rows,slot,id,suit,path;
    void *scene;
    bool ready;
    bool bind() {
        if(ready)return true;
        scene=klass("LLAS.Scene.EntryPoint","LiveMvScene");
        auto row=klass("LLAS.DM.ValueObject","LiveMember3DAssetVO");
        return ready=eyes::api.bind() && member_lighting::bind() &&
            field(&pre,scene,"isPreFinalized","System.Boolean",1) &&
            field(&post,scene,"isPostFinalized","System.Boolean",1) &&
            field(&initialized,klass("LLAS.Scene.Live","LiveDirectorBase"),"isInitialized","System.Boolean",1) &&
            field(&asset,klass("LLAS.Scene.Live","LiveDirector"),"asset","LLAS.DM.ValueObject.Live3DAssetVO",8) &&
            field(&rows,klass("LLAS.DM.ValueObject","Live3DAssetVO"),"<Members>k__BackingField","LLAS.DM.ValueObject.LiveMember3DAssetVO[]",8) &&
            field(&slot,row,"<FormationPosition>k__BackingField","System.Int32",4) &&
            field(&id,row,"<MemberMasterId>k__BackingField","System.Int32",4) &&
            field(&suit,row,"<SuitId>k__BackingField","System.Nullable`1<System.Int32>",8) &&
            field(&path,row,"<ModelAsset>k__BackingField","LLAS.DM.ValueObject.MemberModelPathVO",8);
    }
} mv;
struct Target {
    int32_t suit,member;
    char path[256];
    Retained sceneRoot{},directorRoot{},assetRoot{};
    int position=0;
    void reset() {
        sceneRoot.reset();directorRoot.reset();assetRoot.reset();position=0;
    }
    void *mvSkin() {
        if(!mv.bind() || !observed_director_root || e.gchandle_get_target(observed_director_root)!=director ||
           !alive(director) || !field_object(director,mv.initialized) ||
           load<uint8_t>(director,mv.initialized.offset)!=1)return nullptr;
        void *scene=queue::unique_object(mv.scene);
        if(!field_object(scene,mv.pre) || load<uint8_t>(scene,mv.pre.offset) ||
           load<uint8_t>(scene,mv.post.offset))return nullptr;
        void *asset=queue::field_ref(director,mv.asset);
        void *rows=queue::field_ref(asset,mv.rows);
        constexpr unsigned limit=member_lighting::max_members;
        auto n=length(rows,limit);
        if(!n || n>limit)return nullptr;
        int wanted=0;
        unsigned slots=0;
        for(unsigned i=0;i<n;++i) {
            void *row=element(rows,i);
            if(!field_object(row,mv.slot))return nullptr;
            int slot=load<int32_t>(row,mv.slot.offset);
            if(slot<1 || slot>int(limit) || (slots & (1u<<slot)))return nullptr;
            slots|=1u<<slot;
            if(load<int32_t>(row,mv.id.offset)!=member)continue;
            // Same Nullable<Int32> layout as the export queue. Ignore padding.
            if(load<uint8_t>(row,mv.suit.offset+4)!=1 || load<int32_t>(row,mv.suit.offset)!=suit)continue;
            char text[256];
            if(wanted || !managed_string(reference(api.pavement,queue::field_ref(row,mv.path)),text,sizeof(text)) ||
               strcmp(text,path))return nullptr;
            wanted=slot;
        }
        if(!wanted || (position && (wanted!=position || sceneRoot.get()!=scene ||
           directorRoot.get()!=director || assetRoot.get()!=asset)))return nullptr;
        void *manager=reference(m.member_manager,director);
        ScopedRef cast;
        if(!alive(manager) || !cast.retain(reference(member_lighting::api.members,manager)))return nullptr;
        auto count=length(cast.get(),limit);
        if(!count || count>limit)return nullptr;
        void *actor=nullptr;
        for(unsigned i=0;i<count;++i) {
            void *item=element(cast.get(),i);
            if(!item)continue;
            void *info=queue::field_ref(item,eyes::api.info);
            if(!alive(item) || !field_object(info,eyes::api.position))return nullptr;
            if(load<int32_t>(info,eyes::api.position.offset)!=wanted)continue;
            if(actor || load<int32_t>(info,eyes::api.id.offset)!=member ||
               !flag(api.initialized,item,true))return nullptr;
            actor=item;
        }
        void *skin=actor?skinOf(reference(api.body,actor)):nullptr;
        if(!skin || !flag(api.enabled,skin,true) ||
           !flag(stage_preview::api.hierarchy,reference(api.owner,skin),true))return nullptr;
        if(!position && (!sceneRoot.retain(scene) || !directorRoot.retain(director) ||
           !assetRoot.retain(asset)))return nullptr;
        position=wanted;
        return skin;
    }
    bool matches() const {
        auto *vo=reference(api.current,nullptr);
        int32_t s=0,m=0;
        char text[256];
        return value(api.suit,vo,&s) && s==suit && value(api.member,vo,&m) && m==member &&
            managed_string(reference(api.pavement,reference(api.modelPath,vo)),text,sizeof(text)) &&
            !strcmp(text,path);
    }
    void *locate(bool initial=false) {
        const auto &scene=stage_preview::api;
        void *manager=queue::unique_object(scene.manager);
        int32_t id=0;
        if(!manager || !flag(scene.initialized,manager,true) || !value(scene.scene,manager,&id) ||
           !flag(scene.transition,manager,false) || !flag(api.loading,queue::unique_object(api.loader),false))return nullptr;
        if(id==35 && (initial || position))return mvSkin();
        if(id!=12 || position)return nullptr;
        void *home=queue::unique_object(api.home);
        void *controller=component(home,api.navi);
        if(!field_object(controller,api.guard) || load<uint8_t>(controller,api.guard.offset) ||
           !field_object(controller,api.state))return nullptr;
        const int action=load<int32_t>(controller,api.state.offset);
        if((action!=2 && action!=3) ||
           !flag(api.activeSelf,reference(api.owner,component(home,api.effect)),false))return nullptr;
        void *model=component(component(controller,api.core),api.model);
        void *actor=component(model,api.actor);
        if(!field_object(actor,api.memberId) || load<int32_t>(actor,api.memberId.offset)!=member ||
           actor!=component(component(model,api.animation),api.shown) || !flag(api.initialized,actor,true) ||
           !flag(api.activeSelf,reference(api.owner,component(model,api.camera)),true) || !matches())return nullptr;
        void *target=skinOf(reference(api.body,actor));
        return target && flag(api.enabled,target,true) &&
            flag(scene.hierarchy,reference(api.owner,target),true)?target:nullptr;
    }
};

bool rigMatches(void *target,void *source) {
    ScopedRef left,right;
    if(!left.retain(reference(api.bones,target)) || !right.retain(reference(api.bones,source)))return false;
    auto n=length(left.get(),512);
    if(!n || n>512 || length(right.get(),512)!=n)return false;
    for(unsigned i=0;i<n;i++) {
        void *a=element(left.get(),i),*b=element(right.get(),i);
        if(!alive(a)||!alive(b))return false;
        void *one=reference(api.name,a),*two=reference(api.name,b);
        if(!one || !two)return false;
        int count=e.string_length(one);
        if(count<=0 || count>255 || count!=e.string_length(two) ||
           memcmp(e.string_chars(one),e.string_chars(two),count*sizeof(uint16_t)))return false;
    }
    return true;
}
struct Look {
    Retained mesh,list;
    bool read(void *skin) {
        if(!mesh.retain(reference(api.mesh,skin)) || !alive(mesh.get()) ||
           !list.retain(reference(api.materials,skin)))return false;
        auto n=length(list.get(),32);
        int32_t count=0,shapes=0;
        // Changing a mesh resets its blend weights. Never touch an animated face/body.
        if(!n || n>32 || !value(api.submeshes,mesh.get(),&count) || count!=int(n) ||
           !value(api.shapes,mesh.get(),&shapes) || shapes)return false;
        for(unsigned i=0;i<n;i++) {
            auto mat=element(list.get(),i);
            if(!alive(mat) || !flag(api.supported,reference(api.shader,mat),true))return false;
        }
        return true;
    }
    bool same(void *array) const {
        auto n=length(list.get(),32);
        if(!n || n>32 || length(array,32)!=n)return false;
        for(unsigned i=0;i<n;++i)if(element(list.get(),i)!=element(array,i))return false;
        return true;
    }
    bool visible(void *skin) const {
        return reference(api.mesh,skin)==mesh.get() && same(reference(api.materials,skin));
    }
    void reset(){mesh.reset();list.reset();}
};
bool assign(const Method &method,void *object,void *item) {
    void *args[]={item};
    return item && invoke_void(method,object,args);
}
struct Preview {
    Retained skin;
    Look oldLook,newLook;
    bool dirty=false;
    bool replace(void *source) {
        void *target=skin.get();
        if(!alive(target) || !alive(source) || source==target || !rigMatches(target,source) ||
           !oldLook.read(target) || !newLook.read(source) || oldLook.mesh.get()==newLook.mesh.get() ||
           !oldLook.visible(target))return false;
        dirty=true; // a setter can mutate its target before reporting failure
        return assign(api.putMesh,target,newLook.mesh.get()) &&
               assign(api.putMaterials,target,newLook.list.get()) && newLook.visible(target);
    }
    bool restore() {
        void *target=skin.get();
        if(dirty && target) {
            uint8_t live=0;
            if(!value(m.alive,nullptr,&live,&target))return false;
            if(live) {
                void *mesh=reference(api.mesh,target),*list=reference(api.materials,target);
                if(!mesh || !list)return false;
                if(mesh==newLook.mesh.get() && (!alive(oldLook.mesh.get()) ||
                    !assign(api.putMesh,target,oldLook.mesh.get()) || reference(api.mesh,target)!=oldLook.mesh.get()))return false;
                if(newLook.same(list)) {
                    if(!assign(api.putMaterials,target,oldLook.list.get()) ||
                       !oldLook.same(reference(api.materials,target)))return false;
                } else {
                    // Another animation may have taken over individual slots. Do not
                    // overwrite it or unload anything it still references.
                    auto count=length(list,32);
                    if(count>32)return false;
                    for(unsigned i=0;i<count;i++)for(unsigned j=0;j<length(newLook.list.get(),32);j++)
                        if(element(list,i)==element(newLook.list.get(),j))return false;
                }
            }
        }
        dirty=false;skin.reset();oldLook.reset();newLook.reset();return true;
    }
};

// Requests are polled, never synchronously completed. A cancelled load must
// finish before Unload(true); the next file waits for the old one to close.
// A pending load or rollback also owns the body until its last release.
bool busy=false;
struct Session {
    enum Phase { empty, opening, reading, showing, closing } phase=empty;
    Target target{};
    Preview preview{};
    Retained bytes,request,archive;
    bool cancelled=false;
    char result=0;
    double checkAfter=0;

    char start(int suit,int member,const char *path,const void *data,size_t size) {
        if(phase!=empty || busy || active || !usable() || !api.bind())return 'U';
        if(!data || !size || size>96u*1024*1024 || !path || !*path || strlen(path)>=sizeof(target.path) ||
           suit<=0 || member<=0)return 'M';
        target={suit,member,{}};
        memcpy(target.path,path,strlen(path)+1);
        result=0;cancelled=false;
        if(!preview.skin.retain(target.locate(true))) {target.reset();return 'F';}
        busy=true;
        phase=closing;
        if(!bytes.retain(e.new_array(klass("System","Byte"),size)) ||
            e.array_length(bytes.get())!=size)return finish('B');
        memcpy(static_cast<unsigned char *>(bytes.get())+32,data,size);
        void *args[]={bytes.get()};
        if(!request.retain(reference(api.create,nullptr,args)))return finish('B');
        phase=opening;return 0;
    }
    char finish(char reason) {
        phase=closing;result=reason;
        if(!preview.restore())return 0;
        if(archive.handle) {
            uint8_t destroy=1;void *args[]={&destroy};
            if(!invoke_void(api.unload,archive.get(),args))return 0;
        }
        archive.reset();request.reset();bytes.reset();
        target.reset();busy=false;phase=empty;return result;
    }
    char poll(bool cancel,double time) {
        if(phase==empty)return 'R';
        cancelled|=cancel || active;
        if(phase==closing)return finish(result);
        if(phase==showing) {
            if(cancelled)return finish('R');
            if(time>=checkAfter) {
                checkAfter=time+0.25;
                if(target.locate()!=preview.skin.get() || !preview.newLook.visible(preview.skin.get()))
                    return finish('F');
            }
            return 'S';
        }
        uint8_t completed=0;
        if(!value(api.done,request.get(),&completed) || !completed)return 0;
        if(phase==opening) {
            auto opened=invoke(api.bundle,request.get());
            if(!opened.ok)return 0;
            if(!opened.value)return finish('B');
            if(!archive.retain(opened.value))return 0;
            bytes.reset();request.reset();
            if(cancelled)return finish('R');
            if(!alive(archive.get()) || !request.retain(typed(api.all,archive.get(),api.gameObject)))return finish('B');
            phase=reading;return 0;
        }
        if(cancelled)return finish('R');
        void *list=reference(api.assets,request.get());
        if(length(list,1)!=1)return finish('M');
        void *root=element(list,0);
        if(!alive(root) || !instance(root,known(api.gameObject)))return finish('M');
        auto *source=skinOf(typed(api.lookup,root,api.parts));
        if(!source)return finish('M');
        if(target.locate()!=preview.skin.get())return finish('F');
        if(!preview.replace(source))return finish('M');
        request.reset();phase=showing;checkAfter=time+0.25;
        return 'S';
    }
};
}
