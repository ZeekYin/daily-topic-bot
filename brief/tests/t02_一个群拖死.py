"""补拉时有一个群每回都报错，看排在它后面的群补不补得上；重新连上几次以后呢；夜里的日报还出不出"""
from 公用 import *; import time as _t
import traceback; traceback.print_exc=lambda *a,**k: None
换时钟(live,napcat); B.peak=lambda ts=None: False; llm.SET.update({'每天几点出':0})
T=store.now_ms()-8*3600000
for i in range(6): 存(1001+i,[(i,'甲',T-i,'断线前')])
存(1001,[(99,'甲',几点(昨天,12),'昨天的一条')])
B.load(); live.ST['conn']='连着'; tried=[]; done=set(); bad='1002'
print('出事前，该不该出昨天的日报：',live.due())
napcat.who=lambda: dict(key=lambda q:'q%s'%q,me='我的uid',remark={},groups=[(str(1001+i),'假群%d'%i) for i in range(6)],t=_t.time())
def one(gid,name,lo,hi,W,out=None,**kw):
    tried.append(gid)
    if gid==bad: raise RuntimeError('假的：这个群的历史拉不动')
    done.add(gid); return 0,0
napcat.one=one
threading.Thread(target=live.filler,daemon=True).start()
for k in range(3):
    live.opened(); _t.sleep(1.5)
    print('第 %d 次连上：补成的群'%(k+1),sorted(done),'｜试过的',tried,'｜停了没',live.HALT[0],'｜库里还欠',len(store.get('补拉',{})),'个群'); tried.clear()
print('今天页提示：',live.ST['fill'],'｜顶上标红：%r'%live.warn())
print('这时该不该出昨天的日报：',live.due(),'（None = 不出）')
