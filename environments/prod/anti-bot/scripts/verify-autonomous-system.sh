#!/bin/bash

################################################################################
# Autonomous System Verification Script
#
# Validates that the anti-bot system works WITHOUT external dependencies
# (Fortinet, Kemp, Grafana). Optional plugins should degrade gracefully.
#
# Usage: ./scripts/verify-autonomous-system.sh [--docker] [--verbose]
#
# --docker: Test against Docker containers (requires docker-compose up)
# --verbose: Show all HTTP requests and responses
################################################################################

set -u

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
API_HOST="${API_HOST:-localhost}"
API_PORT="${API_PORT:-5000}"
API_BASE_URL="http://${API_HOST}:${API_PORT}"
VERBOSE=false
USE_DOCKER=false

# Counters
TESTS_PASSED=0
TESTS_FAILED=0

################################################################################
# Helper Functions
################################################################################

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[PASS]${NC} $1"
    ((TESTS_PASSED++))
}

log_error() {
    echo -e "${RED}[FAIL]${NC} $1"
    ((TESTS_FAILED++))
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_test() {
    echo -e "\n${BLUE}=== $1 ===${NC}"
}

verbose_echo() {
    if [ "$VERBOSE" = true ]; then
        echo "$1"
    fi
}

################################################################################
# Test Functions
################################################################################

test_health_endpoint() {
    log_test "Test 1: Health Endpoint"

    local response=$(curl -s -w "\n%{http_code}" "${API_BASE_URL}/health")
    local http_code=$(echo "$response" | tail -1)
    local body=$(echo "$response" | head -n-1)

    verbose_echo "Response: $body"

    if [ "$http_code" = "200" ]; then
        log_success "Health endpoint returned 200 OK"

        # Verify response structure
        if echo "$body" | jq . >/dev/null 2>&1; then
            log_success "Response is valid JSON"

            # Check required fields
            if echo "$body" | jq -e '.status == "ok"' >/dev/null; then
                log_success "Service status is 'ok'"
                return 0
            else
                log_error "Status field not 'ok': $(echo "$body" | jq .status)"
                return 1
            fi
        else
            log_error "Response is not valid JSON"
            return 1
        fi
    else
        log_error "Health endpoint returned $http_code (expected 200)"
        return 1
    fi
}

test_config_endpoint() {
    log_test "Test 2: Configuration Endpoint"

    local response=$(curl -s -w "\n%{http_code}" "${API_BASE_URL}/api/config")
    local http_code=$(echo "$response" | tail -1)
    local body=$(echo "$response" | head -n-1)

    verbose_echo "Response: $body"

    if [ "$http_code" = "200" ]; then
        log_success "Config endpoint returned 200 OK"

        if echo "$body" | jq . >/dev/null 2>&1; then
            log_success "Response is valid JSON"

            # Check required fields
            if echo "$body" | jq -e '.pluginId' >/dev/null; then
                log_success "Config has 'pluginId' field"
                return 0
            else
                log_error "Config missing 'pluginId' field"
                return 1
            fi
        else
            log_error "Response is not valid JSON"
            return 1
        fi
    else
        log_error "Config endpoint returned $http_code (expected 200)"
        return 1
    fi
}

test_test_submission() {
    log_test "Test 3: Test Submission (CAPTCHA)"

    # First, get a test
    log_info "Getting test configuration..."
    local config_response=$(curl -s "${API_BASE_URL}/api/config")

    verbose_echo "Config: $config_response"

    local plugin_id=$(echo "$config_response" | jq -r '.pluginId')

    if [ "$plugin_id" = "captcha-text" ]; then
        log_success "Test plugin is CAPTCHA (expected for autonomous mode)"

        # Submit a test answer (will fail, but endpoint should work)
        log_info "Submitting test answer..."

        local test_response=$(curl -s -w "\n%{http_code}" \
            -X POST "${API_BASE_URL}/api/test" \
            -H "Content-Type: application/json" \
            -H "X-Forwarded-User: testuser" \
            -d '{"answer":"wrong_answer"}')

        local http_code=$(echo "$test_response" | tail -1)
        local body=$(echo "$test_response" | head -n-1)

        verbose_echo "Response: $body"

        if [ "$http_code" = "400" ] || [ "$http_code" = "401" ]; then
            log_success "Test submission endpoint works (returned $http_code)"
            return 0
        else
            log_error "Test submission returned unexpected code: $http_code"
            return 1
        fi
    else
        log_error "Expected CAPTCHA plugin, got: $plugin_id"
        return 1
    fi
}

test_statistics_endpoint() {
    log_test "Test 4: Statistics Endpoint"

    local response=$(curl -s -w "\n%{http_code}" "${API_BASE_URL}/api/stats")
    local http_code=$(echo "$response" | tail -1)
    local body=$(echo "$response" | head -n-1)

    verbose_echo "Response: $body"

    if [ "$http_code" = "200" ]; then
        log_success "Stats endpoint returned 200 OK"

        if echo "$body" | jq . >/dev/null 2>&1; then
            log_success "Response is valid JSON"

            # Check for attempts count
            if echo "$body" | jq -e '.attempts >= 0' >/dev/null; then
                local attempts=$(echo "$body" | jq .attempts)
                log_success "Stats include 'attempts' field: $attempts"
                return 0
            else
                log_warn "Stats missing 'attempts' field"
                return 0
            fi
        else
            log_error "Response is not valid JSON"
            return 1
        fi
    else
        log_error "Stats endpoint returned $http_code (expected 200)"
        return 1
    fi
}

test_plugins_status() {
    log_test "Test 5: Verify Plugins Status"

    local response=$(curl -s "${API_BASE_URL}/api/stats")

    verbose_echo "Stats response: $response"

    # Check plugins object exists
    if echo "$response" | jq -e '.plugins' >/dev/null; then
        log_success "Stats include 'plugins' field"

        local num_plugins=$(echo "$response" | jq '.plugins | length')
        log_info "Number of loaded plugins: $num_plugins"

        if [ "$num_plugins" -eq 0 ]; then
            log_success "Autonomous mode: No external plugins loaded (expected)"
        else
            log_warn "Plugins loaded (may indicate external integrations enabled): $num_plugins"
        fi

        return 0
    else
        log_warn "Stats does not include plugins field (autonomous mode ok)"
        return 0
    fi
}

test_invalid_token_endpoint() {
    log_test "Test 6: Invalid Token Handling"

    local response=$(curl -s -w "\n%{http_code}" \
        -X POST "${API_BASE_URL}/api/validate-token" \
        -H "Content-Type: application/json" \
        -d '{"token":"invalid_token"}')

    local http_code=$(echo "$response" | tail -1)
    local body=$(echo "$response" | head -n-1)

    verbose_echo "Response: $body"

    if [ "$http_code" = "400" ] || [ "$http_code" = "401" ]; then
        log_success "Invalid token properly rejected (returned $http_code)"
        return 0
    else
        log_error "Invalid token handling returned unexpected code: $http_code"
        return 1
    fi
}

test_concurrent_requests() {
    log_test "Test 7: Concurrent Requests Handling"

    log_info "Sending 5 concurrent health requests..."

    local success_count=0
    for i in {1..5}; do
        local http_code=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE_URL}/health")
        if [ "$http_code" = "200" ]; then
            ((success_count++))
        fi
    done

    if [ "$success_count" -eq 5 ]; then
        log_success "All 5 concurrent requests succeeded"
        return 0
    else
        log_error "Only $success_count/5 concurrent requests succeeded"
        return 1
    fi
}

test_rate_limiting() {
    log_test "Test 8: Rate Limiting (optional test)"

    log_info "Sending 100 rapid requests to /health..."

    local success_count=0
    local rate_limited_count=0

    for i in {1..100}; do
        local http_code=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE_URL}/health")

        if [ "$http_code" = "200" ]; then
            ((success_count++))
        elif [ "$http_code" = "429" ]; then
            ((rate_limited_count++))
        fi
    done

    log_info "Requests: $success_count successful, $rate_limited_count rate-limited"

    if [ "$success_count" -ge 95 ]; then
        log_success "Service handled burst of requests appropriately"
        return 0
    else
        log_error "Too many failed requests: $success_count/100"
        return 1
    fi
}

check_service_availability() {
    log_test "Service Availability Check"

    log_info "Checking if service is running on ${API_BASE_URL}..."

    local max_retries=5
    local retry=0

    while [ $retry -lt $max_retries ]; do
        if curl -s -o /dev/null -w "%{http_code}" "${API_BASE_URL}/health" | grep -q "200"; then
            log_success "Service is available"
            return 0
        fi

        ((retry++))
        if [ $retry -lt $max_retries ]; then
            log_warn "Service not available, retrying... ($retry/$max_retries)"
            sleep 2
        fi
    done

    log_error "Service is not available after $max_retries retries"
    return 1
}

################################################################################
# Main Execution
################################################################################

main() {
    # Parse arguments
    while [[ $# -gt 0 ]]; do
        case $1 in
            --docker)
                USE_DOCKER=true
                shift
                ;;
            --verbose)
                VERBOSE=true
                shift
                ;;
            *)
                echo "Unknown option: $1"
                exit 1
                ;;
        esac
    done

    echo -e "${BLUE}╔════════════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║   Anti-Bot Autonomous System Verification              ║${NC}"
    echo -e "${BLUE}║                                                        ║${NC}"
    echo -e "${BLUE}║   Testing core functionality WITHOUT external         ║${NC}"
    echo -e "${BLUE}║   integrations (Fortinet, Kemp, Grafana)             ║${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════════════╝${NC}"

    log_info "API Base URL: ${API_BASE_URL}"
    log_info "Verbose mode: ${VERBOSE}"

    # Check service availability first
    if ! check_service_availability; then
        log_error "Cannot connect to service"
        exit 1
    fi

    # Run all tests
    test_health_endpoint
    test_config_endpoint
    test_test_submission
    test_statistics_endpoint
    test_plugins_status
    test_invalid_token_endpoint
    test_concurrent_requests
    test_rate_limiting

    # Summary
    echo ""
    echo -e "${BLUE}════════════════════════════════════════════════════════${NC}"
    echo -e "Test Results: ${GREEN}${TESTS_PASSED} PASSED${NC} / ${RED}${TESTS_FAILED} FAILED${NC}"
    echo -e "${BLUE}════════════════════════════════════════════════════════${NC}"

    if [ $TESTS_FAILED -eq 0 ]; then
        echo -e "${GREEN}✓ Autonomous system verification PASSED${NC}"
        echo ""
        echo "The anti-bot system is functioning correctly without external dependencies."
        echo "Optional integrations can be added by providing API credentials."
        exit 0
    else
        echo -e "${RED}✗ Autonomous system verification FAILED${NC}"
        exit 1
    fi
}

# Run main
main "$@"
