import type { Tool } from '@github/copilot-sdk'
import type { Agent } from '@deepseek-ai/dsh-agent'
import type { ToolCallBlock, ToolCallId } from '@deepseek-ai/dsh-llm'
import type { ToolRuntime } from '@deepseek-ai/dsh-tools'
import { brandString } from '@deepseek-ai/dsh-brand'
import { randomUUID } from 'node:crypto'

/** Expose only explicitly allowed, parent-visible tools through DSH policy. */
export function bridgeTools(
  runtime: ToolRuntime,
  parent: Agent,
  allowed: readonly string[],
  signal: AbortSignal,
): { tools: Tool[]; drain: () => Promise<void> } {
  const schemas = runtime.schemas(parent)
  let tail = Promise.resolve()
  const tools = allowed.map((name): Tool => {
    if (name === 'run_code' || name.startsWith('subagent') || name === 'send_message') {
      throw new Error(`Copilot SDK tool bridge does not allow delegation or unrestricted dispatch: "${name}"`)
    }
    const schema = schemas.find(candidate => candidate.name === name)
    if (schema === undefined) throw new Error(`Copilot SDK allowed tool is not visible to the parent: "${name}"`)
    return {
      name: schema.name,
      description: schema.description,
      parameters: schema.parameters,
      defer: 'never',
      // SDK approval is replaced by the DSH registry's complete policy pipeline.
      skipPermission: true,
      handler: (args, invocation) => {
        const run = tail.then(async () => {
          signal.throwIfAborted()
          const callId = brandString<ToolCallId>(`copilot:${randomUUID()}`)
          const rawArguments = JSON.stringify(args)
          if (rawArguments === undefined) {
            throw new TypeError('Copilot SDK tool arguments must be JSON-serializable')
          }
          const call: ToolCallBlock = {
            type: 'tool-call',
            id: callId,
            name,
            arguments: rawArguments,
          }
          const batch = await runtime.execute({
            calls: [call],
            signal: invocation.signal === undefined ? signal : AbortSignal.any([signal, invocation.signal]),
            agent: parent,
          })
          const result = batch.results[0]
          if (result === undefined || result.callId !== callId) {
            throw new Error('DSH tool runtime returned no result for the Copilot SDK tool call')
          }
          return {
            resultType: result.result.isError ? 'failure' as const : 'success' as const,
            textResultForLlm: JSON.stringify(result.result.isError
              ? { isError: true, error: result.result.error, content: result.result.content }
              : { isError: false, value: result.result.value, content: result.result.content }),
          }
        })
        tail = run.then(() => {}, () => {})
        return run
      },
    }
  })
  return { tools, drain: () => tail }
}
