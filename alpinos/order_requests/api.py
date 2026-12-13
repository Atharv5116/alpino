"""Endpoints of the Change & Cancellation Request workflow (spec Sections 3, 10, 17).

Raising (Sales / E-Commerce / Warehouse), the Accounts decisions (individual and bulk), retries
and the information the document pages show. Every rule is checked here, on the server; the
pages only reflect it (spec 17.17).
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime, today

from alpinos.order_requests import afr, cancellation as C, changes as CH, invoices, logs, notify
from alpinos.order_requests import records as R
from alpinos.order_requests import restrictions as RS
from alpinos.order_requests.common import (
	APPLIED, APPROVED, CANCELLATION, CHANGE, COMPLETED, DECISION_APPROVED, DECISION_PENDING, DECISION_REJECTED, DN,
	FAILED, NO_PERMISSION, PENDING, PENDING_SO, PENDING_WAREHOUSE, PL, REJECTED, REQUEST, SO, UNRESOLVED,
	assert_can_decide, can_decide, can_raise, channel_label, request_link,
)

NOT_CONTROLLED = _(
	"The Accounts Format Report has not been downloaded for this document, so no request is needed. "
	"Kindly continue with the existing workflow."
)
CANCELLED_DOC = _("A request cannot be raised against a cancelled document.")
REASON_REQUIRED = _("Reason is mandatory.")
REMARKS_REQUIRED = _("Remarks for Accounts are mandatory.")
DUPLICATE_FIELD = _(
	"A pending Change Request already exists for this field under Request {0}. "
	"Kindly resolve the existing request before requesting another modification."
)
CONFLICT_LINKED = _("A conflicting request exists against a linked document. Kindly review the existing request. ({0})")
CANCEL_BLOCKED = _(
	"A Cancellation Request cannot be raised while applicable Change Requests are pending. "
	"Kindly coordinate with the Accounts Team to resolve the existing requests."
)
CHANGE_BLOCKED = _("A Change Request cannot be raised while an applicable Cancellation Request is pending or awaiting execution.")
CANCEL_DUPLICATE = _("A pending request already exists against the selected documents. Kindly resolve the existing request first.")
ALREADY_PROCESSED = _(
	"This request has already been processed by another Accounts user. Kindly refresh the request details to view its latest status."
)
NEW_REQUEST_RECEIVED = _("A new request has been received against this order. Kindly review the latest request details.")
APPROVED_NOT_EXECUTED = _(
	"The request has been approved by Accounts, but the approved action could not be successfully executed. "
	"Kindly review the failure details before retrying."
)
FULFILMENT_REQUIRED = _("Kindly select how the remaining quantity should be handled before submitting the request.")
REJECTION_REASON_REQUIRED = _("Rejection Reason is mandatory.")
STALE = _(
	"This request can no longer be processed using the current order information. "
	"Kindly review the latest document details and the applicable validation message."
)


def _txt(v):
	return (v or "").strip() if isinstance(v, str) else v


def _names(value):
	if isinstance(value, str):
		value = value.strip()
		value = frappe.parse_json(value) if value.startswith("[") else [value]
	return [v for v in dict.fromkeys(value or []) if v]


def _assert_read(doctype, name):
	if not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} does not exist.").format(_(doctype), name), frappe.DoesNotExistError)
	if not frappe.has_permission(doctype, "read", name):
		frappe.throw(NO_PERMISSION, frappe.PermissionError)


def _lock_order(so):
	"""Serialise request creation and decisions per order (spec 17.8, 17.18)."""
	frappe.db.sql("SELECT name FROM `tabSales Order` WHERE name = %s FOR UPDATE", so)


# ════════════════════════════════════════════════════════════════════════════
# eligibility and conflicts (spec 3.8, 3.12, 17.2-17.5)
# ════════════════════════════════════════════════════════════════════════════
def _eligibility(doctype, name, kind):
	"""frappe._dict(ok, message, so, pl, ev). Checks role, download condition, status and the
	cancellation-awaiting restriction; conflicts with other requests are checked separately."""
	out = frappe._dict(ok=False, message="", so=None, pl=None, ev=None)
	if doctype not in (SO, PL, DN):
		out.message = NO_PERMISSION
		return out
	docstatus = frappe.db.get_value(doctype, name, "docstatus")
	if docstatus is None:
		out.message = _("{0} {1} does not exist.").format(_(doctype), name)
		return out
	so, pl = R.record_of(doctype, name)
	out.so, out.pl = so, pl
	if cint(docstatus) == 2:
		out.message = CANCELLED_DOC
		return out
	if not so or cint(frappe.db.get_value(SO, so, "docstatus")) != 1:
		out.message = CANCELLED_DOC if so and cint(frappe.db.get_value(SO, so, "docstatus")) == 2 else NOT_CONTROLLED
		return out
	if not can_raise(doctype, so):
		out.message = NO_PERMISSION
		return out
	ev = RS.evaluate(doctype, name)
	out.ev = ev
	if not ev.controlled:
		out.message = NOT_CONTROLLED
		return out
	if ev.stage == RS.CANCEL_AWAITING:
		links = RS._links(ev.requests)
		out.message = (CHANGE_BLOCKED if kind == CHANGE else RS.CANCEL_AWAITING_MESSAGE) + links
		return out
	out.ok = True
	return out


def _scope_of(req):
	"""(order_level, set of pick lists) a request is about: exact, not the same-date extension."""
	if (req.get("scope_type") or "") == "Order" or req.get("requested_from") == SO:
		return True, set()
	pls = set()
	raw = req.get("affected_records")
	if raw is None:
		raw = frappe.db.get_value(REQUEST, req.name, "affected_records")
	for so_pl in (json.loads(raw) if raw else []):
		if so_pl and len(so_pl) > 1 and so_pl[1]:
			pls.add(so_pl[1])
	if req.get("pick_list"):
		pls.add(req.pick_list)
	return False, pls


def _overlap(a, b):
	return a[0] or b[0] or bool(a[1] & b[1])


def _conflict(so, kind, keys, scope, doctype, name):
	"""The message of the first unresolved request this new one conflicts with, else None."""
	for old in frappe.get_all(
		REQUEST,
		filters={"sales_order": so, "request_status": ("in", UNRESOLVED)},
		fields=["name", "request_type", "requested_from", "reference_document", "scope_type", "pick_list",
			"affected_records", "request_status"],
		order_by="requested_at asc, name asc",
	):
		old_scope = _scope_of(old)
		link = request_link(old.name)
		if kind == CHANGE and old.request_type == CHANGE:
			old_keys = set(frappe.get_all(
				"Order Request Change Detail",
				filters={"parent": old.name, "parenttype": REQUEST, "conflict_key": ("is", "set")},
				pluck="conflict_key",
			))
			if keys & old_keys:
				if old.requested_from == doctype and old.reference_document == name:
					return DUPLICATE_FIELD.format(link)
				return CONFLICT_LINKED.format(link)
			continue
		if not _overlap(scope, old_scope):
			continue
		if kind == CHANGE:  # an old cancellation
			return CHANGE_BLOCKED + f" ({link})"
		if old.request_type == CHANGE:
			return CANCEL_BLOCKED + f" ({link})"
		if old.request_status in (PENDING_WAREHOUSE, PENDING_SO, APPROVED, FAILED):
			return RS.CANCEL_AWAITING_MESSAGE + f" ({link})"
		return CANCEL_DUPLICATE + f" ({link})"
	return None


def _by_token(client_token):
	token = _txt(client_token)
	if not token:
		return None
	return frappe.db.get_value(REQUEST, {"client_token": token}, "name")


def _check_reason(reason, remarks):
	if not _txt(reason):
		frappe.throw(REASON_REQUIRED, title=_("Missing Information"))
	if not _txt(remarks):
		frappe.throw(REMARKS_REQUIRED, title=_("Missing Information"))


# ════════════════════════════════════════════════════════════════════════════
# document pages (spec 3.2-3.4, 3.7, 7.5, 9.10)
# ════════════════════════════════════════════════════════════════════════════
def _user_name(user):
	if not user:
		return ""
	return frappe.db.get_value("User", user, "full_name") or user


def _request_summary(name):
	req = frappe.get_doc(REQUEST, name)
	out = {
		"name": req.name, "request_type": req.request_type, "request_status": req.request_status,
		"accounts_decision": req.accounts_decision, "requested_from": req.requested_from,
		"reference_document": req.reference_document, "requested_by": req.requested_by,
		"requested_by_name": _user_name(req.requested_by), "requested_at": req.requested_at,
		"reason": req.reason, "remarks": req.remarks, "fulfilment_action": req.fulfilment_action,
		"fulfilment_reference": req.fulfilment_reference, "cancellation_scope": req.cancellation_scope,
		"rejected_by": _user_name(req.rejected_by), "rejected_at": req.rejected_at, "rejection_reason": req.rejection_reason,
		"approved_by": _user_name(req.approved_by), "approved_at": req.approved_at,
		"execution_failure_reason": req.execution_failure_reason, "failed_document": req.failed_document,
		"changes": [
			{"target_doctype": d.target_doctype, "target_document": d.target_document, "field_label": d.field_label,
				"field_name": d.field_name, "product_category": d.product_category, "sku": d.sku,
				"change_action": d.change_action, "previous_value": d.previous_value, "proposed_value": d.proposed_value,
				"calculated": cint(d.calculated_field), "applied_value": d.applied_value}
			for d in req.change_details
		],
		"cancellation": [
			{"document_type": d.document_type, "document_id": d.document_id, "execution_sequence": d.execution_sequence,
				"execution_status": d.execution_status, "failure_reason": d.failure_reason,
				"current_status": R.workflow_status(d.document_type, d.document_id),
				"cancelled_by": _user_name(d.cancelled_by), "cancelled_at": d.cancelled_at}
			for d in req.cancellation_details
		],
	}
	return out


@frappe.whitelist()
def get_request_context(doctype, name):
	"""Everything a Sales Order / Pick List / Delivery Note page needs about requests."""
	_assert_read(doctype, name)
	so, pl = R.record_of(doctype, name)
	ev = RS.evaluate(doctype, name)
	elig = _eligibility(doctype, name, CHANGE)
	elig_cancel = _eligibility(doctype, name, CANCELLATION)
	cancel_options, cancel_blocked = _open_cancellation_options(doctype, name, elig_cancel) if elig_cancel.ok else ([], None)
	if cancel_blocked:
		elig_cancel = frappe._dict(elig_cancel, ok=False, message=cancel_blocked)
	allowed = bool(so) and can_raise(doctype, so)
	pending = [_request_summary(n) for n in ev.requests]
	# the latest rejection raised from this document (spec 3.7: shown where it came from)
	rejected = frappe.get_all(
		REQUEST,
		filters={"requested_from": doctype, "reference_document": name, "request_status": REJECTED},
		pluck="name", order_by="rejected_at desc", limit=3,
	)
	executing = C.message_for(doctype, name)
	download_block = RS.blocked("download", doctype, name) if so else None
	return {
		"sales_order": so,
		"pick_list": pl,
		"fulfilment_reference": R.reference(so, pl) if so else None,
		"stage": ev.stage,
		"message": ev.message,
		"controlled": ev.controlled,
		"can_raise": allowed,
		"change": {"eligible": elig.ok, "message": "" if elig.ok else elig.message},
		"cancellation": {
			"eligible": elig_cancel.ok,
			"message": "" if elig_cancel.ok else elig_cancel.message,
			"options": cancel_options if elig_cancel.ok else [],
		},
		"pending": pending,
		"rejected": [_request_summary(n) for n in rejected],
		"approved_cancellation": executing,
		"invoice": RS.invoice_visibility(so, pl) if so else "visible",
		"is_accounts": can_decide(),
		# spec 9.4: the document download / print buttons are disabled with this message
		"downloads_blocked": bool(download_block),
		"download_message": download_block or "",
	}


@frappe.whitelist(methods=["POST"])
def preview_change(doctype, name, proposed):
	"""Previous / proposed / calculated values without touching the document (spec 3.3 step 2)."""
	_assert_read(doctype, name)
	elig = _eligibility(doctype, name, CHANGE)
	if not elig.ok:
		return {"ok": False, "message": elig.message}
	out = CH.preview(doctype, name, proposed)
	if out.get("ok"):
		keys = {d.get("conflict_key") for d in out.get("details") or [] if d.get("conflict_key")}
		msg = _conflict(elig.so, CHANGE, keys, (doctype == SO, {elig.pl} if elig.pl else set()), doctype, name)
		if msg:
			return {"ok": False, "message": msg}
	return out


def _linked_rows(so, docs):
	rows, seen = [], set()
	for dt, dn in [(SO, so)] + list(docs or []):
		if (dt, dn) in seen or not dn:
			continue
		seen.add((dt, dn))
		pl = dn if dt == PL else (R.pick_list_of_delivery_note(dn) if dt == DN else None)
		status = R.workflow_status(dt, dn)
		rows.append({
			"document_type": dt, "document_id": dn, "fulfilment_reference": R.reference(so, pl),
			"dispatch_date": R.dispatch_date_of(so, pl), "original_workflow_status": status,
			"current_workflow_status": status,
		})
	return rows


def _new_request(kind, doctype, name, elig, reason, remarks, client_token):
	so, pl = elig.so, elig.pl
	order = R.order(so)
	ctype = order.get("custom_offline_buyer_customer_type")
	if ctype and not frappe.db.exists("Alpino Customer Type", ctype):
		ctype = None
	dn = name if doctype == DN else None
	if not dn and pl:
		dns = R.delivery_notes_of_pick_list(pl)
		dn = dns[0] if dns else None
	day = R.dispatch_date_of(so, pl)
	now = now_datetime()
	req = frappe.new_doc(REQUEST)
	req.update({
		"request_type": kind, "requested_from": doctype, "reference_document": name,
		"request_status": PENDING, "accounts_decision": DECISION_PENDING,
		"created_by": frappe.session.user, "requested_by": frappe.session.user, "requested_at": now,
		"company": order.company, "channel": channel_label(order.custom_channel), "customer_type": ctype,
		"customer": order.customer, "customer_name": order.customer_name,
		"sales_order": so, "pick_list": pl, "delivery_note": dn,
		"dispatch_date": day, "original_dispatch_date": day, "fulfilment_reference": R.reference(so, pl),
		"reason": _txt(reason), "remarks": _txt(remarks), "client_token": _txt(client_token) or None,
	})
	return req


def _finish_new(req):
	req.flags.ignore_permissions = True
	req.insert()
	logs.activity(
		_("{0} Request raised").format(_(req.request_type)),
		reference=(req.requested_from, req.reference_document), request=req.name, sales_order=req.sales_order,
		pick_list=req.pick_list, delivery_note=req.delivery_note, fulfilment_reference=req.fulfilment_reference,
		details=_("Reason: {0}; Remarks: {1}").format(req.reason, req.remarks), event_key=f"raised:{req.name}",
	)
	notify.new_request(req)
	return {"name": req.name, "request_status": req.request_status}


@frappe.whitelist(methods=["POST"])
def submit_change_request(doctype, name, proposed, reason=None, remarks=None, fulfilment_action=None, client_token=None):
	"""Send for Accounts Approval (spec 3.3 step 4)."""
	_assert_read(doctype, name)
	done = _by_token(client_token)
	if done:
		return {"name": done, "request_status": frappe.db.get_value(REQUEST, done, "request_status"), "duplicate": 1}
	_check_reason(reason, remarks)
	so = R.sales_order_of(doctype, name)
	if so:
		_lock_order(so)
	elig = _eligibility(doctype, name, CHANGE)
	if not elig.ok:
		frappe.throw(elig.message, title=_("Change Request"))
	payload = frappe.parse_json(proposed) if isinstance(proposed, str) else (proposed or {})
	try:
		b = CH.build(doctype, name, payload)
	except CH.Invalid as e:
		frappe.throw(str(e), title=_("Change Request"))
	requested = [d for d in b.details if not cint(d.calculated_field)]
	if not requested:
		frappe.throw(CH.NO_CHANGES, title=_("Change Request"))
	action = _txt(fulfilment_action) or None
	if b.fulfilment_required:
		if action not in (b.fulfilment_options or []):
			frappe.throw(FULFILMENT_REQUIRED, title=_("Change Request"))
	else:
		action = None
	keys = {d.conflict_key for d in b.details if d.get("conflict_key")}
	scope = (doctype == SO, {elig.pl} if elig.pl else set())
	msg = _conflict(elig.so, CHANGE, keys, scope, doctype, name)
	if msg:
		frappe.throw(msg, title=_("Change Request"))
	req = _new_request(CHANGE, doctype, name, elig, reason, remarks, client_token)
	req.scope_type = "Order" if doctype == SO else "Fulfilment"
	req.proposed_payload = json.dumps(payload, default=str, sort_keys=True)
	req.fulfilment_action = action
	records = R.records_of_order(elig.so) if doctype == SO else [(elig.so, elig.pl)]
	req.affected_records = json.dumps(records)
	for d in b.details:
		req.append("change_details", {k: d.get(k) for k in (
			"target_doctype", "target_document", "product_category", "sku", "item_row_reference", "field_name",
			"field_label", "change_action", "previous_value", "proposed_value", "calculated_field", "conflict_key",
		)})
	if action:
		req.append("change_details", {
			"target_doctype": SO, "target_document": elig.so, "field_name": "fulfilment_action",
			"field_label": _("Remaining Quantity Handling"), "change_action": "Modify",
			"previous_value": "", "proposed_value": action,
		})
	req.set("linked_documents", _linked_rows(elig.so, b.affected))
	return _finish_new(req)


def _cancel_reach(elig, sc, scope):
	"""(order level, Pick Lists) a cancellation scope reaches, for the conflict rules (spec 3.8)."""
	order_level = scope == C.SCOPE_ORDER
	pls = {d["document_id"] for d in sc.documents if d["document_type"] == PL}
	for d in sc.documents:
		if d["document_type"] == DN:
			p = R.pick_list_of_delivery_note(d["document_id"])
			if p:
				pls.add(p)
	if not order_level and not pls and elig.pl:
		pls.add(elig.pl)
	return order_level, pls


def _open_cancellation_options(doctype, name, elig):
	"""(options, message): the cancellation scopes no unresolved request blocks; when every
	scope is blocked the message says why, at the moment the request type is chosen (spec 3.3
	step 1, 3.8)."""
	options, first = [], None
	for o in C.options(doctype, name):
		try:
			sc = C.build(doctype, name, o.get("key"))
		except C.Invalid:
			options.append(o)
			continue
		msg = _conflict(elig.so, CANCELLATION, set(), _cancel_reach(elig, sc, o.get("key")), doctype, name)
		if msg:
			first = first or msg
		else:
			options.append(o)
	return options, (None if options else first)


@frappe.whitelist()
def get_cancellation_options(doctype, name):
	_assert_read(doctype, name)
	elig = _eligibility(doctype, name, CANCELLATION)
	if not elig.ok:
		return {"ok": False, "message": elig.message, "options": []}
	options, blocked = _open_cancellation_options(doctype, name, elig)
	if blocked:
		return {"ok": False, "message": blocked, "options": []}
	return {"ok": True, "options": options,
		"question": C.DN_SCOPE_QUESTION if doctype == DN and len(options) > 1 else None}


@frappe.whitelist(methods=["POST"])
def submit_cancellation_request(doctype, name, scope, reason=None, remarks=None, client_token=None):
	_assert_read(doctype, name)
	done = _by_token(client_token)
	if done:
		return {"name": done, "request_status": frappe.db.get_value(REQUEST, done, "request_status"), "duplicate": 1}
	_check_reason(reason, remarks)
	so = R.sales_order_of(doctype, name)
	if so:
		_lock_order(so)
	elig = _eligibility(doctype, name, CANCELLATION)
	if not elig.ok:
		frappe.throw(elig.message, title=_("Cancellation Request"))
	try:
		sc = C.build(doctype, name, scope)
	except C.Invalid as e:
		frappe.throw(str(e), title=_("Cancellation Request"))
	order_level, pls = _cancel_reach(elig, sc, scope)
	msg = _conflict(elig.so, CANCELLATION, set(), (order_level, pls), doctype, name)
	if msg:
		frappe.throw(msg, title=_("Cancellation Request"))
	req = _new_request(CANCELLATION, doctype, name, elig, reason, remarks, client_token)
	req.scope_type = "Order" if order_level else "Fulfilment"
	req.cancellation_scope = sc.label
	req.proposed_payload = json.dumps({"scope": scope})
	records = R.records_of_order(elig.so) if order_level else [(elig.so, p) for p in sorted(pls)]
	req.affected_records = json.dumps(records)
	for row in sc.details:
		req.append("cancellation_details", row)
	req.set("linked_documents", _linked_rows(elig.so, [(d["document_type"], d["document_id"]) for d in sc.documents]))
	return _finish_new(req)


# ════════════════════════════════════════════════════════════════════════════
# Accounts decisions (spec 3.5-3.7, 10.9-10.11, 17.7-17.9, 17.12, 17.13)
# ════════════════════════════════════════════════════════════════════════════
def _save(req):
	req.flags.ignore_permissions = True
	req.flags.order_request_system_update = True
	req.save()


def _scope_key(req):
	try:
		return (json.loads(req.proposed_payload or "{}") or {}).get("scope")
	except Exception:
		return None


def _revalidate_cancellation(req):
	"""The approved scope must still hold every dependant document (spec 17.7 Cancellation scope)."""
	ref_status = frappe.db.get_value(req.requested_from, req.reference_document, "docstatus")
	if ref_status is None:
		raise C.Invalid(STALE)
	if cint(ref_status) == 2:
		return  # already cancelled meanwhile: approval only completes the record (spec 7.3)
	key = _scope_key(req)
	sc = C.build(req.requested_from, req.reference_document, key)
	have = {(d.document_type, d.document_id) for d in req.cancellation_details}
	missing = [f"{d['document_type']} {d['document_id']}" for d in sc.documents if (d["document_type"], d["document_id"]) not in have]
	if missing:
		raise C.Invalid(STALE + " (" + _("Not included: {0}").format(", ".join(missing)) + ")")


def _decision_allowed(req):
	"""Accounts User / Accounts Manager decide (spec 2.5), on the requests their channel access
	shows them. Read on the request is enough: the decision itself is written by this module."""
	if not can_decide() or not frappe.has_permission(REQUEST, "read", req):
		frappe.throw(NO_PERMISSION, frappe.PermissionError)


def _approve_one(name):
	"""{'status': processed|failed|already, 'message', 'request_status'}"""
	frappe.db.savepoint("ocr_decide")
	try:
		req = frappe.get_doc(REQUEST, name, for_update=True)
		_decision_allowed(req)
		if req.accounts_decision != DECISION_PENDING or req.request_status != PENDING:
			return {"name": name, "status": "already", "message": ALREADY_PROCESSED, "request_status": req.request_status}
		_lock_order(req.sales_order)
		# revalidate before the decision is recorded: an invalid request stays pending (spec 17.7)
		try:
			if req.request_type == CHANGE:
				if cint(frappe.db.get_value(req.requested_from, req.reference_document, "docstatus")) == 2:
					raise CH.Invalid(STALE)
				CH.revalidate(req)
			else:
				_revalidate_cancellation(req)
		except (CH.Invalid, C.Invalid) as e:
			return {"name": name, "status": "failed", "message": str(e), "request_status": req.request_status}
		req.accounts_decision = DECISION_APPROVED
		req.approved_by = frappe.session.user
		req.approved_at = now_datetime()
		req.request_status = APPROVED
		logs.activity(_("{0} Request approved").format(_(req.request_type)),
			reference=(req.requested_from, req.reference_document), request=req.name, sales_order=req.sales_order,
			pick_list=req.pick_list, fulfilment_reference=req.fulfilment_reference, event_key=f"approved:{req.name}")
		if req.request_type == CHANGE:
			ok, message = _execute_change(req)
			return {"name": name, "status": "processed" if ok else "failed", "message": message,
				"request_status": req.request_status, "approved": 1}
		C.on_approved(req)
		_save(req)
		return {"name": name, "status": "processed", "message": "", "request_status": req.request_status, "approved": 1}
	except frappe.PermissionError:
		frappe.db.rollback(save_point="ocr_decide")
		raise
	except Exception as e:
		frappe.db.rollback(save_point="ocr_decide")
		frappe.log_error(frappe.get_traceback(), f"Order request approval: {name}")
		return {"name": name, "status": "failed", "message": frappe.utils.strip_html(str(e)) or type(e).__name__}


def _execute_change(req, retry=False):
	"""Apply an approved Change Request as one transaction; Execution Failed on any error
	(spec 17.9, 17.12). Returns (ok, message)."""
	frappe.db.savepoint("ocr_apply")
	keep = {f: req.get(f) for f in ("invoice_link_pending", "previous_invoices", "request_status", "changes_applied_at")}
	keep_applied = {d.name: d.applied_value for d in req.change_details}
	req.last_execution_attempt_at = now_datetime()
	req.last_executed_by = frappe.session.user
	try:
		b = CH.revalidate(req)
		affected = list(dict.fromkeys(b.affected))
		before = {a: CH.snapshot(*a) for a in affected if frappe.db.exists(*a)}
		touched = CH.apply(req)
		for a in touched or []:
			if a not in affected:
				affected.append(a)
		requested = set()
		for d in req.change_details:
			if cint(d.calculated_field):
				continue
			requested.add(d.field_name)
			if d.item_row_reference:
				requested.add((d.item_row_reference, d.field_name))
		seq = 0
		for a in affected:
			if a not in before or not frappe.db.exists(*a):
				continue
			for f, label, old, new, kind, cat, sku in CH.diff(before[a], CH.snapshot(*a), requested):
				seq += 1
				logs.change(req, a[0], a[1], f, label, old, new, kind, cat, sku, seq)
		for d in req.change_details:
			if not cint(d.calculated_field):
				d.applied_value = d.proposed_value
		# invoices of the affected records (spec 11.5, 11.9, 16.8)
		records = R.records_of_order(req.sales_order) if req.requested_from == SO else [(req.sales_order, req.pick_list)]
		delinked = []
		for so, pl in records:
			prev = invoices.delink_record(req, so, pl)
			if prev:
				invoices.set_relink_pending(so, pl)
				delinked.append(prev)
		if delinked:
			req.invoice_link_pending = 1
			req.previous_invoices = json.dumps(delinked, default=str)
		afr.mark_revised(req.sales_order, [p for _s, p in records if p] or None)
		req.request_status = APPLIED
		req.changes_applied_at = now_datetime()
		req.execution_failure_reason = None
		req.failed_document = None
		logs.activity(_("Approved changes applied"), reference=(req.requested_from, req.reference_document),
			request=req.name, sales_order=req.sales_order, pick_list=req.pick_list,
			fulfilment_reference=req.fulfilment_reference,
			details=_("Affected documents: {0}").format(", ".join(f"{dt} {n}" for dt, n in affected)),
			performed_by=logs.SYSTEM, event_key=f"applied:{req.name}")
		if retry:
			logs.activity(_("Execution retried"), reference=(req.requested_from, req.reference_document),
				request=req.name, details=_("Result: changes applied"), event_key=f"retry_ok:{req.name}")
		_save(req)
		notify.change_applied(req, affected)
		return True, ""
	except Exception as e:
		frappe.db.rollback(save_point="ocr_apply")
		frappe.clear_messages()
		reason = frappe.utils.strip_html(str(e)) or type(e).__name__
		if not isinstance(e, (CH.Invalid, frappe.ValidationError)):
			frappe.log_error(frappe.get_traceback(), f"Order request execution: {req.name}")
		req.update(keep)
		for d in req.change_details:
			d.applied_value = keep_applied.get(d.name)
		req.accounts_decision = DECISION_APPROVED
		req.approved_by = req.approved_by or frappe.session.user
		req.approved_at = req.approved_at or now_datetime()
		req.request_status = FAILED
		req.execution_failure_reason = reason
		req.failed_document = f"{req.requested_from} {req.reference_document}"
		req.last_execution_attempt_at = now_datetime()
		req.last_executed_by = frappe.session.user
		_save(req)
		stamp = req.last_execution_attempt_at.strftime("%Y%m%d%H%M%S%f") if hasattr(req.last_execution_attempt_at, "strftime") else ""
		logs.activity(_("Execution failed"), reference=(req.requested_from, req.reference_document), request=req.name,
			sales_order=req.sales_order, pick_list=req.pick_list, details=reason, performed_by=logs.SYSTEM,
			event_key=f"failed:{req.name}:{stamp}")
		if retry:
			logs.activity(_("Execution retried"), reference=(req.requested_from, req.reference_document),
				request=req.name, details=_("Result: failed"), event_key=f"retry_fail:{req.name}:{stamp}")
		else:
			notify.change_approved(req)
		notify.change_failed(req)
		return False, APPROVED_NOT_EXECUTED + " " + reason


def _reject_one(name, reason):
	frappe.db.savepoint("ocr_decide")
	try:
		req = frappe.get_doc(REQUEST, name, for_update=True)
		_decision_allowed(req)
		if req.accounts_decision != DECISION_PENDING or req.request_status != PENDING:
			return {"name": name, "status": "already", "message": ALREADY_PROCESSED, "request_status": req.request_status}
		req.accounts_decision = DECISION_REJECTED
		req.request_status = REJECTED
		req.rejected_by = frappe.session.user
		req.rejected_at = now_datetime()
		req.rejection_reason = reason
		_save(req)
		logs.activity(_("{0} Request rejected").format(_(req.request_type)),
			reference=(req.requested_from, req.reference_document), request=req.name, sales_order=req.sales_order,
			pick_list=req.pick_list, fulfilment_reference=req.fulfilment_reference,
			details=_("Rejection Reason: {0}").format(reason), event_key=f"rejected:{req.name}")
		notify.rejected(req)
		return {"name": name, "status": "processed", "message": "", "request_status": req.request_status}
	except frappe.PermissionError:
		frappe.db.rollback(save_point="ocr_decide")
		raise
	except Exception as e:
		frappe.db.rollback(save_point="ocr_decide")
		frappe.log_error(frappe.get_traceback(), f"Order request rejection: {name}")
		return {"name": name, "status": "failed", "message": frappe.utils.strip_html(str(e)) or type(e).__name__}


def _summary(results, names, seen):
	sos = set(frappe.get_all(REQUEST, filters={"name": ("in", names)}, pluck="sales_order")) if names else set()
	out = {
		"selected": len(names),
		"affected_sales_orders": len(sos),
		"processed": sum(1 for r in results if r["status"] == "processed"),
		"failed": sum(1 for r in results if r["status"] == "failed"),
		"already": sum(1 for r in results if r["status"] == "already"),
		"results": results,
		"new_requests": [],
		"message": "",
	}
	if seen is not None and sos:
		seen = set(_names(seen)) | set(names)
		fresh = frappe.get_all(REQUEST, filters={"sales_order": ("in", list(sos)), "request_status": PENDING,
			"name": ("not in", list(seen))}, pluck="name")
		if fresh:
			out["new_requests"] = fresh
			out["message"] = NEW_REQUEST_RECEIVED
	return out


@frappe.whitelist(methods=["POST"])
def approve_requests(names, seen=None):
	"""Approve one or more requests, each processed on its own (spec 10.9, 10.10.1, 10.10.3)."""
	assert_can_decide()
	names = _names(names)
	if not names:
		frappe.throw(_("Select at least one request."))
	results = [_approve_one(n) for n in names]
	return _summary(results, names, seen)


@frappe.whitelist(methods=["POST"])
def reject_requests(names, reason=None, seen=None):
	"""Reject with one mandatory reason recorded on each request (spec 3.7, 10.10.2)."""
	assert_can_decide()
	names = _names(names)
	reason = _txt(reason)
	if not reason:
		frappe.throw(REJECTION_REASON_REQUIRED)
	if not names:
		frappe.throw(_("Select at least one request."))
	results = [_reject_one(n, reason) for n in names]
	return _summary(results, names, seen)


@frappe.whitelist(methods=["POST"])
def retry_request(name, doctype=None, document=None):
	"""Retry an approved request whose execution failed (spec 17.13). A change is reapplied after
	revalidation; a cancellation continues from its failed document."""
	req = frappe.get_doc(REQUEST, name, for_update=True)
	if req.request_status != FAILED or req.accounts_decision != DECISION_APPROVED:
		frappe.throw(_("Only an approved request whose execution failed can be retried."))
	if req.request_type == CHANGE:
		if not (can_decide() or can_raise(req.requested_from, req.sales_order)):
			frappe.throw(NO_PERMISSION, frappe.PermissionError)
		_lock_order(req.sales_order)
		ok, message = _execute_change(req, retry=True)
		return {"ok": ok, "message": message, "request_status": req.request_status}
	row = None
	if doctype and document:
		row = next((d for d in req.cancellation_details if d.document_type == doctype and d.document_id == document), None)
	row = row or next((d for d in req.cancellation_details if d.execution_status == "Failed"), None)
	if not row:
		frappe.throw(_("No failed cancellation step was found on this request."))
	return C.execute(req.name, row.document_type, row.document_id)


# ════════════════════════════════════════════════════════════════════════════
# Accounts View (spec 10.2-10.8, 10.12-10.14)
# ════════════════════════════════════════════════════════════════════════════
CARD_FILTER = {
	"pending": "r.request_status = 'Pending Accounts Approval'",
	"approved": "r.accounts_decision = 'Approved'",
	"rejected": "r.accounts_decision = 'Rejected'",
}


def _view_where(filters):
	from alpinos.channel_access import resolve_access
	from alpinos.company_scope.helpers import company_sql

	f = frappe._dict(frappe.parse_json(filters) if isinstance(filters, str) else (filters or {}))
	cond = ["1 = 1"]
	params = {}
	dfrom = f.get("dispatch_from") or f.get("from")
	dto = f.get("dispatch_to") or f.get("to")
	if dfrom or dto or not f.get("all_dates"):
		params["dfrom"] = getdate(dfrom or today())
		params["dto"] = getdate(dto or dfrom or today())
		cond.append("DATE(COALESCE(pl.custom_dispatch_date, so.custom_dispatch_date)) BETWEEN %(dfrom)s AND %(dto)s")
	ch = (f.get("channel") or "").strip()
	if ch:
		params["channel"] = channel_label(ch)
		cond.append("r.channel = %(channel)s")
	allowed = resolve_access()["channels"]
	if allowed is not None:
		labels = sorted({channel_label(c) for c in allowed})
		params["allowed"] = tuple(labels) or ("__none__",)
		cond.append("r.channel IN %(allowed)s")
	for key, col in (("customer_type", "r.customer_type"), ("customer", "r.customer"), ("request_type", "r.request_type"),
			("request_source", "r.requested_from"), ("requested_by", "r.requested_by")):
		v = (f.get(key) or "").strip()
		if v and v != "All":
			params[key] = v
			cond.append(f"{col} = %({key})s")
	for key, col in (("request_id", "r.name"), ("sales_order", "r.sales_order")):
		v = (f.get(key) or "").strip()
		if v:
			params[key] = f"%{v}%"
			cond.append(f"{col} LIKE %({key})s")
	where = " AND ".join(cond) + company_sql("Sales Order", "so")
	return where, params


_VIEW_FROM = (
	"FROM `tabOrder Change and Cancellation Request` r "
	"INNER JOIN `tabSales Order` so ON so.name = r.sales_order "
	"LEFT JOIN `tabPick List` pl ON pl.name = r.pick_list"
)


def _counts(where, params):
	out = {}
	for card, sql in CARD_FILTER.items():
		row = frappe.db.sql(
			f"SELECT COUNT(*) AS n, COUNT(DISTINCT r.sales_order) AS sos {_VIEW_FROM} WHERE {where} AND {sql}",
			params, as_dict=True,
		)[0]
		out[card] = {"requests": cint(row.n), "sales_orders": cint(row.sos)}
	return out


@frappe.whitelist()
def get_request_counts(filters=None):
	"""The fourth card on the Accounts View (spec 10.2)."""
	assert_can_decide()
	where, params = _view_where(filters)
	return _counts(where, params)


@frappe.whitelist()
def get_request_view(filters=None, card="pending"):
	"""Rows grouped per fulfilment record (spec 10.6, 10.7) and the three card counts."""
	assert_can_decide()
	card = card if card in CARD_FILTER else "pending"
	where, params = _view_where(filters)
	reqs = frappe.db.sql(
		f"""
		SELECT r.name, r.request_type, r.request_status, r.accounts_decision, r.requested_from, r.reference_document,
			r.sales_order, r.pick_list, r.delivery_note, r.customer, r.customer_name, r.customer_type, r.channel,
			r.requested_by, r.requested_at, r.reason, r.remarks, r.fulfilment_action, r.cancellation_scope,
			r.approved_by, r.approved_at, r.rejected_by, r.rejected_at, r.rejection_reason,
			r.changes_applied_at, r.cancellation_completed_at, r.execution_failure_reason, r.failed_document,
			r.scope_type, DATE(COALESCE(pl.custom_dispatch_date, so.custom_dispatch_date)) AS effective_dispatch_date
		{_VIEW_FROM}
		WHERE {where} AND {CARD_FILTER[card]}
		ORDER BY effective_dispatch_date DESC, r.sales_order, r.requested_at
		LIMIT 2000
		""",
		params, as_dict=True,
	)
	groups = {}
	order_pls = {}
	for r in reqs:
		key = (r.sales_order, r.pick_list or "")
		groups.setdefault(key, []).append(r)
		if r.pick_list:
			order_pls.setdefault(r.sales_order, set()).add(r.pick_list)
	# an order-level request joins the record row when the order has just one active Pick List
	for (so, pl), items in list(groups.items()):
		if pl:
			continue
		active = [p.name for p in R.pick_lists(so)]
		if len(active) == 1:
			target = (so, active[0])
			groups.setdefault(target, [])
			groups[target] = items + groups[target]
			del groups[(so, pl)]
	rows = []
	numbers_cache = {}
	names = {}
	for (so, pl), items in groups.items():
		if so not in numbers_cache:
			numbers_cache[so] = R.part_numbers(so)
		first = items[0]
		dns = R.delivery_notes_of_pick_list(pl) if pl else []
		inv_no, inv_pdf, _f = invoices.record_invoice(so, pl or None)
		for i in items:
			for u in (i.requested_by, i.approved_by, i.rejected_by):
				if u and u not in names:
					names[u] = _user_name(u)
		rows.append({
			"sales_order": so,
			"sales_order_display": R.reference(so, pl or None, numbers_cache[so]),
			"pick_list": pl or None,
			"delivery_notes": dns or ([first.delivery_note] if first.delivery_note else []),
			"customer": first.customer, "customer_name": first.customer_name, "customer_type": first.customer_type,
			"channel": first.channel,
			"dispatch_date": max((i.effective_dispatch_date for i in items if i.effective_dispatch_date), default=None),
			"invoice_no": inv_no, "invoice_linked": bool(inv_no and inv_pdf),
			"types": sorted({i.request_type for i in items}),
			"requests": [{
				"name": i.name, "request_type": i.request_type, "request_status": i.request_status,
				"requested_from": i.requested_from, "reference_document": i.reference_document,
				"requested_by": i.requested_by, "requested_by_name": names.get(i.requested_by),
				"requested_at": i.requested_at, "reason": i.reason, "remarks": i.remarks,
				"approved_by": names.get(i.approved_by), "approved_at": i.approved_at,
				"rejected_by": names.get(i.rejected_by), "rejected_at": i.rejected_at, "rejection_reason": i.rejection_reason,
				"applied_at": i.changes_applied_at or i.cancellation_completed_at,
				"execution_failure_reason": i.execution_failure_reason, "fulfilment_action": i.fulfilment_action,
				"cancellation_scope": i.cancellation_scope,
			} for i in items],
		})
	return {"card": card, "counts": _counts(where, params), "rows": rows}


@frappe.whitelist()
def get_request_details(names):
	"""The Request Details modal (spec 10.8): every request of the row with its changes or scope."""
	assert_can_decide()
	out = []
	for n in _names(names):
		if not frappe.db.exists(REQUEST, n):
			continue
		s = _request_summary(n)
		req = frappe.get_doc(REQUEST, n)
		s["created_by"] = _user_name(req.created_by)
		if req.request_type == CANCELLATION:
			included = {(d.document_type, d.document_id) for d in req.cancellation_details}
			docs = [(SO, req.sales_order)]
			for p in R.pick_lists(req.sales_order, include_cancelled=True):
				docs += [(DN, d) for d in R.delivery_notes_of_pick_list(p.name, include_cancelled=True)]
				docs.append((PL, p.name))
			for dt, dn in included:
				if (dt, dn) not in docs:
					docs.append((dt, dn))
			order = {SO: 0, PL: 1, DN: 2}
			docs = sorted(dict.fromkeys(docs), key=lambda x: (order[x[0]], x[1]))
			s["scope_table"] = [{"document_type": dt, "document_id": dn, "current_status": R.workflow_status(dt, dn),
				"included": (dt, dn) in included} for dt, dn in docs]
		out.append(s)
	return out


@frappe.whitelist()
def get_pending_count_for(sales_orders):
	"""Pending request names per order, to refresh an open modal (spec 10.11)."""
	assert_can_decide()
	sos = _names(sales_orders)
	if not sos:
		return {}
	out = {}
	for r in frappe.get_all(REQUEST, filters={"sales_order": ("in", sos), "request_status": PENDING},
			fields=["name", "sales_order"]):
		out.setdefault(r.sales_order, []).append(r.name)
	return out


# ════════════════════════════════════════════════════════════════════════════
# cancellation execution entry for the pages
# ════════════════════════════════════════════════════════════════════════════
@frappe.whitelist(methods=["POST"])
def execute_cancellation(doctype, name, request=None):
	"""The department's Cancel action on a document of an approved scope (spec 7.4, 7.5)."""
	_assert_read(doctype, name)
	req_name = request or (C.covering(doctype, name) or frappe._dict()).get("name")
	if not req_name:
		frappe.throw(_("This document is not covered by an approved Cancellation Request."))
	return C.execute(req_name, doctype, name)
