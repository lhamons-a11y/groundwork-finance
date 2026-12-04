"""
bank_importer.py — Multi-format import (CSV / QFX / OFX / QIF / TXT) for Groundwork.

Detects file format from contents (OFX SGML header, QIF !Type marker,
or CSV row shape) and normalizes every row into Groundwork's transaction
record format:

    {
        'date':         'YYYY-MM-DD',
        'description':  str,
        'amount':       float (always positive),
        'type':         'debit' | 'credit',
        'category':     str (one of GROUNDWORK_CATEGORIES),
        'raw_category': str,   # original bank category, '' if none
        'cleared':      bool,
    }

Mirrors `clientAutoCategory()` in app.js so server- and client-side
fallback categorization stay in sync.
"""

import csv
import html
import io
import re
from datetime import datetime


GROUNDWORK_CATEGORIES = [
    # Core
    'Food', 'Groceries', 'Coffee Shops', 'Restaurants', 'Fast Food / Takeout',
    'Transportation', 'Gasoline / Diesel', 'EV Charging', 'Car Maintenance',
    'Rent / Mortgage', 'Home Maintenance',
    'Utilities', 'Phone / Cell',
    'Clothing', 'Shopping', 'Personal',
    'Entertainment', 'Streaming Video', 'Subscriptions', 'Hobbies',
    'Healthcare', 'Pet Food / Supplies',
    'Insurance',
    'Income', 'Income',
    'Debt', 'Transfer',
    'Charitable Donations', 'Haircut / Salon', 'Vacation / Travel', 'Education',
    'Transfer', 'Interest / Fees', 'Property Taxes',
    'Other',
]


# ── MCC-based categorization ────────────────────────────────────────────────
# A 4-digit merchant category code from a card-swipe is a definitive signal,
# far more reliable than keyword matching against unfamiliar merchant names.
# This table was rebuilt against a real-world 952-transaction QFX export,
# which had 45 distinct MCCs across real usage. Mappings are calibrated
# to what merchants actually fall under each code in his data, not generic
# theory. For codes not in real data, we extend with reasonable defaults
# from the ISO 18245 standard.
MCC_CATEGORY_MAP = {
    # Item 55 (CARD_CODES.md, Rob 2026-10-09): THE card-code table - CLIENT_MCC_CATEGORY_MAP in app.js is written
    # from it and s167 fails if they differ (C1). Every code names a leaf (C2); a code covering more than one thing,
    # or one with no leaf, names 'Other' (C3) - and then the words decide (C4, auto_category).
    # ── Food (sit-down, fast-food, bars, bakeries) ──
    '5812': 'Restaurants',     # Eating places (Beer Barrel, Kewpee, Buffalo Wild Wings)
    '5813': 'Restaurants',     # Drinking places / bars
    '5814': 'Fast Food / Takeout',       # Fast food (Tropical Smoothie, Starbucks, Wingstop)
    '5499': 'Groceries',      # Misc food stores (West Baden in his data)

    # ── Groceries ──
    '5411': 'Groceries',      # Grocery stores (Chief Supermarket, Meijer, Aldi)
    '5422': 'Groceries',      # Meat markets
    '5441': 'Groceries',      # Candy/nut/confectionery
    '5451': 'Groceries',      # Dairy products
    '5462': 'Groceries',      # Bakeries

    # ── Transportation: split between Gasoline / Diesel, Car Maintenance, Transportation
    # (item 52: 'Gasoline / Diesel' is the Transportation leaf; bare 'Gas' is the natural-gas utility)
    '5541': 'Gasoline / Diesel',     # Service stations w/ pumps (Clark Gas, BP, Marathon)
    '5542': 'Gasoline / Diesel',     # Automated fuel dispensers
    '5552': 'EV Charging',       # Electric vehicle charging (NAYAX EV in his data) - item 84: was counted as fuel
    '5172': 'Gasoline / Diesel',     # Petroleum and petroleum products
    '7542': 'Car Maintenance',    # Car washes (Whitewater Car Wash)
    '7538': 'Car Maintenance',    # Auto service shops
    '5511': 'Car Maintenance',    # Car/truck dealers
    '5531': 'Car Maintenance',    # Auto/home supply stores
    '5532': 'Car Maintenance',    # Automotive tire stores
    '5533': 'Car Maintenance',    # Automotive parts
    '4111': 'Rideshare / Transit', # Commuter transport
    '4121': 'Rideshare / Transit', # Taxicabs / rideshare
    '4131': 'Rideshare / Transit', # Bus lines
    '4789': 'Rideshare / Transit', # Transportation services - misc
    '7523': 'Parking / Tolls', # Parking lots

    # ── Housing & home services ──
    # Item 85 (2026-10-13): home stores were filed as Rent / Mortgage and general merchandise as Clothing - every
    # Lowe's purchase read as a housing payment. Fixed under item 55's C2 / C3 (CARD_CODES_HOME.md).
    '5200': 'Home Improvement',        # Home supply warehouses (Lowe's, Menards)
    '5211': 'Home Improvement',        # Lumber/building materials
    '5231': 'Home Maintenance',   # Glass/paint/wallpaper (Sherwin-Williams)
    '5251': 'Home Maintenance',        # Hardware stores
    '5712': 'Furniture / Decor',        # Furniture/home furnishings
    '5713': 'Home Improvement',        # Floor covering / carpets (Masland Carpets)
    '5722': 'Home Improvement',        # Household appliances
    '1520': 'Home Maintenance',   # General contractors
    '1711': 'Home Maintenance',   # Plumbing/heating/AC

    # ── Utilities, telecom, streaming
    '4814': 'Phone / Cell',          # Telecom services (cell, long distance)
    '4815': 'Phone / Cell',
    '4812': 'Phone / Cell',          # Telecom equipment
    '4816': 'Other',   # Computer network/info services
    '4899': 'Streaming Video',      # Cable/satellite/streaming (Spectrum, Disney+, Netflix)
    '4900': 'Other',      # Electric/gas/water/sanitary (City of Millbrook)
    '4901': 'Other',

    # ── Healthcare & pets
    '0742': 'Pet Food / Supplies',            # Veterinary services (Heidt Vet, Metz Petz)
    '0743': 'Pet Food / Supplies',
    '5995': 'Pet Food / Supplies',            # Pet shops/food/supplies (Petco, Chewy)
    '5912': 'Prescriptions',     # Drug stores / pharmacies (Walgreens)
    '5122': 'Prescriptions',     # Drug proprietary
    '8011': 'Doctor / Co-pays',     # Doctors / physicians
    '8021': 'Dental',
    '8031': 'Doctor / Co-pays',
    '8041': 'Doctor / Co-pays',
    '8042': 'Vision',
    '8043': 'Charitable Donations',        # Opticians/eyewear — but real data has Goodwill here so leaning Charity
    '8050': 'Doctor / Co-pays',
    '8062': 'Doctor / Co-pays',     # Hospitals
    '8071': 'Doctor / Co-pays',     # Medical labs
    '8099': 'Doctor / Co-pays',
    '5047': 'Doctor / Co-pays',     # Medical equipment

    # ── Insurance
    '5960': 'Other',      # Direct marketing insurance (Nationwide Pet Insurance)
    '6300': 'Other',      # Insurance sales/underwriting
    '6381': 'Other',

    # ── Shopping (specific stores)
    '5311': 'Other',       # Department stores (JCPenney)
    '5310': 'Other',       # Discount stores (TJ Maxx)
    '5300': 'Groceries',      # Wholesale clubs (Sam's Club — primarily groceries here)
    '5331': 'Other',       # Variety stores (Dollar Tree, Dollar General)
    '5399': 'Other',       # Misc general merch
    '5621': 'Clothing',       # Women's ready-to-wear (Francesca's)
    '5651': 'Clothing',       # Family clothing
    '5661': 'Clothing',       # Shoe stores
    '5691': 'Clothing',
    '5732': 'Other',       # Electronics
    '5734': 'Software / Apps',   # Computer software stores (Anthropic — software subscription)
    '5942': 'Other',  # item 85: Amazon's historical code - it covers everything Amazon sells (C3), so the words decide       # Book stores (Amazon historical MCC)
    '5970': 'Hobbies',          # Artist supplies (Cricut, Michaels)
    '5945': 'Hobbies',          # Hobby/toy/game shops (Hobby Lobby, Build-A-Bear)
    '5947': 'Gifts',       # Gift shops
    '5968': 'Other Subscriptions',   # Direct marketing — subscription merchants
    '5969': 'Other',
    '5818': 'Software / Apps',   # Digital goods (Apple subscriptions)
    '5999': 'Other',       # Misc specialty retail (Harbor Freight)
    '5932': 'Other',       # Antique shops (Indian Lake Outfitters in his data)
    '5921': 'Other',       # Package stores - liquor

    # ── Personal services
    '7230': 'Haircut / Salon',         # Barber/beauty shops (What a Tease)
    '7297': 'Haircut / Salon',         # Massage parlors
    '7298': 'Haircut / Salon',         # Health/beauty spas
    '7261': 'Other',          # Funeral services
    '7311': 'Other',
    '7372': 'Software / Apps',   # Computer services
    '5977': 'Haircut / Salon',         # Cosmetic stores

    # ── Recreation
    '7832': 'Activities / Events',  # Movie theaters
    '7841': 'Streaming Video',      # Video tape rental
    '7922': 'Activities / Events',  # Theatrical producers
    '7929': 'Activities / Events',
    '7991': 'Activities / Events',
    '7993': 'Activities / Events',
    '7994': 'Activities / Events',  # Video game arcades
    '7996': 'Activities / Events',  # Amusement parks
    '7997': 'Gym / Fitness',  # Country clubs / fitness clubs
    '7999': 'Vacation / Travel',         # Recreation services - travel

    # ── Charity / public
    '8398': 'Charitable Donations',        # Charitable orgs (GoFundMe)
    '8661': 'Charitable Donations',        # Religious orgs
    '9211': 'Interest / Fees',           # Court costs
    '9222': 'Interest / Fees',           # Fines
    '9223': 'Interest / Fees',
    '9311': 'Other',          # Tax payments
    '9399': 'Interest / Fees',           # Govt services (BMV in his data — DMV fees)

    # ── Education
    '8211': 'School / Tuition',      # Elementary/secondary schools
    '8220': 'Tuition / Courses',      # Colleges/universities
    '8241': 'Tuition / Courses',
    '8244': 'Tuition / Courses',
    '8249': 'Tuition / Courses',
    '8299': 'Tuition / Courses',
    '8351': 'Childcare / Daycare',      # Child care services

    # ── Childcare

    # ── Financial
    '6010': 'Transfer',       # Manual cash disbursement
    '6011': 'Transfer',       # ATM cash advance
    '6012': 'Debt',           # Financial institutions — merchant svcs (Synchrony, credit-card payments)
    '6051': 'Transfer',       # Quasi-cash
    '6211': 'Transfer',        # Securities/brokers
    '4829': 'Transfer',       # Wire transfer / money orders (Apple Cash, Cash App, Venmo)
    '6536': 'Transfer',       # Money transfer

    # ── Misc
    '8931': 'Interest / Fees',           # Accounting/tax (TaxSlayer)
    '8999': 'Other',   # Professional services - Experian credit
    '8911': 'Other',          # Architectural/engineering
}


# ── Auto-categorization keyword patterns ───────────────────────────────────
# Used when no MCC is present (mostly ACH transfers, check transactions,
# and Quicken-style descriptions without card-network metadata). Patterns
# are scanned in list order — FIRST MATCH WINS — so SPECIFIC patterns must
# come BEFORE GENERIC ones. Streaming before Subscription, Pet before
# Healthcare, Groceries before Food, etc.
#
# Rebuilt against the canonical merchant dictionary in _MERCHANT_MAP
# so every merchant we already know about lands in the right category.
# Keep in sync with clientAutoCategory() in app.js.

_CATEGORY_PATTERNS = [
    # Item 54 (MATCHER_ONE_ANSWER.md, Rob 2026-10-09): this table is THE rule set. clientAutoCategory() in app.js
    # carries the same rules - same words, same leaf, same order - and s166 fails if they differ (M1). Every rule
    # names a leaf, never a parent (M2); words that name more than one service name 'Other', so the row waits for
    # the user rather than a guess the estimates would trust.

    # ── INTEREST CHARGES - before Debt, so a card's interest and its payment stay apart (M3: from the page's copy)
    ('Interest / Fees', r'\binterest charge\b|\binterest charged\b|\bfinance charge\b|\bperiodic rate\b|'
                        r'\bpurchase interest\b|\bcash advance interest\b|\bbalance transfer interest\b|'
                        r'\bint chg\b|\bfinance chg\b'),
    # Recommendation 1 (2026-11-12): interest or dividends paid TO the person - right after the charges above (so
    # "INTEREST CHARGED ON PURCHASES" stays a fee) and before Debt, which knows a savings bank's name ("CAPITAL ONE 360
    # INTEREST PAID"), and the brokerage Transfer rule ("SCHWAB DIVIDEND"). These are a deposit's words, never a charge's.
    # QA 2026-11-13 X1: a loan's own statement line ("AUTO LOAN - INTEREST PAYMENT", "MTG INTEREST PAID", "CAR LOAN INT
    # PD") is the interest part of a payment, never money earned - a lookahead over the whole line, not just the word before.
    ('Interest & Dividends', r'^(?!.*\b(mortgage|mtg|loan|heloc|home\s*equity|auto|card)\b).*(\binterest (paid|payment|earned)\b|\bint pd\b)|\bdividends?\b|\bdiv reinvest\b'),

    # ── DEBT first (biggest single fix from baseline analysis)
    # Credit cards, auto loans, student loans, financial holding companies.
    # These come in as ACH/check rows with no MCC, so keyword is the only signal.
    ('Debt', r'\bcapital one\b|\bapple\s*card\b|\bchase credit\b|\bbarclay|'
             r'\bcomenity\b|\bonemain\b|\bsynchrony\b|\bsyncb\b|'
             r'\bford motor (cr|credit)\b|\bstellantis\b|\bdept(\.|\s)+education\b|'
             r'\bdoe payment\b|\bsallie mae\b|\bnavient\b|\bnelnet\b|'
             r'\bdiscover\b.*(payment|card)|'
             r'\bcredit card payment\b|\bcard payment.*thank you\b|'
             r'\bthank you.*payment\b|\bminimum payment\b|\bcc payment\b|\bpayment received\W{0,3}thank you\b|\bautopay payment received\b|\bcard autopay\b|\bciti autopay\b|\bvisa payment\b|'
             # QA 2026-11-11 A1: Chase's card side says "AUTOMATIC PAYMENT - THANK YOU" / "PAYMENT THANK YOU-MOBILE"
             r'\bpayment\s*-?\s*thank you\b'),

    # ── INCOME (specific employers + standard payroll markers)
    # Must come BEFORE the Transfer block below: Transfer's generic
    # \bdeposit\b would otherwise match every real paycheck description
    # first (nearly all contain the word "deposit"), making these more
    # specific payroll patterns unreachable and silently miscategorizing
    # every direct-deposit paycheck as Transfer instead of Income.
    ('Paycheck / Salary', r'\bpayroll\b|'
               r'\bdirect dep(osit)?\b|\bdir dep\b|\bsalary\b|\bach credit.*deposit\b'),
    # QA 2026-11-12: Social Security ("SSA TREAS 310 XXSOC SEC"), a pension or an annuity - a retiree's income came in
    # as Other and was read as refunds: income $0 and spending below zero for the year
    # QA 2026-11-12: a gig platform's payout ("UBER USA 6787 EDI PYMNTS", "DOORDASH INC DASHER PAY") is the driver's
    # income - it was filed Rideshare / Fast Food by its name and read as refunds: a year's 1099 pay missing from the
    # tax packet. A ride or a meal ("UBER *TRIP", "DOORDASH*THAI SPICE") stays spending.
    ('Side Income', r'\b(uber|lyft|doordash|grubhub|instacart|shipt|spark driver|amazon flex)\b.{0,30}\b(edi|pymnts?|payouts?|earnings|dasher|driver|deposit|instant pay)\b'),
    # Recommendation 2 (2026-11-12): money taken out of an IRA / 401(k), an RMD - before the brokerage rule below, which
    # filed every Fidelity / Vanguard / Schwab line as Transfer. Only a withdrawal's words: money paid INTO a brokerage
    # ("FIDELITY IRA CONTRIBUTION") still reaches that rule. With the IRA tracked here, money_kind pairs the two sides.
    ('Retirement Income', r'\bssa\s*treas\s*310\b|soc(ial)?\s*sec\b|\bpension\b|\bannuity\b|\bret(irement)?\s*sys(tem)?\b|\brailroad retirement\b|'
                          r'\b(ira|401\s*\(?k\)?|403\s*\(?b\)?) dist(r|rib|ribution)?\b|\brmd\b|\brequired minimum distribution\b'),
    # M5: the tree has no tax leaf - a tax refund waits in Other for the user
    ('Other', r'\birs\s*treas\s*310\b|\btax refund\b'),

    # ── TRANSFER (own accounts, peer-to-peer, ATM, checks, bank-to-bank)
    # Moved up: needs to come before generic fallbacks since these are
    # signals of money MOVING, not category-meaningful spending.
    ('Transfer', r'\btransfer (to|from)\b|\bach transfer\b|'
                 r'\binternal transfer\b|\bonline transfer\b|'
                 # item 119 slice 2 (2026-11-18): the bank's short form - "WEB XFER 0042" was filed Other, so the move
                 # was never paired (X11) and counted as spending
                 r'\b(web|online|internal|mobile|ach)\s+xfer\b|\bxfer (to|from)\b|\btrnsfr\b|'
                 r'\bvenmo\b|\bcash app\b|\bzelle\b|\bpaypal\s+(transfer|p2p)\b|'
                 # item 85: not bare "withdrawal" - Rob's bank starts EVERY debit with it, so purchases were read as
                 # transfers (out of spending) whenever their card code did not decide
                 r'\batm\s+(eft|withdraw)\b|\bat atm\b|\beft withdrawal\b|\batm withdrawal\b|'
                 r'\bdraft\s+\d|\bcheck received\b|\bdeposit\b|'
                 r''
                 r'\btransactor:\b'),

    # ── REFUND: item 111 X5 (TRANSFERS.md) - no longer filed under Transfer. A refund is filed by its merchant like
    # the purchase it reverses, and core/money_kind.py nets it against that purchase's category.

    # ── TRANSFER (between own accounts)
    ('Transfer', r'\btransfer (to|from)\b|\bach transfer\b|'
                 r'\binternal transfer\b|\bonline transfer\b'),

    # ── SAVINGS (specific brokerage/retirement)
    ('Transfer', r'\btransfer.{0,10}sav\b|\bsavings (account|deposit)\b|'
                r'\bfidelity\b|\bvanguard\b|\bschwab\b|\b401\s*k\b|'
                r'\broth ira\b|\bbrokerage\b'),

    # ── STREAMING (must come before Subscription — Netflix could match either)
    ('Streaming Video', r'\bnetflix\b|\bhulu\b|\bdisney(plus|\+)?\b|\bspotify\b|'
                  r'\bapple music\b|\bhbo (max)?\b|\bparamount\b|'
                  r'\bpeacock\b|\byoutube (premium|tv)\b|\bsling tv\b|\bstarz\b'),

    # ── SUBSCRIPTION (software, news, services with recurring fee)
    ('Software / Apps', r'\banthropic\b|\bopenai\b|\bclaude\.ai\b|\bchatgpt\b|'
                     r'\bapple\.com\/bill\b|\bgoogle storage\b|\bicloud\b|'
                     r'\bdropbox\b|\bmicrosoft\b.*(365|subscription)|'
                     r'\badobe\b|\brocket money\b|\bexperian\b|\bcredit karma\b'),
    ('Other Subscriptions', r'\bnyt(imes)?\b|\bwashington post\b|\bsubscription\b'),

    # ── PHONE (split out from Utilities)
    ('Phone / Cell', r'\bat\s*&?\s*t\b|\battinternet\b|\battpayment\b|'
              r'\bverizon\b|\bt-?mobile\b|\bsprint\b|\bmint mobile\b|'
              r'\bus cellular\b|\bcricket wireless\b|\bvisible\b'),

    # ── UTILITIES (electric, gas, water, trash — NOT phone, NOT cable)
    # Item 56 U4 (MUNICIPAL_UTILITIES.md): one bill from a city, village or town for several services. The word
    # 'utilit' is required, so a city parking ticket or court fee is not filed here.
    ('Municipal Utilities', r'\b(city|village|town|township|borough)\b[a-z .\-]{0,40}?\butilit|'
                            r'\bmunicipal utilit|\bpublic utilit'),
    ('Natural Gas', r'\benbridge\b|\bdominion (energy )?gas\b|\bcolumbia gas\b|\bgas (company|utility)\b'),   # item 84: was 'Gas'
    ('Electric', r'\baep\b|\bohio edison\b|\bdominion power\b|\bsce\b|\bsouthern california edison\b|'
                 r'\belectric (bill|company)\b'),
    ('Water / Sewer', r'\bwater (dept|utility|bill)\b|\bsewer\b|\bsewage\b'),
    ('Trash', r'\btrash (service|pickup)\b'),
    # Gas AND electric from one company, or a bill that doesn't say which: no guess
    ('Other', r'\bduke energy\b|\bdominion energy\b|\bnational grid\b|\bpge\b|\butility (bill|payment)\b'),

    # ── INSURANCE (must come before Pet, Nationwide Pet Insurance is in Pet)
    # Order: most specific first
    ('Pet Food / Supplies', r'\bnationwide\s+pet\b|\bpetco\b|\bchewy\b|'
            r'\bbanfield\b|\bvet (clinic|hospital|services)\b|\bveterinary\b|'
            r'\bpetsmart\b|\bpet supplies\b|\bflying fur pets\b'),

    # QA 2026-11-12: a carrier's line that says it is for the home is the home's (it went to Auto Insurance)
    ("Homeowner's Insurance", r'\bhomeowners?\b(?!\W*s?\W*(assn|assoc|association|dues|hoa)\b)|\bhome ins(urance)?\b|\bdwelling\b'),
    # Carriers: Auto Insurance, the most common recurring charge from them - a user re-files home or life
    ('Auto Insurance', r'\bgeico\b|\bprogressive\b|\bstate farm\b|\ballstate\b|'
                  r'\bnationwide\b|\bliberty mutual\b|\busaa\b|\bfarmers\b'),
    ('Other', r'\binsurance\b'),

    # ── EV CHARGING (item 84, Rob 2026-10-13: "we do not have a Charging Station category"): public charging,
    # before fuel - kilowatt-hours are not gallons. Charging at home is part of the electricity bill.
    ('EV Charging', r"\bchargepoint\b|\belectrify america\b|\bsupercharg|\btesla (supercharger|charging)\b|\bevgo\b|\bblink charg|\bnayax ev\b|\bev ?charg|\bcharging station\b|\bvolta charg|\bflo charg"),

    # ── GAS / FUEL (must come before Transportation). Item 52: 'Gasoline / Diesel' is the
    # Transportation leaf; bare 'Gas' is the natural-gas UTILITY leaf, where fuel used to land.
    # Item 53 (FUEL_NAMES.md): the station names. G6 - this is the same text as the fuel test in
    # clientAutoCategory() in app.js; s165 fails if they differ. A name that is also a word or another
    # business (Pilot, Holiday, Gulf, Marathon ...) counts only with a store number or a station word.
    ('Gasoline / Diesel', (
        r"\bclark (gas|oil|station)?\b|"
        r"\bbp(\s|#|\d)|"
        r"\bexxon|"
        r"\bmobil\b|"
        r"\bshell\b|"
        r"\bspeedway\b|"
        r"\bcircle k\b|"
        r"\bsunoco\b|"
        r"\bchevron\b|"
        r"\b76\s+(gas|fuel)\b|"
        r"\bbuc.ee|"
        r"\bsheetz\b|"
        r"\bwawa\b|"
        r"\bphillips 66\b|"
        r"\bconoco\b|"
        r"\bcitgo\b|"
        r"\bvalero\b|"
        r"\bquik ?trip\b|"
        r"\bracetrac\b|"
        r"\bkwik trip\b|"
        r"\bmurphy (usa|express)\b|"
        r"\bthorntons\b|"
        r"\bta travel\b|"
        r"\bget ?go\b|"
        r"\bspeedy q\b|"
        r"\bcumberland farms\b|"
        r"\bflying j\b|"
        r"\bmarathon(\s+petro|\s*#|\s+\d)|"
        r"\bpilot(\s*#|\s+\d|\s+travel)|"
        r"\blove\x27?s(\s*#|\s+\d|\s+travel|\s+country)|"
        r"\bholiday(\s+stations?|\s+oil|\s*#|\s+\d)|"
        r"\bgulf(\s+oil|\s*#|\s+\d)|"
        r"\barco(\s*#|\s+\d)|"
        r"\bqt(\s*#|\s+\d)|"
        r"\bcasey\x27?s(\s+gen|\s*#|\s+\d)|"
        r"\bsinclair(\s+oil|\s*#|\s+\d)|"
        r"\b(costco|sam\x27?s(\s+club)?)\s+(gas|fuel)\b|"
        r"\bmeijer express\b|"
        r"\bfuel|"
        r"\bgas station\b"
    )),

    # ── AUTO SERVICE
    ('Car Maintenance', r'\bjiffy lube\b|'
                    r'\bvalvoline\b|\bmidas\b|\bfirestone\b|\bpep boys\b|'
                    r'\bmechanic\b|\bauto (service|repair|parts)\b|\boil change\b|'
                    r'\bcar wash\b|\btire (shop|store|center)\b'),

    # ── TRANSPORTATION (rideshare, parking, transit — NOT gas)
    ('Rideshare / Transit', r'\buber\b(?![\s*]*eats)|\blyft\b|'
                       r'\bmetro (transit|card)\b|\bbus pass\b|'
                       r'\bbart\b|\bmta\b|\bamtrak\b|\bgreyhound\b'),
    ('Parking / Tolls', r'\bparking\b|\btoll\b'),

    # ── HOUSING
    ('Rent / Mortgage', r'\bmortgage\b|\brent (payment|check)\b|\blandlord\b|\bhoa fees?\b|'
                r'\bapts\b|\bapartments?\b|\bproperty (mgmt|management)\b'),     # QA 2026-11-12: "OAKWOOD APTS" 
    # QA 2026-11-12: a property tax bill has its own leaf (a paid-off home's tax read as Rent / Mortgage)
    ('Property Taxes', r'\bproperty tax\b|\breal estate tax\b'),
    # QA 2026-11-11 A3: the home stores are not housing - they were filed Rent / Mortgage (their card code, 5200,
    # already says Home Improvement)
    ('Home Improvement', r'\bhome depot\b|\blowe.?s\b|\bmenards|\bmnrd\b'),

    # ── HOME SERVICES
    ('Home Maintenance', r'\bsherwin.?williams\b|\bbenjamin moore\b|'
                     r'\broto.rooter\b|\bplumb(er|ing)\b|\bhvac\b|\belectrician\b|'
                     r'\blawn (care|service|mow)\b|\bpest control\b|\borkin\b|'
                     r'\bterminix\b|\bcontractor\b|\bcleaning service\b'),

    # ── GROCERIES (specific big-box groceries — must come before Food)
    ('Groceries', r'\bwalmart\b|\bwal-?mart\b|\bwm supercenter\b|\bkroger\b|'
                  r'\bmeijer\b|\bsam.?s\s*club\b|\bsamsclub\b|\bcostco\b|\baldi\b|'
                  r'\bruler foods\b|\bwhole foods\b|'
                  r'\bsprouts\b|\btrader joe.?s\b|\bsafeway\b|\bpublix\b|'
                  r'\bgrocery\b'),

    # ── COFFEE (specific — must come before Food/Restaurant)
    ('Coffee Shops', r'\bstarbucks\b|\btropical smoothie\b|\bdunkin\b|\btim hortons\b|'
               r'\bpeet.?s coffee\b|\bblue bottle\b|\bcaribou (coffee)?\b|'
               r'\bcoffee (shop|house|company)\b'),

    # ── FAST FOOD (specific — must come before Food/Restaurant)
    # Note: trailing \b is OMITTED for many brand names because real bank
    # descriptions append "S" (WENDYS, JIMMY JOHNS, etc.) which a strict
    # \b...\b would not match.
    ('Fast Food / Takeout', r'\bbuffalo wild|\bbwr\b|\bwingstop|'
                 r'\braising canes?|\b5\s*guys|\bfive guys|'
                 r'\bdomino|\bpapa john|\bchipotle|\btaco bell|'
                 r'\bmcdonald|\bburger king|\bwendy|\bsubway\b|'
                 r'\bdairy queen|\bsonic\b|\bchick.?fil.?a|\bpopeye|'
                 r'\bkfc\b|\bjimmy john|\bpanera bread|\bquizno|'
                 r'\bdoordash|\bgrubhub|\bubereats|\buber[\s*]*eats'),

    # ── RESTAURANT (sit-down — must come before generic Food)
    ('Restaurants', r'\btexas roadhouse\b|\bolive garden\b|\bapplebee|'
                   r'\bred lobster\b|\bcheesecake (factory)?\b|'
                   r'\bbob evans\b|'
                   r''
                   r''
                   r'\bibuy\b|\bdenny.?s\b|\bcracker barrel\b'),

    # ── FOOD (generic fallback — caught by MCC 5814/5812 in most card-swipes
    # so this only catches ACH/check rows referencing food)
    ('Restaurants', r'\bfood\b|\brestaurant\b|\bdiner\b|\bcafe\b|\bbar\s|\bgrill\b'),

    # ── HEALTHCARE (broad — pharmacies, docs, hospitals)
    ('Dental', r'\bdental\b|\bdentist\b|\bortho'),
    ('Vision', r'\bvision center\b'),
    # Pharmacy chains: Prescriptions (named judgement - they also sell everyday goods)
    ('Prescriptions', r'\bwalgreens\b|\bcvs\b|\brite\s*aid\b|\bduane reade\b|\bpharmacy\b'),
    # QA 2026-11-12: a Medicare supplement or drug plan's premium (Medigap, Part D) - it went to Other, and a
    # retiree's health spending was missing from the Health page and Schedule A
    ('Health Insurance', r'\bmed\s*supp\b|\bmedigap\b|\bmedicare supplement\b|\bpart d\b'),
    ('Doctor / Co-pays', r'\bdoctor\b|\bdr\.|\bhospital\b|\bclinic\b|'
                   r'\bmedical (center|group|services)\b|\bhealthcare\b|'
                   r'\bresource recycl\b|\bambulance\b|\bfamily medicine\b|\burgent care\b'),

    # ── HOBBY
    ('Hobbies', r'\bhobby lobby\b|\bcricut\b|\bmichaels\b|\bjoann\b|'
              r'\bbuild.a.bear\b|\bgame stop\b|\bbarnes.{0,3}noble\b|'
              r'\bguitar center\b|\bcraft (store|supplies)\b'),

    # ── BEAUTY
    ('Haircut / Salon', r'\bsephora\b|\bulta\b|\bsally beauty\b|'
               r'\bsalon\b|\bbarber\b|\bspa\b|\bnail (salon|shop)\b|\bhair (cut|salon)\b'),

    # ── TRAVEL
    ('Vacation / Travel', r'\bairlines?\b|\bdelta air\b|\bunited air\b|\bsouthwest air\b|'
               r'\bamerican airlines\b|\bspirit airlines\b|\bjetblue\b|'
               r'\bhotel\b|\bmotel\b|\bmarriott\b|\bhilton\b|\bairbnb\b|\bvrbo\b|'
               r'\bexpedia\b|\bbooking\.com\b|\bkayak\b|\btravelocity\b|'
               r'\benterprise rent\b|\bhertz\b|\bbudget rent\b'),

    # ── CHARITY (after specific brands resolved)
    ('Charitable Donations', r'\bgoodwill\b|\bgofundme\b|\bsalvation army\b|\bred cross\b|'
                r'\bunited way\b|\bdonation\b|\bcharity\b|\bnonprofit\b'),

    # ── ENTERTAINMENT (events, theaters, recreation — non-streaming)
    ('Activities / Events', r'\bcinemark\b|\bregal (cinemas)?\b|\bamc theatre|'
                      r'\bmovie theater\b|\bconcert\b|\bticketmaster\b|'
                      r'\bstubhub\b|\bvenue\b|\bveterans memorial\b'),

    # ── FITNESS ('Gym / Fitness' is the Healthcare leaf; 'Fitness' is not in the tree - item 52)
    ('Gym / Fitness', r'\bplanet fitness\b|\banytime fitness\b|\bla fitness\b|'
                r'\bequinox\b|\bgym\b|\bcrossfit\b|\bpeloton\b|'
                r'\byoga (studio|class)\b'),

    # ── EDUCATION (not student loans — see Debt)
    ('Tuition / Courses', r'\btuition\b|\buniversity (of|payment)\b|\bcollege payment\b|'
                  r'\bschool (district|fees|payment)\b|\btextbook\b'),

    # ── FEES (bank fees, late fees, ATM fees)
    ('Interest / Fees', r'\bservice (fee|charge)\b|\bnsf fee\b|\boverdraft\b|\bpast due fee\b|'
             r'\batm fee\b|\bforeign transaction fee\b|\blate (fee|charge)\b|'
             r'\bmaintenance fee\b|\battempt fee\b|\bohio bmv\b|\bdmv\b|'
             r'\btaxslayer\b'),

    # ── TAXES (M5: the tree has no income-tax leaf, and Property Taxes / Interest / Fees were both wrong) - no guess
    ('Other', r'\birs (payment|tax)\b|\bstate tax\b|\bfederal tax\b|'
              r'\btreasury\b'),

    # ── SHOPPING (catches Amazon, dept stores, TJ Maxx, etc.)
    # Trailing \b omitted on brand names that often appear smushed
    # (DOLLARTREE, TJMAXX, JCPENNEY) without word boundaries.
    # Item 85 (2026-10-13): this rule was one list labelled Clothing - Amazon, Target, Dollar Tree, Best Buy, Harbor
    # Freight - because the tree had no leaf for general shopping. General retailers are Shopping; clothing stores stay.
    ('Shopping', r"\bamazon|\bamzn\b|\btarget\b|\bdollar\s*tree|\bdollartree|\bdollar.general|\bbest buy\b|\bcostco\.com|\bwayfair|\bfamily dollar|\bfamilydollar|\btractor.?supply|\bharbor freight|\bwalmart|\bwal-mart|\btemu\b|\bfive ?below|\bfivebelow"),
    ('Clothing', r"\btj\s*maxx|\btjx\b|\bjcpenney|\bkohl.?s|\bmacy.?s|\bross\b|\bnordstrom|\bmarshall.?s|\bindian lake outfitters"),

    # ── PERSONAL (specific small-business / boutique clothing & services)
    ('Personal Care', r'\bfrancesca\b|\bdry clean(er)?\b|\blaundromat\b|'
                 r'\btailor\b|\bcobbler\b'),
]


def auto_category(description: str, mcc: str = '') -> str:
    """Categorize a transaction — MCC (definitive) takes priority over keyword matching."""
    # Item 55 C4: a code that names a leaf wins; a code that names Other lets the words decide
    if mcc and MCC_CATEGORY_MAP.get(mcc, 'Other') != 'Other':
        return MCC_CATEGORY_MAP[mcc]
    d = (description or '').lower()
    for category, pattern in _CATEGORY_PATTERNS:
        if re.search(pattern, d):
            return category
        # Rob 2026-11-01 ("Know they are grocery stores"): right after the Groceries rule, the country's supermarket
        # chains (core/grocery_chains.py) - before "food" files Food Lion or Cub Foods as Restaurants. The page's
        # clientAutoCategory asks the same list at the same point.
        if category == 'Groceries':
            from core import grocery_chains
            if grocery_chains.grocery_chain(description):
                return 'Groceries'
    return 'Other'


# ── Date parsing ─────────────────────────────────────────────────────────────

_DATE_FORMATS = ('%m/%d/%Y', '%m/%d/%y', '%Y-%m-%d', '%Y/%m/%d', '%d/%m/%Y',
                 # watcher 17dd2250bd17 (2026-11-21): dates written in words ("Nov 21, 2026", "21-Nov-2026") skipped every
                 # line - "7 row(s) skipped ... Could not recognize column layout". A month's name is never ambiguous.
                 '%b %d, %Y', '%B %d, %Y', '%b %d %Y', '%B %d %Y', '%d %b %Y', '%d %B %Y', '%d-%b-%Y', '%d-%b-%y',
                 '%b. %d, %Y', '%m-%d-%Y')


def _parse_date(s: str):
    """Parse common bank date formats. Returns ISO string or None."""
    if not s:
        return None
    s = s.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_amount(s: str):
    """Parse a currency string like '$1,234.56' or '(45.00)' into a float."""
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    negative = s.startswith('(') and s.endswith(')')
    s = s.strip('()').replace('$', '').replace(',', '').strip()
    # QA 2026-11-11 A10: some banks write a debit with a trailing minus ("45.10-"); float() refused it and the row
    # was skipped as having no amount
    if s.endswith('-') and len(s) > 1 and not s.startswith('-'):
        negative, s = not negative, s[:-1].strip()
    if not s:
        return None
    try:
        val = float(s)
    except ValueError:
        return None
    return -val if negative else val


# ── Rich description parser ─────────────────────────────────────────────────
# Ledger Redesign Blueprint §3/§10. Superior CU (and similarly-shaped card
# processors) embed structured data inside the free-text description:
#   "...CHECK CARD TRAN KEWPEE HAMBURGERS W 419-2352754 OH Date 06/17/26 010407 5812 Card 6942"
# breaks down as: merchant name, [phone/ref], the TRUE transaction date
# (vs. the column's POSTING date), an internal reference number, the MCC,
# and the card's last 4 digits. The original description is preserved
# verbatim by the caller (stored in `memo`), so nothing is lost by parsing.

_RICH_TAIL_RE = re.compile(
    r'Date\s+(\d{2}/\d{2}/\d{2})\s+\d+\s+(\d{4})\s+Card\s+(\d{4})\s*$'
)
_CARD_ONLY_RE = re.compile(r'Card\s+(\d{4})\s*$')

_LEADING_PREFIXES = [
    re.compile(r'^Recurring Withdrawal CHECK CARD TRAN\s+', re.IGNORECASE),
    re.compile(r'^Withdrawal CHECK CARD TRAN\s+', re.IGNORECASE),
    re.compile(r'^Withdrawal Adjustment Credit Voucher\s+', re.IGNORECASE),
    re.compile(r'^Withdrawal POS #\d+\s+', re.IGNORECASE),
    re.compile(r'^Withdrawal at ATM #\d+\s+', re.IGNORECASE),
    re.compile(r'^Recurring Withdrawal ACH\s+', re.IGNORECASE),
    re.compile(r'^Withdrawal ACH\s+', re.IGNORECASE),
    re.compile(r'^Deposit ACH\s+', re.IGNORECASE),
    re.compile(r'^Recurring Withdrawal\s+', re.IGNORECASE),
    re.compile(r'^Withdrawal\s+', re.IGNORECASE),
    re.compile(r'^Deposit\s+', re.IGNORECASE),
]
_ACH_TAIL_RE = re.compile(r'\s+TYPE:.*$', re.IGNORECASE)


def parse_rich_description(raw_desc: str) -> dict:
    """
    Extract true_date / mcc / card_last4 / merchant from a card-network-style
    description string. Fields absent from a given row (e.g. ACH transactions
    have no card/MCC/embedded date) stay None.
    """
    desc = (raw_desc or '').strip()
    true_date = mcc = card_last4 = None
    working = desc

    m = _RICH_TAIL_RE.search(working)
    if m:
        mm, dd, yy = m.group(1).split('/')
        true_date = f'20{yy}-{mm}-{dd}'
        mcc = m.group(2)
        card_last4 = m.group(3)
        working = working[:m.start()].rstrip()
    else:
        m2 = _CARD_ONLY_RE.search(working)
        if m2:
            card_last4 = m2.group(1)
            working = working[:m2.start()].rstrip()

    working = _ACH_TAIL_RE.sub('', working).rstrip()

    for prefix_re in _LEADING_PREFIXES:
        stripped = prefix_re.sub('', working)
        if stripped != working:
            working = stripped.strip()
            break

    merchant = working.strip() or desc  # never return an empty merchant

    # CP5 — final canonicalization pass: strip generic noise (state codes,
    # phone numbers, store numbers, street addresses, POS prefixes) and
    # map to canonical brand names. Two-stage by design so the dictionary
    # only deals with already-noise-free strings, and the noise stripper
    # produces something readable even for merchants not in the dictionary.
    merchant = _canonicalize_merchant(merchant)

    return {
        'true_date':  true_date,
        'mcc':        mcc,
        'card_last4': card_last4,
        'merchant':   merchant,
    }


# ── CP5: merchant canonicalization ─────────────────────────────────────────
# Designed against a real-world 973-row credit-union CSV. Reduced 268 distinct
# raw merchant strings to 170 canonical ones.
#
# Stage 1 (NOISE_PATTERNS): generic regex strippers that work on any bank's
# data, not Superior-specific. Run iteratively so a state code revealed
# after a city strip also gets removed.
#
# Stage 2 (MERCHANT_MAP): brand dictionary — `pattern → canonical name`.
# Patterns use word boundaries so partial matches stay safe ("Bear" in
# "Build-A-Bear" doesn't match "Beer Barrel"). Order is loosely most-
# specific first: SYNCB matches before generic synchrony, Apple Card
# before Apple, Nationwide Pet before Nationwide.
import re as _re

_NOISE_PATTERNS = [
    # 2-letter state suffix at end (preceded by space): " OH", " CA", " WA"
    (_re.compile(r'\s+[A-Z]{2}\s*$'), ''),
    # Phone number anywhere: 419-2352754, 800-782-7282, 408-5403700
    (_re.compile(r'\s*\d{3}[-\s]\d{3,}[-\s]?\d{0,4}\s*'), ' '),
    # Street address: "1234 ABC RD/ST/BLVD MILLBROOK"
    (_re.compile(r'\s+\d{1,5}\s+[A-Z][A-Z\s]+(?:RD|ROAD|ST|STREET|BLVD|DR|DRIVE|AVE|AVENUE|WAY|LANE|LN|CHAPEL|HWY)(?:\s+[A-Z]+)?(?:\s+\d+)?', _re.I), ''),
    # Store number patterns: #1330, #00255*, " 659", "STORE 659"
    (_re.compile(r'\s*#?\s*0*\d{3,6}\s*\*?'), ' '),
    # Web suffixes at end: " amazon.com", " /bill", etc
    (_re.compile(r'\s+(?:[\w.]+\.(?:com|net|org)(?:[/\w-]+)?)\s*$', _re.I), ''),
    # POS noise prefixes — TST*, SQ *, VC*, IN *, CKE*, DD * (DoorDash)
    # Note: SYNCB is intentionally NOT here (it identifies the brand, see dict)
    (_re.compile(r'^(?:TST\*|SQ\s*\*|VC\*|IN\s*\*|CKE\*|DD\s*\*|POS\s*\d+)\s*', _re.I), ''),
    # Trailing single-letter store branch codes (KEWPEE HAMBURGERS W)
    (_re.compile(r'\s+[A-Z]\s*$'), ''),
]

def _strip_noise(s):
    """Iteratively apply noise patterns until the string stabilizes."""
    out = s
    for _ in range(3):
        before = out
        for pat, repl in _NOISE_PATTERNS:
            out = pat.sub(repl, out)
        out = _re.sub(r'\s+', ' ', out).strip()
        if out == before:
            break
    return out

# Brand dictionary. Each entry: (compiled pattern, canonical name).
# Order matters — more-specific patterns must come first.
_MERCHANT_MAP = [
    # Groceries / big-box
    (r'\bwal-?mart\b|\bwm supercenter\b',     'Walmart'),
    (r'\bkroger\b',                            'Kroger'),
    (r'\bmeijer\b',                            'Meijer'),
    (r'\bsam\'?s\s*club\b',                    "Sam's Club"),
    (r'\btarget\b',                            'Target'),
    (r'\baldi\b',                              'Aldi'),
    (r'\bcostco\b',                            'Costco'),
    (r'\bdollar tree\b',                       'Dollar Tree'),
    (r'\bdollar.general\b',                    'Dollar General'),
    (r'\bruler foods\b',                       'Ruler Foods'),
    # Food / restaurants
    (r'\bstarbucks\b',                         'Starbucks'),
    (r'\btropical smoothie\b',                 'Tropical Smoothie'),
    (r'\bbuffalo wild\b|\bbwr\b',              'Buffalo Wild Wings'),
    (r'\btexas roadhouse\b',                   'Texas Roadhouse'),
    (r'\bapplebee',                            "Applebee's"),
    (r'\bolive garden\b',                      'Olive Garden'),
    (r'\bchipotle\b',                          'Chipotle'),
    (r'\bdomino',                              "Domino's"),
    (r'\braising canes?\b',                    "Raising Cane's"),
    (r'\bwingstop\b',                          'Wingstop'),
    (r'\b5\s*guys\b|\bfive guys\b',            'Five Guys'),
    (r'\btj\'?s pizza\b',                      "TJ's Pizza"),
    (r'\bpanera\b',                            'Panera Bread'),
    (r'\bpapa john',                           "Papa John's"),
    (r'\bbob evans\b',                         'Bob Evans'),
    (r'\bred lobster\b',                       'Red Lobster'),
    (r'\bcheesecake\b',                        'Cheesecake Factory'),
    (r'\bdairy queen\b',                       'Dairy Queen'),
    (r'\bdoordash\b',                          'DoorDash'),
    (r'\blees chicken\b',                      "Lee's Chicken"),
    # Home improvement / retail
    (r'\btj\s*maxx\b|\btjx\b',                 'TJ Maxx'),
    (r'\blowes\b',                             "Lowe's"),
    (r'\bmenards\b|\bmnrd\b',                  'Menards'),
    (r'\bharbor freight\b',                    'Harbor Freight'),
    (r'\bhobby.lobby\b',                       'Hobby Lobby'),
    (r'\bjcpenney\b',                          'JCPenney'),
    (r'\btractor.supply\b',                    'Tractor Supply'),
    (r'\bsherwin.williams\b',                  'Sherwin-Williams'),
    (r'\bgoodwill\b',                          'Goodwill'),
    (r'\bbuild.a.bear\b',                      'Build-A-Bear'),
    # Pharmacy / health
    (r'\bwalgreens\b',                         'Walgreens'),
    (r'\bcvs\b',                               'CVS'),
    # Gas / convenience
    (r'\bclark\b',                             'Clark Gas'),
    (r'\bcircle k\b',                          'Circle K'),
    (r'\bshell\b',                             'Shell'),
    (r'\bspeedway\b',                          'Speedway'),
    (r'\bbuc.ee',                              "Buc-ee's"),
    # Financial
    (r'\bcapital one\b',                       'Capital One'),
    (r'\bcomenity\b',                          'Comenity'),
    (r'\bchase credit',                        'Chase Credit Card'),
    (r'\bbarclay',                             'Barclays'),
    (r'\bsyncb\b',                             'Synchrony Bank'),
    (r'\bsynchrony\b',                         'Synchrony Bank'),
    (r'\bonemain\b',                           'OneMain Financial'),
    (r'\bcash app\b',                          'Cash App'),
    (r'\bvenmo\b',                             'Venmo'),
    (r'\bzelle\b',                             'Zelle'),
    (r'\bgofndme\b|\bgofundme\b',              'GoFundMe'),
    # Payroll / employment
    # Auto
    (r'\bford motor cr\b|\bford motor credit\b','Ford Motor Credit'),
    (r'\bstellantis',                          'Stellantis Lease'),
    # Utilities / telecom
    (r'\baep\b',                               'AEP Ohio Power'),
    (r'\benbridge\b',                          'Enbridge Gas'),
    (r'\bspectrum\b',                          'Spectrum'),
    (r'\bat\s*&?\s*t\b|\batt\b',               'AT&T'),
    (r'\bverizon\b',                           'Verizon'),
    (r'\bt-?mobile\b',                         'T-Mobile'),
    # Insurance
    (r'\bgeico\b',                             'GEICO'),
    (r'\bnationwide\s+pet',                    'Nationwide Pet Insurance'),
    (r'^nationwide$',                          'Nationwide'),
    (r'\bprogressive\b',                       'Progressive'),
    (r'\ballstate\b',                          'Allstate'),
    (r'\bstate farm\b',                        'State Farm'),
    # Online / subscriptions
    (r'\bamazon\b|\bamzn\b',                   'Amazon'),
    (r'\bapplecard\b',                         'Apple Card'),
    (r'\bapple cash\b',                        'Apple Cash'),
    (r'\bapple\.com',                          'Apple'),
    (r'\banthropic\b',                         'Anthropic'),
    (r'\bcricut\b',                            'Cricut'),
    (r'\bnetflix\b',                           'Netflix'),
    (r'\bdisney(?:plus|\+)?\b',                'Disney+'),
    (r'\bstarz\b',                             'Starz'),
    (r'\bspotify\b',                           'Spotify'),
    (r'\bhulu\b',                              'Hulu'),
    (r'\brocket money\b',                      'Rocket Money'),
    (r'\bchewy\b',                             'Chewy'),
    (r'\bpetco\b',                             'Petco'),
    # Local / Millbrook OH-specific
    (r'\bcity of millbrook\b',                      'City of Millbrook'),
    (r'\bdept\s+education\b|\bdoe\b',          'Dept of Education'),
    (r'\bresource recycl',                     'Resource Recycling'),
    (r'\bspring and mai',                      'Spring and Main'),
    (r'\bthe met\b',                           'The Met'),
    (r'\bindian lake\b',                       'Indian Lake Outfitters'),
]
_MERCHANT_MAP = [(_re.compile(p, _re.I), n) for p, n in _MERCHANT_MAP]

def _canonicalize_merchant(raw):
    """
    Two-stage canonicalization. Strip generic noise first, then check the
    brand dictionary. Falls back to title-case for unmatched all-caps
    strings (most banks emit ALL CAPS), or the stripped raw string
    otherwise. Returns the input unchanged if it's already empty.
    """
    if not raw:
        return raw
    stripped = _strip_noise(raw)
    for pat, name in _MERCHANT_MAP:
        if pat.search(stripped):
            return name
    # No dict hit. Make the noise-stripped string readable.
    if stripped and stripped.isupper() and 3 <= len(stripped) <= 40:
        return stripped.title()
    return stripped or raw


# ── Bank signatures ───────────────────────────────────────────────────────────
# Each signature describes how to read a specific bank/card export.
# 'headers' — lowercase column names that must ALL be present for a match.
# 'date' / 'description' — column names to pull from.
# 'amount' — single signed-amount column (positive=credit, negative=debit), OR
# 'debit' / 'credit' — separate unsigned columns.
# 'category' — optional column holding the bank's own category label.

BANK_SIGNATURES = [
    {
        'name': 'Chase',
        'headers': {'details', 'posting date', 'description', 'amount', 'type'},
        'date': 'posting date', 'description': 'description', 'amount': 'amount',
        'category': None,
    },
    {
        'name': 'Bank of America',
        'headers': {'date', 'description', 'amount', 'running bal.'},
        'date': 'date', 'description': 'description', 'amount': 'amount',
        'balance': 'running bal.',      # QA 2026-11-11 A12: the column was matched on but never read
        'category': None,
    },
    {
        'name': 'Capital One',
        'headers': {'transaction date', 'posted date', 'description', 'debit', 'credit'},
        'date': 'transaction date', 'description': 'description',
        'debit': 'debit', 'credit': 'credit', 'category': 'category',
    },
    {
        'name': 'Discover',
        'headers': {'trans. date', 'post date', 'description', 'amount', 'category'},
        'date': 'trans. date', 'description': 'description', 'amount': 'amount',
        'category': 'category',
        # QA 2026-11-11 A6: Discover reports the change to what you owe, like Apple Card below - a purchase is
        # positive and a payment ("INTERNET PAYMENT - THANK YOU") negative - so every purchase was read as money in
        'invert_amount_sign': True,
    },
    {
        'name': 'Citi',
        'headers': {'status', 'date', 'description', 'debit', 'credit'},
        'date': 'date', 'description': 'description',
        'debit': 'debit', 'credit': 'credit', 'category': None,
        'status': 'status',      # Cleared | Pending (item 93 B9)
    },
    {
        'name': 'US Bank',
        'headers': {'date', 'transaction', 'name', 'memo', 'amount'},
        'date': 'date', 'description': 'name', 'amount': 'amount',
        'category': None,
    },
    {
        'name': 'PNC',
        'headers': {'date', 'description', 'amount', 'balance'},
        'date': 'date', 'description': 'description', 'amount': 'amount',
        'balance': 'balance',           # QA 2026-11-11 A12: the column was matched on but never read
        'category': None,
    },
    {
        # Superior Credit Union export shape:
        # Account Number, Suffix, Type, Name, Transaction Date,
        # Transaction Description, Transaction Amount, Running Balance,
        # Transaction Type, Check Number, Notes, Tags
        #
        # Distinctive subset (avoids 'name'/'type' colliding with other
        # signatures' generic column names): the four 'transaction *' columns
        # together only appear in this export. 'name' here is the ACCOUNT
        # name (e.g. "STANDARD CHECKING"), not the transaction description —
        # that's column 'transaction description'. Without this explicit
        # signature, this export falls through to _parse_generic(), whose
        # desc/payee/name/memo heuristic matches the literal 'name' column
        # before it ever reaches 'transaction description', so every single
        # row's description becomes the account name instead of the actual
        # transaction.
        'name': 'Superior Credit Union',
        'headers': {'transaction date', 'transaction description',
                     'transaction amount', 'transaction type'},
        'date': 'transaction date', 'description': 'transaction description',
        'amount': 'transaction amount', 'balance': 'running balance',
        'category': None, 'rich_description': True,
    },
    {
        # Apple Card export shape: Transaction Date, Clearing Date,
        # Description, Merchant, Category, Type, Amount (USD), Purchased By.
        # Confirmed against a real export (July 2026) — previously had no
        # dedicated signature at all, so every Apple Card file fell through
        # to _parse_generic(), which sometimes couldn't recognize the
        # column layout ("could not recognize column layout" error), and
        # even when it did fall back successfully, got the sign backwards.
        #
        # Apple Card's Amount (USD) column uses the OPPOSITE sign
        # convention from a typical checking-account export: a charge that
        # INCREASES what you owe is POSITIVE (e.g. "INTEREST CHARGE" = 45.96),
        # and a payment that DECREASES what you owe is NEGATIVE (e.g. an ACH
        # payment = -71). The generic amount handling elsewhere in this file
        # assumes positive = credit, negative = debit — backwards for this
        # format — hence 'invert_amount_sign' below.
        'name': 'Apple Card',
        'headers': {'transaction date', 'clearing date', 'merchant',
                     'amount (usd)', 'purchased by'},
        'date': 'transaction date', 'description': 'description',
        'amount': 'amount (usd)', 'category': 'category',
        'invert_amount_sign': True,
    },
]


def _find_header_row(rows):
    """
    Scan the first few rows for one that looks like a CSV header — i.e.
    contains a recognizable 'date' or 'description'-style column name.
    Some banks (Bank of America) prepend a few summary lines before the
    real header. Returns (header_cells, row_index) or (None, -1).
    """
    scan_limit = min(len(rows), 10)
    for i in range(scan_limit):
        cells = [c.strip().lower() for c in rows[i]]
        if not any(cells):
            continue
        has_date = any('date' in c for c in cells)
        has_desc = any(c in ('description', 'name', 'payee', 'memo', 'transaction') for c in cells)
        if has_date and has_desc:
            return rows[i], i
    return None, -1


def _match_signature(headers_lower: set):
    for sig in BANK_SIGNATURES:
        if sig['headers'].issubset(headers_lower):
            return sig
    return None


def _col_index(header_row, name):
    lower = [h.strip().lower() for h in header_row]
    return lower.index(name) if name in lower else -1


# Item 93 B9: a bank file that says which lines are still pending. Only a column that is plainly a status column is
# read, and only the word "pending" in it - anything else is the line as posted, as before.
_STATUS_HEADERS = ('status', 'transaction status')


def _status_col(header_row):
    lower = [h.strip().lower() for h in header_row]
    return next((i for i, h in enumerate(lower) if h in _STATUS_HEADERS), -1)


def _says_pending(row, st_i):
    if st_i < 0 or st_i >= len(row):
        return False
    return (row[st_i] or '').strip().lower().startswith('pending')


def _parse_with_signature(data_rows, header_row, sig, warnings):
    records = []
    date_i  = _col_index(header_row, sig['date'])
    desc_i  = _col_index(header_row, sig['description'])
    cat_i   = _col_index(header_row, sig['category']) if sig.get('category') else -1
    bal_i   = _col_index(header_row, sig['balance'])  if sig.get('balance')  else -1
    st_i    = _col_index(header_row, sig['status'])   if sig.get('status')   else _status_col(header_row)

    amt_i   = _col_index(header_row, sig['amount']) if sig.get('amount') else -1
    dbt_i   = _col_index(header_row, sig['debit'])  if sig.get('debit')  else -1
    crd_i   = _col_index(header_row, sig['credit']) if sig.get('credit') else -1

    skipped = 0
    for row in data_rows:
        if not row or not any(row):
            continue
        try:
            iso_date = _parse_date(row[date_i]) if date_i >= 0 and date_i < len(row) else None
            desc     = row[desc_i].strip() if desc_i >= 0 and desc_i < len(row) else ''
        except IndexError:
            skipped += 1
            continue

        if not iso_date or not desc:
            skipped += 1
            continue

        amount = None
        txn_type = 'debit'

        if amt_i >= 0 and amt_i < len(row):
            a = _parse_amount(row[amt_i])
            if a is not None and a != 0:
                # BUG FIX (July 6): most signed-amount exports use
                # positive = money in (credit), negative = money out (debit)
                # — but some credit-card exports (confirmed: Apple Card) use
                # the opposite convention, since they're reporting the
                # change to what you OWE rather than a checking-account-
                # style balance: a charge that increases your balance owed
                # is positive, a payment that decreases it is negative.
                # Signatures opt into this via 'invert_amount_sign'; every
                # other signature is unaffected (defaults to the original
                # behavior).
                if sig.get('invert_amount_sign'):
                    txn_type = 'debit' if a > 0 else 'credit'
                else:
                    txn_type = 'credit' if a > 0 else 'debit'
                amount = abs(a)
        else:
            d_val = _parse_amount(row[dbt_i]) if dbt_i >= 0 and dbt_i < len(row) else None
            c_val = _parse_amount(row[crd_i]) if crd_i >= 0 and crd_i < len(row) else None
            # QA 2026-11-11 A7: Citi writes a payment as a negative number in its Credit column; the column says
            # which way the money went, the sign doesn't, so any non-zero credit is a credit
            if c_val:
                amount = abs(c_val)
                txn_type = 'credit'
            elif d_val and d_val != 0:
                amount = abs(d_val)
                txn_type = 'debit'

        if amount is None or amount <= 0:
            skipped += 1
            continue

        raw_cat = row[cat_i].strip() if cat_i >= 0 and cat_i < len(row) else ''

        # CP3 — when the signature opts in, pull true date / MCC / card
        # last-4 / cleaned merchant out of the description. `date` becomes
        # the TRUE transaction date when one was found; `posted_date` always
        # holds what the bank's own date column said (decision #2 — store
        # both). MCC (when present) takes priority for categorization.
        mcc = card_last4 = merchant = None
        true_date = None
        if sig.get('rich_description'):
            rich = parse_rich_description(desc)
            true_date  = rich['true_date']
            mcc        = rich['mcc']
            card_last4 = rich['card_last4']
            merchant   = rich['merchant']

        record = {
            'date':         true_date or iso_date,
            'posted_date':  iso_date,
            'description':  desc,
            'amount':       round(amount, 2),
            'type':         txn_type,
            'category':     auto_category(desc, mcc) if not raw_cat else auto_category(desc, mcc),
            'raw_category': raw_cat,
            'cleared':      True,
        }
        if merchant:
            record['merchant'] = merchant
        if mcc:
            record['mcc'] = mcc
        if card_last4:
            record['card_last4'] = card_last4
        if _says_pending(row, st_i):
            record['pending'] = True        # item 93 B9: kept as pending; its posted line is kept beside it
            record['cleared'] = False
        if bal_i >= 0 and bal_i < len(row):
            bal = _parse_amount(row[bal_i])
            if bal is not None:
                record['running_balance'] = round(bal, 2)

        # Check number — present in some bank exports (paper checks).
        # Look for a 'check number' or 'check #' or 'check_number' column.
        check_i = _col_index(header_row, 'check number')
        if check_i < 0: check_i = _col_index(header_row, 'check #')
        if check_i < 0: check_i = _col_index(header_row, 'check_number')
        if check_i >= 0 and check_i < len(row):
            raw_check = row[check_i].strip().lstrip('0')  # strip leading zeros
            if raw_check and raw_check not in ('0', ''):
                record['check_number'] = raw_check

        records.append(record)

    if skipped:
        warnings.append(f'{skipped} row(s) skipped (missing date, description, or amount)')

    return records


def _parse_generic(data_rows, header_row, warnings):
    """
    Fallback for unrecognized formats. Finds the most likely date,
    description, and amount columns by substring match — mirrors
    clientParseCSV() in app.js.
    """
    headers = [h.strip().lower() for h in header_row]

    date_i = next((i for i, h in enumerate(headers) if 'date' in h), -1)
    # Prefer an actual description column first. Only fall back to
    # payee/memo/name if there's no 'desc' column at all — a bare 'name'
    # column (as in Superior Credit Union's export) is usually the ACCOUNT
    # name, not the transaction description, so it must lose to a real
    # 'description' column when both exist.
    desc_i = next((i for i, h in enumerate(headers) if 'desc' in h), -1)
    if desc_i < 0:
        desc_i = next((i for i, h in enumerate(headers)
                        if any(k in h for k in ('payee', 'memo', 'name'))), -1)
    dbt_i  = next((i for i, h in enumerate(headers) if 'debit' in h or 'withdrawal' in h), -1)
    crd_i  = next((i for i, h in enumerate(headers) if 'credit' in h or 'deposit' in h), -1)
    # QA 2026-11-11 A5: with separate "Debit Amount" / "Credit Amount" columns the first header holding "amount"
    # was the debit column, read as a signed amount - every debit became a credit and every credit was dropped. The
    # debit and credit columns are found first and never taken for a signed amount column.
    split = dbt_i >= 0 and crd_i >= 0 and dbt_i != crd_i
    amt_i  = next((i for i, h in enumerate(headers)
                   if ('amount' in h or 'amt' in h) and not (split and i in (dbt_i, crd_i))), -1)
    cat_i  = next((i for i, h in enumerate(headers) if 'category' in h), -1)
    st_i   = _status_col(header_row)
    # QA 2026-11-12: the bank's own balance after each line ("Balance", "Running Balance", "Ledger Balance") - a
    # file in a layout Groundwork has no signature for had it dropped, so the account's balance was worked out from
    # the file's activity alone ($95,000 savings with $59,000 moved out read -$59,000 against the bank's $36,000).
    # Never an "available" balance: holds and pending charges move it, so it is not the ledger.
    bal_i  = next((i for i, h in enumerate(headers)
                   if h in ('balance', 'ledger balance', 'account balance', 'current balance', 'posted balance')
                   or h.startswith('running bal')), -1)

    if date_i < 0:
        date_i = 0
    if desc_i < 0:
        desc_i = 1 if len(headers) > 1 else 0

    records = []
    skipped = 0
    for row in data_rows:
        if not row or not any(row):
            continue
        try:
            iso_date = _parse_date(row[date_i]) if date_i < len(row) else None
            desc     = row[desc_i].strip() if desc_i < len(row) else ''
        except IndexError:
            skipped += 1
            continue

        if not iso_date or not desc:
            skipped += 1
            continue

        amount = None
        txn_type = 'debit'

        if amt_i >= 0 and amt_i < len(row):
            a = _parse_amount(row[amt_i])
            if a is not None and a != 0:
                txn_type = 'credit' if a > 0 else 'debit'
                amount = abs(a)
        else:
            d_val = _parse_amount(row[dbt_i]) if dbt_i >= 0 and dbt_i < len(row) else None
            c_val = _parse_amount(row[crd_i]) if crd_i >= 0 and crd_i < len(row) else None
            # QA 2026-11-11 A7: Citi writes a payment as a negative number in its Credit column; the column says
            # which way the money went, the sign doesn't, so any non-zero credit is a credit
            if c_val:
                amount = abs(c_val)
                txn_type = 'credit'
            elif d_val and d_val != 0:
                amount = abs(d_val)
                txn_type = 'debit'

        if amount is None or amount <= 0:
            skipped += 1
            continue

        raw_cat = row[cat_i].strip() if cat_i >= 0 and cat_i < len(row) else ''

        records.append({
            'date':         iso_date,
            'description':  desc,
            'amount':       round(amount, 2),
            'type':         txn_type,
            'category':     auto_category(desc),
            'raw_category': raw_cat,
            'cleared':      True,
        })
        if _says_pending(row, st_i):
            records[-1].update(pending=True, cleared=False)     # item 93 B9
        if bal_i >= 0 and bal_i < len(row):
            bal = _parse_amount(row[bal_i])
            if bal is not None:
                records[-1]['running_balance'] = round(bal, 2)

    if skipped:
        warnings.append(f'{skipped} row(s) skipped (missing date, description, or amount)')

    if amt_i >= 0 and _purchases_look_positive(records):
        for r in records:
            r['type'] = 'debit' if r['type'] == 'credit' else 'credit'
        warnings.append('This file lists purchases as positive amounts, as some credit card exports do, so Groundwork '
                        'read them as charges and payments as credits. If this is a bank account, not a card, check '
                        'the lines before you import.')

    return records


# Categories that mean money coming in - pay, interest, money moved between accounts. 'Other' is neither.
_MONEY_IN_CATEGORIES = {'Paycheck / Salary', 'Side Income', 'Retirement Income', 'Interest & Dividends', 'Transfer'}


def _purchases_look_positive(records):
    """Watcher f944787ec9ae (2026-11-21): a card file with plain Date,Description,Amount headers and its purchases
    positive (the card's own convention: a purchase raises what's owed) was read with every line the wrong way round
    and no word - 15 of 15. A bank account's file is mostly money out; one where most lines are money in, and nearly
    all of those are ordinary spending (groceries, fuel, restaurants) rather than pay, interest or transfers, is a card
    file read backwards. Only for a single signed-amount column with no signature to say which way it runs."""
    if len(records) < 5:
        return False
    ins = [r for r in records if r['type'] == 'credit']
    if len(ins) < 0.7 * len(records):
        return False
    # Watcher f944787ec9ae came back (2026-11-23): a card file of shops the words don't know is mostly 'Other', and
    # requiring half the lines to be recognised spending missed it; a terminal prefix (_POINT_OF_SALE) caught last
    # night's names but not a shop without one. So the test is now the other way round: a bank account whose lines are
    # mostly money in NAMES that money - pay, deposits, transfers in, interest, payouts. When almost none of the money
    # in looks like that, whatever the shops are called, it is purchases written positive.
    money_in = sum(1 for r in ins if r.get('category') in _MONEY_IN_CATEGORIES
                   or _LOOKS_LIKE_DEPOSIT.search(r.get('description') or ''))
    return money_in <= 0.1 * len(ins)


# What money coming into a bank account says it is (Rob's statements and the QA households' banks): pay, deposits,
# transfers in, interest, a business's payouts, a tax refund. A card's purchases say none of these.
_LOOKS_LIKE_DEPOSIT = re.compile(
    r'\b(deposit|dep\b|direct dep|ach (credit|deposit)|payroll|salary|wages?\b|paycheck|pay ?day|'
    r'transfer from|xfer from|trnsfr from|from (checking|savings|share)|zelle (from|payment from)|venmo cashout|'
    r'cash app.*(cashout|transfer)|interest|dividend|payout|settlement|stripe|tax ref|irs treas|ssa treas|'
    r'social security|pension|annuity|unemployment|reimburse)', re.I)


# Watcher f944787ec9ae, again (2026-11-23 hunt): a card file of local shops - "TST* PIERRE'S PIZZA", "SQ *CITY COFFEE",
# "POS DEBIT VALLEY GAS OR" - has most lines left 'Other' by the words, so the file was not seen as a card file and
# 18 of 18 lines were read backwards with no word. A line that starts with a card terminal's prefix (Toast, Square,
# Clover, Shopify, PayPal checkout, a point-of-sale debit) is a purchase at a shop whatever its category.
_POINT_OF_SALE = re.compile(r'\s*(tst\s?\*|sq\s?\*|clv\s?\*|sp\s?\*|py\s?\*|paypal\s?\*|pos\s+(debit|purchase)\b)', re.I)


def _parse_wells_fargo(rows, warnings):
    """
    Wells Fargo CSVs have NO header row. Column order is fixed:
        Date, Amount, *, *, Description
    Amount is signed (negative = debit, positive = credit).
    """
    records = []
    skipped = 0
    for row in rows:
        if not row or not any(row):
            continue
        if len(row) < 5:
            skipped += 1
            continue

        iso_date = _parse_date(row[0])
        amount   = _parse_amount(row[1])
        desc     = row[4].strip()

        if not iso_date or amount is None or amount == 0 or not desc:
            skipped += 1
            continue

        records.append({
            'date':         iso_date,
            'description':  desc,
            'amount':       round(abs(amount), 2),
            'type':         'credit' if amount > 0 else 'debit',
            'category':     auto_category(desc),
            'raw_category': '',
            'cleared':      True,
        })

    if skipped:
        warnings.append(f'{skipped} row(s) skipped (unrecognized format)')

    return records


def _looks_like_wells_fargo(rows):
    """
    Heuristic: first row has 5+ columns, column 0 parses as a date,
    and column 1 parses as a signed number — and there's no recognizable
    header row.
    """
    if not rows or not rows[0] or len(rows[0]) < 5:
        return False
    return (_parse_date(rows[0][0]) is not None
            and _parse_amount(rows[0][1]) is not None)


# ── OFX / QFX parsing ──────────────────────────────────────────────────────
# OFX 1.x is SGML, not XML — tags don't self-close, and many writers omit
# closing tags entirely (the tag remains open until the next sibling tag
# starts, just like HTML <p>). XML parsers will choke on this. Rather than
# pull in a heavy ofxparse dependency, do it directly with regex over the
# specific tags we need. This is robust enough for every QFX/OFX file the
# big banks emit; we don't care about full SGML compliance.

_OFX_TAG_RE = re.compile(r'<([A-Z][A-Z0-9.]*)>([^<\r\n]*)', re.IGNORECASE)
_OFX_TRN_RE = re.compile(r'<STMTTRN>(.*?)</STMTTRN>', re.IGNORECASE | re.DOTALL)
_OFX_STMT_RE = re.compile(r'<(?:CC)?STMTRS>(.*?)</(?:CC)?STMTRS>', re.IGNORECASE | re.DOTALL)


def _ofx_last4(acct):
    digits = ''.join(ch for ch in (acct or '') if ch.isdigit())
    return digits[-4:]


def _ofx_field(block: str, name: str) -> str:
    """Extract a single SGML field value from a block (case-insensitive)."""
    m = re.search(rf'<{name}>([^<\r\n]*)', block, re.IGNORECASE)
    if not m:
        return ''
    return m.group(1).strip()


def _parse_ofx_date(s: str):
    """OFX dates are YYYYMMDD or YYYYMMDDHHMMSS, optionally with [TZ]."""
    if not s:
        return None
    # Strip timezone tail like '20260618120000.000[-5:EST]'
    s = re.split(r'[\[.]', s, 1)[0].strip()
    if len(s) < 8:
        return None
    try:
        return datetime.strptime(s[:8], '%Y%m%d').date()
    except ValueError:
        return None


def _parse_ofx(text: str, warnings: list):
    """Parse OFX 1.x SGML or OFX 2.x XML body into Groundwork records.

    The two format variants share tag names so the same regex extraction
    works on both. We only care about <STMTTRN> blocks under <BANKMSGSRSV1>
    (bank) or <CREDITCARDMSGSRSV1> (credit card) — investment OFX uses a
    completely different schema and would need its own handler.

    OFX doesn't provide a running balance per transaction (unlike CSV
    exports from the same bank). It does provide a LEDGERBAL — the account
    balance as of the export date. We use that as an anchor and walk
    backward to calculate what the balance was after each prior transaction.
    """
    # Detect institution name for the bank label
    org = _ofx_field(text, 'ORG') or 'OFX/QFX'

    # QA 2026-11-11 A4: one file can hold several accounts (a <STMTRS> or <CCSTMTRS> each). They were flattened into
    # one account with the first account's balance, and a line whose FITID repeated in another account was dropped
    # as a duplicate. Until each account can be reviewed on its own, only the first statement is read, with its own
    # balance, and the preview says which accounts were left out.
    stmts = _OFX_STMT_RE.findall(text)
    if len(stmts) > 1:
        ends = [_ofx_last4(_ofx_field(b, 'ACCTID')) for b in stmts]
        named = ', '.join(e for e in ends if e)
        warnings.append(f'This file holds {len(stmts)} accounts' + (f' (ending {named})' if named else '') +
                        '. Only the first is shown - import each account\'s file separately.')
    if stmts:
        text = stmts[0]

    txn_blocks = _OFX_TRN_RE.findall(text)
    if not txn_blocks:
        warnings.append('No <STMTTRN> transactions found in OFX file')
        return [], org, warnings

    # Extract LEDGERBAL — the account balance as of the export date.
    # This is the anchor we use to back-calculate per-row running balances.
    ledger_bal = None
    bal_match = re.search(r'<LEDGERBAL>.*?<BALAMT>([^<\r\n]+)', text, re.IGNORECASE | re.DOTALL)
    if bal_match:
        try:
            ledger_bal = round(float(bal_match.group(1).strip()), 2)
        except ValueError:
            pass

    records = []
    skipped = 0
    for block in txn_blocks:
        date = _parse_ofx_date(_ofx_field(block, 'DTPOSTED'))
        amt_raw = _ofx_field(block, 'TRNAMT')
        if not date or not amt_raw:
            skipped += 1
            continue
        try:
            amt = float(amt_raw)
        except ValueError:
            skipped += 1
            continue

        # QA 2026-11-11 A8: the fields are SGML text ("AT&amp;T"), and MEMO used to replace NAME even when it was a
        # note ("POS PURCHASE") rather than the payee. MEMO is still the description when it is the fuller form of
        # NAME (NAME is cut at 32 characters, so banks repeat it whole in MEMO); otherwise NAME is, and MEMO is kept.
        name_field = html.unescape(_ofx_field(block, 'NAME'))
        memo_field = html.unescape(_ofx_field(block, 'MEMO'))
        fuller = bool(memo_field) and (not name_field or ' '.join(name_field.lower().split()) in ' '.join(memo_field.lower().split()))
        description = memo_field if fuller else name_field
        memo_kept = memo_field if memo_field and not fuller else ''

        ttype = 'credit' if amt >= 0 else 'debit'
        fitid = _ofx_field(block, 'FITID')

        rich = parse_rich_description(description)

        rec = {
            'date':         date.isoformat(),
            'description':  description,
            'amount':       abs(amt),
            'type':         ttype,
            'category':     auto_category(description, rich.get('mcc', '') or ''),
            'raw_category': '',
            'cleared':      True,
            'merchant':     rich['merchant'],
            'mcc':          rich['mcc'],
            'card_last4':   rich['card_last4'],
            'posted_date':  date.isoformat(),
            'fitid':        fitid,
            'source':       'qfx',
            '_amt_signed':  amt,  # keep signed amount for balance walk
        }
        if memo_kept:
            rec['memo'] = memo_kept
        if rich['true_date']:
            rec['date'] = rich['true_date']

        records.append(rec)

    if skipped:
        warnings.append(f'Skipped {skipped} OFX transactions with missing date or amount')

    # ── Back-calculate running balances from LEDGERBAL ─────────────────
    # OFX files carry the account balance once at the top (LEDGERBAL),
    # not per row. Sort records by date ascending, then walk backward from
    # the anchor (most recent transaction = ledger_bal) to calculate what
    # the balance was after each prior transaction.
    #
    # "Thumans Home Imp" (last row, most recent) → $3,163.58 (LEDGERBAL)
    # The row before it → $3,163.58 + $1,932.56 (reversed the debit) = $5,096.14
    # ...and so on backward to the oldest row.
    if ledger_bal is not None and records:
        # Sort by date asc, then by position in file (stable) for same-day txns
        records.sort(key=lambda r: r['date'])
        # Anchor: the last (most recent) record gets the ledger balance
        running = ledger_bal
        records[-1]['running_balance'] = running
        # Walk backward
        for i in range(len(records) - 2, -1, -1):
            next_rec = records[i + 1]
            signed   = next_rec['_amt_signed']
            running  = running - signed   # invert: undo the next transaction
            records[i]['running_balance'] = round(running, 2)

    # Clean up the internal field before returning
    for rec in records:
        rec.pop('_amt_signed', None)

    return records, org, warnings


# ── QIF parsing ────────────────────────────────────────────────────────────
# QIF is line-oriented: each line starts with a single-letter code followed
# by the field value. Transactions are terminated by a line containing just
# '^'. The !Type:Bank header tells us this is checking/savings (vs !Type:CCard
# for credit card, !Type:Cash, !Type:Invst — we treat all the cash-like ones
# the same way).
#
# Field codes we care about:
#   D — date (M/D/YY, M/D/YYYY, or YYYY-M-D)
#   T — amount (signed)
#   P — payee
#   M — memo
#   N — check number or transaction ref
#   C — cleared marker (* or X = cleared)
#   L — category (often in [Brackets] for transfers)

_QIF_DATE_FORMATS = ['%m/%d/%Y', '%m/%d/%y', '%Y-%m-%d', "%m/%d'%Y", "%m/%d'%y"]


# ── QIF/Quicken category normalization ──────────────────────────────────────
# Quicken's own category vocabulary ("Auto & Transport", "Mortgage & Rent",
# "Bills & Utilities", ...) almost never exactly matches Groundwork's tree —
# bank_import_commit() in server.py does an exact case-insensitive match
# against the existing taxonomy and safely falls back to "Other" for
# anything that doesn't match (it never creates a stray category), so an
# unmapped Quicken label was always safe, just under-categorized. This
# bridges the common Quicken/Money default categories to Groundwork's
# current tree (core/database.py :: CATEGORY_TREE) so QIF imports land in
# real categories instead of mostly "Other".
_QIF_CATEGORY_MAP = {
    'auto & transport':     'Transportation', 'auto insurance':    'Auto Insurance',
    'auto payment':         'Transportation', 'gas & fuel':        'Gasoline / Diesel',
    'ev charging':          'EV Charging',    'electric vehicle charging': 'EV Charging', 'charging': 'EV Charging',
    'parking':              'Parking / Tolls', 'parking & tolls':  'Parking / Tolls',
    'public transportation':'Rideshare / Transit', 'ride share':   'Rideshare / Transit',
    'service & parts':      'Car Maintenance', 'auto maintenance': 'Car Maintenance',

    'bills & utilities': 'Utilities', 'mobile phone': 'Phone / Cell',
    'cell phone':        'Phone / Cell', 'cable/satellite': 'Cable / TV', 'cable': 'Cable / TV',
    'internet':          'Internet', 'utilities': 'Utilities', 'electric': 'Electric',
    'electricity':       'Electric', 'water': 'Water / Sewer', 'trash': 'Trash',

    'food & dining': 'Food', 'groceries': 'Groceries', 'restaurants': 'Restaurants',
    'fast food':     'Fast Food / Takeout', 'coffee shops': 'Coffee Shops',
    'alcohol & bars':'Restaurants', 'dining': 'Restaurants',

    'health & fitness': 'Healthcare', 'doctor': 'Doctor / Co-pays',
    'dentist':          'Dental', 'pharmacy': 'Prescriptions', 'gym': 'Gym / Fitness',
    'health insurance': 'Health Insurance', 'vision': 'Vision',

    'home': 'Home', 'mortgage & rent': 'Rent / Mortgage', 'rent': 'Rent / Mortgage',
    'mortgage':        'Rent / Mortgage', 'home improvement': 'Home Improvement',
    'home insurance':  "Homeowner's Insurance", 'home services': 'Home Maintenance',
    'furnishings':     'Furniture / Decor', 'lawn & garden': 'Lawn / Landscaping',

    'shopping': 'Personal', 'clothing': 'Clothing', 'hobbies': 'Hobbies',
    'personal care': 'Personal Care', 'hair': 'Haircut / Salon',
    'spa & massage': 'Personal Care',

    'entertainment': 'Entertainment', 'movies & dvds': 'Activities / Events',
    'music':          'Streaming Music', 'amusement': 'Activities / Events',
    'arts':           'Activities / Events', 'streaming': 'Streaming Video',

    'education': 'Education', 'books & supplies': 'Books / Materials',
    'tuition':   'Tuition / Courses', 'student loan': 'Debt',

    'gifts & donations': 'Gifts & Donations', 'charity': 'Charitable Donations',
    'gift': 'Gifts',

    'fees & charges': 'Interest / Fees', 'bank fees': 'Interest / Fees',
    'finance charge': 'Interest / Fees', 'late fee': 'Interest / Fees',
    'service fee':    'Interest / Fees', 'interest': 'Interest / Fees',

    'income': 'Income', 'paycheck': 'Paycheck / Salary', 'salary': 'Paycheck / Salary',
    # recommendation 1 (2026-11-12): a bank's own "Interest Income" / "Dividend" label has a leaf now
    'bonus':  'Side Income', 'interest income': 'Interest & Dividends',
    'dividend': 'Interest & Dividends', 'reimbursement': 'Side Income',
    'rental income': 'Rental Income',

    'transfer': 'Transfer', 'credit card payment': 'Debt',
    'transfer for cash spending': 'Transfer', 'balance adjustments': 'Transfer',
    'investments': 'Transfer', 'withdrawal': 'Transfer', 'deposit': 'Transfer',

    'insurance': 'Insurance', 'life insurance': 'Life Insurance',

    'taxes': 'Property Taxes', 'property tax': 'Property Taxes',

    'loan': 'Debt', 'loan interest': 'Interest / Fees', 'loan payment': 'Debt',

    'pets': 'Pets', 'pet food & supplies': 'Pet Food / Supplies',
    'veterinary': 'Vet / Medical',

    'travel': 'Vacation / Travel', 'air travel': 'Vacation / Travel',
    'hotel': 'Vacation / Travel', 'rental car': 'Vacation / Travel',
    'vacation': 'Vacation / Travel',
}


def normalize_qif_category(raw: str) -> str:
    """
    Map a Quicken category label to the closest current Groundwork category
    name. Handles QIF's "Parent:Child" subcategory syntax by trying the
    child first, then the parent. Returns the raw string UNCHANGED (never a
    guess, never blanked) when nothing matches — bank_import_commit()'s
    exact-match-or-Other fallback in server.py already handles that case
    safely, so an unmapped label is no worse off than before this function
    existed.
    """
    if not raw:
        return raw
    key = raw.strip().lower()
    if ':' in key:
        parent, _, child = key.partition(':')
        if child in _QIF_CATEGORY_MAP:
            return _QIF_CATEGORY_MAP[child]
        if parent in _QIF_CATEGORY_MAP:
            return _QIF_CATEGORY_MAP[parent]
        key = child
    return _QIF_CATEGORY_MAP.get(key, raw)


def _parse_qif_date(s: str):
    """QIF dates come in many flavors — try each one in order."""
    if not s:
        return None
    # Quicken's 2000-era apostrophe format: "1/15'25" means 1/15/2025
    s = s.strip().replace(' ', '')
    for fmt in _QIF_DATE_FORMATS:
        try:
            d = datetime.strptime(s, fmt).date()
            # %y gives 1999 for "00" sometimes; nudge into the 21st century
            if d.year < 1950:
                d = d.replace(year=d.year + 100)
            return d
        except ValueError:
            continue
    return None


def _parse_qif(text: str, warnings: list):
    """Parse a QIF file's transaction list into Groundwork records.

    QIF files can hold multiple accounts in one file (separated by
    !Account / !Type:Bank headers); we flatten them all into one record
    list since Groundwork tracks accounts at the transaction level.
    """
    records = []
    skipped = 0
    current = {}
    # A bare "!Account" header introduces an account-definition block (name,
    # type, description) before that account's transactions — its N<name>/
    # T<type> field lines share letter codes with real transaction fields
    # (T is also the amount field), so they must be tracked and skipped
    # explicitly rather than folded into `current`, or the account block's
    # own '^' terminator gets misread as a dateless, amount-less transaction.
    in_account_header = False
    # QA 2026-11-11 A9: a Quicken export that opens with !Option:AutoSwitch lists its accounts (N/T/^ blocks) until
    # !Clear:AutoSwitch, and each account's lines follow its own !Account block. The accounts were flattened into one;
    # like a multi-account OFX (A4), only the first account with lines is read, and the preview names the rest. The
    # category, class and memorized lists are not transactions.
    autoswitch, acct_name, section, in_list = False, '', '', False

    for line in text.splitlines():
        line = line.rstrip('\r')
        if not line:
            continue
        up = line.upper()
        if up.startswith('!OPTION:AUTOSWITCH'):
            autoswitch = True
            continue
        if up.startswith('!CLEAR:AUTOSWITCH'):
            autoswitch = in_account_header = False
            continue
        if up.startswith('!ACCOUNT'):
            in_account_header = True
            continue
        if up.startswith('!TYPE:'):
            in_account_header = False
            in_list = up[6:].strip() in ('CAT', 'CLASS', 'MEMORIZED', 'SECURITY', 'PRICES')
            section, current = acct_name, {}
            continue
        if line.startswith('!'):
            continue
        if in_account_header:
            if line[0] == 'N':
                acct_name = line[1:].strip()
            if line == '^' and not autoswitch:
                in_account_header = False
            continue
        if in_list:
            continue
        if line == '^':
            # End of transaction — flush it
            if current:
                date = _parse_qif_date(current.get('D', ''))
                amt_raw = current.get('T', '').replace(',', '').replace('$', '')
                try:
                    amt = float(amt_raw) if amt_raw else None
                except ValueError:
                    amt = None
                if date and amt is not None:
                    description = current.get('P', '') or current.get('M', '')
                    memo = current.get('M', '')
                    if memo and memo != description:
                        description = f'{description} {memo}'.strip()
                    ttype = 'credit' if amt >= 0 else 'debit'
                    cleared = current.get('C', '').strip().upper() in ('*', 'X', 'R')
                    raw_cat = current.get('L', '')
                    # Strip transfer brackets — "[Savings]" becomes "Savings"
                    if raw_cat.startswith('[') and raw_cat.endswith(']'):
                        raw_cat = raw_cat[1:-1]
                    mapped_cat = normalize_qif_category(raw_cat) if raw_cat else ''
                    rich = parse_rich_description(description)
                    rec = {
                        'date':         date.isoformat(),
                        'description':  description,
                        'amount':       abs(amt),
                        'type':         ttype,
                        'category':     mapped_cat or auto_category(description, rich.get('mcc', '') or ''),
                        'raw_category': raw_cat,
                        'bank_category': raw_cat if mapped_cat else '',   # item 98 N1: the file's label filed it
                        'cleared':      cleared,
                        'merchant':     rich['merchant'],
                        'mcc':          rich['mcc'],
                        'card_last4':   rich['card_last4'],
                        'posted_date':  date.isoformat(),
                        'source':       'qif',
                    }
                    if rich['true_date']:
                        rec['date'] = rich['true_date']
                    rec['_acct'] = section
                    records.append(rec)
                else:
                    skipped += 1
            current = {}
            continue
        # Field line: first char is the code, rest is the value
        code = line[0]
        value = line[1:].strip()
        current[code] = value

    if skipped:
        warnings.append(f'Skipped {skipped} QIF transactions with missing date or amount')

    accts = list(dict.fromkeys(r['_acct'] for r in records))      # A9: in file order
    if len(accts) > 1:
        records = [r for r in records if r['_acct'] == accts[0]]
        # the names are the file's own text, and the preview shows warnings as HTML - letters, digits and spaces only
        named = ', '.join(re.sub(r'[^\w .-]', '', a)[:40].strip() or 'unnamed' for a in accts)
        warnings.append(f'This file holds {len(accts)} accounts ({named}). '
                        f'Only the first is shown - import each account\'s file separately.')
    for r in records:
        r.pop('_acct', None)

    return records, 'Quicken QIF', warnings


# ── Public API ─────────────────────────────────────────────────────────────

def detect_and_parse(text: str, filename: str = ''):
    """
    Detect the file format and parse transactions.

    Returns: (records, bank_name, warnings)
    """
    warnings = []

    # Normalize line endings and strip BOM
    text = text.lstrip('\ufeff')

    # ── Format detection by content shape, not by file extension. The
    # extension might lie (a .txt holding CSV, a .csv that's actually OFX)
    # but the content signature is reliable.
    head = text[:200].lstrip().upper()
    if head.startswith('OFXHEADER:') or head.startswith('<OFX>') or '<?XML' in head[:50] and '<OFX>' in text[:600].upper():
        return _parse_ofx(text, warnings)
    if head.startswith(('!TYPE:', '!OPTION:', '!ACCOUNT', '!CLEAR:')):     # QA 2026-11-11 A9
        return _parse_qif(text, warnings)

    # Fall through to CSV (with .txt aliasing — they're identical to the parser)
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(c.strip() for c in r)]

    if not rows:
        return [], 'Unknown', ['File appears to be empty']

    header_row, header_idx = _find_header_row(rows)

    if header_row is not None:
        headers_lower = {c.strip().lower() for c in header_row}
        data_rows = rows[header_idx + 1:]

        sig = _match_signature(headers_lower)
        if sig:
            records = _parse_with_signature(data_rows, header_row, sig, warnings)
            return records, sig['name'], warnings

        records = _parse_generic(data_rows, header_row, warnings)
        bank = 'Generic CSV'
        if not records:
            warnings.append('Could not recognize column layout — try a different export format')
        return records, bank, warnings

    # No recognizable header — try Wells Fargo's headerless layout
    if _looks_like_wells_fargo(rows):
        records = _parse_wells_fargo(rows, warnings)
        return records, 'Wells Fargo', warnings

    return [], 'Unknown', ['Could not detect a date/description header row in this file']


def get_category_summary(records) -> dict:
    """Returns { category_name: count } for the category breakdown UI."""
    summary = {}
    for r in records:
        cat = r.get('category', 'Other') or 'Other'
        summary[cat] = summary.get(cat, 0) + 1
    return summary


# The `via` kept on the category changes refile_untouched_other makes (TransactionCorrection), from the upgrade or the
# route alike: the rules' word, not the person's - so neither its next run nor money_kind's X2 reads them as hand-filed
REFILE_VIA = 'refile_untouched_other'


def refile_untouched_other(session, apply=False, everywhere=False, only=None):
    """QA 2026-11-13 X6: lines an older importer filed that today's rules (auto_category, the page's same words) file
    elsewhere - 2.0.1 left a family's 131 paychecks ($300k), HSA contributions, car loan payments and rent in Other.
    A pure function over the record, for the one-time upgrade recalculation (and the Tidy card).

    Never moved: a line the person filed themselves (any category change kept beside it - TransactionCorrection - other
    than one this function made - REFILE_VIA - so item 6's "apply to past" counts as theirs); a line one of the person's
    import rules matches (import_rules_json, merchant else description, contains / starts with, direction kept - their
    rule, not the importer's); a charge to an income leaf; a move to Other, to a parent with leaves, or to a disabled
    spending leaf. `everywhere` also takes lines in other categories, but only ones that came in after corrections were
    kept (corrections_kept_since): an older one's hand change left no trace. Lines in Other are taken either way.

    `only` (category names) keeps just the lines going to those. apply=True sets the categories (flushed, not
    committed - the caller commits, backs up, logs).
    -> {'rows': [(id, old category, new category, amount)], 'count', 'total', 'mine', 'mine_total', 'ruled',
        'untraced_skipped', 'moved'}"""
    import json
    from core.database import AppSetting, Category, Transaction, TransactionCorrection
    cats = session.query(Category).all()
    by_id = {c.id: c for c in cats}
    has_kids = {c.parent_id for c in cats if c.parent_id}
    by_name = {c.name: c for c in cats if (c.is_enabled is not False or c.type == 'income') and c.id not in has_kids}
    other = {c.id for c in cats if c.name == 'Other'}

    def setting(key):
        row = session.query(AppSetting).filter_by(key=key).first()
        return row.value if row and row.value else None
    try:
        rules = [r for r in json.loads(setting('import_rules_json') or '[]') if isinstance(r, dict) and r.get('value')]
    except (TypeError, ValueError):
        rules = []
    try:
        since = datetime.fromisoformat(setting('corrections_kept_since')) if setting('corrections_kept_since') else None
    except ValueError:
        since = None

    def ruled(t):
        k = ((t.merchant or '').strip() or (t.description or '')).lower()
        for r in rules:
            if r.get('direction') in ('credit', 'debit') and r['direction'] != t.type:
                continue
            v = str(r['value']).lower()
            if (k.startswith(v) if r.get('type') == 'startsWith' else v in k):
                return True
        return False

    empty = {'rows': [], 'count': 0, 'total': 0.0, 'mine': 0, 'mine_total': 0.0, 'ruled': 0, 'untraced_skipped': 0,
             'moved': 0}
    q = session.query(Transaction)
    if not everywhere:
        if not other:
            return empty
        q = q.filter(Transaction.category_id.in_(other))
    hits, n_ruled, n_untraced = [], 0, 0
    for t in q.order_by(Transaction.date, Transaction.id).all():
        src = by_id.get(t.category_id)
        to = by_name.get(auto_category(t.description or '', t.mcc or ''))
        if not to or to.name == 'Other' or (src and to.id == src.id):
            continue
        if to.type == 'income' and t.type != 'credit':
            continue
        if src and src.id not in other and (since is None or not t.created_at or t.created_at < since):
            n_untraced += 1
            continue
        if ruled(t):
            n_ruled += 1
            continue
        hits.append((t, src, to))
    ids, mine = [t.id for t, _, _ in hits], set()
    for i in range(0, len(ids), 500):
        mine |= {r[0] for r in session.query(TransactionCorrection.transaction_id).filter(
            TransactionCorrection.transaction_id.in_(ids[i:i + 500]), TransactionCorrection.field == 'category',
            TransactionCorrection.via != REFILE_VIA).distinct().all()}
    take = [(t, s, c) for t, s, c in hits if t.id not in mine and (not only or c.name in only)]
    out = {**empty, 'rows': [(t.id, s.name if s else None, c.name, round(float(t.amount or 0), 2)) for t, s, c in take],
           'count': len(take), 'total': round(sum(abs(float(t.amount or 0)) for t, _, _ in take), 2),
           'mine': len(mine), 'mine_total': round(sum(abs(float(t.amount or 0)) for t, _, _ in hits if t.id in mine), 2),
           'ruled': n_ruled, 'untraced_skipped': n_untraced}
    if apply:
        last = session.query(TransactionCorrection.id).order_by(TransactionCorrection.id.desc()).first()
        for t, _, c in take:
            t.category_id = c.id
        session.flush()
        moved = [t.id for t, _, _ in take]
        for i in range(0, len(moved), 500):
            session.query(TransactionCorrection).filter(
                TransactionCorrection.id > (last[0] if last else 0), TransactionCorrection.field == 'category',
                TransactionCorrection.transaction_id.in_(moved[i:i + 500])).update({'via': REFILE_VIA}, synchronize_session=False)
        out['moved'] = len(take)
    return out
