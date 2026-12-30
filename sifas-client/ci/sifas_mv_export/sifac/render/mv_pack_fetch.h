#pragma once
// Called from the formation screen only. The worker owns plain copies,
// never Unity objects or pointers to the current screen.
#include <atomic>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <netdb.h>
#include <pthread.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

namespace mv_packs {
constexpr int receiving=16, failed=32;
struct Pack {
    char name[257],path[4096];
    int bytes;
    bool music;
};
struct Batch {
    Pack packs[32];
    int count;
    void reset(){count=0;}
    bool add(const char *name,const char *path,int bytes,bool music){
        if(!name||!*name||strlen(name)>256||!path||*path!='/'||strlen(path)>=4096||
           bytes<=0||bytes>256*1024*1024||strstr(path,"/../")||strstr(name,"..")||*name=='.')return false;
        if(strspn(name,"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")!=strlen(name))return false;
        if(strcmp(strrchr(path,'/')+1,name))return false;
        for(int i=0;i<count;++i)if(!strcmp(packs[i].path,path))return packs[i].bytes==bytes;
        if(count>=32)return false;
        Pack &p=packs[count++];
        strcpy(p.name,name);strcpy(p.path,path);p.bytes=bytes;p.music=music;
        return true;
    }
};
struct Endpoint {
    char authority[274],host[274],port[6];
    bool parse(const char *url){
        if(!url||strncmp(url,"http://",7))return false;
        url+=7;
        size_t n=strcspn(url,"/");
        if(!n||n>=sizeof authority||(url[n]&&url[n+1]))return false;
        memcpy(authority,url,n);authority[n]=0;
        if(strspn(authority,"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-_:[]")!=n)return false;
        strcpy(host,authority);const char *number="80";
        if(host[0]=='['){
            char *end=strchr(host,']');
            if(!end||(end[1]&&end[1]!=':'))return false;
            if(end[1])number=end+2;
            memmove(host,host+1,size_t(end-host-1));end[-1]=0;
        }else if(char *colon=strchr(host,':')){*colon=0;number=colon+1;}
        if(!host[0]||!*number||strlen(number)>5||strspn(number,"0123456789")!=strlen(number)||
           atoi(number)<1||atoi(number)>65535)return false;
        strcpy(port,number);
        return true;
    }
};
struct File {
    int fd;
    ~File(){if(fd>=0)close(fd);}
};
inline bool complete(const Pack &p){
    struct stat s{};
    return lstat(p.path,&s)==0&&S_ISREG(s.st_mode)&&s.st_size>=p.bytes;
}
// HTTP/1.0 requests a close-delimited reply even on a streaming cache miss.
// Only accept a whole pack of the exact size specified by the game catalog.
struct Worker {
    Endpoint endpoint{};
    Batch batch{};
    std::atomic<unsigned> generation{0};
    std::atomic<bool> busy{false};
    std::atomic<unsigned> writes{0};
    unsigned ticket=0;
    bool current()const{return generation.load()==ticket;}
    int get(int fd,const Pack &p,const char *route,int output){
        char request[768];
        int length=snprintf(request,sizeof request,
            "GET /%s/%s HTTP/1.0\r\nHost: %s\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n",
            route,p.name,endpoint.authority);
        if(length<=0||length>=int(sizeof request))return 0;
        int flags=0;
#ifdef MSG_NOSIGNAL
        flags=MSG_NOSIGNAL;
#endif
        for(int off=0;off<length;){
            ssize_t n=send(fd,request+off,size_t(length-off),flags);
            if(n<0&&errno==EINTR)continue;
            if(n<=0)return 0;
            off+=int(n);
        }
        char header[16384],block[32768];
        size_t used=0;
        int total=0;bool body=false;
        timespec start{};clock_gettime(CLOCK_MONOTONIC,&start);
        while(current()){
            timespec t{};clock_gettime(CLOCK_MONOTONIC,&t);
            if(t.tv_sec-start.tv_sec>300)return 0;
            ssize_t n=recv(fd,block,sizeof block,0);
            if(n<0&&errno==EINTR)continue;
            if(n<=0)return n==0&&body&&total==p.bytes?200:0;
            char *ptr=block;
            while(!body&&n){
                if(!*ptr||used+1>=sizeof header)return 0;
                header[used++]=*ptr++;--n;
                if(used<4||memcmp(header+used-4,"\r\n\r\n",4))continue;
                header[used]=0;
                if(strncmp(header,"HTTP/1.0 ",9)&&strncmp(header,"HTTP/1.1 ",9))return 0;
                if(strncmp(header+9,"200 ",4)){
                    if(!strncmp(header+9,"404 ",4)||!strncmp(header+9,"502 ",4)||
                       !strncmp(header+9,"500 ",4))return 404;
                    return 0;
                }
                char *line=strstr(header,"\r\n")+2;
                while(*line!='\r'){
                    char *end=strstr(line,"\r\n");if(!end)return 0;
                    *end=0;
                    if(!strncasecmp(line,"Transfer-Encoding:",18)||!strncasecmp(line,"Content-Encoding:",17))return 0;
                    if(!strncasecmp(line,"Content-Length:",15)){
                        char *finish=nullptr;
                        long size=strtol(line+15,&finish,10);
                        if(*finish||size!=p.bytes)return 0;
                    }
                    line=end+2;
                }
                body=true;
            }
            if(n>p.bytes-total)return 0;
            while(n>0){
                ssize_t wrote=write(output,ptr,size_t(n));
                if(wrote<0&&errno==EINTR)continue;
                if(wrote<=0)return 0;
                total+=int(wrote);ptr+=wrote;n-=wrote;
            }
        }
        return 0;
    }
    int request(const Pack &p,const char *route,int output){
        addrinfo hints{},*list=nullptr;
        hints.ai_socktype=SOCK_STREAM;hints.ai_flags=AI_NUMERICSERV;
        if(getaddrinfo(endpoint.host,endpoint.port,&hints,&list))return 0;
        int result=0;
        for(auto *a=list;a&&current();a=a->ai_next){
            File sock{socket(a->ai_family,SOCK_STREAM,0)};
            int fd=sock.fd;if(fd<0)continue;
            timeval sendLimit{5,0},recvLimit{30,0};
#ifdef SO_NOSIGPIPE
            int yes=1;if(setsockopt(fd,SOL_SOCKET,SO_NOSIGPIPE,&yes,sizeof yes))continue;
#endif
            if(setsockopt(fd,SOL_SOCKET,SO_SNDTIMEO,&sendLimit,sizeof sendLimit)||
               setsockopt(fd,SOL_SOCKET,SO_RCVTIMEO,&recvLimit,sizeof recvLimit)||
               connect(fd,a->ai_addr,a->ai_addrlen))continue;
            result=get(fd,p,route,output);
            break;
        }
        freeaddrinfo(list);
        return result;
    }
    bool fetch(const Pack &p){
        if(complete(p))return true;
        char temp[4130];
        strcpy(temp,p.path);
        char *leaf=strrchr(temp,'/');
        if(!leaf||leaf==temp)return false;
        *leaf=0;
        if(mkdir(temp,0700)&&errno!=EEXIST)return false;
        struct stat s{};
        if(lstat(temp,&s)||!S_ISDIR(s.st_mode))return false;
        strcpy(leaf,"/.mv-pack-XXXXXX");
        File file{mkstemp(temp)};
        if(file.fd<0)return false;
        int status=request(p,"static",file.fd);
        // Some original song files live inside a metapack. Elichika maps
        // them to the exact slice by pack name. Never write a whole metapack.
        if(status==404&&p.music&&current())status=request(p,"static_map",file.fd);
        bool ok=false;
        if(status==200&&current()&&!fstat(file.fd,&s)&&s.st_size==p.bytes&&fsync(file.fd)==0){
            int rc=lstat(p.path,&s);
            if(rc==0&&S_ISREG(s.st_mode)&&s.st_size>=p.bytes)ok=true;
            else if(((rc!=0&&errno==ENOENT)||(rc==0&&S_ISREG(s.st_mode)))&&current()&&rename(temp,p.path)==0){
                ++writes;return true;
            }
        }
        unlink(temp);
        return ok;
    }
    static void *run(void *arg){
        Worker &w=*static_cast<Worker*>(arg);
        for(int i=0;i<w.batch.count&&w.current();++i)
            w.fetch(w.batch.packs[i]);
        w.busy.store(false);
        return nullptr;
    }
    bool start(const char *base,const Batch &input){
        if(busy.load()||!input.count||!endpoint.parse(base))return false;
        ticket=generation.load();
        batch.count=input.count;
        for(int i=0;i<input.count;i++)batch.packs[i]=input.packs[i];
        busy.store(true);
        pthread_t thread;
        if(pthread_create(&thread,nullptr,run,this)){busy.store(false);return false;}
        pthread_detach(thread);
        return true;
    }
};
// Single producer on the Unity thread. Only the worker writes pack bytes.
// A screen change invalidates outstanding work. Never replay a stale selection.
struct Service {
    Worker worker;
    Batch pending{};
    int attempts=0;
    double retry=0;
    void reset(){++worker.generation;pending.reset();attempts=0;retry=0;}
    int update(double now,const char *base){
        if(worker.busy.load())return receiving;
        if(!pending.count||attempts>=3)return failed;
        if(now>=retry){
            ++attempts;retry=now+(attempts==1?3:10);
            if(!worker.start(base,pending))return failed;
        }
        return receiving;
    }
};
} // namespace mv_packs
