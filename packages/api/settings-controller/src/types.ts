/**
 * Browser-safe failure vocabulary of the configuration surfaces this package
 * serves. The redacted views themselves live with their seam in
 * `@deepseek-ai/dsh-settings/types`, whose Cordis event declarations already
 * register that file for the Client compilation face.
 *
 * @module @deepseek-ai/dsh-api-settings-controller/types
 */

import type { AuthorizationMethod, AuthorizationNotice, AuthorizationPromptOption } from '@deepseek-ai/dsh-authorization/types'

declare module '@deepseek-ai/dsh-typert-protocol' {
  interface RemoteErrorDetailsMap {
    /**
     * Every seam refusal that is not a stale write: an unregistered or malformed
     * namespace, a read-only provider, schema validation, storage.
     */
    'settings/rejected': { readonly ns: string }
    /**
     * The stored revision moved after the caller read it. Its own outcome rather
     * than an invalid request: the caller must re-read and re-apply.
     */
    'settings/conflict': { readonly ns: string; readonly expected: number; readonly actual: number }
    /**
     * The provider refused a valid credential write, for example because the
     * stored document no longer parses. The details name only the reference,
     * never the value.
     */
    'credential/rejected': { readonly ref: string }
  }
}

/** Confirmation that the settings document was handed to the native editor. */
export interface SettingsDocumentOpenValue {
  readonly opened: true
}

/** Safe sign-in state for the GitHub Copilot provider. */
export interface CopilotAuthorizationState {
  readonly available: boolean
  readonly configured: boolean
  readonly inFlight: boolean
  readonly methods: readonly AuthorizationMethod[]
}

/** Browser-safe prompt shape; the Host-only AbortSignal never crosses the wire. */
export type AuthorizationPromptView =
  | { readonly kind: 'text'; readonly message: string; readonly placeholder?: string }
  | { readonly kind: 'secret'; readonly message: string; readonly placeholder?: string }
  | { readonly kind: 'select'; readonly message: string; readonly options: readonly AuthorizationPromptOption[] }

/** One update from the Copilot sign-in flow. */
export type CopilotAuthorizationFrame =
  | { readonly type: 'notice'; readonly notice: AuthorizationNotice }
  | { readonly type: 'prompt'; readonly promptId: string; readonly prompt: AuthorizationPromptView }
  | { readonly type: 'prompt-dismissed'; readonly promptId: string }
  | { readonly type: 'settled'; readonly status: 'authorized' | 'cancelled' | 'failed' }

/** Client answer for the currently displayed authorization prompt. */
export interface CopilotAuthorizationInput {
  readonly promptId: string
  readonly answer: string
}
