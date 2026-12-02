#!/usr/bin/env python3
"""运行账本（run ledger）：科研智能体的「实验谱系 + 指标出处」底座。

设计依据：docs/02-产品与路线/科研智能体-范式与常规科学-总体设计与分步计划-20261128.md §4、§5 阶段 0。

三条强制（写入时拦截，不靠提示词自觉）：
  G2 数值溯源：每条指标必须指向本 run 已登记的产物（--source），并写清在产物里的位置（--loc）。
  G5 口径一致：每条指标必须登记口径版本（--calibre），口径变了就是新指标名或新口径串。
  谱系完整：父 run 必须存在；链接目标必须带合法 scheme（doi:/arxiv:/run:/tool:/doc:/data:）。

用法：
  python3 research-agent/ledger.py new-run --project pillet2026 --title "PM vs MD 换 PET 重算" --question "..."
  python3 research-agent/ledger.py step r-... --kind cmd --cmd "python3 x.py" --exit 0 --stdout-sha <sha>
  python3 research-agent/ledger.py artifact r-... out/research/.../metrics.json --role metrics
  python3 research-agent/ledger.py metric r-... median_ratio --value 0.231 --unit ratio --calibre "maxTSS/0km/v1" --source out/.../metrics.json --loc "0km.median"
  python3 research-agent/ledger.py link r-... contradicts doi:10.1038/s41586-026-11265-1
  python3 research-agent/ledger.py verify r-...
  python3 research-agent/ledger.py show r-... ｜ list ｜ export-md
  python3 research-agent/ledger.py selftest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(os.environ.get('KB_MCP_ROOT') or Path(__file__).resolve().parent)
DEFAULT_DB = REPO / "out" / "research" / "ledger.sqlite"

KINDS = {"cmd", "tool", "gate", "human", "note", "observe"}   # observe＝状态快照，不参与 G3 重放
RELS = {"supports", "contradicts", "refines", "derived_from", "uses_tool", "cites", "supersedes"}
SCHEMES = ("doi:", "arxiv:", "run:", "tool:", "doc:", "data:")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
  id TEXT PRIMARY KEY, project TEXT NOT NULL, title TEXT NOT NULL,
  question TEXT, parent TEXT, status TEXT NOT NULL DEFAULT 'open',
  conclusion TEXT, created TEXT NOT NULL, closed TEXT
);
CREATE TABLE IF NOT EXISTS steps(
  run TEXT NOT NULL, seq INTEGER NOT NULL, ts TEXT NOT NULL, kind TEXT NOT NULL,
  cmd TEXT, cwd TEXT, exit INTEGER, stdout_sha TEXT, seconds REAL, note TEXT,
  PRIMARY KEY(run, seq)
);
CREATE TABLE IF NOT EXISTS artifacts(
  run TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER,
  role TEXT, PRIMARY KEY(run, path)
);
CREATE TABLE IF NOT EXISTS metrics(
  run TEXT NOT NULL, name TEXT NOT NULL, value REAL NOT NULL, unit TEXT,
  calibre TEXT NOT NULL, source_path TEXT NOT NULL, source_loc TEXT NOT NULL,
  note TEXT, PRIMARY KEY(run, name)
);
CREATE TABLE IF NOT EXISTS links(
  run TEXT NOT NULL, rel TEXT NOT NULL, target TEXT NOT NULL,
  PRIMARY KEY(run, rel, target)
);
"""


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def connect(db: Path) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _rel(p: str) -> str:
    path = Path(p)
    if not path.is_absolute():
        return str(path)
    try:
        return str(path.resolve().relative_to(REPO))
    except ValueError:
        return str(path.resolve())


class Reject(Exception):
    """账本拒收：写入前置条件不满足。"""


# ---------------------------------------------------------------- commands
def cmd_new_run(con, project, title, question=None, parent=None, run_id=None, status="open"):
    if parent and not con.execute("SELECT 1 FROM runs WHERE id=?", (parent,)).fetchone():
        raise Reject(f"父 run 不存在：{parent}（谱系必须闭合）")
    rid = run_id or f"r-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    con.execute(
        "INSERT INTO runs(id,project,title,question,parent,status,created) VALUES(?,?,?,?,?,?,?)",
        (rid, project, title, question, parent, status, now()),
    )
    con.commit()
    return rid


def cmd_step(con, run, kind, cmd=None, cwd=None, exit_code=None, stdout_sha=None,
             seconds=None, note=None):
    if kind not in KINDS:
        raise Reject(f"step kind 非法：{kind}（允许 {sorted(KINDS)}）")
    if not con.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
        raise Reject(f"run 不存在：{run}")
    if kind == "cmd" and not cmd:
        raise Reject("kind=cmd 必须给 --cmd")
    seq = (con.execute("SELECT COALESCE(MAX(seq),0) FROM steps WHERE run=?", (run,)).fetchone()[0]) + 1
    con.execute(
        "INSERT INTO steps(run,seq,ts,kind,cmd,cwd,exit,stdout_sha,seconds,note) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (run, seq, now(), kind, cmd, cwd, exit_code, stdout_sha, seconds, note),
    )
    con.commit()
    return seq


def cmd_run_step(con, run, cmdline, timeout=600.0, note=None, observe=False):
    """执行一条命令并**记录 stdout sha**——G3 要能复现，必须记 sha，不能只记退出码。"""
    import subprocess
    import time as _t
    t0 = _t.time()
    proc = subprocess.run(cmdline, shell=True, capture_output=True, text=True,
                          timeout=timeout, cwd=str(REPO))
    secs = _t.time() - t0
    sha = hashlib.sha256(proc.stdout.encode()).hexdigest()
    # observe=True：这条命令的输出依赖当前数据（如 stats／list），记录但不参与 G3 重放
    seq = cmd_step(con, run, "observe" if observe else "cmd", cmd=cmdline, cwd=str(REPO),
                   exit_code=proc.returncode, stdout_sha=sha, seconds=secs, note=note)
    return seq, proc.returncode, sha


def cmd_artifact(con, run, path, role=None):
    if not con.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
        raise Reject(f"run 不存在：{run}")
    p = Path(path)
    if not p.is_absolute():
        p = REPO / p
    if not p.exists() or not p.is_file():
        raise Reject(f"产物不存在或不是文件：{path}")
    rel = _rel(str(p))
    digest = sha256_file(p)
    con.execute(
        "INSERT OR REPLACE INTO artifacts(run,path,sha256,bytes,role) VALUES(?,?,?,?,?)",
        (run, rel, digest, p.stat().st_size, role),
    )
    con.commit()
    return rel, digest


def cmd_metric(con, run, name, value, unit=None, calibre=None, source=None, loc=None, note=None):
    if not con.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
        raise Reject(f"run 不存在：{run}")
    if not calibre:
        raise Reject("G5：指标必须登记口径（--calibre），例如 maxTSS/0km/v1")
    if not source:
        raise Reject("G2：指标必须指向出处产物（--source），无出处的数字不入账")
    if not loc:
        raise Reject("G2：指标必须写清在产物里的位置（--loc），例如 0km.median")
    rel = _rel(str(Path(source).is_absolute() and Path(source) or (REPO / source)))
    row = con.execute("SELECT sha256 FROM artifacts WHERE run=? AND path=?", (run, rel)).fetchone()
    if not row:
        raise Reject(f"G2：出处产物未在本 run 登记：{rel}（先跑 artifact 子命令）")
    con.execute(
        "INSERT OR REPLACE INTO metrics(run,name,value,unit,calibre,source_path,source_loc,note)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (run, name, float(value), unit, calibre, rel, loc, note),
    )
    con.commit()
    return rel


def cmd_link(con, run, rel, target):
    if rel not in RELS:
        raise Reject(f"链接关系非法：{rel}（允许 {sorted(RELS)}）")
    if not target.startswith(SCHEMES):
        raise Reject(f"链接目标必须带 scheme {SCHEMES}，收到：{target}")
    if not con.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
        raise Reject(f"run 不存在：{run}")
    con.execute("INSERT OR REPLACE INTO links(run,rel,target) VALUES(?,?,?)", (run, rel, target))
    con.commit()


def cmd_conclusion(con, run, text, status="closed"):
    if not con.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
        raise Reject(f"run 不存在：{run}")
    con.execute("UPDATE runs SET conclusion=?, status=?, closed=? WHERE id=?", (text, status, now(), run))
    con.commit()


def cmd_verify(con, run):
    rows = con.execute("SELECT path,sha256,bytes FROM artifacts WHERE run=? ORDER BY path", (run,)).fetchall()
    if not rows:
        raise Reject(f"run {run} 没有登记任何产物，无可校验")
    bad = []
    for r in rows:
        p = REPO / r["path"]
        if not p.exists():
            bad.append((r["path"], "缺失", r["sha256"][:12], "-"))
            continue
        cur = sha256_file(p)
        if cur != r["sha256"]:
            bad.append((r["path"], "被改动", r["sha256"][:12], cur[:12]))
    return bad, len(rows)


def fetch_run(con, run):
    row = con.execute("SELECT * FROM runs WHERE id=?", (run,)).fetchone()
    if not row:
        raise Reject(f"run 不存在：{run}")
    d = dict(row)
    d["steps"] = [dict(x) for x in con.execute("SELECT * FROM steps WHERE run=? ORDER BY seq", (run,))]
    d["artifacts"] = [dict(x) for x in con.execute("SELECT * FROM artifacts WHERE run=? ORDER BY path", (run,))]
    d["metrics"] = [dict(x) for x in con.execute("SELECT * FROM metrics WHERE run=? ORDER BY name", (run,))]
    d["links"] = [dict(x) for x in con.execute("SELECT * FROM links WHERE run=? ORDER BY rel,target", (run,))]
    return d


def render_md(d) -> str:
    out = [f"# {d['title']}", ""]
    out.append(f"- run：`{d['id']}`｜项目：{d['project']}｜状态：{d['status']}")
    out.append(f"- 建账：{d['created']}" + (f"｜结账：{d['closed']}" if d["closed"] else ""))
    if d["parent"]:
        out.append(f"- 父 run：`{d['parent']}`")
    if d["question"]:
        out += ["", "## 问题", "", d["question"]]
    if d["conclusion"]:
        out += ["", "## 结论", "", d["conclusion"]]
    if d["metrics"]:
        out += ["", "## 指标（G2 出处 ＋ G5 口径）", "", "| 指标 | 值 | 单位 | 口径 | 出处 |", "|---|---|---|---|---|"]
        for m in d["metrics"]:
            out.append(
                f"| `{m['name']}` | {m['value']:g} | {m['unit'] or '-'} | `{m['calibre']}` | "
                f"`{m['source_path']}#{m['source_loc']}` |"
            )
    if d["artifacts"]:
        out += ["", "## 产物", "", "| 路径 | 字节 | sha256 |", "|---|---|---|"]
        for a in d["artifacts"]:
            out.append(f"| `{a['path']}` | {a['bytes']} | `{a['sha256'][:16]}…` |")
    if d["steps"]:
        out += ["", "## 步骤", "", "| # | 类型 | 命令/说明 | exit | stdout sha |", "|---|---|---|---|---|"]
        for s in d["steps"]:
            what = (s["cmd"] or s["note"] or "").replace("|", "\\|")
            if len(what) > 90:
                what = what[:87] + "…"
            out.append(
                f"| {s['seq']} | {s['kind']} | `{what}` | {s['exit'] if s['exit'] is not None else '-'} | "
                f"{(s['stdout_sha'] or '-')[:12]} |"
            )
    if d["links"]:
        out += ["", "## 关联", ""]
        for l in d["links"]:
            out.append(f"- {l['rel']} → `{l['target']}`")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- selftest
def selftest(verbose=True) -> int:
    import tempfile

    fails = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        db = tmp / "ledger.sqlite"
        con = connect(db)

        def ok(label, fn):
            try:
                fn()
                if verbose:
                    print(f"PASS  {label}")
            except Exception as e:  # noqa: BLE001
                fails.append(f"{label}: {e!r}")
                if verbose:
                    print(f"FAIL  {label}  {e!r}")

        def rej(label, fn, needle):
            try:
                fn()
            except Reject as e:
                if needle in str(e):
                    if verbose:
                        print(f"PASS  {label}（拒收理由命中「{needle}」）")
                    return
                fails.append(f"{label}: 拒收理由不含 {needle!r}，实为 {e!r}")
                print(f"FAIL  {label}  理由不符：{e!r}")
                return
            except Exception as e:  # noqa: BLE001
                fails.append(f"{label}: 异常类型不对 {e!r}")
                print(f"FAIL  {label}  非预期异常 {e!r}")
                return
            fails.append(f"{label}: 未拒收")
            print(f"FAIL  {label}  未拒收")

        # 正例链
        rid = cmd_new_run(con, "demo", "演示 run", "问题？", run_id="r-20261128-000000-aaaa")
        art = tmp / "m.json"
        art.write_text(json.dumps({"ok": 0.231}), encoding="utf-8")
        ok("建 run", lambda: None)

        def add_artifact():
            cmd_artifact(con, rid, str(art), role="metrics")

        ok("登记产物", add_artifact)

        def add_metric():
            cmd_metric(con, rid, "median_ratio", 0.231, "ratio", "maxTSS/0km/v1", str(art), "ok")

        ok("登记指标（带出处与口径）", add_metric)
        ok("登记链接", lambda: cmd_link(con, rid, "contradicts", "doi:10.1038/s41586-026-11265-1"))
        ok("登记步骤", lambda: cmd_step(con, rid, "cmd", cmd="echo 1", exit_code=0))
        ok("结账", lambda: cmd_conclusion(con, rid, "演示结论"))

        # 负对照
        rej("指标无 run", lambda: cmd_metric(con, "r-nope", "x", 1, None, "v1", str(art), "a"), "run 不存在")
        rej(
            "指标缺出处",
            lambda: cmd_metric(con, rid, "no_source", 1.0, "ratio", "v1", None, "a"),
            "G2",
        )
        rej(
            "指标缺口径",
            lambda: cmd_metric(con, rid, "no_calibre", 1.0, "ratio", None, str(art), "a"),
            "G5",
        )
        rej(
            "指标出处未登记",
            lambda: cmd_metric(con, rid, "unregistered", 1.0, "ratio", "v1", str(tmp / "other.json"), "a"),
            "未在本 run 登记",
        )
        rej("父 run 不存在", lambda: cmd_new_run(con, "demo", "t", parent="r-ghost"), "父 run 不存在")
        rej("链接 scheme 非法", lambda: cmd_link(con, rid, "cites", "s41586"), "scheme")
        rej("链接关系非法", lambda: cmd_link(con, rid, "likes", "doi:10.1/x"), "链接关系非法")
        rej("步骤 kind 非法", lambda: cmd_step(con, rid, "poetry"), "kind 非法")
        rej("产物缺失", lambda: cmd_artifact(con, rid, str(tmp / "nope.txt")), "不存在")

        # verify 的正负例
        bad, n = cmd_verify(con, rid)
        if bad or n != 1:
            fails.append(f"verify 正例：应 1 件无异常，实得 n={n} bad={bad}")
            print("FAIL  verify 正例")
        else:
            print("PASS  verify 正例（1 件一致）")

        art.write_text(json.dumps({"ok": 0.999}), encoding="utf-8")
        bad, n = cmd_verify(con, rid)
        if len(bad) == 1 and "改动" in bad[0][1]:
            print("PASS  verify 负例（篡改被抓）")
        else:
            fails.append(f"verify 负例未抓：{bad}")
            print(f"FAIL  verify 负例  {bad}")

        # 渲染与导出
        md = render_md(fetch_run(con, rid))
        if "contradicts" in md and "median_ratio" in md:
            print("PASS  export-md 渲染")
        else:
            fails.append("export-md 渲染缺内容")
            print("FAIL  export-md 渲染")

        con.close()

        # CLI 接线：`step --cmd` 不得覆盖子命令名（历史 bug：整条命令静默不落库）
        import subprocess
        cli = str(REPO / "research-agent" / "ledger.py")
        db2 = tmp / "cli.sqlite"
        r = subprocess.run([sys.executable, cli, "--db", str(db2), "new-run", "--project", "p", "--title", "t"],
                           capture_output=True, text=True)
        rid2 = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
        r2 = subprocess.run([sys.executable, cli, "--db", str(db2), "step", rid2, "--kind", "cmd",
                             "--cmd", "echo hi", "--exit", "0"], capture_output=True, text=True)
        n = sqlite3.connect(db2).execute("SELECT COUNT(*) FROM steps").fetchone()[0]
        if r2.returncode == 0 and n == 1:
            if verbose:
                print("PASS  CLI step 真的落库（防 --cmd 覆盖子命令）")
        else:
            fails.append(f"CLI step 落库失败 rc={r2.returncode} rows={n}")
            print("FAIL  CLI step 真的落库（防 --cmd 覆盖子命令）")

        # run-step：必须记 stdout sha，两次执行同一命令 sha 相同（G3 才有判据）
        r3 = subprocess.run([sys.executable, cli, "--db", str(db2), "run-step", rid2,
                             "--cmd", "printf abc"], capture_output=True, text=True)
        r4 = subprocess.run([sys.executable, cli, "--db", str(db2), "run-step", rid2,
                             "--cmd", "printf abc"], capture_output=True, text=True)
        shas = [x[0] for x in sqlite3.connect(db2).execute(
            "SELECT stdout_sha FROM steps WHERE cmd='printf abc' ORDER BY seq").fetchall()]
        if r3.returncode == 0 and len(shas) == 2 and shas[0] == shas[1] and shas[0]:
            if verbose:
                print("PASS  run-step 记 stdout sha，且同命令两次一致")
        else:
            fails.append(f"run-step sha 异常 {shas}")
            print("FAIL  run-step 记 stdout sha，且同命令两次一致")

    print()
    if fails:
        print(f"selftest 失败 {len(fails)} 项：")
        for f in fails:
            print("  -", f)
        return 1
    print("selftest 全绿")
    return 0


# ---------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="运行账本（G2 出处 / G5 口径 / 谱系闭合）")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("new-run")
    p.add_argument("--project", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--question")
    p.add_argument("--parent")
    p.add_argument("--id")

    p = sub.add_parser("step")
    p.add_argument("run")
    p.add_argument("--kind", required=True)
    # 注意：不能用 dest="cmd"，那会覆盖子命令名（历史 bug：step 一直静默不落库）
    p.add_argument("--cmd", dest="cmdline")
    p.add_argument("--cwd")
    p.add_argument("--exit", type=int)
    p.add_argument("--stdout-sha")
    p.add_argument("--seconds", type=float)
    p.add_argument("--note")

    p = sub.add_parser("run-step")
    p.add_argument("run")
    p.add_argument("--cmd", dest="cmdline", required=True)
    p.add_argument("--timeout", type=float, default=600.0)
    p.add_argument("--observe", action="store_true", help="状态快照命令：记录但不参与 G3 重放")
    p.add_argument("--note")

    p = sub.add_parser("artifact")
    p.add_argument("run")
    p.add_argument("path")
    p.add_argument("--role")

    p = sub.add_parser("metric")
    p.add_argument("run")
    p.add_argument("name")
    p.add_argument("--value", required=True, type=float)
    p.add_argument("--unit")
    p.add_argument("--calibre", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--loc", required=True)
    p.add_argument("--note")

    p = sub.add_parser("link")
    p.add_argument("run")
    p.add_argument("rel")
    p.add_argument("target")

    p = sub.add_parser("conclusion")
    p.add_argument("run")
    p.add_argument("text", nargs="+")

    p = sub.add_parser("verify")
    p.add_argument("run")

    p = sub.add_parser("show")
    p.add_argument("run")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("list")
    p.add_argument("--project")
    p.add_argument("--limit", type=int, default=20)

    p = sub.add_parser("export-md")
    p.add_argument("run")
    p.add_argument("--out")

    sub.add_parser("selftest")

    a = ap.parse_args(argv)
    if a.cmd == "selftest":
        return selftest()

    con = connect(Path(a.db))
    try:
        if a.cmd == "new-run":
            print(cmd_new_run(con, a.project, a.title, a.question, a.parent, a.id))
        elif a.cmd == "step":
            print(cmd_step(con, a.run, a.kind, a.cmdline, a.cwd, a.exit, a.stdout_sha, a.seconds, a.note))
        elif a.cmd == "run-step":
            seq, rc, sha = cmd_run_step(con, a.run, a.cmdline, a.timeout, a.note, a.observe)
            print(f"{seq}\t退出码 {rc}\tstdout_sha {sha[:16]}")
        elif a.cmd == "artifact":
            rel, digest = cmd_artifact(con, a.run, a.path, a.role)
            print(f"{rel}\t{digest}")
        elif a.cmd == "metric":
            print(cmd_metric(con, a.run, a.name, a.value, a.unit, a.calibre, a.source, a.loc, a.note))
        elif a.cmd == "link":
            cmd_link(con, a.run, a.rel, a.target)
            print("ok")
        elif a.cmd == "conclusion":
            cmd_conclusion(con, a.run, " ".join(a.text))
            print("ok")
        elif a.cmd == "verify":
            bad, n = cmd_verify(con, a.run)
            if bad:
                for path, why, old, cur in bad:
                    print(f"BAD  {path}  {why}  {old} → {cur}")
                return 1
            print(f"OK  {n} 件产物与账本一致")
        elif a.cmd == "show":
            d = fetch_run(con, a.run)
            print(json.dumps(d, ensure_ascii=False, indent=1) if a.json else render_md(d))
        elif a.cmd == "list":
            q = "SELECT id,project,title,status,created FROM runs"
            args = []
            if a.project:
                q += " WHERE project=?"
                args.append(a.project)
            q += " ORDER BY created DESC LIMIT ?"
            args.append(a.limit)
            for r in con.execute(q, args):
                print(f"{r['id']}\t{r['status']}\t{r['project']}\t{r['title']}")
        elif a.cmd == "export-md":
            md = render_md(fetch_run(con, a.run))
            if a.out:
                Path(a.out).write_text(md, encoding="utf-8")
                print(a.out)
            else:
                print(md)
    except Reject as e:
        print(f"拒收：{e}", file=sys.stderr)
        return 2
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())