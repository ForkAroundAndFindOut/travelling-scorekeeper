import { apiBase } from './hosting';
export interface ApiProblem {
  code: string;
  message: string;
  details?: unknown;
}

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly problem: ApiProblem) {
    super(problem.message);
  }
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers);
  headers.set('Accept', 'application/json');
  if (options?.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const response = await fetch(`${apiBase}${path}`, { ...options, headers, cache: 'no-store' });
  if (!response.ok) {
    const problem = await response.json().catch(() => null) as ApiProblem | null;
    throw new ApiError(response.status, problem ?? { code: 'API_FAILURE', message: 'The server could not complete the request.' });
  }
  if (response.status === 204) return undefined as T;
  return await response.json() as T;
}
