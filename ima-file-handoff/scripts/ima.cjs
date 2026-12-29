#!/usr/bin/env node
'use strict';
// Local state never lives in the skill folder. No credential values in argv or receipts.
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
const {spawnSync} = require('node:child_process');
const {createInterface} = require('node:readline/promises');
const home = path.resolve(process.env.IMA_HANDOFF_HOME || path.join(os.homedir(),'.peer-transfer','ima'));
const binding = path.join(home,'binding.json');
const sdk = path.resolve(process.env.IMA_SKILL_DIR || path.join(__dirname,'..','..','ima-skill'));
const apiFile = path.join(sdk,'ima_api.cjs');
const preFile = path.join(sdk,'knowledge-base','scripts','preflight-check.cjs');
const cosFile = path.join(sdk,'knowledge-base','scripts','cos-upload.cjs');
const origin = 'https://ima.qq.com';
const limit = 200*1024*1024;
const sha = data=>crypto.createHash('sha256').update(data).digest('hex');
const now = ()=>new Date().toISOString();
function stamp(){return new Date(Date.now()+8*3600e3).toISOString().slice(0,19).replace(/[-:]/g,'').replace('T','-')+'+0800';}
class PublicError extends Error {}
function requireOK(v,message){if(!v)throw new PublicError(message);}
function regular(p){try {return fs.lstatSync(p).isFile();}catch{return false;}}
function folder(p){
  fs.mkdirSync(p,{recursive:true,mode:0o700});
  requireOK(fs.lstatSync(p).isDirectory(),'目录不能是链接');
  return p;
}
function writeNew(f,bytes){folder(path.dirname(f));fs.writeFileSync(f,bytes,{flag:'wx',mode:0o600});}
function read(f){return JSON.parse(fs.readFileSync(f,'utf8').replace(/^\uFEFF/,''));}
function saveNew(f,value){writeNew(f,JSON.stringify(value,null,2)+'\n');}
function note(action,data){
  folder(home);
  fs.appendFileSync(path.join(home,'ledger.jsonl'),JSON.stringify({at:now(),action,...data})+'\n',{mode:0o600});
}
function safe(name){
  requireOK(typeof name==='string' && name.length>0 && name.length<=180 &&
    !/[<>:"/\\|?*\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]/u.test(name) &&
    !/[ .]$/.test(name) && !/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(name) &&
    path.basename(name)===name,'不安全或过长的文件名');
  return name;
}
function checkConfig(c){
  requireOK(c && ['A','B'].includes(c.role) && /^[a-zA-Z0-9][a-zA-Z0-9-]{0,31}$/.test(c.project) &&
    typeof c.id==='string' && c.id && typeof c.name==='string' && c.name.trim(),'配置不完整，检查角色、项目代号和共享库');
  return c;
}
function haveCredentials(){
  const f=k=>regular(path.join(os.homedir(),'.config','ima',k));
  return !!((process.env.IMA_CLIENT_ID||process.env.IMA_OPENAPI_CLIENTID||f('client_id')) &&
    (process.env.IMA_API_KEY||process.env.IMA_OPENAPI_APIKEY||f('api_key')));
}
function sdkReady(){return [apiFile,preFile,cosFile].every(regular);}
function day(){return stamp().slice(0,8);}
function holdFile(){return path.join(home,'limit-'+day()+'.flag');}
const nativeFetch=globalThis.fetch;
async function sdkRequest(method,body){
  requireOK(sdkReady(),'未找到官方 ima-skill，请检查 IMA_SKILL_DIR');
  requireOK(haveCredentials(),'请先在本机安全设置 ima 凭据');
  requireOK(!fs.existsSync(holdFile()),'220021 当日暂停，次日再判断');
  const old=globalThis.fetch;
  globalThis.fetch=(url,opts={})=>{
    const u=new URL(url);
    requireOK(u.origin===origin && !u.username && !u.password && u.pathname.startsWith('/openapi/'),'拒绝非官方 API 地址');
    return nativeFetch(url,{...opts,redirect:'error',signal:AbortSignal.timeout(45000)});
  };
  try {
    const {imaApi}=require(apiFile);
    let data;
    try {data=JSON.parse(await imaApi('openapi/wiki/v1/'+method,body,{baseUrl:origin}));}
    catch(e){if(e.code===-200)throw new PublicError('请核对官方 ima-skill 版本，更新后先核历史记录');throw e;}
    if(String(data.code)==='220021'){
      if(!fs.existsSync(holdFile()))writeNew(holdFile(),now());
      throw new PublicError('220021 已达当日限制，今天停止读写，次日再判断');
    }
    requireOK(data.code===0 && data.data, method+' 失败，业务码 '+(Number.isInteger(data.code)?data.code:'未知'));
    return data.data;
  } finally {globalThis.fetch=old;}
}
function helper(script,args){
  // Temporary COS data crosses only the anonymous stdin pipe to the trusted official helper.
  const env={...process.env};
  for(const k of Object.keys(env))if(/^IMA_|^NODE_(OPTIONS|DEBUG|EXTRA_CA_CERTS)$/i.test(k))delete env[k];
  const code="const o=JSON.parse(require('node:fs').readFileSync(0,'utf8'));process.argv=[process.execPath,o.script,...o.args];require(o.script);";
  const r=spawnSync(process.execPath,['-e',code],{env,input:JSON.stringify({script,args}),encoding:'utf8',
    timeout:310000,windowsHide:true,maxBuffer:1024*1024});
  requireOK(!r.error && r.status===0,script===preFile?'官方预检未通过，核对文件类型、签名与大小':'COS 上传未确认，停止并核验，勿重发');
  return r.stdout;
}
function cosPut(file,p,c){
  requireOK(c && /^[a-z0-9-]+$/.test(c.bucket_name) && /^[a-z0-9-]+$/.test(c.region) &&
    typeof c.cos_key==='string' && c.cos_key && !/[\r\n?#]/.test(c.cos_key) &&
    [c.secret_id,c.secret_key,c.token,c.start_time,c.expired_time].every(Boolean),'缺少有效临时上传信息');
  helper(cosFile,['--file',file,'--secret-id',c.secret_id,'--secret-key',c.secret_key,'--token',c.token,
    '--bucket',c.bucket_name,'--region',c.region,'--cos-key',c.cos_key,'--content-type',p.content_type,
    '--start-time',String(c.start_time),'--expired-time',String(c.expired_time),'--timeout','300000']);
}
async function original(info){
  const u=new URL(info.url);
  requireOK(u.protocol==='https:' && !u.port && !u.username && !u.password &&
    (u.hostname==='ima.qq.com'||u.hostname.endsWith('.myqcloud.com')),'下载来源不受信任');
  const headers=info.headers||{};
  requireOK(!Array.isArray(headers) && !Object.keys(headers).some(k=>/^(ima-|cookie|host|proxy-)/i.test(k.trim())),'拒绝转发敏感头');
  const r=await nativeFetch(u,{headers,redirect:'error',signal:AbortSignal.timeout(120000)});
  requireOK(r.ok && r.body && Number(r.headers.get('content-length'))<=limit,'下载失败或超过本工具的 200 MiB 限制');
  const parts=[];let size=0;
  for await (const chunk of r.body){size+=chunk.length;requireOK(size<=limit,'下载超限');parts.push(chunk);}
  return Buffer.concat(parts);
}
const real={api:sdkRequest, get:original, put:cosPut, pre:file=>JSON.parse(helper(preFile,['--file',file]))};
function mirror(c){return c.role==='A'?'B':'A';}
function makeTitle(c,topic){
  return safe([stamp(),c.role+'-to-'+mirror(c),c.project,topic,'v01.txt'].join('__'));
}
function accepts(c,title){
  try{safe(title);}catch{return false;}
  const p=title.split('__');
  return p.length===5 && /^\d{8}-\d{6}\+0800$/.test(p[0]) && p[1]===mirror(c)+'-to-'+c.role &&
    p[2]===c.project && p[3] && /^v\d{2,}\.(txt|md)$/i.test(p[4]);
}
function fileRecord(title){return path.join(home,'sent',sha(Buffer.from(safe(title)))+'.json');}
function arrival(title,hash){return path.join(home,'seen',sha(Buffer.from(title+'|'+hash))+'.json');}
function sourceMeta(file){
  requireOK(file && regular(file),'请选择普通文件，不支持链接');
  const title=safe(path.basename(file));
  requireOK(fs.statSync(file).size<=limit,'文件超过本地 200 MiB 上限');
  const bytes=fs.readFileSync(file);
  return {title,bytes:bytes.length,sha256:sha(bytes)};
}
function receiveBytes(title,data,kind,expected){
  const name=safe(title),digest=sha(data);
  requireOK(!expected||digest===expected,'SHA-256 不一致，未保存');
  const dir=folder(path.join(home,kind)), target=path.join(dir,name);
  if(!fs.existsSync(target))writeNew(target,data);
  requireOK(regular(target)&&sourceMeta(target).sha256===digest,'本地同名文件冲突，保留两份来源并停止');
  return {title:name,bytes:data.length,sha256:digest,path:target};
}
function client(io=real){
  async function pages(method,fields,key,n){
    const entries=[],seen=new Set();let cursor='';
    for(let i=0;i<100;i++){
      const r=await io.api(method,{...fields,limit:n,cursor});
      requireOK(Array.isArray(r[key]),'服务返回列表格式变化');
      entries.push(...r[key]);
      if(r.is_end===true)return entries;
      requireOK(typeof r.next_cursor==='string'&&r.next_cursor&&!seen.has(r.next_cursor),'分页未能完成，未使用残缺列表');
      cursor=r.next_cursor;seen.add(cursor);
    }
    throw new PublicError('分页过多，停止并检查共享库');
  }
  async function find(name){
    requireOK(name && name.trim()===name,'须填写共享库完整名称');
    const ls=await pages('search_knowledge_base',{query:name},'info_list',20);
    return [...new Set(ls.filter(x=>x.name===name && typeof x.id==='string' && x.id).map(x=>x.id))];
  }
  async function verifyBase(c){
    checkConfig(c);
    const d=await io.api('get_knowledge_base',{ids:[c.id]});
    requireOK(d.infos?.[c.id]?.name===c.name,'共享库 ID 与名称不一致，停止');
  }
  async function bind(role,project,name,id){
    requireOK(!fs.existsSync(binding),'已有绑定，请勿覆盖。换项目时设独立 IMA_HANDOFF_HOME');
    const c=checkConfig({role,project,name,id:id||'pending'});
    if(!id){
      const ids=await find(name);
      requireOK(ids.length===1,'没有唯一精确匹配。用 find 核对后指定共享库 ID');
      c.id=ids[0];
    }
    await verifyBase(c);
    saveNew(binding,c);
    return {bound:true,role,project,name,library_check:sha(Buffer.from(c.id)).slice(0,12)};
  }
  async function list(c){
    await verifyBase(c);
    return pages('get_knowledge_list',{knowledge_base_id:c.id},'knowledge_list',50);
  }
  function one(items,title){
    const a=items.filter(x=>x.title===safe(title));
    requireOK(a.length===1 && a[0].media_id,'精确文件名不存在或不唯一，禁止猜选');
    return a[0];
  }
  async function download(item,kind,expected){
    safe(item.title);
    requireOK(item.media_id && Number(item.media_type)!==11,'只支持原始文件，不取笔记');
    const d=await io.api('get_media_info',{media_id:item.media_id});
    requireOK(d.url_info?.url,'无原始文件下载入口');
    const data=await io.get(d.url_info);
    const result=receiveBytes(item.title,data,kind,expected);
    return result;
  }
  async function verify(c,title){
    const reg=fileRecord(title);
    requireOK(regular(reg),'没有本机发送记录');
    const record=read(reg);
    requireOK(record.title===title && record.library===c.id,'发送记录不匹配');
    const item=one(await list(c),title);
    if(regular(reg+'.media'))requireOK(item.media_id===read(reg+'.media').id,'媒体身份已变化，停止');
    const x=await download(item,'verified',record.sha256);
    if(!regular(reg+'.ok')){saveNew(reg+'.ok',{at:now(),sha256:x.sha256});note('verified',{title,sha256:x.sha256});}
    return {status:'verified',...x};
  }
  async function send(c,file){
    const src=path.resolve(file);
    requireOK(!/^(?:\.env(?:\..*)?|client_id|api_key|binding\.json|local\.key|ledger\.jsonl)$/i.test(path.basename(src)) &&
       !/\.(?:key|pem|pfx|p12|sqlite3?|db)$/i.test(src),'不能发送配置、凭据或私有数据库');
    const meta=sourceMeta(src), reg=fileRecord(meta.title);
    if(fs.existsSync(reg)){
      requireOK(read(reg).sha256===meta.sha256,'同名已有不同内容的发送记录，禁止覆盖');
      return verify(c,meta.title);
    }
    const p=io.pre(src);
    requireOK(p.pass===true && p.file_name===meta.title && p.file_size===meta.bytes,'预检文件身份不符');
    await verifyBase(c);
    const target={knowledge_base_id:c.id};
    const dup=await io.api('check_repeated_names',{...target,params:[{name:p.file_name,media_type:p.media_type}]});
    requireOK(dup.results?.length===1 && dup.results[0].name===p.file_name && dup.results[0].is_repeated===false,'云端有重名或结果不明，禁止覆盖');
    saveNew(reg,{library:c.id,...meta,at:now()});
    note('attempt',meta);
    const d=await io.api('create_media',{...target,file_name:p.file_name,file_size:p.file_size,content_type:p.content_type,file_ext:p.file_ext});
    requireOK(d.media_id && d.cos_credential,'媒体创建未确认，勿重复发');
    const checkFile=()=>requireOK(sourceMeta(src).sha256===meta.sha256,'源文件在操作中改变，已停止');
    checkFile();await io.put(src,p,d.cos_credential);checkFile();
    const added=await io.api('add_knowledge',{...target,media_id:d.media_id,media_type:p.media_type,title:p.file_name,
      file_info:{cos_key:d.cos_credential.cos_key,file_name:p.file_name,file_size:p.file_size}});
    saveNew(reg+'.media',{id:added.media_id||d.media_id});
    return verify(c,meta.title);
  }
  async function get(c,title,digest){
    safe(title);
    requireOK(!digest||/^[0-9a-f]{64}$/i.test(digest),'摘要应为 64 位十六进制');
    const x=await download(one(await list(c),title),'inbox',digest?.toLowerCase());
    const once=arrival(x.title,x.sha256);
    if(!fs.existsSync(once))saveNew(once,{title,at:now()});
    note('received',{title,sha256:x.sha256});
    return x;
  }
  async function receipt(c,title){
    const local=sourceMeta(path.join(home,'inbox',safe(title)));
    const seen=arrival(title,local.sha256);
    requireOK(regular(seen) && read(seen).title===title,'找不到同一文件的实收记录');
    requireOK(!title.includes('__receipt-'),'不对回执再发回执');
    const key=sha(Buffer.from(title+'|'+local.sha256));
    const memo=path.join(home,'ack',key+'.json');
    const name=regular(memo)?read(memo).title:makeTitle(c,'receipt-'+key.slice(0,16));
    const out=path.join(home,'outbox',name);
    const bytes=Buffer.from(JSON.stringify({type:'received-v1',from:c.role,to:mirror(c),project:c.project,...local},null,2)+'\n');
    if(!regular(memo))saveNew(memo,{title:name});
    if(!fs.existsSync(out))writeNew(out,bytes);
    requireOK(regular(out)&&fs.readFileSync(out).equals(bytes),'本地回执冲突');
    return send(c,out);
  }
  async function confirm(c,title){
    const meta=read(fileRecord(safe(title)));
    requireOK(meta.library===c.id && meta.title===title && regular(fileRecord(title)+'.ok'),'先验证源件');
    const key=sha(Buffer.from(title+'|'+meta.sha256));
    const items=(await list(c)).filter(x=>accepts(c,x.title)&&x.title.includes('__receipt-'+key.slice(0,16)+'__'));
    requireOK(items.length===1,'尚无唯一匹配回执，请勿重发');
    const r=await download(items[0],'receipts');
    const v=read(r.path);
    requireOK(v.type==='received-v1'&&v.from===mirror(c)&&v.to===c.role&&v.project===c.project&&v.sha256===meta.sha256&&v.title===title&&v.bytes===meta.bytes,'回执字段不匹配');
    return {status:'peer_reported_received',title,sha256:v.sha256};
  }
  return {bind,find,list,send,verify,get,receipt,confirm};
}
async function main(argv){
  const [op,...args]=argv;
  const app=client();
  if(op==='doctor')return {node:process.version,sdk_ready:sdkReady(),credential_sources_present:haveCredentials(),bound:regular(binding),quota_pause_today:regular(holdFile())};
  if(op==='preflight') {
    requireOK(sdkReady()&&args[0],'请提供待检文件并准备官方组件');
    const p=real.pre(path.resolve(args[0]));
    return {pass:p.pass,bytes:p.file_size,media_type:p.media_type};
  }
  if(op==='find')return {matches:await app.find(args[0])};
  if(op==='bind')return app.bind(...args);
  if(op==='setup'){
    const rl=createInterface({input:process.stdin,output:process.stdout});
    try{
      const role=(await rl.question('这台电脑是 A 还是 B？ ')).trim().toUpperCase();
      const project=(await rl.question('两端约定的项目代号（英文数字和短横线） ')).trim();
      const name=(await rl.question('共享知识库完整名称 ')).trim();
      return await app.bind(role,project,name);
    }finally{rl.close();}
  }
  requireOK(regular(binding),'先运行 setup');
  const c=checkConfig(read(binding));
  if(op==='sample'){
    const title=makeTitle(c,'probe-'+crypto.randomBytes(5).toString('hex'));
    const p=path.join(home,'outbox',title);
    writeNew(p,Buffer.from('Test file / '+title+'\n'));
    return {...sourceMeta(p),path:p,status:'local_only'};
  }
  if(op==='list'||op==='inbox'){
    const items=await app.list(c);
    return {items:items.filter(i=>op==='list'||accepts(c,i.title)).map(i=>({title:i.title,bytes:i.file_info?.file_size}))};
  }
  requireOK(['send','verify','get','receipt','confirm'].includes(op)&&args[0],'查看 SKILL.md 中的命令和参数');
  return app[op](c,...args);
}
module.exports={client,main,safe,sha,makeTitle,accepts,original};
if(require.main===module)main(process.argv.slice(2)).then(x=>console.log(JSON.stringify(x))).catch(e=>{
  console.error(JSON.stringify({ok:false,reason:e instanceof PublicError?e.message:'操作未确认，请核对本地配置与发送记录。若曾提交，仅用 verify 核查原文件，勿重传'}));
  process.exitCode=1;
});
