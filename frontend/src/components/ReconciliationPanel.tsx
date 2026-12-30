import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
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

export function ReconciliationPanel() {
  const queryClient = useQueryClient();
  const runsQuery = useQuery({ queryKey: ['reconciliation'], queryFn: api.getReconciliations });
  const runs = runsQuery.data ?? [];
  const latest = runs[0];

  const mutation = useMutation({
    mutationFn: api.runReconciliation,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['reconciliation'] });
      queryClient.invalidateQueries({ queryKey: ['accounts'] });
    },
  });

  const chartData = [...runs]
    .reverse()
    .slice(-10)
    .map((run) => ({ run: `#${run.id}`, discrepancy: Number(run.total_discrepancy) }));

  return (
    <Panel
      title="Reconciliation"
      subtitle="Recompute cached balances from ledger_lines and report drift"
      action={
        <button className="btn" type="button" onClick={() => mutation.mutate()} disabled={mutation.isPending}>
          {mutation.isPending ? 'Checking…' : 'Run reconciliation'}
        </button>
      }
    >
      {mutation.isError && (
        <p className="text-xs text-rose-400">{(mutation.error as Error).message}</p>
      )}
      {latest && (
        <div className="grid grid-cols-3 gap-3">
          <div className="rounded-lg bg-slate-950 p-3">
            <div className="text-[10px] uppercase text-slate-500">Accounts checked</div>
            <div className="mt-1 font-mono text-lg text-slate-100">{latest.accounts_checked}</div>
          </div>
          <div className="rounded-lg bg-slate-950 p-3">
            <div className="text-[10px] uppercase text-slate-500">Discrepancies</div>
            <div
              className={`mt-1 font-mono text-lg ${
                latest.discrepancy_count === 0 ? 'text-emerald-400' : 'text-rose-400'
              }`}
            >
              {latest.discrepancy_count}
            </div>
          </div>
          <div className="rounded-lg bg-slate-950 p-3">
            <div className="text-[10px] uppercase text-slate-500">Total drift</div>
            <div className="mt-1 font-mono text-lg text-amber-300">{latest.total_discrepancy}</div>
          </div>
        </div>
      )}

      <div className="h-40 w-full">
        {chartData.length > 0 ? (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="run" stroke="#94a3b8" fontSize={11} />
              <YAxis stroke="#94a3b8" fontSize={11} />
              <Tooltip
                contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }}
                formatter={(value) => Number(value).toFixed(4)}
              />
              <Bar dataKey="discrepancy" fill="#f59e0b" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <p className="py-12 text-center text-xs text-slate-500">No reconciliation runs yet.</p>
        )}
      </div>

      {latest && latest.discrepancies.length > 0 && (
        <div className="max-h-40 overflow-auto rounded-lg border border-rose-900/50">
          <table className="w-full text-left text-xs">
            <thead className="bg-rose-950/60 text-rose-200">
              <tr>
                <th className="px-3 py-2">Account</th>
                <th className="px-3 py-2 text-right">Expected</th>
                <th className="px-3 py-2 text-right">Cached</th>
                <th className="px-3 py-2 text-right">Difference</th>
              </tr>
            </thead>
            <tbody>
              {latest.discrepancies.map((d) => (
                <tr key={d.account_id} className="border-t border-slate-800 font-mono">
                  <td className="px-3 py-2">{d.account_number}</td>
                  <td className="px-3 py-2 text-right">{d.expected_balance}</td>
                  <td className="px-3 py-2 text-right">{d.cached_balance}</td>
                  <td className="px-3 py-2 text-right text-rose-400">{d.difference}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
