#!/usr/bin/env python3
"""
Jellynouncer Main Entry Point

This is the main entry point for the Jellynouncer application. It launches both 
the webhook service and web interface simultaneously, managing their lifecycle 
and ensuring proper shutdown handling.

The launcher uses multiprocessing to run both services in separate processes
and handles signals for graceful shutdown in Docker environments.

Services:
    - Webhook API: Receives webhooks from Jellyfin (port 1984)
    - Web Interface: Management UI and API (port 1985/9000)

Author: Mark Newton
Project: Jellynouncer
Version: 1.0.0
License: MIT
"""

import os
import sys
import asyncio
import signal
import platform
from multiprocessing import Process, set_start_method
from typing import Optional

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Set multiprocessing start method for Windows compatibility
# This doesn't affect Linux/Docker which already use 'fork' by default
if platform.system() == 'Windows':
    try:
        set_start_method('spawn', force=True)
    except RuntimeError:
        # Already set, ignore
        pass

from jellynouncer.utils import setup_logging, get_logger
from jellynouncer.network_utils import log_jellynouncer_startup


class ServiceLauncher:
    """Manages launching and coordinating both services"""
    
    def __init__(self):
        self.webhook_process: Optional[Process] = None
        self.web_process: Optional[Process] = None
        self.logger = None  # Will be initialized after setup_logging
        self.running = False
        self.single_service_mode = False  # Track if running single service
        
    def start_webhook_service(self):
        """Start the webhook service in a separate process"""
        try:
            # Set environment variable to indicate we're in a subprocess
            os.environ['JELLYNOUNCER_SUBPROCESS'] = 'webhook'
            
            # Setup logging for the subprocess but skip the banner
            log_level = os.environ.get("LOG_LEVEL", "INFO")
            log_dir = os.environ.get("LOG_DIR", "/app/logs")
            if not os.path.exists('/.dockerenv'):
                log_dir = "logs"
            
            # Import here since subprocess needs fresh import
            from jellynouncer.utils import setup_logging, get_logger
            setup_logging(log_level, log_dir)
            logger = get_logger("launcher.webhook_subprocess")
            
            # Import here to avoid circular imports
            from jellynouncer import webhook_api
            
            logger.info("Starting Webhook Service on port 1984...")
            
            # Run the webhook service
            import uvicorn
            from jellynouncer.security_middleware import proxy_settings
            uvicorn.run(
                "jellynouncer.webhook_api:app",
                host="0.0.0.0",
                port=1984,
                log_level=os.environ.get("LOG_LEVEL", "info").lower(),
                access_log=False,  # We have our own logging
                **proxy_settings()
            )
        except Exception as e:
            # Log to main log file for visibility
            import traceback
            try:
                logger = get_logger("launcher.webhook")
            except:
                # Fallback if logger isn't available
                print(f"Webhook service failed: {e}")
                traceback.print_exc()
            else:
                logger.error(f"Webhook service failed: {e}")
                logger.error(f"Full traceback:\n{traceback.format_exc()}")
            sys.exit(1)
    
    def start_web_service(self):
        """Start the web interface in a separate process"""
        # Log to stdout first before any imports
        print(f"[WEB SUBPROCESS] Starting web service process (PID: {os.getpid()})")
        
        try:
            # Set environment variable to indicate we're in a subprocess
            os.environ['JELLYNOUNCER_SUBPROCESS'] = 'web'
            print("[WEB SUBPROCESS] Environment variable set")
            
            # Setup logging for the subprocess but skip the banner
            log_level = os.environ.get("LOG_LEVEL", "INFO")
            log_dir = os.environ.get("LOG_DIR", "/app/logs")
            if not os.path.exists('/.dockerenv'):
                log_dir = "logs"
            print(f"[WEB SUBPROCESS] Log config: level={log_level}, dir={log_dir}")
            
            # Import here since subprocess needs fresh import
            print("[WEB SUBPROCESS] Importing logging utilities...")
            try:
                from jellynouncer.utils import setup_logging, setup_web_logging, get_logger, get_web_logger
                print("[WEB SUBPROCESS] Logging utilities imported successfully")
            except Exception as e:
                print(f"[WEB SUBPROCESS] ERROR importing logging utilities: {e}")
                import traceback
                traceback.print_exc()
                raise
            
            print("[WEB SUBPROCESS] Setting up web logging...")
            setup_web_logging(log_level, log_dir)
            logger = get_web_logger("launcher.web_subprocess")
            logger.info("Web logging initialized successfully")
            
            logger.info("Web service process started, importing web_api...")
            
            # Import here to avoid circular imports
            try:
                from jellynouncer import web_api
                logger.info("web_api imported successfully")
            except Exception as import_error:
                logger.error(f"Failed to import web_api: {import_error}")
                import traceback
                logger.error(traceback.format_exc())
                raise
            
            logger.info("Starting Web Interface on port 1985...")
            
            # Check if SSL is configured
            try:
                ssl_config = asyncio.run(web_api.get_ssl_config())
                logger.info(f"SSL config retrieved: ssl_enabled={ssl_config.get('ssl_context') is not None}")
            except Exception as ssl_error:
                logger.error(f"Failed to get SSL config: {ssl_error}")
                import traceback
                logger.error(traceback.format_exc())
                raise
            
            port = ssl_config.get("port", 1985)
            protocol = "https" if ssl_config.get("ssl_context") else "http"
            
            logger.info(f"Web Interface will be available at {protocol}://localhost:{port}")
            
            # Run the web interface
            import uvicorn
            from jellynouncer.security_middleware import proxy_settings
            logger.info(f"Starting uvicorn on port {port}...")
            uvicorn.run(
                "jellynouncer.web_api:app",
                host="0.0.0.0",
                port=port,
                ssl_keyfile=ssl_config.get("ssl_keyfile"),
                ssl_certfile=ssl_config.get("ssl_certfile"),
                log_level=os.environ.get("LOG_LEVEL", "info").lower(),
                access_log=False,  # We have our own logging
                **proxy_settings()
            )
        except Exception as e:
            # Log to main log file for visibility
            import traceback
            try:
                # Try to log to main log file
                from jellynouncer.utils import get_logger
                main_logger = get_logger("launcher.web")
                main_logger.error(f"Web service failed: {e}")
                main_logger.error(f"Full traceback:\n{traceback.format_exc()}")
            except:
                # Fallback if logger isn't available
                print(f"Web service failed: {e}")
                traceback.print_exc()
            sys.exit(1)
    
    def signal_handler(self, signum, frame):
        """Handle shutdown signals gracefully"""
        # frame parameter is required by signal handler signature but not used
        _ = frame
        if self.logger:
            self.logger.info(f"Received signal {signum}, shutting down services...")
        self.shutdown()
    
    def shutdown(self):
        """Shutdown both services gracefully"""
        self.running = False
        
        # In single service mode, the service runs in the main process
        # so we don't need to terminate subprocesses
        if self.single_service_mode:
            if self.logger:
                self.logger.info("Shutting down single service mode...")
            return
        
        if self.webhook_process and self.webhook_process.is_alive():
            if self.logger:
                self.logger.info("Stopping webhook service...")
            self.webhook_process.terminate()
            self.webhook_process.join(timeout=5)
            if self.webhook_process.is_alive():
                self.webhook_process.kill()
        
        if self.web_process and self.web_process.is_alive():
            if self.logger:
                self.logger.info("Stopping web interface...")
            self.web_process.terminate()
            self.web_process.join(timeout=5)
            if self.web_process.is_alive():
                self.web_process.kill()
        
        if self.logger:
            self.logger.info("All services stopped")
    
    def run(self):
        """Main entry point to run both services"""
        try:
            # Setup logging
            log_level = os.environ.get("LOG_LEVEL", "INFO")
            log_dir = os.environ.get("LOG_DIR", "/app/logs")
            if not os.path.exists('/.dockerenv'):
                log_dir = "logs"
            setup_logging(log_level, log_dir)
            
            # Now initialize the logger after setup_logging
            self.logger = get_logger("launcher")
            
            # Log startup banner
            log_jellynouncer_startup()
            
            self.logger.info("=" * 60)
            self.logger.info("Starting Jellynouncer Services")
            self.logger.info("=" * 60)
            
            # Setup signal handlers for graceful shutdown
            signal.signal(signal.SIGINT, self.signal_handler)
            signal.signal(signal.SIGTERM, self.signal_handler)
            
            # Check if we should run only one service (for development)
            # Get run mode from config or environment override
            from jellynouncer.config_models import ConfigurationValidator
            config_validator = ConfigurationValidator()
            config = config_validator.load_and_validate_config()
            run_mode = os.environ.get("JELLYNOUNCER_RUN_MODE", config.server.run_mode).lower()
            
            self.logger.info(f"Run mode determined: '{run_mode}'")
            self.logger.info(f"Web interface enabled: {config.web_interface.enabled}")
            
            if run_mode in ["all", "both"]:
                # Start both services
                self.webhook_process = Process(target=self.start_webhook_service)
                self.web_process = Process(target=self.start_web_service)
                
                self.webhook_process.start()
                self.web_process.start()
                
                self.logger.info("Both services started successfully")
                self.logger.info("Webhook Service: http://localhost:1984")
                self.logger.info("Web Interface: http://localhost:1985")
                
                # Wait for both processes
                self.running = True
                while self.running:
                    # Check if processes are still alive
                    if not self.webhook_process.is_alive():
                        self.logger.error("Webhook service died unexpectedly")
                        self.shutdown()
                        sys.exit(1)
                    
                    if not self.web_process.is_alive():
                        self.logger.error("Web interface died unexpectedly")
                        self.shutdown()
                        sys.exit(1)
                    
                    # Sleep briefly to avoid busy waiting
                    asyncio.run(asyncio.sleep(1))
                    
            elif run_mode == "webhook":
                # Run only webhook service
                self.logger.info("Running webhook service only")
                self.single_service_mode = True
                self.start_webhook_service()
                
            elif run_mode == "web":
                # Run only web interface
                self.logger.info("Running web interface only")
                self.single_service_mode = True
                self.start_web_service()
                
            else:
                self.logger.error(f"Unknown run mode: {run_mode}")
                self.logger.info("Valid modes: all, both, webhook, web")
                sys.exit(1)
                
        except KeyboardInterrupt:
            self.logger.info("Keyboard interrupt received")
            self.shutdown()
        except Exception as e:
            self.logger.error(f"Launcher error: {e}")
            self.shutdown()
            sys.exit(1)


def main():
    """Main entry point"""
    launcher = ServiceLauncher()
    launcher.run()


if __name__ == "__main__":
    main()