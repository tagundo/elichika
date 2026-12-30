#pragma once
// The il2cpp functions D88 looks up in libil2cpp.so, answered by fake_unity.h and
// the pinned metadata. It sees the same classes, methods and fields as the iOS
// tables, so both renderers can run on two copies of one scene.
// Include after render_test.cpp.
namespace il2cpp {
using unity::Klass;
struct Param { const char *type; };
struct Info { const Binding *binding;size_t index;std::vector<Param> params; };

inline const Klass *class_of(std::string name) {     // List`1<X> of the metadata is List`1[X] here
    if(name.find('`')!=std::string::npos)for(char &c:name)c=c=='<'?'[':c=='>'?']':c;
    return unity::klass(name);
}
inline const char *intern(const std::string &name) { static std::set<std::string> all;return all.insert(name).first->c_str(); }
inline const std::vector<Info> &methods() {
    static const std::vector<Info> all=[] {
        std::vector<Info> list;
        for(size_t i=0;i<calls_size;i++) {
            Info info{&table::bindings[i],i,{}};
            std::stringstream types(table::bindings[i].parameters);std::string part;
            while(std::getline(types,part,','))info.params.push_back({intern(part)});
            list.push_back(info);
        }
        return list;
    }();
    return all;
}
inline const Info &info(const void *method) { return *static_cast<const Info *>(method); }
inline size_t value_size(const std::string &type) {
    switch(kind_of(type)) {
        case 'b':return 1;case 'i':case 'f':return 4;case 'n':case 'd':case '2':return 8;
        case '3':return 12;case '4':return 16;case 'm':return 64;case 'r':return 40;
    }
    return type=="System.Byte"?1:8;
}
std::vector<std::pair<int,std::string>> log;         // what D88 printed

const void *domain[1]={"il2cpp"};
void *domain_get() { return domain; }
const void **domain_get_assemblies(void *,size_t *count) { *count=1;return domain; }
void *assembly_get_image(const void *assembly) { return const_cast<void *>(assembly); }
void *class_from_name(void *,const char *space,const char *name) {
    const std::string full=std::string(space)+"."+name;
    for(auto &c:table::classes)if(full==c.type.name)return const_cast<Klass *>(unity::klass(full));
    return nullptr;
}
const void *class_get_methods(void *owner,void **iterator) {
    auto &all=methods();
    for(size_t i=reinterpret_cast<size_t>(*iterator);i<all.size();i++)
        if(static_cast<Klass *>(owner)->name==all[i].binding->owner->type.name) { *iterator=reinterpret_cast<void *>(i+1);return &all[i]; }
    return nullptr;
}
const char *method_get_name(const void *m) { return info(m).binding->name; }
uint32_t method_get_param_count(const void *m) { return uint32_t(info(m).params.size()); }
const void *method_get_param(const void *m,uint32_t i) { return info(m).params.at(i).type; }
const void *method_get_return_type(const void *m) { return intern(info(m).binding->result); }
uint32_t method_get_flags(const void *m,uint32_t *) { return info(m).binding->is_static?0x10:0; }
void *method_get_class(const void *m) { return const_cast<Klass *>(unity::klass(info(m).binding->owner->type.name)); }
char *type_get_name(const void *type) { return strdup(static_cast<const char *>(type)); }
void *class_from_type(const void *type) { return const_cast<Klass *>(class_of(static_cast<const char *>(type))); }
void *class_get_nested_types(void *owner,void **iterator) {
    const std::string outer=static_cast<Klass *>(owner)->name+"/";
    constexpr size_t all=sizeof(table::classes)/sizeof(Class);
    for(size_t i=reinterpret_cast<size_t>(*iterator);i<all;i++) {
        const std::string name=table::classes[i].type.name;
        if(name.compare(0,outer.size(),outer))continue;
        *iterator=reinterpret_cast<void *>(i+1);return const_cast<Klass *>(unity::klass(name));
    }
    return nullptr;
}
const char *class_get_name(void *k) { const std::string &name=static_cast<Klass *>(k)->name;return intern(name.substr(name.find_last_of("./")+1)); }
const void *class_get_type(void *k) { return intern(static_cast<Klass *>(k)->name); }
void *type_get_object(const void *type) { return unity::world->typeOf(class_of(static_cast<const char *>(type))); }
void *object_get_class(void *object) { return *static_cast<void **>(object); }
void *class_get_parent(void *k) { return const_cast<Klass *>(static_cast<Klass *>(k)->base); }
unsigned char class_is_assignable_from(void *to,void *from) {
    for(auto *k=static_cast<const Klass *>(from);k;k=k->base)if(k==to)return 1;
    return 0;
}
void *object_unbox(void *object) { return static_cast<char *>(object)+16; }
void *object_new(void *k) {
    void *type=unity::world->typeOf(static_cast<Klass *>(k)),*slots[]={&type},*out=nullptr;
    unity::handlers().at("System.Runtime.Serialization.FormatterServices.GetUninitializedObject(System.Type)").run({"","",nullptr,slots,&out});
    return out;
}
uint32_t class_instance_size(void *) { return 4096; }
int32_t class_value_size(void *k,uint32_t *) { return int32_t(value_size(static_cast<Klass *>(k)->name)); }
void *class_get_field_from_name(void *k,const char *name) {
    static const Member list[]={{nullptr,"_items",nullptr,table::list_items_offset,8},{nullptr,"_size","System.Int32",table::list_size_offset,4}};
    const std::string &owner=static_cast<Klass *>(k)->name;
    if(owner.find("List`1")!=std::string::npos)for(auto &f:list)if(!strcmp(f.name,name))return const_cast<Member *>(&f);
    for(auto &f:table::fields)if(owner==f.owner->type.name && !strcmp(f.name,name))return const_cast<Member *>(&f);
    return nullptr;
}
size_t field_get_offset(void *f) { return static_cast<Member *>(f)->offset; }
const void *field_get_type(void *f) { return intern(static_cast<Member *>(f)->type); }
uint32_t field_get_flags(void *) { return 0; }
uint32_t gchandle_new(void *object,unsigned char) { return sifacRender::e.gchandle_new(object,0); }
void *gchandle_get_target(uint32_t handle) { return sifacRender::e.gchandle_get_target(handle); }
void gchandle_free(uint32_t handle) { sifacRender::e.gchandle_free(handle); }
void *array_new(void *k,uintptr_t count) { return unity::world->array(static_cast<Klass *>(k)->name,count); }
uintptr_t array_length(void *array) { return load<uint64_t>(array,24); }
void *thread_current() { return domain; }
int32_t string_length(void *s) { return sifacRender::e.string_length(s); }
const uint16_t *string_chars(void *s) { return sifacRender::e.string_chars(s); }
void *string_new(const char *text) { return unity::world->string(text); }
unsigned char type_is_byref(const void *) { return 0; }
void format_exception(void *,char *out,int32_t size) { snprintf(out,size_t(size),"managed exception"); }

void *runtime_invoke(const void *method,void *self,void **args,void **exception) {
    static std::vector<const unity::Handler *> found(calls_size);
    const Info &m=info(method);const Binding &b=*m.binding;
    if(!found[m.index]) {
        auto at=unity::handlers().find(key(b));
        static const unity::Handler link{false,unity::link};
        found[m.index]=at!=unity::handlers().end()?&at->second:&link;
    }
    // By value here means a pointer to the value; the engine side wants a slot for everything.
    void *slots[8];CHECK(m.params.size()<=8);
    for(size_t i=0;i<m.params.size();i++)slots[i]=kind_of(m.params[i].type)=='p'?static_cast<void *>(&args[i]):args[i];
    alignas(16) char out[64]{};
    try { found[m.index]->run({b.owner->type.name,b.name,self,slots,out}); }
    catch(unity::ManagedException &) { *exception=domain;return nullptr; }
    const char kind=kind_of(b.result);
    if(kind=='v')return nullptr;
    if(kind=='p')return *reinterpret_cast<void **>(out);
    void *boxed=unity::world->blob(unity::klass(b.result),16+value_size(b.result));
    std::memcpy(static_cast<char *>(boxed)+16,out,value_size(b.result));
    return boxed;
}
void write_log(int level,const char *line) { log.push_back({level,line});if(echo)printf("  D88 %d %s\n",level,line); }

void *symbol(const char *name) {
    static const std::map<std::string,void *> all={
#define F(n) {"il2cpp_" #n,reinterpret_cast<void *>(n)}
        F(domain_get),F(domain_get_assemblies),F(assembly_get_image),F(class_from_name),F(class_get_methods),F(method_get_name),
        F(method_get_param_count),F(method_get_param),F(method_get_return_type),F(method_get_flags),F(method_get_class),F(runtime_invoke),
        F(type_get_name),F(class_from_type),F(class_get_type),F(type_get_object),F(object_get_class),F(class_get_parent),
        F(class_is_assignable_from),F(object_unbox),F(object_new),F(class_instance_size),F(class_value_size),F(class_get_field_from_name),
        F(class_get_nested_types),F(class_get_name),F(field_get_offset),F(field_get_type),F(field_get_flags),F(gchandle_new),F(gchandle_get_target),F(gchandle_free),F(array_new),
        F(array_length),F(thread_current),F(string_length),F(string_chars),F(string_new),F(type_is_byref),F(format_exception),
#undef F
        {"il2cpp_free",reinterpret_cast<void *>(std::free)},{"log",reinterpret_cast<void *>(write_log)}};
    auto at=all.find(name);return at==all.end()?nullptr:at->second;
}
}
