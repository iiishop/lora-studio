import { useState, useLayoutEffect, useRef } from 'react'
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
  save: (next?: Row) => void
  plan: (scope: Scope, overwrite: boolean) => void
  locked: boolean
  dirty: boolean
  frame: () => void
}
export function Review({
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
  plan,
  locked,
  dirty,
  frame,
}: Props) {
  const [filter, set] = useState('全部'),
    [group, limit] = useState(''),
    [scope, select] = useState<Scope>('all'),
    [overwrite, replace] = useState(false)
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
  const visible = new Set(filtered)
  const list = rows.filter((x) => visible.has(x) || row === x)
  const next = list[list.indexOf(row) + 1]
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
        <select aria-label="状态筛选" value={filter} onChange={(e) => set(e.target.value)}>
          {['全部', '待打标', '已打标', '失败', '待复核', '冲突'].map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <select aria-label="分组筛选" value={group} onChange={(e) => limit(e.target.value)}>
          <option value="">全部组</option>
          {Object.keys(settings.groups).map((k) => (
            <option key={k} value={k}>
              {names.group(k)}
            </option>
          ))}
        </select>
        <div className="samples">
          {list.map((x) => (
            <button
              key={x.crop_id}
              aria-pressed={row === x}
              ref={row === x ? activeRow : undefined}
              onClick={() => choose(x)}
            >
              <img loading="lazy" src={image(project, x)} alt="" />
              <b>{names.name(x)}</b>
              <small>
                {!visible.has(x) && '固定 · '}
                {names.group(x.group)} · {states(x).filter(Boolean).join(' · ')}{' '}
                {drafts[x.crop_id] && '未保存'}
              </small>
            </button>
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
        <div className="row">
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
        <textarea
          ref={editor}
          rows={4}
          aria-label={slot + '档正文'}
          value={texts[slot] ?? ''}
          readOnly={generating(slot)}
          placeholder="只填写正文，训练时自动添加触发词"
          onChange={(e) => edit(e.target.value)}
          onKeyDown={(e) => {
            if (e.ctrlKey && e.key === 'Enter' && !e.nativeEvent.isComposing) {
              e.preventDefault()
              save(next)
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
          <button disabled={!dirty || locked} className="primary" onClick={() => save()}>
            保存当前 · Ctrl+S
          </button>
          <button disabled={locked} onClick={() => save(next)}>
            保存并下一项
          </button>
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
        <section>
          <h3>生成范围</h3>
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
          {scope === 'crop' ? (
            <small>{names.name(row)}</small>
          ) : (
            (filter !== '全部' || group) && <small>按项目模式生成，列表筛选不影响范围。</small>
          )}
          {blip && <p>BLIP 仅支持本机单档草稿。</p>}
          <button
            className="primary"
            disabled={
              locked ||
              dirty ||
              (blip && (scope === 'crop' ? slot === '长' : ['长', '混合'].includes(settings.mode)))
            }
            onClick={() => plan(scope, overwrite)}
          >
            核对打标范围
          </button>
        </section>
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
    </>
  )
}
