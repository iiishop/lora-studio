import { Shortcuts } from './Shortcuts'
import { Diagnostics } from './health/Diagnostics'
import { HardwareButton, HardwareContext, useHardware } from './health/Hardware'
import { Training, ExitTraining } from './training/Training'
import { useTraining } from './training/useTraining'
import { mode } from './training/model'
import { Labels } from './labels/Labels'
import { Framing, type Gate } from './framing/Framing'
import { durationMs } from './Motion'
import { Toast, useNotices } from './Toast'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import {
  Activity,
  PanelsTopLeft,
  Images,
  Crop,
  BookOpenText,
  Tags,
  ChartNoAxesCombined,
  Clock3,
  Check,
  ChevronDown,
  PanelLeft,
  FolderOpen,
  Plus,
  ArrowRight,
  Layers3,
  ChevronRight,
  Folder,
  Menu,
} from 'lucide-react'
import {
  absolute,
  current,
  endpoint,
  invalidWord,
  messages,
  metadata,
  patch,
  Problem,
  request,
  revise,
  variant,
  type Entry,
  type Change,
  type Draft,
  type Project,
  type Registry,
  type Report,
} from './projects'
import { Configuration } from './Configuration'
import { Wizard, type Creation } from './Wizard'
import { Materials, type View } from './Materials'
import { Dialog, Directory } from './common'
const stages = [
  ['项目与配置', PanelsTopLeft, '创建或打开项目'],
  ['素材导入与分组', Images, '导入源图并核对参与范围'],
  ['画布多选区裁切', Crop, '在大画布上为同一张源图选择多个打标区域。'],
  ['词库与打标准备', BookOpenText, '配置视觉端点，为不同变体整理特征词与指导。'],
  ['正式打标审阅', Tags, '批量生成标注，定位失败项并逐张修订。'],
  ['训练与样张对比', ChartNoAxesCombined, '设置训练参数、查看进度并比较固定种子的样张。'],
] as const
type Action = {
  keyboard?: boolean
  kind: 'create' | 'open' | 'import' | 'recent' | 'switch' | 'frame' | 'exit'
  value?: string
}
const operations = {
  create: '正在创建…',
  open: '正在打开…',
  import: '导入中…',
  save: '保存中…',
  read: '重新读取',
}
type Conflict = 'stale' | 'unknown' | 'lost'
function describe(v: unknown) {
  return v === undefined
    ? '目标已不存在'
    : v === true
      ? '是'
      : v === false
        ? '否'
        : String(v) || '空'
}
function Review({ latest, d, done }: { latest: Project; d: Draft; done: (draft: Draft) => void }) {
  const [choices, set] = useState<Draft>({})
  return (
    <section className="panel">
      <h2>核对最新版本</h2>
      <p>默认保留最新值。勾选要重新应用的修改，确认后再保存。</p>
      {Object.entries(d).map(([k, c]) => {
        const value = current(latest, c)
        return (
          <label key={k} className="review">
            <input
              type="checkbox"
              disabled={value === undefined || value === c.value}
              checked={!!choices[k]}
              onChange={(e) =>
                set(revise(latest, choices, { ...c, value: e.target.checked ? c.value : value! }))
              }
            />
            {c.label}　最新「{describe(value)}」　我的修改「{describe(c.value)}」
          </label>
        )
      })}
      <button onClick={() => done(choices)}>确认选择</button>
    </section>
  )
}
export function Workbench(registry: Registry) {
  const { models, tasks } = registry
  const [recent, list] = useState<Entry[]>(),
    [failed, fail] = useState(false),
    [refresh, reload] = useState(0)
  const [p, project] = useState<Project>(),
    [stage, step] = useState(0)
  const [d, draft] = useState<Draft>({}),
    [modal, display] = useState<Action>(),
    [pending, guard] = useState<Action>()
  const [denied, deny] = useState(false)
  const [progress, status] = useState(''),
    [error, alert] = useState(''),
    [path, set] = useState('')
  const [conflict, block] = useState<Conflict>(),
    [latest, compare] = useState<Project>()
  const [report, receipt] = useState<Omit<Report, 'project'>>(),
    { notes, tell, dismiss, clear } = useNotices(),
    [creating, touch] = useState(false)
  const [small, collapse] = useState(false),
    [menu, expand] = useState(false)
  const [single, setSingle] = useState(true)
  const [scan, scanned] = useState<{ id: string; version: string; errors: number }>()
  const issues = scan && scan.id === p?.id && scan.version === p?.version ? scan.errors : 0
  const [summary, summarize] = useState<{
    id: string
    version: string
    missing: number
    conflicts: number
  }>()
  const labels =
    summary && summary.id === p?.id && summary.version === p?.version ? summary : undefined
  const gate = useRef<Gate | null>(null)
  const [cropStatus, cropState] = useState('')
  const [labelBusy, setLabelBusy] = useState(false)
  const [exitPrompt, promptExit] = useState(false)
  const closing = useRef(false)
  const lock = useRef(false),
    last = useRef(0),
    interacted = useRef(false),
    views = useRef(new Map<string, View>()),
    shell = useRef<HTMLDivElement>(null)
  const changes = Object.values(d),
    dirty = changes.length > 0,
    busy = !!progress
  const task = tasks.find((t) => t.id === p?.task_type),
    model = models.find((m) => m.id === p?.base_model)
  const count = p?.items.filter((x) => !x.excluded).length || 0
  const ready = p?.items.filter((x) => !x.excluded && x.crop_id).length ?? 0
  const waiting = p?.items.filter((x) => !x.excluded && !x.crop_id).length ?? 0
  const labeling = !!p && (stage === 3 || stage === 4)
  const framing = stage === 2 && p && p.items.length > 0
  const training = useTraining(p, stage === 5, project, model)
  const hardware = useHardware(p, model, training)
  const [leaveTraining, askExit] = useState(false)
  const [discardTraining, askSwitch] = useState(false)
  const trainPending = training.changed || training.running || !!training.busy
  const word = variant(task)
  const locked = !!training.busy || busy || !!conflict || denied
  const message = denied
    ? messages.invalid_origin
    : error
      ? messages[error] || '操作未完成，请检查项目和目录后重试。'
      : ''
  const info = p && metadata(p, d)
  const invalid =
    changes.some((c) => c.field === 'word' && invalidWord(String(c.value))) ||
    (info && (!info.name.trim() || !info.trigger.trim() || invalidWord(info.trigger)))
  useEffect(() => {
    const controller = new AbortController()
    fail(false)
    fetch('/api/projects', {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]),
      cache: 'no-store',
    })
      .then(async (r) => {
        if (!r.ok) throw Error()
        const data = await r.json()
        if (
          !Array.isArray(data.items) ||
          data.items.some((x: Entry) => typeof x?.id !== 'string' || typeof x.name !== 'string')
        )
          throw Error()
        if (!controller.signal.aborted) list(data.items)
      })
      .catch(() => {
        if (!controller.signal.aborted) fail(true)
      })
    return () => controller.abort()
  }, [refresh])
  useEffect(() => {
    let cancelled = false
    try {
      const id = sessionStorage.getItem('training-project')
      if (id)
        void request<Project>(endpoint(id))
          .then((target) => {
            if (
              cancelled ||
              interacted.current ||
              lock.current ||
              shell.current?.querySelector('dialog[open]')
            )
              return
            views.current.set(target.id, {})
            project(target)
            step(5)
          })
          .catch(() => {
            if (!cancelled) sessionStorage.removeItem('training-project')
          })
    } catch {
      /* storage unavailable */
    }
    return () => {
      cancelled = true
    }
  }, [])
  useEffect(() => {
    if (!p) return
    try {
      if (stage === 5 || training.running) sessionStorage.setItem('training-project', p.id)
      else sessionStorage.removeItem('training-project')
    } catch {
      /* storage unavailable */
    }
  }, [stage, p?.id, training.running])
  const unsaved = dirty || creating || training.changed || cropStatus.includes('未保存')
  useEffect(() => {
    const title = () => {
      void window.pywebview?.api?.set_title?.(p?.name ?? '', unsaved).catch(() => {})
    }
    title()
    window.addEventListener('pywebviewready', title)
    return () => window.removeEventListener('pywebviewready', title)
  }, [p?.name, unsaved])
  useEffect(() => {
    function leave(e: BeforeUnloadEvent) {
      if (
        closing.current ||
        (!trainPending && !dirty && !creating && !busy && !gate.current?.pending())
      )
        return
      if (framing) gate.current?.flush()
      e.preventDefault()
      e.returnValue = true
    }
    if (trainPending || dirty || creating || busy || framing || labeling)
      window.addEventListener('beforeunload', leave)
    return () => window.removeEventListener('beforeunload', leave)
  }, [dirty, creating, busy, framing, labeling, trainPending])
  useEffect(() => {
    function keydown(e: KeyboardEvent) {
      if (e.defaultPrevented || e.isComposing || e.altKey) return
      if (e.key === 'Escape' && menu && !document.querySelector('dialog[open]')) {
        expand(false)
        railOrigin.current?.focus()
      }
      if (e.isComposing || !(e.ctrlKey || e.metaKey)) return
      if (e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (e.repeat || document.querySelector('dialog[open]')) return
        if (gate.current) gate.current.flush()
        else if (dirty && !locked && !invalid) save()
      }
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  })

  function exit() {
    if (trainPending) {
      askExit(true)
      return
    }
    finishExit()
  }
  function finishExit() {
    askExit(false)
    promptExit(false)
    if (closing.current) return
    closing.current = true
    window.pywebview?.api?.confirm_close?.().catch(() => {
      closing.current = false
      tell('未能关闭窗口，请重试')
    })
  }
  useLayoutEffect(() => {
    function requestClose() {
      if (leaveTraining) return
      if (busy || training.busy) {
        tell('操作进行中，请完成后再关闭')
        return
      }
      if (creating || conflict) {
        promptExit(true)
        return
      }
      if (dirty) {
        guard({ kind: 'exit' })
        return
      }
      if (gate.current?.closeActive) gate.current.closeActive(exit)
      else if (gate.current) gate.current.leave(exit)
      else exit()
    }
    window.addEventListener('studio-close-request', requestClose)
    return () => window.removeEventListener('studio-close-request', requestClose)
  })
  useEffect(() => {
    const enable = () =>
      window.pywebview?.api
        ?.enable_close_guard?.()
        .catch(() => tell('关窗保护未启用，请保存后退出'))
    window.addEventListener('pywebviewready', enable)
    enable()
    return () => window.removeEventListener('pywebviewready', enable)
  }, [])
  const focusStation = useRef(false)
  useLayoutEffect(() => {
    if (focusStation.current) shell.current?.querySelector('main')?.focus()
    focusStation.current = false
  }, [stage])
  function go(n: number, keyboard = !!document.body.dataset.keyboard) {
    interacted.current = true
    if (training.busy || lock.current) return
    if (n >= 2 && n <= 6 && dirty) {
      guard({ kind: 'frame', value: String(n), keyboard })
      return
    }
    if (gate.current && n === stage) {
      expand(false)
      return
    }
    if (gate.current && n !== stage) {
      gate.current.leave(() => navigate(n, keyboard))
      return
    }
    navigate(n, keyboard)
  }
  function navigate(n: number, keyboard = !!document.body.dataset.keyboard) {
    if (n === 2 || n === 4 || n === 5) {
      clear()
      alert('')
    }
    if (stage !== 6 && p) {
      const view = views.current.get(p.id)
      if (view) {
        view.conflictKey = undefined
        view.reviewVersion = undefined
      }
    }
    cropState('')
    setLabelBusy(false)
    if (n > 2 && stage <= 2) last.current = stage
    focusStation.current = keyboard && n !== stage
    step(n)
    expand(false)
  }
  function close() {
    display(undefined)
    guard(undefined)
    touch(false)
    alert('')
    set('')
  }
  function accept(target: Project, note: string) {
    if (!views.current.has(target.id)) views.current.set(target.id, {})
    project(target)
    navigate(target.trigger ? 1 : 0)
    draft({})
    receipt(undefined)
    block(undefined)
    close()
    clear()
    tell(note)
    reload((n) => n + 1)
  }
  async function run(operation: keyof typeof operations, fn: () => Promise<void>) {
    if (lock.current || denied) return
    lock.current = true
    status(operations[operation])
    alert('')
    try {
      await fn()
    } catch (err) {
      const code = err instanceof Problem ? err.message : 'offline'
      if (code === 'invalid_origin') deny(true)
      if (operation === 'create' && code === 'offline') {
        alert('check_create')
      } else if (operation === 'read' && modal?.kind === 'create') {
        alert(
          ['project_not_found', 'directory_not_found', 'invalid_origin'].includes(code)
            ? code
            : 'check_create',
        )
      } else if (
        (operation === 'save' || operation === 'import') &&
        (code === 'stale_version' ||
          code === 'item_not_found' ||
          code === 'group_not_found' ||
          code === 'project_not_found' ||
          code === 'offline')
      ) {
        close()
        block(code === 'offline' ? 'unknown' : 'stale')
      } else if (operation === 'read' && ['invalid_project', 'project_not_found'].includes(code)) {
        block('lost')
        alert(code)
      } else alert(code)
    } finally {
      status('')
      lock.current = false
    }
  }
  function open(directory: string) {
    const check = error === 'check_create'
    void run(check ? 'read' : 'open', async () => {
      const result = await request<Project>('/api/projects/open', { directory })
      accept(result, check ? '已读取目录，请核对项目信息' : '项目已打开')
    })
  }
  function start(a: Action) {
    interacted.current = true
    if (locked || lock.current) return
    if (a.kind === 'exit') {
      close()
      exit()
      return
    }
    if (a.kind === 'frame') {
      close()
      navigate(Number(a.value), a.keyboard)
      return
    }
    if (a.kind === 'switch' && training.running) {
      tell('请先停止训练或等待任务完成')
      return
    }
    if (a.kind === 'switch' && training.changed) {
      askSwitch(true)
      return
    }
    if (gate.current && a.kind === 'switch') {
      gate.current.leave(() => display(a))
      return
    }
    if (dirty) {
      guard(a)
      return
    }
    close()
    if (a.kind === 'import') clear()
    if (a.kind === 'recent') {
      void run('open', async () => accept(await request<Project>(endpoint(a.value!)), '项目已打开'))
    } else {
      set(a.value || '')
      display(a)
    }
  }
  function create(data: Creation) {
    void run('create', async () =>
      accept(await request<Project>('/api/projects', data), '项目已创建，选择源图目录'),
    )
  }
  function ingest() {
    if (!p) return
    void run('import', async () => {
      const result = await request<Report>(endpoint(p.id) + '/import', {
        directory: path,
        version: p.version,
      })
      project(result.project)
      receipt({ added: result.added, duplicates: result.duplicates, warnings: result.warnings })
      close()
      tell(
        result.added ? '已加入 ' + result.added + ' 张源图' : '没有新增素材，已保留原有设置',
        'import',
      )
    })
  }
  function save(after?: Action) {
    if (!p || locked || !dirty || invalid) return
    const view = views.current.get(p.id)
    if (view) view.anchor = undefined
    void run('save', async () => {
      const updated = await request<Project>(endpoint(p.id), patch(p, d), 'PATCH')
      project(updated)
      draft({})
      tell('更改已保存', 'save')
      guard(after)
      reload((n) => n + 1)
    })
  }
  useEffect(() => {
    if (pending && !busy && !dirty && !error && !conflict) start(pending)
  }, [pending, busy, dirty, error, conflict])
  function read() {
    if (!p) return
    void run('read', async () => {
      const result = await request<Project>(endpoint(p.id))
      receipt(undefined)
      if (dirty) compare(result)
      else accept(result, '已读取最新版本，请核对素材')
    })
  }
  const railOrigin = useRef<HTMLElement | null>(null)
  function rail() {
    if (!menu) railOrigin.current = document.activeElement as HTMLElement
    if (window.matchMedia('(max-width:73.99rem),(max-height:29.99rem)').matches) {
      expand(!menu)
      return
    }
    const el = shell.current!.querySelector('main')!
    if (el.querySelector('.region.moving')) return
    const parts = Array.from(el.children).filter((node) => node.tagName !== 'ASIDE')
    const before = parts[0]?.getBoundingClientRect().left ?? 0
    const selected = el.querySelector('[data-active=true]')
    const top = selected?.getBoundingClientRect().top
    flushSync(() => collapse(!small))
    parts.forEach((node) => node.getAnimations().forEach((a) => a.cancel()))
    if (
      selected &&
      top !== undefined &&
      top > el.getBoundingClientRect().top &&
      top < el.getBoundingClientRect().bottom
    )
      el.scrollTop += selected.getBoundingClientRect().top - top
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    if (!media.matches && document.body.dataset.keyboard !== 'true') {
      const css = getComputedStyle(el)
      const duration = durationMs(css, '--panel')
      const delta = before - (parts[0]?.getBoundingClientRect().left ?? 0)
      for (const part of parts) {
        const animation = part.animate(
          [{ transform: 'translateX(' + delta + 'px)' }, { transform: 'none' }],
          {
            duration,
            easing: css.getPropertyValue('--drawer'),
          },
        )
        const stop = () => animation.cancel()
        media.addEventListener('change', stop)
        animation.oncancel = animation.onfinish = () => media.removeEventListener('change', stop)
      }
    }
  }
  function edit(c: Change) {
    if (p && !locked) draft((old) => revise(p, old, c))
  }
  const actions = (
    <div className="row">
      <button className="primary" disabled={locked} onClick={() => start({ kind: 'create' })}>
        <Plus />
        新建项目
      </button>
      <button disabled={locked} onClick={() => start({ kind: 'open' })}>
        <FolderOpen />
        打开项目目录
      </button>
    </div>
  )
  const history = (
    <section className="history">
      <h2>最近与已有项目</h2>
      {failed ? (
        <p role="alert">
          无法读取项目列表 <button onClick={() => reload((n) => n + 1)}>重试</button>
        </p>
      ) : !recent ? (
        <p>正在读取…</p>
      ) : recent.length ? (
        recent.map((x) => (
          <button
            key={x.id}
            disabled={locked}
            onClick={() => start({ kind: 'recent', value: x.id })}
          >
            <Folder />
            <b>{x.name}</b>
            <code>{x.id}</code>
            <ChevronRight />
          </button>
        ))
      ) : (
        <p>还没有项目。可打开含 project.json 的旧项目目录。</p>
      )}
    </section>
  )
  const picker = {
    busy,
    picking: progress === '选择中…',
    onPick: (v: boolean) => status(v ? '选择中…' : ''),
  }
  const problem = error === 'check_create' ? '尚未确认是否创建，请重新读取目录。' : message
  const content = (
    <>
      {stage === 0 ? (
        p ? (
          <Configuration key={p.id} {...{ p, d, registry, edit }} busy={locked} go={() => go(1)} />
        ) : (
          <section className="welcome">
            <h1>项目与配置</h1>
            <p>选择训练目标，建立独立的项目工作目录。</p>
            {actions}
            {history}
            <div className="profiles">
              <small>训练类型</small>
              {tasks.map((t) => (
                <span key={t.id}>{t.name}</span>
              ))}
              <small>基模型</small>
              {models.map((m) => (
                <span key={m.id}>{m.name}</span>
              ))}
            </div>
          </section>
        )
      ) : stage === 6 && p ? (
        <Diagnostics
          summary={scanned}
          p={p}
          busy={locked}
          accept={project}
          locate={(n, item, key, reviewVersion) => {
            if (locked) return
            const view = views.current.get(p.id)!
            Object.assign(view, {
              selected: item?.id,
              anchor: undefined,
              filter: '全部',
              cropFilter: '',
              conflictKey: key,
              reviewVersion,
            })
            if (item) view.cameras?.delete(item.source_id)
            go(n)
          }}
          exclude={(ids, comparison) =>
            run('read', async () => {
              try {
                const next = await request<Project>(
                  endpoint(p.id),
                  {
                    version: p.version,
                    comparison,
                    items: ids.map((id) => ({ id, excluded: true })),
                  },
                  'PATCH',
                )
                project(next)
                tell('已排除 ' + ids.length + ' 项，磁盘原图不变')
              } catch (e) {
                if (e instanceof Problem && e.message === 'invalid_origin') throw e
                project(await request<Project>(endpoint(p.id)))
                tell(
                  e instanceof Problem && e.message === 'stale_version'
                    ? '项目已更新，请重新核对并勾选'
                    : e instanceof Problem && ['stale_source', 'stale_crop'].includes(e.message)
                      ? '对比素材已变化，未排除任何项，请重新核对并勾选'
                      : '排除结果未确认，请核对最新素材后重选',
                  'exclude',
                  true,
                )
              }
            })
          }
        />
      ) : stage === 5 && p ? (
        <Training view={views.current.get(p.id)!} {...{ p, models, go }} t={training} />
      ) : labeling && p ? (
        <Labels
          p={p}
          summarize={summarize}
          accept={project}
          view={views.current.get(p.id)!}
          gate={gate}
          status={(message, pending) => {
            cropState(message)
            setLabelBusy(pending)
          }}
          tell={tell}
          go={go}
          review={stage === 4}
          word={word}
        />
      ) : framing && p ? (
        <Framing
          p={p}
          view={views.current.get(p.id)!}
          gate={gate}
          accept={project}
          status={cropState}
          back={() => go(1)}
          tell={tell}
        />
      ) : stage === 2 && p ? (
        <section className="empty">
          <h1>画布多选区裁切</h1>
          <button onClick={() => go(1)}>先导入素材</button>
        </section>
      ) : stage === 1 && p ? (
        <>
          {report && (
            <div className="result">
              {report.added ? '新增 ' + report.added + ' 张' : '没有新增素材，已保留原有设置'}，已有{' '}
              {report.duplicates} 张
              {report.warnings.length > 0 && (
                <details>
                  <summary>查看提醒</summary>
                  {report.warnings.includes('deep')
                    ? '目录超过两层，部件仍已保留'
                    : '请核对源图目录'}
                </details>
              )}
            </div>
          )}
          <Materials
            key={p.id}
            health={() => go(6)}
            p={p}
            d={d}
            view={views.current.get(p.id)!}
            word={word}
            busy={locked}
            edit={edit}
            start={(value) => start({ kind: 'import', value })}
          />
        </>
      ) : (
        <section className="empty">
          <Clock3 size={36} />
          <h1>{stages[stage][0]}</h1>
          <p>{stages[stage][2]}</p>
          <b>先打开或新建项目</b>
          <button onClick={() => go(stage <= 2 ? 0 : last.current)}>
            返回{stages[stage <= 2 ? 0 : last.current][0]}
          </button>
        </section>
      )}
    </>
  )
  const workspace = (
    <div
      ref={shell}
      data-single={single ? 'on' : 'off'}
      className={
        'shell' +
        (small ? ' compact' : '') +
        (menu ? ' expanded' : '') +
        (stage === 1 && p?.items.length && !conflict ? ' inspect' : '')
      }
    >
      <button className="skip" onClick={() => shell.current?.querySelector('main')?.focus()}>
        跳至主区
      </button>
      <header className="top">
        <strong>
          <Layers3 />
          LoRA Studio
        </strong>
        <button className="mobile" onClick={rail}>
          <Menu />
          步骤
        </button>
        <button className="switch" disabled={locked} onClick={() => start({ kind: 'switch' })}>
          <Folder />
          <span>{p?.name || '切换项目'}</span>
          <ChevronDown />
        </button>
        {p && (
          <span className="context">
            {task?.name}　/　{model?.name}
          </span>
        )}
        {training.running && training.run && (
          <button
            className="quiet"
            disabled={busy}
            onClick={() => {
              go(5)
              training.select(1)
            }}
          >
            {mode(training.run.dry_run)} · {training.run.step} 步
          </button>
        )}
        <Shortcuts
          stage={stage}
          go={(n) => {
            if (!locked) go(n, true)
          }}
          enabled={single}
          toggle={setSingle}
        />
        <HardwareButton p={p} model={model} t={training} />
        <small className={unsaved || conflict || cropStatus ? 'warn' : 'ok'}>
          {cropStatus ||
            progress ||
            (conflict
              ? '待核对'
              : training.changed
                ? '训练草稿未保存'
                : unsaved
                  ? '未保存'
                  : p
                    ? '已保存'
                    : '本地服务已连接')}
        </small>
      </header>
      <nav aria-label="工作流程">
        <div className="row">
          <button className="quiet" aria-label="切换阶段栏" onClick={rail}>
            <PanelLeft />
          </button>
          <b>工作流程</b>
        </div>
        {stages.map(([name, Icon, desc], i) => {
          const done = i === 0 ? !!p : i === 1 ? !!count : i === 2 && ready > 0 && !waiting
          const state =
            i === 0
              ? p
                ? '已打开'
                : '待打开'
              : i === 1
                ? count
                  ? count + ' 项参与'
                  : '待导入'
                : i === 2
                  ? waiting
                    ? waiting + ' 张待确认'
                    : ready
                      ? ready + ' 选区'
                      : '待导入'
                  : i < 5
                    ? ready
                      ? labels
                        ? i === 3
                          ? labels.conflicts + ' 个冲突'
                          : labels.missing + ' 框待补'
                        : '待核对'
                      : '待裁切'
                    : training.running
                      ? '运行中'
                      : p
                        ? training.snapshot?.version !== p.version || training.offline
                          ? '待核对'
                          : training.run?.status === 'stopped' &&
                              training.run.checkpoints.some((c) => c.resumable)
                            ? '可载入断点'
                            : '需预检'
                        : '待打开'
          return (
            <button
              key={name}
              aria-current={stage === i ? 'step' : undefined}
              aria-label={name + ' ' + state}
              title={name + ' · ' + state + ' · ' + desc}
              disabled={busy || !!training.busy}
              onClick={() => go(i)}
            >
              <div className="station">
                <Icon />
                <em>0{i + 1}</em>
              </div>
              <span>
                <b>{name}</b>
                <small>{state}</small>
              </span>
              {done ? <Check className="ok" /> : i > 4 ? <Clock3 /> : null}
            </button>
          )
        })}
        {p && (
          <button
            className="health-link"
            title="数据集体检"
            aria-label="数据集体检"
            aria-current={stage === 6 ? 'page' : undefined}
            disabled={locked || (labeling && labelBusy)}
            onClick={() => go(6)}
          >
            <div className="station">
              <Activity />
            </div>
            <span>
              <b>数据集体检</b>
              <small>{issues ? issues + ' 个错误' : '画质、重复与标注'}</small>
            </span>
          </button>
        )}
      </nav>
      <main
        className={framing ? 'framing-main' : labeling ? 'labels-main' : undefined}
        tabIndex={-1}
        key={(p?.id || '') + stage}
      >
        {!modal && !pending && message && <p role="alert">{message}</p>}
        {conflict ? (
          <div className="config">
            <h1>
              {conflict === 'unknown'
                ? '尚未确认是否保存'
                : conflict === 'lost'
                  ? '项目不可读'
                  : '项目已在别处更新，你的修改还没保存'}
            </h1>
            {latest ? (
              <Review
                latest={latest}
                d={d}
                done={(choices) => {
                  project(latest)
                  draft(choices)
                  compare(undefined)
                  block(undefined)
                  tell('已切换至最新版本')
                }}
              />
            ) : (
              <>
                {changes.map((c) => (
                  <p key={[c.scope, c.id, c.field].join('/')}>
                    {c.label}　{describe(c.value)}
                  </p>
                ))}
                <button disabled={busy} onClick={read}>
                  读取最新版本
                </button>
                {conflict === 'lost' && (
                  <button
                    onClick={() => {
                      draft({})
                      block(undefined)
                      project(undefined)
                      go(0)
                      close()
                    }}
                  >
                    舍弃修改并返回项目列表
                  </button>
                )}
              </>
            )}
          </div>
        ) : (
          content
        )}
      </main>
      <footer className="bar" role="status">
        {conflict ? (
          '等待核对最新版本'
        ) : dirty ? (
          <>
            <strong className="warn">{changes.length} 处未保存</strong>
            {invalid && <small>请检查项目名称和触发词</small>}
            <button disabled={locked} onClick={() => draft({})}>
              放弃更改
            </button>
            <button className="primary" disabled={locked || invalid} onClick={() => save()}>
              {progress === '保存中…' ? progress : '保存更改'}
            </button>
          </>
        ) : stage === 5 && p ? (
          <div id="training-actions" />
        ) : labeling ? (
          <div id="label-actions" />
        ) : framing ? (
          <>
            <span>
              已就绪 {ready} 个选区 · {waiting} 张待确认
            </span>
            <button onClick={() => go(1)}>回素材核对</button>
            {!!waiting && (
              <button className="primary" onClick={() => gate.current?.pendingFrame?.()}>
                还有 {waiting} 张待确认
              </button>
            )}
            <button className={waiting ? '' : 'primary'} onClick={() => go(3)}>
              去准备打标
            </button>
          </>
        ) : p ? (
          <>
            <Check />
            素材已保存 · {count} 项参与
            {training.changed && (
              <button
                onClick={() => {
                  go(5)
                  training.select(0)
                }}
              >
                去训练预检
              </button>
            )}
            {stage === 1 && p.items.length > 0 && (
              <>
                {!!issues && (
                  <button className="primary" disabled={locked} onClick={() => go(6)}>
                    查看首个错误 · {issues}
                  </button>
                )}
                <button className={issues ? '' : 'primary'} disabled={locked} onClick={() => go(2)}>
                  去裁切
                  <ArrowRight />
                </button>
              </>
            )}
          </>
        ) : (
          <>本机工作台</>
        )}
        <div className="stack">
          {notes.map((note) => (
            <Toast key={note.id} note={note} dismiss={dismiss} />
          ))}
        </div>
      </footer>
      {leaveTraining && (
        <ExitTraining t={training} confirm={finishExit} close={() => askExit(false)} />
      )}
      {discardTraining && (
        <Dialog title="还有训练参数未提交" close={() => askSwitch(false)}>
          <footer>
            <button data-first onClick={() => askSwitch(false)}>
              留在工作台
            </button>
            <button
              onClick={() => {
                training.reset()
                askSwitch(false)
                if (gate.current) gate.current.leave(() => display({ kind: 'switch' }))
                else if (dirty) guard({ kind: 'switch' })
                else display({ kind: 'switch' })
              }}
            >
              放弃参数并切换
            </button>
          </footer>
        </Dialog>
      )}
      {exitPrompt && (
        <Dialog title="还有未保存的内容" close={() => promptExit(false)}>
          <footer>
            <button onClick={() => promptExit(false)}>留在这里</button>
            <button onClick={exit}>放弃并退出</button>
          </footer>
        </Dialog>
      )}
      {pending && (
        <Dialog title="还有未保存的更改" busy={busy} close={close}>
          <div className="body">
            继续前请处理 {changes.length} 处修改。{invalid && '请先修正输入。'}
            <div role="alert">{message}</div>
          </div>
          <footer>
            <button disabled={busy} onClick={close}>
              留在此处
            </button>
            <button
              disabled={busy}
              onClick={() => {
                alert('')
                draft({})
              }}
            >
              放弃更改
            </button>
            <button className="primary" disabled={busy || invalid} onClick={() => save(pending)}>
              {busy ? '保存中…' : '保存并继续'}
            </button>
          </footer>
        </Dialog>
      )}
      {modal?.kind === 'switch' && (
        <Dialog title="切换项目" close={close}>
          <div className="body">
            {actions}
            {history}
          </div>
        </Dialog>
      )}
      {modal?.kind === 'create' && (
        <Wizard
          registry={registry}
          {...picker}
          submit={create}
          close={close}
          open={open}
          error={problem}
          exists={error === 'project_exists'}
          unknown={error === 'check_create' || progress === '重新读取'}
          dirty={touch}
        />
      )}
      {(modal?.kind === 'import' || modal?.kind === 'open') && (
        <Dialog
          title={modal.kind === 'open' ? '打开项目目录' : '选择源图目录'}
          busy={busy}
          close={close}
        >
          <div className="body">
            <Directory
              {...picker}
              label={modal.kind === 'open' ? '项目目录' : '源图目录'}
              value={path}
              set={(v) => {
                set(v)
                alert('')
              }}
            />
            <p>
              {modal.kind === 'open'
                ? '选择含 project.json 的目录。'
                : '增量合并到当前项目，保留手动修改，原图不变。支持 PNG、JPEG、WebP、BMP、TIFF。'}
            </p>
            <div role="alert">{problem || (path && !absolute(path) && '请填写绝对路径')}</div>
          </div>
          <footer>
            <button disabled={busy} onClick={close}>
              取消
            </button>
            <button
              className="primary"
              disabled={busy || !absolute(path)}
              onClick={() => (modal.kind === 'open' ? open(path) : ingest())}
            >
              {busy ? progress : modal.kind === 'open' ? '打开项目' : '导入到「' + p?.name + '」'}
              <ArrowRight />
            </button>
          </footer>
        </Dialog>
      )}
    </div>
  )
  return <HardwareContext.Provider value={hardware}>{workspace}</HardwareContext.Provider>
}
