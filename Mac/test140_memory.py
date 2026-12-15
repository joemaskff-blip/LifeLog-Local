"""0.14 synthetic retrieval quality gate; Python standard library only.

From repo root: python3 -B Mac/test140_memory.py -v
Metrics:        python3 -B Mac/test140_memory.py --benchmark
Local model:    python3 -B Mac/test140_memory.py --benchmark --with-model

Default mode forces missing BGE/Qwen and uses no network or real data. The
semantic case is reported as skipped unless an existing local BGE is requested.
"""
import argparse
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

WORKER = Path(__file__).resolve().parent / 'WorkerSource'


def load(name):
    spec = importlib.util.spec_from_file_location(name, WORKER / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


api, atlas = load('lifelog'), load('atlas')
memory = atlas.memory
DAY = '2026-12-15'
CLOCK = api.bounds(DAY)[0] + 14 * 3600000

# name, type, device, day, hour, content (static synthetic truth; not sampled).
CORPUS = (
    ('launch_old', 'note', 'Mac', '2026-12-14', 9, '星河项目原安排周三上线，尚未确认。'),
    ('launch_new', 'note', 'Mac', DAY, 9, '星河项目改到周五上线，原安排取消。'),
    ('guide', 'article', 'Mac', '2026-12-14', 11, '星河项目离线恢复指南：先校验归档。'),
    ('pixel', 'image', 'iPhone', DAY, 10, '星河项目截图文字：恢复演练通过。'),
    ('speech', 'voice', 'iPhone', DAY, 12, '星河项目录音：仍要复核恢复演练。'),
    ('lookalike', 'note', 'Mac', DAY, 10, '星河剧院原安排周三演出，改至周五。'),
    ('dentist', 'note', 'Mac', DAY, 11, '预约了周三的口腔科，医生建议拔掉智齿。'),
    ('location', 'note', 'Mac', DAY, 13, '梧桐演练地点东馆。'),
    ('blank', 'image', 'iPhone', DAY, 15, ''),
    ('unrelated', 'note', 'Mac', DAY, 16, '傍晚沿江走了三公里。'),
)

# query, all relevant IDs, expected first ID (None if no single rank required)
KEYWORD_CASES = (
    ('星河项目', ('launch_old', 'launch_new', 'guide', 'pixel', 'speech'), None),
    ('2026-12-14 上午 星河项目 随记', ('launch_old',), 'launch_old'),
    ('2026-12-15 星河项目 随记', ('launch_new',), 'launch_new'),
    ('昨天 星河项目 网页', ('guide',), 'guide'),
    ('今天 iPhone 星河项目 截图和录音', ('pixel', 'speech'), None),
    ('“恢复演练通过”', ('pixel',), 'pixel'),
    ('“星河剧院”', ('lookalike',), 'lookalike'),
    ('2026-12-13 星河项目', (), None),
    ('星河项目 交易日志', (), None),
    ('钛合金土星海运', (), None),
)
SEMANTIC_CASE = ('今天关于看牙的随记', ('dentist',), 'dentist')


def uid(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'lifelog-014-fixture/' + name))


BY_ID = {uid(r[0]): r for r in CORPUS}


def seed(c, home):
    atlas.daily.schema(c)
    for name, kind, device, day, hour, content in CORPUS:
        at = api.bounds(day)[0] + hour * 3600000
        media = kind in ('image', 'voice')
        ident = uid(name)
        api.maclog(c, [dict(id=ident, at=at, kind='note' if media else kind,
                            app='sample.invalid' if kind == 'article' else '',
                            body='' if media else content)])
        with c:
            if media:
                raw = ('synthetic-raw-' + name).encode()
                digest = hashlib.sha256(raw).hexdigest()
                ext = '.png' if kind == 'image' else '.m4a'
                path = api.raw_path(home, digest, ext)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                c.execute('update items set kind=?,device=?,digest=?,ext=? where id=?',
                          (kind, device, digest, ext, ident))
                c.execute('insert into local_media values(?,?,?,?,1,0)',
                          (digest, kind, 'done' if content else 'no_text',
                           json.dumps(dict(text=content), ensure_ascii=False)))
            elif device != 'Mac':
                c.execute('update items set device=? where id=?', (device, ident))


def settings(item=None):
    return argparse.Namespace(day=DAY, item=item, reserve_mib=0, auto=False)


def search(c, home, query='', item=None, **request):
    return memory.run(c, home, api, settings(item), dict(q=query, **request))


def citation_ok(c, home, row):
    fact = BY_ID.get(row.get('id'))
    if not fact:
        return False
    name, kind, device, day, hour, content = fact
    detail = search(c, home, item=uid(name))
    if row['device'] != device or row['when'][:13] != f'{day} {hour:02}':
        return False
    if detail['source'] != row['source'] or row['text'] not in detail['text']:
        return False
    if kind in ('image', 'voice'):
        return (bool(detail['path']) and not detail['warning'] and
                Path(detail['path']).read_bytes() == ('synthetic-raw-' + name).encode())
    return detail['text'] == content


def measure(c, home, cases, k=5):
    out = []
    for query, names, first in cases:
        wanted = {uid(name) for name in names}
        result = search(c, home, query)
        hits = result['rows'][:k]
        ids = [row['id'] for row in hits]
        matched = wanted.intersection(ids)
        first_relevant = next((i for i, x in enumerate(ids, 1) if x in wanted), None)
        out.append(dict(query=query, relevant=len(wanted), returned_top_k=len(hits),
                        all_returned=result['count'], matched=len(matched),
                        false_associations=len(hits)-len(matched),
                        first_relevant=first_relevant,
                        rank_expectation_passed=first is None or bool(ids and ids[0] == uid(first)),
                        citations=sum(citation_ok(c,home,row) for row in hits),
                        reasons=[row['reason'] for row in hits]))
    relevant = sum(r['relevant'] for r in out)
    retrieved = sum(r['returned_top_k'] for r in out)
    good = sum(r['matched'] for r in out)
    return dict(k=k, cases=out, micro_recall=good/relevant if relevant else None,
                micro_precision=good/retrieved if retrieved else None,
                citation_accuracy=sum(r['citations'] for r in out)/retrieved if retrieved else None,
                false_association_rate=sum(r['false_associations'] for r in out)/retrieved if retrieved else None,
                mrr=sum((1/r['first_relevant'] if r['first_relevant'] else 0)
                        for r in out if r['relevant'])/max(1,sum(bool(r['relevant']) for r in out)),
                negative_queries_with_hits=sum(r['all_returned']>0 for r in out if not r['relevant']))


class MemoryQuality(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)/'vault'
        ctx = api.database(self.home)
        self.c = ctx.__enter__()
        self.addCleanup(ctx.__exit__,None,None,None)
        seed(self.c, self.home)
        for override in (patch.object(api,'now',return_value=CLOCK),
                         patch.object(memory,'embed',side_effect=OSError('synthetic missing BGE')),
                         patch.object(atlas.daily,'model_ready',return_value=False)):
            override.start()
            self.addCleanup(override.stop)

    def test_fixed_keyword_quality(self):
        m = measure(self.c,self.home,KEYWORD_CASES)
        self.assertEqual((m['micro_recall'],m['micro_precision'],m['citation_accuracy'],
                          m['false_association_rate'],m['mrr'],m['negative_queries_with_hits']),
                         (1,1,1,0,1,0),json.dumps(m,ensure_ascii=False))
        self.assertTrue(all(r['rank_expectation_passed'] for r in m['cases']))

    def test_conflict_keeps_both_dated_sources_without_decision(self):
        turn = atlas.run(self.c,self.home,api,settings(),dict(mode='ask',q='星河项目 随记'))['turns'][0]
        cited = {i for hit in turn['sources'] for i in hit['refs']}
        self.assertEqual(cited,{uid('launch_old'),uid('launch_new')})
        self.assertIn('周三',turn['answer'])
        self.assertIn('周五',turn['answer'])
        self.assertIn('未获得可核验的模型摘要',turn['answer'])
        turn = atlas.run(self.c,self.home,api,settings(),dict(mode='ask',q='钛合金土星海运'))['turns'][0]
        self.assertEqual(turn['sources'],[])
        self.assertIn('资料不足',turn['answer'])

    def test_review_exclusions_apply_to_nearby_and_citations(self):
        for name,state in (('launch_old','隐藏'),('guide','排除')):
            atlas.run(self.c,self.home,api,settings(),dict(mode='review',state=state,key=uid(name)))
        found = search(self.c,self.home,'星河项目')['rows']
        self.assertNotIn(uid('launch_old'),[row['id'] for row in found])
        self.assertNotIn(uid('guide'),[row['id'] for row in found])
        # Seed an adjacent event; discovery through another item's source card
        # must not silently reintroduce the hidden item.
        with self.c:
            for distance,name in enumerate(('launch_old','guide','lookalike'),1):
                self.c.execute('update items set at=(select at from items where id=?)-? where id=?',
                               (uid('launch_new'),distance*60000,uid(name)))
        nearby = search(self.c,self.home,item=uid('launch_new'))['nearby']
        self.assertEqual([row['id'] for row in nearby],[uid('lookalike')])
        self.assertIn('周三',search(self.c,self.home,item=uid('launch_old'))['text'])
        turn = atlas.run(self.c,self.home,api,settings(),dict(mode='ask',q='星河项目'))['turns'][0]
        cited = {i for hit in turn['sources'] for i in hit['refs']}
        self.assertTrue(cited.isdisjoint({uid('launch_old'),uid('guide')}))

    def test_user_correction_and_offline_fallback(self):
        key=uid('location')
        atlas.run(self.c,self.home,api,settings(),dict(mode='review',state='纠正',key=key,q='梧桐演练地点西馆。'))
        result=search(self.c,self.home,'“西馆”')
        self.assertEqual([(r['id'],r['reason']) for r in result['rows']],[(key,'用户纠正')])
        self.assertEqual(search(self.c,self.home,'“东馆”')['count'],0)
        self.assertEqual(search(self.c,self.home,item=key)['text'],'梧桐演练地点东馆。')
        exact=search(self.c,self.home,'星河项目')
        self.assertIn('仍可按原词与时间搜索',exact['warning'])
        self.assertEqual(search(self.c,self.home,SEMANTIC_CASE[0])['count'],0)
        atlas.run(self.c,self.home,api,settings(),dict(mode='review',state='',key=key))
        self.assertEqual(search(self.c,self.home,'“东馆”')['rows'][0]['id'],key)

    def test_damaged_media_citation_never_opens_path(self):
        key=uid('pixel')
        detail=search(self.c,self.home,item=key)
        Path(detail['path']).write_bytes(b'corrupt synthetic bytes')
        detail=search(self.c,self.home,item=key)
        self.assertEqual(detail['path'],'')
        self.assertIn('已禁止打开',detail['warning'])


def benchmark(with_model):
    available=(memory.MODEL/'Embed').is_file() and (memory.MODEL/'model.onnx').is_file() and (memory.MODEL/'vocab.txt').is_file()
    with tempfile.TemporaryDirectory() as t, patch.object(api,'now',return_value=CLOCK):
        home=Path(t)/'vault'
        with api.database(home) as c:
            seed(c,home)
            with patch.object(memory,'embed',side_effect=OSError('synthetic missing BGE')):
                lexical=measure(c,home,KEYWORD_CASES)
            semantic={'status':'skipped','reason':'existing local BGE not requested or not installed'}
            if with_model and available:
                search(c,home,mode='update')
                test=measure(c,home,(SEMANTIC_CASE,))
                row=test['cases'][0]
                passed=(row['rank_expectation_passed'] and row['matched']==1
                        and test['citation_accuracy']==1 and '语义相近' in row['reasons'])
                semantic=dict(status='passed' if passed else 'failed',metrics=test)
    print(json.dumps(dict(fixture='lifelog-synthetic-retrieval-v1',keyword=lexical,semantic=semantic),
                     indent=2,ensure_ascii=False))
    return int(semantic['status']=='failed' or
               tuple(lexical[k] for k in ('micro_recall','micro_precision','citation_accuracy','false_association_rate',
                                           'mrr','negative_queries_with_hits'))!=(1,1,1,0,1,0))


if __name__=='__main__':
    def forbid_network(event, args):
        if event.startswith('socket.'):
            raise PermissionError('synthetic benchmark prohibits network access')
    sys.addaudithook(forbid_network)
    if '--benchmark' in sys.argv:
        sys.exit(benchmark('--with-model' in sys.argv))
    unittest.main()
