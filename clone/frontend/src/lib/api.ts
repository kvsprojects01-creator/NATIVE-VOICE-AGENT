import { createApi, fetchBaseQuery, type BaseQueryFn, type FetchArgs, type FetchBaseQueryError } from '@reduxjs/toolkit/query/react'
import { WEB_HEADERS, refreshTokens, tokens } from './auth'
import { list } from './format'
import type * as T from './types'

const raw = fetchBaseQuery({
  baseUrl: '/v1',
  credentials: 'include', // login/signup receive the HttpOnly refresh cookie (also when the UI is on another origin)
  prepareHeaders: (h) => {
    Object.entries(WEB_HEADERS).forEach(([k, v]) => h.set(k, v))
    if (tokens.access) h.set('Authorization', `Bearer ${tokens.access}`)
    return h
  },
})

const baseQuery: BaseQueryFn<string | FetchArgs, unknown, FetchBaseQueryError> = async (args, api, extra) => {
  const sent = tokens.access
  const url = typeof args === 'string' ? args : args.url
  // Signed out (e.g. a mounted query refetching during sign-out): don't send an unauthenticated request.
  if (!sent && !url.startsWith('/auth/')) return { error: { status: 401, data: { error: { code: 'unauthorized', message: 'Not signed in' } } } }
  let res = await raw(args, api, extra)
  if (res.error?.status === 401 && !url.startsWith('/auth/')) {
    if (await refreshTokens(sent)) res = await raw(args, api, extra)
    else tokens.clear()
  }
  return res
}

export const TAGS = ['Me', 'Employee', 'Campaign', 'Call', 'Lead', 'Billing', 'Number', 'ApiKey', 'Inbound', 'Voice', 'Knowledge', 'Webhook', 'Delivery', 'Version', 'Note'] as const

const qs = (p: Record<string, string | number | boolean | undefined | null>) => {
  const s = new URLSearchParams()
  Object.entries(p).forEach(([k, v]) => v !== undefined && v !== null && v !== '' && s.set(k, String(v)))
  const out = s.toString()
  return out ? `?${out}` : ''
}
const enc = encodeURIComponent

/** UI filter names → the API's: `days` becomes an IST date_from, `outcome` becomes `outcomes`. */
export function callParams({ days, outcome, ...rest }: T.CallFilters = {}) {
  const from = days ? new Date(Date.now() - (days - 1) * 86400000).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' }) : undefined
  return { ...rest, outcomes: outcome, date_from: from }
}
const post = (url: string, body: unknown = {}) => ({ url, method: 'POST', body })

export const api = createApi({
  reducerPath: 'api',
  baseQuery,
  tagTypes: TAGS,
  endpoints: (b) => ({
    // ---- auth ----
    login: b.mutation<T.AuthResponse, { email: string; password: string }>({ query: (body) => post('/auth/login', body) }),
    signup: b.mutation<T.AuthResponse, { email: string; password: string; name: string; business_name: string }>({ query: (body) => post('/auth/signup', body) }),
    me: b.query<T.Me, void>({ query: () => '/me', providesTags: ['Me'] }),
    updateWorkspace: b.mutation<unknown, Partial<T.Workspace>>({ query: (body) => ({ url: '/me', method: 'PATCH', body }), invalidatesTags: ['Me'] }),

    // ---- employees ----
    voices: b.query<T.Voice[], void>({ query: () => '/voices', transformResponse: list<T.Voice>, providesTags: ['Voice'] }),
    employees: b.query<T.Employee[], void>({ query: () => '/employees', transformResponse: list<T.Employee>, providesTags: ['Employee'] }),
    employee: b.query<T.Employee, string>({ query: (id) => `/employees/${enc(id)}`, providesTags: (_r, _e, id) => [{ type: 'Employee', id }] }),
    employeeStats: b.query<T.EmployeeStats, string>({ query: (id) => `/employees/${enc(id)}/stats`, providesTags: ['Call'] }),
    createEmployee: b.mutation<T.Employee, Partial<T.Employee>>({ query: (body) => post('/employees', body), invalidatesTags: ['Employee'] }),
    updateEmployee: b.mutation<T.Employee, { id: string } & Partial<T.Employee>>({
      query: ({ id, ...body }) => ({ url: `/employees/${enc(id)}`, method: 'PATCH', body }),
      invalidatesTags: (_r, _e, { id }) => ['Employee', { type: 'Employee', id }, 'Version'],
    }),
    deleteEmployee: b.mutation<void, string>({ query: (id) => ({ url: `/employees/${enc(id)}`, method: 'DELETE' }), invalidatesTags: ['Employee'] }),
    employeeAction: b.mutation<unknown, { id: string; action: 'publish' | 'revert' | 'activate' | 'deactivate' | 'reset' }>({
      query: ({ id, action }) => post(`/employees/${enc(id)}/${action}`),
      invalidatesTags: ['Employee', 'Version'],
    }),
    versions: b.query<T.Version[], string>({ query: (id) => `/employees/${enc(id)}/versions`, transformResponse: list<T.Version>, providesTags: ['Version'] }),
    restoreVersion: b.mutation<unknown, { id: string; versionId: string }>({
      query: ({ id, versionId }) => post(`/employees/${enc(id)}/versions/${enc(versionId)}/restore`),
      invalidatesTags: ['Employee', 'Version'],
    }),
    previewScript: b.mutation<T.ScriptPreview, T.ScriptBundle>({ query: (bundle) => post('/employees/script-bundle/preview', { bundle }) }),
    knowledge: b.query<T.Knowledge[], string>({ query: (id) => `/employees/${enc(id)}/knowledge`, transformResponse: list<T.Knowledge>, providesTags: ['Knowledge'] }),
    addKnowledge: b.mutation<T.Knowledge, { id: string; text: string; category?: string }>({
      query: ({ id, ...item }) => post(`/employees/${enc(id)}/knowledge`, [item]),
      invalidatesTags: ['Knowledge'],
    }),
    deleteKnowledge: b.mutation<void, { id: string; kid: string }>({
      query: ({ id, kid }) => ({ url: `/employees/${enc(id)}/knowledge/${enc(kid)}`, method: 'DELETE' }),
      invalidatesTags: ['Knowledge'],
    }),
    sandboxChat: b.mutation<{ reply: string; [k: string]: unknown }, { id: string; messages: T.ChatTurn[] }>({
      query: ({ id, messages }) => post(`/employees/${enc(id)}/sandbox/chat`, { messages }),
    }),
    webTestCall: b.mutation<T.TestCallResult, string>({ query: (id) => post(`/employees/${enc(id)}/web-test-call`), invalidatesTags: ['Call'] }),
    outboundTestCall: b.mutation<T.TestCallResult, { id: string; to_number: string }>({
      query: ({ id, to_number }) => post(`/employees/${enc(id)}/outbound-test-call`, { to_number, from_choice: 'auto' }),
      invalidatesTags: ['Call', 'Me'],
    }),
    leadWebhook: b.query<T.LeadWebhook, string>({ query: (id) => `/employees/${enc(id)}/lead-webhook`, providesTags: ['Webhook'] }),
    enableLeadWebhook: b.mutation<T.LeadWebhook, string>({ query: (id) => post(`/employees/${enc(id)}/lead-webhook`), invalidatesTags: ['Webhook'] }),
    rotateLeadSecret: b.mutation<T.LeadWebhook, string>({ query: (id) => post(`/employees/${enc(id)}/lead-webhook/rotate-secret`), invalidatesTags: ['Webhook'] }),
    testLeadWebhook: b.mutation<{ ok: boolean; error?: string; lead_id?: string }, { id: string; name: string; phone: string }>({
      query: ({ id, name, phone }) => post(`/employees/${enc(id)}/lead-webhook/test`, { payload: { name, phone }, dispatch: true }),
      invalidatesTags: ['Lead', 'Call'],
    }),
    deliveries: b.query<T.Delivery[], string>({ query: (id) => `/employees/${enc(id)}/deliveries`, transformResponse: list<T.Delivery>, providesTags: ['Delivery'] }),
    addDelivery: b.mutation<T.Delivery, { id: string } & Partial<T.Delivery>>({
      query: ({ id, ...body }) => post(`/employees/${enc(id)}/deliveries`, body),
      invalidatesTags: ['Delivery'],
    }),
    deleteDelivery: b.mutation<void, { id: string; did: string }>({
      query: ({ id, did }) => ({ url: `/employees/${enc(id)}/deliveries/${enc(did)}`, method: 'DELETE' }),
      invalidatesTags: ['Delivery'],
    }),
    testDelivery: b.mutation<unknown, { id: string; did: string }>({ query: ({ id, did }) => post(`/employees/${enc(id)}/deliveries/${enc(did)}/test`) }),

    // ---- campaigns ----
    campaigns: b.query<T.Campaign[], { employee_id?: string } | void>({
      query: (p) => `/campaigns${qs(p || {})}`,
      transformResponse: list<T.Campaign>,
      providesTags: ['Campaign'],
    }),
    campaign: b.query<T.Campaign, string>({ query: (id) => `/campaigns/${enc(id)}`, providesTags: (_r, _e, id) => ['Campaign', { type: 'Campaign', id }] }),
    campaignContacts: b.query<T.Contact[], { id: string; bucket?: string }>({
      query: ({ id, bucket }) => `/campaigns/${enc(id)}/contacts${qs({ limit: 500, bucket })}`,
      transformResponse: list<T.Contact>,
      providesTags: ['Campaign'],
    }),
    createCampaign: b.mutation<T.Campaign, Partial<T.Campaign>>({ query: (body) => post('/campaigns', body), invalidatesTags: ['Campaign'] }),
    addContacts: b.mutation<T.ImportSummary, { id: string; contacts: T.NewContact[] }>({
      query: ({ id, contacts }) => post(`/campaigns/${enc(id)}/contacts`, { contacts }),
      invalidatesTags: ['Campaign'],
    }),
    campaignAction: b.mutation<unknown, { id: string; action: 'launch' | 'pause' | 'resume' | 'cancel' | 'retry-exhausted' }>({
      query: ({ id, action }) => post(`/campaigns/${enc(id)}/${action}`),
      invalidatesTags: ['Campaign', 'Me'],
    }),
    deleteCampaign: b.mutation<void, string>({ query: (id) => ({ url: `/campaigns/${enc(id)}`, method: 'DELETE' }), invalidatesTags: ['Campaign'] }),
    contactAction: b.mutation<unknown, { id: string; cid: string; action: 'call-now' | 'retry' | 'cancel' }>({
      query: ({ id, cid, action }) => post(`/campaigns/${enc(id)}/contacts/${enc(cid)}/${action}`),
      invalidatesTags: ['Campaign', 'Call'],
    }),
    bulkContactAction: b.mutation<unknown, { id: string; action: 'call-now' | 'retry' | 'cancel'; contact_ids: string[] }>({
      query: ({ id, action, contact_ids }) => post(`/campaigns/${enc(id)}/contacts/bulk-action`, { action: action.replace('-', '_'), contact_ids }),
      invalidatesTags: ['Campaign', 'Call'],
    }),

    // ---- calls ----
    calls: b.query<T.Call[], T.CallFilters & { limit?: number }>({ query: (f) => `/calls${qs({ limit: 100, ...callParams(f) })}`, transformResponse: list<T.Call>, providesTags: ['Call'] }),
    call: b.query<T.Call, string>({ query: (id) => `/calls/${enc(id)}`, providesTags: (_r, _e, id) => [{ type: 'Call', id }] }),
    liveCalls: b.query<T.Call[], void>({ query: () => '/calls/live', transformResponse: list<T.Call>, providesTags: ['Call'] }),
    callSummary: b.query<T.CallSummary, T.CallFilters | void>({
      query: (p) => `/calls/summary${qs(callParams(p || {}))}`,
      providesTags: ['Call'],
    }),
    redial: b.mutation<unknown, string>({ query: (id) => post(`/calls/${enc(id)}/redial`), invalidatesTags: ['Call'] }),

    // ---- leads ----
    leads: b.query<T.Lead[], T.LeadFilters>({ query: (f) => `/leads${qs({ limit: 200, ...f })}`, transformResponse: list<T.Lead>, providesTags: ['Lead'] }),
    leadSummary: b.query<T.LeadSummary, void>({ query: () => '/leads/summary', providesTags: ['Lead'] }),
    leadBreakdown: b.query<T.Breakdown, { by?: string } | void>({ query: (p) => `/leads/breakdown${qs(p || {})}`, providesTags: ['Lead'] }),
    updateLead: b.mutation<T.Lead, { id: string } & Partial<T.Lead>>({
      query: ({ id, ...body }) => ({ url: `/leads/${enc(id)}`, method: 'PATCH', body }),
      invalidatesTags: ['Lead'],
    }),
    markCalled: b.mutation<unknown, string>({ query: (id) => post(`/leads/${enc(id)}/mark-called`), invalidatesTags: ['Lead'] }),
    notes: b.query<T.Note[], string>({ query: (lead_id) => `/leads/notes${qs({ lead_id })}`, transformResponse: list<T.Note>, providesTags: ['Note'] }),
    addNote: b.mutation<T.Note, { lead_id: string; text: string }>({ query: (body) => post('/leads/notes', body), invalidatesTags: ['Note'] }),
    deleteNote: b.mutation<void, string>({ query: (id) => ({ url: `/leads/notes/${enc(id)}`, method: 'DELETE' }), invalidatesTags: ['Note'] }),

    // ---- inbound ----
    inboundMessages: b.query<T.InboundMessage[], string>({ query: (status) => `/inbound/messages${qs({ status })}`, transformResponse: list<T.InboundMessage>, providesTags: ['Inbound'] }),
    markMessageDone: b.mutation<unknown, { id: string; done: boolean }>({ query: ({ id, done }) => post(`/inbound/messages/${enc(id)}/done`, { done }), invalidatesTags: ['Inbound'] }),
    missedCalls: b.query<T.Call[], void>({ query: () => '/inbound/missed', transformResponse: list<T.Call>, providesTags: ['Inbound', 'Call'] }),

    // ---- numbers ----
    numbers: b.query<T.PhoneNumber[], void>({ query: () => '/numbers', transformResponse: list<T.PhoneNumber>, providesTags: ['Number'] }),
    updateNumber: b.mutation<unknown, { id: string } & Partial<T.PhoneNumber>>({
      query: ({ id, ...body }) => ({ url: `/numbers/${enc(id)}`, method: 'PATCH', body }),
      invalidatesTags: ['Number', 'Employee'],
    }),
    releaseNumber: b.mutation<void, string>({ query: (id) => ({ url: `/numbers/${enc(id)}`, method: 'DELETE' }), invalidatesTags: ['Number'] }),
    inventory: b.query<T.InventoryNumber[], void>({ query: () => '/numbers/voicelink/inventory?country_code=IN', transformResponse: list<T.InventoryNumber> }),
    kycStatus: b.query<T.KycStatus, void>({ query: () => '/numbers/voicelink/kyc/status', providesTags: ['Number'] }),
    kycStates: b.query<{ state: string }[], void>({ query: () => '/numbers/voicelink/kyc/locations' }),
    kycCities: b.query<{ city: string }[], string>({ query: (state) => `/numbers/voicelink/kyc/locations/${enc(state)}` }),
    kycStep: b.mutation<T.KycStatus & { request_id?: string }, { step: 'step1' | 'pan' | 'gst' | 'aadhaar-init' | 'aadhaar-callback' | 'final-submit'; body: Record<string, unknown> }>({
      query: ({ step, body }) => post(`/numbers/voicelink/kyc/${step}`, body),
      invalidatesTags: ['Number'],
    }),
    purchaseNumber: b.mutation<T.PhoneNumber, { did_id: string }>({ query: (body) => post('/numbers/voicelink/purchase', body), invalidatesTags: ['Number', 'Me', 'Billing'] }),
    channels: b.query<T.Channels, void>({ query: () => '/numbers/channels', providesTags: ['Number'] }),
    channelQuote: b.mutation<T.ChannelQuote, { count: number }>({ query: (body) => post('/numbers/channels/quote', body) }),
    channelConfirm: b.mutation<unknown, { quote_id: string }>({ query: (body) => post('/numbers/channels/confirm', body), invalidatesTags: ['Number', 'Me', 'Billing'] }),
    assignNumber: b.mutation<unknown, { id: string; number_id: string | null }>({
      query: ({ id, number_id }) => ({ url: `/employees/${enc(id)}/number`, method: 'PUT', body: { number_id } }),
      invalidatesTags: ['Employee', 'Number'],
    }),

    // ---- billing ----
    billing: b.query<T.Billing, void>({ query: () => '/billing', providesTags: ['Billing'] }),
    payments: b.query<T.Payment[], void>({ query: () => '/billing/payments?limit=50', transformResponse: list<T.Payment>, providesTags: ['Billing'] }),
    transactions: b.query<T.Transaction[], void>({ query: () => '/billing/transactions?limit=50&offset=0', transformResponse: list<T.Transaction>, providesTags: ['Billing'] }),
    usage: b.query<T.Usage, number>({ query: (days) => `/billing/usage?days=${days}`, providesTags: ['Billing'] }),
    statement: b.query<T.Statement, { from?: string; to?: string }>({ query: (p) => `/billing/statement${qs(p)}`, providesTags: ['Billing'] }),
    // Idempotency-Key makes a double-clicked "Continue" reuse the same order.
    createTopup: b.mutation<T.Topup, { amount_inr: number; idempotency_key: string }>({
      query: ({ idempotency_key, ...body }) => ({ ...post('/billing/orders', body), headers: { 'Idempotency-Key': idempotency_key } }),
    }),
    confirmTopup: b.mutation<T.Topup, { order_id: string; razorpay_payment_id?: string; razorpay_signature?: string }>({
      query: ({ order_id, ...body }) => post(`/billing/orders/${enc(order_id)}/confirm`, body),
      invalidatesTags: ['Billing', 'Me'],
    }),

    // ---- developers ----
    apiKeys: b.query<T.ApiKey[], void>({ query: () => '/api-keys', transformResponse: list<T.ApiKey>, providesTags: ['ApiKey'] }),
    createApiKey: b.mutation<T.ApiKey & { key?: string; secret?: string }, { name: string }>({ query: (body) => post('/api-keys', body), invalidatesTags: ['ApiKey'] }),
    revokeApiKey: b.mutation<void, string>({ query: (id) => ({ url: `/api-keys/${enc(id)}`, method: 'DELETE' }), invalidatesTags: ['ApiKey'] }),
  }),
})

export const {
  useLoginMutation, useSignupMutation, useMeQuery, useUpdateWorkspaceMutation,
  useVoicesQuery, useEmployeesQuery, useEmployeeQuery, useEmployeeStatsQuery, useCreateEmployeeMutation, useUpdateEmployeeMutation,
  useDeleteEmployeeMutation, useEmployeeActionMutation, useVersionsQuery, useRestoreVersionMutation, usePreviewScriptMutation,
  useKnowledgeQuery, useAddKnowledgeMutation, useDeleteKnowledgeMutation, useSandboxChatMutation, useWebTestCallMutation,
  useOutboundTestCallMutation, useLeadWebhookQuery, useEnableLeadWebhookMutation, useRotateLeadSecretMutation, useTestLeadWebhookMutation,
  useDeliveriesQuery, useAddDeliveryMutation, useDeleteDeliveryMutation, useTestDeliveryMutation,
  useCampaignsQuery, useCampaignQuery, useCampaignContactsQuery, useCreateCampaignMutation, useAddContactsMutation,
  useCampaignActionMutation, useDeleteCampaignMutation, useContactActionMutation, useBulkContactActionMutation,
  useCallsQuery, useCallQuery, useLiveCallsQuery, useCallSummaryQuery, useRedialMutation,
  useLeadsQuery, useLeadSummaryQuery, useLeadBreakdownQuery, useUpdateLeadMutation, useMarkCalledMutation, useNotesQuery, useAddNoteMutation, useDeleteNoteMutation,
  useInboundMessagesQuery, useMarkMessageDoneMutation, useMissedCallsQuery,
  useNumbersQuery, useUpdateNumberMutation, useReleaseNumberMutation, useInventoryQuery, useKycStatusQuery, useKycStatesQuery, useKycCitiesQuery, useKycStepMutation,
  usePurchaseNumberMutation, useChannelsQuery, useChannelQuoteMutation, useChannelConfirmMutation, useAssignNumberMutation,
  useBillingQuery, usePaymentsQuery, useTransactionsQuery, useUsageQuery, useStatementQuery, useCreateTopupMutation, useConfirmTopupMutation,
  useApiKeysQuery, useCreateApiKeyMutation, useRevokeApiKeyMutation,
} = api
