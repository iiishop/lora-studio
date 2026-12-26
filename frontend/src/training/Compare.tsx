import { GroupMark } from '../common'
import { useEffect, useState, useRef, useLayoutEffect, useMemo } from 'react'
import { ArrowLeftRight } from 'lucide-react'
import { Defaults } from '../common'
import { Output } from './Monitor'
import { date, mode, states, version, type Run, type Sample } from './model'
import { Viewport, fit, constrain, type View } from './Viewport'

// Older snapshots used 通用 for both the public subject and a named group.
// Never infer a missing identity from prompt text or sample order.
const ambiguous = (s: Sample) => s.subject_id == null && s.subject === '通用'
type Choice = Sample & { legacyRun?: string }
const topic = (s: Choice) =>
  JSON.stringify([s.subject_id ?? s.subject, s.question, s.seed, s.legacyRun])
function choices(samples: Sample[], run: Run): Choice[] {
  const legacy = samples.filter(ambiguous)
  if (!legacy.length) return samples
  const counts = new Map<string, number>()
  for (const s of legacy) counts.set(topic(s), (counts.get(topic(s)) ?? 0) + 1)
  return samples.flatMap((s) => {
    if (!ambiguous(s)) return [s]
    if (counts.get(topic(s)) !== 1) return []
    return [{ ...s, legacyRun: run.run_id }]
  })
}
function label(s: Choice) {
  if (s.legacyRun)
    return ['旧版通用（主体未核实）', s.legacyRun.slice(0, 10), s.question, '种子 ' + s.seed].join(
      ' · ',
    )
  const name = s.subject_id === '' ? '公共主体' : '皮肤「' + s.subject + '」'
  return [name, s.question, '种子 ' + s.seed].join(' · ')
}
function options(runs: Run[]) {
  return runs.flatMap((run) =>
    [...run.checkpoints]
      .sort((a, b) => b.step - a.step)
      .map((cp) => ({
        run,
        cp,
        samples: choices(cp.samples, run),
        id: JSON.stringify([run.run_id, cp.step]),
        name: version(run) + ' · ' + cp.step + ' 步' + (run.dry_run ? ' · 演练' : ' · 实训'),
      })),
  )
}
type Option = ReturnType<typeof options>[number]
function initial(all: Option[]) {
  const seen = new Map<string, Option>()
  for (const o of all)
    for (const s of o.samples) {
      const key = topic(s),
        a = seen.get(key)
      if (a && a !== o) return { ids: [o.id, a.id], key }
      seen.set(key, o)
    }
  const first = all.find((o) => o.samples.length) ?? all[0]
  return {
    ids: [first?.id ?? '', all.find((o) => o !== first)?.id ?? ''],
    key: first?.samples[0] ? topic(first.samples[0]) : '',
  }
}
export type Comparison = {
  selection: ReturnType<typeof initial>
  sync: boolean
  last: number
  views: View[]
}
export function Compare({
  memory,
  runs,
  resume,
  locked,
  refresh,
}: {
  memory?: import('../Materials').View
  runs: Run[]
  resume: (r: Run, step: number) => void
  locked: boolean
  refresh: () => void
}) {
  const all = useMemo(() => options(runs), [runs])
  const legacy = runs.some((r) => r.checkpoints.some((cp) => cp.samples.some(ambiguous)))
  const [selection, choose] = useState<ReturnType<typeof initial> | undefined>(
    memory?.comparison?.selection,
  )
  const { ids, key } = selection ?? initial(all)
  const [sync, link] = useState(memory?.comparison?.sync ?? true),
    [last, touch] = useState(memory?.comparison?.last ?? 0),
    [views, set] = useState(memory?.comparison?.views ?? [fit, fit])
  useLayoutEffect(() => {
    if (memory && (selection || key))
      memory.comparison = { selection: { ids, key }, sync, last, views }
    if (!selection && key) choose({ ids, key })
  }, [memory, selection, key, ids, sync, last, views])
  const [large, expand] = useState<number>()
  const [retry, increment] = useState(0)
  const returnFocus = useRef<HTMLButtonElement | null>(null)
  const position = useRef<number | undefined>(undefined)
  const pair = ids.map((id) => all.find((o) => o.id === id))
  const topics = new Map<string, Choice>()
  for (const o of all) for (const s of o.samples) topics.set(topic(s), s)
  const common = pair[0]?.samples.find((s) => pair[1]?.samples.some((t) => topic(s) === topic(t)))
  const [a, b] = pair.map((o) => o?.samples.find((s) => topic(s) === key))
  const differences =
    a && b
      ? [
          a.prompt !== b.prompt && '提示词',
          a.settings !== b.settings && '采样参数',
          pair[0]?.run.model_id !== pair[1]?.run.model_id && '基模型',
          pair[0]?.run.dry_run !== pair[1]?.run.dry_run && '执行模式',
          (a.width !== b.width || a.height !== b.height) && '尺寸',
        ].filter(Boolean)
      : []
  useLayoutEffect(() => {
    const main = document.querySelector('main')
    if (large == null && returnFocus.current) {
      returnFocus.current.focus({ preventScroll: true })
      returnFocus.current = null
    }
    if (!main) return
    if (large != null) {
      position.current = main.scrollTop
      main
        .querySelector<HTMLElement>('.sample-side[data-large=true]')
        ?.scrollIntoView?.({ block: 'nearest' })
    } else if (position.current != null) {
      main.scrollTop = position.current
      position.current = undefined
    }
  }, [large])
  function change(i: number, v: View) {
    touch(i)
    set((old) => old.map((x, j) => (sync || i === j ? constrain(v) : x)))
  }
  function question(k: string) {
    choose({ ids, key: k })
    set([fit, fit])
  }
  function side(i: number, id: string) {
    choose({ ids: ids.map((v, j) => (i === j ? id : v)), key })
  }
  useEffect(() => {
    function esc(e: KeyboardEvent) {
      if (
        e.key === 'Escape' &&
        !e.defaultPrevented &&
        !e.isComposing &&
        !document.querySelector('dialog[open]')
      )
        expand(undefined)
    }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [])
  return (
    <>
      {legacy && (
        <p className="warn">
          旧版「通用」缺少主体标识，仅限同一版本比较。重名题目已隐藏，请核对历史输出。
        </p>
      )}
      <div className="row compare-tools">
        <select
          aria-label="主体、题目和固定种子"
          value={key}
          onChange={(e) => question(e.target.value)}
        >
          {!topics.has(key) && (
            <option value={key}>{key ? '题目已不可用，请改选' : '选择固定题目'}</option>
          )}
          {[...topics].map(([k, s]) => (
            <option key={k} value={k}>
              {label(s)}
            </option>
          ))}
        </select>
        <label className="row">
          <input
            type="checkbox"
            checked={sync}
            onChange={(e) => {
              link(e.target.checked)
              if (e.target.checked) set([views[last], views[last]])
            }}
          />
          同步缩放
        </label>
        <button onClick={() => set([fit, fit])}>适应</button>
        <button
          onClick={() => {
            choose({ ids: [ids[1], ids[0]], key })
            set([views[1], views[0]])
            touch(1 - last)
          }}
        >
          <ArrowLeftRight />
          交换左右
        </button>
        <button
          onClick={() => {
            increment((v) => v + 1)
            refresh()
          }}
        >
          重新检查
        </button>
      </div>
      {a && b ? (
        <p className={differences.length ? 'warn' : ''}>
          {ids[0] === ids[1]
            ? '两侧为同一检查点'
            : differences.length
              ? '条件不同 · ' + differences.join('、')
              : !a.settings || !b.settings || !a.prompt || !b.prompt
                ? '无法核对'
                : '同题同种子 · 条件一致'}
        </p>
      ) : (
        <div className="row">
          <p>
            {!pair[0] || !pair[1]
              ? '再选一个检查点进行对比'
              : common
                ? '所选题目未在两侧生成'
                : '没有共同题目和种子'}
          </p>
          {common && (
            <button className="quiet" onClick={() => question(topic(common))}>
              查看共同种子
            </button>
          )}
        </div>
      )}
      <div className="compare-pair">
        {pair.map((o, i) => {
          const name = i ? '右侧 B' : '左侧 A',
            sample = i ? b : a
          return (
            <section
              key={i}
              className="train-card sample-side"
              hidden={large != null && large !== i}
              data-large={large === i}
            >
              <label className="row">
                {name}
                <select aria-label={name} value={ids[i]} onChange={(e) => side(i, e.target.value)}>
                  <option value="">选择版本和步数</option>
                  {all.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))}
                </select>
              </label>
              {o && (
                <b className={o.run.dry_run ? 'warn' : ''}>
                  <GroupMark id={sample?.subject_id} />
                  {mode(o.run.dry_run)} · {o.cp.step} 步
                </b>
              )}
              <Viewport
                key={JSON.stringify([ids[i], key, sample?.url, retry])}
                name={name}
                view={views[i]}
                change={(v) => change(i, v)}
                src={sample?.url}
                expanded={large === i}
                toggle={(button) => {
                  if (large !== i) returnFocus.current = button
                  expand(large === i ? undefined : i)
                }}
                empty={
                  !o
                    ? ids[i]
                      ? '该版本已不可用 · 选择同题版本'
                      : '请选择检查点'
                    : o.samples.length
                      ? '此步没有该种子样张'
                      : '暂无样张，请核对运行记录'
                }
              />
              {o && (
                <>
                  <details>
                    <summary>提示词与采样条件</summary>
                    <p>{sample?.prompt || '—'}</p>
                    <p>{sample?.settings || '—'}</p>
                  </details>
                  <Output key={o.id} path={o.run.output_dir} />
                </>
              )}
            </section>
          )
        })}
      </div>
      <h2>历史版本</h2>
      {runs.map((r) => (
        <details key={r.run_id} className="train-card">
          <summary>
            {version(r)} · {mode(r.dry_run)} · {states[r.status]} · {r.step} 步 ·{' '}
            {date(r.created_at)}
          </summary>
          <p>
            {r.model_id} · {r.message}
          </p>
          <Defaults values={r.params} title="参数快照" />
          <Output path={r.output_dir} />
          {all
            .filter((o) => o.run === r)
            .map(({ cp, id }) => (
              <div key={id} className="row check-row">
                <b>
                  {cp.step} 步 ·{' '}
                  {cp.resumable ? '可恢复' : cp.weight ? '仅权重 · 无法恢复优化器' : '无可用断点'} ·{' '}
                  {cp.samples.length} 张
                </b>
                {cp.reason}
                <button onClick={() => side(0, id)}>设为左侧 A</button>
                <button onClick={() => side(1, id)}>设为右侧 B</button>
                {cp.resumable && (
                  <button disabled={locked} onClick={() => resume(r, cp.step)}>
                    从断点续训
                  </button>
                )}
              </div>
            ))}
        </details>
      ))}
    </>
  )
}
