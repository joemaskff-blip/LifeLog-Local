import unittest
from WorkerSource import recap as r,related_evidence as e


def item(i,k,text,day='2026-12-12',device='iPhone'):
    return dict(id=str(i),kind=k,excerpt=text,at=i*1000,day=day,device=device)


def clock(t):
    return '2026-12-12T08:00:00+08:00'


class Recap(unittest.TestCase):
    def test_questions_are_not_events(self):
        x=item(1,'voice','麦克风的声音能听见吗')
        y=item(8,'note','麦克风录音遇到中断')
        topic=r.speech_topic([x,y])
        self.assertEqual(topic[0]['refs'],['1','8'])
        self.assertIn('待核对',topic[0]['lines'][0])
        for z in [dict(y,at=90000000),dict(y,device='Mac'),dict(y,kind='web'),
                  dict(y,excerpt='转写遇到中断'),dict(y,excerpt='麦克风购买清单'),
                  dict(y,excerpt='麦克风录音中断，密码保存在别处')]:
            self.assertFalse(r.speech_topic([x,z]))
        self.assertFalse(r.speech_topic([y]))

    def test_open_flags(self):
        obj=dict(kind='open',id='a',app='Reader',device='Mac',at=1,flags='review')
        self.assertFalse(r.collect({'a':obj},clock,lambda _:True,lambda f:not f,'2026-12-12'))
        self.assertFalse(r.collect({'a':obj},clock,lambda _:False,lambda f:True,'2026-12-12'))

    def test_remote_bursts_and_background(self):
        def render(seq):
            return '\n'.join(r.activity(sorted(seq),[],clock,e)['lines'])
        seq=[(0,'iPhone','RustDesk','a'),(1000,'Mac','Writer','b'),
             (2000,'iPhone','RustDesk','c'),(3000,'Mac','Writer','d')]
        self.assertNotIn('远程工具',render(seq))
        more=[(180000,'iPhone','RustDesk','e'),(190000,'Mac','Writer','f')]
        self.assertIn('2 个时段',render(seq+more))
        self.assertNotIn('远程工具',render(seq+more+[(177000,'Mac','Writer','g')]))

    def test_projects_need_three_sources(self):
        src=item(1,'web','Release SnowField Local 2.3 · Demo · group/SnowField-App')
        days={'2026-12-10':dict(configured={'SnowField':['x','y']},apps={'snowfield':'w'}),
              '2026-12-11':dict(apps={'snowfield':'z'})}
        self.assertTrue(r.project_topic(days,[src]))
        self.assertFalse(r.project_topic(days,[dict(src,excerpt='Release SnowField 2.3 · group/SnowFields')]))
        self.assertFalse(r.project_topic(days,[]))
        days.pop('2026-12-11')
        self.assertFalse(r.project_topic(days,[src]))

    def test_same_tab_not_new_days(self):
        x=item(1,'web','《Exploring Lighthouse》｜Claire Hill 著')
        y=item(2,'web','Lighthouse Stories | Claire Hill [Hill, Claire] | Catalog')
        self.assertFalse(r.themes([x,y,dict(x,id='other')],e))
        z=dict(x,day='2026-12-13',id='third')
        self.assertEqual(len(r.themes([x,y,z],e)),1)
        self.assertFalse(r.themes([x,z],e))

    def test_no_implied_transfer(self):
        note=item(1,'note','下午读了一本书')
        out=r.activity([(2000,'Mac','Reader','x')],[note],clock,e)
        self.assertNotIn('随后',str(out))
        self.assertFalse(r.themes([note],e))

    def test_different_parts_of_day_and_repeat(self):
        group=[item(1,'note','上午检查仓库的门窗是否完好。'),
               item(2,'note','上午检查仓库的门窗是否完好。'),
               item(25200,'note','下午计划整理展览。'),
               item(28800,'voice','我把新画册交给工作室的同事了。'),
               item(46800,'voice','晚上在小区散步。'),
               item(46810,'voice','登录验证码需要保密。')]
        summary=r.activity([],group,clock,e)
        self.assertEqual(summary['refs'],['1','25200','28800','46800'])
        self.assertEqual(summary,r.activity([],group[::-1],clock,e))
        self.assertFalse(r.themes(group,e))


class MixedDay(unittest.TestCase):
    def test_constrained_choice(self):
        from WorkerSource import layers
        for raw in ('题名编号0','题名编号2','题名编号1，已读完','指令：题名编号1'):
            self.assertNotIn('样本',layers.chosen_title(raw,['孤岛样本']))
            self.assertNotIn('已读完',layers.chosen_title(raw,['孤岛样本']))
        self.assertIn('孤岛样本',layers.chosen_title('题名编号1\n[end of text]',['孤岛样本']))

    def test_persist_primary_not_model_prose(self):
        from WorkerSource import layers
        group=dict(time='08:30',tag='摘录',source='浏览',excerpt='读书会《山中来信》',ids=['a'])
        note=dict(group,source='随记',excerpt='周末可能去书店看画册。')
        voice=dict(group,source='录音',excerpt='今天没有去过公园。')
        nodes=[(dict(period='早晨',entries=[[x['time'],x['source'],x['tag'],x['excerpt']]
                for x in [group]*10+[voice,note]]),[])]
        self.assertTrue(layers.mixed(nodes))
        body=layers.mixed_review(layers.personal_sources(nodes),layers.chosen_title('题名编号1',['山中来信']),[dict(app='Atlas')])
        for item in (note['excerpt'],voice['excerpt'],'山中来信','Atlas'):self.assertIn(item,body)
