"""Policy Acknowledgement Report (section 15).

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.policy_management.report_test.run

Uses the engine suite's fixtures (five employees of a small company, three Holiday Lists) in one
transaction that is rolled back. Two policies are published today: Leave (mandatory) and Travel
(not mandatory). On Leave, E1 acknowledges, E2 is marked by the initial rollout, E3 is past the
deadline (still stored as Pending, so the report must show it Overdue) and E4 is within it.
"""

import frappe
from frappe.utils import add_days, get_datetime, getdate, now_datetime, nowdate

from alpinos.policy_management.policy_management_test import _assert, _fixtures, _policy, _raises

RES = []
REPORT = "Policy Acknowledgement Report"


def check(label, fn):
	try:
		fn()
		RES.append(("PASS", label, ""))
	except AssertionError as e:
		RES.append(("FAIL", label, str(e)))
	except Exception as e:
		import traceback

		RES.append(("ERROR", label, f"{type(e).__name__}: {e} @ {traceback.format_exc().splitlines()[-3].strip()}"))
	finally:
		frappe.set_user("Administrator")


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


def _report(**filters):
	from alpinos.alpinos_development.report.policy_acknowledgement_report import policy_acknowledgement_report as m

	columns, data, _msg, _chart, summary = m.execute(filters)
	return columns, data, {s["label"]: s["value"] for s in summary}


def _run():
	from alpinos.policy_management import api, working_days

	f = _fixtures()
	leave = _policy(f, "Leave", mandatory=1)
	v_leave = api.publish(leave.name)
	travel = _policy(f, "Travel", mandatory=0)
	api.publish(travel.name)

	def rec(employee, policy=leave.name):
		return frappe.db.get_value("Policy Acknowledgement", {"employee": employee, "policy": policy, "is_current": 1})

	now = now_datetime()
	frappe.db.set_value("Policy Acknowledgement", rec(f.e1), {
		"is_read": 1, "acknowledgement_status": "Completed", "acknowledgement_source": "Employee", "acknowledged_on": now})
	frappe.db.set_value("Policy Acknowledgement", rec(f.e2), {
		"is_read": 1, "acknowledgement_status": "Completed", "acknowledgement_source": "System – Initial Rollout",
		"assignment_source": "System – Initial Rollout"})
	yesterday = add_days(getdate(nowdate()), -1)
	frappe.db.set_value("Policy Acknowledgement", rec(f.e3), {
		"due_date": yesterday, "due_on": get_datetime(f"{yesterday} 23:59:59")})

	def _columns():
		columns, _d, _s = _report(policy=leave.name)
		_assert(len(columns) == 28, f"{len(columns)} columns")
		_assert(all(c.get("fieldtype") for c in columns), "every column has a fieldtype (Excel export)")
		labels = [c["label"] for c in columns]
		_assert(labels[0] == "Employee ID" and labels[10] == "Policy Name" and labels[21] == "Is Read"
		        and labels[22] == "Acknowledgement Status" and labels[27] == "HR Overdue Email Sent On", labels)

	check("15.2: 28 columns in the spec order, all exportable", _columns)

	def _rows_and_status():
		_c, data, _s = _report(policy=leave.name)
		rows = {r.employee: r for r in data}
		_assert(set(rows) == {f.e1, f.e2, f.e3, f.e4}, f"rows {set(rows)}")
		_assert(rows[f.e1].is_read == "Yes" and rows[f.e1].acknowledgement_status == "Completed"
		        and rows[f.e1].acknowledgement_source == "Employee", "e1 acknowledged by the employee")
		_assert(rows[f.e2].acknowledgement_source == "System – Initial Rollout", "e2 by rollout")
		_assert(rows[f.e3].acknowledgement_status == "Overdue" and rows[f.e3].overdue_duration
		        and rows[f.e3].remaining_working_days == 0, f"e3 {rows[f.e3].acknowledgement_status}")
		_assert(rows[f.e4].acknowledgement_status == "Pending" and not rows[f.e4].overdue_duration, "e4 pending")
		r4 = rows[f.e4]
		expected = working_days.remaining(f.e4, r4.due_date, r4.assigned_on)
		_assert(r4.remaining_working_days == expected and expected >= 1, f"remaining {r4.remaining_working_days} vs {expected}")
		_assert(rows[f.e1].remaining_working_days is None, "nothing remains once acknowledged")
		_assert(r4.mandatory == "Yes" and r4.employee_type == "Existing Employee", f"{r4.mandatory} {r4.employee_type}")
		_assert(r4.assignment_type == "All Employees" and r4.version == "1.0", f"{r4.assignment_type} {r4.version}")
		_assert(r4.holiday_list == f.hl1 and r4.department == f.d_accounts, "employee details joined")

	check("15.2 / 15.4: values, live Overdue, remaining working days, sources", _rows_and_status)

	def _cards_single_policy():
		_c, _d, s = _report(policy=leave.name)
		_assert(s.get("Total Applicable Employees") == 4, s)
		_assert(s.get("Acknowledged Employees") == 2, s)
		_assert(s.get("Pending Acknowledgements (Employees)") == 2, s)
		_assert(s.get("Overdue Acknowledgements (Employees)") == 1, s)
		_assert(s.get("Acknowledgement Completion %") == 50.0, s)
		_assert(s.get("Acknowledged by Initial Rollout") == 1, s)

	check("15.1: cards for one policy count employees; rollout counted apart", _cards_single_policy)

	def _cards_many_policies():
		_c, data, s = _report(policy_category=f.category)
		_assert(len(data) == 8, f"{len(data)} rows")
		_assert(s.get("Employee-Policy Records") == 8, s)
		_assert(s.get("Acknowledged Records") == 2 and s.get("Pending Acknowledgements (Records)") == 2, s)
		_assert(s.get("Overdue Acknowledgements (Records)") == 1, s)
		_assert(s.get("Acknowledgement Completion %") == 50.0, f"non-mandatory left out of the %: {s}")
		_assert("Total Applicable Employees" not in s, "labels say records, not employees")

	check("15.1: several policies count employee-policy records; % is mandatory only", _cards_many_policies)

	def _filters():
		_c, data, _s = _report(employee=f.e1, policy_category=f.category)
		_assert({r.employee for r in data} == {f.e1} and len(data) == 2, f"employee filter {len(data)}")
		r4 = frappe.db.get_value("Policy Acknowledgement", rec(f.e4), "due_date")
		_c, data, _s = _report(policy_category=f.category, due_from_date=r4, due_to_date=r4)
		_assert(data and all(getdate(r.due_date) == getdate(r4) for r in data), "due date range")
		_assert(f.e3 not in {r.employee for r in data}, "e3's earlier deadline is outside the range")
		_c, data, _s = _report(policy_category=f.category, acknowledgement_status="Overdue")
		_assert([r.employee for r in data] == [f.e3], f"Overdue {[r.employee for r in data]}")
		_c, data, _s = _report(policy_category=f.category, acknowledgement_status="Pending")
		_assert([r.employee for r in data] == [f.e4], f"Pending {[r.employee for r in data]}")
		_c, data, _s = _report(policy_category=f.category, mandatory="No")
		_assert(len(data) == 4 and {r.policy for r in data} == {travel.name}, "non-mandatory only")
		_c, data, _s = _report(policy_category=f.category, is_read="Yes")
		_assert({r.employee for r in data} == {f.e1, f.e2}, "is read")
		_c, data, _s = _report(policy_category=f.category, acknowledgement_source="System – Initial Rollout")
		_assert([r.employee for r in data] == [f.e2], "acknowledgement source")
		_c, data, _s = _report(policy_category=f.category, assignment_source="New Policy")
		_assert(len(data) == 7, f"assignment source {len(data)}")
		_c, data, _s = _report(policy_category=f.category, department=f.d_accounts, employee_type="Existing Employee")
		_assert({r.employee for r in data} == {f.e1, f.e4}, "department + employee type")
		_c, data, _s = _report(policy_category=f.category, holiday_list=f.hl3)
		_assert({r.employee for r in data} == {f.e3}, "holiday list")
		_c, data, _s = _report(policy_category=f.category, applicable_to="Selected Employees Based on Criteria")
		_assert(not data, "applicable to")
		_c, data, _s = _report(policy_category=f.category, effective_from_date=add_days(nowdate(), 1))
		_assert(not data, "effective date from")

	check("15.5: filters", _filters)

	def _history():
		api.start_update(leave.name)
		p = frappe.get_doc("Company Policy", leave.name)
		p.description = "<p>Leave policy v2</p>"
		p.effective_from = nowdate()
		p.save()
		api.publish(leave.name)
		_c, data, _s = _report(policy=leave.name)
		_assert(len(data) == 4 and {r.version for r in data} == {"2.0"}, f"current only: {[r.version for r in data]}")
		_c, data, _s = _report(policy=leave.name, include_history=1)
		_assert(len(data) == 8 and {r.version for r in data} == {"1.0", "2.0"}, f"with history {len(data)}")
		_c, data, s = _report(policy=leave.name, include_history=1)
		_assert(s.get("Total Applicable Employees") == 4, f"cards count current records only: {s}")
		_c, data, _s = _report(policy_version=v_leave)
		_assert(len(data) == 4 and {r.version for r in data} == {"1.0"}, "an old version shows without the tick")
		_c, data, _s = _report(policy=leave.name, acknowledgement_status="Superseded")
		_assert(data and all(r.acknowledgement_status == "Superseded" for r in data), "Superseded filter")

	check("15.5: current assignments by default, history through the filters", _history)

	def _permission():
		frappe.set_user(f.user[f.e1])
		_raises(lambda: _report(), frappe.PermissionError)
		from frappe.desk.query_report import run as run_report

		_raises(lambda: run_report(REPORT, filters={}), frappe.PermissionError)

	check("16: only HR may view the report", _permission)

	def _company_scope():
		from alpinos.company_scope import testing

		testing.ensure_enabled()
		other = next(c for c in frappe.get_all("Company", pluck="name", order_by="name") if c != f.company)
		tag = f.tag.lower()
		outside = testing.make_user(f"{tag}.hr.other@example.com", {other: ["HR User"]})
		inside = testing.make_user(f"{tag}.hr.inside@example.com", {f.company: ["HR User"]})
		seen = testing.as_user(outside, lambda: _report(policy_category=f.category)[1])
		_assert(not seen, f"HR of another company sees {len(seen)} rows")
		seen = testing.as_user(inside, lambda: _report(policy_category=f.category)[1])
		_assert(len(seen) == 8, f"HR of the company sees {len(seen)} rows")

	check("Company-wise access: HR sees only their companies' records", _company_scope)
