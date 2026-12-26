import { movePanel } from './Motion'
import { useId, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { FolderOpen, X } from 'lucide-react'
declare global {
  interface Window {
    pywebview?: {
      api?: {
        enable_close_guard?: () => Promise<void>
        set_title?: (name: string, dirty: boolean) => Promise<void>
        confirm_close?: () => Promise<void>
        choose_directory?: () => Promise<string | null>
      }
    }
  }
}
export function Dialog({
  title,
  close,
  children,
  busy = false,
  origin,
  drawer = false,
  focusTitle = false,
}: {
  title: string
  close: () => void
  children: ReactNode
  busy?: boolean
  origin?: DOMRect
  drawer?: boolean
  focusTitle?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const el = ref.current!
    el.showModal()
    el.querySelector<HTMLElement>('[data-first]')?.focus()
    const stop = origin && movePanel(el, origin)
    return () => {
      stop?.()
      el.close()
    }
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={title}
      className={drawer ? (origin ? 'drawer from-trigger' : 'drawer') : ''}
      onCancel={(e) => {
        e.preventDefault()
        if (!busy) close()
      }}
    >
      <header>
        <h2 tabIndex={focusTitle ? -1 : undefined} data-first={focusTitle || undefined}>
          {title}
        </h2>
        <button className="quiet" aria-label="关闭" disabled={busy} onClick={close}>
          <X />
        </button>
      </header>
      {children}
    </dialog>
  )
}
export function Directory({
  label,
  value,
  set,
  busy,
  picking,
  onPick,
}: {
  label: string
  value: string
  set: (value: string) => void
  busy: boolean
  picking: boolean
  onPick: (busy: boolean) => void
}) {
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const [error, fail] = useState(false)
  const [native, ready] = useState(!!window.pywebview?.api?.choose_directory)
  useEffect(() => {
    const check = () => ready(!!window.pywebview?.api?.choose_directory)
    window.addEventListener('pywebviewready', check)
    check()
    return () => window.removeEventListener('pywebviewready', check)
  }, [])
  async function pick() {
    const choose = window.pywebview?.api?.choose_directory
    if (!choose) {
      input.current?.focus()
      return
    }
    onPick(true)
    fail(false)
    try {
      const path = await choose()
      if (path) set(path)
    } catch {
      fail(true)
    } finally {
      onPick(false)
      requestAnimationFrame(() => input.current?.focus())
    }
  }
  return (
    <div>
      <label htmlFor={id}>{label}</label>
      <div className="row">
        <input
          id={id}
          ref={input}
          aria-label={label}
          placeholder="粘贴本机绝对路径"
          value={value}
          onChange={(e) => set(e.target.value)}
          disabled={busy}
          autoComplete="off"
        />
        {native && (
          <button disabled={busy} type="button" onClick={pick}>
            <FolderOpen />
            {picking ? '选择中…' : value ? '改选' : '选择目录'}
          </button>
        )}
      </div>
      <small>
        {error ? '无法打开选择器，请手动填写。' : '由运行服务的电脑读取。'} {value}
      </small>
    </div>
  )
}
export function Defaults({
  values = {},
  title = '默认参数',
}: {
  values?: Record<string, unknown>
  title?: string
}) {
  return (
    <details>
      <summary>{title}</summary>
      {Object.keys(values).length ? (
        <dl>
          {Object.entries(values).map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{String(v)}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p>此模板没有默认参数。</p>
      )}
    </details>
  )
}

export function GroupMark({ id }: { id?: string | null }) {
  const shared = !id || id === 'shared'
  let index = 0
  for (const c of id ?? '') index = (31 * index + c.charCodeAt(0)) >>> 0
  return <i aria-hidden className="group-mark" data-tone={shared ? 'shared' : index % 3} />
}
