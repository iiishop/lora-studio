import { useContext } from 'react'
import { HardwareContext } from './health/Hardware'
import type { Profile } from './projects'

export function support(m: Profile) {
  const c = m.capabilities
  if (!c) return m.status === 'template' ? '仅模板 · 尚无训练适配器' : '已内置最佳实践'
  return (
    [c.export && '导出', c.dry_run && '演练', c.train && '本机实训'].filter(Boolean).join(' · ') ||
    '仅模板'
  )
}

export function ModelCards({
  models,
  selected,
  choose,
}: {
  models: Profile[]
  selected?: Profile
  choose: (id: string) => void
}) {
  const hardware = useContext(HardwareContext)?.profile.data
  const gpu = hardware?.gpu
  return (
    <>
      <div className="models" role="radiogroup" aria-label="基模型">
        {models.map((m) => {
          const memory = m.memory
          const tier =
            memory &&
            gpu &&
            Object.entries(memory.tiers)
              .filter(([gb]) => Number(gb) * 1024 <= gpu.total_mib + 256)
              .some(([, size]) => size > 0)
          const fits =
            tier &&
            gpu &&
            memory &&
            gpu.free_mib - Math.max(1024, Math.ceil(gpu.total_mib * 0.12)) >= memory.vram_mib
          return (
            <label key={m.id}>
              <input
                type="radio"
                name="model"
                checked={selected === m}
                onChange={() => choose(m.id)}
              />
              <b>{m.name}</b>
              {memory && (
                <span data-fit={!!fits}>
                  {hardware?.mock ? '模拟 · ' : ''}
                  {!gpu ? '显存未知' : fits ? '可试跑' : '不建议'}
                </span>
              )}
              {memory && (
                <small>
                  {m.architecture} · 约 {memory.vram_mib / 1024} GiB 起
                </small>
              )}
              <small>{support(m)}</small>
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
