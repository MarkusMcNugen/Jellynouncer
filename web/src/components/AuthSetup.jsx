import { useEffect, useState } from 'react';
import { Icon, IconDuotone } from './FontAwesomeIcon';
import { Notice } from './ConfigFields';
import { useAuthStore } from '../stores/authStore';
import api, { errorMessage } from '../services/api';
import toast from 'react-hot-toast';
import logger from '../services/logger';

// With no account yet, the window creates the first one, which turns sign-in on in the server and keeps this
// browser signed in. With an account already there, it turns sign-in back on and shows the sign-in page.
const AuthSetup = ({ onClose, onComplete }) => {
  const [step, setStep] = useState('checking');
  const [requireWebhookKey, setRequireWebhookKey] = useState(false);
  const [formData, setFormData] = useState({
    username: '',
    password: '',
    confirmPassword: '',
    email: ''
  });
  const [loading, setLoading] = useState(false);
  const [account, setAccount] = useState(null);
  const [resetting, setResetting] = useState(false);
  const [newPassword, setNewPassword] = useState({ password: '', confirm: '' });
  const { setupAuth, updateAuthSettings, logout } = useAuthStore();

  useEffect(() => {
    api.get('/api/auth/status', { quiet: true })
      .then(({ data }) => {
        setRequireWebhookKey(data.require_webhook_auth);
        setAccount(data.username ?? null);
        setStep(data.has_admin ? 'existing' : 'intro');
      })
      .catch((error) => {
        logger.warn('AuthSetup: the sign-in status could not be read', { status: error.response?.status });
        setStep('unreachable');
      });
  }, []);

  const handleCreateAccount = async (e) => {
    e.preventDefault();

    if (formData.password !== formData.confirmPassword) {
      toast.error('The passwords do not match');
      return;
    }

    if (formData.password.length < 8) {
      toast.error('The password needs at least 8 characters');
      return;
    }

    setLoading(true);
    logger.info('AuthSetup: creating the first account', { username: formData.username });

    try {
      if (await setupAuth(formData.username, formData.password, formData.email)) {
        setStep('done');
      } else {
        toast.error('The account was not created');
      }
    } finally {
      setLoading(false);
    }
  };

  // With sign-in off, the server lets the existing account be given a new password
  const handleSetPassword = async (e) => {
    e.preventDefault();

    if (newPassword.password !== newPassword.confirm) {
      toast.error('The passwords do not match');
      return;
    }

    if (newPassword.password.length < 8) {
      toast.error('The password needs at least 8 characters');
      return;
    }

    setLoading(true);
    try {
      const { data } = await api.post('/api/auth/reset-password', { new_password: newPassword.password },
        { quiet: true });
      toast.success(`The password of ${data.username} is set`);
      setResetting(false);
      setNewPassword({ password: '', confirm: '' });
    } catch (error) {
      toast.error(`The password was not set: ${error.response ? errorMessage(error.response.data) : error.message}`);
    } finally {
      setLoading(false);
    }
  };

  const handleTurnOnAgain = async () => {
    setLoading(true);
    logger.info('AuthSetup: turning sign-in back on for the existing account');

    try {
      if (await updateAuthSettings(true, requireWebhookKey)) {
        toast.success('Sign-in is on');
        logout();
      } else {
        toast.error('Sign-in was not turned on');
      }
    } finally {
      setLoading(false);
    }
  };

  const finish = onComplete ?? onClose;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-xl max-w-md w-full mx-4">
        <div className="flex items-center justify-between p-6 border-b border-gray-200 dark:border-gray-700">
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
            {step === 'done' ? 'Sign-in is on' : 'Turn on sign-in'}
          </h2>
          {step !== 'done' && (
            <button
              onClick={onClose}
              title="Close"
              className="text-gray-400 hover:text-gray-500 dark:hover:text-gray-300"
            >
              <Icon icon="xmark" />
            </button>
          )}
        </div>

        <div className="p-6">
          {step === 'checking' && (
            <div className="flex justify-center py-6">
              <Icon icon="spinner" className="animate-spin text-gray-400" />
            </div>
          )}

          {step === 'unreachable' && (
            <p className="text-sm text-gray-700 dark:text-gray-300">
              The sign-in status could not be read, so sign-in cannot be turned on now. Try again in a moment.
            </p>
          )}

          {step === 'intro' && (
            <div className="space-y-4">
              <p className="text-sm text-gray-700 dark:text-gray-300">
                Create an account for this web interface. Sign-in turns on as soon as the account exists, and this
                browser stays signed in. Anyone else who opens these pages needs the username and password.
              </p>
              <Notice tone="warning">
                Keep the password somewhere safe. If you forget it, set the container variable
                JELLYNOUNCER_RESET_SIGN_IN=1 and restart: sign-in turns off and you can set a new one here.
              </Notice>
              <div className="flex gap-3">
                <button onClick={onClose} className="flex-1 btn btn-secondary">
                  Cancel
                </button>
                <button onClick={() => setStep('form')} className="flex-1 btn btn-primary">
                  Next
                  <Icon icon="arrow-right" className="ml-2" />
                </button>
              </div>
            </div>
          )}

          {step === 'form' && (
            <form onSubmit={handleCreateAccount} className="space-y-4">
              <div>
                <label htmlFor="setup-username" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Username
                </label>
                <input
                  id="setup-username"
                  type="text"
                  required
                  minLength={3}
                  autoComplete="username"
                  value={formData.username}
                  onChange={(e) => setFormData({ ...formData, username: e.target.value })}
                  className="input w-full"
                  placeholder="admin"
                  autoFocus
                />
              </div>

              <div>
                <label htmlFor="setup-email" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Email (optional)
                </label>
                <input
                  id="setup-email"
                  type="email"
                  autoComplete="email"
                  value={formData.email}
                  onChange={(e) => setFormData({ ...formData, email: e.target.value })}
                  className="input w-full"
                  placeholder="admin@example.com"
                />
              </div>

              <div>
                <label htmlFor="setup-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Password
                </label>
                <input
                  id="setup-password"
                  type="password"
                  required
                  minLength={8}
                  autoComplete="new-password"
                  value={formData.password}
                  onChange={(e) => setFormData({ ...formData, password: e.target.value })}
                  className="input w-full"
                />
                <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">
                  At least 8 characters
                </p>
              </div>

              <div>
                <label htmlFor="setup-confirm" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                  Confirm password
                </label>
                <input
                  id="setup-confirm"
                  type="password"
                  required
                  autoComplete="new-password"
                  value={formData.confirmPassword}
                  onChange={(e) => setFormData({ ...formData, confirmPassword: e.target.value })}
                  className="input w-full"
                />
              </div>

              <div className="flex gap-3">
                <button
                  type="button"
                  onClick={() => setStep('intro')}
                  className="flex-1 btn btn-secondary"
                  disabled={loading}
                >
                  <Icon icon="arrow-left" className="mr-2" />
                  Back
                </button>
                <button
                  type="submit"
                  className="flex-1 btn btn-primary"
                  disabled={loading}
                >
                  {loading ? (
                    <>
                      <Icon icon="spinner" className="mr-2 animate-spin" />
                      Creating...
                    </>
                  ) : (
                    'Create account'
                  )}
                </button>
              </div>
            </form>
          )}

          {step === 'done' && (
            <div className="space-y-4 text-center">
              <div className="flex items-center justify-center w-16 h-16 mx-auto bg-green-100 dark:bg-green-900 rounded-full">
                <IconDuotone icon="circle-check" size="2x" className="text-green-600 dark:text-green-400" />
              </div>
              <p className="text-sm text-gray-700 dark:text-gray-300">
                You are signed in as{' '}
                <span className="font-medium text-gray-900 dark:text-white">{formData.username}</span>.
                Other browsers ask for this username and password.
              </p>
              <button onClick={finish} className="w-full btn btn-primary">
                Done
              </button>
            </div>
          )}

          {step === 'existing' && (
            <div className="space-y-4">
              <p className="text-sm text-gray-700 dark:text-gray-300">
                An account already exists{account && (
                  <>: <span className="font-medium text-gray-900 dark:text-white">{account}</span></>
                )}. Once sign-in is on, every browser asks for its username and password, this one included.
              </p>
              {resetting ? (
                <form onSubmit={handleSetPassword} className="space-y-3">
                  <div>
                    <label htmlFor="reset-password" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                      New password
                    </label>
                    <input id="reset-password" type="password" required minLength={8} autoComplete="new-password"
                      value={newPassword.password} className="input w-full"
                      onChange={(e) => setNewPassword({ ...newPassword, password: e.target.value })} />
                    <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">At least 8 characters</p>
                  </div>
                  <div>
                    <label htmlFor="reset-confirm" className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                      Confirm new password
                    </label>
                    <input id="reset-confirm" type="password" required autoComplete="new-password"
                      value={newPassword.confirm} className="input w-full"
                      onChange={(e) => setNewPassword({ ...newPassword, confirm: e.target.value })} />
                  </div>
                  <div className="flex gap-3">
                    <button type="button" onClick={() => setResetting(false)} className="flex-1 btn btn-secondary"
                      disabled={loading}>
                      Back
                    </button>
                    <button type="submit" className="flex-1 btn btn-primary" disabled={loading}>
                      Set the password
                    </button>
                  </div>
                </form>
              ) : (
                <>
                  <Notice tone="warning">
                    Turn it on only if you know that password, or set a new one first.
                  </Notice>
                  <button type="button" onClick={() => setResetting(true)}
                    className="text-sm font-medium text-purple-600 hover:underline dark:text-purple-400">
                    Set a new password
                  </button>
                </>
              )}
              <div className={`flex gap-3 ${resetting ? 'hidden' : ''}`}>
                <button onClick={onClose} className="flex-1 btn btn-secondary" disabled={loading}>
                  Cancel
                </button>
                <button onClick={handleTurnOnAgain} className="flex-1 btn btn-primary" disabled={loading}>
                  {loading ? (
                    <>
                      <Icon icon="spinner" className="mr-2 animate-spin" />
                      Turning on...
                    </>
                  ) : (
                    'Turn on sign-in'
                  )}
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default AuthSetup;
