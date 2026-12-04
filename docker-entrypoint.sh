#!/bin/bash
#
# Jellynouncer Docker Container Initialization Script
# Entrypoint script with advanced error handling and logging
#
# Compatible with: Debian 12 (Bookworm) - Bash 5.2.15+
# Author: Mark Newton
#
# This script initializes the Jellynouncer Docker container environment with:
# - Multi-level logging system with automatic rotation
# - Comprehensive error handling and recovery
# - JSON configuration management with validation
# - Efficient file operations using Bash 5.2 features
# - Advanced permission management
# - Performance monitoring and diagnostics

#=============================================================================
# USER MANAGEMENT FUNCTIONS
#=============================================================================

# Create and configure user for running the application
setup_application_user() {
    local component="USER"
    local puid="${PUID:-1000}"
    local pgid="${PGID:-1000}"

    log_info "Setting up application user with UID:GID ${puid}:${pgid}" "${component}"

    # Create group if it doesn't exist
    if ! getent group "${pgid}" >/dev/null 2>&1; then
        if groupadd -g "${pgid}" jellynotify 2>/dev/null; then
            log_success "Created group 'jellynotify' with GID ${pgid}" "${component}"
        else
            log_warning "Could not create group with GID ${pgid}, using existing group" "${component}"
        fi
    else
        local existing_group
        existing_group=$(getent group "${pgid}" | cut -d: -f1)
        log_debug "Using existing group '${existing_group}' with GID ${pgid}" "${component}"
    fi

    # Create user if it doesn't exist
    if ! getent passwd "${puid}" >/dev/null 2>&1; then
        if useradd -u "${puid}" -g "${pgid}" -d /app -s /bin/bash -M jellynotify 2>/dev/null; then
            log_success "Created user 'jellynotify' with UID ${puid}" "${component}"
        else
            log_error "Could not create user with UID ${puid}" "${component}"
            return 1
        fi
    else
        local existing_user
        existing_user=$(getent passwd "${puid}" | cut -d: -f1)
        log_debug "Using existing user '${existing_user}' with UID ${puid}" "${component}"
    fi

    # The user must be able to write the folders the application writes to; /app itself stays the image's
    local test_user
    test_user=$(getent passwd "${puid}" | cut -d: -f1)

    if [[ -n "${test_user}" ]]; then
        local -a unwritable=()
        local dir_path
        for dir_path in "${CONFIG_DIR}" "${TEMPLATES_DIR}" "${DATA_DIR}" "${LOGS_DIR}"; do
            run_as_user "${test_user}" test -w "${dir_path}" 2>/dev/null || unwritable+=("${dir_path}")
        done
        if (( ${#unwritable[@]} == 0 )); then
            log_success "User '${test_user}' can write the config, templates, data and logs folders" "${component}"
        else
            log_warning "User '${test_user}' cannot write ${unwritable[*]}" "${component}"
        fi

        # Export the username for use in exec
        export APP_USER="${test_user}"
        log_debug "Application will run as user: ${APP_USER}" "${component}"
        return 0
    else
        log_error "Failed to verify created user" "${component}"
        return 1
    fi
}

# Switch to application user and execute command
# Switch to application user and execute command
exec_as_app_user() {
    local component="EXEC"

    if [[ -n "${APP_USER:-}" ]]; then
        log_info "Switching to user '${APP_USER}' and executing: $*" "${component}"

        # Change to app directory first
        cd /app || {
            log_error "Failed to change to /app directory" "${component}"
            exit 1
        }

        # Use gosu (designed specifically for this use case)
        if command -v gosu >/dev/null 2>&1; then
            log_debug "Using gosu to execute command as ${APP_USER}" "${component}"
            exec gosu "${APP_USER}" "$@"
        # Fallback to runuser (available in Debian 12)
        elif command -v runuser >/dev/null 2>&1; then
            log_debug "Using runuser to execute command as ${APP_USER}" "${component}"
            exec runuser -u "${APP_USER}" -- "$@"
        # Last resort: su with proper syntax
        else
            log_debug "Using su to execute command as ${APP_USER}" "${component}"
            exec su "${APP_USER}" -c 'exec "$@"' -- bash "$@"
        fi
    else
        log_warning "No application user set, executing as root: $*" "${component}"
        exec "$@"
    fi
}

# Run a command as a user, with the same tool exec_as_app_user uses, and return its status
run_as_user() {
    local user="$1"
    shift
    if command -v gosu >/dev/null 2>&1; then
        gosu "${user}" "$@"
    elif command -v runuser >/dev/null 2>&1; then
        runuser -u "${user}" -- "$@"
    else
        su "${user}" -c 'exec "$@"' -- bash "$@"
    fi
}

#=============================================================================
# BASH CONFIGURATION AND STRICT MODE
#=============================================================================

# Enable Bash 5.2 strict mode for enterprise error handling
set -euo pipefail

# Set Internal Field Separator to default for security
IFS=$' \t\n'

# Ensure consistent locale for predictable behavior
export LC_ALL=C
export LANG=C

#=============================================================================
# CONSTANTS AND GLOBAL VARIABLES
#=============================================================================

# Script metadata
readonly SCRIPT_NAME="docker-entrypoint.sh"
SCRIPT_VERSION="$(sed -n 's/^__version__ = "\([^"]*\)".*$/\1/p' /app/jellynouncer/__init__.py 2>/dev/null || true)"
readonly SCRIPT_VERSION="${SCRIPT_VERSION:-unknown}"
readonly SCRIPT_PID=$$

# Logging configuration
readonly LOG_TIMESTAMP_FORMAT="+%Y-%m-%d %H:%M:%S"
readonly DEBUG_LOG_FILE="/app/logs/debug.log"

# Application directories
readonly APP_ROOT="/app"
readonly CONFIG_DIR="${APP_ROOT}/config"
readonly TEMPLATES_DIR="${APP_ROOT}/templates"
readonly DATA_DIR="${APP_ROOT}/data"
readonly LOGS_DIR="${APP_ROOT}/logs"
readonly DEFAULTS_DIR="${APP_ROOT}/defaults"
readonly WEB_DIR="${APP_ROOT}/web"

# File paths
readonly CONFIG_FILE="${CONFIG_DIR}/config.json"
readonly DEFAULT_CONFIG_FILE="${DEFAULTS_DIR}/config/config.json"
readonly TEMP_DIR="/tmp/jellynotify-init-$"

# Process tracking
declare -g CLEANUP_REGISTERED=false
declare -g TEMP_FILES=()
declare -g BACKGROUND_PIDS=()

# Performance tracking
declare -g START_TIME
START_TIME=$(date +%s.%N)

# Log level constants (using integers for performance)
readonly LOG_LEVEL_DEBUG=10
readonly LOG_LEVEL_INFO=20
readonly LOG_LEVEL_SUCCESS=25
readonly LOG_LEVEL_WARNING=30
readonly LOG_LEVEL_ERROR=40
readonly LOG_LEVEL_FAIL=45
readonly LOG_LEVEL_CRITICAL=50

# Color constants for terminal output
readonly COLOR_RESET='\033[0m'
readonly COLOR_RED='\033[0;31m'
readonly COLOR_GREEN='\033[0;32m'
readonly COLOR_YELLOW='\033[0;33m'
readonly COLOR_BLUE='\033[0;34m'
readonly COLOR_MAGENTA='\033[0;35m'
readonly COLOR_CYAN='\033[0;36m'
readonly COLOR_WHITE='\033[0;37m'
readonly COLOR_BOLD='\033[1m'

#=============================================================================
# ADVANCED LOGGING SYSTEM
#=============================================================================

# Initialize debug logging if DEBUG is enabled
init_debug_logging() {
    if [[ "${DEBUG:-false}" == "true" ]]; then
        # Ensure logs directory exists
        mkdir -p "$(dirname "${DEBUG_LOG_FILE}")" 2>/dev/null || true

        # Initialize debug log file with header
        {
            echo "========================================================================"
            echo "Jellynouncer Docker Entrypoint Debug Log - Started $(date)"
            echo "Script: ${SCRIPT_NAME} v${SCRIPT_VERSION}"
            echo "PID: ${SCRIPT_PID}"
            echo "Host: $(hostname 2>/dev/null || echo 'unknown')"
            echo "Debug Mode: ENABLED"
            echo "========================================================================"
        } > "${DEBUG_LOG_FILE}" 2>/dev/null || true

        # Set proper ownership and permissions on debug log
        if [[ -n "${PUID:-}" && -n "${PGID:-}" ]]; then
            safe_chown "${DEBUG_LOG_FILE}" "${PUID}:${PGID}" "DEBUG"
        fi
        safe_chmod "${DEBUG_LOG_FILE}" "644" "DEBUG"
    fi
}

# Advanced logging function with optional debug file output
# Parameters: level, message, [component]
log_message() {
    local level="${1:-INFO}"
    local message="${2:-}"
    local component="${3:-MAIN}"

    # Validate inputs
    [[ -n "${message}" ]] || return 1

    # Debug messages are written only with DEBUG=true
    if [[ "${level^^}" == "DEBUG" && "${DEBUG:-false}" != "true" ]]; then
        return 0
    fi

    # Get current timestamp with high precision
    local timestamp
    timestamp=$(date "${LOG_TIMESTAMP_FORMAT}")

    # Format log entry
    local log_entry="[${timestamp}] [${level^^}] [${component}] ${message}"

    # Get color for terminal output
    local color
    color=$(get_log_color "${level}")

    # Always output to stderr with color
    echo -e "${color}${log_entry}${COLOR_RESET}" >&2

    # Also write to debug log file if DEBUG mode is enabled
    if [[ "${DEBUG:-false}" == "true" ]]; then
        # Write to debug log file without color codes
        echo "${log_entry}" >> "${DEBUG_LOG_FILE}" 2>/dev/null || true
    fi
}

# Get color code for log level
get_log_color() {
    local level="$1"
    case "${level^^}" in
        DEBUG)    echo "${COLOR_CYAN}" ;;
        INFO)     echo "${COLOR_BLUE}" ;;
        SUCCESS)  echo "${COLOR_GREEN}" ;;
        WARNING)  echo "${COLOR_YELLOW}" ;;
        ERROR)    echo "${COLOR_RED}" ;;
        FAIL)     echo "${COLOR_MAGENTA}" ;;
        CRITICAL) echo "${COLOR_BOLD}${COLOR_RED}" ;;
        *)        echo "${COLOR_RESET}" ;;
    esac
}

# Convenience functions for different log levels
log_debug()    { log_message "DEBUG" "$1" "${2:-MAIN}"; }
log_info()     { log_message "INFO" "$1" "${2:-MAIN}"; }
log_success()  { log_message "SUCCESS" "$1" "${2:-MAIN}"; }
log_warning()  { log_message "WARNING" "$1" "${2:-MAIN}"; }
log_error()    { log_message "ERROR" "$1" "${2:-MAIN}"; }
log_fail()     { log_message "FAIL" "$1" "${2:-MAIN}"; }
log_critical() { log_message "CRITICAL" "$1" "${2:-MAIN}"; }

#=============================================================================
# UTILITY AND HELPER FUNCTIONS
#=============================================================================

# Register cleanup function to run on script exit
# This uses Bash 5.2's enhanced trap handling
register_cleanup() {
    if [[ "${CLEANUP_REGISTERED}" == "false" ]]; then
        # Use Bash 5.2's improved signal handling
        trap 'cleanup_on_exit $?' EXIT
        trap 'cleanup_on_signal SIGINT' SIGINT
        trap 'cleanup_on_signal SIGTERM' SIGTERM

        CLEANUP_REGISTERED=true
        log_debug "Cleanup handlers registered" "INIT"
    fi
}

# Cleanup function called on script exit
cleanup_on_exit() {
    local exit_code="$1"
    local end_time
    end_time=$(date +%s.%N)

    # Calculate execution time using Bash arithmetic
    local execution_time
    execution_time=$(awk "BEGIN {printf \"%.3f\", ${end_time} - ${START_TIME}}")

    log_info "Script execution completed in ${execution_time}s with exit code ${exit_code}" "CLEANUP"

    # Write final debug log entry if debug mode is enabled
    if [[ "${DEBUG:-false}" == "true" ]]; then
        {
            echo ""
            echo "========================================================================"
            echo "Script execution completed at $(date)"
            echo "Exit code: ${exit_code}"
            echo "Execution time: ${execution_time}s"
            echo "========================================================================"
        } >> "${DEBUG_LOG_FILE}" 2>/dev/null || true
    fi

    # Clean up temporary files
    if [[ ${#TEMP_FILES[@]} -gt 0 ]]; then
        log_debug "Cleaning up ${#TEMP_FILES[@]} temporary files" "CLEANUP"
        for temp_file in "${TEMP_FILES[@]}"; do
            [[ -e "${temp_file}" ]] && rm -rf "${temp_file}" 2>/dev/null || true
        done
    fi

    # Clean up temporary directory
    [[ -d "${TEMP_DIR}" ]] && rm -rf "${TEMP_DIR}" 2>/dev/null || true

    # Kill background processes if any
    if [[ ${#BACKGROUND_PIDS[@]} -gt 0 ]]; then
        log_debug "Terminating ${#BACKGROUND_PIDS[@]} background processes" "CLEANUP"
        for pid in "${BACKGROUND_PIDS[@]}"; do
            kill "${pid}" 2>/dev/null || true
        done
    fi
}

# Cleanup function called on signal
cleanup_on_signal() {
    local signal="$1"
    log_warning "Received signal ${signal}, performing cleanup" "SIGNAL"
    exit 130
}

# Create a secure temporary file and track it for cleanup
create_temp_file() {
    local prefix="${1:-jellynotify}"
    local temp_file

    # Ensure temp directory exists
    mkdir -p "${TEMP_DIR}"

    # Create secure temporary file using Bash 5.2's improved mktemp handling
    temp_file=$(mktemp "${TEMP_DIR}/${prefix}.XXXXXXXXXX")

    # Track for cleanup
    TEMP_FILES+=("${temp_file}")

    echo "${temp_file}"
}

# Validate if a file contains valid JSON using jq
validate_json_file() {
    local file_path="$1"
    local component="${2:-JSON}"

    if [[ ! -f "${file_path}" ]]; then
        log_error "JSON file does not exist: ${file_path}" "${component}"
        return 1
    fi

    if ! jq empty "${file_path}" 2>/dev/null; then
        log_error "Invalid JSON in file: ${file_path}" "${component}"
        return 1
    fi

    log_debug "JSON validation successful: ${file_path}" "${component}"
    return 0
}

# Safely update file ownership with error handling
safe_chown() {
    local target="$1"
    local ownership="$2"
    local component="${3:-PERM}"

    if [[ ! -e "${target}" ]]; then
        log_warning "Cannot change ownership of non-existent path: ${target}" "${component}"
        return 1
    fi

    if chown "${ownership}" "${target}" 2>/dev/null; then
        log_debug "Ownership set to ${ownership} on ${target}" "${component}"
        return 0
    else
        log_warning "Failed to set ownership ${ownership} on ${target}" "${component}"
        return 1
    fi
}

# Safely update file permissions with error handling
safe_chmod() {
    local target="$1"
    local permissions="$2"
    local component="${3:-PERM}"

    if [[ ! -e "${target}" ]]; then
        log_warning "Cannot change permissions of non-existent path: ${target}" "${component}"
        return 1
    fi

    if chmod "${permissions}" "${target}" 2>/dev/null; then
        log_debug "Permissions set to ${permissions} on ${target}" "${component}"
        return 0
    else
        log_warning "Failed to set permissions ${permissions} on ${target}" "${component}"
        return 1
    fi
}

# Measure execution time of a command or function
measure_execution_time() {
    local start_time end_time execution_time
    start_time=$(date +%s.%N)

    # Execute the command
    "$@"
    local exit_code=$?

    end_time=$(date +%s.%N)
    execution_time=$(awk "BEGIN {printf \"%.3f\", ${end_time} - ${start_time}}")

    log_debug "Command '$*' executed in ${execution_time}s" "PERF"
    return ${exit_code}
}

#=============================================================================
# DIRECTORY MANAGEMENT FUNCTIONS
#=============================================================================

# Create required directories with proper error handling
# This function leverages Bash 5.2's improved array handling
create_required_directories() {
    local component="DIRS"
    log_info "Creating required directory structure" "${component}"

    # Define required directories using an associative array for better organization
    declare -A required_dirs=(
        ["${CONFIG_DIR}"]="Configuration directory"
        ["${TEMPLATES_DIR}"]="Templates directory"
        ["${DATA_DIR}"]="Data directory"
        ["${LOGS_DIR}"]="Application logs directory"
        ["${WEB_DIR}"]="Web interface directory"
        ["${WEB_DIR}/dist"]="Web interface static files"
    )

    local created_count=0
    local failed_count=0

    # Process each directory with detailed logging
    for dir_path in "${!required_dirs[@]}"; do
        local description="${required_dirs[${dir_path}]}"

        if [[ -d "${dir_path}" ]]; then
            log_debug "${description} already exists: ${dir_path}" "${component}"
        else
            if mkdir -p "${dir_path}" 2>/dev/null; then
                log_success "${description} created: ${dir_path}" "${component}"
                ((created_count++))
            else
                log_error "Failed to create ${description}: ${dir_path}" "${component}"
                ((failed_count++))
            fi
        fi
    done

    # Summary logging
    if (( failed_count > 0 )); then
        log_error "Directory creation failed: ${failed_count} errors, ${created_count} created" "${component}"
        return 1
    else
        log_success "Directory structure ready: ${created_count} directories created" "${component}"
        return 0
    fi
}

#=============================================================================
# CONFIGURATION MANAGEMENT FUNCTIONS
#=============================================================================

# Setup initial configuration with fallback and validation
setup_configuration() {
    local component="CONFIG"
    log_info "Setting up configuration files" "${component}"

    # Debug: Check file existence
    log_debug "Checking configuration files:" "${component}"
    log_debug "  Config file exists: $([[ -f "${CONFIG_FILE}" ]] && echo "YES" || echo "NO") - ${CONFIG_FILE}" "${component}"
    log_debug "  Default config exists: $([[ -f "${DEFAULT_CONFIG_FILE}" ]] && echo "YES" || echo "NO") - ${DEFAULT_CONFIG_FILE}" "${component}"

    # Check if configuration file exists
    if [[ ! -f "${CONFIG_FILE}" ]]; then
        log_info "Configuration file not found, copying default" "${component}"

        # Verify default configuration exists
        if [[ ! -f "${DEFAULT_CONFIG_FILE}" ]]; then
            log_critical "Default configuration file not found: ${DEFAULT_CONFIG_FILE}" "${component}"

            # Debug: List contents of defaults directory
            log_debug "Contents of ${DEFAULTS_DIR}:" "${component}"
            if [[ -d "${DEFAULTS_DIR}" ]]; then
                find "${DEFAULTS_DIR}" -type f 2>/dev/null | while IFS= read -r file; do
                    log_debug "  Found file: ${file}" "${component}"
                done
            else
                log_debug "  Directory does not exist: ${DEFAULTS_DIR}" "${component}"
            fi

            return 1
        fi

        # Copy default configuration (no environment variable modifications)
        if cp "${DEFAULT_CONFIG_FILE}" "${CONFIG_FILE}"; then
            log_success "Default configuration copied successfully" "${component}"

            # Set proper ownership on the copied config file
            if [[ -n "${PUID:-}" && -n "${PGID:-}" ]]; then
                safe_chown "${CONFIG_FILE}" "${PUID}:${PGID}" "${component}"
            fi
            # Set proper permissions for config file
            safe_chmod "${CONFIG_FILE}" "644" "${component}"
        else
            log_error "Failed to copy default configuration" "${component}"
            return 1
        fi
    else
        log_info "Configuration file exists, using existing file" "${component}"
        log_info "Environment variables will override config.json values at runtime" "${component}"
    fi

    # Validate the final configuration file
    if validate_json_file "${CONFIG_FILE}" "${component}"; then
        log_success "Configuration file is valid JSON" "${component}"
    else
        log_error "Configuration file validation failed" "${component}"
        return 1
    fi

    return 0
}

#=============================================================================
# FILE OPERATIONS FUNCTIONS
#=============================================================================

# Enhanced file copying with batch processing and detailed reporting
# This function uses Bash 5.2's improved glob and array handling
copy_default_files() {
    local source_dir="$1"
    local dest_dir="$2"
    local file_type="$3"
    local component="FILES"

    log_info "Processing ${file_type,,} files from ${source_dir}" "${component}"

    # Validate source directory
    if [[ ! -d "${source_dir}" ]]; then
        log_warning "Source directory does not exist: ${source_dir}" "${component}"
        return 0
    fi

    # Ensure destination directory exists
    if ! mkdir -p "${dest_dir}"; then
        log_error "Failed to create destination directory: ${dest_dir}" "${component}"
        return 1
    fi

    # Use Bash 5.2's improved find with process substitution for better performance
    local files_found=()
    local files_processed=0
    local files_copied=0
    local files_skipped=0
    local files_failed=0

    # Build file list using mapfile for efficiency (Bash 5.2 feature)
    mapfile -t files_found < <(find "${source_dir}" -maxdepth 1 -type f -print 2>/dev/null || true)

    # Process files if any were found
    if [[ ${#files_found[@]} -eq 0 ]]; then
        log_info "No ${file_type,,} files found in ${source_dir}" "${component}"
        return 0
    fi

    # Process each file with detailed logging
    for source_file in "${files_found[@]}"; do
        [[ -f "${source_file}" ]] || continue

        local filename
        filename=$(basename "${source_file}")
        local dest_file="${dest_dir}/${filename}"

        ((files_processed++))

        # Check if destination file already exists
        if [[ -f "${dest_file}" ]]; then
            log_debug "${file_type} ${filename} already exists, skipping" "${component}"
            ((files_skipped++))
            continue
        fi

        # Copy file with error handling
        if cp "${source_file}" "${dest_file}" 2>/dev/null; then
            log_success "${file_type} ${filename} copied successfully" "${component}"
            ((files_copied++))

            # Set proper ownership on copied files
            if [[ -n "${PUID:-}" && -n "${PGID:-}" ]]; then
                safe_chown "${dest_file}" "${PUID}:${PGID}" "${component}"
            fi

            # Set proper permissions based on file type
            if [[ "${file_type}" == "Script" ]]; then
                safe_chmod "${dest_file}" "755" "${component}"
            elif [[ "${file_type}" == "Certificate" ]]; then
                safe_chmod "${dest_file}" "600" "${component}"  # Restricted for certificates
            else
                safe_chmod "${dest_file}" "644" "${component}"
            fi
        else
            log_error "Failed to copy ${file_type,,} ${filename}" "${component}"
            ((files_failed++))
        fi
    done

    # Summary reporting
    log_info "${file_type} processing complete: ${files_processed} found, ${files_copied} copied, ${files_skipped} skipped, ${files_failed} failed" "${component}"

    # Return success if no failures occurred
    return $((files_failed > 0 ? 1 : 0))
}

# Process all default files with parallel execution for performance
process_default_files() {
    local component="FILES"
    log_info "Processing all default files" "${component}"

    # Define file processing tasks
    local -A file_tasks=(
        ["${DEFAULTS_DIR}/templates:${TEMPLATES_DIR}:Template"]="Template files"
    )

    local success_count=0
    local total_tasks=${#file_tasks[@]}

    # Process each file type
    for task_spec in "${!file_tasks[@]}"; do
        # Parse task specification
        IFS=':' read -r source_dir dest_dir file_type <<< "${task_spec}"
        local description="${file_tasks[${task_spec}]}"

        log_debug "Processing ${description}: ${source_dir} -> ${dest_dir}" "${component}"

        if measure_execution_time copy_default_files "${source_dir}" "${dest_dir}" "${file_type}"; then
            ((success_count++))
        fi
    done

    # Report overall results
    if (( success_count == total_tasks )); then
        log_success "All default files processed successfully (${success_count}/${total_tasks})" "${component}"
        return 0
    else
        log_error "Some file processing tasks failed (${success_count}/${total_tasks})" "${component}"
        return 1
    fi
}

#=============================================================================
# PERMISSION MANAGEMENT FUNCTIONS
#=============================================================================

# Advanced permission management with ownership and access control
manage_permissions() {
    local component="PERMS"
    log_info "Managing file permissions and ownership" "${component}"

    # Get user and group IDs from environment
    local puid="${PUID:-}"
    local pgid="${PGID:-}"

    # Define directories that need permission management
    local -a managed_dirs=(
        "${CONFIG_DIR}"
        "${TEMPLATES_DIR}"
        "${DATA_DIR}"
        "${LOGS_DIR}"
    )

    # Set ownership if PUID and PGID are provided
    if [[ -n "${puid}" && -n "${pgid}" ]]; then
        log_info "Setting ownership to ${puid}:${pgid} for managed directories" "${component}"

        local ownership_success=0
        local ownership_total=${#managed_dirs[@]}

        for dir_path in "${managed_dirs[@]}"; do
            if [[ -d "${dir_path}" ]]; then
                if safe_chown "${dir_path}" "${puid}:${pgid}" "${component}"; then
                    ((ownership_success++))
                fi
            fi
        done

        log_info "Ownership update complete: ${ownership_success}/${ownership_total} directories" "${component}"
    else
        log_debug "PUID/PGID not specified, skipping ownership changes" "${component}"
    fi

    # Set standard permissions for all managed directories
    log_debug "Setting standard permissions (755) for managed directories" "${component}"

    local permission_success=0
    local permission_total=${#managed_dirs[@]}

    for dir_path in "${managed_dirs[@]}"; do
        if [[ -d "${dir_path}" ]]; then
            if safe_chmod "${dir_path}" "755" "${component}"; then
                ((permission_success++))
            fi
        fi
    done

    # Report overall permission management results
    log_info "Permission management complete: ${permission_success}/${permission_total} directories processed" "${component}"

    return $((permission_success == permission_total ? 0 : 1))
}

#=============================================================================
# DIAGNOSTIC AND MONITORING FUNCTIONS
#=============================================================================

# System diagnostics and environment validation
run_system_diagnostics() {
    local component="DIAG"
    log_info "Running system diagnostics" "${component}"

    # Check available disk space
    local disk_usage
    disk_usage=$(df -h "${APP_ROOT}" 2>/dev/null | awk 'NR==2 {print $5}' | tr -d '%')

    if [[ -n "${disk_usage}" ]]; then
        if (( disk_usage > 90 )); then
            log_warning "Disk usage is high: ${disk_usage}%" "${component}"
        else
            log_debug "Disk usage: ${disk_usage}%" "${component}"
        fi
    fi

    # Check memory usage
    local memory_info
    if memory_info=$(free -m 2>/dev/null); then
        local available_memory
        available_memory=$(echo "${memory_info}" | awk '/^Mem:/ {print $7}')
        log_debug "Available memory: ${available_memory:-unknown}MB" "${component}"
    fi

    # Validate required commands
    local required_commands=("jq" "find" "mv" "cp" "chmod" "chown")
    local missing_commands=()

    for cmd in "${required_commands[@]}"; do
        if ! command -v "${cmd}" >/dev/null 2>&1; then
            missing_commands+=("${cmd}")
        fi
    done

    if [[ ${#missing_commands[@]} -gt 0 ]]; then
        log_error "Missing required commands: ${missing_commands[*]}" "${component}"
        return 1
    else
        log_success "All required commands available" "${component}"
    fi

    # Check environment variables
    local required_env_vars=("JELLYFIN_SERVER_URL" "JELLYFIN_API_KEY" "DISCORD_WEBHOOK_URL")
    local missing_env_vars=()

    for env_var in "${required_env_vars[@]}"; do
        if [[ -z "${!env_var:-}" ]]; then
            missing_env_vars+=("${env_var}")
        fi
    done

    if [[ ${#missing_env_vars[@]} -gt 0 ]]; then
        log_warning "Missing environment variables: ${missing_env_vars[*]}" "${component}"
    else
        log_success "All required environment variables present" "${component}"
    fi

    return 0
}

# Performance monitoring and resource usage reporting
monitor_performance() {
    local component="PERF"
    local current_time
    current_time=$(date +%s.%N)

    # Calculate elapsed time
    local elapsed_time
    elapsed_time=$(awk "BEGIN {printf \"%.3f\", ${current_time} - ${START_TIME}}")

    # Get process information
    local process_info
    if process_info=$(ps -o pid,ppid,pgid,vsz,rss,pcpu,pmem,time,cmd -p $$ 2>/dev/null); then
        log_debug "Process info for PID $$: ${process_info}" "${component}"
    fi

    # Report resource usage
    log_debug "Elapsed time: ${elapsed_time}s" "${component}"

    return 0
}

#=============================================================================
# MAIN EXECUTION LOGIC
#=============================================================================

# Main initialization function that orchestrates the entire setup process
main() {
    local component="MAIN"

    # Initialize logging as the first step

    # Initialize debug logging if needed
    init_debug_logging

    # Register cleanup handlers
    register_cleanup

    log_info "Starting Jellynouncer Docker container initialization v${SCRIPT_VERSION}" "${component}"
    log_info "Process ID: ${SCRIPT_PID}" "${component}"
    log_info "Bash version: ${BASH_VERSION}" "${component}"

    # Run system diagnostics first
    if ! run_system_diagnostics; then
        log_critical "System diagnostics failed, aborting initialization" "${component}"
        exit 1
    fi

    # Create required directory structure
    if ! measure_execution_time create_required_directories; then
        log_critical "Failed to create required directories" "${component}"
        exit 1
    fi

    # Setup configuration files
    if ! measure_execution_time setup_configuration; then
        log_critical "Configuration setup failed" "${component}"
        exit 1
    fi

    # Process default files (templates, scripts, etc.)
    if ! measure_execution_time process_default_files; then
        log_critical "Default file processing failed" "${component}"
        exit 1
    fi

    # Manage permissions and ownership
    if ! measure_execution_time manage_permissions; then
        log_warning "Permission management had issues, but continuing" "${component}"
    fi

    # Setup application user for running Python script
    if [[ -n "${PUID:-}" && -n "${PGID:-}" ]]; then
        if ! measure_execution_time setup_application_user; then
            log_warning "User setup failed, will run as root" "${component}"
        fi
    else
        log_info "PUID/PGID not specified, application will run as root" "${component}"
    fi

    # Final performance monitoring
    monitor_performance

    # Final validation
    if [[ -f "${CONFIG_FILE}" ]] && validate_json_file "${CONFIG_FILE}" "${component}"; then
        log_success "Configuration validation successful" "${component}"
    else
        log_error "Final configuration validation failed" "${component}"
        exit 1
    fi

    log_success "Jellynouncer container initialization completed successfully" "${component}"
    log_info "Starting application..." "${component}"

    # Execute the main command passed to the script with proper user context
    # This preserves all original arguments and handles them properly
    if [[ -n "${APP_USER:-}" ]]; then
        exec_as_app_user "$@"
    else
        exec "$@"
    fi
}

#=============================================================================
# SCRIPT EXECUTION
#=============================================================================

# Execute main function with all script arguments
# Using Bash 5.2's enhanced argument handling
main "$@"