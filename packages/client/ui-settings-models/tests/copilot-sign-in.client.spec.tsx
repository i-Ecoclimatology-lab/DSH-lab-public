// @vitest-environment jsdom
/** GitHub Copilot sign-in renders safe notices and relays prompts over its operation handle. */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type {
  CopilotAuthorizationFrame, CopilotAuthorizationState,
} from '@deepseek-ai/dsh-api-remotes/client'
import { GitHubCopilotSignIn } from '../src/client/GitHubCopilotSignIn.tsx'
import type { CopilotAuthorizationRun, ModelsOperations } from '../src/client/operations.ts'
import { en } from '../src/client/locales.ts'

afterEach(cleanup)

function operationFixture() {
  let configured = false
  let onFrame: ((frame: CopilotAuthorizationFrame) => void) | undefined
  const completion = Promise.withResolvers<undefined>()
  const answer = vi.fn<CopilotAuthorizationRun['answer']>()
  const run: CopilotAuthorizationRun = {
    answer,
    cancel: vi.fn(),
    completed: completion.promise,
  }
  const state = (): CopilotAuthorizationState => ({
    available: true,
    configured,
    inFlight: false,
    methods: [{ id: 'oauth', label: 'Sign in with GitHub' }],
  })
  const operations: ModelsOperations = {
    getCopilotAuthorizationState: vi.fn(async () => state()),
    startCopilotAuthorization: vi.fn((listener: (frame: CopilotAuthorizationFrame) => void) => {
      onFrame = listener
      return run
    }),
    storeCredential: vi.fn(async (_ref, _value): Promise<string | undefined> => undefined),
    removeCredential: vi.fn(async (_ref): Promise<string | undefined> => undefined),
    writeSettings: vi.fn<ModelsOperations['writeSettings']>(async () => ({
      kind: 'refused',
      message: 'not used',
    })),
    discoverModels: vi.fn<ModelsOperations['discoverModels']>(async () => ({
      kind: 'found',
      models: [],
    })),
  }
  return {
    operations,
    run,
    answer,
    complete: (authorized = true) => { configured = authorized; completion.resolve(undefined) },
    emit: (frame: CopilotAuthorizationFrame) => { onFrame?.(frame) },
  }
}

describe('GitHub Copilot sign-in', () => {
  it('relays notices and secret prompts without opening unsafe links', async () => {
    const fixture = operationFixture()
    render(<GitHubCopilotSignIn operations={fixture.operations} t={key => en[key]} />)

    fireEvent.click(await screen.findByRole('button', { name: en.copilotSignIn }))
    fixture.emit({
      type: 'notice',
      notice: { message: 'Continue in your browser', url: 'javascript:alert(1)', code: 'ABCD-EFGH' },
    })
    fixture.emit({
      type: 'prompt',
      promptId: 'a11c011c-0c01-4ab0-a8c0-0c011c011c01',
      prompt: { kind: 'secret', message: 'Paste the one-time value', placeholder: 'One-time value' },
    })

    expect(await screen.findByText('ABCD-EFGH')).toBeTruthy()
    expect(screen.queryByRole('link')).toBeNull()
    const input = screen.getByLabelText('Paste the one-time value') as HTMLInputElement
    expect(input.type).toBe('password')
    fireEvent.change(input, { target: { value: 'one-time-secret' } })
    fireEvent.click(screen.getByRole('button', { name: en.copilotPromptSubmit }))
    expect(fixture.answer).toHaveBeenCalledWith('a11c011c-0c01-4ab0-a8c0-0c011c011c01', 'one-time-secret')

    fixture.emit({ type: 'settled', status: 'authorized' })
    fixture.complete()
    await waitFor(() => { expect(screen.getByText(en.copilotConnected)).toBeTruthy() })
    expect(screen.getByRole('button', { name: en.copilotReconnect })).toBeTruthy()
  })

  it('allows an empty text answer for optional authorization prompts', async () => {
    const fixture = operationFixture()
    render(<GitHubCopilotSignIn operations={fixture.operations} t={key => en[key]} />)

    fireEvent.click(await screen.findByRole('button', { name: en.copilotSignIn }))
    fixture.emit({
      type: 'prompt',
      promptId: 'a11c011c-0c01-4ab0-a8c0-0c011c011c02',
      prompt: { kind: 'text', message: 'GitHub Enterprise URL (blank for github.com)' },
    })

    await screen.findByLabelText('GitHub Enterprise URL (blank for github.com)')
    const continueButton = screen.getByRole('button', { name: en.copilotPromptSubmit })
    expect((continueButton as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(continueButton)
    expect(fixture.answer).toHaveBeenCalledWith('a11c011c-0c01-4ab0-a8c0-0c011c011c02', '')
  })

  it('shows the device URL and explains that authorization does not redirect back', async () => {
    const fixture = operationFixture()
    render(<GitHubCopilotSignIn operations={fixture.operations} t={key => en[key]} />)

    fireEvent.click(await screen.findByRole('button', { name: en.copilotSignIn }))
    fixture.emit({
      type: 'notice',
      notice: {
        message: 'Enter this code on the verification page to finish signing in.',
        url: 'https://github.com/login/device',
        code: 'ABCD-EFGH',
      },
    })

    expect(await screen.findByText('https://github.com/login/device')).toBeTruthy()
    expect(screen.getByText(en.copilotDeviceCodeHelp)).toBeTruthy()
  })

  it('keeps a failed authorization visible after the stream finishes', async () => {
    const fixture = operationFixture()
    render(<GitHubCopilotSignIn operations={fixture.operations} t={key => en[key]} />)

    fireEvent.click(await screen.findByRole('button', { name: en.copilotSignIn }))
    fixture.emit({ type: 'settled', status: 'failed' })
    fixture.complete(false)

    expect((await screen.findByRole('alert')).textContent).toBe(en.copilotSignInFailed)
  })
})
