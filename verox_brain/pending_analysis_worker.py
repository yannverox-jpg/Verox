"""Process queued evidence analyses inside Vercel, where model credentials live."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from verox_brain.data_plane import SupabaseDataPlane
from verox_brain.research_pipeline import complete_research_run


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def process_pending_analyses(*, limit: int = 5, store: Any | None = None) -> dict[str, Any]:
    """Claim and analyze a bounded batch. Findings remain unverified and require review."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 5:
        raise ValueError("limit must be an integer between 1 and 5")
    store = store or SupabaseDataPlane()
    queued = store._request(
        "GET", "verox_analysis_runs",
        params={"select": "id,domain,subject_key,input_observation_ids,status,created_at",
                "status": "eq.queued", "order": "created_at.asc", "limit": str(limit)},
    ) or []
    results: list[dict[str, Any]] = []
    for run in queued:
        run_id = str(run.get("id") or "")
        if not run_id:
            continue
        claimed = store._request(
            "PATCH", "verox_analysis_runs",
            params={"id": f"eq.{run_id}", "status": "eq.queued"},
            body={"status": "running", "started_at": _now(), "error": None},
            prefer="return=representation",
        ) or []
        if not claimed:
            results.append({"run_id": run_id, "status": "already_claimed"})
            continue
        observation_ids = run.get("input_observation_ids") or []
        if not isinstance(observation_ids, list) or not observation_ids:
            store._request("PATCH", "verox_analysis_runs",
                           params={"id": f"eq.{run_id}", "status": "eq.running"},
                           body={"status": "failed", "error": "missing_observation_ids", "completed_at": _now()})
            results.append({"run_id": run_id, "status": "failed", "reason": "missing_observation_ids"})
            continue
        observations = store._request(
            "GET", "verox_observations",
            params={"select": "id,source_id,observed_at,payload,content_type",
                    "id": "in.(" + ",".join(str(x) for x in observation_ids[:10]) + ")", "limit": "10"},
        ) or []
        if not observations:
            store._request("PATCH", "verox_analysis_runs",
                           params={"id": f"eq.{run_id}", "status": "eq.running"},
                           body={"status": "failed", "error": "observations_not_found", "completed_at": _now()})
            results.append({"run_id": run_id, "status": "failed", "reason": "observations_not_found"})
            continue
        observation = observations[0]
        payload = observation.get("payload") or {}
        if isinstance(payload, str):
            import json
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = {}
        if not isinstance(payload, dict):
            payload = {}
        url = str(payload.get("url") or "")
        if not url.startswith("https://"):
            store._request("PATCH", "verox_analysis_runs",
                           params={"id": f"eq.{run_id}", "status": "eq.running"},
                           body={"status": "failed", "error": "observation_url_invalid", "completed_at": _now()})
            results.append({"run_id": run_id, "status": "failed", "reason": "observation_url_invalid"})
            continue
        metadata = payload.get("metadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        analysis = complete_research_run(
            store, run_id=run_id,
            source_id=str(observation.get("source_id") or run.get("subject_key") or "unknown"),
            source_url=url, page_title=str(metadata.get("title") or "")[:300],
            page_text=str(payload.get("text") or "")[:14000],
            research_goal="", observation_id=str(observation.get("id") or observation_ids[0]),
            captured_at=str(observation.get("observed_at") or ""),
        )
        results.append({"run_id": run_id, **analysis})
    return {"status": "completed", "processed": len(results), "results": results, "runtime": "vercel"}
