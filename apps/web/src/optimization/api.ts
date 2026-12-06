import type {
  AssignmentRef, OptimizationJob, OptimizationRequest, OptimizationResult, Point,
} from "../../../../contracts/v1/types";
import { api } from "../api";

export type Preset = keyof OptimizationJob["presetResults"];
export type SubmitRequest = OptimizationRequest & { expectedExpenseVersion?: string };

export interface OverlayLocation {
  id: string;
  coordinateVersion: number | null;
  point: Point;
  ephemeral: boolean;
}

export interface OverlayLeg {
  fromLocation: OverlayLocation;
  toLocation: OverlayLocation;
  fixedId: string | null;
  networkVersion: string;
}

export interface RouteDetails {
  legs: OverlayLeg[];
  projected: boolean;
  confirmedAssignments: number;
  projectedAssignments: number;
  driveSeconds: number;
  distanceMeters: number;
  lowSlackConnections: number;
  preferredStopCount: number;
  corridorKnown: boolean;
}

export interface ResultGroup {
  preset: Preset;
  resultIds: string[];
  opportunityFloor: number;
  relaxedFloor: boolean;
}

export interface OptimizationResponse extends OptimizationJob {
  routeDetails: Record<string, RouteDetails>;
  search: {
    groups: ResultGroup[];
    expansions: number;
    eligibleCandidates: number;
    admittedCandidates: number;
    feasibleRoutesFound: number;
    incompleteRoutesFound: number;
    draft: { draftId: string; version: number } | null;
  } | null;
  failureCode: string | null;
}

export interface ResultSelection {
  jobId: string;
  resultId: string;
  snapshotId: string;
  originatingDraft: NonNullable<OptimizationResponse["search"]>["draft"];
}

export interface RouteOverlay extends ResultSelection {
  orderedRefs: AssignmentRef[];
  terminalRegion: string;
  legs: OverlayLeg[];
  networkVersion: string;
}

export function selectResult(job: OptimizationResponse, result: OptimizationResult): ResultSelection {
  return {
    jobId: job.id,
    resultId: result.id,
    snapshotId: job.snapshot.dependencyFingerprint,
    originatingDraft: job.search?.draft ?? null,
  };
}

export function routeOverlay(job: OptimizationResponse, result: OptimizationResult): RouteOverlay {
  const networkVersion = job.snapshot.networkVersion;
  return {
    ...selectResult(job, result),
    orderedRefs: result.orderedRefs,
    terminalRegion: result.terminalRegion,
    legs: job.routeDetails[result.id].legs.filter((leg) => leg.networkVersion === networkVersion),
    networkVersion,
  };
}

type JobRequest = (path: string, options?: RequestInit) => Promise<OptimizationResponse>;

export function createOptimizationClient(request: JobRequest = api) {
  const jobs = "/optimization/jobs";
  async function submit(input: SubmitRequest, signal?: AbortSignal) {
    return request(jobs, {
      method: "POST",
      body: JSON.stringify(input),
      signal,
    });
  }
  return {
    submit,
    get(jobId: string, signal?: AbortSignal) {
      return request(`${jobs}/${encodeURIComponent(jobId)}`, { signal });
    },
    async afterExpenseSave(previous: SubmitRequest, savedVersion: string, newIdempotencyKey: string, signal?: AbortSignal) {
      if (!savedVersion || !newIdempotencyKey || previous.idempotencyKey === newIdempotencyKey) {
        throw new Error("Refreshing a comparison requires the saved expense version and a new idempotency key.");
      }
      return submit({ ...previous, expectedExpenseVersion: savedVersion, idempotencyKey: newIdempotencyKey }, signal);
    },
  };
}
