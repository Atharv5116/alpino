# Copyright (c) 2026, Alpino and contributors
# For license information, please see license.txt

"""Policy Settings: the one-time initial rollout (section 9)."""

import frappe
from frappe.model.document import Document

FIELDS = ("initial_rollout_completed", "rollout_completed_on", "rollout_completed_by", "rollout_summary")


class PolicySettings(Document):
	def validate(self):
		if self.flags.policy_engine:
			return
		before = self.get_doc_before_save()
		for field in FIELDS:
			self.set(field, before.get(field) if before else None)
