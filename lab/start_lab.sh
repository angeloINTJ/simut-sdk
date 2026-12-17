#!/usr/bin/env bash
# Sobe os 2 simuladores SIMUT e o SimutLabServer, e só diz "pronto" quando os três responderem de verdade.
#
# Variáveis opcionais:
#   LAB_PORT, SIM1_PORT, SIM2_PORT  portas do painel e dos simuladores (padrão 8090, 18081, 18082).
#                                   O SimutLabServer recebe as mesmas três: nada fica fixo no Java.
#   SIMUT_SDK_JAR                   JAR do SDK (padrão: java/target/simut-sdk-0.2.2.jar).
#   LAB_BUILD_DIR                   classes, logs, .pid e db_state.json (padrão: lab/build).
#
# Trava: um flock em ${LAB_BUILD_DIR}/.lab.lock, tomado no descritor 9 durante toda a subida, impede dois start_lab.sh (ou
# um start e um stop) de mexer no mesmo laboratório ao mesmo tempo. Sem ela, a perdedora apagava, na limpeza, os .pid da
# vencedora e deixava simuladores órfãos. Quem não consegue a trava sai na hora com erro; o stop_lab.sh chamado daqui
# herda o descritor (e a trava). Os processos de fundo NÃO herdam o 9 (`9>&-`): se herdassem, a trava ficaria presa
# enquanto o laboratório estivesse de pé.
#
# Cada .pid guarda `PID:STARTTIME:PORTA` (o starttime é o campo 22 de /proc/<pid>/stat). É com isso que o stop_lab.sh
# prova que o PID ainda é o processo que este script iniciou, e não outro que reaproveitou o número.
set -euo pipefail

LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${LAB_DIR}/.." && pwd)"
BUILD_DIR="${LAB_BUILD_DIR:-${LAB_DIR}/build}"
DEFAULT_SDK_JAR="${ROOT_DIR}/java/target/simut-sdk-0.2.2.jar"
SDK_JAR="${SIMUT_SDK_JAR:-${DEFAULT_SDK_JAR}}"

LAB_PORT="${LAB_PORT:-8090}"
SIM1_PORT="${SIM1_PORT:-18081}"
SIM2_PORT="${SIM2_PORT:-18082}"

SIM1_UID="SIMU000000000001"
SIM2_UID="SIMU000000000002"

# ---------------------------------------------------------------------------------------------------
# Validações que não dependem de nada ter subido
# ---------------------------------------------------------------------------------------------------

# Valida e NORMALIZA: zeros à esquerda não mudam a porta ("08090" é a 8090), mas o texto segue adiante como veio: a espera de
# prontidão compara o campo `port` do health (8090) com ele, o .pid o grava, e a checagem de portas repetidas é por texto
# ("08090" e "8090" passavam por diferentes). Por isso a variável volta sem os zeros. O tamanho se confere no texto, antes de
# qualquer conta: a aritmética do bash enrola em 64 bits (18446744073709559706 vira 8090 e passaria por válido).
check_port_number() {
    local name="$1" value="$2" digits
    digits="${value#"${value%%[!0]*}"}"
    if ! [[ "${value}" =~ ^[0-9]+$ ]] || (( ${#digits} < 1 || ${#digits} > 5 )) || (( 10#${digits} > 65535 )); then
        echo "ERRO: ${name}='${value}' não é uma porta válida (use um número de 1 a 65535)." >&2
        exit 2
    fi
    printf -v "${name}" '%s' "${digits}"
}
check_port_number LAB_PORT "${LAB_PORT}"
check_port_number SIM1_PORT "${SIM1_PORT}"
check_port_number SIM2_PORT "${SIM2_PORT}"
if [[ "${LAB_PORT}" == "${SIM1_PORT}" || "${LAB_PORT}" == "${SIM2_PORT}" || "${SIM1_PORT}" == "${SIM2_PORT}" ]]; then
    echo "ERRO: LAB_PORT (${LAB_PORT}), SIM1_PORT (${SIM1_PORT}) e SIM2_PORT (${SIM2_PORT}) precisam ser diferentes." >&2
    exit 2
fi

if [[ "${SDK_JAR}" != "${DEFAULT_SDK_JAR}" && ! -f "${SDK_JAR}" ]]; then
    echo "ERRO: SIMUT_SDK_JAR não existe: ${SDK_JAR}" >&2
    exit 1
fi

# 0 = livre; 1 = EADDRINUSE; 2 = EACCES/PermissionError; 3 = outro OSError.
# SO_REUSEADDR como nos servidores: conexões em TIME_WAIT do laboratório que acabou de parar não contam como "ocupada".
port_bind_status() {
    local rc=0
    python3 - "$1" <<'PY' || rc=$?
import errno
import socket
import sys

with socket.socket() as sock:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", int(sys.argv[1])))
    except PermissionError:
        sys.exit(2)
    except OSError as exc:
        if exc.errno == errno.EACCES:
            sys.exit(2)
        if exc.errno == errno.EADDRINUSE:
            sys.exit(1)
        sys.exit(3)
PY
    return "${rc}"
}

# Recusa portas sem permissão (ex.: < 1024) antes de derrubar qualquer laboratório em execução.
for entry in "painel (LAB_PORT):${LAB_PORT}" "simulador 1 (SIM1_PORT):${SIM1_PORT}" "simulador 2 (SIM2_PORT):${SIM2_PORT}"; do
    label="${entry%:*}"
    port="${entry##*:}"
    port_rc=0
    port_bind_status "${port}" || port_rc=$?
    if (( port_rc == 2 )); then
        echo "ERRO: sem permissão para abrir a porta ${port} (${label})." >&2
        echo "      Use portas >= 1024 com LAB_PORT, SIM1_PORT e SIM2_PORT." >&2
        exit 1
    fi
done

mkdir -p "${BUILD_DIR}"
BUILD_DIR="$(cd "${BUILD_DIR}" && pwd)"
CLASSES_DIR="${BUILD_DIR}/classes"
export LAB_BUILD_DIR="${BUILD_DIR}"  # o stop_lab.sh enxerga a mesma pasta de .pid

LOCK_FILE="${BUILD_DIR}/.lab.lock"
if ! command -v flock >/dev/null 2>&1; then
    echo "ERRO: o comando flock (pacote util-linux) não foi encontrado; ele protege o laboratório de dois start_lab.sh ao mesmo tempo." >&2
    exit 2
fi
exec 9>>"${LOCK_FILE}"
if ! flock -n 9; then
    echo "ERRO: outro start_lab.sh ou stop_lab.sh está mexendo no laboratório de ${BUILD_DIR} (trava ${LOCK_FILE})." >&2
    echo "      Espere ele terminar e rode de novo. Nada foi iniciado nem encerrado por este comando." >&2
    exit 1
fi

# Derruba um laboratório anterior; o stop_lab.sh só mata o que for do laboratório (avisa sobre o resto).
bash "${LAB_DIR}/stop_lab.sh" >/dev/null || true

# Porta ocupada: parar aqui. Se o dono respondesse 200 ao teste de saúde, um laboratório novo que morresse
# no bind passaria por "pronto" olhando o laboratório velho.
for entry in "painel (LAB_PORT):${LAB_PORT}" "simulador 1 (SIM1_PORT):${SIM1_PORT}" "simulador 2 (SIM2_PORT):${SIM2_PORT}"; do
    label="${entry%:*}"
    port="${entry##*:}"
    port_rc=0
    port_bind_status "${port}" || port_rc=$?
    if (( port_rc == 1 )); then
        echo "ERRO: a porta ${port} (${label}) já está em uso por outro processo." >&2
        echo "      Encerre-o, ou escolha outra porta com LAB_PORT, SIM1_PORT e SIM2_PORT." >&2
        exit 1
    elif (( port_rc == 2 )); then
        echo "ERRO: sem permissão para abrir a porta ${port} (${label})." >&2
        echo "      Use portas >= 1024 com LAB_PORT, SIM1_PORT e SIM2_PORT." >&2
        exit 1
    elif (( port_rc != 0 )); then
        echo "ERRO: não foi possível abrir a porta ${port} (${label})." >&2
        exit 1
    fi
done

# ---------------------------------------------------------------------------------------------------
# JAR do SDK e compilação do servidor
# ---------------------------------------------------------------------------------------------------

# 0 se alguma fonte do SDK é mais nova que o JAR padrão: um JAR velho entrava em silêncio e o laboratório rodava um SDK que
# já não era o do repositório. Sem a pasta de fontes (uma árvore só com o JAR) não há o que comparar nem como recompilar.
sdk_jar_is_stale() {
    [[ -d "${ROOT_DIR}/java/src/main/java" ]] || return 1
    [[ -n "$(find "${ROOT_DIR}/java/src/main/java" -name '*.java' -newer "${SDK_JAR}" -print -quit)" ]]
}

# Compila o SDK numa pasta PRÓPRIA do laboratório (nunca em java/target/classes, que é do java/build_and_test.sh e do Maven:
# o rm -rf de lá apagava a saída deles) e troca o JAR por rename: quem lê o JAR nunca vê um arquivo pela metade.
build_sdk_jar() {
    local reason="$1" sdk_classes="${BUILD_DIR}/sdk-classes" tmp_jar="${SDK_JAR}.tmp.$$"
    echo "==> Gerando ${SDK_JAR} (${reason}; Java 17 bytecode)..."
    rm -rf "${sdk_classes}"
    mkdir -p "${sdk_classes}" "$(dirname "${SDK_JAR}")"
    mapfile -t MAIN_SRCS < <(find "${ROOT_DIR}/java/src/main/java" -name '*.java' | sort)
    javac --release 17 -Xlint:all -Werror -encoding UTF-8 -d "${sdk_classes}" "${MAIN_SRCS[@]}"
    jar --create --file "${tmp_jar}" -C "${sdk_classes}" . || { rm -f "${tmp_jar}"; return 1; }
    mv -f "${tmp_jar}" "${SDK_JAR}"
}

if [[ "${SDK_JAR}" != "${DEFAULT_SDK_JAR}" ]]; then
    # Um JAR escolhido pelo usuário é dele: o script não o gera nem o troca.
    if [[ ! -f "${SDK_JAR}" ]]; then
        echo "ERRO: SIMUT_SDK_JAR não existe: ${SDK_JAR}" >&2
        exit 1
    fi
elif [[ ! -f "${SDK_JAR}" ]]; then
    build_sdk_jar "não existe"
elif sdk_jar_is_stale; then
    build_sdk_jar "há fontes do SDK mais novas que o JAR"
fi

echo "==> Compilando SimutLabServer.java..."
rm -rf "${CLASSES_DIR}"
mkdir -p "${CLASSES_DIR}"
javac --release 17 -Xlint:all -Werror -encoding UTF-8 \
    -cp "${SDK_JAR}" \
    -d "${CLASSES_DIR}" \
    "${LAB_DIR}/src/lab/SimutLabServer.java"

# ---------------------------------------------------------------------------------------------------
# Subida, com limpeza se qualquer passo falhar
# ---------------------------------------------------------------------------------------------------

# A partir daqui há processos em segundo plano: qualquer saída com erro (incluindo Ctrl-C) derruba o que
# já subiu, em vez de deixar simuladores órfãos ocupando as portas.
cleanup_on_failure() {
    local rc=$?
    trap - EXIT INT TERM
    if (( rc != 0 )); then
        echo "==> O laboratório não subiu; encerrando o que já tinha iniciado..." >&2
        bash "${LAB_DIR}/stop_lab.sh" >/dev/null 2>&1 || true
    fi
    exit "${rc}"
}
trap cleanup_on_failure EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# 0 se o processo existe e não é zumbi. O estado vem de /proc/<pid>/status: a linha de comando NÃO serve aqui,
# porque durante o exec (os primeiros milissegundos do `nohup ... java`) ela volta vazia e um processo recém-lançado
# pareceria morto.
process_alive() {
    local state
    state="$(sed -n 's/^State:[[:space:]]*\(.\).*/\1/p' "/proc/$1/status" 2>/dev/null)" || return 1
    [[ -n "${state}" && "${state}" != "Z" && "${state}" != "X" ]]
}

# 0 se a URL devolve um JSON cujo campo vale o esperado. O endereço vai por argumento: nunca dentro do código Python.
json_field_equals() {
    python3 -c '
import json
import sys
import urllib.request

url, field, expected = sys.argv[1:4]
# Sem proxy: urlopen obedece http_proxy/HTTP_PROXY, e com um proxy no ambiente (e sem no_proxy para 127.0.0.1) a sonda nunca
# chegava ao serviço local, nunca confirmava e derrubava processos saudáveis.
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with opener.open(url, timeout=1) as resp:
        data = json.load(resp)
except Exception:
    sys.exit(1)
sys.exit(0 if str(data.get(field)) == expected else 1)
' "$1" "$2" "$3" >/dev/null 2>&1
}

# Espera o serviço responder com a identidade esperada (campo do JSON), e desiste cedo se o processo morrer:
# um 200 qualquer não basta, pode ser de outro programa na mesma porta.
wait_ready() {
    local label="$1" pid="$2" url="$3" field="$4" expected="$5" log="$6" limit="$7"
    local deadline=$(( SECONDS + limit ))
    while (( SECONDS < deadline )); do
        if ! process_alive "${pid}"; then
            echo "ERRO: ${label} (PID ${pid}) encerrou antes de responder. Fim de ${log}:" >&2
            tail -n 15 "${log}" >&2 || true
            return 1
        fi
        if json_field_equals "${url}" "${field}" "${expected}"; then
            return 0
        fi
        sleep 0.15
    done
    echo "ERRO: ${label} não respondeu em ${url} em ${limit} s (veja ${log})." >&2
    return 1
}

# Campo 22 de /proc/<pid>/stat (starttime, em ticks desde o boot). O nome do processo (campo 2) vem entre parênteses e
# pode ter espaço e `)`: os campos se contam a partir do ÚLTIMO ") ". O stop_lab.sh tem a mesma função, que compara
# o que esta grava.
proc_starttime() {
    local stat rest
    local -a fields
    { stat="$(<"/proc/$1/stat")"; } 2>/dev/null || return 1
    rest="${stat##*) }"
    read -r -a fields <<<"${rest}"
    [[ -n "${fields[19]:-}" ]] || return 1
    printf '%s\n' "${fields[19]}"
}

# Grava <nome>.pid como `PID:STARTTIME:PORTA`. O starttime é lido logo depois do `&`: o processo já existe, e o instante
# de nascimento não muda quando ele troca de programa (nohup -> env -> java). Se ele já morreu e foi recolhido, não há
# starttime a gravar nem processo a derrubar; o wait_ready conta o que houve, com o fim do log.
record_process() {
    local name="$1" pid="$2" port="$3" starttime
    starttime="$(proc_starttime "${pid}")" || return 0
    echo "${pid}:${starttime}:${port}" >"${BUILD_DIR}/${name}.pid"
}

start_simulator() {
    local number="$1" port="$2" uid="$3" name="$4"
    echo "==> Subindo simulador SIMUT ${number} em http://127.0.0.1:${port}..."
    nohup python3 "${ROOT_DIR}/simulator/simut_sim.py" \
        --host 127.0.0.1 \
        --port "${port}" \
        --uid "${uid}" \
        --name "${name}" \
        --reboot-ms 300 \
        --webhook-url "http://127.0.0.1:${LAB_PORT}/webhook/simut" \
        </dev/null >"${BUILD_DIR}/sim${number}.log" 2>&1 9>&- &
    LAUNCHED_PID=$!
    record_process "sim${number}" "${LAUNCHED_PID}" "${port}"
}

start_simulator 1 "${SIM1_PORT}" "${SIM1_UID}" Camara-Fria-01
SIM1_PID="${LAUNCHED_PID}"
start_simulator 2 "${SIM2_PORT}" "${SIM2_UID}" Sala-Vacinas-02
SIM2_PID="${LAUNCHED_PID}"

wait_ready "Simulador 1" "${SIM1_PID}" "http://127.0.0.1:${SIM1_PORT}/_sim/state" uid "${SIM1_UID}" "${BUILD_DIR}/sim1.log" 20
wait_ready "Simulador 2" "${SIM2_PID}" "http://127.0.0.1:${SIM2_PORT}/_sim/state" uid "${SIM2_UID}" "${BUILD_DIR}/sim2.log" 20

echo "==> Subindo SimutLabServer em http://127.0.0.1:${LAB_PORT}..."
nohup env \
    LAB_PORT="${LAB_PORT}" \
    SIM1_PORT="${SIM1_PORT}" \
    SIM2_PORT="${SIM2_PORT}" \
    LAB_DATA_DIR="${BUILD_DIR}" \
    LAB_WEB_DIR="${LAB_DIR}/web" \
    java -cp "${SDK_JAR}:${CLASSES_DIR}" lab.SimutLabServer \
    </dev/null >"${BUILD_DIR}/server.log" 2>&1 9>&- &
SERVER_PID=$!
record_process server "${SERVER_PID}" "${LAB_PORT}"

# O servidor faz a carga inicial dos 2 aparelhos antes de atender (até 9 s com um aparelho fora do ar).
wait_ready "SimutLabServer" "${SERVER_PID}" "http://127.0.0.1:${LAB_PORT}/api/lab/health" port "${LAB_PORT}" "${BUILD_DIR}/server.log" 40

trap - EXIT INT TERM

DEFAULT_BUILD_DIR="$(cd "${LAB_DIR}" && pwd)/build"
if [[ "${BUILD_DIR}" == "${DEFAULT_BUILD_DIR}" ]]; then
    STOP_CMD="bash lab/stop_lab.sh"
else
    printf -v STOP_CMD 'LAB_BUILD_DIR=%q bash lab/stop_lab.sh' "${BUILD_DIR}"
fi

echo ""
echo "=================================================================="
echo " Laboratório SIMUT SDK pronto!"
echo "=================================================================="
echo " Painel Web + Backend Java : http://127.0.0.1:${LAB_PORT}"
echo " Simulador 1 (Câmara Fria) : http://127.0.0.1:${SIM1_PORT}"
echo " Simulador 2 (Sala Vacinas): http://127.0.0.1:${SIM2_PORT}"
echo " Banco local (espelho SQL) : ${BUILD_DIR}/db_state.json"
echo " Logs                      : ${BUILD_DIR}/server.log, sim1.log, sim2.log"
echo " Parar tudo                : ${STOP_CMD}"
echo "=================================================================="
