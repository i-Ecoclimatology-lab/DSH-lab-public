#!/usr/bin/env python3
"""领域知识库：把 Zotero 库与蒸馏条目按课题组九主题组织，供元召按需注入。

设计依据：docs/02-产品与路线/领域知识库评估-InsightPro与Zotero-20261201.md
schema 借自 InsightPro（arXiv:2611.40962）：一句可检验的 statement ＋ mechanism（怎么起作用）
＋ scope（适用条件）＋ supporting_papers；本库另加 counter（反例条件，InsightPro 没有）与
evidence（doi:/zotero:/run:/doc: 指针，全部可核）。

四类条目：
  paper   文献元数据（题录＋摘要摘要，不编造结论）
  insight 从文献压出来的一句话知识（必须挂 evidence，且必须写 mechanism 与 scope）
  problem 原文记录的局限/缺口（同上）
  fact    自述事实（我们是谁、做过什么），必须挂 doi:/doc: 锚点

用法：
  python3 kb.py build   --zotero ~/Zotero/zotero.sqlite --out data/kb
  python3 kb.py import  --kb data/kb --file seed.jsonl
  python3 kb.py query   --kb data/kb --q "干旱 蒸散" [--theme T7] [-n 8]
  python3 kb.py validate --kb data/kb [--net]
  python3 kb.py export  --kb data/kb --theme T7 --out pack.md [--budget 20000]
  python3 kb.py stats   --kb data/kb
  python3 kb.py selftest
"""
from __future__ import annotations

import os

import argparse
import json
import math
import re
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

REPO = Path(os.environ.get('KB_MCP_ROOT') or Path(__file__).resolve().parent)
DEFAULT_OUT = REPO / "data" / "kb"
THEMES = Path(__file__).resolve().parent / "kb" / "themes.json"
SCHEMES = ("doi:", "zotero:", "run:", "doc:", "data:", "tool:", "arxiv:")
KINDS = ("paper", "insight", "problem", "fact")


def theme_ids() -> set[str]:
    try:
        return set(load_themes()["themes"])
    except Exception:
        return {f"T{i}" for i in range(10)}


class Reject(Exception):
    pass


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------- 主题与分类 ----------

def load_themes(path: Path = THEMES) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def clean_doi(v: str) -> str:
    """Zotero 的 DOI 字段有时是整条 URL（https://doi.org/10.…），入库前剥掉前缀。"""
    v = (v or "").strip()
    for pre in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/", "doi:"):
        if v.lower().startswith(pre):
            v = v[len(pre):]
    return v.strip().rstrip(".")


def _kw_count(low: str, kw: str) -> int:
    """英文关键词按词边界计数（否则 ccs 会命中 success／access），中文按子串计数。"""
    kw = kw.lower()
    if re.search(r"[\u4e00-\u9fff]", kw):
        return low.count(kw)
    return len(re.findall(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", low))


def classify(text: str, themes: dict) -> str:
    """按关键词命中数把一条文献归到某个主题（九主题＋M1 跨主题）；0 命中归 'T0'。"""
    low = text.lower()
    best, best_n = "T0", 0
    for tid, t in themes["themes"].items():
        n = sum(_kw_count(low, k) for k in t["keywords"])
        if n > best_n:
            best, best_n = tid, n
    return best


# ---------- Zotero 抽取 ----------

def zotero_items(sqlite_path: Path, storage_roots: list[Path] | None = None) -> list[dict]:
    tmp = Path(tempfile.mkdtemp()) / "z.sqlite"
    # 连同 -wal／-shm 一起复制，否则 WAL 里未落盘的内容读不到（2026-12-02 实测：只拷主库会打不开）
    for suffix in ("", "-wal", "-shm"):
        src = Path(str(sqlite_path) + suffix)
        if src.exists():
            shutil.copy2(src, Path(str(tmp) + suffix))
    roots = storage_roots or []
    roots = [Path(sqlite_path).parent / "storage"] + list(roots) + [
        Path(os.environ["KB_ZOTERO_STORAGE"]).expanduser() if os.environ.get("KB_ZOTERO_STORAGE") else None]
    roots = [r for r in roots if r]
    con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    item_cols = defaultdict(list)
    for r in con.execute("""
        SELECT ic.itemID, c.key, c.collectionName FROM collectionItems ic
        JOIN collections c ON c.collectionID = ic.collectionID"""):
        item_cols[r["itemID"]].append(r["collectionName"])
    rows = con.execute("""
        SELECT i.itemID, i.key, it.typeName,
               MAX(CASE WHEN f.fieldName='title' THEN v.value END) AS title,
               MAX(CASE WHEN f.fieldName='abstractNote' THEN v.value END) AS abstract,
               MAX(CASE WHEN f.fieldName='DOI' THEN v.value END) AS doi,
               MAX(CASE WHEN f.fieldName='date' THEN v.value END) AS date,
               MAX(CASE WHEN f.fieldName='publicationTitle' THEN v.value END) AS journal
        FROM items i
        JOIN itemTypes it ON it.itemTypeID=i.itemTypeID
        LEFT JOIN itemData d ON d.itemID=i.itemID
        LEFT JOIN fields f ON f.fieldID=d.fieldID
        LEFT JOIN itemDataValues v ON v.valueID=d.valueID
        WHERE it.typeName NOT IN ('attachment','note','annotation')
        GROUP BY i.itemID""").fetchall()
    creators = defaultdict(list)
    for r in con.execute("""
        SELECT ic.itemID, c.lastName, c.firstName FROM itemCreators ic
        JOIN creators c ON c.creatorID=ic.creatorID ORDER BY ic.orderIndex"""):
        creators[r["itemID"]].append(f"{r['lastName']} {r['firstName'][:1]}".strip())
    atts = defaultdict(list)
    # storage:<文件名> 的实体在 storage/<附件条目 key>/<文件名>，所以要取附件自己的 key
    for r in con.execute("""
        SELECT ia.parentItemID AS pid, ia.contentType AS ctype, ia.path AS path, ai.key AS att_key
        FROM itemAttachments ia JOIN items ai ON ai.itemID = ia.itemID
        WHERE ia.parentItemID IS NOT NULL"""):
        atts[r["pid"]].append((r["ctype"] or "", r["path"] or "", r["att_key"] or ""))

    tags = defaultdict(list)
    for r in con.execute("""
        SELECT it.itemID, t.name FROM itemTags it JOIN tags t ON t.tagID=it.tagID"""):
        tags[r["itemID"]].append(r["name"])
    out = []
    for r in rows:
        if not (r["title"] or "").strip():
            continue
        pdf = next((a for a in atts.get(r["itemID"], [])
                    if a[0] == "application/pdf" or a[1].lower().endswith(".pdf")), None)
        pdf_path = None
        if pdf:
            _ctype, path, att_key = pdf
            if path.startswith("storage:"):
                name = path.split(":", 1)[1]
                for root in roots:
                    cand = Path(root) / att_key / name
                    if cand.exists():
                        pdf_path = str(cand)
                        break
            elif Path(path).exists():
                pdf_path = path
        out.append({
            "zotero_key": r["key"], "type": r["typeName"],
            "pdf": pdf_path,
            "title": r["title"].strip(), "abstract": (r["abstract"] or "").strip(),
            "doi": clean_doi(r["doi"] or ""), "date": (r["date"] or "").strip(),
            "journal": (r["journal"] or "").strip(),
            "creators": creators.get(r["itemID"], []),
            "collections": item_cols.get(r["itemID"], []),
            "tags": tags.get(r["itemID"], []),
        })
    con.close()
    shutil.rmtree(tmp.parent, ignore_errors=True)
    return out


# ---------- 条目校验 ----------

def check_entry(e: dict) -> list[str]:
    errs = []
    kind = e.get("kind")
    if kind not in KINDS:
        errs.append(f"kind 非法：{kind!r}")
    if str(e.get("theme", "")) not in theme_ids():
        errs.append(f"theme 非法：{e.get('theme')!r}（须是 themes.json 里的键）")
    ev = e.get("evidence") or []
    if not isinstance(ev, list):
        errs.append("evidence 必须是数组")
        ev = []
    for x in ev:
        if not str(x).startswith(SCHEMES):
            errs.append(f"证据 scheme 非法：{x!r}")
    if kind in ("insight", "problem"):
        for k, n in (("statement", 12), ("mechanism", 8), ("scope", 6)):
            if len(str(e.get(k, "")).strip()) < n:
                errs.append(f"{kind} 的 {k} 缺失或过短（<{n} 字）")
        if not ev:
            errs.append(f"{kind} 必须有 evidence，否则无从核验")
    if kind == "fact":
        if len(str(e.get("statement", "")).strip()) < 8:
            errs.append("fact 的 statement 过短")
        if not ev:
            errs.append("fact 必须挂锚点（doi:/doc:），不许凭记忆写自述事实")
        if any(k in str(e.get("statement", "")) for k in ("首创", "原创", "一作", "第一作者", "通讯")):
            if len(str(e.get("attribution", "")).strip()) < 6:
                errs.append("涉及首创/一作/通讯的事实必须写 attribution（谁首创、谁一作、谁通讯）")
    if kind == "paper" and not e.get("title"):
        errs.append("paper 缺 title")
    return errs


# ---------- 检索（字符 bigram + 词，BM25 近似） ----------

def tokens(s: str) -> list[str]:
    s = (s or "").lower()
    words = re.findall(r"[a-z][a-z0-9\-]{1,}", s)
    cjk = re.findall(r"[\u4e00-\u9fff]", s)
    bigrams = ["".join(cjk[i:i + 2]) for i in range(len(cjk) - 1)]
    return words + cjk + bigrams


def search(entries: list[dict], q: str, top: int = 8) -> list[tuple[float, dict]]:
    qs = Counter(tokens(q))
    if not qs:
        return []
    docs = [(e, Counter(tokens(" ".join(str(e.get(k, "")) for k in ("statement", "title", "abstract", "mechanism", "scope"))))) for e in entries]
    n = len(docs) or 1
    df = Counter()
    for _, d in docs:
        for t in qs:
            if d.get(t):
                df[t] += 1
    scored = []
    for e, d in docs:
        s = 0.0
        for t, qn in qs.items():
            if not d.get(t):
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += qn * idf
        if s > 0:
            scored.append((s, e))
    scored.sort(key=lambda x: -x[0])
    return scored[:top]


# ---------- 落盘 ----------

def load_kb(kb: Path) -> dict[str, list[dict]]:
    out = {}
    for p in sorted(Path(kb).glob("*.jsonl")):
        out[p.stem] = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    return out


def write_manifest(kb: Path, meta: dict):
    Path(kb, "manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def dedupe_items(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """同 DOI（无 DOI 则同标题）视为重复：保留「有 PDF > 摘要更长」的那条，并把字段合并过去。
    2026-12-02 实测：Zotero 里重建条目会产生同一 DOI 的两条记录（旧的无 PDF）。"""
    groups = defaultdict(list)
    for it in items:
        key = f"doi:{it['doi']}" if it.get("doi") else f"title:{_norm_title(it['title'])}"
        groups[key].append(it)
    keep, dropped = [], []
    for key, group in groups.items():
        if len(group) == 1:
            keep.append(group[0])
            continue
        group.sort(key=lambda x: (bool(x.get("pdf")), len(x.get("abstract") or "")), reverse=True)
        winner = dict(group[0])
        for other in group[1:]:
            winner["abstract"] = max(winner.get("abstract") or "", other.get("abstract") or "",
                                     key=len) if other.get("abstract") else winner.get("abstract")
            winner["pdf"] = winner.get("pdf") or other.get("pdf")
            winner["collections"] = sorted(set(winner.get("collections") or []) | set(other.get("collections") or []))
            winner["doi"] = winner.get("doi") or other.get("doi")
            dropped.append(other)
        keep.append(winner)
    return keep, dropped


def build(zotero: Path, out: Path, themes_path: Path = THEMES,
          storage_roots: list[Path] | None = None) -> dict:
    themes = load_themes(themes_path)
    items = zotero_items(zotero, storage_roots)
    items, dupes = dedupe_items(items)
    buckets = defaultdict(list)
    for it in items:
        blob = " ".join([it["title"], it["abstract"][:600], " ".join(it["collections"]), " ".join(it["tags"])])
        tid = classify(blob, themes)
        e = {
            "id": f"paper:{it['zotero_key']}",
            "kind": "paper",
            "theme": tid,
            "title": it["title"],
            "authors": it["creators"][:8],
            "journal": it["journal"],
            "year": (re.findall(r"\d{4}", it["date"]) or [""])[0],
            "abstract": it["abstract"][:4000],
            "evidence": ([f"doi:{it['doi']}"] if it["doi"] else []) + [f"zotero:{it['zotero_key']}"],
            "collections": it["collections"],
            "pdf": it.get("pdf"),
            "added": now(),
        }
        buckets[tid].append(e)
    out.mkdir(parents=True, exist_ok=True)
    # 重建只替换 paper 条目；insight/problem/fact 是人维护的，必须保留
    kept = defaultdict(list)
    for p in out.glob("*.jsonl"):
        if p.stem == "S1":
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                e = json.loads(line)
                if e.get("kind") != "paper":
                    kept[p.stem].append(e)
        p.unlink()
    for tid, rows_ in kept.items():
        buckets[tid] = rows_ + buckets.get(tid, [])
    for tid, rows in buckets.items():
        with open(out / f"{tid}.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    stats = {tid: len(rows) for tid, rows in sorted(buckets.items())}
    write_manifest(out, {
        "built": now(), "source": str(zotero), "items": len(items),
        "themes": {tid: themes["themes"].get(tid, {}).get("name", "未归类") for tid in stats},
        "by_theme": stats,
    })
    return {"items": len(items), "by_theme": stats}


def paper_doi_index(kb: Path) -> dict[str, str]:
    """zotero key → doi，取自 paper 条目（导入时由 Zotero 元数据带来）。
    目的：写 insight 时只写 zotero:KEY，DOI 由机器补，避免人手抄错（2026-12-01 踩过）。"""
    idx = {}
    for rows in load_kb(kb).values():
        for e in rows:
            if e.get("kind") != "paper":
                continue
            key = e["id"].split(":", 1)[1]
            for ev in e.get("evidence", []):
                if ev.startswith("doi:"):
                    idx[key] = clean_doi(ev[4:])
                    break
    return idx


def import_entries(kb: Path, file: Path, autofill_doi: bool = True) -> dict:
    rows = [json.loads(l) for l in Path(file).read_text(encoding="utf-8").splitlines() if l.strip()]
    idx = paper_doi_index(kb) if autofill_doi else {}
    autofilled = 0
    for r in rows:
        if r.get("kind") not in ("insight", "problem"):
            continue
        ev = list(r.get("evidence") or [])
        has_doi = any(str(x).startswith("doi:") for x in ev)
        if has_doi or not autofill_doi:
            continue
        for x in ev:
            if str(x).startswith("zotero:"):
                key = str(x).split(":", 1)[1]
                if key in idx:
                    ev.append("doi:" + idx[key])
                    autofilled += 1
                    break
        r["evidence"] = ev
    failed = []
    ok = 0
    by_theme = defaultdict(list)
    for r in rows:
        errs = check_entry(r)
        if errs:
            failed.append({"id": r.get("id"), "errors": errs})
            continue
        by_theme[r["theme"]].append(r)
        ok += 1
    if failed:
        raise Reject(f"{len(failed)} 条未通过校验，首条：{failed[0]}")
    kb.mkdir(parents=True, exist_ok=True)
    for tid, adds in by_theme.items():
        p = kb / f"{tid}.jsonl"
        existing = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
        ids = {e["id"] for e in existing}
        merged = existing + [a for a in adds if a["id"] not in ids]
        p.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in merged), encoding="utf-8")
    return {"imported": ok, "doi_autofilled": autofilled,
            "missing_doi": [r.get("id") for r in rows
                            if r.get("kind") in ("insight", "problem")
                            and not any(str(x).startswith("doi:") for x in (r.get("evidence") or []))],
            "by_theme": dict(by_theme and {k: len(v) for k, v in by_theme.items()})}


def doi_live(doi: str, timeout: float = 15.0, retries: int = 2) -> bool:
    """doi.org handle API：只问「这个 DOI 存不存在」。网络抖动会重试，避免把活 DOI 判死
    （2026-12-02 实测：并发 8 时把 10.1016/j.scitotenv.2021.149651 误判为 dead，单独复查是活的）。"""
    import time as _t
    import urllib.request
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request("https://doi.org/api/handles/" + doi,
                                         headers={"User-Agent": "yuanzhao-kb/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                code = json.loads(r.read().decode()).get("responseCode")
                if code == 0:              # 明确不存在，不必重试
                    return False
                if code == 1:
                    return True
        except Exception:
            pass
        _t.sleep(1.0 * (attempt + 1))
    return False


def validate(kb: Path, net: bool = False) -> dict:
    data = load_kb(kb)
    problems = []
    counts = Counter()
    doierrors = []
    seen = set()
    for tid, rows in data.items():
        for e in rows:
            counts[e.get("kind")] += 1
            if e["id"] in seen:
                problems.append({"id": e["id"], "error": "id 重复"})
            seen.add(e["id"])
            for err in check_entry(e):
                problems.append({"id": e.get("id"), "error": err})
            # 在线校验只针对 insight/fact：paper 是题录导入，量太大且已由 Zotero 元数据保证
            if net and e.get("kind") in ("insight", "fact"):
                for x in e.get("evidence", []):
                    if x.startswith("doi:"):
                        doierrors.append(x[4:])
    dead = []
    if net:
        from concurrent.futures import ThreadPoolExecutor
        uniq = sorted(set(doierrors))
        with ThreadPoolExecutor(max_workers=4) as ex:
            oks = list(ex.map(doi_live, uniq))
        for d, good in zip(uniq, oks):
            if not good:
                dead.append(d)
                problems.append({"id": f"doi:{d}", "error": "DOI 解析失败（doi.org handle API 判不存在）"})
    return {"entries": sum(counts.values()), "by_kind": dict(counts),
            "themes": {k: len(v) for k, v in sorted(data.items())},
            "problems": problems, "doi_checked": (len(set(doierrors)) if net else 0),
            "doi_dead": dead}


def _ua() -> str:
    """Crossref／OpenAlex 的 polite pool 需要一个联系邮箱，但不该把个人邮箱写进仓库。
    设环境变量 KB_CONTACT_EMAIL 即可；没设就用不带邮箱的通用 UA。"""
    email = os.environ.get("KB_CONTACT_EMAIL", "").strip()
    return f"kb-tools/0.3 (mailto:{email})" if email else "kb-tools/0.3"


def clean_abstract(text: str) -> str:
    """去掉 JATS/HTML 标签与实体，压缩空白。"""
    import html as _html
    t = re.sub(r"<[^>]+>", " ", text or "")
    t = _html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def _fetch_openalex(doi: str, timeout: float = 20.0) -> tuple[str, str | None]:
    import urllib.request
    try:
        req = urllib.request.Request("https://api.openalex.org/works/https://doi.org/" + doi,
                                     headers={"User-Agent": _ua()})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            w = json.loads(r.read().decode())
        inv = w.get("abstract_inverted_index") or {}
        pos = {}
        for word, idxs in inv.items():
            for i in idxs:
                pos[i] = word
        abs_text = " ".join(pos[i] for i in sorted(pos)) if pos else ""
        return clean_abstract(abs_text), (w.get("open_access") or {}).get("oa_url")
    except Exception:
        return "", None


def _fetch_crossref(doi: str, timeout: float = 20.0) -> str:
    import urllib.request
    try:
        req = urllib.request.Request("https://api.crossref.org/works/" + doi,
                                     headers={"User-Agent": _ua()})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            w = json.loads(r.read().decode())["message"]
        return clean_abstract(w.get("abstract", "") or "")
    except Exception:
        return ""


def _fetch_s2(doi: str, timeout: float = 20.0) -> tuple[str, str | None]:
    """Semantic Scholar：Elsevier 等不向 Crossref/OpenAlex 交摘要时，这里常有。"""
    import urllib.parse
    import urllib.request
    url = ("https://api.semanticscholar.org/graph/v1/paper/DOI:"
           + urllib.parse.quote(doi) + "?fields=abstract,openAccessPdf")
    import time as _t
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "yuanzhao-kb/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                w = json.loads(r.read().decode())
            pdf = ((w.get("openAccessPdf") or {}).get("url") or None)
            return clean_abstract(w.get("abstract") or ""), pdf
        except Exception:
            # 未鉴权的 S2 限流很紧（约 1 rps），遇到 429 退避重试
            _t.sleep(2.0 * (attempt + 1))
    return "", None


def backfill(kb: Path, limit: int | None = None, min_len: int = 400, sleep: float = 0.2,
             fetch=None) -> dict:
    """给缺摘要的 paper 条目补摘要：先 OpenAlex，再 Crossref，取较长者。
    同时记下开放获取 PDF 链接，供后续取全文。**只补空洞，不覆盖已有摘要。**"""
    import time as _t
    def _default_fetch(d):
        """返回 (摘要, 来源, 开放获取 PDF 线索)。按 OpenAlex → Crossref → Semantic Scholar 兜底。"""
        oa_abs, oa_url = _fetch_openalex(d)          # 只调一次 OpenAlex，别为取链接重复请求
        cr_abs = _fetch_crossref(d)
        cands = [(oa_abs, "openalex", oa_url), (cr_abs, "crossref", None)]
        if max(len(oa_abs), len(cr_abs)) < 600:
            s2_abs, s2_pdf = _fetch_s2(d)
            cands.append((s2_abs, "s2", s2_pdf))
        return max(cands, key=lambda x: len(x[0]))
    fetch = fetch or _default_fetch
    scanned = filled = skipped = 0
    by_src = {"openalex": 0, "crossref": 0, "s2": 0}
    oa_urls = 0
    for f in sorted(Path(kb).glob("*.jsonl")):
        if f.stem in ("S1",):
            continue
        rows = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
        changed = False
        for e in rows:
            if e.get("kind") != "paper" or len((e.get("abstract") or "")) >= min_len:
                continue
            dois = [x[4:] for x in e.get("evidence", []) if str(x).startswith("doi:")]
            if not dois:
                continue
            if limit is not None and filled >= limit:
                break
            scanned += 1
            best, src, pdf_url = fetch(dois[0])
            if len(best) >= min_len:
                e["abstract"] = best
                e["abstract_source"] = src
                e["abstract_fetched"] = "2026-12-02"
                by_src[src] += 1
                filled += 1
                changed = True
            else:
                skipped += 1
            if pdf_url:
                e["oa_pdf"] = pdf_url
                oa_urls += 1
                changed = True
            _t.sleep(sleep)
        if changed:
            f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return {"scanned": scanned, "filled": filled, "skipped": skipped,
            "by_source": by_src, "oa_pdf_found": oa_urls}


def _pdftotext(pdf: Path) -> str:
    """优先用 poppler 的 pdftotext；没有就退回 pypdf。两者都没有就报错，不静默返回空串。"""
    import subprocess as _sp
    try:
        r = _sp.run(["pdftotext", "-enc", "UTF-8", str(pdf), "-"],
                    capture_output=True, timeout=120)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.decode("utf-8", "ignore")
    except FileNotFoundError:
        pass
    try:
        import pypdf
        reader = pypdf.PdfReader(str(pdf))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages)
    except Exception as e:
        raise SystemExit(f"无法抽取 PDF 文本（pdftotext 与 pypdf 都不可用）：{e}")


def fulltext_cache_dir() -> Path:
    d = REPO / "out" / "fulltext"
    d.mkdir(parents=True, exist_ok=True)
    return d


def entry_by_key(kb: Path, key: str) -> dict | None:
    """按 paper:<KEY>、zotero:KEY、doi:… 或裸 DOI／KEY 找条目。"""
    key = key.strip()
    for f in sorted(Path(kb).glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            e = json.loads(line)
            if e.get("kind") != "paper":
                continue
            ev = e.get("evidence", [])
            if (e["id"].endswith(":" + key) or f"zotero:{key}" in ev
                    or f"doi:{key}" in ev or e["id"] == key):
                return e
    return None


def fulltext(kb: Path, key: str, offset: int = 0, max_chars: int = 20000,
             query: str = "", refresh: bool = False) -> dict:
    """取一篇文献的 PDF 正文。带缓存；query 非空时按段落相关性返回命中段。
    没有 PDF 时明确返回 no-pdf，并把摘要交回，绝不假装有全文。"""
    e = entry_by_key(kb, key)
    if e is None:
        return {"ok": False, "reason": "entry-not-found", "key": key}
    pdf = e.get("pdf")
    base = {"id": e["id"], "title": e.get("title", ""), "doi": next(
        (x[4:] for x in e.get("evidence", []) if str(x).startswith("doi:")), None)}
    # 相对路径按仓库根解析：这样 fixture 与契约可以跨机器复现，输出里仍保留原始字符串
    pdf_resolved = Path(pdf) if pdf and Path(pdf).is_absolute() else (REPO / pdf if pdf else None)
    if not pdf or not pdf_resolved or not pdf_resolved.exists():
        return {**base, "ok": False, "reason": "no-pdf",
                "has_abstract": bool(e.get("abstract")),
                "abstract": (e.get("abstract") or "")[:2000]}
    cache = fulltext_cache_dir() / (e["id"].split(":", 1)[1] + ".txt")
    if cache.exists() and not refresh:
        text = cache.read_text(encoding="utf-8")
        cached = True
    else:
        text = _pdftotext(pdf_resolved)
        cache.write_text(text, encoding="utf-8")
        cached = False
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    out = {**base, "ok": True, "chars": len(text), "cached": cached, "pdf": pdf}
    if query.strip():
        terms = [t for t in re.split(r"\s+", query.strip()) if t]
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if len(p.strip()) > 60]
        scored = []
        for i, para in enumerate(paras):
            score = sum(para.lower().count(t.lower()) for t in terms)
            if score:
                scored.append((score, i, para))
        scored.sort(key=lambda x: (-x[0], x[1]))
        picks = scored[:8]
        out["matched"] = len(scored)
        out["passages"] = [{"para": i, "score": s, "text": p[:1500]} for s, i, p in picks]
        return out
    out["offset"] = offset
    out["text"] = text[offset:offset + max_chars]
    out["truncated"] = offset + max_chars < len(text)
    return out


def gaps(kb: Path, min_papers: int = 20, min_insights: int = 3) -> dict:
    """各主题的覆盖体检：文献量与蒸馏量够不够，缺的那几个主题该补什么检索词。"""
    data = load_kb(kb)
    themes = load_themes()
    rows = []
    for tid, t in themes["themes"].items():
        ents = data.get(tid, [])
        papers = [e for e in ents if e["kind"] == "paper"]
        ins = [e for e in ents if e["kind"] == "insight"]
        with_doi = [e for e in papers if any(x.startswith("doi:") for x in e.get("evidence", []))]
        with_abs = [e for e in papers if len(e.get("abstract", "")) > 300]
        years = sorted(int(e["year"]) for e in papers if str(e.get("year", "")).isdigit())
        status = "ok"
        if tid in ("T0", "S1"):
            status = "n/a"
        elif len(papers) < min_papers or len(ins) < min_insights:
            status = "不足"
        rows.append({"theme": tid, "name": t["name"], "papers": len(papers), "insights": len(ins),
                     "with_doi": len(with_doi), "with_abstract": len(with_abs),
                     "year_median": years[len(years) // 2] if years else None,
                     "status": status,
                     "suggest": t["keywords"][:6] if status == "不足" else []})
    return {"min_papers": min_papers, "min_insights": min_insights, "rows": rows}


def normalize(kb: Path) -> dict:
    """就地清洗已有条目的 DOI 前缀（历史导入留下的 https://doi.org/… ）。"""
    fixed = 0
    for f in sorted(Path(kb).glob("*.jsonl")):
        rows = [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
        changed = False
        for e in rows:
            ev = []
            for x in e.get("evidence", []):
                if str(x).startswith("doi:"):
                    cleaned = clean_doi(str(x)[4:])
                    if cleaned != str(x)[4:]:
                        fixed += 1
                        changed = True
                    ev.append("doi:" + cleaned)
                else:
                    ev.append(x)
            if changed:
                e["evidence"] = ev
        if changed:
            f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return {"fixed": fixed}


def export_pack(kb: Path, theme: str, out: Path | None, budget: int = 20000) -> str:
    """theme 支持逗号分隔多主题，例如 T4,T6：跨主题注入时用。"""
    data = load_kb(kb)
    tids = [t.strip() for t in theme.split(",") if t.strip()]
    pool = [e for t in tids for e in data.get(t, [])]
    rows = [e for e in pool if e["kind"] != "paper"]
    papers = [e for e in pool if e["kind"] == "paper"]
    lines = [f"# 知识包 · {', '.join(tids)}", ""]
    used = 0
    for e in rows:
        block = [f"## {e['id']}（{e['kind']}）", f"- 结论：{e.get('statement','')}",
                 f"- 机理：{e.get('mechanism','')}", f"- 适用：{e.get('scope','')}"]
        if e.get("counter"):
            block.append(f"- 反例：{e['counter']}")
        block.append(f"- 证据：{', '.join(e.get('evidence', []))}")
        txt = "\n".join(block) + "\n"
        if used + len(txt) > budget:
            break
        lines.append(txt)
        used += len(txt)
    lines.append(f"\n## 该主题文献（{len(papers)} 条，题录不全列）")
    for p in papers[:40]:
        lines.append(f"- {p.get('year','')} {p.get('title','')[:110]}（{', '.join(p.get('evidence', [])[:1])}）")
    md = "\n".join(lines) + "\n"
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(md, encoding="utf-8")
        return str(out)
    return md


def selftest(verbose=True) -> int:
    fails = []

    def ok(label, cond, extra=""):
        if cond:
            if verbose:
                print(f"PASS  {label}")
        else:
            fails.append(f"{label} {extra}")
            print(f"FAIL  {label}  {extra}")

    themes = {"themes": {
        "T1": {"name": "碳水平衡", "keywords": ["carbon", "water", "gpp", "碳"]},
        "T7": {"name": "热应激", "keywords": ["heat", "stress", "wbgt", "热应激"]}}}
    ok("DOI 前缀被剥掉", clean_doi("https://doi.org/10.1029/2020GL092001") == "10.1029/2020GL092001"
       and clean_doi("doi:10.1/x") == "10.1/x")
    ok("分类命中碳", classify("Global carbon and water balance", themes) == "T1")
    ok("分类命中热应激", classify("outdoor heat stress exposure", themes) == "T7")
    ok("子串不误命中（success 里的 ccs）", classify("a success story in access control", {"themes": {
        "T9": {"name": "x", "keywords": ["ccs"]}}}) == "T0")
    ok("无命中归 T0", classify("something unrelated", themes) == "T0")

    base = {"kind": "insight", "theme": "T7", "statement": "户外的热应激暴露在增温情景下显著上升",
            "mechanism": "湿球温度受湿度控制", "scope": "户外劳动人群",
            "evidence": ["doi:10.1038/s43247-024-01930-6"]}
    ok("合规 insight 通过", check_entry(base) == [])
    bad = dict(base); bad["evidence"] = []
    ok("insight 无证据被拒", check_entry(bad) != [])
    bad = dict(base); bad["mechanism"] = ""
    ok("insight 缺机理被拒", check_entry(bad) != [])
    bad = {"kind": "fact", "theme": "T0", "statement": "我们组的陆面模式是 CLM", "evidence": []}
    ok("fact 无锚点被拒", check_entry(bad) != [])
    ok("fact 带 doi 通过", check_entry({**bad, "evidence": ["doi:10.5194/gmd-8-3785-2015"]}) == [])

    with tempfile.TemporaryDirectory() as td:
        kb = Path(td) / "kb"
        kb.mkdir()
        rows = [
            {"id": "insight:heat-1", "kind": "insight", "theme": "T7",
             "statement": "干热环境下湿球温度决定 survivability 上限",
             "mechanism": "蒸发散热受湿度限制，核心温度无法平衡",
             "scope": "户外无遮蔽、日照充足", "counter": "强风或低辐射时上限上移",
             "evidence": ["doi:10.1038/s43247-024-01930-6"]},
            {"id": "paper:z1", "kind": "paper", "theme": "T7", "title": "Uncompensable heat stress",
             "evidence": ["zotero:ABCD1234"]},
        ]
        f = Path(td) / "seed.jsonl"
        f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        r = import_entries(kb, f)
        ok("导入 2 条", r["imported"] == 2, str(r))
        v = validate(kb)
        ok("校验无问题", v["problems"] == [], str(v["problems"][:1]))
        hits = search(load_kb(kb)["T7"], "湿球温度 上限")
        ok("检索命中相关条目", hits and hits[0][1]["id"] == "insight:heat-1", str(hits[:1]))
        pack = export_pack(kb, "T7", None, budget=5000)
        ok("打包含机理与证据", "机理" in pack and "doi:" in pack)
        bad_row = dict(rows[0]); bad_row["id"] = "insight:bad"; bad_row["evidence"] = []
        f2 = Path(td) / "bad.jsonl"
        f2.write_text(json.dumps(bad_row, ensure_ascii=False) + "\n", encoding="utf-8")
        # 自动补 DOI：只写 zotero:KEY 也能入库（2026-12-01 人工抄错 DOI 的教训）
        ok2 = Path(td) / "paper.jsonl"
        ok2.write_text(json.dumps({"id": "paper:ZZZ111", "kind": "paper", "theme": "T7",
                                   "title": "A paper", "evidence": ["doi:10.1038/s41467-021-21779-z", "zotero:ZZZ111"]},
                                  ensure_ascii=False) + "\n", encoding="utf-8")
        import_entries(kb, ok2)
        auto = Path(td) / "auto.jsonl"
        auto.write_text(json.dumps({"id": "insight:auto", "kind": "insight", "theme": "T7",
                                    "statement": "只写 zotero key 也能入库并自动补 DOI",
                                    "mechanism": "导入时查 paper 条目", "scope": "任何走 import 的蒸馏条目",
                                    "counter": "若 paper 条目没有 DOI 则无法补",
                                    "evidence": ["zotero:ZZZ111"]}, ensure_ascii=False) + "\n", encoding="utf-8")
        r = import_entries(kb, auto)
        got = [e for e in load_kb(kb)["T7"] if e["id"] == "insight:auto"][0]
        ok("导入时自动补 DOI", r["doi_autofilled"] == 1 and any(x.startswith("doi:") for x in got["evidence"]),
           json.dumps(got["evidence"]))

        try:
            import_entries(kb, f2)
            fails.append("无证据条目未被拒")
            print("FAIL  无证据条目未被拒")
        except Reject:
            ok("负对照：无证据条目导入被拒", True)

    print()
    if fails:
        print(f"selftest 失败 {len(fails)} 项")
        return 1
    print("selftest 全绿")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="领域知识库（九主题）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build"); p.add_argument("--zotero", required=True); p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--storage", action="append", help="额外附件根目录（可重复）；默认用 sqlite 同级的 storage，另可用环境变量 KB_ZOTERO_STORAGE 指定")
    p = sub.add_parser("import"); p.add_argument("--kb", default=str(DEFAULT_OUT)); p.add_argument("--file", required=True)
    p = sub.add_parser("query"); p.add_argument("--kb", default=str(DEFAULT_OUT)); p.add_argument("--q", required=True)
    p.add_argument("--theme"); p.add_argument("-n", type=int, default=8)
    p = sub.add_parser("validate"); p.add_argument("--kb", default=str(DEFAULT_OUT)); p.add_argument("--net", action="store_true")
    p = sub.add_parser("export"); p.add_argument("--kb", default=str(DEFAULT_OUT)); p.add_argument("--theme", required=True)
    p.add_argument("--out"); p.add_argument("--budget", type=int, default=20000)
    p = sub.add_parser("stats"); p.add_argument("--kb", default=str(DEFAULT_OUT))
    p = sub.add_parser("normalize"); p.add_argument("--kb", default=str(DEFAULT_OUT))
    p = sub.add_parser("backfill"); p.add_argument("--kb", default=str(DEFAULT_OUT))
    p.add_argument("--limit", type=int); p.add_argument("--min-len", type=int, default=400)
    p = sub.add_parser("fulltext"); p.add_argument("--kb", default=str(DEFAULT_OUT))
    p.add_argument("--key", required=True); p.add_argument("--offset", type=int, default=0)
    p.add_argument("--max-chars", type=int, default=20000); p.add_argument("--query", default="")
    p.add_argument("--refresh", action="store_true")
    p = sub.add_parser("gaps"); p.add_argument("--kb", default=str(DEFAULT_OUT))
    p.add_argument("--min-papers", type=int, default=20); p.add_argument("--min-insights", type=int, default=3)
    p.add_argument("--out")
    sub.add_parser("selftest")
    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "build":
        roots = [Path(x).expanduser() for x in (a.storage or [])]
        print(json.dumps(build(Path(a.zotero).expanduser(), Path(a.out), storage_roots=roots), ensure_ascii=False))
    elif a.cmd == "import":
        print(json.dumps(import_entries(Path(a.kb), Path(a.file)), ensure_ascii=False))
    elif a.cmd == "query":
        data = load_kb(Path(a.kb))
        pool = data.get(a.theme, []) if a.theme else [e for rows in data.values() for e in rows]
        for s, e in search(pool, a.q, a.n):
            print(f"{s:6.2f}\t{e['id']}\t{e.get('statement') or e.get('title','')[:80]}")
    elif a.cmd == "validate":
        print(json.dumps(validate(Path(a.kb), a.net), ensure_ascii=False, indent=1))
    elif a.cmd == "export":
        print(export_pack(Path(a.kb), a.theme, Path(a.out) if a.out else None, a.budget))
    elif a.cmd == "backfill":
        print(json.dumps(backfill(Path(a.kb), a.limit, a.min_len), ensure_ascii=False))
    elif a.cmd == "fulltext":
        print(json.dumps(fulltext(Path(a.kb), a.key, a.offset, a.max_chars, a.query, a.refresh),
                         ensure_ascii=False))
    elif a.cmd == "gaps":
        g = gaps(Path(a.kb), a.min_papers, a.min_insights)
        lines = ["# 主题覆盖体检", "",
                 f"阈值：文献 ≥{g['min_papers']} 条、蒸馏 ≥{g['min_insights']} 条", "",
                 "| 主题 | 名称 | 文献 | 有 DOI | 有摘要 | 年份中位 | 蒸馏 | 判定 |",
                 "|---|---|---|---|---|---|---|---|"]
        for r in g["rows"]:
            lines.append(f"| {r['theme']} | {r['name']} | {r['papers']} | {r['with_doi']} | {r['with_abstract']} | "
                         f"{r['year_median'] or '—'} | {r['insights']} | {r['status']} |")
        short = [r for r in g["rows"] if r["status"] == "不足"]
        if short:
            lines += ["", "## 需补文献的主题", ""]
            for r in short:
                lines.append(f"- **{r['theme']} {r['name']}**：现有文献 {r['papers']} 条、蒸馏 {r['insights']} 条；"
                             f"建议检索词：{', '.join(r['suggest'])}")
        md = "\n".join(lines) + "\n"
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(md, encoding="utf-8")
            print(a.out)
        else:
            print(md)
    elif a.cmd == "normalize":
        print(json.dumps(normalize(Path(a.kb)), ensure_ascii=False))
    elif a.cmd == "stats":
        data = load_kb(Path(a.kb))
        for tid, rows in sorted(data.items()):
            print(f"{tid}\t{len(rows)}\t" + json.dumps(Counter(e['kind'] for e in rows), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())