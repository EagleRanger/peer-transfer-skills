"""Common A/B management client. Host settings stay local. Does not install services."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata

VERSION='1.6.3'


def runtime():
    import importlib.util
    spec=importlib.util.spec_from_file_location('uu_runtime',Path(__file__).with_name('uu_runtime.py'))
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
HOME=Path.home()/'.config/uu-background-link/host.json'
PLATFORMS=('codex','dsh','workbuddy','agy')
PEER={'A':'B','B':'A'}
UUID=r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'


def check(ok,why):
    if not ok:raise ValueError(why)


def sha(x):return hashlib.sha256(x).hexdigest()


def unique(pairs):
    d=dict(pairs)
    check(len(pairs)==len(d),'duplicate_field')
    return d


def read(path):
    return json.loads(path.read_text('utf-8-sig'),object_pairs_hook=unique)


def read_live(path):
    live=read(path)
    check(isinstance(live,dict),'bad_live')
    run=live.get('run')
    if (isinstance(run,str) and re.fullmatch('[0-9a-f]{16}',run)
            and (path.parent/('stop-'+run)).exists() and live.get('state')!='stopped'):
        live['state']='stopping'
    return live


def norm(s):
    check(isinstance(s,str) and not any(c in s for c in ('\n','\r','\0')),'bad_identity')
    value=re.sub(r'^[\s\ufeff]+|[\s\ufeff]+$','',unicodedata.normalize('NFKC',s)).casefold()
    check(value,'bad_identity')
    return value


def topic(s):return norm(s).removeprefix('【项目】').strip()


def checked(reg):
    check(isinstance(reg,dict) and type(reg.get('version')) is int and reg['version']==1
          and isinstance(reg.get('routes'),list),'bad_registry')
    names={'API','OFFICE'}
    seen_pairs=set()
    codes={'05601','05801','05900'}
    for r in reg['routes']:
        check(re.fullmatch('[A-Z]{2,16}',r['name']) and r['name'] not in names
              and re.fullmatch('05[a-f0-9]{3}',r['code']) and r['code'] not in codes,'duplicate_or_reserved_route')
        names.add(r['name']);codes.add(r['code'])
        check(type(r['enabled']) is bool and isinstance(r['directions'],list)
              and r['directions'] and set(r['directions'])<={'A>B','B>A'},'bad_directions')
        for role in PEER:
            end=r[role]
            check(end['platform'] in PLATFORMS and norm(end['title']) and norm(end['project'])
                  and norm(end['thread']),'bad_binding')
            if end['platform']=='codex':check(re.fullmatch(UUID,end['thread']),'bad_thread')
        check(r['A']['thread']!=r['B']['thread'],'bad_binding')
        pair=tuple((r[s]['platform'],r[s]['thread']) for s in 'AB')
        if r['enabled']:
            check(pair not in seen_pairs,'ambiguous_binding')
            seen_pairs.add(pair)
        check(type(r.get('cap_protocol',1)) is int and r.get('cap_protocol',1) in (1,2),'unsupported_protocol')
        if r.get('cap_protocol')==2:
            check(r.get('delivery',{}).get('A>B')=='probe','no_downgrade')
        if 'on_demand' in r:
            check(r.get('cap_protocol')==2 and r['on_demand']=='R69-WAKE/1','unknown_wake_policy')
        methods=r.get('delivery',{})
        check(isinstance(methods,dict) and set(methods)<=set(r['directions'])
              and all(x in ('native','inbox','unavailable','probe') for x in methods.values()),'bad_capability')
    return reg['routes']


def managed(reg):
    try:
        return checked(reg),[]
    except (ValueError,KeyError,TypeError,AttributeError):
        check(isinstance(reg,dict) and type(reg.get('version')) is int and reg['version']==1
              and isinstance(reg.get('routes'),list),'bad_registry')
    unique_routes,rejected=runtime().partition(reg['routes'])
    valid=[]
    for r in unique_routes:
        try:
            checked(dict(version=1,routes=[r]))
        except (ValueError,KeyError,TypeError,AttributeError):
            rejected.append(r)
        else:
            valid.append(r)
    check(valid,'no_valid_route' if unique_routes else 'ambiguous_binding')
    def label(r):
        n=r.get('name') if isinstance(r,dict) else None
        return n if isinstance(n,str) and re.fullmatch('[A-Z]{2,16}',n) else 'invalid_route'
    return valid, sorted({label(r) for r in rejected})


def propose(entries):
    """Pair exactly one current entry on each host per explicit project key and title."""
    groups={}
    for e in entries:
        check(e['side'] in PEER and e['platform'] in PLATFORMS,'bad_endpoint')
        if e.get('archived') is not False:continue
        check(norm(e['thread']),'bad_source')
        k=(norm(e['project_key']),topic(e['title']))
        groups.setdefault(k,{'A':[],'B':[]})[e['side']].append(e)
    ans=[]
    for (project,title),g in groups.items():
        sizes=[len(g[s]) for s in PEER]
        item=dict(project_key=project,topic=title,counts=sizes,enabled=False)
        if sizes==[1,1]:
            item.update(state='candidate',**{s:{k:g[s][0][k] for k in ('platform','thread')} for s in PEER})
        else:item['state']='ambiguous' if max(sizes)>1 else 'missing'
        ans.append(item)
    return ans


def choices(routes,role,actor,direction):
    check(role in PEER and actor,'not_in_original_chat')
    return [r for r in routes if r['enabled'] and r[role]['platform']=='codex'
            and r[role]['thread']==actor and direction in r['directions']]


def project_path_key(s):
    # Paths are not titles: do not fold full-width or compatibility characters.
    check(isinstance(s,str) and s.strip() and not any(c in s for c in ('\0','\n','\r')),'bad_project_path')
    if re.match(r'^[A-Za-z]:[/\\]',s):
        import ntpath
        return ('win',ntpath.normcase(s).rstrip('\\'))
    # Other path syntaxes, including extended namespaces, require literal equality.
    return ('literal',s)


def select(routes,role,actor,to=None,platform='codex',project=None,inbound=False):
    other=PEER[role]
    direction=other+'>'+role if inbound else role+'>'+other
    matches=[]
    for r in choices(routes,role,actor,direction):
        end=r[other]
        if end['platform']!=platform:continue
        if project is not None and project_path_key(end['project'])!=project_path_key(project):continue
        if to and to not in (r['name'],end['thread']) and topic(end['title'])!=topic(to):continue
        matches.append(r)
    check(len(matches)==1,'ambiguous_pair' if matches else 'not_bound')
    return matches[0]


def same_receipt_binding(before,after,direction):
    """Acknowledgment belongs to immutable original chat, not its display name.
    Sending still revalidates the full current transport policy.
    """
    return (all(before[k]==after[k] for k in ('name','code')) and
            before['enabled'] is after['enabled'] is True and
            direction in before['directions'] and direction in after['directions'] and
            all(before[s][k]==after[s][k] for s in 'AB' for k in ('platform','thread','project')))


def make(r,side,ticket,stage,body):
    check(r['enabled'] and side+'>'+PEER[side] in r['directions'],'direction_denied')
    check(all(r[k]['platform']=='codex' for k in PEER),'adapter_unverified')
    check(re.fullmatch('[a-f0-9]{32}',ticket) and re.fullmatch('[A-Za-z0-9_-]{1,40}',stage),'bad_ticket')
    check(body.strip() and '\0' not in body,'bad_body')
    header=f"{side}-{r['name']}/1 {ticket} {stage}"
    return side.lower()+r['code']+sha(header.encode())[:26],header+'\n'+body


def topic_id(r,side,text):
    """Same sender, recipient, route and original text reuse the same issue."""
    check(isinstance(text,str) and text.strip() and '\0' not in text,'bad_body')
    parts=['uu-direct-v1',r['name'],r['code'],r[side]['thread'],r[PEER[side]]['thread'],text]
    return sha(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode())[:32]


def parse(r,side,eid,raw,digest):
    check(sha(raw)==digest,'bad_digest')
    header,sep,body=raw.decode('utf8').partition('\n')
    bits=header.removesuffix('\r').split(' ')
    check(sep and len(bits)==3 and bits[0]==side+'-'+r['name']+'/1','wrong_direction_or_purpose')
    expected,_=make(r,side,bits[1],bits[2],body)
    check(expected==eid,'event_id_mismatch')
    return {'ticket':bits[1],'stage':bits[2],'text':body}


def capability(r,side,live,requirement=None):
    direction=side+'>'+PEER[side]
    check(direction in r['directions'] and r['enabled'],'direction_denied')
    mode=r.get('delivery',{}).get(direction,'unknown')
    window=r.get('native_window',{}).get(direction)
    if window is not None:
        check(type(window) is dict and type(window.get('until')) is int and
              re.fullmatch('[a-f0-9]{32}',window.get('sid','')) and
              window.get('target')==r[PEER[side]]['thread'],'invalid_window')
        if mode=='native' and (window['sid']!=live.get('sid') or time.time()+12>=window['until']):
            mode='expired'
    online=live.get('state')=='online' and abs(time.time()-float(live.get('utc_s',0)))<12
    compatible=all(r[k]['platform']=='codex' for k in PEER)
    return dict(direction=direction,transport='UU',online=online,
                delivery=mode,adapter='codex' if compatible else 'local-app-handoff',
                can_send=bool(compatible and online and mode in ('native','inbox') and
                              mode==(requirement or 'native')),
                # Capability declaration, not proof that a turn received this item.
                native_receipt_verified=False)


def delivery_view(item):
    """A transport receipt is not a native item or task completion."""
    state='peer_read' if item.get('observed') else 'mailbox_delivered' if item.get('delivered') else 'submitted'
    return dict(item,delivery_state=state,native_receipt_verified=False)


def reference(text):
    header,_,_=text.partition('\n')
    if not header.startswith('原信封 '):return None
    match=re.fullmatch(r'原信封 ([0-9a-f]{32})，([0-9]+)B，SHA256 ([0-9a-f]{64})',header.rstrip('\r'))
    check(match,'bad_reply_header')
    return dict(reply_to=match[1],ref_bytes=int(match[2]),ref_sha=match[3])


@contextlib.contextmanager
def receipt_lock(directory,code):
    # One OS lock per route, no process, token or man-made expiry to clear.
    check(re.fullmatch('05[a-f0-9]{3}',code),'bad_route')
    with (directory/('take-'+code+'.lock')).open('a+b') as handle:
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('same_route_receiving_check_original') from exc
        yield


def trace(db,r,role,ticket):
    """Join original receipt records in a single read transaction. No side effects."""
    check(re.fullmatch('[0-9a-f]{32}',ticket),'bad_ticket')
    items={}
    for side in (role,PEER[role]):
        outgoing=side==role
        table='outgoing' if outgoing else 'incoming'
        prefix=(side+'-'+r['name']+'/1 '+ticket+' ').encode()
        cols='delivered,observed' if outgoing else 'seen,confirmed'
        query="SELECT id,sha,body,created,"+cols+" FROM "+table+" WHERE kind='text' AND alert=1 AND id GLOB ? AND substr(body,1,?)=?"
        for z in db.execute(query,(side.lower()+r['code']+'*',len(prefix),prefix)):
            x=parse(r,side,z['id'],z['body'],z['sha'])
            info=dict(id=z['id'],sender=side,stage=x['stage'],created=z['created'],sha=z['sha'],bytes=len(z['body']))
            if outgoing:
                info.update(delivered=z['delivered'],observed=z['observed'],
                            state='read' if z['observed'] else 'delivered' if z['delivered'] else 'sent')
            else:
                info.update(seen=z['seen'],confirmed=z['confirmed'],state='read' if z['seen'] else 'inbox')
            info.update(reference(x['text']) or {})
            check(z['id'] not in items,'duplicate_event')
            items[z['id']]=info
    for event in items.values():
        if 'reply_to' not in event:continue
        parent=items.get(event['reply_to'])
        check(parent and parent['sender']!=event['sender'] and parent['sha']==event.pop('ref_sha')
              and parent['bytes']==event.pop('ref_bytes'),'wrong_reply_chain')
        event['reference_verified']=True
    return dict(ticket=ticket,route=r['name'],events=sorted(items.values(),key=lambda x:x['created']),
                sent=False,business_complete='not_evaluated')


class Local:
    def __init__(self,config):
        self.side=config['role']
        self.peer=PEER[self.side]
        self.actor=os.environ.get('CODEX_THREAD_ID')
        self.maintenance=bool(self.actor and self.actor==config.get('api_thread'))
        self.root=Path(config['root'])
        self.python=Path(config['python'])
        self.registry=Path(config['registry'])
        self.cli=self.root/'scripts/direct_link.py'
        self.db=self.root/'runtime/direct/mail.sqlite3'
        check(all(p.is_absolute() and not str(p).startswith(('\\\\','//')) and p.is_file()
                  for p in (self.cli,self.python,self.registry,self.db)),'check_local_paths')
        self.routes,self.conflicts=managed(read(self.registry))
        self.live=self.db.parent/'live.json'
        check(read_live(self.live).get('role')==self.side,'wrong_host_role')
    def status(self):
        a=read_live(self.live)
        time.sleep(2.5)
        b=read_live(self.live)
        advancing=(a.get('role')==b.get('role')==self.side and a.get('state')==b.get('state')=='online'
                   and a.get('sid') and a.get('run') and a['sid']==b.get('sid') and a['run']==b.get('run')
                   and b.get('seq',0)>a.get('seq',0))
        return dict(version=VERSION,role=self.side,state=b.get('state'),advancing=bool(advancing),
                    seq=b.get('seq'),drops=b.get('drops'),sent=False)
    def call(self,*args):
        cmd=[str(self.python),'-B','-X','utf8',str(self.cli),*args]
        check(len(subprocess.list2cmdline(cmd).encode('utf-16le'))<64000,'use_existing_file_channel')
        p=subprocess.run(cmd,capture_output=True,cwd=self.root,timeout=25,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        check(p.returncode==0,'check_original_no_resend')
        return json.loads(p.stdout.decode('utf8'),object_pairs_hook=unique)
    def check_host(self,r,event='',digest=''):
        check(self.side=='A' and self.actor==r['A']['thread'] and
              r.get('delivery',{}).get('A>B')=='probe','no_host_adapter')
        probe=self.cli.with_name('peer_capability.py')
        check(probe.is_file(),'missing_host_adapter')
        version=r.get('cap_protocol',1)
        extra=[event,digest] if version==2 and event else []
        armed=bool(extra and r.get('on_demand')=='R69-WAKE/1')
        if armed:extra.append('--on-demand')
        result=subprocess.run([str(self.python),'-B','-X','utf8',str(probe),r['name'],*extra],cwd=self.root,
                              timeout=165 if armed else 23,capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        proof=json.loads(result.stdout.decode('utf8'),object_pairs_hook=unique)
        if result.returncode!=0 or proof.get('ready') is not True:
            reason=proof.get('reason',proof.get('error'))
            if reason in ('no_host','expired','revoked','paused','unsafe_window','unsupported','conflict',
                          'host_declined','wake_paused','host_ack_unconfirmed','wake_in_progress',
                          'wake_already_requested','restored_host_changed','connection_changed',
                          'already_reserved','conflicting_intent','stale_request','binding_changed'):
                raise ValueError(reason)
            raise ValueError('target_not_ready')
        check(proof.get('ready') is True and proof.get('queue') is False and proof.get('mode')=='native'
              and proof.get('v')=='UU-CAP/'+str(version) and proof.get('target')==r['B']['thread'] and
              proof.get('route')==r['name'] and abs(time.time()-proof['checked'])<10,'target_not_ready')
        if version==2:
            check(proof.get('revision')==runtime().route_key(r) and proof.get('generation',0)>0
                  and proof.get('event')==event and proof.get('digest')==digest,'unbound_permit')
        return dict(r,delivery={**r['delivery'],'A>B':'native'},
                    proof={k:proof.get(k) for k in ('v','run','generation','scope','probe','until','reason','host_ack')},
                    native_window={'A>B':{k:proof[k] for k in ('until','target','sid')}})
    def doctor(self,to=None):
        rows=[]
        live=read_live(self.live)
        granted=[r for r in self.routes if self.actor and
                 (self.maintenance or r[self.side]['thread']==self.actor) and
                 (not to or r['name']==to or topic(r[self.peer]['title'])==topic(to))]
        check(granted,'not_bound')
        if to:check(len(granted)==1,'ambiguous_pair')
        db=sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row
        try:
            db.execute('BEGIN')
            module=runtime()
            for r in granted:
                row={'name':r['name'],'enabled':r['enabled'],'protocol':r.get('cap_protocol',1),
                     'direction':self.side+'>'+self.peer,'bound_actor':self.actor==r[self.side]['thread']}
                if r['enabled'] and row['direction'] in r['directions']:
                    row['configured']=r.get('delivery',{}).get(row['direction'],'unknown')
                    row['online']=capability(r,self.side,live)['online']
                    if self.side=='A' and row['configured']=='probe':
                        row['last_probe']=module.last_probe(db,r,live,time.time())
                    row['receipts']=module.counts(db,r,self.side)
                rows.append(row)
        finally:db.close()
        return dict(version=VERSION,role=self.side,routes=rows,read_only=True,
                    evidence='local_history_only',can_authorize=False,sent=False,
                    conflicts=self.conflicts if self.maintenance else [])
    def decode_row(self,r,side,row):
        key=row['id']
        check(row['kind']=='text' and row['alert']==1,'unexpected_channel')
        parts=parse(r,side,key,row['body'],row['sha'])
        return dict(parts,id=key,sha=row['sha'],bytes=len(row['body']),**{k:row[k] for k in
                    (('created','delivered','observed') if side==self.side else ('created','seen','confirmed'))})
    def find(self,r,side,key):
        check(re.fullmatch('[0-9a-f]{32}',key) and key.startswith(side.lower()+r['code']),'wrong_pair')
        table='outgoing' if side==self.side else 'incoming'
        db=sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row
        try:row=db.execute('SELECT * FROM '+table+' WHERE id=?',(key,)).fetchone()
        finally:db.close()
        return self.decode_row(r,side,row) if row is not None else None
    def take(self,r,key,digest,n):
        check(type(n) is int and n>0,'require_verified_notice')
        return self.receipt(r,key,digest,n)
    def receipt(self,r,key,digest,n=None):
        """Original chat only, identical checks for automatic take and reviewed received."""
        check(r[self.side]['thread']==self.actor==os.environ.get('CODEX_THREAD_ID')
              and r[self.side]['platform']==r[self.peer]['platform']=='codex'
              and self.peer+'>'+self.side in r['directions'] and r['enabled'],'wrong_recipient')
        check(isinstance(digest,str) and re.fullmatch('[a-f0-9]{64}',digest),'require_verified_notice')
        with receipt_lock(self.db.parent,r['code']):
            row=self.find(r,self.peer,key)
            check(row,'missing_original')
            check(row['sha']==digest and (n is None or row['bytes']==n),
                  'wrong_digest' if n is None else 'notice_mismatch')
            if row['seen']:
                result=dict(id=key,seen=row['seen'],confirmed=row.get('confirmed'),reused=True)
                if n is not None:result.update(action='do_not_replay',readback='show')
                return result
            ref=reference(row['text'])
            if ref:
                parent=self.find(r,self.side,ref['reply_to'])
                check(parent and parent['ticket']==row['ticket'] and parent['sha']==ref['ref_sha']
                      and parent['bytes']==ref['ref_bytes'],'wrong_reply_chain')
            current,_=managed(read(self.registry))
            latest=select(current,self.side,self.actor,r['name'],inbound=True)
            check(same_receipt_binding(r,latest,self.peer+'>'+self.side),'binding_changed')
            ack=self.call('received',key,row['sha'])
            check(ack.get('id')==key and ack.get('seen') and ack.get('sha')==digest,
                  'check_original_no_resend')
            if n is None:return ack
            result=dict(id=key,ticket=row['ticket'],stage=row['stage'],source=latest[self.peer]['title'],
                        route=r['name'],seen=ack['seen'],confirmed=ack.get('confirmed'),text=row['text'])
            if ref:
                result.update(reference_verified=True,reply_to=ref['reply_to'])
            return result

    def inbox(self):
        items=[]
        db=sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row
        try:
            db.execute('BEGIN')
            for r in choices(self.routes,self.side,self.actor,self.peer+'>'+self.side):
                if r[self.peer]['platform']!='codex':continue
                for row in db.execute("SELECT id,sha,kind,body,alert,created,seen,confirmed FROM incoming WHERE id GLOB ? AND seen IS NULL AND alert=1 AND kind='text'",
                                      (self.peer.lower()+r['code']+'*',)):
                    item=self.decode_row(r,self.peer,row)
                    item.pop('text')
                    items.append(dict(item,route=r['name']))
        finally:db.close()
        return sorted(items,key=lambda i:i['created'])
    def dispatch(self,r,ticket,stage,text,requirement=None):
        check(self.actor==r[self.side]['thread'] and r['enabled'],'not_bound_sender')
        key,wire=make(r,self.side,ticket,stage,text)
        print(json.dumps({'id':key,'ticket':ticket}),file=sys.stderr,flush=True)
        old=self.find(r,self.side,key)
        if old:
            check(old['sha']==sha(wire.encode()),'same_stage_different_body')
            old.pop('text')
            return delivery_view(dict(old,reused=True))
        registered=r
        if r.get('delivery',{}).get(self.side+'>'+self.peer)=='probe':
            check(read_live(self.live).get('state')!='stopping','link_stop_requested')
            check(requirement in (None,'native'),'no_downgrade')
            r=self.check_host(r,key,sha(wire.encode()))
        if getattr(self,'registry',None) and registered in self.routes:
            latest,_=managed(read(self.registry))
            check(select(latest,self.side,self.actor,registered['name'])==registered,'binding_changed')
        current=read_live(self.live)
        check(current.get('state')!='stopping','link_stop_requested')
        mode=capability(r,self.side,current,requirement)
        check(current.get('role')==self.side and mode['online'],'link_not_current')
        check(mode['can_send'],'delivery_not_available')
        res=self.call('send','--id',key,'--text',wire)
        check(res['id']==key and res['sha']==sha(wire.encode()) and res['alert']==1,'check_original_no_resend')
        return delivery_view(dict(res,ticket=ticket,reused=False,preflight=r.get('proof')))


def brief(op,data):
    """Small display projection. Validation, original bytes and detailed API stay unchanged."""
    if not isinstance(data,dict):return data
    if op=='take' and data.get('reference_verified'):
        return dict(data,text=data['text'].partition('\n')[2])
    if op=='trace':
        keys=('id','sender','stage','state','confirmed','reply_to','reference_verified')
        return dict(ticket=data['ticket'],route=data['route'],
                    events=[{k:e[k] for k in keys if k in e} for e in data['events']],
                    business_complete=data['business_complete'])
    keys={'send':('id','ticket','delivery_state','reused'),
          'reply':('id','ticket','delivery_state','reused'),
          'sent':('id','ticket','delivery_state'),
          'received':('id','seen','confirmed','reused'),
          'show':('id','ticket','stage','seen','confirmed','sha','text')}.get(op)
    if not keys:return data
    return {k:data[k] for k in keys if k in data}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('op',choices=('version','status','doctor','routes','plan','inbox','show','take','received','send','reply','sent','propose','trace'))
    parser.add_argument('--bytes',type=int,help='original envelope length from a trusted notification')
    for field in ('to','project','id','ticket','stage','text','sha','inventory'):
        parser.add_argument('--'+field)
    parser.add_argument('--platform',choices=PLATFORMS,default='codex')
    parser.add_argument('--direction',choices=('A>B','B>A'))
    parser.add_argument('--require',choices=('native','inbox'))
    parser.add_argument('--probe',action='store_true',help='preflight a supported target without sending chat text')
    parser.add_argument('--brief',action='store_true',help='short result, same checks')
    a=parser.parse_args()
    check(not a.probe or a.op=='plan','probe_is_plan_only')
    if a.op=='version':return dict(version=VERSION)
    if a.op=='propose':
        check(a.inventory,'missing_inventory')
        return propose(read(Path(a.inventory)))
    host=Local(read(HOME))
    if a.op=='status':return host.status()
    if a.op=='doctor':return host.doctor(a.to)
    direction=a.direction or host.side+'>'+host.peer
    if a.op=='routes':
        return dict(role=host.side,sent=False,maintenance=host.maintenance,
                    routes=[dict(name=r['name'],direction=r['directions'],peer=r[host.peer])
                            for r in host.routes if host.actor==r[host.side]['thread'] and r['enabled']],
                    registered=[r['name'] for r in host.routes if r['enabled']] if host.maintenance else [])
    if a.op=='inbox':return host.inbox()
    inbound=a.op in ('show','received') or (a.op=='plan' and direction.startswith(host.peer))
    check(not a.direction or a.op in ('plan','trace'),'direction_only_for_plan_or_trace')
    if a.op=='plan' and a.platform!='codex':
        return dict(state='legacy_disabled' if a.platform=='workbuddy' else 'local_pair_required',
                    platform=a.platform,adapter='local-app-handoff',direction=direction,sent=False)
    if a.id and a.op in ('show','take','received','reply','sent'):
        source=host.side if a.op=='sent' else host.peer
        r=select([e for e in host.routes if a.id.startswith(source.lower()+e['code'])],
                 host.side,host.actor,a.to,a.platform,a.project,inbound=a.op!='sent')
    else:r=select(host.routes,host.side,host.actor,a.to,a.platform,a.project,inbound or (a.op=='trace' and direction.startswith(host.peer)))
    if a.op=='plan':
        if a.probe:
            check(direction=='A>B' and host.side=='A','no_host_adapter')
            r=host.check_host(r)
        return dict(state='registered',role=host.side,peer=r[host.peer],route=r['name'],sent=False,
                    probe=a.probe,preflight=r.get('proof'),
                    valid_until=r.get('native_window',{}).get(direction,{}).get('until'),
                    **capability(r,direction[0],read_live(host.live),a.require))
    if a.op=='trace':
        check(a.ticket,'missing_ticket')
        db=sqlite3.connect(host.db.as_uri()+'?mode=ro',uri=True)
        db.row_factory=sqlite3.Row
        try:
            db.execute('BEGIN')
            return trace(db,r,host.side,a.ticket)
        finally:db.close()
    if a.op=='send':
        check(a.text and not a.id,'missing_message_fields')
        check(not a.text.startswith('原信封 '),'use_reply')
        return host.dispatch(r,a.ticket or topic_id(r,host.side,a.text),a.stage or 'message',a.text,a.require)
    check(a.id,'missing_id')
    if a.op=='take':
        check(not (a.ticket or a.stage or a.text or a.inventory or a.require),'unexpected_fields')
        return host.take(r,a.id,a.sha,a.bytes)
    if a.op=='received':return host.receipt(r,a.id,a.sha)
    row=host.find(r,host.side if a.op=='sent' else host.peer,a.id)
    check(row,'missing_original')
    if a.op=='show':return row
    if a.op=='sent':
        row.pop('text')
        return delivery_view(row)
    check(a.op=='reply' and row['seen'] and a.text and not a.ticket,'unread_or_missing_fields')
    return host.dispatch(r,row['ticket'],a.stage or 'r-'+a.id,
        f"原信封 {a.id}，{row['bytes']}B，SHA256 {row['sha']}\n"+a.text,a.require)


if __name__=='__main__':
    try:
        result=main()
        if '--brief' in sys.argv[2:]:
            result=brief(sys.argv[1],result)
            print(json.dumps(result,ensure_ascii=False,separators=(',',':')))
        else:print(json.dumps(result,ensure_ascii=False))
    except Exception as ex:
        error=str(ex) if type(ex) is ValueError and re.fullmatch('[a-z_]+',str(ex)) else type(ex).__name__
        print(json.dumps({'error':error,'resend':False}))
        sys.exit(1)
