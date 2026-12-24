# 每日 AI 新闻

GitHub Actions 每天按北京时间 00:00 调度，用 `@liwenkai/deepcode@latest` 汇总前一个自然日的 AI 新闻。每期目标 10 条，附中文摘要和原文链接，按日期存入 [daily/](daily/)。

《AI爱好者日报》从 2026-12-10 的第 1 期开始。每期标题带期号和头条，按新闻日期逐日递增。DeepCode 从头条原文选一张能说明新闻的图，写一句中文图注。脚本核对出处，下载原图并按原格式归档。Markdown 的「封面图」附图源和原图链接，发公众号时用同一个文件作封面和正文开屏。

## 订阅全文 RSS

把 [https://daily.liwenkai.fun/rss.xml](https://daily.liwenkai.fun/rss.xml) 添加到 RSS 阅读器，或点击[日报网站](https://daily.liwenkai.fun/)右上角的 RSS 图标复制地址。首页和每期详情页都支持 RSS 自动发现。

订阅保留最近 30 期，每期一条，包含已归档的封面和图注、全部新闻标题、中文摘要和原文链接。发布时间按新闻日期次日北京时间 00:00 计算。补图和修订沿用同一期的链接、标识和发布时间。

## 本地预览网站

在仓库根目录运行以下命令，然后打开 [本地预览](http://127.0.0.1:4173/)。

```sh
python3 -m scripts.build_site
python3 -m http.server 4173 --bind 127.0.0.1 --directory dist
```

网站构建只用 Python 标准库，直接读取 `daily/` 中的 Markdown 和封面，无需配置密钥。首页按日期倒序排列，每期的列表标题和正文标题都取自 Markdown 第一行。更新归档或修改 [网页样式](website/style.css) 后，重新运行第一条命令并刷新浏览器即可。

构建会同时生成 `dist/rss.xml`。订阅和图片链接默认使用 `https://daily.liwenkai.fun`。要在本地测试完整订阅流程，可用 `SITE_URL=http://127.0.0.1:4173 python3 -m scripts.build_site` 构建，再打开[本地订阅源](http://127.0.0.1:4173/rss.xml)。

在 Vercel 导入仓库时，保留仓库根目录作为项目目录。[vercel.json](vercel.json) 已指定构建命令和静态输出目录 `dist/`。

## 启用与补跑

1. 在仓库 **Settings → Secrets and variables → Actions** 添加 `DEEPSEEK_API_KEY`，使用支持 DeepSeek 搜索和抓取工具的官方 API 密钥。
2. 将 [定时工作流](.github/workflows/daily-news.yml) 放在默认分支，并启用 GitHub Actions。
3. 手动补跑时，打开 **Actions → AI 新闻日报 → Run workflow**，选择 `main`，填写日期，例如 `2026-12-05`。同一天补跑会更新同一份文件。

每天北京时间 00:17、06:17、12:17、18:17 也会检查**昨天**的归档。GitHub 实际启动时间可能延迟。若零点漏跑，后续检查会重新尝试。若头条没有合适原图或原图下载校验失败，先归档正文，在「封面图」标记「待补图」。当天后续检查保留现有标题、正文和来源，只让 DeepCode 重试选图。图文齐全或当期没有新闻时跳过。更早的日期可手动补跑。

## 本地运行

使用 Python 3.10+、Node.js 24 和 npm，配置 DeepCode 的本机凭据或 `DEEPSEEK_API_KEY`。本地和 CI 调用同一脚本，在临时目录安装 npm 的 `latest` 版本，并把实际版本写入日志。Pillow 用来验证图片，保存时直接写入下载的原始字节。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.daily_news
```

省略日期时取北京时间昨天。已有公众号稿时，运行 `.venv/bin/python -m scripts.daily_news --from-archive 2026-12-10` 可保留正文并让 DeepCode 重新选图。采编、文字编辑和原图选择各有一份 prompt。[新闻采编](prompts/daily-news.md) · [公众号编辑](prompts/wechat.md) · [原图选择](prompts/source-cover.md)
