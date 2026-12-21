// Company Policy list and form header status (Employee Policy Management 4.6, 18.4).
frappe.listview_settings["Company Policy"] = {
	add_fields: ["status", "update_in_progress", "policy_version"],
	get_indicator(doc) {
		if (doc.status === "Published" && cint(doc.update_in_progress)) {
			return [__("Update in Progress"), "orange", "update_in_progress,=,1"];
		}
		if (doc.status === "Published") return [__("Published"), "green", "status,=,Published"];
		if (doc.status === "Inactive") return [__("Inactive"), "red", "status,=,Inactive"];
		return [__("Draft"), "gray", "status,=,Draft"];
	},
};
