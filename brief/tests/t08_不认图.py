"""换到一个不认图的模型（收到图就回 400），「识图」开着。看试用通不通、换好以后读不读得了"""
from 公用 import *; import time as _t, traceback; traceback.print_exc=lambda *a,**k: None
from 假模型 import *
U=dict(prompt_tokens=1000,completion_tokens=50); S=假接口(lambda b:(400,'unknown variant `image_url`, expected `text`',None) if '<图>' in 文(b) else (200,'主线 | 假的主线',U))
换时钟(llm); llm.SET.update({'接口':S.url,'识图':True}); B.peak=lambda ts=None: False; live.llm.reload=lambda: None
print('试一句：%r（空的 = 通了，会换上）'%llm.trial(S.url,'text-only','k'*20))
now=store.now_ms(); base=now-3*3600000
存(1001,[(k,'甲',base+k*20000,'第%d句'%k) for k in range(60)]); store.set_group('A',about='假说明')
with store.writing() as c: c.execute("insert into imgs values ('A5',0,'%s.jpg','http://x',0)"%('a'*32))
pic.small=lambda f,side=1024:(b'\xff\xd8\xff'+'假图'.encode(),'image/jpeg'); B.load(); K=dict(bad=0,pick=_t.time(),due=_t.time(),bak=_t.time())
for i in range(2): live.step(K); print('读一轮：还没读的',len(B.S.unread('A',今天)),'条｜停了：%r'%live.ST['stop'][:90]); live.go()
