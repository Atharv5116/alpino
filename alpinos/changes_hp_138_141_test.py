"""Changes(HP) #136 follow-up, #139, #140, #141 (Sales Order + Accounts + Buyer master list, 8 Dec 2026).

#136 a buyer whose Buyer Catalog already exists opens it ("Open Buyer Catalog");
#139 an Offline Sales Order comes from a Finalized Quotation, unless Only Invoice or RL No Invoice
     is ticked (and the tick cannot be dropped later on a standalone draft);
#140 Standalone Sales Orders rules (System Manager): Channel / Customer Type with its child types /
     Buyer, blank = any, every cell must match;
#141 a GST Type change drops the earlier type's GST No / Certificate / PAN No / PAN Attachment.
(#138 is a stylesheet change, checked in the browser.) TEST sites only; everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.changes_hp_138_141_test.run
"""

import frappe

from alpinos.offline_sales import so_handoff as H
from alpinos.offline_sales import so_handoff_test as T
from alpinos.offline_sales import standalone_orders as S

R = []
SETTINGS = "Offline Sales Settings"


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
		frappe.clear_cache()
		frappe.local._alp_type_children = None
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)} {detail}")
	print(f"{sum(1 for r in R if r[0] == 'PASS')}/{len(R)} passed")


def _rules(*rows, required=1):
	settings = frappe.get_doc(SETTINGS)
	settings.set(S.RULE_FIELD, [dict(r) for r in rows])
	settings.quotation_required_for_sales_order = required
	settings.save()
	frappe.local._alp_type_children = None


def _run():
	T.F.src = T._source()
	src = frappe.get_doc("Sales Order", T.F.src)
	facts = S.order_facts(src)
	other_buyer = frappe.db.get_value(
		"Buyer Master", {"name": ["!=", facts.buyer], "channel": ["!=", "E-com"], "buyer_status": "Approved"}, "name"
	)
	_rules()

	# ---------------------------------------------------------------- #139
	def _refused():
		err = T.refused(lambda: T._new_order())
		_assert(err == H.MSG_QUOTATION_ONLY, err)

	check("#139: rule on, no Quotation, no tick: the order is refused with the Quotation message", _refused)

	def _ticks():
		for field in ("custom_only_invoice", "custom_rl_no_invoice"):
			so = T._new_order(insert=False)
			so.set(field, 1)
			so.insert()
			_assert(so.name and not so.custom_quotation, f"{field}: not created")
		T.F.standalone = so.name

	check("#139: Only Invoice or RL No Invoice ticked: created without a Quotation", _ticks)

	def _from_quotation():
		so = T._new_order(T._quotation("Q139"))
		_assert(so.custom_quotation, "an order from a Finalized Quotation was refused")

	check("#139: from a Finalized Quotation: created as before", _from_quotation)

	def _untick():
		so = frappe.get_doc("Sales Order", T.F.standalone)
		so.custom_rl_no_invoice = 0
		err = T.refused(lambda: so.save())
		_assert(err == H.MSG_QUOTATION_ONLY, f"untick allowed: {err}")
		_rules({"buyer": facts.buyer})
		so = frappe.get_doc("Sales Order", T.F.standalone)
		so.custom_rl_no_invoice = 0
		so.save()
		_rules()

	check("#139: a standalone draft cannot drop its tick, unless a rule allows the order", _untick)

	def _legacy():
		_rules(required=0)
		so = T._new_order()
		_rules(required=1)
		so = frappe.get_doc("Sales Order", so.name)
		so.save()  # validate runs again with the rule on

	check("#139: an order made before the rule (no tick, no Quotation) still saves", _legacy)

	def _ecom():
		doc = frappe.get_doc({"doctype": "Sales Order", "custom_channel": "E-com", "customer": src.customer})
		H.sales_order_validate(doc)  # no Quotation rule for E-com

	check("#139: E-com orders are not touched", _ecom)

	# ---------------------------------------------------------------- #140
	def _channel():
		_rules({"channel": facts.channel})
		_assert(T._new_order().name, "channel rule did not allow")
		_rules({"channel": "E-com"})
		_assert(T.refused(lambda: T._new_order()) == H.MSG_QUOTATION_ONLY, "a non-matching channel allowed it")

	check("#140: a Channel rule allows that channel's orders, another channel's rule does not", _channel)

	def _type_children():
		modern = frappe.db.get_value("Alpino Customer Type", {"parent_customer_type": ["is", "set"]}, ["name", "parent_customer_type"], as_dict=True)
		_assert(modern, "no Customer Type with a parent in this site")
		_rules({"customer_type": modern.parent_customer_type})
		hit = S.matching_rule(frappe._dict(channel="Offline", customer_type=modern.name, buyer="x"))
		_assert(hit, f"{modern.name} not covered by its parent {modern.parent_customer_type}")
		_assert(S.matching_rule(frappe._dict(channel="Offline", customer_type=modern.parent_customer_type, buyer="x")), "parent itself not covered")
		sibling = frappe.db.get_value("Alpino Customer Type", {"name": ["not in", S.covered_types(modern.parent_customer_type)], "channel": "Offline"}, "name")
		_assert(not S.matching_rule(frappe._dict(channel="Offline", customer_type=sibling, buyer="x")), f"{sibling} matched")
		_assert(facts.customer_type, "source order has no Customer Type")
		_rules({"customer_type": facts.customer_type})
		_assert(T._new_order().name, "Customer Type rule did not allow the order")

	check("#140: a Customer Type rule covers its child types, not other types", _type_children)

	def _buyer():
		_rules({"buyer": facts.buyer})
		_assert(T._new_order().name, "Buyer rule did not allow")
		_rules({"buyer": other_buyer})
		_assert(T.refused(lambda: T._new_order()) == H.MSG_QUOTATION_ONLY, "another buyer's rule allowed it")

	check("#140: a Buyer rule allows that buyer only", _buyer)

	def _combination():
		_rules({"customer_type": facts.customer_type, "buyer": other_buyer})
		_assert(T.refused(lambda: T._new_order()) == H.MSG_QUOTATION_ONLY, "type matched, buyer did not, yet allowed")
		_rules({"channel": facts.channel, "customer_type": facts.customer_type, "buyer": facts.buyer})
		_assert(T._new_order().name, "full match refused")

	check("#140: every cell of a rule must match (Customer Type + Buyer)", _combination)

	def _settings_rules():
		err = T.refused(lambda: _rules({"channel": ""}))
		_assert("empty row would allow every order" in err, err)
		err = T.refused(lambda: _rules({"buyer": facts.buyer}, {"buyer": facts.buyer}))
		_assert("repeats an earlier row" in err, err)
		_rules()

	check("#140: an empty row or a repeated row is refused", _settings_rules)

	def _admin_only():
		manager = T._person("sm140", "Sales Manager", "Sales Admin")
		frappe.clear_cache(user=manager)
		for fn in (lambda: S.get_config(), lambda: S.save_config("[]"), lambda: S.check_buyer(facts.buyer)):
			frappe.set_user(manager)
			try:
				fn()
				raise AssertionError("a Sales Manager / Sales Admin reached the settings")
			except frappe.PermissionError:
				pass
			finally:
				frappe.set_user("Administrator")
		roles = frappe.get_all("Has Role", filters={"parenttype": "Page", "parent": "standalone-sales-orders"}, pluck="role")
		_assert(roles == ["System Manager"], roles)

	check("#140: only a System Manager reads or changes the rules (page and API)", _admin_only)

	def _page_api():
		ob = frappe.db.get_value("Buyer Master", {"channel": ["!=", "E-com"], "customer_type": ["is", "set"], "buyer_status": "Approved"},
			["name", "customer_type"], as_dict=True)
		cfg = S.save_config(frappe.as_json([{"customer_type": ob.customer_type}]), required=1)
		_assert(cfg["required"] and cfg["rules"][0]["customer_type"] == ob.customer_type, cfg)
		res = S.check_buyer(ob.name)
		_assert(res["allowed"] and res.get("rule") == 1, res)
		S.save_config("[]")
		res = S.check_buyer(ob.name)
		_assert(not res["allowed"], res)
		cfg = S.save_config("[]", required=0)
		_assert(not cfg["required"], cfg)
		_assert(T._new_order().name, "switch off from the page, order refused")
		S.save_config("[]", required=1)

	check("#140: the page saves rules and the switch; Check a buyer names the rule", _page_api)

	# ---------------------------------------------------------------- #141
	def _new_buyer_drop():
		def doc(gst_type, **values):
			d = frappe.new_doc("Buyer Master")
			d.gst_type = gst_type
			d.update(values)
			return d

		d = doc("Overseas", pan_no="ABCDE1234F", pan_attachment="/f/p.pdf", gst_no="24AAACA1234A1Z5")
		d._drop_other_gst_type_details(None)
		_assert(not (d.pan_no or d.pan_attachment or d.gst_no), d.as_dict())
		d = doc("Registered Business", gst_no="24AAACA1234A1Z5", gst_certificate="/f/g.pdf", pan_no="AAACA1234A", pan_attachment="/f/p.pdf")
		d._drop_other_gst_type_details(None)
		_assert(d.gst_no and d.gst_certificate and d.pan_no and not d.pan_attachment, d.as_dict())
		d = doc("Unregistered Business", gst_no="24AAACA1234A1Z5", pan_no="ABCDE1234F", pan_attachment="/f/p.pdf")
		d._drop_other_gst_type_details(None)
		_assert(not d.gst_no and d.pan_no and d.pan_attachment, d.as_dict())

	check("#141: a new buyer keeps only its GST Type's details", _new_buyer_drop)

	def _type_change():
		before = frappe._dict(gst_type="Unregistered Business", pan_no="ABCDE1234F", pan_attachment="/f/p.pdf")
		d = frappe.new_doc("Buyer Master")
		d.update(dict(before, gst_type="Registered Business", gst_no="24AAACA1234A1Z5", gst_certificate="/f/g.pdf"))
		d._drop_other_gst_type_details(before)
		_assert(not d.pan_no and not d.pan_attachment and d.gst_no and d.gst_certificate, f"PAN stayed: {d.as_dict()}")
		before = frappe._dict(gst_type="Registered Business", gst_no="24AAACA1234A1Z5", gst_certificate="/f/g.pdf", pan_no="AAACA1234A")
		d = frappe.new_doc("Buyer Master")
		d.update(dict(before, gst_type="Unregistered Business", pan_no="PQRST6789Z", pan_attachment="/f/p2.pdf"))
		d._drop_other_gst_type_details(before)
		_assert(not d.gst_no and not d.gst_certificate and d.pan_no == "PQRST6789Z" and d.pan_attachment, d.as_dict())
		same = frappe._dict(gst_type="Unregistered Business", pan_no="ABCDE1234F", gst_certificate="/old.pdf")
		d = frappe.new_doc("Buyer Master")
		d.update(same)
		d._drop_other_gst_type_details(same)
		_assert(d.gst_certificate == "/old.pdf", "a buyer whose type did not change lost an old value")

	check("#141: a type change drops the earlier type's details, keeps the new ones; no change keeps all", _type_change)

	def _real_save():
		name = frappe.db.get_value("Buyer Master", {"gst_type": "Unregistered Business", "pan_no": ["is", "set"],
			"channel": ["!=", "E-com"]}, "name")
		_assert(name, "no Unregistered buyer with a PAN here")
		doc = frappe.get_doc("Buyer Master", name)
		doc.gst_type = "Overseas"
		doc.flags.ignore_mandatory = True  # older buyers miss fields #141 has nothing to do with
		doc.save()
		row = frappe.db.get_value("Buyer Master", name, ["gst_type", "pan_no", "pan_attachment"], as_dict=True)
		_assert(row.gst_type == "Overseas" and not row.pan_no and not row.pan_attachment, row)

	check("#141: saving a real Unregistered buyer as Overseas clears its PAN No and PAN Attachment", _real_save)

	def _modal_pan():
		from alpinos.offline_sales import buyer_create

		calls = []
		real = buyer_create._require

		def spy(cond, message):
			calls.append(message)
			return real(cond, message)

		buyer_create._require = spy
		try:
			try:
				buyer_create.create_buyer({"gst_type": "Overseas", "customer_business_name": "HP141 Test", "customer_type": "Export",
					"pan_no": "BAD", "addresses": []})
			except Exception:
				pass
		finally:
			buyer_create._require = real
		_assert(not any("PAN No must be 10" in str(m) for m in calls), "Overseas buyer's leftover PAN was checked")

	check("#141: Create New Buyer does not check a PAN left from another GST Type", _modal_pan)

	# ---------------------------------------------------------------- #136
	def _catalog_completed():
		from alpinos.offline_buyer_api import catalog_for_buyer

		bm = frappe.db.sql(
			"""SELECT bm.name, bi.name AS catalog FROM `tabBuyer Master` bm JOIN `tabBuyer Items` bi ON bi.buyer = bm.customer
			WHERE bm.buyer_catalog_status = 'Completed' AND bm.buyer_status = 'Approved' AND IFNULL(bm.channel, '') != 'E-com'
			ORDER BY bi.creation ASC LIMIT 1""",
			as_dict=True,
		)[0]
		first = frappe.db.get_value("Buyer Items", {"buyer": frappe.db.get_value("Buyer Master", bm.name, "customer")}, "name", order_by="creation asc")
		res = catalog_for_buyer(bm.name)
		_assert(res["name"] == first and not res["created"], res)

	check("#136: a buyer whose catalog already exists opens that catalog (nothing created)", _catalog_completed)
