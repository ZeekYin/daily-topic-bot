"""测试用：全是假数据。brief/ 的代码每次拷一份到临时文件夹（ROOT/mvp）跑，假密钥在 ROOT/secrets，库在 ROOT/数据/<名字>/。
碰不到你真的聊天记录、设置和密钥"""
import os, sys, time as _t, json, shutil, threading, random, tempfile, datetime as dt
CODE=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT=os.path.join(tempfile.gettempdir(),'daily-topic-bot-测试')
NAME=os.path.splitext(os.path.basename(sys.argv[0]))[0]
_M=os.path.join(ROOT,'mvp'); _K=os.path.join(ROOT,'secrets'); os.makedirs(_M,exist_ok=True); os.makedirs(_K,exist_ok=True)
for _f in os.listdir(CODE):
    if _f.endswith('.py') or _f=='page.html': shutil.copy2(os.path.join(CODE,_f),_M)
for _f,_t0 in (('mvp/设置.json','{}\n'),('secrets/model.env','MODEL_API_KEY=fake-test-key\n'),
               ('secrets/napcat.env','NAPCAT_URL=http://127.0.0.1:9\nNAPCAT_TOKEN=fake\nNAPCAT_WS=ws://127.0.0.1:9\nNAPCAT_WS_TOKEN=fake\n')):
    if not os.path.exists(os.path.join(ROOT,_f)): open(os.path.join(ROOT,_f),'w',encoding='utf-8').write(_t0)
DATA=os.path.join(ROOT,'数据',NAME,'data'); BAK=os.path.join(ROOT,'数据',NAME,'备份')
if not os.environ.get('接着用'): shutil.rmtree(os.path.dirname(DATA),ignore_errors=True)
os.makedirs(DATA,exist_ok=True); os.environ['QUN_DATA']=DATA; os.environ['QUN_BAK']=BAK
sys.path.insert(0,os.path.join(ROOT,'mvp'))
assert os.path.realpath(ROOT).startswith(os.path.realpath(tempfile.gettempdir()))
TZ=dt.datetime.now().astimezone().tzinfo

class 快表:
    """假的 time 模块：sleep 很快就回来，别的照旧"""
    def __init__(s,k=0.002): s.k=k; s.slept=[]
    def sleep(s,x): s.slept.append(x); _t.sleep(min(x,s.k) if x>0 else 0)
    def __getattr__(s,n): return getattr(_t,n)

import store, llm, napcat, live, pic, brief as B
llm.SET['歇几秒']=[0,0]
def 换时钟(*ms,k=0.002):
    c=快表(k)
    for m in ms: m.time=c
    return c
def 存(gid,msgs,name=None,out=None):
    """msgs: [(消息号, 人, ts毫秒, 字)]"""
    rs=[dict(m=str(m),u=u,ts=ts,t=t,s=1) for m,u,ts,t in msgs]; nick={u:__import__('collections').Counter({u:1}) for _,u,_,_ in msgs}
    import collections as C
    nk=C.defaultdict(C.Counter,nick); cnt=C.Counter(u for _,u,_,_ in msgs)
    return store.keep([(str(gid),rs)],nk,C.defaultdict(C.Counter),{},cnt,{'我的uid'},{str(gid):name or '假群%s'%gid},out=out)
def 几点(day,h,m=0,s=0): return int(dt.datetime.fromisoformat(day).replace(tzinfo=TZ,hour=h,minute=m,second=s).timestamp()*1000)
今天=dt.datetime.now(TZ).strftime('%Y-%m-%d'); 昨天=(dt.datetime.now(TZ)-dt.timedelta(days=1)).strftime('%Y-%m-%d')
