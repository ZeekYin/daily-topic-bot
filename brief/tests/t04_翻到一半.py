"""补拉一个群翻到第 3 页时，NapCat 说“消息xxx不存在”（锚点的编号被挤掉了）。看少拉了多少、有没有人知道"""
from 公用 import *; import time as _t, re
换时钟(live,napcat); now=store.now_ms(); T=now-8*3600000
存(1001,[(1,'甲',T,'断线前最后一条')]); B.load()
hist=[dict(message_id=1000+i,time=(T+(i+1)*28800)//1000,user_id=5,sender=dict(user_id=5,nickname='丁'),message=[dict(type='text',data=dict(text='断线期间第%d条'%i))],real_seq=i) for i in range(1000)]
pages=[0]; forget=int(sys.argv[1])
def call(action,**p):
    if action!='get_group_msg_history': return []
    pages[0]+=1; seq=p.get('message_seq')
    if seq is None: return dict(messages=hist[-100:])
    if pages[0]==forget: raise RuntimeError('get_group_msg_history：消息%s不存在'%seq)
    i=next(k for k,m in enumerate(hist) if str(m['message_id'])==seq); return dict(messages=hist[max(0,i-99):i+1])
napcat.call=call; napcat.who=lambda: dict(key=lambda q:'q%s'%q,me='我的uid',remark={},groups=[('1001','假群甲')],t=_t.time())
threading.Thread(target=live.filler,daemon=True).start(); live.opened(); _t.sleep(2)
c=store.db(); print('第 %s 页说不存在 →'%(forget or '无'),'断线期间该有 1000 条，补回来',c.execute("select count(*) from msgs where t like '断线期间%'").fetchone()[0],'条｜库里还欠着',store.get('补拉'),'｜why=%r 标红=%r'%(live.ST['why'],live.warn()))
