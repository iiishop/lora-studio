import { useEffect, useState } from 'react'
import { request, Problem } from '../projects'

// Include the full draft and crop identity. Never display a previous reply during debounce.
export function usePreview<T>(path: string, body: unknown, composing: boolean) {
  const key = composing || !body ? '' : JSON.stringify([path, body])
  const [attempt, retry] = useState(0)
  const [reply, set] = useState<{ key: string; attempt: number; data?: T; error?: string }>()
  useEffect(() => {
    if (!key) return
    let current = true
    const timer = setTimeout(() => {
      const [url, payload] = JSON.parse(key)
      request<T>(url, payload)
        .then((data) => {
          if (current) set({ key, attempt, data })
        })
        .catch((e) => {
          if (current) set({ key, attempt, error: e instanceof Problem ? e.message : 'offline' })
        })
    }, 250)
    return () => {
      current = false
      clearTimeout(timer)
    }
  }, [key, attempt])
  return {
    ...(reply?.key === key && reply.attempt === attempt ? reply : {}),
    retry: () => retry((x) => x + 1),
  }
}
