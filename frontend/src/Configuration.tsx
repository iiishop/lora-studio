import { useState } from 'react'
import { Defaults } from './common'
import {
  variant,
  metadata,
  invalidWord,
  wordHelp,
  type Registry,
  type Project,
  type Draft,
  type Change,
  type Info,
} from './projects'
export function Configuration({
  p,
  d,
  registry: { tasks, models },
  edit,
  busy,
  go,
}: {
  p: Project
  d: Draft
  registry: Registry
  edit: (c: Change) => void
  busy: boolean
  go: () => void
}) {
  const [editing, enable] = useState(!p.trigger || Object.values(d).some((x) => x.scope === 'project'))
  const info = metadata(p, d)
  const task = tasks.find((t) => t.id === info.task_type)
  const labels: Record<keyof Info, string> = {
    name: '项目名称',
    task_type: '训练类型',
    base_model: '基模型',
    trigger: '全局触发词',
  }
  const changed = info.task_type !== p.task_type || info.base_model !== p.base_model
  return (
    <section className="config">
      <div className="row">
        <h1>项目与配置</h1>
        <button disabled={busy} onClick={() => enable(!editing)}>
          {editing ? '收起编辑' : '编辑'}
        </button>
        <button disabled={busy} className="primary" onClick={go}>
          {p.items.length ? '查看素材' : '导入素材'}
        </button>
      </div>
      <div className="panel">
        <h3>存储位置</h3>
        <code>{p.directory}</code>
        <p>改名不会移动项目文件。请避免同时在旧版编辑。</p>
      </div>
      <fieldset disabled={busy}>
        {(Object.keys(labels) as (keyof Info)[]).map((field) => {
          const options = field === 'task_type' ? tasks : field === 'base_model' ? models : null
          const set = (value: string) =>
            edit({ scope: 'project', field, id: p.id, value, label: labels[field] })
          return (
            <label key={field}>
              {labels[field]}
              {editing ? (
                options ? (
                  <select value={info[field]} onChange={(e) => set(e.target.value)}>
                    {options.map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.name}
                        {x.status === 'template' ? ' · 仅模板' : ''}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input value={info[field]} onChange={(e) => set(e.target.value)} />
                )
              ) : (
                <b>{options?.find((x) => x.id === info[field])?.name || info[field] || '未填写'}</b>
              )}
            </label>
          )
        })}
      </fieldset>
      {!info.name.trim() && <p role="alert">请填写项目名称</p>}
      {(!info.trigger.trim() || invalidWord(info.trigger)) && (
        <p role="alert">请补充全局触发词。{wordHelp}</p>
      )}
      {changed && <p className="warn">保存后按所选类型和模型重算快照，模板快照为空。</p>}
      {(info.trigger !== p.trigger || info.task_type !== p.task_type) && !!p.items.length && (
        <p className="warn">
          影响 {p.items.length} 项。当前前缀示例「{p.items[0].prefix}」，预计「{info.trigger}」
          {variant(task) && ' + 可选' + variant(task) + '词'}，保存后逐图核对。
        </p>
      )}
      <Defaults title="已保存的默认参数快照" values={p.defaults} />
    </section>
  )
}
