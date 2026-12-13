# Copyright (c) 2026, Alpinos and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class OrderChangeandCancellationRequest(Document):
	"""One Change or Cancellation Request (spec Section 13).

	Written once, when the request is sent for Accounts approval. After that its request
	information is read-only: decisions, statuses and execution details are written by
	alpinos.order_requests (db_set / set_value), never by a user editing the record.
	"""

	def validate(self):
		if not self.is_new() and not self.flags.get("order_request_system_update"):
			frappe.throw(
				_("A request cannot be edited after it is sent for Accounts approval. Kindly raise a fresh request."),
				frappe.PermissionError,
			)

	def on_trash(self):
		if frappe.session.user != "Administrator":
			frappe.throw(_("A request cannot be deleted."), frappe.PermissionError)
