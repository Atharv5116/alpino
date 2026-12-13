// Copyright (c) 2026, Alpinos and contributors
// For license information, please see license.txt

// Request list (spec 13.11): the Request Status as the indicator, coloured by stage.
frappe.listview_settings["Order Change and Cancellation Request"] = {
	add_fields: ["request_status", "request_type", "accounts_decision"],
	get_indicator(doc) {
		const colors = (window.alpinos && alpinos.order_requests && alpinos.order_requests.STATUS_COLOR) || {
			"Pending Accounts Approval": "orange",
			Rejected: "red",
			Approved: "blue",
			"Changes Applied": "green",
			"Pending Warehouse Cancellation": "yellow",
			"Pending Sales Order Cancellation": "purple",
			"Cancellation Completed": "green",
			"Execution Failed": "red",
		};
		const status = doc.request_status || "Pending Accounts Approval";
		return [__(status), colors[status] || "gray", "request_status,=," + status];
	},
};
