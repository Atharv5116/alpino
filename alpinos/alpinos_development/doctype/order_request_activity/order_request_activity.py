# Copyright (c) 2026, Alpinos and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class OrderRequestActivity(Document):
	"""A log entry of the Change and Cancellation Requests (spec Section 14): written by the
	system from an actual action, never edited, deleted only by Administrator."""

	def validate(self):
		if not self.is_new():
			frappe.throw(_("A log entry cannot be changed."), frappe.PermissionError)

	def on_trash(self):
		if frappe.session.user != "Administrator":
			frappe.throw(_("A log entry cannot be deleted."), frappe.PermissionError)
