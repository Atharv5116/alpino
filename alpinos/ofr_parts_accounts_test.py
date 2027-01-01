"""Order Fulfilment Report's Accounts View and the Daily Report: each part of an order dispatched
in parts is on its own dispatch day, with its own invoice and PDF, Pending or Total by itself;
Delink also removes a later part's own PDF (SOR-2627-07969, 12 Dec 2026). An order with one
Pick List behaves as before. TEST sites only; rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.ofr_parts_accounts_test.run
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


def _eq(got, want):
	_assert(got == want, f"got {got!r}, want {want!r}")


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


def _view(day_from, day_to=None, **kw):
	from alpinos.ofr_accounts import get_accounts_view

	return get_accounts_view(dispatch_from=day_from, dispatch_to=day_to or day_from, page_length=500, **kw)


def _rows(so, day_from, day_to=None, **kw):
	"""(reference, pick list, day, invoice, pdf, linked) of the order's rows in the view."""
	return sorted(
		(r.get("reference") or r["sales_order"], r["pick_list"], str(r["dispatch_date"]),
			r["invoice_no"], r["invoice_pdf"], cint(r["linked"]))
		for r in _view(day_from, day_to, **kw)["rows"] if r["sales_order"] == so
	)


def _counts(day_from, day_to=None):
	c = _view(day_from, day_to)["counts"]
	return (c["pending"], c["total"])


def _daily(so, day_from, day_to=None):
	"""The order's Pick List columns in the Daily Report."""
	from alpinos.daily_report import get_daily_report

	data = get_daily_report(day_from, day_to or day_from)
	return sorted(c["pick_list"] for b in data["blocks"] for c in b["columns"] if c["sales_order"] == so)


def _copy_pick_list(src, day, invoice_no):
	"""A second submitted Pick List of the same order: the same rows, its own day."""
	pl = frappe.get_doc("Pick List", src)
	new = frappe.copy_doc(pl)
	new.name = "TEST-OFR-" + frappe.generate_hash(length=6)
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


def _file(so, invoice_no):
	"""The invoice PDF the sync attaches to the order under this invoice number."""
	doc = frappe.get_doc({"doctype": "File", "name": "TESTOFR" + frappe.generate_hash(length=6),
		"file_name": f"{invoice_no}.pdf", "file_url": f"/private/files/{invoice_no}.pdf", "is_private": 1,
		"attached_to_doctype": "Sales Order", "attached_to_name": so})
	doc.db_insert()
	return doc.name, doc.file_url


def _run():
	# two real submitted orders with one Pick List each, of a Customer Type the Daily Report knows
	# (not the very newest, which other suites take)
	found = frappe.db.sql(
		"""
		SELECT s.name, pl.name pl FROM `tabSales Order` s
		JOIN `tabPick List` pl ON pl.custom_sales_order_id = s.name AND pl.docstatus = 1
		WHERE s.docstatus = 1 AND IFNULL(s.custom_rl_no_invoice, 0) = 0 AND IFNULL(s.custom_only_invoice, 0) = 0
			AND s.order_type IN (SELECT name FROM `tabAlpino Customer Type`)
			AND (SELECT COUNT(*) FROM `tabPick List` x WHERE x.custom_sales_order_id = s.name AND x.docstatus < 2) = 1
		ORDER BY s.creation DESC LIMIT 2 OFFSET 4
		""",
		as_dict=True,
	)
	if len(found) < 2:
		R.append(("FAIL", "two submitted orders with one Pick List exist on this site", ""))
		return
	(a, pl1), (b, plb) = (found[0].name, found[0].pl), (found[1].name, found[1].pl)
	tag = frappe.generate_hash(length=5).upper()
	inv1, inv2, invb = f"T1OFR{tag}", f"T2OFR{tag}", f"TBOFR{tag}"
	pdf1, pdfb = f"/private/files/{inv1}.pdf", f"/private/files/{invb}.pdf"

	# A: a Partial PO order, one Pick List on D1, not invoiced. Its Delivery Notes' numbers are
	# cleared so only what the test sets decides the parts' invoices.
	frappe.db.set_value("Sales Order", a, {"custom_partial_order_allowed": 1, "custom_dispatch_date": D1,
		"custom_invoice_no": "", "custom_invoice_pdf": ""}, update_modified=False)
	frappe.db.set_value("Pick List", pl1, {"custom_dispatch_date": D1, "custom_invoice_no": ""}, update_modified=False)
	frappe.db.sql("UPDATE `tabDelivery Note` SET custom_invoice_no = '' WHERE custom_sales_order_id = %s", a)
	# B: an ordinary order on D1, invoiced and fetched; its Pick List carries an old number,
	# which the view never showed (the order's is shown)
	frappe.db.set_value("Sales Order", b, {"custom_dispatch_date": D1, "custom_invoice_no": invb,
		"custom_invoice_pdf": pdfb}, update_modified=False)
	frappe.db.set_value("Pick List", plb, {"custom_dispatch_date": D1, "custom_invoice_no": "OLD" + tag}, update_modified=False)

	check("one Pick List, not invoiced: one Pending row on its day, as before",
		lambda: _eq(_rows(a, D1), [(a, pl1, D1, "", "", 0)]))
	check("normal order: one row with the order's invoice and PDF, Linked, as before",
		lambda: _eq(_rows(b, D1), [(b, plb, D1, invb, pdfb, 1)]))
	check("normal order: found by the order's invoice number",
		lambda: _eq(_rows(b, D1, search=invb.lower()), [(b, plb, D1, invb, pdfb, 1)]))
	check("Daily Report: the invoiced normal order is in, the uninvoiced one is not",
		lambda: (_eq(_daily(b, D1), [plb]), _eq(_daily(a, D1), [])))

	# part 1 goes out short on D1 and is invoiced (the order's number + PDF); the order moves to D2
	frappe.db.set_value("Sales Order", a, {"custom_dispatch_date": D2, "custom_invoice_no": inv1,
		"custom_invoice_pdf": pdf1}, update_modified=False)
	check("part 1 invoiced, the order's date moved on: still on its own day, Linked",
		lambda: (_eq(_rows(a, D1), [(a, pl1, D1, inv1, pdf1, 1)]), _eq(_rows(a, D2), [])))

	# part 2 on D2, made after the invoice: its Pick List fetched the order's number
	pl2 = _copy_pick_list(pl1, D2, inv1)
	ref2 = a + "/2"
	# Change & Cancellation spec 16.5: once the order is in parts, part 1 reads /1 as well
	ref1 = a + "/1"
	check("part 1 keeps its own day, invoice and Linked once part 2 exists",
		lambda: _eq(_rows(a, D1), [(ref1, pl1, D1, inv1, pdf1, 1)]))
	check("part 2 on its own day: Pending, without part 1's invoice or PDF",
		lambda: _eq(_rows(a, D2), [(ref2, pl2, D2, "", "", 0)]))
	check("cards on part 2's day: 1 Pending, 0 Total", lambda: _eq(_counts(D2), (1, 0)))
	check("Daily Report: part 1's column only, part 2 is not invoiced",
		lambda: _eq(_daily(a, D1, D2), [pl1]))

	# part 2 gets its own invoice (the upload writes it to its Pick List); PDF not fetched yet
	frappe.db.set_value("Pick List", pl2, "custom_invoice_no", inv2, update_modified=False)
	check("part 2 with its own invoice, PDF not fetched: still Pending",
		lambda: _eq(_rows(a, D2), [(ref2, pl2, D2, inv2, "", 0)]))
	check("search by part 2's invoice finds part 2's row",
		lambda: _eq(_rows(a, D1, D2, search=inv2), [(ref2, pl2, D2, inv2, "", 0)]))
	check("Pending card over both days: part 2 only",
		lambda: _eq(_rows(a, D1, D2, card="pending"), [(ref2, pl2, D2, inv2, "", 0)]))
	check("Total card over both days: part 1 only",
		lambda: _eq(_rows(a, D1, D2, card="total"), [(ref1, pl1, D1, inv1, pdf1, 1)]))
	check("Daily Report: part 2 stays out until its own PDF is fetched",
		lambda: _eq(_daily(a, D1, D2), [pl1]))

	# part 2's PDF fetched: the sync attached <inv2>.pdf to the order
	f2, pdf2 = _file(a, inv2)
	check("part 2's PDF fetched: Linked, with its own PDF",
		lambda: _eq(_rows(a, D2), [(ref2, pl2, D2, inv2, pdf2, 1)]))
	check("cards on part 2's day: 0 Pending, 1 Total", lambda: _eq(_counts(D2), (0, 1)))
	check("a range over both days: both parts, each on its own day", lambda: _eq(
		_rows(a, D1, D2), sorted([(ref1, pl1, D1, inv1, pdf1, 1), (ref2, pl2, D2, inv2, pdf2, 1)])))
	check("Daily Report: each part on its own day once its PDF is fetched",
		lambda: (_eq(_daily(a, D1, D2), sorted([pl1, pl2])), _eq(_daily(a, D1), [pl1]), _eq(_daily(a, D2), [pl2])))

	# the normal order without its PDF: Pending and out of the Daily Report, as before
	frappe.db.set_value("Sales Order", b, "custom_invoice_pdf", "", update_modified=False)
	check("normal order, PDF not fetched: Pending, not in the Daily Report",
		lambda: (_eq(_rows(b, D1), [(b, plb, D1, invb, "", 0)]), _eq(_daily(b, D1), [])))
	frappe.db.set_value("Sales Order", b, "custom_invoice_pdf", pdfb, update_modified=False)

	# Delink the order in parts: part 2's own PDF goes too, so a wrong one can be fetched again
	from alpinos.ofr_accounts import delink_invoices

	res = delink_invoices([a])
	check("Delink: done", lambda: _eq((res["done"], res["failed"]), ([a], [])))
	check("Delink: part 2's own invoice File is deleted",
		lambda: _assert(not frappe.db.exists("File", f2), f"{f2} still exists"))
	check("Delink: the order and both Pick Lists lose their invoice numbers", lambda: _eq(
		(frappe.db.get_value("Sales Order", a, ["custom_invoice_no", "custom_invoice_pdf"]),
			frappe.db.get_value("Pick List", pl1, "custom_invoice_no"), frappe.db.get_value("Pick List", pl2, "custom_invoice_no")),
		(("", ""), "", "")))
	check("Delink: both parts Pending again",
		lambda: _eq(_rows(a, D1, D2), sorted([(ref1, pl1, D1, "", "", 0), (ref2, pl2, D2, "", "", 0)])))

	# Delink of a normal order: as before, its PDF File and number go
	fb, _url = _file(b, invb)
	res_b = delink_invoices([b])
	check("Delink of a normal order: its PDF File and invoice cleared, as before", lambda: (
		_eq(res_b["done"], [b]),
		_assert(not frappe.db.exists("File", fb), f"{fb} still exists"),
		_eq(_rows(b, D1), [(b, plb, D1, "", "", 0)])))
