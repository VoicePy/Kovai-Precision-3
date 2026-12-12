// Copyright (c) 2026, SD and contributors
// For license information, please see license.txt

frappe.query_reports["Make or Buy Analysis"] = {
	filters: [
		{
			"fieldname": "item_code",
			"label": __("Item Code"),
			"fieldtype": "Data",
			"reqd": 1,
		},
		{
			"label": __("Required Qty"),
			"fieldname": "required_qty",
			"fieldtype": "Int",
			"reqd":1
		},
		{
			"fieldname": "supplier",
			"label": __("Supplier"),
			"fieldtype": "Data",
			"reqd": 1,
		}
	],
};
