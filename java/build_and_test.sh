#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
TARGET_DIR="${SCRIPT_DIR}/target"
CLASSES_DIR="${TARGET_DIR}/classes"
TEST_CLASSES_DIR="${TARGET_DIR}/test-classes"
JAR_PATH="${TARGET_DIR}/simut-sdk-0.4.0.jar"

JAVAC_BIN="${JAVAC_BIN:-$(command -v javac)}"
JAR_BIN="${JAR_BIN:-$(command -v jar)}"
JAVA_BIN="${JAVA_BIN:-$(command -v java)}"

rm -rf "${CLASSES_DIR}" "${TEST_CLASSES_DIR}"
mkdir -p "${CLASSES_DIR}" "${TEST_CLASSES_DIR}"

echo "==> Compiling main sources (Java 17 bytecode)..."
mapfile -t MAIN_SRCS < <(find "${SCRIPT_DIR}/src/main/java" -name '*.java' | sort)
"${JAVAC_BIN}" --release 17 -Xlint:all -Werror -encoding UTF-8 -d "${CLASSES_DIR}" "${MAIN_SRCS[@]}"

echo "==> Packaging ${JAR_PATH}..."
# Packaged next to the final path and swapped in by rename (same directory, so same filesystem): lab/start_lab.sh reads this
# JAR and swaps its own the same way, so a start that runs during this build never sees a missing or half-written file. Handing
# the final path to `jar` would not do that: the tool writes to a temp file in java.io.tmpdir, deletes the target and renames,
# and when that directory is on another device the rename fails and it copies into the final path (on the maintainer's machine
# /tmp is tmpfs and the repository is on the root disk: checked with strace and inotify on 2026-12-09).
# Reproducible: every entry carries the pom's project.build.outputTimestamp instead of the build time, so the same commit and the
# same JDK give the same JAR byte for byte (the Maven JAR differs from this one: Maven adds META-INF/maven/ and its manifest).
JAR_DATE="$(sed -n 's:.*<project.build.outputTimestamp>\(.*\)</project.build.outputTimestamp>.*:\1:p' "${SCRIPT_DIR}/pom.xml")"
if [[ -z "${JAR_DATE}" ]]; then
    echo "java/pom.xml has no project.build.outputTimestamp: the JAR would carry the build time" >&2
    exit 1
fi
JAR_TMP="${JAR_PATH}.tmp.$$"
"${JAR_BIN}" --create --file "${JAR_TMP}" --date="${JAR_DATE}" -C "${CLASSES_DIR}" . || { rm -f "${JAR_TMP}"; exit 1; }
mv -f "${JAR_TMP}" "${JAR_PATH}"

echo "==> Compiling integration tests..."
mapfile -t TEST_SRCS < <(find "${SCRIPT_DIR}/src/test/java" -name '*.java' | sort)
"${JAVAC_BIN}" --release 17 -Xlint:all -Werror -encoding UTF-8 -cp "${JAR_PATH}" -d "${TEST_CLASSES_DIR}" "${TEST_SRCS[@]}"

echo "==> Running Java unit & fuzz tests..."
"${JAVA_BIN}" -cp "${JAR_PATH}:${TEST_CLASSES_DIR}" io.github.angelointj.simut.SimutUnitAndFuzzTest

echo "==> Running Java client behaviour tests (scripted fake device)..."
"${JAVA_BIN}" -cp "${JAR_PATH}:${TEST_CLASSES_DIR}" io.github.angelointj.simut.SimutClientBehaviorTest

echo "==> Running Java transport limit tests (stalled, endless and hostile answers)..."
"${JAVA_BIN}" -cp "${JAR_PATH}:${TEST_CLASSES_DIR}" io.github.angelointj.simut.SimutTransportLimitsTest

echo "==> Running Java registry lifecycle tests (undeploy time, device identity, redirects)..."
"${JAVA_BIN}" -cp "${JAR_PATH}:${TEST_CLASSES_DIR}" io.github.angelointj.simut.SimutRegistryLifecycleTest

# The trap goes in before the simulator starts, so no exit path can leave it running.
SIM_PID=""
cleanup() {
    if [[ -n "${SIM_PID}" ]] && kill -0 "${SIM_PID}" 2>/dev/null; then
        kill "${SIM_PID}" 2>/dev/null || true
        wait "${SIM_PID}" 2>/dev/null || true
    fi
}
trap cleanup EXIT

# The SDK supports every firmware the simulator reproduces, so the integration suite runs against each of them; the
# suite checks, before any test that differs by version, that the simulator reports the version it was started as.
# Each run uses the UID of its device in simulator/docker-compose.yml (3.1.0-pro, which no Compose device runs, gets a
# third one), so the suite cannot lean on the default one: it compared against SIMU000000000001 and failed against
# simut-2 as if the device had locked it out (2026-12-12).
run_integration() {
    local firmware="$1"
    local uid="$2"
    local port
    port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
    echo "==> Starting local SIMUT simulator (firmware ${firmware}, uid ${uid}) on port ${port}..."
    python3 "${ROOT_DIR}/simulator/simut_sim.py" --host 127.0.0.1 --port "${port}" --reboot-ms 150 --firmware "${firmware}" \
        --uid "${uid}" --quiet &
    SIM_PID=$!

    # Wait until it answers, and fail here (not later, as "connection refused" deep in a test) if it died or never did:
    # the port is picked free and then released, so another process can still take it before the simulator binds.
    local up=0
    for _ in $(seq 1 50); do
        if ! kill -0 "${SIM_PID}" 2>/dev/null; then
            echo "FAIL: simulator exited before answering on port ${port}" >&2
            exit 1
        fi
        if python3 - "http://127.0.0.1:${port}/api/login_init" >/dev/null 2>&1 <<'PY_PROBE'
import sys, urllib.request
urllib.request.urlopen(sys.argv[1], timeout=1).read()
PY_PROBE
        then
            up=1
            break
        fi
        sleep 0.1
    done
    if [[ "${up}" -ne 1 ]]; then
        echo "FAIL: simulator did not answer on port ${port} within 5 s" >&2
        exit 1
    fi

    echo "==> Running Java SDK integration tests (firmware ${firmware})..."
    "${JAVA_BIN}" -cp "${JAR_PATH}:${TEST_CLASSES_DIR}" io.github.angelointj.simut.SimutSdkIntegrationTest "http://127.0.0.1:${port}" "${firmware}"
    cleanup
    SIM_PID=""
}

run_integration "3.4.1-pro" "SIMU000000000001"
run_integration "3.4.0-pro" "SIMU000000000009"
run_integration "3.3.1-pro" "SIMU000000000008"
run_integration "3.3.0-pro" "SIMU000000000007"
run_integration "3.2.6-pro" "SIMU000000000006"
run_integration "3.2.4-pro" "SIMU000000000005"
run_integration "3.1.1-pro" "SIMU000000000004"
run_integration "3.1.0-pro" "SIMU000000000003"
run_integration "3.0.4-pro" "SIMU000000000002"
