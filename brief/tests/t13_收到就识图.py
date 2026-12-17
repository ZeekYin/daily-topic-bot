"""收进来的消息先排队识图，下一步就看，不等读到那段"""
from 公用 import *; import time as _t
B.peak = lambda ts=None: False; llm.SET.update({'边聊边看': True, '高峰也读': True, '识图': True})
calls = []; B.see = lambda ids, m, **k: calls.append(list(ids)) or 0
napcat.who = lambda: dict(key=lambda q: 'q%s' % q, me='我的uid', remark={}, groups=[('1001', '假群甲')], t=_t.time())
napcat.fill = lambda *a, **k: True
B.load(); now = store.now_ms()
ev = lambda k: dict(post_type='message', message_type='group', group_id=1001, message_id=700000 + k, time=now // 1000, user_id=5, sender=dict(user_id=5, nickname='丁'), message=[dict(type='image', data=dict(file='假%d.jpg' % k, subType=0))])
live.save([ev(1), ev(2), ev(3)]); print('收进来 3 条，排队等识图：', len(live.PICQ))
live.over = lambda: False; live.HOOK.update(busy=lambda: False, daily=lambda d: None)
K = dict(bad=0, pick=_t.time(), due=_t.time(), bak=_t.time()); live.step(K)
print('走一步：识图调了 %d 次、%d 条｜队列剩 %d｜停了：%r' % (len(calls), sum(map(len, calls)), len(live.PICQ), live.ST['stop']))
llm.SET['边聊边看'] = False; live.PICQ.extend(str(i) for i in range(5000)); live.step(K)
print('实时分析关着、攒了 5000 条：走一步后队列剩', len(live.PICQ), '｜识图又调了', len(calls) - 1, '次')
