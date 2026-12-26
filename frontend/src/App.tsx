import { useEffect, useState } from 'react'

type Entry = { id: string; name: string }
type State =
  | { phase: 'loading' | 'error' }
  | { phase: 'ready'; models: Entry[]; tasks: Entry[] }

async function read(path: string, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(path, { signal, cache: 'no-store' })
  if (!response.ok) throw new Error('Request failed')
  return response.json()
}

function entries(data: unknown): Entry[] {
  if (!data || typeof data !== 'object' || !('items' in data) || !Array.isArray(data.items)) {
    throw new Error('Invalid registry')
  }
  const seen = new Set<string>()
  return data.items.map(item => {
    if (typeof item?.id !== 'string' || !item.id.trim() || seen.has(item.id) ||
        typeof item.name !== 'string' || !item.name.trim()) {
      throw new Error('Invalid registry entry')
    }
    seen.add(item.id)
    return { id: item.id, name: item.name }
  })
}

async function load(signal: AbortSignal): Promise<State> {
  const [health, models, tasks] = await Promise.all([
    read('/api/health', signal),
    read('/api/registry/models', signal),
    read('/api/registry/task-types', signal),
  ])
  if (!health || typeof health !== 'object' || !('status' in health) || health.status !== 'ok') {
    throw new Error('Service unavailable')
  }
  return { phase: 'ready', models: entries(models), tasks: entries(tasks) }
}

function Registry({ title, items }: { title: string; items: Entry[] }) {
  return (
    <section>
      <h2>{title}</h2>
      {items.length === 0 ? <p>暂无注册项</p> : (
        <ul>
          {items.map(({ id, name }) => (
            <li key={id}>{name} <code>{id}</code></li>
          ))}
        </ul>
      )}
    </section>
  )
}

export default function App() {
  const [state, setState] = useState<State>({ phase: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    function fail() {
      if (controller.signal.aborted) return
      controller.abort()
      setState({ phase: 'error' })
    }
    const timeout = window.setTimeout(fail, 10_000)
    load(controller.signal).then(result => {
      if (!controller.signal.aborted) setState(result)
    }, fail).finally(() => window.clearTimeout(timeout))
    return () => {
      controller.abort()
      window.clearTimeout(timeout)
    }
  }, [attempt])

  function retry() {
    setState({ phase: 'loading' })
    setAttempt(count => count + 1)
  }

  return (
    <main>
      <h1>LoRA Studio</h1>
      <div role="status">
        {state.phase === 'loading' && <p>正在检查本地服务并读取注册表…</p>}
        {state.phase === 'error' && (
          <p>无法读取注册表，请检查本地服务后重试。</p>
        )}
        {state.phase === 'ready' && <p>本地服务已连接</p>}
      </div>
      {state.phase === 'error' && <button onClick={retry}>重试</button>}
      {state.phase === 'ready' && (
        <div className="registries">
          <Registry title="基模型" items={state.models} />
          <Registry title="训练类型" items={state.tasks} />
        </div>
      )}
    </main>
  )
}
