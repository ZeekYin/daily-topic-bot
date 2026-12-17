"""凌晨 3 点出日报时接口断了 8 分钟（连不上），后来网好了。看当天还会不会再出、网页上有没有话"""
from 公用 import *; import time as _t, traceback; traceback.print_exc=lambda *a,**k: None
from 假模型 import *; import app
换时钟(live,llm,B); U=dict(prompt_tokens=1000,completion_tokens=50)
S=假接口(lambda b:(200,'[]' if 'JSON 数组' in 文(b) else '主线 | 假的',U)); llm.SET.update({'识图':False,'每天几点出':0}); B.peak=lambda ts=None: False
for g in (1001,1002): 存(g,[(g*1000+k,'甲乙丙'[k%3],几点(昨天,12)+k*20000,'第%d句普通的话'%k) for k in range(60)])
for g in 'AB': store.set_group(g,about='假说明')
B.load(); live.ST['conn']='连着'; app.JOB.clear(); app.JOB.update(state='idle')
print('到点，该出哪天：',live.due()==昨天 and '昨天的')
llm.SET['接口']='http://127.0.0.1:9/v1/chat/completions'           # 断网：连不上
app.JOB.update(state='run',total=1,done=0); app.work([[昨天]],auto=True); print('自动出的结果：',app.JOB['state'],'｜',app.JOB.get('msg','')[:60])
llm.SET['接口']=S.url; print('网好了，再问该不该出：',live.due(),'（None = 不出，今天不会再试）')
h=app.home(); st=live.status(); print('顶上标红 warn = %r；stop = %r；cap = %r'%(st['warn'],st['stop'],st['cap']),'｜日历里昨天有日报：',[k['brief'] for k in h['keys'] if k['key']==昨天],'｜home 里 job.state =',h['job']['state'])
src=open(os.path.join(ROOT,'mvp','page.html'),encoding='utf-8').read(); i=src.index("if(H.job.state==='run')poll()"); print('page.html 里一打开只在 run 时才去看进度：第',src[:i].count('\n')+1,'行')
t=_t.time(); app.JOB.update(state='run',total=1,done=0); B.run([昨天]); print('手动再出一遍：成了，发了',len(S.log),'次请求')
