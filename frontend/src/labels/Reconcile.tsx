import { Dialog } from '../common'
import { active, catalog, slots, type Edit, type Settings, type State } from './model'

// A draft can only move forward if its saved inputs are identical. Never rebase
// by filename, or carry a reference across a crop version change.
export function recover(
  base: State,
  latest: State,
  drafts: Record<string, Edit>,
  settings?: Settings,
) {
  const rows = new Map(latest.rows.map((x) => [x.crop_id, x]))
  const safe = new Map(
    base.rows
      .filter((old) => {
        const r = rows.get(old.crop_id)
        return (
          r &&
          r.crop_version === old.crop_version &&
          r.group === old.group &&
          r.prefix === old.prefix
        )
      })
      .map((x) => [x.crop_id, x]),
  )
  const edits: Record<string, Edit> = {}
  for (const [id, d] of Object.entries(drafts)) {
    const old = safe.get(id),
      row = rows.get(id)
    if (!old || !row || d.crop_version !== row.crop_version) continue
    const texts: Edit['texts'] = {}
    for (const k of slots) {
      if (d.texts[k] !== undefined && row.texts[k] === old.texts[k]) texts[k] = d.texts[k]
    }
    if (Object.keys(texts).length) edits[id] = { ...d, texts }
  }
  const unchanged =
    safe.size === latest.rows.length &&
    safe.size === base.rows.length &&
    JSON.stringify(latest.settings) === JSON.stringify(base.settings)
  return { edits, settings: unchanged ? settings : undefined }
}
export function Reconcile({
  base,
  latest,
  drafts,
  settings,
  close,
  accept,
}: {
  base: State
  latest: State
  drafts: Record<string, Edit>
  settings?: Settings
  close: () => void
  accept: (edits: Record<string, Edit>, settings?: Settings) => void
}) {
  const safe = recover(base, latest, drafts, settings)
  const names = catalog(base.project)
  const rows = new Map(latest.rows.map((r) => [r.crop_id, r]))
  return (
    <Dialog title="核对其他窗口的修改" close={close}>
      <div className="body">
        <p>仅保留裁切、归属与原正文一致的草稿。变更项请先复制，继续后将采用最新版本。</p>
        {base.rows
          .filter((r) => drafts[r.crop_id])
          .map((r) => (
            <section key={r.crop_id}>
              <h3>{names.name(r)}</h3>
              {slots
                .filter((k) => drafts[r.crop_id].texts[k] !== undefined)
                .map((k) => (
                  <div key={k}>
                    <b>
                      {k}档 ·{' '}
                      {safe.edits[r.crop_id]?.texts[k] !== undefined
                        ? '可恢复'
                        : '已变化，无法恢复'}
                    </b>
                    <p>草稿　{drafts[r.crop_id].texts[k] || '空'}</p>
                    <p>最新　{rows.get(r.crop_id)?.texts[k] || '空或已移除'}</p>
                  </div>
                ))}
            </section>
          ))}
        {settings && (
          <p>准备设置 · {safe.settings ? '可恢复' : '设置或裁切已变化，请返回复制草稿'}</p>
        )}
        {active(latest.job) && <p>其他窗口正在执行任务，完成后再核对草稿。</p>}
      </div>
      <footer>
        <button data-first onClick={close}>
          返回草稿
        </button>
        <button
          disabled={active(latest.job) || (!safe.settings && !Object.keys(safe.edits).length)}
          onClick={() => accept(safe.edits, safe.settings)}
        >
          保留可恢复的草稿
        </button>
      </footer>
    </Dialog>
  )
}
