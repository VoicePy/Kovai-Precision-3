# Copyright (c) 2026, SD and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt


def execute(filters: dict | None = None):
	"""Return columns and data for the report.

	This is the main entry point for the report. It accepts the filters as a
	dictionary and should return columns and data. It is called by the framework
	every time the report is refreshed or a filter is updated.
	"""
	columns = get_columns()
	data = get_data(filters)

	return columns, data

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
			"label": _("Item Code"),
			"fieldname": "item_code",
			"fieldtype": "Data",
		},
		{
			"label": _("Item Name"),
			"fieldname": "item_name",
			"fieldtype": "Data",
		},
		{
			"label": _("Required Qty"),
			"fieldname": "required_qty",
			"fieldtype": "Int",
		},
		{
			"label": _("Supplier"),
			"fieldname": "supplier",
			"fieldtype": "Data"
		},
		{
			"label": _("Required Qty"),
			"fieldname": "required_qty",
			"fieldtype": "Int",
		},
		{
			"label": _("Make Cost"),
			"fieldname": "make_cost",
			"fieldtype": "Int",
		},
		{
			"label": _("Make Qty"),
			"fieldname": "make_qty",
			"fieldtype": "Int",
		},
		{
			"label": _("Buy Cost"),
			"fieldname": "buy_cost",
			"fieldtype": "Int",
		},
		{
			"label": _("Buy Qty"),
			"fieldname": "buy_qty",
			"fieldtype": "Int",
		},
		{
			"label": _("Material Available"),
			"fieldname": "material_available",
			"fieldtype": "Int",
		},
		{
			"label": _("Decision"),
			"fieldname": "decision",
			"fieldtype": "Data",
		},
		{
			"label": _("Total Cost"),
			"fieldname": "total_cost",
			"fieldtype": "Int",
		},
		{
			"label": _("Reason"),
			"fieldname": "reason",
			"fieldtype": "Data",
		}
	]


def get_data(filters: dict) -> list[list]:
	"""Return data for the report.

	The report data is a list of rows, with each row being a list of cell values.
	"""
	# filters = filters._dict(filters)

	item = filters.get("item_code")
	item_name = frappe.db.get_value("Item",item,"item_name")
	required_qty = filters.get("required_qty")
	supplier = filters.get("supplier")



	bom = get_bom(item)

	quote = get_supplier_quote(item)

	buy_cost = flt(quote.rate)

	material_available = frappe.db.get_value("Bin",item, "actual_qty") or 0

	remaining_qty = min(required_qty, (required_qty - material_available))

	buy_qty = remaining_qty


	if not bom:
		if quote:
			return [{
				"item":item,
				"item_name":item_name,
				"required_qty":required_qty,
				"supplier":supplier,
				"make_cost":0,
				"make_qty":0,
				"buy_cost":flt(buy_cost),
				"buy_qty":buy_qty,
				"material_available":material_available,
				"decision":"Buy",
				"total_cost": flt(remaining_qty * buy_cost),
				"reason": "BOM not available so Buy product"
			}]

		return [{
				"item":item,
				"item_name":item_name,
				"required_qty":required_qty,
				"supplier":supplier,
				"make_cost":0,
				"make_qty":0,
				"buy_cost":0,
				"buy_qty":0,
				"material_available":material_available,
				"decision":"Unavailable",
				"total_cost": 0,
				"reason": "BOM and Supplier Quotaton not available so Buy product"
			}]

	make_qty = bom.quantity

	make_cost = (flt(bom.total_cost) / make_qty)

	if buy_cost <= make_cost:
		return [{
				"item":item,
				"item_name":item_name,
				"required_qty":required_qty,
				"supplier":supplier,
				"make_cost":make_cost,
				"make_qty":make_qty,
				"buy_cost":buy_cost,
				"buy_qty":buy_qty,
				"material_available":material_available,
				"decision":"Buy",
				"total_cost": buy_cost * remaining_qty,
				"reason": "Buy Cost less than Make Cost"
			}]
	else:
		return [{
				"item":item,
				"item_name":item_name,
				"required_qty":required_qty,
				"supplier":supplier,
				"make_cost":make_cost,
				"make_qty":required_qty,
				"buy_cost":buy_cost,
				"buy_qty":buy_qty,
				"material_available": material_available,
				"decision":"Make",
				"total_cost": make_cost * remaining_qty,
				"reason": "Make Cost less than Buy Cost"
			}]


def get_supplier_quote(item):
	sql = frappe.db.sql("""
	SELECT sqi.rate, sq.supplier
	FROM `tabSupplier Quotation Item` sqi
	INNER JOIN `tabSupplier Quotation` sq
	ON sqi.parent = sq.name
	WHERE sqi.item_code = %s AND sq.docstatus = 1
	ORDER BY sq.transaction_date DESC, sq.creation DESC
	LIMIT 1
	""", item, as_dict=True)

	return sql[0] if sql else None

def get_bom(item):
	bom_name = frappe.get_value("BOM",{
		"item":item,
		"docstatus":1,
		"is_default":1,
		"is_active":1
	},["name"])

	return frappe.get_doc("BOM",bom_name) if bom_name else None


