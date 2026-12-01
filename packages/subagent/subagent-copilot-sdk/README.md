---
description: "Opt-in Copilot SDK Auto delegation with CLI login and explicitly allowed DSH tools."
kind: "package-reference"
---

# @deepseek-ai/dsh-subagent-copilot-sdk

English | [中文](README.zh.md)

## Summary

`dsh-subagent-copilot-sdk` runs a one-shot Copilot SDK agent for DSH delegation. It uses the Copilot CLI's existing local login without extracting or copying its credential and does not inherit the parent's transcript. It supports the SDK's real `auto` model and optional, explicitly allowed DSH tools. Prompts and allowed tool results go to GitHub Copilot for inference; this is not a local model.

## Table of Contents

- [Use this package](#use-this-package)
- [Configuration](#configuration)
- [Failure and privacy](#failure-and-privacy)
- [Model Experience](#model-experience)
- [Known Limitations and Deferred Work](#known-limitations-and-deferred-work)

-----

<a id="use-this-package"></a>
## Use this package

The base bundle includes this provider as a disabled entry. Enabling it also registers the foreground `subagent_copilot` tool; the existing `subagent` and `subagent_fork` tools remain unchanged.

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

The provider uses the Copilot SDK's bundled runtime and the current Copilot home (`~/.copilot`, or the configured `COPILOT_HOME`). Sign in with the GitHub Copilot CLI before invoking the tool. The Models-page GitHub Copilot OAuth flow is separate and does not supply credentials to this provider.

Apply this overlay in the Web profile's `cordis.patch.yml`, restart `pnpm dsh web`, and ask the main agent to use `subagent_copilot` with a self-contained task. This is a delegation tool, not a new entry in the main LLM model picker. Existing pi-ai and Bailian routes are unchanged. `efficiency`, `balance`, and `intelligence` select SDK routing preferences, not fixed underlying models.

The example is read-only. For development, explicitly extend `allowedTools` to `[read, glob, grep, write, edit, bash]`. Tool names must be visible in the calling agent's registry; missing tools fail before inference. Use native DSH tool presentation: PTC-only restrictions are not bypassed. An empty list provides text-only delegation.

## Configuration

| Field | Default | Meaning |
|---|---|---|
| `providerName` | `copilot-sdk` | Provider registry name on `ctx.subagents` |
| `model` | `auto` | Model id verified against the authenticated SDK catalog before inference |
| `autoTier` | Runtime default | `efficiency`, `balance`, or `intelligence`; only with `auto` |
| `allowedTools` | Empty | Exact parent-visible DSH tool names |
| `toolName` | `subagent_copilot` | Foreground tool that waits for completion within the calling turn |

The generated [configuration catalog](../../../docs/config-catalog.md#deepseek-aidsh-subagent-copilot-sdk) is the exhaustive source for accepted fields and their JSDoc.

## Failure and privacy

The SDK runs in `empty` mode with an explicit tool allowlist; its permission handler rejects native SDK permissions. Skills and remote session export are disabled. The client uses the normal Copilot home so CLI credentials remain available, and each created session is deleted on disposal. Empty mode is tool isolation, not an operating-system sandbox or a separate credential store.

Allowed host tools run through the parent's scoped `ToolRuntime.execute`, including DSH pre-execution policy, approval, guards, cancellation, and result policy. SDK permission prompts are skipped only for these host tools; DSH decides whether approval is required. Calls are serialized and admitted work is drained on cancellation/disposal. `run_code`, `subagent*`, and `send_message` cannot be bridged. Only allow tools you trust; an allowed shell can access whatever DSH's existing sandbox and approval policy permits. Tool policy does not replace model instructions, so include relevant constraints in the standalone task.

The dedicated tool waits for the SDK activation's result before returning, keeping the calling DSH turn open for the durable approval audit pair. Do not expose this provider through the generic background `tool-subagent`: a later tool approval could otherwise arrive after the parent turn has closed.

A non-text prompt is rejected before the SDK starts. Startup failures reject before the run is published; failures after publication resolve as a safe `error` result. Cancellation aborts the active request, and disposal deletes the Copilot session and stops the SDK client. SDK error messages and permission payloads are not copied into diagnostics.

## Model Experience

The selected Copilot model receives the explicit delegation prompt and results from allowed tools, not the parent's history/persona. The provider returns final text plus an SDK usage summary containing the requested model/tier, elapsed time, actual per-call model, tokens, and billing when supplied by the server. Billing uses `copilotUsage.totalNanoAiu` (one billion nano-AIU per AI credit), never the SDK's `cost` multiplier. Missing billing is omitted, not reported as zero.

The authenticated catalog can advertise `billing.discountPercent` for Auto. This is shown separately from actual billed credits; no discount is hardcoded or applied again. Actual usage is derived from the SDK's Copilot usage fields when available, so reported billing depends on the service response.

Usage is returned with the delegated result, not merged into the main pi-ai turn's footer or token totals. HydraFusion attribution is retained if the runtime emits `assistant.usage.fusion`. SDK 1.0.22 exposes attribution events but no public HydraFusion selection option was found, and the authenticated catalog did not list a HydraFusion model. No speculative switch or fake model id is registered.

#### KV Cache effect

None in DSH; Copilot session state is owned by the SDK and is deleted when the DSH run is disposed.

## Known Limitations and Deferred Work

- **One-shot delegation.** No parent-history inheritance, DSH agent presets, structured output, or resumable SDK conversation. Inputs remain text-only. Each run waits up to 30 minutes; runtime/session disposal stops remaining work.
- **The Models-page OAuth credential is not reused.** The SDK reads the existing Copilot CLI login from the local Copilot home; the provider never extracts an OAuth token from either credential store.
- **Inference leaves the host.** Prompt privacy follows the signed-in GitHub Copilot account and service terms; using the local SDK does not make inference local.
