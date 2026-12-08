# 每日 AI 新闻

GitHub Actions 每天按北京时间 00:00 调度，用 `@liwenkai/deepcode` 汇总前一个自然日的 AI 新闻。每期目标 10 条，按实际核实数量收录。每条附中文摘要和原文链接，按日期存入 [daily/](daily/)。

## 启用与补跑

1. 在仓库 **Settings → Secrets and variables → Actions** 添加 `DEEPSEEK_API_KEY`，使用支持 DeepSeek 搜索和抓取工具的官方 API 密钥。
2. 将 [定时工作流](.github/workflows/daily-news.yml) 放在默认分支，并启用 GitHub Actions。
3. 手动补跑时，打开 **Actions → AI 新闻日报 → Run workflow**，选择 `main`，填写日期，例如 `2026-12-05`。同一天补跑会更新同一份文件。

除零点外，每天北京时间 00:17、06:17、12:17、18:17 也会检查**昨天**的 Markdown。文件已归档就结束，不调用 DeepCode。零点漏触发、生成失败或推送失败，当天后续检查会再次尝试。跨过北京时间零点后，检查目标随之移到新的昨天，更早的缺期可以手动补跑。GitHub 的实际启动时间可能延迟。

## 本地运行

使用 Python 3.9+ 和已配置好密钥的 DeepCode CLI（CI 固定为 `0.5.5`）。在仓库根目录运行以下命令，省略日期时取北京时间昨天。

```sh
python3 -m scripts.daily_news 2026-12-05
```

日常调整选题、排序和摘要风格，编辑 [日报 prompt](prompts/daily-news.md) 即可。
