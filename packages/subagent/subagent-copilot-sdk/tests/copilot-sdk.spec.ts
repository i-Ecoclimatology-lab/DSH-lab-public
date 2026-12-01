import { afterEach, describe, expect, it, vi } from 'vitest'
import { CopilotClient } from '@github/copilot-sdk'
import type { CopilotClientOptions, SessionConfig } from '@github/copilot-sdk'
import { internals, startCopilotRun } from '../src/run.ts'

const defaultCreateClient = internals.createClient.bind(internals)

afterEach(() => {
  internals.createClient = defaultCreateClient
})

function request(signal = new AbortController().signal) {
  return { prompt: [{ type: 'text' as const, text: 'Answer this task.' }], signal }
}

function installFakeClient(
  sendAndWait: () => Promise<{ readonly data: { readonly content: string } } | undefined>,
) {
  let clientOptions: CopilotClientOptions | undefined
  let sessionConfig: SessionConfig | undefined
  const session = {
    sessionId: 'copilot-session',
    sendAndWait: vi.fn(sendAndWait),
    abort: vi.fn(async () => {}),
  }
  const client = {
    start: vi.fn(async () => {}),
    listModels: vi.fn(async () => [
      { id: 'auto', name: 'Auto', capabilities: { supports: { vision: false, reasoningEffort: false }, limits: { max_context_window_tokens: 0 } }, billing: { multiplier: 0, discountPercent: 10 } },
      { id: 'gpt-4.1', name: 'GPT 4.1', capabilities: { supports: { vision: false, reasoningEffort: false }, limits: { max_context_window_tokens: 128000 } } },
    ]),
    createSession: vi.fn(async (config: SessionConfig) => {
      sessionConfig = config
      return session
    }),
    deleteSession: vi.fn(async (_sessionId: string) => {}),
    stop: vi.fn(async () => []),
  }
  internals.createClient = (options) => {
    clientOptions = options
    return client
  }
  return {
    client,
    session,
    getClientOptions: () => clientOptions,
    getSessionConfig: () => sessionConfig,
  }
}

describe('Copilot SDK subagent', () => {
  it('uses an isolated no-tool session and deletes it on disposal', async () => {
    const fixture = installFakeClient(async () => ({ data: { content: 'The answer.' } }))
    const run = await startCopilotRun(request(), { model: 'gpt-4.1' })

    const result = await run.result
    expect(result.stopReason).toBe('completed')
    expect(result.output[0]).toEqual({ type: 'text', text: 'The answer.' })
    expect(JSON.stringify(result.output[1])).toContain('gpt-4.1')
    await run.dispose()

    expect(fixture.getClientOptions()).toMatchObject({ mode: 'empty' })
    expect(fixture.getClientOptions()?.baseDirectory).toBeTypeOf('string')
    expect(() => new CopilotClient(fixture.getClientOptions())).not.toThrow()
    expect(fixture.getSessionConfig()).toMatchObject({
      model: 'gpt-4.1',
      availableTools: [],
      systemMessage: { mode: 'replace' },
    })

    expect(fixture.getSessionConfig()?.onPermissionRequest).toBeTypeOf('function')
    expect(fixture.client.deleteSession).toHaveBeenCalledWith('copilot-session')
    expect(fixture.client.stop).toHaveBeenCalledOnce()
  })

  it('passes Auto and its tier to the SDK without fabricating billed credits', async () => {
    const fixture = installFakeClient(async () => ({ data: { content: 'ok' } }))
    const run = await startCopilotRun({ ...request(), cwd: '/tmp' }, { autoTier: 'intelligence' })
    const result = await run.result
    expect(fixture.getClientOptions()?.workingDirectory).toBe('/tmp')
    expect(fixture.getSessionConfig()).toMatchObject({
      model: 'auto', autoTier: 'intelligence', enableSkills: false, remoteSession: 'off',
    })
    const summary = result.output.at(-1)
    if (summary?.type !== 'text') throw new Error('missing usage summary')
    expect(summary.text).toContain('"advertisedDiscountPercent":10')
    expect(summary.text).toContain('"calls":[]')
    expect(JSON.stringify(summary)).not.toContain('creditsUsed')
    await run.dispose()
  })

  it('rejects a model absent from the authenticated SDK catalog', async () => {
    const fixture = installFakeClient(async () => undefined)
    await expect(startCopilotRun(request(), { model: 'hydrafusion' })).rejects.toThrow('Copilot SDK initialization failed')
    expect(fixture.client.createSession).not.toHaveBeenCalled()
    expect(fixture.client.stop).toHaveBeenCalledOnce()
  })

  it('records actual call models and server billing without treating multipliers as credits', async () => {
    const fixture = installFakeClient(async () => {
      fixture.getSessionConfig()?.onEvent?.({
        type: 'assistant.usage',
        id: 'usage-1', parentId: null, timestamp: new Date().toISOString(), ephemeral: true,
        data: { model: 'gpt-4.1', isAuto: true, inputTokens: 12, outputTokens: 4, cost: 99, copilotUsage: { totalNanoAiu: 200000 } },
      })
      return { data: { content: 'ok' } }
    })
    const run = await startCopilotRun(request(), {})
    const summary = (await run.result).output.at(-1)
    if (summary?.type !== 'text') throw new Error('missing usage summary')
    expect(summary.text).toContain('"model":"gpt-4.1"')
    expect(summary.text).toContain('"nanoAiu":200000')
    expect(summary.text).toContain('"creditsUsed":0.0002')
    expect(summary.text).toContain('"isAuto":true')
    expect(summary.text).not.toContain('99')
    await run.dispose()
  })

  it('cancels tools on disposal and waits for admitted tools to drain', async () => {
    const fixture = installFakeClient(() => new Promise(() => {}))
    let release!: () => void
    const pending = new Promise<void>((resolve) => { release = resolve })
    const cancelTools = vi.fn()
    const run = await startCopilotRun(request(), { cancelTools, drainTools: () => pending })
    const disposing = run.dispose()
    expect(cancelTools).toHaveBeenCalledOnce()
    expect(fixture.client.deleteSession).not.toHaveBeenCalled()
    release()
    await disposing
    await expect(run.result).resolves.toMatchObject({ stopReason: 'aborted' })
    expect(fixture.client.deleteSession).toHaveBeenCalledOnce()
  })

  it('aborts a published turn and returns a resolved aborted result', async () => {
    const controller = new AbortController()
    const fixture = installFakeClient(() => new Promise(() => {}))
    const run = await startCopilotRun(request(controller.signal), {})
    await vi.waitFor(() =>{  expect(fixture.session.sendAndWait).toHaveBeenCalledOnce() })

    controller.abort()
    await expect(run.result).resolves.toMatchObject({ stopReason: 'aborted' })
    expect(fixture.session.abort).toHaveBeenCalledOnce()
    await run.dispose()
    expect(fixture.client.deleteSession).toHaveBeenCalledWith('copilot-session')
  })

  it('does not expose SDK startup errors in the rejection message', async () => {
    const fixture = installFakeClient(async () => undefined)
    fixture.client.start.mockRejectedValue(new Error('private runtime details'))

    await expect(startCopilotRun(request(), {})).rejects.toThrow('Copilot SDK initialization failed')
    expect(fixture.client.stop).toHaveBeenCalledOnce()
  })
})
