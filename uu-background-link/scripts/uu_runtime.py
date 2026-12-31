"""UU-CAP/2 shared host contract. Pure stdlib. No network or desktop credentials.
Ported capability and exact-live-lease predicates from Happier 0f6df8dc,
see references/Happier-LICENCE.txt and references/routes.md for provenance.
"""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager

VERSION = 'UU-CAP/2'
REQUEST = 'a0650002'
RESPONSE = 'b0650002'
FIELDS = {'v','id','route','code','sender','target','nonce','exp','sid','event','digest','revision'}
EXTRA = {'request_sha','supported','available','reason','run','generation','until','queue','scope','observed'}
REASONS = {'ready','unsupported','no_host','unsafe_window','expired','revoked','offline',
           'target_changed','not_loaded','conflict','paused','unknown','already_reserved'}
SCOPES = {'turn','app','session','unknown'}


def require(value, why):
    if not value:
        raise ValueError(why)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def hexid(s, n=32):
    return isinstance(s,str) and re.fullmatch('[0-9a-f]{%d}' % n,s) is not None


def partition(entries):
    """Fail closed for every conflicting name, code or enabled pair, never first-win."""
    from collections import Counter
    def keys(r):
        if not isinstance(r,dict):
            return
        for key in ('name','code'):
            if isinstance(r.get(key),str):
                yield (key,r[key])
        # A malformed potentially enabled route must not shadow a healthy pair.
        if r.get('enabled') is not False:
            ends=[r.get(s) for s in 'AB']
            if all(isinstance(e,dict) and all(isinstance(e.get(k),str) for k in ('platform','thread'))
                   for e in ends):
                yield ('pair',*(e[k] for e in ends for k in ('platform','thread')))
    freq=Counter(k for entry in entries for k in keys(entry))
    ok,bad=[],[]
    for entry in entries:
        (bad if any(freq[k]>1 for k in keys(entry)) else ok).append(entry)
    return ok,bad


def route_key(r):
    """Only fields independently trusted at both ends. No remote path input."""
    require(r['enabled'] is True and 'A>B' in r['directions'] and
            all(r[k]['platform']=='codex' for k in 'AB') and
            r['A']['thread']!=r['B']['thread'] and re.fullmatch('[A-Z]{2,16}',r['name'])
            and re.fullmatch('05[0-9a-f]{3}',r['code']), 'bad_route')
    return sha('\n'.join(('UU-ROUTE/1','A>B',r['name'],r['code'],r['A']['thread'],r['B']['thread'])).encode())


def request(r, sid, now, event='', digest=''):
    q = dict(v=VERSION,id=REQUEST+secrets.token_hex(12),route=r['name'],code=r['code'],
             sender=r['A']['thread'],target=r['B']['thread'],nonce=secrets.token_hex(8),
             exp=int(now)+35,sid=sid,event=event,digest=digest,revision=route_key(r))
    validate_request(q,r,sid,now)
    return q


def validate_request(q,r,sid,now):
    require(type(q) is dict and set(q)==FIELDS and q['v']==VERSION
            and hexid(q['id']) and q['id'].startswith(REQUEST) and hexid(q['nonce'],16)
            and hexid(sid) and q['sid']==sid and q['revision']==route_key(r)
            and q['route']==r['name'] and q['code']==r['code']
            and q['sender']==r['A']['thread'] and q['target']==r['B']['thread'],'wrong_binding')
    require(type(q['exp']) is int and now<q['exp']<=now+40,'stale_request')
    require((q['event']==q['digest']=='') or
            (hexid(q['event']) and q['event'].startswith('a'+r['code']) and hexid(q['digest'],64)),
            'wrong_intent')


def capability(supported, available, reason, until, now):
    """Unlike an absent upstream callback, a missing observation never enables writing."""
    supported = supported is True
    ok = supported and available is True and reason=='ready' and until>now
    reason = ('ready' if ok else 'unsupported' if not supported else
              'expired' if until<=now else reason if reason in REASONS-{'ready'} else 'unknown')
    return dict(supported=supported,available=ok,reason=reason,observed=int(now),until=until if ok else 0)


def proof(q, raw, reply, sid, now):
    require(type(reply) is dict and set(reply)==FIELDS|EXTRA and set(q)==FIELDS and q['v']==VERSION
            and all(reply[k]==q[k] and type(reply[k]) is type(q[k]) for k in FIELDS)
            and reply['request_sha']==sha(raw),'mismatched_readiness')
    require(reply['queue'] is False and q['sid']==sid and hexid(sid) and now<q['exp']
            and type(reply['run']) is str and re.fullmatch(r'[0-9A-Za-z._:-]{1,110}',reply['run'])
            and type(reply['generation']) is int and reply['generation']>0
            and reply['scope'] in SCOPES and type(reply['observed']) is int
            and -5<=now-reply['observed']<=20 and type(reply['until']) is int
            and all(type(reply[k]) is bool for k in ('supported','available'))
            and reply['reason'] in REASONS,'unverified_readiness')
    if reply['available']:
        require(reply['reason']=='ready' and reply['supported'] and reply['scope']!='unknown'
                and reply['observed']<reply['until']<=q['exp'],'inconsistent_readiness')
    else:
        require(reply['reason']!='ready' and reply['until']==0,'inconsistent_readiness')
    ready = reply['available'] and reply['until']>now+12
    return dict(v=VERSION,probe=q['id'],route=q['route'],target=q['target'],ready=ready,
                mode='native' if ready else 'offline',sid=sid,run=reply['run'],until=reply['until'],
                checked=now,queue=False,generation=reply['generation'],scope=reply['scope'],
                reason='short_window' if reply['available'] and not ready else reply['reason'],
                supported=reply['supported'],observed=reply['observed'],revision=q['revision'],
                event=q['event'],digest=q['digest'])


def exact_live_lease(row, owner, now):
    return bool(row and row['run']==owner['run'] and row['lease']==owner['lease']
                and row['generation']==owner['generation'] and row['until_s']>now)


class DeliveryBook:
    """One durable local file per receiver, independent route leases, no saved host handle.
    Host lifecycle/visibility must be verified by the local adapter, never by the wire.
    """
    def __init__(self,path):
        self.db=sqlite3.connect(path,timeout=4,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS cap2_owner(
          route TEXT PRIMARY KEY, run TEXT NOT NULL, lease TEXT NOT NULL,
          generation INTEGER NOT NULL, rev TEXT NOT NULL, until_s INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS cap2_intent(
          event TEXT PRIMARY KEY, digest TEXT NOT NULL, route TEXT NOT NULL, rev TEXT NOT NULL,
          sid TEXT NOT NULL, generation INTEGER NOT NULL, deadline INTEGER NOT NULL,
          state TEXT NOT NULL, probe TEXT UNIQUE NOT NULL, turn TEXT, item TEXT);
        CREATE TABLE IF NOT EXISTS cap2_ready(
          event TEXT PRIMARY KEY,digest TEXT NOT NULL,rev TEXT NOT NULL,sid TEXT NOT NULL,
          generation INTEGER NOT NULL,deadline INTEGER NOT NULL,probe TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS cap2_ready_expiry ON cap2_ready(deadline);
        """)

    def close(self):
        self.db.close()

    @contextmanager
    def write(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def current(self,name):
        return self.db.execute('SELECT * FROM cap2_owner WHERE route=?',(name,)).fetchone()

    def acquire(self,r,run,until,now):
        rev=route_key(r)
        require(type(until) is int and until>now and re.fullmatch('[0-9A-Za-z._:-]{1,110}',run),'bad_owner')
        with self.write():
            row=self.current(r['name'])
            require(not row or row['until_s']<=now,'live_owner')
            gen=1 if not row else row['generation']+1
            self.db.execute('INSERT OR REPLACE INTO cap2_owner VALUES(?,?,?,?,?,?)',
                            (r['name'],run,secrets.token_hex(16),gen,rev,until))
            return dict(self.current(r['name']))

    def update(self,owner,until,now):
        """Release with 0. Renew only following independent local proof of continuing authority."""
        require(type(until) is int and (until==0 or until>now),'bad_expiry')
        with self.write():
            row=self.current(owner['route'])
            require(exact_live_lease(row,owner,now),'stale_owner')
            self.db.execute('UPDATE cap2_owner SET until_s=? WHERE route=?',(until,owner['route']))

    def _guard(self,owner,r,now):
        row=self.current(r['name'])
        require(exact_live_lease(row,owner,now) and row['rev']==route_key(r),'stale_owner')
        return row

    def get(self,event):
        row=self.db.execute('SELECT * FROM cap2_intent WHERE event=?',(event,)).fetchone()
        return dict(row) if row else None

    def answer(self,owner,r,sid,q,raw,now,*,supported,available,reason,scope):
        """After checking envelope id/kind/hash, unique JSON keys and local host access.
        A plan (empty event) never allocates an execution permit.
        """
        validate_request(q,r,sid,now)
        require(scope in SCOPES and json.loads(raw)==q,'bad_host_context')
        with self.write():
            row=self._guard(owner,r,now)
            fields=capability(supported,available is True and scope!='unknown',
                              reason,min(row['until_s'],q['exp']),now)
            if q['event'] and fields['available']:
                old=self.get(q['event'])
                if old:
                    require(old['digest']==q['digest'] and old['rev']==q['revision'],'conflicting_intent')
                    if old['state']!='offered':
                        fields.update(available=False,reason='already_reserved',until=0)
                # Readiness is non-exclusive. Identical preflights may overlap.
                # Only claim() can enter the execution ledger. Keep old v1.4 offers intact.
                if fields['available']:
                    self.db.execute("DELETE FROM cap2_ready WHERE deadline<=?",(now,))
                    prior=self.db.execute("SELECT * FROM cap2_ready WHERE event=?",(q['event'],)).fetchone()
                    if prior:
                        require(prior['digest']==q['digest'] and prior['rev']==q['revision'],'conflicting_intent')
                    if not prior or prior['generation']!=row['generation'] or prior['sid']!=sid or fields['until']>prior['deadline']:
                        self.db.execute("INSERT OR REPLACE INTO cap2_ready VALUES(?,?,?,?,?,?,?)",
                                        (q['event'],q['digest'],q['revision'],sid,row['generation'],fields['until'],q['id']))
            return dict(q,**fields,request_sha=sha(raw),queue=False,run=row['run'],
                        generation=row['generation'],scope=scope)

    def claim(self,owner,r,sid,event,raw,now,expected_turn):
        """Call just before native write, after verifying event header and re-reading the host.
        An ambiguous native result is permanently read-only until proven by original receipt.
        """
        with self.write():
            self._guard(owner,r,now)
            prior=self.get(event)
            digest=sha(raw)
            rev=route_key(r)
            if prior:
                require(prior['digest']==digest and prior['rev']==rev,'conflicting_intent')
                require(prior['state']=='offered','lookup_only')
            x=self.db.execute("SELECT * FROM cap2_ready WHERE event=?",(event,)).fetchone() or prior
            require(x and x['digest']==digest and x['rev']==rev and x['sid']==sid
                    and x['generation']==owner['generation'],'wrong_intent')
            require(x['deadline']>now,'expired_intent')
            # An original 1.4 offer can be consumed once under a freshly reverified owner.
            result=self.db.execute("""INSERT INTO cap2_intent VALUES(?,?,?,?,?,?,?,'unconfirmed',?,?,NULL)
                ON CONFLICT(event) DO UPDATE SET state='unconfirmed',turn=excluded.turn,
                  sid=excluded.sid,generation=excluded.generation,deadline=excluded.deadline,
                  probe=excluded.probe WHERE cap2_intent.state='offered'""",
                (event,digest,r['name'],rev,sid,owner['generation'],x['deadline'],x['probe'],expected_turn))
            require(result.rowcount==1,'lookup_only')
            self.db.execute('DELETE FROM cap2_ready WHERE event=?',(event,))

    def confirm(self,owner,r,event,turn,item,now):
        """Receipt must be obtained independently from the original target by local adapter."""
        with self.write():
            self._guard(owner,r,now)
            x=self.get(event)
            require(x and x['rev']==route_key(r) and x['generation']==owner['generation']
                    and x['state']=='unconfirmed' and turn and item and
                    (not x['turn'] or x['turn']==turn),'wrong_receipt')
            self.db.execute("UPDATE cap2_intent SET state='received',turn=?,item=? WHERE event=?",
                            (turn,item,event))


def same_target(before,after):
    """Local snapshots are (target_thread, active_turn_or_None, generation, safe_to_deliver)."""
    require(len(before)==len(after)==4 and before==after and before[0] and before[3] is True,'target_changed')
    return before[1]


def counts(db,r,side):
    """Only metadata for this route, never expose message bodies."""
    out=side.lower()+r['code']+'*'
    other=('b' if side=='A' else 'a')+r['code']+'*'
    a=db.execute("""SELECT count(*),count(delivered),count(observed)
        FROM outgoing WHERE kind='text' AND alert=1 AND id GLOB ?""",(out,)).fetchone()
    b=db.execute("""SELECT count(*),count(seen),count(confirmed)
        FROM incoming WHERE kind='text' AND alert=1 AND id GLOB ?""",(other,)).fetchone()
    return dict(outgoing=a[0],not_delivered=a[0]-a[1],delivered_unread=a[1]-a[2],
                incoming=b[0],unseen=b[0]-b[1],seen_unconfirmed=b[1]-b[2])


def last_probe(db,r,live,now):
    """Historical evidence only. Never substitutes for the mandatory pre-send request."""
    v=r.get('cap_protocol',1)
    prefix=REQUEST if v==2 else 'a0650001'
    for req in db.execute("""SELECT id,sha,body,created FROM outgoing
        WHERE id GLOB ? AND kind='file' AND alert=0 AND length(body)<=1024 ORDER BY rowid DESC""",
        (prefix+'*',)):
        try:
            q=json.loads(req['body'])
            if type(q) is not dict or q.get('route')!=r['name']:
                continue
            require(q['sender']==r['A']['thread'] and q['target']==r['B']['thread']
                    and q['id']==req['id'] and sha(req['body'])==req['sha']
                    and q['v']=='UU-CAP/'+str(v),'bad_history')
            if v==2:
                require(q['revision']==route_key(r),'changed_pair')
            rid='b'+req['id'][1:]
            res=db.execute("""SELECT sha,body,created FROM incoming WHERE id=? AND kind='file'
                              AND alert=0 AND length(body)<=4096""",(rid,)).fetchone()
            base=dict(id=req['id'],created=req['created'])
            if not res:
                return dict(base,reason='no_answer')
            a=json.loads(res['body'])
            require(sha(res['body'])==res['sha'] and a['request_sha']==req['sha']
                    and a['queue'] is False and all(a[k]==q[k] for k in q if k!='exp')
                    and type(a['until']) is int and type(a['run']) is str
                    and re.fullmatch('[0-9A-Za-z._:-]{1,110}',a['run']),'bad_history')
            if v==2:
                proof(q,req['body'],a,a['sid'],a['observed'])
            ok=a['available'] if v==2 else a['ready'] is True and a['mode']=='native'
            reason=('session_changed' if a['sid']!=live.get('sid') else
                    a.get('reason','unavailable') if not ok else
                    'expired' if a['until']<=now else 'previously_ready')
            return dict(base,reply=rid,reason=reason,run=a['run'],until=a['until'],
                        generation=a.get('generation'),scope=a.get('scope','unknown'))
        except (ValueError,TypeError,KeyError,UnicodeError):
            return dict(id=req['id'],reason='invalid_history')
    return dict(reason='no_probe')
