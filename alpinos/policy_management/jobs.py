"""Employee Policy Management: scheduled processing (hooks.scheduler_events).

Daily, just after midnight: versions whose Effective From has come become applicable (records and
deadlines, 4.7 / PM-009; the announcement went out on publishing, so only people new to the
policy since then are emailed), then deadlines that passed turn Overdue and the
overdue emails go out (PM-034). Holidays never postpone any of it (6.7, PM-086).
Hourly: email results are read back from the Email Queue and failures retried (PM-049).
"""

import frappe
from frappe.utils import getdate, nowdate

from alpinos.policy_management import engine, notify


def run_daily():
	today = getdate(nowdate())
	for name in frappe.get_all(
		"Company Policy Version",
		filters={"status": "Scheduled", "effective_from": ["<=", today]},
		order_by="effective_from asc, version_no asc",
		pluck="name",
	):
		try:
			engine.activate_version(name)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Policy version {name} could not become applicable")
	if engine.rollout_done():
		notify.dispatch_announcements()
		notify.process_overdue()
	frappe.db.commit()


def run_hourly():
	if not engine.rollout_done():
		return
	notify.refresh_email_statuses()
	frappe.db.commit()
