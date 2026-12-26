import { Advisor } from './health/Hardware'
import { useRef, useState, useLayoutEffect } from 'react'
import { useIndicator } from './Motion'
import { Check, ArrowRight } from 'lucide-react'
import { Dialog, Directory, Defaults } from './common'
import { variant, absolute, invalidWord, wordHelp, type Info, type Registry } from './projects'
export type Creation = Info & { directory: string }
export function Wizard({
  registry: { models, tasks },
  submit,
  close,
  open,
  busy,
  picking,
  onPick,
  error,
  exists,
  unknown,
  dirty,
}: {
  registry: Registry
  submit: (data: Creation) => void
  close: () => void
  open: (path: string) => void
  busy: boolean
  picking: boolean
  onPick: (v: boolean) => void
  error: string
  exists: boolean
  unknown: boolean
  dirty: (v: boolean) => void
}) {
  const available = models.filter((x) => x.status === 'executable')
  const [data, update] = useState<Creation>({
    name: '',
    directory: '',
    trigger: '',
    task_type: '',
    base_model: available.length === 1 ? available[0].id : '',
  })
  const [second, page] = useState(false),
    [confirm, ask] = useState(false)
  const [bad, invalid] = useState('')
  const scroll = useRef([0, 0]),
    body = useRef<HTMLDivElement>(null)
  const task = tasks.find((x) => x.id === data.task_type),
    model = models.find((x) => x.id === data.base_model)
  const word = variant(task)
  const indicator = useIndicator(second ? '' : data.task_type)
  const touched = !!(
    task ||
    data.directory ||
    data.name ||
    data.trigger ||
    model !== (available.length === 1 ? available[0] : undefined)
  )
  function set(k: keyof Creation, v: string) {
    update({ ...data, [k]: v })
    invalid('')
    dirty(true)
  }
  const resume = useRef<HTMLButtonElement>(null)
  const previous = useRef<HTMLElement | null>(null)
  function cancel() {
    if (confirm) ask(false)
    else if (touched) {
      previous.current = document.activeElement as HTMLElement
      ask(true)
    } else close()
  }
  function scroller() {
    const el = body.current!
    return getComputedStyle(el).overflowY === 'visible' ? el.closest('dialog')! : el
  }
  function focusField(field: HTMLElement | null) {
    if (!field) return
    field.focus({ preventScroll: true })
    const label = field.closest('label') || field
    label.scrollIntoView?.({ block: 'nearest' })
  }
  useLayoutEffect(() => {
    const el = body.current!
    scroller().scrollTop = scroll.current[Number(second)]
    focusField(
      el.querySelector(second ? 'input[name=name]' : 'input[name=task]:checked') ||
        el.querySelector('[data-first]'),
    )
  }, [second])
  useLayoutEffect(() => {
    if (confirm) focusField(resume.current)
    else if (previous.current) {
      focusField(
        previous.current.isConnected
          ? previous.current
          : body.current!.querySelector('input:checked, input[name=name]'),
      )
      previous.current = null
    }
  }, [confirm])
  function move(next: boolean) {
    scroll.current[Number(second)] = scroller().scrollTop
    page(next)
    invalid('')
  }
  function next() {
    if (busy || confirm || unknown || !task || !model) return
    if (!second) {
      move(true)
      return
    }
    const index = !data.name.trim()
      ? 0
      : !absolute(data.directory)
        ? 1
        : !data.trigger.trim() || invalidWord(data.trigger)
          ? 2
          : -1
    if (index >= 0) {
      invalid(['请填写项目名称', '请填写最终项目目录的绝对路径', wordHelp][index])
      focusField(body.current!.querySelectorAll('input')[index])
      return
    }
    submit(data)
  }
  return (
    <Dialog title="新建项目" busy={busy || unknown} close={cancel}>
      <div className="steps">
        <strong>{second ? '2 / 2　项目位置与触发词' : '1 / 2　训练目标'}</strong>
        <i />
        <i className={second ? '' : 'off'} />
      </div>
      <div
        ref={body}
        className="body"
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.nativeEvent.isComposing && e.target instanceof HTMLInputElement) {
            e.preventDefault()
            next()
          }
        }}
      >
        <fieldset
          className={second ? 'forward' : 'back'}
          key={Number(second)}
          disabled={busy || confirm || unknown}
        >
          {!second ? (
            <>
              <h3>训练类型</h3>
              <div className="tasks" ref={indicator}>
                <i className="marker" hidden />
                {tasks.map((t, i) => (
                  <label key={t.id}>
                    <input
                      type="radio"
                      data-first={!i || undefined}
                      name="task"
                      checked={t === task}
                      onChange={() => set('task_type', t.id)}
                    />
                    <b>{t.name}</b>
                    {task === t && <Check />}
                    <small>
                      {variant(t) === '皮肤'
                        ? '多皮肤人物已深度调优'
                        : variant(t)
                          ? '支持多套装分组'
                          : '仅用全局触发词'}
                    </small>
                  </label>
                ))}
              </div>
              <div className="row model-heading">
                <h3>基模型</h3>
                {model && <Advisor model={model} compact />}
              </div>
              <div className="models">
                {models.map((m) => (
                  <label key={m.id}>
                    <input
                      type="radio"
                      name="model"
                      checked={model === m}
                      onChange={() => set('base_model', m.id)}
                    />
                    <b>{m.name}</b>
                    <small>
                      {m.status === 'executable' ? '已内置最佳实践' : '仅模板 · 尚无训练适配器'}
                    </small>
                  </label>
                ))}
              </div>
              <details>
                <summary>自定义配置</summary>
                <p>需在本机注册模型，当前版本不能在界面添加。</p>
                {model && <Defaults values={model.defaults} />}
              </details>
            </>
          ) : (
            <>
              <label>
                项目名称
                <input
                  name="name"
                  value={data.name}
                  onChange={(e) => set('name', e.target.value)}
                  placeholder="例如 冬日系列"
                  aria-describedby="validation"
                />
              </label>
              <div>
                <Directory
                  label="项目工作目录"
                  value={data.directory}
                  set={(v) => set('directory', v)}
                  {...{ busy, picking, onPick }}
                />
                <p>这里是最终项目目录，缺失时会创建。稍后单独选择源图目录。</p>
              </div>
              <label>
                全局触发词
                <input
                  value={data.trigger}
                  placeholder="例如 janus"
                  onChange={(e) => set('trigger', e.target.value)}
                  aria-describedby="validation"
                />
                <small>
                  {word ? '全局触发词 + ' + word + '词，公共图只用全局词' : '所有素材只用全局触发词'}
                </small>
              </label>
              <div className="panel">
                <b>
                  {task?.name}　·　{model?.name}
                </b>
                <Defaults title="默认参数 · 保存时按类型计算" values={model?.defaults} />
              </div>
            </>
          )}
        </fieldset>
      </div>
      <div id="validation" role="alert">
        {bad || error}
      </div>
      <footer>
        {confirm ? (
          <>
            <strong>放弃本次填写？</strong>
            <button ref={resume} onClick={() => ask(false)}>
              继续填写
            </button>
            <button onClick={close}>放弃新建</button>
          </>
        ) : (
          <>
            <button disabled={busy} onClick={cancel}>
              {unknown ? '结束核对' : '取消'}
            </button>
            {second && !unknown && (
              <button disabled={busy} onClick={() => move(false)}>
                上一步
              </button>
            )}
            {(exists || unknown) && (
              <button disabled={busy} onClick={() => open(data.directory)}>
                {unknown ? '重新读取' : '打开已有项目'}
              </button>
            )}
            {!unknown && (
              <button className="primary" disabled={busy || !task || !model} onClick={next}>
                {second ? (busy && !picking ? '正在创建…' : '创建项目') : '下一步'}
                <ArrowRight />
              </button>
            )}
          </>
        )}
      </footer>
    </Dialog>
  )
}
