"""Who may see a Change & Cancellation Request (spec Section 2, 13.9).

A request is read through its Sales Order: the order's channel rule decides, so an E-Commerce
user sees E-Com requests and an Offline user Offline ones. Writing is never granted here: the
request is changed only by alpinos.order_requests itself.
"""

import frappe

from alpinos.permission_compat import NO_OBJECTION


def request_query_conditions(user):
	from alpinos.channel_access import allowed_channel_values

	values = allowed_channel_values(user)
	if values is None:
		return ""
	quoted = ", ".join(frappe.db.escape(v) for v in values) or "''"
	return (
		"`tabOrder Change and Cancellation Request`.sales_order IN (SELECT so.name FROM `tabSales Order` so "
		f"WHERE IFNULL(so.custom_channel, '') IN ({quoted}))"
	)


def request_has_permission(doc, user=None, permission_type=None):
	if not doc.get("creation") or not doc.get("sales_order"):
		return NO_OBJECTION
	from alpinos.channel_access import channel_allowed

	channel = frappe.db.get_value("Sales Order", doc.sales_order, "custom_channel")
	return NO_OBJECTION if channel_allowed(channel, user) else False
