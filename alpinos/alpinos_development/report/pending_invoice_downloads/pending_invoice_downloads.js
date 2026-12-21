frappe.query_reports["Pending Invoice Downloads"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company",
			default: window.alpinos && alpinos.company ? alpinos.company.current() : frappe.defaults.get_user_default("Company") },
		{ fieldname: "sales_order", label: __("Sales Order ID"), fieldtype: "Data" },
		{ fieldname: "order_date", label: __("Order Date"), fieldtype: "Date" },
		{ fieldname: "dispatch_date", label: __("Dispatch Date"), fieldtype: "Date" },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
	],
	// query reports have no row selection without this
	get_datatable_options(options) {
		return Object.assign({}, options, { checkboxColumn: true });
	},
	formatter: function (value, row, column, data, default_formatter) {
		if (column.fieldname === "download") {
			if (data && data.sales_order && data.pdf_ready === "Yes") {
				// the row's own invoice: an order dispatched in parts has one row per part's invoice
				let url =
					"/api/method/alpinos.sales_order_api.download_single_invoice?name=" +
					encodeURIComponent(data.sales_order);
				if (data.invoice_id) url += "&invoice_no=" + encodeURIComponent(data.invoice_id);
				return `<a href="${url}" style="font-weight:600;">${__("Download")}</a>`;
			}
			return `<span class="text-muted">${data && data.invoice_id ? __("No PDF") : "—"}</span>`;
		}
		return default_formatter(value, row, column, data);
	},
	onload: function (report) {
		// what a row downloads: the order, or "<order>/<n>" for one part of an order in parts
		const key = (r) => r.row_key || r.sales_order;
		const download = (names) => {
			if (!names.length) {
				frappe.msgprint(__("No pending invoices to download."));
				return;
			}
			const url =
				"/api/method/alpinos.sales_order_api.download_sales_invoices_zip?names=" +
				encodeURIComponent(JSON.stringify(names));
			const w = window.open(frappe.urllib.get_full_url(url), "_blank");
			if (!w) {
				frappe.msgprint(__("Please allow pop-ups to download the invoices."));
				return;
			}
			// downloading marks those invoices, so refresh to drop them off the list
			setTimeout(() => report.refresh(), 2500);
		};

		report.page.add_inner_button(__("Download Selected"), function () {
			const checked = (report.get_checked_items && report.get_checked_items()) || [];
			const names = checked.map(key).filter(Boolean);
			if (!names.length) {
				frappe.msgprint(__("Tick one or more rows first, or use Download All."));
				return;
			}
			download(names);
		});

		report.page.add_inner_button(__("Download All"), function () {
			download((report.data || []).map(key).filter(Boolean));
		});
	},
};
