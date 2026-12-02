# knowledge-mcp · 只读科研知识库 MCP 工具

四个 MCP 工具，把「文献知识库」变成 agent 可以直接调用的查询接口。**全部只读**：不写仓库、不写账本、不动 Zotero。

| 工具 | 作用 | 典型调用 |
|---|---|---|
| `kb_query` | 九主题知识库中英混检 | 「有没有关于湿球温度与劳动能力的条目」 |
| `kb_pack` | 按主题导出知识包（结论／机理／适用条件／反例／证据） | 「给我 T4 主题的知识包」 |
| `kb_gaps` | 各主题覆盖体检（文献量、有 DOI／摘要条数、蒸馏条数） | 「哪些主题文献不够」 |
| `gates_g7` | 专名闸：查「我们组用 X」句里是否误用他人／单位模型名 | 「这段介绍有没有把别人的模式说成我们的」 |

## 依赖

只要 `python3`（3.9+），**无第三方包**。知识库本身是 JSONL 文本，随你的仓库或个人目录走。

## 三步开始

### 1. 建自己的知识库

```sh
cd contrib/knowledge-mcp
python3 kb.py build --zotero ~/Zotero/zotero.sqlite --out ../kb-data
python3 kb.py gaps --kb ../kb-data            # 看各主题覆盖
python3 kb.py validate --kb ../kb-data --net  # 联网核 DOI（可选）
```

`build` 只读复制 `zotero.sqlite`，不会干扰正在运行的 Zotero。归类规则在 `kb/themes.json`（九主题＋M1 跨主题＋S1 自述事实），要按自己的方向改词表就改这个文件。

### 2. 生成 MCP server

```sh
python3 mcp_export.py build tools/kb_query/manifest.json
python3 mcp_export.py build tools/kb_pack/manifest.json
python3 mcp_export.py build tools/kb_gaps/manifest.json
python3 mcp_export.py build tools/gates_g7/manifest.json
```

产物在 `dist/<工具名>/`（`server.py` + `manifest.json` + `USAGE.md`）。`dist/` 已在 `.gitignore` 里，不入库。

### 3. 注册到你的 DSH profile

在 `~/.dsh/profiles/<profile>/cordis.patch.yml` 里加（注意 patch 层要用 `- insert:` 形式）：

```yaml
- insert:
    - id: mcp-kb_query
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: kb_query
        transport: stdio
        command: python3
        args: ['/绝对路径/contrib/knowledge-mcp/dist/kb_query/server.py']
        cwd: /绝对路径/contrib/knowledge-mcp
```

四个工具同理，只改 `id`／`serverName`／`args`。`dsh <profile> --dump-config` 退出码 0 即声明正确；**重启宿主**后工具名形如 `mcp__kb_query__kb_query`。

工具默认去 `data/kb` 找知识库；用 `kb` 参数指定你自己的目录（上面的例子是 `../kb-data`）。

### 4. 专名闸词表（可选）

仓库**不带**任何机构专属词表。要启用 `gates_g7`：

```sh
cp kb/proper_nouns.example.json kb/proper_nouns.json
$EDITOR kb/proper_nouns.json      # 填 own／institutional／other 三类
```

示例词表里 `own` 与 `institutional` 都是空数组，`other` 只放了几个公开的陆面/气候模式名，用来演示判红。`gates_g7` 找不到 `proper_nouns.json` 时会回落到示例并在结果里照常返回——这时它只会对示例里的名字判红。

## 自检

```sh
python3 tool_contract.py check tools/kb_query/manifest.json   # 契约：绑定源码 sha、I/O、参考输出
python3 tool_contract.py run   tools/kb_query/manifest.json --twice   # 同一命令两次输出一致
python3 mcp_export.py check    tools/kb_query/manifest.json   # 握手／列举／调用／未知工具／缺参数
python3 kb.py selftest && python3 gates.py selftest
```

四个工具的参考输出都绑定 `tools/_fixtures/kb-mini/`（3 条假条目），**你自己的知识库怎么长都不会让契约失效**。

## 目录

```
kb.py               知识库：归类、校验、检索、知识包、体检、摘要回填
gates.py            G1 引用／G2 数字出处／G3 复现／G4 人审／G7 专名
ledger.py           run 账本（G2 出处与 G5 口径的底座）
tool_contract.py    工具契约与参考输出比对
mcp_export.py       manifest → stdio MCP server
kb/themes.json      九主题＋M1＋S1 词表
kb/proper_nouns.json G7 专名词表（本组／单位／他人三类）
tools/<name>/       run.py 适配器 ＋ manifest.json 契约
tools/_fixtures/    契约自检用的假库（不含任何真实文献）
```

## 边界

1. **不含任何私有数据**：本目录只有代码与假数据 fixture；真实文献库由各人 `kb.py build` 生成本地，不入库。
2. 改了 `kb.py`／`gates.py` 后**必须重算 manifest 里的 `source_bind.sha256` 并升 `version`**，否则 `tool_contract.py check` 会报「绑定源码已变」。
3. `gates_g7` 只认 `kb/proper_nouns.json` 里的词表；遇到新模型（自研或他人）先加词表再跑。
4. 知识库条目的正确性靠入库时的人工审与 DOI 闸，不靠检索工具；`kb_pack` 只负责拼装。
5. 公开版**不含** `kb/proper_nouns.json`：专名归属是机构内部判断，示例文件只是格式说明，请按自己的情况填。
5. 数据边界：未发表稿件、评审意见、学生材料**不要**放进知识库。