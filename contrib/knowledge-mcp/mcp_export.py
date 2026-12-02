#!/usr/bin/env python3
"""把已通过契约校验的工具导出成 stdio MCP server（不改工具本身）。

设计依据：docs/02-产品与路线/科研智能体-范式与常规科学-总体设计与分步计划-20261128.md §5 阶段 2。
移植自 Paper2Agent 的 MCP 层：tools / 参数 schema / 可远程托管。差别是这里的工具必须先过
tool_contract 的五条硬约束（绑定源码、参考输出、容差、坏输入用例、验证范围），否则不给导出。

协议：stdio，换行分隔的 JSON-RPC 2.0。实现 initialize / tools/list / tools/call / ping。

用法：
  python3 research-agent/mcp_export.py build research-agent/tools/<name>/manifest.json [--out DIR]
  python3 research-agent/mcp_export.py check research-agent/tools/<name>/manifest.json
  python3 research-agent/mcp_export.py selftest
"""
from __future__ import annotations

import os

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(os.environ.get('KB_MCP_ROOT') or Path(__file__).resolve().parent)
sys.path.insert(0, str(REPO / "research-agent"))
from tool_contract import check as contract_check  # noqa: E402

PROTOCOL = "2024-11-05"

SERVER_TEMPLATE = '''#!/usr/bin/env python3
"""由 research-agent/mcp_export.py 生成的 MCP server（stdio）。不要手改，改 manifest 后重新 build。"""
import json, os, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("RESEARCH_AGENT_REPO", "{repo}"))
MANIFEST = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
MCP = MANIFEST["mcp"]


def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
    sys.stdout.flush()


def result(mid, payload):
    send({{"jsonrpc": "2.0", "id": mid, "result": payload}})


def error(mid, code, message):
    send({{"jsonrpc": "2.0", "id": mid, "error": {{"code": code, "message": message}}}})


def call_tool(args):
    argv = list(MCP["argv"]) + ["--params", json.dumps(args, ensure_ascii=False)]
    p = subprocess.run(argv, cwd=str(REPO), capture_output=True, text=True, timeout=MCP.get("timeout", 120))
    if p.returncode != 0:
        return True, "工具以非零退出（%d）：%s" % (p.returncode, (p.stderr or p.stdout).strip()[-800:])
    try:
        payload = json.loads(p.stdout)
    except Exception as e:
        return True, "工具 stdout 不是 JSON：%r；尾部=%s" % (e, p.stdout.strip()[-300:])
    return False, json.dumps(payload, ensure_ascii=False, sort_keys=True)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        mid = msg.get("id")
        method = msg.get("method")
        if method == "initialize":
            result(mid, {{"protocolVersion": "{proto}", "capabilities": {{"tools": {{}}}},
                        "serverInfo": {{"name": MCP["serverName"], "version": MANIFEST["version"]}}}})
        elif method == "notifications/initialized":
            continue
        elif method == "ping":
            result(mid, {{}})
        elif method == "tools/list":
            result(mid, {{"tools": [{{
                "name": MCP["toolName"], "description": MCP["description"],
                "inputSchema": MCP["inputSchema"]}}]}})
        elif method == "tools/call":
            params = msg.get("params") or {{}}
            if params.get("name") != MCP["toolName"]:
                error(mid, -32602, "未知工具：%s" % params.get("name"))
                continue
            args = params.get("arguments") or {{}}
            missing = [k for k in MCP["inputSchema"].get("required", []) if k not in args]
            if missing:
                error(mid, -32602, "缺参数：%s" % ",".join(missing))
                continue
            is_err, text = call_tool(args)
            result(mid, {{"content": [{{"type": "text", "text": text}}], "isError": is_err}})
        else:
            error(mid, -32601, "不支持的方法：%s" % method)


if __name__ == "__main__":
    main()
'''


def build(manifest_path: Path, out_dir: Path | None = None) -> Path:
    errs = contract_check(manifest_path)
    if errs:
        raise SystemExit("契约未通过，拒绝导出：\n  - " + "\n  - ".join(errs))
    m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if "mcp" not in m:
        raise SystemExit("manifest 缺 mcp 段（serverName/toolName/description/inputSchema/argv）")
    mcp = m["mcp"]
    for k in ("serverName", "toolName", "description", "inputSchema", "argv"):
        if not mcp.get(k):
            raise SystemExit(f"mcp.{k} 缺失")
    out = out_dir or (REPO / "dist" / mcp["serverName"])
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(manifest_path, out / "manifest.json")
    server = SERVER_TEMPLATE.format(repo=str(REPO), proto=PROTOCOL)
    (out / "server.py").write_text(server, encoding="utf-8")
    (out / "USAGE.md").write_text(usage_text(m), encoding="utf-8")
    return out


def usage_text(m: dict) -> str:
    mcp = m["mcp"]
    schema = json.dumps(mcp["inputSchema"], ensure_ascii=False, indent=1)
    return f"""# {mcp['serverName']} · MCP 工具

{mcp['description']}

- 版本：{m['version']}｜绑定源码：`{m['source_bind']['path']}`（sha256 `{m['source_bind']['sha256'][:12]}…`）
- 验证范围：{m['limits']}

## 启动

```sh
RESEARCH_AGENT_REPO={REPO} python3 {mcp['serverName']}/server.py
```

## 在 DSH 里注册（profile 的 MCP 段）

```yaml
mcp:
  {mcp['serverName']}:
    transport: stdio
    command: python3
    args: ["{REPO}/dist/{mcp['serverName']}/server.py"]
```

注册后工具名为 `mcp__{mcp['serverName']}__{mcp['toolName']}`。改完需重启 DSH 宿主才生效。

## 参数

```json
{schema}
```

## 调用示例（JSON-RPC）

```json
{{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{{"name":"{mcp['toolName']}","arguments":{json.dumps(mcp.get('smokeParams', {}), ensure_ascii=False)}}}}}
```
"""


class Client:
    def __init__(self, server: Path):
        self.p = subprocess.Popen([sys.executable, str(server)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  env={**__import__("os").environ, "RESEARCH_AGENT_REPO": str(REPO)})
        self.n = 0

    def rpc(self, method: str, params: dict | None = None):
        self.n += 1
        msg = {"jsonrpc": "2.0", "id": self.n, "method": method}
        if params is not None:
            msg["params"] = params
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            err = self.p.stderr.read()[-600:]
            raise RuntimeError(f"server 无响应；stderr={err}")
        return json.loads(line)

    def close(self):
        try:
            self.p.stdin.close()
        except Exception:
            pass
        self.p.wait(timeout=10)


def check(manifest_path: Path) -> dict:
    out = build(manifest_path)
    m = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    mcp = m["mcp"]
    c = Client(out / "server.py")
    try:
        init = c.rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                    "clientInfo": {"name": "mcp_export.check", "version": "0.1"}})
        tools = c.rpc("tools/list")
        listed = [t["name"] for t in tools["result"]["tools"]]
        args = mcp.get("smokeParams") or {}
        call = c.rpc("tools/call", {"name": mcp["toolName"], "arguments": args})
        body = call["result"]["content"][0]["text"]
        bad = c.rpc("tools/call", {"name": "no_such_tool", "arguments": {}})
        miss = c.rpc("tools/call", {"name": mcp["toolName"], "arguments": {}})
        # 无必填参数的工具，空参调用本来就该成功：此项按 N/A 记账，不判失败
        required = (mcp.get("inputSchema") or {}).get("required") or []
        miss_msg = (miss.get("error") or {}).get("message", "")
        miss_ok = ("缺参数" in miss_msg) if required else ("error" not in miss)
        return {
            "server": mcp["serverName"],
            "path": str(out / "server.py"),
            "protocol": init["result"]["protocolVersion"],
            "tools": listed,
            "call_ok": not call["result"]["isError"],
            "call_preview": body[:200],
            "unknown_tool_errored": "error" in bad,
            "has_required_params": bool(required),
            "missing_arg_errored": miss_ok,
            "ok": (listed == [mcp["toolName"]] and not call["result"]["isError"]
                   and "error" in bad and miss_ok),
        }
    finally:
        c.close()


def selftest(verbose: bool = True) -> int:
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
        tool = tmp / "echo_tool"
        tool.mkdir()
        (tool / "run.py").write_text(
            "import argparse, json\n"
            "ap = argparse.ArgumentParser(); ap.add_argument('--params', required=True)\n"
            "a = ap.parse_args(); p = json.loads(a.params)\n"
            "print(json.dumps({'doubled': p['x'] * 2}, sort_keys=True))\n",
            encoding="utf-8",
        )
        m = {
            "name": "echo_tool", "version": "0.1.0", "owner": "selftest", "purpose": "自测用",
            "source_bind": {"path": str(tool / "run.py"),
                            "sha256": __import__("hashlib").sha256((tool / "run.py").read_bytes()).hexdigest(),
                            "entry": "main()"},
            "runtime": {"interpreter": "python3", "offline": True, "timeout_seconds": 20},
            "io": {"inputs": ["--params"], "outputs": ["stdout JSON"]},
            "reference": {"cmd": f"python3 {tool / 'run.py'} --params '{{\"x\": 21}}'",
                          "expect": {"doubled": 42}},
            "tolerance": {"abs": 1e-9},
            "acceptance": [{"case": "determinism", "check": "两次 sha 相同"},
                           {"case": "bad-input", "check": "缺 --params 应非零退出"}],
            "provenance": {"kind": "in-repo", "ref": str(tool / "run.py")},
            "limits": "验证范围：自测；已知限制：无科研含义。",
            "mcp": {
                "serverName": "echo-server", "toolName": "echo_double",
                "description": "把输入翻倍", "argv": ["python3", str(tool / "run.py")],
                "inputSchema": {"type": "object", "properties": {"x": {"type": "number"}},
                                "required": ["x"]},
                "smokeParams": {"x": 21},
            },
        }
        mp = tmp / "manifest.json"
        mp.write_text(json.dumps(m), encoding="utf-8")
        out = build(mp, out_dir=tmp / "dist" / "echo-server")
        ok("build 生成 server.py 与 USAGE", (out / "server.py").exists() and (out / "USAGE.md").exists())

        r = check(mp)
        ok("握手/列举/调用 全通", r["ok"], json.dumps(r, ensure_ascii=False)[:300])
        ok("调用结果正确翻倍", '"doubled": 42' in r["call_preview"], r["call_preview"])

        # 负对照：契约不过必须拒绝导出
        m2 = json.loads(json.dumps(m))
        m2["tolerance"] = {}
        mp2 = tmp / "bad.json"
        mp2.write_text(json.dumps(m2), encoding="utf-8")
        try:
            build(mp2, out_dir=tmp / "dist" / "bad")
            fails.append("负对照：契约不过却导出成功")
            print("FAIL  负对照：契约不过却导出成功")
        except SystemExit as e:
            ok(f"负对照：契约不过拒绝导出（{str(e).splitlines()[0]}）", True)

        # 负对照：manifest 缺 mcp 段
        m3 = json.loads(json.dumps(m))
        m3.pop("mcp")
        mp3 = tmp / "nomcp.json"
        mp3.write_text(json.dumps(m3), encoding="utf-8")
        try:
            build(mp3, out_dir=tmp / "dist" / "nomcp")
            fails.append("负对照：缺 mcp 段却导出成功")
            print("FAIL  负对照：缺 mcp 段却导出成功")
        except SystemExit:
            ok("负对照：缺 mcp 段拒绝导出", True)

    print()
    if fails:
        print(f"selftest 失败 {len(fails)} 项")
        return 1
    print("selftest 全绿")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="工具 → MCP server")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("build")
    p.add_argument("manifest")
    p.add_argument("--out")
    p = sub.add_parser("check")
    p.add_argument("manifest")
    p.add_argument("--json")
    sub.add_parser("selftest")
    a = ap.parse_args(argv)

    if a.cmd == "selftest":
        return selftest()
    if a.cmd == "build":
        print(build(Path(a.manifest), Path(a.out) if a.out else None))
        return 0
    r = check(Path(a.manifest))
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(a.json)
    else:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())