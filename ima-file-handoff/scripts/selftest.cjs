'use strict';
// Local fake library only. Uses neither an account nor the official SDK.
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const assert=require('node:assert/strict');
const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'ima-sandbox-'));
const rootA=path.join(tmp,'a'),rootB=path.join(tmp,'b');
function build(d){
  process.env.IMA_HANDOFF_HOME=d;
  delete require.cache[require.resolve('./ima.cjs')];
  return require('./ima.cjs');
}
const a=build(rootA), b=build(rootB);
const items=[], pool=new Map();let blob, calls=0, ambiguity=false, modified=false, invisible=false,wrong=false;
const io={
  api:async(op,q)=>{
    switch(op){
      case 'search_knowledge_base':
        return {info_list:ambiguity?[{id:'a',name:'Lab'},{id:'b',name:'Lab'}]:[{id:'a',name:'Lab'}],is_end:true};
      case 'get_knowledge_base':return {infos:{a:{name:modified?'Wrong':'Lab'}}};
      case 'get_knowledge_list':
        if(!q.cursor)return {knowledge_list:[],next_cursor:'next',is_end:false};
        return {knowledge_list:invisible?[]:items,is_end:true};
      case 'check_repeated_names':return {results:q.params.map(x=>({name:x.name,is_repeated:items.some(i=>i.title===x.name)}))};
      case 'create_media':calls++;return {media_id:'m'+calls,cos_credential:{cos_key:'test'}};
      case 'add_knowledge':items.push({title:q.title,media_type:q.media_type,media_id:q.media_id});
        pool.set(q.media_id,blob);return {media_id:q.media_id};
      case 'get_media_info':return {url_info:{url:q.media_id}};
      default:throw new Error('unknown operation');
    }
  },
  get:async address=>wrong?Buffer.from('changed'):pool.get(address.url),
  put:async file=>{blob=fs.readFileSync(file);},
  pre:file=>({pass:true,file_name:path.basename(file),file_ext:'txt',content_type:'text/plain',media_type:13,file_size:fs.statSync(file).size})
};
(async()=>{
  const ca=a.client(io),cb=b.client(io);
  ambiguity=true;await assert.rejects(ca.bind('A','team','Lab'));ambiguity=false;
  await ca.bind('A','team','Lab');await cb.bind('B','team','Lab');
  const cfg=d=>JSON.parse(fs.readFileSync(path.join(d,'binding.json')));
  const A=cfg(rootA), B=cfg(rootB);
  modified=true;await assert.rejects(ca.list(A));modified=false;
  const sample=await a.main(['sample']);
  assert(a.accepts(B,sample.title)&&!a.accepts(A,sample.title));
  invisible=true;await assert.rejects(ca.send(A,sample.path));invisible=false;
  const seen=await ca.verify(A,sample.title);assert.equal(seen.sha256,sample.sha256);
  await ca.send(A,sample.path);assert.equal(calls,1);
  wrong=true;await assert.rejects(cb.get(B,sample.title,sample.sha256));wrong=false;
  await cb.get(B,sample.title,sample.sha256);
  const receipt=await cb.receipt(B,sample.title);
  assert.equal((await ca.confirm(A,sample.title)).status,'peer_reported_received');
  await cb.receipt(B,sample.title);assert.equal(calls,2);
  assert(a.accepts(A,receipt.title));
  for(const s of ['../name','a:b','file.','COM1.txt','..','c\\x'])assert.throws(()=>a.safe(s));
  await assert.rejects(a.original({url:'https://example.invalid/bad'}));
  await assert.rejects(a.original({url:'https://ima.qq.com',headers:{'ima-openapi-apikey':'fake'}}));
  console.log(JSON.stringify({passed:true,network:false,objects:calls,original_preserved:true}));
})().catch(e=>{console.error(e.name,e.message);process.exitCode=1;})
  .finally(()=>fs.rmSync(tmp,{recursive:true,force:true}));
