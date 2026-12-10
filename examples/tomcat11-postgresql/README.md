# Exemplo: backend no Tomcat 11 com PostgreSQL

Um backend mínimo e completo que recebe o que os aparelhos SIMUT enviam, mantém o PostgreSQL igual à configuração de cada aparelho e serve ao front React uma API JSON. Ele usa o `simut-sdk` do jeito que o [MANUAL](../../docs/MANUAL.md) recomenda. Copie o projeto, troque o pacote `com.example.simut` pelo da sua empresa e adapte.

Requer aparelhos com o firmware simut-pro **v3.0.4-pro ou mais novo**; o ambiente é o único suportado por enquanto ([escopo de suporte](../../README.md#escopo-de-suporte)).

**Verificado em 2026-12-09** pelo [`run_e2e.py`](run_e2e.py) com Tomcat 11.0.30 (tarball da Apache), JDK Temurin 21.0.13.1, Maven 3.9.16, PostgreSQL 16 e 18 (imagens Docker oficiais) e o simulador deste repositório no papel do aparelho (firmware `3.0.4-pro`). O resultado está em [`docs/VERIFICATION.md`](../../docs/VERIFICATION.md#exemplo-tomcat-11--postgresql-2026-12-09-host-e-simulador).

## O que ele faz

| Rota | Quem chama | O que acontece |
|---|---|---|
| `POST /simut/webhook/simut` | O aparelho, a cada lote de telemetria (modo JSON) | Grava as leituras em `simut_readings` e responde `200` na hora. Se o `X-SIMUT-Cfg` não é o CRC que o banco conhece, relê o aparelho em segundo plano e atualiza `simut_devices`, `simut_sensors` e `simut_users` |
| `POST /simut/webhook/simut/alarm` | O aparelho, a cada evento da 2ª linha (alarmes, falhas, manutenção) | Grava os eventos em `simut_alarm_events` e equaliza do mesmo jeito |
| `GET /simut/api/devices` | O front | Lista os aparelhos, com o CRC e a hora da última equalização |
| `GET /simut/api/devices/{uid}/sensors` | O front | Sensores, nomes e limites, lidos do banco: o aparelho não é consultado |
| `PUT /simut/api/devices/{uid}/sensors/{slot}/alarms` | O front | Muda limites de alarme no aparelho pelo SDK; corpo como `{"tempMin":2.5,"tempMax":8.0}` |

O aparelho não assina o que envia, então o webhook confere cada pedido antes de acreditar nele. Ele recusa:

- pedido com `Origin` (vem de navegador);
- `X-SIMUT-Uid` ausente ou fora de `simut_devices`;
- IP de origem diferente do host cadastrado para aquele uid;
- corpo acima de 256 KiB, `Content-Type` que não é JSON e JSON malformado.

A resposta ao aparelho não espera a releitura: contra um aparelho falso que leva 6 s para responder, o POST que dispara a releitura foi respondido em 4 ms. Depois de cada releitura, o registry segura a próxima do mesmo aparelho por 5 s; mudanças que chegam durante uma releitura viram uma só releitura em seguida.

## O que fica por sua conta

- **Login e CORS da API do front.** As rotas `/api/devices` não têm autenticação: quem alcança a URL muda limites nos aparelhos. Ponha um `Filter`, a segurança do contêiner ou o proxy reverso na frente.
- **Aparelho novo sem reiniciar.** A lista vem de `simut_devices` quando a aplicação sobe. Uma linha nova só vale depois de publicar o WAR de novo (ou de reiniciar o Tomcat), a menos que você chame `registry.register(...)` num endpoint de administração seu.
- **Retenção das leituras.** `simut_readings` cresce sem limite.
- **HTTPS com CA própria.** Passe ao registry um `HttpClient` com o seu `SSLContext` ([MANUAL §4](../../docs/MANUAL.md#o-que-o-simutclient-e-o-simutclientregistry-fazem-internamente-por-você)) e feche-o você mesmo no undeploy.
- **Proxy reverso.** Atrás dele, o IP de origem do webhook é o do proxy: configure o `RemoteIpValve` do Tomcat para os proxies em que você confia.
- **Pedidos lentos de propósito.** Um `PUT` para um aparelho com o display em uso segura uma thread do Tomcat enquanto o SDK espera e repete: 15,0 s na verificação, com o `Retry-After` de 5 s do simulador. Sem login na API, uma rajada desses pedidos ocupa as threads que o webhook também usa: limite a taxa no proxy.
- **Quais aparelhos existem.** Para ajudar no cadastro, o webhook responde `404` a um uid desconhecido e `403` a um uid conhecido vindo de outro endereço, o que deixa quem alcança a URL descobrir quais uids estão cadastrados. Numa rede em que isso importa, responda `403` aos dois.

## Passo a passo no Ubuntu Server

Os comandos partem da raiz deste repositório. `troque-esta-senha` é sempre um lugar para a sua senha.

### 1. Instale Java 21, Maven, PostgreSQL e Tomcat 11

No Ubuntu 26.04 LTS tudo vem do `apt` (pacotes conferidos com `apt-cache policy` em 2026-12-09: `openjdk-21-jdk` 21.0.13.1, `maven` 3.9.12, `postgresql` 18, `tomcat11` 11.0.27, `libpostgresql-jdbc-java` 42.7.10):

```bash
sudo apt install openjdk-21-jdk maven postgresql tomcat11
```

Num Ubuntu cujo `apt` não tem o pacote `tomcat11`, instale o tarball da Apache (<https://tomcat.apache.org/download-11.cgi>) com o JDK 21. A verificação deste exemplo usou o tarball 11.0.30; o comando `apt` acima não foi executado nela.

Onde fica cada coisa nos dois jeitos de instalar:

| | Pacote `tomcat11` do Ubuntu | Tarball da Apache |
|---|---|---|
| `CATALINA_BASE` | `/var/lib/tomcat11` (o `conf` é `/etc/tomcat11`) | o diretório onde você o extraiu, ou o seu `CATALINA_BASE` |
| Driver JDBC | `/var/lib/tomcat11/lib/` | `$CATALINA_BASE/lib/` |
| WAR | `/var/lib/tomcat11/webapps/` | `$CATALINA_BASE/webapps/` |
| Logs | `/var/log/tomcat11/` e `journalctl -u tomcat11` | `$CATALINA_BASE/logs/` |
| Serviço | `tomcat11.service`, usuário `tomcat` | uma unidade systemd sua |

### 2. O SDK vem do Maven Central

O `pom.xml` do exemplo declara `io.github.angelointj:simut-sdk:0.1.0`, e o Maven o baixa no build do passo 4. Não há nada a instalar.

Para testar o exemplo com o SDK deste repositório, por exemplo uma mudança ainda não publicada, instale-o antes no repositório Maven local, que o Maven consulta antes do Central (o [`run_e2e.py`](run_e2e.py) faz isso):

```bash
mvn -f java/pom.xml install
```

### 3. Crie o banco

```bash
sudo -u postgres createuser --pwprompt simut
sudo -u postgres createdb --owner simut simut
psql -h 127.0.0.1 -U simut -d simut -v ON_ERROR_STOP=1 -f examples/tomcat11-postgresql/sql/schema.sql
```

O `createuser` e o `psql` pedem a senha; ela não fica no histórico do shell. O [`sql/schema.sql`](sql/schema.sql) cria as três tabelas do MANUAL (§5), sem nenhuma mudança, e mais `simut_readings` e `simut_alarm_events`.

### 4. Gere o WAR

```bash
mvn -f examples/tomcat11-postgresql/pom.xml package
```

Sai `examples/tomcat11-postgresql/target/simut.war`; o nome do arquivo é o caminho da aplicação, `/simut`. O WAR leva o SDK e o Jackson; o driver do PostgreSQL fica de fora de propósito (próximo passo).

### 5. Configure o Tomcat

**Driver JDBC.** O pool `jdbc/simut` é do Tomcat, não da aplicação, então o driver vai no `lib` do `CATALINA_BASE` (no pacote do Ubuntu, `/var/lib/tomcat11/lib/`; no tarball, `$CATALINA_BASE/lib/`):

```bash
sudo cp ~/.m2/repository/org/postgresql/postgresql/42.7.15/postgresql-42.7.15.jar /var/lib/tomcat11/lib/
```

Esse é o jar que o passo 4 baixou, o mesmo que a verificação usou.

**Configuração.** Tudo vem de variáveis de ambiente, num arquivo que só o root lê, entregue ao Tomcat pelo systemd:

```bash
sudo install -d -m 755 /etc/simut
sudo install -m 600 examples/tomcat11-postgresql/simut.env.example /etc/simut/simut.env
sudo nano /etc/simut/simut.env
sudo systemctl edit tomcat11
```

No arquivo, preencha as cinco variáveis (o [`simut.env.example`](simut.env.example) explica cada uma). No editor do `systemctl edit`, acrescente:

```ini
[Service]
EnvironmentFile=/etc/simut/simut.env
```

| Variável | Lida por | O que é |
|---|---|---|
| `CATALINA_OPTS` | Tomcat | Liga o `EnvironmentPropertySource`, que troca cada `${NOME}` do `META-INF/context.xml` pela variável de mesmo nome. Sem ele, o pool tenta conectar em `${SIMUT_DB_URL}`, literalmente |
| `SIMUT_DB_URL` | `context.xml` | `jdbc:postgresql://127.0.0.1:5432/simut` |
| `SIMUT_DB_USER` e `SIMUT_DB_PASSWORD` | `context.xml` | O papel do passo 3 |
| `SIMUT_SERVICE_USER` e `SIMUT_SERVICE_PASSWORD` | `SimutBootstrap` | A conta de serviço criada nos aparelhos, com a máscara `7945` ([MANUAL §2](../../docs/MANUAL.md#criando-a-conta-de-serviço-dedicada-no-simut)) |

As senhas chegam ao Tomcat pelo ambiente, nunca pela linha de comando que o `ps` mostra (o `run_e2e.py` confere isso). Faltando uma das cinco, o deploy falha com `Configuração ausente: defina ...`, dizendo quais.

### 6. Cadastre os aparelhos e publique

```bash
psql -h 127.0.0.1 -U simut -d simut -c "INSERT INTO simut_devices (uid, host, port, use_https) VALUES ('E6642815E34C1824', '192.168.3.24', 80, false);"
```

O `uid` é o número de série da placa, o mesmo do cabeçalho `X-SIMUT-Uid`. Se você não o sabe, aponte o aparelho para o servidor antes de cadastrá-lo (passo 7): o log do Tomcat mostra `Webhook recusado: uid desconhecido <serial> vindo de <ip>`.

```bash
sudo cp examples/tomcat11-postgresql/target/simut.war /var/lib/tomcat11/webapps/
sudo systemctl restart tomcat11
```

No log, `SIMUT backend pronto: 1 de 1 aparelho(s) registrado(s)` diz que a aplicação subiu e quantos aparelhos ela atende.

### 7. Aponte os aparelhos para o servidor

No aparelho, configure a telemetria HTTP em modo JSON com o servidor, a porta e o caminho `/simut/webhook/simut`, e ligue a 2ª linha de alarmes com o caminho vazio: assim ela usa o da telemetria seguido de `/alarm`. Pelo console serial, segundo a ajuda do firmware `3.0.4-pro`, são estes comandos (esta verificação não os executou numa placa):

```text
conf tel server 192.168.3.10
conf tel port 8080
conf tel path /simut/webhook/simut
conf tel mode json
alarm set on
```

### 8. Confira

```bash
curl -s http://127.0.0.1:8080/simut/api/devices
```

Depois do primeiro envio do aparelho, `cfgCrc` e `lastSyncAt` deixam de ser `null`, e `GET /simut/api/devices/<uid>/sensors` mostra os sensores.

## Experimentar sem placa

Com o [simulador](../../simulator/README.md) no lugar do aparelho, na mesma máquina do Tomcat:

```bash
python3 simulator/simut_sim.py --port 18081 --uid SIMU000000000001 \
  --webhook-url http://127.0.0.1:8080/simut/webhook/simut/alarm
```

Cadastre-o com `('SIMU000000000001', '127.0.0.1', 18081, false)`, publique de novo e mande um lote como o aparelho faria (o simulador não envia telemetria sozinho):

```bash
curl -s -X POST http://127.0.0.1:8080/simut/webhook/simut \
  -H 'Content-Type: application/json' -H 'X-SIMUT-Uid: SIMU000000000001' \
  -H 'X-SIMUT-Ver: 3.0.4-pro' -H 'X-SIMUT-Env: releasetwo' -H 'X-SIMUT-Cfg: 00000000' \
  -d '[{"ts":1765300000,"tSTM0001":21.53,"tSTH0001":22.10,"uSTH0001":48.2}]'
```

A conta de serviço do simulador é `servidor` / `servidor1234`: ponha esses valores em `SIMUT_SERVICE_USER` e `SIMUT_SERVICE_PASSWORD` no `/etc/simut/simut.env` e reinicie o Tomcat. Para simular um operador mudando limites no display, use `/_sim/panel_edit` ([MANUAL §8](../../docs/MANUAL.md#rotas-de-simulação-e-injeção-de-falhas-_sim)): o simulador posta o evento `alarm_lim` no webhook de alarmes, e o banco se atualiza.

## A API para o front React

Toda resposta é JSON. Um erro sempre tem `error`, um código estável para o código do front decidir, e `message`, um texto para mostrar ao operador. O `run_e2e.py` lê os tipos TypeScript abaixo deste README e confere que as respostas da API têm exatamente essas chaves; ele também provoca e confere os erros `400`, `404`, `413`, `415`, `502` e `503`.

| Status | `error` | Quando | O que o front faz |
|---|---|---|---|
| `400` | `invalid_body`, `invalid_slot`, `invalid_value` | Dado inválido, recusado antes de chegar ao aparelho | Mostra `message` e deixa corrigir |
| `404` | `device_not_found`, `sensor_not_found`, `not_found` | Aparelho fora de `simut_devices`, slot sem sensor ativo, rota errada | Mostra `message` |
| `405` | `method_not_allowed` | Método errado numa rota que existe (o cabeçalho `Allow` diz o certo) | Corrija a chamada |
| `413` | `payload_too_large` | Corpo acima de 4 KiB | Corrija a chamada |
| `415` | `unsupported_media_type` | Corpo sem `Content-Type: application/json` | Corrija a chamada |
| `422` | `rejected` | O aparelho aplicou parte e recusou os campos em `rejected` | Destaca esses campos |
| `400`, `404`, `422` ou `429` | `device_refused` | O próprio aparelho recusou o pedido, com esse status | Mostra `message`; no `429`, tenta de novo mais tarde |
| `502` | `device_auth_failed`, `device_password_change_required`, `device_api_error`, `device_unreachable` | Problema do servidor com o aparelho: senha da conta de serviço, permissão, rede | Avisa o operador; **não** o manda ao login |
| `503` | `device_busy`, `database_unavailable`, `device_not_registered` | Alguém usa o display do aparelho, o banco não respondeu, o aparelho entrou depois da subida | Tenta de novo depois de `Retry-After` segundos, quando vier |
| `504` | `device_timeout` | O aparelho não respondeu a tempo | Tenta de novo |
| `500` | `internal_error` | Defeito no servidor | Mostra `message`; o detalhe está no log do Tomcat |

Os tipos e as chamadas, em TypeScript (conferidos com o `tsc` 5.9 em modo estrito):

```ts
export interface SimutApiError {
  error: string; // código estável para o front decidir, ex.: "device_busy"
  message: string; // texto para o operador
  rejected?: string[]; // só no 422: os campos que o aparelho recusou
}

export interface DeviceSummary {
  uid: string;
  host: string;
  port: number;
  useHttps: boolean;
  cfgCrc: string | null;
  firmwareVersion: string | null;
  lastSyncAt: string | null;
}

export interface ChannelLimit {
  min: number | null;
  max: number | null;
}

export interface Sensor {
  slot: number;
  active: boolean;
  typeCode: number;
  typeName: string;
  hwId: string;
  rom: string | null;
  name: string;
  alarmsActive: boolean;
  maintRemainingSec: number;
  limits: Partial<Record<"temp" | "hum" | "press" | "lux", ChannelLimit>>;
}

export type AlarmLimits = Partial<
  Record<"tempMin" | "tempMax" | "humMin" | "humMax" | "pressMin" | "pressMax" | "luxMin" | "luxMax", number>
>;

export class SimutRequestError extends Error {
  constructor(
    readonly status: number,
    readonly body: SimutApiError,
    readonly retryAfterSec?: number,
  ) {
    super(body.message);
  }
}

const BASE = "/simut/api";

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(BASE + path, init);
  if (res.ok) return (await res.json()) as T;
  // O exemplo sempre responde erro em JSON; uma página HTML vem do próprio Tomcat (aplicação fora do ar, por exemplo).
  const body: SimutApiError = await res.json().catch(() => ({
    error: "http_" + res.status,
    message: "O servidor respondeu " + res.status + " sem detalhes. Confira se a aplicação está publicada.",
  }));
  const retry = res.headers.get("Retry-After");
  throw new SimutRequestError(res.status, body, retry === null ? undefined : Number(retry));
}

export const listDevices = () => call<DeviceSummary[]>("/devices");

export const listSensors = (uid: string) => call<Sensor[]>(`/devices/${encodeURIComponent(uid)}/sensors`);

export const updateAlarms = (uid: string, slot: number, limits: AlarmLimits) =>
  call<{ status: string; reboot: boolean; applied: string[] }>(
    `/devices/${encodeURIComponent(uid)}/sensors/${slot}/alarms`,
    { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(limits) },
  );
```

Depois de um `PUT` bem-sucedido, o banco mostra os limites novos quando o aparelho fizer o próximo envio (ele leva o CRC novo, e o webhook relê o aparelho). Para ler na hora, chame `client.fetchSnapshot()` e `repository.saveSnapshot(...)` logo depois do `updateAlarms`.

## Problemas comuns

| Sintoma | Causa | O que fazer |
|---|---|---|
| O deploy falha com `Configuração ausente: defina ...` | Falta variável no ambiente do Tomcat | Preencha `/etc/simut/simut.env`, confira o `EnvironmentFile=` e reinicie o Tomcat |
| O deploy falha citando `${SIMUT_DB_URL}` | Falta o `CATALINA_OPTS` com o `EnvironmentPropertySource` | Copie a linha do `simut.env.example` |
| O deploy falha com `Não foi possível ler simut_devices` e o log cita `Cannot load JDBC driver class 'org.postgresql.Driver'` | O driver JDBC não está no `lib` do `CATALINA_BASE` | Passo 5 |
| O deploy falha com `O recurso JNDI jdbc/simut não existe` | O WAR saiu sem o `META-INF/context.xml` | Gere o WAR de novo pelo `pom.xml` do exemplo |
| Webhook `403` `forbidden_source` | O IP do aparelho mudou, ou há um proxy na frente | Corrija `host` em `simut_devices` e publique de novo; com proxy, configure o `RemoteIpValve` |
| Webhook `404` `device_not_found` | O uid não está em `simut_devices` | Passo 6; o log mostra o uid recusado |
| Webhook `415` | O aparelho está em modo CSV ou personalizado | `conf tel mode json`; o aparelho guarda o que não entregou e reenvia |
| A API responde `502` `device_auth_failed` | O aparelho recusou a conta de serviço | Confira `SIMUT_SERVICE_USER`, `SIMUT_SERVICE_PASSWORD` e as permissões da conta |
| Uma edição feita no display demora a chegar ao banco | A releitura tem intervalo mínimo de 5 s por aparelho | Ela chega no primeiro envio do aparelho depois da janela |

## A prova ponta a ponta

```bash
python3 examples/tomcat11-postgresql/run_e2e.py --postgres 16 18
```

Precisa de JDK 21, Maven, Tomcat 11 (em `CATALINA_HOME` ou `~/.local/opt/tomcat-11`) e Docker (com o grupo `docker`, pelo `sg docker`). Para cada versão do PostgreSQL, o script compila o SDK e o WAR, sobe um contêiner, o simulador e um Tomcat só dele, em portas livres de `127.0.0.1`, e confere:

- os webhooks, a equalização e as recusas;
- a API e os seus erros;
- três ciclos de undeploy e redeploy: logout no aparelho e nenhuma thread do SDK sobrando na JVM.

No fim, para e remove só o que ele mesmo subiu.
