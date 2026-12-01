/**
 * Runs a Copilot SDK agent with explicit DSH tool access and no parent history.
 *
 * @module @deepseek-ai/dsh-subagent-copilot-sdk
 */

import type { Context } from '@deepseek-ai/cordis'
import z from '@deepseek-ai/schemastery'
import type { SubagentCapabilities, SubagentProvider, SubagentStartRequest } from '@deepseek-ai/dsh-subagent'
import { NO_START_CAPABILITIES } from '@deepseek-ai/dsh-subagent'
import { defineTool } from '@deepseek-ai/dsh-tools'
import { startCopilotRun } from './run.ts'
import { bridgeTools } from './tools.ts'

export const name = 'subagent-copilot-sdk'
export const inject = ['subagents', 'tools']

/** Configures the Copilot SDK model and provider registry name. */
export interface Config {
  /** Provider name on `ctx.subagents` (default `copilot-sdk`). */
  providerName: string
  /** Copilot model id; defaults to the SDK's advertised virtual `auto` model. */
  model?: string
  /** Routing preference for Auto; only valid with model `auto`. */
  autoTier?: 'efficiency' | 'balance' | 'intelligence'
  /** Exact parent-visible DSH tool names. Empty by default; no native SDK tools. */
  allowedTools?: string[]
  /** Foreground delegation tool name; defaults to `subagent_copilot`. */
  toolName?: string
}

export const Config: z<Config> = z.object({
  providerName: z.string().default('copilot-sdk'),
  model: z.string().default('auto'),
  autoTier: z.union([z.const('efficiency'), z.const('balance'), z.const('intelligence')]),
  allowedTools: z.array(z.string().min(1)),
  toolName: z.string().min(1).default('subagent_copilot'),
})

const COPILOT_CAPABILITIES: SubagentCapabilities = Object.freeze({
  ...NO_START_CAPABILITIES,
})

class CopilotSdkSubagentProvider implements SubagentProvider {
  readonly capabilities = COPILOT_CAPABILITIES
  readonly inheritsParentContext = false

  constructor(readonly name: string, private readonly ctx: Context, private readonly config: Config) {}

  start(request: SubagentStartRequest) {
    const toolController = new AbortController()
    const bridge = bridgeTools(
      request.parent.ctx.tools, request.parent, this.config.allowedTools ?? [],
      AbortSignal.any([request.signal, toolController.signal]),
    )
    return startCopilotRun(request, {
      ...(this.config.model === undefined ? {} : { model: this.config.model }),
      ...(this.config.autoTier === undefined ? {} : { autoTier: this.config.autoTier }),
      tools: bridge.tools,
      drainTools: bridge.drain,
      cancelTools: () => { toolController.abort() },
      onError: (stage) => {
        this.ctx.logger.warn(`subagent-copilot-sdk "${this.name}": ${stage} failed`)
      },
    })
  }
}

export function apply(ctx: Context, config: Config): void {
  if (config.model !== undefined && config.model.trim().length === 0) {
    throw new TypeError('subagent-copilot-sdk model must be a non-empty model id')
  }
  if (config.autoTier !== undefined && config.model !== undefined && config.model !== 'auto') {
    throw new TypeError('subagent-copilot-sdk autoTier requires model "auto"')
  }
  if (new Set(config.allowedTools).size !== (config.allowedTools?.length ?? 0)) {
    throw new TypeError('subagent-copilot-sdk allowedTools must not contain duplicates')
  }
  if (config.allowedTools?.includes(config.toolName ?? 'subagent_copilot')) {
    throw new TypeError('subagent-copilot-sdk cannot bridge its own delegation tool')
  }
  ctx.subagents.registerProvider(new CopilotSdkSubagentProvider(config.providerName, ctx, config))
  ctx.tools.register(defineTool({
    name: config.toolName ?? 'subagent_copilot',
    description: 'Run a standalone task with the Copilot SDK agent using its configured model (Auto by default). '
      + 'Waits for completion so DSH tool approval stays inside the calling turn. '
      + 'Uses the Copilot CLI account and its quota; does not inherit this conversation. '
      + 'Provide a complete task including relevant constraints.',
    parameters: {
      prompt: { type: 'string', required: true, description: 'Complete standalone task and constraints.' },
      description: { type: 'string', required: true, description: 'Short task label.' },
      cwd: { type: 'string', description: 'Optional initial working directory; defaults to the caller directory.' },
    },
    output: {
      schema: { type: 'string' },
      render: (_args, value) => [{ type: 'text', text: value }],
    },
    async execute(args, exec) {
      if (exec.agent === undefined) throw new Error('Copilot SDK tool requires a calling agent')
      const activation = await ctx.subagents.startActivation({
        provider: config.providerName,
        label: args.description,
        request: {
          parent: exec.agent,
          prompt: [{ type: 'text', text: args.prompt }],
          ...(args.cwd === undefined ? {} : { cwd: args.cwd }),
        },
        signal: exec.signal,
        delivery: 'caller',
      })
      const onAbort = (): void => {
        void activation.dispose().catch(() => {
          ctx.logger.warn('subagent-copilot-sdk: cancellation cleanup failed')
        })
      }
      exec.signal.addEventListener('abort', onAbort, { once: true })
      if (exec.signal.aborted) onAbort()
      try {
        const result = await activation.result
        const text = result.output.map(block => block.type === 'text' ? block.text : JSON.stringify(block)).join('\n\n')
        if (result.stopReason !== 'completed') {
          throw new Error(`${result.diagnostic ?? `Copilot SDK agent stopped: ${result.stopReason}`}\n${text}`)
        }
        return text
      } finally {
        exec.signal.removeEventListener('abort', onAbort)
        await activation.dispose()
      }
    },
  }))
}
