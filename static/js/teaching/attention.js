/*
 * Needs attention: the rules, with no page in them (DASHBOARD_SUMMARY_ATTENTION.md,
 * ruled 2026-09-27, authorised 2026-09-30).
 *
 * Teaching layer: absent from an LTS bundle by path. Pure functions, so the
 * gate can run them in Node (s131) exactly as the page does.
 *
 * Rob's rule, exactly: usage never creates, ranks, or implies an attention
 * item; an attention item requires evidence about the user's finances. So
 * every item here is a dated fact from the record, with its source and a way
 * to resolve it, and there are exactly three kinds (ruling 4). A new kind is a
 * ruled addition, never something code invents - build() refuses any other.
 */
(function (root) {
  'use strict';

  var KINDS = ['payment_due', 'import_stale', 'blocked_conclusion', 'date_ends',    // date_ends: item 73 Y2, ruled 2026-10-10
               'fsa_deadline',                                                     // item 86 F5, ruled 2026-10-14
               'bill_due',                                                         // item 94 L6, ruled 2026-10-19
               'two_accounts',                                                     // item 107 D6 (a), ruled 2026-10-21
               'backup_due',                                                       // the backup reminder, Rob 2026-10-22
               'own_move',
               'unknown_deposit',                                                  // Rob 2026-11-18, after item 119 slice 2
               'debt_past_end'];                                                   // item 119 R9 (a), ruled 2026-11-19                                                 // Rob 2026-11-18, after item 119 slice 2                                                        // item 111 X3, ruled 2026-10-26
  var DUE_WITHIN_DAYS = 7;                                  // ruling 4

  function _iso(d) {
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }

  // The next due date on or after today, for a day-of-month (clamped to short months).
  function _nextDue(day, today) {
    function at(y, m) {
      var last = new Date(y, m + 1, 0).getDate();
      return new Date(y, m, Math.min(day, last));
    }
    var t = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    var d = at(t.getFullYear(), t.getMonth());
    if (d < t) d = at(t.getFullYear(), t.getMonth() + 1);
    return d;
  }

  /* Kind 1: a payment due within seven days and not yet paid.
   * `cards` [{id, name, dueDay, minimum}] - the debt record; `isPaid(card, 'YYYY-MM')` - the record's own
   * paid-this-month test (app.js _debtPaidThisMonth). A card with no due day has no date to be due on. */
  function paymentsDue(cards, today, isPaid) {
    var t = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    var out = [];
    (cards || []).forEach(function (c) {
      var day = parseInt(c.dueDay, 10);
      if (!day) return;
      var due = _nextDue(day, t);
      var days = Math.round((due - t) / 86400000);
      if (days < 0 || days > DUE_WITHIN_DAYS) return;
      var month = _iso(due).slice(0, 7);
      if (isPaid(c, month)) return;
      var amount = parseFloat(c.minimum) || 0;
      out.push({ kind: 'payment_due', subject: String(c.id), title: c.name, amount: amount,
                 due: _iso(due), days: days, fact: _iso(due) + '|' + amount.toFixed(2) });
    });
    return out;
  }

  /* Kind 2: an account not imported for three weeks - the server's measured list (stale_imports). */
  function importsStale(stale) {
    return (stale || []).map(function (s) {
      return { kind: 'import_stale', subject: String(s.account_id), title: s.account,
               last_import: s.last_import, days: s.days, fact: s.last_import };
    });
  }

  /* Kind 3: a conclusion blocked by missing data - app.js _computeClaimConfidence's own 'insufficient'
   * claims. Completeness first: with no transactions at all there is no record to be incomplete, and the
   * dashboard's empty state speaks instead. */
  function blockedConclusions(conf, hasRecord) {
    if (!hasRecord || !conf || !conf.claims) return [];
    return Object.keys(conf.claims).map(function (k) { return conf.claims[k]; })
      .filter(function (c) { return c && c.status === 'insufficient'; })
      .map(function (c) {
        // What is missing, named: the checks that failed, each with the record's own words.
        var missing = (c.checks || []).filter(function (k) { return k.state === 'fail'; })
          .map(function (k) { return k.label + ': ' + k.detail; });
        return { kind: 'blocked_conclusion', subject: String(c.claim || c.label), title: c.label,
                 missing: missing, fact: missing.join('; ') };
      });
  }

  /* Kind 4 (item 73 Y2): a trial's end, a return or a cancel-by date the person kept from a receipt, from seven
   * days before. `rows` [{id, merchant, kind, date, price_after, every, done}] - the person's own kept dates. */
  function datesEnding(rows, today) {
    var t = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    var out = [];
    (rows || []).forEach(function (r) {
      if (r.done || !r.date) return;
      var p = String(r.date).split('-').map(Number);
      var d = new Date(p[0], p[1] - 1, p[2]);
      var days = Math.round((d - t) / 86400000);
      if (days < 0 || days > DUE_WITHIN_DAYS) return;
      out.push({ kind: 'date_ends', subject: String(r.id), title: r.merchant, what: r.kind, due: r.date, days: days,
                 price_after: r.price_after, every: r.every, rowId: r.id, fact: r.kind + '|' + r.date });
    });
    return out;
  }

  /* Kind 5 (item 86 F5): FSA money at risk, from 60 days before the plan's deadline. `rows` - the server's
   * /api/accounts/hsa-fsa `attention` list, built only from terms the person entered (never a guessed deadline). */
  function fsaDeadlines(rows) {
    return (rows || []).map(function (r) {
      return { kind: 'fsa_deadline', subject: String(r.account_id), title: r.account, due: r.deadline, days: r.days,
               at_risk: r.at_risk, sentence: r.sentence, fact: r.deadline + '|' + Number(r.at_risk).toFixed(2) };
    });
  }

  /* Kind 6 (item 94 L6): a medical bill whose payment in full would leave savings below the reserve or the stability
   * floor, or that can't be paid in full from what's on record - never because of its size. `rows` - the server's
   * /api/medical-bills `attention` list, from the statements the person typed in. */
  function billsDue(rows) {
    return (rows || []).map(function (r) {
      return { kind: 'bill_due', subject: String(r.subject), title: r.title, due: r.due, days: r.days, owed: r.owed,
               sentence: r.sentence, fact: r.fact };
    });
  }

  /* Kind 7 (item 107 D6 (a)): the same payee at the same amount paid from two of the person's accounts in the same
   * month, from the second such month within three. `rows` - the server's /api/two-accounts `attention` list; its words
   * are the server's fixed words (D7). Its Dismiss is "not now" for 60 days, kept by the server (D8), so the
   * fingerprint is the pair, not the month. */
  function twoAccounts(rows) {
    return (rows || []).map(function (r) {
      return { kind: 'two_accounts', subject: String(r.pair), title: r.title, pair: r.pair, state: r.state,
               sentence: r.sentence, source: r.source, label: r.label, search: r.search, fact: r.fact };
    });
  }

  /* Kind 8 (Rob 2026-10-22, after Quicken's): a backup is due - the last one is as old as the person chose (7 days unless
   * they changed it) and records were added since, or there has never been one and the record holds transactions.
   * `rows` - the server's /api/backup/reminder `attention` list. Its "Remind me later" rests it for three days, kept by
   * the server, so it has no Dismiss of its own. */
  function backupDue(rows) {
    return (rows || []).map(function (r) {
      return { kind: 'backup_due', subject: 'backup', last: r.last, days: r.days, transactions: r.transactions,
               other: r.other, fact: r.fact };
    });
  }

  /* Kind 9 (item 111 X3): the same amount left one of the person's accounts and reached another within three days.
   * Asked once per pair; until answered it is counted as a move (X3 (a)). `rows` - the server's /api/own-moves
   * `attention` list, in the server's fixed words. */
  function ownMoves(rows) {
    return (rows || []).map(function (r) {
      return { kind: 'own_move', subject: String(r.pair), pair: r.pair, title: r.title, sentence: r.sentence,
               source: r.source, label: r.label, fact: r.fact };
    });
  }

  /* Kind 10 (Rob 2026-11-18): a deposit nothing on record places - counted as neither income nor money back until the
   * person says. `rows` - the server's /api/deposits `attention` list, in the server's fixed words. */
  function unknownDeposits(rows) {
    return (rows || []).map(function (r) {
      return { kind: 'unknown_deposit', subject: String(r.id), id: r.id, title: r.title, sentence: r.sentence,
               source: r.source, label: r.label, fact: r.fact, answers: r.answers || ['refund', 'income', 'move'] };
    });
  }

  /* Kind 11 (item 119 R9 a, ruled 2026-11-19): a debt whose end date has passed and still shows a balance. Net worth
   * counts it until the person says it is paid off. `rows` - [{id, name, endDate, amount}], from the Debt page's
   * records; `today` - YYYY-MM-DD. */
  function debtsPastEnd(rows, today) {
    today = today || _iso(new Date());
    return (rows || []).filter(function (r) { return r.endDate && r.endDate < today && r.amount > 0.005; })
      .map(function (r) {
        return { kind: 'debt_past_end', subject: String(r.id), id: r.id, title: r.name || 'A debt', endDate: r.endDate,
                 amount: r.amount, fact: r.endDate + ':' + r.amount.toFixed(2) };
      });
  }

  function fingerprint(item) {
    return item.kind + '|' + item.subject + '|' + item.fact;
  }

  /* The list: the three kinds, less what the user dismissed while its fact stood. Ordered by kind and
   * then by the fact's own urgency (days to due; days since import) - never by anything the user did. */
  function build(parts, dismissed) {
    var gone = {};
    (dismissed || []).forEach(function (f) { gone[f] = true; });
    var items = [].concat(parts.payments || [], parts.imports || [], parts.blocked || [], parts.dates || [],
                          parts.fsa || [], parts.bills || [], parts.twoAccounts || [], parts.backup || [],
                          parts.ownMoves || [], parts.unknownDeposits || [], parts.debtsPastEnd || []);
    items.forEach(function (i) {
      if (KINDS.indexOf(i.kind) < 0) throw new Error('attention: "' + i.kind + '" is not a ruled kind');
    });
    return items.filter(function (i) { return !gone[fingerprint(i)]; }).sort(function (a, b) {
      var k = KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind);
      if (k) return k;
      if (a.kind === 'payment_due' || a.kind === 'date_ends' || a.kind === 'fsa_deadline' || a.kind === 'bill_due') return a.days - b.days;
      if (a.kind === 'import_stale') return b.days - a.days;
      return 0;
    });
  }

  var api = { KINDS: KINDS, DUE_WITHIN_DAYS: DUE_WITHIN_DAYS, paymentsDue: paymentsDue, datesEnding: datesEnding,
              importsStale: importsStale, blockedConclusions: blockedConclusions, fsaDeadlines: fsaDeadlines, billsDue: billsDue,
              twoAccounts: twoAccounts, backupDue: backupDue, ownMoves: ownMoves, unknownDeposits: unknownDeposits, debtsPastEnd: debtsPastEnd,
              fingerprint: fingerprint, build: build };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root && root.GWTeaching) root.GWTeaching.register('attention', api);
})(typeof window !== 'undefined' ? window : null);
