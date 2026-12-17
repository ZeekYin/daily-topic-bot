"""唯一的联网出口。
默认走 OpenCode Go：一次只发一个请求，两次之间随机歇 2–5 秒；限流就等 30 秒、2 分钟、5 分钟，还不行就停。
换别家的接口、换密钥，在网页的「设置」里填；一次发几个、歇几秒，改 设置.json 里的“同时几个”“歇几秒”。
发出去的只有文字，号码已经遮掉；密钥只在这里读，从不打印。问过的存在 data/cache，不花第二遍钱。"""
import os, re, json, time, random, uuid, fcntl, hashlib, threading, collections, urllib.request, urllib.error, http.client, socket
import store

HERE = os.path.dirname(os.path.abspath(__file__))
SET = {'接口': 'https://opencode.ai/inference/go/openai/v1/chat/completions', '密钥文件': '../secrets/model.env', '模型': 'deepseek-v4.1-flash',
       '同时几个': 1, '歇几秒': [2, 5], '一次最多几美元': 1.5, '记多少天': 30, '端口': 8770,
       '边聊边看': True, '识图': False, '高峰也读': True, '一天最多几美元': 1, '每天几点出': 3,
       '每日推送上限': 10, '推送好友近况': True, '参考浏览记录': True}
_f = os.path.join(HERE, '设置.json'); _mt = [0]


def reload():
    """设置.json 改过就重读。边聊边看那几项每分钟看一次，改了不用重开"""
    if os.path.exists(_f) and os.path.getmtime(_f) != _mt[0]:
        with open(_f, encoding='utf-8') as h: SET.update(json.load(h))
        _mt[0] = os.path.getmtime(_f)


reload()
PRICE = dict(入=0.15, 缓存=0.003, 出=0.6)                                # 美元/百万 token，接口没报价格时用（DeepSeek 官方平时价）
SESSION = str(uuid.uuid4())


class Stop(Exception): pass
class Bad(Stop): pass                                                     # 接口不接这一个请求（内容审核、太长）：跳过这一个，别的照旧


def meter(limit=None): return dict(calls=0, hit=0, inp=0, cached=0, out=0, usd=0.0, sec=0.0, max=limit or SET['一次最多几美元'], by={})


# 每天花了多少（美元，只算真发出去的，问过的不算）。开的时候从 calls.jsonl 里数今天的，之后边花边加
SPENT = collections.Counter()
def today(): return time.strftime('%Y-%m-%d')
def spent(): return SPENT[today()]


def spent_by():
    """今天的钱花在哪了 → {用途: 美元}（设置面板用），从 calls.jsonl 里现数"""
    f = store.path('calls.jsonl'); d = today(); out = collections.Counter()
    if not os.path.exists(f): return out
    with open(f, encoding='utf-8') as h:
        for l in h:
            if d not in l: continue
            try: j = json.loads(l)
            except ValueError: continue
            if j.get('d') == d and not j.get('hit'): out[j.get('stage') or '别的'] += j.get('usd') or 0
    return out


def _count():
    f = store.path('calls.jsonl'); d, md = today(), time.strftime('%m-%d')
    if not os.path.exists(f): return
    with open(f, encoding='utf-8') as h:
        for l in h:
            try: j = json.loads(l)
            except ValueError: continue
            if not j.get('hit') and (j.get('d') == d or ('d' not in j and str(j.get('t', '')).startswith(md))): SPENT[d] += j.get('usd') or 0


_count()


def _key():
    p = os.path.join(HERE, os.path.expanduser(SET['密钥文件']))
    if os.path.exists(p):
        with open(p, encoding='utf-8') as h:
            for l in h:
                l = l.strip()
                if not l or l.startswith('#'): continue
                v = (l.split('=', 1)[1] if '=' in l else l).strip().strip('"').strip("'")
                if v: return v
    raise Stop('还没有密钥，去「设置」里填上')


def keep(key):
    """网页上填的密钥：单独存一个只有你能读的文件，不进 设置.json（那个每天会备份）。原来的密钥文件不动 → 存在哪"""
    f = '../secrets/model.env'; p = os.path.join(HERE, f); os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
    with open(os.open(p + '.tmp', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as h: h.write('MODEL_API_KEY=' + key + '\n')
    os.replace(p + '.tmp', p); return f


def _http(body, url='', key=''):
    H = {'Authorization': 'Bearer ' + (key or _key()), 'Content-Type': 'application/json', 'User-Agent': 'notes-agent/0.1', 'x-opencode-session': SESSION}
    text, reason, calls, usage, finish = [], [], {}, None, None
    with urllib.request.urlopen(urllib.request.Request(url or SET['接口'], data=json.dumps(body, ensure_ascii=False).encode(), headers=H), timeout=300) as f:
        for line in f:
            line = line.decode('utf-8', 'replace').strip()
            if not line.startswith('data:'): continue
            p = line[5:].strip()
            if p == '[DONE]': break
            j = json.loads(p)
            if j.get('error'): raise RuntimeError('接口报错 ' + json.dumps(j['error'], ensure_ascii=False)[:200])
            if j.get('usage'): usage = j['usage']
            for c in j.get('choices') or []:
                d = c.get('delta') or {}
                if d.get('content'): text.append(d['content'])
                if d.get('reasoning_content') or d.get('reasoning'): reason.append(d.get('reasoning_content') or d.get('reasoning'))
                for tc in d.get('tool_calls') or []:
                    e = calls.setdefault(tc.get('index', 0), {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                    if tc.get('id'): e['id'] = tc['id']
                    fn = tc.get('function') or {}
                    if fn.get('name'): e['function']['name'] = fn['name']
                    if fn.get('arguments'): e['function']['arguments'] += fn['arguments']
                if c.get('finish_reason'): finish = c['finish_reason']
    if finish is None: raise RuntimeError('没有正常结束')
    u = usage or {}; inp = u.get('prompt_tokens') or 0; cached = (u.get('prompt_tokens_details') or {}).get('cached_tokens') or u.get('prompt_cache_hit_tokens') or 0; out = u.get('completion_tokens') or 0
    usd = (u.get('opencode') or {}).get('list_cost')
    if usd is None: usd = ((inp - cached) * PRICE['入'] + cached * PRICE['缓存'] + out * PRICE['出']) / 1e6     # 接口报的就是美元
    return dict(text=''.join(text), reason=''.join(reason), calls=[calls[k] for k in sorted(calls)], finish=finish, usage=dict(inp=inp, cached=cached, out=out, usd=usd))


_gate = threading.BoundedSemaphore(max(1, SET['同时几个']))
_tally = threading.Lock()
BADS = [0]                                                                # 接口连着几次说不接：到 3 次就不是那一段的事了
HURRY = []                                                                # 有人在等追问的答案：出简报的先让一让


def _send(body, patient, **to):
    waits = [30, 120, 300] if patient else [5]
    for n in range(len(waits) + 1):
        while patient and HURRY: time.sleep(0.3)
        with _gate:
            os.makedirs(store.DATA, exist_ok=True); lk = open(os.path.join(HERE, '.lock'), 'a')
            try:
                if SET['同时几个'] <= 1: fcntl.flock(lk, fcntl.LOCK_EX)           # 开了两个窗口也只有一个在发
                time.sleep(max(0, os.path.getmtime(lk.name) + random.uniform(*SET['歇几秒']) - time.time()))
                t0 = time.time()
                try:
                    r = _http(body, **to); r['usage']['sec'] = round(time.time() - t0, 1); BADS[0] = 0; return r
                except urllib.error.HTTPError as e:
                    msg = 'HTTP %d %s' % (e.code, e.read().decode('utf-8', 'replace')[:200])
                    if e.code in (400, 413, 422):                         # 多半是这一段的事（内容审核、太长）：跳过这一段；连着 3 段都这样，就是接口本身的事
                        BADS[0] += 1
                        if BADS[0] < 3: raise Bad('接口不接这一段：' + msg)
                    if e.code in (400, 401, 402, 403, 404, 413, 422): raise Stop('接口不接这个请求：' + msg)
                except (urllib.error.URLError, http.client.HTTPException, socket.timeout, ConnectionError, RuntimeError, json.JSONDecodeError) as e:
                    msg = '%s %s' % (type(e).__name__, str(e)[:160])
                finally: os.utime(lk.name)
            finally: lk.close()
        if n < len(waits): time.sleep(waits[n])
    raise Stop('接口连着几次没成：' + msg)


def _body(messages, think='off', cap=16000, tools=None, choice=None, k=0):
    """→ 要发的, 存在哪"""
    body = {'model': SET['模型'], 'messages': messages, 'max_tokens': cap, 'stream': True, 'stream_options': {'include_usage': True}}
    if think == 'off': body['thinking'] = {'type': 'disabled'}
    else: body['reasoning_effort'] = think
    if tools: body['tools'] = tools
    if choice: body['tool_choice'] = choice
    h = hashlib.sha1(json.dumps([body, k], ensure_ascii=False).encode()).hexdigest()
    return body, store.path('cache', h[:2], h + '.json')


def known(text, **kw): return os.path.exists(_body([{'role': 'user', 'content': text}], **kw)[1])      # 问过没有：问过就不花钱


def talk(stage, messages, think='off', cap=16000, tools=None, choice=None, k=0, m=None, patient=True):
    body, f = _body(messages, think, cap, tools, choice, k); hit = os.path.exists(f)
    if hit:
        with open(f, encoding='utf-8') as g: r = json.load(g)
    else:
        if m and m['usd'] >= m['max']: raise Stop('达到预算上限（已用 %.2f 美元），已停止。可在「设置」中调整' % m['usd'])
        r = _send(body, patient); os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, 'w', encoding='utf-8') as g: json.dump(r, g, ensure_ascii=False)
    u = r['usage']
    if m is not None:
        with _tally:
            b = m['by'].setdefault(stage, dict(calls=0, inp=0, cached=0, out=0, usd=0.0, sec=0.0)); m['hit'] += hit
            for x in (m, b):
                x['calls'] += 1; x['full'] = x.get('full', 0) + (u.get('usd') or 0)            # full：全从头跑要花多少
                if not hit:
                    for q in ('inp', 'cached', 'out', 'sec', 'usd'): x[q] += u.get(q) or 0
    if not hit:
        with _tally: SPENT[today()] += u.get('usd') or 0
    with open(store.path('calls.jsonl'), 'a', encoding='utf-8') as g: g.write(json.dumps(dict(d=today(), t=time.strftime('%m-%d %H:%M:%S'), stage=stage, think=think, hit=hit, finish=r['finish'], **u), ensure_ascii=False) + '\n')
    return r


DOT = 'iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAIAAAD8GO2jAAAAJklEQVR42u3NMQ0AAAwDoPo33arYsQQMkB6LQCAQCAQCgUAg+BIMi1X0ptsIcT0AAAAASUVORK5CYII='      # 32×32 的白图


def trial(url, model, key):
    """换接口、模型、密钥之前，先拿新的问一句最短的；识图开着就带上一张小图 → 哪里不对，通了就是空的"""
    c = '回我一个“好”字。'
    if SET.get('识图'): c = [{'type': 'text', 'text': c}, {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + DOT}}]
    body = dict(_body([{'role': 'user', 'content': c}], cap=20)[0], model=model); HURRY.append('试')
    try: _send(body, False, url=url, key=key); return ''
    except Stop as e: t = str(e).replace(key, '…') if key else str(e)
    finally: HURRY.remove('试')
    c = re.search(r'HTTP (\d+)', t)
    return {'400': '模型不接受这个请求' + ('，可能不支持图片（识图已打开）' if SET.get('识图') else ''), '401': '密钥不对', '403': '密钥不对，或者没开通', '402': '账户里没钱了', '404': '地址或者模型名不对', '429': '这家说太频繁了，等会儿再试'}.get(c[1] if c else '', '连不上这个地址' if 'URLError' in t else '') or t[:160]


def ask(stage, text, **kw): return talk(stage, [{'role': 'user', 'content': text}], **kw)
