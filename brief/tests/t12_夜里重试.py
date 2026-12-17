"""夜里自动生成没成：隔 1 小时再试，最多 3 回；成了、点了停就不再试"""
from 公用 import *; import time as _t
y = 昨天; f = store.path('auto.jsonl'); now = int(_t.time())
def 写(*xs):
    with open(f, 'w', encoding='utf-8') as h:
        for ok, stop, ago in xs: h.write(json.dumps(dict(day=y, ok=ok, stop=stop, at=now - ago)) + '\n')
    return live.tried(y)
print('失败 10 分钟前 → 不再试吗', 写((False, False, 600)))
print('失败 2 小时前 → 不再试吗', 写((False, False, 7200)))
print('失败 3 回了   → 不再试吗', 写((False, False, 9000), (False, False, 8000), (False, False, 7200)))
print('成了           → 不再试吗', 写((True, False, 7200)))
print('点了停         → 不再试吗', 写((False, True, 7200)))
print('老格式没 at 的失败 → 不再试吗', 写((False, False, now)))
