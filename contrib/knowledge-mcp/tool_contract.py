#!/usr/bin/env python3
"""工具契约（tool contract）：把「可信方法」变成可校验的对象。

设计依据：docs/02-产品与路线/科研智能体-范式与常规科学-总体设计与分步计划-20261128.md §3.2、§5 阶段 0／阶段 2。
移植自 Paper2Agent 的四条纪律（references/tool-selection-and-wrapping.md 等），换成本地口径：
  1. 工具必须绑定仓库里的既有实现（source_bind），**不得自造算法**；
  2. 必须有参考输出与容差（reference ＋ tolerance），否则无法判断「跑对了没有」；
  3. 必须有接受用例（acceptance），其中至少一条是「坏输入应报错」；
  4. 必须写明验证范围与已知限制（limits），不许把「通过接受用例」说成「整个仓库正确」。

用法：
  python3 research-agent/tool_contract.py check research-agent/tools/<name>/manifest.json
  python3 research-agent/tool_contract.py run   research-agent/tools/<name>/manifest.json [--twice]
  python3 research-agent/tool_contract.py selftest

manifest.json 字段（全部必填，除标 optional）：
{
  "name": "v1_analysis_demo",
  "version": "0.1.0",
  "owner": "负责人",
  "purpose": "一句话：这个工具替人做什么",
  "source_bind": {"path": "ops/proto/v1_analysis_demo.py", "sha256": "…", "entry": "main()"},
  "runtime": {"interpreter": "python3", "offline": true, "timeout_seconds": 30},
  "io": {"inputs": ["无"], "outputs": ["stdout JSON"]},
  "reference": {"cmd": "python3 ops/proto/v1_analysis_demo.py --offline", "stdout_sha256": "…", "expect": {"n": 200}},
  "tolerance": {"abs": 1e-06},
  "acceptance": [{"case": "determinism", "check": "同一命令两次 stdout sha 相同"},
                 {"case": "bad-input", "check": "非法参数应以非零退出"}],
  "provenance": {"kind": "in-repo", "ref": "ops/proto/v1_analysis_demo.py"},
  "limits": "验证范围：…；已知限制：…"
}
"""
from __future__ import annotations

import os

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(os.environ.get('KB_MCP_ROOT') or Path(__file__).resolve().parent)
KINDS = {"in-repo", "doi", "dataset", "arxiv"}
REQUIRED = ("name", "version", "owner", "purpose", "source_bind", "runtime",
            "io", "reference", "tolerance", "acceptance", "provenance", "limits")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def check(manifest_path: Path) -> list[str]:
    """返回错误列表；空列表＝通过。任何一条不过都不得登记为工具。"""
    errs: list[str] = []
    try:
        m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"manifest 读不了或不是 JSON：{e!r}"]

    for k in REQUIRED:
        if k not in m or m[k] in (None, "", [], {}):
            errs.append(f"缺字段或为空：{k}")
    if errs:
        return errs

    sb = m["source_bind"]
    if not isinstance(sb, dict):
        errs.append("source_bind 必须是对象")
    else:
        for k in ("path", "sha256", "entry"):
            if not sb.get(k):
                errs.append(f"source_bind 缺 {k}")
        p = REPO / sb.get("path", "")
        if sb.get("path"):
            if str(sb["path"]).startswith("out/"):
                errs.append("绑定对象是产物目录 out/：工具必须绑定代码，不绑定产物")
            elif not p.exists():
                errs.append(f"绑定源码不存在：{sb['path']}")
            elif sb.get("sha256") and sha256_file(p) != sb["sha256"]:
                errs.append(
                    f"绑定源码 sha256 不符：manifest 写 {sb['sha256'][:12]}，实测 {sha256_file(p)[:12]}"
                    "（源码改过就重算并升 version）"
                )

    rt = m["runtime"]
    if not isinstance(rt, dict) or not rt.get("interpreter"):
        errs.append("runtime.interpreter 缺失")
    elif not isinstance(rt.get("timeout_seconds", 30), (int, float)) or rt.get("timeout_seconds", 30) <= 0:
        errs.append("runtime.timeout_seconds 必须为正数")

    ref = m["reference"]
    if not isinstance(ref, dict) or not ref.get("cmd"):
        errs.append("reference.cmd 缺失")
    elif not ref.get("stdout_sha256") and not ref.get("expect"):
        errs.append("reference 既无 stdout_sha256 也无 expect，无法判对错")

    tol = m["tolerance"]
    if not isinstance(tol, dict) or not any(k in tol for k in ("abs", "rel")):
        errs.append("tolerance 必须给 abs 或 rel")
    else:
        for k in ("abs", "rel"):
            if k in tol and (not isinstance(tol[k], (int, float)) or tol[k] <= 0):
                errs.append(f"tolerance.{k} 必须为正数")

    acc = m["acceptance"]
    if not isinstance(acc, list) or len(acc) < 2:
        errs.append("acceptance 至少两条（含一条坏输入应报错）")
    else:
        for i, a in enumerate(acc):
            if not isinstance(a, dict) or not a.get("case") or not a.get("check"):
                errs.append(f"acceptance[{i}] 缺 case 或 check")
        if not any("bad" in str(a.get("case", "")).lower() or "非法" in str(a.get("check", "")) for a in acc):
            errs.append("acceptance 里没有『坏输入应报错』的用例")

    prov = m["provenance"]
    if not isinstance(prov, dict) or prov.get("kind") not in KINDS:
        errs.append(f"provenance.kind 必须是 {sorted(KINDS)} 之一")
    elif not prov.get("ref"):
        errs.append("provenance.ref 缺失")

    if len(str(m["limits"])) < 10:
        errs.append("limits 太短：必须写清验证范围与已知限制（不许只写『无』）")
    return errs


def run_reference(manifest_path: Path, twice: bool = False) -> dict:
    m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    errs = check(Path(manifest_path))
    if errs:
        return {"ok": False, "errors": errs}

    cmd = m["reference"]["cmd"]
    timeout = m["runtime"].get("timeout_seconds", 30)
    out = subprocess.run(cmd, shell=True, cwd=str(REPO), capture_output=True,
                         text=True, timeout=timeout)
    digest = sha256_text(out.stdout)
    result = {"ok": True, "exit": out.returncode, "stdout_sha256": digest,
              "stderr_tail": out.stderr.strip().splitlines()[-3:]}

    exp = m["reference"].get("stdout_sha256")
    if exp and digest != exp:
        result["ok"] = False
        result.setdefault("errors", []).append(
            f"stdout sha256 不符：manifest {exp[:12]}，实测 {digest[:12]}")

    expect = m["reference"].get("expect") or {}
    if expect:
        try:
            got = json.loads(out.stdout)
        except Exception as e:  # noqa: BLE001
            result["ok"] = False
            result.setdefault("errors", []).append(f"stdout 不是 JSON，无法比对 expect：{e!r}")
            got = {}
        tol = m["tolerance"]
        for k, want in expect.items():
            have = got
            for part in str(k).split("."):
                have = have.get(part) if isinstance(have, dict) else None
            if isinstance(want, (int, float)) and isinstance(have, (int, float)):
                lim = tol.get("abs", 0) + abs(want) * tol.get("rel", 0)
                if abs(have - want) > lim:
                    result["ok"] = False
                    result.setdefault("errors", []).append(
                        f"expect.{k}：want {want} 得 {have}，超容差 {lim:g}")
            elif have != want:
                result["ok"] = False
                result.setdefault("errors", []).append(f"expect.{k}：want {want!r} 得 {have!r}")

    if twice:
        out2 = subprocess.run(cmd, shell=True, cwd=str(REPO), capture_output=True,
                              text=True, timeout=timeout)
        digest2 = sha256_text(out2.stdout)
        result["stdout_sha256_2"] = digest2
        result["deterministic"] = digest == digest2
        if digest != digest2:
            result["ok"] = False
            result.setdefault("errors", []).append(
                f"两次 stdout sha 不同（G3 复现闸）：{digest[:12]} vs {digest2[:12]}")
    return result


def selftest(verbose: bool = True) -> int:
    fails: list[str] = []

    def expect(label, cond, extra=""):
        if cond:
            if verbose:
                print(f"PASS  {label}")
        else:
            fails.append(f"{label} {extra}")
            print(f"FAIL  {label}  {extra}")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        script = tmp / "calc.py"
        script.write_text(
            "import json\nprint(json.dumps({'n': 3, 'mean': 2.0}, sort_keys=True))\n",
            encoding="utf-8",
        )
        good = {
            "name": "calc",
            "version": "0.1.0",
            "owner": "selftest",
            "purpose": "自测用最小工具",
            "source_bind": {"path": str(script), "sha256": sha256_file(script), "entry": "main()"},
            "runtime": {"interpreter": "python3", "offline": True, "timeout_seconds": 20},
            "io": {"inputs": ["无"], "outputs": ["stdout JSON"]},
            "reference": {
                "cmd": f"python3 {script}",
                "expect": {"n": 3, "mean": 2.0},
            },
            "tolerance": {"abs": 1e-6},
            "acceptance": [
                {"case": "determinism", "check": "两次 stdout sha 相同"},
                {"case": "bad-input", "check": "非法参数应以非零退出"},
            ],
            "provenance": {"kind": "in-repo", "ref": str(script)},
            "limits": "验证范围：仅字段与确定性；已知限制：不覆盖真实科研数据。",
        }
        gm = tmp / "good.json"
        gm.write_text(json.dumps(good), encoding="utf-8")

        expect("正例通过校验", check(gm) == [], str(check(gm)))
        r = run_reference(gm, twice=True)
        expect("正例跑通且确定性", r.get("ok") and r.get("deterministic") is True, json.dumps(r, ensure_ascii=False))

        def mutate(label, fn, needle):
            m = json.loads(json.dumps(good))
            fn(m)
            p = tmp / f"{label}.json"
            p.write_text(json.dumps(m), encoding="utf-8")
            errs = check(p)
            hit = any(needle in e for e in errs)
            expect(f"负对照：{label}", hit, str(errs))

        mutate("sha_mismatch", lambda m: m["source_bind"].__setitem__("sha256", "0" * 64), "sha256 不符")
        mutate("under_out", lambda m: m["source_bind"].__setitem__("path", "out/foo.py"), "out/")
        mutate("no_tolerance", lambda m: m.__setitem__("tolerance", {}), "tolerance")
        mutate("only_one_case", lambda m: m.__setitem__("acceptance", [{"case": "a", "check": "b"}]), "至少两条")
        mutate("no_bad_case", lambda m: m.__setitem__("acceptance", [
            {"case": "a1", "check": "b1"}, {"case": "a2", "check": "b2"}]), "坏输入")
        mutate("no_limits", lambda m: m.__setitem__("limits", "无"), "limits")
        mutate("bad_prov", lambda m: m["provenance"].__setitem__("kind", "blog"), "provenance.kind")
        mutate("missing_field", lambda m: m.pop("io"), "缺字段")

        # 参考输出不符的负例
        m = json.loads(json.dumps(good))
        m["reference"]["expect"] = {"n": 99}
        p = tmp / "wrong_expect.json"
        p.write_text(json.dumps(m), encoding="utf-8")
        r = run_reference(p)
        expect("负对照：参考输出不符被抓", r.get("ok") is False and any("expect.n" in e for e in r.get("errors", [])),
               json.dumps(r, ensure_ascii=False))

        # 源码改动后 sha 不符的负例（模拟「改了代码没升版本」）
        script.write_text(script.read_text(encoding="utf-8") + "\n# drift\n", encoding="utf-8")
        errs = check(gm)
        expect("负对照：源码漂移被抓", any("sha256 不符" in e for e in errs), str(errs))

    print()
    if fails:
        print(f"selftest 失败 {len(fails)} 项")
        return 1
    print("selftest 全绿")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="工具契约校验与参考输出比对")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check")
    p.add_argument("manifest")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("run")
    p.add_argument("manifest")
    p.add_argument("--twice", action="store_true")
    p.add_argument("--json", action="store_true")
    sub.add_parser("selftest")
    a = ap.parse_args(argv)

    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "check":
        errs = check(Path(a.manifest))
        if a.json:
            print(json.dumps({"ok": not errs, "errors": errs}, ensure_ascii=False, indent=1))
        else:
            for e in errs:
                print(f"BAD  {e}")
            print("OK  契约通过" if not errs else f"FAIL  {len(errs)} 项不合格")
        return 0 if not errs else 1
    r = run_reference(Path(a.manifest), twice=a.twice)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())