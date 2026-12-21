# Copyright (c) 2026, Alpino and contributors
# For license information, please see license.txt

"""Employee-wise policy acknowledgement record: system-controlled (PM-033).

One per employee and policy version (PM-023, enforced by a unique index as well)."""

import frappe
from frappe import _
from frappe.model.document import Document


class PolicyAcknowledgement(Document):
	def validate(self):
		if not self.flags.policy_engine:
			frappe.throw(_("Policy acknowledgement records are maintained by the system and cannot be edited."))

	def on_trash(self):
		if frappe.session.user != "Administrator" and not frappe.flags.in_test:
			frappe.throw(_("Policy acknowledgement records are kept for audit and cannot be deleted."))


def on_doctype_update():
	frappe.db.add_unique("Policy Acknowledgement", ["employee", "policy_version"],
	                     constraint_name="unique_employee_policy_version")
	frappe.db.add_index("Policy Acknowledgement", ["employee", "is_current"])
