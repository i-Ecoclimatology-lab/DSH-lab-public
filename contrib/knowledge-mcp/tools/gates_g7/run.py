#!/usr/bin/env python3
"""gates_g7 · 只读工具：检查一段文字里「我们/课题组」句是否误用了他人或单位层面的模型名。"""
import argparse, json, os, sys, tempfile
from pathlib import Path

REPO = Path(os.environ.get('KB_MCP_ROOT') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(REPO))
import gates  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", required=True)
    a = ap.parse_args()
    p = json.loads(a.params)
    text = p.get("text", "")
    if len(text.strip()) < 4:
        raise SystemExit("text 太短")
    lex = Path(p.get("lexicon") or gates._default_lexicon())
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "draft.md"
        f.write_text(text, encoding="utf-8")
        r = gates.gate_g7([f], lex)
    print(json.dumps({"ok": r["ok"], "own_sentences": r["own_sentences"], "hits": r["hits"],
                      "violations_total": r["violations_total"],
                      "violations": [{"name": v["name"], "class": v["class"], "text": v["text"]}
                                     for v in r["violations"]]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
