import { Output } from './Monitor'
import { Dialog } from '../common'
import type { PackageResult } from './model'

export function PackageDialog({
  result,
  name,
  engine,
  close,
  save,
}: {
  result: PackageResult
  name: string
  engine?: string
  close: () => void
  save: () => void
}) {
  const errors = result.checks.filter((c) => c.level === 'error')
  const warnings = result.checks.filter((c) => c.level === 'warning')
  const missing = warnings.filter((c) => c.key === 'dependency')
  const parent = result.output_dir?.replace(/[\\/][^\\/]+$/, '')
  const done = result.exported === true && !errors.length
  const files = Object.entries(result.preview ?? {})
  return (
    <Dialog
      title={
        name +
        ' · ' +
        (done ? '已导出配置包' : result.exported === false ? '未完成导出' : '配置预览')
      }
      close={close}
      focusTitle
    >
      <div className="body package">
        <b>
          {engine} · 参与 {result.included} · 排除 {result.excluded}
        </b>
        {missing.length > 0 && (
          <p className="warn">
            缺少 {missing.length} 项依赖 ·{' '}
            {missing.map((c) => c.message.replace(/^外部训练前请配置 /, '')).join('、')}
          </p>
        )}
        {!!files.length && <p>文件 · {files.map(([file]) => file).join(' · ')}</p>}
        {done ? (
          <>
            <b>输出目录</b>
            <Output path={result.output_dir} />
          </>
        ) : (
          <>
            {parent && (
              <p>
                目标父目录 <code>{parent}</code>
              </p>
            )}
            <p>预览路径仅作示例。导出时会新建独立目录，写入裁切图、标注与配置。</p>
          </>
        )}
        {errors.map((c, i) => (
          <p role="alert" key={i}>
            {c.message}
          </p>
        ))}
        {warnings.length > 0 && (
          <details open={!files.length}>
            <summary className="warn">{warnings.length} 项提醒 · 运行前请核对依赖和数据</summary>
            {warnings.map((c, i) => (
              <p key={i}>{c.message}</p>
            ))}
          </details>
        )}
        {files.map(([file, data], i) => (
          <details key={file} open={i === 0}>
            <summary>{file}</summary>
            <pre>
              {typeof data === 'string' ? data : JSON.stringify(result.commands ?? data, null, 2)}
            </pre>
          </details>
        ))}
        {!files.length && result.commands && <pre>{JSON.stringify(result.commands, null, 2)}</pre>}
      </div>
      <footer>
        <button onClick={close}>返回配置</button>
        {!done && !errors.length && (
          <button className="primary" onClick={save}>
            确认导出
          </button>
        )}
      </footer>
    </Dialog>
  )
}
