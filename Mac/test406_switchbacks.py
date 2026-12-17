import importlib.util
import unittest
from pathlib import Path

p=Path(__file__).parent/'WorkerSource/research_observations.py'
spec=importlib.util.spec_from_file_location('r2_observation_test',p)
obs=importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)

def interval(name, a,b, i, device='Mac',precision='ms'):
    return dict(app=name,category={'AI':'AI 工具','editor':'开发'}.get(name,'浏览'),
                start_ms=a,end_ms=b,refs=[str(i)+'a',str(i)+'b'],device=device,
                time_observed=True,precision=precision)


class Switchbacks(unittest.TestCase):
    def apply(self,ss,points=(),signals=(),gap=5,truncated=False):
        return obs.switchback_bucket(dict(sessions=ss,points=points,signals=signals,truncated=truncated),gap,60)
    def test_exact_gap_one_per_ai_and_proof(self):
        chain=[interval('browser',0,1000,1),interval('AI',6000,6500,2),interval('browser',11500,13000,3)]
        web=dict(id='web2',kind='web',device='Mac',time_observed=True,precision='ms',start_ms=12000)
        r=self.apply(chain+[dict(chain[1],refs=['dup1','dup2'])],[web])
        self.assertEqual((r['matched'],r['opportunity'],r['with_web_sample']),(1,1,1))
        self.assertEqual(r['examples'][0]['source_refs'],['1a','1b','2a','2b','3a','3b'])
        self.assertEqual(self.apply(chain,gap=2)['matched'],0)
    def test_overlap_rejects_and_does_not_auto_correct(self):
        chain=[interval('browser',0,1000,1),interval('AI',1000,2000,2),
               interval('editor',1500,1900,4),interval('browser',2000,3500,3)]
        r=self.apply(chain)
        self.assertEqual(r['matched'],0)
        self.assertEqual(r['devices'][0]['overlapping_intervals_excluded'],2)
    def test_gap_bad_clock_device_and_nonreturn(self):
        a,b,c=interval('browser',0,1000,1),interval('AI',1000,2000,2),interval('otherbrowser',2000,3500,3)
        self.assertEqual(self.apply([a,b,c])['opportunity'],1)
        self.assertEqual(self.apply([a,b,c])['matched'],0)
        c=dict(c,app='browser',device='iPhone')
        self.assertEqual(self.apply([a,b,c])['matched'],0)
        c=dict(c,device='Mac')
        gap=dict(id='gap',kind='gap',device='Mac',time_observed=True,precision='ms',start_ms=1000)
        self.assertEqual(self.apply([a,b,c],[gap],[dict(device='Mac',refs=['gap'])])['matched'],0)
        self.assertEqual(self.apply([a,dict(b,precision='min'),c])['matched'],0)
        self.assertIsNone(self.apply([a,b,c],truncated=True)['matched'])

if __name__=='__main__':
    unittest.main()
