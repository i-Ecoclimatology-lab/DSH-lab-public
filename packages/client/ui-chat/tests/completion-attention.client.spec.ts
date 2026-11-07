// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { BrowserCompletionAttention } from '../src/client/completion-attention.ts'

let icon: HTMLLinkElement
let originalIcon: string
let attention: BrowserCompletionAttention | undefined
let originalVisibility: PropertyDescriptor | undefined
let originalSetBadge: PropertyDescriptor | undefined
let originalClearBadge: PropertyDescriptor | undefined
const setAppBadge = vi.fn(() => Promise.resolve())
const clearAppBadge = vi.fn(() => Promise.resolve())
let focused = false

beforeEach(() => {
  icon = document.createElement('link')
  icon.rel = 'icon'
  icon.href = '/favicon.svg'
  originalIcon = icon.href
  document.head.append(icon)
  originalVisibility = Object.getOwnPropertyDescriptor(document, 'visibilityState')
  Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' })
  focused = false
  vi.spyOn(document, 'hasFocus').mockImplementation(() => focused)
  originalSetBadge = Object.getOwnPropertyDescriptor(navigator, 'setAppBadge')
  originalClearBadge = Object.getOwnPropertyDescriptor(navigator, 'clearAppBadge')
  Object.defineProperty(navigator, 'setAppBadge', { configurable: true, value: setAppBadge })
  Object.defineProperty(navigator, 'clearAppBadge', { configurable: true, value: clearAppBadge })
  setAppBadge.mockClear()
  clearAppBadge.mockClear()
})

afterEach(() => {
  attention?.dispose()
  attention = undefined
  icon.remove()
  if (originalVisibility === undefined) Reflect.deleteProperty(document, 'visibilityState')
  else Object.defineProperty(document, 'visibilityState', originalVisibility)
  if (originalSetBadge === undefined) Reflect.deleteProperty(navigator, 'setAppBadge')
  else Object.defineProperty(navigator, 'setAppBadge', originalSetBadge)
  if (originalClearBadge === undefined) Reflect.deleteProperty(navigator, 'clearAppBadge')
  else Object.defineProperty(navigator, 'clearAppBadge', originalClearBadge)
  vi.restoreAllMocks()
})

it('marks the browser icon and supported installed-app badge for a background completion until focus', async () => {
  attention = new BrowserCompletionAttention()
  attention.markIfBackground()
  expect(icon.href).toContain('data:image/svg+xml')
  expect(setAppBadge).toHaveBeenCalledWith(1)

  Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
  focused = true
  window.dispatchEvent(new Event('focus'))
  await Promise.resolve()

  expect(icon.href).toBe(originalIcon)
  expect(clearAppBadge).toHaveBeenCalledOnce()
})

it('does not mark completion while the DSH document is foregrounded', () => {
  Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' })
  focused = true
  attention = new BrowserCompletionAttention()
  attention.markIfBackground()
  expect(icon.href).toBe(originalIcon)
  expect(setAppBadge).not.toHaveBeenCalled()
})
