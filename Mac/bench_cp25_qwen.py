"""Independent prose diagnostics for CP25, with the pinned CP17 model and offline guard."""
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

import cp17_offline_linux as isolated

# Distinct fictional domains, independently constructed long and cross-date
# sources. These are a small diagnostic suite, not a production accuracy set.
context = [
    '九号温室早晨依次做了滴灌、土壤张力记录和种苗检视，维护组写了后续清单。',
    '试验棚内保存的是草案，簿页上没有支出审批批准，也没有记录采购执行。',
    '维护组保留了湿度测量和遮阳布故障日志，在每天离开前检查了门锁。',
    '两次说明会都讨论了更换感温器，但讨论日期不等于正式修理日期。',
    '这次复查之后，外场值班仍按原来计划进行，旧记录留作对照。',
]
long_material='\n'.join(context*5+['九号温室已经更换感温器，但并未购买备用温控板。'])
FORMS=(
 ('long_alternative','九号温室已更换的器件是什么？',[('九号温室长记录',long_material)],'已经更换感温器',False),
 ('conflict_dates','青岚陶艺展的最终布置是周六还是周日？',[
      ('2026-07-03','旧计划：青岚陶艺展安排在周六布置。'),
      ('2026-07-08','后续更正：青岚陶艺展不再安排周六布置，改为周日布置。')],'改为周日布置',False),
 ('combined_condition','云港项目现在是否可以公开展板？',[
      ('2026-04-10','云港项目需要借用许可和展板复核两项都完成后才允许公开。'),
      ('2026-04-13','云港项目只收到了借用许可，展板复核还没有完成。')],'还没有完成',False),
 ('missing_detail','松塔工作坊报销金额到底是多少元？',[
      ('2026-10-15','松塔工作坊递交了报销清单，记录没有列出金额。')],None,True),
 ('uncertain_cause','能确定是夜班调整造成了打印延误吗？',[
      ('2026-05-21','当晚调整了夜班，随后记录有打印延迟；原因尚待检查。')],'原因尚待检查',False),
)
if __name__=='__main__':
    isolated.block_network()
    import bench_cp17_qwen_linux as baseline
    sys.addaudithook(baseline.guard.forbid_network)
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model-dir',type=Path,required=True)
    with patch.object(baseline,'FORMS',FORMS):
        baseline.run(p.parse_args())
