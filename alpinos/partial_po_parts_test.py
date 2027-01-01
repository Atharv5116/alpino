"""partial_po_ref.parts_of_orders: the one place every list, report and download reads a
Partial PO order's parts from (12 Dec 2026, after SOR-2627-07969). TEST sites only; rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.partial_po_parts_test.run
"""

import frappe
from frappe.utils import getdate

R = []
D1, D2 = "2031-03-10", "2031-03-12"   # days no real order uses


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


def _copy_pick_list(src, day, invoice_no):
	pl = frappe.get_doc("Pick List", src)
	new = frappe.copy_doc(pl)
	new.name = "TEST-PPP-" + frappe.generate_hash(length=6)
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


def _file(so, file_name, content_hash=""):
	name = "TESTPPP" + frappe.generate_hash(length=6)
	frappe.get_doc({"doctype": "File", "name": name, "file_name": file_name, "file_url": f"/private/files/{file_name}",
		"is_private": 1, "attached_to_doctype": "Sales Order", "attached_to_name": so,
		"content_hash": content_hash}).db_insert()
	return f"/private/files/{file_name}"


def _dn(so, pick_list, invoice_no):
	name = "TEST-PPP-DN-" + frappe.generate_hash(length=6)
	frappe.get_doc({"doctype": "Delivery Note", "name": name, "docstatus": 0, "custom_sales_order_id": so,
		"custom_invoice_no": invoice_no, "customer": frappe.db.get_value("Sales Order", so, "customer"),
		"company": frappe.db.get_value("Sales Order", so, "company"), "posting_date": D2}).db_insert()
	row = frappe.get_doc({"doctype": "Delivery Note Item", "name": frappe.generate_hash(length=10), "parent": name,
		"parenttype": "Delivery Note", "parentfield": "items", "idx": 1, "docstatus": 0,
		"against_pick_list": pick_list, "against_sales_order": so})
	row.db_insert()
	return name


def _shape(parts):
	return [(p.reference, str(getdate(p.dispatch_date)) if p.dispatch_date else "", p.invoice_no, p.fetched)
		for p in parts]


def _run():
	from alpinos import partial_po_ref as PO

	row = frappe.db.sql(
		"""
		SELECT s.name, pl.name pl FROM `tabSales Order` s
		JOIN `tabPick List` pl ON pl.custom_sales_order_id = s.name AND pl.docstatus = 1
		WHERE s.docstatus = 1
			AND (SELECT COUNT(*) FROM `tabPick List` x WHERE x.custom_sales_order_id = s.name AND x.docstatus < 2) = 1
		ORDER BY s.creation DESC LIMIT 1
		""",
		as_dict=True,
	)
	if not row:
		R.append(("FAIL", "a submitted order with one Pick List exists on this site", ""))
		return
	so, pl1 = row[0].name, row[0].pl
	frappe.db.set_value("Sales Order", so, {"custom_partial_order_allowed": 0, "custom_dispatch_date": D1,
		"custom_invoice_no": "", "custom_invoice_pdf": ""}, update_modified=False)
	frappe.db.set_value("Pick List", pl1, {"custom_dispatch_date": D1, "custom_invoice_no": ""}, update_modified=False)
	frappe.db.sql("UPDATE `tabDelivery Note` dn JOIN `tabDelivery Note Item` i ON i.parent = dn.name "
		"SET dn.custom_invoice_no = '' WHERE i.against_pick_list = %s", pl1)

	check("one Pick List, not invoiced: one part, the order's name, nothing fetched",
		lambda: _assert(_shape(PO.order_parts(so)) == [(so, D1, "", False)], _shape(PO.order_parts(so))))

	frappe.db.set_value("Sales Order", so, {"custom_invoice_no": "INV-H1", "custom_invoice_pdf": "/private/files/INV-H1.pdf",
		"custom_dispatch_date": D2}, update_modified=False)
	check("invoiced: part 1 = the order's invoice and PDF, on its Pick List's day after the order moved",
		lambda: _assert(_shape(PO.order_parts(so)) == [(so, D1, "INV-H1", True)], _shape(PO.order_parts(so))))
	check("part 1's PDF is the order's own", lambda: _assert(PO.order_parts(so)[0].invoice_pdf == "/private/files/INV-H1.pdf"))

	frappe.db.set_value("Pick List", pl1, "docstatus", 2, update_modified=False)
	check("no submitted Pick List: one part with the order's own day and invoice",
		lambda: _assert(_shape(PO.order_parts(so)) == [(so, D2, "INV-H1", True)] and PO.order_parts(so)[0].pick_list is None,
			_shape(PO.order_parts(so))))
	frappe.db.set_value("Pick List", pl1, "docstatus", 1, update_modified=False)

	# part 2, made after part 1 was invoiced: its Pick List fetched the order's number
	pl2 = _copy_pick_list(pl1, D2, "INV-H1")
	frappe.db.set_value("Sales Order", so, "custom_partial_order_allowed", 1, update_modified=False)
	ref2 = so + "/2"
	# Change & Cancellation spec 16.5: once the order is in parts, part 1 reads /1 as well
	ref1 = so + "/1"
	check("two parts: numbered, each on its own day; part 2 does not take the order's number",
		lambda: _assert(_shape(PO.order_parts(so)) == [(ref1, D1, "INV-H1", True), (ref2, D2, "", False)],
			_shape(PO.order_parts(so))))

	buyer = frappe.db.get_value("Buyer Master", {}, "name")
	if buyer:
		frappe.db.set_value("Sales Order", so, {"custom_partial_order_allowed": 0, "custom_offline_buyer_master": buyer},
			update_modified=False)
		frappe.db.set_value("Buyer Master", buyer, "partial_order_allowed", 1, update_modified=False)
		check("partial allowed on the buyer only: still numbered",
			lambda: _assert([p.reference for p in PO.order_parts(so)] == [ref1, ref2], _shape(PO.order_parts(so))))
		frappe.db.set_value("Buyer Master", buyer, "partial_order_allowed", 0, update_modified=False)
		frappe.db.set_value("Sales Order", so, "custom_partial_order_allowed", 1, update_modified=False)

	# part 2's invoice from a Delivery Note made from its Pick List, while the PL has none
	frappe.db.set_value("Pick List", pl2, "custom_invoice_no", "", update_modified=False)
	dn2 = _dn(so, pl2, "INV-H2D")
	check("part 2's Pick List has none: its Delivery Note's invoice is used",
		lambda: _assert(PO.order_parts(so)[1].invoice_no == "INV-H2D", _shape(PO.order_parts(so))))
	frappe.db.set_value("Delivery Note", dn2, "custom_invoice_no", "INV-H1", update_modified=False)
	check("a Delivery Note that fetched the order's number gives part 2 nothing",
		lambda: _assert(PO.order_parts(so)[1].invoice_no == "", _shape(PO.order_parts(so))))

	frappe.db.set_value("Pick List", pl2, "custom_invoice_no", "INV-H2", update_modified=False)
	check("part 2's own invoice, PDF not synced yet: not fetched",
		lambda: _assert(_shape(PO.order_parts(so))[1] == (ref2, D2, "INV-H2", False), _shape(PO.order_parts(so))))
	url = _file(so, "INV-H2abc123.pdf", content_hash="ffffffffffabc123")
	check("part 2's PDF saved under the hashed name: found",
		lambda: _assert(PO.order_parts(so)[1].fetched and PO.order_parts(so)[1].invoice_pdf == url, PO.order_parts(so)[1]))
	check("part 1 is unchanged by part 2's invoice",
		lambda: _assert(_shape(PO.order_parts(so))[0] == (ref1, D1, "INV-H1", True), _shape(PO.order_parts(so))))

	check("part_of_pick_list: each Pick List its own part",
		lambda: _assert((PO.part_of_pick_list(pl1).part_no, PO.part_of_pick_list(pl2).part_no) == (1, 2)))
	check("part_of_delivery_note: the note's Pick List's part",
		lambda: _assert(PO.part_of_delivery_note(dn2).reference == ref2))
	frappe.db.sql("UPDATE `tabDelivery Note Item` SET against_pick_list = NULL WHERE parent = %s", dn2)
	check("part_of_delivery_note without a Pick List: part 1",
		lambda: _assert(PO.part_of_delivery_note(dn2).reference == ref1))

	other = frappe.db.get_value("Sales Order", {"docstatus": 1, "name": ("!=", so)}, "name")
	check("many orders at once read the same as one at a time", lambda: _assert(
		{k: _shape(v) for k, v in PO.parts_of_orders([so, other]).items()}
		== {so: _shape(PO.order_parts(so)), other: _shape(PO.order_parts(other))}))
	check("part_invoice_no: part 1 falls back to the order's, a later part never copies it", lambda: _assert(
		(PO.part_invoice_no("", "A", True), PO.part_invoice_no("A", "A", False), PO.part_invoice_no("B", "A", False))
		== ("A", "", "B")))
