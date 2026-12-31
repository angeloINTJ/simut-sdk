#!/usr/bin/env bash
# Derruba o laboratório: o SimutLabServer e os 2 simuladores que o start_lab.sh iniciou.
#
# Cada arquivo .pid guarda `PID:STARTTIME:PORTA`, gravado pelo start_lab.sh logo depois de lançar o processo. STARTTIME
# é o campo 22 de /proc/<pid>/stat: o instante em que o processo nasceu, em ticks desde o boot. O PID só é obedecido
# se ainda for o MESMO processo: mesmo starttime, mesmo dono e a linha de comando do laboratório (argumentos inteiros,
# não um trecho de texto). O número de um PID é reaproveitado e os .pid sobrevivem a um reboot; um processo qualquer
# do mesmo usuário que cite `simut_sim.py` num argumento (um `tail -f`, um simulador iniciado à mão) nasceu em outro
# instante e é deixado em paz. Um .pid que não vale é apagado com um aviso, sem matar ninguém.
# Um .pid só com o PID (escrito por uma versão antiga destes scripts) não prova nada e também não é obedecido.
# Precisa de /proc (Linux).
#
# Só diz "encerrado" (código 0) se de fato encerrou: depois de parar o que reconhece, confere que nenhuma das portas gravadas
# nos .pid continua escutando e que nenhum processo do laboratório sobreviveu ao SIGKILL. Se sobrou algo, diz o que e sai
# com código 1: um processo que o script recusou por não reconhecer (uma linha de comando diferente) também aparece, pela porta.
#
# Trava: um flock em ${LAB_BUILD_DIR}/.lab.lock (a mesma do start_lab.sh) impede o stop de rodar junto com um start ou outro
# stop. Chamado pelo start_lab.sh, herda o descritor 9 e a trava dele; sozinho, espera até LAB_LOCK_WAIT_SEC.
#
# Variáveis opcionais:
#   LAB_BUILD_DIR      onde ficam os .pid (padrão lab/build).
#   LAB_LOCK_WAIT_SEC  quantos segundos esperar outro start/stop terminar (padrão 120, mais que a pior subida).
set -euo pipefail

LAB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${LAB_DIR}/.." && pwd)"
BUILD_DIR="${LAB_BUILD_DIR:-${LAB_DIR}/build}"
SIM_SCRIPT="${ROOT_DIR}/simulator/simut_sim.py"
LOCK_WAIT_SEC="${LAB_LOCK_WAIT_SEC:-120}"

ARGV=()   # preenchido por read_argv
WHY=""    # preenchido por is_lab_process quando ele recusa o PID
STUCK=()  # processos do laboratório que continuaram vivos depois do SIGKILL
PORTS=()  # "nome:porta" de cada .pid válido: no fim nada pode estar escutando nelas
FOUND_PID=0

if [[ ! "${LOCK_WAIT_SEC}" =~ ^[0-9]+$ ]]; then
    echo "ERRO: LAB_LOCK_WAIT_SEC='${LOCK_WAIT_SEC}' não é um número de segundos." >&2
    exit 2
fi
if [[ ! -d "${BUILD_DIR}" ]]; then
    echo "Nada para encerrar: ${BUILD_DIR} não existe."
    exit 0
fi
BUILD_DIR="$(cd "${BUILD_DIR}" && pwd)"
LOCK_FILE="${BUILD_DIR}/.lab.lock"
if ! command -v flock >/dev/null 2>&1; then
    echo "ERRO: o comando flock (pacote util-linux) não foi encontrado; ele protege o laboratório de um start e um stop ao mesmo tempo." >&2
    exit 2
fi
# O start_lab.sh passa o descritor 9, já com a trava, a este script: então ela vale e não se espera por ela. Sem isso, o
# descritor é aberto aqui e a trava é pedida (esperando outro start ou stop terminar). O 9 é reconhecido pelo ARQUIVO (mesmo
# dispositivo e inode, `-ef`), não pelo texto do caminho: /proc/self/fd/9 mostra o caminho físico e LOCK_FILE o lógico, e os
# dois diferem quando LAB_BUILD_DIR, ou o repositório, está atrás de um link simbólico. Comparados como texto, o stop chamado
# pelo start não reconhecia a trava que o próprio start segura, esperava LAB_LOCK_WAIT_SEC e saía com 1.
if ! [[ /proc/self/fd/9 -ef "${LOCK_FILE}" ]]; then
    exec 9>>"${LOCK_FILE}"
fi
if ! flock -w "${LOCK_WAIT_SEC}" 9; then
    echo "ERRO: outro start_lab.sh ou stop_lab.sh continua mexendo no laboratório de ${BUILD_DIR} depois de ${LOCK_WAIT_SEC} s (trava ${LOCK_FILE})." >&2
    echo "      Nada foi encerrado por este comando. Espere o outro terminar e rode de novo." >&2
    exit 1
fi

# Campo 22 de /proc/<pid>/stat. O nome do processo (campo 2) vem entre parênteses e pode ter espaço e `)` dentro
# (`x) y (z`): os campos se contam a partir do ÚLTIMO ") ", não do começo da linha. O start_lab.sh tem a mesma
# função, que grava o que esta compara.
proc_starttime() {
    local stat rest
    local -a fields
    { stat="$(<"/proc/$1/stat")"; } 2>/dev/null || return 1
    rest="${stat##*) }"
    read -r -a fields <<<"${rest}"
    [[ -n "${fields[19]:-}" ]] || return 1
    printf '%s\n' "${fields[19]}"
}

# Os argumentos de /proc/<pid>/cmdline, um por elemento de ARGV (separados por NUL: um argumento pode ter espaço).
read_argv() {
    ARGV=()
    local arg
    [[ -r "/proc/$1/cmdline" ]] || return 1
    # Se o processo sair durante a leitura, read pode falhar sem definir arg.
    # Só argumentos completos, terminados em NUL, servem para identificar o processo.
    while IFS= read -r -d '' arg; do
        ARGV+=("${arg}")
    done 2>/dev/null <"/proc/$1/cmdline"
}

# 0 se ARGV é a linha de comando que o start_lab.sh dá a esse papel, argumento por argumento:
#   server  java [opções da JVM] -cp <jar>:<classes> lab.SimutLabServer
#   sim     python3 <raiz>/simulator/simut_sim.py ... --port <porta gravada no .pid> ...
# As opções da JVM antes do -cp são aceitas: um `java` embrulhado num script que acrescenta -Xmx, -D e afins continua sendo o
# processo que o start_lab.sh iniciou (com a forma de 4 argumentos exatos, o stop o recusava, apagava o .pid e deixava o
# servidor órfão). A classe principal precisa ser a ÚLTIMA palavra, e tem de haver um classpath.
# O simulador também precisa ser o script DESTA árvore (caminho canônico), não o de outra cópia do repositório.
argv_is_lab() {
    local role="$1" port="$2" i seen_classpath=0
    case "${role}" in
        server)
            (( ${#ARGV[@]} >= 2 )) || return 1
            [[ "${ARGV[0]##*/}" == java ]] || return 1
            for (( i = 1; i < ${#ARGV[@]}; i++ )); do
                case "${ARGV[i]}" in
                    -cp|-classpath|--class-path) seen_classpath=1; i=$(( i + 1 )) ;;
                    -p|--module-path|--add-opens|--add-exports|--add-modules|--add-reads) i=$(( i + 1 )) ;;
                    -*) ;;
                    *) [[ "${ARGV[i]}" == lab.SimutLabServer && "${seen_classpath}" == 1 ]] && (( i == ${#ARGV[@]} - 1 )); return ;;
                esac
            done
            return 1
            ;;
        sim)
            (( ${#ARGV[@]} >= 2 )) || return 1
            [[ "${ARGV[0]##*/}" == python* ]] || return 1
            # Caminho relativo seria resolvido a partir do diretório DESTE script, não do processo: só vale absoluto.
            [[ "${ARGV[1]}" == /* ]] || return 1
            [[ "$(readlink -f -- "${ARGV[1]}" 2>/dev/null)" == "$(readlink -f -- "${SIM_SCRIPT}")" ]] || return 1
            for (( i = 2; i + 1 < ${#ARGV[@]}; i++ )); do
                if [[ "${ARGV[i]}" == --port && "${ARGV[i + 1]}" == "${port}" ]]; then
                    return 0
                fi
            done
            return 1
            ;;
        *)
            return 1
            ;;
    esac
}

# 0 se o PID ainda é O processo que o start_lab.sh iniciou; senão devolve 1 e deixa o motivo em WHY (vai para o aviso).
is_lab_process() {
    local pid="$1" starttime="$2" role="$3" port="$4" current owner cmd
    WHY=""
    [[ -d "/proc/${pid}" ]] || { WHY="o processo não existe mais"; return 1; }
    current="$(proc_starttime "${pid}")" || { WHY="não consegui ler /proc/${pid}/stat"; return 1; }
    if [[ "${current}" != "${starttime}" ]]; then
        WHY="o PID é de outro processo hoje: nasceu no tick ${current}, e o .pid guarda o tick ${starttime}"
        return 1
    fi
    owner="$(stat -c '%u' "/proc/${pid}" 2>/dev/null)" || { WHY="não consegui ler o dono do processo"; return 1; }
    [[ "${owner}" == "$(id -u)" ]] || { WHY="o processo é de outro usuário"; return 1; }
    read_argv "${pid}" || true
    if ! argv_is_lab "${role}" "${port}"; then
        cmd="${ARGV[*]:-}"
        [[ -n "${cmd}" ]] || cmd="vazia"
        WHY="o starttime bate, mas a linha de comando não é a do laboratório (${cmd:0:120})"
        return 1
    fi
    return 0
}

# 0 se existe um processo com esse PID, de qualquer dono. `kill -0` não serve: também falha com EPERM,
# que significa "vivo, mas de outro usuário", e não "morto".
pid_exists() {
    [[ "$1" =~ ^[0-9]+$ && -d "/proc/$1" ]]
}

stop_pid_file() {
    local name="$1" role="$2"
    local pid_file="${BUILD_DIR}/${name}.pid"
    [[ -f "${pid_file}" ]] || return 0
    FOUND_PID=1

    local content pid="" starttime="" port="" extra=""
    content="$(tr -d '[:space:]' 2>/dev/null <"${pid_file}" || true)"
    IFS=: read -r pid starttime port extra <<<"${content}" || true

    if [[ "${pid}" =~ ^[0-9]+$ && "${starttime}" =~ ^[0-9]+$ && "${port}" =~ ^[0-9]+$ && -z "${extra}" ]]; then
        PORTS+=("${name}:${port}")
        if is_lab_process "${pid}" "${starttime}" "${role}" "${port}"; then
            echo "Encerrando ${name} (PID ${pid})..."
            kill -TERM "${pid}" 2>/dev/null || true
            # O servidor para o HTTP e faz logout nos aparelhos antes de sair; dá tempo para isso.
            for _ in $(seq 1 50); do
                is_lab_process "${pid}" "${starttime}" "${role}" "${port}" || break
                sleep 0.1
            done
            if is_lab_process "${pid}" "${starttime}" "${role}" "${port}"; then
                echo "AVISO: ${name} (PID ${pid}) não encerrou em 5 s; enviando SIGKILL." >&2
                kill -KILL "${pid}" 2>/dev/null || true
                for _ in $(seq 1 30); do
                    is_lab_process "${pid}" "${starttime}" "${role}" "${port}" || break
                    sleep 0.1
                done
                if is_lab_process "${pid}" "${starttime}" "${role}" "${port}"; then
                    STUCK+=("${name} (PID ${pid}) continua vivo depois do SIGKILL; o .pid ficou para uma nova tentativa")
                    return 0  # o .pid fica: apagá-lo perderia o único registro de um processo que ainda existe
                fi
            fi
        elif pid_exists "${pid}"; then
            echo "AVISO: ${name}.pid aponta para o PID ${pid}, que não é mais o processo deste laboratório (${WHY})." \
                "Deixei o processo em paz e apaguei o .pid velho." >&2
        fi
    elif [[ "${content}" =~ ^[0-9]+$ ]]; then
        if pid_exists "${content}"; then
            echo "AVISO: ${name}.pid só tem o PID ${content}, sem starttime (formato de uma versão antiga do start_lab.sh):" \
                "não há como provar que esse PID ainda é do laboratório. Deixei o processo em paz e apaguei o .pid." \
                "Se for um laboratório antigo ainda de pé, encerre-o à mão uma vez." >&2
        fi
    elif [[ -n "${content}" ]]; then
        echo "AVISO: ${name}.pid tinha um conteúdo que não é PID:STARTTIME:PORTA ('${content:0:60}'); apaguei o arquivo." >&2
    fi
    rm -f "${pid_file}"
}

# 0 se nada escuta na porta (SO_REUSEADDR, como nos servidores: conexões em TIME_WAIT não contam como "ocupada").
port_is_free() {
    python3 - "$1" <<'PY'
import socket
import sys

with socket.socket() as sock:
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", int(sys.argv[1])))
    except OSError:
        sys.exit(1)
PY
}

# Observa até 3 s a porta ficar livre (o kernel só a solta quando o processo termina de sair); 0 se ficou.
wait_port_free() {
    local i
    for (( i = 0; i < 30; i++ )); do
        port_is_free "$1" && return 0
        sleep 0.1
    done
    return 1
}

# O servidor primeiro: ele faz logout nos simuladores ao encerrar, então eles ainda precisam estar de pé.
stop_pid_file "server" server
stop_pid_file "sim1" sim
stop_pid_file "sim2" sim

if (( FOUND_PID == 0 )); then
    OPEN_PORTS=()
    for entry in "server:${LAB_PORT:-8090}" "sim1:${SIM1_PORT:-18081}" "sim2:${SIM2_PORT:-18082}"; do
        name="${entry%%:*}"
        port="${entry##*:}"
        if [[ "${port}" =~ ^[0-9]+$ ]] && (( 10#${port} >= 1 && 10#${port} <= 65535 )); then
            if ! port_is_free "${port}"; then
                OPEN_PORTS+=("a porta ${port} (${name}) continua em uso; veja quem é com: ss -ltnp 'sport = :${port}'")
            fi
        fi
    done
    if (( ${#OPEN_PORTS[@]} > 0 )); then
        echo "ERRO: nenhum arquivo .pid foi encontrado em ${BUILD_DIR}, mas há porta(s) do laboratório em uso:" >&2
        for item in "${OPEN_PORTS[@]}"; do
            echo "  - ${item}" >&2
        done
        exit 1
    fi
    echo "Nada registrado para encerrar em ${BUILD_DIR}."
    exit 0
fi

# "Encerrado" só vale se for verdade: um processo que sobreviveu ao SIGKILL, ou que o script recusou por não reconhecer
# (apagando o .pid), continua escutando na porta que o start_lab.sh gravou.
PROBLEMS=("${STUCK[@]+"${STUCK[@]}"}")
for entry in "${PORTS[@]+"${PORTS[@]}"}"; do
    name="${entry%%:*}"
    port="${entry##*:}"
    if ! wait_port_free "${port}"; then
        PROBLEMS+=("a porta ${port} (${name}) continua em uso por um processo que o stop_lab.sh não encerrou ou não reconhece como do laboratório; veja quem é com: ss -ltnp 'sport = :${port}'")
    fi
done
if (( ${#PROBLEMS[@]} > 0 )); then
    echo "ERRO: o laboratório NÃO foi encerrado por completo:" >&2
    for item in "${PROBLEMS[@]}"; do
        echo "  - ${item}" >&2
    done
    exit 1
fi

echo "Laboratório SIMUT encerrado."
