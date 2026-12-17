"""推送这条 WebSocket 一直连着，QQ 自己掉线 40 分钟又上线（心跳 online: false → true）。看会不会去补那 40 分钟"""
from 公用 import *; import time as _t
now=store.now_ms(); 存(1001,[(1,'甲',now-40*60000,'掉线前最后一条')]); B.load()
live.ST.update(conn='连着'); live.NEED.clear(); live.EV.clear()
hb=lambda on: live.got({'post_type':'meta_event','meta_event_type':'heartbeat','status':{'online':on,'good':True}})
hb(False); print('掉线：顶上标红 =',bool(live.warn())); hb(True); print('又上线：标红 =',bool(live.warn()),'｜要不要补拉 NEED =',live.NEED,'｜叫醒补拉 EV =',live.EV.is_set())
