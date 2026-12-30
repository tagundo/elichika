"""The page side of downloads in WebKit before iOS 14.5, run in Node with a stand-in document."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = r'''
const listeners=[],requests=[];
globalThis.Element=class{closest(){return this.link}};
globalThis.document={addEventListener:(name,call,capture)=>{if(name==='click'&&capture)listeners.push(call)}};
globalThis.alert=text=>requests.push(['alert',text]);
globalThis.FileReader=class{
  readAsDataURL(part){part.arrayBuffer().then(value=>{
    this.result='data:application/octet-stream;base64,'+Buffer.from(value).toString('base64');this.onload()})}
};
let refuse=false,waiting=0;
globalThis.window={ElichikaIOS:{request:async(action,options)=>{
  if(waiting++)throw Error('a piece was sent before the last reply');
  await new Promise(done=>setTimeout(done,2));waiting--;
  requests.push([action,options]);
  if(refuse&&action!=='downloadStart')throw Error('full');
  return action==='downloadStart'?'one':true;
}}};
const click=(href,download)=>{
  const target=new Element();target.link=download===undefined?null:{href,download};
  let prevented=false;listeners.forEach(call=>call({target,preventDefault:()=>{prevented=true}}));return prevented;
};
const settle=async count=>{while(requests.length<count)await new Promise(done=>setTimeout(done,5))};
const assert=require('node:assert');
(async()=>{
  const bytes=Buffer.alloc(786432*2+5,7).map((_,index)=>index*31),url=URL.createObjectURL(new Blob([bytes]));
  assert(click(url,'backup_1.db'));
  URL.revokeObjectURL(url);           // the page does this 100 ms after the click
  await settle(5);
  assert.deepStrictEqual(requests.map(row=>row[0]),['downloadStart','downloadData','downloadData','downloadData','downloadEnd']);
  assert.deepStrictEqual(requests[0][1],{name:'backup_1.db',size:bytes.length});
  assert(Buffer.concat(requests.slice(1,4).map(row=>Buffer.from(row[1].data,'base64'))).equals(bytes));
  assert(requests.slice(1).every(row=>row[1].download==='one'));
  assert(!click(url,'backup_1.db'));  // a revoked URL is no longer known
  assert(!click('http://127.0.0.1:8080/webui/user','x')); assert(!click(url));
  requests.length=0; refuse=true;
  assert(click(URL.createObjectURL(new Blob(['abc'])),'login_1.json'));
  await settle(4);
  assert.deepStrictEqual(requests.map(row=>row[0]),['downloadStart','downloadData','downloadEnd','alert']);
  console.log('passed');
})().catch(error=>{console.error(error);process.exit(1)});
'''


class PageDownloadTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is not installed')
    def test_file_arrives_complete_and_one_piece_at_a_time(self):
        source = (ROOT / 'ios/native/ElichikaPageDownload.hpp').read_text()
        script = re.search(r'@R"JS\((.*?)\)JS"', source, re.S)[1]
        result = subprocess.run(['node', '-e', HARNESS.replace("const click=", script + "\nconst click=", 1)],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual((result.stdout.strip(), result.returncode), ('passed', 0), result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is not installed')
    def test_the_account_pages_download_through_a_named_blob_link(self):
        source = (ROOT / 'ios/native/ElichikaPageDownload.hpp').read_text()
        script = re.search(r'@R"JS\((.*?)\)JS"', source, re.S)[1]
        setup = HARNESS.split('const click=')[0]
        account = r'''
const assert=require('node:assert/strict');
const data=Buffer.from([0,255,1,128,2,3]);
window.URL=URL;window.location={search:''};window.navigator={};
document.body={appendChild:a=>a.attached=true, dataset:{saveError:'error'}};
document.createElement=name=>{
  assert.equal(name,'a');
  return {download:'',remove(){this.attached=false},click(){
    assert(this.attached);
    const target=new Element();target.link=this;
    let captured=false;
    listeners.forEach(fn=>fn({target,preventDefault:()=>captured=true}));
    assert(captured);
  }};
};
globalThis.sessionStorage={getItem:key=>key==='user_id'?'7':'fixture'};
document.getElementsByTagName=()=>[];
let xhr,filename;
globalThis.XMLHttpRequest=class{
  constructor(){xhr=this}
  open(method){assert.equal(method,'POST')}
  send(){this.readyState=4;this.status=200;this.response=data}
  getResponseHeader(key){
    return key==='Content-Disposition'?'attachment; filename='+filename:'application/octet-stream';
  }
};
const delay=globalThis.setTimeout;
globalThis.setTimeout=(fn,ms,...args)=>delay(fn,ms>50?10:ms,...args);
(async()=>{
  for (const [action,file] of [['export_db','backup_7.db'],['export_json','login_7.json']]){
    filename=file;requests.length=0;
    let callbacks=0;
    submit_form(null,action,true,()=>callbacks++);
    assert.equal(xhr.responseType,'arraybuffer');
    xhr.onreadystatechange();
    for(let i=0;i<250&&requests.length<3;++i)await new Promise(done=>delay(done,4));
    assert.equal(callbacks,1);
    assert.deepEqual(requests.map(row=>row[0]),['downloadStart','downloadData','downloadEnd']);
    assert.deepEqual(requests[0][1],{name:file,size:data.length});
    assert(Buffer.from(requests[1][1].data,'base64').equals(data));
  }
  console.log('passed');
})().catch(error=>{console.error(error);process.exitCode=1});
'''
        for page in ('user/logged_in_user.html', 'admin/logged_in_admin.html'):
            with self.subTest(page=page):
                text = (ROOT / 'webui' / page).read_text()
                scripts = [item for item in re.findall(r'<script>(.*?)</script>', text, re.S)
                           if 'function submit_form(' in item]
                self.assertEqual(len(scripts), 1)
                body = '\n'.join([setup, script, scripts[0], account])
                result = subprocess.run(['node', '-e', body], capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(result.stdout.strip().endswith('passed'), result.stdout)


if __name__ == '__main__':
    unittest.main()
