"use strict";
const assert=require("node:assert/strict");
const {cameraReadTransport}=require("./camera-witness-frida.js");
const tag=0xb400000000000000n, tagOther=0xa500000000000000n;
const camera=0x7110010000n, data=0x7110020000n, another=0x7110030000n;
const rawCamera=tag|camera, rawData=tag|data, rawAnother=tag|another;
const expected=-17;
const byteLength=0x838;
function fixture() {
  const maps=new Map(), requests=[];
  let shorten=null;
  function add(address,length,protection="r--") {
    const region={base:address,size:length,bytes:new ArrayBuffer(length),protection};
    maps.set(address,region);
    return new DataView(region.bytes);
  }
  const base=add(data,byteLength), next=add(another,byteLength), native=add(camera,0x538);
  base.setBigUint64(8,rawCamera,true);next.setBigUint64(8,rawCamera,true);
  base.setUint32(0x7bc,1234,true);next.setUint32(0x7bc,1235,true);
  native.setInt32(8,expected,true);native.setUint8(0x524,1);
  const regionFor=address=>[...maps.values()].find(row=>row.base<=address&&address<row.base+BigInt(row.size));
  function ptr(value) {
    const address=BigInt(value);
    return {toString:()=>value,readVolatile(count) {
      requests.push(["read",address,count]);
      const found=regionFor(address);
      if (!found || found.protection[0]!=="r") throw Error("synthetic unreadable");
      const start=Number(address-found.base);
      return found.bytes.slice(start,start+count-(address===shorten?1:0));
    }};
  }
  const process={findRangeByAddress(pointer) {
    const address=BigInt(pointer.toString());
    requests.push(["map",address]);
    const row=regionFor(address);
    return row?{protection:row.protection,base:ptr("0x"+row.base.toString(16)),size:row.size}:null;
  }};
  const io=cameraReadTransport(process,ptr,{camera:rawCamera,cameraInstanceId:expected});
  return {io,maps,requests,base,next,native,add,shortenAt(at){shorten=at;}};
}
const typed=fixture();
assert.equal(typed.io.copy(rawData+8n,8),null,"no speculative canonical copy");
const holderEvidence=[[rawData+0x7c8n,typed.base,0x7c8],[rawData+0x7d8n,typed.base,0x7d8],
  [rawData+0x830n,typed.base,0x830],[rawCamera+0x530n,typed.native,0x530]];
for (const [at,view,offset] of holderEvidence) {
  assert.equal(typed.io.copy(at,8),null,"holder evidence requires the prepared camera identity");
  view.setBigUint64(offset,rawAnother,true);
}
typed.io.provePreparedCameraData(rawData);
assert.deepEqual([...typed.io.copy(rawCamera+0x524n,1)],[1]);
assert.equal(new DataView(typed.io.copy(rawData+8n,8).buffer).getBigUint64(0,true),rawCamera);
assert.equal(new DataView(typed.io.copy(rawData+0x7bcn,4).buffer).getUint32(0,true),1234);
assert.equal(typed.io.copy(rawData+0x7d0n,8).length,8);
for (const [at] of holderEvidence) {
  assert.equal(new DataView(typed.io.copy(at,8).buffer).getBigUint64(0,true),rawAnother);
  assert.equal(typed.io.copy(at,4),null,"only the complete raw provenance word is exposed");
}
for(const [at,length] of [[rawData+8n,4],[rawData+0x7bcn,8],[rawData+0x123n,1],[rawCamera+9n,4],
  [(tagOther|data)+8n,8],[(tagOther|camera)+0x524n,1],[rawAnother+8n,8]]) {
  assert.equal(typed.io.copy(at,length),null,"field, width or raw pointer is not in scope");
}
typed.io.provePreparedCameraData(rawAnother);
assert.equal(typed.io.copy(rawData+0x830n,8),null,"retiring the camera data identity also retires holder provenance");
assert.equal(typed.io.copy(rawData+8n,8),null,"the previous CameraData proof is retired");
assert.equal(new DataView(typed.io.copy(rawAnother+0x7bcn,4).buffer).getUint32(0,true),1235);
typed.next.setBigUint64(8,camera,true);
assert.throws(()=>typed.io.provePreparedCameraData(rawAnother),/prepared Camera1 object differs/);
assert.equal(typed.io.copy(rawAnother+8n,8),null,"failed proof never grants or keeps scope");
assert.equal(typed.io.copy(rawCamera+8n,4),null);
typed.native.setInt32(8,expected+1,true);
assert.throws(()=>typed.io.provePreparedCameraData(rawData),/prepared Camera1 identity changed/);
assert.equal(typed.io.copy(rawData+8n,8),null);

const absent=fixture();absent.maps.delete(data);
assert.throws(()=>absent.io.provePreparedCameraData(rawData),/camera-data-owner \(no-range, high-byte-set\)/);
const boundary=fixture();boundary.maps.get(data).size=12;
assert.throws(()=>boundary.io.provePreparedCameraData(rawData),/camera-data-owner \(range-end, high-byte-set\)/);
const deny=fixture();
deny.add(rawData,16,"---");
assert.throws(()=>deny.io.provePreparedCameraData(rawData),/camera-data-owner \(not-readable, high-byte-set\)/);
assert(!deny.requests.some(([,at])=>at===data+8n),"a protected raw mapping cannot be bypassed by an alias");
const short=fixture();short.shortenAt(data+8n);
assert.throws(()=>short.io.provePreparedCameraData(rawData),/camera-data-owner \(read-failed, high-byte-set\)/);
console.log("PASS exact tagged CameraData/Camera scope, unchanged raw payload, invalid alias, shape, map, range, permissions, short read, IID, and expired proof controls");
