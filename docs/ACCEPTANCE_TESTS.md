# Acceptance test report

Generated from the pytest JUnit output of the run on 16 Dec 2026, 16:39 IST: **107 PASS / 0 FAIL** out of 107 automated tests.

Automated tests use deterministic stand-ins for Alpaca, Gemini, Resend and the Gmail relay (HTTP-level mocks for Gemini and Resend, so the real client code runs). They prove the system's logic. Live integrations are listed separately below, with evidence from the deployed system.

## News and AI (Gemini)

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
| `test_gemini_schema_valid_and_tokens_tracked` | PASS |
| `test_gemini_incorrect_json_is_retried_then_no_trade` | PASS |
| `test_gemini_rate_limit_keeps_event_pending` | PASS |
| `test_gemini_outage` | PASS |
| `test_gemini_budget_enforced` | PASS |
| `test_unsupported_ticker_claim_forces_no_trade` | PASS |
| `test_contradictory_sources_low_confidence_no_trade` | PASS |
| `test_missing_evidence_scores_zero` | PASS |
| `test_low_confidence_no_trade` | PASS |
| `test_gemini_overload_retries_on_fallback_model` | PASS |
| `test_press_release_feeds_ingested_with_ticker_and_trust` | PASS |
| `test_business_wire_keeps_english_original_only` | PASS |
| `test_owner_source_set_reads_only_the_chosen_sources` | PASS |
| `test_pr_newswire_translations_are_dropped` | PASS |
| `test_every_stored_excerpt_is_at_most_300_chars` | PASS |

## Trading, risk and execution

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
| `test_base_url_with_v2_suffix_accepted` | PASS |
| `test_liquidity_threshold_scales_for_iex_only_volume` | PASS |

## Learning

| Test | Result |
|---|---|
| `test_single_losing_trade_does_not_change_credibility` | PASS |
| `test_accurate_event_negative_reaction_does_not_punish_source` | PASS |
| `test_incorrect_interpretation_recorded_separately` | PASS |
| `test_credibility_updates_after_min_samples_with_bounded_step` | PASS |
| `test_learning_history_is_idempotent` | PASS |

## Email instructions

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

## Email via Gmail relay, questions and BCC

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
| `test_question_answered_from_records_in_thread_with_owner_bcc` | PASS |
| `test_bcc_not_claimed_when_old_relay_does_not_confirm_it` | PASS |
| `test_owner_bcc_only_on_emails_to_squad_1` | PASS |
| `test_unanswerable_question_says_so` | PASS |
| `test_every_squad_1_email_gets_a_threaded_reply` | PASS |

## Dashboards, access control, recovery, scheduling and reporting

| Test | Result |
|---|---|
| `test_karthik_access` | PASS |
| `test_family_rep_access_and_isolation` | PASS |
| `test_owner_access` | PASS |
| `test_unauthorised_access_rejected` | PASS |
| `test_health_reports_database_outage` | PASS |
| `test_quiet_day_report_sent_once` | PASS |
| `test_report_not_marked_sent_when_send_fails` | PASS |
| `test_alpaca_outage_does_not_crash_and_blocks_trading` | PASS |
| `test_duplicate_job_prevention_and_lock` | PASS |
| `test_expired_lock_is_taken_over_after_crash` | PASS |
| `test_restart_recovers_pending_email_and_state` | PASS |
| `test_gemini_outage_tick_makes_no_trades` | PASS |
| `test_open_access_mode_serves_views_without_sign_in` | PASS |
| `test_dashboard_never_shows_personal_addresses_names_or_test_emails` | PASS |

## Live checks on the deployed system

Full plan and results with evidence: `docs/test-records/`.

| Check | Result | Evidence / note |
|---|---|---|
| Alpaca paper account verification and reconciliation | PASS | 16 Dec: paper endpoint only (live endpoint refused), account ACTIVE, equity $100,000; broker and database agree |
| Alpaca orders and fills | NOT TESTED live | Placed only when news qualifies at a market open; never forced. Covered by automated tests |
| Live news ingestion (SEC EDGAR, Federal Reserve, Company IR, CNBC Earnings, Business Wire, PR Newswire) | PASS | 16 Dec: all feeds reachable, fetched at set intervals, never blocked |
| FRED live ingestion | PASS | 16 Dec: observations ingested with the API key |
| BLS live ingestion with key | PENDING | Key set on 16 Dec; first keyed fetch to be confirmed |
| Gemini live analysis | PASS | 20 stored analyses on gemini-3.5-flash-lite and the gemini-3.1-flash-lite fallback, all schema-valid |
| Supabase schema | PASS | 16 Dec: 26 tables, 300 columns match the code, RLS on all, no orphan rows, no secrets in data |
| pg_cron scheduler | PASS | Tick every minute since 15 Dec; all ticks ok during the 16 Dec load test |
| Public deployment (Render + Vercel) | PASS | All pages and tabs load at desktop and phone width with no console errors |
| Load (20 users, 600 read-only requests) | PASS | 0.3% errors; pages ~0.05 s; overview and owner APIs ~4 s under load |
| Gmail relay outbound (report reaches squad_1) | PASS | Daily report 15 Dec and test email 16 Dec sent with Gmail message ids |
| Owner BCC | PASS | 16 Dec: relay confirmed the BCC; owner confirmed receipt |
| Gmail relay inbound from squad_1 (incl. Gmail's DMARC/DKIM result), questions and threaded replies | PENDING | Awaiting live emails from squad_1; covered by automated tests |
| Resend path (optional alternative) | NOT TESTED | Not in use |
| 20 completed round-trip trades | IN PROGRESS | Pilot runs to 18 Dec; never forced |
