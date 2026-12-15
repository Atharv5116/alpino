"""Cancellation matrix of the Change & Cancellation spec (Sections 7, 9, 17.11): the cases the
main end-to-end suite does not walk. TEST sites only; everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.order_requests.cancellation_test.run
"""

import frappe
from frappe.utils import add_days, cint, flt, today

from alpinos.order_requests import e2e_test as T
from alpinos.order_requests.e2e_test import F, R, _assert, _download, _order, _req, as_, check, outbox, refused

SO, PL, DN = "Sales Order", "Pick List", "Delivery Note"


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	frappe.flags.order_request_outbox = []
	frappe.flags.order_request_notified = set()
	try:
		T._fixtures()
		_run()
	except Exception as e:
		R.append(("ERR ", "suite aborted", f"{type(e).__name__}: {frappe.utils.strip_html(str(e))[:500]}"))
		import traceback

		traceback.print_exc()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.flags.order_request_outbox = []
	width = max(len(r[1]) for r in R) if R else 10
	for status, label, detail in R:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	passed = sum(1 for r in R if r[0] == "PASS")
	print(f"{passed}/{len(R)} passed")
	return passed == len(R)


# ── helpers ─────────────────────────────────────────────────────────────────
def _ds(doctype, name):
	return cint(frappe.db.get_value(doctype, name, "docstatus"))


def _two_parts(dn1=None, dn2=None, draft2=False):
	"""An order fulfilled by two Pick Lists on different dispatch dates: 20 + 20, then the last 10."""
	from alpinos import e2e_ecom_test as E
	from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import create_pick_list_as_draft
	from alpinos.pick_list_api import create_delivery_note_from_pick_list
	from alpinos.sales_order_api import get_pick_list_mapping_data

	f = F.f
	it1, it2 = f["items"]
	so = E._mk_ecom_so(f, f["cust_partial"], f"PO-{F.tag}-{frappe.generate_hash(length=4)}", [(it1, 30, 100, 10), (it2, 20, 50, 20)])
	out = frappe._dict(so=so)
	name = lambda p: p.get("name") if isinstance(p, dict) else p
	out.pl1 = name(E._mk_pl(so, f, {it1: 20, it2: 20}, short_action="Partial", reason="Stock Shortage", future_date=add_days(today(), 2)))
	if draft2:
		m = get_pick_list_mapping_data(so, remaining_only=1)
		rows = [{"name": l.get("name"), "item_code": l.get("item_code"), "qty": 10, "custom_source_table": "Items"}
			for l in m["locations"] if l.get("item_code") == it1]
		out.pl2 = name(create_pick_list_as_draft(so, frappe.as_json({"custom_dispatch_date": add_days(today(), 4),
			"custom_transporter": "ECOMTEST Transport", "custom_po_no": "ECOMTEST-PO"}), frappe.as_json(rows), remaining_only=1))
	else:
		out.pl2 = name(E._mk_pl(so, f, {it1: 10}, remaining_only=1))
		frappe.db.set_value(PL, out.pl2, "custom_dispatch_date", add_days(today(), 4), update_modified=False)
	for i, want in ((1, dn1), (2, dn2)):
		if want == "draft":
			out[f"dn{i}"] = name(create_delivery_note_from_pick_list(out[f"pl{i}"]))
		elif want == "submitted":
			out[f"dn{i}"] = E._mk_dn(out[f"pl{i}"])
	_download(so, out.pl1)
	if not draft2:
		_download(so, out.pl2)
	return out


def _cancel_request(user, doctype, name, scope, approve=True):
	api = T._api()
	out = as_(user, api.submit_cancellation_request, doctype, name, scope, "Cancellation matrix", "Cancellation matrix")
	if approve:
		res = as_(F.acc, api.approve_requests, [out["name"]])
		_assert(res["results"][0]["status"] == "processed", res)
	return out["name"]


def _exec(user, doctype, name, request=None):
	out = as_(user, T._api().execute_cancellation, doctype, name, request)
	_assert(out["ok"], out)
	return out


def _remaining(so):
	from alpinos.sales_order_api import get_pick_list_mapping_data

	return {l.get("item_code"): flt(l.get("qty")) for l in get_pick_list_mapping_data(so, remaining_only=1)["locations"]}


def _sle(dn):
	return flt(frappe.db.sql("SELECT IFNULL(SUM(actual_qty), 0) FROM `tabStock Ledger Entry` WHERE voucher_no = %s AND is_cancelled = 0", dn)[0][0])


def _delivered(so):
	return [flt(x) for x in frappe.get_all("Sales Order Item", {"parent": so}, pluck="delivered_qty", order_by="idx")]


# ── the cases ───────────────────────────────────────────────────────────────
def _run():
	from alpinos import e2e_ecom_test as E
	from alpinos.order_requests import cancellation as C
	from alpinos.order_requests import restrictions as RS
	from alpinos.pick_list_api import create_delivery_note_from_pick_list

	api = T._api()
	f = F.f
	it1, it2 = f["items"]

	# ─── one Pick List of several (7.9) ───
	def one_of_two():
		a = F.a = _two_parts(dn2="draft")
		frappe.flags.order_request_outbox = []
		n = _cancel_request(F.wh, PL, a.pl2, "pl_dn")
		docs = [(d.document_type, d.document_id) for d in _req(n).cancellation_details]
		_assert(docs == [(DN, a.dn2), (PL, a.pl2)], docs)
		_exec(F.wh, DN, a.dn2)
		_exec(F.wh, PL, a.pl2)
		_assert(_req(n).request_status == "Cancellation Completed", _req(n).request_status)
		_assert(_ds(PL, a.pl1) == 1 and _ds(SO, a.so) == 1, "another document of the order was touched")
		_assert(RS.evaluate(PL, a.pl1).stage == RS.LOCKED, RS.evaluate(PL, a.pl1).stage)
		_assert(not outbox("wh_done", n), "told 'no Pick List left' while one is active (7.6.3)")
	check("7.9 One Pick List of two cancelled: the other one and the order unaffected", one_of_two)

	def recreate_pl():
		a = F.a
		left = _remaining(a.so)
		_assert(left.get(it1) == 10 and not left.get(it2), left)
		new = E._mk_pl(a.so, f, {it1: 10}, remaining_only=1)
		new = new.get("name") if isinstance(new, dict) else new
		_assert(_ds(PL, new) == 1, new)
	check("7.10 A: cancelled quantity is open again and a replacement Pick List can be made", recreate_pl)

	# ─── two independent Pick Lists: requests do not block each other ───
	def independent_parts():
		a = F.b = _two_parts(dn1="submitted", dn2="draft")
		n1 = _cancel_request(F.wh, DN, a.dn2, "dn_pl", approve=False)
		refused(lambda: as_(F.wh, api.submit_cancellation_request, PL, a.pl2, "pl_dn", "r", "m"), "already")
		refused(lambda: as_(F.ecom, api.submit_cancellation_request, SO, a.so, "order", "r", "m"))
		as_(F.wh, api.submit_change_request, PL, a.pl1, {"header": {"custom_gate": "G-PART1"}}, "r", "m")
		as_(F.acc, api.reject_requests, [n1], "Not agreed")
		F.b_rejected = n1
	check("3.8 / 7.9 Second cancellation on the same part refused; the other part can still raise its own request", independent_parts)

	# ─── rejected cancellation ───
	def rejected():
		a = F.b
		req = _req(F.b_rejected)
		_assert(req.request_status == "Rejected" and req.rejection_reason == "Not agreed", req.request_status)
		_assert(_ds(DN, a.dn2) == 0 and _ds(PL, a.pl2) == 1, "cancelled though rejected")
		_assert(RS.evaluate(PL, a.pl2).stage == RS.LOCKED, RS.evaluate(PL, a.pl2).stage)
		_assert(not RS.blocked("download", PL, a.pl2), "downloads still blocked after the rejection")
		refused(lambda: as_(F.wh, api.execute_cancellation, DN, a.dn2), "not covered")
		refused(lambda: as_(F.wh, api.execute_cancellation, DN, a.dn2, F.b_rejected))
	check("7.5 Rejected cancellation: nothing cancelled, restrictions lifted, cannot be executed", rejected)

	# ─── whole order with two parts, a dispatched and a draft Delivery Note ───
	def whole_order_two_parts():
		a = F.b
		for r in frappe.get_all("Order Change and Cancellation Request", {"sales_order": a.so, "request_status": "Pending Accounts Approval"}, pluck="name"):
			as_(F.acc, api.reject_requests, [r], "Clearing for the next case")
		_assert(_sle(a.dn1) == -40, _sle(a.dn1))
		n = F.b_req = _cancel_request(F.ecom, SO, a.so, "order")
		_assert({(d.document_type, d.document_id) for d in _req(n).cancellation_details}
			== {(DN, a.dn1), (PL, a.pl1), (DN, a.dn2), (PL, a.pl2), (SO, a.so)}, "scope")
		refused(lambda: as_(F.wh, api.execute_cancellation, PL, a.pl1), "linked document cancellation")
		_exec(F.wh, DN, a.dn2)
		_exec(F.wh, PL, a.pl2)  # its own Delivery Note is gone, the other part's is not its concern
		_assert(_req(n).request_status == "Pending Warehouse Cancellation", _req(n).request_status)
		refused(lambda: as_(F.ecom, api.execute_cancellation, SO, a.so), "linked document cancellation")
		_exec(F.wh, DN, a.dn1)
		_exec(F.wh, PL, a.pl1)
		_assert(_req(n).request_status == "Pending Sales Order Cancellation", _req(n).request_status)
		_exec(F.ecom, SO, a.so)
		_assert(_ds(SO, a.so) == 2 and _req(n).request_status == "Cancellation Completed")
	check("7.5 Whole order with two Pick Lists: each Delivery Note before its own Pick List, the order last", whole_order_two_parts)

	def stock_back():
		a = F.b
		_assert(_ds(DN, a.dn1) == 2 and _sle(a.dn1) == 0, (_ds(DN, a.dn1), _sle(a.dn1)))
		_assert(_delivered(a.so) == [0, 0], _delivered(a.so))
	check("7.7.3 Dispatched Delivery Note cancelled: stock reversed, delivered quantity back to 0", stock_back)

	def after_so_cancel():
		a = F.b
		refused(lambda: E._mk_pl(a.so, f, {it1: 5}))
		refused(lambda: create_delivery_note_from_pick_list(a.pl1))
	check("7.10 D: order cancelled, no new Pick List or Delivery Note", after_so_cancel)

	# ─── whole order when a Pick List is still a draft ───
	def draft_pick_list():
		a = _two_parts(draft2=True)
		_assert(_ds(PL, a.pl2) == 0, "fixture: second Pick List is not a draft")
		n = _cancel_request(F.ecom, SO, a.so, "order")
		_exec(F.wh, PL, a.pl1)
		refused(lambda: as_(F.wh, frappe.delete_doc, PL, a.pl2))  # cannot vanish from the scope
		_exec(F.wh, PL, a.pl2)
		row = frappe.db.get_value(PL, a.pl2, ["docstatus", "status", "custom_workflow_status"], as_dict=True)
		_assert(row.docstatus == 2 and row.status == "Cancelled" and row.custom_workflow_status == "Cancelled", row)
		if frappe.db.table_exists("Stock Reservation Entry"):
			_assert(not frappe.db.count("Stock Reservation Entry", {"voucher_no": a.so, "docstatus": 1}), "stock still reserved")
		_exec(F.ecom, SO, a.so)
		_assert(_req(n).request_status == "Cancellation Completed", _req(n).request_status)
	check("7.5 Whole order with a Draft Pick List in it: the draft is cancelled too", draft_pick_list)

	# ─── no Warehouse documents ───
	def only_invoice():
		so = E._mk_ecom_so(f, f["cust_partial"], f"PO-{F.tag}-OI", [(it1, 5, 100, 10)])
		frappe.db.set_value(SO, so, "custom_only_invoice", 1, update_modified=False)
		_download(so, None)
		frappe.flags.order_request_outbox = []
		n = _cancel_request(F.ecom, SO, so, "order")
		_assert([d.document_type for d in _req(n).cancellation_details] == [SO], "scope")
		_assert(_req(n).request_status == "Pending Sales Order Cancellation", _req(n).request_status)
		_assert(not outbox("cancel_wh", n), "Warehouse told about an Only Invoice order")
		msg = as_(F.ecom, C.message_for, SO, so)
		_assert("can now proceed" in msg["message"] and "linked documents" not in msg["message"] and msg["can_execute"], msg)
		refused(lambda: as_(F.wh, api.execute_cancellation, SO, so))
		_exec(F.ecom, SO, so)
		_assert(_ds(SO, so) == 2 and _req(n).request_status == "Cancellation Completed")
	check("7.5 Only Invoice order: straight to the Sales Order, no Warehouse step", only_invoice)

	# ─── Warehouse documents gone first, the order cancelled later (7.8) ───
	def so_after_warehouse():
		a = _order(dn=None)
		_download(a.so, a.pl)
		frappe.flags.order_request_outbox = []
		n = _cancel_request(F.wh, PL, a.pl, "pl")
		_exec(F.wh, PL, a.pl)
		_assert(_req(n).request_status == "Cancellation Completed" and _ds(SO, a.so) == 1)
		told = {u for o in outbox("wh_done", n) for u in o["users"]}
		owner = frappe.db.get_value(SO, a.so, "owner")
		_assert(F.ecom in told, ("E-Commerce not told", told))
		_assert(owner in told or owner == "Administrator", ("creator not told", owner))
		refused(lambda: frappe.get_doc(SO, a.so).cancel())
		n2 = _cancel_request(F.ecom, SO, a.so, "order", approve=False)
		_assert([d.document_type for d in _req(n2).cancellation_details] == [SO], "cancelled Pick List listed again")
		refused(lambda: as_(F.ecom, api.execute_cancellation, SO, a.so), "not covered")
		as_(F.acc, api.approve_requests, [n2])
		_assert(_req(n2).request_status == "Pending Sales Order Cancellation", _req(n2).request_status)
		_exec(F.ecom, SO, a.so)
		_assert(_ds(SO, a.so) == 2)
	check("7.8 Warehouse-only cancellation leaves the order active; cancelling it needs its own approval", so_after_warehouse)

	# ─── Delivery Note only, then a replacement (7.7.1, 7.10 B) ───
	def dn_only():
		a = F.c = _order(dn="submitted")
		_download(a.so, a.pl)
		n = _cancel_request(F.wh, DN, a.dn, "dn")
		_assert(create_delivery_note_from_pick_list(a.pl) == a.dn, "a second Delivery Note was made")
		_exec(F.wh, DN, a.dn)
		_assert(_sle(a.dn) == 0 and _delivered(a.so) == [0, 0], (_sle(a.dn), _delivered(a.so)))
		_assert(_ds(PL, a.pl) == 1 and _ds(SO, a.so) == 1 and _req(n).request_status == "Cancellation Completed")
		new = create_delivery_note_from_pick_list(a.pl)
		a.dn_new = new.get("name") if isinstance(new, dict) else new
		_assert(a.dn_new != a.dn and _ds(DN, a.dn_new) == 0, new)
	check("7.7.1 / 7.10 B: dispatched DN only, Pick List stays, a replacement DN can be made", dn_only)

	# ─── Delivery Note and Pick List from the Delivery Note (7.7.2, 7.10 C) ───
	def dn_and_pl():
		a = F.c
		n = _cancel_request(F.wh, DN, a.dn_new, "dn_pl")
		refused(lambda: as_(F.wh, api.execute_cancellation, PL, a.pl), "linked document cancellation")
		_exec(F.wh, DN, a.dn_new)
		_exec(F.wh, PL, a.pl)
		_assert(_req(n).request_status == "Cancellation Completed" and _ds(SO, a.so) == 1)
		refused(lambda: create_delivery_note_from_pick_list(a.pl))
		new = E._mk_pl(a.so, f, {it1: 30, it2: 20})
		_assert(_ds(PL, new.get("name") if isinstance(new, dict) else new) == 1)
	check("7.7.2 / 7.10 C: DN + Pick List from the DN; no DN on the cancelled Pick List, a new Pick List works", dn_and_pl)

	# ─── failures (17.11, 17.12) ───
	def _failing(doctype):
		real = C._cancel

		def boom(dt, name, req):
			if dt == doctype:
				raise frappe.ValidationError("Simulated cancel failure")
			return real(dt, name, req)
		C._cancel = boom
		return real

	def dn_fails():
		a = F.d = _order(dn="submitted")
		_download(a.so, a.pl)
		n = F.d_req = _cancel_request(F.ecom, SO, a.so, "order")
		real = _failing(DN)
		try:
			res = as_(F.wh, api.execute_cancellation, DN, a.dn)
		finally:
			C._cancel = real
		_assert(not res["ok"] and _req(n).request_status == "Execution Failed", res)
		_assert(_ds(DN, a.dn) == 1 and _sle(a.dn) == -50, "half cancelled")
		refused(lambda: as_(F.wh, api.execute_cancellation, PL, a.pl), "linked document cancellation")
		refused(lambda: as_(F.ecom, api.execute_cancellation, SO, a.so), "linked document cancellation")
		_assert(RS.blocked("download", DN, a.dn) and RS.blocked("create_pl", SO, a.so), "restrictions dropped after the failure")
		for mod, user in (("Pick List", F.wh),):
			rows = as_(user, C.pending_cancellations, mod)
			_assert(any(r["name"] == n and "Simulated" in (r["execution_failure_reason"] or "") for r in rows), "failure not in the pending view")
	check("17.11 DN fails: Pick List and order stay blocked, restrictions and the pending view keep it", dn_fails)

	def pl_fails_after_dn():
		a, n = F.d, F.d_req
		r = as_(F.wh, api.retry_request, n)
		_assert(r["ok"] and _ds(DN, a.dn) == 2, r)
		_assert(_req(n).request_status == "Pending Warehouse Cancellation" and not _req(n).execution_failure_reason, _req(n).request_status)
		real = _failing(PL)
		try:
			res = as_(F.wh, api.execute_cancellation, PL, a.pl)
		finally:
			C._cancel = real
		_assert(not res["ok"] and _req(n).request_status == "Execution Failed")
		_assert(_ds(DN, a.dn) == 2, "the completed DN cancellation was reversed")
		refused(lambda: as_(F.ecom, api.execute_cancellation, SO, a.so), "linked document cancellation")
		_exec(F.wh, PL, a.pl)
		_exec(F.ecom, SO, a.so)
		_assert(_req(n).request_status == "Cancellation Completed" and _ds(SO, a.so) == 2, _req(n).request_status)
	check("17.11 DN retried, then the Pick List fails: the cancelled DN stays, retry completes the order", pl_fails_after_dn)

	# ─── Offline order: Sales, not E-Commerce (2.3) ───
	def offline():
		a = _order(dn=None)
		frappe.db.set_value(SO, a.so, "custom_channel", "Offline", update_modified=False)
		_download(a.so, a.pl)
		refused(lambda: as_(F.ecom, api.submit_cancellation_request, SO, a.so, "order", "r", "m"))
		n = _cancel_request(F.sales, SO, a.so, "order")
		_exec(F.wh, PL, a.pl)
		refused(lambda: as_(F.ecom, api.execute_cancellation, SO, a.so))
		_exec(F.sales, SO, a.so)
		_assert(_ds(SO, a.so) == 2 and _req(n).request_status == "Cancellation Completed")
	check("2.3 Offline order: cancelled by Sales, E-Commerce refused", offline)

	# ─── a cancelled document is history only (9.9) ───
	def cancelled_is_closed():
		from alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry import save_delivery_note_data
		from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import save_pick_list_data, save_pick_list_keep_draft
		from alpinos.after_submit_sync import update_after_submit_fields

		a = _order()
		_download(a.so, a.pl)
		_cancel_request(F.wh, PL, a.pl, "pl_dn")
		_exec(F.wh, DN, a.dn)
		_exec(F.wh, PL, a.pl)
		row = frappe.db.get_value("Pick List Item", {"parent": a.pl}, ["name", "qty"], as_dict=True)
		date = frappe.db.get_value(SO, a.so, "custom_dispatch_date")
		head = frappe.as_json({"custom_gate": "G-LATE", "custom_dispatch_date": add_days(today(), 9)})
		rows = frappe.as_json([{"name": row.name, "qty": 3}])
		for save in (save_pick_list_data, save_pick_list_keep_draft):
			refused(lambda: as_(F.wh, save, a.pl, head, rows))
		_assert(frappe.db.get_value("Pick List Item", row.name, "qty") == row.qty, "quantity of a cancelled Pick List changed")
		_assert(frappe.db.get_value(PL, a.pl, "custom_gate") != "G-LATE", "header of a cancelled Pick List changed")
		_assert(frappe.db.get_value(SO, a.so, "custom_dispatch_date") == date, "its date reached the active order")
		refused(lambda: as_(F.wh, update_after_submit_fields, PL, a.pl, {"custom_gate": "G-LATE"}))
		refused(lambda: as_(F.wh, save_delivery_note_data, a.dn, {"custom_lr_gr_no": "LR-LATE"}))
		# one that was never in a report (no lock on it), and a batch-only edit, which the lock allows
		b = _two_parts(draft2=True)
		_cancel_request(F.ecom, SO, b.so, "order")
		_exec(F.wh, PL, b.pl1)
		_exec(F.wh, PL, b.pl2)
		left = []
		for n, change in ((b.pl2, {"qty": 3}), (a.pl, {"qty": row.qty, "custom_batch_code": "LATE-BATCH"})):
			r = frappe.db.get_value("Pick List Item", {"parent": n}, ["name", "qty"], as_dict=True)
			for save in (save_pick_list_data, save_pick_list_keep_draft):
				try:
					as_(F.wh, save, n, frappe.as_json({"custom_gate": frappe.db.get_value(PL, n, "custom_gate")}), frappe.as_json([dict(change, name=r.name)]))
					left.append((n, save.__name__, "accepted"))
				except Exception:
					frappe.clear_messages()
			now = frappe.db.get_value("Pick List Item", r.name, ["qty", "custom_batch_code"], as_dict=True)
			if now.qty != r.qty or now.custom_batch_code == "LATE-BATCH":
				left.append((n, "written", now))
		_assert(not left, left)
		for dt, n, scope in ((PL, a.pl, "pl"), (DN, a.dn, "dn")):
			refused(lambda: as_(F.wh, lambda: frappe.get_doc(dt, n).submit()))
			refused(lambda: as_(F.wh, api.submit_cancellation_request, dt, n, scope, "r", "m"), "cancelled")
			refused(lambda: as_(F.wh, api.submit_change_request, dt, n, {"header": {"custom_gate": "G"}}, "r", "m"), "cancelled")
	check("9.9 Cancelled Pick List and Delivery Note: no edit, no submit, no new request; the order is untouched", cancelled_is_closed)

	# ─── creation blocked while an approved cancellation waits (7.10) ───
	def creation_waits():
		a = _order(dn=None)
		_download(a.so, a.pl)
		n = _cancel_request(F.ecom, SO, a.so, "order")
		refused(lambda: as_(F.wh, create_delivery_note_from_pick_list, a.pl), "awaiting execution")
		_exec(F.wh, PL, a.pl)
		refused(lambda: as_(F.wh, E._mk_pl, a.so, f, {it1: 30, it2: 20}), "awaiting execution")
		_exec(F.ecom, SO, a.so)
		_assert(_req(n).request_status == "Cancellation Completed")
		refused(lambda: as_(F.ecom, api.execute_cancellation, SO, a.so, n), "already been cancelled")
	check("7.10 No new Delivery Note or Pick List while an approved cancellation waits; no second cancellation", creation_waits)

	# ─── no way round the request ───
	def no_bypass():
		a = _order(dn="submitted")
		_download(a.so, a.pl)
		for dt, n, u in ((DN, a.dn, F.wh), (PL, a.pl, F.wh), (SO, a.so, F.ecom)):
			refused(lambda: as_(u, lambda: frappe.get_doc(dt, n).cancel()))
			_assert(_ds(dt, n) == 1, (dt, n))
		req = _cancel_request(F.wh, DN, a.dn, "dn", approve=False)
		refused(lambda: as_(F.wh, api.execute_cancellation, DN, a.dn, req), None)
		_assert(_ds(DN, a.dn) == 1, "cancelled before the approval")
	check("17.11 No cancellation without an approved request, through any button", no_bypass)
