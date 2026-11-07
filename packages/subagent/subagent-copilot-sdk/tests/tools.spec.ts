import { afterEach, describe, expect, it, vi } from 'vitest'
import { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import { SessionId } from '@deepseek-ai/dsh-session'
import SystemPrompt from '@deepseek-ai/dsh-system-prompt'
import ToolRuntime, { defineTool } from '@deepseek-ai/dsh-tools'
import type { ToolExecution } from '@deepseek-ai/dsh-tools'
import * as NativeToolExecutor from '@deepseek-ai/dsh-tool-executor-native'
import { bridgeTools } from '../src/tools.ts'

const contexts: Context[] = []
afterEach(async () => {
  await Promise.all(contexts.splice(0).map(ctx => ctx.fiber.dispose()))
})

async function setup(execute = vi.fn(async () => 'ok')) {
  const ctx = new Context()
  contexts.push(ctx)
  await ctx.plugin(SystemPrompt)
  await ctx.plugin(ToolRuntime)
  await ctx.plugin(NativeToolExecutor)
  ctx.tools.register(defineTool({
    name: 'echo',
    description: 'Test only',
    parameters: {},
    output: { schema: { type: 'string' }, render: (_args, value) => [{ type: 'text', text: value }] },
    execute,
  }))
  const parent = { id: SessionId('test-parent') } as Agent
  const controller = new AbortController()
  const bridge = bridgeTools(ctx.tools, parent, ['echo'], controller.signal)
  const handler = bridge.tools[0]?.handler
  if (handler === undefined) throw new Error('missing bridged tool')
  const invoke = () => handler({}, { sessionId: 'sdk-session', toolCallId: 'call', toolName: 'echo', arguments: {} })
  return { ctx, parent, controller, bridge, invoke, execute }
}

describe('SDK to DSH tool boundary', () => {
  it('enforces the allowlist and denies dispatch and delegation tools', async () => {
    const { ctx, parent } = await setup()
    const signal = new AbortController().signal
    expect(bridgeTools(ctx.tools, parent, [], signal).tools).toEqual([])
    expect(() => bridgeTools(ctx.tools, parent, ['hidden'], signal)).toThrow('not visible')
    for (const name of ['run_code', 'subagent_copilot', 'send_message']) {
      expect(() => bridgeTools(ctx.tools, parent, [name], signal)).toThrow('does not allow')
    }
  })

  it('preserves the parent scope and passes through DSH denial', async () => {
    const { ctx, parent, invoke, execute } = await setup()
    const policy = vi.fn(async (exec: ToolExecution) => {
      expect(exec.agent).toBe(parent)
      return { kind: 'deny' as const, reason: 'not approved' }
    })
    ctx.on('tools/pre-execute', policy)
    const result = await invoke()
    expect(result).toMatchObject({ resultType: 'failure' })
    expect(JSON.stringify(result)).toContain('not approved')
    expect(policy).toHaveBeenCalledOnce()
    expect(execute).not.toHaveBeenCalled()
  })

  it('fails closed when approval is requested but no approval service exists', async () => {
    const { ctx, invoke, execute } = await setup()
    ctx.on('tools/pre-execute', async () => ({ kind: 'ask', reason: 'explicit approval required' }))
    await expect(invoke()).resolves.toMatchObject({ resultType: 'failure' })
    expect(execute).not.toHaveBeenCalled()
  })

  it('serializes SDK calls and drains admitted DSH work', async () => {
    let release!: () => void
    const pending = new Promise<void>((resolve) => { release = resolve })
    const execute = vi.fn(async () => { await pending; return 'ok' })
    const { invoke, bridge } = await setup(execute)
    const first = invoke()
    const second = invoke()
    await vi.waitFor(() =>{  expect(execute).toHaveBeenCalledOnce() })
    release()
    await expect(first).resolves.toMatchObject({ resultType: 'success' })
    await expect(second).resolves.toMatchObject({ resultType: 'success' })
    await bridge.drain()
    expect(execute).toHaveBeenCalledTimes(2)
  })

  it('does not dispatch queued calls after cancellation', async () => {
    const { controller, invoke, execute } = await setup()
    controller.abort()
    await expect(invoke()).rejects.toThrow()
    expect(execute).not.toHaveBeenCalled()
  })
})
