"""Attendance Summary: two half-day leaves on one date (Reena Sheta, Nov 2026).

Run:  ../env/bin/python ~/alpinos-wt/mrp_work/run.py <site> alpinos.attendance_two_half_leaves_test.run

The report from HR: the employee took the 16th's FIRST half as paid leave, then raised a
second application for the SECOND half as unpaid leave. The report showed Unpaid 12.5 and
Paid 2, i.e. the paid half was lost.

An Attendance row holds one leave type. HRMS writes the day's Attendance when each leave is
approved, so the second approval overwrites the first one's leave type and the day reads as
one unpaid half plus a half with no punch (0.5 Absent). The fixture is her month: paid leave
13 to 16 Nov (16th first half), unpaid leave 16 to 30 Nov (16th second half), both approved
through the app's own Leave Application class so the Attendance ends up as it does on live.
"""

import frappe
from frappe.utils import flt

RES = []


def check(label, fn):
	try:
		fn()
		RES.append(("PASS", label, ""))
	except AssertionError as e:
		RES.append(("FAIL", label, str(e)))
	except Exception as e:
		RES.append(("ERROR", label, f"{type(e).__name__}: {e}"))


def _assert(cond, msg=""):
	if not cond:
		raise AssertionError(msg)


def _insert(doctype, **values):
	doc = frappe.get_doc(dict(doctype=doctype, **values))
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_validate = True
	doc.db_insert()
	return doc.name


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


def _approve(emp, name, leave_type, from_date, to_date, half_day_date, period, days):
	"""An approved, submitted application whose Attendance is written the way HRMS does it."""
	_insert(
		"Leave Application", name=name, employee=emp, leave_type=leave_type,
		from_date=from_date, to_date=to_date, half_day=1, half_day_date=half_day_date,
		custom_half_day_period=period, total_leave_days=days,
		status="Approved", docstatus=1, company=frappe.db.get_value("Employee", emp, "company"),
	)
	frappe.get_doc("Leave Application", name).update_attendance()


def _run():
	from alpinos.alpinos_development.report.attendance_summary.attendance_summary import (
		get_employee_monthly_attendance,
	)

	tag = "THL" + frappe.generate_hash(length=5).upper()
	company = frappe.defaults.get_global_default("company")
	start, end = "2026-11-01", "2026-11-30"
	holiday_list = "2026" if frappe.db.exists("Holiday List", "2026") else None
	paid_type = "Casual" if frappe.db.exists("Leave Type", "Casual") else _insert(
		"Leave Type", name=f"{tag}-PAID", leave_type_name=f"{tag}-PAID", is_lwp=0)
	lwp_type = "Unpaid" if frappe.db.exists("Leave Type", "Unpaid") else _insert(
		"Leave Type", name=f"{tag}-LWP", leave_type_name=f"{tag}-LWP", is_lwp=1)
	_assert(not frappe.db.get_value("Leave Type", paid_type, "is_lwp"), f"{paid_type} must be paid")
	_assert(frappe.db.get_value("Leave Type", lwp_type, "is_lwp"), f"{lwp_type} must be unpaid")

	emp = _insert("Employee", name=f"{tag}-EMP", employee_name=f"{tag} Two Halves",
		status="Active", company=company, date_of_joining="2026-01-01", holiday_list=holiday_list)

	# Her order: the paid application first, then the unpaid one for the other half.
	_approve(emp, f"{tag}-LA-PAID", paid_type, "2026-11-13", "2026-11-16", "2026-11-16", "First Half", 2.5)
	_approve(emp, f"{tag}-LA-LWP", lwp_type, "2026-11-16", "2026-11-30", "2026-11-16", "Second Half", 12.5)

	emp_row = frappe._dict(
		employee=emp, employee_name=f"{tag} Two Halves", status="Active",
		date_of_joining=frappe.utils.getdate("2026-01-01"), relieving_date=None,
		custom_suspension_date=None, department=None, company=company,
	)
	row = get_employee_monthly_attendance(emp_row, start, end)

	def _the_attendance_holds_only_the_last_leave():
		"""Why it happens: the 16th's Attendance carries the unpaid application only."""
		att = frappe.db.get_value(
			"Attendance", {"employee": emp, "attendance_date": "2026-11-16", "docstatus": 1},
			["status", "leave_type", "leave_application"], as_dict=True)
		_assert(att, "no Attendance on the 16th")
		_assert(att.status == "Half Day" and att.leave_type == lwp_type,
			f"fixture: expected Half Day / {lwp_type}, got {att}")

	check("Cause: the 16th's Attendance keeps only the second (unpaid) leave", _the_attendance_holds_only_the_last_leave)

	if holiday_list:
		def _paid_counts_the_first_half():
			# 13 and 14 Nov full days (15th is Sunday) + the 16th's first half.
			_assert(flt(row.paid_leave) == 2.5, f"Paid Leave {row.paid_leave}, expected 2.5")

		check("Paid Leave = 2.5 (13th, 14th and the 16th's first half)", _paid_counts_the_first_half)

		def _unpaid_counts_the_second_half_only():
			# 16th second half + 17 to 30 Nov without the Sundays 22nd and 29th.
			_assert(flt(row.unpaid_leave) == 12.5, f"Unpaid Leave {row.unpaid_leave}, expected 12.5")

		check("Unpaid Leave = 12.5 (16th's second half + 12 working days)", _unpaid_counts_the_second_half_only)

	def _the_day_is_not_half_absent():
		_assert(flt(row.absent_days) == 0, f"Absent {row.absent_days} ({row.absent_dates}): both halves are leave")
		_assert("16" not in (row.whs_dates or ""), f"the 16th is in the shortage dates: {row.whs_dates}")

	check("The 16th is not counted as half Absent or as a shortage", _the_day_is_not_half_absent)

	def _payable_pays_the_paid_half():
		_assert(flt(row.final_payable_days) == flt(row.present_working_days) + flt(row.paid_leave),
			"payable formula")
		# Everything in the month from the 13th on is leave, so payable = days worked before
		# the 13th + the paid leave. Days before the 13th have no Attendance in the fixture,
		# so they are simply not deducted: payable = month working days - unpaid.
		_assert(flt(row.final_payable_days) == flt(row.month_working_days) - flt(row.unpaid_leave),
			f"payable {row.final_payable_days}, month {row.month_working_days}, unpaid {row.unpaid_leave}")

	check("Final Payable deducts only the unpaid leave", _payable_pays_the_paid_half)

	def _the_day_cell_names_both_halves():
		cell = row.get("day_16") or ""
		_assert(f"FIRST HALF - {paid_type}" in cell and f"SECOND HALF - {lwp_type}" in cell,
			f"day 16 cell {cell!r} should name both halves")
		_assert(cell.index("FIRST HALF") < cell.index("SECOND HALF"), f"order in {cell!r}")

	check("The 16th's cell shows both halves with their leave types", _the_day_cell_names_both_halves)

	def _reverse_order_counts_the_same():
		"""Unpaid approved first, paid second: the Attendance then holds the paid one."""
		tag2 = tag + "R"
		emp2 = _insert("Employee", name=f"{tag2}-EMP", employee_name=f"{tag2} Two Halves",
			status="Active", company=company, date_of_joining="2026-01-01", holiday_list=holiday_list)
		_approve(emp2, f"{tag2}-LA-LWP", lwp_type, "2026-11-16", "2026-11-16", "2026-11-16", "Second Half", 0.5)
		_approve(emp2, f"{tag2}-LA-PAID", paid_type, "2026-11-16", "2026-11-16", "2026-11-16", "First Half", 0.5)
		r2 = get_employee_monthly_attendance(frappe._dict(emp_row, employee=emp2), start, end)
		_assert(flt(r2.paid_leave) == 0.5 and flt(r2.unpaid_leave) == 0.5,
			f"paid {r2.paid_leave} unpaid {r2.unpaid_leave}, expected 0.5 / 0.5")
		_assert(flt(r2.absent_days) == 0, f"absent {r2.absent_days}")

	check("Either approval order gives 0.5 paid + 0.5 unpaid", _reverse_order_counts_the_same)

	def _no_attendance_row_still_counts_both():
		"""The two halves count even when the day has no Attendance at all."""
		from alpinos.alpinos_development.report.attendance_summary.attendance_summary import get_leave_map
		from alpinos.alpinos_development.report.attendance_summary.attendance_summary_helpers import (
			calculate_attendance_stats,
		)
		leave_map = get_leave_map(emp, "2026-11-16", "2026-11-16")
		s = calculate_attendance_stats({}, {}, leave_map, {}, "2026-11-16", "2026-11-16", emp)
		_assert(flt(s.paid_leave) == 0.5 and flt(s.unpaid_leave) == 0.5,
			f"paid {s.paid_leave} unpaid {s.unpaid_leave}")

	check("Without an Attendance row the two halves still count 0.5 each", _no_attendance_row_still_counts_both)

	def _one_half_day_leave_is_unchanged():
		"""A single half-day leave with the other half worked keeps the old count."""
		tag3 = tag + "S"
		emp3 = _insert("Employee", name=f"{tag3}-EMP", employee_name=f"{tag3} One Half",
			status="Active", company=company, date_of_joining="2026-01-01", holiday_list=holiday_list)
		_approve(emp3, f"{tag3}-LA", paid_type, "2026-11-17", "2026-11-17", "2026-11-17", "First Half", 0.5)
		frappe.db.set_value("Attendance", {"employee": emp3, "attendance_date": "2026-11-17"}, {
			"in_time": "2026-11-17 14:00:00", "out_time": "2026-11-17 18:30:00", "working_hours": 4.5})
		r3 = get_employee_monthly_attendance(frappe._dict(emp_row, employee=emp3), start, end)
		_assert(flt(r3.paid_leave) == 0.5, f"paid {r3.paid_leave}")
		_assert(flt(r3.unpaid_leave) == 0 and flt(r3.absent_days) == 0,
			f"unpaid {r3.unpaid_leave} absent {r3.absent_days}")
		_assert(r3.get("day_17") == f"HALF DAY - {paid_type}", f"cell {r3.get('day_17')!r}")

	check("One half-day leave + a worked half counts as before", _one_half_day_leave_is_unchanged)

	def _the_same_half_twice_is_one_half():
		"""Older data has the same half applied for twice; that is still half a day."""
		tag4 = tag + "D"
		emp4 = _insert("Employee", name=f"{tag4}-EMP", employee_name=f"{tag4} Same Half",
			status="Active", company=company, date_of_joining="2026-01-01", holiday_list=holiday_list)
		_approve(emp4, f"{tag4}-LA1", paid_type, "2026-11-18", "2026-11-18", "2026-11-18", "First Half", 0.5)
		_approve(emp4, f"{tag4}-LA2", paid_type, "2026-11-18", "2026-11-18", "2026-11-18", "First Half", 0.5)
		r4 = get_employee_monthly_attendance(frappe._dict(emp_row, employee=emp4), start, end)
		_assert(flt(r4.paid_leave) == 0.5, f"paid {r4.paid_leave}, expected 0.5")
		_assert(r4.get("day_18") == f"HALF DAY - {paid_type}", f"cell {r4.get('day_18')!r}")

	check("The same half applied for twice still counts one half", _the_same_half_twice_is_one_half)

	def _two_paid_halves_make_a_paid_day():
		"""Ammar Nazim Belif, 3 Aug: Comp Off first half + Casual second half = 1 paid day."""
		tag5 = tag + "P"
		emp5 = _insert("Employee", name=f"{tag5}-EMP", employee_name=f"{tag5} Paid Halves",
			status="Active", company=company, date_of_joining="2026-01-01", holiday_list=holiday_list)
		_approve(emp5, f"{tag5}-LA1", paid_type, "2026-11-19", "2026-11-19", "2026-11-19", "Second Half", 0.5)
		_approve(emp5, f"{tag5}-LA2", paid_type, "2026-11-19", "2026-11-19", "2026-11-19", "First Half", 0.5)
		r5 = get_employee_monthly_attendance(frappe._dict(emp_row, employee=emp5), start, end)
		_assert(flt(r5.paid_leave) == 1 and flt(r5.absent_days) == 0,
			f"paid {r5.paid_leave} absent {r5.absent_days}, expected 1 / 0")

	check("Two paid halves on one date make one paid day", _two_paid_halves_make_a_paid_day)
