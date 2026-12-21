# Copyright (c) 2026, Alpino and contributors
# For license information, please see license.txt

"""Company Policy: HR's policy record (Employee Policy Management 4).

A draft is edited freely. Publishing (alpinos.policy_management.api.publish) creates version
1.0; after that the content and attachments are locked until HR clicks Update Policy, and the
next publish makes 2.0, 3.0 ... (14.1). Visibility, assignment criteria, the Mandatory flag and
the effective date are administrative: saved straight away, no new version, and applied to
the employees at once (engine.apply_changes). Status, version and announcement fields are the
system's.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from alpinos.policy_management import engine

SYSTEM_FIELDS = (
	"status", "policy_version", "published_on", "published_by", "current_version", "latest_version",
	"version_count", "update_in_progress", "scheduled_email_date", "announcement_status",
	"announcement_sent_on", "announcement_sent_by", "total_recipients", "successful_emails", "failed_emails",
)
DEFAULTS = {"status": "Draft", "announcement_status": "Not Scheduled", "update_in_progress": 0, "version_count": 0}
CONTENT_FIELDS = ("description",)


def _attachment_urls(doc):
	return [r.attachment for r in (doc.get("attachments") or [])]


class CompanyPolicy(Document):
	def validate(self):
		before = self.get_doc_before_save()
		if not self.flags.policy_engine:
			self._keep_system_fields(before)
			self._check_locked(before)
		self._check_category(before)
		self._clean_criteria()
		self._attachments()
		self.total_applicable_employees = len(engine.applicable_employees(self.company, engine.criteria_of(self)))

	def on_update(self):
		if self.flags.policy_engine:
			return
		engine.apply_changes(self, self.get_doc_before_save())

	def on_trash(self):
		if self.status != "Draft" and not frappe.flags.in_test:
			frappe.throw(_("Only a draft policy can be deleted. Deactivate a published policy instead."))

	# ---------------------------------------------------------------------------------
	def _keep_system_fields(self, before):
		for field in SYSTEM_FIELDS:
			if before:
				self.set(field, before.get(field))
			else:
				self.set(field, DEFAULTS.get(field))

	def _check_locked(self, before):
		if not before:
			return
		if before.status == "Inactive":
			frappe.throw(_("An inactive policy cannot be changed."), title=_("Policy Inactive"))
		if before.status != "Published":
			return
		if self.company != before.company:
			frappe.throw(_("The company of a published policy cannot be changed."))
		if cint(before.update_in_progress):
			return
		content_changed = any((self.get(f) or "") != (before.get(f) or "") for f in CONTENT_FIELDS)
		if content_changed or _attachment_urls(self) != _attachment_urls(before):
			frappe.throw(
				_("The content and attachments of a published policy are locked. Click Update Policy to prepare "
				  "a new version."),
				title=_("Policy Published"),
			)

	def _check_category(self, before):
		if not self.policy_category:
			return
		if before and before.policy_category == self.policy_category:
			return
		if not cint(frappe.db.get_value("Policy Category", self.policy_category, "is_active")):
			frappe.throw(_("Policy Category {0} is inactive and cannot be selected.").format(frappe.bold(self.policy_category)))

	def _clean_criteria(self):
		if self.applicable_to != engine.CRITERIA:
			# PM-061: All Employees disregards any earlier selection.
			for table, _field, _label in engine.CRITERIA_FIELDS:
				self.set(table, [])
			return
		if not any(engine.criteria_of(self)[field] for _t, field, _l in engine.CRITERIA_FIELDS):
			frappe.throw(_("Select at least one Department, Designation or Employment Type."), title=_("Assignment Criteria"))

	def _attachments(self):
		for row in self.attachments:
			if not row.attachment:
				continue
			f = frappe.db.get_value("File", {"file_url": row.attachment}, ["name", "file_name", "is_private"], as_dict=True)
			if not f:
				continue
			if not cint(f.is_private):
				# Policy documents follow the policy's permissions, never a public URL (PM-011). A
				# private copy is made rather than moving the uploaded file: Frappe shares one file
				# on disk between identical uploads, so moving it would break the other records.
				copy = engine.private_copy(f.name, row.file_name or f.file_name, self.doctype, self.name)
				row.attachment = copy.file_url
			row.file_name = row.file_name or f.file_name
