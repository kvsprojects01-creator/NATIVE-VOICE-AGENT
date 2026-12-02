/** WebSocket close codes sent by the backend (`ws_endpoint` in backend/app/routers/misc.py). */
export const WS_CLOSE = { unauthorized: 4401, policy: 1008 } as const

/** The server rejected the token (4401), or a proxy did (1008): refresh before reconnecting. */
export const isAuthClose = (code: number) => code === WS_CLOSE.unauthorized || code === WS_CLOSE.policy

export const backoffMs = (retry: number) => Math.min(30000, 1000 * 2 ** retry)
