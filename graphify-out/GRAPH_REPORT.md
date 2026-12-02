# Graph Report - clone  (2026-12-02)

## Corpus Check
- 76 files · ~46,878 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 2 file(s) not represented in the graph (top: (none) 2)

## Summary
- 1108 nodes · 3634 edges · 53 communities (42 shown, 11 thin omitted)
- Extraction: 92% EXTRACTED · 8% INFERRED · 0% AMBIGUOUS · INFERRED: 280 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- billing.py
- Ctx
- App.tsx
- services.py
- misc.py
- types.ts
- numbers.py
- package.json
- leads.py
- Button
- calls.py
- Conversations.tsx
- CampaignNew.tsx
- EmployeeDetail.tsx
- Leads.tsx
- Billing.tsx
- auth.py
- main.py
- main.py
- employees.py
- test_failover.py
- get
- voice_ai.py
- models.py
- employee_out
- app/__init__.py
- _available
- post
- test_lead_intake.py
- compilerOptions
- row
- CustomApi
- conftest.py
- Numbers.tsx
- seed.py
- signup
- create_campaign
- Knowledge
- create_hook
- count_routes.py
- test_billing.py
- csv.ts
- logging
- README.md
- {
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
}
- calls_out
- razorpay_webhook
- VaaniDesk — backend
- analytics.py
- delete
- _RedactTokens
- VoiceEngine

## God Nodes (most connected - your core abstractions)
1. `Ctx` - 122 edges
2. `Button()` - 48 edges
3. `utcnow()` - 47 edges
4. `Card()` - 45 edges
5. `Employee` - 44 edges
6. `QueryState()` - 43 edges
7. `Call` - 39 edges
8. `row()` - 39 edges
9. `Empty()` - 36 edges
10. `PageHeader()` - 35 edges

## Surprising Connections (you probably didn't know these)
- `Real vs simulated` --references--> `FailoverChain`  [INFERRED]
  clone/backend/README.md → clone/backend/app/providers/voice_ai.py
- `_err()` --indirect_call--> `request_id()`  [INFERRED]
  clone/backend/app/routers/misc.py → clone/backend/app/main.py
- `razorpay_webhook()` --uses--> `Payment`  [INFERRED]
  clone/backend/app/routers/billing.py → clone/backend/app/models.py
- `login()` --uses--> `User`  [INFERRED]
  clone/backend/app/routers/auth.py → clone/backend/app/models.py
- `refresh()` --uses--> `User`  [INFERRED]
  clone/backend/app/routers/auth.py → clone/backend/app/models.py

## Import Cycles
- None detected.

## Communities (53 total, 11 thin omitted)

### Community 0 - "billing.py"
Cohesion: 0.13
Nodes (29): Payment, Transaction, billing(), create_order(), fulfil(), get_settings(), get_setup_call(), invoice() (+21 more)

### Community 1 - "Ctx"
Cohesion: 0.12
Nodes (42): Contact, ContactList, _add_contacts(), bulk_action(), BulkAction, _camp(), campaign_analytics(), campaign_live() (+34 more)

### Community 2 - "App.tsx"
Cohesion: 0.06
Nodes (49): App(), Billing, CampaignDetail, CampaignNew, Campaigns, Conversations, Developers, EmployeeDetail (+41 more)

### Community 3 - "services.py"
Cohesion: 0.11
Nodes (30): Call, Campaign, Employee, ScheduledCall, utcnow(), get_telephony(), redial(), _emit_campaign() (+22 more)

### Community 4 - "misc.py"
Cohesion: 0.12
Nodes (25): ApiKeyIn, call_now_scheduled(), cancel_scheduled(), create_key(), _err(), inbound_done(), inbound_messages(), inbound_missed() (+17 more)

### Community 5 - "types.ts"
Cohesion: 0.05
Nodes (44): draftBundle(), ApiKey, AuthResponse, Billing, Breakdown, Call, CallFilters, CallSummary (+36 more)

### Community 6 - "numbers.py"
Cohesion: 0.07
Nodes (36): _jwt_secret(), ChannelQuote, PhoneNumber, DialResult, _EnvStub, PlivoTelephony, SimulatorTelephony, Telephony (+28 more)

### Community 7 - "package.json"
Cohesion: 0.07
Nodes (36): dependencies, lucide-react@^1.84.0, react@^18.3.1, react-dom@^18.3.1, react-redux@^9.3.1, react-router-dom@^6.30.6, recharts@^3.11.3, @reduxjs/toolkit@^2.16.0 (+28 more)

### Community 8 - "leads.py"
Cohesion: 0.13
Nodes (21): Lead, LeadNote, emp_dep(), add_note(), breakdown(), delete_note(), fields(), _filtered() (+13 more)

### Community 9 - "Button"
Cohesion: 0.17
Nodes (27): Badge(), Button(), Card(), Copy(), cx(), Field(), Input(), Select() (+19 more)

### Community 10 - "calls.py"
Cohesion: 0.17
Nodes (4): get_db(), _sqlite_pragmas(), _date(), recording()

### Community 11 - "Conversations.tsx"
Cohesion: 0.09
Nodes (27): badgeTones, Drawer(), ErrorBox(), Modal(), Spinner(), Toast, ToastCtx, ToastProvider() (+19 more)

### Community 12 - "CampaignNew.tsx"
Cohesion: 0.17
Nodes (11): CHANNELS, CHART_COLORS, DAYS, LANGUAGES, OUTCOMES, TIERS, Tier, channelIcon (+3 more)

### Community 13 - "EmployeeDetail.tsx"
Cohesion: 0.07
Nodes (5): ChatTurn, Employee, Bubble(), TAB_LIST, TabKey

### Community 14 - "Leads.tsx"
Cohesion: 0.12
Nodes (26): PageHeader(), Stat(), StatusBadge(), Tabs(), TAGS, ago(), duration(), list() (+18 more)

### Community 15 - "Billing.tsx"
Cohesion: 0.20
Nodes (19): Empty(), QueryState(), Table(), Td(), dateTime(), inr(), Billing(), Payments() (+11 more)

### Community 16 - "auth.py"
Cohesion: 0.19
Nodes (15): login(), LoginIn, me(), _me(), MePatch, patch_me(), refresh(), RefreshIn (+7 more)

### Community 18 - "main.py"
Cohesion: 0.24
Nodes (5): _error(), http_error(), request_id(), unhandled(), validation_error()

### Community 19 - "employees.py"
Cohesion: 0.16
Nodes (16): WebhookEvent, get_voice_ai(), call_number(), get_bundle(), map_payload(), outbound_test_call(), _sandbox(), sandbox_call() (+8 more)

### Community 20 - "test_failover.py"
Cohesion: 0.13
Nodes (11): AllProvidersFailed, build_chain(), FailoverChain, SimLLM, Down, Slow, test_all_failing_with_fallback_disabled_raises(), test_all_real_providers_failing_falls_back_to_simulator() (+3 more)

### Community 21 - "get"
Cohesion: 0.10
Nodes (26): _cfg(), dismiss_suggestion(), emp_calls(), emp_campaigns(), gcal(), gcal_connect(), gcal_reuse(), gcal_test() (+18 more)

### Community 22 - "voice_ai.py"
Cohesion: 0.13
Nodes (7): _capture_value(), Conversation, SarvamSTT, _script_lines(), silent_wav(), SimTTS, validate_clip()

### Community 23 - "models.py"
Cohesion: 0.15
Nodes (11): ApiKey, _created(), _id(), new_id(), Workspace, _signature_ok(), ctx_for_token(), current() (+3 more)

### Community 24 - "employee_out"
Cohesion: 0.22
Nodes (8): CustomApiIn, DeliveryIn, put_capture_vars(), put_outcome_prompts(), put_pre_vars(), set_number(), Variable, VariablesIn

### Community 25 - "app/__init__.py"
Cohesion: 0.13
Nodes (5): build_services(), run_live_call(), build_tts_chain(), _TierTTS, tts_preferences()

### Community 26 - "_available"
Cohesion: 0.12
Nodes (6): _available(), CartesiaTTS, _llm_messages(), OpenAILLM, SarvamLLM, SarvamTTS

### Community 27 - "post"
Cohesion: 0.18
Nodes (17): EmployeeVersion, activate(), apply_bundle(), _apply_fields(), create_employee(), deactivate(), EmployeeIn, EmployeePatch (+9 more)

### Community 29 - "compilerOptions"
Cohesion: 0.12
Nodes (16): compilerOptions, isolatedModules, jsx, lib, module, moduleResolution, noEmit, noFallthroughCasesInSwitch (+8 more)

### Community 30 - "row"
Cohesion: 0.23
Nodes (11): Delivery, create_delivery(), _delivery(), _delivery_out(), emp_scheduled(), list_deliveries(), list_knowledge(), patch_delivery() (+3 more)

### Community 31 - "CustomApi"
Cohesion: 0.20
Nodes (13): CustomApi, _api(), _api_out(), create_api(), create_whatsapp(), delete_api(), gcal_patch(), list_apis() (+5 more)

### Community 32 - "conftest.py"
Cohesion: 0.22
Nodes (5): auth(), client(), employee(), wait_for(), test_launched_campaign_calls_every_contact_and_charges_credits()

### Community 34 - "seed.py"
Cohesion: 0.17
Nodes (12): Base, InboundMessage, User, SimSTT, create_account(), _apply(), call_cost_paise(), credit() (+4 more)

### Community 35 - "signup"
Cohesion: 0.23
Nodes (7): signup(), test_login_with_correct_and_wrong_password(), test_owner_can_rename_workspace(), test_refresh_issues_new_access_token_and_rejects_access_token(), test_signup_rejects_duplicate_email(), test_signup_returns_tokens_and_grants_welcome_credits(), test_employees_are_isolated_between_workspaces()

### Community 36 - "create_campaign"
Cohesion: 0.20
Nodes (7): _apply_settings(), CampaignIn, CampaignPatch, create_campaign(), patch_campaign(), put_settings(), Settings

### Community 37 - "Knowledge"
Cohesion: 0.29
Nodes (9): Knowledge, add_knowledge(), _add_knowledge(), knowledge_budget(), teach(), teach_image(), _teach_upload(), teach_voice() (+1 more)

### Community 38 - "create_hook"
Cohesion: 0.36
Nodes (7): create_hook(), get_hook(), hook_consent(), _hook_out(), patch_hook(), rotate_secret(), _save_hook()

### Community 40 - "test_billing.py"
Cohesion: 0.33
Nodes (3): _balance(), test_cannot_verify_another_workspaces_order(), test_verify_checks_razorpay_signature_when_secret_configured()

### Community 41 - "csv.ts"
Cohesion: 0.38
Nodes (4): RFC-4180, normalizePhone(), parseCsv(), loadCsv()

### Community 42 - "logging"
Cohesion: 0.19
Nodes (4): Hub, test_event_publish_after_shutdown_is_dropped_not_raised(), test_unhandled_exception_returns_500_envelope_with_request_id(), test_websocket_tokens_are_redacted_from_server_logs()

### Community 46 - "calls_out"
Cohesion: 0.36
Nodes (7): export_csv(), filtered(), get_call(), list_calls(), live(), summary(), calls_out()

### Community 48 - "VaaniDesk — backend"
Cohesion: 0.29
Nodes (6): API conventions, Environment, Known limits, Real vs simulated, Run, VaaniDesk — backend

### Community 50 - "delete"
Cohesion: 0.33
Nodes (4): delete_delivery(), delete_employee(), delete_knowledge(), gcal_delete()

## Knowledge Gaps
- **2 isolated node(s):** `RFC-4180`, `{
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
}`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 340 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **11 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Ctx` connect `misc.py` to `billing.py`, `Ctx`, `seed.py`, `services.py`, `create_campaign`, `numbers.py`, `leads.py`, `calls.py`, `calls_out`, `auth.py`, `employees.py`, `get`, `models.py`, `post`?**
  _High betweenness centrality (0.043) - this node is a cross-community bridge._
- **Are the 95 inferred relationships involving `Ctx` (e.g. with `me()` and `_me()`) actually correct?**
  _`Ctx` has 95 INFERRED edges - model-reasoned connections that need verification._
- **What connects `RFC-4180`, `{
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
}` to the rest of the system?**
  _2 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `billing.py` be split into smaller, more focused modules?**
  _Cohesion score 0.1282051282051282 - nodes in this community are weakly interconnected._
- **Why does `Employee` connect `services.py` to `Ctx`, `seed.py`, `create_campaign`, `create_hook`, `numbers.py`, `leads.py`, `calls.py`, `calls_out`, `employees.py`, `get`, `models.py`, `employee_out`, `post`?**
  _High betweenness centrality (0.014) - this node is a cross-community bridge._
- **Are the 32 inferred relationships involving `Employee` (e.g. with `export_csv()` and `redial()`) actually correct?**
  _`Employee` has 32 INFERRED edges - model-reasoned connections that need verification._
- **Should `Ctx` be split into smaller, more focused modules?**
  _Cohesion score 0.11764705882352941 - nodes in this community are weakly interconnected._