"""Purchase Flow Tracker PI-86 to PI-92 (Notion export 9 Dec 2026).

PI-86 Supplier Invoice Date: today or earlier (Direct and Normal invoices);
PI-88 QC sample testing: each sample row shows the batch of ITS line (split lines differ);
PI-89 PO print: the HSN/SAC set on the order line, not the Item Master's;
PI-91 Payment Date: today or earlier;
PI-92 Item Master: with Has Variant ticked, HSN/SAC is not mandatory.
(PI-87 is Done in the tracker; PI-90 is the UAT server's file serving; PI-92's naming
series row is a discussion.) TEST sites only; everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.purchase.purchase_flow_86_92_test.run
"""

import os

import frappe
from frappe.utils import add_days, nowdate

R = []
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)))
	except Exception as e:
		import traceback

		R.append(("ERR ", label, f"{type(e).__name__}: {e} @ {traceback.format_exc().splitlines()[-3].strip()}"))
	finally:
		frappe.set_user("Administrator")


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def refused(fn):
	sp = "pf_" + frappe.generate_hash(length=6)
	frappe.db.savepoint(sp)
	try:
		fn()
	except Exception as e:
		frappe.db.rollback(save_point=sp)
		frappe.clear_messages()
		return frappe.utils.strip_html(str(e)) or type(e).__name__
	return ""


def _read(rel):
	with open(os.path.join(APP, rel), encoding="utf-8") as f:
		return f.read()


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	try:
		_dates()
		_qc_batches()
		_po_print()
		_template_hsn()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.clear_cache(doctype="Item")
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")
	return R


class _Doc(frappe._dict):
	"""Just enough of a Purchase Invoice for _validate_no_future_dates."""

	def is_new(self):
		return self.get("_new", False)

	def get_doc_before_save(self):
		return self.get("_before")


# ------------------------------------------------------------------------ PI-86 / PI-91
def _dates():
	from alpinos.purchase.purchase_invoice import _validate_no_future_dates as V

	today, tomorrow, last_week = nowdate(), add_days(nowdate(), 1), add_days(nowdate(), -7)
	row = lambda name, d, idx=1: frappe._dict(name=name, payment_date=d, idx=idx)

	def _invoice_date():
		msg = refused(lambda: V(_Doc(_new=True, bill_date=tomorrow, custom_payment_references=[])))
		_assert("Supplier Invoice Date" in msg and "future" in msg, msg)
		V(_Doc(_new=True, bill_date=today, custom_payment_references=[]))
		V(_Doc(_new=True, bill_date=last_week, custom_payment_references=[]))
		before = _Doc(bill_date=last_week, custom_payment_references=[])
		_assert("future" in refused(lambda: V(_Doc(bill_date=tomorrow, _before=before, custom_payment_references=[]))), "changed to tomorrow")
		same = _Doc(bill_date=tomorrow, custom_payment_references=[])
		V(_Doc(bill_date=tomorrow, _before=same, custom_payment_references=[]))   # older record, date untouched

	check("PI-86 Supplier Invoice Date: today and past accepted, a future date refused (new or changed only)", _invoice_date)

	def _payment_date():
		before = _Doc(bill_date=last_week, custom_payment_references=[row("P1", last_week)])
		doc = _Doc(bill_date=last_week, _before=before, custom_payment_references=[row("P1", last_week), row("P2", tomorrow, 2)])
		msg = refused(lambda: V(doc))
		_assert("Row 2" in msg and "Payment Date" in msg and "future" in msg, msg)
		V(_Doc(bill_date=last_week, _before=before, custom_payment_references=[row("P1", last_week), row("P2", today, 2)]))
		old = _Doc(bill_date=last_week, custom_payment_references=[row("P1", tomorrow)])
		V(_Doc(bill_date=last_week, _before=old, custom_payment_references=[row("P1", tomorrow)]))

	check("PI-91 Payment Date: today and past accepted, a future date refused on a new or changed row", _payment_date)

	def _pickers():
		js = _read("alpinos_development/page/purchase_invoice_entry/purchase_invoice_entry.js")
		bill = js[js.index("ed('.field-bill-date'"):][:260]
		_assert("max_date" in bill, "Supplier Invoice Date picker still offers future days")
		pay = js[js.index("fieldname: 'payment_date', fieldtype: 'Date'"):][:320]
		_assert("max_date" in pay, "Payment Date picker still offers future days")

	check("PI-86 / PI-91 pickers stop at today", _pickers)

	# On the site's own invoices (the GRN chain fixture of invoice_test predates the Internal
	# Batch Code rule and stops at QC). Rolled back with the rest.
	def _module_invoice(docstatus, pending=False):
		cond = "and ifnull(custom_supplier_pending_amount, 0) > 1" if pending else ""
		rows = frappe.db.sql(
			f"""select pi.name from `tabPurchase Invoice` pi where pi.is_return = 0 and pi.docstatus = %s
			and ifnull(pi.custom_grn, '') != '' {cond}
			and not exists (select 1 from `tabPurchase Invoice Item` r left join tabItem i on i.name = r.item_code
				where r.parent = pi.name and i.name is null)
			order by pi.creation desc limit 1""",
			docstatus,
		)
		_assert(rows, f"no {'submitted' if docstatus else 'draft'} GRN invoice on this site")
		return rows[0][0]

	def _real_invoice_date():
		inv = frappe.get_doc("Purchase Invoice", _module_invoice(0))
		inv.flags.ignore_permissions = True
		inv.bill_date = add_days(nowdate(), 1)
		msg = refused(inv.save)
		_assert("in the future" in msg, f"{inv.name} future Supplier Invoice Date: {msg or 'saved'}")
		inv.bill_date = nowdate()
		msg = refused(inv.save)
		_assert("in the future" not in msg, f"{inv.name} today refused: {msg}")

	check("PI-86 real save: a GRN invoice refuses a future Supplier Invoice Date, takes today", _real_invoice_date)

	def _real_add_payment():
		from alpinos.purchase import constants as C
		from alpinos.purchase import purchase_invoice as INV

		name = _module_invoice(1, pending=True)
		before = len(frappe.get_doc("Purchase Invoice", name).get("custom_payment_references") or [])
		msg = refused(lambda: INV.add_payment(name, C.UNF_PAYMENT_SUPPLIER, 1, add_days(nowdate(), 1), "Cash"))
		_assert("in the future" in msg, f"{name} Add Payment dated tomorrow: {msg or 'saved'}")
		INV.add_payment(name, C.UNF_PAYMENT_SUPPLIER, 1, nowdate(), "Cash")
		rows = frappe.get_doc("Purchase Invoice", name).get("custom_payment_references") or []
		_assert(len(rows) == before + 1 and str(rows[-1].payment_date) == nowdate(), f"{name} rows {[(r.idx, r.payment_date) for r in rows]}")

	check("PI-91 real Add Payment on a submitted invoice: tomorrow refused, today recorded", _real_add_payment)


# ------------------------------------------------------------------------------ PI-88
def _qc_batches():
	def _qc():
		qc = frappe.new_doc("Purchase QC")
		for code, batch in (("PB-CHSM-400", "B1/11/18"), ("PB-CHSM-400", "B2/11/18"), ("RM-CFP", "B3/11/18"), ("RM-CFP", None), ("OATS", "B9")):
			qc.append("items", {"item_code": code, "supplier_batch_no": batch})
		for i, line in enumerate(qc.items, 1):
			line.idx, line.name = i, f"L{i}"
		return qc

	def _split_lines():
		qc = _qc()
		rows = [
			{"item_code": "PB-CHSM-400", "qc_item_idx": 2},                                  # picked line 2
			{"item_code": "PB-CHSM-400", "qc_item_idx": 1, "supplier_batch_no": "B2/11/18"},  # wrong batch from before
			{"item_code": "PB-CHSM-400", "supplier_batch_no": "B1/11/18"},                   # no line: guessed batch
			{"item_code": "OATS"},                                                          # one line: decides itself
			{"item_code": "RM-CFP", "qc_item_idx": 4, "supplier_batch_no": "TYPED-1"},       # line has no batch: kept
			{"item_code": "RM-CFP", "qc_item": "L3"},                                        # bound line
		]
		for r in rows:
			qc.append("sample_testing", r)
		qc._fill_sample_supplier_batches()
		got = [r.supplier_batch_no for r in qc.sample_testing]
		_assert(got == ["B2/11/18", "B1/11/18", None, "B9", "TYPED-1", "B3/11/18"], got)

	check("PI-88 sample rows of a split SKU show their own line's batch; no Line = no guessed batch", _split_lines)

	def _order_and_page():
		src = _read("alpinos_development/doctype/purchase_qc/purchase_qc.py")
		v = src[src.index("\tdef validate(self):"):src.index("\tdef after_insert(self):")]
		_assert(v.index("_bind_child_rows()") < v.index("_fill_sample_supplier_batches()"), "batches filled before rows are bound")
		js = _read("alpinos_development/page/purchase_qc_entry/purchase_qc_entry.js")
		m = js[js.index("\t_match_line(key, idx, data) {"):js.index("\t_ib_hint()")]
		_assert("if (next === current) return;" not in m, "a Line picked by hand still skips the batch")
		_assert("r.supplier_batch_no ? ' · ' + r.supplier_batch_no" in js, "Line picker does not show the batch")

	check("PI-88 server fills after binding; page refills on a hand-picked Line and shows the batch in the Line list", _order_and_page)


# ------------------------------------------------------------------------------ PI-89
def _po_print():
	def _edited_hsn():
		po_name = frappe.db.get_value("Purchase Order", {"docstatus": ["<", 2]}, "name", order_by="creation desc")
		_assert(po_name, "no Purchase Order on this site")
		po = frappe.get_doc("Purchase Order", po_name)
		master = frappe.db.get_value("Item", po.items[0].item_code, "gst_hsn_code")
		po.items[0].custom_hsn_code = "21069099"
		if master == "21069099":
			po.items[0].custom_hsn_code = "19041090"
		edited = po.items[0].custom_hsn_code
		from alpinos.purchase.print_formats import PO_PF_NAME

		html = frappe.get_print("Purchase Order", po.name, PO_PF_NAME, doc=po, no_letterhead=1)
		_assert(html.count(edited) >= 2, f"edited HSN {edited} printed {html.count(edited)} times (line + HSN breakup expected)")
		if master and len(po.items) == 1:
			_assert(master not in html, f"Item Master HSN {master} still printed")

	check("PI-89 PO print shows the HSN edited on the order line, on the line and in the HSN-wise breakup", _edited_hsn)


# ------------------------------------------------------------------------------ PI-92
def _template_hsn():
	from alpinos import item_hsn

	def _rule():
		item_hsn.setup()
		frappe.clear_cache(doctype="Item")
		rule = frappe.get_meta("Item").get_field("gst_hsn_code").mandatory_depends_on or ""
		_assert("!doc.has_variants" in rule, rule)

	check("PI-92 form: HSN/SAC mandatory rule leaves out Has Variant items", _rule)

	created = {}

	def _template_saves():
		src = frappe.db.get_value("Item", {"has_variants": 1, "is_sales_item": 1, "disabled": 0}, "name")
		_assert(src, "no template item on this site")
		doc = frappe.copy_doc(frappe.get_doc("Item", src))
		doc.item_code = doc.item_name = "PF92-" + frappe.generate_hash(length=5).upper()
		doc.gst_hsn_code = None
		doc.insert(ignore_permissions=True)
		created["name"] = doc.name
		_assert(frappe.db.get_value("Item", doc.name, "is_sales_item") == 1, "Is Sales Item lost on insert")
		doc.reload()
		doc.description = "edited"
		doc.save(ignore_permissions=True)
		_assert(frappe.db.get_value("Item", doc.name, ["is_sales_item", "gst_hsn_code"]) == (1, None), "after edit")
		_assert(not doc.flags.get("alp_restore_sales_item"), "flag left behind")

	check("PI-92 a new template (Has Variant) with no HSN/SAC saves and edits, and stays a sales item", _template_saves)

	def _template_with_variants_saves():
		rows = frappe.db.sql(
			"""select t.name from tabItem t
			where t.has_variants = 1 and t.disabled = 0 and ifnull(t.gst_hsn_code, '') = ''
			and exists (select 1 from tabItem v where v.variant_of = t.name and ifnull(v.gst_hsn_code, '') = '')
			and exists (select 1 from tabItem v where v.variant_of = t.name and ifnull(v.gst_hsn_code, '') != '')
			limit 1"""
		)
		_assert(rows, "no template here with variants both with and without HSN/SAC")
		name = rows[0][0]
		before = dict(frappe.get_all("Item", {"variant_of": name}, ["name", "gst_hsn_code"], as_list=True))
		doc = frappe.get_doc("Item", name)
		doc.description = (doc.description or "") + " "
		doc.save(ignore_permissions=True)
		after = dict(frappe.get_all("Item", {"variant_of": name}, ["name", "gst_hsn_code"], as_list=True))
		_assert(after == before, f"variant HSN/SAC changed: {before} -> {after}")
		_assert(frappe.db.get_value("Item", name, "is_sales_item") == 1, "template lost Is Sales Item")
		sales = frappe.get_all("Item", {"variant_of": name}, pluck="is_sales_item")
		_assert(all(sales), "a variant lost Is Sales Item")
		_assert(name not in (frappe.flags.get("alp_hsn_sync") or ()), "sync flag left behind")

	check("PI-92 an existing template with no HSN/SAC saves; its variants keep their own HSN/SAC", _template_with_variants_saves)

	def _variant_still_required():
		if not frappe.db.get_single_value("GST Settings", "validate_hsn_code"):
			return
		variant = frappe.db.get_value("Item", {"variant_of": ["is", "set"], "is_sales_item": 1, "disabled": 0}, "name")
		if not variant:
			return
		doc = frappe.get_doc("Item", variant)
		doc.gst_hsn_code = None
		_assert("HSN/SAC" in refused(lambda: doc.save(ignore_permissions=True)), "a variant saved without HSN/SAC")

	check("PI-92 a variant (the item actually sold) still needs HSN/SAC", _variant_still_required)

	def _normal_still_required():
		if not frappe.db.get_single_value("GST Settings", "validate_hsn_code"):
			return
		name = frappe.db.get_value("Item", {"has_variants": 0, "is_sales_item": 1, "gst_hsn_code": ["is", "set"], "disabled": 0}, "name")
		doc = frappe.get_doc("Item", name)
		doc.gst_hsn_code = None
		msg = refused(lambda: doc.save(ignore_permissions=True))
		_assert("HSN/SAC" in msg, msg)

	check("PI-92 an ordinary sales item still needs HSN/SAC", _normal_still_required)
