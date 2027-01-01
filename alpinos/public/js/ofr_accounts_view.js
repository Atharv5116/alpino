// Changes(HP) #106: the Order Fulfilment Report's Accounts View (server: alpinos.ofr_accounts).
//
//   alpinos.ofr_accounts.mount(page, $container)
//
// Three cards (Pending Invoice, Total Invoice, Only Invoice) that also filter the table, a
// Dispatch Date range (today by default) and a Channel filter, and per-row and bulk Delink /
// Resync. A cancelled Pick List is shown in red in the Download column until a new one exists.
// An order dispatched in parts is one row per part (SOR-.../2, its own day, invoice and PDF):
// Resync sends the part's reference (re-fetches that part's PDF), Delink the order's name.
// Change & Cancellation spec 10.2: a fourth card counts the pending requests (same dates and
// channel); clicking it switches to the requests view (alpinos.order_requests_accounts), whose
// Back returns here.
frappe.provide("alpinos.ofr_accounts");

(function () {
	const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
	let style_added = false;
	function add_style() {
		if (style_added) return;
		style_added = true;
		$(`<style>
			.ofr-acc { padding: 4px 0 16px; }
			.ofr-acc-filters { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; margin-bottom: 14px; }
			.ofr-acc-filters > div { min-width: 170px; flex: 0 1 200px; }
			.ofr-acc-cards { display: flex; flex-wrap: wrap; gap: 14px; margin-bottom: 14px; }
			.ofr-acc-card { flex: 1 1 220px; border-radius: 10px; padding: 14px 16px; cursor: pointer; border: 2px solid transparent;
				display: flex; align-items: center; gap: 14px; background: var(--card-bg, #fff); box-shadow: var(--shadow-sm, 0 1px 3px rgba(0,0,0,.08)); }
			.ofr-acc-card.active { border-color: currentColor; }
			.ofr-acc-card .ofr-acc-icon { width: 42px; height: 42px; border-radius: 50%; display: flex; align-items: center; justify-content: center; color: #fff; font-size: 18px; }
			.ofr-acc-card .ofr-acc-num { font-size: 28px; font-weight: 700; line-height: 1; }
			.ofr-acc-card .ofr-acc-label { font-size: 12px; color: var(--text-muted, #6b7280); margin-top: 4px; }
			.ofr-acc-card.pending { color: #d9480f; } .ofr-acc-card.pending .ofr-acc-icon { background: #e8590c; }
			.ofr-acc-card.total { color: #2b8a3e; } .ofr-acc-card.total .ofr-acc-icon { background: #2f9e44; }
			.ofr-acc-card.only_invoice { color: #1c5bd8; } .ofr-acc-card.only_invoice .ofr-acc-icon { background: #1c7ed6; }
			.ofr-acc-actions { display: flex; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; align-items: center; }
			.ofr-acc-table { width: 100%; }
			.ofr-acc-table th, .ofr-acc-table td { padding: 8px 10px; border-bottom: 1px solid var(--border-color, #e2e2e2); white-space: nowrap; font-size: 13px; }
			.ofr-acc-pl-cancelled { color: #c92a2a !important; font-weight: 600; text-decoration: line-through; }
		</style>`).appendTo("head");
	}

	class AccountsView {
		constructor(page, $container) {
			this.page = page;
			this.$c = $container;
			this.card = "";
			this.picked = new Map(); // row reference (SOR-... or SOR-.../2) -> its Sales Order
			this.req_counts = null;
			this.requests = null;
			this.in_requests = false;
			this.render_shell();
			this.load();
		}

		render_shell() {
			add_style();
			this.$c.html(`
				<div class="ofr-acc"><div class="ofr-acc-main">
					<div class="ofr-acc-filters">
						<div class="f-from"></div><div class="f-to"></div><div class="f-channel"></div><div class="f-search"></div>
					</div>
					<div class="ofr-acc-cards"></div>
					<div class="ofr-acc-actions">
						<button class="btn btn-sm btn-default ofr-acc-delink-sel">${__("Delink Selected")}</button>
						<button class="btn btn-sm btn-default ofr-acc-resync-sel">${__("Resync Selected")}</button>
						<span class="text-muted small ofr-acc-picked"></span>
					</div>
					<div class="alp-scroll alp-card"><table class="ofr-acc-table">
						<thead><tr>
							<th style="width:32px;"><input type="checkbox" class="ofr-acc-all"></th>
							<th>${__("Sales Order")}</th><th>${__("Customer")}</th><th>${__("Channel")}</th>
							<th>${__("Dispatch Date")}</th><th>${__("Download")}</th><th>${__("Invoice No")}</th>
							<th>${__("Only Invoice")}</th><th>${__("Invoice")}</th><th>${__("Actions")}</th>
						</tr></thead><tbody></tbody>
					</table></div>
				</div><div class="ofr-acc-req" style="display:none;"></div></div>`);
			this.$main = this.$c.find(".ofr-acc-main");
			const mk = (sel, df) => frappe.ui.form.make_control({ df, parent: this.$main.find(sel), render_input: true });
			this.f_from = mk(".f-from", { fieldtype: "Date", fieldname: "from", label: __("Dispatch Date From"), default: frappe.datetime.get_today() });
			this.f_to = mk(".f-to", { fieldtype: "Date", fieldname: "to", label: __("Dispatch Date To"), default: frappe.datetime.get_today() });
			this.f_channel = mk(".f-channel", { fieldtype: "Select", fieldname: "channel", label: __("Channel"), options: "\nE-com\nOffline" });
			this.f_search = mk(".f-search", { fieldtype: "Data", fieldname: "q", label: __("Search (SO, customer, invoice)") });
			this.f_from.set_input(frappe.datetime.get_today());
			this.f_to.set_input(frappe.datetime.get_today());
			[this.f_from, this.f_to, this.f_channel].forEach((f) => f.$input.on("change", () => this.reload()));
			this.f_search.$input.on("input", frappe.utils.debounce(() => this.reload(), 400));

			this.$main.on("click", ".ofr-acc-card", (e) => {
				const key = $(e.currentTarget).data("card");
				if (key === "requests") return this.open_requests();
				this.card = this.card === key ? "" : key;
				this.reload();
			});
			this.$main.on("change", ".ofr-acc-all", (e) => {
				const on = $(e.target).prop("checked");
				this.$main.find(".ofr-acc-pick").each((i, el) => {
					$(el).prop("checked", on);
					const ref = String($(el).data("ref"));
					on ? this.picked.set(ref, String($(el).data("so"))) : this.picked.delete(ref);
				});
				this.show_picked();
			});
			this.$main.on("change", ".ofr-acc-pick", (e) => {
				const ref = String($(e.target).data("ref"));
				const on = $(e.target).prop("checked");
				on ? this.picked.set(ref, String($(e.target).data("so"))) : this.picked.delete(ref);
				// an order not numbered in parts has the same reference on each of its rows
				this.$main.find(".ofr-acc-pick").filter((i, el) => String($(el).data("ref")) === ref).prop("checked", on);
				this.show_picked();
			});
			this.$main.on("click", ".ofr-acc-delink", (e) => this.delink([String($(e.currentTarget).data("so"))]));
			this.$main.on("click", ".ofr-acc-resync", (e) => this.resync([String($(e.currentTarget).data("ref"))]));
			// Delink clears a whole order; Resync re-fetches each selected part's own PDF
			this.$main.find(".ofr-acc-delink-sel").on("click", () => this.delink(Array.from(this.picked.values())));
			this.$main.find(".ofr-acc-resync-sel").on("click", () => this.resync(Array.from(this.picked.keys())));
		}

		reload() {
			this.picked.clear();
			this.load();
		}

		load() {
			// the page's Refresh reloads whichever view is open
			if (this.in_requests && this.requests) return this.requests.load();
			this.load_request_counts();
			frappe
				.xcall("alpinos.ofr_accounts.get_accounts_view", {
					dispatch_from: this.f_from.get_value() || frappe.datetime.get_today(),
					dispatch_to: this.f_to.get_value() || this.f_from.get_value() || frappe.datetime.get_today(),
					channel: this.f_channel.get_value() || "",
					card: this.card,
					search: this.f_search.get_value() || "",
					page_length: 500,
				})
				.then((r) => {
					this.render_cards(r.counts);
					this.render_rows(r.rows);
				});
		}

		/** Change & Cancellation spec 10.2: dates and channel of this view, for the requests. */
		request_filters() {
			const from = this.f_from.get_value() || frappe.datetime.get_today();
			return { dispatch_from: from, dispatch_to: this.f_to.get_value() || from, channel: this.f_channel.get_value() || "" };
		}

		load_request_counts() {
			const ns = window.alpinos && alpinos.order_requests_accounts;
			if (!ns || !ns.card_html) return;
			const seq = (this._req_seq = (this._req_seq || 0) + 1);
			frappe
				.xcall("alpinos.order_requests.api.get_request_counts", { filters: this.request_filters() })
				.then((c) => {
					if (seq !== this._req_seq) return;
					this.req_counts = c || null;
					const $card = this.$main.find('.ofr-acc-card[data-card="requests"]');
					if ($card.length) $card.replaceWith(ns.card_html(this.req_counts));
				})
				.catch(() => {});
		}

		open_requests() {
			const ns = window.alpinos && alpinos.order_requests_accounts;
			if (!ns || !ns.mount) return;
			this.in_requests = true;
			this.$main.hide();
			const $req = this.$c.find(".ofr-acc-req").show();
			if (!this.requests) {
				this.requests = ns.mount(this.page, $req, {
					filters: this.request_filters(),
					on_back: (f) => this.close_requests(f),
				});
			} else {
				this.requests.set_filters(this.request_filters());
			}
		}

		/** Back from the requests view: keep the dates and channel used there. */
		close_requests(f) {
			this.in_requests = false;
			this.$c.find(".ofr-acc-req").hide();
			this.$main.show();
			if (f) {
				if (f.dispatch_from) this.f_from.set_input(f.dispatch_from);
				if (f.dispatch_to) this.f_to.set_input(f.dispatch_to);
				this.f_channel.set_input(f.channel === "E-Com" ? "E-com" : f.channel || "");
			}
			this.reload();
		}

		render_cards(c) {
			const card = (key, label, icon) => `
				<div class="ofr-acc-card ${key} ${this.card === key ? "active" : ""}" data-card="${key}" title="${__("Click to show only these")}">
					<div class="ofr-acc-icon">${frappe.utils.icon(icon, "md")}</div>
					<div><div class="ofr-acc-num">${cint(c[key])}</div><div class="ofr-acc-label">${label}</div></div>
				</div>`;
			const ns = window.alpinos && alpinos.order_requests_accounts;
			this.$main.find(".ofr-acc-cards").html(
				card("pending", __("Pending Invoice"), "clock") +
				card("total", __("Total Invoice (fetched and linked)"), "check") +
				card("only_invoice", __("Only Invoice orders"), "file") +
				(ns && ns.card_html ? ns.card_html(this.req_counts) : "")
			);
		}

		render_rows(rows) {
			const $tb = this.$main.find(".ofr-acc-table tbody").empty();
			if (!rows.length) {
				$tb.append(`<tr><td colspan="10" class="text-muted text-center">${__("No orders for these filters")}</td></tr>`);
				this.show_picked();
				return;
			}
			rows.forEach((r) => {
				const pl = r.pick_list
					? `<a href="/app/pick_list_entry/${encodeURIComponent(r.pick_list)}" class="${r.pl_cancelled ? "ofr-acc-pl-cancelled" : ""}"
						title="${r.pl_cancelled ? __("Pick List cancelled") : __("Pick List")}">${esc(r.pick_list)}</a>`
					: "";
				const inv = r.invoice_pdf ? `<a href="${esc(r.invoice_pdf)}" target="_blank">${__("Invoice PDF")}</a>` : "";
				const ref = r.reference || r.sales_order;
				$tb.append(`<tr>
					<td><input type="checkbox" class="ofr-acc-pick" data-so="${esc(r.sales_order)}" data-ref="${esc(ref)}" ${this.picked.has(ref) ? "checked" : ""}></td>
					<td><a href="/app/sales-order-entry-view/${encodeURIComponent(r.sales_order)}">${esc(ref)}</a></td>
					<td>${esc(r.customer_name)}</td><td>${esc(r.channel || "Offline")}</td>
					<td>${esc(frappe.datetime.str_to_user(r.dispatch_date))}</td>
					<td>${[pl, inv].filter(Boolean).join(" &middot; ") || "—"}</td>
					<td>${esc(r.invoice_no) || "—"}</td>
					<td>${r.only_invoice ? __("Yes") : __("No")}</td>
					<td><span class="indicator-pill ${r.linked ? "green" : "orange"}">${r.linked ? __("Linked") : __("Pending")}</span></td>
					<td>
						<button class="btn btn-xs btn-default ofr-acc-resync" data-ref="${esc(ref)}" ${r.invoice_no ? "" : "disabled"}>${__("Resync")}</button>
						<button class="btn btn-xs btn-default ofr-acc-delink" data-so="${esc(r.sales_order)}" ${r.invoice_no || r.invoice_pdf ? "" : "disabled"}>${__("Delink")}</button>
					</td>
				</tr>`);
			});
			this.show_picked();
		}

		show_picked() {
			this.$main.find(".ofr-acc-picked").text(this.picked.size ? __("{0} selected", [this.picked.size]) : "");
		}

		delink(names) {
			names = Array.from(new Set(names.filter(Boolean)));
			if (!names.length) return frappe.msgprint(__("Select at least one order."));
			frappe.confirm(__("Delink the invoice of {0} order(s)? The invoice number and PDF are cleared from the order and from each of its parts.", [names.length]), () => {
				frappe.xcall("alpinos.ofr_accounts.delink_invoices", { sales_orders: names }).then((r) => {
					let msg = __("{0} delinked.", [r.done.length]);
					if (r.failed.length) msg += "<br>" + r.failed.map((f) => `${esc(f.name)}: ${esc(f.error)}`).join("<br>");
					frappe.msgprint({ title: __("Delink Invoices"), message: msg, indicator: r.failed.length ? "orange" : "green" });
					this.reload();
				});
			});
		}

		resync(names) {
			names = Array.from(new Set(names.filter(Boolean)));
			if (!names.length) return frappe.msgprint(__("Select at least one order."));
			frappe.xcall("alpinos.invoice_sync.resync_invoices_bulk", { sales_orders: names }, "POST", { freeze: true, freeze_message: __("Resyncing...") })
				.then((m) => {
					frappe.show_alert({ message: m.message || __("Resync done"), indicator: m.failed ? "orange" : "green" }, 7);
					this.reload();
				});
		}
	}

	alpinos.ofr_accounts.mount = function (page, $container) {
		return new AccountsView(page, $container);
	};
})();
