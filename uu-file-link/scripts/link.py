"""Paired, loopback-only file mailbox. A user must explicitly start each instance."""
import argparse
import base64
import contextlib
import datetime as dt
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import ssl
import struct
import sys
import tempfile
import threading
import time

HOME = Path(os.environ.get('UU_FILE_HOME', Path.home()/'.peer-transfer'/'uu')).expanduser().resolve()
LIMIT = 16 * 1024 * 1024
LANES = ('main','reverse')


class Problem(Exception):
    pass


def need(ok, reason):
    if not ok:
        raise Problem(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def is_id(s, width=32):
    return isinstance(s,str) and len(s)==width and re.fullmatch('[0-9a-f]+',s) is not None


def safe(name):
    need(isinstance(name,str) and name and len(name.encode()) <= 200
         and name == Path(name).name and not re.search(r'[<>:"/\\|?*\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]',name)
         and not name.endswith(('.', ' '))
         and not re.match(r'(?i)^(?:aux|nul|prn|con|com[1-9]|lpt[1-9])(?:\.|$)',name), '不安全的文件名')
    return name


def new_file(path, data):
    fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_BINARY',0),0o600)
    with os.fdopen(fd,'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def read_config(root):
    cfg=json.loads((root/'settings.json').read_text('utf8'))
    need(cfg['role'] in ('A','B') and cfg['main']!=cfg['reverse']
         and all(type(cfg[k]) is int and 1024<=cfg[k]<=65535 for k in LANES),'配置有误')
    return cfg


def certificate_info(pem):
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    need(len(pem)<8192 and pem.count(b'-----BEGIN ')==1 and b'PRIVATE' not in pem,'只接受单张公证书')
    cert=x509.load_pem_x509_certificate(pem)
    need(cert.not_valid_before_utc<=dt.datetime.now(dt.timezone.utc)<cert.not_valid_after_utc,'证书未生效或已过期，先校时')
    names=cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
    need(names in (['peer-a.invalid'],['peer-b.invalid']),'不是本工具的角色证书')
    return names[0][5].upper(),digest(cert.public_bytes(Encoding.DER)),cert.public_bytes(Encoding.PEM)


def initialize(root, role, main, reverse, password):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID,NameOID
    need(role in ('A','B') and main!=reverse and all(1024<=n<=65535 for n in (main,reverse)),'两端口须不同且在 1024–65535 之间')
    need(len(password)>=12,'私钥口令至少 12 个字符')
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    need(not any((root/n).exists() for n in ('settings.json','local.key','identity.pem','paired.json','mail.db')),'已有身份或队列，勿重复初始化')
    key=ec.generate_private_key(ec.SECP256R1())
    host='peer-'+role.lower()+'.invalid'
    subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,host)])
    now=dt.datetime.now(dt.timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
          .public_key(key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now-dt.timedelta(minutes=10)).not_valid_after(now+dt.timedelta(days=365))
          .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
          .add_extension(x509.KeyUsage(True,False,False,False,False,False,False,False,False),critical=True)
          .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH,ExtendedKeyUsageOID.CLIENT_AUTH]),critical=False)
          .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]),critical=False)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
          .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()),critical=False)
          .sign(key,hashes.SHA256()))
    encrypted=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(password.encode()))
    new_file(root/'local.key',encrypted)
    new_file(root/'identity.pem',cert.public_bytes(serialization.Encoding.PEM))
    new_file(root/'settings.json',json.dumps(dict(role=role,main=main,reverse=reverse)).encode())
    return identity(root)


def identity(root):
    role,pin,_=certificate_info((root/'identity.pem').read_bytes())
    need(read_config(root)['role']==role,'本机角色与公证书不符')
    return dict(role=role,public_certificate=str(root/'identity.pem'),sha256=pin)


def pair(root, peer_file, expected):
    cfg=read_config(root)
    role,pin,pem=certificate_info(peer_file.read_bytes())
    need(role!=cfg['role'],'对端与本机角色不能相同')
    need(pin==expected.strip().lower(),'指纹不符，请经独立可信渠道核验')
    data=dict(role=role,sha256=pin,certificate=pem.decode('ascii'))
    target=root/'paired.json'
    if target.exists():
        need(json.loads(target.read_text('utf8'))==data,'已绑定其他身份，不覆盖')
    else:
        new_file(target,json.dumps(data).encode())
    return dict(paired=role,sha256=pin)


def tls(root,server,password):
    peer=json.loads((root/'paired.json').read_text('utf8'))
    role,pin,pem=certificate_info(peer['certificate'].encode('ascii'))
    need(role!=identity(root)['role'] and peer['sha256']==pin and role==peer['role'],'配对文件不一致')
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    ctx.verify_mode=ssl.CERT_REQUIRED
    ctx.load_verify_locations(cadata=pem.decode('ascii'))
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_cert_chain(root/'identity.pem',root/'local.key',password=password.encode())
    return ctx,pin,'peer-'+role.lower()+'.invalid'


def db_open(root):
    sql=sqlite3.connect(root/'mail.db',timeout=8)
    sql.row_factory=sqlite3.Row
    sql.execute('PRAGMA journal_mode=WAL')
    sql.execute('PRAGMA synchronous=FULL')
    sql.executescript("""
    CREATE TABLE IF NOT EXISTS sent(
      id TEXT PRIMARY KEY,name TEXT,sha TEXT,body BLOB,via TEXT,created REAL,delivered REAL,saved REAL);
    CREATE TABLE IF NOT EXISTS inbox(
      id TEXT PRIMARY KEY,name TEXT,sha TEXT,body BLOB,arrived REAL,saved REAL,confirmed REAL);
    CREATE TABLE IF NOT EXISTS state(
      lane TEXT PRIMARY KEY,phase TEXT,session TEXT,seq INTEGER,at REAL);
    """)
    return sql


def queue(db,name,data,via='auto',eid=None):
    safe(name)
    eid=eid or secrets.token_hex(16)
    need(is_id(eid) and 0<len(data)<=LIMIT and via in ('auto',*LANES),'请检查 ID、通道和文件大小')
    h=digest(data)
    with db:
        db.execute("INSERT OR IGNORE INTO sent VALUES(?,?,?,?,?,?,NULL,NULL)",(eid,name,h,data,via,time.time()))
        row=db.execute("SELECT name,sha,via FROM sent WHERE id=?",(eid,)).fetchone()
        need(tuple(row)==(name,h,via),'同一 ID 对应不同的原件或通道，已拒绝')
    return dict(id=eid,name=name,sha256=h,bytes=len(data),via=via)


def export(db,root,eid):
    need(is_id(eid),'ID 格式不正确')
    row=db.execute("SELECT * FROM inbox WHERE id=?",(eid,)).fetchone()
    need(row and digest(row['body'])==row['sha'],'原件缺失或摘要不符')
    directory=root/'inbox'/eid
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    need(directory.resolve()==directory,'收件位置不是本地普通目录')
    target=directory/safe(row['name'])
    if not target.exists():
        new_file(target,row['body'])
    need(not target.is_symlink() and target.is_file() and target.stat().st_size==len(row['body'])
         and digest(target.read_bytes())==row['sha'],'导出验证失败，保留现有文件')
    with db:
        db.execute("UPDATE inbox SET saved=coalesce(saved,?) WHERE id=?",(time.time(),eid))
    return dict(id=eid,sha256=row['sha'],saved=str(target))


def state(db,lane,phase,sid=None,seq=0):
    with db:
        db.execute('INSERT OR REPLACE INTO state VALUES(?,?,?,?,?)',(lane,phase,sid,seq,time.time()))


def online(db,lane):
    row=db.execute("SELECT * FROM state WHERE lane=?",(lane,)).fetchone()
    return bool(row and row['phase']=='online' and 0<=time.time()-row['at']<=12)


def offer(db,lane,sid,seq,ack=None,confirm=None):
    preferred='main' if online(db,'main') else lane
    r=db.execute("SELECT * FROM sent WHERE delivered IS NULL AND (via=? OR (via='auto' AND ?=?)) ORDER BY rowid LIMIT 1",
                 (lane,lane,preferred)).fetchone()
    saved=db.execute("SELECT id,sha FROM inbox WHERE saved IS NOT NULL AND confirmed IS NULL ORDER BY rowid LIMIT 1").fetchone()
    raw=r['body'] if r else b''
    if r:need(digest(raw)==r['sha'],'待发数据损坏')
    return dict(v=1,lane=lane,sid=sid,seq=seq,ack=ack,confirm=confirm,
                item=[r['id'],r['name'],r['sha']] if r else None,
                saved=list(saved) if saved else None),raw


def send_frame(sock,packet,data):
    hdr=json.dumps(packet,separators=(',',':')).encode('utf8')
    need(0<len(hdr)<=8192 and len(data)<=LIMIT,'报文过大')
    sock.sendall(struct.pack('!II',len(hdr),len(data))+hdr)
    if data:sock.sendall(data)


def exact(sock,n):
    out=bytearray()
    while len(out)<n:
        buf=sock.recv(min(65536,n-len(out)))
        if not buf:raise EOFError
        out.extend(buf)
    return bytes(out)


def get_frame(sock):
    size,n=struct.unpack('!II',exact(sock,8))
    need(0<size<=8192 and n<=LIMIT,'报文长度不合法')
    return json.loads(exact(sock,size).decode('utf8')),exact(sock,n)


def accept(db,msg,raw,lane,sid,seq,waiting=None,seen=None):
    need(type(msg) is dict and msg.get('v')==1 and msg.get('lane')==lane and
         is_id(msg.get('sid')) and (sid is None or msg['sid']==sid) and msg.get('seq')==seq,'会话不一致')
    need(msg.get('ack')==waiting and msg.get('confirm')==seen,'回执不对应')
    item=msg.get('item')
    saved=msg.get('saved')
    if saved is not None:
        need(type(saved) is list and len(saved)==2 and is_id(saved[0]) and is_id(saved[1],64),'保存回执无效')
    if item is not None:
        need(type(item) is list and len(item)==3 and is_id(item[0]) and is_id(item[2],64)
             and 0<len(raw)<=LIMIT and digest(raw)==item[2],'文件摘要不符')
        safe(item[1])
    else:
        need(raw==b'','无主数据')
    with db:
        if item:
            db.execute("INSERT OR IGNORE INTO inbox VALUES(?,?,?,?,?,NULL,NULL)",(*item,raw,time.time()))
            row=db.execute("SELECT name,sha FROM inbox WHERE id=?",(item[0],)).fetchone()
            need(tuple(row)==tuple(item[1:]),'重复 ID 内容冲突')
        if waiting:
            need(db.execute("UPDATE sent SET delivered=coalesce(delivered,?) WHERE id=? AND sha=?",
                            (time.time(),*waiting)).rowcount==1,'无对应发件')
        if seen:
            need(db.execute("UPDATE inbox SET confirmed=coalesce(confirmed,?) WHERE id=? AND sha=?",
                            (time.time(),*seen)).rowcount==1,'无对应收件')
        if saved:
            need(db.execute("UPDATE sent SET saved=coalesce(saved,?) WHERE id=? AND sha=?",
                            (time.time(),*saved)).rowcount==1,'无对应原件')
    return [item[0],item[2]] if item else None,saved


def exchange(db,conn,lane,server,pin,stop,tick):
    need(digest(conn.getpeercert(binary_form=True))==pin,'对方证书与配对身份不符')
    sid=None if server else secrets.token_hex(16)
    seq=0
    wait=seen=ack=confirm=None
    def emit():
        packet,raw=offer(db,lane,sid,seq,ack,confirm)
        send_frame(conn,packet,raw)
        file=packet['item']
        return [file[0],file[2]] if file else None,packet['saved']
    while not stop.is_set():
        if not server:wait,seen=emit()
        packet,raw=get_frame(conn)
        ack,confirm=accept(db,packet,raw,lane,sid,seq,wait,seen)
        sid=packet['sid']
        if server:wait,seen=emit()
        state(db,lane,'online',sid,seq)
        seq+=1
        if not server:stop.wait(tick)


def serve(root,lane,ssl_settings,stop,tick=2):
    cfg=read_config(root)
    server=cfg['role']==('A' if lane=='main' else 'B')
    context,pin,hostname=ssl_settings
    addr=('127.0.0.1',cfg[lane])
    with contextlib.closing(db_open(root)) as db,contextlib.ExitStack() as stack:
        listener=None
        if server:
            listener=stack.enter_context(socket.socket())
            if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
                listener.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            listener.bind(addr)
            listener.listen(3)
            listener.settimeout(1)
        delay=1
        try:
            while not stop.is_set():
                state(db,lane,'listening' if server else 'waiting')
                try:
                    if server:
                        try:conn,_=listener.accept()
                        except socket.timeout:continue
                    else:conn=socket.create_connection(addr,timeout=4)
                    with conn:
                        conn.settimeout(30)
                        with context.wrap_socket(conn,server_side=server,
                                server_hostname=None if server else hostname) as s:
                            exchange(db,s,lane,server,pin,stop,tick)
                except (OSError,ValueError,Problem,EOFError,RecursionError) as err:
                    if online(db,lane):delay=1
                    state(db,lane,'tls_error' if isinstance(err,ssl.SSLError) else
                          'rejected' if isinstance(err,(ValueError,Problem)) else 'disconnected')
                    stop.wait(.5 if server else delay)
                    delay=min(15,delay*2)
        finally:state(db,lane,'stopped')


@contextlib.contextmanager
def lock(root):
    with (root/'run.lock').open('a+b') as f:
        f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise Problem('本配置已有实例，先查 status')
        yield


def request_password():
    need(sys.stdin.isatty(),'请由使用者在本机交互终端输入私钥口令')
    return getpass.getpass('本机私钥口令（不显示，不与对方共享） ')


def run(root,lanes):
    cfg=read_config(root)
    with lock(root):
        password=request_password()
        contexts={k:tls(root,cfg['role']==('A' if k=='main' else 'B'),password) for k in lanes}
        del password
        stop=threading.Event()
        errors=[]
        def worker(k):
            try:serve(root,k,contexts[k],stop)
            except Exception as e:
                errors.append(k+' / '+type(e).__name__)
                stop.set()
        with contextlib.closing(db_open(root)) as db:
            for k in LANES:state(db,k,'starting' if k in lanes else 'off')
        threads=[threading.Thread(target=worker,args=(k,),daemon=True) for k in lanes]
        for t in threads:t.start()
        print('仅运行收发。另开同一用户的终端查看 status，按 Ctrl+C 结束。',flush=True)
        try:
            while not stop.wait(1):pass
        except KeyboardInterrupt:stop.set()
        for t in threads:t.join(3)
        with contextlib.closing(db_open(root)) as db:
            for k in lanes:state(db,k,'stopped')
        if errors:raise Problem('监听或本地存储异常，请查端口和权限 '+errors[0])
    return {'stopped':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='cmd',required=True)
    s=sub.add_parser('init')
    s.add_argument('role',choices=['A','B'],nargs='?')
    s.add_argument('--main',type=int,default=28181)
    s.add_argument('--reverse',type=int,default=28182)
    sub.add_parser('identity')
    s=sub.add_parser('pair');s.add_argument('peer',type=Path);s.add_argument('fingerprint')
    s=sub.add_parser('run');s.add_argument('--lane',choices=['main','reverse','both'],default='main')
    for op in ('send','sample'):
        s=sub.add_parser(op)
        if op=='send':s.add_argument('file',type=Path)
        s.add_argument('--via',choices=['auto',*LANES],default='auto')
        s.add_argument('--id',help='optional 32 lowercase hex digits, same ID only for identical content')
    sub.add_parser('status')
    s=sub.add_parser('list');s.add_argument('--limit',type=int,default=20)
    for op in ('save','sent'):
        s=sub.add_parser(op);s.add_argument('id')
    args=parser.parse_args()
    if args.cmd=='init':
        role=args.role or input('本机角色 A 或 B ').strip().upper()
        pw=request_password()
        need(getpass.getpass('再输一次本机口令 ')==pw,'两次输入不一致')
        return initialize(HOME,role,args.main,args.reverse,pw)
    cfg=read_config(HOME)
    if args.cmd=='identity':return identity(HOME)
    if args.cmd=='pair':return pair(HOME,args.peer,args.fingerprint)
    if args.cmd=='run':return run(HOME,LANES if args.lane=='both' else [args.lane])
    with contextlib.closing(db_open(HOME)) as db:
        if args.cmd=='status':
            return dict(role=cfg['role'],ports={k:cfg[k] for k in LANES},paired=(HOME/'paired.json').is_file(),
                        lanes=[dict(**dict(r),fresh=online(db,r['lane'])) for r in db.execute("SELECT * FROM state")],
                        pending=db.execute("SELECT count(*) FROM sent WHERE delivered IS NULL").fetchone()[0],
                        unsaved=db.execute("SELECT count(*) FROM inbox WHERE saved IS NULL").fetchone()[0])
        if args.cmd=='list':
            return [dict(r) for r in db.execute("""SELECT id,name,sha,length(body) bytes,arrived,saved
                       FROM inbox ORDER BY rowid DESC LIMIT ?""",(max(1,min(100,args.limit)),))]
        if args.cmd=='sent':
            need(is_id(args.id),'ID 格式不正确')
            r=db.execute("SELECT id,name,sha,via,created,delivered,saved FROM sent WHERE id=?",(args.id,)).fetchone()
            need(r,'找不到原票')
            return dict(r)
        if args.cmd=='save':return export(db,HOME,args.id)
        need((HOME/'paired.json').is_file(),'请先配对')
        if args.cmd=='send':
            p=args.file
            need(p.is_file() and not p.is_symlink() and HOME not in p.resolve().parents,
                 '只能发送明确指定的普通文件。不得发送本工具的数据目录')
            need(0<p.stat().st_size<=LIMIT,'单件须非空且不超过 16 MiB')
            need(p.suffix.lower() not in ('.key','.pem','.pfx','.p12','.db','.sqlite','.sqlite3','.env')
                 and not p.name.lower().startswith('.env'),'此类敏感文件不通过该工具发送')
            return queue(db,p.name,p.read_bytes(),args.via,args.id)
        token=args.id or secrets.token_hex(16)
        return queue(db,'probe-'+token+'.txt',('File check '+token+'\n').encode(),args.via,token)


if __name__=='__main__':
    os.umask(0o077)
    try:
        print(json.dumps(main(),ensure_ascii=False))
    except Problem as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(2)
    except Exception as exc:
        print('本地操作未确认，请检查身份、依赖、权限和原票。错误类型 '+type(exc).__name__,file=sys.stderr)
        sys.exit(1)
