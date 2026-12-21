"""The Quotation page ("Quotation" v1.0.1, 30 Nov 2026): its server side. TEST sites only.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.offline_sales.quotation_page_test.run

Everything is rolled back. Buyers, users and SKUs come from the Opportunity suite's fixtures
(opportunity_test), which set the fixtures' Customer Type to Round Up.
"""

import base64
import json

import frappe
from frappe.utils import flt, today

from alpinos.offline_sales import opportunity_test as OT
from alpinos.offline_sales import quotation as Q
from alpinos.offline_sales import quotation_page as QP

R = []
F = OT.F
as_ = OT.as_


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)))
	except Exception as e:
		R.append(("ERR ", label, f"{type(e).__name__}: {e}"))
	finally:
		frappe.set_user("Administrator")
		frappe.clear_messages()


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit, real_enqueue = frappe.db.commit, frappe.enqueue
	frappe.db.commit = lambda *a, **k: None
	frappe.enqueue = lambda *a, **k: None
	# Local runs: *.localhost resolves only to ::1 on the development Mac while bench serve listens
	# on 127.0.0.1, so wkhtmltopdf waits forever for the print's assets. Render against 127.0.0.1.
	host = frappe.local.conf.get("host_name") or ""
	if ".localhost" in host:
		frappe.local.conf.host_name = "http://127.0.0.1:" + (host.rsplit(":", 1)[-1] if host.count(":") > 1 else "8000")
	try:
		_run()
	finally:
		frappe.local.conf.host_name = host or None
		frappe.db.commit = real_commit
		frappe.enqueue = real_enqueue
		frappe.db.rollback()
		frappe.clear_cache()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")
	return R


_N = [0]


def _tmp(doctype):
	_N[0] += 1
	return f"new-{doctype.lower().replace(' ', '-')}-qpt{_N[0]}"


def page_doc(buyer, rows, freebies=(), scheme=(), damage=(), **kw):
	"""A new Quotation as the page sends it to savedocs / preview_pdf (frappe.model.get_new_doc +
	the page's own values, rows priced by entry_line)."""
	from alpinos.sales_order_offline_buyer import site_address_options

	b = frappe.get_doc("Buyer Master", buyer)
	billing, shipping, every = site_address_options(b.customer, None)
	name = _tmp("Quotation")
	doc = {
		"doctype": "Quotation", "name": name, "__islocal": 1, "__unsaved": 1, "docstatus": 0,
		"quotation_to": "Buyer Master", "party_name": buyer, "customer_name": b.customer_business_name,
		"custom_resolved_customer": b.customer, "company": F.company, "transaction_date": today(),
		"currency": frappe.get_cached_value("Company", F.company, "default_currency"),
		"order_type": b.customer_type, "custom_site_name": b.site_name,
		"customer_address": (billing or every)[0], "shipping_address_name": (shipping or every)[0],
		"ignore_pricing_rule": 1, "disable_rounded_total": 1, "custom_payment_term": "Advance",
		"items": [], "custom_marketing_freebies": [], "custom_scheme_item_table": [], "custom_additional_units_damage_items": [],
	}

	def child(table, cdt, values):
		row = {"doctype": cdt, "name": _tmp(cdt), "__islocal": 1, "parent": name, "parenttype": "Quotation",
			"parentfield": table, "idx": len(doc[table]) + 1}
		row.update(values)
		doc[table].append(row)

	for code, qty in rows:
		v = QP.entry_line(buyer, code, qty, b.site_name, b.customer_type)
		line = flt(v["custom_selling_price"])
		child("items", "Quotation Item", {
			"item_code": code, "item_name": v["item_name"], "qty": v["qty"], "custom_mrp": v["custom_mrp"],
			"custom_flat_discount": v["custom_flat_discount"], "custom_selling_price": v["custom_selling_price"],
			"custom_offer": 0, "custom_additional_discount": 0, "custom_boxes": v["custom_boxes"],
			"custom_item_tax_percent": v["custom_item_tax_percent"],
			"rate": flt(line / (1 + flt(v["custom_item_tax_percent"]) / 100), 2), "custom_amount_incl_gst": flt(line * v["qty"], 2),
		})
	for code, qty, remarks in freebies:
		child("custom_marketing_freebies", "Sales Order Marketing Freebie", {"item_code": code, "qty": qty, "remarks": remarks})
	for code, qty, scheme_name in scheme:
		child("custom_scheme_item_table", "Sales Order Scheme Item", {"item_code": code, "qty": qty, "scheme": scheme_name})
	if damage:
		doc["custom_additional_units_damage"] = 1
		for code, qty, remarks, old in damage:
			child("custom_additional_units_damage_items", "Sales Order Additional Units Item",
				{"item_code": code, "qty": qty, "remarks": remarks, "previous_order_id": old})
	doc.update(kw)
	return doc


def save_as(user, doc):
	from frappe.desk.form.save import savedocs

	def _save():
		savedocs(json.dumps(doc, default=str), "Save")
		return frappe.response.docs[-1].name

	return as_(user, _save)


def _run():
	OT._fixtures()

	def _rounding():
		cases = [(25, 12, "up", 36), (25, 12, "down", 24), (24, 12, "up", 24), (24, 12, "down", 24),
			(25, 12, "decimal", 25), (25, 12, "exclude", 25), (25, 0, "up", 25), (5, 12, "down", 0)]
		for qty, factor, mode, want in cases:
			got = QP.boxed_qty(qty, factor, mode)
			_assert(flt(got) == want, f"{qty} / box {factor} / {mode}: {got}, want {want}")

	check("3.2.2: Round Up 25 -> 36, Round Down 25 -> 24, whole boxes kept, no rule = as entered (box of 12)", _rounding)

	def _entry_line():
		_assert(F.box > 1, f"fixture SKU {F.single} has no Box UOM")
		entered = F.box + 1
		v = as_(F.so1.user, lambda: QP.entry_line(F.ready.name, F.single, entered, F.ready.site_name, F.ready.customer_type))
		_assert(v["box_mode"] == "up" and flt(v["qty"]) == 2 * F.box, f"{v['box_mode']} {v['qty']} for {entered} (box {F.box})")
		base = as_(F.so1.user, lambda: Q.line_values(F.ready.name, F.single, 0, F.ready.site_name, "Buyer Master", F.ready.customer_type))
		for f in ("custom_mrp", "custom_flat_discount", "custom_selling_price", "custom_item_tax_percent"):
			_assert(flt(v[f]) == flt(base[f]), f"{f}: page {v[f]} vs form {base[f]}")
		_assert(v["item_name"], "SKU Name not fetched")

	check("Order Items entry: the form's catalogue values, quantity rounded up to whole boxes", _entry_line)

	def _exclusion():
		frappe.db.set_value("Buyer Master", F.ready.name, "box_conversion_exclusion", 1, update_modified=False)
		try:
			v = QP.entry_line(F.ready.name, F.single, F.box + 1, F.ready.site_name, F.ready.customer_type)
		finally:
			frappe.db.set_value("Buyer Master", F.ready.name, "box_conversion_exclusion", 0, update_modified=False)
		_assert(v["box_mode"] == "exclude" and flt(v["qty"]) == F.box + 1, f"{v['box_mode']} {v['qty']}")

	check("Box Conversion Exclusion on the Buyer Master: the quantity stays as entered", _exclusion)

	def _same_as_form():
		from alpinos.sales_order_api import get_box_conversion_factor

		qty = 2 * F.box
		qty2 = flt(get_box_conversion_factor(F.second, strict=1)) or 3  # whole boxes: the page rounds, the form does not
		pdoc = page_doc(F.ready.name, [(F.single, qty), (F.second, qty2)], custom_cash_discount=0)
		live = as_(F.so1.user, lambda: Q.preview_totals(json.dumps(pdoc, default=str)))
		name = save_as(F.so1.user, pdoc)
		saved = frappe.get_doc("Quotation", name)

		form = frappe.new_doc("Quotation")
		form.update({
			"quotation_to": "Buyer Master", "party_name": F.ready.name, "company": F.company, "order_type": F.ready.customer_type,
			"custom_site_name": pdoc["custom_site_name"], "customer_address": pdoc["customer_address"],
			"shipping_address_name": pdoc["shipping_address_name"], "ignore_pricing_rule": 1, "custom_payment_term": "Advance",
		})
		form.append("items", {"item_code": F.single, "qty": qty})
		form.append("items", {"item_code": F.second, "qty": qty2})
		as_(F.so1.user, lambda: form.insert())
		for a, b in zip(saved.items, form.items):
			for f in ("custom_mrp", "custom_flat_discount", "custom_selling_price", "custom_amount_incl_gst", "amount"):
				_assert(flt(a.get(f), 2) == flt(b.get(f), 2), f"{a.item_code} {f}: page {a.get(f)} vs form {b.get(f)}")
		_assert(flt(saved.grand_total, 2) == flt(form.grand_total, 2), f"grand total page {saved.grand_total} vs form {form.grand_total}")
		_assert(flt(live["grand_total"], 2) == flt(saved.grand_total, 2), f"live {live['grand_total']} vs saved {saved.grand_total}")
		_assert(saved.custom_quotation_status == "Draft" and saved.custom_quotation_source == Q.SOURCE_DIRECT, saved.custom_quotation_status)

	check("7.1: a page-saved Quotation prices exactly as the form's (lines, Grand Total, live totals)", _same_as_form)

	def _non_chargeable():
		rows = [(F.single, F.box)]
		plain = save_as(F.so1.user, page_doc(F.ready.name, rows))
		extra = save_as(F.so1.user, page_doc(
			F.ready.name, rows, freebies=[(F.freebie, 5, "Shelf talker")], scheme=[(F.single2, 3, "Diwali 10+1")],
			damage=[(F.single, 2, "Torn cartons", "SOR-2627-00123")],
		))
		a, b = frappe.get_doc("Quotation", plain), frappe.get_doc("Quotation", extra)
		_assert(flt(a.grand_total, 2) == flt(b.grand_total, 2), f"Grand Total changed by non-chargeable rows: {a.grand_total} / {b.grand_total}")
		_assert([flt(r.qty) for r in b.custom_marketing_freebies] == [5], "freebie qty changed")
		_assert([(flt(r.qty), r.scheme) for r in b.custom_scheme_item_table] == [(3, "Diwali 10+1")], "scheme row")
		d = b.custom_additional_units_damage_items[0]
		_assert(cint_(b.custom_additional_units_damage) and flt(d.qty) == 2 and d.previous_order_id == "SOR-2627-00123", "damage row")

	check("3.3-3.5: freebies, scheme and damage keep the quantity typed and leave the Grand Total alone", _non_chargeable)

	def _preview_unsaved():
		before = frappe.db.count("Quotation")
		pdoc = page_doc(F.ready.name, [(F.single, F.box)], custom_quotation_remarks="Preview only")
		r = as_(F.so1.user, lambda: QP.preview_pdf(json.dumps(pdoc, default=str)))
		pdf = base64.b64decode(r["pdf"])
		_assert(pdf[:4] == b"%PDF", f"not a PDF: {pdf[:20]!r}")
		_assert(frappe.db.count("Quotation") == before, "the preview created a Quotation")

	check("5.1: the PDF of an unsaved Quotation, with nothing saved", _preview_unsaved)

	def _preview_saved():
		name = save_as(F.so1.user, page_doc(F.ready.name, [(F.single, F.box)]))
		modified = frappe.db.get_value("Quotation", name, "modified")
		doc = frappe.get_doc("Quotation", name).as_dict()
		doc["custom_quotation_remarks"] = "Changed on the page, not saved"
		r = as_(F.so1.user, lambda: QP.preview_pdf(json.dumps(doc, default=str)))
		_assert(base64.b64decode(r["pdf"])[:4] == b"%PDF", "not a PDF")
		_assert(frappe.db.get_value("Quotation", name, "modified") == modified, "the preview saved the Quotation")
		_assert(not frappe.db.get_value("Quotation", name, "custom_quotation_remarks"), "the unsaved remark was written")
		_assert(r["filename"] == f"{name}.pdf", r["filename"])

	check("5.1: a saved Quotation's preview shows unsaved edits and writes nothing", _preview_saved)

	def _gstin_and_context():
		customer = frappe.db.get_value("Buyer Master", F.ready.name, "customer")
		_assert(QP.billing_gstin(F.ready.name, F.ready.site_name) == (Q.billing_gstin(customer, F.ready.site_name) or ""), "Billing GSTIN")
		so = as_(F.so1.user, QP.context)
		sm = as_(F.sm1.user, QP.context)
		_assert(so["is_officer"] == 1 and so["is_manager"] == 0, so)
		_assert(sm["is_manager"] == 1 and sm["is_officer"] == 0, sm)

	check("Billing GSTIN before a save, and who is using the page", _gstin_and_context)

	def _officer_scope():
		# an unassigned buyer's line values are refused to a Sales Officer, as on the form
		msg = OT.refused(lambda: as_(F.so1.user, lambda: QP.billing_gstin(F.other.name, None)))
		_assert(msg, "a Sales Officer read another officer's buyer")

	check("Sales Officer customer restriction holds on the page's calls", _officer_scope)

	def _page_and_list():
		page = frappe.get_doc("Page", "quotation-entry")
		roles = {r.role for r in page.roles}
		_assert({"Sales Officer", "Sales Manager", "Sales Admin", "Sales User"} <= roles, roles)
		import os

		js = open(os.path.join(frappe.get_app_path("alpinos"), "public", "js", "quotation_list.js")).read()
		_assert("quotation-entry" in js and "get_form_link" in js and "primary_action" in js, "list does not open the page")

	check("6.1: the page exists for the sales roles; the Quotation list opens it", _page_and_list)


def cint_(v):
	from frappe.utils import cint

	return cint(v)
