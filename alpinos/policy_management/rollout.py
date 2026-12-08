"""Employee Policy Management: the initial rollout (spec section 9).

Run once, from Policy Settings, after HR has published the policies that already apply. Every
employee active at that moment becomes an Existing Employee, and every applicable policy that
is already effective is marked read for them by the system: Completed for mandatory policies,
Not Required for the others, source "System – Initial Rollout", no acknowledgement timestamp
(no false employee acknowledgement, 9.1), no emails and no dashboard alerts (9.3, PM-028).
Until it has run, publishing announces nothing and the first-login onboarding stays off.
"""

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime, nowdate

from alpinos.policy_management import engine, working_days


def _live_versions():
	out = []
	for p in frappe.get_all("Company Policy", filters={"status": "Published", "show_to_employees": 1,
	                                                   "current_version": ["is", "set"]},
	                        fields=["name", "current_version"]):
		v = frappe.db.get_value("Company Policy Version", p.current_version, ["status", "effective_from"], as_dict=True)
		if v and v.status == "Active" and getdate(v.effective_from) <= getdate(nowdate()):
			out.append((frappe.get_doc("Company Policy", p.name), frappe.get_doc("Company Policy Version", p.current_version)))
	return out


def preview():
	employees = frappe.db.count("Employee", {"status": "Active"})
	versions = _live_versions()
	records = sum(len(engine.applicable_employees(p.company, engine.criteria_of(p))) for p, _v in versions)
	return {
		"employees": employees,
		"policies": [{"policy": p.name, "policy_name": p.policy_name, "version": v.version, "company": p.company}
		             for p, v in versions],
		"records": records,
		"done": engine.rollout_done(),
	}


def run():
	if engine.rollout_done():
		frappe.throw(_("The initial rollout has already been completed."))
	now = now_datetime()

	# Everyone active today is an existing employee; their first ERP login, where the Activity
	# Log has one, is filled from it (a real login, so no date is invented).
	active = frappe.get_all("Employee", filters={"status": "Active"}, fields=["name", "user_id", "custom_first_erp_login"])
	for emp in active:
		values = {"custom_policy_employee_type": engine.EXISTING}
		if emp.user_id and not emp.custom_first_erp_login:
			first = frappe.db.sql(
				"""select min(creation) from `tabActivity Log`
				where user = %s and operation = 'Login' and status = 'Success'""",
				emp.user_id,
			)[0][0]
			if first:
				values["custom_first_erp_login"] = first
		frappe.db.set_value("Employee", emp.name, values, update_modified=False)

	created = 0
	versions = _live_versions()
	for policy, version in versions:
		employees = engine.applicable_employees(policy.company, engine.criteria_of(policy))
		cal = working_days.calendar_for([e.name for e in employees], getdate(now), getdate(now)) if employees else None
		mandatory = cint(policy.mandatory_acknowledgement)
		for emp in employees:
			if frappe.db.exists("Policy Acknowledgement", {"employee": emp.name, "policy_version": version.name}):
				continue
			engine._insert_record({
				"employee": emp.name, "employee_name": emp.employee_name, "company": version.company,
				"policy": policy.name, "policy_name": version.policy_name, "policy_category": policy.policy_category,
				"policy_version": version.name, "version": version.version, "effective_from": version.effective_from,
				"assigned_on": now, "assignment_source": engine.ROLLOUT_SOURCE, "mandatory": mandatory,
				"holiday_list": cal.holiday_list(emp.name, getdate(now)) if cal else None,
				"is_read": 1, "is_current": 1,
				"acknowledgement_status": "Completed" if mandatory else "Not Required",
				"acknowledgement_source": engine.ROLLOUT_SOURCE, "acknowledged_on": None, "status_changed_on": now,
			})
			created += 1
		frappe.db.set_value("Company Policy Version", version.name, "announcement_status", "Not Scheduled")
		from alpinos.policy_management import notify

		notify.refresh_policy_announcement(policy.name)

	summary = _("{0} active employees marked as existing employees; {1} policies; {2} acknowledgement records "
	            "marked read by the system.").format(len(active), len(versions), created)
	settings = frappe.get_doc("Policy Settings")
	settings.initial_rollout_completed = 1
	settings.rollout_completed_on = now
	settings.rollout_completed_by = frappe.session.user
	settings.rollout_summary = summary
	settings.flags.policy_engine = True
	settings.save(ignore_permissions=True)
	return {"employees": len(active), "policies": len(versions), "records": created, "summary": summary}
