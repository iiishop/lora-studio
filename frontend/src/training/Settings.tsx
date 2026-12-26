import { ModelCards, support } from '../ModelCards'
import { PackageDialog } from './PackageDialog'
import { Advisor } from '../health/Hardware'
import { useState, useLayoutEffect, useRef } from 'react'
import { RotateCcw, SlidersHorizontal } from 'lucide-react'
import { Dialog, Directory } from '../common'
import type { Profile, Project } from '../projects'
import { mode, type Field, type Params } from './model'
import type { TrainingState } from './useTraining'

function Control({
  f,
  values,
  edit,
  error,
  defaults,
  disabled,
}: {
  f: Field
  values: Params
  edit: (patch: Params) => void
  error?: string
  defaults: Params
  disabled: boolean
}) {
  const k = f.key,
    v = values[k],
    initial = defaults[k]
  const [picking, pick] = useState(false)
  const text = String(v ?? '')
  const change = (value: string | boolean) => edit({ [k]: value })
  return (
    <div className={'train-field ' + (f.type === 'directory' ? 'wide' : '')}>
      {f.type === 'directory' ? (
        <Directory
          label={f.label}
          value={text}
          set={change}
          busy={disabled || picking}
          picking={picking}
          onPick={pick}
        />
      ) : (
        <label>
          {f.label}
          {f.unit ? ' · ' + f.unit : ''}
          {f.type === 'select' ? (
            <select
              disabled={disabled}
              value={text}
              aria-invalid={!!error}
              onChange={(e) => change(e.target.value)}
            >
              {f.options?.map((o) => (
                <option key={o}>{o}</option>
              ))}
            </select>
          ) : f.type === 'boolean' ? (
            <input
              disabled={disabled}
              type="checkbox"
              checked={v === true}
              onChange={(e) => change(e.target.checked)}
            />
          ) : (
            <input
              disabled={disabled}
              autoComplete="off"
              aria-invalid={!!error}
              value={text}
              onChange={(e) => change(e.target.value)}
            />
          )}
        </label>
      )}
      <div className="row">
        {error && <span role="alert">{error}</span>}
        {f.min != null && (
          <small>
            {f.min} – {f.max ?? '∞'}
          </small>
        )}
        {initial != null && (
          <small>
            推荐{' '}
            {typeof initial === 'boolean' ? (initial ? '开启' : '关闭') : String(initial) || '留空'}
          </small>
        )}
        {initial != null && String(initial) !== text && (
          <button
            className="quiet"
            disabled={disabled}
            onClick={() => edit({ [k]: initial })}
            aria-label={'恢复' + f.label}
          >
            <RotateCcw />
            恢复
          </button>
        )}
      </div>
    </div>
  )
}

export function Settings({
  p,
  t,
  models,
  errors,
  inspect,
  go,
}: {
  p: Project
  t: TrainingState
  models: Profile[]
  inspect: (action: 'preview' | 'export') => void
  errors: Record<string, string>
  go: (n: number) => void
}) {
  const s = t.snapshot!,
    model = models.find((m) => m.id === s.model_id),
    fields = model?.fields ?? []
  const [preview, show] = useState<string>()
  const [selection, select] = useState<string[]>()
  useLayoutEffect(() => select(undefined), [s.version])
  const opener = useRef<HTMLButtonElement | null>(null)
  const empty = (s.recommendation?.count ?? s.included) === 0
  const [advanced, open] = useState(false)
  const candidate = models.find((m) => m.id === preview)
  const template = model?.status === 'template'
  const advancedFields = fields.filter((f) => f.advanced)
  const changed = (f: Field) =>
    s.recommended[f.key] != null && String(t.values[f.key]) !== String(s.recommended[f.key])
  const diff = fields.filter((f) => changed(f) && f.type !== 'directory' && f.key !== 'base')
  const advice = s.recommendation
  const manual = (f: Field) => String(t.values[f.key]) !== String(s.params[f.key])
  const pending = fields.filter(manual)
  function apply(keys: string[]) {
    const chosen = diff.filter((f) => keys.includes(f.key))
    if (chosen.length)
      t.applyRecommendation(Object.fromEntries(chosen.map((f) => [f.key, s.recommended[f.key]])))
    select(undefined)
  }
  function review(quick: boolean) {
    const safe = diff.filter((f) => !manual(f)).map((f) => f.key)
    if (quick && safe.length === diff.length) apply(safe)
    else select(safe)
  }
  function openPackage(button: HTMLButtonElement, action: 'preview' | 'export') {
    opener.current = button
    inspect(action)
  }
  function closePackage() {
    t.dismiss()
    requestAnimationFrame(() => opener.current?.focus())
  }
  const disabled = t.locked || !!t.resume
  const summary = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (t.report && summary.current) {
      summary.current.scrollTop = 0
      if (window.innerWidth < 960) summary.current.scrollIntoView?.({ block: 'start' })
    }
  }, [t.report])
  function group(list: Field[]) {
    return [...new Set(list.map((f) => f.group))].map((title) => (
      <div className="field-group" key={title}>
        <h3>{title}</h3>
        {list
          .filter((f) => f.group === title)
          .map((f) => (
            <Control
              key={f.key}
              f={f}
              values={t.values}
              defaults={s.recommended}
              error={errors[f.key]}
              edit={t.edit}
              disabled={t.locked || (!!t.resume && f.key !== 'steps' && f.type !== 'directory')}
            />
          ))}
      </div>
    ))
  }
  const report = t.report
  const order = { error: 0, warning: 1, skipped: 2, ok: 3 }
  const skipped = report?.checks.filter((c) => c.level === 'skipped') ?? []
  const passed = report?.checks.filter((c) => c.level === 'ok' && c.key !== 'output') ?? []
  const labels = { error: '无法启动', warning: '请核对', skipped: '演练未检查', ok: '已通过' }
  return (
    <div className="train-columns">
      <div className="train-stack">
        <div className="train-card">
          <div className="row">
            <h2>{model?.name ?? s.model_id}</h2>
            <button
              className="quiet"
              disabled={disabled || t.running}
              onClick={() => show(model?.id ?? '')}
            >
              {template ? '选择可执行模型' : '更换基模型'}
            </button>
            {t.canDry && t.canTrain && !template && (
              <label className="row">
                <input
                  type="checkbox"
                  disabled={disabled}
                  checked={t.dry}
                  onChange={(e) => t.mode(e.target.checked)}
                />
                演练 dry_run
              </label>
            )}
          </div>
          {template ? (
            <p className="warn">仅模板 · 尚无训练适配器</p>
          ) : !t.canTrain ? (
            <p className="warn">
              {t.canDry ? mode(true) : '演练未启用 · 启动时添加 --allow-dry-run'} · 实训需独立环境
            </p>
          ) : (
            <p className={t.dry ? 'warn' : ''}>{mode(t.dry)}</p>
          )}
          {model?.caption_advice && (
            <p className="caption-tip">标注建议 · {model.caption_advice}</p>
          )}
          {model?.capabilities?.export && (
            <>
              <div className="row">
                <b>{model.engine_ref?.id}</b>
                <button
                  disabled={disabled || t.running}
                  onClick={(e) => {
                    openPackage(e.currentTarget, 'preview')
                  }}
                >
                  {t.busy === 'preview' ? '读取中…' : '预览配置'}
                </button>
                <button
                  disabled={disabled || t.running || empty}
                  onClick={(e) => {
                    openPackage(e.currentTarget, 'export')
                  }}
                >
                  {t.busy === 'export' ? '导出中…' : '导出配置包'}
                </button>
              </div>
              <details>
                <summary>环境依赖与导出文件</summary>
                <p>
                  {model.engine_ref?.version} · {model.dependencies?.join('、')}
                </p>
                <p>{model.exports?.join(' · ')}</p>
              </details>
            </>
          )}
          {model && <Advisor {...{ p, t, model }} />}
          {t.resume && (
            <div className="row">
              <b>
                续自 {t.resume.run_id} · 第 {t.resume.step} 步
              </b>
              <button disabled={t.locked} onClick={t.reset}>
                取消续训
              </button>
              <p>沿用原参数，请核对累计目标步数及输出位置。数据兼容性将在预检时核对。</p>
            </div>
          )}
        </div>
        {fields.length ? (
          <>
            <div className="train-card">
              <div className="row">
                <h2>基础参数</h2>
                <button disabled={disabled || empty || !diff.length} onClick={() => review(true)}>
                  智能推荐参数
                </button>
                <button
                  className="quiet"
                  disabled={disabled || empty}
                  onClick={() => review(false)}
                >
                  查看推荐差异
                </button>
              </div>
              {empty ? (
                <p className="reason">默认预设 · 补齐样本后重新推荐</p>
              ) : (
                advice && (
                  <details className="reason">
                    <summary>
                      推荐依据 · {s.recommended.res} px 显存估算 · {advice.mock && '模拟硬件 · '}
                      {advice.count} 张{advice.epochs != null && ' · 约 ' + advice.epochs + ' 轮'} ·{' '}
                      {
                        {
                          trial: diff.length ? '推荐档可试跑' : '可试跑',
                          avoid: '不建议本机训练',
                          unknown: '显存未知',
                        }[advice.level]
                      }
                    </summary>
                    {advice.reasons.map((r) => (
                      <p key={r}>{r}</p>
                    ))}
                  </details>
                )
              )}
              {t.undoRecommendation && (
                <button className="quiet" disabled={disabled} onClick={t.undoRecommendation}>
                  撤销推荐
                </button>
              )}
              {!empty && (
                <small role="status">
                  {diff.length ? '可更新 ' + diff.length + ' 项' : '已匹配推荐值'} ·
                  保留输出目录与底模路径
                </small>
              )}
              <details>
                <summary>查看受影响样本 · 全局触发词 {p.trigger}</summary>
                {p.items
                  .filter((x) => !x.excluded)
                  .map((x) => (
                    <p key={x.id}>
                      {x.filename} · {x.prefix}
                    </p>
                  ))}
                <button onClick={() => go(4)}>核对训练全文</button>
              </details>
              {group(fields.filter((f) => !f.advanced))}
            </div>
            {!!advancedFields.length && (
              <details
                className="train-card"
                open={advanced}
                onToggle={(e) => open(e.currentTarget.open)}
              >
                <summary>
                  高级参数 · 已改 {advancedFields.filter(changed).length} 项 ·{' '}
                  {advancedFields.filter((f) => errors[f.key]).length} 处错误
                </summary>
                {group(advancedFields)}
              </details>
            )}
          </>
        ) : (
          <div className="train-card">
            {template ? (
              '尚未提供参数'
            ) : (
              <>
                暂无法加载参数<button onClick={() => location.reload()}>重试</button>
              </>
            )}
          </div>
        )}
      </div>
      <div className="train-stack checks">
        <div className="train-card">
          <div className="row">
            <SlidersHorizontal />
            <h2>训练概览</h2>
          </div>
          <p>
            {model?.name} · {template ? '仅模板' : model ? support(model, t.canDry) : '未知能力'}
          </p>
          <div className="metrics">
            <span>
              参与源图 <b>{s.sources}</b>
            </span>
            <span>
              有效裁切 <b>{s.included}</b>
            </span>
          </div>
          <p>
            排除 {s.excluded} 项 · {p.trigger}
          </p>
          {empty ? (
            <p className="warn">请先导入源图、裁切并审阅标注，再导出或运行。</p>
          ) : (
            <small>项目参数快照 · 推荐值按当前类型和 {s.included} 个可用样本提供</small>
          )}
        </div>
        <div className="train-card" ref={summary}>
          <h2>训练预检</h2>
          {!report ? (
            <p>
              {template
                ? '请先选择可执行模型'
                : empty
                  ? '暂无有效裁切，仅可预览配置。'
                  : !t.canTrain && !t.canDry
                    ? '请预览配置，核对数据与外部训练依赖。'
                    : '运行预检以核对标注、资源和输出目录。'}
            </p>
          ) : (
            <>
              <p>
                {mode(t.dry)} · 纳入 {report.included} · 排除 {report.excluded}
              </p>
              <p>
                {report.sample_count
                  ? '预计生成 ' + report.sample_count + ' 张样张'
                  : '本次不生成样张'}
              </p>

              {report.checks
                .filter((c) => c.level === 'warning' || c.level === 'error')
                .sort((a, b) => order[a.level] - order[b.level])
                .map((c, i) => {
                  const n = /conflict|term/.test(c.key)
                    ? 3
                    : /caption|label/.test(c.key)
                      ? 4
                      : /crop|items/.test(c.key)
                        ? 2
                        : /source|empty|sample|data/.test(c.key)
                          ? 1
                          : undefined
                  return (
                    <div className="check-row" key={c.key + i}>
                      <b
                        role={c.level === 'error' ? 'alert' : undefined}
                        className={c.level === 'warning' ? 'warn' : ''}
                      >
                        {labels[c.level]}
                      </b>{' '}
                      {c.message}
                      {n != null && c.level === 'error' && (
                        <button className="quiet" onClick={() => go(n)}>
                          去修正
                        </button>
                      )}
                    </div>
                  )
                })}
              {report.checks.some((c) => c.level === 'warning') &&
                !report.checks.some((c) => c.level === 'error') && (
                  <label className="row">
                    <input
                      type="checkbox"
                      checked={t.ack}
                      onChange={(e) => t.agree(e.target.checked)}
                    />
                    已了解风险，继续
                  </label>
                )}
              {!!skipped.length && (
                <div className="check-row">
                  <b>演练未检查</b>
                  <p>{skipped.map((c) => c.message.replace(/^演练未检查/, '')).join('、')}</p>
                </div>
              )}
              {report.output_dir && (
                <div className="check-row">
                  <b>输出位置</b>
                  <div>
                    <code>{report.output_dir}</code>
                  </div>
                </div>
              )}
              {!!passed.length && (
                <details>
                  <summary className="ok">已通过 {passed.length} 项</summary>
                  {passed.map((c, i) => (
                    <p key={c.key + i}>{c.message}</p>
                  ))}
                </details>
              )}
            </>
          )}
        </div>
      </div>
      {t.bundle && (
        <PackageDialog
          result={t.bundle}
          name={model?.name ?? s.model_id}
          engine={model?.engine_ref?.id}
          close={closePackage}
          save={() => inspect('export')}
        />
      )}
      {preview != null && (
        <Dialog title="更换基模型" close={() => show(undefined)} busy={!!t.busy}>
          <div className="body">
            <ModelCards
              models={models}
              selected={candidate}
              current={model}
              dryRun={s.dry_run_available}
              choose={show}
            />
            <p>
              {candidate?.engine_ref?.id} · {candidate?.exports?.join(' · ') || '尚未提供配置包'}
            </p>
            <p>将替换当前模型的参数快照和未提交修改，保留素材、审阅及历史。</p>
          </div>
          <footer className="switch-footer">
            <div className="switch-info">
              <b>
                当前 {model?.name ?? s.model_id} → {candidate?.name ?? '请选择'}
              </b>
              {candidate && (
                <small>
                  {support(candidate, s.dry_run_available)}
                  {candidate.capabilities?.train === false && ' · 外部实训'}
                </small>
              )}
              {!!pending.length && (
                <small className="warn">
                  将放弃手改 {pending.length} 项 · {pending.map((f) => f.label).join('、')}
                </small>
              )}
            </div>
            <button data-first disabled={!!t.busy} onClick={() => show(undefined)}>
              取消
            </button>
            <button
              className="primary"
              disabled={t.locked || !candidate || preview === model?.id || t.running}
              onClick={() => {
                show(undefined)
                void t.model(preview)
              }}
            >
              确认更换
            </button>
          </footer>
        </Dialog>
      )}
      {selection && (
        <Dialog title="查看推荐差异" close={() => select(undefined)}>
          <div className="body">
            {diff.length > 0 && <p>当前值 → 推荐值 · 只应用勾选项，保留输出目录与底模路径。</p>}
            {diff.length
              ? diff.map((f) => (
                  <label className="row recommendation-option" key={f.key}>
                    <input
                      type="checkbox"
                      checked={selection.includes(f.key)}
                      onChange={(e) =>
                        select(
                          e.target.checked
                            ? [...selection, f.key]
                            : selection.filter((k) => k !== f.key),
                        )
                      }
                    />
                    {f.label}　{String(t.values[f.key])} → {String(s.recommended[f.key])}
                    {manual(f) && <small className="warn">已手改</small>}
                  </label>
                ))
              : '当前参数与推荐值一致'}
          </div>
          <footer>
            <button data-first onClick={() => select(undefined)}>
              取消
            </button>
            <button
              disabled={disabled || empty || !diff.some((f) => selection.includes(f.key))}
              onClick={() => apply(selection)}
            >
              应用推荐值
            </button>
          </footer>
        </Dialog>
      )}
    </div>
  )
}
