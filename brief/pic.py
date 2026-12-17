"""图：网页上看图、模型看图都从这拿。
QQ 给的图片地址过一阵就失效，失效了就找 NapCat 要那条消息，里面的地址是新的（只用读的接口）。
网页上看过的图存在 data/img 里，30 天没动的自己删；给模型看的不存，看完就扔。"""
import os, time, hashlib, tempfile, subprocess, urllib.request
import store, napcat

MAX = 15 << 20                                                             # 超过 15 MB 的不下


def kind(b):
    """看开头几个字节认是什么图 → content-type，不是图就 None"""
    if b[:3] == b'\xff\xd8\xff': return 'image/jpeg'
    if b[:8] == b'\x89PNG\r\n\x1a\n': return 'image/png'
    if b[:6] in (b'GIF87a', b'GIF89a'): return 'image/gif'
    if b[:4] == b'RIFF' and b[8:12] == b'WEBP': return 'image/webp'
    if b[:2] == b'BM': return 'image/bmp'
    return None


def where(f): return store.path('img', f[:2].lower(), f)


def _down(u):
    if not u.startswith(('https://', 'http://')): return None
    with urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20) as r: b = r.read(MAX + 1)
    return b if len(b) <= MAX and kind(b) else None


def fetch(f):
    """→ 这张图的内容，下不下来就 None。存过的直接读"""
    if not napcat.PIC.match(f or ''): return None
    p = where(f)
    if os.path.exists(p):
        with open(p, 'rb') as h: return h.read()
    r = store.ref(f)
    if not r: return None
    u, m, num = r; b = None
    try: b = _down(u)
    except Exception: pass
    if b is None:                                                          # 地址过期了：找 NapCat 要这条消息，用新地址再下一次
        try:
            x = napcat.call('get_msg', message_id=m) or {}
            nu = next((s['data'].get('url') for s in x.get('message') or [] if s.get('type') == 'image' and (s.get('data') or {}).get('file') == f), None)
            if nu: b = _down(nu)
        except Exception: pass
    return b


def keep(f):
    """网页要看的：下下来存好 → 存在哪，下不下来就 None"""
    p = where(f)
    if os.path.exists(p): os.utime(p); return p
    b = fetch(f)
    if b is None: return None
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + '.tmp', 'wb') as h: h.write(b)
    os.replace(p + '.tmp', p); return p


def small(f, side=1024):
    """给模型看的：长边缩到 side 像素以内，转成 JPEG（用 macOS 自带的 sips）→ (内容, content-type)，不行就 None"""
    b = fetch(f)
    if b is None: return None
    with tempfile.TemporaryDirectory() as d:
        i, o = os.path.join(d, 'in'), os.path.join(d, 'out.jpg')
        with open(i, 'wb') as h: h.write(b)
        try:
            g = subprocess.run(['sips', '-g', 'pixelWidth', '-g', 'pixelHeight', i], capture_output=True, text=True, timeout=30).stdout
            wh = [int(x.split()[-1]) for x in g.splitlines() if 'pixel' in x]
            cmd = ['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '75'] + (['-Z', str(side)] if wh and max(wh) > side else []) + [i, '--out', o]
            subprocess.run(cmd, capture_output=True, timeout=60, check=True)
            with open(o, 'rb') as h: j = h.read()
            if kind(j) == 'image/jpeg': return j, 'image/jpeg'
        except Exception: pass
    t = kind(b)                                                            # 没有 sips（比如以后放进容器里）：不大的原图直接给
    return (b, t) if t in ('image/jpeg', 'image/png', 'image/webp', 'image/gif') and len(b) < (3 << 20) else None


def prune(days=30):
    """网页看过的图，30 天没再看的删掉"""
    top = store.path('img'); cut = time.time() - days * 86400; n = 0
    for d, _, fs in os.walk(top):
        for f in fs:
            p = os.path.join(d, f)
            try:
                if os.path.getmtime(p) < cut: os.remove(p); n += 1
            except OSError: pass
    return n


def same(f, b): return hashlib.md5(b).hexdigest().upper() == f[:32].upper()
