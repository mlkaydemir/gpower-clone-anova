"""
Interactive Web Demo for gpower-clone-anova
Serves a modern UI for:
1. G*Power K3 One-Way ANOVA Power Analysis (all 5 modes + F-distribution plot)
2. Clinical AI Agent (Turkish NLP -> MCP tool call)
3. Live Oracle Verification (35 G*Power 3.1.9.7 reference vectors)
"""

import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import scipy.stats as stats
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

# Ensure project root is on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.agent import ClinicalPowerAgent
from src.engine import AnovaOneWayEngine, EngineError

app = FastAPI(title="gpower-clone-anova Demo", version="1.0.0")
STATIC_DIR = Path(__file__).resolve().parent / "static"


class CalculateRequest(BaseModel):
    mode: str
    params: Dict[str, Any]


class AgentRequest(BaseModel):
    question: str


def _build_f_distribution_curve(
    df1: int, df2: int, ncp: float, critical_f: float, points: int = 160
) -> Dict[str, Any]:
    """Computes H0 (central F) and H1 (non-central F) PDF points for plotting."""
    # Determine x range covering both H0 and H1 tails
    h1_q99 = float(stats.ncf.ppf(0.995, df1, df2, ncp))
    h0_q99 = float(stats.f.ppf(0.995, df1, df2))
    x_max = max(critical_f * 1.6, h1_q99 * 1.05, h0_q99 * 1.2, 4.0)
    if not math.isfinite(x_max) or x_max > 100.0:
        x_max = max(critical_f * 1.8, 10.0)

    xs = np.linspace(0.001, x_max, points)
    h0_y = stats.f.pdf(xs, df1, df2)
    h1_y = stats.ncf.pdf(xs, df1, df2, ncp)

    # Replace any NaN/inf with 0 for clean JSON serialization
    h0_list = [round(float(v), 6) if math.isfinite(v) else 0.0 for v in h0_y]
    h1_list = [round(float(v), 6) if math.isfinite(v) else 0.0 for v in h1_y]
    x_list = [round(float(v), 4) for v in xs]

    return {
        "x": x_list,
        "h0": h0_list,
        "h1": h1_list,
        "critical_f": round(float(critical_f), 6),
        "x_max": round(float(x_max), 4),
    }


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


@app.post("/api/calculate")
def api_calculate(req: CalculateRequest) -> JSONResponse:
    try:
        result = AnovaOneWayEngine.calculate(req.mode, req.params)
        curve = _build_f_distribution_curve(
            df1=result["df1"],
            df2=result["df2"],
            ncp=result["ncp"],
            critical_f=result["critical_f"],
        )
        return JSONResponse({"ok": True, "mode": req.mode, "result": result, "curve": curve})
    except EngineError as e:
        return JSONResponse(status_code=400, content={"ok": False, **e.to_dict()})
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"ok": False, "error": str(e), "code": "INTERNAL_ERROR"},
        )


@app.post("/api/agent")
def api_agent(req: AgentRequest) -> JSONResponse:
    q = req.question.strip()
    if not q:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Lütfen bir klinik soru yazın."},
        )
    agent = ClinicalPowerAgent()
    res = agent.process_clinical_question(q)
    return JSONResponse(content=res)


@app.get("/api/examples")
def api_examples() -> JSONResponse:
    eval_file = PROJECT_ROOT / "eval" / "clinical_eval_questions.json"
    if not eval_file.exists():
        return JSONResponse(content={"questions": []})
    questions = json.loads(eval_file.read_text(encoding="utf-8"))
    return JSONResponse(content={"questions": questions})


@app.get("/api/oracle")
def api_oracle() -> JSONResponse:
    oracle_file = PROJECT_ROOT / "oracle" / "gpower_oracle_anova_35.jsonl"
    if not oracle_file.exists():
        return JSONResponse(status_code=404, content={"error": "Oracle file not found"})

    rows: List[Dict[str, Any]] = []
    matched = 0
    total = 0

    with oracle_file.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            vec = json.loads(line)
            total += 1
            raw_input = dict(vec["input"])
            mode = raw_input.pop("mode")
            raw_input.pop("test", None)
            params = raw_input
            expected = vec["expected"]

            actual = AnovaOneWayEngine.calculate(mode, params)
            is_match = True
            diffs = {}
            for k, exp_v in expected.items():
                act_v = actual.get(k)
                if isinstance(exp_v, int):
                    if act_v != exp_v:
                        is_match = False
                elif isinstance(exp_v, float):
                    if act_v is None or abs(act_v - exp_v) > 1e-4:
                        is_match = False
                if act_v is not None and isinstance(exp_v, (int, float)):
                    diffs[k] = round(abs(act_v - exp_v), 8)

            if is_match:
                matched += 1

            rows.append(
                {
                    "id": vec.get("id", f"V{total:02d}"),
                    "mode": mode,
                    "input": params,
                    "expected": expected,
                    "actual": actual,
                    "match": is_match,
                }
            )

    return JSONResponse(
        content={
            "total": total,
            "matched": matched,
            "match_rate": round((matched / total) * 100, 2) if total else 0.0,
            "rows": rows,
        }
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("demo.app:app", host="127.0.0.1", port=8000, reload=False)
