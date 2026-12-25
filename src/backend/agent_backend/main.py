"""FastAPI application for local Gemini chat without PC automation."""

import asyncio
import logging
import os
import re
import shlex
import sys
import threading
import time
import traceback
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .approval_reservation_store import SQLiteApprovalReservationStore
from .auth_api import build_auth_services, require_session
from .auth_api import router as auth_router
from .bundle_coordinator import BundleCoordinator
from .chat import router as chat_router
from .config import load_settings
from .diagnostics_api import router as diagnostics_router
from .jobs_api import router as jobs_router
from .plan_api import router as plan_router
from .policy import validate_policy_configuration
from .runtime_diagnostics import (
    close_store,
    configure_store,
    correlation_id,
    emit_event,
    emit_exception,
    is_enabled,
    reset_workflow_context,
    set_workflow_context,
)
from .runtime_privilege import enforce_backend_not_elevated
from .secondary_discovery_api import router as secondary_discovery_router
from .security import LocalWebSecurityMiddleware
from .software_approval_api import router as software_approval_router
from .software_bundle_api import router as software_bundle_router
from .software_bundles import BundleError, SQLiteBundleStore
from .software_discovery_api import router as software_discovery_router
from .software_install_api import router as software_install_router
from .software_install_worker import SoftwareInstallWorker
from .software_uninstall_api import router as software_uninstall_router
from .software_uninstall_approval_store import SQLiteSoftwareUninstallApprovalStore
from .software_uninstall_worker import SoftwareUninstallWorker
from .storage_api import router as storage_router
from .tax_invoice_folder_api import router as tax_invoice_folder_router
from .workflow_definition_store import SQLiteWorkflowDefinitionStore
from .workflow_definitions_api import router as workflow_definitions_router
from .workflow_executor import WorkflowRuntimeWorker


def enforce_single_worker(*, environ=None, argv=None) -> None:
    """Reject known multi-worker launch configurations for process-local auth state."""
    env = os.environ if environ is None else environ
    args = list(sys.argv[1:] if argv is None else argv)
    worker_values = []
    for name in ("WEB_CONCURRENCY", "UVICORN_WORKERS", "GUNICORN_WORKERS"):
        raw = env.get(name)
        if raw is not None and str(raw).strip():
            worker_values.append((name, str(raw).strip()))
    gunicorn_args = env.get("GUNICORN_CMD_ARGS")
    if gunicorn_args:
        args.extend(shlex.split(str(gunicorn_args)))

    index = 0
    while index < len(args):
        token = args[index]
        if token in ("--workers", "-w"):
            if index + 1 >= len(args):
                raise RuntimeError("Worker count argument is incomplete.")
            worker_values.append((token, args[index + 1]))
            index += 1
        elif token.startswith(("--workers=", "-w=")):
            worker_values.append((token.split("=", 1)[0], token.split("=", 1)[1]))
        index += 1

    for source, raw in worker_values:
        try:
            count = int(raw)
        except (TypeError, ValueError):
            raise RuntimeError(f"Invalid worker count in {source}.") from None
        if count < 1:
            raise RuntimeError(f"Invalid worker count in {source}.")
        if count != 1:
            raise RuntimeError(
                "Multi-worker mode is unsupported while security state is process-local."
            )


def create_app(settings=None, auth_services=None, job_store=None, workflow_store=None) -> FastAPI:
    # The process privilege check runs at ASGI startup, not app construction.
    # Importing the app for tooling/tests must not be confused with running it.
    enforce_single_worker()
    validate_policy_configuration()
    settings = settings or load_settings()
    if auth_services is None:
        auth_services = build_auth_services(settings)
    docs_enabled = settings.app_env == "development"
    application = FastAPI(
        title="AI Agent PC Automation",
        version="0.0.0",
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    application.state.settings = settings
    application.state.auth_services = auth_services
    application.state.job_store = job_store
    application.state.job_store_path = settings.job_store_path
    application.state.job_store_lock = threading.Lock()
    application.state.workflow_definition_store = workflow_store
    application.state.workflow_definition_store_path = getattr(settings, "workflow_store_path", None)
    application.state.workflow_definition_store_lock = threading.Lock()
    application.state.workflow_runtime_stop = threading.Event()
    application.state.workflow_runtime_thread = None
    application.state.approval_reservation_store = None
    application.state.approval_reservation_store_lock = threading.Lock()
    application.state.bundle_store = None
    application.state.bundle_store_lock = threading.Lock()
    application.state.bundle_coordinator_stop = threading.Event()
    application.state.bundle_coordinator_thread = None
    application.state.bundle_execution_available = False
    application.state.bundle_install_enabled = False
    application.state.bundle_execution_lock = threading.RLock()

    @application.middleware("http")
    async def runtime_diagnostics_middleware(request: Request, call_next):
        request_id = correlation_id(request.headers.get("x-correlation-id"))
        workflow_id = correlation_id(request.headers.get("x-workflow-id"))
        request.state.correlation_id = request_id
        request.state.workflow_id = workflow_id
        workflow_token = set_workflow_context(workflow_id)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception as exc:
                if is_enabled():
                    await asyncio.to_thread(
                        emit_exception,
                        event_code="REQUEST_EXCEPTION",
                    component="backend",
                    stage="request",
                    correlation=request_id,
                    error=exc,
                        fields={"route": getattr(request.scope.get("route"), "path", "unmatched")},
                    )
                raise
            response.headers["X-Correlation-ID"] = request_id
            response.headers["X-Workflow-ID"] = workflow_id
            if is_enabled():
                await asyncio.to_thread(
                    emit_event,
                    event_code="REQUEST_COMPLETED",
                component="backend",
                stage="request",
                correlation=request_id,
                severity=(
                    "ERROR" if response.status_code >= 500
                    else "WARNING" if response.status_code >= 400
                    else "INFO"
                ),
                fields={
                    "route": getattr(request.scope.get("route"), "path", "unmatched"),
                    "method": request.method,
                    "status_code": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    },
                )
            return response
        finally:
            reset_workflow_context(workflow_token)

    application.add_middleware(LocalWebSecurityMiddleware, settings=settings)
    application.include_router(auth_router)
    application.include_router(diagnostics_router)
    application.include_router(chat_router, dependencies=[Depends(require_session)])
    application.include_router(plan_router, dependencies=[Depends(require_session)])
    application.include_router(software_discovery_router, dependencies=[Depends(require_session)])
    application.include_router(secondary_discovery_router, dependencies=[Depends(require_session)])
    application.include_router(software_install_router, dependencies=[Depends(require_session)])
    application.include_router(software_uninstall_router, dependencies=[Depends(require_session)])
    application.include_router(software_approval_router, dependencies=[Depends(require_session)])
    application.include_router(software_bundle_router, dependencies=[Depends(require_session)])
    application.include_router(storage_router, dependencies=[Depends(require_session)])
    application.include_router(tax_invoice_folder_router)
    application.state.tax_invoice_folder_store_lock = threading.Lock()
    application.state.tax_invoice_folder_selection_lock = threading.Lock()
    application.state.tax_invoice_folder_selections = {}
    application.include_router(jobs_router)
    application.include_router(workflow_definitions_router)

    application.state.install_worker_stop = threading.Event()
    application.state.install_worker_thread = None
    application.state.uninstall_worker_stop = threading.Event()
    application.state.uninstall_worker_thread = None

    @application.on_event("startup")
    def start_local_install_worker() -> None:
        # Backend and its in-process Agent must never inherit an elevated token.
        # Installation execution uses the current user's WinGet context only.
        # Check the effective token immediately before serving requests.
        enforce_backend_not_elevated()
        if settings.app_env != "test":
            application.state.workflow_runtime_stop = threading.Event()
            application.state.workflow_runtime_thread = None
            try:
                workflow_store = application.state.workflow_definition_store
                if workflow_store is None and application.state.workflow_definition_store_path is not None:
                    with application.state.workflow_definition_store_lock:
                        workflow_store = application.state.workflow_definition_store
                        if workflow_store is None:
                            workflow_store = SQLiteWorkflowDefinitionStore(
                                application.state.workflow_definition_store_path
                            )
                            application.state.workflow_definition_store = workflow_store
                if workflow_store is not None:
                    workflow_worker = WorkflowRuntimeWorker(
                        workflow_store,
                        stop_event=application.state.workflow_runtime_stop,
                    )
                    # Any run left RUNNING by a process crash becomes terminal UNKNOWN.
                    # UNKNOWN runs are never automatically retried.
                    workflow_worker.recover_interrupted_runs()
                    workflow_thread = threading.Thread(
                        target=workflow_worker.run_forever,
                        name="local-workflow-runtime-worker",
                        daemon=True,
                    )
                    application.state.workflow_runtime_thread = workflow_thread
                    workflow_thread.start()
            except (OSError, RuntimeError, ValueError):
                logging.getLogger(__name__).error(
                    "Workflow runtime is unavailable; queued runs will remain durable and unexecuted."
                )
        if settings.app_env != "test":
            job_state_directory = Path(settings.job_store_path).parent
            diagnostics_directory = job_state_directory.with_name(
                job_state_directory.name + "-Diagnostics"
            )
            configure_store(diagnostics_directory / "runtime.sqlite3")
        # Keep the Windows worker idle and polling. It can execute only a
        # durable queue item created after exact-action TOTP approval.
        if os.name != "nt" or settings.app_env == "test":
            return
        try:
            store = application.state.approval_reservation_store
            if store is None:
                with application.state.approval_reservation_store_lock:
                    store = application.state.approval_reservation_store
                    if store is None:
                        store = SQLiteApprovalReservationStore(settings.job_store_path)
                        application.state.approval_reservation_store = store
            store.reconcile_expired_install_leases()
            # Bundle settings are loaded independently so a bundle-store fault
            # cannot disable the existing single-package install worker.
            if auth_services is not None and settings.master_google_sub:
                try:
                    bundle_store = SQLiteBundleStore(settings.job_store_path)
                    application.state.bundle_store = bundle_store
                    application.state.bundle_install_enabled = bundle_store.get_execution_enabled(
                        owner_id=settings.master_google_sub
                    )
                except (BundleError, ValueError, RuntimeError):
                    application.state.bundle_store = None
                    logging.getLogger(__name__).error(
                        "Bundle settings storage is unavailable; bundle execution remains OFF."
                    )
            def is_bundle_execution_enabled() -> bool:
                if (
                    not application.state.bundle_install_enabled
                    or application.state.bundle_store is None
                    or not settings.master_google_sub
                ):
                    return False
                try:
                    return application.state.bundle_store.get_execution_enabled(
                        owner_id=settings.master_google_sub
                    )
                except (BundleError, ValueError, RuntimeError):
                    return False

            worker = SoftwareInstallWorker(
                store,
                work_root=Path(settings.job_store_path).parent / "winget-work",
                stop_event=application.state.install_worker_stop,
                bundle_install_enabled=True,
                bundle_execution_enabled=is_bundle_execution_enabled,
                bundle_execution_lock=application.state.bundle_execution_lock,
            )
        except Exception:
            logging.getLogger(__name__).exception("Local software install worker could not start.")
            return

        # Uninstall has a separate durable queue and worker. It never shares
        # Install reservations or approval records.
        try:
            uninstall_store = SQLiteSoftwareUninstallApprovalStore(
                Path(settings.job_store_path).with_name("software-uninstall-approvals.sqlite3")
            )
            application.state.uninstall_approval_store = uninstall_store
            uninstall_worker = SoftwareUninstallWorker(
                uninstall_store,
                stop_event=application.state.uninstall_worker_stop,
            )
        except Exception:
            logging.getLogger(__name__).exception("Local software uninstall worker could not start.")
            uninstall_worker = None

        uninstall_stop = application.state.uninstall_worker_stop

        def run_uninstall_worker() -> None:
            if uninstall_worker is None:
                return
            while not uninstall_stop.is_set():
                try:
                    job = uninstall_worker.run_once()
                    if job is None:
                        uninstall_stop.wait(2)
                except Exception:
                    logging.getLogger(__name__).exception(
                        "Local software uninstall worker stopped a queue cycle."
                    )
                    uninstall_stop.wait(5)

        uninstall_thread = threading.Thread(
            target=run_uninstall_worker,
            name="local-approved-winget-uninstall-worker",
            daemon=True,
        )
        application.state.uninstall_worker_thread = uninstall_thread
        uninstall_thread.start()

        stop = application.state.install_worker_stop

        def run_worker() -> None:
            while not stop.is_set():
                try:
                    job = worker.run_once()
                    if job is None:
                        stop.wait(2)
                except Exception:
                    # Storage faults must not crash the HTTP server. A claimed
                    # job will age to UNKNOWN and is never auto-retried.
                    logging.getLogger(__name__).exception("Local software install worker stopped a queue cycle.")
                    stop.wait(5)

        thread = threading.Thread(
            target=run_worker,
            name="local-approved-winget-worker",
            daemon=True,
        )
        application.state.install_worker_thread = thread
        thread.start()

        # Keep the coordinator available while the user-controlled switch is OFF.
        # Its dispatch callback and the worker's claim gate both enforce the persisted state.
        if (
            application.state.bundle_store is not None
            and auth_services is not None
            and settings.master_google_sub
        ):
            try:
                coordinator = BundleCoordinator(
                    bundle_store=application.state.bundle_store,
                    approval_store=store,
                    owner_id=settings.master_google_sub,
                    execution_enabled=is_bundle_execution_enabled,
                    execution_lock=application.state.bundle_execution_lock,
                )
                coordinator_thread = threading.Thread(
                    target=coordinator.run_forever,
                    args=(application.state.bundle_coordinator_stop,),
                    name="local-approved-bundle-coordinator",
                    daemon=True,
                )
                coordinator_thread.start()
                application.state.bundle_coordinator_thread = coordinator_thread
                application.state.bundle_execution_available = True
            except (BundleError, ValueError, RuntimeError):
                logging.getLogger(__name__).error(
                    "Bundle coordinator could not start; bundle execution remains unavailable."
                )

    @application.on_event("shutdown")
    def stop_local_install_worker() -> None:
        application.state.workflow_runtime_stop.set()
        workflow_thread = application.state.workflow_runtime_thread
        if workflow_thread is not None and workflow_thread.is_alive():
            workflow_thread.join()
        application.state.bundle_coordinator_stop.set()
        coordinator_thread = application.state.bundle_coordinator_thread
        if coordinator_thread is not None:
            coordinator_thread.join()
        application.state.install_worker_stop.set()
        application.state.uninstall_worker_stop.set()
        uninstall_thread = application.state.uninstall_worker_thread
        if uninstall_thread is not None:
            uninstall_thread.join()
        thread = application.state.install_worker_thread
        if thread is not None:
            # Shutdown is not complete until the worker has observed the stop
            # signal and the contained WinGet process has exited.
            thread.join()
        bundle_store = application.state.bundle_store
        if bundle_store is not None:
            bundle_store.close()
        close_store()

    return application


settings = load_settings()
app = create_app(settings)

INVALID_REQUEST = (
    'Invalid request. Send JSON like {"message": "...", "language": "th"} '
    "with 1 to 2000 characters and language th or en."
)
SAFE_GEMINI_ERROR_CODES = frozenset(
    {
        "key_or_access",
        "quota_exceeded",
        "model_unavailable",
        "provider_unavailable",
        "request_rejected",
        "request_timeout",
        "network_error",
        "invalid_response",
        "empty_response",
        "google_cloud_auth_missing",
        "sdk_runtime_error",
        "unknown",
    }
)
SAFE_PLAN_ERROR_CODES = frozenset({"gemini_plan_unavailable", "invalid_structured_plan"})
SAFE_ERROR_TYPE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": INVALID_REQUEST})


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    if exc.status_code == 405:
        detail = "Method Not Allowed"
    elif exc.status_code == 404:
        detail = "Not Found"
    elif (
        exc.status_code == 502
        and request.url.path in {"/api/chat", "/api/settings/gemini/test"}
        and isinstance(exc.detail, dict)
        and set(exc.detail).issubset({"code", "error_type", "stage", "trace"})
        and "code" in exc.detail
        and isinstance(exc.detail["code"], str)
        and exc.detail["code"] in SAFE_GEMINI_ERROR_CODES
        and (
            "error_type" not in exc.detail
            or (
                isinstance(exc.detail["error_type"], str)
                and SAFE_ERROR_TYPE_PATTERN.fullmatch(exc.detail["error_type"])
            )
        )
        and (
            "stage" not in exc.detail
            or (
                isinstance(exc.detail["stage"], str)
                and SAFE_ERROR_TYPE_PATTERN.fullmatch(exc.detail["stage"])
            )
        )
        and (
            "trace" not in exc.detail
            or (
                isinstance(exc.detail["trace"], str)
                and len(exc.detail["trace"]) <= 256
                and re.fullmatch(r"[A-Za-z0-9_.,-]+", exc.detail["trace"])
            )
        )
    ):
        detail = exc.detail
    elif (
        exc.status_code == 502
        and request.url.path == "/api/plans"
        and isinstance(exc.detail, dict)
        and set(exc.detail).issubset({"code", "provider_code"})
        and exc.detail.get("code") in SAFE_PLAN_ERROR_CODES
        and (
            "provider_code" not in exc.detail
            or exc.detail["provider_code"] in SAFE_GEMINI_ERROR_CODES
        )
    ):
        # Expose only fixed, allowlisted plan error codes; never provider messages.
        detail = exc.detail
    else:
        detail = "Internal server error."
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Do not include request data or exception text, which could contain a message.
    frames = traceback.extract_tb(exc.__traceback__)
    safe_frames = [
        traceback.FrameSummary(frame.filename, frame.lineno, frame.name, line="")
        for frame in frames
    ]
    logging.getLogger(__name__).error(
        "Unexpected request failure\n%s", "".join(traceback.format_list(safe_frames))
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
