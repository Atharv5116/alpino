"""'Create PL for Remaining Qty' takes earlier picks off the order line they were picked
against (SOR-2627-07969, 12 Dec 2026). TEST sites only; rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.remaining_pick_lines_test.run
"""

import frappe
from frappe.utils import flt

from alpinos.partial_dispatch import take_committed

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


def _row(line, item, qty, combo=""):
	return {"sales_order_item": line, "item_code": item, "qty": qty, "custom_bundle_parent": combo}


def _run():
	# The order as it is on live: plain SO-CH-1000 x 1044 (line A) before the combo
	# SO-CH-1000x2 x 170, which is 340 SO-CH-1000 packs (line B); 336 packs picked for B.
	rows = [_row("A", "SO-CH-1000", 1044), _row("B", "SO-CH-1000", 340, "SO-CH-1000x2"), _row("C", "SO-CH-2500", 1699)]
	picked = {("B", "SO-CH-1000", "SO-CH-1000x2"): 336, ("C", "SO-CH-2500", ""): 1696}

	def order_7969():
		left = take_committed(rows, picked)
		_assert(left == [1044, 4, 3], left)
	check("SOR-2627-07969: plain line keeps 1044, the combo has 4 packs (2 combos) left", order_7969)

	def mrp_lines():
		two = [_row("A", "X", 100), _row("B", "X", 50)]
		left = take_committed(two, {("B", "X", ""): 30})
		_assert(left == [100, 20], left)
	check("Same SKU on two plain lines: the pick comes off its own line", mrp_lines)

	def old_pick_lists():
		# Pick Lists that carry no order line still come off the first rows of the SKU,
		# combo rows of that combo first, as before the fix.
		left = take_committed(rows, {("", "SO-CH-1000", "SO-CH-1000x2"): 336})
		_assert(left == [1044, 4, 1699], left)
		left = take_committed(rows, {("", "SO-CH-1000", ""): 1100})
		_assert(left == [0, 284, 1699], left)
	check("Picks with no order line fall back to combo + SKU, then SKU", old_pick_lists)

	def overflow():
		# Line B over-picked by 10: the extra comes off line A, nothing goes below zero.
		left = take_committed(rows, {("B", "SO-CH-1000", "SO-CH-1000x2"): 350})
		_assert(left == [1034, 0, 1699], left)
		left = take_committed(rows, {("A", "SO-CH-1000", ""): 5000})
		_assert(left == [0, 0, 1699], left)
	check("More picked than a line holds: the rest spills over, never below zero", overflow)

	check("Nothing picked: every row keeps its qty", lambda: _assert(take_committed(rows, {}) == [1044, 340, 1699]))

	_on_a_real_order()


def _on_a_real_order():
	"""The real 'Create PL for Remaining Qty' mapping on an order of this site."""
	from alpinos.sales_order_api import get_pick_list_mapping_data

	found = frappe.db.sql(
		"""
		SELECT s.name, pi.parent_detail_docname line, pi.parent_item combo, pi.item_code comp, pi.qty
		FROM `tabSales Order` s
		JOIN `tabPacked Item` pi ON pi.parent = s.name AND pi.parenttype = 'Sales Order'
		WHERE s.docstatus = 1 AND pi.qty > 4
			AND NOT EXISTS (SELECT 1 FROM `tabPick List` pl WHERE pl.custom_sales_order_id = s.name AND pl.docstatus < 2)
		ORDER BY s.creation DESC LIMIT 1
		""",
		as_dict=True,
	)
	if not found:
		R.append(("FAIL", "a submitted order with a combo and no Pick List exists on this site", ""))
		return
	f = found[0]

	# put a plain line of the combo's component on the order, ahead of the combo line
	plain = frappe.get_doc({
		"doctype": "Sales Order Item", "parent": f.name, "parenttype": "Sales Order", "parentfield": "items",
		"idx": 0, "item_code": f.comp, "item_name": f.comp, "qty": 1044, "stock_qty": 1044,
		"conversion_factor": 1, "uom": "Nos", "stock_uom": "Nos", "rate": 1, "amount": 1044,
	})
	plain.db_insert()

	# an earlier Pick List that picked all but 4 packs of the combo
	pl = frappe.get_doc({
		"doctype": "Pick List", "name": "TEST-REMAINING-" + frappe.generate_hash(length=6),
		"company": frappe.db.get_value("Sales Order", f.name, "company"), "purpose": "Delivery",
		"custom_sales_order_id": f.name, "docstatus": 0,
	})
	pl.db_insert()
	frappe.get_doc({
		"doctype": "Pick List Item", "parent": pl.name, "parenttype": "Pick List", "parentfield": "locations",
		"idx": 1, "item_code": f.comp, "qty": flt(f.qty) - 4, "stock_qty": flt(f.qty) - 4, "picked_qty": flt(f.qty) - 4,
		"sales_order": f.name, "sales_order_item": f.line, "custom_bundle_parent": f.combo, "conversion_factor": 1,
	}).db_insert()

	m = get_pick_list_mapping_data(f.name, remaining_only=1)
	mine = {(l.get("sales_order_item"), l.get("custom_bundle_parent") or ""): l for l in m.locations if l.get("item_code") == f.comp}

	def plain_full():
		row = mine.get((plain.name, ""))
		_assert(row and flt(row["qty"]) == 1044 and flt(row["custom_ordered_qty"]) == 1044, row)
	check(f"{f.name}: the plain {f.comp} line keeps its full 1044", plain_full)

	def combo_left():
		row = mine.get((f.line, f.combo))
		_assert(row and flt(row["qty"]) == 4 and flt(row["custom_ordered_qty"]) == 4, row)
	check(f"{f.name}: the {f.combo} line offers only the 4 packs not yet picked", combo_left)

	def others_untouched():
		full = {(l.get("sales_order_item"), l.get("item_code")): flt(l.get("qty")) for l in get_pick_list_mapping_data(f.name).locations}
		for l in m.locations:
			key = (l.get("sales_order_item"), l.get("item_code"))
			if key[1] != f.comp:
				_assert(flt(l.get("qty")) == full.get(key), (key, l.get("qty"), full.get(key)))
	check(f"{f.name}: the other lines still offer their full qty", others_untouched)

	def saved_round():
		# the page saves the next round through the same mapping: picking everything it
		# offers must save with both lines right and no short / excess remark
		from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import _build_pick_list_from_mapping

		items = [{"name": l.get("name"), "item_code": l.get("item_code"), "qty": l.get("qty"),
			"custom_box": l.get("custom_box"), "custom_source_table": l.get("custom_source_table")} for l in m.locations]
		doc = _build_pick_list_from_mapping(f.name, {}, items, remaining_only=1)
		rows = frappe.get_all("Pick List Item", filters={"parent": doc.name, "item_code": f.comp},
			fields=["sales_order_item", "qty", "custom_ordered_qty", "custom_remark"])
		got = {r.sales_order_item: (flt(r.qty), flt(r.custom_ordered_qty), r.custom_remark or "") for r in rows}
		_assert(got.get(plain.name) == (1044, 1044, ""), got)
		_assert(got.get(f.line) == (4, 4, ""), got)
	check(f"{f.name}: the next round saves 1044 plain + 4 combo packs, no short / excess remark", saved_round)
