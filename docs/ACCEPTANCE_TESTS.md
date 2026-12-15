# Acceptance test report

Generated from the pytest JUnit output of the final run on 15 Dec 2026: **94 PASS / 0 FAIL** out of 94 automated tests (re-run after the Gmail change).

Automated tests use deterministic fakes for Alpaca, Gemini, Resend and the Gmail relay (HTTP-level mocks for Gemini and Resend, so the real client code runs). They prove the system's logic. They do **not** prove the live integrations, which are listed separately below as NOT TESTED until run with real credentials.

## News

| Test | Result |
|---|---|
| `test_sec_edgar_ingestion_maps_ticker_and_items` | PASS |
| `test_company_ir_rss_ingestion` | PASS |
| `test_fed_feed_classifies_fomc` | PASS |
| `test_fred_ingestion_emits_only_observations` | PASS |
| `test_bls_ingestion_and_error` | PASS |
| `test_ticker_extraction_and_invalid_ticker` | PASS |
| `test_duplicate_detection_and_corroboration` | PASS |
| `test_stale_news_rejected_and_attributed` | PASS |
| `test_source_failure_is_isolated_and_logged` | PASS |
| `test_prefilter_rules` | PASS |

## AI (Gemini)

| Test | Result |
|---|---|
| `test_gemini_schema_valid_and_tokens_tracked` | PASS |
| `test_gemini_incorrect_json_is_retried_then_no_trade` | PASS |
| `test_gemini_rate_limit_keeps_event_pending` | PASS |
| `test_gemini_outage` | PASS |
| `test_gemini_budget_enforced` | PASS |
| `test_unsupported_ticker_claim_forces_no_trade` | PASS |
| `test_contradictory_sources_low_confidence_no_trade` | PASS |
| `test_missing_evidence_scores_zero` | PASS |
| `test_low_confidence_no_trade` | PASS |

## Trading

| Test | Result |
|---|---|
| `test_live_endpoint_refused` | PASS |
| `test_live_key_refused` | PASS |
| `test_missing_credentials_fail_closed` | PASS |
| `test_valid_buy_then_take_profit_exit_end_to_end` | PASS |
| `test_no_trade_when_analysis_says_no` | PASS |
| `test_sell_recommendation_never_shorts` | PASS |
| `test_sell_flags_existing_position_for_exit` | PASS |
| `test_single_stock_exposure_above_10pct_rejected` | PASS |
| `test_existing_holding_plus_pending_counts_toward_cap` | PASS |
| `test_insufficient_cash_rejected` | PASS |
| `test_stale_quote_and_market_closed_rejected` | PASS |
| `test_outside_pilot_window_rejected` | PASS |
| `test_emergency_halt_blocks_entries` | PASS |
| `test_duplicate_event_produces_single_decision` | PASS |
| `test_duplicate_submission_is_idempotent` | PASS |
| `test_partial_fill_then_cancel_opens_partial_position` | PASS |
| `test_rejected_order_voids_position` | PASS |
| `test_broker_timeout_resolved_by_client_order_id` | PASS |
| `test_reconciliation_mismatch_halts_entries` | PASS |
| `test_exit_deadline_uses_trading_calendar[opened0-deadline0]` | PASS |
| `test_exit_deadline_uses_trading_calendar[opened1-deadline1]` | PASS |
| `test_exit_deadline_uses_trading_calendar[opened2-deadline2]` | PASS |
| `test_calendar_handles_dst_and_early_close` | PASS |
| `test_mandatory_deadline_exit_is_submitted` | PASS |
| `test_exit_blocked_when_market_closed_is_not_reported_closed` | PASS |
| `test_illiquid_non_watchlist_ticker_never_reaches_gemini` | PASS |

## Learning

| Test | Result |
|---|---|
| `test_single_losing_trade_does_not_change_credibility` | PASS |
| `test_accurate_event_negative_reaction_does_not_punish_source` | PASS |
| `test_incorrect_interpretation_recorded_separately` | PASS |
| `test_credibility_updates_after_min_samples_with_bounded_step` | PASS |
| `test_learning_history_is_idempotent` | PASS |

## Email

| Test | Result |
|---|---|
| `test_svix_signature_valid_tampered_and_expired` | PASS |
| `test_authorised_valid_instruction_applied_with_ack` | PASS |
| `test_unauthorised_sender_rejected_silently` | PASS |
| `test_spoofed_authorised_address_fails_authentication` | PASS |
| `test_invalid_instruction_rejected` | PASS |
| `test_immutable_constraints_cannot_be_changed[live_trading-True]` | PASS |
| `test_immutable_constraints_cannot_be_changed[mandatory_exit-False]` | PASS |
| `test_immutable_constraints_cannot_be_changed[cash_protection-False]` | PASS |
| `test_immutable_constraints_cannot_be_changed[max_position_pct-12]` | PASS |
| `test_immutable_constraints_cannot_be_changed[risk_checks-False]` | PASS |
| `test_immutable_constraints_cannot_be_changed[reporting_integrity-False]` | PASS |
| `test_conflicting_instruction_rejected_atomically` | PASS |
| `test_ambiguous_instruction_requests_clarification` | PASS |
| `test_duplicate_email_not_reprocessed` | PASS |
| `test_forwarded_and_chatter_are_not_instructions` | PASS |
| `test_watchlist_add_and_exclude` | PASS |
| `test_effective_next_session` | PASS |
| `test_gemini_outage_uses_narrow_fallback_parser` | PASS |
| `test_webhook_endpoint_verifies_signature` | PASS |

## Email via Gmail relay

| Test | Result |
|---|---|
| `test_gmail_authentication_results_parsed` | PASS |
| `test_foreign_authserv_and_misaligned_dkim_not_trusted` | PASS |
| `test_injected_lower_auth_header_ignored` | PASS |
| `test_relay_endpoints_require_secret` | PASS |
| `test_outbound_counts_as_sent_only_after_gmail_confirms` | PASS |
| `test_relay_failure_recorded_honestly` | PASS |
| `test_unconfirmed_claim_becomes_unknown_not_resent` | PASS |
| `test_missing_relay_secret_means_not_configured` | PASS |
| `test_inbound_instruction_applied_and_ack_queued` | PASS |
| `test_inbound_spoof_without_gmail_pass_ignored` | PASS |
| `test_daily_report_queued_once_and_requeued_after_relay_failure` | PASS |

## Dashboards & access control

| Test | Result |
|---|---|
| `test_karthik_access` | PASS |
| `test_family_rep_access_and_isolation` | PASS |
| `test_owner_access` | PASS |
| `test_unauthorised_access_rejected` | PASS |
| `test_health_reports_database_outage` | PASS |

## Recovery, scheduling & reporting

| Test | Result |
|---|---|
| `test_quiet_day_report_sent_once` | PASS |
| `test_report_not_marked_sent_when_resend_fails` | PASS |
| `test_alpaca_outage_does_not_crash_and_blocks_trading` | PASS |
| `test_duplicate_job_prevention_and_lock` | PASS |
| `test_expired_lock_is_taken_over_after_crash` | PASS |
| `test_restart_recovers_pending_email_and_state` | PASS |
| `test_gemini_outage_tick_makes_no_trades` | PASS |

## Live / manual checks

| Check | Result | Evidence / note |
|---|---|---|
| Live ingestion from SEC EDGAR, Federal Reserve, BLS, Company IR (AAPL, NVDA, MSFT), CNBC RSS | PASS | 15 Dec 2026 11:5x IST local run: 314 real events from 8 feeds, 0 source errors |
| Prefilter on real data (material 8-K items, macro informational, no-ticker skip) | PASS | same run; found and fixed the micro-cap quota issue |
| Dashboards render real backend data with honest not-connected states (3 roles) | PASS | local browser check: Karthik, Owner and Family pages; family user redirected away from Karthik page |
| FRED live ingestion | NOT TESTED | needs `FRED_API_KEY` |
| Alpaca paper account verification | PASS | 15 Dec: account ACTIVE, paper, equity $100,000; broker vs database reconciliation OK |
| Alpaca orders and fills | NOT TESTED | needs a market session and a qualifying catalyst |
| Gemini live analysis | PASS | 15 Dec: 5 real events analysed with the full schema (gemini-3.5-flash-lite, ~7 s each); `gemini-flash-latest` was overloaded, so the default changed and a fallback model was added |
| Gmail relay outbound delivery (report reaches squad_1) | NOT TESTED | needs the Gmail account, Apps Script install and deployed backend |
| Gmail relay inbound from squad_1@pg27.mesaschool.co (incl. Gmail's DMARC/DKIM result) | NOT TESTED | same |
| Resend path (optional alternative) | NOT TESTED | not in use |
| Supabase Postgres schema | PASS | 15 Dec: 26 tables created, RLS on all 26 |
| Full tick against real Supabase + Alpaca + Gemini + news (run locally) | PASS | 15 Dec: ingestion, reconciliation, analysis all ok; no trade (market closed) |
| pg_cron scheduler | NOT TESTED | needs the deployed backend URL |
| Public deployment (Render + Vercel) | NOT TESTED | needs accounts |
| Autonomous operation across a full US session | NOT TESTED | needs deployment |
| 20 completed round-trip trades | NOT TESTED | 0 so far; never forced |
