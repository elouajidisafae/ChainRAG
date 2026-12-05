"""Process durable Fabric jobs outside the request that produced the evidence."""
import logging
import os
from contextlib import asynccontextmanager
from threading import Event, Thread
from uuid import UUID

import httpx
from fastapi import HTTPException


logger = logging.getLogger(__name__)


def process_anchor(gateway, job, anchor_case_events, query_anchor_state, token):
    kind, ref, workspace, payload = job["kind"], job["ref"], job["workspace_id"], job["payload"]
    headers = {"Authorization": f"Bearer {token}"}
    if kind == "case":
        return {"status": "VERIFIED"} if anchor_case_events(gateway, workspace, UUID(payload["query_id"])) else None
    if kind == "query":
        digest = payload["log_sha256"]
        path = f"/fabric/audit/queries/{ref}"
        response = gateway.get(f"{path}/anchor")
        if response.status_code == 404:
            response = gateway.put(f"{path}/automatic-anchor", json={
                "workspace_id": workspace, "log_sha256": digest,
            }, headers=headers)
        anchor = query_anchor_state(response, workspace, UUID(ref), digest)
        return anchor if anchor["status"] in {"VERIFIED", "MISMATCH"} else None
    if kind in {"attestation", "report"}:
        path = f"/fabric/audit/anchors/{ref}" if kind == "attestation" else f"/fabric/audit/reports/{ref}"
        response = gateway.get(path)
        if response.status_code == 404:
            response = (gateway.post("/fabric/audit/anchors", json=payload) if kind == "attestation"
                        else gateway.put(path, json=payload, headers=headers))
        receipt = response.raise_for_status().json()
        expected = {**payload, "version": str(payload["version"])} if kind == "attestation" else {
            **payload, "report_id": ref,
        }
        if any(receipt.get(field) != value for field, value in expected.items()) or not receipt.get("tx_id"):
            raise ValueError("Unexpected Fabric receipt.")
        return receipt
    raise ValueError("Unknown anchor job kind.")


def register_anchor_worker(app, history, gateway_url, anchor_case_events, query_anchor_state):
    if history is None or os.environ.get("CHAINRAG_AUTO_ANCHOR") != "1":
        return
    original_lifespan = app.router.lifespan_context

    def drain(stop):
        token = os.environ.get("CHAINRAG_AUDIT_SERVICE_TOKEN", "")
        with httpx.Client(base_url=gateway_url, timeout=65) as gateway:
            while not stop.is_set():
                try:
                    job = history.claim_anchor_job()
                    if not job:
                        stop.wait(2)
                        continue
                    try:
                        receipt = process_anchor(gateway, job, anchor_case_events, query_anchor_state, token)
                    except (httpx.HTTPError, HTTPException, ValueError, KeyError, TypeError, AttributeError) as exc:
                        logger.warning("Fabric %s anchor %s will retry (%s)", job["kind"], job["ref"], type(exc).__name__)
                        receipt = None
                    history.finish_anchor_job(job, receipt)
                except history.database_error:
                    logger.exception("Could not process pending Fabric anchors.")
                    stop.wait(5)

    @asynccontextmanager
    async def lifespan(application):
        async with original_lifespan(application) as state:
            stop = Event()
            worker = Thread(target=drain, args=(stop,), name="chainrag-fabric-anchors", daemon=True)
            worker.start()
            try:
                yield state
            finally:
                stop.set()
                worker.join(timeout=1)

    app.router.lifespan_context = lifespan
