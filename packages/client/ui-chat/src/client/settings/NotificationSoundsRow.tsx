/** General Settings row for background notification sounds. */
import type { InjectFace, PropsLocale, PropsRuntime } from '@deepseek-ai/dsh-client-ui-slots'
import type { SnapshotStore } from '@deepseek-ai/dsh-client-store'
import type { ChatKey } from '../locale.ts'
import { PreferenceRow } from './PreferenceRow.tsx'

export interface NotificationSoundsRowInjected {
  hooks: { notificationSounds: SnapshotStore<boolean> }
  setNotificationSounds: (enabled: boolean) => void
}

type Props = PropsRuntime<'settings.general.item'> & PropsLocale<'chat'> & InjectFace<NotificationSoundsRowInjected>

const OPTIONS = [
  { id: 'enabled', label: 'settings.sounds.enabled' },
  { id: 'disabled', label: 'settings.sounds.disabled' },
] as const satisfies readonly { id: string; label: ChatKey }[]

export function NotificationSoundsRow({ useNotificationSounds, setNotificationSounds, t }: Props) {
  const enabled = useNotificationSounds(value => value)
  const selected = enabled ? 'enabled' : 'disabled'
  return (
    <PreferenceRow
      title={t('settings.sounds.title')}
      description={t('settings.sounds.description')}
      value={selected}
      selectedLabel={t(enabled ? 'settings.sounds.enabled' : 'settings.sounds.disabled')}
      options={OPTIONS.map(option => ({ id: option.id, label: t(option.label) }))}
      onSelect={(value) => { setNotificationSounds(value === 'enabled') }}
    />
  )
}
