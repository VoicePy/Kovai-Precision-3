// Copyright (c) 2026, SD and contributors
// For license information, please see license.txt

frappe.ui.form.on("Warranty Activation Registration", {
// 	refresh(frm) {

// 	},
    approval_reason(frm){
        if (frm.approval_reason == "Rejected"){
            let d = new frappe.ui.Dialog({
                title:"Enter Rejection Reason",
                fields:[
                    {
                        label:"Rejection Reason",
                        field_name:"rejection_reason",
                        fieldtype:"Samll Text",
                        reqd:1
                    }
                ],
                primary_action_label:"Submit",
                primary_action(values){
                    frm.set_value("rejection_reason",values.rejection_reason).then(()=>{
                        d.hide();
                        frm.save();
                        frappe.msgprint("Rejection reason Updated Successfully!")
                    });
                }
            });
            d.show();
        };
    }
});
