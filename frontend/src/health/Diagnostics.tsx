import { useEffect, useState, useRef } from 'react'
import {
  ArrowUpRight,
  Columns2,
  RefreshCw,
  CircleCheck,
  TriangleAlert,
  CircleX,
} from 'lucide-react'
import { Count, useIndicator } from '../Motion'
import { Dialog } from '../common'
import { endpoint, request, type Project, type Item } from '../projects'
import { image } from '../labels/model'

type Target = {
  source_id: string
  source_version: string
  item_id: string
  crop_id: string | null
  crop_version: string | null
}
type Issue = {
  code: string
  level: 'warning' | 'error'
  message: string
  targets: Target[]
  group_id: string | null
  key: string | null
  similarity: number | null
}
type Scan = {
  version: string
  summary: {
    errors: number
    warnings: number
    passed: number
    sources: number
    crops: number
    missing: number
    empty_ratio: number | null
    global_coverage: number | null
    skin_coverage: number | null
    conflicts: number
  }
  groups: {
    id: string
    name: string
    shared: boolean
    sources: number
    crops: number
    ratio: number
  }[]
  tags: { tag: string; count: number }[]
  issues: Issue[]
}
const percent = (v: number | null) =>
  v == null ? '不适用' : (v * 100).toFixed(1).replace(/\.0$/, '') + '%'
function Bar({ ratio }: { ratio: number }) {
  return (
    <div className="health-meter">
      <i style={{ transform: 'scaleX(' + ratio + ')' }} />
    </div>
  )
}
function Overview({ scan: { summary: s, groups, tags } }: { scan: Scan }) {
  return (
    <>
      <div className="totals">
        <div data-level="error">
          <CircleX />
          错误 <Count n={s.errors} />
        </div>
        <div data-level="warning">
          <TriangleAlert />
          警告 <Count n={s.warnings} />
        </div>
        <div data-level="ok">
          <CircleCheck />
          通过 <Count n={s.passed} />
        </div>
      </div>
      <section className="coverage">
        <span>
          缺失标注 <b>{s.missing}</b>
        </span>
        <span>
          空档位 <b>{percent(s.empty_ratio)}</b>
        </span>
        <span>
          全局词覆盖 <b>{percent(s.global_coverage)}</b>
        </span>
        <span>
          皮肤词覆盖 <b>{percent(s.skin_coverage)}</b>
        </span>
        <span>
          冲突词 <b>{s.conflicts}</b>
        </span>
      </section>
      <div className="distribution">
        <section>
          <h2>
            分组均衡度 <small>裁切占比</small>
          </h2>
          {groups.map((g) => (
            <div key={g.id} className="balance">
              <div className="row">
                <b>{g.shared ? '公共源图' : g.name || '主素材集'}</b>
                <small>
                  {g.sources} 原图 · {g.crops} 裁切
                </small>
                <strong>{percent(g.ratio)}</strong>
              </div>
              <Bar ratio={g.ratio} />
            </div>
          ))}
          {!groups.length && <p>暂无参与素材</p>}
        </section>
        <section>
          <h2>
            高频标签 <small>出现次数</small>
          </h2>
          {tags.map(({ tag, count }) => (
            <div className="frequency" key={tag}>
              <span>{tag}</span>
              <Bar ratio={count / tags[0].count} />
              <b>{count}</b>
            </div>
          ))}
          {!tags.length && <p>完成标注后可查看标签分布</p>}
        </section>
      </div>
    </>
  )
}
type Pair = { target: Target; row: Item }
function Compare({
  pairs,
  exact,
  p,
  busy,
  close,
  exclude,
}: {
  exact: boolean
  pairs: Pair[]
  p: Project
  busy: boolean
  close: () => void
  exclude: (ids: string[]) => void
}) {
  const [ids, check] = useState<string[]>([])
  const [failed, fail] = useState(false)
  const frames = new Map<string, number>()
  const sources = new Map<string, Item[]>()
  for (const item of p.items) {
    const rows = sources.get(item.source_id) ?? []
    rows.push(item)
    frames.set(item.id, rows.length)
    sources.set(item.source_id, rows)
  }
  const entries = pairs.map(({ target, row }) =>
    target.crop_id ? [row] : (sources.get(target.source_id) ?? []).filter((x) => !x.excluded),
  )
  const different =
    exact &&
    pairs.every(({ target }) => !target.crop_id) &&
    entries.every((group) => group.some((item) => item.crop_id)) &&
    new Set(
      entries.map((group) =>
        JSON.stringify(group.map((item) => JSON.stringify(item.region)).sort()),
      ),
    ).size > 1
  const all = entries.flat()
  const numbers = new Map(all.map((x, i) => [x.id, i + 1]))
  const kept = all.length - ids.length
  return (
    <Dialog title="并排对比" busy={busy} close={close} focusTitle>
      <div className="body">
        <p>按条目勾选，至少保留一项。在素材分组中可恢复参与。</p>
        {different && (
          <p className="warn">原图相同，参与裁切不同。请先逐框核对，再决定是否排除。</p>
        )}
        <div className="duplicate-grid">
          {pairs.map(({ target: t, row: x }, i) => {
            const src =
              t.crop_id && t.crop_version
                ? image(p, { crop_id: t.crop_id, crop_version: t.crop_version })
                : endpoint(p.id) +
                  '/sources/' +
                  encodeURIComponent(t.source_id) +
                  '/thumbnail?source_version=' +
                  encodeURIComponent(t.source_version)
            return (
              <section key={x.id}>
                <img src={src} alt={'预览 ' + (i + 1)} onError={() => fail(true)} />
                <b>{x.filename}</b>
                <small>
                  {x.source_group || x.group || '主素材集'} · {t.crop_id ? '裁切' : '原图'}
                </small>
                {entries[i].map((item) => {
                  const frame = frames.get(item.id)
                  const number = numbers.get(item.id)
                  return (
                    <label key={item.id}>
                      {!t.crop_id && item.crop_id && (
                        <img
                          alt={'框 ' + frame + ' 缩略图'}
                          src={
                            endpoint(p.id) +
                            '/items/' +
                            encodeURIComponent(item.id) +
                            '/thumbnail?source_version=' +
                            encodeURIComponent(t.source_version)
                          }
                          onError={() => fail(true)}
                        />
                      )}
                      <div>
                        <b>
                          {item.crop_id ? '框 ' + frame : '整图'}
                          {item.has_results ? ' · 已有标注' : ''}
                        </b>
                        {item.region && <small>{item.region.join(', ')}</small>}
                        <span>
                          <input
                            type="checkbox"
                            aria-label={'排除第 ' + number + ' 项'}
                            checked={ids.includes(item.id)}
                            onFocus={(e) => {
                              if (e.currentTarget.matches(':focus-visible'))
                                e.currentTarget
                                  .closest('label')
                                  ?.scrollIntoView?.({ block: 'nearest' })
                            }}
                            disabled={busy || failed}
                            onChange={(e) =>
                              check(
                                e.target.checked
                                  ? [...ids, item.id]
                                  : ids.filter((id) => id !== item.id),
                              )
                            }
                          />
                          排除第 {number} 项
                        </span>
                      </div>
                    </label>
                  )
                })}
              </section>
            )
          })}
        </div>
      </div>
      <footer className="compare-impact">
        <div aria-live="polite">
          {failed ? (
            <p role="alert">预览已失效或无法读取，请取消后刷新体检。</p>
          ) : (
            <b>
              将排除 {ids.length} 项，保留 {kept} 项{!kept ? ' · 至少保留一项' : ''}
            </b>
          )}
          <small>不删除磁盘原图，旧版 Tk 仍可能使用</small>
        </div>
        <button disabled={busy} onClick={close}>
          取消
        </button>
        <button
          className="primary"
          disabled={busy || failed || !ids.length || !kept}
          onClick={() => exclude(ids)}
        >
          从项目排除 {ids.length} 项
        </button>
      </footer>
    </Dialog>
  )
}
type Props = {
  summary?: (s: { id: string; version: string; errors: number } | undefined) => void
  p: Project
  busy: boolean
  accept: (p: Project) => void
  exclude: (ids: string[], comparison: Target[]) => Promise<void>
  locate: (stage: number, item?: Item, key?: string, cropVersion?: string) => void
}
export function Diagnostics({ p, busy, accept, exclude, locate, summary }: Props) {
  const [scan, set] = useState<Scan>()
  const [attempt, retry] = useState(0)
  const [error, fail] = useState(false)
  const [exact, setExact] = useState(false)
  const [pairs, compare] = useState<Pair[]>()
  const [filter, select] = useState('all')
  const marker = useIndicator(scan ? filter : '')
  const first = useRef<HTMLDivElement>(null)
  const path = endpoint(p.id)
  useEffect(() => {
    const controller = new AbortController()
    fail(false)
    summary?.(undefined)
    compare(undefined)
    set(undefined)
    async function read() {
      const response = await fetch(path + '/diagnostics', {
        cache: 'no-store',
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(120000)]),
      })
      if (!response.ok) throw Error()
      const data: Scan = await response.json()
      if (controller.signal.aborted) return
      if (data.version !== p.version) {
        const latest = await request<Project>(path)
        if (latest.version !== data.version) throw Error()
        if (!controller.signal.aborted) accept(latest)
      } else {
        data.issues.sort((a, b) => Number(b.level === 'error') - Number(a.level === 'error'))
        summary?.({ id: p.id, version: p.version, errors: data.summary.errors })
        set(data)
      }
    }
    read().catch(() => {
      if (!controller.signal.aborted) fail(true)
    })
    return () => controller.abort()
  }, [path, p.version, attempt, accept, summary])
  const items = new Map(p.items.map((x) => [x.id, x]))
  const visible = scan?.issues.filter(
    (x) =>
      filter === 'all' || filter === x.level || (filter === 'duplicates' && x.similarity != null),
  )
  return (
    <div className="diagnostics">
      <div className="row">
        <h1>数据集体检</h1>
        {scan && (
          <span>
            {scan.summary.sources} 张源图 · {scan.summary.crops} 个裁切
          </span>
        )}
        {!!visible?.length && (
          <button disabled={busy} onClick={() => first.current?.querySelector('button')?.click()}>
            修复首项
          </button>
        )}
        <button
          disabled={busy}
          onClick={() => {
            select('all')
            retry((x) => x + 1)
          }}
        >
          <RefreshCw />
          刷新体检
        </button>
      </div>
      {error ? (
        <p role="alert">体检未完成，请检查项目和本机服务后刷新。</p>
      ) : !scan ? (
        <p role="status">正在核对图像、裁切和标注…</p>
      ) : (
        <>
          <Overview scan={scan} />
          <section className="findings">
            <div className="row tabs" ref={marker}>
              <i className="marker" />
              <h2>待处理项</h2>
              {Object.entries({
                all: '全部',
                error: '错误',
                warning: '警告',
                duplicates: '重复与相似',
              }).map(([k, v]) => (
                <button key={k} aria-pressed={filter === k} onClick={() => select(k)}>
                  {v}
                </button>
              ))}
            </div>
            {!visible?.length && (
              <p>
                {!p.items.some((x) => !x.excluded) ? (
                  <button onClick={() => locate(1)}>去导入素材</button>
                ) : (
                  '当前范围暂无问题'
                )}
              </p>
            )}
            {visible?.map((issue, i) => {
              const { code, targets, similarity, key } = issue
              const rows = targets.flatMap((target) => {
                const row = items.get(target.item_id)
                return row &&
                  !row.excluded &&
                  row.source_id === target.source_id &&
                  (!target.crop_id || row.crop_id === target.crop_id)
                  ? [{ target, row }]
                  : []
              })
              const group = code === 'small_group' || code === 'imbalance'
              const review = ['missing', 'invalid_label', 'stale_crop'].includes(code)
              const duplicate = code === 'duplicate' || code === 'near_duplicate'
              return (
                <div className="finding" key={i} ref={i === 0 ? first : undefined}>
                  <div className="row">
                    <strong data-level={issue.level}>
                      {issue.level === 'error' ? '错误' : '警告'}
                    </strong>
                    <b>
                      {duplicate && (targets[0]?.crop_id ? '裁切 · ' : '原图 · ')}
                      {issue.message}
                    </b>
                    {similarity != null && <span>相似度 {percent(similarity)}</span>}
                  </div>
                  <div className="row">
                    {duplicate && (
                      <button
                        disabled={
                          busy ||
                          rows.length < 2 ||
                          rows.length !== targets.length ||
                          rows.some(
                            ({ target: t }) => !t.source_version || (t.crop_id && !t.crop_version),
                          )
                        }
                        onClick={() => {
                          setExact(code === 'duplicate')
                          compare(rows)
                        }}
                      >
                        <Columns2 />
                        并排对比 · {rows.length} 项
                      </button>
                    )}
                    {code === 'conflict' ? (
                      <button onClick={() => locate(3, rows[0]?.row, key ?? undefined)}>
                        调解「{key}」<ArrowUpRight />
                      </button>
                    ) : group ? (
                      <button
                        onClick={() =>
                          locate(
                            1,
                            rows[0]?.row ?? p.items.find((x) => x.group_id === issue.group_id),
                          )
                        }
                      >
                        查看分组
                        <ArrowUpRight />
                      </button>
                    ) : (
                      rows.map(({ row: x, target }) => (
                        <button
                          key={x.id}
                          className="quiet"
                          onClick={() =>
                            locate(
                              review ? 4 : 2,
                              x,
                              undefined,
                              review ? (target.crop_version ?? undefined) : undefined,
                            )
                          }
                        >
                          {review ? '审阅' : '裁切'} · {x.filename}
                          {target.crop_id && x.region && ' · ' + x.region.join(', ')}
                          <ArrowUpRight />
                        </button>
                      ))
                    )}
                  </div>
                </div>
              )
            })}
          </section>
          {pairs && (
            <Compare
              {...{ pairs, exact, p, busy }}
              close={() => compare(undefined)}
              exclude={(ids) => {
                compare(undefined)
                select('all')
                // Source bytes can change independently of project.json, even on a 409.
                set(undefined)
                void exclude(
                  ids,
                  pairs.map(({ target }) => target),
                ).finally(() => retry((x) => x + 1))
              }}
            />
          )}
        </>
      )}
    </div>
  )
}
