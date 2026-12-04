import { useState, useEffect } from 'react';
import { Icon } from './FontAwesomeIcon';
import api from '../services/api';

const ConnectionStatus = () => {
  const [webApiStatus, setWebApiStatus] = useState('checking');
  const [webhookStatus, setWebhookStatus] = useState('checking');
  const [lastCheck, setLastCheck] = useState(() => new Date());

  // Checked at once and every 30 seconds; the web API reports the webhook service, which it reaches on its own host
  useEffect(() => {
    let mounted = true;
    const report = (webApi, webhook) => {
      if (mounted) {
        setWebApiStatus(webApi);
        setWebhookStatus(webhook);
        setLastCheck(new Date());
      }
    };
    const checkConnections = () => {
      api.get('/api/health', { quiet: true }).then(
        (response) => report('online', response.data.webhook_service || 'unknown'),
        () => report('offline', 'offline'),
      );
    };

    checkConnections();
    const interval = setInterval(checkConnections, 30000);

    return () => {
      mounted = false;
      clearInterval(interval);
    };
  }, []);

  const getStatusColor = (status) => {
    switch (status) {
      case 'online':
        return 'text-green-500';
      case 'offline':
        return 'text-red-500';
      case 'checking':
      case 'starting':
      case 'unhealthy':
        return 'text-yellow-500';
      default:
        return 'text-gray-500';
    }
  };

  const getStatusIcon = (status) => {
    switch (status) {
      case 'online':
      case 'offline':
      case 'starting':
      case 'unhealthy':
        return 'circle';
      case 'checking':
        return 'spinner';
      default:
        return 'circle-question';
    }
  };

  return (
    <div className="flex items-center space-x-4 text-sm">
      <div className="flex items-center space-x-1">
        <span className="text-gray-500 dark:text-gray-400">Web interface:</span>
        <span className={`font-medium capitalize ${getStatusColor(webApiStatus)}`}>
          {webApiStatus}
        </span>
        <Icon
          icon={getStatusIcon(webApiStatus)}
          className={`${getStatusColor(webApiStatus)} ${
            webApiStatus === 'checking' ? 'animate-spin' : ''
          }`}
          size="sm"
        />
      </div>
      
      <div className="flex items-center space-x-1">
        <span className="text-gray-500 dark:text-gray-400">Webhook service:</span>
        <span className={`font-medium capitalize ${getStatusColor(webhookStatus)}`}>
          {webhookStatus}
        </span>
        <Icon
          icon={getStatusIcon(webhookStatus)}
          className={`${getStatusColor(webhookStatus)} ${
            webhookStatus === 'checking' ? 'animate-spin' : ''
          }`}
          size="sm"
        />
      </div>
      
      <div className="text-gray-400 dark:text-gray-500 text-xs">
        Checked at {lastCheck.toLocaleTimeString()}
      </div>
    </div>
  );
};

export default ConnectionStatus;