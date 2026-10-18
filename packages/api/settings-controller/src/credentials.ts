/**
 * Host owner of the `credentials` Remote namespace: the reference half of
 * `ctx.credentials` as a browser configuration page reads and writes it.
 *
 * @module @deepseek-ai/dsh-api-settings-controller/src/credentials.ts
 */

import { randomUUID } from 'node:crypto'
import { Context } from '@deepseek-ai/cordis'
import { credentialKey, credentialRef } from '@deepseek-ai/dsh-credentials'
import type { CredentialProvider } from '@deepseek-ai/dsh-credentials'
import type { CredentialInfo } from '@deepseek-ai/dsh-credentials/types'
import type { AuthorizationPrompt, AuthorizationService } from '@deepseek-ai/dsh-authorization'
import type { AuthorizationMethod } from '@deepseek-ai/dsh-authorization/types'
import { Remote, RemoteError, TypertRemoteService } from '@deepseek-ai/dsh-typert-protocol'
import type { RemoteStream } from '@deepseek-ai/dsh-typert-protocol'
import { z } from 'zod'
import type {
  CopilotAuthorizationFrame, CopilotAuthorizationInput, CopilotAuthorizationState, AuthorizationPromptView,
} from './types.ts'

/**
 * Fan-out bound on one remote `describe` batch. A settings page asks about the
 * references its own rows name, so this is far above any real page and still
 * keeps one authenticated request from starting unbounded provider work.
 */
const MAX_DESCRIBE_REFS = 64

const credentialRefSchema = z.string().regex(/^[A-Za-z_][A-Za-z0-9_]*$/)
const describeRequestSchema = z.object({
  refs: z.array(credentialRefSchema).max(MAX_DESCRIBE_REFS),
})
const setRequestSchema = z.object({ ref: credentialRefSchema, value: z.string().min(1) })
const unsetRequestSchema = z.object({ ref: credentialRefSchema })
const copilotAnswerSchema = z.object({
  promptId: z.uuid(),
  answer: z.string().max(16_384),
}).strict()
const COPILOT_CREDENTIAL_KEY = credentialKey('llm-pi-ai', 'github-copilot')

/** Parse the domain constraints that are more specific than generated TypeScript codecs. */
function parseRequest<T>(method: string, schema: z.ZodType<T>, value: unknown): T {
  const parsed = schema.safeParse(value)
  if (!parsed.success) {
    throw new RemoteError('gateway/bad-request', `invalid payload for ${method}`, { issues: parsed.error.issues })
  }
  return parsed.data
}

/**
 * Copy exactly the fields {@link CredentialInfo} declares. The Gateway returns
 * a business result without decoding it, so a provider whose `describe` carried
 * extra enumerable properties would otherwise serialize them to the caller.
 * @param info - the provider's answer for one reference.
 * @returns the same facts with nothing else attached.
 */
function projectCredentialInfo(info: CredentialInfo): CredentialInfo {
  return {
    configured: info.configured,
    ...info.source === undefined ? {} : { source: info.source },
    writable: info.writable,
  }
}

/** A single-consumer queue between authorization callbacks and the Remote stream. */
class AuthorizationFrameQueue {
  private readonly frames: CopilotAuthorizationFrame[] = []
  private waiter: (() => void) | undefined
  private closed = false

  push(frame: CopilotAuthorizationFrame): void {
    if (this.closed) return
    this.frames.push(frame)
    this.waiter?.()
  }

  close(): void {
    this.closed = true
    this.waiter?.()
  }

  async *iterate(): AsyncGenerator<CopilotAuthorizationFrame> {
    while (true) {
      if (this.frames.length > 0) {
        yield this.frames.shift() as CopilotAuthorizationFrame
        continue
      }
      if (this.closed) return
      await new Promise<void>((resolve) => { this.waiter = resolve })
      this.waiter = undefined
    }
  }
}

/** Remove Host-only signals and unowned runtime properties before a prompt crosses the wire. */
function promptView(prompt: AuthorizationPrompt): AuthorizationPromptView {
  switch (prompt.kind) {
    case 'select':
      return {
        kind: 'select',
        message: prompt.message,
        options: prompt.options.map(({ id, label, description }) => ({
          id,
          label,
          ...(description === undefined ? {} : { description }),
        })),
      }
    case 'secret':
      return {
        kind: 'secret',
        message: prompt.message,
        ...(prompt.placeholder === undefined ? {} : { placeholder: prompt.placeholder }),
      }
    case 'text':
      return {
        kind: 'text',
        message: prompt.message,
        ...(prompt.placeholder === undefined ? {} : { placeholder: prompt.placeholder }),
      }
  }
}

/** Copy just the authorization method fields admitted by the browser-safe contract. */
function projectAuthorizationMethods(methods: readonly AuthorizationMethod[]): AuthorizationMethod[] {
  return methods.map(({ id, label }) => ({ id, label }))
}

interface PendingPrompt {
  readonly prompt: AuthorizationPrompt
  answer(value: string): void
  withdraw(): void
}

declare module '@deepseek-ai/cordis' {
  interface Context {
    /** Host owner of the `credentials` Remote namespace. */
    credentialsController: CredentialsController
  }
}

/**
 * Host service backing the generated `ctx.remote.credentials` namespace. It
 * carries every wire obligation the credential seam itself does not: the batch
 * fan-out bound, the field-by-field view projection, the reference-grammar
 * guard, and the refusal mapping. Secret values cross in one direction only —
 * no method here returns one.
 */
export class CredentialsController extends TypertRemoteService {
  /** @param ctx - Host context where a credential provider may be mounted. */
  constructor(ctx: Context) {
    super(ctx, 'credentialsController', { namespace: 'credentials' })
  }

  /**
   * Describe several references for one configuration surface. Batched because
   * a settings page describes every reference its rows name at once, and one
   * round trip keeps those rows from settling separately.
   * @param refs - reference names, at most {@link MAX_DESCRIBE_REFS}; a name outside the grammar
   *   rejects the whole call as `gateway/bad-request`.
   * @returns one view per requested name, keyed by that name.
   * @throws RemoteError when the request is invalid or no credential provider is mounted.
   */
  @Remote
  async describe(refs: string[]): Promise<Record<string, CredentialInfo>> {
    const request = parseRequest('credentials.describe', describeRequestSchema, { refs })
    const branded = request.refs.map(ref => [ref, credentialRef(ref)] as const)
    const credentials = this.provider()
    const entries = await Promise.all(branded.map(async ([ref, key]) =>
      [ref, projectCredentialInfo(await credentials.describe(key))] as const))
    return Object.fromEntries(entries)
  }

  /**
   * Store one value from a configuration surface. The value crosses the wire in
   * this direction only: no read path returns it.
   * @param ref - reference name to store under.
   * @param value - the non-empty secret value.
   * @throws RemoteError when the request is invalid, no provider is mounted, or the provider refuses the write.
   */
  @Remote
  async set(ref: string, value: string): Promise<void> {
    const request = parseRequest('credentials.set', setRequestSchema, { ref, value })
    const branded = credentialRef(request.ref)
    const credentials = this.provider()
    await this.write(request.ref, () => credentials.set(branded, request.value))
  }

  /**
   * Remove one reference from a configuration surface.
   * @param ref - reference name to remove.
   * @throws RemoteError when the request is invalid, no provider is mounted, or the provider refuses the write.
   */
  @Remote
  async unset(ref: string): Promise<void> {
    const request = parseRequest('credentials.unset', unsetRequestSchema, { ref })
    const branded = credentialRef(request.ref)
    const credentials = this.provider()
    await this.write(request.ref, () => credentials.unset(branded))
  }

  /**
   * Return only the credential-presence fact for the native GitHub Copilot
   * provider; the stored OAuth grant never crosses the Remote boundary.
   * @returns whether the flow is available, already authorized, or running.
   */
  @Remote
  async getCopilotAuthorizationState(): Promise<CopilotAuthorizationState> {
    const flow = this.authorization().describe(COPILOT_CREDENTIAL_KEY)
    if (flow === undefined) {
      return { available: false, configured: false, inFlight: false, methods: [] }
    }
    const credentials = this.ctx.get('credentials')
    if (credentials === undefined) {
      throw new RemoteError('gateway/internal', 'credentials service is absent; Copilot sign-in cannot be checked', {})
    }
    const stored = await credentials.describeRecord(COPILOT_CREDENTIAL_KEY)
    return {
      available: true,
      configured: stored.configured,
      inFlight: flow.inFlight,
      methods: projectAuthorizationMethods(flow.methods),
    }
  }

  /**
   * Run the registered native Copilot authorization flow over a duplex Remote
   * stream. Notices and prompts go to the initiating browser only; prompt
   * answers travel back on the same stream and are never logged or persisted
   * outside the authorization flow's credential commit.
   * @param signal - caller lifetime; abort cancels the authorization attempt.
   * @returns safe progress frames and the terminal authorization status.
   */
  @Remote({ mode: 'stream' })
  async *authorizeGithubCopilot(signal: AbortSignal): RemoteStream<CopilotAuthorizationFrame, CopilotAuthorizationInput> {
    const authorization = this.authorization()
    const flow = authorization.describe(COPILOT_CREDENTIAL_KEY)
    if (flow === undefined) {
      throw new RemoteError('gateway/internal', 'GitHub Copilot authorization flow is not registered', {})
    }
    const method = flow.methods[0]?.id
    if (method === undefined) {
      throw new RemoteError('gateway/internal', 'GitHub Copilot authorization flow has no sign-in method', {})
    }
    const invocation = this.ctx.invocation
    if (invocation === undefined) {
      throw new RemoteError('gateway/internal', 'authorization stream has no Remote invocation context', {})
    }

    const queue = new AuthorizationFrameQueue()
    const controller = new AbortController()
    const uplink = invocation.uplink<CopilotAuthorizationInput>()
    const prompts = new Map<string, PendingPrompt>()
    let settled = false
    const settle = (status: 'authorized' | 'cancelled' | 'failed'): void => {
      if (settled) return
      settled = true
      queue.push({ type: 'settled', status })
      queue.close()
    }
    const abort = (): void => { controller.abort(signal.reason) }
    signal.addEventListener('abort', abort, { once: true })
    if (signal.aborted) abort()

    const inputTask = (async (): Promise<void> => {
      for await (const raw of uplink) {
        const parsed = copilotAnswerSchema.safeParse(raw)
        if (!parsed.success) {
          throw new RemoteError('gateway/bad-request', 'invalid Copilot authorization prompt answer', {
            issues: parsed.error.issues,
          })
        }
        const pending = prompts.get(parsed.data.promptId)
        if (pending === undefined) {
          throw new RemoteError('gateway/bad-request', 'Copilot authorization prompt is no longer active', {})
        }
        if (pending.prompt.kind === 'select'
          && !pending.prompt.options.some(option => option.id === parsed.data.answer)) {
          throw new RemoteError('gateway/bad-request', 'Copilot authorization answer is not an offered option', {})
        }
        pending.answer(parsed.data.answer)
      }
      if (!signal.aborted) controller.abort(new Error('Copilot authorization stream input ended'))
    })().catch(() => {
      if (signal.aborted) return
      this.ctx.logger.warn('settings-controller: invalid or interrupted Copilot authorization input')
      controller.abort(new Error('Copilot authorization input failed'))
      settle('failed')
    })

    const attempt = authorization.begin({
      key: COPILOT_CREDENTIAL_KEY,
      method,
      signal: controller.signal,
      interaction: {
        notify: (notice) => {
          queue.push({
            type: 'notice',
            notice: {
              message: notice.message,
              ...(notice.url === undefined ? {} : { url: notice.url }),
              ...(notice.code === undefined ? {} : { code: notice.code }),
            },
          })
        },
        prompt: prompt => new Promise<string>((resolve, reject) => {
          const id = randomUUID()
          const promptSignal = prompt.signal === undefined
            ? controller.signal
            : AbortSignal.any([controller.signal, prompt.signal])
          const cleanup = (): void => {
            promptSignal.removeEventListener('abort', withdraw)
            prompts.delete(id)
          }
          const withdraw = (): void => {
            cleanup()
            queue.push({ type: 'prompt-dismissed', promptId: id })
            const reason: unknown = promptSignal.reason
            reject(reason instanceof Error ? reason : new Error('authorization prompt withdrawn'))
          }
          const pending: PendingPrompt = {
            prompt,
            answer: (value) => {
              cleanup()
              resolve(value)
            },
            withdraw,
          }
          prompts.set(id, pending)
          promptSignal.addEventListener('abort', withdraw, { once: true })
          queue.push({ type: 'prompt', promptId: id, prompt: promptView(prompt) })
        }),
      },
    })
    void attempt.then(
      (outcome) => { settle(outcome.status) },
      () => {
        if (!signal.aborted) this.ctx.logger.warn('settings-controller: GitHub Copilot authorization failed')
        settle(signal.aborted ? 'cancelled' : 'failed')
      },
    )

    try {
      yield* queue.iterate()
    } finally {
      signal.removeEventListener('abort', abort)
      if (!controller.signal.aborted) controller.abort(new Error('Copilot authorization stream closed'))
      for (const pending of prompts.values()) pending.withdraw()
      queue.close()
      void inputTask
    }
  }

  /** Resolve the optional authorization seam or report the missing Host capability. */
  private authorization(): AuthorizationService {
    const authorization = this.ctx.get('authorization')
    if (authorization === undefined) {
      throw new RemoteError('gateway/internal', 'authorization service is absent; Copilot sign-in is unavailable', {})
    }
    return authorization
  }

  /** Resolve the optional provider or report how to supply it. */
  private provider(): CredentialProvider {
    const credentials = this.ctx.get('credentials')
    if (credentials === undefined) {
      throw new RemoteError(
        'gateway/internal',
        'credentials service is absent: this deployment does not mount a credential provider (e.g. @deepseek-ai/dsh-credentials-local) in its composition',
        {},
      )
    }
    return credentials
  }

  /**
   * Run one remote write and report every refusal as `credential/rejected`
   * carrying the seam's own message: a provider refusal, such as a stored
   * document that no longer parses, is what a settings page must show
   * verbatim. Callers brand the reference before entering, so a name outside
   * the grammar never reaches this path and fails the same way it does on the
   * read side. The details name only the reference, so no failure path can
   * carry the value back out.
   */
  private async write(ref: string, write: () => Promise<void>): Promise<void> {
    try {
      await write()
    } catch (error: unknown) {
      throw new RemoteError(
        'credential/rejected',
        error instanceof Error ? error.message : String(error),
        { ref },
        { cause: error },
      )
    }
  }
}

export default CredentialsController
