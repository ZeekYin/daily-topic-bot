# daily-topic-bot · 群聊简报

让模型替你看 QQ 群。

- **今天**：白天边收边分析，值得看的推送到「今天」，一天最多几条（默认 10）：有人找你、好友出了事、有截止时间的、好几个群都在传的大事。
- **日报**：每天夜里生成前一天的日报，挑过、查过：跟进中的主线、当天的新事、好友近况。
- **提问、追问**：问“后来怎么样了”“谁先说的”，它去记录里翻，答案带原文；记录里没有，会问你要不要从 QQ 拉取更早的。
- **网页版 QQ**：本仓库是 [Stapxs QQ Lite](https://github.com/Stapxs/Stapxs-QQ-Lite-2.0) 的 fork，左边栏多一个「简报」按钮，日报里点“定位到聊天”就跳到那条消息。

## 里面有什么

| 位置 | 是什么 |
|---|---|
| `brief/` | 群聊简报：Python，只用自带的库，本机网页 http://127.0.0.1:8770 |
| `brief/使用说明.md` | 每天怎么用、设置、出问题怎么办、从备份恢复 |
| `brief/tests/` | 假数据上的复现脚本（断线补拉、接口拒绝、夜里重试、推送上限……） |
| `src/renderer/public/brief.js` | 网页版 QQ 里的「简报」按钮 |
| `deploy/` | NapCat 和网页版 QQ 的 docker compose 例子 |
| 其余 | Stapxs QQ Lite 3.5.2 的源码，原说明见 [README.stapxs.md](README.stapxs.md) |

## 要准备什么

- 一台 Mac。只在 Mac 上跑过；别的系统应该也能跑，只是识图时不缩图（多花一点钱）。
- Docker（作者用 colima）。
- NapCat：在 Docker 里跑一个真 QQ，登你自己的号。NapCat 官方仓库 2026-11 已经清空，镜像要自己找；作者在 4.18.42 上测过。理论上支持 OneBot 11、带 `get_group_msg_history` 的实现都行，但没试过。
- Python 3（作者用 3.13）。
- 一个 OpenAI 格式的模型接口和密钥。作者用的是 OpenCode Go 的 deepseek-v4.1-flash。
- 只在编译网页版 QQ 时要：Node 22 和 Yarn。

## 装

1. 拉代码（子模块是网页版 QQ 要的表情和界面库）：

   ```bash
   git clone --recurse-submodules https://github.com/ZeekYin/daily-topic-bot.git
   ```

2. 开 NapCat：把 `deploy/.env.example` 复制成 `deploy/.env`，填上 NapCat 的镜像，然后在 `deploy/` 里运行 `docker compose up -d napcat`。打开 http://127.0.0.1:6099 扫码登录。在 NapCat 网页后台加一个 HTTP 服务端（端口 3000）和一个 WebSocket 服务端（端口 3001），各设一个 token。
3. 把 `deploy/napcat.env.example` 复制成仓库根目录的 `secrets/napcat.env`，填上那两个 token。
4. 开群聊简报：Mac 上双击 `brief/群简报.command`，别的系统运行 `python3 brief/app.py`，浏览器会打开 http://127.0.0.1:8770。第一次打开，「设置 → 模型」排在最上面：填接口地址、模型名、密钥，它先发一条测试，通了才换上。之后新消息会自动收进来；以前的消息在「设置 → 数据 → 历史记录」里拉。
5. 网页版 QQ（可选，但基本要用：NapCat 占了“电脑”那个登录位，桌面 QQ 就得退出，网页版就成了平时的聊天窗口）：

   ```bash
   corepack enable && yarn install && yarn build
   ```

   然后在 `deploy/` 里运行 `docker compose up -d qq-lite`，打开 http://127.0.0.1:8081，连接地址填 `ws://127.0.0.1:3001` 和 WebSocket 的 token。

## 端口

默认端口：群聊简报 8770，网页版 QQ 8081，NapCat 3000、3001、6099，都只开在 127.0.0.1。

- 改网页版 QQ 的端口，要同时改 `brief/app.py` 里 `frame-ancestors` 那行，不然「简报」面板打不开。
- 改群聊简报的端口，要同时改 `src/renderer/public/brief.js` 开头的两个地址。

## 花多少钱

作者实测：约 50 个活跃群、一天 2.5–3 万条消息，实时分析、识图加上夜里的日报，一天 0.5–0.8 美元，识图约占三成。「设置」里有每日预算和每份预算，花到就停。高峰时段（北京时间工作日 9–12 点、14–18 点）价格翻倍，可以设成高峰时不分析。

## 隐私和风险（用之前一定看）

- NapCat 是非官方的 QQ 客户端，登的是你自己的号，有被腾讯限制的可能，后果自负。
- 群里别人的消息会发给你填的模型服务商，识图开着的话照片也会发过去；QQ 号在发出去之前会遮掉，但群友没同意过这件事。只给自己看，别把日报转出去。
- 网页版 QQ 是完整的客户端，能用你的号发消息；NapCat 的 token 等于账号的钥匙。所有端口只开在 127.0.0.1，别映射到外网。
- 群聊简报只用 NapCat 读的接口，不会替你发消息。
- 聊天记录、日报、密钥只存在这台电脑上（`brief/data/`、`secrets/`、`备份/`），都不进 git。

## 许可

整个仓库用 AGPL-3.0，见 [LICENSE](LICENSE)。

- 网页版 QQ 来自 Stapxs QQ Lite 2.0，作者 Stapx Steve [林槐]，AGPL-3.0-only。本仓库在它 3.5.2 之后的 `next` 分支上做了这些改动（2026-12-17）：加了 `src/renderer/public/brief.js`；`src/renderer/index.html` 里加了一行安全限制（只许连本机的 NapCat、QQ 的图片和本机的群聊简报）和引 `brief.js` 的一行。
- 群聊简报（`brief/`）：© 2026 ZeekYin，AGPL-3.0。
