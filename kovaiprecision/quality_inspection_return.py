# Copyright (c) 2026, SD and Contributors
# See license.txt

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.model.meta import get_field_precision
from frappe.utils import cint, flt, get_datetime

import erpnext.controllers.sales_and_purchase_return as _return_ctrl
from erpnext.controllers.sales_and_purchase_return import StockOverReturnError
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import (
	make_purchase_return,
	make_purchase_return_against_rejected_warehouse,
)

RETURN_OPTION_FULL = "full"
RETURN_OPTION_REJECTED_ONLY = "rejected_only"
RETURN_OPTION_CUSTOM = "custom"
VALID_RETURN_OPTIONS = (RETURN_OPTION_FULL, RETURN_OPTION_REJECTED_ONLY, RETURN_OPTION_CUSTOM)

DEFAULT_QI_CUSTOM_FIELDNAME = "custom_quality_inspection"
PRECISION_EPSILON = 1e-9
_VALIDATION_PATCH_APPLIED = False


def apply_erpnext_return_validation_patch():
	"""Fix ERPNext v16 validate_quantity false positive when one PR warehouse column is 0.

	In ERPNext's validate_quantity, returning 0 from rejected_qty (while returning >0 from
	accepted qty) triggers 'Item has already been returned' if all rejected_qty was returned
	in an earlier return (and vice-versa for accepted qty).
	"""
	global _VALIDATION_PATCH_APPLIED
	if _VALIDATION_PATCH_APPLIED:
		return

	orig_validate_quantity = _return_ctrl.validate_quantity

	def _patched_validate_quantity(doc, key, args, ref, valid_items, already_returned_items):
		if doc.doctype == "Purchase Receipt" and not args.get("return_qty_from_rejected_warehouse"):
			qty_neg = flt(args.get("qty")) < 0
			rej_neg = flt(args.get("rejected_qty")) < 0
			existing = already_returned_items.get(key)
			if existing and (qty_neg or rej_neg):
				adjusted = dict(already_returned_items)
				entry = frappe._dict(existing)
				if qty_neg and flt(args.get("rejected_qty")) == 0:
					entry["rejected_qty"] = 0
				if rej_neg and flt(args.get("stock_qty")) == 0:
					entry["stock_qty"] = 0
				adjusted[key] = entry
				return orig_validate_quantity(doc, key, args, ref, valid_items, adjusted)

		return orig_validate_quantity(doc, key, args, ref, valid_items, already_returned_items)

	_return_ctrl.validate_quantity = _patched_validate_quantity
	_VALIDATION_PATCH_APPLIED = True


def ensure_return_validation_patch(doc=None, method=None):
	apply_erpnext_return_validation_patch()


apply_erpnext_return_validation_patch()


def get_qi_link_fieldname() -> str:
	"""Return the Purchase Receipt Link fieldname pointing to Quality Inspection."""
	meta = frappe.get_meta("Purchase Receipt")
	if meta.has_field(DEFAULT_QI_CUSTOM_FIELDNAME):
		return DEFAULT_QI_CUSTOM_FIELDNAME

	for df in meta.fields:
		if df.fieldtype == "Link" and df.options == "Quality Inspection":
			return df.fieldname

	existing = frappe.db.get_value(
		"Custom Field",
		{"dt": "Purchase Receipt", "fieldtype": "Link", "options": "Quality Inspection"},
		"fieldname",
	)
	return existing or DEFAULT_QI_CUSTOM_FIELDNAME


def ensure_quality_inspection_custom_field() -> str:
	"""Create the Quality Inspection Link field on Purchase Receipt if no equivalent exists."""
	meta = frappe.get_meta("Purchase Receipt")
	for df in meta.fields:
		if df.fieldtype == "Link" and df.options == "Quality Inspection":
			return df.fieldname

	existing = frappe.db.get_value(
		"Custom Field",
		{"dt": "Purchase Receipt", "fieldtype": "Link", "options": "Quality Inspection"},
		"fieldname",
	)
	if existing:
		return existing

	create_custom_fields(
		{
			"Purchase Receipt": [
				{
					"fieldname": DEFAULT_QI_CUSTOM_FIELDNAME,
					"label": "Quality Inspection",
					"fieldtype": "Link",
					"options": "Quality Inspection",
					"insert_after": "return_against",
					"read_only": 1,
					"no_copy": 1,
					"search_index": 1,
				}
			]
		},
		update=True,
	)
	frappe.clear_cache(doctype="Purchase Receipt")
	return DEFAULT_QI_CUSTOM_FIELDNAME


def _get_qty_precision() -> int:
	return get_field_precision(frappe.get_meta("Purchase Receipt Item").get_field("qty")) or 3


def _lock_purchase_receipt(pr_name: str):
	"""Acquire a row-level DB lock on the original Purchase Receipt to serialize return creation."""
	frappe.db.sql(
		"SELECT name FROM `tabPurchase Receipt` WHERE name = %s FOR UPDATE",
		(pr_name,),
	)


def _resolve_pr_item_row(qi_doc, pr_doc):
	"""Identify the exact Purchase Receipt Item row using child_row_reference (never item_code alone)."""
	child_ref = qi_doc.get("child_row_reference")
	if child_ref:
		for row in pr_doc.items:
			if row.name == child_ref:
				if row.item_code != qi_doc.item_code:
					frappe.throw(
						_(
							"Quality Inspection Item {0} does not match Purchase Receipt Item row {1} ({2})."
						).format(
							frappe.bold(qi_doc.item_code),
							frappe.bold(child_ref),
							frappe.bold(row.item_code),
						)
					)
				return row

		frappe.throw(
			_("Referenced Purchase Receipt Item row {0} was not found in Purchase Receipt {1}.").format(
				frappe.bold(child_ref),
				frappe.bold(pr_doc.name),
			)
		)

	linked_rows = [
		row
		for row in pr_doc.items
		if row.quality_inspection == qi_doc.name and row.item_code == qi_doc.item_code
	]
	if len(linked_rows) == 1:
		return linked_rows[0]

	frappe.throw(
		_(
			"Could not uniquely identify the source Purchase Receipt Item row for Quality Inspection {0}. "
			"Child Row Reference is missing."
		).format(frappe.bold(qi_doc.name))
	)


def _classify_return_row_quantities(row, pr_item, precision: int) -> tuple[float, float, float]:
	"""Return (accepted_qty, rejected_qty, total_qty) returned by a return row in source PR item UOM."""
	orig_cf = flt(pr_item.conversion_factor) or 1.0
	row_cf = flt(row.conversion_factor) or orig_cf
	cf_ratio = row_cf / orig_cf

	qty_abs = abs(flt(row.qty)) * cf_ratio
	rejected_abs = abs(flt(row.rejected_qty)) * cf_ratio

	from_rejected_wh = bool(
		cint(row.return_qty_from_rejected_warehouse)
		or (
			row.warehouse
			and pr_item.rejected_warehouse
			and row.warehouse == pr_item.rejected_warehouse
			and row.warehouse != pr_item.warehouse
		)
	)

	if from_rejected_wh:
		accepted = 0.0
		rejected = flt(qty_abs + rejected_abs, precision)
	else:
		accepted = flt(qty_abs, precision)
		rejected = flt(rejected_abs, precision)

	total = flt(accepted + rejected, precision)
	return accepted, rejected, total


def _get_existing_returned_qty_breakdown(
	pr_name: str,
	pr_item,
	exclude_return_name: str | None = None,
	for_update: bool = False,
) -> dict:
	"""Compute submitted and draft returned quantities (excluding cancelled/discarded) for a PR item."""
	precision = _get_qty_precision()

	pr_table = frappe.qb.DocType("Purchase Receipt")
	pri_table = frappe.qb.DocType("Purchase Receipt Item")

	query = (
		frappe.qb.from_(pr_table)
		.inner_join(pri_table)
		.on(pri_table.parent == pr_table.name)
		.select(
			pr_table.name.as_("parent_name"),
			pr_table.docstatus,
			pri_table.qty,
			pri_table.rejected_qty,
			pri_table.warehouse,
			pri_table.rejected_warehouse,
			pri_table.conversion_factor,
			pri_table.return_qty_from_rejected_warehouse,
		)
		.where(
			(pr_table.is_return == 1)
			& (pr_table.return_against == pr_name)
			& (pr_table.docstatus.isin([0, 1]))
			& (pri_table.purchase_receipt_item == pr_item.name)
		)
	)
	if exclude_return_name:
		query = query.where(pr_table.name != exclude_return_name)
	if for_update:
		query = query.for_update()

	rows = query.run(as_dict=True)

	submitted_accepted = 0.0
	submitted_rejected = 0.0
	draft_accepted = 0.0
	draft_rejected = 0.0
	draft_names = []

	for row in rows:
		acc, rej, _ = _classify_return_row_quantities(row, pr_item, precision)
		if row.docstatus == 1:
			submitted_accepted = flt(submitted_accepted + acc, precision)
			submitted_rejected = flt(submitted_rejected + rej, precision)
		else:
			draft_accepted = flt(draft_accepted + acc, precision)
			draft_rejected = flt(draft_rejected + rej, precision)
			if row.parent_name not in draft_names:
				draft_names.append(row.parent_name)

	returned_accepted = flt(submitted_accepted + draft_accepted, precision)
	returned_rejected = flt(submitted_rejected + draft_rejected, precision)
	submitted_total = flt(submitted_accepted + submitted_rejected, precision)
	draft_total = flt(draft_accepted + draft_rejected, precision)
	previously_returned = flt(returned_accepted + returned_rejected, precision)

	orig_accepted = flt(pr_item.qty, precision)
	orig_rejected = flt(pr_item.rejected_qty, precision)
	orig_received = flt(pr_item.received_qty, precision) or flt(orig_accepted + orig_rejected, precision)

	remaining_accepted = max(0.0, flt(orig_accepted - returned_accepted, precision))
	remaining_rejected = max(0.0, flt(orig_rejected - returned_rejected, precision))
	remaining_returnable = max(0.0, flt(orig_received - previously_returned, precision))

	return {
		"orig_received_qty": orig_received,
		"orig_accepted_qty": orig_accepted,
		"orig_rejected_qty": orig_rejected,
		"submitted_accepted_qty": submitted_accepted,
		"submitted_rejected_qty": submitted_rejected,
		"draft_accepted_qty": draft_accepted,
		"draft_rejected_qty": draft_rejected,
		"submitted_qty": submitted_total,
		"draft_qty": draft_total,
		"returned_accepted_qty": returned_accepted,
		"returned_rejected_qty": returned_rejected,
		"previously_returned_qty": previously_returned,
		"remaining_accepted_qty": remaining_accepted,
		"remaining_rejected_qty": remaining_rejected,
		"remaining_returnable_qty": remaining_returnable,
		"existing_draft_returns": draft_names,
	}


def _validate_qi_and_pr_preconditions(qi_doc) -> tuple:
	"""Validate Quality Inspection and its referenced Purchase Receipt; return (pr_doc, pr_item)."""
	if qi_doc.docstatus == 2 or qi_doc.status == "Cancelled":
		frappe.throw(_("Cannot return stock from a cancelled Quality Inspection."))

	if qi_doc.inspection_type != "Incoming":
		frappe.throw(_("Return Stock is only allowed for Incoming Quality Inspections."))

	if qi_doc.status != "Rejected":
		frappe.throw(_("Return Stock is only allowed when Quality Inspection Status is Rejected."))

	if qi_doc.reference_type != "Purchase Receipt" or not qi_doc.reference_name:
		frappe.throw(_("Quality Inspection must reference a Purchase Receipt."))

	if not frappe.db.exists("Purchase Receipt", qi_doc.reference_name):
		frappe.throw(_("Referenced Purchase Receipt {0} does not exist.").format(qi_doc.reference_name))

	frappe.has_permission("Purchase Receipt", "read", doc=qi_doc.reference_name, throw=True)
	pr_doc = frappe.get_doc("Purchase Receipt", qi_doc.reference_name)

	if pr_doc.docstatus != 1:
		frappe.throw(
			_("Referenced Purchase Receipt {0} must be submitted before creating a Purchase Return.").format(
				frappe.bold(pr_doc.name)
			)
		)

	if cint(pr_doc.is_return):
		frappe.throw(_("Cannot create a Purchase Return against another Purchase Return."))

	pr_item = _resolve_pr_item_row(qi_doc, pr_doc)
	return pr_doc, pr_item


def _validate_uom_precision(qty: float, uom: str, stock_uom: str, conversion_factor: float, precision: int):
	if qty <= 0:
		frappe.throw(_("Return quantity must be greater than zero."))

	if abs(flt(qty) - flt(qty, precision)) > PRECISION_EPSILON:
		frappe.throw(
			_("Return quantity {0} exceeds allowed precision of {1} decimal places.").format(qty, precision)
		)

	if uom and cint(frappe.get_cached_value("UOM", uom, "must_be_whole_number")):
		if abs(flt(qty) - round(flt(qty))) > PRECISION_EPSILON:
			frappe.throw(
				_("Return quantity must be a whole number for UOM {0}.").format(frappe.bold(uom))
			)

	if stock_uom and cint(frappe.get_cached_value("UOM", stock_uom, "must_be_whole_number")):
		stock_qty = flt(qty) * (flt(conversion_factor) or 1.0)
		if abs(stock_qty - round(stock_qty)) > PRECISION_EPSILON:
			frappe.throw(
				_("Stock quantity ({0}) must be a whole number for Stock UOM {1}.").format(
					stock_qty, frappe.bold(stock_uom)
				)
			)


def _allocate_return_quantities(
	return_option: str,
	breakdown: dict,
	uom: str,
	stock_uom: str,
	conversion_factor: float,
	precision: int,
	custom_qty: float | None = None,
) -> tuple[float, float, float]:
	"""Validate return_option/custom_qty and allocate quantities to rejected then accepted warehouses."""
	if return_option not in VALID_RETURN_OPTIONS:
		frappe.throw(_("Invalid return option: {0}.").format(return_option))

	remaining_accepted = breakdown["remaining_accepted_qty"]
	remaining_rejected = breakdown["remaining_rejected_qty"]
	remaining_total = breakdown["remaining_returnable_qty"]

	if remaining_total <= 0:
		frappe.throw(_("No remaining returnable quantity is available."), StockOverReturnError)

	if return_option == RETURN_OPTION_FULL:
		accepted_to_return = remaining_accepted
		rejected_to_return = remaining_rejected
		total_to_return = flt(accepted_to_return + rejected_to_return, precision)
		if total_to_return <= 0:
			frappe.throw(_("No remaining returnable quantity is available."), StockOverReturnError)
		return accepted_to_return, rejected_to_return, total_to_return

	if return_option == RETURN_OPTION_REJECTED_ONLY:
		if remaining_rejected <= 0:
			frappe.throw(_("No remaining rejected quantity is available to return."), StockOverReturnError)
		return 0.0, remaining_rejected, remaining_rejected

	# Custom return quantity: allocate rejected stock first, then accepted stock.
	if custom_qty is None or custom_qty == "":
		frappe.throw(_("Please enter a custom return quantity."))

	try:
		requested_qty = float(custom_qty)
	except (TypeError, ValueError):
		frappe.throw(_("Custom return quantity must be a valid number."))

	_validate_uom_precision(requested_qty, uom, stock_uom, conversion_factor, precision)
	requested_qty = flt(requested_qty, precision)

	if requested_qty > remaining_total + PRECISION_EPSILON:
		frappe.throw(
			_("Requested return quantity ({0}) exceeds remaining returnable quantity ({1}).").format(
				requested_qty, remaining_total
			),
			StockOverReturnError,
		)

	rejected_to_return = flt(min(requested_qty, remaining_rejected), precision)
	accepted_to_return = flt(requested_qty - rejected_to_return, precision)

	if accepted_to_return > remaining_accepted + PRECISION_EPSILON:
		frappe.throw(
			_("Allocated accepted quantity ({0}) exceeds remaining accepted quantity ({1}).").format(
				accepted_to_return, remaining_accepted
			),
			StockOverReturnError,
		)

	return accepted_to_return, rejected_to_return, requested_qty


def _populate_rejected_serial_batch_fields(pr_doc, pr_item, target_row, rejected_to_return: float):
	"""Populate legacy serial/batch fields for rejected-only return when accepted qty is 0 on a bundled item."""
	from erpnext.controllers.sales_and_purchase_return import (
		available_serial_batch_for_return,
		filter_serial_batches,
	)

	available = available_serial_batch_for_return(
		"purchase_receipt_item", "Purchase Receipt Item", [pr_item.name], is_rejected=True
	)
	data = available.get(pr_item.name)
	if not data:
		return

	proxy_row = frappe._dict(
		{
			"item_code": pr_item.item_code,
			"rejected_warehouse": pr_item.rejected_warehouse,
			"stock_qty": -1 * flt(rejected_to_return) * (flt(pr_item.conversion_factor) or 1.0),
			"qty": -1 * flt(rejected_to_return),
		}
	)
	filtered = filter_serial_batches(
		pr_doc, data, proxy_row, warehouse_field="rejected_warehouse", qty_field="stock_qty"
	)
	if filtered.get("serial_nos"):
		target_row.use_serial_batch_fields = 1
		target_row.serial_no = ""
		target_row.rejected_serial_no = "\n".join(filtered["serial_nos"])
	elif filtered.get("batches"):
		batches = [b for b, q in filtered["batches"].items() if q > 0]
		if len(batches) == 1:
			target_row.use_serial_batch_fields = 1
			target_row.batch_no = batches[0]


def _trim_non_bundled_serial_nos(target_row, accepted_qty: float, rejected_qty: float):
	"""Trim non-bundled serial_no / rejected_serial_no to match partial return quantities."""
	if not cint(target_row.get("use_serial_batch_fields")):
		return

	from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos

	if target_row.get("serial_no"):
		serials = get_serial_nos(target_row.serial_no)
		needed = cint(accepted_qty)
		if needed <= 0:
			target_row.serial_no = ""
		elif len(serials) > needed:
			target_row.serial_no = "\n".join(serials[:needed])

	if target_row.get("rejected_serial_no"):
		rej_serials = get_serial_nos(target_row.rejected_serial_no)
		needed_rej = cint(rejected_qty)
		if needed_rej <= 0:
			target_row.rejected_serial_no = ""
		elif len(rej_serials) > needed_rej:
			target_row.rejected_serial_no = "\n".join(rej_serials[:needed_rej])


def _build_purchase_return_doc(
	qi_doc,
	pr_doc,
	pr_item,
	breakdown: dict,
	accepted_to_return: float,
	rejected_to_return: float,
	precision: int,
):
	"""Create an unsaved Draft Purchase Return using ERPNext's standard Purchase Return mapper."""
	if accepted_to_return > 0 and not pr_item.warehouse:
		frappe.throw(_("Accepted Warehouse is missing on Purchase Receipt Item {0}.").format(pr_item.idx))
	if rejected_to_return > 0 and not pr_item.rejected_warehouse:
		frappe.throw(_("Rejected Warehouse is missing on Purchase Receipt Item {0}.").format(pr_item.idx))

	# Use standard rejected-warehouse mapper only when source PR item has 0 accepted qty
	# (item_condition in make_return_doc skips rows with source_doc.qty == 0 unless
	# return_against_rejected_qty=True). When source_doc.qty > 0, keep return_qty_from_rejected_warehouse=0
	# and set rejected_qty=-rejected_to_return so subsequent accepted-warehouse returns do not trigger
	# ERPNext's validate_quantity StockOverReturnError on stock_qty.
	use_rejected_mapper = bool(
		accepted_to_return == 0
		and rejected_to_return > 0
		and flt(pr_item.qty, precision) == 0
	)

	if use_rejected_mapper:
		return_doc = make_purchase_return_against_rejected_warehouse(pr_doc.name)
	else:
		return_doc = make_purchase_return(pr_doc.name)

	matched_rows = [row for row in return_doc.items if row.purchase_receipt_item == pr_item.name]
	if not matched_rows:
		frappe.throw(
			_("Failed to map Purchase Receipt Item {0} into Purchase Return.").format(
				frappe.bold(pr_item.name)
			)
		)

	target_row = matched_rows[0]
	target_row.idx = 1
	return_doc.set("items", [target_row])

	conversion_factor = flt(target_row.conversion_factor) or flt(pr_item.conversion_factor) or 1.0

	if use_rejected_mapper:
		target_row.warehouse = pr_item.rejected_warehouse
		target_row.qty = -1 * flt(rejected_to_return, precision)
		target_row.stock_qty = -1 * flt(rejected_to_return * conversion_factor, precision)
		target_row.rejected_qty = 0.0
		target_row.rejected_warehouse = ""
		target_row.received_qty = target_row.qty
		target_row.received_stock_qty = target_row.stock_qty
		target_row.return_qty_from_rejected_warehouse = 1
		if cint(target_row.use_serial_batch_fields) and pr_item.rejected_serial_no:
			target_row.serial_no = pr_item.rejected_serial_no
			target_row.rejected_serial_no = ""
		_trim_non_bundled_serial_nos(target_row, rejected_to_return, 0.0)
	else:
		target_row.warehouse = pr_item.warehouse
		target_row.qty = -1 * flt(accepted_to_return, precision)
		target_row.stock_qty = -1 * flt(accepted_to_return * conversion_factor, precision)
		target_row.rejected_qty = -1 * flt(rejected_to_return, precision)
		target_row.rejected_warehouse = pr_item.rejected_warehouse if rejected_to_return > 0 else ""
		target_row.received_qty = -1 * flt(accepted_to_return + rejected_to_return, precision)
		target_row.received_stock_qty = -1 * flt(
			(accepted_to_return + rejected_to_return) * conversion_factor, precision
		)
		target_row.return_qty_from_rejected_warehouse = 0
		if (
			accepted_to_return == 0
			and rejected_to_return > 0
			and not cint(target_row.use_serial_batch_fields)
			and pr_item.get("rejected_serial_and_batch_bundle")
		):
			_populate_rejected_serial_batch_fields(pr_doc, pr_item, target_row, rejected_to_return)
		_trim_non_bundled_serial_nos(target_row, accepted_to_return, rejected_to_return)

	# Ensure return posting datetime is never before original Purchase Receipt posting datetime.
	return_dt = get_datetime(f"{return_doc.posting_date} {return_doc.posting_time or '00:00:00'}")
	pr_dt = get_datetime(f"{pr_doc.posting_date} {pr_doc.posting_time or '00:00:00'}")
	if return_dt < pr_dt:
		return_doc.posting_date = pr_doc.posting_date
		return_doc.posting_time = pr_doc.posting_time
		return_doc.set_posting_time = 1

	qi_fieldname = ensure_quality_inspection_custom_field()
	return_doc.is_return = 1
	return_doc.return_against = pr_doc.name
	return_doc.set(qi_fieldname, qi_doc.name)

	return_doc.run_method("calculate_taxes_and_totals")
	return return_doc


@frappe.whitelist()
def check_return_stock_eligibility(quality_inspection: str) -> dict:
	"""Check whether the Return Stock button should be shown on a Quality Inspection."""
	if not quality_inspection or not frappe.db.exists("Quality Inspection", quality_inspection):
		return {"eligible": False}

	qi_doc = frappe.get_doc("Quality Inspection", quality_inspection)
	frappe.has_permission("Quality Inspection", "read", doc=qi_doc, throw=True)

	if (
		qi_doc.docstatus == 2
		or qi_doc.status != "Rejected"
		or qi_doc.inspection_type != "Incoming"
		or qi_doc.reference_type != "Purchase Receipt"
		or not qi_doc.reference_name
		or not frappe.db.exists("Purchase Receipt", qi_doc.reference_name)
	):
		return {"eligible": False}

	if not frappe.has_permission("Purchase Receipt", "read", doc=qi_doc.reference_name):
		return {"eligible": False}

	pr_doc = frappe.get_doc("Purchase Receipt", qi_doc.reference_name)
	if pr_doc.docstatus != 1 or cint(pr_doc.is_return):
		return {"eligible": False}

	try:
		pr_item = _resolve_pr_item_row(qi_doc, pr_doc)
	except frappe.ValidationError:
		return {"eligible": False}

	breakdown = _get_existing_returned_qty_breakdown(pr_doc.name, pr_item)
	return {
		"eligible": breakdown["remaining_returnable_qty"] > 0,
		"remaining_returnable_qty": breakdown["remaining_returnable_qty"],
		"remaining_accepted_qty": breakdown["remaining_accepted_qty"],
		"remaining_rejected_qty": breakdown["remaining_rejected_qty"],
	}


@frappe.whitelist()
def get_purchase_receipt_return_details(quality_inspection: str) -> dict:
	"""Return original Purchase Receipt Item details and remaining returnable quantities for QI."""
	if not quality_inspection:
		frappe.throw(_("Quality Inspection is required."))

	qi_doc = frappe.get_doc("Quality Inspection", quality_inspection)
	frappe.has_permission("Quality Inspection", "read", doc=qi_doc, throw=True)

	pr_doc, pr_item = _validate_qi_and_pr_preconditions(qi_doc)
	precision = _get_qty_precision()
	breakdown = _get_existing_returned_qty_breakdown(pr_doc.name, pr_item)
	must_be_whole = cint(frappe.get_cached_value("UOM", pr_item.uom, "must_be_whole_number")) if pr_item.uom else 0

	return {
		"quality_inspection": qi_doc.name,
		"supplier": pr_doc.supplier,
		"supplier_name": pr_doc.supplier_name,
		"purchase_receipt": pr_doc.name,
		"purchase_receipt_item": pr_item.name,
		"posting_date": str(pr_doc.posting_date),
		"item_code": pr_item.item_code,
		"item_name": pr_item.item_name,
		"uom": pr_item.uom,
		"stock_uom": pr_item.stock_uom,
		"conversion_factor": flt(pr_item.conversion_factor) or 1.0,
		"must_be_whole_number": must_be_whole,
		"qty_precision": precision,
		"received_qty": breakdown["orig_received_qty"],
		"accepted_qty": breakdown["orig_accepted_qty"],
		"rejected_qty": breakdown["orig_rejected_qty"],
		"previously_returned_qty": breakdown["previously_returned_qty"],
		"submitted_returned_qty": breakdown["submitted_qty"],
		"draft_returned_qty": breakdown["draft_qty"],
		"remaining_returnable_qty": breakdown["remaining_returnable_qty"],
		"remaining_accepted_qty": breakdown["remaining_accepted_qty"],
		"remaining_rejected_qty": breakdown["remaining_rejected_qty"],
		"existing_draft_returns": breakdown["existing_draft_returns"],
		"accepted_warehouse": pr_item.warehouse,
		"rejected_warehouse": pr_item.rejected_warehouse,
		"rate": flt(pr_item.rate),
		"currency": pr_doc.currency,
	}


@frappe.whitelist()
def create_purchase_return_from_qi(
	quality_inspection: str,
	return_option: str,
	custom_qty: float | str | None = None,
) -> dict:
	"""Validate return request under DB lock and create a Draft Purchase Return via ERPNext mapper."""
	if not quality_inspection:
		frappe.throw(_("Quality Inspection is required."))

	apply_erpnext_return_validation_patch()

	max_attempts = 3
	for attempt in range(max_attempts):
		try:
			qi_doc = frappe.get_doc("Quality Inspection", quality_inspection)
			frappe.has_permission("Quality Inspection", "read", doc=qi_doc, throw=True)
			frappe.has_permission("Purchase Receipt", "create", throw=True)

			if qi_doc.reference_type == "Purchase Receipt" and qi_doc.reference_name:
				if frappe.db.exists("Purchase Receipt", qi_doc.reference_name):
					_lock_purchase_receipt(qi_doc.reference_name)

			# Reload after acquiring lock to ensure fresh state.
			qi_doc.reload()
			pr_doc, pr_item = _validate_qi_and_pr_preconditions(qi_doc)

			precision = _get_qty_precision()
			breakdown = _get_existing_returned_qty_breakdown(pr_doc.name, pr_item, for_update=True)
			conversion_factor = flt(pr_item.conversion_factor) or 1.0

			accepted_to_return, rejected_to_return, total_to_return = _allocate_return_quantities(
				return_option=return_option,
				breakdown=breakdown,
				uom=pr_item.uom,
				stock_uom=pr_item.stock_uom,
				conversion_factor=conversion_factor,
				precision=precision,
				custom_qty=custom_qty,
			)

			return_doc = _build_purchase_return_doc(
				qi_doc=qi_doc,
				pr_doc=pr_doc,
				pr_item=pr_item,
				breakdown=breakdown,
				accepted_to_return=accepted_to_return,
				rejected_to_return=rejected_to_return,
				precision=precision,
			)
			return_doc.insert()

			return {
				"purchase_return": return_doc.name,
				"accepted_qty": accepted_to_return,
				"rejected_qty": rejected_to_return,
				"total_qty": total_to_return,
				"accepted_warehouse": pr_item.warehouse if accepted_to_return > 0 else None,
				"rejected_warehouse": pr_item.rejected_warehouse if rejected_to_return > 0 else None,
			}
		except frappe.QueryDeadlockError:
			if attempt >= max_attempts - 1:
				raise
			frappe.db.rollback()


def validate_purchase_return_limits(doc, method=None):
	"""Revalidate return quantities against submitted and draft returns on validate and before_submit."""
	if doc.docstatus == 2 or getattr(doc, "_action", None) == "cancel":
		return

	if not cint(doc.is_return) or not doc.return_against:
		return

	if not frappe.db.exists("Purchase Receipt", doc.return_against):
		return

	_lock_purchase_receipt(doc.return_against)

	precision = _get_qty_precision()
	orig_items = {
		row.name: row
		for row in frappe.get_all(
			"Purchase Receipt Item",
			filters={"parent": doc.return_against},
			fields=[
				"name",
				"item_code",
				"qty",
				"rejected_qty",
				"received_qty",
				"warehouse",
				"rejected_warehouse",
				"conversion_factor",
			],
		)
	}

	exclude_name = None if doc.is_new() else doc.name

	for row in doc.get("items") or []:
		if not row.purchase_receipt_item:
			continue

		pr_item = orig_items.get(row.purchase_receipt_item)
		if not pr_item:
			continue

		breakdown = _get_existing_returned_qty_breakdown(
			doc.return_against, pr_item, exclude_return_name=exclude_name, for_update=True
		)
		curr_acc, curr_rej, curr_tot = _classify_return_row_quantities(row, pr_item, precision)

		if curr_tot > breakdown["remaining_returnable_qty"] + PRECISION_EPSILON:
			frappe.throw(
				_(
					"Row #{0}: Return quantity ({1}) for Item {2} exceeds remaining returnable quantity ({3}) "
					"after accounting for existing submitted/draft returns."
				).format(row.idx, curr_tot, frappe.bold(row.item_code), breakdown["remaining_returnable_qty"]),
				StockOverReturnError,
			)

		if curr_acc > breakdown["remaining_accepted_qty"] + PRECISION_EPSILON:
			frappe.throw(
				_(
					"Row #{0}: Accepted warehouse return quantity ({1}) for Item {2} exceeds remaining "
					"accepted quantity ({3})."
				).format(row.idx, curr_acc, frappe.bold(row.item_code), breakdown["remaining_accepted_qty"]),
				StockOverReturnError,
			)

		if curr_rej > breakdown["remaining_rejected_qty"] + PRECISION_EPSILON:
			frappe.throw(
				_(
					"Row #{0}: Rejected warehouse return quantity ({1}) for Item {2} exceeds remaining "
					"rejected quantity ({3})."
				).format(row.idx, curr_rej, frappe.bold(row.item_code), breakdown["remaining_rejected_qty"]),
				StockOverReturnError,
			)
