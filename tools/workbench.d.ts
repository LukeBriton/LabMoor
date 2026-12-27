/** Authenticated controller projections. Keys are controller references, never SSH targets. */
type RefKey = string;
type TimeValue = string | null;
type MaybeNumber = number | null;
// The research HTTP adapter sends counts above Number.MAX_SAFE_INTEGER as decimal digits.
type ByteCount = number | `${bigint}`;
type Reference = { kind: "dataset" | "model"; name: string };
type Device = { key: RefKey; suffix: string };
type Card = Device & {
  reserved:boolean|null; reserved_mib:MaybeNumber; available_mib:MaybeNumber;
  model: string; driver: string | null; total_mib: MaybeNumber; free_mib: MaybeNumber;
  utilization: MaybeNumber; issues: string[];
};
type AdmissionDevice = Device & {total_mib:number;free_mib:number;used_mib:number;utilization:number};
type AdmissionRule = {max_utilization:number;shared:{reserved_mib:number;capacity_mib:number}|null};
type Runtime = {
  devices?: (Device & {total_mib:number;result:number[]})[];
  python: string; torch: string | null; cuda: string | null; checked: Device | null;
  driver_api: MaybeNumber; device_mib: MaybeNumber;
  result: number[] | null;
};
type EnvironmentRow = {
  name: string; kind: string | null; fingerprint: string | null; cooperative: boolean;
  shared: MaybeNumber; python: string | null; torch: string | null; packages: MaybeNumber;
  drift: boolean; error: string | null;
  runtime: (Runtime & { at: string; fingerprint: string; run:string; released:boolean }) | null;
};
type StorageCounts = {files: number; directories: number; logical: number; allocated: number};
type StorageCharge = {bytes:ByteCount; attempts:number; deployments:number};
type StorageBreakdown = Record<
  "pending"|"reconciled"|"estimated"|"installations"|"measured"|"fallback", StorageCharge
>;
type Budget = {
  storage: ByteCount; remaining: number; limit: number;
};
type Retained = StorageCounts & {attempts: number; groups: Record<string,StorageCounts>};
type StorageRoot = {error: string} | {
  error: null; filesystem: string | null; free_bytes: ByteCount; owner: boolean;
  writable: boolean; readonly: boolean | null; noexec: boolean | null;
  group_write: boolean; other_write: boolean; sticky: boolean;
  shared_ancestors: number; unrestricted: number; acl_levels: number; other_owners: number;
};
type NodeRow = {
  key: RefKey; number: number; configured: boolean; state: string; error: string | null;
  failed_at: TimeValue; last_success_at: TimeValue; connection:ConnectionRow;
  inspection: {at:string;outcome:"SYSTEM_OK"|"INSPECTION_FAILED"}|null;
  last_receipt: {at:string;run:string}|null;transport_after_failure:boolean;
  readmission: {eligible:boolean;error:string|null;changes:string[];mount_id_changes:number;
    digest:string|null;survey_at:TimeValue;expires:TimeValue;retry:boolean;cooperative:boolean|null;
    previous_version:string|null;version:string}|null;
  identity_changes:("BOOT_CHANGED"|"NODE_CHANGED"|"STORAGE_UNVERIFIED"|"STORAGE_CHANGED")[];
  previous:{at:string;cpu:MaybeNumber;memory_mib:MaybeNumber;
    devices:{model:string;total_mib:MaybeNumber;free_mib:MaybeNumber}[]}|null;
  past_run:{run:string;at:string;cpu:MaybeNumber;memory_mib:MaybeNumber;
    model:string|null;total_mib:MaybeNumber;devices?:{model:string;total_mib:number}[]}|null;
  registration: {at:string;aliases:number;catalog:number;resources:string[];
    environments:{name:string;python:string;cooperative:boolean}[]} | null;
  history: {
    run: string; environment: string | null; fingerprint: string | null;
    ready_at: string; started_at: TimeValue; deployment: string;
    python: string; torch: string | null; cuda: string | null; gpu: boolean;
  }[];
  observed_at: TimeValue; cpu: MaybeNumber; memory_mib: MaybeNumber;
  cards: Card[]; gpu_error: string | null; driver_cuda: string | null;
  storage: StorageRoot | null;
  budget: (Budget & {minimum_job_bytes:number;held:number; cpu:number; memory_mib:number; legacy:number;
    declared:ByteCount; pending_bytes:ByteCount; measured_attempts:number;
    limit_source:"default"|"configured"|"related"; over_limit_bytes:ByteCount;
    base_shortfall_bytes:ByteCount; breakdown:StorageBreakdown;
    gpu_held:boolean; gpu_total:number; gpu_limit:null;
    reservations:{run:string|null;match:"host"|"group"|"boot"|"legacy";cpu:number;memory_mib:number;gpu_count:number}[]}) | null;
  runner: { version: string; max_cpu:MaybeNumber; max_gpu:MaybeNumber; max_memory_mib:MaybeNumber; max_seconds:MaybeNumber; state: string; verified_at: string; sha256: string;
    cooperative: boolean } | null;
  measurement: {attempts:number; pending:number; limit:number; blocked:string|null} | null;
  retention: {at:string; state:"measured"|"legacy"|"failed"; error:string|null;
    totals:Retained|{attempts:number; groups?:never}|null} | null;
  environments: EnvironmentRow[]; resources: {name: string; observed: boolean; error: string | null}[];
  survey_fresh: boolean; survey_at: TimeValue; survey_error: string | null;
};
type ProjectRow = { key: RefKey; name: string; files: string[]; project_scope: string|null };
type ProjectGroup = {
  project_scope:string; name:string; current:boolean; latest:string|null;
  runs:number; held:number; needs_check:number; sync:SyncTotals;
};
type Settings = {
  description?:string; dataset_label?:string;
  project: string; group: string; files: string[]; entry: string; argv: string[];
  hosts: RefKey[]; preferred_host: RefKey | null;
  environment: string | null; imports: string[]; libraries: boolean; references: Reference[];
  gpu_count: number; gpu_uuid: RefKey | RefKey[] | null; min_free_mib: number; cpu: number;
  memory_mib: number; seconds: number; log_bytes: number; artifact_bytes: number;
  outputs: string[]; checkpoints: string[];
};
type Placement = {host: RefKey; devices: Device[]};
type SourceRef = {plan: string; confirm: string; snapshot: string; mode: "current" | "frozen"};
type SourceSelection = {source: SourceRef; files: string[]; mode: SourceRef["mode"]; template:string};
type Baseline = {
  source: SourceRef; changed: boolean; different_inputs: boolean;
  different_environment: boolean | null; placement: Placement | null;
};
type Variant = {group: string; parent: string; position: number; index: number; count: number};
type MatrixSpec = PlanIdentity & {
  position:number; values:string[]; axis:"seed"|"fold"; unit_position:number; units:string[];
};
type MatrixMember = {
  index:number; value:string; unit:string; argv:string[]; input:string; draft:string;
  current:string|null; confirm:string|null; phase:string; run:string|null; attempt:string|null;
};
type ResearchMatrix = Omit<MatrixSpec,"plan"> & {
  id:string; saved:boolean; parent:string; snapshot:string; count:number; settings:Settings; rows:MatrixMember[];
};
type RecipeKey = {id: string; stamp: string};
type Recipe = RecipeKey & {
  label: string; created: string; archived: boolean; source: SourceRef;
  project: string; entry: string; environment: string | null; group: string;
  seconds: number; gpu_count: number; files: number; available: boolean;
};
type Candidate = {
  budget: (Budget & {requested:number; shortfall:ByteCount; gpu_held:boolean; gpu_total:MaybeNumber;
    gpu_limit:MaybeNumber; extended:boolean|null; short_seconds:MaybeNumber})|null;
  host: RefKey; status: string; blocked: string[]; waiting: string[]; observed_at: TimeValue;
  fresh_until: TimeValue; available: {cpu: MaybeNumber; memory_mib: MaybeNumber};
  held: number; target: Placement;
  devices: (Device & {free_mib: MaybeNumber; total_mib: MaybeNumber; utilization: MaybeNumber;
    reserved_mib:MaybeNumber; available_mib:MaybeNumber;
    issues: string[]; selected: boolean})[];
};
type LocalInfo = {priority:number;tags:string[];note:string;archived:boolean;stamp:TimeValue;at:TimeValue;available:boolean};
type Plan = {
  matrix?:{id:string;index:number;count:number};
  organization:LocalInfo;retry_of:string|null;
  expired:boolean; previous_plan:string|null; local_source:SourceRef|null;
  baseline: Baseline | null; variant: Variant | null;
  can_launch: boolean; review_until: string; review_error: string|null;
  id: string; confirm: string; run: string; attempt: string; settings: Settings | null;
  created: string; expires: string; ready: boolean; snapshot: string; input: string;
  placement: Placement | null; choices: Candidate[]; reason: string; bytes: MaybeNumber;
  environment: string | null; cooperative: boolean; cost: MaybeNumber;
  references: (Reference & {identity: string})[];
};
type ArgumentHint = {
  index:number;value:number|null;line:number|null;
  kind:"integer"|"real"|"text"|"flag"|"custom"|"unknown";
  role:"rate"|"batch"|"seed"|"fold"|"other";
  use:"parameter"|"seed"|"fold"|null;
  code:"MATCH"|"UNDECLARED"|"REPEATED"|"INLINE"|"CUSTOM"|"SWITCH"|"MISSING_VALUE"|
    "CHECK_INTEGER"|"CHECK_REAL"|"CHECK_TYPE"|"CHECK_UNIT"|"OUTSIDE_MATRIX";
};
type TrainingArgs = {
  format:"research-arguments-1";plan:string;confirm:string;snapshot:string;entry:string;digest:string;
  status:"LEXICAL"|"PARTIAL"|"UNSUPPORTED"|"SOURCE_LIMIT"|"MULTIPLE_PARSERS"|"DUPLICATE_DECLARATION";
  declarations:number;missing:number[];rows:ArgumentHint[];unmapped:number;
};
type TrainingSample = {
  step?:number; steps?:number; epoch?:number; epochs?:number; iteration?:number; iterations?:number;
  batch?:number; batches?:number; round?:number; rounds?:number; samples?:number;
  completed?:number;total?:number; stage?:string;split?:string; pattern?:string;
  timestamp?:string; elapsed_seconds?:number; eta_seconds?:number; seconds?:number;elapsed?:number;
  metrics?:Record<string,number>;
};
type TrainingIndex = {unit:string;value:number;total:MaybeNumber};
type Heartbeat = {
  source:string; synced_at:TimeValue; latest:TrainingSample; progress:TrainingIndex|null;
  scalars:Record<string,{value:number;at:TrainingIndex|null}>;
};
type TrainingStream = Heartbeat & {
  rows:TrainingSample[];kind:"log"|"report"; verified:boolean; limited:boolean; pending:boolean;
  count:number;offset:number;available:MaybeNumber;truncated:boolean;conflict:boolean;
};
type RunRow = {
  reconciled?:true;
  context:{description:string;dataset_label:string;datasets:string[];entry:string};
  heartbeat?:Heartbeat|null; observed_seconds:MaybeNumber;
  project_scope:string|null;
  organization:LocalInfo;accepted_at:TimeValue;attempt_stage:string;sync:SyncTotals & {complete:boolean};
  automatic_retries:number;can_retry:boolean;retry_of:string|null;
  run: string; attempt: string; project: string; group: string; phase: string; observation: string;
  execution: string; placement: Placement; held: boolean; error: string | null;
  created_at: string; observed_at: TimeValue; started_at: TimeValue; finished_at: TimeValue;
  spawned_at: TimeValue; ready_at: TimeValue; process_seconds: MaybeNumber;
  entry_seconds: MaybeNumber; clock_reversed:boolean;
  cpu: number; memory_mib: number; seconds: number; environment: string | null;
  control: string; code: MaybeNumber; verified: number; snapshot: string; submission: string;
  can_cancel: boolean; can_recover: boolean; recovery_error: string|null; needs_check: boolean;
};
type SyncTotals = Record<"total"|"verified"|"partial"|"unavailable"|"indexed"|"pending"|"saved"|"unknown_sizes",number>
  & {pending_bytes:ByteCount; verified_bytes:ByteCount};
type SyncItem = Output & {
  project_scope:string|null;
  run:string;attempt:string;host:string;project:string;group:string;indexed:boolean;
  state:"INDEXED"|"PARTIAL"|"AWAITING_VERIFICATION"|"VERIFIED"|"PENDING"|"UNAVAILABLE"|"UNSEALED";
  key:string;pending:ByteCount|null;verified_bytes:number;saved:boolean;saved_at:TimeValue;stamp:string|null;
  can_save:boolean;last_error:string|null;recovery_error:string|null;
};
type SyncPage = {
  project_scope:string|null;
  recommendation?:TransferRecommendation|null;
  items:SyncItem[]; available:boolean; mode:string; count:number; page:number; last:number;
  run:string|null; totals:SyncTotals; counts:Record<string,number>;
};
type TransferRecommendation = {
  run:string;attempt:string;action:"collect"|"download"|"finalize";network:boolean;bytes:number;
};
type AnalysisProgress = {
  offset:number;remaining:MaybeNumber;verified:boolean;next_bytes:MaybeNumber;
  warning:"OUTPUT_CHANGED"|"GENERATION_CHANGED"|null;
};
type Output = {
  analysis:AnalysisProgress|null;
  can_locate: boolean; key:string; saved_copy:boolean;
  can_download:boolean; can_finalize:boolean; can_check:boolean;
  download:{offset:number;at:TimeValue;action:"RANGE"|"PAUSED"|"LIMIT"|"FAILED"|"VERIFIED"|"EXPIRED"|"SEALED";
    error:string|null;checksum:string|null;ranges:number;stamp:string;run:string}|null;
  name: string; kind: "log" | "artifact" | "checkpoint"; identity: string | null;
  bytes: ByteCount|null; sha256: string | null; truncated: boolean | null; verified: boolean;
  offset: number; available: MaybeNumber; synced_at: TimeValue; can_read: boolean; can_collect: boolean; error: string | null;
};
type MetricValues = Record<string,number|string>;
type Classes = {
  counts: number[][]; classes: {support:number;predicted:number;precision:MaybeNumber;
    recall:MaybeNumber;f1:MaybeNumber}[]; total:number; hits:number; accuracy:number; uar:MaybeNumber;
};
type MetricSource = {source:string;sha256:string;error:string|null;rows:number};
type MetricReport = {
  values: MetricValues; history: MetricValues[]; limited: boolean; source:string; sha256:string;
  matrix:Classes|null; warnings:string[]; format:"csv"|"json"; origin:"summary"|"last_row";
};
type ProgressPoint = {
  unit:"step"|"epoch"|"step_epochs"|"batch"|"item"; completed:number; total:number;
  source:string; stage:string|null; part:string|null;
};
type ScoreRow = {
  field:string; values:MaybeNumber[]; deltas:number[]|null; rate:boolean;
  same:boolean; score:boolean; units_known:boolean;
};
type Comparison = {
  experiments:Detail[]; comparison:{
    baseline:string; warnings:string[]; rows:ScoreRow[];
    snapshots_match:boolean; environments_match:boolean;
  };
};
type LogView = {
  end: number; before: number|null; anchor: string|null;
  text: string; pending: boolean; hidden: number; limited: boolean; samples: MetricValues[];
};
type HistoryPage = Omit<LogView,"samples">;
type InputMatch = "SAME"|"MISSING"|"CHANGED"|"UNKNOWN";
type RouteLink = {
  key:string;network:"native"|"institution-vpn"|"external-overlay";priority:number;
  state:"RETIRED"|"BLOCKED"|"INCOMPLETE"|"TIMEOUT"|"VERIFIED"|"UNTESTED";
  at:TimeValue;same_attempt:boolean;current:"UNKNOWN";transport:string;last_ok:TimeValue;last_failed:TimeValue
};
type Detail = RunRow & {
  training: TrainingStream[];
  routes:RouteLink[]|null;
  packages:{name:string;version:string|null}[];
  input_review: {registered_at:TimeValue;surveyed_at:TimeValue;
    items:{name:string;kind:string;declared:InputMatch;observed:InputMatch}[]} | null;
  checks: { stage:"preflight"|"spawn";cpu:number;memory_mib:number;
    gpu:AdmissionDevice|null; devices?:AdmissionDevice[] }[];
  diagnosis: {hint:string|null; state:string; sha256:string|null; examined_bytes:number}|null;
  source: SourceRef; baseline: Baseline | null; variant: Variant | null;
  can_follow: boolean;
  files: Output[]; logs: {stdout: LogView; stderr: LogView};
  events: {at: string;kind: string;digest: string}[];
  metrics: MetricReport|null; metric_sources:MetricSource[];
  stages:ProgressPoint[]; progress:ProgressPoint|null;
  settings: Settings | null; references: Plan["references"]; choices: Candidate[];
  runtime: Runtime | null; environment_sha256: string | null; cooperative: boolean;
  reason: string | null; signal: string | null; pending: boolean;
  approval: string; preflight: boolean; source_bytes: number; runner: string; input: string;
  release_at: TimeValue; origin: string; git: string | null;
};
type ConfigDelta = {added:number;removed:number;changed:number};
type ImportReview = {
  id: string; stamp: string; confirm: string; created: string; expires: string; replaces: boolean;
} & (
  {host: null; project: string; snapshot: string; files: number; bytes: number;
    changes:{root:boolean;files:ConfigDelta}|null} |
  {host: RefKey; project: null; environments: number; aliases: number;
    changes:Record<"resources"|"environments"|"aliases"|"catalog",ConfigDelta>|null;
    resources: number; cooperative: number; listings: number}
);
type ConnectionRow = {
  number: number; mode:"native"|"external-overlay";
  state:"OK"|"NO_HISTORY"|"FAILED"|"OTHER"|"UNVERIFIABLE"|"INCOMPLETE";
  last_ok:TimeValue; first_requested:TimeValue; first_failed:TimeValue;
  last_failed:TimeValue; failures:number; limited:boolean;
};
type QueueFilter = {scope:string; page:number; priority:number|null; project:string|null};
type ResourceRole="environment"|"model"|"dataset"|"directory";
type ResourceEntry={
  key:string; confirm:string; host:RefKey; name:string; category:"environment"|"directory";
  role:ResourceRole; inferred:boolean; version:string; note:string; stamp:string|null;
  baseline:string|null; comparison:"SAME"|"CHANGED"|"NONE"|"UNKNOWN";
  registered:string; observed:TimeValue; identity:string|null; fresh:boolean; available:boolean;
  uses:{run:string;kind:ResourceRole;comparison:"UNKNOWN"|"SAME"|"CHANGED"|"MISSING"}[];
};
type ResourceFilter={query:string; kind:string; node:string};
type Dashboard = {
  resources:ResourceEntry[];
  controller_version:string;
  controller_tag:string;
  compatibility:{
    package:string; edition:"candidate"|"development"; controller:string; workbench:string;
    cli_schema:number; ledger_schema:number; automatic_migration:boolean; runners:string[];
    research:{protocol:number;capabilities:string[];max_seconds:MaybeNumber;source_bytes:number;
      resource_directories_per_host:number;references_per_experiment:number;
      limits:Record<string,number>;max_cpu:number;cpu_by_runner:Record<string,number>;gpu_per_run:number;
      gpu_jobs_per_host:null;gpu_jobs_total:null;
      storage_policy:"storage-budget-v1";default_storage_bytes:number;
      reconciliation:{read:string[];write:string[]};
      log_stream_bytes:number;artifact_bytes:number;read_bytes:number;object_protocol:string;
      object_bytes:number;range_bytes:number;ranges_per_review:number};
  };
  organization_available:boolean;sync_available:boolean;sync:SyncTotals;
  fleet:Record<"registered"|"observed"|"isolated"|"unreachable"|"stale"|"unknown",number>;
  connections:{external:number; native:number; external_only:boolean; window:number; nodes:ConnectionRow[]};
  queue:Record<"active"|"ready"|"waiting"|"blocked"|"expired"|"recheck"|"local",number>;
  queue_page:QueueFilter & {count:number;last:number};
  focused_plan:Plan|null;
  imports: ImportReview[];
  next_change: TimeValue;
  templates: Recipe[];
  at: string; nodes: NodeRow[]; projects: ProjectRow[]; runs: RunRow[]; plans: Plan[];
  project_groups:ProjectGroup[];
  counts: Record<"running"|"starting"|"waiting"|"completed"|"failed"|"uncertain"|"cancelled"|"blocked"|"ready",number>;
  defaults: Settings;
};
type RemoteOp = "observe" | "refresh" | "launch" | "status" | "sync" | "cancel" | "measure" | "follow" | "collect" | "download" | "route-status";
type FileIdentity = {bytes:number;sha256:string};
type SnapshotIdentity = {plan:string;confirm:string;snapshot:string;count:MaybeNumber;bytes:MaybeNumber};
type SourceChanges = {added:number;modified:number;removed:number;unchanged:number};
type GitFile = {staged:keyof SourceChanges|null;matches_index:boolean|null};
type GitSummary = {head:string|null;staged:number;changed:number;untracked:number};
type SnapshotReview = {
  current:SnapshotIdentity; baseline:SnapshotIdentity|null; changes:SourceChanges|null;
  files:{path:string;before:FileIdentity|null;after:FileIdentity|null;change:keyof SourceChanges|null;git?:GitFile}[];
};
type WorkingReview = Omit<SnapshotReview,"current"> & {
  current:Omit<SnapshotIdentity,"plan"|"confirm">;
  working:{project:string;origin:string;git:GitSummary|null;against:string|null};
};
type ObjectArgs = {run:string;key:string};
type ObjectHealth = ObjectArgs & {
  format:"object-health-1";attempt:string;kind:"artifact"|"checkpoint";
  bytes:number;offset:number;ranges:number;remaining:number;
  transfer:"INDEXED"|"PARTIAL"|"RECEIVED"|"SEALED"|"VERIFIED"|"DAMAGED";
  claim:"NOT_APPLICABLE"|"ABSENT"|"PENDING"|"MATCH"|"MISMATCH"|"INVALID";
  next:"REVIEW_DOWNLOAD"|"REVIEW_FINALIZE"|"REVIEW_METRICS"|"REVIEW_IDENTITY"|"CHECK"|"NONE";
  error:string|null;range_error:MaybeNumber;required_bytes:MaybeNumber;shortfall_bytes:MaybeNumber;
  sha256:string|null;source_error:string|null;
};
type ObjectLocal = ObjectArgs & {verified:boolean;bytes:number;location:string|null;sha256:string|null;metrics_matched:boolean};
type RequestArgs = {host: RefKey} | {plan: string;confirm: string} | {run: string; names?: string[];minutes?:number} | ObjectArgs | {route:string;run:string};
type ShareScope = {
  created:string;expires:string;hosts:number;runs:number;projects:number;
  metrics:boolean;logs:number[];prepare:boolean;request:boolean
};
type AgentAction = {share:string;number:number};
type AgentRequest = {
  number:number;run:number;object:number|null;operation:"sync"|"status";
  state:"PENDING"|"EXPIRED"|"APPROVED"|"RETURNED"|"CHECK_REQUIRED"|"DECLINED";
  issued:string;expires:string
};
type AgentShare = {
  share:string;state:"ACTIVE"|"CLOSED"|"EXPIRED";scope:ShareScope;runs:string[];hosts:RefKey[];
  requests:AgentRequest[];
  drafts:{draft:number;plan:string;run:number;state:"DRAFT"|"CLOSED";created:string;
    budget:{cpu:number;memory_mib:number;seconds:number}}[]
};
type StudyCard = {
  handle:string;state:"ACTIVE"|"CLOSED"|"EXPIRED";host:RefKey;created:string;expires:string;
  launch_before:TimeValue;axis:string;metric:string;cpu:number;memory_mib:number;seconds:number;
  items:{trial:number;value:number;phase:string;run:string|null;verified:number;checks:number;score:MaybeNumber}[];
};
type Inbox = {items:AgentShare[];page:number;more:boolean;total:number;problems:number;next_change:TimeValue;
  studies:{rows:StudyCard[];total:number;more:boolean;problems:number}};
type Review = {
  runtime_limit_seconds?:MaybeNumber;
  gpu_admission?:AdmissionRule;gpu_admissions?:(Device & AdmissionRule)[];
  route?:Pick<RouteLink,"key"|"network"|"priority"> & {primary:string;alternate:string;deployment:string};
  agent?:AgentAction;agent_read?:{offset:number;bytes:number};
  id: string; digest: string; operation: RemoteOp; host: RefKey; expires: string; actions: string[];
  run: string | null; attempt: string | null; names: string[]; scope: string;
  plan: Plan | null; environments?: string[]; resources?: string[]; listings?: number;
  manifest?: SnapshotReview;
  attempts?: number; runner?: string; accounting?: "retained-storage-v1";
  window?: {rounds: number; interval: number; seconds: number; chunk: number; bytes?:number};
  download?: {key:string;kind:"artifact"|"checkpoint";size:number;offset:number;identity:string;
    sha256:string|null;pinned:boolean;protocol:string;command:string;proof:string};
};
type Transfer = {
  run: string; mode: "follow" | "collect" | "download"; completed: number; rounds: number; bytes: number;
  key?:string;size?:number;offset?:number;
  ticket: string | null; interval: number; expires: string;
  outcome: "CONTINUE" | "STOPPED" | "VERIFIED" | "TERMINAL" | "LIMIT" | "EXPIRED" | "RECONCILE";
};
type Applied = {applied: boolean; run: string | null; attempt: string | null; window?: Transfer};
type NodeSelection = {operation:"observe"|"refresh"; hosts:RefKey[]};
type NodeReview = {operation:NodeSelection["operation"]; rows:Review[]; id:string; digest:string; expires:string};
type NodeResults = {rows:{host:RefKey;error:string|null}[]};
type VerificationCounts = {
  verified:number; partial:number; local_bytes:number; remaining:number;
  truncated:number; checkpoints:number; unavailable:number;
};
type VerificationRow = {host:string|null; issues:string[]};
type Verification = {
  ok:boolean; at:string; issues:string[]; runner_sha256:string; totals:VerificationCounts;
  downloads:{verified:number;partial:number;bytes:number};
  plans:{total:number; linked:number; closed:number; open:number}|null;
  runners:(VerificationRow & {state:string|null})[];
  runs:(VerificationCounts & VerificationRow & {
    run:string|null; phase:string|null; reconcile:boolean;
  })[];
};
type DraftPage = {plans:Plan[]; before:string|null; next_change:TimeValue};
type PlanIdentity = {plan:string;confirm:string};
type ReportReview = {
  saved:boolean; confirm:string; sha256:string; csv_sha256:string; rows:number; bytes:number;
  directory?:string;
  experiments:{run:string; execution:string; source:string|null; limited:boolean; warnings:string[]}[];
};
type SavedSchema = "labmoor-research-report-v1"|"labmoor-research-report-v2"|"labmoor-research-report-v3";
type SavedRun = {run:string;execution:string;finished_at:string};
type SavedIndex = {
  format:"research-report-library-1";total:number;skipped:number;next:string|null;
  items:{sha256:string;state:"FILES_ONLY"|"UNAVAILABLE";schema:SavedSchema|null;rows:MaybeNumber;experiments:SavedRun[]}[];
};
type SavedExperiment = SavedRun & {
  index:number;attempt:string;exit_code:MaybeNumber;approved_at:string;started_at:TimeValue;
  plan:string;origin:string;snapshot:string;environment_sha256:string|null;runner_version:string;runner_sha256:string;
  metrics:null|(Pick<MetricReport,"format"|"origin"|"sha256"|"limited"|"warnings"|"values"> &
    {history_rows:number;file_index:number;fields:string[]});
};
type SavedIdentity = {format:"research-report-library-1";sha256:string;verified:true};
type SavedReport = SavedIdentity & {
  schema:SavedSchema;legacy:boolean;csv:{bytes:number;rows:number;sha256:string};
  experiments:SavedExperiment[];comparison:Comparison["comparison"]|null;
};
type SavedSlice = SavedIdentity & {experiment:number;csv_sha256:string;total:number};
type SavedRows = SavedSlice & {
  next:number|null;items:{section:"history"|"summary";row:number;line:number;offset:number;length:number;
    sha256:string;values:MetricValues}[];
};
type SavedCurve = SavedSlice & {field:string;limited:boolean;n:number;values:MaybeNumber[]};
type ReportAxis = "step"|"epoch"|"iteration";
type ReportSplit = SeriesSplit|"recorded";
type ReportSeriesQuery = {report:string;experiment:number};
type ReportSeriesField = {field:string;metric:SeriesMetric;splits:ReportSplit[];n:number};
type ReportSeriesCatalog = ReportSeriesQuery & {
  format:"research-report-series-1";limited:boolean;warnings:string[];rows:number;
  axes:ReportAxis[];fields:ReportSeriesField[];
};
type ReportSeriesColumn = {field:string;split:ReportSplit};
type ReportSeriesInput = ReportSeriesQuery & {
  axis:ReportAxis;columns:ReportSeriesColumn[];allow_limited:boolean;
};
type ReportSeriesFile = {file:string;bytes:number;sha256:string};
type ReportSeriesPreview = Omit<ReportSeriesCatalog,"axes"|"fields"|"rows"> & {
  axis:ReportAxis;columns:(ReportSeriesColumn & {metric:SeriesMetric})[];
  source_rows:number;used_rows:number;skipped_rows:number;summary:SeriesSummary;
  output:ReportSeriesFile;index:ReportSeriesFile;digest:string;
};
type ReportSeriesPart = {digest:string;part:"output"|"index";offset:number};
type ReportSeriesRead = ReportSeriesPart & {
  format:"research-report-series-1";bytes:number;sha256:string;data:string;next:number|null;
};
type EventExport = {
  files:number; bytes:number; index_sha256:string; report_sha256:string;
  saved:boolean; directory?:string; confirm:string;
  experiments:{index:number;axis:string|null;scalars:number;events:number;warnings:string[];
    limited:boolean;skipped:string|null;file:string|null;sha256:string|null;bytes:number}[];
};

type InputReview = {
  valid:boolean; network:false; saved:false; checked:string|null; snapshot:string|null;
  files:MaybeNumber; bytes:MaybeNumber;
  issues:{field:string;code:string}[];
  nodes:{node:RefKey;registered_at:string;environment:boolean;missing:number;matches:boolean}[];
};
type RecoveryQuery = {run:string;before?:never;limit?:never}|{run?:never;before?:string;limit?:number};
type RecoveryRow = {
  run:string;attempt:string;node:string;
  phase:"PREPARING"|"IN_FLIGHT"|"AMBIGUOUS"|"OBSERVED"|"SUCCEEDED"|"FAILED"|"CANCELLED"|"REJECTED"|"NOT_SENT";
  execution:"UNKNOWN"|"STARTING"|"RUNNING"|"SUCCEEDED"|"FAILED"|"CANCELLED"|"REJECTED"|"NOT_SENT";
  observation:"FRESH"|"STALE"|"UNREACHABLE"|"NEVER_OBSERVED";control:"NONE"|"CANCEL_REQUESTED";
  created_at:string;release_at:TimeValue;accepted_at:TimeValue;started_at:TimeValue;
  observed_at:TimeValue;finished_at:TimeValue;
  held:boolean;cpu:number;memory_mib:number;gpu_slots:number;storage_bytes:`${bigint}`;
  fence:"BEFORE"|"CROSSED"|"UNSENT";proof:"NONE"|"RECEIPT"|"TERMINAL"|"REFUSAL"|"ABSENCE"|"UNSENT";
  changes:("BOOT_CHANGED"|"NODE_CHANGED"|"STORAGE_CHANGED"|"STORAGE_UNVERIFIED")[];
  issues:("DEPLOYMENT_DRIFT"|"IDENTITY_REVIEW"|"RUNNER_REVIEW"|"SURVEY_REVIEW")[];
  next_step:"CHECK_SENDER"|"UNSENT"|"REVIEW_RESULT"|"REVIEW_REFUSAL"|"REVIEW_IDENTITY"|
    "VERIFY_CANCEL"|"RECONCILE_ORIGINAL"|"OBSERVE";
};
type RecoveryPage = {
  format:"research-recovery-1";at:string;network:false;scope:"HELD"|"ONE";
  total:number;held:number;cpu:number;memory_mib:number;gpu_slots:number;
  items:RecoveryRow[];next:string|null;evidence:string;
};
type ApiMap = {
  "argument-review":[{plan:string;confirm:string},TrainingArgs];
  "matrix-preview":[MatrixSpec,ResearchMatrix];
  "matrix-save":[MatrixSpec & {review:string},ResearchMatrix];
  "matrix-view":[{matrix:string},ResearchMatrix];
  recovery:[RecoveryQuery,RecoveryPage];
  "agent-inbox":[{page:number},Inbox];
  "agent-review":[AgentAction,Review];
  "agent-decline":[AgentAction,{declined:boolean}];
  "agent-revoke":[{share:string},{closed:boolean}];
  "agent-close-study":[{handle:string},{closed:boolean}];
  "agent-draft":[AgentAction,Plan];
  "download-check":[ObjectArgs,ObjectLocal];
  "object-health":[ObjectArgs,ObjectHealth];
  "download-finalize":[ObjectArgs,ObjectLocal];
  "describe-resource":[{key:string;confirm:string;stamp:string|null;role:string;version:string;
    note:string;comparison:string},{saved:boolean;stamp:string}];
  "sync-list":[{mode:string;page:number;run:string|null;project_scope?:string|null},SyncPage];
  "sync-intent":[{run:string;key:string;stamp:string|null;saved:boolean},{saved:boolean;stamp:string}];
  organize:[{kind:"plan"|"run";item:string;confirm:string;stamp:string|null;
    values:{priority:number}|{tags:string[];note:string;archived:boolean}},LocalInfo];
  "retry-draft":[{run:string;attempt:string;confirm:string},Plan];
  drafts:[{before:string|null},DraftPage];
  replan:[PlanIdentity,{closed:string;plan:Plan}];
  withdraw:[PlanIdentity,{closed:string;plan:null}];
  verify: [{run?:string},Verification];
  registration: [{id: string; stamp: string; decision: "save"|"dismiss"},{saved: boolean}];
  index: [{queue?:QueueFilter;focus?:string},Dashboard];
  detail: [{run: string; metric?:string},Detail];
  snapshot: [({plan:string}|{run:string}) & {against?:string},SnapshotReview];
  working: [{project:string;key:string;files:string[];against?:string},WorkingReview];
  compare: [{items:{run:string;metric:string|null}[]},Comparison];
  report: [{items:{run:string;metric:string|null}[]; confirm:string|null},ReportReview];
  "report-list":[{after?:string;limit?:number},SavedIndex];
  "report-show":[{report:string},SavedReport];
  "report-rows":[{report:string;experiment:number;after?:number;limit?:number},SavedRows];
  "report-curve":[{report:string;experiment:number;field:string},SavedCurve];
  "report-series":[ReportSeriesQuery,ReportSeriesCatalog];
  "report-series-preview":[ReportSeriesInput,ReportSeriesPreview];
  "report-series-read":[ReportSeriesInput & ReportSeriesPart,ReportSeriesRead];
  tensorboard: [{report:string;confirm:string|null},EventExport];
  "log-page": [{run: string; stream: "stdout"|"stderr"; before: number; anchor: string},LogView];
  "log-window": [{run:string;stream:"stdout"|"stderr";before:number;anchor:string},{pages:HistoryPage[]}];
  "check-settings": [{settings:Settings;baseline?:SourceRef},InputReview];
  plan: [{settings: Settings; baseline?: SourceRef; checked?:string},Plan];
  "save-draft": [{settings: Settings; baseline?: SourceRef; checked?:string},Plan];
  template: [RecipeKey,{settings: Settings; source: SourceRef}];
  "save-template": [{label: string; plan: string; confirm: string; mode: SourceRef["mode"]},Recipe];
  "template-state": [RecipeKey & {archived: boolean},Recipe];
  variants: [{plan: string; confirm: string; position: number; values: string[]},{plans: Plan[]}];
  review: [{operation: RemoteOp;params: RequestArgs},Review];
  approve: [{id: string;digest: string},Applied];
  "review-nodes": [NodeSelection,NodeReview];
  "approve-nodes": [{id:string;digest:string},NodeResults];
  pull: [{ticket: string},Transfer];
  stop: [{ticket: string},Transfer];
  export: [{run: string;name: string},{exported: boolean}];
  locate: [{run:string;attempt:string;submission:string;name:string;identity:string;bytes:ByteCount},
           {recorded:boolean;record:string;digest:string}];
};
type FormControl = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
type PaneName = "overview" | "training" | "logs" | "outputs" | "history";
type Page = "home" | "new" | "runs" | "detail" | "nodes" | "projects" | "compare" |
  "queue" | "resources" | "sync" | "results" | "agent" | "diagnostics" | "recovery" | "matrix" |
  "saved-reports" | "saved-report";
type NavState = {page: Page; key: string; pane: PaneName};
type Filters = {query:string;status:string;group:string;host:string;project:string;
  environment:string;tag:string;after:string;before:string;archive:string};
type Series = {name: string; values: MetricValues[]; color: string; best?:number|string};

// controller/1 is an explicitly isolated, paired local-CPU service.
type LocalProjectRole = "read"|"prepare"|"execute";
type LocalRole = LocalProjectRole|"submit"|"report"|"watch"|"race";
type RaceScope = {race:string;digest:string};
type LocalPermit = {plan:string;digest:string;approval:number;approved_until:string};
type LocalReportScope = {report:string;sha256:string};
type ControllerMode = "RUNNING"|"PAUSED"|"DRAINING"|"STOPPING";
type LocalTaskState = "QUEUED"|"RUNNING"|"CANCEL_REQUESTED"|"CANCELLED"|"SUCCEEDED"|
  "FAILED"|"INTERRUPTED"|"BLOCKED";
type LocalQueue = {pending:number;running:number;held:number;ready:number;waiting:number;limit:number};
type LocalDispatch = {
  priority:number;held:boolean;revision:number;
  status:"READY"|"PAUSED"|"HELD"|"DEPENDENCY"|"ACTIVE"|"TERMINAL";changed:string|null;
};
type LocalHealth = {
  queue?:LocalQueue;
  features?:string[];
  api:string; version:string; schema?:number; build:string; controller:string; instance:string; target:string;
  mode:ControllerMode; capacity:number; counts:Partial<Record<LocalTaskState,number>>;
  at:string; role:"operator"|Exclude<LocalRole,"report"|"watch"|"race">; project:string|null; expires:string|null;
};
type LocalProject = {id:string;name:string;source:string;created:string};
type LocalGrid = {project:string;seeds:number[];rates:number[];epochs:number;priority:number;after?:string};
type GridParameters = Omit<LocalGrid,"project"|"after">;
type GridKey = keyof GridParameters;
type GridReference = {id:string;version:number;digest:string;head:string;changed:GridKey[]};
type GridTemplate = GridParameters & {
  format:"grid-template-1";id:string;project:string;name:string;version:number;previous:string|null;
  plan:string;plan_digest:string;revision:number;source:string;created:string;
  digest:string;head:string;head_version:number;
};
type GridSave = Required<LocalDecision> &
  ({name:string;template?:never;head?:never}|{template:string;head:string;name?:never});
type GridApply = LocalRequest & Partial<GridParameters> & {
  template:string;version:number;digest:string;head:string;
};
type LocalContinuation = {
  task:string;run:string;attempt:string;plan:string;epoch:number;checkpoint:string;series:string;
};
type ReviewState = "DRAFT"|"REQUESTED"|"APPROVED"|"EXPIRED"|"CONSUMED"|"DECLINED"|"WITHDRAWN";
type ReviewIntent = "BASELINE"|"REPLICATION"|"SWEEP"|"FOLLOW_UP";
type ReviewReason = "PARAMETERS"|"CAPACITY"|"DUPLICATE"|"SCOPE"|"OTHER";
type ReviewDecision = "DECLINE"|"WITHDRAW";
type PlanReview = {
  plan:string;project:string;digest:string;status:ReviewState;revision:number;at:string;
  expires:string|null;requested_at:string|null;intent:ReviewIntent|null;reason:ReviewReason|null;
};
type LocalPlan = Omit<LocalGrid,"after"> & {
  id:string;source:string;created:string;actor:string;digest:string;after:string|null;
  state:"DRAFT"|"APPROVED"|"CONSUMED"|"DECLINED"|"WITHDRAWN";expires:TimeValue;
  review?:PlanReview;
  template?:GridReference;
  runtime?:string|null;continuation?:LocalContinuation|null;
  review_blocker?:"RUNTIME_UNVERIFIED"|"RUNTIME_CHANGED"|"INPUT_CHANGED"|null;
};
type LocalPoint = {
  epoch:number;loss:number;val_loss:number;accuracy:number;f1:number;uar:number;lr:number;samples:number;
};
type LocalTask = {
  dispatch?:LocalDispatch;
  id:string;project:string;plan:string;run:string;attempt:string;seed:number;rate:number;
  source:string;
  epochs:number;priority:number;after:string|null;created:string;updated:string;epoch:number;
  state:LocalTaskState;reason:string|null;metrics:LocalPoint|null;
  continuation?:LocalContinuation|null;
};
type LocalTrace = {
  task:LocalTask;points:LocalPoint[];next:number|null;checkpoint:string|null;
  can_continue?:boolean;continuation_reason?:string|null;
};
type WatchScope = {plan:string;digest:string;metric:ScreenMetric;threshold:number};
type WatchTrial = {
  rate:number;seed:number;state:LocalTaskState;epoch:number;held:boolean;value:number|null;
};
type PlanWatch = {
  format:"plan-watch-1";plan_digest:string;metric:ScreenMetric;threshold:number;
  direction:"maximize"|"minimize";epochs:number;total:number;finished:number;succeeded:number;
  held:number;completed_epochs:number;total_epochs:number;evidence:string;
  verdict:"IN_PROGRESS"|"INCOMPLETE"|"UNVERIFIED"|"INSUFFICIENT_SEEDS"|"MET"|"MISSED";
  next_step:"WAIT"|"REVIEW_HOLDS"|"CHECK_TRIALS"|"CHECK_RUNTIME"|"ADD_SEEDS"|"REVIEW_RESULTS"|"REVISIT_GRID";
  groups:{rate:number;n:number;mean:number|null;stdev:number|null;reached:boolean|null}[];
  trials:WatchTrial[];
};
type LocalGrant = {id:string;project:string;expires:string;revoked:TimeValue} & (
  {role:LocalProjectRole;permit?:never;snapshot?:never;watch?:never;search?:never} |
  {role:"submit";permit:LocalPermit;snapshot?:never;watch?:never;search?:never} |
  {role:"report";snapshot:LocalReportScope;permit?:never;watch?:never;search?:never} |
  {role:"watch";watch:WatchScope;permit?:never;snapshot?:never;search?:never} |
  {role:"race";search:RaceScope;permit?:never;snapshot?:never;watch?:never}
);
type LocalGrantRequest = LocalRequest & {project:string;seconds:number} & (
  {role:LocalProjectRole} |
  {role:"submit";plan:string;digest:string;approved_until:string;revision?:number} |
  {role:"report";report:string;digest:string} |
  ({role:"watch"} & WatchScope) |
  ({role:"race"} & RaceScope)
);
type LocalEvent = {
  seq:number;at:string;kind:string;project:string|null;task:string|null;state:string|null;actor:string|null;
};
type LocalEvents = {items:LocalEvent[];next:number;more:boolean};
type LocalMetric = "loss"|"val_loss"|"accuracy"|"f1"|"uar";
type LocalComparison = {
  format:"local-comparison-1";project:string;total:number;n:number;missing:number;
  warnings:string[];source:string|null;evidence:string;validation_samples:number;training_samples:number;
  groups:{
    rate:number;epochs:number;seeds:number[];used_seeds:number[];n:number;missing:number;
    metrics:Record<LocalMetric,{mean:number|null;stdev:number|null}>;
  }[];
};
type LocalPage<T> = {items:T[];next:number|null};
type LocalReport = {
  id:string;project:string;created:string;format:"local-report-1";sha256:string;input_sha256:string;
  csv_sha256:string;rows:number;total:number;n:number;missing:number;warnings:string[];
};
type LocalReportTask = LocalTask & {
  plan_sha256:string;runtime:string|null;checkpoint:string|null;history_sha256:string;
};
type LocalArchive = {
  report:LocalReport;comparison:LocalComparison;definitions:Record<keyof LocalPoint,string>;
  tasks:LocalReportTask[];
};
type LocalPairQuery = {report:string;epochs:number;baseline:number;candidate:number};
type LocalPairSide = {task:string;point:LocalPoint};
type LocalPairExclusion = {
  task:string|null;state:LocalTaskState|null;
  reason:"ABSENT"|"CANCELLED"|"BLOCKED"|"INTERRUPTED"|"FAILED"|"CONTINUATION"|"RUNTIME_UNVERIFIED"|null;
};
type LocalPaired = LocalPairQuery & {
  format:"local-paired-1";direction:"candidate_minus_baseline";
  report_sha256:string;input_sha256:string;project:string;source:string|null;runtime:string|null;
  total:number;n:number;missing:number;
  pairs:{seed:number;baseline:LocalPairSide;candidate:LocalPairSide;delta:Record<LocalMetric,number>}[];
  excluded:{seed:number;baseline:LocalPairExclusion;candidate:LocalPairExclusion}[];
  ignored:{task:string;seed:number;rate:number;epochs:number}[];
  metrics:Record<LocalMetric,{mean:number|null;stdev:number|null}>;
  definitions:Record<keyof LocalPoint,string>;warnings:("INCOMPLETE"|"SINGLE_SEED"|"NO_PAIRS")[];evidence:string;
};
type ScreenMetric = Exclude<LocalMetric,"loss">;
type RaceInput = {
  project:string;seeds:number[];rates:number[];epochs:number[];metric:ScreenMetric;target:MaybeNumber;
};
type RaceStage = {index:number;epochs:number;keep:number;trials:number;work:number};
type RacePreview = {
  format:"local-race-1";controller:string;source:string;runtime:string;input:RaceInput;
  direction:"maximize"|"minimize";priority:5;seconds:300;stages:RaceStage[];max_trials:number;max_work:number;digest:string;
};
type RaceState = "ACTIVE"|"CLOSED"|"EXPIRED"|"RETIRED"|"INPUT_CHANGED"|"TARGET_MET"|"COMPLETE"|"TIED"|"INCOMPLETE";
type RaceReceipt = {
  id:string;project:string;digest:string;state:RaceState;revision:number;plans:string[];expires:string;
};
type RaceSummary = RaceReceipt & {metric:ScreenMetric;target:MaybeNumber;created:string;max_trials:number;max_work:number};
type RaceTrial = {id:string;seed:number;rate:number;state:LocalTaskState;epoch:number;value:MaybeNumber};
type RaceDecision = {
  outcome:"WAIT"|"INCOMPLETE"|"TARGET_MET"|"COMPLETE"|"TIED"|"PROMOTE";direction:RacePreview["direction"];
  groups:{rate:number;n:number;mean:MaybeNumber;stdev:MaybeNumber;rank:MaybeNumber}[];selected:number[];
};
type RaceRound = {
  index:number;plan:string;digest:string;epochs:number;rates:number[];seeds:number[];finished:number;
  total:number;completed_epochs:number;trials:RaceTrial[];decision:RaceDecision;
};
type RaceDetail = RaceSummary & {
  preview:RacePreview;rounds:RaceRound[];used_trials:number;used_work:number;remaining_trials:number;remaining_work:number;
};
type ScreenQuery = {report:string;epochs:number;metric:ScreenMetric;top:number;seeds?:number[]};
type ScreenGroup = {
  rate:number;rank:number|null;mean:number|null;stdev:number|null;selected:boolean;
  values:{seed:number;task:string|null;value:number|null;reason:LocalPairExclusion["reason"]}[];
};
type Screening = Omit<ScreenQuery,"seeds"> & {
  format:"report-screening-1";direction:"minimize"|"maximize";
  report_sha256:string;input_sha256:string;project:string;source:string|null;runtime:string|null;
  seeds:number[];used_seeds:number[];replication_seeds:number[];n:number;missing:number;ignored:number;
  groups:ScreenGroup[];warnings:("INCOMPLETE"|"SINGLE_SEED"|"NO_PAIRS"|"TIED_CUTOFF"|"IGNORED_EPOCHS"|"SELECTION_BIAS")[];
  blocker:"SCREEN_GROUPS"|"SCREEN_SEEDS"|"SCREEN_RUNTIME"|"SCREEN_NEW_SEEDS"|"SCREEN_REUSED"|"SCREEN_GRID"|null;
  proposal:Omit<LocalGrid,"after">|null;evidence:string;
};
type LocalArchiveSeries = {report:string;task:string;points:LocalPoint[];next:number|null};
type LocalExportFile = {file:string;bytes:number;sha256:string};
type LocalReportExport = {
  report:LocalReport;directory:string;json:LocalExportFile;csv:LocalExportFile;
};
type LocalDiagnostics = {
  sha256:string;
  diagnostics:{
    format:"local-diagnostics-1";at:string;schema:number;version:string;build:string;
    platform:string;python:string;sqlite:string;active_grants:Record<LocalRole|"UNKNOWN",number>;event_cursor:number;
    queue:{pending:number;limit:number;running:number;races?:number;active_races?:number;race_rounds?:number;race_limit?:number;requested_reviews?:number;expired_approvals:number;
      plans:{DECLINED?:number;WITHDRAWN?:number}};
    storage:{ledger_bytes:number;reports_bytes:number;backup_max_bytes:number;reports:number;
      templates?:number;template_versions?:number;template_limit?:number;template_versions_limit?:number};
  };
};
type LocalQuery = {project?:string;before?:number;limit?:number};
type LocalRequest = {request:string};
type SeriesState = "RECEIVING"|"PAUSED"|"CANCELLED"|"QUEUED"|"READY";
type SeriesFile = {label:string;format:"csv"|"jsonl";size:number;sha256:string};
type SeriesItem = SeriesFile & {
  id:string;received:number;revision:number;state:SeriesState;
  created:string;updated:string;rows:number;receipt:string|null;
};
type SeriesBudget = {
  count:number;max_count:number;used:number;reserved:number;limit:number;available:number;
  max_size:number;chunk:number;max_rows:number;
};
type SeriesSplit = "train"|"val"|"test";
type SeriesMetric = "epoch"|"samples"|"loss"|"lr"|"elapsed_s"|"accuracy"|"f1"|"uar";
type SeriesKey = {segment:number;split:SeriesSplit};
type SeriesPoint = SeriesKey & {
  index:number;line:number;offset:number;length:number;sha256:string;step:number;
  values:Partial<Record<SeriesMetric,number>>;
};
type SeriesStats = {n:number;missing:number;min:number;max:number};
type SeriesGroup = SeriesKey & {
  rows:number;first_step:number;last_step:number;metrics:Partial<Record<SeriesMetric,SeriesStats>>;
};
type SeriesSummary = {rows:number;groups:SeriesGroup[]};
type SeriesSample = {index:number;line:number;step:number;value:number};
type SeriesFilter = SeriesKey & {metric:SeriesMetric};
type SeriesCurve = SeriesFilter & SeriesStats & {method:"all"|"minmax";samples:SeriesSample[]};
type SeriesListing = LocalPage<SeriesItem> & {budget:SeriesBudget};
type SeriesInfo = {series:SeriesItem;summary:SeriesSummary|null};
type SeriesUpdate = LocalRequest & {series:string;revision:number};
type SeriesAck = {series:SeriesItem};
type SeriesPart = {offset:number;data:string;next:number|null;sha256:string};
type PreviewKind = "csv"|"jsonl"|"trainer"|"lightning"|"event-catalog"|"tensorboard";
type PreviewPart = "output"|"provenance";
type PreviewBytes = {size:number;sha256:string};
type PreviewInput = PreviewBytes & {
  kind:PreviewKind;restart_at:number[];mappings:string[]|null;omit_zero_lr:boolean;
};
type PreviewSummary = {
  groups:(SeriesKey & {rows:number;counts:Partial<Record<SeriesMetric,number>>})[];
  digest:string;
};
type ConvertedPreview = PreviewSummary & {
  restart_at:number[];
  output:PreviewBytes & {file:"measurements.jsonl";rows:number};
  provenance:PreviewBytes & {file:"provenance.json"};
};
type TrainerPreview = ConvertedPreview & {
  format:"trainer-history-1";source:PreviewBytes & {records:number};
  mapping:{step:"integer";epoch:"integral_only";train:Record<string,string>;
    val:Record<string,string>;units:Record<string,string>;omit_zero_lr?:true};
  ignored:{records:number;fields:number;top_level_fields:number;fractional_epochs:number;null_values:number;zero_lr?:number};
};
type LightningPreview = ConvertedPreview & {
  format:"lightning-csv-1";source:PreviewBytes & {records:number;columns:number};
  mapping:{step:number;epoch:number|null;omit_zero_lr:boolean;
    columns:{column:number;split:SeriesSplit;metric:Exclude<SeriesMetric,"epoch">}[]};
  ignored:{records:number;columns:number;cells:number;zero_lr:number};merged:number;duplicates:number;
};
type TensorboardSource = PreviewBytes & {records:number;tags:number};
type EventTag = {tag:number;sha256:string};
type EventCatalog = {
  format:"tensorboard-catalog-1";source:TensorboardSource;digest:string;
  tags:(EventTag & {name:string|null;count:number;first:number;last:number})[];
  ignored:{events:number;values:number};
};
type EventConversion = ConvertedPreview & {
  format:"tensorboard-scalars-1";source:TensorboardSource;
  mapping:{tags:(EventTag & {split:SeriesSplit;metric:SeriesMetric})[];omit_zero_lr:boolean};
  ignored:{events:number;values:number;unmapped:number;zero_lr:number};
  merged:number;duplicates:number;
};
type FilePreview = TrainerPreview|LightningPreview|EventConversion|(PreviewSummary & {
  format:"series-input-1";source:PreviewBytes & {type:"csv"|"jsonl";records:number};
});
type PreviewResponse = FilePreview|EventCatalog;
type CohortMember = {id:string;segment:number;unit:number};
type CohortDesign = {
  axis:"seed"|"fold";split:"val"|"test";metric:"accuracy"|"uar"|"f1"|"loss";step:number;
  groups:{label:string;members:CohortMember[]}[];
};
type CohortSource = Omit<AlignSource,"first_step"|"last_step"> & {first_step:MaybeNumber;last_step:MaybeNumber};
type CohortPreview = {
  format:"local-cohort-1";design:CohortDesign;units:number[];sources:CohortSource[];digest:string;
};
type CohortCell = {
  group:number;unit:number;id:string|null;status:"OK"|"NO_MEMBER"|"NO_SPLIT"|"NO_STEP"|"NO_VALUE";
  line:MaybeNumber;offset:MaybeNumber;length:MaybeNumber;value:MaybeNumber;
};
type CohortGroup = {
  group:number;available:number;n:number;mean:MaybeNumber;stdev:MaybeNumber;delta_mean:MaybeNumber;
  delta_stdev:MaybeNumber;wins:number;ties:number;losses:number;rank:MaybeNumber;
};
type CohortResult = {
  direction:"maximize"|"minimize";verdict:"INSUFFICIENT"|"DESCRIPTIVE"|"RANKED";
  common:number[];excluded:number[];cells:CohortCell[];groups:CohortGroup[];evidence:string;
};
type CohortEvidence = {preview:CohortPreview;result:CohortResult};
type SelectionDesign = Pick<CohortDesign,"axis"|"groups"> & {
  select:CohortDesign["metric"];measure:CohortDesign["metric"];steps:number[];
};
type SelectionPreview = Pick<CohortPreview,"units"|"sources"|"digest"> & {
  format:"local-selection-1";design:SelectionDesign;
};
type SelectionReading = Pick<CohortCell,"line"|"offset"|"length"|"value"> & {
  step:number;status:"OK"|"NO_STEP"|"NO_VALUE";sha256:string|null;
};
type SelectionCell = Pick<CohortCell,"group"|"unit"|"id"> & {
  status:"OK"|"NO_MEMBER"|"INCOMPLETE_VAL"|"NO_TEST_STEP"|"NO_TEST_VALUE";
  checks:SelectionReading[];chosen:MaybeNumber;tied:number;test:SelectionReading|null;
};
type SelectionResult = Pick<CohortResult,"common"|"excluded"|"direction"|"evidence"> & {
  selection_direction:CohortResult["direction"];verdict:"INSUFFICIENT"|"DESCRIPTIVE";
  cells:SelectionCell[];groups:(CohortGroup & {rank:null})[];
};
type SelectionEvidence = {preview:SelectionPreview;result:SelectionResult};
type GroupedDesign = CohortDesign|SelectionDesign;
type GroupedPreview = CohortPreview|SelectionPreview;
type GroupedEvidence = CohortEvidence|SelectionEvidence;
type AlignSide = "baseline"|"candidate";
type AlignInput = {
  baseline:string;baseline_segment:number;candidate:string;candidate_segment:number;
  split:SeriesSplit;metric:SeriesMetric;
};
type AlignSource = {
  id:string;label:string;format:"csv"|"jsonl";sha256:string;receipt:string;
  segment:number;rows:number;n:number;first_step:number;last_step:number;
};
type AlignPreview = {
  format:"local-alignment-1";baseline:AlignSource;candidate:AlignSource;split:SeriesSplit;
  metric:SeriesMetric;direction:"candidate_minus_baseline";digest:string;
};
type AlignPoint<T=number> = {
  index:number;step:number;baseline:T|null;candidate:T|null;delta:number|null;
};
type AlignReference = {line:number;offset:number;length:number;value:number|null};
type AlignRow = AlignPoint<AlignReference>;
type AlignCursor = {after:number;from_step?:never}|{from_step:number;after?:never}|{from_step?:never;after?:never};
type AlignComparison = {
  total:number;n:number;baseline_only:number;candidate_only:number;neither:number;
  low:AlignPoint|null;high:AlignPoint|null;last:AlignPoint|null;
  sampling:"all"|"bucket_extrema";samples:AlignPoint[];evidence:string;
};
type AlignPage = LocalPage<AlignRow> & {preview:AlignPreview;comparison:AlignComparison};
type AlignExport = {evidence:string;directory:string;json:LocalExportFile;csv:LocalExportFile};
type LocalDecision = LocalRequest & {plan:string;digest:string;revision?:number};
type ServiceOperation = "pause"|"resume"|"drain"|"stop";
type ControllerMap = {
  health:[{},LocalHealth];
  diagnostics:[{},LocalDiagnostics];
  projects:[{},{projects:LocalProject[]}];
  register:[LocalRequest & {name:string},{project:LocalProject}];
  "race-preview":[RaceInput,{preview:RacePreview}];
  "race-start":[LocalRequest & RaceInput & {reviewed:string},{race:RaceReceipt}];
  "race-close":[LocalRequest & {race:string;revision:number},{race:RaceReceipt}];
  races:[LocalQuery & {project:string},LocalPage<RaceSummary>];
  race:[{race:string},{race:RaceDetail}];
  draft:[LocalRequest & LocalGrid,{plan:LocalPlan}];
  templates:[LocalQuery & {template?:string},LocalPage<GridTemplate>];
  "template-save":[GridSave,{template:GridTemplate}];
  "template-apply":[GridApply,{plan:LocalPlan & {template:GridReference}}];
  continuation:[LocalRequest & {task:string;epochs:number;priority?:number},{plan:LocalPlan}];
  plans:[LocalQuery & {plan?:string;review_state?:ReviewState},LocalPage<LocalPlan>];
  "review-request":[Required<LocalDecision> & {intent:ReviewIntent},{review:PlanReview}];
  "review-close":[Required<LocalDecision> & {decision:ReviewDecision;reason:ReviewReason},{review:PlanReview}];
  approve:[LocalDecision,{plan:LocalPlan}];
  enqueue:[LocalDecision,{tasks:LocalTask[]}];
  tasks:[LocalQuery & {plan?:string;state?:LocalTaskState;held?:true},LocalPage<LocalTask>];
  "plan-watch":[WatchScope,{watch:PlanWatch}];
  schedule:[LocalRequest & {task:string;revision:number;priority:number;held:boolean},{task:LocalTask}];
  task:[{task:string;after?:number;limit?:number},LocalTrace];
  cancel:[LocalRequest & {task:string},{task:LocalTask}];
  events:[{project?:string;after?:number;limit?:number;latest?:boolean;milestones?:boolean},LocalEvents];
  grants:[{limit?:number;before?:number},{grants:LocalGrant[];next?:number|null}];
  grant:[LocalGrantRequest,{grant:LocalGrant}];
  revoke:[LocalRequest & {grant:string},{grant:LocalGrant}];
  compare:[{tasks:string[]},{report:LocalComparison}];
  "report-save":[LocalRequest & {tasks:string[]},{report:LocalReport}];
  reports:[LocalQuery,LocalPage<LocalReport>];
  report:[{report:string},LocalArchive];
  "report-series":[{report:string;task:string;after?:number;limit?:number},LocalArchiveSeries];
  "report-paired":[LocalPairQuery,{paired:LocalPaired}];
  "report-screen":[ScreenQuery,{screen:Screening}];
  "report-export":[{report:string},LocalReportExport];
  "series-list":[{before?:number;limit?:number},SeriesListing];
  "file-preview-start":[PreviewInput,{id:string;chunk:number;seconds:number}];
  "file-preview-append":[{id:string;offset:number;data:string},{received:number;preview:PreviewResponse|null}];
  "file-preview-read":[{id:string;digest:string;part:PreviewPart;offset:number},
    {part:PreviewPart;offset:number;data:string;next:number|null}];
  "file-preview-drop":[{id:string},{closed:true}];
  "series-info":[{series:string},SeriesInfo];
  "series-data":[{series:string;after?:number;limit?:number},LocalPage<SeriesPoint>];
  "series-curve":[SeriesFilter & {series:string},{curve:SeriesCurve}];
  "series-source":[{series:string;offset:number},SeriesPart];
  "series-cohort":[{design:CohortDesign;reviewed?:string},{preview:CohortPreview}|CohortEvidence];
  "series-select":[{design:SelectionDesign;reviewed?:string},{preview:SelectionPreview}|SelectionEvidence];
  "series-compare":[AlignInput & ({reviewed?:never}|({reviewed:string;limit?:number} & AlignCursor)),
    {preview:AlignPreview}|AlignPage];
  "series-compare-export":[AlignInput & {reviewed:string;evidence:string},AlignExport];
  "series-create":[LocalRequest & SeriesFile,SeriesAck];
  "series-append":[SeriesUpdate & {offset:number;data:string},SeriesAck];
  "series-pause":[SeriesUpdate,SeriesAck];
  "series-resume":[SeriesUpdate,SeriesAck];
  "series-cancel":[SeriesUpdate,SeriesAck];
} & Record<ServiceOperation,[LocalRequest,{mode:ControllerMode}]>;
