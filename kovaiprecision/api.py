import frappe

@frappe.whitelist()
def show_item_list(name = None):

    if not name:
        return "Pass parameter ?name=<value> to get result."

    items = frappe.get_list("Item",filters=[["item_name", "like", f"%{name}%"]], fields=["name","item_code","is_sales_item","is_purchase_item"])

    return items

