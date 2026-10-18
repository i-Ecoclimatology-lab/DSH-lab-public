---
description: "可选的 Copilot SDK Auto 委派，使用 CLI 登录态与明确允许的 DSH 工具。"
kind: "package-reference"
---

# @deepseek-ai/dsh-subagent-copilot-sdk

[English](README.md) | 中文

## 概述

`dsh-subagent-copilot-sdk` 为 DSH 委派任务运行一次性 Copilot SDK Agent。它使用 Copilot CLI 现有的本地登录态，不提取或复制凭据，也不继承父级对话历史。支持 SDK 真正的 `auto` 模型与可选的、明确允许的 DSH 工具。提示词和允许的工具结果会发送给 GitHub Copilot 推理；这不是本地模型。

## 目录

- [使用本包](#use-this-package)
- [配置](#configuration)
- [失败与隐私](#failure-and-privacy)
- [模型体验](#model-experience)
- [已知限制与延期工作](#known-limitations-and-deferred-work)

-----

<a id="use-this-package"></a>
## 使用本包

Base bundle 包含此提供方，但默认禁用。启用它也会注册前台等待的 `subagent_copilot` 工具；现有 `subagent` 与 `subagent_fork` 工具保持不变。

```yaml
- id: subagent-copilot-sdk
  disabled: false
  config:
    providerName: copilot-sdk
    model: auto
    toolName: subagent_copilot
    autoTier: efficiency
    allowedTools: [read, glob, grep]
```

提供方使用 Copilot SDK 自带的运行时，并沿用当前 Copilot home（`~/.copilot` 或已配置的 `COPILOT_HOME`）。调用工具前，请先通过 GitHub Copilot CLI 登录。Models 页面中的 GitHub Copilot OAuth flow 与此处相互独立，不会向本提供方提供凭据。

在 Web profile 的 `cordis.patch.yml` 中应用此 overlay，重启 `pnpm dsh web`，然后要求主 Agent 使用 `subagent_copilot` 并给出完整任务。这是委派工具，不是主 LLM 模型选择器中的新条目；现有 pi-ai 与百炼路线不变。`efficiency`、`balance`、`intelligence` 是 SDK 路由偏好，不是固定底层模型。

示例只读。用于开发时，可明确扩展为 `allowedTools: [read, glob, grep, write, edit, bash]`。工具必须在调用 Agent 的注册表中可见；缺失会在推理前报错。请使用 DSH 原生工具展示模式：不会绕过仅 PTC 模式的限制。空列表则为纯文本委派。

<a id="configuration"></a>
## 配置

| 字段 | 默认值 | 含义 |
|---|---|---|
| `providerName` | `copilot-sdk` | `ctx.subagents` 上的提供方注册名 |
| `model` | `auto` | 推理前用已认证 SDK 目录验证的模型 id |
| `autoTier` | 运行时默认 | `efficiency`、`balance` 或 `intelligence`；仅用于 `auto` |
| `allowedTools` | 空列表 | 父 Agent 可见的精确 DSH 工具名 |
| `toolName` | `subagent_copilot` | 在调用回合内等待任务完成的前台工具名 |

生成的[配置目录](../../../docs/config-catalog.zh.md#deepseek-aidsh-subagent-copilot-sdk)是所有受支持字段及其 JSDoc 的完整来源。

<a id="failure-and-privacy"></a>
## 失败与隐私

SDK 使用 `empty` 模式和显式工具允许列表；权限处理器拒绝 SDK 原生权限。Skills 与远端会话导出被禁用。客户端沿用正常 Copilot home 以保留 CLI 凭据访问，创建的会话在释放时删除。Empty mode 是工具隔离，不是操作系统沙箱或独立凭据库。

允许的宿主工具通过父 Agent 作用域下的 `ToolRuntime.execute` 执行，包括 DSH 前置策略、审批、guard、取消与结果策略。这些宿主工具跳过 SDK 权限弹窗，但是否需要审批仍由 DSH 决定。调用串行执行，取消或释放会等待已接纳的工具工作完成。禁止桥接 `run_code`、`subagent*` 与 `send_message`。只应允许可信工具；开放 shell 后，其访问范围取决于 DSH 现有沙箱与审批策略。工具策略不会替代模型指令，因此应在独立任务中写明相关约束。

专用工具等待 SDK activation 完成才返回，使调用方 DSH 回合保持打开，以容纳持久化审批审计事件对。不要通过通用后台 `tool-subagent` 暴露此提供方，否则后续工具审批可能在父回合关闭后才到达。

非文本提示词会在 SDK 启动前被拒绝。启动失败会在 run 发布前拒绝；发布后的失败则以安全的 `error` 结果结算。取消会中止正在进行的请求；释放时会删除 Copilot 会话并停止 SDK 客户端。SDK 错误消息与权限载荷不会复制到诊断中。

<a id="model-experience"></a>
## 模型体验

所选 Copilot 模型收到明确的委派提示词与允许工具的结果，不会收到父级历史或 persona。提供方返回最终文本与 SDK 用量摘要，包含请求模型/档位、总耗时、逐次实际模型、tokens，以及服务端提供的计费。计费取自 `copilotUsage.totalNanoAiu`（十亿 nano-AIU 对应一个 AI credit），绝不把 SDK 的 `cost` 倍率当成 credits。缺失计费时省略，不显示为零。

已认证目录可以为 Auto 返回 `billing.discountPercent`；该声明与实际计费分开展示，不硬编码或重复乘折扣。实际用量在 SDK 返回 Copilot usage 字段时计算，因此账单信息是否可见取决于服务响应。

用量随委派结果返回，不并入主 pi-ai 回合页脚或 token 总数。若运行时发出 `assistant.usage.fusion`，会保留 HydraFusion 归因。SDK 1.0.22 暴露了归因事件，但未找到公开 HydraFusion 选择接口，已认证目录也未列出 HydraFusion 模型。因此不注册推测的开关或虚构模型 id。

#### KV Cache 影响

对 DSH 无影响；Copilot 会话状态由 SDK 持有，并在 DSH run 释放时删除。

<a id="known-limitations-and-deferred-work"></a>
## 已知限制与延期工作

- **一次性委派。** 不继承父级历史，不支持 DSH Agent Preset、结构化输出或继续 SDK 会话。输入仍为纯文本，每次最多等待 30 分钟；运行时/会话释放会停止剩余工作。
- **不会复用 Models 页面的 OAuth 凭据。** SDK 从本地 Copilot home 读取现有 Copilot CLI 登录态；提供方不会从任一凭据存储中提取 OAuth token。
- **推理会离开宿主机。** 提示词隐私受已登录 GitHub Copilot 账户与服务条款约束；使用本地 SDK 并不会让推理变成本地推理。
