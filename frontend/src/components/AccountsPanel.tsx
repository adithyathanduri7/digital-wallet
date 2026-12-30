import { useState } from 'react';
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
import type { Account } from '../types';
import { Panel } from './Panel';

interface AccountsPanelProps {
  selectedAccountId: number | null;
  onSelectAccount: (id: number) => void;
}

export function AccountsPanel({ selectedAccountId, onSelectAccount }: AccountsPanelProps) {
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [accountNumber, setAccountNumber] = useState('');
  const [currency, setCurrency] = useState('USD');
  const [initialBalance, setInitialBalance] = useState('0.0000');
  const [error, setError] = useState<string | null>(null);

  const accountsQuery = useQuery({ queryKey: ['accounts'], queryFn: api.getAccounts });
  const accounts = accountsQuery.data ?? [];

  const createMutation = useMutation({
    mutationFn: api.createAccount,
    onSuccess: () => {
      setError(null);
      setName('');
      setAccountNumber('');
      setInitialBalance('0.0000');
      queryClient.invalidateQueries({ queryKey: ['accounts'] });
      queryClient.invalidateQueries({ queryKey: ['reconciliation'] });
    },
    onError: (err: Error) => setError(err.message),
  });

  const userAccounts = accounts.filter((account) => !account.is_system);
  const chartData = userAccounts.map((account) => ({
    name: account.name,
    balance: Number(account.balance),
  }));
  const totalBalance = userAccounts.reduce((sum, a) => sum + Number(a.balance), 0);

  return (
    <Panel
      title="Accounts"
      subtitle="Cached balances backed by double-entry ledger lines"
      action={
        <span className="rounded-md bg-slate-800 px-2.5 py-1 font-mono text-xs text-indigo-300">
          Total {totalBalance.toFixed(4)}
        </span>
      }
    >
      <form
        className="grid grid-cols-1 gap-3 sm:grid-cols-2"
        onSubmit={(event) => {
          event.preventDefault();
          createMutation.mutate({
            name,
            account_number: accountNumber.trim() || undefined,
            currency,
            initial_balance: initialBalance,
          });
        }}
      >
        <div>
          <label className="label" htmlFor="account-name">Account name</label>
          <input
            id="account-name"
            className="field"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Merchant Wallet"
            required
          />
        </div>
        <div>
          <label className="label" htmlFor="account-number">Account number (optional)</label>
          <input
            id="account-number"
            className="field"
            value={accountNumber}
            onChange={(e) => setAccountNumber(e.target.value)}
            placeholder="auto-generated"
          />
        </div>
        <div>
          <label className="label" htmlFor="account-currency">Currency</label>
          <input
            id="account-currency"
            className="field uppercase"
            value={currency}
            onChange={(e) => setCurrency(e.target.value.toUpperCase())}
            maxLength={3}
            pattern="[A-Z]{3}"
            required
          />
        </div>
        <div>
          <label className="label" htmlFor="account-initial">Opening balance (decimal)</label>
          <input
            id="account-initial"
            className="field font-mono"
            value={initialBalance}
            onChange={(e) => setInitialBalance(e.target.value)}
            placeholder="0.0000"
            required
          />
        </div>
        <div className="sm:col-span-2">
          <button className="btn" type="submit" disabled={createMutation.isPending}>
            {createMutation.isPending ? 'Creating…' : 'Create account'}
          </button>
          {error && <p className="mt-2 text-xs text-rose-400">{error}</p>}
        </div>
      </form>

      <div className="h-52 w-full">
        {chartData.length > 0 ? (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
              <YAxis stroke="#94a3b8" fontSize={11} />
              <Tooltip
                contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: 12 }}
                formatter={(value) => Number(value).toFixed(4)}
              />
              <Bar dataKey="balance" fill="#6366f1" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        ) : (
          <p className="py-12 text-center text-xs text-slate-500">Create an account to see balances.</p>
        )}
      </div>

      <div className="max-h-64 overflow-auto rounded-lg border border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-slate-800/90 text-slate-400">
            <tr>
              <th className="px-3 py-2">ID</th>
              <th className="px-3 py-2">Account</th>
              <th className="px-3 py-2 text-right">Balance</th>
              <th className="px-3 py-2">Currency</th>
            </tr>
          </thead>
          <tbody>
            {accounts.map((account: Account) => (
              <tr
                key={account.id}
                onClick={() => onSelectAccount(account.id)}
                className={`cursor-pointer border-t border-slate-800 hover:bg-slate-800/50 ${
                  selectedAccountId === account.id ? 'bg-indigo-950/40' : ''
                }`}
              >
                <td className="px-3 py-2 font-mono text-slate-400">{account.id}</td>
                <td className="px-3 py-2">
                  <div className="font-medium text-slate-100">{account.name}</div>
                  <div className="font-mono text-[10px] text-slate-500">{account.account_number}</div>
                </td>
                <td className="px-3 py-2 text-right font-mono text-emerald-300">{account.balance}</td>
                <td className="px-3 py-2 text-slate-400">{account.currency}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
