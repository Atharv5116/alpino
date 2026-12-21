"""Employee Policy Management: the HR screens' server helpers (hr_api) and the Policy Management page.

Run: ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.policy_management.hr_ui_test.run
Everything happens inside one transaction that is rolled back.
"""

import frappe
from frappe.utils import add_days, nowdate

from alpinos.policy_management import policy_management_test as base
from alpinos.policy_management.policy_management_test import _assert, _raises, check

RES = base.RES


def run():
	RES.clear()
	frappe.set_user("Administrator")
	real_commit = frappe.db.commit
	frappe.db.commit = lambda *a, **k: None
	try:
		_run()
	finally:
		frappe.db.commit = real_commit
		frappe.db.rollback()
		frappe.set_user("Administrator")
	width = max(len(r[1]) for r in RES)
	for status, label, detail in RES:
		print(f"[{status}] {label.ljust(width)}  {detail}")
	print(f"{sum(1 for r in RES if r[0] == 'PASS')}/{len(RES)} passed")
	return RES


def _run():
	from alpinos.policy_management import api, engine, hr_api, notify

	f = base._fixtures()

	def _summary_draft():
		p = base._policy(f, "Summary Draft")
		s = hr_api.publish_summary(p.name)
		expected = len(engine.applicable_employees(p.company, engine.criteria_of(p)))
		_assert(s["next_version"] == "1.0" and not s["is_update"] and s["content_changed"], s)
		_assert(s["count"] == expected and expected > 0, f"count {s['count']} vs {expected}")
		_assert(s["effective_now"] == 1 and s["show_to_employees"] == 1 and s["mandatory"] == 1, s)
		future = base._policy(f, "Summary Future", effective=add_days(nowdate(), 5), mandatory=0, show=0)
		s = hr_api.publish_summary(future.name)
		_assert(not s["effective_now"] and not s["show_to_employees"] and not s["mandatory"], s)

	check("Publish confirmation: version, employees, effective now or later", _summary_draft)

	def _summary_refuses():
		draft = frappe.get_doc({"doctype": "Company Policy", "policy_name": f"{f.tag} Bare", "company": f.company,
		                        "applicable_to": "All Employees"}).insert()
		_raises(lambda: hr_api.publish_summary(draft.name), frappe.ValidationError, "Policy Category")
		p = base._policy(f, "Summary Inactive")
		api.publish(p.name)
		api.deactivate(p.name)
		_raises(lambda: hr_api.publish_summary(p.name), frappe.ValidationError, "inactive")

	check("PM-001: missing fields named before the confirmation; inactive refused", _summary_refuses)

	def _summary_update():
		p = base._policy(f, "Summary Update")
		api.publish(p.name)
		api.start_update(p.name)
		s = hr_api.publish_summary(p.name)
		_assert(s["is_update"] and not s["content_changed"] and s["next_version"] == "2.0"
		        and s["current_version"] == "1.0", s)
		doc = frappe.get_doc("Company Policy", p.name)
		doc.description = "<p>Changed text</p>"
		doc.save()
		s = hr_api.publish_summary(p.name)
		_assert(s["content_changed"], "a changed description makes a new version")
		doc.effective_from = add_days(nowdate(), 6)
		doc.save()
		api.publish(p.name)  # 2.0, not effective yet
		api.start_update(p.name)
		doc = frappe.get_doc("Company Policy", p.name)
		doc.description = "<p>Third text</p>"
		doc.save()
		s = hr_api.publish_summary(p.name)
		_assert(s["current_version"] == "1.0" and s["replaces_scheduled"] == "2.0" and s["next_version"] == "3.0", s)

	check("14.1: an update with no content change is caught before publishing", _summary_update)

	def _employee_refused():
		p = base._policy(f, "Summary Employee")
		frappe.set_user(f.user[f.e1])
		_raises(lambda: hr_api.publish_summary(p.name), frappe.PermissionError)
		_raises(lambda: hr_api.page_context(), frappe.PermissionError)

	check("16: an employee cannot use the HR helpers", _employee_refused)

	def _page_context():
		ctx = hr_api.page_context(f.company)
		_assert(ctx["color"] == notify.brand_color(f.company) and ctx["can_create"] == 1, ctx)
		_assert(frappe.db.exists("Page", "policy-management"), "page loaded")
		roles = set(frappe.get_all("Has Role", filters={"parent": "policy-management", "parenttype": "Page"}, pluck="role"))
		_assert(roles == {"HR Manager", "HR User", "System Manager"}, roles)

	check("4.8 / 11.2: Policy Management page for the HR team, company colour", _page_context)

	def _list_filters():
		a = base._policy(f, "List Criteria", mandatory=1, applicable_to=engine.CRITERIA, departments=[f.d_accounts])
		b = base._policy(f, "List All", mandatory=0)
		api.publish(b.name)
		names = lambda **flt: {r.name for r in api.policy_list(dict(flt, policy_name=f.tag))}  # noqa: E731
		_assert({a.name, b.name} <= names(), "both listed")
		_assert(names(department=f.d_accounts) == {a.name}, "department filter")
		_assert(b.name in names(mandatory_acknowledgement=0) and a.name not in names(mandatory_acknowledgement=0),
		        "mandatory No")
		_assert(a.name in names(mandatory_acknowledgement=1), "mandatory Yes")
		_assert(names(status="Published") >= {b.name} and a.name not in names(status="Published"), "status filter")
		row = next(r for r in api.policy_list({"policy_name": f.tag}) if r.name == a.name)
		_assert(row.department == [f.d_accounts] and row.total_applicable_employees >= 1, row)

	check("4.8: the list's columns and filters", _list_filters)

	def _rollout_is_findable():
		# An HR Manager runs the initial rollout from Policy Settings, so the menu lists it for them only.
		from alpinos import desk_shells

		items = frappe.get_all("Sidebar Item", filters={"parent": desk_shells.HR, "link_to": "Policy Settings"},
		                       fields=["type", "link_type", "link_to"])
		_assert(len(items) == 1 and items[0].link_type == "DocType", items)
		allowed = lambda *roles: desk_shells._item_allowed(desk_shells.HR, items[0], set(roles))  # noqa: E731
		_assert(allowed("HR Manager") and allowed("System Manager"), "HR Manager sees it")
		_assert(not allowed("HR User") and not allowed("Employee"), "others do not")
		p = base._policy(f, "Summary Before Rollout")
		frappe.db.set_single_value("Policy Settings", "initial_rollout_completed", 0)
		_assert(not hr_api.publish_summary(p.name)["rollout_done"], "the confirmation is told the rollout is missing")
		frappe.db.set_single_value("Policy Settings", "initial_rollout_completed", 1)
		_assert(hr_api.publish_summary(p.name)["rollout_done"], "and that it has been run")

	check("9: Policy Settings in the menu for an HR Manager; the confirmation knows the rollout state", _rollout_is_findable)
