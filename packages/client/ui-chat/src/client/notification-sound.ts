/** Host-backed sound preference, shared by the completion and approval surfaces. */
import { createSnapshotStore } from '@deepseek-ai/dsh-client-store'
import type { ConfigForm } from '@deepseek-ai/dsh-client-ui-settings/client'
import type { ChatSettings } from '../chat-settings.ts'

/** Read-only sound state for consumers that need no mutation surface. */
export class NotificationSoundPolicy {
  private readonly unsubscribe: () => void
  readonly enabled = createSnapshotStore(true)
  readonly volumePercent = createSnapshotStore(200)

  constructor(private readonly host: ConfigForm<ChatSettings>) {
    const adopt = (): void => {
      const settings = host.getSnapshot().value
      if (settings?.notificationSounds !== undefined) this.enabled.set(settings.notificationSounds)
      if (settings?.notificationSoundVolume !== undefined) this.volumePercent.set(settings.notificationSoundVolume)
    }
    this.unsubscribe = host.subscribe(adopt)
    adopt()
  }

  dispose(): void { this.unsubscribe() }

  setEnabled(enabled: boolean): void {
    if (enabled === this.enabled.getSnapshot()) return
    this.enabled.set(enabled)
    void this.host.set('notificationSounds', enabled).catch((error: unknown) => {
      console.warn('ui-chat: could not save notification sound preference', error)
    })
  }

  setVolumePercent(volumePercent: number): void {
    if (volumePercent === this.volumePercent.getSnapshot()) return
    this.volumePercent.set(volumePercent)
    void this.host.set('notificationSoundVolume', volumePercent).catch((error: unknown) => {
      console.warn('ui-chat: could not save notification sound volume', error)
    })
  }
}
