import { GroupMark } from '../common'
import { useState, useLayoutEffect, useRef } from 'react'
import { BookOpenText, ScanSearch, TriangleAlert } from 'lucide-react'
import { Dialog } from '../common'
import { Terms, Transcript } from './Controls'
import {
  image,
  slots,
  type Row,
  type State,
  type Settings,
  type Slot,
  type Message,
  type catalog,
} from './model'

type Props = {
  conflictKey?: string
  state: State
  settings: Settings
  row: Row
  group: string
  word: string
  names: ReturnType<typeof catalog>
  update: (s: Settings) => void
  choose: (group: string, id?: string) => void
  slot: Slot
  pick: (s: Slot) => void
  extract: () => void
  locked: boolean
  preview?: { state: State; messages: Message[] }
}

export function resolve(
  s: Settings,
  c: State['conflicts'][number],
  action: 'keep' | 'remove' | 'exclude' | 'share',
  id?: string,
) {
  const next = structuredClone(s)
  for (const { group, term } of c.owners) {
    if ((action === 'keep' && group === id) || (action === 'remove' && group !== id)) continue
    next.groups[group].terms = next.groups[group].terms.filter((t) => t !== term)
  }
  const term = c.owners[0].term
  if (action === 'exclude') next.excluded.push(term)
  if (action === 'share') next.groups.shared.terms.push(term)
  return next
}

export function Library({
  conflictKey,
  state,
  settings,
  row,
  group,
  word,
  names,
  update,
  choose,
  slot,
  pick,
  extract,
  locked,
  preview,
}: Props) {
  const target = useRef<HTMLDetailsElement>(null)
  useLayoutEffect(() => {
    if (target.current) {
      target.current.querySelector('summary')?.focus()
      target.current.scrollIntoView?.({ block: 'center' })
    }
  }, [conflictKey])
  const [open, show] = useState(false)
  const [undo, remember] = useState<{ before: Settings; after: Settings }>()
  const groups = settings.groups,
    current = groups[group],
    common = groups.shared,
    shared = group === 'shared'
  const samples = state.rows.filter((x) => x.group === group)
  const refs = samples.filter((x) => current.refs.includes(x.crop_id))
  const conflicts = preview?.state.conflicts ?? state.conflicts
  const relevant = (g: string) => conflicts.filter((c) => c.owners.some((o) => o.group === g))
  const warnings = Object.assign(
    Object.create(null),
    Object.fromEntries(
      relevant(group).flatMap((c) =>
        c.owners
          .filter((o) => o.group === group)
          .map((o) => [
            o.term,
            '另见 ' +
              c.owners
                .filter((o) => o.group !== group)
                .map((o) => names.group(o.group))
                .join('、'),
          ]),
      ),
    ),
  )
  const blip = state.endpoint?.backend === 'blip'
  function patch(g: string, data: Partial<typeof current>) {
    update({ ...settings, groups: { ...groups, [g]: { ...groups[g], ...data } } })
  }
  function adjust(
    c: (typeof conflicts)[number],
    action: Parameters<typeof resolve>[2],
    id?: string,
  ) {
    const after = resolve(settings, c, action, id)
    remember({ before: settings, after })
    update(after)
  }
  const prompt = preview?.messages.map((m) => m.role + '\n' + m.content).join('\n\n')
  return (
    <>
      <div className="label-list">
        <h3>参考范围</h3>
        {Object.entries(groups).map(([id, g]) => (
          <button key={id} aria-pressed={group === id} onClick={() => choose(id)}>
            <b>
              <GroupMark id={id} />
              {names.group(id)}
            </b>
            <small>
              {g.refs.length} 参考 · {g.terms.length} 词{' '}
              {relevant(id).length > 0 && <span className="warn">{relevant(id).length} 冲突</span>}
            </small>
          </button>
        ))}
      </div>
      <div className="label-center">
        <div className="row">
          <BookOpenText />
          <h2>{names.group(group)} · 参考裁切</h2>
          <small>{refs.length} 已选</small>
        </div>
        <div className="row previews">
          {refs.map((x) => (
            <button
              key={x.crop_id}
              title={names.name(x)}
              aria-pressed={row.crop_id === x.crop_id}
              onClick={() => choose(group, x.crop_id)}
            >
              <img loading="lazy" src={image(state.project, x)} alt={names.name(x)} />
            </button>
          ))}
        </div>
        <div className="row">
          <button disabled={!samples.length} onClick={() => show(true)}>
            选择参考图
          </button>
          <button disabled={!refs.length || locked || blip} onClick={extract}>
            <ScanSearch />
            预打标提词
          </button>
        </div>
        {refs.length > 0 && locked && settings !== state.settings && (
          <small>请先保存准备设置，再预打标提词。</small>
        )}
        {!samples.length && <small>暂无本组裁切图，可手动加词。</small>}
        {open && (
          <Dialog title={'选择参考图 · ' + names.group(group)} close={() => show(false)}>
            <div className="body">
              {samples.map((x) => (
                <label className="row ref" key={x.crop_id}>
                  <input
                    type="checkbox"
                    checked={current.refs.includes(x.crop_id)}
                    onChange={(e) => {
                      patch(group, {
                        refs: e.target.checked
                          ? [...current.refs, x.crop_id]
                          : current.refs.filter((id) => id !== x.crop_id),
                      })
                      choose(group, x.crop_id)
                    }}
                  />
                  <img loading="lazy" src={image(state.project, x)} alt="" />
                  {names.name(x)} · {x.vision.join(' × ')}
                </label>
              ))}
            </div>
            <footer>
              <button onClick={() => show(false)}>完成选择</button>
            </footer>
          </Dialog>
        )}
        <section>
          <h2>特征词库</h2>
          <p>
            帮助模型描述可见特征，也能使用库外词。
            {Object.keys(groups).length > 1 && '专属词默认只属于一个' + (word || '组') + '。'}
          </p>
          {state.candidates
            .filter((c) => c.group === group)
            .map((c) => {
              const used = current.terms.includes(c.term) || common.terms.includes(c.term)
              return (
                <div className="row candidate" key={c.term}>
                  <b>{c.term}</b>
                  <small
                    title={state.rows
                      .filter((x) => c.sources.includes(x.crop_id))
                      .map(names.name)
                      .join('、')}
                  >
                    {c.sources.length} 图 ·{' '}
                    {c.scope === 'scene'
                      ? '场景词不可采纳'
                      : used
                        ? '已采纳'
                        : c.scope === 'shared'
                          ? '建议共享'
                          : '建议本组'}
                  </small>
                  {c.scope !== 'scene' && !used && (
                    <>
                      {!shared && (
                        <button onClick={() => patch(group, { terms: [...current.terms, c.term] })}>
                          加入本组
                        </button>
                      )}
                      <button onClick={() => patch('shared', { terms: [...common.terms, c.term] })}>
                        加入共享
                      </button>
                    </>
                  )}
                </div>
              )
            })}
          <Terms
            key={group}
            label={shared ? '共享参考' : '专属词'}
            values={current.terms}
            warnings={warnings}
            change={(terms) => patch(group, { terms })}
          />
          {conflicts.length > 0 && (
            <div className="disputed">
              <div className="row">
                <TriangleAlert />
                处理 {conflicts.length} 个冲突 · 受影响组暂停正式打标
              </div>
              {conflicts.map((c) => (
                <details
                  ref={c.key === conflictKey ? target : undefined}
                  key={c.key}
                  open={c.key === conflictKey || c.owners.some((o) => o.group === group)}
                >
                  <summary>归一结果 · {c.key}</summary>
                  {c.owners.map((o) => (
                    <div key={o.group} className="row">
                      <b>
                        {names.group(o.group)} · {o.term}
                      </b>
                      <button disabled={!preview} onClick={() => adjust(c, 'keep', o.group)}>
                        仅留此组 · 移除其余 {c.owners.length - 1} 组
                      </button>
                      <button disabled={!preview} onClick={() => adjust(c, 'remove', o.group)}>
                        从此组移除
                      </button>
                    </div>
                  ))}
                  <div className="row">
                    <button disabled={!preview} onClick={() => adjust(c, 'share')}>
                      转共享参考
                    </button>
                    <button disabled={!preview} onClick={() => adjust(c, 'exclude')}>
                      设为公共排除项
                    </button>
                  </div>
                </details>
              ))}
            </div>
          )}
          {undo && undo.after === settings && (
            <button onClick={() => update(undo.before)}>撤销调解</button>
          )}
          <details>
            <summary>公共排除 · {settings.excluded.length}</summary>
            <p>从推荐中排除，模型仍可能输出这些词。</p>
            <Terms
              label="排除词"
              values={settings.excluded}
              change={(excluded) => update({ ...settings, excluded })}
            />
          </details>
        </section>
        <section>
          <h2>自然语言指导</h2>
          <p>只核对画面内可见特征</p>
          {(shared ? ['shared'] : ['shared', group]).map((id) => (
            <label key={id}>
              {id === 'shared' ? '项目指导' : names.group(id) + '指导'}
              <textarea
                rows={3}
                placeholder="默认不戴帽子，别把背景道具当成衣服"
                value={groups[id].notes}
                onChange={(e) => patch(id, { notes: e.target.value })}
              />
            </label>
          ))}
        </section>
      </div>
      <div className="label-side">
        <h2>请求 Prompt</h2>
        <small>仅本地预览，未发送</small>
        {blip ? (
          <p>BLIP 不读取提示词。请切换视觉 API 或手工补全。</p>
        ) : !samples.length ? (
          <p>选择有裁切图的组以预览请求</p>
        ) : (
          <>
            <select
              aria-label="预览选区"
              value={row.crop_id}
              onChange={(e) => choose(group, e.target.value)}
            >
              {samples.map((x) => (
                <option key={x.crop_id} value={x.crop_id}>
                  {names.name(x)}
                </option>
              ))}
            </select>
            <div className="row">
              {slots.map((s) => (
                <button key={s} aria-pressed={slot === s} onClick={() => pick(s)}>
                  {s}
                </button>
              ))}
              <small>{row.vision.join(' × ')}</small>
            </div>
            <p>
              训练时添加 <b>{row.prefix}</b>
            </p>
            {prompt && <Transcript key={prompt} title="请求 Prompt" text={prompt} />}
          </>
        )}
      </div>
    </>
  )
}
