import { useState, useEffect, useCallback } from 'react';
import { Icon, IconDuotone } from './FontAwesomeIcon';
import api, { errorMessage } from '../services/api';
import logger from '../services/logger';

const codeClasses = 'rounded-sm bg-blue-100 px-1 font-mono dark:bg-blue-900';

// webhookAddress: the address Jellyfin's Webhook plugin sends to. required: whether webhooks must carry a key.
const WebhookApiKeys = ({ webhookAddress, required = false }) => {
  const [apiKeys, setApiKeys] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [showKeyModal, setShowKeyModal] = useState(false);
  const [newKey, setNewKey] = useState(null);
  const [keyName, setKeyName] = useState('');
  const [keyDescription, setKeyDescription] = useState('');
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState(null);

  // Reads the keys; loading starts true for the first read, and refreshApiKeys sets it for a later one
  const fetchApiKeys = useCallback(
    () =>
      api
        .get('/api/webhook-keys', { quiet: true })
        .then(
          ({ data }) => setApiKeys(data.keys || []),
          (err) => {
            logger.error('Failed to fetch webhook keys', err);
            setError('The webhook keys could not be loaded.');
          },
        )
        .finally(() => setLoading(false)),
    [],
  );

  const refreshApiKeys = () => {
    setLoading(true);
    return fetchApiKeys();
  };

  useEffect(() => {
    fetchApiKeys();
  }, [fetchApiKeys]);

  const handleCreateKey = async () => {
    if (!keyName.trim()) {
      setError('Give the key a name.');
      return;
    }
    try {
      setCreating(true);
      setError(null);
      const { data } = await api.post('/api/webhook-keys', {
        name: keyName.trim(),
        description: keyDescription.trim(),
      }, { quiet: true });
      setNewKey(data.key);
      setShowCreateModal(false);
      setShowKeyModal(true);
      setKeyName('');
      setKeyDescription('');
      await refreshApiKeys();
    } catch (err) {
      logger.error('Failed to create a webhook key', err);
      setError(err.response ? errorMessage(err.response.data) : 'The key could not be created.');
    } finally {
      setCreating(false);
    }
  };

  const handleRevokeKey = async (keyId, name) => {
    if (!confirm(`Delete the key "${name}"? Webhooks that send it will be refused.`)) {
      return;
    }
    try {
      await api.delete(`/api/webhook-keys/${keyId}`, { quiet: true });
      await refreshApiKeys();
    } catch (err) {
      logger.error('Failed to delete a webhook key', err);
      alert('The key could not be deleted.');
    }
  };

  const copyToClipboard = async (text) => {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        alert('Copied.');
        return;
      }
      // Pages served over plain HTTP have no clipboard API: copy through a hidden text box instead
      const textArea = document.createElement('textarea');
      textArea.value = text;
      textArea.style.position = 'fixed';
      textArea.style.left = '-999999px';
      textArea.style.top = '-999999px';
      document.body.appendChild(textArea);
      textArea.focus();
      textArea.select();
      try {
        if (!document.execCommand('copy')) {
          throw new Error('Copy command failed');
        }
        alert('Copied.');
      } catch {
        prompt('Copy the key from here:', text);
      } finally {
        document.body.removeChild(textArea);
      }
    } catch (err) {
      logger.error('Failed to copy to the clipboard', err);
      prompt('Copy the key from here:', text);
    }
  };

  const formatDate = (dateString) => (dateString ? new Date(dateString).toLocaleString() : 'Never');

  if (loading) {
    return (
      <div className="flex h-32 items-center justify-center">
        <div className="h-8 w-8 animate-spin rounded-full border-b-2 border-purple-600"></div>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold text-gray-900 dark:text-white">Webhook keys</h3>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
            {required
              ? 'Jellyfin must send one of these keys with every webhook, or Jellynouncer refuses it.'
              : 'Webhook keys are not required now. Keys made here start to count when you turn on the setting above.'}
          </p>
        </div>
        <button
          onClick={() => setShowCreateModal(true)}
          className="flex items-center gap-2 rounded-md bg-purple-600 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-purple-700"
        >
          <Icon icon="plus" />
          Create a key
        </button>
      </div>

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 p-3 dark:border-red-800 dark:bg-red-900/20">
          <p className="text-sm text-red-800 dark:text-red-300">{error}</p>
        </div>
      )}

      {apiKeys.length === 0 ? (
        <div className="rounded-lg bg-gray-50 p-6 text-center dark:bg-gray-900/40">
          <IconDuotone icon="key" size="2x" className="mb-3 text-gray-400 dark:text-gray-500" />
          <p className="text-sm text-gray-600 dark:text-gray-400">No webhook keys yet.</p>
        </div>
      ) : (
        <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-gray-700">
          <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
            <thead className="bg-gray-50 dark:bg-gray-900">
              <tr>
                {['Name', 'Created', 'Last used', 'Webhooks'].map((heading) => (
                  <th key={heading} className="px-4 py-2 text-left text-xs font-medium text-gray-600 dark:text-gray-400">
                    {heading}
                  </th>
                ))}
                <th className="px-4 py-2"><span className="sr-only">Delete</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200 bg-white dark:divide-gray-700 dark:bg-gray-800">
              {apiKeys.map((key) => (
                <tr key={key.id}>
                  <td className="px-4 py-3 text-sm">
                    <div className="font-medium text-gray-900 dark:text-white">{key.name}</div>
                    {key.description && <div className="text-gray-600 dark:text-gray-400">{key.description}</div>}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-gray-400">
                    {formatDate(key.created_at)}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-gray-400">
                    {formatDate(key.last_used)}
                    {key.last_ip && <div className="text-xs">from {key.last_ip}</div>}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-sm text-gray-600 dark:text-gray-400">
                    {key.usage_count || 0}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3 text-right text-sm">
                    <button
                      onClick={() => handleRevokeKey(key.id, key.name)}
                      className="font-medium text-red-600 hover:text-red-800 dark:text-red-400 dark:hover:text-red-300"
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="rounded-lg border border-blue-200 bg-blue-50 p-4 dark:border-blue-800 dark:bg-blue-900/20">
        <h4 className="mb-2 flex items-center gap-2 text-sm font-semibold text-blue-900 dark:text-blue-300">
          <Icon icon="circle-info" />
          Setting up Jellyfin&apos;s Webhook plugin
        </h4>
        <ol className="ml-5 list-decimal space-y-2 text-sm text-blue-800 dark:text-blue-200">
          <li>In Jellyfin, open Dashboard, then Plugins, then Webhook.</li>
          <li>
            Choose Add Generic Destination, and enter the webhook address{' '}
            <code className={codeClasses}>{webhookAddress}</code>, as Jellyfin reaches this server.
          </li>
          <li>Under Notification Type, choose Item Added and Item Deleted.</li>
          <li>Under Item Type, choose each kind to announce: Movies, Episodes, Seasons, Series, Albums and Songs.</li>
          <li>Turn on Send All Properties (ignores template).</li>
          <li>
            When webhook keys are required: choose Add Request Header, with the name{' '}
            <code className={codeClasses}>Authorization</code> and the value{' '}
            <code className={codeClasses}>ApiKey</code> followed by a space and the key.
          </li>
        </ol>
      </div>

      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-lg bg-white p-6 dark:bg-gray-800">
            <h3 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">Create a webhook key</h3>
            <div className="space-y-4">
              <div>
                <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-300">Name</label>
                <input
                  type="text"
                  value={keyName}
                  onChange={(e) => setKeyName(e.target.value)}
                  placeholder="For example: Jellyfin server"
                  className="w-full rounded-md border-gray-300 bg-white text-gray-900 dark:border-gray-600 dark:bg-gray-700 dark:text-white"
                  autoFocus
                />
              </div>
              <div>
                <label className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-300">
                  Description (optional)
                </label>
                <input
                  type="text"
                  value={keyDescription}
                  onChange={(e) => setKeyDescription(e.target.value)}
                  className="w-full rounded-md border-gray-300 bg-white text-gray-900 dark:border-gray-600 dark:bg-gray-700 dark:text-white"
                />
              </div>
              {error && (
                <div className="rounded-md border border-red-200 bg-red-50 p-2 dark:border-red-800 dark:bg-red-900/20">
                  <p className="text-sm text-red-800 dark:text-red-300">{error}</p>
                </div>
              )}
            </div>
            <div className="mt-6 flex justify-end gap-3">
              <button
                onClick={() => {
                  setShowCreateModal(false);
                  setKeyName('');
                  setKeyDescription('');
                  setError(null);
                }}
                className="rounded-md px-4 py-2 text-gray-700 transition-colors hover:bg-gray-100 dark:text-gray-300 dark:hover:bg-gray-700"
                disabled={creating}
              >
                Cancel
              </button>
              <button
                onClick={handleCreateKey}
                className="flex items-center gap-2 rounded-md bg-purple-600 px-4 py-2 text-white transition-colors hover:bg-purple-700 disabled:cursor-not-allowed disabled:opacity-50"
                disabled={creating || !keyName.trim()}
              >
                <Icon icon="key" />
                {creating ? 'Creating' : 'Create key'}
              </button>
            </div>
          </div>
        </div>
      )}

      {showKeyModal && newKey && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-2xl rounded-lg bg-white p-6 dark:bg-gray-800">
            <h3 className="mb-4 text-lg font-semibold text-gray-900 dark:text-white">Key created</h3>
            <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-900/20">
              <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
                Copy the key now. It is not shown again.
              </p>
            </div>
            <p className="mb-2 text-sm text-gray-700 dark:text-gray-300">
              In Jellyfin&apos;s Webhook plugin, add a request header named{' '}
              <code className="font-mono">Authorization</code> with this value:
            </p>
            <div className="mb-4 flex items-center gap-2">
              <code className="flex-1 select-all rounded-md border border-gray-300 bg-white px-3 py-2 font-mono text-sm text-gray-900 dark:border-gray-600 dark:bg-gray-900 dark:text-white">
                ApiKey {newKey}
              </code>
              <button
                onClick={() => copyToClipboard(`ApiKey ${newKey}`)}
                className="rounded-md bg-gray-200 px-3 py-2 text-gray-700 transition-colors hover:bg-gray-300 dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600"
                title="Copy"
              >
                <Icon icon="copy" />
              </button>
            </div>
            <div className="flex justify-end">
              <button
                onClick={() => {
                  setShowKeyModal(false);
                  setNewKey(null);
                }}
                className="rounded-md bg-purple-600 px-4 py-2 text-white transition-colors hover:bg-purple-700"
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default WebhookApiKeys;
