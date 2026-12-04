import { useState } from 'react';
import { Icon, IconDuotone } from './FontAwesomeIcon';
import api from '../services/api';
import { useAuthStore } from '../stores/authStore';
import toast from 'react-hot-toast';
import logger from '../services/logger';

const FIELDS = [
  { key: 'current', field: 'currentPassword', label: 'Current password', autoComplete: 'current-password' },
  { key: 'new', field: 'newPassword', label: 'New password', autoComplete: 'new-password',
    hint: 'At least 8 characters, and different from the current password' },
  { key: 'confirm', field: 'confirmPassword', label: 'Confirm new password', autoComplete: 'new-password' },
];

const PasswordReset = ({ onClose }) => {
  const [formData, setFormData] = useState({
    currentPassword: '',
    newPassword: '',
    confirmPassword: ''
  });
  const [loading, setLoading] = useState(false);
  const [showPasswords, setShowPasswords] = useState({
    current: false,
    new: false,
    confirm: false
  });

  const handleSubmit = async (e) => {
    e.preventDefault();

    if (formData.newPassword !== formData.confirmPassword) {
      toast.error('The new passwords do not match');
      return;
    }

    if (formData.newPassword.length < 8) {
      toast.error('The new password needs at least 8 characters');
      return;
    }

    if (formData.currentPassword === formData.newPassword) {
      toast.error('The new password must differ from the current one');
      return;
    }

    setLoading(true);
    logger.info('PasswordReset: Attempting to change password');

    try {
      // Every session of the account ends; the response carries new tokens for this one
      const response = await api.put('/api/auth/password', {
        current_password: formData.currentPassword,
        new_password: formData.newPassword
      }, { quiet: true });
      useAuthStore.getState().setTokens(response.data);

      logger.info('PasswordReset: Password changed successfully');
      toast.success('Password changed. Other browsers signed in to this account are signed out.');

      setFormData({
        currentPassword: '',
        newPassword: '',
        confirmPassword: ''
      });

      setTimeout(() => {
        onClose();
      }, 1500);

    } catch (error) {
      logger.error('PasswordReset: Failed to change password', error);

      if (error.response?.status === 400) {
        toast.error('The current password is wrong');
      } else {
        toast.error('The password was not changed');
      }
    } finally {
      setLoading(false);
    }
  };

  const togglePasswordVisibility = (field) => {
    setShowPasswords(prev => ({
      ...prev,
      [field]: !prev[field]
    }));
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50">
      <div className="bg-white dark:bg-gray-800 rounded-lg shadow-xl max-w-md w-full mx-4">
        <div className="flex items-center justify-between p-6 border-b border-gray-200 dark:border-gray-700">
          <h2 className="text-xl font-semibold text-gray-900 dark:text-white">
            Change password
          </h2>
          <button
            onClick={onClose}
            title="Close"
            className="text-gray-400 hover:text-gray-500 dark:hover:text-gray-300"
          >
            <Icon icon="xmark" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {FIELDS.map(({ key, field, label, autoComplete, hint }) => (
            <div key={key}>
              <label htmlFor={`password-${key}`} className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
                {label}
              </label>
              <div className="relative">
                <input
                  id={`password-${key}`}
                  type={showPasswords[key] ? 'text' : 'password'}
                  required
                  minLength={key === 'new' ? 8 : undefined}
                  autoComplete={autoComplete}
                  value={formData[field]}
                  onChange={(e) => setFormData({ ...formData, [field]: e.target.value })}
                  className="input w-full pr-10"
                />
                <button
                  type="button"
                  onClick={() => togglePasswordVisibility(key)}
                  title={showPasswords[key] ? 'Hide password' : 'Show password'}
                  className="absolute right-3 top-1/2 transform -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
                >
                  <Icon icon={showPasswords[key] ? 'eye-slash' : 'eye'} size="sm" />
                </button>
              </div>
              {hint && (
                <p className="text-xs text-gray-500 dark:text-gray-400 mt-1">
                  {hint}
                </p>
              )}
            </div>
          ))}

          <div className="flex gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="flex-1 btn btn-secondary"
              disabled={loading}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="flex-1 btn btn-primary"
              disabled={loading}
            >
              {loading ? (
                <>
                  <Icon icon="spinner" className="mr-2 animate-spin" />
                  Changing...
                </>
              ) : (
                <>
                  <IconDuotone icon="key" className="mr-2" />
                  Change password
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default PasswordReset;
