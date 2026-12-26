import { GroupMark } from '../common'
import { useState, useLayoutEffect, useRef } from 'react'
import { Bulk, type Revision } from './Bulk'
import { single, mod } from '../Shortcuts'
import { useIndicator } from '../Motion'
import { Crop, Undo2 } from 'lucide-react'
import { Transcript } from './Controls'
import {
  complete,
  entries,
  image,
  reason,
  required,
  slots,
  type Row,
  type State,
  type Settings,
  type Slot,
  type catalog,
  type Edit,
  type Scope,
} from './model'

type Props = {
  messageSaved: string
  focusEditor: boolean
  state: State
  row: Row
  settings: Settings
  names: ReturnType<typeof catalog>
  drafts: Record<string, Edit>
  preview?: Row
  slot: Slot
  pick: (s: Slot) => void
  choose: (r: Row) => void
  update: (s: Settings) => void
  edit: (text: string) => void
  undo?: () => void
  save: (next?: Row) => Promise<boolean>
  ready: boolean
  settingsDirty: boolean
  revision?: Revision
  batch: (revision: Revision, skips: number) => void
  open: boolean
  toggle: (open: boolean) => void
  plan: (
    scope: Scope,
    overwrite: boolean,
    subset?: { group: string; crop_ids: string[]; slot: Slot },
  ) => void
  locked: boolean
  dirty: boolean
  frame: () => void
}
export function Review({
  messageSaved,
  focusEditor,
  state,
  row,
  settings,
  names,
  drafts,
  preview,
  slot,
  pick,
  choose,
  update,
  edit,
  undo,
  save,
  ready,
  settingsDirty,
  revision,
  batch,
  open,
  toggle,
  plan,
  locked,
  dirty,
  frame,
}: Props) {
  const [filter, set] = useState('全部'),
    [group, limit] = useState(''),
    [scope, select] = useState<Scope>('all'),
    [overwrite, replace] = useState(false)
  const [checked, check] = useState<string[]>([])
  const marker = useIndicator(slot)
  const { rows, job, project } = state
  const failed = new Set(
    entries(state)
      .filter((e) => e.status === 'failed' && e.slot !== 'terms')
      .map((e) => e.crop_id + '/' + e.crop_version),
  )
  function states(x: Row) {
    return [
      complete(x, state.settings) ? '已打标' : '待打标',
      failed.has(x.crop_id + '/' + x.crop_version) && '失败',
      !!x.review.length && '待复核',
      x.blocked && '冲突',
    ]
  }
  const activeRow = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    const active = activeRow.current
    if (!active) return
    const reveal = () => active.scrollIntoView?.({ block: 'nearest' })
    reveal()
    window.addEventListener('resize', reveal)
    return () => window.removeEventListener('resize', reveal)
  }, [row.crop_id, filter, group])
  const editor = useRef<HTMLTextAreaElement>(null)
  useLayoutEffect(() => {
    if (!focusEditor || !editor.current) return
    editor.current.focus({ preventScroll: true })
    editor.current.scrollIntoView?.({ block: 'center' })
  }, [focusEditor])
  const filtered = rows.filter(
    (x) => (!group || group === x.group) && (filter === '全部' || states(x).includes(filter)),
  )
  useLayoutEffect(() => {
    check([])
  }, [project.version, slot])
  useLayoutEffect(() => {
    replace(false)
  }, [project.version, slot, row.crop_id, row.crop_version, row.group, group, filter])
  const targets = filtered.filter((r) => !checked.length || checked.includes(r.crop_id))
  const range =
    (group ? names.group(group) : filter === '全部' ? '全项目' : '全部组') +
    ' ' +
    filtered.length +
    ' 框 · ' +
    filter +
    (checked.length ? ' · 勾选 ' + targets.length + ' 框' : '')
  const restricted = !!checked.length || !!group || filter !== '全部'
  const visible = new Set(filtered)
  const list = rows.filter((x) => visible.has(x) || row === x)
  const next = list[list.indexOf(row) + 1]
  const summary = useRef<HTMLSelectElement>(null)
  const caret = useRef(new Map<string, number>())
  const fieldKey = JSON.stringify([row.crop_id, row.crop_version, slot])
  const [returnTo, restore] = useState<{ summary: boolean; success: boolean }>()
  const saving = useRef(false)
  async function advance() {
    if (locked || saving.current || generating(slot)) return
    const trigger = document.activeElement
    saving.current = true
    const ok = await save(next)
    saving.current = false
    if ([trigger, document.body, null].includes(document.activeElement))
      restore({ summary: ok && !next, success: ok })
  }
  useLayoutEffect(() => {
    if (!returnTo) return
    restore(undefined)
    const field = editor.current
    if (returnTo.summary) {
      summary.current?.focus()
      return
    }
    if (!field) return
    field.focus({ preventScroll: true })
    const pos =
      (!returnTo.success || drafts[row.crop_id] ? caret.current.get(fieldKey) : undefined) ??
      field.value.length
    field.setSelectionRange(pos, pos)
    if (pos === field.value.length) field.scrollTop = field.scrollHeight
    field.parentElement?.scrollIntoView?.({ block: 'center' })
  }, [returnTo])
  const texts = { ...row.texts, ...drafts[row.crop_id]?.texts }
  const generating = (s: Slot) =>
    job?.entries.some(
      (e) =>
        e.crop_id === row.crop_id &&
        e.crop_version === row.crop_version &&
        e.slot === s &&
        ['queued', 'running'].includes(e.status),
    )
  const count = rows.filter((x) => complete(x, state.settings)).length
  const blip = state.endpoint?.backend === 'blip'
  return (
    <>
      <div className="label-list filter-list">
        <h3>
          已打标 {count} · 待打标 {rows.length - count}
        </h3>
        <select
          ref={summary}
          aria-label="状态筛选"
          value={filter}
          onChange={(e) => {
            check([])
            set(e.target.value)
          }}
        >
          {['全部', '待打标', '已打标', '失败', '待复核', '冲突'].map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <select
          aria-label="分组筛选"
          value={group}
          onChange={(e) => {
            check([])
            limit(e.target.value)
          }}
        >
          <option value="">全部组</option>
          {Object.keys(settings.groups).map((k) => (
            <option key={k} value={k}>
              {names.group(k)}
            </option>
          ))}
        </select>
        <small>{range}</small>
        <button
          className="bulk-open"
          disabled={locked || settingsDirty || !targets.length}
          onClick={() => toggle(true)}
        >
          批量操作
        </button>
        {settingsDirty && <small className="warn">先保存项目设置再批量操作</small>}
        {!!checked.length && <button onClick={() => check([])}>清除勾选</button>}
        {!filtered.length && <small>没有匹配项，请调整筛选</small>}
        <div
          className="samples"
          onKeyDown={(e) => {
            if (
              e.defaultPrevented ||
              e.nativeEvent.isComposing ||
              e.altKey ||
              e.ctrlKey ||
              e.metaKey
            )
              return
            const k = e.key
            if (
              !['ArrowDown', 'ArrowUp'].includes(k) &&
              !(single(e.target) && ['j', 'k'].includes(k))
            )
              return
            e.preventDefault()
            const x = list[list.indexOf(row) + (['j', 'ArrowDown'].includes(k) ? 1 : -1)]
            if (x) {
              choose(x)
              queueMicrotask(() => activeRow.current?.focus())
            }
          }}
        >
          {list.map((x) => (
            <div key={x.crop_id} className="sample-choice">
              {visible.has(x) && (
                <input
                  aria-label={'勾选 ' + names.name(x)}
                  type="checkbox"
                  checked={checked.includes(x.crop_id)}
                  onChange={(e) =>
                    check(
                      e.target.checked
                        ? [...checked, x.crop_id]
                        : checked.filter((id) => id !== x.crop_id),
                    )
                  }
                />
              )}
              <button
                aria-pressed={row === x}
                ref={row === x ? activeRow : undefined}
                onClick={() => {
                  replace(false)
                  choose(x)
                }}
              >
                <img loading="lazy" src={image(project, x)} alt="" />
                <b>
                  <GroupMark id={x.group} />
                  {names.name(x)}
                </b>
                <small>
                  {!visible.has(x) && '固定 · '}
                  {names.group(x.group)} · {states(x).filter(Boolean).join(' · ')}{' '}
                  {drafts[x.crop_id] && '未保存'}
                </small>
              </button>
            </div>
          ))}
        </div>
      </div>
      <div className="label-center editing">
        <div className="row">
          <h2>
            {names.group(row.group)} · {names.name(row)}
          </h2>
          <button className="quiet" onClick={frame}>
            <Crop />
            修改裁切
          </button>
        </div>
        <img
          className="proof"
          key={row.crop_version + row.crop_id}
          src={image(project, row)}
          alt={names.name(row)}
        />
        <div className="row tabs" ref={marker}>
          <i className="marker" />
          {slots.map((s) => (
            <button key={s} aria-pressed={slot === s} onClick={() => pick(s)}>
              {s}{' '}
              {generating(s)
                ? '生成中'
                : drafts[row.crop_id]?.texts[s] !== undefined
                  ? '已改'
                  : !texts[s]
                    ? '缺档'
                    : ''}
            </button>
          ))}
          <button
            className="quiet"
            disabled={undo === undefined || generating(slot)}
            onClick={undo}
          >
            <Undo2 />
            撤销
          </button>
        </div>
        <div className="review-entry">
          <small className="save-receipt" role="status">
            {messageSaved}
          </small>
          <textarea
            ref={editor}
            onSelect={(e) => caret.current.set(fieldKey, e.currentTarget.selectionStart)}
            rows={4}
            aria-label={slot + '档正文'}
            value={texts[slot] ?? ''}
            readOnly={generating(slot)}
            placeholder="只填写正文，训练时自动添加触发词"
            onChange={(e) => {
              caret.current.set(fieldKey, e.target.selectionStart)
              edit(e.target.value)
            }}
            onKeyDown={(e) => {
              if (
                (e.ctrlKey || e.metaKey) &&
                !e.altKey &&
                e.key === 'Enter' &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault()
                if (!e.repeat) void advance()
              }
            }}
          />
          {preview && required(settings).some((k) => preview.errors[k]) && (
            <small className="warn">
              {required(settings)
                .filter((k) => preview.errors[k])
                .map((k) => k + '档 · ' + reason(preview.errors[k]))
                .join('　')}
            </small>
          )}
          {row.review.length > 0 && (
            <p className="warn">
              请对照画面复核 ·{' '}
              {row.review.map((t) => (t === 'stale_crop' ? reason(t) : t)).join('、')}
            </p>
          )}
          <div className="row">
            {settingsDirty && <small className="warn">将一并保存项目设置</small>}
            <button
              disabled={(!drafts[row.crop_id] && !settingsDirty) || locked}
              onClick={() => save()}
            >
              保存当前 · {mod}+S
            </button>
            <button
              className={ready ? '' : 'primary'}
              disabled={locked || generating(slot)}
              onClick={advance}
            >
              {next ? '保存并下一项' : '保存并完成'}
            </button>
          </div>
        </div>
      </div>
      <div className="label-side">
        <h2>训练全文</h2>
        <p>
          生效前缀　<b>{row.prefix}</b>
        </p>
        <label>
          项目标注模式
          <select
            value={settings.mode}
            onChange={(e) => update({ ...settings, mode: e.target.value as Settings['mode'] })}
          >
            {[...slots, '混合'].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        {state.label_percent != null ? (
          <p>纯标签比例 · {state.label_percent}%</p>
        ) : (
          <label className="row">
            <input
              type="checkbox"
              checked={settings.label_line}
              onChange={(e) => update({ ...settings, label_line: e.target.checked })}
            />
            每图追加纯标签候选行 · {rows.length} 图
          </label>
        )}
        <details>
          <summary>生成范围</summary>
          <select
            aria-label="生成范围"
            value={scope}
            onChange={(e) => {
              select(e.target.value as Scope)
              replace(false)
            }}
          >
            <option value="all">打标全部未标注</option>
            <option value="group">仅打标 · {names.group(row.group)}</option>
            <option value="crop">重打当前选区 · {slot}档</option>
          </select>
          {scope === 'group' && (
            <label className="row">
              <input
                type="checkbox"
                checked={overwrite}
                onChange={(e) => replace(e.target.checked)}
              />
              覆盖已有
            </label>
          )}
          {dirty && <small className="warn">请先保存全部修改，再生成标注。</small>}
          {scope === 'crop' && !restricted ? (
            <small>{names.name(row)}</small>
          ) : (
            restricted && <small>请在批量操作中按组重打，或清除筛选。</small>
          )}
          {blip && <p>BLIP 仅支持本机单档草稿。</p>}
          <button
            disabled={
              locked ||
              dirty ||
              restricted ||
              (blip && (scope === 'crop' ? slot === '长' : ['长', '混合'].includes(settings.mode)))
            }
            onClick={() => plan(scope, overwrite)}
          >
            核对打标范围
          </button>
        </details>
        <h3>
          候选行 {preview?.lines.length} {dirty && <small className="warn">未保存</small>}
        </h3>
        {preview &&
          (preview.lines.length ? (
            <Transcript
              key={preview.lines.join('\n')}
              title="训练全文"
              text={preview.lines.join('\n')}
            />
          ) : (
            <p>补齐 {required(settings).join('、')} 档后预览完整候选行</p>
          ))}
      </div>
      {open && (
        <Bulk
          {...{ state, rows: targets, slot, names, drafts, range, revision, dirty, locked }}
          close={() => toggle(false)}
          save={(r, n) => {
            toggle(false)
            batch(r, n)
          }}
          regenerate={(group, crop_ids, overwrite) => {
            toggle(false)
            plan('group', overwrite, { group, crop_ids, slot })
          }}
        />
      )}
    </>
  )
}
