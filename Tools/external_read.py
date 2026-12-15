"""Opt-in, read-only projection gateway for synthetic integration testing.

No network listener, account clients, vault reader, or actual-vault opt-in exists.
The adapter reads only explicitly provided, hash-pinned synthetic projections.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import html
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import uuid

PROTOCOL = "2025-11-25"
KINDS = frozenset({"note", "article", "image", "voice", "activity"})
MAX_MESSAGE = 16_384
MAX_PROJECTION = 2 << 20
HEX = re.compile(r"[0-9a-f]{64}\Z")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
SUSPECT = re.compile(
    r"(?i)(?:https?|file|ftp|ssh)://|(?:/Users/|/home/|/private/)[^\s]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b(?:\d[ -]?){7,}|"
    r"\b(?:sk|ghp|gho|xoxb)[_-][A-Za-z0-9_-]{8,}|"
    r"password|passwd|private key|bearer\s|密码|密钥|身份证|手机号|住址"
)


class GateDenied(ValueError):
    pass


def decode(raw):
    def object_pairs(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate key")
            obj[key] = value
        return obj

    def invalid_number(_):
        raise ValueError("invalid number")

    return json.loads(raw, object_pairs_hook=object_pairs, parse_constant=invalid_number)


def private_bytes(path, limit):
    # Links and special files are rejected. Do not consume paths from clients.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid()
                or meta.st_mode & 0o077 or meta.st_nlink != 1):
            raise GateDenied("private regular config required")
        raw = stream.read(limit+1)
        if len(raw)>limit:
            raise GateDenied("input too large")
        return raw


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def date(value):
    if not isinstance(value,str) or not DATE.fullmatch(value):
        raise GateDenied("date must be ISO YYYY-MM-DD")
    return dt.date.fromisoformat(value)


def excerpt(value):
    if (not isinstance(value,str) or not value or len(value)>240
            or any(not c.isprintable() for c in value) or SUSPECT.search(value)):
        return None
    return value


def projection_rows(raw, day, kinds, grant):
    result=[]
    data=decode(raw)
    if (not isinstance(data,dict) or data.get("schema")!="lifelog.synthetic-projection.v1"
            or data.get("synthetic") is not True or not isinstance(data.get("records"),list)):
        raise GateDenied("only a synthetic projection is accepted")
    ids=set()
    for e in data["records"]:
        if not isinstance(e,dict):
            raise GateDenied("invalid record")
        uid=e.get("id")
        if not isinstance(uid,str) or len(uid)!=36 or str(uuid.UUID(uid))!=uid or uid in ids:
            raise GateDenied("invalid record identity")
        ids.add(uid)
        kind=e.get("kind")
        if (e.get("day")!=day or kind not in kinds or e.get("approved") is not True
                or e.get("privacy")!="clear" or e.get("hidden") is not False):
            continue
        row=dict(ref=uid,day=day,kind=kind)
        if grant.get("excerpts") is True and e.get("excerpt_approved") is True:
            short=excerpt(e.get("excerpt"))
            if short is not None:
                row["excerpt"]=short
        result.append(row)
    return sorted(result,key=lambda x:x["ref"])[:100]


def markdown(day, rows):
    # Only these whitelisted fields can enter Markdown. Escape markup as text.
    lines=["# "+day,""]
    for row in rows:
        text=row.get("excerpt","")
        escaped=re.sub(r"([\\`*_\[\]{}()#!|~])",r"\\\1",html.escape(text))
        lines.append("- "+row["kind"]+" ["+row["ref"]+"]"+(": "+escaped if escaped else ""))
    return "\n".join(lines)+"\n"


class ReadGate:
    def __init__(self,policy_path,projection_path,audit_path,secret,clock=time.time):
        self.policy=Path(policy_path).absolute();self.source=Path(projection_path).absolute()
        self.audit=Path(audit_path).absolute();self.secret=secret;self.clock=clock
        folder=self.policy.parent
        metadata=folder.lstat()
        if ((self.policy.name,self.source.name,self.audit.name)!=("policy.json","projection.json","audit.ndjson")
                or self.source.parent!=folder or self.audit.parent!=folder
                or not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid!=os.getuid()
                or metadata.st_mode&0o077):
            raise GateDenied("a private synthetic lab directory is required")

    def log(self, result, count):
        # Never log tokens, raw content, IDs, request text, or file paths.
        record=(json.dumps(dict(at=int(self.clock()),operation="query_day",
                                result=result,count=count),separators=(",",":"))+"\n").encode()
        fd=os.open(self.audit,os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        with os.fdopen(fd,"wb",buffering=0) as stream:
            meta=os.fstat(stream.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid!=os.getuid()
                    or meta.st_mode&0o077 or meta.st_nlink!=1):
                raise GateDenied("private audit required")
            if stream.write(record)!=len(record):
                raise OSError("audit write incomplete")
            os.fsync(stream.fileno())

    def _query(self, args):
        if (not isinstance(args,dict) or set(args)-{"day","kinds","format"}
                or args.get("format","json") not in ("json","markdown")):
            raise GateDenied("invalid query")
        requested=date(args.get("day"))
        raw=private_bytes(self.policy,MAX_MESSAGE)
        policy=decode(raw)
        if (not isinstance(policy,dict) or policy.get("schema")!="lifelog.synthetic-policy.v1"
                or policy.get("enabled") is not True or not isinstance(self.secret,str)
                or not 32<=len(self.secret)<=256):
            raise GateDenied("disabled or unauthorized")
        token=policy.get("token_sha256")
        if (not isinstance(token,str) or not HEX.fullmatch(token)
                or not hmac.compare_digest(token,digest(self.secret.encode()))):
            raise GateDenied("disabled or unauthorized")
        expires=policy.get("expires_ms")
        if type(expires) is not int or expires<=int(self.clock()*1000):
            raise GateDenied("authorization expired")
        start,end=date(policy.get("from")),date(policy.get("through"))
        if not start<=requested<=end or (end-start).days>=31:
            raise GateDenied("date outside scope")
        allowed=policy.get("kinds")
        kinds=args.get("kinds",allowed)
        if (not isinstance(allowed,list) or not isinstance(kinds,list) or not kinds
                or len(allowed)>len(KINDS) or len(kinds)>len(KINDS)
                or any(not isinstance(k,str) or k not in KINDS for k in allowed+kinds)
                or not set(kinds)<=set(allowed)):
            raise GateDenied("kind outside scope")
        data=private_bytes(self.source,MAX_PROJECTION)
        if policy.get("projection_sha256")!=digest(data):
            raise GateDenied("projection hash mismatch")
        rows=projection_rows(data,requested.isoformat(),set(kinds),policy)
        if args.get("format")=="markdown":
            output={"markdown":markdown(requested.isoformat(),rows)}
        else:
            output={"schema":"lifelog.scoped-export.v1","day":requested.isoformat(),"records":rows}
        return rows,output,raw,expires

    def check_again(self,raw,expires):
        if (expires<=int(self.clock()*1000) or
                not hmac.compare_digest(raw,private_bytes(self.policy,MAX_MESSAGE))):
            raise GateDenied("authorization changed")

    def query(self,args):
        try:
            rows,out,raw,expires=self._query(args)
            self.check_again(raw,expires)
        except (OSError,TypeError,ValueError,AttributeError,RecursionError):
            self.log("denied",0)
            raise GateDenied("请求未获授权或资料不可验证") from None
        self.log("allowed",len(rows))  # An audit failure never returns the data.
        try:
            self.check_again(raw,expires)
        except (OSError,GateDenied):
            self.log("revoked_before_export",0)
            raise GateDenied("请求未获授权或资料不可验证") from None
        return out


TOOL = dict(name="query_day",description="Read an approved, synthetic LifeLog day projection.",
            inputSchema={"type":"object","required":["day"],"additionalProperties":False,
                         "properties":{"day":{"type":"string","pattern":DATE.pattern[:-2]+"$"},
                                       "kinds":{"type":"array","items":{"enum":sorted(KINDS)}},
                                       "format":{"enum":["json","markdown"]}}})


class StdioMCP:
    def __init__(self, gate):
        self.gate=gate;self.state="new"

    def handle(self, req):
        uid = req.get("id") if isinstance(req,dict) else None
        if (type(uid) not in (str,int,type(None)) or
                isinstance(uid,str) and len(uid)>128):
            uid=None
        def answer(result=None, code=None, message=None):
            base=dict(jsonrpc="2.0",id=uid)
            return dict(base,result=result) if code is None else dict(base,error=dict(code=code,message=message))
        if not isinstance(req,dict) or req.get("jsonrpc")!="2.0" or not isinstance(req.get("method"),str):
            return answer(code=-32600,message="Invalid request")
        method=req["method"]
        params=req.get("params",{})
        if "id" not in req:
            if method=="notifications/initialized" and self.state=="initializing":
                self.state="ready"
            return None
        if uid is None or not isinstance(params,dict):
            return answer(code=-32600,message="Invalid request")
        if method=="initialize" and self.state=="new":
            if not isinstance(params.get("protocolVersion"),str):
                return answer(code=-32602,message="Missing protocolVersion")
            self.state="initializing"
            return answer(dict(protocolVersion=PROTOCOL,capabilities={"tools":{}},
                               serverInfo=dict(name="lifelog-fixture-gateway",version="0.1")))
        if method=="ping":
            return answer({})
        if self.state!="ready":
            return answer(code=-32002,message="Initialize first")
        if method=="tools/list":
            return answer(dict(tools=[TOOL]))
        if method!="tools/call":
            return answer(code=-32601,message="Method not found")
        if params.get("name")!=TOOL["name"]:
            return answer(code=-32602,message="Unknown tool")
        try:
            out=self.gate.query(params.get("arguments",{}))
        except (GateDenied,OSError):
            return answer(dict(isError=True,content=[dict(type="text",text="请求未获授权或审计不可用")]))
        return answer(dict(isError=False,content=[dict(type="text",text=json.dumps(out,ensure_ascii=False))],
                           structuredContent=out))


def main(argv):
    if len(argv)!=5 or argv[1]!="--synthetic-stdio":
        return 2  # No default listener; no default data directory.
    try:
        gate=ReadGate(*argv[2:],secret=os.environ.pop("LIFELOG_FIXTURE_TOKEN", None))
    except (ValueError,OSError):
        return 2
    server=StdioMCP(gate)
    while raw:=sys.stdin.buffer.readline(MAX_MESSAGE+1):
        if len(raw)>MAX_MESSAGE:
            return 2  # Do not parse the remainder as a second request.
        try:
            req=decode(raw)
        except (ValueError,UnicodeError,RecursionError):
            response=dict(jsonrpc="2.0",id=None,error=dict(code=-32700,message="Parse error"))
        else:
            response=server.handle(req)
        if response is not None:
            print(json.dumps(response,ensure_ascii=True,separators=(",",":")),flush=True)
    return 0


if __name__=="__main__":
    raise SystemExit(main(sys.argv))
