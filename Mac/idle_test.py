import tempfile,time,ctypes,subprocess,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,'LifeLog.app/Contents/Resources')
import analysis as p
class Clock:
 def __init__(self):
  self.calls=0
 def __call__(self,*args):
  self.calls+=1
  return 140 if self.calls==1 else 0
class Fake:
 CGEventSourceSecondsSinceLastEventType=Clock()
assert p.model_ready()
start=time.monotonic()
processes=[]
real=subprocess.Popen
def spawn(*args,**kwargs):
 proc=real(*args,**kwargs)
 processes.append(proc)
 return proc
with tempfile.TemporaryDirectory() as directory:
 root=Path(directory)
 with patch.object(ctypes,'CDLL',return_value=Fake()),patch.object(subprocess,'Popen',side_effect=spawn):
  try:p.infer(root,dict(excerpts=['测试恢复操作后自动中断。'*12]*12),True)
  except InterruptedError:pass
  else:raise AssertionError('not interrupted')
 assert not list(root.iterdir())
 assert processes and processes[0].poll() is not None
 print('PASS idle cancellation with simulated input',round(time.monotonic()-start,2))
