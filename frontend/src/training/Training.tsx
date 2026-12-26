import { useEffect, useState, useLayoutEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { Dialog } from '../common'
import { useIndicator } from '../Motion'
import type { Profile, Project } from '../projects'
import { active, mode, parse, type Run } from './model'
import type { TrainingState } from './useTraining'
import { Monitor, Recovery } from './Monitor'
import { Settings } from './Settings'
import { Compare } from './Compare'
import './training.css'

export function Training({
  view,
  p,
  t,
  models,
  go,
}: {
  view: import('../Materials').View
  p: Project
  t: TrainingState
  models: Profile[]
  go: (n: number) => void
}) {
  const { snapshot: s, run: r, tab, busy, resume } = t
  const [history, retain] = useState(false)
  const [replacement, ask] = useState<{ run: Run; step: number }>()
  const root = useRef<HTMLDivElement>(null)
  const positions = useRef((view.positions ??= [0, 0, 0]))
  const checkpoint = r?.checkpoints.filter((c) => c.resumable).sort((a, b) => b.step - a.step)[0]
  const unavailable =
    r && r.model_id !== p.base_model
      ? '请切回原基模型'
      : (r?.dry_run ? !t.canDry : !t.canTrain)
        ? '原执行模式不可用'
        : ''
  useLayoutEffect(() => {
    const main = root.current?.closest('main')
    if (!main || !s) return
    main.scrollTop = positions.current[tab]
    return () => {
      positions.current[tab] = main.scrollTop
    }
  }, [tab, !!s])
  useEffect(() => {
    if (tab === 2) retain(true)
  }, [tab])
  const indicator = useIndicator(String(tab))
  const [footer, mount] = useState<HTMLElement | null>(null)
  useLayoutEffect(() => mount(document.getElementById('training-actions')), [])
  const model = models.find((m) => m.id === s?.model_id)
  const { params, errors } = parse(model?.fields ?? [], t.values)
  const enabled =
    (t.canTrain || t.canDry) &&
    model?.status === 'executable' &&
    !!model.fields?.length &&
    !t.locked &&
    !t.running
  function inspect(action?: 'preview' | 'export') {
    if (Object.keys(errors).length) {
      const field = document.querySelector<HTMLInputElement>('.training [aria-invalid=true]')
      const details = field?.closest('details')
      if (details) details.open = true
      field?.focus()
      return
    }
    if (action) void t.pack(action, params)
    else void t.preflight(params)
  }
  function restore(run: Run, step: number) {
    if (run.model_id !== p.base_model || (run.dry_run ? !t.canDry : !t.canTrain)) {
      t.fail('请切换至原基模型，并核对原执行模式是否可用。')
      return
    }
    if (t.changed) ask({ run, step })
    else t.prepare(run, step)
  }
  return (
    <div className="training" ref={root}>
      {replacement && (
        <Dialog title="载入断点参数" close={() => ask(undefined)}>
          <div className="body">
            将用 {replacement.run.run_id} 的运行参数替换尚未提交的修改。请在预检前核对累计目标步数。
          </div>
          <footer>
            <button data-first onClick={() => ask(undefined)}>
              取消
            </button>
            <button
              disabled={t.locked || t.running}
              onClick={() => {
                t.prepare(replacement.run, replacement.step)
                ask(undefined)
              }}
            >
              替换参数
            </button>
          </footer>
        </Dialog>
      )}
      <div className="row train-head">
        <h1>训练与样张对比</h1>
        <div className="tabs" ref={indicator}>
          <i className="marker" />
          {['训练配置', '运行监控', '版本与样张'].map((name, i) => (
            <button key={name} aria-pressed={tab === i} onClick={() => t.select(i)}>
              {name}
            </button>
          ))}
        </div>
      </div>
      {t.offline ? (
        <div role="alert" className="row">
          连接中断 · 暂停更新<button onClick={() => t.read(true)}>重新连接</button>
        </div>
      ) : (
        t.error && (
          <div role="alert" className="row">
            {t.error}
            <button className="quiet" onClick={() => t.fail('')}>
              知道了
            </button>
          </div>
        )
      )}
      {!s ? (
        <p>正在读取训练记录…</p>
      ) : (
        <>
          <div hidden={tab !== 0}>
            {r?.status === 'stopped' && !resume && (
              <div className="row recovery-strip">
                <b>
                  上次{r.dry_run ? '演练' : '训练'}停在 {r.step} / {r.total} 步
                </b>
                {t.locked ? (
                  <span>待核对运行状态</span>
                ) : !checkpoint ? (
                  <span>本次没有可恢复断点，权重不能用于续训</span>
                ) : unavailable ? (
                  <span>{unavailable}</span>
                ) : (
                  <>
                    <span>最近可恢复至 {checkpoint.step} 步</span>
                    <button onClick={() => restore(r, checkpoint.step)}>
                      载入 {checkpoint.step} 步断点
                    </button>
                  </>
                )}
                <button className="quiet" onClick={() => t.select(1)}>
                  查看记录
                </button>
              </div>
            )}
            <Settings key={s.model_id} {...{ p, t, models, errors, go, inspect }} />
          </div>
          {tab === 1 &&
            (r ? (
              <Monitor key={r.run_id} run={r} locked={t.locked} resume={restore} stop={t.stop} />
            ) : (
              <div className="empty">
                暂无运行记录<button onClick={() => t.select(0)}>返回配置</button>
              </div>
            ))}
          <div hidden={tab !== 2}>
            {(history || tab === 2) && s.runs.length > 0 ? (
              <Compare
                memory={view}
                runs={s.runs}
                locked={t.locked || t.running}
                resume={restore}
                refresh={() => t.read()}
              />
            ) : null}
            {!r && <p>暂无版本，请先完成一次训练。</p>}
          </div>
          {footer &&
            createPortal(
              <>
                {tab === 0 ? (
                  <>
                    <span className={t.dry ? 'warn' : ''}>
                      {t.canTrain || t.canDry ? mode(t.dry) : '本机运行不可用'} ·{' '}
                      {(s.recommendation?.count ?? s.included) === 0 && !t.running
                        ? '请先导入并裁切'
                        : !t.canTrain && !t.canDry
                          ? '请核对模型能力'
                          : t.running
                            ? '已有任务运行中'
                            : t.report
                              ? t.guarded
                                ? '预检通过'
                                : '请核对预检结果'
                              : t.changed
                                ? '需重新预检'
                                : '等待预检'}
                    </span>
                    {t.changed && (
                      <button disabled={!!busy} onClick={t.reset}>
                        放弃参数修改
                      </button>
                    )}
                    <button
                      className={t.report ? '' : 'primary'}
                      disabled={!enabled}
                      onClick={() => inspect()}
                    >
                      {busy === 'preflight'
                        ? '正在预检…'
                        : t.report || resume
                          ? '重新预检'
                          : '运行预检'}
                    </button>
                    {(t.report || busy === 'start' || busy === 'resume') && (
                      <button
                        className="primary"
                        disabled={!enabled || !t.guarded}
                        onClick={t.start}
                      >
                        {busy
                          ? '正在提交…'
                          : resume
                            ? '从第 ' + resume.step + ' 步续训' + (t.dry ? '演练' : '')
                            : t.dry
                              ? '开始演练'
                              : '开始训练'}
                      </button>
                    )}
                  </>
                ) : (
                  <>
                    {r && (
                      <span>
                        {mode(r.dry_run)} · {r.step} 步
                      </span>
                    )}
                    <button onClick={() => t.select(0)}>返回配置</button>
                    <button className="primary meter" onClick={() => t.select(tab === 1 ? 2 : 1)}>
                      {r && active(r) && r.total > 0 && (
                        <i style={{ transform: 'scaleX(' + Math.min(1, r.step / r.total) + ')' }} />
                      )}
                      {tab === 1 ? '查看版本与样张' : '查看运行监控'}
                    </button>
                  </>
                )}
              </>,
              footer,
            )}
        </>
      )}
    </div>
  )
}

export function ExitTraining({
  t,
  close,
  confirm,
}: {
  t: TrainingState
  close: () => void
  confirm: () => void
}) {
  const [id] = useState(t.run?.run_id)
  const [waiting, wait] = useState(false)
  const r = t.run
  const different = id !== r?.run_id
  useEffect(() => {
    if (!waiting || t.busy) return
    if (t.offline || different || t.locked || r?.status === 'running' || r?.status === 'failed') {
      wait(false)
      return
    }
    if (!active(r)) {
      wait(false)
      confirm()
    }
  }, [waiting, t.busy, t.offline, t.locked, r])
  return (
    <Dialog title="退出工作台" close={close} busy={waiting}>
      <div className="body">
        {t.changed && <p>本次参数修改尚未提交，退出将放弃这些更改。</p>}
        {r && active(r) && (
          <>
            <b>{mode(r.dry_run)}</b>
            <Recovery run={r} />
          </>
        )}
        {different && <p role="alert">运行已变化，请返回监控核对。</p>}
        {(t.offline || t.error) && (
          <p role="alert">{t.offline ? '连接中断，请先核对运行状态。' : t.error}</p>
        )}
      </div>
      <footer>
        <button data-first disabled={waiting} onClick={close}>
          留在工作台
        </button>
        <button
          disabled={waiting || different || (t.locked && t.running)}
          onClick={async () => {
            if (!t.running) {
              confirm()
              return
            }
            if (r?.status === 'stopping' || (await t.stop())) wait(true)
          }}
        >
          {waiting
            ? '正在停止…'
            : t.running
              ? t.changed
                ? '放弃修改并停止后退出'
                : '停止后退出'
              : '放弃并退出'}
        </button>
      </footer>
    </Dialog>
  )
}
