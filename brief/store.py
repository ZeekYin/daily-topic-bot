"""聊天记录：收进来、编号、翻出来。全在本地，不联网。

记录都存在 data/qun.db（SQLite，Python 自带，就一个文件）：
  msgs     一行一条消息：编号、群、哪天、QQ 消息号、谁、时间、内容、回复哪条、读过的话在哪一段
  groups   群：代号、群号、名字、看不看、编到第几条
  people   人：每人一个不重样的短名，有备注的算好友（★）
  reads    读过的一段一行：哪个群、哪天、几条、什么时候读的、主线一句
  notes    便签：读的时候记下的，一件事一行
  picks    「今天」：边聊边看挑出来叫你看的
  kv       杂项：补拉到哪了、「今天」看到哪了
换库以前的 data/msgs/*.jsonl、groups.json、people.json 留着当备份，不再读写。

  python3 -I store.py 导出的路径     收 QQChatExporter 导出的 JSON（zip、文件夹、单个文件都行）
同一条消息收两遍不会重复。
"""
import os, re, json, time, shutil, sqlite3, zipfile, contextlib, collections, unicodedata, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get('QUN_DATA') or os.path.join(HERE, 'data')
BAK = os.environ.get('QUN_BAK') or os.path.join(os.path.dirname(HERE), '备份', '每天')   # 每天自动备的一份，跟以前手动备的放一起
TZ = dt.datetime.now().astimezone().tzinfo                               # 这台电脑的时区

# 群代号：前 20 个群一个字母，再多用两个字母（U–Z 打头），够 164 个群。消息编号 = 代号 + 数字
CODES = list('ABCDEFGHIJKLMNOPQRST') + [a + b for a in 'UVWXYZ' for b in 'ABCDEFGHJKLMNPQRSTUVWXYZ']
GC = r'(?:[A-T]|[U-Z][A-Z])'
ID = re.compile(r'(?<![A-Za-z0-9])(%s)(\d{1,6})(?![A-Za-z0-9])' % GC)


def ids_in(t): return list(dict.fromkeys(a + b for a, b in ID.findall(t or '')))
def gof(x): return re.match(r'[A-Z]+', x).group(0)                        # 编号 → 群
def path(*a): return os.path.join(DATA, *a)


def rj(name, default):
    try:
        with open(path(name), encoding='utf-8') as f: return json.load(f)
    except FileNotFoundError: return default


def wj(name, obj):
    f = path(name); os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f + '.tmp', 'w', encoding='utf-8') as h: json.dump(obj, h, ensure_ascii=False, indent=1)
    os.replace(f + '.tmp', f)


# ---------- 库 ----------
# 库的样子，一版一段；老库打开时自动补上后面几版。
# 同一个群里 QQ 消息号和时间都一样，才算同一条。只看消息号不行：NapCat 的消息号是哈希出来的 31 位数，一个群攒久了会撞
UP = ['''create table if not exists msgs(id text primary key, g text not null, day text not null, m text not null, u text not null,
  ts integer not null, t text not null, s integer not null, re text, rq text);
create unique index if not exists msgs_once on msgs(g, m, ts);
create index if not exists msgs_day on msgs(day);
create table if not exists groups(code text primary key, j text not null);
create table if not exists people(k text primary key, j text not null)''',
      # 第 2 版，边聊边看用
      '''alter table msgs add column rd integer;
create table if not exists reads(id integer primary key, g text not null, day text not null, n integer not null, at integer not null, how text not null, main text);
create table if not exists notes(id text primary key, g text not null, day text not null, rd integer not null, v text not null);
create index if not exists notes_day on notes(day);
create table if not exists picks(k text primary key, day text not null, at integer not null, j text not null);
create table if not exists kv(k text primary key, v text not null)''',
      # 第 3 版，看图用：每条消息里的图（k=1 是表情），看过的图写的一句话（按文件名，一样的图只看一次）
      '''create table if not exists imgs(id text not null, i integer not null, f text not null, u text not null, k integer not null, primary key(id, i));
create index if not exists imgs_f on imgs(f);
create table if not exists caps(f text primary key, v text not null, at integer not null)''']
COLS = ('id', 'm', 'u', 'ts', 't', 's', 're', 'rq')                           # 跟以前 jsonl 里一行的字段一样
INS = 'insert into msgs (g, day, %s) values (?, ?, %s)' % (', '.join(COLS), ', '.join('?' * len(COLS)))
KEY = {'groups': 'code', 'people': 'k'}


def now_ms(): return int(time.time() * 1000)


def db(new=False):
    """开库，用完要关"""
    f = path('qun.db')
    os.makedirs(DATA, exist_ok=True); c = sqlite3.connect(f, timeout=60, isolation_level=None)
    if c.execute('pragma user_version').fetchone()[0] < len(UP):
        c.execute('pragma journal_mode=wal'); c.execute('begin immediate')
        try:
            v = c.execute('pragma user_version').fetchone()[0]                 # 拿到写锁再看一遍：别的进程可能刚补过
            for s in UP[v:]:
                for q in s.split(';'): c.execute(q)
            c.execute('pragma user_version=%d' % len(UP)); c.execute('commit')
        except BaseException: c.execute('rollback'); c.close(); raise
    return c


@contextlib.contextmanager
def writing(new=False):
    """写库：先拿写锁再读再写。两个进程同时写会排队，不会拿旧数盖新数"""
    c = db(new)
    try:
        c.execute('begin immediate'); yield c; c.execute('commit')
    except BaseException:
        if c.in_transaction: c.execute('rollback')
        raise
    finally: c.close()


def _dicts(c, table): return {k: json.loads(j) for k, j in c.execute('select * from %s order by rowid' % table)}     # 跟以前 json 文件里一样，顺序也一样
def _put(c, table, d, ks): c.executemany('insert into %s values (?, ?) on conflict(%s) do update set j = excluded.j' % (table, KEY[table]), [(k, json.dumps(d[k], ensure_ascii=False)) for k in ks])


def groups():
    with contextlib.closing(db()) as c: return _dicts(c, 'groups')


def people():
    with contextlib.closing(db()) as c: return _dicts(c, 'people')


def set_group(g, **kv):
    """改一个群的几项（名字、说明、看不看）。只改这几项，“编到第几条”照库里的，不会被内存里的旧数盖掉。返回改完的整条"""
    with writing() as c:
        r = c.execute('select j from groups where code = ?', (g,)).fetchone()
        if not r: raise KeyError('没有这个群：' + g)
        G = json.loads(r[0]); G.update(kv); _put(c, 'groups', {g: G}, [g])
    return G


def qq_of(x):
    """编号 → QQ 的消息号，「去群里」用"""
    with contextlib.closing(db()) as c: r = c.execute('select m from msgs where id = ?', (x,)).fetchone()
    return r[0] if r else ''


def get(k, default=None):
    with contextlib.closing(db()) as c: r = c.execute('select v from kv where k = ?', (k,)).fetchone()
    return json.loads(r[0]) if r else default


def put(k, v):
    with writing() as c: c.execute('insert into kv values (?, ?) on conflict(k) do update set v = excluded.v', (k, json.dumps(v, ensure_ascii=False)))


# ---------- 每天自动备一份 ----------
DAY = re.compile(r'\d{4}-\d\d-\d\d')


def backup(keep=7):
    """备一份：库（用 SQLite 自己的备份，正写着也不会备坏）、简报、主线、你点过的、问过的、设置、口味，
    放到 备份/每天/日期/，留最近 keep 份。今天备过了就不备 → 新备的文件夹，或者 None"""
    out = os.path.join(BAK, dt.datetime.now(TZ).strftime('%Y-%m-%d'))
    if os.path.exists(out): return None
    tmp = out + '.没备完'; shutil.rmtree(tmp, ignore_errors=True); os.makedirs(tmp)
    with contextlib.closing(db()) as c, contextlib.closing(sqlite3.connect(os.path.join(tmp, 'qun.db'))) as d: c.backup(d)
    for f in ('stories.json', 'likes.jsonl', 'marks.jsonl', 'asks.jsonl', 'auto.jsonl', 'uinmap.json'):
        if os.path.exists(path(f)): shutil.copy2(path(f), tmp)
    if os.path.isdir(path('briefs')): shutil.copytree(path('briefs'), os.path.join(tmp, 'briefs'))
    for f in ('设置.json', '口味.txt'):
        if os.path.exists(os.path.join(HERE, f)): shutil.copy2(os.path.join(HERE, f), tmp)
    os.replace(tmp, out)                                                     # 备完了才换上正式的名字，半路断了不会留下半份
    for x in sorted(x for x in os.listdir(BAK) if DAY.fullmatch(x))[:-keep]: shutil.rmtree(os.path.join(BAK, x), ignore_errors=True)
    return out


def backups():
    """备好的几份 → [(日期, 什么时候备的 ms)]，新的在前"""
    if not os.path.isdir(BAK): return []
    xs = sorted((x for x in os.listdir(BAK) if DAY.fullmatch(x) and os.path.exists(os.path.join(BAK, x, 'qun.db'))), reverse=True)
    return [(x, int(os.path.getmtime(os.path.join(BAK, x, 'qun.db')) * 1000)) for x in xs]


def last_ts():
    with contextlib.closing(db()) as c: return c.execute('select max(ts) from msgs').fetchone()[0] or 0


def per_day():
    with contextlib.closing(db()) as c: return dict(c.execute('select day, count(*) from msgs group by day'))


def sender(num, m):
    """这个群里这个 QQ 消息号是谁发的（人的编号）。认“回复时自动带的 @”用"""
    with contextlib.closing(db()) as c:
        r = c.execute("select u from msgs where m = ? and g = (select code from groups where json_extract(j, '$.num') = ?) order by ts desc limit 1", (str(m), str(num))).fetchone()
    return r[0] if r else None


def drop(num, m, within=3 * 86400000):
    """撤回：删掉这条（这个群、这个 QQ 消息号、最近 3 天的），引了它的便签和「今天」也拿掉。→ 删掉的编号"""
    with writing() as c:
        code = next((k for k, v in _dicts(c, 'groups').items() if str(v['num']) == str(num)), None)
        ids = [x for (x,) in c.execute('select id from msgs where g = ? and m = ? and ts >= ?', (code, str(m), now_ms() - within))] if code else []
        if not ids: return []
        q = ', '.join('?' * len(ids)); s = set(ids); days = [d for (d,) in c.execute('select distinct day from msgs where id in (%s)' % q, ids)]; dq = ', '.join('?' * len(days))
        c.execute('delete from msgs where id in (%s)' % q, ids); c.execute('update msgs set re = null where re in (%s)' % q, ids); c.execute('delete from imgs where id in (%s)' % q, ids)
        c.executemany('delete from notes where id = ?', [(k,) for k, v in c.execute('select id, v from notes where g = ? and day in (%s)' % dq, (code, *days)).fetchall() if s & set(ids_in(v.split('|')[0]))])
        c.executemany('delete from picks where k = ?', [(k,) for k, j in c.execute('select k, j from picks where day in (%s)' % dq, days).fetchall() if s & set(json.loads(j)['ids'])])
    return ids


# ---------- 图 ----------
def pics(ids, photo=True):
    """这些消息里的图 → {编号: [(文件名, 是不是表情, 看图写的一句话或者 None)]}，按在消息里的先后。photo：只要照片，不要表情"""
    ids = list(ids); out = collections.defaultdict(list)
    with contextlib.closing(db()) as c:
        for i in range(0, len(ids), 900):
            q = ids[i:i + 900]
            for x, f, k, v in c.execute('select imgs.id, imgs.f, imgs.k, caps.v from imgs left join caps on caps.f = imgs.f where imgs.id in (%s) order by imgs.id, imgs.i' % ', '.join('?' * len(q)), q):
                if not (photo and k): out[x].append((f, k, v))
    return dict(out)


def put_caps(d):
    """看过的图 {文件名: 一句话}。看不了的记空字，不再看"""
    with writing() as c: c.executemany('insert or replace into caps values (?, ?, ?)', [(f, v, now_ms()) for f, v in d.items()])


def ref(f):
    """一张图最近见到时的地址，和那条消息（QQ 消息号、群号）。地址过期了，拿后两样找 NapCat 要新的"""
    with contextlib.closing(db()) as c:
        return c.execute("select imgs.u, msgs.m, json_extract(groups.j, '$.num') from imgs join msgs on msgs.id = imgs.id join groups on groups.code = msgs.g where imgs.f = ? order by msgs.ts desc limit 1", (f,)).fetchone()


def with_caps(t, cs):
    """一条消息里的 [图]、[图×2] 换成 [图：看图写的一句话]，按先后一张对一张。没看过的照旧"""
    if not cs: return t
    it = iter(cs)
    def one(m):
        got = [c for c in (next(it, None) for _ in range(int(m.group(1) or 1))) if c]
        return '[图：%s]' % '｜'.join(got) if got else m.group(0)
    return re.sub(r'\[图(?:×(\d+))?\]', one, t)


# ---------- 读过的段、便签、「今天」 ----------
def save_read(g, day, ids, notes, mains, how):
    """读完一段：记一笔，存便签，这段的消息标上读过了。→ 这段的号"""
    with writing() as c:
        rd = c.execute('insert into reads (g, day, n, at, how, main) values (?, ?, ?, ?, ?, ?)', (g, day, len(ids), now_ms(), how, '\n'.join(mains) or None)).lastrowid
        c.executemany('update msgs set rd = ? where id = ?', [(rd, x) for x in ids])
        c.executemany('insert or ignore into notes values (?, ?, ?, ?, ?)', [(k, gof(k), day, rd, v) for k, v in notes.items()])
    return rd


def notes_of(days, after=0):
    """这几天记下的便签 → [(编号, 群, 一行, 先后)]，after：只要这个先后以后的；各段的主线 → [(群, 一句)]"""
    q = ', '.join('?' * len(days))
    with contextlib.closing(db()) as c:
        ns = c.execute('select id, g, v, rowid from notes where day in (%s) and rowid > ? order by rowid' % q, (*days, after)).fetchall()
        ms = [(g, l) for g, m in c.execute('select g, main from reads where day in (%s) and main is not null order by id' % q, days) for l in m.split('\n')]
    return ns, ms


def reads_of(day):
    """这天读了几段、几条 → {怎么读的: [段数, 条数]}"""
    with contextlib.closing(db()) as c: return {h: [a, b] for h, a, b in c.execute('select how, count(*), sum(n) from reads where day = ? group by how', (day,))}


def picks(day):
    """「今天」挑出来的，新的在前"""
    with contextlib.closing(db()) as c: return [dict(json.loads(j), k=k, at=at) for k, at, j in c.execute('select k, at, j from picks where day = ? order by at desc', (day,))]


def put_pick(day, k, at, j):
    with writing() as c: c.execute('insert into picks values (?, ?, ?, ?) on conflict(k) do update set at = excluded.at, j = excluded.j', (k, day, at, json.dumps(j, ensure_ascii=False)))


def flat(t): return re.sub(r'\s+', ' ', t or '').strip()
def mask(t):
    """要发出去的文字先遮掉 QQ 号、手机号、证件号"""
    return re.sub(r'(?<![A-Za-z0-9_/=.&?#%-])(?:\d{8,19}[Xx]?|1[3-9]\d[- ]\d{4}[- ]\d{4})(?![A-Za-z0-9_/])', '[号码]', t)


# ---------- 一条消息 → 一行字 ----------
def clean(n):
    n = unicodedata.normalize('NFKC', n or ''); w = 0; out = ''
    for c in n:
        if not (unicodedata.category(c)[0] in 'LN' or c in '_-.'): continue
        w += 2 if ord(c) > 0x2e80 else 1
        if w > 14: break
        out += c
    return out


def _card(d):
    try: c = json.loads(d['content'])
    except Exception: return '[卡片]'
    if not isinstance(c, dict): return '[卡片]'
    s = lambda x: x if isinstance(x, str) else ''      # 有的卡片这些字段不是字
    p = flat(s(c.get('prompt'))); url = ''; extra = ''
    meta = c.get('meta')
    for v in (meta.values() if isinstance(meta, dict) else ()):
        if isinstance(v, dict):
            url = s(v.get('qqdocurl')) or s(v.get('jumpUrl')) or url
            extra = s(v.get('address')) or s(v.get('desc')) or extra
            if s(v.get('name')) and s(v.get('address')): extra = v['name'] + ' ' + v['address']
    url = '' if url.startswith('mqqapi') else url.split('?')[0]; extra = flat(extra)
    return '[卡片 ' + (p + ((' ' + extra) if extra and extra not in p else ''))[:120] + ((' ' + url) if url else '') + ']'


def _forward(d, lim, depth):
    ms = d.get('messages') or []; parts = []
    for m in ms:
        t = _body(m.get('content') or {}, None, lim, depth + 1)[0] if depth < 2 else flat((m.get('content') or {}).get('text'))
        if t: parts.append(flat((m.get('sender') or {}).get('name') or '')[:10] + '：' + t)
    if not parts: parts = [flat(p) for p in d.get('preview') or []]
    return '[转发聊天记录%d条 %s]' % (d.get('messageCount') or len(ms), '｜'.join(parts)[:lim])


def _body(content, replied, lim=1500, depth=0):
    """→ (文字, 有没有实在内容)。@ 谁先记成 \\x01uid\\x02名字\\x03，等全部人名定了再换"""
    out = []; solid = False
    for e in content.get('elements') or []:
        t, d = e.get('type'), e.get('data') or {}
        if t == 'text':
            s = flat(d.get('text'))
            if s: out.append(s); solid = True
        elif t == 'at':
            if replied and str(d.get('uin')) == str(replied): replied = None; continue   # 回复时自动带上的 @
            out.append('@\x01%s\x02%s\x03 ' % (d.get('uid') or '', '全体成员' if d.get('atType') == 1 else clean(d.get('name') or '某人'))); solid = True
        elif t == 'image':
            if d.get('subType') == 'photo': out.append('[图]'); solid = True
            else: out.append('[表情]')
        elif t in ('face', 'market_face'): out.append('[表情]')
        elif t == 'json': out.append(_card(d)); solid = True
        elif t == 'forward': out.append(_forward(d, lim, depth)); solid = True
        elif t == 'video': out.append('[视频]'); solid = True
        elif t == 'audio': out.append('[语音%s]' % ('%s秒' % d['duration'] if d.get('duration') else '')); solid = True
        elif t == 'file': out.append('[文件 %s]' % d.get('filename', '')); solid = True
        elif t == 'wallet': out.append('[红包 %s]' % flat((((d.get('payload') or {}).get('receiver') or {}).get('title')) or '')); solid = True
        elif t == 'markdown': out.append('[机器人 %s]' % flat(re.sub(r'!?\[[^\]]*\]\([^)]*\)', '', d.get('content') or ''))[:80])
        elif t == 'av_record': out.append('[%s]' % flat(d.get('text')))
    s = re.sub(r'(\[表情\])+', '[表情]', ''.join(out))
    return re.sub(r'(\[图\]){2,}', lambda m: '[图×%d]' % (len(m.group(0)) // 3), s).strip(), solid


# ---------- 收一份导出 ----------
def _docs(src):
    """zip 直接读不解压，图片不碰"""
    def ok(j): return isinstance(j, dict) and isinstance(j.get('messages'), list) and isinstance(j.get('chatInfo'), dict)
    if os.path.isdir(src):
        for root, _, fs in os.walk(src):
            for f in sorted(fs):
                if not f.endswith('.json') or f == 'manifest.json': continue
                try:
                    with open(os.path.join(root, f), encoding='utf-8') as h: j = json.load(h)
                except Exception: continue
                if ok(j): yield j
    elif zipfile.is_zipfile(src):
        with zipfile.ZipFile(src) as z:
            for i in z.infolist():
                if not i.filename.endswith('.json') or i.filename.endswith('manifest.json') or '__MACOSX' in i.filename: continue
                try: j = json.loads(z.read(i))
                except Exception: continue
                if ok(j): yield j
    else:
        with open(src, encoding='utf-8') as h: j = json.load(h)
        if ok(j): yield j


def _row(x): return {k: v for k, v in zip(COLS, x) if v is not None}             # 库里一行 → 跟以前 jsonl 里一样的 dict


def _rows(day, c=None):
    q = 'select %s from msgs where day = ? order by rowid' % ', '.join(COLS)
    if c: return [_row(x) for x in c.execute(q, (day,))]
    with contextlib.closing(db()) as c: return [_row(x) for x in c.execute(q, (day,))]


def day_of(ts): return dt.datetime.fromtimestamp(ts / 1000, TZ).strftime('%Y-%m-%d')


def take(src, say=lambda s: None):
    """收一份导出，返回 {groups, new, days}"""
    got = []; mine = set()
    nick = collections.defaultdict(collections.Counter); cardn = collections.defaultdict(collections.Counter); remark = {}; cnt = collections.Counter()
    for j in _docs(src):                                                  # 一个群一个群读，读完只留要用的，省内存
        info = j['chatInfo']; ms = []
        if info.get('type') not in (None, 'group'): continue
        me = info.get('selfUid')
        for x in j['messages']:
            s = x.get('sender') or {}; u = s.get('uid') or '?'; els = (x.get('content') or {}).get('elements') or []
            if x.get('system') or x.get('type') == 'system':
                t = flat((x.get('content') or {}).get('text'))
                if '加入了群' in t or '公告' in t or '精华' in t: ms.append(dict(m=x['id'], u='系统', ts=x['timestamp'], t=t, s=0))
                continue
            n = s.get('nickname') or s.get('name') or ''
            if n and not n.isdigit(): nick[u][n] += 1
            if s.get('groupCard'): cardn[u][s['groupCard']] += 1
            if s.get('remark'): remark[u] = s['remark']
            cnt[u] += 1
            rep = next((e.get('data') or {} for e in els if e.get('type') == 'reply'), None)
            t, solid = _body(x['content'], rep.get('senderUin') if rep else None)
            if not t: continue
            r = dict(m=x['id'], u=u, ts=x['timestamp'], t=t, s=int(solid))
            if rep: r['rp'] = [rep.get('referencedMessageId'), rep.get('messageId')]; r['rq'] = flat(rep.get('content'))[:30]
            ms.append(r)
        if me: mine.add(me)
        if ms: got.append((str(info.get('peerUid')), ms)); say('读到 %d 个群' % len(got))
        del j
    return keep(got, nick, cardn, remark, cnt, mine)


def _replied(c, g, rp, ts):
    """回的是哪条：同一个群、QQ 消息号对得上、在它前面最近的那条"""
    ks = [str(k) for k in rp if k]
    if not ks: return None
    x = c.execute('select id from msgs where g = ? and m in (%s) and ts <= ? order by ts desc, rowid desc limit 1' % ', '.join('?' * len(ks)), (g, *ks, ts)).fetchone()
    return x[0] if x else None


def keep(got, nick, cardn, remark, cnt, mine, names=None, out=None):
    """收进来：起名、编号、存进库。got = [(群号, [消息])]；names = {群号: QQ 上的群名}，NapCat 拉的才有；out：新存进去的行放这里。
    整批在一个写锁里做完：别的进程同时在存、在改群名，都会排队，编号不会撞"""
    with writing() as db_:
        groups, people = _dicts(db_, 'groups'), _dicts(db_, 'people'); pt = set()          # pt：这回改了谁
        for u in mine:
            if people.get(u) != dict(n='我', f=0): people[u] = dict(n='我', f=0); pt.add(u)
        # 人名：先到先得，说话多的先挑；新加了备注的改叫备注
        used = {p['n'] for p in people.values()}
        for u, _ in cnt.most_common():
            p = people.get(u); fr = u in remark
            if p and (p['n'] == '我' or p['f'] or not fr): continue
            base = ''
            for c in ([remark[u]] if fr else []) + [n for n, _ in nick[u].most_common(2)] + [n for n, _ in cardn[u].most_common(2)]:
                base = clean(c)
                if base and not base.isdigit(): break
            if not base or base.isdigit(): base = '某人'
            n = base; k = 2
            while n in used: n = base + str(k); k += 1
            used.add(n); people[u] = dict(n=n, f=int(fr)); pt.add(u)
        def who(u): return ('★' if people[u]['f'] else '') + people[u]['n']
        def settle(t): return re.sub('\x01([^\x02]*)\x02([^\x03]*)\x03', lambda m: who(m.group(1)) if m.group(1) in people else m.group(2), t)
        # 编号
        code = {v['num']: k for k, v in groups.items()}; new = 0; days = set(); gt = set()      # gt：这回动了哪些群
        for num, ms in sorted(got, key=lambda x: -len(x[1])):
            if num not in code:
                c = next(c for c in CODES if c not in groups); code[num] = c; groups[c] = dict(num=num, name='', about='', look=1, next=1)
            c = code[num]; G = groups[c]; gt.add(c); ms.sort(key=lambda r: r['ts']); n = (names or {}).get(num)
            if n and n != G.get('qq'):                                    # QQ 上的群名（qq 记着上回见到的）。你在网页上改过的名字不动
                if not G['name'] or G['name'] in (G.get('qq'), n):
                    if G['name'] and G['name'] != n: G.setdefault('old', G['name'])
                    G['name'] = n
                G['qq'] = n
            seen = set(); pos = {}                                        # 这一批里编过号的；pos：QQ 消息号 → 编号
            for r in ms:
                if (r['m'], r['ts']) in seen or db_.execute('select 1 from msgs where g = ? and m = ? and ts = ?', (c, r['m'], r['ts'])).fetchone(): continue
                r['id'] = c + str(G['next']); G['next'] += 1; seen.add((r['m'], r['ts'])); pos[r['m']] = r['id']; r['t'] = settle(r['t']); rp = r.pop('rp', None)
                if rp:
                    to = pos.get(rp[0]) or pos.get(rp[1]) or _replied(db_, c, rp, r['ts'])
                    if to: r['re'] = to; r.pop('rq', None)
                d = day_of(r['ts']); days.add(d); new += 1
                db_.execute(INS, (c, d) + tuple(r.get(k) for k in COLS))
                for i, (f, u, k) in enumerate(r.pop('im', None) or []): db_.execute('insert or ignore into imgs values (?, ?, ?, ?, ?)', (r['id'], i, f, u, k))
                if out is not None: out.append(dict(r, g=c, day=d))
        _put(db_, 'groups', groups, gt); _put(db_, 'people', people, pt)
    return dict(groups=len(got), new=new, days=sorted(days))


# ---------- 翻 ----------
def _order(r): return (r['ts'], int(r['id'][len(r['g']):]))                 # 一个群里的先后：按时间，同一时间按编号


class Store:
    def __init__(self, keep=30, most=800000):
        """读最近 keep 天，最多 most 条（大约 800 MB 内存）"""
        with contextlib.closing(db()) as c:
            self.groups, self.people = _dicts(c, 'groups'), _dicts(c, 'people')
            f = c.execute("select v from kv where k = '起点'").fetchone()          # 从哪天起是每个群都收全了的。再早的只有追问时往前拉过的一两个群，用到再拿（more）
            per = dict(c.execute('select day, count(*) from msgs where day >= ? group by day', (json.loads(f[0]) if f else '',))); fs = sorted(per)
            self.days = []; n = 0; self.I = {}; self.by = collections.defaultdict(list); self.pos = {}; pool = {}
            def one(s): return pool.setdefault(s, s)                          # 一样的字只存一份，省内存
            for d in reversed(fs[-keep:]):
                n += per[d]
                if self.days and n > most: break
                self.days.insert(0, d)
            for d in self.days:
                for r in _rows(d, c): r = self._mk(r, d, one); self.I[r['id']] = r; self.by[r['g']].append(r)
            for x, rd in c.execute('select id, rd from msgs where rd is not null and day >= ?', (self.days[0] if self.days else '',)):
                if x in self.I: self.I[x]['rd'] = rd
            self.cap = {}                                                      # 编号 → 这条里每张照片看图写的一句话（没看过的是 None）
            for x, v in c.execute('select imgs.id, caps.v from imgs join msgs on msgs.id = imgs.id left join caps on caps.f = imgs.f where imgs.k = 0 and msgs.day >= ? order by imgs.id, imgs.i', (self.days[0] if self.days else '',)):
                if x in self.I: self.cap.setdefault(x, []).append(v or None)
            self.cap = {x: v for x, v in self.cap.items() if any(v)}
        for g, rs in self.by.items():
            rs.sort(key=_order)
            for i, r in enumerate(rs): self.pos[r['id']] = i
        for r in self.I.values():
            if r['re'] not in self.I: r['re'] = None
        self.friends = {p['n'] for p in self.people.values() if p['f']}
        self.members = {g: {r['who'] for r in rs} for g, rs in self.by.items()}

    def _mk(self, r, d, one=lambda s: s):
        """库里一行 → 内存里一条。rd：读过的话在哪一段"""
        t = dt.datetime.fromtimestamp(r['ts'] / 1000, TZ); p = self.people.get(r['u'])
        return dict(id=r['id'], g=one(gof(r['id'])), day=d, md=one(d[5:]), hm=one(t.strftime('%H:%M')), ts=r['ts'], who='系统' if r['u'] == '系统' else one(('★' if p['f'] else '') + p['n']) if p else '某人',
                    text=one(r['t']), re=r.get('re'), rq=r.get('rq'), solid=bool(r['s']), rd=r.get('rd'))

    # 实时收进来的、撤回的：不在原来的 dict、list 上改，改好一份新的再换上。别的线程正翻着旧的也不会乱
    def add(self, rows, groups=None, people=None, old=False):
        """old：往前拉来的，只给追问找，不算进 days（日期栏、日报、“手上有哪天到哪天的”都看 days）"""
        if groups is not None: self.groups = groups
        if people is not None: self.people = people; self.friends = {p['n'] for p in people.values() if p['f']}
        I = dict(self.I); new = collections.defaultdict(list)
        for r in rows:
            if r['id'] not in I: x = self._mk(r, r['day']); I[x['id']] = x; new[x['g']].append(x)
        if not new: return
        by = collections.defaultdict(list, self.by); pos = dict(self.pos); mem = dict(self.members)
        for g, xs in new.items():
            for x in xs:
                if x['re'] not in I: x['re'] = None
            by[g] = sorted(by[g] + xs, key=_order); mem[g] = mem.get(g, set()) | {x['who'] for x in xs}
            for i, r in enumerate(by[g]): pos[r['id']] = i
        self.I, self.by, self.pos, self.members = I, by, pos, mem
        if not old: self.days = sorted(set(self.days) | {x['day'] for xs in new.values() for x in xs})

    def more(self, g):
        """这个群在库里、没放进内存的（更早的），也拿进来 → 多了几条"""
        n = len(self.by[g])
        with contextlib.closing(db()) as c: rs = [dict(_row(x[1:]), day=x[0]) for x in c.execute('select day, %s from msgs where g = ? and day < ?' % ', '.join(COLS), (g, self.days[0]))]
        self.add(rs, old=True); return len(self.by[g]) - n

    def drop(self, ids):
        s = {x for x in ids if x in self.I}
        if not s: return
        I = dict(self.I); gs = {I.pop(x)['g'] for x in s}; by = collections.defaultdict(list, self.by); pos = dict(self.pos)
        for x in s: pos.pop(x, None)
        for g in gs:
            by[g] = [r for r in by[g] if r['id'] not in s]
            for i, r in enumerate(by[g]):
                pos[r['id']] = i
                if r['re'] in s: r['re'] = None
        self.I, self.by, self.pos = I, by, pos

    def name(self, g): return self.groups[g].get('name') or '群' + g
    def looked(self, days): return [g for g in self.by if self.groups[g].get('look', 1) and any(r['day'] in days for r in self.by[g])]
    def today(self, g, days): return [r for r in self.by[g] if r['day'] in days]

    def unread(self, g, day):
        """这个群这天还没读过的（不算光发表情的）。从后往前翻，翻到前一天就停"""
        out = []
        for r in reversed(self.by[g]):
            if r['day'] < day: break
            if r['day'] == day and r['solid'] and not r['rd']: out.append(r)
        return out[::-1]

    def line(self, x):
        """一条消息的完整一行，遮了号码，给模型看"""
        r = self.I[x]; rp = ''
        if r['re']: b = self.I[r['re']]; rp = ' 回%s(%s：%s)' % (b['id'], b['who'], b['text'][:24])
        elif r['rq']: rp = ' 回(%s)' % r['rq']
        return mask('%s %s %s %s%s：%s' % (r['id'], r['md'], r['hm'], r['who'], rp, with_caps(r['text'], self.cap.get(x))))

    def read(self, g, day): return self.lines(self.today(g, (day,)))

    def lines(self, rs):
        """通读用：合并同一个人连发的，去掉表情和复读"""
        out = []
        for r in rs:
            if not r['solid']: continue
            t = with_caps(re.sub(r'\[表情\]', '', r['text']).strip(), self.cap.get(r['id'])); t = re.sub(r'https?://\S{60,}', lambda m: m.group(0)[:60] + '…', t)
            if len(t) > 400: t = t[:400] + '…'
            if not t: continue
            last = out[-1] if out else None
            if last and last['who'] != r['who'] and not r['re'] and last['text'].split(' ／ ')[-1] == t and len(t) <= 20: last['rep'] = last.get('rep', 1) + 1; last['ts'] = r['ts']; continue
            if last and last['who'] == r['who'] and not r['re'] and r['ts'] - last['ts'] < 120000 and len(last['text']) < 200 and not last.get('rep'): last['text'] += ' ／ ' + t; last['ts'] = r['ts']; continue
            out.append(dict(r, text=t))
        ls = []; mark = None
        for r in out:
            hm = r['hm'][:4] + '0'; rp = ''
            if hm != mark: ls.append('——' + hm); mark = hm
            if r['re']:
                b = self.I[r['re']]; far = self.pos[r['id']] - self.pos[b['id']] > 25
                rp = '→' + b['who'] + (('「' + b['text'][:16] + '」') if far else '')
            elif r['rq']: rp = '→「' + r['rq'][:16] + '」'
            ls.append(mask('%s %s%s：%s%s' % (r['id'], r['who'], rp, r['text'], (' ×%d人' % r['rep']) if r.get('rep') else '')))
        return ls

    def near(self, x, b, f, upto=None):
        rs = self.by[gof(x)]; i = self.pos[x]
        return [r for r in rs[max(0, i - b):i + f + 1] if not upto or r['day'] <= upto]

    def to_me(self, days):
        """回我的、点我名的。代码找，不靠模型"""
        out = []
        for g in self.by:
            for r in self.today(g, days):
                if r['who'] != '我' and r['solid'] and ((r['re'] and self.I[r['re']]['who'] == '我') or re.search(r'@我(?![\w一-鿿])', r['text'])): out.append(r['id'])
        return sorted(out, key=lambda x: self.I[x]['ts'])


if __name__ == '__main__':
    import sys
    a = sys.argv[1:]
    print(take(a[0], print))
