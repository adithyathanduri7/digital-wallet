import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, newIdempotencyKey } from '../api';
import { Panel } from './Panel';

export function TransfersPanel() {
  const queryClient = useQueryClient();
  const accountsQuery = useQuery({ queryKey: ['accounts'], queryFn: api.getAccounts });
  const transfersQuery = useQuery({ queryKey: ['transfers'], queryFn: api.getTransfers });

  const accounts = (accountsQuery.data ?? []).filter((account) => !account.is_system);
  const [sourceId, setSourceId] = useState<number | ''>('');
  const [destinationId, setDestinationId] = useState<number | ''>('');
  const [amount, setAmount] = useState('10.0000');
  const [description, setDescription] = useState('');
  const [idempotencyKey, setIdempotencyKey] = useState(() => newIdempotencyKey());
  const [error, setError] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<string | null>(null);

  useEffect(() => {
    if (accounts.length >= 2 && sourceId === '' && destinationId === '') {
      setSourceId(accounts[0].id);
      setDestinationId(accounts[1].id);
    }
  }, [accounts, sourceId, destinationId]);

  const source = accounts.find((a) => a.id === sourceId);

  const mutation = useMutation({
    mutationFn: () => {
      if (sourceId === '' || destinationId === '') throw new Error('Select two accounts');
      return api.createTransfer(
        {
          source_account_id: Number(sourceId),
          destination_account_id: Number(destinationId),
          amount,
          currency: source?.currency ?? 'USD',
          description: description.trim() || undefined,
        },
        idempotencyKey,
      );
    },
    onSuccess: (transfer) => {
      setError(null);
      setLastResult(`Transfer #${transfer.id} posted (${transfer.amount} ${transfer.currency})`);
      setIdempotencyKey(newIdempotencyKey());
      setDescription('');
      queryClient.invalidateQueries({ queryKey: ['accounts'] });
      queryClient.invalidateQueries({ queryKey: ['transfers'] });
      queryClient.invalidateQueries({ queryKey: ['ledger'] });
      queryClient.invalidateQueries({ queryKey: ['reconciliation'] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const nameOf = (id: number) => accounts.find((a) => a.id === id)?.name ?? `#${id}`;

  return (
    <Panel
      title="Transfers"
      subtitle="Balanced double-entry postings with Idempotency-Key protection"
      action={
        <button className="btn-secondary" type="button" onClick={() => setIdempotencyKey(newIdempotencyKey())}>
          New key
        </button>
      }
    >
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          mutation.mutate();
        }}
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="source-account">Debit (source)</label>
            <select
              id="source-account"
              className="field"
              value={sourceId}
              onChange={(e) => setSourceId(Number(e.target.value))}
            >
              <option value="">Select account…</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.balance} {a.currency})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="dest-account">Credit (destination)</label>
            <select
              id="dest-account"
              className="field"
              value={destinationId}
              onChange={(e) => setDestinationId(Number(e.target.value))}
            >
              <option value="">Select account…</option>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.balance} {a.currency})
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="transfer-amount">Amount (4 dp, no floats)</label>
            <input
              id="transfer-amount"
              className="field font-mono"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              placeholder="10.0000"
              required
            />
          </div>
          <div>
            <label className="label" htmlFor="transfer-description">Description</label>
            <input
              id="transfer-description"
              className="field"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Invoice #123"
            />
          </div>
        </div>
        <div>
          <label className="label" htmlFor="idempotency-key">Idempotency-Key (reused on retry)</label>
          <input
            id="idempotency-key"
            className="field font-mono text-xs"
            value={idempotencyKey}
            onChange={(e) => setIdempotencyKey(e.target.value)}
            required
          />
        </div>
        <button
          className="btn"
          type="submit"
          disabled={mutation.isPending || sourceId === '' || destinationId === ''}
        >
          {mutation.isPending ? 'Posting…' : 'Post transfer'}
        </button>
        {error && <p className="text-xs text-rose-400">{error} — retry with the same key when safe.</p>}
        {lastResult && <p className="text-xs text-emerald-400">{lastResult}</p>}
      </form>

      <div className="max-h-56 overflow-auto rounded-lg border border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-slate-800/90 text-slate-400">
            <tr>
              <th className="px-3 py-2">#</th>
              <th className="px-3 py-2">Route</th>
              <th className="px-3 py-2 text-right">Amount</th>
              <th className="px-3 py-2">Status</th>
            </tr>
          </thead>
          <tbody>
            {(transfersQuery.data ?? []).map((transfer) => (
              <tr key={transfer.id} className="border-t border-slate-800">
                <td className="px-3 py-2 font-mono text-slate-400">{transfer.id}</td>
                <td className="px-3 py-2">
                  {nameOf(transfer.source_account_id)} → {nameOf(transfer.destination_account_id)}
                </td>
                <td className="px-3 py-2 text-right font-mono text-amber-300">{transfer.amount}</td>
                <td className="px-3 py-2 text-emerald-400">{transfer.status}</td>
              </tr>
            ))}
            {(transfersQuery.data ?? []).length === 0 && (
              <tr>
                <td colSpan={4} className="px-3 py-6 text-center text-slate-500">
                  No transfers yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
