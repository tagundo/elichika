#pragma once
// Plain http:// downloads for sifac_runtime::sync. The game talks to its server
// over HTTP too, but NSURLSession may refuse that (App Transport Security).
#include "sifac_runtime_sync.h"
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <netdb.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

namespace sifac_runtime {

struct Http : Transport {
    std::string host,port="80",authority,prefix;
    // http://host[:port][/prefix] or http://[IPv6][:port][/prefix]; anything else leaves host empty.
    explicit Http(const std::string &url) {
        const size_t begin=url.find("://");
        if(begin!=4 || strncasecmp(url.c_str(),"http",4))return;
        const size_t end=url.find('/',begin+3);
        authority=url.substr(begin+3,end==std::string::npos?end:end-begin-3);
        if(end!=std::string::npos)prefix=url.substr(end);
        while(!prefix.empty() && prefix.back()=='/')prefix.pop_back();
        const size_t bracket=authority.find(']'),colon=authority.find(':',bracket==std::string::npos?0:bracket);
        host=authority.substr(0,colon);
        if(colon!=std::string::npos)port=authority.substr(colon+1);
        if(bracket!=std::string::npos)host=host.substr(1,bracket-1);
    }
    int get(const char *path,std::string *body,size_t limit) override {
        body->clear();
        return request(path,0,[](int) { return true; },[&](const char *data,size_t size) {
            body->append(data,size);
            return body->size()<=limit;
        });
    }
    int download(const char *path,const std::string &file,uint64_t offset,uint64_t size) override {
        FILE *out=nullptr;
        const int status=request(path,offset,[&](int answer) {
            if(answer!=200 && answer!=206)return false;
            if(answer==200)offset=0;                    // the server starts again
            out=fopen(file.c_str(),offset?"ab":"wb");
            return out!=nullptr;
        },[&](const char *data,size_t count) {
            offset+=count;
            return offset<=size && fwrite(data,1,count,out)==count;
        });
        if(out)fclose(out);
        return status;
    }

    // The standalone game and its server are separate processes. Stage writes
    // are local-only. Never follow redirects or replay a write after a timeout.
    int formation(bool jp,const std::string &json,std::string *body) const {
        body->clear();
        if((host!="127.0.0.1" && host!="::1") || !prefix.empty() ||
           port.empty() || port.size()>5 || port.find_first_not_of("0123456789")!=std::string::npos ||
           std::atoi(port.c_str())<1 || std::atoi(port.c_str())>65535 ||
           authority!=std::string(host=="::1"?"[::1]":"127.0.0.1")+":"+port ||
           json.empty() || json.size()>512)return 0;
        bool overflow=false;
        const int result=request(jp?"/sifac/runtime/jp/formation":"/sifac/runtime/formation",0,
            [](int code){return code==200 || code==409;},
            [&](const char *bytes,size_t count){
                if(count>512-body->size()){overflow=true;return false;}
                body->append(bytes,count);return true;
            },&json);
        if(overflow){body->clear();return -1;}
        return result;
    }

private:
    int open(int timeout) const {
        addrinfo hint{},*list=nullptr;
        hint.ai_socktype=SOCK_STREAM;
        if(host.empty() || getaddrinfo(host.c_str(),port.c_str(),&hint,&list))return -1;
        int result=-1;
        for(const addrinfo *item=list;item && result<0;item=item->ai_next) {
            result=socket(item->ai_family,item->ai_socktype,item->ai_protocol);
            if(result<0)continue;
            const timeval wait{timeout,0};
            setsockopt(result,SOL_SOCKET,SO_RCVTIMEO,&wait,sizeof(wait));
            setsockopt(result,SOL_SOCKET,SO_SNDTIMEO,&wait,sizeof(wait));
#if defined(__APPLE__)
            const int on=1,seconds=timeout;
            setsockopt(result,SOL_SOCKET,SO_NOSIGPIPE,&on,sizeof(on));
            setsockopt(result,IPPROTO_TCP,TCP_CONNECTIONTIMEOUT,&seconds,sizeof(seconds));
#endif
            if(connect(result,item->ai_addr,item->ai_addrlen)) { close(result);result=-1; }
        }
        freeaddrinfo(list);
        return result;
    }
    // Hands the body to `data` while it arrives. Either callback ends the request with false.
    template<class Head,class Data> int request(const char *path,uint64_t offset,Head head,Data data,const std::string *formationBody=nullptr) const {
        const int connection=open(formationBody?5:20);
        if(connection<0)return 0;
        std::string text=(formationBody?"POST ":"GET ")+prefix+path+" HTTP/1.0\r\nHost: "+authority+"\r\n";
        if(offset)text+="Range: bytes="+std::to_string(offset)+"-\r\n";
        if(formationBody){
            text+="Content-Type: application/json\r\nX-Elichika-Formation: 1\r\nConnection: close\r\nContent-Length: ";
            text+=std::to_string(formationBody->size())+"\r\n\r\n"+*formationBody;
        }else text+="\r\n";
#if defined(MSG_NOSIGNAL)
        const int flags=MSG_NOSIGNAL;
#else
        const int flags=0;
#endif
        int status=0;
        std::string reply;
        char block[65536];
        if(send(connection,text.data(),text.size(),flags)==ssize_t(text.size()))for(;;) {
            const ssize_t count=recv(connection,block,sizeof(block),0);
            if(count<0 && errno==EINTR)continue;
            if(count<=0)break;
            if(status) { if(!data(block,size_t(count)))break;continue; }
            reply.append(block,size_t(count));
            const size_t end=reply.find("\r\n\r\n");
            if(end==std::string::npos) { if(reply.size()>65536)break;continue; }
            const size_t code=reply.find(' ');
            if(reply.compare(0,5,"HTTP/") || code>end || !(status=atoi(reply.c_str()+code)))break;
            if(!head(status) || !data(reply.data()+end+4,reply.size()-end-4))break;
        }
        close(connection);
        return status;
    }
};

}
