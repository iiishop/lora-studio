import { useLayoutEffect, useState, useRef } from 'react'
import { Copy, Square } from 'lucide-react'
import { createPortal } from 'react-dom'
import { Count } from '../Motion'
import { Defaults } from '../common'
import { active, date, mode, point, states, version, type Run } from './model'

export function Output({ path }: { path: string }) {
  const [notice, set] = useState('')
  return (
    <div className="output-path">
      <code>{path || '尚无输出位置'}</code>
      {path && (
        <button
          className="quiet"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(path)
              set('已复制')
            } catch {
              set('请手动复制')
            }
          }}
        >
          <Copy />
          {notice || '复制目录'}
        </button>
      )}
    </div>
  )
}

function Logs({ run: r }: { run: Run }) {
  const el = useRef<HTMLDivElement>(null)
  const [paused, pause] = useState<number>()
  const [frozen, freeze] = useState<Run>()
  const first = r.log_count - r.logs.length
  function hold() {
    if (!frozen) {
      freeze(r)
      pause(r.log_count)
    }
  }
  useLayoutEffect(() => {
    if (!frozen) el.current!.scrollTop = el.current!.scrollHeight
  }, [r.log_count, frozen])
  const shown = frozen ?? r
  return (
    <div className="run-log">
      <div className="row">
        <h2>运行日志</h2>
        {paused != null ? (
          <button
            className="quiet"
            onClick={() => {
              freeze(undefined)
              pause(undefined)
            }}
          >
            新增 {r.log_count - paused} 行 · 回到底部
          </button>
        ) : (
          <small>跟随末尾</small>
        )}
      </div>
      <div
        className="log-lines"
        ref={el}
        tabIndex={0}
        onScroll={(e) => {
          const node = e.currentTarget
          if (node.scrollTop + node.clientHeight < node.scrollHeight - 4) hold()
        }}
        onPointerDown={hold}
      >
        <b>{mode(r.dry_run)}</b>
        {first > 0 && !frozen && (
          <p>
            仅显示最近 {r.logs.length} 行，前 {first} 行未显示
          </p>
        )}
        {shown.logs.map((line, i) => (
          <div key={shown.log_count - shown.logs.length + i}>{line}</div>
        ))}
      </div>
    </div>
  )
}
export function Recovery({ run: r }: { run: Run }) {
  const c = point(r)
  return (
    <p>
      {version(r)} · 当前 {r.step} 步 · {c ? '可从 ' + c.step + ' 步恢复' : '无可用断点'}
      。未写入的进度可能丢失。
    </p>
  )
}
export function Monitor({
  run: r,
  resume,
  stop,
  locked,
}: {
  run: Run
  resume: (r: Run, n: number) => void
  stop: () => void
  locked: boolean
}) {
  const [asking, ask] = useState(false)
  const restoreFocus = useRef(false)
  const stopButton = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    if (!asking && restoreFocus.current) {
      stopButton.current?.focus()
      restoreFocus.current = false
    }
  }, [asking])
  const actions = document.getElementById('training-actions')
  const c = point(r)
  return (
    <div className="train-columns">
      <div className="live-pane">
        <div className="train-card">
          <div className="row">
            <b className={r.dry_run ? 'warn' : 'ok'}>{mode(r.dry_run)}</b>
            <code>{version(r)}</code>
          </div>
          <h2>
            {states[r.status]} · {r.stage}
          </h2>
          {r.resume && (
            <p>
              续自 {r.resume.run_id} · 第 {r.resume.step} 步
            </p>
          )}
          <div className="progress-track">
            <i
              style={{ transform: 'scaleX(' + (r.total ? Math.min(1, r.step / r.total) : 0) + ')' }}
            />
          </div>
          <div className="metrics">
            <b>
              <Count n={r.step} />
              {r.total > 0 ? ' / ' + r.total : ''} 步
            </b>
            <span>Loss　{r.loss == null ? '—' : <Count n={r.loss} />}</span>
            <small>{date(r.updated_at)}</small>
          </div>
          {r.message && <p className={r.status === 'failed' ? 'warn' : ''}>{r.message}</p>}
          {r.status === 'stopped' && (
            <p>
              已停止于 {r.step} 步 · {c ? '可从 ' + c.step + ' 步恢复' : '无可用断点'}
            </p>
          )}
          {active(r) && <p>关闭页面不会确认任务已停止</p>}
          {r.status === 'running' &&
            actions &&
            createPortal(
              asking ? (
                <div
                  className="stop-box"
                  onKeyDown={(e) => {
                    if (e.key === 'Escape' && !e.nativeEvent.isComposing) {
                      e.preventDefault()
                      restoreFocus.current = true
                      ask(false)
                    }
                  }}
                >
                  <Recovery run={r} />
                  <div className="row">
                    <button
                      autoFocus
                      onClick={() => {
                        restoreFocus.current = true
                        ask(false)
                      }}
                    >
                      继续训练
                    </button>
                    <button
                      className="warn"
                      disabled={locked}
                      onClick={() => {
                        ask(false)
                        stop()
                      }}
                    >
                      确认停止
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  ref={stopButton}
                  className="warn"
                  disabled={locked}
                  onClick={() => ask(true)}
                >
                  <Square />
                  安全停止
                </button>
              ),
              actions,
            )}
        </div>
        <Logs run={r} />
      </div>
      <div className="train-card run-info">
        <h2>{r.model_id} · 运行记录</h2>
        <small>{date(r.created_at)}</small>
        <Defaults values={r.params} title="参数快照" />
        <Output path={r.output_dir} />
        <h3>检查点</h3>
        {!r.checkpoints.length && <p>暂无检查点</p>}
        {[...r.checkpoints].reverse().map((cp) => (
          <div key={cp.step} className="check-row">
            <b>
              {cp.step} 步 · {cp.samples.length} 张{r.dry_run ? '示意图' : '样张'}
            </b>
            <p>
              {cp.resumable ? '可恢复' : cp.weight ? '仅权重 · 无法恢复优化器' : '无可用断点'}{' '}
              {cp.reason}
            </p>
            {cp.resumable && !active(r) && (
              <button disabled={locked} onClick={() => resume(r, cp.step)}>
                从第 {cp.step} 步续训
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
