#pragma once
// Copies the server's active sifac-runtime set into the standalone app. The
// network is the caller's: sifac_http.h for http://, NSURLSession for https://.
#include <cstdint>
#include <string>

namespace sifac_runtime {

// sha256 of the index of sifac-runtime.zip (ci/prepare_sifac.py). The evaluator is
// compiled for these files, so a server cannot hand over anything else.
extern const char indexSha256[];

struct Transport {
    virtual ~Transport()=default;
    // GET a small answer. Returns the HTTP status, or 0 without an answer.
    virtual int get(const char *path,std::string *body,size_t limit)=0;
    // GET from byte `offset` and append to `file`, or start it again when the
    // server answers 200. Never writes past `size`. Same return value.
    virtual int download(const char *path,const std::string &file,uint64_t offset,uint64_t size)=0;
};

enum class Outcome {
    None,       // the server has no SIFAC files
    Current,    // this set is already active
    Updated,    // the set was downloaded and is active now
    Failed      // see note; the previous set stays active
};

// Blocks until done, so call it on a background thread. What was downloaded
// before a failure or an app exit is kept and continued by the next call.
// A manual retry checks every cached payload, including same-size damage.
Outcome sync(const std::string &root,Transport &,std::string *note,const char *index=indexSha256,bool full=false);

}
