from test110 import AtlasTest,api,make
t=AtlasTest();t.setUp()
try:
 api.maclog(t.c,[make('note','我计划在周三完成星河项目的界面测试。'),make('article','星河项目本周更新了检索模块。')])
 r=t.request('ask',q='星河项目')['turns'][0]
 print(r['answer'])
 assert r['answer'].startswith('Qwen') and len(r['sources'])==2
finally:t.doCleanups()
