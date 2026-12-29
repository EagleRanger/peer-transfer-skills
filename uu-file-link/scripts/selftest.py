"""Temporary local A/B, no UU session, no external hosts or real keys."""
from pathlib import Path
import contextlib
import json
import secrets
import socket
import tempfile
import threading
import time

import link as l


def verify(ok):
    if not ok:
        raise RuntimeError('local verification failed')


def reject(op):
    try:
        op()
    except (l.Problem, ValueError, OSError):
        return
    raise RuntimeError('expected rejection')


def eventually(test):
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        if test():return
        time.sleep(.04)
    raise TimeoutError('local loopback test timeout')


def test():
    with tempfile.TemporaryDirectory() as tmp,contextlib.ExitStack() as stack:
        a,b=[(Path(tmp)/s).resolve() for s in ('A','B')]
        pw={d:secrets.token_urlsafe(26) for d in (a,b)}
        with socket.socket() as x,socket.socket() as y:
            for s in (x,y):s.bind(('127.0.0.1',0))
            ports=(x.getsockname()[1],y.getsockname()[1])
        ida=l.initialize(a,'A',*ports,pw[a])
        idb=l.initialize(b,'B',*ports,pw[b])
        reject(lambda:l.initialize(a,'A',*ports,pw[a]))
        reject(lambda:l.pair(a,b/'identity.pem','0'*64))
        reject(lambda:l.pair(a,a/'identity.pem',ida['sha256']))
        for d,other,peer in [(a,b,idb),(b,a,ida)]:
            l.pair(d,other/'identity.pem',peer['sha256'])
        for name in ['../other','NUL.txt','file:stream','a\\b','x.']:
            reject(lambda name=name:l.safe(name))
        dbs={d:stack.enter_context(contextlib.closing(l.db_open(d))) for d in (a,b)}
        workers=[]
        errors=[]
        def launch(lane):
            stop=threading.Event()
            def worker(d,server):
                try:l.serve(d,lane,l.tls(d,server,pw[d]),stop,.06)
                except Exception as e:errors.append(type(e).__name__)
            for d in ((a,b) if lane=='main' else (b,a)):
                thread=threading.Thread(target=worker,args=(d,d==(a if lane=='main' else b)),daemon=True)
                workers.append((thread,stop))
                thread.start()
            eventually(lambda:all(l.online(db,lane) for db in dbs.values()))
            return stop

        def check_transfer(src,dst,lane):
            name='小样 one.txt'
            raw=secrets.token_bytes(4097)
            a_db,b_db=dbs[src],dbs[dst]
            row=l.queue(a_db,name,raw,lane)
            eid=row['id']
            l.queue(a_db,name,raw,lane,eid)
            reject(lambda:l.queue(a_db,name,raw+b'!',lane,eid))
            def sent():
                return a_db.execute("SELECT * FROM sent WHERE id=?",(eid,)).fetchone()
            eventually(lambda:sent()['delivered'])
            verify(not sent()['saved'])
            ready=l.export(b_db,dst,eid)
            verify(Path(ready['saved']).read_bytes()==raw)
            eventually(lambda:sent()['saved'])
            verify(b_db.execute("SELECT count(*) FROM inbox WHERE id=?",(eid,)).fetchone()[0]==1)
            Path(ready['saved']).write_bytes(b'local edit')
            reject(lambda:l.export(b_db,dst,eid))
            verify(Path(ready['saved']).read_bytes()==b'local edit')
        try:
            main_stop=launch('main')
            check_transfer(a,b,'main')
            check_transfer(b,a,'main')
            launch('reverse')
            check_transfer(a,b,'reverse')
            check_transfer(b,a,'reverse')
            main_stop.set()
            eventually(lambda:all(not l.online(db,'main') for db in dbs.values()))
            check_transfer(a,b,'auto')
            launch('main')
            check_transfer(b,a,'auto')
        finally:
            for _,stop in workers:stop.set()
            for t,_ in workers:t.join(4)
        verify(not errors and not any(t.is_alive() for t,_ in workers))
    return {'passed':True,'copies':6,'mode':'temporary loopback TLS only','uu_verified':False}


if __name__=='__main__':
    print(json.dumps(test()))
