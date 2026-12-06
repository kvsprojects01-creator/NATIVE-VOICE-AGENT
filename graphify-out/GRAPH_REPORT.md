# Graph Report - clone  (2026-12-06)

## Corpus Check
- 86 files · ~51,735 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 2 file(s) not represented in the graph (top: (none) 2)

## Summary
- 1173 nodes · 3823 edges · 66 communities (54 shown, 12 thin omitted)
- Extraction: 92% EXTRACTED · 8% INFERRED · 0% AMBIGUOUS · INFERRED: 323 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `dc8e07ba`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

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
- models.py
- ui.tsx
- telephony.py
- EmployeeDetail.tsx
- Leads.tsx
- Billing.tsx
- auth.py
- realtime.ts
- main.py
- post
- test_failover.py
- get
- voice_ai.py
- models.py
- employee_out
- app/__init__.py
- SarvamLLM
- post
- test_lead_intake.py
- compilerOptions
- Delivery
- CustomApi
- conftest.py
- Numbers.tsx
- seed.py
- signup
- Settings
- employees.py
- utcnow
- scripts_acceptance.py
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
- calls.py
- razorpay_webhook
- VaaniDesk — backend
- analytics.py
- Auth.tsx
- _RedactTokens
- test_placeholders.py
- dump_routes.py
- Conversations.tsx
- ScheduledCall
- main.tsx
- Shell.tsx
- Billing.tsx
- test_campaigns.py
- Base
- _err
- SarvamTTS
- test_employees.py
- api
- VaaniDesk API routes

## God Nodes (most connected - your core abstractions)
1. `Ctx` - 123 edges
2. `utcnow()` - 51 edges
3. `Employee` - 50 edges
4. `Button()` - 48 edges
5. `Card()` - 45 edges
6. `row()` - 44 edges
7. `QueryState()` - 43 edges
8. `Call` - 41 edges
9. `Empty()` - 36 edges
10. `PageHeader()` - 35 edges

## Surprising Connections (you probably didn't know these)
- `Real vs simulated` --references--> `FailoverChain`  [INFERRED]
  clone/backend/README.md → clone/backend/app/providers/voice_ai.py
- `lifespan()` --uses--> `Base`  [INFERRED]
  clone/backend/app/main.py → clone/backend/app/db.py
- `seed()` --uses--> `Base`  [INFERRED]
  clone/backend/seed.py → clone/backend/app/db.py
- `_err()` --indirect_call--> `request_id()`  [INFERRED]
  clone/backend/app/routers/misc.py → clone/backend/app/main.py
- `Ctx` --uses--> `User`  [INFERRED]
  clone/backend/app/security.py → clone/backend/app/models.py

## Import Cycles
- None detected.

## Communities (66 total, 12 thin omitted)

### Community 0 - "billing.py"
Cohesion: 0.13
Nodes (29): Payment, Transaction, billing(), create_order(), get_settings(), get_setup_call(), invoice(), _order_out() (+21 more)

### Community 1 - "Ctx"
Cohesion: 0.11
Nodes (47): Contact, ContactList, _add_contacts(), _apply_settings(), bulk_action(), _camp(), campaign_analytics(), campaign_live() (+39 more)

### Community 2 - "App.tsx"
Cohesion: 0.19
Nodes (19): App(), Billing, CampaignDetail, CampaignNew, Campaigns, Conversations, Developers, EmployeeDetail (+11 more)

### Community 3 - "services.py"
Cohesion: 0.11
Nodes (22): Campaign, get_voice_ai(), list_campaigns(), emp_campaigns(), _emit_campaign(), recover(), run_forever(), spawn() (+14 more)

### Community 4 - "misc.py"
Cohesion: 0.18
Nodes (15): ApiKey, ApiKeyIn, call_now_scheduled(), cancel_scheduled(), create_key(), inbound_done(), _key_out(), lead_intake() (+7 more)

### Community 5 - "types.ts"
Cohesion: 0.04
Nodes (47): BUCKETS, CHART_COLORS, DAYS, LANGUAGES, OUTCOMES, TIERS, draftBundle(), ApiKey (+39 more)

### Community 6 - "numbers.py"
Cohesion: 0.12
Nodes (30): ChannelQuote, PhoneNumber, aadhaar_callback(), aadhaar_init(), channel_cancel(), channel_confirm(), channel_quote(), channels() (+22 more)

### Community 7 - "package.json"
Cohesion: 0.07
Nodes (37): dependencies, lucide-react@^1.84.0, react@^18.3.1, react-dom@^18.3.1, react-redux@^9.3.1, react-router-dom@^6.30.6, recharts@^3.11.3, @reduxjs/toolkit@^2.16.0 (+29 more)

### Community 8 - "leads.py"
Cohesion: 0.17
Nodes (19): Lead, LeadNote, add_note(), breakdown(), delete_note(), fields(), _filtered(), get_lead() (+11 more)

### Community 9 - "Button"
Cohesion: 0.20
Nodes (27): Badge(), Button(), Card(), Copy(), cx(), ErrorBox(), Field(), Input() (+19 more)

### Community 10 - "models.py"
Cohesion: 0.20
Nodes (5): get_db(), _sqlite_pragmas(), _created(), _id(), new_id()

### Community 11 - "ui.tsx"
Cohesion: 0.12
Nodes (18): badgeTones, Drawer(), Modal(), Toast, ToastCtx, ToastProvider(), toneFor(), useEscape() (+10 more)

### Community 12 - "telephony.py"
Cohesion: 0.16
Nodes (7): DialResult, _EnvStub, get_telephony(), PlivoTelephony, SimulatorTelephony, Telephony, TwilioTelephony

### Community 13 - "EmployeeDetail.tsx"
Cohesion: 0.08
Nodes (3): Bubble(), TAB_LIST, TabKey

### Community 14 - "Leads.tsx"
Cohesion: 0.11
Nodes (20): PageHeader(), Stat(), Tabs(), TAGS, CHANNELS, ago(), duration(), list() (+12 more)

### Community 15 - "Billing.tsx"
Cohesion: 0.20
Nodes (30): Empty(), QueryState(), Spinner(), StatusBadge(), Table(), Td(), dateTime(), inr() (+22 more)

### Community 16 - "auth.py"
Cohesion: 0.16
Nodes (20): User, Workspace, create_account(), login(), _login_blocked(), _login_failed(), _login_key(), _login_ok() (+12 more)

### Community 17 - "realtime.ts"
Cohesion: 0.18
Nodes (8): norm(), routes, Tag, TAGS_BY_EVENT, useRealtime(), backoffMs(), isAuthClose(), WS_CLOSE

### Community 18 - "main.py"
Cohesion: 0.13
Nodes (7): _error(), health(), http_error(), lifespan(), request_id(), unhandled(), validation_error()

### Community 19 - "post"
Cohesion: 0.15
Nodes (15): call_number(), map_payload(), outbound_test_call(), preview_bundle(), switch_mode(), teach_image(), _teach_upload(), teach_voice() (+7 more)

### Community 20 - "test_failover.py"
Cohesion: 0.15
Nodes (10): AllProvidersFailed, build_chain(), FailoverChain, Down, Slow, test_all_failing_with_fallback_disabled_raises(), test_all_real_providers_failing_falls_back_to_simulator(), test_primary_failure_falls_through_to_secondary() (+2 more)

### Community 21 - "get"
Cohesion: 0.18
Nodes (15): _cfg(), emp_scheduled(), gcal(), gcal_reuse(), get_outcome_prompts(), get_pre_vars(), list_actions(), list_knowledge() (+7 more)

### Community 22 - "voice_ai.py"
Cohesion: 0.10
Nodes (8): _capture_value(), CartesiaTTS, Conversation, render_placeholders(), SarvamSTT, _script_lines(), silent_wav(), validate_clip()

### Community 23 - "models.py"
Cohesion: 0.20
Nodes (8): _jwt_secret(), ctx_for_token(), current(), decode_token(), hash_api_key(), hash_password(), make_token(), verify_password()

### Community 24 - "employee_out"
Cohesion: 0.16
Nodes (10): CustomApiIn, DeliveryIn, dismiss_suggestion(), put_capture_vars(), put_outcome_prompts(), put_pre_vars(), reset_training(), _set_cfg() (+2 more)

### Community 25 - "app/__init__.py"
Cohesion: 0.13
Nodes (5): build_services(), run_live_call(), build_tts_chain(), _TierTTS, tts_preferences()

### Community 26 - "SarvamLLM"
Cohesion: 0.25
Nodes (3): _llm_messages(), OpenAILLM, SarvamLLM

### Community 27 - "post"
Cohesion: 0.16
Nodes (20): Employee, EmployeeVersion, apply_bundle(), _apply_fields(), create_employee(), EmployeeIn, EmployeePatch, get_bundle() (+12 more)

### Community 29 - "compilerOptions"
Cohesion: 0.12
Nodes (16): compilerOptions, isolatedModules, jsx, lib, module, moduleResolution, noEmit, noFallthroughCasesInSwitch (+8 more)

### Community 30 - "Delivery"
Cohesion: 0.18
Nodes (12): Delivery, create_delivery(), delete_delivery(), _delivery(), _delivery_out(), list_deliveries(), patch_delivery(), test_api() (+4 more)

### Community 31 - "CustomApi"
Cohesion: 0.29
Nodes (10): CustomApi, _api(), _api_out(), create_api(), create_whatsapp(), gcal_patch(), list_apis(), patch_api() (+2 more)

### Community 32 - "conftest.py"
Cohesion: 0.32
Nodes (3): auth(), client(), employee()

### Community 33 - "Numbers.tsx"
Cohesion: 0.12
Nodes (3): ChannelQuote, InventoryNumber, KYC_STEPS

### Community 34 - "seed.py"
Cohesion: 0.21
Nodes (8): _available(), SimLLM, SimSTT, SimTTS, _finish(), seed(), _sim_engine(), test_seed_is_idempotent_and_demo_user_can_log_in()

### Community 35 - "signup"
Cohesion: 0.23
Nodes (9): signup(), test_login_with_correct_and_wrong_password(), test_owner_can_rename_workspace(), test_refresh_issues_new_access_token_and_rejects_access_token(), test_signup_rejects_duplicate_email(), test_signup_returns_tokens_and_grants_welcome_credits(), test_login_is_throttled_per_ip_and_email_after_repeated_failures(), test_login_throttle_key_is_case_insensitive_email() (+1 more)

### Community 37 - "employees.py"
Cohesion: 0.16
Nodes (18): Knowledge, activate(), add_knowledge(), _add_knowledge(), deactivate(), delete_api(), delete_employee(), delete_knowledge() (+10 more)

### Community 38 - "utcnow"
Cohesion: 0.20
Nodes (14): utcnow(), create_hook(), gcal_connect(), gcal_test(), get_hook(), hook_consent(), _hook_out(), patch_hook() (+6 more)

### Community 40 - "test_billing.py"
Cohesion: 0.33
Nodes (3): _balance(), test_cannot_verify_another_workspaces_order(), test_verify_checks_razorpay_signature_when_secret_configured()

### Community 41 - "csv.ts"
Cohesion: 0.47
Nodes (4): RFC-4180, normalizePhone(), parseCsv(), loadCsv()

### Community 42 - "logging"
Cohesion: 0.16
Nodes (4): Hub, test_event_publish_after_shutdown_is_dropped_not_raised(), test_unhandled_exception_returns_500_envelope_with_request_id(), test_websocket_tokens_are_redacted_from_server_logs()

### Community 46 - "calls.py"
Cohesion: 0.17
Nodes (16): Call, _date(), export_csv(), filtered(), get_call(), list_calls(), live(), recording() (+8 more)

### Community 47 - "razorpay_webhook"
Cohesion: 0.18
Nodes (5): PaymentEvent, fulfil(), razorpay_webhook(), _apply(), credit()

### Community 48 - "VaaniDesk — backend"
Cohesion: 0.29
Nodes (6): API conventions, Environment, Known limits, Real vs simulated, Run, VaaniDesk — backend

### Community 50 - "Auth.tsx"
Cohesion: 0.18
Nodes (7): Wordmark(), baseQuery(), raw, authFetch(), refreshTokens(), tokens, Auth()

### Community 52 - "test_placeholders.py"
Cohesion: 0.16
Nodes (9): VoiceEngine, _converse(), RecordingLLM, test_no_placeholder_anywhere_in_transcript(), test_run_call_passes_contact_csv_columns_to_the_voice_engine(), converse(), test_script_lines_and_llm_system_prompt_are_rendered(), test_unknown_or_hostile_placeholders_render_empty_and_never_crash() (+1 more)

### Community 53 - "dump_routes.py"
Cohesion: 0.21
Nodes (4): flat(), flat(), render(), test_routes_md_matches_live_app()

### Community 54 - "Conversations.tsx"
Cohesion: 0.18
Nodes (9): downloadFile(), errMsg(), CallFilters, TranscriptTurn, pay(), submit(), exportCsv(), DAY_OPTS (+1 more)

### Community 55 - "ScheduledCall"
Cohesion: 0.27
Nodes (9): ScheduledCall, inbound_messages(), inbound_missed(), instant_queue(), instant_sources(), _names(), scheduled_calls(), _scheduled_out() (+1 more)

### Community 56 - "main.tsx"
Cohesion: 0.25
Nodes (6): BRAND_NAME, SUPPORT_EMAIL, FAQ, AppDispatch, RootState, store

### Community 57 - "Shell.tsx"
Cohesion: 0.25
Nodes (9): applyTheme(), BootLoader(), Item, NAV, Shell(), signOut(), systemDark(), Theme (+1 more)

### Community 58 - "Billing.tsx"
Cohesion: 0.18
Nodes (3): Topup, PRESETS, TabKey

### Community 59 - "test_campaigns.py"
Cohesion: 0.32
Nodes (3): wait_for(), test_contacts_accept_nested_vars_from_the_ui_as_well_as_flat_columns(), test_launched_campaign_calls_every_contact_and_charges_credits()

### Community 60 - "Base"
Cohesion: 0.33
Nodes (3): Base, InboundMessage, WebhookEvent

### Community 64 - "api"
Cohesion: 0.50
Nodes (4): api, callParams(), post(), qs()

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
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 357 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **12 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Ctx` connect `Ctx` to `billing.py`, `services.py`, `misc.py`, `employees.py`, `numbers.py`, `utcnow`, `leads.py`, `calls.py`, `auth.py`, `post`, `models.py`, `ScheduledCall`, `post`, `_err`?**
  _High betweenness centrality (0.069) - this node is a cross-community bridge._
- **Are the 112 inferred relationships involving `Ctx` (e.g. with `me()` and `_me()`) actually correct?**
  _`Ctx` has 112 INFERRED edges - model-reasoned connections that need verification._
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
  _Cohesion score 0.13086770981507823 - nodes in this community are weakly interconnected._
- **Why does `utcnow()` connect `utcnow` to `billing.py`, `Ctx`, `seed.py`, `services.py`, `misc.py`, `employees.py`, `numbers.py`, `leads.py`, `models.py`, `calls.py`, `razorpay_webhook`, `post`, `models.py`, `post`, `Delivery`?**
  _High betweenness centrality (0.019) - this node is a cross-community bridge._
- **Are the 36 inferred relationships involving `Employee` (e.g. with `export_csv()` and `redial()`) actually correct?**
  _`Employee` has 36 INFERRED edges - model-reasoned connections that need verification._
- **Should `Ctx` be split into smaller, more focused modules?**
  _Cohesion score 0.10983606557377049 - nodes in this community are weakly interconnected._