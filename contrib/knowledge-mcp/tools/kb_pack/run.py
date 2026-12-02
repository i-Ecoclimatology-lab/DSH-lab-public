#!/usr/bin/env python3
"""kb_pack · 只读工具：按主题（可多主题）导出可注入的知识包 Markdown。"""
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
    theme = str(p.get("theme", "")).strip()
    if not theme:
        raise SystemExit("theme 不能为空（支持逗号分隔，如 T4,T6）")
    md = kb.export_pack(kbp, theme, None, int(p.get("budget", 12000)))
    print(json.dumps({"theme": theme, "chars": len(md), "markdown": md}, ensure_ascii=False))


if __name__ == "__main__":
    main()
