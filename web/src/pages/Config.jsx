import { useState, useEffect } from 'react';
import {
  ServerIcon,
  ChatBubbleLeftRightIcon,
  BellIcon,
  KeyIcon,
  CheckIcon,
  XMarkIcon,
  ComputerDesktopIcon,
  CpuChipIcon,
  CircleStackIcon,
  DocumentTextIcon,
  ShieldCheckIcon,
  ArrowUpTrayIcon,
  DocumentArrowDownIcon,
} from '@heroicons/react/24/outline';
import api, { apiService, errorMessage } from '../services/api';
import WebhookApiKeys from '../components/WebhookApiKeys';
import Accounts from '../components/Accounts';
import LabelWithTooltip from '../components/LabelWithTooltip';
import {
  Card, CheckboxField, ColorField, Notice, NumberField, SecondaryButton, Section, SelectField, TextField,
} from '../components/ConfigFields';
import { configDescriptions as help } from '../utils/configDescriptions';
import { WEBHOOK_NAMES } from '../utils/notificationNames';
import logger from '../services/logger';
import AuthSetup from '../components/AuthSetup';
import { useAuthStore } from '../stores/authStore';
import LibraryRoutes from '../components/LibraryRoutes';

const TABS = [
  { id: 'jellyfin', name: 'Jellyfin', icon: ServerIcon },
  { id: 'discord', name: 'Discord', icon: ChatBubbleLeftRightIcon },
  { id: 'notifications', name: 'Announcements', icon: BellIcon },
  { id: 'metadata_services', name: 'External services', icon: KeyIcon },
  { id: 'server', name: 'Server', icon: ComputerDesktopIcon, advanced: true },
  { id: 'web_interface', name: 'Web interface', icon: CpuChipIcon, advanced: true },
  { id: 'database', name: 'Database', icon: CircleStackIcon, advanced: true },
  { id: 'templates', name: 'Templates', icon: DocumentTextIcon, advanced: true },
  { id: 'ssl', name: 'HTTPS', icon: ShieldCheckIcon, advanced: true },
];

const GROUPING_MODES = [
  ['none', 'One message per item'],
  ['event', 'Grouped by event (new or upgraded)'],
  ['type', 'Grouped by kind (movies, TV, music)'],
  ['all', 'Grouped by event, arranged by kind'],
];

const WATCHED_CHANGES = [
  ['resolution', 'Resolution'],
  ['video_codec', 'Video codec'],
  ['audio_codec', 'Audio codec'],
  ['audio_channels', 'Audio channels'],
  ['hdr_status', 'HDR'],
  ['file_size', 'File size'],
  ['subtitles', 'Subtitles'],
];

const RESOLUTION_NAMES = [
  ['jellyfin', 'As Jellyfin names them: 4K, 8K'],
  ['height', 'By height: 2160p, 4320p'],
];

const DELETION_FILES = [
  ['name', 'Its file name'],
  ['path', 'Its full path on the server'],
  ['none', 'Nothing'],
];

const COLORS = [
  ['new_item', 'New item'],
  ['resolution_upgrade', 'Resolution upgrade'],
  ['codec_upgrade', 'Video codec upgrade'],
  ['audio_upgrade', 'Audio upgrade'],
  ['hdr_upgrade', 'HDR upgrade'],
  ['provider_update', 'External ID change'],
  ['deleted_item', 'Deletion'],
];

const METADATA_SERVICES = [
  ['omdb', 'OMDb'],
  ['tmdb', 'TMDb'],
  ['tvdb', 'TheTVDB'],
  ['mdblist', 'MDBList'],
];

const TEMPLATE_SETTINGS = [
  ['new_item_template', 'New item'],
  ['upgraded_item_template', 'Upgraded item'],
  ['deleted_item_template', 'Deleted item'],
  ['new_items_by_event_template', 'New items, grouped by event'],
  ['upgraded_items_by_event_template', 'Upgraded items, grouped by event'],
  ['new_items_by_type_template', 'New items, grouped by kind'],
  ['upgraded_items_by_type_template', 'Upgraded items, grouped by kind'],
  ['new_items_grouped_template', 'New items, all in one message'],
  ['upgraded_items_grouped_template', 'Upgraded items, all in one message'],
];

const LOG_LEVELS = [
  ['DEBUG', 'Debug (everything)'],
  ['INFO', 'Info (normal)'],
  ['WARNING', 'Warning'],
  ['ERROR', 'Error'],
  ['CRITICAL', 'Critical'],
];

const RUN_MODES = [
  ['all', 'Webhook service and web interface'],
  ['webhook', 'Webhook service only'],
  ['web', 'Web interface only'],
];

const fileInputClasses =
  'block w-full text-sm text-gray-600 dark:text-gray-400 file:mr-4 file:rounded-md file:border-0 file:px-4 ' +
  'file:py-2 file:text-sm file:font-semibold file:bg-purple-50 file:text-purple-700 hover:file:bg-purple-100 ' +
  'dark:file:bg-purple-900 dark:file:text-purple-300';

const Config = () => {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);
  const [activeTab, setActiveTab] = useState('jellyfin');
  const canChange = useAuthStore((state) => state.canChange);
  const [config, setConfig] = useState(null);
  const [overrides, setOverrides] = useState({});
  const [templateFiles, setTemplateFiles] = useState([]);
  const [sslFile, setSslFile] = useState(null);
  const [sslKeyFile, setSslKeyFile] = useState(null);
  const [showAuthSetup, setShowAuthSetup] = useState(false);

  // Reads the configuration, the environment's overrides and the template files when the page opens
  useEffect(() => {
    Promise.all([
      apiService.getConfig(),
      apiService.getConfigEnvironment(),
      apiService.getTemplates(),
    ])
      .then(
        ([configResponse, environmentResponse, templatesResponse]) => {
          setConfig(configResponse.data);
          setOverrides(environmentResponse.data?.overrides || {});
          setTemplateFiles((templatesResponse.data || []).map((template) => template.filename));
          setError(null);
        },
        (err) => {
          logger.error('[Config] Failed to load configuration', { message: err.message, status: err.response?.status });
          setError('The configuration could not be loaded.');
        },
      )
      .finally(() => setLoading(false));
  }, []);

  // The environment variable that sets a setting, by the setting's key path joined with dots
  const variableFor = (path) => overrides[path];

  const handleSave = async () => {
    try {
      setSaving(true);
      setError(null);
      setSuccess(null);
      await api.put('/api/auth/settings', null, {
        quiet: true,
        params: {
          auth_enabled: config.web_interface.auth_enabled || false,
          require_webhook_auth: config.web_interface.require_webhook_auth || false,
        },
      });
      await api.put('/api/config/full', config, { quiet: true });
      setSuccess('Settings saved.');
      setTimeout(() => setSuccess(null), 3000);
    } catch (err) {
      logger.error('[Config] Failed to save configuration', { message: err.message, status: err.response?.status });
      setError(`The settings were not saved: ${err.response ? errorMessage(err.response.data) : err.message}`);
    } finally {
      setSaving(false);
    }
  };

  // Sets one setting, given its key path, without changing the others
  const set = (path, value) => {
    setConfig((previous) => {
      const next = structuredClone(previous);
      let section = next;
      for (const key of path.slice(0, -1)) {
        section[key] = section[key] ?? {};
        section = section[key];
      }
      section[path[path.length - 1]] = value;
      return next;
    });
  };

  const runTest = async (label, request) => {
    setError(null);
    setSuccess(null);
    try {
      const { data } = await request();
      setSuccess(`${label}: ${data?.message || 'the test passed.'}`);
    } catch (err) {
      setError(`${label}: ${err.response ? errorMessage(err.response.data) : err.message}`);
    }
  };

  const testJellyfin = () => runTest('Jellyfin', async () => {
    const response = await api.post('/api/test/jellyfin', config.jellyfin, { quiet: true });
    const { server_name: serverName, version } = response.data || {};
    return { data: { message: `connected to ${serverName} (Jellyfin ${version}).` } };
  });

  const testWebhook = (key) => runTest(`${WEBHOOK_NAMES[key] || key} webhook`, () =>
    api.post(`/api/test/discord/${key}`, config.discord.webhooks[key], { quiet: true }));

  const testMetadata = (service, name) => runTest(name, () =>
    api.post(`/api/test/metadata/${service}`, config.metadata_services[service], { quiet: true }));

  const handleSSLFileUpload = async (type) => {
    const file = type === 'cert' ? sslFile : sslKeyFile;
    if (!file) return;
    const formData = new FormData();
    formData.append('file', file);
    formData.append('type', type);
    try {
      const response = await api.post('/api/ssl/upload', formData, {
        quiet: true,
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      // A certificate also selects the stored key it was issued for
      if (type === 'cert') {
        set(['web_interface', 'ssl_cert_path'], response.data.path);
        if (response.data.key_path) {
          set(['web_interface', 'ssl_key_path'], response.data.key_path);
        }
      } else {
        set(['web_interface', 'ssl_key_path'], response.data.path);
      }
      setSuccess(type === 'cert' ? 'Certificate uploaded.' : 'Private key uploaded.');
    } catch (err) {
      setError(`The upload failed: ${err.response ? errorMessage(err.response.data) : err.message}`);
    }
  };

  const generateCSR = async () => {
    try {
      const response = await api.post('/api/ssl/generate-csr', {
        commonName: window.location.hostname,
        country: 'US',
        state: 'State',
        locality: 'City',
        organization: 'Organization',
        organizationalUnit: 'IT',
      }, { quiet: true });
      const blob = new Blob([response.data?.csr || ''], { type: 'text/plain' });
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'certificate.csr';
      link.click();
      setSuccess('Certificate request downloaded.');
    } catch (err) {
      setError(`The certificate request failed: ${err.response ? errorMessage(err.response.data) : err.message}`);
    }
  };

  const handleSignInChange = async (shouldEnable) => {
    if (shouldEnable) {
      try {
        const authStatus = await api.get('/api/auth/status');
        if (!authStatus.data.has_admin) {
          // No account yet: the account is created first, which turns sign-in on
          setShowAuthSetup(true);
          return;
        }
      } catch (err) {
        logger.error('[Config] Failed to check the sign-in status', { message: err.message });
      }
    }
    set(['web_interface', 'auth_enabled'], shouldEnable);
  };

  if (loading || !config) {
    return (
      <div className="flex h-64 items-center justify-center">
        {loading ? (
          <div className="h-12 w-12 animate-spin rounded-full border-b-2 border-purple-600"></div>
        ) : (
          <p className="text-sm text-red-700 dark:text-red-300">{error}</p>
        )}
      </div>
    );
  }

  const tab = TABS.find((candidate) => candidate.id === activeTab);
  const webhookAddress = `http://${window.location.hostname}:${config.server?.port ?? 1984}/webhook`;

  return (
    <div className="rounded-lg bg-white shadow-sm dark:bg-gray-800">
      <div className="flex items-center justify-between border-b border-gray-200 px-6 py-4 dark:border-gray-700">
        <h1 className="text-xl font-semibold text-gray-900 dark:text-white">Configuration</h1>
        <button
          onClick={handleSave}
          disabled={saving || !canChange}
          className="inline-flex items-center rounded-md border border-transparent bg-purple-600 px-4 py-2 text-sm font-medium text-white shadow-xs hover:bg-purple-700 focus:outline-hidden focus:ring-2 focus:ring-purple-500 focus:ring-offset-2 disabled:opacity-50 dark:focus:ring-offset-gray-800"
        >
          {saving ? (
            <>
              <div className="mr-2 h-4 w-4 animate-spin rounded-full border-b-2 border-white"></div>
              Saving
            </>
          ) : (
            <>
              <CheckIcon className="mr-2 h-4 w-4" />
              Save settings
            </>
          )}
        </button>
      </div>

      {error && (
        <div className="mx-6 mt-4 flex rounded-md border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
          <XMarkIcon className="h-5 w-5 shrink-0 text-red-400" />
          <p className="ml-3 text-sm text-red-800 dark:text-red-300">{error}</p>
        </div>
      )}
      {success && (
        <div className="mx-6 mt-4 flex rounded-md border border-green-200 bg-green-50 p-4 dark:border-green-800 dark:bg-green-900/20">
          <CheckIcon className="h-5 w-5 shrink-0 text-green-400" />
          <p className="ml-3 text-sm text-green-800 dark:text-green-300">{success}</p>
        </div>
      )}

      <nav className="flex flex-wrap gap-x-6 border-b border-gray-200 px-6 dark:border-gray-700" aria-label="Tabs">
        {TABS.map(({ id, name, icon: TabIcon, advanced }) => (
          <button
            key={id}
            onClick={() => setActiveTab(id)}
            className={`inline-flex items-center whitespace-nowrap border-b-2 py-3 text-sm font-medium ${
              activeTab === id
                ? 'border-purple-500 text-purple-600 dark:text-purple-400'
                : 'border-transparent text-gray-500 hover:border-gray-300 hover:text-gray-700 dark:text-gray-400 dark:hover:text-gray-300'
            }`}
          >
            <TabIcon className="mr-2 h-5 w-5" />
            {name}
            {advanced && <span className="ml-2 text-xs text-amber-600 dark:text-amber-400">Advanced</span>}
          </button>
        ))}
      </nav>

      {/* A view-only account sees every setting, but none of its fields or buttons work */}
      <fieldset disabled={!canChange} className="min-w-0 space-y-6 p-6">
        {tab?.advanced && (
          <Notice tone="warning">
            These settings change how Jellynouncer itself runs. Some take effect only after it restarts.
          </Notice>
        )}

        {activeTab === 'jellyfin' && (
          <Section>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <TextField label="Server address" tooltip={help.jellyfin.server_url} value={config.jellyfin.server_url}
                onChange={(value) => set(['jellyfin', 'server_url'], value)} placeholder="http://jellyfin:8096"
                variable={variableFor('jellyfin.server_url')} />
              <TextField label="Public address" tooltip={help.jellyfin.public_url} value={config.jellyfin.public_url}
                onChange={(value) => set(['jellyfin', 'public_url'], value)} placeholder="https://jellyfin.example.com"
                variable={variableFor('jellyfin.public_url')} />
              <TextField label="API key" tooltip={help.jellyfin.api_key} type="password" value={config.jellyfin.api_key}
                onChange={(value) => set(['jellyfin', 'api_key'], value)} variable={variableFor('jellyfin.api_key')} />
              <TextField label="User ID" tooltip={help.jellyfin.user_id} value={config.jellyfin.user_id}
                onChange={(value) => set(['jellyfin', 'user_id'], value)} variable={variableFor('jellyfin.user_id')} />
              <div className="flex items-end pb-2">
                <CheckboxField label="Announce books, audiobooks and music videos as they arrive"
                  tooltip={help.jellyfin.live_events} checked={config.jellyfin.live_events ?? true}
                  onChange={(value) => set(['jellyfin', 'live_events'], value)} />
              </div>
              <div className="flex items-end">
                <SecondaryButton onClick={testJellyfin}>Test connection</SecondaryButton>
              </div>
            </div>
          </Section>
        )}

        {activeTab === 'discord' && (
          <>
            <Section title="Webhooks"
              description="Each kind of item goes to its own webhook when that webhook is turned on and has an address; everything else goes to the general webhook. A library can be sent elsewhere under Libraries below.">
              {Object.entries(config.discord.webhooks).map(([key, webhook]) => {
                const webhookHelp = help.discord.webhooks[key] || help.discord.webhooks.default;
                const grouping = webhook.grouping || {};
                return (
                  <Card key={key} title={`${WEBHOOK_NAMES[key] || webhook.name} webhook`}
                    actions={<SecondaryButton onClick={() => testWebhook(key)}>Send a test message</SecondaryButton>}>
                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                      <TextField label="Webhook address" tooltip={webhookHelp.url} type="password" value={webhook.url}
                        onChange={(value) => set(['discord', 'webhooks', key, 'url'], value)}
                        placeholder="https://discord.com/api/webhooks/..."
                        variable={variableFor(`discord.webhooks.${key}.url`)} />
                      <div className="flex items-end pb-2">
                        <CheckboxField label="Turned on" tooltip={webhookHelp.enabled} checked={webhook.enabled}
                          onChange={(value) => set(['discord', 'webhooks', key, 'enabled'], value)} />
                      </div>
                      <TextField label="Forum tag IDs (separated by commas)" tooltip={help.discord.forum_tag_ids}
                        value={(webhook.forum_tag_ids || []).join(', ')}
                        onChange={(value) => set(['discord', 'webhooks', key, 'forum_tag_ids'],
                          value.split(',').map((id) => id.trim()))} />
                      <SelectField label="Grouping" tooltip={help.discord.webhooks.default.grouping.mode}
                        value={grouping.mode || 'none'} options={GROUPING_MODES}
                        onChange={(value) => set(['discord', 'webhooks', key, 'grouping', 'mode'], value)} />
                      {(grouping.mode || 'none') !== 'none' && (
                        <div className="grid grid-cols-2 gap-4">
                          <NumberField label="Wait before sending (minutes)" min={1} max={60}
                            tooltip={help.discord.webhooks.default.grouping.delay_minutes} value={grouping.delay_minutes}
                            onChange={(value) => set(['discord', 'webhooks', key, 'grouping', 'delay_minutes'], value)} />
                          <NumberField label="Most items in one message" min={1} max={100}
                            tooltip={help.discord.webhooks.default.grouping.max_items} value={grouping.max_items}
                            onChange={(value) => set(['discord', 'webhooks', key, 'grouping', 'max_items'], value)} />
                        </div>
                      )}
                    </div>
                  </Card>
                );
              })}
            </Section>
            <LibraryRoutes routes={config.discord.library_routes || {}} webhooks={config.discord.webhooks}
              onChange={(routes) => set(['discord', 'library_routes'], routes)} />
          </>
        )}

        {activeTab === 'notifications' && (
          <>
            <Section title="Upgrades" description="A better copy of an item you already have is announced as an upgrade when one of these changes.">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {WATCHED_CHANGES.map(([key, label]) => (
                  <CheckboxField key={key} label={label} tooltip={help.notifications.watch_changes[key]}
                    checked={config.notifications.watch_changes?.[key]}
                    onChange={(value) => set(['notifications', 'watch_changes', key], value)} />
                ))}
              </div>
            </Section>
            <Section title="Resolution" description="Posts name a video's resolution from its width and height, as Jellyfin does, so a widescreen 1920x800 film is 1080p.">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <SelectField label="Names above 1080p" tooltip={help.notifications.resolution_names}
                  value={config.notifications.resolution_names || 'jellyfin'} options={RESOLUTION_NAMES}
                  onChange={(value) => set(['notifications', 'resolution_names'], value)} />
              </div>
            </Section>
            <Section title="Renames, moves and deletions">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <CheckboxField label="Do not announce renamed or moved files" tooltip={help.notifications.filter_renames}
                  checked={config.notifications.filter_renames}
                  onChange={(value) => set(['notifications', 'filter_renames'], value)}
                  variable={variableFor('notifications.filter_renames')} />
                <CheckboxField label="Recognize replaced files" tooltip={help.notifications.filter_deletes}
                  checked={config.notifications.filter_deletes}
                  onChange={(value) => set(['notifications', 'filter_deletes'], value)}
                  variable={variableFor('notifications.filter_deletes')} />
                <NumberField label="Announce a deletion after (minutes)" min={0}
                  tooltip={help.notifications.deletion_wait_minutes} value={config.notifications.deletion_wait_minutes ?? 60}
                  onChange={(value) => set(['notifications', 'deletion_wait_minutes'], value)} />
                <SelectField label="File shown in a deletion post" tooltip={help.notifications.deletion_file}
                  value={config.notifications.deletion_file || 'name'} options={DELETION_FILES}
                  onChange={(value) => set(['notifications', 'deletion_file'], value)} />
              </div>
            </Section>
            <Section title="Message colors" description="The color of the stripe beside each kind of message in Discord.">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {COLORS.map(([key, label]) => (
                  <ColorField key={key} label={label} tooltip={help.notifications.colors[key]}
                    value={config.notifications.colors?.[key]}
                    onChange={(value) => set(['notifications', 'colors', key], value)} />
                ))}
              </div>
            </Section>
          </>
        )}

        {activeTab === 'metadata_services' && (
          <Section>
            <CheckboxField label="Add ratings and details from the services below" tooltip={help.metadata_services.enabled}
              checked={config.metadata_services.enabled}
              onChange={(value) => set(['metadata_services', 'enabled'], value)} />
            {METADATA_SERVICES.map(([service, name]) => (
              <Card key={service} title={name}
                actions={<SecondaryButton onClick={() => testMetadata(service, name)}>Test key</SecondaryButton>}>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <div className="flex items-end pb-2">
                    <CheckboxField label={`Use ${name}`} tooltip={help.metadata_services[service].enabled}
                      checked={config.metadata_services[service]?.enabled}
                      onChange={(value) => set(['metadata_services', service, 'enabled'], value)} />
                  </div>
                  <TextField label="API key" tooltip={help.metadata_services[service].api_key} type="password"
                    value={config.metadata_services[service]?.api_key}
                    onChange={(value) => set(['metadata_services', service, 'api_key'], value || null)}
                    variable={variableFor(`metadata_services.${service}.api_key`)} />
                  {service === 'tvdb' && (
                    <TextField label="Subscriber PIN" tooltip={help.metadata_services.tvdb.subscriber_pin} type="password"
                      value={config.metadata_services.tvdb?.subscriber_pin}
                      onChange={(value) => set(['metadata_services', 'tvdb', 'subscriber_pin'], value || null)}
                      variable={variableFor('metadata_services.tvdb.subscriber_pin')} />
                  )}
                </div>
              </Card>
            ))}
            <CheckboxField label="Link Rotten Tomatoes and Metacritic ratings to each title's own page"
              tooltip={help.metadata_services.wikidata_links}
              checked={config.metadata_services.wikidata_links ?? true}
              onChange={(value) => set(['metadata_services', 'wikidata_links'], value)} />
            <div className="max-w-md">
              <NumberField label="Longest wait for a busy service (seconds)" min={0} max={3600}
                tooltip={help.metadata_services.rate_limit_wait_seconds}
                value={config.metadata_services.rate_limit_wait_seconds ?? 60}
                onChange={(value) => set(['metadata_services', 'rate_limit_wait_seconds'], value)} />
            </div>
          </Section>
        )}

        {activeTab === 'server' && (
          <Section>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <NumberField label="Webhook port" tooltip={help.server.port} value={config.server.port}
                onChange={(value) => set(['server', 'port'], value)} variable={variableFor('server.port')} />
              <SelectField label="Log detail" tooltip={help.server.log_level} value={config.server.log_level}
                options={LOG_LEVELS} onChange={(value) => set(['server', 'log_level'], value)}
                variable={variableFor('server.log_level')} />
              <SelectField label="Run" tooltip={help.server.run_mode} value={config.server.run_mode}
                options={RUN_MODES} onChange={(value) => set(['server', 'run_mode'], value)} />
              <TextField label="Data folder" tooltip={help.server.data_dir} value={config.server.data_dir}
                onChange={(value) => set(['server', 'data_dir'], value)} variable={variableFor('server.data_dir')} />
              <TextField label="Log folder" tooltip={help.server.log_dir} value={config.server.log_dir}
                onChange={(value) => set(['server', 'log_dir'], value)} variable={variableFor('server.log_dir')} />
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <CheckboxField label="Always color the console log" tooltip={help.server.force_color_output}
                checked={config.server.force_color_output}
                onChange={(value) => set(['server', 'force_color_output'], value)} />
              <CheckboxField label="Never color the console log" tooltip={help.server.disable_color_output}
                checked={config.server.disable_color_output}
                onChange={(value) => set(['server', 'disable_color_output'], value)} />
            </div>
          </Section>
        )}

        {activeTab === 'web_interface' && (
          <Section>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <NumberField label="Web interface port" tooltip={help.web_interface.port} value={config.web_interface.port}
                onChange={(value) => set(['web_interface', 'port'], value)} />
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <CheckboxField label="Require sign-in for this web interface" tooltip={help.web_interface.auth_enabled}
                checked={config.web_interface.auth_enabled} onChange={handleSignInChange} />
              <CheckboxField label="Require a webhook key from Jellyfin" tooltip={help.web_interface.require_webhook_auth}
                checked={config.web_interface.require_webhook_auth}
                onChange={(value) => set(['web_interface', 'require_webhook_auth'], value)} />
            </div>
            {config.web_interface.require_webhook_auth && !config.web_interface.auth_enabled && (
              <Notice tone="warning">
                Sign-in is off, so anyone who can open this page can see and create webhook keys.
              </Notice>
            )}
            <div className="border-t border-gray-200 pt-4 dark:border-gray-700">
              <WebhookApiKeys webhookAddress={webhookAddress} required={config.web_interface.require_webhook_auth} />
            </div>
            <div className="border-t border-gray-200 pt-4 dark:border-gray-700">
              <Accounts />
            </div>
          </Section>
        )}

        {activeTab === 'database' && (
          <Section>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <TextField label="Database file" tooltip={help.database.path} value={config.database.path}
                onChange={(value) => set(['database', 'path'], value)} variable={variableFor('database.path')} />
              <NumberField label="Compact the database every (hours)" min={1} max={168}
                tooltip={help.database.vacuum_interval_hours} value={config.database.vacuum_interval_hours}
                onChange={(value) => set(['database', 'vacuum_interval_hours'], value)} />
              <NumberField label="Keep deleted items (days)" min={1}
                tooltip={help.database.deleted_item_retention_days} value={config.database.deleted_item_retention_days ?? 7}
                onChange={(value) => set(['database', 'deleted_item_retention_days'], value)} />
              <NumberField label="Look for changes every (minutes)" min={5} max={1440}
                tooltip={help.database.sync_interval_minutes} value={config.database.sync_interval_minutes ?? 10}
                onChange={(value) => set(['database', 'sync_interval_minutes'], value)} />
              <NumberField label="Daily full check from (hour, 0 to 23)" min={0} max={23}
                tooltip={help.database.full_sync_hour} value={config.database.full_sync_hour ?? 3}
                onChange={(value) => set(['database', 'full_sync_hour'], value)} />
            </div>
            <CheckboxField label="Write-ahead logging" tooltip={help.database.wal_mode} checked={config.database.wal_mode}
              onChange={(value) => set(['database', 'wal_mode'], value)} variable={variableFor('database.wal_mode')} />
          </Section>
        )}

        {activeTab === 'templates' && (
          <>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <TextField label="Template folder" tooltip={help.templates.directory} value={config.templates.directory}
                onChange={(value) => set(['templates', 'directory'], value)} />
            </div>
            <Section title="Template for each message" description="Edit the templates themselves on the Templates page.">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                {TEMPLATE_SETTINGS.map(([key, label]) => {
                  const current = config.templates[key];
                  const files = [...new Set([...templateFiles, ...(current ? [current] : [])])].sort();
                  return (
                    <SelectField key={key} label={label} tooltip={help.templates[key]} value={current}
                      options={files.map((file) => [file, file])}
                      onChange={(value) => set(['templates', key], value)} />
                  );
                })}
              </div>
            </Section>
          </>
        )}

        {activeTab === 'ssl' && (
          <Section description="HTTPS encrypts the connection between your browser and this web interface.">
            <CheckboxField label="Use HTTPS" tooltip={help.ssl.enabled} checked={config.web_interface.ssl_enabled}
              onChange={(value) => set(['web_interface', 'ssl_enabled'], value)} />
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <CheckboxField label="Tell browsers to always use HTTPS (HSTS)" tooltip={help.ssl.hsts_enabled}
                checked={config.ssl?.hsts_enabled} onChange={(value) => set(['ssl', 'hsts_enabled'], value)} />
              <NumberField label="How long browsers keep to HTTPS (seconds)" min={0} tooltip={help.ssl.hsts_max_age}
                value={config.ssl?.hsts_max_age ?? 31536000} disabled={!config.ssl?.hsts_enabled}
                onChange={(value) => set(['ssl', 'hsts_max_age'], value)} />
            </div>
            {config.web_interface.ssl_enabled && (
              <>
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <NumberField label="HTTPS port" tooltip={help.ssl.port} value={config.web_interface.ssl_port}
                    onChange={(value) => set(['web_interface', 'ssl_port'], value)} />
                </div>
                {[['cert', 'Certificate', help.ssl.cert_path, '.crt,.pem,.cer', setSslFile, sslFile, 'ssl_cert_path'],
                  ['key', 'Private key', help.ssl.key_path, '.key,.pem', setSslKeyFile, sslKeyFile, 'ssl_key_path']]
                  .map(([type, label, tooltip, accept, choose, chosen, setting]) => (
                    <div key={type}>
                      <LabelWithTooltip label={label} tooltip={tooltip} />
                      <div className="mt-1 flex items-center gap-4">
                        <input type="file" accept={accept} onChange={(e) => choose(e.target.files?.[0] || null)}
                          className={fileInputClasses} />
                        <SecondaryButton onClick={() => handleSSLFileUpload(type)} disabled={!chosen}>
                          <ArrowUpTrayIcon className="mr-2 h-4 w-4" />
                          Upload
                        </SecondaryButton>
                      </div>
                      {config.web_interface[setting] && (
                        <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">
                          In use: {config.web_interface[setting]}
                        </p>
                      )}
                    </div>
                  ))}
                <div className="border-t border-gray-200 pt-4 dark:border-gray-700">
                  <SecondaryButton onClick={generateCSR}>
                    <DocumentArrowDownIcon className="mr-2 h-4 w-4" />
                    Download a certificate request (CSR)
                  </SecondaryButton>
                </div>
              </>
            )}
          </Section>
        )}
      </fieldset>

      {showAuthSetup && (
        <AuthSetup
          onComplete={() => {
            // Creating the account turns sign-in on in the server; the page shows it on
            setShowAuthSetup(false);
            set(['web_interface', 'auth_enabled'], true);
          }}
          onClose={() => setShowAuthSetup(false)}
        />
      )}
    </div>
  );
};

export default Config;
