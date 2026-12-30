"""Durable, local-only worker for OSII processing runs."""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from osii.processor_sdk.diagnostics import failure

from osii.domain.processing.jobs import (
    append_log,
    configure_job_store,
    get_run,
    heartbeat_worker,
    honor_run_control,
    register_worker,
    save_run,
    save_index_progress,
    run_header,
    update_run_header,
    worker_claim,
    unregister_worker,
)


def _process_files(job, osii_root, on_text_ready=None):
    from osii.api.runs_routes import run_worker

    payload = job["payload"]
    run_worker(
        run_id=job["run_id"],
        resolved_files=[Path(path) for path in payload["resolved_files"]],
        queue_items=payload["queue_items"],
        include_subfolders=payload["include_subfolders"],
        include_patterns=payload["include_patterns"],
        exclude_patterns=payload["exclude_patterns"],
        context=payload["context"],
        intake_name=payload["intake_name"],
        data_volume_root=Path(payload["data_volume_root"]),
        osii_store=osii_root,
        shared_root=Path(payload["shared_root"]),
        upload_root=Path(payload["upload_root"]),
        parser_routes_path=Path(payload["parser_routes_path"]),
        shared_root_host_path=payload.get("shared_root_host_path") or None,
        synthesizer_name=payload.get("synthesizer_name") or None,
        synthesizer_config=payload.get("synthesizer_config") or {},
        extractor_overrides=payload.get("extractor_overrides") or {},
        workflow=payload.get("workflow") or "intake",
        run_extraction=bool(payload.get("run_extraction", True)),
        extract_mode=payload.get("extract_mode") or "always",
        extraction_policy=payload.get("extraction_policy") or "auto",
        enricher_name=payload.get("enricher_name") or None,
        enricher_config=payload.get("enricher_config") or {},
        collection_id=payload.get("collection_id") or None,
        staging=payload.get("staging"),
        routes_snapshot=payload.get("routes_snapshot"),
        continue_to_embeddings=bool(payload.get("build_embeddings")),
        on_text_ready=on_text_ready,
        extractor_settings=payload.get("extractor_settings"),
    )


def _process_with_intake_embeddings(job, root, run):
    from osii.domain.processing.intake_embeddings import IntakeEmbeddings, progress_report
    from osii.indexing.incremental import IncrementalEmbeddingError

    run_id = run["id"]
    def submit_saved_text(current, stream):
        for item in current["items"]:
            if item.get("text_ready") or ("text_ready" not in item and item.get("status") in {"done", "partial"}):
                stream.submit(item.get("file_id"), item.get("text_revision"))

    with IntakeEmbeddings(root, job, run) as stream:
        submit_saved_text(run, stream)
        if run.get("file_processing_status") != "done":
            _process_files(job, root, stream.submit)
            submit_saved_text(get_run(run_id), stream)

    if honor_run_control(run_id):
        return
    run = get_run(run_id)
    if run["status"] in {"paused", "cancelled"}:
        return
    if run["status"] == "error":
        raise RuntimeError(run.get("error") or "File processing failed")
    if run.get("file_processing_status") != "done":
        from osii.domain.catalog_db import rebuild_catalog
        rebuild_catalog(root)

    receipt = stream.receipt
    progress = progress_report(receipt)
    problems = progress["failures"]
    error = IncrementalEmbeddingError(progress) if problems else None
    run.update(
        file_processing_status="done",
        embedding_target=receipt["identity"],
        indexing_progress=progress,
        indexing_file_ids=sorted(receipt["completed"]),
        status="error" if error else "done",
        indexing_status="error" if error else "done" if receipt["completed"] else "skipped",
        indexing_error=str(error) if error else None,
        error=str(error) if error else None,
        error_phase="embedding" if error else None,
        finished_at=datetime.now(UTC).isoformat(),
    )
    run.pop("retry_stage", None)
    if error:
        run.setdefault("diagnostics", []).append({
            "phase": "embedding",
            "processor": (receipt.get("identity") or {}).get("provider"),
            "error": str(error),
            "failures": dict(problems),
            "recorded_at": datetime.now(UTC).isoformat(),
        })
    save_run(run)
    if error:
        append_log(run_id, "Some embeddings failed. Retry embeddings to reuse completed file work and vectors.")
        raise error
    append_log(run_id, "Embeddings saved." if receipt["completed"] else "No selected files had text to embed.")


def execute_job(job: dict, *, library_root: Path | None = None) -> None:
    with worker_claim(job):
        _execute_job(job, library_root=library_root)


def _execute_job(job: dict, *, library_root: Path | None) -> None:
    payload = job["payload"]
    osii_root = (library_root or Path(payload["osii_store"])).resolve()
    if library_root is not None:
        # The jobs database and artifacts may have moved together. The worker
        # that owns this queue supplies its current library path.
        payload = {**payload, "osii_store": str(osii_root)}
        job = {**job, "payload": payload}
    configure_job_store(osii_root)

    if payload.get("job_kind") == "dashboard-builder":
        from osii.domain.dashboard_runs import execute
        execute(job, osii_root)
        return

    if payload.get("job_kind") == "processing_options":
        from osii.domain.processing.options_worker import execute
        execute(job, osii_root)
        return

    if payload.get("job_kind") == "metadata_scan":
        from osii.domain.processing.metadata_scan import execute_scan
        execute_scan(job, osii_root)
        return

    if payload.get("job_kind") == "tool":
        from osii.domain.tool_actions import execute_tool
        execute_tool(job)
        return

    run = get_run(job["run_id"]) if payload.get("build_embeddings") else run_header(job["run_id"])
    if payload.get("job_kind") in {"full_index", "selected_index"}:
        if run and run.get("indexing_status") == "done":
            run["status"] = "done"
            save_run(run)
            return
        if honor_run_control(job["run_id"]):
            return
        from osii.domain.processing.standalone import validate_embedding_binding
        validate_embedding_binding(osii_root, payload)
    if payload.get("build_embeddings") and payload.get("job_kind") != "full_index":
        from osii.domain.processing.jobs import intake_embedding_receipt
        if run and (run.get("file_processing_status") != "done" or intake_embedding_receipt(run["id"])):
            return _process_with_intake_embeddings(job, osii_root, run)

    if not run or run.get("file_processing_status") != "done":
        _process_files(job, osii_root)

    run = run_header(job["run_id"])
    if run and run.get("status") in {"paused", "cancelled"}:
        return

    if run and run.get("status") == "error":
        raise RuntimeError(run.get("error") or "Run failed")
    if run:
        update_run_header(run, file_processing_status="done")

    if payload.get("build_embeddings"):
        from osii.indexing.incremental import (
            embed_selected_documents,
            IncrementalEmbeddingError,
        )
        from osii.domain.model_provider_config import selected_model

        run = get_run(job["run_id"])
        file_ids = run.get("indexing_file_ids")
        if file_ids is None:
            file_ids = sorted(
                {
                    item.get("file_id") or Path(item.get("osii", "")).name
                    for item in run["items"]
                    if item.get("status") in {"done", "partial"}
                    and (item.get("file_id") or item.get("osii"))
                }
            )
            run["indexing_file_ids"] = file_ids
        if not file_ids and payload.get("job_kind") != "full_index":
            append_log(job["run_id"], "No selected files had text to embed.")
            run = get_run(job["run_id"])
            run.update(status="done", indexing_status="skipped", indexing_file_ids=[],
                       finished_at=datetime.now(UTC).isoformat())
            save_run(run)
            return
        run.update(
            status="running",
            indexing_status="running",
            indexing_error=None,
            finished_at=None,
        )
        save_run(run)

        def progress(report):
            save_index_progress(run, report, full_index=payload.get("job_kind") == "full_index")

        try:
            if payload.get("job_kind") == "full_index" and not file_ids:
                raise ValueError("No documents are available to embed")
            report = embed_selected_documents(
                osii_root,
                file_ids,
                model=payload.get("embedding_model") or selected_model("embedder", osii_root=osii_root),
                batch_size=int(payload.get("embedding_batch_size", 64)),
                chunking_method=payload.get("chunking_method") or "sentence_window",
                chunk_size=int(payload.get("chunk_size", 768)),
                chunk_overlap=int(payload.get("chunk_overlap", 128)),
                expected_identity=run.get("embedding_target"),
                on_progress=progress,
                should_stop=lambda: honor_run_control(job["run_id"]),
                **({"rebuild_id": job["run_id"]} if payload.get("job_kind") == "full_index" else {}),
            )
            if report["paused"] or honor_run_control(job["run_id"]):
                run = get_run(job["run_id"])
                run["indexing_status"] = run["status"]
                save_run(run)
                return
            append_log(
                job["run_id"],
                "Full index saved." if payload.get("job_kind") == "full_index" else "Selected-document embeddings saved; existing library vectors preserved.",
            )
            run = get_run(job["run_id"])
            run.update(
                status="done",
                indexing_status="done",
                error=None,
                error_phase=None,
                finished_at=datetime.now(UTC).isoformat(),
            )
            save_run(run)
        except Exception as exc:
            append_log(
                job["run_id"],
                f"Embeddings incomplete; retry will reuse saved vectors and completed file processing: {exc}",
            )
            run = get_run(job["run_id"])
            if run:
                run.update(
                    status="error",
                    indexing_status="error",
                    indexing_error=str(exc),
                    error=str(exc),
                    error_phase="embedding",
                    finished_at=datetime.now(UTC).isoformat(),
                )
                run.setdefault("diagnostics", []).append(failure(exc, processor=str(run.get("embedding_target") or "selected embedder"), phase="embedding"))
                if isinstance(exc, IncrementalEmbeddingError):
                    run["indexing_progress"] = {
                        key: value
                        for key, value in exc.report.items()
                        if key != "identity"
                    }
                save_run(run)
            raise

    run = run_header(job["run_id"])
    if run and run.get("status") == "error":
        raise RuntimeError(run.get("error") or "Run failed")


def main() -> None:
    from osii.domain.storage.backend import BackendSettings, LibraryBackend
    settings = BackendSettings.from_environment()
    if settings.kind == "postgres":
        from osii.domain.processing.postgres_workflow import run_worker
        return run_worker(LibraryBackend(Path(os.getenv("OSII_ROOT", "./data_volume/.osii")), settings))
    from osii.domain.storage.sidecar_jobs import SidecarJobStore
    from osii.domain.storage.job_store import JobOwnershipLost
    from osii.domain.storage.local_libraries import active_root
    base = Path(os.getenv("OSII_ROOT", "./data_volume/.osii")).resolve()
    osii_root = active_root(base)
    configure_job_store(osii_root)
    queue = SidecarJobStore(osii_root)
    idle_seconds = min(
        5.0,
        max(0.2, float(os.getenv("OSII_WORKER_POLL_SECONDS", "1"))),
    )
    worker_id = uuid.uuid4().hex
    register_worker(worker_id)
    try:
        while True:
            # Switch stores only between jobs, after the previous lease has settled.
            selected = active_root(base)
            if selected != osii_root:
                unregister_worker(worker_id)
                osii_root = selected
                configure_job_store(osii_root)
                queue = SidecarJobStore(osii_root)
                register_worker(worker_id)
            heartbeat_worker(worker_id)
            claimed = queue.claim(worker_id, include_progress=False)
            if claimed is None:
                time.sleep(idle_seconds)
                continue
            job = claimed.job.native
            def settle(outcome='done', error=None):
                try:
                    queue.finish(claimed.lease, outcome=outcome, error=error, include_progress=False)
                except JobOwnershipLost:
                    pass  # Recovery owns the job now; never finish its newer claim.
            stop_heartbeat = threading.Event()

            def keep_job_alive(lease=claimed.lease) -> None:
                while not stop_heartbeat.wait(3):
                    heartbeat_worker(worker_id)
                    try:
                        queue.heartbeat(lease)
                    except JobOwnershipLost:
                        break

            heartbeat = threading.Thread(target=keep_job_alive, daemon=True)
            heartbeat.start()
            try:
                execute_job(job, library_root=osii_root)
                honor_run_control(job["run_id"])
                run = run_header(job["run_id"])
                if run and run.get("status") == "paused":
                    settle('paused')
                elif run and run.get("status") == "cancelled":
                    settle('cancelled')
                else:
                    settle()
            except Exception as exc:
                settle('error', error=str(exc))
            finally:
                stop_heartbeat.set()
                heartbeat.join(timeout=4)
    finally:
        unregister_worker(worker_id)


if __name__ == "__main__":
    main()
