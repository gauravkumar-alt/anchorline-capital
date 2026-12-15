-- Anchorline Capital schema (generated from anchorline/models.py). Run once in Supabase SQL editor.

begin;

CREATE TABLE configuration (
	id SERIAL NOT NULL, 
	version INTEGER NOT NULL, 
	values JSONB NOT NULL, 
	effective_from TIMESTAMP WITH TIME ZONE NOT NULL, 
	is_current BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (version)
);

CREATE TABLE email_reports (
	id SERIAL NOT NULL, 
	kind VARCHAR(32) NOT NULL, 
	report_date DATE, 
	recipient VARCHAR(256) NOT NULL, 
	subject TEXT NOT NULL, 
	body_html TEXT, 
	body_text TEXT, 
	resend_id VARCHAR(128), 
	provider VARCHAR(16), 
	status VARCHAR(16) NOT NULL, 
	claimed_at TIMESTAMP WITH TIME ZONE, 
	delivered_at TIMESTAMP WITH TIME ZONE, 
	error TEXT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE families (
	id SERIAL NOT NULL, 
	name VARCHAR(128) NOT NULL, 
	is_demo BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE job_locks (
	name VARCHAR(48) NOT NULL, 
	holder VARCHAR(64), 
	expires_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (name)
);

CREATE TABLE market_calendar (
	session_date DATE NOT NULL, 
	open_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	close_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	fetched_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (session_date)
);

CREATE TABLE market_snapshots (
	id SERIAL NOT NULL, 
	ticker VARCHAR(16) NOT NULL, 
	price FLOAT, 
	bid FLOAT, 
	ask FLOAT, 
	prev_close FLOAT, 
	change_pct FLOAT, 
	volume FLOAT, 
	avg_volume_20d FLOAT, 
	relative_volume FLOAT, 
	volatility_20d FLOAT, 
	trend_5d_pct FLOAT, 
	data_timestamp TIMESTAMP WITH TIME ZONE, 
	feed VARCHAR(16), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE news_sources (
	id SERIAL NOT NULL, 
	key VARCHAR(64) NOT NULL, 
	name VARCHAR(128) NOT NULL, 
	category VARCHAR(32) NOT NULL, 
	url TEXT, 
	base_credibility FLOAT NOT NULL, 
	credibility FLOAT NOT NULL, 
	credibility_version INTEGER NOT NULL, 
	available BOOLEAN NOT NULL, 
	last_success_at TIMESTAMP WITH TIME ZONE, 
	last_error_at TIMESTAMP WITH TIME ZONE, 
	last_error TEXT, 
	consecutive_failures INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (key)
);

CREATE TABLE operating_costs (
	id SERIAL NOT NULL, 
	day DATE NOT NULL, 
	service VARCHAR(32) NOT NULL, 
	metric VARCHAR(48) NOT NULL, 
	quantity FLOAT NOT NULL, 
	free_tier_limit FLOAT, 
	estimated_cost_usd FLOAT NOT NULL, 
	actual_charge_usd FLOAT NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_cost UNIQUE (day, service, metric)
);

CREATE TABLE portfolio_snapshots (
	id SERIAL NOT NULL, 
	equity FLOAT NOT NULL, 
	cash FLOAT NOT NULL, 
	buying_power FLOAT, 
	long_market_value FLOAT, 
	last_equity FLOAT, 
	exposure_pct FLOAT, 
	open_positions INTEGER, 
	source VARCHAR(16) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE positions (
	id SERIAL NOT NULL, 
	ticker VARCHAR(16) NOT NULL, 
	entry_decision_id INTEGER NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	qty FLOAT NOT NULL, 
	entry_price FLOAT, 
	opened_at TIMESTAMP WITH TIME ZONE, 
	opened_session DATE, 
	exit_deadline_session DATE, 
	exit_deadline_at TIMESTAMP WITH TIME ZONE, 
	stop_price FLOAT, 
	target_price FLOAT, 
	invalidation TEXT, 
	exit_rationale TEXT, 
	exit_reason VARCHAR(64), 
	exit_attempts INTEGER NOT NULL, 
	last_exit_error TEXT, 
	closed_at TIMESTAMP WITH TIME ZONE, 
	sector VARCHAR(64), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE scheduler_runs (
	id SERIAL NOT NULL, 
	job VARCHAR(48) NOT NULL, 
	slot VARCHAR(64) NOT NULL, 
	trigger VARCHAR(32), 
	status VARCHAR(16) NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	detail JSONB, 
	error TEXT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_job_slot UNIQUE (job, slot)
);

CREATE TABLE system_events (
	id SERIAL NOT NULL, 
	severity VARCHAR(16) NOT NULL, 
	component VARCHAR(48) NOT NULL, 
	message TEXT NOT NULL, 
	context JSONB, 
	alerted BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_sysevent_created ON system_events (created_at);

CREATE TABLE system_state (
	key VARCHAR(64) NOT NULL, 
	value JSONB, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (key)
);

CREATE TABLE family_allocations (
	id SERIAL NOT NULL, 
	family_id INTEGER NOT NULL, 
	allocation_pct FLOAT NOT NULL, 
	allocated_capital FLOAT NOT NULL, 
	is_demo BOOLEAN NOT NULL, 
	note TEXT, 
	effective_from TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_alloc_pct CHECK (allocation_pct > 0 and allocation_pct <= 100), 
	FOREIGN KEY(family_id) REFERENCES families (id)
);

CREATE TABLE incoming_emails (
	id SERIAL NOT NULL, 
	resend_email_id VARCHAR(128) NOT NULL, 
	provider VARCHAR(16), 
	svix_id VARCHAR(128), 
	from_address VARCHAR(256), 
	to_addresses JSONB, 
	subject TEXT, 
	body_text TEXT, 
	received_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	authentication JSONB, 
	sender_authorised BOOLEAN, 
	classification VARCHAR(32), 
	interpretation JSONB, 
	validation JSONB, 
	outcome VARCHAR(32), 
	config_version INTEGER, 
	reply_email_id INTEGER, 
	PRIMARY KEY (id), 
	UNIQUE (resend_email_id), 
	FOREIGN KEY(reply_email_id) REFERENCES email_reports (id)
);

CREATE TABLE news_events (
	id SERIAL NOT NULL, 
	event_uid VARCHAR(64) NOT NULL, 
	source_id INTEGER NOT NULL, 
	external_id VARCHAR(256) NOT NULL, 
	content_hash VARCHAR(64) NOT NULL, 
	headline TEXT NOT NULL, 
	url TEXT NOT NULL, 
	excerpt TEXT, 
	source_category VARCHAR(32) NOT NULL, 
	published_at TIMESTAMP WITH TIME ZONE, 
	event_at TIMESTAMP WITH TIME ZONE, 
	ingested_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	company VARCHAR(256), 
	ticker VARCHAR(16), 
	classification VARCHAR(64), 
	is_macro BOOLEAN NOT NULL, 
	cluster_id VARCHAR(64) NOT NULL, 
	duplicate_status VARCHAR(32) NOT NULL, 
	verification_status VARCHAR(32) NOT NULL, 
	source_reliability FLOAT, 
	is_stale BOOLEAN NOT NULL, 
	prefilter_status VARCHAR(32) NOT NULL, 
	prefilter_reason TEXT, 
	raw JSONB, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_event_source_ext UNIQUE (source_id, external_id), 
	CONSTRAINT uq_event_hash UNIQUE (content_hash), 
	UNIQUE (event_uid), 
	FOREIGN KEY(source_id) REFERENCES news_sources (id)
);

CREATE INDEX ix_event_cluster ON news_events (cluster_id);

CREATE INDEX ix_event_ticker_pub ON news_events (ticker, published_at);

CREATE TABLE source_performance (
	id SERIAL NOT NULL, 
	source_id INTEGER NOT NULL, 
	dimension VARCHAR(48) NOT NULL, 
	alpha FLOAT NOT NULL, 
	beta FLOAT NOT NULL, 
	n INTEGER NOT NULL, 
	mean FLOAT NOT NULL, 
	ci_low FLOAT, 
	ci_high FLOAT, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_srcperf UNIQUE (source_id, dimension), 
	FOREIGN KEY(source_id) REFERENCES news_sources (id)
);

CREATE TABLE users (
	id SERIAL NOT NULL, 
	username VARCHAR(64) NOT NULL, 
	display_name VARCHAR(128) NOT NULL, 
	role VARCHAR(32) NOT NULL, 
	family_id INTEGER, 
	password_hash VARCHAR(256) NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_users_role CHECK (role in ('investment_head','family_rep','owner')), 
	UNIQUE (username), 
	FOREIGN KEY(family_id) REFERENCES families (id)
);

CREATE TABLE completed_trades (
	id SERIAL NOT NULL, 
	position_id INTEGER NOT NULL, 
	ticker VARCHAR(16) NOT NULL, 
	qty FLOAT NOT NULL, 
	entry_price FLOAT NOT NULL, 
	exit_price FLOAT NOT NULL, 
	entry_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	exit_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	realized_pnl FLOAT NOT NULL, 
	return_pct FLOAT NOT NULL, 
	holding_sessions INTEGER, 
	exit_reason VARCHAR(64), 
	source_id INTEGER, 
	event_id INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (position_id), 
	FOREIGN KEY(position_id) REFERENCES positions (id), 
	FOREIGN KEY(source_id) REFERENCES news_sources (id), 
	FOREIGN KEY(event_id) REFERENCES news_events (id)
);

CREATE TABLE configuration_history (
	id SERIAL NOT NULL, 
	version INTEGER NOT NULL, 
	previous_version INTEGER, 
	changes JSONB NOT NULL, 
	changed_by VARCHAR(128) NOT NULL, 
	source_email_id INTEGER, 
	reason TEXT, 
	effective_from TIMESTAMP WITH TIME ZONE NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(source_email_id) REFERENCES incoming_emails (id)
);

CREATE TABLE news_analysis (
	id SERIAL NOT NULL, 
	event_id INTEGER NOT NULL, 
	cluster_id VARCHAR(64) NOT NULL, 
	model VARCHAR(64), 
	status VARCHAR(32) NOT NULL, 
	recommended_decision VARCHAR(16), 
	confidence FLOAT, 
	analysis JSONB, 
	error TEXT, 
	prompt_tokens INTEGER, 
	output_tokens INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_analysis_cluster UNIQUE (cluster_id), 
	FOREIGN KEY(event_id) REFERENCES news_events (id)
);

CREATE TABLE news_event_relationships (
	id SERIAL NOT NULL, 
	event_a_id INTEGER NOT NULL, 
	event_b_id INTEGER NOT NULL, 
	relation VARCHAR(32) NOT NULL, 
	similarity FLOAT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_event_rel UNIQUE (event_a_id, event_b_id, relation), 
	FOREIGN KEY(event_a_id) REFERENCES news_events (id), 
	FOREIGN KEY(event_b_id) REFERENCES news_events (id)
);

CREATE TABLE learning_logs (
	id SERIAL NOT NULL, 
	source_id INTEGER NOT NULL, 
	completed_trade_id INTEGER, 
	old_score FLOAT NOT NULL, 
	new_score FLOAT NOT NULL, 
	version INTEGER NOT NULL, 
	dimensions JSONB, 
	evaluation_period VARCHAR(64), 
	reason TEXT NOT NULL, 
	evidence JSONB, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(source_id) REFERENCES news_sources (id), 
	FOREIGN KEY(completed_trade_id) REFERENCES completed_trades (id)
);

CREATE TABLE trade_decisions (
	id SERIAL NOT NULL, 
	decision_uid VARCHAR(64) NOT NULL, 
	event_id INTEGER, 
	cluster_id VARCHAR(64), 
	analysis_id INTEGER, 
	snapshot_id INTEGER, 
	position_id INTEGER, 
	ticker VARCHAR(16) NOT NULL, 
	side VARCHAR(8) NOT NULL, 
	decision VARCHAR(16) NOT NULL, 
	purpose VARCHAR(16) NOT NULL, 
	thesis TEXT, 
	quality_score FLOAT, 
	score_breakdown JSONB, 
	confidence FLOAT, 
	proposed_qty FLOAT, 
	proposed_notional FLOAT, 
	limit_price FLOAT, 
	stop_price FLOAT, 
	target_price FLOAT, 
	expected_holding_sessions INTEGER, 
	entry_conditions TEXT, 
	exit_conditions TEXT, 
	invalidation_conditions TEXT, 
	risk_checks JSONB, 
	risk_result VARCHAR(16), 
	rejection_rule VARCHAR(64), 
	rejection_reason TEXT, 
	account_values JSONB, 
	status VARCHAR(32) NOT NULL, 
	config_version INTEGER, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (decision_uid), 
	FOREIGN KEY(event_id) REFERENCES news_events (id), 
	FOREIGN KEY(analysis_id) REFERENCES news_analysis (id), 
	FOREIGN KEY(snapshot_id) REFERENCES market_snapshots (id), 
	FOREIGN KEY(position_id) REFERENCES positions (id)
);

CREATE INDEX ix_decision_ticker ON trade_decisions (ticker);

CREATE UNIQUE INDEX uq_decision_entry_cluster ON trade_decisions (cluster_id, ticker, side, purpose);

CREATE TABLE orders (
	id SERIAL NOT NULL, 
	client_order_id VARCHAR(64) NOT NULL, 
	broker_order_id VARCHAR(64), 
	decision_id INTEGER NOT NULL, 
	position_id INTEGER, 
	ticker VARCHAR(16) NOT NULL, 
	side VARCHAR(8) NOT NULL, 
	order_type VARCHAR(16) NOT NULL, 
	time_in_force VARCHAR(8) NOT NULL, 
	qty FLOAT NOT NULL, 
	limit_price FLOAT, 
	status VARCHAR(32) NOT NULL, 
	filled_qty FLOAT NOT NULL, 
	filled_avg_price FLOAT, 
	submitted_at TIMESTAMP WITH TIME ZONE, 
	filled_at TIMESTAMP WITH TIME ZONE, 
	last_checked_at TIMESTAMP WITH TIME ZONE, 
	broker_payload JSONB, 
	error TEXT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (client_order_id), 
	UNIQUE (broker_order_id), 
	FOREIGN KEY(decision_id) REFERENCES trade_decisions (id), 
	FOREIGN KEY(position_id) REFERENCES positions (id)
);

CREATE TABLE fills (
	id SERIAL NOT NULL, 
	broker_fill_id VARCHAR(128) NOT NULL, 
	order_id INTEGER NOT NULL, 
	ticker VARCHAR(16) NOT NULL, 
	side VARCHAR(8) NOT NULL, 
	qty FLOAT NOT NULL, 
	price FLOAT NOT NULL, 
	filled_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (broker_fill_id), 
	FOREIGN KEY(order_id) REFERENCES orders (id)
);

ALTER TABLE positions ADD CONSTRAINT fk_positions_entry_decision FOREIGN KEY (entry_decision_id) REFERENCES trade_decisions (id);

alter table configuration enable row level security;  -- no policies: anon/authenticated REST access denied

alter table email_reports enable row level security;  -- no policies: anon/authenticated REST access denied

alter table families enable row level security;  -- no policies: anon/authenticated REST access denied

alter table job_locks enable row level security;  -- no policies: anon/authenticated REST access denied

alter table market_calendar enable row level security;  -- no policies: anon/authenticated REST access denied

alter table market_snapshots enable row level security;  -- no policies: anon/authenticated REST access denied

alter table news_sources enable row level security;  -- no policies: anon/authenticated REST access denied

alter table operating_costs enable row level security;  -- no policies: anon/authenticated REST access denied

alter table portfolio_snapshots enable row level security;  -- no policies: anon/authenticated REST access denied

alter table positions enable row level security;  -- no policies: anon/authenticated REST access denied

alter table scheduler_runs enable row level security;  -- no policies: anon/authenticated REST access denied

alter table system_events enable row level security;  -- no policies: anon/authenticated REST access denied

alter table system_state enable row level security;  -- no policies: anon/authenticated REST access denied

alter table family_allocations enable row level security;  -- no policies: anon/authenticated REST access denied

alter table incoming_emails enable row level security;  -- no policies: anon/authenticated REST access denied

alter table news_events enable row level security;  -- no policies: anon/authenticated REST access denied

alter table source_performance enable row level security;  -- no policies: anon/authenticated REST access denied

alter table users enable row level security;  -- no policies: anon/authenticated REST access denied

alter table completed_trades enable row level security;  -- no policies: anon/authenticated REST access denied

alter table configuration_history enable row level security;  -- no policies: anon/authenticated REST access denied

alter table news_analysis enable row level security;  -- no policies: anon/authenticated REST access denied

alter table news_event_relationships enable row level security;  -- no policies: anon/authenticated REST access denied

alter table learning_logs enable row level security;  -- no policies: anon/authenticated REST access denied

alter table trade_decisions enable row level security;  -- no policies: anon/authenticated REST access denied

alter table orders enable row level security;  -- no policies: anon/authenticated REST access denied

alter table fills enable row level security;  -- no policies: anon/authenticated REST access denied

commit;