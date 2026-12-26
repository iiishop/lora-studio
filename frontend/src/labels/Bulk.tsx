import { useRef, useState, useEffect } from 'react'
import { Dialog } from '../common'
import { endpoint, request, Problem } from '../projects'
import { reason, type State, type Slot, type Row, type Edit, type catalog } from './model'

export type Change = { row: Row; before: string; after: string; hits: number; lines: string[] }
export type Revision = { slot: Slot; changes: Change[] }
type Preview = {
  changes: Change[]
  skipped: Record<string, number>
  omit: string[]
  needle: string
}
type Props = {
  state: State
  rows: Row[]
  slot: Slot
  names: ReturnType<typeof catalog>
  drafts: Record<string, Edit>
  range: string
  revision?: Revision
  close: () => void
  save: (plan: Revision, skips: number) => void
  regenerate: (group: string, ids: string[], overwrite: boolean) => void
  dirty: boolean
  locked: boolean
}
export const editsFor = ({ slot, changes }: Revision): Edit[] =>
  changes.map(({ row, after }) => ({
    crop_id: row.crop_id,
    crop_version: row.crop_version,
    texts: { [slot]: after },
  }))
export function Bulk({
  state,
  rows,
  slot,
  names,
  drafts,
  range,
  revision,
  close,
  save,
  regenerate,
  dirty,
  locked,
}: Props) {
  const [mode, set] = useState('查找替换'),
    [first, left] = useState(''),
    [second, right] = useState('')
  const [preview, show] = useState<Preview>(),
    [redo, restore] = useState<Preview>()
  const [progress, report] = useState(''),
    [error, fail] = useState(''),
    [overwrite, replace] = useState(false)
  const generation = useRef(0)
  useEffect(
    () => () => {
      generation.current++
    },
    [],
  )
  const find = mode === '查找替换',
    reverse = mode === '撤回上次',
    send = mode === '按组重打'
  const group = rows[0]?.group
  const blipLong = state.endpoint?.backend === 'blip' && slot === '长'
  const blocked = blipLong || dirty || !group || rows.some((r) => r.group !== group)
  const selected = preview?.changes.filter((c) => !preview.omit.includes(c.row.crop_id)) ?? []
  function clear() {
    show(undefined)
    restore(undefined)
    fail('')
    replace(false)
  }
  function history(forward: boolean) {
    if (forward && redo) {
      show(redo)
      restore(undefined)
    }
    if (!forward && preview) {
      restore(preview)
      show(undefined)
    }
  }
  async function check() {
    const id = ++generation.current
    clear()
    const skipped: Record<string, number> = {}
    const changes: Change[] = []
    const saved = new Map(revision?.changes.map((c) => [c.row.crop_id, c]))
    const skip = (key: string) => {
      skipped[key] = (skipped[key] ?? 0) + 1
    }
    try {
      report('核对中…')
      for (const [i, row] of rows.entries()) {
        const before = row.texts[slot] ?? '',
          prior = saved.get(row.crop_id)
        if (drafts[row.crop_id]) {
          skip('未保存')
          continue
        }
        if (row.blocked) {
          skip('冲突锁定')
          continue
        }
        if (row.review.includes('stale_crop')) {
          skip('裁切已变')
          continue
        }
        if (!before.trim()) {
          skip('空档')
          continue
        }
        if (
          reverse &&
          (!prior ||
            prior.after !== before ||
            prior.row.crop_version !== row.crop_version ||
            prior.row.prefix !== row.prefix ||
            prior.row.group !== row.group)
        ) {
          skip('不在上次范围或已变更')
          continue
        }
        const parts = find ? before.split(first) : []
        const after = (
          reverse ? prior!.before : find ? parts.join(second) : first + before + second
        ).trim()
        if (after === before) {
          skip('无变化')
          continue
        }
        if (!after) {
          skip('正文将为空')
          continue
        }
        report('核对 ' + (i + 1) + ' / ' + rows.length)
        const edit = {
          crop_id: row.crop_id,
          crop_version: row.crop_version,
          texts: { [slot]: after },
        }
        const result = await request<{ state: State }>(
          endpoint(state.project.id) + '/labels/preview',
          { version: state.project.version, edit },
        )
        if (id !== generation.current) return
        const current = result.state.rows.find((r) => r.crop_id === row.crop_id)
        if (
          result.state.project.id !== state.project.id ||
          result.state.project.version !== state.project.version ||
          current?.crop_version !== row.crop_version ||
          current.group !== row.group ||
          current.prefix !== row.prefix
        )
          throw new Problem('stale_crop')
        if (current.texts[slot] !== after) throw new Problem('invalid_response')
        if (current.errors[slot] || Object.values(current.errors).includes('duplicate')) {
          skip('校验失败')
          continue
        }
        changes.push({
          row,
          before,
          after,
          hits: find ? parts.length - 1 : reverse ? 1 : Number(!!first) + Number(!!second),
          lines: current.lines,
        })
      }
      show({ changes, skipped, omit: [], needle: find ? first : '' })
    } catch (e) {
      if (id === generation.current) fail(reason(e) + ' · 未写入，请返回核对。')
    } finally {
      if (id === generation.current) report('')
    }
  }
  return (
    <Dialog title="批量操作" close={close} focusTitle>
      <div
        className="body bulk"
        onKeyDown={(e) => {
          if (
            !e.nativeEvent.isComposing &&
            !e.repeat &&
            (e.ctrlKey || e.metaKey) &&
            e.key.toLowerCase() === 'z' &&
            !(e.target instanceof HTMLInputElement)
          ) {
            e.preventDefault()
            history(e.shiftKey)
          }
        }}
      >
        <b>
          {range} · {slot}档
        </b>
        {send && group && !blocked && (
          <p>
            {names.group(group)} · {rows.length} 框 · {Object.keys(state.skipped).length} 项未参与
          </p>
        )}
        <fieldset disabled={!!progress || locked}>
          <div className="row">
            {[
              '查找替换',
              '加前后缀',
              '按组重打',
              ...(revision?.slot === slot ? ['撤回上次'] : []),
            ].map((v) => (
              <button
                key={v}
                aria-pressed={mode === v}
                onClick={() => {
                  set(v)
                  left('')
                  right('')
                  clear()
                }}
              >
                {v}
              </button>
            ))}
          </div>
          {send ? (
            <>
              <p>仅派发本组所选裁切的{slot}档。下一步核对发送目标与费用。</p>
              <label className="row">
                <input
                  type="checkbox"
                  checked={overwrite}
                  onChange={(e) => replace(e.target.checked)}
                />
                覆盖已有正文
              </label>
              {blocked && (
                <p className="warn">
                  {blipLong ? 'BLIP 不支持长档。' : '请先保存所有草稿，并筛选或勾选同一组的选区。'}
                </p>
              )}
              <button
                disabled={blocked}
                onClick={() =>
                  regenerate(
                    group,
                    rows.map((r) => r.crop_id),
                    overwrite,
                  )
                }
              >
                核对重打范围
              </button>
            </>
          ) : (
            <>
              {!reverse && (
                <div className="bulk-pair">
                  <label>
                    {find ? '查找' : '前缀'}
                    <input
                      value={first}
                      onChange={(e) => {
                        left(e.target.value)
                        clear()
                      }}
                    />
                  </label>
                  <label>
                    {find ? '替换为' : '后缀'}
                    <input
                      value={second}
                      onChange={(e) => {
                        right(e.target.value)
                        clear()
                      }}
                    />
                  </label>
                </div>
              )}
              <small>
                {reverse
                  ? '仅恢复与上次结果一致的正文'
                  : find
                    ? '区分大小写，按字面匹配' + (second ? '' : ' · 删除命中内容')
                    : '自行加入分隔符'}{' '}
                · 仅改正文，触发词与纯标签行保持原样
              </small>
              <div className="row">
                <button disabled={!reverse && !(find ? first : first || second)} onClick={check}>
                  预览改词
                </button>
                <button disabled={!preview} onClick={() => history(false)}>
                  撤销预览
                </button>
                <button disabled={!redo} onClick={() => history(true)}>
                  重做
                </button>
              </div>
            </>
          )}
        </fieldset>
        {progress && <p role="status">{progress}</p>}
        {error && <p role="alert">{error}</p>}
        {preview && (
          <>
            <p>
              跳过 {rows.length - selected.length} 框 {rows.length > selected.length && '·'}{' '}
              {Object.entries(preview.skipped)
                .map(([reason, n]) => reason + ' ' + n)
                .join(' · ')}{' '}
              {preview.omit.length > 0 && '手动取消 ' + preview.omit.length}
            </p>
            {preview.changes.map(({ row, before, after, lines }) => (
              <section key={row.crop_id}>
                <label className="row">
                  <input
                    type="checkbox"
                    checked={!preview.omit.includes(row.crop_id)}
                    onChange={(e) =>
                      show({
                        ...preview,
                        omit: e.target.checked
                          ? preview.omit.filter((x) => x !== row.crop_id)
                          : [...preview.omit, row.crop_id],
                      })
                    }
                  />
                  包含 {names.group(row.group)} · {names.name(row)}
                </label>
                <p>
                  原文　
                  {preview.needle
                    ? before.split(preview.needle).map((part, i) => (
                        <span key={i}>
                          {i > 0 && <mark>{preview.needle}</mark>}
                          {part}
                        </span>
                      ))
                    : before}
                </p>
                <p className="ok">改为　{after}</p>
                <details>
                  <summary>训练全文</summary>
                  <pre>{lines.join('\n') || '尚需补齐项目所需档位'}</pre>
                </details>
              </section>
            ))}
          </>
        )}
      </div>
      <footer>
        <button onClick={close}>返回审阅</button>
        {!send && (
          <button
            className="primary"
            disabled={!selected.length || locked}
            onClick={() => save({ slot, changes: selected }, rows.length - selected.length)}
          >
            应用到 {selected.length} 框 · {selected.reduce((n, c) => n + c.hits, 0)} 处
          </button>
        )}
      </footer>
    </Dialog>
  )
}
