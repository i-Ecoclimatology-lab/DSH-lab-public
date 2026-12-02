#!/usr/bin/env python3
"""kb_gaps · 只读工具：各主题的文献与蒸馏覆盖体检。"""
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
    g = kb.gaps(kbp, int(p.get("min_papers", 20)), int(p.get("min_insights", 3)))
    print(json.dumps(g, ensure_ascii=False))


if __name__ == "__main__":
    main()
