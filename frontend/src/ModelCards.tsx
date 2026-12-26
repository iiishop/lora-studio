import { useContext } from 'react'
import { HardwareContext } from './health/Hardware'
import type { Profile } from './projects'

export function support(m: Profile, enabled = m.dry_run_available) {
  const c = m.capabilities
  if (!c) return m.status === 'template' ? '仅模板 · 尚无训练适配器' : '已内置最佳实践'
  return (
    [c.export && '导出', c.dry_run && enabled && '演练', c.train && '本机实训']
      .filter(Boolean)
      .join(' · ') || '仅模板'
  )
}

export function ModelCards({
  models,
  selected,
  current,
  dryRun,
  choose,
}: {
  models: Profile[]
  selected?: Profile
  current?: Profile
  dryRun?: boolean
  choose: (id: string) => void
}) {
  const hardware = useContext(HardwareContext)?.profile.data
  return (
    <>
      <div className="models" role="radiogroup" aria-label="基模型">
        {models.map((m) => {
          const memory = m.memory
          const plan = hardware?.plans?.[m.id]
          const fits = plan?.level === 'trial'
          return (
            <label key={m.id}>
              <input
                type="radio"
                name="model"
                checked={selected === m}
                onChange={() => choose(m.id)}
              />
              <b>
                {m.name}
                {current === m && ' · 当前'}
              </b>
              {memory && (
                <span data-fit={!!fits}>
                  {hardware?.mock ? '模拟 · ' : ''}
                  {!plan || plan.level === 'unknown' ? '显存未知' : fits ? '可试跑' : '不建议'}
                </span>
              )}
              {memory && (
                <small>
                  {m.architecture} ·{' '}
                  {plan
                    ? plan.res + ' px · 约 ' + (plan.required_mib / 1024).toFixed(1) + ' GiB'
                    : '基准 ' + memory.vram_mib / 1024 + ' GiB'}
                </small>
              )}
              <small>{support(m, dryRun)}</small>
            </label>
          )
        })}
      </div>
      {selected?.caption_advice && (
        <p key={selected.id} className="caption-tip">
          标注建议 · {selected.caption_advice}
        </p>
      )}
    </>
  )
}
