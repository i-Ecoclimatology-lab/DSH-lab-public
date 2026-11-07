import { afterEach, describe, expect, it, vi } from 'vitest'
import { Context } from '@deepseek-ai/cordis'
import type { SessionConfig } from '@github/copilot-sdk'
import SystemPrompt from '@deepseek-ai/dsh-system-prompt'
import ToolRuntime, { defineTool } from '@deepseek-ai/dsh-tools'
import * as NativeToolExecutor from '@deepseek-ai/dsh-tool-executor-native'
import { ToolCallId } from '@deepseek-ai/dsh-llm'
import SessionProjectionRegistry from '@deepseek-ai/dsh-session-projection'
import SubagentRuntime from '@deepseek-ai/dsh-subagent'
import ApprovalService from '@deepseek-ai/dsh-user-approval'
import { mountWorkingDirectoryFixture } from '../../subagent/tests/working-directory-fixture.ts'
import { externalTestParent } from '../../subagent/tests/external-activation-helpers.ts'
import * as plugin from '../src/index.ts'
import { internals } from '../src/run.ts'

const createClient = internals.createClient.bind(internals)
afterEach(() => { internals.createClient = createClient })

async function setup(task: (config: SessionConfig) => Promise<string>) {
  const ctx = new Context()
  await ctx.plugin(SessionProjectionRegistry)
  await ctx.plugin(SystemPrompt)
  await ctx.plugin(ToolRuntime)
  await ctx.plugin(NativeToolExecutor)
  await mountWorkingDirectoryFixture(ctx)
  await ctx.plugin(SubagentRuntime)
  const parent = await externalTestParent(ctx)
  parent.session.append('turn/start', { turn: 1 })
  await ctx.plugin(ApprovalService)
  const execute = vi.fn(async () => 'approved tool result')
  ctx.tools.register(defineTool({
    name: 'echo',
    description: 'Synthetic tool',
    parameters: {},
    output: { schema: { type: 'string' }, render: (_args, value) => [{ type: 'text', text: value }] },
    execute,
  }))
  let sessionConfig!: SessionConfig
  const abort = vi.fn(async () => {})
  const stop = vi.fn(async () => [])
  const sending = vi.fn(async () => ({ data: { content: await task(sessionConfig) } }))
  internals.createClient = () => ({
    start: async () => {},
    listModels: async () => [{
      id: 'auto', name: 'Auto',
      capabilities: { supports: { vision: false, reasoningEffort: false }, limits: { max_context_window_tokens: 0 } },
    }],
    createSession: async (config) => {
      sessionConfig = config
      return { sessionId: 'sdk-foreground', sendAndWait: sending, abort }
    },
    deleteSession: async () => {},
    stop,
  })
  await ctx.plugin(plugin, { providerName: 'copilot-sdk', allowedTools: ['echo'] })
  const controller = new AbortController()
  const callId = ToolCallId('foreground')
  const invoke = async () => {
    const batch = await ctx.tools.execute({
      calls: [{
        type: 'tool-call',
        id: callId,
        name: 'subagent_copilot',
        arguments: JSON.stringify({ description: 'Test', prompt: 'Synthetic task' }),
      }],
      agent: parent,
      signal: controller.signal,
    })
    const result = batch.results[0]
    if (result === undefined || result.callId !== callId) {
      throw new Error('DSH tool runtime returned no result for the foreground test call')
    }
    return result.result
  }
  return { ctx, parent, execute, invoke, controller, sending, abort, stop }
}

describe('foreground SDK task ownership', () => {
  it('waits for the SDK and records real DSH approval inside the parent turn', async () => {
    const gate = Promise.withResolvers<undefined>()
    const fixture = await setup(async (config) => {
      await gate.promise
      const handler = config.tools?.[0]?.handler
      if (handler === undefined) throw new Error('missing SDK host tool')
      return JSON.stringify(await handler({}, { sessionId: 'sdk', toolCallId: 'sdk-call', toolName: 'echo', arguments: {} }))
    })
    fixture.ctx.on('tools/pre-execute', async (exec, next) => exec.name === 'echo' ? { kind: 'ask' } : next())
    const approve = vi.fn(async () => 'allowed-once' as const)
    fixture.ctx.on('approval/request', approve)
    const pending = fixture.invoke()
    await vi.waitFor(() =>{  expect(fixture.sending).toHaveBeenCalledOnce() })
    expect(fixture.execute).not.toHaveBeenCalled()
    gate.resolve(undefined)
    const result = await pending
    expect(result.isError).toBe(false)
    expect(JSON.stringify(result.content)).toContain('approved tool result')
    expect(approve).toHaveBeenCalledOnce()
    expect(fixture.execute).toHaveBeenCalledOnce()
    expect(fixture.parent.inbox.nextTurn).toHaveLength(0)
    expect(fixture.stop).toHaveBeenCalledOnce()
  })

  it('cancels a published SDK task when the foreground caller is cancelled', async () => {
    const fixture = await setup(() => new Promise(() => {}))
    const pending = fixture.invoke()
    await vi.waitFor(() =>{  expect(fixture.sending).toHaveBeenCalledOnce() })
    fixture.controller.abort()
    expect((await pending).isError).toBe(true)
    expect(fixture.abort).toHaveBeenCalledOnce()
    expect(fixture.stop).toHaveBeenCalledOnce()
  })
})
