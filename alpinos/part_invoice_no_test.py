"""A later part's Pick List / Delivery Note does not show the order's invoice number, which is
Part 1's (SOR-2627-07969/2 carried 13584, 12 Dec 2026). TEST sites only; rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.part_invoice_no_test.run
"""

import frappe
from frappe.utils import add_to_date, flt

from alpinos.partial_po_ref import keep_part_invoice_no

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


def _dn(so, pick_list, invoice_no):
	dn = frappe.new_doc("Delivery Note")
	dn.custom_sales_order_id = so
	dn.custom_invoice_no = invoice_no
	dn.append("items", {"item_code": "X", "against_pick_list": pick_list})
	keep_part_invoice_no(dn)
	return dn.custom_invoice_no


def _run():
	from alpinos.sales_order_api import get_pick_list_mapping_data

	found = frappe.db.sql(
		"""
		SELECT s.name, s.company FROM `tabSales Order` s
		WHERE s.docstatus = 1 AND s.status NOT IN ('Completed', 'Closed')
			AND IFNULL(s.custom_force_closed, 0) = 0
			AND NOT EXISTS (SELECT 1 FROM `tabPick List` pl WHERE pl.custom_sales_order_id = s.name AND pl.docstatus < 2)
			AND (SELECT COUNT(*) FROM `tabSales Order Item` i WHERE i.parent = s.name AND i.qty > 1) > 0
		ORDER BY s.creation DESC LIMIT 1
		""",
		as_dict=True,
	)
	if not found:
		R.append(("FAIL", "an open submitted order with no Pick List exists on this site", ""))
		return
	so, company = found[0].name, found[0].company
	frappe.db.set_value("Sales Order", so, {"custom_partial_order_allowed": 1, "custom_invoice_no": ""}, update_modified=False)

	# Part 1: picks one unit of every line, submitted, then invoiced on the order
	m = get_pick_list_mapping_data(so)
	part1 = frappe.get_doc({"doctype": "Pick List", "name": "TEST-PINV1-" + frappe.generate_hash(length=5),
		"company": company, "purpose": "Delivery", "custom_sales_order_id": so, "docstatus": 1,
		"creation": add_to_date(frappe.utils.now_datetime(), hours=-2)})
	part1.db_insert()
	for i, l in enumerate(m.locations, 1):
		frappe.get_doc({"doctype": "Pick List Item", "parent": part1.name, "parenttype": "Pick List",
			"parentfield": "locations", "idx": i, "docstatus": 1, "item_code": l.get("item_code"), "qty": 1,
			"stock_qty": 1, "picked_qty": 1, "sales_order": so, "sales_order_item": l.get("sales_order_item"),
			"custom_bundle_parent": l.get("custom_bundle_parent") or None, "conversion_factor": 1}).db_insert()
	frappe.db.set_value("Sales Order", so, "custom_invoice_no", "INV-T1", update_modified=False)
	frappe.db.set_value("Pick List", part1.name, "custom_invoice_no", "INV-T1", update_modified=False)

	# Part 2 through the page's own save, which fetches the order's Invoice ID
	from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import _build_pick_list_from_mapping

	rem = get_pick_list_mapping_data(so, remaining_only=1)
	items = [{"name": l.get("name"), "item_code": l.get("item_code"), "qty": l.get("qty"),
		"custom_box": l.get("custom_box"), "custom_source_table": l.get("custom_source_table")} for l in rem.locations]
	part2 = _build_pick_list_from_mapping(so, {}, items, remaining_only=1)
	check("part 2's Pick List is saved without the order's (part 1's) invoice number",
		lambda: _assert(frappe.db.get_value("Pick List", part2.name, "custom_invoice_no") in (None, ""),
			frappe.db.get_value("Pick List", part2.name, "custom_invoice_no")))

	def resave():
		doc = frappe.get_doc("Pick List", part2.name)
		doc.flags.ignore_mandatory = True
		doc.save(ignore_permissions=True)
		_assert(frappe.db.get_value("Pick List", part2.name, "custom_invoice_no") in (None, ""),
			frappe.db.get_value("Pick List", part2.name, "custom_invoice_no"))
	check("saving part 2 again does not bring the order's number back", resave)

	def part1_keeps():
		doc = frappe.get_doc("Pick List", part1.name)
		keep_part_invoice_no(doc)
		_assert(doc.custom_invoice_no == "INV-T1", doc.custom_invoice_no)
	check("part 1 keeps the order's number (it is part 1's invoice)", part1_keeps)

	def single_part():
		doc = frappe.new_doc("Pick List")
		doc.custom_sales_order_id = so
		doc.custom_invoice_no = "INV-T1"
		frappe.db.set_value("Pick List", part1.name, "docstatus", 0, update_modified=False)
		try:
			keep_part_invoice_no(doc)
		finally:
			frappe.db.set_value("Pick List", part1.name, "docstatus", 1, update_modified=False)
		_assert(doc.custom_invoice_no == "INV-T1", doc.custom_invoice_no)
	check("an order's only Pick List keeps the order's number", single_part)

	# Delivery Notes follow their Pick List's part
	frappe.db.set_value("Pick List", part2.name, {"docstatus": 1, "creation": frappe.utils.now_datetime()}, update_modified=False)
	check("part 2's Delivery Note drops the order's number", lambda: _assert(_dn(so, part2.name, "INV-T1") == "", _dn(so, part2.name, "INV-T1")))
	frappe.db.set_value("Pick List", part2.name, "custom_invoice_no", "INV-T2", update_modified=False)
	check("part 2's Delivery Note shows part 2's own invoice once uploaded",
		lambda: _assert(_dn(so, part2.name, "INV-T1") == "INV-T2", _dn(so, part2.name, "INV-T1")))
	check("part 1's Delivery Note keeps the order's number",
		lambda: _assert(_dn(so, part1.name, "INV-T1") == "INV-T1", _dn(so, part1.name, "INV-T1")))
	check("a number that is not the order's is never touched",
		lambda: _assert(_dn(so, part2.name, "OTHER-9") == "OTHER-9", _dn(so, part2.name, "OTHER-9")))
