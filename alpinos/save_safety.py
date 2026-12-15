"""A save is either kept or reported as failed, and an alert never decides which.

On 11 Dec 2026 a Sales Order import logged two orders as SOR-2627-08678. Submitting the
first one wrote the bell alerts of the warehouse users inside the order's own transaction.
Another save held the same users' rows, and the database broke the deadlock by undoing the
order's whole transaction, not just the alert. The alert code logged the error and carried
on, so the import said Success, the number was free again and the next order took it.

Two rules follow, and both live here:

- Alerts (bell and Raven) are handed to a background job once the save is committed. They
  hold no locks while the order is being saved, and they are dropped with it if it fails.
- Code that tolerates an error during a save calls `raise_if_undone` first. After a deadlock
  there is no save left to carry on with, so that error must reach the user. Carrying on is
  worse than it looks: the connection has left its transaction, so whatever is written next
  is stored at once and no later rollback removes it. `check_saved` is the net under that.
"""

import time

import frappe
from frappe import _

#: 1213 deadlock, 1020 record changed since last read. For both the database has undone the
#: whole transaction by the time the error arrives, not only the statement that failed.
UNDONE_CODES = (1213, 1020)

ALERT_TRIES = 3


class SaveUndoneError(frappe.ValidationError):
	"""The database undid everything this save had written."""


# ---------------------------------------------------------------------------
# A save the database undid
# ---------------------------------------------------------------------------
def save_was_undone(error):
	"""True when `error`, or the database error it wraps, means the transaction is gone."""
	seen = set()
	while error is not None and id(error) not in seen:
		seen.add(id(error))
		if isinstance(error, (SaveUndoneError, frappe.QueryDeadlockError)):
			return True
		args = getattr(error, "args", None) or (None,)
		if isinstance(error, (frappe.db.OperationalError, frappe.db.InternalError)) and args[0] in UNDONE_CODES:
			return True
		error = args[0] if isinstance(args[0], BaseException) else error.__cause__
	return False


def raise_if_undone(error):
	"""Call first in an `except` that would otherwise log `error` and let the save go on."""
	if save_was_undone(error):
		_throw_undone()


def _throw_undone():
	frappe.throw(
		_("This was not saved, because another save was changing the same records at the same moment. Please try again."),
		SaveUndoneError,
	)


def check_saved(doc, method=None):
	"""Last hook of a Sales Order, Pick List or Delivery Note step: the record must be in the
	database as this step wrote it. Catches a lost save whose error was hidden somewhere else,
	before Data Import logs it as Success or the user is told it went through."""
	if frappe.db.get_value(doc.doctype, doc.name, "docstatus") != doc.docstatus:
		_throw_undone()


# ---------------------------------------------------------------------------
# Alerts, after the save
# ---------------------------------------------------------------------------
def alert_after_save(users, text, doctype=None, docname=None, bell=True, raven_link=True):
	"""Alert `users` once the current save is committed: a Raven message each and, with
	`bell`, a bell notification. Nothing is sent if the save fails."""
	users = [u for u in users or [] if u]
	if not users:
		return
	alert = frappe._dict(
		no=alert_mark() + 1,
		dropped=False,
		message={
			"users": users,
			"text": text,
			"doctype": doctype or "",
			"docname": docname or "",
			"bell": bell,
			"raven_link": raven_link,
		},
	)
	frappe.flags.alert_no = alert.no
	frappe.flags.alerts_waiting = [*(frappe.flags.alerts_waiting or []), alert]
	frappe.db.after_commit.add(lambda: _hand_over(alert))


def alert_mark():
	"""Where the waiting alerts stand now; see `drop_alerts_after`."""
	return frappe.flags.alert_no or 0


def drop_alerts_after(mark):
	"""Rolling back to a savepoint undoes the records but not their waiting alerts. Take the
	mark with the savepoint and drop what came after it."""
	for alert in frappe.flags.alerts_waiting or []:
		if alert.no > mark:
			alert.dropped = True


def _hand_over(alert):
	frappe.flags.alerts_waiting = [a for a in frappe.flags.alerts_waiting or [] if a.no > alert.no]
	if alert.dropped:
		return
	try:
		frappe.enqueue(
			"alpinos.save_safety.deliver",
			queue="short",
			now=bool(frappe.flags.in_test or frappe.flags.alerts_now),
			**alert.message,
		)
	except Exception:
		# The record is already saved: an alert that cannot be queued must not turn that into
		# a failure (Data Import would log the order as Failed and import it twice).
		frappe.log_error(title="Alert not sent", message=frappe.get_traceback())
		frappe.db.commit()


def deliver(users, text, doctype="", docname="", bell=True, raven_link=True):
	"""Background job. Each alert is a save of its own, so one that fails stops no other."""
	if doctype and docname and not frappe.db.exists(doctype, docname):
		return  # deleted since
	from alpinos.raven_notifications import _get_bot

	if bell:
		for user in users:
			_send_one("SO notification (bell) failed", lambda: _bell(user, text, doctype, docname))
	bot = _get_bot()
	if not bot:
		return
	link = {"link_doctype": doctype, "link_document": docname} if raven_link and doctype and docname else {}
	for user in users:
		_send_one("Raven approval DM", lambda: bot.send_direct_message(user, text=text, **link))


def _bell(user, text, doctype, docname):
	frappe.get_doc({
		"doctype": "Notification Log",
		"for_user": user,
		"subject": text,
		"type": "Alert",
		"document_type": doctype,
		"document_name": docname,
	}).insert(ignore_permissions=True)


def _send_one(title, send):
	for attempt in range(1, ALERT_TRIES + 1):
		try:
			send()
			frappe.db.commit()
			return
		except Exception as e:
			error = frappe.get_traceback()
			frappe.db.rollback()
			if attempt < ALERT_TRIES and (save_was_undone(e) or isinstance(e, frappe.QueryTimeoutError)):
				time.sleep(0.3 * attempt)
				continue
			frappe.log_error(title=title, message=error)
			frappe.db.commit()
			return
