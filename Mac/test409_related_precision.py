"""Candidate selection and literal support. Native scores here test protocol only."""
import unittest
from WorkerSource import related_evidence as r


def row(i,k,text,d='2026-12-14'):
    return dict(id=str(i),kind=k,at=i*100,day=d,excerpt=text)


class EvidencePrecision(unittest.TestCase):
    def test_history_selection_before_cap(self):
        stuff=[row(i,'web','不同网页活动公告第%d期'%i) for i in range(30)]
        stuff += [row(80,'image','长湖大桥修缮工程验收', '2026-12-12'),
                  row(81,'web','长湖大桥修缮工程如期竣工', '2026-12-11')]
        sel,metrics=r.choose(stuff,{'2026-12-14'})
        self.assertLessEqual(metrics['selected_sources']['web'],8)
        self.assertEqual(len(r.pairs(sel,[])),1)
        self.assertEqual(r.choose(stuff[::-1],{'2026-12-14'})[0],sel)

    def test_competing_identifiers_and_ui(self):
        for x,y in [('summerlabs/lighthouse-alpha','summerlabs/lighthouse-beta'),
                    ('Marble Station', 'Marble Stationary'),
                    ('系统设置通知中心','系统设置通知权限'),
                    ('确认并提交申请编号123','确认并提交申请编号456')]:
            self.assertFalse(r.pairs([row(1,'image',x),row(2,'web',y)],[[1,0,99]]))

    def test_partial_identifier_requires_corroboration(self):
        rows=[row(1,'image','截图显示 winterlabs/wildflower-'),
              row(2,'web','资料 winterlabs/wildflower-reader'),
              row(3,'web','另一个页面 winterlabs/wildflower-reader')]
        self.assertFalse(r.pairs(rows,[]))
        self.assertFalse(r.pairs(rows,[[0,1,51]]))
        pairs=r.pairs(rows,[[0,1,68],[0,2,85]])
        self.assertEqual(len(pairs),1)
        self.assertIn('不完整',pairs[0]['reason'])
        self.assertIn('不代表阅读',pairs[0]['reason'])
        self.assertIn('winterlabs/wildflower-',pairs[0]['reason'])

    def test_near_duplicate_vs_negated_followup(self):
        text='水杉林自然观察活动'
        first=row(1,'note',text)
        self.assertFalse(r.pairs([first,row(2,'note',text+'周五')],[[0,1,96]]))
        self.assertTrue(r.pairs([first,row(2,'note','取消'+text)],[[0,1,96]]))

    def test_short_subject_needs_second_object_and_native_support(self):
        rows=[row(1,'note','周末去体育馆打球'),row(2,'voice','我去体育馆看球赛')]
        self.assertFalse(r.pairs(rows,[]))
        self.assertTrue(r.pairs(rows,[[0,1,81]]))
        rows[1]=row(2,'voice','我去体育馆取快递')
        self.assertFalse(r.pairs(rows,[[0,1,81]]))

    def test_generic_predicates_and_shared_suffixes(self):
        for x,y in [('请尽快办理相关业务 信用卡','请尽快办理相关业务 体检'),
                    ('南岸网络管理服务平台','云岭体育管理服务平台'),
                    ('设备固件版本不兼容','蓝牙软件版本不兼容')]:
            self.assertFalse(r.pairs([row(1,'note',x),row(2,'image',y)],[[0,1,96]]))

    def test_standalone_heading_or_site_suffix_is_not_enough(self):
        for first,second in [('石材厂 | 供应商服务门户','园艺店 | 供应商服务门户'),
                             ('服务信息发布栏：燕麦报价','服务信息发布栏：牛奶进货')]:
            self.assertFalse(r.pairs([row(1,'image',first),row(2,'web',second)],[[0,1,98]]))
