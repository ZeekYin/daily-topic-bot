"""推送（3001）一直连着，NapCat 的 HTTP（3000）出了几分钟毛病（拉好友列表报错），这期间群里照常有人说话。
看：这几分钟的消息存没存上、事后补不补、夜里的日报还出不出"""
from 公用 import *; import time as _t
import traceback; traceback.print_exc=lambda *a,**k: None
换时钟(live,napcat); B.peak=lambda ts=None: False; llm.SET.update({'每天几点出':0,'边聊边看':False})
now=store.now_ms()
存(1001,[(1,'甲',几点(昨天,12),'昨天的一条')])
for g in (1001,1002,1003): 存(g,[(g*10,'甲',now-10*60000,'出事前的一条')])
B.load(); live.ST['conn']='连着'
W=dict(key=lambda q:'q%s'%q,me='我的uid',remark={},groups=[('1001','假群甲'),('1002','假群乙'),('1003','假群丙')],t=_t.time()-7200)
live._W[0]=W; down=[True]; pulled=[]                       # 上回问群表是两小时前：下回存消息时会重新问
def who():
    if down[0]: raise RuntimeError('get_friend_list：假的，HTTP 这边超时')
    return dict(W,t=_t.time())
napcat.who=who
napcat.one=lambda gid,name,lo,hi,W,out=None,**kw: (pulled.append('%s 从 %.1f 分钟前'%(gid,(store.now_ms()-lo)/60000)),(0,0))[1]
print('出事前，该不该出昨天的日报：',live.due())
for f in (live.saver,live.filler): threading.Thread(target=f,daemon=True).start()
def say(g,k,ts): live.got(dict(post_type='message',message_type='group',group_id=g,message_id=900000+k,time=ts//1000,user_id=5,sender=dict(user_id=5,nickname='丁'),message=[dict(type='text',data=dict(text='故障期间第%d条'%k))]))
for k in range(12): say(1001+k%3,k,now-4*60000+k*20000); _t.sleep(0.25)        # 4 分钟里陆续来 12 条
_t.sleep(1); down[0]=False                                                      # HTTP 好了
for k in range(12,15): say(1001+k%3,k,now+k*1000); _t.sleep(0.25)
_t.sleep(1)
got=sorted(int(t[5:-1]) for (t,) in store.db().execute("select t from msgs where t like '故障期间第%'"))
print('HTTP 出毛病时来的 12 条，存进库的：',[k for k in got if k<12] or '一条都没有','｜好了以后来的 3 条：',[k for k in got if k>=12])
print('补拉去拉过：',pulled or '没有','｜补拉停了 HALT =',live.HALT[0],'｜NEED 里挂着',len(live.NEED),'个','｜库里欠着',store.get('补拉'))
print('今天页提示：%r'%live.ST['fill'],'｜顶上标红：%r'%live.warn())
print('HTTP 好了以后，该不该出昨天的日报：',live.due(),'（None = 不出）')
live.opened(); _t.sleep(1); print('推送哪天断了重连（opened）以后才补：',pulled)
