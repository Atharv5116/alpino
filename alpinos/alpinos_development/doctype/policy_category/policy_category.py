# Copyright (c) 2026, Alpino and contributors
# For license information, please see license.txt

"""Policy Category master (Employee Policy Management 3).

Names are unique (the name is the category, PM-005); renaming carries to every linked policy
(allow_rename updates the links); a category linked to a policy cannot be deleted (Frappe's
link check, PM-008); deactivating it only hides it from new policies (PM-006, PM-007).
"""

from frappe.model.document import Document


class PolicyCategory(Document):
	def validate(self):
		self.policy_category_name = " ".join((self.policy_category_name or "").split())
