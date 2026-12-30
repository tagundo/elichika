#pragma once
// One worker thread per native preview, never the Unity/UI thread. The game
// adapter owns marshalling to the game thread, target checks and rollback.
// No management cookies, pairing URL, disk file or global preview state.
#include <array>
#include <atomic>
#include <mutex>
#include <condition_variable>
#include <chrono>
#include <cerrno>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include <sys/socket.h>
#include <netinet/in.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <CommonCrypto/CommonDigest.h>
#include <CommonCrypto/CommonHMAC.h>
#include <stdlib.h>
#elif defined(ELICHIKA_COSTUME_HOST_TEST)
#include <openssl/hmac.h>
#include <openssl/rand.h>
#include <openssl/sha.h>
#else
#error The Apple preview receiver requires CommonCrypto.
#endif

namespace elichika::costume {
using Key=std::array<unsigned char,32>;
enum class Result:unsigned char {
    shown='S', ready='A', bundleRejected='B', modelRejected='M', reloadFailed='F', unsupported='U'
};
struct Adapter {
    // Always check the current profile and foreground game before applying.
    virtual bool authorized() noexcept=0;
    // The data belongs to this invocation. An adapter retaining it must copy.
    virtual Result apply(uint32_t suit,uint32_t member,const std::string &path,
                         const std::vector<unsigned char> &data) noexcept=0;
    virtual bool restore() noexcept=0;
    virtual ~Adapter()=default;
};
namespace detail {
struct Socket {
    int fd;
    ~Socket() { if(fd>=0)::close(fd); }
    bool read(void *ptr,size_t size) const {
        auto *p=static_cast<unsigned char *>(ptr);
        while(size) {
            auto n=::recv(fd,p,size,0);
            if(n<0 && errno==EINTR)continue;
            if(n<=0)return false;
            p+=n;size-=size_t(n);
        }
        return true;
    }
    bool write(const void *ptr,size_t size) const {
        auto *p=static_cast<const unsigned char *>(ptr);
        while(size) {
#if defined(__APPLE__)
            auto n=::send(fd,p,size,0);
#else
            auto n=::send(fd,p,size,MSG_NOSIGNAL);
#endif
            if(n<0 && errno==EINTR)continue;
            if(n<=0)return false;
            p+=n;size-=size_t(n);
        }
        return true;
    }
};
inline uint64_t number(const unsigned char *p,unsigned n) {
    uint64_t v=0;
    for(unsigned i=0;i<n;++i)v=(v<<8)|p[i];
    return v;
}
inline bool equal(const unsigned char *a,const unsigned char *b) {
    volatile unsigned diff=0;
    for(unsigned i=0;i<32;++i)diff=diff|(a[i]^b[i]);
    return diff==0;
}
inline bool authenticate(const Socket &s,const Key &key) {
    unsigned char msg[70]={},answer[64],host[32];
    if(!s.read(msg+1,37) || std::memcmp(msg+1,"ELC1",4))return false;
#ifdef SIFAS_MV_JP
    if(msg[5]!='J')return false;
#else
    if(msg[5]!='G')return false;
#endif
#ifdef __APPLE__
    arc4random_buf(answer,32);
#else
    if(RAND_bytes(answer,32)!=1)return false;
#endif
    std::memcpy(msg+38,answer,32);
    for(unsigned char tag:{'C','H'}) {
        msg[0]=tag;
#ifdef __APPLE__
        CCHmac(kCCHmacAlgSHA256,key.data(),key.size(),msg,sizeof(msg),answer+32);
#else
        if(!HMAC(EVP_sha256(),key.data(),32,msg,sizeof(msg),answer+32,nullptr))return false;
#endif
        if(tag=='C' && !s.write(answer,sizeof(answer)))return false;
    }
    return s.read(host,sizeof(host)) && equal(host,answer+32);
}
inline void loop(const Socket &s,Adapter &game) {
    uint64_t last=0;
    unsigned char op;
    while(game.authorized() && s.read(&op,1)) {
        if(op=='W')continue;
        if(op!='P' && op!='R')return;
        unsigned char header[54]={};
        if(!s.read(header,op=='P'?sizeof(header):8))return;
        uint64_t generation=number(header,8);
        if(generation<=last)return;
        last=generation;
        std::string path;
        std::vector<unsigned char> data;
        const uint32_t suit=number(header+8,4),member=number(header+12,4);
        bool valid=false;
        if(op=='P') {
            size_t size=number(header+16,4),length=number(header+20,2);
            if(!suit || !member || suit>INT32_MAX || member>INT32_MAX ||
               !length || length>1024 || !size || size>96*1024*1024)return;
            path.resize(length);
            if(!s.read(path.data(),length) || path.find('\0')!=std::string::npos)return;
            data.resize(size);
            if(!s.read(data.data(),size))return;
            Key digest;
#ifdef __APPLE__
            CC_SHA256(data.data(),CC_LONG(size),digest.data());
#else
            if(!SHA256(data.data(),size,digest.data()))return;
#endif
            valid=equal(digest.data(),header+22);
        }
        unsigned char ack;
        if(!s.write("?",1) || !s.read(&ack,1))return;
        if(ack=='-')continue;
        if(ack!='+' || !game.authorized() || !game.restore())return;
        unsigned char reply='R';
        if(op=='P')reply=valid?static_cast<unsigned char>(game.apply(suit,member,path,data)):'T';
        if(!s.write(&reply,1) || !s.read(&ack,1))return;
        if(ack=='-' && game.restore())continue;
        if(ack!='+' || reply=='U')return;
    }
}
} // namespace detail

// Integrated host passes one end of a private socketpair (ownership moves
// here). PlayCover passes only an ephemeral loopback port. No arbitrary host.
[[gnu::used]] inline void receive(int fd,int port,const Key &key,Adapter &game) noexcept {
    detail::Socket s{fd};
    if(!game.authorized())return;
#ifdef ELICHIKA_UNIFIED_MV_EXPORT
    if(port || fd<0)return;
#else
    if(fd!=-1 || port<1024 || port>65535)return;
    s.fd=::socket(AF_INET,SOCK_STREAM,0);
    if(s.fd<0)return;
    sockaddr_in addr{};
    addr.sin_family=AF_INET;
    addr.sin_port=htons(uint16_t(port));
    addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    if(::connect(s.fd,reinterpret_cast<sockaddr *>(&addr),sizeof(addr)))return;
#endif
    timeval timeout{15,0};
    if(setsockopt(s.fd,SOL_SOCKET,SO_RCVTIMEO,&timeout,sizeof(timeout)) ||
       setsockopt(s.fd,SOL_SOCKET,SO_SNDTIMEO,&timeout,sizeof(timeout)))return;
#ifdef __APPLE__
    int yes=1;
    if(setsockopt(s.fd,SOL_SOCKET,SO_NOSIGPIPE,&yes,sizeof(yes)))return;
#endif
    if(!detail::authenticate(s,key))return;
    try { detail::loop(s,game); } catch(...) {}
    game.restore();
}

// Only the worker waits. Borrow the payload while the worker is in apply();
// frame() copies it to a managed array before releasing the mutex. Never
// retain a worker pointer past a timeout. All Session calls are Unity-only.
template<class Session> class PreviewQueue final:public Adapter {
    enum Command { idle, prepare, loading, undo };
    std::atomic<bool> running{false},allowed{false};
    std::mutex mutex;
    std::condition_variable completed;
    Session session{};
    Command command=idle;
    bool leaving=false;
    char answer=0;
    int suit=0,member=0;
    const char *path=nullptr;
    const std::vector<unsigned char> *bytes=nullptr;

    char submit(Command next,int s=0,int m=0,const char *key=nullptr,
                const std::vector<unsigned char> *payload=nullptr) {
        std::unique_lock<std::mutex> lock(mutex);
        if(!running || leaving || (next==prepare && (!allowed || command!=idle)))return 'U';
        command=next;answer=0;suit=s;member=m;path=key;bytes=payload;
        if(!completed.wait_for(lock,std::chrono::seconds(10),[&]{return answer!=0;})) {
            path=nullptr;bytes=nullptr;
            allowed=false;command=undo;
            return 'U';
        }
        return answer;
    }
public:
    bool begin() {
        std::lock_guard<std::mutex> lock(mutex);
        if(running || session.phase!=Session::empty)return false;
        leaving=false;allowed=true;running=true;
        return true;
    }
    bool pending() const {return running.load();}
    bool authorized() noexcept override {return allowed.load();}
    Result apply(uint32_t s,uint32_t m,const std::string &key,
                 const std::vector<unsigned char> &payload) noexcept override {
        return static_cast<Result>(submit(prepare,s,m,key.c_str(),&payload));
    }
    bool restore() noexcept override {return submit(undo)=='R';}
    void end() {
        std::lock_guard<std::mutex> lock(mutex);
        allowed=false;leaving=true;command=undo;
    }
    void frame(bool foreground,double time) {
        if(!running)return;
        std::unique_lock<std::mutex> lock(mutex,std::try_to_lock);
        if(!lock || !running)return;
        if(!foreground)allowed=false;
        const bool revoke=!allowed && command!=undo;
        char result=0;
        if(command==prepare) {
            result=revoke?'U':session.start(suit,member,path,bytes->data(),bytes->size());
            path=nullptr;bytes=nullptr;
            if(!result)command=loading;
        } else if(command!=idle || session.phase!=Session::empty) {
            result=session.poll(revoke || command==undo,time);
            if(!result)return;
            if(revoke)result='U';
            if(command==idle && result!='S')allowed=false;
        }
        if(command!=idle && result) {
            answer=result;command=idle;
            completed.notify_one();
        }
        if(leaving && session.phase==Session::empty)running=false;
    }
};
} // namespace elichika::costume
