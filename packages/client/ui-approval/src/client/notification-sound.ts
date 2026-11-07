/** Small synthesized notification sounds without external assets. */

export type NotificationSoundKind = 'complete' | 'approval'

const DEFAULT_VOLUME_PERCENT = 200

type BrowserAudioContext = AudioContext & { state: AudioContextState }

let audio: BrowserAudioContext | undefined
let audioUnlocked = false
let unlockUsers = 0
let unlockHandler: (() => void) | undefined

function unlock(): void {
  if (audio === undefined) {
    const AudioContextConstructor = window.AudioContext
    audio = new AudioContextConstructor()
  }
  audioUnlocked = true
  if (audio.state === 'suspended') {
    void audio.resume().catch((error: unknown) => {
      console.warn('client-modules: notification audio could not be resumed', error)
    })
  }
}

/** Install one shared, gesture-gated audio unlocker for browser autoplay policies. */
export function installNotificationSoundUnlock(): () => void {
  if (typeof window === 'undefined' || typeof document === 'undefined') return () => {}
  unlockUsers += 1
  if (unlockHandler === undefined) {
    unlockHandler = unlock
    document.addEventListener('pointerdown', unlockHandler, { passive: true })
    document.addEventListener('keydown', unlockHandler)
  }
  let disposed = false
  return () => {
    if (disposed) return
    disposed = true
    unlockUsers -= 1
    if (unlockUsers === 0 && unlockHandler !== undefined) {
      document.removeEventListener('pointerdown', unlockHandler)
      document.removeEventListener('keydown', unlockHandler)
      unlockHandler = undefined
    }
  }
}

function tone(context: BrowserAudioContext, frequency: number, startAt: number, duration: number, volumePercent: number): void {
  const oscillator = context.createOscillator()
  const gain = context.createGain()
  oscillator.type = 'sine'
  oscillator.frequency.value = frequency
  gain.gain.setValueAtTime(0.0001, startAt)
  gain.gain.exponentialRampToValueAtTime(0.07 * volumePercent / 100, startAt + 0.015)
  gain.gain.exponentialRampToValueAtTime(0.0001, startAt + duration)
  oscillator.connect(gain)
  gain.connect(context.destination)
  oscillator.start(startAt)
  oscillator.stop(startAt + duration)
}

/** Play only when enabled and the DSH document is not currently in the foreground. */
export function playNotificationSound(kind: NotificationSoundKind, enabled = true, volumePercent = DEFAULT_VOLUME_PERCENT): void {
  if (!enabled || typeof document === 'undefined' || typeof window === 'undefined') return
  if (document.visibilityState === 'visible' && document.hasFocus()) return
  if (audio === undefined || !audioUnlocked) return
  if (audio.state === 'suspended') {
    void audio.resume().then(() => {
      if (audio !== undefined) playTones(audio, kind, volumePercent)
    }).catch((error: unknown) => {
      console.warn('client-modules: notification sound playback failed', error)
    })
    return
  }
  if (audio.state !== 'running') return
  playTones(audio, kind, volumePercent)
}

function playTones(context: BrowserAudioContext, kind: NotificationSoundKind, volumePercent: number): void {
  const startAt = context.currentTime + 0.01
  if (kind === 'complete') {
    tone(context, 880, startAt, 0.16, volumePercent)
    return
  }
  tone(context, 660, startAt, 0.14, volumePercent)
  tone(context, 880, startAt + 0.19, 0.18, volumePercent)
}
