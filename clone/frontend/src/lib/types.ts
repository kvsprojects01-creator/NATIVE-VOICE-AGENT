// Shapes follow the field names observed in the reference client bundles.
// Every field the backend may omit is optional so the UI degrades instead of crashing.

export type Channel = 'instant' | 'bulk' | 'inbound'
export type Tier = 'standard' | 'premium'

export interface User { id: string; email: string; name?: string }
export interface Workspace { id: string; name: string; credits_balance: number; plan?: string; business_name?: string }
export interface Me { user: User; workspace: Workspace }
/** The browser gets the refresh token as an HttpOnly cookie only; `refresh_token` is for API clients. */
export interface AuthResponse { access_token: string; refresh_token?: string; user: User }

export interface Voice {
  id: string; native_language?: string; name: string; gender?: string; provider?: string; tier?: Tier
  language?: string; languages?: string[]; accent?: string; preview_url?: string; description?: string
}

export interface ScriptSection { key?: string; heading?: string; label?: string; prompt?: string }
export interface CaptureVariable { key: string; label?: string; required?: boolean; source?: string }

export interface Employee {
  id: string; name: string; role?: string; channel?: Channel; mode?: Channel
  language?: string; extra_languages?: string[]; voice_id?: string; voice_name?: string; tier?: Tier
  status?: string; description?: string; business_name?: string
  welcome_message?: string; agent_information?: string; script?: string; sections?: ScriptSection[]; variables?: CaptureVariable[]
  call_end_rules?: string; tts_speed?: number
  is_published?: boolean; has_unpublished_changes?: boolean; published_at?: string | null
  number?: string | null; number_id?: string | null
  calls_today?: number; leads_count?: number; qualified_count?: number; last_active?: string | null
  created_at?: string
}
/** Best display name for the other party on a call. */
export const callPartyName = (c: Call) => c.contact_name || c.lead?.contact || (c.pre_call?.name as string | undefined) || ''

export const employeeChannel = (e?: Partial<Employee>): Channel => (e?.channel ?? e?.mode ?? 'bulk') as Channel

export interface EmployeeStats { calls_today?: number; minutes_today?: number; spend_today_inr?: number; leads_count?: number; qualified_count?: number; last_active?: string | null }

export interface ScriptPreview { valid: boolean; warnings?: string[]; errors?: string; employee?: ScriptBundle }
export interface ScriptBundle {
  name?: string; role?: string; welcome_message?: string; agent_information?: string; script?: string
  sections?: ScriptSection[]; variables?: CaptureVariable[]; call_end_rules?: string; [k: string]: unknown
}

export interface Version { id?: string; version: number | string; created_at?: string; published_at?: string; note?: string; is_current?: boolean }
export interface Knowledge { id: string; text: string; category?: string; kind?: string; source?: string; created_at?: string }
export interface ChatTurn { role: 'user' | 'assistant'; content: string }
export interface TestCallResult { call_id?: string; id?: string; status?: string; duration_s?: number; message?: string; transcript?: TranscriptTurn[]; [k: string]: unknown }

export interface LeadWebhook { enabled?: boolean; slug?: string; intake_url?: string; secret?: string; secret_hint?: string; has_secret?: boolean; last_received_at?: string | null }
export interface Delivery { id: string; name?: string; url: string; events?: string[]; outcomes?: string[]; include_transcript?: boolean; enabled?: boolean; last_error?: string | null; last_status_code?: number | null; last_success_at?: string | null }

export interface Campaign {
  id: string; name: string; employee_id: string; employee_name?: string
  status?: string; display_status?: string
  calling_window?: string | null; calling_days?: string[] | null; timezone?: string; scheduled_at?: string | null
  concurrency?: number; max_attempts?: number; retry_gap_min?: number; retry_enabled?: boolean; respect_dnc?: boolean
  contacts_total?: number; progress_pct?: number; connect_pct?: number; connect_rate_pct?: number; qualified_people?: number
  spend_inr?: number; total_cost_inr?: number; estimated_cost_inr?: number
  by_status?: Record<string, number>; by_outcome?: Record<string, number>; call_counts?: Record<string, number>
  dialing_now?: number; calling_now?: number; paused_reason?: string | null; launched_at?: string | null; created_at?: string
}
export interface Contact {
  id: string; phone: string; name?: string; status?: string; bucket?: string; outcome?: string | null
  attempts?: number; next_attempt_at?: string | null; last_outcome?: string | null; vars?: Record<string, string>; last_call_id?: string | null
}
export interface NewContact { phone: string; name?: string; vars?: Record<string, string> }
export interface ImportSummary { added?: number; skipped_duplicates?: number; invalid?: number; [k: string]: unknown }

export interface TranscriptTurn { role?: string; speaker?: string; text?: string; content?: string; t?: number; at?: string }
export interface Call {
  id: string; employee_id?: string; employee_name?: string; campaign_id?: string | null; lead_id?: string | null
  direction?: 'outbound' | 'inbound' | string; to_number?: string; from_number?: string; contact_name?: string | null
  status?: string; outcome?: string | null; duration_s?: number; cost_inr?: number; spend_inr?: number
  started_at?: string | null; ended_at?: string | null; created_at?: string
  lead?: { id?: string | null; phone?: string; contact?: string; time_to_call_s?: number | null } | null
  recording_url?: string | null; transcript?: TranscriptTurn[]; summary?: string | null
  captured?: Record<string, unknown>; pre_call?: Record<string, unknown>; source?: string; tier?: string; attempt?: number; sentiment?: string | null; error?: string | null; is_web_call?: boolean; ended_by?: string | null
}
export interface CallFilters { q?: string; outcome?: string; employee_id?: string; campaign_id?: string; direction?: string; days?: number }
export interface CallSummary {
  calls?: number; total_calls?: number; connected?: number; qualified?: number; minutes?: number; total_minutes?: number
  spend_inr?: number; total_cost_inr?: number; avg_duration_s?: number; connect_rate_pct?: number; conversion_pct?: number; qualify_rate_pct?: number
  by_outcome?: Record<string, number>; by_day?: { date: string; calls?: number; connected?: number; minutes?: number; spend_inr?: number; qualified?: number }[]
  by_channel?: Record<string, number>; agent_leaderboard?: { employee_id: string; employee_name?: string; calls?: number; qualified?: number; spend_inr?: number }[]
  answered_today?: number; missed_today?: number
  [k: string]: unknown
}

export interface Lead {
  id: string; name?: string | null; phone: string; email?: string | null; status?: string; priority?: string | null; score?: number | null
  outcome?: string | null; employee_id?: string; employee_name?: string; campaign_id?: string | null; source?: string | null
  captured?: Record<string, unknown>; fields?: Record<string, unknown>; sentiment?: string | null; summary?: string | null; callback_at?: string | null; last_call_id?: string | null; time_to_call_s?: number | null
  called_at?: string | null; is_called?: boolean; marked_called_at?: string | null; created_at?: string
}
export interface LeadFilters { view?: string; q?: string; status?: string; employee_id?: string; campaign_id?: string; source?: string }
export interface LeadSummary { total?: number; hot?: number; qualified?: number; callbacks?: number; priority?: number; by_status?: Record<string, number>; [k: string]: unknown }
export interface Breakdown { by?: string; rows?: { value: string | null; count: number }[] }
export interface Note { id: string; lead_id: string; text: string; created_at?: string }

export interface InboundMessage { id: string; from_number?: string; caller_name?: string; message?: string; summary?: string; employee_name?: string; created_at?: string; done?: boolean; call_id?: string }

export interface PhoneNumber {
  id: string; number: string; label?: string | null; status?: string; kind?: string
  assigned_employee_id?: string | null; assigned_employee_name?: string | null; monthly_fee?: number; renews_on?: string | null; auto_renew?: boolean
}
export interface InventoryNumber { did_id: string; did_number: string; state?: string; city?: string; monthly_fee?: number }
export interface KycStatus { kyc_overall_status?: string; pending_step?: string | null; can_buy?: boolean; [k: string]: unknown }
export interface Channels { channel_count?: number; included?: number; extra?: number; unit_price_inr?: number; [k: string]: unknown }
export interface ChannelQuote { quote_id: string; channel_count: number; unit_price_inr?: number; total_inr?: number; [k: string]: unknown }

export interface Billing {
  balance_inr?: number; credits_balance?: number; runway_days?: number | null
  rates?: Record<string, number>; standard_per_min?: number; premium_per_min?: number
  spend_7d_inr?: number; spend_30d_inr?: number; [k: string]: unknown
}
export interface Payment { id: string; amount_inr?: number; base_inr?: number; tax_inr?: number; total_inr?: number; status?: string; created_at?: string; payment_id?: string; invoice_available?: boolean }
export interface Transaction { id: string; type?: string; kind?: string; amount_inr?: number; balance_after_inr?: number; description?: string; created_at?: string; ref_id?: string | null }
export interface Usage { by_day?: { date: string; calls?: number; minutes?: number; cost_inr?: number }[]; total_minutes?: number; total_cost_inr?: number; total_calls?: number; [k: string]: unknown }
export interface Statement { opening_balance_inr?: number; closing_balance_inr?: number; topup_inr?: number; spend_inr?: number; rows?: Transaction[]; [k: string]: unknown }
export interface Topup { order_id: string; credits?: number; base_inr?: number; tax_inr?: number; total_inr?: number; simulated?: boolean; credits_balance?: number; [k: string]: unknown }

export interface ApiKey { id: string; name: string; key_prefix?: string; created_at?: string; last_used_at?: string | null; revoked_at?: string | null }
