#!/usr/bin/env python3
"""六道闸的接线：把 v1 原型（ops/proto/v1_citation_gate.py）的判据接到真实稿件与 run 上。

设计：docs/02-产品与路线/科研智能体-范式与常规科学-总体设计与分步计划-20261128.md §4（闸层）与 §5 阶段 1。

四道闸（G5 口径由账本写入时强制，G6 新颖性留到阶段 4）：
  G1 引用可解析：抽出 DOI 与 arXiv id，逐条向官方端点核「是否存在、是否是这一篇」。
  G2 数值溯源：正文里的数字必须同行带出处标记〔run:…/doc:…/data:…#loc〕，或带白名单〔nopointer:理由〕。
  G3 复现：按账本里记的 cmd 步重放，比 stdout 的 sha256。
  G4 人审表：从 claims.jsonl 生成 CSV，判定列留空给负责人填。

用法：
  python3 gates.py g1 稿件.md [--json out.json] [--offline]
  python3 gates.py g2 稿件.md [--json out.json] [--min-coverage 1.0]
  python3 gates.py g3 <run-id> [--db out/research/ledger.sqlite] [--dry-run]
  python3 gates.py g4 claims.jsonl --out review.csv
  python3 gates.py selftest

退出码：0 全过；1 有未过项；2 用法或输入错误。
"""
from __future__ import annotations

import os

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(os.environ.get('KB_MCP_ROOT') or Path(__file__).resolve().parent)
DEFAULT_DB = REPO / "out" / "research" / "ledger.sqlite"
def _ua() -> str:
    email = os.environ.get("KB_CONTACT_EMAIL", "").strip()
    return f"kb-tools/0.3 (mailto:{email})" if email else "kb-tools/0.3"


UA = _ua()

DOI_RE = re.compile(
    r"\b10\.\d{4,9}/[^\s\u3000-\u303f\u4e00-\u9fff\uff00-\uffef<>\"'`]+"
)
ARXIV_RE = re.compile(r"(?:arXiv:\s*|arxiv\.org/abs/)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
POINTER_RE = re.compile(r"〔((?:run|doc|data|tool|doi|arxiv):[^〕#]+)(?:#([^〕]+))?〕")
NOPOINTER_RE = re.compile(r"〔nopointer[:：]\s*([^〕]*)〕")
NUM_RE = re.compile(r"(?<![\w.§#/-])\d+(?:\.\d+)?(?:\s?[%‰])?")
SKIP_CONTEXT = re.compile(r"(?:Fig\.?|Figure|Table|图|表|§|v)\s*\d", re.I)

G1_RC = {0: "ok", 1: "missing", 2: "wrong"}


# ------------------------------------------------------------------ G1
def extract_ids(text: str):
    dois = []
    for m in DOI_RE.finditer(text):
        d = m.group(0).rstrip(".,;:)。，；：）]}")
        if d not in dois:
            dois.append(d)
    return dois


def fetch_doi_csl(doi: str, timeout: float = 12.0):
    req = urllib.request.Request(
        f"https://doi.org/{doi}",
        headers={"Accept": "application/vnd.citationstyles.csl+json", "User-Agent": UA},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
            code = r.status
    except urllib.error.HTTPError as e:
        return {"status": "missing", "code": e.code, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"status": "unreachable", "error": repr(e)}
    try:
        meta = json.loads(body)
    except Exception:
        return {"status": "ok", "code": code, "title": None, "note": "非 CSL-JSON，只确认可达"}
    return {"status": "ok", "code": code, "title": meta.get("title"), "year": meta.get("issued")}


def fetch_arxiv_title(arxiv_id: str, timeout: float = 12.0):
    url = f"http://export.arxiv.org/api/query?id_list={arxiv_id}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return {"status": "unreachable", "error": repr(e)}
    entries = re.findall(r"<entry>(.*?)</entry>", body, re.S)
    if not entries:
        return {"status": "missing", "note": "arXiv 返回 200 但无 entry（id 不存在）"}
    block = entries[0]
    titles = re.findall(r"<title>(.*?)</title>", block, re.S)
    entry_title = re.sub(r"\s+", " ", titles[0]).strip() if titles else ""
    ids = re.findall(r"<id>([^<]+)</id>", block)
    if not entry_title or entry_title.lower() == "error":
        return {"status": "missing", "note": "arXiv entry 标题为 Error（该 id 不存在）"}
    return {"status": "ok", "title": entry_title, "id": ids[0] if ids else None}


def gate_g1(files, use_net=True, resolver=None) -> dict:
    """resolver(kind, ident) -> dict，可为测试注入假实现。"""
    resolver = resolver or (
        lambda kind, ident: fetch_doi_csl(ident) if kind == "doi" else fetch_arxiv_title(ident)
    )
    text = ""
    for f in files:
        text += Path(f).read_text(encoding="utf-8", errors="replace") + "\n"
    dois = extract_ids(text)
    arxivs = sorted({m.group(1) for m in ARXIV_RE.finditer(text)})
    rows = []
    for d in dois:
        if not use_net:
            rows.append({"kind": "doi", "id": d, "status": "unverified", "reason": "offline"})
            continue
        r = resolver("doi", d)
        rows.append({"kind": "doi", "id": d, "status": r.get("status"),
                     "title": r.get("title"), "reason": r.get("error") or r.get("note")})
    for a in arxivs:
        if not use_net:
            rows.append({"kind": "arxiv", "id": a, "status": "unverified", "reason": "offline"})
            continue
        r = resolver("arxiv", a)
        rows.append({"kind": "arxiv", "id": a, "status": r.get("status"),
                     "title": r.get("title"), "reason": r.get("error") or r.get("note")})
    bad = [r for r in rows if r["status"] not in ("ok", "unverified")]
    return {
        "gate": "G1",
        "files": [str(f) for f in files],
        "n_doi": len(dois),
        "n_arxiv": len(arxivs),
        "rows": rows,
        "ok": not bad,
        "blocked": bad,
    }


# ------------------------------------------------------------------ G2
def strip_code(text: str) -> str:
    """把围栏代码块与行内代码替换成等长空白行，保持行号不变。"""
    out_lines = []
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            out_lines.append("")
            continue
        if in_fence:
            out_lines.append("")
            continue
        out_lines.append(re.sub(r"`[^`]*`", "", line))
    return "\n".join(out_lines)


MASK_RES = [DOI_RE, ARXIV_RE, POINTER_RE, NOPOINTER_RE, re.compile(r"https?://\S+")]


def mask(line: str) -> str:
    """把 DOI／arXiv／URL／出处标记本身替换成等长空白，避免其中的数字被当成测量值。"""
    chars = list(line)
    for pat in MASK_RES:
        for m in pat.finditer(line):
            for i in range(m.start(), m.end()):
                chars[i] = " "
    return "".join(chars)


def is_ignorable(token: str, line: str, pos: int) -> tuple[bool, str]:
    raw = token.strip()
    core = raw.rstrip("%‰").replace(" ", "")
    if re.fullmatch(r"(19|20)\d{2}", core):
        return True, "year"
    left = line[max(0, pos - 8):pos]
    ctx = line[max(0, pos - 8):pos + 1]
    if SKIP_CONTEXT.search(ctx):
        return True, "ref"
    if re.search(r"(?:\d|[a-zA-Z])[.:]?\s*$", left) and re.search(r"^\s*[-*]?\s*\d+\s*[.、)]", line):
        return True, "listnum"
    return False, ""


def gate_g2(files, min_coverage: float = 1.0, show: int = 20) -> dict:
    per_file = []
    total = sourced = whitelisted = ignored = 0
    violations = []
    for f in files:
        p = Path(f)
        text = strip_code(p.read_text(encoding="utf-8", errors="replace"))
        f_total = f_sourced = f_white = f_ign = 0
        for lineno, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            if line.lstrip().startswith("#") or re.fullmatch(r"[|\-:\s]+", line):
                continue
            has_pointer = bool(POINTER_RE.search(line))
            nop = NOPOINTER_RE.search(line)
            if nop and len(nop.group(1).strip()) < 6:
                violations.append({"file": str(p), "line": lineno, "why": "nopointer 理由少于 6 字",
                                   "text": line.strip()[:90]})
            masked = mask(line)
            for m in NUM_RE.finditer(masked):
                tok = m.group(0)
                skip, why = is_ignorable(tok, masked, m.start())
                f_total += 1
                if skip:
                    f_ign += 1
                    continue
                if has_pointer:
                    f_sourced += 1
                elif nop and len(nop.group(1).strip()) >= 6:
                    f_white += 1
                else:
                    violations.append({"file": str(p), "line": lineno, "why": "无出处",
                                       "token": tok.strip(), "text": line.strip()[:90]})
        per_file.append({"file": str(p), "numbers": f_total, "sourced": f_sourced,
                         "whitelisted": f_white, "ignored": f_ign})
        total += f_total
        sourced += f_sourced
        whitelisted += f_white
        ignored += f_ign
    measurable = total - ignored
    coverage = (sourced / measurable) if measurable else 1.0
    return {
        "gate": "G2",
        "per_file": per_file,
        "numbers": total,
        "ignored": ignored,
        "sourced": sourced,
        "whitelisted": whitelisted,
        "unsourced": measurable - sourced - whitelisted,
        "coverage": round(coverage, 4),
        "ok": coverage >= min_coverage,
        "violations": violations[:show],
        "violations_total": len(violations),
    }


# ------------------------------------------------------------------ G3
def gate_g3(run: str, db: Path, dry_run: bool = False, timeout: float = 600.0) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    steps = con.execute(
        "SELECT seq,cmd,exit,stdout_sha FROM steps WHERE run=? AND kind='cmd' ORDER BY seq", (run,)
    ).fetchall()
    con.close()
    if not steps:
        return {"gate": "G3", "run": run, "ok": False, "error": "该 run 没有 kind=cmd 的步骤，无可重放"}
    rows = []
    ok = True
    for s in steps:
        cmd = s["cmd"] or ""
        if dry_run:
            rows.append({"seq": s["seq"], "cmd": cmd, "dry_run": True})
            continue
        try:
            out = subprocess.run(cmd, shell=True, cwd=str(REPO), capture_output=True,
                                 text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            rows.append({"seq": s["seq"], "cmd": cmd, "passed": False, "reason": "超时"})
            ok = False
            continue
        digest = hashlib.sha256(out.stdout.encode("utf-8")).hexdigest()
        rec = s["stdout_sha"]
        passed = (out.returncode == s["exit"]) if s["exit"] is not None else out.returncode == 0
        if rec:
            passed = passed and digest == rec
        else:
            rec_note = "该步未记 stdout sha，只比退出码"
            rows.append({"seq": s["seq"], "cmd": cmd, "passed": passed, "reason": rec_note,
                         "stdout_sha": digest[:16]})
            ok = ok and passed
            continue
        rows.append({"seq": s["seq"], "cmd": cmd, "passed": passed,
                     "stdout_sha": digest[:16], "recorded": rec[:16]})
        ok = ok and passed
    return {"gate": "G3", "run": run, "ok": ok, "rows": rows}


# ------------------------------------------------------------------ G4
G4_HEADER = ["id", "text", "citations", "pointer", "引用可解析", "数值可溯源", "结论可靠性1-5", "备注"]


def gate_g4(claims_path: Path, out_path: Path) -> dict:
    rows = []
    for i, line in enumerate(claims_path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            c = json.loads(line)
        except Exception as e:  # noqa: BLE001
            raise SystemExit(f"claims 第 {i} 行不是 JSON：{e!r}")
        cits = c.get("citations") or []
        ptr = c.get("pointer") or []
        rows.append([c.get("id", f"c{i}"), (c.get("text") or "")[:160],
                     ";".join(cits), ";".join(ptr), "", "", "", ""])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(G4_HEADER)
        w.writerows(rows)
    return {"gate": "G4", "claims": len(rows), "out": str(out_path), "ok": True,
            "note": "判定列留空：负责人填「引用可解析/数值可溯源/结论可靠性/备注」四列"}


# ------------------------------------------------------------------ selftest

# ---------- G7 专名闸 ----------
# 目的：拦住「把别人的模型/数据集说成我们的」这一类错。判据不是「这个词认不认识」，
# 而是「在我们自己这句话里出现的专名，是否属于我们」。词表分三类，见 research-agent/kb/proper_nouns.json。
OWN_CUES = ("我们", "我组", "课题组", "本组", "团队", "we ", "our ", "our group", "our lab")
SENT_SPLIT = re.compile(r"[。！？；\n]|(?<=[.!?])\s+")


def load_lexicon(path: Path) -> dict:
    import json
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for k, names in raw.get("classes", {}).items():
        out[k] = [(n, re.compile(r"(?<![A-Za-z0-9])" + re.escape(n) + r"(?![A-Za-z0-9])", re.I)) for n in names]
    return out


def _default_lexicon() -> Path:
    """优先用本组词表 proper_nouns.json；没有就回落到公开示例 proper_nouns.example.json。
    这样同一份代码在私有仓库与公开镜像里都能跑，公开版不会带上本组词表。"""
    here = Path(__file__).resolve().parent / "kb"
    own = here / "proper_nouns.json"
    return own if own.exists() else here / "proper_nouns.example.json"


def gate_g7(files, lexicon_path: Path, allow_extra: list[str] | None = None, show: int = 20) -> dict:
    lex = load_lexicon(lexicon_path)
    allow_extra = allow_extra or []
    violations, checked, sentences = [], 0, 0
    for f in files:
        p = Path(f)
        text = strip_code(p.read_text(encoding="utf-8"))
        for lineno, line in enumerate(text.splitlines(), 1):
            for sent in SENT_SPLIT.split(line):
                if not sent or not any(c.lower() in sent.lower() for c in OWN_CUES):
                    continue
                sentences += 1
                for cls in ("other", "institutional", "competitor"):
                    for name, rx in lex.get(cls, []):
                        if rx.search(sent):
                            checked += 1
                            # ① 句中已声明归属（「不是我们」「单位条件」）→ 不算违规
                            if any(x in sent for x in ("不是我们", "不属于我们", "不属于本组", "非本组",
                                                       "单位", "平台", "not our", "not part of")):
                                continue
                            # ② 名称前紧邻对比/引用语（compare with / 与 … 对比 / published …）→ 是对照，不是自称
                            m = rx.search(sent)
                            if m:
                                window = sent[max(0, m.start() - 24):m.start()]
                                if re.search(r"(compare|compared|comparison|versus|vs\.?|与|和|跟|参照|引自|published)\s*[^，。；,;:]{0,15}$",
                                             window, re.I):
                                    continue
                            violations.append({"file": str(p), "line": lineno, "class": cls, "name": name,
                                               "text": sent.strip()[:110]})
    return {"files": [str(x) for x in files], "own_sentences": sentences, "hits": checked,
            "violations_total": len(violations), "violations": violations[:show],
            "ok": not violations}

def selftest(use_net: bool = False, verbose: bool = True) -> int:
    fails = []

    def ok(label, cond, extra=""):
        if cond:
            if verbose:
                print(f"PASS  {label}")
        else:
            fails.append(f"{label} {extra}")
            print(f"FAIL  {label}  {extra}")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---- G1：注入假 resolver，不必上网也能测「判据」
        md = tmp / "g1.md"
        md.write_text(
            "真实 DOI 10.1038/s41586-026-10265-5 与 arXiv:2408.06292。\n"
            "编造 DOI 10.9999/yz.fabricated.2026.0001，编造 arXiv:2699.99999。\n",
            encoding="utf-8",
        )
        truth = {"10.1038/s41586-026-10265-5": {"status": "ok", "title": "Towards end-to-end automation of AI research"}}
        arxiv_truth = {"2408.06292": {"status": "ok", "title": "The AI Scientist"}}

        def fake(kind, ident):
            if kind == "doi":
                return truth.get(ident, {"status": "missing", "code": 404})
            return arxiv_truth.get(ident, {"status": "missing", "note": "entry 标题为 Error"})

        r = gate_g1([md], use_net=True, resolver=fake)
        ok("G1 抽出 2 DOI + 2 arXiv", r["n_doi"] == 2 and r["n_arxiv"] == 2, json.dumps(r, ensure_ascii=False)[:200])
        ok("G1 编造的两条被判非 ok", (not r["ok"]) and len(r["blocked"]) == 2,
           json.dumps(r["blocked"], ensure_ascii=False))
        ok("G1 真实两条拿到题名", all(x.get("title") for x in r["rows"] if x["status"] == "ok"))

        r = gate_g1([md], use_net=False)
        ok("G1 offline 只标 unverified、不误判", r["ok"] and all(x["status"] == "unverified" for x in r["rows"]))

        if use_net:
            live = gate_g1([md], use_net=True)
            ok("G1 真打 doi.org 与 arXiv：编造两条被抓", not live["ok"] and len(live["blocked"]) == 2,
               json.dumps(live["blocked"], ensure_ascii=False)[:300])
            ok("G1 真打：真实 DOI 拿到题名", any(
                x["kind"] == "doi" and x["status"] == "ok" and x.get("title") for x in live["rows"]))

        # ---- G2
        g2md = tmp / "g2.md"
        g2md.write_text(
            "# 标题\n"
            "PM 判出 77 个高风险物种〔run:r-20261122-101010-ab12#species.high_risk.PM〕。\n"
            "这一段没有出处，却写了 0.231 与 78%。\n"
            "白名单行：全文分 3 节〔nopointer:章节序号，非测量值〕。\n"
            "年份 2026 与图 Fig. 2 不算测量值。\n"
            "```\n代码块里的 0.999 不算\n```\n"
            "坏白名单：这里 42 个〔nopointer:短〕。\n",
            encoding="utf-8",
        )
        r2 = gate_g2([g2md])
        ok("G2 抓到无出处数字", r2["unsourced"] >= 2, json.dumps(r2, ensure_ascii=False)[:300])
        ok("G2 带 pointer 的行算已溯源", r2["sourced"] >= 1)
        ok("G2 白名单计入但不计入已溯源", r2["whitelisted"] >= 1)
        ok("G2 代码块/年份/图号被忽略", r2["ignored"] >= 2, f"ignored={r2['ignored']}")
        ok("G2 白名单理由过短被抓", any("nopointer" in v["why"] for v in r2["violations"]))
        ok("G2 覆盖率<1 时判红", r2["ok"] is False)

        clean = tmp / "clean.md"
        clean.write_text("结论：中位损失 0.421〔run:r-1#m〕。\n", encoding="utf-8")
        r2b = gate_g2([clean])
        ok("G2 全溯源时判绿", r2b["ok"] is True and r2b["coverage"] == 1.0, json.dumps(r2b, ensure_ascii=False))

        # ---- G3
        db = tmp / "l.sqlite"
        con = sqlite3.connect(db)
        con.executescript(Path(REPO / "research-agent" / "ledger.py").read_text(encoding="utf-8")
                          .split('SCHEMA = """')[1].split('"""')[0])
        good_sha = hashlib.sha256(b"1\n").hexdigest()
        con.execute("INSERT INTO runs(id,project,title,status,created) VALUES('r-t','t','t','open','now')")
        con.execute("INSERT INTO steps(run,seq,ts,kind,cmd,exit,stdout_sha) VALUES('r-t',1,'now','cmd','echo 1',0,?)",
                    (good_sha,))
        con.execute("INSERT INTO steps(run,seq,ts,kind,cmd,exit,stdout_sha) VALUES('r-t',2,'now','cmd','echo 2',0,?)",
                    ("0" * 64,))
        con.commit()
        con.close()
        r3 = gate_g3("r-t", db)
        ok("G3 一致步判过、不一致步判不过", (not r3["ok"]) and [x["passed"] for x in r3["rows"]] == [True, False],
           json.dumps(r3, ensure_ascii=False)[:300])

        # ---- G4
        claims = tmp / "claims.jsonl"
        claims.write_text(
            json.dumps({"id": "c1", "text": "PM 高估中位损失", "citations": ["doi:10.1038/s41586-026-11265-1"],
                        "pointer": ["run:r-1#m"]}, ensure_ascii=False) + "\n", encoding="utf-8")
        out = tmp / "review.csv"
        r4 = gate_g4(claims, out)
        head = out.read_text(encoding="utf-8").splitlines()
        ok("G4 表头与行数正确", r4["claims"] == 1 and head[0].count(",") == len(G4_HEADER) - 1)
        ok("G4 判定列留空", head[1].endswith(",,,,"))

        # ---- G7：专名闸
        lexp = tmp / "lex.json"
        lexp.write_text(json.dumps({"classes": {
            "own": ["CLM", "CESM"],
            "institutional": ["ORCHIDEE"],
            "other": ["JULES"]}}, ensure_ascii=False), encoding="utf-8")
        good = tmp / "g7_good.md"
        good.write_text("我们组最常用的陆面模式是 CLM，CLM-Palm 是范老师博士期间的原创成果。\n", encoding="utf-8")
        r = gate_g7([good], lexp)
        ok("G7 正例通过（我们＋CLM）", r["ok"] and r["own_sentences"] == 1, str(r))

        bad = tmp / "g7_bad.md"
        bad.write_text("我们组主要用 ORCHIDEE 做陆面模拟，也用过 JULES。\n", encoding="utf-8")
        r = gate_g7([bad], lexp)
        ok("G7 抓出单位模型被写成我们的", not r["ok"] and {v["name"] for v in r["violations"]} >= {"ORCHIDEE"}, str(r["violations"][:2]))
        ok("G7 抓出他人模式被写成我们的", any(v["name"] == "JULES" for v in r["violations"]), str(r["violations"]))

        excused = tmp / "g7_excused.md"
        excused.write_text("ORCHIDEE 是法国的陆面模式，不是我们组的模型；研究院平台层面调试过。\n", encoding="utf-8")
        r = gate_g7([excused], lexp)
        ok("G7 负对照：写明「不是我们」不误报", r["ok"], str(r["violations"]))

    print()
    if fails:
        print(f"selftest 失败 {len(fails)} 项：")
        for f in fails:
            print("  -", f)
        return 1
    print("selftest 全绿")
    return 0


# ------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="G1–G4 闸（引用/数值/复现/人审）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("g1")
    p.add_argument("files", nargs="+")
    p.add_argument("--json")
    p.add_argument("--offline", action="store_true")

    p = sub.add_parser("g2")
    p.add_argument("files", nargs="+")
    p.add_argument("--json")
    p.add_argument("--min-coverage", type=float, default=1.0)
    p.add_argument("--show", type=int, default=20)

    p = sub.add_parser("g3")
    p.add_argument("run")
    p.add_argument("--db", default=str(DEFAULT_DB))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json")

    p = sub.add_parser("g4")
    p.add_argument("claims")
    p.add_argument("--out", required=True)

    p = sub.add_parser("g7")
    p.add_argument("files", nargs="+")
    p.add_argument("--lexicon", default=str(REPO / "research-agent" / "kb" / "proper_nouns.json"))
    p.add_argument("--json")

    p = sub.add_parser("selftest")
    p.add_argument("--net", action="store_true", help="额外跑真打 doi.org 与 arXiv 的正反例")

    a = ap.parse_args(argv)

    if a.cmd == "selftest":
        return selftest(use_net=a.net)

    if a.cmd == "g7":
        r = gate_g7(a.files, Path(a.lexicon))
        if a.json:
            Path(a.json).parent.mkdir(parents=True, exist_ok=True)
            Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            print(a.json)
        else:
            print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r["ok"] else 1

    if a.cmd == "g1":
        r = gate_g1(a.files, use_net=not a.offline)
    elif a.cmd == "g2":
        r = gate_g2(a.files, min_coverage=a.min_coverage, show=a.show)
    elif a.cmd == "g3":
        r = gate_g3(a.run, Path(a.db), dry_run=a.dry_run)
    else:
        r = gate_g4(Path(a.claims), Path(a.out))

    if getattr(a, "json", None):
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(a.json)
    else:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())