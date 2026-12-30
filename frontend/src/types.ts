export interface Account {
  id: number;
  name: string;
  account_number: string;
  currency: string;
  balance: string;
  is_active: boolean;
  is_system: boolean;
  created_at: string;
}

export interface Transfer {
  id: number;
  source_account_id: number;
  destination_account_id: number;
  amount: string;
  currency: string;
  status: string;
  description: string | null;
  idempotency_key: string | null;
  journal_entry_id: number | null;
  created_at: string;
}

export interface LedgerLine {
  id: number;
  journal_entry_id: number;
  account_id: number;
  direction: 'debit' | 'credit';
  amount: string;
  reference: string;
  description: string | null;
  created_at: string;
}

export interface ReconciliationDiscrepancy {
  account_id: number;
  account_number: string;
  expected_balance: string;
  cached_balance: string;
  difference: string;
}

export interface ReconciliationRun {
  id: number;
  status: string;
  accounts_checked: number;
  discrepancy_count: number;
  total_discrepancy: string;
  discrepancies: ReconciliationDiscrepancy[];
  started_at: string;
  finished_at: string | null;
}

export interface Health {
  status: string;
  database: string;
  redis: string;
}

export interface CreateAccountInput {
  name: string;
  account_number?: string;
  currency: string;
  initial_balance: string;
}

export interface CreateTransferInput {
  source_account_id: number;
  destination_account_id: number;
  amount: string;
  currency: string;
  description?: string;
}
