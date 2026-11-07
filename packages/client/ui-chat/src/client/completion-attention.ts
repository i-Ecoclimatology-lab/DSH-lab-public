/** Browser-level completion attention for the DSH tab and installed PWA. */

const ATTENTION_ICON = `data:image/svg+xml,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><circle cx="16" cy="16" r="15" fill="#242424"/><text x="16" y="22" fill="#fff" font-family="sans-serif" font-size="19" font-weight="700" text-anchor="middle">D</text><circle cx="25" cy="7" r="6" fill="#ff8a00" stroke="#fff" stroke-width="2"/></svg>',
)}`

/** Marks a background completion until the operator returns to DSH. */
export class BrowserCompletionAttention {
  private active = false
  private disposed = false
  private readonly originalIcons = new Map<HTMLLinkElement, string>()

  constructor() {
    if (typeof window === 'undefined' || typeof document === 'undefined') return
    window.addEventListener('focus', this.clearWhenVisible)
    document.addEventListener('visibilitychange', this.clearWhenVisible)
  }

  /** Mark a completed turn only when the DSH document is not foregrounded. */
  markIfBackground(): void {
    if (this.disposed || typeof document === 'undefined' || typeof window === 'undefined') return
    if (document.visibilityState === 'visible' && document.hasFocus()) return
    if (this.active) return
    this.active = true
    this.updateIcons(true)
    const badge = navigator
    if (typeof badge.setAppBadge !== 'function') return
    void badge.setAppBadge(1).catch((error: unknown) => {
      console.warn('ui-chat: could not set the installed-app completion badge', error)
    })
  }

  /** Release the favicon and installed-app badge when DSH is foregrounded. */
  dispose(): void {
    if (this.disposed) return
    this.disposed = true
    if (typeof window !== 'undefined') window.removeEventListener('focus', this.clearWhenVisible)
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', this.clearWhenVisible)
    this.clear()
  }

  private readonly clearWhenVisible = (): void => {
    if (typeof document !== 'undefined' && document.visibilityState === 'visible' && document.hasFocus()) this.clear()
  }

  private clear(): void {
    if (!this.active) return
    this.active = false
    this.updateIcons(false)
    const badge = navigator
    if (typeof badge.clearAppBadge !== 'function') return
    void badge.clearAppBadge().catch((error: unknown) => {
      console.warn('ui-chat: could not clear the installed-app completion badge', error)
    })
  }

  private updateIcons(marked: boolean): void {
    if (typeof document === 'undefined') return
    for (const link of document.querySelectorAll<HTMLLinkElement>('link[rel~="icon"]')) {
      if (!this.originalIcons.has(link)) this.originalIcons.set(link, link.href)
      const original = this.originalIcons.get(link)
      if (marked) link.href = ATTENTION_ICON
      else if (original !== undefined) link.href = original
    }
  }
}
