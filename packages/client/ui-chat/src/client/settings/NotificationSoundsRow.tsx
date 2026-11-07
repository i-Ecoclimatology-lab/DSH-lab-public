/** General Settings row for background notification sounds and volume. */
import { useEffect, useState } from 'react'
import type { InjectFace, PropsLocale, PropsRuntime } from '@deepseek-ai/dsh-client-ui-slots'
import type { SnapshotStore } from '@deepseek-ai/dsh-client-store'
import type { ChatKey } from '../locale.ts'
import { PreferenceRow } from './PreferenceRow.tsx'
import css from './NotificationSoundsRow.module.css'

export interface NotificationSoundsRowInjected {
  hooks: { notificationSounds: SnapshotStore<boolean>; notificationSoundVolume: SnapshotStore<number> }
  setNotificationSounds: (enabled: boolean) => void
  setNotificationSoundVolume: (volumePercent: number) => void
}

type Props = PropsRuntime<'settings.general.item'> & PropsLocale<'chat'> & InjectFace<NotificationSoundsRowInjected>

const OPTIONS = [
  { id: 'enabled', label: 'settings.sounds.enabled' },
  { id: 'disabled', label: 'settings.sounds.disabled' },
] as const satisfies readonly { id: string; label: ChatKey }[]

export function NotificationSoundsRow({
  useNotificationSounds,
  useNotificationSoundVolume,
  setNotificationSounds,
  setNotificationSoundVolume,
  t,
}: Props) {
  const enabled = useNotificationSounds(value => value)
  const volumePercent = useNotificationSoundVolume(value => value)
  const [draftVolume, setDraftVolume] = useState(volumePercent)
  useEffect(() => { setDraftVolume(volumePercent) }, [volumePercent])
  const selected = enabled ? 'enabled' : 'disabled'
  return (
    <>
      <PreferenceRow
        title={t('settings.sounds.title')}
        description={t('settings.sounds.description')}
        value={selected}
        selectedLabel={t(enabled ? 'settings.sounds.enabled' : 'settings.sounds.disabled')}
        options={OPTIONS.map(option => ({ id: option.id, label: t(option.label) }))}
        onSelect={(value) => { setNotificationSounds(value === 'enabled') }}
      />
      <div className={css.volumeRow}>
        <div className={css.volumeText}>
          <label className={css.title} htmlFor="notification-sound-volume">{t('settings.sounds.volume')}</label>
          <div className={css.description}>{t('settings.sounds.volumeDescription')}</div>
        </div>
        <div className={css.volumeControl}>
          <input
            id="notification-sound-volume"
            type="range"
            min={50}
            max={500}
            step={10}
            value={draftVolume}
            aria-valuetext={`${draftVolume}%`}
            onChange={(event) => { setDraftVolume(Number(event.currentTarget.value)) }}
            onPointerUp={(event) => { setNotificationSoundVolume(Number(event.currentTarget.value)) }}
            onKeyUp={(event) => { setNotificationSoundVolume(Number(event.currentTarget.value)) }}
            onBlur={(event) => { setNotificationSoundVolume(Number(event.currentTarget.value)) }}
          />
          <output htmlFor="notification-sound-volume">{draftVolume}%</output>
        </div>
      </div>
    </>
  )
}
