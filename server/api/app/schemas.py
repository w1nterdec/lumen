from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    nickname: str | None = Field(default=None, max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: str
    email: str
    nickname: str | None
    membership_level: str
    created_at: str

    model_config = {"from_attributes": True}


# --- Phase 1: conversations / messages ---


class ConversationCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class MessageResponse(BaseModel):
    id: str
    role: str
    content: str
    model: str | None
    created_at: str

    model_config = {"from_attributes": True}


class ConversationResponse(BaseModel):
    id: str
    title: str | None
    summary: str | None
    created_at: str
    updated_at: str
    message_count: int = 0

    model_config = {"from_attributes": True}


class ConversationDetailResponse(ConversationResponse):
    messages: list[MessageResponse] = []


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=20000)


# --- Phase 1: usage ---


class UsageRowResponse(BaseModel):
    date: str
    model: str
    kind: str
    calls: int
    tokens_in: int
    tokens_out: int


class UsageResponse(BaseModel):
    total_calls: int
    total_tokens_in: int
    total_tokens_out: int
    by_model: list[UsageRowResponse]
    rows: list[UsageRowResponse]


# --- Phase 1: email-code login ---


class EmailCodeRequest(BaseModel):
    email: EmailStr


class EmailCodeVerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=10)


# --- Phase 2: tasks / approvals / connectors ---


class CreateTaskRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=5000)
    conversation_id: str | None = None
    title: str | None = Field(default=None, max_length=300)


class TaskStepResponse(BaseModel):
    id: str
    seq: int
    kind: str
    status: str
    action: str | None = None
    target: str | None = None
    summary: str | None = None
    output: dict | None = None
    error: str | None = None
    undone: bool = False


class TaskResponse(BaseModel):
    id: str
    title: str
    status: str
    conversation_id: str | None = None
    created_at: str
    updated_at: str


class TaskDetailResponse(TaskResponse):
    steps: list[TaskStepResponse] = []


class ApprovalCardResponse(BaseModel):
    id: str
    task_id: str | None
    step_id: str | None
    action: str
    target: str
    risk_level: str
    params: dict = {}
    diff: dict | None = None
    revocable: bool
    revoke_window_hours: int
    rejection_effect: str | None
    requires_second_confirm: bool
    decision: str
    scope: str | None = None
    expires_at: str | None = None
    created_at: str


class DecideApprovalRequest(BaseModel):
    scope: str = Field(default="once", pattern="^(once|always)$")
    second_confirm: bool = False
    remember_reject: bool = False


class ConnectorStatusResponse(BaseModel):
    type: str
    provider: str | None
    status: str
    scopes: list[str] = []
    expires_at: str | None = None
    note: str | None = None


class ConnectRequest(BaseModel):
    provider: str | None = None
    config: dict = {}


class FileResponse(BaseModel):
    id: str
    name: str
    size_bytes: int
    storage_path: str
    source: str | None = None
    deleted_at: str | None = None
    created_at: str


class CreateFileRequest(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    content: str = ""
    source: str = "upload"


class TodoCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    due_at: str | None = None


class TodoResponse(BaseModel):
    id: str
    title: str
    done: bool
    due_at: str | None = None
    created_at: str


class CalendarEventCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    start_at: str
    end_at: str
    description: str | None = None


class CalendarEventResponse(BaseModel):
    id: str
    title: str
    start_at: str
    end_at: str
    description: str | None = None
    created_at: str


# --- Phase 3: mail (draft only), browser, memories, schedules ---


class MailMessageResponse(BaseModel):
    uid: str
    subject: str
    from_: str = ""
    date: str = ""
    snippet: str = ""
    body: str = ""


class EmailDraftCreateRequest(BaseModel):
    to: list[EmailStr] = Field(min_length=1)
    subject: str = Field(default="", max_length=500)
    body: str = Field(default="", max_length=100000)


class EmailDraftResponse(BaseModel):
    id: str
    to: list[str]
    subject: str
    body: str
    status: str
    created_at: str


class BrowserFetchRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class BrowserFetchResponse(BaseModel):
    url: str
    title: str
    text: str
    truncated: bool


class MemoryCreateRequest(BaseModel):
    content: str = Field(min_length=1, max_length=5000)
    kind: str = Field(default="fact", pattern="^(preference|fact)$")
    source: str | None = Field(default=None, max_length=100)


class MemoryUpdateRequest(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=5000)
    kind: str | None = Field(default=None, pattern="^(preference|fact)$")


class MemoryResponse(BaseModel):
    id: str
    content: str
    kind: str
    source: str | None = None
    visible: bool
    created_at: str
    updated_at: str


# --- Phase 4: notes, quota, account ---


class NoteCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(default="", max_length=100000)


class NoteUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, max_length=100000)


class NoteResponse(BaseModel):
    id: str
    title: str
    content: str | None = None
    updated_at: str


class QuotaResponse(BaseModel):
    plan: str
    daily_token_cap: int
    tokens_used_today: int
    tokens_remaining_today: int | None
    blocked: bool
    total_calls: int
    total_tokens_in: int
    total_tokens_out: int
    by_model: list[UsageRowResponse]


class AccountDeleteRequest(BaseModel):
    confirm: str = Field(min_length=1, max_length=255)


class ScheduleCreateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=5000)
    title: str | None = Field(default=None, max_length=300)
    schedule_type: str = Field(default="once", pattern="^(once|daily|interval)$")
    interval_seconds: int | None = Field(default=None, ge=60)
    time_of_day: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    next_run_at: str | None = None


class ScheduleResponse(BaseModel):
    id: str
    prompt: str
    title: str | None = None
    schedule_type: str
    interval_seconds: int | None = None
    next_run_at: str
    last_run_at: str | None = None
    last_task_id: str | None = None
    enabled: bool
    created_at: str

# --- Muse alignment: goals, ideas, feed ---

GOAL_CATEGORIES = "^(health|social|finance|career|interest|custom)$"


class GoalCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    note: str | None = Field(default=None, max_length=2000)
    category: str = Field(default="custom", pattern=GOAL_CATEGORIES)


class GoalUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    note: str | None = Field(default=None, max_length=2000)
    category: str | None = Field(default=None, pattern=GOAL_CATEGORIES)
    tracked: bool | None = None


class GoalResponse(BaseModel):
    id: str
    title: str
    note: str | None = None
    category: str
    status: str
    tracked: bool
    created_at: str
    updated_at: str


class IdeaResponse(BaseModel):
    id: str
    title: str
    body: str
    icon: str
    status: str
    prompt: str | None = None
    created_at: str


class FeedReactionRequest(BaseModel):
    reaction: str = Field(pattern="^(up|down|none)$")


class FeedItemResponse(BaseModel):
    id: str
    title: str
    body: str
    kind: str
    icon: str
    reaction: str
    published_at: str
