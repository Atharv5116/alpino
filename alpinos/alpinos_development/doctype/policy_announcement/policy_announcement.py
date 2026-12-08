# Copyright (c) 2026, Alpino and contributors
# For license information, please see license.txt

"""Announcement history of a policy version (5.6): written by the system only."""

import frappe
from frappe import _
from frappe.model.document import Document


class PolicyAnnouncement(Document):
	def validate(self):
		if not self.flags.policy_engine:
			frappe.throw(_("Policy announcements are sent by the system and cannot be edited."))

	def on_trash(self):
		if frappe.session.user != "Administrator" and not frappe.flags.in_test:
			frappe.throw(_("Policy announcement history is kept for audit and cannot be deleted."))
