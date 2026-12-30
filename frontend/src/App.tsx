import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from './api';
import { AccountsPanel } from './components/AccountsPanel';
import { LedgerPanel } from './components/LedgerPanel';
import { ReconciliationPanel } from './components/ReconciliationPanel';
import { TransfersPanel } from './components/TransfersPanel';

export default function App() {
  const [selectedAccountId, setSelectedAccountId] = useState<number | null>(null);
  const health = useQuery({ queryKey: ['health'], queryFn: api.getHealth, refetchInterval: 15_000 });

  return (
    <div className="min-h-screen bg-slate-950">
      <header className="border-b border-slate-800 bg-slate-900/60">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-5">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-white">
              Digital Wallet <span className="text-indigo-400">&amp; Ledger</span>
            </h1>
            <p className="text-xs text-slate-400">
              Double-entry accounting · Decimal(20,4) · Idempotent transfers · HMAC webhooks
            </p>
          </div>
          <div className="flex items-center gap-3 text-xs">
            <span
              className={`inline-flex items-center gap-2 rounded-full px-3 py-1 font-medium ${
                health.data?.status === 'ok'
                  ? 'bg-emerald-950 text-emerald-300'
                  : 'bg-rose-950 text-rose-300'
              }`}
            >
              <span className="h-2 w-2 rounded-full bg-current" />
              {health.data?.status ?? 'connecting'} · db {health.data?.database ?? '…'} · rl{' '}
              {health.data?.redis ?? '…'}
            </span>
            <a className="text-indigo-400 hover:text-indigo-300" href="/docs" target="_blank" rel="noreferrer">
              API docs
            </a>
            <a className="text-indigo-400 hover:text-indigo-300" href="/metrics" target="_blank" rel="noreferrer">
              Metrics
            </a>
          </div>
        </div>
      </header>

      <main className="mx-auto grid max-w-7xl grid-cols-1 gap-5 p-6 lg:grid-cols-2">
        <AccountsPanel
          selectedAccountId={selectedAccountId}
          onSelectAccount={setSelectedAccountId}
        />
        <TransfersPanel />
        <LedgerPanel
          selectedAccountId={selectedAccountId}
          onSelectAccount={setSelectedAccountId}
        />
        <ReconciliationPanel />
      </main>
    </div>
  );
}
