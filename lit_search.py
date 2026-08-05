#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LitSearch v1.0.0 - Literature Search Desktop App
文献检索桌面版：arXiv + PubMed + Semantic Scholar 一站式检索
No API key required (free endpoints) / 全部免注册免 Key"""
import json, re, sys, threading, time, webbrowser
import urllib.request, urllib.parse
import xml.etree.ElementTree as ET
import csv as csvmod
import io
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Windows GBK console protection: run BEFORE any print; no emoji/Chinese in console
try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

VERSION = "1.0.0"
APP_NAME = "LitSearch"
PORT = 8092

CONFIG_DIR = Path.home() / ".litsearch"
CONFIG_FILE = CONFIG_DIR / "config.json"


def load_config():
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"lang": "en"}


def save_config(cfg):
    try:
        CONFIG_DIR.mkdir(exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    CONFIG.clear()
    CONFIG.update(cfg)


CONFIG = load_config()

UA = "LitSearch/1.0.0 (literature-search desktop app; contact: local user)"


def http_get(url, timeout=25):
    """urllib GET -> decoded str. Raises on failure."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


# ============ 搜索引擎（全部免 Key）============
def search_arxiv(query, max_results=10):
    """arXiv ATOM XML API"""
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
        "search_query": "all:" + query, "start": 0, "max_results": max_results})
    xml_text = http_get(url, timeout=30)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(xml_text)
    out = []
    for entry in root.findall("a:entry", ns):
        title = " ".join((entry.findtext("a:title", "", ns) or "").split())
        summary = " ".join((entry.findtext("a:summary", "", ns) or "").split())
        published = entry.findtext("a:published", "", ns) or ""
        year = published[:4] if published else ""
        authors = [a.findtext("a:name", "", ns).strip() for a in entry.findall("a:author", ns)]
        authors = [a for a in authors if a]
        link = (entry.findtext("a:id", "", ns) or "").strip()
        out.append({"title": title, "authors": authors, "year": year, "source": "arXiv",
                    "abstract": summary, "url": link, "venue": "arXiv preprint"})
    return out


def search_pubmed(query, max_results=10):
    """PubMed E-utilities: esearch -> esummary. Keep 3 req/s (sleep 0.4 between)."""
    esearch = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode({
        "db": "pubmed", "term": query, "retmode": "json", "retmax": max_results})
    data = json.loads(http_get(esearch, timeout=30))
    ids = ((data.get("esearchresult") or {}).get("idlist") or [])[:max_results]
    if not ids:
        return []
    time.sleep(0.4)  # rate limit
    esum = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + urllib.parse.urlencode({
        "db": "pubmed", "id": ",".join(ids), "retmode": "json"})
    data = json.loads(http_get(esum, timeout=30))
    result = data.get("result") or {}
    out = []
    for pid in ids:
        item = result.get(pid) or {}
        if not item:
            continue
        authors = [a.get("name", "") for a in (item.get("authors") or []) if a.get("name")]
        m = re.search(r"(\d{4})", item.get("pubdate", "") or "")
        year = m.group(1) if m else ""
        out.append({"title": item.get("title", ""), "authors": authors, "year": year,
                    "source": "PubMed", "abstract": "", "url": f"https://pubmed.ncbi.nlm.nih.gov/{pid}/",
                    "venue": item.get("source", "")})
    return out


def search_s2(query, max_results=10):
    """Semantic Scholar Graph API (no key, shared rate pool; failures degrade gracefully)"""
    url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urllib.parse.urlencode({
        "query": query, "limit": max_results,
        "fields": "title,authors,year,abstract,url,externalIds,venue"})
    data = json.loads(http_get(url, timeout=25))
    out = []
    for p in data.get("data") or []:
        authors = [a.get("name", "") for a in (p.get("authors") or []) if a.get("name")]
        out.append({"title": p.get("title", ""), "authors": authors, "year": str(p.get("year") or ""),
                    "source": "S2", "abstract": p.get("abstract") or "",
                    "url": p.get("url") or "", "venue": p.get("venue") or ""})
    return out


def do_search(query, max_results=10):
    """Run the 3 sources in parallel; per-source failure is captured, not fatal."""
    sources = {"arXiv": search_arxiv, "PubMed": search_pubmed, "S2": search_s2}
    results, errors = [], []

    def run(name, fn):
        try:
            return name, fn(query, max_results)
        except Exception as e:
            return name, "ERR:" + str(e)[:100]

    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = [ex.submit(run, n, f) for n, f in sources.items()]
        for f in futs:
            name, res = f.result()
            if isinstance(res, list):
                results.extend(res)
            else:
                errors.append(name + ": " + res)

    results.sort(key=lambda r: (r.get("year") or ""), reverse=True)
    return {"results": results, "errors": errors, "total": len(results)}


# ============ 引用生成（离线模板）============
def make_citation(r, style):
    authors = [a for a in (r.get("authors") or []) if a]
    year = r.get("year") or "n.d."
    title = (r.get("title") or "Untitled").strip().rstrip(".")
    venue = (r.get("venue") or "").strip()
    url = (r.get("url") or "").strip()
    src = (r.get("source") or "").strip()
    if style == "gbt":
        if authors:
            auth = "、".join(authors[:3])
            if len(authors) > 3:
                auth += " 等"
        else:
            auth = "佚名"
        if venue:
            return f"{auth}. {title}[J/OL]. {venue}, {year}. {url}"
        return f"{auth}. {title}[EB/OL]. {src}, {year}. {url}"
    # APA 7th
    auth = ", ".join(authors[:20]) if authors else "Anonymous"
    parts = [f"{auth} ({year}).", f"{title}."]
    if venue:
        parts.append(venue + ".")
    if url:
        parts.append(url)
    return " ".join(parts)


def export_results(results, fmt):
    """CSV / Markdown export"""
    if fmt == "csv":
        buf = io.StringIO()
        w = csvmod.writer(buf)
        w.writerow(["title", "authors", "year", "source", "venue", "abstract", "url"])
        for r in results:
            w.writerow([r.get("title", ""), ", ".join(r.get("authors") or []), r.get("year", ""),
                        r.get("source", ""), r.get("venue", ""), r.get("abstract", ""), r.get("url", "")])
        return "\ufeff" + buf.getvalue()  # BOM so Excel opens UTF-8 correctly
    lines = ["# LitSearch Results", ""]
    for i, r in enumerate(results, 1):
        lines.append(f"### {i}. {r.get('title', '')}")
        lines.append("")
        lines.append(f"- **Authors:** {', '.join(r.get('authors') or [])}")
        lines.append(f"- **Year:** {r.get('year', '')} | **Source:** {r.get('source', '')}")
        if r.get("venue"):
            lines.append(f"- **Venue:** {r.get('venue', '')}")
        if r.get("abstract"):
            lines.append(f"- **Abstract:** {r.get('abstract', '')[:300]}")
        lines.append(f"- **Link:** {r.get('url', '')}")
        lines.append("")
    return "\n".join(lines)


# ============ pywebview JS 桥 ============
class Api:
    """pywebview JS bridge (same functions also reachable via fetch to the local server)."""

    def ping(self):
        return "pong"

    def search(self, query, max_results=10):
        return do_search(str(query), int(max_results))

    def cite(self, result):
        return {"gbt": make_citation(result, "gbt"), "apa": make_citation(result, "apa")}


# ============ 页面 ============
def page_html():
    zh = CONFIG.get("lang") == "zh"
    T = {
        "title": ("LitSearch - Literature Search", "LitSearch - 文献检索"),
        "sub": ("arXiv + PubMed + Semantic Scholar · no API key needed", "arXiv + PubMed + Semantic Scholar · 免注册无 Key"),
        "search_ph": ("Keywords or natural language, e.g. LLM hallucination / 大模型幻觉", "关键词或自然语言，如 LLM hallucination / 大模型幻觉"),
        "search_btn": ("SEARCH", "搜索"),
        "status_idle": ("Ready. Enter keywords to search 3 databases.", "就绪。输入关键词，同时检索 3 个数据库。"),
        "export_csv": ("EXPORT CSV", "导出 CSV"),
        "export_md": ("EXPORT MD", "导出 MD"),
        "clear": ("CLEAR", "清空"),
        "footer": ("LitSearch v" + VERSION + " · arXiv · PubMed · Semantic Scholar · no API key / 免注册免 Key", "LitSearch v" + VERSION + " · arXiv · PubMed · Semantic Scholar · 免注册免 Key"),
        "open_orig": ("Open original paper ↗", "查看原文 ↗"),
        "cite_gbt": ("Copy GB/T 7714", "复制 GB/T 7714"),
        "cite_apa": ("Copy APA", "复制 APA"),
    }
    def t(k):
        return T[k][1] if zh else T[k][0]

    return f"""<!DOCTYPE html><html lang="{'zh' if zh else 'en'}"><head><meta charset="UTF-8">
<title>{t('title')} v{VERSION}</title><style>
:root{{--bg:#0b0f0e;--panel:#101715;--panel2:#0e1412;--border:#1f2d28;--green:#00ff41;--cyan:#22d3ee;--text:#c9d6d2;--dim:#5f7a72;--red:#ff5555;--amber:#ffb020}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:'Cascadia Mono','Consolas','Courier New',monospace;background:var(--bg);color:var(--text);padding:22px 24px;min-height:100vh}}
a{{color:var(--cyan);text-decoration:none}}a:hover{{text-decoration:underline}}
.head{{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;border-bottom:1px solid var(--border);padding-bottom:14px;margin-bottom:16px}}
h1{{font-size:24px;letter-spacing:2px;color:#e8f5ee}}h1 .grn{{color:var(--green)}}h1 .ver{{font-size:12px;color:var(--dim);letter-spacing:1px;margin-left:8px}}
.sub{{color:var(--dim);font-size:12px;margin-top:6px}}
.langs{{display:flex;gap:8px}}
.lang{{background:transparent;border:1px solid var(--border);color:var(--dim);padding:6px 14px;font-size:12px;cursor:pointer;font-family:inherit}}
.lang:hover{{border-color:var(--green);color:var(--green)}}
.search-row{{display:flex;gap:10px;margin-bottom:10px}}
#q{{flex:1;background:var(--panel);border:1px solid var(--border);color:var(--green);padding:12px 14px;font-size:14px;font-family:inherit;outline:none}}
#q:focus{{border-color:var(--green);box-shadow:0 0 0 1px var(--green)}}
#q::placeholder{{color:var(--dim)}}
button{{background:var(--green);color:#02130a;border:none;padding:12px 22px;font-size:13px;font-weight:bold;letter-spacing:1px;cursor:pointer;font-family:inherit}}
button:hover{{filter:brightness(1.15)}}button:disabled{{opacity:.35;cursor:not-allowed}}
button.ghost{{background:transparent;border:1px solid var(--border);color:var(--dim);padding:8px 14px;font-size:12px}}
button.ghost:hover{{border-color:var(--cyan);color:var(--cyan)}}
.status{{min-height:22px;font-size:12px;color:var(--dim);margin:4px 0 12px}}
.status.busy{{color:var(--green);animation:blink 1s steps(2) infinite}}
@keyframes blink{{50%{{opacity:.35}}}}
.status .err{{color:var(--red)}}
.tools{{display:flex;gap:8px;margin-bottom:14px}}
#results{{display:flex;flex-direction:column;gap:10px}}
.card{{background:var(--panel);border:1px solid var(--border);border-left:3px solid var(--green);padding:12px 14px;cursor:pointer;transition:border-color .12s}}
.card:hover{{border-color:var(--cyan);border-left-color:var(--cyan)}}
.c-top{{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}}
.badge{{font-size:11px;letter-spacing:1px;border:1px solid currentColor;padding:1px 7px;border-radius:3px}}
.yr{{color:var(--dim);font-size:12px}}
.c-title{{display:block;font-size:14px;color:#e8f5ee;margin-bottom:4px}}
.c-title:hover{{color:var(--cyan)}}
.c-au{{font-size:12px;color:var(--dim);margin-bottom:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.c-abs{{font-size:12px;color:#8aa69c;line-height:1.5}}
.empty{{color:var(--dim);font-size:13px;padding:30px 0;text-align:center;border:1px dashed var(--border)}}
footer{{margin-top:22px;border-top:1px solid var(--border);padding-top:10px;color:var(--dim);font-size:11px;text-align:center}}
.modal{{display:none;position:fixed;inset:0;background:rgba(2,6,5,.85);z-index:50;align-items:flex-start;justify-content:center;padding:40px 16px;overflow:auto}}
.modal.show{{display:flex}}
.mbox{{background:var(--panel2);border:1px solid var(--green);width:100%;max-width:760px;padding:20px 22px;position:relative}}
.mclose{{position:absolute;top:8px;right:10px;background:none;color:var(--dim);border:none;font-size:18px;cursor:pointer;padding:4px 8px}}
.mclose:hover{{color:var(--red)}}
.mbox h3{{font-size:15px;color:#e8f5ee;line-height:1.5;margin:8px 0 8px;padding-right:30px}}
.mmeta{{font-size:12px;color:var(--dim);margin-bottom:10px}}
.mabs{{font-size:13px;color:#a9c4b9;line-height:1.7;background:#0b120f;border:1px solid var(--border);padding:12px;margin:10px 0;max-height:300px;overflow:auto;white-space:pre-wrap}}
.mlink{{display:inline-block;font-size:13px;margin-bottom:12px}}
.cit-row{{display:flex;gap:8px;margin-bottom:8px}}
#mCit{{width:100%;background:#0b120f;border:1px solid var(--border);color:var(--cyan);font-size:12px;padding:10px;font-family:inherit;min-height:52px;resize:vertical}}
.flash{{position:fixed;bottom:28px;left:50%;transform:translateX(-50%);background:var(--green);color:#02130a;padding:8px 18px;font-size:12px;z-index:99}}
</style></head><body>
<div class="head">
  <div>
    <h1>LIT<span class="grn">SEARCH</span><span class="ver">v{VERSION}</span></h1>
    <div class="sub">{t('sub')} · 中英双语 Bilingual</div>
  </div>
  <div class="langs">
    <button class="lang" onclick="setLang('en')">EN</button>
    <button class="lang" onclick="setLang('zh')">中文</button>
  </div>
</div>

<div class="search-row">
  <input id="q" placeholder="{t('search_ph')}" autocomplete="off" onkeydown="if(event.key==='Enter')doSearch()">
  <button id="btnGo" onclick="doSearch()">{t('search_btn')}</button>
</div>
<div class="status" id="status">{t('status_idle')}</div>
<div class="tools">
  <button class="ghost" id="btnCsv" disabled onclick="exportResults('csv')">{t('export_csv')}</button>
  <button class="ghost" id="btnMd" disabled onclick="exportResults('md')">{t('export_md')}</button>
  <button class="ghost" onclick="clearResults()">{t('clear')}</button>
</div>
<div id="results"></div>
<footer>{t('footer')}</footer>

<div class="modal" id="modal">
  <div class="mbox">
    <button class="mclose" onclick="closeModal()">✕</button>
    <h3 id="mTitle"></h3>
    <div class="mmeta" id="mMeta"></div>
    <div class="mabs" id="mAbs"></div>
    <a class="mlink" id="mLink" href="#" target="_blank">{t('open_orig')}</a>
    <div class="cit-row">
      <button class="ghost" onclick="copyCite('gbt')">{t('cite_gbt')}</button>
      <button class="ghost" onclick="copyCite('apa')">{t('cite_apa')}</button>
    </div>
    <textarea id="mCit" readonly></textarea>
  </div>
</div>

<script>
let LANG = {json.dumps('zh' if zh else 'en')};
const MSG = {{
  searching: {{en:'Searching 3 databases...', zh:'正在搜索 3 个数据库...'}},
  done: {{en:'Done', zh:'完成'}},
  results: {{en:'results', zh:'条结果'}},
  errs: {{en:'errors', zh:'条错误'}},
  none: {{en:'No results. Try different keywords.', zh:'无结果，请尝试其他关键词。'}},
  copied: {{en:'Copied to clipboard!', zh:'已复制到剪贴板！'}},
  fail: {{en:'Search failed', zh:'搜索失败'}},
  empty: {{en:'Please enter keywords first.', zh:'请先输入关键词。'}},
  citeWait: {{en:'Generating citation...', zh:'正在生成引用...'}},
}};
function m(k) {{ return (MSG[k] || {{en:k, zh:k}})[LANG]; }}
function esc(s) {{
  return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}
function api(path, data) {{
  return fetch('/api/' + path, {{method:'POST', headers:{{'Content-Type':'application/json'}}, body: JSON.stringify(data || {{}})}}).then(r => r.json());
}}
function setLang(l) {{ api('set_lang', {{lang: l}}).then(() => location.reload()); }}

let RESULTS = [];
let CIT = null;

function setStatus(h, busy) {{
  const el = document.getElementById('status');
  el.innerHTML = h;
  el.className = 'status' + (busy ? ' busy' : '');
  document.getElementById('btnCsv').disabled = !RESULTS.length;
  document.getElementById('btnMd').disabled = !RESULTS.length;
}}

function badge(src) {{
  const c = src === 'arXiv' ? '#ffb020' : (src === 'PubMed' ? '#22d3ee' : '#00ff41');
  return '<span class="badge" style="color:' + c + '">' + esc(src) + '</span>';
}}

function renderResults(list) {{
  const box = document.getElementById('results');
  if (!list.length) {{ box.innerHTML = '<div class="empty">' + m('none') + '</div>'; return; }}
  let h = '';
  list.forEach((r, i) => {{
    const au = (r.authors || []).slice(0, 5).join(', ') + ((r.authors || []).length > 5 ? ' et al.' : '');
    const abs = r.abstract ? r.abstract.slice(0, 80) : (r.venue || '');
    h += '<div class="card" onclick="openModal(' + i + ')">'
      + '<div class="c-top">' + badge(r.source) + '<span class="yr">' + esc(r.year || '—') + '</span></div>'
      + '<a class="c-title" href="' + esc(r.url || '#') + '" target="_blank" onclick="event.stopPropagation()">' + esc(r.title || 'Untitled') + '</a>'
      + '<div class="c-au">' + esc(au || '—') + '</div>'
      + '<div class="c-abs">' + esc(abs) + '</div>'
      + '</div>';
  }});
  box.innerHTML = h;
}}

async function doSearch() {{
  const q = document.getElementById('q').value.trim();
  if (!q) {{ setStatus('<span class="err">' + m('empty') + '</span>'); return; }}
  RESULTS = [];
  setStatus(m('searching'), true);
  document.getElementById('btnGo').disabled = true;
  document.getElementById('results').innerHTML = '';
  try {{
    const r = await api('search', {{query: q, max_results: 10}});
    if (r.error) {{ setStatus('<span class="err">' + esc(r.error) + '</span>'); return; }}
    RESULTS = r.results || [];
    renderResults(RESULTS);
    let s = m('done') + ': ' + RESULTS.length + ' ' + m('results');
    if (r.errors && r.errors.length) s += ' · ' + r.errors.length + ' ' + m('errs') + ' (' + esc(r.errors.join('; ')) + ')';
    setStatus(s);
  }} catch (e) {{
    setStatus('<span class="err">' + m('fail') + ': ' + esc(String(e)) + '</span>');
  }} finally {{
    document.getElementById('btnGo').disabled = false;
  }}
}}

async function openModal(i) {{
  const r = RESULTS[i];
  if (!r) return;
  document.getElementById('mTitle').textContent = r.title || 'Untitled';
  let meta = badge(r.source) + ' ' + esc((r.authors || []).join(', ') || '—') + ' · ' + esc(r.year || '—');
  if (r.venue) meta += ' · ' + esc(r.venue);
  document.getElementById('mMeta').innerHTML = meta;
  document.getElementById('mAbs').textContent = r.abstract || '—';
  const link = document.getElementById('mLink');
  if (r.url) {{ link.href = r.url; link.style.display = 'inline-block'; }} else {{ link.style.display = 'none'; }}
  document.getElementById('mCit').value = m('citeWait');
  CIT = null;
  document.getElementById('modal').classList.add('show');
  try {{
    const c = await api('cite', {{result: r}});
    CIT = c || {{gbt:'', apa:''}};
    document.getElementById('mCit').value = CIT.gbt || '';
  }} catch (e) {{
    document.getElementById('mCit').value = '';
  }}
}}

function closeModal() {{
  document.getElementById('modal').classList.remove('show');
  CIT = null;
}}

function copyCite(style) {{
  const v = CIT ? (CIT[style] || '') : '';
  if (!v) return;
  copyText(v).then(() => flash(m('copied')));
}}

function copyText(t) {{
  if (navigator.clipboard && navigator.clipboard.writeText) {{
    return navigator.clipboard.writeText(t).catch(() => fallbackCopy(t));
  }}
  return Promise.resolve(fallbackCopy(t));
}}

function fallbackCopy(t) {{
  const ta = document.createElement('textarea');
  ta.value = t;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try {{ document.execCommand('copy'); }} catch (e) {{}}
  document.body.removeChild(ta);
}}

function flash(msg) {{
  const d = document.createElement('div');
  d.className = 'flash';
  d.textContent = msg;
  document.body.appendChild(d);
  setTimeout(() => d.remove(), 1600);
}}

function exportResults(fmt) {{
  const btn = document.getElementById(fmt === 'csv' ? 'btnCsv' : 'btnMd');
  const old = btn.textContent;
  btn.textContent = '...';
  api('export', {{results: RESULTS, format: fmt}}).then(r => {{
    btn.textContent = old;
    if (r.error) {{ alert(r.error); return; }}
    const blob = new Blob([r.content], {{type: 'text/plain;charset=utf-8'}});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = r.filename || 'litsearch_export.' + fmt;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {{ URL.revokeObjectURL(a.href); a.remove(); }}, 600);
  }}).catch(e => {{ btn.textContent = old; alert(String(e)); }});
}}

function clearResults() {{
  RESULTS = [];
  document.getElementById('results').innerHTML = '';
  setStatus(m('none'));
}}

document.getElementById('modal').addEventListener('click', function(e) {{
  if (e.target === this) closeModal();
}});
document.addEventListener('keydown', function(e) {{ if (e.key === 'Escape') closeModal(); }});
window.addEventListener('load', function() {{ document.getElementById('q').focus(); }});
</script></body></html>"""


# ============ HTTP 服务 ============
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, code, data):
        b = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/" or self.path.startswith("/?"):
            b = page_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        elif self.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length).decode("utf-8") if length else "{}")
        p = self.path
        if p == "/api/search":
            q = str(body.get("query", "")).strip()
            if not q:
                return self._json(200, {"error": "empty query"})
            return self._json(200, do_search(q, int(body.get("max_results", 10))))
        if p == "/api/cite":
            r = body.get("result") or {}
            return self._json(200, {"gbt": make_citation(r, "gbt"), "apa": make_citation(r, "apa")})
        if p == "/api/export":
            fmt = "md" if body.get("format") == "md" else "csv"
            content = export_results(body.get("results") or [], fmt)
            return self._json(200, {"content": content,
                                    "filename": "litsearch_" + time.strftime("%Y%m%d_%H%M%S") + "." + fmt})
        if p == "/api/set_lang":
            save_config({**load_config(), "lang": "zh" if body.get("lang") == "zh" else "en"})
            return self._json(200, {"ok": True})
        self._json(404, {"error": "not found"})


# ============ 主入口 ============
def main():
    server = None
    port = PORT
    for p in range(PORT, PORT + 5):
        try:
            server = ThreadingHTTPServer(("0.0.0.0", p), Handler)
            port = p
            break
        except OSError:
            continue
    if server is None:
        print(f"[LitSearch] ERROR: ports {PORT}-{PORT+4} all busy")
        return
    print("=" * 50)
    print(f"  {APP_NAME} v{VERSION}")
    print("=" * 50)
    print(f"  Server: http://127.0.0.1:{port}")
    try:
        import webview
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print("  Opening app window...")
        webview.create_window(f"{APP_NAME} v{VERSION}", url=f"http://127.0.0.1:{port}",
                              js_api=Api(), width=1120, height=800, min_size=(900, 640))
        webview.start()
    except Exception as e:
        print(f"  Fallback to browser: http://127.0.0.1:{port} ({e})")
        webbrowser.open(f"http://127.0.0.1:{port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
