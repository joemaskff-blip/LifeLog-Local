"""Pagination over the current, complete input basis of a saved Atlas claim."""
import datetime as dt
import importlib.util
import json
import re
from pathlib import Path


def module(name):
    spec=importlib.util.spec_from_file_location('_ll_chat_proof_'+name,Path(__file__).with_name(name+'.py'))
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


def validated(payload):
    keys={'atlas','mode','key','turn','claim','offset','limit'}
    if not isinstance(payload,dict) or set(payload)!=keys or payload['atlas'] not in ('1',True):
        raise ValueError('统计证据请求无效')
    key=payload['key']
    if not isinstance(key,str) or not re.fullmatch(r'对话 · [0-9a-f]{8}',key):
        raise ValueError('对话编号无效')
    bounds={'turn':(1,2**63-1),'claim':(0,7),'offset':(0,60000),'limit':(1,100)}
    if any(type(payload[x]) is not int or not a<=payload[x]<=b for x,(a,b) in bounds.items()):
        raise ValueError('统计证据页范围无效')


def receipt(con,fences):
    privacy=fences.current(con)
    return (privacy,fences.content(con)) if privacy else (None,None)


def scope_match(con,api,plan,stamp):
    if not isinstance(stamp,dict) or not isinstance(stamp.get('input'),str):
        return False
    try:
        history=module('chat_history')
        return (stamp.get('statistics')==history.statistics_revision()
                and stamp['input']==history.fingerprint(con,api,plan))
    except (ImportError,OSError,TypeError,ValueError,KeyError):
        return False


def empty(status,privacy,offset):
    return dict(status=status,refs=[],offset=offset,total=None,has_more=False,_privacy=privacy)


def page(con,home,api,payload,fences):
    validated(payload)
    privacy,epoch=receipt(con,fences)
    fallback=lambda status:empty(status,privacy,payload['offset'])
    if not privacy or not con.in_transaction or not fences.exists(con,'ll_turns'):return fallback('stale')
    row=con.execute("""SELECT t.payload FROM ll_turns t JOIN ll_chats c ON c.name=t.name
                          WHERE t.seq=? AND t.name=?""",(payload['turn'],payload['key'])).fetchone()
    if not row or not isinstance(row[0],str) or len(row[0])>512000:return fallback('stale')
    try:
        saved=json.loads(row[0])
        if not isinstance(saved,dict) or saved.get('_privacy')!=privacy:
            return fallback('stale')
        p=saved.get('plan')
        if (not isinstance(p,dict) or p.get('kind') not in ('comparison','sites','platform','overview','event','duration')
                or not 1<=(dt.date.fromisoformat(p['last'])-dt.date.fromisoformat(p['first'])).days+1<=366):
            return fallback('limited')
        stamped=saved.get('_scope_v1')
        if (not scope_match(con,api,p,stamped)) if stamped is not None else saved.get('_content')!=epoch:
            return fallback('stale')
        before=saved['sources'][payload['claim']].get('proof')
        if not before or before.get('status')!='complete':return fallback('limited')
    except (AttributeError,IndexError,KeyError,TypeError,ValueError):
        return fallback('stale')
    atlas=module('atlas')
    _,blocks,output=atlas.chat_queries.run(con,home,api,module('statistics'),module('comparison'),
                           p,atlas.block,atlas.chat_quote,(payload['claim'],payload['offset'],payload['limit']))
    found=blocks[payload['claim']].get('proof') if len(blocks)>payload['claim'] else None
    if output is None or found!=before:return fallback('stale')
    output['_privacy']=privacy
    if stamped is not None:output['_scope_guard']=(p,stamped)
    return output
