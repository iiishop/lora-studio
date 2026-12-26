import { useRef, useState } from 'react'
import { Dialog } from '../common'
import { request } from '../projects'
import { destination, reason, type Form, type State } from './model'

export function EndpointDialog({
  state,
  path,
  close,
  save,
}: {
  state: State
  path: string
  close: () => void
  save: (form: Form, tested: string) => Promise<string>
}) {
  const old = state.endpoint
  const [form, set] = useState<Form>({
    backend: old?.backend ?? 'openai',
    base_url: old?.base_url ?? '',
    model: old?.model ?? '',
    timeout: old?.timeout ?? 90,
    concurrency: old?.concurrency ?? 1,
    key_action: old?.has_key ? 'keep' : 'clear',
  })
  const [result, report] = useState(''),
    [busy, wait] = useState(''),
    [discard, ask] = useState(false)
  const lock = useRef(false),
    dirty = useRef(false)
  const blip = form.backend === 'blip',
    target = destination(form.base_url)
  const valid =
    blip ||
    (target &&
      form.model.trim() &&
      form.timeout > 0 &&
      Number.isFinite(form.timeout) &&
      Number.isInteger(form.concurrency) &&
      form.concurrency >= 1 &&
      form.concurrency <= 8 &&
      (form.key_action !== 'replace' || form.api_key?.trim()))
  function change(patch: Partial<Form>) {
    dirty.current = true
    report('待重新测试')
    set({
      ...form,
      ...((patch.base_url !== undefined && patch.base_url !== form.base_url) || patch.backend
        ? { api_key: undefined, key_action: 'clear' as const }
        : {}),
      ...patch,
    })
  }
  function cancel() {
    if (dirty.current) ask(true)
    else close()
  }
  async function run(test: boolean) {
    if (lock.current || !valid) return
    lock.current = true
    wait(test ? '测试中…' : '保存中…')
    report('')
    const data: Form = blip
      ? {
          backend: 'blip',
          base_url: '',
          model: '',
          timeout: 90,
          concurrency: 1,
          key_action: 'clear',
        }
      : form
    try {
      if (test) {
        const res = await request<{ ok: boolean; error: string }>(path + '/test', {
          version: state.project.version,
          endpoint: data,
        })
        report(
          res.ok
            ? (blip ? '本机资源可用' : '识图测试通过 · ' + form.model) +
                ' · ' +
                new Date().toLocaleTimeString()
            : reason(res.error),
        )
      } else {
        const error = await save(
          data,
          result.startsWith('识图测试通过') || result.startsWith('本机资源可用') ? '测试通过' : '',
        )
        if (error) report(error)
        else close()
      }
    } catch (e) {
      report(reason(e))
    } finally {
      lock.current = false
      wait('')
    }
  }
  return (
    <Dialog title="配置视觉端点" close={cancel} busy={!!busy}>
      <div className="body connection">
        <fieldset disabled={!!busy}>
          <div className="row">
            <b>{blip ? '本机 BLIP' : '视觉 API'}</b>
            <button className="quiet" onClick={() => change({ backend: blip ? 'openai' : 'blip' })}>
              {blip ? '切换视觉 API' : '使用本机 BLIP（兼容）'}
            </button>
          </div>
          {blip ? (
            <p>
              只在本机生成单条草稿，不读取指导。
              {state.blip_available ? '本机可用' : '缺少本机资源，请切换视觉 API 或手动填写。'}
            </p>
          ) : (
            <>
              <div className="row">
                <label htmlFor="vision-url">服务地址</label>
                <button
                  className="quiet"
                  onClick={() =>
                    change({
                      base_url: form.base_url || 'http://127.0.0.1:11434/v1',
                      model: form.model || 'qwen2.5vl:9b',
                    })
                  }
                >
                  填入本机示例
                </button>
              </div>
              <input
                id="vision-url"
                data-first={!old || undefined}
                autoComplete="off"
                value={form.base_url}
                onChange={(e) => change({ base_url: e.target.value })}
              />
              <small>仅 HTTPS 或本机回环 HTTP，请勿包含账号、密钥、查询串或片段。</small>
              <label>
                模型
                <input
                  data-first={!!old || undefined}
                  list="vision-models"
                  value={form.model}
                  onChange={(e) => change({ model: e.target.value })}
                />
              </label>
              <datalist id="vision-models">
                <option value="qwen2.5vl:9b" />
              </datalist>
              {form.key_action === 'keep' ? (
                <div className="row">
                  API Key 已设置
                  <button onClick={() => change({ key_action: 'replace' })}>更换</button>
                  <button onClick={() => change({ key_action: 'clear' })}>清除</button>
                </div>
              ) : (
                <label>
                  API Key（本机可留空）
                  <input
                    type="password"
                    autoComplete="new-password"
                    value={form.api_key ?? ''}
                    onChange={(e) =>
                      change({
                        api_key: e.target.value || undefined,
                        key_action: e.target.value ? 'replace' : 'clear',
                      })
                    }
                  />
                </label>
              )}
              <small>
                仅供本项目当前服务进程使用，重启需重填。
                {old?.has_key && form.key_action === 'clear' ? '保存将清除旧密钥。' : ''}
              </small>
              <div className="pair">
                {(['timeout', 'concurrency'] as const).map((k) => (
                  <label key={k}>
                    {k === 'timeout' ? '超时（秒）' : '并发数（1–8）'}
                    <input
                      type="number"
                      min={k === 'timeout' ? 0 : 1}
                      step={k === 'timeout' ? 'any' : 1}
                      value={form[k] || ''}
                      onChange={(e) => change({ [k]: Number(e.target.value) })}
                    />
                  </label>
                ))}
              </div>
            </>
          )}
        </fieldset>
      </div>
      <footer className="dispatch">
        <div className="dispatch-info">
          {!blip && target && (
            <p className={target.local ? '' : 'warn'}>
              测试仅向 {target.host} 发送合成图和测试指令。
              {!target.local && '外部服务可能收费。'}
            </p>
          )}
          <p role="status">{busy || result || '保存配置不会自动测试连接'}</p>
        </div>
        <button disabled={!valid || !!busy} onClick={() => run(true)}>
          测试连接
        </button>
        <button disabled={!!busy} onClick={cancel}>
          取消
        </button>
        <button className="primary" disabled={!valid || !!busy} onClick={() => run(false)}>
          保存配置
        </button>
      </footer>
      {discard && (
        <Dialog title="放弃端点修改？" close={() => ask(false)}>
          <footer>
            <button data-first onClick={() => ask(false)}>
              继续编辑
            </button>
            <button onClick={close}>放弃修改</button>
          </footer>
        </Dialog>
      )}
    </Dialog>
  )
}
