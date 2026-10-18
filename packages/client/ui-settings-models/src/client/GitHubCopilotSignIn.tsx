/** Browser control for the Host-owned GitHub Copilot authorization flow. */

import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import type { CopilotAuthorizationFrame, CopilotAuthorizationState } from '@deepseek-ai/dsh-api-remotes/client'
import type { ModelsOperations } from './operations.ts'
import type { ModelsSectionInjected } from './ModelsSection.tsx'
import type { en } from './locales.ts'
import styles from './ModelsSection.module.css'

type Translate = ModelsSectionInjected['t']
type PromptFrame = Extract<CopilotAuthorizationFrame, { type: 'prompt' }>

/** Keep provider-supplied links on ordinary web schemes before rendering them as anchors. */
function safeAuthorizationUrl(value: string | undefined): string | undefined {
  if (value === undefined) return undefined
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : undefined
  } catch {
    return undefined
  }
}

/** @param props - Host operations and Models copy. @returns Copilot sign-in controls. */
export function GitHubCopilotSignIn({ operations, t }: { operations: ModelsOperations; t: Translate }) {
  const [state, setState] = useState<CopilotAuthorizationState>()
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const [notice, setNotice] = useState<Extract<CopilotAuthorizationFrame, { type: 'notice' }>['notice']>()
  const [prompt, setPrompt] = useState<PromptFrame>()
  const [answer, setAnswer] = useState('')
  const activeRun = useRef<ReturnType<ModelsOperations['startCopilotAuthorization']> | undefined>(undefined)

  useEffect(() => {
    let mounted = true
    void operations.getCopilotAuthorizationState().then(
      (value) => { if (mounted) setState(value) },
      () => { if (mounted) setFailed(true) },
    ).finally(() => { if (mounted) setLoading(false) })
    return () => {
      mounted = false
      activeRun.current?.cancel()
      activeRun.current = undefined
    }
  }, [operations])

  const refreshState = (clearFailure = true): void => {
    void operations.getCopilotAuthorizationState().then(
      (value) => { setState(value); if (clearFailure) setFailed(false) },
      () => { setFailed(true) },
    )
  }

  const start = (): void => {
    setFailed(false)
    setNotice(undefined)
    setPrompt(undefined)
    setAnswer('')
    setBusy(true)
    let settledStatus: Extract<CopilotAuthorizationFrame, { type: 'settled' }>['status'] | undefined
    let run: ReturnType<ModelsOperations['startCopilotAuthorization']>
    try {
      run = operations.startCopilotAuthorization((frame) => {
        switch (frame.type) {
          case 'notice':
            setNotice(frame.notice)
            return
          case 'prompt':
            setPrompt(frame)
            setAnswer(frame.prompt.kind === 'select' ? frame.prompt.options[0]?.id ?? '' : '')
            return
          case 'prompt-dismissed':
            setPrompt(current => current?.promptId === frame.promptId ? undefined : current)
            setAnswer('')
            return
          case 'settled':
            settledStatus = frame.status
            if (frame.status === 'failed') setFailed(true)
            return
        }
      })
    } catch {
      setBusy(false)
      setFailed(true)
      return
    }
    activeRun.current = run
    void run.completed.then(() => {
      if (activeRun.current !== run) return
      activeRun.current = undefined
      setPrompt(undefined)
      setAnswer('')
      setBusy(false)
      if (settledStatus === 'failed') {
        setNotice(undefined)
        setFailed(true)
      }
      refreshState(settledStatus !== 'failed')
    }).catch(() => {
      if (activeRun.current !== run) return
      activeRun.current = undefined
      setPrompt(undefined)
      setBusy(false)
      setFailed(true)
    })
  }

  const cancel = (): void => {
    activeRun.current?.cancel()
    activeRun.current = undefined
    setPrompt(undefined)
    setAnswer('')
    setBusy(false)
  }

  const submitAnswer = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault()
    if (prompt === undefined || (prompt.prompt.kind === 'select' && answer.length === 0)) return
    try {
      activeRun.current?.answer(prompt.promptId, answer)
      setPrompt(undefined)
      setAnswer('')
    } catch {
      setFailed(true)
    }
  }

  if (state?.available === false) return null

  const noticeUrl = safeAuthorizationUrl(notice?.url)
  const promptCopy = (key: keyof typeof en): string => t(key)
  return (
    <div className={styles['copilotAuth']}>
      {state?.configured
        ? <p className={styles['savedNotice']} role="status">{promptCopy('copilotConnected')}</p>
        : null}
      {state?.inFlight && !busy
        ? <p className={styles['notice']} role="status">{promptCopy('copilotBusy')}</p>
        : null}
      {notice !== undefined
        ? (
          <p className={styles['copilotNotice']} role="status" aria-live="polite">
            {notice.message}
            {notice.code === undefined ? null : <code className={styles['copilotCode']}>{notice.code}</code>}
            {noticeUrl === undefined ? null : (
              <>
                <a href={noticeUrl} target="_blank" rel="noopener noreferrer">{promptCopy('copilotOpenLink')}</a>
                <code className={styles['copilotUrl']}>{noticeUrl}</code>
                {notice.code === undefined ? null : (
                  <span className={styles['copilotDeviceHelp']}>{promptCopy('copilotDeviceCodeHelp')}</span>
                )}
              </>
            )}
          </p>
        )
        : null}
      {failed ? <p className={styles['error']} role="alert">{promptCopy('copilotSignInFailed')}</p> : null}
      {state?.available
        ? (
          <div className={styles['rowActions']}>
            <button
              type="button"
              className={styles[state.configured ? 'secondaryButton' : 'primaryButton']}
              disabled={loading || busy || state.inFlight}
              onClick={start}
            >
              {busy ? promptCopy('copilotBusy') : promptCopy(state.configured ? 'copilotReconnect' : 'copilotSignIn')}
            </button>
            {busy
              ? <button type="button" className={styles['secondaryButton']} onClick={cancel}>{promptCopy('cancel')}</button>
              : null}
          </div>
        )
        : loading
          ? <p className={styles['notice']} role="status">{promptCopy('copilotLoading')}</p>
          : failed
            ? <button type="button" className={styles['secondaryButton']} onClick={() => { refreshState() }}>{promptCopy('retry')}</button>
            : null}
      {prompt === undefined
        ? null
        : (
          <form className={styles['copilotPrompt']} onSubmit={submitAnswer}>
            <label className={styles['fieldLabel']} htmlFor="copilot-authorization-answer">
              {prompt.prompt.message}
            </label>
            {prompt.prompt.kind === 'select'
              ? (
                <select
                  id="copilot-authorization-answer"
                  className={`${styles['input']} ${styles['selectInput']}`}
                  value={answer}
                  onChange={(event) => { setAnswer(event.target.value) }}
                >
                  {prompt.prompt.options.map(option => (
                    <option key={option.id} value={option.id}>{option.label}</option>
                  ))}
                </select>
              )
              : (
                <input
                  id="copilot-authorization-answer"
                  className={styles['input']}
                  type={prompt.prompt.kind === 'secret' ? 'password' : 'text'}
                  value={answer}
                  placeholder={prompt.prompt.placeholder}
                  autoComplete="off"
                  onChange={(event) => { setAnswer(event.target.value) }}
                />
              )}
            <div className={styles['editorActions']}>
              <button
                type="submit"
                className={styles['primaryButton']}
                disabled={prompt.prompt.kind === 'select' && answer.length === 0}
              >
                {promptCopy('copilotPromptSubmit')}
              </button>
              <button type="button" className={styles['secondaryButton']} onClick={cancel}>
                {promptCopy('copilotPromptCancel')}
              </button>
            </div>
          </form>
        )}
    </div>
  )
}
