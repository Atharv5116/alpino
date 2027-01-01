"""Raven notifications through the dedicated "Order Request Bot" (spec Section 15).

Messages are sent only after the action is committed (spec 15.8), once per user per event
(spec 15.3), and a delivery failure is logged for technical review without touching the business
action (spec 15.9). Links are absolute, built from this site's own URL, so UAT links open UAT and
Production links open Production (spec 15.7).
"""

import frappe
from frappe.utils import escape_html, get_url

from alpinos.order_requests.common import (
	ACCOUNTS_ROLES, CANCELLATION, DN, PL, REQUEST, SO, WAREHOUSE_ROLES, doc_route, sales_side_roles,
)

BOT = "Order Request Bot"


def setup():
	if not frappe.db.exists("DocType", "Raven Bot") or frappe.db.exists("Raven Bot", BOT):
		return
	try:
		frappe.get_doc(
			{
				"doctype": "Raven Bot",
				"bot_name": BOT,
				"description": "Change and Cancellation Requests on Sales Orders, Pick Lists and Delivery Notes.",
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), "Order Request Bot setup")


def _bot():
	if not frappe.db.exists("DocType", "Raven Bot"):
		return None
	if not frappe.db.exists("Raven Bot", BOT):
		setup()
	try:
		return frappe.get_doc("Raven Bot", BOT) if frappe.db.exists("Raven Bot", BOT) else None
	except Exception:
		return None


def role_users(roles):
	if not roles:
		return []
	return frappe.db.sql_list(
		"""
		SELECT DISTINCT hr.parent FROM `tabHas Role` hr
		JOIN `tabUser` u ON u.name = hr.parent
		WHERE hr.role IN %(roles)s AND hr.parenttype = 'User' AND u.enabled = 1
			AND u.name NOT IN ('Administrator', 'Guest')
		""",
		{"roles": tuple(roles)},
	)


def _url(path):
	return get_url(path)


def _link(path, label):
	return f'<a href="{_url(path)}" target="_blank">{escape_html(label)}</a>'


def _req_path(name):
	return f"/app/order-change-and-cancellation-request/{frappe.utils.quote(name)}"


def _line(label, value):
	return f"<b>{escape_html(label)}:</b> {escape_html(str(value))}" if value not in (None, "") else ""


def _list(title, items):
	if not items:
		return ""
	return f"<b>{escape_html(title)}:</b><br>" + "<br>".join(f"- {escape_html(i)}" for i in items)


def _compose(title, intro, lines, closing, link_path, link_label):
	parts = [f"<p><b>{escape_html(title)}</b></p>", f"<p>{escape_html(intro)}</p>"]
	body = "<br>".join(l for l in lines if l)
	if body:
		parts.append(f"<p>{body}</p>")
	if closing:
		parts.append(f"<p>{escape_html(closing)}</p>")
	parts.append(f"<p>{_link(link_path, link_label)}</p>")
	return "".join(parts)


def queue(users, html, req=None, event=""):
	"""Send after commit, once per user per event."""
	users = [u for u in dict.fromkeys(users or []) if u and u not in ("Administrator", "Guest")]
	if not users:
		return
	sent = frappe.flags.setdefault("order_request_notified", set())
	todo = []
	for u in users:
		key = (event, req.name if req else "", u)
		if key in sent:
			continue
		sent.add(key)
		todo.append(u)
	if not todo:
		return
	# tests read what would have been sent
	frappe.flags.setdefault("order_request_outbox", []).append(
		{"event": event, "request": req.name if req else None, "users": list(todo), "html": html}
	)
	req_name = req.name if req else None

	def _fail(u, reason):
		frappe.log_error(
			title="Order Request Bot: notification not delivered",
			message=f"Request: {req_name}\nRecipient: {u}\nAt: {frappe.utils.now()}\nReason: {reason}\n\n{frappe.get_traceback()}",
		)

	def _send():
		# Runs just before the transaction commits, so the messages are saved with the
		# request (and dropped with it when the action rolls back). The bot opens its own DM
		# channel, whoever acted; a failed delivery is logged, never shown to the person acting
		# and never stops the action (spec 15.8, 15.9).
		flags = frappe.flags
		keep = (flags.ignore_permissions, flags.mute_messages)
		flags.ignore_permissions, flags.mute_messages = True, True
		try:
			bot = _bot()
			for u in todo:
				if not bot:
					_fail(u, "Raven or the Order Request Bot is not available")
					continue
				if not frappe.db.exists("Raven User", {"user": u}):
					_fail(u, f"{u} is not a Raven User")
					continue
				frappe.db.savepoint("ocr_notify")
				try:
					_open_dm_channel(bot, u)
					bot.send_direct_message(u, text=html, link_doctype=REQUEST if req_name else None, link_document=req_name)
				except Exception as e:
					frappe.db.rollback(save_point="ocr_notify")
					_fail(u, e)
		except Exception as e:
			_fail(",".join(todo), e)
		finally:
			flags.ignore_permissions, flags.mute_messages = keep

	if frappe.flags.get("order_request_send_now"):
		_send()
	else:
		frappe.db.before_commit.add(_send)


def _open_dm_channel(bot, user):
	"""Open the bot's DM channel with `user` when there is none yet. Raven's own
	create_direct_message_channel inserts it as the person acting, who often has no Raven
	Channel rights; the bot's message itself is already inserted with ignore_permissions."""
	if bot.get_dm_channel_id(user):
		return
	from raven.utils import get_raven_user

	other = get_raven_user(user)
	pair = (bot.raven_user, other) if bot.raven_user > other else (other, bot.raven_user)
	channel = frappe.get_doc({"doctype": "Raven Channel", "channel_name": " _ ".join(pair), "is_direct_message": 1})
	channel.flags.is_created_by_bot = True
	channel.insert(ignore_permissions=True)


def _requester(req):
	return [req.requested_by] if req.requested_by else []


def _accounts():
	return role_users(ACCOUNTS_ROLES)


def _warehouse():
	return role_users(WAREHOUSE_ROLES)


def _sales(req):
	return role_users(sales_side_roles(req.sales_order))


def _scope_lines(req):
	return [f"{d.document_type}: {d.document_id}" for d in (req.get("cancellation_details") or [])]


def _scope_label(req):
	return req.cancellation_scope or ", ".join(_scope_lines(req))


# ── events (spec 15.3 + templates 15.5) ─────────────────────────────────────
def new_request(req):
	if req.request_type == CANCELLATION:
		html = _compose(
			"❌ New Cancellation Request",
			"A new Cancellation Request has been submitted and requires Accounts approval.",
			[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Pick List", req.pick_list),
				_line("Delivery Note", req.delivery_note), _line("Customer", req.customer_name or req.customer),
				_line("Requested From", req.requested_from), _line("Requested By", _name(req.requested_by)),
				_line("Cancellation Scope", _scope_label(req)), _line("Reason", req.reason), _line("Remarks", req.remarks)],
			"Kindly review the cancellation scope and approve or reject the request.",
			_req_path(req.name), "View Cancellation Request",
		)
	else:
		html = _compose(
			"📝 New Change Request",
			"A new Change Request has been submitted and requires Accounts approval.",
			[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Pick List", req.pick_list),
				_line("Delivery Note", req.delivery_note), _line("Customer", req.customer_name or req.customer),
				_line("Requested From", req.requested_from), _line("Requested By", _name(req.requested_by)),
				_line("Reason", req.reason), _line("Remarks", req.remarks)],
			"Kindly review the requested changes and approve or reject the request.",
			_req_path(req.name), "View Change Request",
		)
	queue(_accounts(), html, req, "new")


def change_applied(req, affected):
	"""Approval and successful application together: one combined message (spec 15.5.4)."""
	html = _compose(
		"✅ Approved Changes Applied",
		"Your Change Request has been approved by Accounts and the approved changes have been successfully applied to the applicable documents.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order),
			_line("Originating Document", req.reference_document), _line("Approved By", _name(req.approved_by)),
			_list("Affected Documents", [n for _dt, n in affected])],
		"Kindly review the updated document information before proceeding.",
		doc_route(req.requested_from, req.reference_document), "View Updated Document",
	)
	queue(_requester(req), html, req, "applied")
	# other departments whose documents were changed (spec 15.6)
	origin = req.requested_from
	for dt, name in affected:
		if dt == origin and name == req.reference_document:
			continue
		if dt == SO and origin in (PL, DN):
			users = _sales(req)
		elif dt in (PL, DN):
			users = _warehouse()
		else:
			continue
		fields = sorted({d.field_label for d in (req.get("change_details") or []) if d.field_label and not d.calculated_field})
		info = _compose(
			"ℹ️ Order Information Updated",
			"An approved Change Request has updated information in your linked document.",
			[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Affected Document", name),
				_line("Updated Information", ", ".join(fields))],
			"Kindly review the updated information before proceeding.",
			doc_route(dt, name), f"View {dt}",
		)
		queue([u for u in users if u != req.requested_by], info, req, f"linked:{dt}:{name}")


def rejected(req):
	is_cancel = req.request_type == CANCELLATION
	html = _compose(
		"❌ Cancellation Request Rejected" if is_cancel else "❌ Change Request Rejected",
		f"Your {'Cancellation' if is_cancel else 'Change'} Request has been rejected by Accounts.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Requested From", req.requested_from),
			_line("Rejected By", _name(req.rejected_by)), _line("Rejection Reason", req.rejection_reason)],
		"The requested cancellation will not be processed." if is_cancel
		else "No requested changes have been applied. Kindly review the rejection reason before raising another request.",
		doc_route(req.requested_from, req.reference_document), "View Request",
	)
	queue(_requester(req), html, req, "rejected")


def cancellation_approved_warehouse(req):
	docs = [f"{d.document_type}: {d.document_id}" for d in req.cancellation_details if d.document_type in (PL, DN)]
	html = _compose(
		"✅ Cancellation Approved – Warehouse Action Required",
		"Accounts has approved the Cancellation Request. The applicable documents are now eligible for cancellation.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Approved By", _name(req.approved_by)),
			_list("Documents Approved for Cancellation", docs)],
		"Kindly proceed with the applicable cancellation action.",
		"/app/pick_list_list?pending_cancellation=1", "View Pending Cancellation",
	)
	queue(_requester(req) + _warehouse(), html, req, "cancel_wh")


def sales_order_cancellation_due(req, after_warehouse=False):
	"""The order may now be cancelled by Sales / E-Commerce (spec 15.5.8)."""
	html = _compose(
		"✅ Sales Order Cancellation Approved",
		"Accounts has approved the Sales Order cancellation, and all required Warehouse cancellation actions have been completed."
		if after_warehouse else "Accounts has approved the Sales Order cancellation.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Customer", req.customer_name or req.customer)],
		"You can now proceed with the cancellation of this Sales Order.",
		doc_route(SO, req.sales_order), "View Sales Order",
	)
	users = _sales(req)
	if after_warehouse:
		creator = frappe.db.get_value(SO, req.sales_order, "owner")
		users = ([creator] if creator else []) + users
	else:
		users = _requester(req) + users
	queue(users, html, req, "so_due")


def warehouse_done_order_active(req, cancelled):
	html = _compose(
		"ℹ️ Linked Document Cancellation Completed",
		"The applicable Warehouse documents against the following Sales Order have been cancelled.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order),
			_list("Cancelled Documents", [f"{dt}: {n}" for dt, n in cancelled])],
		"The Sales Order remains active. Kindly review the Sales Order and proceed with the applicable next action.",
		doc_route(SO, req.sales_order), "View Sales Order",
	)
	creator = frappe.db.get_value(SO, req.sales_order, "owner")
	queue(([creator] if creator else []) + _sales(req), html, req, "wh_done")


def cancellation_completed(req):
	docs = [f"{d.document_type}: {d.document_id}" for d in req.cancellation_details if d.execution_status == "Completed"]
	html = _compose(
		"✅ Cancellation Completed",
		"All documents included in the approved Cancellation Request have been successfully cancelled.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _list("Cancelled Documents", docs)],
		"No further cancellation action is required for this request.",
		_req_path(req.name), "View Request",
	)
	queue(_requester(req) + _accounts(), html, req, "cancel_done")


def change_approved(req):
	"""Approval on its own (spec 15.5.3): sent when the approved change could not be applied
	at once, so the requester knows Accounts approved it."""
	html = _compose(
		"✅ Change Request Approved",
		"Your Change Request has been approved by Accounts.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Requested From", req.requested_from),
			_line("Approved By", _name(req.approved_by))],
		"The approved changes will be applied according to the applicable request workflow.",
		_req_path(req.name), "View Request",
	)
	queue(_requester(req), html, req, "approved")


def change_failed(req):
	html = _compose(
		"⚠️ Approved Change Could Not Be Applied",
		"Accounts has approved the Change Request, but the requested changes could not be successfully applied.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order),
			_line("Affected Document", req.failed_document or req.reference_document),
			_line("Failure Reason", req.execution_failure_reason)],
		"Kindly review the failure details and resolve the issue before retrying.",
		_req_path(req.name), "View Request",
	)
	queue(_requester(req) + _accounts(), html, req, f"failed:{req.last_execution_attempt_at}")


def cancellation_failed(req, doctype, name):
	html = _compose(
		"⚠️ Cancellation Execution Failed",
		"An approved cancellation could not be successfully executed.",
		[_line("Request ID", req.name), _line("Sales Order", req.sales_order), _line("Affected Document", name),
			_line("Failure Reason", req.execution_failure_reason)],
		"Kindly resolve the issue and retry the cancellation.",
		doc_route(doctype, name), "View Cancellation Request",
	)
	responsible = _warehouse() if doctype in (PL, DN) else _sales(req)
	queue(responsible + _accounts(), html, req, f"cancel_failed:{name}:{req.last_execution_attempt_at}")


def _name(user):
	if not user:
		return ""
	return frappe.db.get_value("User", user, "full_name") or user
