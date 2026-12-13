frappe.query_reports["Accounts Format Report"] = {
	filters: [
		{
			fieldname: "company",
			label: "Company",
			fieldtype: "Link",
			options: "Company",
			default: window.alpinos && alpinos.company ? alpinos.company.current() : frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "from_date",
			label: "Dispatch Date From",
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "to_date",
			label: "Dispatch Date To",
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "sales_order",
			label: "Sales Order ID",
			fieldtype: "Data",
		},
		{
			fieldname: "invoice_no",
			label: "Invoice No.",
			fieldtype: "Data",
		},
		{
			fieldname: "customer",
			label: "Customer",
			fieldtype: "Link",
			options: "Customer",
		},
		{
			fieldname: "channel",
			label: "Channel",
			fieldtype: "Link",
			options: "Channel",
		},
		{
			fieldname: "customer_type",
			label: "Customer Type",
			fieldtype: "Link",
			options: "Alpino Customer Type",
		},
		{
			fieldname: "buyer_master_parent",
			label: "Buyer Master (Parent)",
			fieldtype: "Link",
			options: "Buyer Master",
			get_query: () => ({ filters: { is_parent: 1 } }),
		},
		{
			fieldname: "site_name",
			label: "Site Name",
			fieldtype: "Data",
		},
		// Changes(HP) #108
		{
			fieldname: "only_invoice",
			label: "Only Invoice",
			fieldtype: "Select",
			options: "\nYes\nNo",
		},
		{
			fieldname: "show_all",
			label: "Show All (incl. fetched invoices)",
			fieldtype: "Check",
			default: 0,
		},
		// Change & Cancellation spec 12.6: records changed after their last download
		{
			fieldname: "revised_only",
			label: "Revised Orders – Re-download Required",
			fieldtype: "Check",
			default: 0,
		},
	],
	onload: function (report) {
		// The upload/download + PDF-fetch workflow lives on the "Invoice Sync" page.
		report.page.add_inner_button(__("Invoice Sync Page"), function () {
			frappe.set_route("invoice-sync");
		});

		// Change & Cancellation spec 12.8: before the Export dialog, say which records the file will
		// leave out (a pending or unexecuted request on a downloaded record). The query report view
		// is shared by every report, so other reports export as before.
		if (!report.__afr_exclusions_hooked) {
			report.__afr_exclusions_hooked = true;
			const export_report = report.export_report;
			report.export_report = function (...args) {
				if (this.report_name !== "Accounts Format Report") return export_report.apply(this, args);
				let filters;
				try {
					filters = this.get_filter_values(!this.prepared_report_name);
				} catch (e) {
					return;
				}
				// a prepared report exports its stored result: check those same rows
				if (this.prepared_report_name) {
					filters = Object.assign({}, filters, { prepared_report_name: this.prepared_report_name });
				}
				const go = () => export_report.apply(this, args);
				const ns = window.alpinos && alpinos.order_requests_accounts;
				frappe
					.xcall("alpinos.order_requests.afr.get_export_exclusions", { filters }, "POST", {
						freeze: true,
						freeze_message: __("Checking records..."),
					})
					.then((r) => {
						if (r && (r.excluded || []).length && ns && ns.show_export_exclusions) {
							ns.show_export_exclusions(r, go, __("Continue Export"));
						} else {
							go();
						}
					})
					.catch(go);
			};
		}
	},
};
