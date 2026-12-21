// Quotation list (doc Section 8): the Quotation Status badge (Draft orange, Negotiation blue,
// Finalized green, Sales Order Created purple, Cancelled red) and, in its own column, the
// Payment Status badge (Pending red, Partially Received yellow, Fully Received green). They are
// two separate things and never shown as one status; Force Complete Applied is only a filter.
// Rows and the Add button open the Quotation page ("Quotation" v1.0.1).
(function () {
	const settings = (frappe.listview_settings["Quotation"] = frappe.listview_settings["Quotation"] || {});
	const status_colors = {
		Draft: "orange",
		Negotiation: "blue",
		Finalized: "green",
		"Sales Order Created": "purple",
		Cancelled: "red",
	};
	const payment_colors = { Pending: "red", "Partially Received": "yellow", "Fully Received": "green" };
	// Changes(HP) #134: each Source in its own colour (none of the status / payment colours)
	const source_colors = { "Direct Quotation": "cyan", "Buyer Order Request Form": "pink" };
	settings.add_fields = Array.from(
		new Set([
			...(settings.add_fields || []),
			"custom_quotation_status", "custom_payment_status", "custom_force_complete_applied", "custom_quotation_source",
		])
	);
	settings.get_indicator = function (doc) {
		const status = doc.custom_quotation_status;
		if (!status) return null;
		return [__(status), status_colors[status] || "gray", `custom_quotation_status,=,${status}`];
	};
	// "Quotation" v1.0.1 (6.1): a new Quotation and an opened one both go to the Quotation page
	// (page/quotation_entry); the DocType stays the store behind it.
	settings.primary_action = () => frappe.set_route("quotation-entry", "new");
	settings.get_form_link = (doc) => {
		const prefix = window.location.pathname.split("/")[1] || "app";
		return `/${prefix}/quotation-entry/${encodeURIComponent(cstr(doc.name))}`;
	};
	settings.formatters = Object.assign(settings.formatters || {}, {
		custom_payment_status(value) {
			if (!value) return "";
			return `<span class="indicator-pill ${payment_colors[value] || "gray"}">${__(value)}</span>`;
		},
		custom_quotation_source(value) {
			if (!value) return "";
			const text = frappe.utils.escape_html(__(value));
			// the column is narrow on a full list: the whole name on hover
			return `<span class="indicator-pill ${source_colors[value] || "purple"}" title="${text}">${text}</span>`;
		},
	});
})();
