"""从 NapCat（登着你的 QQ 号）拉群消息，收进 store。只用读的接口，一次一个请求，慢慢拉。

  python3 -I napcat.py 看                       接口通不通、几个群、几个有备注的好友
  python3 -I napcat.py 收 2026-12-08 2026-12-09  拉这几天（本地时间）所有群的消息

一个群拉完就存，半路断了重跑就行，收过的不会重复。接口地址和 token 在 ../secrets/napcat.env，别外传。
实时收用 listen()：连 NapCat 3001 那个 WebSocket（网页版 QQ 也连它），NapCat 的设置不用改。
"""
import os, re, sys, json, glob, time, base64, socket, struct, random, hashlib, threading, collections, datetime as dt, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store

PAGE = 100                                                                # 一次翻多少条
AT = re.compile('\x01([^\x02]*)\x02([^\x03]*)\x03')


def _env():
    e = {}
    with open(os.path.join(store.HERE, '..', 'secrets', 'napcat.env'), encoding='utf-8') as f:
        for l in f:
            if '=' in l and not l.startswith('#'): k, v = l.strip().split('=', 1); e[k] = v
    return e


_one = threading.Lock(); _last = [0.0]


def call(action, **p):
    e = _env()
    q = urllib.request.Request(e['NAPCAT_URL'] + '/' + action, json.dumps(p).encode(), {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + e['NAPCAT_TOKEN']})
    with _one:                                                            # 实时收、补拉、收记录可能同时在拉：一次只发一个，两次之间至少隔 1 秒
        time.sleep(max(0, _last[0] + 1 - time.time()))
        try:
            with urllib.request.urlopen(q, timeout=120) as r: j = json.load(r)
        finally: _last[0] = time.time()
    if j.get('status') == 'failed' or j.get('retcode') not in (0, None): raise RuntimeError('%s：%s' % (action, j.get('message') or j.get('wording') or j.get('retcode')))
    return j.get('data')


def listen(on, opened=lambda: None, idle=90):
    """连上 NapCat 的推送，一有事件就 on(事件)；断了就抛错返回。NapCat 每 30 秒发一次心跳，90 秒没动静就当断了"""
    e = _env(); u = urllib.parse.urlparse(e['NAPCAT_WS']); s = socket.create_connection((u.hostname, u.port or 80), timeout=15)
    try:
        s.sendall(('GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nAuthorization: Bearer %s\r\n\r\n'
                   % (u.path or '/', u.hostname, u.port or 80, base64.b64encode(os.urandom(16)).decode(), e['NAPCAT_WS_TOKEN'])).encode())
        f = s.makefile('rb')
        if b' 101 ' not in f.readline(): raise ConnectionError('推送连不上')
        while f.readline().strip(): pass
        s.settimeout(idle); opened(); buf = b''
        while True:
            h = f.read(2)
            if len(h) < 2: raise ConnectionError('推送断了')
            op, n = h[0] & 15, h[1] & 127
            if n == 126: n = struct.unpack('>H', f.read(2))[0]
            elif n == 127: n = struct.unpack('>Q', f.read(8))[0]
            mk = f.read(4) if h[1] & 128 else b''; d = f.read(n)
            if len(d) < n: raise ConnectionError('推送断了')
            if mk: d = bytes(b ^ mk[i % 4] for i, b in enumerate(d))
            if op == 8: raise ConnectionError('NapCat 把推送关了')
            if op == 9: _pong(s, d); continue
            if op not in (0, 1, 2): continue
            buf += d
            if not h[0] & 128: continue                                   # 一条分成几帧发的，等最后一帧
            j = json.loads(buf); buf = b''
            if j.get('retcode') == 1403: raise PermissionError('推送的 key 不对')
            on(j)
    finally: s.close()


def _pong(s, d):
    """回 NapCat 的 ping。发出去的帧按规矩要加掩码"""
    d = d[:125]; mk = os.urandom(4); s.sendall(bytes([0x8A, 128 | len(d)]) + mk + bytes(b ^ mk[i % 4] for i, b in enumerate(d)))


def nap(a=1.0, b=2.5): time.sleep(random.uniform(a, b))                   # 翻慢点，像人往上划


def _h(q): return hashlib.sha1(('qq:' + str(q)).encode()).hexdigest()[:16]


def keys():
    """QQ 号 → 人的编号。以前导出里见过的人沿用原来的编号，名字就不会变；没见过的用号码的哈希。文件里不存号码"""
    m = store.rj('uinmap.json', None)
    if m is None:
        m = {}
        for f in glob.glob(os.path.join(store.HERE, '..', 'data', 'raw', '*.json')):
            try:
                with open(f, encoding='utf-8') as h: j = json.load(h)
            except Exception: continue
            c = j.get('chatInfo') or {}
            if c.get('selfUin') and c.get('selfUid'): m[_h(c['selfUin'])] = c['selfUid']
            for x in j.get('messages') or []:
                s = x.get('sender') or {}
                if s.get('uin') and s.get('uid'): m[_h(s['uin'])] = s['uid']
        store.wj('uinmap.json', m)
    return lambda q: m.get(_h(q)) or 'q' + _h(q)[:12]


PIC = re.compile(r'^[0-9A-Fa-f]{32}\.(?:jpg|jpeg|png|gif|webp|bmp)$')


def _els(msg, key, depth=0):
    """OneBot 的消息段 → 导出里那种 elements，好用同一套 store._body 写成一行字。返回 (elements, 回复的哪条)"""
    els = []; rep = None
    for e in msg if isinstance(msg, list) else []:
        t, d = e.get('type'), e.get('data') or {}
        if t == 'text': els.append(dict(type='text', data=dict(text=d.get('text'))))
        elif t == 'at':                                                   # NapCat 的 @ 只给号码不给名字，名字等收的时候按编号换
            q = str(d.get('qq') or ''); els.append(dict(type='at', data=dict(uid='' if q == 'all' else key(q), uin=q, name='', atType=1 if q == 'all' else 0)))
        elif t == 'reply': rep = str(d.get('id') or '') or None
        elif t == 'image': els.append(dict(type='image', data=dict(subType='sticker' if str(d.get('sub_type')) == '1' or '表情' in str(d.get('summary') or '') else 'photo', f=str(d.get('file') or ''), u=str(d.get('url') or ''))))
        elif t in ('face', 'mface', 'poke', 'dice', 'rps'): els.append(dict(type='face'))
        elif t == 'json': els.append(dict(type='json', data=dict(content=d.get('data'))))
        elif t == 'forward':
            sub = d.get('content') or []
            els.append(dict(type='forward', data=dict(messageCount=len(sub), messages=[dict(sender=dict(name=(x.get('sender') or {}).get('card') or (x.get('sender') or {}).get('nickname') or ''), content=dict(elements=_els(x.get('message'), key, depth + 1)[0] if depth < 2 else [])) for x in sub])))
        elif t == 'video': els.append(dict(type='video'))
        elif t == 'record': els.append(dict(type='audio'))
        elif t == 'file': els.append(dict(type='file', data=dict(filename=d.get('file') or d.get('name') or '')))
        elif t == 'markdown': els.append(dict(type='markdown', data=dict(content=d.get('content') or '')))
    return els, rep


def history(gid, since, most=None, page=PAGE, tick=None):
    """从最新一条往回翻，翻过 since（毫秒）为止。most：最多翻几页，试的时候用；tick(翻到几点)：每页报一声，它回 True 就先停"""
    got = {}; anchor = None; n = 0
    while most is None or n < most:
        p = dict(group_id=str(gid), count=page, disable_get_url=True, parse_mult_msg=True)
        if anchor: p['message_seq'] = str(anchor); p['reverse_order'] = True   # 从这条往更早翻（不加这个是往新的翻）
        try: ms = call('get_group_msg_history', **p)['messages']
        except RuntimeError as e:
            if '不存在' in str(e) and not anchor: break                       # 这个群一条都没有
            raise                                                            # 翻到一半它不认上一页那条了（多半重启过）：算没拉成，回头重拉
        n += 1; new = [m for m in ms if m['message_id'] not in got]
        if not new: break
        for m in new: got[m['message_id']] = m
        old = min(new, key=lambda m: m['time'])
        if old['time'] * 1000 < since or tick and tick(old['time'] * 1000): break
        anchor = old['message_id']; nap()
    return sorted(got.values(), key=lambda m: (m['time'], int(m.get('real_seq') or 0)))


def tally(): return dict(nick=collections.defaultdict(collections.Counter), cardn=collections.defaultdict(collections.Counter), cnt=collections.Counter())


def _plain(t, people): return AT.sub(lambda m: (people.get(m.group(1)) or {}).get('n') or m.group(2), t)   # 引的原话里 @ 换成名字（@ 号本来就有）


def rows(hist, lo, hi, key, T, ctx=(), people=None, look=None):
    """一个群拉下来（或者推过来）的消息 → store 要的行，顺便记下谁叫什么。
    ctx：之前推过来的，认“回的哪条”用；look(QQ 消息号)：还认不出，就去库里查那条是谁发的"""
    byid = {str(m['message_id']): m for m in (*ctx, *hist)}; out = []; people = store.people() if people is None else people
    for m in hist:
        if not lo <= m['time'] * 1000 < hi: continue
        s = m.get('sender') or {}; u = key(s.get('user_id') or m.get('user_id'))
        if s.get('nickname'): T['nick'][u][s['nickname']] += 1
        if s.get('card'): T['cardn'][u][s['card']] += 1
        T['cnt'][u] += 1; els, rep = _els(m.get('message'), key)
        to = byid.get(rep) if rep else None
        if rep and not to and look:                                       # 回复时 QQ 自动带一个 @，回的那条不在手边，就按库里记的发信人认
            w = look(rep); a = next((e for e in els if w and e['type'] == 'at' and e['data']['uid'] == w), None)
            if a: els.remove(a)
        t, solid = store._body({'elements': els}, (to.get('sender') or {}).get('user_id') if to else None)   # 回复时自动带的 @ 不要
        if not t: continue
        r = dict(m=str(m['message_id']), u=u, ts=m['time'] * 1000, t=t, s=int(solid))
        im = [(e['data']['f'], e['data']['u'], int(e['data']['subType'] == 'sticker')) for e in els if e['type'] == 'image' and PIC.match(e['data'].get('f') or '')]
        if im: r['im'] = im                                               # 图：文件名（内容的 md5）、QQ 给的地址（过一阵会失效）、是不是表情
        if rep: r['rp'] = [rep, rep]; r['rq'] = store.flat(_plain(store._body({'elements': _els(to.get('message'), key)[0]}, None)[0], people))[:30] if to else ''
        out.append(r)
    return out


def fill(gid, key, T, rs):
    """被 @ 了、没说过话、以前也没见过的人：查一次群成员表拿名字。→ 查了没有"""
    people = store.people()
    need ={u for r in rs for u, _ in AT.findall(r['t']) if u and u not in T['cnt'] and u not in people}
    if not need: return False
    nap()
    for x in call('get_group_member_list', group_id=str(gid)) or []:
        u = key(x.get('user_id'))
        if u not in need: continue
        if x.get('nickname'): T['nick'][u][x['nickname']] += 1
        if x.get('card'): T['cardn'][u][x['card']] += 1
        T['cnt'].setdefault(u, 0)
    return True


def _ms(day, add=0): return int((dt.datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=store.TZ) + dt.timedelta(days=add)).timestamp() * 1000)


def who():
    """登着的号、好友备注、群列表。收记录、实时收、补拉都要"""
    key = keys(); me = key(call('get_login_info')['user_id']); nap()
    remark = {key(f['user_id']): f['remark'] for f in call('get_friend_list') if f.get('remark')}; nap()
    return dict(key=key, me=me, remark=remark, groups=[(str(g['group_id']), g.get('group_name') or '') for g in call('get_group_list')], t=time.time())


def one(gid, name, lo, hi, W, out=None, **kw):
    """拉一个群 lo 到 hi（毫秒）之间的，存进库 → (拉到几条, 新存了几条)。out：新存的行放这里；kw：给 history 的"""
    T = tally(); rs = rows(history(gid, lo, **kw), lo, hi, W['key'], T); fill(gid, W['key'], T, rs)
    return len(rs), store.keep([(gid, rs)], T['nick'], T['cardn'], W['remark'], T['cnt'], {W['me']}, {gid: name}, out=out)['new'] if rs else 0


def pull(days, say=print, only=None, since=None, tick=None, got=None):
    """拉这几天（本地时间）所有群的；since（毫秒）：改成从那时候拉到现在。only：只拉这几个群（群名或群号），补拉没拉成的用。
    tick(第几个, 一共几个)：报进度，它抛错就停；got(新存的行)：一个群存完就交出去"""
    lo, hi = (since, store.now_ms() + 3600000) if since else (_ms(min(days)), _ms(max(days), 1)); t0 = time.time()
    W = who(); gs = [(g, n) for g, n in W['groups'] if not only or g in only or n in only]; new = 0; bad = []; nap()
    for i, (gid, name) in enumerate(gs):
        if tick: tick(i, len(gs))
        o = []
        try: n, k = one(gid, name, lo, hi, W, o); new += k; say('%d/%d  %d 分钟  %s：%d 条' % (i + 1, len(gs), (time.time() - t0) / 60, name, n))
        except Exception as e: bad.append(name); say(re.sub(r'\d{6,}', '#', '%d/%d  %s：没拉成，%s' % (i + 1, len(gs), name, e)))
        if got and o: got(o)
        nap(2, 4)
    return dict(groups=len(gs), new=new, failed=bad, minutes=round((time.time() - t0) / 60))


def info():
    key = keys(); me = key(call('get_login_info')['user_id'])
    fs = call('get_friend_list'); gs = call('get_group_list')
    print('登着的是', '以前导出记录的那个号' if not me.startswith('q') else '一个导出里没见过的号')
    print('群 %d 个，好友 %d 个（有备注的 %d 个）' % (len(gs), len(fs), sum(1 for f in fs if f.get('remark'))))


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[:1] == ['看']: info()
    elif a[:1] == ['收'] and a[1:]: print(pull(a[1:]))
    else: print(__doc__)
