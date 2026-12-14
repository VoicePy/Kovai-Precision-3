# Copyright (c) 2026, SD and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, getdate
from collections import defaultdict
from statistics import pstdev



def execute(filters: dict | None = None):
	filters = frappe._dict(filters or {})
	
	validate_filters(filters)
	
	settings = get_settings()
	
	receipt_data = get_purchase_receipt_data(filters)
	
	inspection_data = get_inspection_data(filters)
	
	delivery_data = get_delivery_data(receipt_data)
	
	complaint_data = get_complaint_data(filters)
	
	data = calculate_performance(
        receipt_data,
        inspection_data,
        delivery_data,
        complaint_data,
        settings
    )
	
	calculate_scores(data, settings)
	
	rank_suppliers(data)
	
	return get_columns(), data

def validate_filters(filters):

    if not filters.get("from_date") or not filters.get("to_date"):
        frappe.throw(_("Please select From Date and To Date."))

    if getdate(filters.from_date) > getdate(filters.to_date):
        frappe.throw(_("From Date cannot be greater than To Date."))

    if not filters.get("supplier") and not filters.get("item_code"):
        pass

    if not frappe.defaults.get_user_default("Company"):
        frappe.throw(_("Please set your default Company."))

def execute_snapshot_report(filters: dict | None = None):
	"""Return columns and data for the report.

	This is the main entry point for snapshot report. When 'Synced
	Report' is enabled in report, framework will call this method
	every time the report is refreshed or a filter is updated. It
	accepts the same filters as normal execute. But a utility method -
	get_latest_sync, is also imported.

	"""
	from frappe.database.duckdb.database import get_latest_sync

	columns = get_columns()
	data = get_data()

	return columns, data

def get_columns() -> list[dict]:
	"""Return columns for the report.

	One field definition per column, just like a DocType field definition.
	"""
	return [
        {
            "label": "Item",
            "fieldname": "item_code",
            "fieldtype": "Link",
            "options": "Item",
            "width": 150
        },
        {
            "label": "Supplier",
            "fieldname": "supplier",
            "fieldtype": "Link",
            "options": "Supplier",
            "width": 150
        },
        {
            "label": "Total Receipts",
            "fieldname": "total_receipts",
            "fieldtype": "Int",
            "width": 100
        },
        {
            "label": "Received Qty",
            "fieldname": "received_qty",
            "fieldtype": "Float",
            "width": 110
        },
        {
            "label": "Accepted Qty",
            "fieldname": "accepted_qty",
            "fieldtype": "Float",
            "width": 110
        },
        {
            "label": "Rejected Qty",
            "fieldname": "rejected_qty",
            "fieldtype": "Float",
            "width": 110
        },
        {
            "label": "Rejection %",
            "fieldname": "rejection_rate",
            "fieldtype": "Percent",
            "width": 100
        },
        {
            "label": "Failed Inspections",
            "fieldname": "failed_inspections",
            "fieldtype": "Int",
            "width": 120
        },
        {
            "label": "On-Time Delivery %",
            "fieldname": "on_time_percentage",
            "fieldtype": "Percent",
            "width": 130
        },
        {
            "label": "Average Purchase Price",
            "fieldname": "average_price",
            "fieldtype": "Currency",
            "width": 150
        },
        {
            "label": "Cost Per Accepted Unit",
            "fieldname": "cost_per_accepted",
            "fieldtype": "Currency",
            "width": 150
        },
        {
            "label": "Quality Score",
            "fieldname": "quality_score",
            "fieldtype": "Float",
            "width": 110
        },
        {
            "label": "Delivery Score",
            "fieldname": "delivery_score",
            "fieldtype": "Float",
            "width": 110
        },
        {
            "label": "Price Score",
            "fieldname": "price_score",
            "fieldtype": "Float",
            "width": 100
        },
        {
            "label": "Consistency Score",
            "fieldname": "consistency_score",
            "fieldtype": "Float",
            "width": 120
        },
        {
            "label": "Responsiveness Score",
            "fieldname": "responsiveness_score",
            "fieldtype": "Float",
            "width": 130
        },
        {
            "label": "Overall Score",
            "fieldname": "overall_score",
            "fieldtype": "Float",
            "width": 110
        },
        {
            "label": "Score Coverage",
            "fieldname": "score_coverage",
            "fieldtype": "Percent",
            "width": 110
        },
        {
            "label": "Ranking",
            "fieldname": "ranking",
            "fieldtype": "Int",
            "width": 80
        }
    ]


def get_data() -> list[list]:
	"""Return data for the report.

	The report data is a list of rows, with each row being a list of cell values.
	"""
	return [
		["Row 1", 1],
		["Row 2", 2],
	]


def rank_suppliers(data):

    grouped = defaultdict(list)

    for row in data:
        grouped[row["item_code"]].append(row)

    for item, rows in grouped.items():

        ranked = sorted(
            rows,
            key=lambda d: (
                d["overall_score"] is not None,
                d["overall_score"] or -1
            ),
            reverse=True
        )

        rank = 0
        previous_score = None

        for row in ranked:

            score = row["overall_score"]

            if score is None:
                row["ranking"] = None
                continue

            if score != previous_score:
                rank += 1

            row["ranking"] = rank
            previous_score = score

def calculate_scores(data, settings):

    # Price comparison must be within the same Item.
    lowest_price = {}

    for row in data:

        price = row["cost_per_accepted"]

        if price is None or price <= 0:
            continue

        item = row["item_code"]

        lowest_price[item] = min(
            lowest_price.get(item, price),
            price
        )

    for row in data:

        # QUALITY SCORE
        quality_score = None

        if row["inspection_count"] >= settings.minimum_inspections:
            quality_score = max(
                0,
                100 - row["rejection_rate"]
            )

            quality_score = min(100, quality_score)

        # DELIVERY SCORE
        delivery_score = None

        if (
            row["on_time_percentage"] is not None
            and row["total_receipts"] >= settings.minimum_receipts
        ):
            target = settings.target_on_time_delivery

            if target > 0:
                delivery_score = min(
                    100,
                    row["on_time_percentage"] / target * 100
                )

        # PRICE SCORE
        price_score = None

        if (
            settings.enable_price_scoring
            and row["cost_per_accepted"] is not None
            and row["cost_per_accepted"] > 0
        ):
            cheapest = lowest_price.get(row["item_code"])

            if cheapest:
                price_score = min(
                    100,
                    cheapest / row["cost_per_accepted"] * 100
                )

        # CONSISTENCY SCORE
        consistency_score = None

        if (
            settings.enable_consistency_scoring
            and row["rejection_variation"] is not None
        ):
            limit = settings.rejection_variation_limit

            if limit > 0:
                consistency_score = max(
                    0,
                    100 - (
                        row["rejection_variation"] / limit * 100
                    )
                )

        # RESPONSIVENESS SCORE
        responsiveness_score = None

        if (
            settings.enable_responsiveness_scoring
            and row["avg_response"] is not None
            and row["avg_resolution"] is not None
        ):
            response_target = settings.target_response_hours
            resolution_target = settings.target_resolution_days

            if response_target > 0 and resolution_target > 0:

                response_score = min(
                    100,
                    response_target / max(row["avg_response"], 0.01) * 100
                )

                resolution_score = min(
                    100,
                    resolution_target / max(row["avg_resolution"], 0.01) * 100
                )

                responsiveness_score = (
                    response_score + resolution_score
                ) / 2

        scores = {
            "quality_score": quality_score,
            "delivery_score": delivery_score,
            "price_score": price_score,
            "consistency_score": consistency_score,
            "responsiveness_score": responsiveness_score
        }

        weights = {
            "quality_score": settings.quality_weight,
            "delivery_score": settings.delivery_weight,
            "price_score": settings.price_weight,
            "consistency_score": settings.consistency_weight,
            "responsiveness_score": settings.responsiveness_weight
        }

        # Exclude unavailable categories and redistribute their
        # weights proportionally across available categories.
        available = [
            (name, score, weights[name])
            for name, score in scores.items()
            if score is not None and weights[name] > 0
        ]

        total_weight = sum(weight for _, _, weight in available)

        overall = (
            sum(score * weight for _, score, weight in available)
            / total_weight
            if total_weight else None
        )

        row.update(scores)
        row["overall_score"] = overall
        row["score_coverage"] = total_weight

def calculate_performance(
    receipts,
    inspections,
    deliveries,
    complaints,
    settings
):

    grouped = defaultdict(list)

    for row in receipts:

        key = (row["item_code"], row["supplier"])

        grouped[key].append(row)

    result = []

    for (item_code, supplier), rows in grouped.items():

        received = sum(d["received_qty"] for d in rows)
        accepted = sum(d["accepted_qty"] for d in rows)
        rejected = sum(d["rejected_qty"] for d in rows)

        rejection_rate = (
            rejected / received * 100
            if received else 0
        )

        failed = 0
        inspection_count = 0

        for row in rows:

            key = (row["receipt"], item_code)

            failed += inspections[key]["failed_inspections"]
            inspection_count += inspections[key]["inspection_count"]

        on_time = 0
        delayed = 0
        eligible_qty = 0

        for row in rows:

            delivery = deliveries.get(row["receipt_item"])

            if delivery is None:
                continue

            on_time += delivery["on_time_qty"]
            delayed += delivery["delayed_qty"]
            eligible_qty += (
                delivery["on_time_qty"] + delivery["delayed_qty"]
            )

        on_time_percentage = (
            on_time / eligible_qty * 100
            if eligible_qty else None
        )

        total_cost = sum(
            d["received_qty"] * d["rate"]
            for d in rows
        )

        average_price = (
            sum(d["received_qty"] * d["rate"] for d in rows) / received
            if received else 0
        )

        cost_per_accepted = (
            total_cost / accepted
            if accepted else None
        )

        rejection_rates = [
            d["rejected_qty"] / d["received_qty"] * 100
            for d in rows
            if d["received_qty"] > 0
        ]

        rejection_variation = (
            pstdev(rejection_rates)
            if len(rejection_rates) >= 2 else None
        )

        supplier_complaints = complaints.get(supplier, [])

        avg_response = (
            sum(d["response_time"] for d in supplier_complaints)
            / len(supplier_complaints)
            if supplier_complaints else None
        )

        avg_resolution = (
            sum(d["resolution_time"] for d in supplier_complaints)
            / len(supplier_complaints)
            if supplier_complaints else None
        )

        result.append({
            "item_code": item_code,
            "supplier": supplier,
            "total_receipts": len(set(d["receipt"] for d in rows)),
            "received_qty": received,
            "accepted_qty": accepted,
            "rejected_qty": rejected,
            "rejection_rate": rejection_rate,
            "failed_inspections": failed,
            "inspection_count": inspection_count,
            "on_time_deliveries": on_time,
            "delayed_deliveries": delayed,
            "on_time_percentage": on_time_percentage,
            "average_price": average_price,
            "cost_per_accepted": cost_per_accepted,
            "rejection_variation": rejection_variation,
            "avg_response": avg_response,
            "avg_resolution": avg_resolution
        })

    return result

def get_complaint_data(filters):

    if not frappe.db.exists(
        "DocType", "Supplier Quality Complaint"
    ):
        return {}

    complaints = frappe.get_list(
        "Supplier Quality Complaint",
        filters={
            "docstatus": ["!=", 2],
            "complaint_date": [
                "between",
                [filters.from_date, filters.to_date]
            ],
            "status": ["in", ["Resolved", "Closed"]]
        },
        fields=[
            "supplier",
            "response_time",
            "resolution_time"
        ]
    )

    result = defaultdict(list)

    for complaint in complaints:

        if filters.get("supplier") and complaint.supplier != filters.supplier:
            continue

        result[complaint.supplier].append({
            "response_time": flt(complaint.response_time),
            "resolution_time": flt(complaint.resolution_time)
        })

    return result

def get_delivery_data(receipt_data):

    po_item_names = list({
        d["purchase_order_item"]
        for d in receipt_data
        if d["purchase_order_item"]
    })

    if not po_item_names:
        return {}

    po_items = frappe.get_list(
        "Purchase Order Item",
        filters={
            "name": ["in", po_item_names]
        },
        fields=[
            "name",
            "schedule_date"
        ]
    )

    po_map = {
        d.name: d.schedule_date
        for d in po_items
    }

    result = {}

    for row in receipt_data:

        po_item = row["purchase_order_item"]
        promised_date = po_map.get(po_item)

        if not promised_date:
            continue

        received_qty = row["received_qty"]

        if getdate(row["posting_date"]) <= getdate(promised_date):
            result[row["receipt_item"]] = {
                "on_time_qty": received_qty,
                "delayed_qty": 0
            }
        else:
            result[row["receipt_item"]] = {
                "on_time_qty": 0,
                "delayed_qty": received_qty
            }

    return result

def get_inspection_data(filters):

    conditions = {
        "docstatus": 1,
        "inspection_type": "Incoming",
        "reference_type": "Purchase Receipt"
    }

    inspections = frappe.get_list(
        "Quality Inspection",
        filters=conditions,
        fields=[
            "name",
            "reference_name",
            "item_code",
            "status"
        ]
    )

    result = defaultdict(lambda: {
        "failed_inspections": 0,
        "inspection_count": 0
    })

    for inspection in inspections:

        key = (
            inspection.reference_name,
            inspection.item_code
        )

        result[key]["inspection_count"] += 1

        if inspection.status == "Rejected":
            result[key]["failed_inspections"] += 1

    return result

def get_purchase_receipt_data(filters):

    company = frappe.defaults.get_user_default("Company")

    receipts = frappe.get_list(
        "Purchase Receipt",
        filters={
            "docstatus": 1,
            "company": company,
            "posting_date": [
                "between",
                [filters.from_date, filters.to_date]
            ]
        },
        fields=[
            "name",
            "supplier",
            "posting_date"
        ],
        order_by="posting_date asc"
    )

    if not receipts:
        return []

    receipt_names = [d.name for d in receipts]

    items = frappe.get_list(
        "Purchase Receipt Item",
        filters={
            "parent": ["in", receipt_names]
        },
        fields=[
            "name",
            "parent",
            "item_code",
            "item_name",
            "qty",
            "accepted_qty",
            "rejected_qty",
            "rate",
            "purchase_order_item",
            "warehouse",
            "rejected_warehouse"
        ]
    )

    receipt_map = {d.name: d for d in receipts}

    result = []

    for item in items:

        receipt = receipt_map.get(item.parent)

        if not receipt:
            continue

        if filters.get("supplier") and receipt.supplier != filters.supplier:
            continue

        if filters.get("item_code") and item.item_code != filters.item_code:
            continue

        result.append({
            "receipt": item.parent,
            "receipt_item": item.name,
            "supplier": receipt.supplier,
            "posting_date": receipt.posting_date,
            "item_code": item.item_code,
            "item_name": item.item_name,
            "received_qty": flt(item.qty),
            "accepted_qty": flt(item.accepted_qty),
            "rejected_qty": flt(item.rejected_qty),
            "rate": flt(item.rate),
            "purchase_order_item": item.purchase_order_item,
            "warehouse": item.warehouse,
            "rejected_warehouse": item.rejected_warehouse
        })

    return result


def _get_setting_number(settings, fieldname: str, default: float, cast=flt):
	value = settings.get(fieldname)
	if value is None or value == "":
		return cast(default)
	return cast(value)


def _get_setting_flag(settings, fieldname: str, default: int = 1) -> int:
	value = settings.get(fieldname)
	if value is None:
		return default
	return int(bool(value))


def get_settings():
	settings = frappe.get_single("Kovai Precision Settings")

	return frappe._dict({
		"quality_weight": _get_setting_number(settings, "quality_weight", 45),
		"delivery_weight": _get_setting_number(settings, "delivery_weight", 20),
		"price_weight": _get_setting_number(settings, "price_weight", 20),
		"consistency_weight": _get_setting_number(settings, "consistency_weight", 10),
		"responsiveness_weight": _get_setting_number(settings, "responsiveness_weight", 5),
		"rejection_variation_limit": _get_setting_number(settings, "rejection_variation_limit", 3),
		"minimum_inspections": _get_setting_number(settings, "minimum_inspections", 3, cast=int) or 3,
		"minimum_receipts": _get_setting_number(settings, "minimum_receipts", 3, cast=int) or 3,
		"target_on_time_delivery": _get_setting_number(settings, "target_on_time_delivery", 95),
		"target_response_hours": _get_setting_number(settings, "target_response_hours", 24),
		"target_resolution_days": _get_setting_number(settings, "target_resolution_days", 7),
		"enable_price_scoring": _get_setting_flag(settings, "enable_price_scoring", 1),
		"enable_responsiveness_scoring": _get_setting_flag(settings, "enable_responsiveness_scoring", 1),
		"enable_consistency_scoring": _get_setting_flag(settings, "enable_consistency_scoring", 1),
	})
