"""几个月以后：库里一个热闹的群有 N 条在内存窗口以外。点一份老日报里的「原文」（app.had，只要 1 条），看要多久、内存涨多少、之后每回存消息慢多少"""
from 公用 import *; import time as _t, resource, json
import app
N=int(sys.argv[1]) if len(sys.argv)>1 else 300000
now=store.now_ms()
with store.writing(new=True) as c:
    c.execute("insert into groups values ('A', ?)",(json.dumps(dict(num='1001',name='',about='假',look=1,next=N+20001)),))
    c.execute("insert into people values ('q5', ?)",(json.dumps(dict(n='丁',f=0)),))
    rows=[('A',store.day_of(ts),'A%d'%(i+1),str(10**6+i),'q5',ts,'很早以前的第%d条'%i,1) for i in range(N) for ts in [now-200*86400000+i*int(150*86400000/N)]]
    rows+=[('A',store.day_of(ts),'A%d'%(N+i+1),str(10**7+i),'q5',ts,'最近的第%d条'%i,1) for i in range(20000) for ts in [now-20*86400000+i*86400]]
    c.executemany('insert into msgs (g, day, id, m, u, ts, t, s) values (?,?,?,?,?,?,?,?)',rows)
rss=lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/2**20
t=_t.time(); B.load(); print('开网页：内存里 %d 条，%.1f 秒，内存峰值 %.0f MB'%(len(B.S.I),_t.time()-t,rss()))
k=[0]
def add_ms():
    o=[]; k[0]+=1; 存(1001,[(10**8+k[0]*10+j,'丁',store.now_ms()+j,'新来的') for j in range(5)],out=o)
    t=_t.time(); B.S.add(o,store.groups(),store.people()); return (_t.time()-t)*1000
print('每存一批（实时收，每 5 秒一次）加进内存：%.0f 毫秒'%add_ms())
t=_t.time(); app.had(['A123']); print('点老日报「原文」（只要 1 条）：%.1f 秒，内存里变成 %d 条，内存峰值 %.0f MB'%(_t.time()-t,len(B.S.I),rss()))
print('之后每存一批加进内存：%.0f 毫秒（一直到第二天重新载入）'%add_ms())
