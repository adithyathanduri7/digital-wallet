import { useQuery } from '@tanstack/react-query';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../api';
import { Panel } from './Panel';

interface LedgerPanelProps {
  selectedAccountId: number | null;
  onSelectAccount: (id: number) => void;
}

export function LedgerPanel({ selectedAccountId, onSelectAccount }: LedgerPanelProps) {
  const accounts = (useQuery({ queryKey: ['accounts'], queryFn: api.getAccounts }).data ?? []).filter(
    (a) => !a.is_system,
  );
  const accountId = selectedAccountId ?? accounts[0]?.id ?? null;

  const ledgerQuery = useQuery({
    queryKey: ['ledger', accountId],
    queryFn: () => api.getLedger(accountId!),
    enabled: accountId !== null,
  });
  const lines = ledgerQuery.data ?? [];
  const debits = lines
    .filter((l) => l.direction === 'debit')
    .reduce((sum, l) => sum + Number(l.amount), 0);
  const credits = lines
    .filter((l) => l.direction === 'credit')
    .reduce((sum, l) => sum + Number(l.amount), 0);
  const chartData = [
    { direction: 'Debit', amount: debits },
    { direction: 'Credit', amount: credits },
  ];

  return (
    <Panel
      title="Account Ledger"
      subtitle="Immutable debit / credit lines per journal entry"
      action={
        <select
          aria-label="Ledger account"
          className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
          value={accountId ?? ''}
          onChange={(e) => onSelectAccount(Number(e.target.value))}
        >
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} (#{a.id})
            </option>
          ))}
        </select>
      }
    >
      <div className="h-40 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis dataKey="direction" stroke="#94a3b8" fontSize={11} />
            <YAxis stroke="#94a3b8" fontSize={11} />
            <Tooltip
              contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }}
              formatter={(value) => Number(value).toFixed(4)}
            />
            <Bar dataKey="amount" fill="#38bdf8" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="max-h-64 overflow-auto rounded-lg border border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-slate-800/90 text-slate-400">
            <tr>
              <th className="px-3 py-2">Entry</th>
              <th className="px-3 py-2">Direction</th>
              <th className="px-3 py-2 text-right">Amount</th>
              <th className="px-3 py-2">Reference</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.id} className="border-t border-slate-800">
                <td className="px-3 py-2 font-mono text-slate-400">#{line.journal_entry_id}</td>
                <td className="px-3 py-2">
                  <span
                    className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                      line.direction === 'credit'
                        ? 'bg-emerald-950 text-emerald-300'
                        : 'bg-rose-950 text-rose-300'
                    }`}
                  >
                    {line.direction}
                  </span>
                </td>
                <td className="px-3 py-2 text-right font-mono text-slate-100">{line.amount}</td>
                <td className="px-3 py-2 font-mono text-[10px] text-slate-500">{line.reference}</td>
              </tr>
            ))}
            {lines.length === 0 && (
              <tr>
                <td colSpan={4} className="px-3 py-6 text-center text-slate-500">
                  No ledger lines for this account.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
