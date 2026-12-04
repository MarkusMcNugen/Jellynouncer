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
License: MIT
"""

import asyncio
import logging
import os
import sys
import signal
import time
from multiprocessing import Process
from typing import Optional

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from jellynouncer.utils import setup_logging, get_logger
from jellynouncer.network_utils import log_jellynouncer_startup
from jellynouncer.config_models import ConfigurationValidator, logging_settings


def start_webhook_service(log_level: str, log_dir: str) -> None:
    """Runs the webhook service, logging at log_level into log_dir"""
    try:
        # Set environment variable to indicate we're in a subprocess
        os.environ['JELLYNOUNCER_SUBPROCESS'] = 'webhook'

        # Setup logging for the subprocess but skip the banner
        # Import here since subprocess needs fresh import
        from jellynouncer.utils import setup_logging, get_logger
        setup_logging(log_level, log_dir)
        logger = get_logger("jellynouncer.launcher")

        # Import here to avoid circular imports
        from jellynouncer import webhook_api

        port = webhook_api.listener_port()
        logger.info(f"Starting Webhook Service on port {port}...")

        # Run the webhook service
        import uvicorn
        from jellynouncer.security_middleware import uvicorn_settings
        uvicorn.run(
            "jellynouncer.webhook_api:app",
            host="0.0.0.0",
            port=port,
            log_level=log_level.lower(),
            access_log=False,  # We have our own logging
            **uvicorn_settings()
        )
    except Exception as e:
        # Log to main log file for visibility
        import traceback
        try:
            logger = get_logger("jellynouncer.launcher")
        except Exception:
            # Fallback if logger isn't available
            print(f"Webhook service failed: {e}")
            traceback.print_exc()
        else:
            logger.error(f"Webhook service failed: {e}")
            logger.error(f"Full traceback:\n{traceback.format_exc()}")
        sys.exit(1)


def start_web_service(log_level: str, log_dir: str) -> None:
    """Runs the web interface, logging at log_level into log_dir"""
    try:
        # Set environment variable to indicate we're in a subprocess
        os.environ['JELLYNOUNCER_SUBPROCESS'] = 'web'

        # The web log is this process's only log: every component's lines go to it, the launcher's among them
        from jellynouncer.utils import setup_web_logging
        setup_web_logging(log_level, log_dir, every_component=True)
        logger = get_logger("jellynouncer.launcher")
        logger.info(f"Web service process started (PID {os.getpid()})")

        # Imported in the subprocess, which needs its own import
        from jellynouncer import web_api

        logger.info("Starting Web Interface...")

        # The port, and the certificate files when HTTPS is configured
        listener = web_api.listener_settings()

        port = listener["port"]
        protocol = "https" if "ssl_certfile" in listener else "http"

        logger.info(f"Web Interface will be available at {protocol}://localhost:{port}")

        # Run the web interface
        import uvicorn
        from jellynouncer.security_middleware import uvicorn_settings
        logger.info(f"Starting uvicorn on port {port}...")
        uvicorn.run(
            "jellynouncer.web_api:app",
            host="0.0.0.0",
            log_level=log_level.lower(),
            access_log=False,  # We have our own logging
            **listener,
            **uvicorn_settings()
        )
    except Exception as e:
        # Logged like the process's other lines, to the web log and the console; printed when that raises
        import traceback
        try:
            main_logger = get_logger("jellynouncer.launcher")
            main_logger.error(f"Web service failed: {e}")
            main_logger.error(f"Full traceback:\n{traceback.format_exc()}")
        except Exception:
            # Fallback if logger isn't available
            print(f"Web service failed: {e}")
            traceback.print_exc()
        sys.exit(1)


# The services a service process runs, by the name the launcher gives it
SERVICES = {"webhook": start_webhook_service, "web": start_web_service}


def run_as_service_process(service: str, log_level: str, log_dir: str) -> None:
    """A service process's entry: a stop signal ends the process by its default action, then the named service runs.
    The launcher's own handler acts on the launcher's processes and fails in a service process once its server has
    shut down and handed the signal back. The arguments are plain values because every start method but fork,
    forkserver (Linux's default) and spawn among them, pickles them for the new process."""
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    SERVICES[service](log_level, log_dir)


class ServiceLauncher:
    """Manages launching and coordinating both services"""
    
    def __init__(self):
        self.webhook_process: Optional[Process] = None
        self.web_process: Optional[Process] = None
        self.logger = None  # Will be initialized after setup_logging
        self.running = False
        self.single_service_mode = False  # Track if running single service
        # Both services log at this level to this directory, server.log_level and server.log_dir once run() has
        # read the configuration
        self.log_level, self.log_dir = logging_settings()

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
    
    def supervise(self) -> None:
        """
        Waits while both services run. A service that stops while the launcher is not shutting down stops the other
        and the launcher: with exit code 0 when a stop signal ended it (a signal can reach a service before the
        launcher's own handler runs), else with exit code 1.
        """
        self.running = True
        while self.running:
            for process, name in ((self.webhook_process, "Webhook service"), (self.web_process, "Web interface")):
                if process.is_alive() or not self.running:
                    continue
                if process.exitcode in (-signal.SIGTERM, -signal.SIGINT):
                    self.logger.info(f"{name} stopped by a signal, shutting down")
                    self.shutdown()
                    return
                self.logger.error(f"{name} died unexpectedly (exit code {process.exitcode})")
                self.shutdown()
                sys.exit(1)
            time.sleep(1)

    def run(self):
        """Main entry point to run both services"""
        try:
            # The configuration comes first: the log settings, the upgrade backup and the run mode are read from it
            config = ConfigurationValidator().load_and_validate_config()
            self.log_level, self.log_dir = logging_settings(config)

            # The webhook service owns jellynouncer.log and rotates it; the launcher appends to it
            setup_logging(self.log_level, self.log_dir, file_owner=False)

            # Now initialize the logger after setup_logging
            self.logger = get_logger("jellynouncer.launcher")

            # Log startup banner
            log_jellynouncer_startup()

            self.logger.info("=" * 60)
            self.logger.info("Starting Jellynouncer Services")
            self.logger.info("=" * 60)

            # Setup signal handlers for graceful shutdown
            signal.signal(signal.SIGINT, self.signal_handler)
            signal.signal(signal.SIGTERM, self.signal_handler)

            # The first start of a new version backs up before either service opens a database
            from jellynouncer import __version__
            from jellynouncer.backup_manager import back_up_before_upgrade
            asyncio.run(back_up_before_upgrade(config, __version__))

            # Check if we should run only one service (for development)
            # Get run mode from config or environment override
            run_mode = os.environ.get("JELLYNOUNCER_RUN_MODE", config.server.run_mode).lower()
            
            self.logger.info(f"Run mode determined: '{run_mode}'")

            if run_mode in ["all", "both"]:
                # Start both services
                self.webhook_process = Process(target=run_as_service_process,
                                               args=("webhook", self.log_level, self.log_dir))
                self.web_process = Process(target=run_as_service_process, args=("web", self.log_level, self.log_dir))
                
                self.webhook_process.start()
                self.web_process.start()
                
                self.logger.info("Both services started successfully")
                self.supervise()

            elif run_mode == "webhook":
                # Run only webhook service
                self.logger.info("Running webhook service only")
                self.single_service_mode = True
                start_webhook_service(self.log_level, self.log_dir)
                
            elif run_mode == "web":
                # Run only web interface
                self.logger.info("Running web interface only")
                self.single_service_mode = True
                start_web_service(self.log_level, self.log_dir)
                
            else:
                self.logger.error(f"Unknown run mode: {run_mode}")
                self.logger.info("Valid modes: all, both, webhook, web")
                sys.exit(1)
                
        except KeyboardInterrupt:
            (self.logger or logging.getLogger("jellynouncer.launcher")).info("Keyboard interrupt received")
            self.shutdown()
        except Exception as e:
            # Logging may not be set up yet when setting it up is what failed
            (self.logger or logging.getLogger("jellynouncer.launcher")).error(f"Launcher error: {e}", exc_info=True)
            self.shutdown()
            sys.exit(1)


def main():
    """Main entry point"""
    launcher = ServiceLauncher()
    launcher.run()


if __name__ == "__main__":
    main()