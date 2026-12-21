"""Employee Policy Management: small read-only helpers for the HR screens.

The policy form asks `publish_summary` before Publish / Publish Update so its confirmation can
say what will happen (which version, from when, to how many employees, whether the announcement
email goes out), and warns when nobody matches the criteria (4.2.6). The Policy Management page
asks `page_context` for the company colour (18.1). Nothing here changes data.
"""

import frappe
from frappe.utils import cint, getdate, nowdate

from alpinos.policy_management import engine, notify
from alpinos.policy_management.api import _require_hr


@frappe.whitelist()
def publish_summary(policy):
	"""What Publish Policy / Publish Update would do for the saved policy."""
	_require_hr()
	frappe.has_permission("Company Policy", "write", policy, throw=True)
	doc = frappe.get_doc("Company Policy", policy)
	if doc.status == "Inactive":
		frappe.throw(frappe._("An inactive policy cannot be published."))
	# PM-001: the missing fields are named before the confirmation, not after it.
	engine.validate_for_publish(doc)
	count = len(engine.applicable_employees(doc.company, engine.criteria_of(doc)))
	is_update = doc.status == "Published" and cint(doc.update_in_progress)
	effective = getdate(doc.effective_from) if doc.effective_from else None
	current = frappe.db.get_value("Company Policy Version", doc.current_version, "version") if doc.current_version else None
	# 14.5: a published version that has not become effective yet is replaced by the new one.
	scheduled = None
	if is_update and doc.latest_version and doc.latest_version != doc.current_version:
		scheduled = frappe.db.get_value("Company Policy Version", {"name": doc.latest_version, "status": "Scheduled"},
		                                ["version", "effective_from"], as_dict=True)
	return {
		"policy_name": doc.policy_name,
		"next_version": f"{cint(doc.version_count) + 1}.0",
		"current_version": current,
		"replaces_scheduled": scheduled.version if scheduled else None,
		"replaces_scheduled_from": scheduled.effective_from if scheduled else None,
		"is_update": 1 if is_update else 0,
		"content_changed": 1 if (not is_update or engine.content_changed(doc)) else 0,
		"effective_from": doc.effective_from,
		"effective_now": 1 if effective and effective <= getdate(nowdate()) else 0,
		"count": count,
		"show_to_employees": cint(doc.show_to_employees),
		"mandatory": cint(doc.mandatory_acknowledgement),
		"rollout_done": engine.rollout_done(),
	}


@frappe.whitelist()
def page_context(company=None):
	"""Brand colour for the Policy Management page: the chosen company's, else the user's default."""
	_require_hr()
	company = company or frappe.defaults.get_user_default("Company")
	return {
		"color": notify.brand_color(company),
		"can_create": 1 if frappe.has_permission("Company Policy", "create") else 0,
	}
