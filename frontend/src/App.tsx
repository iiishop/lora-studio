import { Workbench } from './Workbench'
import type { Profile as Entry } from './projects'
import { useEffect, useState } from 'react'

type State =
  | { phase: 'loading' | 'error' }
  | { phase: 'ready'; models: Entry[]; tasks: Entry[]; issues: string[] }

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
  return data.items.map((item) => {
    if (
      typeof item?.id !== 'string' ||
      !item.id.trim() ||
      seen.has(item.id) ||
      typeof item.name !== 'string' ||
      !item.name.trim()
    ) {
      throw new Error('Invalid registry entry')
    }
    seen.add(item.id)
    return item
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
  const issues =
    models && typeof models === 'object' && 'errors' in models && Array.isArray(models.errors)
      ? models.errors.filter((message): message is string => typeof message === 'string')
      : []
  const profiles = entries(models)
  const names = new Map<string, number>()
  for (const { name } of profiles) names.set(name, (names.get(name) ?? 0) + 1)
  return {
    phase: 'ready',
    issues,
    tasks: entries(tasks),
    models: profiles.map((m) =>
      names.get(m.name) === 1 ? m : { ...m, name: m.name + ' · ' + m.id },
    ),
  }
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
    load(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setState(result)
      }, fail)
      .finally(() => window.clearTimeout(timeout))
    return () => {
      controller.abort()
      window.clearTimeout(timeout)
    }
  }, [attempt])

  function retry() {
    setState({ phase: 'loading' })
    setAttempt((count) => count + 1)
  }

  if (state.phase === 'ready' && (!state.tasks.length || !state.models.length))
    return (
      <main>
        <p>暂无可用类型或模型</p>
        <button onClick={retry}>重试</button>
      </main>
    )
  if (state.phase === 'ready')
    return <Workbench issues={state.issues} models={state.models} tasks={state.tasks} />
  return (
    <main className="welcome">
      <h1>LoRA Studio</h1>
      {state.phase === 'loading' ? (
        <p role="status">正在检查本地服务并读取注册表…</p>
      ) : (
        <>
          <p role="alert">无法读取注册表，请检查本地服务后重试。</p>
          <button onClick={retry}>重试</button>
        </>
      )}
    </main>
  )
}
