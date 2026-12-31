# SIMUT Java SDK (`io.github.angelointj:simut-sdk`)

Biblioteca cliente em **Java puro (sem dependências externas)**, compilada em bytecode Java 17+ para rodar nativamente em **Java 21** e **Tomcat 11** (`WEB-INF/lib`).

Vale para aparelhos com o firmware simut-pro **v3.0.4-pro ou mais novo** e para o ambiente Ubuntu Server + Tomcat 11 + Java 21 + PostgreSQL, o único suportado por enquanto ([escopo de suporte](../README.md#escopo-de-suporte)).

## Instalação

Para obter o SDK pelo Maven Central, inclua a dependência no `pom.xml` do backend.

```xml
<dependency>
    <groupId>io.github.angelointj</groupId>
    <artifactId>simut-sdk</artifactId>
    <version>0.4.0</version>
</dependency>
```

A [release no GitHub](https://github.com/angeloINTJ/simut-sdk/releases) traz o mesmo JAR, as fontes, o Javadoc, a assinatura de cada um e o `SHA256SUMS`; o [`SECURITY.md`](../SECURITY.md#conferir-o-que-você-baixou) mostra como conferi-los. Para compilar a partir do código, veja abaixo.

## O que ela resolve

- **Serialização por aparelho:** `ReentrantLock` garante 1 requisição por vez por placa.
- **Autenticação automática:** 2 passos (`nonce` + SHA-256 em Latin-1), uso exclusivo de `Authorization: Bearer` (sem conflito com `Cookie`), relogin transparente em `401` (e no `403` do `/api/sensors`) e retry automático no `503 Display in use` (o retry dorme segurando o lock daquela placa, então outras threads do mesmo aparelho aguardam; `close()` acorda esse sono e a chamada termina com `SimutException`).
- **Usuários, PIN e senhas:** criação com entrega única da senha temporária (`CreatedUser`), validação contra a política ativa (`PinPolicy`, normalizando letras do PIN para maiúsculas), atualização de permissões (`del` + `add` pré-validado com `_dry=1` para não perder a conta em caso de rejeição) e troca de senha consciente de HTTP vs. HTTPS.
- **Segurança:** `toString()` de `SimutConfig`, `CreatedUser` e `IssuedCredential` mascara senhas (`***`); parser JSON estrito (RFC 8259, profundidade máxima 64); validação local da nova senha; `SimutConfig` rejeita esquema, host, path e user-info inválidos.
- **Sensores, alarmes e equalização:** leitura unificada de slots + manutenção, edição ao vivo de limites/manutenção, renomeação em lote com espera automática de reboot e `SimutClientRegistry` com `HttpClient` compartilhado (testado com até 1.000 aparelhos falsos; números no [MANUAL §4](../docs/MANUAL.md#o-que-o-simutclient-e-o-simutclientregistry-fazem-internamente-por-você)) e `SSLContext` customizado e sincronização assíncrona por `X-SIMUT-Cfg`: chamadas com o mesmo CRC compartilham a coleta em andamento, e um CRC diferente enfileira **uma** coleta de seguimento (a em andamento pode ter lido a placa antes da mudança).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/login.svg">
  <img src="../docs/images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O login do `SimutClient` no aparelho: o `nonce` e o serial, o SHA-256 da senha, a sessão `SIMUTSESS` e o logout. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/chamada.svg">
  <img src="../docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O caminho de uma chamada do `SimutClient`, que reúne a serialização por aparelho, o login automático, a nova tentativa no `503` e as exceções tipadas. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/equalizacao.svg">
  <img src="../docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O que o SDK faz na equalização: o webhook chama `syncIfConfigChangedAsync`, e o `SimutClientRegistry` lê o aparelho fora da thread do pedido, com o `SimutClient` e `fetchSnapshot()` sob a trava. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

## Layout e terminais na v3.3.0-pro

A permissão `DASHBOARD` permite ler e salvar a organização dos painéis da própria conta. `DISPLAY_VIEW` libera as capturas e o espelho do display no aparelho. `TERMINAL_VIEW` permite consultar e controlar os dois canais de diagnóstico. Nenhum desses dois novos bits entra automaticamente na conta `server`.

```java
// Com um SimutClient autenticado e o import de io.github.angelointj.simut.model.TerminalSnapshot
String layout = client.getDashboardLayout();
var canal = TerminalSnapshot.Channel.SYSLOG;
var estado = client.getTerminal(canal, 0L);
if (!estado.active()) {
    client.controlTerminal(canal, TerminalSnapshot.Operation.START, 2);
}
```

`START` reinicia a captura para todos os clientes. O nível mínimo do syslog vai de 0 (debug) a 4 (fatal). Use `LEVEL` para mudar o filtro durante a captura. Passe `null` no nível para `CLEAR`, `STOP` ou os canais `TEL`, `MEM` e `FLASH`. O logout da última sessão autorizada e 60 segundos sem consulta encerram a captura. Use o último `seq()` processado como cursor e confira `dropped()` para detectar perdas. O [manual](../docs/MANUAL.md#layout-e-terminais-ao-vivo-v330-pro) mostra a leitura da telemetria.

Para migrar, revise o uso de `SimutPermissions.ALL_BITS`. Ao recompilar, ele inclui os novos bits. Use `LEGACY_ALL_BITS` para manter o conjunto anterior e prefira conceder só o necessário.

## Diagnósticos na v3.3.1-pro

Com `TERMINAL_VIEW`, consulte o monitor compartilhado antes de iniciar outra captura. O exemplo lê a RAM sem alterar a captura em andamento.

```java
var ram = client.getTerminal(TerminalSnapshot.Channel.MEM, 0L);
if (ram.summary() instanceof TerminalSnapshot.MemorySummary resumo) {
    double fragmentacao = resumo.maxFragmentationTenths() / 10.0;
    System.out.printf("Pico de %d bytes, fragmentação máxima de %.1f%%%n",
        resumo.peakUsedBytes(), fragmentacao);
}
```

Para iniciar um monitor desligado, use `client.controlTerminal(canal, TerminalSnapshot.Operation.START, null)`. O canal `FLASH` traz `FlashSummary` com o mapa de apagamentos por setor. Os dois monitores aceitam `CLEAR` e `STOP`. O canal `TEL` também pode trazer um `HttpTrace` com tempos por etapa. Confira se `trace()` está presente antes de usá-lo.

## Calibração na v3.4.0-pro e na v3.4.1-pro

Disponível no código em desenvolvimento. O artefato publicado da 0.4.0 ainda não contém esses métodos.

Com `DASHBOARD`, use `calibrationBlocked()` em `DeviceStatus.LiveReading` ou `SensorDetail`. O valor `"--"` sozinho pode significar que a primeira leitura ainda não chegou. Com `CALIB`, consulte o arquivo de calibração e os canais ativos.

```java
var cadastro = client.getCalibration();
for (var sensor : cadastro.sensors()) {
    if (Boolean.TRUE.equals(sensor.blocked())) {
        System.out.printf("Slot %d sem calibração%n", sensor.slot());
    }
}
```

Antes da v3.4.0-pro, `blocked()` devolve `null` e `calibrationBlocked()` devolve `false`. Os construtores anteriores de `LiveReading` e `SensorDetail` continuam disponíveis. O novo componente participa da igualdade dos registros.

Se o sensor exige uma curva específica, restaure o cadastro e confira os pontos antes de usar as medições. Quando o modo padrão for adequado, `long versao = client.enableDefaultCalibration(slot);` envia só o slot e `"default":true`, preservando as curvas existentes. O método exige `CALIB` e consulta o slot primeiro. Recusa slots inativos ou fora da faixa com `IllegalArgumentException` e firmware antigo ou sensor já cadastrado com `SimutException`. Funciona sem NTP. A versão devolvida pode ser um contador. Depois, consulte novamente o sensor para confirmar a retomada das leituras.

## Build e testes locais

### Com Maven
```bash
mvn -f java/pom.xml package
```
O Maven precisa de um JDK completo, com `javac`: o do ambiente suportado é o 21 (no Ubuntu, `sudo apt install openjdk-21-jdk`), e o 17 também compila. Se o `java` padrão da máquina for só um JRE (por exemplo `openjdk-25-jre`), o build para com `release version 17 not supported`: aponte `JAVA_HOME` para o JDK, como em `JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 mvn -f java/pom.xml package`. O `pom.xml` compila com `-Xlint:all -Werror`, as mesmas flags de `build_and_test.sh`, então um aviso reprova os dois caminhos.

### Sem Maven (usando apenas JDK + simulador local)
```bash
bash java/build_and_test.sh
```
Gera `java/target/simut-sdk-0.4.0.jar`, sobe o [`simulator/simut_sim.py`](../simulator/simut_sim.py) e executa a suíte de integração completa.

---

## Uso no Tomcat 11 (Java 21)

Inicialize **um único `SimutClientRegistry`** no ciclo de vida da aplicação web usando **Virtual Threads** do Java 21, e encerre no undeploy para chamar `GET /logout` em todos os aparelhos:

```java
import io.github.angelointj.simut.SimutClientRegistry;
import io.github.angelointj.simut.model.SimutConfig;
import jakarta.servlet.ServletContextEvent;
import jakarta.servlet.ServletContextListener;
import jakarta.servlet.annotation.WebListener;
import java.time.Duration;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

@WebListener
public class SimutBootstrap implements ServletContextListener {
    private ExecutorService executor;
    private SimutClientRegistry registry;

    @Override
    public void contextInitialized(ServletContextEvent sce) {
        executor = Executors.newVirtualThreadPerTaskExecutor();
        registry = new SimutClientRegistry(executor);
        registry.setSyncCooldown(Duration.ofSeconds(5)); // o padrão é sem intervalo (SECURITY.md, item 4)
        // Registre os aparelhos cadastrados no PostgreSQL (conta "server" nos aparelhos v3.1.x; no simulador local, "servidor"):
        // registry.register(uid, SimutConfig.http(ip, "server", servicePass));
        sce.getServletContext().setAttribute("simutRegistry", registry);
    }

    @Override
    public void contextDestroyed(ServletContextEvent sce) {
        if (registry != null) {
            registry.close(); // logout em todos os aparelhos
        }
        if (executor != null) {
            executor.shutdown(); // o registry não encerra um executor que recebeu de fora
        }
    }
}
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/arquitetura.svg">
  <img src="../docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

Onde o SDK entra no ambiente: dentro do backend, o `SimutClientRegistry` guarda um `SimutClient` por aparelho, e a aplicação o cria ao subir, com um executor de threads virtuais. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

### Exemplos rápidos

```java
SimutClient simut = registry.get(uid);

// 1. Criar usuário de painel com PIN (conta de serviço deve ter perms=7433)
CreatedUser novo = simut.createUser("joao", SimutPermissions.PANEL_OPERATOR, "482913");
// Entregue novo.temporaryPassword() uma única vez ao usuário

// 1b. Mudar só as permissões de uma conta, mantendo senha e PIN (firmware v3.1.0-pro em diante;
//     na v3.0.4-pro o aparelho recusa com users.type, e updateUserPermissions recria a conta)
simut.setUserPermissions(3, SimutPermissions.PANEL_OPERATOR_LIMITS);

// 2. Listar sensores (slots + limites + manutenção restante)
List<SimutSensor> sensores = simut.listSensors();

// 2b. Ler detalhes de um slot ativo, temperatura interna da MCU e disparar envio imediato de telemetria
//     (detalhes por sensor e sys.mcut a partir da v3.2.5-pro; tot em todas as famílias na v3.2.6-pro)
SensorDetail detalhe = simut.getSensorDetail(0);
Double mcuTempC = simut.getStatus().mcuTempC(); // null antes da v3.2.5-pro
simut.triggerTelemetrySync(); // 503 low_rssi sem Retry-After abaixo de -88 dBm (v3.2.5-pro+)

// 3. Alterar limites de alarme e manutenção ao vivo (sem reboot)
simut.updateAlarms(List.of(
    AlarmLimitsUpdate.forSlot(0).temp(2.0, 8.0).active(true).maintSeconds(3600).build()
));

// 4. Renomear sensores:
//    - DS18B20 pareados (ROM != 0): use renameSensorsLive (/api/calib, PERM_CALIB) -> aplica ao vivo e persiste após reboot
simut.renameSensorsLive(Map.of(0, "Câmara Fria 1"));
//    - Demais sensores (DHT22/BMP280/etc.): renameSensors via slots reinicia 1 única vez e reconecta
simut.renameSensors(Map.of(1, "Antecâmara"), true);

// 5. Equalização Display -> Servidor no endpoint que recebe a telemetria (X-SIMUT-Cfg)
registry.syncIfConfigChangedAsync(uid, incomingCfgHeader, lastCfgInPostgres, snapshot -> {
    // Atualizar simut_sensors e simut_users no PostgreSQL e gravar snapshot.status().cfgCrc() como last_cfg_crc
    // (o que a placa tinha quando foi lida), não incomingCfgHeader
});
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/chamada.svg">
  <img src="../docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O caminho que cada chamada do exemplo percorre no `SimutClient`: a trava, a sessão, o envio com prazo e as esperas, até o resultado ou a exceção. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.
