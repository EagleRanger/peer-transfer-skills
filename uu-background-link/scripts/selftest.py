"""Offline contract and identity tests; no access to installed chats or network."""
import json
import unittest
import time
import sqlite3
from pathlib import Path
from copy import deepcopy
import uu_link as u

def pair():
    return dict(name='DEMO',code='05644',enabled=True,directions=['A>B','B>A'],
                A=dict(thread='1'*8+'-1111-1111-1111-'+'1'*12,platform='codex',title='【项目】Skill管理',project='X:/demo'),
                B=dict(thread='2'*8+'-2222-2222-2222-'+'2'*12,platform='codex',title='【项目】skill管理',project='Y:/demo'))


class Contract(unittest.TestCase):
    def test_receipt_states(self):
        for val,want in [({},'submitted'),({'delivered':'a'},'mailbox_delivered'),({'observed':'b'},'peer_read')]:
            view=u.delivery_view(val)
            self.assertEqual(view['delivery_state'],want)
            self.assertFalse(view['native_receipt_verified'])
    def test_text_only_idempotency(self):
        r=pair()
        msg='请复核这条消息'
        ticket=u.topic_id(r,'A',msg)
        self.assertEqual(ticket,u.topic_id(r,'A',msg))
        self.assertNotEqual(ticket,u.topic_id(r,'B',msg))
        self.assertNotEqual(ticket,u.topic_id(r,'A',msg+'改'))
        event,wire=u.make(r,'A',ticket,'message',msg)
        reply,body=u.make(r,'B',ticket,'r-'+event,'收到')
        self.assertNotEqual(event,reply)
        self.assertEqual(u.parse(r,'B',reply,body.encode(),u.sha(body.encode()))['ticket'],ticket)
    def test_short_lived_owner(self):
        r=pair()
        r['delivery']={'A>B':'native'}
        w={'sid':'c'*32,'target':r['B']['thread'],'until':int(time.time())+90}
        r['native_window']={'A>B':w}
        live=dict(state='online',utc_s=time.time(),sid=w['sid'])
        self.assertTrue(u.capability(r,'A',live)['can_send'])
        self.assertFalse(u.capability(r,'A',dict(live,sid='d'*32))['can_send'])
        w['until']=int(time.time())-1
        self.assertFalse(u.capability(r,'A',live)['can_send'])
    def test_modes(self):
        r=pair()
        r['delivery']={'A>B':'inbox','B>A':'native'}
        live=dict(state='online',utc_s=time.time())
        self.assertTrue(u.capability(r,'B',live)['can_send'])
        self.assertFalse(u.capability(r,'A',live)['can_send'])
        self.assertTrue(u.capability(r,'A',live,'inbox')['can_send'])
        self.assertFalse(u.capability(r,'A',dict(live,utc_s=1),'inbox')['can_send'])
    def test_history(self):
        db=sqlite3.connect(':memory:')
        db.row_factory=sqlite3.Row
        try:
            for t in ('incoming','outgoing'):
                db.execute('create table '+t+'(id,sha,kind,alert,body,created,delivered,observed,seen,confirmed)')
            r=pair()
            k='a'*32
            first,body=u.make(r,'B',k,'hello','private')
            raw=body.encode()
            db.execute("insert into incoming values(?,?,'text',1,?,1,null,null,2,3)",(first,u.sha(raw),raw))
            for correct in (True,False):
                db.execute('delete from outgoing')
                ref=u.sha(raw) if correct else '0'*64
                eid,text=u.make(r,'A',k,'ack',f'原信封 {first}，{len(raw)}B，SHA256 {ref}\nreply')
                db.execute("insert into outgoing values(?,?,'text',1,?,4,5,6,null,null)",(eid,u.sha(text.encode()),text.encode()))
                if correct:
                    result=u.trace(db,r,'A',k)
                    self.assertTrue(result['events'][1]['reference_verified'])
                    self.assertNotIn('private',str(result))
                    self.assertFalse(u.trace(db,r,'A','b'*32)['events'])
                else:
                    with self.assertRaises(ValueError):u.trace(db,r,'A',k)
        finally:db.close()
    def test_manifest(self):
        base=Path(__file__).resolve().parents[1]
        manifest=u.read(base/'manifest.json')
        self.assertEqual(manifest['version'],u.VERSION)
        for name,h in manifest['files'].items():
            p=(base/name).resolve()
            self.assertTrue(p.is_relative_to(base))
            self.assertEqual(u.sha(p.read_bytes()),h)
    def test_each_direction(self):
        r=pair()
        for side in 'AB':
            k,s=u.make(r,side,'a'*32,'ok','正文\n核对')
            raw=s.encode()
            self.assertEqual(u.parse(r,side,k,raw,u.sha(raw))['text'],'正文\n核对')
            self.assertEqual(u.make(r,side,'a'*32,'ok','正文\n核对')[0],k)
            with self.assertRaises(ValueError):u.parse(r,u.PEER[side],k,raw,u.sha(raw))
            with self.assertRaises(ValueError):u.parse(r,side,k,raw+b'x',u.sha(raw))
            with self.assertRaises(ValueError):u.parse(r,side,'c'*32,raw,u.sha(raw))
    def test_identity(self):
        r=pair()
        for side in 'AB':
            ident=r[side]['thread']
            self.assertEqual(u.select([r],side,ident,'skill管理'),r)
            with self.assertRaises(ValueError):u.select([r],side,'other','DEMO')
            with self.assertRaises(ValueError):u.select([r,r],side,ident,'skill管理')
            with self.assertRaises(ValueError):u.select([r],side,ident,'DEMO','codex','other')
        with self.assertRaises(ValueError):u.checked(dict(version=1,routes=[r,r]))
        self.assertEqual(u.checked(dict(version=1,routes=[r])),[r])
    def test_direction(self):
        r=pair()
        r['directions']=['A>B']
        with self.assertRaises(ValueError):u.make(r,'B','a'*32,'yes','test')
        with self.assertRaises(ValueError):u.make(r,'A','a'*32,'no\nheader','test')
        r['B']['platform']='dsh'
        with self.assertRaises(ValueError):u.make(r,'A','a'*32,'yes','test')
    def test_matching(self):
        r=pair()
        entries=[dict(r[k],side=k,project_key='team',archived=False) for k in 'AB']
        self.assertEqual(u.propose(entries)[0]['state'],'candidate')
        self.assertFalse(u.propose(entries)[0]['enabled'])
        self.assertEqual(u.propose(entries+[entries[0]])[0]['state'],'ambiguous')
        entries[1]['archived']=True
        self.assertEqual(u.propose(entries)[0]['state'],'missing')
        entries[1].update(archived=False,project_key='other')
        self.assertTrue(all(i['state']=='missing' for i in u.propose(entries)))


class HostContract(unittest.TestCase):
    def setUp(self):
        self.m=u.runtime()
        self.b=self.m.DeliveryBook(':memory:')
        self.addCleanup(self.b.close)
        self.r=pair()
        self.sid='a'*32
        self.now=1000
        self.owner=self.b.acquire(self.r,'run1',1100,self.now)
        self.e,wire=u.make(self.r,'A','2'*32,'s','hello')
        self.body=wire.encode()

    def offer(self,plan=False,**kw):
        args=() if plan else (self.e,u.sha(self.body))
        q=self.m.request(self.r,self.sid,self.now,*args)
        raw=json.dumps(q).encode()
        caps=dict(supported=True,available=True,reason='ready',scope='turn')
        caps.update(kw)
        a=self.b.answer(self.owner,self.r,self.sid,q,raw,self.now,**caps)
        return q,raw,a

    def test_fresh_and_old(self):
        q,raw,a=self.offer(plan=True)
        self.assertIsNone(self.b.get(self.e))
        self.assertTrue(self.m.proof(q,raw,a,self.sid,1001)['ready'])
        with self.assertRaises(ValueError):self.m.proof(q,raw,a,self.sid,1021)
        q,raw,a=self.offer(plan=True)
        self.assertFalse(self.m.proof(q,raw,dict(a,until=1013),self.sid,1001)['ready'])
        for change in [dict(queue=True),dict(generation=0),dict(scope='unknown'),dict(sid='c'*32),
                       dict(target='other'),dict(nonce='0'*16),dict(until=1100),dict(available=1)]:
            with self.assertRaises(ValueError):
                self.m.proof(q,raw,dict(a,**change),self.sid,1001)
        with self.assertRaises(ValueError):self.m.proof(q,raw,a,self.sid,1040)

    def test_missing_observation(self):
        for kw in [dict(available=None),dict(supported=False),dict(scope='unknown'),dict(reason='paused')]:
            q,raw,a=self.offer(**kw)
            self.assertFalse(self.m.proof(q,raw,a,self.sid,1001)['ready'])
            self.assertIsNone(self.b.get(self.e))

    def test_sibling_and_stale_writer(self):
        r=dict(self.r,name='OTHER',code='05645')
        b=self.b.acquire(r,'run1',1100,1000)
        with self.assertRaises(ValueError):self.b.acquire(r,'run2',1170,1010)
        self.b.update(self.owner,0,1011)
        new=self.b.acquire(self.r,'run2',1170,1012)
        for n in (0,1150):
            with self.assertRaises(ValueError):self.b.update(self.owner,n,1013)
        self.assertTrue(self.m.exact_live_lease(self.b.current('OTHER'),b,1013))
        self.assertTrue(self.m.exact_live_lease(self.b.current('DEMO'),new,1013))

    def test_claim_once_and_receipt(self):
        self.offer()
        for sid,body,at in [('c'*32,self.body,1003),(self.sid,b'bad',1002),(self.sid,self.body,1036)]:
            with self.assertRaises(ValueError):self.b.claim(self.owner,self.r,sid,self.e,body,at,'t')
        self.b.claim(self.owner,self.r,self.sid,self.e,self.body,1004,'t')
        with self.assertRaises(ValueError):self.b.claim(self.owner,self.r,self.sid,self.e,self.body,1005,'t')
        self.assertEqual(self.b.get(self.e)['state'],'unconfirmed')
        with self.assertRaises(ValueError):self.b.confirm(self.owner,self.r,self.e,'other','item',1006)
        self.b.confirm(self.owner,self.r,self.e,'t','item',1007)
        self.assertEqual(self.b.get(self.e)['state'],'received')
        self.assertEqual(self.offer()[-1]['reason'],'already_reserved')

    def test_target_and_turn(self):
        s=('owner','turn',1,True)
        self.assertEqual(self.m.same_target(s,s),'turn')
        for x in [('other','turn',1,True),('owner','new',1,True),('owner','turn',2,True),('owner','turn',1,False)]:
            with self.assertRaises(ValueError):self.m.same_target(s,x)


    def test_no_reservation_before_body(self):
        q,raw,a=self.offer()
        self.assertTrue(a['available'])
        self.assertIsNone(self.b.get(self.e))
        q2,_,second=self.offer()
        self.assertNotEqual(q['id'],q2['id'])
        self.assertTrue(second['available'])
        self.now+=40
        self.assertTrue(self.offer()[-1]['available'])
        self.b.update(self.owner,0,self.now+1)
        self.now+=2
        self.owner=self.b.acquire(self.r,'next',1200,self.now)
        self.sid='b'*32
        self.assertTrue(self.offer()[-1]['available'])
        self.assertIsNone(self.b.get(self.e))
        self.b.claim(self.owner,self.r,self.sid,self.e,self.body,self.now+1,None)
        self.assertEqual(self.offer()[-1]['reason'],'already_reserved')
        self.assertEqual(self.b.get(self.e)['state'],'unconfirmed')

    def test_legacy_protection(self):
        for state in ('offered','received','unconfirmed'):
            self.b.db.execute('INSERT OR REPLACE INTO cap2_intent VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (self.e,u.sha(self.body),self.r['name'],self.m.route_key(self.r),self.sid,
                 1,900,state,'old',None,None))
            ready=self.offer()[-1]['available']
            if state=='offered':
                self.assertTrue(ready)
                self.b.claim(self.owner,self.r,self.sid,self.e,self.body,self.now+1,'actual')
                self.assertEqual(self.b.get(self.e)['turn'],'actual')
            else:
                self.assertFalse(ready)
                with self.assertRaises(ValueError):self.b.claim(self.owner,self.r,self.sid,self.e,self.body,self.now+1,'actual')

    def test_short_result(self):
        result=u.brief('send',dict(id=self.e,ticket='f'*32,delivery_state='submitted',
                                   text='do not echo',reused=False,preflight={'proof':True}))
        self.assertEqual(set(result),{'id','ticket','delivery_state','reused'})
        self.assertEqual(result['id'],self.e)


class FastReceipt(unittest.TestCase):
    def test_conflict_fenced(self):
        o=pair()
        r=dict(o,name='SECOND',code='05677',A=dict(o['A'],thread='3'*8+o['A']['thread'][8:]))
        ok,blocked=u.managed(dict(version=1,routes=[o,r,r]))
        self.assertEqual(ok,[o])
        self.assertEqual(blocked,['SECOND'])
        with self.assertRaises(ValueError):u.managed(dict(version=1,routes=[o,o]))

    def test_fast_receipt(self):
        import os,tempfile
        from unittest.mock import patch
        r=pair()
        obj=u.Local.__new__(u.Local)
        obj.side='B';obj.peer='A';obj.actor=r['B']['thread']
        raw='原信封 '+'b'*32+'，3B，SHA256 '+'3'*64+'\n结果'
        x=dict(id='a'*32,bytes=104,sha='1'*64,ticket='5'*32,stage='reply',text=raw,seen=None)
        parent=dict(ticket=x['ticket'],bytes=3,sha='3'*64)
        obj.find=lambda r,s,k:x if s=='A' else parent
        calls=[]
        def mark(cmd,key,h):
            calls.append(key)
            x['seen']='now'
            return dict(id=key,seen='now',sha=h)
        obj.call=mark
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'CODEX_THREAD_ID':obj.actor}):
            obj.db=Path(d)/'mail.db'
            obj.registry=Path(d)/'routes.json'
            obj.registry.write_text(json.dumps(dict(version=1,routes=[r])),encoding='utf8')
            with self.assertRaises(ValueError):obj.take(r,x['id'],x['sha'],9)
            with self.assertRaises(ValueError):obj.take(r,x['id'],'e'*64,104)
            parent['bytes']=2
            with self.assertRaises(ValueError):obj.take(r,x['id'],x['sha'],104)
            parent['bytes']=3
            self.assertEqual(calls,[])
            res=obj.take(r,x['id'],x['sha'],104)
            self.assertTrue(res['reference_verified'])
            self.assertEqual(u.brief('take',res)['text'],'结果')
            self.assertNotIn('text',obj.take(r,x['id'],x['sha'],104))
            self.assertEqual(calls,[x['id']])


from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
import sys, time
class PathPlans(unittest.TestCase):
    def plan(self, routes,side,project,to=None,actor=None):
        role=side;peer=u.PEER[side]
        args=['uu_link.py','plan','--project',project]
        if to:args+=['--to',to]
        reg=u.checked(dict(version=1,routes=routes))
        host=SimpleNamespace(side=role,peer=peer,actor=actor or routes[0][side]['thread'],routes=reg)
        with patch.object(sys,'argv',args),patch.object(u,'read',return_value={}),patch.object(u,'Local',return_value=host),patch.object(u,'read_live',return_value=dict(state='online',utc_s=time.time())),patch.object(u.subprocess,'run',side_effect=AssertionError('no command')) as child:
            host.live=None
            out=u.main()
        self.assertEqual(child.call_count,0)
        self.assertIs(out['sent'],False);self.assertIs(out['native_receipt_verified'],False)
        return out['route']
    def route(self,target,side='B'):
        r=pair();r[side]['project']=target
        return r
    def test_slash_ab(self):
        self.assertEqual(self.plan([self.route('X:/project/a')],'A',r'X:\project\a'),'DEMO')
    def test_slash_ba(self):
        self.assertEqual(self.plan([self.route(r'X:\project\a','A')],'B','X:/project/a/'),'DEMO')
    def test_ascii_case(self):
        self.assertEqual(self.plan([self.route('X:/Project/Name')],'A','x:/project/name'),'DEMO')
    def test_exact_unicode(self):
        self.assertEqual(self.plan([self.route('X:/Project-Ａ')],'A','X:/Project-Ａ'),'DEMO')
    def test_wrong_width(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route('X:/Project-A')],'A','X:/Project-Ａ')
    def test_distinct_width_same_title(self):
        a=self.route('X:/Project-A');b=self.route('X:/Project-Ａ')
        b.update(name='OTHER',code='05645');b['B']['thread']='3'*8+'-3333-3333-3333-'+'3'*12
        self.assertEqual(self.plan([a,b],'A','X:/Project-Ａ','skill管理'),'OTHER')
        self.assertEqual(self.plan([a,b],'A','x:/Project-a','skill管理'),'DEMO')
    def test_ambiguous_aliases(self):
        a=self.route('X:/Project-A');b=self.route(r'X:\Project-A')
        b.update(name='OTHER',code='05645');b['B']['thread']='3'*8+'-3333-3333-3333-'+'3'*12
        with self.assertRaisesRegex(ValueError,'ambiguous_pair'):
            self.plan([a,b],'A',r'X:\Project-A')
    def test_distinct_drive(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route('X:/project')],'A','Y:/project')
    def test_no_lexical_dot_collapse(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route('X:/project')],'A','X:/other/../project')
    def test_nonwindows_literal(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route('/Project')],'A','/project')
    def test_extended_namespace_literal(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route(r'\\?\X:\Project')],'A',r'\\?\X:\project')
    def test_bound_actor_still_required(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route('X:/Project')],'A','X:/Project',actor='other')
    def test_wrong_target_still_rejected(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route('X:/Project')],'A','X:/Project',to='OTHER')
    def test_receipt_path_stays_exact(self):
        before=self.route('X:/Project');after=deepcopy(before);after['B']['project']=r'X:\Project'
        self.assertFalse(u.same_receipt_binding(before,after,'A>B'))
    def test_project_empty(self):
        with self.assertRaisesRegex(ValueError,'bad_project_path'):
            self.plan([self.route('X:/Project')],'A','')
    def test_unc_literal(self):
        with self.assertRaisesRegex(ValueError,'not_bound'):
            self.plan([self.route(r'\\remote\path')],'A','//remote/path')

import os, tempfile

class ReceiptDisplay(unittest.TestCase):
    def setup_host(self,side='A'):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);self.r=pair();self.root=root
        self.host=u.Local.__new__(u.Local);self.host.side=side;self.host.peer=u.PEER[side]
        self.host.actor=self.r[side]['thread'];self.host.routes=[self.r]
        self.host.db=root/'mail.sqlite3';self.host.registry=root/'routes.json'
        self.host.registry.write_text(json.dumps(dict(version=1,routes=[self.r])),encoding='utf8')
        self.cfg=root/'host.json';self.cfg.write_text('{}',encoding='utf8')
        self.db=sqlite3.connect(self.host.db)
        self.addCleanup(self.db.close)
        for t in ('incoming','outgoing'):
            self.db.execute('create table '+t+'(id,sha,kind,alert,body,created,delivered,observed,seen,confirmed)')
        self.ticket='f'*32
        self.key,body=u.make(self.r,self.host.peer,self.ticket,'result','synthetic received body')
        raw=body.encode();self.digest=u.sha(raw);self.n=len(raw)
        self.db.execute("insert into incoming values(?,?,'text',1,?,'1',null,null,null,null)",(self.key,self.digest,raw))
        self.db.commit();self.calls=[]
        def mark(cmd,k,h):
            self.assertEqual((cmd,k,h),('received',self.key,self.digest));self.calls.append(k)
            self.db.execute("update incoming set seen=coalesce(seen,'2') where id=?",(k,))
            self.db.commit()
            a=self.db.execute("select seen,confirmed from incoming where id=?",(k,)).fetchone()
            return dict(id=k,sha=h,seen=a[0],confirmed=a[1])
        self.host.call=mark
    def cli(self,op,*args):
        with patch.object(sys,'argv',['uu_link.py',op,*args,'--brief']),patch.object(u,'HOME',self.cfg),patch.object(u,'Local',return_value=self.host),patch.dict(os.environ,{'CODEX_THREAD_ID':self.host.actor}),patch.object(u.subprocess,'run',side_effect=AssertionError('no network')):
            return u.brief(op,u.main())
    def take(self):return self.cli('take','--id',self.key,'--sha',self.digest,'--bytes',str(self.n))
    def show(self):return self.cli('show','--id',self.key)
    def trace(self):return self.cli('trace','--ticket',self.ticket)['events']
    def received(self):return self.cli('received','--id',self.key,'--sha',self.digest)
    def confirm(self):
        self.db.execute("update incoming set confirmed='3' where id=? and seen is not null",(self.key,));self.db.commit()
    def test_trace_pending_vs_confirmed(self):
        self.setup_host();self.take();pending=self.trace()[0];self.confirm();done=self.trace()[0]
        self.assertEqual((pending['state'],done['state']),('read','read'))
        self.assertIn('confirmed',pending);self.assertIsNone(pending['confirmed']);self.assertEqual(done['confirmed'],'3')
        self.assertEqual(len(self.calls),1)
    def test_take_first_pending(self):
        self.setup_host();a=self.take()
        self.assertEqual(a['text'],'synthetic received body');self.assertEqual(a['seen'],'2');self.assertIn('confirmed',a);self.assertIsNone(a['confirmed']);self.assertEqual(len(self.calls),1)
    def test_take_reused_pending(self):
        self.setup_host();self.take();a=self.take()
        self.assertTrue(a['reused']);self.assertEqual(a['action'],'do_not_replay');self.assertNotIn('text',a)
        self.assertIn('confirmed',a);self.assertIsNone(a['confirmed']);self.assertEqual(len(self.calls),1)
    def test_take_reused_confirmed(self):
        self.setup_host('B');self.take();self.confirm();a=self.take()
        self.assertEqual(a['confirmed'],'3');self.assertTrue(a['reused']);self.assertNotIn('text',a);self.assertEqual(len(self.calls),1)
    def test_receipt_manual_pending(self):
        self.setup_host();a=self.received()
        self.assertIn('confirmed',a);self.assertIsNone(a['confirmed']);self.assertEqual(a['seen'],'2');self.assertEqual(len(self.calls),1)
    def test_receipt_manual_recheck(self):
        self.setup_host();self.received();self.confirm();a=self.received()
        self.assertEqual(a['confirmed'],'3');self.assertTrue(a['reused']);self.assertEqual(len(self.calls),1)
    def test_show_readback_priority(self):
        self.setup_host();self.take();a=self.show();self.confirm();b=self.show()
        self.assertEqual(a['text'],b['text']);self.assertIn('confirmed',a);self.assertIsNone(a['confirmed']);self.assertEqual(b['confirmed'],'3');self.assertEqual(len(self.calls),1)
    def test_unread_stays_unread(self):
        self.setup_host();r=self.trace()[0]
        self.assertEqual(r['state'],'inbox');self.assertIn('confirmed',r);self.assertIsNone(r['confirmed']);self.assertEqual(self.calls,[])
    def test_wrong_digest_no_mark(self):
        self.setup_host()
        with self.assertRaisesRegex(ValueError,'notice_mismatch'):self.cli('take','--id',self.key,'--sha','0'*64,'--bytes',str(self.n))
        self.assertEqual(self.calls,[])
    def test_outgoing_state_unchanged(self):
        self.setup_host()
        self.db.execute('delete from incoming');k,body=u.make(self.r,'A',self.ticket,'dispatch','synthetic outgoing')
        raw=body.encode();self.db.execute("insert into outgoing values(?,?,'text',1,?,'1','2','3',null,null)",(k,u.sha(raw),raw));self.db.commit()
        r=self.trace()[0]
        self.assertEqual(r['state'],'read');self.assertNotIn('confirmed',r);self.assertEqual(self.calls,[])

if __name__=='__main__':unittest.main()
