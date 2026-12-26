import { useEffect, useRef, useState } from 'react'
import { Keyboard } from 'lucide-react'
import { Dialog } from './common'

export const mod = /Mac/.test(navigator.platform) ? '⌘' : 'Ctrl'
export function single(target: EventTarget | null) {
  return (
    target instanceof HTMLElement &&
    !!target.closest('.shell:not([data-single=off])') &&
    !target.closest('input,textarea,select,[contenteditable],[role=menu],dialog') &&
    !window.getSelection()?.toString()
  )
}
const commands = [
  ['素材图格', 'J / K 下一项、上一项 · 方向键按格移动', 1],
  [
    '裁切画布',
    'J / K 或 PageDown / PageUp 切图 · N 新建 · Delete 删除 · 方向键移框 · 空格拖动平移 · F / 0 适应 · 1 原像素 · + / − 缩放',
    2,
  ],
  ['审阅队列', 'J / K 或 ↓ / ↑ 切换选区 · 正文内 ' + mod + '+Enter 保存并下一项', 4],
  ['样张对比', '聚焦图面后 0 适应 · + / − 缩放 · 方向键平移', 5],
  ['画布与批改预览', mod + '+Z 撤销 · ' + mod + '+Shift+Z 重做', 2],
] as const
export function Shortcuts({
  stage,
  go,
  enabled,
  toggle,
}: {
  stage: number
  go: (n: number) => void
  enabled: boolean
  toggle: (v: boolean) => void
}) {
  const [open, show] = useState(false),
    [waiting, hint] = useState(false)
  const origin = useRef<HTMLElement | null>(null)
  function help() {
    origin.current = document.activeElement as HTMLElement
    show(true)
  }
  useEffect(() => {
    if (!waiting) return
    const clear = () => hint(false)
    const timer = setTimeout(clear, 1200)
    window.addEventListener('blur', clear)
    document.addEventListener('focusin', clear)
    document.addEventListener('pointerdown', clear)
    return () => {
      clearTimeout(timer)
      window.removeEventListener('blur', clear)
      document.removeEventListener('focusin', clear)
      document.removeEventListener('pointerdown', clear)
    }
  }, [waiting])
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (waiting) hint(false)
      if (
        !enabled ||
        e.defaultPrevented ||
        e.isComposing ||
        e.repeat ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        !single(e.target) ||
        document.querySelector('dialog[open]')
      )
        return
      if (waiting && /^[1-6]$/.test(e.key)) go(Number(e.key) - 1)
      else if (waiting && e.key === 'Escape') hint(false)
      else if (e.key === '?') help()
      else if (e.key.toLowerCase() === 'g') hint(true)
      else return
      e.preventDefault()
      e.stopPropagation()
    }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  })
  return (
    <>
      <button
        data-waiting={waiting}
        className="quiet shortcuts"
        aria-label="快捷键"
        title="快捷键  ?"
        onClick={help}
      >
        <Keyboard />
        <span>{waiting ? '转到步骤 1–6' : '快捷键'}</span>
      </button>
      {open && (
        <Dialog
          title="快捷键"
          focusTitle
          close={() => {
            show(false)
            const previous = origin.current
            queueMicrotask(() =>
              (previous?.isConnected ? previous : document.querySelector('main'))?.focus(),
            )
          }}
        >
          <div className="body keymap">
            <label className="row">
              <input type="checkbox" checked={enabled} onChange={(e) => toggle(e.target.checked)} />
              启用单字符快捷键
            </label>
            {[...commands]
              .sort((a, b) => Number(b[2] === stage) - Number(a[2] === stage))
              .map(([name, text]) => (
                <section key={name}>
                  <b>{name}</b>
                  <p>{text}</p>
                </section>
              ))}
            <section>
              <b>工作区</b>
              <p>
                ? 帮助 · G 后按 1–6 切站 · {mod}+S 保存当前更改（训练参数需预检） · Esc 逐层返回
              </p>
            </section>
          </div>
        </Dialog>
      )}
    </>
  )
}
