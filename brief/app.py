"""群聊简报，在浏览器里看。双击 群简报.command 就行，或者：
  python3 app.py               开网页；开着的时候边聊边看（live.py）：新消息自己收进来，读、挑「今天」，夜里出日报
  python3 app.py 收 路径        收一份 QQ 导出（zip 或文件夹）
  python3 app.py 出 日期 [日期]  出简报；给两个日期就是这几天合成一份
网页只有这台电脑能打开，聊天记录不出这个文件夹；出简报、追问、边聊边看时，文字会发给模型。"""
import os, sys, re, json, time, uuid, threading, traceback, webbrowser, urllib.parse, datetime as dt
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import store, llm, live, napcat, pic, brief as B
from store import gof, ids_in, rj, path

PORT = llm.SET['端口']
JOB = dict(state='idle'); ASKS = {}; LOCK = threading.Lock()


# ---------- 出简报、从 QQ 拉：一次跑一件，排队 ----------
def work(todo, auto=False):
    t0 = time.time(); m = None
    if auto: B.load()                                                          # 自动出日报：先换一份新的内存，顺便扔掉 30 天以前的
    for days in todo:
        cap = llm.SET.get('一天最多几美元')
        m = llm.meter(min(llm.SET['一次最多几美元'], max(0.001, cap - llm.spent())) if auto and cap else None)
        JOB.update(state='run', key=days[0] if len(days) == 1 else days[0] + '_' + days[-1], stage='准备', i=0, n=1, usd=0)
        def say(s, i, n):
            if JOB.get('cancel'): raise llm.Stop('已停止。读过的都已保存，下次继续，不会重复花费')
            JOB.update(stage=s, i=i, n=n, usd=round(m['usd'], 3))
        try: B.run(days, say, m); JOB['done'] = JOB.get('done', 0) + 1
        except llm.Stop as e: JOB.update(state='fail', msg=str(e)); break
        except Exception as e: traceback.print_exc(); JOB.update(state='fail', msg='程序出错了：%s %s' % (type(e).__name__, e)); break
    else: JOB.update(state='done')
    if auto:                                                                   # 自动生成的记一行，只记数字；没成的隔 1 小时再试，最多 3 回（live.tried）
        y = todo[0][0]; ok, stop = JOB['state'] == 'done', bool(JOB.get('cancel'))
        with open(path('auto.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(day=y, start=time.strftime('%H:%M', time.localtime(t0)), reads=((m or {}).get('by') or {}).get('通读', {}).get('calls', 0),
                                    usd=round((m or {}).get('usd', 0), 3), minutes=round((time.time() - t0) / 60, 1), ok=ok, stop=stop, at=int(time.time())), ensure_ascii=False) + '\n')
        live.ST.update(nday=y, night='' if ok or stop else '夜里自动生成 %s 的日报没成：%s。%s' % (
            label(y), re.sub(r'\d{6,}', '#', JOB.get('msg', ''))[:80], '一小时后再试。' if len(live.nights(y)) < 3 else '不再自动试了，可以到那天的页面手动生成。'))


def start(todo, auto=False):
    with LOCK:
        if JOB['state'] == 'run': raise ValueError('上一份日报还在生成')
        JOB.clear(); JOB.update(state='run', kind='brief', auto=auto, key='', stage='准备', i=0, n=1, usd=0, total=len(todo), done=0, t0=time.time())
    threading.Thread(target=work, args=(todo, auto), daemon=True).start()


def start_pull(a, b):
    """「收记录」：从 QQ 拉 a 到 b 这几天"""
    if not re.fullmatch(r'\d{4}-\d\d-\d\d', a) or not re.fullmatch(r'\d{4}-\d\d-\d\d', b): raise ValueError('请先选好日期')
    t = dt.datetime.now(store.TZ).date(); A, Z = dt.date.fromisoformat(a), dt.date.fromisoformat(b)
    if A > Z: A, Z = Z, A
    if Z > t: raise ValueError('还没到那天')
    if (t - A).days > 14: raise ValueError('最多拉取 14 天以内的。要找更早的事，可在「提问」里让它拉取更早记录')
    if store.get('补拉', {}) and not live.HALT[0]: raise ValueError('正在补齐断线期间的消息，完成后再拉取')
    ds = [(A + dt.timedelta(days=i)).isoformat() for i in range((Z - A).days + 1)]
    with LOCK:
        if JOB['state'] == 'run': raise ValueError('有任务正在运行')
        JOB.clear(); JOB.update(state='run', kind='pull', key='', stage='拉消息', i=0, n=1, usd=0, total=1, done=0, t0=time.time())
    def tick(i, n):
        if JOB.get('cancel'): raise llm.Stop('已停止。拉过的都已保存，再拉不会重复')
        JOB.update(i=i, n=n)
    def go():
        try:
            r = napcat.pull(ds, lambda s: None, tick=tick)
            if ds[0] < store.get('起点', ''): store.put('起点', ds[0])          # 这几天现在每个群都有了
            B.load()
            JOB.update(state='done', res=dict(groups=r['groups'], new=r['new'], failed=len(r['failed']), todo=[d for d in ds if d in B.S.days and d not in B.brief_keys()]))
        except llm.Stop as e: B.load(); JOB.update(state='fail', msg=str(e))
        except Exception as e: traceback.print_exc(); JOB.update(state='fail', msg='没拉成：%s' % live.short(e))
    threading.Thread(target=go, daemon=True).start()


def span(a, b):
    ds = [d for d in B.S.days if a <= d <= b]
    if not ds: raise ValueError('这几天没有记录')
    return ds


# ---------- 追问 ----------
def ask(q, key, k, history, older=None):
    """older：上回没找到，你点了「往前拉」（见 offer）"""
    x = None
    if key == 'today' and k: x = next((y for y in today_items() if y['k'] == k), None)
    elif key and k:
        b = rj('briefs/%s.json' % key, {}); x = next((y for sec in ('big', 'friends', 'rest') for y in b.get(sec, []) if y['k'] == k), None)
    if x: had(x['ids']); seen(dict(key=key, k=k, how='追问', title=x['title']))      # 追问过的，算你想看这类
    i = uuid.uuid4().hex[:8]; A = ASKS[i] = dict(id=i, state='run', q=q, steps=[], text='', t=time.strftime('%Y-%m-%d %H:%M'), about=x['title'] if x else '')
    def go():
        m = llm.meter(2); saw = set(); q1 = q; gs = []
        try:
            if older:
                A['pull'] = 1
                try: n = farther(older, A)
                except Exception as e: raise llm.Stop('没拉成：' + live.short(e))
                finally: A['pull'] = 0
                if not n: A.update(state='done', text='已停止，没有拉到更早的记录。' if A.get('enough') else 'QQ 里也没有更早的了：%s。' % '，'.join('「%s」最早就到 %s' % (B.S.name(g), label(B.S.by[g][0]['day'])) for g in older['gs'])); return
                q1 += '（刚又从 QQ 里往前拉了一段，先翻那一段）'
            llm.HURRY.append(i)
            for _ in range(2):
                t, gs, frm = B.answer(q1, x, history, A['steps'].append, m, saw)
                if not sum([B.S.more(g) for g in gs]): break                   # 更早的库里就有（以前拉过，或者过了 30 天没放进内存的）：不用问你，拿出来再找一遍
            if gs: A['older'] = offer(gs, frm)
            A['text'] = bare(names(B.ta(t)), saw); A['usd'] = round(m['usd'], 5); A['state'] = 'done'
            with open(path('asks.jsonl'), 'a', encoding='utf-8') as f: f.write(json.dumps(dict(A, key=key, k=k, usd=round(m['usd'], 5)), ensure_ascii=False) + '\n')
        except llm.Stop as e: A.update(state='fail', text=str(e))
        except Exception as e: traceback.print_exc(); A.update(state='fail', text='程序出错了：%s' % e)
        finally:
            if i in llm.HURRY: llm.HURRY.remove(i)
    threading.Thread(target=go, daemon=True).start(); return i


def back_to(g, frm):
    """这个群往前拉到哪天：至少往前两周，说了更早的就按说的"""
    d = (dt.date.fromisoformat(B.S.by[g][0]['day']) - dt.timedelta(days=14)).isoformat(); return min(frm or d, d)


def offer(gs, frm):
    """手上的没找到，问你要不要去 QQ 里把这几个群更早的拉下来 → 哪些群（快的在前）、各要几分钟、拉到哪天。
    最新的往回翻到手上最早那条，1000 条大约 2.5 秒；再往前 QQ 要去服务器取，一次四百多条、大约 9 秒（12-17 量的，歇的时间也算在里面）"""
    frm = min(back_to(g, frm) for g in gs)
    def mins(g):
        rs = B.S.by[g]; n = (rs[-1]['ts'] - rs[0]['ts']) / 86400000 + 1; days = (dt.date.fromisoformat(rs[0]['day']) - dt.date.fromisoformat(frm)).days
        return max(1, round((len(rs) / 1000 * 2.5 + 9 + len(rs) / n * days / 430 * 9) / 60))
    gs = sorted(gs, key=mins); return dict(gs=gs, mins=[mins(g) for g in gs], frm=frm)


def farther(o, A):
    """去 QQ 里往前拉这几个群，存进库、放进内存 → 多了几条。不花钱。你点「够了，先找」（A['enough']）就停在那儿，拉到的照存"""
    S = B.S; W = live.who(); qq = dict(W['groups']); n = 0; steps = A['steps']
    if not store.get('起点'): store.put('起点', min(store.per_day()))         # 从这天起每个群都是收全了的；再早的只有一两个群，别当成那天的全部
    for g in o['gs']:
        if A.get('enough'): break
        k = S.more(g)
        if k: n += k; continue                                               # 库里已经有更早的了
        num = S.groups[g]['num']; out = []; steps.append('')
        def tick(ts): steps[-1] = '正在拉取「%s」的更早记录，已到 %s' % (S.name(g), label(store.day_of(ts))); return A.get('enough')
        tick(S.by[g][-1]['ts']); napcat.one(num, qq.get(num, ''), napcat._ms(back_to(g, o['frm'])), S.by[g][0]['ts'], W, out, page=1000, tick=tick)
        with B.LOCK: B.S.add(out, store.groups(), store.people(), old=True)
        steps[-1] = '已拉取「%s」%s' % (S.name(g), '%d 条，最早到 %s' % (len(out), label(out[0]['day'])) if out else '，没有更早的了'); n += len(out)
    return n


def bare(t, saw):
    """正文里漏出来的消息编号（不在括号里的）：是模型查到过的，就套上括号，网页上变成「原文」；别的（像编号的型号、车次）不动"""
    return ''.join(p if p[:1] in '（(' else store.ID.sub(lambda m: '（%s）' % m.group(0) if m.group(0) in saw and m.group(0) in B.S.I else m.group(0), p)
                   for p in re.split(r'([（(][^（）()]*[）)])', t))


def names(t):
    """“A 群”换成群名，消息编号留着给网页做链接"""
    return re.sub(r'\s*(?<![A-Za-z0-9])((?:%s[/、和])*%s)\s?群\s*' % (store.GC, store.GC), lambda x: '、'.join(B.S.name(g) if g in B.S.groups else g + '群' for g in re.findall(store.GC, x.group(1))), t.replace('★', ''))


def older(o):
    """网页传回来的 offer，只认得里面的群和日子"""
    gs = [g for g in (o or {}).get('gs') or [] if B.S.by.get(g)][:3]
    return dict(gs=gs, frm=B.ymd(o.get('frm'))) if gs else None


# ---------- 给网页的数据 ----------
WD = '一二三四五六日'


def label(d): D = dt.date.fromisoformat(d); return '%d月%d日' % (D.month, D.day)
def wd(d): return '周' + WD[dt.date.fromisoformat(d).weekday()]


def home():
    S = B.S; have = B.brief_keys(); ks = []; n = {}; gn = {}
    for r in S.I.values(): n[r['day']] = n.get(r['day'], 0) + 1; gn[r['g']] = gn.get(r['g'], 0) + 1
    for d in S.days: ks.append(dict(key=d, label=label(d), wd=wd(d), msgs=n.get(d, 0), brief=d in have))
    for k in have:
        a, b = k[:10], k[-10:]
        if a != b or a not in S.days: ks.append(dict(key=k, label=label(a) + ('到' + label(b) if a != b else ''), wd=wd(a) if a == b else '', msgs=0, brief=True))      # 几天合成一份的；30 天以前的
    ms = {}
    for (key, k), m in B.marks().items(): ms.setdefault(key, {})[k] = dict(mark=m['mark'], note=m.get('note', ''))
    asks = []
    if os.path.exists(path('asks.jsonl')):
        with open(path('asks.jsonl'), encoding='utf-8') as f: asks = [json.loads(l) for l in f][-30:]
    return dict(keys=sorted(ks, key=lambda x: (x['key'][-10:], len(x['key'])), reverse=True), groups=[dict(g=g, name=S.name(g), num=v['num'], about=v.get('about', ''), look=v.get('look', 1), n=gn.get(g, 0)) for g, v in sorted(S.groups.items(), key=lambda x: -gn.get(x[0], 0))],
                marks=ms, asks=asks, job=JOB, live=live.status(), pull=pull_hint())


def pull_hint():
    """「收记录」默认拉哪几天：最近 13 天里，离今天最近的、连着一条都没有的那几天；都有就拉昨天"""
    t = dt.datetime.now(store.TZ).date(); span = [(t - dt.timedelta(days=i)).isoformat() for i in range(13, 0, -1)]; have = store.per_day()
    gap = [d for d in span if not have.get(d)]; a = b = gap[-1] if gap else span[-1]
    while gap and a != span[0] and not have.get(span[span.index(a) - 1]): a = span[span.index(a) - 1]
    return dict(a=a, b=b, min=span[0], max=t.isoformat())


def today_items(d=None):
    """「今天」挑出来的，新的在前。跟简报里的一条长得一样，原文、追问、去群里都能接着用"""
    S = B.S; out = []
    for p in store.picks(d or live.day()):
        ids = [x for x in p['ids'] if x in S.I]
        if not ids: continue
        r = S.I[max(ids, key=lambda x: S.I[x]['ts'])]
        out.append(dict(k=p['k'], sec='今天', title=p['title'], body=p['quote'], quote=p['quote'], ids=ids, groups=list(dict.fromkeys(gof(x) for x in ids)), t=r['hm'], ts=r['ts'], at=p['at'],
                        log=[dict(t=live.hm(e['at']), title=e['title']) for e in p.get('log', [])[:-1]], raw=dict(title=p['title'], head=p['title'], body=p['quote'], comb='')))
    return out


def view(key):
    """一份简报，加上今天有更新的主线（带完整时间线）、按人聚好的好友近况"""
    b = rj('briefs/%s.json' % key, None); one = len(key) == 10; live = B.stories()['主线'] if one else {}; ss = []
    week = [k for k in B.brief_keys() if len(k) == 10 and k <= key][-8:]
    for i, s in live.items():
        es = sorted((e for e in s['log'] if e[0] <= key), key=lambda e: e[0])
        log = [x for x in (B.thing(e[0], e[1]) for e in es) if x]
        if any(x['key'] == key for x in log): ss.append(dict(id=i, title=s['title'], log=log))
    inside = {x['k'] for s in ss for x in s['log'] if x['key'] == key}; rank = {x['k']: n for n, x in enumerate(b['big'] + b['friends'])}
    ss.sort(key=lambda s: min(rank.get(x['k'], 99) for x in s['log'] if x['key'] == key))
    old = [(k, x) for k in week if k < key for x in rj('briefs/%s.json' % k, {}).get('friends', [])] if one else []; people = []
    for x in b['friends']:
        if x['k'] in inside: continue
        w = B.canon(x['who']) or x['k']; people.append(dict(who=x['who'], log=[dict(y, key=k) for k, y in old if B.canon(y['who']) == w] + [dict(x, key=key)]))
    return dict(b, big=[x for x in b['big'] if x['k'] not in inside], friends=[], stories=ss, people=people,
                open=[dict(id=i, title=s['title']) for i, s in live.items() if any(e[0] in week for e in s['log'])])



def seen(j):
    """你点开原文、追问的，悄悄记一笔，下次挑的时候当口味"""
    with open(path('likes.jsonl'), 'a', encoding='utf-8') as f: f.write(json.dumps(dict(t=time.strftime('%Y-%m-%d %H:%M'), key=str(j['key'])[:21], k=str(j['k'])[:12], how=str(j.get('how') or '')[:4], title=str(j.get('title') or '')[:80]), ensure_ascii=False) + '\n')
    return {}


def msg(r, i, hit=False):
    S = B.S; q = ''
    if r['re']: q = S.I[r['re']]['who'].lstrip('★') + '：' + S.I[r['re']]['text'][:60]
    elif r['rq']: q = r['rq']
    return dict(i=i, id=r['id'], d=r['day'], t=r['hm'], w=r['who'].lstrip('★'), f=r['who'].startswith('★'), x=r['text'], h=hit, q=q)


def part(g, lo, hi, hits=()):
    rs = B.S.by[g]; lo, hi = max(0, lo), min(len(rs) - 1, hi)
    ms = [msg(rs[i], i, i in hits) for i in range(lo, hi + 1) if i in hits or rs[i]['text'] != '[表情]']; ps = store.pics(x['id'] for x in ms if '[图' in x['x'])
    for x in ms:
        if x['id'] in ps: x['p'] = [(f, v or '') for f, k, v in ps[x['id']]]    # 照片：文件名、看图写的一句话
    return dict(g=g, name=B.S.name(g), lo=lo, hi=hi, last=len(rs) - 1, msgs=ms)


def had(ids):
    """手上有的那几条。太早、没放进内存的，先从库里拿出来"""
    S = B.S
    for g in {gof(x) for x in ids if x not in S.pos} & set(S.groups): S.more(g)
    return [x for x in ids if x in S.pos]


def source(ids, pad=6):
    S = B.S; out = []; ids = had(ids)
    for g in dict.fromkeys(map(gof, ids)):
        cl = []
        for p in sorted(S.pos[x] for x in ids if gof(x) == g):
            if cl and p - cl[-1][-1] <= 16: cl[-1].append(p)
            else: cl.append([p])
        out += [part(g, c[0] - pad, c[-1] + pad, set(c)) for c in cl]
    return out


def jump(ids, g=''):
    """「去群里」用：哪个群（群号）、跳到哪条（QQ 的消息号）。几条里挑这个群最早的一条"""
    S = B.S; ids = had(ids)
    if not g:
        if not ids: raise ValueError('这几条不在最近的记录里了')
        g = gof(ids[0])
    if g not in S.groups: raise ValueError('没有这个群')
    mine = [x for x in ids if gof(x) == g]; x = min(mine, key=S.pos.get) if mine else None
    m = store.qq_of(x) if x else ''                                          # 内存里没留 QQ 的消息号，回库里查
    return dict(num=str(S.groups[g]['num']), m=m, name=S.name(g), t=S.I[x]['ts'] // 1000 if x else 0)     # t：几点发的，聊天网页往上翻时知道翻过头没有


# ---------- 设置：网页上能改的几项，改了写回 设置.json，一分钟内生效 ----------
KNOBS = ('边聊边看', '识图', '每天几点出', '高峰也读', '一天最多几美元', '一次最多几美元', '每日推送上限', '推送好友近况', '参考浏览记录')      # 网页上叫：实时分析、识图、生成时间、高峰时段运行、每日预算、每份预算…


def knobs():
    bs = store.backups(); at = lambda ms: dt.datetime.fromtimestamp(ms / 1000, store.TZ).strftime('%m-%d %H:%M')
    try: key = llm._key()
    except llm.Stop: key = ''
    return dict(api=dict(url=llm.SET['接口'], model=llm.SET['模型'], key=bool(key), tail=key[-4:] if len(key) > 12 else ''), set={k: llm.SET.get(k) for k in KNOBS}, usd=round(llm.spent(), 4), by={k: round(v, 4) for k, v in llm.spent_by().items()},
                bak=dict(n=len(bs), last=at(bs[0][1]) if bs else '', err=live.ST['bak'], where=os.path.relpath(store.BAK, os.path.dirname(os.path.dirname(HERE)))))


def put_knobs(j):
    s = {}
    for k, v in j.items():
        if k not in KNOBS: raise ValueError('这一项不能在网页上改：%s' % str(k)[:20])
        if k in ('边聊边看', '识图', '高峰也读', '推送好友近况', '参考浏览记录'):
            if not isinstance(v, bool): raise ValueError('只能开或关')
        elif k == '每天几点出':
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 23): raise ValueError('生成时间：0 到 23 点，或不自动生成')
        elif k == '每日推送上限':
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 50: raise ValueError('每日推送上限：请填 1 到 50 之间的整数')
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.05 <= v <= 20: raise ValueError('请填 0.05 到 20 之间的数')
        else: v = round(float(v), 2)
        s[k] = v
    write_set(s); return knobs()


def write_set(s):
    f = llm._f; now = rj(f, {}) if os.path.exists(f) else {}
    with open(f + '.tmp', 'w', encoding='utf-8') as h: h.write(json.dumps(dict(now, **s), ensure_ascii=False, indent=1) + '\n')
    os.replace(f + '.tmp', f); llm.reload()                                  # 先写到旁边再换上，写一半断了也不会把设置弄坏


def put_api(j):
    """换接口、模型、密钥：先拿新的问一句，通了才换上。密钥不发给网页，只说尾号"""
    url, name, key = (str(j.get(k) or '').strip() for k in ('url', 'model', 'key')); url = url.rstrip('/')
    if not url.endswith('/chat/completions'): url += '/chat/completions'     # 多数人手上的是前半截
    at = urllib.parse.urlsplit(url)
    if not at.hostname or at.scheme != 'https' and at.hostname not in ('127.0.0.1', 'localhost'): raise ValueError('地址要填 https:// 开头的。')
    if not name: raise ValueError('模型名还没填。')
    if not re.fullmatch('[!-~]*', key): raise ValueError('密钥里有空格或者中文，是不是多复制了什么？')
    if not key and at.hostname != urllib.parse.urlsplit(llm.SET['接口']).hostname: raise ValueError('换了一家，密钥也要填那家的。')
    bad = llm.trial(url, name, key)
    if bad: raise ValueError('没通：%s。没有换，还是原来的。' % bad)
    write_set({'接口': url, '模型': name, **({'密钥文件': llm.keep(key)} if key else {})}); live.go(); return knobs()      # 因为密钥不对停下来的，接着读


def mark(j):
    if j['mark'] not in ('', 'down', 'err'): raise ValueError('不认识')
    with open(path('marks.jsonl'), 'a', encoding='utf-8') as f: f.write(json.dumps(dict(t=time.strftime('%Y-%m-%d %H:%M'), key=j['key'], k=j['k'], mark=j['mark'], note=str(j.get('note') or '')[:300], title=str(j.get('title') or '')[:80]), ensure_ascii=False) + '\n')
    return {}


def group(j):
    g = j['g']; ch = {}
    if 'name' in j: ch['name'] = str(j['name']).strip()[:16]
    if 'look' in j: ch['look'] = int(bool(j['look']))
    if ch: B.S.groups[g] = store.set_group(g, **ch)                         # 只改这个群的这几项，内存里那份跟着库走
    return {}


class Web(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass

    def out(self, body, kind='application/json; charset=utf-8', code=200, cache='no-store'):
        if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (('Content-Type', kind), ('Content-Length', str(len(body))), ('Cache-Control', cache), ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'no-referrer'),
                     ('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; img-src data: 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self' http://127.0.0.1:8081 http://localhost:8081")): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def ok(self): return self.headers.get('Host', '') in ('127.0.0.1:%d' % PORT, 'localhost:%d' % PORT)      # 别的网页碰不到

    def do_GET(self):
        if not self.ok(): return self.out({'error': '只能在本机打开'}, code=403)
        u = urllib.parse.urlparse(self.path); q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == '/':
                with open(os.path.join(HERE, 'page.html'), 'rb') as f: return self.out(f.read(), 'text/html; charset=utf-8')
            if u.path == '/api/home': return self.out(home())
            if u.path == '/api/brief':
                if q['key'] not in B.brief_keys(): raise ValueError('还没有这份日报')
                return self.out(view(q['key']))
            if u.path == '/api/source': return self.out(source(q['ids'].split(',')))
            if u.path == '/api/jump': return self.out(jump(q['ids'].split(',') if q.get('ids') else [], q.get('g', '')))
            if u.path == '/api/part': return self.out(part(q['g'], int(q['lo']), int(q['hi'])))
            if u.path == '/api/quote': return self.out(B.quote(span(q['a'], q['b'])))
            if u.path == '/api/job': return self.out(JOB)
            if u.path == '/api/ask': return self.out(ASKS[q['id']])
            if u.path == '/api/today': return self.out(dict(items=today_items(), live=live.status()))
            if u.path == '/api/live': return self.out(live.status())
            if u.path == '/api/set': return self.out(knobs())
            if u.path == '/api/img':                                           # 原文里的图。文件名是内容的 md5，同一个名字永远是同一张图
                p = pic.keep(q['f']) if napcat.PIC.match(q.get('f') or '') else None
                if not p: return self.out(b'', 'text/plain', 404)
                with open(p, 'rb') as f: b = f.read()
                return self.out(b, pic.kind(b) or 'application/octet-stream', cache='private, max-age=31536000, immutable')
            self.out({'error': '没有这一页'}, code=404)
        except (ValueError, KeyError) as e: self.out({'error': str(e)}, code=400)
        except BrokenPipeError: pass
        except Exception as e: traceback.print_exc(); self.out({'error': '程序出错了：%s' % e}, code=500)

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0); raw = self.rfile.read(min(n, 1 << 20))
        if not self.ok() or not self.headers.get('X-Qun'): return self.out({'error': '只能在本机打开'}, code=403)
        try:
            j = json.loads(raw or b'{}'); u = self.path
            if u == '/api/mark': r = mark(j)
            elif u == '/api/seen': r = seen(j)
            elif u == '/api/story': B.regroup(str(j['key']), str(j['k']), str(j.get('to') or ''), str(j.get('title') or '')); r = {}
            elif u == '/api/group': r = group(j)
            elif u == '/api/ask':
                if not str(j.get('q') or '').strip(): raise ValueError('还没写问题')
                r = dict(id=ask(str(j['q']).strip()[:500], j.get('key'), j.get('k'), [(str(a)[:500], str(b)[:800]) for a, b in j.get('history') or []], older(j.get('older'))))
            elif u == '/api/enough': ASKS[j['id']]['enough'] = 1; r = {}       # 「够了，先找」
            elif u == '/api/run':
                todo = [span(a, b) for a, b in j['todo']]
                if any(live.day() in ds for ds in todo): raise ValueError('今天还没过完，现在生成只包含到目前为止的消息，夜里也不会再自动生成。白天的推送在「今天」里。')
                start(todo); r = {}
            elif u == '/api/set': r = put_knobs(j)
            elif u == '/api/model': r = put_api(j)
            elif u == '/api/stop': JOB['cancel'] = 1; r = {}
            elif u == '/api/pull': start_pull(str(j['a']), str(j['b'])); r = {}
            elif u == '/api/live': live.go(); r = {}
            elif u == '/api/looked': live.looked(); r = {}
            else: return self.out({'error': '没有这一页'}, code=404)
            self.out(r)
        except (ValueError, KeyError) as e: self.out({'error': str(e)}, code=400)
        except BrokenPipeError: pass
        except Exception as e: traceback.print_exc(); self.out({'error': '程序出错了：%s' % e}, code=500)


def main(a):
    if a[:1] == ['收']: return print(store.take(os.path.expanduser(a[1]), print))
    B.load()
    if a[:1] == ['出']:
        days = span(a[1], a[-1]); m = llm.meter(); t0 = time.time(); q = B.quote(days); print('预计 %s 美元，%s 分钟%s' % (q['usd'], q['minutes'], '（现在是高峰价，贵一倍）' if q['peak'] else ''))
        try: B.run(days, lambda s, i, n: print('%4d 秒  %s %d/%d  %.3f 美元' % (time.time() - t0, s, i, n, m['usd']), flush=True), m)
        except llm.Stop as e: print(e)
        return
    url = 'http://127.0.0.1:%d' % PORT
    try: s = ThreadingHTTPServer(('127.0.0.1', PORT), Web)
    except OSError:
        print('已经开着了：' + url)
        return None if '--不开浏览器' in a else webbrowser.open(url)
    print('打开 %s ，关掉这个窗口就停' % url, flush=True)
    live.start(lambda: JOB['state'] == 'run', lambda day: start([[day]], auto=True))
    threading.Thread(target=pic.prune, daemon=True).start()
    if '--不开浏览器' not in a: threading.Timer(0.5, webbrowser.open, [url]).start()
    try: s.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == '__main__': main(sys.argv[1:])
