// The il2cpp surface the D88 renderer was written against, on pinned calls.
//
// Android asks il2cpp for a class or method by name. The iOS image exports no
// il2cpp function, so build_bindings.py resolves every request of these sources
// from the metadata of the pinned image and writes a table of typed calls. The
// helpers below keep the D88 names and rules: a lookup needs the exact owner,
// name, static flag, result and parameter types; a call needs a live self of the
// right class; a managed exception is a failed call, never a C++ one.
struct Class { StaticClass type; int32_t size; };
struct Binding {
    const Class *owner; const char *name,*result,*parameters;
    bool is_static,reference; uint8_t size; uintptr_t address; NativeCall call; uint8_t head[32];
};
struct Member { const Class *owner; const char *name,*type; size_t offset,size; };
template<int n>struct Floats { float v[n]; };
namespace table {
#if defined(SIFAS_MV_JP)
#include "sifac_ios_bindings_jp.inc"
#else
#include "sifac_ios_bindings.inc"
#endif
}

enum { ANDROID_LOG_INFO=4,ANDROID_LOG_WARN,ANDROID_LOG_ERROR };
[[gnu::format(printf,3,4)]] void __android_log_print(int level,const char *,const char *format,...) {
    char line[512];
    va_list list;
    va_start(list,format);
    vsnprintf(line,sizeof(line),format,list);
    va_end(list);
    report(level,line);
}

struct Method { const Binding *info; void *owner; bool is_static; };
struct Field { size_t offset; void *owner; size_t size; };
char managed_failure[192];

const Class *known(const void *owner) {
    const auto *type=static_cast<const Class *>(owner);
    return type>=table::classes && type<table::classes+sizeof(table::classes)/sizeof(Class)?type:nullptr;
}
void *klass(const char *space,const char *name) {
    const size_t n=strlen(space);
    for(const Class &type:table::classes) {
        const char *full=type.type.name;
        if(n && (strncmp(full,space,n) || full[n]!='.'))continue;
        if(!strcmp(full+(n?n+1:0),name))return const_cast<Class *>(&type);
    }
    return nullptr;
}
bool method(Method *out,void *owner,const char *name,bool is_static,const char *result,
            int count,const char *const *types=nullptr) {
    char parameters[256]="";
    size_t used=0;
    for(int i=0;i<count;i++) {
        const int n=snprintf(parameters+used,sizeof(parameters)-used,i?",%s":"%s",types[i]);
        if(n<0 || size_t(n)>=sizeof(parameters)-used)return false;
        used+=size_t(n);
    }
    for(const Binding &call:table::bindings) {
        if(call.owner!=owner || call.is_static!=is_static || strcmp(call.name,name) ||
           strcmp(call.result,result) || strcmp(call.parameters,parameters))continue;
        if(memcmp(native<const void *>(call.address),call.head,sizeof(call.head))) {
            __android_log_print(ANDROID_LOG_ERROR,"SIFAS-MV","%s.%s is not the pinned code",call.owner->type.name,name);
            return false;
        }
        *out={&call,owner,is_static};
        return true;
    }
    return false;
}
// List<CommandBuffer> is the one class D88 takes from an object. Its owner is the
// runtime class pointer; the offsets are proven with the binding table.
bool field(Field *out,void *owner,const char *name,const char *type,size_t bytes) {
    if(!owner)return false;
    if(!known(owner)) {
        if(strcmp(name,"_items") && strcmp(name,"_size"))return false;
        *out={name[1]=='i'?table::list_items_offset:table::list_size_offset,owner,bytes};
        return true;
    }
    for(const Member &member:table::fields) {
        if(member.owner!=owner || strcmp(member.name,name) || (type && strcmp(member.type,type)))continue;
        *out={member.offset,owner,bytes};
        return member.size==bytes;
    }
    return false;
}

void *type_object(const Class *type) { return type?managed_type(&type->type):nullptr; }
// Class pointers live as long as the process, so one answer per pair is final.
bool instance(void *object,const Class *type) {
    static struct { void *klass; const Class *type; bool yes; } seen[1024];
    if(!object || !type)return false;
    void *klass=load<void *>(object,0);
    auto &slot=seen[((reinterpret_cast<uintptr_t>(klass)>>5)^(reinterpret_cast<uintptr_t>(type)>>3))&1023];
    if(slot.klass!=klass || slot.type!=type)slot={klass,type,static_instance(object,&type->type)};
    return slot.yes;
}
bool field_object(void *object,const Field &member) {
    if(!object || !member.owner)return false;
    const Class *type=known(member.owner);
    return type?instance(object,type):load<void *>(object,0)==member.owner;
}

struct Result { bool ok; void *value; };
bool callable(const Method &method,void *self) {
    return method.info && (method.is_static || instance(self,static_cast<const Class *>(method.owner)));
}
void failed(const Method &method) {
    if(!managed_failure[0])snprintf(managed_failure,sizeof(managed_failure),"%s: managed exception",method.info->name);
    static bool said[sizeof(table::bindings)/sizeof(Binding)];
    bool &once=said[method.info-table::bindings];
    if(once)return;
    once=true;
    __android_log_print(ANDROID_LOG_ERROR,"SIFAS-MV","%s.%s: managed exception",method.info->owner->type.name,method.info->name);
}
Result invoke(const Method &method,void *self,void **args=nullptr) {
    void *result=nullptr;
    try {
        if(!callable(method,self) || (method.info->size && !method.info->reference))return {false,nullptr};
        method.info->call(self,args,&result);
        return {true,result};
    } catch(...) { failed(method); }
    return {false,nullptr};
}
bool invoke_void(const Method &method,void *self,void **args=nullptr) {
    Result r=invoke(method,self,args); return r.ok && !r.value;
}
template<class T>bool value(const Method &method,void *self,T *out,void **args=nullptr) {
    try {
        if(!callable(method,self) || method.info->reference || method.info->size!=sizeof(T))return false;
        T result;
        method.info->call(self,args,&result);
        memcpy(static_cast<void *>(out),&result,sizeof(T));
        return true;
    } catch(...) { failed(method); }
    return false;
}
void *reference(const Method &method,void *self,void **args=nullptr) {
    Result r=invoke(method,self,args); return r.ok?r.value:nullptr;
}

// il2cpp_string_new, il2cpp_object_new and il2cpp_array_new have managed doors:
// Marshal.PtrToStringAnsi is a jump to the internal call that makes a string from
// UTF-8, GetUninitializedObject allocates without a constructor, and
// Array.CreateInstance returns the ordinary zero-based one-dimensional array.
struct Doors { Method text,object,array,type_of; bool tried,ready; } doors;
bool open_doors() {
    if(doors.tried)return doors.ready;
    doors.tried=true;
    const char *pointer[]={"System.IntPtr"},*type[]={"System.Type"},*sized[]={"System.Type","System.Int32"};
    return doors.ready=
        method(&doors.text,klass("System.Runtime.InteropServices","Marshal"),"PtrToStringAnsi",true,"System.String",1,pointer) &&
        method(&doors.object,klass("System.Runtime.Serialization","FormatterServices"),"GetUninitializedObject",true,"System.Object",1,type) &&
        method(&doors.array,klass("System","Array"),"CreateInstance",true,"System.Array",2,sized) &&
        method(&doors.type_of,klass("System","Object"),"GetType",false,"System.Type",0);
}
void *string_new(const char *text) {
    void *args[]={&text};
    return text?reference(doors.text,nullptr,args):nullptr;
}
void *object_new(void *owner) {
    void *args[]={type_object(known(owner))};
    return args[0]?reference(doors.object,nullptr,args):nullptr;
}
void *new_array(void *owner,uintptr_t count) {
    int32_t n=int32_t(count);
    void *args[]={type_object(known(owner)),&n};
    return args[0] && count<=0x7fffffff?reference(doors.array,nullptr,args):nullptr;
}
// Compared for equality only: a class of the table when the object is exactly of
// that class, else the runtime class pointer itself.
void *object_get_class(void *object) {
    static struct { void *klass,*token; } seen[256];
    if(!object)return nullptr;
    void *klass=load<void *>(object,0);
    auto &slot=seen[(reinterpret_cast<uintptr_t>(klass)>>5)&255];
    if(slot.klass==klass)return slot.token;
    void *type=reference(doors.type_of,object),*token=klass;
    if(!type)return klass;
    for(const Class &candidate:table::classes)
        if(type_object(&candidate)==type)token=const_cast<Class *>(&candidate);
    slot={klass,token};
    return token;
}
int32_t class_value_size(void *owner,uint32_t *alignment) {
    const Class *type=known(owner);
    if(alignment)*alignment=0;
    return type?type->size:0;
}
struct Engine {
    static uint32_t gchandle_new(void *object,uint8_t pinned) { return outer_engine.gchandle_new(object,pinned); }
    static void *gchandle_get_target(uint32_t handle) { return outer_engine.gchandle_get_target(handle); }
    static void gchandle_free(uint32_t handle) { outer_engine.gchandle_free(handle); }
    static int32_t string_length(void *string) { return outer_engine.string_length(string); }
    static const uint16_t *string_chars(void *string) { return outer_engine.string_chars(string); }
    static uintptr_t array_length(void *array) { return array?load<uintptr_t>(array,24):0; }
    static const void *class_get_type(void *owner) { return owner; }
    static void *type_get_object(const void *type) { return type_object(known(type)); }
    void *(*string_new)(const char *),*(*object_new)(void *),*(*new_array)(void *,uintptr_t);
    void *(*object_get_class)(void *);
    int32_t (*class_value_size)(void *,uint32_t *);
} e={string_new,object_new,new_array,object_get_class,class_value_size};
