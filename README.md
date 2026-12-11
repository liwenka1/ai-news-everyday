# 每日 AI 新闻

GitHub Actions 每天按北京时间 00:00 调度，用 `@liwenkai/deepcode@latest` 汇总前一个自然日的 AI 新闻。每期目标 10 条，附中文摘要和原文链接，按日期存入 [daily/](daily/)。

《AI爱好者日报》从 2026-12-10 的第 1 期开始。期号按新闻日期逐日递增，同一日期重跑沿用原期号。每期交付同名 Markdown 和 PNG。题图放在正文开头，在公众号选择封面时选用这张图即可。ImageGen 制作了四幅[栏目插画](prompts/cover-art.md)，DeepCode 根据头条选图并写短标题，脚本完成裁切与排字。

## 启用与补跑

1. 在仓库 **Settings → Secrets and variables → Actions** 添加 `DEEPSEEK_API_KEY`，使用支持 DeepSeek 搜索和抓取工具的官方 API 密钥。
2. 将 [定时工作流](.github/workflows/daily-news.yml) 放在默认分支，并启用 GitHub Actions。
3. 手动补跑时，打开 **Actions → AI 新闻日报 → Run workflow**，选择 `main`，填写日期，例如 `2026-12-05`。同一天补跑会更新同一份文件。

除零点外，每天北京时间 00:17、06:17、12:17、18:17 也会检查**昨天**的归档。公众号稿和题图齐全就结束。零点漏触发、生成失败或推送失败，当天后续检查会再次尝试。跨过北京时间零点后，检查目标随之移到新的昨天，更早的缺期可以手动补跑。GitHub 的实际启动时间可能延迟。

## 本地运行

使用 Python 3.10+、Node.js 24 和 npm，配置 DeepCode 的本机凭据或 `DEEPSEEK_API_KEY`。Ubuntu 还需要 `fonts-noto-cjk`，macOS 可使用系统中文字体。脚本在临时目录安装 npm 的 `latest` 版本，并把实际版本写入日志。本地与 CI 共用同一个入口。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.daily_news
```

省略日期时取北京时间昨天。用 `.venv/bin/python -m scripts.daily_news --from-archive 2026-12-10` 可以沿用已归档的条目、顺序及来源重新改稿。选题依据见 [采编 prompt](prompts/daily-news.md)，标题、摘要和题图规则见 [公众号编辑 prompt](prompts/wechat.md)。
