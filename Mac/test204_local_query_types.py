"""CP18 actual stdio/grant/reviewed projection regressions on a disposable synthetic vault."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
import uuid
from unittest.mock import patch
import test200_local_read as fixture
import test060 as base

DAY=fixture.DAY
LATER='2026-12-15'
TOKEN=fixture.TOKEN
SOURCE=Path(__file__).resolve().parents[1]/'Tools'
api,worker,gate=base.api,base.proc,fixture.mod


class TypedViewsTest(unittest.TestCase):
    def setUp(self):
        self.lab=fixture.LocalReadTest()
        self.lab.setUp()
        self.addCleanup(self.lab.doCleanups)
        self.lab.fixture()
        self.g=self.lab.gate
        self.store=self.lab.store
        self.mod=gate.typed_views()
        self.events=[
            dict(kind='note',id=str(uuid.uuid4()),at=api.bounds(DAY)[0]+3600000,
                 app='PrivateApp',body='星河项目先核对图表，再讨论。隐藏附录不批准。'),
            dict(kind='open',id=str(uuid.uuid4()),at=api.bounds(DAY)[0]+7200000,app='PrivateApp'),
            dict(kind='close',id=str(uuid.uuid4()),at=api.bounds(DAY)[0]+7260000,app='PrivateApp'),
        ]
        with api.database(self.store) as c:
            api.maclog(c,self.events)
            worker.run(c,self.store,api,base.argparse.Namespace(day=None,restart=False,reserve_mib=0))
        self.proj=dict(schema=self.mod.SCHEMA,views=list(self.mod.VIEWS),selections=[
            dict(ref='project-one',record_id=self.events[0]['id'],day=DAY,kind='note',excerpt='星河项目先核对图表',
                 project='星河')])
        self.path=self.lab.control/self.mod.PLAN_FILE
        self.write_projection()
        self.secure_vault_before=self.lab.fingerprint(self.lab.vault)

    def write_projection(self):
        raw=json.dumps(self.proj,ensure_ascii=False).encode()
        self.lab.put(self.path,raw)
        return hashlib.sha256(raw).hexdigest()

    def grant(self):
        sha=hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.g.grant(TOKEN,gate.date(DAY),gate.date(LATER),{'note','activity'},120,sha)

    def query(self,view,kinds=('note',),**fields):
        self.lab.now[0]+=2
        return self.g.query(dict(view=view,kinds=list(kinds),token=TOKEN,**fields))

    def range(self,view,**fields):
        return self.query(view,from_day=DAY,through_day=LATER,**fields)

    def test_approved_provenance_all_view_types(self):
        self.grant()
        summary=self.query('daily_summary',day=DAY)
        self.assertEqual(summary['status'],'available')
        self.assertEqual(summary['evidence'],[dict(day=DAY,ref='project-one',kind='note',excerpt='星河项目先核对图表')])
        self.assertEqual(self.range('memory_search',term='核对')['evidence'],summary['evidence'])
        self.assertEqual(self.range('memory_search',term='隐藏附录')['status'],'no_approved_evidence')
        self.assertEqual(self.range('project_history',project='星河')['evidence'][0]['project'],'星河')
        self.assertEqual(self.query('evidence_excerpt',day=DAY,ref='project-one')['evidence'],summary['evidence'])
        activity=self.query('activity_summary',kinds=('activity',),day=DAY)
        self.assertEqual((activity['recorded_foreground_ms'],activity['paired_segments']),(60000,1))
        trade=self.query('trade_review',kinds=('activity',),day=DAY)
        self.assertEqual((trade['status'],trade['day_total']),('trade_coverage_unknown',None))
        coverage=self.range('coverage_status')
        self.assertEqual([r['status'] for r in coverage['days']],['committed_available','unavailable'])
        for value in ('PrivateApp','隐藏附录',self.events[0]['id'],TOKEN,str(self.store)):
            self.assertNotIn(value,str(summary)+str(activity)+str(trade))
        self.assertEqual(self.lab.fingerprint(self.lab.vault),self.secure_vault_before)

    def test_unapproved_wrong_scope_revoke_or_edited_projection(self):
        self.lab.grant()  # grants counts only
        with self.assertRaises(gate.GateDenied):self.range('memory_search',term='核对')
        self.grant()
        for k,fields in [('memory_search',dict(term='核对',from_day=DAY,through_day='2026-12-16')),
                         ('daily_summary',dict(day=DAY,raw=True)),('activity_summary',dict(day=DAY)),
                         ('evidence_excerpt',dict(day=DAY,ref=self.events[0]['id']))]:
            with self.assertRaises(gate.GateDenied):self.query(k,**fields)
        self.proj['selections'][0]['excerpt']='隐藏附录不批准'
        self.write_projection()
        with self.assertRaises(gate.GateDenied):self.query('daily_summary',day=DAY)
        self.grant()
        self.g.revoke()
        with self.assertRaises(gate.GateDenied):self.query('daily_summary',day=DAY)

    def test_rechecked_exclusion_and_active_session_after_audit(self):
        self.grant()
        audit=self.g.audit
        def hide(result,operation='scoped_count'):
            audit(result,operation)
            if result=='allowed':
                with api.database(self.store) as c:
                    c.execute("insert into ll_review values(?,'排除','')",(self.events[0]['id'],))
        with patch.object(self.g,'audit',side_effect=hide):
            with self.assertRaises(gate.GateDenied):self.range('memory_search',term='星河')
        self.assertEqual(self.range('memory_search',term='星河')['status'],'no_approved_evidence')
        with api.database(self.store) as con:
            con.execute('delete from ll_review where id=?',(self.events[0]['id'],))
        def lock(result,operation='scoped_count'):
            audit(result,operation)
            if result=='allowed':(self.lab.vault/'Unlocked').rename(self.lab.vault/'Locked')
        with patch.object(self.g,'audit',side_effect=lock):
            with self.assertRaises(gate.GateDenied):self.range('memory_search',term='星河')

    def test_absent_evidence_and_hidden_plan_secrets_refuse(self):
        self.proj['selections'][0]['excerpt']='编造的另一条文字'
        self.write_projection();self.grant()
        self.assertEqual(self.query('evidence_excerpt',day=DAY,ref='project-one')['status'],'no_approved_evidence')
        self.proj['selections'][0]['excerpt']='https://test.invalid/not-a-permitted-link'
        self.write_projection()
        with self.assertRaises(ValueError):self.grant()

    def test_actual_isolated_stdio_and_operator_status(self):
        opts=['--control',str(self.lab.control.resolve()),'--vault',str(self.lab.vault.resolve()),'--synthetic']
        commands=[sys.executable,'-IB',str(SOURCE/'local_vault_read.py')]
        sha=hashlib.sha256(self.path.read_bytes()).hexdigest()
        def local(*args,raw=None):
            return subprocess.run([*commands,*opts,*args],input=raw,capture_output=True,text=True,timeout=15)
        grant=local('grant','--from-day',DAY,'--through-day',LATER,'--kind','note','--kind','activity',
                    '--typed-plan-sha256',sha,raw=TOKEN+'\n')
        self.assertEqual(grant.returncode,0,grant.stdout+grant.stderr)
        self.assertIn('project_history',json.loads(local('status').stdout)['typed_views'])
        request=dict(jsonrpc='2.0',id=3,method='tools/call',params=dict(name='query_view',
                         arguments=dict(view='daily_summary',day=DAY,kinds=['note'])))
        messages=[dict(jsonrpc='2.0',id=1,method='initialize',params=dict(protocolVersion='2025-11-25')),
                  dict(jsonrpc='2.0',method='notifications/initialized'),
                  dict(jsonrpc='2.0',id=2,method='tools/list'),request]
        def tunnel(typed):
            return subprocess.run([sys.executable,'-IB',str(SOURCE/'cp13_tunnel_bridge.py'),'--stdio',*opts],
                input=''.join(json.dumps(m)+'\n' for m in messages),capture_output=True,text=True,timeout=25,
                env=dict(os.environ,LIFELOG_LOCAL_TOKEN=TOKEN,LIFELOG_ENABLE_LOCAL_BRIDGE='1',
                         LIFELOG_ENABLE_TYPED_BRIDGE='1' if typed else '0'))
        denied=tunnel(False)
        self.assertEqual(denied.returncode,0,denied.stderr)
        self.assertEqual(json.loads(denied.stdout.splitlines()[-1])['error']['code'],-32602)
        success=tunnel(True)
        self.assertEqual(success.returncode,0,success.stderr)
        result=[json.loads(x) for x in success.stdout.splitlines()]
        self.assertIn('query_view',[r['name'] for r in result[1]['result']['tools']])
        self.assertEqual(result[2]['result']['structuredContent']['evidence'][0]['ref'],'project-one')
        self.assertNotIn(TOKEN,success.stdout)
        self.assertEqual(json.loads(local('history').stdout)['events'][-1]['operation'],'daily_summary')
        self.assertEqual(json.loads(local('revoke').stdout),{'enabled':False})
        self.assertEqual(json.loads(local('status').stdout),{'status':'disabled'})

    def test_transport_rejects_unexpected_metadata(self):
        self.grant()
        args=dict(view='daily_summary',day=DAY,kinds=['note'],token=TOKEN)
        request=self.mod.request(args,gate.date,gate.kinds,gate.TOKEN)
        result=self.query('daily_summary',day=DAY)
        self.assertEqual(self.mod.validate_response(result,request),result)
        result['evidence'][0]['secret_token']='malformed'
        with self.assertRaises(ValueError):self.mod.validate_response(result,request)


if __name__=='__main__':unittest.main(verbosity=2)
