import { useState } from 'react'
import { Check, X } from 'lucide-react'
import { Dialog } from '../common'
import { Count } from '../Motion'
import {
  active,
  entries,
  destination,
  image,
  reason,
  summary,
  type State,
  type Plan,
  type Row,
  type catalog,
  type Scope,
} from './model'

export function Confirmation({
  state,
  plan,
  names,
  close,
  start,
  busy,
}: {
  state: State
  plan: Plan
  names: ReturnType<typeof catalog>
  close: () => void
  start: () => void
  busy: boolean
}) {
  const { targets } = plan,
    ep = state.endpoint!,
    target = destination(ep.base_url)
  const count = new Set(targets.map((t) => t.crop_id)).size
  const rows = new Map(state.rows.map((r) => [r.crop_id, r]))
  return (
    <Dialog title="核对发送范围" close={close} busy={busy}>
      <div className="body">
        <h3>{state.project.name}</h3>
        <p>仅处理去元数据的裁切图。展开每项核对提示内容。</p>
        {targets.map((t) => {
          const row = rows.get(t.crop_id)!
          return (
            <details key={t.crop_id + t.slot}>
              <summary>
                {names.group(t.group)} · {names.name(row)} ·{' '}
                {t.slot === 'terms' ? '提词' : t.slot + '档'} {t.overwrite && '覆盖'}
              </summary>
              <img
                className="sample"
                loading="lazy"
                alt={names.name(row)}
                src={image(state.project, t)}
              />
              {t.messages.map((m, i) => (
                <pre key={i}>
                  {m.role}
                  {'\n'}
                  {m.content}
                </pre>
              ))}
            </details>
          )
        })}
      </div>
      <footer className="dispatch">
        <div className="dispatch-info">
          <h3>{ep.backend === 'blip' ? '本机 BLIP' : ep.model + ' · ' + target?.host}</h3>
          {ep.backend === 'openai' && !target?.local && (
            <p className="warn">裁切图和提示词将离开本机，可能收费。</p>
          )}
          <p>
            {count} 个选区 · {targets.length} 档 · 备份后覆盖{' '}
            {targets.filter((x) => x.overwrite).length} 档
          </p>
        </div>
        <button data-first disabled={busy} onClick={close}>
          返回修改
        </button>
        <button className="primary" disabled={busy} onClick={start}>
          {busy
            ? '正在提交…'
            : (ep.backend === 'blip' ? '确认处理 ' : '确认发送 ') + count + ' 个选区'}
        </button>
      </footer>
    </Dialog>
  )
}

const labels = {
  queued: '等待',
  running: '生成中',
  success: '已保存',
  failed: '失败',
  cancelled: '未执行',
  unknown: '结果未知，请核对',
  stale: '已变更，请复核',
}
export function Batch({
  state,
  names,
  busy,
  cancel,
  plan,
  locate,
}: {
  state: State
  names: ReturnType<typeof catalog>
  busy: boolean
  cancel: () => void
  plan: (scope: Scope) => void
  locate: (r: Row) => void
}) {
  const [open, show] = useState(false)
  const job = state.job!
  const all = entries(state)
  const failures = all.filter((e) => e.status === 'failed').length,
    cancelled = all.filter((e) => e.status === 'cancelled').length
  const s = summary(job),
    running = active(job),
    done = s.success + s.failed
  const rows = new Map(state.rows.map((r) => [r.crop_id, r]))
  return (
    <>
      <button className="meter" onClick={() => show(true)}>
        <i style={{ transform: 'scaleX(' + done / Math.max(1, s.total) + ')' }} />
        {job.status === 'done' && s.total > 0 && s.success === s.total && !state.pending.length && (
          <Check />
        )}
        {job.status === 'stopping' ? '正在停止' : running ? '正在打标' : '任务明细'}{' '}
        <Count n={done} /> / {s.total}
      </button>
      <span>
        成功 {s.success} · 失败 {s.failed} · 剩余 {s.remaining}
        {s.cancelled ? ' · 未执行 ' + s.cancelled : ''}
        {s.check ? ' · 待核对 ' + s.check : ''}
      </span>
      {running ? (
        <button disabled={busy || job.status === 'stopping'} onClick={cancel}>
          <X />
          取消任务
        </button>
      ) : (
        <>
          {failures > 0 && (
            <button disabled={busy} onClick={() => plan('retry')}>
              重试失败项 <small>{failures} 档</small>
            </button>
          )}
          {cancelled > 0 && (
            <button disabled={busy} onClick={() => plan('resume')}>
              继续未执行项 <small>{cancelled} 档</small>
            </button>
          )}
        </>
      )}
      {open && (
        <Dialog title="任务明细" close={() => show(false)}>
          <div className="body">
            {all.map((e, i) => {
              const row = rows.get(e.crop_id)
              return (
                <div key={e.crop_id + e.slot} className="row ref">
                  <b>
                    {i >= job.entries.length && '上批 · '}
                    {names.group(e.group)}
                  </b>
                  {e.slot === 'terms' ? '提词' : e.slot + '档'} · {labels[e.status]}{' '}
                  {e.error && reason(e.error)}
                  <button
                    disabled={!row || row.crop_version !== e.crop_version}
                    onClick={() => {
                      show(false)
                      if (row) locate(row)
                    }}
                  >
                    {row ? names.name(row) : '已移除'}
                  </button>
                </div>
              )
            })}
          </div>
          <footer>
            <button onClick={() => show(false)}>返回工作台</button>
          </footer>
        </Dialog>
      )}
    </>
  )
}
