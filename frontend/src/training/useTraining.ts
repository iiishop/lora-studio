import { useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from 'react'
import { endpoint, Problem, request, type Profile, type Project } from '../projects'
import {
  active,
  type PackageResult,
  type Params,
  type Report,
  type Resume,
  type Run,
  type Snapshot,
} from './model'

export type TrainingState = ReturnType<typeof useTraining>
export function useTraining(
  p: Project | undefined,
  visible: boolean,
  accept: (next: Project) => void,
  model?: Profile,
) {
  const [snapshot, set] = useState<Snapshot>()
  const [draft, write] = useState<Params>({})
  const [undo, remember] = useState<Params>()
  const [simulation, simulate] = useState(false)
  const canTrain = model?.capabilities?.train ?? model?.status === 'executable'
  const canDry = !!snapshot?.dry_run_available && (model?.capabilities?.dry_run ?? canTrain)
  const dry = canDry && (!canTrain || simulation)
  const [bundle, display] = useState<PackageResult>()
  const [resume, from] = useState<Resume>()
  const [report, check] = useState<Report>()
  const [ack, agree] = useState(false)
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const [offline, disconnect] = useState(false)
  const [stale, block] = useState(false)
  const [tab, select] = useState(0)
  const lock = useRef(false),
    serial = useRef(0),
    reading = useRef(false)
  const path = endpoint(p?.id ?? ''),
    url = path + '/training'
  const run = snapshot?.runs[0]
  const running = active(run)
  const changed = Object.keys(draft).length > 0 || !!resume
  const values = { ...snapshot?.params, ...draft }
  function invalidate() {
    display(undefined)
    check(undefined)
    agree(false)
  }
  function reset() {
    remember(undefined)
    write({})
    from(undefined)
    simulate(false)
    invalidate()
  }
  function edit(patch: Params) {
    // Later edits win. Undo can still restore the other recommended fields.
    remember((old) => {
      if (!old) return
      const rest = Object.entries(old).filter(([k]) => !Object.hasOwn(patch, k))
      return rest.length ? Object.fromEntries(rest) : undefined
    })
    invalidate()
    write((old) => {
      const next = { ...old, ...patch }
      if (!resume)
        for (const k of Object.keys(next))
          if (String(next[k]) === String(snapshot?.params[k])) delete next[k]
      return next
    })
  }
  function applyRecommendation(patch: Params) {
    const previous = Object.fromEntries(Object.keys(patch).map((k) => [k, values[k]]))
    edit(patch)
    remember(previous)
  }
  function prepare(r: Run, step: number) {
    remember(undefined)
    invalidate()
    from({ run_id: r.run_id, step })
    simulate(r.dry_run)
    write(r.params)
    select(0)
  }

  // A write supersedes any in-flight read. Poll responses never overwrite the editor.
  async function read(reconcile = false) {
    if (!p || lock.current || reading.current) return
    const id = ++serial.current
    reading.current = true
    try {
      const next = await request<Snapshot>(url)
      if (id !== serial.current) return
      if (!Array.isArray(next.runs) || !next.params || !next.version) throw Error()
      if (next.version !== p.version) {
        invalidate()
        if (visible || reconcile) {
          const latest = await request<Project>(path)
          if (id !== serial.current) return
          if (latest.version !== next.version) throw Error()
          if (latest.base_model !== p.base_model) reset()
          accept(latest)
          fail('项目已更新，请核对配置并重新预检。')
        }
      }
      const current = next.runs[0]
      if (current?.run_id !== run?.run_id) {
        invalidate()
        if (active(current)) select(1)
      }
      if (!next.dry_run_available && dry) {
        reset()
        fail('演练已不可用，请重新核对执行方式。')
      }
      set(next)
      disconnect(false)
      block(false)
    } catch {
      if (id === serial.current) {
        disconnect(true)
        invalidate()
      }
    } finally {
      if (id === serial.current) reading.current = false
    }
  }
  useLayoutEffect(() => {
    reset()
    set(undefined)
    disconnect(false)
    block(false)
    fail('')
    select(0)
    wait('')
    return () => {
      serial.current++
      lock.current = false
      reading.current = false
    }
  }, [path, p?.base_model])
  useLayoutEffect(() => remember(undefined), [p?.version])
  useEffect(() => {
    if (!p) return
    invalidate()
    void read()
    return () => {
      if (!lock.current) {
        serial.current++
        reading.current = false
      }
    }
  }, [p?.version, p?.base_model, path, visible])
  const refresh = useEffectEvent(() => {
    void read()
  })
  useEffect(() => {
    if (!p || offline || (!visible && !running)) return
    const timer = window.setInterval(refresh, running ? 750 : 5000)
    window.addEventListener('focus', refresh)
    return () => {
      clearInterval(timer)
      window.removeEventListener('focus', refresh)
    }
  }, [path, visible, running, offline])

  async function submit(
    action: 'preflight' | 'start' | 'resume' | 'stop' | 'model' | 'preview' | 'export',
    body: unknown,
  ) {
    if (!p || lock.current || offline || stale) return
    const id = ++serial.current
    reading.current = false
    lock.current = true
    wait(action)
    fail('')
    invalidate()
    let reload = false
    try {
      if (action === 'model') {
        const latest = await request<Project>(
          path,
          { version: p.version, base_model: body },
          'PATCH',
        )
        if (id !== serial.current) return
        reset()
        set(undefined)
        accept(latest)
      } else if (action === 'preview' || action === 'export') {
        const result = await request<PackageResult>(url + '/' + action, body)
        if (id !== serial.current) return
        if (result.version !== p.version) throw new Problem('stale_version')
        if (!Array.isArray(result.checks)) throw Error()
        display(result)
      } else if (action === 'preflight') {
        const result = await request<Report>(url + '/preflight', body)
        if (id !== serial.current) return
        if (result.version !== p.version) throw new Problem('stale_version')
        check(result)
      } else {
        const result = await request<Run>(url + '/' + action, body)
        if (id !== serial.current) return
        if (!result.run_id || (action === 'stop' && result.run_id !== run?.run_id)) throw Error()
        set(
          (old) =>
            old && {
              ...old,
              params: action === 'stop' ? old.params : result.params,
              runs: [result, ...old.runs.filter((r) => r.run_id !== result.run_id)],
            },
        )
        if (action !== 'stop') {
          reset()
          simulate(result.dry_run)
          select(1)
        }
      }
      return true
    } catch (e) {
      if (id !== serial.current) return
      reload = true
      block(true)
      if (e instanceof Problem)
        fail(
          e.message.startsWith('stale')
            ? '项目或预检已过期，请核对后重新预检。'
            : e.message.includes('active') || e.message.includes('busy')
              ? '已有任务运行中，请等待任务结束。'
              : '操作未通过，请核对参数、目录与断点后重新预检。',
        )
      else
        fail(
          action === 'export'
            ? '导出结果未确认，请先检查输出目录，避免重复导出。'
            : '尚未确认操作结果，请核对最新运行记录。',
        )
    } finally {
      if (id === serial.current) {
        lock.current = false
        wait('')
        if (reload) void read(true)
      }
    }
  }
  const locked = !!busy || offline || stale || snapshot?.version !== p?.version
  const guarded =
    !!report &&
    !!report.token &&
    report.version === p?.version &&
    !report.checks.some((c) => c.level === 'error' || (c.level === 'warning' && !ack))
  return {
    snapshot,
    applyRecommendation,
    undoRecommendation: undo ? () => edit(undo) : undefined,
    canDry,
    canTrain,
    bundle,
    dismiss: () => display(undefined),
    pack: (action: 'preview' | 'export', params: Params) =>
      submit(action, { version: snapshot?.version, params }),
    run,
    running,
    changed,
    values,
    dry,
    resume,
    report,
    ack,
    busy,
    error,
    offline,
    tab,
    locked,
    guarded,
    edit,
    reset,
    prepare,
    select,
    agree,
    read,
    fail,
    mode: (v: boolean) => {
      invalidate()
      simulate(v)
    },
    model: (model: string) => submit('model', model),
    preflight: (params: Params) =>
      (canTrain || canDry) &&
      submit('preflight', { version: p?.version, params, dry_run: dry, resume }),
    start: () => {
      if (guarded && !running && !locked)
        return submit(resume ? 'resume' : 'start', {
          version: report.version,
          token: report.token,
          acknowledge: ack,
        })
    },
    stop: () => submit('stop', { run_id: run?.run_id }),
  }
}
