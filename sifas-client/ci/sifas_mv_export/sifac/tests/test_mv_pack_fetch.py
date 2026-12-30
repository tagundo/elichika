"""Loopback integration test of the real MV pack worker. Uses only synthetic data."""
import http.server
import pathlib
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / 'render'
DRIVER = r"""
#include "mv_pack_fetch.h"
#include <cassert>
#include <fstream>
#include <string>
#include <filesystem>

static mv_packs::Service service;
static void wait(){
    for(int i=0;i<5000&&service.worker.busy.load();i++)usleep(2000);
    assert(!service.worker.busy.load());
}
int main(int argc, char **argv){
    assert(argc==2);
    const char *server=argv[1];
    auto &b=service.pending;
    std::string prefix=std::filesystem::current_path().string()+"/packs/";
    auto add=[&](const char *name,bool music=false) {
        return b.add(name,(prefix+name).c_str(),65536,music);
    };
    mv_packs::Endpoint dest{};
    assert(!dest.parse("http://127.0.0.1:0"));
    assert(!dest.parse("http://127.0.0.1:80\r\nX: hack"));
    assert(!dest.parse("http://user@localhost:8080"));
    assert(dest.parse("http://[::1]:8080/")&&std::string(dest.host)=="::1");
    assert(!add("../outside")&&!add("file?q")&&!add(".hidden")&&!add("bad\r\n"));
    assert(!b.add("different","/test/wrong",7,false));
    assert(add("whole")&&add("whole")&&b.count==1);
    assert(!b.add("whole",(prefix+"whole").c_str(),7,false));
    assert(add("mapped",true)&&add("unmapped",true)&&add("stream"));
    assert(service.update(0,server)==mv_packs::receiving);
    wait();
    assert(service.worker.writes==4);
    for(int i=0;i<b.count;++i){
        std::ifstream f(b.packs[i].path);
        std::string s((std::istreambuf_iterator<char>(f)),{});
        assert(s==std::string(65536,'x'));
    }
    assert(service.update(4,server)==mv_packs::receiving);
    wait();
    assert(service.worker.writes==4);
    service.reset();
    std::ofstream(prefix+"short")<<"original";
    assert(symlink((prefix+"whole").c_str(),(prefix+"link").c_str())==0);
    for(auto k:{"short","redirect","large","missing","encoded","wrong","link","reset"}) assert(add(k));
    for(int i=0;i<3;i++){
        assert(service.update(30*i,server)==mv_packs::receiving);
        wait();
    }
    assert(service.update(100,server)==mv_packs::failed);
    assert(service.worker.writes==4);
    std::string t;
    std::ifstream(prefix+"short")>>t;assert(t=="original");
    assert(std::filesystem::is_symlink(prefix+"link"));
    service.reset();
    assert(add("delay")&&add("stale"));
    service.update(103,server);
    for(int i=0;i<500&&!std::filesystem::exists("delaying");i++)usleep(2000);
    assert(std::filesystem::exists("delaying"));
    service.reset();
    wait();
    assert(service.worker.writes==4);
    assert(add("new")&&service.update(104,server)==mv_packs::receiving);
    wait();
    assert(service.worker.writes==5);
    int files=0;
    for(const auto& f:std::filesystem::directory_iterator(prefix)){
        assert(f.path().filename().string().find(".mv-pack-")==std::string::npos);
        ++files;
    }
    assert(files==7);
}
"""

class DownloadTest(unittest.TestCase):
    def test_worker(self):
        requests = []
        with tempfile.TemporaryDirectory() as temp:
            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self,*args):
                    pass
                def do_GET(self):
                    requests.append(self.path)
                    name=self.path.split('/')[-1]
                    if self.path == '/static/mapped' or name=='missing':
                        self.send_error(404)
                        return
                    if name=='reset':
                        return
                    if name=='delay':
                        pathlib.Path(temp,'delaying').touch()
                        time.sleep(.2)
                    self.send_response(302 if name=='redirect' else 200)
                    if name=='encoded':
                        self.send_header('Content-Encoding','gzip')
                    if name=='redirect':
                        self.send_header('Location','/static/stale')
                    if name not in ('stream','large'):
                        self.send_header('Content-Length','12' if name=='wrong' else '65536')
                    self.end_headers()
                    self.wfile.write(b'x'*{'short':1,'large':65537}.get(name,65536))
            path=pathlib.Path(temp,'probe.cpp')
            path.write_text(DRIVER)
            subprocess.run(['g++','-std=c++17','-pthread','-Wall','-Wextra','-Werror','-I',ROOT,
                            path,'-o','probe'],cwd=temp,check=True)
            with http.server.ThreadingHTTPServer(('127.0.0.1',0), Handler) as httpd:
                threading.Thread(target=httpd.serve_forever,daemon=True).start()
                try:
                    subprocess.run(['./probe',f'http://127.0.0.1:{httpd.server_port}'],
                                   cwd=temp,check=True,timeout=15)
                finally:
                    httpd.shutdown()
            self.assertEqual(requests.count('/static/whole'),1)
            self.assertEqual(requests.count('/static/missing'),3)
            self.assertIn('/static_map/mapped',requests)
            self.assertNotIn('/static/stale',requests)

if __name__ == '__main__':
    unittest.main()
