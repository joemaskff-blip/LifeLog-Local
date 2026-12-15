"""Opt-in, append-only Notion projection protocol. No credentials/network client.

The provided transport is an already-authorized connection scoped to one parent
and must implement Notion's versioned block API. This module never logs bodies
or creates OAuth sessions. Runner integration is exercised with a fake service.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import uuid

VERSION = "2026-03-11"
KINDS = frozenset(("daily_index", "selected_knowledge"))
MAX_PAGES = 12
MAX_TEXT = 500
SENSITIVE = re.compile(
    r"(?i)(?:https?|file|ssh)://|[/](?:Users|home|private)/|[\w.+-]+@[\w.-]+\.[a-z]{2,}|"
    r"\b(?:\d[ -]?){7,}|password|private key|bearer\s|密码|密钥|身份证|手机号|住址"
)


class SyncError(ValueError):
    pass


def uuid_string(value):
    if not isinstance(value,str) or len(value)!=36 or str(uuid.UUID(value))!=value:
        raise SyncError("invalid UUID")
    return value


def hash_text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def day_string(value):
    if not isinstance(value,str) or dt.date.fromisoformat(value).isoformat()!=value:
        raise SyncError("invalid day")
    return value


def init_ledger(c):
    # Contains delivery metadata, never user text, tokens or returned block bodies.
    # The caller must open a dedicated ledger connection. Initialization must
    # never commit another component's pending edits to the same connection.
    if c.in_transaction:
        raise SyncError("a dedicated idle ledger connection is required")
    with c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("""CREATE TABLE IF NOT EXISTS notion_exports(
            export_id TEXT PRIMARY KEY,parent TEXT NOT NULL,scope_id TEXT NOT NULL,
            state TEXT NOT NULL,block_id TEXT,revoked INTEGER NOT NULL DEFAULT 0)""")
        c.execute("CREATE TABLE IF NOT EXISTS notion_revoked_scopes(scope_id TEXT PRIMARY KEY)")
        c.execute("""CREATE TABLE IF NOT EXISTS notion_queue(
            export_id TEXT PRIMARY KEY, parent TEXT NOT NULL, scope_id TEXT NOT NULL,
            kind TEXT NOT NULL, day TEXT NOT NULL, selection_id TEXT NOT NULL,
            approved_hash TEXT NOT NULL, queued_at INTEGER NOT NULL)""")


class AppendOnly:
    def __init__(self, connection, transport, grant_loader, clock):
        self.c=connection
        self.transport=transport
        self.grant_loader=grant_loader
        self.clock=clock
        init_ledger(connection)

    def authorize(self,kind,day,ident,approved_hash):
        grant=self.grant_loader()
        if (not isinstance(grant,dict) or grant.get("enabled") is not True
                or grant.get("revoked") is not False or grant.get("dedicated_private_parent") is not True
                or type(grant.get("expires_ms")) is not int
                or int(self.clock()*1000)>=grant["expires_ms"] or grant.get("transport")!="notion-blocks"
                or kind not in KINDS or not isinstance(grant.get("kinds"),list) or kind not in grant["kinds"]):
            raise SyncError("not authorized")
        start,end=day_string(grant.get("start")),day_string(grant.get("end"))
        if not start<=day<=end or (dt.date.fromisoformat(end)-dt.date.fromisoformat(start)).days>31:
            raise SyncError("outside approved period")
        approvals=grant.get("approvals")
        receipt={"selection_id":ident,"kind":kind,"day":day,"sha256":approved_hash}
        if not isinstance(approvals,list) or len(approvals)>100 or receipt not in approvals:
            raise SyncError("missing independent approval for this exact selection")
        scope=uuid_string(grant.get("scope_id"))
        if self.c.execute("SELECT 1 FROM notion_revoked_scopes WHERE scope_id=?",(scope,)).fetchone():
            raise SyncError("scope revoked")
        return uuid_string(grant.get("parent")),scope,grant["expires_ms"]

    def request(self, method, parent, cursor=None, body=None):
        # Only the approved parent is ever in a URL, and never client-provided
        # search criteria, bearer tokens, page IDs discovered by scanning, or paths.
        path=f"/v1/blocks/{parent}/children"
        params={} if cursor is None else {"start_cursor":cursor}
        return self.transport(method,path,params=params,body=body,
                              headers={"Notion-Version":VERSION,"Content-Type":"application/json"})

    @staticmethod
    def exact_generated(block,parts,marker,text):
        if len(parts)!=2 or block.get("has_children",False) is not False:return False
        for part,expected in zip(parts,(marker,text)):
            if not isinstance(part,dict) or part.get("type")!="text" or part.get("href") is not None:
                return False
            raw=part.get("text")
            if not isinstance(raw,dict) or raw.get("content")!=expected or raw.get("link") is not None:
                return False
            if part.get("plain_text",expected)!=expected:return False
        return True

    def locate(self,parent,marker,text,check):
        cursor=None
        seen=set()
        hits=[]
        for _ in range(MAX_PAGES):
            check()
            reply=self.request("GET",parent,cursor=cursor)
            if (not isinstance(reply,dict) or not isinstance(reply.get("results"),list)
                    or type(reply.get("has_more")) is not bool or len(reply["results"])>100):
                raise SyncError("cannot reconcile response")
            for block in reply["results"]:
                if (not isinstance(block,dict) or block.get("type")!="paragraph"
                        or block.get("in_trash",False) is not False):
                    continue
                info=block.get("paragraph")
                parts=info.get("rich_text",[]) if isinstance(info,dict) else []
                if not isinstance(parts,list) or not parts or not isinstance(parts[0],dict):
                    continue
                def value(part):
                    plain=part.get("plain_text")
                    fallback=part.get("text")
                    return plain if isinstance(plain,str) else fallback.get("content") if isinstance(fallback,dict) else None
                if value(parts[0])!=marker:
                    continue
                hits.append((uuid_string(block.get("id")),self.exact_generated(block,parts,marker,text)))
            if not reply["has_more"]:
                return hits
            cursor=reply.get("next_cursor")
            if not isinstance(cursor,str) or not 0<len(cursor)<=200 or cursor in seen:
                raise SyncError("cannot reconcile pagination")
            seen.add(cursor)
        raise SyncError("reconciliation limit; no new writes")

    def projected(self,packet):
        # Export requires an explicit, separate selection of the exact short text.
        if (not isinstance(packet,dict) or set(packet)-{"kind","day","selection_id","text","approved_sha256"}
                or packet.get("kind") not in KINDS):
            raise SyncError("invalid approved projection")
        kind,day=packet["kind"],day_string(packet.get("day"))
        ident=uuid_string(packet.get("selection_id"))
        text=packet.get("text")
        if (not isinstance(text,str) or not 0<len(text)<=MAX_TEXT or not text.isprintable()
                or SENSITIVE.search(text) or packet.get("approved_sha256")!=hash_text(text)):
            raise SyncError("content is outside approval or safety filter")
        content_hash=hash_text(text)
        return kind,day,ident,text,content_hash

    def scoped_key(self,kind,day,ident,content_hash):
        authorized=self.authorize(kind,day,ident,content_hash)
        key=hash_text("\0".join((authorized[0],kind,day,ident,content_hash)))
        return authorized,key

    def enqueue(self,packet):
        """Durably stage the local approval identity only, not the projected text."""
        kind,day,ident,_text,content_hash=self.projected(packet)
        (parent,scope,_),key=self.scoped_key(kind,day,ident,content_hash)
        with self.c:
            self.c.execute("""INSERT OR IGNORE INTO notion_queue(export_id,parent,scope_id,kind,day,selection_id,approved_hash,queued_at)
                SELECT ?,?,?,?,?,?,?,? WHERE NOT EXISTS
                (SELECT 1 FROM notion_revoked_scopes WHERE scope_id=?)""",
                (key,parent,scope,kind,day,ident,content_hash,int(self.clock()*1000),scope))
            if self.c.execute("SELECT 1 FROM notion_revoked_scopes WHERE scope_id=?",(scope,)).fetchone():
                raise SyncError("scope revoked")
            row=self.c.execute("SELECT parent,scope_id,kind,day,selection_id,approved_hash FROM notion_queue WHERE export_id=?",(key,)).fetchone()
        if not row or tuple(row)!=(parent,scope,kind,day,ident,content_hash):raise SyncError("queue identity already bound")
        return {"export_id":key,"state":"queued"}

    def queue_status(self,scope):
        """An explicit local status call; never queries the provider or echoes content."""
        scope=uuid_string(scope)
        rows=self.c.execute("""SELECT q.export_id,q.kind,q.day,q.queued_at,
            CASE WHEN v.scope_id IS NOT NULL OR COALESCE(e.revoked,0)<>0 THEN 'revoked'
                 WHEN e.state='sending' THEN 'needs_reconciliation'
                 WHEN e.state='sent' THEN 'delivered' ELSE 'queued' END
            FROM notion_queue q LEFT JOIN notion_exports e ON e.export_id=q.export_id AND e.scope_id=q.scope_id
            LEFT JOIN notion_revoked_scopes v ON v.scope_id=q.scope_id
            WHERE q.scope_id=? ORDER BY q.queued_at,q.export_id LIMIT 101""",(scope,)).fetchall()
        return dict(items=[dict(export_id=k,kind=kind,day=day,queued_at=at,state=state)
                           for k,kind,day,at,state in rows[:100]],limited=len(rows)>100)

    def dispatch_queued(self,export_id,packet):
        """Resume only with the exact independently approved packet re-supplied."""
        kind,day,ident,_text,content_hash=self.projected(packet)
        authorized,key=self.scoped_key(kind,day,ident,content_hash)
        parent,scope,_=authorized
        if key!=export_id:raise SyncError("queue identity no longer matches approval")
        row=self.c.execute("SELECT parent,scope_id,kind,day,selection_id,approved_hash FROM notion_queue WHERE export_id=?",(key,)).fetchone()
        if not row or tuple(row)!=(parent,scope,kind,day,ident,content_hash):
            raise SyncError("queue identity no longer matches approval")
        # delivery() rechecks the same approval on every GET/PATCH, reconciles
        # an uncertain append, and never assumes a provider idempotency key.
        return self.delivery(packet,_expected=(authorized,key))

    def delivery(self, packet, *, _expected=None):
        kind,day,ident,text,content_hash=self.projected(packet)
        authorized,key=self.scoped_key(kind,day,ident,content_hash)
        if _expected is not None and _expected!=(authorized,key):
            raise SyncError("queue approval changed before dispatch")
        def check():
            if self.authorize(kind,day,ident,content_hash)!=authorized:
                raise SyncError("approval changed")
        parent,scope,_=authorized
        marker="LifeLog/export/v1:"+key+"\n"
        with self.c:
            row=self.c.execute("SELECT state,block_id,revoked,scope_id FROM notion_exports WHERE export_id=?",(key,)).fetchone()
        if row and (row[2] or row[3]!=scope):
            raise SyncError("previous export revoked or owned by another grant")
        if row and row[0]=="sent":
            check()
            return dict(state="already_delivered",export_id=key,block_id=row[1])
        hits=self.locate(parent,marker,text,check)
        check()
        if hits:
            if len(hits)!=1 or not hits[0][1] or not row or row[0]!="sending":
                return dict(state="manual_review",export_id=key)
            check()
            if not self._confirm(key,hits[0][0]):
                return dict(state="manual_review_after_revocation",export_id=key)
            return dict(state="reconciled",export_id=key,block_id=hits[0][0])
        if row:
            # No idempotency key is assumed for Notion. A remote timeout may
            # have already written the block. Do not retry an uncertain append.
            return dict(state="needs_reconciliation",export_id=key)
        check()
        with self.c:
            claimed=self.c.execute("""INSERT OR IGNORE INTO notion_exports
                (export_id,parent,scope_id,state) SELECT ?,?,?,'sending' WHERE NOT EXISTS
                (SELECT 1 FROM notion_revoked_scopes WHERE scope_id=?)""",(key,parent,scope,scope)).rowcount
        if not claimed:return dict(state="needs_reconciliation",export_id=key)
        try:
            def part(value):return dict(type="text",text=dict(content=value))
            payload={"children":[{"object":"block","type":"paragraph",
                                  "paragraph":{"rich_text":[part(marker),part(text)]}}]}
            # Block append uses PATCH; no existing block is ever modified.
            check()
            response=self.request("PATCH",parent,body=payload)
            blocks=response["results"]
            if not isinstance(blocks,list) or len(blocks)!=1 or blocks[0].get("type")!="paragraph":
                raise SyncError("unexpected append response")
            block=uuid_string(blocks[0].get("id"))
            if not self.exact_generated(blocks[0],blocks[0]["paragraph"]["rich_text"],marker,text):
                raise SyncError("append receipt does not match projection")
        except (TimeoutError,OSError,ValueError,TypeError,KeyError,AttributeError):
            return dict(state="needs_reconciliation",export_id=key)
        try:check()
        except (SyncError,ValueError,TypeError):return dict(state="manual_review_after_revocation",export_id=key)
        if not self._confirm(key,block):
            return dict(state="manual_review_after_revocation",export_id=key)
        return dict(state="delivered",export_id=key,block_id=block)

    def _confirm(self,key,block):
        with self.c:
            return bool(self.c.execute("""UPDATE notion_exports SET state='sent',block_id=?
                WHERE export_id=? AND state='sending' AND revoked=0""",(block,key)).rowcount)

    def revoke_local(self, scope):
        # Local action only. Content already disclosed cannot be recalled.
        # Manual review never overwrites/deletes the user's edited Notion blocks.
        scope=uuid_string(scope)
        with self.c:
            self.c.execute("INSERT OR IGNORE INTO notion_revoked_scopes VALUES(?)",(scope,))
            self.c.execute("UPDATE notion_exports SET revoked=1 WHERE scope_id=?",(scope,))
            rows=self.c.execute("SELECT export_id,block_id,state FROM notion_exports WHERE scope_id=?",
                                (scope,)).fetchall()
        return [dict(export_id=k,block_id=b,needs_review=(state in ("sent","sending")))
                for k,b,state in rows]


class HTTPSNotionBlocks:
    """Opt-in, fixed-origin transport; caller supplies current OAuth bearer.

    A provider OAuth flow and approval UI are deliberately not part of this
    transport. Never follow redirects/replay an uncertain write automatically.
    """
    def __init__(self,token_loader,*,enabled=False,opener=None):
        import ssl
        import urllib.request
        self.credentials=token_loader
        self.enabled=enabled is True
        self.request_type=urllib.request.Request
        if opener is not None:
            # Test doubles must be installed by the local program, not a request.
            self.opener=opener
            return
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):
                return None
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),
                                               urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def __call__(self,method,path,*,params,body,headers):
        import json
        import urllib.error
        import urllib.parse
        token=self.credentials() if self.enabled else None
        if (not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9._~+/=\-]{16,500}",token)
                or method not in ("GET","PATCH")
                or not re.fullmatch(r"/v1/blocks/[0-9a-f-]{36}/children",path)
                or not isinstance(params,dict) or set(params)-{"start_cursor"}
                or any(not isinstance(v,str) or not 0<len(v)<=200 for v in params.values())
                or headers.get("Notion-Version")!=VERSION):
            raise SyncError("transport is disabled, revoked or outside scope")
        uuid_string(path.split("/")[3])
        if method=="GET" and body is not None or method=="PATCH" and (params or not isinstance(body,dict)):
            raise SyncError("invalid request")
        if method=="PATCH":
            children=body.get("children")
            if (set(body)!={"children"} or not isinstance(children,list) or len(children)!=1
                    or not isinstance(children[0],dict) or children[0].get("type")!="paragraph"):
                raise SyncError("only one generated paragraph can be appended")
        url="https://api.notion.com"+path
        if params:url+="?"+urllib.parse.urlencode(params)
        payload=json.dumps(body,ensure_ascii=False,separators=(",",":")).encode() if body is not None else None
        if payload is not None and len(payload)>8192:
            raise SyncError("request too large")
        req=self.request_type(url,data=payload,method=method,
            headers={"Notion-Version":VERSION,"Content-Type":"application/json",
                     "Authorization":"Bearer "+token,"Accept":"application/json"})
        try:
            with self.opener.open(req,timeout=10) as response:
                if response.status!=200 or response.geturl()!=url:
                    raise SyncError("unverified Notion response")
                raw=response.read((2<<20)+1)
            if len(raw)>2<<20:
                raise SyncError("Notion response exceeded limit")
            out=json.loads(raw)
            if not isinstance(out,dict):
                raise SyncError("invalid Notion response")
            return out
        except urllib.error.HTTPError as e:
            number=e.code
            e.close()
            raise SyncError("Notion denied, throttled, or needs reconciliation ("+str(number)+")") from None
        except (OSError,ValueError,RecursionError):
            raise SyncError("Notion unavailable or append outcome uncertain") from None
