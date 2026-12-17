"""正在边读的时候，在「设置」里换一家。旧的那次请求会发给谁、带谁的密钥；换好以后还读不读"""
from 公用 import *; import time as _t, traceback; traceback.print_exc=lambda *a,**k: None
from 假模型 import *; import app
U=dict(prompt_tokens=1000,completion_tokens=50); ok=lambda b:(200,'主线 | 假的主线',U)
def slow(b): _t.sleep(.8); return ok(b)
旧=假接口(slow); 新=假接口(lambda b: ok(b) if b['model']=='new-model' else (404,'model not found: '+b['model'],None))
open(os.path.join(ROOT,'mvp','设置.json'),'r').close()
bak=open(llm._f,encoding='utf-8').read()
llm.SET.update({'接口':旧.url,'模型':'old-model','识图':False}); B.peak=lambda ts=None: False
llm.keep=lambda key,_k=llm.keep: _k(key)
now=store.now_ms(); base=now-3*3600000
for g in (1001,1002,1003): 存(g,[(g*1000+k,'甲乙丙'[k%3],base+k*20000,'第%d句普通的话'%k) for k in range(60)])
for g in 'ABC': store.set_group(g,about='假说明')
B.load(); K=dict(bad=0,pick=_t.time(),due=_t.time(),bak=_t.time()); live.llm.reload=lambda: None       # 不让它把 设置.json 里的真接口读回来
def ws(s): llm.SET.update(s)
app.write_set=ws
try:
    th=threading.Thread(target=live.step,args=(K,)); th.start(); _t.sleep(.3)            # 边读正在读第一个群
    app.put_api(dict(url=新.url,model='new-model',key='new-key-1234567890')); print('网页上说：通了，换好了')
    th.join(); _t.sleep(.1)
    print('新接口收到的：',[(x['code'],x['model'],x['key'][:7]) for x in 新.log]); print('旧接口收到的：',[(x['code'],x['model'],x['key'][:7]) for x in 旧.log])
    print('边读停了没：%r'%live.ST['stop'][:80],'｜标红 %r'%live.warn())
finally: open(llm._f,'w',encoding='utf-8').write(bak)
