"""Changes(HP) #121, #127, #128, #129, #130 (Sales Order + Accounts + Buyer master list, 9 Dec 2026).

#121 E-Com Sales Order Entry: the Margin % column is Flat Discount %; pricing is unchanged and the
     line saves and reloads its Flat Discount %;
#127 one Sales Order per customer and Customer's Purchase Order also when two saves overlap (the
     hidden unique custom_po_claim);
#128 Order Fulfilment Report: a Partial PO order with several Pick Lists is listed once per Pick
     List, SOR-... / SOR-.../2 / ..., each with its own Pick List and invoice, linked to the order;
#129 Alpino Product Sales in the Alpino HRMS sidebar;
#130 a Site's own Shipping address comes first (not the row ticked both Billing and Shipping).
TEST sites only; everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.changes_hp_121_130_test.run
"""

import json
import os

import frappe
from frappe.utils import flt

from alpinos import invoice_queue_api as Q
from alpinos import partial_po_ref as PO
from alpinos import so_po_guard as G

R = []
TAG = "HPT" + frappe.generate_hash(length=4).upper()
APP = os.path.dirname(os.path.abspath(__file__))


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
	"""The error text when fn is refused, else "" (the savepoint keeps the rest of the test)."""
	sp = "hpt_" + frappe.generate_hash(length=6)
	frappe.db.savepoint(sp)
	try:
		fn()
	except Exception as e:
		frappe.db.rollback(save_point=sp)
		frappe.clear_messages()
		return frappe.utils.strip_html(str(e)) or type(e).__name__
	finally:
		frappe.set_user("Administrator")
	return ""


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	real_enqueue = frappe.enqueue
	frappe.enqueue = lambda *a, **k: None
	try:
		_hp121_127()
		_hp128()
		_hp129()
		_hp130()
	finally:
		frappe.db.commit = real_commit
		frappe.enqueue = real_enqueue
		frappe.db.rollback()
		frappe.clear_cache()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)} {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")


def _read(rel):
	with open(os.path.join(APP, rel)) as f:
		return f.read()


# ------------------------------------------------------------------------ #121 + #127


def _ecom_fixture():
	"""An Approved E-com buyer and a sellable item with an active MRP (only drafts are made)."""
	from alpinos.sales_order_api import _resolve_company, _resolve_default_warehouse

	from alpinos.sales_order_offline_buyer import assert_import_site_requirements

	# A buyer whose Site passes the same Site check a new order runs (a Site is required on
	# every order; it may sit on the master or on one of its Buyer Address rows).
	candidates = frappe.db.sql(
		"""SELECT * FROM (
			SELECT bm.name, bm.customer, bm.customer_type, bm.gst_no, bm.modified,
				COALESCE(NULLIF(bm.site_name, ''), (SELECT ba.site_name FROM `tabBuyer Address` ba
					WHERE ba.parent = bm.name AND IFNULL(ba.site_name, '') <> '' ORDER BY ba.idx LIMIT 1)) AS site_name
			FROM `tabBuyer Master` bm
			JOIN `tabCustomer` c ON c.name = bm.customer AND c.disabled = 0
			WHERE bm.channel = 'E-com' AND bm.buyer_status = 'Approved' AND IFNULL(bm.gst_no, '') <> ''
				AND bm.customer NOT LIKE 'ECOMTEST%%'
		) b WHERE IFNULL(b.site_name, '') <> '' ORDER BY b.modified DESC LIMIT 40""",
		as_dict=True,
	)
	buyer = []
	for b in candidates:
		try:
			assert_import_site_requirements(b.customer, b.site_name, b.customer_type)
		except frappe.ValidationError:
			frappe.clear_messages()
			continue
		buyer = [b]
		break
	item = frappe.db.sql(
		"""SELECT i.name, m.mrp, IFNULL(i.custom_gst_percent, 0) AS gst FROM `tabItem` i
		JOIN `tabItem MRP` m ON m.parent = i.name AND m.active = 1 AND m.mrp > 0
		WHERE i.disabled = 0 AND i.is_sales_item = 1 AND i.is_stock_item = 1 AND IFNULL(i.gst_hsn_code, '') <> ''
		ORDER BY i.modified DESC LIMIT 1""",
		as_dict=True,
	)
	if not buyer or not item:
		return None
	company = _resolve_company(None)
	return frappe._dict(
		customer=buyer[0].customer, customer_type=buyer[0].customer_type, gstin=buyer[0].gst_no,
		site_name=buyer[0].site_name, item=item[0].name, mrp=flt(item[0].mrp), gst=flt(item[0].gst),
		company=company, warehouse=_resolve_default_warehouse(company),
	)


def _hp121_127():
	from alpinos import ecom_sales_order_api as API

	# ---------------------------------------------------------------- #121 pure
	def _shown():
		f = API.ecom_line_flat_discount
		row = lambda **k: frappe._dict(k)
		_assert(f(row(custom_flat_discount=10, custom_margin_percent=0, custom_selling_price=90, custom_customer_mrp=100)) == 10, "flat")
		_assert(f(row(custom_flat_discount=0, custom_margin_percent=15, custom_selling_price=85, custom_customer_mrp=100)) == 15, "margin only")
		_assert(f(row(custom_flat_discount=12, custom_margin_percent=12, custom_selling_price=88, custom_customer_mrp=100)) == 12, "both")
		# a stored line % is shown as it is, as before
		_assert(f(row(custom_flat_discount=5, custom_margin_percent=12.5, custom_selling_price=180, custom_customer_mrp=200)) == 12.5, "stored")
		# neither gives the stored price (typed by hand): the % that price means, so nothing moves
		got = f(row(custom_flat_discount=10, custom_margin_percent=0, custom_selling_price=80, custom_customer_mrp=100))
		_assert(abs(got - 20) < 0.01, got)
		# no MRP: the stored % as it is
		_assert(f(row(custom_flat_discount=7, custom_margin_percent=0, custom_selling_price=0, custom_customer_mrp=0)) == 7, "no mrp")

	check("#121 the % shown for a saved line: its stored %, else Flat Discount % (if it gives the price), else what the price means", _shown)

	def _copied():
		so = frappe.new_doc("Sales Order")
		so.append("items", {"item_code": "X"})
		so.append("items", {"item_code": "Y"})
		so.append("items", {"item_code": "Z"})
		API._apply_ecom_item_margins(so, [{"flat_discount": 12.5}, {"margin_percent": 8}, {"custom_margin_percent": 3}])
		got = [(flt(r.custom_flat_discount), flt(r.custom_margin_percent)) for r in so.items]
		_assert(got == [(12.5, 12.5), (8, 8), (3, 3)], got)

	check("#121 the page's % lands on the line as Flat Discount % (and Margin %, for older readers)", _copied)

	def _page_texts():
		html = _read("alpinos_development/page/ecom_sales_order_entry/ecom_sales_order_entry.html")
		js = _read("alpinos_development/page/ecom_sales_order_entry/ecom_sales_order_entry.js")
		_assert("Flat Discount %" in html and ">Margin %<" not in html, "column header")
		_assert("flat_discount:" in js, "payload")
		_assert("this._saving" in js, "#127 double-save guard (e-com)")
		_assert("me._saving" in _read("alpinos_development/page/sales_order_entry/sales_order_entry.js"), "#127 double-save guard (offline)")

	check("#121/#127 entry pages: column reads Flat Discount %, a second click while saving is ignored", _page_texts)

	# ---------------------------------------------------------------- real e-com orders
	f = _ecom_fixture()
	if not f:
		R.append(("ERR ", "#121/#127 need an Approved E-com buyer and a priced item", "none on this site"))
		return
	cust, mrp = f.customer, f.mrp

	from alpinos.sales_order_api import get_box_conversion_factor

	box = flt(get_box_conversion_factor(f.item))  # a Box UOM item is ordered in whole boxes

	def _order(po, pct=12.5):
		items = [{"item_code": f.item, "qty": box or 4, "custom_customer_mrp": mrp,
		          "custom_selling_price": flt(mrp * (1 - pct / 100.0), 2),
		          "margin_percent": pct, "flat_discount": pct, "custom_gst_percent": f.gst, "warehouse": f.warehouse}]
		out = API.create_ecom_sales_order(
			customer=cust, order_type=f.customer_type, company=f.company, items=frappe.as_json(items),
			flags=frappe.as_json({"appointment_required": 0, "grn_available": 0, "partial_order_allowed": 0, "gst_exclusive_buyer": 0}),
			po_number=po, po_date=frappe.utils.today(), dispatch_date=frappe.utils.add_days(frappe.utils.today(), 1),
			billing_gstin=f.gstin, shipping_gstin=f.gstin, site_name=f.site_name, submit_now=0,
		)
		return out["name"]

	po1 = f"{TAG}-PO1"
	so1 = _order(po1)

	def _saved():
		row = frappe.get_doc("Sales Order", so1).items[0]
		_assert(flt(row.custom_flat_discount) == 12.5 and flt(row.custom_margin_percent) == 12.5,
				(row.custom_flat_discount, row.custom_margin_percent))
		_assert(abs(flt(row.custom_selling_price) - flt(mrp * 0.875, 2)) < 0.01, ("price moved", row.custom_selling_price, mrp))
		payload = API.get_ecom_so_entry_payload(so1)
		line = (payload.get("items") or [{}])[0]
		_assert(flt(line.get("margin_percent")) == 12.5, line)

	check("#121 an e-com order saves the line's Flat Discount % (SP = MRP x (1 - %)) and Edit shows it again", _saved)

	def _range_message():
		doc = frappe.get_doc("Sales Order", so1)
		doc.items[0].custom_margin_percent = 95
		msg = refused(lambda: API.validate_ecom_sales_order(doc))
		_assert("Flat Discount % must be between 0 and 90" in msg, msg)

	check("#121 out of range reads 'Flat Discount % must be between 0 and 90'", _range_message)

	# ---------------------------------------------------------------- #127
	def _claim_rules():
		d = lambda **k: frappe._dict(k)
		_assert(G.claim_for(d(po_no=" FLS1 ", customer="C1", docstatus=0)) == "C1::FLS1", "claim")
		_assert(G.claim_for(d(po_no="", customer="C1", docstatus=0)) is None, "no PO")
		_assert(G.claim_for(d(po_no="FLS1", customer="C1", docstatus=2)) is None, "cancelled")
		_assert(G.claim_for(d(po_no="FLS1", customer="C1", docstatus=0, skip_delivery_note=1)) is None, "skip DN")
		was = frappe.db.get_single_value("Selling Settings", "allow_against_multiple_purchase_orders")
		frappe.db.set_single_value("Selling Settings", "allow_against_multiple_purchase_orders", 1)
		try:
			_assert(G.claim_for(d(po_no="FLS1", customer="C1", docstatus=0)) is None, "setting on")
		finally:
			frappe.db.set_single_value("Selling Settings", "allow_against_multiple_purchase_orders", was)

	check("#127 the claim follows ERPNext's rule (customer + PO; none when cancelled, no PO, skip DN, setting on)", _claim_rules)

	def _claim_saved():
		got = frappe.db.get_value("Sales Order", so1, G.FIELD)
		_assert(got == f"{cust}::{po1}", got)

	check("#127 a saved order carries its claim", _claim_saved)

	def _sequential_duplicate():
		msg = refused(lambda: _order(po1))
		_assert(msg, "a second order for the same PO was saved")

	check("#127 a second order for the same customer + PO is still refused", _sequential_duplicate)

	def _overlap():
		# The race: a second save that cannot see the first. Give another order the claim this PO
		# would take (with a different PO, so no field-level check finds it): only the unique claim
		# stands in the way, as it does for two saves that overlap.
		other = frappe.db.get_value("Sales Order", {"docstatus": 1, "name": ["!=", so1]}, "name")
		frappe.db.set_value("Sales Order", other, G.FIELD, f"{cust}::{TAG}-PO2", update_modified=False)
		sp = "hpt_" + frappe.generate_hash(length=6)
		frappe.db.savepoint(sp)
		frappe.clear_messages()
		try:
			_order(f"{TAG}-PO2")
			raise AssertionError("saved")
		except frappe.UniqueValidationError:
			shown = " ".join(frappe.utils.strip_html(str(m)) for m in (frappe.local.message_log or []))
			frappe.db.rollback(save_point=sp)
			frappe.clear_messages()
			_assert("Customer's Purchase Order must be unique" in shown, shown)
		frappe.db.set_value("Sales Order", other, G.FIELD, None, update_modified=False)

	check("#127 a save that misses the other order (overlap) is refused by the unique claim", _overlap)

	def _second_connection_waits():
		# The same as a real overlap: a second connection writing the claim while this
		# transaction's order is not committed yet waits for it (and gives up here after 2 s).
		import pymysql

		conn = pymysql.connect(
			host=frappe.conf.db_host or "127.0.0.1", port=int(frappe.conf.db_port or 3306),
			user=frappe.conf.db_user or frappe.conf.db_name, password=frappe.conf.db_password,
			database=frappe.conf.db_name, autocommit=False,
		)
		try:
			cur = conn.cursor()
			cur.execute("SET SESSION innodb_lock_wait_timeout = 2")
			try:
				cur.execute(
					"INSERT INTO `tabSales Order` (name, custom_po_claim) VALUES (%s, %s)",
					(f"{TAG}-RACE", f"{cust}::{po1}"),
				)
				raise AssertionError("the second connection wrote the same claim")
			except pymysql.err.OperationalError as e:
				_assert(e.args[0] == 1205, e)  # lock wait timeout: it waited on our uncommitted order
		finally:
			conn.rollback()
			conn.close()

	check("#127 a second connection writing the same claim waits for the first save", _second_connection_waits)

	def _setting_on():
		frappe.db.set_single_value("Selling Settings", "allow_against_multiple_purchase_orders", 1)
		try:
			so = _order(f"{TAG}-PO3")
			_assert(frappe.db.get_value("Sales Order", so, G.FIELD) is None, "claim with the setting on")
		finally:
			frappe.db.set_single_value("Selling Settings", "allow_against_multiple_purchase_orders", 0)

	check("#127 'Allow multiple Sales Orders against a Customer's PO' ticked: no claim", _setting_on)

	def _cancel_frees():
		doc = frappe.get_doc("Sales Order", so1)
		G.on_cancel(doc)
		_assert(frappe.db.get_value("Sales Order", so1, G.FIELD) is None, "claim kept after cancel")

	check("#127 a cancelled order gives its PO up", _cancel_frees)


# ------------------------------------------------------------------------------- #128


def _hp128():
	so = frappe.db.sql(
		"""SELECT pl.custom_sales_order_id FROM `tabPick List` pl
		JOIN `tabSales Order` so ON so.name = pl.custom_sales_order_id AND so.docstatus = 1
		WHERE pl.docstatus = 1 AND IFNULL(pl.custom_sales_order_id, '') <> ''
		GROUP BY pl.custom_sales_order_id HAVING COUNT(*) >= 2 ORDER BY MAX(pl.creation) DESC LIMIT 1""",
		pluck=True,
	)
	if not so:
		R.append(("ERR ", "#128 needs an order with two submitted Pick Lists", "none on this site"))
		return
	so = so[0]
	pls = [p.name for p in PO.pick_lists(so)]
	frappe.db.set_value("Sales Order", so, {"custom_partial_order_allowed": 1, "custom_invoice_no": f"{TAG}1"}, update_modified=False)
	frappe.db.set_value("Pick List", pls[0], "custom_invoice_no", f"{TAG}1", update_modified=False)
	frappe.db.set_value("Pick List", pls[1], "custom_invoice_no", f"{TAG}2", update_modified=False)
	cols = json.dumps(["sales_order", "invoice_id", "pick_list", "so_amount", "invoice_amount", "pdf_ready"])
	two = PO.reference(so, 2)

	def _rows(**flt_):
		flt_.setdefault("channel", "")
		return Q.get_rows(filters=json.dumps(flt_), columns=cols, page_length=50)["rows"]

	def _listed():
		rows = [r for r in _rows(sales_order=so) if r.so_name == so]
		ids = [r.sales_order for r in rows]
		# Change & Cancellation spec 16.5: part 1 carries /1 as well
		_assert(ids[:2] == [f"{so}/1", two], ids)
		_assert([r.pick_list for r in rows[:2]] == pls[:2], [r.pick_list for r in rows])
		_assert(f"{TAG}1" in (rows[0].invoice_id or "") and f"{TAG}2" in (rows[1].invoice_id or ""), [r.invoice_id for r in rows])
		_assert(all(r.so_name == so for r in rows), "a row lost its order")
		_assert(rows[0].so_amount and rows[1].so_amount is None, "the order's amount repeats on part 2")

	check("#128 Partial PO + several Pick Lists: one row each (SOR, SOR/2), own Pick List and invoice, same order", _listed)

	def _filters():
		rows = _rows(sales_order=two)
		_assert([r.sales_order for r in rows] == [two], [r.sales_order for r in rows])
		rows = _rows(invoice_id=f"{TAG}2")
		_assert([r.sales_order for r in rows] == [two], [r.sales_order for r in rows])

	check("#128 the Sales Order ID and Invoice ID filters find a part's own row", _filters)

	def _flag_off():
		frappe.db.set_value("Sales Order", so, "custom_partial_order_allowed", 0, update_modified=False)
		buyer = frappe.db.get_value("Sales Order", so, "custom_offline_buyer_master")
		was = frappe.db.get_value("Buyer Master", buyer, "partial_order_allowed") if buyer else None
		if buyer:
			frappe.db.set_value("Buyer Master", buyer, "partial_order_allowed", 0, update_modified=False)
		try:
			ids = [r.sales_order for r in _rows(sales_order=so)]
			_assert(ids == [so], ids)
		finally:
			frappe.db.set_value("Sales Order", so, "custom_partial_order_allowed", 1, update_modified=False)
			if buyer:
				frappe.db.set_value("Buyer Master", buyer, "partial_order_allowed", was, update_modified=False)

	check("#128 without Partial PO allowed the order stays one row", _flag_off)

	def _resolve():
		r = PO.resolve(two)
		_assert(r and r.sales_order == so and r.part == 2 and r.pick_list == pls[1] and r.invoice_no == f"{TAG}2", r)
		r = PO.resolve(so)
		_assert(r and r.part == 1 and r.pick_list == pls[0] and r.invoice_no == f"{TAG}1", r)
		_assert(PO.resolve(f"{so}/9") is None, "an unknown part resolved")
		plain = frappe.db.sql(
			"""SELECT so.name FROM `tabSales Order` so WHERE so.docstatus = 1 AND
			(SELECT COUNT(*) FROM `tabPick List` pl WHERE pl.custom_sales_order_id = so.name AND pl.docstatus = 1) = 1 LIMIT 1""",
			pluck=True,
		)
		if plain:
			r = PO.resolve(plain[0])
			_assert(r and r.part == 0 and r.pick_list is None, r)
			_assert(PO.resolve(f"{plain[0]}/2") is None, "a plain order got a part 2")

	check("#128 a row ID resolves to its order, Pick List and invoice (unknown parts refused)", _resolve)

	def _keys():
		keys = Q.get_all_sales_orders(filters=json.dumps({"sales_order": so}))
		_assert(f"{so}/1" in keys and two in keys, keys)
		Q.assert_orders_in_channel([f"{so}/1", two])  # each part is checked as its order

	check("#128 Download All lists every row ID; the channel check reads a part as its order", _keys)

	def _bundle():
		from alpinos.sales_order_api import build_bundle

		printed = []
		real_print = frappe.get_print
		# the Pick List PDF itself is not what is tested (and wkhtmltopdf is slow on a laptop)
		frappe.get_print = lambda doctype, name, *a, **k: printed.append((doctype, name)) or b"%PDF-test"
		try:
			built, skipped, _incomplete = build_bundle([two], ["pl"])
		finally:
			frappe.get_print = real_print
		_assert(printed == [("Pick List", pls[1])], printed)
		_assert(not skipped and len(built) == 1, (built and built[0][0], skipped))
		name = built[0][0]
		_assert(name.startswith(f"{so}-2 - {TAG}2"), name)

	check("#128 a part's download is its own Pick List, named SOR-...-2 - <its invoice>", _bundle)

	def _entries():
		got = {e.reference: e.invoice_no for e in Q._invoice_entries([so, two])}
		_assert(got == {f"{so}/1": f"{TAG}1", two: f"{TAG}2"}, got)

	check("#128 Download Selected takes each part's own invoice", _entries)

	def _page_link():
		js = _read("alpinos_development/page/invoice_download_queue/invoice_download_queue.js")
		_assert("d.so_name || d.sales_order" in js, "the Sales Order ID link")

	check("#128 the Sales Order ID of a part opens the order itself", _page_link)


# ------------------------------------------------------------------------------- #129


def _hp129():
	def _sidebar():
		data = json.loads(_read("alpinos_development/sidebar/alpino_hrms/alpino_hrms.json"))
		labels = [i.get("label") for i in data.get("items") or []]
		_assert("Alpino Product Sales" in labels, labels)
		item = next(i for i in data["items"] if i.get("label") == "Alpino Product Sales")
		_assert(item.get("link_to") == "Alpino Product Sale" and item.get("link_type") == "DocType", item)
		if frappe.db.exists("Workspace Sidebar", "Alpino HRMS"):
			synced = frappe.get_all(
				"Workspace Sidebar Item", filters={"parent": "Alpino HRMS"}, pluck="link_to"
			)
			_assert("Alpino Product Sale" in synced, "not synced to the site (migrate)")
		_assert(frappe.has_permission("Alpino Product Sale", "read", user="Administrator"), "read")

	check("#129 Alpino HRMS sidebar: Alpino Product Sales (Alpino Product Sale list)", _sidebar)


# ------------------------------------------------------------------------------- #130


def _hp130():
	from alpinos import sales_order_offline_buyer as B

	rows = frappe.db.sql(
		"""SELECT a.parent, a.idx, a.site_name, a.is_primary, a.is_shipping, bm.customer
		FROM `tabBuyer Address` a JOIN `tabBuyer Master` bm ON bm.name = a.parent
		WHERE a.parenttype = 'Buyer Master' AND IFNULL(bm.customer, '') <> '' ORDER BY a.parent, a.idx""",
		as_dict=True,
	)
	by = {}
	for r in rows:
		by.setdefault(r.parent, []).append(r)
	case = None
	for rs in by.values():
		both = [r for r in rs if r.is_primary and r.is_shipping and (r.site_name or "").strip()]
		own = [r for r in rs if r.is_shipping and not r.is_primary and (r.site_name or "").strip()
				and r.site_name.strip() != (both[0].site_name.strip() if both else "")]
		if both and own and both[0].idx < own[0].idx:
			case = (rs[0].customer, own[0].site_name.strip(), both[0].site_name.strip())
			break
	if not case:
		R.append(("ERR ", "#130 needs a buyer with a Billing+Shipping row before another Site's Shipping row", "none"))
		return
	customer, site, both_site = case

	def _shipping_first():
		_billing, shipping, _every = B.site_address_options(customer, site)
		_assert(shipping, "no shipping address")
		first = frappe.db.get_value("Address", shipping[0], ["address_title", "address_type"], as_dict=True)
		_assert(site in (shipping[0] or "") or site in (first.address_title or ""), (site, shipping[:3]))
		_assert(both_site not in (shipping[0] or ""), ("the Billing+Shipping row came first", shipping[:3]))

	check("#130 a Site's own Shipping address comes first, ahead of the Billing+Shipping row", _shipping_first)

	def _page():
		js = _read("alpinos_development/page/sales_order_entry/sales_order_entry.js")
		_assert("_site_shipping_address" in js and "a.site_name || '').trim() === site && cint(a.is_shipping)" in js, "page helper")

	check("#130 entry page picks the Site's Shipping row when the Site is chosen", _page)
