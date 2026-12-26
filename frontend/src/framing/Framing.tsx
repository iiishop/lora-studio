import { usePanelChange } from '../Motion'
import {
  useMemo,
  useEffect,
  useLayoutEffect,
  useReducer,
  useRef,
  useState,
  type RefObject,
} from 'react'
import { single } from '../Shortcuts'
import { PanelLeft, Filter } from 'lucide-react'
import { Dialog, GroupMark } from '../common'
import { type View } from '../Materials'
import { request, endpoint, type Item, type Project } from '../projects'
import { Canvas, type DraftRect, type Memory } from './Canvas'
import { Coordinates, Inspector, group } from './Inspector'
import { normalize, pixels, type Rect } from './geometry'
import { Session, sourcePath, type Frame, type Selection, type Receipt } from './session'
export type Gate = {
  pendingFrame?: () => void
  closeActive?: (fn: () => void) => void
  leave: (fn: () => void) => void
  pending: () => boolean
  flush: () => void
}
type Props = {
  p: Project
  view: View
  gate: RefObject<Gate | null>
  accept: (p: Project) => void
  status: (v: string) => void
  back: () => void
  tell: (v: string) => void
}
function sources(items: Item[]) {
  const map = new Map<string, Item[]>()
  for (const x of items) {
    if (!map.has(x.source_id)) map.set(x.source_id, [])
    map.get(x.source_id)!.push(x)
  }
  return map
}
const matches = (x: Item, f: string) =>
  !f || (f === '?' ? !x.crop_id && !x.excluded : 'g' + group(x) === f)
export function Framing({ p, view, gate, accept, status, back, tell }: Props) {
  const all = useMemo(() => sources(p.items), [p.items])
  const groups = useMemo(() => [...new Set(p.items.map(group))], [p.items])
  const selected = p.items.find((x) => x.id === view.selected) ?? p.items[0]
  const [sid, switchTo] = useState(selected.source_id),
    [filter, set] = useState(
      matches(selected, view.cropFilter ?? '') ? (view.cropFilter ?? '') : '',
    )
  const [compact, collapse] = useState(false),
    [expanded, expand] = useState(false),
    [drawer, inspect] = useState(false)
  const [s, load] = useState<Session>(),
    [failed, fail] = useState(false),
    [refresh, reload] = useReducer((n) => n + 1, 0)
  const [review, reopen] = useReducer((n) => n + 1, 0)
  const [preview, previewState] = useState('')
  const [draft, show] = useState<DraftRect>(),
    [ratio, setRatio] = useState('原比例')
  const [form, open] = useState<'new' | 'edit'>(),
    [legacy, ask] = useState<Selection>()
  const [, update] = useReducer((n) => n + 1, 0)
  const measure = usePanelChange(compact)
  const restoreFocus = useRef(false)
  const focus = useRef<((r: Selection, smooth?: boolean) => void) | null>(null),
    rail = useRef<HTMLDivElement>(null)
  const items = all.get(sid) ?? []
  const ids = useMemo(
    () => [...all.keys()].filter((id) => all.get(id)!.some((x) => matches(x, filter))),
    [all, filter],
  )
  const memories = (view.cameras ??= new Map())
  if (!memories.has(sid))
    memories.set(sid, {
      active: selected.source_id === sid ? (selected.crop_id ?? undefined) : undefined,
    })
  const memory: Memory = memories.get(sid)!
  const active = s?.current.active
  const rows = s?.current.rows ?? [],
    row = rows.find((r) => r.crop_id === active)
  const path = sourcePath(p.id, sid)
  function retry() {
    if (s?.dirty) {
      tell('请先核对未保存修改')
      return
    }
    load(undefined)
    reload()
  }
  useEffect(() => {
    let valid = true
    fail(false)
    request<Frame>(path)
      .then((frame) => {
        if (!valid) return
        if (frame.source_id !== sid) throw Error()
        if (frame.version !== p.version) {
          // Never pair a newer frame with a stale material list.
          return request<Project>(endpoint(p.id)).then((latest) => {
            if (!valid) return
            if (
              latest.id !== p.id ||
              latest.version !== frame.version ||
              !latest.items.some((x) => x.source_id === sid)
            )
              throw Error()
            accept(latest)
            load(new Session(p.id, frame, memory.active, update, accept, latest.items))
          })
        }
        const match =
          items.find(
            (x) =>
              matches(x, filter) &&
              x.crop_id === (selected.source_id === sid ? selected.crop_id : memory.active),
          ) ?? items.find((x) => matches(x, filter))
        load(new Session(p.id, frame, match?.crop_id ?? memory.active, update, accept, items))
      })
      .catch(() => {
        if (valid) fail(true)
      })
    return () => {
      valid = false
    }
  }, [path, refresh])
  useLayoutEffect(() => {
    if (s) {
      memory.active = active
      view.selected = (items.find((x) => x.crop_id === active) ?? items[0])?.id
      view.anchor = undefined
    }
    view.cropFilter = filter
  }, [s, active, filter, p])
  useLayoutEffect(() => {
    const selectedButton = rail.current?.querySelector<HTMLElement>('[aria-current=true]')
    selectedButton?.scrollIntoView?.({ block: 'nearest' })
    if (restoreFocus.current && s) {
      document.querySelector<HTMLElement>('.viewport')?.focus()
      restoreFocus.current = false
    } else if (
      rail.current?.contains(document.activeElement) &&
      document.activeElement?.matches('.source')
    )
      selectedButton?.focus()
  }, [sid, filter, compact, expanded, s])
  const blocked = useRef(false)
  useLayoutEffect(() => {
    blocked.current = !!(form || legacy || draft)
    status(
      s?.failure
        ? '未保存 · 待核对'
        : s?.saving
          ? '保存中…'
          : s?.dirty
            ? '已修改'
            : s
              ? preview
              : '',
    )
    gate.current = {
      leave: (fn) => {
        if (form || legacy || draft) {
          tell('请先完成或取消当前操作')
          return
        }
        if (s?.failure && !document.querySelector('dialog[open]')) reopen()
        if (s)
          s.leave(() => {
            if (!blocked.current && s.frame.source_id === sid) fn()
          })
        else fn()
      },
      pending: () => !!(s?.dirty || draft || form || legacy),
      pendingFrame: () => {
        const pending = p.items.find((x) => matches(x, '?'))
        if (pending) go(pending.source_id, '?')
      },
      flush: () => s?.flush(),
    }
    return () => {
      gate.current = null
    }
  })
  function go(id: string, f = filter) {
    if (!id) return
    const change = () => {
      expand(false)
      set(f)
      inspect(false)
      if (id !== sid) {
        restoreFocus.current = !!document.activeElement?.matches('.viewport')
        load(undefined)
        fail(false)
        switchTo(id)
        show(undefined)
      } else if (f !== filter) {
        const hit = items.find((x) => matches(x, f))
        if (hit?.crop_id) s?.select(hit.crop_id)
      }
    }
    gate.current?.leave(change)
  }
  function page(n: number) {
    const i = ids.indexOf(sid)
    if (i + n >= 0 && i + n < ids.length) go(ids[i + n])
  }
  function edit(r: Selection, delay = false) {
    s!.edit(
      rows.map((v) => (v.crop_id === r.crop_id ? r : v)),
      r.crop_id,
      delay,
    )
  }
  function insert(next: Selection) {
    if (s!.leaving) return
    if (s!.frame.crops.some((c) => c.legacy_full && rows.some((r) => r.crop_id === c.crop_id)))
      ask(next)
    else s!.edit([...rows, next], next.crop_id)
  }
  function add(rect: Rect) {
    const image = { w: s!.frame.width, h: s!.frame.height }
    insert({
      crop_id: crypto.randomUUID(),
      box: normalize(rect, image),
      res: row?.res ?? 512,
      ratio: rect.w === image.w && rect.h === image.h ? '原比例' : ratio,
      from_id: row?.crop_id,
    })
  }
  function remove() {
    if (!row) return
    const result = rows.filter((r) => r !== row)
    s!.edit(result, result[Math.max(0, rows.indexOf(row) - 1)]?.crop_id)
  }
  function copy() {
    if (!row) return
    insert({ ...row, crop_id: crypto.randomUUID(), from_id: row.crop_id })
    tell('与原框重叠，拖动调整')
  }
  const railRows = useMemo(
    () =>
      ids.map((id) => {
        const entries = all.get(id)!,
          x = entries.find((x) => matches(x, filter))!,
          count = entries.filter((x) => x.crop_id).length
        const label = entries.every((x) => x.excluded)
          ? '已排除'
          : !count
            ? '待确认'
            : filter
              ? '本组 ' + entries.filter((x) => matches(x, filter)).length + ' / 共 ' + count
              : count + ' 选区'
        return (
          <button
            className="source"
            key={id}
            title={[x.filename, group(x), label].join(' · ')}
            aria-label={[x.filename, group(x), label].join(' · ')}
            aria-current={id === sid}
            onClick={() => go(id)}
          >
            <img loading="lazy" alt="" src={sourcePath(p.id, id) + '/thumbnail'} />
            <span>
              <b>{x.filename}</b>
              <small>
                <GroupMark id={x.shared ? null : x.group_id} />
                {group(x)}
              </small>
              <small>{label}</small>
            </span>
            <em>{entries.every((x) => x.excluded) ? '–' : count || '?'}</em>
          </button>
        )
      }),
    [ids, all, filter, sid, s, p.id],
  )
  const source = path + '/image?source_version=' + encodeURIComponent(s?.frame.source_version ?? '')
  // A freshly drawn original-aspect region is uncropped by definition.
  // All other effective boundaries come from the matching server geometry.
  const effective = draft?.fresh
    ? ratio === '原比例'
      ? draft
      : undefined
    : s && row
      ? s.effective(row, draft ?? pixels(row.box, { w: s.frame.width, h: s.frame.height }))
      : undefined
  const info = s && items.length > 0 && (
    <Inspector
      {...{ s, items, draft, effective, source, add, remove, copy, previewState }}
      update={edit}
      coordinates={() => !s.leaving && open('edit')}
      focus={(r, smooth) => {
        inspect(false)
        focus.current?.(r, smooth)
      }}
    />
  )
  return (
    <div
      className={'framing' + (compact ? ' slim' : '') + (expanded ? ' reveal' : '')}
      onKeyDown={(e) => {
        if (
          e.nativeEvent.isComposing ||
          document.querySelector('dialog[open]') ||
          (e.target as HTMLElement).matches('input,select,textarea') ||
          draft
        )
          return
        if (e.defaultPrevented) return
        if (
          single(e.target) &&
          !e.ctrlKey &&
          !e.metaKey &&
          !e.altKey &&
          ['j', 'k'].includes(e.key)
        ) {
          e.preventDefault()
          page(e.key === 'j' ? 1 : -1)
        }
        if (e.key === 'Escape') expand(false)
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
          e.preventDefault()
          s?.undo(e.shiftKey)
        }
      }}
    >
      <div
        ref={rail}
        className="sources"
        onKeyDown={(e) => {
          if (
            e.nativeEvent.isComposing ||
            e.defaultPrevented ||
            e.altKey ||
            e.metaKey ||
            e.ctrlKey ||
            e.target instanceof HTMLSelectElement
          )
            return
          if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
            e.preventDefault()
            page(e.key === 'ArrowUp' ? -1 : 1)
          }
        }}
      >
        <div className="rail-head">
          <button
            aria-label="素材轨折叠"
            title="素材轨折叠"
            onClick={() => {
              if (rail.current && getComputedStyle(rail.current).getPropertyValue('--overlay'))
                expand(!expanded)
              else {
                if (rail.current) measure(rail.current)
                collapse(!compact)
              }
            }}
          >
            <PanelLeft />
          </button>
          <b>源图 · {ids.length}</b>
          <label>
            <Filter />
            <select
              aria-label="筛选源图"
              value={filter}
              onChange={(e) => {
                const f = e.target.value
                const hits = [...all.keys()].filter((id) => all.get(id)!.some((x) => matches(x, f)))
                go(hits.includes(sid) ? sid : (hits[0] ?? sid), f)
              }}
            >
              <option value="">全部</option>
              <option value="?">待确认</option>
              {groups.map((g) => (
                <option value={'g' + g} key={g}>
                  {g}
                </option>
              ))}
            </select>
          </label>
        </div>
        {!ids.length && <button onClick={() => go(sid, '')}>清除筛选</button>}
        <div>{railRows}</div>
      </div>
      {s ? (
        <Canvas
          key={sid + s.frame.source_version}
          filename={items[0]?.filename ?? ''}
          caption={
            '第 ' +
            (ids.indexOf(sid) + 1) +
            ' / ' +
            ids.length +
            ' 张 · 框 ' +
            (rows.findIndex((r) => r.crop_id === active) + 1)
          }
          {...{
            s,
            memory,
            add,
            draft,
            effective,
            show,
            remove,
            page,
            focus,
            retry,
            back,
            ratio,
            setRatio,
          }}
          update={edit}
          url={source}
          coordinates={() => !s.leaving && open('new')}
          inspect={() => inspect(true)}
        />
      ) : (
        <section className="empty">
          {failed ? (
            <>
              <p>原图或项目版本不可用</p>
              <button onClick={retry}>重试</button>
              <button onClick={back}>回素材核对</button>
            </>
          ) : (
            '正在读取原图…'
          )}
        </section>
      )}
      {drawer ? (
        <Dialog drawer title="选区详情" close={() => inspect(false)}>
          <div className="body">{info}</div>
        </Dialog>
      ) : (
        <div className="inspector">{info}</div>
      )}
      {form && s && (
        <Coordinates
          image={{ w: s.frame.width, h: s.frame.height }}
          initial={
            form === 'edit' && row
              ? pixels(row.box, { w: s.frame.width, h: s.frame.height })
              : undefined
          }
          save={(rect) =>
            form === 'edit' && row
              ? edit({ ...row, box: normalize(rect, { w: s.frame.width, h: s.frame.height }) })
              : add(rect)
          }
          close={() => open(undefined)}
        />
      )}
      {legacy && s && (
        <Dialog title="已有整图" close={() => ask(undefined)}>
          <div className="body">保留整图会多生成一个样本。替换只保留新框和已有局部选区。</div>
          <footer>
            <button onClick={() => ask(undefined)}>取消</button>
            <button
              onClick={() => {
                s.edit(
                  [
                    ...rows.filter(
                      (r) => !s.frame.crops.some((c) => c.legacy_full && c.crop_id === r.crop_id),
                    ),
                    legacy,
                  ],
                  legacy.crop_id,
                )
                ask(undefined)
              }}
            >
              替换整图
            </button>
            <button
              onClick={() => {
                s.edit([...rows, legacy], legacy.crop_id)
                ask(undefined)
              }}
            >
              保留并新增
            </button>
          </footer>
        </Dialog>
      )}
      {s?.failure && <Recovery key={review} {...{ s, accept }} back={back} />}
    </div>
  )
}
function Recovery({
  s,
  accept,
  back,
}: {
  s: Session
  accept: (p: Project) => void
  back: () => void
}) {
  const [latest, set] = useState<Receipt>(),
    [busy, lock] = useState(false),
    [error, fail] = useState(false),
    [stay, hide] = useState(false)
  async function read() {
    lock(true)
    fail(false)
    try {
      const project = await request<Project>(endpoint(s.pid))
      const frame = await request<Frame>(sourcePath(s.pid, s.frame.source_id))
      if (
        project.version !== frame.version ||
        project.id !== s.pid ||
        frame.source_id !== s.frame.source_id
      )
        throw Error()
      set({ project, frame })
    } catch {
      fail(true)
    } finally {
      lock(false)
    }
  }
  const safe =
    s.failure !== 'denied' &&
    latest &&
    latest.frame.source_version === s.frame.source_version &&
    JSON.stringify(latest.frame.crops) === JSON.stringify(s.frame.crops)
  function close() {
    s.stay()
    hide(true)
  }
  if (stay)
    return (
      <button className="recovery" onClick={() => hide(false)}>
        未保存 · 核对修改
      </button>
    )
  return (
    <Dialog
      title={
        s.failure === 'conflict'
          ? '项目已在别处更新，你的修改还没保存'
          : s.failure === 'unknown'
            ? '尚未确认是否保存'
            : s.failure === 'denied'
              ? '请从本机工作台入口重新打开'
              : '选区未保存'
      }
      busy={busy}
      close={close}
    >
      <div className="body">
        本地草稿 · {s.current.rows.length} 个选区
        {s.current.rows.map((r) => (
          <p key={r.crop_id}>
            {r.box.map((x) => x.toFixed(4)).join(' · ')}　{r.ratio}　{r.res}
          </p>
        ))}
        {latest && (
          <>
            <h3>最新版本 · {latest.frame.crops.length} 个选区</h3>
            {latest.frame.crops.map((r) => (
              <p key={r.crop_id}>
                {r.box.map((x) => x.toFixed(4)).join(' · ')}　{r.ratio}　{r.res}
              </p>
            ))}
            {!safe && <p>原图或选区已变动。请复制所需坐标后使用最新版本。</p>}
          </>
        )}
        {error && <p role="alert">无法读取，请检查本机服务和源图后重试。</p>}
      </div>
      <footer>
        <button onClick={close} disabled={busy}>
          留在这里
        </button>
        {!latest && s.failure !== 'failed' && (
          <button disabled={busy} onClick={read}>
            读取最新版本
          </button>
        )}
        {(safe || s.failure === 'failed') && (
          <button
            onClick={() => {
              if (latest) {
                accept(latest.project)
                s.frame = latest.frame
              }
              s.failure = undefined
              s.flush()
            }}
          >
            重试保存
          </button>
        )}
        {(latest || error || s.failure === 'failed' || s.failure === 'denied') && (
          <button
            disabled={busy}
            onClick={() => {
              if (latest) accept(latest.project)
              s.discard(latest?.frame ?? s.frame, latest?.project.items)
              if (!latest && error) back()
            }}
          >
            {latest ? '使用最新版本' : '放弃本次修改'}
          </button>
        )}
      </footer>
    </Dialog>
  )
}
