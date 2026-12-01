"""New Item Details and its Web Form, shipped with the app (Hetvi 1 Dec 2026). TEST sites only; rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.new_item_details_test.run
  or  bench --site <site> execute alpinos.new_item_details_test.run
"""

import json

import frappe

R = []
DT = "New Item Details"
WF = "item-details-form"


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
		frappe.flags.in_web_form = False
		frappe.set_user("Administrator")
		frappe.clear_cache(doctype=DT)
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")
	return R


def _name(tag):
	return f"NID TEST {tag} {frappe.generate_hash(length=6)}"


def _accept(values):
	from frappe.website.doctype.web_form.web_form import accept

	try:
		return accept(WF, json.dumps({"doctype": DT, "web_form_name": WF, **values}))
	finally:
		frappe.flags.in_web_form = False


def _raises(fn, text):
	try:
		fn()
	except Exception as e:
		frappe.db.rollback(save_point="nid_check")
		_assert(text.lower() in str(e).lower(), f"refused with {type(e).__name__}: {e}")
		return
	raise AssertionError("was not refused")


def _run():
	frappe.db.savepoint("nid_check")

	def standard():
		d = frappe.db.get_value("DocType", DT, ["custom", "module", "autoname", "is_submittable"], as_dict=True)
		_assert(d and not d.custom, f"DocType {d}")
		_assert(d.module == "Alpinos Development", d.module)
		_assert(d.autoname == "field:item_name", d.autoname)
		_assert(d.is_submittable, "no longer submittable")

	check("the DocType ships with the app (Alpinos Development), named by Item Name, submittable", standard)

	def item_name_field():
		f = frappe.get_meta(DT).get_field("item_name")
		_assert(f.reqd and not f.read_only and f.unique, f"reqd {f.reqd} read_only {f.read_only} unique {f.unique}")
		_assert(not f.options and not f.print_hide, f"options {f.options!r} print_hide {f.print_hide}")

	check("Item Name is typed in: required, editable, unique, printed", item_name_field)

	def perms():
		# the rows the app ships (DocPerm); a site's Role Permission Manager rows (Custom DocPerm) override
		# them on that site and are left alone (UAT has its own since 24 Nov, prod has none)
		rows = {
			p.role: {k for k in ("read", "write", "create", "delete", "submit") if p.get(k)}
			for p in frappe.get_all("DocPerm", filters={"parent": DT, "permlevel": 0}, fields=["*"])
		}
		want = {
			"System Manager": {"read", "write", "create", "delete", "submit"},
			"Warehouse Admin": {"read", "write", "create"},
			"Accounts Manager": {"read", "write"},
		}
		_assert(rows == want, f"{rows}")

	check("shipped permissions as built on prod: System Manager, Warehouse Admin, Accounts Manager", perms)

	def needs_name():
		_raises(lambda: frappe.get_doc({"doctype": DT, "sku": "NID-1"}).insert(), "Item Name")

	check("an entry without Item Name is refused", needs_name)

	def named_and_unique():
		n = _name("A")
		doc = frappe.get_doc({"doctype": DT, "item_name": n, "sku": "NID-A", "gst_": 5}).insert()
		_assert(doc.name == n, doc.name)
		frappe.db.savepoint("nid_check")
		_raises(lambda: frappe.get_doc({"doctype": DT, "item_name": n}).insert(), "")

	check("an entry is named by its Item Name; the same Item Name twice is refused", named_and_unique)

	def web_form_setup():
		w = frappe.get_doc("Web Form", WF)
		_assert(w.is_standard and w.module == "Alpinos Development", f"standard {w.is_standard} module {w.module}")
		_assert(w.published and w.login_required and w.doc_type == DT, f"published {w.published} login {w.login_required}")
		_assert(w.route == "item-details-form", w.route)
		want = [df.fieldname for df in frappe.get_meta(DT).fields if df.fieldname != "amended_from"]
		got = [r.fieldname for r in w.web_form_fields]
		_assert(got == want, f"web form fields {got}")
		row = {r.fieldname: r for r in w.web_form_fields}
		_assert(row["item_name"].reqd, "Item Name not required on the form")
		_assert(row["gst_"].fieldtype == "Float", f"GST % is {row['gst_'].fieldtype}")

	check("Web Form item-details-form: standard, published, login, every field but Amended From", web_form_setup)

	def web_form_saves():
		item = frappe.db.get_value("Item", {"disabled": 0}, "name")
		n = _name("WF")
		values = {
			"item_name": n,
			"sku": "NID-WF",
			"sequence": 3,
			"sku_no": 12,
			"color": "#c0392b",
			"color_similar_to_item": item,
			"allowed_customer_types": "Modern Trade",
			"units_per_box_uom": 24,
			"valuation_rate": 150,
			"hsn_code": "19041090",
			"tally_sku": "T-NID",
			"tally_item_name": "Tally NID",
			"gst_": 18,
			"item_details_completed": 1,
			"accounts_details_completed": 0,
		}
		_accept(values)
		doc = frappe.get_doc(DT, n)
		for k, v in values.items():
			got = doc.get(k)
			_assert((float(got) == float(v)) if isinstance(v, int | float) else got == v, f"{k}: {got!r} != {v!r}")
		_assert(doc.docstatus == 0, f"docstatus {doc.docstatus}")

	check("saving the Web Form creates the entry with every value (GST % 18 kept)", web_form_saves)

	def web_form_needs_name():
		frappe.db.savepoint("nid_check")
		_raises(lambda: _accept({"sku": "NID-NONAME"}), "Item Name")

	check("the Web Form without Item Name is refused with 'Item Name is required'", web_form_needs_name)
