from typing import Literal

import asyncio
import logging

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.actions.action_store import (
    ActionStoreError,
    action_to_dict,
    create_action,
    delete_action,
    get_action,
    init_action_store,
    list_actions,
    update_action_status,
)
from app.actions.executor import ActionExecutionError, execute_action
from app.agents.modes import AgentModeName, list_modes
from app.agents.roles import list_roles
from app.briefs.brief_store import BriefStoreError, brief_to_dict, get_latest_brief, init_brief_store
from app.briefs.daily_launch import DailyLaunchError, get_daily_launch_brief
from app.briefs.rss_brief import RssBriefError, ensure_sources_file, generate_morning_brief
from app.briefs.smart_brief import SmartBriefError, generate_smart_brief_payload
from app.browser_extension.bridge import (
    BrowserExtensionError,
    browser_extension_status,
    format_browser_training_response,
    next_action,
    record_action_result,
    record_snapshot,
    run_browser_training,
)
from app.chat_service import ChatServiceError, process_chat_messages
from app.config import settings
from app.agents.understanding import build_understanding_frame, understanding_to_dict
from app.cognition.context import attach_cognitive_context, build_cognitive_context
from app.cognition.output_sanitizer import sanitize_assistant_output
from app.cognition.problem_solver import build_exception_recovery_response
from app.cognition.problem_store import (
    ProblemStoreError,
    init_problem_store,
    problem_resolver_status,
)
from app.cognition.ml_adaptation import ml_adaptation_status
from app.cognition.reinforcement_store import (
    ReinforcementStoreError,
    event_to_dict,
    init_reinforcement_store,
    list_reward_events,
    record_reward_event,
    reinforcement_status,
)
from app.cognition.structured_interpreter import refine_understanding_with_ollama
from app.curiosity.curiosity_loop import (
    CuriosityError,
    curiosity_status,
    ensure_curiosity_sources_file,
    init_curiosity_store,
    list_curiosity_items,
    run_curiosity_once,
    start_curiosity_background_task,
)
from app.agents.operator_journal import (
    OperatorJournalError,
    init_operator_journal,
    list_operator_ticks,
    operator_status,
    operator_tick_to_dict,
    record_operator_tick,
)
from app.doctor.autonomy_readiness import autonomy_readiness
from app.doctor.diagnostics import run_doctor
from app.files.local_files import (
    LocalFileError,
    ensure_allowed_paths_file,
    list_directory,
    read_text_file,
    resolve_allowed_path,
    roots_to_dicts,
    search_files,
)
from app.heartbeat.scheduler import (
    HeartbeatError,
    ensure_heartbeats_file,
    heartbeat_status,
    run_heartbeat_job,
    start_heartbeat_background_task,
)
from app.jobs.job_store import (
    JobStoreError,
    cancel_job,
    enqueue_job,
    ensure_job_store,
    get_job,
    job_runner_status,
    list_jobs,
    recover_running_jobs,
)
from app.jobs.worker import run_next_job_once, start_job_worker_background_task
from app.integrations.gmail_client import (
    GmailIntegrationError,
    create_gmail_reply_draft,
    find_sent_examples,
    format_email_for_prompt,
    format_sent_examples_for_prompt,
    get_gmail_message,
    gmail_status,
    list_gmail_messages,
    message_to_dict,
)
from app.integrations.gmail_auto_reply import GmailAutoReplyError, run_gmail_auto_reply_once
from app.integrations.gmail_chat import parse_reply_draft
from app.integrations.gmail_auth import GmailAuthLaunchError, start_gmail_oauth_flow
from app.integrations.google_calendar_client import (
    calendar_event_to_dict,
    calendar_status,
    list_calendar_events,
)
from app.integrations.inbox_smart import collect_inbox_signals
from app.integrations.browser import open_url
from app.integrations.browser_assistant import (
    BrowserAssistError,
    detect_browser_assist,
    open_assisted_browser_from_message,
)
from app.integrations.spotify_assistant import (
    SpotifyAssistError,
    detect_spotify_request,
    open_spotify_from_message,
)
from app.integrations.beeper_assistant import (
    BeeperAssistantError,
    build_beeper_chat_response,
    open_beeper,
    wants_beeper_reply,
)
from app.integrations.stitch_design import (
    StitchDesignError,
    build_stitch_prompt,
    format_stitch_design_response,
    prepare_stitch_design,
    wants_stitch_design,
)
from app.integrations.desktop_automation import (
    DesktopAutomationError,
    click_pixel,
    click_ratio,
    desktop_status,
    press_key,
)
from app.integrations.linkedin_assistant import (
    LinkedInAssistantError,
    draft_linkedin_comment,
    draft_linkedin_post,
    ensure_linkedin_file,
    linkedin_status,
)
from app.llm.ollama_client import OllamaClientError, ask_ollama
from app.memory.memory_store import (
    MemoryStoreError,
    add_memory,
    delete_memory,
    init_memory_store,
    list_memories,
    memory_to_dict,
)
from app.memory.operating_rules_store import (
    OperatingRulesError,
    add_operating_rule,
    list_operating_rules,
    remove_operating_rule,
    rule_to_dict,
)
from app.memory.cluster_store import list_memory_clusters
from app.memory.embedding_store import (
    EmbeddingStoreError,
    embedding_status,
    rebuild_memory_embeddings,
)
from app.memory.learning_loop import MemoryLearningError, consolidate_learning, learning_status
from app.memory.memory_router import route_memory
from app.memory.chat_history_store import (
    ChatHistoryError,
    append_chat_exchange,
    chat_message_to_dict,
    chat_session_to_dict,
    get_chat_messages,
    init_chat_history_store,
    list_chat_sessions,
)
from app.memory.obsidian_store import (
    ObsidianMemoryError,
    ensure_obsidian_vault,
    hydrate_obsidian_vault,
    import_obsidian_notes_to_memories,
    mirror_memory_to_obsidian,
    open_obsidian_vault,
    organize_obsidian_vault,
    obsidian_status,
    seed_obsidian_memory_vault,
    sync_memories_to_obsidian,
)
from app.memory.knowledge_ingestion import (
    KnowledgeIngestionError,
    import_machine_learning_knowledge,
    knowledge_ingestion_status,
)
from app.memory.profile_store import ProfileStoreError, ensure_profile_file, load_profile
from app.messaging.telegram_bot import start_telegram_background_task, telegram_config_status
from app.projects.project_store import (
    ProjectStoreError,
    build_branch_plan,
    build_cursor_prompt,
    ensure_projects_file,
    load_projects,
    project_tree,
    read_project_file,
)
from app.project_factory.planner import (
    ProjectFactoryError,
    build_project_plan,
    create_project_factory_actions,
)
from app.project_factory.local_coder import LocalProjectCoderError, generate_local_v1
from app.project_factory.automation import (
    auto_execute_project_factory_actions,
    project_factory_auto_status,
)
from app.project_factory.agent_runner import list_project_factory_agent_events
from app.projects.task_store import (
    TaskStoreError,
    create_task,
    delete_task,
    init_task_store,
    list_tasks,
    task_to_dict,
)
from app.security.action_policy import autonomy_policy_text, can_auto_execute, policy_levels
from app.security.api_auth import is_request_trusted, require_sensitive_access
from app.skills.registry import ensure_skills_file, list_skills
from app.social.instagram_public import (
    InstagramPublicError,
    ensure_socials_file,
    fetch_instagram_public_snapshots,
    instagram_status,
)
from app.screen.screen_reader import (
    ScreenReaderError,
    analyze_screen,
    capture_screen,
    screen_status,
)
from app.screen.visual_action import VisualActionError, analyze_visual_action
from app.screen.screen_navigator import (
    ScreenNavigationError,
    format_screen_navigation_response,
    navigate_screen,
)
from app.screen.training_autopilot import (
    ScreenTrainingError,
    format_training_autopilot_response,
    run_training_autopilot,
)
from app.screen.screen_watcher import (
    latest_screen_analysis,
    run_screen_watch_once,
    start_screen_watch_background_task,
)
from app.self_improvement.loop import (
    SelfImproveError,
    build_self_improvement_plan,
    detect_self_improvement_request,
    execute_self_improvement_loop,
    format_self_improvement_response,
    list_self_code_runs,
    list_self_improvement_events,
    self_improvement_plan_to_dict,
)
from app.terminal.terminal_doctor import (
    TerminalDoctorError,
    analyze_terminal_error,
    diagnosis_to_dict,
    launch_terminal_fix,
)
from app.tools.registry import list_tools
from app.tools.rust_indexer import RustIndexerError, rust_indexer_status, scan_path
from app.web.web_search import WebSearchError, format_web_results, search_web
from app.proactive.store import (
    ProactiveStoreError,
    get_pending_proactive,
    init_proactive_store,
    mark_proactive_read,
    proactive_store_status,
    push_proactive,
)


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)
    web_preview: dict[str, object] | None = None
    cognitive_trace: dict[str, object] | None = None


class ChatRequest(BaseModel):
    messages: list[Message] = Field(default_factory=list, max_length=50)
    mode: AgentModeName = "chat"
    session_id: str = Field(default="", max_length=120)


class UnderstandRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)
    context: list[Message] = Field(default_factory=list, max_length=20)


class SelfImproveRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)
    source: str = Field(default="api", max_length=80)
    auto_launch_agent: bool | None = None


class ChatResponse(BaseModel):
    message: Message
    saved_memory: dict[str, object] | None = None
    pending_action: dict[str, object] | None = None
    session_id: str | None = None


class MemoryCreateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=600)
    category: str = Field(default="general", min_length=1, max_length=40)


class OperatingRuleCreateRequest(BaseModel):
    text: str = Field(min_length=4, max_length=320)


class MemoryRouteRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(default=8, ge=1, le=20)


class MemoryEmbeddingRebuildRequest(BaseModel):
    limit: int = Field(default=200, ge=1, le=1000)


class MemoryLearningRequest(BaseModel):
    limit: int = Field(default=120, ge=1, le=500)
    rebuild_embeddings: bool = False


class ReinforcementFeedbackRequest(BaseModel):
    state_key: str = Field(min_length=1, max_length=120)
    action_key: str = Field(min_length=1, max_length=120)
    reward: float = Field(ge=-1.5, le=1.5)
    reason: str = Field(default="feedback manuel Victor", max_length=240)


class CuriosityRunRequest(BaseModel):
    force: bool = False


class ObsidianImportRequest(BaseModel):
    limit: int = Field(default=200, ge=1, le=1000)
    rebuild_embeddings: bool = False


class ObsidianSeedRequest(BaseModel):
    import_to_sqlite: bool = True
    limit: int = Field(default=500, ge=1, le=1000)
    rebuild_embeddings: bool = False


class KnowledgeImportRequest(BaseModel):
    source_dir: str = Field(default="docs", min_length=1, max_length=260)
    pattern: str = Field(default="*.pdf", min_length=1, max_length=80)
    limit: int = Field(default=20, ge=1, le=100)
    max_pages: int = Field(default=14, ge=1, le=80)
    import_to_sqlite: bool = True
    write_obsidian: bool = True
    rebuild_embeddings: bool = False
    replace_existing: bool = True


class FileReadRequest(BaseModel):
    root: str = Field(min_length=1, max_length=80)
    path: str = Field(min_length=1, max_length=500)


class RustIndexScanRequest(BaseModel):
    root: str = Field(default="Eva project", min_length=1, max_length=80)
    path: str = Field(default=".", min_length=1, max_length=500)
    max_items: int = Field(default=500, ge=1, le=5000)


class FileSummaryRequest(FileReadRequest):
    instruction: str = Field(
        default="Resume ce fichier clairement et donne les points importants.",
        min_length=1,
        max_length=500,
    )


class ProjectFileReadRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)


class CursorPromptRequest(BaseModel):
    task: str = Field(min_length=1, max_length=5000)


class BranchPlanRequest(BaseModel):
    branch_name: str = Field(min_length=1, max_length=120)


class TerminalErrorRequest(BaseModel):
    error: str = Field(min_length=1, max_length=20_000)


class TerminalErrorAnalyzeRequest(BaseModel):
    error: str = Field(min_length=1, max_length=20_000)
    auto_fix: bool = False


class TerminalFixRequest(BaseModel):
    fix_key: str = Field(min_length=1, max_length=120)


class ProjectTaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2000)
    priority: Literal["low", "normal", "high"] = "normal"


class ProjectDraftRequest(BaseModel):
    instruction: str = Field(default="", max_length=5000)


class ProjectFactoryPlanRequest(BaseModel):
    idea: str = Field(min_length=8, max_length=8000)
    project_name: str = Field(default="", max_length=120)


class AutonomyJobCreateRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=20_000)
    kind: Literal["chat_task", "autonomous_task", "telegram_task", "project_task"] = "autonomous_task"
    source: str = Field(default="web", max_length=80)
    priority: str = Field(default="normal", max_length=40)
    payload: dict[str, object] = Field(default_factory=dict)
    session_id: str = Field(default="", max_length=120)


class ActionCreateRequest(BaseModel):
    action_type: Literal[
        "command",
        "read_file",
        "write_file",
        "delete_path",
        "codex_prompt",
        "project_local_code_v1",
        "git_initial_commit",
        "git_push",
    ]
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    payload: dict[str, object] = Field(default_factory=dict)


class CommandActionRequest(BaseModel):
    command: str = Field(min_length=1, max_length=5000)
    cwd: str = Field(default="", max_length=1000)
    title: str = Field(default="Executer une commande locale", max_length=200)


class CodexPromptActionRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)
    project: str = Field(default="", max_length=200)
    title: str = Field(default="Preparer un prompt Cursor/Codex", max_length=200)


class WebSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=8)


class BrowserOpenTabsRequest(BaseModel):
    urls: list[str] = Field(default_factory=list, max_length=8)


class BrowserAssistRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class StitchDesignRequest(BaseModel):
    request: str = Field(min_length=1, max_length=8000)
    project_name: str = Field(default="Projet frontend", max_length=120)
    design_direction: str = Field(default="", max_length=2000)
    open_in_browser: bool = True


class SpotifyOpenRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class BeeperRequest(BaseModel):
    message: str = Field(
        default="Lis mes messages Beeper visibles et fais-moi un debrief.",
        min_length=1,
        max_length=2000,
    )


class DesktopClickRequest(BaseModel):
    x: int = Field(ge=0, le=20000)
    y: int = Field(ge=0, le=20000)


class DesktopClickRatioRequest(BaseModel):
    x_ratio: float = Field(ge=0.0, le=1.0)
    y_ratio: float = Field(ge=0.0, le=1.0)


class DesktopKeyRequest(BaseModel):
    key: Literal[
        "enter",
        "space",
        "tab",
        "escape",
        "media_play_pause",
        "media_next",
        "media_previous",
        "volume_up",
        "volume_down",
        "volume_mute",
    ]
    presses: int = Field(default=1, ge=1, le=20)


class DailyLaunchRequest(BaseModel):
    force: bool = False


class ScreenAnalyzeRequest(BaseModel):
    instruction: str = Field(default="", max_length=2000)
    auto_fix: bool = False


class VisualActionRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)
    execute: bool = True


class ScreenNavigationRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=3000)
    max_steps: int = Field(default=4, ge=1, le=8)


class ScreenTrainingRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)
    max_rounds: int = Field(default=14, ge=1, le=40)


class BrowserExtensionSnapshotRequest(BaseModel):
    extension_id: str = Field(default="eva-brave-extension", max_length=120)
    tab_id: str = Field(default="", max_length=240)
    tab_url: str = Field(default="", max_length=2000)
    title: str = Field(default="", max_length=500)
    visible_text: str = Field(default="", max_length=8000)
    viewport: dict[str, object] = Field(default_factory=dict)
    elements: list[dict[str, object]] = Field(default_factory=list, max_length=200)
    captured_at: str = Field(default="", max_length=80)


class BrowserExtensionActionResultRequest(BaseModel):
    action_id: str = Field(min_length=1, max_length=120)
    tab_id: str = Field(default="", max_length=240)
    ok: bool = False
    message: str = Field(default="", max_length=1000)
    url: str = Field(default="", max_length=2000)
    title: str = Field(default="", max_length=500)
    completed_at: str = Field(default="", max_length=80)


class BrowserExtensionTrainingRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)
    max_rounds: int = Field(default=14, ge=1, le=40)


class GmailReplyDraftRequest(BaseModel):
    message_id: str = Field(min_length=1, max_length=200)
    instruction: str = Field(
        default="Redige une reponse claire, directe et cordiale.",
        min_length=1,
        max_length=5000,
    )
    create_in_gmail: bool = True
    open_in_browser: bool = True


class GmailAutoReplyRunRequest(BaseModel):
    max_results: int = Field(default=10, ge=1, le=25)
    dry_run: bool = False


class LinkedInPostDraftRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=5000)
    angle: str = Field(default="", max_length=1000)
    audience: str = Field(default="", max_length=1000)
    format_name: str = Field(default="post court", min_length=1, max_length=80)


class LinkedInCommentDraftRequest(BaseModel):
    post_context: str = Field(min_length=1, max_length=8000)
    intent: str = Field(default="", max_length=1000)


class ProactiveReadRequest(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=50)


class ProactivePushRequest(BaseModel):
    source: str = Field(default="manual", min_length=1, max_length=80)
    content: str = Field(min_length=1, max_length=4000)
    kind: str = Field(default="info", max_length=40)


app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.parsed_cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

ensure_profile_file()
init_memory_store()
ensure_obsidian_vault()
ensure_allowed_paths_file()
ensure_sources_file()
ensure_curiosity_sources_file()
ensure_projects_file()
ensure_heartbeats_file()
ensure_linkedin_file()
ensure_socials_file()
ensure_skills_file()
init_brief_store()
init_task_store()
init_action_store()
init_chat_history_store()
init_problem_store()
init_reinforcement_store()
init_curiosity_store()
init_operator_journal()
ensure_job_store()
recover_running_jobs()
init_proactive_store()

telegram_task: asyncio.Task[None] | None = None
heartbeat_task: asyncio.Task[None] | None = None
screen_watch_task: asyncio.Task[None] | None = None
job_worker_task: asyncio.Task[None] | None = None
curiosity_task: asyncio.Task[None] | None = None


@app.on_event("startup")
async def startup_event() -> None:
    global curiosity_task, heartbeat_task, job_worker_task, screen_watch_task, telegram_task
    telegram_task = start_telegram_background_task()
    heartbeat_task = start_heartbeat_background_task()
    screen_watch_task = start_screen_watch_background_task()
    job_worker_task = start_job_worker_background_task()
    curiosity_task = start_curiosity_background_task()


@app.on_event("shutdown")
async def shutdown_event() -> None:
    if telegram_task:
        telegram_task.cancel()
    if heartbeat_task:
        heartbeat_task.cancel()
    if screen_watch_task:
        screen_watch_task.cancel()
    if job_worker_task:
        job_worker_task.cancel()
    if curiosity_task:
        curiosity_task.cancel()


@app.get("/health")
async def health() -> dict[str, str]:
    from app.llm.brain import model_for_tier, resolve_provider

    provider = resolve_provider()
    model = model_for_tier("chat", provider)
    model_label = model if provider == "ollama" else f"{provider.capitalize()} · {model}"
    return {
        "status": "ok",
        "model": model_label,
    }


@app.get("/messaging/telegram/status", dependencies=[Depends(require_sensitive_access)])
async def telegram_status() -> dict[str, object]:
    return telegram_config_status()


@app.get("/gmail/status", dependencies=[Depends(require_sensitive_access)])
async def gmail_config_status() -> dict[str, object]:
    return gmail_status()


@app.post("/gmail/connect", dependencies=[Depends(require_sensitive_access)])
async def gmail_connect(force_reconnect: bool = Query(default=False)) -> dict[str, object]:
    try:
        return start_gmail_oauth_flow(force_reconnect=force_reconnect)
    except GmailAuthLaunchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/calendar/status", dependencies=[Depends(require_sensitive_access)])
async def google_calendar_status() -> dict[str, object]:
    return calendar_status()


@app.get("/calendar/events", dependencies=[Depends(require_sensitive_access)])
async def google_calendar_events(
    days: int = Query(default=7, ge=1, le=30),
    max_results: int = Query(default=10, ge=1, le=25),
) -> dict[str, object]:
    try:
        events = list_calendar_events(days=days, max_results=max_results)
    except GmailIntegrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "events": [calendar_event_to_dict(event) for event in events],
    }


@app.get("/linkedin/status", dependencies=[Depends(require_sensitive_access)])
async def linkedin_config_status() -> dict[str, object]:
    return linkedin_status()


@app.get("/social/instagram/status", dependencies=[Depends(require_sensitive_access)])
async def instagram_config_status() -> dict[str, object]:
    return instagram_status()


@app.get("/social/instagram/public-snapshot", dependencies=[Depends(require_sensitive_access)])
async def instagram_public_snapshot() -> dict[str, object]:
    try:
        return await fetch_instagram_public_snapshots()
    except InstagramPublicError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/heartbeat/status", dependencies=[Depends(require_sensitive_access)])
async def heartbeat_config_status() -> dict[str, object]:
    return heartbeat_status()


@app.post("/heartbeat/run/{job_key}", dependencies=[Depends(require_sensitive_access)])
async def heartbeat_run(job_key: str) -> dict[str, object]:
    try:
        return await run_heartbeat_job(job_key)
    except HeartbeatError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (RssBriefError, BriefStoreError, OllamaClientError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/jobs/status", dependencies=[Depends(require_sensitive_access)])
async def jobs_status() -> dict[str, object]:
    return job_runner_status()


@app.get("/jobs", dependencies=[Depends(require_sensitive_access)])
async def jobs(status: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=300)) -> dict[str, object]:
    try:
        return {
            "status": job_runner_status(),
            "jobs": list_jobs(status=status, limit=limit),
        }
    except JobStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/jobs", dependencies=[Depends(require_sensitive_access)])
async def create_job(request: AutonomyJobCreateRequest) -> dict[str, object]:
    try:
        job = enqueue_job(
            request.instruction,
            kind=request.kind,
            source=request.source,
            priority=request.priority,
            payload=dict(request.payload),
            session_id=request.session_id,
        )
    except JobStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "queued": True,
        "job": job,
        "status": job_runner_status(),
    }


@app.get("/jobs/{job_id}", dependencies=[Depends(require_sensitive_access)])
async def job_detail(job_id: str) -> dict[str, object]:
    try:
        return {"job": get_job(job_id)}
    except JobStoreError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/jobs/run-next", dependencies=[Depends(require_sensitive_access)])
async def jobs_run_next() -> dict[str, object]:
    try:
        return await run_next_job_once()
    except JobStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/jobs/{job_id}/cancel", dependencies=[Depends(require_sensitive_access)])
async def jobs_cancel(job_id: str) -> dict[str, object]:
    try:
        return {
            "cancelled": True,
            "job": cancel_job(job_id),
        }
    except JobStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/doctor")
async def doctor() -> dict[str, object]:
    return await run_doctor()


@app.get("/agents/modes")
async def agent_modes() -> dict[str, object]:
    return {
        "modes": list_modes(),
    }


@app.get("/agents/roles")
async def agent_roles(message: str = "", mode: str = "chat") -> dict[str, object]:
    return list_roles(message=message, mode=mode)


@app.get("/tools")
async def tools() -> dict[str, object]:
    return {
        "tools": list_tools(),
    }


@app.get("/tools/rust-index/status", dependencies=[Depends(require_sensitive_access)])
async def rust_index_status() -> dict[str, object]:
    return rust_indexer_status()


@app.post("/tools/rust-index/scan", dependencies=[Depends(require_sensitive_access)])
async def rust_index_scan(request: RustIndexScanRequest) -> dict[str, object]:
    try:
        root, target = resolve_allowed_path(request.root, request.path)
        result = scan_path(target, max_items=request.max_items)
    except (LocalFileError, RustIndexerError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "root": {
            "name": root.name,
            "path": str(root.path),
            "description": root.description,
        },
        "scan": result,
    }


@app.get("/skills")
async def skills() -> dict[str, object]:
    return {
        "skills": list_skills(),
    }


@app.get("/autonomy", dependencies=[Depends(require_sensitive_access)])
async def autonomy() -> dict[str, object]:
    return {
        "mode": settings.eva_autonomy_mode,
        "auto_execute_actions": settings.eva_auto_execute_actions,
        "auto_execute_commands": settings.eva_auto_execute_commands,
        "auto_write_files": settings.eva_auto_write_files,
        "allow_write_any_path": settings.eva_allow_write_any_path,
        "allow_auto_delete": settings.eva_allow_auto_delete,
        "allow_auto_git_push": settings.eva_allow_auto_git_push,
        "allow_auto_external_send": settings.eva_allow_auto_external_send,
        "policy": autonomy_policy_text(),
        "levels": policy_levels(),
        "project_factory": project_factory_auto_status(),
        "auto_without_confirmation": [
            "lecture/analyse dans les dossiers configures",
            "recherche web gratuite",
            "lecture Gmail si OAuth local est configure",
            "brouillon LinkedIn sans publication",
            "heartbeat local si active",
            "brouillon de reponse email sans envoi",
            "resume",
            "creation de taches locales",
            "preparation de prompts Cursor/Codex",
            "ouverture de sites et apps supportees",
            "commandes locales non critiques",
            "creation de workspace projet",
            "copie presse-papiers et ouverture Cursor",
            "commit Git local initial",
            "creation de repo GitHub si gh est connecte",
            "self-improvement: memoire, tache locale et prompt Cursor",
            "auto-reponse Gmail evidente si EVA_GMAIL_AUTO_SEND_OBVIOUS_REPLIES=true, EVA_ALLOW_AUTO_EXTERNAL_SEND=true et gmail.send actif",
        ],
        "protected_even_in_operator": [
            "suppression de fichiers sauf EVA_ALLOW_AUTO_DELETE=true",
            "git push sauf EVA_ALLOW_AUTO_GIT_PUSH=true ou EVA_PROJECT_FACTORY_AUTO_PUSH=true",
            "publication",
            "envoi de message",
            "envoi d'email non evident ou sans flags Gmail explicites",
            "publication LinkedIn",
            "commandes critiques: reset, clean, delete, shutdown, format, execution policy",
            "auto-modification par cursor-agent sauf EVA_SELF_IMPROVE_AUTO_CURSOR_AGENT=true ou demande explicite",
        ],
    }


@app.get("/autonomy/readiness", dependencies=[Depends(require_sensitive_access)])
async def autonomy_readiness_route() -> dict[str, object]:
    return autonomy_readiness()


@app.get("/operator/status", dependencies=[Depends(require_sensitive_access)])
async def operator_journal_status() -> dict[str, object]:
    try:
        return operator_status()
    except OperatorJournalError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/operator/ticks", dependencies=[Depends(require_sensitive_access)])
async def operator_journal_ticks(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, object]:
    try:
        ticks = list_operator_ticks(limit=limit)
    except OperatorJournalError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "ticks": [operator_tick_to_dict(tick) for tick in ticks],
    }


@app.get("/resolver/status", dependencies=[Depends(require_sensitive_access)])
async def resolver_status(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, object]:
    try:
        return problem_resolver_status(limit=limit)
    except ProblemStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/reinforcement/status", dependencies=[Depends(require_sensitive_access)])
async def reinforcement_status_route(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, object]:
    try:
        return reinforcement_status(limit=limit)
    except ReinforcementStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/reinforcement/events", dependencies=[Depends(require_sensitive_access)])
async def reinforcement_events(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, object]:
    try:
        events = list_reward_events(limit=limit)
    except ReinforcementStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "events": [event_to_dict(event) for event in events],
    }


@app.post("/reinforcement/feedback", dependencies=[Depends(require_sensitive_access)])
async def reinforcement_feedback(request: ReinforcementFeedbackRequest) -> dict[str, object]:
    try:
        event = record_reward_event(
            state_key=request.state_key,
            action_key=request.action_key,
            reward=request.reward,
            source="manual_feedback",
            reason=request.reason,
            status="manual",
        )
    except ReinforcementStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "recorded": True,
        "event": event_to_dict(event),
    }


@app.get("/curiosity/status", dependencies=[Depends(require_sensitive_access)])
async def curiosity_status_route(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, object]:
    try:
        return curiosity_status(limit=limit)
    except CuriosityError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/curiosity/items", dependencies=[Depends(require_sensitive_access)])
async def curiosity_items(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, object]:
    try:
        return {"items": list_curiosity_items(limit=limit)}
    except CuriosityError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/curiosity/run", dependencies=[Depends(require_sensitive_access)])
async def curiosity_run(request: CuriosityRunRequest) -> dict[str, object]:
    try:
        return await run_curiosity_once(force=request.force)
    except CuriosityError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/profile", dependencies=[Depends(require_sensitive_access)])
async def profile() -> dict[str, object]:
    try:
        loaded_profile = load_profile()
    except ProfileStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "loaded": True,
        "profile": loaded_profile,
    }


@app.get("/memories", dependencies=[Depends(require_sensitive_access)])
async def memories() -> dict[str, object]:
    try:
        loaded_memories = list_memories()
    except MemoryStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "loaded": True,
        "memories": [memory_to_dict(memory) for memory in loaded_memories],
    }


@app.get("/memory/clusters", dependencies=[Depends(require_sensitive_access)])
async def memory_clusters() -> dict[str, object]:
    return {
        "clusters": list_memory_clusters(),
    }


@app.post("/memory/route", dependencies=[Depends(require_sensitive_access)])
async def memory_route(request: MemoryRouteRequest) -> dict[str, object]:
    context = route_memory(request.query, limit=request.limit)
    return {
        "query": request.query,
        "intent": {
            "name": context.intent_name,
            "summary": context.intent_summary,
        },
        "clusters": [
            {
                "key": route.cluster.key,
                "label": route.cluster.label,
                "score": route.score,
            }
            for route in context.clusters
        ],
        "vector_available": context.vector_available,
        "vector_error": context.vector_error,
        "results": [
            {
                "memory": memory_to_dict(result.memory),
                "score": result.score,
                "cluster_key": result.cluster_key,
                "signals": result.signals,
            }
            for result in context.results
        ],
    }


@app.get("/memory/embeddings/status", dependencies=[Depends(require_sensitive_access)])
async def memory_embeddings_status() -> dict[str, object]:
    try:
        return embedding_status()
    except EmbeddingStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/memory/embeddings/rebuild", dependencies=[Depends(require_sensitive_access)])
async def memory_embeddings_rebuild(request: MemoryEmbeddingRebuildRequest) -> dict[str, object]:
    try:
        return rebuild_memory_embeddings(limit=request.limit)
    except EmbeddingStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/memory/learning/status", dependencies=[Depends(require_sensitive_access)])
async def memory_learning_status() -> dict[str, object]:
    return learning_status()


@app.get("/learning/ml-adaptation/status", dependencies=[Depends(require_sensitive_access)])
async def learning_ml_adaptation_status(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, object]:
    return ml_adaptation_status(limit=limit)


@app.post("/memory/learning/consolidate", dependencies=[Depends(require_sensitive_access)])
async def memory_learning_consolidate(request: MemoryLearningRequest) -> dict[str, object]:
    try:
        return consolidate_learning(
            limit=request.limit,
            rebuild_embeddings=request.rebuild_embeddings,
        )
    except MemoryLearningError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/chat/history", dependencies=[Depends(require_sensitive_access)])
async def chat_history() -> dict[str, object]:
    try:
        sessions = list_chat_sessions()
    except ChatHistoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "sessions": [chat_session_to_dict(session) for session in sessions],
    }


@app.get("/chat/history/{session_id}", dependencies=[Depends(require_sensitive_access)])
async def chat_history_messages(session_id: str) -> dict[str, object]:
    try:
        messages = get_chat_messages(session_id)
    except ChatHistoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "messages": [chat_message_to_dict(message) for message in messages],
    }


@app.get("/memory/obsidian/status", dependencies=[Depends(require_sensitive_access)])
async def memory_obsidian_status() -> dict[str, object]:
    return obsidian_status()


@app.post("/memory/obsidian/sync", dependencies=[Depends(require_sensitive_access)])
async def memory_obsidian_sync() -> dict[str, object]:
    try:
        loaded_memories = list_memories(limit=200)
        return sync_memories_to_obsidian(loaded_memories)
    except (MemoryStoreError, ObsidianMemoryError) as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/memory/obsidian/hydrate", dependencies=[Depends(require_sensitive_access)])
async def memory_obsidian_hydrate() -> dict[str, object]:
    try:
        return hydrate_obsidian_vault()
    except ObsidianMemoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/memory/obsidian/organize", dependencies=[Depends(require_sensitive_access)])
async def memory_obsidian_organize() -> dict[str, object]:
    try:
        return organize_obsidian_vault()
    except ObsidianMemoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/memory/obsidian/import", dependencies=[Depends(require_sensitive_access)])
async def memory_obsidian_import(request: ObsidianImportRequest) -> dict[str, object]:
    try:
        return import_obsidian_notes_to_memories(
            limit=request.limit,
            rebuild_index=request.rebuild_embeddings,
        )
    except ObsidianMemoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/memory/obsidian/seed", dependencies=[Depends(require_sensitive_access)])
async def memory_obsidian_seed(request: ObsidianSeedRequest) -> dict[str, object]:
    try:
        return seed_obsidian_memory_vault(
            import_to_sqlite=request.import_to_sqlite,
            limit=request.limit,
            rebuild_index=request.rebuild_embeddings,
        )
    except ObsidianMemoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/memory/obsidian/open", dependencies=[Depends(require_sensitive_access)])
async def memory_obsidian_open() -> dict[str, object]:
    try:
        return open_obsidian_vault()
    except ObsidianMemoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/memory/knowledge/status", dependencies=[Depends(require_sensitive_access)])
async def memory_knowledge_status(
    source_dir: str = Query(default="docs", min_length=1, max_length=260),
    pattern: str = Query(default="*.pdf", min_length=1, max_length=80),
) -> dict[str, object]:
    try:
        return knowledge_ingestion_status(source_dir=source_dir, pattern=pattern)
    except KnowledgeIngestionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/memory/knowledge/import", dependencies=[Depends(require_sensitive_access)])
async def memory_knowledge_import(request: KnowledgeImportRequest) -> dict[str, object]:
    try:
        return import_machine_learning_knowledge(
            source_dir=request.source_dir,
            pattern=request.pattern,
            limit=request.limit,
            max_pages=request.max_pages,
            import_to_sqlite=request.import_to_sqlite,
            write_obsidian=request.write_obsidian,
            rebuild_embeddings=request.rebuild_embeddings,
            replace_existing=request.replace_existing,
        )
    except (KnowledgeIngestionError, ObsidianMemoryError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/memories", dependencies=[Depends(require_sensitive_access)])
async def create_memory(request: MemoryCreateRequest) -> dict[str, object]:
    try:
        memory = add_memory(request.content, request.category, source="manual")
        mirror_memory_to_obsidian(memory)
    except MemoryStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ObsidianMemoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "saved": True,
        "memory": memory_to_dict(memory),
    }


@app.delete("/memories/{memory_id}", dependencies=[Depends(require_sensitive_access)])
async def remove_memory(memory_id: int) -> dict[str, object]:
    try:
        deleted = delete_memory(memory_id)
    except MemoryStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if not deleted:
        raise HTTPException(status_code=404, detail="Memoire introuvable.")

    return {
        "deleted": True,
        "id": memory_id,
    }


@app.get("/board/status")
async def board_status() -> dict[str, object]:
    from app.board.boardroom import board_enabled
    from app.llm.brain import resolve_provider

    return {
        "enabled": board_enabled(),
        "mode": settings.eva_board_enabled,
        "brain_provider": resolve_provider(),
        "officers": ["CEO", "CTO", "CFO"],
    }


@app.get("/operating-rules", dependencies=[Depends(require_sensitive_access)])
async def operating_rules() -> dict[str, object]:
    try:
        rules = list_operating_rules()
    except OperatingRulesError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "loaded": True,
        "rules": [rule_to_dict(rule) for rule in rules],
    }


@app.post("/operating-rules", dependencies=[Depends(require_sensitive_access)])
async def create_operating_rule(request: OperatingRuleCreateRequest) -> dict[str, object]:
    try:
        rule = add_operating_rule(request.text)
    except OperatingRulesError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "saved": True,
        "rule": rule_to_dict(rule),
    }


@app.delete("/operating-rules/{rule_id}", dependencies=[Depends(require_sensitive_access)])
async def delete_operating_rule(rule_id: str) -> dict[str, object]:
    try:
        deleted = remove_operating_rule(rule_id)
    except OperatingRulesError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if not deleted:
        raise HTTPException(status_code=404, detail="Regle introuvable.")

    return {
        "deleted": True,
        "id": rule_id,
    }


@app.get("/actions", dependencies=[Depends(require_sensitive_access)])
async def actions(status: str | None = Query(default=None)) -> dict[str, object]:
    try:
        loaded_actions = list_actions(status=status)
    except ActionStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "actions": [action_to_dict(action) for action in loaded_actions],
    }


@app.get("/actions/{action_id}", dependencies=[Depends(require_sensitive_access)])
async def action_detail(action_id: int) -> dict[str, object]:
    try:
        action = get_action(action_id)
    except ActionStoreError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "action": action_to_dict(action),
    }


@app.post("/actions", dependencies=[Depends(require_sensitive_access)])
async def action_create(request: ActionCreateRequest) -> dict[str, object]:
    try:
        action = create_action(
            action_type=request.action_type,
            title=request.title,
            description=request.description,
            payload=request.payload,
        )
        allowed, _reason = can_auto_execute(request.action_type, request.payload)
        if allowed:
            return execute_action(action.id, require_approval=False)
    except ActionStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ActionExecutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "action": action_to_dict(action),
    }


@app.post("/actions/command", dependencies=[Depends(require_sensitive_access)])
async def action_command_create(request: CommandActionRequest) -> dict[str, object]:
    payload: dict[str, object] = {"command": request.command}
    if request.cwd:
        payload["cwd"] = request.cwd

    try:
        action = create_action(
            action_type="command",
            title=request.title,
            description="Commande locale creee depuis l'API.",
            payload=payload,
        )
        allowed, _reason = can_auto_execute("command", payload)
        if allowed:
            return execute_action(action.id, require_approval=False)
    except ActionStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ActionExecutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "action": action_to_dict(action),
    }


@app.post("/actions/codex-prompt", dependencies=[Depends(require_sensitive_access)])
async def action_codex_prompt_create(request: CodexPromptActionRequest) -> dict[str, object]:
    try:
        action = create_action(
            action_type="codex_prompt",
            title=request.title,
            description="Prompt Cursor/Codex local, sans appel OpenAI par Eva.",
            payload={"prompt": request.prompt, "project": request.project},
        )
        return execute_action(action.id, require_approval=False)
    except ActionStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ActionExecutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/actions/{action_id}/approve", dependencies=[Depends(require_sensitive_access)])
async def action_approve(action_id: int) -> dict[str, object]:
    try:
        update_action_status(action_id, "approved")
        return execute_action(action_id)
    except ActionStoreError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ActionExecutionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/actions/{action_id}/reject", dependencies=[Depends(require_sensitive_access)])
async def action_reject(action_id: int) -> dict[str, object]:
    try:
        action = update_action_status(action_id, "rejected", "Action rejetee par Victor.")
    except ActionStoreError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "action": action_to_dict(action),
    }


@app.delete("/actions/{action_id}", dependencies=[Depends(require_sensitive_access)])
async def action_delete(action_id: int) -> dict[str, object]:
    try:
        deleted = delete_action(action_id)
    except ActionStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if not deleted:
        raise HTTPException(status_code=404, detail="Action introuvable.")

    return {
        "deleted": True,
        "id": action_id,
    }


@app.get("/files/roots", dependencies=[Depends(require_sensitive_access)])
async def file_roots() -> dict[str, object]:
    try:
        roots = roots_to_dicts()
    except LocalFileError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "roots": roots,
    }


@app.get("/files/list", dependencies=[Depends(require_sensitive_access)])
async def files_list(
    root: str = Query(..., min_length=1),
    path: str = Query(".", min_length=1),
) -> dict[str, object]:
    try:
        return list_directory(root, path)
    except LocalFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/files/search", dependencies=[Depends(require_sensitive_access)])
async def files_search(
    q: str = Query(..., min_length=1),
    root: str | None = Query(default=None),
) -> dict[str, object]:
    try:
        results = search_files(q, root_name=root)
    except LocalFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "results": results,
    }


@app.post("/files/read", dependencies=[Depends(require_sensitive_access)])
async def files_read(request: FileReadRequest) -> dict[str, object]:
    try:
        return read_text_file(request.root, request.path)
    except LocalFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/files/summarize", dependencies=[Depends(require_sensitive_access)])
async def files_summarize(request: FileSummaryRequest) -> dict[str, object]:
    try:
        file_payload = read_text_file(request.root, request.path)
        content = str(file_payload["content"])
        prompt = f"""
{request.instruction}

Fichier: {file_payload['root']}/{file_payload['path']}

Contenu:
{content}
""".strip()
        summary = await ask_ollama([{"role": "user", "content": prompt}])
    except LocalFileError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OllamaClientError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "file": {
            "root": file_payload["root"],
            "path": file_payload["path"],
            "size": file_payload["size"],
            "truncated": file_payload["truncated"],
        },
        "summary": summary,
    }


@app.post("/web/search")
async def web_search(request: WebSearchRequest) -> dict[str, object]:
    try:
        results = await search_web(request.query, limit=request.limit)
    except WebSearchError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "query": request.query,
        "results": [
            {
                "title": result.title,
                "url": result.url,
                "snippet": result.snippet,
            }
            for result in results
        ],
        "context": format_web_results(request.query, results),
    }


@app.post("/browser/open-tabs", dependencies=[Depends(require_sensitive_access)])
async def browser_open_tabs(request: BrowserOpenTabsRequest) -> dict[str, object]:
    opened: list[str] = []
    rejected: list[str] = []

    for url in request.urls:
        clean_url = url.strip()
        if not clean_url.startswith(("http://", "https://")):
            rejected.append(clean_url)
            continue

        open_url(clean_url)
        opened.append(clean_url)

    return {
        "opened": opened,
        "rejected": rejected,
    }


@app.post("/browser/assist", dependencies=[Depends(require_sensitive_access)])
async def browser_assist(request: BrowserAssistRequest) -> dict[str, object]:
    try:
        detected = detect_browser_assist(request.message)
        response = open_assisted_browser_from_message(request.message)
    except BrowserAssistError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "opened": bool(response),
        "response": response,
        "detected": detected,
    }


@app.post("/stitch/design", dependencies=[Depends(require_sensitive_access)])
async def stitch_design(request: StitchDesignRequest) -> dict[str, object]:
    try:
        package = prepare_stitch_design(
            request=request.request,
            project_name=request.project_name,
            design_direction=request.design_direction,
            open_in_browser=request.open_in_browser,
        )
    except StitchDesignError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "detected": wants_stitch_design(request.request),
        "prompt": package.prompt,
        "opened_url": package.opened_url,
        "copied_to_clipboard": package.copied_to_clipboard,
        "response": format_stitch_design_response(package),
    }


@app.post("/stitch/prompt")
async def stitch_prompt(request: StitchDesignRequest) -> dict[str, object]:
    return {
        "detected": wants_stitch_design(request.request),
        "prompt": build_stitch_prompt(
            request=request.request,
            project_name=request.project_name,
            design_direction=request.design_direction,
        ),
    }


@app.post("/spotify/open", dependencies=[Depends(require_sensitive_access)])
async def spotify_open(request: SpotifyOpenRequest) -> dict[str, object]:
    try:
        detected = detect_spotify_request(request.message)
        response = open_spotify_from_message(request.message)
    except SpotifyAssistError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "opened": bool(response),
        "response": response,
        "detected": detected,
    }


@app.post("/beeper/open", dependencies=[Depends(require_sensitive_access)])
async def beeper_open() -> dict[str, object]:
    try:
        return open_beeper()
    except BeeperAssistantError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/beeper/debrief", dependencies=[Depends(require_sensitive_access)])
async def beeper_debrief(request: BeeperRequest) -> dict[str, object]:
    try:
        response = await build_beeper_chat_response(request.message)
    except BeeperAssistantError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "response": response,
        "reply_requested": wants_beeper_reply(request.message),
    }


@app.get("/desktop/status", dependencies=[Depends(require_sensitive_access)])
async def desktop_automation_status() -> dict[str, object]:
    return desktop_status()


@app.post("/desktop/click", dependencies=[Depends(require_sensitive_access)])
async def desktop_automation_click(request: DesktopClickRequest) -> dict[str, object]:
    try:
        result = click_pixel(request.x, request.y)
    except DesktopAutomationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "executed": result.executed,
        "message": result.message,
    }


@app.post("/desktop/click-ratio", dependencies=[Depends(require_sensitive_access)])
async def desktop_automation_click_ratio(request: DesktopClickRatioRequest) -> dict[str, object]:
    try:
        result = click_ratio(request.x_ratio, request.y_ratio)
    except DesktopAutomationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "executed": result.executed,
        "message": result.message,
    }


@app.post("/desktop/key", dependencies=[Depends(require_sensitive_access)])
async def desktop_automation_key(request: DesktopKeyRequest) -> dict[str, object]:
    try:
        result = press_key(request.key, presses=request.presses)
    except DesktopAutomationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "executed": result.executed,
        "message": result.message,
    }


@app.get("/screen/status", dependencies=[Depends(require_sensitive_access)])
async def screen_reader_status() -> dict[str, object]:
    return screen_status()


@app.get("/screen/latest", dependencies=[Depends(require_sensitive_access)])
async def screen_reader_latest() -> dict[str, object]:
    return {
        "latest": latest_screen_analysis(),
        "status": screen_status(),
    }


@app.post("/screen/watch/run-once", dependencies=[Depends(require_sensitive_access)])
async def screen_watch_run_once() -> dict[str, object]:
    try:
        return await run_screen_watch_once()
    except ScreenReaderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/screen/capture", dependencies=[Depends(require_sensitive_access)])
async def screen_reader_capture() -> dict[str, object]:
    try:
        return capture_screen()
    except ScreenReaderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/screen/analyze", dependencies=[Depends(require_sensitive_access)])
async def screen_reader_analyze(request: ScreenAnalyzeRequest) -> dict[str, object]:
    try:
        return await analyze_screen(
            instruction=request.instruction,
            auto_fix=request.auto_fix,
        )
    except ScreenReaderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/screen/act", dependencies=[Depends(require_sensitive_access)])
async def screen_visual_action(request: VisualActionRequest) -> dict[str, object]:
    try:
        return await analyze_visual_action(request.instruction, execute=request.execute)
    except VisualActionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/screen/navigate", dependencies=[Depends(require_sensitive_access)])
async def screen_navigate(request: ScreenNavigationRequest) -> dict[str, object]:
    try:
        result = await navigate_screen(request.instruction, max_steps=request.max_steps)
    except ScreenNavigationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        **result,
        "summary": format_screen_navigation_response(result),
    }


@app.post("/screen/training", dependencies=[Depends(require_sensitive_access)])
async def screen_training(request: ScreenTrainingRequest) -> dict[str, object]:
    try:
        result = await run_training_autopilot(
            request.instruction,
            max_rounds=request.max_rounds,
        )
    except ScreenTrainingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        **result,
        "summary": format_training_autopilot_response(result),
    }


@app.get("/browser-extension/status")
async def browser_extension_status_route() -> dict[str, object]:
    return browser_extension_status()


@app.post("/browser-extension/snapshot")
async def browser_extension_snapshot(request: BrowserExtensionSnapshotRequest) -> dict[str, object]:
    return await record_snapshot(request.dict())


@app.get("/browser-extension/next-action")
async def browser_extension_next_action(tab_id: str = Query(default="", max_length=240)) -> dict[str, object]:
    return await next_action(tab_id)


@app.post("/browser-extension/action-result")
async def browser_extension_action_result(request: BrowserExtensionActionResultRequest) -> dict[str, object]:
    try:
        return await record_action_result(request.dict())
    except BrowserExtensionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/browser-extension/training", dependencies=[Depends(require_sensitive_access)])
async def browser_extension_training(request: BrowserExtensionTrainingRequest) -> dict[str, object]:
    try:
        result = await run_browser_training(
            request.instruction,
            max_rounds=request.max_rounds,
        )
    except BrowserExtensionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        **result,
        "summary": format_browser_training_response(result),
    }


@app.post("/terminal/error/analyze", dependencies=[Depends(require_sensitive_access)])
async def terminal_error_analyze(request: TerminalErrorAnalyzeRequest) -> dict[str, object]:
    diagnosis = analyze_terminal_error(request.error)
    launched = None
    if request.auto_fix and diagnosis.fix and diagnosis.fix.safe_to_launch:
        try:
            launched = launch_terminal_fix(diagnosis.fix.key)
        except TerminalDoctorError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "diagnosis": diagnosis_to_dict(diagnosis),
        "launched": launched,
    }


@app.post("/terminal/error/fix", dependencies=[Depends(require_sensitive_access)])
async def terminal_error_fix(request: TerminalFixRequest) -> dict[str, object]:
    try:
        return launch_terminal_fix(request.fix_key)
    except TerminalDoctorError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/gmail/messages", dependencies=[Depends(require_sensitive_access)])
async def gmail_messages(
    q: str = Query(default="in:inbox newer_than:14d", min_length=1, max_length=500),
    max_results: int = Query(default=10, ge=1, le=25),
) -> dict[str, object]:
    try:
        messages = list_gmail_messages(query=q, max_results=max_results)
    except GmailIntegrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "query": q,
        "messages": [message_to_dict(message) for message in messages],
    }


@app.get("/gmail/messages/{message_id}", dependencies=[Depends(require_sensitive_access)])
async def gmail_message_detail(message_id: str) -> dict[str, object]:
    try:
        message = get_gmail_message(message_id)
    except GmailIntegrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "message": message_to_dict(message, include_body=True),
    }


@app.get("/inbox/smart", dependencies=[Depends(require_sensitive_access)])
async def smart_inbox() -> dict[str, object]:
    return collect_inbox_signals()


@app.post("/gmail/reply-draft", dependencies=[Depends(require_sensitive_access)])
async def gmail_reply_draft(request: GmailReplyDraftRequest) -> dict[str, object]:
    try:
        message = get_gmail_message(request.message_id)
        examples = find_sent_examples(message.sender_email)
        prompt = f"""
Tu dois rediger un brouillon de reponse email pour Victor.
Ne dis jamais que le mail a ete envoye.
La reponse sera creee dans Gmail comme brouillon reel si possible, mais jamais envoyee automatiquement.
Tu reponds comme Victor, jamais comme l'expediteur.
Utilise uniquement le contenu du mail recu. N'invente pas de donnees absentes.

Instruction de Victor:
{request.instruction}

Mail recu:
{format_email_for_prompt(message)}

Exemples de mails deja envoyes par Victor:
{format_sent_examples_for_prompt(examples)}

Format obligatoire:
Objet: ...
Corps:
...
""".strip()
        draft = await ask_ollama([{"role": "user", "content": prompt}])
        subject, body = parse_reply_draft(draft, message.subject)
        gmail_draft = None
        if request.create_in_gmail:
            gmail_draft = create_gmail_reply_draft(
                message,
                body=body,
                subject=subject,
                open_in_browser=request.open_in_browser,
            )
    except GmailIntegrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OllamaClientError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "sent": False,
        "created_in_gmail": bool(gmail_draft),
        "requires_confirmation_before_send": True,
        "source_message": message_to_dict(message),
        "sent_examples_used": len(examples),
        "subject": subject,
        "body": body,
        "draft": draft,
        "gmail_draft": gmail_draft,
    }


@app.post("/gmail/auto-reply/run", dependencies=[Depends(require_sensitive_access)])
async def gmail_auto_reply_run(request: GmailAutoReplyRunRequest) -> dict[str, object]:
    try:
        return await run_gmail_auto_reply_once(
            max_results=request.max_results,
            dry_run=request.dry_run,
        )
    except GmailIntegrationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except GmailAutoReplyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/linkedin/post-draft", dependencies=[Depends(require_sensitive_access)])
async def linkedin_post_draft(request: LinkedInPostDraftRequest) -> dict[str, object]:
    try:
        draft = await draft_linkedin_post(
            topic=request.topic,
            angle=request.angle,
            audience=request.audience,
            format_name=request.format_name,
        )
    except LinkedInAssistantError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "published": False,
        "requires_confirmation_before_publish": True,
        "draft": draft,
    }


@app.post("/linkedin/comment-draft", dependencies=[Depends(require_sensitive_access)])
async def linkedin_comment_draft(request: LinkedInCommentDraftRequest) -> dict[str, object]:
    try:
        draft = await draft_linkedin_comment(
            post_context=request.post_context,
            intent=request.intent,
        )
    except LinkedInAssistantError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "published": False,
        "requires_confirmation_before_publish": True,
        "draft": draft,
    }


@app.post("/brief/morning", dependencies=[Depends(require_sensitive_access)])
async def morning_brief() -> dict[str, object]:
    try:
        brief = await generate_morning_brief()
    except RssBriefError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (BriefStoreError, OllamaClientError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "brief": brief_to_dict(brief),
    }


@app.post("/brief/smart", dependencies=[Depends(require_sensitive_access)])
async def smart_brief() -> dict[str, object]:
    try:
        payload = await generate_smart_brief_payload()
    except SmartBriefError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (BriefStoreError, OllamaClientError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "brief": payload["brief_dict"],
        "ranked_items": payload["ranked_items"],
        "inbox": payload["inbox"],
        "stats": payload["stats"],
    }


@app.post("/brief/daily-launch", dependencies=[Depends(require_sensitive_access)])
async def daily_launch_brief(request: DailyLaunchRequest) -> dict[str, object]:
    try:
        return await get_daily_launch_brief(force=request.force)
    except DailyLaunchError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except BriefStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/brief/latest", dependencies=[Depends(require_sensitive_access)])
async def latest_brief() -> dict[str, object]:
    try:
        brief = get_latest_brief()
    except BriefStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return {
        "brief": brief_to_dict(brief) if brief else None,
    }


@app.get("/projects", dependencies=[Depends(require_sensitive_access)])
async def projects() -> dict[str, object]:
    try:
        return {"projects": load_projects()}
    except ProjectStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/project-factory/plan", dependencies=[Depends(require_sensitive_access)])
async def project_factory_plan(request: ProjectFactoryPlanRequest) -> dict[str, object]:
    try:
        plan = build_project_plan(
            idea=request.idea,
            project_name=request.project_name or None,
        )
    except ProjectFactoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "plan": plan,
        "executed": False,
        "requires_confirmation": True,
    }


@app.post("/project-factory/actions", dependencies=[Depends(require_sensitive_access)])
async def project_factory_actions(request: ProjectFactoryPlanRequest) -> dict[str, object]:
    try:
        bundle = create_project_factory_actions(
            idea=request.idea,
            project_name=request.project_name or None,
        )
        plan = bundle["plan"]
        actions = bundle["actions"]
        auto_status = project_factory_auto_status()
        auto_results = (
            auto_execute_project_factory_actions(actions)
            if auto_status["auto_execute"]
            else []
        )
    except (ProjectFactoryError, ActionStoreError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "plan": plan,
        "actions": [action_to_dict(action) for action in actions],
        "auto": auto_status,
        "auto_results": auto_results,
        "executed": bool(auto_results),
        "requires_confirmation": not bool(auto_results),
    }


@app.post("/project-factory/local-v1", dependencies=[Depends(require_sensitive_access)])
async def project_factory_local_v1(request: ProjectFactoryPlanRequest) -> dict[str, object]:
    try:
        plan = build_project_plan(
            idea=request.idea,
            project_name=request.project_name or None,
        )
        result = generate_local_v1(plan, force=False)
    except (ProjectFactoryError, LocalProjectCoderError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "plan": plan,
        "local_v1": result,
        "executed": True,
    }


@app.get("/project-factory/agent-events", dependencies=[Depends(require_sensitive_access)])
async def project_factory_agent_events(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, object]:
    return {
        "events": list_project_factory_agent_events(limit=limit),
    }


@app.get("/projects/{project_name}/tree", dependencies=[Depends(require_sensitive_access)])
async def project_tree_route(project_name: str) -> dict[str, object]:
    try:
        return project_tree(project_name)
    except ProjectStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/projects/{project_name}/files/read", dependencies=[Depends(require_sensitive_access)])
async def project_file_read(project_name: str, request: ProjectFileReadRequest) -> dict[str, object]:
    try:
        return read_project_file(project_name, request.path)
    except ProjectStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/projects/{project_name}/cursor-prompt", dependencies=[Depends(require_sensitive_access)])
async def project_cursor_prompt(project_name: str, request: CursorPromptRequest) -> dict[str, object]:
    try:
        prompt = build_cursor_prompt(project_name, request.task)
    except ProjectStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "prompt": prompt,
    }


@app.post("/projects/{project_name}/branch-plan", dependencies=[Depends(require_sensitive_access)])
async def project_branch_plan(project_name: str, request: BranchPlanRequest) -> dict[str, object]:
    try:
        return build_branch_plan(project_name, request.branch_name)
    except ProjectStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/projects/{project_name}/terminal-error", dependencies=[Depends(require_sensitive_access)])
async def project_terminal_error(project_name: str, request: TerminalErrorRequest) -> dict[str, object]:
    try:
        tree = project_tree(project_name, limit=80)
        file_list = "\n".join(f"- {item['path']}" for item in tree["items"][:80])
        prompt = f"""
Analyse cette erreur terminal pour le projet {project_name}.

Structure partielle du projet:
{file_list}

Erreur:
{request.error}

Donne:
1. cause probable;
2. fichiers a inspecter;
3. plan de correction;
4. commandes de verification a lancer manuellement.
""".strip()
        analysis = await ask_ollama([{"role": "user", "content": prompt}])
    except ProjectStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OllamaClientError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "analysis": analysis,
    }


@app.get("/projects/{project_name}/tasks", dependencies=[Depends(require_sensitive_access)])
async def project_tasks(project_name: str) -> dict[str, object]:
    try:
        get_project = load_projects()
        if not any(project["name"].lower() == project_name.lower() for project in get_project):
            raise ProjectStoreError(f"Projet introuvable: {project_name}")
        tasks = list_tasks(project_name)
    except (ProjectStoreError, TaskStoreError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "tasks": [task_to_dict(task) for task in tasks],
    }


@app.post("/projects/{project_name}/tasks", dependencies=[Depends(require_sensitive_access)])
async def project_task_create(
    project_name: str,
    request: ProjectTaskCreateRequest,
) -> dict[str, object]:
    try:
        if not any(project["name"].lower() == project_name.lower() for project in load_projects()):
            raise ProjectStoreError(f"Projet introuvable: {project_name}")
        task = create_task(
            project=project_name,
            title=request.title,
            description=request.description,
            priority=request.priority,
        )
    except (ProjectStoreError, TaskStoreError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "task": task_to_dict(task),
    }


@app.delete("/projects/{project_name}/tasks/{task_id}", dependencies=[Depends(require_sensitive_access)])
async def project_task_delete(project_name: str, task_id: int) -> dict[str, object]:
    try:
        deleted = delete_task(task_id, project=project_name)
    except TaskStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if not deleted:
        raise HTTPException(status_code=404, detail="Tache introuvable.")

    return {
        "deleted": True,
        "id": task_id,
    }


@app.post("/projects/{project_name}/readme-draft", dependencies=[Depends(require_sensitive_access)])
async def project_readme_draft(project_name: str, request: ProjectDraftRequest) -> dict[str, object]:
    try:
        tree = project_tree(project_name, limit=160)
        project = tree["project"]
        file_list = "\n".join(f"- {item['path']}" for item in tree["items"][:160])
        prompt = f"""
Prepare un brouillon de README pour ce projet.

Projet: {project['name']}
Description connue: {project.get('description', '')}
Instruction supplementaire: {request.instruction}

Structure:
{file_list}

Ne pretends pas avoir ecrit le fichier. Donne seulement un brouillon Markdown.
""".strip()
        draft = await ask_ollama([{"role": "user", "content": prompt}])
    except ProjectStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OllamaClientError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "draft": draft,
    }


@app.post("/projects/{project_name}/pr-plan", dependencies=[Depends(require_sensitive_access)])
async def project_pr_plan(project_name: str, request: ProjectDraftRequest) -> dict[str, object]:
    try:
        tree = project_tree(project_name, limit=120)
        project = tree["project"]
        file_list = "\n".join(f"- {item['path']}" for item in tree["items"][:120])
        prompt = f"""
Prepare une proposition de PR pour ce projet, sans inventer de changements deja faits.

Projet: {project['name']}
Demande ou contexte: {request.instruction}

Structure partielle:
{file_list}

Donne:
1. titre de PR;
2. description;
3. checklist de verification;
4. risques;
5. fichiers probables a modifier.
""".strip()
        plan = await ask_ollama([{"role": "user", "content": prompt}])
    except ProjectStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OllamaClientError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return {
        "plan": plan,
    }


@app.get("/proactive/pending")
async def proactive_pending(limit: int = Query(default=10, ge=1, le=50)) -> dict[str, object]:
    try:
        messages = get_pending_proactive(limit=limit)
    except ProactiveStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"messages": messages, "count": len(messages)}


@app.post("/proactive/read")
async def proactive_read(request: ProactiveReadRequest) -> dict[str, object]:
    try:
        updated = mark_proactive_read(request.ids)
    except ProactiveStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"marked_read": updated}


@app.post("/proactive/push", dependencies=[Depends(require_sensitive_access)])
async def proactive_push(request: ProactivePushRequest) -> dict[str, object]:
    try:
        msg = push_proactive(request.source, request.content, request.kind)
    except ProactiveStoreError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"queued": True, "message": msg}


@app.get("/proactive/status", dependencies=[Depends(require_sensitive_access)])
async def proactive_status_route() -> dict[str, object]:
    return proactive_store_status()


@app.post("/chat", response_model=ChatResponse)
async def chat(chat_request: ChatRequest, http_request: Request) -> ChatResponse:
    if not chat_request.messages:
        raise HTTPException(status_code=400, detail="Le message est vide.")

    safe_messages = [
        {"role": message.role, "content": message.content.strip()}
        for message in chat_request.messages
        if message.content.strip()
    ]

    if not safe_messages or safe_messages[-1]["role"] != "user":
        raise HTTPException(
            status_code=400,
            detail="La conversation doit se terminer par un message utilisateur.",
        )

    trusted_actions = is_request_trusted(http_request)
    try:
        result = await process_chat_messages(
            safe_messages,
            mode=chat_request.mode,
            trusted_actions=trusted_actions,
        )
    except ChatServiceError as exc:
        result = {
            "message": {
                "role": "assistant",
                "content": build_exception_recovery_response(
                    str(safe_messages[-1]["content"]),
                    str(exc),
                ),
            },
            "saved_memory": None,
            "pending_action": None,
        }
    except Exception as exc:  # noqa: BLE001
        # Une erreur imprevue ne doit jamais devenir un "Failed to fetch" cote navigateur
        # (un 500 brut n'a pas les en-tetes CORS). On renvoie une vraie reponse lisible.
        logging.getLogger("eva.chat").exception("Erreur imprevue dans /chat")
        result = {
            "message": {
                "role": "assistant",
                "content": build_exception_recovery_response(
                    str(safe_messages[-1]["content"]),
                    f"{type(exc).__name__}: {exc}",
                ),
            },
            "saved_memory": None,
            "pending_action": None,
        }

    result["message"]["content"] = sanitize_assistant_output(
        str(result["message"]["content"]),
        user_message=str(safe_messages[-1]["content"]),
        channel="web",
    )

    try:
        session = append_chat_exchange(
            chat_request.session_id.strip() or None,
            str(safe_messages[-1]["content"]),
            str(result["message"]["content"]),
            channel="web",
        )
    except ChatHistoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    try:
        record_operator_tick(
            str(safe_messages[-1]["content"]),
            str(result["message"]["content"]),
            channel="web",
            trusted_actions=trusted_actions,
            conversation_context=safe_messages[:-1],
        )
    except OperatorJournalError:
        pass

    return ChatResponse(
        message=Message(**result["message"]),
        saved_memory=result.get("saved_memory"),
        pending_action=result.get("pending_action"),
        session_id=session.id,
    )


@app.post("/understand", dependencies=[Depends(require_sensitive_access)])
async def understand(request: UnderstandRequest, http_request: Request) -> dict[str, object]:
    safe_context = [
        {"role": message.role, "content": message.content.strip()}
        for message in request.context
        if message.content.strip()
    ]
    trusted_actions = is_request_trusted(http_request)
    frame = build_understanding_frame(
        request.message.strip(),
        conversation_context=safe_context,
        trusted_actions=trusted_actions,
    )
    cognitive_context = build_cognitive_context(
        request.message.strip(),
        conversation_context=safe_context,
        frame=frame,
    )
    frame = attach_cognitive_context(frame, cognitive_context)
    frame = await refine_understanding_with_ollama(
        request.message.strip(),
        conversation_context=safe_context,
        base_frame=frame,
        trusted_actions=trusted_actions,
    )
    return understanding_to_dict(frame)


@app.get("/self-improve/status", dependencies=[Depends(require_sensitive_access)])
async def self_improve_status() -> dict[str, object]:
    return {
        "enabled": settings.eva_self_improve_enabled,
        "project_name": settings.eva_self_improve_project_name,
        "auto_cursor_agent": settings.eva_self_improve_auto_cursor_agent,
        "allow_code_writes": settings.eva_self_improve_allow_code_writes,
        "detects_examples": [
            "Eva, dorenavant...",
            "A partir de maintenant...",
            "Je veux que Eva...",
            "Corrige ton comportement...",
        ],
    }


@app.post("/self-improve", dependencies=[Depends(require_sensitive_access)])
async def self_improve(request: SelfImproveRequest, http_request: Request) -> dict[str, object]:
    trusted_actions = is_request_trusted(http_request)
    message = request.message.strip()
    try:
        result = execute_self_improvement_loop(
            message,
            source=request.source.strip() or "api",
            trusted_actions=trusted_actions,
            auto_launch_agent=request.auto_launch_agent,
        )
    except SelfImproveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        **result,
        "detected": detect_self_improvement_request(message),
        "response": format_self_improvement_response(result),
    }


@app.post("/self-improve/plan", dependencies=[Depends(require_sensitive_access)])
async def self_improve_plan(request: SelfImproveRequest) -> dict[str, object]:
    plan = build_self_improvement_plan(
        request.message.strip(),
        source=request.source.strip() or "api",
        auto_launch_agent=request.auto_launch_agent,
    )
    return {
        "detected": detect_self_improvement_request(request.message),
        "plan": self_improvement_plan_to_dict(plan),
    }


@app.get("/self-improve/log", dependencies=[Depends(require_sensitive_access)])
async def self_improve_log(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, object]:
    return {
        "events": list_self_improvement_events(limit=limit),
    }


@app.get("/self-improve/code-runs", dependencies=[Depends(require_sensitive_access)])
async def self_improve_code_runs(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, object]:
    return {
        "events": list_self_code_runs(limit=limit),
    }
