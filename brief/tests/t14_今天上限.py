"""「今天」：每日推送上限到了就只挂新进展；好友近况、参考浏览记录两个开关进不进提示词"""
from 公用 import *; import time as _t
from 假模型 import 假接口, 文
U = dict(prompt_tokens=1000, completion_tokens=50); seen = []; R = [0]
now = store.now_ms(); 存(1001, [(i, '甲', now - (40 - i) * 60000, '第%d条' % i) for i in range(1, 31)]); B.load(); ids = sorted(B.S.I, key=lambda x: B.S.I[x]['ts'])
def rule(b):
    t = 文(b)
    if '今天已经叫过我' not in t: return 200, '[]', U
    seen.append(t); R[0] += 1; k = R[0] * 3
    xs = [dict(title='第%d轮新事%d' % (R[0], j), ids=[ids[k + j]], quote='第%d条' % (k + j)) for j in range(3)]
    if R[0] == 3: xs[0] = dict(title='第一件有新进展', ids=[ids[k]], quote='x', same='1')
    return 200, json.dumps(xs, ensure_ascii=False), U
S = 假接口(rule); llm.SET.update({'接口': S.url, '每日推送上限': 4}); B.peak = lambda ts=None: False
def 记(i): store.save_read('A' if False else B.S.I[ids[i]]['g'], 今天, [ids[i]], {ids[i]: '%s | 假群 甲 | 第%d件事 | 「第%d条」' % (ids[i], i, i)}, [], '边读')
after = 0
for r in range(1, 4):
    for i in range(r * 3, r * 3 + 3): 记(i)
    n, after = B.now_pick(今天, after, llm.meter())
    ps = store.picks(今天); print('第 %d 轮：这轮挑中 %d｜「今天」共 %d 件｜有新进展的 %d 件' % (r, n, len(ps), sum(len(p.get('log', [])) > 1 for p in ps)))
t = seen[-1]; print('满了以后提示词里说：', '叫满了' in t, '｜一天最多 4 件：', '一天最多 4 件' in t)
print('好友近况开着：', '好友（带★）的近况' in seen[0])
llm.SET['推送好友近况'] = False; 记(20); B.now_pick(今天, after, llm.meter()); print('关了以后：', '好友平常的闲聊、近况不算' in seen[-1], '｜还有近况那条：', '好友（带★）的近况' in seen[-1])
with open(store.path('likes.jsonl'), 'a', encoding='utf-8') as f: f.write(json.dumps(dict(key=今天, k='x1', how='定位', title='某件看过的事'), ensure_ascii=False) + '\n')
print('参考浏览记录开着：', '某件看过的事' in B.taste(今天)); llm.SET['参考浏览记录'] = False; print('关了：', '某件看过的事' in B.taste(今天))
