import frappe

def before_app_install():
    company_name = "Kovai Precision Engineering"

    if frappe.db.exists("Company", company_name):
        return

    company = frappe.new_doc("Company")
    company.company_name = company_name
    company.abbr = "KPE"
    company.default_currency = "INR"
    company.country = "India"

    company.insert(ignore_permissions=True)


def after_install():
    from kovaiprecision.quality_inspection_return import ensure_quality_inspection_custom_field

    ensure_quality_inspection_custom_field()