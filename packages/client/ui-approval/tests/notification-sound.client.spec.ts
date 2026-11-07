// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let installNotificationSoundUnlock: typeof import('../src/client/notification-sound.ts').installNotificationSoundUnlock
let playNotificationSound: typeof import('../src/client/notification-sound.ts').playNotificationSound

class FakeAudioContext {
  static latest: FakeAudioContext
  state: AudioContextState = 'suspended'
  currentTime = 10
  destination = {}
  oscillator = { type: 'sine', frequency: { value: 0 }, connect: vi.fn(), start: vi.fn(), stop: vi.fn() }
  gain = {
    gain: { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() },
    connect: vi.fn(),
  }
  constructor() { FakeAudioContext.latest = this }
  createOscillator() { return this.oscillator }
  createGain() { return this.gain }
  async resume() { this.state = 'running' }
}

const originalAudioContext = window.AudioContext
const originalVisibility = Object.getOwnPropertyDescriptor(document, 'visibilityState')
beforeEach(async () => {
  vi.resetModules()
  const sound = await import('../src/client/notification-sound.ts')
  installNotificationSoundUnlock = sound.installNotificationSoundUnlock
  playNotificationSound = sound.playNotificationSound
})
afterEach(() => {
  Object.defineProperty(window, 'AudioContext', { configurable: true, value: originalAudioContext })
  if (originalVisibility === undefined) delete (document as { visibilityState?: DocumentVisibilityState }).visibilityState
  else Object.defineProperty(document, 'visibilityState', originalVisibility)
  vi.restoreAllMocks()
})

describe('notification sounds', () => {
  it('unlocks on a user gesture and plays distinct completion/approval tones in the background', async () => {
    Object.defineProperty(window, 'AudioContext', { configurable: true, value: FakeAudioContext })
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' })
    const dispose = installNotificationSoundUnlock()
    document.dispatchEvent(new Event('pointerdown'))
    await Promise.resolve()
    const context = FakeAudioContext.latest
    expect(context.state).toBe('running')

    playNotificationSound('complete')
    expect(context.oscillator.frequency.value).toBe(880)
    expect(context.gain.gain.exponentialRampToValueAtTime).toHaveBeenNthCalledWith(1, 0.14, 10.025)
    expect(context.oscillator.start).toHaveBeenCalledOnce()
    context.oscillator.start.mockClear()
    playNotificationSound('approval', true, 300)
    expect(context.oscillator.start).toHaveBeenCalledTimes(2)
    expect(context.gain.gain.exponentialRampToValueAtTime.mock.calls[4]?.[0]).toBeCloseTo(0.21)
    expect(context.gain.gain.exponentialRampToValueAtTime.mock.calls[4]?.[1]).toBe(10.215)
    dispose()
  })

  it('does not play when disabled or when the document is focused', async () => {
    Object.defineProperty(window, 'AudioContext', { configurable: true, value: FakeAudioContext })
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' })
    const dispose = installNotificationSoundUnlock()
    document.dispatchEvent(new Event('keydown'))
    await Promise.resolve()
    const context = FakeAudioContext.latest
    const start = vi.spyOn(context.oscillator, 'start')
    playNotificationSound('complete', false)
    expect(start).not.toHaveBeenCalled()
    Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
    vi.spyOn(document, 'hasFocus').mockReturnValue(true)
    playNotificationSound('complete')
    expect(start).not.toHaveBeenCalled()
    dispose()
  })
})
