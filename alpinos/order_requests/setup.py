"""Run on every migrate: the AFR download fields on Sales Order / Pick List and the
Order Request Bot (spec Sections 12, 15)."""

import frappe


def after_migrate():
	from alpinos.order_requests import afr, notify

	for step in (afr.setup, notify.setup):
		try:
			step()
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"Order requests setup: {step.__module__}.{step.__name__}")
