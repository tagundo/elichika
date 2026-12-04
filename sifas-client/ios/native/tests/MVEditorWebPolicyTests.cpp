#include "../SIFASMVEditorWebPolicy.hpp"

#include <cassert>
#include <string_view>

int main() {
    using sifas::mvEditorWeb::editorPort;
    using sifas::mvEditorWeb::permitsDocument;
    using sifas::mvEditorWeb::permitsPairCode;
    constexpr std::string_view copied = "http://127.0.0.1:51684/mv-studio?embedded=1&lang=ko#mv";

    assert(editorPort(copied, true) == 51684);
    assert(!editorPort(copied));
    assert(editorPort("http://127.0.0.1:65535/mv-studio?embedded=1&lang=ja") == 65535);
    assert(permitsDocument(copied, 51684));
    assert(permitsDocument("http://127.0.0.1:51684/mv-studio?embedded=1&lang=ko#timeline", 51684));
    assert(!permitsDocument(copied, 51685));
    assert(!permitsDocument(copied, 0));
    assert(!permitsDocument("http://127.0.0.1:51684/", 51684));
    assert(!permitsDocument("http://127.0.0.1:51684/mv-studio/extra?embedded=1&lang=ko", 51684));
    assert(!permitsDocument("http://127.0.0.1:51684/%6dv-studio?embedded=1&lang=ko", 51684));
    assert(!permitsDocument("http://127.0.0.1:51684/mv-studio?embedded=1&lang=ko&token=example", 51684));
    assert(!permitsDocument("http://127.0.0.1:51684/mv-studio?embedded=1&lang=fr", 51684));
    assert(!permitsDocument("https://127.0.0.1:51684/mv-studio?embedded=1&lang=ko", 51684));
    assert(!permitsDocument("http://localhost:51684/mv-studio?embedded=1&lang=ko", 51684));
    assert(!permitsDocument("http://127.0.0.1.example:51684/mv-studio?embedded=1&lang=ko", 51684));
    assert(!permitsDocument("http://127.0.0.1:51684@remote.test/mv-studio?embedded=1&lang=ko", 51684));
    assert(!editorPort("http://127.0.0.1:05684/mv-studio?embedded=1&lang=en"));
    assert(!editorPort("http://127.0.0.1:65536/mv-studio?embedded=1&lang=en"));
    assert(!editorPort("http://127.0.0.1:1023/mv-studio?embedded=1&lang=en"));
    assert(!permitsDocument("http://127.0.0.1:51684/mv-studio?embedded=1&lang=ko#has space",51684));
    assert(permitsPairCode("0123456789abcdABCD_-wx"));
    assert(!permitsPairCode("0123456789abcdABCD_-w"));
    assert(!permitsPairCode("0123456789abcdABCD_+wx"));
    assert(!permitsPairCode("0123456789abcdABCD_-w\n"));
}
