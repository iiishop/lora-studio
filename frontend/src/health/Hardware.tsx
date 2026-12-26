import { createContext, useContext, useEffect, useState } from 'react'
import { Cpu, RefreshCw, Gauge } from 'lucide-react'
import { Dialog } from '../common'
import type { Profile, Project } from '../projects'
import { parse, type Params } from '../training/model'
import type { TrainingState } from '../training/useTraining'
import './health.css'

type Hardware = {
  mock: boolean
  plans?: Record<
    string,
    { level: 'unknown' | 'trial' | 'avoid'; res: number; rank: number; required_mib: number }
  >
  gpu: null | {
    name: string
    driver: string | null
    cuda: string | null
    total_mib: number
    used_mib: number
    free_mib: number
    processes: { name: string; used_mib: number | null }[]
  }
  ram_mib: number | null
  cpu_count: number | null
  disk_free_mib: number | null
  python: string
  missing: string[]
}
const levels = { ok: '推荐训练', warning: '勉强可训', error: '不推荐训练' }
const externalLevels = { ok: '显存充足', warning: '资源紧张', error: '资源不足' }
const assessment = (model?: Profile) =>
  model?.capabilities?.train === false ? externalLevels : levels
type Advice = { level: keyof typeof levels; reasons: string[]; patch: Params; required_mib: number }
const size = (v: number | null) => (v == null ? '未知' : (v / 1024).toFixed(1) + ' GiB')

function useProbe<T>(url: string, body?: string, report?: TrainingState['report']) {
  const [revision, reload] = useState(0)
  const [result, set] = useState<{ url: string; body?: string; revision: number; data: T | null }>()
  useEffect(() => {
    set(undefined)
    if (!url) return
    const controller = new AbortController()
    const timer = setTimeout(
      async () => {
        let data: T | null = null
        try {
          const r = await fetch(url, {
            cache: 'no-store',
            signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
            ...(body
              ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body }
              : {}),
          })
          if (r.ok) data = await r.json()
        } catch {
          /* Keep the workspace available if the probe fails. */
        }
        if (!controller.signal.aborted) set({ url, body, revision, data })
      },
      body ? 250 : 0,
    )
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [url, body, revision, report])
  return {
    data:
      result?.url === url && result.body === body && result.revision === revision
        ? result.data
        : undefined,
    refresh: () => reload((x) => x + 1),
  }
}

export function useHardware(p: Project | undefined, model: Profile | undefined, t: TrainingState) {
  const profile = useProbe<Hardware>(
    '/api/hardware/profile' + (p ? '?project_id=' + encodeURIComponent(p.id) : ''),
    undefined,
    t.report,
  )
  const { params, errors } = parse(model?.fields ?? [], t.values)
  const ready =
    p &&
    model &&
    t.snapshot?.version === p.version &&
    t.snapshot.model_id === model.id &&
    !Object.keys(errors).length
  const probe = useProbe<Advice>(
    ready ? '/api/hardware/assess' : '',
    ready ? JSON.stringify({ model_id: model.id, params, project_id: p.id }) : undefined,
    t.report,
  )
  function refresh() {
    profile.refresh()
    probe.refresh()
  }
  return { profile, advice: { data: ready ? probe.data : undefined, refresh } }
}
export const HardwareContext = createContext<ReturnType<typeof useHardware> | null>(null)

export function Advisor({
  model,
  p,
  t,
  compact = false,
}: {
  model: Profile
  p?: Project
  t?: TrainingState
  compact?: boolean
}) {
  const { params, errors } = parse(model.fields ?? [], t?.values ?? {})
  if (t && Object.keys(errors).length) return <small>请修正参数后重新评估</small>
  return <Assessment {...{ model, p, t, compact }} params={t ? params : {}} />
}
function Assessment({
  model,
  p,
  t,
  compact,
  params,
}: {
  model: Profile
  p?: Project
  t?: TrainingState
  compact: boolean
  params: Params
}) {
  const hardware = useContext(HardwareContext)
  const plan = hardware?.profile.data?.plans?.[model.id]
  const preview = compact && plan && { res: plan.res, rank: plan.rank }
  const local = useProbe<Advice>(
    t ? '' : '/api/hardware/assess',
    JSON.stringify({ model_id: model.id, params: preview || params, project_id: p?.id }),
    t?.report,
  )
  const { data: a, refresh } = t && hardware ? hardware.advice : local
  const profile = hardware?.profile.data
  const origin = profile?.mock
    ? '模拟硬件 · 仅供测试'
    : profile?.mock === false
      ? '本机'
      : '硬件来源待确认'
  const [applied, mark] = useState(false)
  if (!a?.reasons || !a.patch || !assessment(model)[a.level])
    return (
      <div className="advice">
        {a === undefined ? (
          '评估本机硬件…'
        ) : (
          <>
            暂时无法评估 <button onClick={refresh}>重新评估</button>
          </>
        )}
      </div>
    )
  if (compact)
    return (
      <div className="advice" data-level={a.level} title={a.reasons.join(' · ')}>
        <strong aria-live="polite">
          <Gauge /> {origin} · {assessment(model)[a.level]}
        </strong>
        <span>
          {preview ? '按推荐档估算 · ' + preview.res + ' px' : '按默认配置估算'} ·{' '}
          {size(a.required_mib)} · 项目盘待检查
        </span>
        <small>{a.reasons.slice(1).join(' · ') || a.reasons[0]}</small>
      </div>
    )
  const diff =
    model.fields?.filter(
      (f) => Object.hasOwn(a.patch, f.key) && String(a.patch[f.key]) !== String(params[f.key]),
    ) ?? []
  return (
    <div className="advice" data-level={a.level}>
      <div className="row">
        <strong aria-live="polite">
          <Gauge /> {origin} · {assessment(model)[a.level]}
        </strong>
        <span title={a.required_mib + ' MiB'}>预计显存 {size(a.required_mib)}</span>
        <button className="quiet" aria-label="重新评估" onClick={refresh}>
          <RefreshCw />
        </button>
      </div>
      {profile?.gpu && (
        <p>
          显存可用 {size(profile.gpu.free_mib)} / {size(profile.gpu.total_mib)}
        </p>
      )}
      {a.reasons.map((r, i) => (
        <p key={i}>{r}</p>
      ))}
      {t && diff.length > 0 && (
        <div className="row">
          <button
            disabled={t.locked || t.running || !!t.resume}
            onClick={() => {
              t.edit(Object.fromEntries(diff.map((f) => [f.key, a.patch[f.key]])))
              mark(true)
            }}
          >
            一键应用降压配置
          </button>
          <small>
            {diff
              .map(
                (f) =>
                  f.label +
                  ' → ' +
                  (typeof a.patch[f.key] === 'boolean'
                    ? a.patch[f.key]
                      ? '开启'
                      : '关闭'
                    : a.patch[f.key]),
              )
              .join(' · ')}
          </small>
        </div>
      )}
      {applied && t?.changed && !t.report && <small className="ok">已更新草稿，请重新预检</small>}
    </div>
  )
}

export function HardwareButton({
  p,
  model,
  t,
}: {
  p?: Project
  model?: Profile
  t: TrainingState
}) {
  const [origin, setOrigin] = useState<DOMRect>()
  const [open, show] = useState(false)
  const {
    profile: { data },
    advice: { data: a, refresh },
  } = useContext(HardwareContext)!
  const h = data && Array.isArray(data.missing) ? data : null
  const gpu = h?.gpu
  const level = a?.level
  const pressure = level === 'warning'
  return (
    <>
      <button
        className={'hardware ' + (pressure ? 'warn' : (level ?? ''))}
        title="查看本机硬件与显存"
        aria-haspopup="dialog"
        onClick={(e) => {
          setOrigin(e.currentTarget.getBoundingClientRect())
          refresh()
          show(true)
        }}
      >
        <Cpu />
        {h?.mock ? '模拟 · ' : ''}
        {gpu
          ? '显存 ' + (gpu.free_mib / 1024).toFixed(1) + ' / ' + size(gpu.total_mib)
          : h
            ? '未检测到独显'
            : '本机硬件'}
        {h && level && ' · ' + assessment(model)[level]}
      </button>
      {open && (
        <Dialog origin={origin} title="本机硬件与显存" close={() => show(false)} drawer focusTitle>
          <div className="body hardware-detail">
            {!h ? (
              data === undefined ? (
                '正在检测…'
              ) : (
                '硬件信息暂不可用'
              )
            ) : (
              <>
                <small className={h.mock ? 'warn' : 'ok'}>
                  {h.mock ? '模拟硬件 · 仅供测试' : '本机检测'}
                </small>
                {p && model && t.snapshot?.version === p.version && (
                  <>
                    <h3>{model.name} · 当前参数</h3>
                    <Advisor {...{ model, p, t }} />
                  </>
                )}
                <h2>{gpu?.name ?? '未检测到可用的 NVIDIA 显卡'}</h2>
                {gpu && (
                  <>
                    <div className="row">
                      <b>{size(gpu.free_mib)} 可用</b>
                      <span>
                        已用 {size(gpu.used_mib)} / {size(gpu.total_mib)}
                      </span>
                    </div>
                    <div className="health-meter">
                      <i
                        style={{
                          transform: 'scaleX(' + gpu.used_mib / gpu.total_mib + ')',
                          background: pressure ? 'var(--gold)' : undefined,
                        }}
                      />
                    </div>
                    <h3>占用与环境</h3>
                    <small>
                      驱动 {gpu.driver ?? '未知'} · CUDA {gpu.cuda ?? '未知'}
                    </small>

                    {gpu.processes.map((x, i) => (
                      <div className="device-row" key={i}>
                        {x.name}
                        <b>{size(x.used_mib)}</b>
                      </div>
                    ))}
                  </>
                )}
                <div className="device-row">
                  处理器 / 内存
                  <b>
                    {h.cpu_count ?? '未知'} 核 · {size(h.ram_mib)}
                  </b>
                </div>
                <div className="device-row">
                  {p ? '项目盘' : '本机磁盘'}可用<b>{size(h.disk_free_mib)}</b>
                </div>
                <div className="device-row">
                  Python<b>{h.python}</b>
                </div>
                <p className={h.missing.length ? 'warn' : 'ok'}>
                  {h.missing.length ? '缺少依赖 · ' + h.missing.join('、') : '训练依赖已就绪'}
                </p>
              </>
            )}
          </div>
          <footer>
            <button onClick={refresh}>
              <RefreshCw />
              重新检测
            </button>
          </footer>
        </Dialog>
      )}
    </>
  )
}
