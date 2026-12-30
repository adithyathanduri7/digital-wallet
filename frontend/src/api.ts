import type {
  Account,
  CreateAccountInput,
  CreateTransferInput,
  Health,
  LedgerLine,
  ReconciliationRun,
  Transfer,
} from './types';

const API_BASE = import.meta.env.VITE_API_BASE ?? '';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }
  if (!response.ok) {
    const message =
      typeof body === 'object' && body !== null && 'error' in body
        ? String((body as { error: { message?: string } }).error.message ?? response.statusText)
        : `Request failed (${response.status})`;
    throw new Error(message);
  }
  return body as T;
}

function jsonInit(method: string, body: unknown, headers?: Record<string, string>): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify(body),
  };
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return `wallet-${crypto.randomUUID()}`;
  }
  return `wallet-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export const api = {
  getHealth: () => request<Health>('/health'),
  getAccounts: () => request<Account[]>('/api/v1/accounts'),
  createAccount: (input: CreateAccountInput) =>
    request<Account>('/api/v1/accounts', jsonInit('POST', input)),
  getTransfers: () => request<Transfer[]>('/api/v1/transfers'),
  createTransfer: (input: CreateTransferInput, idempotencyKey: string) =>
    request<Transfer>('/api/v1/transfers', jsonInit('POST', input, { 'Idempotency-Key': idempotencyKey })),
  getLedger: (accountId: number) => request<LedgerLine[]>(`/api/v1/accounts/${accountId}/ledger`),
  runReconciliation: () => request<ReconciliationRun>('/api/v1/reconciliation', { method: 'POST' }),
  getReconciliations: () => request<ReconciliationRun[]>('/api/v1/reconciliation'),
};
