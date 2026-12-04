import { useCallback, useEffect, useState } from 'react'
import api, { errorMessage } from '../services/api'

const inputClasses = 'w-full rounded-md border-gray-300 bg-white text-gray-900 dark:border-gray-600 dark:bg-gray-700 dark:text-white'
const primaryButton = 'rounded-md bg-purple-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-purple-700 disabled:opacity-50'
const removeButton = 'rounded-md bg-red-600 px-3 py-1 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50'
const secondaryButton = 'rounded-md border border-gray-300 px-3 py-1 text-sm text-gray-700 dark:border-gray-600 dark:text-gray-200'

// The web interface's accounts, each with its kind, a form to add one and a button to remove one. The server keeps
// the last admin and refuses changes from a view-only account; this section sits in the tab's fieldset, which turns
// its fields and buttons off for one.
export default function Accounts() {
  const [accounts, setAccounts] = useState([])
  const [error, setError] = useState(null)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [isAdmin, setIsAdmin] = useState(false)
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(null)

  const fetchAccounts = useCallback(() => api.get('/api/auth/accounts', { quiet: true })
    .then((response) => {
      setAccounts(response.data.accounts)
      setError(null)
    })
    .catch((failure) => setError(errorMessage(failure.response?.data))), [])

  useEffect(() => {
    fetchAccounts()
  }, [fetchAccounts])

  const addAccount = (event) => {
    event.preventDefault()
    setBusy(true)
    api.post('/api/auth/register', { username, password, is_admin: isAdmin })
      .then(() => {
        setUsername('')
        setPassword('')
        setIsAdmin(false)
        return fetchAccounts()
      })
      .catch((failure) => setError(errorMessage(failure.response?.data)))
      .finally(() => setBusy(false))
  }

  const removeAccount = (id) => {
    setBusy(true)
    api.delete(`/api/auth/accounts/${id}`)
      .then(() => {
        setConfirming(null)
        return fetchAccounts()
      })
      .catch((failure) => setError(errorMessage(failure.response?.data)))
      .finally(() => setBusy(false))
  }

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-base font-semibold text-gray-900 dark:text-white">Accounts</h3>
        <p className="text-sm text-gray-600 dark:text-gray-400">
          An admin can change everything. A view-only account can open every page but change nothing.
        </p>
      </div>

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300">
          {error}
        </div>
      )}

      {accounts.length === 0 ? (
        <p className="text-sm text-gray-600 dark:text-gray-400">No accounts yet. Turning sign-in on makes the first one.</p>
      ) : (
        <ul className="divide-y divide-gray-200 rounded-md border border-gray-200 dark:divide-gray-700 dark:border-gray-700">
          {accounts.map((account) => (
            <li key={account.id} className="flex items-center justify-between gap-4 px-4 py-2">
              <div>
                <span className="font-medium text-gray-900 dark:text-white">{account.username}</span>
                <span className="ml-2 text-sm text-gray-600 dark:text-gray-400">{account.is_admin ? 'Admin' : 'View only'}</span>
              </div>
              {confirming === account.id ? (
                <div className="flex gap-2">
                  <button type="button" onClick={() => removeAccount(account.id)} disabled={busy} className={removeButton}>
                    Remove {account.username}
                  </button>
                  <button type="button" onClick={() => setConfirming(null)} className={secondaryButton}>Keep</button>
                </div>
              ) : (
                <button type="button" onClick={() => setConfirming(account.id)} disabled={busy} className={secondaryButton}>
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      <form onSubmit={addAccount} className="grid grid-cols-1 gap-3 md:grid-cols-4 md:items-end">
        <label className="text-sm text-gray-700 dark:text-gray-300">
          Name
          <input value={username} onChange={(event) => setUsername(event.target.value)} required minLength={3}
            maxLength={50} autoComplete="off" className={inputClasses} />
        </label>
        <label className="text-sm text-gray-700 dark:text-gray-300">
          Password
          <input type="password" value={password} onChange={(event) => setPassword(event.target.value)} required
            minLength={8} autoComplete="new-password" className={inputClasses} />
        </label>
        <label className="text-sm text-gray-700 dark:text-gray-300">
          Kind
          <select value={isAdmin ? 'admin' : 'view'} onChange={(event) => setIsAdmin(event.target.value === 'admin')}
            className={inputClasses}>
            <option value="view">View only</option>
            <option value="admin">Admin</option>
          </select>
        </label>
        <button type="submit" disabled={busy} className={primaryButton}>Add the account</button>
      </form>
    </div>
  )
}
