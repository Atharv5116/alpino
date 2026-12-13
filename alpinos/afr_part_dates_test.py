"""Accounts Format Report: each part of a Partial PO order shows on its own dispatch day, and
is hidden only once ITS invoice is fetched (SOR-2627-07969, 12 Dec 2026). TEST sites only;
rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.afr_part_dates_test.run
"""

import frappe
from frappe.utils import cint

R = []
D1, D2 = "2031-01-10", "2031-01-12"   # days no real order uses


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


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	try:
		_run()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	passed = sum(1 for r in R if r[0] == "PASS")
	print(f"{passed}/{len(R)} passed")
	return passed == len(R)


def _rows(so, day, show_all=0):
	from alpinos.alpinos_development.report.accounts_format_report.accounts_format_report import execute

	data = execute({"from_date": day, "to_date": day, "sales_order": so, "show_all": show_all})[1]
	return sorted({(r.get("sales_order_id"), r.get("dispatch_date"), r.get("invoice_no") or "") for r in data})


def _copy_pick_list(src, day, invoice_no):
	"""A second submitted Pick List of the same order: the same rows, its own day."""
	pl = frappe.get_doc("Pick List", src)
	new = frappe.copy_doc(pl)
	new.name = "TEST-AFR-" + frappe.generate_hash(length=6)
	new.docstatus = 1
	new.custom_dispatch_date = day
	new.custom_invoice_no = invoice_no
	new.creation = frappe.utils.add_to_date(pl.creation, minutes=5)
	new.db_insert()
	for row in pl.locations:
		child = frappe.copy_doc(row)
		child.name = frappe.generate_hash(length=10)
		child.parent = new.name
		child.docstatus = 1
		child.db_insert()
	return new.name


def _run():
	so = frappe.db.sql(
		"""
		SELECT s.name, pl.name pl FROM `tabSales Order` s
		JOIN `tabPick List` pl ON pl.custom_sales_order_id = s.name AND pl.docstatus = 1
		WHERE s.docstatus = 1 AND IFNULL(s.custom_rl_no_invoice, 0) = 0 AND IFNULL(s.custom_only_invoice, 0) = 0
			AND (SELECT COUNT(*) FROM `tabPick List` x WHERE x.custom_sales_order_id = s.name AND x.docstatus < 2) = 1
		ORDER BY s.creation DESC LIMIT 1
		""",
		as_dict=True,
	)
	if not so:
		R.append(("FAIL", "a submitted order with one Pick List exists on this site", ""))
		return
	name, pl1 = so[0].name, so[0].pl
	frappe.db.set_value("Sales Order", name, {"custom_partial_order_allowed": 1, "custom_dispatch_date": D1,
		"custom_invoice_no": "", "custom_invoice_pdf": ""}, update_modified=False)
	frappe.db.set_value("Pick List", pl1, {"custom_dispatch_date": D1, "custom_invoice_no": ""}, update_modified=False)

	check("one Pick List: the order shows on its day, as before",
		lambda: _assert(_rows(name, D1) and all(r[1] == "10-01-2031" for r in _rows(name, D1)), _rows(name, D1)))

	# part 1 goes out on D1 and is invoiced (order's number + PDF); the rest moves to D2
	frappe.db.set_value("Sales Order", name, {"custom_dispatch_date": D2, "custom_invoice_no": "INV-T1",
		"custom_invoice_pdf": "/private/files/INV-T1.pdf"}, update_modified=False)

	check("the order moved on: part 1 still shows on its own day (Show All)",
		lambda: _assert(_rows(name, D1, 1) == [(name, "10-01-2031", "INV-T1")], _rows(name, D1, 1)))
	check("part 1 is not shown on the order's new day",
		lambda: _assert(_rows(name, D2, 1) == [], _rows(name, D2, 1)))
	check("part 1's invoice is fetched: hidden without Show All",
		lambda: _assert(_rows(name, D1) == [], _rows(name, D1)))

	# part 2 on D2, made after the invoice: its Pick List fetched the order's number
	pl2 = _copy_pick_list(pl1, D2, "INV-T1")
	ref2 = name + "/2"
	# Change & Cancellation spec 16.5: once the order is in parts, part 1 reads /1 as well
	ref1 = name + "/1"
	check("part 2 shows on its day, without the order's invoice number",
		lambda: _assert(_rows(name, D2) == [(ref2, "12-01-2031", "")], _rows(name, D2)))
	check("part 1 keeps its invoice and its day once part 2 exists",
		lambda: _assert(_rows(name, D1, 1) == [(ref1, "10-01-2031", "INV-T1")], _rows(name, D1, 1)))

	# part 2 gets its own invoice; until its PDF is fetched it stays in the default view
	frappe.db.set_value("Pick List", pl2, "custom_invoice_no", "INV-T2", update_modified=False)
	check("part 2 with its own invoice, PDF not fetched yet: still shown",
		lambda: _assert(_rows(name, D2) == [(ref2, "12-01-2031", "INV-T2")], _rows(name, D2)))
	frappe.get_doc({"doctype": "File", "name": "TESTAFR" + frappe.generate_hash(length=6), "file_name": "INV-T2.pdf",
		"file_url": "/private/files/INV-T2.pdf", "is_private": 1, "attached_to_doctype": "Sales Order",
		"attached_to_name": name}).db_insert()
	check("part 2's PDF fetched: hidden without Show All, shown with it",
		lambda: (_assert(_rows(name, D2) == [], _rows(name, D2)),
			_assert(_rows(name, D2, 1) == [(ref2, "12-01-2031", "INV-T2")], _rows(name, D2, 1))))
	check("a range over both days shows both parts on their own days (Show All)", lambda: _assert(
		sorted({(r.get("sales_order_id"), r.get("dispatch_date")) for r in __import__(
			"alpinos.alpinos_development.report.accounts_format_report.accounts_format_report", fromlist=["execute"]
		).execute({"from_date": D1, "to_date": D2, "sales_order": name, "show_all": 1})[1]})
		== [(ref1, "10-01-2031"), (ref2, "12-01-2031")]))
