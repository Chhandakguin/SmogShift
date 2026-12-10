const BASE = (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_BASE ?? "";

export class ApiError extends Error {
    constructor(public status: number, message: string) { super(message); }
}

async function req<T>(token: string, path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${BASE}${path}`, {
        ...init,
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(init?.headers ?? {}) },
    });
    const text = await res.text();
    let body: unknown = null;
    try { body = text ? JSON.parse(text) : null; } catch { body = text; }
    if (res.ok && (body === null || typeof body !== "object")) {
        throw new ApiError(res.status, `Unexpected non-JSON response from ${path} (status ${res.status}); check VITE_API_BASE / dev proxy`);
    }
    if (!res.ok) {
        const detail = (body as { detail?: string; message?: string })?.detail ?? (body as { message?: string })?.message ?? text ?? res.statusText;
        throw new ApiError(res.status, `${res.status}: ${detail}`);
    }
    return body as T;
}

export interface Health { status: string;[k: string]: unknown }
export interface SnapshotResponse { snapshot_id: string; content_sha256?: string; request_hash?: string; validation_status?: string; simulation_only?: boolean; hypothetical?: boolean }
export interface JobResponse { job_id: string; operation: string; status: string; attempts?: number; error_code?: string | null; result_run_id?: string | null; result?: unknown; solver_statuses?: string[] }
export interface Candidate { candidate_id?: string; metrics?: Record<string, number>; exposure_scaled?: Record<string, Record<string, number>>; selected_tasks?: string[]; actual_pay_paise?: Record<string, number>; capped_pay_paise?: Record<string, number>;[k: string]: unknown }
export interface PlanResponse { plan_id: string; run_id: string; pareto_status?: string; validation_status?: string; approval_eligible?: boolean; candidate?: Candidate }
export interface ValidationResponse { plan_id: string; valid: boolean; violations: string[]; simulation_only?: boolean }
export interface Identity { actor_id: string; organization_id: string; roles: string[] }
export interface CopilotResponse { status: string; mode: string; explanation?: string; simulation_only?: boolean; [k: string]: unknown }
export interface WageResponse { plan_id: string; bpr_pct?: number; wpr_pct?: number; projected_only?: boolean; projections?: unknown[] }

export const api = {
    health: () => req<Health>("", "/health"),
    identity: async (t: string): Promise<Identity> => {
        const body = await req<Identity>(t, "/identity/profile");
        if (!body || typeof body.actor_id !== "string" || typeof body.organization_id !== "string" || !Array.isArray(body.roles)) {
            throw new ApiError(502, "Identity response contract mismatch: expected actor_id, organization_id and roles[]");
        }
        return body;
    },
    copilot: (t: string, body: unknown) => req<CopilotResponse>(t, "/copilot/message", { method: "POST", body: JSON.stringify(body) }),
    createSnapshot: (t: string, body: unknown) => req<SnapshotResponse>(t, "/planning/snapshots", { method: "POST", body: JSON.stringify(body) }),
    getSnapshot: (t: string, id: string) => req<SnapshotResponse>(t, `/planning/snapshots/${encodeURIComponent(id)}`),
    createRun: (t: string, snapshotId: string) => req<JobResponse>(t, "/planning/runs", { method: "POST", body: JSON.stringify({ snapshot_id: snapshotId }) }),
    getJob: (t: string, id: string) => req<JobResponse>(t, `/planning/runs/${encodeURIComponent(id)}`),
    cancelJob: (t: string, id: string) => req<JobResponse>(t, `/planning/runs/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
    getPlans: (t: string, id: string) => req<{ job_id: string; plans: PlanResponse[] }>(t, `/planning/runs/${encodeURIComponent(id)}/plans`),
    validatePlan: (t: string, id: string) => req<ValidationResponse>(t, `/plans/${encodeURIComponent(id)}/validate`, { method: "POST" }),
    wages: (t: string, id: string) => req<WageResponse>(t, `/plans/${encodeURIComponent(id)}/wageshield`),
    approvePlan: (t: string, id: string, body: unknown) => req<unknown>(t, `/plans/${encodeURIComponent(id)}/approve`, { method: "POST", body: JSON.stringify(body) }),
    evaluateIntervention: (t: string, body: unknown) => req<unknown>(t, "/interventions/evaluate", { method: "POST", body: JSON.stringify(body) }),
    validateImport: (t: string, body: unknown) => req<unknown>(t, "/imports/validate", { method: "POST", body: JSON.stringify(body) }),
    regulatoryEvidence: (t: string) => req<unknown>(t, "/regulations/evidence"),
    refreshRegulations: (t: string, body: unknown) => req<unknown>(t, "/regulations/refresh", { method: "POST", body: JSON.stringify(body) }),
    submitReview: (t: string, body: unknown) => req<unknown>(t, "/regulations/reviews", { method: "POST", body: JSON.stringify(body) }),
};
