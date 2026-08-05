# LitSearch v1.0.0 — Literature Search Desktop App / 文献检索桌面版

Search arXiv + PubMed + Semantic Scholar in one click. No API keys required — all sources are free public endpoints. Bilingual UI (EN / 中文), dark tech theme.

一站式检索 arXiv + PubMed + Semantic Scholar，全部免注册免 Key，中英双语界面，深色科技风。

## Features / 功能

- Keyword / natural-language search across 3 databases simultaneously / 关键词或自然语言同时检索 3 个数据库
- Result cards: title (clickable link), authors, year, source badge, abstract preview / 结果卡片：标题（可点击）、作者、年份、来源、摘要预览
- Click a card → modal with full abstract + original link + copy citation (GB/T 7714 or APA) / 点击卡片弹出完整摘要 + 原文链接 + 一键复制引用（GB/T 7714 / APA）
- Export results to CSV (UTF-8 BOM, Excel-friendly) or Markdown / 导出 CSV（带 BOM 兼容 Excel）或 Markdown
- Live search status: searching / N results / per-source errors / 搜索状态实时显示

## Install & Run / 安装与运行

**Source (Python 3.8+):**

```
pip install pywebview
python lit_search.py
```

**Packaged exe:** run `dist\LitSearch_v1.0.0.exe` — no Python needed. / 直接运行 exe，无需安装 Python。

The app opens a native window (`LitSearch v1.0.0`) served from `http://127.0.0.1:8092`. If the native window fails, it falls back to the default browser. / 应用打开原生窗口（标题 `LitSearch v1.0.0`），本地服务端口 8092；原生窗口失败时自动降级到浏览器。

## APIs used / 所用接口（全部免 Key）

| Source / 来源 | Endpoint / 接口 | Notes / 说明 |
|---|---|---|
| arXiv | `https://export.arxiv.org/api/query` (ATOM XML) | parsed with stdlib `xml.etree` |
| PubMed | E-utilities `esearch` + `esummary` (JSON) | 2 requests, `sleep 0.4` between (3 req/s limit) |
| Semantic Scholar | `https://api.semanticscholar.org/graph/v1/paper/search` | shared anonymous rate pool; on 429/timeout it is skipped gracefully / 匿名共享限速，429 时自动跳过不影响其余来源 |

## Build exe / 打包命令

```
pyinstaller --onefile --windowed --name "LitSearch_v1.0.0" --clean --noconfirm \
  --collect-all webview --collect-all pythonnet --hidden-import clr_loader lit_search.py
```

Output: `dist\LitSearch_v1.0.0.exe` / 输出 `dist\LitSearch_v1.0.0.exe`

## Files / 文件

- `lit_search.py` — single-file app source / 单文件应用源码
- `dist\LitSearch_v1.0.0.exe` — packaged app / 打包应用
- Config: `~/.litsearch/config.json` (UI language) / 配置文件（界面语言）
