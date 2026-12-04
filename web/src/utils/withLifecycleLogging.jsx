import { useEffect, useEffectEvent } from 'react';
import logger from '../services/logger';

/**
 * Higher-order component that adds lifecycle logging to any component
 * This helps debug component mounting/unmounting issues
 */
const withLifecycleLogging = (Component, componentName) => {
  return function LoggedComponent(props) {
    // The mount log reads the props as they are when the component mounts
    const logMount = useEffectEvent(() => {
      logger.info(`[LIFECYCLE] ${componentName}: Mounting component`, {
        props: Object.keys(props),
        timestamp: new Date().toISOString(),
        pathname: window.location.pathname
      });
    });

    useEffect(() => {
      logMount();
      logger.debug(`[LIFECYCLE] ${componentName}: Component mounted successfully`);

      // Cleanup function - runs on unmount
      return () => {
        logger.info(`[LIFECYCLE] ${componentName}: Unmounting component`, {
          timestamp: new Date().toISOString(),
          pathname: window.location.pathname
        });
      };
    }, []);

    // Log any prop changes
    useEffect(() => {
      logger.debug(`[LIFECYCLE] ${componentName}: Props updated`, {
        propKeys: Object.keys(props),
        timestamp: new Date().toISOString()
      });
    }, [props]);

    // Log that we're about to render; the logger stamps each entry with its time
    logger.debug(`[LIFECYCLE] ${componentName}: Rendering component`);

    return <Component {...props} />;
  };
};

export default withLifecycleLogging;
