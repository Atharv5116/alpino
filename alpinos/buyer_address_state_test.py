"""Sales Order Entry: one Buyer Master address that India Compliance refuses no longer stops the family.

Live, 9 Dec 2026: picking Reliance Retail Limited on Alpino Sales Order Entry showed
"Missing Mandatory Field: State is a required field for Indian Address". The page loads the
addresses of every Buyer Master in the family (115 sites for Reliance); one row without a
State on any of them stopped the load, and the message never said which row.

Now that row is skipped, one orange alert names its Buyer Master and site, and every other
address loads. Saving that Buyer Master itself still refuses the row.

16 Dec 2026: the same popup on "Update Sales Order" (SOR-2627-06985). A line whose discount %
differs from the Buyer Master is written back to it, and that save re-created the buyer's
addresses the strict way. The write-back now leaves addresses alone.
TEST sites only; everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.buyer_address_state_test.run
"""

import frappe

from alpinos import sales_order_offline_buyer as S

R = []
TAG = "BAS" + frappe.generate_hash(length=4).upper()
PARENT = "Reliance Retail Limited"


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
	sp = "bas_" + frappe.generate_hash(length=6)
	frappe.db.savepoint(sp)
	try:
		fn()
	except Exception as e:
		frappe.db.rollback(save_point=sp)
		frappe.clear_messages()
		return frappe.utils.strip_html(str(e)) or type(e).__name__
	return ""


def _add_row(master, **row):
	d = frappe.get_doc(
		{
			"doctype": "Buyer Address",
			"parent": master,
			"parenttype": "Buyer Master",
			"parentfield": "addresses",
			"idx": 900 + len(frappe.get_all("Buyer Address", {"parent": master})),
			"country": "India",
			**row,
		}
	)
	d.db_insert()
	return d.name


def _addresses_with_line(line):
	return frappe.get_all("Address", {"address_line1": line}, ["name", "state"])


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	try:
		_cases()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)} {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")


def _cases():
	fam = S.buyer_family_customers(PARENT)
	child = frappe.db.get_value(
		"Buyer Master",
		{"customer": ["in", [c for c in fam if c != PARENT]], "parent_buyer": ["is", "set"]},
		["name", "customer"],
		as_dict=True,
		order_by="name asc",
	)
	if not child or len(fam) < 3:
		R.append(("FAIL", "fixture: a Reliance family with child sites", str(fam)[:120]))
		return

	no_state_line = f"{TAG} no state line"
	bad_pin_line = f"{TAG} wrong pin line"
	no_state_site, bad_pin_site = f"{TAG} SITE A", f"{TAG} SITE B"
	no_state_row = _add_row(child.name, site_name=no_state_site, address_line=no_state_line, city="Mumbai", pincode="400053")
	bad_pin_row = _add_row(child.name, site_name=bad_pin_site, address_line=bad_pin_line, city="Mumbai", state="Maharashtra", pincode="110001")

	def ic_refuses_on_its_own():
		err = refused(lambda: S._ensure_address_doc(
			child.customer, address_type="Billing", line1=no_state_line, city="Mumbai",
			state=None, country="India", pincode="400053",
		))
		_assert("State is a required field for Indian Address" in err, f"India Compliance not active here? got {err!r}")

	check("India Compliance refuses an Indian Address without State (outside the family sync)", ic_refuses_on_its_own)

	result = {}

	def family_loads():
		frappe.clear_messages()
		result.update(S.sync_offline_buyer_master_addresses(PARENT) or {})
		_assert(result.get("default_billing"), f"no billing default: {result}")
		_assert(result.get("default_shipping"), f"no shipping default: {result}")

	check("Sales Order Entry: the parent's family loads despite the two bad rows", family_loads)

	def one_alert_names_rows():
		log = frappe.local.message_log or []
		texts = [frappe.utils.strip_html(m.get("message") if isinstance(m, dict) else str(m)) for m in log]
		_assert(not any((m.get("title") if isinstance(m, dict) else "") == "Missing Mandatory Field" for m in log),
			"India Compliance's popup still in the response")
		alerts = [m for m in log if isinstance(m, dict) and m.get("alert")]
		_assert(len(alerts) == 1, f"expected one alert, got {texts}")
		t = frappe.utils.strip_html(alerts[0].get("message"))
		for bit in (child.name, no_state_site, bad_pin_site, "State is a required field", "Postal Code"):
			_assert(bit in t, f"{bit!r} missing from alert: {t}")
		_assert(alerts[0].get("indicator") == "orange", alerts[0].get("indicator"))

	check("one orange alert names the Buyer Master, both sites and why; no Missing Mandatory Field popup", one_alert_names_rows)

	def skipped_rows_not_created():
		_assert(not _addresses_with_line(no_state_line), "Address created for the no-State row")
		_assert(not _addresses_with_line(bad_pin_line), "Address created for the wrong-PIN row")
		_assert(frappe.flags.get("alp_skipped_addresses") is None, "skip list left on frappe.flags")

	check("the two bad rows make no Address; nothing left on frappe.flags", skipped_rows_not_created)

	def good_rows_still_there():
		good = frappe.get_all(
			"Buyer Address",
			filters={"parent": child.name, "name": ["not in", [no_state_row, bad_pin_row]], "address_line": ["is", "set"]},
			fields=["address_line", "city", "pincode"],
		)
		_assert(good, "child has no other rows to compare")
		for g in good:
			_assert(S._find_customer_address(child.customer, g.address_line[:240], g.city, g.pincode),
				f"good row not materialised: {g.address_line}")

	check("the same master's good rows are still Addresses", good_rows_still_there)

	def child_customer_loads():
		frappe.clear_messages()
		r = S.sync_offline_buyer_master_addresses(child.customer) or {}
		_assert(r.get("default_billing"), f"child sync failed: {r}")

	check("picking the child site's customer also loads", child_customer_loads)

	def buyer_master_save_still_strict():
		err = refused(lambda: S.sync_obm_to_customer_party(frappe.get_doc("Buyer Master", child.name)))
		_assert(err, "Buyer Master sync accepted a row without State")
		_assert("State is a required field" in err or "Postal Code" in err, err)

	check("saving that Buyer Master still refuses the bad row (strict there)", buyer_master_save_still_strict)

	def fixed_row_loads_quietly():
		frappe.db.set_value("Buyer Address", no_state_row, "state", "Maharashtra", update_modified=False)
		frappe.db.delete("Buyer Address", {"name": bad_pin_row})
		frappe.clear_messages()
		S.sync_offline_buyer_master_addresses(PARENT)
		rows = _addresses_with_line(no_state_line)
		_assert(len(rows) == 1 and rows[0].state == "Maharashtra", f"fixed row not created once: {rows}")
		_assert(not [m for m in (frappe.local.message_log or []) if isinstance(m, dict) and m.get("alert")],
			"alert still shown after the fix")

	check("once the State is filled the row loads and no alert shows", fixed_row_loads_quietly)

	_order_save_cases()


def _order_save_cases():
	"""Saving an order must not fail because of an address row on the buyer's master."""
	from alpinos import sales_order_api as A

	so = frappe.db.sql(
		"""SELECT so.name, so.customer, bm.name AS master FROM `tabSales Order` so
		INNER JOIN `tabBuyer Master` bm ON bm.customer = so.customer
		WHERE so.docstatus = 0 AND so.customer LIKE %s
			AND EXISTS (SELECT 1 FROM `tabSales Order Item` i WHERE i.parent = so.name AND i.custom_flat_discount > 1)
		ORDER BY so.creation DESC LIMIT 1""",
		(PARENT + "%",), as_dict=True,
	)
	if not so:
		R.append(("FAIL", "fixture: a draft Reliance order with a discount", ""))
		return
	so = so[0]
	master = frappe.db.get_value("Buyer Master", {"customer": so.customer}, "name")
	line = f"{TAG} order save no state"
	_add_row(master, site_name=f"{TAG} SITE C", address_line=line, city="Gurgaon", pincode="122001")
	frappe.clear_document_cache("Buyer Master", master)
	p = A.get_so_entry_payload(so.name)
	item = next(i for i in p["items"] if i["flat_discount"] > 1)
	# the names sales_order_entry.js sends on save
	for i in p["items"]:
		i.update(custom_box=i["box"], custom_customer_mrp=i["mrp"], custom_gst_percent=i["gst_percent"],
			custom_flat_discount=i["flat_discount"], custom_offer=i["offer"], custom_additional_discount=i["additional_discount"])

	def margin_of(code):
		return frappe.db.get_value(_margin_doctype(), {"parent": master, "sku": code}, "margin_percent")

	# the master holds another discount for this item, so the order's value is written back
	frappe.db.delete(_margin_doctype(), {"parent": master, "sku": item["item_code"]})
	frappe.clear_document_cache("Buyer Master", master)
	from alpinos.dispatch_date_utils import get_default_dispatch_date

	dispatch = str(get_default_dispatch_date()["date"])

	def save(fn_name, **kw):
		r = getattr(A, fn_name)(
			customer=p["customer"], order_type=p["order_type"],
			company=frappe.db.get_value("Sales Order", so.name, "company"),
			items=frappe.as_json(p["items"]), cash_discount=p["custom_cash_discount"],
			delivery_date=dispatch, dispatch_date=dispatch,
			billing_address=p["billing_address"], shipping_address=p["shipping_address"],
			taxes_and_charges=p["taxes_and_charges"], site_name=p["site_name"], **kw,
		)
		# here the discount is written back when the order is submitted, not on the draft save
		from alpinos.sales_order_offline_buyer import update_buyer_catalog_on_submit

		update_buyer_catalog_on_submit(frappe.get_doc("Sales Order", r["name"]))
		return r

	def update_saves():
		_assert(frappe.utils.flt(margin_of(item["item_code"])) != item["flat_discount"], "fixture: margin already equal")
		frappe.clear_messages()
		before = frappe.db.get_value("Sales Order", so.name, "modified")
		r = save("update_sales_order", name=so.name, po_no=p["po_no"])
		_assert(r["name"] == so.name, str(r))
		_assert(frappe.db.get_value("Sales Order", so.name, "modified") != before, "order not saved")

	check("Update Sales Order saves with a changed discount although the buyer has a no-State row", update_saves)

	def margin_written():
		_assert(frappe.utils.flt(margin_of(item["item_code"])) == item["flat_discount"],
			f"{margin_of(item['item_code'])} != {item['flat_discount']}")

	check("the changed discount still reaches the Buyer Master", margin_written)

	def no_address_made():
		_assert(not _addresses_with_line(line), "Address created for the no-State row")

	check("the order save makes no Address for the bad row", no_address_made)

	def master_form_still_strict():
		err = refused(lambda: frappe.get_doc("Buyer Master", master).save())
		_assert("state" in err.lower(), err or "Buyer Master saved with a no-State row")

	check("saving the Buyer Master form itself still asks for the State", master_form_still_strict)

	_customer_address_case(so, master, item, save, margin_of)


def _customer_address_case(so, master, item, save, margin_of):
	"""Live, SOR-2627-06985: the State was missing on the Customer's own primary Address, not on a
	Buyer Master row. The write-back saved the Customer too, and that re-saves this Address."""
	addr = frappe.db.get_value("Customer", so.customer, "customer_primary_address") or frappe.get_all(
		"Address", {"link_doctype": "Customer", "link_name": so.customer}, pluck="name")[0]
	frappe.db.set_value("Customer", so.customer, "customer_primary_address", addr, update_modified=False)
	frappe.db.set_value("Address", addr, {"state": None, "is_primary_address": 0}, update_modified=False)
	frappe.db.delete("Buyer Address", {"parent": master, "site_name": ["like", TAG + "%"]})
	frappe.db.delete(_margin_doctype(), {"parent": master, "sku": item["item_code"]})
	frappe.clear_document_cache("Buyer Master", master)
	frappe.clear_document_cache("Customer", so.customer)
	frappe.clear_document_cache("Address", addr)
	cust_before = frappe.db.get_value("Customer", so.customer, "modified")

	def customer_save_refused():
		err = refused(lambda: frappe.get_doc("Customer", so.customer).save())
		_assert("State is a required field for Indian Address" in err, f"fixture: Customer saved, {err!r}")

	check("fixture: this Customer's primary Address has no State and India Compliance refuses it", customer_save_refused)

	def saves(fn_name, **kw):
		def go():
			frappe.db.delete(_margin_doctype(), {"parent": master, "sku": item["item_code"]})
			frappe.clear_document_cache("Buyer Master", master)
			r = save(fn_name, **kw)
			_assert(r and r.get("name"), str(r))
			_assert(frappe.utils.flt(margin_of(item["item_code"])) == item["flat_discount"], "discount not written back")
		return go

	check("Update Sales Order saves although the Customer's primary Address has no State", saves("update_sales_order", name=so.name))
	check("Create Sales Order saves although the Customer's primary Address has no State", saves("create_sales_order", po_no=f"{TAG}-PO", only_invoice=1))

	def party_untouched():
		_assert(frappe.db.get_value("Customer", so.customer, "modified") == cust_before, "Customer was re-saved by the order")
		_assert(not frappe.db.get_value("Address", addr, "state"), "Address changed by the order")

	check("the order save changes neither the Customer nor its Address", party_untouched)


def _margin_doctype():
	return frappe.get_meta("Buyer Master").get_field("margins").options
