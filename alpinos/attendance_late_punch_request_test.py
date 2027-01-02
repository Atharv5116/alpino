"""HRMS: a punch that lands after a punch-edit request was approved still reaches the day.

Run:  bench --site alpinos.test execute alpinos.attendance_late_punch_request_test.run

Darshit Mehta, Saturday 26-12-2026: one device punch at 14:10 (typed IN), the day marked
Absent that night. His request (Edit Check-in 10:00) was approved two days later; the edit
moved the 14:10 punch to 10:00, and the device sent the 14:10 punch again seconds later,
now typed OUT. The healer left the day alone because it had a request, so it stayed Absent
while My Workday, which reads the punches, showed 10:00 to 14:10. Fixtures are rolled back.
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


def _request(tag, emp, shift, company, day, reason="Office", edit_in=None, edit_out=None):
	"""A submitted request stored the way an approval leaves it (validate rules skipped)."""
	name = _insert("Attendance Request", name=f"{tag}-ARQ-{reason[:3]}", employee=emp, from_date=day,
		to_date=day, reason=reason, shift=shift, company=company, docstatus=1,
		workflow_state="Approved" if frappe.db.has_column("Attendance Request", "workflow_state") else None)
	row = {"attendance_date": day}
	if edit_in:
		row.update({"edit_check_in": 1, "check_in": edit_in})
	if edit_out:
		row.update({"edit_check_out": 1, "check_out": edit_out})
	child = frappe.get_doc(dict(doctype="Attendance Request Detail", parent=name, parenttype="Attendance Request",
		parentfield="custom_attendance_details", idx=1, docstatus=1, **row))
	child.db_insert()
	return frappe.get_doc("Attendance Request", name)


def _run():
	from alpinos.attendance_healer import heal_on_checkin

	tag = "LPR" + frappe.generate_hash(length=5).upper()
	company = frappe.defaults.get_global_default("company")
	day = "2026-12-26"  # a Saturday, as in the report

	emp = _insert("Employee", name=f"{tag}-EMP", employee_name=f"{tag} Late Punch",
		status="Active", company=company, date_of_joining="2026-01-01")
	shift_values = dict(name=f"{tag}-HO", start_time="10:00:00", end_time="18:30:00",
		working_hours_threshold_for_half_day=8.25, working_hours_threshold_for_absent=4)
	for col, v in (("saturday_working_hours_threshold_for_half_day", 4.0),
			("saturday_working_hours_threshold_for_absent", 2.0)):
		if frappe.db.has_column("Shift Type", col):
			shift_values[col] = v
	shift = _insert("Shift Type", **shift_values)

	# The night's marking: one device punch, typed IN, day Absent.
	first = _insert("Employee Checkin", name=f"{tag}-CK1", employee=emp, log_type="IN",
		time=f"{day} 14:10:24", shift=shift)
	att = _insert("Attendance", name=f"{tag}-ATT", employee=emp, attendance_date=day, docstatus=1,
		status="Absent", shift=shift, company=company, in_time=f"{day} 14:10:24", working_hours=0)

	req = _request(tag, emp, shift, company, day, edit_in="10:00:00")

	def _approval_alone_leaves_the_day_absent():
		"""The state the report describes, before any late punch: reproduces 28 Dec 10:29."""
		req._apply_requested_checkins()
		req.create_or_update_attendance(day)
		moved = frappe.db.get_value("Employee Checkin", first, "time")
		_assert(str(moved).endswith("10:00:00"), f"the edit did not land on the day's IN: {moved}")
		row = frappe.db.get_value("Attendance", att, ["status", "attendance_request", "out_time"], as_dict=True)
		_assert(row.attendance_request == req.name, "the Attendance is not linked to the request")
		_assert(row.status == "Absent" and not row.out_time, f"unexpected state {row}")

	check("HRMS: approving the edit alone leaves one punch and an Absent day (the report)",
		_approval_alone_leaves_the_day_absent)

	def _the_re_sent_punch_reaches_the_day():
		ck = _insert("Employee Checkin", name=f"{tag}-CK2", employee=emp, log_type="OUT",
			time=f"{day} 14:10:24", shift=shift)
		heal_on_checkin(frappe.get_doc("Employee Checkin", ck))
		row = frappe.db.get_value("Attendance", att, ["status", "in_time", "out_time", "working_hours", "attendance_request"], as_dict=True)
		_assert(str(row.in_time).endswith("10:00:00"), f"the requested check-in was lost: {row.in_time}")
		_assert(str(row.out_time).endswith("14:10:24"), f"the late punch did not become the check-out: {row.out_time}")
		_assert(abs(flt(row.working_hours, 2) - 4.17) < 0.02, f"hours {row.working_hours}, expected 4.17")
		expected = req._status_for_hours(shift, day, flt(row.working_hours), "Absent")
		_assert(row.status == expected and row.status != "Absent", f"status {row.status}, expected {expected}")
		_assert(row.attendance_request == req.name, "the request link was dropped")

	check("HRMS: a punch after approval folds into the side the request did not tick",
		_the_re_sent_punch_reaches_the_day)

	def _a_later_punch_moves_the_untouched_side_again():
		ck = _insert("Employee Checkin", name=f"{tag}-CK3", employee=emp, log_type="OUT",
			time=f"{day} 16:05:00", shift=shift)
		heal_on_checkin(frappe.get_doc("Employee Checkin", ck))
		row = frappe.db.get_value("Attendance", att, ["in_time", "out_time"], as_dict=True)
		_assert(str(row.in_time).endswith("10:00:00"), f"the requested check-in moved: {row.in_time}")
		_assert(str(row.out_time).endswith("16:05:00"), f"the check-out stayed at {row.out_time}")

	check("HRMS: the requested side stays put while the other follows the last punch",
		_a_later_punch_moves_the_untouched_side_again)

	def _on_duty_day_is_left_alone():
		emp2 = _insert("Employee", name=f"{tag}-EMP2", employee_name=f"{tag} On Duty",
			status="Active", company=company, date_of_joining="2026-01-01")
		od = _request(tag + "B", emp2, shift, company, day, reason="On Duty")
		att2 = _insert("Attendance", name=f"{tag}-ATT2", employee=emp2, attendance_date=day, docstatus=1,
			status="Present", shift=shift, company=company, attendance_request=od.name,
			in_time=f"{day} 10:00:00", out_time=f"{day} 18:30:00", working_hours=8.5)
		ck = _insert("Employee Checkin", name=f"{tag}-CK4", employee=emp2, log_type="IN",
			time=f"{day} 11:00:00", shift=shift)
		heal_on_checkin(frappe.get_doc("Employee Checkin", ck))
		row = frappe.db.get_value("Attendance", att2, ["status", "in_time", "out_time", "working_hours"], as_dict=True)
		_assert(row.status == "Present" and str(row.out_time).endswith("18:30:00") and flt(row.working_hours) == 8.5,
			f"an On Duty day was rewritten by a punch: {row}")

	check("HRMS: a punch on an On Duty day leaves the request's day as it is",
		_on_duty_day_is_left_alone)

	def _a_flagged_real_exit_still_counts():
		"""Parth Mehta's 02-11-2026 shape: the real exit is flagged Skip Auto Attendance (HRMS
		flags a punch that arrives after the day was marked) and a stray punch lands later."""
		emp3 = _insert("Employee", name=f"{tag}-EMP3", employee_name=f"{tag} Flagged Exit",
			status="Active", company=company, date_of_joining="2026-01-01")
		d3 = "2026-11-02"
		req3 = _request(tag + "C", emp3, shift, company, d3, edit_in="10:04:10")
		_insert("Employee Checkin", name=f"{tag}-P1", employee=emp3, log_type="IN", time=f"{d3} 10:04:10",
			shift=shift, from_attendance_request=1)
		_insert("Employee Checkin", name=f"{tag}-P2", employee=emp3, log_type="OUT", time=f"{d3} 18:45:12",
			shift=shift, skip_auto_attendance=1)
		att3 = _insert("Attendance", name=f"{tag}-ATT3", employee=emp3, attendance_date=d3, docstatus=1,
			status="Present", shift=shift, company=company, attendance_request=req3.name,
			in_time=f"{d3} 10:04:10", out_time=f"{d3} 18:45:12", working_hours=8.68)
		ck = _insert("Employee Checkin", name=f"{tag}-P3", employee=emp3, log_type="IN", time=f"{d3} 10:26:45", shift=shift)
		heal_on_checkin(frappe.get_doc("Employee Checkin", ck))
		row = frappe.db.get_value("Attendance", att3, ["status", "out_time", "working_hours"], as_dict=True)
		_assert(str(row.out_time).endswith("18:45:12") and row.status == "Present",
			f"the flagged 18:45 exit was dropped: {row}")

	check("HRMS: a real exit flagged Skip Auto Attendance still ends the day after a late punch",
		_a_flagged_real_exit_still_counts)

	def _both_times_set_by_the_request_stay():
		"""Altaf Khatik's 17-10-2026 shape: HR approved both times; a punch must not re-decide the day."""
		emp4 = _insert("Employee", name=f"{tag}-EMP4", employee_name=f"{tag} Both Times",
			status="Active", company=company, date_of_joining="2026-01-01")
		d4 = "2026-10-17"
		req4 = _request(tag + "D", emp4, shift, company, d4, edit_in="07:18:55", edit_out="07:25:55")
		att4 = _insert("Attendance", name=f"{tag}-ATT4", employee=emp4, attendance_date=d4, docstatus=1,
			status="Present", shift=shift, company=company, attendance_request=req4.name,
			in_time=f"{d4} 07:18:55", out_time=f"{d4} 07:25:55", working_hours=0.12)
		ck = _insert("Employee Checkin", name=f"{tag}-Q1", employee=emp4, log_type="OUT", time=f"{d4} 07:30:00", shift=shift)
		heal_on_checkin(frappe.get_doc("Employee Checkin", ck))
		row = frappe.db.get_value("Attendance", att4, ["status", "out_time"], as_dict=True)
		_assert(row.status == "Present" and str(row.out_time).endswith("07:25:55"),
			f"a day whose two times the request set was rewritten: {row}")

	check("HRMS: a punch leaves a day alone when the request set both times",
		_both_times_set_by_the_request_stay)

	def _a_request_without_shift_uses_the_days_shift():
		"""Smit Shah's 14-10-2026 shape: the request has no shift (the field is hidden), his day
		is IN 10:02, OUT 14:19, IN 18:38. First log to last log is 18:38, not the last OUT."""
		emp5 = _insert("Employee", name=f"{tag}-EMP5", employee_name=f"{tag} No Shift",
			status="Active", company=company, date_of_joining="2026-01-01")
		d5 = "2026-10-14"
		req5 = _request(tag + "E", emp5, None, company, d5, edit_in="10:02:02")
		for i, (lt, t) in enumerate((("IN", "10:02:02"), ("OUT", "14:19:27"), ("IN", "18:38:33"))):
			_insert("Employee Checkin", name=f"{tag}-S{i}", employee=emp5, log_type=lt, time=f"{d5} {t}", shift=shift)
		att5 = _insert("Attendance", name=f"{tag}-ATT5", employee=emp5, attendance_date=d5, docstatus=1,
			status="Present", shift=shift, company=company, attendance_request=req5.name,
			in_time=f"{d5} 10:02:02", out_time=f"{d5} 18:38:33", working_hours=8.61)
		heal_on_checkin(frappe.get_doc("Employee Checkin", f"{tag}-S2"))
		row = frappe.db.get_value("Attendance", att5, ["status", "out_time", "working_hours"], as_dict=True)
		_assert(row.status == "Present" and str(row.out_time).endswith("18:38:33"),
			f"a request without a shift cut the day at the last OUT: {row}")

	check("HRMS: a request without a shift is measured by the day's shift, first log to last",
		_a_request_without_shift_uses_the_days_shift)
