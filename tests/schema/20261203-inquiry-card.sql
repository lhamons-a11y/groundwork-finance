-- schema_version: 20261203-inquiry-card
CREATE TABLE account_banks (
	id INTEGER NOT NULL, 
	account_id INTEGER NOT NULL, 
	party_id INTEGER, 
	utterance_id INTEGER NOT NULL, 
	name VARCHAR(120), 
	said_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(party_id) REFERENCES parties (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE accounts (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	type VARCHAR(40), 
	institution VARCHAR(120), 
	currency VARCHAR(3), 
	balance FLOAT, 
	sort_order INTEGER, 
	is_active BOOLEAN, 
	created_at DATETIME, 
	minimum_balance FLOAT, 
	portal_url VARCHAR(2048), 
	PRIMARY KEY (id)
);
CREATE TABLE achievements (
	id INTEGER NOT NULL, 
	achievement_id VARCHAR(60) NOT NULL, 
	section VARCHAR(40), 
	earned_at DATETIME, 
	notified BOOLEAN, 
	extra_data TEXT, 
	PRIMARY KEY (id), 
	UNIQUE (achievement_id)
);
CREATE TABLE ai_log (
	id INTEGER NOT NULL, 
	created_at DATETIME, 
	call_id VARCHAR(64), 
	attempt INTEGER, 
	surface VARCHAR(80), 
	system TEXT, 
	messages TEXT, 
	response TEXT, 
	stop_reason VARCHAR(20), 
	stopped BOOLEAN, 
	model VARCHAR(120), 
	voice TEXT, 
	PRIMARY KEY (id)
);
CREATE TABLE app_settings (
	id INTEGER NOT NULL, 
	"key" VARCHAR(120) NOT NULL, 
	value TEXT, 
	updated_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE ("key")
);
CREATE TABLE artefacts (
	id INTEGER NOT NULL, 
	held BOOLEAN NOT NULL, 
	content_hash VARCHAR(64), 
	as_of VARCHAR(10), 
	encountered_at DATETIME NOT NULL, 
	asserted_by_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(asserted_by_id) REFERENCES utterances (id)
);
CREATE TABLE bill_readings (
	id INTEGER NOT NULL, 
	budget_item_id INTEGER NOT NULL, 
	amount FLOAT, 
	due_date DATE, 
	read_at DATETIME NOT NULL, 
	source_host VARCHAR(255), 
	confirmed_at DATETIME, 
	use_for_month BOOLEAN, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(budget_item_id) REFERENCES budget_items (id)
);
CREATE TABLE budget_items (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	category VARCHAR(80), 
	amount FLOAT, 
	type VARCHAR(10), 
	sort_order INTEGER, 
	is_active BOOLEAN, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE budget_months (
	id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	month_key VARCHAR(7) NOT NULL, 
	targets TEXT, 
	actuals TEXT, 
	is_complete BOOLEAN, 
	is_over BOOLEAN, 
	saved_amount FLOAT, 
	coach_note TEXT, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES budget_plans (id)
);
CREATE TABLE budget_plans (
	id INTEGER NOT NULL, 
	name VARCHAR(120), 
	goal_amount FLOAT, 
	goal_months INTEGER, 
	start_month VARCHAR(7), 
	total_saved FLOAT, 
	streak_count INTEGER, 
	is_active BOOLEAN, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE byb_items (
	id INTEGER NOT NULL, 
	item_type VARCHAR(40), 
	name VARCHAR(200), 
	category VARCHAR(80), 
	monthly_cost FLOAT, 
	replacing_name VARCHAR(200), 
	replacing_amount FLOAT, 
	replacing_id INTEGER, 
	days_impact FLOAT, 
	decision VARCHAR(20), 
	dti_before FLOAT, 
	dti_after FLOAT, 
	payoff_impact FLOAT, 
	whats_left_before FLOAT, 
	whats_left_after FLOAT, 
	actual_cost FLOAT, 
	decided_at DATETIME, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE care_answers (
	id INTEGER NOT NULL, 
	category_id INTEGER NOT NULL, 
	answer VARCHAR(4) NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(category_id) REFERENCES categories (id)
);
CREATE TABLE care_for (
	id INTEGER NOT NULL, 
	transaction_id INTEGER NOT NULL, 
	person_id INTEGER, 
	mode VARCHAR(12) NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(transaction_id) REFERENCES transactions (id), 
	FOREIGN KEY(person_id) REFERENCES people (id)
);
CREATE TABLE categories (
	id INTEGER NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	type VARCHAR(20), 
	color VARCHAR(10), 
	icon VARCHAR(20), 
	parent_id INTEGER, 
	sort_order INTEGER, 
	is_system BOOLEAN, 
	is_optional BOOLEAN, 
	is_enabled BOOLEAN, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (name), 
	FOREIGN KEY(parent_id) REFERENCES categories (id)
);
CREATE TABLE checking_transaction_links (
	id INTEGER NOT NULL, 
	checking_transaction_id INTEGER NOT NULL, 
	debt_ledger_entry_id INTEGER NOT NULL, 
	link_indicator VARCHAR(20) NOT NULL, 
	created_at DATETIME, 
	user_confirmed_at DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_checking_debt_link UNIQUE (checking_transaction_id, debt_ledger_entry_id), 
	FOREIGN KEY(checking_transaction_id) REFERENCES transactions (id), 
	FOREIGN KEY(debt_ledger_entry_id) REFERENCES debt_ledger_entries (id)
);
CREATE TABLE debt_accounts (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	begin_balance FLOAT, 
	current_balance FLOAT, 
	start_date DATE, 
	interest_rate FLOAT, 
	minimum_payment FLOAT, 
	due_day INTEGER, 
	is_active BOOLEAN, 
	paid_off_at DATETIME, 
	sort_order INTEGER, 
	created_at DATETIME, 
	linked_account_id INTEGER, 
	credit_limit FLOAT, 
	interest_rate_source VARCHAR(12), 
	minimum_payment_source VARCHAR(12), 
	debt_type VARCHAR(20), 
	end_date DATE, 
	portal_url VARCHAR(2048), 
	current_balance_set_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(linked_account_id) REFERENCES accounts (id)
);
CREATE TABLE debt_balance_history (
	id INTEGER NOT NULL, 
	debt_id INTEGER NOT NULL, 
	month VARCHAR(7) NOT NULL, 
	balance FLOAT NOT NULL, 
	payment FLOAT NOT NULL, 
	min_payment FLOAT NOT NULL, 
	apr FLOAT, 
	interest_charged FLOAT, 
	statement_period_end VARCHAR(10), 
	saved_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(debt_id) REFERENCES debt_accounts (id)
);
CREATE TABLE debt_ledger_entries (
	id INTEGER NOT NULL, 
	debt_account_id INTEGER NOT NULL, 
	entry_type VARCHAR(10) NOT NULL, 
	amount FLOAT NOT NULL, 
	entry_date DATE NOT NULL, 
	description VARCHAR(255), 
	category VARCHAR(80), 
	merchant VARCHAR(120), 
	linked_checking_transaction_id INTEGER, 
	source_type VARCHAR(10) NOT NULL, 
	linked_recurring_payment_id INTEGER, 
	created_at DATETIME, 
	updated_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(debt_account_id) REFERENCES debt_accounts (id), 
	FOREIGN KEY(linked_checking_transaction_id) REFERENCES transactions (id), 
	FOREIGN KEY(linked_recurring_payment_id) REFERENCES recurring_debt_payments (id)
);
CREATE TABLE earlier_answers (
	id INTEGER NOT NULL, 
	source VARCHAR(20) NOT NULL, 
	source_id INTEGER NOT NULL, 
	utterance_id INTEGER NOT NULL, 
	first_said VARCHAR(19), 
	confirmed_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE eob_check_choices (
	id INTEGER NOT NULL, 
	eob_line_id INTEGER NOT NULL, 
	root_line_id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	term_version_id INTEGER NOT NULL, 
	copay_id INTEGER, 
	method INTEGER NOT NULL, 
	reading_id INTEGER, 
	benefit_period_id INTEGER, 
	call3_confirmed BOOLEAN NOT NULL, 
	history_format INTEGER NOT NULL, 
	note VARCHAR(500), 
	utterance_id INTEGER NOT NULL, 
	corrects_choice_id INTEGER, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(eob_line_id) REFERENCES eob_lines (id), 
	FOREIGN KEY(root_line_id) REFERENCES eob_lines (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id), 
	FOREIGN KEY(term_version_id) REFERENCES health_plan_term_versions (id), 
	FOREIGN KEY(copay_id) REFERENCES health_plan_copays (id), 
	FOREIGN KEY(reading_id) REFERENCES health_plan_readings (id), 
	FOREIGN KEY(benefit_period_id) REFERENCES health_plan_benefit_periods (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(corrects_choice_id) REFERENCES eob_check_choices (id)
);
CREATE TABLE eob_line_confirmations (
	id INTEGER NOT NULL, 
	eob_line_id INTEGER NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	utterance_id INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(eob_line_id) REFERENCES eob_lines (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE eob_lines (
	id INTEGER NOT NULL, 
	statement_id INTEGER NOT NULL, 
	claim_number VARCHAR(60), 
	service_from VARCHAR(10), 
	service_to VARCHAR(10), 
	billed FLOAT, 
	allowed FLOAT, 
	provider_discount FLOAT, 
	plan_paid FLOAT, 
	your_share FLOAT, 
	deductible FLOAT, 
	copay FLOAT, 
	coinsurance FLOAT, 
	other_insurance_paid FLOAT, 
	not_covered FLOAT, 
	deductible_left FLOAT, 
	oop_left FLOAT, 
	network VARCHAR(10), 
	status VARCHAR(10), 
	appeal_where VARCHAR(200), 
	appeal_how VARCHAR(200), 
	appeal_deadline VARCHAR(10), 
	appeal_runs_from VARCHAR(120), 
	typed_utterance_id INTEGER NOT NULL, 
	recorded_at DATETIME, 
	corrects_line_id INTEGER, 
	correction_kind VARCHAR(12), 
	note VARCHAR(500), 
	PRIMARY KEY (id), 
	FOREIGN KEY(statement_id) REFERENCES medical_bill_statements (id), 
	FOREIGN KEY(typed_utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(corrects_line_id) REFERENCES eob_lines (id)
);
CREATE TABLE eob_links (
	id INTEGER NOT NULL, 
	eob_line_id INTEGER NOT NULL, 
	bill_statement_id INTEGER NOT NULL, 
	linked BOOLEAN NOT NULL, 
	utterance_id INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(eob_line_id) REFERENCES eob_lines (id), 
	FOREIGN KEY(bill_statement_id) REFERENCES medical_bill_statements (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE evidence (
	id INTEGER NOT NULL, 
	proposition_id INTEGER NOT NULL, 
	utterance_id INTEGER, 
	reading_id INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(proposition_id) REFERENCES propositions (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(reading_id) REFERENCES readings (id)
);
CREATE TABLE expense_determinations (
	id INTEGER NOT NULL, 
	expense_id INTEGER NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	amount FLOAT NOT NULL, 
	evidence VARCHAR(80), 
	rule_version VARCHAR(24), 
	effective_seq FLOAT NOT NULL, 
	recorded_seq INTEGER NOT NULL, 
	supersedes_id INTEGER, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(expense_id) REFERENCES healthcare_expenses (id), 
	FOREIGN KEY(supersedes_id) REFERENCES expense_determinations (id)
);
CREATE TABLE expense_funding_allocations (
	id INTEGER NOT NULL, 
	expense_id INTEGER NOT NULL, 
	funder VARCHAR(40) NOT NULL, 
	amount FLOAT NOT NULL, 
	mode VARCHAR(24) NOT NULL, 
	source VARCHAR(24), 
	cleared BOOLEAN, 
	attached BOOLEAN, 
	user_confirmed BOOLEAN, 
	duplicate_of VARCHAR(40), 
	occurred_on VARCHAR(10), 
	effective_seq FLOAT NOT NULL, 
	recorded_seq INTEGER NOT NULL, 
	supersedes_id INTEGER, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(expense_id) REFERENCES healthcare_expenses (id), 
	FOREIGN KEY(supersedes_id) REFERENCES expense_funding_allocations (id)
);
CREATE TABLE expense_merge_links (
	id INTEGER NOT NULL, 
	merged_into_id INTEGER NOT NULL, 
	merged_from_id INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(merged_into_id) REFERENCES healthcare_expenses (id), 
	FOREIGN KEY(merged_from_id) REFERENCES healthcare_expenses (id)
);
CREATE TABLE expense_obligation_versions (
	id INTEGER NOT NULL, 
	expense_id INTEGER NOT NULL, 
	amount FLOAT NOT NULL, 
	effective_seq FLOAT NOT NULL, 
	recorded_seq INTEGER NOT NULL, 
	supersedes_id INTEGER, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(expense_id) REFERENCES healthcare_expenses (id), 
	FOREIGN KEY(supersedes_id) REFERENCES expense_obligation_versions (id)
);
CREATE TABLE expense_refunds (
	id INTEGER NOT NULL, 
	expense_id INTEGER NOT NULL, 
	amount FLOAT NOT NULL, 
	to_funder VARCHAR(40), 
	occurred_on VARCHAR(10), 
	effective_seq FLOAT NOT NULL, 
	recorded_seq INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(expense_id) REFERENCES healthcare_expenses (id)
);
CREATE TABLE expenses (
	id INTEGER NOT NULL, 
	minted_by_id INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(minted_by_id) REFERENCES utterances (id)
);
CREATE TABLE flight_price_cache (
	cache_key VARCHAR(64) NOT NULL, 
	origin VARCHAR(10) NOT NULL, 
	destination VARCHAR(10) NOT NULL, 
	outbound_date VARCHAR(10) NOT NULL, 
	return_date VARCHAR(10), 
	travelers INTEGER, 
	price_total FLOAT, 
	airline VARCHAR(120), 
	raw_json TEXT, 
	fetched_at DATETIME, 
	PRIMARY KEY (cache_key)
);
CREATE TABLE fund_spends (
	id INTEGER NOT NULL, 
	fund_id INTEGER NOT NULL, 
	target FLOAT, 
	spent FLOAT NOT NULL, 
	spent_on DATE NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(fund_id) REFERENCES sinking_funds (id)
);
CREATE TABLE gift_occasions (
	id INTEGER NOT NULL, 
	person_id INTEGER, 
	type VARCHAR(20), 
	name VARCHAR(120), 
	date VARCHAR(10), 
	budget FLOAT, 
	note TEXT, 
	shared BOOLEAN, 
	actual_spent FLOAT, 
	spent_at VARCHAR(10), 
	spent_txn_ids TEXT, 
	legacy_id VARCHAR(40), 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(person_id) REFERENCES gift_people (id)
);
CREATE TABLE gift_people (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	relationship VARCHAR(20), 
	legacy_id VARCHAR(40), 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE gift_shares (
	id INTEGER NOT NULL, 
	occasion_id INTEGER NOT NULL, 
	person_id INTEGER NOT NULL, 
	fixed_amount FLOAT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(occasion_id) REFERENCES gift_occasions (id), 
	FOREIGN KEY(person_id) REFERENCES gift_people (id)
);
CREATE TABLE health_account_terms (
	id INTEGER NOT NULL, 
	account_id INTEGER NOT NULL, 
	plan_year INTEGER NOT NULL, 
	coverage VARCHAR(8), 
	catch_up VARCHAR(8), 
	year_end VARCHAR(10), 
	rule VARCHAR(10), 
	grace_until VARCHAR(10), 
	carryover_max FLOAT, 
	claims_by VARCHAR(10), 
	election FLOAT, 
	typed_contributions FLOAT, 
	typed_balance FLOAT, 
	typed_balance_on VARCHAR(10), 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(account_id) REFERENCES accounts (id)
);
CREATE TABLE health_plan_benefit_periods (
	id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	period_start VARCHAR(10), 
	period_end VARCHAR(10), 
	source VARCHAR(20), 
	told_on VARCHAR(10), 
	note VARCHAR(500), 
	utterance_id INTEGER NOT NULL, 
	corrects_period_id INTEGER, 
	correction_kind VARCHAR(12), 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(corrects_period_id) REFERENCES health_plan_benefit_periods (id)
);
CREATE TABLE health_plan_copays (
	id INTEGER NOT NULL, 
	term_version_id INTEGER NOT NULL, 
	label VARCHAR(80) NOT NULL, 
	amount FLOAT, 
	deductible_takes_all VARCHAR(10), 
	source VARCHAR(10) NOT NULL, 
	reading_id INTEGER, 
	utterance_id INTEGER, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(term_version_id) REFERENCES health_plan_term_versions (id), 
	FOREIGN KEY(reading_id) REFERENCES readings (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE health_plan_figure_provenance (
	id INTEGER NOT NULL, 
	term_version_id INTEGER NOT NULL, 
	figure VARCHAR(40) NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	origin VARCHAR(20) NOT NULL, 
	supporting_reading_id INTEGER, 
	confirming_utterance_id INTEGER, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(term_version_id) REFERENCES health_plan_term_versions (id), 
	FOREIGN KEY(supporting_reading_id) REFERENCES readings (id), 
	FOREIGN KEY(confirming_utterance_id) REFERENCES utterances (id)
);
CREATE TABLE health_plan_legacy_migration (
	id INTEGER NOT NULL, 
	migration_id VARCHAR(40) NOT NULL, 
	ran_at DATETIME NOT NULL, 
	schema_version VARCHAR(40) NOT NULL, 
	plans_seen INTEGER NOT NULL, 
	versions_seen INTEGER NOT NULL, 
	figures_created INTEGER NOT NULL, 
	max_plan_id INTEGER NOT NULL, 
	max_version_id INTEGER NOT NULL, 
	provenance_ids TEXT NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (migration_id)
);
CREATE TABLE health_plan_operations (
	id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	seq INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id)
);
CREATE TABLE health_plan_period_events (
	id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	field VARCHAR(8) NOT NULL, 
	value VARCHAR(10), 
	kind VARCHAR(12) NOT NULL, 
	corrects_event_id INTEGER, 
	operation_id INTEGER, 
	utterance_id INTEGER, 
	recorded_at DATETIME, 
	reason VARCHAR(20), 
	note VARCHAR(500), 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id), 
	FOREIGN KEY(corrects_event_id) REFERENCES health_plan_period_events (id), 
	FOREIGN KEY(operation_id) REFERENCES health_plan_operations (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE health_plan_readings (
	id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	deductible_met FLOAT, 
	oop_met FLOAT, 
	as_of VARCHAR(10) NOT NULL, 
	person_id INTEGER, 
	created_at DATETIME, 
	corrects_reading_id INTEGER, 
	correction_kind VARCHAR(12), 
	note VARCHAR(500), 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id), 
	FOREIGN KEY(person_id) REFERENCES people (id), 
	FOREIGN KEY(corrects_reading_id) REFERENCES health_plan_readings (id)
);
CREATE TABLE health_plan_status_events (
	id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	note VARCHAR(500), 
	utterance_id INTEGER, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE health_plan_term_versions (
	id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	deductible FLOAT, 
	oop_max FLOAT, 
	previous_deductible FLOAT, 
	previous_oop_max FLOAT, 
	tier VARCHAR(8), 
	reason VARCHAR(200), 
	source VARCHAR(40), 
	seq INTEGER NOT NULL, 
	recorded_at DATETIME, 
	coinsurance FLOAT, 
	note VARCHAR(500), 
	PRIMARY KEY (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id)
);
CREATE TABLE health_plans (
	id INTEGER NOT NULL, 
	name VARCHAR(80) NOT NULL, 
	effective_from VARCHAR(10) NOT NULL, 
	effective_to VARCHAR(10), 
	seq INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE healthcare_expenses (
	id INTEGER NOT NULL, 
	incurred_on VARCHAR(10) NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE historian_entries (
	id INTEGER NOT NULL, 
	event_category VARCHAR(40) NOT NULL, 
	debt_account_id INTEGER, 
	category_id INTEGER, 
	expected_value FLOAT, 
	actual_value FLOAT, 
	variance_pct FLOAT, 
	variance_amount FLOAT, 
	context_json TEXT, 
	created_at DATETIME, 
	healthcare_expense_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(debt_account_id) REFERENCES debt_accounts (id), 
	FOREIGN KEY(category_id) REFERENCES categories (id), 
	FOREIGN KEY(healthcare_expense_id) REFERENCES healthcare_expenses (id)
);
CREATE TABLE household_facts (
	id INTEGER NOT NULL, 
	"key" VARCHAR(40) NOT NULL, 
	value VARCHAR(80), 
	answered_at DATETIME, 
	source VARCHAR(20) NOT NULL, 
	recorded_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE import_held_lines (
	id INTEGER NOT NULL, 
	account_id INTEGER, 
	record_json TEXT NOT NULL, 
	matched_id INTEGER, 
	batch VARCHAR(36), 
	created_at DATETIME, 
	resolved VARCHAR(10), 
	resolved_at DATETIME, 
	brought_in_id INTEGER, 
	PRIMARY KEY (id)
);
CREATE TABLE inquiry_card_links (
	id INTEGER NOT NULL, 
	card_id INTEGER NOT NULL, 
	link_event_id INTEGER NOT NULL, 
	eob_line_id INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ux_inquiry_card_links_event UNIQUE (card_id, link_event_id), 
	FOREIGN KEY(card_id) REFERENCES inquiry_cards (id), 
	FOREIGN KEY(link_event_id) REFERENCES eob_links (id), 
	FOREIGN KEY(eob_line_id) REFERENCES eob_lines (id)
);
CREATE TABLE inquiry_cards (
	id INTEGER NOT NULL, 
	kind VARCHAR(10) NOT NULL, 
	eob_line_id INTEGER, 
	choice_id INTEGER, 
	bill_statement_id INTEGER, 
	snapshot_version INTEGER NOT NULL, 
	directory_version INTEGER NOT NULL, 
	snapshot TEXT NOT NULL, 
	message TEXT, 
	action VARCHAR(20) NOT NULL, 
	request_id VARCHAR(64) NOT NULL, 
	utterance_id INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(eob_line_id) REFERENCES eob_lines (id), 
	FOREIGN KEY(choice_id) REFERENCES eob_check_choices (id), 
	FOREIGN KEY(bill_statement_id) REFERENCES medical_bill_statements (id), 
	UNIQUE (request_id), 
	UNIQUE (utterance_id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE investment_lots (
	id INTEGER NOT NULL, 
	account_id INTEGER, 
	source_transaction_id INTEGER, 
	ticker VARCHAR(20) NOT NULL, 
	security_type VARCHAR(20), 
	shares_original FLOAT, 
	shares_remaining FLOAT, 
	cost_basis_per_share FLOAT, 
	purchase_date DATE NOT NULL, 
	is_closed BOOLEAN, 
	closed_date DATE, 
	sell_price_per_share FLOAT, 
	realized_gain FLOAT, 
	realized_gain_pct FLOAT, 
	holding_period_days INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(account_id) REFERENCES accounts (id), 
	FOREIGN KEY(source_transaction_id) REFERENCES investment_transactions (id)
);
CREATE TABLE investment_transactions (
	id INTEGER NOT NULL, 
	account_id INTEGER, 
	date DATE NOT NULL, 
	ticker VARCHAR(20) NOT NULL, 
	type VARCHAR(20) NOT NULL, 
	security_type VARCHAR(20), 
	shares FLOAT, 
	price_per_share FLOAT, 
	total_amount FLOAT, 
	fees FLOAT, 
	note TEXT, 
	meta TEXT, 
	import_source VARCHAR(20), 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(account_id) REFERENCES accounts (id)
);
CREATE TABLE ledger_line_records (
	id INTEGER NOT NULL, 
	transaction_id INTEGER NOT NULL, 
	movement_id INTEGER, 
	payment_id INTEGER, 
	expense_id INTEGER, 
	utterance_id INTEGER NOT NULL, 
	via VARCHAR(20), 
	standing_id INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(movement_id) REFERENCES propositions (id), 
	FOREIGN KEY(payment_id) REFERENCES payments (id), 
	FOREIGN KEY(expense_id) REFERENCES expenses (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE medical_bill_accounts (
	id INTEGER NOT NULL, 
	provider_id INTEGER NOT NULL, 
	account_number VARCHAR(60), 
	obligation_id INTEGER, 
	mine_utterance_id INTEGER, 
	claim_json TEXT, 
	arrangement_json TEXT, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(provider_id) REFERENCES medical_providers (id), 
	FOREIGN KEY(obligation_id) REFERENCES obligations (id), 
	FOREIGN KEY(mine_utterance_id) REFERENCES utterances (id)
);
CREATE TABLE medical_bill_statements (
	id INTEGER NOT NULL, 
	account_id INTEGER NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	statement_date VARCHAR(10) NOT NULL, 
	amount FLOAT NOT NULL, 
	due_date VARCHAR(10), 
	service_from VARCHAR(10), 
	service_to VARCHAR(10), 
	typed_utterance_id INTEGER, 
	recorded_at DATETIME, 
	corrects_statement_id INTEGER, 
	correction_kind VARCHAR(12), 
	basis VARCHAR(10), 
	note VARCHAR(500), 
	PRIMARY KEY (id), 
	FOREIGN KEY(account_id) REFERENCES medical_bill_accounts (id), 
	FOREIGN KEY(typed_utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(corrects_statement_id) REFERENCES medical_bill_statements (id)
);
CREATE TABLE medical_collections (
	id INTEGER NOT NULL, 
	collection_account_id INTEGER NOT NULL, 
	of_account_id INTEGER NOT NULL, 
	sent_on VARCHAR(10), 
	said_utterance_id INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(collection_account_id) REFERENCES medical_bill_accounts (id), 
	FOREIGN KEY(of_account_id) REFERENCES medical_bill_accounts (id), 
	FOREIGN KEY(said_utterance_id) REFERENCES utterances (id)
);
CREATE TABLE medical_providers (
	id INTEGER NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	nonprofit_hospital BOOLEAN, 
	said_utterance_id INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(said_utterance_id) REFERENCES utterances (id)
);
CREATE TABLE net_worth_snapshots (
	id INTEGER NOT NULL, 
	snapshot_date VARCHAR(10) NOT NULL, 
	net_worth FLOAT, 
	assets FLOAT, 
	liabilities FLOAT, 
	notes TEXT, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE obligations (
	id INTEGER NOT NULL, 
	minted_by_id INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(minted_by_id) REFERENCES utterances (id)
);
CREATE TABLE parties (
	id INTEGER NOT NULL, 
	person_id INTEGER, 
	minted_by_id INTEGER, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (person_id), 
	FOREIGN KEY(person_id) REFERENCES people (id), 
	CONSTRAINT fk_party_minted_by FOREIGN KEY(minted_by_id) REFERENCES utterances (id)
);
CREATE TABLE payments (
	id INTEGER NOT NULL, 
	minted_by_id INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(minted_by_id) REFERENCES utterances (id)
);
CREATE TABLE pdf_extract_cache (
	source_hash VARCHAR(64) NOT NULL, 
	issuer VARCHAR(40), 
	extracted_json TEXT NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (source_hash)
);
CREATE TABLE pending_posted (
	id INTEGER NOT NULL, 
	pending_id INTEGER NOT NULL, 
	posted_id INTEGER NOT NULL, 
	account_id INTEGER, 
	pending_date DATE, 
	pending_amount FLOAT, 
	posted_date DATE, 
	posted_amount FLOAT, 
	how VARCHAR(10), 
	state VARCHAR(10), 
	set_aside_id INTEGER, 
	created_at DATETIME, 
	decided_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE people (
	id INTEGER NOT NULL, 
	display_name VARCHAR(80) NOT NULL, 
	active BOOLEAN, 
	created_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE person_aliases (
	id INTEGER NOT NULL, 
	person_id INTEGER NOT NULL, 
	alias VARCHAR(120) NOT NULL, 
	source VARCHAR(40), 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(person_id) REFERENCES people (id)
);
CREATE TABLE person_assignments (
	id INTEGER NOT NULL, 
	expense_id INTEGER NOT NULL, 
	person_id INTEGER NOT NULL, 
	mode VARCHAR(16) NOT NULL, 
	seq INTEGER NOT NULL, 
	reason VARCHAR(200), 
	source VARCHAR(40), 
	recorded_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(expense_id) REFERENCES healthcare_expenses (id), 
	FOREIGN KEY(person_id) REFERENCES people (id)
);
CREATE TABLE person_enrolments (
	id INTEGER NOT NULL, 
	person_id INTEGER NOT NULL, 
	plan_id INTEGER NOT NULL, 
	effective_on VARCHAR(10), 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(person_id) REFERENCES people (id), 
	FOREIGN KEY(plan_id) REFERENCES health_plans (id)
);
CREATE TABLE plans (
	id INTEGER NOT NULL, 
	minted_by_id INTEGER NOT NULL, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(minted_by_id) REFERENCES utterances (id)
);
CREATE TABLE price_cache (
	ticker VARCHAR(20) NOT NULL, 
	price FLOAT, 
	previous_close FLOAT, 
	day_change FLOAT, 
	day_change_pct FLOAT, 
	company_name VARCHAR(120), 
	currency VARCHAR(3), 
	market_state VARCHAR(20), 
	last_updated DATETIME, 
	is_manual BOOLEAN, 
	source VARCHAR(20), 
	PRIMARY KEY (ticker)
);
CREATE TABLE propositions (
	id INTEGER NOT NULL, 
	kind VARCHAR(48) NOT NULL, 
	subject_state VARCHAR(32) NOT NULL, 
	subject_party_id INTEGER, 
	subject_utterance_id INTEGER, 
	subject_artefact_id INTEGER, 
	subject_obligation_id INTEGER, 
	subject_payment_id INTEGER, 
	subject_expense_id INTEGER, 
	subject_plan_id INTEGER, 
	subject_proposition_id INTEGER, 
	object_proposition_id INTEGER, 
	object_state VARCHAR(32) NOT NULL, 
	object_party_id INTEGER, 
	object_utterance_id INTEGER, 
	object_artefact_id INTEGER, 
	object_obligation_id INTEGER, 
	object_payment_id INTEGER, 
	object_expense_id INTEGER, 
	object_plan_id INTEGER, 
	content TEXT, 
	as_of VARCHAR(10), 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(subject_party_id) REFERENCES parties (id), 
	FOREIGN KEY(subject_utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(subject_artefact_id) REFERENCES artefacts (id), 
	FOREIGN KEY(subject_obligation_id) REFERENCES obligations (id), 
	FOREIGN KEY(subject_payment_id) REFERENCES payments (id), 
	FOREIGN KEY(subject_expense_id) REFERENCES expenses (id), 
	FOREIGN KEY(subject_plan_id) REFERENCES plans (id), 
	FOREIGN KEY(subject_proposition_id) REFERENCES propositions (id), 
	FOREIGN KEY(object_proposition_id) REFERENCES propositions (id), 
	FOREIGN KEY(object_party_id) REFERENCES parties (id), 
	FOREIGN KEY(object_utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(object_artefact_id) REFERENCES artefacts (id), 
	FOREIGN KEY(object_obligation_id) REFERENCES obligations (id), 
	FOREIGN KEY(object_payment_id) REFERENCES payments (id), 
	FOREIGN KEY(object_expense_id) REFERENCES expenses (id), 
	FOREIGN KEY(object_plan_id) REFERENCES plans (id)
);
CREATE TABLE readings (
	id INTEGER NOT NULL, 
	artefact_id INTEGER NOT NULL, 
	read_at DATETIME NOT NULL, 
	reader_party_id INTEGER, 
	reader_process VARCHAR(80), 
	PRIMARY KEY (id), 
	FOREIGN KEY(artefact_id) REFERENCES artefacts (id), 
	FOREIGN KEY(reader_party_id) REFERENCES parties (id)
);
CREATE TABLE recurring_debt_payments (
	id INTEGER NOT NULL, 
	debt_account_id INTEGER NOT NULL, 
	scheduled_date_of_month INTEGER, 
	amount FLOAT NOT NULL, 
	frequency VARCHAR(10), 
	is_active BOOLEAN, 
	is_auto_confirm BOOLEAN, 
	created_at DATETIME, 
	last_confirmed_at DATETIME, 
	last_executed_at DATETIME, 
	created_from_transaction_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(debt_account_id) REFERENCES debt_accounts (id), 
	FOREIGN KEY(created_from_transaction_id) REFERENCES transactions (id)
);
CREATE TABLE reimbursable_items (
	id INTEGER NOT NULL, 
	transaction_id INTEGER NOT NULL, 
	employer VARCHAR(120), 
	amount FLOAT NOT NULL, 
	original_category_id INTEGER, 
	status VARCHAR(12) NOT NULL, 
	marked_at DATETIME, 
	closed_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(transaction_id) REFERENCES transactions (id), 
	FOREIGN KEY(original_category_id) REFERENCES categories (id)
);
CREATE TABLE reimbursement_matches (
	id INTEGER NOT NULL, 
	item_id INTEGER NOT NULL, 
	credit_transaction_id INTEGER NOT NULL, 
	amount FLOAT NOT NULL, 
	original_category_id INTEGER, 
	matched_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(item_id) REFERENCES reimbursable_items (id), 
	FOREIGN KEY(credit_transaction_id) REFERENCES transactions (id), 
	FOREIGN KEY(original_category_id) REFERENCES categories (id)
);
CREATE TABLE reserve_allocations (
	id INTEGER NOT NULL, 
	amount FLOAT NOT NULL, 
	as_of VARCHAR(10), 
	reason VARCHAR(200), 
	source VARCHAR(40), 
	seq INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE reserve_targets (
	id INTEGER NOT NULL, 
	basis VARCHAR(20), 
	amount FLOAT, 
	kind VARCHAR(20) NOT NULL, 
	source VARCHAR(40), 
	reason VARCHAR(200), 
	cleared BOOLEAN, 
	seq INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE reversal_answers (
	id INTEGER NOT NULL, 
	credit_id INTEGER NOT NULL, 
	debit_id INTEGER NOT NULL, 
	answer VARCHAR(4) NOT NULL, 
	utterance_id INTEGER, 
	answered_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id)
);
CREATE TABLE set_aside_transactions (
	id INTEGER NOT NULL, 
	original_id INTEGER NOT NULL, 
	account_id INTEGER, 
	row_json TEXT NOT NULL, 
	links_json TEXT, 
	reason VARCHAR(200), 
	batch VARCHAR(36), 
	set_aside_at DATETIME, 
	restored_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE sinking_funds (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	target_amount FLOAT, 
	current_amount FLOAT, 
	deadline VARCHAR(10), 
	monthly_contribution FLOAT, 
	note TEXT, 
	is_active BOOLEAN, 
	last_contributed_month VARCHAR(7), 
	created_at DATETIME, 
	purpose VARCHAR(20), 
	account_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(account_id) REFERENCES accounts (id)
);
CREATE TABLE standing_statements (
	id INTEGER NOT NULL, 
	account_id INTEGER NOT NULL, 
	payee VARCHAR(120) NOT NULL, 
	payee_party_id INTEGER, 
	utterance_id INTEGER NOT NULL, 
	said_at DATETIME, 
	withdrawn_at DATETIME, 
	withdrawn_utterance_id INTEGER, 
	PRIMARY KEY (id), 
	FOREIGN KEY(payee_party_id) REFERENCES parties (id), 
	FOREIGN KEY(utterance_id) REFERENCES utterances (id), 
	FOREIGN KEY(withdrawn_utterance_id) REFERENCES utterances (id)
);
CREATE TABLE tax_rule_versions (
	id INTEGER NOT NULL, 
	version VARCHAR(24) NOT NULL, 
	effective_seq FLOAT NOT NULL, 
	recorded_seq INTEGER NOT NULL, 
	recorded_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE transaction_corrections (
	id INTEGER NOT NULL, 
	transaction_id INTEGER NOT NULL, 
	field VARCHAR(20) NOT NULL, 
	"before" TEXT, 
	"after" TEXT, 
	corrected_at DATETIME, 
	via VARCHAR(120), 
	PRIMARY KEY (id)
);
CREATE TABLE transactions (
	id INTEGER NOT NULL, 
	date DATE NOT NULL, 
	description VARCHAR(255), 
	amount FLOAT NOT NULL, 
	type VARCHAR(10), 
	category_id INTEGER, 
	account_id INTEGER, 
	ticker VARCHAR(20), 
	cleared BOOLEAN, 
	memo TEXT, 
	import_id VARCHAR(64), 
	created_at DATETIME, 
	merchant VARCHAR(120), 
	posted_date DATE, 
	running_balance FLOAT, 
	mcc VARCHAR(4), 
	card_last4 VARCHAR(4), 
	source VARCHAR(10), 
	check_number VARCHAR(20), 
	import_batch VARCHAR(36), 
	pending BOOLEAN, 
	PRIMARY KEY (id), 
	FOREIGN KEY(category_id) REFERENCES categories (id), 
	FOREIGN KEY(account_id) REFERENCES accounts (id)
);
CREATE TABLE trip_bookings (
	id INTEGER NOT NULL, 
	trip_label VARCHAR(160), 
	airline VARCHAR(80) NOT NULL, 
	amount FLOAT NOT NULL, 
	booked_on DATE NOT NULL, 
	paid_with_kind VARCHAR(10) NOT NULL, 
	debt_account_id INTEGER, 
	account_id INTEGER, 
	confirmation VARCHAR(40), 
	status VARCHAR(12) NOT NULL, 
	refund_expected BOOLEAN, 
	matched_transaction_id INTEGER, 
	matched_debt_entry_id INTEGER, 
	charged_amount FLOAT, 
	refund_transaction_id INTEGER, 
	refund_debt_entry_id INTEGER, 
	created_at DATETIME, 
	updated_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(debt_account_id) REFERENCES debt_accounts (id), 
	FOREIGN KEY(account_id) REFERENCES accounts (id), 
	FOREIGN KEY(matched_transaction_id) REFERENCES transactions (id), 
	FOREIGN KEY(matched_debt_entry_id) REFERENCES debt_ledger_entries (id), 
	FOREIGN KEY(refund_transaction_id) REFERENCES transactions (id), 
	FOREIGN KEY(refund_debt_entry_id) REFERENCES debt_ledger_entries (id)
);
CREATE TABLE trip_history (
	id INTEGER NOT NULL, 
	trip_label VARCHAR(120), 
	region VARCHAR(80), 
	start_date DATE, 
	end_date DATE, 
	estimated_total FLOAT, 
	actual_total FLOAT, 
	estimated_by_category TEXT, 
	actual_by_category TEXT, 
	learned_basis_json TEXT, 
	created_at DATETIME, 
	updated_at DATETIME, 
	PRIMARY KEY (id)
);
CREATE TABLE trips (
	id INTEGER NOT NULL, 
	label VARCHAR(160) NOT NULL, 
	depart VARCHAR(10), 
	ret VARCHAR(10), 
	total FLOAT, 
	lines_json TEXT, 
	planner_json TEXT, 
	status VARCHAR(12), 
	sources_json TEXT, 
	rebuild_months INTEGER, 
	pay_order VARCHAR(16), 
	split_pct FLOAT, 
	fund_id INTEGER, 
	actual_spent FLOAT, 
	actual_txn_ids TEXT, 
	going_at DATETIME, 
	done_at DATETIME, 
	created_at DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(fund_id) REFERENCES sinking_funds (id)
);
CREATE TABLE utterances (
	id INTEGER NOT NULL, 
	origin_party_id INTEGER NOT NULL, 
	asserted_at VARCHAR(19), 
	recorded_at DATETIME NOT NULL, 
	content TEXT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(origin_party_id) REFERENCES parties (id)
);
CREATE TABLE willingness_declarations (
	id INTEGER NOT NULL, 
	category VARCHAR(80) NOT NULL, 
	stance VARCHAR(10) NOT NULL, 
	answer_kind VARCHAR(10) NOT NULL, 
	answer_text TEXT, 
	said_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TRIGGER gw_chain_eob_check_choices_insert BEFORE INSERT ON eob_check_choices WHEN NEW.corrects_choice_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'eob_check_choices correction chain - C2 the corrected choice does not exist') WHERE NOT EXISTS (SELECT 1 FROM eob_check_choices WHERE id = NEW.corrects_choice_id); SELECT RAISE(ABORT, 'eob_check_choices correction chain - C2 a correction names an earlier choice only') WHERE NEW.corrects_choice_id >= (CASE WHEN NEW.id IS NULL OR NEW.id < 0 THEN (SELECT IFNULL(MAX(id), 0) + 1 FROM eob_check_choices) ELSE NEW.id END); SELECT RAISE(ABORT, 'eob_check_choices correction chain - C1 a correction names a choice for the same EOB line') WHERE (SELECT root_line_id FROM eob_check_choices WHERE id = NEW.corrects_choice_id) IS NOT NEW.root_line_id; END;
CREATE TRIGGER gw_chain_eob_lines_insert BEFORE INSERT ON eob_lines WHEN NEW.corrects_line_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'eob_lines correction chain - C2 the corrected line does not exist') WHERE NOT EXISTS (SELECT 1 FROM eob_lines WHERE id = NEW.corrects_line_id); SELECT RAISE(ABORT, 'eob_lines correction chain - C2 a correction names an earlier line only') WHERE NEW.corrects_line_id >= (CASE WHEN NEW.id IS NULL OR NEW.id < 0 THEN (SELECT IFNULL(MAX(id), 0) + 1 FROM eob_lines) ELSE NEW.id END); SELECT RAISE(ABORT, 'eob_lines correction chain - C1 a correction names a line of the same EOB statement') WHERE (SELECT statement_id FROM eob_lines WHERE id = NEW.corrects_line_id) IS NOT NEW.statement_id; END;
CREATE TRIGGER gw_chain_health_plan_benefit_periods_insert BEFORE INSERT ON health_plan_benefit_periods WHEN NEW.corrects_period_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'health_plan_benefit_periods correction chain - C2 the corrected benefit period does not exist') WHERE NOT EXISTS (SELECT 1 FROM health_plan_benefit_periods WHERE id = NEW.corrects_period_id); SELECT RAISE(ABORT, 'health_plan_benefit_periods correction chain - C2 a correction names an earlier benefit period only') WHERE NEW.corrects_period_id >= (CASE WHEN NEW.id IS NULL OR NEW.id < 0 THEN (SELECT IFNULL(MAX(id), 0) + 1 FROM health_plan_benefit_periods) ELSE NEW.id END); SELECT RAISE(ABORT, 'health_plan_benefit_periods correction chain - C1 a correction names a benefit period of the same plan') WHERE (SELECT plan_id FROM health_plan_benefit_periods WHERE id = NEW.corrects_period_id) IS NOT NEW.plan_id; END;
CREATE TRIGGER gw_chain_health_plan_period_events_insert BEFORE INSERT ON health_plan_period_events WHEN NEW.corrects_event_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'health_plan_period_events correction chain - C2 the corrected event does not exist') WHERE NOT EXISTS (SELECT 1 FROM health_plan_period_events WHERE id = NEW.corrects_event_id); SELECT RAISE(ABORT, 'health_plan_period_events correction chain - C2 a correction names an earlier event only') WHERE NEW.corrects_event_id >= (CASE WHEN NEW.id IS NULL OR NEW.id < 0 THEN (SELECT IFNULL(MAX(id), 0) + 1 FROM health_plan_period_events) ELSE NEW.id END); SELECT RAISE(ABORT, 'health_plan_period_events correction chain - C1 a correction names an event of the same plan and field') WHERE (SELECT plan_id FROM health_plan_period_events WHERE id = NEW.corrects_event_id) IS NOT NEW.plan_id OR (SELECT field FROM health_plan_period_events WHERE id = NEW.corrects_event_id) IS NOT NEW.field; END;
CREATE TRIGGER gw_chain_health_plan_readings_insert BEFORE INSERT ON health_plan_readings WHEN NEW.corrects_reading_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'health_plan_readings correction chain - C2 the corrected reading does not exist') WHERE NOT EXISTS (SELECT 1 FROM health_plan_readings WHERE id = NEW.corrects_reading_id); SELECT RAISE(ABORT, 'health_plan_readings correction chain - C2 a correction names an earlier reading only') WHERE NEW.corrects_reading_id >= (CASE WHEN NEW.id IS NULL OR NEW.id < 0 THEN (SELECT IFNULL(MAX(id), 0) + 1 FROM health_plan_readings) ELSE NEW.id END); SELECT RAISE(ABORT, 'health_plan_readings correction chain - C1 a correction names a reading of the same plan, at the same level') WHERE (SELECT plan_id FROM health_plan_readings WHERE id = NEW.corrects_reading_id) IS NOT NEW.plan_id OR (SELECT person_id FROM health_plan_readings WHERE id = NEW.corrects_reading_id) IS NOT NEW.person_id; END;
CREATE TRIGGER gw_chain_medical_bill_statements_insert BEFORE INSERT ON medical_bill_statements WHEN NEW.corrects_statement_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'medical_bill_statements correction chain - C2 the corrected statement does not exist') WHERE NOT EXISTS (SELECT 1 FROM medical_bill_statements WHERE id = NEW.corrects_statement_id); SELECT RAISE(ABORT, 'medical_bill_statements correction chain - C2 a correction names an earlier statement only') WHERE NEW.corrects_statement_id >= (CASE WHEN NEW.id IS NULL OR NEW.id < 0 THEN (SELECT IFNULL(MAX(id), 0) + 1 FROM medical_bill_statements) ELSE NEW.id END); SELECT RAISE(ABORT, 'medical_bill_statements correction chain - C1 a correction names a statement of the same account') WHERE (SELECT account_id FROM medical_bill_statements WHERE id = NEW.corrects_statement_id) IS NOT NEW.account_id; END;
CREATE TRIGGER gw_kept_eob_check_choices_no_delete BEFORE DELETE ON eob_check_choices BEGIN SELECT RAISE(ABORT, 'eob_check_choices kept, never edited'); END;
CREATE TRIGGER gw_kept_eob_check_choices_no_update BEFORE UPDATE ON eob_check_choices BEGIN SELECT RAISE(ABORT, 'eob_check_choices kept, never edited'); END;
CREATE TRIGGER gw_kept_eob_line_confirmations_no_delete BEFORE DELETE ON eob_line_confirmations BEGIN SELECT RAISE(ABORT, 'eob_line_confirmations kept, never edited'); END;
CREATE TRIGGER gw_kept_eob_line_confirmations_no_update BEFORE UPDATE ON eob_line_confirmations BEGIN SELECT RAISE(ABORT, 'eob_line_confirmations kept, never edited'); END;
CREATE TRIGGER gw_kept_eob_lines_no_delete BEFORE DELETE ON eob_lines BEGIN SELECT RAISE(ABORT, 'eob_lines kept, never edited'); END;
CREATE TRIGGER gw_kept_eob_lines_no_update BEFORE UPDATE ON eob_lines BEGIN SELECT RAISE(ABORT, 'eob_lines kept, never edited'); END;
CREATE TRIGGER gw_kept_eob_links_no_delete BEFORE DELETE ON eob_links BEGIN SELECT RAISE(ABORT, 'eob_links kept, never edited'); END;
CREATE TRIGGER gw_kept_eob_links_no_update BEFORE UPDATE ON eob_links BEGIN SELECT RAISE(ABORT, 'eob_links kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_benefit_periods_no_delete BEFORE DELETE ON health_plan_benefit_periods BEGIN SELECT RAISE(ABORT, 'health_plan_benefit_periods kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_benefit_periods_no_update BEFORE UPDATE ON health_plan_benefit_periods BEGIN SELECT RAISE(ABORT, 'health_plan_benefit_periods kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_copays_no_delete BEFORE DELETE ON health_plan_copays BEGIN SELECT RAISE(ABORT, 'health_plan_copays kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_copays_no_update BEFORE UPDATE ON health_plan_copays BEGIN SELECT RAISE(ABORT, 'health_plan_copays kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_figure_provenance_no_delete BEFORE DELETE ON health_plan_figure_provenance BEGIN SELECT RAISE(ABORT, 'health_plan_figure_provenance kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_figure_provenance_no_update BEFORE UPDATE ON health_plan_figure_provenance BEGIN SELECT RAISE(ABORT, 'health_plan_figure_provenance kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_legacy_migration_no_delete BEFORE DELETE ON health_plan_legacy_migration BEGIN SELECT RAISE(ABORT, 'health_plan_legacy_migration kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_legacy_migration_no_update BEFORE UPDATE ON health_plan_legacy_migration BEGIN SELECT RAISE(ABORT, 'health_plan_legacy_migration kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_operations_no_delete BEFORE DELETE ON health_plan_operations BEGIN SELECT RAISE(ABORT, 'health_plan_operations kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_operations_no_update BEFORE UPDATE ON health_plan_operations BEGIN SELECT RAISE(ABORT, 'health_plan_operations kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_period_events_no_delete BEFORE DELETE ON health_plan_period_events BEGIN SELECT RAISE(ABORT, 'health_plan_period_events kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_period_events_no_update BEFORE UPDATE ON health_plan_period_events BEGIN SELECT RAISE(ABORT, 'health_plan_period_events kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_readings_no_delete BEFORE DELETE ON health_plan_readings BEGIN SELECT RAISE(ABORT, 'health_plan_readings kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_readings_no_update BEFORE UPDATE ON health_plan_readings BEGIN SELECT RAISE(ABORT, 'health_plan_readings kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_status_events_no_delete BEFORE DELETE ON health_plan_status_events BEGIN SELECT RAISE(ABORT, 'health_plan_status_events kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_status_events_no_update BEFORE UPDATE ON health_plan_status_events BEGIN SELECT RAISE(ABORT, 'health_plan_status_events kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_term_versions_no_delete BEFORE DELETE ON health_plan_term_versions BEGIN SELECT RAISE(ABORT, 'health_plan_term_versions kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plan_term_versions_no_update BEFORE UPDATE ON health_plan_term_versions BEGIN SELECT RAISE(ABORT, 'health_plan_term_versions kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plans_no_delete BEFORE DELETE ON health_plans BEGIN SELECT RAISE(ABORT, 'health_plans kept, never edited'); END;
CREATE TRIGGER gw_kept_health_plans_no_update BEFORE UPDATE ON health_plans BEGIN SELECT RAISE(ABORT, 'health_plans kept, never edited'); END;
CREATE TRIGGER gw_kept_inquiry_card_links_no_delete BEFORE DELETE ON inquiry_card_links BEGIN SELECT RAISE(ABORT, 'inquiry_card_links kept, never edited'); END;
CREATE TRIGGER gw_kept_inquiry_card_links_no_update BEFORE UPDATE ON inquiry_card_links BEGIN SELECT RAISE(ABORT, 'inquiry_card_links kept, never edited'); END;
CREATE TRIGGER gw_kept_inquiry_cards_no_delete BEFORE DELETE ON inquiry_cards BEGIN SELECT RAISE(ABORT, 'inquiry_cards kept, never edited'); END;
CREATE TRIGGER gw_kept_inquiry_cards_no_update BEFORE UPDATE ON inquiry_cards BEGIN SELECT RAISE(ABORT, 'inquiry_cards kept, never edited'); END;
CREATE TRIGGER gw_kept_medical_bill_statements_no_delete BEFORE DELETE ON medical_bill_statements BEGIN SELECT RAISE(ABORT, 'medical_bill_statements kept, never edited'); END;
CREATE TRIGGER gw_kept_medical_bill_statements_no_update BEFORE UPDATE ON medical_bill_statements BEGIN SELECT RAISE(ABORT, 'medical_bill_statements kept, never edited'); END;
CREATE TRIGGER gw_rules_eob_check_choices_insert BEFORE INSERT ON eob_check_choices BEGIN SELECT RAISE(ABORT, 'eob_check_choices choice - the method is 1 to 4, and the history wording is named') WHERE NEW.method NOT IN (1, 2, 3, 4) OR NEW.history_format IS NULL OR NEW.history_format < 1; SELECT RAISE(ABORT, 'eob_check_choices choice - the term version belongs to the plan') WHERE NOT EXISTS (SELECT 1 FROM health_plan_term_versions v WHERE v.id = NEW.term_version_id AND v.plan_id = NEW.plan_id); SELECT RAISE(ABORT, 'eob_check_choices choice - the copay belongs to the term version') WHERE NEW.copay_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM health_plan_copays k WHERE k.id = NEW.copay_id AND k.term_version_id = NEW.term_version_id); SELECT RAISE(ABORT, 'eob_check_choices choice - the reading is the plan''s own, at plan level, and not a retraction') WHERE NEW.reading_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM health_plan_readings x WHERE x.id = NEW.reading_id AND x.plan_id = NEW.plan_id AND x.person_id IS NULL AND x.correction_kind IS NOT 'retraction'); SELECT RAISE(ABORT, 'eob_check_choices choice - the reading is its current version') WHERE NEW.reading_id IS NOT NULL AND EXISTS (SELECT 1 FROM health_plan_readings z WHERE z.corrects_reading_id = NEW.reading_id); SELECT RAISE(ABORT, 'eob_check_choices choice - a reading is used only with a benefit period') WHERE NEW.reading_id IS NOT NULL AND NEW.benefit_period_id IS NULL; SELECT RAISE(ABORT, 'eob_check_choices choice - the benefit period is the plan''s own, and not a retraction') WHERE NEW.benefit_period_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM health_plan_benefit_periods y WHERE y.id = NEW.benefit_period_id AND y.plan_id = NEW.plan_id AND y.correction_kind IS NOT 'retraction'); SELECT RAISE(ABORT, 'eob_check_choices choice - the benefit period is the current statement') WHERE NEW.benefit_period_id IS NOT NULL AND EXISTS (SELECT 1 FROM health_plan_benefit_periods z WHERE z.corrects_period_id = NEW.benefit_period_id); SELECT RAISE(ABORT, 'eob_check_choices choice - the line is a version of the line as first entered') WHERE NOT EXISTS (SELECT 1 FROM eob_lines o WHERE o.id = NEW.root_line_id AND o.corrects_line_id IS NULL) OR NOT EXISTS (SELECT 1 FROM eob_lines l, eob_lines o WHERE l.id = NEW.eob_line_id AND o.id = NEW.root_line_id AND l.statement_id = o.statement_id); END;
CREATE TRIGGER gw_rules_health_plan_benefit_periods_insert BEFORE INSERT ON health_plan_benefit_periods BEGIN SELECT RAISE(ABORT, 'health_plan_benefit_periods correction chain - a correction names what it corrects, and only a correction does') WHERE (NEW.corrects_period_id IS NULL) <> (NEW.correction_kind IS NULL); SELECT RAISE(ABORT, 'health_plan_benefit_periods correction chain - C4 a correction is a correction or a retraction') WHERE NEW.correction_kind IS NOT NULL AND NEW.correction_kind NOT IN ('correction', 'retraction'); SELECT RAISE(ABORT, 'health_plan_benefit_periods correction chain - C4 a retraction carries no dates') WHERE NEW.correction_kind = 'retraction' AND (NEW.period_start IS NOT NULL OR NEW.period_end IS NOT NULL OR NEW.source IS NOT NULL); SELECT RAISE(ABORT, 'health_plan_benefit_periods benefit period - a benefit period has a start, an end and a source') WHERE NEW.correction_kind IS NOT 'retraction' AND (NEW.period_start IS NULL OR NEW.period_end IS NULL OR NEW.source IS NULL OR NEW.source NOT IN ('plan_summary', 'id_card', 'insurer_letter', 'plan_document', 'insurer_told_me', 'other')); SELECT RAISE(ABORT, 'health_plan_benefit_periods benefit period - the start is on or before the end') WHERE NEW.correction_kind IS NOT 'retraction' AND NEW.period_start > NEW.period_end; SELECT RAISE(ABORT, 'health_plan_benefit_periods correction chain - C4 a retraction is not corrected') WHERE (SELECT correction_kind FROM health_plan_benefit_periods WHERE id = NEW.corrects_period_id) = 'retraction'; SELECT RAISE(ABORT, 'health_plan_benefit_periods benefit period - R4-2 two current benefit periods of one plan may not overlap') WHERE NEW.correction_kind IS NOT 'retraction' AND EXISTS (SELECT 1 FROM health_plan_benefit_periods p WHERE p.plan_id = NEW.plan_id AND p.correction_kind IS NOT 'retraction' AND p.id IS NOT NEW.corrects_period_id AND NOT EXISTS (SELECT 1 FROM health_plan_benefit_periods q WHERE q.corrects_period_id = p.id) AND p.period_start <= NEW.period_end AND NEW.period_start <= p.period_end); END;
CREATE TRIGGER gw_rules_health_plan_readings_insert BEFORE INSERT ON health_plan_readings BEGIN SELECT RAISE(ABORT, 'health_plan_readings correction chain - a correction names what it corrects, and only a correction does') WHERE (NEW.corrects_reading_id IS NULL) <> (NEW.correction_kind IS NULL); SELECT RAISE(ABORT, 'health_plan_readings correction chain - C4 a correction is a correction or a retraction') WHERE NEW.correction_kind IS NOT NULL AND NEW.correction_kind NOT IN ('correction', 'retraction'); SELECT RAISE(ABORT, 'health_plan_readings correction chain - C4 a retraction carries no figures') WHERE NEW.correction_kind = 'retraction' AND (NEW.deductible_met IS NOT NULL OR NEW.oop_met IS NOT NULL); SELECT RAISE(ABORT, 'health_plan_readings correction chain - C4 a retraction keeps the date of what it retracts') WHERE NEW.correction_kind = 'retraction' AND NEW.as_of IS NOT (SELECT as_of FROM health_plan_readings WHERE id = NEW.corrects_reading_id); SELECT RAISE(ABORT, 'health_plan_readings correction chain - C4 a correction carries a figure') WHERE NEW.correction_kind = 'correction' AND NEW.deductible_met IS NULL AND NEW.oop_met IS NULL; SELECT RAISE(ABORT, 'health_plan_readings correction chain - C4 a retraction is not corrected') WHERE (SELECT correction_kind FROM health_plan_readings WHERE id = NEW.corrects_reading_id) = 'retraction'; END;
CREATE TRIGGER gw_rules_inquiry_card_links_insert BEFORE INSERT ON inquiry_card_links BEGIN SELECT RAISE(ABORT, 'inquiry_card_links inquiry card - a link row belongs to a provider card') WHERE NOT EXISTS (SELECT 1 FROM inquiry_cards WHERE id = NEW.card_id AND kind = 'provider'); SELECT RAISE(ABORT, 'inquiry_card_links inquiry card - the event exists and says linked') WHERE NOT EXISTS (SELECT 1 FROM eob_links WHERE id = NEW.link_event_id AND linked = 1); SELECT RAISE(ABORT, 'inquiry_card_links inquiry card - the event links this line') WHERE (SELECT eob_line_id FROM eob_links WHERE id = NEW.link_event_id) IS NOT NEW.eob_line_id; SELECT RAISE(ABORT, 'inquiry_card_links inquiry card - the event is for a bill in the card''s bill account') WHERE (SELECT account_id FROM medical_bill_statements WHERE id = (SELECT bill_statement_id FROM eob_links WHERE id = NEW.link_event_id)) IS NOT (SELECT b.account_id FROM medical_bill_statements b, inquiry_cards x WHERE x.id = NEW.card_id AND b.id = x.bill_statement_id); SELECT RAISE(ABORT, 'inquiry_card_links inquiry card - the event is still the newest for its line and bill') WHERE EXISTS (SELECT 1 FROM eob_links z, eob_links e WHERE e.id = NEW.link_event_id AND z.eob_line_id = e.eob_line_id AND z.bill_statement_id = e.bill_statement_id AND z.id > e.id); END;
CREATE TRIGGER gw_rules_inquiry_cards_insert BEFORE INSERT ON inquiry_cards BEGIN SELECT RAISE(ABORT, 'inquiry_cards inquiry card - kind, action and versions are from their fixed lists') WHERE NEW.kind NOT IN ('insurer', 'provider') OR NEW.action NOT IN ('print_view_opened', 'saved') OR NEW.snapshot_version NOT IN (1) OR NEW.directory_version < 1; SELECT RAISE(ABORT, 'inquiry_cards inquiry card - an insurer card names its line and that line''s own choice, and no bill') WHERE NEW.kind = 'insurer' AND (NEW.bill_statement_id IS NOT NULL OR NOT EXISTS (SELECT 1 FROM eob_lines l WHERE l.id = NEW.eob_line_id) OR NOT EXISTS (SELECT 1 FROM eob_check_choices x WHERE x.id = NEW.choice_id AND x.eob_line_id = NEW.eob_line_id)); SELECT RAISE(ABORT, 'inquiry_cards inquiry card - a provider card names a provider bill statement, and no line or choice') WHERE NEW.kind = 'provider' AND (NEW.eob_line_id IS NOT NULL OR NEW.choice_id IS NOT NULL OR NOT EXISTS (SELECT 1 FROM medical_bill_statements b WHERE b.id = NEW.bill_statement_id AND b.source = 'provider')); SELECT RAISE(ABORT, 'inquiry_cards inquiry card - an empty or blank message is stored as none') WHERE NEW.message IS NOT NULL AND trim(NEW.message, ' ' || char(9) || char(10) || char(13)) = ''; SELECT RAISE(ABORT, 'inquiry_cards inquiry card - S4-25 the utterance records this act on this card') WHERE (SELECT content FROM utterances WHERE id = NEW.utterance_id) IS NULL OR json_extract((SELECT content FROM utterances WHERE id = NEW.utterance_id), '$.statement') IS NOT 'inquiry_card_action_recorded' OR json_extract((SELECT content FROM utterances WHERE id = NEW.utterance_id), '$.kind') IS NOT NEW.kind OR json_extract((SELECT content FROM utterances WHERE id = NEW.utterance_id), '$.action') IS NOT NEW.action OR json_extract((SELECT content FROM utterances WHERE id = NEW.utterance_id), '$.source_id') IS NOT IFNULL(NEW.eob_line_id, NEW.bill_statement_id) OR json_extract((SELECT content FROM utterances WHERE id = NEW.utterance_id), '$.has_message') IS NOT (CASE WHEN NEW.message IS NULL THEN 0 ELSE 1 END); END;
CREATE INDEX ix_account_banks_account_id ON account_banks (account_id);
CREATE INDEX ix_artefact_hash ON artefacts (content_hash);
CREATE INDEX ix_ctl_checking_txn ON checking_transaction_links (checking_transaction_id);
CREATE INDEX ix_ctl_debt_entry ON checking_transaction_links (debt_ledger_entry_id);
CREATE INDEX ix_dle_account_date ON debt_ledger_entries (debt_account_id, entry_date);
CREATE INDEX ix_dle_entry_type ON debt_ledger_entries (entry_type);
CREATE INDEX ix_dle_recurring ON debt_ledger_entries (linked_recurring_payment_id);
CREATE INDEX ix_dle_source_type ON debt_ledger_entries (source_type);
CREATE INDEX ix_edet_expense ON expense_determinations (expense_id);
CREATE INDEX ix_efa_expense ON expense_funding_allocations (expense_id);
CREATE INDEX ix_eob_choices_root ON eob_check_choices (root_line_id);
CREATE INDEX ix_eob_conf_line ON eob_line_confirmations (eob_line_id);
CREATE INDEX ix_eob_lines_statement ON eob_lines (statement_id);
CREATE INDEX ix_eob_links_line ON eob_links (eob_line_id);
CREATE INDEX ix_eov_expense ON expense_obligation_versions (expense_id);
CREATE INDEX ix_eref_expense ON expense_refunds (expense_id);
CREATE INDEX ix_evidence_proposition ON evidence (proposition_id);
CREATE INDEX ix_evidence_reading ON evidence (reading_id);
CREATE INDEX ix_evidence_utterance ON evidence (utterance_id);
CREATE INDEX ix_hist_category_created ON historian_entries (event_category, created_at);
CREATE INDEX ix_hist_category_debt ON historian_entries (event_category, debt_account_id);
CREATE INDEX ix_hist_debt_created ON historian_entries (debt_account_id, created_at);
CREATE INDEX ix_household_facts_key ON household_facts ("key");
CREATE INDEX ix_hp_benefit_periods_plan ON health_plan_benefit_periods (plan_id);
CREATE INDEX ix_hp_copays_version ON health_plan_copays (term_version_id);
CREATE INDEX ix_hp_period_plan ON health_plan_period_events (plan_id);
CREATE INDEX ix_hp_prov_version ON health_plan_figure_provenance (term_version_id);
CREATE INDEX ix_hp_status_plan ON health_plan_status_events (plan_id);
CREATE INDEX ix_ledger_line_records_transaction_id ON ledger_line_records (transaction_id);
CREATE INDEX ix_mbs_account ON medical_bill_statements (account_id);
CREATE INDEX ix_person_alias ON person_aliases (alias);
CREATE INDEX ix_person_assign_expense ON person_assignments (expense_id);
CREATE INDEX ix_prop_kind ON propositions (kind);
CREATE INDEX ix_prop_object_expense ON propositions (object_expense_id);
CREATE INDEX ix_prop_object_obligation ON propositions (object_obligation_id);
CREATE INDEX ix_prop_object_payment ON propositions (object_payment_id);
CREATE INDEX ix_prop_object_plan ON propositions (object_plan_id);
CREATE INDEX ix_prop_object_proposition ON propositions (object_proposition_id);
CREATE INDEX ix_prop_subject_artefact ON propositions (subject_artefact_id);
CREATE INDEX ix_prop_subject_expense ON propositions (subject_expense_id);
CREATE INDEX ix_prop_subject_obligation ON propositions (subject_obligation_id);
CREATE INDEX ix_prop_subject_party ON propositions (subject_party_id);
CREATE INDEX ix_prop_subject_payment ON propositions (subject_payment_id);
CREATE INDEX ix_prop_subject_plan ON propositions (subject_plan_id);
CREATE INDEX ix_prop_subject_proposition ON propositions (subject_proposition_id);
CREATE INDEX ix_prop_subject_utterance ON propositions (subject_utterance_id);
CREATE INDEX ix_rdp_account_active ON recurring_debt_payments (debt_account_id, is_active);
CREATE INDEX ix_rdp_schedule_active ON recurring_debt_payments (scheduled_date_of_month, is_active);
CREATE INDEX ix_reading_artefact ON readings (artefact_id);
CREATE INDEX ix_transaction_corrections_transaction_id ON transaction_corrections (transaction_id);
CREATE INDEX ix_trip_history_dates ON trip_history (start_date, end_date);
CREATE INDEX ix_trip_history_region ON trip_history (region);
CREATE INDEX ix_txn_account_date ON transactions (account_id, date);
CREATE INDEX ix_txn_account_import ON transactions (account_id, import_id);
CREATE INDEX ix_txn_category ON transactions (category_id);
CREATE UNIQUE INDEX ux_eob_check_choices_corrects ON eob_check_choices (corrects_choice_id);
CREATE UNIQUE INDEX ux_eob_lines_corrects ON eob_lines (corrects_line_id);
CREATE UNIQUE INDEX ux_health_plan_benefit_periods_corrects ON health_plan_benefit_periods (corrects_period_id);
CREATE UNIQUE INDEX ux_health_plan_period_events_corrects ON health_plan_period_events (corrects_event_id);
CREATE UNIQUE INDEX ux_health_plan_period_events_first_correction ON health_plan_period_events (plan_id, field) WHERE kind = 'correction' AND corrects_event_id IS NULL;
CREATE UNIQUE INDEX ux_health_plan_readings_corrects ON health_plan_readings (corrects_reading_id);
CREATE UNIQUE INDEX ux_medical_bill_statements_corrects ON medical_bill_statements (corrects_statement_id);
