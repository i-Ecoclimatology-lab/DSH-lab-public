/**
 * Owns one Copilot SDK client/session from startup through deletion and stop.
 * Native SDK tools stay disabled; host tools retain DSH's permission pipeline.
 *
 * @module @deepseek-ai/dsh-subagent-copilot-sdk/run
 */

import { CopilotClient } from '@github/copilot-sdk'
import type { AutoTier, CopilotClientOptions, ModelInfo, PermissionRequestResult, SessionConfig, Tool } from '@github/copilot-sdk'
import { randomUUID } from 'node:crypto'
import { homedir, tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { brandString } from '@deepseek-ai/dsh-brand'
import type { ContentBlock } from '@deepseek-ai/dsh-llm'
import type { SessionId } from '@deepseek-ai/dsh-session'
import type { SubagentResult, SubagentRun, SubagentStartRequest, SubagentStopReason } from '@deepseek-ai/dsh-subagent'
import { settleRunResult, subprocessRunHandle } from '@deepseek-ai/dsh-subagent'

interface CopilotSessionLike {
  readonly sessionId: string
  sendAndWait(prompt: string, timeout?: number): Promise<{ readonly data: { readonly content: string } } | undefined>
  abort(): Promise<void>
}

interface CopilotClientLike {
  start(): Promise<void>
  listModels(): Promise<ModelInfo[]>
  createSession(config: SessionConfig): Promise<CopilotSessionLike>
  deleteSession(sessionId: string): Promise<void>
  stop(): Promise<Error[]>
}

interface CopilotRunSpec {
  readonly model?: string
  readonly autoTier?: AutoTier
  readonly tools?: Tool[]
  readonly drainTools?: () => Promise<void>
  readonly cancelTools?: () => void
  readonly onError?: (stage: 'startup' | 'session-run' | 'abort' | 'shutdown') => void
}

/** Runtime constructor seam for deterministic SDK lifecycle tests. */
export const internals: { createClient(options: CopilotClientOptions): CopilotClientLike } = {
  createClient: options => new CopilotClient(options),
}

function promptText(blocks: readonly ContentBlock[]): string {
  return blocks.map((block) => {
    if (block.type !== 'text') {
      throw new TypeError('subagent-copilot-sdk accepts text prompts only')
    }
    return block.text
  }).join('\n')
}

function permissionDenied(): PermissionRequestResult {
  return { kind: 'reject', feedback: 'Native SDK permissions are disabled. Use only the provided DSH tools.' }
}

function copilotSessionConfig(spec: CopilotRunSpec): SessionConfig {
  const tools = spec.tools ?? []
  return {
    model: spec.model ?? 'auto',
    ...(spec.autoTier === undefined ? {} : { autoTier: spec.autoTier }),
    availableTools: tools.map(tool => tool.name),
    tools,
    enableSkills: false,
    remoteSession: 'off',
    onPermissionRequest: permissionDenied,
    systemMessage: {
      mode: 'replace',
      content: tools.length === 0
        ? 'Answer the provided task using only its text. You have no tools or access to local files. Do not claim to have inspected files or run commands.'
        : 'Complete the provided task using only its text and the explicitly provided DSH tools. DSH enforces tool approval. You do not inherit the parent conversation. Do not claim tool success when a tool is denied or fails.',
    },
  }
}

async function stopClient(client: CopilotClientLike): Promise<void> {
  const errors = await client.stop()
  if (errors.length > 0) throw new Error('Copilot SDK reported errors while stopping')
}

async function disposeClient(client: CopilotClientLike, session: CopilotSessionLike | undefined): Promise<void> {
  let deleteFailed = false
  let stopFailed = false
  if (session !== undefined) {
    try {
      await client.deleteSession(session.sessionId)
    } catch {
      deleteFailed = true
    }
  }
  try {
    await stopClient(client)
  } catch {
    stopFailed = true
  }
  if (deleteFailed || stopFailed) {
    throw new Error(`Copilot SDK shutdown failed${deleteFailed ? ' (session deletion)' : ''}${stopFailed ? ' (client stop)' : ''}`)
  }
}

/**
 * Establish a Copilot session before publishing the handle, then resolve all
 * post-publication model failures through the shared SubagentResult contract.
 */
export async function startCopilotRun(
  request: Pick<SubagentStartRequest, 'prompt' | 'signal' | 'cwd'>,
  spec: CopilotRunSpec,
): Promise<SubagentRun> {
  const prompt = promptText(request.prompt)
  const isAborted = (): boolean => request.signal.aborted
  if (isAborted()) throw new Error('subagent request was aborted before Copilot initialized')

  const client = internals.createClient({
    mode: 'empty',
    baseDirectory: resolve(process.env.COPILOT_HOME ?? join(homedir(), '.copilot')),
    workingDirectory: request.cwd ?? tmpdir(),
  })
  let session: CopilotSessionLike | undefined
  const startedAt = Date.now()
  const usage: {
    model: string
    inputTokens?: number
    outputTokens?: number
    durationMs?: number
    nanoAiu?: number
    creditsUsed?: number
    isAuto?: boolean
    fusion?: unknown
  }[] = []
  let advertisedDiscountPercent: number | undefined
  let cancelled = false
  const isCancelled = (): boolean => cancelled
  let turnActive = false
  let abortPending = Promise.resolve()
  let signalCancelSettled!: () => void
  const cancelSettled = new Promise<void>((resolve) => { signalCancelSettled = resolve })
  const requestCancel = (): void => {
    if (cancelled) return
    cancelled = true
    spec.cancelTools?.()
    signalCancelSettled()
    if (turnActive && session !== undefined) {
      abortPending = session.abort().catch(() => { spec.onError?.('abort') })
    }
  }
  const onAbort = (): void => { requestCancel() }
  request.signal.addEventListener('abort', onAbort, { once: true })
  if (isAborted()) requestCancel()

  try {
    await client.start()
    if (isCancelled()) throw new Error('subagent request was aborted before Copilot initialized')
    const model = spec.model ?? 'auto'
    const models = await client.listModels()
    const selected = models.find(candidate => candidate.id === model)
    if (selected === undefined) throw new Error(`Copilot SDK does not advertise requested model "${model}"`)
    if (selected.billing !== undefined && 'discountPercent' in selected.billing) {
      const discount = selected.billing.discountPercent
      if (typeof discount !== 'number' || !Number.isFinite(discount) || discount < 0 || discount > 100) {
        throw new Error('Copilot SDK returned invalid discount metadata')
      }
      advertisedDiscountPercent = discount
    }
    session = await client.createSession({
      ...copilotSessionConfig(spec),
      onEvent: (event) => {
        if (event.type !== 'assistant.usage') return
        const data = event.data
        usage.push({
          model: data.model,
          ...(data.inputTokens === undefined ? {} : { inputTokens: data.inputTokens }),
          ...(data.outputTokens === undefined ? {} : { outputTokens: data.outputTokens }),
          ...(data.duration === undefined ? {} : { durationMs: data.duration }),
          ...(data.copilotUsage === undefined ? {} : {
            nanoAiu: data.copilotUsage.totalNanoAiu,
            creditsUsed: data.copilotUsage.totalNanoAiu / 1_000_000_000,
          }),
          ...(data.isAuto === undefined ? {} : { isAuto: data.isAuto }),
          ...(data.fusion === undefined ? {} : { fusion: data.fusion }),
        })
      },
    })
    if (isCancelled()) throw new Error('subagent request was aborted before Copilot initialized')
  } catch (error: unknown) {
    request.signal.removeEventListener('abort', onAbort)
    const startupError = isAborted()
      ? new Error('subagent request was aborted before Copilot initialized', { cause: error })
      : new Error('Copilot SDK initialization failed', { cause: error })
    spec.onError?.('startup')
    try {
      await disposeClient(client, session)
    } catch (cleanupError: unknown) {
      spec.onError?.('shutdown')
      throw new AggregateError([startupError, cleanupError], `${startupError.message}; Copilot SDK shutdown failed`)
    }
    throw startupError
  }

  const activeSession = session
  const id = brandString<SessionId>(randomUUID())
  let output: readonly ContentBlock[] = []
  let diagnostic: string | undefined
  const resultOutput = (): readonly ContentBlock[] => [...output, {
    type: 'text',
    text: `Copilot SDK usage (server-reported billing only; advertised discount is not a verified invoice): ${JSON.stringify({
      requestedModel: spec.model ?? 'auto',
      ...(spec.autoTier === undefined ? {} : { autoTier: spec.autoTier }),
      elapsedMs: Date.now() - startedAt,
      ...(advertisedDiscountPercent === undefined ? {} : { advertisedDiscountPercent }),
      calls: usage,
    })}`,
  }]
  const result: Promise<SubagentResult> = settleRunResult({
    attempt: async () => {
      if (isCancelled()) return { output: resultOutput(), stopReason: 'aborted' }
      turnActive = true
      try {
        const response = await Promise.race([
          activeSession.sendAndWait(prompt, 30 * 60 * 1000),
          cancelSettled.then(() => undefined),
        ])
        if (isCancelled()) return { output: resultOutput(), stopReason: 'aborted' }
        if (response === undefined) {
          diagnostic = 'Subagent failure (provider: GitHub Copilot SDK; stage: session-run; category: missing-response)'
          spec.onError?.('session-run')
          return { output: resultOutput(), stopReason: 'error', diagnostic }
        }
        output = response.data.content.length === 0 ? [] : [{ type: 'text', text: response.data.content }]
        return { output: resultOutput(), stopReason: 'completed' }
      } catch (error: unknown) {
        if (isCancelled()) return { output: resultOutput(), stopReason: 'aborted' }
        spec.cancelTools?.()
        await activeSession.abort().catch(() => { spec.onError?.('abort') })
        diagnostic = 'Subagent failure (provider: GitHub Copilot SDK; stage: session-run; category: runtime)'
        throw error
      } finally {
        await spec.drainTools?.()
        turnActive = false
      }
    },
    collectOutput: resultOutput,
    collectDiagnostic: () => diagnostic,
    cancelled: () => cancelled,
    onError: (_error: Error, _reason: SubagentStopReason) => spec.onError?.('session-run'),
    signal: request.signal,
    onAbort,
  })

  return subprocessRunHandle({
    id,
    result,
    signal: request.signal,
    onAbort,
    requestCancel,
    teardown: async () => {
      await abortPending
      await spec.drainTools?.()
      await disposeClient(client, activeSession)
    },
  })
}
