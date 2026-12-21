"""Changes(HP) #131-#137 (4 Dec 2026). TEST sites only; everything is rolled back.

#131 same GST No + same Customer Name refused, also inside a family; #133 item images (page lookup,
PDF); #134 the address starts with the address (no Site Name), still found by its Site Name;
#136 Set Up Buyer Catalog opens / creates the buyer's catalog with its first Quotation's SKUs;
#137 the Buyer Order Form takes the quantity to whole boxes like the Quotation page.
#132 / #135 are screen-only (checked in the browser).

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.changes_hp_131_137_test.run
"""

import frappe
from frappe.utils import cint, flt

R = []
TAG = "HP131" + frappe.generate_hash(length=4).upper()
BUYER = "OBM-2026-00169"  # Approved, priced Buyer Catalog (as changes_hp_126_test)
F = frappe._dict()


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
		frappe.clear_cache()
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")
	return R


def _refused(fn):
	frappe.db.savepoint("hp131")
	try:
		fn()
	except Exception as e:
		frappe.db.rollback(save_point="hp131")
		frappe.clear_messages()
		return str(e)
	return ""


def _new_like(src, **changes):
	"""A new, unsaved Buyer Master: the source's fields, no Customer, as a user would type it."""
	doc = frappe.copy_doc(frappe.get_doc("Buyer Master", src))
	for f in ("customer", "customer_id", "parent_buyer"):
		doc.set(f, None)
	doc.is_parent = 0
	doc.update(changes)
	return doc


def _draft(buyer_name):
	from alpinos.offline_sales import order_link as L

	buyer = frappe.get_doc("Buyer Master", buyer_name)
	billing, shipping = L._addresses(buyer)
	items = [r.item_code for r in L.visible_items(buyer, limit=2)]
	header = L._header(buyer, {"billing_address": billing[0]["address"], "shipping_address": (shipping or billing)[0]["address"], "contact_person": "", "remarks": TAG})
	rows = L._priced_rows(buyer, [{"item_code": i, "qty": 12} for i in items], header["site"])
	q = frappe.new_doc("Quotation")
	q.update({"quotation_to": "Buyer Master", "party_name": buyer_name, "company": L._company(buyer), "order_type": buyer.customer_type})
	L._apply(q, buyer, header, rows)
	q.insert(ignore_permissions=True)
	return q


def _run():
	from alpinos.offline_sales import buyer_create, buyer_rules

	# ------------------------------------------------------------------ #131
	src = frappe.db.get_value(
		"Buyer Master",
		{"gst_no": ("is", "set"), "buyer_status": ("!=", "Cancelled"), "gst_type": "Registered Business"},
		["name", "gst_no", "customer_business_name"],
		as_dict=True,
		order_by="creation asc",
	)
	_assert(src, "no Registered buyer with a GST No on this site")
	first = buyer_rules.find_same_gst_and_name(src.gst_no, src.customer_business_name)  # the oldest of that pair

	def same_pair_refused():
		doc = _new_like(src.name, customer_business_name="  " + src.customer_business_name.upper() + " ")
		msg = _refused(lambda: buyer_rules.validate_same_gst_and_name(doc))
		_assert("Buyer already exists with the same GST Number and Customer Name. Existing Buyer Master:" in msg, msg)
		_assert(first.name in msg and "href=" in msg, f"no link to {first.name}: {msg}")

	check("#131 same GST No + Customer Name (any case / spaces) is refused, with a link to the buyer", same_pair_refused)

	def same_pair_refused_on_insert():
		doc = _new_like(src.name)
		msg = _refused(lambda: doc.insert(ignore_permissions=True))
		_assert("Buyer already exists with the same GST Number and Customer Name" in msg, msg)

	check("#131 the Buyer Master save itself refuses it", same_pair_refused_on_insert)

	def family_refused():
		fam = frappe.db.get_value(
			"Buyer Master",
			{"parent_buyer": ("is", "set"), "gst_no": ("is", "set"), "buyer_status": ("!=", "Cancelled")},
			["name", "parent_buyer", "gst_no", "customer_business_name"],
			as_dict=True,
		)
		if not fam:
			return
		doc = _new_like(fam.name, parent_buyer=fam.parent_buyer)
		# the old rule lets a site of the same parent share the GSTIN
		_assert(not buyer_rules.find_duplicate("Registered Business", fam.gst_no, parent_buyer=fam.parent_buyer), "family exception gone")
		msg = _refused(lambda: buyer_rules.validate_same_gst_and_name(doc))
		_assert("same GST Number and Customer Name" in msg, f"site of {fam.parent_buyer} accepted: {msg}")

	check("#131 also refused for a site of the same parent (no family exception)", family_refused)

	def other_name_not_this_rule():
		doc = _new_like(src.name, customer_business_name=src.customer_business_name + " " + TAG)
		_assert(not _refused(lambda: buyer_rules.validate_same_gst_and_name(doc)), "a different name was refused by #131")

	check("#131 a different Customer Name is not this rule (the GSTIN rule stays as it was)", other_name_not_this_rule)

	def cancelled_ignored():
		frappe.db.sql(
			"""UPDATE `tabBuyer Master` SET buyer_status='Cancelled'
			WHERE UPPER(TRIM(gst_no))=%s AND LOWER(TRIM(customer_business_name))=%s""",
			(src.gst_no.strip().upper(), src.customer_business_name.strip().lower()),
		)
		_assert(not buyer_rules.find_same_gst_and_name(src.gst_no, src.customer_business_name), "a Cancelled buyer still blocks")
		frappe.db.rollback(save_point="hp131_cancel")

	frappe.db.savepoint("hp131_cancel")
	check("#131 a Cancelled buyer with that pair does not block", cancelled_ignored)

	def legacy_left_alone():
		pair = frappe.db.sql(
			"""SELECT MAX(name) FROM `tabBuyer Master` WHERE IFNULL(gst_no,'')!='' AND IFNULL(buyer_status,'')!='Cancelled'
			GROUP BY UPPER(TRIM(gst_no)), LOWER(TRIM(customer_business_name)) HAVING COUNT(*) > 1 LIMIT 1"""
		)
		if not pair:
			return
		doc = frappe.get_doc("Buyer Master", pair[0][0])
		before = frappe.get_doc("Buyer Master", pair[0][0])
		_assert(not _refused(lambda: buyer_rules.validate_same_gst_and_name(doc, before)), "an old pair was refused on an unrelated save")
		doc.customer_business_name = doc.customer_business_name + " "  # only spacing: still the same pair
		_assert(not _refused(lambda: buyer_rules.validate_same_gst_and_name(doc, before)), "a spacing-only edit was refused")

	check("#131 an old duplicate pair saves as long as GST No / name are not changed", legacy_left_alone)

	def modal_check():
		r = buyer_create.check_duplicate("Registered Business", src.gst_no, None, src.customer_business_name)
		_assert(r and r.get("html") and "Existing Buyer Master" in r["message"] and r["buyer"] == first.name, f"{r}")

	check("#131 the Create New Buyer modal's live check shows the same message", modal_check)

	# ------------------------------------------------------------------ #134
	from alpinos.offline_sales import opportunity as OPP

	def no_site_in_address():
		text = OPP.full_address_line(frappe._dict(
			custom_site_name="PN-1", address_line1="Near Kameshwar Mandir Akhnoor", city="Jammu",
			state="Jammu and Kashmir", pincode="181201",
		))
		_assert(text == "Near Kameshwar Mandir Akhnoor, Jammu, Jammu and Kashmir - 181201", text)

	check("#134 the address starts with the address, not the Site Name", no_site_in_address)

	def site_still_finds():
		row = frappe.db.sql(
			"""SELECT a.custom_site_name, bm.name FROM tabAddress a
			JOIN `tabDynamic Link` dl ON dl.parent=a.name AND dl.parenttype='Address' AND dl.link_doctype='Customer'
			JOIN `tabBuyer Master` bm ON bm.customer=dl.link_name
			WHERE IFNULL(a.custom_site_name,'')!='' AND IFNULL(a.is_primary_address,0)=1 LIMIT 1""",
			as_dict=True,
		)
		if not row:
			return
		rows = OPP.address_query("Address", row[0].custom_site_name, "name", 0, 50, {"party_name": row[0].name, "kind": "billing"})
		_assert(rows, f"site {row[0].custom_site_name} no longer finds its address")
		_assert(all(not t.startswith(row[0].custom_site_name + ",") for _n, t in rows), f"{rows}")

	check("#134 typing the Site Name in the picker still finds the address", site_still_finds)

	# ------------------------------------------------------------------ #133
	from alpinos.offline_sales import quotation_page as QP
	from alpinos.offline_sales import quotation_print

	def images():
		with_img = frappe.db.get_value("Item", {"image": ("is", "set"), "disabled": 0}, ["name", "image"], as_dict=True)
		without = frappe.db.get_value("Item", {"image": ("is", "not set"), "disabled": 0}, "name")
		got = QP.item_images([with_img.name, without])
		_assert(got.get(with_img.name) == with_img.image and got.get(without) == "", f"{got}")

	check("#133 the page's image lookup returns each SKU's Item Master image", images)

	if not frappe.db.exists("Buyer Master", BUYER):
		R.append(("ERR ", "fixture", f"{BUYER} is not on this site"))
		return
	q = _draft(BUYER)
	F.q = q.name

	def pdf_image():
		quotation_print.execute()
		code = q.items[0].item_code
		frappe.db.set_value("Item", code, "image", "/files/hp133-test.png")
		q.items[0].db_set("image", None)
		html = frappe.get_print("Quotation", q.name, quotation_print.PF_NAME, doc=frappe.get_doc("Quotation", q.name))
		_assert('class="sku-img"' in html and "hp133-test.png" in html, "no item image in the PDF table")

	check("#133 the Quotation PDF shows the item image beside SKU and SKU Name", pdf_image)

	# ------------------------------------------------------------------ #136
	from alpinos import offline_buyer_api as API

	bm = frappe.get_doc("Buyer Master", BUYER)
	for cat in frappe.get_all("Buyer Items", filters={"buyer": bm.customer}, pluck="name"):
		frappe.db.delete("Buyer Item", {"parent": cat})
		frappe.db.delete("Buyer Items", {"name": cat})
	has_so = frappe.db.exists("Sales Order", {"customer": bm.customer, "docstatus": ("<", 2)})

	def creates_and_links():
		r = API.catalog_for_buyer(BUYER)
		F.cat = r["name"]
		_assert(r["created"] == 1, f"{r}")
		doc = frappe.get_doc("Buyer Items", r["name"])
		_assert(doc.buyer == bm.customer, f"linked to {doc.buyer}")
		_assert(doc.title == f"{bm.customer_business_name} Catalogue", doc.title)
		if has_so:
			_assert(r["preselect"] == [], "SKUs preselected for a buyer that already has a Sales Order")

	check("#136 a buyer without a catalog gets one created and linked (<name> Catalogue)", creates_and_links)

	def opens_existing():
		r = API.catalog_for_buyer(BUYER)
		_assert(r["name"] == F.cat and r["created"] == 0, f"{r}")

	check("#136 the next time it opens the same catalog", opens_existing)

	def preselect_first_quotation():
		frappe.db.delete("Sales Order", {"customer": bm.customer})  # raw, rolled back: a buyer with no order yet
		first = frappe.get_all(
			"Quotation", filters={"quotation_to": "Buyer Master", "party_name": BUYER, "docstatus": ("<", 2)},
			order_by="creation asc", limit=1, pluck="name",
		)[0]
		r = API.catalog_for_buyer(BUYER)
		want = []
		for it in frappe.get_all("Quotation Item", filters={"parent": first}, fields=["item_code", "custom_mrp"], order_by="idx"):
			key = {"item_code": it.item_code, "mrp": flt(it.custom_mrp)}
			if key not in want:
				want.append(key)
		_assert(r["quotation"] == first and r["preselect"] == want, f"{r} vs {first} {want}")

	check("#136 no Sales Order yet: the first Quotation's SKUs and MRPs are preselected", preselect_first_quotation)

	def not_once_items_saved():
		doc = frappe.get_doc("Buyer Items", F.cat)
		doc.append("items", {"item_code": q.items[0].item_code, "mrp": q.items[0].custom_mrp, "margin_percent": 10})
		doc.flags.ignore_validate = True
		doc.save(ignore_permissions=True)
		_assert(API.catalog_for_buyer(BUYER)["preselect"] == [], "preselect on a catalog that has items")

	check("#136 a catalog that already has items is opened as it is (nothing preselected)", not_once_items_saved)

	def officer_refused():
		from alpinos.offline_sales import catalog_gate

		real = catalog_gate.is_sales_officer_only
		catalog_gate.is_sales_officer_only = lambda *a, **k: True
		try:
			frappe.db.delete("Buyer Item", {"parent": F.cat})
			frappe.db.delete("Buyer Items", {"name": F.cat})
			msg = _refused(lambda: API.catalog_for_buyer(BUYER))
		finally:
			catalog_gate.is_sales_officer_only = real
		_assert("Sales Officer cannot create or change Buyer Catalog" in msg, msg)

	check("#136 a Sales Officer cannot create the catalog this way either", officer_refused)

	# ------------------------------------------------------------------ #137
	from alpinos.offline_sales import order_link as L
	from alpinos.sales_order_api import get_box_conversion_factor

	buyer = frappe.get_doc("Buyer Master", BUYER)
	code = next(
		(i.item_code for i in L.visible_items(buyer, limit=50) if flt(get_box_conversion_factor(i.item_code, strict=1)) > 1),
		None,
	)
	if not code:
		# a site whose catalog SKUs have no Box UOM (local copies): give one a box of 12, rolled back
		code = L.visible_items(buyer, limit=1)[0].item_code
		frappe.get_doc({
			"doctype": "UOM Conversion Detail", "parent": code, "parenttype": "Item", "parentfield": "uoms",
			"uom": "Box", "conversion_factor": 12, "name": frappe.generate_hash(length=10),
		}).db_insert()
	factor = cint(get_box_conversion_factor(code, strict=1))
	ctype = buyer.customer_type

	def set_rule(up, down, exclude=0):
		frappe.db.set_value("Alpino Customer Type", ctype, {"round_up": up, "round_down": down})
		frappe.db.set_value("Buyer Master", BUYER, "box_conversion_exclusion", exclude)
		buyer.box_conversion_exclusion = exclude

	def round_up():
		set_rule(1, 0)
		r = L._priced_rows(buyer, [{"item_code": code, "qty": factor + 1}])[0]
		_assert(r["qty"] == 2 * factor and r["entered_qty"] == factor + 1, f"{r['qty']} from {factor + 1} (box {factor})")
		_assert("rounded up" in r["box_note"], r["box_note"])
		_assert(flt(r["amount"]) == flt(L.price(buyer.customer, code, 2 * factor)["amount"]), "priced on the entered quantity")

	check("#137 Round Up: the quantity goes to the next whole box and is priced on it", round_up)

	def round_down():
		set_rule(0, 1)
		r = L._priced_rows(buyer, [{"item_code": code, "qty": 2 * factor + 1}])[0]
		_assert(r["qty"] == 2 * factor and "rounded down" in r["box_note"], f"{r['qty']} {r['box_note']}")
		msg = _refused(lambda: L._priced_rows(buyer, [{"item_code": code, "qty": 1}]))
		_assert("less than one box" in msg, msg)

	check("#137 Round Down: the last whole box; below one box is refused", round_down)

	def whole_boxes_and_exclusion():
		set_rule(1, 0)
		r = L._priced_rows(buyer, [{"item_code": code, "qty": factor}])[0]
		_assert(r["qty"] == factor and not r["box_note"], f"{r}")
		set_rule(1, 0, exclude=1)
		r = L._priced_rows(buyer, [{"item_code": code, "qty": factor + 1}])[0]
		_assert(r["qty"] == factor + 1 and not r["box_note"], f"exclusion changed it: {r['qty']}")

	check("#137 whole boxes stay; Box Conversion Exclusion keeps the quantity as entered", whole_boxes_and_exclusion)

	def submitted_rounded():
		set_rule(1, 0)
		billing, shipping = L._addresses(buyer)
		data = {
			"billing_address": billing[0]["address"], "shipping_address": (shipping or billing)[0]["address"],
			"contact_person": TAG, "remarks": TAG, "rows": [{"item_code": code, "qty": factor + 1}],
		}
		header = L._header(buyer, data)
		rows = L._priced_rows(buyer, data["rows"], header["site"])
		qn = frappe.new_doc("Quotation")
		qn.update({"quotation_to": "Buyer Master", "party_name": BUYER, "company": L._company(buyer), "order_type": buyer.customer_type})
		L._apply(qn, buyer, header, rows)
		_assert(cint(qn.items[0].qty) == 2 * factor, f"Draft Quotation got {qn.items[0].qty}")

	check("#137 the Draft Quotation from the form carries the rounded quantity", submitted_rounded)
