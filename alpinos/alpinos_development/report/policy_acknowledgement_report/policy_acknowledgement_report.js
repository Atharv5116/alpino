// Policy Acknowledgement Report (Employee Policy Management, section 15).
// Current assignments by default; tick Include History for superseded and no longer applicable ones.

const PAR_STATUS_COLOURS = {
	Completed: "green",
	Pending: "orange",
	Overdue: "red",
	"Not Required": "gray",
	Superseded: "gray",
	"No Longer Applicable": "gray",
};

frappe.query_reports["Policy Acknowledgement Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{
			fieldname: "department", label: __("Department"), fieldtype: "Link", options: "Department",
			get_query: () => {
				const company = frappe.query_report.get_filter_value("company");
				return { filters: company ? { company } : {} };
			},
		},
		{ fieldname: "designation", label: __("Designation"), fieldtype: "Link", options: "Designation" },
		{ fieldname: "employment_type", label: __("Employment Type"), fieldtype: "Link", options: "Employment Type" },
		{ fieldname: "reporting_manager", label: __("Reporting Manager"), fieldtype: "Link", options: "Employee" },
		{ fieldname: "employee", label: __("Employee"), fieldtype: "Link", options: "Employee" },
		{ fieldname: "policy", label: __("Policy Name"), fieldtype: "Link", options: "Company Policy" },
		{ fieldname: "policy_category", label: __("Policy Category"), fieldtype: "Link", options: "Policy Category" },
		{
			fieldname: "policy_version", label: __("Policy Version"), fieldtype: "Link", options: "Company Policy Version",
			get_query: () => {
				const policy = frappe.query_report.get_filter_value("policy");
				return { filters: policy ? { policy } : {} };
			},
		},
		{
			fieldname: "applicable_to", label: __("Applicable To"), fieldtype: "Select",
			options: ["", "All Employees", "Selected Employees Based on Criteria"],
		},
		{ fieldname: "mandatory", label: __("Mandatory Acknowledgement"), fieldtype: "Select", options: ["", "Yes", "No"] },
		{ fieldname: "is_read", label: __("Is Read"), fieldtype: "Select", options: ["", "Yes", "No"] },
		{
			fieldname: "acknowledgement_status", label: __("Acknowledgement Status"), fieldtype: "Select",
			options: ["", "Pending", "Overdue", "Completed", "Not Required", "Superseded", "No Longer Applicable"],
		},
		{
			fieldname: "assignment_source", label: __("Assignment Source"), fieldtype: "Select",
			options: [
				"", "First ERP Login", "New Policy", "Policy Update", "Department Change", "Designation Change",
				"Employment Type Change", "Company Change", "Assignment Criteria Update", "System – Initial Rollout",
			],
		},
		{
			fieldname: "acknowledgement_source", label: __("Acknowledgement Source"), fieldtype: "Select",
			options: ["", "Employee", "System – Initial Rollout"],
		},
		{
			fieldname: "employee_type", label: __("Employee Type"), fieldtype: "Select",
			options: ["", "New Joiner", "Existing Employee"],
		},
		{ fieldname: "holiday_list", label: __("Assigned Holiday List"), fieldtype: "Link", options: "Holiday List" },
		{ fieldname: "effective_from_date", label: __("Effective Date From"), fieldtype: "Date" },
		{ fieldname: "effective_to_date", label: __("Effective Date To"), fieldtype: "Date" },
		{ fieldname: "due_from_date", label: __("Due Date From"), fieldtype: "Date" },
		{ fieldname: "due_to_date", label: __("Due Date To"), fieldtype: "Date" },
		{ fieldname: "include_history", label: __("Include History"), fieldtype: "Check", default: 0 },
	],

	formatter(value, row, column, data, default_formatter) {
		const out = default_formatter(value, row, column, data);
		if (!data) return out;
		if (column.fieldname === "acknowledgement_status" && value) {
			const colour = PAR_STATUS_COLOURS[value] || "gray";
			return `<span class="indicator-pill ${colour} filterable" style="white-space:nowrap">${out}</span>`;
		}
		if (column.fieldname === "overdue_duration" && value) {
			return `<span class="text-danger">${out}</span>`;
		}
		if (column.fieldname === "is_read" || column.fieldname === "mandatory") {
			return value === "Yes" ? `<span class="text-success">${out}</span>` : `<span class="text-muted">${out}</span>`;
		}
		if (column.fieldname === "policy_name" && data.policy) {
			return `<a href="/app/company-policy/${encodeURIComponent(data.policy)}">${out}</a>`;
		}
		if (column.fieldname === "version" && data.policy_version && value) {
			return `<a href="/app/company-policy-version/${encodeURIComponent(data.policy_version)}">${out}</a>`;
		}
		return out;
	},
};
