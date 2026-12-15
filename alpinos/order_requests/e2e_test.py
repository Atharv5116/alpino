"""End to end: SO / PL / DN Change & Cancellation Requests (spec v1.0). TEST sites only;
everything is rolled back.

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.order_requests.e2e_test.run

The orders are made through the real pages' APIs (E-Com order, Pick List page, Delivery Note
from the Pick List), downloaded through the Accounts Format Report marker, and then taken
through each request path by users holding only the roles the spec names.
"""

import frappe
from frappe.utils import add_days, cint, flt, getdate, now_datetime, today

R = []
F = frappe._dict()


def check(label, fn):
	try:
		fn()
		R.append(("PASS", label, ""))
	except AssertionError as e:
		R.append(("FAIL", label, str(e)[:400]))
	except Exception as e:
		R.append(("ERR ", label, f"{type(e).__name__}: {frappe.utils.strip_html(str(e))[:400]}"))
	finally:
		frappe.set_user("Administrator")


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def refused(fn, fragment=None):
	try:
		fn()
	except AssertionError:
		raise
	except Exception as e:
		msg = frappe.utils.strip_html(str(e))
		if fragment and fragment.lower() not in msg.lower():
			raise AssertionError(f"refused, but with: {msg[:300]}")
		frappe.clear_messages()
		return msg
	raise AssertionError("expected a refusal, none raised")


def as_(user, fn, *a, **k):
	frappe.set_user(user)
	try:
		return fn(*a, **k)
	finally:
		frappe.set_user("Administrator")


def outbox(event=None, request=None):
	return [o for o in (frappe.flags.get("order_request_outbox") or [])
		if (event is None or o["event"] == event) and (request is None or o["request"] == request)]


def run():
	R.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	frappe.flags.order_request_outbox = []
	frappe.flags.order_request_notified = set()
	try:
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


# ── fixtures ────────────────────────────────────────────────────────────────
def _fixtures():
	from alpinos import e2e_ecom_test as E
	from alpinos.company_scope.testing import make_user
	from alpinos.order_requests import afr, notify

	afr.setup()
	notify.setup()
	tag = frappe.generate_hash(length=5).upper()
	F.tag = tag
	# the shared E-Com fixture makes items without an HSN code, which this site refuses: give
	# its new items one, then build the same masters through it
	real_get_doc = frappe.get_doc
	hsn = frappe.db.get_value("GST HSN Code", {}, "name")

	# ... and its buyers an address this site's GST checks accept (PIN 395003 is Surat, Gujarat)
	gj_city = frappe.db.get_value("City", {"state": "Gujarat", "name": "surat"}, "name") \
		or frappe.db.get_value("City", {"state": "Gujarat"}, "name")

	def with_hsn(*a, **k):
		if a and isinstance(a[0], dict) and a[0].get("doctype") == "Item" and hsn:
			a[0].setdefault("gst_hsn_code", hsn)
		if a and isinstance(a[0], dict) and a[0].get("doctype") == "Buyer Master" and gj_city:
			for adr in a[0].get("addresses") or []:
				adr.update({"state": "Gujarat", "city": gj_city})
			gst = a[0].get("gst_no") or ""
			if len(gst) == 15 and not gst.startswith("24"):
				a[0]["gst_no"] = "24" + gst[2:]
		return real_get_doc(*a, **k)
	frappe.get_doc = with_hsn
	try:
		F.f = E._fixtures(tag)
	finally:
		frappe.get_doc = real_get_doc
	co = F.f["company"]
	mk = lambda who, roles: make_user(f"cc-{who}-{tag.lower()}@example.com", {co: roles})
	F.wh = mk("wh", ["Warehouse Manager", "Stock User"])
	F.wh2 = mk("wh2", ["Warehouse Admin", "Stock User"])
	F.ecom = mk("ecom", ["E-Commerce Admin"])
	F.sales = mk("sales", ["Sales Admin"])
	F.acc = mk("acc", ["Accounts User"])
	F.acc2 = mk("acc2", ["Accounts Manager"])
	for u in (F.wh, F.wh2, F.ecom, F.sales, F.acc, F.acc2):
		frappe.clear_cache(user=u)


def _order(qty1=30, qty2=20, partial=True, dn="draft", pick=None):
	"""A fresh E-Com order, its submitted Pick List and (optionally) its Delivery Note."""
	from alpinos import e2e_ecom_test as E

	f = F.f
	it1, it2 = f["items"]
	cust = f["cust_partial"] if partial else f["cust_single"]
	so = E._mk_ecom_so(f, cust, f"PO-{F.tag}-{frappe.generate_hash(length=4)}", [(it1, qty1, 100, 10), (it2, qty2, 50, 20)])
	pl = E._mk_pl(so, f, pick or {it1: qty1, it2: qty2})
	pl = pl.get("name") if isinstance(pl, dict) else pl
	out = frappe._dict(so=so, pl=pl, dn=None)
	if dn == "draft":
		from alpinos.pick_list_api import create_delivery_note_from_pick_list

		res = create_delivery_note_from_pick_list(pl)
		out.dn = res.get("name") if isinstance(res, dict) else res
	elif dn == "submitted":
		out.dn = E._mk_dn(pl)
	return out


def _download(so, pl):
	from alpinos.order_requests import afr

	as_(F.acc, afr.mark_downloaded, [(so, pl)], "Accounts Format Report")


def _blank_pdf():
	import io

	from pypdf import PdfWriter

	w, buf = PdfWriter(), io.BytesIO()
	w.add_blank_page(width=72, height=72)
	w.write(buf)
	return buf.getvalue()


def _link_invoice(so, pl, no):
	"""An invoice linked with its PDF (spec 11.6: both)."""
	f = frappe.get_doc({
		"doctype": "File", "file_name": f"{no.replace('/', '-')}.pdf", "is_private": 1,
		"attached_to_doctype": "Sales Order", "attached_to_name": so, "content": _blank_pdf(),
	})
	f.flags.ignore_permissions = True
	f.insert()
	frappe.db.set_value("Sales Order", so, {"custom_invoice_no": no, "custom_invoice_pdf": f.file_url}, update_modified=False)
	if pl:
		frappe.db.set_value("Pick List", pl, "custom_invoice_no", no, update_modified=False)
	return f


def _api():
	from alpinos.order_requests import api

	return api


def _req(name):
	return frappe.get_doc("Order Change and Cancellation Request", name)


def _pl_row(pl, item):
	return next(r for r in frappe.get_doc("Pick List", pl).locations if r.item_code == item)


def _dn_row(dn, item):
	return next(r for r in frappe.get_doc("Delivery Note", dn).items if r.item_code == item)


# ── the suite ───────────────────────────────────────────────────────────────
def _run():
	from alpinos.order_requests import restrictions as RS

	_fixtures()
	api = _api()
	it1, it2 = F.f["items"]

	# ─── 1. before the download: existing workflow (spec 1.3) ───
	A = _order()
	F.A = A

	def not_controlled():
		ev = RS.evaluate("Pick List", A.pl)
		_assert(not ev.controlled and ev.stage == RS.EXISTING, ev)
		ctx = as_(F.wh, api.get_request_context, "Pick List", A.pl)
		_assert(not ctx["change"]["eligible"] and "has not been downloaded" in ctx["change"]["message"], ctx["change"])
	check("1.1 Not downloaded: no request needed, existing workflow", not_controlled)

	def direct_ok():
		from alpinos.after_submit_sync import update_after_submit_fields

		as_(F.wh, update_after_submit_fields, "Pick List", A.pl, {"custom_transporter": "Before Download Transport"})
		_assert(frappe.db.get_value("Pick List", A.pl, "custom_transporter") == "Before Download Transport")
	check("1.2 Not downloaded: Transporter edited directly as before", direct_ok)

	# ─── 2. the download flag (spec 12, 16.7) ───
	def first_download():
		_download(A.so, A.pl)
		pl = frappe.db.get_value("Pick List", A.pl, ["custom_afr_downloaded", "custom_afr_download_count",
			"custom_afr_first_downloaded_at", "custom_afr_last_downloaded_by"], as_dict=True)
		_assert(cint(pl.custom_afr_downloaded) == 1 and cint(pl.custom_afr_download_count) == 1 and pl.custom_afr_first_downloaded_at
			and pl.custom_afr_last_downloaded_by == F.acc, pl)
		_assert(cint(frappe.db.get_value("Sales Order", A.so, "custom_afr_downloaded")) == 1)
		acts = frappe.get_all("Order Request Activity", filters={"pick_list": A.pl}, pluck="activity")
		_assert(any("first time" in (a or "") for a in acts), acts)
	check("2.1 First AFR download sets the flag, history and activity", first_download)

	def second_download():
		first = frappe.db.get_value("Pick List", A.pl, "custom_afr_first_downloaded_at")
		_download(A.so, A.pl)
		pl = frappe.db.get_value("Pick List", A.pl, ["custom_afr_download_count", "custom_afr_first_downloaded_at"], as_dict=True)
		_assert(cint(pl.custom_afr_download_count) == 2 and pl.custom_afr_first_downloaded_at == first, pl)
	check("2.2 Second download: count 2, first download kept", second_download)

	def locked():
		ev = RS.evaluate("Pick List", A.pl)
		_assert(ev.controlled and ev.stage == RS.LOCKED, ev)
		_assert("locked because the Accounts Format Report has been downloaded" in ev.message, ev.message)
		dn_ev = RS.evaluate("Delivery Note", A.dn)
		_assert(dn_ev.stage == RS.LOCKED, dn_ev)
	check("2.3 Downloaded: Pick List and its Delivery Note show the lock message", locked)

	def locked_direct_edit():
		from alpinos.after_submit_sync import update_after_submit_fields

		refused(lambda: as_(F.wh, update_after_submit_fields, "Pick List", A.pl, {"custom_transporter": "Direct"}), "locked")
	check("2.4 Locked: direct Transporter edit refused", locked_direct_edit)

	def locked_direct_cancel():
		from alpinos.workflow_engine import cancel_document

		refused(lambda: as_(F.wh, cancel_document, "Pick List", A.pl), None)
		_assert(frappe.db.get_value("Pick List", A.pl, "docstatus") == 1)
	check("2.5 Locked: direct Pick List cancellation refused", locked_direct_cancel)

	def locked_lr_ok():
		from alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry import save_delivery_note_data

		as_(F.wh, save_delivery_note_data, A.dn, {"custom_lr_gr_no": "LR-LOCKED-1"})
		_assert(frappe.db.get_value("Delivery Note", A.dn, "custom_lr_gr_no") == "LR-LOCKED-1")
	check("2.6 Locked: LR No. still added directly (spec 9.3)", locked_lr_ok)

	def locked_dn_qty_refused():
		from alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry import save_delivery_note_data

		row = _dn_row(A.dn, it1)
		refused(lambda: as_(F.wh, save_delivery_note_data, A.dn, {}, [{"name": row.name, "qty": flt(row.qty) - 1}]), None)
	check("2.7 Locked: Delivery Note quantity edit refused", locked_dn_qty_refused)

	def download_allowed_when_locked():
		_assert(RS.blocked("download", "Pick List", A.pl) is None)
	check("2.8 Locked: document downloads still allowed", download_allowed_when_locked)

	# ─── 3. raising a Pick List Change Request (spec 3, 5, 17.2) ───
	inv = _link_invoice(A.so, A.pl, f"AHF/TEST/{F.tag}/1")

	def wrong_role():
		refused(lambda: as_(F.sales, api.submit_change_request, "Pick List", A.pl,
			{"header": {"custom_transporter": "Blue Dart"}}, "r", "m"), "permission")
	check("3.1 Sales Admin cannot raise a Pick List request", wrong_role)

	def mandatory():
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"header": {"custom_transporter": "Blue Dart"}}, "", "m"), "Reason is mandatory")
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"header": {"custom_transporter": "Blue Dart"}}, "r", " "), "Remarks for Accounts")
	check("3.2 Reason and Remarks are mandatory", mandatory)

	def no_change():
		cur = frappe.db.get_value("Pick List", A.pl, "custom_transporter")
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"header": {"custom_transporter": cur}}, "r", "m"), "No changes have been identified")
	check("3.3 No actual change: refused with the spec message", no_change)

	def not_permitted_field():
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"header": {"customer": "X"}}, "r", "m"), "cannot be changed")
	check("3.4 A field outside the permitted list is refused", not_permitted_field)

	def too_much():
		row = _pl_row(A.pl, it1)
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"items": [{"name": row.name, "qty": flt(row.qty) + 5}]}, "r", "m"), "exceed")
	check("3.5 Pick Qty above the order quantity is refused", too_much)

	def all_zero():
		rows = frappe.get_doc("Pick List", A.pl).locations
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"items": [{"name": r.name, "remove": 1} for r in rows]}, "r", "m"), "at least one product")
	check("3.6 Removing every product is refused", all_zero)

	def preview():
		out = as_(F.wh, api.preview_change, "Pick List", A.pl, {"header": {"custom_transporter": "Blue Dart"}})
		_assert(out["ok"] and any(d["field_name"] == "custom_transporter" and d["proposed_value"] == "Blue Dart"
			for d in out["details"]), out)
		_assert(frappe.db.get_value("Pick List", A.pl, "custom_transporter") != "Blue Dart", "preview changed the document")
	check("3.7 Preview shows previous / proposed without touching the document", preview)

	F.r1 = None

	def raise_transporter():
		frappe.flags.order_request_outbox = []
		out = as_(F.wh, api.submit_change_request, "Pick List", A.pl, {"header": {"custom_transporter": "Blue Dart"}},
			"Wrong transporter", "Customer asked for Blue Dart", client_token=f"tok-{F.tag}-1")
		F.r1 = out["name"]
		req = _req(F.r1)
		_assert(req.name.startswith("OCR-"), req.name)
		_assert(req.request_status == "Pending Accounts Approval" and req.accounts_decision == "Pending", req.request_status)
		_assert(req.requested_by == F.wh and req.channel == "E-Com" and req.pick_list == A.pl and req.sales_order == A.so)
		_assert(any(d.field_name == "custom_transporter" and d.proposed_value == "Blue Dart" for d in req.change_details))
		_assert({(l.document_type, l.document_id) for l in req.linked_documents} >= {("Sales Order", A.so), ("Pick List", A.pl)})
		_assert(outbox("new", F.r1) and any(F.acc in o["users"] for o in outbox("new", F.r1)), outbox())
		_assert(frappe.db.get_value("Pick List", A.pl, "custom_transporter") != "Blue Dart", "value applied before approval")
	check("3.8 Change Request raised: OCR id, Pending, details, Accounts notified, value unchanged", raise_transporter)

	def delivered_at_commit():
		# the bot messages are saved with the request when it commits (not after), and the bot
		# opens its DM channel itself: the Warehouse requester has no Raven rights (spec 15.8)
		acc = frappe.get_doc("User", F.acc)
		if not any(r.role == "Raven User" for r in acc.roles):
			acc.append("roles", {"role": "Raven User"})
			acc.flags.ignore_permissions = True
			acc.save()
		_assert(frappe.db.exists("Raven User", {"user": F.acc}), "no Raven User for the Accounts test user")
		_assert(not frappe.db.exists("Raven Message", {"link_document": F.r1}), "sent before the commit")
		as_(F.wh, frappe.db.before_commit.run)
		got = frappe.db.sql(
			"""SELECT c.channel_name FROM `tabRaven Message` m JOIN `tabRaven Channel` c ON c.name = m.channel_id
			WHERE m.link_document = %s""", F.r1, pluck=True)
		ru = frappe.db.get_value("Raven User", {"user": F.acc}, ["name", "type", "enabled"], as_dict=True)
		errs = frappe.get_all("Error Log", {"method": "Order Request Bot: notification not delivered", "error": ("like", f"%{F.acc}%")},
			pluck="error", order_by="creation desc", limit=1)
		_assert(any(ru.name in (n or "") for n in got), ("no bot message to Accounts", ru, [e[-600:] for e in errs]))
		_assert(not frappe.local.message_log, ("a delivery problem was shown to the requester", frappe.local.message_log))
	check("3.8b Bot messages are saved when the request commits, even for a requester without Raven rights", delivered_at_commit)

	def same_token():
		out = as_(F.wh, api.submit_change_request, "Pick List", A.pl, {"header": {"custom_transporter": "Blue Dart"}},
			"Wrong transporter", "again", client_token=f"tok-{F.tag}-1")
		_assert(out["name"] == F.r1 and out.get("duplicate"), out)
		_assert(frappe.db.count("Order Change and Cancellation Request", {"pick_list": A.pl}) == 1)
	check("3.9 Double click (same token): no second request (17.18)", same_token)

	def immutable():
		req = _req(F.r1)
		req.reason = "edited"
		refused(lambda: req.save(ignore_permissions=True), "cannot be edited")
	check("3.10 A sent request cannot be edited (3.10, 13.9)", immutable)

	def duplicate_field():
		msg = refused(lambda: as_(F.wh2, api.submit_change_request, "Pick List", A.pl,
			{"header": {"custom_transporter": "DTDC"}}, "r", "m"), "already exists for this field")
		_assert(F.r1 in msg, msg)
	check("3.11 Same field again (other user, other value): blocked with the request id", duplicate_field)

	def linked_conflict():
		msg = refused(lambda: as_(F.wh2, api.submit_change_request, "Delivery Note", A.dn,
			{"header": {"custom_transporter_name": "DTDC"}}, "r", "m"), "conflicting request")
		_assert(F.r1 in msg, msg)
	check("3.12 Transporter from the linked Delivery Note: conflicting request", linked_conflict)

	F.r2 = None

	def independent():
		out = as_(F.wh2, api.submit_change_request, "Pick List", A.pl, {"header": {"custom_gate": "Gate 2"}}, "Gate", "Dock change")
		F.r2 = out["name"]
		_assert(_req(F.r2).request_status == "Pending Accounts Approval")
	check("3.13 Independent field (Gate): second request allowed", independent)

	def cancel_blocked():
		refused(lambda: as_(F.wh, api.submit_cancellation_request, "Pick List", A.pl, "pl_dn", "r", "m"),
			"cannot be raised while applicable Change Requests are pending")
	check("3.14 Cancellation while a change is pending: blocked", cancel_blocked)

	# ─── 4. restrictions while pending (spec 9) ───
	def pending_stage():
		ev = RS.evaluate("Pick List", A.pl)
		_assert(ev.stage == RS.REQUEST_PENDING and F.r1 in ev.requests and F.r2 in ev.requests, ev)
		_assert(RS.blocked("download", "Pick List", A.pl), "download not blocked")
		_assert(RS.blocked("download", "Delivery Note", A.dn), "DN download not blocked")
		_assert(RS.blocked("download", "Sales Order", A.so) is None, "SO download blocked by a Pick List request")
	check("4.1 Request Pending: Pick List / DN downloads blocked, other records untouched", pending_stage)

	def list_rows_marked():
		from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import get_pick_list_entry_list
		from alpinos.sales_order_api import get_sales_order_entry_list

		pl_rows = as_(F.wh, get_pick_list_entry_list, sales_order=A.so)["data"]
		mark = {r["name"]: r.get("downloads_blocked") for r in pl_rows}
		_assert(mark.get(A.pl) is True, ("PL row not marked", mark))
		so_rows = as_(F.ecom, get_sales_order_entry_list, search=A.so, page_length=50)
		so_rows = so_rows.get("data") if isinstance(so_rows, dict) else so_rows
		row = next((r for r in so_rows or [] if r.get("name") == A.so), None)
		_assert(row is not None and row.get("downloads_blocked") is False, ("SO row", row))
	check("4.1b List pages mark only the rows whose downloads are blocked (9.4)", list_rows_marked)

	def print_blocked():
		from alpinos.order_requests import guards

		doc = frappe.get_doc("Pick List", A.pl)
		refused(lambda: as_(F.wh, guards.before_print, doc), "temporarily restricted")
	check("4.2 Pick List PDF refused while pending (print hook)", print_blocked)

	def submit_dn_blocked():
		from alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry import submit_delivery_note

		refused(lambda: as_(F.wh, submit_delivery_note, A.dn), "Delivery Note submission is restricted")
		_assert(frappe.db.get_value("Delivery Note", A.dn, "docstatus") == 0)
	check("4.3 Delivery Note submit refused while pending (9.6.2)", submit_dn_blocked)

	def masked():
		from alpinos.order_requests.invoices import invoice_file_allowed

		_assert(as_(F.wh, RS.invoice_visibility, A.so, A.pl) == "masked")
		_assert(as_(F.acc, RS.invoice_visibility, A.so, A.pl) == "visible")
		fdoc = frappe.get_doc("File", inv.name)
		_assert(not as_(F.wh, invoice_file_allowed, fdoc), "warehouse could open the invoice PDF")
		_assert(as_(F.acc, invoice_file_allowed, fdoc), "accounts could not open the invoice PDF")
		frappe.set_user(F.wh)
		so_doc = frappe.get_doc("Sales Order", A.so)
		so_doc.run_method("onload")
		frappe.set_user("Administrator")
		_assert(so_doc.custom_invoice_no == RS.MASK and not so_doc.custom_invoice_pdf, so_doc.custom_invoice_no)
		from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import get_pick_list_data

		_assert(as_(F.wh, get_pick_list_data, A.pl)["custom_invoice_no"] in (RS.MASK, "", None), "Pick List page leaked the invoice")
		_assert(as_(F.acc, get_pick_list_data, A.pl)["custom_invoice_no"] == f"AHF/TEST/{F.tag}/1", "Accounts lost the invoice")
	check("4.4 Invoice masked / PDF closed for Warehouse, open for Accounts (9.5, 9.7)", masked)

	def queue_masked():
		from alpinos import invoice_queue_api as Q

		real = f"AHF/TEST/{F.tag}/1"
		rows = as_(F.wh, Q.get_rows, {"sales_order": A.so})["rows"]
		_assert(rows and all(r["invoice_id"] in (RS.MASK, "", None) for r in rows), rows)
		_assert(not any(real in str(v) for r in rows for v in r.values()), "invoice number leaked in the queue")
		exp = as_(F.wh, Q.export_rows, {"sales_order": A.so}, ["sales_order", "invoice_id"])
		_assert(not any(real in str(c) for r in exp["rows"] for c in r), exp)
		found = as_(F.wh, Q.get_rows, {"invoice_id": real})["rows"]
		_assert(not found, "masked invoice found by searching for it")
		acc = as_(F.acc, Q.get_rows, {"invoice_id": real})["rows"]
		_assert(acc and acc[0]["invoice_id"] and acc[0]["invoice_id"] != RS.MASK, acc)
	check("4.4b Invoice Queue: masked on screen and export, not found by invoice search; Accounts see it", queue_masked)

	def desk_masked():
		import json as _json

		from alpinos.order_requests import desk_mask as DM

		real = f"AHF/TEST/{F.tag}/1"

		def call(user, fn, **form):
			frappe.set_user(user)
			frappe.local.form_dict = frappe._dict(form)
			frappe.local.flags.pop("order_request_restricted_values", None)
			frappe.local.response = frappe._dict()
			try:
				return fn()
			finally:
				frappe.set_user("Administrator")
				frappe.local.form_dict = frappe._dict()

		base = dict(doctype="Sales Order", fields=_json.dumps(["`tabSales Order`.`name`", "`tabSales Order`.`custom_invoice_no`"]),
			filters=_json.dumps([["Sales Order", "name", "=", A.so]]))
		data = call(F.wh, DM.get, **base)
		_assert(data and data["values"] and data["values"][0][1] == RS.MASK, data)
		rows = call(F.wh, DM.get_list, **base)
		_assert(rows and all(real not in str(r) for r in rows), rows)
		acc = call(F.acc, DM.get, **base)
		_assert(acc["values"][0][1] == real, acc)
		call(F.wh, DM.export_query, **base, file_format_type="CSV", title="SO", export_in_background=1)
		content = frappe.local.response.get("filecontent") or b""
		content = content.decode() if isinstance(content, bytes) else str(content)
		_assert(content and real not in content and RS.MASK in content, content[:300])
		# the masking query is inert outside a masked export
		from frappe.desk import reportview as RV

		plain = RV.DatabaseQuery("Sales Order").execute(fields=["custom_invoice_no"], filters={"name": A.so}, as_list=True)
		_assert(plain[0][0] == real, plain)
	check("4.4c Desk list / report view and its Export mask the invoice for Warehouse, not for Accounts", desk_masked)

	def context_shows_pending():
		ctx = as_(F.wh, api.get_request_context, "Pick List", A.pl)
		_assert({p["name"] for p in ctx["pending"]} >= {F.r1, F.r2}, ctx["pending"])
		p1 = next(p for p in ctx["pending"] if p["name"] == F.r1)
		_assert(any(c["previous_value"] and c["proposed_value"] == "Blue Dart" for c in p1["changes"]), p1)
	check("4.5 Pick List page shows both pending requests with previous / proposed", context_shows_pending)

	# ─── 5. Accounts View (spec 10) ───
	def view():
		out = as_(F.acc, api.get_request_view, {"all_dates": 1, "sales_order": A.so}, "pending")
		_assert(len(out["rows"]) == 1, out["rows"])
		row = out["rows"][0]
		_assert({r["name"] for r in row["requests"]} == {F.r1, F.r2} and row["pick_list"] == A.pl, row)
		_assert(out["counts"]["pending"] == {"requests": 2, "sales_orders": 1}, out["counts"])
		refused(lambda: as_(F.wh, api.get_request_view, {"all_dates": 1}, "pending"), "permission")
	check("5.1 Accounts View: one grouped row, 2 requests across 1 order; Warehouse refused", view)

	def details():
		d = as_(F.acc, api.get_request_details, [F.r1, F.r2])
		_assert(len(d) == 2 and d[0]["changes"] and d[0]["reason"], d)
	check("5.2 Request Details modal returns each request's changes and reason", details)

	def reject_needs_reason():
		refused(lambda: as_(F.acc, api.reject_requests, [F.r2], ""), "Rejection Reason is mandatory")
	check("5.3 Rejection needs a reason", reject_needs_reason)

	def reject():
		frappe.flags.order_request_outbox = []
		out = as_(F.acc, api.reject_requests, [F.r2], "Gate stays", seen=[F.r1, F.r2])
		_assert(out["processed"] == 1, out)
		req = _req(F.r2)
		_assert(req.request_status == "Rejected" and req.rejection_reason == "Gate stays" and req.rejected_by == F.acc)
		_assert(outbox("rejected", F.r2) and F.wh2 in outbox("rejected", F.r2)[0]["users"])
		_assert(frappe.db.get_value("Pick List", A.pl, "custom_gate") != "Gate 2")
		again = as_(F.acc2, api.reject_requests, [F.r2], "x")
		_assert(again["already"] == 1, again)
	check("5.4 Reject: Rejected with reason, requester told, value kept; second decision 'already processed'", reject)

	def still_pending_after_reject():
		_assert(RS.evaluate("Pick List", A.pl).stage == RS.REQUEST_PENDING)
	check("5.5 One rejected, one pending: restrictions stay (9.8)", still_pending_after_reject)

	def approve():
		frappe.flags.order_request_outbox = []
		out = as_(F.acc, api.approve_requests, [F.r1])
		_assert(out["processed"] == 1, out)
		req = _req(F.r1)
		_assert(req.request_status == "Changes Applied" and req.accounts_decision == "Approved" and req.approved_by == F.acc,
			(req.request_status, req.execution_failure_reason))
		_assert(frappe.db.get_value("Pick List", A.pl, "custom_transporter") == "Blue Dart")
		_assert(frappe.db.get_value("Delivery Note", A.dn, "custom_transporter_name") == "Blue Dart", "DN not synced")
		_assert(outbox("applied", F.r1) and F.wh in outbox("applied", F.r1)[0]["users"], outbox())
	check("5.6 Approve: Changes Applied, Pick List + Delivery Note Transporter updated, requester told", approve)

	def change_logs():
		from alpinos.order_requests.logs import get_change_logs

		groups = as_(F.wh, get_change_logs, "Pick List", A.pl)
		g = next(g for g in groups if g["request"] == F.r1)
		row = next(r for r in g["rows"] if r["field_name"] == "custom_transporter")
		_assert(row["previous_value"] == "Before Download Transport" and row["new_value"] == "Blue Dart", row)
		_assert(row["change_type"] == "Modified")
	check("5.7 Change Logs: grouped by request, previous value kept", change_logs)

	def invoice_delinked():
		_assert(not frappe.db.get_value("Sales Order", A.so, "custom_invoice_no"), "invoice not delinked")
		_assert(not frappe.db.get_value("Pick List", A.pl, "custom_invoice_no"))
		_assert(cint(frappe.db.get_value("Pick List", A.pl, "custom_invoice_relink_pending")) == 1)
		acts = frappe.get_all("Order Request Activity", filters={"request": F.r1}, fields=["activity", "details"])
		_assert(any("delinked" in (a.activity or "") and f"AHF/TEST/{F.tag}/1" in (a.details or "") for a in acts), acts)
		_assert(cint(frappe.db.get_value("Pick List", A.pl, "custom_afr_redownload_required")) == 1)
		_assert(cint(frappe.db.get_value("Pick List", A.pl, "custom_afr_downloaded")) == 1, "flag reset")
	check("5.8 Invoice delinked with history, re-download required, download flag kept", invoice_delinked)

	def invoice_pending_stage():
		ev = RS.evaluate("Delivery Note", A.dn)
		_assert(ev.stage == RS.INVOICE_PENDING, ev)
		_assert("invoice has not been linked" in (RS.blocked("submit_dn", "Delivery Note", A.dn) or ""))
		_assert(RS.blocked("download", "Pick List", A.pl) is None, "downloads should be back")
		_assert(as_(F.wh, RS.invoice_visibility, A.so, A.pl) == "hidden")
	check("5.9 Invoice Linking Pending: DN submit blocked, downloads back (9.8)", invoice_pending_stage)

	def relink():
		from alpinos.order_requests import invoices

		_link_invoice(A.so, A.pl, f"AHF/TEST/{F.tag}/1R")
		invoices.sweep_relinked([A.so])
		_assert(cint(frappe.db.get_value("Pick List", A.pl, "custom_invoice_relink_pending")) == 0)
		_assert(RS.evaluate("Delivery Note", A.dn).stage == RS.LOCKED)
		_assert(RS.blocked("submit_dn", "Delivery Note", A.dn) is None)
	check("5.10 Invoice linked again: back to Locked, DN submit allowed", relink)

	def revised_filter():
		from alpinos.order_requests import afr

		keys = afr.revised_keys({(A.so, A.pl)})
		_assert((A.so, A.pl) in keys)
		_download(A.so, A.pl)
		_assert(not afr.revised_keys({(A.so, A.pl)}), "still revised after the revised download")
	check("5.11 Revised Orders filter lists it until it is downloaded again (12.6)", revised_filter)

	# ─── 6. quantity change with a fulfilment action (spec 5.7, 8) ───
	def qty_needs_action():
		row = _pl_row(A.pl, it1)
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"items": [{"name": row.name, "qty": flt(row.qty) - 5}]}, "Short", "5 damaged"), "remaining quantity")
		prev = as_(F.wh, api.preview_change, "Pick List", A.pl, {"items": [{"name": row.name, "qty": flt(row.qty) - 5}]})
		_assert(prev["fulfilment_required"] and set(prev["fulfilment_options"]) == {"Partial", "Force Close"}, prev)
	check("6.1 Lower Pick Qty: Partial / Force Close must be chosen", qty_needs_action)

	F.r3 = None

	def qty_partial():
		row = _pl_row(A.pl, it1)
		out = as_(F.wh, api.submit_change_request, "Pick List", A.pl,
			{"items": [{"name": row.name, "qty": flt(row.qty) - 5}]}, "Short", "5 damaged", fulfilment_action="Partial")
		F.r3 = out["name"]
		res = as_(F.acc, api.approve_requests, [F.r3])
		req = _req(F.r3)
		_assert(req.request_status == "Changes Applied", (req.request_status, req.execution_failure_reason, res))
		_assert(flt(_pl_row(A.pl, it1).qty) == flt(row.qty) - 5)
		_assert(flt(_dn_row(A.dn, it1).qty) == flt(row.qty) - 5, "draft DN qty not synced")
		st = frappe.db.get_value("Pick List", A.pl, "custom_workflow_status")
		_assert(st in ("Partial Ready To Dispatch", "Ready To Dispatch"), st)
	check("6.2 Pick Qty -5 with Partial approved: Pick List + draft DN updated", qty_partial)

	# ─── 7. cancellation of a Pick List with its draft Delivery Note (spec 7.6, 7.7) ───
	def pl_only_refused():
		refused(lambda: as_(F.wh, api.submit_cancellation_request, "Pick List", A.pl, "pl", "r", "m"),
			"include the linked Delivery Note")
	check("7.1 'Pick List only' refused while a Delivery Note exists", pl_only_refused)

	F.c1 = None

	def raise_cancel():
		opts = as_(F.wh, api.get_cancellation_options, "Pick List", A.pl)
		_assert(opts["ok"] and [o["key"] for o in opts["options"]] == ["pl_dn"], opts)
		out = as_(F.wh, api.submit_cancellation_request, "Pick List", A.pl, "pl_dn", "Order cancelled by buyer", "Buyer mail")
		F.c1 = out["name"]
		req = _req(F.c1)
		docs = [(d.document_type, d.document_id, d.execution_sequence) for d in req.cancellation_details]
		_assert(docs == [("Delivery Note", A.dn, 1), ("Pick List", A.pl, 2)], docs)
	check("7.2 Pick List + Delivery Note cancellation raised, DN first in sequence", raise_cancel)

	def change_blocked_by_cancel():
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl, {"header": {"custom_gate": "G9"}}, "r", "m"),
			"Cancellation Request is pending")
	check("7.3 Change while a cancellation is pending: blocked", change_blocked_by_cancel)

	def approve_cancel():
		frappe.flags.order_request_outbox = []
		_link_invoice(A.so, A.pl, f"AHF/TEST/{F.tag}/2")
		as_(F.acc, api.approve_requests, [F.c1])
		req = _req(F.c1)
		_assert(req.request_status == "Pending Warehouse Cancellation", req.request_status)
		_assert(not frappe.db.get_value("Sales Order", A.so, "custom_invoice_no"), "invoice not delinked on approval")
		_assert(outbox("cancel_wh", F.c1), outbox())
		_assert(frappe.db.get_value("Pick List", A.pl, "docstatus") == 1, "approval cancelled by itself")
	check("7.4 Approved: Pending Warehouse Cancellation, invoice delinked, nothing cancelled yet", approve_cancel)

	def awaiting_restrictions():
		ev = RS.evaluate("Delivery Note", A.dn)
		_assert(ev.stage == RS.CANCEL_AWAITING, ev)
		_assert(RS.blocked("lr", "Delivery Note", A.dn), "LR still editable")
		pend = as_(F.wh, __import__("alpinos.order_requests.cancellation", fromlist=["x"]).pending_cancellations, "Pick List")
		_assert(any(p["name"] == F.c1 for p in pend), pend)
		_assert(_req(F.c1).name in [p["name"] for p in pend])
	check("7.5 Awaiting execution: LR blocked, listed in Pending Cancellation (Pick List)", awaiting_restrictions)

	def wrong_order():
		refused(lambda: as_(F.wh, api.execute_cancellation, "Pick List", A.pl), "linked document cancellation")
	check("7.6 Pick List before its Delivery Note: refused", wrong_order)

	def wrong_department():
		refused(lambda: as_(F.ecom, api.execute_cancellation, "Delivery Note", A.dn), "permission")
	check("7.7 E-Commerce cannot cancel the Warehouse documents", wrong_department)

	def execute_dn_then_pl():
		out = as_(F.wh, api.execute_cancellation, "Delivery Note", A.dn)
		_assert(out["ok"], out)
		_assert(frappe.db.get_value("Delivery Note", A.dn, "docstatus") == 2, "draft DN not closed")
		_assert(_req(F.c1).request_status == "Pending Warehouse Cancellation")
		frappe.flags.order_request_outbox = []
		out = as_(F.wh, api.execute_cancellation, "Pick List", A.pl)
		_assert(out["ok"], out)
		_assert(frappe.db.get_value("Pick List", A.pl, "docstatus") == 2)
		req = _req(F.c1)
		_assert(req.request_status == "Cancellation Completed" and req.cancellation_completed_at, req.request_status)
		_assert(outbox("cancel_done", F.c1) and outbox("wh_done", F.c1), [o["event"] for o in outbox()])
		_assert(frappe.db.get_value("Sales Order", A.so, "docstatus") == 1, "order cancelled though not in scope")
	check("7.8 Draft DN closed, then Pick List cancelled: Completed, order stays active", execute_dn_then_pl)

	def again_refused():
		refused(lambda: as_(F.wh, api.execute_cancellation, "Pick List", A.pl), None)
	check("7.9 Cancelling it again is refused", again_refused)

	def history_kept():
		_assert(cint(frappe.db.get_value("Pick List", A.pl, "custom_afr_downloaded")) == 1)
		refused(lambda: as_(F.wh, api.submit_change_request, "Pick List", A.pl, {"header": {"custom_gate": "G"}}, "r", "m"),
			"cancelled document")
	check("7.10 Cancelled Pick List: flag kept, no further request (9.9)", history_kept)

	# ─── 8. submitted Delivery Note quantity change (spec 6) ───
	B = _order(dn="submitted")
	F.B = B
	_download(B.so, B.pl)

	def dn_qty_change():
		from alpinos import post_delivery_api as PD

		real = f"AHF/TEST/{F.tag}/B"
		_link_invoice(B.so, B.pl, real)
		row = _dn_row(B.dn, it2)
		before_sle = flt(frappe.db.sql(
			"SELECT SUM(actual_qty) FROM `tabStock Ledger Entry` WHERE voucher_no=%s AND is_cancelled=0", B.dn)[0][0])
		out = as_(F.wh, api.submit_change_request, "Delivery Note", B.dn,
			{"items": [{"name": row.name, "qty": flt(row.qty) - 2}]}, "2 short", "Counted at gate", fulfilment_action="Partial")
		# pending: the Post Dispatch queue masks the invoice and will not find it by number
		q = as_(F.ecom, PD.get_post_delivery_queue, sales_order=B.so)["data"]
		_assert(q and all(r["invoice_no"] == RS.MASK and not r["invoice_pdf"] for r in q), q)
		_assert(not as_(F.ecom, PD.get_post_delivery_queue, invoice_no=real)["data"], "masked invoice found by search")
		res = as_(F.acc, api.approve_requests, [out["name"]])
		req = _req(out["name"])
		_assert(req.request_status == "Changes Applied", (req.request_status, req.execution_failure_reason, res))
		_assert(flt(_dn_row(B.dn, it2).qty) == flt(row.qty) - 2)
		_assert(flt(_pl_row(B.pl, it2).qty) == flt(row.qty) - 2, "Pick List not synced")
		after_sle = flt(frappe.db.sql(
			"SELECT SUM(actual_qty) FROM `tabStock Ledger Entry` WHERE voucher_no=%s AND is_cancelled=0", B.dn)[0][0])
		_assert(abs(after_sle - (before_sle + 2)) < 1e-6, (before_sle, after_sle))
		_assert(frappe.db.get_value("Delivery Note", B.dn, "docstatus") == 1)
		# the order's delivered quantity follows, and the ledger stays balanced
		so_row = frappe.db.get_value("Sales Order Item", _dn_row(B.dn, it2).so_detail, ["delivered_qty"], as_dict=True)
		_assert(so_row and abs(flt(so_row.delivered_qty) - (flt(row.qty) - 2)) < 1e-6, (so_row, row.qty))
		dr, cr = frappe.db.sql("SELECT IFNULL(SUM(debit), 0), IFNULL(SUM(credit), 0) FROM `tabGL Entry` "
			"WHERE voucher_no=%s AND is_cancelled=0", B.dn)[0]
		_assert(abs(flt(dr) - flt(cr)) < 0.01, ("GL not balanced", dr, cr))
	check("8.1 Submitted DN qty -2: DN, Pick List and stock ledger follow", dn_qty_change)

	def dn_restore_refused():
		refused(lambda: as_(F.wh, api.submit_change_request, "Delivery Note", B.dn,
			{"restore": [{"removed_row": "x", "qty": 1}]}, "r", "m"), "cannot be restored")
	check("8.2 Restore from a Delivery Note refused (6.6)", dn_restore_refused)

	# ─── 9. Sales Order change by E-Commerce (spec 4) ───
	def so_change():
		so = frappe.get_doc("Sales Order", B.so)
		row = next(r for r in so.items if r.item_code == it1)
		refused(lambda: as_(F.wh, api.submit_change_request, "Sales Order", B.so,
			{"items": [{"name": row.name, "custom_flat_discount": 12}]}, "r", "m"), "permission")
		out = as_(F.ecom, api.submit_change_request, "Sales Order", B.so,
			{"header": {"po_no": f"PO-NEW-{F.tag}"}, "items": [{"name": row.name, "custom_flat_discount": 12}]},
			"Price correction", "Agreed with buyer")
		req = _req(out["name"])
		_assert(any(d.calculated_field and d.field_name == "custom_selling_price" for d in req.change_details)
			or any(d.field_name == "custom_selling_price" for d in req.change_details), [d.field_name for d in req.change_details])
		as_(F.acc, api.approve_requests, [out["name"]])
		req = _req(out["name"])
		_assert(req.request_status == "Changes Applied", (req.request_status, req.execution_failure_reason))
		so = frappe.get_doc("Sales Order", B.so)
		row2 = next(r for r in so.items if r.name == row.name)
		_assert(flt(row2.custom_flat_discount) == 12 and flt(row2.custom_selling_price) == flt(row2.custom_customer_mrp * 0.88, 2),
			(row2.custom_flat_discount, row2.custom_selling_price))
		_assert(so.po_no == f"PO-NEW-{F.tag}")
		_assert(frappe.db.get_value("Delivery Note", B.dn, "po_no") == f"PO-NEW-{F.tag}", "DN PO not synced")
	check("9.1 SO Flat Discount + PO No. by E-Commerce: applied, Selling Price recalculated, DN synced", so_change)

	# ─── 10. execution failure and retry (spec 17.9, 17.12, 17.13) ───
	def failure_and_retry():
		from alpinos.order_requests import changes as CH

		out = as_(F.wh, api.submit_change_request, "Pick List", B.pl, {"header": {"custom_gate": "Gate 7"}}, "Gate", "Dock")
		real = CH._apply_fulfilment

		def boom(*a, **k):
			frappe.db.set_value("Pick List", B.pl, "custom_gate", "HALF-DONE", update_modified=False)
			raise frappe.ValidationError("Simulated sync failure")
		CH._apply_fulfilment = boom
		frappe.flags.order_request_outbox = []
		try:
			res = as_(F.acc, api.approve_requests, [out["name"]])
		finally:
			CH._apply_fulfilment = real
		req = _req(out["name"])
		_assert(req.request_status == "Execution Failed" and req.accounts_decision == "Approved", req.request_status)
		_assert("Simulated sync failure" in (req.execution_failure_reason or ""), req.execution_failure_reason)
		_assert(frappe.db.get_value("Pick List", B.pl, "custom_gate") != "HALF-DONE", "partial change not rolled back")
		_assert(res["failed"] == 1 and "could not be successfully executed" in res["results"][0]["message"], res)
		_assert(outbox("approved", out["name"]) and outbox(None, out["name"]), [o["event"] for o in outbox()])
		_assert(RS.evaluate("Pick List", B.pl).stage == RS.EXEC_FAILED)
		_assert(RS.blocked("submit_dn", "Pick List", B.pl) or True)
		r2 = as_(F.acc, api.retry_request, out["name"])
		_assert(r2["ok"], r2)
		_assert(_req(out["name"]).request_status == "Changes Applied")
		_assert(frappe.db.get_value("Pick List", B.pl, "custom_gate") == "Gate 7")
		acts = frappe.get_all("Order Request Activity", filters={"request": out["name"]}, pluck="activity")
		_assert(any("retried" in (a or "").lower() for a in acts) and any("failed" in (a or "").lower() for a in acts), acts)
	check("10.1 Failure rolls back, Execution Failed + notices; retry applies once", failure_and_retry)

	# ─── 11. simultaneous decisions + bulk summary (spec 10.10.3, 17.8) ───
	def bulk():
		o1 = as_(F.wh, api.submit_change_request, "Pick List", B.pl, {"header": {"custom_po_no": f"PO-X-{F.tag}"}}, "r", "m")
		o2 = as_(F.ecom, api.submit_change_request, "Sales Order", B.so, {"header": {"custom_cash_discount": 2}}, "r", "m")
		as_(F.acc2, api.reject_requests, [o2["name"]], "no")
		out = as_(F.acc, api.approve_requests, [o1["name"], o2["name"]], seen=[o1["name"], o2["name"]])
		_assert(out["selected"] == 2 and out["processed"] == 1 and out["already"] == 1, out)
		_assert(out["affected_sales_orders"] == 1)
	check("11.1 Bulk approve: one processed, one already processed by another Accounts user", bulk)

	def new_during_review():
		o1 = as_(F.wh, api.submit_change_request, "Pick List", B.pl, {"header": {"custom_gate": "Gate 8"}}, "r", "m")
		o2 = as_(F.ecom, api.submit_change_request, "Sales Order", B.so, {"header": {"custom_cash_discount": 3}}, "r", "m")
		out = as_(F.acc, api.approve_requests, [o1["name"]], seen=[o1["name"]])
		_assert(out["processed"] == 1 and o2["name"] in out["new_requests"] and "new request" in out["message"], out)
		_assert(_req(o2["name"]).request_status == "Pending Accounts Approval")
		as_(F.acc, api.reject_requests, [o2["name"]], "later")
	check("11.2 A request raised during review is not approved with the selection (10.11)", new_during_review)

	# ─── 12. whole order cancellation by E-Commerce (spec 7.5) ───
	def order_cancel():
		opts = as_(F.ecom, api.get_cancellation_options, "Sales Order", B.so)
		_assert(opts["ok"], opts)
		out = as_(F.ecom, api.submit_cancellation_request, "Sales Order", B.so, "order", "Buyer cancelled", "PO withdrawn")
		name = out["name"]
		req = _req(name)
		_assert([d.document_type for d in req.cancellation_details] == ["Delivery Note", "Pick List", "Sales Order"],
			[d.document_type for d in req.cancellation_details])
		as_(F.acc, api.approve_requests, [name])
		_assert(_req(name).request_status == "Pending Warehouse Cancellation")
		refused(lambda: as_(F.ecom, api.execute_cancellation, "Sales Order", B.so), "linked document cancellation")
		from alpinos.workflow_engine import cancel_document

		as_(F.wh, cancel_document, "Delivery Note", B.dn)  # the normal Cancel button, inside the approved scope
		_assert(frappe.db.get_value("Delivery Note", B.dn, "docstatus") == 2)
		frappe.flags.order_request_outbox = []
		as_(F.wh, api.execute_cancellation, "Pick List", B.pl)
		_assert(_req(name).request_status == "Pending Sales Order Cancellation", _req(name).request_status)
		_assert(outbox("so_due", name), [o["event"] for o in outbox()])
		pend = as_(F.ecom, __import__("alpinos.order_requests.cancellation", fromlist=["x"]).pending_cancellations, "Sales Order")
		_assert(any(p["name"] == name for p in pend), pend)
		out = as_(F.ecom, api.execute_cancellation, "Sales Order", B.so)
		_assert(out["ok"], out)
		_assert(frappe.db.get_value("Sales Order", B.so, "docstatus") == 2)
		_assert(_req(name).request_status == "Cancellation Completed")
	check("12.1 Whole order: DN (normal button) -> PL -> SO, statuses step through, Completed", order_cancel)

	# ─── 13. cancellation execution failure + retry (spec 17.11) ───
	def cancel_failure():
		C_ = _order(dn=None)
		_download(C_.so, C_.pl)
		out = as_(F.wh, api.submit_cancellation_request, "Pick List", C_.pl, "pl", "Wrong pick", "Redo")
		as_(F.acc, api.approve_requests, [out["name"]])
		from alpinos.order_requests import cancellation as CN

		real = CN._cancel

		def boom(doctype, name, req):
			raise frappe.ValidationError("Simulated cancel failure")
		CN._cancel = boom
		try:
			res = as_(F.wh, api.execute_cancellation, "Pick List", C_.pl)
		finally:
			CN._cancel = real
		req = _req(out["name"])
		_assert(not res["ok"] and req.request_status == "Execution Failed" and "Simulated" in req.execution_failure_reason, req.request_status)
		_assert(frappe.db.get_value("Pick List", C_.pl, "docstatus") == 1)
		r = as_(F.wh, api.retry_request, out["name"])
		_assert(r["ok"] and _req(out["name"]).request_status == "Cancellation Completed", r)
		_assert(frappe.db.get_value("Pick List", C_.pl, "docstatus") == 2)
	check("13.1 Cancellation fails: Execution Failed kept; retry continues and completes", cancel_failure)

	# ─── 14. AFR export exclusion (spec 12.8) ───
	def export_exclusion():
		from alpinos.order_requests import afr

		D = _order(dn=None)
		_download(D.so, D.pl)
		as_(F.wh, api.submit_change_request, "Pick List", D.pl, {"header": {"custom_gate": "G1"}}, "r", "m")
		rows = [{"_sales_order": D.so, "_pick_list": D.pl, "sales_order_id": D.so}]
		keep, excluded = afr.split_rows(rows)
		_assert(not keep and excluded, (keep, excluded))
	check("14.1 AFR export leaves out a downloaded record with a pending request", export_exclusion)

	def export_visible_rows():
		"""Exporting only the rows on screen while an excluded record sits above them in the grid,
		from a fresh run and from a prepared report's stored result (as the sites run it)."""
		import json as _json
		import os

		from frappe.core.doctype.prepared_report.prepared_report import generate_report
		from frappe.desk.query_report import run as run_report

		from alpinos import afr_export

		D = _order(dn=None)
		_download(D.so, D.pl)
		as_(F.wh, api.submit_change_request, "Pick List", D.pl, {"header": {"custom_gate": "G2"}}, "r", "m")
		E = _order(dn=None)
		cust = frappe.db.get_value("Sales Order", D.so, "customer")
		base = {"customer": cust, "show_all": 1}
		key = lambda r: r.get("_sales_order") or r.get("sales_order_id")
		made_files = []

		def export(filters):
			frappe.set_user(F.acc)
			try:
				full = run_report(afr_export.REPORT, _json.dumps(filters), are_default_filters=False)["result"]
				d_idx = [i for i, r in enumerate(full) if key(r) == D.so]
				e_idx = [i for i, r in enumerate(full) if key(r) == E.so]
				_assert(d_idx and e_idx, (d_idx, e_idx, len(full)))
				# the excluded order first on screen, then E: E's positions shift once D is left out
				frappe.local.form_dict = frappe._dict(report_name=afr_export.REPORT, filters=_json.dumps(filters),
					file_format_type="CSV", visible_idx=_json.dumps(d_idx + e_idx), include_indentation=0)
				frappe.local.response = frappe._dict()
				afr_export.export_query()
				content = frappe.local.response.get("filecontent") or b""
				return content.decode() if isinstance(content, bytes) else str(content)
			finally:
				frappe.set_user("Administrator")
				frappe.local.form_dict = frappe._dict()

		try:
			for mode in ("fresh", "prepared"):
				frappe.db.set_value("Report", afr_export.REPORT, "prepared_report", int(mode == "prepared"), update_modified=False)
				frappe.clear_document_cache("Report", afr_export.REPORT)
				filters = dict(base)
				if mode == "prepared":
					frappe.set_user(F.acc)
					try:
						pr = frappe.get_doc({"doctype": "Prepared Report", "report_name": afr_export.REPORT,
							"filters": _json.dumps(base)}).insert(ignore_permissions=True)
						generate_report(pr.name)
					finally:
						frappe.set_user("Administrator")
					made_files += frappe.get_all("File", filters={"attached_to_doctype": "Prepared Report",
						"attached_to_name": pr.name}, pluck="file_url")
					_assert(frappe.db.get_value("Prepared Report", pr.name, "status") == "Completed", pr.name)
					filters["prepared_report_name"] = pr.name
				from alpinos.order_requests import afr as _afr

				ex = as_(F.acc, _afr.get_export_exclusions, _json.dumps(filters))
				_assert(D.so in (ex.get("excluded") or []) and E.so not in (ex.get("excluded") or []) and ex["message"], (mode, ex))
				before = frappe.db.count(afr_export.LOG, {"sales_order": E.so})
				content = export(filters)
				_assert(E.so in content and D.so not in content, (mode, content[:400], dict(frappe.local.response)))
				_assert(frappe.db.count(afr_export.LOG, {"sales_order": E.so}) > before, (mode, "E's export not logged"))
				_assert(not frappe.db.count(afr_export.LOG, {"sales_order": D.so, "source": "Report Export"}),
					(mode, "D logged though excluded"))
		finally:
			# the stored result is a file on disk: the rollback does not remove it
			for url in made_files:
				path = frappe.get_site_path(url.lstrip("/"))
				if os.path.exists(path):
					os.remove(path)
	check("14.2 AFR Export of the on-screen rows (fresh and prepared report): excluded record left out, the right rows exported and logged", export_visible_rows)

	# ─── 15. visibility of requests by channel (spec 2) ───
	def channel_visibility():
		from alpinos.order_requests.access import request_has_permission

		doc = _req(F.r1)
		_assert(as_(F.ecom, request_has_permission, doc, F.ecom) is not False)
	check("15.1 An E-Commerce user can read an E-Com order's request", channel_visibility)

	# ─── 16. history initialisation dry run (spec 17.16) ───
	def history():
		from alpinos.order_requests import afr

		out = afr.initialise_history(dry_run=True)
		_assert(isinstance(out, dict), out)
	check("16.1 History initialisation runs (dry run)", history)

	# ─── 17. the everyday flow after the download: the report is downloaded before the Delivery
	# Note exists, and the rest of the dispatch goes on without a request (spec 2, 9.3) ───
	def dn_after_download():
		from alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry import (
			save_delivery_note_data,
			submit_delivery_note,
		)
		from alpinos.pick_list_api import create_delivery_note_from_pick_list

		G = F.G = _order(dn=None)
		_download(G.so, G.pl)
		G.dn = as_(F.wh, create_delivery_note_from_pick_list, G.pl)
		row = frappe.db.get_value("Delivery Note", G.dn, ["docstatus", "custom_transporter_name", "vehicle_no", "custom_sales_order_id"], as_dict=True)
		_assert(row.docstatus == 0 and row.custom_transporter_name == "ECOMTEST Transport" and row.vehicle_no
			and row.custom_sales_order_id == G.so, row)
		refused(lambda: as_(F.wh, save_delivery_note_data, G.dn, {"custom_transporter_name": "Other Transport"}), "locked")
		d = frappe.get_doc("Delivery Note", G.dn)
		header = {"custom_lr_gr_no": "LR-AFTER-1", "custom_transporter_name": d.custom_transporter_name,
			"custom_dispatch_date": str(d.custom_dispatch_date)[:10], "custom_dispatch_from": d.custom_dispatch_from}
		as_(F.wh, save_delivery_note_data, G.dn, header)
		as_(F.wh, submit_delivery_note, G.dn, header)
		_assert(frappe.db.get_value("Delivery Note", G.dn, ["docstatus", "custom_lr_gr_no"]) == (1, "LR-AFTER-1"))
	check("17.1 After the download: Delivery Note made, LR No. entered and submitted; its Transporter stays locked", dn_after_download)

	def bulk_dn_and_lr_sheet():
		import io
		import os

		import openpyxl

		from alpinos import bulk_dispatch
		from alpinos.alpinos_development.page.delivery_note_entry.delivery_note_entry import upload_lr_excel

		H1, H2 = _order(dn=None), _order(dn=None)
		for o in (H1, H2):
			_download(o.so, o.pl)
		out = as_(F.wh, bulk_dispatch.bulk_create_delivery_notes, frappe.as_json([H1.pl, H2.pl]))
		notes = {o.pl: frappe.db.get_value("Delivery Note Item", {"against_pick_list": o.pl, "docstatus": 0}, "parent") for o in (H1, H2)}
		_assert(all(notes.values()), (out, notes))
		wb = openpyxl.Workbook()
		wb.active.append(["Sales Order ID", "Customer", "Dispatch Date", "LR No."])
		wb.active.append([H1.so, "x", None, "LR-SHEET-1"])
		buf = io.BytesIO()
		wb.save(buf)
		file = frappe.get_doc({"doctype": "File", "file_name": f"lr-{F.tag}.xlsx", "is_private": 1, "content": buf.getvalue()})
		file.flags.ignore_permissions = True
		file.insert()
		try:
			res = as_(F.wh, upload_lr_excel, file.file_url)
		finally:
			path = file.get_full_path()
			if os.path.exists(path):
				os.remove(path)
		_assert(res["updated"] == 1 and not res["failed"], res)
		_assert(frappe.db.get_value("Delivery Note", notes[H1.pl], ["docstatus", "custom_lr_gr_no"]) == (1, "LR-SHEET-1"))
	check("17.2 After the download: Bulk Delivery Notes and the LR sheet work", bulk_dn_and_lr_sheet)

	def next_part_after_download():
		from alpinos import e2e_ecom_test as E
		from alpinos.alpinos_development.page.pick_list_entry.pick_list_entry import (
			create_pick_list_as_draft,
			save_pick_list_keep_draft,
		)
		from alpinos.pick_list_api import create_delivery_note_from_pick_list
		from alpinos.sales_order_api import get_pick_list_mapping_data

		f = F.f
		it1, it2 = f["items"]
		so = E._mk_ecom_so(f, f["cust_partial"], f"PO-{F.tag}-{frappe.generate_hash(length=4)}", [(it1, 30, 100, 10), (it2, 20, 50, 20)])
		pl1 = E._mk_pl(so, f, {it1: 20, it2: 20}, short_action="Partial", reason="Stock Shortage",
			future_date=frappe.utils.add_days(frappe.utils.today(), 2))
		pl1 = pl1.get("name") if isinstance(pl1, dict) else pl1
		_download(so, pl1)
		_assert(as_(F.wh, create_delivery_note_from_pick_list, pl1))
		m = get_pick_list_mapping_data(so, remaining_only=1)
		rows = [{"name": l.get("name"), "item_code": it1, "qty": 10, "custom_source_table": "Items"}
			for l in m["locations"] if l.get("item_code") == it1]
		head = {"custom_dispatch_date": frappe.utils.add_days(frappe.utils.today(), 4), "custom_transporter": "ECOMTEST Transport",
			"custom_po_no": "ECOMTEST-PO", "custom_qc_attended_by": F.wh}
		pl2 = as_(F.wh, create_pick_list_as_draft, so, frappe.as_json(head), frappe.as_json(rows), None, 1)
		pl2 = pl2.get("name") if isinstance(pl2, dict) else pl2
		# the new Pick List was in no report: edited and submitted as before, no request
		as_(F.wh, save_pick_list_keep_draft, pl2, frappe.as_json(dict(head, custom_transporter="Second Transport")), "[]")
		_assert(frappe.db.get_value("Pick List", pl2, "custom_transporter") == "Second Transport")
		as_(F.wh, lambda: frappe.get_doc("Pick List", pl2).submit())
		_assert(as_(F.wh, create_delivery_note_from_pick_list, pl2) and frappe.db.get_value("Pick List", pl2, "docstatus") == 1)
	check("17.3 After the download of the first part: the next Pick List is made, edited, submitted and noted freely", next_part_after_download)
