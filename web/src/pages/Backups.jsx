import { useState, useEffect, useCallback } from 'react'
import withLifecycleLogging from '../utils/withLifecycleLogging'
import { apiService, errorMessage } from '../services/api'
import logger from '../services/logger'
import { useAuthStore } from '../stores/authStore'
import { CheckboxField, NumberField, SelectField, fieldClasses } from '../components/ConfigFields'

// The message for a failed request: the server's explanation when there is one
const failure = (error) => (error.response ? errorMessage(error.response.data) : error.message)

const KINDS = {
  manual: 'Made from this page',
  auto: 'Scheduled',
  'pre-upgrade': 'Before an upgrade',
  'pre-restore': 'Before a restore',
  test: 'Test',
}

const COMPONENTS = [
  ['config', 'backup_config', 'Settings (config.json)'],
  ['database', 'backup_database', 'Databases'],
  ['templates', 'backup_templates', 'Message templates'],
  ['ssl', 'backup_ssl', 'HTTPS certificates'],
  ['logs', 'backup_logs', 'Log files'],
]

const SCHEDULES = [
  ['disabled', 'Never'],
  ['hourly', 'Every hour'],
  ['daily', 'Every day'],
  ['weekly', 'Every week'],
]

const panel = 'rounded-lg border border-gray-200 bg-white p-6 shadow-xs dark:border-gray-700 dark:bg-gray-800'
const heading = 'text-lg font-semibold text-gray-900 dark:text-white'
const muted = 'text-sm text-gray-600 dark:text-gray-400'
const primaryButton = 'rounded-md bg-purple-600 px-4 py-2 text-sm font-medium text-white hover:bg-purple-700 disabled:opacity-50'
const secondaryButton =
  'rounded-md border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50 ' +
  'dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200 dark:hover:bg-gray-600'

function Backups() {
  const [loading, setLoading] = useState(true)
  // A view-only account sees the backups and their settings but cannot make, restore, delete or change them
  const canChange = useAuthStore((state) => state.canChange)
  const [saving, setSaving] = useState(false)
  const [backupStatus, setBackupStatus] = useState(null)
  const [backupList, setBackupList] = useState([])
  const [config, setConfig] = useState({})
  const [overrides, setOverrides] = useState({})
  const [selectedBackup, setSelectedBackup] = useState(null)
  const [restoreComponents, setRestoreComponents] = useState({
    config: true,
    database: true,
    templates: true,
    ssl: false,
    logs: false,
  })
  const [activeTab, setActiveTab] = useState('status')
  const [createDescription, setCreateDescription] = useState('')
  const [message, setMessage] = useState(null)

  // Reads the backup status, the list and the environment's overrides; loading starts true for the first read, and
  // refreshBackupData sets it for a later one
  const fetchBackupData = useCallback(
    () =>
      Promise.all([
        apiService.get('/backup/status', { quiet: true }),
        apiService.get('/backup/list', { quiet: true }),
        apiService.getConfigEnvironment(),
      ])
        .then(
          ([statusResponse, listResponse, environmentResponse]) => {
            setBackupStatus(statusResponse.data)
            setConfig(statusResponse.data.config || {})
            setBackupList(listResponse.data.backups || [])
            setOverrides(environmentResponse.data?.overrides || {})
          },
          (error) => {
            logger.error('Failed to fetch backup data:', error)
            setMessage({ tone: 'error', text: `The backups could not be loaded: ${failure(error)}` })
          },
        )
        .finally(() => setLoading(false)),
    [],
  )

  const refreshBackupData = () => {
    setLoading(true)
    return fetchBackupData()
  }

  useEffect(() => {
    fetchBackupData()
  }, [fetchBackupData])

  const report = (tone, text) => setMessage({ tone, text })

  const handleConfigChange = (field, value) => {
    setConfig((previous) => ({ ...previous, [field]: value }))
  }

  const saveConfig = async () => {
    try {
      setSaving(true)
      await apiService.put('/backup/config', config, { quiet: true })
      report('success', 'Backup settings saved.')
      await refreshBackupData()
    } catch (error) {
      logger.error('Failed to save backup configuration:', error)
      report('error', `The backup settings were not saved: ${failure(error)}`)
    } finally {
      setSaving(false)
    }
  }

  const createBackup = async () => {
    try {
      setSaving(true)
      const formData = new FormData()
      formData.append('description', createDescription.trim() || 'Made from the Backups page')
      const response = await apiService.post('/backup/create', formData, {
        quiet: true,
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      report('success', `Backup made: ${response.data.backup.filename}`)
      setCreateDescription('')
      await refreshBackupData()
    } catch (error) {
      logger.error('Failed to create backup:', error)
      report('error', `The backup was not made: ${failure(error)}`)
    } finally {
      setSaving(false)
    }
  }

  const restoreBackup = async () => {
    if (!selectedBackup) {
      report('error', 'Choose a backup to restore.')
      return
    }
    if (!confirm(`Restore ${selectedBackup}? The parts you chose are replaced with the backup's copies.`)) {
      return
    }
    try {
      setSaving(true)
      const components = Object.keys(restoreComponents).filter((key) => restoreComponents[key])
      await apiService.post(`/backup/restore/${selectedBackup}`, null, { quiet: true, params: { components } })
      report('success', 'Backup restored. Restart Jellynouncer so it uses the restored settings and data.')
      await refreshBackupData()
    } catch (error) {
      logger.error('Failed to restore backup:', error)
      report('error', `The backup was not restored: ${failure(error)}`)
    } finally {
      setSaving(false)
    }
  }

  const deleteBackup = async (backupName) => {
    if (!confirm(`Delete ${backupName}? This cannot be undone.`)) {
      return
    }
    try {
      await apiService.delete(`/backup/${backupName}`, { quiet: true })
      report('success', `Deleted ${backupName}.`)
      await refreshBackupData()
    } catch (error) {
      logger.error('Failed to delete backup:', error)
      report('error', `The backup was not deleted: ${failure(error)}`)
    }
  }

  const testBackupSystem = async () => {
    try {
      setSaving(true)
      await apiService.post('/backup/test', null, { quiet: true })
      report('success', 'Backups work: a test backup of the settings was written and removed.')
    } catch (error) {
      logger.error('Backup system test failed:', error)
      report('error', `The test backup failed: ${failure(error)}`)
    } finally {
      setSaving(false)
    }
  }

  const formatBytes = (bytes) => {
    if (!bytes) return '0 bytes'
    const units = ['bytes', 'KB', 'MB', 'GB']
    const power = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
    return `${parseFloat((bytes / Math.pow(1024, power)).toFixed(2))} ${units[power]}`
  }

  const formatDate = (dateString) => (dateString ? new Date(dateString).toLocaleString() : 'Not scheduled')

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center">
        <div className="h-12 w-12 animate-spin rounded-full border-b-2 border-purple-600"></div>
      </div>
    )
  }

  const tabs = [
    ['status', 'Status'],
    ['backups', `Backups (${backupList.length})`],
    ['settings', 'Settings'],
    ['restore', 'Restore'],
  ]

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Backups</h1>

      <nav className="flex gap-6 border-b border-gray-200 dark:border-gray-700">
        {tabs.map(([id, label]) => (
          <button
            key={id}
            onClick={() => setActiveTab(id)}
            className={`-mb-px border-b-2 px-1 py-2 text-sm font-medium ${
              activeTab === id
                ? 'border-purple-500 text-purple-600 dark:text-purple-400'
                : 'border-transparent text-gray-500 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-300'
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      {message && (
        <div
          className={`rounded-md border p-3 text-sm ${
            message.tone === 'error'
              ? 'border-red-200 bg-red-50 text-red-800 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300'
              : 'border-green-200 bg-green-50 text-green-800 dark:border-green-800 dark:bg-green-900/20 dark:text-green-300'
          }`}
        >
          {message.text}
        </div>
      )}

      {activeTab === 'status' && (
        <div className={panel}>
          <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {[
              ['Scheduled backups', backupStatus?.enabled ? 'On' : 'Off'],
              ['How often', SCHEDULES.find(([value]) => value === config.schedule)?.[1] || 'Not set'],
              ['Next backup', backupStatus?.next_backup ? formatDate(backupStatus.next_backup) : 'Not scheduled'],
              ['Data a backup copies', `${backupStatus?.estimated_size_mb || 0} MB`],
              ['Backups kept', backupList.length],
              ['Most backups kept', config.max_backups || 10],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className={muted}>{label}</dt>
                <dd className="text-lg font-medium text-gray-900 dark:text-white">{value}</dd>
              </div>
            ))}
          </dl>
          <div className="mt-6 space-y-3">
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300" htmlFor="backup-description">
              Description for a new backup (optional)
            </label>
            <input
              id="backup-description"
              type="text"
              value={createDescription}
              onChange={(e) => setCreateDescription(e.target.value)}
              placeholder="For example: before changing the templates"
              className={fieldClasses}
            />
            <div className="flex gap-3">
              <button onClick={createBackup} disabled={saving || !canChange} className={primaryButton}>Make a backup now</button>
              <button onClick={testBackupSystem} disabled={saving || !canChange} className={secondaryButton}>Check that backups work</button>
            </div>
          </div>
        </div>
      )}

      {activeTab === 'backups' && (
        <div className="space-y-3">
          {backupList.length === 0 ? (
            <div className={`${panel} text-center`}><p className={muted}>No backups yet.</p></div>
          ) : (
            backupList.map((backup) => (
              <div key={backup.filename} className={`${panel} flex items-start justify-between gap-4`}>
                <div className="min-w-0">
                  <h2 className="break-all font-semibold text-gray-900 dark:text-white">{backup.filename}</h2>
                  {backup.description && <p className="mt-1 text-sm text-gray-800 dark:text-gray-200">{backup.description}</p>}
                  <p className={`mt-1 ${muted}`}>
                    {KINDS[backup.type] || backup.type} · {formatDate(backup.created_at)} · {formatBytes(backup.size)}
                  </p>
                </div>
                <div className="flex shrink-0 gap-2">
                  <button
                    onClick={() => {
                      setSelectedBackup(backup.filename)
                      setActiveTab('restore')
                    }}
                    disabled={!canChange}
                    className={secondaryButton}
                  >
                    Restore
                  </button>
                  <button
                    onClick={() => deleteBackup(backup.filename)}
                    disabled={!canChange}
                    className="rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
                  >
                    Delete
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {activeTab === 'settings' && (
        <div className={`${panel} space-y-4`}>
          <CheckboxField label="Make backups on a schedule" checked={config.enabled}
            onChange={(value) => handleConfigChange('enabled', value)} variable={overrides['backup.enabled']} />
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <SelectField label="How often" value={config.schedule} options={SCHEDULES}
              onChange={(value) => handleConfigChange('schedule', value)} variable={overrides['backup.schedule']} />
            {config.schedule === 'daily' && (
              <div>
                <label className="block text-sm font-medium text-gray-700 dark:text-gray-300" htmlFor="backup-time">
                  Time of day
                </label>
                <input id="backup-time" type="time" value={config.backup_time || ''} className={fieldClasses}
                  disabled={Boolean(overrides['backup.backup_time'])}
                  onChange={(e) => handleConfigChange('backup_time', e.target.value)} />
              </div>
            )}
            <NumberField label="Delete backups older than (days)" min={1} value={config.retention_days}
              onChange={(value) => handleConfigChange('retention_days', value)}
              variable={overrides['backup.retention_days']} />
            <NumberField label="Keep at most (backups)" min={1} value={config.max_backups}
              onChange={(value) => handleConfigChange('max_backups', value)} variable={overrides['backup.max_backups']} />
          </div>
          <p className={muted}>The three newest backups are always kept, whatever their age.</p>
          <CheckboxField label="Compress backups" checked={config.compress}
            onChange={(value) => handleConfigChange('compress', value)} variable={overrides['backup.compress']} />
          <div className="border-t border-gray-200 pt-4 dark:border-gray-700">
            <h2 className={`${heading} mb-2 text-base`}>What a backup includes</h2>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {COMPONENTS.map(([, setting, label]) => (
                <CheckboxField key={setting} label={label} checked={config[setting]}
                  onChange={(value) => handleConfigChange(setting, value)} variable={overrides[`backup.${setting}`]} />
              ))}
            </div>
          </div>
          <div className="flex justify-end">
            <button onClick={saveConfig} disabled={saving || !canChange} className={primaryButton}>
              {saving ? 'Saving' : 'Save backup settings'}
            </button>
          </div>
        </div>
      )}

      {activeTab === 'restore' && (
        <div className={`${panel} space-y-4`}>
          <SelectField
            label="Backup to restore"
            value={selectedBackup || ''}
            onChange={(value) => setSelectedBackup(value || null)}
            options={[['', 'Choose a backup'], ...backupList.map((backup) => [
              backup.filename,
              `${formatDate(backup.created_at)}, ${KINDS[backup.type] || backup.type}, ${formatBytes(backup.size)}`,
            ])]}
          />
          {selectedBackup && (
            <>
              <div className="border-t border-gray-200 pt-4 dark:border-gray-700">
                <h2 className={`${heading} mb-2 text-base`}>What to restore</h2>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {COMPONENTS.map(([component, , label]) => (
                    <CheckboxField key={component} label={label} checked={restoreComponents[component]}
                      onChange={(value) => setRestoreComponents((previous) => ({ ...previous, [component]: value }))} />
                  ))}
                </div>
              </div>
              <div className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-800 dark:bg-amber-900/20 dark:text-amber-300">
                The parts you choose are replaced with the backup&apos;s copies. A backup of how things are now is made
                first, so a restore can be undone.
              </div>
              <div className="flex justify-end">
                <button
                  onClick={restoreBackup}
                  disabled={saving || !canChange}
                  className="rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-50"
                >
                  {saving ? 'Restoring' : 'Restore this backup'}
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  )
}

const BackupsWithLogging = withLifecycleLogging(Backups, 'Backups')
export default BackupsWithLogging
