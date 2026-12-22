/**
 * Purchase Invoice Entry — BRD "Purchase Invoice & Payment", section 6.2 (screen layout).
 *
 * One screen for both BRD 6.0 paths. A Normal invoice carries its GRN and Purchase Inward;
 * a Direct one carries its Purchase Order instead, and types its Payment Due Date by hand.
 *
 *   6.2.1 Supplier Bill, 6.2.2 Items, 6.2.3 Logistics  -> the Purchase Team, Draft only
 *   6.2.4 Payment & Logistics Reference                -> the Accounts Team, once submitted
 *
 * What may be edited, and which buttons show, come from the server
 * (purchase_invoice.get_invoice_context). The saves go through purchase_invoice.save_invoice
 * / submit_invoice, which write only the Purchase Team's fields, and payments through
 * add_payment -- so the rules (VAL-UNF-01..07, BR-UNF-03..06) are enforced there, not here.
 *
 * Design language matches the Purchase Inward and Purchase QC entry pages.
 */

// A Datetime straight out of the database carries microseconds, which the Frappe Datetime
// control rejects and then blanks. var, not const: desk pages are re-evaluated on navigation.
var ALP_TRIM_MICROSECONDS = function (v) {
	if (typeof v !== 'string') return v;
	var m = v.match(/^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})\.\d+$/);
	return m ? m[1] : v;
};

var PINV_DIRECT_TYPE = 'Direct Purchase Invoice';

frappe.pages['purchase_invoice_entry'].on_page_load = function (wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: 'Purchase Invoice Entry',
		single_column: true,
	});
	page.main.html(frappe.render_template('purchase_invoice_entry'));
	wrapper.pinv_entry = new PurchaseInvoiceEntry(page);
};

frappe.pages['purchase_invoice_entry'].on_page_show = function (wrapper) {
	// Goods Inward > this list > this record, the same shape as the Production screens.
	window.alpinos_goods_inward_breadcrumb && alpinos_goods_inward_breadcrumb(__("Purchase Invoices"), "/app/purchase_invoice_list");
	if (wrapper.pinv_entry) wrapper.pinv_entry.handle_route_entry();
};

var PurchaseInvoiceEntry = class {
	constructor(page) {
		this.page = page;
		this.wrapper = $(page.main);
		this.fields = {};
		this.docname = null;
		this.doc = null;
		this.ctx = {};
		this.items = [];
		this.apply_state();
	}

	// ------------------------------------------------------------- helpers

	_ctl(selector, df, value) {
		const parent = this.wrapper.find(selector);
		if (!parent.length) return null;
		parent.empty();
		const c = frappe.ui.form.make_control({
			df: Object.assign({ fieldtype: 'Data', hide_timezone: 1 }, df),
			parent: parent,
			render_input: true,
		});
		// refresh() BEFORE set_value(): set_value is asynchronous and refresh is not, so the
		// other order let a Date control redraw empty and clear itself after the value landed
		// (the same bug the Purchase Inward screen documents in its _ctl).
		c.refresh();
		c.set_value(value === undefined || value === null ? '' : ALP_TRIM_MICROSECONDS(value));
		this.fields[df.fieldname] = c;
		return c;
	}

	_val(f) {
		const c = this.fields[f];
		return c ? c.get_value() : null;
	}

	_toast(m, i) {
		frappe.show_alert({ message: m, indicator: i || 'blue' }, 5);
	}

	_is_direct() {
		return (this.ctx.invoice_type || '') === PINV_DIRECT_TYPE;
	}

	_money(v) {
		return format_currency(flt(v), (this.doc && this.doc.currency) || undefined);
	}

	// ---------------------------------------------------------- route / load

	handle_route_entry() {
		const route = frappe.get_route() || [];
		const name = route[1];
		const opts = frappe.route_options || {};
		// Add Payment on the list opens this screen and asks for the dialog.
		if (cint(opts.add_payment)) this._open_payment = true;
		if (frappe.route_options) delete frappe.route_options.add_payment;

		if (name && name !== this.docname) {
			this.wrapper.find('.purchase-invoice-entry').removeClass('pinv-blank');
			this.load(name);
		} else if (name) {
			this.maybe_open_payment();
		} else if (this.docname) {
			// Opened bare after viewing an invoice: the previous one must not linger on
			// screen looking like the current one.
			this.docname = null;
			this.doc = null;
			this.ctx = {};
			this.items = [];
			this.wrapper.find('tbody').empty();
			this.page.set_title(__('Purchase Invoice Entry'));
			this.apply_state();
		}
	}

	load(name) {
		const me = this;
		frappe.call({
			method: 'frappe.client.get',
			args: { doctype: 'Purchase Invoice', name: name },
			freeze: true,
			callback(r) {
				if (!r.message) return;
				const doc = r.message;
				frappe.call({
					method: 'alpinos.purchase.purchase_invoice.get_invoice_context',
					args: { purchase_invoice: doc.name },
					callback(c) {
						if (!c.message) return;
						// A draft with no Supplier Invoice No. / Date takes the inward's; editable.
						const ib = c.message.inward_bill || {};
						if (!cint(doc.docstatus)) {
							if (!(doc.bill_no || '').trim() && ib.bill_no) doc.bill_no = ib.bill_no;
							if (!doc.bill_date && ib.bill_date) doc.bill_date = ib.bill_date;
						}
						me.doc = doc;
						me.ctx = c.message;
						me.docname = doc.name;
						me.render();
						me.apply_state();
						me.page.set_title(doc.name);
						me.maybe_open_payment();
					},
				});
			},
		});
	}

	// ---------------------------------------------------------------- render

	render() {
		const doc = this.doc || {};
		const ctx = this.ctx || {};
		const editable = !!cint(ctx.can_edit);
		const direct = this._is_direct();
		const ro = (sel, fieldname, label, fieldtype, options, value) =>
			this._ctl(sel, { fieldname, label, fieldtype: fieldtype || 'Data', options, read_only: 1 },
				value === undefined ? doc[fieldname] : value);
		const ed = (sel, df, value) =>
			this._ctl(sel, Object.assign({}, df, { read_only: editable ? 0 : 1 }),
				value === undefined ? doc[df.fieldname] : value);

		// ---- 6.2.1 supplier bill
		ro('.field-name', 'name', 'Purchase Invoice ID');
		ro('.field-grn', 'custom_grn', 'GRN ID', 'Link', 'Purchase Receipt');
		ro('.field-purchase-inward', 'custom_purchase_inward', 'Purchase Inward ID', 'Link', 'Purchase Inward');
		ro('.field-purchase-order', 'purchase_order', 'PO ID', 'Data', null,
			(ctx.purchase_orders || []).join(', '));
		ro('.field-supplier', 'supplier_name', 'Supplier Name', 'Data', null,
			doc.supplier_name || doc.supplier);
		ed('.field-bill-no', { fieldname: 'bill_no', label: 'Supplier Invoice Number', fieldtype: 'Data', reqd: 1 });
		// PI-86: today or an earlier date (Direct and Normal invoices); the server refuses a later one too
		ed('.field-bill-date', { fieldname: 'bill_date', label: 'Supplier Invoice Date', fieldtype: 'Date', reqd: 1, max_date: frappe.datetime.str_to_obj(frappe.datetime.get_today()) });

		// The note names WHERE the credit days came from. The same date can come off this
		// invoice, off the Purchase Order it bills, or off the supplier default, and a due
		// date with no explanation reads as arbitrary to whoever has to pay against it.
		const src = ctx.due_date_source || {};
		let due_note;
		if (direct) {
			due_note = __('Enter the date the payment is due.');
		} else if (cint(ctx.due_date_auto)) {
			const terms = (src.templates || []).join(', ');
			if (src.kind === 'purchase_order') {
				due_note = __('Invoice Date + the Payment Terms on {0} ({1}), calculated on save.',
					[(src.orders || []).join(', '), terms]);
			} else if (src.kind === 'invoice') {
				due_note = __('Invoice Date + the Payment Terms on this invoice ({0}), calculated on save.', [terms]);
			} else {
				due_note = __("Invoice Date + the supplier's Payment Terms ({0}), calculated on save.", [terms]);
			}
		} else {
			due_note = __('Neither the Purchase Order nor the supplier has Payment Terms, so enter the date by hand. Set Payment Terms on the order to have this filled in.');
		}
		this._ctl('.field-due-date', {
			fieldname: 'custom_payment_due_date',
			label: 'Payment Due Date',
			fieldtype: 'Date',
			reqd: 1,
			read_only: editable && !cint(ctx.due_date_auto) ? 0 : 1,
			description: editable ? due_note : '',
		}, doc.custom_payment_due_date);

		// Total Amount = the supplier bill plus the logistics bill (set in recalc_payment_summary).
		ro('.field-grand-total', 'grand_total', 'Total Amount', 'Currency', null,
			flt(doc.rounded_total || doc.grand_total));
		ed('.field-invoice-attachment', {
			fieldname: 'custom_invoice_attachment', label: 'Invoice Attachment', fieldtype: 'Attach', reqd: 1,
		});
		ed('.field-invoice-remarks', {
			fieldname: 'custom_invoice_remarks', label: 'Invoice Remarks', fieldtype: 'Small Text',
		});

		// ---- 6.2.2 items
		// _loaded_rate: what the rate was when opened, so only a change asks for a reason.
		this.items = (doc.items || []).map((row) => Object.assign({ _loaded_rate: flt(row.rate) }, row));
		// Buying Settings "Maintain Same Rate" (Stop) makes ERPNext refuse any price that
		// differs from the PO / GRN, so the price is only offered for editing when it may change.
		// GST % / HSN are editable on any draft; the price only when Maintain Same Rate allows.
		this.render_items(editable && !!cint(ctx.rate_editable), editable);
		this.wrapper.find('.field-rate-note').text(
			editable && !cint(ctx.rate_editable)
				? __('Unit Price follows the Purchase Order: Buying Settings has "Maintain Same Rate" switched on.')
				: ''
		);

		// ---- 6.2.3 logistics
		const me = this;
		ed('.field-include-logistics', {
			fieldname: 'custom_include_logistics',
			label: 'Include Logistics?',
			fieldtype: 'Select',
			options: ['Yes', 'No', 'Door Delivery'],
			change: () => {
				me.toggle_logistics();
				me.recalc_totals();
			},
		});
		// Purchase notes 26 Nov 2026 (point 8): only logistic vendors, i.e. Suppliers ticked
		// "Is Transporter", are offered.
		ed('.field-logistics-vendor', {
			fieldname: 'custom_logistics_vendor', label: 'Logistics Vendor', fieldtype: 'Link',
			options: 'Supplier', reqd: 1,
			get_query: () => ({ filters: { is_transporter: 1, disabled: 0 } }),
		});
		ed('.field-transport-invoice-no', {
			fieldname: 'custom_transport_invoice_no', label: 'Transport Invoice No.', fieldtype: 'Data', reqd: 1,
		});
		const freight = ed('.field-freight-amount', {
			fieldname: 'custom_freight_amount', label: 'Freight Amount', fieldtype: 'Currency', reqd: 1,
			change: () => me.recalc_totals(),
		});
		// df.change only fires when the box loses focus; follow the typing as well.
		if (freight && freight.$input) {
			freight.$input.on('input', frappe.utils.debounce(() => me.recalc_totals(), 150));
		}
		ed('.field-transport-attachment', {
			fieldname: 'custom_transport_attachment', label: 'Transport Attachment', fieldtype: 'Attach', reqd: 1,
		});
		// Paid: nothing pending. Partial: the amount already paid. Pending: the whole freight.
		ed('.field-logistics-payment-status', {
			fieldname: 'custom_logistics_payment_status', label: 'Logistic Payment Status', fieldtype: 'Select',
			options: ['Pending', 'Partial', 'Paid'],
			change: () => {
				me.toggle_logistics();
				me.recalc_totals();
			},
		}, doc.custom_logistics_payment_status || 'Pending');
		const paid = ed('.field-logistics-paid-amount', {
			fieldname: 'custom_logistics_paid_amount', label: 'Logistic Amount Paid', fieldtype: 'Currency', reqd: 1,
			change: () => me.recalc_totals(),
		});
		if (paid && paid.$input) {
			paid.$input.on('input', frappe.utils.debounce(() => me.recalc_totals(), 150));
		}
		this.toggle_logistics();

		// ---- 6.2.4 payments
		this.recalc_payment_summary();
		this.render_payments();
	}

	/**
	 * Supplier / Logistics Payable and Pending (BR-UNF-04).
	 *
	 * A submitted invoice shows what the server derived from the recorded payments. A Draft
	 * holds no payments, so its payable IS what is on screen: the invoice total and, when
	 * Include Logistics is ticked, the Freight Amount. These used to show the last SAVED
	 * figures, so ticking Include Logistics and typing a freight amount left Logistics
	 * Payable at 0.00 until the draft was saved and reopened, which read as freight being
	 * ignored.
	 */
	recalc_payment_summary() {
		const doc = this.doc || {};
		const ctx = this.ctx || {};
		let supplier_payable = flt(ctx.supplier_payable);
		let supplier_pending = flt(ctx.supplier_pending);
		let logistics_payable = flt(ctx.logistics_payable);
		let logistics_pending = flt(ctx.logistics_pending);
		let total_paid = flt(ctx.total_paid);

		if (this.docname && cint(doc.docstatus) === 0) {
			supplier_payable = flt(this._live_total);
			// Same rule as purchase_invoice._payable_logistics.
			const status = this._val('custom_logistics_payment_status') || 'Pending';
			const freight = flt(this._val('custom_freight_amount'));
			logistics_payable = this._val('custom_include_logistics') !== 'Yes' || status === 'Paid'
				? 0
				: status === 'Partial'
					? Math.max(freight - flt(this._val('custom_logistics_paid_amount')), 0)
					: freight;
			supplier_pending = supplier_payable;
			logistics_pending = logistics_payable;
			total_paid = 0;
		}

		const ro = (sel, fieldname, label, value) =>
			this._ctl(sel, { fieldname, label, fieldtype: 'Currency', read_only: 1 }, value);
		ro('.field-supplier-payable', 'supplier_payable', 'Supplier Payable', supplier_payable);
		ro('.field-supplier-pending', 'supplier_pending', 'Supplier Pending', supplier_pending);
		ro('.field-logistics-payable', 'logistics_payable', 'Logistics Payable', logistics_payable);
		ro('.field-logistics-pending', 'logistics_pending', 'Logistics Pending', logistics_pending);
		ro('.field-total-paid', 'total_paid', 'Total Paid', total_paid);
		// The header Total Amount is what is owed in all: supplier bill + logistics bill.
		const total_ctl = this.fields.grand_total;
		if (total_ctl) total_ctl.set_value(flt(supplier_payable + logistics_payable, 2));
	}

	render_items(editable, docs_editable) {
		const me = this;
		const $body = this.wrapper.find('.items-table tbody').empty();
		this.items.forEach((row, idx) => {
			const $tr = $(`<tr data-idx="${idx}">
				<td class="text-muted">${cint(row.idx) || idx + 1}</td>
				<td>${frappe.utils.escape_html(row.item_code || '')}
					<div class="text-muted" style="font-size:11px;">${frappe.utils.escape_html(row.item_name || '')}</div>${row.mrp_batch
					? `<div class="text-muted" style="font-size:11px;">${__('Batch / MRP')}: ${frappe.utils.escape_html(row.mrp_batch)}</div>` : ''}</td>
				<td>${frappe.utils.escape_html(row.uom || '')}</td>
				<td class="pinv-num">${format_number(row.qty, null, 3)}</td>
				<td class="pinv-num c-rate"></td>
				<td class="pinv-num c-amount"></td>
				<td class="c-gst"></td>
				<td class="c-hsn"></td>
				<td>${frappe.utils.escape_html(row.purchase_order || '')}</td>
			</tr>`);
			$body.append($tr);

			if (editable) {
				// BRD 6.2.2: Unit Price is the one item value typed here. `ready` ignores the
				// df.change the initial set_value fires, so loading does not mark a row edited.
				let ready = false;
				const c = frappe.ui.form.make_control({
					df: {
						fieldname: `rate_${idx}`,
						fieldtype: 'Currency',
						change: () => {
							if (!ready) return;
							row.rate = flt(c.get_value());
							me.paint_amount($tr, row);
							me.recalc_totals();
							me.ask_rate_reason(row, $tr);
						},
					},
					parent: $tr.find('.c-rate'),
					render_input: true,
				});
				Promise.resolve(c.set_value(flt(row.rate))).then(() => {
					ready = true;
				});
			} else {
				$tr.find('.c-rate').text(me._money(row.rate));
			}
			me.paint_amount($tr, row);
			// GST % and HSN/SAC: fetched from the GRN / inward, editable on a draft.
			[['.c-gst', 'custom_gst_percent', 'Percent'], ['.c-hsn', 'custom_hsn_code', 'Data']].forEach(([sel, f, type]) => {
				if (!docs_editable) {
					const v = row[f];
					$tr.find(sel).text(type === 'Percent' ? (v ? flt(v) + '%' : '') : (v || ''));
					return;
				}
				let ready = false;
				const c = frappe.ui.form.make_control({
					df: {
						fieldname: `${f}_${idx}`, fieldtype: type,
						change: () => {
							if (!ready) return;
							row[f] = type === 'Percent' ? flt(c.get_value()) : (c.get_value() || '').trim();
							if (type === 'Percent') me.recalc_totals();
						},
					},
					parent: $tr.find(sel),
					render_input: true,
				});
				Promise.resolve(c.set_value(row[f] == null ? '' : row[f])).then(() => { ready = true; });
			});
		});
		this.recalc_totals();
	}

	/**
	 * A rate moved off the one the invoice was raised at needs a reason (MRP draft, section 9);
	 * the server refuses the save without it and logs every change with who and when.
	 */
	ask_rate_reason(row, $tr) {
		if (row._loaded_rate === undefined) return;
		const $note = $tr.find('.c-rate .pinv-rate-reason');
		const paint = () => {
			const text = row.custom_rate_change_reason || '';
			if ($note.length) $note.text(text);
			else if (text) $tr.find('.c-rate').append(`<div class="pinv-rate-reason text-muted" style="font-size:11px; text-align:left;">${frappe.utils.escape_html(text)}</div>`);
		};
		if (Math.abs(flt(row.rate) - flt(row._loaded_rate)) < 0.01) {
			paint();
			return;
		}
		frappe.prompt(
			{ fieldname: 'reason', fieldtype: 'Small Text', label: __('Reason for the rate change'), reqd: 1,
				default: row.custom_rate_change_reason || '' },
			(v) => { row.custom_rate_change_reason = (v.reason || '').trim(); paint(); },
			__('Rate Change: {0}', [row.item_code]),
			__('Save Reason')
		);
	}

	paint_amount($tr, row) {
		$tr.find('.c-amount').text(this._money(flt(row.qty) * flt(row.rate)));
	}

	/**
	 * Net total live from the lines; taxes as last saved. On a Draft the total moves with the
	 * net so the figure reacts to a price change -- the exact taxes are recomputed on save.
	 */
	recalc_totals() {
		const doc = this.doc || {};
		// GST breakdown. A submitted invoice shows exactly what ERPNext posted (its tax rows);
		// a draft follows the lines live -- each line's GST % on its Line Amount, split CGST /
		// SGST in half, or IGST when the invoice is inter-state -- which is what the server
		// builds on save (po_gst.apply_invoice_gst).
		const draft = cint(doc.docstatus) === 0;
		const taxes = doc.taxes || [];
		const by = (word) => taxes.filter((t) => String(t.account_head || '').includes(word))
			.reduce((s, t) => s + flt(t.tax_amount), 0);
		let net, cgst, sgst, igst, other;
		if (draft) {
			net = this.items.reduce((s, r) => s + flt(r.qty) * flt(r.rate), 0);
			const gst = this.items.reduce((s, r) => s + flt(r.qty) * flt(r.rate) * flt(r.custom_gst_percent) / 100, 0);
			const inter = taxes.some((t) => String(t.account_head || '').includes('IGST'));
			igst = inter ? gst : 0;
			cgst = inter ? 0 : gst / 2;
			sgst = inter ? 0 : gst / 2;
			other = taxes.filter((t) => !/GST/.test(String(t.account_head || ''))).reduce((s, t) => s + flt(t.tax_amount), 0);
		} else {
			net = flt(doc.net_total);
			cgst = by('CGST'); sgst = by('SGST'); igst = by('IGST');
			other = flt(doc.total_taxes_and_charges) - cgst - sgst - igst;
		}
		cgst = flt(cgst, 2); sgst = flt(sgst, 2); igst = flt(igst, 2); other = flt(other, 2);
		const gst_total = flt(cgst + sgst + igst, 2);
		const grand = flt(net + gst_total + other, 2);
		const total = draft ? Math.round(grand) : flt(doc.rounded_total || doc.grand_total);
		const rounding = flt(total - grand, 2);
		this._live_total = total;

		// The logistics bill, when one is included: typed freight on a draft, recorded on a saved one.
		const logistics_amt = draft
			? (this._val('custom_include_logistics') === 'Yes' ? flt(this._val('custom_freight_amount')) : 0)
			: flt((this.ctx || {}).logistics_payable);
		const money = (v) => this._money(v);
		const esc = frappe.utils.escape_html;
		const row = (label, v, is_total) => `<div class="po-sum-row${is_total ? ' is-total' : ''}"><span>${esc(label)}</span><span>${esc(money(v))}</span></div>`;
		const group = (head, rows) => `<div class="po-sum-group">${head ? `<div class="po-sum-head">${esc(head)}</div>` : ''}${rows.join('')}</div>`;
		const tax_rows = [];
		if (cgst) tax_rows.push(row(__('CGST'), cgst));
		if (sgst) tax_rows.push(row(__('SGST'), sgst));
		if (igst) tax_rows.push(row(__('IGST'), igst));
		tax_rows.push(row(__('Total GST Amount'), gst_total, true));
		this.wrapper.find('.pinv-sum').html(
			group('', [row(__('Net Total (Excl. GST)'), net)])
			+ group(__('Taxes'), tax_rows)
			+ group(__('Invoice Total'), [
				row(__('Net Total (Excl. GST)'), net),
				row(__('Total GST Amount'), gst_total),
			].concat(other ? [row(__('Other Charges'), other)] : []).concat([
				row(__('Rounding Adjustment'), rounding),
				row(__('Total Invoice Amount'), total, true),
			]).concat(logistics_amt ? [
				row(__('Logistics Amount'), logistics_amt),
				row(__('Total Amount (Supplier + Logistics)'), flt(total + logistics_amt, 2), true),
			] : []))
		);
		// A price change moves the supplier payable on a Draft too.
		if (this.fields.custom_include_logistics) this.recalc_payment_summary();
	}

	toggle_logistics() {
		const on = this._val('custom_include_logistics') === 'Yes';
		this.wrapper.find('.pinv-logistics-fields').toggle(on);
		this.wrapper.find('.field-logistics-paid-amount').toggle(on && this._val('custom_logistics_payment_status') === 'Partial');
	}

	render_payments() {
		const rows = (this.doc && this.doc.custom_payment_references) || [];
		const esc = (s) => frappe.utils.escape_html(s == null ? '' : String(s));
		const $body = this.wrapper.find('.payments-table tbody').empty();
		rows.forEach((row, i) => {
			const file = row.payment_attachment
				? `<a href="${esc(row.payment_attachment)}" target="_blank" rel="noopener">${esc(
						String(row.payment_attachment).split('/').pop()
				  )}</a>`
				: '';
			$body.append(`<tr>
				<td class="text-muted">${i + 1}</td>
				<td>${esc(row.payment_type)}</td>
				<td class="pinv-num">${esc(this._money(row.payment_amount))}</td>
				<td>${esc(row.payment_date ? frappe.datetime.str_to_user(row.payment_date) : '')}</td>
				<td>${esc(row.payment_mode)}</td>
				<td>${esc(row.reference_number)}</td>
				<td>${row.payment_entry
					? `<a href="/app/payment-entry/${encodeURIComponent(row.payment_entry)}" target="_blank" rel="noopener">${esc(row.payment_entry)}</a>`
					: '<span class="text-muted">—</span>'}</td>
				<td>${file}</td>
				<td>${esc(row.payment_status)}</td>
				<td>${esc(row.remarks)}</td>
				<td>${esc(row.recorded_by)}</td>
				<td>${esc(row.recorded_on ? frappe.datetime.str_to_user(ALP_TRIM_MICROSECONDS(row.recorded_on)) : '')}</td>
			</tr>`);
		});
	}

	// ----------------------------------------------------------------- state

	apply_state() {
		const doc = this.doc || {};
		const ctx = this.ctx || {};
		const $root = this.wrapper.find('.purchase-invoice-entry');
		$root.toggleClass('pinv-blank', !this.docname);
		$root.toggleClass('pinv-direct', this._is_direct());

		// One payment status (Pending Payment / Partially Paid / Paid); Draft and Cancelled
		// are the document's state and get their own badge.
		const status = ctx.status || '';
		const docstatus = cint(doc.docstatus);
		this.wrapper.find('.field-stage-badge')
			.text(status ? __(status) : '')
			.removeClass('pinv-done pinv-open pinv-cancelled')
			.addClass(status === 'Paid' ? 'pinv-done' : 'pinv-open');
		this.wrapper.find('.field-doc-state-badge')
			.text(this.docname && docstatus !== 1 ? __(ctx.doc_state || '') : '')
			.removeClass('pinv-cancelled')
			.toggleClass('pinv-cancelled', docstatus === 2);
		this.wrapper.find('.field-type-badge').text(
			this.docname ? (this._is_direct() ? __('Direct Invoice') : __('Normal Invoice')) : ''
		);

		let lock_note = '';
		if (docstatus === 1) lock_note = __('Submitted — the supplier bill, items and logistics bill are read-only (BR-UNF-03).');
		else if (docstatus === 2) lock_note = __('This invoice is cancelled.');
		else if (this.docname && !cint(ctx.can_edit)) lock_note = __('Only the Purchase Team edits the supplier bill.');
		this.wrapper.find('.field-lock-note').text(lock_note);

		let pay_note = '';
		if (docstatus === 0) pay_note = __('Payments are recorded by the Accounts Team once the invoice is submitted.');
		else if (status === 'Paid') pay_note = __('The supplier and logistics amounts are fully paid.');
		else if (docstatus === 1 && !cint(ctx.can_add_payment)) pay_note = __('Payments are recorded by the Accounts Team.');
		this.wrapper.find('.field-payment-note').text(pay_note);

		const $pay = this.wrapper.find('.pinv-payment-actions').empty();
		if (cint(ctx.can_add_payment)) {
			$(`<button class="btn btn-sm btn-primary"><i class="fa fa-plus"></i> ${__('Add Payment')}</button>`)
				.on('click', () => this.open_payment_dialog())
				.appendTo($pay);
		}

		this.make_actions();
	}

	make_actions() {
		const me = this;
		const $bar = this.wrapper.find('.pinv-actionbar').empty();
		if (window.alpinos_list_view_button) alpinos_list_view_button($bar, 'purchase_invoice_list');
		if (!this.docname) return;
		const doc = this.doc || {};
		const ctx = this.ctx || {};
		const btn = (label, cls, handler) => {
			$(`<button class="btn btn-sm ${cls}" style="margin-left:8px;">${frappe.utils.escape_html(label)}</button>`)
				.on('click', handler)
				.appendTo($bar);
		};

		if (cint(ctx.can_edit)) btn(__('Save Draft'), 'btn-default', () => me.save());
		if (cint(ctx.can_submit)) btn(__('Submit Invoice'), 'btn-primary', () => me.submit());
		btn(__('Print'), 'btn-default', () => me.print_invoice());
		if (doc.custom_grn) btn(__('Open GRN'), 'btn-default', () => frappe.set_route('purchase_grn_view', doc.custom_grn));
		if (doc.custom_purchase_inward) {
			btn(__('Open Inward'), 'btn-default', () => frappe.set_route('purchase_inward_entry', doc.custom_purchase_inward));
		}
		if ((ctx.purchase_orders || []).length) {
			btn(__('Open PO'), 'btn-default', () => frappe.set_route('Form', 'Purchase Order', ctx.purchase_orders[0]));
		}
		btn(__('Open Full Record'), 'btn-light', () => frappe.set_route('Form', 'Purchase Invoice', me.docname));
	}

	/**
	 * The module's own "Purchase Invoice" format (alpinos.purchase.print_formats), opened by
	 * name. It is not the doctype default -- Purchase Invoice also carries debit notes and
	 * invoices keyed in outside this module -- and set_route('print', ...) can only open the
	 * default, so the printview endpoint is used, as the QC list does for its report.
	 */
	print_invoice() {
		const url =
			'/printview?doctype=' + encodeURIComponent('Purchase Invoice') +
			'&name=' + encodeURIComponent(this.docname) +
			'&format=' + encodeURIComponent('Purchase Invoice') +
			'&trigger_print=1&_lang=' + encodeURIComponent(frappe.boot.lang || 'en');
		const w = window.open(url, '_blank');
		if (!w) frappe.msgprint(__('Please allow pop-ups to print the invoice.'));
	}

	// ------------------------------------------------------------ save / submit

	collect() {
		const data = {};
		[
			'bill_no', 'bill_date', 'custom_invoice_attachment', 'custom_invoice_remarks',
			'custom_include_logistics', 'custom_logistics_vendor', 'custom_transport_invoice_no',
			'custom_freight_amount', 'custom_transport_attachment',
			'custom_logistics_payment_status', 'custom_logistics_paid_amount',
		].forEach((f) => {
			data[f] = this._val(f);
		});
		// A computed due date is the server's to set; sending the stale screen value back
		// would only be overwritten.
		if (!cint(this.ctx.due_date_auto)) data.custom_payment_due_date = this._val('custom_payment_due_date');
		data.custom_include_logistics = data.custom_include_logistics || 'No';
		data.items = this.items.map((r) => ({
			name: r.name, rate: flt(r.rate),
			custom_rate_change_reason: r.custom_rate_change_reason || '',
			custom_gst_percent: flt(r.custom_gst_percent), custom_hsn_code: r.custom_hsn_code || '',
		}));
		return data;
	}

	save() {
		const me = this;
		frappe.call({
			method: 'alpinos.purchase.purchase_invoice.save_invoice',
			args: { purchase_invoice: me.docname, data: JSON.stringify(me.collect()) },
			freeze: true,
			freeze_message: __('Saving...'),
			callback(r) {
				// A refused save keeps what is on screen, so nothing typed is lost.
				if (r.exc) return;
				me._toast(__('Saved'), 'green');
				me.load(me.docname);
			},
		});
	}

	submit() {
		const me = this;
		frappe.confirm(
			__('Submit this invoice? The supplier bill, items and logistics bill lock, and it moves to the Accounts Team for payment.'),
			() =>
				frappe.call({
					method: 'alpinos.purchase.purchase_invoice.submit_invoice',
					args: { purchase_invoice: me.docname, data: JSON.stringify(me.collect()) },
					freeze: true,
					freeze_message: __('Submitting...'),
					callback(r) {
						// save and submit run in one request, so a refusal (VAL-UNF-01..03)
						// stores nothing and the screen keeps what was typed
						if (r.exc) return;
						me._toast(__('Invoice submitted'), 'green');
						me.load(me.docname);
					},
				})
		);
	}

	// --------------------------------------------------------------- payments

	maybe_open_payment() {
		if (!this._open_payment || !this.docname) return;
		this._open_payment = false;
		if (cint(this.ctx.can_add_payment)) this.open_payment_dialog();
	}

	/** BRD 6.2.4 "Add Payment & Submit" — one payment, checked by the server (VAL-UNF-04..07). */
	open_payment_dialog() {
		const me = this;
		const ctx = this.ctx || {};
		const types = ctx.payment_types || ['Supplier Payment'];
		const pending = (type) =>
			type === 'Logistics Payment' ? flt(ctx.logistics_pending) : flt(ctx.supplier_pending);
		const summary = () =>
			`<div class="text-muted" style="font-size:12px; margin-bottom:6px;">${__(
				'Supplier pending: {0} · Logistics pending: {1}',
				[me._money(ctx.supplier_pending), me._money(ctx.logistics_pending)]
			)}</div>`;

		const d = new frappe.ui.Dialog({
			title: __('Add Payment — {0}', [this.docname]),
			fields: [
				{ fieldname: 'summary', fieldtype: 'HTML', options: summary() },
				{
					fieldname: 'payment_type', fieldtype: 'Select', label: __('Payment Type'),
					options: types.join('\n'), default: types[0], reqd: 1,
					onchange: () => d.set_value('payment_amount', pending(d.get_value('payment_type'))),
				},
				{ fieldname: 'payment_amount', fieldtype: 'Currency', label: __('Payment Amount'), reqd: 1 },
				{
					fieldname: 'payment_date', fieldtype: 'Date', label: __('Payment Date'),
					default: frappe.datetime.get_today(), reqd: 1,
					// PI-91: today or an earlier date; the server refuses a later one too
					max_date: frappe.datetime.str_to_obj(frappe.datetime.get_today()),
				},
				{ fieldname: 'col_1', fieldtype: 'Column Break' },
				{
					fieldname: 'payment_mode', fieldtype: 'Select', label: __('Payment Mode'),
					options: [''].concat(ctx.payment_modes || []).join('\n'), reqd: 1,
				},
				{
					fieldname: 'reference_number', fieldtype: 'Data', label: __('Reference Number'),
					description: __('Tally ID / UTR / Cheque No.'),
				},
				{ fieldname: 'payment_attachment', fieldtype: 'Attach', label: __('Payment Attachment') },
				{ fieldname: 'sec_1', fieldtype: 'Section Break' },
				{ fieldname: 'remarks', fieldtype: 'Small Text', label: __('Remarks') },
			],
			primary_action_label: __('Save Payment'),
			primary_action(values) {
				frappe.call({
					method: 'alpinos.purchase.purchase_invoice.add_payment',
					args: {
						purchase_invoice: me.docname,
						payment_type: values.payment_type,
						payment_amount: values.payment_amount,
						payment_date: values.payment_date,
						payment_mode: values.payment_mode,
						reference_number: values.reference_number || null,
						payment_attachment: values.payment_attachment || null,
						remarks: values.remarks || null,
					},
					freeze: true,
					freeze_message: __('Recording payment...'),
					callback(r) {
						// VAL-UNF-04..07 refusals keep the dialog open with what was typed
						if (r.exc || !r.message) return;
						d.hide();
						me._toast(
							r.message.payment_entry
								? __('Payment Entry {0} posted — invoice is now {1}', [r.message.payment_entry, __(r.message.status)])
								: __('Payment recorded — invoice is now {0}', [__(r.message.status)]),
							'green'
						);
						me.load(me.docname);
					},
				});
			},
		});
		d.show();
		d.set_value('payment_amount', pending(types[0]));
	}
};
