import { useLayoutEffect, useRef, useState, useMemo, memo, type KeyboardEvent } from 'react'
import {
  Check,
  FolderInput,
  FolderOpen,
  RefreshCw,
  Images,
  Pencil,
  Layers,
  ImageOff,
} from 'lucide-react'
import { single } from './Shortcuts'
import { Count, useIndicator } from './Motion'
import { Dialog, GroupMark } from './common'
import {
  endpoint,
  invalidWord,
  wordHelp,
  key,
  type Item,
  type Project,
  type Draft,
  type Change,
} from './projects'
export type View = {
  comparison?: import('./training/Compare').Comparison
  positions?: number[]
  conflictKey?: string
  reviewVersion?: string
  cropFilter?: string
  cameras?: Map<string, import('./framing/Canvas').Memory>
  selected?: string
  filter?: string
  anchor?: string
  offset?: number
}
type Props = {
  p: Project
  d: Draft
  word: string
  view: View
  busy: boolean
  edit: (c: Change) => void
  health?: () => void
  start: (path: string) => void
}
function title(x: Item) {
  return x.shared ? '公共源图' : x.source_group || x.word || '主素材集'
}
function Thumb({ src, eager = false }: { src: string; eager?: boolean }) {
  const [failed, fail] = useState(false)
  return failed ? (
    <button className="missing" onClick={() => fail(false)}>
      <ImageOff />
      重试预览
    </button>
  ) : (
    <img src={src} alt="" loading={eager ? 'eager' : 'lazy'} onError={() => fail(true)} />
  )
}
const preview = (p: Project, x: Item) =>
  endpoint(p.id) +
  '/items/' +
  encodeURIComponent(x.id) +
  '/thumbnail?v=' +
  encodeURIComponent(p.version)
function Word({ label, value, set }: { label: string; value: string; set: (s: string) => void }) {
  return (
    <label>
      {label}
      <input
        value={value}
        onChange={(e) => set(e.target.value)}
        aria-invalid={invalidWord(value)}
      />
      {invalidWord(value) ? <span role="alert">{wordHelp}</span> : <small>清空将去掉这个词</small>}
    </label>
  )
}
const Tile = memo(function Tile({
  src,
  row: x,
  active,
  dirty,
}: {
  src: string
  row: Item
  active: boolean
  dirty: boolean
}) {
  return (
    <div className="tile" data-active={active}>
      <div className="picture">
        <Thumb src={src} />
        {active && <Check />}
        {x.excluded && <small>已排除</small>}
      </div>
      <button
        data-id={x.id}
        aria-label={(x.region ? '选区 ' + x.region.join(', ') + ' ' : '') + x.filename}
        title={x.filename}
        tabIndex={active ? 0 : -1}
        aria-pressed={active}
      >
        <span>
          {dirty ? '• ' : ''}
          {x.region ? '选区 · ' : ''}
          {x.filename.length > 28
            ? x.filename.slice(0, 14) + '…' + x.filename.slice(-10)
            : x.filename}
        </span>
      </button>
    </div>
  )
})
function groupRows(rows: Item[]) {
  const groups = new Map<string, Item[]>()
  for (const x of rows) {
    const id = x.shared
      ? 'shared'
      : x.group_id
        ? 'group-' + x.group_id
        : 'other-' + (x.source_group || x.word)
    if (!groups.has(id)) groups.set(id, [])
    groups.get(id)!.push(x)
  }
  return [...groups.values()].sort((a, b) => Number(b[0].shared) - Number(a[0].shared))
}
export function Materials(props: Props) {
  const { p, start, busy } = props
  return (
    <>
      <div className="row">
        <h1>素材导入与分组</h1>
        {!!p.items.length && (
          <>
            <button onClick={props.health} disabled={busy}>
              体检
            </button>
            <small>
              {new Set(p.items.map((x) => x.source_id)).size} 原图 ·{' '}
              {p.items.filter((x) => x.crop_id && !x.excluded).length} 选区 ·{' '}
              {p.items.filter((x) => x.excluded).length} 排除
            </small>
          </>
        )}
        {!!p.items.length && (
          <>
            {p.last_root && (
              <button disabled={busy} onClick={() => start(p.last_root)}>
                <RefreshCw />
                再次导入
              </button>
            )}
            <button disabled={busy} onClick={() => start('')}>
              <FolderInput />
              导入源图
            </button>
          </>
        )}
      </div>
      {p.items.length ? (
        <Grid {...props} />
      ) : (
        <div className="empty">
          <Images size={40} />
          <h2>将源图加入「{p.name}」</h2>
          <p>
            平铺图片归主素材集。
            <br />
            一级文件夹分组时，根图和 _base 归公共源图。
          </p>
          <button className="primary" disabled={busy} onClick={() => start('')}>
            <FolderOpen />
            选择源图目录
          </button>
          <small>PNG · JPEG · WebP · BMP · TIFF</small>
        </div>
      )}
    </>
  )
}
function Grid({ p, d, word, view, busy, edit }: Props) {
  const [filter, filterBy] = useState(view.filter || '全部')
  const [id, select] = useState(view.selected)
  const [drawer, show] = useState(false)
  const [group, choose] = useState<Item>()
  const indicator = useIndicator(filter)
  const list = useRef<HTMLDivElement>(null)
  const included = useMemo(() => p.items.filter((x) => !x.excluded).length, [p])
  const groups = useMemo(
    () =>
      groupRows(p.items.filter((x) => filter === '全部' || x.excluded === (filter === '已排除'))),
    [p, filter],
  )
  const rows = useMemo(() => groups.flat(), [groups])
  const x = rows.find((a) => a.id === id) || rows.find((a) => !a.excluded) || rows[0]
  const [narrow, resize] = useState(
    () => window.matchMedia?.('(max-width:59.99rem),(max-height:29.99rem)').matches || false,
  )
  useLayoutEffect(() => {
    const mq = window.matchMedia?.('(max-width:59.99rem),(max-height:29.99rem)')
    const change = () => {
      const focus = document.activeElement
      const input = focus instanceof HTMLInputElement && focus.closest('.inspection') ? focus : null
      const at = input?.selectionStart
      const index = Array.from(document.querySelectorAll('.inspection input')).indexOf(input!)
      resize(mq.matches)
      show(!!input && mq.matches)
      if (input)
        requestAnimationFrame(() => {
          const next = document.querySelectorAll<HTMLInputElement>('.inspection input')[index]
          next?.focus()
          if (at != null && next?.type === 'text') next.setSelectionRange(at, at)
        })
    }
    mq?.addEventListener('change', change)
    return () => mq?.removeEventListener('change', change)
  }, [])
  useLayoutEffect(() => {
    const selected = p.items.find((a) => a.id === id)
    if (selected && !rows.includes(selected)) filterBy(selected.excluded ? '已排除' : '参与训练')
    else if (x) {
      view.selected = x.id
      view.filter = filter
      if (x.id !== id) select(x.id)
    }
  }, [p, rows, id, x, view, filter])
  useLayoutEffect(() => {
    const el = list.current!,
      main = el.closest('main')!
    const anchor = Array.from(el.querySelectorAll<HTMLElement>('[data-id]')).find(
      (a) => a.dataset.id === view.anchor,
    )
    if (anchor)
      main.scrollTop +=
        anchor.getBoundingClientRect().top - main.getBoundingClientRect().top - (view.offset || 0)
    const remember = () => {
      const top = main.getBoundingClientRect().top
      const left = el.getBoundingClientRect().left + 32
      let first: HTMLElement | undefined | null
      for (let delta = 24; !first && delta < main.clientHeight; delta += 64)
        first = document
          .elementFromPoint?.(left, top + delta)
          ?.closest('.tile')
          ?.querySelector<HTMLElement>('[data-id]')
      if (first) {
        view.anchor = first.dataset.id
        view.offset = first.getBoundingClientRect().top - top
      } else if (!main.scrollTop) view.anchor = undefined
    }
    main.addEventListener('scroll', remember)
    return () => main.removeEventListener('scroll', remember)
  }, [view, p])
  useLayoutEffect(() => {
    if (view.anchor) return
    list.current
      ?.querySelector<HTMLElement>('[aria-pressed=true]')
      ?.scrollIntoView?.({ block: 'nearest' })
  }, [p, view])
  function move(e: KeyboardEvent) {
    const tile = (e.target as HTMLElement).closest<HTMLElement>('[data-id]')
    if (
      !tile ||
      e.nativeEvent.isComposing ||
      e.metaKey ||
      e.ctrlKey ||
      e.altKey ||
      e.defaultPrevented
    )
      return
    const i = rows.findIndex((r) => r.id === tile.dataset.id)
    // Each group starts a new grid row, including after a short final row.
    function vertical(direction: -1 | 1, cols: number) {
      let start = 0
      for (let g = 0; g < groups.length; g++) {
        const end = start + groups[g].length
        if (i < end) {
          const col = (i - start) % cols
          const next = i - col + direction * cols
          if (next >= start && next < end) return Math.min(next + col, end - 1)
          const adjacent = groups[g + direction]
          if (!adjacent) return i
          if (direction === 1) return end + Math.min(col, adjacent.length - 1)
          const lastWidth = ((adjacent.length - 1) % cols) + 1
          return start - lastWidth + Math.min(col, lastWidth - 1)
        }
        start = end
      }
      return i
    }
    const to: Record<string, number> = {
      Home: 0,
      End: rows.length - 1,
      ArrowLeft: i - 1,
      ArrowRight: i + 1,
    }
    if (single(tile)) {
      to.j = i + 1
      to.k = i - 1
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      const cols = getComputedStyle(tile.closest('.tiles')!).gridTemplateColumns.split(' ').length
      to[e.key] = vertical(e.key === 'ArrowDown' ? 1 : -1, cols)
    }
    if (e.key in to) {
      e.preventDefault()
      const n = Math.min(rows.length - 1, Math.max(0, to[e.key]))
      select(rows[n].id)
      list.current?.querySelectorAll<HTMLElement>('[data-id]')[n].focus()
    }
  }
  const groupWord = (a: Item) =>
    String(d[key('groups', a.group_id || '', 'word')]?.value ?? a.group_word)
  function inspector(a: Item) {
    const change = (
      field: 'shared' | 'word' | 'excluded',
      value: string | boolean,
      label: string,
    ) =>
      edit({
        scope: 'items',
        id: a.id,
        field,
        value,
        label:
          [a.source_group, a.filename, a.region?.join(', '), a.id.slice(-6)]
            .filter(Boolean)
            .join(' · ') +
          ' ' +
          label,
      })
    const shared = Boolean(d[key('items', a.id, 'shared')]?.value ?? a.shared)
    const excluded = Boolean(d[key('items', a.id, 'excluded')]?.value ?? a.excluded)
    const value = String(d[key('items', a.id, 'word')]?.value ?? a.word)
    const pending =
      shared !== a.shared ||
      value !== a.word ||
      groupWord(a) !== a.group_word ||
      Object.values(d).some((c) => ['task_type', 'trigger'].includes(c.field))
    return (
      <div className="inspection">
        <div className="picture">
          <Thumb key={preview(p, a)} src={preview(p, a)} eager />
        </div>
        <b>{a.filename}</b>
        <details>
          <summary>来源详情 · {a.source_group || '根目录或 _base'}</summary>
          <p>部件　{a.parts.join(' · ') || '无'}</p>
          {a.region && <code>选区 {a.region.join(', ')}</code>}
        </details>
        <div>
          <small>当前归属</small>
          <h3>{title({ ...a, shared, word: value })}</h3>
        </div>
        {word && a.group_id && a.shared && (
          <button disabled={busy} onClick={() => choose(a)}>
            编辑原组词
          </button>
        )}
        <div className="prefix">
          <small>生效前缀</small>
          <code>{a.prefix || '无'}</code>
          {pending && <small>有修改，保存后核对</small>}
        </div>
        <fieldset disabled={busy}>
          {word && (
            <>
              <label className="toggle">
                <input
                  type="checkbox"
                  checked={shared}
                  onChange={() => change('shared', !shared, '公共源图')}
                />
                {shared ? '公共源图 · 取消恢复原词' : '设为公共源图'}
              </label>
              {!shared && (
                <Word
                  label={'单项' + word + '词'}
                  value={value}
                  set={(v) => change('word', v, '单项词')}
                />
              )}
            </>
          )}
          <div>
            <label className="toggle">
              <input
                type="checkbox"
                checked={excluded}
                onChange={() => change('excluded', !excluded, '排除')}
              />
              {excluded ? '已排除 · 取消恢复参与' : '从新工作台排除，保留原图'}
            </label>
            <small className="warn">旧版 Tk 训练仍会使用这些图片</small>
          </div>
        </fieldset>
      </div>
    )
  }
  return (
    <>
      <div className="toolbar">
        <div className="tabs" ref={indicator}>
          <i hidden className="marker" />
          {['全部', '参与训练', '已排除'].map((s, i) => (
            <button
              key={s}
              aria-pressed={filter === s}
              onClick={() => {
                select(undefined)
                view.anchor = undefined
                filterBy(s)
              }}
            >
              {s} <Count n={[p.items.length, included, p.items.length - included][i]} />
            </button>
          ))}
        </div>
        {narrow && x && <button onClick={() => show(true)}>查看所选</button>}
        <details>
          <summary>上次来源</summary>
          <code>{p.last_root || '旧项目未记录'}</code>
        </details>
      </div>
      <p>
        {word
          ? '全局触发词 + ' + word + '词 · 公共源图只用全局词'
          : '来源分组 · 仅用于整理，所有图片只用全局词'}
      </p>
      {!included && <p className="warn">当前没有参与项，请从「已排除」恢复或导入新图。</p>}
      <div
        ref={list}
        onKeyDown={move}
        onClick={(e) => {
          const tile = (e.target as HTMLElement).closest<HTMLElement>('[data-id]')
          if (tile) {
            select(tile.dataset.id)
            if (narrow) show(true)
          }
        }}
      >
        {!rows.length && <p>此筛选下暂无素材</p>}
        {groups.map((g) => {
          const a = g[0]
          return (
            <section className="group" key={a.id}>
              <div className="row">
                <Layers />
                <h2>
                  <GroupMark id={a.shared ? null : a.group_id} />
                  {title(a)}
                </h2>
                <small>
                  <Count n={g.filter((x) => !x.excluded).length} /> 项参与
                </small>
                <code>
                  {g.every((x) => x.prefix === a.prefix) ? a.prefix || '无前缀' : '前缀因图而异'}
                </code>
                {word && !a.shared && a.group_id && (
                  <button className="quiet" disabled={busy} onClick={() => choose(a)}>
                    <Pencil />
                    编辑组词
                  </button>
                )}
              </div>
              <div className="tiles">
                {g.map((r) => (
                  <Tile
                    key={r.id}
                    src={preview(p, r)}
                    row={r}
                    active={x === r}
                    dirty={['word', 'excluded', 'shared'].some((f) => d[key('items', r.id, f)])}
                  />
                ))}
              </div>
            </section>
          )
        })}
      </div>
      {x &&
        (narrow ? (
          drawer && (
            <Dialog drawer title="所选素材" close={() => show(false)}>
              {inspector(x)}
            </Dialog>
          )
        ) : (
          <aside>
            <h2>所选素材</h2>
            {inspector(x)}
          </aside>
        ))}
      {group && (
        <Dialog title={'编辑组词 · ' + group.source_group} close={() => choose(undefined)}>
          <div className="body">
            <Word
              label={word + '词'}
              value={groupWord(group)}
              set={(v) =>
                edit({
                  scope: 'groups',
                  id: group.group_id!,
                  field: 'word',
                  value: v,
                  label: group.source_group + ' · 组词',
                })
              }
            />
            <p>
              本组共 {p.items.filter((a) => a.group_id === group.group_id).length}{' '}
              项，保留单图手改。关闭后仍需保存更改。
            </p>
          </div>
          <footer>
            <button onClick={() => choose(undefined)}>返回素材</button>
          </footer>
        </Dialog>
      )}
    </>
  )
}
