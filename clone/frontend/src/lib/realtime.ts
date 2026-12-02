import { useEffect, useState } from 'react'
import { useDispatch } from 'react-redux'
import { api } from './api'
import { refreshTokens, tokens } from './auth'

type Tag = Parameters<typeof api.util.invalidateTags>[0][number]
const TAGS_BY_EVENT: Record<string, Tag[]> = {
  'call.updated': ['Call', 'Lead', 'Inbound'],
  'campaign.updated': ['Campaign'],
  'lead.updated': ['Lead', 'Note'],
  'credits.updated': ['Me', 'Billing'],
}

/** Keeps one WebSocket open while signed in; each server event invalidates the matching cached queries. */
export function useRealtime(enabled: boolean) {
  const dispatch = useDispatch()
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    if (!enabled) return
    let ws: WebSocket | null = null
    let retry = 0
    let timer: ReturnType<typeof setTimeout> | undefined
    let stopped = false

    const open = () => {
      if (stopped || !tokens.access) return
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${location.host}/v1/ws?token=${encodeURIComponent(tokens.access)}`)
      ws.onopen = () => { retry = 0; setConnected(true) }
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data) as { type?: string; data?: { id?: string } }
          const tags = TAGS_BY_EVENT[msg.type ?? '']
          if (tags) dispatch(api.util.invalidateTags(tags))
        } catch { /* ignore non-JSON pings */ }
      }
      ws.onclose = async (ev) => {
        setConnected(false)
        if (stopped) return
        // 4401/1008 = auth rejected: refresh once before reconnecting.
        if (ev.code === 4401 || ev.code === 1008) await refreshTokens()
        timer = setTimeout(open, Math.min(30000, 1000 * 2 ** retry++))
      }
    }
    open()
    return () => { stopped = true; clearTimeout(timer); ws?.close() }
  }, [enabled, dispatch])

  return connected
}
