/** The local-draft delete action shown only on non-current blank draft rows. */
import { IconTrashOutlineRegular, Tooltip } from '@deepseek-ai/dsh-client-ui-primitives'
import type { DeleteDraftInjected, SessionRowActionProps } from '../contract/slots.ts'
import css from '../rows/Rows.module.css'

/**
 * Delete one cached draft without touching the Host Session history.
 * @param props - row identity, delete callback, and Workspace locale seat.
 * @returns the accessible hover button.
 */
export function DeleteDraftRowButton({
  sessionId, deleteDraft, t,
}: SessionRowActionProps<DeleteDraftInjected>) {
  return (
    <Tooltip label={t('actions.deleteDraft')} side="bottom" align="end" delayMs={500} portal>
      <button
        type="button"
        className={css.iconButton}
        aria-label={t('actions.deleteDraft')}
        onClick={() => { deleteDraft(sessionId) }}
      >
        <IconTrashOutlineRegular size={14} />
      </button>
    </Tooltip>
  )
}
