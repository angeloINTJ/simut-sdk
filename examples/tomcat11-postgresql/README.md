# Exemplo: backend no Tomcat 11 com PostgreSQL

Um backend mínimo e completo que recebe o que os aparelhos SIMUT enviam, mantém o PostgreSQL igual à configuração de cada aparelho e serve ao front React uma API JSON. Ele usa o `simut-sdk` do jeito que o [MANUAL](../../docs/MANUAL.md) recomenda. Copie o projeto, troque o pacote `com.example.simut` pelo da sua empresa e adapte.

Requer aparelhos com o firmware simut-pro **v3.0.4-pro ou mais novo**; o ambiente é o único suportado por enquanto ([escopo de suporte](../../README.md#escopo-de-suporte)).

**Verificado em 2026-12-12** pelo [`run_e2e.py`](run_e2e.py) com Tomcat 11.0.30 (tarball da Apache), JDK Temurin 21.0.13.1, Maven 3.9.16, PostgreSQL 16 e 18 (imagens Docker oficiais) e o simulador deste repositório no papel do aparelho: 155 de 155 checagens com o firmware `3.1.0-pro` e 78 de 78 com o `3.0.4-pro` (`--firmware 3.0.4-pro`, só o PostgreSQL 18). No mesmo dia, contra uma Pico W com o firmware `3.1.0-pro`, 13 de 13; com o `3.0.4-pro`, 13 de 13 em 2026-12-10. Os resultados estão em [`docs/VERIFICATION.md`](../../docs/VERIFICATION.md#preparação-da-010-2026-12-10-host) e na [sessão da bancada](../../docs/VERIFICATION.md#medições-na-bancada-física-2026-12-10-pico-w-candidata-010).

## O que ele faz

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/arquitetura.svg">
  <img src="../../docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

Onde cada rota da tabela fica no ambiente: o front chama as rotas de `/api/`, o aparelho envia o `POST` às de `/webhook/`, e o backend grava no PostgreSQL. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

| Rota | Quem chama | O que acontece |
|---|---|---|
| `POST /simut/webhook/simut` | O aparelho, a cada lote de telemetria (modo JSON) | Grava as leituras em `simut_readings` e responde `200` na hora. Se o `X-SIMUT-Cfg` não é o CRC que o banco conhece, relê o aparelho em segundo plano e atualiza `simut_devices`, `simut_sensors` e `simut_users` |
| `POST /simut/webhook/simut/alarm` | O aparelho, a cada evento da 2ª linha (alarmes, falhas, manutenção) | Grava os eventos em `simut_alarm_events` e equaliza do mesmo jeito |
| `GET /simut/api/devices` | O front | Lista os aparelhos, com o CRC e a hora da última equalização |
| `GET /simut/api/devices/{uid}/sensors` | O front | Sensores, nomes e limites, lidos do banco: o aparelho não é consultado |
| `PUT /simut/api/devices/{uid}/sensors/{slot}/alarms` | O front | Muda limites de alarme no aparelho pelo SDK; corpo como `{"tempMin":2.5,"tempMax":8.0}` |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/chamada.svg">
  <img src="../../docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O caminho de cada chamada que a aplicação faz ao aparelho pelo SDK: a trava do aparelho, a sessão, o prazo e a exceção em que cada status termina. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

As rotas `/api/*` exigem `Authorization: Bearer <SIMUT_API_TOKEN>` (veja [Acesso à API do front](#acesso-à-api-do-front)); o webhook exige a chave de telemetria (`SIMUT_WEBHOOK_KEY`, igual à `t_key` do aparelho, conferida em tempo constante) apenas quando essa variável está definida.

O aparelho não assina criptograficamente o que envia, mas leva `t_key` no cabeçalho (`Authorization: Bearer <t_key>`, ou `Nome: valor` quando contém `:`) quando preenchida; além disso, o webhook confere cada pedido antes de acreditar nele. Ele recusa:

- pedido com `Origin` (vem de navegador);
- `X-SIMUT-Uid` ausente ou fora de `simut_devices`;
- `X-SIMUT-Cfg` ausente ou diferente de 8 dígitos hexadecimais (`400 invalid_cfg`);
- IP de origem diferente do host cadastrado para aquele uid;
- chave de telemetria ausente ou diferente de `SIMUT_WEBHOOK_KEY` (quando configurada, comparada em tempo constante);
- corpo acima de 256 KiB, `Content-Type` que não é JSON e JSON malformado.

Dentro de um lote aceito, um registro inválido é pulado e contado em `skipped`, e o resto é gravado. Isso vale também para o registro datado mais de 5 minutos à frente do relógio do servidor: a primeira cópia de cada leitura vence, para um reenvio não entrar duas vezes, e uma leitura com data no futuro, de um aparelho com o relógio adiantado ou de um envio forjado, tomaria o lugar da verdadeira. Registros antigos entram normalmente, porque o aparelho reenvia o que guardou durante uma queda. Cada leitura guarda em `received_at` quando chegou.

As recusas por uid desconhecido (`404`) e por IP de origem diferente (`403`) vão para o log do Tomcat, uma linha por minuto para cada origem e motivo; as recusas seguintes da mesma origem só são contadas, e a próxima linha diz quantas ficaram de fora. A primeira sempre aparece na hora, com o uid, o que serve para achar o serial de um aparelho novo (passo 6). As demais recusas (como `Origin`, `X-SIMUT-Uid` ausente, `X-SIMUT-Cfg` inválido, chave de telemetria, `Content-Type`, JSON malformado e corpo acima de 256 KiB) devolvem o status HTTP diretamente sem gravar linha no log.

A resposta ao aparelho não espera a releitura: contra um aparelho falso que leva 6 s para responder, o POST que dispara a releitura foi respondido em 4 ms. Depois de cada releitura, o registry segura a próxima do mesmo aparelho por 5 s; mudanças que chegam durante uma releitura viram uma só releitura em seguida.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/equalizacao.svg">
  <img src="../../docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

Onde a resposta fica na ordem: o webhook grava e responde sem esperar a releitura, que roda fora da thread do pedido. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

## O que fica por sua conta

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/arquitetura.svg">
  <img src="../../docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

O ambiente completo, para situar o que fica por sua conta: o front, o servidor do front ou proxy reverso diante do backend, o Tomcat, os aparelhos e o PostgreSQL. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

- **Login dos usuários do front.** O exemplo fecha a API com um token de serviço ([Acesso à API do front](#acesso-à-api-do-front)); quem é cada usuário, e quais aparelhos ele pode mudar, é decisão da sua aplicação.
- **Aparelho novo sem reiniciar.** A lista vem de `simut_devices` quando a aplicação sobe. Uma linha nova só vale depois de publicar o WAR de novo (ou de reiniciar o Tomcat), a menos que você chame `registry.register(...)` num endpoint de administração seu.
- **Retenção das leituras.** `simut_readings` cresce sem limite.
- **HTTPS com CA própria.** Passe ao registry um `HttpClient` com o seu `SSLContext` ([MANUAL §4](../../docs/MANUAL.md#o-que-o-simutclient-e-o-simutclientregistry-fazem-internamente-por-você)) e feche-o você mesmo no undeploy.
- **Proxy reverso e chave de telemetria.** Defina `SIMUT_WEBHOOK_KEY` (igual à `t_key` dos aparelhos) e mantenha a checagem de IP de origem. Deixe os aparelhos falarem direto com o Tomcat e passe só `/simut/api/*` pelo proxy. Se o webhook também passar por ele, configure o `RemoteIpValve` confiando **só** no IP do proxy: o padrão dele confia em todas as redes privadas (10/8, 172.16/12, 192.168/16 e outras), e qualquer máquina da LAN mandaria `X-Forwarded-For: <IP do aparelho>` e gravaria leituras em nome dele (reproduzido na revisão de 2026-12-10). No `server.xml`, dentro do `<Host>`, com o IP do seu proxy:
  ```xml
  <Valve className="org.apache.catalina.valves.RemoteIpValve" internalProxies="10\.0\.0\.5" />
  ```
- **Quem alcança o Tomcat.** O conector padrão escuta em todas as interfaces, e o Ubuntu Server vem com o `ufw` desligado. Deixe a porta só para a VLAN dos aparelhos e para o proxy: `sudo ufw allow from <rede dos aparelhos> to any port 8080 proto tcp`, a mesma regra para o IP do proxy, e `sudo ufw enable`.
- **Páginas de erro fora da aplicação.** Um pedido que nunca chega ao WAR (outro contexto, linha de pedido malformada) recebe a página HTML do Tomcat, com a versão dele. No `server.xml`, dentro do `<Host>`: `<Valve className="org.apache.catalina.valves.ErrorReportValve" showReport="false" showServerInfo="false" />`. No tarball, apague também os aplicativos de exemplo do `webapps` (`docs`, `examples`, `manager`, `host-manager` e `ROOT`).
- **Volume do log.** As recusas do webhook já saem limitadas a uma linha por minuto por origem, mas o resto do log do Tomcat cresce com o uso: limite-o (`SystemMaxUse=` do journald e o `logrotate` do `catalina.out`) e filtre no firewall quem pode falar com o webhook.
- **Pedidos lentos.** Um `PUT` para um aparelho com o display em uso segura uma thread do Tomcat enquanto o SDK espera e repete (15,0 s na verificação, com o `Retry-After` de 5 s do simulador). Um segundo `PUT` para o mesmo aparelho recebe `429` com `Retry-After: 5` na hora, sem segurar thread.
- **Quais aparelhos existem.** Para ajudar no cadastro, o webhook responde `404` a um uid desconhecido e `403` a um uid conhecido vindo de outro endereço, o que deixa quem alcança a URL descobrir quais uids estão cadastrados. Numa rede em que isso importa, responda `403` aos dois.

## Passo a passo no Ubuntu Server

Os comandos partem da raiz deste repositório. `troque-esta-senha` é sempre um lugar para a sua senha.

### 1. Instale Java 21, Maven, PostgreSQL e Tomcat 11

No Ubuntu 26.04 LTS tudo vem do `apt` (pacotes conferidos com `apt-cache policy` em 2026-12-09: `openjdk-21-jdk` 21.0.13.1, `maven` 3.9.12, `postgresql` 18, `tomcat11` 11.0.27, `libpostgresql-jdbc-java` 42.7.10):

```bash
sudo apt install openjdk-21-jdk maven postgresql tomcat11
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/arquitetura.svg">
  <img src="../../docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

O que este passo instala, no ambiente suportado: o Tomcat e o Java do backend, e o PostgreSQL, onde o passo 3 cria as tabelas do exemplo. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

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

O `pom.xml` do exemplo declara `io.github.angelointj:simut-sdk:0.4.0`. Enquanto a versão estiver em preparação, use a instalação local abaixo.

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

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/chamada.svg">
  <img src="../../docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

Com o Tomcat configurado, cada chamada da aplicação ao aparelho percorre este caminho: a trava, a sessão, o prazo de `requestTimeout` e as esperas. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

**Configuração.** Tudo vem de variáveis de ambiente, num arquivo que só o root lê, entregue ao Tomcat pelo systemd:

```bash
sudo install -d -m 755 /etc/simut
sudo install -m 600 examples/tomcat11-postgresql/simut.env.example /etc/simut/simut.env
sudo nano /etc/simut/simut.env
sudo systemctl edit tomcat11
```

No arquivo, preencha as seis variáveis (o [`simut.env.example`](simut.env.example) explica cada uma). No editor do `systemctl edit`, acrescente:

```ini
[Service]
EnvironmentFile=/etc/simut/simut.env
```

| Variável | Lida por | O que é |
|---|---|---|
| `CATALINA_OPTS` | Tomcat | Liga o `EnvironmentPropertySource`, que troca cada `${NOME}` do `META-INF/context.xml` pela variável de mesmo nome. Sem ele, o pool tenta conectar em `${SIMUT_DB_URL}`, literalmente |
| `SIMUT_DB_URL` | `context.xml` | `jdbc:postgresql://127.0.0.1:5432/simut` |
| `SIMUT_DB_USER` e `SIMUT_DB_PASSWORD` | `context.xml` | O papel do passo 3 |
| `SIMUT_SERVICE_USER` e `SIMUT_SERVICE_PASSWORD` | `SimutBootstrap` | A conta de serviço dos aparelhos, `server`, com a mesma senha em todos ([MANUAL §2](../../docs/MANUAL.md#a-conta-de-serviço-no-simut)). Na v3.1.0-pro ela já vem no aparelho: o administrador faz o reset dela e dá a **Calibração** (máscara `7945`), e quem a provisiona entra com a senha de uso único e a troca pela senha comum, na página do aparelho ou com `changeForcedPassword`. Na v3.0.4-pro, crie-a à mão com a máscara `7945` e troque a senha temporária |
| `SIMUT_API_TOKEN` | `ApiAccessFilter` | O segredo que abre a API do front, com 32 caracteres ou mais: gere com `openssl rand -hex 32`. Sem ele, a API responde `503` e o webhook segue funcionando |

As senhas e o token chegam ao Tomcat pelo ambiente, nunca pela linha de comando que o `ps` mostra (o `run_e2e.py` confere isso). Faltando uma das cinco primeiras, o deploy falha com `Configuração ausente: defina ...`, dizendo quais; faltando o token, a aplicação sobe com a API do front fechada e avisa no log.

### 6. Cadastre os aparelhos e publique

```bash
psql -h 127.0.0.1 -U simut -d simut -c "INSERT INTO simut_devices (uid, host, port, use_https) VALUES ('E6642815E34C1824', '192.168.3.24', 80, false);"
```

O `uid` é o número de série da placa, o mesmo do cabeçalho `X-SIMUT-Uid`, e o SDK confere que a placa no endereço cadastrado diz esse serial antes de mandar a senha. Para descobri-lo, `curl -s http://192.168.3.24:80/api/login_init` mostra o campo `serial`, sem login; no console serial, `show system info`. Um aparelho já apontado para o servidor e ainda fora de `simut_devices` também aparece no log do Tomcat: `Webhook recusado: uid desconhecido <serial> vindo de <ip>`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/login.svg">
  <img src="../../docs/images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

Onde o SDK confere o serial: o `GET /api/login_init` vem antes da senha, e um serial diferente do uid registrado impede que ela saia. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

```bash
sudo cp examples/tomcat11-postgresql/target/simut.war /var/lib/tomcat11/webapps/
sudo systemctl restart tomcat11
```

No log, `SIMUT backend pronto: 1 de 1 aparelho(s) registrado(s)` diz que a aplicação subiu e quantos aparelhos ela atende.

### 7. Aponte os aparelhos para o servidor

Cada aparelho precisa mandar a telemetria em JSON, por HTTP sem TLS (o conector do exemplo é HTTP simples), para o servidor, na porta do Tomcat e no caminho `/simut/webhook/simut`, com a 2ª linha de alarmes ligada e o caminho dela vazio: assim ela usa o da telemetria seguido de `/alarm`. Isso se configura na interface web do aparelho ou pela API. O console serial é só de emergência e não tem esses comandos: numa Pico W com o firmware `3.0.4-pro`, `conf tel ...` respondeu "Comando desconhecido" (bancada de 2026-12-10).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/equalizacao.svg">
  <img src="../../docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O que cada aparelho dispara depois de apontado para o servidor: cada `POST` leva `X-SIMUT-Uid` e `X-SIMUT-Cfg`, e o backend relê o aparelho quando o CRC difere do guardado. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

Pela API, com o SDK e a conta de serviço (a máscara `7945` inclui `SYS_CONFIG`), uma vez por aparelho:

```java
SimutClient device = registry.get("E6642815E34C1824");
CommitResult r = device.commitAll(
    "{\"sys\":{\"t_srv\":\"192.168.3.10\",\"t_port\":8080,\"t_path\":\"/simut/webhook/simut\","
        + "\"t_transport\":0,\"t_sec\":false,\"t_mode\":0,\"a_mode\":0,\"a_path\":\"\"}}",
    false, false, false);
// Com o TLS da telemetria já desligado, r.applied() traz "telemetry" e "alarm_tel": o aparelho aplica na hora.
// Se ele mandava por TLS, desligá-lo o reinicia uma vez (r.reboot() true, r.rebootFor() ["mqtt"]):
if (r.reboot()) {
    device.waitForOnline(Duration.ofSeconds(90));
}
```

Confira em `GET /api/config`: `t_srv`, `t_port` e `t_path` com os valores novos, `t_transport` `0` (HTTP), `t_sec` `false` (sem TLS), `t_mode` `0` (JSON), `a_en` `true` (2ª linha ligada), `a_mode` `0` (JSON na 2ª linha também) e `a_path` vazio. O formato importa: um aparelho em modo CSV ou personalizado posta o que o webhook recusa, e nada é gravado. Na bancada de 2026-12-13, a Pico 2 W estava no modo personalizado nas duas linhas, e o exemplo recusou com `400` cada POST dela até o commit acima mandar `t_mode` e `a_mode` `0`; depois disso, ela reenviou o que tinha guardado ([`VERIFICATION.md`](../../docs/VERIFICATION.md#medições-na-bancada-física-2026-12-13-pico-2-w-v311-pro)). O TLS importa: um aparelho com `t_sec` `true` abre TLS com um Tomcat que fala HTTP simples, e nada chega (na bancada de 2026-12-12, o log do Tomcat mostrou `Invalid character found in method name [0x160x030x01...]` e o acesso, `400`). Na v3.1.0-pro, um `t_port` `0` vale a porta padrão do transporte (80 em HTTP); o exemplo manda a porta do Tomcat sempre. Se `a_en` estiver `false`, ligue a 2ª linha pela interface web. Na bancada de 2026-12-12, com a v3.1.0-pro, a Pico W estava com o TLS da telemetria ligado: nesse passo ela reiniciou uma vez e passou a postar no exemplo ([`VERIFICATION.md`](../../docs/VERIFICATION.md#medições-na-bancada-física-2026-12-12-pico-w-v310-pro)).

### 8. Confira

```bash
TOKEN="$(sudo sed -n 's/^SIMUT_API_TOKEN=//p' /etc/simut/simut.env)"
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8080/simut/api/devices
```

Depois do primeiro envio do aparelho, `cfgCrc` e `lastSyncAt` deixam de ser `null`, e `GET /simut/api/devices/<uid>/sensors` mostra os sensores.

## Experimentar sem placa

Com o [simulador](../../simulator/README.md) no lugar do aparelho, na mesma máquina do Tomcat:

```bash
python3 simulator/simut_sim.py --port 18081 --uid SIMU000000000001 \
  --webhook-url http://127.0.0.1:8080/simut/webhook/simut/alarm
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/login.svg">
  <img src="../../docs/images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O login do `SimutClient` no aparelho: o `nonce` e o serial, o SHA-256 da senha, a sessão `SIMUTSESS` e o logout. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/equalizacao.svg">
  <img src="../../docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O que o lote de teste percorre no servidor: a gravação, a resposta e, se o `X-SIMUT-Cfg` difere do guardado, a releitura do simulador pelo SDK. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

Cadastre-o com `('SIMU000000000001', '127.0.0.1', 18081, false)`, publique de novo e mande um lote como o aparelho faria (o simulador não envia telemetria sozinho):

```bash
curl -s -X POST http://127.0.0.1:8080/simut/webhook/simut \
  -H 'Content-Type: application/json' -H 'X-SIMUT-Uid: SIMU000000000001' \
  -H 'X-SIMUT-Ver: 3.0.4-pro' -H 'X-SIMUT-Env: releasetwo' -H 'X-SIMUT-Cfg: 00000000' \
  -d '[{"ts":1765300000,"tSTM0001":21.53,"tSTH0001":22.10,"uSTH0001":48.2}]'
```

A conta de serviço do simulador é `servidor` / `servidor1234`, já com a senha trocada. A `server` também existe nele, como num aparelho v3.1.0-pro, com a senha desconhecida até o reset ([`simulator/README.md`](../../simulator/README.md)). Ponha `servidor` e `servidor1234` em `SIMUT_SERVICE_USER` e `SIMUT_SERVICE_PASSWORD` no `/etc/simut/simut.env` e reinicie o Tomcat. Para simular um operador mudando limites no display, use `/_sim/panel_edit` ([MANUAL §8](../../docs/MANUAL.md#rotas-de-simulação-e-injeção-de-falhas-_sim)): o simulador posta o evento `alarm_lim` no webhook de alarmes, e o banco se atualiza.

## A API para o front React

### Acesso à API do front

As rotas `/api/*` mudam limites de alarme nos aparelhos, então o exemplo as fecha por padrão. O `ApiAccessFilter` só deixa passar o pedido com `Authorization: Bearer <SIMUT_API_TOKEN>` (comparado em tempo constante); sem o token, ou com outro, a resposta é `401 unauthorized`. Sem `SIMUT_API_TOKEN` configurado, ou com menos de 32 caracteres, toda rota `/api/*` responde `503 api_auth_not_configured`, e o log avisa uma vez na subida, sem nunca mostrar o token.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/arquitetura.svg">
  <img src="../../docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

Onde o token fica: o navegador chama o servidor do front ou o proxy reverso sem o token, e é esse servidor que chama `/simut/api/*` com `Authorization: Bearer`; o token nunca chega ao JavaScript do navegador. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

O token é uma credencial de serviço, não o login de um usuário: **nunca o ponha no JavaScript do navegador**, onde qualquer usuário do front o leria. Escolha um dos dois caminhos:

1. A autenticação dos usuários (sessão, OIDC) fica no backend da sua aplicação ou num proxy autenticado, que chama esta API acrescentando o token.
2. Troque o `ApiAccessFilter` pela segurança da sua própria aplicação, se este exemplo virar parte dela.

Nos dois, decida também quem pode mexer em qual aparelho: o `uid` e o `slot` vêm da URL. Cada `PUT` que chega ao aparelho grava no log uma linha `INFO` com a origem, o uid, o slot, os limites e o resultado.

### Respostas

Toda resposta da aplicação é JSON, com `X-Content-Type-Options: nosniff`. Um erro sempre tem `error`, um código estável para o código do front decidir, e `message`, um texto para mostrar ao operador. A exceção é o pedido que falha antes de a aplicação poder responder, como um corpo que para no meio até o conector desistir: ele recebe a página de erro do Tomcat, que a `ErrorReportValve` de [O que fica por sua conta](#o-que-fica-por-sua-conta) deixa sem stack trace e sem versão. O `run_e2e.py` lê os tipos TypeScript abaixo deste README e confere que as respostas da API têm exatamente essas chaves; ele também provoca e confere os erros `400`, `404`, `413`, `415`, `502` e `503`.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/login.svg">
  <img src="../../docs/images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O login do `SimutClient` no aparelho: o `nonce` e o serial, o SHA-256 da senha, a sessão `SIMUTSESS` e o logout. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/chamada.svg">
  <img src="../../docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

De onde saem as exceções que a aplicação traduz nas respostas abaixo: o prazo, o teto de tamanho e a rede, a sessão recusada, o `Retry-After` esgotado e o status que o aparelho devolve. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

| Status | `error` | Quando | O que o front faz |
|---|---|---|---|
| `400` | `invalid_body`, `invalid_slot`, `invalid_value`, `bad_request` | Dado inválido, recusado antes de chegar ao aparelho | Mostra `message` e deixa corrigir |
| `401` | `unauthorized` | Pedido sem o token da API, ou com outro | Quem chama a API (seu backend ou proxy) confere o token |
| `404` | `device_not_found`, `sensor_not_found`, `not_found` | Aparelho fora de `simut_devices`, slot sem sensor ativo, rota errada | Mostra `message` |
| `405` | `method_not_allowed` | Método errado numa rota que existe (o cabeçalho `Allow` diz o certo) | Corrija a chamada |
| `413` | `payload_too_large` | Corpo acima de 4 KiB | Corrija a chamada |
| `415` | `unsupported_media_type` | Corpo sem `Content-Type: application/json` | Corrija a chamada |
| `422` | `rejected` | O aparelho aplicou parte e recusou os campos em `rejected` | Destaca esses campos |
| `400`, `404`, `422` ou `429` | `device_refused` | O próprio aparelho recusou o pedido, com esse status | Mostra `message`; no `429`, tenta de novo mais tarde |
| `429` | `device_busy` | Já há um `PUT` em andamento para esse aparelho | Tenta de novo depois de `Retry-After` segundos |
| `502` | `device_auth_failed`, `device_password_change_required`, `device_api_error`, `device_unreachable` | Problema do servidor com o aparelho: senha da conta de serviço, permissão, rede | Avisa o operador; **não** o manda ao login |
| `503` | `device_busy`, `database_unavailable` | Alguém usa o display do aparelho ou o banco não respondeu | Tenta de novo depois de `Retry-After` segundos |
| `503` | `device_not_registered` | O aparelho entrou em `simut_devices` depois da subida do Tomcat | Avisa o administrador para reiniciar o Tomcat (**não** tenta de novo) |
| `503` | `api_auth_not_configured` | O servidor está sem `SIMUT_API_TOKEN` | Avisa o administrador: é configuração, não falha do usuário |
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

// No navegador, este código não conhece o token da API: o pedido passa pelo backend da sua aplicação, ou por um proxy
// autenticado, que confere o usuário e acrescenta "Authorization: Bearer <SIMUT_API_TOKEN>" (veja "Acesso à API do front").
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

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/arquitetura.svg">
  <img src="../../docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

O ambiente, para achar onde o problema está: o front, o backend, o aparelho e o PostgreSQL, e o sentido de cada chamada entre eles. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/login.svg">
  <img src="../../docs/images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

Se o login falha, a causa está num destes pontos: o serial diferente do uid registrado, o bloqueio por tentativas, a senha recusada ou a senha temporária ainda por trocar. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/chamada.svg">
  <img src="../../docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

Se a chamada falha depois do login, a causa está num destes pontos: o prazo ou o teto de tamanho da resposta, as esperas do `Retry-After` esgotadas, ou o status que o aparelho devolveu. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../../docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../../docs/images/equalizacao.svg">
  <img src="../../docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

Se a equalização falha, a causa está num destes pontos: a recusa do webhook, com seu status e seu código, o banco indisponível ou a releitura que só deixa rastro no log. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

| Sintoma | Causa | O que fazer |
|---|---|---|
| O deploy falha com `Configuração ausente: defina ...` | Falta variável no ambiente do Tomcat | Preencha `/etc/simut/simut.env`, confira o `EnvironmentFile=` e reinicie o Tomcat |
| O deploy falha citando `${SIMUT_DB_URL}` | Falta o `CATALINA_OPTS` com o `EnvironmentPropertySource` | Copie a linha do `simut.env.example` |
| O deploy falha com `Não foi possível ler simut_devices` e o log cita `Cannot load JDBC driver class 'org.postgresql.Driver'` | O driver JDBC não está no `lib` do `CATALINA_BASE` | Passo 5 |
| O deploy falha com `O recurso JNDI jdbc/simut não existe` | O WAR saiu sem o `META-INF/context.xml` | Gere o WAR de novo pelo `pom.xml` do exemplo |
| Webhook `403` `forbidden_source` | O IP do aparelho mudou, ou há um proxy na frente | Corrija `host` em `simut_devices` e publique de novo; com proxy, configure o `RemoteIpValve` |
| Webhook `404` `device_not_found` | O uid não está em `simut_devices` | Passo 6; o log mostra o uid recusado |
| Nenhum `POST` do aparelho chega, e o log do Tomcat mostra `Invalid character found in method name [0x160x030x01...]` | A telemetria do aparelho usa TLS (`t_sec` `true` em `GET /api/config`), e o conector do exemplo é HTTP simples | Passo 7: mande `"t_sec": false` (o aparelho reinicia uma vez), ou ponha um proxy com TLS na frente do Tomcat |
| Webhook `400` `invalid_cfg` | `X-SIMUT-Cfg` ausente ou fora de 8 dígitos hexadecimais | Confira se o firmware ou proxy não removeu/alterou o cabeçalho `X-SIMUT-Cfg` |
| Webhook `415` ou `400` | O aparelho está em modo CSV ou personalizado (`t_mode` ou `a_mode` diferente de `0` em `GET /api/config`): `415` quando o corpo não se declara JSON, `400` quando se declara mas não é o array que o exemplo lê | Mande `"t_mode":0` e `"a_mode":0` no commit do passo 7, ou escolha JSON na interface web do aparelho; ele guarda o que não entregou e reenvia |
| A API responde `502` `device_auth_failed` | O aparelho recusou a conta de serviço | Confira `SIMUT_SERVICE_USER`, `SIMUT_SERVICE_PASSWORD` e as permissões da conta |
| A API responde `503` `api_auth_not_configured` | `SIMUT_API_TOKEN` ausente ou com menos de 32 caracteres | Gere um com `openssl rand -hex 32`, ponha no `/etc/simut/simut.env` e reinicie o Tomcat |
| A API responde `401` `unauthorized` | O pedido chegou sem `Authorization: Bearer <token>`, ou com outro token | Confira o que o seu backend ou proxy acrescenta |
| Uma edição feita no display demora a chegar ao banco | A releitura tem intervalo mínimo de 5 s por aparelho | Ela chega no primeiro envio do aparelho depois da janela |

## A prova ponta a ponta

```bash
python3 examples/tomcat11-postgresql/run_e2e.py --postgres 16 18
```

Precisa de JDK 21, Maven, Tomcat 11 (em `CATALINA_HOME` ou `~/.local/opt/tomcat-11`) e Docker (com o grupo `docker`, pelo `sg docker`). O script compila o SDK e o WAR uma vez com JDK 21 e, para cada versão do PostgreSQL, sobe um contêiner, o simulador e um Tomcat só dele, em portas livres de `127.0.0.1`, e confere:

- os webhooks, a equalização e as recusas;
- a API e os seus erros;
- três ciclos de undeploy e redeploy: logout no aparelho e nenhuma thread do SDK sobrando na JVM.

No fim, para e remove só o que ele mesmo subiu.
