// daily-topic-bot 加的：左边栏多一个「简报」，点开从右边滑出群聊简报（仓库里 brief/ 那个网页，默认 http://127.0.0.1:8770）。
// 简报里点「定位到聊天」，这边就打开那个群、跳到那条消息。简报的「今天」有新的，「简报」按钮亮红点。聊天网页自己的程序没动：
// 不想要了，删掉这个文件和 index.html 里引它的那一行就还原了。改了这个文件，把 index.html 里 brief.js?v= 后面的日期换掉再刷新。
(() => {
  'use strict'
  const SRC = 'http://127.0.0.1:8770/?qq=1'
  const FROM = ['http://127.0.0.1:8770', 'http://localhost:8770']
  let li = null, drawer = null, frame = null, tip = null, toastEl = null, pillEl = null, ready = false, timer = 0

  // 聊天网页跟 NapCat 说话都走一条 WebSocket，这里在旁边听着：
  // · 它每次要某个群的聊天记录，标记里带着“这个群是第几次打开的”（gens），回来的标记对不上它就不认。「定位到聊天」塞记录给它得用同一个
  // · 自己问 NapCat 要记录用 qb_ 开头的标记，回来的自己拿走，不给它
  // · 正在看旧记录（win）时它往上翻，会从最新的重新拉一遍、把旧记录冲掉，所以那次不发，换成从最上面那条往前翻；
  //   这个群这时来的新消息也先不给它（不然接在旧记录后面，中间空一大截），往下翻接上最新的就都有了
  // · 平常往上翻也换一种问法（见 up）：它原来的问法翻到一定条数就翻不动了
  // · 它往上翻要来的一段回来时，先把画面稳住（见下面「稳住画面」）
  let sock = null, seq = 0, win = null, job = 0, genNow = ''
  const gens = {}, wait = new Map()
  const send0 = WebSocket.prototype.send
  WebSocket.prototype.send = function (d) {
    if (typeof d === 'string' && d.indexOf('"echo"') > 0) {
      if (sock !== this) hook(this)
      if (d.indexOf('getChatHistory') > 0 || d.indexOf('_msg_history"') > 0) {
        let j = null; try { j = JSON.parse(d) } catch (e) {}
        const k = j && j.params && /^send_getChatHistory(Fist)?_(\d+)$/.exec(j.echo || '')
        if (k) {
          const g = String(j.params.group_id)
          gens[g] = genNow = k[2]
          if (win && win.g === g && win.gen === k[2] && !k[1]) { if (win.raw) older(win); return }
          if (win) closeWin()                                                // 换了群、重新打开了：不看旧记录了
          if (!k[1]) return void up(d, j, k[2])
        } else if (j && /^get_(group|friend)_msg_history$/.test(j.action) && j.params && j.params.message_id && !/^send_/.test(j.echo || '')) {
          const q = quoteBack(j)
          if (!q) return
          d = JSON.stringify(q)
        }
      }
    }
    return send0.call(this, d)
  }
  // 点引用、要的那条没载入时，聊天网页会从最上面那条往前一段段找。照它的问法 NapCat 只会给最新的几条：平常是白问；
  // 看旧记录时还会把最新的几条接在旧记录后面，中间空一大截。改成从最上面那条往前要 100 条，连着最多找 5 段
  const quotes = new Map()
  let quoteAt = 0, quoteN = 0
  function quoteBack(j) {
    const now = Date.now(), w = win && win.raw && String(j.params.group_id) === win.g ? win : null
    if (now - quoteAt > 15000) quoteN = 0
    quoteAt = now
    if (++quoteN > 5) {                                                       // 找不到就停：告诉它没要到
      setTimeout(() => sock.onmessage({ data: JSON.stringify({ status: 'failed', retcode: 1, data: null, message: '没找到', wording: '没找到', echo: j.echo }) }), 0)
      return null
    }
    const { message_id, ...rest } = j.params
    if (w) quotes.set(j.echo, w)
    return { ...j, params: { ...rest, message_seq: message_id, reverse_order: true, count: 101 } }
  }
  function hook(ws) {
    sock = ws
    const on = ws.onmessage
    if (typeof on !== 'function' || on.qb) return
    const f = function (e) {
      const d = e && e.data
      if (typeof d === 'string') {
        if (d.indexOf('"qb_') > 0) {
          let j = null; try { j = JSON.parse(d) } catch (x) {}
          const w = j && wait.get(j.echo)
          if (w) { wait.delete(j.echo); return w(j) }
        }
        for (const [k, w] of quotes) if (d.indexOf('"' + k + '"') > 0) {   // 它点引用往前找来的：看旧记录的那份也记上
          quotes.delete(k)
          let j = null; try { j = JSON.parse(d) } catch (x) {}
          const ms = win === w && j && j.data && j.data.messages
          if (ms && ms.length) { const have = new Set(w.raw.map(x => String(x.message_id))); w.raw = ms.filter(x => !have.has(String(x.message_id))).concat(w.raw) }
        }
        if (win && (win.raw || win.prev) && d.indexOf('"echo"') < 0 && d.indexOf(win.g) > 0) {
          let j = null; try { j = JSON.parse(d) } catch (x) {}
          if (j && /^message/.test(j.post_type) && j.message_type === 'group' && String(j.group_id) === win.g) { win.late = (win.late || []).concat(j).slice(-200); return }
        }
        const k = d.lastIndexOf('"send_getChatHistory_')
        if (k > 0 && d.length - k < 400) hold(3000)
      }
      return on.call(this, e)
    }
    f.qb = 1
    ws.onmessage = f
  }

  const style = document.createElement('style')
  style.textContent = `
#qb-drawer{position:fixed;top:0;right:0;bottom:0;width:min(760px,calc(100vw - 75px));z-index:9000;display:flex;background:var(--color-bg,#f8f9fa);box-shadow:-6px 0 24px var(--color-shader,#72727240);transform:translateX(calc(100% + 32px));visibility:hidden;transition:transform .22s ease,visibility 0s .22s}
#qb-drawer.on{transform:none;visibility:visible;transition:transform .22s ease}
#qb-drawer iframe{flex:1;width:100%;height:100%;border:0;background:transparent}
#qb-tip{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:40px;text-align:center;font-size:15px;line-height:1.8;color:var(--color-font,#50534f);background:var(--color-bg,#f8f9fa)}
#qb-tip b{font-size:17px}
#qb-tip code{padding:1px 6px;border-radius:6px;background:var(--color-card-2,#e3e8ec)}
#qb-tip button{border:0;border-radius:8px;padding:6px 18px;font:inherit;color:#fff;background:var(--color-main,#606e7a);cursor:pointer}
#qb-toast{position:fixed;left:50%;bottom:32px;z-index:9100;transform:translateX(-50%);padding:8px 18px;border-radius:10px;font-size:14px;color:#fff;background:var(--color-main,#606e7a);box-shadow:0 4px 14px var(--color-shader,#72727240);opacity:0;pointer-events:none;transition:opacity .2s}
#qb-toast.on{opacity:1}
#qb-pill{position:fixed;z-index:8000;transform:translateX(-50%);display:flex;align-items:center;gap:10px;padding:5px 6px 5px 14px;border-radius:999px;font-size:13px;white-space:nowrap;color:var(--color-font,#50534f);background:var(--color-card,#fff);box-shadow:0 2px 12px var(--color-shader,#72727240)}
#qb-pill[hidden]{display:none}
#qb-pill button{border:0;border-radius:999px;padding:4px 12px;font:inherit;color:#fff;background:var(--color-main,#606e7a);cursor:pointer}
#qb-bar{position:relative}
#qb-bar.qb-dot::after{content:'';display:block;position:absolute;top:8px;right:calc(50% - 16px);width:8px;height:8px;border-radius:50%;background:#e5484d;box-shadow:0 0 0 2px var(--color-card,#fff)}
#qb-bar.qb-warn::after{content:'!';top:4px;right:calc(50% - 20px);width:15px;height:15px;font:700 11px/15px system-ui,sans-serif;color:#fff;text-align:center}
#msgPan .msglist-move{transition:none!important}
@media (prefers-reduced-motion:reduce){#qb-drawer,#qb-drawer.on,#qb-toast{transition:none}}
`
  document.head.append(style)

  // 一张纸、三行字，跟左边栏别的图标一样大小、一样颜色
  const ICON = '<svg class="svg-inline--fa" viewBox="0 0 512 512" aria-hidden="true" fill="currentColor" fill-rule="evenodd"><path d="M112 32h288a64 64 0 0 1 64 64v320a64 64 0 0 1-64 64H112a64 64 0 0 1-64-64V96a64 64 0 0 1 64-64zM144 136h224a24 24 0 0 1 0 48H144a24 24 0 0 1 0-48zM144 232h224a24 24 0 0 1 0 48H144a24 24 0 0 1 0-48zM144 328h128a24 24 0 0 1 0 48H144a24 24 0 0 1 0-48z"/></svg>'

  // 放在左边栏的齿轮上面。聊天网页重画左边栏时会把它弄掉，所以每秒看一眼，掉了再放回去
  function mount() {
    const ul = document.getElementById('side-bar')
    if (!ul || (li && li.parentNode === ul)) return
    if (!li) {
      li = document.createElement('li')
      li.id = 'qb-bar'
      li.title = '群聊简报'
      li.innerHTML = ICON + '<span>简报</span>'
      li.addEventListener('click', () => toggle())
    }
    const last = ul.lastElementChild
    ul.insertBefore(li, last && last.tagName === 'LI' && last !== li ? last : null)
  }
  mount()
  setInterval(mount, 1000)

  // 聊天网页自己有个提示框伸出右边 70px，弹窗时偶尔会把整页往左挤一截、左边栏被挡住。它本来就不该横着滚，挤了就推回来
  document.body.addEventListener('scroll', () => { if (document.body.scrollLeft) document.body.scrollLeft = 0 }, { passive: true })

  function build() {
    drawer = document.createElement('div')
    drawer.id = 'qb-drawer'
    drawer.setAttribute('role', 'dialog')
    drawer.setAttribute('aria-label', '群聊简报')
    frame = document.createElement('iframe')
    frame.title = '群聊简报'
    frame.src = SRC
    drawer.append(frame)
    document.body.append(drawer)
    waitReady()
  }

  // 简报网页开着的话，一打开就会打招呼；5 秒没动静，多半是没开
  function waitReady() {
    clearTimeout(timer)
    timer = setTimeout(() => { if (!ready) showTip() }, 5000)
  }
  function retry() { if (tip) { tip.remove(); tip = null } frame.src = SRC; waitReady() }
  function showTip() {
    if (tip) return
    tip = document.createElement('div')
    tip.id = 'qb-tip'
    tip.innerHTML = '<b>简报网页没开</b><div>先打开群聊简报（Mac 上双击 <code>brief/群简报.command</code>，<br>别的系统运行 <code>python3 brief/app.py</code>），开了以后点下面的按钮。</div><button type="button">再试一次</button>'
    tip.querySelector('button').onclick = retry
    drawer.append(tip)
  }
  // 一打开聊天网页就在后台把简报嵌好（先不显示），它才能告诉这边「今天」有没有新的。简报网页没开的话，每分钟再试一次
  setTimeout(() => { if (!drawer) build() }, 1500)
  setInterval(() => { if (drawer && !ready && !isOpen()) retry() }, 60000)

  function toggle(on) {
    if (on === undefined) on = !(drawer && drawer.classList.contains('on'))
    if (on && !drawer) build()
    if (!drawer) return
    if (on && !ready && !tip) retry()
    drawer.classList.toggle('on', on)
    if (li) li.classList.toggle('active', on)
    if (ready) say({ qun: on ? 'shown' : 'hidden' })
  }
  const say = m => { try { frame.contentWindow.postMessage(m, new URL(SRC).origin) } catch (e) {} }
  const isOpen = () => !!drawer && drawer.classList.contains('on')

  // 点简报外面任何地方、按 Esc，就收起来（点的东西照常生效）
  document.addEventListener('pointerdown', e => {
    if (isOpen() && !drawer.contains(e.target) && !(li && li.contains(e.target))) toggle(false)
  }, true)
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && isOpen()) toggle(false) })

  // 只听自己嵌进来的那个简报网页说话
  addEventListener('message', e => {
    if (!frame || e.source !== frame.contentWindow || !FROM.includes(e.origin)) return
    const d = e.data || {}
    if (d.qun === 'ready') {
      ready = true
      drawer.dataset.ready = '1'
      clearTimeout(timer)
      if (tip) { tip.remove(); tip = null }
      if (isOpen()) say({ qun: 'shown' })
    } else if (d.qun === 'close') toggle(false)
    else if (d.qun === 'open') goTo(String(d.g || ''), String(d.m || ''), String(d.name || ''), Number(d.t) || 0)
    else if (d.qun === 'dot' && li) {                                  // 红点：「今天」有新的；红色感叹号：QQ 掉线了、连不上 NapCat，收不到新消息
      const n = Math.max(0, parseInt(d.n, 10) || 0), w = String(d.warn || '').slice(0, 200)
      li.classList.toggle('qb-dot', n > 0 || !!w)
      li.classList.toggle('qb-warn', !!w)
      li.title = w ? '群聊简报：' + w : n ? '群聊简报（「今天」有 ' + n + ' 条新推送）' : '群聊简报'
    }
  })

  const sleep = ms => new Promise(f => setTimeout(f, ms))
  // 「列表」页里的那一项（不是「信息」页里的）
  const inList = g => [...document.querySelectorAll('[id="user-' + g + '"]')].find(e => !e.closest('#message-list-body,#group-assist-message-list-body'))

  // 聊天网页自己的两份状态：chat（开着哪个群、载入了哪些消息）、ui（是不是正在翻、还有没有更早的）
  function stores() {
    try { const s = document.getElementById('app').__vue_app__.config.globalProperties.$pinia._s; return { chat: s.get('chat'), ui: s.get('ui'), map: ((s.get('auth') || {}).jsonMap || {}).message_list } } catch (e) { return {} }
  }
  const opened = (chat, g) => !!(chat && chat.chatInfo && chat.chatInfo.show && String(chat.chatInfo.show.id) === g && chat.chatInfo.show.type === 'group')
  async function until(f, ms) { for (let t = 0; t < ms; t += 100) { if (f()) return true; await sleep(100) } return false }

  // 「定位到聊天」：打开那个群，跳到那条（t：那条几点发的，秒）。
  // NapCat 只记得最近大约 5000 条消息的编号（所有群加起来，忙的时候也就几个钟头），更早的直接问它会说“消息不存在”，
  // 只能从最新的往前一页页翻（一页 1000 条、不要图片地址，大约一秒一页），翻到了它就又记住了。
  // 找到以后要那条前面 30 条、后面 200 条，整段交给聊天网页。后面不够 200 条说明接上最新的了，之后跟平常一样；
  // 接不上就是在看旧记录（win）：下面浮一条“回到最新”，往上翻改成从最上面那条往前翻
  // 看旧记录时往上、往下翻都接着加载，最多留 KEEP 条
  const PAGE = 1000, PAGES = 30, BEFORE = 30, AFTER = 200, KEEP = 600
  async function goTo(g, m, name, t) {
    if (!/^\d+$/.test(g) || (m && !/^-?\d+$/.test(m))) return
    if (document.getElementById('sev_address')) return toast('先连上 QQ，再点「定位到聊天」')
    toggle(false)
    const my = ++job, { chat, ui } = stores()
    if (!chat || !ui) return oldWay(g, m, name)                              // 认不出聊天网页的状态（比如它升级了）：照老办法，只能跳到刚载入的 20 条里的
    const here = () => my === job && opened(chat, g)
    if (!opened(chat, g) || !gens[g]) {
      const el = await listItem(g)
      if (my !== job) return
      if (!el) return toast('QQ 里没找到' + (name ? '「' + name + '」' : '这个群'))
      const old = gens[g]
      el.click()                                                             // 跟手点一样，它会载入最新的 20 条
      if (!m) return
      await until(() => my !== job || (opened(chat, g) && gens[g] && gens[g] !== old && !ui.nowGetHistory && (chat.messageList.length > 0 || ui.loadHistoryFail)), 10000)
      if (!here()) return
      if (!gens[g] || gens[g] === old) return toast('聊天网页没打开这个群，再点一次「定位到聊天」试试')
    }
    if (!m) return
    if (chat.messageList.some(x => String(x.message_id) === m)) { const at = await shown(m, 2000); if (at && here()) return land(at) }   // 已经载入了
    const gen = gens[g], prev = win && win.raw && win.g === g && win.gen === gen ? win : null   // 本来就在看旧记录：没跳成就接着看那段
    const w = win = { g, gen, raw: null, prev }                              // 先占上：翻的时候它自己往上翻的请求不发
    if (!prev) pill('')
    const live = () => here() && win === w && gens[g] === gen && !!sock && sock.readyState === 1
    const quit = s => { if (win === w) { win = prev; if (prev) prev.late = (prev.late || []).concat(w.late || []); ui.nowGetHistory = false } if (my === job) toast(s || '') }
    let got = await around(g, m).catch(() => null)
    if (!got && live()) {
      const r = await scan(g, m, t, live)
      if (r !== true) return quit(r)
      got = await around(g, m).catch(() => null)
    }
    if (!live()) return quit()
    if (!got) return quit('没翻到那条，再点一次「定位到聊天」试试')
    if (!got.end) w.raw = got.msgs                                          // 从这会儿起，这个群来的新消息先不给聊天网页
    guard(); anc = null                                                      // 整段换掉：别再跟原来看着的那条，等 land 摆
    feed(gen, got.msgs)
    const at = await shown(m, 8000, live)
    await until(() => !ui.nowGetHistory || !live(), 3000)
    if (!live()) return quit()
    if (!at) { quit('没翻到那条，再点一次「定位到聊天」试试'); if (w.raw) { win = w; latest() } return }
    if (got.end) closeWin()
    else {
      const x = got.msgs.find(x => String(x.message_id) === m), ts = t || (x && x.time)
      pill(ts ? '在看 ' + when(ts) + ' 前后的聊天记录' : '在看以前的聊天记录')
    }
    land(at)
  }

  // 那条和它前面 BEFORE 条、后面 AFTER 条。NapCat 不记得这条的编号就抛错
  async function around(g, m) {
    const a = await ask({ group_id: Number(g), message_seq: m, count: BEFORE + 1, reverse_order: true })
    if (!a.some(x => String(x.message_id) === m)) return null
    const b = await ask({ group_id: Number(g), message_seq: m, count: AFTER + 1 })
    const have = new Set(a.map(x => String(x.message_id)))
    return { msgs: a.concat(b.filter(x => !have.has(String(x.message_id)))), end: b.length < AFTER + 1 }
  }

  // 从最新的往前一页页翻，翻到那条为止：翻到了回 true，没翻到回一句为什么
  async function scan(g, m, t, live) {
    let anchor = '', n = 0
    for (let i = 0; i < PAGES; i++) {
      const p = { group_id: Number(g), count: PAGE, disable_get_url: true, parse_mult_msg: false }
      if (anchor) Object.assign(p, { message_seq: anchor, reverse_order: true })
      let ms
      try { ms = await ask(p) } catch (e) { return live() ? '往上翻没成：' + e.message : '' }
      if (!live()) return ''
      if (ms.some(x => String(x.message_id) === m)) return true
      const first = ms[0]
      if (!first || String(first.message_id) === anchor) return '往上翻到头了，没找到那条'
      if (t && first.time < t - 60) return '那条消息找不到了，可能被撤回了'
      n += ms.length - (anchor ? 1 : 0)
      toast('往上翻聊天记录：翻了 ' + n + ' 条，到 ' + when(first.time) + ' 了' + (t ? '，要找的是 ' + when(t) + ' 的' : '') + '…', true)
      anchor = String(first.message_id)
      await sleep(200)
    }
    return '太早了，往上翻了 ' + PAGES * PAGE / 10000 + ' 万条还没到。看前后文请点简报里的「原文」'
  }

  // 自己问 NapCat 要一段聊天记录（只读的接口）
  function ask(p, action) {
    return new Promise((ok, no) => {
      if (!sock || sock.readyState !== 1) return no(new Error('没连上 NapCat'))
      const echo = 'qb_' + (++seq)
      const t = setTimeout(() => { wait.delete(echo); no(new Error('NapCat 半天没回')) }, 20000)
      wait.set(echo, j => {
        clearTimeout(t)
        if (j.status === 'ok' && j.data) ok(j.data.messages || [])
        else no(new Error(String(j.message || j.wording || '出错了')))
      })
      send0.call(sock, JSON.stringify({ action: action || 'get_group_msg_history', params: p, echo }))
    })
  }

  // 把一段记录当成聊天网页自己要来的交给它，它会整段换上（它自己往上翻也是整段换）。fist：当成刚打开这个群
  function feed(gen, msgs, fist) {
    const { ui } = stores()
    if (ui && !fist) ui.nowGetHistory = true
    sock.onmessage({ data: JSON.stringify({ status: 'ok', retcode: 0, data: { messages: msgs }, echo: 'send_getChatHistory' + (fist ? 'Fist_' : '_') + gen }) })
  }

  // 平常往上翻（群聊、私聊）。聊天网页原来问的是“最新的 N 条”，N 一次次加大、整段换掉；QQ 给到一定数就不再多给
  // （12-17 量过：有的私聊几十条、三百来条就停了），更早的明明有也翻不到。改成从最上面那条往前要 100 条，让它接在上面
  async function up(d, j, gen) {
    const { chat, ui, map } = stores(), { message_id, ...rest } = j.params, id = String(message_id || '')
    const back = { ...rest, message_seq: id, reverse_order: true, count: 101 }
    let ms = null
    if (ui && map && /^-?[1-9]\d*$/.test(id)) {
      try { ms = await ask(back, j.action) } catch (e) {                      // 这条的编号 NapCat 忘了（它只记最近 5000 条）：照原来的问法要一遍，它就又记住了
        try { await ask(rest, j.action); ms = await ask(back, j.action) } catch (e) {}
      }
    }
    if (gen !== genNow || win) return                                        // 换了聊天，或者点了「定位到聊天」
    if (!ms) return send0.call(sock, d)                                       // 还是不行：照它原来的办法
    const have = new Set(chat.messageList.map(x => String(x.message_id))), add = ms.filter(x => !have.has(String(x.message_id)))
    if (!add.length) { ui.canLoadHistory = false; ui.nowGetHistory = false; return }          // 真没有更早的了
    map.pagerType = 'incremental'                                            // 这一段是接上去，不是整段换
    try { feed(gen, add); await until(() => !ui.nowGetHistory || gen !== genNow, 5000) } finally { map.pagerType = 'full' }
  }

  // 看旧记录时往上翻：从最上面那条往前要 100 条，接在前面，整段再交给聊天网页
  async function older(w) {
    const { ui } = stores()
    if (w.busy) return
    w.busy = true
    try {
      const ms = await ask({ group_id: Number(w.g), message_seq: String(w.raw[0].message_id), count: 101, reverse_order: true })
      if (win !== w) return
      const have = new Set(w.raw.map(x => String(x.message_id))), add = ms.filter(x => !have.has(String(x.message_id)))
      if (!add.length) { if (ui) { ui.canLoadHistory = false; ui.nowGetHistory = false } return }
      w.raw = add.concat(w.raw).slice(0, KEEP)                               // 太长了就从下面去掉，往下翻时再要
      feed(w.gen, w.raw)
    } catch (e) { if (ui) ui.nowGetHistory = false; if (win === w) toast('往上翻没成：' + e.message) }
    finally { w.busy = false }
  }

  // 看旧记录时往下翻到快底了：从最下面那条往后要 200 条接上。没要满说明接上最新的了，之后跟平常一样
  async function newer(w) {
    if (w.busy) return
    w.busy = true
    try {
      const ms = await ask({ group_id: Number(w.g), message_seq: String(w.raw[w.raw.length - 1].message_id), count: AFTER + 1 })
      if (win !== w) return
      const have = new Set(w.raw.map(x => String(x.message_id))), add = ms.filter(x => !have.has(String(x.message_id)))
      const end = ms.length < AFTER + 1
      if (end) for (const x of w.late || []) if (!have.has(String(x.message_id)) && !add.some(y => y.message_id === x.message_id)) add.push(x)   // 问的这会儿刚来的
      if (add.length) {
        w.raw = w.raw.concat(add).slice(-KEEP)
        feed(w.gen, w.raw)
      }
      if (end) { closeWin(); const { ui } = stores(); if (ui) ui.canLoadHistory = true }
    } catch (e) { if (win === w) toast('往下翻没成：' + e.message) }
    finally { w.busy = false }
  }

  // 回到最新：要最新的 20 条，当成刚打开这个群交给聊天网页，再滚到底
  async function latest() {
    const w = win
    if (!w || !w.raw) return
    try {
      const ms = await ask({ group_id: Number(w.g), count: 20 })
      const { chat, ui } = stores()
      if (win !== w || !opened(chat, w.g) || gens[w.g] !== w.gen) return
      for (const x of w.late || []) if (!ms.some(y => y.message_id === x.message_id)) ms.push(x)
      closeWin()
      if (ui) ui.canLoadHistory = true
      guard(); anc = null; atEnd = true                                       // 从这会儿起跟着最底下，别再跟旧记录里那条
      feed(w.gen, ms, true)
      await sleep(400)
      const p = guard()
      if (p) { setTop(p, p.scrollHeight); grab() }
    } catch (e) { if (win === w) toast('没回去：' + e.message + '。到「列表」里点一下这个群也行') }
  }
  function closeWin() { win = null; pill('') }

  // 看旧记录时，聊天记录那一栏下边浮一条：在看几点的、回到最新
  function pill(s) {
    if (!pillEl) {
      if (!s) return
      pillEl = document.createElement('div')
      pillEl.id = 'qb-pill'
      pillEl.setAttribute('role', 'status')
      pillEl.innerHTML = '<span></span><button type="button">回到最新</button>'
      pillEl.querySelector('button').onclick = () => {
        if (win && !win.raw && win.prev) { job++; const p = win.prev; p.late = (p.late || []).concat(win.late || []); win = p; toast('') }   // 正往上翻找别的：不找了
        latest()
      }
      document.body.append(pillEl)
    }
    pillEl.hidden = !s
    if (s) { pillEl.firstChild.textContent = s; place() }
  }
  function place() {
    if (!pillEl || pillEl.hidden) return
    const pan = document.getElementById('msgPan')
    pillEl.style.visibility = pan && pan.offsetParent ? '' : 'hidden'
    if (!pan) return
    const r = pan.getBoundingClientRect()
    pillEl.style.left = Math.round(r.left + r.width / 2) + 'px'
    pillEl.style.top = Math.round(r.bottom - 48) + 'px'
  }
  setInterval(() => { guard(); if (win && win.raw && !opened(stores().chat, win.g)) closeWin(); place() }, 1000)   // 换了群就收起来；窗口变了跟着挪
  addEventListener('resize', place)

  const when = s => {
    const d = new Date(s * 1000), p = x => String(x).padStart(2, '0'), hm = p(d.getHours()) + ':' + p(d.getMinutes())
    return d.toDateString() === new Date().toDateString() ? hm : (d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + hm
  }
  async function shown(m, ms, ok) { let at = null; await until(() => !!(at = document.getElementById('chat-' + m)) || (ok ? !ok() : false), ms); return at }

  // 跟手点一样：到「列表」里找这个群（点完它自己会切回「信息」）
  async function listItem(g) {
    if (!inList(g)) { const bar = document.getElementById('bar-friends'); if (bar) bar.click() }
    let el = null
    for (let i = 0; i < 40 && !(el = inList(g)); i++) await sleep(50)
    if (!el) { const back = document.getElementById('bar-msg'); if (back) back.click() }
    return el
  }
  async function oldWay(g, m, name) {
    const el = await listItem(g)
    if (!el) return toast('QQ 里没找到' + (name ? '「' + name + '」' : '这个群'))
    if (m) el.dataset.jump = m
    el.click(); delete el.dataset.jump
  }

  // 稳住画面。聊天记录那一栏（#msgPan）里的内容变高变矮时（图载出来、往上往下加载、太长裁掉一段），正看着的那条该停在原处。
  // 浏览器自带的那套（overflow-anchor）Safari 没有；聊天网页就自己补，补得不准：每载出一张图就往下推一张图那么高（下面的图也推），
  // 往上翻载出一段后自己算一次位置（图还没载完）。结果画面往下跑一大截，刚载出来的反倒看不到。
  // 所以关掉浏览器那套，自己来：记着最上面露着的那条在整段内容里的高度，内容一变，它挪了多少，画面就跟着挪多少；
  // 在最底下时跟到底（看旧记录时不跟）。聊天网页补的那些不算：载图推的那下，还有载出一段以后 3 秒内它改的位置
  const ST = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollTop')
  let pan = null, anc = null, atEnd = true, holdTo = 0, easeTo = 0, mine = NaN, last = 0, high = 0, recent = []
  // mine：自己刚摆到的位置；last：内容变之前滚到哪；high：那时内容多高
  const held = () => Date.now() < holdTo
  // 是不是因为载出一张图往下推：推多少正好是那张图的高度
  const imgPush = v => { const now = Date.now(), d = v - ST.get.call(pan); recent = recent.filter(r => now - r.at < 8000 && r.img.isConnected); return d > 0 && recent.some(r => Math.abs(d - r.img.offsetHeight) <= 1) }
  const ro = new ResizeObserver(() => fix())
  const watch = () => { ro.disconnect(); for (const c of pan.children) ro.observe(c) }                // 盯着内容的高度
  function guard() {
    const p = document.getElementById('msgPan')
    if (!p || p === pan) return pan
    pan = p; anc = null; atEnd = true; holdTo = easeTo = 0; mine = NaN; last = ST.get.call(p); high = p.scrollHeight
    p.style.overflowAnchor = 'none'
    Object.defineProperty(p, 'scrollTop', { configurable: true, get() { return ST.get.call(this) }, set(v) {
      if (this === pan && (held() || (!atEnd && imgPush(v)))) return
      ST.set.call(this, v)
      if (this !== pan) return
      if (this.style.scrollBehavior === 'smooth') easeTo = Date.now() + 1000                          // 它在慢慢滚过去：这一秒内容变了先不摆，免得把它打断
      else last = ST.get.call(this)
    } })
    p.addEventListener('load', e => { if (e.target && e.target.tagName === 'IMG') recent = recent.concat({ img: e.target, at: Date.now() }).slice(-100) }, true)
    p.addEventListener('scroll', () => {
      const s = ST.get.call(p), moved = p.scrollHeight !== high
      if (Math.abs(s - mine) < 1) { last = s; atEnd = bottom(p) }                                     // 是自己刚摆的，不是人滚的：还按原来那条
      else if (moved && s < last && s >= p.scrollHeight - p.clientHeight - 1) {}                      // 内容一下子变短，浏览器自己往回收了：等 fix 按收之前的位置摆
      else {
        if (s < last - 1) atEnd = false
        last = s; mine = NaN
        if (moved) fix()
        const y = moved && anc ? anc.y - ST.get.call(p) : -1
        if (y < 0 || y >= p.clientHeight) grab(); else atEnd = bottom(p)                                 // 内容刚变、原来那条还看得见：不换，免得换成刚载出来、图还没出来的
      }
      more()
    }, { passive: true })
    for (const k of ['wheel', 'touchmove']) p.addEventListener(k, () => { mine = NaN }, { passive: true })
    new MutationObserver(watch).observe(p, { childList: true })
    watch()
    return p
  }
  const hold = ms => { if (guard()) holdTo = Math.max(holdTo, Date.now() + ms) }
  for (const k of ['pointerdown', 'keydown']) document.addEventListener(k, () => { holdTo = 0; mine = NaN }, true)   // 人点了、按键了：它接着要挪就让它挪

  const bottom = p => ST.get.call(p) + p.clientHeight >= p.scrollHeight - 20
  // 一条消息在整段内容里的高度。按排版算，不按画面上看到的算：聊天网页刚放上来的消息有一小段动画，那会儿画面上的位置不准
  const yOf = e => { let y = 0, x = e; while (x && x !== pan && pan.contains(x)) { y += x.offsetTop; x = x.offsetParent } return x === pan ? y : y - pan.offsetTop }
  // 记下第一条顶边露着的消息、它在整段内容里的高度，还有是不是在最底下。不用只露半截的那条：它自己的图一载出来，下面的就被推走了
  function grab() {
    const p = pan
    if (!p) return
    const s = ST.get.call(p), all = [...p.querySelectorAll('[id^="chat-"]')].filter(e => /^chat-\d+$/.test(e.id)), top = i => yOf(all[i]) - s
    atEnd = bottom(p); high = p.scrollHeight
    let lo = 0, hi = all.length - 1, k = -1
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (top(mid) + all[mid].offsetHeight > 0) { k = mid; hi = mid - 1 } else lo = mid + 1 }
    if (k >= 0 && top(k) < -1 && k + 1 < all.length && top(k + 1) < p.clientHeight) k++
    anc = k < 0 ? null : { id: all[k].id, y: yOf(all[k]) }
  }
  // 内容高度变了：那条在内容里挪了多少，画面就跟着挪多少。按变之前滚到的位置算：内容一下子变短时，浏览器会先自己往回收一截
  function fix() {
    const p = pan
    if (!p) return
    const s = ST.get.call(p)
    high = p.scrollHeight
    if (atEnd && !(win && win.raw)) { if (s + p.clientHeight < high - 1) setTop(p, high); return }
    const e = anc && document.getElementById(anc.id)
    if (!e || !p.contains(e)) return void (anc = null)
    const y = yOf(e), d = y - anc.y
    anc.y = y
    if (Math.abs(d) >= 1 && Date.now() >= easeTo) setTop(p, last + d)
  }
  function setTop(p, v) { const b = p.style.scrollBehavior; p.style.scrollBehavior = 'auto'; ST.set.call(p, v); p.style.scrollBehavior = b; mine = last = ST.get.call(p) }
  // 看旧记录时翻到离底下不到一屏半了：接着往下加载
  const more = () => { const p = pan; if (p && win && win.ready && !win.busy && ST.get.call(p) + p.clientHeight * 2.5 > p.scrollHeight) newer(win) }

  // 滚到那条（放在中间），闪一下。聊天网页载完一段会自己调一次滚动位置、还会重画一遍，所以等一会儿再摆、按编号重新找。
  // 之后图陆续载出来，上面的「稳住画面」会让它停在原处
  async function land(at) {
    const id = at.id
    await sleep(350)
    if (toastEl && toastEl.classList.contains('on') && toast.sticky) toastEl.classList.remove('on')
    const p = guard(), e = document.getElementById(id)
    if (!p || !e || !p.contains(e)) { if (e) { e.scrollIntoView({ block: 'center' }); flash(e) } return }
    hold(3000)
    anc = { id, y: yOf(e) }; atEnd = false
    setTop(p, anc.y - (p.clientHeight - e.offsetHeight) / 2)
    if (win) win.ready = true
    flash(e)
  }

  function flash(e) {
    e.style.transition = 'background 1s'
    e.style.background = 'rgba(0, 0, 0, 0.08)'
    setTimeout(() => { e.style.background = '' }, 1600)
  }

  function toast(t, sticky) {
    if (!t) { if (toastEl) toastEl.classList.remove('on'); return }
    if (!toastEl) {
      toastEl = document.createElement('div')
      toastEl.id = 'qb-toast'
      toastEl.setAttribute('role', 'status')
      document.body.append(toastEl)
    }
    toastEl.textContent = t
    toastEl.classList.add('on')
    clearTimeout(toast.t); toast.sticky = !!sticky
    toast.t = setTimeout(() => toastEl.classList.remove('on'), sticky ? 12000 : 2600)
  }
})()
