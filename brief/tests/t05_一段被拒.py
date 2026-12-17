"""三个群都攒够一段。第一个群那段里有句话，接口的内容审核不让过（HTTP 400）。看别的群还读不读、点“接着读”有没有用、夜里的日报出不出得来"""
from 公用 import *; import time as _t, traceback; traceback.print_exc=lambda *a,**k: None
from 假模型 import *
clock=换时钟(live,llm,brief:=B); U=dict(prompt_tokens=1000,completion_tokens=50)
def rule(b):
    t=文(b)
    if '【雷】' in t: return 400,'Content Exists Risk',None
    if '请从里面挑出' in t or 'JSON 数组' in t: return 200,'[]',U
    return 200,'主线 | 假的主线',U
S=假接口(rule); llm.SET.update({'接口':S.url,'识图':False,'高峰也读':True}); B.peak=lambda ts=None: False
now=store.now_ms(); base=max(几点(今天,0,5),now-3*3600000)
for d,t0 in ((昨天,几点(昨天,12)),(今天,base)):
    for i,g in enumerate((1001,1002,1003)):
        存(g,[(hash((d,g,k))%10**9,'甲乙丙'[k%3],t0+k*20000,('【雷】' if i==0 and k==30 else '')+'这是%s第%d句普通的话'%(d[-2:],k)) for k in range(60)])
for g in 'ABC': store.set_group(g,about='假说明')
B.load(); K=dict(bad=0,pick=0,due=_t.time(),bak=_t.time())
un=lambda: {g:len(B.S.unread(g,今天)) for g in 'ABC'}
print('开始，没读的：',un())
for k in range(4):
    live.step(K); print('第 %d 轮：没读的'%(k+1),un(),'｜停了：%r'%live.ST['stop'][:60],'｜顶上标红：%r'%live.warn(),'｜发了几次',len(S.log))
    live.go()                                   # 你点了“接着读”
print('--- 出昨天的日报（手动点三次）')
for k in range(3):
    try: B.run([昨天]); print('出来了')
    except llm.Stop as e: print('第 %d 次：没出来：%s'%(k+1,str(e)[:60]))
print('昨天的日报文件在不在：',昨天 in B.brief_keys())
