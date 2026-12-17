"""出简报。
  1 通读   每个群切成小块，有点意思的都记成一行便签，带消息编号
  2 粗筛   群多、便签多的日子，先分堆筛一遍；不多就跳过
  3 挑     大事、好友分开挑，各挑五遍，至少两遍挑中才要；口味从你的记录和点击里自己算
  4 查     每件事回原文看前后文、去别的群搜，再写成一条；代码核对原话和人名
  5 收尾   去重、删废话；几天都在发酵的事串成主线，前几天报过、没新东西的拿走
通读的便签存在库里：白天边聊边看读过的（live.py），夜里出日报就不再读。
读之前先看图（see）：照片让模型看一眼写一句话，读的时候 [图] 就换成 [图：那句话]。设置里“识图”关着就不看。
也管追问（answer）和「今天」挑哪几件（now_pick）。联网只走 llm.py。"""
import os, re, json, time, base64, threading, collections, concurrent.futures as cf
import store, llm, pic
from store import ID, GC, gof, ids_in, mask, rj, wj, path

HERE = os.path.dirname(os.path.abspath(__file__))
S = None
LOCK = threading.RLock()                                                  # 换一份新的内存（load）和往里加实时收的消息，不能同时


def load():
    global S
    with LOCK: S = store.Store(llm.SET['记多少天']); return S


# ---------- 小工具 ----------
def many(f, xs, say, stage):
    xs = list(xs); out = [None] * len(xs); say(stage, 0, len(xs)); w = llm.SET['同时几个']
    if w <= 1:
        for i, x in enumerate(xs): out[i] = f(x); say(stage, i + 1, len(xs))
        return out
    with cf.ThreadPoolExecutor(w) as ex:
        fs = {ex.submit(f, x): i for i, x in enumerate(xs)}
        for n, q in enumerate(cf.as_completed(fs)): out[fs[q]] = q.result(); say(stage, n + 1, len(xs))
    return out


def nrm(s): return re.sub(r'[^\w\u4e00-\u9fff]', '', s or '').lower()
def wide(ids, w=1): return {gof(x) + str(int(x[len(gof(x)):]) + d) for x in ids for d in range(-w, w + 1)}
def cites(t): return [x for p in re.findall(r'[（(]([^（）()]*)[）)]', t or '') for x in ids_in(p) if x in S.I] or [x for x in ids_in(t) if x in S.I]      # 只认括号里的编号，正文里像编号的型号、车次不算
def subseq(a, b): it = iter(b); return all(c in it for c in a)
def same(a, b):
    """两件事的编号重得够多才算一件。只重一条的，常是挨着说的另一件事（只重一条就并成一件，小的那件会被旁边那件吞掉）"""
    k = len(set(a) & set(b)); n = min(len(set(a)), len(set(b)))
    return k >= max(1 if n < 3 else 2, n // 3)
def tidy(t): return re.sub(r'[，、；]+([。（(])', r'\1', re.sub(r'\s+', ' ', t)).strip()
def ta(t): return re.sub(r'(?<![其吉])[他她](?!人|乡)(们?)', lambda m: 'TA' + m.group(1), t)      # 不知道性别


def jarr(t):
    m = re.search(r'```(?:json)?\s*(.*?)```', t, re.S); t = m.group(1) if m else t
    return json.loads(t[t.find('['):t.rfind(']') + 1])


def ask_list(stage, text, m, k=0, cap=20000, think='off'):
    """要一个 JSON 数组，读不懂就再要一次"""
    for j in (k, k + 50):
        try: return [x for x in jarr(llm.ask(stage, text, think=think, cap=cap, k=j, m=m)['text']) if isinstance(x, dict)]
        except ValueError: continue
    return []


# ---------- 给模型的话 ----------
FORMAT = '''聊天格式：每行开头是消息编号，字母是群，数字是先后；「甲→乙」是甲回复乙；「／」隔开同一个人连发的几句；「×3人」是几个人复读；★ 是我的好友；「我」是我本人；[图] 是图片，看不到内容。「——14:20」是时间''' + ('。' if store.TZ.utcoffset(None).total_seconds() == 28800 else '，当地时间（UTC%+g，国内是 UTC+8）。' % (store.TZ.utcoffset(None).total_seconds() / 3600))
RULE = '''别写：别人的住址、电话、证件、真名、学校、单位；成人话题和身体接触的细节，真出了事只说“越界”“骚扰”；看起来未成年的人和成人话题沾边的任何事。'''
WHO = '''称呼：写的东西是给我本人看的，说到我就写“我”，不写“你”。只有冲着我来的（回我的、@我的、我也在聊时直接跟我说的）才写“找我”“约我”“问我”“等我回”；群里问大家的、找别人的，写清楚是谁在问谁、找谁，别写成找我。原话里的“你”“我”是说话的人和他在跟谁说，不是我。'''
NOTICE = '''什么算要紧：
1. 要我动手的，或者会影响我的行程、花钱的；
2. 我好友（带★）出的事：受伤生病、搬家换工作、闹翻、被挂、要来要走；
3. 圈子里的瓜和正事：冲突、警察、偷拍、骚扰、翻车、商家跑单、骗子、展会和聚会的变动；
4. 大家都受影响的消息：票、航班、台风、汇率、平台改规则；
5. 有意思的新鲜事。
成人话题本身不算事，真出了事（受伤、偷拍、骚扰、纠纷）才算，一句带过，不写细节。谐音梗、整活、复读、没有下文的闲聊不算。'''


def back(gs=None):
    gs = gs or [g for g in S.groups if S.groups[g].get('look', 1)]
    return '我加了 %d 个 QQ 群，灌水、玩笑、黄段子很多，真正有用的话夹在里面。\n%s\n\n%s' % (len(S.groups), '\n'.join('%s：%s' % (g, S.groups[g].get('about') or S.groups[g].get('name') or '') for g in gs), FORMAT)


def jl(name):
    """data 里一行一条的记录 → (哪份简报, 哪一条) → 最后一次的"""
    out = {}
    if os.path.exists(path(name)):
        with open(path(name), encoding='utf-8') as f:
            for l in f: j = json.loads(l); out[(j['key'], j['k'])] = j
    return out


def marks(): return jl('marks.jsonl')                                     # 你点的“别报这类”“写错了”
def likes(): return jl('likes.jsonl')                                     # 你点开原文、追问过的：不用打分，看你点了什么


WORTH = '''什么值得讲：
1. 圈子里的瓜：冲突、被挂、骗钱跑单、偷图偷拍、骚扰、警察、翻车、封杀、管理吵架。听来的也算，群里真在传就行。
2. 好友（带★）和我常搭话的人出的事：受伤生病、闹翻、恋爱结婚、搬家换工作、要来要走、约见面、买卖大件。
3. 要我动手的，会动到我的钱、票、行程的，有人点名找我的。
4. 我们去的展会、聚会、演出：开报名、开票、加场、改期、换场地、取消，特别是有截止时间的。
5. 有意思、能当谈资的新鲜事，一天最多两件。
不要：跟圈子没关系的新闻、天气、地震、汇率、游戏更新、科普；别人的航班晚点；谁在卖我不会买的东西；谐音梗、复读、整活、喊累喊困。成人话题本身不算事，真出了事（受伤、偷拍、骚扰、纠纷）才算，一句带过，不写细节。
同样一件事，冷清的群里一句话提到的，和热闹的群里刷屏的，一样要紧。'''


def near_me(upto, w=4): return {x['id'] for r in S.I.values() if r['who'] == '我' and r['day'] <= upto for x in S.near(r['id'], w, w)}


def circle(upto):
    """从记录里算我的圈子：常在哪些群说话、常跟谁搭话、前几天在场聊过什么。代码数的，不花钱"""
    ms = [r for r in S.I.values() if r['who'] == '我' and r['day'] <= upto]; gs = collections.Counter(r['g'] for r in ms); ppl = collections.Counter()
    for r in ms:
        if r['re']: ppl[S.I[r['re']]['who']] += 2                            # 我回的
        for x in S.near(r['id'], 2, 2): ppl[x['who']] += 1                    # 我前后说话的
    for x in S.I.values():
        if x['re'] and x['day'] <= upto and S.I[x['re']]['who'] == '我': ppl[x['who']] += 2       # 回我的
    for k in ('我', '系统', '某人'): ppl.pop(k, None)
    here = near_me(upto); seen = [x['title'] for k, x, _ in past(upto, secs=('big', 'friends', 'rest')) if here & set(x['ids'])]
    t = ''
    if gs: t += '\n- 我常说话的群：' + '、'.join('%s（%d 条）' % (S.name(g), n) for g, n in gs.most_common(6))
    if ppl: t += '\n- 我常搭话的人（★是好友）：' + '、'.join(n for n, _ in ppl.most_common(14)) + '。这些人出了事也值得讲'
    if seen: t += '\n- 前几天我自己在场聊过的事：' + '｜'.join(seen[-12:])
    return t


def taste(upto):
    """口味 = 通用的几条 + 从你记录里算的圈子 + 你点开过的、叫别报的 + 口味.txt 里你自己补的"""
    p = os.path.join(HERE, '口味.txt'); mine = ''                            # 没有这个文件就不补（照 口味.example.txt 写一份）
    if os.path.exists(p):
        with open(p, encoding='utf-8') as f: mine = '\n'.join(l for l in f.read().strip().split('\n') if l.strip() and not l.startswith('#'))
    t = WORTH + ('\n' + mine if mine else ''); c = circle(upto); ms = marks()
    if c: t += '\n\n从我自己的聊天记录里算出来的：' + c
    lk = ([j['title'] for key, j in likes().items() if ms.get(key, {}).get('mark') != 'down'] if llm.SET.get('参考浏览记录', True) else [])[-15:]; down = [x['title'] for x in ms.values() if x['mark'] == 'down'][-15:]
    if lk: t += '\n- 我点开原文、追问过的（这类我想看）：' + '｜'.join(lk)
    if down: t += '\n- 我说过别报这类：' + '｜'.join(down)
    return t


# ---------- 认群 ----------
HAND = '''下面是一个 QQ 群最近聊天里的几段。%s

<聊天>
%s
</聊天>

替我认认这个群，只写看得出来的，就写两行：
名字：8 个字以内，一眼认得出是哪个群，像“公司同事群”“周末羽毛球群”
说明：40 字以内，什么圈子、主要在哪个城市、平时聊什么、最近在忙什么。不写人名，不写黄段子。'''


def learn(g, m):
    ls = [l for d in S.days for l in S.read(g, d)]; n = len(ls); k = 260
    part = ls if n <= 2 * k else ls[int(n * .15):int(n * .15) + k] + ['……'] + ls[int(n * .65):int(n * .65) + k]
    t = llm.ask('认群', HAND % (FORMAT, '\n'.join(part)), cap=600, m=m)['text']
    ch = {}
    for k, f in (('name', '名字'), ('about', '说明')):
        x = re.search(f + r'[:：]\s*(.+)', t)
        if x and not S.groups[g].get(k): S.groups[g][k] = ch[k] = x.group(1).strip().strip('“”')[:16 if k == 'name' else 80]
    if ch: store.set_group(g, **ch)                                         # 只改这个群的这几项


# ---------- 1 通读 ----------
READ = '''你替我值班看群。%s

下面是 %s 群 %s 的聊天：
<聊天>
%s
</聊天>

从头到尾读完，圈出可能值得我看一眼的事，宁多勿漏，开头、中间、结尾都要顾到。%s
一件事一行：
编号 | 谁 | 在聊哪件事、说了什么（把“那个”“他”“这家”换成所指，别人话里的“你”“我”也换成是谁，是我本人才写“我”，不写“你”；拿不准就写拿不准；像玩笑、做梦、游戏里的事要写明）| 最关键的一句原话
编号写最能说明这件事的 1 到 4 条消息，用逗号隔开。没有就不写。
最后单独一行：
主线 | 这段时间群里主要在聊什么，30 字以内'''


def chunks(ls, n=900, over=12):
    if len(ls) <= n * 1.2: return [ls] if ls else []
    k = -(-len(ls) // n); step = -(-len(ls) // k)
    return [ls[max(0, i * step - (over if i else 0)):(i + 1) * step] for i in range(k)]


def order(days):
    mine = collections.Counter(r['g'] for r in S.I.values() if r['who'] == '我')
    return sorted(S.looked(days), key=lambda g: (mine[g] >= 5, store.CODES.index(g)))            # 我常说话的群放最后读


def readout(w): g, d, c = w; return READ % (back([g]), g, d[5:], '\n'.join(c), NOTICE)


def piece(g, d, rs):
    """没读过的一段 → (给模型的话, 几行, 聊天有多少字节)。「几点到几点的聊天」，前面带 12 行前文，免得看不懂在回谁"""
    i = S.pos[rs[0]['id']]; ls = S.lines(rs)
    ctx = S.lines([r for r in S.by[g][max(0, i - 40):i] if r['day'] == d])[-12:]; c = '\n'.join(ctx + ls)
    return READ % (back([g]), g, '%s %s 到 %s' % (d[5:], rs[0]['hm'], rs[-1]['hm']), c, NOTICE), len(ctx) + len(ls), len(c.encode())


def pieces(days):
    """出日报前还要读的：白天没读过的（网页没开时补拉进来的、零星几条的）→ [{g, d, rs, t, n, size}]。
    一整天都没读过的，照原来整天切块，跟以前一字不差，重出时用得上以前问过的"""
    out = []
    for g in order(days):
        for d in days:
            rs = S.unread(g, d)
            if not rs: continue
            if len(rs) == sum(r['solid'] for r in S.today(g, (d,))):
                cs = chunks(S.read(g, d))
                out += [dict(g=g, d=d, rs=rs if i == len(cs) - 1 else [], t=readout((g, d, c)), n=len(c), size=len('\n'.join(c).encode())) for i, c in enumerate(cs)]
            else:
                for i in range(0, len(rs), 600): t, n, z = piece(g, d, rs[i:i + 600]); out.append(dict(g=g, d=d, rs=rs[i:i + 600], t=t, n=n, size=z))
    return out


def _notes(t, g, rows):
    """读出来的 → 便签 {编号: 一行}、主线 [一句]"""
    notes = {}; mains = []
    for l in t.split('\n'):
        l = l.strip().lstrip('-*• ').strip(); x = re.match(r'^(%s\d{1,6})' % GC, l)
        if l.startswith('主线') and '|' in l: mains.append(l.split('|', 1)[1].strip()); continue
        if not x or gof(x.group(1)) != g or l.count('|') < 2: continue
        a, b = l.split('|', 1); v = _fix(a.strip(), g + '群 ' + b.strip(), g, rows); first = ids_in(v.split('|')[0])
        if first and first[0] in S.I: notes.setdefault(first[0], v)
    return notes, mains


def _ask_read(stage, t, n, m):
    for k in (0, 1):
        x = llm.ask(stage, t, cap=24000, k=k, m=m)['text']
        if n < 80 or x.count('|') > 3: break                                  # 这么长一段一条没记，多半是偷懒，再读一次
    return x


def _done(g, d, rs, x, how, rows=None):
    """读完的存进库：便签、主线，这段的消息标上读过了"""
    ns, ms = _notes(x, g, rows or [(r['id'], nrm(r['text'])) for r in S.today(g, (d,))]); rd = store.save_read(g, d, [r['id'] for r in rs], ns, ms, how)
    for r in rs:
        r['rd'] = rd; y = S.I.get(r['id'])
        if y: y['rd'] = rd                                                   # 这中间内存换过一份新的，新的那份也标上
    return ns


def read_block(g, d, rs, m):
    """实时分析：读一个群的一段，存便签 → 便签。先看这段里的图；接口不接这一段（内容审核之类），记成跳过，不再读"""
    see([r['id'] for r in rs], m)
    t, n, _ = piece(g, d, rs)
    try: x, how = _ask_read('边读', t, n, m), '边读'
    except llm.Bad: x, how = '', '跳过'
    return _done(g, d, rs, x, how)


# ---------- 看图 ----------
SEE = '''下面是 QQ 群里发的 %d 张图，按顺序是第 1 张到第 %d 张。每张写一行：
第几张 | 这是什么，一句话，25 字以内 | 图里要紧的字（聊天截图、通知、海报、价格、地点时间才写，照抄要紧的，60 字以内；没有就空着）
不认识的人就说“一个人”“几个人”，别猜是谁，别描述长相身材。露骨、色情的图只写“露骨的图”。看起来是未成年人的照片只写“有人物的照片”。表情包、梗图写它在说什么就行。
%s
只输出这几行，别的都不要。'''


def see(ids, m, say=lambda *a: None, most=None):
    """这些消息里的照片（不算表情），没看过的让模型看一眼，写一句话存进库里，内存里那份也加上 → 看了几张。
    一次给 6 张；一样的图（文件名一样）只看一次；下不下来的记空字，不再看"""
    if not llm.SET.get('识图'): return 0
    ps = store.pics(ids); todo = list(dict.fromkeys(f for x in ps for f, k, v in ps[x] if v is None))[:most]; got = {}
    for i in range(0, len(todo), 6):
        say('看图', i, len(todo)); fs = todo[i:i + 6]; ok = []
        for f in fs:
            b = pic.small(f)
            if b: ok.append((f, b))
            else: got[f] = ''
        if ok:
            c = [{'type': 'text', 'text': SEE % (len(ok), len(ok), RULE)}] + [{'type': 'image_url', 'image_url': {'url': 'data:%s;base64,%s' % (t, base64.b64encode(b).decode())}} for f, (b, t) in ok]
            try: x = llm.talk('看图', [{'role': 'user', 'content': c}], cap=1000, m=m)['text']
            except llm.Bad: x = ''                                         # 接口不接这几张（内容审核之类）：记成空的，接着读字
            cs = {}
            for l in x.split('\n'):
                q = re.match(r'^\s*第?\s*(\d+)\s*张?\s*[|｜]\s*(.*)$', l.strip())
                if not q: continue
                a = [y.strip() for y in re.split(r'[|｜]', q.group(2))]; w = '：'.join(y for y in a[:2] if y)
                cs[int(q.group(1))] = re.sub(r'\s+', ' ', w).replace('[', '「').replace(']', '」')[:100]
            for j, (f, _) in enumerate(ok): got[f] = cs.get(j + 1, '')
        store.put_caps({f: got[f] for f in fs}); now = set(fs)              # 一批一存，内存里那份跟着加上，半路停了也不白看
        for x, fl in ps.items():
            if any(f in now for f, k, v in fl): S.cap[x] = [v if v is not None else (got.get(f) or None) for f, k, v in fl]
    say('看图', len(todo), len(todo))
    return len(got)


def unseen(days):
    """这几天还没读、也还没看过的照片有几张（估价用）"""
    if not llm.SET.get('识图'): return 0
    ps = store.pics([r['id'] for g in order(days) for d in days for r in S.unread(g, d)])
    return len({f for fl in ps.values() for f, k, v in fl if v is None})


def _try_read(p, m):
    """夜里读一块；接口不接这一块（内容审核之类）→ None，记成跳过"""
    try: return _ask_read('通读', p['t'], p['n'], m)
    except llm.Bad: return None


def read(days, say, m):
    """→ 便签 {编号: 一行}, 主线 {群: [...]}。白天边聊边看读过的直接从库里拿，没读过的现在读，读之前先看图"""
    see([r['id'] for g in order(days) for d in days for r in S.unread(g, d)], m, say)
    ps = pieces(days); rows = {}
    for p, x in zip(ps, many(lambda p: _try_read(p, m), ps, say, '通读')):
        if (p['g'], p['d']) not in rows: rows[p['g'], p['d']] = [(r['id'], nrm(r['text'])) for r in S.today(p['g'], (p['d'],))]
        _done(p['g'], p['d'], p['rs'], x or '', '夜里' if x is not None else '跳过', rows[p['g'], p['d']])
    gs = {g: i for i, g in enumerate(order(days))}; ns, ms = store.notes_of(days); mains = collections.defaultdict(list)
    notes = {x: v for x, g, v, _ in sorted(ns, key=lambda n: (gs.get(n[1], 1e9), n[3])) if g in gs and x in S.I}       # 跟原来一样：一个群一个群排，群里按记的先后
    for g, l in sorted(ms, key=lambda x: gs.get(x[0], 1e9)):
        if g in gs: mains[g].append(l)
    return notes, mains


def _fix(head, rest, g, rows):
    """便签的编号对不上原话，就在这个群这一天里搜原话，搜到改成真编号"""
    head = re.sub(r'(?<![A-Z\d])(\d{1,6})(?!\d)', g + r'\1', head); q = rest.split('|')[-1]; quotes = re.findall(r'[「“"『](.+?)[」”"』]', q) or [q]
    ps = [nrm(x) for y in quotes for x in re.split(r'[／/…]|\.\.\.', y)]; ps = [x for x in ps if len(x) >= 3] or [nrm(''.join(quotes))]
    at = {x: i for i, (x, _) in enumerate(rows)}; near = {j for x in ids_in(head) if x in at for j in range(at[x] - 1, at[x] + 6)}
    if not any(0 <= j < len(rows) and p and p[:12] in rows[j][1] for j in near for p in ps):
        f = [x for x, t in rows for p in ps if len(p) >= 4 and p[:12] in t]
        if f: head = ','.join(dict.fromkeys(f[:2]))
    return head + ' | ' + rest


# ---------- 2 粗筛 ----------
SIFT = '''你替我看 QQ 群。%s

值班的人把 %s 的聊天通读了一遍，记了很多便签（编号 | 群和人 | 什么事 | 原话）。下面是其中一堆，先粗筛一遍：
<便签>
%s
</便签>
末尾带“我也在聊”的，是我自己也在场聊的事。
%s
%s
留下可能值得告诉我的，最多 %d 条。拿不准就留；说同一件事的几条都留；从头到尾都要看到，别只挑前面的。
只输出编号，一行一个，写那一行最前面的第一个编号。'''
LOT = 220                                                                 # 一堆多少条；筛完也大约留这么多，昨晚试下来这个量挑得最准


def sift(notes, label, say, m, want):
    """便签太多就分堆粗筛，每堆筛两遍，挑中过一遍就留。冷群的先放一堆，免得被热群挤掉"""
    if len(notes) <= 360: return notes
    n = collections.Counter(gof(x) for x in notes); ks = sorted(notes, key=lambda x: (n[gof(x)], store.CODES.index(gof(x)), S.pos[x]))
    lots = -(-len(ks) // LOT); step = -(-len(ks) // lots); keep = max(24, LOT // lots); keeps = set()
    def one(job):
        i, k = job; part = ks[i * step:(i + 1) * step]
        t = llm.ask('粗筛', SIFT % (back(), label, '\n'.join(notes[x] for x in part), want, RULE, keep), cap=4000, k=k, m=m)['text']
        got = set(ids_in(t)); return [x for x in part if set(ids_in(notes[x].split('|')[0])) & got]
    for xs in many(one, [(i, k) for i in range(lots) for k in range(2)], say, '粗筛'): keeps |= set(xs)
    return {x: v for x, v in notes.items() if x in keeps}


# ---------- 3 挑 ----------
PICK = """你替我看 QQ 群。%s

值班的人把 %s 的聊天通读了一遍，圈出下面这些便签（编号 | 群和人 | 什么事 | 原话），有些可能是误会、玩笑：
<便签>
%s
</便签>
末尾带“我也在聊”的，是我自己也在场聊的事。
%s
请从里面挑出值得告诉我的事。
%s
%s
- 说的是同一件事的便签并成一件，哪怕换了说法、换了外号、在不同的群；只是同名、同一家店、同一类话题的，分开。
- “要紧”最多 12 件，“好友”（我好友的近况，要紧里没有的）最多 8 件，各自按值得讲的程度从高到低排。
只输出 JSON 数组，每件一个对象：
{"class": "要紧 或 好友", "who": "主角的名字，照抄", "title": "一句话，谁、出了什么事", "ids": ["编号，最多 8 个，不同群的都要有"], "words": ["去别处搜这件事用的词，3 到 6 个：人名、外号、东西、地点"], "ask": "还要查清什么，一句"}"""
FRIEND = """你替我看 QQ 群。%s

下面是 %s 提到我好友（带★）的便签（编号 | 群和人 | 什么事 | 原话），有些可能是误会、玩笑：
<便签>
%s
</便签>
末尾带“我也在聊”的，是我自己也在场聊的事。
%s
请挑出我的好友身上真发生了的事，最多 10 件，按值得讲的程度从高到低排。只收这几样：
%s
一个人几件不相干的事分开写。没有就少写，别凑数。%s
只输出 JSON 数组，每件一个对象：
{"class": "好友", "who": "好友的名字，照抄", "title": "一句话，谁、出了什么事", "ids": ["编号，最多 6 个"], "words": ["去别处搜这件事用的词，3 到 6 个：人名、外号、东西、地点"], "ask": "还要查清什么，一句"}"""
FRIEND_ONLY = '''- 要来要走：哪天到哪、哪天走、改没改；
- 受伤生病、家里出事、跟人闹翻、被挂被骗；
- 换工作、搬家、恋爱、结婚、分手；
- 约我、找我；
- 真买了、真卖了大件（电器、衣服、车、票）；问价、比价、嫌贵不算。
先后就按上面这个次序，要来要走的排最前，买卖排最后。
不收：吃喝玩乐、穿了什么、在打什么游戏、跟谁斗嘴、随口感慨、成人话题；别人的事，好友只是搭了句话。'''


def extra(days, done):
    me = [S.I[x] for x in S.to_me(days)][:60]; s = ''
    if me: s += '\n有人回我、点我名的，看有没有正事：\n' + '\n'.join(mask('%s %s%s：%s' % (r['id'], r['who'], ('→我「%s」' % S.I[r['re']]['text'][:20]) if r['re'] and S.I[r['re']]['who'] == '我' else '', r['text'][:120])) for r in me) + '\n'
    if done: s += '\n在跟的事（前几天报过的）：没有新进展就别再写；有进展就写，并提一句之前是怎样：\n' + done + '\n'
    return s


def vote(lists):
    """几遍挑的合在一起：编号有重合的算一件，几遍都挑中的排前面"""
    pile = []
    for k, ps in enumerate(lists):
        for i, p in enumerate(ps):
            p = dict(p, ids=[x for x in dict.fromkeys(y for z in (p.get('ids') or []) for y in ids_in(str(z))) if x in S.I])
            if not p['ids'] or not p.get('title'): continue
            c = next((c for c in pile if same(c['ids'], p['ids'])), None)
            if c is None: pile.append(dict(p, runs={k}, at=[i]))
            else: c['ids'] = list(dict.fromkeys(c['ids'] + p['ids']))[:10]; c['words'] = list(dict.fromkeys(list(c.get('words') or []) + list(p.get('words') or [])))[:8]; c['runs'].add(k); c['at'].append(i)
    pile.sort(key=lambda c: (-len(c['runs']), sum(c['at']) / len(c['at'])))
    return [dict(c, runs=len(c['runs']), at=sum(c['at']) / len(c['at'])) for c in pile]


def pick(notes, label, days, done, say, m, votes=5, nbig=10, nfri=10):
    here = near_me(days[-1], 3); want = taste(days[-1])
    def mine(ns): return {k: v + ('｜我也在聊' if here & set(ids_in(v.split('|')[0])) else '') for k, v in ns.items()}      # 我自己在场聊的，给挑的人提个醒
    few = sift(mine(notes), label, say, m, want); e = extra(days, done)
    t1 = PICK % (back(), label, '\n'.join(few.values()), e, want, RULE + '\n' + WHO)
    star = sift(mine({k: v for k, v in notes.items() if '★' in v}), label, say, m, '只留我好友（带★）身上真发生了的事：\n' + FRIEND_ONLY)
    t2 = FRIEND % (back(), label, '\n'.join(star.values()), e, FRIEND_ONLY, RULE + '\n' + WHO)
    jobs = [('挑大事', t1, k) for k in range(votes)] + ([('挑好友', t2, k) for k in range(votes)] if star else [])
    res = many(lambda j: ask_list(j[0], j[1], m, j[2], 24000), jobs, say, '挑'); a, b = res[:votes], res[votes:]; L = vote(a)
    F = vote(b + [[p for p in ps if p.get('class') == '好友'] for ps in a])      # 好友的事两种挑法都会挑到，票合在一起数
    for p in F: p['class'] = '好友'
    big = [p for p in L if p.get('class') == '要紧' and p['runs'] >= 2][:nbig]; got = [p['ids'] for p in big]; fri = []; rest = []
    def fresh(p): return not any(same(p['ids'], q) for q in got)              # 跟已经挑上的是不是同一件；只沾一条编号的不算
    for p in F:
        if p['runs'] >= 3 and len(fri) < nfri and fresh(p): fri.append(p); got.append(p['ids'])
    for p in sorted(L + F, key=lambda p: (-p['runs'], p['at'])):              # 没上的，留给你看看有没有该上的
        if p['runs'] >= 2 and fresh(p): rest.append(p); got.append(p['ids'])
    return big + fri, rest, dict(notes=len(notes), few=len(few), star=len(star))


# ---------- 别的群里可能相关的便签（代码找，不花钱） ----------
STOPCH = set('的了个在是有他她我你这那说不来去到点人们就也还都要会没很上下大小群里家被让给吗呢吧啊哦得着过和跟把对从能可多少些什么怎样然后前再又只才两三几一二起出方因为所以但如果或者自己现今明昨天年月日号时候')


def hints(notes, days):
    """同一个人、同一个少见的词，在不同群的便签里都出现 → [(词, [便签编号])]"""
    ks = list(notes); txt = [notes[k].split('|', 1)[1].lower() for k in ks]; gid = [gof(k) for k in ks]; out = {}
    msgs = [r for g in S.looked(days) for r in S.today(g, days)]; low = [r['text'].lower() for r in msgs]; blob = '\n'.join(low); al = collections.defaultdict(set)
    def hit(w, cap):
        h = [i for i, t in enumerate(txt) if w in t]
        return tuple(h) if 2 <= len(h) <= cap and len({gid[i] for i in h}) >= 2 else None
    for n in sorted({r['who'].lstrip('★') for r in msgs} - {'我', '系统'}):           # 排好序：顺序每次一样，重出时才用得上缓存
        c = {n}
        for x in re.findall(r'[一-鿿]{2,}', n): c |= {x, x[:2], x[-2:]}
        for x in re.findall(r'[A-Za-z0-9]{3,}', n): c |= {x, x[:3] if re.search(r'\d', x[:3]) else x}
        for x in sorted(c): al[x.lower()].add(n)
    for w, ns in al.items():
        if len(w) < 2 or w.isdigit() or (len(w) == 2 and STOPCH & set(w)): continue
        fr = bool(ns & S.friends); h = hit(w, 14 if fr else 7)
        if h and blob.count(w) <= (400 if fr else 60): out[w] = h
    grams = collections.Counter()
    def cut(t): return {x[i:i + n] for x in re.findall(r'[一-鿿]+', t) for n in (2, 3, 4) for i in range(len(x) - n + 1)} | set(re.findall(r'[a-z][a-z0-9]{2,}', t))
    for t in txt: grams.update(cut(t))
    cand = {w for w, c in grams.items() if 2 <= c <= 5 and w not in out and not (STOPCH & set(w) if len(w) == 2 else {w[0], w[-1]} & (STOPCH - {'家'}))}
    freq = collections.Counter()
    for t in low: freq.update(cut(t) & cand)
    for w in sorted(cand):
        if 1 <= freq[w] <= 12:
            h = hit(w, 7)
            if h: out[w] = h
    best = {}                                                                 # 同一批便签只留最长的词
    for w, h in out.items():
        if h not in best or len(w) > len(best[h]): best[h] = w
    return [(w, [ks[i] for i in h]) for h, w in best.items()]


def kin(p, notes, hs, cap=10):
    score = collections.Counter(); why = collections.defaultdict(list); near = wide(p['ids']); own = {k for k, v in notes.items() if near & set(ids_in(v.split('|')[0]))}; g0 = {gof(x) for x in p['ids']}; t = p['title'].lower()
    for w, xs in hs:
        if own & set(xs) or w in t:
            for x in xs:
                if x not in own and gof(x) not in g0: score[x] += 1 / len(xs); why[x].append(w)
    def far(x): return '；这两个群几乎没有共同的人，同名多半不是一个人' if all(len(S.members[gof(x)] & S.members[g]) <= 3 for g in g0) else ''
    return ['%s（都提到：%s%s）' % (notes[x][:140], '、'.join(dict.fromkeys(why[x])), far(x)) for x, _ in score.most_common(cap)]


# ---------- 4 查 ----------
TOOLS = [
    {'type': 'function', 'function': {'name': 'read', 'description': '读某条消息前后的原文', 'parameters': {'type': 'object', 'properties': {'id': {'type': 'string', 'description': '消息编号，如 F953'}, 'before': {'type': 'integer', 'description': '往前读几条，默认 20，最多 60'}, 'after': {'type': 'integer', 'description': '往后读几条，默认 30，最多 80'}}, 'required': ['id']}}},
    {'type': 'function', 'function': {'name': 'search', 'description': '按字面搜所有群的消息。一次给几种说法（人名、东西、地点、黑话、简称），命中任意一个就算。', 'parameters': {'type': 'object', 'properties': {'words': {'type': 'array', 'items': {'type': 'string'}}, 'groups': {'type': 'string', 'description': '只搜哪些群，如 "A,C,F"，不填就是全部'}, 'who': {'type': 'string', 'description': '只搜谁说的，不填就是所有人'}, 'kind': {'type': 'string', 'enum': ['链接', '文件', '转发'], 'description': '只要带链接、文件、转发聊天记录的，不填就是全部'}}, 'required': ['words']}}}]


def t_read(a, upto):
    x = str(a.get('id', '')).strip()
    if x not in S.pos: return '没有这条，编号要像 F953'
    def num(k, d, top):
        try: return max(0, min(top, int(a.get(k, d))))
        except (TypeError, ValueError): return d
    return '\n'.join(S.line(r['id'])[:400] for r in S.near(x, num('before', 20, 60), num('after', 30, 80), upto))


KIND = {'链接': r'https?://|\[卡片', '文件': r'\[文件', '转发': r'\[转发'}


def t_search(a, upto, show=40):
    ws = a.get('words') or []
    if isinstance(ws, str): ws = re.split(r'[,，、|\s]+', ws)
    ws = [w.lower() for w in map(str, ws) if w]; kind = KIND.get(a.get('kind') or '')
    if not ws and not kind: return '没给词'
    gs = [g for g in re.findall(GC, str(a.get('groups') or '')) if g in S.by] or list(S.by); who = str(a.get('who') or '').lstrip('★').lower(); bf = ymd(a.get('before')); hit = []
    for g in gs:
        for r in S.by[g]:
            if upto and r['day'] > upto or bf and r['day'] >= bf: continue
            if who and who not in r['who'].lower(): continue
            if kind and not re.search(kind, r['text']): continue
            b = S.I[r['re']] if r['re'] else None; l = (r['who'] + '：' + r['text'] + (' ' + b['who'] + '：' + b['text'][:24] if b else ' ' + r['rq'] if r['rq'] else '')).lower(); k = sum(w in l for w in ws)
            if k or not ws: hit.append((k, r['ts'], r['id'], l))
    per = '，'.join('%s %d' % (w, sum(w in h[3] for h in hit)) for w in ws); hit.sort(key=lambda h: (-h[0], -h[1]))
    return '命中 %d 条（%s）%s\n%s' % (len(hit), per, '，只列前 %d 条' % show if len(hit) > show else '', '\n'.join(S.line(h[2])[:220] for h in hit[:show]))


def originals(ids, upto, pad=12, cap=18000):
    seen = {}; out = []; last = None; n = 0
    for x in ids:
        for r in S.near(x, pad, pad, upto): seen[r['g'], S.pos[r['id']]] = r['id']
    for k in sorted(seen):
        l = S.line(seen[k])[:1600 if seen[k] in ids else 300]
        if last and (k[0] != last[0] or k[1] - last[1] > 1): out.append('……')
        out.append(l); last = k; n += len(l)
        if n > cap: break
    return '\n'.join(out)


CHECK = """你替我看 QQ 群。%(back)s

今天是 %(day)s。值班的人觉得有件事值得告诉我，但他只扫了一眼，谁的事、怎么回事都可能弄错，别顺着他的话去找证据。请你对着原文查清楚，再替我写成简报里的一条。
<事>
%(title)s
要查清：%(ask)s
</事>
<原文>
%(orig)s
</原文>
<全部群里搜到的>
%(found)s
</全部群里搜到的>
%(more)s还不清楚就用 read 看前后文，用 search 换说法去别的群和前几天搜，最多再查 4 次，够了就停。
查的时候留神：这段话的开头是不是“梦见”“假如”“我编的”；是不是反话、接龙、复读、游戏里的事；话是谁说的、说的是谁；后来有没有改口（“那不来了”），以最后说的为准；同一个人在别的群有没有说得更细；别的群、前几天有没有相反的说法。[图] 里是什么你看不到，别猜。
名字一样不等于一个人：换了群，除非说话的就是那个账号，或者两边细节对得上，否则当成两个人，别拼。
小心学舌：有人被骚扰、被骗、被骂，旁边的人常学着对方的口气接梗（“老师是我啊”“我也想”），那不是认账。说谁骚扰、骗钱、偷拍、开盒，得有当事人自己指名道姓，指不出来就写“有人”。

查完只交下面这些，别的都不写：
原话：从这件事的第一句开始，照抄 2 到 8 句关键的，一句一行，写成“编号 谁：原话”
是哪种：六选一，写前面的词。本人说的｜好几个人都这么说｜听说｜玩笑或做梦｜看错了（值班的人说的那件事其实没有）｜没内容（查清了也没什么可讲，比如有人随口一问、发了张图，说不出是谁、哪家、什么事）
标题：20 字以内，谁、出了什么事；不是当事人自己说的，以“听说”开头
正文：一两句，70 字以内，来龙去脉和到了哪一步，每句后面带编号，像（A123、C45）
合起来看：换一个群、隔一天的话拼起来，能多知道一件事才写，一句，带编号；只是两边都提到、同一个人在别处也说过话，不算，写 无
要我做：有人在等“我”回、有截止时间、会动到“我”的钱和票才写；没有就写 无

%(who)s
写法：只写原文里真有的；没头没尾、看不太懂的半句照抄原话，别替人补全；值班的人看错的那半句扔掉，剩下的照写。不写还没怎样（没提、没说、没定、没人回、查不到、未证实），不写旁人附和起哄，不写几点几分。不写“他”“她”，写名字或“对方”。像朋友当面讲，人名前不带★。%(rule)s
例子（内容是编的，只学写法）：
原话：
J12 小周：阿明说他来不了了
K31 阿明：昨晚骑车摔了 锁骨断了
K58 阿明：拍完片了 下周钉钢板
是哪种：本人说的
标题：阿明骑车摔断锁骨，下周手术
正文：周五晚上摔的，今早拍片确诊，要钉钢板。（K31、K58）
合起来看：J 群只说阿明来不了，原因是本人在 K 群讲的。（J12、K31）
要我做：无"""
KEYS = '原话|是哪种|标题|正文|合起来看|要我做|要你做'


def field(t, k):
    K = r'^[ \t*#>-]*(?:%s)[ \t]*\**[ \t]*(?:[:：][ \t*]*|\**[ \t]*$)'
    m = re.search(K % k + r'(.*?)(?=' + K % KEYS + r'|\Z)', t, re.M | re.S); v = m.group(1).strip().strip('*').strip() if m else ''
    if k != '原话': v = re.sub(r'\s+', ' ', v)
    return '' if re.fullmatch(r'[（(]?(无|没有|暂无)[）)]?[。.]?', v) else v


def verify(p, quotes, text):
    """抄的原话在不在、是不是这个人说的；好友那几条里要真有这个好友"""
    ok = n = 0; spk = set(); txt = ''
    for l in quotes.split('\n'):
        m = re.match(r'^[\s*-]*(%s\d{1,6})\s+(?:\d\d-\d\d\s+)?(?:\d\d:\d\d\s+)?(.+?)[:：](.*)$' % GC, l)
        if not m: continue
        n += 1; r = S.I.get(m.group(1))
        if not r: continue
        a, b, q = nrm(m.group(2)), nrm(r['who']), nrm(m.group(3))[:10]
        if '[转发聊天记录' in r['text']: ok += 1
        elif b and (b[:4] in a or a[:4] in b) and (not q or any(q in nrm(x['text']) for x in S.near(r['id'], 0, 3))): ok += 1
        spk.add(b); txt += nrm(r['text'])
    for x in ids_in(text):
        if x in S.I: spk.add(nrm(S.I[x]['who'])); txt += nrm(S.I[x]['text'])
    w = nrm(str(p.get('who') or ''))
    if p['class'] == '好友' and w and not any(w[:3] in s or s[:4] in w for s in spk if s) and w[:2] not in txt: return '认错人'
    return '原话对不上' if n and ok * 2 < n else ''


def where(x):
    """消息编号 → “某群 20:08”。给你看的进度里不露编号"""
    r = S.I.get(str(x or '').strip()); return '%s %s' % (S.name(r['g']), r['hm']) if r else '一条消息'


def agent(stage, ms, upto, m, steps, say=None, cap=12000, k=0, patient=True, seen=None, tools=TOOLS):
    """带着 read / search 两个工具，最多查 steps 次。seen：给了就把查到过的消息编号都记进去"""
    for i in range(steps + 1):
        if i == steps: ms.append({'role': 'user', 'content': '查到这里就够了，不要再用工具，直接交结果。'})
        r = llm.talk(stage, ms, think='low', cap=cap, tools=tools, choice='none' if i == steps else None, k=k, m=m, patient=patient)
        if not r['calls']: break
        am = {'role': 'assistant', 'content': r['text'] or None, 'tool_calls': r['calls']}
        if r['reason']: am['reasoning_content'] = r['reason']
        ms.append(am)
        for c in r['calls']:
            try: a = json.loads(c['function']['arguments'] or '{}')
            except ValueError: a = {}
            f = c['function']['name']
            if say: say('看 %s 前后' % where(a.get('id')) if f == 'read' else '搜 ' + '、'.join(map(str, a.get('words') or [])) + (a.get('kind') or ''))
            out = (t_read if f == 'read' else t_search)(a, upto)[:10000]
            if seen is not None: seen.update(ids_in(out))
            ms.append({'role': 'tool', 'tool_call_id': c['id'], 'content': out})
    return re.sub(r'<｜.*', '', r['text'], flags=re.S).strip()


def check(p, notes, hs, days, label, m):
    upto = days[-1]; more = ''; ks = kin(p, notes, hs); say = {S.I[x]['who'].lstrip('★') for x in p['ids']}; low = re.sub(r'★\S+', '', '\n'.join(r['text'] for x in p['ids'] for r in S.near(x, 1, 2, upto))).lower()
    def alias(n): return {w.lower() for w in {n} | set(re.findall(r'[A-Za-z]{5,}', n)) | set(re.findall(r'[一-鿿]{3,}', n)) if len(w) >= 3}
    fs = [n for n in sorted(S.friends) if n not in say and any(w in low for w in alias(n))]
    if ks: more += '<别的群可能相关的便签>\n代码按人名和少见的词找的，多半是巧合。如果其中有一条正好是这件事的原因、结果、下文或者另一种说法，就用 read 看一眼，拼进来：\n%s\n</别的群可能相关的便签>\n' % '\n'.join(ks)
    if fs: more += '原文里提到了我的好友：%s。看看跟这件事有什么牵连，有就写进正文。\n' % '、'.join(fs)
    t = agent('追查', [{'role': 'user', 'content': CHECK % dict(who=WHO, back=back(), day=label, title=p['title'], ask=p.get('ask') or '', orig=originals(p['ids'], upto), found=t_search({'words': p.get('words') or []}, upto)[:7000], more=more, rule=RULE)}], upto, m, 5)
    def star(k): return field(t, k).replace('★', '')
    d = dict(p, quotes=field(t, '原话'), kind=field(t, '是哪种'), head=star('标题') or p['title'].replace('★', ''), body=star('正文'), comb=star('合起来看'), todo=star('要我做') or star('要你做'), dead='')
    real = [x for x in ids_in(d['quotes']) if x in S.I]
    if d['body'] and not [x for x in ids_in(d['body']) if x in S.I]: d['body'] = d['body'].rstrip() + '（%s）' % '、'.join((real or p['ids'])[:4])      # 正文忘了带编号：用原话的补上，原话也没有就用挑的时候的，别整条扔掉
    if not (set(real) | set(ids_in(d['body']))) & set(S.to_me(days)): d['todo'] = ''                # 真有人找我才算“要我做”
    c = [x for x in ids_in(d['comb']) if x in S.I and len(nrm(re.sub(r'\[[^\]]{0,6}\]', '', S.I[x]['text']))) >= 4]      # 只发了个表情的不算数
    if len({gof(x) for x in c}) < 2 and len({S.I[x]['day'] for x in c}) < 2: d['comb'] = ''           # “合起来看”要跨两个群或两天
    if re.search('不是同一|不是一个|不是一件|两回事|不相干|无关|没有?关系|没有?关联|别当|另一个人|另一位|另有个|同名', d['comb']): d['comb'] = ''
    if re.search('没人说|没说|说不清|不知(道)?是|不明|没有?下文', d['head']): d['kind'] += '没内容'      # 标题自己都说不清是什么事
    d['dead'] = '是玩笑' if re.search('玩笑|做梦', d['kind']) else '看错了' if '看错' in d['kind'] else '没内容' if '没内容' in d['kind'] or not ids_in(d['body']) else verify(p, d['quotes'], d['body'] + d['comb'])
    return d


# ---------- 5 收尾 ----------
TRIM = """下面是一份群聊简报的草稿，请收拾一下。
标着“只删”的：只许删字，不许加字、换字、换顺序，删完要通顺。删掉：没发生的事（没说、没提、没定、没人接、没下文、查不到、只说了这一句）；旁人的起哄附和；几点几分；跟这件事没关系的枝节。留下：谁、出了什么事、为什么、到哪一步了、圆括号里的编号。本来就不啰嗦的照抄。
标着“合一句”的：把标题和正文合成一句大白话，45 字以内，主语是“谁”后面那个人，句子从这个名字开始，讲的是TA自己的事。标题常常没说到点子上，以正文为主；哪天到哪、哪天走、买了什么、多少钱，这些一定留着，枝节扔掉。最后用圆括号带上编号，最多 4 个。只能用草稿里有的内容；不写没说、没提、没定；拿不准的说“听说”。
例子（编的）：
草稿：3. 只删｜样品图被人看出是 AI 做的，小红书上的帖子没了，店家没有出面，转述的人也说是听来的。（A1、A5）
收拾完：3. 样品图被人看出是 AI 做的，小红书上的帖子没了。（A1、A5）
草稿：4. 合一句｜谁：小李｜标题：小李说这月底搬走｜正文：自己在 K 群说的，去成都，具体哪天没定，群里也没人往下问。（K205）
收拾完：4. 小李这月底搬去成都。（K205）

草稿：
%s

只输出收拾完的，序号照抄，一行一条。"""
THREAD = """下面是今天简报里的事，和前几天的。帮我把还在发酵的事串成主线。

今天：
%s

在跟的主线：
%s

前几天报过、还没串起来的：
%s

今天每一件，看它跟前面哪一条是同一件事：同一个人的同一件事，或者同一场活动、同一桩纠纷。同一个人的另一件事、同一类的事，都不算。
- 是主线 s 的下文、有新进展，写 "s2 新"；跟它最近一条是一回事、没多出东西，写 "s2 旧"。
- 是前几天 p 的下文、有新进展，写 "p5 新｜主线名"；跟 p 是一回事、没多出东西，写 "p5 旧"。
- 都不是，但明摆着还没完、过几天多半还有下文的（吵到一半、在等结果、定了日子还没办的活动、在修、在退款、在维权），写 "开｜主线名"，一天最多 3 件。
- 一次性的、说完就完的，不写。
标着 [好友] 的，是哪条主线 s 的下文，照样写 "s2 新" 或 "s2 旧"；别的只看是不是“旧”，不开新主线。主线名 12 个字以内，谁加什么事，像“渡七欢追尾修车”“嘉年华改期”。

只输出一行 JSON，像 {"1": "s2 新", "3": "p5 旧", "4": "p7 新｜某展会改期", "6": "开｜小王骨折养伤"}；都没有就输出 {}。"""


def stories(): return rj('stories.json', {'主线': {}, '拆出': []})          # 主线：{s1: {title, log: [[哪天, 哪一条, 谁挂的]]}}；拆出：你手动拿出来的
def sid(live): return 's%d' % (max([int(x[1:]) for x in live] or [0]) + 1)


def thing(key, k):
    """某天简报里的某一条"""
    b = rj('briefs/%s.json' % key, None) or {}
    return next((dict(x, key=key) for sec in ('big', 'friends', 'rest') for x in b.get(sec, []) if x['k'] == k), None)


def thread(B, F, key, m):
    """今天的事串进主线：接着发酵的挂上去，新冒头、还会发酵的开一条；跟前几天一样、没新东西的拿走 → 拿走的。
    好友的事只挂进已有的主线，不开新的；剩下的网页上按人聚在一起"""
    if not B + F: return []
    st = stories(); live = st['主线']; one = len(key) == 10
    for s in live.values(): s['log'] = [e for e in s['log'] if e[2] != key]          # 重出这一天：先撤掉这一天自己挂的
    hand = {(e[0], e[1]) for s in live.values() for e in s['log']} | {tuple(e) for e in st['拆出']}
    week = [k for k in brief_keys() if len(k) == 10 and k < key[:10]][-7:]; open_ = [(i, s) for i, s in live.items() if any(e[0] in week for e in s['log'])]
    old = [(k, x) for k, x, _ in past(key[:10]) if (k, x['k']) not in hand]; today = B + F
    def say(x): return '%s：%s' % (x['title'], x['body'][:80])
    t = llm.ask('收尾', THREAD % ('\n'.join('%d. [%s] %s' % (i + 1, '要紧' if x['sec'] == '要紧' else '好友 ' + x['who'], say(x)) for i, x in enumerate(today)),
                                 '\n'.join('%s. %s｜%s' % (i, s['title'], '；'.join('%s %s' % (e[0][5:], (thing(e[0], e[1]) or {}).get('title', '')) for e in s['log'][-3:])) for i, s in open_) or '（还没有）',
                                 '\n'.join('p%d. %s %s' % (i + 1, k[5:], say(x)) for i, (k, x) in enumerate(old)) or '（没有）'), think='low', cap=10000, m=m)['text']
    stale = []; made = {}; opened = 0
    for a, b, c, name in re.findall(r'"(\d+)"\s*:\s*"\s*(s\d+|p\d+|开)\s*([新旧]?)\s*(?:[|｜]\s*([^"]*?))?\s*"', t):
        if not 0 < int(a) <= len(today): continue
        y = today[int(a) - 1]
        if c == '旧':
            if not y['todo'] and (b in live or b.startswith('p')): stale.append(y)
            continue
        if not one or (key, y['k']) in hand or (y['sec'] != '要紧' and b not in live): continue
        if b in live: live[b]['log'].append([key, y['k'], key])
        elif b[0] == 'p' and 0 < int(b[1:]) <= len(old):
            if b not in made: k0, x0 = old[int(b[1:]) - 1]; made[b] = sid(live); live[made[b]] = dict(title=(name or x0['title']).strip()[:24], log=[[k0, x0['k'], key]])
            live[made[b]]['log'].append([key, y['k'], key])
        elif b == '开' and opened < 3: opened += 1; i = sid(live); live[i] = dict(title=(name or y['title']).strip()[:24], log=[[key, y['k'], key]])
    st['主线'] = {i: s for i, s in live.items() if s['log']}; wj('stories.json', st)
    for L in (B, F): L[:] = [y for y in L if not any(y is z for z in stale)]
    return [dict(y, sec='没上', why='前几天报过') for y in stale]


def regroup(key, k, to, title=''):
    """你手动改主线：to='+' 这条零碎开成一条主线，to='s3' 合进 s3，to='' 从主线拆出来"""
    st = stories(); live = st['主线']
    for s in live.values(): s['log'] = [e for e in s['log'] if (e[0], e[1]) != (key, k)]
    st['拆出'] = [e for e in st['拆出'] if (e[0], e[1]) != (key, k)]
    if to == '+':
        x = thing(key, k)
        if not x: raise ValueError('找不到这一条')
        to = sid(live); live[to] = dict(title=(title or x['title']).strip()[:24], log=[])
    if to:
        if to not in live: raise ValueError('没有这条主线')
        live[to]['log'].append([key, k, '手动'])
    else: st['拆出'].append([key, k])
    st['主线'] = {i: s for i, s in live.items() if s['log']}; wj('stories.json', st)


def canon(w):
    """认成同一个好友：小A、★小A 算一个，张三Abc 和 张三 算一个"""
    w = nrm(w); fs = [nrm(f) for f in S.friends]
    return max((f for f in fs if len(f) >= 2 and len(w) >= 2 and (f.startswith(w) or w.startswith(f))), key=len, default=w)


MAINS = """下面是 QQ 群这天各个时段在聊什么。每个群合成一句，25 字以内，点出一两件具体的事（什么人、什么东西、什么事），不要写“闲聊”“灌水”“为主”“日常”这种空话；成人话题一个字都不提（包括露出、真空床、荤段子），换一件别的说；不写住址电话。
好：嘉年华第一天实况；某店样品图被扒是 AI 做的
坏：群友闲聊为主，穿插游戏和八卦
%s

一个群一行，像：
A | 一句话"""
FLUFF = re.compile(r'没(?:有)?(?:人|再|有人|谁|细|明|具体)?(?:再|往下|细|接着|继续)?(?:问|说|提|讲|回|接|定|写|细说|明说|解释|回应|下文|结果|后续)|(?:具体|细节|时间|日子|原因).{0,6}(?:不明|没|未)|未(?:说明|提及|证实)|只(?:提到|说了)?这一句|看不出|没(?:有)?再?出现|没头没尾|没见谁|都没有$')


def bare(t): return re.sub(r'[（(][^（）()]*[）)]', '', t)


def defluff(t):
    """模型没删好的，代码按子句删“没说、没提、没定”"""
    out = []
    for s in re.findall(r'.+?(?:。(?:[（(][^）)]*[）)])?|[（(][^）)]*[）)]。?|$)', t):
        if not s.strip(): continue
        m = re.match(r'^(.*?)([。]?\s*[（(][^）)]*[）)]\s*。?|。)?$', s, re.S); b, tail = m.group(1), m.group(2) or ''
        cs = re.split(r'(?<=[，；])', b); ks = [c for c in cs if not FLUFF.search(c)]
        if ks and (len(ks) == len(cs) or len(''.join(ks)) >= 10): out.append(re.sub(r'[，；、]+$', '', ''.join(ks)) + tail)
    r = ''.join(out).strip()
    return r if len(bare(r)) >= 8 else t


def choose(xs, na=8, nb=8):
    """死的扔掉；引用大半相同的算重复；要你做的排最前，其余按挑中的遍数"""
    live = []; seen = []
    for x in sorted((x for x in xs if not x['dead']), key=lambda x: (not x['todo'], x['class'] != '要紧')):
        ids = set(cites(x['body'] + x['comb']))
        if any(len(ids & s) * 2 >= max(1, min(len(ids), len(s))) for s in seen): x['dead'] = '重复'; continue
        seen.append(ids)
        for k in ('head', 'body', 'comb', 'todo'): x[k] = ta(x[k]).strip()
        live.append(x)
    big = [x for x in live if x['todo']] + [x for x in live if x['class'] == '要紧' and not x['todo']][:na]; names = [nrm(str(x.get('who') or '')) for x in big]; fri = []
    for x in live:
        w = nrm(str(x.get('who') or ''))
        if not any(x is y for y in big) and x['class'] != '要紧' and not (w and w in names): fri.append(x); names.append(w)
    return big, fri[:nb]


def trim(big, fri, m):
    src = []; Z = lambda y: re.sub(r'[\s，、；。,.]', '', y)
    for x in big:
        src.append((x, 'body', '只删｜' + x['body']))
        if x['comb']: src.append((x, 'comb', '只删｜' + x['comb']))
    for x in fri: src.append((x, 'one', '合一句｜谁：%s｜标题：%s｜正文：%s' % (re.split('[、，,／/；;]', str(x.get('who') or ''))[0].replace('★', ''), x['head'], x['body'])))
    if not src: return
    t = llm.ask('收尾', TRIM % '\n'.join('%d. %s' % (i + 1, re.sub(r'\s+', ' ', t)) for i, (_, _, t) in enumerate(src)), think='low', cap=12000, m=m)['text']      # 想一想再合，免得把两句拼错
    got = {int(a): tidy(b) for a, b in re.findall(r'^\s*(\d+)[.、]\s*(?:只删｜|合一句｜)?(.+)$', t, re.M)}; digits = lambda s: set(re.findall(r'\d+', ID.sub('', s)))
    for i, (x, k, _) in enumerate(src):
        g = got.get(i + 1, '')
        if k == 'one':
            full = x['head'] + x['body'] + str(x.get('who') or ''); ok = g and ids_in(g) and set(ids_in(g)) <= set(ids_in(full)) and digits(g) <= digits(full) and len(bare(g)) <= 60
            x['one'] = ta(g) if ok else '%s（%s）' % (x['head'], '、'.join(ids_in(x['body'])[:4]))
        else: x[k] = g if g and subseq(Z(g), Z(x[k])) and ID.search(g) and len(bare(g)) >= 12 else defluff(x[k])


def show(t):
    """给人看的：去掉编号，群代号换成群名"""
    I1 = r'%s\d{1,6}(?:\s*[-–~至到]\s*(?:%s)?\d{1,6})?' % (GC, GC)
    t = re.sub(r'\s*[（(]\s*' + I1 + r'(?:[\s、，,;；/／和]+' + I1 + r')*\s*[）)]', '', t or ''); t = re.sub(r'^\s*(?:[-*•]|\d+[.、])\s*', '', t).replace('**', '').replace('★', '')
    t = re.sub(r'\s*(?<![A-Za-z0-9])((?:%s[/、和])*%s)\s?群\s*' % (GC, GC), lambda x: '、'.join(S.name(g) if g in S.groups else g + '群' for g in re.findall(GC, x.group(1))), t)
    t = re.sub(r'(?<=[\u4e00-\u9fff]) (?=[\u4e00-\u9fff])', '', t)
    return re.sub(r'。{2,}', '。', re.sub(r'\s+([。，；])', r'\1', t)).strip()


def item(x, k, sec):
    ids = list(dict.fromkeys(cites(x.get('body', '') + x.get('comb', '') + (x.get('todo') or '')) + re.findall(r'^[\s*-]*(%s\d{1,6})(?!\d)' % GC, x.get('quotes', ''), re.M)))
    ids = [i for i in ids if i in S.I][:14] or x['ids']
    who = re.split('[、，,；;]', str(x.get('who') or ''))[0].replace('★', ''); how = x.get('kind') or ''
    return dict(k=k, sec=sec, title=show(x.get('head') or x['title']), body=show(x.get('one') if sec == '好友' else x.get('body', '')), comb='' if sec == '好友' else show(x.get('comb', '')), todo=show(x.get('todo', '')), who=who, how='听说' if '听说' in how else '好几个人说' if '好几' in how else '本人说的' if '本人' in how else '',
                ids=ids, groups=list(dict.fromkeys(gof(i) for i in ids)), runs=x.get('runs', 0), raw=dict(title=x['title'], head=x.get('head', ''), body=x.get('body', ''), comb=x.get('comb', ''), quotes=x.get('quotes', ''), words=x.get('words') or []))


def brief_keys(): return sorted(f[:-5] for f in os.listdir(path('briefs')) if f.endswith('.json')) if os.path.isdir(path('briefs')) else []


def past(day, n=7, secs=('big', 'friends')):
    """前几天报过的：[(简报, 条目, 你的改法)]，你说写错的那条带上你的改法"""
    ks = [k for k in brief_keys() if len(k) == 10 and k < day][-n:]; ms = marks(); out = []
    for k in ks:
        b = rj('briefs/%s.json' % k, None)
        for x in (x for sec in secs for x in b[sec]):
            q = ms.get((k, x['k']), {}); out.append((k, x, q.get('note', '') if q.get('mark') == 'err' else ''))
    return out


def run(days, say=lambda *a: None, m=None, votes=5):
    """days 是一天，或者连着几天"""
    t0 = time.time(); m = m or llm.meter(); days = sorted(days); key = days[0] if len(days) == 1 else days[0] + '_' + days[-1]; label = days[0][5:] if len(days) == 1 else days[0][5:] + ' 到 ' + days[-1][5:]
    new = [g for g in S.looked(days) if not S.groups[g].get('about')]
    if new: many(lambda g: learn(g, m), new, say, '认群')
    notes, mains = read(days, say, m); old = past(days[0])
    done = '\n'.join('%s %s：%s%s' % (k[5:], x['title'], x['body'][:50], '（我纠正过：%s）' % e if e else '') for k, x, e in old)
    ps, rest, st = pick(notes, label, days, done, say, m, votes); hs = hints(notes, days)
    xs = many(lambda p: check(p, notes, hs, days, label, m), ps, say, '追查'); say('收尾', 0, 1)
    big, fri = choose(xs); trim(big, fri, m)
    used = set()
    def tag(x, sec):                                                           # 代号用它的第一条消息：重出一份时，你标过的不会错位
        y = item(x, '', sec); y['k'] = next((i for i in y['ids'] if i not in used), 'x%d' % len(used)); used.add(y['k']); return y
    B = [tag(x, '要紧') for x in big]; F = [tag(x, '好友') for x in fri]
    gone = thread(B, F, key, m)                                                # 串主线；前几天报过、没新东西的拿走
    out = [x for x in xs if not any(x is y for y in big + fri)]
    R = gone + [dict(tag(x, '没上'), why=x.get('dead') or ('名额满了' if 'dead' in x else '')) for x in out + rest]
    n = {g: len(S.today(g, days)) for g in S.looked(days)}; one = {}
    if mains:
        t = llm.ask('收尾', MAINS % '\n'.join('%s：%s' % (g, '；'.join(v)) for g, v in mains.items()), cap=4000, m=m)['text']
        for a, b in re.findall(r'^\s*(%s)\s*[|｜]\s*(.+)$' % GC, t, re.M): one[a] = '，'.join(c for c in re.split('[，。；]', show(b)) if c and not re.search('露出|真空床|荤|黄段子|黄腔|色图|涩|裸|骚|炮|性癖|调教', c))
    res = dict(key=key, days=days, made=time.strftime('%Y-%m-%d %H:%M'), big=B, friends=F, rest=R[:24], me=S.to_me(days), groups=[dict(g=g, n=c, line=one.get(g, '')) for g, c in sorted(n.items(), key=lambda x: -x[1])],
               stat=dict(msgs=sum(n.values()), groups=len(n), picked=len(ps), dead=collections.Counter(x['dead'] for x in xs if x['dead']), sec=round(time.time() - t0), **st), cost={k: v for k, v in m.items() if k != 'max'})
    wj('briefs/%s.json' % key, res); say('好了', 1, 1); return res


# ---------- 报价 ----------
def peak(ts=None):
    """DeepSeek 工作日 9–12、14–18 点（北京时间）价钱翻倍。ts：看那个时候，不给就是现在"""
    t = time.gmtime(ts); return t.tm_wday < 5 and (1 <= t.tm_hour < 4 or 6 <= t.tm_hour < 10)


PIC_USD = 0.00007                                                         # 看一张图大约多少美元（非高峰）。12-14 实测：6 张一次，2193 个 token，0.0004 美元


def quote(days):
    """估一估要花多少、跑多久。系数是 12 个群一天、三天合起来（5 万多条）实测的；白天读过的、以前问过的都不重读"""
    ws = [p for p in pieces(days) if not llm.known(p['t'], cap=24000)]; tok = sum(p['size'] for p in ws) * 0.31 + len(ws) * 700
    y = tok / 1e6 * 0.22 + 0.1 + len(ws) * 0.00015; sec = len(ws) * 21 + 1350         # 美元。通读按字数算，挑和查大约是定数（加主线后 8 月三天实测）
    n = unseen(days); y += n * PIC_USD; sec += n / 6 * 12                    # 看图：一张多少钱见 PIC_USD；6 张一次，一次十来秒
    return dict(usd=round(y * (2 if peak() else 1), 2), minutes=round(sec / 60 / max(1, llm.SET['同时几个'])), peak=peak())


# ---------- 边聊边看：挑「今天」 ----------
NOW = '''你替我盯着 QQ 群，看有没有现在就该叫我看一眼的。%s

下面是这一阵新记的便签（编号 | 群和人 | 什么事 | 原话）。是值班的人边聊边记的，没核实，可能看错，也可能是玩笑：
<便签>
%s
</便签>
末尾带“我也在聊”的，是我自己也在场聊的事。

今天已经叫过我 %d 件：
%s

%s
%s
上面说的是什么事值得讲，夜里的日报照那个挑，查过再讲。边聊边叫我的要严得多：一天最多 %d 件，%s
挑出现在就值得叫我看的，宁缺毋滥，按这个先后：
1. 跟我有关的：有人找我、约我、问我、等我回话；我也在聊的事有了新进展。
2. 好友（带★）出了事：受伤生病、闹翻、恋爱结婚、搬家换工作、要来要走、约见面。
3. 有截止时间的：报名、开票、加场、改期、取消。
4. 好几个群都在传的大事。
%s
一个群里的八卦、新鲜事，还有闲聊、玩笑、没头没尾的，都留给夜里的日报，不叫我。
已经叫过的事有了新进展，写它的序号，别另起一件；没有新东西的不写。
只输出 JSON 数组，没有就输出 []。每件一个对象：
{"title": "一句话，谁、出了什么事，30 字以内", "ids": ["编号，最多 6 个"], "quote": "最关键的一句原话，照抄", "same": "是已经叫过的哪一件的序号，新的事不写"}'''


def now_pick(day, after, m):
    """从 after 以后记的新便签里，挑现在就值得叫你看的，存进「今天」→ (挑中几件, 看到哪了)"""
    ns, _ = store.notes_of([day], after)
    if not ns: return 0, after
    top = ns[-1][3]; ns = [v for x, g, v, _ in ns if x in S.I and S.groups.get(g, {}).get('look', 1)]
    if not ns: return 0, top
    here = near_me(day, 3); old = store.picks(day); now = store.now_ms(); n = 0
    lines = [v + ('｜我也在聊' if here & set(ids_in(v.split('|')[0])) else '') for v in ns]
    done = '\n'.join('%d. %s' % (i + 1, p['title']) for i, p in enumerate(old)) or '（还没有）'
    most = int(llm.SET.get('每日推送上限', 10)); left = max(0, most - len(old))                                  # 每日推送上限：到了就只挂新进展，不加新的
    quota = '今天还能再叫 %d 件新的，越到后面越要严；这一轮最多 3 件。' % left if left else '今天已经叫满了，别挑新的，只写已经叫过的事有没有新进展。'
    fr = '5. 好友（带★）的近况：在忙什么、去了哪、有什么新鲜事，挑有意思的，排在最后。' if llm.SET.get('推送好友近况', True) else '好友平常的闲聊、近况不算，留给夜里的日报。'
    try: ps = ask_list('挑今天', NOW % (back(), '\n'.join(lines), len(old), done, taste(day), RULE + '\n' + WHO, most, quota, fr), m, cap=6000)[:3]
    except llm.Bad: return 0, top                                          # 接口不接这一轮（内容审核之类）：这几条便签不挑了，别卡住后面的
    for p in ps:
        ids = [x for x in dict.fromkeys(y for z in (p.get('ids') or []) for y in ids_in(str(z))) if x in S.I][:6]
        title = ta(show(str(p.get('title') or '')))[:60]; q = ta(str(p.get('quote') or '').strip().strip('“”「」"').replace('★', ''))[:120]
        if not ids or not title: continue
        s = str(p.get('same') or '').strip(); o = old[int(s) - 1] if s.isdigit() and 0 < int(s) <= len(old) else None; e = dict(title=title, quote=q, ids=ids, at=now)
        if o: store.put_pick(day, o['k'], now, dict(title=title, quote=q, ids=list(dict.fromkeys(o['ids'] + ids))[:12], log=o.get('log', []) + [e]))      # 有新进展：挂在原来那件上，挪到最上面
        elif left > 0: store.put_pick(day, ids[0], now, dict(title=title, quote=q, ids=ids, log=[e])); left -= 1
        else: continue
        n += 1
    return n, top


# ---------- 追问 ----------
ASK_TOOLS = json.loads(json.dumps(TOOLS)); ASK_TOOLS[1]['function']['parameters']['properties']['before'] = {'type': 'string', 'description': '只看这天以前的，如 12-10。一次只列最新的 40 条，想看更早的就填它'}
ASK = '''你替我看 QQ 群，手上有 %s 到 %s 的全部聊天记录%s，用 search 搜、用 read 看前后文。%s
%s
我问：%s

先搜，换几种说法（人名、外号、东西、地点、黑话），点开原文看清楚再答，别只看搜索结果的那一行。要找链接、文件，search 里带上 kind。
用大白话直接回答，不超过 200 字，每句后面用圆括号带消息编号，像（A123、C45）。编号只写在括号里，正文里别提编号。不同的人说法不一样就都列出来；玩笑要说明是玩笑；记录里没有就说没有，不要猜。不写“他”“她”，写名字。%s

更早的记录要去 QQ 里现拉，得我点头。要是没找到，或者找到的不敢说就是我问的那件，或者我叫你往前翻，就在最后另起一行写“往前拉：”加最该翻的群的字母（最多 3 个），像“往前拉：A、C”；我问的是哪段时间的事，后面再加从哪天拉起，写成“往前拉：A、C 从 月-日”。我问的已经答上了，就别写这一行。'''


def ymd(t):
    """“12-10” → “2026-12-10”，没写年就取刚过去的那个；认不出、没这一天回 ''"""
    a = re.search(r'(?:(\d{4})-)?(\d\d?)-(\d\d?)', str(t or ''))
    if not a: return ''
    z = S.days[-1]; d = '%02d-%02d' % (int(a[2]), int(a[3])); d = '%s-%s' % (a[1] or int(z[:4]) - (d > z[5:]), d)
    try: time.strptime(d, '%Y-%m-%d'); return d
    except ValueError: return ''


def answer(q, x=None, history=(), say=None, m=None, seen=None):
    """x：从哪条简报问起；history：[(问, 答)]；seen：给了就把模型看到过的消息编号都记进去。
    → (答案, 手上的没找到、想往前拉的群, 从哪天拉起)"""
    ctx = ''
    if x: ctx = '\n我在看简报里的这一条：\n%s\n%s\n%s\n原文：\n%s\n' % (x['raw']['head'] or x['raw']['title'], x['raw']['body'], x['raw']['comb'], originals(x['ids'], None, 8, 9000))
    if history: ctx += '\n刚才聊到：\n' + '\n'.join('我问：%s\n你答：%s' % (a, b) for a, b in history[-4:]) + '\n'
    if x and seen is not None: seen.update(x['ids'])
    far = '，'.join('%s 群还有更早的，从 %s 起' % (g, rs[0]['md']) for g, rs in S.by.items() if rs and rs[0]['day'] < S.days[0])
    t = agent('追问', [{'role': 'user', 'content': ASK % (S.days[0][5:], S.days[-1][5:], far and '（%s；翻那一段，search 里填 before: %s）' % (far, S.days[0][5:]), back(), ctx, q, RULE)}], None, m, 10, say, patient=False, seen=seen, tools=ASK_TOOLS)
    a = re.search(r'\n?[ \t*“"（(]*往前拉[:：](.*)\s*$', t)
    return (t[:a.start()].rstrip() or '手上的记录里没找到。', [g for g in dict.fromkeys(re.findall(GC, a[1])) if S.by.get(g)][:3], ymd(a[1])) if a else (t, [], '')
