# Copyright (c) 2026, Alpino and contributors
# For license information, please see license.txt

"""A published version of a Company Policy: written by the system only (14.2)."""

import frappe
from frappe import _
from frappe.model.document import Document


class CompanyPolicyVersion(Document):
	def validate(self):
		if not self.flags.policy_engine:
			frappe.throw(_("Policy versions are created by publishing a policy and cannot be edited."))

	def on_trash(self):
		if frappe.session.user != "Administrator" and not frappe.flags.in_test:
			frappe.throw(_("Policy versions are kept for audit and cannot be deleted."))
