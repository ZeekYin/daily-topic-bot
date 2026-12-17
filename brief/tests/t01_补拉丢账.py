"""断线 8 小时后重新连上，这时 NapCat 的 HTTP 出几次错（刚重启、好友列表没好），看断线那 8 小时还补不补。参数：who() 先失败几次"""
from 公用 import *; import time as _t
import traceback; traceback.print_exc=lambda *a,**k: None
换时钟(live,napcat); fail=int(sys.argv[1]); empty=len(sys.argv)>2
now=store.now_ms(); T=now-8*3600000
存(1001,[(1,'甲',T,'断线前最后一条')]); 存(1002,[(2,'乙',T-5000,'断线前')]); 存(1003,[(3,'丙',T-9000,'断线前')]); B.load()
log=[]; n=[0]
def who():
    n[0]+=1
    if n[0]<=fail and not empty: raise ConnectionResetError('假的：NapCat 还没起好')
    return dict(key=lambda q:'q%s'%q,me='我的uid',remark={},groups=[] if empty and n[0]<=fail else [('1001','假群甲'),('1002','假群乙'),('1003','假群丙')],t=_t.time())
napcat.who=who; napcat.one=lambda gid,name,lo,hi,W,out=None,**kw: (log.append('%s 从 %.1f 小时前补起'%(gid,(store.now_ms()-lo)/3600000)),(0,0))[1]
threading.Thread(target=live.filler,daemon=True).start()
live.opened(); _t.sleep(0.2)
存(1001,[(100,'甲',store.now_ms(),'连上以后马上来的新消息')])       # 实时收照样在存，库里“最后一条”跳到了现在
_t.sleep(1.2)
print('who() %s %d 次 → 补拉：'%('先给空群表' if empty else '先失败',fail),log or '一个群都没补','｜库里还欠着',store.get('补拉'),'｜顶上标红 %r'%live.warn(),'｜提示 %r'%live.ST['fill'])
log.clear(); live.opened(); _t.sleep(1); print('   之后再断线重连一次 → 补拉：',log)
