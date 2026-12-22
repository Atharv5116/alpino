"""Purchase Inward and QC Inspection print formats (custom Jinja, registered on migrate).

Tasks 296 and 312 of the BRD "Purchase Inward Part -1".

Both formats are owned by this module: execute() diffs the stored html against the
_HTML strings below and re-saves it on every migrate, so an edit made in the Print
Format UI will not survive. Change the template here, never on site.

BR-PI-08 wants the Purchase Order shipment details AND the actual details corrected by
the Store Team retained for traceability, so the inward format prints them side by side
with a per-row verdict rather than letting the corrected value overwrite the planned one.

BR-QC-16 / BR-QC-22 want a QC Report available from the related Purchase Inward; that is
the second format here, on Purchase QC.

`module` is deliberately not set: Frappe backfills it from the target DocType (see
Print Format.validate), and `standard` stays the string "No" so validate() does not
try to export the format back into the repo.
"""

import frappe

from alpinos.purchase import constants as C
from alpinos.purchase import print_fonts

INWARD_PF_NAME = "Purchase Inward"
INWARD_DOC_TYPE = "Purchase Inward"

QC_PF_NAME = "QC Inspection Report"
QC_DOC_TYPE = "Purchase QC"

STICKER_PF_NAME = "QC Sample Sticker"
STICKER_DOC_TYPE = "Purchase QC"


def _jinja_dict(mapping):
	"""Render a str->str mapping as a Jinja dict literal, so the vocabulary in
	constants.py stays the single source of truth for the printed labels."""
	items = ", ".join('"%s": "%s"' % (k, str(v).replace('"', "")) for k, v in mapping.items())
	return "{" + items + "}"


_INWARD_TYPE_MAP = _jinja_dict(C.INWARD_TYPE_LABELS)


# Shared Jinja helpers. Every one of them absorbs None so a half-filled draft prints
# without a stack trace and without leaking the word "None" into the PDF.
_MACROS = r"""
{%- macro txt(v) -%}{{ v if v else "-" }}{%- endmacro -%}
{%- macro num(v) -%}{{ "%.2f"|format(frappe.utils.flt(v)) }}{%- endmacro -%}
{%- macro num3(v) -%}{{ "%.3f"|format(frappe.utils.flt(v)) }}{%- endmacro -%}
{%- macro yn(v) -%}{{ "Yes" if frappe.utils.cint(v) else "No" }}{%- endmacro -%}
{%- macro has(v) -%}{{ "Yes" if v else "-" }}{%- endmacro -%}
{%- macro dte(v) -%}{{ frappe.utils.formatdate(v, "dd-MM-yyyy") if v else "-" }}{%- endmacro -%}
{%- macro dtm(v) -%}{{ frappe.utils.format_datetime(v, "dd-MM-yyyy HH:mm") if v else "-" }}{%- endmacro -%}
{%- macro who(v) -%}{{ frappe.get_fullname(v) if v else "-" }}{%- endmacro -%}
"""


# --------------------------------------------------------------------------- 296

# Padding is forced to 6px by frappe/templates/styles/standard.css with !important, and
# vertical-align to top; the two-class selectors below outrank that on specificity so the
# 12-column grid still fits A4. Top alignment is left alone on purpose.
_INWARD_HTML_RAW = r"""
<style>
  .piw { font-family: 'Alpinos Print Sans', Arial, Helvetica, sans-serif; color: #000; font-size: 10px; line-height: 14px; }
  .piw table { border-collapse: collapse; width: 100%; table-layout: fixed;
      margin-bottom: 9px; font-size: 10px; line-height: 14px; }
  .piw table td, .piw table th { border: 1px solid #000; padding: 4px 5px !important;
      word-wrap: break-word; overflow: hidden; }
  .piw table.g td { padding: 3px 4px !important; font-size: 9px; line-height: 13px; }
  .piw table.g th { padding: 3px 4px !important; font-size: 8px; line-height: 11px; }
  .piw th { background: #ececec; font-size: 9px; line-height: 13px; text-transform: uppercase; text-align: center;
      font-weight: bold; }
  .piw .sec { background: #d9d9d9; font-weight: bold; text-transform: uppercase; font-size: 10px; line-height: 14px;
      letter-spacing: 1px; }
  .piw .lbl { background: #f6f6f6; font-weight: bold; }
  .piw .c { text-align: center; }
  .piw .r { text-align: right; }
  .piw .b { font-weight: bold; }
  .piw .mut { color: #666; }
  .piw .sub { font-size: 9px; line-height: 13px; color: #555; font-weight: normal; }
  .piw .warn { color: #a30000; font-weight: bold; }
  .piw .tot td { background: #f0f0f0; font-weight: bold; }
  .piw .title { font-size: 17px; line-height: 24px; font-weight: bold; text-align: center; letter-spacing: 2px; }
  .piw .subtitle { text-align: center; font-size: 10px; line-height: 14px; color: #555; margin: 2px 0 8px; }
  .piw .avoid { page-break-inside: avoid; }
  .piw .sign { height: 40px; border-bottom: 1px solid #666; margin: 8px 0 3px; }
  .piw .tag { font-size: 8px; line-height: 11px; border: 1px solid #a30000; color: #a30000; padding: 0 2px;
      margin-left: 3px; }
</style>
{% set _inward_types = __INWARD_TYPES__ %}
<div class="piw">

  <div class="title">PURCHASE INWARD</div>
  <div class="subtitle">{{ doc.name or "" }}{% if doc.company %} &middot; {{ doc.company }}{% endif %}</div>

  <!-- ===== header block: BRD 2.1.1, frozen once the inward is submitted ===== -->
  <table class="avoid">
    <colgroup><col style="width:20%"><col style="width:30%"><col style="width:20%"><col style="width:30%"></colgroup>
    <tr><td class="sec" colspan="4">Purchase Inward Details</td></tr>
    <tr>
      <td class="lbl">Inward ID</td><td class="b">{{ txt(doc.name) }}</td>
      <td class="lbl">Inward Date &amp; Time</td><td>{{ dtm(doc.inward_datetime) }}</td>
    </tr>
    <tr>
      <td class="lbl">Purchase Order No.</td><td class="b">{{ txt(doc.purchase_order) }}</td>
      <td class="lbl">Inward Type</td>
      <td>{{ _inward_types.get(doc.inward_type, doc.inward_type) if doc.inward_type else "-" }}</td>
    </tr>
    <tr>
      <td class="lbl">Vendor</td>
      <td>{{ txt(doc.supplier_name or doc.supplier) }}
        {% if doc.supplier and doc.supplier_name and doc.supplier != doc.supplier_name %}
        <div class="sub">{{ doc.supplier }}</div>{% endif %}</td>
      <td class="lbl">Supplier Order No.</td><td>{{ txt(doc.supplier_order_no) }}</td>
    </tr>
    <tr>
      <td class="lbl">Invoice No.</td><td>{{ txt(doc.invoice_number) }}</td>
      <td class="lbl">Invoice Date</td><td>{{ dte(doc.invoice_date) }}</td>
    </tr>
    <tr>
      <td class="lbl">Challan No.</td><td>{{ txt(doc.challan_no) }}</td>
      <td class="lbl">Gross Weight</td>
      <td>{{ num3(doc.gross_weight) if doc.gross_weight else "-" }}</td>
    </tr>
    <tr>
      <td class="lbl">Status</td><td class="b">{{ txt(doc.inward_status) }}</td>
      <td class="lbl">QC / GRN Status</td>
      <td>{{ txt(doc.qc_status) }} / {{ txt(doc.grn_status) }}</td>
    </tr>
    <tr>
      <td class="lbl">Created By</td><td>{{ who(doc.owner) }}</td>
      <td class="lbl">Attachment</td>
      <td>{{ has(doc.attachment) }}{% if doc.dispute_attachments %}
        <span class="sub">({{ doc.dispute_attachments|length }} discrepancy
        file{% if doc.dispute_attachments|length > 1 %}s{% endif %})</span>{% endif %}</td>
    </tr>
    {% if doc.purchase_qc or doc.purchase_receipt or doc.purchase_invoice or doc.debit_note %}
    <tr>
      <td class="lbl">Linked Documents</td>
      <td colspan="3">
        {% if doc.purchase_qc %}QC: {{ doc.purchase_qc }}{% endif %}
        {% if doc.purchase_receipt %} &middot; GRN: {{ doc.purchase_receipt }}{% endif %}
        {% if doc.purchase_invoice %} &middot; Invoice: {{ doc.purchase_invoice }}{% endif %}
        {% if doc.debit_note %} &middot; Debit Note: {{ doc.debit_note }}{% endif %}
      </td>
    </tr>
    {% endif %}
    {% if doc.merged_into or doc.original_invoice_number %}
    <tr>
      <td class="lbl">Merged Into</td><td>{{ txt(doc.merged_into) }}</td>
      <td class="lbl">Original Invoice No.</td><td>{{ txt(doc.original_invoice_number) }}</td>
    </tr>
    {% endif %}
  </table>

  <!-- ===== planned vs actual shipment: BR-PI-06 / BR-PI-07 / BR-PI-08 ===== -->
  <table class="avoid">
    <colgroup><col style="width:25%"><col style="width:28%"><col style="width:28%"><col style="width:19%"></colgroup>
    <tr><td class="sec" colspan="4">Shipment Verification</td></tr>
    <tr>
      <th style="text-align:left;">Detail</th>
      <th>Planned (Purchase Order)</th>
      <th>Actual (Store Verified)</th>
      <th>Verification</th>
    </tr>
    <tr>
      <td class="lbl">Vehicle Number</td>
      <td>{{ txt(doc.po_vehicle_no) }}</td>
      <td class="b">{{ txt(doc.actual_vehicle_no) }}</td>
      <td class="c">{{ vstat(doc.po_vehicle_no, doc.actual_vehicle_no) }}</td>
    </tr>
    <tr>
      <td class="lbl">Driver Contact Number</td>
      <td>{{ txt(doc.po_driver_contact_no) }}</td>
      <td class="b">{{ txt(doc.actual_driver_contact_no) }}</td>
      <td class="c">{{ vstat(doc.po_driver_contact_no, doc.actual_driver_contact_no) }}</td>
    </tr>
    <tr>
      <td class="lbl">Arrival Date &amp; Time</td>
      <td>{{ dtm(doc.po_estimated_arrival) }}</td>
      <td class="b">{{ dtm(doc.actual_arrival_datetime) }}</td>
      <td class="c">{% if doc.actual_arrival_datetime %}Recorded{% else %}<span class="mut">Not recorded</span>{% endif %}</td>
    </tr>
    <tr>
      <td class="lbl">Location</td>
      <td>{{ txt(doc.delivery_location) }}</td>
      <td class="b">{{ txt(doc.target_warehouse) }}</td>
      <td class="c">{{ vstat(doc.delivery_location, doc.target_warehouse) }}</td>
    </tr>
    <tr>
      <td class="lbl">Vehicle Details Verified</td>
      <td class="mut">-</td>
      <td class="b">{{ yn(doc.vehicle_details_verified) }}</td>
      <td class="c">{% if frappe.utils.cint(doc.vehicle_details_verified) %}Corrected by Store{% else %}As per PO{% endif %}</td>
    </tr>
    <tr>
      <td class="lbl">Excess Quantity Allowed</td>
      <td class="mut">-</td>
      <td class="b">{{ yn(doc.allow_excess_qty) }}</td>
      <td class="c">{% if frappe.utils.flt(doc.total_excess_qty) > 0 %}<span class="warn">Excess received</span>{% else %}-{% endif %}</td>
    </tr>
  </table>

  <!-- ===== item grid: BRD 2.2.2 (purchase) + 2.2.1 (store receiving) ===== -->
  <table class="g">
    <colgroup>
      <col style="width:3.5%">
      <col style="width:17%">
      <col style="width:5.5%">
      <col style="width:7.5%">
      <col style="width:8%">
      <col style="width:7.5%">
      <col style="width:8%">
      <col style="width:6.5%">
      <col style="width:11%">
      <col style="width:9%">
      <col style="width:8%">
      <col style="width:8.5%">
    </colgroup>
    <thead>
      <tr><th class="sec" colspan="12" style="text-align:left;">Item Details</th></tr>
      <tr>
        <th>Sr.</th>
        <th style="text-align:left;">Item</th>
        <th>UOM</th>
        <th>Order Qty</th>
        <th>Prev. Recd</th>
        <th>Pending</th>
        <th>Received</th>
        <th>Excess</th>
        <th>Target Location</th>
        <th>Batch</th>
        <th>Mfg</th>
        <th>Expiry</th>
      </tr>
    </thead>
    {% set _pend = namespace(total=0) %}
    {% for row in doc.items %}
    {# A line split by batch / MRP prints its ordered, previously received and pending once,
       on its own row, from what all its splits received together. #}
    {% set _split = frappe.utils.cint(row.is_split_row) %}
    {% set _recd = (doc.items | selectattr("split_group", "equalto", row.split_group) | map(attribute="received_qty") | sum) if row.split_group else row.received_qty %}
    {# Pending = ordered - received before - received on this inward (never below 0). #}
    {% set _left = frappe.utils.flt(row.order_qty) - frappe.utils.flt(row.previously_received_qty) - frappe.utils.flt(_recd) %}
    {% set _left = _left if _left > 0 else 0 %}
    {% if not _split %}{% set _pend.total = _pend.total + _left %}{% endif %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td>
        <span class="b">{{ txt(row.item_code) }}</span>{% if _split %} <span class="tag">SPLIT</span>{% endif %}
        {% if row.item_name and row.item_name != row.item_code and not _split %}
        <div class="sub">{{ row.item_name }}</div>{% endif %}
        {% if row.usp or row.mrp %}
        <div class="sub">
          {% if row.usp %}USP: {{ row.usp }}{% endif %}
          {% if row.mrp %}{% if row.usp %} &middot; {% endif %}MRP: {{ num(row.mrp) }}{% endif %}
        </div>{% endif %}
        {% if frappe.utils.flt(row.purchase_rate) and frappe.utils.flt(row.purchase_rate) != frappe.utils.flt(row.rate) %}
        <div class="sub">Rate: {{ num(row.purchase_rate) }} (PO {{ num(row.rate) }})</div>{% endif %}
      </td>
      <td class="c">{{ txt(row.uom) }}</td>
      {% if _split %}
      <td class="c mut" colspan="3">split of the line above</td>
      {% else %}
      <td class="r">{{ num(row.order_qty) }}</td>
      <td class="r">{{ num(row.previously_received_qty) }}</td>
      <td class="r">{{ num(_left) }}</td>
      {% endif %}
      <td class="r b">{{ num(row.received_qty) }}</td>
      <td class="r{% if frappe.utils.flt(row.excess_qty) > 0 %} warn{% endif %}">{{ num(row.excess_qty) }}</td>
      <td>{{ txt(row.target_warehouse) }}</td>
      <td>{{ txt(row.batch_no) }}{% if frappe.utils.cint(row.quarantine) %}<span class="tag">QRTN</span>{% endif %}</td>
      <td class="c">{{ dte(row.manufacturing_date) }}</td>
      <td class="c">{{ dte(row.expiry_date) }}</td>
    </tr>
    {% endfor %}
    {% if not doc.items %}
    <tr><td colspan="12" class="c mut">No items recorded on this Purchase Inward.</td></tr>
    {% endif %}
    <tr class="tot">
      <td colspan="3" class="r">Total ({{ frappe.utils.cint(doc.total_items) }} items)</td>
      <td class="r">{{ num(doc.total_order_qty) }}</td>
      <td class="r">{{ num(doc.total_previously_received_qty) }}</td>
      <td class="r">{{ num(_pend.total) }}</td>
      <td class="r">{{ num(doc.total_received_qty) }}</td>
      <td class="r{% if frappe.utils.flt(doc.total_excess_qty) > 0 %} warn{% endif %}">{{ num(doc.total_excess_qty) }}</td>
      <td colspan="4"></td>
    </tr>
  </table>

  <!-- ===== item-level remarks, only when something was written ===== -->
  {% set _ns = namespace(item_remarks=false, quarantine=false) %}
  {% for row in doc.items %}
    {% if row.remarks %}{% set _ns.item_remarks = true %}{% endif %}
    {% if frappe.utils.cint(row.quarantine) %}{% set _ns.quarantine = true %}{% endif %}
  {% endfor %}
  {% if _ns.item_remarks %}
  <table class="g avoid">
    <colgroup><col style="width:5%"><col style="width:25%"><col style="width:70%"></colgroup>
    <tr><td class="sec" colspan="3">Item Remarks</td></tr>
    {% for row in doc.items %}{% if row.remarks %}
    <tr>
      <td class="c">{{ row.idx }}</td>
      <td>{{ txt(row.item_code) }}</td>
      <td>{{ row.remarks }}</td>
    </tr>
    {% endif %}{% endfor %}
  </table>
  {% endif %}

  {% if _ns.quarantine %}
  <table class="g avoid">
    <colgroup><col style="width:5%"><col style="width:20%"><col style="width:15%"><col style="width:60%"></colgroup>
    <tr><td class="sec" colspan="4">Quarantine</td></tr>
    <tr><th>Sr.</th><th style="text-align:left;">Item</th><th>Status</th><th style="text-align:left;">Reason</th></tr>
    {% for row in doc.items %}{% if frappe.utils.cint(row.quarantine) %}
    <tr>
      <td class="c">{{ row.idx }}</td>
      <td>{{ txt(row.item_code) }}</td>
      <td class="c">{{ txt(row.quarantine_status) }}</td>
      <td>{{ txt(row.quarantine_reason) }}</td>
    </tr>
    {% endif %}{% endfor %}
  </table>
  {% endif %}

  <!-- ===== remarks ===== -->
  <!-- Box heights sit on a div, not the cell: the two print engines measure a cell's height differently. -->
  <table class="avoid">
    <colgroup><col style="width:50%"><col style="width:50%"></colgroup>
    <tr><td class="sec" colspan="2">Remarks</td></tr>
    <tr>
      <th style="text-align:left;">Purchase Remarks</th>
      <th style="text-align:left;">Receiving Remarks (Store)</th>
    </tr>
    <tr>
      <td><div style="min-height:29px;">{{ txt(doc.remarks) }}</div></td>
      <td><div style="min-height:29px;">{{ txt(doc.receiving_remarks) }}</div></td>
    </tr>
  </table>

  {% if doc.dispute_attachments %}
  <table class="g avoid">
    <colgroup><col style="width:5%"><col style="width:15%"><col style="width:45%"><col style="width:20%"><col style="width:15%"></colgroup>
    <tr><td class="sec" colspan="5">Photos &amp; Videos (Discrepancies / Disputes)</td></tr>
    <tr><th>Sr.</th><th>Kind</th><th style="text-align:left;">Description</th><th>Uploaded By</th><th>Uploaded On</th></tr>
    {% for row in doc.dispute_attachments %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td class="c">{{ txt(row.kind) }}</td>
      <td>{{ txt(row.description) }}</td>
      <td class="c">{{ who(row.uploaded_by) }}</td>
      <td class="c">{{ dtm(row.uploaded_on) }}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  <!-- ===== signatures ===== -->
  <table class="avoid">
    <colgroup><col style="width:50%"><col style="width:50%"></colgroup>
    <tr><th>Purchase Team</th><th>Store Team</th></tr>
    <tr>
      <td>
        Prepared By: <span class="b">{{ who(doc.owner) }}</span>
        <div class="sub">On {{ dtm(doc.inward_datetime) }}</div>
        <div class="sign"></div>
        <div class="sub">Signature</div>
      </td>
      <td>
        Received By: <span class="b">{{ who(doc.received_by) }}</span>
        <div class="sub">On {{ dtm(doc.receiving_datetime or doc.actual_arrival_datetime) }}</div>
        <div class="sign"></div>
        <div class="sub">Signature</div>
      </td>
    </tr>
  </table>

</div>
"""

# Verdict shown beside each planned/actual pair so the Store verification is auditable.
_VSTAT_MACRO = r"""
{%- macro vstat(planned, actual) -%}
{%- if not actual -%}<span class="mut">Not recorded</span>
{%- elif planned and (actual|string|trim) == (planned|string|trim) -%}Matches PO
{%- else -%}<span class="warn">Corrected</span>
{%- endif -%}
{%- endmacro -%}
"""

_INWARD_HTML = (
	_MACROS + _VSTAT_MACRO + _INWARD_HTML_RAW.replace("__INWARD_TYPES__", _INWARD_TYPE_MAP)
)


# --------------------------------------------------------------------------- 312

# Every inspection section is wrapped in a truthiness test on its child table, per the
# BRD 4 note that inspections run in parallel and independently: a section with no rows
# was not applicable to this inward and must not print an empty grid.
_QC_HTML_RAW = r"""
<style>
  .qcr { font-family: 'Alpinos Print Sans', Arial, Helvetica, sans-serif; color: #000; font-size: 10px; line-height: 14px; }
  .qcr table { border-collapse: collapse; width: 100%; table-layout: fixed;
      margin-bottom: 9px; font-size: 10px; line-height: 14px; }
  .qcr table td, .qcr table th { border: 1px solid #000; padding: 4px 5px !important;
      word-wrap: break-word; overflow: hidden; }
  .qcr table.g td { padding: 3px 4px !important; font-size: 9px; line-height: 13px; }
  .qcr table.g th { padding: 3px 4px !important; font-size: 8px; line-height: 11px; }
  .qcr th { background: #ececec; font-size: 9px; line-height: 13px; text-transform: uppercase; text-align: center;
      font-weight: bold; }
  .qcr .sec { background: #d9d9d9; font-weight: bold; text-transform: uppercase; font-size: 10px; line-height: 14px;
      letter-spacing: 1px; }
  .qcr .lbl { background: #f6f6f6; font-weight: bold; }
  .qcr .c { text-align: center; }
  .qcr .r { text-align: right; }
  .qcr .b { font-weight: bold; }
  .qcr .mut { color: #666; }
  .qcr .sub { font-size: 9px; line-height: 13px; color: #555; font-weight: normal; }
  .qcr .warn { color: #a30000; font-weight: bold; }
  .qcr .ok { color: #17632a; font-weight: bold; }
  .qcr .tot td { background: #f0f0f0; font-weight: bold; }
  .qcr .title { font-size: 17px; line-height: 24px; font-weight: bold; text-align: center; letter-spacing: 2px; }
  .qcr .subtitle { text-align: center; font-size: 10px; line-height: 14px; color: #555; margin: 2px 0 8px; }
  .qcr .avoid { page-break-inside: avoid; }
  .qcr .sign { height: 40px; border-bottom: 1px solid #666; margin: 8px 0 3px; }
  .qcr .note { font-size: 9px; line-height: 13px; color: #666; margin: -4px 0 9px; }
  .qcr .tag { font-size: 8px; line-height: 11px; border: 1px solid #a30000; color: #a30000; padding: 0 2px;
      margin-left: 3px; }
  /* dates carry hyphens, which are break opportunities; keep each fragment whole */
  .qcr .nb { white-space: nowrap; }
</style>
{% set _inward_types = __INWARD_TYPES__ %}
{% set _rejected = "__QC_REJECTED__" %}
{% set _approved = "__QC_APPROVED__" %}
{% set _damaged = "__CONDITION_DAMAGED__" %}
<div class="qcr">

  <div class="title">QC INSPECTION REPORT</div>
  <div class="subtitle">{{ doc.name or "" }}{% if doc.company %} &middot; {{ doc.company }}{% endif %}</div>

  <!-- ===== BRD 4.1.1 Purchase Inward Information (read only) ===== -->
  <table class="avoid">
    <colgroup><col style="width:20%"><col style="width:30%"><col style="width:20%"><col style="width:30%"></colgroup>
    <tr><td class="sec" colspan="4">Purchase Inward Information</td></tr>
    <tr>
      <td class="lbl">QC ID</td><td class="b">{{ txt(doc.name) }}</td>
      <td class="lbl">Purchase Inward ID</td><td class="b">{{ txt(doc.purchase_inward) }}</td>
    </tr>
    <tr>
      <td class="lbl">Vendor</td>
      <td>{{ txt(doc.supplier_name or doc.supplier) }}
        {% if doc.supplier and doc.supplier_name and doc.supplier != doc.supplier_name %}
        <div class="sub">{{ doc.supplier }}</div>{% endif %}</td>
      <td class="lbl">Supplier Order No.</td><td>{{ txt(doc.supplier_order_no) }}</td>
    </tr>
    <tr>
      <td class="lbl">Invoice Number</td><td>{{ txt(doc.invoice_number) }}</td>
      <td class="lbl">Inward Type</td>
      <td>{{ _inward_types.get(doc.inward_type, doc.inward_type) if doc.inward_type else "-" }}</td>
    </tr>
    <tr>
      <td class="lbl">Received Quantity</td><td class="b">{{ num(doc.received_qty) }}</td>
      <td class="lbl">Inspection Date</td><td>{{ dtm(doc.inspection_date) }}</td>
    </tr>
    <tr>
      <td class="lbl">Inspector</td><td>{{ who(doc.inspector) }}</td>
      <td class="lbl">Current Status</td><td class="b">{{ txt(doc.qc_status) }}</td>
    </tr>
    <tr>
      <td class="lbl">QC SLA</td>
      <td>{{ dtm(doc.sla_start) }} &rarr; {{ dtm(doc.sla_due) }}</td>
      <td class="lbl">SLA Breached</td>
      <td class="{% if frappe.utils.cint(doc.sla_breached) %}warn{% endif %}">{{ yn(doc.sla_breached) }}</td>
    </tr>
    {% if doc.purchase_receipt or doc.debit_note %}
    <tr>
      <td class="lbl">Linked Documents</td>
      <td colspan="3">
        {% if doc.purchase_receipt %}GRN: {{ doc.purchase_receipt }}{% endif %}
        {% if doc.debit_note %}{% if doc.purchase_receipt %} &middot; {% endif %}Debit Note: {{ doc.debit_note }}{% endif %}
      </td>
    </tr>
    {% endif %}
  </table>

  <!-- ===== BRD 4.1.2 Vehicle Inspection ===== -->
  {% if doc.vehicle_inspection %}
  <table class="g avoid">
    <colgroup>
      <col style="width:5%"><col style="width:16%"><col style="width:11%"><col style="width:8%">
      <col style="width:27%"><col style="width:7%"><col style="width:26%">
    </colgroup>
    <tr><td class="sec" colspan="7">Vehicle Inspection
      <span class="sub">({{ "Complete" if frappe.utils.cint(doc.vehicle_inspection_done) else "Incomplete" }})</span></td></tr>
    <tr>
      <th>Sr.</th><th>Vehicle Number</th><th>Condition</th><th>Damage</th>
      <th style="text-align:left;">Damage Reason</th><th>Attach</th><th style="text-align:left;">Inspector Remarks</th>
    </tr>
    {% for row in doc.vehicle_inspection %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td class="c">{{ txt(row.vehicle_no) }}</td>
      <td class="c{% if row.vehicle_condition == _damaged %} warn{% endif %}">{{ txt(row.vehicle_condition) }}</td>
      <td class="c{% if frappe.utils.cint(row.vehicle_damage) %} warn{% endif %}">{{ yn(row.vehicle_damage) }}</td>
      <td>{{ txt(row.damage_reason) }}</td>
      <td class="c">{{ has(row.attachment) }}</td>
      <td>{{ txt(row.inspector_remarks) }}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  <!-- ===== BRD 4.1.3 Material Inspection ===== -->
  {% if doc.material_inspection %}
  <table class="g avoid">
    <colgroup>
      <col style="width:5%"><col style="width:22%"><col style="width:11%"><col style="width:8%">
      <col style="width:9%"><col style="width:23%"><col style="width:22%">
    </colgroup>
    <tr><td class="sec" colspan="7">Material Inspection
      <span class="sub">({{ "Complete" if frappe.utils.cint(doc.material_inspection_done) else "Incomplete" }})</span></td></tr>
    <tr>
      <th>Sr.</th><th style="text-align:left;">Item</th><th>Condition</th><th>Damage</th>
      <th>Damaged Qty</th><th style="text-align:left;">Damage Reason</th><th style="text-align:left;">Inspector Remarks</th>
    </tr>
    {% for row in doc.material_inspection %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td><span class="b">{{ txt(row.item_code) }}</span>
        {% if row.item_name and row.item_name != row.item_code %}
        <div class="sub">{{ row.item_name }}</div>{% endif %}</td>
      <td class="c{% if row.material_condition == _damaged %} warn{% endif %}">{{ txt(row.material_condition) }}</td>
      <td class="c{% if frappe.utils.cint(row.material_damage) %} warn{% endif %}">{{ yn(row.material_damage) }}</td>
      <td class="r">{{ num(row.damaged_qty) }}</td>
      <td>{{ txt(row.damage_reason) }}</td>
      <td>{{ txt(row.inspector_remarks) }}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  <!-- ===== BRD 4.1.4 Packaging / Box Inspection ===== -->
  {% if doc.packaging_inspection %}
  <table class="g avoid">
    <colgroup>
      <col style="width:5%"><col style="width:21%"><col style="width:10%"><col style="width:8%">
      <col style="width:9%"><col style="width:22%"><col style="width:6%"><col style="width:19%">
    </colgroup>
    <tr><td class="sec" colspan="8">Packaging / Box Inspection
      <span class="sub">({{ "Complete" if frappe.utils.cint(doc.packaging_inspection_done) else "Incomplete" }})</span></td></tr>
    <tr>
      <th>Sr.</th><th style="text-align:left;">Item</th><th>Condition</th><th>Damage</th>
      <th>Damaged Qty</th><th style="text-align:left;">Damage Reason</th><th>Attach</th>
      <th style="text-align:left;">Inspector Remarks</th>
    </tr>
    {% for row in doc.packaging_inspection %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td><span class="b">{{ txt(row.item_code) }}</span>
        {% if row.item_name and row.item_name != row.item_code %}
        <div class="sub">{{ row.item_name }}</div>{% endif %}</td>
      <td class="c{% if row.packaging_condition == _damaged %} warn{% endif %}">{{ txt(row.packaging_condition) }}</td>
      <td class="c{% if frappe.utils.cint(row.packaging_damage) %} warn{% endif %}">{{ yn(row.packaging_damage) }}</td>
      <td class="r">{{ num(row.damaged_qty) }}</td>
      <td>{{ txt(row.damage_reason) }}</td>
      <td class="c">{{ has(row.attachment) }}</td>
      <td>{{ txt(row.inspector_remarks) }}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  <!-- ===== BRD 4.1.5 Sample Testing ===== -->
  {% if doc.sample_testing %}
  <table class="g avoid">
    <colgroup>
      <col style="width:4%"><col style="width:17%"><col style="width:12%"><col style="width:14%">
      <col style="width:9%"><col style="width:7%"><col style="width:14%"><col style="width:23%">
    </colgroup>
    <tr><td class="sec" colspan="8">Sample Testing
      <span class="sub">({{ "Complete" if frappe.utils.cint(doc.sample_testing_done) else "Incomplete" }})</span></td></tr>
    <tr>
      <th>Sr.</th><th style="text-align:left;">SKU</th><th>Supplier Batch</th><th>Internal Batch</th>
      <th>Sample Qty</th><th>UOM</th><th>RMID / PMID</th><th style="text-align:left;">Remarks</th>
    </tr>
    {% for row in doc.sample_testing %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td><span class="b">{{ txt(row.item_code) }}</span>
        {% if row.item_name and row.item_name != row.item_code %}
        <div class="sub">{{ row.item_name }}</div>{% endif %}</td>
      <td class="c">{{ txt(row.supplier_batch_no) }}</td>
      <td class="c">{{ txt(row.internal_batch_no) }}</td>
      <td class="r">{{ num(row.sample_qty) }}</td>
      <td class="c">{{ txt(row.uom) }}</td>
      <td class="c">{{ txt(row.sample_id) }}</td>
      <td>{{ txt(row.remarks) }}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  <!-- ===== BRD 4.1.6 Control Sample ===== -->
  {% if doc.control_sample %}
  <table class="g avoid">
    <colgroup>
      <col style="width:4%"><col style="width:7%"><col style="width:18%"><col style="width:13%">
      <col style="width:9%"><col style="width:16%"><col style="width:11%"><col style="width:22%">
    </colgroup>
    <tr><td class="sec" colspan="8">Control Sample</td></tr>
    <tr>
      <th>Sr.</th><th>Taken</th><th style="text-align:left;">SKU</th><th>Batch</th>
      <th>Qty</th><th>Storage Location</th><th>Retain Until</th><th style="text-align:left;">Remarks</th>
    </tr>
    {% for row in doc.control_sample %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td class="c">{{ yn(row.control_sample_taken) }}</td>
      <td><span class="b">{{ txt(row.item_code) }}</span>
        {% if row.item_name and row.item_name != row.item_code %}
        <div class="sub">{{ row.item_name }}</div>{% endif %}</td>
      <td class="c">{{ txt(row.batch_no) }}</td>
      <td class="r">{{ num(row.control_sample_qty) }}</td>
      <td>{{ txt(row.storage_location) }}</td>
      <td class="c">{{ dte(row.retention_until) }}</td>
      <td>{{ txt(row.remarks) }}</td>
    </tr>
    {% endfor %}
  </table>
  {% endif %}

  {% set _ns = namespace(skipped="") %}
  {% if not doc.vehicle_inspection %}{% set _ns.skipped = _ns.skipped + "Vehicle, " %}{% endif %}
  {% if not doc.material_inspection %}{% set _ns.skipped = _ns.skipped + "Material, " %}{% endif %}
  {% if not doc.packaging_inspection %}{% set _ns.skipped = _ns.skipped + "Packaging, " %}{% endif %}
  {% if not doc.sample_testing %}{% set _ns.skipped = _ns.skipped + "Sample Testing, " %}{% endif %}
  {% if not doc.control_sample %}{% set _ns.skipped = _ns.skipped + "Control Sample, " %}{% endif %}
  {% if _ns.skipped %}
  <div class="note">No inspection recorded for: {{ _ns.skipped[:-2] }}.</div>
  {% endif %}

  <!-- ===== BRD 4.6 QC Decision ===== -->
  <table class="g">
    <colgroup>
      <col style="width:4%"><col style="width:20%"><col style="width:6%"><col style="width:9%">
      <col style="width:8%"><col style="width:8%"><col style="width:9%"><col style="width:9%">
      <col style="width:12%"><col style="width:15%">
    </colgroup>
    <thead>
      <tr><th class="sec" colspan="10" style="text-align:left;">QC Decision</th></tr>
      <tr>
        <th>Sr.</th><th style="text-align:left;">Item</th><th>UOM</th><th>Received</th>
        <th>Sample</th><th>Control</th><th>Approved</th><th>Rejected</th>
        <th>QC Result</th><th style="text-align:left;">Rejection Reason</th>
      </tr>
    </thead>
    {% for row in doc.items %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td>
        <span class="b">{{ txt(row.item_code) }}</span>
        {% if row.item_name and row.item_name != row.item_code %}
        <div class="sub">{{ row.item_name }}</div>{% endif %}
        {% if row.internal_batch_no or row.manufacturing_date or row.expiry_date or row.target_warehouse %}
        <div class="sub">
          {% if row.internal_batch_no %}<span class="nb">Batch: {{ row.internal_batch_no }}</span>{% endif %}
          {% if row.manufacturing_date %} &middot; <span class="nb">Mfg: {{ dte(row.manufacturing_date) }}</span>{% endif %}
          {% if row.expiry_date %} &middot; <span class="nb">Exp: {{ dte(row.expiry_date) }}</span>{% endif %}
          {% if row.target_warehouse %} &middot; To: {{ row.target_warehouse }}{% endif %}
        </div>{% endif %}
        {% if frappe.utils.cint(row.quarantine) %}<span class="tag">QRTN</span>{% endif %}
      </td>
      <td class="c">{{ txt(row.uom) }}</td>
      <td class="r b">{{ num(row.received_qty) }}</td>
      <td class="r">{{ num(row.sample_qty) }}</td>
      <td class="r">{{ num(row.control_sample_qty) }}</td>
      <td class="r">{{ num(row.approved_qty) }}</td>
      <td class="r{% if frappe.utils.flt(row.rejected_qty) > 0 %} warn{% endif %}">{{ num(row.rejected_qty) }}</td>
      <td class="c{% if row.qc_result == _rejected %} warn{% elif row.qc_result == _approved %} ok{% endif %}">{{ txt(row.qc_result) }}</td>
      <td>{{ txt(row.rejection_reason) }}</td>
    </tr>
    {% endfor %}
    {% if not doc.items %}
    <tr><td colspan="10" class="c mut">No item-wise QC decision recorded.</td></tr>
    {% endif %}
    <tr class="tot">
      <td colspan="3" class="r">Total</td>
      <td class="r">{{ num(doc.total_received_qty) }}</td>
      <td class="r">{{ num(doc.total_sample_qty) }}</td>
      <td class="r">{{ num(doc.total_control_sample_qty) }}</td>
      <td class="r">{{ num(doc.total_approved_qty) }}</td>
      <td class="r{% if frappe.utils.flt(doc.total_rejected_qty) > 0 %} warn{% endif %}">{{ num(doc.total_rejected_qty) }}</td>
      <td colspan="2" class="c">QC Result:
        <span class="{% if doc.qc_result == _rejected %}warn{% elif doc.qc_result == _approved %}ok{% endif %}">{{ txt(doc.qc_result) }}</span>
      </td>
    </tr>
  </table>
  <div class="note">QC Result is derived by the system from Approved and Rejected quantity against the received quantity (BRD 4.6.2).</div>

  <!-- ===== remarks ===== -->
  <table class="avoid">
    <colgroup><col style="width:22%"><col style="width:78%"></colgroup>
    <tr><td class="sec" colspan="2">Remarks</td></tr>
    <tr><td class="lbl">Rejection Reason</td><td><div style="min-height:21px;">{{ txt(doc.rejection_reason) }}</div></td></tr>
    <tr><td class="lbl">Final QC Remarks</td><td><div style="min-height:21px;">{{ txt(doc.final_qc_remarks) }}</div></td></tr>
    <tr><td class="lbl">Overall Remarks</td><td><div style="min-height:21px;">{{ txt(doc.overall_remarks) }}</div></td></tr>
  </table>

  <!-- ===== signatures ===== -->
  <table class="avoid">
    <colgroup><col style="width:50%"><col style="width:50%"></colgroup>
    <tr><th>QC Inspector</th><th>QC Manager</th></tr>
    <tr>
      <td>
        Inspected By: <span class="b">{{ who(doc.inspector) }}</span>
        <div class="sub">On {{ dtm(doc.inspection_date) }}</div>
        <div class="sign"></div>
        <div class="sub">Signature</div>
      </td>
      <td>
        Approved By:
        <div class="sub">&nbsp;</div>
        <div class="sign"></div>
        <div class="sub">Signature</div>
      </td>
    </tr>
  </table>

</div>
"""

_QC_HTML = (
	_MACROS
	+ _QC_HTML_RAW.replace("__INWARD_TYPES__", _INWARD_TYPE_MAP)
	.replace("__QC_REJECTED__", C.QC_RESULT_REJECTED)
	.replace("__QC_APPROVED__", C.QC_RESULT_APPROVED)
	.replace("__CONDITION_DAMAGED__", C.CONDITION_DAMAGED)
)


# ------------------------------------------------------------------------- 4.1.5

# BRD 4.1.5 wants a sticker generated against the RMID / PMID that purchase_qc mints for
# every sample row (BR-QC-14); the id was minted but nothing ever printed it, so a drawn
# sample reached the lab unlabelled. The BRD says "Sticker format will be defined
# separately", so this prints one plain bordered block per sample id at whatever page size
# the Print Settings already use — no label stationery is invented here. Rows without a
# sample id (a draft QC) print the reason instead of a blank page.
# One sample sticker, 100 x 75 mm, laid out like the shared label. Shared by the per-row
# Print button on the QC screen (render_sample_sticker) and the QC Sample Sticker format.
STICKER_SIZE = "100mm 75mm"
_STICKER_CSS = """
<style>
  @page { size: 100mm 75mm; margin: 0; }
  html, body { margin: 0; padding: 0; }
  .qsk-label { width: 100mm; height: 75mm; padding: 3mm; box-sizing: border-box;
      page-break-after: always; overflow: hidden;
      font-family: Arial, Helvetica, sans-serif; color: #000; font-size: 11px; }
  .qsk-label:last-child { page-break-after: auto; }
  .qsk-label table { border-collapse: collapse; width: 100%; height: 100%; table-layout: fixed; }
  .qsk-label td { border: 1px solid #000; padding: 0 6px; word-wrap: break-word; text-transform: uppercase; }
  .qsk-label td.l { text-align: center; width: 45%; }
  .qsk-label td.f { text-align: center; }
  /* FG sticker: SKU banner on top, item / batch / dates on the left, sample qty large on the right. */
  .fgk-label { width: 100mm; height: 75mm; padding: 3mm; box-sizing: border-box;
      page-break-after: always; overflow: hidden;
      font-family: Arial, Helvetica, sans-serif; color: #000; }
  .fgk-label:last-child { page-break-after: auto; }
  .fgk-top { height: 12mm; line-height: 12mm; text-align: center; font-weight: bold; font-size: 20px;
      font-family: "Times New Roman", Times, serif; border: 1px solid #000; background: #efe9b8;
      white-space: nowrap; overflow: hidden; }
  .fgk-label table { border-collapse: collapse; width: 100%; height: 53mm; table-layout: fixed; margin-top: 1.5mm; }
  .fgk-label td { border: 1px solid #000; padding: 1mm 2mm; text-align: center; vertical-align: middle;
      word-wrap: break-word; }
  .fgk-label td.n { font-weight: bold; font-size: 15px; line-height: 17px; }
  .fgk-label td.k { font-weight: bold; font-size: 12px; line-height: 14px; width: 17mm; text-transform: uppercase; }
  .fgk-label td.v { font-size: 13px; font-weight: bold; }
  .fgk-label td.q { font-weight: bold; font-size: 50px; line-height: 52px; width: 47%; }
</style>
"""
_STICKER_LABEL = """
<div class="qsk-label"><table>
  <tr><td class="l">Purchase</td><td>{{ s.supplier or "-" }}</td></tr>
  <tr><td class="l">SKU Code</td><td>{{ s.sku or "-" }}</td></tr>
  <tr><td class="l">Inward Date</td><td>{{ frappe.utils.formatdate(s.inward_date, "dd/MM/yyyy") if s.inward_date else "-" }}</td></tr>
  <tr><td class="l">Mfg. Date</td><td>{{ frappe.utils.formatdate(s.mfg, "dd/MM/yyyy") if s.mfg else "-" }}</td></tr>
  <tr><td class="l">Exp. Date</td><td>{{ frappe.utils.formatdate(s.exp, "dd/MM/yyyy") if s.exp else "-" }}</td></tr>
  <tr><td class="l">MID / RMID</td><td>{{ s.sid or "-" }}</td></tr>
  <tr><td class="l">Qty.</td><td>{{ ("%g"|format(s.qty) ~ " " ~ (s.uom or "")) if s.qty else "" }}</td></tr>
  <tr><td class="f" colspan="2">Allergen</td></tr>
</table></div>
"""


# FG sample sticker, same 100 x 75 mm. Banner = SKU; then item name, Batch Code (the supplier
# batch for now), Mfg / Expiry on the left; the sample quantity with (S) on the right.
_FG_STICKER_LABEL = """
<div class="fgk-label">
  <div class="fgk-top">{{ f.sku or "-" }}</div>
  <table>
    <colgroup><col style="width:17mm"><col><col style="width:47%"></colgroup>
    <tr><td class="n" colspan="2">{{ f.name or f.sku or "-" }}</td>
      <td class="q" rowspan="4">{{ ("%g"|format(f.qty) if f.qty else "-") }}(S)</td></tr>
    <tr><td class="k">Batch Code</td><td class="v">{{ f.batch or "-" }}</td></tr>
    <tr><td class="k">Mfg. Date</td><td class="v">{{ frappe.utils.formatdate(f.mfg, "dd/MM/yyyy") if f.mfg else "-" }}</td></tr>
    <tr><td class="k">Expiry Date</td><td class="v">{{ frappe.utils.formatdate(f.exp, "dd/MM/yyyy") if f.exp else "-" }}</td></tr>
  </table>
</div>
"""


def sticker_kind(item_code):
	"""'FG' for a finished-good item, else '' -- which sample sticker the item gets.

	RM / PM items (and anything unclassified) keep the RMID / PMID sticker. Also a Jinja
	method (hooks.jinja), so the QC Sample Sticker print format can ask the same question.
	"""
	from alpinos.production import material_type as MT

	return "FG" if item_code and MT.item_type(item_code) == "FG" else ""


def render_sample_sticker(s):
	"""A standalone page holding one sticker (dict keys as in _STICKER_LABEL, or _FG_STICKER_LABEL
	when s["kind"] == "FG")."""
	if s.get("kind") == "FG":
		body = frappe.render_template(_FG_STICKER_LABEL, {"f": frappe._dict(s)})
		title = s.get("sku") or "Sample Sticker"
	else:
		body = frappe.render_template(_STICKER_LABEL, {"s": frappe._dict(s)})
		title = s.get("sid") or "Sample Sticker"
	return "<!doctype html><html><head><meta charset=utf-8><title>%s</title>%s</head><body>%s</body></html>" % (
		frappe.utils.escape_html(title), _STICKER_CSS, body)


_STICKER_HTML = _STICKER_CSS + r"""
{% set _only = (frappe.form_dict.get("row") or "") %}
{% set _inward = frappe.db.get_value("Purchase Inward", doc.purchase_inward, ["inward_datetime", "supplier_name"], as_dict=True) if doc.purchase_inward else None %}
{% set _ns = namespace(printed=0) %}
{% for row in doc.sample_testing or [] %}
{% if row.sample_id and (not _only or row.name == _only) %}
{% set _ns.printed = _ns.printed + 1 %}
{% set _line = namespace(mfg=None, exp=None, qty=None, uom=None, batch=None) %}
{% for l in doc.items or [] %}
{% if (row.qc_item and l.name == row.qc_item) or (not row.qc_item and l.item_code == row.item_code and not _line.mfg) %}
{% set _line.mfg = l.manufacturing_date %}{% set _line.exp = l.expiry_date %}{% set _line.qty = l.received_qty %}{% set _line.uom = l.uom %}{% set _line.batch = l.supplier_batch_no %}
{% endif %}
{% endfor %}
{% if sticker_kind(row.item_code) == "FG" %}
{% set f = {"sku": row.item_code, "name": frappe.db.get_value("Item", row.item_code, "item_name"),
    "batch": row.supplier_batch_no or _line.batch, "mfg": _line.mfg, "exp": _line.exp,
    "qty": frappe.utils.flt(row.sample_qty, 3)} %}
""" + _FG_STICKER_LABEL + r"""
{% else %}
{% set s = {"supplier": doc.supplier_name or (_inward.supplier_name if _inward else None) or doc.supplier,
    "sku": row.item_code, "inward_date": _inward.inward_datetime if _inward else None,
    "mfg": _line.mfg, "exp": _line.exp, "sid": row.sample_id,
    "qty": frappe.utils.flt(row.sample_qty, 3), "uom": row.uom or _line.uom} %}
""" + _STICKER_LABEL + r"""
{% endif %}
{% endif %}
{% endfor %}
{% if not _ns.printed %}<div style="font-size:10px;">No sample sticker to print.</div>{% endif %}
"""


# ------------------------------------------------------------------ upsert ---


def _upsert_print_format(name, doc_type, html, page_size="A4"):
	"""Idempotently (re)create one custom Jinja print format.

	Every format starts with print_fonts.page_head: the same font and page margins for the
	browser's Print and the downloaded PDF, so the two come out the same on paper.

	`custom_format` and `disabled` stay ints and `standard` stays the string "No" so
	the diff below matches what the DB stores and the format is not re-saved on every
	migrate.
	"""
	if not frappe.db.exists("DocType", doc_type):
		frappe.logger("alpinos").info(
			"Skipped '%s' print format: DocType %s is not installed." % (name, doc_type)
		)
		return

	fields = {
		"doc_type": doc_type,
		"print_format_type": "Jinja",
		"custom_format": 1,
		"standard": "No",
		"disabled": 0,
		"html": print_fonts.page_head(page_size) + html,
	}
	if frappe.db.exists("Print Format", name):
		pf = frappe.get_doc("Print Format", name)
		changed = False
		for k, v in fields.items():
			if pf.get(k) != v:
				pf.set(k, v)
				changed = True
		if changed:
			pf.save(ignore_permissions=True)
			frappe.logger("alpinos").info("Updated '%s' print format." % name)
	else:
		pf = frappe.get_doc({"doctype": "Print Format", "name": name, **fields})
		pf.insert(ignore_permissions=True)
		frappe.logger("alpinos").info("Created '%s' print format." % name)


def setup_purchase_inward_print_format():
	"""Task 296 — the 'Purchase Inward' print format on Purchase Inward."""
	_upsert_print_format(INWARD_PF_NAME, INWARD_DOC_TYPE, _INWARD_HTML)


def setup_qc_inspection_print_format():
	"""Task 312 — the 'QC Inspection Report' print format on Purchase QC (BR-QC-16)."""
	_upsert_print_format(QC_PF_NAME, QC_DOC_TYPE, _QC_HTML)


def setup_qc_sample_sticker_print_format():
	"""BRD 4.1.5 — the sample sticker printed against the RMID / PMID (BR-QC-14)."""
	_upsert_print_format(STICKER_PF_NAME, STICKER_DOC_TYPE, _STICKER_HTML, page_size=STICKER_SIZE)


# --------------------------------------------------------------------------- GRN

GRN_PF_NAME = "GRN"
GRN_DOC_TYPE = "Purchase Receipt"

# BRD 5.2 in printed form, laid out like the Purchase Invoice / PO prints: what was
# received, what QC accepted and rejected, its value with GST per line, and who finally
# submitted it.
_GRN_HTML_RAW = r"""
{%- macro money(v) -%}{{ frappe.utils.fmt_money(frappe.utils.flt(v), currency=doc.currency) }}{%- endmacro -%}
{%- set ds = frappe.utils.cint(doc.docstatus) -%}
{#- A Purchase Receipt has no bill_no / bill_date: the supplier's invoice is recorded on
    the Purchase Inward this GRN was made from. -#}
{%- set inw = frappe.db.get_value("Purchase Inward", doc.custom_purchase_inward, ["invoice_number", "invoice_date"], as_dict=True) if doc.custom_purchase_inward else None -%}
{%- set sup_inv_no = (inw.invoice_number if inw else None) or doc.supplier_delivery_note -%}
{%- set sup_inv_date = inw.invoice_date if inw else None -%}
{%- set orders = [] -%}
{%- for row in doc.items -%}{%- if row.purchase_order and row.purchase_order not in orders -%}{%- set _ = orders.append(row.purchase_order) -%}{%- endif -%}{%- endfor -%}
<style>
  .piw { font-family: 'Alpinos Print Sans', Arial, Helvetica, sans-serif; color: #000; font-size: 10px; line-height: 14px; }
  .piw table { border-collapse: collapse; width: 100%; table-layout: fixed;
      margin-bottom: 9px; font-size: 10px; line-height: 14px; }
  .piw table td, .piw table th { border: 1px solid #000; padding: 4px 5px !important;
      word-wrap: break-word; overflow: hidden; }
  .piw table.g td { padding: 4px 4px !important; font-size: 9px; line-height: 12px; }
  .piw table.g th { padding: 4px 4px !important; font-size: 8.5px; line-height: 11px; }
  .piw th { background: #ececec; font-size: 9px; line-height: 13px; text-transform: uppercase; text-align: left;
      font-weight: bold; color: #000; }
  .piw .sec { background: #fff; font-weight: bold; text-transform: uppercase; font-size: 10.5px; line-height: 14px;
      text-align: center; }
  .piw .lbl { background: #f6f6f6; font-weight: bold; }
  .piw .c { text-align: center; }
  .piw .r { text-align: right; }
  .piw .b { font-weight: bold; }
  .piw .sub { font-size: 8.5px; line-height: 12px; color: #000; font-weight: normal; }
  .piw .tot td { background: #f0f0f0; font-weight: bold; }
  .piw .grand td { background: #ececec; font-weight: bold; font-size: 10.5px; line-height: 15px; }
  .piw .title { font-size: 19px; line-height: 26px; font-weight: bold; text-align: center; letter-spacing: 1px; }
  .piw .stamp { text-align: center; font-size: 11px; line-height: 16px; font-weight: bold; letter-spacing: 2px;
      border: 1px solid #a30000; color: #a30000; padding: 2px 0; margin-bottom: 8px; }
  .piw .avoid { page-break-inside: avoid; }
</style>
<div class="piw">

  <div class="title" style="margin-bottom:8px;">GOODS RECEIPT NOTE</div>
  {% if ds == 0 %}<div class="stamp">DRAFT &mdash; NOT SUBMITTED</div>{% endif %}
  {% if ds == 2 %}<div class="stamp">CANCELLED</div>{% endif %}

  <!-- ===== header block: logo, company, GRN number and dates ===== -->
  <table class="avoid hdr">
    <colgroup><col style="width:22%"><col style="width:31%"><col style="width:23%"><col style="width:24%"></colgroup>
    <tr>
      <td class="c" style="vertical-align:middle;">{%- set co_logo = "__ALPINO_LOGO__" if doc.company == frappe.db.get_single_value("Global Defaults", "default_company") else frappe.db.get_value("Company", doc.company, "company_logo") -%}{% if co_logo %}<img src="{{ co_logo }}" style="width:100%; max-height:52px;">{% endif %}</td>
      <td class="b" style="font-size:11px;">{{ txt(doc.company) }}</td>
      <td><div class="sub">GRN #</div>{{ txt(doc.name) }}</td>
      <td><div class="sub">POSTING DATE</div>{{ dte(doc.posting_date) }}</td>
    </tr>
    <tr>
      <td colspan="2"><div class="sub">SUPPLIER</div>{{ txt(doc.supplier_name or doc.supplier) }}</td>
      <td><div class="sub">SUPPLIER INVOICE #</div>{{ txt(sup_inv_no) }}</td>
      <td><div class="sub">SUPPLIER INVOICE DATE</div>{{ dte(sup_inv_date) }}</td>
    </tr>
  </table>

  <!-- ===== where this receipt came from ===== -->
  <table class="avoid">
    <colgroup><col style="width:20%"><col style="width:30%"><col style="width:20%"><col style="width:30%"></colgroup>
    <tr><td class="sec" colspan="4">GRN Details</td></tr>
    <tr>
      <td class="lbl">Purchase Order</td><td>{{ txt(orders | join(", ")) }}</td>
      <td class="lbl">GRN Status</td><td class="b">{{ txt(doc.custom_grn_status) }}</td>
    </tr>
    <tr>
      <td class="lbl">Purchase Inward</td><td>{{ txt(doc.custom_purchase_inward) }}</td>
      <td class="lbl">Purchase QC</td><td>{{ txt(doc.custom_purchase_qc) }}</td>
    </tr>
  </table>

  <!-- ===== item details: quantity, rate and GST per line =====
       GST %: the GRN line's own, else its Purchase Order line's, else the Item Master's.
       Amount = accepted qty x rate; Total Amount = Amount + GST. -->
  <table class="g">
    <colgroup>
      <col style="width:4%"><col style="width:22%"><col style="width:6%">
      <col style="width:9%"><col style="width:8%"><col style="width:10%"><col style="width:7%">
      <col style="width:11%"><col style="width:11%"><col style="width:12%">
    </colgroup>
    <tr><td class="sec" colspan="10">Item Details</td></tr>
    <tr>
      <th>#</th><th>Item</th><th>UOM</th><th>Accepted Qty</th><th>Rejected Qty</th>
      <th>Rate</th><th>GST %</th><th>Including GST Rate</th><th>Amount</th><th>Total Amount</th>
    </tr>
    {% set ns = namespace(taxable=0, gst=0) %}
    {% for row in doc.items %}
      {%- set pct = frappe.utils.flt(row.get("custom_gst_percent")) -%}
      {%- if not pct and row.purchase_order_item -%}
        {%- set pct = frappe.utils.flt(frappe.db.get_value("Purchase Order Item", row.purchase_order_item, "custom_gst_percent")) -%}
      {%- endif -%}
      {%- if not pct and row.item_code -%}
        {%- set pct = frappe.utils.flt(frappe.db.get_value("Item", row.item_code, "custom_gst_percent")) -%}
      {%- endif -%}
      {%- set rate = frappe.utils.flt(row.rate) -%}
      {%- set amount = frappe.utils.flt(row.qty) * rate -%}
      {%- set gst = amount * pct / 100 -%}
      {%- set ns.taxable = ns.taxable + amount -%}
      {%- set ns.gst = ns.gst + gst -%}
      <tr>
        <td class="c">{{ row.idx }}</td>
        {%- set _batch = row.custom_internal_batch_no or row.batch_no -%}
        <td>{{ txt(row.item_code) }}<div class="sub">{{ txt(row.item_name) }}</div>{% if _batch or frappe.utils.flt(row.custom_mrp) %}<div class="sub">{% if _batch %}Batch: {{ _batch }}{% endif %}{% if frappe.utils.flt(row.custom_mrp) %}{% if _batch %} &middot; {% endif %}MRP: {{ money(row.custom_mrp) }}{% endif %}</div>{% endif %}</td>
        <td class="c">{{ txt(row.uom) }}</td>
        <td class="r">{{ num3(row.qty) }}</td>
        <td class="r">{{ num3(row.rejected_qty) }}</td>
        <td class="r">{{ money(rate) }}</td>
        <td class="r">{{ "%.1f"|format(pct) }}%</td>
        <td class="r">{{ money(rate * (1 + pct / 100)) }}</td>
        <td class="r">{{ money(amount) }}</td>
        <td class="r">{{ money(amount + gst) }}</td>
      </tr>
    {% endfor %}
    <tr class="tot">
      <td colspan="8">Total</td>
      <td class="r">{{ money(ns.taxable) }}</td>
      <td class="r">{{ money(ns.taxable + ns.gst) }}</td>
    </tr>
  </table>

  <!-- ===== totals ===== -->
  <table class="avoid">
    <colgroup><col style="width:55%"><col style="width:20%"><col style="width:25%"></colgroup>
    <tr><td class="sec" colspan="3">GRN Value</td></tr>
    <tr><td class="lbl" colspan="2">Amount (before GST)</td><td class="r">{{ money(ns.taxable) }}</td></tr>
    <tr><td colspan="2">GST</td><td class="r">{{ money(ns.gst) }}</td></tr>
    <tr class="grand"><td colspan="2">Total Amount (after GST)</td><td class="r">{{ money(ns.taxable + ns.gst) }}</td></tr>
    <tr><td colspan="3">In Words: {{ frappe.utils.money_in_words(ns.taxable + ns.gst, doc.currency) }}</td></tr>
  </table>

  <!-- ===== BR-GRN-07: who let this into stock ===== -->
  <table class="avoid">
    <colgroup><col style="width:25%"><col style="width:25%"><col style="width:25%"><col style="width:25%"></colgroup>
    <tr><td class="sec" colspan="4">Final Submission</td></tr>
    <tr>
      <td class="lbl">Final Submitted By</td><td>{{ who(doc.custom_final_submitted_by) }}</td>
      <td class="lbl">Final Submitted On</td><td>{{ dtm(doc.custom_final_submission_datetime) }}</td>
    </tr>
    {% if doc.custom_debit_note %}
    <tr>
      <td class="lbl">Debit Note</td>
      <td colspan="3">{{ txt(doc.custom_debit_note) }} raised for the rejected quantity (BR-QC-21).</td>
    </tr>
    {% endif %}
  </table>

  <table class="avoid">
    <colgroup><col style="width:33%"><col style="width:34%"><col style="width:33%"></colgroup>
    <tr>
      <td style="height:40px;"></td><td></td><td></td>
    </tr>
    <tr>
      <td class="c b">Store</td>
      <td class="c b">Quality Control</td>
      <td class="c b">Authorised Signatory</td>
    </tr>
  </table>

</div>
"""

_GRN_HTML = None  # built lazily: the logo helper is defined further down


def setup_grn_print_format():
	"""The 'GRN' print format on Purchase Receipt, in the Purchase Invoice / PO style:
	logo header, then per line accepted / rejected qty, rate, GST %, rate after GST,
	amount and total amount."""
	html = _MACROS + _GRN_HTML_RAW.replace("__ALPINO_LOGO__", _alpino_logo_data_uri())
	_upsert_print_format(GRN_PF_NAME, GRN_DOC_TYPE, html)


# ---------------------------------------------------------------- Purchase Invoice

def _alpino_logo_data_uri():
	"""The Alpino logo from the business's PO / invoice format, embedded in the HTML.

	Embedded rather than linked: wkhtmltopdf fetches linked images over HTTP from the
	site's own host name, which fails wherever that name does not resolve (background
	jobs, bench commands, some deployments) and the PDF then errors out entirely.
	"""
	import base64
	import os

	path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "public", "images", "alpino_logo.jpg")
	try:
		with open(path, "rb") as f:
			return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
	except OSError:
		return "/assets/alpinos/images/alpino_logo.jpg"


INVOICE_PF_NAME = "Purchase Invoice"
INVOICE_DOC_TYPE = "Purchase Invoice"

# BRD 6.2 in printed form, in the screen's order: the supplier bill, the approved lines,
# totals and taxes, the transport bill, and what Accounts has paid against both. Same .piw
# stylesheet as the GRN so the module's documents print as one family.
#
# Deliberately NOT made the Purchase Invoice default: the doctype also carries debit notes
# and invoices Accounts keys in outside this module. The invoice entry screen opens this
# format by name.
_INVOICE_HTML_RAW = r"""
{%- macro money(v) -%}{{ frappe.utils.fmt_money(frappe.utils.flt(v), currency=doc.currency) }}{%- endmacro -%}
{%- set direct = (doc.custom_invoice_type or "") == "Direct Purchase Invoice" -%}
{%- set ds = frappe.utils.cint(doc.docstatus) -%}
{%- set status = "Pending Payment" if ds == 0 else ({"Completed": "Paid"}.get(doc.custom_unified_status, doc.custom_unified_status) if doc.custom_unified_status in ("Pending Payment", "Partially Paid", "Paid", "Completed") else "Pending Payment") -%}
{%- set orders = [] -%}
{%- for row in doc.items -%}{%- if row.purchase_order and row.purchase_order not in orders -%}{%- set _ = orders.append(row.purchase_order) -%}{%- endif -%}{%- endfor -%}
{%- set supplier_payable = frappe.utils.flt(doc.rounded_total or doc.grand_total) -%}
{%- set logistics_payable = frappe.utils.flt(doc.custom_freight_amount) if doc.custom_include_logistics == "Yes" else 0 -%}
{%- set pay = namespace(supplier=0, logistics=0) -%}
{%- for p in doc.custom_payment_references or [] -%}
  {%- if p.payment_type == "Logistics Payment" -%}{%- set pay.logistics = pay.logistics + frappe.utils.flt(p.payment_amount) -%}
  {%- else -%}{%- set pay.supplier = pay.supplier + frappe.utils.flt(p.payment_amount) -%}{%- endif -%}
{%- endfor -%}
{%- set debit_note = frappe.db.get_value("Purchase Receipt", doc.custom_grn, "custom_debit_note") if doc.custom_grn else None -%}
<style>
  .piw { font-family: 'Alpinos Print Sans', Arial, Helvetica, sans-serif; color: #000; font-size: 10px; line-height: 14px; }
  .piw table { border-collapse: collapse; width: 100%; table-layout: fixed;
      margin-bottom: 9px; font-size: 10px; line-height: 14px; }
  .piw table td, .piw table th { border: 1px solid #000; padding: 4px 5px !important;
      word-wrap: break-word; overflow: hidden; }
  .piw table.g td { padding: 4px 5px !important; font-size: 9.5px; line-height: 13px; }
  .piw table.g th { padding: 4px 5px !important; font-size: 9px; line-height: 12px; }
  .piw th { background: #ececec; font-size: 9px; line-height: 13px; text-transform: uppercase; text-align: left;
      font-weight: bold; color: #000; }
  .piw .sec { background: #fff; font-weight: bold; text-transform: uppercase; font-size: 10.5px; line-height: 14px;
      text-align: center; }
  .piw .lbl { background: #f6f6f6; font-weight: bold; }
  .piw .c { text-align: center; }
  .piw .r { text-align: right; }
  .piw .b { font-weight: bold; }
  .piw .sub { font-size: 9.5px; line-height: 13px; color: #000; font-weight: normal; }
  .piw .warn { color: #000; }
  .piw .ok { color: #000; }
  .piw .tot td { background: #f0f0f0; font-weight: bold; }
  .piw .grand td { background: #ececec; font-weight: bold; font-size: 10.5px; line-height: 15px; }
  .piw .title { font-size: 19px; line-height: 26px; font-weight: bold; text-align: center; letter-spacing: 1px; }
  .piw .subtitle { text-align: center; font-size: 10px; line-height: 14px; color: #555; margin: 2px 0 8px; }
  .piw .stamp { text-align: center; font-size: 11px; line-height: 16px; font-weight: bold; letter-spacing: 2px;
      border: 1px solid #a30000; color: #a30000; padding: 2px 0; margin-bottom: 8px; }
  .piw .avoid { page-break-inside: avoid; }
  .piw .sign { height: 40px; border-bottom: 1px solid #666; margin: 8px 0 3px; }
</style>
<div class="piw">

  <div class="title" style="margin-bottom:8px;">PURCHASE INVOICE</div>
  {% if ds == 0 %}<div class="stamp">DRAFT &mdash; NOT SUBMITTED</div>{% endif %}
  {% if ds == 2 %}<div class="stamp">CANCELLED</div>{% endif %}

  <!-- ===== header block: logo, company, invoice number and dates ===== -->
  {%- set logo = frappe.db.get_value("Company", doc.company, "company_logo") if doc.company else None -%}
  <table class="avoid hdr">
    <colgroup><col style="width:22%"><col style="width:31%"><col style="width:23%"><col style="width:24%"></colgroup>
    <tr>
      <td class="c" style="vertical-align:middle;">{%- set co_logo = "__ALPINO_LOGO__" if doc.company == frappe.db.get_single_value("Global Defaults", "default_company") else frappe.db.get_value("Company", doc.company, "company_logo") -%}{% if co_logo %}<img src="{{ co_logo }}" style="width:100%; max-height:52px;">{% endif %}</td>
      <td class="b" style="font-size:11px;">{{ txt(doc.company) }}</td>
      <td><div class="sub">PURCHASE INVOICE #</div>{{ txt(doc.name) }}</td>
      <td><div class="sub">POSTING DATE</div>{{ dte(doc.posting_date) }}</td>
    </tr>
    <tr>
      <td colspan="2"><div class="sub">DOCUMENT TYPE</div>{{ "Direct Purchase Invoice" if direct else "Normal Invoice" }}</td>
      <td><div class="sub">SUPPLIER INVOICE #</div>{{ txt(doc.bill_no) }}</td>
      <td><div class="sub">SUPPLIER INVOICE DATE</div>{{ dte(doc.bill_date) }}</td>
    </tr>
  </table>

  <!-- ===== BRD 6.2.1 supplier bill ===== -->
  <table class="avoid">
    <colgroup><col style="width:20%"><col style="width:30%"><col style="width:20%"><col style="width:30%"></colgroup>
    <tr><td class="sec" colspan="4">Supplier Bill</td></tr>
    <tr>
      <td class="lbl">Purchase Invoice ID</td><td>{{ txt(doc.name) }}</td>
      <td class="lbl">Status</td><td>{{ status }}</td>
    </tr>
    <tr>
      <td class="lbl">Supplier</td><td>{{ txt(doc.supplier_name or doc.supplier) }}</td>
      <td class="lbl">Supplier Invoice No.</td><td>{{ txt(doc.bill_no) }}</td>
    </tr>
    <tr>
      <td class="lbl">Supplier Invoice Date</td><td>{{ dte(doc.bill_date) }}</td>
      <td class="lbl">Payment Due Date</td><td>{{ dte(doc.custom_payment_due_date) }}</td>
    </tr>
    {% if direct %}
    <tr>
      <td class="lbl">Purchase Order</td><td>{{ txt(orders | join(", ")) }}</td>
      <td class="lbl">Posting Date</td><td>{{ dte(doc.posting_date) }}</td>
    </tr>
    {% else %}
    <tr>
      <td class="lbl">GRN</td><td>{{ txt(doc.custom_grn) }}</td>
      <td class="lbl">Purchase Inward</td><td>{{ txt(doc.custom_purchase_inward) }}</td>
    </tr>
    <tr>
      <td class="lbl">Purchase Order</td><td>{{ txt(orders | join(", ")) }}</td>
      <td class="lbl">Posting Date</td><td>{{ dte(doc.posting_date) }}</td>
    </tr>
    {% endif %}
    <tr>
      <td class="lbl">Invoice Attachment</td><td>{{ "Attached" if doc.custom_invoice_attachment else "-" }}</td>
      <td class="lbl">Invoice Remarks</td><td>{{ txt(doc.custom_invoice_remarks) }}</td>
    </tr>
  </table>

  <!-- ===== BRD 6.2.2 item details ===== -->
  <table class="g">
    <colgroup>
      <col style="width:4%"><col style="width:30%"><col style="width:7%">
      <col style="width:12%"><col style="width:14%"><col style="width:15%"><col style="width:18%">
    </colgroup>
    <tr><td class="sec" colspan="7">Item Details</td></tr>
    <tr>
      <th>#</th><th>Item</th><th>UOM</th><th>Approved Qty</th>
      <th>Unit Price</th><th>Line Amount</th><th>Purchase Order</th>
    </tr>
    {% set ns = namespace(qty=0) %}
    {% for row in doc.items %}
      {% set ns.qty = ns.qty + frappe.utils.flt(row.qty) %}
      <tr>
        <td class="c">{{ row.idx }}</td>
        <td>{{ txt(row.item_code) }}<div class="sub">{{ txt(row.item_name) }}</div></td>
        <td class="c">{{ txt(row.uom) }}</td>
        <td class="r">{{ num3(row.qty) }}</td>
        <td class="r">{{ money(row.rate) }}</td>
        <td class="r">{{ money(row.amount) }}</td>
        <td>{{ txt(row.purchase_order) }}</td>
      </tr>
    {% endfor %}
    <tr class="tot">
      <td colspan="3">Total</td>
      <td class="r">{{ num3(ns.qty) }}</td>
      <td></td>
      <td class="r">{{ money(doc.net_total) }}</td>
      <td></td>
    </tr>
  </table>

  <!-- ===== totals and taxes ===== -->
  <table class="avoid">
    <colgroup><col style="width:55%"><col style="width:20%"><col style="width:25%"></colgroup>
    <tr><td class="sec" colspan="3">Invoice Total</td></tr>
    <tr><td class="lbl" colspan="2">Net Total</td><td class="r">{{ money(doc.net_total) }}</td></tr>
    {% for tax in doc.taxes or [] %}
      {% if frappe.utils.flt(tax.tax_amount) %}
      <tr>
        <td colspan="2">{{ txt(tax.description or tax.account_head) }}
          {% if frappe.utils.flt(tax.rate) %}<span class="sub">@ {{ frappe.utils.flt(tax.rate) }}%</span>{% endif %}</td>
        <td class="r">{{ money(tax.tax_amount) }}</td>
      </tr>
      {% endif %}
    {% endfor %}
    {% if frappe.utils.flt(doc.discount_amount) %}
    <tr><td class="lbl" colspan="2">Discount</td><td class="r">- {{ money(doc.discount_amount) }}</td></tr>
    {% endif %}
    <tr><td colspan="2">Rounding Adjustment</td><td class="r">{{ money(doc.rounding_adjustment) }}</td></tr>
    <tr class="grand"><td colspan="2">Total Invoice Amount</td><td class="r">{{ money(supplier_payable) }}</td></tr>
    <tr><td colspan="3">In Words: {{ txt(doc.in_words or doc.base_in_words) }}</td></tr>
  </table>

  <!-- ===== BRD 6.2.3 logistics / transport bill ===== -->
  {% if doc.custom_include_logistics == "Yes" %}
  <table class="avoid">
    <colgroup><col style="width:20%"><col style="width:30%"><col style="width:20%"><col style="width:30%"></colgroup>
    <tr><td class="sec" colspan="4">Logistics / Transport Bill</td></tr>
    <tr>
      <td class="lbl">Logistics Vendor</td><td>{{ txt(doc.custom_logistics_vendor) }}</td>
      <td class="lbl">Transport Invoice No.</td><td>{{ txt(doc.custom_transport_invoice_no) }}</td>
    </tr>
    <tr>
      <td class="lbl">Freight Amount</td><td>{{ money(doc.custom_freight_amount) }}</td>
      <td class="lbl">Transport Attachment</td><td>{{ "Attached" if doc.custom_transport_attachment else "-" }}</td>
    </tr>
  </table>
  {% endif %}

  <!-- ===== BRD 6.2.4 / BR-UNF-04: payable and paid, supplier and logistics apart ===== -->
  <table class="avoid">
    <colgroup><col style="width:25%"><col style="width:25%"><col style="width:25%"><col style="width:25%"></colgroup>
    <tr><td class="sec" colspan="4">Payment Summary</td></tr>
    <tr><th></th><th>Payable</th><th>Paid</th><th>Pending</th></tr>
    <tr>
      <td class="lbl">Supplier</td>
      <td class="r">{{ money(supplier_payable) }}</td>
      <td class="r">{{ money(pay.supplier) }}</td>
      <td class="r {{ 'warn' if (supplier_payable - pay.supplier) > 0.005 else 'ok' }}">{{ money([supplier_payable - pay.supplier, 0] | max) }}</td>
    </tr>
    {% if logistics_payable %}
    <tr>
      <td class="lbl">Logistics</td>
      <td class="r">{{ money(logistics_payable) }}</td>
      <td class="r">{{ money(pay.logistics) }}</td>
      <td class="r {{ 'warn' if (logistics_payable - pay.logistics) > 0.005 else 'ok' }}">{{ money([logistics_payable - pay.logistics, 0] | max) }}</td>
    </tr>
    {% endif %}
    <tr class="tot">
      <td>Total</td>
      <td class="r">{{ money(supplier_payable + logistics_payable) }}</td>
      <td class="r">{{ money(pay.supplier + pay.logistics) }}</td>
      <td class="r">{{ money([supplier_payable - pay.supplier, 0] | max + [logistics_payable - pay.logistics, 0] | max) }}</td>
    </tr>
    {% if debit_note %}
    <tr>
      <td colspan="4">Debit Note: {{ debit_note }} raised against GRN {{ doc.custom_grn }} for the rejected quantity (BR-GRN-09).</td>
    </tr>
    {% endif %}
  </table>

  <!-- ===== BR-UNF-05 payment history ===== -->
  <table class="g">
    <colgroup>
      <col style="width:4%"><col style="width:14%"><col style="width:10%"><col style="width:11%">
      <col style="width:16%"><col style="width:14%"><col style="width:12%"><col style="width:19%">
    </colgroup>
    <tr><td class="sec" colspan="8">Payment History</td></tr>
    <tr>
      <th>#</th><th>Type</th><th>Date</th><th>Mode</th><th>Reference No.</th>
      <th>Amount</th><th>Status</th><th>Recorded By</th>
    </tr>
    {% for p in doc.custom_payment_references or [] %}
      <tr>
        <td>{{ loop.index }}</td>
        <td>{{ txt(p.payment_type) }}</td>
        <td>{{ dte(p.payment_date) }}</td>
        <td>{{ txt(p.payment_mode) }}</td>
        <td>{{ txt(p.reference_number) }}{% if p.payment_entry %}<div class="sub">{{ p.payment_entry }}</div>{% endif %}</td>
        <td class="r">{{ money(p.payment_amount) }}</td>
        <td>{{ txt(p.payment_status) }}</td>
        <td>{{ who(p.recorded_by) }}{% if p.recorded_on %}<div class="sub">{{ dtm(p.recorded_on) }}</div>{% endif %}</td>
      </tr>
    {% else %}
      <tr><td class="c sub" colspan="8">No payment recorded yet.</td></tr>
    {% endfor %}
  </table>

  <table class="avoid">
    <colgroup><col style="width:33%"><col style="width:34%"><col style="width:33%"></colgroup>
    <tr>
      <td style="height:40px;"></td><td></td><td></td>
    </tr>
    <tr>
      <td class="c b">Prepared By (Purchase)</td>
      <td class="c b">Accounts</td>
      <td class="c b">Authorised Signatory</td>
    </tr>
  </table>

</div>
"""

_INVOICE_HTML = _MACROS + _INVOICE_HTML_RAW.replace("__ALPINO_LOGO__", _alpino_logo_data_uri())


def setup_purchase_invoice_print_format():
	"""The 'Purchase Invoice' print format on Purchase Invoice (BRD 6.2 in printed form)."""
	_upsert_print_format(INVOICE_PF_NAME, INVOICE_DOC_TYPE, _INVOICE_HTML)


# ---------------------------------------------------------------- Debit Note

DEBIT_NOTE_PF_NAME = "Debit Note"

# The Debit Note a GRN raises for the quantity QC rejected (a Purchase Invoice return).
# Same .piw family as the GRN and the invoice. Quantities and amounts print as positive
# figures: the note itself says they are returned / debited.
_DEBIT_NOTE_HTML_RAW = r"""
{%- macro money(v) -%}{{ frappe.utils.fmt_money(frappe.utils.flt(v) | abs, currency=doc.currency) }}{%- endmacro -%}
{%- set ds = frappe.utils.cint(doc.docstatus) -%}
{%- set grn = (doc.items[0].purchase_receipt if doc.items else None) -%}
{%- set inward = frappe.db.get_value("Purchase Receipt", grn, "custom_purchase_inward") if grn else None -%}
{%- set orders = [] -%}
{%- for row in doc.items -%}{%- if row.purchase_order and row.purchase_order not in orders -%}{%- set _ = orders.append(row.purchase_order) -%}{%- endif -%}{%- endfor -%}
<style>
  .piw { font-family: 'Alpinos Print Sans', Arial, Helvetica, sans-serif; color: #000; font-size: 10px; line-height: 14px; }
  .piw table { border-collapse: collapse; width: 100%; table-layout: fixed; margin-bottom: 9px; }
  .piw table td, .piw table th { border: 1px solid #000; padding: 4px 5px !important; word-wrap: break-word; }
  .piw th { background: #ececec; font-size: 9px; text-transform: uppercase; text-align: left; font-weight: bold; }
  .piw .sec { font-weight: bold; text-transform: uppercase; font-size: 10.5px; text-align: center; }
  .piw .lbl { background: #f6f6f6; font-weight: bold; }
  .piw .c { text-align: center; } .piw .r { text-align: right; } .piw .b { font-weight: bold; }
  .piw .sub { font-size: 9px; color: #000; }
  .piw .tot td { background: #f0f0f0; font-weight: bold; }
  .piw .grand td { background: #ececec; font-weight: bold; font-size: 10.5px; }
  .piw .title { font-size: 19px; line-height: 26px; font-weight: bold; text-align: center; letter-spacing: 1px; margin-bottom: 8px; }
  .piw .stamp { text-align: center; font-size: 11px; font-weight: bold; letter-spacing: 2px;
      border: 1px solid #a30000; color: #a30000; padding: 2px 0; margin-bottom: 8px; }
  .piw .avoid { page-break-inside: avoid; }
  .piw .sign { height: 40px; border-bottom: 1px solid #666; margin: 8px 0 3px; }
</style>
<div class="piw">
  <div class="title">DEBIT NOTE</div>
  {% if ds == 2 %}<div class="stamp">CANCELLED</div>{% endif %}

  <table class="avoid">
    <colgroup><col style="width:22%"><col style="width:31%"><col style="width:23%"><col style="width:24%"></colgroup>
    <tr>
      <td class="c" style="vertical-align:middle;">{%- set co_logo = "__ALPINO_LOGO__" if doc.company == frappe.db.get_single_value("Global Defaults", "default_company") else frappe.db.get_value("Company", doc.company, "company_logo") -%}{% if co_logo %}<img src="{{ co_logo }}" style="width:100%; max-height:52px;">{% endif %}</td>
      <td class="b" style="font-size:11px;">{{ txt(doc.company) }}</td>
      <td><div class="sub">DEBIT NOTE #</div>{{ txt(doc.name) }}</td>
      <td><div class="sub">DATE</div>{{ dte(doc.posting_date) }}</td>
    </tr>
  </table>

  <table class="avoid">
    <colgroup><col style="width:20%"><col style="width:30%"><col style="width:20%"><col style="width:30%"></colgroup>
    <tr><td class="sec" colspan="4">Details</td></tr>
    <tr>
      <td class="lbl">Supplier</td><td>{{ txt(doc.supplier_name or doc.supplier) }}</td>
      <td class="lbl">Supplier GSTIN</td><td>{{ txt(doc.get("supplier_gstin")) }}</td>
    </tr>
    <tr>
      <td class="lbl">GRN</td><td>{{ txt(grn) }}</td>
      <td class="lbl">Purchase Inward</td><td>{{ txt(inward) }}</td>
    </tr>
    <tr>
      <td class="lbl">Supplier Invoice No.</td><td>{{ txt(doc.bill_no) }}</td>
      <td class="lbl">Supplier Invoice Date</td><td>{{ dte(doc.bill_date) }}</td>
    </tr>
    <tr>
      <td class="lbl">Purchase Order</td><td>{{ txt(orders | join(", ")) }}</td>
      <td class="lbl">Reason</td><td>Quantity rejected at QC</td>
    </tr>
  </table>

  <table>
    <colgroup>
      <col style="width:5%"><col style="width:33%"><col style="width:8%"><col style="width:11%">
      <col style="width:13%"><col style="width:13%"><col style="width:17%">
    </colgroup>
    <tr><td class="sec" colspan="7">Items Returned / Debited</td></tr>
    <tr><th>Sr.</th><th>Item</th><th>UOM</th><th class="r">Qty</th><th class="r">Rate</th><th class="r">Amount</th><th>Rejection Reason</th></tr>
    {% set _t = namespace(qty=0) %}
    {% for row in doc.items %}
    {% set _t.qty = _t.qty + (frappe.utils.flt(row.qty) | abs) %}
    {% set _reason = frappe.db.get_value("Purchase Receipt Item", row.pr_detail, "custom_rejection_reason") if row.pr_detail else None %}
    <tr>
      <td class="c">{{ loop.index }}</td>
      <td><span class="b">{{ txt(row.item_code) }}</span>
        {% if row.item_name and row.item_name != row.item_code %}<div class="sub">{{ row.item_name }}</div>{% endif %}</td>
      <td class="c">{{ txt(row.uom) }}</td>
      <td class="r">{{ num(frappe.utils.flt(row.qty) | abs) }}</td>
      <td class="r">{{ money(row.rate) }}</td>
      <td class="r">{{ money(row.amount) }}</td>
      <td>{{ txt(_reason) }}</td>
    </tr>
    {% endfor %}
    <tr class="tot">
      <td colspan="3" class="r">Total</td><td class="r">{{ num(_t.qty) }}</td><td></td>
      <td class="r">{{ money(doc.net_total) }}</td><td></td>
    </tr>
  </table>

  <table class="avoid" style="width:55%; margin-left:45%;">
    <colgroup><col style="width:60%"><col style="width:40%"></colgroup>
    <tr><td class="lbl">Amount (Excl. GST)</td><td class="r">{{ money(doc.net_total) }}</td></tr>
    {% for t in doc.taxes or [] %}{% if frappe.utils.flt(t.tax_amount) %}
    <tr><td class="lbl">{{ t.description or t.account_head }}</td><td class="r">{{ money(t.tax_amount) }}</td></tr>
    {% endif %}{% endfor %}
    {% if frappe.utils.flt(doc.rounding_adjustment) %}
    <tr><td class="lbl">Rounding Adjustment</td><td class="r">{{ money(doc.rounding_adjustment) }}</td></tr>
    {% endif %}
    <tr class="grand"><td>Total Debit Amount</td><td class="r">{{ money(doc.rounded_total or doc.grand_total) }}</td></tr>
  </table>
  <div class="sub" style="margin-bottom:10px;">Amount in words: {{ frappe.utils.money_in_words(frappe.utils.flt(doc.rounded_total or doc.grand_total) | abs, doc.currency) }}</div>

  {% if doc.remarks %}
  <table class="avoid"><tr><td class="lbl" style="width:20%;">Remarks</td><td>{{ doc.remarks }}</td></tr></table>
  {% endif %}

  <table class="avoid">
    <colgroup><col style="width:50%"><col style="width:50%"></colgroup>
    <tr>
      <td>Prepared By: <span class="b">{{ who(doc.owner) }}</span><div class="sign"></div>Signature</td>
      <td>For {{ txt(doc.company) }}<div class="sign"></div>Authorised Signatory</td>
    </tr>
  </table>
</div>
"""


def setup_debit_note_print_format():
	"""'Debit Note' print format on Purchase Invoice, for the GRN's rejected-quantity note."""
	html = _MACROS + _DEBIT_NOTE_HTML_RAW.replace("__ALPINO_LOGO__", _alpino_logo_data_uri())
	_upsert_print_format(DEBIT_NOTE_PF_NAME, INVOICE_DOC_TYPE, html)


# ---------------------------------------------------------------- Purchase Order

PO_PF_NAME = "Purchase Order"
PO_DOC_TYPE = "Purchase Order"

# GST state codes, so the printed "State / Code" works for an address that has a state
# but no GSTIN (the first two digits of a GSTIN are the same code).
_GST_STATE_CODES = {
	"Jammu and Kashmir": "01", "Himachal Pradesh": "02", "Punjab": "03", "Chandigarh": "04",
	"Uttarakhand": "05", "Haryana": "06", "Delhi": "07", "Rajasthan": "08", "Uttar Pradesh": "09",
	"Bihar": "10", "Sikkim": "11", "Arunachal Pradesh": "12", "Nagaland": "13", "Manipur": "14",
	"Mizoram": "15", "Tripura": "16", "Meghalaya": "17", "Assam": "18", "West Bengal": "19",
	"Jharkhand": "20", "Odisha": "21", "Chhattisgarh": "22", "Madhya Pradesh": "23", "Gujarat": "24",
	"Dadra and Nagar Haveli and Daman and Diu": "26", "Maharashtra": "27", "Karnataka": "29",
	"Goa": "30", "Lakshadweep": "31", "Kerala": "32", "Tamil Nadu": "33", "Puducherry": "34",
	"Andaman and Nicobar Islands": "35", "Telangana": "36", "Andhra Pradesh": "37", "Ladakh": "38",
}

# Printed in the layout the business supplied: header block with the logo, the three
# parties side by side (vendor, bill-to, delivery), the lines with HSN and tax rate, an
# HSN-wise GST breakup, totals, standard instructions and the signature row. Fields that
# are SAP-specific in that sample (purchasing org, company code, storage location) are
# mapped to what this site actually records: PO Type, Buyer, Supplier Order No.
_PO_HTML_RAW = r"""
{%- macro money(v) -%}{{ frappe.utils.fmt_money(frappe.utils.flt(v), currency=doc.currency) }}{%- endmacro -%}
{%- macro amt(v) -%}{{ frappe.utils.fmt_money(frappe.utils.flt(v), precision=2) }}{%- endmacro -%}
{%- set codes = __STATE_CODES__ -%}
{%- set ds = frappe.utils.cint(doc.docstatus) -%}
{%- set co = frappe.db.get_value("Company", doc.company, ["company_logo", "email", "phone_no", "tax_id"], as_dict=True) or {} -%}
{%- set co_gstin = doc.custom_company_gstin or co.tax_id or "" -%}
{%- set co_print = frappe.db.get_value("Company", doc.company, ["custom_print_address", "custom_print_tax_block", "custom_print_bill_to", "custom_print_delivery"], as_dict=True) or {} -%}
{%- set bill = frappe.db.get_value("Address", doc.billing_address, ["address_line1", "address_line2", "city", "state", "pincode", "email_id", "phone"], as_dict=True) if doc.billing_address else None -%}
{%- set sup = frappe.db.get_value("Supplier", doc.supplier, ["tax_id", "supplier_primary_address", "email_id", "mobile_no"], as_dict=True) or {} -%}
{%- set sup_addr_name = doc.supplier_address or sup.supplier_primary_address -%}
{%- set sup_addr = frappe.db.get_value("Address", sup_addr_name, ["address_line1", "address_line2", "city", "state", "pincode", "email_id", "phone"], as_dict=True) if sup_addr_name else None -%}
{%- set sup_gstin = doc.custom_supplier_gstin or sup.tax_id or "" -%}
{%- set wh = frappe.db.get_value("Warehouse", doc.set_warehouse, ["warehouse_name", "address_line_1", "address_line_2", "city", "state", "pin"], as_dict=True) if doc.set_warehouse else None -%}
{%- macro state_line(state, gstin) -%}{%- set code = (gstin[:2] if gstin else "") or codes.get(state or "", "") -%}{% if state or code %}State / Code: {{ state or "-" }}{% if code %} / {{ code }}{% endif %}{% endif %}{%- endmacro -%}
{%- macro pan(gstin) -%}{{ gstin[2:12] if gstin and gstin|length >= 12 else "-" }}{%- endmacro -%}
{%- set rev = (doc.name.split("-")[-1] if doc.amended_from else "00") -%}
{%- set t = namespace(igst=0, cgst=0, sgst=0, other=0, igst_mode=False) -%}
{%- for x in doc.taxes or [] -%}
  {%- set a = (x.account_head or "") -%}
  {%- if "IGST" in a -%}{%- set t.igst = t.igst + frappe.utils.flt(x.tax_amount) -%}{%- set t.igst_mode = True -%}
  {%- elif "CGST" in a -%}{%- set t.cgst = t.cgst + frappe.utils.flt(x.tax_amount) -%}
  {%- elif "SGST" in a -%}{%- set t.sgst = t.sgst + frappe.utils.flt(x.tax_amount) -%}
  {%- else -%}{%- set t.other = t.other + frappe.utils.flt(x.tax_amount) -%}{%- endif -%}
{%- endfor -%}
{%- set hsn_rows = {} -%}{%- set hsn_order = [] -%}
{%- for row in doc.items -%}
  {#- PI-89: the HSN the buyer set on the order line, else the Item Master's -#}
  {%- set hsn = row.custom_hsn_code or row.gst_hsn_code or frappe.db.get_value("Item", row.item_code, "gst_hsn_code") or "-" -%}
  {%- set pct = frappe.utils.flt(row.custom_gst_percent) -%}
  {%- set key = hsn ~ "|" ~ pct -%}
  {%- if key not in hsn_rows -%}{%- set _ = hsn_order.append(key) -%}{%- set _ = hsn_rows.update({key: {"hsn": hsn, "pct": pct, "taxable": 0}}) -%}{%- endif -%}
  {%- set _ = hsn_rows[key].update({"taxable": hsn_rows[key]["taxable"] + frappe.utils.flt(row.net_amount or row.amount)}) -%}
{%- endfor -%}
<style>
  .piw { font-family: 'Alpinos Print Sans', Arial, Helvetica, sans-serif; color: #000; font-size: 10px; line-height: 14px; }
  .piw table { border-collapse: collapse; width: 100%; table-layout: fixed; margin-bottom: 9px; font-size: 10px; line-height: 14px; }
  .piw table td, .piw table th { border: 1px solid #000; padding: 4px 5px !important; word-wrap: break-word; overflow: hidden; vertical-align: top; }
  .piw table.g td { padding: 4px 5px !important; font-size: 9.5px; line-height: 13px; }
  .piw table.g th { padding: 4px 5px !important; font-size: 9.5px; line-height: 12px; }
  .piw th { background: #ececec; font-weight: bold; text-align: left; color: #000; }
  .piw .sec { background: #fff; font-weight: bold; text-align: center; font-size: 10.5px; }
  .piw .ph { background: #ececec; font-weight: bold; font-size: 10.5px; }
  .piw .lbl { background: #f6f6f6; font-weight: bold; }
  .piw .c { text-align: center; } .piw .r { text-align: right; } .piw .b { font-weight: bold; }
  .piw .sub { font-size: 9.5px; line-height: 13px; color: #000; font-weight: normal; text-transform: uppercase; }
  .piw .muted { color: #000; }
  .piw .tot td { background: #f0f0f0; font-weight: bold; }
  .piw .grand td { background: #ececec; font-weight: bold; font-size: 10.5px; line-height: 15px; }
  .piw .title { font-size: 19px; line-height: 26px; font-weight: bold; text-align: center; letter-spacing: 1px; }
  .piw .copy { text-align: right; font-size: 9.5px; margin: -2px 0 6px; }
  .piw .stamp { text-align: center; font-size: 11px; font-weight: bold; letter-spacing: 2px; border: 1px solid #a30000; color: #a30000; padding: 2px 0; margin-bottom: 8px; }
  .piw .avoid { page-break-inside: avoid; }
  .piw .sign { height: 38px; }
  .piw .foot { font-size: 9px; color: #000; margin-top: 2px; }
</style>
<div class="piw">

  <div class="title">PURCHASE ORDER</div>
  <div class="copy">ORIGINAL FOR RECIPIENT</div>
  {% if ds == 0 %}<div class="stamp">DRAFT &mdash; NOT APPROVED</div>{% endif %}
  {% if ds == 2 %}<div class="stamp">CANCELLED</div>{% endif %}

  <!-- ===== header block ===== -->
  <table class="avoid">
    <colgroup><col style="width:19%"><col style="width:31%"><col style="width:25%"><col style="width:25%"></colgroup>
    <tr>
      <td class="c" style="vertical-align:middle;">{%- set co_logo = "__ALPINO_LOGO__" if doc.company == frappe.db.get_single_value("Global Defaults", "default_company") else frappe.db.get_value("Company", doc.company, "company_logo") -%}{% if co_logo %}<img src="{{ co_logo }}" style="width:100%; max-height:52px;">{% endif %}</td>
      <td class="b" style="font-size:11px;">{{ txt(doc.company) }}</td>
      <td><div class="sub">PO Number / Rev</div>{{ txt(doc.name) }} / {{ rev }}</td>
      <td><div class="sub">PO Date</div>{{ frappe.utils.formatdate(doc.transaction_date, "dd.MM.yyyy") if doc.transaction_date else "-" }}</td>
    </tr>
    <!-- Fixed company block, as on the format the business supplied. -->
    <tr>
      <td><div class="sub">Company Address</div>{{ (co_print.custom_print_address or "") | replace("\n", "<br>") }}</td>
      <td>{{ (co_print.custom_print_tax_block or "") | replace("\n", "<br>") }}</td>
      {% set is_default_company = doc.company == frappe.db.get_single_value("Global Defaults", "default_company") -%}
      <td><div class="sub">Purchasing Org / Group</div>{% if is_default_company %}1000 (India) / P01 (RM-PM){% else %}-{% endif %}
        <div class="sub">Company Code</div>{% if is_default_company %}1000 (Alpino India){% else %}{{ doc.company }}{% endif %}</td>
      <td><div class="sub">Payment Terms</div>{{ doc.payment_terms_template or "Z030 (Net 30 Days)" }}
        <div class="sub">Incoterms</div>{% if doc.incoterm %}{{ doc.incoterm }}{% if doc.named_place %} ({{ doc.named_place }}){% endif %}{% else %}FOR Destination (Freight Paid){% endif %}</td>
    </tr>
    <tr>
      <td colspan="4"><div class="sub">Created By</div>{{ (frappe.db.get_value("User", doc.owner, "username") or doc.owner.split("@")[0]) | upper }}</td>
    </tr>
  </table>

  <!-- ===== the three parties ===== -->
  <table class="avoid">
    <colgroup><col style="width:33.3%"><col style="width:33.3%"><col style="width:33.4%"></colgroup>
    <tr>
      <td class="ph">VENDOR DETAILS (Partner: {{ doc.supplier }})</td>
      <td class="ph">INVOICE TO (Bill-To Party)</td>
      <td class="ph">DELIVERY ADDRESS (Plant / Storage Loc)</td>
    </tr>
    <tr>
      <td>
        {{ (doc.supplier_name or doc.supplier) | upper }}<br>
        {% if sup_addr %}{{ sup_addr.address_line1 or "" }}{% if sup_addr.address_line2 %}, {{ sup_addr.address_line2 }}{% endif %}<br>{{ sup_addr.city or "" }}{% if sup_addr.state %}, {{ sup_addr.state }}{% endif %}{% if sup_addr.pincode %} - {{ sup_addr.pincode }}{% endif %}<br>{% endif %}
        GSTIN: {{ txt(sup_gstin) }}<br>
        {%- set sst = sup_addr.state if sup_addr else "" -%}
        {%- set scode = (sup_gstin[:2] if sup_gstin else "") or codes.get(sst or "", "") -%}
        State/Code: {{ sst or "-" }}{% if scode %} / {{ scode }}{% endif %}
        {%- set sup_contact = doc.contact_email or sup.email_id or (sup_addr.email_id if sup_addr else "") or doc.contact_mobile or sup.mobile_no -%}
        {% if sup_contact %}<br>Contact: {{ sup_contact }}{% endif %}
      </td>
      <td>
        {{ (co_print.custom_print_bill_to or doc.company) | replace("\n", "<br>\n        ") }}
      </td>
      <td>
        {# The order's own Shipping / Delivery Address, the one the Purchase Order screen shows.
           The fixed plant block is only the fallback for an order that has none. #}
        {% if doc.shipping_address_display %}
        {{ doc.shipping_address_display | safe }}<br>
        Storage Location: {{ (wh.warehouse_name if wh else "") or doc.set_warehouse or "-" }}
        {% else %}
        {% if co_print.custom_print_delivery %}{{ co_print.custom_print_delivery | replace("\n", "<br>\n        ") }}<br>{% endif %}
        Storage Location: {{ (wh.warehouse_name if wh else "") or doc.set_warehouse or "0001 (Raw Material RM01)" }}<br>
        Receiving Hours: 09:00 AM - 05:00 PM
        {% endif %}
      </td>
    </tr>
  </table>

  <!-- ===== lines ===== -->
  <table class="g">
    <colgroup>
      <col style="width:6%"><col style="width:13%"><col style="width:24%"><col style="width:9%">
      <col style="width:9%"><col style="width:6%"><col style="width:10%"><col style="width:7%"><col style="width:16%">
    </colgroup>
    <tr><td class="sec" colspan="9">PURCHASE ORDER ITEMS</td></tr>
    <tr>
      <th>Item</th><th>Material No.</th><th>Description / Technical Spec</th><th>HSN/SAC</th>
      <th>PO Qty</th><th>Unit</th><th>Net Price (&#8377;)</th><th>Tax (%)</th><th>Net Amount (&#8377;)</th>
    </tr>
    {% for row in doc.items %}
    <tr>
      <td>{{ "%05d"|format(row.idx * 10) }}</td>
      <td>{{ txt(row.item_code) }}</td>
      <td>{{ txt(row.item_name) }}{% if row.custom_item_remarks %}<br>{{ row.custom_item_remarks }}{% endif %}
        <br>Delivery Date: {{ frappe.utils.formatdate(row.schedule_date, "dd.MM.yyyy") if row.schedule_date else "-" }}</td>
      <td>{{ row.custom_hsn_code or row.gst_hsn_code or frappe.db.get_value("Item", row.item_code, "gst_hsn_code") or "-" }}</td>
      <td class="r">{{ amt(row.qty) }}</td>
      <td>{{ (row.uom or "") | upper }}</td>
      <td class="r">{{ amt(row.rate) }}</td>
      <td class="r">{{ "%.1f"|format(frappe.utils.flt(row.custom_gst_percent)) }}%</td>
      <td class="r">{{ amt(row.net_amount or row.amount) }}</td>
    </tr>
    {% endfor %}
  </table>

  <!-- ===== HSN-wise GST breakup ===== -->
  <table class="g avoid">
    <colgroup><col style="width:20%"><col style="width:20%"><col style="width:20%"><col style="width:20%"><col style="width:20%"></colgroup>
    <tr><td class="sec" colspan="5">GST BREAKUP DETAILS (Statutory)</td></tr>
    <tr><th>HSN/SAC</th><th>Taxable Value</th><th>IGST</th><th>CGST</th><th>SGST</th></tr>
    {% set g = namespace(taxable=0, igst=0, cgst=0, sgst=0) %}
    {% for key in hsn_order %}
      {%- set h = hsn_rows[key] -%}
      {%- set tax = h.taxable * h.pct / 100 if (t.igst or t.cgst or t.sgst) else 0 -%}
      {%- set g.taxable = g.taxable + h.taxable -%}
      <tr>
        <td>{{ h.hsn }}</td>
        <td class="r">{{ amt(h.taxable) }}</td>
        {% if t.igst_mode %}
          {%- set g.igst = g.igst + tax -%}
          <td class="r">{{ amt(tax) }} ({{ "%g"|format(h.pct) }}%)</td><td class="r">0.00</td><td class="r">0.00</td>
        {% else %}
          {%- set g.cgst = g.cgst + tax / 2 -%}{%- set g.sgst = g.sgst + tax / 2 -%}
          <td class="r">0.00</td>
          <td class="r">{{ amt(tax / 2) }} ({{ "%g"|format(h.pct / 2) }}%)</td>
          <td class="r">{{ amt(tax / 2) }} ({{ "%g"|format(h.pct / 2) }}%)</td>
        {% endif %}
      </tr>
    {% endfor %}
    <tr class="tot">
      <td>TOTAL</td><td class="r">{{ amt(g.taxable) }}</td>
      <td class="r">{{ amt(t.igst) }}</td><td class="r">{{ amt(t.cgst) }}</td><td class="r">{{ amt(t.sgst) }}</td>
    </tr>
  </table>

  <!-- ===== totals ===== -->
  <table class="avoid">
    <colgroup><col style="width:65%"><col style="width:35%"></colgroup>
    <tr><td class="b">Total Net Item Value:</td><td class="r">{{ money(doc.net_total) }}</td></tr>
    <tr><td>Freight &amp; Cartage (Incoterms):</td><td class="r">{{ money(t.other) }}</td></tr>
    {% if frappe.utils.flt(doc.discount_amount) %}<tr><td>Discount:</td><td class="r">- {{ money(doc.discount_amount) }}</td></tr>{% endif %}
    <tr><td>Integrated Tax (IGST):</td><td class="r">{{ money(t.igst) }}</td></tr>
    <tr><td>Central Tax (CGST):</td><td class="r">{{ money(t.cgst) }}</td></tr>
    <tr><td>State Tax (SGST):</td><td class="r">{{ money(t.sgst) }}</td></tr>
    {% if frappe.utils.flt(doc.rounding_adjustment) %}<tr><td>Rounding Adjustment:</td><td class="r">{{ money(doc.rounding_adjustment) }}</td></tr>{% endif %}
    <tr class="grand"><td>GROSS ORDER VALUE:</td><td class="r">{{ money(doc.rounded_total or doc.grand_total) }}</td></tr>
  </table>
  {%- set words = (doc.in_words or "").replace("INR ", "").replace(",", "").replace(" And ", " ").replace(" only.", "").replace(" only", "").strip() -%}
  <div style="margin:-5px 0 9px;">Total Amount in Words: {{ words }} Indian Rupees Only</div>

  <!-- ===== terms: the Company master Default Buying Terms; without one, the fixed
       instructions the business supplied. Self-contained (no app Jinja method), so the
       block can also be pasted into the Print Format on a site running older code. ===== -->
  {% set _tc_name = frappe.db.get_value("Company", doc.company, "default_buying_terms") if doc.company else None %}
  {% set _tc = frappe.db.get_value("Terms and Conditions", _tc_name, ["terms", "disabled"], as_dict=True) if _tc_name else None %}
  {% if _tc and not _tc.disabled and (_tc.terms or "").strip() %}
  <style>
    .piw .po-terms p { margin: 0 0 2px; }
    .piw .po-terms ol, .piw .po-terms ul { margin: 0; padding-left: 16px; }
  </style>
  <table class="avoid">
    <tr><td class="sec">{{ _tc_name | upper }}</td></tr>
    <tr><td class="po-terms">{{ frappe.render_template(_tc.terms, {"doc": doc}) | safe }}</td></tr>
  </table>
  {% else %}
  <table class="avoid">
    <tr><td class="sec">ENTERPRISE AUDIT &amp; STANDARD DELIVERY INSTRUCTIONS</td></tr>
    <tr><td>1. Inspection &amp; QA Release: Acceptance of materials is contingent upon receiving QA lab release. Unloading does not constitute final commercial acceptance. Materials failing COA specifications will be quarantined at supplier risk.</td></tr>
    <tr><td>2. Documentation: Triplicate copies of Tax Invoice, Certificate of Analysis (COA), Delivery Challan, and E-Way Bill must accompany the dispatch vehicle.</td></tr>
    <tr><td>3. Invoice Matching: The PO Number ({{ doc.name }}) and line item numbers must be explicitly stated on your tax invoice to avoid settlement delays in SAP automated clearing.</td></tr>
    <tr><td>4. Late Delivery / LD Clause: Liquidated damages equal to 0.5% per week of delay up to a maximum of 5% of order value will apply unless prior written waiver is granted.</td></tr>
  </table>
  {% endif %}

  <!-- ===== the supplier's own instructions / T&C (Supplier master table), under the
       company's terms. Purchase notes 26 Nov 2026, point 3. ===== -->
  {% set _sup_tc = frappe.get_all("Supplier Instruction", filters={"parenttype": "Supplier", "parent": doc.supplier, "parentfield": "custom_supplier_instructions"}, fields=["instruction"], order_by="idx asc") if doc.supplier else [] %}
  {% if _sup_tc %}
  <table class="avoid">
    <tr><td class="sec">SUPPLIER INSTRUCTIONS / TERMS &amp; CONDITIONS</td></tr>
    {% for _t in _sup_tc %}<tr><td>{{ loop.index }}. {{ (_t.instruction or "") | e }}</td></tr>{% endfor %}
  </table>
  {% endif %}

  <!-- ===== signatures ===== -->
  <table class="avoid">
    <colgroup><col style="width:33.3%"><col style="width:33.3%"><col style="width:33.4%"></colgroup>
    <tr>
      <td>Prepared By: PURCHASE SPECIALIST<br>System Generated (Workflow Approved)<div class="sign"></div></td>
      <td>Verified By: PLANT HEAD / MATERIALS<br>Electronic Approval Stamp<div class="sign"></div></td>
      <td>For {{ doc.company | upper }}<br><br>AUTHORIZED SIGNATORY<div class="sign"></div></td>
    </tr>
  </table>
  <div class="foot">System ID: ALPINOS-ERP | Program: Purchase Order | User: {{ (frappe.db.get_value("User", doc.owner, "username") or doc.owner.split("@")[0]) | upper }} | {{ doc.name }}</div>

</div>
"""

_PO_HTML = _MACROS + _PO_HTML_RAW.replace("__STATE_CODES__", _jinja_dict(_GST_STATE_CODES)).replace("__ALPINO_LOGO__", _alpino_logo_data_uri())


def setup_purchase_order_print_format():
	"""The 'Purchase Order' print format on Purchase Order, made its default."""
	_upsert_print_format(PO_PF_NAME, PO_DOC_TYPE, _PO_HTML)
	_set_default_print_format(PO_DOC_TYPE, PO_PF_NAME)

def _set_default_print_format(doc_type, print_format):
	"""Make `print_format` the default the Print button opens for `doc_type`.

	Creating the format is not enough: DocType.default_print_format stays empty, so every
	Print button (inward_client frm.print_doc, the list page's frappe.set_route("print"))
	opened the auto-generated Standard layout and the user had to pick the module format
	from the dropdown every single time.

	Written with a Property Setter rather than doc.save(): saving a DocType in
	developer_mode rewrites its tracked JSON on disk, and Purchase Receipt/Purchase Order
	are ERPNext core files.
	"""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	if not (frappe.db.exists("DocType", doc_type) and frappe.db.exists("Print Format", print_format)):
		return
	if frappe.db.get_value("DocType", doc_type, "default_print_format") == print_format:
		return
	make_property_setter(
		doc_type, None, "default_print_format", print_format, "Data",
		for_doctype=True, validate_fields_for_doctype=False,
	)


def execute():
	"""Register every Purchase Inward module print format."""
	setup_purchase_inward_print_format()
	setup_qc_inspection_print_format()
	setup_qc_sample_sticker_print_format()
	setup_grn_print_format()
	setup_purchase_invoice_print_format()
	setup_debit_note_print_format()
	setup_purchase_order_print_format()
	# Task 296 / 312: the Print button must open the module format, not Standard.
	_set_default_print_format(INWARD_DOC_TYPE, INWARD_PF_NAME)
	_set_default_print_format(QC_DOC_TYPE, QC_PF_NAME)
