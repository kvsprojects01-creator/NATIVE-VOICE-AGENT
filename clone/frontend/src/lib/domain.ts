import type { Channel, Tier } from './types'

export const LANGUAGES = ['Hindi', 'Telugu', 'Tamil', 'Kannada', 'Malayalam', 'Marathi', 'English'] as const

export const TIERS: Record<Tier, { label: string; perMin: number; blurb: string }> = {
  standard: { label: 'Standard', perMin: 5, blurb: 'Clear, natural voice for most calling.' },
  premium: { label: 'Premium', perMin: 6.8, blurb: 'Most human-sounding voice and fastest replies.' },
}

export const CHANNELS: Record<Channel, { label: string; blurb: string }> = {
  bulk: { label: 'Campaign calling', blurb: 'Calls a list of contacts you upload, within calling hours.' },
  instant: { label: 'Instant leads', blurb: 'Calls every new lead from your forms and ads within 30 seconds.' },
  inbound: { label: 'Incoming calls', blurb: 'Answers calls to your business number, day and night.' },
}

export const OUTCOMES = ['interested', 'qualified', 'callback', 'not_interested', 'no_answer', 'busy', 'voicemail', 'wrong_number', 'failed'] as const

/** Campaign outcome buckets shown on the campaign page. */
export const BUCKETS = [
  { key: 'interested', label: 'Interested', match: ['interested', 'qualified'] },
  { key: 'callback', label: 'Call back', match: ['callback'] },
  { key: 'not_interested', label: 'Not interested', match: ['not_interested', 'wrong_number', 'dnc'] },
  { key: 'no_answer', label: 'No answer', match: ['no_answer', 'busy', 'voicemail', 'failed'] },
] as const

export const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const

export const CHART_COLORS = ['var(--chart-1)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)', 'var(--chart-2)', 'var(--coral)', 'var(--faint)', 'var(--warn)', 'var(--info)']
