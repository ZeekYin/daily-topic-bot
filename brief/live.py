"""边聊边看。简报网页开着就在后台跑（app.py 起它），做三件事：
  收    连着 NapCat 的推送，群消息每 5 秒存一批，撤回的删掉。断了隔 5 秒、30 秒、2 分钟再连；
        连上以后从断的地方往后补拉，网页没开的那段也一样。补到哪记在库里，半路关了下次接着补
  读    今天哪个群攒够一段就读，记便签，跟夜里出日报同一种读法；每 15 分钟从新便签里挑出值得叫你看的，放进「今天」
  日报  到了“每天几点出”，昨天的还没出、不在高峰，就出昨天的日报，白天读过的不再读
另外：每天 5 点以后备一份库（store.backup）；QQ 掉线、连不上 NapCat 久了，网页上标红（warn）
收不花钱。读和挑花钱：设置.json 里“边聊边看”改成 false 就都不读；“一天最多几美元”花到了就停，第二天接着。"""
import os, re, json, time, threading, traceback, collections, http.client, datetime as dt
import store, llm, napcat, brief as B

ST = dict(conn='没连', why='', last=0, got=0, gone=0, fill='', read='', stop='', cap='', off=0, down=0, bak='', night='', nday='')     # 给网页看的。off：QQ 掉线的时候；down：连不上 NapCat 的时候
HOOK = dict(busy=lambda: False, daily=lambda day: None)                     # app.py 填：手动的任务在不在跑；怎么出日报
BUF = []; BL = threading.Lock(); NEED = []; EV = threading.Event(); HALT = [False]; _W = [None]   # BUF：推过来还没存的；NEED：要从这些时候开始补拉
CTX = collections.defaultdict(lambda: collections.deque(maxlen=500))      # 每个群最近推过来的原样，认“回的哪条”用
FAIL = collections.Counter(); GAVE = []                                   # 补拉：哪个群拉不动几回了；拉了 3 回都不行、不补了的群
PICQ = []                                                                  # 刚收进来的消息：里面的照片趁链接还没过期先识图
FILLED = {}                                                                # 群 → 上回为了认 @ 的人查群成员的时候


def day(ts=None): return dt.datetime.fromtimestamp(ts or time.time(), store.TZ).strftime('%Y-%m-%d')
def hm(ms): return dt.datetime.fromtimestamp(ms / 1000, store.TZ).strftime('%H:%M') if ms else ''
def short(e): return re.sub(r'\d{6,}', '#', ('%s %s' % (type(e).__name__, e))[:120])


def who(fresh=False):
    """登着的号、好友备注、群名。一小时问一次；问不成、给的群表是空的（NapCat 刚起来还没准备好），就接着用上一份，10 分钟后再问"""
    if fresh or not _W[0] or time.time() - _W[0]['t'] > 3600:
        try:
            w = napcat.who()
            if not w['groups']: raise ValueError('NapCat 给的群表是空的')
            _W[0] = w
        except Exception:
            if not _W[0]: raise
            _W[0]['t'] = time.time() - 3000
    return _W[0]


# ---------- 收 ----------
def online():
    """QQ 又在线了：掉线那段回头补拉"""
    if ST['off']: NEED.append(ST['off'] - 60000); ST['off'] = 0; EV.set()


def got(e):
    t = e.get('post_type')
    if t == 'meta_event':                                                    # NapCat 每 30 秒一次心跳，里面带着 QQ 在不在线
        s = e.get('status') or {}
        if 'online' in s:
            if s['online']: online()
            else: ST['off'] = ST['off'] or store.now_ms()
        return
    if t == 'notice' and e.get('notice_type') == 'bot_offline': ST['off'] = ST['off'] or store.now_ms(); return   # QQ 被挤下线了
    if t in ('message', 'message_sent'): online()                           # 有消息进来，QQ 就是在线的
    with BL: BUF.append(e)


def opened():
    """连上了：从库里最后一条往前 2 分钟开始补（最多补 13 天，再早的太慢）"""
    ST.update(conn='连着', why='', down=0); HALT[0] = False; NEED.append(max(store.last_ts() - 120000, store.now_ms() - 13 * 86400000)); EV.set()


def feed():
    n = 0
    while True:
        t0 = time.time(); ST['conn'] = '在连'; ST['down'] = ST['down'] or t0
        try: napcat.listen(got, opened)
        except Exception as e: ST['why'] = short(e)
        ST['conn'] = '断了'; n = 0 if time.time() - t0 > 600 else n + 1        # 连了好一阵才断的，从 5 秒重新数
        time.sleep((5, 30, 120)[min(n, 3) - 1] if n else 5)


def saver():
    while True:
        time.sleep(5)
        with BL: es = BUF[:]; BUF.clear()
        if not es: continue
        try: save(es)
        except Exception as e:
            traceback.print_exc(); ST['why'] = '存的时候出错：' + short(e)
            ts = [x['time'] * 1000 for x in es if x.get('time')]
            if ts: NEED.append(min(ts) - 60000); EV.set()                    # 没存上的，回头按时间补拉回来


def save(es):
    """推过来的一批：群消息存进库、加进内存；撤回的删掉"""
    w = who(); names = dict(w['groups']); ms = collections.defaultdict(list); rc = []; T = napcat.tally(); people = store.people(); todo = []; last = 0
    for e in es:
        if e.get('post_type') in ('message', 'message_sent') and e.get('message_type') == 'group' and e.get('group_id'): ms[str(e['group_id'])].append(e)
        elif e.get('post_type') == 'notice' and e.get('notice_type') == 'group_recall': rc.append(e)
    for g, xs in ms.items():
        rs = napcat.rows(xs, 0, 1 << 60, w['key'], T, CTX[g], people, lambda m, g=g: store.sender(g, m)); CTX[g].extend(xs)
        if rs and time.time() - FILLED.get(g, 0) > 43200:                   # 被 @ 的生人：一个群半天最多查一次成员表；查不成也照样存
            try:
                if napcat.fill(g, w['key'], T, rs): FILLED[g] = time.time()
            except Exception: FILLED[g] = time.time()
        if rs: todo.append((g, rs)); last = max(last, *(r['ts'] for r in rs))
    o = []
    with B.LOCK:
        if todo: store.keep(todo, T['nick'], T['cardn'], w['remark'], T['cnt'], {w['me']}, {g: ms[g][-1].get('group_name') or names.get(g, '') for g, _ in todo}, out=o)
        if o: B.S.add(o, store.groups(), store.people()); PICQ.extend(r['id'] for r in o)
        for e in rc:
            ids = store.drop(e['group_id'], e['message_id'])
            if ids: B.S.drop(ids); ST['gone'] += len(ids)
    ST.update(got=ST['got'] + len(o), last=max(ST['last'], last))


def owe(gap):
    """断线那段先记账，再去问 NapCat：库里认识的群都记上（不靠这一刻问 NapCat），问得到群表再把表里的也记上"""
    P = store.get('补拉', {}); gs = {str(v['num']) for v in store.groups().values() if v.get('num')}; del GAVE[:]
    try: gs |= {g for g, _ in who(True)['groups']}
    except Exception: pass
    for g in gs: P[g] = min(P.get(g, gap), gap)
    store.put('补拉', P)



def filler():
    """补拉：一个群一个群地，从断的地方拉到现在。还要补哪些群、从哪补起，记在库里的“补拉”，先记账再拉。
    一个群拉不动，挪到最后先补别的，同一个群 3 回都不行就不补它了，写在「今天」那一行上；
    连不上 NapCat：隔 30 秒、2 分钟再试，连着 3 次都连不上就先停（顶上标红），等下回连上再接着补"""
    bad = 0
    while True:
        EV.wait(60); EV.clear()
        try:
            if NEED: xs = list(NEED); owe(min(xs)); del NEED[:len(xs)]          # 记好了账才划掉
            if HALT[0] or ST['conn'] != '连着': continue
            P = store.get('补拉', {})
            if not P: continue
            w = who(); names = dict(w['groups']); n = len(P); left = False
            for i, g in enumerate(list(P)):
                if NEED or ST['conn'] != '连着': EV.set(); left = True; break
                ST['fill'] = '正在补齐断线期间的消息：第 %d/%d 个群' % (i + 1, n)
                try:
                    if g in names:                                               # 不在群表里的，是已经退了的群，不补了
                        o = []; napcat.one(g, names[g], P[g], store.now_ms() + 3600000, w, o)
                        if o:
                            with B.LOCK: B.S.add(o, store.groups(), store.people())
                            PICQ.extend(r['id'] for r in o)
                    del P[g]; FAIL.pop(g, None)
                except (OSError, http.client.HTTPException): raise              # 连不上 NapCat：整个歇一会儿再试
                except Exception:                                                # 这个群自己的事：挪到最后，先补别的
                    traceback.print_exc(); FAIL[g] += 1; P[g] = P.pop(g)
                    if FAIL[g] >= 3: del P[g]; FAIL.pop(g); GAVE.append(names[g])
                store.put('补拉', P); bad = 0; napcat.nap(2, 4)
            if not P: ST['fill'] = '%d 个群补齐失败（试了 3 次）：%s' % (len(GAVE), '、'.join(GAVE)) if GAVE else ''
            elif not left: time.sleep(30); EV.set()                              # 剩下的是拉不动的，过一会儿再试
        except Exception as e:
            traceback.print_exc(); bad += 1; ST['why'] = '补拉出错：' + short(e)
            if bad >= 3: bad = 0; HALT[0] = True; ST['fill'] = '补齐断线消息连续失败 3 次，已暂停；NapCat 重新连上后继续'
            else: time.sleep((30, 120)[bad - 1]); EV.set()


# ---------- 读、挑 ----------
def ready(d):
    """今天哪些群攒够一段该读了 → [(群, 这段的消息)]。一段不跨天；不到 10 条的留给夜里的日报。
    还在补拉的群先不读，等补全了再按顺序读；补拉停了就不等它"""
    now = store.now_ms(); S = B.S; out = []; wait = {} if HALT[0] else store.get('补拉', {})
    if NEED and not HALT[0]: return out                                                          # 刚连上，还没排好要补哪些群
    for g in list(S.by):
        x = S.groups.get(g, {})
        if not x.get('look', 1) or x.get('num') in wait: continue
        rs = S.unread(g, d); n = len(rs)
        if n >= 600: out.append((g, rs[:600]))                                                    # 600 条：马上读
        elif n >= 40 and (now - rs[-1]['ts'] >= 1200000 or now - rs[0]['ts'] >= 3600000): out.append((g, rs))   # 聊停了 20 分钟，或者最早那条等了 1 小时
        elif n >= 10 and now - rs[0]['ts'] >= 10800000: out.append((g, rs))                       # 等满 3 小时
    return out


def over():
    """今天花到上限没有。到了就停，第二天自己接着"""
    cap = llm.SET.get('一天最多几美元'); s = llm.spent()
    ST['cap'] = '今日已用 %.2f 美元，达到每日预算（可在「设置」中调整），明天继续' % s if cap and s >= cap else ''
    return bool(ST['cap'])


def meter():
    cap = llm.SET.get('一天最多几美元'); return llm.meter(max(0.001, cap - llm.spent()) if cap else None)


def nights(y):
    """这天的日报自动生成过几回 → [{ok, stop, at, …}]"""
    f = store.path('auto.jsonl')
    if not os.path.exists(f): return []
    with open(f, encoding='utf-8') as h: return [j for j in map(json.loads, filter(str.strip, h)) if j.get('day') == y]


def tried(y):
    """这天的日报还要不要自动生成：成了（或者你点了停）就不要了；没成的隔 1 小时再试，最多试 3 回"""
    xs = nights(y)
    return any(j.get('ok') or j.get('stop') for j in xs) or len(xs) >= 3 or bool(xs) and time.time() - xs[-1].get('at', 0) < 3600


def due():
    """该自动生成昨天的日报了 → 昨天的日期，不该就 None。补拉没补完（补拉停了就不等）、昨天的有了、不用再试了、在高峰或者跑着跑着会进高峰，都不生成"""
    h = llm.SET.get('每天几点出'); t = dt.datetime.now(store.TZ)
    if h is None or t.hour < int(h) or (NEED or store.get('补拉', {})) and not HALT[0] or ST['conn'] != '连着' or B.peak(): return None
    y = (t - dt.timedelta(days=1)).strftime('%Y-%m-%d')
    if y in B.brief_keys() or y not in B.S.days or tried(y) or over(): return None
    q = B.quote([y])
    return None if any(B.peak(time.time() + k * 600) for k in range(int(q['minutes'] // 10) + 2)) else y


def step(K):
    """走一步：该出日报就出；边聊边看开着，就读攒够的段、每 15 分钟挑一次「今天」。K：上回挑、上回看日报是什么时候，连着错了几次"""
    try:
        llm.reload(); del PICQ[:-3000]                                       # 实时分析关着的时候别越攒越多
        if time.time() - K['bak'] > 1800 and dt.datetime.now(store.TZ).hour >= 5:     # 每天 5 点以后（夜里的日报一般出完了）备一份；那会儿没开，就开了以后备
            K['bak'] = time.time()
            try: store.backup(); ST['bak'] = ''
            except Exception as e: traceback.print_exc(); ST['bak'] = '备份没成：' + short(e)
        if HOOK['busy'](): ST['read'] = '有任务正在运行，结束后继续分析'; return
        ST['read'] = ''
        if len(B.S.days) > llm.SET['记多少天'] + 1: B.load()                      # 一直开着，内存里的天数会越攒越多：隔天换一份新的
        if time.time() - K['due'] > 300:
            K['due'] = time.time(); y = due()
            if y: HOOK['daily'](y); return
        if not llm.SET.get('边聊边看') or ST['stop'] or over(): return
        if B.peak() and not llm.SET.get('高峰也读', True): ST['read'] = '高峰时段，暂停分析'; return
        d = day()
        if PICQ: ids = PICQ[:]; del PICQ[:len(ids)]; B.see(ids, meter())          # 照片一收到就识图（识图关着就什么都不做）
        for g, rs in ready(d):
            if HOOK['busy']() or ST['stop'] or over(): break
            ST['read'] = '正在分析「%s」%s–%s 的 %d 条' % (B.S.name(g), rs[0]['hm'], rs[-1]['hm'], len(rs))
            B.read_block(g, d, rs, meter())
        ST['read'] = ''
        if time.time() - K['pick'] >= 900 and not HOOK['busy']() and not over():
            K['pick'] = time.time(); a = store.get('挑到', 0); _, b = B.now_pick(d, a, meter())
            if b != a: store.put('挑到', b)
        K['bad'] = 0
    except llm.Stop as e:
        ST['read'] = ''
        if not str(e).startswith('达到预算上限'): ST['stop'] = str(e)                       # 接口连着几次没成、密钥不对：停下，等你在网页上点“接着读”
    except Exception as e:
        traceback.print_exc(); ST['read'] = ''; K['bad'] += 1
        if K['bad'] >= 3: ST['stop'] = '连续出错 3 次，已暂停：%s' % short(e)


def worker():
    K = dict(bad=0, pick=0, due=0, bak=0)
    while True: time.sleep(20); step(K)


# ---------- 给网页的 ----------
def warn():
    """收不到新消息、补拉停了、夜里的日报没生成 → 一句话（网页顶上标红，聊天网页的「简报」按钮也标）；好好的 → ''"""
    if ST['off']: return 'QQ 已掉线（%s 起），收不到新消息。请打开 NapCat 网页 http://127.0.0.1:6100 重新登录。' % hm(ST['off'])
    if ST['down'] and time.time() - ST['down'] > 180: return '连不上 NapCat 已 %d 分钟，收不到新消息。请检查 Docker 里的 NapCat 是否开着。' % ((time.time() - ST['down']) // 60)
    if HALT[0]: return '补齐断线消息已暂停，部分消息缺失（%s）。NapCat 重新连上后会继续。' % ST['why']
    if ST['night'] and ST['nday'] not in B.brief_keys(): return ST['night']        # 那天的日报后来有了（手动生成的也算），就不再提
    return ''


def status():
    d = day(); r = store.reads_of(d); seen = store.get('看到', 0); ps = store.picks(d)
    return dict(conn=ST['conn'], why=ST['why'], last=hm(ST['last']), got=ST['got'], fill=ST['fill'], read=ST['read'], stop=ST['stop'], cap=ST['cap'],
                on=bool(llm.SET.get('边聊边看')), peak=B.peak(), late=bool(llm.SET.get('高峰也读', True)), usd=round(llm.spent(), 3),
                blocks=sum(a for a, _ in r.values()), skip=(r.get('跳过') or [0])[0], msgs=sum(b or 0 for _, b in r.values()), n=sum(p['at'] > seen for p in ps), top=max((p['at'] for p in ps), default=0),
                seen=seen, day=d, auto=llm.SET.get('每天几点出'), limit=llm.SET.get('每日推送上限', 10), warn=warn(), latest=max((k for k in B.brief_keys() if len(k) == 10), default=''))


def go(): ST['stop'] = ''
def looked(): store.put('看到', store.now_ms())


def start(busy, daily):
    HOOK.update(busy=busy, daily=daily)
    for f in (feed, saver, filler, worker): threading.Thread(target=f, daemon=True, name='边聊边看-' + f.__name__).start()
