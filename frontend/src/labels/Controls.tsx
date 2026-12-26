import { useState, useRef, useEffect } from 'react'
import { Copy, Maximize2, Plus, X, Pencil, TriangleAlert } from 'lucide-react'
import { Dialog } from '../common'

export function Transcript({ title, text }: { title: string; text: string }) {
  const [open, expand] = useState(false)
  const [feedback, set] = useState('')
  const sequence = useRef(0),
    timer = useRef<number>(undefined)
  useEffect(
    () => () => {
      sequence.current++
      clearTimeout(timer.current)
    },
    [text],
  )
  async function copy() {
    const id = ++sequence.current
    clearTimeout(timer.current)
    try {
      await navigator.clipboard.writeText(text)
      if (id !== sequence.current) return
      set('已复制')
      timer.current = window.setTimeout(() => set(''), 1500)
    } catch {
      if (id === sequence.current) set('请选中文字手动复制')
    }
  }
  return (
    <>
      <div className="row">
        <button className="quiet" onClick={() => expand(true)}>
          <Maximize2 />
          展开全文
        </button>
        <button className="quiet" onClick={copy}>
          <Copy />
          {feedback || '复制'}
        </button>
      </div>
      <pre>{text}</pre>
      {open && (
        <Dialog title={title} close={() => expand(false)}>
          <div className="body transcript">
            <pre>{text}</pre>
          </div>
          <footer>
            <button data-first onClick={() => expand(false)}>
              返回
            </button>
            <button onClick={copy}>{feedback || '复制全文'}</button>
          </footer>
        </Dialog>
      )}
    </>
  )
}

export function Terms({
  label,
  values,
  change,
  warnings = Object.create(null),
}: {
  label: string
  values: string[]
  change: (terms: string[]) => void
  warnings?: Record<string, string>
}) {
  const [input, set] = useState('')
  const [original, edit] = useState('')
  const index = values.indexOf(original)
  const value = input.trim()
  const duplicate = values.some((t, i) => i !== index && t.toLowerCase() === value.toLowerCase())
  function reset() {
    set('')
    edit('')
  }
  function submit() {
    if (!value || duplicate) return
    change(index < 0 ? [...values, value] : values.map((t, i) => (index === i ? value : t)))
    reset()
  }
  return (
    <div className="terms">
      <h3>
        {label} <small>{values.length}</small>
      </h3>
      <div className="row">
        {values.map((term, i) => (
          <div className={'chip' + (warnings[term] ? ' disputed' : '')} key={term}>
            <button
              className="quiet"
              aria-label={'编辑 ' + term}
              onClick={() => {
                edit(term)
                set(term)
              }}
            >
              {warnings[term] ? <TriangleAlert /> : <Pencil />}
              {term} {warnings[term]}
            </button>
            <button
              className="quiet"
              aria-label={'移除 ' + term}
              onClick={() => {
                change(values.filter((_, j) => j !== i))
                reset()
              }}
            >
              <X />
            </button>
          </div>
        ))}
      </div>
      <div className="row">
        <input
          aria-label={label}
          placeholder="输入特征词，回车添加"
          value={input}
          onChange={(e) => set(e.target.value)}
          onKeyDown={(e) => {
            if (!e.nativeEvent.isComposing && e.key === 'Enter') {
              e.preventDefault()
              submit()
            }
          }}
        />
        {index >= 0 && <button onClick={reset}>取消</button>}
        <button disabled={!value || duplicate} onClick={submit}>
          <Plus />
          {index < 0 ? '加词' : '修改'}
        </button>
      </div>
      {duplicate && <small className="warn">已有「{value}」</small>}
    </div>
  )
}
