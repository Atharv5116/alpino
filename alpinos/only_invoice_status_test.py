"""Changes(HP) #108: an Only Invoice order keeps its status through the migrate recompute. TEST sites only.

Run:  bench --site <test site> execute alpinos.only_invoice_status_test.run

Everything is rolled back: real orders are read, flags are set inside a savepoint.
"""

import frappe

from alpinos import workflow_engine as WE
from alpinos.only_invoice import STATUS as ONLY_INVOICE

R = []


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)))
	except Exception as e:
		R.append(("ERR ", label, f"{type(e).__name__}: {e}"))


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def _one(sql):
	rows = frappe.db.sql(sql)
	return rows[0][0] if rows else None


def run():
	R.clear()
	frappe.set_user("Administrator")
	# a submitted order with no Pick List, no Delivery Note and nothing that pins its status
	so = _one(
		"""SELECT so.name FROM `tabSales Order` so
		WHERE so.docstatus = 1 AND IFNULL(so.custom_force_closed, 0) = 0
			AND IFNULL(so.custom_workflow_status, '') NOT IN ('Rejected', 'Completed')
			AND NOT EXISTS (SELECT 1 FROM `tabPick List` p WHERE p.custom_sales_order_id = so.name)
			AND NOT EXISTS (SELECT 1 FROM `tabDelivery Note` d WHERE d.custom_sales_order_id = so.name)
		ORDER BY so.creation DESC LIMIT 1"""
	)

	def _flagged(dispatch_date):
		def fn():
			_assert(so, "no unpicked submitted order on this site")
			frappe.db.savepoint("oi_status")
			try:
				frappe.db.set_value(
					"Sales Order", so,
					{"custom_only_invoice": 1, "custom_workflow_status": ONLY_INVOICE, "custom_dispatch_date": dispatch_date},
					update_modified=False,
				)
				got = WE._recompute_so_status(so)
				_assert(got == ONLY_INVOICE, f"{so} dispatch {dispatch_date}: {got}")
			finally:
				frappe.db.rollback(save_point="oi_status")

		return fn

	check("Only Invoice, dispatch date in the future: stays Only Invoice (was Warehouse Approval Pending)",
		_flagged(frappe.utils.add_days(frappe.utils.today(), 1)))
	check("Only Invoice, dispatch date today or past: stays Only Invoice (was Today's Dispatch)",
		_flagged(frappe.utils.add_days(frappe.utils.today(), -3)))

	def _not_flagged():
		_assert(so, "no unpicked submitted order on this site")
		frappe.db.savepoint("oi_plain")
		try:
			frappe.db.set_value("Sales Order", so, "custom_only_invoice", 0, update_modified=False)
			got = WE._recompute_so_status(so)
			_assert(got != ONLY_INVOICE, f"{so}: an ordinary order became {got}")
		finally:
			frappe.db.rollback(save_point="oi_plain")

	check("an ordinary order is not made Only Invoice", _not_flagged)

	def _cancelled():
		c = _one("SELECT name FROM `tabSales Order` WHERE docstatus = 2 ORDER BY creation DESC LIMIT 1")
		_assert(c, "no cancelled order on this site")
		frappe.db.savepoint("oi_cancel")
		try:
			frappe.db.set_value("Sales Order", c, "custom_only_invoice", 1, update_modified=False)
			_assert(WE._recompute_so_status(c) == WE.SO_CANCELLED, "a cancelled Only Invoice order is not Cancelled")
		finally:
			frappe.db.rollback(save_point="oi_cancel")

	check("a cancelled Only Invoice order stays Cancelled", _cancelled)

	def _real():
		rows = frappe.get_all("Sales Order", {"docstatus": 1, "custom_only_invoice": 1}, pluck="name")
		bad = {s: WE._recompute_so_status(s) for s in rows}
		bad = {s: v for s, v in bad.items() if v != ONLY_INVOICE}
		_assert(not bad, f"recompute gives: {bad}")

	check("every submitted Only Invoice order on this site recomputes to Only Invoice", _real)

	frappe.db.rollback()
	for status, label, err in R:
		print(f"[{status}] {label} {err}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")
	return R
