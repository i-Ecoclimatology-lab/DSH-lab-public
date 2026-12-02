#!/usr/bin/env python3
"""kb_query · 只读工具：在领域知识库（九主题＋M1＋S1）里做中英混检。"""
import argparse, json, os, sys
from pathlib import Path

REPO = Path(os.environ.get('KB_MCP_ROOT') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(REPO))
import kb  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", required=True)
    a = ap.parse_args()
    p = json.loads(a.params)
    kbp = Path(p.get("kb") or (REPO / "data" / "kb"))
    q = str(p.get("q", "")).strip()
    if not q:
        raise SystemExit("q 不能为空")
    theme = p.get("theme")
    top = int(p.get("top", 5))
    data = kb.load_kb(kbp)
    pool = data.get(theme, []) if theme else [e for rows in data.values() for e in rows]
    hits = [{"id": e["id"], "kind": e["kind"], "score": round(s, 4),
             "text": e.get("statement") or e.get("title", ""),
             "evidence": e.get("evidence", [])}
            for s, e in kb.search(pool, q, top)]
    print(json.dumps({"q": q, "theme": theme or "all", "n_pool": len(pool), "hits": hits},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
