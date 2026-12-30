#pragma once
#import <WebKit/WebKit.h>

// WebKit before iOS 14.5 has no WKDownload and ignores a link's download
// attribute, so the account export of the web pages ended nowhere. There the
// page hands the file over in pieces; each one waits for the native reply.
static NSString *ELPageDownloadScript(void) {
    return @R"JS((()=>{
const files=new Map(),create=URL.createObjectURL,revoke=URL.revokeObjectURL,piece=786432;
URL.createObjectURL=file=>{const url=create.call(URL,file);if(file instanceof Blob)files.set(url,file);return url};
URL.revokeObjectURL=url=>{files.delete(url);revoke.call(URL,url)};
const read=part=>new Promise((resolve,reject)=>{
  const reader=new FileReader();
  reader.onload=()=>resolve(reader.result.slice(reader.result.indexOf(',')+1));
  reader.onerror=()=>reject(reader.error);
  reader.readAsDataURL(part);
});
const save=async(file,name)=>{
  const native=window.ElichikaIOS,download=await native.request('downloadStart',{name,size:file.size});
  try{
    for(let offset=0;offset<file.size;offset+=piece)
      await native.request('downloadData',{download,data:await read(file.slice(offset,offset+piece))});
  }finally{await native.request('downloadEnd',{download})}
};
document.addEventListener('click',event=>{
  const link=event.target instanceof Element&&event.target.closest('a[download]'),file=link&&files.get(link.href);
  if(!file)return;
  event.preventDefault();
  save(file,link.download).catch(error=>alert(error.message||error));
},true);
})();)JS";
}

@interface ELPageDownload : NSObject
@property(nonatomic,strong) NSURL *file;
@property(nonatomic,strong) NSFileHandle *handle;
@property(nonatomic,weak) WKWebView *web;
@property(nonatomic,copy) NSString *document;
@property(nonatomic,assign) unsigned long long size,received;
@end
@implementation ELPageDownload
- (BOOL)append:(NSString *)text error:(NSError **)error {
    NSData *data=[text isKindOfClass:NSString.class] ? [[NSData alloc] initWithBase64EncodedString:text options:0] : nil;
    if (!data.length || data.length>_size-_received) return NO;
    if (![_handle writeData:data error:error]) return NO;
    _received+=data.length; return YES;
}
// The finished file, or nil after an incomplete transfer, whose file is removed.
- (NSURL *)close {
    const BOOL complete=[_handle closeAndReturnError:NULL] && _received==_size;
    if (!complete) [NSFileManager.defaultManager removeItemAtURL:_file error:NULL];
    return complete ? _file : nil;
}
@end
