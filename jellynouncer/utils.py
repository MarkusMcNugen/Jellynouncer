#!/usr/bin/env python3
"""
Jellynouncer Utilities Module

This module provides shared utility functions including logging setup and common helpers
used throughout the Jellynouncer application. It consolidates cross-cutting concerns
like logging configuration to prevent code duplication and ensure consistency.

The primary purpose is to provide a centralized location for utility functions that
don't belong to any specific service component but are needed across the application.
This promotes code reuse and maintains consistent behavior for common operations.

Functions:
    setup_logging: Configure logging with rotation and custom formatting
    get_logger: Retrieve existing logger instances by name
    format_bytes: Convert byte counts to human-readable format
    sanitize_filename: Clean filenames for safe filesystem usage

Author: Mark Newton
Project: Jellynouncer
License: MIT
"""

import json
import logging
import logging.handlers
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Tuple

# A terminal color or style code a message written for the console can carry; log files keep the text without it
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# Try to import colorama for colored output
try:
    import colorama
    from colorama import Fore, Style
    COLORAMA_AVAILABLE = True
except ImportError:
    COLORAMA_AVAILABLE = False
    # Define dummy classes to prevent reference errors
    colorama = None
    
    class Fore:
        """Dummy Fore class when colorama is not available."""
        BLACK = ''
        RED = ''
        GREEN = ''
        YELLOW = ''
        BLUE = ''
        MAGENTA = ''
        CYAN = ''
        WHITE = ''
        RESET = ''
    
    class Style:
        """Dummy Style class when colorama is not available."""
        DIM = ''
        NORMAL = ''
        BRIGHT = ''
        RESET_ALL = ''


def interpolate_color(start_rgb, end_rgb, position):
    """
    Interpolate between two RGB colors based on position (0.0 to 1.0).
    
    Args:
        start_rgb: Tuple of (r, g, b) for start color
        end_rgb: Tuple of (r, g, b) for end color  
        position: Float between 0.0 and 1.0
        
    Returns:
        Tuple of interpolated (r, g, b) values
    """
    r = int(start_rgb[0] + (end_rgb[0] - start_rgb[0]) * position)
    g = int(start_rgb[1] + (end_rgb[1] - start_rgb[1]) * position)
    b = int(start_rgb[2] + (end_rgb[2] - start_rgb[2]) * position)
    return r, g, b


def rgb_to_ansi(r, g, b):
    """
    Convert RGB values to ANSI 256-color escape code.
    
    Args:
        r, g, b: RGB values (0-255)
        
    Returns:
        ANSI escape code string
    """
    return f"\033[38;2;{r};{g};{b}m"


# Jellyfin gradient colors
JELLYFIN_PURPLE_RGB = (170, 92, 195)  # #AA5CC3
JELLYFIN_BLUE_RGB = (0, 164, 220)     # #00A4DC

# Track gradient message groups and their positions
gradient_message_tracker = {
    'webhook_init': {
        'messages': [
            "=" * 60,
            "🚀 WebhookService initialization completed successfully!",
            "Service is ready to process Jellyfin webhooks",
            "=" * 60
        ],
        'current_index': 0
    },
    'app_startup': {
        'messages': [
            "Jellynouncer app started successfully",
            "=" * 60,
            "🎬 Jellynouncer is ready to receive webhooks!",
            "Send webhooks to:",  # Partial match for dynamic content
            "Health check:",       # Partial match for dynamic content
            "Also available on:",  # Optional, partial match
            "=" * 60
        ],
        'current_index': 0,
        'debug_messages': [  # Debug messages that appear in this section
            "Primary IP detected via external route:",
            "Local hostname:",
            "Hostname",
            "Total interfaces discovered:",
            "User-friendly interfaces:"
        ]
    },
    'jellyfin_logo': {
        'messages': [
            "                                                                     ",
            "                                                                     ",
            "                                _@@@@p,                              ",
            "                              _@@@@@@@@g                             ",
            "                            _@@@@@@@@@@@@g                           ",
            "                          _@@@@@@@@@@@@@@@@L                         ",
            "                         g@@@@@@@@@@@@@@@@@@@,                       ",
            "                       _@@@@@@@@@B\"\"%@@@@@@@@@b                      ",
            "                      g@@@@@@@@P      '@@@@@@@@@_                    ",
            "                    _@@@@@@@@@          \\@@@@@@@@p                   ",
            "                   /@@@@@@@@/             @@@@@@@@@                  ",
            "                  @@@@@@@@D                \"@@@@@@@@_                ",
            "                ,@@@@@@@@/                   @@@@@@@@a               ",
            "               /@@@@@@@@          _gg_    ,_  T@@@@@@@@              ",
            "              j@@@@@@@P          /@ @@@L   '8g '@@@@@@@@             ",
            "             @@@@@@@@/          @@| @@@@g 0g  @L @@@@@@@@,           ",
            "            @@@@@@@@          o@@@| ==B@@h  @, @, %@@@@@@@L          ",
            "          ,@@@@@@@@       __@@@@@@@     @@, [@ @]  T@@@@@@@L         ",
            "         ,@@@@@@@W  __g@@@@@@@@@@@@,    @@@ (/ @'   \\@@@@@@@L        ",
            "        ,@@@@@@@D _@@@@@@@@@@@@@@@@@  ~@@@@   (F     \\@@@@@@@1       ",
            "       ,@@@@@@@D  @@@@@@@@@@@@@@@@@@@_'@@@@           \\@@@@@@@l      ",
            "      ,@@@@@@@W   \"@@@@@@@D>\"\"  '\"<4@@@_\"@P            \\@@@@@@@L     ",
            "      @@@@@@@@         _og@@           \"=\"              T@@@@@@@\\    ",
            "     @@@@@@@@           @@@@L                            @@@@@@@@,   ",
            "    @@@@@@@@g            Q@@@g                           '@@@@@@@@   ",
            "   /@@@@@@@@@_            0@@@@                         _g@@@@@@@@@  ",
            "   @@@@@@@@@@@@@g____      \"\"                    ____g@@@@@@@@@@@@@, ",
            "  |@@@@@@@@@@@@@@@@@@@@@@@@gggggggggggggggg@@@@@@@@@@@@@@@@@@@@@@@@@ ",
            "  '@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@P ",
            "   '0@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@B\"  ",
            "        \"<4B@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@B=\"       ",
            "                   \"\"\"\"===4BBBB@@@@@@@@@BBBBP==*\"\"\"\"                 ",
            "                                                                     "
        ],
        'current_index': 0
    }
}


def log_timestamp(created: float) -> str:
    """A log record's time. With TZ set, as Docker containers set it, local time with the zone's abbreviation at
    that moment (EST in winter, EDT in summer); otherwise UTC."""
    if os.environ.get('TZ'):
        return datetime.fromtimestamp(created).astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')
    return datetime.fromtimestamp(created, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')


def with_traceback(formatter: logging.Formatter, record: logging.LogRecord, text: str) -> str:
    """A formatted log line followed by the record's traceback and stack, as logging.Formatter.format adds them,
    so logger.error(..., exc_info=True) keeps its traceback."""
    if record.exc_info and not record.exc_text:
        record.exc_text = formatter.formatException(record.exc_info)
    if record.exc_text:
        text = f"{text}\n{record.exc_text}"
    if record.stack_info:
        text = f"{text}\n{formatter.formatStack(record.stack_info)}"
    return text


def configured_color_flags() -> Tuple[bool, bool]:
    """
    force_color_output and disable_color_output from the configuration file's server section, read without
    validating the rest of the configuration, which logging setup must not do. The file is
    /app/config/config.json, or config/config.json under the working directory; (False, False) when neither
    is there or the file cannot be read as a JSON object.
    """
    for path in (Path("/app/config/config.json"), Path("config/config.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return False, False
        server = data.get("server") if isinstance(data, dict) else None
        if not isinstance(server, dict):
            return False, False
        return bool(server.get("force_color_output", False)), bool(server.get("disable_color_output", False))
    return False, False


def setup_logging(log_level: str = "INFO", log_dir: str = "/app/logs", file_owner: bool = True) -> logging.Logger:
    """
    Set up logging with rotation and custom formatting.

    This function configures Python's logging system for production use with both
    console and file output. It's designed to provide detailed logging information
    while managing disk space usage through automatic log rotation.

    **Understanding Python Logging for Beginners:**

    Python's logging system allows applications to record events, errors, and
    diagnostic information. Key concepts:

    - **Loggers**: Named loggers that generate log messages
    - **Handlers**: Direct log messages to destinations (console, files, etc.)
    - **Formatters**: Control the format of log messages
    - **Levels**: Control message severity (DEBUG < INFO < WARNING < ERROR < CRITICAL)

    **Log Rotation Explained:**
    Without rotation, log files grow indefinitely and can fill up disk space.
    Log rotation automatically manages this by:
    - Creating new log files when current ones reach size limits
    - Keeping a fixed number of backup files
    - Automatically deleting the oldest files when limits are exceeded

    **Custom Formatting:**
    This function uses a structured log format with brackets for easy parsing:
    `[timestamp] [user] [level] [component] message`

    This format is both human-readable and machine-parseable for log analysis tools.

    **Logging Configuration:**
    - Console Handler: Shows messages at specified level for immediate feedback
    - File Handler: Stores all messages with automatic rotation
    - Custom Formatter: Structured format with UTC timestamps
    - Rotation: 10MB per file, 5 backup files (50MB total maximum)

    Args:
        log_level (str): Python logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL).
            Both console and file handlers will use this level.
        log_dir (str): Directory path where log files will be stored.
            Created automatically if it doesn't exist.

    Returns:
        logging.Logger: Configured logger instance ready for use throughout the application

    Raises:
        ValueError: If log_level is not a valid Python logging level
        PermissionError: If log directory cannot be created or accessed

    Example:
        ```python
        # Basic setup for production
        logger = setup_logging("INFO", "/var/logs/jellynouncer")
        logger.info("Application starting up")
        logger.error("Database connection failed", exc_info=True)

        # Debug setup for development
        debug_logger = setup_logging("DEBUG", "./logs")
        debug_logger.debug("Detailed debugging information")
        debug_logger.warning("This is a warning message")

        # The logger will create structured output like:
        # [2025-01-15 10:30:45 UTC] [system] [INFO] [jellynouncer] Application starting up
        # [2025-01-15 10:30:46 UTC] [system] [ERROR] [jellynouncer] Database connection failed
        ```

    Note:
        This function should only be called once during application startup.
        Multiple calls will create duplicate log handlers, resulting in
        duplicate log messages. Use get_logger() to retrieve the configured
        logger in other parts of the application.

        The function uses RotatingFileHandler to automatically manage log file
        sizes and keep old logs as backup files. This prevents logs from
        consuming unlimited disk space over time.
    """
    # Validate log level first
    valid_levels = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
    log_level_upper = log_level.upper()
    if log_level_upper not in valid_levels:
        raise ValueError(f"Invalid log level '{log_level}'. Must be one of: {valid_levels}")

    # Convert string to logging constant
    numeric_level = getattr(logging, log_level_upper)

    # Create logs directory if it doesn't exist with error handling
    log_path = Path(log_dir)
    try:
        log_path.mkdir(parents=True, exist_ok=True)
    except PermissionError as e:
        raise PermissionError(f"Cannot create log directory '{log_dir}': {e}")

    # Initialize colorama if available - colors on by default in Docker
    use_colors = False
    
    # The color settings from the configuration file
    config_force_color, config_disable_color = configured_color_flags()
    
    # Store debug messages to log after logger is set up
    color_debug_messages = []
    color_debug_messages.append("=" * 60)
    color_debug_messages.append("Color initialization starting...")
    color_debug_messages.append(f"Colorama available: {COLORAMA_AVAILABLE}")
    color_debug_messages.append(f"Config force_color_output: {config_force_color}")
    color_debug_messages.append(f"Config disable_color_output: {config_disable_color}")
    
    # Initialize variables with defaults to avoid "referenced before assignment" warnings
    in_docker = False
    has_tty = False
    force_no_color = config_disable_color  # Use config setting as base
    
    if COLORAMA_AVAILABLE:
        # Check if colors are explicitly disabled via NO_COLOR environment variable or config
        env_no_color = os.environ.get('NO_COLOR', '').lower() in ('1', 'true', 'yes')
        force_no_color = env_no_color or config_disable_color
        color_debug_messages.append(f"NO_COLOR environment variable: {os.environ.get('NO_COLOR', 'not set')}")
        color_debug_messages.append(f"Force no color: {force_no_color} (env: {env_no_color}, config: {config_disable_color})")
        
        # Check if we're in Docker (by checking for /.dockerenv file)
        in_docker = os.path.exists('/.dockerenv')
        color_debug_messages.append(f"Docker environment detected (/.dockerenv exists): {in_docker}")
        
        # Check if we have a TTY
        has_tty = hasattr(sys.stdout, 'isatty') and sys.stdout.isatty()
        color_debug_messages.append(f"TTY detected: {has_tty}")
        color_debug_messages.append(f"stdout type: {type(sys.stdout)}")
        
        # Check TERM environment variable
        term_var = os.environ.get('TERM', 'not set')
        color_debug_messages.append(f"TERM environment variable: {term_var}")
        
        # Check FORCE_COLOR environment variable
        force_color_var = os.environ.get('FORCE_COLOR', 'not set')
        color_debug_messages.append(f"FORCE_COLOR environment variable: {force_color_var}")
        
        # Determine if we should use colors
        if force_no_color:
            # User explicitly disabled colors
            color_debug_messages.append("Colors DISABLED: NO_COLOR environment variable is set")
            use_colors = False
        elif in_docker:
            # Always force colors in Docker environments
            # Use strip=False to keep colors even without TTY
            # Use convert=False to prevent colorama from converting/stripping codes
            color_debug_messages.append("Colors ENABLED: Docker environment detected, forcing colors")
            color_debug_messages.append("Initializing colorama with: autoreset=True, strip=False, convert=False")
            colorama.init(autoreset=True, strip=False, convert=False)
            use_colors = True
        elif has_tty:
            # Normal TTY environment (not Docker)
            color_debug_messages.append("Colors ENABLED: TTY detected")
            color_debug_messages.append("Initializing colorama with: autoreset=True (standard mode)")
            colorama.init(autoreset=True)
            use_colors = True
        elif os.environ.get('FORCE_COLOR', '').lower() in ('1', 'true', 'yes') or config_force_color:
            # Allow forcing colors even in non-Docker, non-TTY environments if needed
            source = "FORCE_COLOR environment variable" if os.environ.get('FORCE_COLOR', '').lower() in ('1', 'true', 'yes') else "config.server.force_color_output"
            color_debug_messages.append(f"Colors ENABLED: {source} is set")
            color_debug_messages.append("Initializing colorama with: autoreset=True, strip=False, convert=False")
            colorama.init(autoreset=True, strip=False, convert=False)
            use_colors = True
        else:
            color_debug_messages.append("Colors DISABLED: No TTY, not in Docker, and FORCE_COLOR not set")
    else:
        color_debug_messages.append("Colors DISABLED: Colorama module not available")
    
    color_debug_messages.append(f"Final decision - use_colors: {use_colors}")
    color_debug_messages.append("=" * 60)
    
    
    class BracketFormatter(logging.Formatter):
        """
        Custom log formatter that uses brackets for structured, readable output.

        This nested class creates a custom formatter that generates consistent,
        structured log messages. The bracket format makes it easy to parse logs
        programmatically while remaining human-readable. When colorama is available
        and we're in a suitable environment, it adds color coding by log level.
        """
        
        def __init__(self, use_color_output=False):
            """Initialize formatter with color support option."""
            super().__init__()
            self.use_colors = use_color_output
            
            # Only set up colors if requested
            if self.use_colors and COLORAMA_AVAILABLE:
                # Color mappings for different log levels
                self.LEVEL_COLORS = {
                    'DEBUG': Fore.CYAN,
                    'INFO': Fore.GREEN,
                    'WARNING': Fore.YELLOW,
                    'ERROR': Fore.RED,
                    'CRITICAL': Fore.RED + Style.BRIGHT
                }
                # Component colors for better visual separation
                self.COMPONENT_COLOR = Fore.BLUE
                self.TIMESTAMP_COLOR = Fore.WHITE + Style.DIM
                self.USER_COLOR = Fore.MAGENTA
                self.RESET = Style.RESET_ALL
            else:
                # No colors for file output or when disabled
                self.LEVEL_COLORS = {
                    'DEBUG': '',
                    'INFO': '',
                    'WARNING': '',
                    'ERROR': '',
                    'CRITICAL': ''
                }
                self.COMPONENT_COLOR = ''
                self.TIMESTAMP_COLOR = ''
                self.USER_COLOR = ''
                self.RESET = ''

        def format(self, record: logging.LogRecord) -> str:
            """
            Format log record with structured bracket format and optional colors.

            This method is called automatically by the logging system for each
            log message. It extracts information from the LogRecord and formats
            it according to our structured format, with color coding when available.

            Args:
                record (LogRecord): Log record containing message and metadata

            Returns:
                str: Formatted log message ready for output, optionally with ANSI color codes

            Example:
                Input LogRecord with message "Database connected"
                Output: "[2025-01-15 10:30:45 UTC][system][INFO][jellynouncer.db] Database connected"
                (with green coloring for INFO level when colors are enabled)
            """
            timestamp = log_timestamp(record.created)

            # User context available via getattr(record, 'user', 'system') if needed
            # This allows tracking which user or process generated the log message
            
            # Check if this is a gradient message
            is_gradient_message = False
            gradient_color = None
            message_text = record.getMessage()
            
            if self.use_colors and record.name in ['jellynouncer.webhook', 'jellynouncer', 'jellynouncer.logo']:
                # Check webhook initialization messages
                if record.name == 'jellynouncer.webhook':
                    for idx, msg in enumerate(gradient_message_tracker['webhook_init']['messages']):
                        if msg in message_text:
                            # Calculate gradient position for this message
                            total_msgs = len(gradient_message_tracker['webhook_init']['messages'])
                            position = idx / (total_msgs - 1) if total_msgs > 1 else 0
                            rgb = interpolate_color(JELLYFIN_PURPLE_RGB, JELLYFIN_BLUE_RGB, position)
                            gradient_color = rgb_to_ansi(*rgb)
                            is_gradient_message = True
                            break
                
                # Check app startup messages
                elif record.name == 'jellynouncer':
                    # First check for debug messages in the startup sequence
                    for debug_msg in gradient_message_tracker['app_startup'].get('debug_messages', []):
                        if debug_msg in message_text and record.levelname == 'DEBUG':
                            # Find position in the main message sequence
                            # Debug messages get colored based on their position in the sequence
                            # They appear after "🎬 Jellynouncer is ready" and before the final separator
                            position = 0.5  # Middle of gradient for debug messages
                            rgb = interpolate_color(JELLYFIN_PURPLE_RGB, JELLYFIN_BLUE_RGB, position)
                            gradient_color = rgb_to_ansi(*rgb)
                            is_gradient_message = True
                            break
                    
                    # Check for main startup messages
                    if not is_gradient_message:
                        for idx, msg in enumerate(gradient_message_tracker['app_startup']['messages']):
                            if msg in message_text or (msg == "=" * 60 and message_text == "=" * 60):
                                # Calculate gradient position for this message
                                total_msgs = len(gradient_message_tracker['app_startup']['messages'])
                                position = idx / (total_msgs - 1) if total_msgs > 1 else 0
                                rgb = interpolate_color(JELLYFIN_PURPLE_RGB, JELLYFIN_BLUE_RGB, position)
                                gradient_color = rgb_to_ansi(*rgb)
                                is_gradient_message = True
                                break
                
                # Check for Jellyfin logo ASCII art
                elif record.name == 'jellynouncer.logo':
                    for idx, msg in enumerate(gradient_message_tracker['jellyfin_logo']['messages']):
                        if message_text == msg:
                            # Calculate gradient position for this line
                            total_msgs = len(gradient_message_tracker['jellyfin_logo']['messages'])
                            position = idx / (total_msgs - 1) if total_msgs > 1 else 0
                            rgb = interpolate_color(JELLYFIN_PURPLE_RGB, JELLYFIN_BLUE_RGB, position)
                            gradient_color = rgb_to_ansi(*rgb)
                            is_gradient_message = True
                            break
            
            # Get the appropriate color for this log level (if not gradient)
            if not is_gradient_message:
                level_color = self.LEVEL_COLORS.get(record.levelname, '')
            else:
                level_color = gradient_color  # Use gradient color for the message

            # Format the complete log message with structured brackets
            if self.use_colors:
                if is_gradient_message:
                    # Special gradient formatting
                    formatted = (
                        f"{self.TIMESTAMP_COLOR}[{timestamp}]{self.RESET}"
                        #f"{self.USER_COLOR}[{user}]{self.RESET}"
                        f"{gradient_color}[{record.levelname}]{self.RESET}"
                        f"{self.COMPONENT_COLOR}[{record.name}]{self.RESET} "
                        f"{gradient_color}{message_text}{self.RESET}"
                    )
                else:
                    # Regular colored format for Docker/TTY environments
                    formatted = (
                        f"{self.TIMESTAMP_COLOR}[{timestamp}]{self.RESET}"
                        #f"{self.USER_COLOR}[{user}]{self.RESET}"
                        f"{level_color}[{record.levelname}]{self.RESET}"
                        f"{self.COMPONENT_COLOR}[{record.name}]{self.RESET} "
                        f"{level_color}{message_text}{self.RESET}"
                    )
            else:
                # Format the log line with the info we'd prefer to display
                # formatted = f"[{timestamp}][{user}][{record.levelname}][{record.name}] {message_text}"
                # Format the log line to exclude the user bracket.
                formatted = f"[{timestamp}][{record.levelname}][{record.name}] {ANSI_ESCAPE.sub('', message_text)}"

            return with_traceback(self, record, formatted)

    # Create the main application logger with the specified name
    logger = logging.getLogger("jellynouncer")
    
    # Check if logging is already set up
    if logger.handlers:
        # Just update the level if needed
        logger.setLevel(numeric_level)
        # Still return the logger but don't reconfigure
        return logger
    
    logger.setLevel(numeric_level)

    # Clear any existing handlers to prevent duplicate logs during testing/development
    # This is important if setup_logging() is called multiple times
    logger.handlers.clear()

    # Console handler for immediate feedback during development and debugging
    # Shows messages on the terminal/console for real-time monitoring
    console_handler = logging.StreamHandler()
    console_handler.setLevel(numeric_level)  # Use specified log level instead of hardcoded INFO
    # Use colored formatter for console output
    bracket_formatter = BracketFormatter(use_color_output=use_colors)
    console_handler.setFormatter(bracket_formatter)
    logger.addHandler(console_handler)

    # Rotating file handler to prevent logs from consuming unlimited disk space
    # This is crucial for production deployments that run continuously
    log_file_path = log_path / "jellynouncer.log"
    file_handler = None  # Initialize to None to avoid reference before assignment
    try:
        # One process owns the file and rotates it; another process sharing it (the launcher, file_owner=False)
        # appends through a handler that reopens the file once the owner has rotated it, since two rotating
        # handlers on one file rename it under each other
        if file_owner:
            file_handler = logging.handlers.RotatingFileHandler(
                filename=log_file_path,
                maxBytes=10 * 1024 * 1024,  # 10MB per file (reasonable size for analysis)
                backupCount=5,  # Keep 5 backup files (jellynouncer.log.1, .2, etc.)
                encoding='utf-8',  # Ensure proper encoding for international characters
                mode='a'  # Append mode - preserves logs across service restarts
            )
        else:
            file_handler = logging.handlers.WatchedFileHandler(filename=log_file_path, encoding='utf-8', mode='a')
        file_handler.setLevel(numeric_level)  # Use specified log level for files
        # Use plain formatter for file output (no color codes)
        file_handler.setFormatter(BracketFormatter(use_color_output=False))
        logger.addHandler(file_handler)
    except PermissionError as e:
        # If we can't create file handler, log to console only
        logger.error(f"Cannot create log file '{log_file_path}': {e}")
        logger.warning("Continuing with console logging only")

    # Disable uvicorn's access logger to avoid duplication with our custom logging
    # Uvicorn is the ASGI server that runs FastAPI applications
    logging.getLogger("uvicorn.access").disabled = True

    # Apply colored formatter to any existing jellynouncer loggers
    # This handles loggers that were created before setup_logging was called
    for logger_name in list(logging.Logger.manager.loggerDict.keys()):
        if logger_name.startswith("jellynouncer") and logger_name != "jellynouncer" and logger_name != "jellynouncer.init":
            existing_logger = logging.getLogger(logger_name)
            # Clear any existing handlers
            existing_logger.handlers.clear()
            # Add our colored console handler
            existing_logger.addHandler(console_handler)
            # Add file handler if it was created
            if file_handler is not None:
                existing_logger.addHandler(file_handler)
            # Set the level
            existing_logger.setLevel(numeric_level)
            # Prevent propagation to avoid duplicate logs
            existing_logger.propagate = False

    # Output the color debug messages now that logger is set up (only in DEBUG mode)
    if numeric_level <= logging.DEBUG:
        for msg in color_debug_messages:
            logger.debug(msg)
    
    # Log the configuration for verification and debugging
    # This helps administrators verify logging is set up correctly
    logger.info("=" * 60)
    logger.info("Jellynouncer Logging Configuration")
    logger.info("=" * 60)
    logger.info(f"Log Level: {log_level_upper}")
    logger.info(f"Log Directory: {log_dir}")
    logger.info(f"Main Log File: {log_file_path}")
    logger.info(f"Max Log Size: 10MB per file")
    logger.info(f"Backup Count: 5 files")
    logger.info(f"Total Storage: 50MB maximum")
    logger.info(f"Total Handlers: {len(logger.handlers)}")
    
    # Determine color status message
    if use_colors:
        if in_docker:
            color_status = 'Enabled (Docker environment detected)'
        elif has_tty:
            color_status = 'Enabled (TTY detected)'
        elif os.environ.get('FORCE_COLOR', '').lower() in ('1', 'true', 'yes'):
            color_status = 'Enabled (FORCE_COLOR set)'
        else:
            color_status = 'Enabled'
    else:
        if force_no_color:
            color_status = 'Disabled (NO_COLOR set)'
        elif not COLORAMA_AVAILABLE:
            color_status = 'Disabled (colorama not available)'
        else:
            color_status = 'Disabled (no TTY/Docker detected)'
    
    logger.info(f"Color Support: {color_status}")

    # List each handler for diagnostic purposes
    for handler_idx, handler in enumerate(logger.handlers):
        logger.info(f"Handler {handler_idx + 1}: {type(handler).__name__} - Level: {logging.getLevelName(handler.level)}")

    # The color legend is a single informational line, so that starting up never writes a warning or an error
    if use_colors:
        logger.info("Log lines are colored by level: debug cyan, info green, warning yellow, error red")
    else:
        logger.debug("DEBUG level logging is working - visible when log level is DEBUG")
        logger.info("INFO level logging is working")

    logger.info("=" * 60)

    return logger


def display_jellyfin_logo() -> None:
    """
    Display the Jellyfin ASCII art logo with gradient coloring.
    
    This function outputs the Jellyfin logo line by line with gradient
    coloring from purple to blue. It's meant to be called after the
    "Jellynouncer app started successfully" message.
    """
    logo_logger = logging.getLogger("jellynouncer.logo")
    
    # Output each line of the logo
    for line in gradient_message_tracker['jellyfin_logo']['messages']:
        logo_logger.info(line)


def get_logger(name: str = "jellynouncer") -> logging.Logger:
    """
    Get an existing logger instance by name.

    This function retrieves a logger that should have been previously configured
    by setup_logging(). It's used throughout the application to get consistent
    logging without reconfiguring the logging system.

    **Why Use This Function:**
    - Avoids reconfiguring logging multiple times
    - Ensures consistent logger names across the application
    - Provides a central point to modify logger retrieval if needed
    - Makes it easy to create component-specific loggers

    **Logger Naming Convention:**
    Logger names use a hierarchical structure with dots:
    - "jellynouncer" - Main application logger
    - "jellynouncer.database" - Database operations
    - "jellynouncer.discord" - Discord notifications
    - "jellynouncer.jellyfin" - Jellyfin API operations

    This hierarchy allows fine-grained control over logging levels for different
    components if needed in the future.

    Args:
        name (str): Logger name to retrieve. Defaults to main application logger.

    Returns:
        logging.Logger: Logger instance (may be newly created if name doesn't exist)

    Example:
        ```python
        # Get main application logger
        logger = get_logger()
        logger.info("Main application event")

        # Get component-specific logger
        db_logger = get_logger("jellynouncer.database")
        db_logger.debug("Database query executed")

        # Get Discord service logger
        discord_logger = get_logger("jellynouncer.discord")
        discord_logger.info("Notification sent to Discord")
        ```

    Note:
        If the requested logger name doesn't exist, Python's logging system
        will create it automatically. However, it will inherit configuration
        from its parent logger in the hierarchy, so the main logger should
        be configured first with setup_logging().
    """
    logger = logging.getLogger(name)
    
    # If this is a jellynouncer logger and the root logger has colored handlers,
    # ensure this logger uses them too
    if name.startswith("jellynouncer"):
        root_logger = logging.getLogger("jellynouncer")
        
        # If root has handlers but this logger doesn't, share the handlers
        if root_logger.handlers and not logger.handlers:
            # Share the same handlers to ensure consistent formatting
            for handler in root_logger.handlers:
                logger.addHandler(handler)
            logger.setLevel(root_logger.level)
            # Prevent propagation to avoid duplicate logs
            logger.propagate = False
    
    return logger


# The page log: the lines the web interface's pages send, which anyone who can reach it may send, in a file of their
# own so they can never rotate the server's lines out of the web log
CLIENT_LOGGER = "jellynouncer.client"
CLIENT_LOG_FILE = "jellynouncer-client.log"


def get_client_logger() -> logging.Logger:
    """The page log's logger, which setup_client_logging gives its file."""
    return logging.getLogger(CLIENT_LOGGER)


def setup_client_logging(numeric_level: int, log_path: Path, formatter: logging.Formatter) -> logging.Logger:
    """The logger for the lines the web interface's pages send: written to CLIENT_LOG_FILE in log_path alone, 10 MB
    at a time with the two earlier files kept, and to no other log and not to the console."""
    client_logger = logging.getLogger(CLIENT_LOGGER)
    client_logger.setLevel(numeric_level)
    client_logger.propagate = False
    client_log_file = os.path.abspath(log_path / CLIENT_LOG_FILE)
    if not any(isinstance(handler, logging.handlers.RotatingFileHandler) and handler.baseFilename == client_log_file
               for handler in client_logger.handlers):
        file_handler = logging.handlers.RotatingFileHandler(client_log_file, maxBytes=10 * 1024 * 1024, backupCount=2,
                                                            encoding="utf-8")
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(formatter)
        client_logger.addHandler(file_handler)
    return client_logger


def setup_web_logging(log_level: str = "INFO", log_dir: str = "/app/logs",
                      every_component: bool = False) -> logging.Logger:
    """
    Set up separate logging for web components, and the page log for the lines the web interface's pages send.

    This function creates a dedicated logger for web-related components that writes
    to jellynouncer-web.log instead of the main jellynouncer.log file, and the page
    log's logger, which writes jellynouncer-client.log alone (setup_client_logging).
    
    Now includes colored console output matching the main logging setup.
    
    Args:
        log_level (str): Python logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        log_dir (str): Directory path where log files will be stored
        every_component (bool): The web log is this process's only log, so the lines of its other components, such
            as backups and certificates, are written to it and to the console as well. For the web interface's
            process, which keeps no main log.

    Returns:
        logging.Logger: Configured logger instance for web components
        
    Example:
        ```python
        # In web_api.py
        web_logger = setup_web_logging("INFO", "/app/logs")
        web_logger.info("Web interface started")
        
        # For the lines the pages send
        client_logger = logging.getLogger(CLIENT_LOGGER)
        client_logger.info("Client log received")
        ```
    """
    # Don't call setup_logging here as it will cause web logs to inherit main handlers
    # We'll set up our own console handler for web logs
    
    # Now set up a separate file handler for web logs
    valid_levels = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
    log_level_upper = log_level.upper()
    if log_level_upper not in valid_levels:
        raise ValueError(f"Invalid log level '{log_level}'. Must be one of: {valid_levels}")
    
    numeric_level = getattr(logging, log_level_upper)
    
    # Create logs directory if it doesn't exist
    log_path = Path(log_dir)
    try:
        log_path.mkdir(parents=True, exist_ok=True)
    except PermissionError as e:
        raise PermissionError(f"Cannot create log directory '{log_dir}': {e}")
    
    # Get the web logger
    web_logger = logging.getLogger("jellynouncer.web")
    web_logger.setLevel(numeric_level)
    
    # IMPORTANT: Prevent propagation to parent logger to avoid logs appearing in main log file
    web_logger.propagate = False
    
    # Add a separate file handler specifically for jellynouncer-web.log
    web_log_file = log_path / "jellynouncer-web.log"
    try:
        web_file_handler = logging.handlers.RotatingFileHandler(
            filename=web_log_file,
            maxBytes=10 * 1024 * 1024,  # 10MB per file
            backupCount=5,  # Keep 5 backup files
            encoding='utf-8',
            mode='a'
        )
        web_file_handler.setLevel(numeric_level)
        
        # Simple formatter for file (no colors in files)
        class SimpleWebFormatter(logging.Formatter):
            """Simple formatter for web log files."""
            def format(self, record):
                timestamp = log_timestamp(record.created)
                
                return with_traceback(self, record, f"[{timestamp}][{record.levelname}][{record.name}] "
                                                    f"{ANSI_ESCAPE.sub('', record.getMessage())}")
        
        formatter = SimpleWebFormatter()
        web_file_handler.setFormatter(formatter)
        
        # Check if handler already exists to avoid duplicates
        handler_exists = any(isinstance(h, logging.handlers.RotatingFileHandler) and 
                            h.baseFilename == str(web_log_file) 
                            for h in web_logger.handlers)
        
        if not handler_exists:
            web_logger.addHandler(web_file_handler)
            web_logger.info(f"Web logging file handler added: {web_log_file}")
        setup_client_logging(numeric_level, log_path, formatter)

    except (OSError, IOError) as e:
        web_logger.error(f"Failed to create the web or page log's file handler: {e}")
    
    # Add console handler for web logs with the same colored output as main logger
    console_handler_exists = any(isinstance(h, logging.StreamHandler) and 
                                 not isinstance(h, logging.FileHandler)
                                 for h in web_logger.handlers)
    
    if not console_handler_exists:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(numeric_level)
        
        # Determine if colors should be used (same logic as main logger)
        use_colors = False
        if COLORAMA_AVAILABLE:
            # Check various conditions for color support
            env_no_color = os.environ.get('NO_COLOR', '').lower() in ('1', 'true', 'yes')
            env_force_color = os.environ.get('FORCE_COLOR', '').lower() in ('1', 'true', 'yes')
            in_docker = os.path.exists('/.dockerenv')
            has_tty = hasattr(sys.stdout, 'isatty') and sys.stdout.isatty()
            
            # The color settings from the configuration file
            config_force_color, config_disable_color = configured_color_flags()
            
            # Determine if we should use colors
            if config_disable_color or env_no_color:
                use_colors = False
            elif in_docker or config_force_color or env_force_color:
                use_colors = True
                if COLORAMA_AVAILABLE and colorama:
                    colorama.init(strip=False, convert=False)
            elif has_tty:
                use_colors = True
                if COLORAMA_AVAILABLE and colorama:
                    colorama.init()
        
        # Create BracketFormatter for console (same as main logger)
        class WebBracketFormatter(logging.Formatter):
            """Colored formatter for web console output."""
            # Color definitions using ANSI codes or colorama
            if use_colors:
                TIMESTAMP_COLOR = Fore.CYAN if COLORAMA_AVAILABLE else '\033[36m'
                COMPONENT_COLOR = Fore.MAGENTA if COLORAMA_AVAILABLE else '\033[35m'
                RESET = Style.RESET_ALL if COLORAMA_AVAILABLE else '\033[0m'
                
                # Level colors
                LEVEL_COLORS = {
                    'DEBUG': Fore.BLUE if COLORAMA_AVAILABLE else '\033[34m',
                    'INFO': Fore.GREEN if COLORAMA_AVAILABLE else '\033[32m',
                    'WARNING': Fore.YELLOW if COLORAMA_AVAILABLE else '\033[33m',
                    'ERROR': Fore.RED if COLORAMA_AVAILABLE else '\033[31m',
                    'CRITICAL': f"{Fore.RED}{Style.BRIGHT}" if COLORAMA_AVAILABLE else '\033[91m'
                }
            else:
                # No colors
                TIMESTAMP_COLOR = ''
                COMPONENT_COLOR = ''
                RESET = ''
                LEVEL_COLORS = {}
            
            def format(self, record):
                timestamp = log_timestamp(record.created)
                
                message_text = record.getMessage()
                
                # Format with colors if enabled
                if use_colors:
                    level_color = self.LEVEL_COLORS.get(record.levelname, '')
                    formatted = (
                        f"{self.TIMESTAMP_COLOR}[{timestamp}]{self.RESET}"
                        f"{level_color}[{record.levelname}]{self.RESET}"
                        f"{self.COMPONENT_COLOR}[{record.name}]{self.RESET} "
                        f"{level_color}{message_text}{self.RESET}"
                    )
                else:
                    formatted = f"[{timestamp}][{record.levelname}][{record.name}] {message_text}"
                
                return with_traceback(self, record, formatted)
        
        formatter = WebBracketFormatter()
        console_handler.setFormatter(formatter)
        web_logger.addHandler(console_handler)

    if every_component:
        # The process's main logger writes through the web log's handlers; the web logger does not propagate to it,
        # so a web component's line is written once
        main_logger = logging.getLogger("jellynouncer")
        main_logger.setLevel(numeric_level)
        for handler in web_logger.handlers:
            if handler not in main_logger.handlers:
                main_logger.addHandler(handler)

    return web_logger


def get_web_logger(name: str = "jellynouncer.web") -> logging.Logger:
    """
    Get a logger instance for web components.
    
    This function retrieves a logger that writes to jellynouncer-web.log.
    If the logger hasn't been set up yet, it will be configured automatically.
    
    Args:
        name (str): Logger name (should start with "jellynouncer.web")
        
    Returns:
        logging.Logger: Logger instance for web components
        
    Example:
        ```python
        # For web API endpoints
        logger = get_web_logger("jellynouncer.web_api")
        ```

    The lines the pages send have a logger of their own, get_client_logger.
    """
    # Ensure the web logger is set up
    if not logging.getLogger("jellynouncer.web").handlers:
        # Until a process sets its logging up from the configuration: LOG_LEVEL and LOG_DIR, or the defaults.
        # Imported here: config_models imports this module.
        from .config_models import logging_settings
        setup_web_logging(*logging_settings())
    
    # Get the specific logger
    logger = logging.getLogger(name)
    
    # A web component's logger hands its records to the web logger, whose file and console handlers write them; the
    # web logger does not propagate, so they stay out of the main log
    if name.startswith("jellynouncer.web") and name != "jellynouncer.web":
        parent_logger = logging.getLogger("jellynouncer.web")
        if parent_logger.handlers and not logger.handlers:
            logger.parent = parent_logger
            logger.propagate = True
    
    return logger


def format_bytes(bytes_value: int) -> str:
    """
    Format byte count into human-readable string with appropriate units.

    This utility function converts raw byte counts into user-friendly representations
    using standard binary units (1024-based). This is essential for displaying file
    sizes, memory usage, and network transfer amounts in a way users can understand.

    **Binary vs Decimal Units:**
    This function uses binary units (1024-based) which are standard for:
    - File systems and storage devices
    - Memory measurements (RAM, cache sizes)
    - Most operating system utilities

    Binary: 1 KB = 1024 bytes, 1 MB = 1024 KB, etc.
    (vs Decimal: 1 kB = 1000 bytes - used by some manufacturers)

    **Unit Progression:**
    B → KB → MB → GB → TB → PB
    Each unit is 1024 times larger than the previous one.

    Args:
        bytes_value (int): Number of bytes to format. Can be 0 or positive integer.

    Returns:
        str: Human-readable string with appropriate unit (e.g., "1.5 MB", "250 KB")

    Example:
        ```python
        print(format_bytes(1024))        # "1.0 KB"
        print(format_bytes(1536))        # "1.5 KB"
        print(format_bytes(1048576))     # "1.0 MB"
        print(format_bytes(1073741824))  # "1.0 GB"
        print(format_bytes(500))         # "500 B"
        print(format_bytes(0))           # "0 B"
        ```

    Note:
        This function handles edge cases gracefully:
        - Zero bytes returns "0 B"
        - Negative values are treated as zero
        - Very large values are supported up to petabytes
        - Results are rounded to one decimal place for readability
    """
    if bytes_value <= 0:
        return "0 B"

    # Define units in order from smallest to largest
    units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']

    # Use bit operations for faster unit calculation
    # Each unit is 1024 (2^10) times larger than the previous
    # So we can use bit length to determine the appropriate unit
    if bytes_value == 0:
        return "0 B"
    
    # Calculate unit index using bit operations (faster than loops)
    # bit_length() - 1 gives us the highest set bit position
    # Dividing by 10 gives us the unit index (since 1024 = 2^10)
    unit_index = min((bytes_value.bit_length() - 1) // 10, len(units) - 1)
    
    # Calculate size using bit shifting for power of 2
    size = bytes_value / (1 << (unit_index * 10))
    
    # Format with one decimal place, but remove trailing zeros
    if size == int(size):
        return f"{int(size)} {units[unit_index]}"
    else:
        return f"{size:.1f} {units[unit_index]}"


def sanitize_filename(filename: str, replacement: str = "_") -> str:
    """
    Clean filename for safe filesystem usage by removing/replacing invalid characters.

    This utility function ensures filenames are safe for use across different
    operating systems and filesystems. It removes or replaces characters that
    could cause issues when creating files or directories.

    **Cross-Platform Compatibility:**
    Different operating systems have different rules for valid filenames:
    - Windows: Cannot contain < > : " | ? * or control characters
    - Linux/Unix: More permissive, but some characters still problematic
    - macOS: Similar to Linux but with additional restrictions

    This function creates filenames that work safely on all major platforms.

    **Character Handling:**
    - Invalid characters are replaced with the replacement string
    - Leading/trailing spaces and dots are removed (Windows requirement)
    - Reserved Windows names are handled (CON, PRN, AUX, etc.)
    - Unicode characters are preserved if they're filesystem-safe

    Args:
        filename (str): Original filename to sanitize
        replacement (str): Character to replace invalid characters with (default: "_")

    Returns:
        str: Sanitized filename safe for filesystem use

    Raises:
        ValueError: If filename is empty or becomes empty after sanitization

    Example:
        ```python
        # Remove problematic characters
        safe_name = sanitize_filename("My Movie: The Sequel (2024)")
        print(safe_name)  # "My Movie_ The Sequel (2024)"

        # Handle Windows reserved names
        safe_name = sanitize_filename("CON.txt")
        print(safe_name)  # "CON_.txt"

        # Custom replacement character
        safe_name = sanitize_filename("File<>Name", replacement="-")
        print(safe_name)  # "File--Name"
        ```

    Note:
        This function is conservative - it may replace some characters that
        are valid on your specific system, but the result will work everywhere.
        The goal is cross-platform compatibility rather than maximum permissiveness.
    """
    if not filename or not filename.strip():
        raise ValueError("Filename cannot be empty")

    # Define characters that are invalid on any major filesystem
    invalid_chars = '<>:"/\\|?*' + ''.join(chr(i) for i in range(32))
    
    # Create translation table for faster character replacement
    # This is more efficient than regex for simple character replacement
    translation_table = str.maketrans(invalid_chars, replacement * len(invalid_chars))
    
    # Replace invalid characters using translate (faster than regex)
    sanitized = filename.translate(translation_table)

    # Remove leading/trailing whitespace and dots (Windows requirement)
    sanitized = sanitized.strip(' .')

    # Handle Windows reserved names (case-insensitive)
    reserved_names = {
        'CON', 'PRN', 'AUX', 'NUL',
        'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9',
        'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9'
    }

    # Check if the base name (before extension) is reserved
    name_parts = sanitized.rsplit('.', 1)
    base_name = name_parts[0].upper()

    if base_name in reserved_names:
        # Append replacement character to make it safe
        if len(name_parts) == 2:
            sanitized = f"{name_parts[0]}{replacement}.{name_parts[1]}"
        else:
            sanitized = f"{sanitized}{replacement}"

    # Ensure we still have a valid filename after all transformations
    if not sanitized or not sanitized.strip():
        raise ValueError(f"Filename became empty after sanitization: '{filename}'")

    # Limit length to be safe for most filesystems (255 characters is common limit)
    if len(sanitized) > 255:
        name_parts = sanitized.rsplit('.', 1)
        if len(name_parts) == 2:
            # Preserve extension, truncate name
            max_name_length = 255 - len(name_parts[1]) - 1  # -1 for the dot
            sanitized = f"{name_parts[0][:max_name_length]}.{name_parts[1]}"
        else:
            # No extension, just truncate
            sanitized = sanitized[:255]

    return sanitized