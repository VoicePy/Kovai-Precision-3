import json
import os
from pathlib import Path

import frappe
from dotenv import dotenv_values
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import flt
from google import genai
from google.genai import types

APP_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"


def _get_gemini_config() -> tuple[str | None, str]:
	"""Load Gemini API key and model from app .env, environment, or site config."""
	env_values = dotenv_values(APP_ENV_PATH) if APP_ENV_PATH.exists() else {}
	conf = getattr(frappe.local, "conf", None) or {}

	api_key = (
		env_values.get("GEMINI_API_KEY")
		or os.environ.get("GEMINI_API_KEY")
		or conf.get("gemini_api_key")
	)
	model = (
		env_values.get("GEMINI_MODEL")
		or os.environ.get("GEMINI_MODEL")
		or conf.get("gemini_model")
		or DEFAULT_GEMINI_MODEL
	)
	return (api_key.strip() if isinstance(api_key, str) and api_key.strip() else None), model.strip()


def get_pump_specifications() -> list[dict]:
	"""Fetch all available Product Specifications and their Pump Performance Points."""
	Product = DocType("Product Specification")
	Point = DocType("Pump Performance Point")

	query = (
		frappe.qb.from_(Product)
		.left_join(Point)
		.on(Point.parent == Product.name)
		.select(
			Product.name,
			Product.item,
			Product.item_name,
			Product.motor_power,
			Product.pump_type,
			Product.voltage,
			Product.maximum_suction_lift,
			Product.maximum_head,
			Product.maximum_flow,
			Product.suitable_for_tank,
			Product.suitable_for_well,
			Product.suitable_for_borewell,
			Point.head,
			Point.flow,
			Point.efficiency,
		)
		.orderby(Product.name)
		.orderby(Point.idx)
	)

	if frappe.db.has_column("Product Specification", "enabled"):
		query = query.where(Product.enabled == 1)

	rows = query.run(as_dict=True)
	pump_data: dict[str, dict] = {}

	for row in rows:
		if row.name not in pump_data:
			pump_data[row.name] = {
				"spec_name": row.name,
				"item": row.item,
				"item_name": row.item_name or row.item,
				"motor_power": row.motor_power,
				"pump_type": row.pump_type,
				"voltage": flt(row.voltage) if row.voltage is not None else None,
				"maximum_suction_lift": (
					flt(row.maximum_suction_lift) if row.maximum_suction_lift is not None else None
				),
				"maximum_head": flt(row.maximum_head) if row.maximum_head is not None else None,
				"maximum_flow": flt(row.maximum_flow) if row.maximum_flow is not None else None,
				"suitable_for": {
					"tank": bool(row.suitable_for_tank),
					"well": bool(row.suitable_for_well),
					"borewell": bool(row.suitable_for_borewell),
				},
				"performance_curve": [],
			}

		if row.head is not None or row.flow is not None:
			pump_data[row.name]["performance_curve"].append(
				{
					"head": flt(row.head) if row.head is not None else None,
					"flow": flt(row.flow) if row.flow is not None else None,
					"efficiency": flt(row.efficiency) if row.efficiency is not None else None,
				}
			)

	return list(pump_data.values())


def _build_prompt(
	application: str,
	water_source: str,
	vertical_height_ft: float,
	pipe_length_ft: float,
	required_flow_lph: float,
	pumps: list[dict],
) -> str:
	vertical_height_m = round(vertical_height_ft * 0.3048, 2)
	pipe_length_m = round(pipe_length_ft * 0.3048, 2)

	return f"""
You are a professional water pump recommendation assistant for Kovai Precision.

Customer requirements:
- Application: {application}
- Water source: {water_source}
- Vertical height: {vertical_height_ft} feet ({vertical_height_m} metres)
- Total pipe length: {pipe_length_ft} feet ({pipe_length_m} metres)
- Required flow rate: {required_flow_lph} litres/hour

Available pump specifications from our database (JSON):
{json.dumps(pumps, indent=2)}

Instructions:
1. Recommend suitable pumps using ONLY the provided specifications. Do NOT invent specs, item codes, or performance numbers.
2. Unit consistency is critical:
   - In the pump specifications JSON, `maximum_head`, `maximum_suction_lift`, and `performance_curve[].head` are in **metres (m)** (1 m ≈ 3.281 ft).
   - `maximum_flow` and `performance_curve[].flow` are in **litres/hour (LPH)**.
   - Compare the customer's vertical height in **metres ({vertical_height_m} m)** plus approximate pipe friction loss in metres against the pump's head values in **metres** — never compare feet directly against metres.
3. Consider water source suitability flags (`suitable_for.tank`, `suitable_for.well`, `suitable_for.borewell`), suction lift limits (if applicable), head margin, required flow ({required_flow_lph} LPH), and performance curve points.
4. Explain clearly why each recommended pump is suitable (or note any caveats such as pipe friction or head margin).
5. If no pump in the provided list is suitable, set `has_suitable_pump` to false, leave `recommended_pumps` empty, and clearly explain why in `summary`.

Return valid JSON matching this exact schema:
{{
  "has_suitable_pump": true,
  "summary": "Overall plain-language recommendation summary for the customer.",
  "recommended_pumps": [
    {{
      "spec_name": "PRO-SPEC-00001",
      "item": "ITEM-CODE",
      "match_rank": 1,
      "suitability_label": "Best Match",
      "reasoning": "Why this pump fits the customer's height, pipe length, flow, and water source.",
      "caveats": "Optional installation or margin note, or empty string."
    }}
  ],
  "alternatives_note": "Optional helpful guidance or next steps for the customer."
}}
""".strip()


def _parse_gemini_response(raw_text: str, pumps: list[dict]) -> dict:
	"""Parse Gemini JSON output and ground recommended items against database specs."""
	pumps_by_spec = {p["spec_name"]: p for p in pumps if p.get("spec_name")}
	pumps_by_item = {p["item"]: p for p in pumps if p.get("item")}

	parsed = None
	cleaned = (raw_text or "").strip()
	if cleaned.startswith("```"):
		lines = cleaned.splitlines()
		if len(lines) >= 2 and lines[0].startswith("```"):
			cleaned = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:]).strip()

	try:
		parsed = json.loads(cleaned)
	except Exception:
		parsed = None

	if not isinstance(parsed, dict):
		return {
			"has_suitable_pump": False,
			"summary": cleaned or _("Unable to parse AI recommendation response."),
			"recommended_pumps": [],
			"alternatives_note": "",
			"raw_response": raw_text,
		}

	grounded_pumps = []
	for idx, rec in enumerate(parsed.get("recommended_pumps") or [], start=1):
		if not isinstance(rec, dict):
			continue
		spec = pumps_by_spec.get(rec.get("spec_name")) or pumps_by_item.get(rec.get("item"))
		if not spec:
			continue
		grounded_pumps.append(
			{
				**spec,
				"match_rank": rec.get("match_rank") or idx,
				"suitability_label": rec.get("suitability_label") or ("Best Match" if idx == 1 else "Suitable"),
				"reasoning": rec.get("reasoning") or "",
				"caveats": rec.get("caveats") or "",
			}
		)

	return {
		"has_suitable_pump": bool(parsed.get("has_suitable_pump") and grounded_pumps),
		"summary": parsed.get("summary") or "",
		"recommended_pumps": grounded_pumps,
		"alternatives_note": parsed.get("alternatives_note") or "",
		"raw_response": raw_text,
	}


@frappe.whitelist(allow_guest=True)
def recommend_pump(
	application: str,
	water_source: str,
	vertical_height: float | str,
	pipe_length: float | str,
	required_flow: float | str,
) -> dict:
	"""Recommend suitable water pumps using database specifications and Gemini AI."""
	application = (application or "").strip()
	water_source = (water_source or "").strip()

	if not application:
		frappe.throw(_("Please select or enter an application."))
	if not water_source:
		frappe.throw(_("Please select a water source."))

	vertical_height_ft = flt(vertical_height)
	pipe_length_ft = flt(pipe_length)
	required_flow_lph = flt(required_flow)

	if vertical_height_ft < 0:
		frappe.throw(_("Vertical height cannot be negative."))
	if pipe_length_ft < 0:
		frappe.throw(_("Pipe length cannot be negative."))
	if required_flow_lph <= 0:
		frappe.throw(_("Required flow rate must be greater than 0 litres/hour."))

	pumps = get_pump_specifications()
	if not pumps:
		return {
			"has_suitable_pump": False,
			"summary": _(
				"No pump specifications are currently available in the catalog. Please contact Kovai Precision support."
			),
			"recommended_pumps": [],
			"alternatives_note": "",
			"pumps_evaluated": 0,
			"model": None,
			"inputs": {
				"application": application,
				"water_source": water_source,
				"vertical_height": vertical_height_ft,
				"pipe_length": pipe_length_ft,
				"required_flow": required_flow_lph,
			},
		}

	api_key, model = _get_gemini_config()
	if not api_key:
		frappe.throw(_("Gemini API key is not configured. Please set GEMINI_API_KEY in the app .env file."))

	prompt = _build_prompt(
		application=application,
		water_source=water_source,
		vertical_height_ft=vertical_height_ft,
		pipe_length_ft=pipe_length_ft,
		required_flow_lph=required_flow_lph,
		pumps=pumps,
	)

	try:
		client = genai.Client(api_key=api_key)
		response = client.models.generate_content(
			model=model,
			contents=prompt,
			config=types.GenerateContentConfig(
				response_mime_type="application/json",
				temperature=0.2,
			),
		)
	except Exception as exc:
		frappe.log_error(frappe.get_traceback(), "Gemini Pump Recommender Error")
		frappe.throw(_("Failed to get recommendation from Gemini AI: {0}").format(str(exc)))

	result = _parse_gemini_response(response.text or "", pumps)
	result.update(
		{
			"pumps_evaluated": len(pumps),
			"model": model,
			"inputs": {
				"application": application,
				"water_source": water_source,
				"vertical_height": vertical_height_ft,
				"pipe_length": pipe_length_ft,
				"required_flow": required_flow_lph,
			},
		}
	)
	return result
