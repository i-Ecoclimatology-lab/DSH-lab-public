import type { Tool } from '@github/copilot-sdk'
import type { Agent } from '@deepseek-ai/dsh-agent'
import type { ToolCallId } from '@deepseek-ai/dsh-llm'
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
          const result = await runtime.execute({
            callId: brandString<ToolCallId>(`copilot:${randomUUID()}`),
            name,
            arguments: args,
            agent: parent,
            signal: invocation.signal === undefined ? signal : AbortSignal.any([signal, invocation.signal]),
          })
          return {
            resultType: result.isError ? 'failure' as const : 'success' as const,
            textResultForLlm: JSON.stringify(result.isError
              ? { isError: true, error: result.error, content: result.content }
              : { isError: false, value: result.value, content: result.content }),
          }
        })
        tail = run.then(() => {}, () => {})
        return run
      },
    }
  })
  return { tools, drain: () => tail }
}
