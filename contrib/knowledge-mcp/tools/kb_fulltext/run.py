#!/usr/bin/env python3
"""kb_fulltext · 只读工具：取一篇文献的 PDF 正文（可给 query 只取相关段落）。"""
import argparse, json, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import kb  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", required=True)
    a = ap.parse_args()
    p = json.loads(a.params)
    key = str(p.get("key", "")).strip()
    if not key:
        raise SystemExit("key 不能为空（paper:<KEY>／zotero:KEY／doi:10.xxxx 或裸 DOI）")
    kbp = Path(p.get("kb") or (REPO / "data" / "kb"))
    r = kb.fulltext(kbp, key, int(p.get("offset", 0)), int(p.get("max_chars", 20000)),
                    str(p.get("query", "")), bool(p.get("refresh", False)))
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
