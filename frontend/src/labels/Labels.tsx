import { editsFor, type Revision } from './Bulk'
import { Reconcile } from './Reconcile'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { Settings2, ArrowRight } from 'lucide-react'
import { type Project, endpoint, request, Problem } from '../projects'
import type { View } from '../Materials'
import type { Gate } from '../framing/Framing'
import { Dialog } from '../common'
import {
  active,
  jobNotice,
  catalog,
  complete,
  required,
  destination,
  reason,
  type State,
  type Edit,
  type Settings,
  type Slot,
  type Scope,
  type Plan,
  type Row,
  type Message,
  type Form,
} from './model'
import { Library } from './Library'
import { Review } from './Review'
import { Batch, Confirmation } from './Batch'
import { EndpointDialog } from './EndpointDialog'
import { usePreview } from './usePreview'
import './labels.css'

type Props = {
  summarize?: (data: { id: string; version: string; missing: number; conflicts: number }) => void
  p: Project
  accept: (p: Project) => void
  gate: RefObject<Gate | null>
  view: View
  review: boolean
  word: string
  status: (s: string, busy: boolean) => void
  go: (step: number) => void
  tell: (note: string, kind?: string, warning?: boolean) => void
}

export function Labels(props: Props) {
  const { p, accept } = props
  const path = endpoint(p.id) + '/labels'
  const [state, set] = useState<State>(),
    [error, fail] = useState(''),
    [attempt, retry] = useState(0)
  useEffect(() => {
    let valid = true
    fail('')
    request<State>(path)
      .then((s) => {
        if (valid) {
          const { selected, reviewVersion, conflictKey } = props.view
          if (
            (reviewVersion &&
              !s.rows.some((r) => r.item_id === selected && r.crop_version === reviewVersion)) ||
            (conflictKey && !s.conflicts.some((c) => c.key === conflictKey))
          ) {
            fail('体检目标已变化，请返回体检重新核对。')
            return
          }
          set(s)
          accept(s.project)
        }
      })
      .catch((e) => {
        if (valid) fail(reason(e))
      })
    return () => {
      valid = false
    }
  }, [path, attempt, accept])
  if (!state)
    return (
      <section className="empty">
        {error ? (
          <>
            <p role="alert">{error}</p>
            <button onClick={() => retry((x) => x + 1)}>重新读取</button>
            {(props.view.reviewVersion || props.view.conflictKey) && (
              <button onClick={() => props.go(6)}>返回体检</button>
            )}
          </>
        ) : (
          '正在核对裁切和任务…'
        )}
      </section>
    )
  return <Workspace {...props} initial={state} path={path} />
}

function Workspace({
  initial,
  summarize,
  path,
  accept,
  gate,
  view,
  review,
  word,
  status,
  go,
  tell,
}: Props & { initial: State; path: string }) {
  const [state, set] = useState(initial)
  const [open, toggle] = useState(false)
  const [retryBatch, offer] = useState<{ plan: Revision; skips: number; version: string }>()
  const [revision, record] = useState<Revision>()
  const [messageSaved, saved] = useState('')
  const [receipt, report] = useState('')
  const [latest, compare] = useState<State>()
  const [selected, select] = useState(
    initial.rows.find((r) => r.item_id === view.selected) ??
      initial.rows.find((r) => !complete(r, initial.settings)) ??
      initial.rows[0],
  )
  const [area, focus] = useState(selected?.group)
  const [slot, pick] = useState<Slot>(
    () =>
      (view.reviewVersion &&
        selected &&
        required(initial.settings).find((s) => !selected.texts[s]?.trim() || selected.errors[s])) ||
      (initial.settings.mode === '混合' ? '中' : initial.settings.mode),
  )
  const [settingsDraft, update] = useState<Settings>()
  const [drafts, write] = useState<Record<string, Edit>>({})
  const [history, remember] = useState<Record<string, string>>({})
  const [tested, setTested] = useState('')
  const [modal, show] = useState(false),
    [plan, confirm] = useState<Plan>()
  const [busy, wait] = useState(''),
    [error, fail] = useState(''),
    [stale, block] = useState(false),
    [ime, compose] = useState(false)
  const [exit, requestExit] = useState<() => void>()
  const [stopping, stopForExit] = useState(false)
  const [leave, ask] = useState<() => void>()
  const liveDrafts = useRef(drafts)
  useLayoutEffect(() => {
    liveDrafts.current = drafts
  }, [drafts])
  const lock = useRef(false),
    alive = useRef(true)
  const { project, rows, job, endpoint: ep } = state
  const names = useMemo(() => catalog(project), [project])
  const settings = settingsDraft ?? state.settings
  const row = rows.find((x) => x.crop_id === selected?.crop_id) ?? rows[0]
  const group = review ? row?.group : settings.groups[area] ? area : row?.group
  const current = drafts[row?.crop_id],
    key = row?.crop_id + '/' + row?.crop_version + '/' + slot
  const count = Object.keys(drafts).length
  const dirty = !!settingsDraft || count > 0
  const running = active(job),
    locked = !!busy || running || stale
  const version = project.version
  const missing = rows.filter((r) => !complete(r, state.settings)).length
  const ready =
    !Object.values(state.skipped).some((code) => code !== 'excluded') &&
    !dirty &&
    !locked &&
    !missing &&
    !state.conflicts.length &&
    !rows.some((r) => r.review.length || r.blocked)
  useEffect(
    () => summarize?.({ id: project.id, version, missing, conflicts: state.conflicts.length }),
    [summarize, project.id, version, missing, state.conflicts.length],
  )
  const preview = usePreview<{ state: State; messages: Message[] }>(
    path + '/preview',
    row && !stale && !running
      ? { version, settings: settingsDraft, edit: current, crop_id: row.crop_id, slot }
      : null,
    ime,
  )
  const mismatch =
    preview.data &&
    row &&
    !preview.data.state.rows.some(
      (x) => x.crop_id === row.crop_id && x.crop_version === row.crop_version,
    )
  const conflict = mismatch || preview.error?.startsWith('stale_')
  const footer = document.getElementById('label-actions')
  const target = destination(ep?.base_url ?? '')
  const skipped = Object.entries(state.skipped)
  useLayoutEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  useLayoutEffect(() => {
    status(busy || (stale ? '待核对' : dirty ? '未保存' : running ? '任务进行中' : ''), !!busy)
    gate.current = {
      closeActive: running ? (fn) => requestExit(() => fn) : undefined,
      pending: () => dirty || !!busy || running || modal || open,
      flush: () => {
        if (dirty && !locked && !latest && !open) save()
      },
      leave: (fn) => {
        if (lock.current || open || modal || plan || latest) {
          tell('请先完成当前操作')
          return
        }
        if (running) {
          tell('请先取消任务或等待任务完成')
          return
        }
        if (dirty) ask(() => fn)
        else fn()
      },
    }
    return () => {
      gate.current = null
    }
  })
  function choose(g: string, id?: string) {
    focus(g)
    const x = rows.find((r) => r.group === g && r.crop_id === id) ?? rows.find((r) => r.group === g)
    if (x) {
      select(x)
      view.selected = x.item_id
    }
  }
  function apply(s: State) {
    if (!alive.current) return
    set(s)
    accept(s.project)
  }
  // Serialize reads with writes, including cancellation. A dropped start reply requires reconciliation.
  async function run(label: string, fn: () => Promise<void>) {
    if (lock.current) return '操作进行中'
    lock.current = true
    wait(label)
    fail('')
    try {
      await fn()
      return ''
    } catch (e) {
      const message = reason(e)
      confirm(undefined)
      fail(message)
      if (
        !(e instanceof Problem) ||
        ['stale_version', 'stale_crop', 'stale_plan', 'job_active'].includes(e.message)
      )
        block(true)
      return message
    } finally {
      lock.current = false
      wait('')
    }
  }
  async function reload() {
    await run('正在核对任务', async () => {
      const latest = await request<State>(path)
      apply(latest)
      clear()
      block(false)
      remember({})
      setTested('')
    })
  }
  // Both polling and cancellation can return another window's newer project.
  // Keep the original version for reconciliation if any draft would be rebased.
  function receiveJob(next: State) {
    const changed = next.rows.some((r, i) => {
      const old = rows[i]
      return (
        !old ||
        r.crop_id !== old.crop_id ||
        r.crop_version !== old.crop_version ||
        r.group !== old.group ||
        r.prefix !== old.prefix ||
        Object.keys(liveDrafts.current[r.crop_id]?.texts ?? {}).some(
          (k) => r.texts[k as Slot] !== old.texts[k as Slot],
        )
      )
    })
    if (
      next.job?.id !== job?.id ||
      next.rows.length !== rows.length ||
      changed ||
      JSON.stringify(next.settings) !== JSON.stringify(state.settings)
    ) {
      block(true)
      fail('项目或任务已变化，请核对最新版本')
      return
    }
    apply(next)
    if (next.job && !active(next.job)) {
      const notice = jobNotice(next.job, next.pending)
      tell(notice.message, 'project', notice.warning)
    }
  }
  useEffect(() => {
    if (!running || busy || stale) return
    const timer = setTimeout(
      () => void run('同步中', async () => receiveJob(await request<State>(path))),
      650,
    )
    return () => clearTimeout(timer)
  }, [running, busy, stale, state])
  function clear() {
    write({})
    report('')
    offer(undefined)
    update(undefined)
    fail('')
  }
  function edit(text: string) {
    saved('')
    offer(undefined)
    report('')
    const { crop_id, crop_version } = row
    const texts = { ...current?.texts, [slot]: text }
    if (text === (row.texts[slot] ?? '')) delete texts[slot]
    const next = { ...drafts }
    if (Object.keys(texts).length) next[crop_id] = { crop_id, crop_version, texts }
    else delete next[crop_id]
    write(next)
  }
  async function save(next?: Row) {
    if (locked || ime || conflict || lock.current) return false
    if (!settingsDraft && !current) {
      if (next) choose(next.group, next.crop_id)
      else tell(count ? '请选择未保存的选区' : '已到当前列表末尾')
      return true
    }
    report('')
    offer(undefined)
    const message = current
      ? '已保存 ' +
        names.group(row.group) +
        ' · 框 ' +
        names.frame(row) +
        ' · ' +
        Object.keys(current.texts).join('、') +
        '档'
      : '已保存项目设置'
    saved('')
    const failure = await run('保存中…', async () => {
      const result = await request<State>(path + '/save', {
        version,
        settings: settingsDraft,
        edit: current,
      })
      apply(result)
      update(undefined)
      if (current) {
        const copy = { ...drafts }
        delete copy[row.crop_id]
        write(copy)
        const before = { ...history }
        for (const k of Object.keys(current.texts) as Slot[])
          before[row.crop_id + '/' + row.crop_version + '/' + k] = row.texts[k] ?? ''
        remember(before)
      }
      if (review) saved(message)
      else tell('已保存')
      if (next) {
        const target = result.rows.find(
          (x) => x.crop_id === next.crop_id && x.crop_version === next.crop_version,
        )
        if (target) {
          choose(target.group, target.crop_id)
        } else saved(message + '，下一项已变化，请核对列表')
      }
    })
    return !failure
  }
  function batch(plan: Revision, skips: number) {
    if (locked || lock.current || settingsDraft || !plan.changes.length) return
    const edits = editsFor(plan)
    const matches = (result: State) => {
      const rows = new Map(result.rows.map((x) => [x.crop_id, x]))
      return (
        result.project.id === project.id &&
        edits.every((edit) => {
          const row = rows.get(edit.crop_id)
          return (
            row?.crop_version === edit.crop_version &&
            row.texts[plan.slot] === edit.texts[plan.slot]
          )
        })
      )
    }
    report('')
    offer(undefined)
    void run('正在保存批量修改…', async () => {
      let result: State
      try {
        result = await request<State>(path + '/save', { version, edits })
        if (!matches(result)) throw Error()
      } catch (e) {
        const rejected =
          e instanceof Problem &&
          ['invalid_caption', 'invalid_input', 'conflict'].includes(e.message)
        const retained = { ...drafts }
        for (const edit of edits) retained[edit.crop_id] = edit
        write(retained)
        report(
          (rejected ? '失败 ' : '未确认 ') +
            edits.length +
            ' 框 · 跳过 ' +
            skips +
            ' 框 · 已保留草稿',
        )
        if (rejected) offer({ plan, skips, version })
        else {
          block(true)
          const fresh = await request<State>(path)
          if (matches(fresh) && !count) {
            apply(fresh)
            write({})
            block(false)
            report('已核对 ' + edits.length + ' 框正文一致 · 跳过 ' + skips + ' 框')
            remember({})
            record(undefined)
            return
          }
          compare(fresh)
        }
        throw e
      }
      apply(result)
      const remaining = { ...drafts }
      for (const edit of edits) delete remaining[edit.crop_id]
      write(remaining)
      remember({})
      record(plan)
      report('已改 ' + edits.length + ' 框 · 跳过 ' + skips + ' 框 · 失败 0 · 未确认 0')
    })
  }
  function configure(form: Form, tested: string) {
    return run('保存端点…', async () => {
      apply(await request<State>(path + '/save', { version, endpoint: form }))
      setTested(tested)
      tell('端点配置已保存')
    })
  }
  const planTrigger = useRef<HTMLElement | null>(null)
  useLayoutEffect(() => {
    if (!busy && !plan && planTrigger.current) {
      planTrigger.current.focus()
      planTrigger.current = null
    }
  }, [busy, plan])
  function prepare(
    scope: Scope,
    overwrite = false,
    subset?: { group: string; crop_ids: string[]; slot: Slot },
  ) {
    if (locked || conflict) return
    if (dirty) {
      fail('请先保存或放弃所有草稿，再核对发送范围。')
      return
    }
    if (!ep) {
      show(true)
      return
    }
    planTrigger.current = subset
      ? document.querySelector<HTMLElement>('.bulk-open')
      : document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null
    void run('核对范围…', async () => {
      const result = await request<Plan>(path + '/plan', {
        version,
        scope,
        ...(scope === 'group' || scope === 'terms' ? { group } : {}),
        ...(scope === 'crop' ? { crop_id: row.crop_id, slot } : {}),
        ...subset,
        overwrite,
      })
      const known = new Map(rows.map((x) => [x.crop_id, x]))
      if (
        result.targets.some((t) => {
          const r = known.get(t.crop_id)
          return (
            (subset &&
              (!subset.crop_ids.includes(t.crop_id) ||
                subset.group !== t.group ||
                subset.slot !== t.slot ||
                (!overwrite && t.overwrite))) ||
            !r ||
            r.crop_version !== t.crop_version ||
            r.group !== t.group
          )
        })
      )
        throw new Problem('stale_crop')
      if (!result.targets.length) fail('没有符合条件的选区，请调整范围或档位。')
      else confirm(result)
    })
  }
  function start() {
    if (!plan || locked || dirty) return
    void run('正在提交…', async () => {
      apply(await request<State>(path + '/start', { version, token: plan.token }))
      confirm(undefined)
    })
  }
  useEffect(() => {
    if (!exit || !stopping || busy) return
    if (stale) {
      stopForExit(false)
      requestExit(undefined)
      return
    }
    if (!running) {
      stopForExit(false)
      requestExit(undefined)
      exit()
    }
  }, [exit, stopping, busy, stale, running])
  function cancel() {
    void run('正在停止派发', async () =>
      receiveJob(await request<State>(path + '/cancel', { job_id: job?.id })),
    )
  }
  const undo = current?.texts[slot] !== undefined ? (row.texts[slot] ?? '') : history[key]
  const disabled = locked || dirty
  return (
    <>
      <header className="labels-head">
        <h1>{review ? '正式打标审阅' : '词库与打标准备'}</h1>
        <button aria-label="配置视觉端点" disabled={locked} onClick={() => show(true)}>
          <Settings2 />
          {ep
            ? ep.backend === 'blip'
              ? '本机 BLIP'
              : (target?.local ? '本机' : '外部') + ' · ' + target?.host + ' · ' + ep.model
            : '未配置 · 配置视觉端点'}
        </button>
        {ep && <small>{tested || '可测试连接'}</small>}
        <small>
          {dirty ? '草稿 · ' : ''}
          {preview.data
            ? preview.data.state.conflicts.length + ' 个冲突'
            : running
              ? '任务进行中'
              : row
                ? '核对中…'
                : ''}
        </small>
        {retryBatch && retryBatch.version === version && !settingsDraft && (
          <button disabled={locked} onClick={() => batch(retryBatch.plan, retryBatch.skips)}>
            仅重试失败的 {retryBatch.plan.changes.length} 框
          </button>
        )}
        {receipt && <small role="status">{receipt}</small>}
        {!review && group && <b>{names.group(group)}</b>}
        {!review && !!preview.data?.state.conflicts.length && (
          <button
            onClick={() => {
              const target = document.querySelector<HTMLDetailsElement>('.disputed details')
              if (target) {
                target.open = true
                target.querySelector('summary')?.focus()
              }
            }}
          >
            定位 {preview.data.state.conflicts.length} 个冲突
          </button>
        )}
        {skipped.length > 0 && (
          <details>
            <summary>跳过 {skipped.length} 项</summary>
            {skipped.map(([id, code]) => (
              <p key={id}>
                {project.items.find((x) => x.id === id)?.filename} · {reason(code)}
              </p>
            ))}
            <button onClick={() => go(2)}>回裁切</button>
          </details>
        )}
      </header>
      {(error || preview.error || mismatch || stale || job?.status === 'stopping') && (
        <div className="label-alert" role="alert">
          {error ||
            (mismatch
              ? '裁切已变化，请重新核对'
              : preview.error
                ? '预览未更新 · ' + reason(preview.error)
                : '')}
          {job?.status === 'stopping' && '正在停止派发，已发送请求可能完成并计费。'}
          {stale || conflict ? (
            <>
              <span>请核对最新版本。{dirty && '重新读取会放弃草稿，请先复制需要保留的内容。'}</span>
              {dirty && (
                <button
                  disabled={!!busy}
                  onClick={() => run('读取中…', async () => compare(await request<State>(path)))}
                >
                  读取最新并核对草稿
                </button>
              )}
              <button disabled={!!busy} onClick={reload}>
                {dirty ? '放弃草稿并重新读取' : '重新读取'}
              </button>
            </>
          ) : preview.error ? (
            <button onClick={preview.retry}>重试预览</button>
          ) : (
            error && <button onClick={() => fail('')}>知道了</button>
          )}
        </div>
      )}
      {row ? (
        <div
          className="labels-grid"
          inert={!!busy && busy !== '同步中'}
          onCompositionStart={() => compose(true)}
          onCompositionEnd={() => compose(false)}
        >
          {review ? (
            <Review
              messageSaved={messageSaved}
              {...{ ready, revision, batch, open, toggle }}
              settingsDirty={!!settingsDraft}
              focusEditor={!!view.reviewVersion}
              {...{
                state,
                row,
                settings,
                names,
                drafts,
                slot,
                pick,
                update,
                edit,
                save,
                locked,
                dirty,
              }}
              preview={
                preview.data?.state.rows.find(
                  (x) => x.crop_id === row.crop_id && x.crop_version === row.crop_version,
                ) ?? (!current && !settingsDraft ? row : undefined)
              }
              choose={(x) => choose(x.group, x.crop_id)}
              undo={undo === undefined ? undefined : () => edit(undo)}
              frame={() => {
                view.selected = row.item_id
                view.cropFilter = ''
                go(2)
              }}
              plan={prepare}
            />
          ) : (
            <Library
              conflictKey={view.conflictKey}
              {...{ state, settings, row, group, word, names, update, choose, slot, pick }}
              locked={disabled}
              preview={mismatch ? undefined : preview.data}
              extract={() => prepare('terms')}
            />
          )}
        </div>
      ) : (
        <section className="empty">
          <h2>还没有可用的裁切图</h2>
          <button onClick={() => go(2)}>去确认裁切</button>
        </section>
      )}
      {footer &&
        createPortal(
          <>
            {job && (
              <Batch
                state={state}
                names={names}
                busy={!!busy}
                cancel={cancel}
                plan={prepare}
                locate={(x) => choose(x.group, x.crop_id)}
              />
            )}
            {dirty && (
              <>
                <span className="warn">{count ? count + ' 框未保存' : '准备设置未保存'}</span>
                {count > 0 && (
                  <button
                    disabled={!!busy}
                    onClick={() => {
                      const x = rows.find((r) => drafts[r.crop_id])
                      if (x) choose(x.group, x.crop_id)
                    }}
                  >
                    定位草稿
                  </button>
                )}
                <button disabled={!!busy} onClick={clear}>
                  放弃更改
                </button>
              </>
            )}
            {!review && row && (
              <button
                className={dirty ? 'primary' : ''}
                disabled={!dirty || locked}
                onClick={() => save()}
              >
                保存准备设置
              </button>
            )}
            {review && !running && row && (
              <button className={ready ? 'primary' : ''} onClick={() => go(5)}>
                去训练预检
                <ArrowRight />
              </button>
            )}
            {!running && row && (
              <button
                className={!review && !dirty && !state.conflicts.length ? 'primary' : ''}
                onClick={() => go(review ? 3 : 4)}
              >
                {review ? '返回词库' : '去正式打标'}
                <ArrowRight />
              </button>
            )}
          </>,
          footer,
        )}
      {latest && (
        <Reconcile
          base={state}
          latest={latest}
          drafts={drafts}
          settings={settingsDraft}
          close={() => compare(undefined)}
          accept={(edits, settings) => {
            apply(latest)
            compare(undefined)
            write(edits)
            offer(undefined)
            report('')
            update(settings)
            block(false)
            remember({})
            setTested('')
            fail('')
          }}
        />
      )}
      {modal && (
        <EndpointDialog state={state} path={path} close={() => show(false)} save={configure} />
      )}
      {plan && (
        <Confirmation
          state={state}
          names={names}
          plan={plan}
          close={() => confirm(undefined)}
          start={start}
          busy={!!busy}
        />
      )}
      {exit && job && (
        <Dialog title="打标任务尚未结束" busy={stopping} close={() => requestExit(undefined)}>
          <div className="body">
            <p>
              还在处理{' '}
              {job.entries.filter((e) => e.status === 'running' || e.status === 'queued').length}{' '}
              项。已发送的请求无法收回，可能完成并计费。
            </p>
            {dirty && <p>退出将放弃未保存的修改。</p>}
          </div>
          <footer>
            <button data-first disabled={stopping} onClick={() => requestExit(undefined)}>
              留在工作台
            </button>
            <button
              disabled={stopping || !!busy || stale}
              onClick={() => {
                stopForExit(true)
                if (job.status === 'running') cancel()
              }}
            >
              {stopping ? '正在停止…' : dirty ? '放弃修改并停止派发后退出' : '停止派发后退出'}
            </button>
          </footer>
        </Dialog>
      )}
      {leave && (
        <Dialog title="还有未保存的修改" close={() => ask(undefined)}>
          <footer>
            <button data-first onClick={() => ask(undefined)}>
              继续编辑
            </button>
            <button
              onClick={() => {
                ask(undefined)
                clear()
                leave()
              }}
            >
              放弃修改并离开
            </button>
          </footer>
        </Dialog>
      )}
    </>
  )
}
