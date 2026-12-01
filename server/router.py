"""
Dynamic Task-Aware Model Router
Automatically analyzes user prompt and attached media to dispatch to the optimal open-weight model:
- Reasoning / SOP / Approval Note -> Qwen2.5-7B-Instruct
- Math / Code / Engineering Calculations -> Qwen2.5-Coder-7B-Instruct
- Scans / P&ID / Drawings / Photos -> Qwen2.5-VL-7B-Instruct
Supports zero-code registration of future models via YAML.
"""

import os
import re
import yaml
from typing import Dict, Any, List, Optional
from server.network_monitor import sovereign_monitor

class ModelRouter:
    def __init__(self, config_path: str = "config/models.yaml"):
        self.config_path = config_path
        self.config = self._load_config()
        self.models = self.config.get("models", {})

    def _load_config(self) -> Dict[str, Any]:
        if os.path.exists(self.config_path):
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def reload_config(self):
        """Allows hot-reloading models without restarting the workbench server"""
        self.config = self._load_config()
        self.models = self.config.get("models", {})

    def route_task(
        self,
        prompt: str,
        files: Optional[List[Dict[str, Any]]] = None,
        manual_override: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Determines the optimal open-weight model for the given task.
        Logs the decision to the sovereign monitor.
        """
        files = files or []
        prompt_lower = prompt.lower()
        
        # 1. Manual User Override (if specified in UI dropdown)
        if manual_override and manual_override in self.models:
            selected_model = self.models[manual_override]
            result = {
                "task_type": "USER_OVERRIDE",
                "model_key": manual_override,
                "model_id": selected_model["id"],
                "model_name": selected_model["name"],
                "routing_reason": f"Explicitly selected by operator: {selected_model['name']}",
                "confidence": 1.0,
                "estimated_vram_mb": selected_model.get("vram_estimate_mb", 4800)
            }
            sovereign_monitor.record_activity("MODEL_ROUTING", f"Selected {selected_model['id']} (manual override)")
            return result

        # 2. Check for Multimodal / Visual Artifacts (scanned drawings, P&ID, photos)
        has_image = any(
            f.get("filename", "").lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp"))
            for f in files
        )
        is_visual_prompt = bool(re.search(r"\b(p&id|drawing|scanned|scan|photo|blueprint|schematic|ocr|handwritten|diagram|flowsheet)\b", prompt_lower))
        
        if has_image or is_visual_prompt:
            model_info = self.models.get("multimodal", {})
            reason = "Detected attached image/scan artifact or visual engineering diagram query. Dispatched to Vision-Language Model."
            result = {
                "task_type": "MULTIMODAL_INSPECTION",
                "model_key": "multimodal",
                "model_id": model_info.get("id", "qwen2.5-vl:7b-instruct"),
                "model_name": model_info.get("name", "Qwen 2.5 VL 7B"),
                "routing_reason": reason,
                "confidence": 0.98 if has_image else 0.88,
                "estimated_vram_mb": model_info.get("vram_estimate_mb", 5200)
            }
            sovereign_monitor.record_activity("MODEL_ROUTING", f"Auto-selected {result['model_id']} (Multimodal)")
            return result

        # 3. Check for Code, Math, Formulas, or Calculation tasks
        calc_keywords = [
            "calculate", "thickness", "asme", "corrosion", "formula", "python", "script",
            "stress", "pressure", "api 570", "api 510", "b31.3", "computation",
            "spreadsheet", "excel", "xlsx", "dataframe", "numpy", "pandas", "algorithm",
            "equation", "allowable stress", "joint efficiency"
        ]
        calc_matches = sum(1 for kw in calc_keywords if kw in prompt_lower)
        
        if calc_matches >= 1:
            model_info = self.models.get("coder", {})
            reason = f"Identified quantitative engineering calculation & computation keywords ({calc_matches} matches). Dispatched to specialized Coder Model."
            result = {
                "task_type": "ENGINEERING_COMPUTATION",
                "model_key": "coder",
                "model_id": model_info.get("id", "qwen2.5-coder:7b-instruct"),
                "model_name": model_info.get("name", "Qwen 2.5 Coder 7B"),
                "routing_reason": reason,
                "confidence": min(0.70 + (calc_matches * 0.08), 0.99),
                "estimated_vram_mb": model_info.get("vram_estimate_mb", 4800)
            }
            sovereign_monitor.record_activity("MODEL_ROUTING", f"Auto-selected {result['model_id']} (Coder/Math)")
            return result

        # 4. Default: Reasoning, Policy, Approval Note, SOP Search
        model_info = self.models.get("reasoning", {})
        reason = "Task identified as formal institutional memo, SOP reasoning, or general industrial workflow orchestration."
        result = {
            "task_type": "REASONING_AND_POLICY",
            "model_key": "reasoning",
            "model_id": model_info.get("id", "qwen2.5:7b-instruct"),
            "model_name": model_info.get("name", "Qwen 2.5 7B Instruct"),
            "routing_reason": reason,
            "confidence": 0.92,
            "estimated_vram_mb": model_info.get("vram_estimate_mb", 4800)
        }
        sovereign_monitor.record_activity("MODEL_ROUTING", f"Auto-selected {result['model_id']} (Reasoning)")
        return result

    def get_all_models(self) -> List[Dict[str, Any]]:
        """Returns list of all available models in the registry"""
        self.reload_config()
        output = []
        for key, val in self.models.items():
            output.append({
                "key": key,
                "id": val.get("id"),
                "name": val.get("name"),
                "vram_mb": val.get("vram_estimate_mb", 4800),
                "quantization": val.get("quantization", "q4_k_m"),
                "description": val.get("description", ""),
                "specialties": val.get("specialties", [])
            })
        return output

# Global singleton router
task_router = ModelRouter()
