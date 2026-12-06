# 每日 AI 新闻

GitHub Actions 在北京时间每天 00:00 启动，用 `@liwenkai/deepcode` 汇总前一个自然日的 AI 新闻。每期目标 10 条，按实际核实数量收录。每条附中文摘要和原文链接，按日期存入 [daily/](daily/)。

## 启用与补跑

1. 在仓库 **Settings → Secrets and variables → Actions** 添加 `DEEPSEEK_API_KEY`，使用支持 DeepSeek 搜索和抓取工具的官方 API 密钥。
2. 将 [定时工作流](.github/workflows/daily-news.yml) 放在默认分支，并启用 GitHub Actions。整点高峰可能排队，生成完成后会自动提交当期 Markdown。
3. 手动补跑时，打开 **Actions → AI 新闻日报 → Run workflow**，选择 `main`，填写日期，例如 `2026-12-05`。同一天补跑会更新同一份文件。

## 本地运行

使用 Python 3.9+ 和已配置好密钥的 DeepCode CLI（CI 固定为 `0.5.5`）。在仓库根目录运行以下命令，省略日期时取北京时间昨天。

```sh
python3 -m scripts.daily_news 2026-12-05
```

日常调整选题、排序和摘要风格，编辑 [日报 prompt](prompts/daily-news.md) 即可。
