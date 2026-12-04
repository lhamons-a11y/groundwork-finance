"""Groundwork — Migration. Safe to call every boot."""
import logging
from core.database import init_db, engine, CATEGORY_TREE
from sqlalchemy import text

logger = logging.getLogger('groundwork.migrate')

# ── Schema version gate ──────────────────────────────────────────────────────
# Bump this string whenever ANY step in run_migration_if_needed changes
# (new column, new index, new table, new seed/rename step). When the stored
# version matches, the entire migration body is skipped — no per-table PRAGMAs,
# no index churn — making every post-first-boot launch effectively instant.
# The version is written ONLY after a fully successful run, so a failed
# migration retries on next boot instead of being silently skipped forever.
SCHEMA_VERSION = '20261203-inquiry-card'   # EOB build Stage 4 (EOB_STAGE_4_INQUIRY_CARD.md revision 7; Rob 2026-12-03):
# inquiry_cards and inquiry_card_links (create_all), both kept never edited, each with its own triggers, and their
# insert rules (HEALTH_CHAIN_TABLES, _install_kept_triggers). No existing table changes; no row is written.
# Before it, '20261203-eob-calculation'   # EOB build Stage 3 (EOB_STAGE_3_CALCULATION.md revision 8; Rob 2026-12-03):
# eob_check_choices and health_plan_benefit_periods (create_all, both kept never edited), the readings' corrects_reading_id,
# correction_kind and note (_NEW_PLAN_READING_COLUMNS; columns only, no row written), and the database's rules for the
# readings' corrections, the benefit periods (overlap refused) and the choices (_install_kept_triggers, HEALTH_CHAIN_TABLES).
# Before it, '20261127-plan-terms'   # EOB build Stage 2 (EOB_STAGE_2_PLAN_TERMS.md; Rob 2026-11-27): plan terms -
# health_plan_term_versions.coinsurance (_NEW_PLAN_TERM_COLUMNS); health_plan_copays, health_plan_figure_provenance,
# health_plan_period_events and health_plan_legacy_migration (create_all); the kept-never-edited triggers now also on
# health_plans, health_plan_term_versions, health_plan_readings and health_plan_operations (_install_kept_triggers); and
# the one-time §7A migration (_plan_terms_legacy_migration).
# Before it, '20261127-eob-records'   # EOB build Stage 1 (EOB_BUILD_DESIGN.md §3, §9; Rob 2026-11-27): eob_lines,
# eob_links, eob_line_confirmations (create_all), medical_bill_statements.corrects_statement_id (_NEW_MEDICAL_STATEMENT_COLUMNS),
# and the kept-never-edited triggers on every IMMUTABLE_HEALTH_TABLES table (_install_kept_triggers; new databases get them
# from init_db's after_create, existing ones here).
# Before it, '20261112-balance-set-at'   # QA 2026-11-12 (unreleased, one bump for both): debt_accounts.current_balance_set_at
# (_NEW_DEBT_COLUMNS) - when the person last typed a debt's balance (item 4); and a CATEGORY_TREE leaf, Retirement Income
# (Social Security, pensions), seeded through _seed_child_categories on the version change, as '20261009-municipal-utilities'
# was. This bump replaced the unreleased '20261112-retirement-income' before it shipped.
# Before it, '20261105-trip-planner'   # trips.planner_json - what was typed in the planner, so a saved trip can be reopened (TRIP_SAVED.md)
# Before it, '20261030-goal-accounts'   # item 114 H19: sinking_funds.account_id - the account a goal's money is kept in
# Before it, '20261030-companion-account-types'   # a loan/mortgage/lease debt's companion Account typed 'loan', not 'credit' (_companion_account_types_v1; data only, models unchanged)
# Before it, '20261022-local-clock'   # item 109 (LOCAL_CLOCK.md T3): stored UTC moments converted once to local time
# Before it, '20261019-collections'   # item 101 (COLLECTIONS.md): medical_collections (create_all)
# Before it, '20261019-medical-bills'   # item 94 (BILL_THAT_LANDS.md): medical_providers, medical_bill_accounts, medical_bill_statements (create_all)
# Before it, '20261018-household-statements'   # item 93 stages 3-4 (BANK_SIDE_RECORDS.md B2-B4, B8, B11): account_banks, standing_statements, ledger_line_records, earlier_answers, reversal_answers (create_all)
# Before it, '20261017-named-people'   # item 92: the care_for table (create_all) + health_plan_readings.person_id
# Before it, '20261016-care-answers' (item 89: the care_answers table, through init_db's create_all).
# Before it, '20261015-plan-year' (item 87: health_plan_readings + health_plan_term_versions.tier).
# Before it, '20261014-hsa-fsa' (item 86: the health_account_terms table, through init_db's create_all).
# Before it, '20261014-home-codes' (item 85: a Shopping leaf, data only; models unchanged); item 84 before that.
# This bump carries no migrate.py code: the trips table reaches an existing database through init_db's create_all.
# The old trip_budget setting is carried in as the first trip by core/trips.py on first read, and kept.
# Before it, '20261011-gift-tables':
# This bump adds sinking_funds.purpose (_NEW_SINKING_FUND_COLUMNS) and four tables through init_db's create_all. The
# gift_people_json setting is carried into the tables by core/gifts.py on first read, not here, and is kept.
# Before it, '20261011-work-reimbursements': this bump carries no migrate.py code: the new reimbursable_items and reimbursement_matches tables reach an existing
# database through init_db's create_all, which runs only when the stored version differs. Before it, '20261010-ai-log'
# added the ai_log table the same way.
# Earlier: the new ai_log table reaches an existing database through init_db's
# create_all, which runs only when the stored version differs. Before it, '20261010-bill-readings' added the
# bill_readings table the same way; before that, '20261009-municipal-utilities'
# added a CATEGORY_TREE leaf (through _seed_child_categories, likewise only on a version change); before that, '20261008-trip-bookings'
# added the trip_bookings table (TRIP_BOOKED.md, item 50). The previous version, '20261002-household-facts', added the household_facts table and carried existing answers
# over (ONBOARDING_REVISIT.md); before it, '20260928-willingness-declarations' added the willingness_declarations table;
# before it,
# '20260927-cloud-ai-removed' removed cloud AI. This bump carries no migrate.py code: a
# new MODEL table is created by init_db's create_all, which runs only when the stored version differs - so a new
# table needs a bump exactly as a new column does, and s51's fingerprint of this file cannot see it (s129 proves
# the upgrade instead).
# Distinct from every value an existing database can hold - master's '20260926-debt-figure-sources' and
# earlier, and 1.x's '20260725-byb' / '20260926-lts-debt-figure-sources' / '20260927-lts-cloud-ai-removed' -
# so each of them migrates on reaching this code.
# The fingerprint of this file's code at this SCHEMA_VERSION (smoke section s51). Change anything the
# migration does and s51 fails until BOTH lines above and below are updated - the version first, then
# the fingerprint s51 prints. A change without a bump is skipped on every existing database.
# (Re-pinned 2026-10-24 without a bump: the migration did not change, the fingerprint's method did - panel I-08, so
# the same file reads the same on Python 3.12, 3.13 and 3.15.)
# (Re-pinned 2026-11-13 without a bump, QA X4: the version is still unreleased - an income leaf that stops being
# optional is turned on.)
# (Re-pinned 2026-12-02 without a bump: '20261127-plan-terms' is still unreleased - a protection that can't be installed
# now stops start-up, Rob's ruling of 2026-12-02.)
# (Re-pinned 2026-12-03 with SCHEMA_VERSION '20261203-eob-calculation': EOB build Stage 3's columns, tables and rules,
# and a protection that fails while init_db creates a new table now stops start-up with the same named error.)
# (Re-pinned again the same day without a bump, the version still unreleased: CHAIN_TABLES renamed HEALTH_CHAIN_TABLES,
# since the CHAIN_ prefix belongs to the 2.0 chain-strength names.)
SCHEMA_SPEC_SHA256 = '16659d9ed3195bba556e7cefb3662ea412c12f803d2d2c8925b6176443d96d0c'
# The models' fingerprint (item 24, SCHEMA_PIN_MODELS.md P1): every table and column in core/database.py. A model
# change - a new table, a new column - moves it, and s51 fails until SCHEMA_VERSION is bumped, any new column on an
# existing table is listed in its _NEW_*_COLUMNS list, this pin is updated, and `python schema_fixture.py` has saved
# the new version's schema (s67 upgrades every saved schema).
# (EOB build Stage 1: the models' fingerprint now includes the kept-never-edited triggers, EOB_BUILD_DESIGN.md §9.)
# (EOB build Stage 2: re-pinned with SCHEMA_VERSION '20261127-plan-terms' - the four new plan tables, coinsurance, and
# the triggers on every plan table. Re-pinned again without a bump, the version still unreleased: the period events'
# correction-chain trigger and unique index, C1-C3, Rob 2026-11-27 "Yes add date correction". And again, still
# unreleased, for spec §8 A1-A5: health_plan_status_events, the period events' reason and note and their one-first-
# correction index, the statements' correction_kind, basis and note, the EOB lines' corrects_line_id, correction_kind and
# note, the term versions' note, and the chain rules of the statements and the lines.)
# (EOB build Stage 3: re-pinned with SCHEMA_VERSION '20261203-eob-calculation' - eob_check_choices,
# health_plan_benefit_periods, the readings' corrects_reading_id, correction_kind and note, and the Stage 3 rules.)
# (EOB build Stage 4: re-pinned with SCHEMA_VERSION '20261203-inquiry-card' - inquiry_cards, inquiry_card_links and
# their rules.)
SCHEMA_MODELS_SHA256 = '85dc3b890b9965fd9eb26cecc11afcf4c485bf373ff00d607f45ddb571d057e1'


def _stored_schema_version():
    """Read the recorded schema version via the ORM. Any failure (fresh DB,
    missing table, locked file) returns None → the full migration runs,
    which is the safe direction."""
    try:
        from core.database import db_session, AppSetting
        with db_session() as session:
            row = session.query(AppSetting).filter_by(key='schema_version').first()
            return row.value if row else None
    except Exception:
        return None

_NEW_TRANSACTION_COLUMNS = [
    ('merchant',        "VARCHAR(120) DEFAULT ''"),
    ('posted_date',     "DATE"),
    ('running_balance', "FLOAT"),
    ('mcc',             "VARCHAR(4) DEFAULT ''"),
    ('card_last4',      "VARCHAR(4) DEFAULT ''"),
    ('source',          "VARCHAR(10) DEFAULT ''"),
    ('import_id',       "VARCHAR(64)  DEFAULT ''"),
    ('check_number',    "VARCHAR(20)  DEFAULT ''"),
    ('import_batch',    "VARCHAR(36)"),          # item 93 B7
    ('pending',         "BOOLEAN DEFAULT 0"),    # item 93 B9
]

_NEW_DEBT_COLUMNS = [
    ('linked_account_id', "INTEGER REFERENCES accounts(id)"),
    ('credit_limit',      "FLOAT"),
    # d21: persistence for the paid-in-full flag. Null = not paid; the date
    # doubles as the "paid · March 2026" label. Model line required in
    # core/database.py: paid_off_at = Column(Date, nullable=True)
    ('paid_off_at',       "DATE"),
    # create_debt()/update_debt() in server.py pass debt_type and end_date
    # to the DebtAccount constructor/setattr long before these existed as
    # real columns — same TypeError-on-INSERT failure mode as the other
    # columns in this list. Model lines required in core/database.py:
    # debt_type = Column(String(20), default='credit'); end_date = Column(Date, nullable=True)
    ('debt_type',         "VARCHAR(20) DEFAULT 'credit'"),
    # BANK_BROWSER.md F3: an unlinked card's own bank website; NULL when linked.
    ('portal_url',        "VARCHAR(2048)"),
    ('end_date',          "DATE"),
    # V2: the source of the current APR and minimum ('user' / 'statement' /
    # 'calculated'). Nullable with no default: existing rows show no source
    # rather than a guessed one.
    ('interest_rate_source',   "VARCHAR(12)"),
    ('minimum_payment_source', "VARCHAR(12)"),
    # QA 2026-11-12 item 4: when the person last typed current_balance; NULL on existing rows (not recorded).
    ('current_balance_set_at', "DATETIME"),
]

_NEW_ACCOUNT_COLUMNS = [
    ('minimum_balance', "FLOAT DEFAULT 0"),
    # BANK_BROWSER.md F3: the bank website, nullable, no default.
    ('portal_url',      "VARCHAR(2048)"),
]

_NEW_CATEGORY_COLUMNS = [
    ('is_optional', "BOOLEAN DEFAULT 0"),
    ('is_enabled',  "BOOLEAN DEFAULT 1"),
    ('icon',        "VARCHAR(20) DEFAULT ''"),
]

# Phase 4: these were referenced by server.py (save_debt_history, B6b
# auto-write) long before they existed as real columns — SQLAlchemy's
# declarative constructor raises TypeError on unknown kwargs, so every
# INSERT of a new debt_balance_history row was crashing. Existing DBs get
# them added here; core/database.py's model is now the matching source of
# truth for fresh DBs.
_NEW_DEBT_HISTORY_COLUMNS = [
    ('interest_charged',     "FLOAT"),
    ('statement_period_end', "VARCHAR(10)"),
]

# Phase C: debt_ledger_entries already exists on any post-Phase-A install
# (created via create_all when the table itself was new) — this column is
# new on top of that existing table, so it needs the same ALTER TABLE path
# as everything else in this file. Model line required in core/database.py:
# linked_recurring_payment_id = Column(Integer, ForeignKey('recurring_debt_payments.id'), nullable=True)
_NEW_DEBT_LEDGER_COLUMNS = [
    ('linked_recurring_payment_id', "INTEGER REFERENCES recurring_debt_payments(id)"),
]

# The wizard (_bybCommit in app.js) has always computed these fields, but
# _syncBYBItemToDb never sent them and byb_items had no columns for them —
# every saved decision was silently dropped. See BYBItem's docstring in
# core/database.py.
_NEW_BYB_COLUMNS = [
    ('replacing_id',      "INTEGER"),
    ('decision',          "VARCHAR(20)"),
    ('dti_before',        "FLOAT"),
    ('dti_after',         "FLOAT"),
    ('payoff_impact',     "FLOAT"),
    ('whats_left_before', "FLOAT"),
    ('whats_left_after',  "FLOAT"),
    ('actual_cost',       "FLOAT"),
    ('decided_at',        "DATETIME"),
]


# The healthcare record shape lands as new TABLES, which `init_db()`/`create_all` creates on
# fresh and existing databases alike — no DDL needed here. The one exception is the foreign
# key added to an existing table, which create_all will not add to a table that already
# exists. Nullable and additive: no row is rewritten and nothing reads it yet.
_NEW_HISTORIAN_COLUMNS = [
    ('healthcare_expense_id', "INTEGER REFERENCES healthcare_expenses(id)"),
]

# Added with reversal/chargeback: when the money actually moved, distinct from when the
# expense was incurred and from when we heard about it.
# Slice 2 of the evidence substrate (gw 2.0/ARTEFACT_READING_SLICE.md). `artefacts` and
# `readings` are new tables (create_all). These are the additive columns on the two slice-1
# tables that create_all will not add: the reading source on the relationship, and the artefact
# slots on propositions. Nullable, no row rewritten, the state discipline unchanged - which is
# why slice 1 left `utterance_id` nullable and enforces exactly-one-source as a guard.
_NEW_EVIDENCE_COLUMNS = [
    ('reading_id', "INTEGER REFERENCES readings(id)"),
]
# Slice 3 (gw 2.0/ARTEFACT_ORIGIN.md): the institution anchor - a reference to the utterance
# that minted the institution. Additive and nullable; household parties keep person_id and
# never receive it. Exactly-one-anchor is a guard in core/database.py, not a CHECK.
_NEW_PARTY_COLUMNS = [
    ('minted_by_id', "INTEGER REFERENCES utterances(id)"),
]

_NEW_PROPOSITION_COLUMNS = [
    ('subject_artefact_id', "INTEGER REFERENCES artefacts(id)"),
    ('object_artefact_id',  "INTEGER REFERENCES artefacts(id)"),
    # Obligation identity (gw 2.0/OBLIGATION_IDENTITY.md): the obligation referent slots. The
    # `obligations` table itself is new (create_all). No data step: a DebtAccount is decomposable
    # into an obligation only where its asserting party is a fact, and in production (zero
    # Person rows) it is not - no synthetic migration, by ruling.
    ('subject_obligation_id', "INTEGER REFERENCES obligations(id)"),
    ('object_obligation_id',  "INTEGER REFERENCES obligations(id)"),
    # Payment identity (gw 2.0/PAYMENT_IDENTITY.md): the payment referent slots; `payments` is new
    # (create_all). No data step: DebtLedgerEntry / CheckingTransactionLink are household assertions
    # with the payment identity missing from the middle, decomposable only where the asserting
    # party is a fact - not in production. No synthetic migration, by ruling.
    ('subject_payment_id',    "INTEGER REFERENCES payments(id)"),
    ('object_payment_id',     "INTEGER REFERENCES payments(id)"),
    # Ab7 (gw 2.0/PROPOSITION_ABOUTNESS.md): a proposition as subject - used by exactly one ruled
    # kind, proposition_concerns. Subject side only; nothing forced an object-side slot. No data step.
    ('subject_proposition_id', "INTEGER REFERENCES propositions(id)"),
    # Expense identity (gw 2.0/EXPENSE_IDENTITY.md): the expense referent slots; `expenses` is new
    # (create_all). No data step: HealthcareExpense is already identity-only and decomposable only
    # where its asserting party is a fact - not in production; Transaction.category_id is a stance
    # about nothing minted and is not re-homed. No synthetic migration, by ruling.
    ('subject_expense_id',     "INTEGER REFERENCES expenses(id)"),
    ('object_expense_id',      "INTEGER REFERENCES expenses(id)"),
    # Plan identity (gw 2.0/PLAN_IDENTITY.md): the plan referent slots; `plans` is new (create_all).
    # No data step: HealthPlan / HealthPlanTermVersion fuse the plan with asserted terms and are
    # decomposable only where the asserting party is a fact - not in production. Additive only.
    ('subject_plan_id',        "INTEGER REFERENCES plans(id)"),
    ('object_plan_id',         "INTEGER REFERENCES plans(id)"),
    # proposition_corresponds (gw 2.0/PROPOSITION_CORRESPONDENCE.md): the object-side proposition
    # slot, forced because a correspondence has two participants of one type; used by that kind
    # alone. No data step.
    ('object_proposition_id',  "INTEGER REFERENCES propositions(id)"),
]

_NEW_FUNDING_ALLOCATION_COLUMNS = [
    ('occurred_on', "VARCHAR(10)"),
]

# PLAN_YEAR_TRACKING.md P2 (item 87): the coverage tier is a term, so it is versioned with the deductible.
# NAMED_PEOPLE.md N5b (item 92): a reading may be one person's, in a family plan.
_NEW_PLAN_READING_COLUMNS = [
    ('person_id', "INTEGER REFERENCES people(id)"),
    # EOB build Stage 3 §5.2 (R3-3): corrections and retractions, as new rows. Columns only: no row is written, and
    # every existing reading is the head of its own chain.
    ('corrects_reading_id', 'INTEGER REFERENCES health_plan_readings(id)'),
    ('correction_kind', 'VARCHAR(12)'),
    ('note', 'VARCHAR(500)'),
]

_NEW_PLAN_TERM_COLUMNS = [
    ('tier', "VARCHAR(8) DEFAULT ''"),
    ('coinsurance', 'FLOAT'),            # EOB build Stage 2 (spec §3): no default - NULL is unknown
    ('note', 'VARCHAR(500)'),            # Stage 2 §8 A5: the person's note on a correction or change
]

# EOB build Stage 1 (EOB_CHECK_AND_INQUIRY.md §2, R1): a corrected statement names the one it corrects - a link,
# nullable, no default; no existing row is rewritten (no backfill, design §9).
_NEW_MEDICAL_STATEMENT_COLUMNS = [
    ('corrects_statement_id', "INTEGER REFERENCES medical_bill_statements(id)"),
    # EOB build Stage 2 §8 (A3-A5): an edit's kind, a statement's basis (a document, or what the provider told the
    # person) and the person's note. ALTER TABLE ADD COLUMN adds no row edit: the kept triggers stay as they are, and an
    # existing statement reads basis 'document' from the column default.
    ('correction_kind', 'VARCHAR(12)'),
    ('basis', "VARCHAR(10) DEFAULT 'document'"),
    ('note', 'VARCHAR(500)'),
]

_NEW_EOB_LINE_COLUMNS = [             # EOB build Stage 2 §8 A3/A5
    ('corrects_line_id', 'INTEGER REFERENCES eob_lines(id)'),
    ('correction_kind', 'VARCHAR(12)'),
    ('note', 'VARCHAR(500)'),
]

_NEW_TRIP_COLUMNS = [
    # TRIP_SAVED.md: trips saved before this have none, and reopen with their name and dates only.
    ('planner_json', "TEXT DEFAULT ''"),
]

_NEW_SINKING_FUND_COLUMNS = [
    # GIFT_BUDGET.md G2: 'gift' marks a gift fund. Existing funds stay '' - ordinary funds.
    ('purpose', "VARCHAR(20) DEFAULT ''"),
    # Item 114 H19: the account a goal's money is kept in. Existing goals stay NULL until the person says (asked once).
    ('account_id', 'INTEGER'),
]


# Item 84 (FUEL_NAMES_2.md, Rob 2026-10-13): fill-ups are "Gasoline / Diesel", the natural-gas utility is "Natural Gas",
# and public charging has its own "EV Charging" under Transportation. Every stored copy of a renamed name follows it.
_V84_JSON_KEYS = ('import_rules_json', 'category_map_json', 'app_snapshot', 'category_aliases_json', 'tidy_answers_json')


def _v84_rename_refs(conn, old, new):
    conn.execute(text('UPDATE budget_items SET category = :n WHERE category = :o'), {'n': new, 'o': old})
    conn.execute(text('UPDATE budget_items SET name = :n WHERE name = :o'), {'n': new, 'o': old})
    for table in ('willingness_declarations', 'debt_ledger_entries', 'byb_items'):
        has = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"), {'t': table}).fetchone()
        if has:
            conn.execute(text(f'UPDATE {table} SET category = :n WHERE category = :o'), {'n': new, 'o': old})
    for key in _V84_JSON_KEYS:
        row = conn.execute(text('SELECT id, value FROM app_settings WHERE key = :k'), {'k': key}).fetchone()
        if row and row[1] and f'"{old}"' in row[1]:
            conn.execute(text('UPDATE app_settings SET value = :v WHERE id = :i'),
                         {'v': row[1].replace(f'"{old}"', f'"{new}"'), 'i': row[0]})


def _v84_merge_or_rename(conn, old_id, old, new):
    """Rename the category, or - when the new name is already taken - move what the old one holds into it."""
    taken = conn.execute(text('SELECT id FROM categories WHERE name = :n'), {'n': new}).fetchone()
    if taken:
        conn.execute(text('UPDATE transactions SET category_id = :t WHERE category_id = :o'), {'t': taken[0], 'o': old_id})
        conn.execute(text('UPDATE categories SET parent_id = :t WHERE parent_id = :o'), {'t': taken[0], 'o': old_id})
        conn.execute(text('DELETE FROM categories WHERE id = :o'), {'o': old_id})
    else:
        conn.execute(text('UPDATE categories SET name = :n WHERE id = :o'), {'n': new, 'o': old_id})
    _v84_rename_refs(conn, old, new)


def _fuel_names_v84():
    """Idempotent: a second run finds nothing to rename and EV Charging already there."""
    with engine.connect() as conn:
        has = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='categories'")).fetchone()
        if not has:
            return
        fuel = conn.execute(text("SELECT id FROM categories WHERE name = 'Gas / Fuel'")).fetchone()
        if fuel:
            _v84_merge_or_rename(conn, fuel[0], 'Gas / Fuel', 'Gasoline / Diesel')
        util = conn.execute(text("SELECT id FROM categories WHERE name = 'Utilities' AND parent_id IS NULL")).fetchone()
        if util:
            gas = conn.execute(text("SELECT id FROM categories WHERE name = 'Gas' AND parent_id = :u"), {'u': util[0]}).fetchone()
            if gas:                                       # only the utility's own "Gas"; a stray top-level one is left
                _v84_merge_or_rename(conn, gas[0], 'Gas', 'Natural Gas')
        trans = conn.execute(text("SELECT id FROM categories WHERE name = 'Transportation' AND parent_id IS NULL")).fetchone()
        ev = conn.execute(text("SELECT id FROM categories WHERE name = 'EV Charging'")).fetchone()
        # item 85: a leaf for general retailers, under Personal - created only where no "Shopping" exists already
        pers = conn.execute(text("SELECT id FROM categories WHERE name = 'Personal' AND parent_id IS NULL")).fetchone()
        shop = conn.execute(text("SELECT id FROM categories WHERE name = 'Shopping'")).fetchone()
        if pers and not shop:
            conn.execute(text("INSERT INTO categories (name, type, color, icon, parent_id, sort_order, is_system, is_optional, is_enabled) "
                              "VALUES ('Shopping', 'expense', '#ec4899', 'bag', :p, 0, 1, 0, 1)"), {'p': pers[0]})
        if trans and not ev:
            conn.execute(text("INSERT INTO categories (name, type, color, icon, parent_id, sort_order, is_system, is_optional, is_enabled) "
                              "VALUES ('EV Charging', 'expense', '#22c55e', 'zap', :p, 0, 1, 0, 1)"), {'p': trans[0]})
        conn.commit()


def _drop_reserve_contributions():
    """Remove the table the reserve briefly had before the allocation rule was frozen.

    `reserve_contributions` modelled the reserve as a fund you pay into, which the frozen rule
    replaced: a reserve is an allocation of a balance, not a movement of one. It shipped for a
    single commit, nothing in the application ever wrote to it, and `reserve_allocations`
    supersedes it.

    Dropped ONLY when empty. A table with rows in it is somebody's data, and this migration
    has no business deciding what those rows meant.
    """
    with engine.connect() as conn:
        exists = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name='reserve_contributions'")).fetchone()
        if not exists:
            return
        rows = conn.execute(text('SELECT COUNT(*) FROM reserve_contributions')).scalar()
        if rows:
            print(f'Migration: reserve_contributions has {rows} rows - left in place')
            return
        conn.execute(text('DROP TABLE reserve_contributions'))
        conn.commit()
        print('Migration: dropped empty reserve_contributions '
              '(superseded by reserve_allocations)')


def _add_missing_columns(table: str, columns: list):
    with engine.connect() as conn:
        existing = {row[1] for row in conn.execute(text(f'PRAGMA table_info({table})'))}
        for name, ddl_type in columns:
            if name in existing:
                continue
            conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {ddl_type}'))
            conn.commit()
            print(f'Migration: added {table}.{name}')


# ── One-time migration flags ─────────────────────────────────────────────────
# Some migrations rewrite user data based on an assumption (e.g. renaming an
# old flat "Food" budget line to "Groceries"). Those must run exactly once, or
# they risk clobbering a value the user has since deliberately set. We record a
# flag in app_settings after each such migration runs, and skip it thereafter.
# _add_missing_columns / _ensure_indexes are naturally idempotent and don't
# need a flag — this is only for data-rewriting steps.

def _migration_done(session, flag: str) -> bool:
    from core.database import AppSetting
    return session.query(AppSetting).filter_by(key=flag).first() is not None


def _mark_migration_done(session, flag: str):
    from core.database import AppSetting
    if not _migration_done(session, flag):
        session.add(AppSetting(key=flag, value='1'))


def _backfill_party_anchors(session):
    """Every `Person` gets its 1:1 `Party` anchor (gw 2.0/PERSON_PARTY_ANCHOR.md, ruled).

    Going forward the anchor is minted in the same unit of work as the `Person` by
    construction (`core.database._mint_party_anchor`). This step exists for databases that
    predate the construction: it creates the anchors `people_without_party` reports, and
    nothing else. Idempotent by construction, and additionally flagged so it does not re-scan
    on every start. In production today it finds nothing - no route has ever created a
    `Person` - and that emptiness is recorded rather than assumed: the count is logged.
    """
    from core.database import backfill_party_anchors
    flag = 'migration_party_anchors_20260912'
    if _migration_done(session, flag):
        return
    created = backfill_party_anchors(session)
    logger.info('Party anchors backfilled: %d person(s) lacked one', created)
    _mark_migration_done(session, flag)


def _companion_account_types_v1(session):
    """A loan, mortgage or lease's companion Account was created with type 'credit' - create_debt typed every
    companion as a credit card - so Settings listed a car loan or a mortgage as a "Credit card". create_debt now types
    them 'loan' (and a debt-type change carries over); this corrects the ones made before. Only an account still at the
    'credit' create_debt gave it is changed: a type the user chose is theirs. Flagged, so it runs once."""
    from core.database import Account, DebtAccount
    flag = 'migration_companion_account_types_20261021'
    if _migration_done(session, flag):
        return
    n = 0
    for d in session.query(DebtAccount).filter(DebtAccount.linked_account_id.isnot(None)).all():
        if (d.debt_type or 'credit') == 'credit':
            continue
        acct = session.get(Account, d.linked_account_id)
        if acct and (acct.type or 'credit') == 'credit':
            acct.type = 'loan'
            n += 1
    logger.info('Companion accounts retyped as loan: %d', n)
    _mark_migration_done(session, flag)


def _carry_over_household_facts(session):
    """Answers given before household_facts existed (home_state, pay_frequency, surplus_goal) get one history row each,
    source 'carried_over', answered_at NULL - when they were said is not known, so it is not invented. After this the
    invariant holds for every fact: the current value equals the latest history row (ONBOARDING_REVISIT.md s4).
    Idempotent: a fact that already has history is left alone."""
    from core import household
    n = household.carry_over(session)
    logger.info('Household facts carried over: %d', n)


def _seed_child_categories(session):
    """
    Add child categories to an existing database.
    Safe to run multiple times — checks each name before inserting.
    Resolves parent IDs dynamically from existing categories.
    """
    from core.database import Category

    existing = {c.name: c for c in session.query(Category).all()}

    added = 0
    for (name, ctype, color, icon, parent_name, sort, is_sys, is_opt) in CATEGORY_TREE:
        if name in existing:
            # Backfill icon / optional flags on categories that predate them.
            cat = existing[name]
            if not cat.icon and icon:
                cat.icon = icon
            if cat.is_optional != is_opt:
                if cat.is_optional and not is_opt:
                    cat.is_enabled = True      # QA 2026-11-13 X4: an income leaf that is no longer off by default is on
                cat.is_optional = is_opt
            if cat.is_enabled is None:
                cat.is_enabled = not is_opt
            continue

        parent_id = None
        if parent_name:
            parent = existing.get(parent_name)
            if not parent:
                continue  # parent not yet in DB — skip for now
            parent_id = parent.id

        cat = Category(
            name=name, type=ctype, color=color, icon=icon,
            parent_id=parent_id, sort_order=sort,
            is_system=is_sys, is_optional=is_opt,
            is_enabled=not is_opt,
        )
        session.add(cat)
        existing[name] = cat
        added += 1

    if added:
        session.flush()
        print(f'Migration: seeded {added} new categories')


def _migrate_old_category_names(session):
    """
    One-time rewrite of legacy flat budget-item category names to their
    modern child-category equivalents. Runs ONCE, guarded by a flag in
    app_settings — after that the user may have deliberately set any of these
    names, so we must never rewrite them again.

    Only touches BudgetItem.category (a free-text string column). Transactions
    reference categories by FK (category_id), which never held these flat
    names, so there is nothing to migrate there.
    """
    from core.database import BudgetItem

    FLAG = 'migrated_flat_category_names_v1'
    if _migration_done(session, FLAG):
        return

    # Old parent-level names → the modern child name a legacy budget line most
    # likely meant. Deliberately conservative; only unambiguous-enough cases.
    RENAME_MAP = {
        'Housing':        'Rent / Mortgage',
        'Streaming':      'Streaming Video',
        'Interest':       'Interest / Fees',
    }

    updated = 0
    for item in session.query(BudgetItem).all():
        if item.category in RENAME_MAP:
            item.category = RENAME_MAP[item.category]
            updated += 1

    _mark_migration_done(session, FLAG)
    if updated:
        print(f'Migration: updated {updated} budget item category names (one-time)')


_PERFORMANCE_INDEXES = [
    # Slice 2: indexes declared on the models for columns added to EXISTING tables, which
    # create_all does not create there. Neither is unique - content_hash is correlation
    # material, never identity, and lives on a new table where create_all handles it.
    ('ix_evidence_reading',      'evidence(reading_id)'),
    ('ix_prop_subject_artefact', 'propositions(subject_artefact_id)'),
    ('ix_prop_subject_obligation', 'propositions(subject_obligation_id)'),
    ('ix_prop_object_obligation',  'propositions(object_obligation_id)'),
    ('ix_prop_subject_payment',    'propositions(subject_payment_id)'),
    ('ix_prop_object_payment',     'propositions(object_payment_id)'),
    ('ix_prop_subject_proposition', 'propositions(subject_proposition_id)'),
    ('ix_prop_object_proposition',  'propositions(object_proposition_id)'),
    ('ix_prop_subject_expense',     'propositions(subject_expense_id)'),
    ('ix_prop_object_expense',      'propositions(object_expense_id)'),
    ('ix_prop_subject_plan',        'propositions(subject_plan_id)'),
    ('ix_prop_object_plan',         'propositions(object_plan_id)'),
    ('ix_txn_account_import', 'transactions(account_id, import_id)'),
    ('ix_txn_account_date',   'transactions(account_id, date)'),
    ('ix_txn_category',       'transactions(category_id)'),
    # Phase C: covers the idempotency check in generate_recurring_payment_drafts
    # (has a draft already been made for this recurring pattern + due date?).
    ('ix_dle_recurring',      'debt_ledger_entries(linked_recurring_payment_id)'),
]


class DatabaseProtectionError(RuntimeError):
    """A required database protection could not be installed. Start-up stops (Rob 2026-11-27: "Stop application startup
    if any required database protection cannot be installed. Display a clear error identifying the failed protection.
    Never continue with a partially protected database."). The message names the protection and the table; launch.py
    puts it first in startup_error.log and in its error dialog."""


def _protection_failed(name, table, reason):
    raise DatabaseProtectionError(
        f'Groundwork stopped before opening, to keep your health records safe: the protection "{name}" on "{table}" '
        f'could not be installed ({reason}). Nothing was opened or changed. Please send the startup_error.log file to '
        f'support@groundworkfinance.app.')


def _init_db_protected():
    """init_db, whose create_all installs a NEW table's protections through after_create. EOB build Stage 3: a protection
    that fails there stops start-up with the same named error as _install_kept_triggers (Rob 2026-12-02), not a bare
    database error."""
    from core.database import schema_guard_ddl
    try:
        init_db()
    except Exception as e:                            # noqa: BLE001 - re-raised, named when it is a protection
        text_ = str(e)
        for name, sql in schema_guard_ddl():
            if name in text_:
                _protection_failed(name, sql.split(' ON ')[1].split()[0], text_.splitlines()[0])
        raise


def _install_kept_triggers():
    """EOB_BUILD_DESIGN.md §9 (Rob 2026-11-27, decision 2): the BEFORE UPDATE / BEFORE DELETE triggers on every
    IMMUTABLE_HEALTH_TABLES table, for a database created before them (a new one gets them from init_db's after_create
    event). Idempotent (CREATE TRIGGER IF NOT EXISTS). It runs after _clock_local_v109, the one migration step that
    rewrites stored rows of every table: a database old enough to need that step gets it before these triggers exist.
    The triggers protect against application mistakes and ordinary access paths, not a person with the file and a
    SQLite tool (see core/database.py)."""
    from core.database import IMMUTABLE_HEALTH_TABLES, chain_ddl_for, kept_trigger_ddl
    with engine.begin() as conn:
        have = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'"))}
        for table in IMMUTABLE_HEALTH_TABLES:
            if table not in have:
                _protection_failed(f'gw_kept_{table}', table, 'the table is missing after the database was set up')
            for _name, sql in kept_trigger_ddl(table):
                try:
                    conn.execute(text(sql))
                except Exception as e:                # noqa: BLE001 - re-raised, named
                    _protection_failed(_name, table, str(e))
    # EOB build Stage 2: the correction-chain rules (C1-C3, core/database.py) of the plan's period events, the bill and
    # EOB statements and the EOB lines. A rule that can't be installed (for example a database already holding two
    # corrections of one record, which can't take the unique index) stops start-up, naming the rule: never a partially
    # protected database (Rob 2026-11-27).
    # EOB build Stage 3: the readings' corrections, the benefit periods and the check choices (CHAIN_TABLES).
    from core.database import HEALTH_CHAIN_TABLES
    for table in HEALTH_CHAIN_TABLES:
        if table not in have:
            continue
        for name, sql in chain_ddl_for(table):
            try:
                with engine.begin() as conn:
                    conn.execute(text(sql))
            except Exception as e:                    # noqa: BLE001 - re-raised, named
                _protection_failed(name, table, str(e))


class PlanTermsMigrationError(RuntimeError):
    """The §7A migration's audit record exists but the database doesn't reconcile with it. Start-up stops: nothing is
    skipped silently and nothing more is written (Rob 2026-11-27: "Idempotence must not hide an incomplete migration")."""


def _plan_terms_legacy_migration(_fail_after=None):
    """EOB build Stage 2, spec §7A (Rob 2026-11-27), H1 revision 2's G1 pattern: one transaction, a unique migration id,
    an audit record, reconcile or fail loudly.

    1. Each figure typed before Stage 2 (a term version's deductible, out-of-pocket maximum, or coinsurance if any) gets
       one provenance row, origin='migrated_legacy', source 'typed', with no confirming utterance and no supporting
       reading: no invented speaker, no invented date. Its recorded_at is the migration's moment, and the card says
       "carried over from before provenance was kept". The figures stay usable exactly as today.
    2. Plan dates: each plan's current dates are the baseline. No period event is written; the history reads that
       dates before the migration were not kept (core/health_plan.period_history, from the audit's max_plan_id).

    "Already done" is decided by the audit record (unique migration_id, so the database refuses a second one), never by
    finding migrated rows. When it exists the migration writes nothing and reconciles instead: every listed row exists
    with origin 'migrated_legacy' on a stored figure; no other migrated row exists; the counts match. A mismatch raises
    PlanTermsMigrationError. `_fail_after` (tests only) raises part-way, after that many rows, inside the transaction:
    the rollback leaves nothing, and the next start retries (the schema version is written only after a clean run).
    Plain SQL inside engine.begin(): one transaction, committed whole or not at all."""
    import json
    from datetime import datetime
    from core.database import PLAN_TERMS_MIGRATION_ID
    with engine.begin() as conn:
        audit = conn.execute(text('SELECT migration_id, plans_seen, versions_seen, figures_created, max_plan_id, '
                                  'max_version_id, provenance_ids FROM health_plan_legacy_migration '
                                  'WHERE migration_id = :m'), {'m': PLAN_TERMS_MIGRATION_ID}).first()
        versions = conn.execute(text('SELECT id, deductible, oop_max, coinsurance FROM health_plan_term_versions '
                                     'ORDER BY id')).fetchall()
        if audit is not None:
            _plan_terms_reconcile(conn, audit, json)
            return 0
        plans = conn.execute(text('SELECT id FROM health_plans ORDER BY id')).fetchall()
        now = datetime.now().isoformat(sep=' ', timespec='microseconds')
        made = []
        for vid, *figs in versions:
            for name, value in zip(('deductible', 'oop_max', 'coinsurance'), figs):
                if value is None:
                    continue                          # a blank is unknown and has no provenance
                r = conn.execute(text("INSERT INTO health_plan_figure_provenance (term_version_id, figure, source, "
                                      "origin, supporting_reading_id, confirming_utterance_id, recorded_at) VALUES "
                                      "(:v, :f, 'typed', 'migrated_legacy', NULL, NULL, :at)"),
                                 {'v': vid, 'f': name, 'at': now})
                made.append(r.lastrowid)
                if _fail_after is not None and len(made) >= _fail_after:
                    raise RuntimeError('injected failure part-way through the plan terms migration (a test)')
        conn.execute(text('INSERT INTO health_plan_legacy_migration (migration_id, ran_at, schema_version, plans_seen, '
                          'versions_seen, figures_created, max_plan_id, max_version_id, provenance_ids) VALUES '
                          '(:m, :at, :sv, :p, :v, :f, :mp, :mv, :ids)'),
                     {'m': PLAN_TERMS_MIGRATION_ID, 'at': now, 'sv': SCHEMA_VERSION, 'p': len(plans),
                      'v': len(versions), 'f': len(made), 'mp': max([p[0] for p in plans] or [0]),
                      'mv': max([v[0] for v in versions] or [0]), 'ids': json.dumps(made)})
    logger.info('Plan terms migration %s: %d plan(s), %d term version(s), %d figure(s) carried over',
                PLAN_TERMS_MIGRATION_ID, len(plans), len(versions), len(made))
    return len(made)


def _plan_terms_reconcile(conn, audit, json):
    """The audit record against the database. Raises PlanTermsMigrationError naming every problem; writes nothing."""
    _mid, plans_seen, versions_seen, figures_created, max_plan, max_version, ids_json = audit
    try:
        listed = [int(i) for i in json.loads(ids_json or '[]')]
    except (TypeError, ValueError):
        listed = None
    problems = []
    if listed is None:
        problems.append('the audit record\'s list of rows cannot be read')
        listed = []
    # The migration's scope is the term versions it saw (id <= max_version_id). A version made since copies an unchanged
    # carried-over figure forward with its own row pointing to the same evidence (spec §3A) - origin 'migrated_legacy'
    # still, with no utterance - and that is the app's row, not the migration's.
    migrated = {r[0]: r for r in conn.execute(text(
        "SELECT id, term_version_id, figure FROM health_plan_figure_provenance WHERE origin = 'migrated_legacy' "
        "AND term_version_id <= :mv"), {'mv': max_version})}
    copies = conn.execute(text(
        "SELECT COUNT(*) FROM health_plan_figure_provenance WHERE origin = 'migrated_legacy' AND term_version_id > :mv "
        "AND (confirming_utterance_id IS NOT NULL OR supporting_reading_id IS NOT NULL)"), {'mv': max_version}).scalar()
    stored = {}
    for vid, d, o, ci in conn.execute(text('SELECT id, deductible, oop_max, coinsurance FROM health_plan_term_versions '
                                           'WHERE id <= :mv'), {'mv': max_version}):
        for name, value in zip(('deductible', 'oop_max', 'coinsurance'), (d, o, ci)):
            if value is not None:
                stored[(vid, name)] = True
    missing = [i for i in listed if i not in migrated]
    stray = sorted(set(migrated) - set(listed))
    if missing:
        problems.append(f'listed rows missing: {missing}')
    if copies:
        problems.append(f'{copies} carried-over row(s) on a later version name a statement or a document')
    if stray:
        problems.append(f'migrated rows the audit record does not list: {stray}')
    pairs = [(migrated[i][1], migrated[i][2]) for i in listed if i in migrated]
    if sorted(pairs) != sorted(stored) or len(set(pairs)) != len(pairs):
        problems.append('the migrated rows do not match the figures stored before the migration, one each')
    if figures_created != len(listed):
        problems.append(f'figures created {figures_created}, rows listed {len(listed)}')
    n_versions = conn.execute(text('SELECT COUNT(*) FROM health_plan_term_versions WHERE id <= :mv'),
                              {'mv': max_version}).scalar()
    n_plans = conn.execute(text('SELECT COUNT(*) FROM health_plans WHERE id <= :mp'), {'mp': max_plan}).scalar()
    if n_versions != versions_seen:
        problems.append(f'term versions seen {versions_seen}, found {n_versions}')
    if n_plans != plans_seen:
        problems.append(f'plans seen {plans_seen}, found {n_plans}')
    if problems:
        raise PlanTermsMigrationError('The plan terms migration (' + _mid + ') does not reconcile with its audit record: '
                                      + '; '.join(problems) + '. Start-up stopped; nothing was written.')


def _ensure_indexes():
    with engine.connect() as conn:
        for name, spec in _PERFORMANCE_INDEXES:
            conn.execute(text(f'CREATE INDEX IF NOT EXISTS {name} ON {spec}'))
        conn.commit()


def _remove_cloud_ai(session):
    """CLOUD_AI_REMOVAL.md ruling 3: the one-time crossover for a user who had cloud AI.

    Cloud AI no longer exists, so its two traces go: the `ai_provider` setting (nothing reads it)
    and the stored Anthropic key - ONLY `ANTHROPIC_API_KEY`, only in Groundwork's own
    config.json (the EIA and SerpApi keys beside it stay exactly as they were). A key in the
    environment belongs to the user and is not touched; nothing reads it any more. A config.json
    Groundwork cannot parse is left alone rather than rewritten.

    What was done is recorded for the page's one-time notice - only when it affected this user:
    they had cloud selected, or a key was deleted. The notice itself decides local-or-off.
    Flagged, so it runs once.
    """
    import json
    import os
    from pathlib import Path
    from core.database import AppSetting, DATA_DIR

    flag = 'migration_cloud_ai_removed_20260927'
    if _migration_done(session, flag):
        return
    row = session.query(AppSetting).filter_by(key='ai_provider').first()
    was_cloud = bool(row and (row.value or '').strip().lower() == 'cloud')
    if row is not None:
        session.delete(row)

    key_removed = False
    cfg = Path(DATA_DIR) / 'config.json'
    if cfg.exists():
        try:
            data = json.loads(cfg.read_text(encoding='utf-8'))
        except (ValueError, OSError) as e:
            logger.warning('Cloud AI removal: config.json not readable, left untouched: %s', e)
            data = None
        if isinstance(data, dict) and 'ANTHROPIC_API_KEY' in data:
            del data['ANTHROPIC_API_KEY']
            tmp = cfg.with_name('config.json.tmp')
            tmp.write_text(json.dumps(data, indent=2), encoding='utf-8')
            os.replace(tmp, cfg)                  # all or nothing - never a half-written file
            key_removed = True

    if was_cloud or key_removed:
        notice = session.query(AppSetting).filter_by(key='cloud_ai_removed_notice').first()
        value = json.dumps({'was_cloud': was_cloud, 'key_removed': key_removed})
        if notice is None:
            session.add(AppSetting(key='cloud_ai_removed_notice', value=value))
        else:
            notice.value = value
    logger.info('Cloud AI removal: was_cloud=%s key_removed=%s', was_cloud, key_removed)
    _mark_migration_done(session, flag)


# Item 109 (LOCAL_CLOCK.md T3): every moment Groundwork stored in UTC, converted once to the same instant in the
# computer's own local time, with the daylight-saving offset of that moment. Two DateTime columns were never UTC.
_CLOCK_FLAG = 'clock_local_v109'
_CLOCK_NOT_UTC = {('bill_readings', 'read_at'),          # written in local time (server.py, the bill reading)
                  ('debt_accounts', 'paid_off_at')}      # a day typed on a form
_CLOCK_SETTING_KEYS = ('narration_last_at', 'yearly_step_answers', 'dashboard_tile_requests')
_CLOCK_FIELDS = ('at', 'saved', 'fetched_at')


def _utc_to_local(v):
    """A naive UTC datetime -> the same instant as a naive local one, by that moment's own offset."""
    from datetime import timezone
    return v.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def _utc_iso_to_local(s):
    """The same, for a stored ISO string; anything that isn't one comes back unchanged."""
    from datetime import datetime
    if not isinstance(s, str) or len(s) < 16 or s[4:5] != '-' or s[10:11] not in ('T', ' '):
        return s
    try:
        v = datetime.fromisoformat(s.rstrip('Z'))
    except ValueError:
        return s
    if v.tzinfo is not None:
        return s
    out = _utc_to_local(v)
    return out.isoformat(sep=s[10], timespec='microseconds' if '.' in s else 'seconds')


def _clock_local_settings(value):
    """A stored setting's UTC moments (the T3 keys: `at`, `saved`, `fetched_at`), converted; the rest unchanged."""
    if isinstance(value, str):
        return _utc_iso_to_local(value)
    if isinstance(value, list):
        return [_clock_local_settings(x) for x in value]
    if isinstance(value, dict):
        return {k: (_utc_iso_to_local(v) if k in _CLOCK_FIELDS else _clock_local_settings(v) if isinstance(v, (list, dict)) else v)
                for k, v in value.items()}
    return value


def _clock_local_v109(had_version):
    """T3, once. A database that never had a schema version is new: nothing in it was ever written in UTC, so the step
    is only marked done. Plain SQL on the columns the database has: this runs before an old database gains its new
    columns, and the conversion, the settings, the Historian line and the done-flag are one transaction - a failure
    leaves nothing converted, and nothing is ever converted twice. Returns how many values moved."""
    import json
    from datetime import datetime
    from core.database import Base
    from sqlalchemy import DateTime
    with engine.begin() as conn:
        if conn.execute(text('SELECT 1 FROM app_settings WHERE key = :k'), {'k': _CLOCK_FLAG}).first():
            return 0
        moved = 0
        if had_version:
            for table in Base.metadata.sorted_tables:
                cols = [c.name for c in table.columns
                        if isinstance(c.type, DateTime) and (table.name, c.name) not in _CLOCK_NOT_UTC]
                have = {r[1] for r in conn.execute(text(f'PRAGMA table_info("{table.name}")'))}
                for col in [c for c in cols if c in have]:
                    rows = conn.execute(text(f'SELECT rowid, "{col}" FROM "{table.name}" WHERE "{col}" IS NOT NULL')).fetchall()
                    for rowid, val in rows:
                        try:
                            v = val if isinstance(val, datetime) else datetime.fromisoformat(str(val))
                        except ValueError:
                            continue
                        conn.execute(text(f'UPDATE "{table.name}" SET "{col}" = :v WHERE rowid = :r'),
                                     {'v': _utc_to_local(v).isoformat(sep=' ', timespec='microseconds'), 'r': rowid})
                        moved += 1
            for k, val in conn.execute(text('SELECT key, value FROM app_settings')).fetchall():
                k = k or ''
                if k == 'corrections_kept_since':
                    new = _utc_iso_to_local(val)
                elif k in _CLOCK_SETTING_KEYS or k.startswith('bank_recipe:') or '"fetched_at"' in (val or ''):
                    try:
                        new = json.dumps(_clock_local_settings(json.loads(val)))
                    except (TypeError, ValueError):
                        continue
                else:
                    continue
                if new != val:
                    conn.execute(text('UPDATE app_settings SET value = :v WHERE key = :k'), {'v': new, 'k': k})
                    moved += 1
            conn.execute(text('INSERT INTO historian_entries (event_category, context_json, created_at) VALUES '
                              "('clock_local', :c, :t)"),
                         {'c': json.dumps({'moved': moved, 'offset_now_minutes': int(
                             datetime.now().astimezone().utcoffset().total_seconds() // 60)}),
                          't': datetime.now().isoformat(sep=' ', timespec='microseconds')})
        conn.execute(text('INSERT INTO app_settings (key, value) VALUES (:k, :v)'), {'k': _CLOCK_FLAG, 'v': '1'})
    if moved:
        logger.info('Item 109: %d stored UTC moments now in local time', moved)
    return moved


def _corrections_kept_since():
    """Item 93 B6: from when every correction is kept. A line imported before this may have been edited with no
    history, so its earliest kept version is only called the bank's when the line came in after this moment."""
    from datetime import datetime
    from core.database import AppSetting, db_session
    with db_session() as session:
        if not session.query(AppSetting).filter_by(key='corrections_kept_since').first():
            session.add(AppSetting(key='corrections_kept_since', value=datetime.now().isoformat(timespec='seconds')))
            session.commit()


def run_migration_if_needed():
    # Schema version gate — skip everything when this DB is already current.
    if _stored_schema_version() == SCHEMA_VERSION:
        logger.info('Schema already at %s — migration skipped', SCHEMA_VERSION)
        return

    had_version = _stored_schema_version() is not None
    _init_db_protected()
    _clock_local_v109(had_version)          # item 109: first, before anything else this run writes a local time
    _add_missing_columns('transactions',         _NEW_TRANSACTION_COLUMNS)
    _add_missing_columns('debt_accounts',        _NEW_DEBT_COLUMNS)
    _add_missing_columns('accounts',             _NEW_ACCOUNT_COLUMNS)
    _add_missing_columns('categories',           _NEW_CATEGORY_COLUMNS)
    _add_missing_columns('debt_balance_history', _NEW_DEBT_HISTORY_COLUMNS)
    _add_missing_columns('debt_ledger_entries',  _NEW_DEBT_LEDGER_COLUMNS)
    _add_missing_columns('byb_items',            _NEW_BYB_COLUMNS)
    _add_missing_columns('historian_entries',    _NEW_HISTORIAN_COLUMNS)
    _add_missing_columns('expense_funding_allocations', _NEW_FUNDING_ALLOCATION_COLUMNS)
    _add_missing_columns('health_plan_term_versions', _NEW_PLAN_TERM_COLUMNS)
    _add_missing_columns('health_plan_readings', _NEW_PLAN_READING_COLUMNS)
    _add_missing_columns('evidence',             _NEW_EVIDENCE_COLUMNS)
    _add_missing_columns('propositions',         _NEW_PROPOSITION_COLUMNS)
    _add_missing_columns('parties',              _NEW_PARTY_COLUMNS)
    _add_missing_columns('medical_bill_statements', _NEW_MEDICAL_STATEMENT_COLUMNS)
    _add_missing_columns('eob_lines',            _NEW_EOB_LINE_COLUMNS)
    _install_kept_triggers()                # EOB build Stage 1: after the clock step and the new column
    _plan_terms_legacy_migration()          # EOB build Stage 2, §7A: after the new tables and their triggers
    _drop_reserve_contributions()
    _fuel_names_v84()
    _corrections_kept_since()
    _ensure_indexes()

    # Audit note (d20 deferred → d21): debt_balance_history used to be defined
    # twice — as a model in core/database.py AND as a raw CREATE here. Two
    # schema sources that could silently drift. The model is now the single
    # source of truth (init_db/create_all above creates it on fresh DBs;
    # existing DBs already have it). The raw CREATE was removed; the check
    # below makes a regression loud instead of silent.
    with engine.connect() as conn:
        _dbh = conn.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='debt_balance_history'"
        )).fetchone()
        if not _dbh:
            logger.error('debt_balance_history missing after init_db — '
                         'core/database.py model absent? Balance history will not record.')
        conn.execute(text('''
            CREATE TABLE IF NOT EXISTS sinking_funds (
                id                     INTEGER PRIMARY KEY,
                name                   VARCHAR(120) NOT NULL,
                target_amount          FLOAT DEFAULT 0,
                current_amount         FLOAT DEFAULT 0,
                deadline               VARCHAR(10),
                monthly_contribution   FLOAT DEFAULT 0,
                note                   TEXT DEFAULT '',
                is_active              BOOLEAN DEFAULT 1,
                last_contributed_month VARCHAR(7) DEFAULT '',
                created_at             DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        '''))
        conn.commit()
    # After the raw CREATE above, so a database that only just got sinking_funds gets the column too.
    _add_missing_columns('sinking_funds',        _NEW_SINKING_FUND_COLUMNS)
    _add_missing_columns('trips',                _NEW_TRIP_COLUMNS)

    from core.database import db_session as _sess
    _seed_ok = False
    with _sess() as session:
        try:
            _seed_child_categories(session)
            _migrate_old_category_names(session)
            _backfill_party_anchors(session)
            _carry_over_household_facts(session)
            _companion_account_types_v1(session)
            for name, ctype, color in [
                ('Interest / Fees', 'expense', '#dc2626'),
                ('Other', 'expense', '#6b7280'),
                ('Transfer', 'transfer', '#94a3b8'),
            ]:
                from core.database import Category
                if not session.query(Category).filter_by(name=name).first():
                    session.add(Category(name=name, type=ctype, color=color,
                                        is_system=True, sort_order=99))
            # Inside the same try: if the crossover fails it is retried next
            # boot, because the version below is recorded only after a clean run.
            _remove_cloud_ai(session)
            session.commit()
            _seed_ok = True
        except Exception as e:
            # pywebview has no console — print() here is invisible in the
            # bundled app. Log to the file the smoke test verifies so a broken
            # migration is loud, not silent.
            logger.error('Migration failed during category seed/rename: %s', e, exc_info=True)
            session.rollback()

    # Record the version ONLY after a fully clean run. A seed failure above
    # leaves the version unrecorded so the whole migration retries next boot.
    if _seed_ok:
        try:
            from core.database import AppSetting
            with _sess() as session:
                row = session.query(AppSetting).filter_by(key='schema_version').first()
                if row:
                    row.value = SCHEMA_VERSION
                else:
                    session.add(AppSetting(key='schema_version', value=SCHEMA_VERSION))
                session.commit()
            logger.info('Schema migrated to %s', SCHEMA_VERSION)
        except Exception as e:
            logger.error('Could not record schema_version: %s', e, exc_info=True)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    run_migration_if_needed()
    print('Migration complete.')
